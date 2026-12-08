"""agents/physiology/_attention.py — Autonomic (master orchestrator)'s attention.

Autonomic (master orchestrator) has two halves (ORGANISM.md "Physiology:
processes and Life"). Its *reflexes* (`_reflexes.py`) are health checks on
every watcher tick. Its *attention* is a short session started only when a reflex fires: it
diagnoses, acts through the steering commands or a fixed list of reversible
repairs, writes one intervention record and ends.

This module holds attention's decisions and its record, as pure functions
(epic physiology-life phase 5a). Nothing calls it from the watcher's tick yet,
so no session starts and no repair is applied; phase 5b wires it in. It
holds:

- `ATTENTION_REFLEXES` — the reflexes that may earn a session. Never
  `watcher-silent` (a dead watcher starts nothing) or `token-burn`.
- `ALLOWED_COMMANDS` — the steering commands a session may issue. Never `add`.
- `REPAIR_OPS` — the reversible repairs, fixed in code. `check_command`,
  `check_repair` and `check_action` refuse anything off these lists.
- `budget(brief)` — the per-shift session cap, the token sub-budget carved out
  of `token-budget:`, and the per-session caps.
- `wants_session(anomaly, counters, budget)` — whether a fired anomaly starts
  a session now, and why not when it does not.
- `append_intervention(slot, row)` / `read_interventions(slot)` — the
  intervention record, one JSON line per row in `<slot>/interventions.jsonl`.

It reads and writes nothing but that file: no subprocess, no network.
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
#: The reflexes that never do: a silent watcher cannot start one, and token
#: burn is the human's to judge.
NEVER_ATTENDED = ("watcher-silent", "token-burn")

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
#: ruled (2026-12-08). Nothing acts until phase 5b wires the watcher.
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

