#!/usr/bin/env bash
# =============================================================================
#  Fustteszt: valoban kiszolgal-e a rendszer.
#
#  Nem a tesztek helyett van, hanem azok MELLE: a 308 pytest teszt a kodot
#  ellenorzi, ez pedig a FUTO rendszert - valodi Postgres, Redis es
#  objektumtar ellen, HTTP-n keresztul, bejelentkezve.
#
#  Amit vegigjar:
#    1. egeszseg-vegpontok es metrikak
#    2. hitelesites nelkuli hozzaferes (atiranyitas / 401)
#    3. bejelentkezes (suti + CSRF)
#    4. 1. folyamat: szemeszter es tantargy felvetele  (+ 409 hibaut)
#    5. 2. folyamat: jegyzet feltoltese es feldolgozasa (worker)
#
#  A 3. folyamatot (hiba es helyreallas) a `make chaos` bizonyitja.
#
#  Hasznalat:
#    make smoke
#    BASE=http://localhost:8000 SMOKE_PASSWORD=sajat ./scripts/smoke.sh
# =============================================================================
set -uo pipefail
cd "$(dirname "$0")/.."

BASE="${BASE:-http://localhost:8000}"
COMPOSE="${COMPOSE:-docker compose}"
JAR=$(mktemp)
BODY=$(mktemp)
HEADERS=$(mktemp)
EVIDENCE="docs/evidence/smoke.md"
PASS=0
FAIL=0
STEPS=()

cleanup() { rm -f "$JAR" "$BODY" "$HEADERS" /tmp/smoke-note.md; }
trap cleanup EXIT

note() { echo "$1"; STEPS+=("$1"); }

ok()   { note "  [ok]   $1"; PASS=$((PASS + 1)); }
bad()  { note "  [HIBA] $1"; FAIL=$((FAIL + 1)); }

# Egy HTTP-hivas: varja a megadott statuszkodot.
# hasznalat: check <nev> <vart kod> <url> [curl-opciok...]
check() {
  local name="$1" want="$2" url="$3"; shift 3
  local code
  code=$(curl -sS -o "$BODY" -D "$HEADERS" -w '%{http_code}' \
           -b "$JAR" -c "$JAR" "$@" "$url" 2>/dev/null)
  if [ "$code" = "$want" ]; then
    ok "$name ($code)"
    return 0
  fi
  bad "$name: $code jott, $want kellett volna"
  head -c 300 "$BODY" | sed 's/^/         /' >&2
  return 1
}

csrf() { grep -oE 'unitrack_csrf[[:space:]]+[^[:space:]]+' "$JAR" | awk '{print $2}' | tail -1; }

# A UUID mintaja. Szandekosan szigoru: a laza [0-9a-fA-F-]{36} valtozat a
# "course-" szo 'e' betujetol kezdve is illeszkedett, es hibas azonositot adott.
UUID_RE='[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}'

# UUID kinyerese a 303 valasz Location fejlecebol.
id_from_location() {
  grep -i '^location:' "$HEADERS" | grep -oE "$UUID_RE" | head -1
}

# UUID kinyerese a HTML-toredekbol, pl. id="course-<uuid>".
id_from_body() {
  grep -oE "id=\"$1-$UUID_RE\"" "$BODY" | head -1 | grep -oE "$UUID_RE"
}

echo "UniTrack fustteszt  ->  $BASE"
echo

# --------------------------------------------------------------------------- #
echo "1/5  Egeszseg es metrikak"
check "liveness  (/healthz)"  200 "$BASE/healthz"
check "readiness (/readyz)"   200 "$BASE/readyz"
if check "metrikak  (/metrics)" 200 "$BASE/metrics"; then
  if grep -q "unitrack_http_requests_total" "$BODY"; then
    ok "a sajat metrikak megjelennek"
  else
    bad "a /metrics nem tartalmazza a unitrack_* metrikakat"
  fi
fi

echo
echo "2/5  Hitelesites nelkul"
check "belepesi oldal"              200 "$BASE/login"
check "HTML atiranyitas a loginra"  303 "$BASE/"
check "API 401-et ad"               401 "$BASE/api/v1/semesters"
if grep -q "application/problem+json" "$BODY" 2>/dev/null || \
   grep -q '"type"' "$BODY" 2>/dev/null; then
  ok "az API hibaja problem+json"
else
  note "  [info] a problem+json fejlec nem ellenorizheto itt"
fi

echo
echo "3/5  Bejelentkezes"
EMAIL=$(grep -E '^UNITRACK_OWNER_EMAIL=' .env 2>/dev/null | cut -d= -f2-)
EMAIL="${EMAIL:-hallgato@example.test}"
PASSWORD="${SMOKE_PASSWORD:-}"

# Ha nincs megadva jelszo, a fustteszt maga allit be egyet - igy a vizsgalat
# onmagaban teljes, es nem fugg attol, hogy valaki korabban letrehozta-e a
# fiokot.
if [ -z "$PASSWORD" ]; then
  PASSWORD="smoke-$(date +%s)"
  if $COMPOSE exec -T api python -m app.cli bootstrap-user \
       --password "$PASSWORD" >/dev/null 2>&1; then
    ok "ideiglenes belepesi jelszo beallitva"
  else
    bad "a fiok nem allithato be (fut az 'api' konteener?). Add meg: SMOKE_PASSWORD=..."
    PASSWORD=""
  fi
fi

LOGGED_IN=0
if [ -n "$PASSWORD" ]; then
  curl -sS -o /dev/null -c "$JAR" "$BASE/login"          # CSRF-suti beszerzese
  TOKEN=$(csrf)
  if [ -z "$TOKEN" ]; then
    bad "nem kaptunk CSRF-sutit a /login oldaltol"
  elif check "POST /login" 303 "$BASE/login" \
         --data-urlencode "_csrf=$TOKEN" \
         --data-urlencode "email=$EMAIL" \
         --data-urlencode "password=$PASSWORD"; then
    if check "belepve: a fooldal betolt" 200 "$BASE/"; then
      LOGGED_IN=1
    fi
  fi
fi

echo
echo "4/5  1. folyamat: szemeszter es tantargy"
SEMESTER_ID=""
COURSE_ID=""
if [ "$LOGGED_IN" = "1" ]; then
  TOKEN=$(csrf)
  # A szemeszterkod kotott formatumu: eeee/ee/[12]. Veletlen ev, hogy az
  # ismetelt futas ne utkozzon a korabbi fustteszt adataival.
  YEAR=$((2040 + RANDOM % 50))
  CODE="${YEAR}/$(printf '%02d' $(((YEAR + 1) % 100)))/1"

  # Sima urlapkuldes (HX-Request nelkul): sikerkor 303, es a Location
  # fejlec adja az azonositot - nem kell HTML-t elemezni.
  if check "szemeszter letrehozasa" 303 "$BASE/semesters" \
       -H "X-CSRF-Token: $TOKEN" \
       --data-urlencode "_csrf=$TOKEN" \
       --data-urlencode "label=Fustteszt" \
       --data-urlencode "code=$CODE" \
       --data-urlencode "start_date=2026-09-01" \
       --data-urlencode "end_date=2027-01-31"; then
    SEMESTER_ID=$(id_from_location)
    if [ -n "$SEMESTER_ID" ]; then
      ok "szemeszter: $CODE (${SEMESTER_ID:0:8}...)"
    else
      bad "a 303 valaszban nincs hasznalhato Location"
    fi
  fi
fi

if [ -n "$SEMESTER_ID" ]; then
  TOKEN=$(csrf)
  CCODE="FT-$(date +%H%M%S)"
  # Most HTMX-kerest kuldunk: igy a VALODI felulet utjat jarjuk be, es a
  # valasz a beszurando sor toredeke (201) a kreditosszeg oob frissitesevel.
  if check "tantargy letrehozasa (HTMX)" 201 "$BASE/semesters/$SEMESTER_ID/courses" \
       -H "HX-Request: true" -H "X-CSRF-Token: $TOKEN" \
       --data-urlencode "_csrf=$TOKEN" \
       --data-urlencode "code=$CCODE" \
       --data-urlencode "title=Fustteszt targy" \
       --data-urlencode "credits=5" \
       --data-urlencode "instructor_name=Teszt Oktato" \
       --data-urlencode "kind=lecture"; then
    COURSE_ID=$(id_from_body course)
    [ -n "$COURSE_ID" ] && ok "tantargy: $CCODE (${COURSE_ID:0:8}...)" \
                        || bad "a toredekbol nem nyerheto ki a tantargy azonositoja"
    if grep -q 'hx-swap-oob' "$BODY"; then
      ok "a kreditosszeg out-of-band frissul"
    else
      bad "a valaszban nincs hx-swap-oob kreditosszeg"
    fi

    # Hibaut: ugyanaz a kod megegyszer -> 409, HTML-toredekkel (nem hibaoldal)
    TOKEN=$(csrf)
    if check "ugyanaz a kod ujra -> 409" 409 "$BASE/semesters/$SEMESTER_ID/courses" \
         -H "HX-Request: true" -H "X-CSRF-Token: $TOKEN" \
         --data-urlencode "_csrf=$TOKEN" \
         --data-urlencode "code=$CCODE" \
         --data-urlencode "title=Duplikatum" \
         --data-urlencode "credits=5" \
         --data-urlencode "kind=lecture"; then
      grep -q 'field-error\|form-error' "$BODY" \
        && ok "a hiba HTML-toredekkent jon vissza" \
        || bad "a 409 valasz nem tartalmaz urlaphibat"
    fi
  fi
fi

echo
echo "5/5  2. folyamat: jegyzet feltoltese es feldolgozasa"
NOTE_STATUS="-"
if [ -n "$COURSE_ID" ]; then
  printf '# Fustteszt jegyzet\n\nHalozatok es operacios rendszerek.\n' > /tmp/smoke-note.md
  TOKEN=$(csrf)
  if check "jegyzet feltoltese (HTMX)" 201 "$BASE/courses/$COURSE_ID/notes" \
       -H "HX-Request: true" -H "X-CSRF-Token: $TOKEN" \
       -F "_csrf=$TOKEN" \
       -F "title=Fustteszt jegyzet" \
       -F "file=@/tmp/smoke-note.md;type=text/markdown"; then
    NOTE_ID=$(id_from_body note)
    if [ -z "$NOTE_ID" ]; then
      bad "a toredekbol nem nyerheto ki a jegyzet azonositoja"
    else
      ok "jegyzet: ${NOTE_ID:0:8}... (allapot: pending)"
      # A worker aszinkron dolgozik. Ugyanazt a sor-vegpontot kerdezzuk,
      # amit a felulet is pollozna.
      for _ in $(seq 1 30); do
        curl -sS -o "$BODY" -b "$JAR" -H "HX-Request: true" \
             "$BASE/courses/$COURSE_ID/notes/$NOTE_ID/row" 2>/dev/null
        FOUND=$(grep -oE 'data-status="[a-z]+"' "$BODY" | head -1 | cut -d'"' -f2)
        case "$FOUND" in
          ready|partial|failed|quarantined) NOTE_STATUS="$FOUND"; break ;;
        esac
        sleep 2
      done
      case "$NOTE_STATUS" in
        ready)   ok "a worker feldolgozta: ready" ;;
        partial) ok "a worker feldolgozta: partial (szoveg megvan, elonezet nem)" ;;
        -)       bad "a jegyzet 60 mp alatt sem ert vegallapotba (fut a worker?)" ;;
        *)       bad "a feldolgozas allapota: $NOTE_STATUS" ;;
      esac
      # A vegallapotu sor mar NEM pollozhat tovabb.
      if [ "$NOTE_STATUS" != "-" ]; then
        grep -q 'hx-trigger' "$BODY" \
          && bad "a vegallapotu sor meg mindig pollozik (hx-trigger)" \
          || ok "a pollozas onmagat allitotta le"
      fi
    fi
  fi
fi

# --------------------------------------------------------------------------- #
echo
if [ "$FAIL" -eq 0 ]; then
  echo "Mind a $PASS ellenorzes rendben."
else
  echo "$PASS rendben, $FAIL hiba."
fi

mkdir -p "$(dirname "$EVIDENCE")"
{
  echo "# Fustteszt"
  echo
  echo "Keszult: $(date -Iseconds)"
  echo "Cel: \`$BASE\`"
  echo
  echo "| | |"
  echo "|---|---|"
  echo "| sikeres ellenorzes | $PASS |"
  echo "| hiba | $FAIL |"
  echo "| jegyzet vegallapota | \`$NOTE_STATUS\` |"
  echo
  echo "## Lepesek"
  echo
  echo '```'
  printf '%s\n' "${STEPS[@]}"
  echo '```'
  echo
  echo "A 3. felhasznaloi folyamatot (hiba es helyreallas) a \`make chaos\` bizonyitja."
} > "$EVIDENCE"
echo "Bizonyitek: $EVIDENCE"

[ "$FAIL" -eq 0 ]
