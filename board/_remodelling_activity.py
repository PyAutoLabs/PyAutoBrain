"""Remodelling's activity feed: which reviews each shift ran, what they found,
what they cost, and which findings wait for the human.

Two sources, both in the Mind. The shift records (`batches/*.md`) say what a
brief named and how it ended, read from Remodelling's own digest section, so a
combined shift never lends it another process's work. The findings ledger
(`batches/remodelling/findings.jsonl`) says what was recorded and where each
finding stands now. A review recorded by a shift carries that shift's name, so
the two are compared, and any difference is published as a problem.

`handoffs` says where each approved finding's prompt has got to, read from the
Mind's own prompts and records. `bugs_open` and `leads_unread` count what earlier
reviews noticed, or left, that nobody has dealt with yet.

Writes `activity.json` only: `schema_version` 1, additive changes only. The
reviewer's own prose stays in the Mind.
"""

from __future__ import annotations

import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import _homeostasis_activity as page

SCHEMA_VERSION = 1
PROCESS = "remodelling"
#: States that need the human.
WAITING = ("awaiting-ruling", "reopened")


def _modules():
    """(the brief parser, the digest, the reviews, the findings ledger)."""
    brief = page._brief()  # puts the batch directory on the path
    physiology = str(page.BRAIN_HOME / "agents" / "physiology")
    if physiology not in sys.path:
        sys.path.append(physiology)
    import _digest
    import _remodelling_findings
    import _reviews
    return brief, _digest, _reviews, _remodelling_findings


def shown(text: str) -> str:
    """A name or an id as it is, unless it holds something not to publish."""
    plain = _modules()[2].plain
    bare = text.replace("|", " ")   # an id joins its two paths with it
    return text if plain(bare) == bare else plain(text)


def recorded(rows: dict, slot: str, name: str) -> list[tuple[str, dict]]:
    """[(finding id, review)] the shift `slot` recorded for one named review."""
    import process_remodelling
    scope = process_remodelling.parse_scope(name)
    if scope is None:
        return []
    library, base, tip = scope["library"], scope["base"], scope["tip"]
    return [(key, review) for key, row in rows.items() if row["library"] == library
            for review in row["reviews"]
            if review["reviewer"] == f"shift {slot}"
            and review["base"].startswith(base) and review["tip"].startswith(tip)]


def problems_of(shift: dict, section: str) -> list[str]:
    """Where the digest disagrees with itself or with the findings ledger."""
    out = []
    for r in shift["reviews"]:
        if r["status"] == "unclear":
            out.append(f"{r['name']}: the digest has no single line for it")
        elif r["findings"] is not None:
            said, kept = sum(r["findings"].values()) - r["not_recorded"], len(r["finding_ids"])
            if said != kept:
                out.append(f"{r['name']}: the digest says {said} finding(s) were recorded and "
                           f"the ledger holds {kept}")
        elif r["finding_ids"]:
            out.append(f"{r['name']}: the ledger holds findings from a review with no result")
    if shift["combined"] and shift["state"] == "completed":
        costs = [0 if r["status"] == "not run" else r["tokens"] for r in shift["reviews"]]
        total = page._number(section, "tokens")
        if None not in costs and total != sum(costs):
            out.append(f"its reviews used {sum(costs)} tokens and its section says {total}")
        if page._number(section, "merges"):
            out.append("a merge is counted for a process that never merges")
    return out


def read_shift(path: Path, rows: dict, now: datetime) -> dict | None:
    """One record as Remodelling sees it, or None when its brief names no review."""
    B, digest, reviews, _findings = _modules()
    import process_remodelling
    text = path.read_text(encoding="utf-8")
    rec = B.parse(text)
    brief, top = rec["brief"] or {}, rec["top"]
    names = process_remodelling.named(brief)
    if not names:
        return None

    def field(key):
        return (top.get(key) or {}).get("value", "")

    has_digest = "\n## Digest" in text
    planned = page._time(field("review-at"))
    early = re.search(r"closed early at (\S+)", field("live"))
    shift = {"slot": path.stem, "combined": B.is_multi(brief), "practice": B.is_shadow(brief),
             "started": page._time(field("dispatched")), "planned_end": planned,
             "ended": (page._time(early[1]) if early else planned) if has_digest else None,
             "has_digest": has_digest, "live": page._live(field("live"))}
    shift["state"] = page.state_of(shift, now)
    section = digest.review_section(text)
    read: dict = {}
    for line in reviews.read_lines(section):
        read.setdefault(line["name"], []).append(line)
    empty = {"reason": "", "tokens": None, "minutes": None, "findings": None,
             "unassessed": None, "gaps": None, "not_recorded": 0}
    shift["reviews"] = []
    for name in names:
        lines = read.get(name, [])
        one = lines[0] if len(lines) == 1 else dict(
            empty, name=name, status="unclear" if has_digest else "planned")
        shift["reviews"].append(dict(
            one, finding_ids=[key for key, _r in recorded(rows, path.stem, name)],
            name=name if process_remodelling.parse_scope(name)
            else "a name `brief --check` refuses"))
    shift["problems"] = problems_of(shift, section)
    return shift


def build(mind: Path, now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    folder = Path(mind) / "batches"
    if not folder.is_dir():
        raise FileNotFoundError("the shift records are not available")
    findings = _modules()[3]
    rows = findings.load(mind)
    shifts, unread = [], []
    for path in sorted(folder.glob("[0-9]*.md")):
        try:
            shift = read_shift(path, rows, now)
        except Exception:  # noqa: BLE001 — one bad record never hides the rest
            unread.append(path.stem)
            continue
        if shift:
            shifts.append(shift)
    epoch = datetime.min.replace(tzinfo=timezone.utc)
    shifts.sort(key=lambda s: (s["started"] or s["planned_end"] or epoch, s["slot"]),
                reverse=True)
    states = [(row, findings.state(row)) for row in rows.values()]
    return {"generated": now, "shifts": shifts, "unread": unread, "findings": states,
            "handoffs": handoffs(mind, states), **backlog(mind)}


def backlog(mind: Path) -> dict:
    """{bugs_open, leads_unread}: counts, each None when its ledger cannot be read."""
    import _remodelling_bugs as bugs
    import _remodelling_leads as leads
    out = {}
    for key, count in (
            ("bugs_open", lambda: sum(map(bugs.is_open, bugs.load(mind).values()))),
            ("leads_unread", lambda: sum(len(r["pairs"]) for r in leads.load(mind).values()))):
        try:
            out[key] = count()
        except Exception:  # noqa: BLE001 — the rest of the feed still stands
            out[key] = None
    return out


def rule_again(data: dict) -> list:
    """The findings reviewed again since the human approved them, unless the work is
    already under way or done: the approval no longer lets anything start."""
    findings = _modules()[3]
    settled = {h["id"] for h in data.get("handoffs") or []
               if h["stage"] in ("active", "complete", "removed")}
    return [row for row, _state in data["findings"]
            if row["id"] not in settled and findings.reviewed_since_approval(row)]


def handoffs(mind: Path, states: list) -> list[dict] | None:
    """`progress` of each finding that was approved, or None when that cannot be
    read. A finished one is not said to have helped."""
    import _remodelling_handoff as handoff
    try:
        found = [(row["id"], handoff.progress(mind, row)) for row, _state in states]
    except Exception:  # noqa: BLE001 — the rest of the feed still stands
        return None
    return [{"id": key, **{k: one[k] for k in ("stage", "path", "issue", "prs", "stands")}}
            for key, one in found if one]


def collect(mind: Path, now: datetime | None = None) -> dict:
    """`build`, failing soft: the feed then says it could not be read."""
    try:
        return build(mind, now)
    except Exception as exc:  # noqa: BLE001 — this feed never stops the board
        return {"generated": now or datetime.now(timezone.utc), "error": type(exc).__name__}


def _next_action(data: dict, waiting: int) -> str:
    if waiting:
        return f"Rule on {waiting} finding{'s' if waiting > 1 else ''}."
    unfiled = sum(h["stage"] == "not filed" for h in data.get("handoffs") or [])
    if unfiled:
        return f"File {unfiled} approved finding{'s' if unfiled > 1 else ''}."
    bugs = data.get("bugs_open")
    if bugs:
        return f"File or drop {bugs} bug{'s' if bugs > 1 else ''} a review noticed."
    if any(s["problems"] for s in data["shifts"]):
        return "Check the shift records that do not add up."
    return "Nothing for you to do."


def feed(data: dict, blob: str) -> dict:
    out = {"schema_version": SCHEMA_VERSION, "process": PROCESS,
           "generated": page._iso(data["generated"]), "live_for_minutes": page.LIVE_FOR_MIN}
    if data.get("error"):
        return dict(out, status="unread", next_action="The records could not be read.",
                    decisions=None, findings=None, latest=None, running=None, shifts=[],
                    unread_records=[], handoffs=None, bugs_open=None, leads_unread=None)
    plain = _modules()[2].plain

    def row(s):
        # Only a review that did not run is known to have cost nothing.
        known = [0 if r["status"] == "not run" else r["tokens"] for r in s["reviews"]]
        return {"slot": s["slot"], "state": s["state"], "combined": s["combined"],
                "started": page._iso(s["started"]), "ended": page._iso(s["ended"]),
                "planned_end": page._iso(s["planned_end"]),
                "reviews": [dict(r, reason=page._clip(plain(r["reason"]), 200),
                                 finding_ids=[shown(i) for i in r["finding_ids"]])
                            for r in s["reviews"]],
                "tokens": None if None in known else sum(known),
                "problems": s["problems"], "links": {"record": f"{blob}batches/{s['slot']}.md"}}

    decisions = [{"id": shown(r["id"]), "library": shown(r["library"]),
                  "paths": [shown(p) for p in r["paths"]], "state": state}
                 for r, state in [*((r, s) for r, s in data["findings"] if s in WAITING),
                                  *((r, "reviewed-again") for r in rule_again(data))]]
    counts: dict = {}
    for _row, state in data["findings"]:
        counts[state] = counts.get(state, 0) + 1
    latest = next((s for s in data["shifts"] if s["state"] == "completed"), None)
    running = next((s for s in data["shifts"] if s["state"] in ("running", "unconfirmed")), None)
    return dict(
        out, bugs_open=data.get("bugs_open"), leads_unread=data.get("leads_unread"),
        status="read", next_action=_next_action(data, len(decisions)),
        decisions=decisions, findings=counts, latest=row(latest) if latest else None,
        running=dict(row(running), as_of=page._iso(running["live"]["as_of"])) if running else None,
        handoffs=None if data.get("handoffs") is None else [
            dict(h, id=shown(h["id"]), path=shown(h["path"]), issue=shown(h["issue"]),
                 prs=[shown(p) for p in h["prs"]]) for h in data["handoffs"]],
        shifts=[row(s) for s in data["shifts"]], unread_records=[shown(u) for u in data["unread"]])


def write(data: dict, out: Path, *, org: str, address: str) -> int:
    folder = address.strip("/").partition("/")[2]
    if not re.fullmatch(r"[A-Za-z0-9_-]+", folder):
        raise ValueError(f"remodelling_page is not <repo>/<folder>/: {address!r}")
    text = json.dumps(feed(data, f"https://github.com/{org}/PyAutoMind/blob/main/"), indent=2)
    dest = Path(out) / folder
    dest.mkdir(parents=True, exist_ok=True)
    (dest / "activity.json").write_text(text + "\n", encoding="utf-8")
    return len(data.get("shifts") or [])


def publish(data: dict, out: Path, **where) -> str:
    """`write`, never raising: this feed must not stop the board it is beside."""
    try:
        return f"the Remodelling feed ({write(data, out, **where)} shift(s))"
    except Exception as exc:  # noqa: BLE001
        why = type(exc).__name__
    try:
        write({"generated": data.get("generated"), "error": why}, out, **where)
        return f"an unread Remodelling feed ({why})"
    except Exception:  # noqa: BLE001
        return f"no Remodelling feed ({why})"
