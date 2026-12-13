#!/usr/bin/env bash
# Mentes: PostgreSQL logikai dump + az objektumtar tartalma.
#
# Ket kulon utvonal, mert a ket adatfajta masfajta garanciat kivan:
#  * az adatbazis a KANONIKUS igazsag -> tranzakcios konzisztencia kell,
#  * az objektumtar derivalt es nagy -> a kulcsszerkezet determinisztikus, a
#    DB-bol megallapithato, mi hianyzik.
set -euo pipefail
cd "$(dirname "$0")/.."

NAMESPACE="${NAMESPACE:-unitrack-dev}"
RELEASE="${RELEASE:-unitrack}"
OUTPUT_DIR="${OUTPUT_DIR:-backups}"
STAMP=$(date -u +%Y%m%dT%H%M%SZ)

mkdir -p "$OUTPUT_DIR"
echo "Mentes: ${NAMESPACE} -> ${OUTPUT_DIR}"

# --- 1. Adatbazis ----------------------------------------------------------
DUMP="${OUTPUT_DIR}/unitrack-${NAMESPACE}-${STAMP}.dump"
echo "1/3  Adatbazis (pg_dump, custom formatum)"
kubectl -n "$NAMESPACE" exec "statefulset/${RELEASE}-postgres" -- \
  sh -c 'pg_dump --format=custom --compress=6 --no-owner --no-privileges \
           -U "$POSTGRES_USER" "$POSTGRES_DB"' > "$DUMP"

SIZE=$(wc -c < "$DUMP")
echo "     ${DUMP} (${SIZE} bajt)"
if [ "$SIZE" -lt 4096 ]; then
  echo "HIBA: a mentes gyanusan kicsi - csonka lehet." >&2
  exit 1
fi

# A mentes AZONNALI ellenorzese: egy nem visszatoltheto mentes rosszabb, mint
# a semmi, mert hamis biztonsagerzetet ad.
echo "2/3  A mentes szerkezetenek ellenorzese"
kubectl -n "$NAMESPACE" exec -i "statefulset/${RELEASE}-postgres" -- \
  pg_restore --list > "${DUMP}.toc" < "$DUMP"
TABLES=$(grep -c "TABLE DATA" "${DUMP}.toc" || true)
echo "     ${TABLES} tabla adata a mentesben"
if [ "$TABLES" -lt 5 ]; then
  echo "HIBA: tul keves tabla a mentesben (${TABLES})." >&2
  exit 1
fi

# --- 2. Objektumtar --------------------------------------------------------
echo "3/3  Objektumtar-leltar"
INVENTORY="${OUTPUT_DIR}/objects-${NAMESPACE}-${STAMP}.txt"
kubectl -n "$NAMESPACE" exec "statefulset/${RELEASE}-objectstore" -- \
  sh -c 'find /data -type f -not -path "*/.seaweedfs/*" -printf "%p %s\n"' \
  > "$INVENTORY" 2>/dev/null || echo "(az objektumtar nem elerheto)" > "$INVENTORY"
OBJECTS=$(wc -l < "$INVENTORY")
echo "     ${OBJECTS} objektum (${INVENTORY})"

# --- Osszegzes -------------------------------------------------------------
cat > "${OUTPUT_DIR}/latest.json" <<JSON
{
  "created_at": "$(date -u +'%Y-%m-%dT%H:%M:%SZ')",
  "namespace": "${NAMESPACE}",
  "database_dump": "$(basename "$DUMP")",
  "database_bytes": ${SIZE},
  "tables": ${TABLES},
  "object_inventory": "$(basename "$INVENTORY")",
  "objects": ${OBJECTS}
}
JSON
echo
echo "Kesz. A visszaallitas kiprobalasa:  make restore FILE=${DUMP}"
echo "FIGYELEM: egy mentes csak akkor mentes, ha a visszaallitast is kiprobaltad."
