#!/usr/bin/env bash
# =============================================================================
#  A teszt-adatbazis elokeszitese, es a hozza tartozo URL kiirasa.
#
#  Miert kell: az integracios tesztek valodi Postgres ellen futnak, de NEM a
#  fejlesztoi adatbazisba (azt nem akarjuk minden futasnal letorolni). Ezert
#  kapnak sajat adatbazist: <adatbazis>_test.
#
#  A jelszo a .env-bol jon - a tesztek beegetett alapertelmezese (`unitrack`)
#  csak akkor jo, ha valaki kezzel ugy allitotta be a Postgrest.
#
#  A szkript kiirja az URL-t a standard kimenetre, igy hasznalhato igy:
#      UNITRACK_TEST_DATABASE_URL="$(./scripts/test-db.sh)" pytest tests/integration
#
#  Minden uzenet a standard HIBAKIMENETRE megy, hogy az URL-t ne zavarja.
# =============================================================================
set -euo pipefail
cd "$(dirname "$0")/.."

COMPOSE="${COMPOSE:-docker compose}"

say() { echo "$*" >&2; }

[ -f .env ] || { say "HIBA: nincs .env fajl. Futtasd: make bootstrap"; exit 1; }

env_value() { grep -m1 "^$1=" .env 2>/dev/null | cut -d= -f2-; }

PG_USER="$(env_value POSTGRES_USER)";       PG_USER="${PG_USER:-unitrack}"
PG_PASS="$(env_value POSTGRES_PASSWORD)"
PG_DB="$(env_value POSTGRES_DB)";           PG_DB="${PG_DB:-unitrack}"
PG_PORT="$(env_value POSTGRES_PORT)";       PG_PORT="${PG_PORT:-5432}"
TEST_DB="${PG_DB}_test"

if [ -z "$PG_PASS" ]; then
  say "HIBA: a .env nem tartalmaz POSTGRES_PASSWORD erteket."
  exit 1
fi

# Fut-e a Postgres konteener? Enelkul nincs mihez kapcsolodni.
if ! $COMPOSE ps --status running postgres 2>/dev/null | grep -q postgres; then
  say "HIBA: a 'postgres' konteener nem fut. Futtasd eloszor: make up"
  exit 1
fi

# A teszt-adatbazis letrehozasa, ha meg nincs. A `-h 127.0.0.1` a TCP-utat
# kenyszeriti, ugyanazt, amit a tesztek is hasznalnak.
if $COMPOSE exec -T postgres sh -c \
     "PGPASSWORD='$PG_PASS' psql -h 127.0.0.1 -U '$PG_USER' -d '$PG_DB' -tAc \
      \"SELECT 1 FROM pg_database WHERE datname='$TEST_DB'\"" 2>/dev/null | grep -q 1; then
  say "A(z) $TEST_DB adatbazis mar letezik."
else
  say "A(z) $TEST_DB adatbazis letrehozasa..."
  $COMPOSE exec -T postgres sh -c \
    "PGPASSWORD='$PG_PASS' psql -h 127.0.0.1 -U '$PG_USER' -d '$PG_DB' \
     -c \"CREATE DATABASE $TEST_DB\"" >/dev/null 2>&1 \
    || { say "HIBA: a teszt-adatbazis nem hozhato letre."; exit 1; }
  say "Kesz."
fi

# Csak EZ megy a standard kimenetre.
echo "postgresql+asyncpg://${PG_USER}:${PG_PASS}@127.0.0.1:${PG_PORT}/${TEST_DB}"
