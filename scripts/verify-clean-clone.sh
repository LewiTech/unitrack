#!/usr/bin/env bash
# A KOTELEZO reprodukalhatosagi feltetel ellenorzese.
#
# "A projekt tiszta kornyezetben reprodukalhato legyen" - ezt a szkript
# ugy ellenorzi, hogy FRISS KLONT keszít egy ideiglenes konyvtarba, es ott
# futtatja a teljes indulasi utat. Igy kiderul, ha valami csak a fejlesztoi
# gepen levo, nem commitolt fajl miatt mukodik.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
WORKDIR=$(mktemp -d /tmp/unitrack-verify-XXXXXX)
EVIDENCE="${REPO_ROOT}/docs/evidence/reproducibility.md"

# ---------------------------------------------------------------------------
#  ELKULONITES - ez nem opcionalis.
#
#  A Docker Compose a projektnevet a KONYVTARNEVBOL kepzi. A klon konyvtara
#  szinten "unitrack", igy a klon `make up`-ja a fejlesztoi gepen MAR FUTO
#  stack konteneriet es KOTETEIT venne at: a regi jelszoval inicializalt
#  pgdata miatt a migracio elhasalna, a takaritas `down -v`-je pedig
#  TOROLNE a fejlesztoi adatbazist.
#
#  Ezert a vizsgalat sajat projektnevet es sajat portokat kap.
# ---------------------------------------------------------------------------
export COMPOSE_PROJECT_NAME="unitrack-verify-$$"
VERIFY_API_PORT=${VERIFY_API_PORT:-18000}
VERIFY_PG_PORT=${VERIFY_PG_PORT:-15432}
VERIFY_REDIS_PORT=${VERIFY_REDIS_PORT:-16379}
VERIFY_S3_PORT=${VERIFY_S3_PORT:-19000}
VERIFY_S3_ADMIN_PORT=${VERIFY_S3_ADMIN_PORT:-19333}
VERIFY_BASE="http://localhost:${VERIFY_API_PORT}"
LOG=""
PASS=0; FAIL=0

cleanup() {
  cd /
  if [ "${KEEP:-0}" != "1" ]; then
    ( cd "$WORKDIR/unitrack" 2>/dev/null && docker compose down -v >/dev/null 2>&1 ) || true
    rm -rf "$WORKDIR"
  else
    echo "A munkakonyvtar megmaradt: $WORKDIR"
  fi
}
trap cleanup EXIT

note() { echo "  $*"; LOG="${LOG}$*"$'\n'; }
step() { echo; echo "=== $* ==="; LOG="${LOG}"$'\n'"=== $* ==="$'\n'; }
check() {
  if [ "$2" = "$3" ]; then note "[ok]   $1"; PASS=$((PASS+1));
  else note "[HIBA] $1 (kapott: $3, vart: $2)"; FAIL=$((FAIL+1)); fi
}

step "1/6  Friss klon"
# FONTOS: a klon a COMMITOLT allapotot masolja. Ha van commitolatlan
# valtozas, az NEM kerul bele - ilyenkor a vizsgalat nem azt ellenorzi,
# amit a javito latni fog. Ezert elore szolunk.
DIRTY=$(git -C "$REPO_ROOT" status --porcelain | wc -l)
if [ "$DIRTY" -ne 0 ]; then
  echo
  echo "  FIGYELEM: $DIRTY commitolatlan valtozas van."
  echo "  A friss klon a commitolt allapotot masolja, tehat ezeket NEM tartalmazza."
  echo "  Commitold oket, majd futtasd ujra - kulonben ez a vizsgalat felrevezet."
  echo
  git -C "$REPO_ROOT" status --short | head -10 | sed 's/^/    /'
  [ "$DIRTY" -gt 10 ] && echo "    ... es meg $((DIRTY - 10)) tovabbi"
  echo
  if [ "${VERIFY_ALLOW_DIRTY:-0}" != "1" ]; then
    echo "  Megszakitva. (Ha tudatosan igy akarod: VERIFY_ALLOW_DIRTY=1 make verify)"
    exit 2
  fi
  echo "  VERIFY_ALLOW_DIRTY=1 - folytatom, de a fentiek nelkul."
fi
# A `--no-hardlinks` kotelezo: a `--local` alapbol hardlinkel, az pedig
# fajlrendszerek kozott nem mukodik ("Invalid cross-device link") - a /tmp
# gyakran kulon eszkozon (tmpfs) van.
git -C "$REPO_ROOT" clone --quiet --local --no-hardlinks . "$WORKDIR/unitrack"
cd "$WORKDIR/unitrack"
note "klon: $WORKDIR/unitrack"
note "commit: $(git rev-parse --short HEAD)"
FILES=$(git ls-files | wc -l)
note "verziokezelt fajlok: $FILES"

step "2/6  Nincs valodi titok a repoban"
if git ls-files | grep -qx ".env"; then
  check "a .env nincs verziokezelve" "nincs" "VAN"
else
  check "a .env nincs verziokezelve" "nincs" "nincs"
fi
# FONTOS: a `|| true` nem lazasag. A `grep` NULLA TALALATNAL 1-et ad vissza -
# vagyis a JO eset -, es a `set -o pipefail` miatt ez megolne a szkriptet.
LEAKS=$(
  { grep -rInE "(password|secret|token|api[_-]?key)[[:space:]]*[=:][[:space:]]*['\"][A-Za-z0-9/+_-]{16,}" \
      --include="*.py" --include="*.yml" --include="*.yaml" --include="*.toml" --include="*.md" \
      --exclude-dir=.venv --exclude-dir=.git --exclude-dir=node_modules \
      . 2>/dev/null || true; } \
  | { grep -viE "CHANGE_ME|example|teszt|test|minta|ci-only-not-a-real|ci-access-key|ci-secret-key|unitrack-local-dev|insecure-local" || true; } \
  | wc -l
)
check "nincs gyanus, kemenyen beirt titok" "0" "$LEAKS"

step "3/6  Kornyezet elokeszitese (make bootstrap)"
if make bootstrap >/tmp/verify-bootstrap.log 2>&1; then
  note "[ok]   make bootstrap"
  PASS=$((PASS+1))
  # `|| true`: ha a bootstrap nem irt ki jelszot (mar letezo .env), a grep
  # 1-et adna, es a `set -o pipefail` megolne a szkriptet.
  { grep -E "jelszo:|e-mail:" /tmp/verify-bootstrap.log || true; } \
    | sed 's/^/       /' | while read -r line; do note "$line"; done
else
  note "[HIBA] make bootstrap elbukott"
  tail -20 /tmp/verify-bootstrap.log
  FAIL=$((FAIL+1))
fi
check "a .env letrejott" "van" "$([ -f .env ] && echo van || echo nincs)"
check "a .local/s3.json letrejott" "van" "$([ -f .local/s3.json ] && echo van || echo nincs)"

# A vizsgalat sajat portokat hasznal, hogy ne utkozzon a fejlesztoi stackkel.
# Cserelunk, nem hozzafuzunk: a kulcsok mar szerepelnek a .env-ben, es nem
# akarunk a duplikalt bejegyzesek feloldasi sorrendjere epiteni.
set_env_var() {
  local key="$1" value="$2"
  if grep -q "^${key}=" .env; then
    sed -i.bak "s|^${key}=.*|${key}=${value}|" .env && rm -f .env.bak
  else
    echo "${key}=${value}" >> .env
  fi
}
set_env_var API_PORT "$VERIFY_API_PORT"
set_env_var POSTGRES_PORT "$VERIFY_PG_PORT"
set_env_var REDIS_PORT "$VERIFY_REDIS_PORT"
set_env_var S3_PORT "$VERIFY_S3_PORT"
set_env_var S3_ADMIN_PORT "$VERIFY_S3_ADMIN_PORT"
note "       elkulonitve: projekt=${COMPOSE_PROJECT_NAME}, api port=${VERIFY_API_PORT}"

step "4/6  Statikus ellenorzok"
# A klon SAJAT kornyezetet hasznaljuk, amit az elozo lepes keszitett: a
# check.py-nak jinja2, pyyaml es python-hcl2 kell, ami a rendszer-pythonban
# altalaban nincs meg. (Korabban ez a lepes a bootstrap ELOTT futott, es
# ezert hamis hibat jelzett.)
CHECK_PY=""
if [ -x .venv/bin/python ]; then
  CHECK_PY=".venv/bin/python"
elif command -v uv >/dev/null 2>&1; then
  CHECK_PY="uv run python"
fi
if [ -n "$CHECK_PY" ]; then
  if $CHECK_PY scripts/check.py >/tmp/verify-check.log 2>&1; then
    note "[ok]   scripts/check.py (template, helm, tofu, kornyezetek, SLO)"
    PASS=$((PASS+1))
  else
    note "[HIBA] scripts/check.py - lasd /tmp/verify-check.log"
    sed 's/^/       /' /tmp/verify-check.log | tail -10 | while read -r line; do note "$line"; done
    FAIL=$((FAIL+1))
  fi
else
  note "[info] nincs .venv es nincs uv - a statikus ellenorzok kihagyva"
fi

step "5/6  A teljes stack inditasa (make up)"
if command -v docker >/dev/null 2>&1 && docker info >/dev/null 2>&1; then
  if make up API="$VERIFY_BASE" >/tmp/verify-up.log 2>&1; then
    note "[ok]   make up"
    PASS=$((PASS+1))
  else
    note "[HIBA] make up elbukott"
    tail -30 /tmp/verify-up.log
    FAIL=$((FAIL+1))
  fi

  step "6/6  Fustteszt"
  if BASE="$VERIFY_BASE" make smoke >/tmp/verify-smoke.log 2>&1; then
    note "[ok]   make smoke"
    PASS=$((PASS+1))
    # A `grep -c` NULLA talalatnal is 1-es kilepest ad - innen a `|| true`.
    OKCOUNT=$({ grep -cE "^\s+\[ok\]" /tmp/verify-smoke.log || true; } | tail -1)
    note "       ${OKCOUNT:-0} ellenorzes rendben"
  else
    note "[HIBA] make smoke elbukott"
    tail -30 /tmp/verify-smoke.log
    FAIL=$((FAIL+1))
  fi
else
  note "[kihagy] a Docker nem elerheto - a futtatasi ellenorzesek kimaradnak"
fi

mkdir -p "$(dirname "$EVIDENCE")"
{
  echo "# Reprodukálhatóság tiszta környezetben"
  echo
  echo "> **Generált bizonyíték.** Ezt a fájlt a \`scripts/verify-clean-clone.sh\` írta."
  echo "> Újrajátszás: \`make verify\`"
  echo
  echo "A beadás **kötelező feltétele**, hogy a projekt tiszta környezetben"
  echo "reprodukálható legyen. A szkript ezért friss klónt készít egy ideiglenes"
  echo "könyvtárba, és ott futtatja a teljes indulási utat — így kiderül, ha"
  echo "valami csak a fejlesztői gépen lévő, nem commitolt fájl miatt működik."
  echo
  echo "| | |"
  echo "|---|---|"
  echo "| Futtatás ideje | $(date -u +'%Y-%m-%d %H:%M:%S UTC') |"
  echo "| Commit | \`$(git rev-parse --short HEAD)\` |"
  echo "| Verziókezelt fájlok | ${FILES} |"
  echo "| Ellenőrzések | ${PASS} rendben, ${FAIL} hibás |"
  echo
  echo "## Eljárás és eredmény"
  echo
  echo '```'
  printf '%s' "$LOG"
  echo '```'
} > "$EVIDENCE"

echo
echo "A bizonyitek kiirva: $EVIDENCE"
if [ "$FAIL" -eq 0 ]; then
  echo "A REPRODUKCIO RENDBEN: ${PASS} ellenorzes."
else
  echo "A REPRODUKCIO ELBUKOTT: ${FAIL} hiba." >&2
  exit 1
fi
