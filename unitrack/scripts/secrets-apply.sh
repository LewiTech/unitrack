#!/usr/bin/env bash
# A titkositott titkok visszafejtese es letrehozasa a klaszterben.
#
# A CI SOSEM futtatja ezt: nincs visszafejto kulcsa (ADR-0005). Ez a lepes
# tudatosan kezi, egyszeri bootstrap.
set -euo pipefail
cd "$(dirname "$0")/.."

ENVIRONMENT="${1:-${ENV:-all}}"
SOURCE="deploy/secrets/app-secret.enc.yaml"

command -v sops >/dev/null 2>&1 || { echo "HIBA: a sops nincs telepitve." >&2; exit 1; }
command -v kubectl >/dev/null 2>&1 || { echo "HIBA: a kubectl nincs telepitve." >&2; exit 1; }

if [ ! -f "$SOURCE" ]; then
  echo "HIBA: nincs titkositott titok ($SOURCE)." >&2
  echo "  Futtasd eloszor: make secrets-init" >&2
  exit 1
fi

apply_to() {
  local env="$1" namespace="unitrack-$1" name
  case "$env" in
    dev)  name="unitrack-app" ;;
    prod) name="unitrack-app-prod" ;;
    *) echo "HIBA: ismeretlen kornyezet: $env" >&2; return 1 ;;
  esac

  kubectl get namespace "$namespace" >/dev/null 2>&1 || {
    echo "  A $namespace namespace nem letezik - futtasd: make cluster-up" >&2
    return 1
  }

  # A dev es a prod KULON Secret nevet hasznal: ez a kornyezet-elkulonites
  # egyik eleme. A nevet itt irjuk at, hogy egy titkositott forrasbol
  # mindket kornyezet kiszolgalhato legyen.
  sops --decrypt "$SOURCE" \
    | python3 -c "
import sys, yaml
doc = yaml.safe_load(sys.stdin)
doc['metadata']['name'] = '$name'
yaml.safe_dump(doc, sys.stdout, allow_unicode=True, sort_keys=False)
" \
    | kubectl apply -n "$namespace" -f -

  echo "  $namespace/$name letrejott"
}

case "$ENVIRONMENT" in
  all) apply_to dev; apply_to prod || true ;;
  *)   apply_to "$ENVIRONMENT" ;;
esac

# --------------------------------------------------------------------------- #
#  Grafana admin-jelszo
#
#  A kube-prometheus-stack ertekfajlja a `grafana-admin` Secretre hivatkozik,
#  hogy a jelszo NE az ertekfajlban legyen. Ezt itt hozzuk letre: veletlen
#  jelszoval, es csak egyszer irjuk ki.
# --------------------------------------------------------------------------- #
if kubectl get namespace observability >/dev/null 2>&1; then
  if kubectl -n observability get secret grafana-admin >/dev/null 2>&1; then
    echo "  observability/grafana-admin mar letezik"
  else
    GRAFANA_PW="${GRAFANA_PASSWORD:-$(openssl rand -hex 12 2>/dev/null || date +%s%N | sha256sum | cut -c1-24)}"
    kubectl -n observability create secret generic grafana-admin \
      --from-literal=admin-user=admin \
      --from-literal=admin-password="$GRAFANA_PW" >/dev/null
    echo "  observability/grafana-admin letrejott"
    echo "    Grafana belepes:  admin / ${GRAFANA_PW}"
    echo "    (Ez a jelszo csak most jelenik meg - jegyezd fel.)"
  fi
else
  echo "  (nincs observability namespace - a grafana-admin kimarad)"
fi

# --------------------------------------------------------------------------- #
#  GHCR pull-titok
#
#  Csak akkor kell, ha a klaszter PRIVAT GHCR-repobol tolti le a kepet.
#  Helyben epitett kepnel (k3d image import) nem szukseges, ezert ez a lepes
#  opcionalis: a GHCR_USER es GHCR_TOKEN kornyezeti valtozokbol dolgozik.
# --------------------------------------------------------------------------- #
if [ -n "${GHCR_USER:-}" ] && [ -n "${GHCR_TOKEN:-}" ]; then
  for namespace in unitrack-dev unitrack-prod; do
    kubectl get namespace "$namespace" >/dev/null 2>&1 || continue
    kubectl -n "$namespace" create secret docker-registry ghcr-pull \
      --docker-server=ghcr.io \
      --docker-username="$GHCR_USER" \
      --docker-password="$GHCR_TOKEN" \
      --dry-run=client -o yaml | kubectl apply -n "$namespace" -f - >/dev/null
    echo "  $namespace/ghcr-pull letrejott"
  done
else
  echo "  (ghcr-pull kimarad: allitsd be a GHCR_USER es GHCR_TOKEN valtozokat,"
  echo "   ha privat GHCR-repobol toltod a kepet)"
fi

echo
echo "A titok frissitese utan a podokat ujra kell inditani, hogy felvegyek:"
echo "  kubectl -n unitrack-dev rollout restart deploy/unitrack-api deploy/unitrack-worker"
