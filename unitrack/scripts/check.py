#!/usr/bin/env python3
"""Statikus ellenorzesek, amiket nem fed le sem a teszt, sem a linter.

Egyetlen szkript, hat ellenorzessel. Mindegyik olyan hibat fog meg, ami
kulonben CSENDBEN maradna, es csak futas kozben derulne ki:

  templates  - elirt Jinja makronev vagy hianyzo teszthorgony
  helm       - nem letezo ertekut (`helm template` csak ures stringet rendere)
  tofu       - nem ertelmezheto HCL
  envs       - a ket kornyezet valoban elkulonitett-e
  slo        - az SLO celok egyeznek-e harom helyen
  images     - a kep-hivatkozasok kisbetusek-e (OCI-kovetelmeny)

Futtatas:
    python scripts/check.py           # mind
    python scripts/check.py helm slo  # csak a megadottak
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
CHART = ROOT / "deploy" / "helm" / "unitrack"
TEMPLATES = ROOT / "app" / "web" / "templates"
ENVIRONMENTS = ROOT / "deploy" / "environments"
RULES = CHART / "files" / "alert-rules.yaml"
DASHBOARDS = ROOT / "observability" / "grafana" / "dashboards"


def ok(message: str) -> None:
    print(f"  [ok]   {message}")


def bad(problems: list[str], message: str) -> None:
    print(f"  [HIBA] {message}")
    problems.append(message)


# --------------------------------------------------------------------------- #
#  1. Jinja template-ek
# --------------------------------------------------------------------------- #
# A felulet stabil horgonyai. Az integracios tesztek ezekre tamaszkodnak
# (tests/integration/test_htmx_surface.py), es a `make smoke` is ezeket keresi.
REQUIRED_TESTIDS = (
    "login-form",
    "semester-form",
    "course-form",
    "course-list",
    "credit-total",
    "note-upload-form",
    "note-list",
    "note-row",
    "note-retry",
    "repo-card",
    "event-row",
    "system-banner",
    "flash",
)


def check_templates(problems: list[str]) -> None:
    sys.path.insert(0, str(ROOT))
    from jinja2 import Environment, FileSystemLoader, select_autoescape

    from app.web.filters import FILTERS, GLOBALS

    env = Environment(
        loader=FileSystemLoader(str(TEMPLATES)),
        autoescape=select_autoescape(["html"]),
        trim_blocks=True,
        lstrip_blocks=True,
    )
    env.filters.update(FILTERS)
    env.globals.update(GLOBALS)

    files = sorted(TEMPLATES.rglob("*.html"))
    for path in files:
        try:
            env.get_template(path.relative_to(TEMPLATES).as_posix())
        except Exception as exc:
            bad(problems, f"template: {path.name}: {exc}")
    markup = "\n".join(path.read_text(encoding="utf-8") for path in files)
    for name in REQUIRED_TESTIDS:
        if f'data-testid="{name}"' not in markup:
            bad(problems, f'template: hianyzo teszthorgony: data-testid="{name}"')

    # Az onmagat leallito pollozas: a `hx-trigger` legyen felteteles.
    macro = TEMPLATES / "macros" / "note_row.html"
    content = macro.read_text(encoding="utf-8") if macro.exists() else ""
    if "hx-trigger" in content and "{% if" not in content:
        bad(problems, "template: a note_row makro felteteles blokk nelkul pollozik")
    ok(f"{len(files)} template leforditva, {len(REQUIRED_TESTIDS)} teszthorgony megvan")


# --------------------------------------------------------------------------- #
#  2. Helm chart
# --------------------------------------------------------------------------- #
def _flatten(data: Any, prefix: str = "") -> set[str]:
    paths: set[str] = set()
    if isinstance(data, dict):
        for key, value in data.items():
            path = f"{prefix}{key}"
            paths.add(path)
            paths |= _flatten(value, f"{path}.")
    return paths


def check_helm(problems: list[str]) -> None:
    values = yaml.safe_load((CHART / "values.yaml").read_text(encoding="utf-8"))
    known = _flatten(values)
    builtin = ("Release.", "Chart.", "Template.", "Capabilities.", "Files.")
    action = re.compile(r"\{\{-?\s*(.*?)\s*-?\}\}", re.DOTALL)
    value_ref = re.compile(r"[\$\.]Values\.([A-Za-z0-9_.]+)")
    openers = ("if ", "if(", "range ", "range(", "with ", "with(", "define ", "block ")

    files = sorted((CHART / "templates").glob("*"))
    for path in files:
        text = path.read_text(encoding="utf-8")

        depth = 0
        for body in (item.strip() for item in action.findall(text)):
            if body.startswith(openers):
                depth += 1
            elif body == "end":
                depth -= 1
        if depth != 0:
            bad(problems, f"helm: {path.name}: {depth} lezaratlan blokk")

        for reference in value_ref.findall(text):
            if reference.startswith(builtin) or reference.endswith(".keys"):
                continue
            if reference not in known:
                bad(problems, f"helm: {path.name}: nem letezo ertekut: .Values.{reference}")

        if "\t" in text:
            bad(problems, f"helm: {path.name}: tabulator a YAML-ban")

    for env_file in sorted(ENVIRONMENTS.glob("*/values.yaml")):
        overrides = yaml.safe_load(env_file.read_text(encoding="utf-8")) or {}
        for path_name in _flatten(overrides):
            if path_name not in known:
                bad(problems, f"helm: {env_file.parent.name}: a chart nem ismeri: {path_name}")

    ok(f"{len(files)} template, {len(known)} ismert ertekut")


# --------------------------------------------------------------------------- #
#  3. OpenTofu
# --------------------------------------------------------------------------- #
def check_tofu(problems: list[str]) -> None:
    import hcl2
    from hcl_align import align

    files = sorted((ROOT / "infra" / "tofu").glob("*.tf"))
    if not files:
        bad(problems, "tofu: nincs .tf fajl")
        return
    for path in files:
        text = path.read_text(encoding="utf-8")
        try:
            with path.open(encoding="utf-8") as handle:
                hcl2.load(handle)
        except Exception as exc:
            bad(problems, f"tofu: {path.name}: {exc}")
        # A CI `tofu fmt -check`-et futtat. A tofu itt nincs telepitve, de az
        # igazitasi szabaly enelkul is ellenorizheto - korabban EZ bukott el
        # a CI-ban, miutan minden helyi ellenorzo zold volt.
        if align(text) != text:
            bad(
                problems,
                f"tofu: {path.name}: igazitas hianyzik (futtasd: python scripts/hcl_align.py)",
            )
    ok(f"{len(files)} .tf fajl ertelmezheto es igazitott")


# --------------------------------------------------------------------------- #
#  4. Kornyezet-elkulonites
# --------------------------------------------------------------------------- #
MUST_DIFFER = (
    "environment",
    "secrets.existingSecret",
    "ingress.host",
    "api.replicaCount",
    "api.readinessMode",
    "config.logLevel",
)


def _get(data: dict, path: str) -> Any:
    node: Any = data
    for part in path.split("."):
        if not isinstance(node, dict) or part not in node:
            return None
        node = node[part]
    return node


def check_envs(problems: list[str]) -> None:
    loaded = {
        path.parent.name: yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        for path in sorted(ENVIRONMENTS.glob("*/values.yaml"))
    }
    if len(loaded) < 2:
        bad(problems, "envs: legalabb ket kornyezet kell")
        return

    for key in MUST_DIFFER:
        values = [str(_get(data, key)) for data in loaded.values()]
        if len(set(values)) < len(values):
            bad(problems, f"envs: {key} azonos minden kornyezetben ({values[0]})")

    for name, data in loaded.items():
        if _get(data, "config.faultInject"):
            bad(problems, f"envs: {name}: hibainjektalas nem lehet ertekfajlban rogzitve")
        if not _get(data, "monitoring.serviceMonitor.enabled"):
            bad(problems, f"envs: {name}: a metrika-gyujtes kotelezo")

    # A prod kiadas NEM lehet automatikus: a verziovaltas tudatos dontes.
    apps = ROOT / "deploy" / "argocd" / "apps"
    prod = yaml.safe_load((apps / "unitrack-prod.yaml").read_text(encoding="utf-8"))
    dev = yaml.safe_load((apps / "unitrack-dev.yaml").read_text(encoding="utf-8"))
    if "automated" in prod["spec"].get("syncPolicy", {}):
        bad(problems, "envs: a prod automatikusan szinkronizal - kezi jovahagyas kell")
    if "automated" not in dev["spec"].get("syncPolicy", {}):
        bad(problems, "envs: a dev nem szinkronizal automatikusan")

    ok(f"{', '.join(sorted(loaded))} elkulonitett; a prod kiadas kezi jovahagyas")


# --------------------------------------------------------------------------- #
#  5. SLO celok egyezese
# --------------------------------------------------------------------------- #
def check_slo(problems: list[str]) -> None:
    rules_text = RULES.read_text(encoding="utf-8")
    rules = yaml.safe_load(rules_text)
    values = yaml.safe_load((CHART / "values.yaml").read_text(encoding="utf-8"))
    api_text = (ROOT / "app" / "api" / "system.py").read_text(encoding="utf-8")

    targets = {
        "availability": float(values["monitoring"]["slo"]["availabilityTarget"]),
        "latency": float(values["monitoring"]["slo"]["latencyTarget"]),
        "processing_freshness": float(values["monitoring"]["slo"]["processingFreshnessTarget"]),
    }
    target_pattern = r'"name":\s*"(\w+)".*?"target":\s*([\d.]+)'
    api_targets = {
        name: float(target) for name, target in re.findall(target_pattern, api_text, re.DOTALL)
    }
    budgets: dict[str, set[float]] = {}
    for group in rules["groups"]:
        for rule in group["rules"]:
            name = rule.get("record", "")
            if name.startswith("unitrack:burnrate_"):
                slo = name.split("burnrate_")[1].split(":")[0]
                found = re.findall(r"/\s*(0\.\d+)\s*$", rule["expr"].strip())
                if found:
                    budgets.setdefault(slo, set()).add(float(found[-1]))

    for slo, target in targets.items():
        if api_targets.get(slo) != target:
            bad(problems, f"slo: {slo}: a /slo vegpont {api_targets.get(slo)}, a chart {target}")
        values_set = budgets.get(slo)
        if values_set:
            if len(values_set) > 1:
                bad(problems, f"slo: {slo}: tobb hibabudzse a szabalyokban: {values_set}")
            elif abs(next(iter(values_set)) - (1 - target)) > 1e-9:
                bad(problems, f"slo: {slo}: a szabaly budzseje nem {1 - target:.3f}")

    freshness = targets["processing_freshness"]
    if f"unitrack:sli_freshness:ratio30m < {freshness}" not in rules_text:
        bad(problems, f"slo: a frissesseg-riasztas kuszobe nem {freshness}")

    # A dashboard csak letezo metrikara hivatkozhat.
    declared = set(
        re.findall(
            r'"(unitrack_[a-z_]+)"', (ROOT / "app" / "observability.py").read_text(encoding="utf-8")
        )
    )
    known = declared | {
        f"{name}{suffix}"
        for name in declared
        for suffix in ("_bucket", "_count", "_sum", "_total", "_info")
    }
    for path in sorted(DASHBOARDS.glob("*.json")):
        serialized = path.read_text(encoding="utf-8")
        try:
            json.loads(serialized)
        except json.JSONDecodeError as exc:
            bad(problems, f"slo: {path.name}: ervenytelen JSON - {exc}")
            continue
        for name in sorted(set(re.findall(r"\bunitrack_[a-z_]+", serialized)) - known):
            bad(problems, f"slo: {path.name}: a kod nem hozza letre: {name}")

    ok(f"{len(targets)} SLO cel egyezik a chartban, a szabalyokban es a /slo vegponton")


# --------------------------------------------------------------------------- #
#  images - a konteneres kep-hivatkozasok ervenyessege
#
#  Az OCI-hivatkozasok nevtere CSAK kisbetus lehet. A GitHub-felhasznalonev
#  viszont lehet nagybetus, es a `COMMITS.md` elokeszito lepese szo szerint
#  helyettesiti be: igy lesz `ghcr.io/LewiTech/unitrack`, amitol a kubelet
#  nem pull-hibat ad, hanem ezt:
#      Status: InvalidImageName
#  A hibauzenet nem mondja meg, mi a baj a nevvel, es a Helm-sablon, a
#  `helm template` es a `kubectl apply` mind elfogadja - csak a kubelet nem.
#  Ezert ellenorizzuk itt, a forrasnal.
# --------------------------------------------------------------------------- #
PLACEHOLDER = "OWNER"
OCI_REF = re.compile(r"\b((?:ghcr\.io|docker\.io|quay\.io|registry\.k8s\.io)/[^\s\"'`,}]+)")


def check_images(problems: list[str]) -> None:
    files = sorted(ROOT.glob("deploy/**/*.yaml"))
    refs: list[tuple[str, int, str]] = []
    for path in files:
        rel = str(path.relative_to(ROOT))
        for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if line.lstrip().startswith("#"):
                continue
            for ref in OCI_REF.findall(line):
                refs.append((rel, lineno, ref))

    def path_of(ref: str) -> str:
        """A regiszter utani resz, tag/digest nelkul."""
        return ref.split("/", 1)[1].split("@")[0].rsplit(":", 1)[0]

    def namespace_of(ref: str) -> str:
        """Csak az ELSO utvonalszegmens: ghcr.io/OWNER/unitrack -> OWNER."""
        return path_of(ref).split("/")[0]

    placeholders = [r for r in refs if namespace_of(r[2]) == PLACEHOLDER]
    replaced = [r for r in refs if namespace_of(r[2]) != PLACEHOLDER]

    # A `OWNER` helyorzo a sablon SZANDEKOS allapota, nem hiba.
    for rel, lineno, ref in replaced:
        path_part = path_of(ref)
        if path_part != path_part.lower():
            bad(
                problems,
                f"{rel}:{lineno}: nagybetus kep-hivatkozas: {ref} -> helyesen: {ref.lower()}",
            )

    # Felig kicserelt allapot: ez a csendes torespont. Ilyenkor egy resz a
    # sajat repora mutat, mas resz meg a helyorzore - a telepites egy resze
    # mukodik, a masik nem, es a hiba csak futaskor derul ki.
    if placeholders and replaced:
        bad(
            problems,
            f"vegyes allapot: {len(replaced)} kep-hivatkozas mar ki van "
            f"cserelve, {len(placeholders)} viszont meg a '{PLACEHOLDER}' "
            f"helyorzore mutat (elso: {placeholders[0][0]}:{placeholders[0][1]})",
        )

    if not problems:
        if placeholders and not replaced:
            ok(f"{len(refs)} kep-hivatkozas, mind a '{PLACEHOLDER}' helyorzovel (sablon-allapot)")
        else:
            ok(f"{len(refs)} kep-hivatkozas: mind kisbetus")


CHECKS = {
    "templates": check_templates,
    "helm": check_helm,
    "tofu": check_tofu,
    "envs": check_envs,
    "slo": check_slo,
    "images": check_images,
}


def main(argv: list[str]) -> int:
    selected = argv or list(CHECKS)
    unknown = [name for name in selected if name not in CHECKS]
    if unknown:
        print(f"Ismeretlen ellenorzes: {unknown}. Elerheto: {list(CHECKS)}")
        return 2

    problems: list[str] = []
    for name in selected:
        print(f"{name}:")
        CHECKS[name](problems)

    print()
    if problems:
        print(f"{len(problems)} problema.")
        return 1
    print("Minden ellenorzes rendben.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
