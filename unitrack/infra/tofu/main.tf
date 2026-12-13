# =============================================================================
#  Infrastruktura mint kod: a helyi Kubernetes klaszter es a platform
#
#  Ket dolgot hoz letre:
#    1. a k3d klasztert (Kubernetes Dockerben),
#    2. a platformot: namespace-ek, eroforraskeret, Argo CD.
#
#  Az ALKALMAZAST nem ez telepiti, hanem az Argo CD a Gitbol.
#
#  Futtatas:  make cluster-up
#  Elbontas:  make cluster-down
# =============================================================================

terraform {
  required_version = ">= 1.8"
  required_providers {
    null       = { source = "hashicorp/null", version = "~> 3.2" }
    kubernetes = { source = "hashicorp/kubernetes", version = "~> 2.38" }
    helm       = { source = "hashicorp/helm", version = "~> 3.0" }
  }
  # Az allapot helyben, fajlban. Egy fos projektben a tavoli allapottar
  # kulso szolgaltatast igenyelne, es nem adna hozza semmit.
}

locals {
  kubeconfig = abspath("${path.module}/kubeconfig")

  # Kornyezetek es az eroforraskeretuk. A kvota resze a kornyezet-
  # elkulonitesnek: a dev nem tudja elvonni a prod eroforrasait.
  environments = {
    dev  = { cpu = "1", memory = "2Gi", pods = "15" }
    prod = { cpu = "2", memory = "4Gi", pods = "25" }
  }
}

# -----------------------------------------------------------------------------
#  1. A k3d klaszter
#
#  `null_resource` + `local-exec`, mert a k3d-hez nincs karbantartott
#  OpenTofu provider. A k3d maga idempotens (letezo klasztert nem hoz letre
#  ujra), a `triggers` pedig ujraepitest valt ki, ha a parameterek valtoznak.
# -----------------------------------------------------------------------------
resource "null_resource" "cluster" {
  triggers = {
    name        = var.cluster_name
    agents      = var.agent_count
    k3s_version = var.k3s_version
    ports       = "${var.http_port}"
    k3s_args    = join(",", var.k3s_args)
  }

  provisioner "local-exec" {
    command = <<-SCRIPT
      set -eu
      if k3d cluster list ${var.cluster_name} >/dev/null 2>&1; then
        echo "A '${var.cluster_name}' klaszter mar letezik."
      else
        k3d cluster create ${var.cluster_name} \
          --agents ${var.agent_count} \
          --image rancher/k3s:${var.k3s_version} \
          --port '${var.http_port}:80@loadbalancer' \
          ${join(" ", [for arg in var.k3s_args : "--k3s-arg '${arg}'"])} \
          --wait --timeout 300s
      fi
      k3d kubeconfig write ${var.cluster_name} --output '${local.kubeconfig}'
      chmod 600 '${local.kubeconfig}'
      export KUBECONFIG='${local.kubeconfig}'

      # A k3d mar akkor "created successfully"-t jelent, amikor az API-kiszolgalo
      # meg nem szolgal ki kereseket. A `kubectl wait` elobb API-felderitest vegez,
      # es ha AZ nem megy, azonnal hibara fut - a --timeout nem vedi meg:
      #   couldn't get current server API group list: the server is currently
      #   unable to handle the request
      # Ezert eloszor megvarjuk, hogy az API valaszoljon.
      echo "Varakozas az API kiszolgalora..."
      for _ in $(seq 1 60); do
        if kubectl get --raw /readyz >/dev/null 2>&1; then
          break
        fi
        sleep 3
      done
      kubectl get --raw /readyz >/dev/null

      kubectl wait --for=condition=Ready nodes --all --timeout=180s
    SCRIPT
  }

  provisioner "local-exec" {
    when    = destroy
    command = "k3d cluster delete ${self.triggers.name} || true"
  }
}

# A metrics-server a `kubectl top`-hoz kell. A k3d-ben a node-tanusitvany nem
# hiteles a szamara, ezert kell a `--kubelet-insecure-tls`.
resource "null_resource" "metrics_server" {
  depends_on = [null_resource.cluster]
  triggers   = { cluster = null_resource.cluster.id }

  provisioner "local-exec" {
    command = <<-SCRIPT
      set -eu
      export KUBECONFIG='${local.kubeconfig}'

      # EZ A LEPES EGESZE SZANDEKOSAN NEM FATALIS. A metrics-server kenyelmi
      # funkcio (`kubectl top`); semmi nem epul ra - HPA nincs a chartban, az
      # Argo CD es az alkalmazas fuggetlen tole. Ezert MINDEN parancsa a
      # fuggvenyben van: `if`-feltetelben a shell nem all meg az elso hibanal.
      install_metrics_server() {
        kubectl apply -f https://github.com/kubernetes-sigs/metrics-server/releases/download/v0.7.2/components.yaml || return 1
        kubectl -n kube-system patch deployment metrics-server --type=json \
          -p='[{"op":"add","path":"/spec/template/spec/containers/0/args/-","value":"--kubelet-insecure-tls"}]' || true
        kubectl -n kube-system rollout status deployment/metrics-server --timeout=120s || return 1
      }

      if install_metrics_server; then
        echo "metrics-server: kesz"
      else
        echo "FIGYELEM: a metrics-server nem allt fel. A telepites megy tovabb;"
        echo "  csak a 'kubectl top' nem fog mukodni, mas semmi."
        echo "  Ha az ok 'Unable to connect to the server', a klaszter allapota:"
        echo "    docker ps -a | grep k3d-"
        echo "    docker logs k3d-${var.cluster_name}-server-0 --tail 50"
      fi
    SCRIPT
  }
}

# -----------------------------------------------------------------------------
#  2. A platform
# -----------------------------------------------------------------------------
provider "kubernetes" {
  config_path = local.kubeconfig
}

provider "helm" {
  kubernetes = {
    config_path = local.kubeconfig
  }
}

resource "kubernetes_namespace" "app" {
  for_each   = local.environments
  depends_on = [null_resource.metrics_server]

  metadata {
    name = "unitrack-${each.key}"
    labels = {
      "unitrack.io/environment"     = each.key
      "kubernetes.io/metadata.name" = "unitrack-${each.key}"
    }
  }
}

resource "kubernetes_resource_quota" "app" {
  for_each = local.environments

  metadata {
    name      = "unitrack-quota"
    namespace = kubernetes_namespace.app[each.key].metadata[0].name
  }

  spec {
    hard = {
      "requests.cpu"    = each.value.cpu
      "requests.memory" = each.value.memory
      "pods"            = each.value.pods
    }
  }
}

resource "kubernetes_namespace" "observability" {
  depends_on = [null_resource.metrics_server]

  metadata {
    name   = "observability"
    labels = { "kubernetes.io/metadata.name" = "observability" }
  }
}

resource "kubernetes_namespace" "argocd" {
  depends_on = [null_resource.metrics_server]

  metadata {
    name   = "argocd"
    labels = { "kubernetes.io/metadata.name" = "argocd" }
  }
}

# -----------------------------------------------------------------------------
#  3. Argo CD (a GitOps vezerlosik)
#
#  Innentol minden tovabbi telepites a Gitbol jon: ez a hatar az IaC es a
#  GitOps kozott.
# -----------------------------------------------------------------------------
resource "helm_release" "argocd" {
  name       = "argocd"
  repository = "https://argoproj.github.io/argo-helm"
  chart      = "argo-cd"
  version    = var.argocd_version
  namespace  = kubernetes_namespace.argocd.metadata[0].name
  timeout    = 600
  wait       = true

  values = [yamlencode({
    # Egy peldany minden komponensbol: egy fos projektben a magas
    # rendelkezesre allasnak nincs ertelme.
    controller    = { replicas = 1 }
    repoServer    = { replicas = 1 }
    dex           = { enabled = false }
    notifications = { enabled = false }
    # Az ApplicationSet-vezerlot NEM kapcsoljuk ki: a 10-es chartban mar nincs
    # `applicationSet.enabled` kulcs, es a deployment sem felteteles, igy a
    # vezerlo mindig telepul. Egy `applicationSet = { enabled = false }` sor
    # csak azt a latszatot keltene, hogy ki van kapcsolva. Egy pod tobblet;
    # az argocd namespace-en nincs kvota, igy ez nem zavar.
    server = {
      replicas  = 1
      extraArgs = ["--insecure"] # a Traefik all elotte, az terminal TLS-t
      ingress = {
        enabled          = true
        ingressClassName = "traefik"
        hostname         = "argocd.localhost"
      }
    }
    configs = {
      params = {
        "server.insecure"        = true
        "timeout.reconciliation" = "30s"
      }
    }
  })]
}
