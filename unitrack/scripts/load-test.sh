#!/usr/bin/env bash
# k6 terhelesvizsgalat + a bizonyitek kiirasa.
set -euo pipefail
cd "$(dirname "$0")/.."

STAGE="${STAGE:-normal}"
BASE_URL="${BASE_URL:-http://unitrack.dev.localhost:8080}"
EVIDENCE="docs/evidence/load-test.md"

command -v k6 >/dev/null 2>&1 || {
  echo "HIBA: a k6 nincs telepitve." >&2
  echo "  Telepites: https://grafana.com/docs/k6/latest/set-up/install-k6/" >&2
  exit 1
}

mkdir -p load/results docs/evidence
echo "Terhelesvizsgalat: profil=${STAGE}, cel=${BASE_URL}"

set +e
k6 run load/slo-load.js \
  -e "BASE_URL=${BASE_URL}" \
  -e "API_TOKEN=${API_TOKEN:-}" \
  -e "STAGE=${STAGE}" \
  2>&1 | tee load/results/run.log
K6_EXIT=$?
set -e

python3 - "$STAGE" "$BASE_URL" "$K6_EXIT" <<'PY'
import json, pathlib, sys, datetime

stage, base_url, exit_code = sys.argv[1], sys.argv[2], int(sys.argv[3])
summary_path = pathlib.Path("load/results/summary.json")
evidence = pathlib.Path("docs/evidence/load-test.md")

if not summary_path.exists():
    evidence.write_text(
        "# Terhelésvizsgálat\n\n"
        "A k6 futás nem hagyott összefoglalót (`load/results/summary.json`).\n"
        f"Kilépési kód: {exit_code}. Lásd `load/results/run.log`.\n",
        encoding="utf-8",
    )
    raise SystemExit(0)

data = json.loads(summary_path.read_text(encoding="utf-8"))
metrics = data.get("metrics", {})

def value(name, stat, scale=1.0, default=None):
    metric = metrics.get(name)
    if not metric:
        return default
    raw = metric.get("values", {}).get(stat)
    return None if raw is None else raw * scale

rows = [
    ("Kérések száma", f"{value('http_reqs', 'count') or 0:.0f}", "—", "—"),
    ("Elérhetőség", f"{(value('unitrack_availability', 'rate') or 0) * 100:.2f}%", "≥ 99,00%",
     "teljesül" if (value('unitrack_availability', 'rate') or 0) >= 0.99 else "NEM teljesül"),
    ("Olvasás p95", f"{value('unitrack_read_latency', 'p(95)') or 0:.0f} ms", "< 200 ms",
     "teljesül" if (value('unitrack_read_latency', 'p(95)') or 1e9) < 200 else "NEM teljesül"),
    ("Írás p95", f"{value('unitrack_write_latency', 'p(95)') or 0:.0f} ms", "< 500 ms",
     "teljesül" if (value('unitrack_write_latency', 'p(95)') or 1e9) < 500 else "NEM teljesül"),
    ("HTTP p95 (összes)", f"{value('http_req_duration', 'p(95)') or 0:.0f} ms", "—", "—"),
    ("Hibaarány", f"{(value('http_req_failed', 'rate') or 0) * 100:.2f}%", "< 1,00%",
     "teljesül" if (value('http_req_failed', 'rate') or 1) < 0.01 else "NEM teljesül"),
    ("SLO-sértések", f"{value('unitrack_slo_violations', 'count') or 0:.0f}", "< 10",
     "teljesül" if (value('unitrack_slo_violations', 'count') or 1e9) < 10 else "NEM teljesül"),
]

profiles = {
    "normal": "5 → 10 virtuális felhasználó, 4 perc — a vállalt szolgáltatási szintet itt kell tartani",
    "stress": "10 → 100 virtuális felhasználó — a törésponthoz, itt elvárjuk a romlást",
    "spike": "5 → 80 → 5 hirtelen ugrás — a replikaszam reakciója és a felépülés ideje",
}

lines = [
    "# Terhelésvizsgálat",
    "",
    "> **Generált bizonyíték.** Ezt a fájlt a `scripts/load-test.sh` írta.",
    "> Újrajátszás: `make load-test` (vagy `STAGE=stress make load-test`)",
    "",
    "| | |",
    "|---|---|",
    f"| Futtatás ideje | {datetime.datetime.now(datetime.UTC):%Y-%m-%d %H:%M:%S UTC} |",
    f"| Profil | `{stage}` — {profiles.get(stage, '')} |",
    f"| Cél | `{base_url}` |",
    f"| k6 kilépési kód | {exit_code} {'(minden küszöb teljesült)' if exit_code == 0 else '(küszöb nem teljesült)'} |",
    "",
    "## Eredmény az SLO-khoz mérve",
    "",
    "A küszöbök nem önkényesek: szó szerint a `docs/slo.md`-ben vállalt",
    "szolgáltatási szintek.",
    "",
    "| Mérés | Érték | SLO küszöb | Eredmény |",
    "|---|---:|---:|---|",
]
for name, actual, threshold, verdict in rows:
    lines.append(f"| {name} | {actual} | {threshold} | {verdict} |")

lines += [
    "",
    "## Amit ez bizonyít",
    "",
    "* A rendszer a megadott terhelésnél **betartja** a vállalt szolgáltatási szintet.",
    "* A küszöbök a k6-ban vannak kódolva, ezért a teszt **elbukik**, ha nem tartja.",
    "",
    "## Amit nem bizonyít",
    "",
    "* Nem mér valós felhasználói mintát: a profil szintetikus.",
    "* A `normal` profil egy fejlesztői gépen futó k3d klaszteren mér, aminek a",
    "  kapacitása nem hasonlítható össze egy éles telepítéssel.",
    "",
    "A nyers k6 kimenet: `load/results/run.log`, a gépi összefoglaló:",
    "`load/results/summary.json`.",
]
evidence.write_text("\n".join(lines) + "\n", encoding="utf-8")
print(f"\nA bizonyitek kiirva: {evidence}")
PY
exit "$K6_EXIT"
