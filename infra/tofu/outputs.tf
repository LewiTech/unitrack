output "kubeconfig_path" {
  description = "Ezt kell a KUBECONFIG kornyezeti valtozoba allitani"
  value       = local.kubeconfig
}

output "namespaces" {
  description = "A letrejott kornyezeti namespace-ek"
  value       = { for key, ns in kubernetes_namespace.app : key => ns.metadata[0].name }
}

output "urls" {
  description = "Hol erheto el, ami elkeszult"
  value = {
    argocd    = "http://argocd.localhost:${var.http_port}"
    app_dev   = "http://unitrack.dev.localhost:${var.http_port}"
    app_prod  = "http://unitrack.prod.localhost:${var.http_port}"
    grafana   = "http://grafana.localhost:${var.http_port}"
  }
}

output "next_steps" {
  value = <<-TEXT
    1. export KUBECONFIG=${local.kubeconfig}
    2. make secrets-apply
    3. kubectl -n argocd get applications
    4. Argo CD jelszo:
       kubectl -n argocd get secret argocd-initial-admin-secret -o jsonpath='{.data.password}' | base64 -d
  TEXT
}
