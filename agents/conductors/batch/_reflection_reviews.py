"""A shift's Reflection (knowledge review orchestrator) sessions.

`_reviews.py` starts, limits and ends every read-only session of a shift. This module
tells it what is Reflection's own. Each topic a brief's `reflection:` block names takes
two sessions, one after the other: the first writes the review, and the second, which
did not write it, judges it. Only then is anything recorded, so a shift that ends in
between leaves no finding.

The watcher makes the pack itself. Both sessions work in their own slot folder and
change nothing else.
"""

from __future__ import annotations

from pathlib import Path

import _brief  # noqa: F401 — puts the physiology directory on the path
import process_reflection as refl

NAME = refl.PROCESS.NAME
SECOND = " second reading"
AUTHOR, READER = "author", "reviewer"
#: Written last by either session: it may still be checking its own file before then.
DONE = "done.json"
PROMPT = "session.md"
WROTE = {AUTHOR: refl.REVIEW, READER: refl.SECOND}
COMPLETED = "completed"

SESSION = """You are one session of a Reflection (knowledge review orchestrator) review, in a shift
the human launched by writing a shift brief:
{brief_path}

You have at most {minutes} minutes and {tokens} tokens, and the watcher stops you at
either cap. Write your file early enough to finish. As your very last act, write
`{folder}/{done}` holding `{{}}`: that ends your session.

Start no other session or agent. Your instructions follow.

"""


def names(brief: dict) -> list[str]:
    """Both sessions of each named topic, in order."""
    return [name for topic in refl.named(brief) for name in (topic, topic + SECOND)]


def report(mind: Path, brief: dict, done: dict, folder_of) -> list[dict]:
    """Every session the brief asks for, with why it cannot start. `done` holds the
    shift's sessions so far, and `folder_of` gives one's folder by its number."""
    out = []
    for topic in refl.PROCESS.report(mind, brief):
        base = {"library": topic["library"], "repo": topic["repo"], "topic": topic["name"]}
        out.append({**base, "name": topic["name"], "stage": AUTHOR, "reason": topic["reason"]})
        first = done.get(topic["name"]) or {}
        why = "" if first.get("written") else (
            "its first session left no review to judge" if first.get("state") == "ended"
            else "its first session has not finished")
        out.append({**base, "name": topic["name"] + SECOND, "stage": READER, "reason": why,
                    "cycle": str(folder_of(first["n"])) if first.get("n") else ""})
    return out


def _projects(mind: Path) -> list[str]:
    """The science projects' names, from the maps beside this Mind."""
    from process_adaptation import organ_beside
    try:
        return refl.project_names(organ_beside(Path(mind), "PyAutoCortex").parent)
    except OSError as e:
        raise refl.ledger.Refused("the map of science projects could not be read") from e


def prepare(rec: dict, folder: Path, mind: Path) -> None:
    """Write what the session reads: the pack for the first, and a brief for either."""
    _projects(mind)     # without it no result could be checked, so spend nothing
    memory = refl.memory_reader.Memory(Path(rec["repo"]))
    if rec["stage"] == AUTHOR:
        refl.collect(memory, rec["topic"], folder, refl.ledger.load(mind, "origin/main"),
                     refl.ledger.load_cycles(mind, "origin/main"))
        text = (folder / refl.BRIEFS[AUTHOR]).read_text(encoding="utf-8")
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
    if not (folder / WROTE[rec["stage"]]).is_file():
        rec["error"] = "it left no " + ("review" if rec["stage"] == AUTHOR else "second reading")
        return []
    who = (f"{shift}, first session", f"{shift}, second session")
    try:
        memory = refl.memory_reader.Memory(Path(rec["repo"]))
        rows = refl.ledger.load(mind, "origin/main")
        projects = _projects(mind)
        cycle, second = (folder, None) if rec["stage"] == AUTHOR else (
            Path(rec["cycle"]), folder / refl.SECOND)
        outcome = refl.judge(memory, cycle, rows, projects, second, who)
        refl.publish(folder, outcome)
        if rec["stage"] == AUTHOR:
            rec["written"] = len(outcome["findings"])
            return []
        ops, _ = refl.ledger.updates(memory, outcome, rows, refl.ledger.today())
        refl.ledger.write(mind, ops, save=False)
    except Exception as e:  # noqa: BLE001
        rec["error"] = f"its result was refused: {str(e)[:300] or type(e).__name__}"
        return []
    ids = {f["id"]: op["row"][refl.ledger.KEY] for f, op in zip(outcome["findings"], ops)}
    rec["findings"] = {d: sum(f["decision"] == d for f in outcome["findings"])
                       for d in refl.ledger.DECISIONS}
    rec["rows"] = [{
        "id": ids[f["id"]], "decision": f["decision"], "kind": f["kind"],
        "action": f["recommendation"]["action"], "repeat": f["repeat"],
        "says": (f["second"]["should_say"] or f["recommendation"]["proposal"])[:300],
        "why": "; ".join([*f["out_of_scope"], *f["held"]])[:300],
    } for f in outcome["findings"]]
    return ops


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
        spent = "; ".join(f"{who} session {cost(counters, rec)}" for who, rec in
                          (("first", first), ("second", second)) if rec)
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
            for row in last["rows"]:
                if row["decision"] == "recommend":
                    state = f"raised before ({row['repeat']})" if row["repeat"] \
                        else "waiting for your ruling"
                    waiting += not row["repeat"]
                    out.append(f"  - {plain(state)}: {row['action']}: {plain(row['says'])} "
                               f"({plain(row['id'])})")
                elif row["why"]:
                    out.append(f"  - held: {plain(row['id'])}: {plain(row['why'])}")
        out += [f"  - {plain(rec['stop_error'])}" for rec in (first, second)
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
