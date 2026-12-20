"""agents/physiology/_attention.py — Autonomic (master orchestrator)'s attention.

Autonomic (master orchestrator) has two halves (ORGANISM.md "Physiology:
processes and Life"). Its *reflexes* (`_reflexes.py`) are health checks on
every watcher tick. Its *attention* is a short session started only when a reflex fires: it
diagnoses, acts through the steering commands or a fixed list of reversible
repairs, writes one intervention record and ends.

This module holds attention's decisions and its record, as pure functions
and slot-file reads and writes (epic physiology-life phases 5a and 5b). The
watcher's tick (`_orchestrator`) calls it: the tick stays deterministic and
every admission and allowlist decision is made here. It holds:

- `ATTENTION_REFLEXES` — the reflexes that may earn a session. Never
  `watcher-silent` (a dead watcher starts nothing) or `token-burn`.
- `ALLOWED_COMMANDS` — the steering commands a session may issue. Never `add`.
- `REPAIR_OPS` — the reversible repairs, fixed in code. `check_command`,
  `check_repair` and `check_action` refuse anything off these lists.
- `budget(brief)` — the per-shift session cap, the token sub-budget carved out
  of `token-budget:`, and the per-session caps.
- `wants_session(anomaly, counters, budget)` — whether a fired anomaly starts
  a session now, and why not when it does not; `admit` adds the shift-level
  rules (one look before an early close, enough window left).
- `append_intervention(slot, row)` / `read_interventions(slot)` — the
  intervention record, one JSON line per row in `<slot>/interventions.jsonl`.
- The session's slot files (phase 5b): `<slot>/attention/<n>/commands.jsonl`
  and `repairs.jsonl` (what the session asks the tick to apply),
  `report.json` (its diagnosis, written last: the session's end), and the
  shift's Autonomic log `<slot>/autonomic_log.md`, which each session reads
  first.
- The keyed bug draft each intervention files through the one Mind writer
  (`draft_path`, `draft_text`): one draft per source key, a repeat bumps
  its `Seen:` count.

It runs no subprocess and makes no network call.
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import re
import sys
from pathlib import Path

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.append(_HERE)
from _reflexes import key_of  # noqa: E402

#: The reflexes that may earn an attention session.
ATTENTION_REFLEXES = ("worker-blocked", "mind-checkout", "early-close-held",
                      "idle-with-room", "ledger-stuck", "refusal-repeats")
#: The reflexes that never do: a silent watcher cannot start one, token
#: burn is the human's to judge, and so is anything on RAL (phase 5: the RAL
#: reflex reports; no session ever holds, cancels or resubmits a job).
NEVER_ATTENDED = ("watcher-silent", "token-burn", "ral-breach")

#: The steering commands a session may issue, as the watcher's command set
#: names them. `add` is never one: a session never widens the shift's work.
ALLOWED_COMMANDS = ("pause", "resume", "drop", "cap", "kill", "stop", "clear-sweep")

#: The reversible repairs, and how each is applied. Each goes through the one
#: Mind writer or the slot directory, never a direct commit to the Mind.
REPAIR_OPS = {
    "drop-branchless-claim": "a `drop-section` op on `active.md` through the one Mind writer, "
                             "for a claim row with no branch that still holds a repo",
    "release-stale-lease": "a `leases/<task>.done` marker in the slot, reaped by the watcher",
    "refetch-mind": "the Mind writer's own fetch of PyAutoMind `main`, inside its "
                    "existing 10-minute cadence",
    "add-exclude": "a brief exclude for this shift only, kept in the slot; "
                   "the brief file is never changed",
    "rekick-watcher": "a line appended to the watcher's kick file, so a tick starts early",
}

#: `attention:` values. A brief without the line is `on`: both amendments are
#: ruled (2026-12-08), and phase 5b wires the watcher.
ATTENTION_VALUES = ("on", "off")
ATTENTION_DEFAULT = "on"
#: Sessions per shift when the brief has no `attention-cap:`.
DEFAULT_CAP = 3
#: The token sub-budget when the brief has no `attention-tokens:`: this share
#: of `token-budget:`, carved out of it and never added to it.
DEFAULT_TOKEN_SHARE = 10   # percent
#: Each session's own caps. The watcher enforces them by stopping the session.
SESSION_MINUTES = 20
SESSION_TOKENS = 150_000

INTERVENTIONS_FILE = "interventions.jsonl"
#: The fields of an intervention row, in order. Anything else is dropped.
ROW_FIELDS = ("row", "at", "reflex", "anomaly", "source_key", "action", "outcome",
              "draft", "tokens", "minutes", "note")
#: The longest a text field may be, and the most actions one row may name.
FIELD_MAX = 200
NOTE_MAX = 300
ACTIONS_MAX = 5
#: The action a row names when the session acted on nothing.
NO_ACTION = "none"
_INT_FIELDS = ("row", "tokens", "minutes")


class AttentionError(ValueError):
    """An action off the allowlists, or a row that is not a valid intervention."""


# --- the allowlists ------------------------------------------------------------------

def check_command(name: str) -> str:
    """The steering command `name` (a leading `/` is allowed), or AttentionError
    when a session may not issue it."""
    cmd = str(name or "").strip().lstrip("/").lower()
    if cmd not in ALLOWED_COMMANDS:
        raise AttentionError(f"steering command {name!r} is not allowed — one of "
                             + ", ".join(ALLOWED_COMMANDS))
    return cmd


def check_repair(op: str) -> str:
    """The repair op `op`, or AttentionError when it is not on `REPAIR_OPS`."""
    name = str(op or "").strip().lower()
    if name not in REPAIR_OPS:
        raise AttentionError(f"repair op {op!r} is not allowed — one of "
                             + ", ".join(REPAIR_OPS))
    return name


def check_action(action: str) -> str:
    """One action as a row records it: `command:<name>`, `repair:<op>` or
    `none`. Anything else is refused."""
    text = str(action or "").strip()
    if text == NO_ACTION:
        return text
    kind, _, name = text.partition(":")
    if kind == "command":
        return f"command:{check_command(name)}"
    if kind == "repair":
        return f"repair:{check_repair(name)}"
    raise AttentionError(f"action {action!r} is not allowed — `command:<name>`, "
                         "`repair:<op>` or `none`")


# --- the budget ----------------------------------------------------------------------

def _value(brief: dict, key: str) -> str:
    node = (brief or {}).get(key)
    return str(node.get("value", "") if isinstance(node, dict) else (node or "")).strip()


def _whole(value: str) -> int | None:
    return int(value) if re.fullmatch(r"\d+", value or "") else None


def budget(brief: dict) -> dict:
    """What bounds attention in a shift, from a parsed brief (`_brief.parse`'s
    `brief`, or `_brief.effective` of it, so a `/cap` on `token-budget:` lowers
    the sub-budget too):

    - `on`: `attention: on`, or no `attention:` line (`ATTENTION_DEFAULT`);
      `off` or any other value is off (report only);
    - `cap`: sessions per shift, `attention-cap:` or `DEFAULT_CAP` (0 is no
      session);
    - `tokens`: the sub-budget, `attention-tokens:` or `DEFAULT_TOKEN_SHARE`
      percent of `token-budget:`, never more than `token-budget:` (carved out,
      never added);
    - `session_minutes` / `session_tokens`: each session's own caps.
    """
    total = _whole(_value(brief, "token-budget"))
    cap = _whole(_value(brief, "attention-cap"))
    tokens = _whole(_value(brief, "attention-tokens"))
    if tokens is None:
        tokens = (total or 0) * DEFAULT_TOKEN_SHARE // 100
    if total is not None:
        tokens = min(tokens, total)
    return {"on": (_value(brief, "attention").lower() or ATTENTION_DEFAULT) == "on",
            "cap": DEFAULT_CAP if cap is None else cap,
            "tokens": tokens,
            "token_budget": total,
            "session_minutes": SESSION_MINUTES,
            "session_tokens": SESSION_TOKENS}


def spent(counters: dict | None) -> dict:
    """What attention has used this shift, from `counters["attention"]`:
    `{"keys": [anomaly keys a session started for], "tokens": int}`."""
    att = (counters or {}).get("attention") or {}
    keys = att.get("keys") if isinstance(att.get("keys"), list) else []
    tokens = att.get("tokens") if isinstance(att.get("tokens"), int) else 0
    # A Codex turn can publish its report before its usage. Reserve the
    # allowance for admission without inflating the measured total.
    for entry in ((counters or {}).get("usage") or {}).values():
        if (isinstance(entry, dict) and entry.get("kind") == "attention"
                and entry.get("codex_session") and entry.get("total") is None):
            tokens += int(entry.get("reserve") or 0)
    return {"keys": [str(k) for k in keys], "tokens": max(tokens, 0)}


def wants_session(anomaly: dict, counters: dict | None, bud: dict) -> dict:
    """Whether a fired anomaly starts an attention session now.

    `{"start": bool, "why": str, "key": str, "session_tokens": int}`. It starts
    only when attention is on, the reflex is one of `ATTENTION_REFLEXES`, no
    session has started for the same anomaly key, fewer than `cap` sessions
    have started and the sub-budget has tokens left. A session's token cap is
    `SESSION_TOKENS` or what is left of the sub-budget, whichever is less."""
    keyed = anomaly.get("key") or (key_of(anomaly) if all(
        anomaly.get(k) for k in ("reflex", "subject", "since")) else "")
    key = str(keyed)
    reflex = anomaly.get("reflex")
    used = spent(counters)
    left = max(bud.get("tokens", 0) - used["tokens"], 0)

    def no(why: str) -> dict:
        return {"start": False, "why": why, "key": key, "session_tokens": 0}

    if not key:
        return no("the anomaly has no key and no since — no episode to attend")
    if not bud.get("on"):
        return no("attention: off — report only")
    if reflex not in ATTENTION_REFLEXES:
        return no(f"reflex {reflex} never earns a session")
    if key in used["keys"]:
        return no(f"a session already started for {key}")
    if len(used["keys"]) >= bud.get("cap", DEFAULT_CAP):
        return no(f"attention-cap {bud.get('cap', DEFAULT_CAP)} reached")
    if left <= 0:
        return no(f"attention-tokens {bud.get('tokens', 0)} spent")
    return {"start": True, "why": f"reflex {reflex} fired", "key": key,
            "session_tokens": min(bud.get("session_tokens", SESSION_TOKENS), left)}


def source_key_of(anomaly: dict) -> str:
    """The `Source-key:` of an intervention's bug draft: the reflex and its
    subject, without the episode's start, so the same fault in a later shift
    lands on the same draft."""
    return f"attention:{anomaly.get('reflex')}:{anomaly.get('subject')}"[:FIELD_MAX]


# --- the record ----------------------------------------------------------------------

def _text(value, limit: int = FIELD_MAX) -> str:
    text = " ".join(str(value if value is not None else "").split())
    return text if len(text) <= limit else text[:limit - 1] + "…"


def _iso(t: _dt.datetime) -> str:
    return t.astimezone(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def make_row(row: dict, *, now: _dt.datetime | None = None) -> dict:
    """An intervention row checked and bounded: known fields only, the reflex
    one of `ATTENTION_REFLEXES`, every action on the allowlists, text fields
    one line of at most `FIELD_MAX` characters (`note` `NOTE_MAX`), counts
    whole numbers. Raises AttentionError on a reflex or action off the lists."""
    if row.get("reflex") not in ATTENTION_REFLEXES:
        raise AttentionError(f"reflex {row.get('reflex')!r} never earns a session")
    actions = row.get("action", NO_ACTION)
    actions = [actions] if isinstance(actions, str) else list(actions or [NO_ACTION])
    if len(actions) > ACTIONS_MAX:
        raise AttentionError(f"{len(actions)} actions — at most {ACTIONS_MAX} a row")
    out: dict = {}
    for field in ROW_FIELDS:
        v = row.get(field)
        if field == "action":
            out[field] = [check_action(a) for a in actions]
        elif field in _INT_FIELDS:
            if v is not None:
                if isinstance(v, bool) or not isinstance(v, int) or v < 0:
                    raise AttentionError(f"{field}: {v!r} is not a whole number")
                out[field] = v
        elif field == "at":
            out[field] = _text(v or _iso(now or _dt.datetime.now(_dt.timezone.utc)), 40)
        elif v not in (None, ""):
            out[field] = _text(v, NOTE_MAX if field == "note" else FIELD_MAX)
    return out


def read_interventions(slot: Path) -> list[dict]:
    """The slot's intervention rows, in order. A missing file is none; a line
    that is not a JSON object is skipped."""
    f = Path(slot) / INTERVENTIONS_FILE
    try:
        raw = f.read_bytes()
    except OSError:
        return []
    rows = []
    for line in raw.split(b"\n"):
        if not line.strip():
            continue
        try:
            r = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if isinstance(r, dict):
            rows.append(r)
    return rows


def append_intervention(slot: Path, row: dict, *, now: _dt.datetime | None = None) -> dict:
    """Check and bound `row` (`make_row`), number it after the slot's last row
    and append it to `<slot>/interventions.jsonl` as one JSON line. Returns
    the row as written."""
    out = make_row(row, now=now)
    rows = read_interventions(slot)
    out["row"] = max([r["row"] for r in rows if isinstance(r.get("row"), int)] + [len(rows)]) + 1
    out = {k: out[k] for k in ROW_FIELDS if k in out}
    line = (json.dumps(out, sort_keys=False, ensure_ascii=False) + "\n").encode("utf-8")
    Path(slot).mkdir(parents=True, exist_ok=True)
    fd = os.open(Path(slot) / INTERVENTIONS_FILE, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
    try:
        os.write(fd, line)
    finally:
        os.close(fd)
    return out



# --- phase 5b: admission in a shift ---------------------------------------------------

#: The reflex whose session holds the shift's early close until it ends.
CLOSE_REFLEX = "early-close-held"
#: The fewest tokens a session is started with. Less cannot diagnose anything
#: (a Claude Code session's own context is larger), so a sub-budget with less
#: left starts no session: stricter than amendment A1, never wider.
MIN_SESSION_TOKENS = 50_000


def admit(anomaly: dict, counters: dict | None, bud: dict, *,
          minutes_left: float | None = None, login_expired: bool = False,
          margin_s: float = 0) -> dict:
    """`wants_session`, then the rules a shift adds:

    - one look before an early close: an `early-close-held` anomaly starts a
      session at most once per shift (`counters["attention"]["close_looked"]`),
      since the reflex fires again, under a new key, on each closing tick;
    - a session needs its whole time cap, plus `margin_s` (the watcher's tick
      interval, so the tick that stops it is inside the window), before
      `review-at:`;
    - a session needs at least `MIN_SESSION_TOKENS` (its cap is what is left
      of the sub-budget, so a small sub-budget starts none);
    - no session starts while the CLI login has expired (no worker does either).

    Same shape as `wants_session`, plus `holds_close` (the session holds the
    early close until it ends)."""
    want = wants_session(anomaly, counters, bud)
    want["holds_close"] = False
    if not want["start"]:
        return want

    def no(why: str) -> dict:
        return {**want, "start": False, "session_tokens": 0, "holds_close": False, "why": why}
    if login_expired:
        return no("the CLI login has expired — no session starts until it passes")
    if want["session_tokens"] < MIN_SESSION_TOKENS:
        return no(f"{want['session_tokens']} tokens left of attention-tokens "
                  f"{bud.get('tokens', 0)} — a session needs {MIN_SESSION_TOKENS}")
    att = (counters or {}).get("attention") or {}
    if anomaly.get("reflex") == CLOSE_REFLEX:
        if att.get("close_looked"):
            return no("the one look before an early close was taken this shift")
    need = bud.get("session_minutes", SESSION_MINUTES) * 60 + margin_s
    if minutes_left is not None and minutes_left * 60 < need:
        return no(f"{max(int(minutes_left), 0)} min before review-at — a session "
                  f"needs {bud.get('session_minutes', SESSION_MINUTES)} min and a tick")
    want["holds_close"] = anomaly.get("reflex") == CLOSE_REFLEX
    return want


def over_cap(rec: dict, now: _dt.datetime) -> str:
    """Why a running session must be stopped now ('' when it may run on): its
    `SESSION_MINUTES` time cap, or its token cap (`rec["session_tokens"]`,
    never above `SESSION_TOKENS`) by its last measured usage."""
    started = _parse(rec.get("started"))
    if started is not None and (now - started).total_seconds() >= \
            int(rec.get("session_minutes") or SESSION_MINUTES) * 60:
        return f"stopped at the {int(rec.get('session_minutes') or SESSION_MINUTES)}-minute cap"
    cap = int(rec.get("session_tokens") or SESSION_TOKENS)
    if int(rec.get("tokens") or 0) >= cap:
        return f"stopped at the {cap}-token cap"
    return ""


def _parse(value) -> _dt.datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        t = _dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=_dt.timezone.utc)


# --- phase 5b: the session's slot files -----------------------------------------------

ATTENTION_DIR = "attention"
COMMANDS_FILE = "commands.jsonl"
REPAIRS_FILE = "repairs.jsonl"
REPORT_FILE = "report.json"
LOG_FILE = "autonomic_log.md"
#: The most lines of one session's command or repair file the tick reads:
#: a session acts a few times, never a stream.
LINES_MAX = 20
#: The largest slot file the tick reads (commands, repairs, report).
FILE_MAX = 64 * 1024


def session_dir(slot: Path, n: int) -> Path:
    """`<slot>/attention/<n>/`: the n-th session's files."""
    return Path(slot) / ATTENTION_DIR / str(int(n))


def read_requests(path: Path) -> list:
    """The complete JSON lines of a session's commands or repairs file, in
    order, at most `LINES_MAX`; a line that is not a JSON object stays in
    place as None (so the tick refuses and counts it once). A last line with
    no newline yet is still being written: it is left for the next read. A
    missing or too-large file is none."""
    try:
        if Path(path).stat().st_size > FILE_MAX:
            return []
        raw = Path(path).read_bytes()
    except OSError:
        return []
    out: list = []
    for line in raw.split(b"\n")[:-1]:      # the tail after the last newline waits
        if not line.strip():
            continue
        if len(out) >= LINES_MAX:
            break
        try:
            r = json.loads(line)
        except (ValueError, RecursionError):
            r = None
        out.append(r if isinstance(r, dict) else None)
    return out


def read_report(path: Path) -> dict | None:
    """The session's `report.json` (`outcome`, `note`), or None while it has
    not written one, or while what it wrote does not parse yet (a write in
    progress; the time cap ends a session whose report never parses). A
    report that parses to anything but an object is an empty report."""
    try:
        if Path(path).stat().st_size > FILE_MAX:
            return {}
        r = json.loads(Path(path).read_bytes())
    except FileNotFoundError:
        return None
    except (OSError, ValueError, RecursionError):
        return None
    return r if isinstance(r, dict) else {}


def log(slot: Path, now: _dt.datetime, text: str) -> None:
    """One line of the shift's Autonomic log, which each session reads first."""
    f = Path(slot) / LOG_FILE
    head = "" if f.exists() else ("# Autonomic (master orchestrator) log\n\n"
                                  "One line per attention session start, apply and end.\n\n")
    with open(f, "a", encoding="utf-8") as fh:
        fh.write(f"{head}- {_iso(now)} {_text(text, NOTE_MAX)}\n")


# --- phase 5b: the keyed bug draft ---------------------------------------------------

DRAFT_DIR = "draft/bug/pyautobrain"
DRAFT_PREFIX = "autonomic_"
DRAFT_PATH_RE = re.compile(r"^draft/bug/pyautobrain/autonomic_[a-z0-9][a-z0-9_-]{0,100}\.md$")


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(text or "").lower()).strip("_")[:48] or "x"


def draft_path(anomaly: dict) -> str:
    """The keyed draft's path: one per reflex and subject, so the same fault
    in a later shift lands on the same file (`source_key_of`)."""
    return f"{DRAFT_DIR}/{DRAFT_PREFIX}{_slug(anomaly.get('reflex'))}_" \
           f"{_slug(anomaly.get('subject'))}.md"


def draft_text(anomaly: dict, row: dict, today: str) -> str:
    """The keyed bug draft an intervention files: `Source-key:` names the
    fault, `Seen: 1` counts it (the writer bumps it on a repeat). It names no
    `Witness:` and is `Unattended: never`, so no shift ever picks it: the fix
    is the human's (organ fixes are propose-only)."""
    actions = row.get("action") or [NO_ACTION]
    head = [f"# Autonomic: {_text(anomaly.get('reflex'), 40)} on "
            f"{_text(anomaly.get('subject'), 80)}", "",
            "Type: bug", "Target: PyAutoBrain", "Repos:", "- PyAutoBrain",
            "Difficulty: small", "Autonomy: supervised", "Priority: normal",
            "Status: draft", f"Filed: {today}", "Consequence: judge",
            "Unattended: never", "Lane: local-dev",
            f"Source-key: {source_key_of(anomaly)}", "Seen: 1"]
    body = ["", "Filed by an attention session of Autonomic (master orchestrator). "
                "A repeat of the same fault bumps `Seen:` instead of filing a second draft.",
            "", "## What fired", "", f"> {_text(anomaly.get('line'), NOTE_MAX)}", "",
            "## What Autonomic did", "",
            *[f"- `{a}`" for a in actions],
            f"- outcome: {_text(row.get('outcome') or '?')}", "",
            "## Diagnosis", "", "> " + _text(row.get("note") or "(the session left no note)",
                                             NOTE_MAX), ""]
    return "\n".join(head + body)
