#!/usr/bin/env bash
# Visszaallitas az elozo valtozatra - ES a bizonyitek kiirasa.
#
# Ket ut van, es a kulonbseg lenyeges:
#   1. GitOps ut (`git revert`): a kivant allapot valtozik, tehat az
#      Argo CD nem fogja visszahuzni. EZ A HELYES ut.
#   2. `helm rollback`: azonnali, de a Gitben levo kivant allapottal
#      szembemegy - a kovetkezo Argo CD szinkronizalas visszaallitja az
#      uj (hibas) valtozatot. CSAK surgos esetben, a git revert elott.
#
# Ez a szkript a 2. utat jarja (surgos), es FIGYELMEZTET az 1. szuksegessegere.
set -euo pipefail
cd "$(dirname "$0")/.."

ENVIRONMENT="${1:-dev}"
NAMESPACE="unitrack-${ENVIRONMENT}"
RELEASE="unitrack"
BASE_URL="${BASE_URL:-http://unitrack.${ENVIRONMENT}.localhost:8080}"
EVIDENCE="docs/evidence/rollback.md"

command -v helm >/dev/null 2>&1 || { echo "HIBA: nincs helm" >&2; exit 1; }

LOG=""
note() { echo "  $*"; LOG="${LOG}$*"$'\n'; }

echo "Visszaallitas: ${NAMESPACE}"
echo
echo "Kiadastortenet:"
helm -n "$NAMESPACE" history "$RELEASE" | tee /tmp/helm-history.txt
LOG="${LOG}$(cat /tmp/helm-history.txt)"$'\n\n'

CURRENT=$(helm -n "$NAMESPACE" list -o json | python3 -c "
import json,sys
for item in json.load(sys.stdin):
    if item['name'] == '$RELEASE':
        print(item['revision']); break
")
TARGET="${2:-$((CURRENT - 1))}"

if [ "$TARGET" -lt 1 ]; then
  echo "HIBA: nincs korabbi kiadas, amire visszaallhatnank." >&2
  exit 1
fi

note "jelenlegi kiadas: #${CURRENT}"
note "cel kiadas:       #${TARGET}"

BEFORE_IMAGE=$(kubectl -n "$NAMESPACE" get deploy "${RELEASE}-api" \
  -o jsonpath='{.spec.template.spec.containers[0].image}')
note "jelenlegi kep: ${BEFORE_IMAGE}"

echo
echo "Visszaallitas folyamatban..."
START=$(date +%s)
helm -n "$NAMESPACE" rollback "$RELEASE" "$TARGET" --wait --timeout 5m
END=$(date +%s)
note "a visszaallitas $((END - START)) masodpercig tartott"

AFTER_IMAGE=$(kubectl -n "$NAMESPACE" get deploy "${RELEASE}-api" \
  -o jsonpath='{.spec.template.spec.containers[0].image}')
note "visszaallitott kep: ${AFTER_IMAGE}"

READY=$(curl -sS -o /dev/null -w '%{http_code}' "${BASE_URL}/readyz" 2>/dev/null || echo "000")
VERSION=$(curl -sS "${BASE_URL}/version" 2>/dev/null || echo "{}")
note "keszenlet a visszaallitas utan: ${READY}"
note "a futo valtozat: ${VERSION}"

RESTARTS=$(kubectl -n "$NAMESPACE" get pods -l app.kubernetes.io/component=api \
  -o jsonpath='{.items[*].status.containerStatuses[0].restartCount}')
note "pod-ujrainditasok: ${RESTARTS:-0}"

mkdir -p docs/evidence
{
  echo "# Verzióváltás és visszaállítás"
  echo
  echo "> **Generált bizonyíték.** Ezt a fájlt a \`scripts/rollback.sh\` írta."
  echo "> Újrajátszás: \`make rollback ENV=${ENVIRONMENT}\`"
  echo
  echo "| | |"
  echo "|---|---|"
  echo "| Futtatás ideje | $(date -u +'%Y-%m-%d %H:%M:%S UTC') |"
  echo "| Környezet | \`${NAMESPACE}\` |"
  echo "| Kiadás | #${CURRENT} → #${TARGET} |"
  echo "| Idő | $((END - START)) s |"
  echo "| Készenlét utána | ${READY} |"
  echo
  echo "## Eljárás és eredmény"
  echo
  echo '```'
  printf '%s' "$LOG"
  echo '```'
  echo
  echo "## A két visszaállítási út"
  echo
  echo "| Út | Mikor | Következmény |"
  echo "|---|---|---|"
  echo "| \`git revert\` + Argo CD sync | **ez a helyes** | a kívánt állapot változik, az Argo CD nem húzza vissza |"
  echo "| \`helm rollback\` | sürgős eset | azonnali, de a Gitben lévő állapottal szembemegy |"
  echo
  echo "Ez a próba a **sürgős** utat járta. Ezért a következő lépés kötelező:"
  echo
  echo '```bash'
  echo "git revert <a hibás kiadás commitja>"
  echo "git push"
  echo "# az Argo CD ebből szinkronizál, és a kívánt állapot újra egyezik a klaszterrel"
  echo '```'
  echo
  echo "Enélkül az Argo CD a következő szinkronizálásnál visszaállítaná a hibás"
  echo "változatot — a \`selfHeal\` pontosan erre van."
} > "$EVIDENCE"

cat <<WARN

A bizonyitek kiirva: $EVIDENCE

  FIGYELEM: a \`helm rollback\` a Gitben levo kivant allapottal SZEMBEMEGY.
  Az Argo CD a kovetkezo szinkronizalasnal visszaallitana a hibas valtozatot.

  A kovetkezo lepes kotelezo:
    git revert <a hibas kiadas commitja>
    git push

WARN
