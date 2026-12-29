#!/usr/bin/env python3
"""Sync and drift-check the Physiology registry (config/physiology.yaml).

config/physiology.yaml is the single source of process identity: Growth (dev
orchestrator), Homeostasis (maintenance orchestrator), Metabolism (science
orchestrator), Adaptation (experiment orchestrator), Remodelling (architecture
orchestrator), Digestion (software waste orchestrator), Reflection (knowledge review
orchestrator) and Autonomic (master orchestrator). This script renders it into the marked generated blocks that
show those names, modelled on PyAutoMind's `scripts/repos_sync.py`:

  * ORGANISM.md                            — the process list in "Physiology:
                                             processes and Life"
  * docs/concepts/physiology.md            — the process table on the Read the
                                             Docs page
  * bin/pyauto-brain                       — the `PHYSIOLOGY_*` roster, read by
                                             the board's directory
  * agents/physiology/_physiology.py       — the registry as a Python dict, for
                                             the brief's `process:` key and the
                                             process contract modules
  * agents/conductors/batch/_status.py     — the shift labels the Mind
                                             dashboard shows (that module stays
                                             stdlib-only, so it carries a
                                             generated block, not a yaml read)

Usage:
    python3 bin/physiology_sync.py [--check]   # drift check only (default)
    python3 bin/physiology_sync.py --write     # regenerate the blocks, then check
    python3 bin/physiology_sync.py --brain <dir>
                                               # a Brain checkout other than
                                               # this one (tests use a copy)

Exit: 0 clean; 1 drift, a missing marker pair or an invalid registry (each
named on stderr); 2 usage.

It decides nothing and starts nothing; it only writes the generated blocks.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

BRAIN_HOME = Path(__file__).resolve().parents[1]
REGISTRY = Path("config/physiology.yaml")

KEYS = ("name", "display", "descriptive", "role", "kind", "status", "sources",
        "executor", "merge-tiers", "board", "goals-prefix", "code")
KINDS = ("process", "supervisor")
STATUSES = ("live", "planned", "building")
EXECUTORS = ("pr-worker", "ral-packet", "campaign", "review")
#: Executors that only read and report. They never merge, whatever their status.
READ_ONLY_EXECUTORS = ("review",)
TIERS = ("notify", "glance", "judge")

MD_BEGIN = "<!-- physiology_sync:begin -->"
MD_END = "<!-- physiology_sync:end -->"
CODE_BEGIN = "# physiology_sync:begin — generated from config/physiology.yaml; edit the yaml, then run bin/physiology_sync.py --write"
CODE_END = "# physiology_sync:end"


class RegistryError(ValueError):
    pass


def label(entry: dict) -> str:
    """The paired name every rendering shows: `Growth (dev orchestrator)`."""
    return f"{entry['display']} ({entry['descriptive']})"


def load(brain: Path) -> list[dict]:
    """The registry's entries, validated. Raises RegistryError on any fault."""
    try:
        import yaml
    except ImportError as exc:  # pragma: no cover - the suite installs it
        raise RegistryError("PyYAML is required (pip install pyyaml)") from exc
    path = brain / REGISTRY
    if not path.is_file():
        raise RegistryError(f"{REGISTRY}: not found")
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    entries = data.get("physiology")
    if not isinstance(entries, list) or not entries:
        raise RegistryError(f"{REGISTRY}: no `physiology:` list")
    problems = []
    names = []
    for i, e in enumerate(entries):
        where = f"{REGISTRY} entry {i + 1}"
        if not isinstance(e, dict):
            problems.append(f"{where}: not a mapping")
            continue
        missing = [k for k in KEYS if k not in e]
        extra = [k for k in e if k not in KEYS]
        if missing:
            problems.append(f"{where}: missing {', '.join(missing)}")
        if extra:
            problems.append(f"{where}: unknown key {', '.join(extra)}")
        if missing:
            continue
        where = f"{REGISTRY} `{e['name']}`"
        names.append(e["name"])
        if not re.fullmatch(r"[a-z][a-z0-9-]*", str(e["name"])):
            problems.append(f"{where}: name must be lower-case kebab")
        for k in ("display", "descriptive", "role"):
            if not isinstance(e[k], str) or not e[k].strip():
                problems.append(f"{where}: `{k}` must be a non-empty string")
        if e["kind"] not in KINDS:
            problems.append(f"{where}: kind must be one of {', '.join(KINDS)}")
        if e["status"] not in STATUSES:
            problems.append(f"{where}: status must be one of {', '.join(STATUSES)}")
        for k in ("sources", "merge-tiers"):
            if not isinstance(e[k], list):
                problems.append(f"{where}: `{k}` must be a list")
        if isinstance(e["merge-tiers"], list):
            bad = [t for t in e["merge-tiers"] if t not in TIERS]
            if bad:
                problems.append(f"{where}: unknown merge tier {', '.join(map(str, bad))}")
            if "judge" in e["merge-tiers"]:
                problems.append(f"{where}: `judge` never merges unattended")
            if e["merge-tiers"] and (e["status"] != "live" or e["kind"] != "process"):
                problems.append(f"{where}: only a live process may merge unattended")
            if e["merge-tiers"] and e["executor"] in READ_ONLY_EXECUTORS:
                problems.append(f"{where}: executor {e['executor']} is read-only and never merges")
        if e["kind"] == "process" and e["executor"] not in EXECUTORS:
            problems.append(f"{where}: executor must be one of {', '.join(EXECUTORS)}")
        if e["kind"] == "supervisor" and e["executor"]:
            problems.append(f"{where}: the supervisor has no executor")
        for k in ("board", "goals-prefix", "code"):
            if not isinstance(e[k], str):
                problems.append(f"{where}: `{k}` must be a string (\"\" when none)")
    if len(set(names)) != len(names):
        problems.append(f"{REGISTRY}: duplicate names")
    if sum(1 for e in entries if isinstance(e, dict) and e.get("kind") == "supervisor") != 1:
        problems.append(f"{REGISTRY}: exactly one entry must be the supervisor")
    live = {e["name"] for e in entries if isinstance(e, dict)
            and e.get("kind") == "process" and e.get("status") == "live"}
    for needed in ("growth", "homeostasis"):
        if needed not in live:
            # `_status.process_label` reads a shift record as one of these two.
            problems.append(f"{REGISTRY}: `{needed}` must be a live process "
                            "(the dashboard's shift label reads it)")
    if problems:
        raise RegistryError("\n".join(problems))
    return entries


# ----------------------------------------------------------------- renders ---

def render_organism(entries: list[dict]) -> str:
    """The process list in ORGANISM.md: one bullet per process, the paired
    name in bold, then its role and its status. Autonomic (master orchestrator),
    the supervisor, is described in the prose after the list."""
    lines = []
    for e in entries:
        if e["kind"] != "process":
            continue
        role = e["role"][:1].lower() + e["role"][1:]
        lines.append(f"- **{label(e)}** {role} Status: {e['status']}.")
    return "\n".join(lines)


def render_docs(entries: list[dict]) -> str:
    """The process table on the Read the Docs concepts page."""
    lines = ["| Process | What it does | Status |", "|---|---|---|"]
    lines += [f"| **{label(e)}** | {e['role']} | {e['status']} |"
              for e in entries if e["kind"] == "process"]
    return "\n".join(lines)


def _bash_str(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"').replace("$", "\\$").replace("`", "\\`") + '"'


def render_router(entries: list[dict]) -> str:
    """The `PHYSIOLOGY_*` arrays in bin/pyauto-brain, beside CONDUCTOR_ORDER."""
    names = " ".join(e["name"] for e in entries)
    out = [f"PHYSIOLOGY_ORDER=({names})"]
    for var, value in (("PHYSIOLOGY_LABEL", label),
                       ("PHYSIOLOGY_STATUS", lambda e: e["status"]),
                       ("PHYSIOLOGY_ROLE", lambda e: e["role"])):
        out.append(f"declare -A {var}=(")
        out += [f"  [{e['name']}]={_bash_str(value(e))}" for e in entries]
        out.append(")")
    return "\n".join(out)


def render_status(entries: list[dict]) -> str:
    """The shift labels `_status.py` shows: the live processes only, the two a
    shift record can be read as today."""
    out = ["#: The paired name of each live process, keyed by registry name.",
           "PROCESS_LABEL = {"]
    out += [f"    {e['name']!r}: {label(e)!r},"
            for e in entries if e["kind"] == "process" and e["status"] == "live"]
    out.append("}")
    return "\n".join(out)


def render_registry(entries: list[dict]) -> str:
    """The importable registry in agents/physiology/_physiology.py: every
    entry by name, and the live processes a brief may name."""
    out = ["#: Every registry entry, by name, as config/physiology.yaml holds it.",
           "PROCESSES = {"]
    for e in entries:
        fields = {"label": label(e), "display": e["display"],
                  "descriptive": e["descriptive"], "kind": e["kind"],
                  "status": e["status"], "executor": e["executor"],
                  "merge_tiers": tuple(e["merge-tiers"]), "sources": tuple(e["sources"]),
                  "board": e["board"], "goals_prefix": e["goals-prefix"], "code": e["code"]}
        out.append(f"    {e['name']!r}: {{")
        out += [f"        {k!r}: {v!r}," for k, v in fields.items()]
        out.append("    },")
    out.append("}")
    live = tuple(e["name"] for e in entries if e["kind"] == "process" and e["status"] == "live")
    out += ["#: The live processes: the values a brief's `process:` line may take.",
            f"LIVE_PROCESSES = {live!r}"]
    return "\n".join(out)


TARGETS = (
    (Path("ORGANISM.md"), MD_BEGIN, MD_END, render_organism),
    (Path("docs/concepts/physiology.md"), MD_BEGIN, MD_END, render_docs),
    (Path("bin/pyauto-brain"), CODE_BEGIN, CODE_END, render_router),
    (Path("agents/conductors/batch/_status.py"), CODE_BEGIN, CODE_END, render_status),
    (Path("agents/physiology/_physiology.py"), CODE_BEGIN, CODE_END, render_registry),
)


def _block_re(begin: str, end: str) -> re.Pattern:
    # An empty block (the markers on consecutive lines) matches too, as "".
    return re.compile(re.escape(begin) + r"\n(?:(.*?)\n)?" + re.escape(end), re.DOTALL)


def extract(text: str, begin: str, end: str) -> str | None:
    found = _block_re(begin, end).findall(text)
    return found[0] if len(found) == 1 else None  # findall gives "" for empty


def check(brain: Path, entries: list[dict]) -> list[str]:
    """One line per target that differs from what --write would render."""
    faults = []
    for rel, begin, end, render in TARGETS:
        path = brain / rel
        if not path.is_file():
            faults.append(f"{rel}: not found")
            continue
        have = extract(path.read_text(encoding="utf-8"), begin, end)
        if have is None:
            faults.append(f"{rel}: no single physiology_sync marker pair")
        elif have != render(entries):
            faults.append(f"{rel}: generated block differs from {REGISTRY} "
                          "(run bin/physiology_sync.py --write)")
    return faults


def write(brain: Path, entries: list[dict]) -> list[str]:
    """Rewrite every generated block. Returns the files it changed."""
    changed = []
    for rel, begin, end, render in TARGETS:
        path = brain / rel
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        pattern = _block_re(begin, end)
        if len(pattern.findall(text)) != 1:
            continue  # check() names it
        content = render(entries)
        new = pattern.sub(lambda _m: f"{begin}\n{content}\n{end}", text, count=1)
        if new != text:
            path.write_text(new, encoding="utf-8")
            changed.append(str(rel))
    return changed


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="drift check only (default)")
    mode.add_argument("--write", action="store_true", help="regenerate the blocks, then check")
    ap.add_argument("--brain", type=Path, default=BRAIN_HOME,
                    help="the Brain checkout to sync (default: this one)")
    args = ap.parse_args(argv)
    try:
        entries = load(args.brain)
    except RegistryError as exc:
        print(f"physiology_sync: invalid registry:\n{exc}", file=sys.stderr)
        return 1
    if args.write:
        for rel in write(args.brain, entries):
            print(f"physiology_sync: wrote {rel}")
    faults = check(args.brain, entries)
    for fault in faults:
        print(f"physiology_sync: DRIFT {fault}", file=sys.stderr)
    if faults:
        return 1
    print(f"physiology_sync: OK ({len(entries)} entries, {len(TARGETS)} blocks)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
