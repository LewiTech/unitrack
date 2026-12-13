#!/usr/bin/env bash
# A helyi kornyezet elokeszitese tiszta klonbol.
#
# Amit elvegez:
#   1. ellenorzi az elofelteteleket,
#   2. letrehozza a `.env` fajlt a pelda alapjan, VALODI generalt titkokkal,
#   3. felallitja a fejlesztoi virtualis kornyezetet (ha van uv).
#
# A generalt titkok csak a helyi kornyezetre ervenyesek es nem kerulnek a repoba.
set -euo pipefail

cd "$(dirname "$0")/.."
BOLD=$(tput bold 2>/dev/null || echo ""); RESET=$(tput sgr0 2>/dev/null || echo "")

echo "${BOLD}1/4  Elofeltetelek${RESET}"
missing=0
for tool in docker make; do
  if command -v "$tool" >/dev/null 2>&1; then
    echo "  [ok]      $tool"
  else
    echo "  [HIANYZIK] $tool"
    missing=1
  fi
done
if ! docker compose version >/dev/null 2>&1; then
  echo "  [HIANYZIK] docker compose (v2)"
  missing=1
else
  echo "  [ok]      docker compose"
fi
if [ "$missing" -ne 0 ]; then
  echo
  echo "Telepitsd a hianyzo eszkozoket, majd futtasd ujra: make bootstrap"
  exit 1
fi

echo
echo "${BOLD}2/4  Fejlesztoi kornyezet${RESET}"
if command -v uv >/dev/null 2>&1; then
  uv venv --python 3.13 >/dev/null 2>&1 || true
  uv pip install -q -e ".[dev]"
  echo "  A .venv kesz (uv)."
else
  echo "  Az uv nincs telepitve - a konteneres futtatas ettol fuggetlenul mukodik."
  echo "  Telepites: curl -LsSf https://astral.sh/uv/install.sh | sh"
fi

echo
echo "${BOLD}3/4  Kornyezeti fajl${RESET}"
if [ -f .env ]; then
  echo "  A .env mar letezik, nem irom at."
else
  secret=$(openssl rand -hex 32 2>/dev/null || head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n')
  db_pw=$(openssl rand -hex 16 2>/dev/null || head -c 16 /dev/urandom | od -An -tx1 | tr -d ' \n')
  s3_key=$(openssl rand -hex 8 2>/dev/null || head -c 8 /dev/urandom | od -An -tx1 | tr -d ' \n')
  s3_secret=$(openssl rand -hex 24 2>/dev/null || head -c 24 /dev/urandom | od -An -tx1 | tr -d ' \n')
  password="unitrack-$(openssl rand -hex 4 2>/dev/null || echo helyi)"

  if [ -x .venv/bin/python ]; then
    pw_hash=$(.venv/bin/python -m app.cli hash-password "$password" 2>/dev/null | tail -1)
  else
    pw_hash=""
  fi

  sed \
    -e "s|^UNITRACK_SECRET_KEY=.*|UNITRACK_SECRET_KEY=${secret}|" \
    -e "s|^POSTGRES_PASSWORD=.*|POSTGRES_PASSWORD=${db_pw}|" \
    -e "s|^UNITRACK_S3_ACCESS_KEY=.*|UNITRACK_S3_ACCESS_KEY=${s3_key}|" \
    -e "s|^UNITRACK_S3_SECRET_KEY=.*|UNITRACK_S3_SECRET_KEY=${s3_secret}|" \
    -e "s|^UNITRACK_DATABASE_URL=.*|UNITRACK_DATABASE_URL=postgresql+asyncpg://unitrack:${db_pw}@postgres:5432/unitrack|" \
    .env.example > .env

  if [ -n "$pw_hash" ]; then
    sed -i.bak "s|^UNITRACK_OWNER_PASSWORD_HASH=.*|UNITRACK_OWNER_PASSWORD_HASH=${pw_hash}|" .env && rm -f .env.bak
    echo "  .env letrejott generalt titkokkal."
    echo
    echo "  ${BOLD}Belepesi adatok:${RESET}"
    echo "    e-mail: hallgato@example.test"
    echo "    jelszo: ${password}"
    echo "  (A jelszo csak most jelenik meg; a .env-ben csak a hash van.)"
  else
    # Ures erteket irunk, NEM helyorzot: a helyorzovel a belepes
    # ervenytelen-hash hibaba futna, ures ertekkel viszont tisztan elbukik.
    sed -i.bak "s|^UNITRACK_OWNER_PASSWORD_HASH=.*|UNITRACK_OWNER_PASSWORD_HASH=|" .env && rm -f .env.bak
    echo "  .env letrejott, de jelszo meg nincs (nincs uv/.venv a gepen)."
    echo "  A stack elinditasa utan: make user PASSWORD=sajatjelszo"
  fi
fi

echo
echo "${BOLD}4/4  Az objektumtar konfiguracioja${RESET}"
# A SeaweedFS a hozzaferesi kulcsokat konfiguraciofajlbol olvassa. A fajlt a
# .env-bol allitjuk elo, es a .local/ konyvtarba tesszuk, amit a .gitignore
# kizar - igy a kulcs nem kerul verziokezelesbe.
#
# Miert fajl es nem kornyezeti valtozo: a kep entrypointja a nem ismert
# argumentumot a `weed` binarisnak adja at, igy a konteneren belul nem
# inditunk shellt, ami a fajlt generalna.
s3_access=$(grep -E "^UNITRACK_S3_ACCESS_KEY=" .env | cut -d= -f2-)
s3_secretkey=$(grep -E "^UNITRACK_S3_SECRET_KEY=" .env | cut -d= -f2-)
if [ -z "$s3_access" ] || [ -z "$s3_secretkey" ]; then
  echo "  HIBA: a .env nem tartalmaz S3 kulcsokat." >&2
  echo "  Torold a .env fajlt es futtasd ujra: make bootstrap" >&2
  exit 1
fi
mkdir -p .local
cat > .local/s3.json <<JSON
{
  "identities": [
    {
      "name": "unitrack",
      "credentials": [
        {
          "accessKey": "${s3_access}",
          "secretKey": "${s3_secretkey}"
        }
      ],
      "actions": ["Admin", "Read", "Write", "List", "Tagging"]
    }
  ]
}
JSON
chmod 644 .local/s3.json
if command -v python3 >/dev/null 2>&1; then
  python3 -c "import json,sys; json.load(open('.local/s3.json'))" || {
    echo "  HIBA: a .local/s3.json nem ervenyes JSON." >&2; exit 1; }
fi
echo "  A .local/s3.json kesz (a .gitignore kizarja)."

echo

echo
echo "${BOLD}Kesz.${RESET} A kovetkezo lepes:  make up"
