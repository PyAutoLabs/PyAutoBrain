"""Heart incidents: the durable record, identity and lifecycle (heart-recovery phase 3).

An incident is one failure Heart reported RED for, kept across shifts in
`PyAutoMind/batches/incidents/incidents.jsonl` (a readable `incidents.md` beside
it). This module works out which failure a reading shows, matches it to the
record, moves incidents through their stages, and returns Mind-writer ops. It
reads no network, starts no process and never reads the clock: callers pass
`now` and the reading. The recovery pass (`_recovery`) calls it when a shift is
composed, and it writes nothing itself.

An incident is never an acknowledgement: it grants nothing, changes no gate,
and no string it stores can be read as a `heart-ack` line (`_clean`).

A READING is Heart's published document (`reasons_detail`, `unobserved`,
`pending`), plus, when someone fetched them, the failing run's `failures` and
`runs`. One without `reasons_detail` is unreadable: it opens and clears nothing.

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
  timeout `?timeout`. That identifies the check, not the failure. A `?` matches
  an open incident on the same check only.

GROUPING (`_tokens`). Failures of one run and one project family start as one
incident when they share a message signature. Two weaker clues also count when an
incident is opened, and the `opened` line then says "probable": timeouts that
hung in one library call, and assertions whose compared number moved. Only a
shared message lets a new check join an incident that exists, and never once its
repair is recorded or awaits validation: then a linked incident opens. `split`
takes failures out again. Each failure keeps its own key throughout.

CLOSING (`_weigh`). One rule: take the newest evidence against a failure, from the
record, every attempt of every run and the reading, and require a pass that
started strictly later in every workflow Heart cites. Evidence against it that
has no time refuses. The pass must name the check: `checks` in a run maps check
names to `passed`, `failed`, `skipped`, `absent` and so on. A run's success alone
is enough only where Heart named no check (a red CI workflow). An incident no run
can answer, such as a deleted script, a named person may end as `retired`.
"""

from __future__ import annotations

import argparse
import copy
import datetime as _dt
import hashlib
import html
import json
import re
import sys
import unicodedata
from pathlib import Path

import _green

SCHEMA = 1
DIR = "batches/incidents"
JSONL, PAGE = f"{DIR}/incidents.jsonl", f"{DIR}/incidents.md"
KEY = "incident"
FEED, LAPTOP = "published feed", "laptop"
OWNER = "homeostasis"
RECUR_DAYS = 30
SIGNATURE_WORDS = 25
UNKNOWN, UNKNOWN_TIMEOUT = "?", "?timeout"

#: Which stage may follow which. `verified` is reached from one place only, and
#: `move` also asks for the evidence (`missing_evidence`). A failure can be found
#: with its repair already under way, so `pr-open` needs no known cause.
STAGES = {
    "detected": ("diagnosing", "pr-open", "awaiting-validation"),
    "diagnosing": ("cause-known", "awaiting-human", "pr-open", "awaiting-validation"),
    "cause-known": ("diagnosing", "awaiting-human", "repairing", "pr-open",
                    "awaiting-validation"),
    "awaiting-human": ("diagnosing", "cause-known", "repairing", "pr-open",
                       "awaiting-validation"),
    "repairing": ("diagnosing", "awaiting-human", "pr-open", "awaiting-validation"),
    "pr-open": ("diagnosing", "awaiting-human", "repairing", "awaiting-validation"),
    "awaiting-validation": ("diagnosing", "awaiting-human", "repairing", "pr-open", "verified"),
    "blocked": ("diagnosing", "cause-known", "awaiting-human", "repairing", "pr-open",
                "awaiting-validation"),
    "verified": (), "retired": (),
}
for _stage in STAGES.keys() - {"verified", "retired"}:  # open to every open stage
    STAGES[_stage] += ("retired",) if _stage == "blocked" else ("blocked", "retired")
#: What a stage cannot be entered without.
NEEDS = {"cause-known": "cause", "awaiting-human": "question", "pr-open": "fixes",
         "blocked": "blocked_on", "retired": "retired_by"}
#: The fields `move` may set. Everything else is this module's own.
SETTABLE = ("cause", "question", "fixes", "blocked_on", "owner", "tasks", "issues", "actions",
            "retired_by")
NEXT_STEP = {
    "detected": "diagnose it", "diagnosing": "establish the cause",
    "cause-known": "start the repair", "awaiting-human": "your answer",
    "repairing": "open the PR", "pr-open": "merge the PR",
    "awaiting-validation": "a newer run that lists it as passed", "verified": "none",
    "retired": "none", "blocked": "unblock it"}
#: `_green` rules whose one sentence stands for any number of failures: those that
#: name a workflow and no check in it, and those that name some check (or that no
#: rule recognised).
WORKFLOW_RULES = {"ci-red", "ci-red-workflow", "ci-red-legacy", "release-validation"}
SENTENCE_RULES = {"workspace-script", "install-verification", "unmatched"}
#: The `kind` of a failure decides what can show it gone. "check" (a script, test
#: or install check) and "sentence" need a passing run that lists it. "workflow"
#: needs only that workflow's success. No run tests a "checkout" (of one machine)
#: or a "state" (such as a dependency floor): a newer reading without it does.
BY_READING = {"checkout", "state"}
#: What a run's `checks` may say. Any other word counts as a failure.
PASSED = {"passed", "pass"}
NOT_RUN = {"skipped", "skip", "absent", "quarantined", "removed"}
#: Later than any run: evidence against a check that cannot be placed in time.
NEVER = "9999"
#: Why a new incident is linked to one a human ended.
RETIRED = "same failure, retired"
#: Why failures with different messages opened as one incident.
PROBABLE = {"stack": "hung in one call, probable", "weak": "moved numbers, probable"}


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
    """`node` with nothing in it readable as a `heart-ack:` line, and without
    colour codes, control or invisible characters, or lone surrogates."""
    if isinstance(node, str):
        node = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", node)
        node = "".join(c for c in node if c in "\n\t" or unicodedata.category(c)[0] != "C")
        return re.sub(r"(?i)heart[-_]ack", "heart ack", node)
    if isinstance(node, dict):
        return {_clean(k): _clean(v) for k, v in node.items()}
    if isinstance(node, (list, tuple)):
        return [_clean(v) for v in node]
    return node


def _strings(node) -> list[str]:
    return [x for x in node if isinstance(x, str)] if isinstance(node, (list, tuple)) else []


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
    (r"[.;,]?\s*Did you mean:? [^?]*\?", ""),  # which suggestion depends on the interpreter
    (r"(?i)\b(python|cpython|py|cp)-?\d+(?:\.\d+)*\b", r"\1#"),
    (r"\btmp(?=\w*\d|\w{8}\b)\w{4,}(?:\.\w+)?", "<path>"),
    (r"\b\d{4}-\d\d-\d\d(?:[T ]\d\d:\d\d(?::\d\d(?:\.\d+)?)?(?:Z|[-+]\d\d:?\d\d)?)?", "<time>"),
    (r"\b\d{1,2}:\d\d:\d\d(?:\.\d+)?\b", "<time>"),
    (r"\b0x[0-9a-fA-F]+\b", "<id>"),
    (r"\b[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\b", "<id>"),
    (r"\b(?=[0-9a-f]*\d)(?=[0-9a-f]*[a-f])[0-9a-f]{7,64}\b", "<id>"),
    (r"\b\d+(?:\.\d+)?\s?(?:ms|s|secs?|seconds?|mins?|minutes?|hours?|it/s|[KMG]i?B)\b", "#"),
)]
_URL = re.compile(r"\bhttps?://\S+")
_SET = re.compile(r"\{([^{}:]*,[^{}:]*)\}")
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
    """A path without its directory."""
    name = m.group(1)
    return re.sub(r"\d{4,}", "#", name) if re.search(r"\.[A-Za-z]\w*$", name) else "<path>"


def normalise(text: str) -> str:
    """`text` without what differs between two runs of one failure. Names,
    words, and HTTP, errno and signal numbers stay: they tell failures apart."""
    text = " ".join(str(text or "").split())
    text = _URL.sub("<url>", _COMMAND.sub("", text))  # before anything reads a "/"
    text = _REL_PATH.sub(_basename, _ABS_PATH.sub(_basename, text))
    for rx, to in _SUBS:
        text = rx.sub(to, text)
    text = _NUMBER.sub(lambda m: m.group(0) if _KEPT_NUMBER.search(text[:m.start()]) else "#",
                       text)
    # A set prints in a new order each run.
    text = _SET.sub(lambda m: "{%s}" % ", ".join(
        sorted(x.strip() for x in m.group(1).split(","))), text)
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


_COMPARES = re.compile(r"(?i)\b(?:not equal to|tolerance|rtol|atol|pinned|expected|reference|"
                       r"baseline|truth|vs|differs?|mismatch)\b|!=")
_NOT_A_PIN = re.compile(r"(?i)\b(?:took|elapsed|slower|faster|time|timing|runtime|seconds?|cap|"
                        r"budget|memory|versions?|newer|older|requires?|needs?|count)\b")


def _is_numeric(sig: str, error: str) -> bool:
    """An assertion that a measured value equals its expected one. Timings,
    limits, versions and counts are other kinds of failure."""
    text = error
    for rx, to in _SUBS:
        text = rx.sub(to, text)
    return (sig.startswith("AssertionError: ") and bool(_COMPARES.search(text))
            and not _NOT_A_PIN.search(text)
            and bool(re.search(r"(?<![\w.])[-+]?\d+\.\d+(?![\w.])", text)))


def _family(project: str) -> str:
    """A workspace and its test workspace are one family."""
    return re.sub(r"(?:_workspace)?(?:_test)?$", "", project)


# --- reading ----------------------------------------------------------------------

def _run_id(url) -> str:
    m = re.search(r"/runs/(\d+)", str(url or ""))
    return m.group(1) if m else ""


def _project(name: str) -> str:
    """One name for a workspace: CI names it after its repository, a release run
    without the `_workspace`. The test workspace stays another project."""
    return re.sub(r"_workspace(?=_test$|$)", "", name)


def _check(name: str) -> str:
    """The one spelling of `<project>:<check>`. Only scripts live in a workspace,
    so nothing else is renamed."""
    project, _, rest = name.partition(":")
    rest = _script(rest)
    return f"{_project(project)}:{rest}" if rest.startswith("scripts/") else name


def _runs(items) -> list[dict]:
    """Every run given, each attempt of a run on its own. One that is not a run at
    all is kept as unreadable, because it could have been a failure."""
    out = []
    for r in items if isinstance(items, (list, tuple)) else [] if items is None else [items]:
        r = r if isinstance(r, dict) else {"conclusion": "unreadable"}
        checks, contains = r.get("checks"), r.get("contains_fixes")
        row = {"run": str(r.get("run_id") or _run_id(r.get("url"))),
               **{k: str(r.get(k) or "") for k in ("url", "repo", "workflow", "conclusion")},
               "created_at": _stamp(r.get("created_at")),
               "completed_at": _stamp(r.get("completed_at")),
               "wheel": str(r.get("wheel_version") or ""),
               # `repo#number` of each fix, or True: every fix on the record now.
               "contains": True if contains is True else _strings(contains), "checks": {}}
        for name, said in checks.items() if isinstance(checks, dict) else ():
            name, said = _check(str(name)), str(said).strip().lower() or "unknown"
            if not _failed(row["checks"].get(name, "")):  # of two results, the failure
                row["checks"][name] = said
        out.append(row)
    return out


def _failed(said: str) -> bool:
    return bool(said) and said not in PASSED | NOT_RUN


def _evidence(ids: list[str], runs: dict) -> list[str]:
    """The runs by id and start: a second attempt of a run is new evidence."""
    return [f"{r}@{runs[r]['created_at']}" if r in runs else r for r in ids]


def _flow(row: dict) -> str:
    return f"{row['repo']}/{row['workflow']}" if row["repo"] and row["workflow"] else ""


def _cites(reason: dict, runs: dict) -> str:
    """The workflow a reason cites. Until its run is described this names the run,
    which no pass can answer."""
    return _flow(runs.get(reason["run"], reason)) or _flow(reason) or (
        f"the workflow of run {reason['run']}" if reason["run"] else "")


def _script(path) -> str:
    p = str(path or "").replace("\\", "/")
    if p.startswith("/") and "/scripts/" in p:
        p = "scripts/" + p.split("/scripts/", 1)[1]
    return re.sub(r"^/home/runner/work/[^/]+/[^/]+/", "", p).removeprefix("./")


def _vantage(doc: dict) -> str:
    """Where a reading was made, or "" when it does not say. Heart's own command
    names its profile and not its machine."""
    value = doc.get("vantage")
    text = str((value.get("source") if isinstance(value, dict) else value) or "").strip().lower()
    if not text and doc.get("profile"):
        return FEED if doc["profile"] == "release-ci" else LAPTOP
    return FEED if text == "cloud snapshot" else LAPTOP if text.startswith("local ") else text


def _rows(doc: dict, name: str, problems: list[str], kind=dict) -> list:
    """The usable items of a list in a reading; the others are reported."""
    rows = doc.get(name)
    if rows is None:
        return []
    if not isinstance(rows, list):
        problems.append(f"{name} is not a list")
        return []
    problems += [f"{name}[{i}] is not a {kind.__name__}" for i, r in enumerate(rows)
                 if not isinstance(r, kind)]
    return [r for r in rows if isinstance(r, kind)]


def _reasons(rows: list[dict], vantage: str, problems: list[str]) -> list[dict]:
    """The RED reasons, each with its check name and what it says of its run."""
    out = []
    for r in rows:
        if not all(isinstance(r.get(k), str) and r[k] for k in ("id", "severity", "text")):
            problems.append(f"a reason without an id, a severity or a text: {str(r)[:80]}")
            continue
        key = str(r.get("key") or "")
        f = _green.classify({"severity": "red", "text": r["text"], "heart_key": key,
                             "repo": str(r.get("repo") or "")})[0]
        if r["severity"] != "red" or f["rule"] == "roll-up":
            continue
        run, local = _run_id(r.get("run_url")), f["cls"] == "local-checkout"
        kind = ("checkout" if local
                # A red CI is one whatever words Heart uses for it.
                else "workflow" if f["rule"] in WORKFLOW_RULES or key in ("lib_ci", "ws_ci")
                else "sentence" if f["rule"] in SENTENCE_RULES else "check" if run else "state")
        out.append({"id": r["id"], "check": r["id"] + (f"@{vantage or FEED}" if local else ""),
                    "key": key, "text": r["text"], "kind": kind, "repo": f["repo"], "run": run,
                    "workflow": str(r.get("workflow") or ""), "url": str(r.get("run_url") or ""),
                    "wheel": str(r.get("wheel_version") or ""),
                    "evidence_ts": _stamp(r.get("evidence_ts")),
                    "signature": str(r.get("failure_signature") or "")})
    return out


def _explains(reason: dict, f: dict, runs: dict) -> bool:
    """Is this failure (part of) what that reason reports?"""
    if reason["key"] and reason["key"] == f["heart_check"]:
        return reason["repo"] in ("", f["project"])
    if reason["kind"] not in ("workflow", "sentence"):
        return False
    if reason["run"]:
        return reason["run"] in f["runs"]
    return f["heart_check"] in reason["id"].rsplit(":", 1)[-1].split(",") and reason["wheel"] in (
        {"", *(runs[r]["wheel"] for r in f["runs"] if r in runs)})


def read(doc: dict, now) -> dict:
    """One reading, ready for `observe`. `now` decides only whether it is stale."""
    doc, now = _clean(doc) if isinstance(doc, dict) else {}, _time(now)
    place, at = _vantage(doc), _time(doc.get("observed_at") or doc.get("ts"))
    age = (now - at).total_seconds() / 3600 if at and now else None
    problems: list[str] = []
    attempts = _runs(_rows(doc, "runs", problems))
    reasons = _reasons(_rows(doc, "reasons_detail", problems), place, problems)
    failures = _rows(doc, "failures", problems)
    if not isinstance(doc.get("reasons_detail"), list):
        said = str(doc.get("verdict") or doc.get("status") or "no verdict").upper()[:20]
        problems.append(f"no reasons_detail: not a Heart reading, or an older one ({said})")
        failures = []
    out = {"at": _stamp(at or now), "vantage": place or FEED, "reasons": reasons,
           "attempts": attempts,
           # Where a failure names a run, it is the newest attempt that did not pass.
           "runs": {r["run"]: r for r in sorted(attempts, key=lambda r: (
               r["conclusion"] != "success", r["created_at"])) if r["run"]},
           # A reading that does not say where it was made speaks for no checkout.
           "placed": bool(place),
           "stale": age is None or not 0 <= age <= _green.MAX_AGE_HOURS
           or doc.get("verdict") == "stale",
           "unjudged": _rows(doc, "unobserved", problems, str)
           + _rows(doc, "pending", problems, str), "problems": problems}
    # Absence means something only in a feed that names what it could not judge,
    # and that could be read whole.
    out["complete"] = isinstance(doc.get("unobserved"), list) and not problems
    units: dict[str, dict] = {}
    for u in [_unit(f, out) for f in failures]:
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


def _unit(f: dict, reading: dict) -> dict:
    """One listed failure with its key, grouping tokens and evidence."""
    project, script = str(f.get("project") or ""), _script(f.get("script"))
    error, tail = str(f.get("error") or ""), _strings(f.get("traceback_tail"))
    u = {"project": project, "heart_check": str(f.get("check") or ""),
         "runs": [str(r) for r in f["seen_in_runs"] if isinstance(r, (int, str))]
         if isinstance(f.get("seen_in_runs"), list) else []}
    mine = [r for r in reading["reasons"] if _explains(r, u, reading["runs"])]
    own = next((r for r in mine if r["key"] and r["key"] == u["heart_check"]), None)
    if own and not script:
        check, kind = own["check"], own["kind"]
        kind = "check" if kind == "state" and u["runs"] else kind
    else:
        # An install check is one of a package index, where a reason names it.
        ids = [r["id"].split(":") for r in mine if not script]
        index = next((i[1] for i in ids if len(i) == 3 and u["heart_check"] in i[2].split(",")), "")
        check = _check(":".join(x for x in (project, index, script or u["heart_check"]) if x))
        kind = "check"
    restated = any(" ".join(error.split()) == " ".join(r["text"].split()) for r in mine)
    timed_out = f.get("status") == "timeout"
    sig = "" if restated or timed_out else signature(error)
    if not sig and not restated and not timed_out:
        found = _from_traceback(tail)
        error, sig = (found, signature(found)) if found else (error, "")
    if not sig and re.search(r"(?i)\btimed out\b", error):
        timed_out = True
    known = [reading["runs"][r] for r in u["runs"] if r in reading["runs"]]
    cited = {_cites(r, reading["runs"]) for r in mine if r["run"]}
    starts = [r["created_at"] for r in known if r["created_at"]]
    if not starts and own and own["workflow"] and own["evidence_ts"]:
        starts = [own["evidence_ts"]]
    return {**u, "check": check, "signature": sig, "error": error[:300], "kind": kind,
            "key": f"{check}|{_hash(sig) if sig else UNKNOWN_TIMEOUT if timed_out else UNKNOWN}",
            "tokens": _tokens(u, script, sig, error, tail, timed_out, own, reading["vantage"]),
            "evidence": _evidence(u["runs"], reading["runs"]) or (
                [own["evidence_ts"]] if own and own["evidence_ts"] and kind != "checkout"
                else []),
            "flows": sorted({_flow(r) for r in known} - {""}),
            "cited": sorted(cited),
            "failed_at": max(starts, default=reading["at"]),
            "reasons": sorted(r["check"] for r in mine), "report_signature": ""}


def _reason_unit(r: dict, reading: dict) -> dict:
    """A RED reason nobody has looked behind: Heart's id stands for the failure."""
    run, local = reading["runs"].get(r["run"]), r["kind"] == "checkout"
    flow = _cites(r, reading["runs"])
    # Heart's `evidence_ts` is the run's start for CI reasons, which name a
    # workflow. For the others it is when a report was written, so the time of
    # the reading is the only safe upper bound.
    failed = run["created_at"] if run else r["evidence_ts"] if r["workflow"] else ""
    return {"project": r["repo"], "heart_check": r["key"], "check": r["check"],
            "runs": [r["run"]] if r["run"] else [], "signature": "", "error": r["text"][:300],
            "key": f"{r['check']}|{r['signature'][:8] or UNKNOWN}", "kind": r["kind"],
            "tokens": [f"local:{reading['vantage']}:{r['key']}"] if local else [],
            "evidence": [] if local else _evidence([r["run"]], reading["runs"]) if r["run"]
            else [x for x in (r["wheel"] or r["evidence_ts"],) if x],
            "flows": [flow] if "/" in flow else [], "cited": [flow] if flow else [],
            "failed_at": failed or reading["at"], "reasons": [r["check"]],
            "report_signature": r["signature"]}


def _tokens(u, script, sig, error, tail, timed_out, own, vantage) -> list[str]:
    """What this failure can share with another one. Those named in `PROBABLE`
    count only when an incident is opened."""
    if own and own["kind"] == "checkout":
        return [f"local:{vantage}:{own['key']}"]
    family, out = _family(u["project"]), []
    if sig:
        out.append(f"error:{family}:{_hash(sig)}")
    frames = _stack(tail, script) if timed_out else []
    if frames:  # other errors say more than where they were raised
        out.append(f"stack:{family}:{_hash(frames)}")
    if _is_numeric(sig, error):
        out.append(f"weak:{family}:numeric")
    return out


# --- grouping and matching ----------------------------------------------------------

def _sure(token: str) -> bool:
    return token.split(":", 1)[0] not in PROBABLE


def group(failures: list[dict], probable: bool = True) -> list[list[dict]]:
    """Failures that start as one incident: linked by a shared token and, where
    runs are known, a shared run. Links chain. `probable`: weaker clues count."""
    parent = list(range(len(failures)))

    def top(i):
        while parent[i] != i:
            i = parent[i]
        return i

    for j, b in enumerate(failures):
        for i, a in enumerate(failures[:j]):
            shared = {t for t in set(a["tokens"]) & set(b["tokens"])
                      if probable or _sure(t)}
            if shared and (set(a["runs"]) & set(b["runs"]) or not (a["runs"] or b["runs"])):
                parent[max(top(i), top(j))] = min(top(i), top(j))
    out: dict[int, list[dict]] = {}
    for i, f in enumerate(failures):
        out.setdefault(top(i), []).append(f)
    return list(out.values())


def is_open(rec: dict) -> bool:
    return rec["stage"] not in ("verified", "retired") and not rec["merged_into"]


def shown(f: dict) -> str:
    """The check of a failure, for a person. That of one machine's checkout is a key
    (`lib_behind:alpha@laptop`) whose `@` no page or comment prints, so it is given as
    what Heart said of it and the machine: "alpha: 3 commit(s) behind origin (laptop)"."""
    if f["kind"] != "checkout":
        return f["check"]
    rid, _, place = f["check"].rpartition("@")
    return f"{f['error'] or rid} ({place})"


def _unit_shown(u: dict) -> str:
    """The key of a failure just read, or for a checkout what `shown` gives."""
    return shown(u) if u["kind"] == "checkout" else u["key"]


def names(failures) -> list[str]:
    """`shown` of each check among these failures, once, in the order of the checks."""
    return [words for _, words in sorted({f["check"]: shown(f) for f in failures}.items())]


def _reasons_shown(rec: dict, ids) -> list[str]:
    """Heart's reason ids, those of a checkout as `shown` gives them."""
    words = {e["check"].rpartition("@")[0]: shown(e) for e in rec["failures"].values()
             if e["kind"] == "checkout"}
    return [words.get(i, i) for i in ids]


def _undecided(rec: dict) -> list[str]:
    """Checks a passing run no longer runs. No later run will settle them alone."""
    return [f"{e['check']}: {e['unconfirmed']}" for e in rec["failures"].values()
            if e["unconfirmed"]]


def _open_to_more(rec: dict) -> bool:
    """May a new check join? Not once a repair is recorded or being validated (it
    was judged against the failures the incident had then), nor while a check
    waits for a human: that would hide the new one."""
    return not rec["fixes"] and rec["stage"] != "awaiting-validation" and not _undecided(rec)


def _log(rec: dict, at: str, event: str, **detail) -> bool:
    """Append one history line. The same event of the same moment is one line,
    so applying a reading twice adds nothing."""
    row = {"at": at, "event": event, **{k: v for k, v in detail.items() if v not in ("", [], None)}}
    if row in rec["history"]:
        return False
    rec["history"].append(row)
    return True


def _entry(u: dict) -> dict:
    return {**{k: u[k] for k in ("check", "signature", "error", "project", "kind")},
            "state": "failing", "last_failed": "",
            # `doubted`: start of newer evidence against it than its own listing.
            # `unconfirmed`: a passing run did not run this check.
            "doubted": "", "unconfirmed": "", "runs": [], "evidence": [], "flows": [],
            "cited": [], "reasons": [], "passes": {}}


def _take(rec: dict, u: dict, reading: dict, key: str = "") -> None:
    """Record failure `u` on `rec`, under `key` when it is already held there."""
    key = key or u["key"]
    e = rec["failures"].setdefault(key, _entry(u))
    # What Heart says of a checkout has a count in it, so the newest reading's stands.
    newest = u["kind"] == "checkout" and u["error"] and u["failed_at"] >= e["last_failed"]
    if newest:
        e["error"] = u["error"]
    # The same run read again is not newer evidence, whatever time it is read.
    if not e["last_failed"] or _is_news(u, e):
        e["last_failed"], e["unconfirmed"] = max(e["last_failed"], u["failed_at"]), ""
    for name in ("runs", "evidence", "flows", "cited", "reasons"):
        e[name] = _add(e[name], u[name])
    if e["state"] != "failing" and not any(
            p["created_at"] > e["last_failed"] for p in e["passes"].values()):
        e["state"] = "failing"
    for r in reading["reasons"]:
        if r["check"] in u["reasons"]:
            row = rec["reasons"].setdefault(r["check"], {
                "id": r["id"], "text": r["text"], "repo": r["repo"], "signatures": [],
                "urls": []})
            if newest:
                row["text"] = r["text"]
            row["signatures"] = _add(row["signatures"], [r["signature"]])
            row["urls"] = _add(row["urls"], [r["url"]])
    rec["repos"] = sorted({*rec["repos"], u["project"]} - {""})


def _inherit(entries, old) -> None:
    """What stood against the `old` failures, and the workflows they must pass in,
    stand for the `entries` that take their place."""
    old = list(old)
    for e in entries:
        e["doubted"] = max(e["doubted"], *(max(o["last_failed"], o["doubted"]) for o in old))
        for name in ("flows", "cited"):
            e[name] = _add(e[name], [f for o in old for f in o[name]])


def _replace(rec: dict, keys, units: list[dict], reading: dict) -> None:
    """Swap failures for what turned out to be behind them."""
    keys = sorted(keys)
    old = [rec["failures"].pop(k) for k in keys]
    _log(rec, reading["at"], "refined", was=keys, now=sorted(u["key"] for u in units),
         basis=_guess(units))
    for u in units:
        _take(rec, u, reading)
    _inherit([rec["failures"][u["key"]] for u in units], old)


def _observed(rec: dict, reading: dict, units: list[dict]) -> None:
    rec["last_observed"] = max(rec["last_observed"], reading["at"])
    rec["vantages"] = _add(rec["vantages"], [reading["vantage"]])
    rec["unjudged"] = []
    if not any(h["event"] == "observed" and h["at"] == reading["at"]
               and h.get("vantage") == reading["vantage"] for h in rec["history"]):
        _log(rec, reading["at"], "observed", vantage=reading["vantage"],
             runs=sorted({r for u in units for r in u["runs"]}))


def _guess(units: list[dict]) -> str:
    """What holds these failures together when their messages do not."""
    if len(group(units, probable=False)) < 2:
        return ""
    seen = [t for u in units for t in u["tokens"] if not _sure(t)]
    return "; ".join(sorted({PROBABLE[t.split(":", 1)[0]] for t in seen if seen.count(t) > 1}))


def _open(units: list[dict], reading: dict, previous: dict | None, links: dict) -> dict:
    evidence = sorted({e for u in units for e in u["evidence"]})
    day = max(u["failed_at"] for u in units)[:10]
    # From the evidence alone, so two writers of one reading agree. The previous
    # episode, verified or retired, is in it because a checkout can fall behind
    # twice in a day.
    ident = _hash(sorted(u["key"] for u in units), evidence or [day],
                  previous["incident"] if previous else "",
                  sorted(i for i, why in links.items() if why == RETIRED))
    rec = {KEY: f"hi-{day}-{ident}", "schema": SCHEMA, "stage": "detected", "owner": OWNER,
           "opened_at": reading["at"], "last_observed": reading["at"], "resolved_at": "",
           "vantages": [], "repos": [], "failures": {}, "reasons": {}, "unjudged": [],
           "cause": {}, "question": "", "blocked_on": "", "retired_by": "", "merged_into": "",
           "fixes": [], "tasks": [], "issues": [], "actions": [],
           "links": [{KEY: i, "why": why} for i, why in sorted(links.items())],
           "marks": {"recurring": False, "escalated": False},
           "episode": 1, "episode_of": "", "history": []}
    for u in units:
        _take(rec, u, reading)
    _log(rec, reading["at"], "opened", stage="detected", vantage=reading["vantage"],
         failures=sorted(u["key"] for u in units), basis=_guess(units), links=rec["links"])
    if previous:
        gap = _time(max(u["failed_at"] for u in units)) - _time(previous["resolved_at"])
        rec["episode"], rec["episode_of"] = previous["episode"] + 1, previous[KEY]
        rec["marks"]["recurring"] = gap <= _dt.timedelta(days=RECUR_DAYS)
        _log(rec, reading["at"], "returned", of=previous[KEY], after_days=gap.days)
    _observed(rec, reading, units)
    return rec


def _holder(u: dict, records: list[dict], used: set) -> tuple[dict, str] | None:
    """(incident, the key it holds) for one failure, or None."""
    for rec in records:
        if u["key"] in rec["failures"]:
            return rec, u["key"]
    if _is_bare(u):
        return None  # matched on its run or report signature, in `observe`
    near = [(rec, k) for rec in records for k, e in rec["failures"].items()
            if e["check"] == u["check"] and not _is_bare(e) and k not in used
            and UNKNOWN in (k.rsplit("|", 1)[1], u["key"].rsplit("|", 1)[1])
            and not {k, u["key"]} & {f"{u['check']}|{UNKNOWN_TIMEOUT}"}]
    return near[0] if len(near) == 1 else None


def _is_bare(x: dict) -> bool:
    """Only Heart's sentence, with no failure behind it known yet."""
    return x["kind"] in ("workflow", "sentence") and not x["signature"]


def _related(u: dict, e: dict) -> str:
    """Why a bare reason `u` and a held failure `e` are the same RED:
    "same" (one run or one report signature), "maybe" (only the reason id) or ""."""
    if not set(u["reasons"]) & set(e["reasons"]):
        return ""
    return "same" if set(u["runs"]) & set(e["runs"]) else "maybe"


def _is_news(u: dict, e: dict) -> bool:
    """Listed on a run already known is old news; on another one it is not."""
    return not u["evidence"] or bool(set(u["evidence"]) - set(e["evidence"]))


def observe(records: list[dict], reading: dict, blocked_ids=frozenset()) -> dict:
    """Apply one reading: `{"records", "changed", "actions"}`. Pure: the input
    records are not touched. `blocked_ids` are ids held by rows this version
    cannot read; an incident is never written over one."""
    recs = copy.deepcopy(records)
    live = sorted(filter(is_open, recs), key=lambda r: (r["opened_at"], r[KEY]))
    before = {r[KEY]: copy.deepcopy(r) for r in recs}
    actions: list[dict] = []
    matched: dict[str, list[dict]] = {}   # incident id → the failures it took
    left: list[dict] = []
    fresh: list[dict] = []                # the incidents this reading opened
    kin: dict[str, str] = {}              # new failure → the incident it may not join

    def act(what, rec, detail=""):
        actions.append({"action": what, "incident": rec[KEY] if rec else "", "detail": detail})

    def join(rec, units):
        """New checks in an incident that exists: never without saying so."""
        for u in units:
            _take(rec, u, reading)
        matched.setdefault(rec[KEY], []).extend(units)
        act("joined", rec, ", ".join(sorted(map(_unit_shown, units))))

    for problem in reading["problems"]:
        act("unreadable", None, problem)

    # 1. Each failure goes to the incident that holds it. Keys the reading lists
    #    are taken, so an unknown error cannot take the place of a known one.
    used = {u["key"] for u in reading["failures"]}
    for u in reading["failures"]:
        hit = _holder(u, live, used)
        if hit is None:
            left.append(u)
            continue
        rec, key = hit
        if key != u["key"] and u["signature"]:  # the error is known now
            _replace(rec, [key], [u], reading)
            key = u["key"]
        _take(rec, u, reading, key)
        used.add(key)
        matched.setdefault(rec[KEY], []).append(u)

    left, old = _not_already_closed(left, recs)
    for u, rec in old:
        act(f"already {rec['stage']}", rec,
            f"{_unit_shown(u)}: Heart still lists evidence from {u['failed_at']}")

    # 2. A reason with no failure list, for a RED that incidents already own.
    for u in [u for u in left if _is_bare(u)]:
        report = u["report_signature"]
        same, maybe = [], []
        for rec in live:
            signatures = _signatures(rec, u["reasons"])
            links = {_related(u, e) for e in rec["failures"].values()} - {""}
            if links and ("same" in links or (report and report in signatures)):
                same.append(rec)
            elif links and not (report and signatures) and not _undecided(rec):
                maybe.append(rec)
        for rec in same:
            for e in rec["failures"].values():
                if _related(u, e) and e["state"] == "failing":
                    if u["evidence"] and _is_news(u, e):
                        e["last_failed"], e["unconfirmed"] = max(
                            e["last_failed"], u["failed_at"]), ""
                    for name in ("runs", "evidence", "flows", "cited"):
                        e[name] = _add(e[name], u[name])
            matched.setdefault(rec[KEY], []).append(u)
        bare = next((r for r in maybe if _all_bare(r) and _open_to_more(r)), None)
        if not same and bare and report:
            # The first detail about a RED that was only a sentence until now.
            _replace(bare, bare["failures"], [u], reading)
            join(bare, [u])
        elif not same:
            for rec in maybe:
                if _log(rec, reading["at"], "listed", vantage=reading["vantage"],
                        basis="same Heart reason; the reading does not say which failure"):
                    act("unconfirmed", rec, u["check"])
        if same or maybe:
            left.remove(u)

    # 3. A new failure with the same error as one an incident just took joins it,
    #    or, when that incident's repair is in hand, opens beside it.
    for members in group(reading["failures"], probable=False):
        owners = [r for r in live if any(u in members for u in matched.get(r[KEY], []))]
        new = [u for u in members if u in left]
        if not owners or not new:
            continue
        owner = next(filter(_open_to_more, owners), None)
        if owner:
            for u in new:
                left.remove(u)
            _log(owner, reading["at"], "joined", failures=sorted(u["key"] for u in new))
            join(owner, new)
        else:
            kin.update({u["key"]: owners[0][KEY] for u in new})

    # 4. Failures behind a RED that was only a sentence until now fill its incident.
    groups = group(left)
    for rec in [r for r in live if _all_bare(r) and r[KEY] not in matched]:
        fine = [g for g in groups if not _is_bare(g[0])
                and any(_fills(u, rec, reading) for u in g)]
        placed = next((r for r in live if r[KEY] in matched and any(
            _fills(u, rec, reading) for u in matched[r[KEY]] if not _is_bare(u))), None)
        if fine:
            _replace(rec, rec["failures"], fine[0], reading)
            join(rec, fine[0])
            groups.remove(fine[0])
        elif placed:
            _inherit([placed["failures"][u["key"]] for u in matched[placed[KEY]]
                      if u["key"] in placed["failures"]], rec["failures"].values())
            rec["merged_into"] = placed[KEY]
            _log(rec, reading["at"], "merged", into=placed[KEY])
            act("merge", rec, placed[KEY])

    # 5. What is left is new, or the return of something verified.
    for units in groups:
        links = {r[KEY]: "same check, different error" for r in live for e in r["failures"].values()
                 if any(e["check"] == u["check"] and not _is_bare(u) for u in units)}
        links.update({kin[u["key"]]: "same error, after its repair was recorded"
                      for u in units if u["key"] in kin})
        links.update({r[KEY]: RETIRED for r in recs for u in units
                      if r["stage"] == "retired" and u["key"] in r["failures"]})
        rec = _open(units, reading, _previous(units, recs), links)
        if rec[KEY] in blocked_ids or rec[KEY] in before:
            act("refused", rec, "that id is already in the record and cannot be updated")
            continue
        recs.append(rec)
        fresh.append(rec)
        matched[rec[KEY]] = units
        act("open", rec, summary(rec)["failing"])
        for link in rec["links"]:
            act("linked", rec, f"{link[KEY]}: {link['why']}")

    flows = {f"the workflow of run {r}": _flow(row) for r, row in reading["runs"].items()
             if _flow(row)}
    for rec in live:
        if rec[KEY] in matched:
            _observed(rec, reading, matched[rec[KEY]])
        else:
            _absence(rec, reading, act)
        _coverage(rec, reading, act)
    for rec in live + fresh:  # a new incident too: its reading may hold a later failure
        for e in rec["failures"].values():  # a cited run may be described only now
            e["cited"] = _add([], [flows.get(c, c) for c in e["cited"]])
            e["flows"] = _add(e["flows"], [c for c in e["cited"] if "/" in c])
        doubts = _doubt(rec, reading["attempts"], reading, reading["at"])
        if doubts:
            _log(rec, reading["at"], "doubted", checks=doubts)
    changed = [r[KEY] for r in recs if before.get(r[KEY]) != r]
    opened = {a["incident"] for a in actions if a["action"] == "open"}
    for rec in recs:
        if rec[KEY] in matched and rec[KEY] not in opened and rec[KEY] in changed:
            act("observe", rec, f"{len(matched[rec[KEY]])} of {len(rec['failures'])} "
                                "failure(s) listed")
    return {"records": recs, "changed": changed, "actions": actions}


def _all_bare(rec: dict) -> bool:
    return all(map(_is_bare, rec["failures"].values()))


def _signatures(rec: dict, checks) -> set[str]:
    """The report signatures this incident has seen under these Heart reasons."""
    return {s for c in checks for s in (rec["reasons"].get(c) or {}).get("signatures", [])}


def _fills(u: dict, rec: dict, reading: dict) -> bool:
    """Is `u` a failure behind the bare reason `rec` was opened for? Yes in the
    same run or under the same report signature; also when that reason never
    carried anything that tells one failure from another, unless a repair is
    already recorded for it."""
    now = {r["signature"] for r in reading["reasons"] if r["check"] in u["reasons"]}
    for e in rec["failures"].values():
        link, held = _related(u, e), _signatures(rec, e["reasons"])
        if link == "same" or (link and _open_to_more(rec) and (not held or held & now)):
            return True
    return False


def _not_already_closed(units, recs):
    """(units still to place, [(unit, incident)] that a pass or a human already
    answered). Heart can go on citing an old run after either."""
    fresh, old = [], []
    for u in units:
        for rec in (r for r in recs if r["stage"] in ("verified", "retired")
                    and u["key"] in r["failures"]):
            e, ended = rec["failures"][u["key"]], rec["resolved_at"] or rec["history"][-1]["at"]
            if (not _is_news(u, e) if u["evidence"] else u["failed_at"] <= ended) or (
                    rec["stage"] == "verified" and any(
                        p["created_at"] > u["failed_at"] for p in e["passes"].values())):
                old.append((u, rec))
                break
        else:
            fresh.append(u)
    return fresh, old


def _previous(units, recs) -> dict | None:
    """The verified incident these failures are the return of. A bare reason
    names no failure, so nothing says it is the same one again."""
    keys = {u["key"] for u in units if not _is_bare(u) or u["report_signature"]}
    return max((r for r in recs if r["stage"] == "verified" and keys & r["failures"].keys()),
               key=lambda r: (r["resolved_at"], r[KEY]), default=None)


def _coverage(rec: dict, reading: dict, act) -> None:
    """Note failures that a newer run of the same workflow no longer lists. It
    is a clue, not a pass: the check may not have run."""
    detailed = [reading["runs"][r] for u in reading["failures"] if not _is_bare(u)
                for r in u["runs"] if r in reading["runs"]]
    listed = {u["check"] for u in reading["failures"]}
    gone = sorted(k for k, e in rec["failures"].items()
                  if e["state"] == "failing" and e["check"] not in listed
                  and any(_flow(r) in e["flows"] and r["created_at"] > e["last_failed"]
                          and r["completed_at"] for r in detailed))
    if gone and not reading["stale"]:
        for k in gone:
            rec["failures"][k]["state"] = "not listed"
        left = sorted(k for k, e in rec["failures"].items() if e["state"] == "failing")
        _log(rec, reading["at"], "coverage", not_listed=gone, still_failing=left)
        act("partial recovery", rec, f"{len(gone)} no longer listed, {len(left)} still failing")


def _covers(entry: str, rid: str) -> bool:
    """Heart's rule (`verdict_history.covers`): an unobserved id also stands for
    every id that extends it."""
    return rid == entry or rid.startswith((entry + ":", entry + "~"))


def _heart_says(rec: dict, reading: dict) -> tuple[str, list[str]]:
    """("unseen" | "unjudged" | "listed" | "clear", ids): what a reading says of
    the reasons this incident was opened for."""
    if any(e["kind"] == "checkout" for e in rec["failures"].values()) and \
            not (reading["placed"] and reading["vantage"] in rec["vantages"]):
        return "unseen", []
    if reading["at"] < max([rec["last_observed"], *(h["at"] for h in rec["history"]
                                                    if h["event"] == "not judged")]):
        return "unseen", []  # an older reading cannot answer a newer one
    ids = sorted({r["id"] for r in rec["reasons"].values()})
    unjudged = [i for i in ids if any(_covers(x, i) for x in reading["unjudged"])]
    if unjudged:
        return "unjudged", unjudged
    if any(r["check"] in rec["reasons"] for r in reading["reasons"]):
        return "listed", []
    if reading["stale"] or not reading["complete"] or not ids:
        return "unseen", []
    return "clear", ids


def _absence(rec: dict, reading: dict, act) -> None:
    """An open incident the reading did not show. The stage never moves here."""
    says, ids = _heart_says(rec, reading)
    if says == "unjudged" and rec["unjudged"] != ids:
        rec["unjudged"] = ids
        _log(rec, reading["at"], "not judged", reasons=ids, vantage=reading["vantage"])
        act("not judged", rec, ", ".join(_reasons_shown(rec, ids)))
    elif says in ("listed", "clear") and not reading["stale"]:
        rec["unjudged"] = []


# --- stages and evidence -------------------------------------------------------------

def _name(fix: dict) -> str:
    return f"{fix.get('repo')}#{fix.get('number')}"


def _fix_problem(rec: dict, run: dict) -> str:
    """Why `run` does not test every fix recorded now, or ""."""
    for fix in rec["fixes"]:
        merged = _stamp(fix.get("merged_at"))
        if not merged:
            return f"{_name(fix)} is not merged"
        if run["created_at"] < merged:
            return f"run {run['run']} started before {_name(fix)} merged"
        if _name(fix) not in run["contains"]:
            return f"run {run['run']} is not shown to contain {_name(fix)}"
    return ""


def _said(run: dict, check: str) -> str:
    """A run's result for this check. An install check named with its package index
    and one named without may be the same: a failure of either counts."""
    def bare(name):
        return re.sub(r"^([^:]+):[^:/]+:([^:/]+)$", r"\1:\2", name)
    said = run["checks"].get(check, "")
    return said if _failed(said) else next(
        (v for k, v in run["checks"].items() if _failed(v) and bare(k) == bare(check)
         and bare(check) in (k, check)), said)


def _against(e: dict, runs: list[dict], reading: dict | None) -> tuple[str, str, str]:
    """(time, in words, last known time) of the newest evidence against a held
    failure, from all there is: what the record holds, every run, and what the
    reading lists. What cannot be placed in time counts as newer than any pass
    (`NEVER`); the last known time is the newest that any of it does give."""
    found, known = [(e["last_failed"], ""), (e["doubted"], "")], []
    for run in runs:
        said, flow = _said(run, e["check"]), _flow(run)
        ended = run["conclusion"] != "success" and (run["conclusion"] or run["completed_at"])
        if _failed(said):
            what = f"has it as {said}"
        elif ended and said not in PASSED and (flow in e["flows"] or not (flow and e["flows"])):
            what = f"ended {run['conclusion'] or 'without a result'} and does not say it passed"
        else:
            continue
        placed = run["run"] and run["created_at"] and run["completed_at"]
        found.append((run["created_at"] if placed else NEVER,
                      f"run {run['run'] or 'unknown'} {what}"
                      + ("" if placed else ", and its id or times are missing")))
        known += [run["created_at"], run["completed_at"]] if not placed else []
    for u in reading["failures"] if reading else []:
        if (u["check"] == e["check"] or (_is_bare(u) and _related(u, e))) and _is_news(u, e):
            found.append((u["failed_at"],
                          f"the reading of {reading['at']} lists it with newer evidence"))
    known += [when for when, _ in found if when != NEVER]
    return *max(found, key=lambda f: f[0]), max(known)


def _not_clear(rec: dict, e: dict, reading: dict | None) -> list[str]:
    """The places that saw this incident and do not show failure `e` gone, with why.
    One place speaks for itself only, so each needs a reading: `reading`, or one of
    its `others`, which are readings of other places made for the same pass."""
    found, out = [reading, *reading.get("others", [])] if reading else [], []
    for place in rec["vantages"]:
        r = next((r for r in found if r["vantage"] == place), None)
        says = _heart_says(rec, r)[0] if r else ""
        if not r or says != "clear" or r["at"] <= e["last_failed"]:
            out.append(f"the {place} (" + (
                "not read" if not r else "it still lists it" if says == "listed" else
                "its reading is stale" if r["stale"] else "its reading does not answer") + ")")
    return out


def _weigh(rec: dict, key: str, runs: list[dict], now: str, reading: dict | None) -> dict:
    """Is this failure shown to be gone? One rule: take the newest evidence against
    it, and require a named pass, in every workflow Heart cites it in, that
    started strictly later and contains every fix. `missing` says what lacks."""
    e = rec["failures"][key]
    out = {"passes": {}, "against": "", "why": "", "unconfirmed": "", "missing": ""}
    if e["kind"] in BY_READING:
        lacking = _not_clear(rec, e, reading)
        if lacking:
            out["why"] = "needs a newer full reading without it from " + " and from ".join(lacking)
            out["missing"] = f"{shown(e)}: {out['why']}"
        return out
    against, out["why"], _ = _against(e, runs, reading)
    out["against"] = against
    out["passes"] = {f: p for f, p in e["passes"].items()
                     if p["created_at"] > against and not _fix_problem(rec, p)}
    for run in sorted(runs, key=lambda r: r["created_at"]):
        said, flow, name = _said(run, e["check"]), _flow(run), f"run {run['run']}"
        if not (run["run"] and run["conclusion"] == "success" and flow in e["flows"]
                and run["created_at"] > against and run["completed_at"]
                and run["completed_at"] <= now):
            continue
        if run["contains"] is True:
            run = {**run, "contains": [_name(f) for f in rec["fixes"]]}
        if said in PASSED or (e["kind"] == "workflow" and not said):
            out["why"] = _fix_problem(rec, run)
            if not out["why"]:
                out["passes"][flow] = {k: run[k] for k in (
                    "run", "url", "created_at", "completed_at", "contains")}
        elif said or run["checks"]:
            out["why"] = out["unconfirmed"] = f"{name} passed " + (
                f"with it {said}" if said else "and does not list it")
        else:
            out["why"] = f"{name} passed, but its per-check results are not given"
    lacking = [f for f in e["cited"] if f not in out["passes"]]
    if out["passes"] and not lacking:
        return {**out, "unconfirmed": ""}
    where = " and ".join(lacking or e["flows"]) or "(its workflow is not known)"
    out["missing"] = (f"{key}: not confirmed by a completed passing run of {where} newer than "
                      f"{against if against != NEVER else 'evidence without a time'}"
                      + (" containing every fix" if rec["fixes"] else "")
                      + (f" ({out['why']})" if out["why"] else ""))
    return out


def _doubt(rec: dict, runs: list[dict], reading: dict | None, at: str) -> dict[str, str]:
    """Keep on `rec` the newest evidence against each failure, so that it still
    counts when nobody passes it in again. Returns what is new, in words."""
    new = {}
    for k, e in rec["failures"].items():
        if e["kind"] in BY_READING:
            continue
        against, why, known = _against(e, runs, reading)
        against = max(at, known) if against == NEVER else against
        listed = max((r["created_at"] for r in runs if _failed(_said(r, e["check"]))), default="")
        if against > max(e["last_failed"], e["doubted"]):
            e["doubted"], new[k] = against, why
            if e["state"] == "passed":
                e["state"] = "failing"
        # A run that lists the check as failed is more than a doubt.
        e["last_failed"] = max(e["last_failed"], listed)
    return new


def missing_evidence(rec: dict, runs, now, reading: dict | None = None) -> list[str]:
    """Everything that stops `rec` being called verified; [] when nothing does."""
    rows, now = _runs(runs) + (reading or {}).get("attempts", []), _stamp(now)
    why = [f"the reading could not be read whole: {p}" for p in (reading or {}).get("problems", [])]
    says, ids = _heart_says(rec, reading) if reading else ("unseen", [])
    why += [f"Heart could not judge {i}" for i in _reasons_shown(
        rec, rec["unjudged"] if says == "unseen" else ids if says == "unjudged" else [])]
    why += [f"{_name(f)} is not merged" for f in rec["fixes"] if not _stamp(f.get("merged_at"))]
    return why + [w for k in sorted(rec["failures"])
                  if (w := _weigh(rec, k, rows, now, reading)["missing"])]


def record_passes(rec: dict, runs, now, reading: dict | None = None) -> dict:
    """`rec` with what these runs show of each check: passed, failed again, or
    not run at all. The stage does not move: some checks passing is a partial
    recovery, never `verified`."""
    rec, stamp = copy.deepcopy(rec), _stamp(now)
    rows = _runs(runs) + (reading or {}).get("attempts", [])
    seen = {k: _weigh(rec, k, rows, stamp, reading) for k in rec["failures"]}
    again, done, unrun = _doubt(rec, rows, reading, stamp), [], {}
    for k, e in rec["failures"].items():
        passed, asked = not seen[k]["missing"], seen[k]["unconfirmed"]
        if passed and e["state"] != "passed":
            done.append(k)
        elif asked and asked != e["unconfirmed"]:
            unrun[k] = asked
        e.update(passes=seen[k]["passes"], unconfirmed="" if passed else asked or (
            "" if k in again else e["unconfirmed"]))
        e["state"] = "passed" if passed else "failing" if e["state"] == "passed" else e["state"]
    if done:
        _log(rec, stamp, "passed", checks=sorted(done), runs=sorted(
            {p["run"] for k in done for p in rec["failures"][k]["passes"].values()}),
            still_failing=sorted(k for k, e in rec["failures"].items() if e["state"] != "passed"))
    if again:
        _log(rec, stamp, "doubted", checks=again)
    if unrun:
        _log(rec, stamp, "not confirmed", checks=unrun)
    return rec


def _check_field(name: str, value) -> None:
    text = isinstance(value, str) and value.strip()
    if name == "cause":
        ok = isinstance(value, dict) and str(value.get("text") or "").strip() \
            and value.get("status") in ("established", "probable")
        need = "a text and a status, established or probable"
    elif name == "fixes":
        ok = value and not _misfit(value, _ROW["fixes"])
        need = "a list of {repo, number, merged_at}"
    elif name == "retired_by":
        ok = text and text.lower() not in (OWNER, "human", "nobody", "unknown")
        need = "the name of a person"
    elif name in ("tasks", "issues", "actions"):
        ok, need = isinstance(value, list), "a list"
    else:
        ok, need = text, "a text"
    if not ok:
        raise IncidentError(f"{name}: needs {need}")


def move(rec: dict, to: str, now, why: str, *, runs=(), reading: dict | None = None,
         **fields) -> dict:
    """`rec` one stage on. Raises `IncidentError` on a move the table does not
    list, or one without its evidence. `why` goes in the history. `retired` ends
    an incident no run can answer, by the person named in `retired_by`; it is not
    a recovery and has no `resolved_at`."""
    rec, fields = copy.deepcopy(rec), _clean(fields)
    if rec["merged_into"]:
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
    if need and not (fields if to == "retired" else rec).get(need):
        raise IncidentError(f"{rec[KEY]}: {to} needs {need}")
    if to in ("awaiting-validation", "verified"):
        waiting = [_name(f) for f in rec["fixes"] if not _stamp(f.get("merged_at"))]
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
    if fixes or not rec["fixes"]:  # the last one may be taken away: closed unmerged
        _check_field("fixes", fixes)
    rec["fixes"], rec["owner"] = fixes, _clean(owner.strip()) or rec["owner"]
    for e in rec["failures"].values():  # a pass that did not test this list is no pass
        kept = {f: p for f, p in e["passes"].items() if not _fix_problem(rec, p)}
        if e["state"] == "passed" and kept != e["passes"]:
            e["state"] = "failing"
        e["passes"] = kept
    _log(rec, _stamp(now), "fixes", fixes=fixes, owner=owner and rec["owner"])
    return rec


def annotate(rec: dict, now, **fields) -> dict:
    """`rec` with its owner, tasks, issues or cause brought up to date, and nothing
    moved. An empty value, or one it has already, changes nothing."""
    rec, fields = copy.deepcopy(rec), _clean(fields)
    new = {k: v for k, v in fields.items() if v and v != rec.get(k)}
    for name, value in new.items():
        if name not in ("owner", "tasks", "issues", "cause"):
            raise IncidentError(f"{name}: not a field that can be noted")
        _check_field(name, value)
        rec[name] = value
    if new:
        _log(rec, _stamp(now), "noted", **new)
    return rec


def escalate(rec: dict, now, why: str) -> dict:
    """A mark, not a stage: the incident stays where it is."""
    rec = copy.deepcopy(rec)
    rec["marks"]["escalated"] = True
    _log(rec, _stamp(now), "escalated", why=_clean(why))
    return rec


def split(rec: dict, keys, now, why: str) -> tuple[dict, dict]:
    """(`rec` without the failures `keys`, a linked incident holding them): for
    failures opened together that turn out to have separate causes. Both keep the
    history so far. The new one starts at `detected` with no cause and no fix."""
    rec, keys = copy.deepcopy(rec), sorted(set(keys))
    if not is_open(rec):
        raise IncidentError(f"{rec[KEY]}: only an open incident can be split")
    if not keys or set(keys) - set(rec["failures"]) or len(keys) == len(rec["failures"]):
        raise IncidentError(f"{rec[KEY]}: a split takes some of its failures, not all or others")
    if not str(why or "").strip():
        raise IncidentError(f"{rec[KEY]}: a split needs its evidence in words")
    new = {**copy.deepcopy(rec), KEY: f"{rec[KEY][:13]}-{_hash('split', rec[KEY], keys)}",
           "stage": "detected", "owner": OWNER, "cause": {}, "question": "", "blocked_on": "",
           "fixes": [], "tasks": [], "issues": [], "actions": [],
           "links": [{KEY: rec[KEY], "why": "split from it"}]}
    new["failures"] = {k: rec["failures"].pop(k) for k in keys}
    rec["links"].append({KEY: new[KEY], "why": "split out of it"})
    for part, other in ((rec, new), (new, rec)):
        held = {c for e in part["failures"].values() for c in e["reasons"]}
        part["reasons"] = {c: r for c, r in part["reasons"].items() if c in held}
        part["repos"] = sorted({e["project"] for e in part["failures"].values()} - {""})
        _log(part, _stamp(now), "split", other=other[KEY], took=keys, stage=part["stage"],
             why=_clean(why.strip()))
    return rec, new


# --- the record on disk ----------------------------------------------------------------

_TIME, _WHEN = "a time", "a time or empty"
_LINES = [str]
#: What a row must have to be used. A list holds items of its one entry, `*` is
#: any key. A row that does not fit is reported, not guessed at.
_ROW = {
    **dict.fromkeys(("stage", "owner", "question", "blocked_on", "retired_by", "merged_into",
                     "episode_of"), str),
    "opened_at": _TIME, "last_observed": _TIME, "resolved_at": _WHEN,
    "episode": int, "marks": dict, "cause": dict, "vantages": _LINES, "repos": _LINES,
    "unjudged": _LINES, "links": [{KEY: str, "why": str}],
    "fixes": [{"repo": str, "number": int}], "history": [{"at": _TIME, "event": str}],
    "reasons": {"*": {"id": str, "text": str, "signatures": _LINES, "urls": _LINES}},
    "failures": {"*": {
        **dict.fromkeys(("check", "signature", "error", "project", "state", "kind",
                         "unconfirmed"), str),
        "last_failed": _TIME, "doubted": _WHEN,
        **dict.fromkeys(("runs", "evidence", "flows", "cited", "reasons"), _LINES),
        "passes": {"*": {"run": str, "created_at": _TIME, "completed_at": _TIME,
                         "contains": _LINES}}}}}


def _misfit(value, shape, name: str = "") -> str:
    """The first place `value` does not have `shape`, or ""."""
    if shape in (_TIME, _WHEN):
        ok = isinstance(value, str) and (_stamp(value) == value if value else shape is _WHEN)
        return "" if ok else name
    if isinstance(shape, type):
        return "" if isinstance(value, shape) else name
    if not isinstance(value, type(shape)):
        return name
    parts = enumerate(value) if isinstance(shape, list) else value.items() if "*" in shape \
        else ((k, value.get(k)) for k in shape)
    inner = shape[0] if isinstance(shape, list) else shape.get("*")
    return next((bad for k, v in parts
                 if (bad := _misfit(v, inner or shape[k], f"{name}.{k}".strip(".")))), "")


def _row_problem(row) -> str:
    if not isinstance(row, dict):
        return "not a JSON object"
    if row.get("schema") != SCHEMA:
        return f"schema {row.get('schema')!r}, this version reads {SCHEMA}"
    if not (isinstance(row.get(KEY), str) and row[KEY] and _clean(row[KEY]) == row[KEY]):
        return "no usable incident id"
    bad = _misfit(row, _ROW)
    if bad:
        return f"missing or wrong: {bad}"
    if row["stage"] not in STAGES:
        return f"unknown stage {row['stage']!r}"
    if not row["failures"] or not row["history"]:
        return "no failures or no history"
    if (row["stage"] == "verified") != bool(row["resolved_at"]):
        return "verified at no time, or resolved without it"
    return "retired by nobody" if row["stage"] == "retired" and not row["retired_by"] else ""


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


PASS_H = 24            # a stored next step is out of date after this


def _told(rec: dict) -> dict:
    """The next step that the recovery pass stored with its time, or {}."""
    told = rec["next"] if isinstance(rec.get("next"), dict) else {}
    return told if is_open(rec) and told.get("step") and _stamp(told.get("at")) else {}


def summary(rec: dict) -> dict[str, str]:
    """What a reader needs of one incident, as short texts."""
    asked, told = _undecided(rec) if is_open(rec) else [], _told(rec)
    failing = [e for e in rec["failures"].values() if e["state"] == "failing"]
    checks = names(failing or rec["failures"].values())
    marks = [m for m in ("recurring", "escalated") if rec["marks"].get(m)]
    stage = f"merged into {rec['merged_into']}" if rec["merged_into"] else rec["stage"]
    return {"incident": rec[KEY], "stage": " ".join([stage, *(f"({m})" for m in marks)]),
            "opened": rec["opened_at"], "last seen": rec["last_observed"],
            "owner": rec.get("owner") or "nobody",
            "failing": f"{len(failing)} of {len(rec['failures'])}: {checks[0] if checks else '-'}"
            + (f" and {len(checks) - 1} more" if len(checks) > 1 else ""),
            "cause": (rec.get("cause") or {}).get("text") or "not known",
            # This text is read long after it is written, so it says until when it holds.
            "next": told and f"As of {_stamp(told['at'])} (out of date {PASS_H} h later, then run "
            f"/shift --recovery): {told.get('facts') or ''} {told['step']}"
            or rec.get("question") or rec.get("blocked_on")
            or (f"needs a human: {asked[0]}" + (
                f" and {len(asked) - 1} more" if len(asked) > 1 else "") if asked else "")
            or ("none" if rec["merged_into"] else NEXT_STEP[rec["stage"]])}


def ops(records: list[dict], changed, base: list[dict], main: str) -> list[dict]:
    """The Mind-writer ops for the changed incidents: the row and its page line.

    `base` is the rows the change started from and `main` the text of the record
    as it is on main now. The writer replaces a row whole, so if someone changed
    one of these since, writing would lose their stage and history: this raises
    and returns no op. Start again from main, and commit at once after. A row that
    `parse` would refuse is refused here too."""
    there, problems = parse(main)
    was, now = ({r[KEY]: r for r in rows} for rows in (base, there))
    unread, out, clash = unreadable_ids(there, problems), [], []
    for rec in (r for r in records if r[KEY] in set(changed)):
        row = _clean(rec)
        if _row_problem(row):
            raise IncidentError(f"{row[KEY]}: not a valid row: {_row_problem(row)}")
        if now.get(row[KEY]) == row:
            continue  # another writer of the same reading got there first
        if row[KEY] in unread or now.get(row[KEY]) != was.get(row[KEY]):
            clash.append(row[KEY])
        cells = [html.escape(re.sub(r"[|\s]+", " ", str(v)).strip()[:600 if k == "next" else 160],
                             quote=False) for k, v in summary(row).items()]
        out += [{"op": "jsonl-upsert", "path": JSONL, "key": KEY, "row": row},
                {"op": "table-upsert", "path": PAGE, "key": row[KEY],
                 "row": "| " + " | ".join(cells) + " |", "header": PAGE_HEADER}]
    if clash:
        raise IncidentError(f"changed on main since they were read: {', '.join(clash)}")
    return out


# --- `batch incidents` --------------------------------------------------------------------

def _print_problems(problems) -> None:
    for p in problems:
        print(f"line {p['line']} not read ({p['why']}); it is kept as it is")


def main(argv: list[str], default_mind: Path) -> int:
    """`batch incidents [--json] [--mind DIR] [--replay FILE | --diagnose [--reading FILE]]`.
    Read-only.
    Exit 0, 1 when a row or part of the reading cannot be read, 2 usage, 4 no Mind."""
    ap = argparse.ArgumentParser(prog="batch incidents", description=(
        "List the Heart incidents, or show what a saved reading would do. Writes nothing."))
    ap.add_argument("--mind", type=Path, default=default_mind)
    ap.add_argument("--json", action="store_true", dest="as_json")
    ap.add_argument("--replay", type=Path, metavar="FILE",
                    help="a saved Heart document with `reasons_detail`, and `failures` "
                         "and `runs` if known; judged as it was when written")
    ap.add_argument("--diagnose", action="store_true",
                    help="read the evidence behind Heart's published RED from GitHub and say "
                         "what probably caused it; prints only")
    ap.add_argument("--reading", type=Path, metavar="FILE",
                    help="with --diagnose: use this saved evidence (what `--diagnose --json` "
                         "printed) and read nothing else")
    a = ap.parse_args(argv)
    if a.reading and not a.diagnose:
        ap.error("--reading goes with --diagnose")
    if not a.mind.is_dir():
        print(f"batch incidents: no PyAutoMind at {a.mind}", file=sys.stderr)
        return 4
    try:
        text = (a.mind / JSONL).read_text(encoding="utf-8", errors="replace")
    except FileNotFoundError:
        text = ""
    records, problems = parse(text)
    if a.diagnose:
        import _diagnose  # heart-recovery phase 4
        return _diagnose.command(a, records)
    if a.replay is None:
        if a.as_json:
            print(json.dumps({"incidents": records, "problems": problems}, indent=2))
        else:
            print(f"{sum(map(is_open, records))} open, {len(records)} in the record")
            for rec in sorted(records, key=lambda r: (not is_open(r), r["opened_at"], r[KEY])):
                (_, name), (_, stage), *rest = summary(rec).items()
                print(f"\n{name}  {stage}\n" + "\n".join(f"  {k}: {v}" for k, v in rest))
            _print_problems(problems)
        return 1 if problems else 0
    try:
        doc = json.loads(a.replay.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError) as exc:
        print(f"batch incidents: cannot read {a.replay} ({exc})", file=sys.stderr)
        return 2
    doc = doc if isinstance(doc, dict) else {}
    reading = read(doc, doc.get("observed_at") or doc.get("ts"))
    if not reading["at"]:
        print("batch incidents: the reading has no time (`ts`)", file=sys.stderr)
        return 2
    res = observe(records, reading, unreadable_ids(records, problems))
    writes = ops(res["records"], res["changed"], records, text)
    if a.as_json:
        print(json.dumps({"actions": res["actions"], "ops": writes, "problems": problems},
                         indent=2))
    else:
        print(f"Reading of {reading['at']} from the {reading['vantage']}: "
              f"{len(reading['reasons'])} RED reason(s), {len(reading['failures'])} failure(s)"
              + (", stale" if reading["stale"] else ""))
        for act in res["actions"]:
            print(f"- {act['action']} {act['incident'] or 'in the reading'}: {act['detail']}")
        if not res["actions"]:
            print("- nothing to do")
        print(f"Dry run: {len(writes)} op(s), none written.")
        _print_problems(problems)
    return 1 if problems or reading["problems"] else 0
