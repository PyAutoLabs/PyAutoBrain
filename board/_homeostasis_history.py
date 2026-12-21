#!/usr/bin/env python3
"""The Homeostasis history: one line per UTC day of every maintenance finding
(PyAutoBrain#900).

`homeostasis.json` is a snapshot of now, replaced on every render, and only the
hygiene ledger kept a trend. This keeps, for every source `batch maintain`
reads, the RAW keys it listed and what that read could and could not see, so
two days are compared only where both looked at the same things.

Format: JSONL, one line per UTC day, oldest first::

    {"schema": 1, "date": "2026-12-21", "sources": {"<source>": <observation>}}

An observation::

    {"state": "read|stale|partial|unread", "why": "<a gap, in words>",
     "keys": ["<raw key>", ...],
     "basis": {...} | null,        what must be equal for two days to compare
     "scope": {"repos": [...] | null, "unknown": [{"repo", "prefixes"}]},
     "carried": ["<mark>", ...],   unlisted keys the board still has an
                                    unsettled row for, as short hashes (`mark`)
     "observed_at": "<UTC>", "source_at": "<UTC, the source's own time>" | null,
     "sha": "<Brain commit>" | null, "origin": "render|hygiene-ledger|shift-snapshot"}

A day may also hold `evidence` (`_homeostasis_recovery.py`), what GitHub said
that day about merged fixes and may later delete::

    {"merges": {"<owner/repo#n>": {"at", "sha"} | {}},      {}: not a merged fix
     "runs": [{"key", "fix": "<merge sha>", "result": "pass|fail|read",
               "url", "at", "sha", "seen": "<the render that found it>"}]}

The rules:

* **Unknown is never zero, and never fixed.** A source that was not read whole,
  a repo it did not cover, or a noise repo with more messages than its board
  shows, says nothing about a key it does not list (`knows`).
* **Coverage breaks are not trends.** `basis` holds the rules version (`RULES`)
  and the limits a source filed under. A different basis, or none on record,
  is not comparable (`compare`).
* **Raw keys are stored; causes are computed** (`cause_of`, `CAUSE_VERSION`), so
  a better grouping later can be applied to the whole history.
* **Past days never change.** Only the latest day takes new observations, each
  replaced only by one that knows at least as much (`merge_source`).
* **Every result cites its observations** by date, source and digest, and
  `rebuild` recomputes it from those alone.

A key that is `gone` is no longer reported. That is not a verified recovery.
The metrics are defined in `config/homeostasis_metrics.yaml`.

Write path: a published sidecar with the hygiene ledger's safeguards, see
`_hygiene_ledger.py`. `fetch` and `check_publish` fail closed, so a lost or
altered history stops the job before its deploy. `fetch` seeds a true first
publish from records that already exist: the hygiene ledger's days and the
Mind's shift snapshots. A snapshot, or a ledger day from before its scanner's
last rule change (`SEED_SINCE`), has no basis: it proves only that a key was
listed that day. Standard library only, like every board helper.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _hygiene_ledger as ledger  # noqa: E402

BRAIN_HOME = Path(__file__).resolve().parents[1]
HISTORY_NAME = "homeostasis_history.jsonl"
ENV = "BOARD_HOMEOSTASIS_HISTORY"
#: board.json's key: {"days": n}, the cross-check on a truncated history.
BOARD_KEY = "maintenance_history"
METRICS = BRAIN_HOME / "config" / "homeostasis_metrics.yaml"
SCHEMA = 1
#: The version of what each source lists and how it names a key. Bump a
#: source's number when its key format or its filing rules change (for a hygiene
#: mode, what its scanner flags): earlier days then stop comparing with later
#: ones, instead of showing a false change.
RULES = {"census": 1, "monitoring": 1, "release": 1, "timing": 1, "noise": 1,
         "hygiene": 1, **{f"hygiene:{mode}": 1 for mode in ledger.KEYED_MODES}}
#: The first ledger day each mode's version 1 describes, from the scanners' git
#: history: all were still changing until 30 November 2026, and `artifacts`
#: stopped flagging declared package data on 18 December.
SEED_SINCE = {"artifacts": "2026-12-19"}
SEED_SINCE_DEFAULT = "2026-12-02"
#: The key families `carried` keeps for each source that reads the Heart board.
TIMING_PREFIXES = frozenset({"timing", "slow", "smoke", "ci"})
OWN_PREFIXES = frozenset({"timing", "slow", "smoke", "noise", "no_run", *ledger.KEYED_MODES})
OVER_DAYS = 30
CAUSE_VERSION = 1
READ, STALE, PARTIAL, UNREAD = "read", "stale", "partial", "unread"
STATES = (READ, STALE, PARTIAL, UNREAD)
WHY_MAX = 200
_DATE_RX = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_ABS_RX = re.compile(r"(?<![\w.~:/])/(?:[^\s/,;()'\"`]+/)+([^\s/,;()'\"`]+)")


class HistoryError(ledger.LedgerError):
    """The history cannot be read, extended or published without losing or
    altering a day, or a result no longer matches what it cites."""


def _batch():
    import _homeostasis
    return _homeostasis._batch()


def _maintain():
    return _batch()[0]


def _digest(value) -> str:
    text = json.dumps(value, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _utc(when: datetime) -> str:
    return when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def mark(key: str) -> str:
    """A key as `carried` stores it: hundreds of rows a day, only ever asked
    whether one key is among them."""
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:10]


# --- observe ---------------------------------------------------------------------

def _basis(M, source: str, read: dict) -> dict:
    """What must be equal for two days of `source` to compare."""
    out: dict = {"rules": RULES.get(source, 0)}
    data = read.get("data") if isinstance(read.get("data"), dict) else {}
    perf = data.get("performance") if isinstance(data.get("performance"), dict) else {}
    if source in ("census", "release"):
        name = str(read.get("source") or "none")
        out["from"] = "file" if name.startswith("file ") else name
    elif source == "timing":
        budget = perf.get("budget") if isinstance(perf.get("budget"), dict) else {}
        out["budgets"] = {k: v for k, v in sorted(budget.items())
                          if isinstance(v, (int, float)) and not isinstance(v, bool)
                          and k != "absent_reads"}
        out["epoch"] = perf.get("epoch")
        out["over_budget"] = M.has_over_budget(data)
    elif source == "noise":
        out["top_n"] = (perf.get("noise") or {}).get("top_n")
        # What the reviewed list matches, not the reasons written beside it.
        out["expected"] = _digest([[str(getattr(e.get(f), "pattern", e.get(f)))
                                    for f in ("warncls", "module", "msg")]
                                   for e in M.load_noise_expected()[0] or []])
    return out


def _scope(M, source: str, read: dict) -> dict:
    """The repos a read covered (null: the source does not say) and those whose
    unlisted keys it cannot speak for, as `_maintain.read_carries` rules."""
    data = read.get("data") if isinstance(read.get("data"), dict) else {}
    if source == "noise":
        cov = (M.noise_block(data) or {}).get("coverage") or {}
        return {"repos": sorted({str(r).strip() for r in cov.get("repos_read") or []}),
                "unknown": [{"repo": r, "prefixes": ["noise:"]}
                            for r in sorted(M.noise_unknown_repos(data))]}
    if source == "timing":
        if not M.has_over_budget(data):
            unknown = [{"repo": "*", "prefixes": ["slow:"]}]
        else:
            unknown = []
        legs = {leg.rsplit("/", 1)[0] for leg in M.budget_incomplete(data)}
        unknown += [{"repo": r, "prefixes": ["slow:", "timing:import:"]} for r in sorted(legs)]
        return {"repos": None, "unknown": unknown}
    return {"repos": None, "unknown": []}


def _carried(M, source: str, keys: set, every: set) -> list[str]:
    """The marks of the `every` carried keys `source` could list and does not.
    `every` includes what other sources list: a key that leaves this list for
    another source's is still on the board."""
    if source == "census":
        mine = {k for k in every if k.startswith("no_run:")}
    elif source == "timing":
        mine = {k for k in every if k.partition(":")[0] in TIMING_PREFIXES}
    elif source in ("monitoring", "release"):
        skip = OWN_PREFIXES | M.TIMING_FAMILIES
        mine = {k for k in every if k.partition(":")[0] not in skip}
    else:
        return []
    return sorted(mark(k) for k in mine - keys)


def _state(read: dict) -> str:
    if not read.get("ok"):
        return UNREAD
    if read.get("partial"):
        return PARTIAL
    return STALE if read.get("stale") else READ


def _why(text) -> str:
    return _ABS_RX.sub(lambda m: m.group(1), str(text or ""))[:WHY_MAX]


def observe(reads: dict, raw: dict, now: datetime, sha: str | None) -> dict:
    """This render's line from one `_maintain.read_sources` result. An unread
    source keeps no keys: it listed nothing because it was not read. A hygiene
    ledger that ends before today is stale here, though `batch maintain` takes
    one up to 48 hours old: yesterday's scan is not today's observation."""
    M = _maintain()
    every = M.carried_keys(raw, reads)
    today = now.astimezone(timezone.utc).strftime("%Y-%m-%d")
    scanned = ((reads.get("hygiene") or {}).get("data") or {}).get("date")
    sources = {}
    for source, read in reads.items():
        read = read or {}
        state, why = _state(read), read.get("why")
        if state == READ and source.partition(":")[0] == "hygiene" and scanned != today:
            state, why = STALE, f"the latest scan is from {scanned}"
        age = read.get("age_hours")
        usable = state != UNREAD
        keys = {f.key for f in raw.get(source) or [] if f.key} if usable else set()
        sources[source] = {
            "state": state, "why": _why(why),
            "keys": sorted(keys),
            "basis": _basis(M, source, read) if usable else None,
            "scope": _scope(M, source, read) if usable else {"repos": None, "unknown": []},
            "carried": _carried(M, source, keys, every) if state == READ else [],
            "observed_at": _utc(now),
            "source_at": (_utc(now - timedelta(hours=age))
                          if isinstance(age, (int, float)) and usable else None),
            "sha": sha, "origin": "render"}
    return {"schema": SCHEMA, "date": today, "sources": sources}


# --- what an observation can say ---------------------------------------------------

def usable(obs: dict | None) -> bool:
    return bool(obs) and obs.get("state") == READ


def key_repo(key: str) -> str:
    """The repo a noise or timing key names, the two sources with a scope."""
    parts = str(key).split(":")
    at = 1 if parts[0] == "noise" else 2
    return parts[at] if len(parts) > at else ""


def knows(obs: dict | None, key: str) -> bool:
    """Whether `obs` not listing `key` means the source did not report it.
    Never so where the coverage was not recorded."""
    if not usable(obs) or obs.get("basis") is None:
        return False
    scope, repo = obs.get("scope") or {}, key_repo(key)
    if scope.get("repos") is not None and repo not in scope["repos"]:
        return False
    return not any(gap["repo"] in ("*", repo) and key.startswith(tuple(gap["prefixes"]))
                   for gap in scope.get("unknown") or [])


def _blind(obs: dict) -> set:
    """What `obs` cannot speak for, as comparable (repo, prefix) pairs: every
    repo where the coverage was not recorded."""
    if obs.get("basis") is None:
        return {("*", "")}
    return {(g["repo"], p) for g in (obs.get("scope") or {}).get("unknown") or []
            for p in g["prefixes"]}


def cause_of(key: str) -> str:
    """The cause a raw key belongs to, under `CAUSE_VERSION`. Version 1 joins
    only what is certainly one message: the same noise text reported by several
    repos. Every other key is its own cause."""
    kind, _sep, rest = str(key).partition(":")
    if kind == "noise" and ":" in rest:
        return "noise:*:" + rest.partition(":")[2]
    return str(key)


# --- the file --------------------------------------------------------------------

def _valid_evidence(kept) -> bool:
    return (isinstance(kept, dict) and isinstance(kept.get("merges", {}), dict)
            and all(isinstance(m, dict) for m in kept.get("merges", {}).values())
            and isinstance(kept.get("runs", []), list)
            and all(isinstance(r, dict) and all(isinstance(r.get(f), str) for f in (
                "key", "fix", "result", "at")) for r in kept.get("runs", [])))


def _valid(line) -> bool:
    if not (isinstance(line, dict) and line.get("schema") == SCHEMA
            and _DATE_RX.match(str(line.get("date") or ""))
            and isinstance(line.get("sources"), dict)
            and _valid_evidence(line.get("evidence", {}))):
        return False
    return all(isinstance(o, dict) and o.get("state") in STATES
               and isinstance(o.get("keys"), list) and isinstance(o.get("scope"), dict)
               for o in line["sources"].values())


def read_history(path: Path) -> list[dict]:
    """Every day, oldest first. Always strict: a malformed line, a repeated day
    or a schema this code does not know raises, since skipping one would read
    as a day on which nothing was looked at."""
    path = Path(path)
    if not path.is_file():
        raise HistoryError(f"{path.name} is missing")
    lines = []
    for n, text in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not text.strip():
            continue
        try:
            line = json.loads(text)
        except json.JSONDecodeError:
            line = None
        if not _valid(line):
            raise HistoryError(f"{path.name} line {n} is not a schema {SCHEMA} day")
        lines.append(line)
    dates = [e["date"] for e in lines]
    if dates != sorted(set(dates)):
        raise HistoryError(f"{path.name} has repeated or out-of-order days")
    return lines


def merge_source(old: dict | None, new: dict) -> dict:
    """One source's observation of a day after a re-run. The newer one wins,
    unless it is older in fact, or knows less: not read whole where the first
    was, blind to a repo the first one covered, or without recorded coverage.
    One with recorded coverage always replaces one without."""
    if not old:
        return new
    if usable(old):
        if usable(new) and old.get("basis") is None and new.get("basis") is not None:
            return new
        if not usable(new) or str(new.get("observed_at")) < str(old.get("observed_at")):
            return old
        was, now = (old["scope"].get("repos"), new["scope"].get("repos"))
        if set(was or []) - set(now or []) or _blind(new) - _blind(old):
            return old
    elif not usable(new) and (
            (old["state"] != UNREAD and new["state"] == UNREAD)
            or str(new.get("observed_at")) < str(old.get("observed_at"))):
        return old
    return new


def record(path: Path, line: dict) -> list[dict]:
    """Add `line` to the history at `path`. Raises, writing nothing, when the
    file is unsound or `line` is for a day before the latest."""
    lines = read_history(path)
    if lines and line["date"] < lines[-1]["date"]:
        raise HistoryError(f"refusing to change {line['date']}: the history already "
                           f"reaches {lines[-1]['date']}")
    sources = dict(line["sources"])
    if lines and lines[-1]["date"] == line["date"]:
        last = lines.pop()
        sources = {s: merge_source(last["sources"].get(s), sources[s]) if s in sources
                   else last["sources"][s] for s in {**last["sources"], **sources}}
        if last.get("evidence"):
            line = dict(line, evidence=last["evidence"])
    lines.append(dict(line, sources=sources))
    ledger.write_ledger(path, lines)
    return lines


def add_evidence(path: Path, new: dict, now: datetime) -> bool:
    """Add merges and runs to today's line. False, writing nothing, when there
    is nothing new or today has no line: they are then looked up again."""
    lines = read_history(path)
    if (not any(new.values()) or not lines
            or lines[-1]["date"] != now.astimezone(timezone.utc).strftime("%Y-%m-%d")):
        return False
    kept = lines[-1].get("evidence") or {}
    runs = kept.get("runs") or []
    lines[-1]["evidence"] = {"merges": {**(kept.get("merges") or {}), **new["merges"]},
                             "runs": runs + [r for r in new["runs"] if r not in runs]}
    if not _valid(lines[-1]):
        raise HistoryError("refusing to write evidence that could not be read back")
    ledger.write_ledger(path, lines)
    return True


# --- seed: the days that already have evidence ---------------------------------------

def _seeded(state, why, keys, basis, at, sha, origin) -> dict:
    return {"state": state, "why": _why(why), "keys": sorted(set(keys)), "basis": basis,
            "scope": {"repos": None, "unknown": []}, "carried": [], "observed_at": at,
            "source_at": None, "sha": sha, "origin": origin}


def from_hygiene(days: list[dict]) -> list[dict]:
    """The hygiene ledger's days. A day it lacks stays absent, and one from
    before `SEED_SINCE` keeps its keys without a basis."""
    M, out = _maintain(), []
    for day in days:
        sources = {}
        for mode in M.hygiene_modes(day):
            keys = (day.get("findings") or {}).get(mode)
            gap = M.mode_gaps(day, mode) or ("" if isinstance(keys, list) else "no keys kept")
            basis = ({"rules": 1} if day["date"] >= SEED_SINCE.get(mode, SEED_SINCE_DEFAULT)
                     else None)
            sources[M.hygiene_source(mode)] = _seeded(
                PARTIAL if gap else READ, gap, keys or [], basis,
                day["date"], day.get("sha"), "hygiene-ledger")
        if sources:
            out.append({"schema": SCHEMA, "date": day["date"], "sources": sources})
    return out


def from_snapshots(mind: Path) -> list[dict]:
    """The Mind's `board_before`/`board_after` shift snapshots. They kept each
    source's keys and flags but not its coverage, so `basis` is null."""
    out = {}
    for path in sorted(Path(mind).glob("batches/*.maintain/board_*.json")):
        try:
            snap = json.loads(path.read_text(encoding="utf-8"))
            at = str(snap["ts"])
            reads = [(str(s), _state(r), _why(r.get("why")), [str(k) for k in r.get("keys") or []])
                     for s, r in snap["sources"].items()]
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            print(f"::warning::{HISTORY_NAME}: skipped unreadable {path.name}", file=sys.stderr)
            continue
        if not _DATE_RX.match(at[:10]):
            continue
        day = out.setdefault(at[:10], {"schema": SCHEMA, "date": at[:10], "sources": {}})
        for source, state, why, keys in reads:
            new = _seeded(state, why, keys if state != UNREAD else [], None, at, None,
                          "shift-snapshot")
            day["sources"][source] = merge_source(day["sources"].get(source), new)
    return [out[d] for d in sorted(out)]


def seed(hygiene: Path | None, mind: Path | None, today: str = "") -> list[dict]:
    """The first history: the ledger's days, with a snapshot filling only the
    sources a day does not have. A day after `today` is left out: it would
    block every real day before it."""
    days = {}
    for line in from_hygiene(ledger.read_ledger(hygiene, strict=True) if hygiene else []):
        days[line["date"]] = line
    for line in from_snapshots(mind) if mind else []:
        day = days.setdefault(line["date"], dict(line, sources={}))
        day["sources"] = {**line["sources"], **day["sources"]}
    today = today or datetime.now(timezone.utc).strftime("%Y-%m-%d")
    return [days[d] for d in sorted(days) if d <= today]


# --- fetch and publish -------------------------------------------------------------

def _published_days(url: str, opener) -> int:
    """How many days the live board.json says the history has. No board, or a
    board from before the history, is 0."""
    try:
        board = json.loads(ledger._get(ledger.sibling_url(url, ledger.BOARD_NAME), opener))
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return 0
        raise
    except json.JSONDecodeError as error:
        raise HistoryError(f"live {ledger.BOARD_NAME} is not JSON ({error})") from error
    entry = board.get(BOARD_KEY) if isinstance(board, dict) else None
    if entry is None:
        return 0
    days = entry.get("days") if isinstance(entry, dict) else None
    if not isinstance(days, int) or isinstance(days, bool):
        raise HistoryError(f"live {ledger.BOARD_NAME} has an unreadable {BOARD_KEY}")
    return days


def _marker(path: Path) -> Path:
    return Path(str(path) + ledger.MARKER_SUFFIX)


def fetch(url: str, out: Path, opener=urllib.request.urlopen, reset: bool = False,
          hygiene: Path | None = None, mind: Path | None = None) -> str:
    """Fetch the published history to `out`, with a marker holding each fetched
    day's digest. Returns "fetched", "seeded" (a true first publish: the
    history is 404 and the live board.json never counted one) or "reset".
    Anything else raises and leaves no history or marker behind."""
    out = Path(out)
    out.unlink(missing_ok=True)
    _marker(out).unlink(missing_ok=True)
    body, outcome, published = b"", "reset", 0
    if not reset:
        published = _published_days(url, opener)
        try:
            body, outcome = ledger._get(url, opener), "fetched"
        except urllib.error.HTTPError as error:
            if error.code != 404:
                raise
            if published:
                raise HistoryError(f"{HISTORY_NAME} is 404 but the live board counted "
                                   f"{published} day(s): it was lost, not new. Re-run with "
                                   "--reset to start over") from error
            outcome = "seeded"
    try:
        if outcome == "fetched":
            out.write_bytes(body)
        else:
            ledger.write_ledger(out, seed(hygiene, mind))
        lines = read_history(out)
        if len(lines) < published:
            raise HistoryError(f"fetched {len(lines)} day(s) but the live board counted "
                               f"{published}: the history is truncated")
    except (OSError, ValueError, ledger.LedgerError):
        out.unlink(missing_ok=True)
        raise
    _marker(out).write_text(json.dumps(
        {"outcome": outcome, "days": {e["date"]: _digest(e) for e in lines}}) + "\n",
        encoding="utf-8")
    return outcome


def check_publish(path: Path) -> int:
    """The day count of a history fit to publish. Raises unless `fetch` wrote
    it here, every fetched day is still in it, and only the latest day of all
    differs from what was fetched."""
    path = Path(path)
    if not path.is_file() or not _marker(path).is_file():
        raise HistoryError(f"{path.name} or its marker is missing: run "
                           "`_homeostasis_history.py fetch` before publishing")
    lines = read_history(path)
    try:
        fetched = dict(json.loads(_marker(path).read_text(encoding="utf-8"))["days"])
    except (ValueError, KeyError, TypeError) as error:
        raise HistoryError(f"unreadable fetch marker ({error})") from error
    now = {e["date"]: _digest(e) for e in lines}
    lost = sorted(set(fetched) - set(now))
    if lost:
        raise HistoryError(f"{len(lost)} fetched day(s) are missing, first {lost[0]}")
    latest = lines[-1]["date"] if lines else ""
    changed = sorted(d for d in fetched if fetched[d] != now[d] and d != latest)
    if changed:
        raise HistoryError(f"past day {changed[0]} was altered; refusing to publish")
    return len(lines)


# --- results, each citing its observations ---------------------------------------------

def _obs(line: dict, source: str) -> dict | None:
    return (line.get("sources") or {}).get(source)


def _cite(lines: list[dict], sources) -> list[dict]:
    return [{"date": e["date"], "source": s, "digest": _digest(_obs(e, s))}
            for e in lines for s in sorted(sources) if _obs(e, s)]


def _day(lines: list[dict], date: str) -> dict:
    return next((e for e in lines if e["date"] == date),
                {"schema": SCHEMA, "date": date, "sources": {}})


def _gap(obs: dict | None) -> str:
    if obs is None:
        return "not recorded"
    if not usable(obs):
        return obs["state"] + (f" ({obs['why']})" if obs.get("why") else "")
    return ""


def listed(lines: list[dict], *, source: str, date: str) -> dict:
    """How many findings `source` listed on `date`. Null when it was not read
    whole; `at_least` when it could not speak for every repo."""
    obs = _obs(_day(lines, date), source)
    gap = _gap(obs)
    if gap:
        return {"value": None, "at_least": False, "why": gap}
    return {"value": len(obs["keys"]), "at_least": bool(_blind(obs)), "why": ""}


def causes(lines: list[dict], *, sources, date: str) -> dict:
    """How many distinct causes `sources` listed on `date`. A source not read
    whole makes the total unknown: `value` is null and `not_read` names it."""
    line = _day(lines, date)
    not_read = {s: _gap(_obs(line, s)) for s in sources if _gap(_obs(line, s))}
    good = [s for s in sources if s not in not_read]
    count = len({cause_of(k) for s in good for k in _obs(line, s)["keys"]})
    return {"value": None if not_read else count, "cause_version": CAUSE_VERSION,
            "at_least": any(_blind(_obs(line, s)) for s in good), "not_read": not_read}


def compare(lines: list[dict], *, source: str, start: str, end: str) -> dict:
    """What changed in one source between two days. Not `comparable` when
    either day was not read whole or their bases differ. Then `appeared` and
    `gone` are null, never empty.

    `gone` is keys no longer reported, not keys fixed. `carried` is keys on one
    day's list for which the board had an unsettled row on the other day.
    `unknown` is keys one of the two days cannot speak for."""
    a, b = _obs(_day(lines, start), source), _obs(_day(lines, end), source)
    why = ""
    for date, obs in ((start, a), (end, b)):
        if not why and _gap(obs):
            why = f"{date}: {_gap(obs)}"
    if not why and (a.get("basis") is None or b.get("basis") is None):
        why = "coverage was not recorded"
    if not why and a["basis"] != b["basis"]:
        keys = {k for k in {**a["basis"], **b["basis"]}
                if a["basis"].get(k) != b["basis"].get(k)}
        why = "coverage changed: " + ", ".join(sorted(keys))
    if why:
        return {"comparable": False, "why": why, "appeared": None, "gone": None,
                "carried": None, "unknown": None, "net": None}
    was, now = set(a["keys"]), set(b["keys"])
    appeared = sorted(k for k in now - was if _absent(a, k))
    gone = sorted(k for k in was - now if _absent(b, k))
    unknown = sorted(k for k in was ^ now if not knows(a if k in now else b, k))
    return {"comparable": True, "why": "", "appeared": appeared, "gone": gone,
            "carried": sorted((was ^ now) - set(appeared) - set(gone) - set(unknown)),
            "unknown": unknown, "net": len(appeared) - len(gone)}


def _absent(obs: dict | None, key: str) -> bool:
    """Whether `obs` proves its source did not have `key`: it could have listed
    it, did not, and the board keeps no unsettled row for it."""
    return bool(obs) and knows(obs, key) and key not in obs["keys"] \
        and mark(key) not in (obs.get("carried") or [])


def spans(lines: list[dict], *, source: str) -> dict:
    """Each key's runs on `source`'s list: {key: [{first, last, absent_on}]}.
    A run continues until a day that proves the key absent (`_absent`) under the
    basis it was listed on before, or is listed on again. `absent_on` is the last
    day that proved it absent before the run, on the run's own basis, or "" when
    none did, or when a day inside the run proved it absent on another basis."""
    days = [(e["date"], _obs(e, source)) for e in lines]
    days = [(d, o) for d, o in days if o and o["state"] != UNREAD]
    out: dict = {}
    seen: dict = {}  # key: (index of its last listing, that run's basis)
    for n, (date, obs) in enumerate(days):
        for key in obs["keys"]:
            runs = out.setdefault(key, [])
            at, basis = seen.get(key, (-1, None))
            proofs = [(d, o["basis"]) for d, o in days[at + 1:n] if _absent(o, key)]
            same = [d for d, b in proofs if b == obs["basis"]]
            if runs and not same and not any(b == basis for _d, b in proofs):
                runs[-1]["last"] = date
                if proofs:
                    runs[-1]["absent_on"] = ""
            else:
                runs.append({"first": date, "last": date, "absent_on": same[-1] if same else ""})
            seen[key] = (n, obs["basis"] if obs["basis"] is not None else basis)
    return out


def ages(lines: list[dict], *, source: str, date: str) -> dict:
    """The age in days, on `date`, of each finding `source` listed that day.
    `days` counts from the first day of its present run. `at_least` marks a
    minimum: the day before that did not prove it absent, so it may be older, up
    to `at_most` (null: no earlier day proved it absent). `over_30` names those
    over `OVER_DAYS` days."""
    obs = _obs(_day(lines, date), source)
    gap = _gap(obs)
    if gap:
        return {"value": None, "oldest": None, "over_30": None, "why": gap}
    runs = spans([e for e in lines if e["date"] <= date], source=source)

    def since(day):
        return (datetime.strptime(date, "%Y-%m-%d") - datetime.strptime(day, "%Y-%m-%d")).days
    value = {}
    for key in obs["keys"]:
        run = runs[key][-1]
        days, absent = since(run["first"]), run["absent_on"]
        value[key] = {"days": days, "at_least": not absent or since(absent) - days > 1,
                      "at_most": since(absent) - 1 if absent else None}
    return {"value": value, "oldest": max((v["days"] for v in value.values()), default=None),
            "over_30": sorted(k for k, v in value.items() if v["days"] > OVER_DAYS), "why": ""}


def reappeared(lines: list[dict], *, source: str) -> dict:
    """The keys `source` listed again after a day that proved them unlisted."""
    return {"value": sorted(k for k, r in spans(lines, source=source).items() if len(r) > 1)}


#: The calculations a metric in the dictionary may name.
CALCULATIONS = {"listed": listed, "causes": causes, "compare": compare, "ages": ages,
                "reappeared": reappeared}


def evaluate(lines: list[dict], calculation: str, **params) -> dict:
    """A calculation's result with the observations it rests on. The latest
    day can still change until it ends, and so can a result that cites it."""
    sources = params["sources"] if "sources" in params else [params["source"]]
    if calculation == "compare":
        used = [e for e in lines if e["date"] in (params["start"], params["end"])]
    elif calculation in ("listed", "causes"):
        used = [e for e in lines if e["date"] == params["date"]]
    else:
        used = [e for e in lines if e["date"] <= params.get("date", "9999")]
    return {"calculation": calculation, "params": params,
            "result": CALCULATIONS[calculation](used, **params), "cites": _cite(used, sources)}


def rebuild(outcome: dict, lines: list[dict]) -> dict:
    """`outcome` recomputed from the observations it cites and no others.
    Raises when one is missing, was altered, or gives a different result."""
    by_date: dict = {}
    for cite in outcome["cites"]:
        obs = _obs(_day(lines, cite["date"]), cite["source"])
        if obs is None or _digest(obs) != cite["digest"]:
            raise HistoryError(f"{cite['source']} on {cite['date']} is not the "
                               "observation this result cites")
        by_date.setdefault(cite["date"], {})[cite["source"]] = obs
    cited = [{"schema": SCHEMA, "date": d, "sources": by_date[d]} for d in sorted(by_date)]
    again = evaluate(cited, outcome["calculation"], **outcome["params"])
    if again["result"] != outcome["result"]:
        raise HistoryError("the cited observations do not give this result")
    return again


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    f = sub.add_parser("fetch", help="fetch the published history (fails closed)")
    f.add_argument("--url", required=True)
    f.add_argument("--out", type=Path, required=True)
    f.add_argument("--seed-hygiene", type=Path, help="the hygiene ledger, for a first publish")
    f.add_argument("--seed-mind", type=Path, help="a Mind checkout, for a first publish")
    f.add_argument("--reset", action="store_true",
                   help="discard the live history and seed a new one, on purpose")
    args = parser.parse_args(argv)
    try:
        outcome = fetch(args.url, args.out, reset=args.reset, hygiene=args.seed_hygiene,
                        mind=args.seed_mind)
    except (urllib.error.URLError, OSError, ValueError, ledger.LedgerError) as error:
        print(f"::error::Homeostasis history fetch failed ({error}); refusing to publish "
              "a board that would replace the live history", file=sys.stderr)
        return 1
    print(f"Homeostasis history: {outcome} ({len(read_history(args.out))} day(s))")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
