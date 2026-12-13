#!/usr/bin/env python3
"""A Grafana-muszerfal eloallitasa Pythonbol.

Miert nem kezzel irt JSON: egy muszerfal JSON-ja tobb ezer sor, amiben a
lenyeg (melyik lekerdezes, milyen kuszobbel) elveszik. Itt a muszerfal
~200 sor olvashato Python, es KETTO generalt fajl jon belole:

    observability/grafana/dashboards/unitrack-slo.json   a muszerfal
    observability/grafana/dashboards-configmap.yaml      amit az Argo CD telepit

A Grafana oldalkocsija a `grafana_dashboard: "1"` cimkere figyel. A muszerfal
igy KODBAN TAROLT KIVANT ALLAPOT: a feluleten vegzett kezi modositast a
kovetkezo szinkronizalas visszaallitja.

Futtatas:
    python scripts/build_dashboards.py            # generalas
    python scripts/build_dashboards.py --check     # csak ellenorzes (CI)
"""

from __future__ import annotations

import difflib
import json
import sys
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
DASHBOARD_DIR = ROOT / "observability" / "grafana" / "dashboards"
DASHBOARD_JSON = DASHBOARD_DIR / "unitrack-slo.json"
CONFIGMAP = ROOT / "observability" / "grafana" / "dashboards-configmap.yaml"

DS = {"type": "prometheus", "uid": "${datasource}"}

# Az SLO celok. Ugyanezek a szamok a Helm values.yaml-ban es a riasztasi
# szabalyokban is szerepelnek - a `scripts/check.py (slo)` veti ossze oket.
AVAILABILITY_TARGET = 0.99
LATENCY_TARGET = 0.95
FRESHNESS_TARGET = 0.95


# --------------------------------------------------------------------------- #
#  Epitoelemek
# --------------------------------------------------------------------------- #
_next_id = iter(range(1, 1000))


def _pos(x: int, y: int, w: int, h: int) -> dict[str, int]:
    return {"x": x, "y": y, "w": w, "h": h}


def row(title: str, y: int) -> dict[str, Any]:
    return {
        "id": next(_next_id),
        "type": "row",
        "title": title,
        "gridPos": _pos(0, y, 24, 1),
        "collapsed": False,
        "panels": [],
    }


def stat(
    title: str,
    expr: str,
    x: int,
    y: int,
    *,
    target: float | None = None,
    unit: str = "percentunit",
    decimals: int = 3,
    w: int = 6,
    description: str = "",
) -> dict[str, Any]:
    """Egyetlen szam, kuszob szerinti szinezessel.

    A kuszobok a cel korul vannak: a cel alatt piros, kozvetlenul felette
    sarga (mar fogy a budzse), feljebb zold.
    """
    if target is None:
        steps = [{"color": "text", "value": None}]
    else:
        steps = [
            {"color": "red", "value": None},
            {"color": "orange", "value": target},
            {"color": "green", "value": target + (1 - target) * 0.3},
        ]
    return {
        "id": next(_next_id),
        "type": "stat",
        "title": title,
        "description": description,
        "datasource": DS,
        "gridPos": _pos(x, y, w, 4),
        "targets": [{"refId": "A", "datasource": DS, "expr": expr, "instant": True}],
        "options": {
            "reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False},
            "colorMode": "value",
            "graphMode": "none",
            "textMode": "auto",
            "justifyMode": "center",
        },
        "fieldConfig": {
            "defaults": {
                "unit": unit,
                "decimals": decimals,
                "thresholds": {"mode": "absolute", "steps": steps},
            },
            "overrides": [],
        },
    }


def timeseries(
    title: str,
    targets: list[tuple[str, str]],
    x: int,
    y: int,
    *,
    w: int = 12,
    h: int = 8,
    unit: str = "short",
    description: str = "",
    fills: bool = False,
    colors: dict[str, str] | None = None,
    thresholds: list[tuple[float, str]] | None = None,
    log_scale: bool = False,
) -> dict[str, Any]:
    """Idosor. `targets`: (kifejezes, jelmagyarazat) parok.

    Egyetlen y-tengely - ket kulonbozo nagysagrendu mennyiseg ket panelre
    kerul, nem ketskalas abrara.
    """
    overrides = []
    for series_name, color in (colors or {}).items():
        overrides.append(
            {
                "matcher": {"id": "byName", "options": series_name},
                "properties": [{"id": "color", "value": {"mode": "fixed", "fixedColor": color}}],
            }
        )
    steps = [{"color": "text", "value": None}]
    for value, color in thresholds or []:
        steps.append({"color": color, "value": value})

    return {
        "id": next(_next_id),
        "type": "timeseries",
        "title": title,
        "description": description,
        "datasource": DS,
        "gridPos": _pos(x, y, w, h),
        "targets": [
            {"refId": chr(65 + i), "datasource": DS, "expr": expr, "legendFormat": legend}
            for i, (expr, legend) in enumerate(targets)
        ],
        "options": {
            "legend": {
                "displayMode": "list" if len(targets) <= 3 else "table",
                "placement": "bottom",
                "showLegend": len(targets) >= 2,
                "calcs": [] if len(targets) <= 3 else ["lastNotNull"],
            },
            "tooltip": {"mode": "multi", "sort": "desc"},
        },
        "fieldConfig": {
            "defaults": {
                "unit": unit,
                "custom": {
                    "drawStyle": "line",
                    "lineWidth": 2,
                    "fillOpacity": 18 if fills else 0,
                    "pointSize": 5,
                    "showPoints": "never",
                    "spanNulls": False,
                    "stacking": {"mode": "normal" if fills else "none", "group": "A"},
                    "scaleDistribution": (
                        {"type": "log", "log": 10} if log_scale else {"type": "linear"}
                    ),
                    "thresholdsStyle": {"mode": "dashed" if thresholds else "off"},
                },
                "thresholds": {"mode": "absolute", "steps": steps},
                "min": 0,
            },
            "overrides": overrides,
        },
    }


# --------------------------------------------------------------------------- #
#  A muszerfal
# --------------------------------------------------------------------------- #
def build() -> dict[str, Any]:
    panels: list[dict[str, Any]] = []

    # --- 1. Az SLO-k egy pillantasra -------------------------------------- #
    panels.append(row("SLO", 0))
    panels += [
        stat(
            "Elerhetoseg (30 nap)",
            'unitrack:sli_availability:ratio5m{environment=~"$environment"}',
            0,
            1,
            target=AVAILABILITY_TARGET,
            description="A nem-5xx valaszok aranya. Cel: 99%.",
        ),
        stat(
            "Keses (200 ms alatt)",
            'unitrack:sli_latency:ratio5m{environment=~"$environment"}',
            6,
            1,
            target=LATENCY_TARGET,
            description="A 200 ms alatt kiszolgalt kerések aranya. Cel: 95%.",
        ),
        stat(
            "Feldolgozasi frissesseg",
            'unitrack:sli_freshness:ratio30m{environment=~"$environment"}',
            12,
            1,
            target=FRESHNESS_TARGET,
            description=(
                "A 60 s alatt feldolgozott jegyzetek aranya. Ez az egyetlen SLI, "
                "ami eszreveszi, ha a worker csendben leall."
            ),
        ),
        stat(
            "Hibabudzse maradek (30 nap)",
            "clamp_min(1 - ((1 - avg_over_time("
            'unitrack:sli_availability:ratio5m{environment=~"$environment"}[30d])) '
            f"/ {1 - AVAILABILITY_TARGET:.4f}), 0)",
            18,
            1,
            target=0.25,
            unit="percentunit",
            decimals=1,
            description=(
                "Mennyi maradt az 1%-os hibabudzsebol. 0 = elfogyott: "
                "a kiadasok megallnak, mig vissza nem epul."
            ),
        ),
    ]

    # --- 2. Egesi sebesseg ------------------------------------------------- #
    panels.append(row("Egesi sebesseg (burn rate)", 5))
    panels += [
        timeseries(
            "Elerhetoseg: egesi sebesseg",
            [
                ('unitrack:burnrate_availability:5m{environment=~"$environment"}', "5 perc"),
                ('unitrack:burnrate_availability:1h{environment=~"$environment"}', "1 ora"),
                ('unitrack:burnrate_availability:6h{environment=~"$environment"}', "6 ora"),
            ],
            0,
            6,
            unit="short",
            log_scale=True,
            thresholds=[(6, "orange"), (14.4, "red")],
            description=(
                "1x = a budzse pontosan az ablak vegere fogy el. A szaggatott "
                "vonalak a riasztasi kuszobok: 6x (lassu) es 14.4x (gyors)."
            ),
        ),
        timeseries(
            "Keses: egesi sebesseg",
            [
                ('unitrack:burnrate_latency:5m{environment=~"$environment"}', "5 perc"),
                ('unitrack:burnrate_latency:1h{environment=~"$environment"}', "1 ora"),
            ],
            12,
            6,
            unit="short",
            log_scale=True,
            thresholds=[(6, "orange"), (14.4, "red")],
        ),
    ]

    # --- 3. Arany jelek ---------------------------------------------------- #
    panels.append(row("Forgalom, hibak, keses", 14))
    panels += [
        timeseries(
            "Kerések valasz-osztaly szerint",
            [
                (
                    "sum by (status_class) (rate(unitrack_http_requests_total"
                    '{environment=~"$environment"}[5m]))',
                    "{{status_class}}",
                )
            ],
            0,
            15,
            w=8,
            unit="reqps",
            fills=True,
            colors={"2xx": "green", "3xx": "blue", "4xx": "orange", "5xx": "red"},
        ),
        timeseries(
            "Keses (p50 / p95 / p99)",
            [
                (
                    f"histogram_quantile({q}, sum by (le) ("
                    "rate(unitrack_http_request_duration_seconds_bucket"
                    '{environment=~"$environment"}[5m])))',
                    name,
                )
                for q, name in ((0.50, "p50"), (0.95, "p95"), (0.99, "p99"))
            ],
            8,
            15,
            w=8,
            unit="s",
            thresholds=[(0.2, "orange")],
            description="A szaggatott vonal a 200 ms-os SLO-kuszob.",
        ),
        timeseries(
            "Hibaarany utvonal szerint (5xx)",
            [
                (
                    "topk(5, sum by (route) (rate(unitrack_http_requests_total"
                    '{environment=~"$environment",status_class="5xx"}[5m])))',
                    "{{route}}",
                )
            ],
            16,
            15,
            w=8,
            unit="reqps",
            description="A legtobbet hibazo ot utvonal. Ures panel = nincs 5xx.",
        ),
    ]

    # --- 4. Aszinkron feldolgozas ------------------------------------------ #
    panels.append(row("Aszinkron feldolgozas", 23))
    panels += [
        timeseries(
            "Sorhossz es varakozo elemek",
            [
                ('sum(unitrack_queue_depth{environment=~"$environment"})', "sor"),
                ('sum(unitrack_pending_items{environment=~"$environment"})', "varakozo jegyzet"),
            ],
            0,
            24,
            w=8,
            unit="short",
            description="Ha tartosan no, a worker nem birja - lasd a runbook 'worker' szakaszat.",
        ),
        timeseries(
            "Feldolgozasi keses (p95)",
            [
                (
                    "histogram_quantile(0.95, sum by (le) ("
                    "rate(unitrack_note_processing_latency_seconds_bucket"
                    '{environment=~"$environment"}[30m])))',
                    "p95",
                )
            ],
            8,
            24,
            w=8,
            unit="s",
            thresholds=[(60, "orange")],
            description="A feltoltestol a kesz allapotig. A kuszob 60 s.",
        ),
        timeseries(
            "Feladatok kimenet szerint",
            [
                (
                    'sum by (status) (rate(unitrack_jobs_total{environment=~"$environment"}[5m]))',
                    "{{status}}",
                ),
                (
                    'sum(rate(unitrack_job_retries_total{environment=~"$environment"}[5m]))',
                    "ujraprobalkozas",
                ),
            ],
            16,
            24,
            w=8,
            unit="short",
            fills=False,
            colors={"ok": "green", "failed": "red", "ujraprobalkozas": "orange"},
            description="Az ujraprobalkozas nem hiba: az atmeneti hibat igy keveri ki a rendszer.",
        ),
    ]

    # --- 5. Kulso szolgaltatas es uzemmod ---------------------------------- #
    panels.append(row("Kulso szolgaltatas", 32))
    panels += [
        timeseries(
            "GitHub-kerések kimenet szerint",
            [
                (
                    "sum by (outcome) (rate(unitrack_external_requests_total"
                    '{environment=~"$environment"}[5m]))',
                    "{{outcome}}",
                )
            ],
            0,
            33,
            w=8,
            unit="reqps",
            colors={"ok": "green", "error": "red", "rate_limited": "orange", "timeout": "yellow"},
        ),
        timeseries(
            "GitHub-kvota maradek",
            [
                (
                    'min(unitrack_external_rate_limit_remaining{environment=~"$environment"})',
                    "maradek keres",
                )
            ],
            8,
            33,
            w=8,
            unit="short",
            thresholds=[(200, "orange")],
        ),
        timeseries(
            "Degradalt uzemmod",
            [
                (
                    'max(unitrack_degraded_mode{environment=~"$environment"})',
                    "degradalt (1 = igen)",
                ),
                (
                    'max(unitrack_fault_injection_active{environment=~"$environment"})',
                    "hibainjektalas aktiv",
                ),
            ],
            16,
            33,
            w=8,
            unit="short",
            h=8,
            colors={"degradalt (1 = igen)": "orange", "hibainjektalas aktiv": "purple"},
            description=(
                "A degradalt uzemmod nem incidens: a GitHub elerhetetlen, de a "
                "gyorsitotar ervenyes, es a felulet nem hibazik."
            ),
        ),
    ]

    return {
        "uid": "unitrack-slo",
        "title": "UniTrack SLO",
        "description": (
            "Harom SLI, a hibabudzse es az arany jelek. Generalt fajl: scripts/build_dashboards.py"
        ),
        "tags": ["unitrack", "slo"],
        "timezone": "browser",
        "schemaVersion": 39,
        "version": 1,
        "editable": False,
        "refresh": "30s",
        "time": {"from": "now-6h", "to": "now"},
        "templating": {
            "list": [
                {
                    "name": "datasource",
                    "type": "datasource",
                    "query": "prometheus",
                    "current": {},
                    "hide": 0,
                    "label": "Adatforras",
                },
                {
                    "name": "environment",
                    "type": "query",
                    "datasource": DS,
                    "query": "label_values(unitrack_build_info, environment)",
                    "current": {"text": "All", "value": "$__all"},
                    "includeAll": True,
                    "multi": True,
                    "refresh": 2,
                    "label": "Kornyezet",
                },
            ]
        },
        "annotations": {
            "list": [
                {
                    "name": "Kiadasok",
                    "datasource": DS,
                    "enable": True,
                    "iconColor": "blue",
                    # A build_info cimkei valtoznak kiadaskor: ebbol lesz az annotacio.
                    "expr": 'changes(unitrack_build_info{environment=~"$environment"}[5m]) > 0',
                    "titleFormat": "Uj verzio",
                }
            ]
        },
        "panels": panels,
    }


HEADER = """# =============================================================================
#  GENERALT FAJL - NE SZERKESZD KOZVETLENUL
#
#  Forras:    scripts/build_dashboards.py
#  Generalas: make dashboards
#
#  A Grafana oldalkocsija a `grafana_dashboard: "1"` cimkere figyel. A
#  muszerfal igy kodban tarolt kivant allapot: a feluleten vegzett kezi
#  modositast a kovetkezo Argo CD szinkronizalas visszaallitja.
# =============================================================================
"""


class _Block(str):
    """Olyan string, amit a YAML blokk-skalarkent ir ki (`|`).

    Egy sorba zsufolt 60 kB JSON-t nem lehet atnezni a git diffben.
    """


yaml.add_representer(
    _Block,
    lambda dumper, data: dumper.represent_scalar("tag:yaml.org,2002:str", data, style="|"),
    Dumper=yaml.SafeDumper,
)


def render_configmap(dashboards: dict[str, str]) -> str:
    documents = []
    for filename, serialized in sorted(dashboards.items()):
        manifest = {
            "apiVersion": "v1",
            "kind": "ConfigMap",
            "metadata": {
                "name": f"grafana-dashboard-{Path(filename).stem}",
                "labels": {
                    "grafana_dashboard": "1",
                    "app.kubernetes.io/part-of": "unitrack",
                    "app.kubernetes.io/managed-by": "argocd",
                },
                "annotations": {
                    "grafana_folder": "UniTrack",
                    "unitrack.io/source": "scripts/build_dashboards.py",
                },
            },
            "data": {filename: _Block(serialized)},
        }
        documents.append(
            yaml.safe_dump(manifest, allow_unicode=True, sort_keys=False, width=10_000)
        )
    return HEADER + "---\n".join(documents)


def main() -> int:
    dashboard = build()
    serialized = json.dumps(dashboard, indent=2, ensure_ascii=False) + "\n"
    configmap = render_configmap({DASHBOARD_JSON.name: serialized})

    if "--check" in sys.argv:
        # Nem eleg kiirni, hogy "elavult": a KULONBSEGET is megmutatjuk,
        # kulonben a CI-ban csak talalgatni lehet, mi valtozott.
        stale = []
        for path, expected in ((DASHBOARD_JSON, serialized), (CONFIGMAP, configmap)):
            actual = path.read_text(encoding="utf-8") if path.exists() else ""
            if actual != expected:
                stale.append((path, actual, expected))

        if stale:
            print("HIBA: elavult generalt fajl.\n")
            for path, actual, expected in stale:
                rel = path.relative_to(ROOT)
                if not actual:
                    print(f"  {rel}: HIANYZIK\n")
                    continue
                diff = difflib.unified_diff(
                    actual.splitlines(keepends=True),
                    expected.splitlines(keepends=True),
                    fromfile=f"{rel} (commitolt)",
                    tofile=f"{rel} (generalt)",
                    n=1,
                )
                lines = list(diff)
                print(f"  {rel}: {len(lines)} sornyi elteres")
                for line in lines[:40]:
                    print("    " + line.rstrip("\n"))
                if len(lines) > 40:
                    print(f"    ... es meg {len(lines) - 40} sor")
                print()
            print("  Futtasd: make dashboards   majd commitold a valtozast.")
            return 1

        print("A generalt fajlok frissek.")
        return 0

    DASHBOARD_DIR.mkdir(parents=True, exist_ok=True)
    DASHBOARD_JSON.write_text(serialized, encoding="utf-8")
    CONFIGMAP.write_text(configmap, encoding="utf-8")

    rows = sum(1 for panel in dashboard["panels"] if panel["type"] == "row")
    tiles = len(dashboard["panels"]) - rows
    print(f"{rows} szakasz, {tiles} panel -> {DASHBOARD_JSON.relative_to(ROOT)}")
    print(f"                          -> {CONFIGMAP.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
