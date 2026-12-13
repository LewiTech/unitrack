#!/usr/bin/env bash
# A kontenerkepek rogzitese digestre - a reprodukalhatosag feltetele.
#
# Miert kell? A `latest` es a verziocimke is ATIRHATO: a felso adatfolyam
# ugyanarra a cimkere uj tartalmat tolthet, vagy visszavonhatja (ez tortent a MinIO
# eseteet: a kozossegi kiadas archivalodott, a kepek eltuntek). A digest
# tartalomra hivatkozik, ezert nem tud megvaltozni.
#
# A szkript feloldja a jelenleg hasznalt kepeket, es a .env-be irja oket
# digest alakban. Innentol a `make up` pontosan ugyanazt a bitsorozatot huzza.
set -euo pipefail
cd "$(dirname "$0")/.."

command -v docker >/dev/null 2>&1 || { echo "HIBA: nincs docker" >&2; exit 1; }
[ -f .env ] || { echo "HIBA: nincs .env - futtasd: make bootstrap" >&2; exit 1; }

pin() {
  local variable="$1" default="$2"
  local current
  current=$(grep -E "^${variable}=" .env 2>/dev/null | cut -d= -f2- || true)
  local image="${current:-$default}"

  # Ha mar digestre van rogzitve, nincs mit tenni.
  if printf '%s' "$image" | grep -q '@sha256:'; then
    echo "  [mar rogzitve] ${variable}=${image}"
    return 0
  fi

  echo "  feloldas: ${image}"
  docker pull --quiet "$image" >/dev/null
  local repo digest
  repo="${image%%:*}"
  digest=$(docker image inspect "$image" --format '{{index .RepoDigests 0}}' 2>/dev/null || true)

  if [ -z "$digest" ]; then
    echo "  [FIGYELEM] ${image}: nincs registry-digest (helyben epitett kep?)"
    return 0
  fi

  if grep -qE "^${variable}=" .env; then
    sed -i.bak "s|^${variable}=.*|${variable}=${digest}|" .env && rm -f .env.bak
  else
    printf '%s=%s\n' "$variable" "$digest" >> .env
  fi
  echo "  [rogzitve]     ${variable}=${digest}"
}

echo "A kontenerkepek rogzitese digestre:"
pin OBJECTSTORE_IMAGE "chrislusf/seaweedfs:4.56"
pin POSTGRES_IMAGE "postgres:16-alpine"
pin REDIS_IMAGE "redis:7-alpine"

cat <<INFO

Kesz. A rogzitett digestek a .env fajlban vannak.

  A .env NEM kerul verziokezelesbe (titkokat tartalmaz), ezert a digesteket
  erdemes a Helm ertekfajlba is atvinni az eles telepiteshez:

    deploy/environments/prod/values.yaml  ->  postgresql.digest, redis.digest,
                                              objectstore.digest

  Ellenorzes:  docker compose config | grep image:

INFO
