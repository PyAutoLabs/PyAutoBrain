#!/usr/bin/env python3
"""agents/conductors/batch/_status.py — one reading of "is a batch in flight?".

The Mind's dashboard shows this as the Shift part of its Autopilot block: the
slot that is in flight, its watcher's `- live:` line and shift issue, and any
member rows the record lists. The *reading* lives here and the dashboard only
supplies its facts.

Two constraints shape this module, and they are why it is a module at all:

- **Stdlib and `_theme` only.** It imports neither `_batch` (which imports
  `_sizing`, which reads the Mind's body map at import) nor any organ's
  script. It is imported BY `_batch.py`, never the other way round.
- **Nothing finer than a day.** Every word in the box comes from a record line
  or a cloud shift's state file. A box that said "3h ago" would be drift on
  every re-render of an unchanged tree, and `dashboard --check` would report it
  as such. One reading takes today's date: a cloud shift nobody closed stops
  being live on the day after its end (`cloud_status`).

The vocabulary (`RECORD_KEY`, `PENDING_RE`) lives here and
`_batch.py` imports it back, so the words the record is written in have one
definition.
"""

from __future__ import annotations

import html as _html
import re
import sys
from pathlib import Path

BRAIN_HOME = Path(__file__).resolve().parents[3]

# The shared board theme: presentation only, and the one place that answers
# "what does a one-tap board look like" — same import shape as `_cortex.py`,
# for the same reason (that page renders with only Brain + Cortex present).
sys.path.insert(0, str(BRAIN_HOME / "board"))
from _theme import pills  # noqa: E402

# --------------------------------------------------------- the vocabulary ---
#: The batch record's own grammar. Kept byte-identical to `_batch.py`'s and
#: `_cortex.py`'s reader so all three organs read one record the same way.
RECORD_KEY = re.compile(r"^- ([a-z][a-z0-9-]*):(?:\s+(.*?))?\s*$")


#: An outcome that says the member had not finished when the record was
#: written. These are the words the ledger actually uses (`REFRESHED … still
#: carried`, `CARRIED to the next batch`), not a vocabulary invented here.
PENDING_RE = re.compile(r"\b(RUNNING|CARRIED|IN FLIGHT|REFRESHED|PENDING|"
                        r"DISPATCHED)\b", re.I)

#: The four things this box says about a member. They are display words, not
#: record states: the record's vocabulary differs per kind, the box's does not.
IN_PROGRESS = "in progress"
AWAITING = "awaiting review"
RULED = "ruled"
NOT_DELIVERED = "not delivered"

#: The outcomes of a cloud shift's worker that leave nothing to review. The
#: others are `done` and `partial` (`_cloud_shift.OUTCOMES`).
UNDELIVERED = ("blocked", "obsolete", "killed")

#: Tone per display word, as `_theme.pills` classes: go / caution / neutral.
_TONE = {IN_PROGRESS: "n", AWAITING: "y", RULED: "g", NOT_DELIVERED: "r"}

# The process a shift runs as, for the dashboard's label (epic physiology-life
# phase 2). The names come from config/physiology.yaml: this module stays
# stdlib-only (the Mind's dashboard_refresh runs it bare), so it carries a
# generated block instead of reading the yaml.
# physiology_sync:begin — generated from config/physiology.yaml; edit the yaml, then run bin/physiology_sync.py --write
#: The paired name of each live process, keyed by registry name.
PROCESS_LABEL = {
    'growth': 'Growth (dev orchestrator)',
    'homeostasis': 'Homeostasis (maintenance orchestrator)',
    'adaptation': 'Adaptation (experiment orchestrator)',
    'remodelling': 'Remodelling (architecture orchestrator)',
    'digestion': 'Digestion (software waste orchestrator)',
    'reflection': 'Reflection (knowledge review orchestrator)',
}
# physiology_sync:end

#: A `- maintenance:` or `- process:` line nested under the record's `- brief:` block.
_BRIEF_RE = re.compile(r"^- brief:[ \t]*$")
_MAINTENANCE_RE = re.compile(r"^[ \t]+- maintenance:")
_PROCESS_RE = re.compile(r"^[ \t]+- process:[ \t]*([a-z][a-z0-9-]*)")
#: A `- processes:` block under `- brief:` (physiology-life p6a), its process
#: keys and their `share:` lines.
_PROCESSES_RE = re.compile(r"^([ \t]+)- processes:[ \t]*$")
_ITEM_KEY_RE = re.compile(r"^([ \t]+)- ([a-z][a-z0-9-]*):[ \t]*(\S*)")


def _blocks(lines: list[str], start: int) -> dict[str, str]:
    """{process: share} of the `- processes:` block at `lines[start]`."""
    base = len(_PROCESSES_RE.match(lines[start]).group(1).expandtabs(2))
    out: dict[str, str] = {}
    child, current = None, None
    for line in lines[start + 1:]:
        if not line.strip():
            continue
        m = _ITEM_KEY_RE.match(line)
        indent = len(line) - len(line.lstrip())
        if indent <= base:
            break
        if not m:
            continue
        if child is None or indent <= child:
            child, current = indent, m.group(2)
            out.setdefault(current, "")
        elif m.group(2) == "share" and current and not out[current]:
            out[current] = m.group(3)
    return out


def process_label(text: str) -> str:
    """The paired process name a shift record is read as. The brief's
    `process:` line wins when it names a live process (physiology-life
    phase 3); otherwise the phase 1 reading: Homeostasis (maintenance
    orchestrator) when the `- brief:` block carries a `maintenance:` block,
    Growth (dev orchestrator) otherwise. A display label only; the brief's
    own reading is `_brief.process_of`. A `processes:` block (phase 6a)
    names its one process, or each of several with its share:
    `Growth (dev orchestrator) 70% · Homeostasis (maintenance orchestrator) 30%`."""
    in_brief = maintenance = False
    explicit = ""
    lines = (text or "").splitlines()
    for i, line in enumerate(lines):
        if line.startswith("## "):
            break
        if _BRIEF_RE.match(line):
            in_brief = True
        elif in_brief and line.strip() and not line[:1].isspace():
            in_brief = False
        elif in_brief and _PROCESSES_RE.match(line):
            blocks = _blocks(lines, i)
            if len(blocks) == 1:
                name = next(iter(blocks))
                return PROCESS_LABEL.get(name, PROCESS_LABEL["growth"])
            if blocks:
                return " · ".join(f"{PROCESS_LABEL.get(n, n)} {s or '?'}%"
                                  for n, s in blocks.items())
        elif in_brief:
            m = _PROCESS_RE.match(line)
            if m and not explicit:
                explicit = m.group(1)
            elif _MAINTENANCE_RE.match(line):
                maintenance = True
    if explicit in PROCESS_LABEL:
        return PROCESS_LABEL[explicit]
    return PROCESS_LABEL["homeostasis" if maintenance else "growth"]


def read_record(text: str, member_re=None) -> dict:
    """One batch record as `{"keys": {k: [v, …]}, "members": [row, …]}`.

    Every value of every key is kept, in file order — the lossless reader the
    live-progress strip and this box both need (`- refreshed:` repeats once
    per pull and each one is history). `member_re` is the CALLER's member
    grammar: the dev and science records spell a member row differently, and
    neither spelling is invented here.
    """
    keys: dict[str, list[str]] = {}
    members: list[dict] = []
    in_members = False
    for lineno, raw in enumerate(text.split("\n"), 1):
        m = RECORD_KEY.match(raw)
        if m:
            in_members = m.group(1) == "members"
            keys.setdefault(m.group(1), []).append((m.group(2) or "").strip())
            continue
        if in_members and raw.startswith("  - "):
            row = {"lineno": lineno, "raw": raw}
            mm = member_re.match(raw.replace("--", "—")) if member_re else None
            if mm:
                row.update({k: (mm.groupdict().get(k) or "").strip()
                            for k in ("slug", "path", "runs", "minutes", "state")
                            if k in mm.groupdict()})
            members.append(row)
        elif raw.strip() and not raw.startswith("    ") and in_members:
            in_members = False
    return {"keys": keys, "members": members}


# ------------------------------------------------------------- the status ---
def _one(keys: dict, name: str) -> str:
    """The first value of a record key, `''` when the key is absent."""
    values = keys.get(name) or []
    return (values[0] or "").strip() if values else ""


def _head(text: str, limit: int = 72) -> str:
    """The head of an outcome sentence — one line, elided, never wrapped."""
    head = " ".join((text or "").split())
    return head if len(head) <= limit else head[:limit - 1].rstrip() + "…"


def dev_status(slot: str, keys: dict, members: list,
               review_exists: bool, process: str = "") -> dict | None:
    """The Mind's (development) reading.

    A shift is open until it has been reviewed: `reviewed-at:` stamped in the
    record, or a review file on disk. A record that still carries the retired
    `collected:` key reads like any other. `process` is the record's paired
    process name (`process_label`), shown in the heading; `''` shows none.
    """
    if _one(keys, "reviewed-at") or review_exists:
        return None
    rows = []
    for m in members:
        outcome = (m.get("outcome") or "").strip()
        if not outcome:
            state, detail = NOT_DELIVERED, ""
        elif PENDING_RE.search(outcome):
            state, detail = IN_PROGRESS, _head(outcome)
        else:
            # A ruling word or a health reading —
            # either way the member ended and a human can read it.
            state, detail = AWAITING, _head(outcome)
        rows.append({"slug": m.get("slug", ""), "state": state,
                     "detail": detail})
    return _status(slot, "dev", keys, rows, process)


def _status(slot: str, kind: str, keys: dict, rows: list, process: str = "") -> dict:
    return {
        "slot": slot,
        "kind": kind,
        "process": process,
        "dispatched": _one(keys, "dispatched"),
        "members": rows,
        "in_progress": sum(1 for r in rows if r["state"] == IN_PROGRESS),
        "awaiting": sum(1 for r in rows if r["state"] == AWAITING),
        # A running shift's status, as its watcher last wrote it into the
        # record (`- live:`) — a record line, not a clock.
        "live": _one(keys, "live"),
        "issue": issue_url(keys),
    }


def issue_url(keys: dict) -> str:
    """The shift issue a record names (`- issue:`, its trailing `# …` comment
    dropped), `''` when it names none."""
    m = re.match(r"https://\S+", _one(keys, "issue"))
    return m.group(0) if m else ""


def is_cloud(keys: dict) -> bool:
    """Whether a record is a cloud shift's: one chat session supervised it, so
    it has `- started:` and `- ended:` where a watcher's has `- dispatched:`."""
    return _one(keys, "cloud-shift") == "yes"


def _began(keys: dict) -> str:
    return _one(keys, "started" if is_cloud(keys) else "dispatched")


def last_shift(records: list) -> dict | None:
    """`{"slot", "issue"}` of the latest record, for the quiet line the
    dashboard shows when no shift runs or waits for review. `records` are
    `(slot, keys)` pairs; one with no start time is not a shift. A cloud shift
    has no review of its own, so it also carries `said`: `ended`, or `not
    closed` for one whose record was never written."""
    shifts = [(_began(k), slot, k) for slot, k in records if _began(k)]
    if not shifts:
        return None
    _when, slot, keys = max(shifts, key=lambda s: s[:2])
    out = {"slot": slot, "issue": issue_url(keys)}
    if is_cloud(keys):
        out["said"] = "ended" if _one(keys, "ended") else "not closed"
    return out


def cloud_keys(state: dict) -> dict:
    """The record keys of a cloud shift's state file, which is all there is of
    a cloud shift until it closes (`agents/physiology/_cloud_shift.py`)."""
    keys = {"cloud-shift": "yes", "started": state.get("started"),
            "issue": state.get("issue"), "ended": state.get("closed")}
    return {k: [str(v)] for k, v in keys.items() if v}


def cloud_status(state: dict, today: str) -> dict | None:
    """A running cloud shift's reading; None for a closed one, and for one
    whose session was lost: its end is on a day before `today`. Day-grained, as
    every reading of this module is stable for one tree on one day."""
    end = str(state.get("review-at") or "")
    if state.get("closed") or end[:10] < today:
        return None
    rows = []
    for w in state.get("workers") or []:
        detail = " ".join(str(w.get("task") or "").split())
        state_word = AWAITING if w.get("ended") else IN_PROGRESS
        if w.get("ended") and w.get("outcome") in UNDELIVERED:
            state_word, detail = NOT_DELIVERED, f"{w['outcome']}: {detail}"
        rows.append({"slug": str(w.get("name") or ""), "detail": _head(detail),
                     "state": state_word})
    process = " · ".join(f"{PROCESS_LABEL.get(name, name)} {p.get('share', '?')}%"
                         for name, p in (state.get("processes") or {}).items())
    keys = {"dispatched": [str(state.get("started") or "")],
            "live": [f"LIVE · cloud shift · ends {end[:16].replace('T', ' ')} UTC"],
            "issue": [str(state.get("issue") or "")]}
    return _status(str(state.get("slot") or ""), "dev", keys, rows, process)


def pick_slot(rows: list) -> dict | None:
    """The one slot the box shows: the OPEN record with the latest dispatch.

    `rows` are the per-record readings (`None` for a record that is closed).
    Dispatch order, never the record NAME's order: `-night` sorts before `-pm`
    on the same date, so a lexical pick shows yesterday's evening slot while
    tonight's runs are still on the board.
    """
    live = [r for r in rows if r]
    if not live:
        return None
    return max(live, key=lambda r: (r["dispatched"], r["slot"]))


# ------------------------------------------------------------ the renders ---
#: The Shift sub-part's anchor on the dashboard.
ANCHOR = "shift"

#: What the Shift part says when the Mind has no shift record at all.
FIXTURE = "(no shift yet)"


def _counts(st: dict) -> str:
    return f"{st['in_progress']} in progress · {st['awaiting']} awaiting review"


def _slot_label(st: dict) -> str:
    """The slot, with its paired process name when the reading carries one."""
    return f"{st['slot']} · {st['process']}" if st.get("process") else st["slot"]


def _mode(st: dict) -> str:
    """`LIVE`/`SHADOW` when the watcher's `- live:` line says the shift is
    running (it opens with the mode; a closed shift's line does not)."""
    word = (st.get("live") or "").split(" ", 1)[0]
    return word if word in ("LIVE", "SHADOW") else ""


def runs(st: dict | None) -> bool:
    """Whether the `- live:` line says so. `is_live` also counts a member which
    a closed shift carried to the next one."""
    return bool(st) and bool(_mode(st))


def is_live(st: dict | None) -> bool:
    return bool(st) and bool(_mode(st) or st["in_progress"])


def to_review(st: dict | None) -> int:
    """Members a human still has to review once the shift has ended."""
    if not st:
        return 0
    return st["awaiting"]


def active(st: dict | None) -> bool:
    """Running, or ended with something to review: the Shift part shows the
    detail. Otherwise it is one quiet line."""
    return bool(st) and (is_live(st) or bool(to_review(st)))


def badge(st: dict | None) -> str:
    """The Autopilot badge's shift reading, `''` when the shift has nothing to
    say: `LIVE · N in progress` while running, `N to review` after."""
    if is_live(st):
        return f"{_mode(st) or 'LIVE'} · {st['in_progress']} in progress"
    n = to_review(st)
    if n:
        return f"{n} to review"
    return ""


_STATUS_RE = re.compile(r"\s*—\s*status:\s*(https://\S+)\s*$")
_ISSUE_RE = re.compile(r"/issues/(\d+)")


def _issue_label(url: str) -> str:
    issue = _ISSUE_RE.search(url)
    return f"shift issue #{issue.group(1)}" if issue else "shift status"


def _live_parts(live: str) -> tuple[str, str]:
    """(text, url) of a `- live:` line: the watcher's words, and its trailing
    `— status: <url>`, to be linked by issue number rather than printed raw."""
    m = _STATUS_RE.search(live)
    return (live[:m.start()], m.group(1)) if m else (live, "")


def _quiet(st: dict | None, last: dict | None) -> tuple[str, str]:
    """(text, url) of the one quiet line an idle Shift part shows."""
    # `last` is the latest of all the records, so it is a later shift than an
    # unreviewed `st` it does not name.
    if st and (not last or last["slot"] == st["slot"]):
        return (f"last shift {st['slot']} — closed, nothing to review",
                st.get("issue") or _live_parts(st.get("live") or "")[1])
    if last:
        return (f"last shift {last['slot']} — {last.get('said', 'reviewed')}",
                last.get("issue", ""))
    return FIXTURE[1:-1], ""


#: The link to the Homeostasis page, which holds the history of these shifts.
MAINTENANCE_LINK = "What maintenance shifts have been doing"


def render_html(st: dict | None, last: dict | None = None, maintenance: str = "") -> str:
    """The Shift sub-part of the dashboard's Autopilot block, in the page's
    conventions: an `<h3>` with a quiet `facets` note, `facets` lines, the
    members as a list with their state pills, and — when nothing is running
    or awaiting review — one muted parenthesised line linking the issue.
    `maintenance` is the Homeostasis page's address, linked last when given."""
    esc = _html.escape
    more = (f'\n<p class="facets"><a href="{esc(maintenance)}">{MAINTENANCE_LINK}</a></p>'
            if maintenance else "")
    if not active(st):
        text, url = _quiet(st, last)
        link = f' · <a href="{esc(url)}">{esc(_issue_label(url))}</a>' if url else ""
        return (f'<h3 id="{ANCHOR}">Shift</h3>\n'
                f'<p class="muted">({esc(text)}{link})</p>{more}')
    H = [f'<h3 id="{ANCHOR}">Shift <span class="facets">({esc(_slot_label(st))} — '
         f"{esc(_counts(st))})</span></h3>"]
    text, url = _live_parts(st.get("live") or "")
    url = url or st.get("issue", "")
    if text or url:
        line = f"Live: {esc(text)}" if text else ""
        if url:
            line += (" · " if line else "") + f'<a href="{esc(url)}">{esc(_issue_label(url))}</a>'
        H.append(f'<p class="facets">{line}</p>')
    if st["members"]:
        items = []
        for r in st["members"]:
            line = (f'<code>{esc(r["slug"])}</code>'
                    f'{pills((r["state"], _TONE.get(r["state"], "n")))}')
            if r["detail"]:
                line += f'<span class="facets"> — {esc(r["detail"])}</span>'
            items.append(f"<li>{line}</li>")
        H.append("<ul>" + "".join(items) + "</ul>")
    if not to_review(st):
        H.append('<p class="muted">(nothing to review yet)</p>')
    return "\n".join(H) + more


def render_md(st: dict | None, last: dict | None = None, maintenance: str = "") -> str:
    """The same sub-part in markdown — the same words, in the same order, so
    the two versions of a board read as one page."""
    more = f"\n\n[{MAINTENANCE_LINK}]({maintenance})" if maintenance else ""
    if not active(st):
        text, url = _quiet(st, last)
        return "**Shift**\n\n_(" + text + (f" · [{_issue_label(url)}]({url})" if url else "") + ")_" + more
    L = [f"**Shift** ({_slot_label(st)} — {_counts(st)})", ""]
    text, url = _live_parts(st.get("live") or "")
    url = url or st.get("issue", "")
    if text or url:
        line = f"Live: {text}" if text else ""
        if url:
            line += (" · " if line else "") + f"[{_issue_label(url)}]({url})"
        L += [line, ""]
    for r in st["members"]:
        line = f"- `{r['slug']}` — {r['state']}"
        if r["detail"]:
            line += f" — {r['detail']}"
        L.append(line)
    if st["members"]:
        L.append("")
    if not to_review(st):
        L.append("_(nothing to review yet)_")
    return "\n".join(L).rstrip() + more
