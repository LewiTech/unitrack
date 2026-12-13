#!/usr/bin/env bash
# =============================================================================
#  3. proba - az adatbazis kiesese
#
#  VART VISELKEDES:
#   * a `/healthz` TOVABBRA IS 200-at ad (a liveness nem ellenorzi a
#     fuggosegeket - kulonben a podok ujrainditasi hurokba kerulnenek),
#   * a `/readyz` 503-at ad, es a pod kikerul a Service endpointjai kozul,
#   * az adatbazis visszaterese utan a keszenlet magatol helyreall,
#   * NINCS pod-ujrainditas a kieses miatt (ezt a restartCount igazolja).
#
#  Ez a harom probe szetvalasztasanak bizonyiteka (app/api/system.py).
# =============================================================================
set -euo pipefail
cd "$(dirname "$0")/../.."
source scripts/chaos/lib.sh

require_tools kubectl curl
require_cluster

section "Kiindulasi allapot"
restarts_before=$(kubectl -n "$NAMESPACE" get pods -l app.kubernetes.io/component=api \
  -o jsonpath='{.items[*].status.containerStatuses[0].restartCount}')
log "API pod ujrainditasok: ${restarts_before:-0}"
expect "a keszenlet rendben" "200" "$(curl -sS -o /dev/null -w '%{http_code}' "${BASE_URL}/readyz")"

section "Az adatbazis leallitasa"
kubectl -n "$NAMESPACE" scale statefulset "${RELEASE}-postgres" --replicas=0 >/dev/null
log "varakozas a pod megszunesere..."
kubectl -n "$NAMESPACE" wait --for=delete "pod/${RELEASE}-postgres-0" --timeout=120s >/dev/null 2>&1 || true
sleep 20

section "A vart viselkedes a kieses alatt"
health=$(curl -sS -o /dev/null -w '%{http_code}' "${BASE_URL}/healthz" || echo "000")
expect "a liveness TOVABBRA IS 200 (nem indit ujra podot)" "200" "$health"

ready=$(curl -sS -o /dev/null -w '%{http_code}' "${BASE_URL}/readyz" || echo "000")
expect "a keszenlet 503 (a pod nem kap forgalmat)" "503" "$ready"

ready_body=$(curl -sS "${BASE_URL}/readyz" || echo "{}")
log "keszenlet valasz: ${ready_body}"
expect_contains "a valasz megnevezi a degradalt fuggoseget" "database" "$ready_body"

section "Az adatbazis visszaallitasa"
kubectl -n "$NAMESPACE" scale statefulset "${RELEASE}-postgres" --replicas=1 >/dev/null
kubectl -n "$NAMESPACE" rollout status "statefulset/${RELEASE}-postgres" --timeout=180s >/dev/null

deadline=$((SECONDS + 180))
recovered="000"
while [ $SECONDS -lt $deadline ]; do
  recovered=$(curl -sS -o /dev/null -w '%{http_code}' "${BASE_URL}/readyz" || echo "000")
  [ "$recovered" = "200" ] && break
  sleep 5
done
expect "a keszenlet magatol helyreallt" "200" "$recovered"

restarts_after=$(kubectl -n "$NAMESPACE" get pods -l app.kubernetes.io/component=api \
  -o jsonpath='{.items[*].status.containerStatuses[0].restartCount}')
log "API pod ujrainditasok a proba utan: ${restarts_after:-0}"
expect "a kieses NEM valtott ki pod-ujrainditast" "${restarts_before:-0}" "${restarts_after:-0}"

write_evidence "chaos-database-outage.md" "Megbízhatósági próba: az adatbázis kiesése"
finish
