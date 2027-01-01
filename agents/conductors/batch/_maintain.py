"""Maintenance finding adapters — Phase 14.1 (PyAutoBrain#731), with the
hygiene and timing sources of Phase 14.5 (PyAutoBrain#739). Read-only.

One `Finding` shape over six sources of "something on main needs fixing":

- the no-run census (Heart's `no_run_census.json`, the board's
  `performance.no_run`, and the board's `no_run_census` monitoring rows — all
  one source, one key shape): a parked or slow workspace script;
- the Heart monitoring inventory (the board's `monitoring.findings`);
- the Heart release verdict, through `_green.classify` (one filing path —
  `_green` is reused, never changed);
- the hygiene ledger (`board/_hygiene_ledger.py`, 14.0): the latest day's
  per-finding keys, gated PER MODE — each mode is its own source
  (`hygiene:<mode>`), so a partial mode is never filed or cleared while a
  complete one is;
- slowed CI timings: only the gate, script and unit-test rows Heart itself
  flags (warn/slowed/red), never `hygiene ci`'s raw ranking. Since M3b
  (PyAutoBrain#774) also Heart's absolute budgets (`performance.over_budget`,
  M3a): `slow:<unit|gate|script>:<repo>:<test file|workflow|entry>` and
  `timing:import:<repo>:<pkg>` (which also takes Heart's import regressions),
  a regression of an over-budget target folded into its `slow:` finding, and
  the dev-box `script_timing` / `workspace_testmode_timing` rows as
  `timing:script:` keys. A budget-incomplete repo/leg never closes its
  `slow:` keys (`carried_keys`);
- CLI noise (M7d, PyAutoBrain#784): Heart's advisory `performance.noise` block
  (M7c), one `judge` finding per `noise:<repo>:<warncls>:<module>:<msg>` key.
  A repo Heart lists as missing (or did not read) files and closes nothing,
  and a repo with more keys than the block shows never closes its keys
  (`read_carries`). A row matching the reviewed expected-message list
  (`noise_expected.yaml`, PyAutoBrain#791: a message the code emits on
  purpose) is dropped before it is keyed and counted as "expected: N"; each
  entry carries a `why` and lands by a reviewed PR, and a malformed list
  makes the noise read UNREAD (fail closed: nothing filed, nothing closed).

Each finding carries a STABLE key, so two reads of the same board — or two
boards whose only difference is a run id — give the same keys, and the same
defect has one key whichever source reports it. That key is what slice 14.2
will write into a prompt and dedupe against.

`batch maintain --dry-run` prints them; `batch maintain --file --mind <path>`
hands them to the 14.2 writer (`_maintain_write.file_findings`), which files
sized draft prompts into that Mind (a linked worktree or a non-git directory,
never the shared checkout) and keeps `maintain.json`. It is run by hand (and
later by the 14.3 filing step); the watcher's tick never reads Heart and never
calls this. The adapters and loaders here write nothing.

A read that failed never looks like all-clear: every requested source reports
`ok`, `stale` and `partial`, and the CLI exits 3 when any requested source was
not read. 14.2 must never file from, or clear keys for, an unread or stale
source, and never clear keys from a partial one.

The adapters are pure functions of already-loaded data; the loaders read
local files first, else the published board, and say how old what they read is.
"""

from __future__ import annotations

import argparse
import dataclasses
import datetime as _dt
import gzip
import http.client
import json
import os
import re
import sys
import urllib.error
import urllib.request
import zlib
from pathlib import Path

import _green

SOURCES = ("census", "monitoring", "release", "hygiene", "timing", "noise")
#: Local Heart evidence, the same default Heart and the profiling conductor use.
HEART_STATE_DIR = Path(os.environ.get("HEART_STATE_DIR", Path.home() / ".pyauto-heart"))
CENSUS_NAME = "no_run_census.json"
BOARD_TIMEOUT = 90  # seconds: board.json is several MB
MAX_AGE_HOURS = _green.MAX_AGE_HOURS
RC_UNREAD = 3

#: Timing families. Since 14.5 they are no longer excluded from maintenance:
#: the TIMING source reads the three per-row families (`ci_timing`,
#: `smoke_timings`, `unit_test_timing`) with its own key shape, Heart-flagged
#: rows only; the monitoring adapter leaves every timing family to it (one key
#: per defect). Since M3b (PyAutoBrain#774) the dev-box orphan families
#: `script_timing` and `workspace_testmode_timing` are per-row families too
#: (their red/yellow rows are `timing:script:` keys; the cloud board carries
#: only their `:coverage` row), and `import_time` rows feed the
#: `timing:import:` key (`timing_findings`), never the monitoring adapter.
TIMING_FAMILIES = frozenset({"smoke_timings", "unit_test_timing", "ci_timing",
                             "script_timing", "import_time", "workspace_testmode_timing"})
TIMING_ROW_FAMILIES = ("ci_timing", "smoke_timings", "unit_test_timing", "script_timing",
                       "workspace_testmode_timing")
#: Monitoring families this adapter never lists. `worktree_drift` and
#: `repo_state` are local checkout state (human decision 4: Gut and
#: /repo_cleanup own it); `release` is the verdict the release adapter reads
#: (decision 3: one filing path); `open_prs` are a human's /prm; the census
#: rows go through the census adapter (one key shape). The timing families go
#: through the timing adapter (`TIMING_FAMILIES`, skipped by the monitoring
#: adapter, not excluded from maintenance). CLI noise (`cli_noise`/`noise`,
#: M7d) is the noise source's alone (`performance.noise`, one key shape): Heart
#: publishes no such monitoring row today, and a stray one is never filed as a
#: generic judge finding.
EXCLUDED_FAMILIES = frozenset({"worktree_drift", "repo_state", "release", "open_prs",
                               "no_run_census", "cli_noise", "noise"})
#: Statuses that are a defect on main. `grey`/`stale` mean the evidence is
#: missing or old — a collector refresh, not a fix — so they are left out.
FILED_STATUSES = ("red", "yellow")
#: A `ci_status` status that says what the workflow is doing (M8): such a row
#: owns its `ci:` key; a grey, stale or `na` one knows nothing.
CI_KNOWN = ("red", "yellow", "green")
#: A release-execution workflow is never a glance fix.
#: Broad on purpose: only ever LOWERS an organ CI red to judge (the glance gate).
RELEASE_WORKFLOW_RX = re.compile(r"release", re.I)
#: Narrow: a release-EXECUTION workflow, human-only (its witness needs a
#: release run) — the name, trimmed and minus a `.yml`, starts or ends with
#: the word "release": "PyAuto Release", "Nightly Release", "Release",
#: "release.yml". "Pre-release checks" and "release-notes lint" are not.
RELEASE_EXEC_RX = re.compile(r"^release(?:\s|$)|(?:^|\s)release$", re.I)
#: Heart's unit-test timing roll-up line; with it present, a bare per-test
#: status line (`<path>::<test>[/<py>]: red|warn`) is a timing row, not a failure.
TIMING_ROLLUP_RX = re.compile(r"^\s*Unit-test timing:", re.I)
TEST_STATUS_LINE_RX = re.compile(r"^(?P<id>.+::.+?)(?:/\d+\.\d+)?: (?:red|warn|yellow)$")
#: The published feed cuts a long line with "…", which can drop the status: a
#: test id cut before any `: ` (so no failure text is visible).
TEST_CUT_LINE_RX = re.compile(r"^(?P<id>[^:]+::(?:(?!: ).)+?)…$")
PY_SUFFIX_RX = re.compile(r"/\d+\.\d+$")
#: A finding that needs RAL or a human, never one unattended laptop run
#: (`needs_ral_reason`): a kill, a release cap or mode, a run of 1800 s or
#: more, or an hours-long run. A plain "times out at the 300s cap" is the
#: smoke cap, which a laptop can run, so a timeout alone is not here.
RAL_KILL_RX = re.compile(r"\bOOM\b|SIGKILL|\bkilled\b|\bexit(?:s|ed)?(?:\s+code)?\s*137\b",
                         re.I)
RAL_RELEASE_RX = re.compile(r"\brelease[\s-]+(?:cap|mode)\b|\bmode\s*=\s*release\b", re.I)
RAL_SECONDS_RX = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)\s*(?:s|secs?|seconds?)\b", re.I)
RAL_MINUTES_RX = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)\s*(?:m|mins?|minutes?)\b", re.I)
#: A bare number after `timeout` or `cap` is seconds ("timeout 3600").
RAL_BARE_RX = re.compile(r"\b(?:timeout|cap)\s*(?:of|=|:)?\s*(\d+(?:\.\d+)?)(?![\w.])", re.I)
RAL_HOURS_RX = re.compile(r"(?<![\w.])\d+(?:\.\d+)?\s*(?:h|hrs?|hours?)\b", re.I)
RAL_SECONDS = 1800
#: Minutes at or past half an hour: the smoke cap is 300 s, the release cap 1800 s.
RAL_MINUTES = 30
#: The evidence fields `needs_ral_reason` reads: free text, and run times.
_RAL_TEXT_FIELDS = ("reason", "text", "failure", "detail")
_RAL_NUM_FIELDS = ("seconds", "measured_s", "cap_s", "median_s", "p50_s")

CENSUS_WITNESS = ("the entry is gone from the repo's no_run.yaml and the script passes "
                  "under the smoke cap")
MONITORING_WITNESS = "the key is absent, or green, on a fresh Heart board read"
RELEASE_WITNESS = "a fresh Heart verdict (under 6 h old) no longer lists the reason"
HYGIENE_WITNESS = "the key is absent from a fresh hygiene ledger day whose mode is complete"
#: A slow witness (it needs post-merge runs), so the tier is judge.
TIMING_WITNESS = ("post-merge runs on main are below Heart's flagged threshold: the row "
                  "is no longer warn/slowed/red on a fresh Heart board read")
#: The speed-evidence rule every timing and census action carries (M1,
#: PyAutoBrain#770): CI decides, never the laptop's wall-clock.
SPEED_EVIDENCE = ("Speed evidence is CI: the PR head's run time against Heart's baseline "
                  "for the same row. Laptop wall-clock is advisory only (on 2026-11-28 "
                  "laptop scripts hit 300 s timeouts at load 33–36, #707). Put one line "
                  "in the PR body: `Before → after: <before> → <after> (<CI run URL>)`")
TIMING_ACTION = ("investigate whether the slowdown is real (runner noise, a cache miss, a "
                 "new or larger input) before changing anything; then speed it up, or "
                 "re-baseline it when the new time is the right one. Nothing is failing: "
                 "this is never \"fix the failing test\". " + SPEED_EVIDENCE)
#: M3b (PyAutoBrain#774): Heart's absolute budgets (`performance.over_budget`).
#: A target over budget is slow, not necessarily slower: these are slow-but-
#: stable tests, gates, scripts and imports as well as regressions.
SLOW_KINDS = ("unit", "gate", "script", "import")
SLOW_TOP = 10   # tests per `slow:unit:` file in the evidence
SLOW_WITNESS = ("the key is gone from a fresh Heart board read: post-merge CI runs have "
                "every row back under 0.8 × its budget (`performance.over_budget`) and "
                "Heart flags none slowed")
_NEVER_RAISE = ("Never raise a budget here; an exemption is a Heart change with a "
                "reason. A gate speed-up edits a workflow file and is always `judge`")
SLOW_ACTION = ("speed up the target: it is over Heart's absolute budget, which may be "
               "slow-but-stable rather than a regression. Find where the time goes (CI's "
               "own durations first) and cut the cost without dropping coverage or "
               "changing results. " + SPEED_EVIDENCE + ". " + _NEVER_RAISE)
IMPORT_ACTION = ("cut the package's import time: find what `import <pkg>` pulls in "
                 "(`python -X importtime -c \"import <pkg>\"` on CI's Python) and defer "
                 "heavy or optional imports, without changing the public API. "
                 + SPEED_EVIDENCE + ". " + _NEVER_RAISE)
#: The read line's note for a board from before M3a (no `over_budget` key).
PRE_M3A_NOTE = ("Heart publishes no over-budget rows (pre-M3a board): no slow: findings, "
                "and no slow: draft is closed")
CENSUS_ACTION = ("retime the script against the real cap, then fix its cost or remove the "
                 "`no_run.yaml` entry. " + SPEED_EVIDENCE)
#: M2b (PyAutoBrain#778): a glance census row already has a structured pass
#: under its cap, so the fix is the marker removal alone.
CENSUS_GLANCE_ACTION = ("remove the script's `no_run.yaml` line only (no other change). "
                        "Cite the census row's `run_url` (the weekly retime run that "
                        "measured the pass under the cap) in the PR body as the evidence; "
                        "a workspace PR's CI may not run a script absent from "
                        "`smoke_tests.txt`, so where the PR's own smoke run does run it, "
                        "it must also pass under the cap")

#: M7d (PyAutoBrain#784): CLI noise, Heart's advisory `performance.noise`
#: block (M7c). Every noise finding is judge (decision 5): a warning filter or
#: a call-site change can hide a real signal, so a human reads the diff.
NOISE_ACTION = ("fix the call site that emits it (or the deprecated call it warns "
                "about), so the warning or log line no longer fires; where it cannot be "
                "fixed here (a third-party library's own warning), add one narrow "
                "`filterwarnings` entry matching this message and module, with a written "
                "reason beside it. Never silence a whole category or module, and never "
                "drop a test to quiet it")
NOISE_WITNESS = ("the key is absent from the next `main` run's `cli_noise.json` (Heart's "
                 "`performance.noise` block, with the repo read and not over the "
                 "published cut); the PR's own CI leg's `cli_noise.json` is the proof")
#: The read line's note for a board with no `performance.noise` (pre-M7c).
PRE_M7C_NOTE = "Heart publishes no `performance.noise` block (pre-M7c board)"

#: The hygiene ledger's keyed modes (`_hygiene_ledger.KEYED_MODES`) by tier:
#: refs/docstrings/escapes are text or documentation fixes in the one file the
#: key names, crlf only converts one file's line endings, and docs fixes one
#: `docs/api/*.rst` entry — glance only while the diff stays under `docs/`
#: (`bin/docs_scope.py` refuses an unattended merge of a `docs:` task otherwise);
#: optdeps/extras change dependencies, artifacts removes a tracked file, config
#: changes what a workspace configures, tokens moves agent-file text, and deps
#: bumps a library's dependency cap (judge).
HYGIENE_GLANCE_MODES = ("refs", "docstrings", "escapes", "crlf", "docs")
HYGIENE_JUDGE_MODES = ("optdeps", "extras", "artifacts", "config", "tokens", "deps")
HYGIENE_ACTION = {
    "refs": "fix the dead reference (or name the undocumented folder) in this file",
    "docstrings": "merge or remove the adjacent docstrings in this file",
    "escapes": "fix the LaTeX the string escapes eat in this file. For a docstring, "
               "make it raw (`r\"\"\"`), never double its backslashes: the notebook "
               "converter copies docstring source verbatim, so doubled backslashes show "
               "up in the generated notebook. Double backslashes only in a string that "
               "is not a docstring. Glance only while every changed string is a "
               "docstring or a comment; changing any other string literal (a plot label, "
               "a format string, a regex) changes runtime output and raises the tier to "
               "judge",
    "optdeps": "add the house `find_spec` skip guard to this smoke-listed script "
               "(the `/refactor` route); never drop the script from the smoke list",
    "extras": "add the missing install to the workspace-validation smoke leg (the "
              "`/bug` route); fix the install set, never the scripts",
    "crlf": "convert this script's line endings from CRLF to LF and change nothing "
            "else in it",
    "artifacts": "remove the tracked artifact from git (`git rm --cached`) and add a "
                 "`.gitignore` rule so the output is not committed again",
    "config": "align the workspace config with the library: add the missing key with "
              "the workspace's own default (cite it), or delete the orphan file once "
              "nothing reads it; if the workspace omits the key on purpose, say so",
    "tokens": "trim the file under its budget: move detail verbatim into the skill's "
              "`reference.md` (or the organ's REFERENCE.md); no rule, gate or refusal "
              "is removed",
    "docs": "fix the rst entry; glance only while the diff is `docs/` only — any "
            "source change raises it to judge",
    "deps": "re-check DNA's `caps.json` first (the cap may already be bumped or "
            "exempt), then bump this one cap in one PR; the library's own CI on the "
            "PR head is the proof. Never touch an exempt pin or another package",
}
#: The non-keyed hygiene modes and why each has no per-finding keys, for the
#: maintenance brief's `Unkeyed hygiene modes` list.
HYGIENE_UNKEYED_WHY = {
    "noise": "keyed by the maintenance `noise` source (M7d)",
    "perf": "read by the timing source instead (slice M3b)",
    "tidy": "left unkeyed by design (decision 6)",
    "packaging": "left unkeyed by design (decision 6)",
}
#: The hygiene ledger is written once a day (the Brain Board's cron): a line
#: dated today or yesterday (UTC) is current; older, or none, is UNREAD — the
#: 6 h rule of a live board does not fit a daily ledger.
HYGIENE_MAX_AGE_HOURS = 48
#: Heart's per-row timing states that flag a row (performance rows).
TIMING_FLAGGED_STATES = frozenset({"warn", "slowed", "red", "yellow"})
#: A slowdown state proper; a red gate counts only with duration evidence and
#: no failing conclusion (`_gate_slowdown`).
SLOWDOWN_STATES = frozenset({"warn", "slowed"})
#: A Heart-flagged timing row is a FAILURE, never a slowdown, when Heart's
#: monitoring walker reached it under one of these keys (heart/monitoring.py
#: marks them red), or it carries a failing exit, `ok: false`, a timeout/hang
#: kind, a failing conclusion or status, or says it timed out.
FAILURE_PATH_RX = re.compile(r"(?:^|[/:])(failures|failing_scripts|events)/")
TIMEOUT_KINDS = frozenset({"suspect_cancelled", "timed_out", "timeout", "hang", "kill_timer"})
FAIL_CONCLUSIONS = frozenset({"failure", "timed_out", "cancelled", "startup_failure",
                              "action_required"})
FAIL_STATUSES = frozenset({"failed", "failure", "error", "timed_out", "timeout"})
TIMED_OUT_RX = re.compile(r"timed?[\s-]*out|times out", re.I)
SMOKE_WITNESS = "the script passes under the smoke cap on a fresh run"
SMOKE_ACTION = ("fix the failing or timed-out smoke script (reproduce first: run it under "
                "the smoke cap on main and read its own error before changing anything)")

_CI = _green._CI
#: Organ CI-red lines `_green` matches with no rule (`ci-red-legacy` allows no
#: `/` in the workflow): `<Organ>/workflows/<name>: failure`.
ORGAN_CI_RX = re.compile(rf"^(?P<repo>[\w.-]+)/workflows/(?P<wf>.+?): {_CI}$")


@dataclasses.dataclass
class Finding:
    key: str
    source: str
    repo: str
    paths: list
    summary: str
    witness: str
    tier_floor: str
    lane: str
    evidence: dict
    stale: bool = False

    def as_dict(self) -> dict:
        return dataclasses.asdict(self)


def glance_organs() -> set:
    """Organs whose own workflow red may be a glance fix: the body map's
    `organ` repos, minus those shipping a package (`package:`), the Brain
    itself (`organ: Brain`) and the readiness oracle this lane reads (the
    policy's `board: heart_board`, the same declared surface `heart_feed.py`
    reads) — a change there reaches users, this lane or its evidence."""
    try:
        from _sizing import _body_map_specs
        oracle = _green._hf().heart_board_repo()
        if not oracle:  # the oracle cannot be named, so it cannot be excluded: nothing is glance
            return set()
        return {n for n, s in _body_map_specs().items()
                if s.get("category") == "organ" and not s.get("package")
                and s.get("organ") != "Brain" and n != oracle}
    except Exception:  # noqa: BLE001 — no body map: nothing is glance
        return set()


def cause_of(key: str) -> str:
    """The cause a key belongs to: the one rule the maintenance writer files
    by and the Homeostasis history counts by (its `CAUSE_VERSION` 1). It joins
    only what is certainly one message (human ruling 2026-12-21): the same
    `noise:` text reported by several repos. Every other key is its own."""
    kind, _sep, rest = str(key).partition(":")
    if kind == "noise" and ":" in rest:
        return "noise:*:" + rest.partition(":")[2]
    return str(key)


def _ci_key(repo: str, wf: str = "") -> str:
    repo, wf = str(repo).strip(), str(wf or "").strip()
    return f"ci:{repo}:{wf}" if wf else f"ci:{repo}"


def _norm_ci(key: str) -> str:
    """Every `ci:` key through `_ci_key` (whitespace stripped)."""
    if not key.startswith("ci:"):
        return key
    repo, _, wf = key[3:].partition(":")
    return _ci_key(repo, wf)


# --- adapters (pure) ----------------------------------------------------------

#: M2b (PyAutoBrain#778): a structured pass is fresh for this many days.
FRESH_PASS_DAYS = 14


def _parse_aware(v):
    """An ISO time with a timezone, or None (a naive or unparseable one)."""
    if not isinstance(v, str) or not v.strip():
        return None
    try:
        t = _dt.datetime.fromisoformat(v.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo is not None and t.utcoffset() is not None else None


def _fresh_pass(row: dict, now=None) -> bool:
    """A fresh STRUCTURED pass (M2b, PyAutoBrain#778), which overrides the
    reason text: `passed: true`, `status` (if present) "passed", numeric
    non-bool `seconds`/`measured_s` and `cap_s` with `seconds <= cap_s <
    1800`, and a timezone-aware `measured_at` at most 14 days before `now`
    and on a day after the row's marker `date` (when it was parked). Heart's
    weekly retime (PyAutoHeart#383) writes these fields."""
    if not isinstance(row, dict) or row.get("passed") is not True:
        return False
    if "status" in row and row.get("status") != "passed":
        return False
    secs = row.get("seconds", row.get("measured_s"))
    cap = row.get("cap_s")
    if not (_num(secs) and _num(cap) and secs <= cap < RAL_SECONDS):
        return False
    at = _parse_aware(row.get("measured_at"))
    if at is None:
        return False
    try:
        marked = _dt.date.fromisoformat(str(row.get("date") or "").strip())
    except ValueError:
        return False
    now = now or _dt.datetime.now(_dt.timezone.utc)
    age = now - at
    if age > _dt.timedelta(days=FRESH_PASS_DAYS) or age < -_dt.timedelta(days=1):
        return False
    return at.astimezone(_dt.timezone.utc).date() > marked


def _census_tier(row: dict, now=None) -> str:
    """Glance if and only if the row is SLOW and carries a fresh STRUCTURED
    pass (`_fresh_pass`, M2b): a real marker removal, proven by a recent
    measurement under the smoke cap. Free text is never parsed for seconds,
    and the reason text (even "times out") neither grants nor blocks glance
    beside a fresh pass; a pass without a fresh, dated measurement is judge;
    NEEDS_FIX is never glance."""
    return "glance" if row.get("marker") == "SLOW" and _fresh_pass(row, now) else "judge"


def _census_summary(row: dict, now=None) -> str:
    head = f"{row['marker']} since {row.get('date') or '?'}: "
    if row.get("marker") == "SLOW" and _fresh_pass(row, now):
        secs = row.get("seconds", row.get("measured_s"))
        day = _parse_aware(row["measured_at"]).astimezone(_dt.timezone.utc).date()
        return head + (f"passes in {secs:g}s under its {row['cap_s']:g}s cap "
                       f"(measured {day.isoformat()})")
    return head + str(row.get("reason") or "").strip()


def census_findings(census: dict, now=None) -> list[Finding]:
    """No-run census rows → findings keyed `no_run:<repo>/<entry>`.
    `permanent` rows are by design and never become findings. `now` (the
    read time, default UTC now) dates a structured pass's freshness."""
    now = now or _dt.datetime.now(_dt.timezone.utc)
    out = []
    for row in (census or {}).get("rows") or []:
        if not isinstance(row, dict) or row.get("marker") not in ("SLOW", "NEEDS_FIX"):
            continue
        repo, entry = str(row.get("repo") or ""), str(row.get("entry") or "")
        if not repo or not entry:
            continue
        out.append(Finding(
            key=f"no_run:{repo}/{entry}", source="census", repo=repo,
            paths=[entry, "no_run.yaml"],
            summary=_census_summary(row, now),
            witness=CENSUS_WITNESS, tier_floor=_census_tier(row, now), lane="local-dev",
            evidence=dict(row)))
    return out


def board_census_rows(board: dict) -> list[dict]:
    """The board's census rows: `performance.no_run.rows` (capped) plus every
    `no_run_census` monitoring finding's evidence (uncapped)."""
    rows = [dict(r) for r in (((board or {}).get("performance") or {}).get("no_run") or {})
            .get("rows") or [] if isinstance(r, dict)]
    for f in ((board or {}).get("monitoring") or {}).get("findings") or []:
        if isinstance(f, dict) and f.get("family") == "no_run_census" \
                and f.get("status") in FILED_STATUSES and isinstance(f.get("evidence"), dict):
            row = dict(f["evidence"])
            if not row.get("repo"):
                subj = str(f.get("subject") or "")
                ent = str(row.get("entry") or "")
                row["repo"] = subj[:-len(ent) - 1] if ent and subj.endswith("/" + ent) \
                    else subj.split("/", 1)[0]
            rows.append(row)
    return rows


def monitoring_key(f: dict) -> str:
    """A monitoring finding's id with its run discriminator dropped.

    Heart builds `family:subject:discriminator` (heart/monitoring.py), where the
    discriminator is a `run_id` or `run_url` that changes every run. Timing
    subjects lose a trailing `/<py-version>`. CI rows map to `_green`'s `ci:`
    keys (an un-namespaced `<repo>:ci` too), census rows to `no_run:`."""
    fid, fam, subj = str(f.get("id") or ""), str(f.get("family") or ""), str(f.get("subject") or "")
    ev = f.get("evidence") if isinstance(f.get("evidence"), dict) else {}
    head = f"{fam}:{subj}"
    if fid.startswith(head + ":"):
        rest = fid[len(head) + 1:]
        drop = {str(ev.get(k)) for k in ("run_id", "run_url") if ev.get(k)}
        if not rest or rest in drop or rest.isdigit() or "://" in rest:
            fid = head
    if fam in TIMING_FAMILIES and fid == head:
        return f"{fam}:{PY_SUFFIX_RX.sub('', subj)}"
    if fam == "no_run_census" and fid == head:
        return f"no_run:{subj}"
    if fam == "ci_status" and fid == f"{subj}:ci":
        return _ci_key(subj)
    if fam == "ci_status" and fid == head:
        repo, _, wf = subj.partition("/workflows/")
        return _ci_key(repo, wf)
    return fid


def _repo_of(f: dict) -> str:
    ev = f.get("evidence") if isinstance(f.get("evidence"), dict) else {}
    if ev.get("repo"):
        return str(ev["repo"])
    return re.split(r"[/:]", str(f.get("subject") or ""), maxsplit=1)[0]


def _organ_ci_tier(repo: str, wf: str, on_head, organs) -> str:
    """Glance only for an organ's own workflow red that is on its head commit
    and is not a release-execution workflow; judge otherwise."""
    if repo in set(organs) and on_head is True and not RELEASE_WORKFLOW_RX.search(wf or ""):
        return "glance"
    return "judge"


def monitoring_findings(board: dict, organs=frozenset()) -> list[Finding]:
    """The board's `monitoring.findings` → findings: excluded families, grey
    and stale rows, and roll-ups left out. `organs` are the glance-eligible
    organs (`glance_organs`)."""
    rows = [f for f in ((board or {}).get("monitoring") or {}).get("findings") or []
            if isinstance(f, dict) and f.get("family") not in EXCLUDED_FAMILIES
            and f.get("family") not in TIMING_FAMILIES
            and f.get("status") in FILED_STATUSES]
    out = []
    for f in rows:
        fam, subj, fid = f["family"], str(f.get("subject") or ""), str(f.get("id") or "")
        key = monitoring_key(f)
        if fid.endswith(":coverage") or key.endswith(":coverage"):
            continue
        repo = _repo_of(f)
        ev = f.get("evidence") if isinstance(f.get("evidence"), dict) else {}
        path = subj[len(repo) + 1:] if subj.startswith(repo + "/") else ""
        if fam == "ci_status":
            wf = subj.partition("/workflows/")[2]
            tier = _organ_ci_tier(repo, wf, ev.get("on_head"), organs) if wf else "judge"
        else:
            tier = "judge"
        out.append(Finding(
            key=key, source="monitoring", repo=repo,
            paths=[path] if path else [],
            summary=f"[{f['status']}] {fam}: {subj} — {str(f.get('summary') or '').strip()}"[:240],
            witness=MONITORING_WITNESS, tier_floor=tier,
            lane="any" if fam == "ci_status" else "local-dev",
            evidence={"id": fid, "family": fam, "status": f["status"],
                      "observed_at": f.get("observed_at"), "source": f.get("source"),
                      "fresh": f.get("fresh"), "detail": ev},
            stale=f.get("fresh") is False))
    return out


def timing_context(heart: dict, board: dict | None = None) -> tuple[bool, frozenset]:
    """(roll-up?, test ids): whether the verdict carries a `Unit-test timing:`
    roll-up line, and the board's `unit_test_timing` subjects (py suffix off)."""
    rollup = any(TIMING_ROLLUP_RX.match(str(r.get("text") or ""))
                 for r in (heart or {}).get("reasons") or [])
    subjects = frozenset(
        PY_SUFFIX_RX.sub("", str(f.get("subject") or ""))
        for f in ((board or {}).get("monitoring") or {}).get("findings") or []
        if isinstance(f, dict) and f.get("family") == "unit_test_timing")
    return rollup, subjects


def is_timing(c: dict, ctx) -> bool:
    """A `unit-test` reason that is a timing row: it says "timing"; or it is a
    bare `<path>::<test>: red|warn` status line (no failure text) and the
    verdict carries the timing roll-up, or the board lists it as timing."""
    if c.get("rule") != "unit-test":
        return False
    text = str(c.get("text") or "").strip()
    if re.search(r"timing", text, re.I):
        return True
    rollup, subjects = ctx or (False, frozenset())
    m = TEST_STATUS_LINE_RX.match(text)
    if m:
        # the board's timing subjects decide when read, so a real failing test
        # beside an unrelated timing regression is never hidden; else the roll-up
        return (m["id"] in subjects) if subjects else rollup
    cut = TEST_CUT_LINE_RX.match(text)
    if cut:  # a cut id: the board's timing subjects decide when read, else the roll-up
        if subjects:
            return any(s.startswith(cut["id"]) for s in subjects)
        return rollup
    return False


def release_exec(wf: str) -> bool:
    name = re.sub(r"\.ya?ml$", "", (wf or "").strip(), flags=re.I).strip()
    return bool(name) and RELEASE_EXEC_RX.search(name) is not None


def release_findings(heart: dict, organs=frozenset(), board=None) -> list[Finding]:
    """Heart's release verdict through `_green.classify`: its fixable-dev
    findings (the same filter `_green.run` files from), plus the organ
    CI-red lines no `_green` rule matches. The verdict carries no `on_head`
    evidence, so an organ CI red from here is judge (the monitoring row, read
    first, carries it). A unit-test timing row (`is_timing`, with the board's
    timing subjects when given) is marked so the writer skips it."""
    out = []
    ctx = timing_context(heart, board)
    for reason in (heart or {}).get("reasons") or []:
        if reason.get("severity") == "stale":
            continue
        m = ORGAN_CI_RX.match(str(reason.get("text") or ""))
        classified = _green.classify(reason)
        if m and all(c["rule"] == "unmatched" for c in classified):
            repo = reason.get("repo") or m["repo"]
            classified = [dict(reason, rule="organ-ci-red", cls="fixable-dev",
                               key=_ci_key(m["repo"], m["wf"]), lane="any",
                               repo=repo, action="fix the red workflow on main")]
        out += [release_finding(c, organs, timing=is_timing(c, ctx)) for c in classified
                if c["cls"] == "fixable-dev" and c.get("key")]
    return out


def release_finding(c: dict, organs=frozenset(), timing: bool = False) -> Finding:
    """One `_green.classify` fixable-dev finding as a `Finding` (the release
    adapter's shape; `_green`'s file mode hands the writer these)."""
    repo = c.get("repo") or ""
    key = _norm_ci(c["key"])
    wf = key[3:].partition(":")[2] if key.startswith("ci:") else ""
    tier = (_organ_ci_tier(repo, wf, None, organs) if key.startswith("ci:")
            else "judge")
    return Finding(
        key=key, source="release", repo=repo,
        paths=[c["script"]] if c.get("script") else [],
        summary=f"[{c['severity']}] {c['text']}"[:240], witness=RELEASE_WITNESS,
        tier_floor=tier, lane=c.get("lane") or "local-dev",
        evidence={"rule": c["rule"], "severity": c["severity"], "text": c["text"],
                  "action": c.get("action", ""), **({"timing": True} if timing else {})})


# --- hygiene (14.5) -----------------------------------------------------------

def _ledger():
    """board/_hygiene_ledger.py (14.0), imported lazily — read-only use."""
    if "_hygiene_ledger" not in sys.modules:
        d = str(Path(__file__).resolve().parents[3] / "board")
        if d not in sys.path:
            sys.path.append(d)
    import _hygiene_ledger  # noqa: E402
    return _hygiene_ledger


def hygiene_source(mode: str) -> str:
    """The per-mode source name: `hygiene:<mode>`. Each mode is gated (filed,
    cleared) on its own completeness."""
    return f"hygiene:{mode}"


def base_source(source: str) -> str:
    """`hygiene:refs` → `hygiene`; any other source unchanged."""
    return str(source or "").partition(":")[0]


def hygiene_modes(line: dict) -> list[str]:
    """The keyed modes the ledger line reports at all (a status, a count or
    keys), in the ledger's order."""
    seen = set(line.get("status") or {}) | set(line.get("rows") or {}) \
        | set(line.get("findings") or {}) | set(line.get("unkeyed") or [])
    return [m for m in _ledger().KEYED_MODES if m in seen]


def mode_gaps(line: dict, mode: str) -> str:
    """Why `mode` is not a complete scan in `line`, or "" when it is
    (`_hygiene_ledger.mode_complete` is the test; this names the gap)."""
    if _ledger().mode_complete(line, mode):
        return ""
    why = []
    status = (line.get("status") or {}).get(mode)
    if status in _ledger().INCOMPLETE_STATUSES:
        why.append(f"status {status}")
    if mode in (line.get("unkeyed") or []) or mode not in (line.get("findings") or {}):
        why.append("unkeyed")
    if (line.get("not_scanned") or {}).get(mode):
        why.append("not_scanned " + ", ".join(line["not_scanned"][mode]))
    if (line.get("absent_repos") or {}).get(mode):
        why.append("absent_repos " + ", ".join(sorted(line["absent_repos"][mode])))
    return "; ".join(why) or "incomplete"


def _split_key(key: str) -> tuple[str, str, str, str]:
    """``(mode, repo, file, ref)``. A file-only mode's key has no reference
    segment (`_hygiene_ledger.FILE_ONLY_MODES`), so its file is everything
    after the repo, colons included."""
    if key.partition(":")[0] in _ledger().FILE_ONLY_MODES:
        mode, repo, file = (key.split(":", 2) + ["", "", ""])[:3]
        return mode, repo, file, ""
    mode, repo, file, ref = (key.split(":", 3) + ["", "", "", ""])[:4]
    return mode, repo, file, ref


def _hygiene_summary(mode: str, repo: str, file: str, ref: str, ev: dict) -> str:
    where = "/".join(x for x in (repo, file) if x)
    if mode == "refs":
        return f"dead or undocumented reference `{ref}` in {where}"
    if mode == "docstrings":
        return f"adjacent docstrings in {where}"
    if mode == "escapes":
        return f"LaTeX eaten by string escapes in {where}"
    if mode == "optdeps":
        return f"smoke-listed {where} uses optional dependency `{ref}` without a skip guard"
    if mode == "extras":
        by = ", ".join(str(r) for r in ev.get("declared_by") or ev.get("repos") or []) or "?"
        return f"optional dependency `{ref}` (declared by {by}) never installed by the smoke leg"
    if mode == "crlf":
        return f"executable script {where} has CRLF line endings (breaks on Linux/HPC)"
    if mode == "artifacts":
        return f"tracked file {where} looks like a leaked output or data file"
    if mode == "config":
        if ref == "orphan":
            return f"workspace config file {where} has no library counterpart"
        return f"library config key `{ref}` is absent from {where}"
    if mode == "tokens":
        over = (f" ({ev['measured']} > {ev['budget']} {ev.get('unit') or ''}".rstrip() + ")"
                if "measured" in ev and "budget" in ev else "")
        return f"{where} breaks the `{ref}` token-load budget{over}"
    if mode == "docs":
        at = f" (line {ev['line']})" if "line" in ev else ""
        return f"API-doc entry `{ref}` in {where}{at} no longer resolves to a module or name"
    if mode == "deps":
        spec = f" `{ev['specifier']}`" if ev.get("specifier") else ""
        latest = ev.get("compatible_stable") or ev.get("latest")
        out = f" excludes the newest stable release {latest}" if latest else " is stale"
        return f"dependency cap on `{ref}`{spec} in {where}{out}"
    return f"{mode}: {where} {ref}".strip()


def unkeyed_hygiene(line: dict) -> list[tuple[str, object, str, str]]:
    """``[(mode, count, status, why)]`` for every mode the ledger line reports
    that is not keyed (`_hygiene_ledger.KEYED_MODES`) and not clean, in the
    line's order — listed in the maintenance brief instead of vanishing."""
    keyed = set(_ledger().KEYED_MODES)
    status = (line or {}).get("status") or {}
    rows = (line or {}).get("rows") or {}
    modes = list(dict.fromkeys([*rows, *status, *((line or {}).get("unkeyed") or [])]))
    return [(m, rows.get(m), str(status.get(m) or ""),
             HYGIENE_UNKEYED_WHY.get(m, "no per-finding keys"))
            for m in modes if m not in keyed and status.get(m) != "clean"]


def hygiene_findings(line: dict) -> dict[str, list[Finding]]:
    """{`hygiene:<mode>`: [Finding]} for every keyed mode the ledger line
    reports — an empty list for a mode with no findings (so a complete, clean
    mode clears its keys). Keys exactly as the ledger defines them
    (`_hygiene_ledger.finding_key`). A finding of an incomplete mode is
    flagged `stale`: listed, never filed; the per-mode read says why."""
    out: dict[str, list[Finding]] = {}
    for mode in hygiene_modes(line or {}):
        gap = mode_gaps(line, mode)
        tier = "glance" if mode in HYGIENE_GLANCE_MODES else "judge"
        rows = []
        for key in (line.get("findings") or {}).get(mode) or []:
            m, repo, file, ref = _split_key(str(key))
            if m != mode:
                continue
            extra = dict((line.get("evidence") or {}).get(key) or {})
            rows.append(Finding(
                key=str(key), source=hygiene_source(mode), repo=repo,
                paths=[file] if file else [],
                summary=_hygiene_summary(mode, repo, file, ref, extra)[:240],
                witness=HYGIENE_WITNESS, tier_floor=tier, lane="local-dev",
                evidence={"mode": mode, "date": line.get("date"), "sha": line.get("sha"),
                          "mode_status": (line.get("status") or {}).get(mode),
                          "mode_count": (line.get("rows") or {}).get(mode),
                          "reference": ref, "action": HYGIENE_ACTION.get(mode, ""),
                          **({"ledger_evidence": extra} if extra else {}),
                          **({"incomplete": gap} if gap else {})},
                stale=bool(gap)))
        out[hygiene_source(mode)] = rows
    return out


# --- slowed CI timings (14.5) ---------------------------------------------------

def timing_key(kind: str, repo: str, name: str) -> str:
    """`timing:<gate|script|unit>:<repo>:<workflow|entry|nodeid>`, the
    python-version suffix stripped (`/3.12`)."""
    return f"timing:{kind}:{str(repo).strip()}:{PY_SUFFIX_RX.sub('', str(name).strip())}"


def _flagged(row: dict) -> bool:
    return str(row.get("state") or "").lower() in TIMING_FLAGGED_STATES


def failure_reason(row: dict, path: str = "", summary: str = "") -> str:
    """Why a Heart-flagged timing row is a failure (a red smoke script, a
    timed-out run, a failing gate), or "" when it can be a slowdown."""
    m = FAILURE_PATH_RX.search(str(path or ""))
    if m:
        return f"reported under `{m.group(1)}`"
    ec = row.get("exit_code")
    if isinstance(ec, int) and not isinstance(ec, bool) and ec != 0:
        return f"exit code {ec}"
    if row.get("ok") is False:
        return "ok: false"
    if str(row.get("kind") or "").lower() in TIMEOUT_KINDS:
        return f"kind {row['kind']}"
    if str(row.get("conclusion") or "").lower() in FAIL_CONCLUSIONS:
        return f"conclusion {row['conclusion']}"
    if str(row.get("status") or "").lower() in FAIL_STATUSES:
        return f"status {row['status']}"
    text = " ".join(str(row.get(k) or "") for k in ("reason", "detail", "summary")) \
        + " " + str(summary or "")
    if TIMED_OUT_RX.search(text):
        return "timed out"
    return ""


def _num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _gate_slowdown(row: dict) -> bool:
    """A gate row is a slowdown only on `state` warn/slowed, or a red/yellow
    with duration evidence (a ratio or a delta) and no failing conclusion —
    never a red driven by conclusions: `ci_status` covers failing gates."""
    st = str(row.get("state") or "").lower()
    if st in SLOWDOWN_STATES:
        return True
    return (st in ("", "red", "yellow") and not row.get("conclusion")
            and (_num(row.get("ratio")) or _num(row.get("delta_s"))))


def smoke_key(repo: str, entry: str) -> str:
    """`smoke:<repo>:<entry>` — a failing or timed-out smoke script (python
    suffix stripped), never a `timing:` key."""
    return f"smoke:{str(repo).strip()}:{PY_SUFFIX_RX.sub('', str(entry).strip())}"


def _perf_rows(board: dict):
    """(kind, repo, name, row) for each Heart-flagged performance row."""
    perf = (board or {}).get("performance") or {}
    for g in perf.get("gates") or []:
        if isinstance(g, dict) and _flagged(g):
            yield "gate", g.get("repo"), g.get("workflow"), g
    scripts = perf.get("scripts") if isinstance(perf.get("scripts"), dict) else {}
    for slowed, rows in ((True, scripts.get("slowed")), (False, scripts.get("rows"))):
        for r in rows or []:
            if isinstance(r, dict) and (_flagged(r) or (slowed and str(
                    r.get("state") or "").lower() not in ("ok", "green"))):
                yield "script", r.get("repo"), r.get("entry"), r
    unit = perf.get("unit") if isinstance(perf.get("unit"), dict) else {}
    for slowed, rows in ((True, unit.get("slowed_tests")), (False, unit.get("tests"))):
        for r in rows or []:
            if isinstance(r, dict) and (_flagged(r) or (slowed and str(
                    r.get("state") or "").lower() not in ("ok", "green"))):
                yield "unit", r.get("repo"), r.get("nodeid"), r


def _mon_timing(f: dict):
    """(kind, repo, name) of a per-row timing monitoring finding, or None
    (a roll-up, `:coverage` or a subject it cannot split).

    The dev-box orphan families (M3b) are scripts: a `script_timing` row is
    `{project, file, latest_seconds, baseline_seconds, ratio}` (Heart's
    subject `<project>/<file>`), a `workspace_testmode_timing` row
    `{script: "<workspace>/<path>", …}` (Heart's subject is the row's walk
    path, so only `script` names it)."""
    fam = f.get("family")
    key = monitoring_key(f)
    if fam not in TIMING_ROW_FAMILIES or key.endswith(":coverage"):
        return None
    subj = key[len(fam) + 1:]
    ev = f.get("evidence") if isinstance(f.get("evidence"), dict) else {}
    repo = ev.get("repo")
    if fam == "ci_timing":
        kind, name = "gate", ev.get("workflow")
    elif fam == "smoke_timings":
        kind, name = "script", ev.get("entry")
    elif fam == "script_timing":
        kind, name = "script", ev.get("file") or ev.get("entry")
        repo = repo or ev.get("project")
    elif fam == "workspace_testmode_timing":
        ws, _, name = str(ev.get("script") or "").partition("/")
        if not (ws and name):
            return None
        kind, repo = "script", repo or ws
    else:
        kind, name = "unit", ev.get("test") or ev.get("nodeid")
    if not (repo and name):
        if "/" not in subj:
            return None
        repo, name = subj.split("/", 1)
    if kind == "unit" and "::" not in str(name):
        return None
    return kind, repo, name


# --- over budget (M3b, PyAutoBrain#774) -------------------------------------------

def slow_key(kind: str, repo: str, name: str) -> str:
    """The key of an over-budget target, from Heart's full (untruncated) row
    name with the python leg dropped: `slow:unit:<repo>:<test file>` (one per
    file), `slow:gate:<repo>:<workflow>`, `slow:script:<repo>:<entry>`, and
    `timing:import:<repo>:<pkg>` (an import is also its regression's key)."""
    repo, name = str(repo).strip(), PY_SUFFIX_RX.sub("", str(name).strip())
    if kind == "unit":
        return f"slow:unit:{repo}:{name.split('::', 1)[0]}"
    if kind == "import":
        return f"timing:import:{repo}:{name}"
    return f"slow:{kind}:{repo}:{name}"


def _secs(v) -> str:
    if not _num(v):
        return "?"
    return f"{v:.2f}".rstrip("0").rstrip(".") if v < 10 else \
        f"{v:.1f}".rstrip("0").rstrip(".")


def _budget_nums(top: dict, row: dict, leave_factor=None) -> str:
    """`30.6 s vs 5 s budget`; under the budget (Heart's hysteresis keeps a
    row listed until it drops below its leave threshold) `2.4 s, budget 2.5 s
    (listed until < 2 s)` — the row's `leave_s`, its `budget.leave_s`, or
    `budget_s × leave_factor`."""
    m, b = top.get("measured_s"), top.get("budget_s")
    if not (_num(m) and _num(b) and m < b):
        return f"{_secs(m)} s vs {_secs(b)} s budget"
    leave = row.get("leave_s")
    if not _num(leave) and isinstance(row.get("budget"), dict):
        leave = row["budget"].get("leave_s")
    if not _num(leave) and _num(leave_factor):
        leave = b * leave_factor
    until = f" (listed until < {_secs(leave)} s)" if _num(leave) else ""
    return f"{_secs(m)} s, budget {_secs(b)} s{until}"


_SLOW_COMPACT = ("id", "name", "python", "measured_s", "budget_s", "carried",
                 "absent_reads", "last_measured_at", "run_url", "since")


def _newest_runs(perf: dict) -> dict:
    """{row id: seconds of its newest run} from Heart's unit rows. An over-budget
    row gives a median over some days, so a test fixed since still stands there.
    The run-speed-normalised figure is taken, which is what the median is of."""
    unit = perf.get("unit") if isinstance(perf.get("unit"), dict) else {}
    out = {}
    for row in unit.get("tests") or []:
        if isinstance(row, dict) and row.get("id"):
            took = row.get("normalized_seconds", row.get("seconds"))
            if _num(took):
                out[str(row["id"])] = round(took, 3)
    return out


def _newest_note(per: dict) -> str:
    """`, a median; newest run 1.2 s` for the slowest test, and whether the newest
    run of every test of the file is within budget, on every python it is over
    budget on. Nothing when Heart lists no newest run: that is not known, not
    fast. A leg without one is named."""
    top = next(iter(per.values()))
    if "newest_s" not in top:
        return ""
    note = f", a median; newest run {_secs(top['newest_s'])} s"
    if top.get("newest_unread"):
        note += f", none known on py {', '.join(top['newest_unread'])}"
    if all(_num(r.get("newest_s")) and _num(r.get("budget_s")) and not r.get("newest_unread")
           and r["newest_s"] <= r["budget_s"] for r in per.values()):
        note += ", all within budget in it" if len(per) > 1 else ", within budget"
    return note


def slow_findings(board: dict) -> list[Finding]:
    """Heart's over-budget rows (`performance.over_budget`, M3a) → one judge
    finding per target (`slow_key`): unit rows grouped per test file, gate,
    script and import rows per target, python legs folded. Heart's flag only
    — never the raw ranking. A release-execution workflow is never one. A
    board with no `over_budget` key (pre-M3a) gives none (the timing read
    says so, `timing_read`).

    Evidence: the slowest test per name (its legs listed), at most
    `SLOW_TOP`, sorted by `measured_s`; `newest_s`, the same test's newest run
    (Heart's figure is a median), and `newest_unread`, the legs without one; `budget_s`, `carried`, `run_url`;
    `why` (`over budget`, later `regressed`), and `regressed`/`folded` for
    the regressions `timing_findings` folds in."""
    perf = (board or {}).get("performance") or {}
    rows = perf.get("over_budget")
    if not isinstance(rows, list):
        return []
    budget = perf.get("budget") if isinstance(perf.get("budget"), dict) else {}
    leave_factor = budget.get("leave_factor")
    newest = _newest_runs(perf)
    groups: dict = {}
    for r in rows:
        if not isinstance(r, dict):
            continue
        kind = str(r.get("kind") or "").strip().lower()
        repo, name = str(r.get("repo") or "").strip(), str(r.get("name") or "").strip()
        if kind not in SLOW_KINDS or not repo or not name:
            continue
        if kind == "gate" and release_exec(name):
            continue
        groups.setdefault(slow_key(kind, repo, name), (kind, repo, []))[2].append(r)
    out = []
    for key, (kind, repo, rs) in groups.items():
        per: dict = {}
        for r in sorted(rs, key=lambda r: -(r["measured_s"] if _num(r.get("measured_s"))
                                            else 0)):
            name = PY_SUFFIX_RX.sub("", str(r["name"]).strip())
            leg = r.get("python")
            if name not in per:
                per[name] = dict({k: r[k] for k in _SLOW_COMPACT if k in r}, legs=[])
            if leg and leg not in per[name]["legs"]:
                per[name]["legs"].append(leg)
            if kind == "unit" and str(r.get("id")) in newest:   # the slowest leg's
                per[name]["newest_s"] = max(newest[str(r["id"])], per[name].get("newest_s", 0))
            elif kind == "unit":
                per[name].setdefault("newest_unread", []).append(str(leg or "?"))
        top = next(iter(per.values()))
        target = key.split(":", 3)[3]
        legs = sorted({str(r["python"]) for r in rs if r.get("python")})
        nums = _budget_nums(top, max(rs, key=lambda r: r["measured_s"] if _num(
            r.get("measured_s")) else 0), leave_factor)
        if kind == "unit":
            n = len(per)
            summary = (f"[over budget] {n} unit test{'s' if n != 1 else ''} in `{target}` "
                       f"({repo}; slowest {nums}{_newest_note(per)})")
        elif kind == "gate":
            summary = f"[over budget] CI gate {repo}: {target} — {nums}"
        elif kind == "script":
            summary = f"[over budget] smoke script {repo}: {target} — {nums}"
        else:
            summary = f"[over budget] import {target} ({repo}) — {nums}"
        if legs:
            summary += f" on py {', '.join(legs)}"
        out.append(Finding(
            key=key, source="timing", repo=repo,
            paths=[target] if kind in ("unit", "script") else [],
            summary=summary[:240], witness=SLOW_WITNESS, tier_floor="judge",
            lane="any" if kind == "gate" else "local-dev",
            evidence={"kind": kind, "name": target, "status": "yellow",
                      "action": IMPORT_ACTION if kind == "import" else SLOW_ACTION,
                      "why": ["over budget"], "budget_s": top.get("budget_s"),
                      "measured_s": top.get("measured_s"), "legs": legs,
                      "carried": any(r.get("carried") for r in rs),
                      "run_url": top.get("run_url"),
                      **({"tests": len(per)} if kind == "unit" else {}),
                      "rows": list(per.values())[:SLOW_TOP],
                      "regressed": [], "folded": []}))
    return out


def import_repos(board: dict) -> dict:
    """{package: repo} from every board row naming both (Heart's import rows,
    its `import_time` monitoring rows); a package two repos claim is left out."""
    seen: dict = {}
    perf = (board or {}).get("performance") or {}
    unit = perf.get("unit") if isinstance(perf.get("unit"), dict) else {}
    rows = [(r.get("package"), r.get("repo")) for k in ("imports", "slowed_imports")
            for r in unit.get(k) or [] if isinstance(r, dict)]
    rows += [(r.get("name"), r.get("repo")) for r in perf.get("over_budget") or []
             if isinstance(r, dict) and r.get("kind") == "import"]
    rows += [((m.get("evidence") or {}).get("package"), (m.get("evidence") or {}).get("repo"))
             for m in ((board or {}).get("monitoring") or {}).get("findings") or []
             if isinstance(m, dict) and m.get("family") == "import_time"
             and isinstance(m.get("evidence"), dict)]
    for pkg, repo in rows:
        if pkg and repo:
            seen.setdefault(str(pkg).strip(), set()).add(str(repo).strip())
    return {p: next(iter(r)) for p, r in seen.items() if len(r) == 1}


def _mon_import(m: dict, repos: dict):
    """(repo, package) of an `import_time` monitoring row, or None (its
    `:coverage` roll-up, or a package no board row ties to one repo)."""
    if m.get("family") != "import_time" or monitoring_key(m).endswith(":coverage"):
        return None
    ev = m.get("evidence") if isinstance(m.get("evidence"), dict) else {}
    pkg = str(ev.get("package") or "").strip()
    repo = str(ev.get("repo") or "").strip() or repos.get(pkg, "")
    return (repo, pkg) if pkg and repo else None


_TIMING_NOUN = {"gate": "CI gate", "script": "smoke script", "unit": "unit test"}


def _timing_summary(kind, repo, name, row) -> str:
    sec = row.get("median_s", row.get("seconds", row.get("latest_seconds")))
    base = row.get("baseline_s", row.get("prev_s", row.get("baseline_seconds")))
    ratio = row.get("ratio")
    nums = ""
    if isinstance(sec, (int, float)):
        nums = f": {sec:g}s"
        if isinstance(base, (int, float)):
            nums += f" vs {base:g}s baseline"
        if isinstance(ratio, (int, float)):
            nums += f" (x{ratio:g})"
    state = row.get("state") or row.get("status") or "flagged"
    return f"[{state}] slowed {_TIMING_NOUN[kind]} {repo}: {name}{nums}"


def timing_findings(board: dict) -> list[Finding]:
    """Heart-flagged slowed timings → findings keyed `timing:<kind>:<repo>:<name>`:
    `performance.gates`/`scripts`/`unit` rows whose `state` is warn, slowed or
    red (plus the `slowed` lists), and the red/yellow `ci_timing`,
    `smoke_timings` and `unit_test_timing` monitoring rows. One finding per
    key, however many rows (run ids, python versions) report it. Judge
    always (a slow witness). Stale when Heart marks every monitoring row for
    the key not fresh, or stale, and none flags it fresh.

    A flagged row that is a FAILURE (`failure_reason`) is never a slowdown: a
    smoke script becomes `smoke:<repo>:<entry>` (fix it, reproduce first;
    witness: passes under the smoke cap). A failing gate (a `performance.gates`
    row or a `ci_timing` monitoring row) is the monitoring `ci_status` rows'
    to file when one in a KNOWN status (red, yellow or green: `CI_KNOWN`)
    lists its `ci:<repo>:<workflow>` key, or its repo-level `ci:<repo>` —
    that row decides. A grey, stale or `na` row decides nothing. When none
    does, the failure would be lost, so it is filed here under that same
    `ci:` key (M8, PyAutoBrain#772): judge, lane `any`, monitoring's
    witness, evidence `{kind: gate, failure, rows}`; the cross-source dedupe
    lets a monitoring or release finding of the key win.
    A gate is a slowdown only on `_gate_slowdown`.

    M3b (PyAutoBrain#774): the over-budget findings (`slow_findings`) come
    first, and one draft per target: a `timing:unit:` test inside a
    `slow:unit:` file, a `timing:gate:` with a `slow:gate:` key and a
    `timing:script:` with a `slow:script:` key are not listed on their own —
    their rows join the slow finding's `regressed` evidence, their keys its
    `folded` (so `carried_keys` keeps their old drafts open). A `smoke:` or
    `ci:` key never folds: a failure is not a slowdown. Heart's import
    regressions (`performance.unit.slowed_imports`, red/yellow `import_time`
    rows) join the `timing:import:<repo>:<pkg>` key, over budget or not."""
    slow = {f.key: f for f in slow_findings(board)}
    found: dict[str, Finding] = {}
    fresh_flag, stale_flag = set(), set()
    ci_keys = {monitoring_key(m) for m in ((board or {}).get("monitoring") or {})
               .get("findings") or [] if isinstance(m, dict)
               and m.get("family") == "ci_status" and m.get("status") in CI_KNOWN}

    def classify(kind, repo, name, row, path="", summary=""):
        """(key, kind, failure) or None when the row is not this source's."""
        if not repo or not name:
            return None
        why = failure_reason(row, path, summary)
        if kind == "gate" and why:
            ci = _ci_key(repo, name)
            covered = ci in ci_keys or _ci_key(repo) in ci_keys
            return None if covered else (ci, "ci", why)
        if kind == "gate":
            return None if not _gate_slowdown(row) else \
                (timing_key(kind, repo, name), kind, "")
        if kind == "script" and why:
            return smoke_key(repo, name), "smoke", why
        return timing_key(kind, repo, name), kind, ""

    def regressed(sf, key, row, origin, compact):
        ev = sf.evidence
        if "regressed" not in ev["why"]:
            ev["why"].append("regressed")
        if key not in ev["folded"]:
            ev["folded"].append(key)
        ev["regressed"].append({"from": origin, "key": key, **compact})
        if str(row.get("status") or row.get("state") or "").lower() == "red":
            ev["status"] = "red"

    def add(cls, repo, name, row, origin):
        key, kind, why = cls
        compact = {k: v for k, v in row.items()
                   if k not in ("spark", "baseline_run_ids", "action")}
        if kind in ("unit", "gate", "script") and not why:
            sf = slow.get(slow_key(kind, repo, name))
            if sf is not None:   # one draft per target: fold into the slow finding
                regressed(sf, key, row, origin, compact)
                return
        f = found.get(key)
        if f is None:
            name = PY_SUFFIX_RX.sub("", str(name).strip())
            path = name.split("::", 1)[0] if kind == "unit" else \
                name if kind in ("script", "smoke") else ""
            if kind == "ci":   # a failing gate no ci_status row lists (M8)
                f = found[key] = Finding(
                    key=key, source="timing", repo=str(repo).strip(), paths=[],
                    summary=(f"[red] failing CI gate {repo}: {name} — {why}; no "
                             "monitoring ci_status row lists it")[:240],
                    witness=MONITORING_WITNESS, tier_floor="judge", lane="any",
                    evidence={"kind": "gate", "failure": why, "rows": []})
            else:
                if kind == "smoke":
                    state = row.get("state") or row.get("status") or "red"
                    summary = (f"[{state}] failing or timed-out smoke script {repo}: "
                               f"{name} — {why}")
                    witness, action = SMOKE_WITNESS, SMOKE_ACTION
                else:
                    summary = _timing_summary(kind, repo, name, row)
                    witness, action = TIMING_WITNESS, TIMING_ACTION
                f = found[key] = Finding(
                    key=key, source="timing", repo=str(repo).strip(),
                    paths=[path] if path else [], summary=summary[:240],
                    witness=witness, tier_floor="judge",
                    lane="any" if kind == "gate" else "local-dev",
                    evidence={"kind": kind, "name": name, "action": action,
                              "status": "red" if kind == "smoke" else "yellow",
                              "rows": [], **({"failure": why} if why else {})})
        # The richest row names the baseline (a smoke or ci finding has none).
        if kind not in ("smoke", "ci") and "baseline" not in f.summary:
            better = _timing_summary(kind, f.repo, f.evidence["name"], row)[:240]
            if "baseline" in better:
                f.summary = better
        st = str(row.get("status") or row.get("state") or "").lower()
        if st == "red":
            f.evidence["status"] = "red"
        f.evidence["rows"].append({"from": origin, **compact})

    repos = import_repos(board)
    imp_fresh, imp_stale = set(), set()

    def add_import(repo, pkg, row, origin):
        key = slow_key("import", repo, pkg)
        compact = {k: v for k, v in row.items()
                   if k not in ("spark", "baseline_run_ids", "action", "budget", "prompt")}
        sf = slow.get(key)
        if sf is None:
            sec = row.get("seconds", row.get("latest_seconds"))
            base = row.get("baseline_s", row.get("baseline_seconds"))
            ratio = row.get("ratio")
            nums = f": {_secs(sec)} s vs {_secs(base)} s baseline" + (
                f" (x{ratio:g})" if _num(ratio) else "")
            state = row.get("state") or row.get("status") or "flagged"
            sf = slow[key] = Finding(
                key=key, source="timing", repo=repo, paths=[],
                summary=f"[{state}] slowed import {pkg} ({repo}){nums}"[:240],
                witness=SLOW_WITNESS, tier_floor="judge", lane="local-dev",
                evidence={"kind": "import", "name": pkg, "status": "yellow",
                          "action": IMPORT_ACTION, "why": [], "rows": [],
                          "regressed": [], "folded": []})
        elif "regressed" not in sf.evidence["why"] and _num(row.get("ratio")):
            sf.summary = f"{sf.summary}; regressed x{row['ratio']:g} vs baseline"[:240]
        regressed(sf, key, row, origin, compact)
        sf.evidence["folded"].remove(key)   # its own key: nothing folded

    unit = ((board or {}).get("performance") or {}).get("unit")
    for r in (unit.get("slowed_imports") if isinstance(unit, dict) else None) or []:
        if isinstance(r, dict) and r.get("package") and r.get("repo") and str(
                r.get("state") or "").lower() not in ("ok", "green", "within"):
            add_import(str(r["repo"]).strip(), str(r["package"]).strip(), r, "performance")
            imp_fresh.add(slow_key("import", r["repo"], r["package"]))
    for kind, repo, name, row in _perf_rows(board):
        cls = classify(kind, repo, name, row)
        if cls:
            add(cls, repo, name, row, "performance")
    for m in ((board or {}).get("monitoring") or {}).get("findings") or []:
        if not isinstance(m, dict):
            continue
        imp = _mon_import(m, repos)
        if imp is not None:
            ikey = slow_key("import", *imp)
            if m.get("fresh") is False or m.get("status") in ("stale", "grey"):
                imp_stale.add(ikey)
            if m.get("status") in FILED_STATUSES:
                if m.get("fresh") is not False:
                    imp_fresh.add(ikey)
                ev = m.get("evidence") if isinstance(m.get("evidence"), dict) else {}
                add_import(imp[0], imp[1], {"status": m.get("status"), "id": m.get("id"),
                                            "observed_at": m.get("observed_at"), **ev},
                           "monitoring")
            continue
        parsed = _mon_timing(m)
        if parsed is None:
            continue
        ev = m.get("evidence") if isinstance(m.get("evidence"), dict) else {}
        row = {"status": m.get("status"), "id": m.get("id"),
               "observed_at": m.get("observed_at"), **ev}
        if parsed[0] == "gate" and "state" not in ev:
            row["state"] = ""   # a monitoring status alone is not a slowdown state
        cls = classify(*parsed, row, path=str(m.get("source") or ""),
                       summary=str(m.get("summary") or ""))
        if cls is None:
            continue
        key = cls[0]
        if m.get("fresh") is False or m.get("status") in ("stale", "grey"):
            stale_flag.add(key)
        if m.get("status") not in FILED_STATUSES:
            continue
        if m.get("fresh") is not False:
            fresh_flag.add(key)
        add(cls, parsed[1], parsed[2], row, "monitoring")
    for key, f in found.items():
        f.stale = key in stale_flag and key not in fresh_flag
        f.evidence["rows"] = f.evidence["rows"][:6]
    for key, f in slow.items():
        f.evidence["regressed"] = f.evidence["regressed"][:6]
        # Only an import key listed by not-fresh monitoring rows alone is stale.
        f.stale = (not f.evidence["rows"] and key in imp_stale and key not in imp_fresh)
    return list(slow.values()) + list(found.values())


# --- CLI noise (M7d) -------------------------------------------------------------

#: A dotted Python module name (a first-party module maps to a file).
_MODULE_RX = re.compile(r"^[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*$")


#: PyAutoBrain#791: the reviewed list of expected noise messages (intended
#: log lines and warnings), dropped before keying. Format and review rule: the
#: file's own header.
NOISE_EXPECTED_PATH = Path(__file__).resolve().parent / "noise_expected.yaml"
NOISE_EXPECTED_FIELDS = ("warncls", "module", "msg", "why", "added")
_ADDED_RX = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def load_noise_expected(path=None) -> tuple[list[dict] | None, str]:
    """(entries, "") from the reviewed expected-message list, or (None, why)
    when it is malformed — unreadable, not `expected: [...]`, an entry with a
    missing, extra or empty field, an `added` that is not YYYY-MM-DD, a `msg`
    that is not an anchored (`^...$`) valid regex, or a duplicate entry. Never
    a partial list: one bad entry refuses the whole file (fail closed). Each
    entry comes back with its compiled `rx`."""
    path = Path(path) if path is not None else NOISE_EXPECTED_PATH
    try:
        import yaml
        doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001 — any failure refuses, never all-clear
        return None, f"expected-message list {path.name} unreadable ({type(e).__name__}: {e})"
    if not isinstance(doc, dict) or set(doc) != {"expected"} \
            or not isinstance(doc["expected"], list):
        return None, f"expected-message list {path.name} is not one `expected:` list"
    out, seen = [], set()
    for i, e in enumerate(doc["expected"]):
        where = f"expected-message list {path.name} entry {i + 1}"
        if not isinstance(e, dict) or set(e) != set(NOISE_EXPECTED_FIELDS):
            return None, f"{where}: fields must be exactly {', '.join(NOISE_EXPECTED_FIELDS)}"
        vals = {k: str(e[k]).strip() if e[k] is not None else "" for k in NOISE_EXPECTED_FIELDS}
        empty = [k for k, v in vals.items() if not v]
        if empty:
            return None, f"{where}: empty {', '.join(empty)}"
        if not _ADDED_RX.match(vals["added"]):
            return None, f"{where}: added {vals['added']!r} is not YYYY-MM-DD"
        if not (vals["msg"].startswith("^") and vals["msg"].endswith("$")):
            return None, f"{where}: msg {vals['msg']!r} is not anchored (^...$)"
        try:
            rx = re.compile(vals["msg"])
        except re.error as err:
            return None, f"{where}: msg {vals['msg']!r} is not a regex ({err})"
        trip = (vals["warncls"], vals["module"], vals["msg"])
        if trip in seen:
            return None, f"{where}: duplicates an earlier entry"
        seen.add(trip)
        out.append(dict(vals, rx=rx))
    return out, ""


def noise_is_expected(row: dict, expected) -> bool:
    """Whether a `performance.noise` row matches an expected entry: `warncls`
    and `module` exactly, `msg` as a full match of the anchored regex."""
    warncls = str(row.get("warncls") or "").strip()
    module = str(row.get("module") or "").strip()
    msg = str(row.get("msg") or "").strip()
    return any(e["warncls"] == warncls and e["module"] == module and e["rx"].fullmatch(msg)
               for e in expected or ())


def noise_expected_keys(board, expected) -> list[str]:
    """The distinct, well-formed noise keys of the block's rows that match
    `expected` (`noise_is_expected`): dropped before keying, counted apart."""
    out = []
    for row in (noise_block(board) or {}).get("rows") or []:
        if not isinstance(row, dict):
            continue
        repo, key = str(row.get("repo") or "").strip(), str(row.get("key") or "").strip()
        if repo and key.startswith(f"noise:{repo}:") and key not in out \
                and noise_is_expected(row, expected):
            out.append(key)
    return out


def noise_block(board) -> dict | None:
    """The board's `performance.noise` block (Heart M7c), or None."""
    perf = (board or {}).get("performance")
    block = perf.get("noise") if isinstance(perf, dict) else None
    return block if isinstance(block, dict) else None


def has_noise(board) -> bool:
    """Whether the board publishes Heart's CLI-noise block (M7c)."""
    return noise_block(board) is not None


def noise_missing(board) -> list[dict]:
    """[{repo, reason}]: the repos Heart lists under `coverage.repos_missing`
    (no `cli_noise.json` since M7a, a failed listing or download, no main
    artifact). Their noise is unknown, never "quiet"."""
    cov = (noise_block(board) or {}).get("coverage")
    rows = (cov.get("repos_missing") if isinstance(cov, dict) else None) or []
    return [{"repo": str(m.get("repo")).strip(), "reason": str(m.get("reason") or "")}
            for m in rows if isinstance(m, dict) and str(m.get("repo") or "").strip()]


def noise_over_cut(board) -> list[str]:
    """The read repos with more keys than the block shows (`distinct` over
    `shown`, at most `top_n`): a key below the cut is unlisted, not fixed."""
    block = noise_block(board) or {}
    top = block.get("top_n") if _num(block.get("top_n")) else None
    per = block.get("repos") if isinstance(block.get("repos"), dict) else {}
    shown_rows: dict = {}
    for r in block.get("rows") or []:
        if isinstance(r, dict) and r.get("repo"):
            shown_rows[str(r["repo"]).strip()] = shown_rows.get(str(r["repo"]).strip(), 0) + 1
    out = set()
    for repo in set(per) | set(shown_rows):
        entry = per.get(repo) if isinstance(per.get(repo), dict) else {}
        shown = entry.get("shown") if _num(entry.get("shown")) else shown_rows.get(repo, 0)
        if _num(entry.get("distinct")):
            over = entry["distinct"] > shown
        else:   # no count: a full top-N page may hide more
            over = top is not None and shown >= top
        if over:
            out.add(str(repo).strip())
    return sorted(out)


def noise_uncovered(board) -> list[dict]:
    """[{repo, reason}], one per repo the block does not fully cover: listed
    missing (Heart's reason), a leg missing, a plugin error, or rows of a repo
    absent from `repos_read`. The over-cut repos are `noise_over_cut`'s."""
    block = noise_block(board) or {}
    cov = block.get("coverage") if isinstance(block.get("coverage"), dict) else {}
    read = {str(r).strip() for r in cov.get("repos_read") or []}
    why: dict = {}
    for m in noise_missing(board):
        why.setdefault(m["repo"], []).append(m["reason"] or "listed missing")
    for m in cov.get("legs_missing") or []:
        if isinstance(m, dict) and str(m.get("repo") or "").strip():
            why.setdefault(str(m["repo"]).strip(), []).append(
                f"leg {m.get('source') or '?'}/{m.get('python') or '?'} missing"
                + (f" ({str(m['reason'])[:60]})" if m.get("reason") else ""))
    for m in cov.get("errors") or []:
        if isinstance(m, dict) and str(m.get("repo") or "").strip():
            why.setdefault(str(m["repo"]).strip(), []).append(
                f"plugin error on {m.get('source') or '?'}/{m.get('python') or '?'}")
    for r in block.get("rows") or []:
        repo = str(r.get("repo") or "").strip() if isinstance(r, dict) else ""
        if repo and repo not in read and "not in repos_read" not in why.get(repo, []):
            why.setdefault(repo, []).append("not in repos_read")
    return [{"repo": r, "reason": "; ".join(why[r])} for r in sorted(why)]


def noise_unknown_repos(board) -> set:
    """The repos whose `noise:` keys a read of this board cannot close:
    `noise_uncovered` (listed missing, a leg missing, a plugin error, not in
    `repos_read`) and the over-cut ones (`noise_over_cut`)."""
    return {m["repo"] for m in noise_uncovered(board)} | set(noise_over_cut(board))


def _noise_unread(key: str, board) -> bool:
    """Whether `key` (a `noise:<repo>:` key) is of a repo the block cannot speak for:
    `noise_unknown_repos`, or a repo absent from `repos_read`."""
    repo = key.split(":", 2)[1] if key.count(":") >= 2 else ""
    if not repo:
        return False
    cov = (noise_block(board) or {}).get("coverage")
    read = {str(r).strip() for r in ((cov or {}).get("repos_read") or [])} \
        if isinstance(cov, dict) else set()
    return repo not in read or repo in noise_unknown_repos(board)


def noise_checkouts() -> dict:
    """{lower-cased repo name: local checkout}, best effort (the workspace
    root, `PYAUTO_ROOT` first): only to tell a package's `__init__.py` from a
    module file. No root, no checkouts — never an error."""
    try:
        agents = Path(__file__).resolve().parents[2]
        if str(agents) not in sys.path:
            sys.path.insert(0, str(agents))
        from _repo_paths import iter_checkouts
        root = os.environ.get("PYAUTO_ROOT")
        if not root:
            from _pyauto_root import pyauto_root
            root = pyauto_root()
        return {p.name.lower(): p for p in iter_checkouts(Path(root))}
    except Exception:  # noqa: BLE001 — paths are a hint, never a gate
        return {}


def noise_packages() -> dict:
    """{package: repo} from the body map's `package:` fields, best effort: a
    first-party module of ANOTHER library (one library's warning raised in
    another library's test) lives in that library's checkout. No body map, {}."""
    try:
        from _sizing import _body_map_specs
        return {str(s["package"]).strip(): n for n, s in _body_map_specs().items()
                if isinstance(s, dict) and s.get("package")}
    except Exception:  # noqa: BLE001 — paths are a hint, never a gate
        return {}


def noise_owner(module: str, packages) -> str:
    """The library a first-party module belongs to, from {package: repo}
    (`noise_packages`): its top-level package, or for a test module
    (`test_<pkg>.…`) that package's library; "" when unknown."""
    top = str(module or "").split(".", 1)[0]
    pk = packages or {}
    return pk.get(top) or (pk.get(top[5:]) if top.startswith("test_") else "") or ""


def noise_module_path(module: str, origin: str, path: str = "", checkout=None) -> str:
    """The repo-relative file a FIRST-PARTY module lives in (`pkg.sub.mod` →
    `pkg/sub/mod.py`, a package → `pkg/sub/__init__.py`), "" for a third-party
    or non-file module (`<frozen …>`, `<unknown>`) or when it is not known. A
    workspace `<script>` takes the row's own `path`. A local checkout's files
    decide; without one, only what is certain maps: a bare top-level name (a
    library's package, `pkg/__init__.py`) and a pytest file (a last part
    `test_*`, `….py`). Any other dotted module could be a module or a
    package, so it has no path rather than a guess."""
    module = str(module or "").strip()
    if origin != "first_party":
        return ""
    if module == "<script>":
        return str(path or "").strip()
    if not _MODULE_RX.match(module):
        return ""
    rel = module.replace(".", "/")
    if checkout is not None:
        try:
            if (Path(checkout) / f"{rel}.py").is_file():
                return f"{rel}.py"
            if (Path(checkout) / rel / "__init__.py").is_file():
                return f"{rel}/__init__.py"
        except OSError:
            pass
        return ""   # the checkout has neither file: not known
    if "." not in module:
        return f"{rel}/__init__.py"
    if module.rsplit(".", 1)[1].startswith("test_"):
        return f"{rel}.py"
    return ""


def noise_findings(board: dict, checkouts=None, packages=None,
                   expected=None) -> list[Finding]:
    """Heart's `performance.noise` rows → one judge finding per noise key
    (`noise:<repo>:<warncls>:<module>:<msg>`, Heart's key verbatim). A first-
    party module carries its file as the path; a third-party one has none, and
    its evidence's `first_nodeid` (the first test that triggered it) is where
    the call site lives. Third-party rows are filed too (human choice 1). A
    first-party module's library comes from `packages` ({package: repo},
    `noise_owner`); with none known it has no path. A module of ANOTHER library
    keeps the noise repo as the finding's repo (the key's), names the owning
    library as `path_repo` and writes its path as `<owner>/<path>` (the writer
    lists the owner under `Repos:` and says the fix lands there).

    One cross-library call site observed by several libraries' tests gives one
    key per observing repo (Heart keys per repo), so it may file more than one
    draft; the judge cap (3 per run) round-robins across sources, so noise
    never crowds the others out. A board with no block gives none (the read
    says so, `noise_read`).

    A row matching the reviewed expected-message list (`expected`, else
    `load_noise_expected()`; PyAutoBrain#791) is dropped before it is keyed.
    A malformed list gives NO findings (fail closed; `noise_read` makes the
    read UNREAD and says why)."""
    block = noise_block(board)
    if block is None:
        return []
    if expected is None:
        expected, _ = load_noise_expected()
        if expected is None:
            return []
    per = block.get("repos") if isinstance(block.get("repos"), dict) else {}
    cos = {str(k).lower(): v for k, v in (checkouts or {}).items()}
    out, seen = [], set()
    for row in block.get("rows") or []:
        if not isinstance(row, dict):
            continue
        repo, key = str(row.get("repo") or "").strip(), str(row.get("key") or "").strip()
        if not repo or not key.startswith(f"noise:{repo}:") or key in seen:
            continue
        seen.add(key)
        if noise_is_expected(row, expected):
            continue
        module = str(row.get("module") or "").strip()
        origin = "first_party" if row.get("origin") == "first_party" else "third_party"
        owner = repo if module == "<script>" else noise_owner(module, packages)
        path = noise_module_path(module, origin, row.get("path") or "",
                                 cos.get(owner.lower())) if owner else ""
        count = row.get("count") if _num(row.get("count")) else None
        warncls = str(row.get("warncls") or "Warning")
        who = "first-party" if origin == "first_party" else "third-party"
        summary = (f"[noise] {warncls} from {module or '?'} ({repo}, {who}"
                   + (f", {count:g} records" if count is not None else "") + "): "
                   + str(row.get("msg") or "").strip())
        entry = per.get(repo) if isinstance(per.get(repo), dict) else {}
        out.append(Finding(
            key=key, source="noise", repo=repo,
            paths=[] if not path else [path] if owner == repo else [f"{owner}/{path}"],
            summary=summary[:240], witness=NOISE_WITNESS, tier_floor="judge",
            lane="local-dev",
            evidence={"warncls": warncls, "module": module, "origin": origin,
                      "kind": row.get("kind"), "msg": row.get("msg"), "count": count,
                      "legs": row.get("by_leg") if isinstance(row.get("by_leg"), dict)
                      else {},
                      "first_nodeid": str(row.get("first_nodeid") or ""),
                      "run_urls": list(entry.get("run_urls") or [])[:4],
                      "observed_at": block.get("observed_at"),
                      **({"path_repo": owner} if owner and owner != repo else {}),
                      "action": NOISE_ACTION}))
    return out


def noise_read(board_read: dict | None, expected=None,
               expected_why: str = "") -> dict | None:
    """The noise source's read: the board read plus `has_noise` and
    `repos_missing` ([{repo, reason}], `noise_missing`), `uncovered` (every
    repo not fully covered, with why: `noise_uncovered`) and `over_cut`
    (`noise_over_cut`), M7d. A board with no `performance.noise` (pre-M7c) is
    PARTIAL: nothing filed, nothing closed. A missing repo files and closes
    nothing for that repo only (`read_carries`); the others still file.

    PyAutoBrain#791: `expected` (the reviewed expected-message list, else
    `load_noise_expected()`) adds `expected` (how many keys it dropped) and
    `expected_keys`. A malformed list (`expected_why`) makes the read UNREAD:
    nothing filed, nothing closed, exit 3."""
    if not board_read or not isinstance(board_read.get("data"), dict):
        return board_read
    board = board_read["data"]
    if not has_noise(board):
        return dict(board_read, has_noise=False, repos_missing=[], uncovered=[],
                    over_cut=[], partial=True, stale=True, why=PRE_M7C_NOTE)
    if expected is None and not expected_why:
        expected, expected_why = load_noise_expected()
    if expected is None:
        return dict(board_read, ok=False, stale=True, has_noise=True,
                    why=f"refused: {expected_why or 'expected-message list not loaded'}")
    keys = noise_expected_keys(board, expected)
    return dict(board_read, has_noise=True, repos_missing=noise_missing(board),
                uncovered=noise_uncovered(board), over_cut=noise_over_cut(board),
                observed_at=(noise_block(board) or {}).get("observed_at"),
                expected=len(keys), expected_keys=keys)


def release_timing_key(f: Finding, timing_keys) -> str:
    """The `timing:unit:` key a release-verdict unit-test timing line is about,
    when the timing source lists it, else "" — so one slow test is one key."""
    ev = f.evidence or {}
    if ev.get("rule") != "unit-test":
        return ""
    text = str(ev.get("text") or "").strip()
    m = TEST_STATUS_LINE_RX.match(text)
    cut = None if m else TEST_CUT_LINE_RX.match(text)
    full = (m or cut)["id"] if (m or cut) else ""
    if "/" not in full:
        return ""
    repo, nodeid = full.split("/", 1)
    want = timing_key("unit", repo, nodeid)
    if m:
        return want if want in timing_keys else ""
    return next((k for k in sorted(timing_keys) if k.startswith(want)), "")


def dedupe(findings) -> list[Finding]:
    """One finding per key; the earlier source wins (census, then monitoring,
    then release). A repo-level `ci:<repo>` gives way to any `ci:<repo>:*`."""
    seen, out = set(), []
    for f in findings:
        if f.key in seen:
            continue
        seen.add(f.key)
        out.append(f)
    wf_repos = {f.key.split(":")[1] for f in out
                if f.key.startswith("ci:") and f.key.count(":") >= 2}
    return [f for f in out if not (f.key.startswith("ci:") and f.key.count(":") == 1
                                   and f.key[3:] in wf_repos)]


def collect_raw(census=None, board=None, heart=None, sources=SOURCES,
                organs=frozenset(), hygiene=None, now=None, checkouts=None,
                packages=None, noise_expected=None) -> dict:
    """{source: [Finding]} before the cross-source dedupe — what each source
    itself lists. The writer clears a key only when no freshly read source
    lists it, whichever source won the dedupe. The hygiene source lists
    per mode (`hygiene:<mode>`), from the ledger line `hygiene`.

    A release-verdict unit-test timing line about a test the timing source
    lists is dropped from the release list: one slow test is one key (the
    timing one, filed with timing's action text, not "fix the test")."""
    out = {}
    if "census" in sources:
        # One whole source (the loader picks it): the census document given,
        # else the board's census rows. Never a merge of the two.
        rows = (census or {}).get("rows") if census is not None else \
            board_census_rows(board) if board is not None else []
        out["census"] = census_findings({"rows": rows or []}, now)
    if "monitoring" in sources and board is not None:
        out["monitoring"] = monitoring_findings(board, organs)
    if "timing" in sources and board is not None:
        out["timing"] = timing_findings(board)
    if "noise" in sources and board is not None:
        out["noise"] = noise_findings(board, checkouts, packages, noise_expected)
    if "release" in sources and heart is not None:
        rel = release_findings(heart, organs, board)
        tkeys = {f.key for f in out.get("timing") or []}
        out["release"] = [f for f in rel if not (
            (f.evidence or {}).get("timing") or human_only_reason(f))
            or not release_timing_key(f, tkeys)]
    if "hygiene" in sources and hygiene is not None:
        out.update(hygiene_findings(hygiene))
    return out


def budget_incomplete(board: dict) -> list[str]:
    """The `<repo>/<py>` legs Heart marks budget-incomplete
    (`performance.budget.complete` false): their over-budget rows may be
    missing, so their `slow:` keys are never closed (M3b)."""
    perf = (board or {}).get("performance") or {}
    comp = (perf.get("budget") if isinstance(perf.get("budget"), dict) else {}).get("complete")
    if not isinstance(comp, dict):
        return []
    return sorted(str(k) for k, v in comp.items() if v is not True)


def has_over_budget(board: dict) -> bool:
    """Whether the board publishes Heart's over-budget rows (M3a)."""
    perf = (board or {}).get("performance") or {}
    return isinstance(perf.get("over_budget"), list)


def read_carries(key: str, reads: dict) -> bool:
    """Whether the usable timing read cannot know `key`'s state although it
    does not list it (M3b): a `slow:` or `timing:import:` key of a repo with a
    budget-incomplete leg (`budget_incomplete`: budget legs are library/python
    legs, where imports are measured too), or any `slow:` key on a board with
    no `over_budget` (pre-M3a). `close_stale` keeps such a draft open; it is
    read from the board itself, so `carried_keys` stays a plain set.

    M7d: a `noise:<repo>:` key the noise read cannot know — its repo missing
    (`coverage.repos_missing`), unread, with a leg missing or a plugin error,
    or over the block's top-N cut (`noise_unknown_repos`) — or any `noise:` key
    on a board with no `performance.noise`."""
    if key.startswith("noise:"):
        r = (reads or {}).get("noise")
        if not (r and r.get("ok") and not r.get("stale") and not r.get("partial")
                and isinstance(r.get("data"), dict)):
            return False
        return not has_noise(r["data"]) or _noise_unread(key, r["data"])
    r = (reads or {}).get("timing")
    if not (r and r.get("ok") and not r.get("stale") and not r.get("partial")
            and isinstance(r.get("data"), dict)):
        return False
    board = r["data"]
    if key.startswith("slow:") and not has_over_budget(board):
        return True
    if not key.startswith(("slow:", "timing:import:")):
        return False
    parts = key.split(":", 3)
    repo = parts[2] if len(parts) > 3 else ""
    return bool(repo) and repo in {leg.rsplit("/", 1)[0] for leg in budget_incomplete(board)}


def fold_needles(findings) -> dict:
    """{key: [key, *folded]} for each finding that folded other keys (M3b):
    a draft already filed for a folded `timing:` key is "mentioned by" for
    the `slow:` finding, so one target keeps one draft."""
    return {f.key: [f.key, *(f.evidence or {}).get("folded")]
            for f in findings if (f.evidence or {}).get("folded")}


def carried_keys(raw: dict, reads: dict) -> set:
    """Every key a fresh (usable) read CARRIES, in any status (M8,
    PyAutoBrain#772) — the set a stale generated draft must be absent from
    before it is closed. `present` (what the sources list) leaves out a
    grey or stale board row and a stale release reason: there the key's
    state is unknown, not fixed. So this is the listed keys, plus every
    monitoring row of any status through `monitoring_key` (the per-row
    timing families also as their `timing:`/`smoke:`/failing-gate `ci:`
    keys; excluded families aside, except `no_run_census`, whose key is the
    census source's), plus every release reason's key of any severity or
    class. A source that is unread, stale or partial adds nothing.

    M3b: a usable timing read also carries every `import_time` row's
    `timing:import:` key and the `timing:` keys folded into a `slow:`
    finding. The keys a budget-incomplete or pre-M3a read cannot know are
    `read_carries`'s, which `close_stale` asks per key."""
    def usable(r):
        return bool(r) and r.get("ok") and not r.get("stale") and not r.get("partial")
    out = {f.key for s, fs in raw.items() if usable(reads.get(s)) for f in fs}
    board = None
    for s in ("monitoring", "timing"):
        r = reads.get(s)
        if usable(r) and isinstance(r.get("data"), dict):
            board = r["data"]
            break
    for m in ((board or {}).get("monitoring") or {}).get("findings") or []:
        if not isinstance(m, dict) or (m.get("family") in EXCLUDED_FAMILIES
                                       and m.get("family") != "no_run_census"):
            continue
        out.add(monitoring_key(m))
        parsed = _mon_timing(m)
        if parsed:
            kind, repo, name = parsed
            out.add(timing_key(kind, repo, name))
            out.add(smoke_key(repo, name) if kind == "script" else
                    _ci_key(repo, name) if kind == "gate" else "")
    tread = reads.get("timing")
    if usable(tread) and isinstance(tread.get("data"), dict):
        tboard = tread["data"]
        for f in raw.get("timing") or []:
            out.update((f.evidence or {}).get("folded") or [])
        repos = import_repos(tboard)
        for m in ((tboard.get("monitoring") or {}).get("findings") or []):
            imp = _mon_import(m, repos) if isinstance(m, dict) else None
            if imp:
                out.add(slow_key("import", *imp))
    heart = (reads.get("release") or {}).get("data") if usable(reads.get("release")) \
        else None
    for reason in (heart or {}).get("reasons") or []:
        if not isinstance(reason, dict):
            continue
        m = ORGAN_CI_RX.match(str(reason.get("text") or ""))
        if m:
            out.add(_ci_key(m["repo"], m["wf"]))
        out |= {_norm_ci(c["key"]) for c in _green.classify(reason) if c.get("key")}
    out.discard("")
    return out


def ordered(raw: dict) -> list[Finding]:
    """`raw`'s findings in source order (`SOURCES`; a hygiene mode at
    `hygiene`'s place), each source's own order kept."""
    rank = {s: i for i, s in enumerate(SOURCES)}
    names = sorted(raw, key=lambda n: (rank.get(base_source(n), 99), n))
    return [f for n in names for f in raw[n]]


def collect(census=None, board=None, heart=None, sources=SOURCES,
            organs=frozenset(), stale_sources=(), raw=None, hygiene=None,
            now=None) -> list[Finding]:
    """All requested sources, deduped. A finding from a source in
    `stale_sources` (over the 6 h rule, or a grey/stale verdict) is flagged
    `stale`, as is a monitoring row Heart itself marks `fresh: false`, a
    timing row Heart marks stale and a hygiene finding of an incomplete mode."""
    raw = raw if raw is not None else collect_raw(census, board, heart, sources, organs,
                                                  hygiene, now)
    out = dedupe(ordered(raw))
    for f in out:
        if f.source in stale_sources:
            f.stale = True
    return out


def human_only_reason(f: Finding) -> str:
    """Why a listed finding is the human's, never a filed fix, or "": a
    release-execution workflow (its witness needs a release run) or a
    release-verdict unit-test timing line (14.2). Since 14.5 the timing source
    files Heart-flagged timings itself, and a release line about a test it
    lists is dropped there (`collect_raw`), so this keeps only the lines it
    does not list."""
    if f.key.startswith("ci:"):
        wf = f.key[3:].partition(":")[2]
        if release_exec(wf):
            return ("human-only: a release-execution workflow — its witness needs a "
                    "release run")
    ev = f.evidence or {}
    if ev.get("rule") == "unit-test" and (
            ev.get("timing") or re.search(r"timing", str(ev.get("text") or ""), re.I)):
        return ("human-only: a unit-test timing line in the release verdict — not a "
                "failing test; the timing source files Heart-flagged slow tests")
    return ""


def needs_ral_reason(f: Finding) -> str:
    """Why a finding needs RAL or a human rather than one unattended laptop
    run, or "" (M1, PyAutoBrain#770). Pure: it reads only `f.summary` and
    `f.evidence` (its free-text reason and its run-time fields, and those of
    its timing rows). RAL-sized is a kill (OOM, SIGKILL, killed), a release
    cap or mode, a run or cap of 1800 s or more, or an hours-long run. A
    plain "times out at the 300s cap" is the smoke cap and a laptop runs it,
    so it is not RAL-sized. Exit 137 (SIGKILL) is a kill; a run or cap
    in seconds, `timeout <n>`, minutes (30 or more) or hours counts by its
    number; a bare "hour" with no number does not."""
    ev = f.evidence if isinstance(f.evidence, dict) else {}
    texts = [str(f.summary or "")] + [str(ev.get(k) or "") for k in _RAL_TEXT_FIELDS]
    text = " ".join(t for t in texts if t)
    m = RAL_KILL_RX.search(text)
    if m:
        return f"killed ({m.group(0)})"
    m = RAL_RELEASE_RX.search(text)
    if m:
        return f"a release-cap run ({m.group(0)})"
    m = RAL_HOURS_RX.search(text)
    if m:
        return f"an hours-long run ({m.group(0).strip()})"
    secs = [float(x) for x in RAL_SECONDS_RX.findall(text)]
    secs += [float(x) for x in RAL_BARE_RX.findall(text)]
    mins = [float(x) for x in RAL_MINUTES_RX.findall(text)]
    if mins and max(mins) >= RAL_MINUTES:
        return f"a run of {max(mins):g} min (>= {RAL_MINUTES} min)"
    rows = [ev] + [r for r in ev.get("rows") or [] if isinstance(r, dict)]
    secs += [float(r[k]) for r in rows for k in _RAL_NUM_FIELDS if _num(r.get(k))]
    if secs and max(secs) >= RAL_SECONDS:
        return f"a run or cap of {max(secs):g} s (>= {RAL_SECONDS} s)"
    return ""


# --- loaders (read-only) ------------------------------------------------------

def _read_json(path: Path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8")), ""
    except (OSError, ValueError) as exc:
        return None, f"{path} unreadable ({str(exc)[:80]})"


def board_url():
    """(url, why): the published board.json beside the Heart feed's state.json."""
    url, why = _green._hf().feed_url()
    return (url.rsplit("/", 1)[0] + "/board.json", "") if url else (None, why)


def fetch_board(url: str, timeout=BOARD_TIMEOUT):
    req = urllib.request.Request(url, headers={"Accept-Encoding": "gzip"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            if resp.headers.get("Content-Encoding") == "gzip":
                raw = gzip.decompress(raw)
        obj = json.loads(raw.decode("utf-8"))
    except (urllib.error.URLError, http.client.HTTPException, EOFError, zlib.error,
            gzip.BadGzipFile, ValueError, OSError) as exc:
        return None, f"board.json unreachable ({exc.__class__.__name__}: {str(exc)[:80]})"
    return (obj, "") if isinstance(obj, dict) else (None, "board.json is not an object")


def _read(data, source, why, age, status=None, partial=False) -> dict:
    ok = isinstance(data, dict) and status != "grey"
    # A negative age (`--at` before the evidence) is unknown, so stale.
    stale = ((not ok) or partial or age is None or age < 0 or age > MAX_AGE_HOURS
             or status == "stale")
    return {"data": data if isinstance(data, dict) else None,
            "source": source if isinstance(data, dict) else "none",
            "why": why, "age_hours": age, "ok": ok, "stale": stale, "partial": partial,
            **({"status": status} if status is not None else {})}


def load_board(board_json: str = "", now=None) -> dict:
    """{data, source, why, age_hours, ok, stale} — a saved board, else the
    published one."""
    if board_json:
        data, why = _read_json(Path(board_json))
        source = f"file {board_json}"
    else:
        url, why = board_url()
        data, why = fetch_board(url) if url else (None, why)
        source = "published board"
    age = _green._hf().age_hours(data.get("ts"), now) if isinstance(data, dict) else None
    return _read(data, source, why, age)


def load_census(census_json: str = "", board_read: dict | None = None, now=None) -> dict:
    """ONE whole census source, the fresher of two: Heart's local
    `no_run_census.json`, or the board's census rows (its `no_run_census`
    monitoring rows are the complete set; `performance.no_run` is a capped
    subset of them). Never a merge: a stale local file must not resurrect
    entries the board has since dropped. The read's age is that source's.

    With the board unreadable and only the local file read, the read is
    `partial` and its `why` carries the board's failure; 14.2 must not clear
    keys from a stale or partial read."""
    path = Path(census_json) if census_json else HEART_STATE_DIR / CENSUS_NAME
    local, lwhy = _read_json(path)
    local = local if isinstance(local, dict) else None
    lage = _green._hf().age_hours(local.get("ts"), now) if local else None
    br = board_read or {}
    board = br.get("data") if br.get("ok") else None
    bage = br.get("age_hours")
    if board is not None and (local is None or (bage is not None
                                                and (lage is None or bage < lage))):
        return _read({"ts": board.get("ts"), "rows": board_census_rows(board)},
                     "board census rows", "", bage)
    if local is not None:
        partial = board is None
        why = (f"board census rows not read ({br.get('why') or 'board unread'})"
               if partial else "")
        return _read(local, f"local {path.name}", why, lage, partial=partial)
    return _read(None, "none", "; ".join(x for x in (lwhy, br.get("why")) if x), None)


#: Set (to 1) by the Brain board's job (`brain_board.yml`): the release source
#: reads Heart's published feed only, never a local `pyauto-heart readiness`.
FEED_ONLY_ENV = "BOARD_HEART_FEED_ONLY"


def load_release(heart_json: str = "", now=None) -> dict:
    h = _green.read_heart(heart_json, now=now,
                          local=os.environ.get(FEED_ONLY_ENV) != "1")
    data = h if h.get("source") != "none" else None
    return _read(data, h.get("source", "none"), h.get("why") or "", h.get("age_hours"),
                 status=str(h.get("status") or "grey").lower())


def ledger_url():
    """(url, why): the published `hygiene_ledger.jsonl` beside the Brain
    board's board.json — the same declared surface the board publishes to
    (the policy's `board: boards: brain`, on the Pages base the Heart feed
    URL derives from the body map, or `BOARD_PAGES_BASE`)."""
    url, why = _green._hf().feed_url()
    if not url:
        return None, why
    base = url.rsplit("/", 2)[0]
    try:
        brain = (_green._hf()._board().load_policy().get("boards") or {}).get("brain")
    except (Exception, SystemExit) as exc:  # noqa: BLE001 — a missing policy is unread
        return None, f"cannot read the board policy ({str(exc)[:80]})"
    if not brain:
        return None, "no `board: boards: brain` in config/policy.yaml"
    return f"{base}/{brain}/{_ledger().LEDGER_NAME}", ""


def fetch_text(url: str, timeout=BOARD_TIMEOUT):
    """(text, why) — GET with the Pages CDN cache bypassed; a 404 is "not
    published" (unread, never "no findings")."""
    req = urllib.request.Request(url, headers={"Cache-Control": "no-cache",
                                               "Pragma": "no-cache"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read().decode("utf-8", "replace"), ""
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None, f"no hygiene ledger published at {url} (404)"
        return None, f"hygiene ledger unreachable (HTTP {exc.code})"
    except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError) as exc:
        return None, f"hygiene ledger unreachable ({exc.__class__.__name__}: {str(exc)[:80]})"


def latest_line(text: str):
    """(line, why): the latest day's line of a ledger body — JSONL, or one
    JSON object (a saved line). A malformed line makes the whole read
    unread: a truncated or HTML body must never read as fewer findings."""
    if text is None:
        return None, "no ledger"
    lines, nonblank = _ledger()._parse(text)
    if nonblank and len(lines) != nonblank:
        try:
            one = json.loads(text)
        except ValueError:
            one = None
        if isinstance(one, dict) and isinstance(one.get("date"), str):
            return one, ""
        return None, f"ledger has {nonblank - len(lines)} malformed of {nonblank} line(s)"
    if not lines:
        return None, "ledger is empty"
    return max(lines, key=lambda e: e["date"]), ""


def _ledger_age(date: str, now=None):
    """Hours since the start of the line's UTC day; None when unparseable."""
    try:
        day = _dt.datetime.strptime(date, "%Y-%m-%d").replace(tzinfo=_dt.timezone.utc)
    except (TypeError, ValueError):
        return None
    return ((now or _dt.datetime.now(_dt.timezone.utc)) - day).total_seconds() / 3600


def load_hygiene(hygiene_json: str = "", now=None) -> dict:
    """The hygiene source's read: {data (the latest line), source, why,
    age_hours, ok, stale, partial}. Unread (ok False, exit 3) when the ledger
    is unpublished, unreadable, empty, or its latest day is over
    `HYGIENE_MAX_AGE_HOURS` (or in the future). A current ledger is never
    `stale` as a whole: completeness is per mode (`mode_reads`)."""
    if hygiene_json:
        path = Path(hygiene_json)
        try:
            text, why = path.read_text(encoding="utf-8"), ""
        except OSError as exc:
            text, why = None, f"{path} unreadable ({str(exc)[:80]})"
        source = f"file {hygiene_json}"
    else:
        url, why = ledger_url()
        text, why = fetch_text(url) if url else (None, why)
        source = "published hygiene ledger"
    line, lwhy = latest_line(text) if text is not None else (None, why)
    if line is None:
        return {"data": None, "source": "none" if text is None else source,
                "why": lwhy or why, "age_hours": None, "ok": False, "stale": True,
                "partial": False}
    age = _ledger_age(line.get("date"), now)
    if age is None or age < 0 or age > HYGIENE_MAX_AGE_HOURS:
        when = "undated" if age is None else ("in the future" if age < 0
                                              else f"{age:.0f} h old")
        return {"data": None, "source": source, "age_hours": age, "ok": False,
                "stale": True, "partial": False,
                "why": f"latest ledger day {line.get('date')} is {when} — over the "
                       f"{HYGIENE_MAX_AGE_HOURS} h rule for a daily ledger"}
    return {"data": line, "source": f"{source}, day {line.get('date')}", "why": "",
            "age_hours": age, "ok": True, "stale": False, "partial": False}


def mode_reads(hread: dict) -> dict:
    """One read per keyed mode of a read ledger line (`hygiene:<mode>`): `ok`
    and fresh as the ledger, `partial` (never filed, never cleared) when the
    mode is not complete — status partial/errored, `unkeyed`, `not_scanned`
    or `absent_repos`."""
    line = (hread or {}).get("data")
    if not (hread or {}).get("ok") or not isinstance(line, dict):
        return {}
    out = {}
    for mode in hygiene_modes(line):
        gap = mode_gaps(line, mode)
        out[hygiene_source(mode)] = {
            "data": None, "source": hread["source"], "why": gap,
            "age_hours": hread.get("age_hours"), "ok": True, "stale": bool(gap),
            "partial": bool(gap)}
    return out


def read_sources(sources=SOURCES, board_json: str = "", census_json: str = "",
                 heart_json: str = "", now=None,
                 hygiene_json: str = "") -> tuple[dict, dict, list[Finding]]:
    """(reads, raw, findings) for `sources`: each source's read ({ok, stale,
    partial, …}; the hygiene source also one read per mode, `hygiene:<mode>`),
    what each listed before the dedupe (`collect_raw`), and the deduped
    findings. Read-only; `batch maintain` and the maintenance brief
    (`batch brief --new --maintenance`, Phase 14.3) share it."""
    reads = {}
    board_read = None
    if {"monitoring", "census", "timing", "noise"} & set(sources):
        board_read = load_board(board_json, now)
    if "census" in sources:
        reads["census"] = load_census(census_json, board_read, now)
    if "monitoring" in sources:
        reads["monitoring"] = board_read
    if "release" in sources:
        reads["release"] = load_release(heart_json, now)
    if "timing" in sources:
        reads["timing"] = timing_read(board_read)
    nexp, nwhy = load_noise_expected() if "noise" in sources else (None, "")
    if "noise" in sources:
        reads["noise"] = noise_read(board_read, nexp, nwhy)
    hread = None
    if "hygiene" in sources:
        hread = load_hygiene(hygiene_json, now)
        reads["hygiene"] = hread
        reads.update(mode_reads(hread))
    stale = {s for s, r in reads.items() if r["stale"]}
    raw = collect_raw(census=(reads.get("census") or {}).get("data"),
                      board=(board_read or {}).get("data"),
                      heart=(reads.get("release") or {}).get("data"),
                      sources=sources, organs=glance_organs(),
                      hygiene=(hread or {}).get("data") if (hread or {}).get("ok") else None,
                      now=now, checkouts=noise_checkouts() if "noise" in sources else None,
                      packages=noise_packages() if "noise" in sources else None,
                      noise_expected=nexp)
    return reads, raw, collect(sources=sources, stale_sources=stale, raw=raw)


def timing_read(board_read: dict | None) -> dict | None:
    """The timing source's read: the board read plus `budget_incomplete`
    (the `<repo>/<py>` legs Heart marks incomplete, `budget_incomplete`) and
    `notes` (`PRE_M3A_NOTE` on a board with no `over_budget`), M3b."""
    if not board_read or not isinstance(board_read.get("data"), dict):
        return board_read
    board = board_read["data"]
    return dict(board_read, budget_incomplete=budget_incomplete(board),
                notes=[] if has_over_budget(board) else [PRE_M3A_NOTE])


# --- CLI ----------------------------------------------------------------------

def _read_line(name, r) -> str:
    if not r["ok"]:
        return (f"  {name:<18} UNREAD — {r.get('why') or r.get('status') or 'no data'}"
                f" (findings from it are not all-clear)")
    age = "age unknown" if r.get("age_hours") is None else f"{r['age_hours']:.1f} h old"
    status = f", verdict {r['status']}" if r.get("status") else ""
    flag = " — STALE: listed, never filed or cleared" if r["stale"] else ""
    if r.get("partial"):
        flag += f" — PARTIAL ({r.get('why')}): never clear keys from it"
    if r.get("budget_incomplete"):
        flag += (f" — budget incomplete: {', '.join(r['budget_incomplete'])} (their slow: "
                 "and timing:import: keys are never closed)")
    if r.get("uncovered"):
        flag += (" — not covered: " + "; ".join(
            f"{m['repo']} ({m['reason'][:80] or 'no reason'})" for m in r["uncovered"])
            + " (their noise: keys are neither filed nor closed)")
    if r.get("over_cut"):
        flag += (f" — over the top-N cut: {', '.join(r['over_cut'])} (their unlisted "
                 "noise: keys are never closed)")
    if "expected" in r:
        flag += (f" — expected: {r['expected']} (intended messages on the reviewed "
                 "list, noise_expected.yaml: not filed)")
    for note in r.get("notes") or []:
        flag += f" — {note}"
    return f"  {name:<18} {r['source']} ({age}{status}){flag}"


def render(findings, reads) -> str:
    L = ["batch maintain — maintenance findings", ""]
    L += [_read_line(name, r) for name, r in reads.items()]
    L += ["", f"{len(findings)} finding(s)", ""]
    rows = [("KEY", "SOURCE", "REPO", "TIER", "SUMMARY")] + [
        (f.key, f.source, f.repo, f.tier_floor + ("*" if f.stale else ""), f.summary)
        for f in findings]
    w = [min(max(len(r[i]) for r in rows), cap) for i, cap in enumerate((70, 18, 26, 7))]
    for r in rows:
        cells = [r[i][:w[i]].ljust(w[i]) for i in range(4)]
        L.append("  ".join(cells) + "  " + r[4][:110])
    if any(f.stale for f in findings):
        L += ["", "* stale: from a stale read, a row Heart marks not fresh or stale, or "
                  "an incomplete hygiene mode — listed, never filed"]
    return "\n".join(L) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        prog="batch maintain",
        description="List maintenance findings from the no-run census, Heart's "
                    "monitoring inventory, its release verdict, the hygiene ledger, "
                    "Heart-flagged slowed CI timings and Heart's CLI-noise block "
                    "(--dry-run), or "
                    "file them as draft prompts into a Mind (--file --mind). "
                    "Exit 3 when a requested source could not be read.")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true",
                      help="list findings, write nothing")
    mode.add_argument("--file", action="store_true",
                      help="file each finding as a draft prompt into --mind (Phase 14.2)")
    mode.add_argument("--regrade", action="store_true",
                      help="one-off (M1): re-grade --mind's generated judge drafts "
                           "stamped `Unattended: never` under the new rule; a dry run "
                           "unless --write")
    ap.add_argument("--write", action="store_true",
                    help="--regrade: rewrite the `Unattended:` line, only in a linked "
                         "Mind worktree or a non-git directory")
    ap.add_argument("--mind", default="", metavar="DIR",
                    help="--file: the Mind to write into — a linked worktree on "
                         "origin/main or a non-git directory, never the shared checkout")
    ap.add_argument("--cap", default="",
                    help="--file: at most this many new prompts per tier per run — "
                         "`glance 5, judge 3` (the default), or a whole number for "
                         "every tier")
    ap.add_argument("--home", default="", metavar="DIR",
                    help="--file: the directory holding maintain.json (default: the "
                         "orchestrator home, beside heart_green.json)")
    ap.add_argument("--sources", default=",".join(SOURCES),
                    help=f"comma-separated subset of {','.join(SOURCES)}")
    ap.add_argument("--json", action="store_true", dest="as_json")
    ap.add_argument("--board-json", default="", metavar="FILE",
                    help="read this saved Heart board.json instead of the published one")
    ap.add_argument("--census-json", default="", metavar="FILE",
                    help="read this saved no_run_census.json instead of Heart's local one")
    ap.add_argument("--heart-json", default="", metavar="FILE",
                    help="read this saved `readiness --json` / state.json instead of Heart")
    ap.add_argument("--hygiene-json", default="", metavar="FILE",
                    help="read this saved hygiene ledger (JSONL, or one day's line) "
                         "instead of the published one")
    ap.add_argument("--at", default="", help="judge ages as of this ISO time (a replay)")
    a = ap.parse_args(argv)
    if a.write and not a.regrade:
        print("batch maintain: --write belongs to --regrade", file=sys.stderr)
        return 2
    if a.regrade:
        return _main_regrade(a)
    if not (a.dry_run or a.file):
        print("batch maintain: pass --dry-run (list) or --file --mind <dir> (write, Phase 14.2)",
              file=sys.stderr)
        return 2
    if a.file and not a.mind:
        print("batch maintain --file: --mind <dir> is required — a linked worktree "
              "on origin/main (`git -C <mind> worktree add --detach <dir> origin/main`) "
              "or a non-git directory; the shared checkout is never written",
              file=sys.stderr)
        return 2
    import _brief  # noqa: E402 — the one `cap:` grammar
    caps = _brief.parse_caps(a.cap)
    if caps is None:
        print("batch maintain: --cap is a whole number or per tier as "
              "`glance 5, judge 3`", file=sys.stderr)
        return 2
    sources = [s.strip() for s in a.sources.split(",") if s.strip()]
    bad = [s for s in sources if s not in SOURCES]
    if bad or not sources:
        print(f"batch maintain: --sources {a.sources!r} — a subset of {','.join(SOURCES)}",
              file=sys.stderr)
        return 2
    now = None
    if a.at:
        now = _dt.datetime.fromisoformat(a.at.replace("Z", "+00:00"))
        now = now if now.tzinfo else now.replace(tzinfo=_dt.timezone.utc)
    hold = ""
    if a.file:
        import _maintain_write  # noqa: E402 — the 14.2 writer
        hold = _maintain_write.write_hold(Path(a.mind))
        if hold:  # refuse before any read: nothing is written, the state included
            print(f"batch maintain --file: refused — {hold}", file=sys.stderr)
            return 2
    reads, raw, found = read_sources(sources, a.board_json, a.census_json,
                                     a.heart_json, now, a.hygiene_json)
    unread = [s for s, r in reads.items() if not r["ok"]]
    wres = None
    if a.file:
        import _turns  # noqa: E402
        home = Path(a.home) if a.home else _orchestrator_home()
        wres = _maintain_write.file_findings(
            found, reads, Path(a.mind), cap=caps,
            state_path=home / _maintain_write.STATE_NAME, now=now,
            present=_maintain_write.present_keys(raw, reads),
            carried=carried_keys(raw, reads), needles=fold_needles(found),
            order=_turns.policy(Path(a.mind), "", found))
    if a.as_json:
        print(json.dumps({"dry_run": bool(a.dry_run), "sources": sources, "unread": unread,
                          "reads": {k: {kk: v for kk, v in r.items() if kk != "data"}
                                    for k, r in reads.items()},
                          "count": len(found),
                          "findings": [f.as_dict() for f in found],
                          **({"write": wres} if wres is not None else {})},
                         indent=2, default=str))
    else:
        sys.stdout.write(render(found, reads))
        if wres is not None:
            sys.stdout.write(_maintain_write.render(wres))
    if unread:
        print(f"batch maintain: source(s) not read: {', '.join(unread)} — "
              "the list is incomplete, not all-clear", file=sys.stderr)
        return RC_UNREAD
    return 0


def _main_regrade(a) -> int:
    """`batch maintain --regrade --mind DIR [--write]` (M1, PyAutoBrain#770)."""
    if not a.mind:
        print("batch maintain --regrade: --mind <dir> is required", file=sys.stderr)
        return 2
    import _maintain_write  # noqa: E402
    res = _maintain_write.regrade(Path(a.mind), write=a.write)
    if a.as_json:
        print(json.dumps(res, indent=2))
    else:
        sys.stdout.write(_maintain_write.render_regrade(res))
    if res["hold"]:
        print(f"batch maintain --regrade --write: refused — {res['hold']}", file=sys.stderr)
        return 2
    return 0


def _orchestrator_home() -> Path:
    import _orchestrator  # noqa: E402 — deferred: only the state path
    return Path(_orchestrator.orchestrator_home())
