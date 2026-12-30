"""Who gets a turn: which kinds of maintenance problem the shifts keep passing
over (PyAutoBrain#909).

A shift names at most a few maintenance tasks that need a review (the `judge`
cap), and `_maintain_write.rank` always starts from the same source, so one kind
can wait for ever while another is named every time. Everything here is pure and
reads only shift records:

- **A turn** is a task of that kind under a record's `### Named`. Being filed is
  not a turn: a draft can wait behind the cap too.
- **Put off** is a finding the writer deferred at the cap, or an open prompt the
  brief passed over at the cap.
- **Waited** counts the shifts that put a kind off since its last turn. Only a
  turn resets it: a shift that lists none may just have failed to read them.
- Only records with a `judge` cap count (2026-11-30 on), and only live shifts.
- A cloud shift's record (`_cloud_shift`) lists the turns it gave and nothing it put
  off, so it resets a kind's wait and never adds to one.
- **The order** (`next_turn`, PyAutoBrain#915): for tasks that need a review, the
  longest-waiting kind goes first, after an urgent breakage no
  recent shift took. The human ruled it in on 2026-12-22; `config/maintenance_order.yaml`
  turns it off. The record keeps what the fixed order would have named.
- **Prevention candidates** (`prevention`) are listed for a human; nothing files
  them.

Nothing here files, names or closes anything.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import _brief
import _maintain
import _cloud_shift  # agents/physiology, on the path via _brief

#: Plain names for a key's prefix; an unknown prefix is shown as it is.
KIND_NAMES = {
    "no_run": "Skipped scripts", "noise": "Warnings in tests", "slow": "Slow tests and scripts",
    "timing": "Tests that got slower", "smoke": "Failing smoke scripts",
    "ci": "Failing workflows", "test_run": "Failing test runs", "test": "Failing tests",
    "validation_report": "Failed validation reports", "deps": "Old version limits",
    "optdeps": "Missing optional packages", "extras": "Missing optional packages",
    "config": "Settings out of step", "refs": "Broken references",
    "docstrings": "Docstring formatting", "escapes": "Docstring escapes",
    "docs": "Out-of-date docs", "crlf": "Line endings", "tokens": "Long instruction files",
    "script": "Slow or failing scripts", "artifacts": "Generated files committed"}
#: A cause in this many repos, or closed this often and listed again, may
#: deserve one lasting fix.
SPAN, RETURNS = 4, 2
#: Kinds that mean something is broken now: a red one may take the first slot.
#: Only a new one: not if any of the last `NEW_FOR` shifts named it, so one that
#: stays red cannot hold the slot.
BREAKAGES = ("ci", "smoke", "test_run", "test", "validation_report", "script")
NEW_FOR = 5
ORDER_CONFIG = Path(__file__).resolve().parents[3] / "config" / "maintenance_order.yaml"
LONGEST, FIXED = "longest-waiting", "fixed"

_NAMED = re.compile(r"^- (\S+) \[judge\b[^\]]*\] (.+?) — Witness: ", re.M)
_DEFERRED = re.compile(r"^- (.+) \([\w:.-]+\): deferred — judge cap \d+ reached", re.M)
_PASSED = re.compile(r"^- \S+: over the judge cap \(\d+\)(?:: (.+))?$", re.M)


def kind(key: str) -> str:
    return str(key).partition(":")[0]


def name(k: str) -> str:
    return KIND_NAMES.get(k, k)


def _part(text: str, heading: str) -> tuple[str, int | None]:
    """(lines under `### <heading> (n…)`, n)."""
    m = re.search(rf"^### {re.escape(heading)} \((\d+)[^\n]*\)\n(.*?)(?=^##|\Z)", text,
                  re.M | re.S)
    return (m[2], int(m[1])) if m else ("", None)


def read_record(slot: str, text: str) -> dict | None:
    """{slot, named: [key], put_off: [key]} from one record, or None when it
    holds no complete maintenance section with a `judge` cap, or was practice.
    A cloud shift's has `cloud`: it says nothing about what waited."""
    if _cloud_shift.is_cloud(text):
        taken = _cloud_shift.turns(text)
        return {"slot": slot, "named": taken, "put_off": [], "cloud": True} if taken else None
    text = text.partition("\n## Digest")[0]
    body = text.partition("\n## Maintenance\n")[2]
    named, n = _part(body, "Named")
    skipped, m = _part(body, "Skipped by the writer")
    if n is None or m is None or not re.search(r"^### Named \(\d+, cap [^\n]*\bjudge \d", body,
                                               re.M):
        return None
    if sum(x.startswith("- ") and x != "- none" for x in skipped.splitlines()) != m:
        return None   # a cut list is never a short one
    try:
        brief = _brief.parse(text)["brief"]
    except Exception:  # noqa: BLE001 — an unreadable brief is no evidence
        return None
    if not brief or _brief.is_shadow(brief):
        return None
    return {"slot": slot, "named": [k for _p, k in _NAMED.findall(named)],
            "put_off": _DEFERRED.findall(skipped)
            + [k for k in _PASSED.findall(_part(body, "Passed over")[0]) if k]}


def read_records(mind: Path) -> list[dict]:
    """Every usable record, oldest first."""
    out = []
    for path in sorted((Path(mind) / "batches").glob("????-??-??-*.md")):
        try:
            rec = read_record(path.stem, path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if rec:
            out.append(rec)
    return out


def _count(keys) -> dict:
    """{kind: how many causes}, in order of first sight."""
    seen: dict = {}
    for k in keys:
        seen.setdefault(kind(k), set()).add(_maintain.cause_of(k))
    return {k: len(v) for k, v in seen.items()}


def waits(records: list[dict]) -> dict:
    """{kind: {turns, waited, waiting, last}} after the last record: turns so
    far, shifts that put it off since its last turn, problems put off by the latest
    record (None when it put none off: cleared, not read, or waiting for another reason), and the slot of its last turn ("" for none)."""
    out: dict = {}
    for rec in records:
        named, off = _count(rec["named"]), _count(rec["put_off"])
        if rec.get("cloud"):
            for k, n in named.items():
                row = out.setdefault(k, {"turns": 0, "waited": 0, "waiting": None, "last": ""})
                row.update(turns=row["turns"] + n, waited=0, last=rec["slot"])
            continue
        for k in {*named, *off, *out}:
            row = out.setdefault(k, {"turns": 0, "waited": 0, "waiting": 0, "last": ""})
            row["waiting"] = off.get(k, 0) if k in named or k in off else None
            if k in named:
                row.update(turns=row["turns"] + named[k], waited=0, last=rec["slot"])
            else:
                row["waited"] += k in off
    return out


def next_turn(rest: list, order: dict, taken: dict) -> int:
    """Which of `rest` goes next: each item a list of one task's keys, lead key
    first, in the fixed order. `order` is `policy`'s; `taken` is {kind: slots
    this shift has given}. The first slot goes to a task with an urgent key,
    unless a recent shift named that task; then the kind with the fewest slots,
    the longest wait, and the fixed order. A refused candidate leaves `taken`
    as it is, so its kind keeps its turn."""
    urgent, recent = order.get("urgent") or (), order.get("recent") or ()
    if not taken and urgent:
        for i, keys in enumerate(rest):
            if _maintain.cause_of(keys[0]) not in recent and any(k in urgent for k in keys):
                return i
    waited = order["waited"]
    return min(range(len(rest)), key=lambda i: (
        taken.get(kind(rest[i][0]), 0), -waited.get(kind(rest[i][0]), 0), i))


def fairer(pool: list[str], waited: dict, cap: int) -> list[str]:
    """The `cap` keys of `pool` (in the fixed order) that the longest-waiting kind
    first would name, one per cause. `waited` is {kind: shifts}."""
    rest = list({_maintain.cause_of(k): k for k in reversed(pool)}.values())
    rest.sort(key=pool.index)
    out, taken = [], {}
    while rest and len(out) < cap:
        key = rest.pop(next_turn([[k] for k in rest], {"waited": waited}, taken))
        out.append(key)
        taken[kind(key)] = taken.get(kind(key), 0) + 1
    return out


def setting(path: Path | None = None) -> str:
    """`judge:` from `config/maintenance_order.yaml`; anything but the two known
    words, or an unreadable file, is the fixed order."""
    try:
        import yaml
        cfg = yaml.safe_load((path or ORDER_CONFIG).read_text(encoding="utf-8")) or {}
        word = str(cfg.get("judge") or "")
    except Exception:  # noqa: BLE001 — the order never costs a brief
        word = ""
    return LONGEST if word == LONGEST else FIXED


def policy(mind: Path, slot: str, findings) -> dict | None:
    """{waited: {kind: shifts}, urgent: {key}, recent: {cause}} for the `judge`
    tier, or None for
    the fixed order (as when it cannot be worked out, which is said). `slot`
    (this shift) is left out of its own history."""
    if setting() != LONGEST:
        return None
    try:
        return _policy(mind, slot, findings)
    except Exception as exc:  # noqa: BLE001 — the order never costs a brief
        print(f"batch: turn order unread ({type(exc).__name__}): the fixed order is used",
              file=sys.stderr)
        return None


def _policy(mind: Path, slot: str, findings) -> dict:
    past = [r for r in read_records(mind) if not slot or r["slot"] < slot]
    recent = {_maintain.cause_of(k) for r in past[-NEW_FOR:] for k in r["named"]}
    urgent = {f.key for f in findings
              if kind(f.key) in BREAKAGES and not f.stale
              and "red" in ((f.evidence or {}).get("severity"), (f.evidence or {}).get("status"))
              and _maintain.cause_of(f.key) not in recent}
    return {"waited": {k: w["waited"] for k, w in waits(past).items()}, "urgent": urgent,
            "recent": recent}


def replay(records: list[dict]) -> dict:
    """{kind: turns} had every recorded shift gone by `fairer`, each building on
    the turns the ones before it would have given. It assumes the same problems
    were waiting, so it shows how turns would spread, not what would be fixed."""
    turns: dict = {}
    waited: dict = {}
    for rec in records:
        pool = [*rec["named"], *rec["put_off"]]
        got = _count(fairer(pool, waited, len(rec["named"])))
        for k in _count(pool):
            turns[k] = turns.get(k, 0) + got.get(k, 0)
        for k in _count(pool):
            waited[k] = 0 if k in got else waited.get(k, 0) + 1
    return turns


def table(records: list[dict]) -> list[dict]:
    """One row per kind, longest wait first, for the record and the page."""
    would = replay(records)
    rows = [{"kind": k, "name": name(k), **w, "fairer_turns": would.get(k, 0)}
            for k, w in waits(records).items()]
    return sorted(rows, key=lambda r: (-r["waited"], -(r["waiting"] or 0), r["name"]))


def prevention(listed, closed: dict, returned: dict | None = None) -> list[dict]:
    """Causes listed now that one lasting fix may settle: reported by `SPAN` or
    more repos, or listed again after `RETURNS` or more closings or returns.
    `closed`: {key: [record]} (`_maintain_write.complete_keys`)."""
    groups: dict = {}
    for k in dict.fromkeys(listed):
        groups.setdefault(_maintain.cause_of(k), []).append(k)
    out = []
    for keys in groups.values():
        repos = len(keys) if keys[0].startswith("noise:") else 1
        times = max(max(len(closed.get(k) or []), (returned or {}).get(k, 0)) for k in keys)
        if repos >= SPAN or times >= RETURNS:
            out.append({"key": keys[0], "repos": repos, "returned": times})
    return sorted(out, key=lambda r: (-r["returned"], -r["repos"], r["key"]))


# --- the record -------------------------------------------------------------------

def section(rows: list[dict], shifts: int, named: list[str], would: list[str] | None,
            candidates: list[dict], unread: bool = False, used: bool = False) -> list[str]:
    """The record's lines: who waits, the order not used (`would`; `used`: the
    longest wait went first) and what to prevent."""
    late = [r for r in rows if r["waited"]]
    L = ["", f"### Waiting for a turn ({len(late)})", "",
         f"Over the last {shifts} recorded shift(s), this one included. A turn is a named task "
         "that needs a review."]
    L += [f"- {r['name']} ({r['kind']}): " + (
        "none put off this shift (cleared, not read, or waiting for another reason)" if r["waiting"] is None
        else f"{r['waiting']} problem(s) put off") + f", passed over in "
          f"{r['waited']} shift(s) since its last turn; " + (f"last turn {r['last']}" if r["last"] else "it never had one")
          for r in late] or ["- none"]
    if would is not None:
        L += ["", f"### Shadow order ({len(would)}, not used)", "",
              "About what the fixed order would have named. This shift gave the "
              "longest-waiting kind the first turn, after any urgent breakage."
              if used else
              "What this shift would have named with the longest-waiting kind first."]
        L += [f"- {k}" + (" (named)" if k in named else "") for k in would] or ["- none"]
    L += ["", f"### Prevention candidates ({len(candidates)})", "",
          "Listed for a human; nothing is filed."]
    L += [f"- {r['key']}: " + ", ".join(
        [f"in {r['repos']} repos"] * (r["repos"] >= SPAN)
        + [f"closed {r['returned']} times and listed now"] * (r["returned"] >= RETURNS))
        for r in candidates] or (["- none"] if not unread else [])
    L += ["- not every source was read, so there may be more"] * unread
    return L
