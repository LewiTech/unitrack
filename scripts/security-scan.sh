#!/usr/bin/env bash
# Biztonsagi vizsgalat lokalisan - ugyanazok az eszkozok, mint a CI-ban.
#
# Cel: a fejleszto meg a push elott lassa, amit a CI latni fog. A CI a
# hiteles forras (ott fut minden kapu), ez a gyors visszacsatolas.
set -euo pipefail
cd "$(dirname "$0")/.."

IMAGE="${IMAGE:-unitrack:local}"
EVIDENCE="docs/evidence/supply-chain.md"
mkdir -p docs/evidence

have() { command -v "$1" >/dev/null 2>&1; }
SUMMARY=""
record() { echo "$1"; SUMMARY="${SUMMARY}$1"$'\n'; }

echo "=== 1/4  Titok-szivargas vizsgalat (gitleaks) ==="
if have gitleaks; then
  if gitleaks detect --source . --config .gitleaks.toml --redact --no-banner \
       --report-path /tmp/gitleaks.json; then
    record "[ok]   gitleaks: nincs szivargas a teljes history-ban"
  else
    record "[HIBA] gitleaks: SZIVARGAS - lasd /tmp/gitleaks.json"
  fi
else
  record "[kihagy] gitleaks nincs telepitve"
fi

echo
echo "=== 2/4  Kontenerkep epitese ==="
if have docker; then
  docker build -t "$IMAGE" --build-arg APP_VERSION=local . >/tmp/build.log 2>&1 \
    && record "[ok]   a kep felepult: $IMAGE" \
    || { record "[HIBA] a kep epitese elbukott - lasd /tmp/build.log"; tail -20 /tmp/build.log; }
  USER_ID=$(docker image inspect "$IMAGE" --format '{{.Config.User}}' 2>/dev/null || echo "")
  if [ -n "$USER_ID" ] && [ "$USER_ID" != "root" ] && [ "$USER_ID" != "0" ]; then
    record "[ok]   a kep nem-root felhasznalokent fut (uid: $USER_ID)"
  else
    record "[HIBA] a kep rootkent futna"
  fi
else
  record "[kihagy] docker nincs - a kep-alapu vizsgalatok kimaradnak"
fi

echo
echo "=== 3/4  Serulekenysegvizsgalat (trivy) ==="
if have trivy; then
  trivy fs --scanners vuln,secret,misconfig --severity HIGH,CRITICAL \
    --ignore-unfixed --format table . | tee /tmp/trivy-fs.txt | tail -25
  if have docker; then
    trivy image --severity HIGH,CRITICAL --ignore-unfixed --format json \
      -o /tmp/trivy-image.json "$IMAGE" >/dev/null 2>&1 || true
    CRIT=$(python3 -c "
import json
try:
    data = json.load(open('/tmp/trivy-image.json'))
    results = data.get('Results') or []
    vulns = [v for r in results for v in (r.get('Vulnerabilities') or [])]
    print(sum(1 for v in vulns if v.get('Severity') == 'CRITICAL'))
except Exception:
    print('?')
")
    record "[info] kritikus serulekenyseg a kepben: ${CRIT}"
    [ "$CRIT" = "0" ] && record "[ok]   nincs kritikus serulekenyseg"
  fi
else
  record "[kihagy] trivy nincs telepitve"
fi

echo
echo "=== 4/4  SBOM (syft) ==="
if have syft && have docker; then
  syft "$IMAGE" -o spdx-json=/tmp/sbom-spdx.json -o cyclonedx-json=/tmp/sbom-cdx.json -q
  COMPONENTS=$(python3 -c "
import json
print(len(json.load(open('/tmp/sbom-spdx.json')).get('packages', [])))
")
  record "[ok]   SBOM: ${COMPONENTS} osszetevo (SPDX + CycloneDX)"
else
  record "[kihagy] syft vagy docker nincs telepitve"
fi

{
  echo "# Szoftverellátási lánc"
  echo
  echo "> **Generált bizonyíték.** Ezt a fájlt a \`scripts/security-scan.sh\` írta."
  echo "> Újrajátszás: \`make security\`"
  echo "> A **hiteles** forrás a CI: minden futásnál mind a négy kapu lefut,"
  echo "> és az eredmények a GitHub Security fülön és a futás artifactjaiban vannak."
  echo
  echo "| | |"
  echo "|---|---|"
  echo "| Futtatás ideje | $(date -u +'%Y-%m-%d %H:%M:%S UTC') |"
  echo "| Kép | \`${IMAGE}\` |"
  echo
  echo "## Eredmény"
  echo
  echo '```'
  printf '%s' "$SUMMARY"
  echo '```'
  echo
  echo "## A lánc elemei és hol futnak"
  echo
  echo "| Elem | Eszköz | Hol |"
  echo "|---|---|---|"
  echo "| titok-szivárgás a teljes history-ban | gitleaks | CI (\`secrets\` job) + itt |"
  echo "| sérülékenység a képben | Trivy | CI (\`image\` job, SARIF a Security fülre) |"
  echo "| sérülékenység a fájlrendszerben és a konfigurációban | Trivy | CI + itt |"
  echo "| SBOM (SPDX + CycloneDX) | Syft | CI, artifactként és a képhez csatolva |"
  echo "| aláírás | cosign keyless (OIDC) | \`release.yml\`, ellenőrzéssel együtt |"
  echo "| titkok verziózása | SOPS + age | \`deploy/secrets/\`, visszafejtő kulcs nélkül |"
  echo
  echo "## Az aláírás ellenőrzése bárhonnan"
  echo
  echo '```bash'
  echo "cosign verify \\"
  echo "  --certificate-identity-regexp '^https://github.com/LewiTech/unitrack/' \\"
  echo "  --certificate-oidc-issuer https://token.actions.githubusercontent.com \\"
  echo "  ghcr.io/lewitech/unitrack@sha256:<digest>"
  echo '```'
  echo
  echo "Nincs tárolt aláíró kulcs: a GitHub Actions OIDC tokenje az identitás,"
  echo "és az aláírás a nyilvános átlátszósági naplóba (Rekor) kerül. Így nincs"
  echo "mit ellopni, és az aláírás publikusan ellenőrizhető."
} > "$EVIDENCE"

echo
echo "A bizonyitek kiirva: $EVIDENCE"
printf '%s' "$SUMMARY" | grep -q "HIBA" && exit 1 || exit 0
