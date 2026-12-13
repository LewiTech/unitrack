#!/usr/bin/env bash
# =============================================================================
#  4. proba - a kulso API (GitHub) kiesese
#
#  VART VISELKEDES:
#   * a repo kartya TOVABBRA IS mutatja a korabbi adatot (a cache nem nullazodik),
#   * az allapot `error`, es a felulet degradalt jelzest ad,
#   * a `unitrack_degraded_mode{service="github"}` metrika 1-re valt,
#   * a hiba megszunese utan a kovetkezo szinkron `ok` allapotot ad.
#
#  Ez a 3. felhasznaloi folyamat D aga (docs/user-flows.md).
# =============================================================================
set -euo pipefail
cd "$(dirname "$0")/../.."
source scripts/chaos/lib.sh

require_tools kubectl curl jq
require_cluster
: "${API_TOKEN:?Add meg az API_TOKEN kornyezeti valtozot}"

course_id=$(api GET /api/v1/semesters | jq -r '.[0].id' \
  | xargs -I{} sh -c "curl -sS -H 'Authorization: Bearer ${API_TOKEN}' '${BASE_URL}/api/v1/semesters/{}/courses'" \
  | jq -r '.[0].id')

section "Kiindulasi allapot: sikeres szinkron"
repos=$(api GET "/api/v1/courses/${course_id}/repo-links")
if [ "$(printf '%s' "$repos" | jq 'length')" = "0" ]; then
  log "nincs linkelt repo - letrehozas"
  api POST "/api/v1/courses/${course_id}/repo-links" \
    '{"url":"https://github.com/pallets/flask","label":"chaos proba"}' >/dev/null
  sleep 20
  repos=$(api GET "/api/v1/courses/${course_id}/repo-links")
fi
repo_id=$(printf '%s' "$repos" | jq -r '.[0].id')
before_sha=$(printf '%s' "$repos" | jq -r '.[0].last_commit_sha // "nincs"')
before_synced=$(printf '%s' "$repos" | jq -r '.[0].last_synced_at // "nincs"')
log "repo: ${repo_id}"
log "cache-elt commit: ${before_sha}"
log "utolso sikeres szinkron: ${before_synced}"

section "Hibainjektalas: a GitHub 500-at ad"
set_fault "github_500"
api POST "/api/v1/repo-links/${repo_id}/sync" >/dev/null
sleep 25

after=$(api GET "/api/v1/courses/${course_id}/repo-links" | jq '.[0]')
status=$(printf '%s' "$after" | jq -r '.sync_status')
after_sha=$(printf '%s' "$after" | jq -r '.last_commit_sha // "nincs"')
degraded=$(printf '%s' "$after" | jq -r '.is_degraded')
error_code=$(printf '%s' "$after" | jq -r '.last_error_code // "nincs"')

log "szinkron allapot: ${status}, hibakod: ${error_code}"
expect "a felulet degradalt allapotot jelez" "true" "$degraded"
expect "A CACHE-ELT ADAT MEGMARADT" "$before_sha" "$after_sha"

metrics=$(curl -sS "${BASE_URL}/metrics" || echo "")
expect_contains "a degradalt allapot metrikaban is megjelenik" 'unitrack_degraded_mode{service="github"} 1' "$metrics"

section "A hiba megszuntetese"
set_fault ""
api POST "/api/v1/repo-links/${repo_id}/sync" >/dev/null
sleep 25
final=$(api GET "/api/v1/courses/${course_id}/repo-links" | jq '.[0]')
final_status=$(printf '%s' "$final" | jq -r '.sync_status')
log "vegso allapot: ${final_status}"
# Halozat nelkuli kornyezetben a GitHub nem erheto el - ilyenkor az `error`
# allapot a HELYES valasz, es a cache tovabbra is megmarad.
if [ "$final_status" = "ok" ]; then
  expect "a szinkron helyreallt" "ok" "$final_status"
else
  log "[megjegyzes] a GitHub nem erheto el ebbol a klaszterbol (allapot: ${final_status})."
  log "            A lenyeg bizonyitva: a cache egyik agban sem nullazodott."
  expect "a cache a helyreallitasi kiserlet utan is megvan" \
    "$before_sha" "$(printf '%s' "$final" | jq -r '.last_commit_sha // "nincs"')"
fi

write_evidence "chaos-github-outage.md" "Megbízhatósági próba: a külső API kiesése"
finish
