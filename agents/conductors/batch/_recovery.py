"""The recovery pass: every RED reason gets an owner and a next step (PyAutoBrain#932).

`brief --new` runs it for every kind of brief, and `batch recovery` runs it alone.
It reads Heart and the evidence behind each RED (`_diagnose_gather`), matches it to
the incident record (`_incidents`), diagnoses it (`_diagnose`), and says who has each
incident and what comes next. It writes the record, Mind drafts and questions-inbox
entries, only where `hold` is empty. It never dispatches, re-runs, pulls, posts or
releases, nothing here is a `heart-ack`, and neither the launch check nor the watcher
loads it. What could not be read is never taken as a pass. `run` never raises: a part
that fails is said in the section, with the reasons it still knows.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import re
import sys
from pathlib import Path

import _diagnose
import _green
import _incidents as inc
import _maintain
import _maintain_write as mwr
import _mind_writer as mw
import _questions

HEADING = "## Recovery"
KEY = "incident:"            # a draft's `Source-key:` is this and the incident id
GATE = "heart-incident-"     # an inbox entry's `gate:`: this, id, failures, their hash
CAP = 3                      # new drafts per compose
SHOWN = 10                   # incidents printed
FETCH_S = 30.0               # each of the two `git fetch` of Mind main, at most
#: Whose pull request may own an incident: anyone can open one that names a check.
TRUSTED = ("owner", "member", "collaborator")
#: `gather`'s names for the searches that find work already under way.
SEARCHES = {"open PRs and issues", "merged PRs", "possible repairs", "GitHub"}
#: Classes with no development work in them.
NO_TASK = ("local_checkout", "stale_evidence")
#: Heart's keys for the main CI of a library and of a workspace, which a push starts.
MAIN_CI = {"lib_ci": "library", "ws_ci": "workspace"}
#: Who starts the run that shows a repair. No single command does, so none is given.
#: The nightly's own gate (`activity_gate.py`) counts changes in release repositories only.
RELEASE = ("you, by asking for a release rehearsal with /release. The nightly release runs the "
           "same checks, but only when a release repository has changed and nothing stops it, "
           "so do not count on it")
#: Every kind of next step, and how the headline counts it.
KINDS = {
    "question": ("question", "questions"), "review": ("repair to merge", "repairs to merge"),
    "confirm": ("run to start", "runs to start"), "name": ("task to name", "tasks to name"),
    "chat": ("task for a chat", "tasks for a chat"),
    "claimed": ("claimed", "claimed"), "picked": ("named in this brief", "named in this brief"),
    "look": ("task to look into", "tasks to look into"), "file": ("not filed", "not filed"),
    "elsewhere": ("not listed now", "not listed now"), "start": ("with no task", "with no task")}
SEE = "See its status above: whether it waits for you is not judged here."
CHAT = "Do its task in a chat: no shift worker can commit to PyAutoMind."
STEP = 700                   # characters of a next step
#: How a run ends that tested nothing to the end.
UNFINISHED = {"cancelled", "skipped", "stale", "startup_failure", "action_required", ""}
BY_HAND = (", or you on GitHub. A re-run there tests that run's own old commit, so choose a "
           "run that has the fix")
_RUN_URL = re.compile(r"https://(?:api\.github\.com/repos|github\.com)/[\w.-]+/([\w.-]+)"
                      r"/actions/runs/\d+")


def plain(text, limit: int = 200) -> str:
    """Untrusted text on one line that can form no heading, field, link, mention,
    mark or code span."""
    text = re.sub(r"(?i)\b(?:https?|ftp)://\S+|\bwww\.\S+", "",
                  str(inc._clean(str(text or ""))))
    text = re.sub(r"[<>\[\]`|@*\\]|(?<!\w)#", " ", text)
    text = " ".join(text.split()).strip(" :#-")
    return text if len(text) <= limit else text[:limit - 3].rstrip() + "..."


# --- reading ----------------------------------------------------------------------

def read_heart(heart_json: str, now) -> tuple[dict, str]:
    """(Heart's document, why there is none or what was not read): a saved one, or
    the choice the launch check makes, over the published `board.json`, whose
    reasons have ids."""
    if heart_json:
        try:
            doc = json.loads(Path(heart_json).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            return {}, f"{heart_json} unreadable ({exc})"
        return (doc, "") if isinstance(doc, dict) else ({}, f"{heart_json} is not a document")
    import _diagnose_gather
    read = []
    doc, _, why = _green.local_or_feed(
        _green._hf(), lambda: read.append(1) or _diagnose_gather.published(), now)
    return doc or {}, why if not doc else "" if read else (
        "the laptop's reading is recent, so the published one was not read")


def _reds(doc: dict) -> list[dict]:
    """The RED reasons of a document, with or without ids."""
    rows = [r for r in doc.get("reasons_detail") or [] if isinstance(r, dict)]
    known = {str(r.get("text")) for r in rows}
    return [r for r in rows if r.get("severity") == "red"] + [
        {"text": t, "severity": "red"} for t in doc.get("red_reasons") or []
        if isinstance(t, str) and t not in known]


def _classify(reason: dict) -> dict:
    return _green.classify({"severity": "red", "text": str(reason.get("text") or ""),
                            "heart_key": str(reason.get("key") or ""),
                            "repo": str(reason.get("repo") or "")})[0]


def _vantage(doc: dict) -> str:
    return inc._vantage(doc) or inc.FEED


def _elsewhere(doc: dict, records: list[dict]) -> list[dict]:
    """The open incidents that this document's vantage never saw."""
    return [r for r in records if inc.is_open(r) and _vantage(doc) not in r["vantages"]]


def _second(doc: dict, records: list[dict]) -> list[dict]:
    """The open incidents that need the other place's reading too: those only it saw,
    and those that are over only when every place that saw them says so."""
    return _elsewhere(doc, records) + [
        r for r in records if inc.is_open(r) and _vantage(doc) in r["vantages"]
        and len(r["vantages"]) > 1
        and any(e["kind"] in inc.BY_READING for e in r["failures"].values())]


def evidence_for(doc: dict, records: list[dict], mind: Path, now, saved: bool, notes: list,
                 other: dict) -> tuple[dict, dict, bool, dict]:
    """(evidence, known repairs, was GitHub searched for them, the evidence of `other`,
    a second Heart document, for the incidents seen only there). Also the runs that
    open incidents cite and Heart no longer does, so that a later pass is seen. A
    saved document is its own evidence, with what was known of repairs as `known`."""
    if saved or not isinstance(doc.get("reasons_detail"), list):
        return doc, doc.get("known") or {}, "known" in doc, other
    theirs = {i["id"] for r in _elsewhere(doc, records) for i in r["reasons"].values()}
    red = _reds(doc)
    more = [r for r in _reds(other) if r.get("id") in theirs]
    asked = {str(r.get("id")) for r in red + more}
    extra = [{"id": r["id"], "severity": "red", "text": r["text"], "repo": r["repo"],
              "key": r["id"].split(":")[0], "run_url": r["urls"][-1]}
             for rec in records if inc.is_open(rec) for r in rec["reasons"].values()
             if r["id"] not in asked and any(r["urls"])]
    if not extra and all(_classify(r)["cls"] == "local-checkout" for r in red + more):
        return doc, {}, False, other
    import _diagnose_gather
    import _sweep
    print("recovery: reading the evidence behind Heart's RED from GitHub "
          "(about 1 minute, 7 at most)", file=sys.stderr)
    try:
        evidence, known = _diagnose_gather.gather(
            {**doc, "reasons_detail": doc["reasons_detail"] + more + extra}, now,
            _sweep.config(_green.BRAIN / "config" / "policy.yaml"), mind=mind, records=records)
    except Exception as exc:  # noqa: BLE001 - the reasons still get an owner
        notes.append(f"GitHub could not be read ({type(exc).__name__}: {exc})")
        unread = [{"part": "GitHub", "why": "failed"}]
        return {**doc, "unread": unread}, {}, False, {**other, "unread": unread}

    def seen_by(heart):
        # A run only the record cites says what passed since, not what is RED now.
        now_red = {inc._run_id(r.get("run_url")) for r in _reds(heart)}
        return {**{k: v for k, v in evidence.items() if k not in _diagnose_gather.HEART_KEYS},
                **{k: heart[k] for k in _diagnose_gather.HEART_KEYS if k in heart},
                "observed_at": heart.get("observed_at") or heart.get("ts"),
                "failures": [f for f in evidence["failures"]
                             if now_red & {str(n) for n in f.get("seen_in_runs") or []}]}
    unread = evidence.get("unread") or []
    if unread:
        notes.append(f"{len(unread)} part(s) of the evidence could not be read, so nothing is "
                     "closed: " + "; ".join(f"{u['part']} ({u['why']})" for u in unread[:3]))
    return (seen_by(doc), known, not SEARCHES & {u["part"] for u in unread},
            seen_by(other) if other else {})


# --- what would show it is over ---------------------------------------------------------

def _is_unit_test(check: str) -> bool:
    return ".py::" in check


def validation(rec: dict) -> dict:
    """What must happen before `rec` can close, from the record alone: the checks still
    to pass, the workflows, the fixes the run must contain, who or what starts it, and the
    command where one does it all. All of it is text: neither this nor the pass starts
    anything."""
    left = [e for e in rec["failures"].values() if e["state"] != "passed"]
    checks = sorted({e["check"] for e in left})
    fixes = [{"name": inc._name(f), "commit": str(f.get("merge_commit") or "")[:10],
              "merged_at": inc._stamp(f.get("merged_at"))} for f in rec["fixes"]]
    out = {"checks": checks, "workflows": [], "fixes": fixes, "who": "", "commands": [],
           "unit_tests": any(_is_unit_test(e["check"]) and e["kind"] != "workflow" for e in left),
           "words": "every check has passed"}
    if left and all(e["kind"] in inc.BY_READING for e in left):
        places = " and the ".join(rec["vantages"])
        return {**out, "who": "whoever uses that machine" if inc.LAPTOP in rec["vantages"]
                else "Heart, at its next reading there",
                "commands": ["pyauto-heart tick"] if inc.LAPTOP in rec["vantages"] else [],
                "words": f"a newer full Heart reading from the {places} must not list it"}
    out["workflows"] = flows = sorted({f for e in left for f in e["cited"] or e["flows"]})
    who = []
    for e in left:
        at = " and ".join(sorted({f.partition("/")[0] for f in e["cited"] or e["flows"]}))
        why = [(r["id"].split(":")[0], r) for c in e["reasons"] if (r := rec["reasons"].get(c))]
        who.append(RELEASE if any(_classify({**r, "key": k})["rule"] == "release-validation"
                                  for k, r in why)
                   else (f"the next push to main of {at}, which the merge of a fix there is"
                         if at and any(k in MAIN_CI for k, _ in why)
                         else "the workflow's own trigger, if it has one") + BY_HAND)
    named = " and ".join(f"{f['name']}" + (f" (commit {f['commit']})" if f["commit"] else "")
                         for f in fixes)
    more = f" and {len(checks) - 1} more" if len(checks) > 1 else ""
    if left:
        out["words"] = (
            f"a newer run of {' and of '.join(flows) or 'the failing workflow'} must finish and "
            + ("pass" if all(e["kind"] == "workflow" for e in left)
               else f"list {checks[0]}{more} as passed")
            + (f", and must contain {named}" if named else "")
            + (". No later run settles that alone, because a newer passing run does not list the "
               "check: restore it, or retire the incident" if inc._undecided(rec) else ""))
    return {**out, "who": "; ".join(dict.fromkeys(who))}


def _outcome(records: list[dict], after: list[dict], docs, now: str) -> None:
    """Note on each incident of `after` that this pass closed what else it closed and
    what Heart still lists as RED, with Heart's own verdict as it was read."""
    was = {r[inc.KEY]: r["stage"] for r in records}
    done = [r for r in after if r["stage"] == "verified" != was.get(r[inc.KEY], "verified")]
    red = sorted({plain(x["text"]) for doc in docs if doc for x in _reds(doc)})
    for rec in done:
        inc._log(rec, now, "recovered", still_red=red,
                 heart=plain(next(filter(None, docs), {}).get("verdict"), 20).lower(),
                 recovered_with=sorted(r[inc.KEY] for r in done if r is not rec))


# --- writing ------------------------------------------------------------------------

def _contains_main(mind: Path) -> bool:
    return not mw._git(mind, "merge-base", "--is-ancestor", "origin/main", "HEAD",
                       check=False).returncode


def _not_ready(mind: Path) -> str:
    """Why nothing may be written from this worktree, or "": its drafts, questions
    and record must be those of `origin/main` now."""
    try:
        mw.fetch(mind, timeout=FETCH_S)
        if not _contains_main(mind):
            return "this worktree is behind origin/main, use a new one"
        if mw._git(mind, "status", "--porcelain", "--", inc.JSONL, inc.PAGE).stdout.strip():
            return "the incident record here has uncommitted changes, which are kept"
    except Exception as exc:  # noqa: BLE001
        return f"main could not be read ({plain(exc, 160)})"
    return ""


def _apply(mind: Path, ops: list[dict], wrote: list[str]) -> None:
    """Check every op, then apply them. `wrote` gains each path as it is written."""
    lm = mw._ledger_merge(mind)
    errors = [e for op in ops for e in mw.validate_op(op, lm)]
    if errors:
        raise mw.MindWriteError("; ".join(errors))
    for op in ops:
        mw.apply_op(mind, op, lm)
        wrote[:] = inc._add(wrote, [op["path"]])


def _save(mind: Path, records, changed, base, wrote: list[str], fetch: bool) -> None:
    """Write the changed rows over the record as main has it now. Raises
    `IncidentError`, with nothing written, when main changed one of them."""
    if fetch:
        mw.fetch(mind, timeout=FETCH_S)
    paths = (inc.JSONL, inc.PAGE)
    ref = "HEAD" if _contains_main(mind) else "origin/main"
    texts = {p: mw._main_text(mind, p, ref) or "" for p in paths}
    ops = inc.ops(records, changed, base, texts[inc.JSONL])
    for path in paths if ref != "HEAD" else ():
        (mind / path).parent.mkdir(parents=True, exist_ok=True)
        (mind / path).write_text(texts[path], encoding="utf-8")
    try:
        _apply(mind, ops, wrote)
    except Exception as exc:
        raise mw.MindWriteError(f"{plain(exc)}. If git shows a change to {inc.JSONL} or "
                                f"{inc.PAGE}, it is a part only: undo it") from exc


# --- the incidents of one pass --------------------------------------------------------

def _step(rec: dict, to: str, now, why: str, **fields) -> dict:
    """`move` where the stage table allows it, else `rec` as it is."""
    return inc.move(rec, to, now, why, **fields) if to in inc.STAGES[rec["stage"]] else rec


def _fileable(reasons: list[dict]) -> list:
    """The findings that a shift's own writers file for these reasons of Heart's."""
    return [f for f in _maintain.release_findings({"reasons": reasons})
            if not _maintain.human_only_reason(f)]


def _offers(docs, lane: dict | None) -> list[str]:
    """The keys that Heart's reasons, of any colour, give the lane and the writer."""
    out = [f.key for doc in docs if doc for f in _fileable(
        (_green.from_doc(doc)["reasons"] if "verdict" in doc else [])
        + [{"severity": str(r.get("severity") or ""), "text": str(r.get("text") or ""),
            "heart_key": str(r.get("key") or ""), "repo": str(r.get("repo") or "")}
           for r in doc.get("reasons_detail") or [] if isinstance(r, dict)])]
    return list(dict.fromkeys(out + [f["key"] for f in (lane or {}).get("findings") or []
                                     if f.get("cls") == "fixable-dev" and f.get("key")]))


class _Lane:
    """The shift's own writers and one incident."""

    def __init__(self):
        self.keys: list[str] = []     # what they file it under
        self.prompts: list[str] = []  # the prompts that exist for those
        self.did = ""                 # what the lane did in this compose
        self.lane = False             # the lane files it, and not only the writer
        self.missed: list[str] = []   # failing checks that no key names
        self.covers: set[str] = set() # Heart's reasons that a prompt was filed for

    def add(self, path: str) -> None:
        self.prompts = inc._add(self.prompts, [path] if path else [])

    def more(self) -> str:
        """The other prompts, and the checks that none of them covers."""
        left = ", ".join(self.missed[:3]) + (
            f" and {len(self.missed) - 3} more" if len(self.missed) > 3 else "")
        return (f"; also {', '.join(self.prompts[1:3])}" if self.prompts[1:] else "") + (
            f"; not covered: {left}" if left else "")


class _Pass:
    """What every incident of one pass is judged against."""

    def __init__(self, mind, now, hold, shift, evidence, known, searched, heart, lane=None,
                 wrote=None, notes=None, only=None, cap=CAP, writer=False,
                 offers=()):
        self.mind, self.now, self.hold, self.shift = mind, now, hold, shift
        self.evidence, self.known, self.searched, self.heart = evidence, known, searched, heart
        self.lane_did, self.writer, self.offers = lane, writer, offers
        self.active = mwr.active_text(mind)
        self.wrote = [] if wrote is None else wrote
        self.notes = [] if notes is None else notes
        self.reading = inc.read(evidence, now)
        self.docs = mwr.corpus(mind)[0]
        self.only, self.cap = only, cap  # the incidents to judge (None: all), new drafts left
        self.records: dict = {}
        self.crowded = False  # several incidents in one reading

    def chain(self, rec: dict) -> list[str]:
        """This incident and the earlier episodes of the same failure."""
        out = []
        while rec and rec[inc.KEY] not in out:
            out.append(rec[inc.KEY])
            rec = self.records.get(rec["episode_of"])
        return out

    def own_task(self, rec: dict) -> str:
        """The draft filed for this incident or an earlier episode, while it is there."""
        return next((p for i in self.chain(rec) for p, t in self.docs.items()
                     if mwr.key_marked(t, KEY + i)), "")

    def started(self, path: str) -> bool:
        return mwr.started(path, self.active)

    def claim(self, url: str) -> tuple[bool, str]:
        """(does `active.md` claim this issue, the prompt of that task or "")."""
        for part in re.split(r"(?m)^(?=## )", self.active):
            if url and re.search(re.escape(url) + r"(?![\w/])", part):
                slug = part[3:].partition("\n")[0].strip()
                return True, next((p for p in self.docs if Path(p).stem == slug), "")
        return False, ""

    def lane(self, rec: dict) -> _Lane:
        """What the keep-Heart-green lane or the maintenance writer files this RED
        under: its reasons, and else each failing check that Heart also gives as a
        finding of its own, such as the workspace validation line."""
        out = _Lane()
        docs = {p: t for p, t in self.docs.items() if not mwr.of_incident(t)}
        did = {_maintain._norm_ci(str(x.get("key") or "")): x["outcome"] for x in reversed(
            (self.lane_did or {}).get("findings") or []) if x.get("outcome")}
        for r in rec["reasons"].values():
            reason = {"severity": "red", "text": str(r.get("text") or ""),
                      "heart_key": r["id"].split(":")[0], "repo": str(r.get("repo") or "")}
            for f in _fileable([reason]):
                out.keys.append(f.key)
                out.lane |= any(c["key"] and c["cls"] == "fixable-dev"
                                for c in _green.classify(reason))
                path = mwr.known_cause(f.key, mwr.covering(docs)) or next(
                    (p for p, t in docs.items() if mwr.key_marked(t, f.key)), "")
                out.add(path)
                out.covers |= {r["id"]} if path else set()
        whole = bool(out.keys)
        checks = {e["check"].partition("::")[0]: e["check"] for e in rec["failures"].values()
                  if e["state"] == "failing"}
        covered = set()
        for path, text in docs.items():
            for key in mwr.source_keys_of(text) or mwr.generated_keys(text):
                if mwr.key_check(key) in checks:
                    covered.add(mwr.key_check(key))
                    out.keys.append(key)
                    out.add(path)
        for key in self.offers:
            if mwr.key_check(key) in checks:
                covered.add(mwr.key_check(key))
                out.keys.append(key)
                out.lane = True
        out.did = next((did[k] for k in out.keys if k in did), "")
        if out.keys and not whole:
            out.missed = [c for k, c in checks.items() if k not in covered]
        return out

    def left(self, lane_: _Lane) -> dict:
        """What to say of a RED that the lane or the maintenance writer can file and
        has not. The pass never files it: its draft would be one that no shift runs
        by itself, and it would take the place of theirs."""
        lane, did = self.lane_did or {}, lane_.did.replace(", which is under way", "")
        if self.writer:
            return {"none": "not filed yet: the maintenance writer comes after this pass",
                    "do": "Read the Maintenance section of the shift's brief: it says whether "
                          "the writer filed this."}
        if not lane_.lane:
            return {"none": "not filed: only the maintenance writer files this, and it does "
                            "not run here", "you": True,
                    "do": "Compose a shift with a Homeostasis share, or with `--maintenance`: "
                          "its writer files this."}
        if did.startswith("deferred"):
            return {"none": f"not filed: the lane is at its cap of {lane.get('cap', '?')}",
                    "do": "Compose the next shift: the lane tries it again there."}
        if "since left the backlog" in did:
            return {"none": f"not filed: {did}", "do": "Compose the next shift: its writer files it again."}
        if "mentioned by" in did or "queue.md" in did:
            return {"none": f"not filed: {did}", "you": True,
                    "do": "Check that what the lane found covers this failure."}
        return {"none": "not filed: " + (did or lane.get("note") or (
                    "no lane ran here" if self.lane_did is None else "the lane did not say why")),
                "you": True, "do": "Compose a shift with the keep-Heart-green lane on "
                                   "(`--green pick`): it files this."}

    def repairs(self, d: dict, keys: list[str]) -> tuple[list[dict], str, str]:
        """(the pull requests, the prompt, the claimed issue) that own the repair."""
        pulls = {inc._name(p): p for p in self.known.get("pull_requests") or []}
        fixes, task, claimed = [], "", ""
        for r in d.get("repairs") or []:
            # One run can hold several incidents, so naming the run names none of them.
            if r["match"] != "known" or self.crowded and r["how"] == "names the failing run":
                continue
            if r["kind"] == "pull request" and r["author_role"] in TRUSTED and r["name"] in pulls:
                p = pulls[r["name"]]
                fixes.append({"repo": str(p["repo"]), "number": int(p["number"]),
                              "merged_at": inc._stamp(p.get("merged_at")),
                              **_commit(p)})
            elif r["kind"] == "issue":
                held, prompt = self.claim(r["url"])
                task, claimed = task or prompt, claimed or (r["name"] if held else "")
            elif r["kind"] == "task":  # a generated one is about its own key only
                made_for = mwr.source_key_of(self.docs.get(r["name"], ""))
                task = task or ("" if made_for and made_for not in keys else r["name"])
        return fixes, task, claimed

    def fixes(self, rec: dict, found: list[dict]) -> tuple[dict, bool]:
        """(`rec` with its repairs up to date, whether one is in hand). A repair is
        no longer in hand once a run that started after its merge fails."""
        pulls = {inc._name(x): x for x in self.known.get("pull_requests") or []}
        fixes = {inc._name(f): f for f in rec["fixes"]}
        for name, f in list(fixes.items()):
            if f.get("merged_at"):
                continue
            if name in pulls:
                fixes[name] = {**f, "merged_at": inc._stamp(pulls[name].get("merged_at")),
                               **_commit(pulls[name])}
            elif self.searched:  # neither open nor merged since the failing run began
                del fixes[name]
        fixes.update({inc._name(f): {**fixes.get(inc._name(f), {}), **f} for f in found})
        if list(fixes.values()) != rec["fixes"]:
            rec = inc.record_fixes(rec, list(fixes.values()), self.now, ", ".join(fixes))
        waiting = [n for n, f in fixes.items() if not f.get("merged_at")]
        if waiting:
            return _step(rec, "pr-open", self.now, f"{', '.join(waiting)} is open"), True
        failed, says = self.since(rec)
        if fixes and not failed:
            # A question about a check that no run lists stands until it is answered.
            asked = rec["stage"] == "awaiting-human" and inc._undecided(rec)
            return rec if asked else _step(rec, "awaiting-validation", self.now,
                                           f"{', '.join(fixes)} merged"), True
        if rec["stage"] in ("pr-open", "awaiting-validation"):
            rec = _step(rec, "diagnosing", self.now, says if fixes else "its pull request is closed")
        return rec, False

    def since(self, rec: dict) -> tuple[bool, str]:
        """(did the check fail again since every fix merged, what the runs since then
        say of the repair, in words). Only a run that has the fixes and lists the check
        as failed shows that the repair did not hold."""
        merged = [inc._stamp(f.get("merged_at")) for f in rec["fixes"]]
        if not merged or not all(merged):
            return False, ""
        names, at = " and ".join(map(inc._name, rec["fixes"])), max(merged)
        runs = [{**r, "contains": [inc._name(f) for f in rec["fixes"]]}
                if r["contains"] is True else r for r in self.reading["attempts"]]
        failing = [e for e in rec["failures"].values() if e["state"] == "failing"]

        def lists(r, e):
            return inc._failed(inc._said(r, e["check"])) or r["run"] in e["runs"] and (
                e["kind"] == "check" or r["conclusion"] not in UNFINISHED)
        new = [r for r in runs if r["created_at"] > at]
        proof = next((r for r in new if not inc._fix_problem(rec, r)
                      and any(lists(r, e) for e in failing)), None)
        if proof:
            return True, (f"The repair {names} did not hold: run {proof['run']}, which has it, "
                          "lists the check as failed.")
        ended = {r["created_at"] for r in new if r["conclusion"] in UNFINISHED}
        if any(e["last_failed"] > at and (e["kind"] == "check" or e["last_failed"] not in ended)
               for e in failing):
            return True, (f"The check failed again in a run that began after {names} merged. That "
                          "run is not shown to have the repair.")
        if any(max(e["last_failed"], e["doubted"]) > at for e in failing):
            return False, (f"A run since {names} merged did not finish this check, so the repair "
                           "is not confirmed.")
        return False, ""

    def file(self, wanted: list[tuple]) -> dict[str, str]:
        """File drafts, those with a question first: {incident: why none was filed}.
        The cap counts what was filed, so a refused one leaves its place to the next."""
        wanted = sorted(wanted, key=lambda w: not (w[1]["question"] or inc._undecided(w[0])))
        out: dict[str, str] = {}
        while wanted and self.cap > 0:
            now, wanted = wanted[:self.cap], wanted[self.cap:]
            if self.hold:
                out |= {rec[inc.KEY]: "would be filed" for rec, _ in now}
                break
            before = set(self.docs)
            try:
                res = mwr.file_findings(
                    [_finding(*w) for w in now],
                    {"incident": {"ok": True, "source": "the recovery pass", "age_hours": 0.0}},
                    self.mind, cap=CAP, state_path=None, now=inc._time(self.now), close=False,
                    settled={})
            finally:  # what a fault left behind is written too
                self.docs = mwr.corpus(self.mind)[0]
                new = sorted(set(self.docs) - before)
                self.cap -= len(new)
                self.wrote[:] = inc._add(self.wrote, new)
            out |= {r["key"][len(KEY):]: f"not filed: {r['reason']}" for r in res["skipped"]}
        return out | {rec[inc.KEY]: f"not filed: {CAP} per compose, next time if still RED"
                      for rec, _ in wanted}

    def question(self, rec: dict, d: dict | None, task: str) -> tuple[dict, str, str]:
        """(`rec`, the question's line, its next step). One at a time for a failure,
        and another only when the last was settled and the failures changed since."""
        marks = tuple(f"{GATE}{i[3:]}-" for i in self.chain(rec))
        entries = [e for e in _questions.read(self.mind)
                   if e["fields"].get("gate", "").startswith(marks)]
        now = sum(e["state"] == "failing" for e in rec["failures"].values())
        unrun = inc._undecided(rec)
        for e in entries:
            if e["state"] in ("open", "deferred"):
                line = f"{e['id']}: {plain(e['fields'].get('ask'))}"
                was = e["fields"]["gate"].split("-")[-2]
                grown = f" (asked when {was} failed, {now} fail now)" if was != str(now) else ""
                rec = _step(rec, "awaiting-human", self.now, f"asked as {e['id']}", question=line)
                return rec, line + grown, f"Answer {e['id']} (/questions)."
        if d and d["question"]:
            more = f" and {len(d['checks']) - 1} more" if len(d["checks"]) > 1 else ""
            kind, ask = "intended", f"{d['checks'][0].rsplit('/', 1)[-1]}{more}: {d['question']}"
            options = ["Intended: the check follows", "Not intended: fix the library"]
        elif unrun:
            kind, options = "not-run", ["Restore the check", "Retire the incident"]
            ask = (f"No newer run tests {unrun[0].split(': ')[0]}. Restore it, or retire the "
                   "incident?")
        else:
            kind = ask = ""
        gate = f"{marks[0]}{now}-{inc._hash(kind, sorted(rec['failures']))}"
        said = next((e for e in entries if e["fields"]["gate"] == gate), None)
        if entries and rec["stage"] == "awaiting-human":
            rec = _step(rec, "diagnosing", self.now, f"{entries[-1]['id']} {entries[-1]['state']}")
        if said or not kind or self.reading["stale"]:
            e = said or (entries or [None])[-1]
            return rec, e and (f"{e['id']} {e['state']}: "
                               + plain(e["fields"].get("answer") or e["fields"].get("dropped"),
                                       120)) or "", ""
        ask, why = plain(ask), "would be asked" if self.hold else \
            "" if task else "not asked: it needs a Mind task first"
        if not why:
            try:
                _apply(self.mind, [_questions.add_op({
                    "task": task, "kind": _questions.RULING, "gate": gate, "ask": ask,
                    "options": options, "shift": self.shift, "asked": self.now[:16] + "Z",
                    "worker": "recovery pass"})], self.wrote)
                return self.question(rec, d, task)
            except Exception as exc:  # noqa: BLE001 - the incident is still recorded
                why = f"not asked: {plain(exc, 120)}"
        return rec, f"{ask} ({why})", \
            f"Answer this through /questions (it has no number yet): {ask}"

    def close(self, rec: dict, listed: bool) -> tuple[dict, str]:
        """(`rec`, why it stays open). Heart must not list it, from a place that saw
        it, and nothing may be unread."""
        rec = inc.record_passes(rec, (), self.now, self.reading)
        if listed:
            return rec, "Heart still lists it"
        if self.reading["vantage"] not in rec["vantages"]:
            return rec, (f"this reading is from the {self.reading['vantage']}, and one from the "
                         f"{' or the '.join(rec['vantages'])} is needed")
        if self.reading["stale"] or self.evidence.get("unread"):
            return rec, "the evidence is " + ("stale" if self.reading["stale"] else "incomplete")
        missing = inc.missing_evidence(rec, (), self.now, self.reading)
        if missing:
            return rec, missing[0]
        rec = _step(rec, "awaiting-validation", self.now, "Heart no longer lists it")
        runs = sorted({x["run"] for e in rec["failures"].values() for x in e["passes"].values()})
        why = f"passed in run {', '.join(runs)}" if runs else "gone from a newer full reading"
        return inc.move(rec, "verified", self.now, why, reading=self.reading), why

    def first_seen(self, rec: dict) -> dict:
        """`rec` with when Heart's own log first shows its reasons RED, noted once. Not
        where another incident had the same reason since then: the log cannot tell the
        two apart, and the start would be the other one's."""
        ids = {r["id"] for r in rec["reasons"].values()}
        rows = [r for r in _reds(self.evidence) if r.get("id") in ids]
        times = [inc._stamp(r.get("first_seen")) for r in rows]
        start = min(filter(None, times), default="")
        shared = any(ids & {r["id"] for r in o["reasons"].values()}
                     and (inc.is_open(o) or (o["resolved_at"] or o["history"][-1]["at"]) >= start)
                     for i, o in self.records.items() if i != rec[inc.KEY])
        if rec.get("first_seen") or not start or shared:
            return rec
        return {**rec, "first_seen": {"at": start, "exact": len(rows) == len(ids) and all(
            r.get("first_seen_exact") is True for r in rows) and all(times)}}

    def not_over(self, rec: dict, listed: bool) -> str:
        """Why an incident whose fixes are merged stays open, in words."""
        runs = {r["run"]: r for r in self.reading["attempts"]}
        flows = {f for e in rec["failures"].values() for f in e["cited"] or e["flows"]}
        going = [r["run"] for r in runs.values() if inc._flow(r) in flows and r["run"]
                 and not r["completed_at"]]
        said = [w["why"] for k in sorted(rec["failures"]) if (w := inc._weigh(
            rec, k, self.reading["attempts"], self.now, self.reading))["missing"]]
        why = ("the evidence is stale" if self.reading["stale"] else
               "part of the evidence could not be read" if self.evidence.get("unread") else
               f"run {going[-1]} has not finished" if going else
               next(filter(None, said), "") or "no run since the last failure has passed")
        return ("Heart still lists it, and " if listed else "") + plain(why)

    def work(self, records: list[dict], blocked: set) -> list[dict]:
        """The record after this pass; `rows` gets one row per open incident."""
        self.was = {r[inc.KEY] for r in records}
        seen = inc.observe(records, self.reading, blocked)
        self.records = {r[inc.KEY]: r for r in seen["records"]}
        self.notes += [f"{a['incident'] or 'in the reading'}: {a['detail']}"
                       for a in seen["actions"] if a["action"] in ("refused", "unreadable")]
        try:
            found = {d["incident"]: d for d in _diagnose.diagnose(
                self.evidence, self.known, records)}
        except Exception as exc:  # noqa: BLE001 - an owner does not need a diagnosis
            found = {}
            self.notes.append(f"no diagnosis ({type(exc).__name__}: {exc}): the owner is the "
                              "repository holding the failing check")
        keys, self.crowded = {u["key"] for u in self.reading["failures"]}, len(found) > 1
        plan, wanted = [], []
        for rec in [r for r in seen["records"] if inc.is_open(r) and (
                self.only is None or r[inc.KEY] in self.only)]:
            d = found.get(rec[inc.KEY])
            listed = bool(keys & rec["failures"].keys()) or \
                inc._heart_says(rec, self.reading)[0] == "listed"
            rec = self.first_seen(rec) if listed else rec
            if listed and rec["stage"] == "detected":
                rec = _step(rec, "diagnosing", self.now, "first-pass diagnosis: "
                            + (d["status"] if d else "could not run"))
            if d and "cause" in d["fields"] and rec["stage"] == "diagnosing":
                cause = d["fields"]["cause"]
                rec = _step(rec, "cause-known", self.now, "; ".join(d["proof"]) or d["cause"],
                            cause=cause) if d["stage"] == "cause-known" else inc.annotate(
                                rec, self.now, cause=cause)
            lane = self.lane(rec)
            fixes, task, claimed = self.repairs(d or {}, lane.keys)
            rec, in_hand = self.fixes(rec, fixes)
            mine = self.own_task(rec)
            work = not (d and d["class"] in NO_TASK)
            # A shift runs their task by itself, so it stands and not an unstarted own one.
            theirs = task or ("" if self.started(mine) else (lane.prompts or [""])[0])
            path = (theirs or mine) if work else ""
            x = {"d": d, "lane": lane, "listed": listed, "in_hand": in_hand, "none": "none", "left": {},
                 "theirs": theirs, "path": path, "claimed": "" if theirs or self.started(mine) else claimed,
                 # Only a lane draft that covers every check replaces the incident's own.
                 "instead": mine if theirs in lane.prompts and not lane.missed else "",
                 "more": lane.more() if path in lane.prompts else ""}
            if x["claimed"]:
                x["none"] = f"none here: active.md names {claimed}"
                x["more"] = f"; active.md names {claimed}"
            elif work and listed and not in_hand and not path and not rec["tasks"]:
                if lane.keys:
                    x["left"] = self.left(lane)
                    x["none"] = x["left"]["none"] + lane.more()
                elif not d:
                    pass
                elif not self.searched:
                    x["none"] = "none: whether there is a repair could not be read"
                elif not self.reading["stale"]:
                    wanted.append((rec, d))
            plan.append((rec, x))
        refused, self.rows = self.file(wanted), []
        for rec, x in plan:
            rec = inc.record_passes(rec, (), self.now, self.reading)
            rid = rec[inc.KEY]
            x["path"] = x["path"] or (self.own_task(rec) if rid not in refused else "")
            x["none"] = refused.get(rid, x["none"])
            rec = inc.annotate(rec, self.now, tasks=inc._add(rec["tasks"], [x["path"]])
                               if x["path"] else [])
            x["question"] = x["ask"] = ""
            free = not (x["in_hand"] or x["claimed"])
            if inc._undecided(rec) or free and x["listed"]:
                rec, x["question"], x["ask"] = self.question(rec, x["d"] if free else None,
                                                             x["path"])
            elif rec["stage"] == "awaiting-human":  # its question may be open all the same
                x["ask"] = next((f"Answer {e['id']} (/questions)." for e in _questions.read(
                    self.mind) if e["state"] in ("open", "deferred")
                    and rec["question"].startswith(f"{e['id']}:")), "")
            rec, x["still"] = self.close(rec, x["listed"])
            if rec["stage"] == "awaiting-validation":
                x["still"] = self.not_over(rec, x["listed"])
                said = [h.get("why") for h in rec["history"] if h["event"] == "still open"]
                if said[-1:] != [x["still"]]:
                    inc._log(rec, self.now, "still open", why=x["still"])
            row = self.row(rec, x)
            # The page shows this, so it cannot disagree with the brief. The writer keeps a
            # field that a row lacks, so a closed incident gets an empty one.
            self.records[rid] = {
                **inc.annotate(rec, self.now, owner=row["owner"]),
                "next": {"at": self.now, "kind": row["kind"], "step": plain(row["next"], STEP),
                         "task": x["path"], "facts": plain(row["on record"], STEP),
                         "repair": plain(self.since(rec)[1], 300)} if inc.is_open(rec) else {}}
            self.rows.append(row)
        self.rows.sort(key=lambda r: (not r["listed"], not r["question"]))
        return list(self.records.values())

    def coverage(self, rec: dict, x: dict) -> str:
        """The failing checks that no task about this incident names, in words, or that it
        cannot be told. "" if they are all named, or if there is no task."""
        lane, own = x["lane"], self.own_task(rec)
        tasks = [p for p in {x["path"], own, *lane.prompts} if p]
        if not (tasks or x["claimed"]) or lane.covers >= {r["id"] for r in rec["reasons"].values()}:
            return ""
        texts = [self.docs.get(p, "") for p in tasks] + [
            f"{i.get('title')} {i.get('body')}" for i in self.known.get("issues") or []
            if f"{i.get('repo')}#{i.get('number')}" == x["claimed"]]
        vague = any(r["how"] == "names the failing run" and r["match"] == "known"
                    and r["name"] in (x["path"], x["claimed"])
                    for r in (x["d"] or {}).get("repairs") or []) or not any(texts)

        def named(text, check):
            """True, False, or None: it names the script and not whose, or not which test."""
            head, _, test = check.partition("::")
            project, _, script = head.partition(":")
            keys = mwr.source_keys_of(text) or mwr.generated_keys(text)
            if f'"{plain(check, 160)}"' in text:  # as `_finding` lists it
                return True
            if ".py" not in check:
                return check in text or (False if lane.covers else None)
            if keys and not mwr.of_incident(text):  # a generated one is about its keys only
                return head in map(mwr.key_check, keys)
            said = [(m[1] and inc._check(f"{m[1]}:{script}") == head, m[2]) for m in re.finditer(
                rf"(?<![\w.-])(?:([\w.-]+)[:/])?{re.escape(script)}(?:::([\w:.-]+))?(?!\w)", text)]
            if any(whose and which in (None, test) for whose, which in said):
                return True
            return None if any(whose is None and not keys or whose and test.startswith(f"{which}[")
                               for whose, which in said) else False
        gaps, unknown = [], False
        words = {e["check"]: inc.shown(e) for e in rec["failures"].values()
                 if e["state"] == "failing"}
        for c in sorted(words.keys() - lane.covers):
            says = [named(t, c) for t in texts]
            if True not in says:
                unknown |= vague or None in says
                gaps += [] if vague or None in says else [words[c]]
        return " ".join(filter(None, [gaps and f"No task names {', '.join(gaps[:5])}" + (
            f" and {len(gaps) - 5} more" if len(gaps) > 5 else "") + ".",
            unknown and "Which checks its task covers is not on record."]))

    def on_record(self, rec: dict, x: dict) -> tuple[str, str]:
        """(claimed | picked | "", what the record holds of its task, in words)."""
        path, issue, kind, said = x["path"], x["claimed"], "", ""
        own, status = mwr.listed(path, issue, self.active)
        if own:
            kind, status = "claimed", plain(status, 160)
            said = "active.md lists its task " + (f'as "{status}".' if status
                                                  else "and gives no status.")
        elif issue:
            said = f"active.md names {issue}, and lists no task for it."
        elif path in ((self.lane_did or {}).get("picks") or []):
            kind, said = "picked", (f"The brief of {self.shift} names its task. Whether it was "
                                    "launched is not recorded here.")
        elif path:
            said = "Its task is filed, and active.md does not list it."
        return kind, f"{said} {self.coverage(rec, x)}".strip()

    def for_a_chat(self, path: str) -> bool:
        """Is the task at `path` one that no shift can finish (`_brief.mind_task_why`)?"""
        import _brief  # noqa: E402 — deferred: only an incident with a task needs it
        f = self.mind / path
        return f.is_file() and bool(_brief.mind_task_why(
            f.read_text(encoding="utf-8", errors="replace"), self.mind, f))

    def row(self, rec: dict, x: dict) -> dict:
        """The words for one incident: who has it, what comes next, its task."""
        d, path, rows = x["d"], x["path"], list(rec["reasons"].values())
        wait = [inc._name(f) for f in rec["fixes"] if not f.get("merged_at")]
        first = d["first_action"] if d else "Read the failing run and find the cause."
        if d and d["first_action"].endswith(_diagnose.NO_RUN):
            first = _classify({**rows[0], "key": rows[0]["id"].split(":")[0]})["action"]
        # A repair that went away owns nothing. Any other owner stands until a diagnosis.
        was = "" if rec["owner"] == inc.OWNER or re.search(r"#|\.md\b", rec["owner"]) \
            else rec["owner"]
        owner = ", ".join(inc._name(f) for f in rec["fixes"]) if x["in_hand"] else \
            path and x["theirs"] or x["claimed"] or (d["owner"] if d and d["owner"] else was or next(
                (r["repo"] for r in rows if r["repo"]), "") or next(
                (m.group(1) for r in rows for u in r["urls"] if (m := _RUN_URL.match(u))),
                "") or self.heart)
        done, proof = rec["stage"] == "verified", validation(rec)
        held, facts = self.on_record(rec, x)
        gone = (f"The {self.reading['vantage']} does not list it now, but it is not closed: "
                f"{x['still']}.") if not x["listed"] else ""
        merge = f"Review and merge {', '.join(wait)}; then a newer run must list the check as passed."
        # `brief --check` refuses a task that edits PyAutoMind (PyAutoBrain#942).
        chat = bool(path) and self.for_a_chat(path)
        name = f"{CHAT if chat else 'Name its task in a shift.'} {first}"
        if done:
            kind, step = "", f"None: {x['still']}."
        elif x["ask"]:
            kind, step = "question", x["ask"] + (
                f" {merge}" if x["in_hand"] and wait else
                f" {name}" if path and not (x["in_hand"] or gone or held) else "")
        elif x["in_hand"] and wait:
            kind, step = "review", merge
        elif x["in_hand"]:
            kind, step = "confirm", (
                f"The fix is merged and not confirmed yet. Who can start the run that shows it: "
                f"{proof['who']}. {proof['words'][:1].upper()}{proof['words'][1:]}.")
        elif held == "claimed":
            kind, step = "claimed", f"{gone} {SEE}"
        elif gone:
            kind, step = "elsewhere", f"{gone} Run /shift --recovery after Heart's next reading."
        elif x["left"]:
            kind, step = "file", x["left"]["do"] + (f" {first}" if x["left"].get("you") else "")
        elif held:
            kind, step = "picked", SEE
        elif x["claimed"] or path.startswith("active/"):
            kind, step = "look", f"Find out whether someone works on it. {first}"
        elif chat:
            kind, step = "chat", name
        elif path:
            kind, step = "name", name
        else:
            kind, step = "start", first
        lost = rec["tasks"][-1] if rec["tasks"] and not path else ""
        return {"incident": rec[inc.KEY], "stage": rec["stage"], "listed": x["listed"],
                "new": rec[inc.KEY] not in self.was, "reasons": sorted(r["id"] for r in rows),
                "checks": inc.names(rec["failures"].values()),
                "owner": plain(owner) or "Heart", "next": step.strip(),
                "task": path and path + " (filed now)" * (path in self.wrote) + x["more"] or (
                    x["none"] if x["claimed"] else
                    f"{lost} is no longer in draft/ or active/" if lost else x["none"]),
                "still open": x["still"] if rec["stage"] == "awaiting-validation" else "",
                "validation": proof if rec["stage"] == "awaiting-validation" else {},
                "question": x["question"], "run": d["run_url"] if d else "",
                "cause": f"{rec['cause']['text']} ({rec['cause']['status']})"
                if rec["cause"] else "not known",
                "ready to close": self.own_task(rec) if done else x["instead"],
                "kind": kind, "on record": facts}


def _commit(pull: dict) -> dict:
    sha = str(pull.get("merge_commit") or "")
    return {"merge_commit": sha} if re.fullmatch(r"[0-9a-f]{7,64}", sha) else {}


def _finding(rec: dict, d: dict):
    """The incident as the maintenance writer files it. Every text is `plain`."""
    checks = [plain(c, 160) for c in d["checks"]]
    flows = sorted({f for e in rec["failures"].values() for f in e["cited"] or e["flows"]})
    owner = d["owner"].split(" or ")[0]
    first = plain(d["first_action"], 300)
    return _maintain.Finding(
        key=KEY + rec[inc.KEY], source="incident",
        repo=owner if re.fullmatch(r"[\w.-]+", owner) else "",
        paths=[c.partition(":")[2] for c in checks[:5] if c.partition(":")[2].endswith(".py")],
        summary=f"Heart RED: {checks[0]}" + (f" and {len(checks) - 1} more"
                                            if len(checks) > 1 else "") + " fails",
        witness=f"a newer run of {plain(' and '.join(flows), 120) or 'the failing workflow'} "
                "lists every check below as passed",
        tier_floor="judge", lane="local-dev",
        evidence={"severity": "red", "action": first.rstrip("."), "checks": checks[:20],
                  "error": plain(d["error"], 300), "run": d["run_url"] if _RUN_URL.fullmatch(
                      d["run_url"]) else "",
                  "cause": f"{d['status']}: {plain(d['cause']) or 'not known'}",
                  "suspects": [f"{plain(s['suspect'], 80)}: {plain(s['why'], 120)}"
                               for s in d["suspects"][:5]]})


# --- the pass ------------------------------------------------------------------------

def _unrecorded(doc: dict, rows: list[dict], heart: str) -> list[dict]:
    """A row for each RED reason that no open incident of `rows` covers."""
    ids, out = {i for r in rows if r["listed"] for i in r["reasons"]}, {}
    for r in _reds(doc):
        if r.get("id") in ids:
            continue
        c = _classify(r)
        out.setdefault(str(r.get("text")), {
            "incident": "", "checks": [str(r.get("text"))], "listed": True,
            "kind": "start", "question": "", "next": c["action"],
            "owner": "the laptop" if c["cls"] == "local-checkout" else c["repo"] or heart})
    return list(out.values())


def run(mind: Path, *, heart_json: str = "", now=None, hold: str = "", shift: str = "",
        probe: bool = True, lane: dict | None = None, writer: bool = False) -> dict:
    """The pass. Never raises. `hold`: why nothing may be written, or "". `lane`:
    what the keep-Heart-green lane did in this compose. `writer`: the maintenance
    writer runs after this pass."""
    now = inc._stamp(now or _dt.datetime.now(_dt.timezone.utc))
    res = {"at": now, "doc": {}, "other": {}, "why": "", "hold": hold, "rows": [],
           "notes": [], "wrote": [], "error": "", "stale": False}
    records, heart, mind, notes = [], "Heart", Path(mind), res["notes"]
    try:
        heart = _green._hf().heart_board_repo() or heart
        doc, res["why"] = read_heart(heart_json, inc._time(now)) if probe or heart_json \
            else ({}, "the Heart read is switched off")
        res["doc"] = doc
        path = mind / inc.JSONL
        records, problems = inc.parse(path.read_text(encoding="utf-8", errors="replace")
                                      if path.is_file() else "")
        if not doc:
            res["hold"] = hold or "Heart was not read"
        elif not hold and (_reds(doc) or any(map(inc.is_open, records))):
            res["hold"] = _not_ready(mind)
        if doc and res["why"] and _second(doc, records):  # seen on the published one
            import _diagnose_gather
            res["other"], why = _diagnose_gather.published()
            res["why"] = why and f"the published one could not be read: {why}"
        other = res["other"]
        evidence, known, searched, second = evidence_for(doc, records, mind, now, bool(heart_json),
                                                         notes, other)
        offers = _offers((doc, other), lane)
        cap = CAP  # for the whole compose, a pass done again included
        for again in (False, True):
            p = _Pass(mind, now, res["hold"], shift, evidence, known, searched, heart, lane,
                      res["wrote"], notes, cap=cap, writer=writer, offers=offers)
            p.reading["others"] = [inc.read(second, now)] if second else []
            if not isinstance(evidence.get("reasons_detail"), list):
                p.reading["problems"] = []  # said once, below, by its reasons
                if _reds(doc):
                    notes.append("this Heart gives its reasons no id, so none can be recorded")
            blocked = inc.unreadable_ids(records, problems)
            after, rows = p.work(records, blocked), p.rows
            cap = p.cap
            only = {r[inc.KEY] for r in _elsewhere(doc, after)} if other else set()
            if only:  # the second reading speaks for these alone
                q = _Pass(mind, now, res["hold"], shift, second, known, searched, heart, lane,
                          res["wrote"], notes, only, cap, writer, offers)
                q.reading["others"] = [inc.read(evidence, now)]
                theirs = {r[inc.KEY]: r for r in q.work(after, blocked)}
                cap = q.cap
                after = [theirs[r[inc.KEY]] if r[inc.KEY] in only else r for r in after]
                rows = q.rows + [r for r in rows if r["incident"] not in only]
                rows.sort(key=lambda r: (not r["listed"], not r["question"]))
            res.update(rows=rows, stale=p.reading["stale"])
            notes += [f"line {x['line']} of the record not read ({x['why']}); it is kept"
                      for x in problems]
            _outcome(records, after, (doc, other), now)
            was = {r[inc.KEY]: r for r in records}
            changed = [r[inc.KEY] for r in after if was.get(r[inc.KEY]) != r]
            if res["hold"] or not changed:
                break
            try:
                _save(mind, after, changed, records, res["wrote"], fetch=not again)
                break
            except inc.IncidentError as exc:
                if again:
                    notes.append(f"the record was NOT written, twice: {exc}")
                    break
                records, problems = inc.parse(mw._main_text(mind, inc.JSONL) or "")
                notes.append("the record changed on main meanwhile: read again, pass redone")
            except Exception as exc:  # noqa: BLE001 - the rows are still true
                notes.append(f"the record was NOT written: {exc}")
                break
    except Exception as exc:  # noqa: BLE001 - a brief is composed whatever happens here
        res["error"] = f"{type(exc).__name__}: {exc}"
    try:
        res["rows"] = res["rows"] + _unrecorded(res["doc"], res["rows"], heart)
    except Exception as exc:  # noqa: BLE001
        res["error"] = res["error"] or f"{type(exc).__name__}: {exc}"
    return res


def _count(rows: list[dict]) -> str:
    """How many of each kind of next step."""
    kinds = [r.get("kind") for r in rows]
    return ", ".join(f"{n} {words[n > 1]}" for k, words in KINDS.items() if (n := kinds.count(k)))


def _places(res: dict) -> str:
    """What each place read says, RED first: "**RED** on the published feed, 18 h old
    (stale); **GREEN** on the laptop"."""
    out, now = [], inc._time(res["at"])
    for doc in filter(None, (res["doc"], res["other"])):
        at = inc._time(doc.get("observed_at") or doc.get("ts"))
        age = (now - at).total_seconds() / 3600 if at and now else None
        old = ", of unknown age (stale)" if age is None else f", {age:.0f} h old (stale)" \
            if not 0 <= age <= _green.MAX_AGE_HOURS else ""
        said = "RED" if _reds(doc) else plain(doc.get("verdict") or "unknown", 20).upper()
        out.append(f"**{said}** on the {plain(_vantage(doc), 40)}{old}")
    return "; ".join(sorted(out, key=lambda t: not t.startswith("**RED")))


def section(res: dict) -> str:
    """The brief's `## Recovery`, which the door prints too. Every value is `plain`."""
    doc, rows = res["doc"], res["rows"]
    red = [r for r in rows if r["listed"]]
    if not doc:
        head = f"Heart was **not read** ({plain(res['why'])}). That is not a pass."
    else:
        head = f"Heart is {_places(res)}." + (
            f" {len(red)} cause{'s' * (len(red) > 1)}: {_count(red)}." if red else "")
    if len(rows) > len(red):
        rest = _count([r for r in rows if not r["listed"]])
        head += f" {len(rows) - len(red)} earlier incident(s) below{': ' * bool(rest)}{rest}."
    L = [HEADING, "", head]
    if doc:
        L += [f"Read {inc._stamp(doc.get('observed_at') or doc.get('ts')) or 'at no known time'} "
              f"from the {plain(_vantage(doc), 40)}"
              + (f", and {inc._stamp(res['other'].get('ts'))} from the "
                 f"{plain(_vantage(res['other']), 40)} for the incidents seen there"
                 if res["other"] else "")
              + (f" ({plain(res['why'])})" if res["why"] else "") + "."
              + (" It is STALE: it proves nothing is fixed, and no task or question comes from "
                 "it." if res["stale"] else "")]
    # The second reading is judged for the incidents seen there only.
    shown = {i for r in rows for i in r.get("reasons") or []}
    more = [plain(r["text"], 120) for r in _reds(res["other"]) if r.get("id") not in shown] \
        if res["other"] else []
    if more:
        L += [f"The {plain(_vantage(res['other']), 40)} also lists {len(more)} RED "
              f"reason{'s' * (len(more) > 1)} with no incident here: {'; '.join(more[:3])}"
              + (f"; {len(more) - 3} more" if len(more) > 3 else "") + "."]
    L += ["This is not a heart acknowledgement and changes no launch rule."]
    if res["error"]:
        L += ["", f"**The recovery pass failed** ({plain(res['error'])}). What Heart lists is "
                  "below."]
    for r in rows[:SHOWN]:
        what = plain(r["checks"][0]) + (f" and {len(r['checks']) - 1} more"
                                        if len(r["checks"]) > 1 else "")
        L += ["", f"- **{plain(r['incident'])}** ({plain(r['stage'])}{', new' * r['new']}): {what}"
              if r["incident"] else f"- **Not recorded**: {what}",
              f"  - Owner: {plain(r['owner'])}", "  - Next: " + plain(r["next"], STEP).replace(
                  "See its status above", "See its status in the Record line")]
        L += [f"  - Record: {plain(r['on record'], STEP)} (as of {res['at']})"] \
            if r.get("on record") else []
        L += [f"  - {name.capitalize()}: {plain(r[name], 300)}" for name in (
            "cause", "task", "question", "still open", "ready to close") if r.get(name)]
        L += [f"  - Run: {r['run']}"] if _RUN_URL.fullmatch(r.get("run") or "") else []
    if len(rows) > SHOWN:
        L += ["", f"{len(rows) - SHOWN} more, each with an owner and a next step: "
                  "`pyauto-brain batch recovery --json`."]
    L += [""] + [f"- Note: {plain(x, 400)}" for x in dict.fromkeys(res["notes"])]
    L += [f"Written, to commit with the record: {', '.join(map(plain, res['wrote']))}."]\
        if res["wrote"] else []
    L += [f"{'Nothing more' if res['wrote'] else 'Nothing'} written: {plain(res['hold'])}."] \
        if res["hold"] else [] if res["wrote"] else ["Nothing to write."]
    return "\n".join(L) + "\n"


def main(argv: list[str], default_mind: Path, hold_for) -> int:
    """`batch recovery`: 0 done, 1 something failed or was not read, 3 no Heart, 4 no Mind."""
    ap = argparse.ArgumentParser(prog="batch recovery", description=(
        "Give every Heart RED reason an owner and a next step. No brief, no shift issue, no "
        "launch. Writes only with --write, into a --mind that is a linked worktree."))
    ap.add_argument("--mind", type=Path, default=None)
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--heart-json", default="", metavar="FILE",
                    help="a saved Heart document, with its evidence if known; GitHub is not read")
    ap.add_argument("--at", default="", help="the time to judge it at (with --heart-json)")
    ap.add_argument("--json", action="store_true", dest="as_json")
    a = ap.parse_args(argv)
    a.mind_explicit = a.mind is not None
    mind = (a.mind or default_mind).resolve()
    if not mind.is_dir():
        print(f"batch recovery: no PyAutoMind at {mind}", file=sys.stderr)
        return 4
    now = inc._time(a.at) if a.at else _dt.datetime.now(_dt.timezone.utc)
    if now is None:
        ap.error("--at is not a time")
    res = run(mind, heart_json=a.heart_json, now=now, shift=f"{now.date()}-recovery",
              hold=hold_for(mind, a) if a.write else "a preview (no --write)")
    if a.as_json:
        print(json.dumps({k: v for k, v in res.items() if k not in ("doc", "other")}, indent=2))
    else:
        sys.stdout.write(section(res))
    return 3 if not res["doc"] else 1 if res["error"] or res["notes"] else 0
