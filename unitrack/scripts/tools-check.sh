#!/usr/bin/env bash
# A projekt altal hasznalt eszkozok ellenorzese.
#
# Nem telepit semmit: megmondja, mi hianyzik es mihez kell. Igy derul ki egy
# perc alatt, hogy a repo melyik resze futtathato a gepen.
set -uo pipefail

check_tool() {
  local tool="$1" purpose="$2" version=""
  if command -v "$tool" >/dev/null 2>&1; then
    version=$("$tool" --version 2>/dev/null | head -1 | cut -c1-40)
    printf '  [ok]       %-12s %-46s %s\n' "$tool" "$purpose" "$version"
    return 0
  fi
  printf '  [hianyzik] %-12s %-46s\n' "$tool" "$purpose"
  return 1
}

missing=0
echo "Alapveto (a helyi kornyezethez):"
for entry in \
  "docker|kontenerek es a k3d klaszter" \
  "make|belepesi pontok" \
  "git|verziokezeles"; do
  IFS='|' read -r tool purpose <<< "$entry"
  check_tool "$tool" "$purpose" || missing=$((missing + 1))
done

echo
echo "Fejlesztoi (kontaineren kivuli futtatashoz):"
for entry in \
  "python3|alkalmazas es tesztek" \
  "uv|fuggosegkezeles"; do
  IFS='|' read -r tool purpose <<< "$entry"
  check_tool "$tool" "$purpose" || true
done

echo
echo "Kubernetes es IaC reteg:"
for entry in \
  "k3d|helyi Kubernetes klaszter" \
  "kubectl|klaszter-muveletek" \
  "helm|az alkalmazas csomagolasa" \
  "tofu|infrastruktura mint kod" \
  "ansible|gepszintu konfiguracio"; do
  IFS='|' read -r tool purpose <<< "$entry"
  check_tool "$tool" "$purpose" || true
done

echo
echo "Biztonsag es megbizhatosag:"
for entry in \
  "age|titkositasi kulcs (SOPS)" \
  "sops|titkositott titkok" \
  "trivy|serulekenysegvizsgalat" \
  "syft|SBOM eloallitas" \
  "cosign|artifact alairas" \
  "gitleaks|titok-szivargas vizsgalat" \
  "k6|terhelesvizsgalat"; do
  IFS='|' read -r tool purpose <<< "$entry"
  check_tool "$tool" "$purpose" || true
done

echo
if [ "$missing" -gt 0 ]; then
  echo "Az alapveto eszkozok kozul $missing hianyzik - a 'make up' nem fog mukodni."
  exit 1
fi
echo "Az alapveto eszkozok rendben. A hianyzo opcionalis eszkozok csak az adott"
echo "reteg futtatasahoz kellenek; a CI mindegyiket telepiti."
