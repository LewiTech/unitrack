#!/usr/bin/env bash
# Kiadas egy kornyezetre - GitOps uton.
#
# Ez a szkript NEM telepit kozvetlenul: az Argo CD-t keri meg a Gitben levo
# kivant allapot szinkronizalasara. A kulonbseg lenyeges: a klaszter allapota
# igy mindig egy git commitra vezetheto vissza (ADR-0004).
set -euo pipefail
cd "$(dirname "$0")/.."

ENVIRONMENT="${1:-dev}"
APP="unitrack-${ENVIRONMENT}"

command -v kubectl >/dev/null 2>&1 || { echo "HIBA: nincs kubectl" >&2; exit 1; }

case "$ENVIRONMENT" in
  dev|prod) ;;
  *) echo "HIBA: ismeretlen kornyezet: $ENVIRONMENT (dev|prod)" >&2; exit 1 ;;
esac

if [ "$ENVIRONMENT" = "prod" ]; then
  cat <<WARN

  A PROD kiadas tudatos dontes.

  Ellenorizd a kiadas elott:
    * a dev kornyezet ugyanezzel a valtozattal mukodik,
    * a CI minden kapuja zold,
    * a kep alairasa ellenorizve (cosign verify),
    * a prod ertekfajl image digestje a kivant valtozatra mutat.

WARN
  read -r -p "  Folytatod? (igen/nem) " answer
  [ "$answer" = "igen" ] || { echo "Megszakitva."; exit 1; }
fi

echo "A kivant allapot ellenorzese a Gitben"
git -C . status --porcelain "deploy/environments/${ENVIRONMENT}/values.yaml" | grep . && {
  echo "FIGYELEM: a(z) ${ENVIRONMENT} ertekfajl nincs commitolva."
  echo "          Az Argo CD a Gitben levo allapotot szinkronizalja, nem a helyit."
}

if command -v argocd >/dev/null 2>&1; then
  echo "Szinkronizalas (argocd CLI)"
  argocd app sync "$APP" --timeout 600
  argocd app wait "$APP" --health --timeout 600
else
  echo "Szinkronizalas (kubectl annotacio)"
  kubectl -n argocd patch application "$APP" --type merge \
    -p '{"operation":{"initiatedBy":{"username":"make-deploy"},"sync":{"revision":"HEAD"}}}'
  echo "Varakozas a szinkronizalasra..."
  for _ in $(seq 1 60); do
    state=$(kubectl -n argocd get application "$APP" \
      -o jsonpath='{.status.sync.status}/{.status.health.status}' 2>/dev/null || echo "?")
    echo "  allapot: $state"
    [ "$state" = "Synced/Healthy" ] && break
    sleep 10
  done
fi

echo
kubectl -n "unitrack-${ENVIRONMENT}" get deploy,pods
echo
echo "Kiadastortenet:  helm -n unitrack-${ENVIRONMENT} history unitrack"
