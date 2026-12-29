"""A shift's Reflection (knowledge review orchestrator) sessions.

`_reviews.py` starts, limits and ends every read-only session of a shift. This module
tells it what is Reflection's own. Each topic a brief's `reflection:` block names takes
two sessions, one after the other: the first writes the review, and the second, which
did not write it, judges it. Only then is anything recorded, so a shift that ends in
between leaves no finding.

When that review leaves something a published paper may settle, two more follow, once
every named topic has been reviewed: one reads the papers and answers, another judges
the answer. The reader alone may search the web, and `_reflection_guard.py` passes each
search before it goes out.

The watcher makes the pack itself. Every session works in its own slot folder and
changes nothing else.
"""

from __future__ import annotations

import shlex
import shutil
import sys
from pathlib import Path

import _brief  # noqa: F401 — puts the physiology directory on the path
import process_reflection as refl

NAME = refl.PROCESS.NAME
SECOND = " second reading"
LOOK, LOOK_SECOND = " lookup", " lookup second reading"
AUTHOR, READER = "author", "reviewer"
LOOKER, LOOK_READER = "lookup", "lookup reviewer"
#: Written last by either session: it may still be checking its own file before then.
DONE = "done.json"
PROMPT = "session.md"
WROTE = {AUTHOR: refl.REVIEW, READER: refl.SECOND,
         LOOKER: refl.LOOKUP, LOOK_READER: refl.LOOKUP_SECOND}
LEFT_NO = {AUTHOR: "review", READER: "second reading", LOOKER: "answer",
           LOOK_READER: "second reading of the answers"}
WHO = ("first session", "second session", "lookup session", "lookup's second session")
GUARD = Path(refl.__file__).with_name("_reflection_guard.py")
COMPLETED = "completed"

SESSION = """You are one session of a Reflection (knowledge review orchestrator) review, in a shift
the human launched by writing a shift brief:
{brief_path}

You have at most {minutes} minutes and {tokens} tokens, and the watcher stops you at
either cap. Write your file early enough to finish. As your very last act, write
`{folder}/{done}` holding `{{}}`: that ends your session.

Start no other session or agent. Your instructions follow.

"""


def names(brief: dict, done: dict | None = None) -> list[str]:
    """The sessions of each named topic, in order: every review first, then the lookups
    that a finished one in `done` asks for."""
    topics = refl.named(brief)
    asks = [t for t in topics if ((done or {}).get(t + SECOND) or {}).get("to_look_up")]
    return [name for topic in topics for name in (topic, topic + SECOND)] \
        + [name for topic in asks for name in (topic + LOOK, topic + LOOK_SECOND)]


def _why_not(before: dict, left: str) -> str:
    """Why the session after `before` cannot start, or ""."""
    if before.get("written"):
        return ""
    return f"the session before it left no {left} to judge" if before.get("state") == "ended" \
        else "the session before it has not finished"


def report(mind: Path, brief: dict, done: dict, folder_of) -> list[dict]:
    """Every session the brief asks for, with why it cannot start. `done` holds the
    shift's sessions so far, and `folder_of` gives one's folder by its number."""
    out, lookups = [], []
    for topic in refl.PROCESS.report(mind, brief):
        base = {"library": topic["library"], "repo": topic["repo"], "topic": topic["name"]}
        out.append({**base, "name": topic["name"], "stage": AUTHOR, "reason": topic["reason"]})
        first = done.get(topic["name"]) or {}
        out.append({**base, "name": topic["name"] + SECOND, "stage": READER,
                    "reason": _why_not(first, "review"),
                    "cycle": str(folder_of(first["n"])) if first.get("n") else ""})
        second, looked = (done.get(topic["name"] + s) or {} for s in (SECOND, LOOK))
        if second.get("to_look_up"):
            base = {**base, "cycle": out[-1]["cycle"], "second": str(folder_of(second["n"])),
                    "day": second["day"]}
            lookups += [
                {**base, "name": topic["name"] + LOOK, "stage": LOOKER, "reason": ""},
                {**base, "name": topic["name"] + LOOK_SECOND, "stage": LOOK_READER,
                 "reason": _why_not(looked, "answer"),
                 "looked": str(folder_of(looked["n"])) if looked.get("n") else ""}]
    return out + lookups


def _root(mind: Path) -> Path:
    from process_adaptation import organ_beside
    return organ_beside(Path(mind), "PyAutoCortex").parent


def search_guard(rec: dict, folder: Path) -> str:
    """The command that must pass each web search of a lookup. Any failure of its own
    stops the search. No other session may search, so it gets ""."""
    if rec.get("stage") != LOOKER:
        return ""
    return shlex.join([sys.executable, str(GUARD), str(folder), str(_root(rec["mind"]))]) \
        + " || exit 2"


def _bring(rec: dict, folder: Path) -> None:
    """Copy into a lookup session's own folder what it reads, so that nothing it does
    can change what an earlier session left."""
    folder.mkdir(parents=True, exist_ok=True)
    files = [(rec["cycle"], refl.PACK), (rec["cycle"], refl.REVIEW), (rec["second"], refl.SECOND)]
    if rec["stage"] == LOOK_READER:
        files += [(rec["looked"], refl.ASKED), (rec["looked"], refl.LOOKUP)]
        shelf = refl.papers.shelf(rec["looked"])
        if shelf.is_dir():
            shutil.copytree(shelf, refl.papers.shelf(folder), dirs_exist_ok=True)
    for source, name in files:
        shutil.copy(Path(source) / name, folder / name)


def _projects(mind: Path) -> list[str]:
    """The science projects' names, from the maps beside this Mind."""
    try:
        return refl.project_names(_root(mind))
    except OSError as e:
        raise refl.ledger.Refused("the map of science projects could not be read") from e


def prepare(rec: dict, folder: Path, mind: Path) -> None:
    """Write what the session reads: the pack for the first, and a brief for each."""
    projects = _projects(mind)     # without it no result could be checked, so spend nothing
    memory = refl.memory_reader.Memory(Path(rec["repo"]))
    if rec["stage"] == AUTHOR:
        refl.collect(memory, rec["topic"], folder, refl.ledger.load(mind, "origin/main"),
                     refl.ledger.load_cycles(mind, "origin/main"))
        text = (folder / refl.BRIEFS[AUTHOR]).read_text(encoding="utf-8")
    elif rec["stage"] == LOOKER:
        refl.papers.ready()
        _bring(rec, folder)
        rows = refl.ledger.load(mind, "origin/main")
        refl.ask(memory, folder, refl.judge(memory, folder, rows, projects))
        text = (folder / refl.BRIEFS[LOOKER]).read_text(encoding="utf-8")
    elif rec["stage"] == LOOK_READER:
        _bring(rec, folder)
        text = refl.brief_for(LOOK_READER, folder, rec["topic"], memory_root=memory.root)
    else:
        text = refl.brief_for(READER, Path(rec["cycle"]), rec["topic"],
                              memory_root=memory.root, own=folder)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / PROMPT).write_text(text, encoding="utf-8")


def prompt(rec: dict, folder: Path, brief_path: Path) -> str:
    return SESSION.format(brief_path=brief_path, minutes=rec["session_minutes"],
                          tokens=rec["session_tokens"], folder=folder, done=DONE) \
        + (folder / PROMPT).read_text(encoding="utf-8")


def settle(folder: Path, mind: Path, rec: dict, shift: str) -> list[dict]:
    """Check what a session wrote and put the result in `rec`. Returns the Mind writer's
    ops, which only a second reading has. Any fault is the session's own result."""
    stage = rec["stage"]
    if not (folder / WROTE[stage]).is_file():
        rec["error"] = f"it left no {LEFT_NO[stage]}"
        return []
    who = tuple(f"{shift}, {name}" for name in WHO)
    try:
        memory = refl.memory_reader.Memory(Path(rec["repo"]))
        rows = refl.ledger.load(mind, "origin/main")
        projects = _projects(mind)
        if stage == READER:
            outcome = refl.judge(memory, Path(rec["cycle"]), rows, projects,
                                 folder / refl.SECOND, who)
        elif stage == LOOK_READER:
            outcome = refl.judge(memory, Path(rec["looked"]), rows, projects, None, who,
                                 folder / refl.LOOKUP_SECOND)
        else:
            outcome = refl.judge(memory, folder, rows, projects, None, who)
        refl.publish(folder, outcome)
        if stage in (AUTHOR, LOOKER):
            rec["written"] = len(outcome["findings"] if stage == AUTHOR
                                 else outcome["lookup"]["answers"])
            return []
        # A lookup keeps its review's day, so both belong to one cycle.
        day = rec.setdefault("day", refl.ledger.today())
        ops, _ = refl.ledger.updates(memory, outcome, rows, day)
        refl.ledger.write(mind, ops, save=False)
    except Exception as e:  # noqa: BLE001
        rec["error"] = f"its result was refused: {str(e)[:300] or type(e).__name__}"
        return []
    if stage == LOOK_READER:
        rec["answers"] = [{
            "finding": a["finding"], "answer": a["answer"], "decision": a["decision"],
            "action": a["recommendation"]["action"],
            "says": (a["second"]["should_say"] or a["recommendation"]["proposal"])[:300],
            "why": "; ".join(a["held"])[:300], "to_file": a["to_file"],
        } for a in outcome["lookup"]["answers"]]
        return ops
    rec["to_look_up"] = outcome["to_look_up"]
    ids = {f["id"]: op["row"][refl.ledger.KEY] for f, op in zip(outcome["findings"], ops)}
    rec["findings"] = {d: sum(f["decision"] == d for f in outcome["findings"])
                       for d in refl.ledger.DECISIONS}
    rec["rows"] = [{
        "finding": f["id"], "id": ids[f["id"]], "decision": f["decision"], "kind": f["kind"],
        "action": f["recommendation"]["action"], "repeat": f["repeat"],
        "says": (f["second"]["should_say"] or f["recommendation"]["proposal"])[:300],
        "why": "; ".join([*f["out_of_scope"], *f["held"]])[:300],
    } for f in outcome["findings"]]
    return ops


def _looked(review, look, judged, answers, holds, plain) -> list[str]:
    """What became of a review's lookup, beyond the answers that stand."""
    if not review.get("to_look_up"):
        return []
    out = [f"  - looked up, and the finding stands as it was ({a['finding']}): "
           f"{plain(a['why'] or 'its second reader rejected the answer')}"
           for a in answers if a["decision"] != "recommend"]
    if not answers:
        rec, hold = (judged, "") if judged else (look, holds[1]) if look else ({}, holds[0])
        why = rec.get("error") or (
            "still running" if rec and rec.get("state") != "ended" else
            hold or "the shift ended first")
        out.append(f"  - not looked up: {', '.join(review['to_look_up'])}: {plain(why)}")
    new = len({p for a in answers if a["decision"] == "recommend" for p in a["to_file"]})
    if new:
        out.append(f"  - it read {new} paper{'s' if new > 1 else ''} that PyAutoMemory does "
                   "not have. Its report names them; filing them is your choice")
    return out


def digest_lines(brief: dict, counters: dict, plain, cost) -> list[str]:
    """One line per named topic, what it recommends under it, then what is left for the
    human. `plain` and `cost` are `_reviews`' own."""
    out, waiting, unfinished = [], 0, 0
    done, holds = counters.get("reviews") or {}, counters.get("review_holds") or {}
    topics = refl.named(brief)
    for topic in topics:
        first, second = done.get(topic), done.get(topic + SECOND)
        last = second or first
        if last is None:
            out.append(f"- {topic} — not run: "
                       f"{plain(holds.get(topic) or 'the shift never reached it')}")
            unfinished += 1
            continue
        looks = [done.get(topic + LOOK), done.get(topic + LOOK_SECOND)]
        spent = "; ".join(f"{who} session {cost(counters, rec)}" for who, rec in zip(
            ("first", "second", "lookup", "lookup's second"), (first, second, *looks)) if rec)
        if "findings" not in last:
            why = last.get("error") or (
                "still running" if last.get("state") != "ended" else
                "no second reading: " + (holds.get(topic + SECOND) or "the shift ended first"))
            out.append(f"- {topic} — no result: {plain(why)} ({spent})")
            unfinished += 1
        else:
            n = last["findings"]
            out.append(f"- {topic} — {COMPLETED}: {n['recommend']} recommended, "
                       f"{n['retain']} kept as they are, {n['rejected']} rejected, "
                       f"{n['held'] + n['out-of-scope']} held ({spent})")
            answers = {a["finding"]: a for a in (looks[1] or {}).get("answers") or []}
            for row in last["rows"]:
                read = answers.get(row.get("finding"))
                if read and read["decision"] == "recommend":
                    ruling = read["action"] != "retain"
                    waiting += ruling
                    out.append(f"  - {'waiting for your ruling' if ruling else 'kept as it is'}"
                               f", looked up in published papers ({read['answer']}): "
                               f"{read['action']}: {plain(read['says'])} ({plain(row['id'])})")
                elif row["decision"] == "recommend":
                    state = f"raised before ({row['repeat']})" if row["repeat"] \
                        else "waiting for your ruling"
                    waiting += not row["repeat"]
                    out.append(f"  - {plain(state)}: {row['action']}: {plain(row['says'])} "
                               f"({plain(row['id'])})")
                elif row["why"]:
                    out.append(f"  - held: {plain(row['id'])}: {plain(row['why'])}")
            out += _looked(last, *looks, answers.values(),
                           [holds.get(topic + s) for s in (LOOK, LOOK_SECOND)], plain)
        out += [f"  - {plain(rec['stop_error'])}" for rec in (first, second, *looks)
                if rec and rec.get("stop_error")]
    if not topics:
        return []
    left = []
    if waiting:
        left.append(f"rule on {waiting} recommendation{'s' if waiting > 1 else ''} "
                    "(`pyauto-brain reflection list` gives each id, `rule` records your words)")
    if unfinished:
        left.append(f"name {unfinished} topic{'s' if unfinished > 1 else ''} again in a later "
                    "brief if still wanted")
    return [*out, "- next: " + ("; ".join(left) or "nothing for you to do")]


def read_names(text: str) -> list[str]:
    """The topics a digest section has a line for."""
    import re
    return re.findall(r"^- (\S+/\S+) — (?:completed|no result|not run): ", text, re.M)
