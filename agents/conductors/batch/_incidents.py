"""Heart incidents: the durable record, identity and lifecycle (heart-recovery phase 3).

An incident is one failure Heart reported RED for, kept across shifts in
`PyAutoMind/batches/incidents/incidents.jsonl` (a readable `incidents.md` beside
it). This module works out which failure a reading shows, matches it to the
record, moves incidents through their stages, and returns Mind-writer ops. It
reads no network, starts no process and never reads the clock: callers pass
`now` and the reading. Nothing calls it in a live shift yet (phase 5), and it
writes nothing itself.

An incident is never an acknowledgement: it grants nothing, changes no gate,
and no string it stores can be read as a `heart-ack` line (`_clean`).

A READING is Heart's published document (`reasons_detail`, `unobserved`,
`pending`), plus, when someone fetched them, the failing run's `failures` and
`runs`. A document without `reasons_detail` falls back to `_green.classify`;
such a reading can open or observe an incident but never clears anything.

IDENTITY. Each failure has a key, `<check>|<signature>`:

- the check is `<project>:<script>`, or `<project>:<check>`, or Heart's reason
  id where that is all there is. A check of one machine's checkout ends in
  `@<vantage>`: the same words from another machine are another failure;
- the signature is a hash of the exception type and message after `normalise`,
  which removes what changes between runs of one failure (versions, numbers,
  times, durations, hashes, addresses, directories, line numbers) and keeps
  names and words. Only the first `SIGNATURE_WORDS` words count, because
  reports cut long messages at a length that depends on what was removed;
- an error that says nothing (`exit status 1`) has the signature `?`, and a
  timeout `?timeout`. That identifies the check, not the failure, so it never
  joins two checks. A `?` matches an open incident on the same check only.

GROUPING (`_tokens`). Failures of one run and one project family start as one
incident when they share a message signature, a library call stack, or are all
numeric assertions (a pinned number moved). The last is a weak clue: it applies
only when an incident is opened, never to add to one that exists. Later phases
may merge or split; each failure keeps its own key, so nothing is lost.
"""

from __future__ import annotations

import argparse
import copy
import datetime as _dt
import hashlib
import json
import re
import sys
from pathlib import Path

import _green

SCHEMA = 1
DIR = "batches/incidents"
JSONL, PAGE = f"{DIR}/incidents.jsonl", f"{DIR}/incidents.md"
KEY = "incident"
FEED, LAPTOP = "published feed", "laptop"
OWNER = "homeostasis"
RECUR_DAYS, RECUR_SOON_DAYS = 30, 7
SIGNATURE_WORDS = 25
UNKNOWN, UNKNOWN_TIMEOUT = "?", "?timeout"

#: Which stage may follow which. `verified` is reached from one place only, and
#: `move` also asks for the evidence (`missing_evidence`). A failure can be found
#: with its repair already under way, so `pr-open` needs no known cause.
STAGES = {
    "detected": ("diagnosing", "pr-open", "awaiting-validation", "blocked"),
    "diagnosing": ("cause-known", "awaiting-human", "pr-open", "awaiting-validation",
                   "blocked"),
    "cause-known": ("diagnosing", "awaiting-human", "repairing", "pr-open",
                    "awaiting-validation", "blocked"),
    "awaiting-human": ("diagnosing", "cause-known", "repairing", "pr-open",
                       "awaiting-validation", "blocked"),
    "repairing": ("diagnosing", "awaiting-human", "pr-open", "awaiting-validation",
                  "blocked"),
    "pr-open": ("diagnosing", "awaiting-human", "repairing", "awaiting-validation",
                "blocked"),
    "awaiting-validation": ("diagnosing", "awaiting-human", "repairing", "pr-open",
                            "verified", "blocked"),
    "blocked": ("diagnosing", "cause-known", "awaiting-human", "repairing", "pr-open",
                "awaiting-validation"),
    "verified": (),
}
#: What a stage cannot be entered without.
NEEDS = {"cause-known": "cause", "awaiting-human": "question", "pr-open": "fixes",
         "blocked": "blocked_on"}
#: The fields `move` may set. Everything else is this module's own.
SETTABLE = ("cause", "question", "fixes", "blocked_on", "owner", "tasks", "issues", "actions")
NEXT_STEP = {
    "detected": "diagnose it", "diagnosing": "establish the cause",
    "cause-known": "start the repair", "awaiting-human": "your answer",
    "repairing": "open the PR", "pr-open": "merge the PR",
    "awaiting-validation": "a newer passing run", "verified": "none", "blocked": "unblock it"}
#: `_green` rules whose one sentence stands for any number of failures. A rule
#: that matched nothing is treated the same way.
AGGREGATE_RULES = {"ci-red", "ci-red-workflow", "ci-red-legacy", "workspace-script",
                   "release-validation", "install-verification", "unmatched"}


class IncidentError(ValueError):
    """A move the stage table or the evidence does not allow."""


# --- small helpers --------------------------------------------------------------

def _hash(*parts) -> str:
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()[:8]


def _time(value) -> _dt.datetime | None:
    if isinstance(value, _dt.datetime):
        t = value
    else:
        try:
            t = _dt.datetime.fromisoformat(re.sub(r"[zZ]$", "+00:00", str(value or "")))
        except ValueError:
            return None
    return t.replace(tzinfo=_dt.timezone.utc) if t.tzinfo is None else t.astimezone(
        _dt.timezone.utc)


def _stamp(value) -> str:
    """One spelling for every time, so stamps compare as text."""
    t = _time(value)
    return t.strftime("%Y-%m-%dT%H:%M:%SZ") if t else ""


def _clean(node):
    """`node` with nothing in it readable as a `heart-ack:` line."""
    if isinstance(node, str):
        return re.sub(r"(?i)heart[-_]ack", "heart ack", node)
    if isinstance(node, dict):
        return {_clean(k): _clean(v) for k, v in node.items()}
    if isinstance(node, (list, tuple)):
        return [_clean(v) for v in node]
    return node


def _dicts(node) -> list[dict]:
    return [x for x in node if isinstance(x, dict)] if isinstance(node, list) else []


def _strings(node) -> list[str]:
    return [x for x in node if isinstance(x, str)] if isinstance(node, list) else []


def _add(items: list, new) -> list:
    """`items` plus what `new` adds, first-seen order kept."""
    return items + [x for x in dict.fromkeys(new) if x and x not in items]


# --- the error signature ----------------------------------------------------------

_COMMAND = re.compile(r"(?i)\bcommand .*?(?=returned non-zero|died with|timed out|failed|$)")
_ABS_PATH = re.compile(r"(?<![\w.:/])(?:[A-Za-z]:)?[/\\](?:[\w.+@%~-]+[/\\])+([\w.+@%~-]*)")
_REL_PATH = re.compile(r"(?<![\w./])(?:[\w.+@-]+/)+([\w.+@-]+\.[A-Za-z]\w*)")
_KEPT_NUMBER = re.compile(r"(?i)(?:http(?: error| status)?|errno|signal|status code)\W{0,2}$")
_NUMBER = re.compile(r"(?<![\w.])[-+]?v?\d+(?:\.\d+)*(?:[eE][-+]?\d+)?"
                     r"(?:\.?(?:dev|rc|post|a|b)\d+)*%?(?!\w)")
_SUBS = [(re.compile(rx), to) for rx, to in (
    (r"\x1b\[[0-9;]*[A-Za-z]", ""),
    (r"\bhttps?://\S+", "<url>"),
    (r"\b\d{4}-\d\d-\d\d(?:[T ]\d\d:\d\d(?::\d\d(?:\.\d+)?)?(?:Z|[-+]\d\d:?\d\d)?)?", "<time>"),
    (r"\b\d{1,2}:\d\d:\d\d(?:\.\d+)?\b", "<time>"),
    (r"\b0x[0-9a-fA-F]+\b", "<id>"),
    (r"\b[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\b", "<id>"),
    (r"\b(?=[0-9a-f]*\d)(?=[0-9a-f]*[a-f])[0-9a-f]{7,64}\b", "<id>"),
    (r"\b\d+(?:\.\d+)?\s?(?:ms|s|secs?|seconds?|mins?|minutes?|hours?|it/s|[KMG]i?B)\b", "#"),
)]
_EXCEPTION = re.compile(r"\b(?:[A-Za-z_]\w*\.)*([A-Z]\w*(?:Error|Exception|Interrupt|Exit|"
                        r"Expired|Warning)|Exception)\s*(?::\s*|$)(.*)")
_FRAME = re.compile(r'File "([^"]+)", line \d+,? in (\S+)')
#: Words that say something went wrong without saying what.
_EMPTY_WORDS = frozenset(
    "a after an and assert assertion build cancelled cap code command completed died error "
    "exception exit exited failed failing failure false in is it job jobs killed no non none "
    "not of on or process python returned script status step success test tests the time timed "
    "timeout to true unittest unknown was were with workflow zero id url".split())


def _basename(m: re.Match) -> str:
    """A path without its directory; a temporary name goes too."""
    name = m.group(1)
    return "<path>" if not re.search(r"\.[A-Za-z]\w*$", name) or re.match(
        r"(?i)tmp", name) else re.sub(r"\d{4,}", "#", name)


def normalise(text: str) -> str:
    """`text` without what differs between two runs of one failure. Names,
    words, and HTTP, errno and signal numbers stay: they tell failures apart."""
    text = " ".join(str(text or "").split())
    text = _COMMAND.sub("", text)
    for rx, to in _SUBS[:2]:  # colour codes and URLs, before anything reads a "/"
        text = rx.sub(to, text)
    text = _REL_PATH.sub(_basename, _ABS_PATH.sub(_basename, text))
    for rx, to in _SUBS[2:]:
        text = rx.sub(to, text)
    text = _NUMBER.sub(lambda m: m.group(0) if _KEPT_NUMBER.search(text[:m.start()]) else "#",
                       text)
    return re.sub(r"#(?:[\s,]+#)+", "#", text).strip()


def _informative(message: str) -> bool:
    bare = re.sub(r"[\w-]+\.py\b|<\w+>", " ", message)
    return any(w.lower() not in _EMPTY_WORDS for w in re.findall(r"[A-Za-z]{2,}", bare))


def signature(error: str) -> str:
    """The normalised `Type: message` of one error, or "" when it does not say
    what went wrong (nothing but an exit code, a timeout, a bare assertion)."""
    text = " ".join(str(error or "").split())
    m = _EXCEPTION.search(text)
    kind, message = (m.group(1), m.group(2)) if m else ("", text)
    message = " ".join(normalise(message).split()[:SIGNATURE_WORDS])
    if not _informative(message):
        return ""
    return f"{kind}: {message}" if kind else message


def _stack(tail: list[str], script: str) -> list[str]:
    """The last library frames as `file:function`, the failing script's own and
    the interpreter's left out; [] when too few to mean anything."""
    out = []
    for line in tail:
        m = _FRAME.search(line)
        if m and not m.group(1).startswith("<") and not (
                script and m.group(1).replace("\\", "/").endswith(script)):
            path = re.sub(r"^.*(?:site-packages|python\d(?:\.\d+)?)/", "",
                          m.group(1).replace("\\", "/"))
            out.append(f"{path}:{m.group(2)}")
    return out[-4:] if len(out) >= 3 else []


def _from_traceback(tail: list[str]) -> str:
    for line in reversed(tail):
        m = _EXCEPTION.match(re.sub(r"^E\s+", "", line.strip()))
        if m and not m.group(1).endswith("Warning") and signature(m.group(0)):
            return m.group(0)
    return ""


def _is_numeric(sig: str, error: str) -> bool:
    """An assertion that quotes a measured number: a value moved from its pin."""
    text = error
    for rx, to in _SUBS:
        text = rx.sub(to, text)
    return sig.startswith("AssertionError: ") and bool(
        re.search(r"(?<![\w.])[-+]?\d+\.\d+(?![\w.])", text))


def _family(project: str) -> str:
    """A workspace and its test workspace are one family."""
    return re.sub(r"(?:_workspace)?(?:_test)?$", "", project)


# --- reading ----------------------------------------------------------------------

def _run_id(url) -> str:
    m = re.search(r"/runs/(\d+)", str(url or ""))
    return m.group(1) if m else ""


def _runs(items) -> dict[str, dict]:
    """Run id → the fields used here. Two attempts of one run share an id; the
    newest is kept."""
    out: dict[str, dict] = {}
    for r in _dicts(items):
        rid = str(r.get("run_id") or _run_id(r.get("url")))
        row = {"run": rid, "url": str(r.get("url") or ""), "repo": str(r.get("repo") or ""),
               "workflow": str(r.get("workflow") or ""),
               "conclusion": str(r.get("conclusion") or ""),
               "created_at": _stamp(r.get("created_at")),
               "completed_at": _stamp(r.get("completed_at")),
               "contains_fixes": r.get("contains_fixes") is True,
               "passed": _strings(r.get("passed"))}
        if rid and row["created_at"] >= out.get(rid, row)["created_at"]:
            out[rid] = row
    return out


def _evidence(ids: list[str], runs: dict) -> list[str]:
    """The runs by id and start: a second attempt of a run is new evidence."""
    return [f"{r}@{runs[r]['created_at']}" if r in runs else r for r in ids]


def _flow(row: dict) -> str:
    return f"{row.get('repo')}/{row.get('workflow')}" if row.get("workflow") else ""


def _script(path) -> str:
    p = str(path or "").replace("\\", "/")
    if p.startswith("/") and "/scripts/" in p:
        p = "scripts/" + p.split("/scripts/", 1)[1]
    return re.sub(r"^/home/runner/work/[^/]+/[^/]+/", "", p).removeprefix("./")


def _vantage(value) -> str:
    """Where a verdict was read. A caller on another machine names it."""
    text = str((value.get("source") if isinstance(value, dict) else value) or "")
    text = text.strip().lower()
    if text in ("", "published feed", "cloud snapshot"):
        return FEED
    return LAPTOP if text.startswith("local ") or text == LAPTOP else text


def _reasons(doc: dict, vantage: str) -> list[dict]:
    """The RED reasons, each with its check name and what it says of its run."""
    if isinstance(doc.get("reasons_detail"), list):
        raw = [r for r in _dicts(doc["reasons_detail"]) if r.get("severity") == "red"]
    elif "verdict" in doc or "items" in doc:
        # In state.json a red item under a verdict that is not red is monitoring.
        heart = _green.from_doc(doc)
        raw = [r for r in heart["reasons"] if r["severity"] == "red"
               and heart["status"] == "red"]
    else:
        rows = doc.get("reasons")
        raw = [{"text": t} for t in _strings(rows)] + [
            r for r in _dicts(rows) if r.get("severity") == "red"]
    out = []
    for r in raw:
        text, rid = str(r.get("text") or ""), str(r.get("id") or "")
        f = _green.classify({"severity": "red", "text": text, "repo": str(r.get("repo") or ""),
                             "heart_key": str(r.get("key") or r.get("heart_key") or "")})[0]
        if f["rule"] == "roll-up" or not (text or rid):
            continue
        local = f["cls"] == "local-checkout"
        check = rid or f["key"] or f"{f['rule']}:{_green._slugify(normalise(text))}"
        out.append({"id": rid, "check": check + (f"@{vantage}" if local else ""),
                    "key": str(r.get("key") or ""), "text": text, "cls": f["cls"],
                    "aggregate": f["rule"] in AGGREGATE_RULES, "local": local,
                    "repo": f["repo"], "workflow": str(r.get("workflow") or ""),
                    "run": _run_id(r.get("run_url")), "url": str(r.get("run_url") or ""),
                    "wheel": str(r.get("wheel_version") or ""),
                    "evidence_ts": _stamp(r.get("evidence_ts")),
                    "signature": str(r.get("failure_signature") or "")})
    return out


def _explains(reason: dict, f: dict, wheels: dict[str, str]) -> bool:
    """Is this failure (part of) what that reason reports?"""
    if reason["key"] and reason["key"] == f["heart_check"]:
        return reason["repo"] in ("", f["project"])
    if not reason["aggregate"]:
        return False
    if reason["run"]:
        return reason["run"] in f["runs"]
    if not reason["id"]:
        return True  # an old feed names no run: no ground to call it another failure
    checks = reason["id"].rsplit(":", 1)[-1].split(",")
    return f["heart_check"] in checks and reason["wheel"] in (
        {"", *(wheels.get(r, "") for r in f["runs"])})


def read(doc: dict, now, vantage: str = "") -> dict:
    """One reading, ready for `observe`. `now` decides only whether it is stale."""
    doc = _clean(doc) if isinstance(doc, dict) else {}
    now = _time(now)
    # Heart's own CLI output names its profile and not the machine it ran on.
    own_cli = LAPTOP if doc.get("profile") not in (None, "release-ci") else ""
    place = _vantage(vantage or doc.get("vantage") or doc.get("source") or own_cli)
    at = _time(doc.get("observed_at") or doc.get("feed_ts") or doc.get("ts")
               or doc.get("updated"))
    age = (now - at).total_seconds() / 3600 if at else None
    status = str(doc.get("verdict") or doc.get("status") or "").lower()
    runs, reasons = _runs(doc.get("runs")), _reasons(doc, place)
    wheels = {str(r.get("run_id")): str(r.get("wheel_version") or "")
              for r in _dicts(doc.get("runs"))}
    out = {"at": _stamp(at or now), "vantage": place, "runs": runs, "reasons": reasons,
           "stale": age is None or not 0 <= age <= _green.MAX_AGE_HOURS or status == "stale",
           # Absence means something only in a feed that names what it could not judge.
           "complete": isinstance(doc.get("reasons_detail"), list)
           and isinstance(doc.get("unobserved"), list),
           "unjudged": _strings(doc.get("unobserved")) + _strings(doc.get("pending"))}
    units: dict[str, dict] = {}
    for f in _dicts(doc.get("failures")):
        u = _unit(f, out, wheels)
        if u["key"] in units:
            old = units[u["key"]]
            for name in ("runs", "evidence", "flows", "cited", "reasons", "tokens"):
                old[name] = _add(old[name], u[name])
            old["failed_at"] = max(old["failed_at"], u["failed_at"])
        else:
            units[u["key"]] = u
    told = {check for u in units.values() for check in u["reasons"]}
    for r in reasons:
        if r["check"] not in told:
            u = _reason_unit(r, out)
            units.setdefault(u["key"], u)
    return {**out, "failures": [units[k] for k in sorted(units)]}


def _unit(f: dict, reading: dict, wheels: dict) -> dict:
    """One listed failure with its key, grouping tokens and evidence."""
    project, script = str(f.get("project") or ""), _script(f.get("script"))
    error, tail = str(f.get("error") or ""), _strings(f.get("traceback_tail"))
    u = {"project": project, "heart_check": str(f.get("check") or ""),
         "runs": [str(r) for r in f.get("seen_in_runs") or []]}
    mine = [r for r in reading["reasons"] if _explains(r, u, wheels)]
    own = next((r for r in mine if r["key"] and r["key"] == u["heart_check"]), None)
    if own and not script:
        check = own["check"]
    else:
        check = f"{project}:{script or u['heart_check']}"
    restated = any(" ".join(error.split()) == " ".join(r["text"].split()) for r in mine)
    timed_out = f.get("status") == "timeout"
    sig = "" if restated or timed_out else signature(error)
    if not sig and not restated and not timed_out:
        found = _from_traceback(tail)
        error, sig = (found, signature(found)) if found else (error, "")
    if not sig and re.search(r"(?i)\btimed out\b", error):
        timed_out = True
    known = [reading["runs"][r] for r in u["runs"] if r in reading["runs"]]
    cited = {r["run"] for r in mine if r["run"]}
    local = bool(own and own["local"])
    starts = [r["created_at"] for r in known if r["created_at"]]
    if not starts and own and own["workflow"] and own["evidence_ts"]:
        starts = [own["evidence_ts"]]
    return {**u, "check": check, "signature": sig, "error": error[:300],
            "key": f"{check}|{_hash(sig) if sig else UNKNOWN_TIMEOUT if timed_out else UNKNOWN}",
            "tokens": _tokens(u, script, sig, error, tail, timed_out, own, reading["vantage"]),
            "evidence": _evidence(u["runs"], reading["runs"]) or (
                [own["evidence_ts"]] if own and own["evidence_ts"] and not local else []),
            "flows": sorted({_flow(r) for r in known} - {""}),
            "cited": sorted({_flow(r) for r in known if r["run"] in cited} - {""}),
            "failed_at": max(starts, default=reading["at"]),
            "reasons": sorted(r["check"] for r in mine), "local": local,
            "aggregate": bool(own and own["aggregate"] and not sig), "report_signature": "",
            "by": "reading" if own and not own["aggregate"] and not u["runs"] else "run"}


def _reason_unit(r: dict, reading: dict) -> dict:
    """A RED reason nobody has looked behind: Heart's id stands for the failure."""
    run = reading["runs"].get(r["run"]) or {}
    flow = _flow(run) or (f"{r['repo']}/{r['workflow']}" if r["workflow"] and r["repo"] else "")
    # Heart's `evidence_ts` is the run's start for CI reasons, which name a
    # workflow. For the others it is when a report was written, so the time of
    # the reading is the only safe upper bound.
    failed = run.get("created_at") or (r["evidence_ts"] if r["workflow"] else "")
    sig = r["signature"]
    return {"project": r["repo"], "heart_check": r["key"], "check": r["check"],
            "runs": [r["run"]] if r["run"] else [], "signature": "", "error": r["text"][:300],
            "key": f"{r['check']}|{sig[:8] or UNKNOWN}",
            "tokens": [f"local:{reading['vantage']}:{r['key'] or r['cls']}"] if r["local"] else [],
            "evidence": [] if r["local"] else _evidence([r["run"]], reading["runs"]) if r["run"]
            else [x for x in (r["wheel"] or r["evidence_ts"],) if x],
            "flows": [flow] if flow else [], "cited": [flow] if flow else [],
            "failed_at": failed or reading["at"], "reasons": [r["check"]], "local": r["local"],
            "aggregate": r["aggregate"], "report_signature": sig,
            "by": "run" if r["aggregate"] or r["run"] else "reading"}


def _tokens(u, script, sig, error, tail, timed_out, own, vantage) -> list[str]:
    """What this failure can share with another one. `weak:` tokens count only
    when an incident is opened."""
    if own and own["local"]:
        return [f"local:{vantage}:{own['key'] or own['cls']}"]
    family, out = _family(u["project"]), []
    if sig:
        out.append(f"error:{family}:{_hash(sig)}")
    kind = "timeout" if timed_out else sig.split(":", 1)[0]
    frames = _stack(tail, script)
    if frames:
        out.append(f"stack:{family}:{_hash(kind, frames)}")
    if _is_numeric(sig, error):
        out.append(f"weak:{family}:numeric")
    return out


# --- grouping and matching ----------------------------------------------------------

def group(failures: list[dict], weak: bool = True) -> list[list[dict]]:
    """Failures that start as one incident: linked by a shared token and, where
    runs are known, a shared run. Links chain."""
    parent = list(range(len(failures)))

    def top(i):
        while parent[i] != i:
            i = parent[i]
        return i

    for j, b in enumerate(failures):
        for i, a in enumerate(failures[:j]):
            shared = {t for t in set(a["tokens"]) & set(b["tokens"])
                      if weak or not t.startswith("weak:")}
            if shared and (set(a["runs"]) & set(b["runs"]) or not (a["runs"] or b["runs"])):
                parent[max(top(i), top(j))] = min(top(i), top(j))
    out: dict[int, list[dict]] = {}
    for i, f in enumerate(failures):
        out.setdefault(top(i), []).append(f)
    return list(out.values())


def is_open(rec: dict) -> bool:
    return rec["stage"] != "verified" and not rec.get("merged_into")


def _log(rec: dict, at: str, event: str, **detail) -> bool:
    """Append one history line. The same event of the same moment is one line,
    so applying a reading twice adds nothing."""
    row = {"at": at, "event": event, **{k: v for k, v in detail.items() if v not in ("", [], None)}}
    if row in rec["history"]:
        return False
    rec["history"].append(row)
    return True


def _entry(u: dict) -> dict:
    return {"check": u["check"], "signature": u["signature"], "error": u["error"],
            "project": u["project"], "state": "failing", "by": u["by"],
            "aggregate": u["aggregate"], "local": u["local"], "last_failed": "",
            "runs": [], "evidence": [], "flows": [], "cited": [], "reasons": [], "tokens": [],
            "passes": {}}


def _take(rec: dict, u: dict, reading: dict, key: str = "") -> None:
    """Record failure `u` on `rec`, under `key` when it is already held there."""
    key = key or u["key"]
    e = rec["failures"].setdefault(key, _entry(u))
    # The same run read again is not newer evidence, whatever time it is read.
    if not e["last_failed"] or not u["evidence"] or set(u["evidence"]) - set(e["evidence"]):
        e["last_failed"] = max(e["last_failed"], u["failed_at"])
    for name in ("runs", "evidence", "flows", "cited", "reasons", "tokens"):
        e[name] = _add(e[name], u[name])
    if e["state"] != "failing" and not any(
            p["created_at"] > e["last_failed"] for p in e["passes"].values()):
        e["state"] = "failing"
    for r in reading["reasons"]:
        if r["check"] in u["reasons"]:
            row = rec["reasons"].setdefault(r["check"], {
                "id": "", "text": r["text"], "repo": r["repo"], "signatures": [], "urls": []})
            row["id"] = row["id"] or r["id"]
            row["signatures"] = _add(row["signatures"], [r["signature"]])
            row["urls"] = _add(row["urls"], [r["url"]])
    rec["repos"] = sorted({*rec["repos"], u["project"]} - {""})
    rec["workflows"] = sorted({*rec["workflows"], *u["flows"]})


def _observed(rec: dict, reading: dict, units: list[dict], basis: str = "") -> None:
    rec["last_observed"] = max(rec["last_observed"], reading["at"])
    rec["vantages"] = _add(rec["vantages"], [reading["vantage"]])
    rec["unjudged"], rec["unlisted_since"] = [], ""
    if not any(h["event"] == "observed" and h["at"] == reading["at"]
               and h["vantage"] == reading["vantage"] for h in rec["history"]):
        _log(rec, reading["at"], "observed", vantage=reading["vantage"], basis=basis,
             runs=sorted({r for u in units for r in u["runs"]}))


def _open(units: list[dict], reading: dict, previous: dict | None) -> dict:
    evidence = sorted({e for u in units for e in u["evidence"]})
    day = max(u["failed_at"] for u in units)[:10]
    # From the evidence alone, so two writers of one reading agree. The previous
    # episode is in it because a checkout can fall behind twice in a day.
    ident = _hash(sorted(u["key"] for u in units), evidence or [day],
                  previous["incident"] if previous else "")
    rec = {KEY: f"hi-{day}-{ident}", "schema": SCHEMA, "stage": "detected", "owner": OWNER,
           "opened_at": reading["at"], "last_observed": reading["at"], "resolved_at": "",
           "vantage": reading["vantage"], "vantages": [], "repos": [], "workflows": [],
           "failures": {}, "reasons": {}, "unjudged": [], "unlisted_since": "",
           "cause": {}, "question": "", "blocked_on": "", "fixes": [], "tasks": [],
           "issues": [], "actions": [], "merged_into": "",
           "marks": {"recurring": False, "recurring_7d": False, "escalated": False},
           "episode": 1, "episode_of": "", "history": []}
    for u in units:
        _take(rec, u, reading)
    _log(rec, reading["at"], "opened", stage="detected", vantage=reading["vantage"],
         failures=sorted(u["key"] for u in units))
    if previous:
        gap = _time(max(u["failed_at"] for u in units)) - _time(previous["resolved_at"])
        rec["episode"], rec["episode_of"] = previous["episode"] + 1, previous[KEY]
        rec["marks"]["recurring"] = gap <= _dt.timedelta(days=RECUR_DAYS)
        rec["marks"]["recurring_7d"] = gap <= _dt.timedelta(days=RECUR_SOON_DAYS)
        known = any(u["signature"] or u.get("report_signature") for u in units)
        _log(rec, reading["at"], "returned", of=previous[KEY],
             after_days=round(gap.total_seconds() / 86400, 1),
             basis="same error" if known else "same check, error unknown")
    _observed(rec, reading, units)
    return rec


def _holder(u: dict, records: list[dict], used: set) -> tuple[dict, str, str] | None:
    """(incident, the key it holds, basis) for one failure, or None."""
    for rec in records:
        if u["key"] in rec["failures"]:
            return rec, u["key"], ""
    if u["aggregate"]:
        return None  # matched on its run or report signature, in `observe`
    near = [(rec, k) for rec in records for k, e in rec["failures"].items()
            if e["check"] == u["check"] and not e["aggregate"] and k not in used
            and UNKNOWN in (k.rsplit("|", 1)[1], u["key"].rsplit("|", 1)[1])
            and not {k, u["key"]} & {f"{u['check']}|{UNKNOWN_TIMEOUT}"}]
    return (*near[0], "same check, error unknown") if len(near) == 1 else None


def _related(u: dict, e: dict) -> str:
    """Why an aggregate reason `u` and a held failure `e` are the same RED:
    "same" (one run or one report signature), "maybe" (only the reason id) or ""."""
    if not set(u["reasons"]) & set(e["reasons"]):
        return ""
    return "same" if set(u["runs"]) & set(e["runs"]) else "maybe"


def _align(reading: dict, live: list[dict]) -> dict:
    """`reading` with each reason named as the open incidents name it. Heart
    publishes ids in one document and only sentences in another, so where one
    side has no id, the same sentence is the same reason."""
    held = {(normalise(r["text"]), c.partition("@")[2]): (c, r["id"])
            for rec in live for c, r in rec["reasons"].items()}
    rename = {}
    for r in reading["reasons"]:
        check, rid = held.get((normalise(r["text"]), r["check"].partition("@")[2]), ("", ""))
        if check and check != r["check"] and not (rid and r["id"]):
            rename[r["check"]] = check
    if not rename:
        return reading
    out = copy.deepcopy(reading)
    for r in out["reasons"]:
        r["check"] = rename.get(r["check"], r["check"])
    for u in out["failures"]:
        u["reasons"] = sorted(rename.get(c, c) for c in u["reasons"])
        if u["check"] in rename:
            u["key"] = f"{rename[u['check']]}|{u['key'].rsplit('|', 1)[1]}"
            u["check"] = rename[u["check"]]
    return out


def observe(records: list[dict], reading: dict, blocked_ids=frozenset()) -> dict:
    """Apply one reading: `{"records", "changed", "actions"}`. Pure: the input
    records are not touched. `blocked_ids` are ids held by rows this version
    cannot read; an incident is never written over one."""
    recs = copy.deepcopy(records)
    live = sorted(filter(is_open, recs), key=lambda r: (r["opened_at"], r[KEY]))
    before = {r[KEY]: copy.deepcopy(r) for r in recs}
    reading = _align(reading, live)
    actions: list[dict] = []
    matched: dict[str, list[dict]] = {}   # incident id → the failures it took
    bases: dict[str, str] = {}            # and on what ground, when not the key
    left: list[dict] = []

    def act(what, rec, detail=""):
        actions.append({"action": what, "incident": rec[KEY] if rec else "", "detail": detail})

    def match(rec, units, basis=""):
        matched.setdefault(rec[KEY], []).extend(units)
        bases.setdefault(rec[KEY], basis)

    def take(rec, units, basis=""):
        for u in units:
            _take(rec, u, reading)
        match(rec, units, basis)

    # 1. Each failure goes to the incident that holds it. Keys the reading lists
    #    are taken, so an unknown error cannot take the place of a known one.
    used = {u["key"] for u in reading["failures"]}
    for u in reading["failures"]:
        hit = _holder(u, live, used)
        if hit is None:
            left.append(u)
            continue
        rec, key, basis = hit
        if key != u["key"] and u["signature"]:  # the error is known now
            del rec["failures"][key]
            _log(rec, reading["at"], "refined", was=key, now=u["key"])
            key = u["key"]
        _take(rec, u, reading, key)
        used.add(key)
        match(rec, [u], basis)

    left, old = _not_already_verified(left, recs)
    for u, rec in old:
        act("already verified", rec, f"{u['key']}: Heart still lists evidence from "
                                     f"{u['failed_at']}, older than the passing run")

    # 2. A reason with no failure list, for a RED that incidents already own.
    for u in [u for u in left if u["aggregate"]]:
        report = u["report_signature"]
        same, maybe = [], []
        for rec in live:
            signatures = {s for c in u["reasons"] for s in
                          (rec["reasons"].get(c) or {}).get("signatures", [])}
            links = {_related(u, e) for e in rec["failures"].values()} - {""}
            if links and ("same" in links or (report and report in signatures)):
                same.append(rec)
            elif links and not (report and signatures):
                maybe.append(rec)
        for rec in same:
            for e in rec["failures"].values():
                if _related(u, e) and e["state"] == "failing":
                    if set(u["evidence"]) - set(e["evidence"]):
                        e["last_failed"] = max(e["last_failed"], u["failed_at"])
                    for name in ("runs", "evidence", "flows", "cited"):
                        e[name] = _add(e[name], u[name])
            match(rec, [u], "same report")
        bare = next((r for r in maybe if _is_bare(r)), None)
        if not same and bare and report:
            # The first detail about a RED that was only a sentence until now.
            _log(bare, reading["at"], "refined", was=sorted(bare["failures"]), now=u["key"])
            bare["failures"] = {}
            take(bare, [u], "same Heart reason, first detail")
        elif not same:
            for rec in maybe:
                if _log(rec, reading["at"], "listed", vantage=reading["vantage"],
                        basis="same Heart reason; the reading does not say which failure"):
                    act("unconfirmed", rec, u["check"])
        if same or maybe:
            left.remove(u)

    # 3. A new failure with the same error as one an incident just took joins it.
    for members in group(reading["failures"], weak=False):
        owner = next((r for r in live if r[KEY] in matched and any(
            u in members for u in matched[r[KEY]])), None)
        new = [u for u in members if u in left]
        if owner and new:
            for u in new:
                left.remove(u)
            _log(owner, reading["at"], "joined", failures=sorted(u["key"] for u in new))
            take(owner, new)

    # 4. Failures behind a RED that was only a sentence until now fill its incident.
    groups = group(left)
    for rec in [r for r in live if _is_bare(r) and r[KEY] not in matched]:
        fine = [g for g in groups if not g[0]["aggregate"]
                and any(_fills(u, rec, reading) for u in g)]
        placed = next((r for r in live if r[KEY] in matched and any(
            _fills(u, rec, reading) for u in matched[r[KEY]] if not u["aggregate"])), None)
        if fine:
            was = sorted(rec["failures"])
            rec["failures"] = {}
            _log(rec, reading["at"], "refined", was=was, now=sorted(u["key"] for u in fine[0]))
            take(rec, fine[0])
            groups.remove(fine[0])
        elif placed:
            rec["merged_into"] = placed[KEY]
            _log(rec, reading["at"], "merged", into=placed[KEY])
            act("merge", rec, placed[KEY])

    # 5. What is left is new, or the return of something verified.
    for units in groups:
        rec = _open(units, reading, _previous(units, recs))
        if rec[KEY] in blocked_ids or rec[KEY] in before:
            act("refused", rec, "that id is already in the record and cannot be updated")
            continue
        recs.append(rec)
        matched[rec[KEY]] = units
        act("open", rec, summary(rec)["failing"])

    for rec in live:
        if rec[KEY] in matched:
            _observed(rec, reading, matched[rec[KEY]], bases[rec[KEY]])
        else:
            _absence(rec, reading, act)
        _coverage(rec, matched.get(rec[KEY], []), reading, act)
    changed = [r[KEY] for r in recs if before.get(r[KEY]) != r]
    opened = {a["incident"] for a in actions if a["action"] == "open"}
    for rec in recs:
        if rec[KEY] in matched and rec[KEY] not in opened and rec[KEY] in changed:
            act("observe", rec, f"{len(matched[rec[KEY]])} of {len(rec['failures'])} "
                                "failure(s) listed")
    return {"records": recs, "changed": changed, "actions": actions}


def _is_bare(rec: dict) -> bool:
    """Opened for Heart's sentence, with no failure behind it known yet."""
    return all(e["aggregate"] for e in rec["failures"].values())


def _fills(u: dict, rec: dict, reading: dict) -> bool:
    """Is `u` a failure behind the bare reason `rec` was opened for? Yes in the
    same run or under the same report signature; also when that reason never
    carried anything that tells one failure from another."""
    now = {r["signature"] for r in reading["reasons"] if r["check"] in u["reasons"]}
    for e in rec["failures"].values():
        link = _related(u, e)
        held = {s for c in e["reasons"] for s in rec["reasons"][c]["signatures"]}
        if link == "same" or (link and (not held or held & now)):
            return True
    return False


def _verified_holders(u: dict, recs: list[dict]) -> list[dict]:
    """Verified incidents that held this failure, newest first."""
    return sorted((r for r in recs if r["stage"] == "verified" and u["key"] in r["failures"]),
                  key=lambda r: (r["resolved_at"], r[KEY]), reverse=True)


def _not_already_verified(units, recs):
    """(units still to place, [(unit, incident)] whose evidence a pass has beaten).
    Heart can go on citing an old run after a newer one passed."""
    fresh, old = [], []
    for u in units:
        for rec in _verified_holders(u, recs):
            e = rec["failures"][u["key"]]
            if (set(u["evidence"]) <= set(e["evidence"]) if u["evidence"]
                    else u["failed_at"] <= rec["resolved_at"]) or any(
                        p["created_at"] > u["failed_at"] for p in e["passes"].values()):
                old.append((u, rec))
                break
        else:
            fresh.append(u)
    return fresh, old


def _previous(units, recs) -> dict | None:
    """The incident these failures are the return of. A bare aggregate reason
    names no failure, so nothing says it is the same one again."""
    found = [h[0] for h in (_verified_holders(u, recs) for u in units
                            if not u["aggregate"] or u["report_signature"]) if h]
    return max(found, key=lambda r: (r["resolved_at"], r[KEY]), default=None)


def _coverage(rec: dict, units: list[dict], reading: dict, act) -> None:
    """Note failures that a newer run of the same workflow no longer lists. It
    is a clue, not a pass: the check may not have run."""
    if reading["stale"]:
        return
    listed = {u["key"] for u in reading["failures"]} | {
        u["check"] for u in units if not u["aggregate"]}
    detailed = [reading["runs"][r] for u in reading["failures"] if not u["aggregate"]
                for r in u["runs"] if r in reading["runs"]]
    gone = [k for k, e in rec["failures"].items()
            if e["state"] == "failing" and k not in listed and e["check"] not in listed
            and any(_flow(r) in e["flows"] and r["created_at"] > e["last_failed"]
                    and r["completed_at"] for r in detailed)]
    for k in gone:
        rec["failures"][k]["state"] = "not listed"
    if gone:
        left = sorted(k for k, e in rec["failures"].items() if e["state"] == "failing")
        _log(rec, reading["at"], "coverage", not_listed=sorted(gone), still_failing=left)
        act("partial recovery", rec, f"{len(gone)} no longer listed, {len(left)} still failing")


def _covers(entry: str, rid: str) -> bool:
    """Heart's rule (`verdict_history.covers`): an unobserved id also stands for
    every id that extends it."""
    return rid == entry or rid.startswith((entry + ":", entry + "~"))


def _heart_says(rec: dict, reading: dict) -> tuple[str, list[str]]:
    """("unseen" | "unjudged" | "listed" | "clear", ids): what a reading says of
    the reasons this incident was opened for."""
    if any(e["local"] for e in rec["failures"].values()) and \
            reading["vantage"] not in rec["vantages"]:
        return "unseen", []
    ids = sorted({r["id"] for r in rec["reasons"].values() if r["id"]})
    unjudged = [i for i in ids if any(_covers(x, i) for x in reading["unjudged"])]
    if unjudged:
        return "unjudged", unjudged
    if any(r["check"] in rec["reasons"] for r in reading["reasons"]):
        return "listed", []
    if reading["stale"] or not reading["complete"] or not ids or len(ids) < len(rec["reasons"]):
        return "unseen", []
    return "clear", ids


def _absence(rec: dict, reading: dict, act) -> None:
    """An open incident the reading did not show. The stage never moves here."""
    if reading["at"] < rec["last_observed"]:
        return
    says, ids = _heart_says(rec, reading)
    if says == "unjudged" and rec["unjudged"] != ids:
        rec["unjudged"] = ids
        _log(rec, reading["at"], "not judged", reasons=ids, vantage=reading["vantage"])
        act("not judged", rec, ", ".join(ids))
    elif says in ("listed", "clear") and not reading["stale"]:
        rec["unjudged"] = []
        if says == "clear" and not rec["unlisted_since"]:
            rec["unlisted_since"] = reading["at"]
            _log(rec, reading["at"], "not listed", vantage=reading["vantage"])
            act("not listed", rec, "Heart no longer lists it; it stays open until a run passes")


# --- stages and evidence -------------------------------------------------------------

def _fix_problem(rec: dict, run: dict) -> str:
    for fix in rec["fixes"]:
        name, merged = f"{fix.get('repo')}#{fix.get('number')}", _stamp(fix.get("merged_at"))
        if not merged:
            return f"{name} is not merged"
        if run["created_at"] < merged:
            return f"run {run['run']} started before {name} merged"
    return f"run {run['run']} is not shown to contain the fix" \
        if rec["fixes"] and not run["contains_fixes"] else ""


def _passes(rec: dict, key: str, runs: list[dict], now: str) -> dict[str, dict]:
    """Workflow → the run that shows this failure's check passing there. A run
    that lists what `passed` is held to its list: a check that was skipped or
    removed did not pass. Without a list, its success stands for the workflow."""
    e = rec["failures"][key]
    found = list(e["passes"].items())
    for run in runs:
        covered = e["check"] in run["passed"] if run["passed"] else _flow(run) in e["flows"]
        if covered and run["conclusion"] == "success" and run["completed_at"] \
                and run["completed_at"] <= now:
            found.append((_flow(run) or run["run"], {k: run[k] for k in (
                "run", "url", "created_at", "completed_at", "contains_fixes")}))
    return {f: p for f, p in found
            if p["created_at"] > e["last_failed"] and not _fix_problem(rec, p)}


def _uncovered(rec: dict, key: str, passes: dict, reading: dict | None) -> str:
    """Why this failure is not shown to pass, or ""."""
    e = rec["failures"][key]
    if e["by"] == "reading":
        # No CI run tests this (a checkout behind origin): Heart's own later
        # reading from the same place is the check.
        if reading and reading["at"] > e["last_failed"] and \
                _heart_says(rec, reading)[0] == "clear":
            return ""
        return f"{key}: needs a newer full reading from {'/'.join(rec['vantages'])} without it"
    # Every workflow a RED reason cites must pass, or Heart is still RED for it.
    missing = [f for f in e["cited"] if f not in passes]
    if passes and not missing:
        return ""
    return (f"{key}: no completed passing run newer than {e['last_failed']}"
            f" of {' and '.join(missing or e['flows']) or 'the check'}"
            + (" containing the fix" if rec["fixes"] else ""))


def missing_evidence(rec: dict, runs, now, reading: dict | None = None) -> list[str]:
    """Everything that stops `rec` being called verified; [] when nothing does."""
    rows, now = list(_runs(runs).values()), _stamp(now)
    newest = max([rec["last_observed"], *(h["at"] for h in rec["history"]
                                          if h["event"] == "not judged")])
    if reading and reading["at"] < newest:
        reading = None  # an older reading cannot answer a newer one
    says, ids = _heart_says(rec, reading) if reading else ("", [])
    ids = ids if says == "unjudged" else rec["unjudged"] if says in ("", "unseen") else []
    why = [f"Heart could not judge {i}" for i in ids]
    why += [f"{f.get('repo')}#{f.get('number')} is not merged" for f in rec["fixes"]
            if not _stamp(f.get("merged_at"))]
    return why + [w for w in (_uncovered(rec, k, _passes(rec, k, rows, now), reading)
                              for k in sorted(rec["failures"])) if w]


def record_passes(rec: dict, runs, now, reading: dict | None = None) -> dict:
    """`rec` with the checks these runs show passing marked so. The stage does
    not move: some checks passing is a partial recovery, never `verified`."""
    rec, rows, stamp = copy.deepcopy(rec), list(_runs(runs).values()), _stamp(now)
    done = []
    for k, e in rec["failures"].items():
        e["passes"] = _passes(rec, k, rows, stamp)
        if e["state"] != "passed" and not _uncovered(rec, k, e["passes"], reading):
            e["state"] = "passed"
            done.append(k)
    if done:
        _log(rec, stamp, "passed", checks=sorted(done), runs=sorted(
            {p["run"] for k in done for p in rec["failures"][k]["passes"].values()}),
            still_failing=sorted(k for k, e in rec["failures"].items() if e["state"] != "passed"))
    return rec


def _check_field(name: str, value) -> None:
    if name == "cause" and not (isinstance(value, dict) and str(value.get("text") or "").strip()
                                and value.get("status") in ("established", "probable")):
        raise IncidentError("cause: needs a text and a status, established or probable")
    if name == "fixes" and not (isinstance(value, list) and value and all(
            isinstance(f, dict) and f.get("repo") and f.get("number") for f in value)):
        raise IncidentError("fixes: needs a list of {repo, number, merged_at}")
    if name in ("question", "blocked_on", "owner") and not (
            isinstance(value, str) and value.strip()):
        raise IncidentError(f"{name}: needs a text")
    if name in ("tasks", "issues", "actions") and not isinstance(value, list):
        raise IncidentError(f"{name}: needs a list")


def move(rec: dict, to: str, now, why: str, *, runs=(), reading: dict | None = None,
         **fields) -> dict:
    """`rec` one stage on. Raises `IncidentError` on a move the table does not
    list, or one without its evidence. `why` goes in the history."""
    rec, fields = copy.deepcopy(rec), _clean(fields)
    if rec.get("merged_into"):
        raise IncidentError(f"{rec[KEY]}: merged into {rec['merged_into']}")
    if to not in STAGES.get(rec["stage"], ()):
        raise IncidentError(f"{rec[KEY]}: {rec['stage']} -> {to} is not allowed")
    if not str(why or "").strip():
        raise IncidentError(f"{rec[KEY]}: a move needs its evidence in words")
    for name, value in fields.items():
        if name not in SETTABLE:
            raise IncidentError(f"{name}: not a field a move can set")
        _check_field(name, value)
        rec[name] = value
    need = NEEDS.get(to)
    if need and not rec[need]:
        raise IncidentError(f"{rec[KEY]}: {to} needs {need}")
    if to in ("awaiting-validation", "verified"):
        waiting = [f"{f['repo']}#{f['number']}" for f in rec["fixes"]
                   if not _stamp(f.get("merged_at"))]
        if waiting:
            raise IncidentError(f"{rec[KEY]}: not merged: {', '.join(waiting)}")
    if to == "verified":
        missing = missing_evidence(rec, runs, now, reading)
        if missing:
            raise IncidentError(f"{rec[KEY]}: not verified: {'; '.join(missing)}")
        rec = record_passes(rec, runs, now, reading)
        rec["resolved_at"] = max([p["completed_at"] for e in rec["failures"].values()
                                  for p in e["passes"].values()], default=reading["at"]
                                 if reading else _stamp(now))
        rec["unjudged"] = []
    _log(rec, _stamp(now), "stage", was=rec["stage"], now=to, why=_clean(why.strip()), **fields)
    rec["stage"] = to
    if to != "awaiting-human":
        rec["question"] = ""
    if to != "blocked":
        rec["blocked_on"] = ""
    return rec


def record_fixes(rec: dict, fixes: list[dict], now, owner: str = "") -> dict:
    """`rec` with its whole list of fix PRs replaced (one merged, one added) and
    nothing moved. `owner` names whoever already has the repair in hand. The
    caller decides which PR repairs which incident; nothing here guesses it."""
    rec, fixes = copy.deepcopy(rec), _clean(fixes)
    _check_field("fixes", fixes)
    rec["fixes"], rec["owner"] = fixes, _clean(owner.strip()) or rec["owner"]
    _log(rec, _stamp(now), "fixes", fixes=fixes, owner=owner and rec["owner"])
    return rec


def escalate(rec: dict, now, why: str) -> dict:
    """A mark, not a stage: the incident stays where it is."""
    rec = copy.deepcopy(rec)
    rec["marks"]["escalated"] = True
    _log(rec, _stamp(now), "escalated", why=_clean(why))
    return rec


# --- the record on disk ----------------------------------------------------------------

def _row_problem(row) -> str:
    if not isinstance(row, dict):
        return "not a JSON object"
    if row.get("schema") != SCHEMA:
        return f"schema {row.get('schema')!r}, this version reads {SCHEMA}"
    bad = [k for k, kind in _FIELDS.items() if not isinstance(row.get(k), kind)]
    if bad:
        return f"missing or wrong: {', '.join(bad)}"
    if row["stage"] not in STAGES:
        return f"unknown stage {row['stage']!r}"
    if not all(isinstance(e, dict) and _entry(_NO_FAILURE).keys() <= e.keys()
               for e in row["failures"].values()):
        return "a failure without its fields"
    return ""


#: What a row must have to be used; a row without it is reported, not guessed at.
_FIELDS = {
    **dict.fromkeys((KEY, "stage", "owner", "opened_at", "last_observed", "resolved_at",
                     "unlisted_since", "question", "blocked_on", "merged_into",
                     "episode_of"), str),
    **dict.fromkeys(("failures", "reasons", "marks", "cause"), dict),
    **dict.fromkeys(("history", "fixes", "vantages", "repos", "workflows", "unjudged"), list),
    "episode": int}
_NO_FAILURE = dict.fromkeys(("check", "signature", "error", "project", "by", "aggregate",
                             "local"), "")


def parse(text: str) -> tuple[list[dict], list[dict]]:
    """(records, problems). A line this version cannot read is a problem with its
    raw text; the writer's `jsonl-upsert` leaves such lines in the file."""
    records: dict[str, dict] = {}
    problems = []
    for n, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except (ValueError, RecursionError):
            problems.append({"line": n, "why": "not JSON", "incident": "", "raw": line})
            continue
        why = _row_problem(row)
        if why:
            rid = row.get(KEY) if isinstance(row, dict) else ""
            problems.append({"line": n, "why": why, "incident": str(rid or ""), "raw": line})
            continue
        if row[KEY] in records:
            problems.append({"line": n, "why": "a second row for this incident; the last is used",
                             "incident": row[KEY], "raw": line})
        records[row[KEY]] = row
    return list(records.values()), problems


def unreadable_ids(records: list[dict], problems: list[dict]) -> set[str]:
    return {p["incident"] for p in problems if p["incident"]} - {r[KEY] for r in records}


PAGE_HEADER = ("# Heart incidents\n\nGenerated from `incidents.jsonl`. An incident is not an "
               "acknowledgement and grants nothing.\n\n"
               "| Incident | Stage | Opened | Last seen | Owner | Failing | Cause | Next |\n"
               "|---|---|---|---|---|---|---|---|\n")


def summary(rec: dict) -> dict[str, str]:
    """What a reader needs of one incident, as short texts."""
    failing = [e for e in rec["failures"].values() if e["state"] == "failing"]
    checks = sorted({e["check"] for e in failing or rec["failures"].values()})
    marks = [m for m in ("recurring", "escalated") if rec["marks"].get(m)]
    stage = f"merged into {rec['merged_into']}" if rec.get("merged_into") else rec["stage"]
    return {"incident": rec[KEY], "stage": " ".join([stage, *(f"({m})" for m in marks)]),
            "opened": rec["opened_at"], "last seen": rec["last_observed"],
            "owner": rec.get("owner") or "nobody",
            "failing": f"{len(failing)} of {len(rec['failures'])}: {checks[0] if checks else '-'}"
            + (f" and {len(checks) - 1} more" if len(checks) > 1 else ""),
            "cause": (rec.get("cause") or {}).get("text") or "not known",
            "next": rec.get("question") or rec.get("blocked_on")
            or ("none" if rec.get("merged_into") else NEXT_STEP[rec["stage"]])}


def ops(records: list[dict], changed) -> list[dict]:
    """The Mind-writer ops for the changed incidents: the row and its page line."""
    out = []
    for rec in (r for r in records if r[KEY] in set(changed)):
        row = _clean(rec)
        cells = [re.sub(r"[|\s]+", " ", str(v)).strip()[:160] for v in summary(row).values()]
        out += [{"op": "jsonl-upsert", "path": JSONL, "key": KEY, "row": row},
                {"op": "table-upsert", "path": PAGE, "key": row[KEY],
                 "row": "| " + " | ".join(cells) + " |", "header": PAGE_HEADER}]
    return out


# --- `batch incidents` --------------------------------------------------------------------

def _print_list(records, problems) -> None:
    print(f"{sum(map(is_open, records))} open, {len(records)} in the record")
    for rec in sorted(records, key=lambda r: (not is_open(r), r["opened_at"], r[KEY])):
        s = summary(rec)
        print(f"\n{s['incident']}  {s['stage']}\n  failing: {s['failing']}\n  cause: "
              f"{s['cause']}\n  owner: {s['owner']} · next: {s['next']}\n  opened "
              f"{s['opened']} · last seen {s['last seen']}")
    for p in problems:
        print(f"\nline {p['line']} not read ({p['why']}); it is kept as it is")


def main(argv: list[str], default_mind: Path) -> int:
    """`batch incidents [--json] [--mind DIR] [--replay FILE [--at TIME]
    [--vantage NAME]]`. Read-only. Exit 0, 1 when a row cannot be read, 2 usage,
    4 no Mind."""
    ap = argparse.ArgumentParser(prog="batch incidents", description=(
        "List the Heart incidents, or show what a saved reading would do. Writes nothing."))
    ap.add_argument("--mind", type=Path, default=default_mind)
    ap.add_argument("--json", action="store_true", dest="as_json")
    ap.add_argument("--replay", type=Path, metavar="FILE",
                    help="a saved Heart document, with `failures` and `runs` if known")
    ap.add_argument("--at", default="", help="replay: judge staleness at this ISO time "
                                             "(default: the reading's own)")
    ap.add_argument("--vantage", default="", help="replay: the machine it was read on")
    a = ap.parse_args(argv)
    if not a.mind.is_dir():
        print(f"batch incidents: no PyAutoMind at {a.mind}", file=sys.stderr)
        return 4
    try:
        text = (a.mind / JSONL).read_text(encoding="utf-8", errors="replace")
    except FileNotFoundError:
        text = ""
    records, problems = parse(text)
    if a.replay is None:
        if a.as_json:
            print(json.dumps({"incidents": records, "problems": problems}, indent=2))
        else:
            _print_list(records, problems)
        return 1 if problems else 0
    try:
        doc = json.loads(a.replay.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(f"batch incidents: cannot read {a.replay} ({exc})", file=sys.stderr)
        return 2
    if not isinstance(doc, dict):
        print(f"batch incidents: {a.replay} is not a Heart document", file=sys.stderr)
        return 2
    now = _time(a.at or doc.get("observed_at") or doc.get("feed_ts") or doc.get("ts")
                or doc.get("updated"))
    if now is None:
        print("batch incidents: the reading has no time; pass --at", file=sys.stderr)
        return 2
    reading = read(doc, now, a.vantage)
    res = observe(records, reading, unreadable_ids(records, problems))
    writes = ops(res["records"], res["changed"])
    if a.as_json:
        print(json.dumps({"actions": res["actions"], "ops": writes, "problems": problems},
                         indent=2))
    else:
        print(f"Reading of {reading['at']} from the {reading['vantage']}: "
              f"{len(reading['reasons'])} RED reason(s), {len(reading['failures'])} failure(s)"
              + (", stale" if reading["stale"] else ""))
        for act in res["actions"]:
            print(f"- {act['action']} {act['incident']}: {act['detail']}")
        if not res["actions"]:
            print("- nothing to do")
        print(f"Dry run: {len(writes)} op(s), none written.")
        for p in problems:
            print(f"line {p['line']} not read ({p['why']}); it is kept as it is")
    return 1 if problems else 0
