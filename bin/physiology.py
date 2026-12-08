#!/usr/bin/env python3
"""pyauto-brain physiology [--json] — list the Physiology registry.
pyauto-brain physiology reflexes [--replay <slot dir>] [--review-at <iso>] [--json]
    — Autonomic (master orchestrator)'s reflexes and their set points; with
    --replay, what they would have said on a recorded shift.

A read-only surface over config/physiology.yaml: the four processes and Autonomic
(master orchestrator), each with its paired name, kind, status, executor,
unattended merge tiers and task sources. It decides nothing and starts
nothing. ORGANISM.md "Physiology: processes and Life" says what the layer is.

`reflexes --replay` reads a slot directory (the watcher's `tick.log` and
`counters.json`) and prints each anomaly at the tick that raised it. It reads
only; it needs no watcher and writes nothing. Reflexes report only in epic
physiology-life phase 4: none of them acts.

Exit: 0 listed; 1 the registry is invalid (bin/physiology_sync.py names the
fault) or the slot has no tick.log; 2 usage.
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


def _reflex_modules():
    """The reflexes and the digest's refusal reading, on the paths the
    physiology contract sets up."""
    sys.path.insert(0, str(BRAIN_HOME / "agents" / "physiology"))
    import _contract  # noqa: E402,F401 — puts the batch and sizing dirs on sys.path
    import _digest  # noqa: E402
    import _reflexes  # noqa: E402
    return _reflexes, _digest


def _slot_review_at(slot: Path) -> str:
    """`review-at:` from the brief copy the watcher keeps in the slot."""
    import _brief  # noqa: E402 — on sys.path once _reflex_modules ran
    try:
        top = _brief.parse((slot / f"{slot.name}.md").read_text(encoding="utf-8"))["top"]
    except (OSError, _brief.BriefError):
        return ""
    return (top.get("review-at") or {}).get("value", "")


def reflexes_main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(
        prog="pyauto-brain physiology reflexes",
        description="Autonomic (master orchestrator)'s reflexes and their set points; "
                    "with --replay, what they say on a recorded slot (read-only).")
    ap.add_argument("--replay", type=Path, metavar="SLOT",
                    help="a slot directory holding tick.log and counters.json")
    ap.add_argument("--review-at", default="",
                    help="the shift's review-at, when the slot does not record it")
    ap.add_argument("--json", action="store_true", help="print JSON")
    args = ap.parse_args(argv)
    _reflexes, _digest = _reflex_modules()
    if args.replay is None:
        table = [{"reflex": k, "words": w, "set_point": _reflexes.SET_POINTS.get(k, {})}
                 for k, w in _reflexes.REFLEXES.items()]
        if args.json:
            print(json.dumps(table, indent=2))
        else:
            print("Autonomic (master orchestrator) — reflexes (report only)\n")
            for r in table:
                sp = ", ".join(f"{k} {v}" for k, v in r["set_point"].items()) or "any"
                print(f"  {r['reflex']:<17} {r['words']} (set point: {sp})")
        return 0
    slot = args.replay
    if not (slot / _reflexes.TICK_LOG).is_file():
        print(f"physiology reflexes: no {_reflexes.TICK_LOG} in {slot}", file=sys.stderr)
        return 1
    review_at = args.review_at or _slot_review_at(slot)
    found = _reflexes.replay(slot, review_at=review_at,
                             refusal_class=_digest.refusal_class,
                             shift_wide=lambda cls: bool(_digest.SHIFT_WIDE_RE.match(cls)))
    if args.json:
        print(json.dumps([{"at": at, **a} for at, a in found], indent=2))
        return 0
    print(f"Replay of {slot.name}: {len(found)} reflex"
          f"{'es' if len(found) != 1 else ''} fired (review-at {review_at or 'unknown'})")
    for at, a in found:
        print(f"  {at}  {a['line']}")
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["reflexes"]:
        return reflexes_main(argv[1:])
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
