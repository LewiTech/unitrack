#!/usr/bin/env bash
# Titkok elokeszitese: age kulcspar + SOPS-szal titkositott Secret.
#
# A repoban ezek utan sem lesz nyers titok: a kimenet titkositott, a
# visszafejto kulcs pedig a HOME alatt marad es a .gitignore kizarja.
set -euo pipefail
cd "$(dirname "$0")/.."

KEY_DIR="${SOPS_AGE_KEY_DIR:-$HOME/.config/sops/age}"
KEY_FILE="$KEY_DIR/keys.txt"
TEMPLATE="deploy/secrets/app-secret.template.yaml"
OUTPUT="deploy/secrets/app-secret.enc.yaml"

need() {
  command -v "$1" >/dev/null 2>&1 || {
    echo "HIBA: a '$1' nincs telepitve." >&2
    case "$1" in
      sops) echo "  Telepites: https://github.com/getsops/sops/releases" >&2 ;;
      age-keygen) echo "  Telepites: apt install age  /  brew install age" >&2 ;;
    esac
    exit 1
  }
}
need age-keygen
need sops

rand() { openssl rand -hex "$1"; }

# ---- 1. age kulcspar -------------------------------------------------------
if [ -f "$KEY_FILE" ]; then
  echo "1/5  A kulcs mar letezik: $KEY_FILE"
else
  echo "1/5  age kulcspar generalasa..."
  mkdir -p "$KEY_DIR"
  # Az age 1.4.0 ota az ALAPERTELMEZES poszt-kvantum hibrid kulcs
  # (ML-KEM-768 + X25519): a nyilvanos kulcsa `age1pq1`-gyel kezdodik es
  # ~1956 karakter. Ezt csak az a SOPS tudja hasznalni, amit az age 1.4+
  # konyvtaraval forditottak; egy regebbi SOPS-nal a cimzett ertelmezese
  # bukik el. Ezert a klasszikus X25519 kulcsot kerjuk, ami minden
  # SOPS-valtozattal mukodik.
  #
  # Az age figyelmeztet, hogy kesobbi valtozatok tiltani fogjak a nem-PQ
  # kulcsokkal valo titkositast. Amikor az a nap eljon: hagyd el a
  # `-pq=false`-t, es frissitsd a SOPS-ot egy age 1.4+ ellen forditott
  # valtozatra. A projekt tobbi resze valtozatlan marad.
  if age-keygen -h 2>&1 | grep -q -- '-pq'; then
    age-keygen -pq=false -o "$KEY_FILE" 2>/dev/null
  else
    age-keygen -o "$KEY_FILE" 2>/dev/null
  fi
  chmod 600 "$KEY_FILE"
fi
# Az age-keygen pontosan ilyen sort ir a kulcsfajlba:
#     # public key: age1....
# Erre illesztunk, nem egy szabad 'age1' mintara: az a fajl barmely mas
# reszletet is elkaphatja.
PUBKEY=$(awk '/^# public key:/ {print $NF; exit}' "$KEY_FILE")
if [ -z "$PUBKEY" ]; then
  echo "HIBA: a kulcsfajlban nincs age nyilvanos kulcs: $KEY_FILE" >&2
  echo "  Torold a fajlt es futtasd ujra: make secrets-init" >&2
  exit 1
fi
# Egy klasszikus age X25519 nyilvanos kulcs pontosan 62 karakter
# ("age1" + 58). A poszt-kvantum hibrid kulcs `age1pq1`-gyel kezdodik es
# ~1956 karakter - azt atengedjuk, de figyelmeztetunk, mert regebbi SOPS
# nem tudja ertelmezni. Barmi mas hibas fajl, es jobb itt megallni, mint
# harom lepessel kesobb egy homalyos SOPS-hibanal.
case "$PUBKEY" in
  age1pq1*)
    echo "     FIGYELEM: poszt-kvantum kulcs (${#PUBKEY} karakter)."
    echo "               Csak age 1.4+ ellen forditott SOPS tudja hasznalni."
    echo "               Klasszikus kulcshoz:  rm $KEY_FILE && make secrets-init"
    ;;
  *)
    if [ "${#PUBKEY}" -ne 62 ]; then
      echo "HIBA: a nyilvanos kulcs hossza ${#PUBKEY} karakter, 62 helyett." >&2
      echo "  Kulcsfajl: $KEY_FILE" >&2
      echo "  age-keygen valtozat: $(age-keygen --version 2>&1 | head -1)" >&2
      echo "  Torold a kulcsfajlt es futtasd ujra: make secrets-init" >&2
      exit 1
    fi
    ;;
esac
echo "     publikus kulcs: $PUBKEY"

# ---- 2. .sops.yaml frissitese ----------------------------------------------
echo "2/5  A .sops.yaml frissitese a publikus kulccsal"
python3 - "$PUBKEY" <<'PY'
import pathlib, re, sys
pub = sys.argv[1]
path = pathlib.Path(".sops.yaml")
text = path.read_text(encoding="utf-8")
text = re.sub(r"age1[A-Za-z0-9]+", pub, text, count=1)
path.write_text(text, encoding="utf-8")
PY

# ---- 3. valodi ertekek generalasa ------------------------------------------
echo "3/5  Titkok generalasa"
SECRET_KEY=$(rand 32)
DB_PASSWORD=$(rand 24)
S3_ACCESS=$(rand 10)
S3_SECRET=$(rand 24)
LOGIN_PASSWORD="unitrack-$(rand 5)"

if [ -x .venv/bin/python ]; then
  PW_HASH=$(.venv/bin/python -m app.cli hash-password "$LOGIN_PASSWORD" 2>/dev/null | tail -1)
elif command -v docker >/dev/null 2>&1 && docker compose ps api --quiet >/dev/null 2>&1; then
  PW_HASH=$(docker compose exec -T api python -m app.cli hash-password "$LOGIN_PASSWORD" | tail -1)
else
  echo "HIBA: nincs .venv es nem fut az api kontener - a jelszo hash nem allithato elo." >&2
  echo "  Futtasd eloszor: make bootstrap" >&2
  exit 1
fi

OWNER_EMAIL="${UNITRACK_OWNER_EMAIL:-hallgato@example.test}"

# A SOPS a creation_rules-t a BEMENETI fajl utvonalara illeszti. Egy
# /tmp/tmp.XXXX nev nem illeszkedik a `deploy/secrets/.*\.enc\.ya?ml$`
# mintara, es a sops ezzel all meg:
#     error loading config: no matching creation rules found
# Ezert a koztes fajl a deploy/secrets/ ala kerul, illeszkedo nevvel. A
# .gitignore kizarja, a trap pedig minden kilepesi uton torli, igy nyers
# titok nem marad a munkafaban.
TMP="deploy/secrets/.secrets-init-$$.enc.yaml"
trap 'rm -f "$TMP"' EXIT INT TERM
touch "$TMP"
chmod 600 "$TMP"

sed \
  -e "s|CHANGE_ME_openssl_rand_hex_32|${SECRET_KEY}|g" \
  -e "s|CHANGE_ME_argon2_hash|${PW_HASH}|g" \
  -e "s|CHANGE_ME_random_32|${DB_PASSWORD}|g" \
  -e "s|CHANGE_ME_s3_secret_32|${S3_SECRET}|g" \
  -e "s|CHANGE_ME_random_16|${S3_ACCESS}|g" \
  -e "s|hallgato@example.test|${OWNER_EMAIL}|g" \
  "$TEMPLATE" > "$TMP"

# Csak az ERTEKEKET vizsgaljuk: a sablon magyarazo megjegyzesei is
# tartalmazzak a "CHANGE_ME" szot, az nem hiba.
if grep -vE '^\s*#' "$TMP" | grep -q "CHANGE_ME"; then
  echo "HIBA: maradt kitoltetlen helyorzo:" >&2
  grep -nvE '^\s*#' "$TMP" | grep "CHANGE_ME" >&2
  exit 1
fi

# ---- 4. titkositas ---------------------------------------------------------
echo "4/5  Titkositas SOPS-szal"
SOPS_AGE_KEY_FILE="$KEY_FILE" sops --encrypt "$TMP" > "$OUTPUT"
rm -f "$TMP"

# ---- 5. ellenorzes ---------------------------------------------------------
echo "5/5  Ellenorzes"
if SOPS_AGE_KEY_FILE="$KEY_FILE" sops --decrypt "$OUTPUT" | grep -q "UNITRACK_SECRET_KEY"; then
  echo "     a visszafejtes mukodik"
else
  echo "HIBA: a titkositott fajl nem fejtheto vissza." >&2
  exit 1
fi
# A titkositott fajlban nem lehet olvashato titok.
if grep -qE "(${SECRET_KEY}|${DB_PASSWORD}|${S3_SECRET})" "$OUTPUT"; then
  echo "HIBA: a titkositott fajl nyers titkot tartalmaz!" >&2
  exit 1
fi
echo "     a titkositott fajl nem tartalmaz olvashato titkot"

cat <<INFO

Kesz.

  Titkositott titok:  $OUTPUT       (COMMITOLHATO)
  Visszafejto kulcs:  $KEY_FILE     (SOHA NE COMMITOLD)

  Belepesi adatok:
    e-mail: ${OWNER_EMAIL}
    jelszo: ${LOGIN_PASSWORD}

  A jelszo csak most jelenik meg - a titokban csak az Argon2 hash van.
  Jegyezd fel, majd:

    git add .sops.yaml $OUTPUT
    git commit -m "chore: titkositott alkalmazas-titok"
    make secrets-apply

INFO
