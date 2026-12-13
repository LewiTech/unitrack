#!/usr/bin/env bash
# Az osszes megbizhatosagi proba egymas utan.
#
# A sorrend nem veletlen: a kevesbe zavaro probak elol. Az adatbazis-kieses
# (3.) a legdurvabb, ezert a vegen all - igy ha megszakad, a korabbi
# bizonyitekok mar elkeszultek.
set -uo pipefail
cd "$(dirname "$0")/../.."

PROBES=(
  "scripts/chaos/01-worker-crash.sh"
  "scripts/chaos/02-storage-outage.sh"
  "scripts/chaos/04-github-outage.sh"
  "scripts/chaos/03-database-outage.sh"
)

failed=()
for probe in "${PROBES[@]}"; do
  echo
  echo "============================================================"
  echo "  $probe"
  echo "============================================================"
  if bash "$probe"; then
    echo "  -> RENDBEN"
  else
    echo "  -> ELBUKOTT"
    failed+=("$probe")
  fi
done

echo
echo "============================================================"
if [ ${#failed[@]} -eq 0 ]; then
  echo "  Minden megbizhatosagi proba rendben."
  echo "  A bizonyitekok: docs/evidence/chaos-*.md"
  exit 0
fi
echo "  Elbukott probak: ${failed[*]}"
exit 1
