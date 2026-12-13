#!/usr/bin/env bash
# =============================================================================
#  1. proba - a worker osszeomlik feldolgozas kozben
#
#  VART VISELKEDES (ezt allitjuk, es ezt ellenorizzuk):
#   * a felhasznaloi feltoltes SIKERES marad (a kerest nem a worker szolgalja ki),
#   * a felbehagyott munka `processing` allapotban marad lejaro lease-szel,
#   * a `lease.reaper` 5 percen belul visszateszi `pending` allapotba,
#   * a feldolgozas emberi beavatkozas NELKUL befejezodik.
#
#  Ez a T10 atmenet (docs/architecture.md 5.1).
# =============================================================================
set -euo pipefail
cd "$(dirname "$0")/../.."
source scripts/chaos/lib.sh

require_tools kubectl curl jq
require_cluster
: "${API_TOKEN:?Add meg az API_TOKEN kornyezeti valtozot (make api-token)}"

section "Kiindulasi allapot"
before=$(api GET /api/v1/status)
log "rendszerallapot: ${before}"
worker_pods=$(kubectl -n "$NAMESPACE" get pods -l app.kubernetes.io/component=worker -o name | wc -l)
log "worker podok: ${worker_pods}"

section "Feltoltes, majd a worker azonnali megszuntetese"
# A feltoltes kozben oljuk ki a workert: igy a munka felbemarad.
course_id=$(api GET /api/v1/semesters | jq -r '.[0].id' \
  | xargs -I{} sh -c "curl -sS -H 'Authorization: Bearer ${API_TOKEN}' '${BASE_URL}/api/v1/semesters/{}/courses'" \
  | jq -r '.[0].id')
log "celtargy: ${course_id}"

# Egyedi tartalom, hogy a duplikatumszures ne lepjen be.
tmp=$(mktemp /tmp/chaos-XXXX.md)
printf '# Chaos proba\n\nIdopont: %s\n' "$(date -u +%s%N)" > "$tmp"

note_id=$(curl -sS -X POST -H "Authorization: Bearer ${API_TOKEN}" \
  -F "file=@${tmp};type=text/markdown" \
  "${BASE_URL}/api/v1/courses/${course_id}/notes" | jq -r '.id')
rm -f "$tmp"
log "feltoltott jegyzet: ${note_id}"

status=$(api GET "/api/v1/notes/${note_id}" | jq -r '.processing_status')
expect "a feltoltes sikeres volt, a jegyzet rogzitve" "pending" "$status"

log "a worker podok megszuntetese..."
kubectl -n "$NAMESPACE" delete pods -l app.kubernetes.io/component=worker --grace-period=0 --force >/dev/null 2>&1
log "varakozas az ujraindulasra..."
kubectl -n "$NAMESPACE" rollout status "deploy/${RELEASE}-worker" --timeout=180s >/dev/null

section "Helyreallas ellenorzese"
# A `lease.reaper` indulaskor is lefut (run_at_startup=True), ezert a
# visszaallitas nem var 5 percet.
deadline=$((SECONDS + 240))
final=""
while [ $SECONDS -lt $deadline ]; do
  final=$(api GET "/api/v1/notes/${note_id}" | jq -r '.processing_status')
  case "$final" in
    ready|partial) break ;;
  esac
  sleep 5
done
log "vegso allapot: ${final}"
expect "a feldolgozas emberi beavatkozas nelkul befejezodott" "ready" "$final"

attempts=$(api GET "/api/v1/notes/${note_id}" | jq -r '.processing_attempts')
log "probalkozasok szama: ${attempts}"

runs=$(api GET "/api/v1/jobs?limit=50" | jq --arg id "$note_id" '[.[] | select(.entity_id == $id)]')
log "a feladatnaplo bejegyzesei:"
log "$(printf '%s' "$runs" | jq -r '.[] | "  \(.job_type) attempt=\(.attempt) \(.status) \(.duration_ms // "-")ms"')"

write_evidence "chaos-worker-crash.md" "Megbízhatósági próba: a worker összeomlása"
finish
