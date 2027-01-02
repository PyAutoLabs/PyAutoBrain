"""Remember Reflection's findings, its cycles and the human's rulings.

Two JSON Lines files in the Mind, written with the Mind writer's `jsonl-upsert`:

- `batches/reflection/findings.jsonl`, one line per finding. `reviews`, `rulings` and
  `results` only grow, and a line from before results were kept has none. A finding's state is worked out from them and never stored.
- `batches/reflection/cycles.jsonl`, one line per review: what was read, how far the
  evidence carried each claim, and what was left. The planner reads it so that a topic
  is not reviewed again until something about it has changed.

They live in the Mind because they say what the organism did. Memory holds what the
literature says, and nothing here writes to it. The reading, checking and writing of
the files is Remodelling's (`_remodelling_findings.py`), given this ledger's own rules.
"""

import datetime as _dt
import re

import _reflection_memory as memory_reader
import _remodelling_findings as shared
from _consolidation import contains
from _reflection_check import ACTIONS, KINDS, LEVELS, PAGE, SUPPORT
from _reflection_memory import TOPIC, digest, flat
from _remodelling_findings import RESULTS, Refused, refuse_repeat, statement

FINDINGS_JSONL = "batches/reflection/findings.jsonl"
CYCLES_JSONL = "batches/reflection/cycles.jsonl"
VERSION = 1
KEY = "id"
UNION = ("reviews", "rulings", "results")
FIELDS = {KEY, "version", "topic", "kind", "says", *UNION}
REVIEW = {"cycle", "day", "author", "reviewer", "decision", "why", "infers", "basis",
          "evidence", "consequence", "confidence", "action", "page", "proposal"}
RULING = {"ruling", "words", "source", "day", "review", "seen"}
#: What became of an accepted finding. `ruling` names the acceptance it came from, so that
#: a later ruling is not hidden by it.
RESULT = {"result", "source", "day", "ruling"}
CYCLE = {KEY, "version", "topic", "question", "day", "commit", "fingerprint", "basis",
         "author", "reviewer", "read", "claims", "findings", "missed", "unchecked",
         "left_out", "cost"}
DECISIONS = ("recommend", "retain", "rejected", "held", "out-of-scope")
RULINGS = ("accept", "defer", "decline")
STATES = {"accept": "accepted", "defer": "deferred", "decline": "declined"}
#: What a cycle's id ends in when the review came from its lookup.
LOOKED = "+lookup"
WAITING = ("awaiting-ruling", "reopened")
_DAY = re.compile(r"\d{4}-\d{2}-\d{2}")


def _passages(value):
    return isinstance(value, list) and value and all(
        isinstance(p, dict) and set(p) == {"page", "quote"} and isinstance(p["quote"], str)
        and isinstance(p["page"], str) and PAGE.fullmatch(p["page"]) for p in value)


def _texts(value):
    return isinstance(value, list) and all(isinstance(text, str) for text in value)


def _review_ok(review):
    return (
        isinstance(review, dict) and set(review) == REVIEW
        and review["decision"] in DECISIONS and review["action"] in ACTIONS
        and review["consequence"] in LEVELS and review["confidence"] in LEVELS
        and _texts(review["evidence"]) and bool(_DAY.fullmatch(str(review["day"])))
        and all(isinstance(review[k], str) for k in (
            "cycle", "author", "reviewer", "why", "infers", "basis", "proposal"))
    )


def _ruling_ok(ruling):
    return (
        isinstance(ruling, dict) and set(ruling) == RULING and ruling["ruling"] in RULINGS
        and _texts(ruling["seen"]) and bool(_DAY.fullmatch(str(ruling["day"])))
        and all(isinstance(ruling[k], str) and ruling[k] for k in ("words", "source", "review"))
    )


def _result_ok(result):
    return (
        isinstance(result, dict) and set(result) == RESULT and result["result"] in RESULTS
        and bool(_DAY.fullmatch(str(result["day"])))
        and all(isinstance(result[k], str) and result[k] for k in ("source", "ruling"))
    )


def _faults(row, expected, checks):
    if not isinstance(row, dict):
        return ["not an object"]
    if row.get("version") != VERSION:
        return [f"version {row.get('version')!r} is not {VERSION}"]
    if set(row) != expected:
        return [f"missing or unknown fields {sorted(set(row) ^ expected)}"]
    return [f"bad {name}" for name, ok in checks(row).items() if not ok]


def validate(row):
    """Problems with one finding's row, none when it may be written."""
    if isinstance(row, dict):
        row = {"results": [], **row}
    return _faults(row, FIELDS, lambda r: {
        "topic": isinstance(r["topic"], str) and TOPIC.fullmatch(r["topic"]),
        "kind": r["kind"] in tuple(KINDS),
        "says": _passages(r["says"]),
        "reviews": isinstance(r["reviews"], list) and r["reviews"]
        and all(map(_review_ok, r["reviews"])),
        "rulings": isinstance(r["rulings"], list) and all(map(_ruling_ok, r["rulings"])),
        "results": isinstance(r["results"], list) and all(map(_result_ok, r["results"])),
        KEY: _passages(r["says"]) and r[KEY] == finding_id(r["topic"], r["kind"], r["says"]),
    })


def validate_cycle(row):
    return _faults(row, CYCLE, lambda r: {
        "topic": isinstance(r["topic"], str) and TOPIC.fullmatch(r["topic"]),
        "day": bool(_DAY.fullmatch(str(r["day"]))),
        "claims": isinstance(r["claims"], list) and all(
            isinstance(c, dict) and c.get("support") in SUPPORT and _passages(c.get("says"))
            for c in r["claims"]),
        "findings": isinstance(r["findings"], dict)
        and all(d in DECISIONS for d in r["findings"].values()),
        "lists": all(_texts(r[k]) for k in ("read", "missed", "unchecked")),
        "cost": r["cost"] is None or isinstance(r["cost"], dict),
    })


#: ledger: (its row check, the list fields that only grow)
LEDGERS = {FINDINGS_JSONL: (validate, UNION), CYCLES_JSONL: (validate_cycle, ())}


def load(mind, ref=None):
    return shared.load(mind, ref, FINDINGS_JSONL, validate)


def load_cycles(mind, ref=None):
    return shared.load(mind, ref, CYCLES_JSONL, validate_cycle)


def finding_id(topic, kind, says):
    """Named by the first passage it is about, so rewording a finding keeps its id."""
    first = says[0]
    return f"{topic}:{kind}:{digest([first['page'], flat(first['quote'])])[:8]}"


def same_passage(first, second):
    return any(
        a["page"] == b["page"] and (contains(a["quote"], b["quote"]) or contains(b["quote"], a["quote"]))
        for a in first for b in second)


def matching(rows, finding):
    """(the recorded finding this one repeats, others about the same words)."""
    near = [row for row in rows.values() if same_passage(row["says"], finding["says"])]
    same = [row for row in near if row["kind"] == finding["kind"]]
    return (same[0] if same else None), [row for row in near if row not in same]


# --- what a row says -----------------------------------------------------------------


def new_evidence(row):
    """Papers cited since the last ruling, which put it back to the human."""
    if not row["rulings"]:
        return []
    seen = row["rulings"][-1]["seen"]
    return sorted({e for r in row["reviews"] for e in r["evidence"]} - set(seen))


def standing(row, memory):
    """Whether the first passage is still on its page as it was quoted."""
    first = row["says"][0]
    return contains(first["quote"], memory.pages.get(first["page"], ""))


def state(row, memory=None):
    """`awaiting-ruling`, `accepted`, `deferred`, `declined`, `reopened`, or the last
    review's decision when it asks for nothing. `shipped`, `abandoned` or `reversed` once
    the work has a result, until the human rules again or a review made since recommends
    a change. With Memory at hand, `changed` when the words it was about are no longer on
    the page."""
    if row.get("results") and row["rulings"] \
            and row["results"][-1]["ruling"] == digest(row["rulings"][-1]):
        last, latest = row["results"][-1], row["reviews"][-1]
        since = latest["day"] >= last["day"] \
            and digest(latest) != row["rulings"][-1]["review"]
        return "reopened" if since and latest["decision"] == "recommend" else last["result"]
    if memory is not None and not standing(row, memory):
        return "changed"
    if row["rulings"]:
        last = row["rulings"][-1]["ruling"]
        if last != "accept" and new_evidence(row) and row["reviews"][-1]["decision"] == "recommend":
            return "reopened"
        return STATES[last]
    latest = row["reviews"][-1]["decision"]
    return "awaiting-ruling" if latest == "recommend" else latest


def about(memory, rows, topic):
    """What earlier reviews found on the pages of a topic, for the next author."""
    page = memory.topic(topic)
    return [
        {"id": row[KEY], "state": state(row, memory), "kind": row["kind"], "says": row["says"],
         "action": row["reviews"][-1]["action"], "proposal": row["reviews"][-1]["proposal"],
         "ruling": row["rulings"][-1]["words"] if row["rulings"] else None}
        for row in rows.values()
        if row["topic"] == topic or any(p["page"] == page for p in row["says"])
    ]


def settled(row, finding, memory):
    """Why a finding needs nothing new from the human, or ""."""
    now = state(row, memory)
    fresh = {e["entry"] for e in finding["evidence"]} - {
        e for r in row["reviews"] for e in r["evidence"]}
    if now in WAITING:
        return f"already waiting for your ruling as {row[KEY]}"
    if now in STATES.values() and not fresh:
        return f"you {now} it on {row['rulings'][-1]['day']}, and nothing new is cited"
    if now == "rejected" and not fresh:
        return f"an earlier second reader rejected it ({row[KEY]}), and nothing new is cited"
    return ""


def _leave(row, finding, memory):
    """Why a cycle does not take this finding to the papers by itself, or ""."""
    before = [r for r in row["reviews"] if r["cycle"].endswith(LOOKED)]
    fresh = {e["entry"] for e in finding["evidence"]} - {
        e for r in row["reviews"] for e in r["evidence"]}
    since = (_dt.date.fromisoformat(today()) - _dt.timedelta(days=365)).isoformat()
    if before and before[-1]["day"] >= since and not fresh:
        return f"looked up on {before[-1]['day']}"
    return "" if state(row, memory) in WAITING else finding["repeat"]


def _more(row, review):
    """The row that adds one review to a finding on record. It names the finding in full,
    as this Mind checkout may not have it yet."""
    return {**row, "reviews": [review], "rulings": [], "results": []}


def compare(outcome, rows, memory):
    """The outcome with what earlier cycles already said about each finding."""
    for finding in outcome["findings"]:
        row, related = matching(rows, finding)
        finding["recorded"] = row[KEY] if row else None
        finding["repeat"] = settled(row, finding, memory) if row else ""
        finding["leave"] = _leave(row, finding, memory) if row else ""
        finding["related"] = [other[KEY] for other in related]
    return outcome


# --- recording -----------------------------------------------------------------------


def _review(outcome, finding, cycle, day):
    second, advice = finding["second"], finding["recommendation"]
    return {
        "cycle": cycle, "day": day,
        "author": outcome["author"], "reviewer": outcome["reviewer"],
        "decision": finding["decision"],
        "why": "; ".join([*finding["out_of_scope"], *finding["held"], second["reason"]]),
        "infers": finding["infers"], "basis": finding["basis"],
        "evidence": sorted({e["entry"] for e in finding["evidence"]}),
        "consequence": finding["consequence"], "confidence": finding["confidence"],
        "action": advice["action"], "page": advice["page"],
        "proposal": second["should_say"] or advice["proposal"],
    }


def answered(outcome, row_of, cycle, day):
    """The ops for a lookup's answers: each is one more review of its finding, so a
    paper read for it reopens a finding the human had declined. An answer that was
    rejected or held leaves the finding as it was."""
    found, ops = outcome.get("lookup"), []
    findings = {f["id"]: f for f in outcome["findings"]}
    for one in found["answers"] if found and found["reviewer"] else ():
        if one["decision"] != "recommend":
            continue
        finding, advice, second = findings[one["finding"]], one["recommendation"], one["second"]
        ops.append(shared.op(_more(row_of[one["finding"]], {
            "cycle": f"{cycle}{LOOKED}", "day": day,
            "author": found["reader"], "reviewer": found["reviewer"],
            "decision": "retain" if advice["action"] == "retain" else "recommend",
            "why": f"looked up, {one['answer']}: {second['reason']}",
            "infers": one["infers"], "basis": one["basis"],
            "evidence": sorted({f"{s['cite']}, {s['read']}" for s in one["sources"]}),
            "consequence": finding["consequence"], "confidence": finding["confidence"],
            "action": advice["action"], "page": advice["page"],
            "proposal": second["should_say"] or advice["proposal"],
        }), FINDINGS_JSONL, UNION))
    return ops


def recorded(outcome, rows):
    """({finding: its row}, the cycle's id) when every finding of this very review is
    already in the ledger, else (None, "")."""
    row_of, cycle = {}, ""
    for finding in outcome["findings"]:
        row, _ = matching(rows, finding)
        want = _review(outcome, finding, "", "")
        same = [r["cycle"] for r in row["reviews"] if {**r, "cycle": "", "day": ""} == want] \
            if row else []
        if not same:
            return None, ""
        row_of[finding["id"]], cycle = row, same[-1]
    return (row_of, cycle) if row_of else (None, "")


def updates(memory, outcome, rows, day, cost=None):
    """(the ledger ops for one reviewed outcome, its cycle's id). Only a review a
    second reader has judged is remembered. One already recorded gains only its
    lookup's answers."""
    if not outcome["reviewer"]:
        raise Refused("only a review with a second reading is recorded")
    cycle = f"{outcome['topic']}@{day}-{outcome['fingerprint'][:6]}"
    row_of, known = recorded(outcome, rows)
    if known:
        return answered(outcome, row_of, known, day), known
    ops, named, row_of = [], {}, {}
    for finding in outcome["findings"]:
        row, _ = matching(rows, finding)
        review = _review(outcome, finding, cycle, day)
        new = _more(row, review) if row else {
            KEY: finding_id(outcome["topic"], finding["kind"], finding["says"]),
            "version": VERSION, "topic": outcome["topic"], "kind": finding["kind"],
            "says": finding["says"], "reviews": [review], "rulings": [],
        }
        if new[KEY] in named:
            raise Refused(f"{finding['id']}: two findings are about the same words: join them")
        named[new[KEY]] = finding["decision"]
        row_of[finding["id"]] = new
        ops.append(shared.op(new, FINDINGS_JSONL, UNION))
    ops.append(shared.op({
        KEY: cycle, "version": VERSION, "topic": outcome["topic"],
        "question": outcome["question"], "day": day, "commit": outcome["commit"],
        "fingerprint": outcome["fingerprint"],
        "basis": memory_reader.basis_print(memory, outcome["topic"]),
        "author": outcome["author"], "reviewer": outcome["reviewer"], "read": outcome["read"],
        "claims": [{"says": c["says"], "support": c["support"], "held": bool(c["held"]),
                    "verdict": c["second"]["verdict"]} for c in outcome["claims"]],
        "findings": named, "missed": outcome["missed"], "unchecked": outcome["unchecked"],
        "left_out": outcome["left_out"], "cost": cost,
    }, CYCLES_JSONL, ()))
    return ops + answered(outcome, row_of, cycle, day), cycle


def write(mind, ops, save=True):
    """Put the ops in this Mind checkout, all or none."""
    for keep in (False, True) if save else (False,):
        for ledger, (valid, union) in LEDGERS.items():
            shared.write(mind, ledger, [op["row"] for op in ops if op["path"] == ledger],
                         valid, union, save=keep)


def ruling_op(row, ruling, words, source, day=None, gh=None):
    """The op that adds the human's ruling, in their own words, or None when that
    ruling is already the last one."""
    if ruling not in RULINGS:
        raise Refused(f"the ruling must be one of {', '.join(RULINGS)}")
    day, chat = statement(words, source, day, gh)
    latest = row["reviews"][-1]
    if ruling == "accept" and latest["decision"] != "recommend":
        raise Refused("the latest review recommends nothing to accept")
    new = {
        "ruling": ruling, "words": words.strip(), "source": source.strip(), "day": day,
        "review": digest(latest),
        "seen": sorted({e for r in row["reviews"] for e in r["evidence"]}),
    }
    if new in row["rulings"][-1:]:
        return None
    refuse_repeat(row, new, chat)
    return shared.op({KEY: row[KEY], "rulings": [new]}, FINDINGS_JSONL, UNION)


def result_op(row, result, source, gh=None):
    """The op that says what became of an accepted finding, or None when it is recorded.
    GitHub says whether the pull request was merged, and when."""
    if not row["rulings"] or row["rulings"][-1]["ruling"] != "accept":
        raise Refused("it was not accepted, so nothing can have come of it")
    ruling = row["rulings"][-1]
    of = digest(ruling)
    shipped = {r["source"]: r["day"] for r in row.get("results", ())
               if r["ruling"] == of and r["result"] == "shipped"}
    if result == "reversed" and not shipped:
        raise Refused("only shipped work can be reversed")
    if result == "reversed" and source in shipped:
        raise Refused("that pull request shipped it: give the one that reversed it")
    if result == "abandoned" and shipped:
        raise Refused("it has shipped, so it was not abandoned")
    new = {"result": result, "source": source,
           "day": shared.closed_pull(source, merged=result != "abandoned", gh=gh), "ruling": of}
    if new in row.get("results", ()):
        return None
    if result == "reversed" and new["day"] < max(shipped.values()):
        raise Refused(f"it was merged on {new['day']}, before the work shipped")
    # The human's day and GitHub's can differ by one.
    if _dt.date.fromisoformat(new["day"]) < (_dt.date.fromisoformat(ruling["day"])
                                             - _dt.timedelta(days=1)):
        raise Refused(f"it was closed on {new['day']}, before the ruling of {ruling['day']}")
    return shared.op({KEY: row[KEY], "results": [new]}, FINDINGS_JSONL, UNION)


def today():
    return _dt.datetime.now(_dt.timezone.utc).date().isoformat()
