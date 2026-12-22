#!/usr/bin/env python3
"""Do maintenance shifts have the right limits? (PyAutoBrain#912)

Reads completed shift records and the results of fixes, and answers three
questions for the Homeostasis page:

* **What stopped each shift** taking on more tasks that need a review, from what
  its record says happened (`stopped`).
* **What six slots could have added at most** instead of the cap it had
  (`at_most`), where the record can say. It is what could have started, never what
  that would have fixed.
* **Whether the evidence supports a trial** (`READY`). Anything short of it is
  "too early", with what is still missing.

It evaluates only. Nothing here is read by the batch conductor, and a cap changes
only when a human composes a shift with another `--maintenance-cap`.

Rules:

* A missing number stays None and is never counted as room or as zero.
* The review forecast is shown, never used as a limit. The planner checks its
  budget afresh each time it plans, over the tasks not yet started, so a whole
  shift can pass it and several have. Only a recorded refusal counts.
* A shared shift's forecast covers all its processes and work carried in from
  earlier shifts. Its token allowance is maintenance's own part.
* Tokens are recorded per shift, not per task, so cost by kind of work is unknown.

Standard library only, like every board helper.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _homeostasis_history as history  # noqa: E402

#: The number of slots compared with each shift's own cap.
TRIAL = 6
#: What a trial of `TRIAL` needs first. Set before looking further, so that new
#: evidence is judged against a fixed line; changing one is the human's decision.
READY = {"held": 5, "judged": 10, "share": 0.5, "timed": 3}
#: Kinds of problem that say something broke lately. Every other kind is debt.
REACTIVE = ("ci", "test_run", "test", "validation_report", "smoke", "timing")
SHIFTS = 10

_PICK = re.compile(r"^- (\S+) \[(\w+)\b[^\]]*\] (.+?) — Witness: ", re.M)


def _modules():
    history._batch()   # puts the conductor's folders on sys.path
    import _brief
    import _sizing
    import _turns
    return _brief, _sizing, _turns


def read_picks(text: str) -> list[dict]:
    """[{task, tier, key}] from a record's `### Named` list."""
    _b, _s, turns = _modules()
    body = text.partition("\n## Digest")[0].partition("\n## Maintenance\n")[2]
    return [{"task": Path(p).stem, "tier": tier, "key": key}
            for p, tier, key in _PICK.findall(turns._part(body, "Named")[0])]


#: What the digest says when every picked task was done before the planned end.
RAN_OUT = "nothing was left to run, start or judge"
#: Outcomes of a picked task that say it never ran, or do not say that it did.
NOT_RUN = ("waiting", "selected", "unreported")


def _why_not(note: str) -> str:
    if "/drop" in note:   # first: a drop can quote the claim that led to it
        return "dropped"
    if "exceed the budget" in note:
        return "review"
    return "claimed" if "claimed by" in note or " held by " in note else "other"


def row(shift: dict, record: dict, picks: list[dict], text: str) -> dict:
    """One completed shift. `shift` is the activity reader's, `record` is
    `_turns.read_record`'s and `text` the whole shift record."""
    tasks = {t["task"]: t for t in shift["tasks"]}
    ran = [t for t in shift["tasks"] if t["outcome"] not in NOT_RUN]
    judge = [p["task"] for p in picks if p["tier"] == "judge"]
    # A picked task with no trace in the shift was taken out of the brief.
    why = [_why_not(t["note"]) for t in shift["tasks"] if t["outcome"] == "waiting"] \
        + ["dropped" for p in picks if p["task"] not in tasks]
    ended, planned = shift["ended"], shift["planned_end"]
    digest = text.partition("\n## Digest")[2]
    out = {"slot": shift["slot"], "combined": shift["combined"], "cap": shift["judge_cap"],
           "picked": len(judge),
           "ran": sum(t in tasks and tasks[t]["outcome"] not in NOT_RUN for t in judge),
           "waiting": len({history.cause_of(k) for k in record["put_off"]}),
           "ran_out": shift["early"] and RAN_OUT in digest,
           "to_the_end": not shift["early"],
           "early_minutes": round((planned - ended).total_seconds() / 60)
           if shift["early"] and ended and planned else None,
           "workers_full": bool(re.search(r"^- max-workers \d+ reached", digest, re.M)),
           "review_budget": shift["review_budget"], "review_forecast": shift["review_forecast"],
           "review_actual": shift["review_actual"],
           "tokens": shift["tokens"], "token_limit": shift["token_limit"],
           "each": round(shift["tokens"] / len(ran)) if shift["tokens"] and ran else None,
           "blocked": {w: why.count(w) for w in sorted(set(why))}}
    out["stopped"] = stopped(out)
    out["at_most"] = at_most(out)
    return out


def _token_room(r: dict) -> int | None:
    """How many more tasks the token allowance left would have paid for."""
    if None in (r["token_limit"], r["tokens"], r["each"]):
        return None
    return max(r["token_limit"] - r["tokens"], 0) // max(r["each"], 1)


def stopped(r: dict) -> str:
    """What the record says stopped one more task:

    work      nothing was waiting
    review    a picked task was refused because of the review budget
    tokens    the allowance left would not have paid for another task
    cap       every slot was used, all of it was done early, and more waited
    unfilled  done early and more waited, but a picked task never ran
    time      it ran to its planned end
    unknown   anything else, such as a shift a human closed"""
    if not r["waiting"]:
        return "work"
    if r["blocked"].get("review"):
        return "review"
    if _token_room(r) == 0:
        return "tokens"
    if r["ran_out"]:
        return "cap" if r["ran"] >= r["cap"] else "unfilled"
    return "time" if r["to_the_end"] else "unknown"


def at_most(r: dict) -> int | None:
    """The most tasks `TRIAL` slots could have added. Only a shift that ran out of
    picked tasks early can say; the others give None. An upper bound: the planner
    might have refused some for the review budget, or a repository been claimed."""
    if r["stopped"] in ("work", "tokens"):
        return 0
    room = _token_room(r)
    if r["stopped"] not in ("cap", "unfilled") or room is None:
        return None
    return min(max(TRIAL - r["cap"], 0), r["waiting"], room)


def group(key: str) -> str:
    return "reactive" if key.partition(":")[0] in REACTIVE else "debt"


def work(picks: list[dict], put_off: list[str], episodes: list | None) -> list[dict]:
    """New breakages against old debt: problems picked, those with a merged
    maintenance fix, those of them confirmed, those fixed by other work only, and
    those waiting after the last shift. Fix counts are None when the results could not be read."""
    out = []
    for name in ("reactive", "debt"):
        causes = {history.cause_of(p["key"]) for p in picks if group(p["key"]) == name}
        fixed = [e for e in episodes or () if e["cause"] in causes]
        mine = [e for e in fixed if e.get("credit") == "homeostasis"]
        ours = {e["cause"] for e in mine}
        out.append({"group": name, "picked": len(causes),
                    "merged": None if episodes is None else len(ours),
                    "confirmed": None if episodes is None else len(
                        {e["cause"] for e in mine if e["status"] == "confirmed"}),
                    "elsewhere": None if episodes is None else len(
                        {e["cause"] for e in fixed} - ours),
                    "waiting": len({history.cause_of(k) for k in put_off if group(k) == name})})
    return out


def tests(rows: list[dict], episodes: list | None) -> list[dict]:
    """What a trial needs, and how far the evidence is: `met` is None when the
    evidence could not be read, which never counts as met."""
    held = sum(r["stopped"] == "cap" for r in rows)
    timed = sum(not r["combined"] and r["review_actual"] is not None for r in rows)
    out = [{"id": "held", "have": held, "need": READY["held"], "met": held >= READY["held"]},
           {"id": "timed", "have": timed, "need": READY["timed"], "met": timed >= READY["timed"]}]
    if episodes is None:
        return [*out, {"id": "judged", "have": None, "need": READY["judged"], "met": None},
                {"id": "share", "have": None, "need": READY["share"], "met": None}]
    mine = [e["status"] for e in episodes if e.get("credit") == "homeostasis"]
    good, judged = mine.count("confirmed"), sum(s in ("confirmed", "still", "came-back") for s in mine)
    share = round(good / judged, 2) if judged else None
    return [*out, {"id": "judged", "have": judged, "need": READY["judged"],
                   "met": judged >= READY["judged"]},
            {"id": "share", "have": share, "need": READY["share"],
             "met": share is not None and share >= READY["share"]}]


def build(mind: Path, activity: dict) -> dict:
    brief, sizing, turns = _modules()
    minutes = sizing.REVIEW_MINUTES_SEED["judge"]
    fixes = activity.get("fixes")
    episodes = None if not fixes or fixes.get("error") else fixes["episodes"]
    rows, picks, last, left_out = [], [], [], 0
    for shift in reversed([s for s in activity["shifts"] if s["state"] == "completed"]):
        text = (Path(mind) / "batches" / f"{shift['slot']}.md").read_text(encoding="utf-8")
        record = turns.read_record(shift["slot"], text)
        if record is None or shift.get("judge_cap") is None:
            left_out += 1
            continue
        named = read_picks(text)
        rows.append(row(shift, record, named, text))
        picks += named
        last = record["put_off"]
    checks = tests(rows, episodes)
    return {"trial": TRIAL, "minutes": minutes, "rows": rows[-SHIFTS:], "shifts": len(rows),
            "left_out": left_out, "work": work(picks, last, episodes), "tests": checks,
            "ready": all(t["met"] for t in checks)}


def collect(mind: Path, activity: dict) -> dict:
    """`build`, failing soft: the page then says it could not be read."""
    try:
        return build(Path(mind), activity)
    except Exception as exc:  # noqa: BLE001 — this page never stops the board
        return {"error": exc.__class__.__name__}
