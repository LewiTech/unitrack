#!/usr/bin/env python3
"""A `tofu fmt` igazitasi szabalyanak ellenorzese es alkalmazasa.

Miert kell: a CI futtat `tofu fmt -check`-et, de a tofu nincs mindenhol
telepitve. Ez a szkript ugyanazt az EGY szabalyt valositja meg, ami a
gyakorlatban elfordul:

    Egymast koveto, azonos behuzasu `kulcs = ertek` sorok blokkjaban az `=`
    jelek egy oszlopba kerulnek, a leghosszabb kulcs utan egy szokozzel.

Ket dolog NEM tartozik a blokkba, es megtori:
  * ures sor, komment, vagy mas szerkezetu sor;
  * olyan sor, aminek az erteke tobbsoros blokkot NYIT (`= {` vagy `= [`) -
    ezt a tofu fmt sem igazitja a korulotte levokhoz.

Ez nem teljes formazo: a `tofu fmt` a CI-ban tovabbra is a vegso szo.

    python scripts/hcl_align.py           # igazitas
    python scripts/hcl_align.py --check   # csak ellenorzes (nem ir)
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOFU_DIR = ROOT / "infra" / "tofu"

ASSIGN = re.compile(r"^(\s*)([A-Za-z_][A-Za-z0-9_-]*)\s*=\s*(\S.*)$")


HEREDOC = re.compile(r"<<-?([A-Za-z_][A-Za-z0-9_]*)\s*$")


def align(text: str) -> str:
    lines = text.splitlines()
    out = list(lines)
    block: list[tuple[int, str, str, str]] = []

    def flush() -> None:
        if block:
            width = max(len(key) for _, _, key, _ in block)
            for index, indent, key, rest in block:
                out[index] = f"{indent}{key.ljust(width)} = {rest}"
            block.clear()

    heredoc: str | None = None

    for index, raw in enumerate(lines):
        # A heredoc TARTALMA nyers szoveg (itt: shell-script). A `tofu fmt`
        # nem nyul hozza, es mi sem nyulhatunk: a `KUBECONFIG='...' kubectl`
        # ertekadasnak latszik, de ha szokozoket teszunk a `=` köré,
        # ervenytelen shell-parancs lesz belole.
        if heredoc is not None:
            if raw.strip() == heredoc:
                heredoc = None
            continue

        opener = HEREDOC.search(raw)
        if opener:
            heredoc = opener.group(1)
            match = ASSIGN.match(raw)
            if match:
                indent, key, rest = match.groups()
                flush()
                out[index] = f"{indent}{key} = {rest.rstrip()}"
            else:
                flush()
            continue

        match = ASSIGN.match(raw)
        if not match:
            flush()
            continue
        indent, key, rest = match.groups()
        rest = rest.rstrip()
        # Tobbsoros blokkot nyito ertek: a fmt ezt nem igazitja.
        if rest in ("{", "["):
            flush()
            out[index] = f"{indent}{key} = {rest}"
            continue
        if block and block[-1][1] != indent:
            flush()
        block.append((index, indent, key, rest))
    flush()

    result = "\n".join(out)
    return result + "\n" if text.endswith("\n") else result


def main(argv: list[str]) -> int:
    check_only = "--check" in argv
    stale = []
    for path in sorted(TOFU_DIR.glob("*.tf")):
        original = path.read_text(encoding="utf-8")
        aligned = align(original)
        if aligned == original:
            continue
        stale.append(path.relative_to(ROOT))
        if not check_only:
            path.write_text(aligned, encoding="utf-8")

    if check_only:
        if stale:
            print("Igazitast igenyel (futtasd: python scripts/hcl_align.py):")
            for path in stale:
                print(f"  {path}")
            return 1
        print("Minden .tf fajl igazitasa rendben.")
        return 0

    print("Igazitva:", ", ".join(str(p) for p in stale) if stale else "nem kellett")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
