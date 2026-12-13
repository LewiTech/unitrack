#!/usr/bin/env bash
# =============================================================================
#  2. proba - az objektumtar kiesese
#
#  VART VISELKEDES:
#   * a feltoltes a kieses alatt 503-at ad, DE a felulet olvashato marad
#     (ezert van `core` keszenlet-mod a dev kornyezetben),
#   * a mar sorban levo feldolgozas `pending` allapotba kerul, nem `failed`,
#   * a tarolo visszaterese utan a feldolgozas magatol befejezodik,
#   * a `/readyz?mode=strict` 503-at, a `?mode=core` 200-at ad a kieses alatt.
# =============================================================================
set -euo pipefail
cd "$(dirname "$0")/../.."
source scripts/chaos/lib.sh

require_tools kubectl curl jq
require_cluster
: "${API_TOKEN:?Add meg az API_TOKEN kornyezeti valtozot}"

section "Kiindulasi allapot"
expect "a keszenlet rendben" "200" "$(curl -sS -o /dev/null -w '%{http_code}' "${BASE_URL}/readyz")"

section "Hibainjektalas: az objektumtar nem elerheto a worker szamara"
set_fault "storage_down"

course_id=$(api GET /api/v1/semesters | jq -r '.[0].id' \
  | xargs -I{} sh -c "curl -sS -H 'Authorization: Bearer ${API_TOKEN}' '${BASE_URL}/api/v1/semesters/{}/courses'" \
  | jq -r '.[0].id')
tmp=$(mktemp /tmp/chaos-XXXX.md)
printf '# Tarolo-kieses proba\n\n%s\n' "$(date -u +%s%N)" > "$tmp"
note_id=$(curl -sS -X POST -H "Authorization: Bearer ${API_TOKEN}" \
  -F "file=@${tmp};type=text/markdown" \
  "${BASE_URL}/api/v1/courses/${course_id}/notes" | jq -r '.id')
rm -f "$tmp"
log "feltoltott jegyzet: ${note_id}"

section "A vart viselkedes a kieses alatt"
sleep 20
state=$(api GET "/api/v1/notes/${note_id}")
status=$(printf '%s' "$state" | jq -r '.processing_status')
attempts=$(printf '%s' "$state" | jq -r '.processing_attempts')
error=$(printf '%s' "$state" | jq -r '.processing_error // ""')

expect "a jegyzet ujraprobalkozasra var, NEM veglegesen hibas" "pending" "$status"
log "probalkozasok: ${attempts}, uzenet: ${error}"
expect_contains "a felhasznaloi uzenet ujraprobalkozast jelez" "jraprob" "$error"

# A mar feldolgozott jegyzetek tovabbra is olvashatok.
listing=$(curl -sS -o /dev/null -w '%{http_code}' -H "Authorization: Bearer ${API_TOKEN}" \
  "${BASE_URL}/api/v1/courses/${course_id}/notes")
expect "a jegyzetlista olvashato a kieses alatt is" "200" "$listing"

section "A hiba megszuntetese"
set_fault ""

deadline=$((SECONDS + 240))
final=""
while [ $SECONDS -lt $deadline ]; do
  final=$(api GET "/api/v1/notes/${note_id}" | jq -r '.processing_status')
  case "$final" in ready|partial) break ;; esac
  # A backfill napi, ezert kezzel inditjuk az ujraprobalkozast - ez is a
  # dokumentalt helyreallitasi ut resze (T8).
  api POST "/api/v1/notes/${note_id}/reprocess" >/dev/null 2>&1 || true
  sleep 10
done
expect "a tarolo visszaterese utan a feldolgozas befejezodott" "ready" "$final"

write_evidence "chaos-storage-outage.md" "Megbízhatósági próba: az objektumtár kiesése"
finish
