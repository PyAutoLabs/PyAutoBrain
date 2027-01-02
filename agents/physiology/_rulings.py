"""agents/physiology/_rulings.py — the human's rulings on Autonomic's interventions.

Physiology-life phase 7a (PyAutoBrain#847). At shift close the watcher writes
the digest into the shift's Mind record (`batches/<slot>.md`), including the
`### Interventions` table (`_digest.interventions_lines`). At review the human
rules each row, and the review writes the rulings into the record's header,
beside `review-minutes-actual:`:

    - intervention-rulings:
      - 1: right
      - 2: asked — should have paused first
      - 3: wrong — dropped the human's named task
    - attention-regrant: 2026-12-12 — <the human's words>

Keys are the table's `row` values. A ruling is `right`, `wrong` or `asked`
(should have asked), with an optional note after ` — `. A row with no ruling
is `unjudged`. `attention-regrant:` may sit in any record (normally the next
brief's), dated, and is written only from the human's dictated words.

This module reads those three things from a record and decides whether a
revert stands (AUTONOMY.md, "Autonomic (master orchestrator) and its
interventions": one `wrong` ruling returns Autonomic to report-only until the
human re-grants it). Rulings and re-grants are read from the record's header
only (the lines before its first `## ` heading), never from the digest: a
proof packet quoted in the digest is a worker's text, and must not be able to
grant anything.

`read_records` reads every record from a Mind checkout's working tree and
from its local `origin/main` ref (read-only `git show` and `git rev-parse`,
showing only the records that differ), never fetching. Mind's `scripts/lifecycle.py` keeps a small twin of
the table and rulings parse (it cannot import Brain); change both together.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import re
import subprocess
from pathlib import Path

RULINGS_KEY = "intervention-rulings"
REGRANT_KEY = "attention-regrant"
#: The rulings a row may get: right, wrong, or should have asked.
RULINGS = ("right", "wrong", "asked")
UNJUDGED = "unjudged"
#: A twin of `_digest.INTERVENTIONS_HEADING` (a test keeps them equal).
INTERVENTIONS_HEADING = "### Interventions"
#: The `+N more` line `_digest.interventions_lines` writes past its row cap.
_MORE_RE = re.compile(r"^- \+(\d+) more in ")
_TOO_LARGE = "- interventions file too large"

_COMMENT_RE = re.compile(r"\s+#\s.*$")
_TOP_RE = re.compile(r"^- ([a-z][a-z0-9-]*):\s*(.*)$")
_CHILD_RE = re.compile(r"^[ \t]+- (\S+?):\s*(.*)$")
_RULING_RE = re.compile(r"^([a-z]+)(?:\s+[—–-]\s+(.*))?$")
_REGRANT_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})\s+[—–-]\s+(\S.*)$")
_PIPE_RE = re.compile(r"(?<!\\)\|")


def _header(text: str) -> list[str]:
    """The record's own lines: everything before its first `## ` heading."""
    out = []
    for line in text.splitlines():
        if line.startswith("## "):
            break
        out.append(line)
    return out


def _cells(line: str) -> list[str]:
    body = line.strip()
    body = body[1:] if body.startswith("|") else body
    body = body[:-1] if body.endswith("|") and not body.endswith("\\|") else body
    return [c.strip().replace("\\|", "|").replace("&lt;", "<").replace("&gt;", ">")
            for c in _PIPE_RE.split(body)]


def interventions_table(text: str) -> dict:
    """The record's digest Interventions table: `rows` (one dict per row,
    keyed by the header's column names, so a multi-process table's `process`
    column is read like any other), `more` (the `+N more` count: rows not in
    the record), `too_large` (the digest's notice in place of a table) and
    `present` (the heading is there)."""
    out = {"rows": [], "more": 0, "too_large": False, "present": False}
    lines = text.splitlines()
    digest = next((i for i, ln in enumerate(lines) if ln.rstrip() == "## Digest"), None)
    if digest is None:
        return out
    start = next((i for i in range(digest + 1, len(lines))
                  if lines[i].rstrip() == INTERVENTIONS_HEADING), None)
    if start is None:
        return out
    out["present"] = True
    columns: list[str] | None = None
    for ln in lines[start + 1:]:
        if ln.startswith("#"):
            break
        s = ln.strip()
        if s.startswith("|"):
            cells = _cells(s)
            if columns is None:
                columns = cells
            elif not all(re.fullmatch(r":?-+:?", c) for c in cells if c):
                out["rows"].append(dict(zip(columns, cells)))
            continue
        m = _MORE_RE.match(s)
        if m:
            out["more"] = int(m.group(1))
        elif s.startswith(_TOO_LARGE):
            out["too_large"] = True
    return out


def actions_of(row: dict) -> list[str]:
    """A row's actions: the digest joins a list with ", "."""
    return [a.strip() for a in str(row.get("action") or "").split(",") if a.strip()]


def is_cloud_record(text: str) -> bool:
    """Whether a batch record is a cloud shift's (`_cloud_shift.record`)."""
    return "- cloud-shift: yes" in _header(text)


def rulings(text: str) -> tuple[dict, list[str]]:
    """({row: {"ruling", "note", "line"}}, errors) from the record's
    `intervention-rulings:` block(s). An unknown ruling or a row ruled twice
    is an error; an unknown ruling is left out of the result."""
    out: dict[str, dict] = {}
    errors: list[str] = []
    inside = False
    for i, line in enumerate(_header(text)):
        top = _TOP_RE.match(line)
        if top:
            inside = top.group(1) == RULINGS_KEY
            continue
        if not inside:
            continue
        if not line.strip():
            continue
        child = _CHILD_RE.match(line)
        if not child:
            inside = False
            continue
        key, raw = child.group(1), _COMMENT_RE.sub("", child.group(2)).strip()
        m = _RULING_RE.match(raw)
        if not m or m.group(1) not in RULINGS:
            errors.append(f"{RULINGS_KEY}: row {key}: {raw or 'empty'!s} — one of "
                          + " | ".join(RULINGS) + " (a note may follow ` — `)")
            continue
        if key in out:
            errors.append(f"{RULINGS_KEY}: row {key} is ruled twice")
            continue
        out[key] = {"ruling": m.group(1), "note": (m.group(2) or "").strip(), "line": i}
    return out, errors


def regrants(text: str) -> tuple[list[dict], list[str]]:
    """([{"date", "words", "line"}], errors) from the record's
    `attention-regrant:` lines. A line without a real YYYY-MM-DD date and the
    human's words after ` — ` is an error and grants nothing."""
    out, errors = [], []
    for i, line in enumerate(_header(text)):
        top = _TOP_RE.match(line)
        if not top or top.group(1) != REGRANT_KEY:
            continue
        raw = top.group(2).strip()
        m = _REGRANT_RE.match(raw)
        try:
            ok = bool(m) and bool(_dt.date.fromisoformat(m.group(1)))
        except ValueError:
            ok = False
        if not ok:
            errors.append(f"{REGRANT_KEY}: {raw or 'empty'!s} — `YYYY-MM-DD — "
                          "<the human's words>`")
            continue
        out.append({"date": m.group(1), "words": m.group(2).strip(), "line": i})
    return out, errors


def parse_record(name: str, text: str) -> dict:
    """One record: its table, rulings, re-grants and errors. `name` is the
    record's slot (its file name without `.md`). A ruled row the table does
    not have is an error (the table's visible rows are the only keys)."""
    table = interventions_table(text)
    ruled, errors = rulings(text)
    grants, g_errors = regrants(text)
    keys = {str(r.get("row", "")) for r in table["rows"]}
    errors = errors + [f"{RULINGS_KEY}: row {k} — no such row in the record's "
                       "Interventions table" for k in ruled if k not in keys] + g_errors
    return {"name": name, "table": table, "rulings": ruled, "regrants": grants,
            "errors": errors, "cloud": is_cloud_record(text)}


def ruling_of(record: dict, row: dict) -> str:
    """A table row's ruling, or `unjudged`."""
    return (record["rulings"].get(str(row.get("row", ""))) or {}).get("ruling", UNJUDGED)


def revert_standing(records: list[dict]) -> dict:
    """Whether a revert stands: the newest `wrong` ruling, in record order
    (records by name, then line order inside one record), with no
    `attention-regrant:` after it. A `wrong` ruling counts even when its row
    key is not in the table (a typo of a real row is still the human's word
    that an intervention was harmful). Returns {"standing", "since"
    (`<record>: row N`), "record", "row", "why"}."""
    last_wrong = None
    regranted = False
    for rec in sorted(records, key=lambda r: r["name"]):
        events = [(v["line"], "wrong", k) for k, v in rec["rulings"].items()
                  if v["ruling"] == "wrong"]
        events += [(g["line"], "regrant", g["date"]) for g in rec["regrants"]]
        for _line, kind, what in sorted(events):
            if kind == "wrong":
                last_wrong, regranted = (rec["name"], what), False
            elif last_wrong is not None:
                regranted = True
    if last_wrong is None:
        return {"standing": False, "since": "", "record": "", "row": "",
                "why": "no intervention is ruled wrong"}
    since = f"{last_wrong[0]}: row {last_wrong[1]}"
    if regranted:
        return {"standing": False, "since": since, "record": last_wrong[0],
                "row": last_wrong[1],
                "why": f"{since} was ruled wrong; a later attention-regrant: restored "
                       "attention"}
    return {"standing": True, "since": since, "record": last_wrong[0], "row": last_wrong[1],
            "why": f"{since} was ruled wrong and no later attention-regrant: is recorded "
                   "— Autonomic is report-only"}


def _events(rec: dict) -> int:
    return len(rec["rulings"]) + len(rec["regrants"])


def _blob_id(data: bytes, width: int) -> str:
    """The git blob id of `data` (SHA-1, or SHA-256 for a 64-hex repo)."""
    h = hashlib.sha256() if width == 64 else hashlib.sha1()
    h.update(b"blob %d\0" % len(data) + data)
    return h.hexdigest()


def _git(mind: Path, *args: str) -> str | None:
    try:
        res = subprocess.run(["git", "-C", str(mind), *args], capture_output=True,
                             text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    return res.stdout if res.returncode == 0 else None


def _origin_texts(mind: Path, local: dict[str, bytes],
                  ref: str = "origin/main") -> dict[str, str]:
    """{record name: text} for each `batches/*.md` on Mind's local `ref` whose
    content differs from the working tree's (`local`, raw bytes by name).
    Read-only `git rev-parse` and `git show` only, never a fetch: one show
    lists the tree, one rev-parse gives every blob id, and only the records
    that differ are shown. Empty when `mind` is not a git checkout of its own
    or the ref is missing."""
    top = _git(mind, "rev-parse", "--show-toplevel")
    if top is None or Path(top.strip()).resolve() != Path(mind).resolve():
        return {}
    listing = _git(mind, "show", f"{ref}:batches")
    if listing is None:
        return {}
    names = [n for n in listing.splitlines()[2:]
             if n.endswith(".md") and "/" not in n and n != "AGENTS.md"]
    if not names:
        return {}
    ids = _git(mind, "rev-parse", *[f"{ref}:batches/{n}" for n in names])
    ids = ids.split() if ids is not None else []
    if len(ids) != len(names):
        return {}
    out = {}
    for n, blob in zip(names, ids):
        stem = n[:-3]
        if stem in local and _blob_id(local[stem], len(blob)) == blob:
            continue
        text = _git(mind, "show", f"{ref}:batches/{n}")
        if text is not None:
            out[stem] = text
    return out


def read_records(mind: Path, *, upto: str | None = None,
                 current: tuple[str, str] | None = None,
                 origin: bool = True) -> list[dict]:
    """Every batch record, parsed, sorted by name: `batches/*.md` in the
    working tree and on the local `origin/main` ref (a record pushed from a
    linked worktree is seen at once; nothing is fetched). Where both copies
    exist, the one with more rulings and re-grants is read (a tie reads the
    working tree). `upto` keeps records whose name sorts at or before it;
    `current` is (name, text) read in place of that record's copies."""
    raw: dict[str, bytes] = {}
    batches = Path(mind) / "batches"
    try:
        files = sorted(batches.glob("*.md"))
    except OSError:
        files = []
    for f in files:
        if f.name == "AGENTS.md":
            continue
        try:
            raw[f.stem] = f.read_bytes()
        except OSError:
            continue
    parsed = {n: parse_record(n, b.decode("utf-8", errors="replace"))
              for n, b in raw.items()}
    if origin:
        for n, t in _origin_texts(Path(mind), raw).items():
            rec = parse_record(n, t)
            if n not in parsed or _events(rec) > _events(parsed[n]):
                parsed[n] = rec
    if current is not None:
        parsed[current[0]] = parse_record(*current)
    return [parsed[n] for n in sorted(parsed) if upto is None or n <= upto]
