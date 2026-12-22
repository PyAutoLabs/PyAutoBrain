"""The recovery pass: every RED reason gets an owner and a next step (PyAutoBrain#932).

`brief --new` runs it for every kind of brief, whatever the shares, and `batch
recovery` runs it alone. It reads Heart, collects the evidence behind each RED
(`_diagnose_gather`), matches it to the incident record (`_incidents`), diagnoses
it (`_diagnose`), and says for each incident who has it and what comes next.

It writes four things at most, and only where `hold` is empty: the incident row
and its page line, one Mind draft per incident (`_maintain_write.file_findings`),
and one questions-inbox entry per decision. It never dispatches, re-runs, pulls,
posts or releases. An incident, a question or this section is not a `heart-ack`,
and the launch check reads none of them. The watcher never calls `run`; its digest
reads the record from the local `origin/main` (`digest_lines`).

`run` never raises: a part that fails is said in the section, with the reasons it
still knows. What could not be read is never taken as a pass, and stops a second
task being filed for work that may already be under way.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import re
import sys
from pathlib import Path

import _green
import _incidents as inc

HEADING, DIGEST_HEADING = "## Recovery", "### Recovery"
KEY = "incident:"            # a draft's `Source-key:` is this and the incident id
GATE = "heart-incident-"     # an inbox entry's `gate:` is this, the id and the evidence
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

def read_heart(heart_json: str, now) -> tuple[list[dict], str]:
    """(Heart's documents, why there is none). One read when the local reading is
    fresh, and GREEN or with reason ids. Otherwise the published `board.json` too:
    it comes first, and an over-age local reading is dropped for it."""
    if heart_json:
        try:
            doc = json.loads(Path(heart_json).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            return [], f"{heart_json} unreadable ({exc})"
        return ([doc], "") if isinstance(doc, dict) else ([], f"{heart_json} is not a document")
    import _diagnose_gather
    hf = _green._hf()
    local, why = hf.local_readiness()
    age = hf.age_hours(local.get("feed_ts") or local.get("ts"), now) if local else None
    fresh = age is not None and age <= _green.MAX_AGE_HOURS
    if fresh and (local.get("verdict") == "green" or isinstance(local.get("reasons_detail"), list)):
        return [local], ""
    feed, unread = _diagnose_gather.published()
    if feed and (fresh or not local):
        return [d for d in (feed, local) if d], ""
    feed_age = hf.age_hours(feed.get("ts"), now) if feed else None
    if feed and feed_age is not None and (age is None or feed_age < age):
        return [feed], ""
    return ([local], "") if local else ([], f"{why}; {unread}")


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


def evidence_for(doc: dict, records: list[dict], mind: Path, now, saved: bool
                 ) -> tuple[dict, dict, bool, list[str]]:
    """(evidence, known repairs, was GitHub searched for them, notes). Also the runs
    that open incidents cite and Heart no longer does, so that a later pass is seen.
    A saved document is its own evidence, with what was known of repairs as `known`."""
    if saved:
        return doc, doc.get("known") or {}, "known" in doc, []
    red, asked = _reds(doc), {str(r.get("id")) for r in _reds(doc)}
    extra = [{"id": r["id"], "severity": "red", "text": r["text"], "repo": r["repo"],
              "key": r["id"].split(":")[0], "run_url": r["urls"][-1]}
             for rec in records if inc.is_open(rec) for r in rec["reasons"].values()
             if r["id"] not in asked and any(r["urls"])]
    if not isinstance(doc.get("reasons_detail"), list) or not extra and all(
            _classify(r)["cls"] == "local-checkout" for r in red):
        return doc, {}, False, []
    import _diagnose_gather
    import _sweep
    print("recovery: reading the evidence behind Heart's RED from GitHub "
          "(about 1 minute, 7 at most)", file=sys.stderr)
    try:
        evidence, known = _diagnose_gather.gather(
            {**doc, "reasons_detail": doc["reasons_detail"] + extra}, now,
            _sweep.config(_green.BRAIN / "config" / "policy.yaml"), mind=mind, records=records)
    except Exception as exc:  # noqa: BLE001 - the reasons still get an owner
        return doc, {}, False, [f"GitHub could not be read ({type(exc).__name__}: {exc})"]
    # A run only the record cites says what passed since, not what is RED now.
    now_red = {inc._run_id(r.get("run_url")) for r in red}
    evidence["reasons_detail"] = doc["reasons_detail"]
    evidence["failures"] = [f for f in evidence["failures"]
                            if now_red & {str(n) for n in f.get("seen_in_runs") or []}]
    unread = evidence.get("unread") or []
    notes = [f"{len(unread)} part(s) of the evidence could not be read, so nothing is closed: "
             + "; ".join(f"{u['part']} ({u['why']})" for u in unread[:3])] if unread else []
    return evidence, known, not SEARCHES & {u["part"] for u in unread}, notes


# --- the record on fresh main -------------------------------------------------------

def _load(mind: Path, hold: str) -> dict[str, str]:
    """{path: text} of the record. Where it may be written: `origin/main` as it is
    now, with the rows an earlier pass left uncommitted in this worktree."""
    import _mind_writer as mw
    paths = (inc.JSONL, inc.PAGE)
    tree = {p: (mind / p).read_text(encoding="utf-8", errors="replace")
            if (mind / p).is_file() else "" for p in paths}
    if hold:
        return tree
    mw.fetch(mind)
    main, head = ({p: mw._main_text(mind, p, ref) or "" for p in paths}
                  for ref in ("origin/main", "HEAD"))
    if main == head:
        return tree
    rows, old, new = ({r[inc.KEY]: r for r in inc.parse(t[inc.JSONL])[0]}
                      for t in (tree, head, main))
    mine = [r for k, r in rows.items() if r != old.get(k) and new.get(k) == old.get(k)]
    for op in inc.ops(mine, [r[inc.KEY] for r in mine], [], ""):
        main[op["path"]] = (
            mw.jsonl_upsert(main[op["path"]], op["key"], op["row"]) if op["path"] == inc.JSONL
            else mw.table_upsert(main[op["path"]], op["key"], op["row"], op["header"]))
    return main


def _apply(mind: Path, op: dict) -> str | None:
    import _mind_writer as mw
    lm = mw._ledger_merge(mind)
    errors = mw.validate_op(op, lm)
    if errors:
        raise mw.MindWriteError("; ".join(errors))
    return mw.apply_op(mind, op, lm)


def _save(mind: Path, records: list[dict], changed: list[str], base: list[dict]) -> list[str]:
    """Write the changed rows over the record as main has it now. Raises
    `IncidentError`, with nothing written, when main changed one of them."""
    now = _load(mind, "")
    ops = inc.ops(records, changed, base, now[inc.JSONL])
    for path, text in now.items() if ops else ():
        if text:
            (mind / path).parent.mkdir(parents=True, exist_ok=True)
            (mind / path).write_text(text, encoding="utf-8")
    for op in ops:
        _apply(mind, op)
    return sorted({op["path"] for op in ops})


# --- one incident --------------------------------------------------------------------

class _Pass:
    """What every incident of one pass is judged against."""

    def __init__(self, mind, now, hold, shift, evidence, known, searched, heart):
        import _maintain_write
        self.mind, self.now, self.hold, self.shift = mind, now, hold, shift
        self.evidence, self.known, self.searched, self.heart = evidence, known, searched, heart
        self.reading = inc.read(evidence, now)
        self.docs = _maintain_write.corpus(mind)[0]
        self.wrote: list[str] = []
        self.notes: list[str] = []
        self.crowded = False  # several incidents in one reading

    def lane(self, rec: dict) -> tuple[str, str]:
        """(key, prompt) when the keep-Heart-green lane files this RED itself."""
        import _maintain
        import _maintain_write as mwr
        for r in rec["reasons"].values():
            c = _classify({**r, "key": r["id"].split(":")[0]})
            if c["cls"] != "fixable-dev" or not c.get("key") or not c["file"]:
                continue
            f = _maintain.release_finding(c)
            if not _maintain.human_only_reason(f):
                return f.key, mwr.known_cause(f.key, mwr.covering(self.docs)) or next(
                    (p for p, t in self.docs.items() if mwr.key_marked(t, f.key)), "")
        return "", ""

    def own_task(self, rec: dict) -> str:
        import _maintain_write
        return next((p for p, t in self.docs.items()
                     if _maintain_write.key_marked(t, KEY + rec[inc.KEY])), "")

    def repairs(self, d: dict) -> tuple[list[dict], str, list[str]]:
        """(PRs that own the repair, the prompt that does, what else may be about it)."""
        pulls = {inc._name(p): p for p in self.known.get("pull_requests") or []}
        fixes, task, other = [], "", []
        for r in d.get("repairs") or []:
            if r["kind"] == "task" and KEY in self.docs.get(r["name"], ""):
                continue  # filed by this pass, for this incident or its neighbour
            # One run can hold several incidents, so naming the run names none of them.
            sure = r["match"] == "known" and not (self.crowded and r["how"] == "names the "
                                                  "failing run")
            if sure and r["kind"] == "pull request" and r["author_role"] in TRUSTED \
                    and r["name"] in pulls:
                p = pulls[r["name"]]
                fixes.append({"repo": str(p["repo"]), "number": int(p["number"]),
                              "merged_at": inc._stamp(p.get("merged_at"))})
            elif sure and r["kind"] == "task":
                task = task or r["name"]
            else:
                other.append(plain(r["name"], 100))
        return fixes, task, other


def _holder(rec: dict, heart: str) -> str:
    """The repository holding the failing check, when no diagnosis names an owner."""
    rows = list(rec["reasons"].values())
    return next((r["repo"] for r in rows if r["repo"]), "") or next(
        (m.group(1) for r in rows for u in r["urls"] if (m := _RUN_URL.match(u))), "") or heart


def _step(rec: dict, to: str, now, why: str, **fields) -> dict:
    """`move` where the stage table allows it, else `rec` as it is."""
    return inc.move(rec, to, now, why, **fields) if to in inc.STAGES[rec["stage"]] else rec


def _with_fixes(p: _Pass, rec: dict, found: list[dict]) -> tuple[dict, bool]:
    """(`rec` with its repairs up to date, whether one is in hand). A repair is no
    longer in hand once a run that started after its merge fails."""
    pulls = {inc._name(x): x for x in p.known.get("pull_requests") or []}
    fixes = {inc._name(f): f for f in rec["fixes"]}
    for name, f in list(fixes.items()):
        if f.get("merged_at"):
            continue
        if name in pulls:
            fixes[name] = {**f, "merged_at": inc._stamp(pulls[name].get("merged_at"))}
        elif p.searched:  # neither open nor merged since the failing run began
            del fixes[name]
    fixes.update({inc._name(f): f for f in found})
    if list(fixes.values()) != rec["fixes"]:
        rec = inc.record_fixes(rec, list(fixes.values()), p.now, ", ".join(fixes))
    waiting = [n for n, f in fixes.items() if not f.get("merged_at")]
    last = max((max(e["last_failed"], e["doubted"]) for e in rec["failures"].values()
                if e["state"] == "failing"), default="")
    if waiting:
        return _step(rec, "pr-open", p.now, f"{', '.join(waiting)} is open"), True
    if fixes and last <= max(f["merged_at"] for f in fixes.values()):
        return _step(rec, "awaiting-validation", p.now, f"{', '.join(fixes)} merged"), True
    if rec["stage"] in ("pr-open", "awaiting-validation"):
        rec = _step(rec, "diagnosing", p.now, f"a run started {last} still fails after "
                    f"{', '.join(fixes)} merged" if fixes else "its pull request is closed")
    return rec, False


def _finding(rec: dict, d: dict):
    """The incident as the maintenance writer files it. Every text is `plain`."""
    import _maintain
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
                      d["run_url"]) else "", "look_first": plain(d["owner"]),
                  "cause": f"{d['status']}: {plain(d['cause']) or 'not known'}",
                  "suspects": [f"{plain(s['suspect'], 80)}: {plain(s['why'], 120)}"
                               for s in d["suspects"][:5]],
                  "heart_reasons": sorted(plain(r["id"], 100) for r in rec["reasons"].values())})


def _file(p: _Pass, wanted: list[tuple[dict, dict]]) -> dict[str, str]:
    """File one draft per incident: {incident: why it was not filed, or ""}."""
    if p.hold or not wanted:
        return {rec[inc.KEY]: "would be filed" for rec, _ in wanted}
    import _maintain_write
    res = _maintain_write.file_findings(
        [_finding(rec, d) for rec, d in wanted],
        {"incident": {"ok": True, "source": "the recovery pass", "age_hours": 0.0}}, p.mind,
        cap=len(wanted), state_path=None, now=inc._time(p.now), close=False, settled={})
    p.wrote += [r["path"] for r in res["filed"]]
    for r in res["filed"]:
        p.docs[r["path"]] = (p.mind / r["path"]).read_text(encoding="utf-8")
    why = {r["key"]: r["reason"] for r in res["skipped"]}
    return {rec[inc.KEY]: f"not filed: {why[KEY + rec[inc.KEY]]}"
            for rec, _ in wanted if KEY + rec[inc.KEY] in why}


def _question(p: _Pass, rec: dict, d: dict | None, task: str) -> tuple[dict, str, str]:
    """(`rec`, the question's line, its next step). Asked once for one set of
    failures: again only when these change, whatever became of the first."""
    import _questions
    mark, unrun = f"{GATE}{rec[inc.KEY][3:]}-", inc._undecided(rec)
    entries = [e for e in _questions.read(p.mind) if e["fields"].get("gate", "").startswith(mark)]
    live = [e for e in entries if e["state"] in ("open", "deferred")]
    if d and d["question"]:
        more = f" and {len(d['checks']) - 1} more" if len(d["checks"]) > 1 else ""
        kind, ask = "intended", f"{d['checks'][0].rsplit('/', 1)[-1]}{more}: {d['question']}"
        options = ["Intended: the check follows", "Not intended: fix the library"]
    elif unrun:
        kind, options = "not-run", ["Restore the check", "Retire the incident"]
        ask = f"No newer run tests {unrun[0].split(': ')[0]}. Restore it, or retire the incident?"
    else:
        kind = ""
    gate = mark + inc._hash(kind, sorted(rec["failures"])) if kind else ""
    same = next((e for e in entries if e["fields"]["gate"] == gate), None)
    if same and same not in live:
        said = plain(same["fields"].get("answer") or same["fields"].get("dropped"), 120)
        rec = _step(rec, "diagnosing", p.now, f"{same['id']} {same['state']}") \
            if rec["stage"] == "awaiting-human" else rec
        return rec, f"{same['id']} {same['state']}: {said}", ""
    if kind and not same and not p.reading["stale"]:
        ask = plain((f"(Replaces {live[-1]['id']}.) " if live else "") + ask)
        if p.hold or not task:
            return rec, f"{ask} (" + ("would be asked)" if p.hold else
                                      "not asked: it needs a Mind task first)"), \
                "Answer the question below."
        try:
            _apply(p.mind, _questions.add_op({
                "task": task, "kind": _questions.RULING, "gate": gate, "ask": ask,
                "options": options, "shift": p.shift, "asked": p.now[:16] + "Z",
                "worker": "recovery pass"}))
        except Exception as exc:  # noqa: BLE001 - the incident is still recorded
            return rec, f"{ask} (not asked: {plain(exc, 120)})", "Answer the question below."
        p.wrote.append(_questions.FILE)
        live = [e for e in _questions.read(p.mind) if e["fields"].get("gate") == gate]
    if not live:
        return rec, "", ""
    e = live[-1]
    rec = _step(rec, "awaiting-human", p.now, f"asked as {e['id']}",
                question=f"{e['id']}: {plain(e['fields'].get('ask'))}")
    return rec, f"{e['id']}: {plain(e['fields'].get('ask'))}", f"Answer {e['id']} (`/questions`)."


def _close(p: _Pass, rec: dict, listed: bool) -> tuple[dict, str]:
    """(`rec`, why it stays open). Heart must not list it, and nothing may be unread."""
    rec = inc.record_passes(rec, (), p.now, p.reading)
    if listed:
        return rec, "Heart still lists it"
    if p.reading["stale"] or p.evidence.get("unread"):
        return rec, "the evidence is " + ("stale" if p.reading["stale"] else "incomplete")
    missing = inc.missing_evidence(rec, (), p.now, p.reading)
    if missing:
        return rec, missing[0]
    rec = _step(rec, "awaiting-validation", p.now, "Heart no longer lists it")
    runs = sorted({x["run"] for e in rec["failures"].values() for x in e["passes"].values()})
    why = f"passed in run {', '.join(runs)}" if runs else "gone from a newer full reading"
    return inc.move(rec, "verified", p.now, why, reading=p.reading), why


def _work(p: _Pass, records: list[dict], blocked: set) -> tuple[list[dict], list[dict]]:
    """(the record after this pass, one row per incident for the section)."""
    import _diagnose
    before = {r[inc.KEY] for r in records}
    seen = inc.observe(records, p.reading, blocked)
    p.notes += [f"{a['incident'] or 'in the reading'}: {plain(a['detail'])}"
                for a in seen["actions"] if a["action"] in ("refused", "unreadable")]
    try:
        found = {d["incident"]: d for d in _diagnose.diagnose(p.evidence, p.known, records)}
    except Exception as exc:  # noqa: BLE001 - an owner does not need a diagnosis
        found = {}
        p.notes.append(f"no diagnosis ({type(exc).__name__}: {plain(exc, 120)}): the owner is "
                       "the repository holding the failing check")
    recs = {r[inc.KEY]: r for r in seen["records"]}
    keys = {u["key"] for u in p.reading["failures"]}
    p.crowded = len(found) > 1
    plan = []
    for rec in [r for r in seen["records"] if inc.is_open(r)]:
        rid, d = rec[inc.KEY], found.get(rec[inc.KEY])
        listed = bool(keys & rec["failures"].keys()) or \
            inc._heart_says(rec, p.reading)[0] == "listed"
        fixes, task, other = p.repairs(d or {})
        if listed and rec["stage"] == "detected":
            rec = _step(rec, "diagnosing", p.now, "first-pass diagnosis: "
                        + (d["status"] if d else "could not run"))
        if d and d["stage"] == "cause-known":
            rec = _step(rec, "cause-known", p.now, "; ".join(d["proof"]) or d["cause"],
                        cause=d["fields"]["cause"]) if rec["stage"] == "diagnosing" else rec
        elif d and "cause" in d["fields"] and rec["stage"] == "diagnosing":
            rec = inc.annotate(rec, p.now, cause=d["fields"]["cause"])
        rec, in_hand = _with_fixes(p, rec, fixes)
        plan.append([rec, d, listed, in_hand, task, other, p.lane(rec)])
    wanted = [(rec, d) for rec, d, listed, in_hand, task, _, lane in plan
              if d and listed and not in_hand and not task and not lane[0] and p.searched
              and not rec["tasks"] and not p.own_task(rec) and d["class"] not in NO_TASK
              and not p.reading["stale"]]
    refused = _file(p, wanted)
    rows = []
    for rec, d, listed, in_hand, task, other, (lane, prompt) in plan:
        rid, mine = rec[inc.KEY], p.own_task(rec)
        path = task or prompt or mine
        guess = plain(d["owner"] if d else "") or _holder(rec, p.heart)
        if d and d["class"] in NO_TASK:
            lane = ""  # whatever the lane files, there is nothing to repair
        owner = (", ".join(inc._name(f) for f in rec["fixes"]) if in_hand else
                 task or (prompt or "the keep-Heart-green lane" if lane else guess))
        rec = inc.annotate(rec, p.now, owner=owner,
                           tasks=inc._add(rec["tasks"], [path]) if path else [])
        question = step = ""
        if not in_hand and not task and (listed or inc._undecided(rec)):
            rec, question, step = _question(p, rec, d, path)
        rec, still = _close(p, rec, listed)
        recs[rid] = rec
        done = rec["stage"] == "verified"
        first = plain(d["first_action"], 300) if d else "Read the failing run and find the cause."
        if done:
            step = f"None: {still}."
        elif in_hand:
            wait = [inc._name(f) for f in rec["fixes"] if not f.get("merged_at")]
            step = (f"Review and merge {', '.join(wait)}; then" if wait else
                    "The fix is merged. Nothing re-runs by itself:") + \
                " a newer run must list the check as passed."
        elif not listed:
            step = step or ("Heart no longer lists it, but it is not closed: "
                            if inc._heart_says(rec, p.reading)[0] == "clear" else
                            f"{inc.summary(rec)['next']}. This reading does not judge it: "
                            ) + f"{plain(still, 300)}."
        elif path:
            step = f"{step} " * bool(step) + (
                "Its task is under way." if path.startswith("active/") else
                f"{'Then start' if step else 'Start'} its task. {first}")
        else:
            step = f"{step} {first}".strip()
        gone = "" if path or not rec["tasks"] else (
            f"`{rec['tasks'][-1]}` is no longer in draft/ or active/, and Heart still lists it"
            if listed else "")
        rows.append({
            "incident": rid, "new": rid not in before, "stage": rec["stage"], "listed": listed,
            "checks": [plain(c, 160) for c in sorted(
                {e["check"] for e in rec["failures"].values()})],
            "reasons": sorted(r["id"] for r in rec["reasons"].values()),
            "owner": owner, "look": guess if owner != guess and not in_hand else "",
            "next": step, "question": question,
            "cause": f"{plain(rec['cause']['text'])} ({rec['cause']['status']})"
            if rec["cause"] else "not known",
            "task": f"`{path}`" + (" (filed now)" if path in p.wrote else "") if path
            else gone or refused.get(rid) or (
                f"the lane files it, key `{plain(lane)}`" if lane else
                "none: whether a repair is under way could not be read" if listed and d
                and not in_hand and not p.searched and d["class"] not in NO_TASK else "none"),
            "other": other[:3],
            "run": d["run_url"] if d and _RUN_URL.fullmatch(d["run_url"]) else ""})
    return list(recs.values()), sorted(rows, key=lambda r: not r["listed"])


# --- the pass ------------------------------------------------------------------------

def _loose(docs: list[dict], covered: set, records, heart: str) -> list[dict]:
    """A row for each RED reason that no open incident covers."""
    rows = []
    for doc in docs:
        for r in _reds(doc):
            text = str(r.get("text") or "")
            if text in covered:
                continue
            covered.add(text)
            c = _classify(r)
            ended = next((x for x in records if x["stage"] in ("verified", "retired") and any(
                y["id"] == r.get("id") for y in x["reasons"].values())), None)
            owner = "the laptop" if c["cls"] == "local-checkout" else \
                heart if ended else c["repo"] or heart
            step = (f"{ended[inc.KEY]} is {ended['stage']}, and Heart still cites older "
                    "evidence. Refresh Heart's reading." if ended else c["action"])
            rows.append({"reason": plain(text), "owner": plain(owner) or "Heart",
                         "next": plain(step, 300)})
    return rows


def run(mind: Path, *, heart_json: str = "", now=None, hold: str = "", shift: str = "",
        probe: bool = True) -> dict:
    """The pass. Never raises. `hold`: why nothing may be written, or ""."""
    now = inc._stamp(now or _dt.datetime.now(_dt.timezone.utc))
    res = {"at": now, "docs": [], "why": "", "hold": hold, "rows": [], "loose": [], "notes": [],
           "wrote": [], "error": "", "stale": False}
    records, heart, mind = [], "Heart", Path(mind)
    try:
        heart = _green._hf().heart_board_repo() or heart
        res["docs"], res["why"] = read_heart(heart_json, inc._time(now)) if probe or heart_json \
            else ([], "the Heart read is switched off")
        if not res["docs"]:
            hold = res["hold"] = hold or "Heart was not read"
        try:
            text = _load(mind, "local")  # with nothing RED and nothing open, no fetch either
            if not hold and (any(map(_reds, res["docs"])) or any(
                    map(inc.is_open, inc.parse(text[inc.JSONL])[0]))):
                text = _load(mind, "")
        except Exception as exc:  # noqa: BLE001 - then nothing may be written over it
            hold = res["hold"] = f"the record on main could not be read ({plain(exc, 160)})"
        records, problems = inc.parse(text[inc.JSONL])
        doc = res["docs"][0] if res["docs"] else {}
        evidence, known, searched, notes = evidence_for(doc, records, mind, now, bool(
            heart_json)) if doc else ({}, {}, False, [])
        for last in (False, True):
            p = _Pass(mind, now, hold, shift, evidence, known, searched, heart)
            if not isinstance(evidence.get("reasons_detail"), list):
                p.reading["problems"] = []  # said once, below, by its reasons
            after, rows = _work(p, records, inc.unreadable_ids(records, problems))
            res["wrote"] = inc._add(res["wrote"], p.wrote)
            res.update(rows=rows, stale=p.reading["stale"], notes=notes + p.notes + [
                f"line {x['line']} of the record not read ({x['why']}); it is kept"
                for x in problems])
            was = {r[inc.KEY]: r for r in records}
            changed = [r[inc.KEY] for r in after if was.get(r[inc.KEY]) != r]
            if hold or not changed:
                break
            try:
                res["wrote"] = inc._add(res["wrote"], _save(mind, after, changed, records))
                break
            except inc.IncidentError as exc:
                if last:
                    res["notes"].append(f"the record was NOT written, twice: {plain(exc)}")
                    break
                records, problems = inc.parse(_load(mind, hold)[inc.JSONL])
                notes = [*notes, "the record changed on main meanwhile: read again, pass redone"]
        records = after
    except Exception as exc:  # noqa: BLE001 - a brief is composed whatever happens here
        res["error"] = f"{type(exc).__name__}: {plain(exc)}"
    try:
        ids = {x for r in res["rows"] if r["listed"] for x in r["reasons"]}
        covered = {str(r.get("text")) for d in res["docs"][:1] for r in _reds(d)
                   if r.get("id") in ids}
        res["loose"] = _loose(res["docs"], covered, records, heart)
    except Exception as exc:  # noqa: BLE001
        res["error"] = res["error"] or f"{type(exc).__name__}: {plain(exc)}"
    return res


def section(res: dict) -> str:
    """The brief's `## Recovery`, which the door prints too."""
    heads = []
    for doc in res["docs"]:
        heads.append(f"**{plain(doc.get('verdict') or 'no verdict', 20).upper()}** on the "
                     f"{plain(inc._vantage(doc) or 'published feed', 40)}, read "
                     f"{inc._stamp(doc.get('observed_at') or doc.get('ts')) or 'at no known time'}")
    n = sum(r["listed"] for r in res["rows"])
    L = [HEADING, "", "Heart: " + ("; ".join(heads) or f"**not read** ({plain(res['why'])}). That "
                                   "is not a pass") + (". STALE: it proves nothing is fixed, and "
                                                       "no task or question comes from it"
                                                       if res["stale"] and heads else "") + ".",
         f"{n} incident(s) behind a RED now, {len(res['rows']) - n} other open or just closed, "
         f"{len(res['loose'])} RED reason(s) with no incident. This section is not a heart "
         "acknowledgement and changes no launch rule."]
    if res["error"]:
        L += ["", f"**The recovery pass failed** ({res['error']}). The brief is composed without "
                  "it; what Heart lists is below."]
    for r in res["rows"]:
        more = f" and {len(r['checks']) - 1} more" if len(r["checks"]) > 1 else ""
        L += ["", f"- **{r['incident']}** ({r['stage']}{', new' if r['new'] else ''}): "
                  f"{r['checks'][0]}{more}",
              f"  - Owner: {r['owner']}" + (f" (look first in {r['look']})" if r["look"] else ""),
              f"  - Next: {r['next']}", f"  - Cause: {r['cause']}", f"  - Task: {r['task']}"]
        L += [f"  - Question: {r['question']}"] if r["question"] else []
        L += [f"  - May be related: {', '.join(r['other'])}"] if r["other"] else []
        L += [f"  - Run: {r['run']}"] if r["run"] else []
    for r in res["loose"]:
        L += ["", f"- **No incident**: {r['reason']}", f"  - Owner: {r['owner']}",
              f"  - Next: {r['next']}"]
    L += [""] + [f"- Note: {plain(x, 400)}" for x in dict.fromkeys(res["notes"])]
    L += [f"Written, to commit with the record: {', '.join(res['wrote'])}." if res["wrote"] else
          f"Nothing written: {res['hold']}." if res["hold"] else "Nothing to write."]
    return "\n".join(L) + "\n"


_ROW = re.compile(r"^- \*\*(?:(hi-[\w-]+)\*\* \(([\w-]+)|No incident\*\*: (.*)).*\n"
                  r"  - Owner: (.*)\n  - Next: (.*)$", re.M)


def digest_lines(record: str, mind) -> list[str]:
    """The digest's `### Recovery`: each row of the brief's section, and where its
    incident stands now. [] when the brief has none. A local read, no network."""
    body = record.partition(f"\n{HEADING}\n")[2].split("\n## ", 1)[0]
    rows = _ROW.findall(body)
    if not rows:
        return []
    now, unread = {}, " (the record could not be read: as it was at launch)"
    try:
        import _mind_writer
        text = _mind_writer._main_text(Path(mind), inc.JSONL) if mind else None
        now = {r[inc.KEY]: r for r in inc.parse(text or "")[0]}
    except Exception:  # noqa: BLE001 - never break the digest
        pass
    out = []
    for rid, stage, reason, owner, step in rows:
        if not rid:
            out.append(f"- No incident: {reason}. Owner: {owner}. Next: {step}")
            continue
        rec = now.get(rid)
        if rec and rec["stage"] != stage:
            said = inc.summary(rec)
            owner, step = plain(said["owner"]), plain(said["next"], 300)
        out.append(f"- {rid}: {rec['stage'] if rec else stage + unread}. Owner: {owner}. "
                   f"Next: {step}")
    return [DIGEST_HEADING, "", *out, ""]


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
        print(json.dumps({k: v for k, v in res.items() if k != "docs"}, indent=2))
    else:
        sys.stdout.write(section(res))
    return 3 if not res["docs"] else 1 if res["error"] or res["notes"] else 0
