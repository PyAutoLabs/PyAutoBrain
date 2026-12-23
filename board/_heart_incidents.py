"""Heart incidents on the Homeostasis page (PyAutoBrain#933).

Answers, in this order: why is Heart RED, is somebody dealing with it, what has been
done, is anything waiting for the human, and what would show it is over. It joins the
Mind's incident record (`batches/incidents/incidents.jsonl`, written by the recovery
pass) to Heart's published `board.json`, which the board has already read. It reads
nothing else, diagnoses nothing and starts nothing. The rules:

- the verdict is Heart's, shown with its time. Nothing here is inferred from it, or
  the other way round: GREEN with an open incident and RED with none are both said;
- what is missing, stale or unreadable is "unknown", never healthy and never zero;
- a RED reason is unowned when no open incident has it. One whose incident is about
  an older run is said to be unread, because the same sentence can hide another failure;
- `What this blocks` is Heart's development-ship rule (`AUTONOMY.md`, leg 4);
- every text from the record or the feed goes through `_Read.text`, is escaped when
  drawn, and may link to https://github.com/ only.

`collect` returns plain data, which is also `heart_incidents` in `activity.json`.
"""

from __future__ import annotations

import html
import re
from datetime import datetime, timedelta
from pathlib import Path

import _homeostasis_activity as page

STALE_H = 6            # Heart's own age limit for a reading (`_green.MAX_AGE_HOURS`)
SHOWN = 5              # lines under one question; the timeline page has every incident
PAGE = "incidents.html"
VERDICTS = ("red", "yellow", "stale", "green")
RECOVER = "/shift --recovery"
#: Heart's keys for the main CI that its verdict judges (its `DEV_ENFORCED_KEYS`).
MAIN_CI = ("lib_ci", "ws_ci")
QUESTIONS = ("Why is Heart RED?", "Is somebody dealing with it?", "What has been done?",
             "Is anything waiting for me?", "What would show it is over?")
STAGES = {
    "detected": "found, not looked at yet", "diagnosing": "no confirmed cause yet",
    "cause-known": "cause known, no repair yet", "awaiting-human": "waiting for your answer",
    "repairing": "repair started", "pr-open": "repair waiting to be merged",
    "awaiting-validation": "repair merged, not confirmed by a run yet", "blocked": "blocked",
    "verified": "over, confirmed", "retired": "ended by a person, not a recovery"}
#: The other events of the record's history, in words.
EVENTS = {
    "refined": "The failure behind it is known now", "joined": "Another check failed the same way",
    "listed": "Heart listed the same reason, without saying which failure",
    "returned": "It came back after it was over", "doubted": "Newer evidence against it",
    "not judged": "Heart could not judge it", "split": "Split into two incidents",
    "coverage": "A newer run no longer lists some of its checks, which is not a pass",
    "not confirmed": "A run passed without running its check", "escalated": "Marked as urgent"}
UNIT_TESTS = ("That cannot be confirmed until library CI publishes which tests passed, so it "
              "stays open until then.")


def _url(value) -> str:
    """`value` if it is a plain address on GitHub, else ""."""
    value = str(value or "")
    return value if re.fullmatch(r"https://github\.com/[\w.-]+/[\w.-]+/[\w./#-]{1,300}", value) \
        and ".." not in value else ""


def _span(hours: float) -> str:
    return f"{hours * 60:.0f} min" if hours < 1 else f"{hours:.0f} h" if hours < 48 \
        else f"{hours / 24:.0f} days"


def _took(start: str, end, exact: bool) -> str:
    a, b = page._time(start), page._time(end) if isinstance(end, str) else end
    if not a or not b or b < a:
        return "an unknown time"
    span = _span((b - a).total_seconds() / 3600)
    return f"{span} (measured)" if exact else f"about {span} (approximate)"


def _when(stamp) -> str:
    return page._when(page._time(stamp))


class _Read:
    """The two inputs of one render, and what is made of them."""

    def __init__(self, mind: Path, heart, now: datetime, org: str):
        page._brief()  # puts the batch conductor's folder on the path
        import _incidents
        import _recovery
        self.inc, self.rcv = _incidents, _recovery
        self.mind, self.now, self.org = Path(mind), now, org
        self.doc = heart if isinstance(heart, dict) else {}
        self.records, self.record = self.read_record()
        self.active = _recovery.mwr.active_text(self.mind)

    def text(self, value, limit: int = 200) -> str:
        """Untrusted text as one plain line: no link, mark, tag or local path."""
        return self.rcv.plain(page._public(str(value or "")), limit)

    def read_record(self) -> tuple[list[dict], dict]:
        """(the rows, {"status": read | none | partial | unknown, "why"})."""
        path = self.mind / self.inc.JSONL
        if not (self.mind / "batches").is_dir():
            return [], {"status": "unknown", "why": "PyAutoMind was not there to read"}
        if not path.exists():
            return [], {"status": "none", "why": "no incident has been recorded yet"}
        try:
            rows, bad = self.inc.parse(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            return [], {"status": "unknown", "why": f"the incident record: {type(exc).__name__}"}
        if bad:
            many = "1 row" if len(bad) == 1 else f"{len(bad)} rows"
            return rows, {"status": "partial" if rows else "unknown",
                          "why": f"{many} of the incident record could not be read"}
        return rows, {"status": "read" if rows else "none",
                      "why": "" if rows else "no incident has been recorded yet"}

    # --- Heart ----------------------------------------------------------------------

    def heart(self) -> dict:
        verdict, at = str(self.doc.get("verdict") or "").lower(), page._time(self.doc.get("ts"))
        out = {"status": "read", "verdict": verdict, "at": page._iso(at), "why": "",
               "since": None, "since_exact": False}
        if verdict not in VERDICTS or not at:
            why = "it gives no verdict" if at else "it has no time" if self.doc else \
                "its published board could not be read"
            return dict(out, status="unknown", verdict="", why=why)
        if not timedelta(minutes=-5) <= self.now - at <= timedelta(hours=STALE_H):
            out.update(status="stale", why=f"it was read {_when(self.doc['ts'])}, more than "
                       f"{STALE_H} h from when this page was built")
        rows = self.rcv._reds(self.doc)
        seen = [(page._time(r.get("first_seen")), r.get("first_seen_exact") is True) for r in rows]
        if any(t for t, _ in seen):
            start, exact = min(x for x in seen if x[0])
            out.update(since=page._iso(start), since_exact=exact and all(t for t, _ in seen))
        return out

    def reasons(self, incidents: list[dict]) -> list[dict]:
        """Heart's RED reasons, each with the open incidents that have it."""
        out = []
        for r in self.rcv._reds(self.doc):
            rid, run = str(r.get("id") or ""), _url(r.get("run_url"))
            has = [i for i in incidents if rid and rid in i["reasons"]]
            live = [i for i in has if i["open"]]
            # The same words over a newer run can be another failure.
            same = [i for i in live if not run or run in i["runs"] or not i["runs"]]
            done = next((i for i in has if not i["open"] and run and run in i["runs"]), None)
            rule = self.rcv._classify(r)
            out.append({
                "id": self.text(rid), "text": self.text(r.get("text")), "run": run,
                "repo": self.text(r.get("repo") or rule["repo"], 60),
                "main_ci": r.get("key") in MAIN_CI or not r.get("key")
                and rule["rule"].startswith("ci-red"),
                "laptop": rule["cls"] == "local-checkout",
                "owner": "owned" if same else "unread run" if live else "unowned"
                if self.record["status"] in ("read", "none") else "unknown",
                "incidents": [i["id"] for i in same or live], "closed": done and done["title"]})
        return out

    def impact(self, heart: dict, reasons: list[dict]) -> dict:
        """What Heart's development-ship rule makes of this reading."""
        red = sorted({r["repo"] for r in reasons if r["main_ci"] and r["repo"]})
        ids = self.doc.get("unobserved")
        unjudged = sorted({self.text(str(i).partition(":")[2], 80) or "some repositories"
                           for i in ids if str(i).split(":")[0] in MAIN_CI}) \
            if isinstance(ids, list) else ["the rest"]
        if heart["status"] != "read":
            words = "Unknown: Heart's reading is missing or out of date."
        elif red:
            names = page._join(red)
            words = (f"CI on main is RED in {names}. That blocks shipping a change to "
                     f"{names}, or to a repository that {'it depends' if len(red) == 1 else 'they depend'} "
                     "on. Other repositories are not blocked by this.")
        elif reasons:
            words = ("No library or workspace has RED CI on its own main, so no repository is "
                     "blocked from shipping by this. A release needs Heart GREEN.")
        else:
            words = ""
        if words and unjudged and heart["status"] == "read":
            words += f" Heart's reading does not cover the main CI of {page._join(unjudged[:3])}" + (
                f" and {len(unjudged) - 3} more" if len(unjudged) > 3 else "") + "."
        return {"red_main_ci": red, "unknown_main_ci": unjudged, "words": words}

    # --- one incident -----------------------------------------------------------------

    def title(self, rec: dict) -> str:
        rows = [e for e in rec["failures"].values() if e["state"] == "failing"] \
            or list(rec["failures"].values())
        first = min(rows, key=lambda e: e["check"])
        reason = rec["reasons"].get(first["check"])
        if reason:
            name = reason["text"]
        else:
            where, _, what = first["check"].partition(":")
            name = f"{re.split(r'/|::', what)[-1] or what} in {where}"
        more = len({e["check"] for e in rows}) - 1
        return self.text(name, 90) + (f" and {more} more" if more else "")

    def incident(self, rec: dict) -> dict:
        inc, seen = self.inc, rec.get("first_seen") if isinstance(rec.get("first_seen"), dict) else {}
        start = min(filter(None, (inc._stamp(seen.get("at")), rec["opened_at"])))
        exact = seen.get("exact") is True and start == inc._stamp(seen.get("at"))
        open_, proof = inc.is_open(rec), self.rcv.validation(rec)
        fixes = [{"name": self.text(f["name"], 80), "merged_at": f["merged_at"] or None,
                  "commit": self.text(f["commit"], 10), "url": self.pull(f["name"])}
                 for f in proof["fixes"]]
        tasks = [{"path": self.text(t), "url": self.task(t),
                  "started": self.rcv.mwr.started(str(t), self.active)}
                 for t in rec["tasks"] if isinstance(t, str)]
        notes = [h for h in rec["history"] if h["event"] == "still open"]
        ended = next((h for h in rec["history"] if h["event"] == "recovered"), {})
        out = {
            "id": self.text(rec[inc.KEY], 60), "title": self.title(rec), "open": open_,
            "stage": rec["stage"], "owner": self.text(rec["owner"], 80),
            "repos": [self.text(r, 60) for r in rec["repos"]],
            "laptop_only": rec["vantages"] == [inc.LAPTOP],
            "reasons": sorted({r["id"] for r in rec["reasons"].values()}),
            "runs": list(dict.fromkeys(u for r in rec["reasons"].values()
                                       for x in r["urls"] if (u := _url(x)))),
            "started": start, "resolved_at": rec["resolved_at"] or None,
            "last_observed": rec["last_observed"], "duration_measured": exact,
            "duration": _took(start, rec["resolved_at"] or self.now, exact)
            if open_ or rec["resolved_at"] else None,
            "cause": self.text((rec["cause"] or {}).get("text")),
            "cause_status": self.text((rec["cause"] or {}).get("status"), 20),
            "fixes": fixes, "tasks": tasks, "question": self.text(rec["question"], 300),
            "blocked_on": self.text(rec["blocked_on"]),
            "check_not_run": [self.text(x) for x in inc._undecided(rec)],
            "over_when": self.text(proof["words"], 500), "who_can_start": self.text(proof["who"]),
            "commands": [str(page._public(c)) for c in proof["commands"]],
            "unit_tests": proof["unit_tests"],
            "still_open_because": self.text(notes[-1].get("why")) if notes
            and rec["stage"] == "awaiting-validation" else "",
            "recovered_with": [self.text(x, 60) for x in inc._strings(ended.get("recovered_with"))],
            "still_red_then": [self.text(x) for x in inc._strings(ended.get("still_red"))]
            if ended else None,
            "timeline": self.timeline(rec)}
        return dict(out, **self.words(out))

    def pull(self, name: str) -> str:
        repo, _, number = str(name).partition("#")
        return _url(f"https://github.com/{repo if '/' in repo else f'{self.org}/{repo}'}/pull/{number}")

    def task(self, path) -> str:
        ok = re.fullmatch(r"(?:draft|active|complete)/[\w./-]+\.md", str(path)) \
            and ".." not in str(path) and (self.mind / str(path)).is_file()
        return _url(f"https://github.com/{self.org}/PyAutoMind/blob/main/{path}") if ok else ""

    def words(self, i: dict) -> dict:
        """The answers about one open incident: who, what was done, what waits."""
        merged = [f["name"] for f in i["fixes"] if f["merged_at"]]
        waiting = [f["name"] for f in i["fixes"] if not f["merged_at"]]
        begun = any(t["started"] for t in i["tasks"])
        # The recovery pass's own drafts are run only when a person names them.
        own = any("/maint_incident_" in t["path"] for t in i["tasks"])
        checked = f"when last checked, {_when(i['last_observed'])}"
        if waiting:
            who = f"Yes. The repair {page._join(waiting)} was open {checked}."
        elif merged:
            who = (f"The repair {page._join(merged)} is merged. It needs a run to confirm it, "
                   "and nobody has to write code for it.")
        elif i["stage"] == "blocked":
            who = f"It is blocked: {i['blocked_on']}."
        elif begun:
            who = "Yes. Its task has been started."
        elif re.search(r"#\d+$", i["owner"]):
            who = f"Yes. {i['owner']} has it."
        else:
            home = f" It belongs to {i['owner']}." if i["owner"] not in ("", self.inc.OWNER) \
                and not i["owner"].endswith(".md") else ""
            who = f"Not yet.{home} " + ("A task is filed, and nobody has started it." if i["tasks"]
                                        else "No task or repair is on record.")
        done = [f"Its cause is {i['cause_status']}: {i['cause']}." if i["cause"]
                else "The failure is recorded, and no cause is confirmed."]
        done += ["A task is filed."] if i["tasks"] else []
        done += [f"{f['name']} merged {_when(f['merged_at'])}." for f in i["fixes"] if f["merged_at"]]
        needs = [f"Answer {i['question']} Use /questions." if i["question"] else "",
                 f"Review and merge {page._join(waiting)}." if waiting else "",
                 "A newer run does not run " + i["check_not_run"][0].split(": ")[0]
                 + ". Restore that check, or retire the incident." if i["check_not_run"] else "",
                 "Unblock it." if i["stage"] == "blocked" else "",
                 "Name its task in a shift: no shift takes it by itself."
                 if own and not begun and not i["fixes"] else "",
                 "Start the run below, unless one is under way."
                 if i["commands"] and i["stage"] == "awaiting-validation" else ""]
        return {"who": who, "done": " ".join(done), "waits": " ".join(filter(None, needs))}

    def timeline(self, rec: dict) -> list[dict]:
        """The record's own history in words, oldest first. Readings that only saw it
        again are one line."""
        out, seen = [], None
        for h in rec["history"]:
            words = self.event(h)
            if h["event"] == "observed":
                if seen:
                    seen["times"] += 1
                    seen["text"] = f"Heart listed it {seen['times']} times, last {_when(h['at'])}"
                    continue
                seen = {"at": h["at"], "text": words, "times": 1}
            else:
                seen = None
            out.append(seen or {"at": h["at"], "text": words})
        return [{"at": x["at"], "text": x["text"]} for x in out]

    def event(self, h: dict) -> str:
        kind = h["event"]
        why = self.text(h.get("why") or "; ".join(map(str, h["checks"].values())) if isinstance(
            h.get("checks"), dict) else h.get("why"), 300)
        names = [self.inc._name(f) for f in h.get("fixes") or [] if isinstance(f, dict)]
        many = len(self.inc._strings(h.get("failures") or h.get("checks")))
        if kind == "opened":
            return f"Recorded from the {self.text(h.get('vantage'), 40)}, {many} failing"
        if kind == "observed":
            return f"Heart listed it, on the {self.text(h.get('vantage'), 40)}"
        if kind == "stage":
            return f"{STAGES.get(str(h.get('now')), 'At an unknown stage').capitalize()} ({why})"
        if kind == "fixes":
            return "Repair: " + self.text(page._join(names)) if names else "No repair is open"
        if kind == "noted":
            said = [f"{k}: " + self.text(v.get("text") if isinstance(v, dict) else
                                         page._join(list(map(str, v))) if isinstance(v, list) else v)
                    for k, v in h.items() if k in ("owner", "tasks", "issues", "cause")]
            return "Noted " + "; ".join(said)
        if kind == "passed":
            left = len(self.inc._strings(h.get("still_failing")))
            return f"{many} passed in a newer run, {left} still to pass"
        if kind == "still open":
            return f"Still open: {why}"
        if kind == "recovered":
            red = self.inc._strings(h.get("still_red"))
            also = len(self.inc._strings(h.get("recovered_with")))
            return (f"Over. {also or 'No'} other incident(s) ended with it. Heart then said "
                    f"{(self.text(h.get('heart'), 20) or 'nothing').upper()} and listed "
                    + (f"as RED: {self.text('; '.join(red), 300)}" if red else "nothing else as RED"))
        return (EVENTS.get(kind) or self.text(kind, 40).capitalize()) + (f": {why}" if why else "")


# --- the answers ------------------------------------------------------------------------

def _line(lead: str, text: str, *urls: str, code=()) -> dict:
    links = [{"label": "Failing run" if "/actions/" in u else "Pull request" if "/pull/" in u
              else "Task", "url": u} for u in dict.fromkeys(urls) if u]
    return {"lead": lead, "text": text, "links": links, "commands": list(code)}


def _why_red(heart: dict, reasons: list, live: list) -> list[dict]:
    out, names = [], {i["id"]: i for i in live}
    if heart["status"] == "unknown":
        out.append(_line("", f"Unknown: {heart['why']}."))
    elif heart["verdict"] != "red":
        out.append(_line("", f"It is not: Heart {'last said' if heart['status'] == 'stale' else 'says'} "
                             f"{heart['verdict'].upper()}. What is listed here is open because no "
                             "run has shown that it is over."))
    elif not reasons:
        out.append(_line("", "Heart gives no reason."))
    elif heart["status"] == "stale":
        out.append(_line("", "These are from its last reading, which is out of date."))
    for r in reasons:
        held = [names[i] for i in r["incidents"]]
        if r["owner"] == "owned":
            text = " ".join(f"{i['title']}. " + (
                f"Cause ({i['cause_status']}): {i['cause']}." if i["cause"] else "Cause not known yet.")
                for i in held)
            text = text if held[0]["title"] != r["text"] else text.partition(". ")[2]
        elif r["owner"] == "unread run":
            text = (f"An incident is open for this reason ({held[0]['title']}), but Heart now "
                    "cites a newer run that no recovery pass has read.")
        elif r["owner"] == "unknown":
            text = "Whether it has an incident is unknown."
        else:
            text = "Unowned: no open incident has it, so its cause has not been looked at." + (
                f" Heart still cites a run that a closed incident ({r['closed']}) dealt with."
                if r["closed"] else "")
        if r["laptop"]:
            text += " This is about a checkout on the laptop, and not about the code on main."
        elif not r["run"]:
            text += " Heart gives no run for it."
        out.append(_line(r["text"], text, r["run"]))
    listed = {i for r in reasons for i in r["incidents"]}
    for i in live:
        if i["id"] not in listed:
            out.append(_line(i["title"], ("Seen on the laptop only: the published Heart cannot see it."
                                          if i["laptop_only"] else "It failed in a run beside the "
                                          "RED one. Heart gives no RED reason for it."
                                          if not i["reasons"] else "Heart does not list this now, "
                                          "and it is not confirmed as over.")
                             if heart["status"] != "unknown" else "Open in the record.",
                             *i["runs"][-1:]))
    return out


def _answers(heart: dict, record: dict, reasons: list, live: list) -> list[dict]:
    """The five questions, each with its lines."""
    lost = [r for r in reasons if r["owner"] in ("unowned", "unread run")]
    gap = [_line("", f"Not all known: {record['why']}.")] if record["status"] in (
        "unknown", "partial") else []
    links = {i["id"]: [f["url"] for f in i["fixes"]] + [t["url"] for t in i["tasks"]] for i in live}
    run = f"Run {RECOVER} in a chat."
    who = gap + [_line(i["title"], i["who"], *links[i["id"]]) for i in live] + [
        _line(r["text"], f"Nobody yet. {run}", r["run"]) for r in lost]
    done = gap + [_line(i["title"], i["done"]) for i in live] + [
        _line(r["text"], "Nothing is on record.") for r in lost]
    waits = [_line(i["title"], i["waits"], *links[i["id"]]) for i in live if i["waits"]] + [
        _line(r["text"], f"{run} It finds the owner and the next step.") for r in lost]
    over = [_line(i["title"], i["over_when"][:1].upper() + i["over_when"][1:] + "."
                  + (f" {UNIT_TESTS}" if i["unit_tests"] else "")
                  + (f" Still open because {i['still_open_because']}."
                     if i["still_open_because"] else "")
                  + (f" Who can start it: {i['who_can_start']}." if i["commands"] else ""),
                  code=i["commands"] if i["stage"] == "awaiting-validation" else ())
            for i in live] + [_line(r["text"], "Not known until it has an incident.") for r in lost]
    waits = gap + waits or [_line("", "Nothing that the record knows of.")]
    return [{"question": q, "lines": lines or [_line("", "Unknown.")]} for q, lines in zip(
        QUESTIONS, (_why_red(heart, reasons, live), who, done, waits, gap + over))]


def _headline(heart: dict, record: dict, live: list) -> tuple[str, str]:
    if heart["status"] == "unknown":
        head, text = "Heart's verdict is unknown", f"It could not be used: {heart['why']}."
    elif heart["status"] == "stale":
        head = f"Heart last said {heart['verdict'].upper()}, and that is out of date"
        text = f"What it would say now is unknown: {heart['why']}."
    else:
        head = f"Heart is {heart['verdict'].upper()}"
        text = f"Heart's own verdict, read {_when(heart['at'])}."
    if heart["verdict"] == "red":
        text += (f" Its oldest reason has been RED since {_when(heart['since'])}, "
                 f"{_took(heart['since'], heart['at'], heart['since_exact'])}." if heart["since"]
                 else " It does not say since when.")
    if live:
        text += f" {page._n(len(live), 'incident is', 'incidents are')} open."
    elif record["status"] in ("unknown", "partial"):
        text += f" Whether an incident is open is unknown: {record['why']}."
    else:
        text += " No incident is open."
    return head, text


def _last(done: list[dict], record: dict) -> dict:
    """The newest verified recovery, in words; or that there is none, or none known."""
    if not done:
        return {"incident": None, "words": f"Unknown: {record['why']}." if record["status"] in (
            "unknown", "partial") else "No recovery is on record yet: " + (
            record["why"] or "no incident has been confirmed as over") + "."}
    i = max(done, key=lambda x: x["resolved_at"])
    fixes = page._join([f["name"] for f in i["fixes"]])
    words = (f"{i['title']}, over {_when(i['resolved_at'])}. "
             + (f"Cause ({i['cause_status']}): {i['cause']}. " if i["cause"] else
                "Its cause was never confirmed. ")
             + (f"Fixed by {fixes}. " if fixes else "No fix is on record. ")
             + f"It took {i['duration']}."
             + (f" {page._n(len(i['recovered_with']), 'other incident')} ended with it."
                if i["recovered_with"] else ""))
    return {"incident": i["id"], "words": words}


def collect(mind: Path, heart, now: datetime, org: str = "") -> dict:
    """The section as plain data. Never raises: a fault makes it unknown."""
    try:
        read = _Read(mind, heart, now, org)
        incidents = [read.incident(r) for r in sorted(
            read.records, key=lambda r: r["opened_at"], reverse=True)]
        state, reasons = read.heart(), read.reasons(incidents)
        listed = {i for r in reasons for i in r["incidents"]}
        live = sorted((i for i in incidents if i["open"]), key=lambda i: i["id"] not in listed)
        head, text = _headline(state, read.record, live)
        return {"status": "read", "headline": head, "detail": text, "heart": state,
                "record": read.record, "reasons": reasons,
                "answers": _answers(state, read.record, reasons, live) if live or reasons else [],
                "impact": read.impact(state, reasons),
                "last_recovery": _last([i for i in incidents if i["resolved_at"]], read.record),
                "open": [i["id"] for i in live], "incidents": incidents}
    except Exception as exc:  # noqa: BLE001 - the page keeps its shifts
        return {"status": "unknown", "headline": "Heart incidents are unknown",
                "detail": f"They could not be worked out at this refresh ({type(exc).__name__}).",
                "answers": [], "incidents": []}


# --- html -----------------------------------------------------------------------------------

def _p(line: dict) -> str:
    links = "".join(f" · {page._a(x['url'], x['label'])}" for x in line["links"] if _url(x["url"]))
    code = "".join(f"<br><code>{html.escape(c)}</code>" for c in line["commands"])
    lead = f"{html.escape(line['lead'])}: " if line["lead"] else ""
    return f"<p>{lead}{html.escape(line['text'])}{links}{code}</p>"


def section(data: dict) -> str:
    """The block near the top of the Homeostasis page."""
    parts = [f"<h2>{html.escape(data['headline'])}</h2>", f"<p>{html.escape(data['detail'])}</p>"]
    if data["answers"]:
        rows = []
        for a in data["answers"]:
            more = len(a["lines"]) - SHOWN
            rows.append(f"<li><b>{html.escape(a['question'])}</b>"
                        + "".join(map(_p, a["lines"][:SHOWN]))
                        + (f"<p>{more} more on the incidents page.</p>" if more > 0 else "") + "</li>")
        if data["impact"]["words"]:
            rows.append(f"<li><b>What does this block?</b><p>{html.escape(data['impact']['words'])}</p></li>")
        parts.append(f'<ul class="work">{"".join(rows)}</ul>')
    if data["status"] == "read" and not data["open"]:
        parts.append(f"<p><b>The last recovery.</b> {html.escape(data['last_recovery']['words'])}</p>")
    if data["incidents"]:
        parts.append(f'<p>{page._a(PAGE, "Every incident, step by step")}</p>')
    return ('<h2 id="heart-incidents">Heart incidents</h2>'
            f'<section class="organ-card lead">{"".join(parts)}</section>')


def render_page(data: dict, theme, boards: dict) -> str:
    """Every incident from detection to its end, open ones first and unfolded."""
    body = [f'<nav class="sources" aria-label="Back">{page._a("index.html", "← Homeostasis")}</nav>',
            "<h2>Every Heart incident</h2>",
            '<p class="muted">From the incident record, newest first. An incident is over only '
            "when a newer run that contains every fix lists its checks as passed.</p>"]
    if data.get("record", {}).get("status") in ("unknown", "partial"):
        body.append(f"<p>Not complete: {html.escape(data['record']['why'])}.</p>")
    for i in sorted(data["incidents"], key=lambda x: not x["open"]):
        facts = [("Owner", i["owner"] or "nobody"),
                 ("Began", _when(i["started"])),
                 ("Lasted" if i["resolved_at"] else "Open for", i["duration"] or "not a recovery"),
                 ("Cause", f"{i['cause']} ({i['cause_status']})" if i["cause"] else "not confirmed"),
                 ("Repair", page._join([f["name"] for f in i["fixes"]]) or "none on record")]
        links = [page._a(u, f"Run {u.rpartition('/')[2]}") for u in i["runs"][-3:]] + [
            page._a(f["url"], f["name"]) for f in i["fixes"] if f["url"]] + [
            page._a(t["url"], "Task") for t in i["tasks"] if t["url"]]
        steps: dict[str, list] = {}
        for h in i["timeline"]:
            steps.setdefault(h["at"], []).append(f"<p>{html.escape(h['text'])}</p>")
        body.append(
            f'<details{" open" if i["open"] else ""}><summary>{html.escape(i["title"])}: '
            f'{STAGES[i["stage"]]}</summary>'
            f'<p class="muted">{html.escape(i["id"])}</p><dl class="facts">' + "".join(
                f"<div><dt>{k}</dt><dd>{html.escape(v)}</dd></div>" for k, v in facts)
            + '</dl><ul class="work">' + "".join(
                f"<li><b>{html.escape(_when(at))}</b>{''.join(texts)}</li>"
                for at, texts in steps.items()) + "</ul>"
            + (f'<nav class="sources" aria-label="Evidence">{"".join(links)}</nav>' if links else "")
            + "</details>")
    if not data["incidents"]:
        body.append("<p>None is on record.</p>")
    return page._page(theme, "Heart incidents", body + [theme.boards_footer(boards, "")])
