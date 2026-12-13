#!/usr/bin/env bash
# SBOM eloallitasa ket formatumban.
#
# Miert ketto? Az SPDX az ISO-standard (hosszu tavu megorzes, jogi
# megfeleles), a CycloneDX a biztonsagi eszkozok (Dependency-Track,
# serulekenyseg-korrelacio) elterjedt formatuma. A ketto nem helyettesiti
# egymast.
set -euo pipefail
cd "$(dirname "$0")/.."

IMAGE="${IMAGE:-unitrack:local}"
OUT="${OUT:-.}"

command -v syft >/dev/null 2>&1 || {
  echo "HIBA: a syft nincs telepitve." >&2
  echo "  Telepites: https://github.com/anchore/syft#installation" >&2
  exit 1
}

echo "SBOM eloallitasa: $IMAGE"
syft "$IMAGE" -o "spdx-json=${OUT}/sbom-spdx.json" -o "cyclonedx-json=${OUT}/sbom-cyclonedx.json"

python3 - "${OUT}/sbom-spdx.json" <<'PY'
import json, sys, collections
data = json.load(open(sys.argv[1]))
packages = data.get("packages", [])
print(f"\nOsszetevok: {len(packages)}")
licenses = collections.Counter(
    (p.get("licenseConcluded") or p.get("licenseDeclared") or "ismeretlen")
    for p in packages
)
print("\nLicencek (10 leggyakoribb):")
for name, count in licenses.most_common(10):
    print(f"  {count:4d}  {name[:60]}")
PY
echo
echo "Kesz: ${OUT}/sbom-spdx.json, ${OUT}/sbom-cyclonedx.json"
