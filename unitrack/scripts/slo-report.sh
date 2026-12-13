#!/usr/bin/env bash
# Az aktualis SLI ertekek a Prometheusbol.
set -euo pipefail
cd "$(dirname "$0")/.."

PROM="${PROM_URL:-http://prometheus.localhost:8080}"
ENVIRONMENT="${ENV:-dev}"
EVIDENCE="docs/evidence/slo-report.md"

query() {
  curl -sS --get "${PROM}/api/v1/query" --data-urlencode "query=$1" \
    | python3 -c "
import json,sys
try:
    data = json.load(sys.stdin)
    result = data['data']['result']
    print(f\"{float(result[0]['value'][1]):.4f}\" if result else 'nincs adat')
except Exception as exc:
    print(f'hiba: {exc}')
"
}

echo "SLI ertekek - ${ENVIRONMENT} kornyezet (${PROM})"
echo

printf '%-30s %12s %12s %s\n' "SLI" "ertek" "SLO cel" "allapot"
printf '%-30s %12s %12s %s\n' "---" "---" "---" "---"

avail=$(query "sum(increase(unitrack_http_requests_total{surface=~\"web|api\",status_class!=\"5xx\",environment=\"${ENVIRONMENT}\"}[7d])) / clamp_min(sum(increase(unitrack_http_requests_total{surface=~\"web|api\",environment=\"${ENVIRONMENT}\"}[7d])),1)")
lat=$(query "sum(increase(unitrack_http_request_duration_seconds_bucket{surface=~\"web|api\",le=\"0.2\",environment=\"${ENVIRONMENT}\"}[7d])) / clamp_min(sum(increase(unitrack_http_request_duration_seconds_count{surface=~\"web|api\",environment=\"${ENVIRONMENT}\"}[7d])),1)")
fresh=$(query "unitrack:sli_freshness:ratio30m{environment=\"${ENVIRONMENT}\"}")
burn=$(query "unitrack:burnrate_availability:1h{environment=\"${ENVIRONMENT}\"}")

verdict() { python3 -c "
import sys
try:
    print('rendben' if float('$1') >= float('$2') else 'SERULT')
except ValueError:
    print('-')
"; }

printf '%-30s %12s %12s %s\n' "Elerhetoseg (7 nap)" "$avail" "0.9900" "$(verdict "$avail" 0.99)"
printf '%-30s %12s %12s %s\n' "Kesleltetes (7 nap)" "$lat" "0.9500" "$(verdict "$lat" 0.95)"
printf '%-30s %12s %12s %s\n' "Feldolgozasi frissesseg" "$fresh" "0.9500" "$(verdict "$fresh" 0.95)"
echo
printf '%-30s %12s %12s %s\n' "Budzsefogyas (1 ora)" "$burn" "< 14.4" "-"
echo
echo "Megjegyzes: a megorzes 7 nap, ezert a 30 napos SLO-ablak helyett 7 napot"
echo "            kerdezunk. A korlat indoklasa: docs/slo.md."

# ---- Bizonyitek ------------------------------------------------------------
mkdir -p "$(dirname "$EVIDENCE")"
{
  echo "# SLI-pillanatkep"
  echo
  echo "> **Generalt bizonyitek.** Ezt a fajlt a \`${0##*/}\` szkript irta."
  echo "> Ujrajatszas: \`make slo-report\`"
  echo
  echo "Keszult: $(date -Iseconds)"
  echo "Kornyezet: \`${ENVIRONMENT}\`  ·  Prometheus: \`${PROM}\`"
  echo
  echo "| SLI | mert ertek | SLO cel | allapot |"
  echo "|---|---|---|---|"
  echo "| Elerhetoseg (7 nap) | \`${avail}\` | 0.9900 | $(verdict "$avail" 0.99) |"
  echo "| Kesleltetes (7 nap) | \`${lat}\` | 0.9500 | $(verdict "$lat" 0.95) |"
  echo "| Feldolgozasi frissesseg | \`${fresh}\` | 0.9500 | $(verdict "$fresh" 0.95) |"
  echo "| Budzsefogyas (1 ora) | \`${burn}\` | < 14.4 | - |"
  echo
  echo "A megorzes 7 nap, ezert a 30 napos SLO-ablak helyett 7 napot kerdezunk."
  echo "A korlat indoklasa: [docs/slo.md](../slo.md)."
} > "$EVIDENCE"
echo
echo "A bizonyitek kiirva: $EVIDENCE"
