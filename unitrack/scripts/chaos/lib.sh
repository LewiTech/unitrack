#!/usr/bin/env bash
# Kozos segedfunkciok a hibainjektalasi probakhoz.
#
# Minden proba UGYANAZT a szerkezetet koveti:
#   1. kiindulasi allapot rogzitese,
#   2. hiba bevezetese,
#   3. a VART viselkedes ellenorzese (nem az, hogy "nem omlott ossze"),
#   4. a hiba megszuntetese,
#   5. a helyreallas ellenorzese,
#   6. bizonyitek kiirasa a docs/evidence/ ala.
#
# A 3. lepes a lenyeg: egy megbizhatosagi proba akkor er valamit, ha elore
# megmondjuk, minek KELL tortennie - kulonben csak nezzuk, mi tortenik.

set -euo pipefail

NAMESPACE="${NAMESPACE:-unitrack-dev}"
RELEASE="${RELEASE:-unitrack}"
EVIDENCE_DIR="${EVIDENCE_DIR:-docs/evidence}"
BASE_URL="${BASE_URL:-http://unitrack.dev.localhost:8080}"

PASS=0
FAIL=0
LOG=""

log() {
  local line="$*"
  echo "  $line"
  LOG="${LOG}${line}"$'\n'
}

section() {
  echo
  echo "--- $* ---"
  LOG="${LOG}"$'\n'"### $*"$'\n'
}

expect() {
  # expect "<leiras>" "<vart>" "<kapott>"
  local description="$1" expected="$2" actual="$3"
  if [ "$expected" = "$actual" ]; then
    log "[ok]   ${description}: ${actual}"
    PASS=$((PASS + 1))
  else
    log "[HIBA] ${description}: ${actual} (vart: ${expected})"
    FAIL=$((FAIL + 1))
  fi
}

expect_contains() {
  local description="$1" needle="$2" haystack="$3"
  if printf '%s' "$haystack" | grep -q "$needle"; then
    log "[ok]   ${description}"
    PASS=$((PASS + 1))
  else
    log "[HIBA] ${description}: nem tartalmazza '${needle}'"
    FAIL=$((FAIL + 1))
  fi
}

require_tools() {
  for tool in "$@"; do
    command -v "$tool" >/dev/null 2>&1 || {
      echo "HIBA: a '$tool' nincs telepitve - a proba nem futtathato." >&2
      exit 1
    }
  done
}

require_cluster() {
  kubectl get namespace "$NAMESPACE" >/dev/null 2>&1 || {
    echo "HIBA: a $NAMESPACE namespace nem elerheto." >&2
    echo "  Futtasd eloszor: make cluster-up && make deploy-dev" >&2
    exit 1
  }
}

# Hibainjektalas be/ki a Deployment kornyezeti valtozojan keresztul.
# Miert nem a Helm ertekfajlon? Mert a proba atmeneti: nem akarjuk, hogy a
# GitOps allapot valtozzon, es a probak utan automatikusan helyreall.
set_fault() {
  local faults="$1"
  log "hibainjektalas: ${faults:-<nincs>}"
  kubectl -n "$NAMESPACE" set env "deploy/${RELEASE}-worker" \
    "UNITRACK_FAULT_INJECT=${faults}" >/dev/null
  kubectl -n "$NAMESPACE" rollout status "deploy/${RELEASE}-worker" --timeout=120s >/dev/null
}

api() {
  # api <metodus> <utvonal> [adat]
  local method="$1" path="$2" data="${3:-}"
  if [ -n "$data" ]; then
    curl -sS -X "$method" -H "Authorization: Bearer ${API_TOKEN}" \
      -H "Content-Type: application/json" -d "$data" "${BASE_URL}${path}"
  else
    curl -sS -X "$method" -H "Authorization: Bearer ${API_TOKEN}" "${BASE_URL}${path}"
  fi
}

write_evidence() {
  # write_evidence <fajlnev> <cim>
  local filename="$1" title="$2"
  mkdir -p "$EVIDENCE_DIR"
  local path="${EVIDENCE_DIR}/${filename}"
  {
    echo "# ${title}"
    echo
    echo "> **Generált bizonyíték.** Ezt a fájlt a \`${0##*/}\` szkript írta."
    echo "> Újrajátszás: \`bash ${0#./}\`"
    echo
    echo "| | |"
    echo "|---|---|"
    echo "| Futtatás ideje | $(date -u +'%Y-%m-%d %H:%M:%S UTC') |"
    echo "| Környezet | \`${NAMESPACE}\` |"
    echo "| Kiadás | $(kubectl -n "$NAMESPACE" get deploy "${RELEASE}-api" -o jsonpath='{.metadata.annotations.unitrack\.io/release}' 2>/dev/null || echo 'n/a') |"
    echo "| Ellenőrzések | ${PASS} rendben, ${FAIL} hibás |"
    echo
    echo '```'
    printf '%s' "$LOG"
    echo '```'
  } > "$path"
  echo
  echo "A bizonyitek kiirva: $path"
}

finish() {
  echo
  if [ "$FAIL" -eq 0 ]; then
    echo "A proba RENDBEN: ${PASS} ellenorzes."
    return 0
  fi
  echo "A proba ELBUKOTT: ${FAIL} hiba, ${PASS} rendben."
  return 1
}
