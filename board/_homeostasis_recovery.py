#!/usr/bin/env python3
"""Did a merged maintenance fix work? (PyAutoBrain#903)

Joins each closed maintenance task in the Mind to the finding it was filed for,
the pull requests that fixed it, and what the Homeostasis history
(`_homeostasis_history.py`) read after they merged. One result per problem and
fix, an EPISODE:

    waiting    merged, and the evidence that could settle it has not come yet
    confirmed  a later reading that could have listed the finding did not
    still      the finding is reported by evidence that includes the fix
    came-back  confirmed, then reported again
    unknown    the evidence cannot settle it; `why` says what is missing
    replaced   another fix for the same problem merged before a result, or
               merged after this problem was already confirmed fixed

The rules:

* **A merge is not a recovery.** Only a reading from after the merge counts,
  and a missing, stale or partial one never does.
* **The evidence must fit the source.** The hygiene scans and the skip list read
  files, so a later reading is enough to say `still`. CI, timing and noise
  report old runs, so a run on main that CONTAINS the fix is needed too (GitHub's
  commit comparison, not the clock). A skipped script must also pass in the
  smoke tests. Nothing records which fixes a release check included.
* **An absence counts only against the same check.** Where a rules change could
  have hidden the finding, an earlier reading must have listed it on the same
  basis.
* **One problem, one result.** Records with the same cause and the same pull
  requests are one episode, and a problem confirmed once is not confirmed again
  unless it came back. When it does, even after a later fix, no fix of it
  counts as confirmed.
* **Credit follows the shift records**, by pull request first, then by task name.
  A task closed as covered by other work never earns credit itself.

One known limit: if GitHub cannot be read on the only day a noise or timing finding
is listed by a run with the fix, and it then goes away alone, it reads `confirmed`.

Merges and runs are kept in the history (`evidence`), because GitHub deletes old
runs. Lookups are capped per render; what is left over waits for the next one.
Standard library only.
"""

from __future__ import annotations

import re
import statistics
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _homeostasis_history as history  # noqa: E402

SCHEMA = 1
LOOKUPS = 90  # GitHub reads per render
#: A board can be stamped after a merge it was collected before.
SETTLE = timedelta(hours=1)
MIN_FOR_MEDIAN = 5

WAITING, CONFIRMED, STILL, BACK, UNKNOWN, REPLACED = (
    "waiting", "confirmed", "still", "came-back", "unknown", "replaced")
#: What a closed task was, when it was not a fix of its own.
FIX, COVERED, NO_FIX = "fix", "covered", "no-fix"
OUTSIDE = "outside"

#: Why no run settles a finding. The first group never will; the second may at
#: a later refresh.
OTHER_REPO = ("the fix was made in another repository, and no run records which version of it "
              "was used")
NOT_RUN = "the smoke tests list no script by this name, so no run shows that it works"
MANY_RUNS = "the timing of a whole CI check covers many runs, so none can settle it"
NO_RECORD = "nothing records which fixes this check included"
NEVER = (OTHER_REPO, NOT_RUN, MANY_RUNS, NO_RECORD)
NO_GITHUB = "GitHub could not be read"

_URL = re.compile(r"https://github\.com/([\w.-]+/[\w.-]+)/pull/(\d+)")
_SHORT = re.compile(r"(?<![\w/.-])((?:[\w.-]+/)?[\w.-]*\w)#(\d+)\b")
_PR_LINE = re.compile(r"^\s*-?\s*(?:[a-z]+-)?pr\s*:.*$", re.M | re.I)
_FILED = re.compile(r"^Filed:\s*(\d{4}-\d{2}-\d{2})", re.M)
_COVERED = re.compile(r"^- covered-by:|^(?:Already fixed|Retired as covered)\b", re.M)
_NO_FIX = re.compile(r"Closed by the maintenance writer|Self-healed|no fix recorded|"
                     r"^- Status:.*\bno code change", re.I | re.M)
#: A line of prose that names the fix: it says "merged", or is a bullet that
#: opens with the pull request.
_PROSE_PR = re.compile(r"\bmerged\b|^- [^#]{0,60}\w#\d+", re.I)
_FALSE_ALARM = re.compile(r"(?<!not a )(?<!no )(?<!not )(?:false[- ]positive|false alarm)", re.I)
#: "shift <slot>", not any mention of one.
_SLOT = re.compile(r"\bshift (?:worker )?(\d{4}-\d{2}-\d{2}-(?:am|pm)\d*)\b", re.I)


# --- the Mind: closed tasks ---------------------------------------------------------

def _own_words(text: str) -> str:
    """What the close-out wrote, without the prompt it was filed with."""
    if "\n## Original prompt" in text:
        return text.partition("\n## Original prompt")[0]
    if "\n## Outcome" in text:
        return text.partition("\n## Outcome")[2]
    return re.split(r"^# ", text, maxsplit=1, flags=re.M)[0]


def _first_paragraph(text: str) -> str:
    for block in re.split(r"\n\s*\n", text):
        body = "\n".join(x for x in block.splitlines() if not x.startswith("#")).strip()
        if body:
            return body
    return ""


def _refs(text: str, homes: dict) -> list[str]:
    """Every `owner/repo#n` in `text`, from links and short references. A repo
    the body map does not name is left out."""
    out = [f"{m[1]}#{m[2]}" for m in _URL.finditer(text)]
    for m in _SHORT.finditer(re.sub(r"https?://\S+", " ", text)):
        home = homes.get(m[1].rpartition("/")[2].lower())
        if home:
            out.append(f"{home}#{m[2]}")
    return list(dict.fromkeys(out))


def read_record(text: str, name: str, homes: dict) -> dict:
    """One closed task: its keys, what it was, and the pull requests it names.
    `sure` is whether a `pr:` line named them, or only its prose did."""
    _M, W = history._batch()
    own = _own_words(text)
    first = _first_paragraph(own)
    lines = "\n".join(m[0] for m in _PR_LINE.finditer(own))
    prs, sure = _refs(lines, homes), True
    kind = FIX
    if _COVERED.search(own):
        kind = COVERED
        prs = prs or _refs("\n\n".join(b for b in re.split(r"\n\s*\n", own)
                                       if _COVERED.search(b)), homes)
    elif not prs and _NO_FIX.search(own):
        kind = NO_FIX
    elif not prs:
        sure = False
        prs = _refs("\n".join(x for x in own.splitlines() if _PROSE_PR.search(x)), homes)
    filed = _FILED.search(text)
    return {"task": name, "keys": sorted(W.generated_keys(text)), "source": W.source_of(text),
            "kind": kind, "prs": [] if kind == NO_FIX else prs, "sure": sure,
            "false_alarm": bool(_FALSE_ALARM.search(first) or _FALSE_ALARM.search(
                name.replace("_", "-"))),
            "filed": filed[1] if filed else "", "slots": _SLOT.findall(own)}


def read_records(mind: Path, homes: dict) -> list[dict]:
    _M, W = history._batch()
    out = []
    for path in sorted((Path(mind) / "complete").rglob("*.md")):
        text = path.read_text(encoding="utf-8", errors="replace")
        if W.generated_keys(text):
            out.append(dict(read_record(text, path.stem, homes),
                            path=path.relative_to(mind).as_posix()))
    return out


# --- the Mind: who did the work -----------------------------------------------------

def _norm(task: str) -> str:
    return task.replace("_", "-").lower()


def shift_owners(mind: Path) -> dict:
    """Which process ran each task: {"prs": {ref: process}, "tasks": {name:
    process}, "slots": {slot: process}}. A slot shared by several processes is
    left out of `slots`. A record from before process blocks was a maintenance
    shift when its brief says so, else a development one."""
    import _homeostasis_activity as activity
    B = activity._brief()
    out: dict = {"prs": {}, "tasks": {}, "slots": {}}
    for path in sorted((Path(mind) / "batches").glob("????-??-??-*.md")):
        try:
            text = path.read_text(encoding="utf-8")
            brief = B.parse(text)["brief"]
            if not brief or B.is_shadow(brief):
                continue
            if B.has_blocks(brief):
                blocks = {n: {Path(p).stem for p in B.tasks_of(B.block_view(brief, n))}
                          for n in B.processes_of(brief)}
            else:
                name = "growth" if B.maintenance_view(brief) is None else "homeostasis"
                blocks = {name: {Path(p).stem for p in B.tasks_of(brief)}}
            digest = "## Digest" + text.partition("\n## Digest")[2]
            for name in blocks:
                section = re.search(rf"^### Process: {name}\b(.*?)(?=^### |\Z)", digest,
                                    re.M | re.S | re.I)
                picks = re.search(r"^- picks: \d+ \((.*)\)$", section[1], re.M) if section else None
                if picks:
                    blocks[name] |= {p.strip() for p in picks[1].split(",")}
            table, packets = activity._table(digest), activity._packet_links(digest)
            late = {m[1]: [x["url"] for x in activity._links(m[2])] for m in
                    re.finditer(r"^- late: (\S+) — (.*)$", digest, re.M)}
        except Exception:  # noqa: BLE001 - one bad record costs its own credit only
            continue
        only = next(iter(blocks)) if len(blocks) == 1 else ""
        if only:
            out["slots"][path.stem] = only
        links = {t: [x["url"] for x in row["links"]] for t, row in table.items()}
        for task, urls in (*packets.items(), *late.items()):
            links.setdefault(task, []).extend(urls)
        for task in {*links, *(t for names in blocks.values() for t in names)}:
            owner = only or next((n for n, names in blocks.items() if task in names), "")
            if not owner:
                continue
            if links.get(task):  # named in a brief alone, it may not have run
                out["tasks"][_norm(task)] = owner
            for url in links.get(task, []):
                m = _URL.match(url)
                if m:
                    out["prs"].setdefault(f"{m[1]}#{m[2]}", owner)
    return out


def credit(records: list[dict], prs: list[str], owners: dict) -> str:
    for ref in prs:
        if ref in owners["prs"]:
            return owners["prs"][ref]
    for rec in records:
        if rec["kind"] != FIX:
            continue
        if _norm(rec["task"]) in owners["tasks"]:
            return owners["tasks"][_norm(rec["task"])]
        for slot in rec["slots"]:
            if slot in owners["slots"]:
                return owners["slots"][slot]
    return OUTSIDE


# --- GitHub, through what the history already holds ------------------------------------

class Lookups:
    """Capped, cached GitHub reads. `short` is set when the cap stopped one."""

    def __init__(self, read, limit: int = LOOKUPS):
        self.read, self.left, self.cache, self.short = read, limit, {}, False

    def __call__(self, endpoint: str):
        if endpoint not in self.cache:
            if self.left <= 0:
                self.short = True
                return None
            self.left -= 1
            self.cache[endpoint] = self.read(endpoint)
        return self.cache[endpoint]


def evidence_of(lines: list[dict]) -> dict:
    """Every merge and run the history holds."""
    out: dict = {"merges": {}, "runs": []}
    for line in lines:
        kept = line.get("evidence") or {}
        out["merges"].update(kept.get("merges") or {})
        out["runs"] += kept.get("runs") or []
    return out


def merge_of(ref: str, known: dict, new: dict, ask) -> dict | None:
    """{"at", "sha"} of a pull request merged into its repo's default branch,
    {} for a reference that is no such merge, None when it is not known. Only
    what can no longer change is kept in `new`."""
    for held in (known, new):
        if ref in held:
            return held[ref]
    repo, _sep, number = ref.partition("#")
    body = ask(f"repos/{repo}/pulls/{number}")
    if not isinstance(body, dict):
        issue = ask(f"repos/{repo}/issues/{number}")
        if isinstance(issue, dict) and issue.get("number") and not issue.get("pull_request"):
            new[ref] = {}
            return {}
        return None
    if not body.get("merged_at"):
        return {}
    base = body.get("base") or {}
    if base.get("ref") != ((base.get("repo") or {}).get("default_branch") or "main"):
        new[ref] = {}
    else:
        new[ref] = {"at": body["merged_at"], "sha": body.get("merge_commit_sha") or ""}
    return new[ref]


def _since(moment, after) -> bool:
    return bool(_time(moment)) and _time(moment) >= _time(after)


def contains(repo: str, sha: str, head: str, ask) -> bool | None:
    if not sha or not head:
        return None
    body = ask(f"repos/{repo}/compare/{sha}...{head}")
    status = body.get("status") if isinstance(body, dict) else None
    return None if status is None else status in ("ahead", "identical")


# --- the run that settles a finding --------------------------------------------------

RUN_SOURCES = ("monitoring", "timing", "noise", "census")


def repo_of(key: str) -> str:
    kind, _sep, rest = key.partition(":")
    if kind == "no_run":
        return rest.partition("/")[0]
    if kind in ("ci", "noise"):
        return rest.partition(":")[0]
    if kind in ("slow", "timing", "smoke"):
        parts = rest.split(":")
        return parts[0] if kind == "smoke" else parts[1] if len(parts) > 1 else ""
    return ""


def _ci_runs(key: str, home: str, after: str, ask) -> tuple[list[dict], str]:
    """The newest passing and the newest failing run of the key's workflow on
    main since `after`. A pull request from a fork's own `main` is not main."""
    workflow = key.split(":", 2)[2] if key.count(":") > 1 else ""
    if not workflow:
        return [], "the finding names no workflow"
    body = ask(f"repos/{home}/actions/runs?branch=main&status=completed&per_page=100"
               f"&created=%3E%3D{after}")
    if not isinstance(body, dict) or not isinstance(body.get("workflow_runs"), list):
        return [], NO_GITHUB
    out = {}
    for run in body["workflow_runs"]:
        result = {"success": "pass", "failure": "fail", "timed_out": "fail"}.get(
            run.get("conclusion"))
        same = ((run.get("head_repository") or {}).get("full_name") or "").lower() == home.lower()
        if (result and same and run.get("name") == workflow
                and not str(run.get("event")).startswith("pull_request")
                and _since(run.get("created_at"), after)):
            got = {"result": result, "sha": run.get("head_sha"), "url": run.get("html_url"),
                   "at": run.get("updated_at") or run["created_at"], "started": run["created_at"]}
            if result not in out or got["at"] > out[result]["at"]:
                out[result] = got
    return list(out.values()), "" if out else "the workflow has not finished a run since the fix"


def _measured_since(perf: dict, key: str, after: str) -> bool:
    """False when every over-budget row behind `key` is from before `after`:
    Heart keeps a row for some reads after its test was last measured."""
    M, _W = history._batch()
    rows = [r for r in perf.get("over_budget") or [] if isinstance(r, dict) and M.slow_key(
        str(r.get("kind")), str(r.get("repo")), str(r.get("name"))) == key]
    return not rows or any(_since(r.get("last_measured_at"), after) for r in rows)


def _rows_as_runs(rows: list[dict], result: str) -> list[dict]:
    return [{"result": result, "sha": r.get("head_sha"), "url": r.get("run_url"),
             "at": r.get("at"), "started": r.get("at")} for r in rows]


def _board_runs(key: str, home: str, heart: dict, ask) -> tuple[list[dict], str]:
    """The runs behind what Heart's board says of `key`'s repo now. All of them
    must include the fix, so a caller treats the list as one piece of evidence."""
    perf = heart.get("performance") if isinstance(heart.get("performance"), dict) else {}
    kind, _sep, rest = key.partition(":")
    repo = repo_of(key)
    if kind == "noise":
        block = ((perf.get("noise") or {}).get("repos") or {}).get(repo) or {}
        out = []
        for url in block.get("run_urls") or []:
            m = re.search(r"/actions/runs/(\d+)", str(url))
            run = ask(f"repos/{home}/actions/runs/{m[1]}") if m else None
            if not isinstance(run, dict) or not run.get("head_sha"):
                return [], NO_GITHUB
            out.append({"result": "read", "sha": run["head_sha"], "url": url,
                        "at": run.get("updated_at"), "started": run.get("created_at")})
        return out, "" if out else "no run is recorded for the repository"
    table = rest.partition(":")[0] if kind in ("slow", "timing") else "script"
    if table in ("unit", "import"):
        rows = (perf.get("unit") or {}).get("repos") or []
    elif table == "script" or kind == "no_run":
        rows = (perf.get("scripts") or {}).get("repos") or []
    else:
        return [], MANY_RUNS
    rows = [r for r in rows if r.get("repo") == repo]
    if not rows:
        return [], "no run is recorded for the repository"
    if kind != "no_run":
        return _rows_as_runs(rows, "read"), ""
    entry = re.sub(r"^scripts/|\.py$", "", key.partition("/")[2])
    ran = [r for r in (perf.get("scripts") or {}).get("rows") or [] if r.get("repo") == repo
           and re.sub(r"^scripts/|\.py$", "", str(r.get("entry"))).startswith(entry)
           and re.sub(r"^scripts/|\.py$", "", str(r.get("entry")))[len(entry):][:1] in ("", "/")]
    if not ran:
        return [], NOT_RUN
    heads = {r.get("run_id"): r.get("head_sha") for r in rows}
    good = all(r.get("status") == "passed" for r in ran)
    return [{"result": "pass" if good else "fail", "sha": heads.get(r.get("run_id")),
             "url": r.get("run_url"), "at": r.get("at"), "started": r.get("at")}
            for r in ran], ""


def find_runs(key: str, source: str, merges: dict, homes: dict, heart: dict | None, held: list,
              ask, now: datetime) -> tuple[list[dict], str]:
    """The runs that include the fix `merges` ({ref: {at, sha}}) and speak for
    `key`, in the form the history keeps, with why there are none. Runs the
    history already holds for this fix are not looked up again."""
    repo = repo_of(key)
    home = homes.get(repo.lower(), "")
    mine = [m for ref, m in merges.items() if ref.partition("#")[0].lower() == home.lower()]
    if not home or not mine:
        return [], OTHER_REPO
    last = max(mine, key=lambda m: m["at"])
    after = max(m["at"] for m in merges.values())
    have = {r["result"] for r in held if r["key"] == key and r["fix"] == last["sha"]}
    if have & {"pass", "read"}:
        return [], ""
    if source == "monitoring":
        if not key.startswith("ci:"):
            return [], NO_RECORD
        found, why = _ci_runs(key, home, after, ask)
        groups = [[r] for r in found]
    else:
        if heart is None:
            return [], "Heart's board could not be read"
        if not _measured_since(heart.get("performance") or {}, key, after):
            return [], "it is still listed, from a run before the fix"
        found, why = _board_runs(key, home, heart, ask)
        groups = [found] if found else []
    out = []
    for group in groups:
        if not all(_time(r.get("at")) and _since(r.get("started"), after) for r in group):
            why = "the latest run is from before the fix"
            continue
        included = [contains(home, last["sha"], r["sha"], ask) for r in group]
        if not all(included):
            why = (NO_GITHUB if None in included
                   else "the latest run did not include the fix")
            continue
        newest = max(group, key=lambda r: _time(r["at"]))
        if newest["result"] not in have:
            out.append({"key": key, "fix": last["sha"], "result": newest["result"],
                        "url": newest["url"], "at": newest["at"], "sha": newest["sha"],
                        "seen": history._utc(now)})
    return out, "" if out else why


# --- the verdict ---------------------------------------------------------------------

def _time(text) -> datetime | None:
    try:
        t = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def _read_at(line: dict, obs: dict, source: str) -> datetime:
    """The earliest moment the observation can speak for. A hygiene scan, and a
    reading with no time of its own, only gives its day."""
    own = None if source.startswith("hygiene") else _time(obs.get("source_at"))
    return own or _time(line["date"])


def _same_check(lines: list[dict], source: str, key: str, obs: dict, before: str) -> str:
    """"" when an earlier day listed `key` on `obs`'s basis, else why not."""
    bases = [o.get("basis") for line in lines if line["date"] < before
             and (o := history._obs(line, source)) and key in o["keys"]]
    if obs.get("basis") in [b for b in bases if b is not None]:
        return ""
    if any(b is not None for b in bases):
        return "the check itself changed, so the finding may only be hidden"
    return "no earlier reading can be compared with today's"


def judge(lines: list[dict], *, keys: list[str], source: str, merged_at: str, shas: list[str],
          runs: list[dict], until: str = "", alarm: str = "", why: str = "") -> dict:
    """The result for one episode, from the history and the runs kept in it.
    `until` is the merge of the next fix for the same problem, `alarm` that of a
    repair to the check itself, after which an absence proves nothing, and `why`
    what kept a run from being found. `listed` cites the last day that reported
    the finding against this fix."""
    merged, end = _time(merged_at), _time(until) if until else None
    repaired, listed = _time(alarm) if alarm else None, None
    runs = [r for r in runs if r["key"] in keys and r["fix"] in shas]
    needs_run = source in RUN_SOURCES
    status, note, shown, since = WAITING, "", None, ""
    if source not in RUN_SOURCES and not source.startswith("hygiene"):
        return {"status": UNKNOWN, "why": NO_RECORD,
                "evidence": None, "confirmed_on": "", "listed": None}
    for line in lines:
        obs = history._obs(line, source)
        if not obs or obs["state"] == history.UNREAD:
            continue
        if obs["state"] == history.STALE and (source.startswith("hygiene")
                                              or not _time(obs.get("source_at"))):
            continue  # an older scan, from a day the line does not say
        at = _read_at(line, obs, source)
        if at < merged or (end and at >= end):
            continue
        cite = {"date": line["date"], "source": source, "digest": history._digest(obs)}
        usable_runs = [r for r in runs if _time(r["at"]) and _time(r["at"]) <= at]
        if set(keys) & set(obs["keys"]):
            if status == CONFIRMED:
                status, note, shown, listed = BACK, "", cite, cite
                break
            if source in ("monitoring", "timing", "noise"):
                # A board can keep a row its latest run did not measure, so a
                # run read from the board speaks only for days since it was seen.
                read_on = _time(obs.get("observed_at")) or at
                if not any(r["result"] != "read" or read_on >= (_time(r.get("seen")) or at)
                           for r in usable_runs):
                    note = note or "it is still listed, from a run before the fix"
                    continue
            elif at < merged + SETTLE:
                continue
            status, note, shown, listed = STILL, "", cite, cite
            continue
        if status == CONFIRMED or (repaired and at >= repaired):
            continue
        if not all(history._absent(obs, k) for k in keys):
            note = "the latest reading could not see everything it needed to"
            continue
        if listed:
            status, shown = UNKNOWN, cite
            note = "it was still reported after the fix, then went away with no other fix"
            continue
        proof = {k for k in keys for r in usable_runs if r["key"] == k and (
            r["result"] == "pass" if source in ("monitoring", "census") else True)}
        if needs_run and proof != set(keys):
            note = "no later run that includes the fix has been checked"
            continue
        if source not in ("monitoring", "census"):
            gap = next(filter(None, (_same_check(lines, source, k, obs, line["date"])
                                     for k in keys)), "")
            if gap:
                status, note, shown = UNKNOWN, gap, cite
                continue
        kin = {k for k in obs["keys"] if history.cause_of(k) == history.cause_of(keys[0])}
        if kin:
            status, shown = UNKNOWN, cite
            note = "it is gone here, but another repository still reports the same message"
            continue
        status, note, shown, since = CONFIRMED, "", cite, line["date"]
    if status == WAITING:
        note = why or note or "no complete reading has been taken since the fix"
        status = UNKNOWN if why in NEVER else WAITING
    evidence = shown and dict(shown, runs=sorted({r["url"] for r in runs if r.get("url")}))
    return {"status": status, "why": note, "evidence": evidence, "confirmed_on": since,
            "listed": listed and dict(listed, runs=[])}


# --- episodes ------------------------------------------------------------------------

def _source_of(record: dict, key: str, lines: list[dict]) -> str:
    if record["source"]:
        return record["source"]
    return next((s for line in reversed(lines) for s, o in line["sources"].items()
                 if key in o["keys"]), "")


def _first_seen(lines: list[dict], keys, source: str, filed: str, merged_at: str) -> str:
    """The first day of the problem's run on the list before the merge, or the
    day its task was filed when that is earlier."""
    days = [filed] if filed and filed <= merged_at[:10] else []
    before = [e for e in lines if e["date"] <= merged_at[:10]]
    for key, runs in history.spans(before, source=source).items():
        if key in keys:
            days.append(runs[-1]["first"])
    return min(days, default="")


def build(mind: Path, lines: list[dict], *, homes: dict, read, heart: dict | None = None,
          now: datetime | None = None, limit: int = LOOKUPS) -> dict:
    """Every episode, the tasks that were no fix, and the new `evidence` to keep."""
    now = now or datetime.now(timezone.utc)
    ask, held = Lookups(read, limit), evidence_of(lines)
    new: dict = {"merges": {}, "runs": []}
    owners, records = shift_owners(mind), read_records(mind, homes)
    groups: dict = {}
    aside = []
    for rec in records:
        merges, unread = {}, []
        for ref in rec["prs"]:
            got = merge_of(ref, held["merges"], new["merges"], ask)
            if got is None:
                unread.append(ref)
            elif got and not (rec["kind"] == FIX and not rec["sure"]
                              and rec["filed"] and got["at"][:10] < rec["filed"]):
                merges[ref] = got
        if rec["kind"] == NO_FIX or (not merges and not unread):
            aside.append({"task": rec["task"], "path": rec["path"], "keys": rec["keys"],
                          "outcome": "false-alarm" if rec["false_alarm"] else
                          "no-fix" if rec["kind"] == NO_FIX else "unlinked"})
            continue
        for cause in sorted({history.cause_of(k) for k in rec["keys"]}):
            keys = [k for k in rec["keys"] if history.cause_of(k) == cause]
            slot = groups.setdefault((cause, tuple(sorted(merges)) or (rec["path"],)), {
                "cause": cause, "keys": set(), "records": [], "merges": merges, "unread": []})
            slot["keys"] |= set(keys)
            slot["records"].append(rec)
            slot["unread"] += unread
    by_cause: dict = {}
    for group in groups.values():
        group["merged_at"] = max((m["at"] for m in group["merges"].values()), default="")
        by_cause.setdefault(group["cause"], []).append(group)
    episodes = []
    for _cause, found in sorted(by_cause.items()):
        found.sort(key=lambda g: g["merged_at"] or "9999")
        alarms = [g for g in found if any(r["false_alarm"] for r in g["records"])]
        unread = any(g["unread"] or not g["merges"] for g in found)
        for chain in ([g for g in found if g not in alarms], alarms):
            episodes += _chain(chain, [] if chain is alarms else alarms, unread, lambda g, until, alarm:
                               _episode(g, lines, until, alarm, homes, heart, held, new, ask,
                                        owners, now))
    episodes.sort(key=lambda e: (e["merged_at"], e["cause"]), reverse=True)
    return {"generated": now, "episodes": episodes, "aside": aside, "evidence": new,
            "short": ask.short, "through": lines[-1]["date"] if lines else ""}


def _chain(chain: list[dict], alarms: list[dict], unread: bool, judged) -> list[dict]:
    """The episodes of one problem's fixes, oldest first, each judged up to the
    next fix. `alarms` are repairs of the check itself: a finding gone after one
    says nothing about a fix from before it, but one still listed does. With any
    pull request `unread` the order of the fixes is not known, so none has a
    result."""
    out: list = []
    credited = None  # the last episode that holds this problem's result
    for n, g in enumerate(chain):
        fix = next((x["merged_at"] for x in chain[n + 1:] if x["merged_at"]), "")
        alarm = next((x["merged_at"] for x in alarms if x["merged_at"] >= g["merged_at"]), "")
        episode = judged(g, fix, alarm)
        listed = episode.pop("listed", None)
        out.append(episode)
        if unread:
            episode.update(status=WAITING, confirmed_on="", evidence=None,
                           why="GitHub could not be read for every fix of this problem")
            continue
        if credited and credited["status"] == CONFIRMED:
            if listed:
                credited.update(status=BACK, evidence=listed, confirmed_on="")
            if not listed or episode["status"] == BACK:
                episode.update(status=REPLACED, confirmed_on="",
                               why="an earlier fix had already been confirmed")
        elif episode["status"] == WAITING and fix:
            episode.update(status=REPLACED,
                           why="another fix merged before this one could be checked")
        elif episode["status"] == WAITING and alarm:
            episode.update(status=UNKNOWN, why="the check itself was changed before a result")
        if episode["status"] != REPLACED:
            credited = episode
    return out


def _episode(g, lines, until, alarm, homes, heart, held, new, ask, owners, now) -> dict:
    keys, prs = sorted(g["keys"]), sorted(g["merges"])
    source = next(filter(None, (_source_of(r, k, lines) for r in g["records"] for k in keys)), "")
    false_alarm = any(r["false_alarm"] for r in g["records"])
    out = {"cause": g["cause"], "keys": keys, "source": source, "prs": prs,
           "tasks": [{"task": r["task"], "path": r["path"], "kind": r["kind"]}
                     for r in g["records"]],
           "merged_at": g["merged_at"], "false_alarm": false_alarm,
           "credit": credit(g["records"], prs, owners), "first_seen": "",
           "evidence": None, "confirmed_on": ""}
    if g["unread"] or not prs:
        return dict(out, status=WAITING, why="GitHub could not be read for its pull request")
    why = ""
    if source in RUN_SOURCES and not until:
        for key in keys:
            found, gap = find_runs(key, source, g["merges"], homes, heart, held["runs"], ask,
                                   now)
            new["runs"] += [r for r in found if r not in new["runs"]]
            why = why or gap
        if ask.short and why == NO_GITHUB:
            why = "it is queued for the next refresh"
    out["first_seen"] = _first_seen(lines, keys, source, min(
        (r["filed"] for r in g["records"] if r["filed"]), default=""), g["merged_at"])
    return dict(out, **judge(
        lines, keys=keys, source=source, merged_at=g["merged_at"],
        shas=[m["sha"] for m in g["merges"].values() if m["sha"]],
        runs=held["runs"] + new["runs"], until=until, alarm=alarm, why=why))


# --- the measures ----------------------------------------------------------------------

def _real(episodes: list[dict]) -> list[dict]:
    """The episodes that were a fix to the software: a false alarm is a repair
    of the check, and a replaced fix is counted by the one that replaced it."""
    return [e for e in episodes if not e["false_alarm"] and e["status"] != REPLACED]


def confirmed(episodes: list[dict]) -> int:
    return sum(e["status"] == CONFIRMED for e in _real(episodes))


def awaiting(episodes: list[dict]) -> int:
    return sum(e["status"] == WAITING for e in _real(episodes))


def recurrence(episodes: list[dict]) -> float | None:
    """Came back, as a share of every fix once confirmed; None with none."""
    back = sum(e["status"] == BACK for e in _real(episodes))
    return back / (back + confirmed(episodes)) if back + confirmed(episodes) else None


def days_to_resolution(episodes: list[dict]) -> float | None:
    """The middle number of days from first report to confirmation, or None
    under `MIN_FOR_MEDIAN` confirmed fixes."""
    days = [(_time(e["confirmed_on"]) - _time(e["first_seen"])).days for e in _real(episodes)
            if e["status"] == CONFIRMED and e["first_seen"]]
    return statistics.median(days) if len(days) >= MIN_FOR_MEDIAN else None


def duplicates(episodes: list[dict]) -> int:
    """Closed tasks beyond the first on the same problem and the same fix."""
    return sum(len(e["tasks"]) - 1 for e in episodes)


MEASURES = {"confirmed": confirmed, "awaiting": awaiting, "recurrence": recurrence,
            "days_to_resolution": days_to_resolution, "duplicates": duplicates}


def summary(result: dict) -> dict:
    """The counts the page and its feed show."""
    real = _real(result["episodes"])
    by = {s: sum(e["status"] == s for e in real)
          for s in (CONFIRMED, STILL, BACK, WAITING, UNKNOWN)}
    who: dict = {}
    for e in real:
        if e["status"] == CONFIRMED:
            who[e["credit"]] = who.get(e["credit"], 0) + 1
    aside: dict = {}
    for a in result["aside"]:
        aside[a["outcome"]] = aside.get(a["outcome"], 0) + 1
    alarms = {e["cause"] for e in result["episodes"] if e["false_alarm"]}
    if alarms:
        aside["false-alarm"] = aside.get("false-alarm", 0) + len(alarms)
    return {"fixes": len(real), **by, "confirmed_by": dict(sorted(who.items())), "aside": aside,
            "measures": {n: f(result["episodes"]) for n, f in MEASURES.items()}}


def feed(result: dict) -> dict:
    """fixes.json: every result with the evidence it rests on."""
    return {"schema_version": SCHEMA, "generated": history._utc(result["generated"]),
            "through": result["through"], "lookups_cut": result["short"],
            "summary": summary(result), "episodes": result["episodes"], "aside": result["aside"]}


def collect(mind: Path, path: Path, *, homes: dict, read, heart: dict | None = None,
            now: datetime | None = None) -> dict:
    """`build` from the history at `path`, keeping new evidence there. Never
    raises: this result is one card on one page."""
    try:
        result = build(mind, history.read_history(path), homes=homes, read=read, heart=heart,
                       now=now)
        result["kept"] = history.add_evidence(path, result.pop("evidence"), result["generated"])
        return result
    except Exception as exc:  # noqa: BLE001 - never stops the board
        return {"error": exc.__class__.__name__}
