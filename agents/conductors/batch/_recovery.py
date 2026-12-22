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


class _Pass:
    """What every incident of one pass is judged against."""

    def __init__(self, mind, now, hold, shift, evidence, known, searched, heart, lane=None,
                 wrote=None, notes=None, only=None, cap=CAP):
        self.mind, self.now, self.hold, self.shift = mind, now, hold, shift
        self.evidence, self.known, self.searched, self.heart = evidence, known, searched, heart
        self.lane_rows = (lane or {}).get("findings") or []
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

    def lane(self, rec: dict) -> tuple[list[str], str, str]:
        """(the keys the keep-Heart-green lane would file this RED under, the prompt
        that exists for one, what the lane did with it in this compose)."""
        docs = {p: t for p, t in self.docs.items() if not mwr.source_key_of(t).startswith(KEY)}
        keys, prompt, did = [], "", ""
        for r in rec["reasons"].values():
            c = _classify({**r, "key": r["id"].split(":")[0]})
            if c["cls"] != "fixable-dev" or not c.get("key"):
                continue
            f = _maintain.release_finding(c)
            if _maintain.human_only_reason(f):
                continue
            keys.append(f.key)
            prompt = prompt or mwr.known_cause(f.key, mwr.covering(docs)) or next(
                (p for p, t in docs.items() if mwr.key_marked(t, f.key)), "")
            did = did or next((x["outcome"] for x in self.lane_rows
                               if x.get("key") == c["key"] and x.get("outcome")), "")
        return keys, prompt, did

    def repairs(self, d: dict, keys: list[str]) -> tuple[list[dict], str]:
        """(the pull requests, the prompt) that own the repair."""
        pulls = {inc._name(p): p for p in self.known.get("pull_requests") or []}
        fixes, task = [], ""
        for r in d.get("repairs") or []:
            # One run can hold several incidents, so naming the run names none of them.
            if r["match"] != "known" or self.crowded and r["how"] == "names the failing run":
                continue
            if r["kind"] == "pull request" and r["author_role"] in TRUSTED and r["name"] in pulls:
                p = pulls[r["name"]]
                fixes.append({"repo": str(p["repo"]), "number": int(p["number"]),
                              "merged_at": inc._stamp(p.get("merged_at"))})
            elif r["kind"] == "task":  # a generated one is about its own key only
                made_for = mwr.source_key_of(self.docs.get(r["name"], ""))
                task = task or ("" if made_for and made_for not in keys else r["name"])
        return fixes, task

    def fixes(self, rec: dict, found: list[dict]) -> tuple[dict, bool]:
        """(`rec` with its repairs up to date, whether one is in hand). A repair is
        no longer in hand once a run that started after its merge fails."""
        pulls = {inc._name(x): x for x in self.known.get("pull_requests") or []}
        fixes = {inc._name(f): f for f in rec["fixes"]}
        for name, f in list(fixes.items()):
            if f.get("merged_at"):
                continue
            if name in pulls:
                fixes[name] = {**f, "merged_at": inc._stamp(pulls[name].get("merged_at"))}
            elif self.searched:  # neither open nor merged since the failing run began
                del fixes[name]
        fixes.update({inc._name(f): f for f in found})
        if list(fixes.values()) != rec["fixes"]:
            rec = inc.record_fixes(rec, list(fixes.values()), self.now, ", ".join(fixes))
        waiting = [n for n, f in fixes.items() if not f.get("merged_at")]
        last = max((max(e["last_failed"], e["doubted"]) for e in rec["failures"].values()
                    if e["state"] == "failing"), default="")
        if waiting:
            return _step(rec, "pr-open", self.now, f"{', '.join(waiting)} is open"), True
        if fixes and last <= max(f["merged_at"] for f in fixes.values()):
            return _step(rec, "awaiting-validation", self.now, f"{', '.join(fixes)} merged"), True
        if rec["stage"] in ("pr-open", "awaiting-validation"):
            rec = _step(rec, "diagnosing", self.now, f"a run started {last} still fails after "
                        f"{', '.join(fixes)} merged" if fixes else "its pull request is closed")
        return rec, False

    def file(self, wanted: list[tuple]) -> dict[str, str]:
        """File drafts, those with a question first: {incident: why none was filed}."""
        wanted = sorted(wanted, key=lambda w: not (w[1]["question"] or inc._undecided(w[0])))
        late = {rec[inc.KEY]: f"not filed: {CAP} per compose, next time if still RED"
                for rec, *_ in wanted[self.cap:]}
        wanted = wanted[:self.cap]
        self.cap -= len(wanted)
        if self.hold or not wanted:
            return {rec[inc.KEY]: "would be filed" for rec, *_ in wanted} | late
        before = set(self.docs)
        try:
            res = mwr.file_findings(
                [_finding(*w) for w in wanted],
                {"incident": {"ok": True, "source": "the recovery pass", "age_hours": 0.0}},
                self.mind, cap=CAP, state_path=None, now=inc._time(self.now), close=False,
                settled={})
        finally:  # what a fault left behind is written too
            self.docs = mwr.corpus(self.mind)[0]
            self.wrote[:] = inc._add(self.wrote, sorted(set(self.docs) - before))
        why = {r["key"]: r["reason"] for r in res["skipped"]}
        return late | {rec[inc.KEY]: f"not filed: {why[KEY + rec[inc.KEY]]}"
                       for rec, *_ in wanted if KEY + rec[inc.KEY] in why}

    def question(self, rec: dict, d: dict | None, task: str) -> tuple[dict, str, str]:
        """(`rec`, the question's line, its next step). One at a time for a failure,
        and another only when the last was settled and the failures changed since."""
        marks = tuple(f"{GATE}{i[3:]}-" for i in self.chain(rec))
        entries = [e for e in _questions.read(self.mind)
                   if e["fields"].get("gate", "").startswith(marks)]
        now, unrun = len(rec["failures"]), inc._undecided(rec)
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
        return rec, f"{ask} ({why})", "Answer the question below."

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
            if listed and rec["stage"] == "detected":
                rec = _step(rec, "diagnosing", self.now, "first-pass diagnosis: "
                            + (d["status"] if d else "could not run"))
            if d and "cause" in d["fields"] and rec["stage"] == "diagnosing":
                cause = d["fields"]["cause"]
                rec = _step(rec, "cause-known", self.now, "; ".join(d["proof"]) or d["cause"],
                            cause=cause) if d["stage"] == "cause-known" else inc.annotate(
                                rec, self.now, cause=cause)
            lane = self.lane(rec)
            fixes, task = self.repairs(d or {}, lane[0])
            rec, in_hand = self.fixes(rec, fixes)
            mine = self.own_task(rec)
            work = not (d and d["class"] in NO_TASK)
            x = {"d": d, "listed": listed, "in_hand": in_hand, "did": lane[2], "none": "none",
                 "theirs": task or ("" if mine else lane[1]),
                 "path": "" if not work else task or mine or lane[1]}
            if work and d and listed and not in_hand and not x["path"] and not rec["tasks"]:
                if not self.searched:
                    x["none"] = "none: whether a repair is under way could not be read"
                elif not self.reading["stale"]:
                    wanted.append((rec, d, lane[0]))
            plan.append((rec, x))
        refused, self.rows = self.file(wanted), []
        for rec, x in plan:
            rid = rec[inc.KEY]
            x["path"] = x["path"] or (self.own_task(rec) if rid not in refused else "")
            x["none"] = refused.get(rid, x["none"]) + (
                f" (the keep-Heart-green lane: {x['did']})" if x["did"] and not x["path"] else "")
            rec = inc.annotate(rec, self.now, tasks=inc._add(rec["tasks"], [x["path"]])
                               if x["path"] else [])
            x["question"] = x["ask"] = ""
            if not x["in_hand"] and (x["listed"] or inc._undecided(rec)):
                rec, x["question"], x["ask"] = self.question(rec, x["d"], x["path"])
            rec, x["still"] = self.close(rec, x["listed"])
            row = self.row(rec, x)
            self.records[rid] = inc.annotate(rec, self.now, owner=row["owner"])
            self.rows.append(row)
        self.rows.sort(key=lambda r: (not r["listed"], not r["question"]))
        return list(self.records.values())

    def row(self, rec: dict, x: dict) -> dict:
        """The words for one incident: who has it, what comes next, its task."""
        d, path, rows = x["d"], x["path"], list(rec["reasons"].values())
        wait = [inc._name(f) for f in rec["fixes"] if not f.get("merged_at")]
        first = d["first_action"] if d else "Read the failing run and find the cause."
        if d and d["first_action"].endswith(_diagnose.NO_RUN):
            first = _classify({**rows[0], "key": rows[0]["id"].split(":")[0]})["action"]
        owner = ", ".join(inc._name(f) for f in rec["fixes"]) if x["in_hand"] else \
            path and x["theirs"] or (d["owner"] if d and d["owner"] else next(
                (r["repo"] for r in rows if r["repo"]), "") or next(
                (m.group(1) for r in rows for u in r["urls"] if (m := _RUN_URL.match(u))),
                "") or self.heart)
        if rec["stage"] == "verified":
            step = f"None: {x['still']}."
        elif x["in_hand"]:
            step = (f"Review and merge {', '.join(wait)}; then" if wait else
                    "The fix is merged. Nothing re-runs by itself:") + \
                " a newer run must list the check as passed."
        elif not x["listed"]:
            step = x["ask"] or f"Heart does not list it now, but it is not closed: {x['still']}."
        elif path.startswith("active/"):
            step = f"{x['ask']} Its task is under way."
        elif path:
            step = f"{x['ask']} {'Then name' if x['ask'] else 'Name'} its task in a shift. {first}"
        else:
            step = f"{x['ask']} {first}"
        own, done = self.own_task(rec), rec["stage"] == "verified"
        mine = path == own != "" and path.startswith("draft/")  # no shift names it by itself
        gone = rec["tasks"][-1] if rec["tasks"] and not path else ""
        return {"incident": rec[inc.KEY], "stage": rec["stage"], "listed": x["listed"],
                "new": rec[inc.KEY] not in self.was, "reasons": sorted(r["id"] for r in rows),
                "checks": sorted({e["check"] for e in rec["failures"].values()}),
                "owner": plain(owner) or "Heart", "next": step.strip(),
                "task": path + (" (filed now)" if path in self.wrote else "") or (
                    f"{gone} is no longer in draft/ or active/" if gone else x["none"]),
                "question": x["question"], "run": d["run_url"] if d else "",
                "cause": f"{rec['cause']['text']} ({rec['cause']['status']})"
                if rec["cause"] else "not known",
                "ready to close": own if done else "", "draft": mine,
                "human": bool(x["ask"] or wait or not (path or x["in_hand"])),
                "hand": bool(x["in_hand"] or path and not mine)}


def _finding(rec: dict, d: dict, covers: list[str]):
    """The incident as the maintenance writer files it. Every text is `plain`. The
    keep-Heart-green lane files no second draft for a key in `covers`."""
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
                      d["run_url"]) else "", "covers": [k for k in covers if plain(k) == k],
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
            "incident": "", "checks": [str(r.get("text"))], "listed": True, "human": True,
            "draft": False, "hand": False, "question": "", "next": c["action"],
            "owner": "the laptop" if c["cls"] == "local-checkout" else c["repo"] or heart})
    return list(out.values())


def run(mind: Path, *, heart_json: str = "", now=None, hold: str = "", shift: str = "",
        probe: bool = True, lane: dict | None = None) -> dict:
    """The pass. Never raises. `hold`: why nothing may be written, or "". `lane`:
    what the keep-Heart-green lane did in this compose."""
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
        if doc and res["why"] and _elsewhere(doc, records):  # seen only on the published one
            import _diagnose_gather
            res["other"], why = _diagnose_gather.published()
            res["why"] = why and f"the published one could not be read: {why}"
        other = res["other"]
        evidence, known, searched, second = evidence_for(doc, records, mind, now, bool(heart_json),
                                                         notes, other)
        for again in (False, True):
            p = _Pass(mind, now, res["hold"], shift, evidence, known, searched, heart, lane,
                      res["wrote"], notes)
            if not isinstance(evidence.get("reasons_detail"), list):
                p.reading["problems"] = []  # said once, below, by its reasons
                if _reds(doc):
                    notes.append("this Heart gives its reasons no id, so none can be recorded")
            blocked = inc.unreadable_ids(records, problems)
            after, rows = p.work(records, blocked), p.rows
            only = {r[inc.KEY] for r in _elsewhere(doc, after)} if other else set()
            if only:  # the second reading speaks for these alone
                q = _Pass(mind, now, res["hold"], shift, second, known, searched, heart, lane,
                          res["wrote"], notes, only, p.cap)
                theirs = {r[inc.KEY]: r for r in q.work(after, blocked)}
                after = [theirs[r[inc.KEY]] if r[inc.KEY] in only else r for r in after]
                rows = q.rows + [r for r in rows if r["incident"] not in only]
                rows.sort(key=lambda r: (not r["listed"], not r["question"]))
            res.update(rows=rows, stale=p.reading["stale"])
            notes += [f"line {x['line']} of the record not read ({x['why']}); it is kept"
                      for x in problems]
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
    """What the RED causes wait for. A draft waits too: no shift names it by itself."""
    said = [f"{n} {one if n == 1 else many}" for key, one, many in (
        ("human", "needs your answer or action", "need your answer or action"),
        ("draft", "has a task, which you must name in a shift",
         "have a task, which you must name in a shift"),
        ("hand", "is in hand", "are in hand")) if (n := sum(r[key] for r in rows))]
    return "; ".join(said)


def section(res: dict) -> str:
    """The brief's `## Recovery`, which the door prints too. Every value is `plain`."""
    doc, rows = res["doc"], res["rows"]
    red = [r for r in rows if r["listed"]]
    if not doc:
        head = f"Heart was **not read** ({plain(res['why'])}). That is not a pass."
    elif red:
        head = (f"Heart is **RED** for {len(red)} cause{'s' * (len(red) > 1)}: "
                f"{_count(red)}.")
    else:
        head = f"Heart is **{plain(doc.get('verdict') or 'unknown', 20).upper()}**" + (
            "." if _reds(doc) else " and has no RED cause.")
    if len(rows) > len(red):
        head += f" {len(rows) - len(red)} earlier incident(s) below."
    L = [HEADING, "", head]
    if doc:
        L += [f"Read {inc._stamp(doc.get('observed_at') or doc.get('ts')) or 'at no known time'} "
              f"from the {plain(_vantage(doc), 40)}"
              + (f", and {inc._stamp(res['other'].get('ts'))} from the "
                 f"{plain(_vantage(res['other']), 40)} for the incidents seen only there"
                 if res["other"] else "")
              + (f" ({plain(res['why'])})" if res["why"] else "") + "."
              + (" It is STALE: it proves nothing is fixed, and no task or question comes from "
                 "it." if res["stale"] else "")]
    L += ["This is not a heart acknowledgement and changes no launch rule."]
    if res["error"]:
        L += ["", f"**The recovery pass failed** ({plain(res['error'])}). What Heart lists is "
                  "below."]
    for r in rows[:SHOWN]:
        what = plain(r["checks"][0]) + (f" and {len(r['checks']) - 1} more"
                                        if len(r["checks"]) > 1 else "")
        L += ["", f"- **{plain(r['incident'])}** ({plain(r['stage'])}{', new' * r['new']}): {what}"
              if r["incident"] else f"- **Not recorded**: {what}",
              f"  - Owner: {plain(r['owner'])}", f"  - Next: {plain(r['next'], 400)}"]
        L += [f"  - {name.capitalize()}: {plain(r[name], 300)}" for name in (
            "cause", "task", "question", "ready to close") if r.get(name)]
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
