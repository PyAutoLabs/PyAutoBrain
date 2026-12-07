#!/usr/bin/env python3
"""pyauto-brain physiology [--json] — list the Physiology registry.

A read-only surface over config/physiology.yaml: the four processes and Life
(master orchestrator), each with its paired name, kind, status, executor,
unattended merge tiers and task sources. It decides nothing and starts
nothing. ORGANISM.md "Physiology: processes and Life" says what the layer is.

Exit: 0 listed; 1 the registry is invalid (bin/physiology_sync.py names the
fault); 2 usage.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from physiology_sync import BRAIN_HOME, RegistryError, label, load  # noqa: E402


def _words(items: list) -> str:
    return ", ".join(map(str, items)) or "none"


def render_text(entries: list[dict]) -> str:
    width = max(len(label(e)) for e in entries)
    out = ["Physiology — the processes and their supervisor (config/physiology.yaml)", ""]
    for e in entries:
        out.append(f"  {label(e):<{width}}  {e['kind']:<10}  {e['status']}")
        out.append(f"  {'':<{width}}  {e['role']}")
        details = []
        if e["executor"]:
            details.append(f"executor {e['executor']}")
        details.append(f"merges unattended: {_words(e['merge-tiers'])}")
        if e["sources"]:
            details.append(f"sources: {_words(e['sources'])}")
        out.append(f"  {'':<{width}}  " + " · ".join(details))
    return "\n".join(out)


def as_json(entries: list[dict]) -> str:
    return json.dumps([{**e, "label": label(e)} for e in entries], indent=2)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="pyauto-brain physiology",
        description="List the Physiology registry (read-only).")
    ap.add_argument("--json", action="store_true", help="print the registry as JSON")
    ap.add_argument("--brain", type=Path, default=BRAIN_HOME, help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    try:
        entries = load(args.brain)
    except RegistryError as exc:
        print(f"physiology: invalid registry:\n{exc}", file=sys.stderr)
        return 1
    print(as_json(entries) if args.json else render_text(entries))
    return 0


if __name__ == "__main__":
    sys.exit(main())
