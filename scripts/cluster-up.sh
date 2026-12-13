#!/usr/bin/env bash
# k3d klaszter + platform egy paranccsal (OpenTofu 1. es 2. reteg).
set -euo pipefail
cd "$(dirname "$0")/.."

ENV_DIR="infra/tofu"
for tool in k3d kubectl helm tofu; do
  command -v "$tool" >/dev/null 2>&1 || {
    echo "HIBA: a '$tool' nincs telepitve. Futtasd: make tools-check" >&2
    exit 1
  }
done

echo "1/5  OpenTofu inicializalas"
tofu -chdir="$ENV_DIR" init -upgrade

echo "2/5  Terv"
tofu -chdir="$ENV_DIR" plan -out=tfplan

echo "3/5  Alkalmazas (klaszter + platform)"
tofu -chdir="$ENV_DIR" apply -auto-approve tfplan
rm -f "$ENV_DIR/tfplan"

echo "4/5  Kimenetek"
tofu -chdir="$ENV_DIR" output

KUBECONFIG_PATH=$(tofu -chdir="$ENV_DIR" output -raw kubeconfig_path)

# --------------------------------------------------------------------------- #
#  Argo CD bootstrap
#
#  Ez az EGYETLEN hely, ahol kezzel alkalmazunk eroforrast a klaszterbe:
#  az AppProject es a gyoker Application. Onnantol mindent az Argo CD telepit
#  a Gitbol (app-of-apps) - ez a GitOps hatara.
#
#  Enelkul a klaszterben fut egy Argo CD, de nulla Applicationnel.
# --------------------------------------------------------------------------- #
echo
echo "5/5  Argo CD bootstrap (AppProject + gyoker Application)"
if grep -q "LewiTech/unitrack" deploy/argocd/apps/root.yaml; then
  echo "  FIGYELEM: a deploy/argocd/ fajlokban meg az OWNER helyorzo all."
  echo "  Az Argo CD nem tudja klonozni a repot, amig ezt at nem irod:"
  echo "    sed -i 's|LewiTech/unitrack|<felhasznalonev>/unitrack|g' \\"
  echo "      \$(grep -rl 'LewiTech/unitrack' deploy/ .github/ observability/)"
  echo "  A bootstrapot kihagyom."
else
  KUBECONFIG="$KUBECONFIG_PATH" kubectl apply -f deploy/argocd/projects/unitrack.yaml
  KUBECONFIG="$KUBECONFIG_PATH" kubectl apply -f deploy/argocd/apps/root.yaml
  echo "  kesz - az Argo CD innentol a Gitbol szinkronizal"
fi
cat <<INFO

A klaszter kesz. A kovetkezo lepesek:

  export KUBECONFIG=${KUBECONFIG_PATH}
  make secrets-apply          # a SOPS-titkok klaszterbe juttatasa
  kubectl -n argocd get applications

Az Argo CD jelszava:
  kubectl -n argocd get secret argocd-initial-admin-secret \
    -o jsonpath='{.data.password}' | base64 -d; echo

INFO
