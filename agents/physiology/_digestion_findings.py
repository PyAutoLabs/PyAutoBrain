"""Remember what Digestion looked at, what was decided and what came of it.

Two files in the Mind, one JSON line each, written by the functions Remodelling's ledger
uses. `batches/digestion/findings.jsonl` has a line per subject, whose `reviews`,
`rulings` and `results` only grow. Its state is worked out from them and never stored.
`batches/digestion/cycles.jsonl` has a line per cycle, so that one which found nothing
is remembered too.

A recorded subject is not raised again while its evidence is the same. `moved` says what
changed. Unknown is null.

`--write` changes those two files and commits nothing.
"""

import json
import re
import subprocess
from pathlib import Path

import _remodelling_findings as ledger
import process_adaptation as pa
from _digestion_assessment import ACT, EFFECTS, OUTCOMES, judge
from _digestion_evidence import inspect, same
from _remodelling_findings import KEY, STATES, Refused, digest

FINDINGS_JSONL = "batches/digestion/findings.jsonl"
CYCLES_JSONL = "batches/digestion/cycles.jsonl"
VERSION = 1
LINKS = ("reviews", "rulings", "results")
FIELDS = {KEY, "version", "repo", "path", "kind", *LINKS}
REVIEW = {"reviewer", "area", "tip", "day", "outcome", "held", "origin", "searched",
          "evidence", "judgement"}
EVIDENCE = ("signal", "body", "seen_in", "cautions")
#: A ruling may also have an `outcome`, when the human chose another than the review's.
RULING = {"ruling", "words", "source", "day", "review"}
RESULT = {"result", "source", "day", "measured"}
#: What became of approved work. `reversed` is a removal that was later undone.
RESULTS = ("shipped", "abandoned", "reversed")
CYCLE = {KEY, "version", "repo", "area", "tip", "day", "reviewer", "files", "leads", "judged",
         "recommended", "unassessed", "not_searched"}
_PULL = re.compile(r"https://github\.com/([\w.-]+/[\w.-]+)/pull/(\d+)")


def validate(row):
    """Problems with one whole row, none when it may be written."""
    if not isinstance(row, dict) or set(row) != FIELDS or row["version"] != VERSION:
        return ["not a Digestion finding of this version"]
    checks = {
        KEY: isinstance(row[KEY], str) and row[KEY].startswith(f"{row['repo']}:"),
        "reviews": isinstance(row["reviews"], list) and row["reviews"] and all(
            isinstance(r, dict) and set(r) == REVIEW and r["outcome"] in OUTCOMES
            and isinstance(r["evidence"], dict) and set(r["evidence"]) == set(EVIDENCE)
            and isinstance(r["searched"], list) for r in row["reviews"]),
        "rulings": isinstance(row["rulings"], list) and all(
            isinstance(r, dict) and set(r) - {"outcome"} == RULING and r["ruling"] in STATES
            and ("outcome" not in r or (r["ruling"] == "approve" and r["outcome"] in ACT))
            and str(r["words"]).strip() for r in row["rulings"]),
        "results": isinstance(row["results"], list) and all(
            isinstance(r, dict) and set(r) == RESULT and r["result"] in RESULTS
            and isinstance(r["measured"], dict) and set(r["measured"]) <= set(EFFECTS)
            for r in row["results"]),
    }
    return [f"bad {field}" for field, ok in checks.items() if not ok]


def validate_cycle(row):
    ok = isinstance(row, dict) and set(row) == CYCLE and row["version"] == VERSION
    return [] if ok else ["not a Digestion cycle of this version"]


def load(mind, ref=None):
    return ledger.load(mind, ref, FINDINGS_JSONL, validate)


def cycles(mind, ref=None):
    return ledger.load(mind, ref, CYCLES_JSONL, validate_cycle)


# --- what a row says -----------------------------------------------------------


def moved(review, lead, searched):
    """What changed since `review`, by comparing only repositories searched both times.
    A repository searched for the first time counts when it mentions the subject."""
    old, reasons = review["evidence"], []
    if old["body"] != lead["body"]:
        reasons.append("its code changed")

    def repo(entry):
        return entry.split(" ", 1)[1].split(":", 1)[0]

    before, now = set(old["seen_in"]), set(lead["seen_in"])
    gone = sorted(e for e in before - now if repo(e) in searched)
    if now - before:
        reasons.append("new mentions: " + ", ".join(sorted(now - before)[:3]))
    if gone:
        reasons.append("mentions gone: " + ", ".join(gone[:3]))
    passed = sorted(set(old["cautions"]) - set(lead["cautions"]) - (
        {"named-in-string", "named-in-config", "tested", "open-in-mind"}))
    if passed:
        reasons.append("no longer true: " + ", ".join(passed))
    return reasons


def state(row):
    """`noted` when it stays, `open-question`, `awaiting-ruling`, `approved`, `deferred` or
    `declined` for the last ruling, `reopened` when a later review found the evidence had
    changed, or what became of the work: `shipped`, `abandoned` or `reversed`."""
    latest = row["reviews"][-1]
    if row["results"]:
        return row["results"][-1]["result"]
    if row["rulings"]:
        last = row["rulings"][-1]
        ruled = next((r for r in row["reviews"] if digest(r) == last["review"]), None)
        fresh = ruled and moved(ruled, latest["evidence"], latest["searched"])
        return "reopened" if fresh else STATES[last["ruling"]]
    return ("awaiting-ruling" if latest["outcome"] in ACT else
            "open-question" if latest["outcome"] == "investigate" else "noted")


def known(rows, evidence):
    """{lead id: {state, outcome, reason}} for leads recorded before and unchanged since.
    A lead whose evidence moved is not here: it is worth another look. Nor is one that
    was held back and has no ruling, once a repository can be searched that could not be
    then."""
    out = {}
    for lead in evidence["leads"]:
        row = rows.get(lead["id"])
        latest = row["reviews"][-1] if row else None
        if latest and latest["held"] and not row["rulings"] and (
                set(evidence["searched"]) - set(latest["searched"])):
            continue
        if latest and not moved(latest, lead, evidence["searched"]):
            out[lead["id"]] = {"state": state(row), "outcome": latest["outcome"],
                               "reason": latest["judgement"]["reason"]}
    return out


def remodelling(mind, evidence):
    """{lead id: Remodelling finding} for copies that process already has on record."""
    rows = ledger.load(mind).values()
    out = {}
    for lead in evidence["leads"]:
        places = {place[0] for place in lead.get("places", ())}
        found = [r for r in rows if r["library"] == evidence["repo"]
                 and len(places) > 1 and set(r["paths"]) <= places]
        if found:
            out[lead["id"]] = f"{found[0][KEY]} ({ledger.state(found[0])})"
    return out


# --- recording -----------------------------------------------------------------


def updates(mind, repo, evidence, assessment, rows):
    """(upsert rows for the findings, the cycle's row). The evidence is gathered again at
    the same commits, so an edited report cannot be recorded."""
    outcome = judge(repo, evidence, assessment)
    if ledger.is_ancestor(repo, evidence["tip"], "origin/main") is not True:
        raise Refused("the inspected commit is not on origin/main: only record what is")
    again = inspect(mind, evidence["repo"], evidence["area"], evidence["tip"],
                    evidence["searched"], evidence["limits"])
    if not same(evidence, again):
        raise Refused("inspecting again does not give this evidence: run `inspect` again")
    new, judged = [], {}  # an area may be judged in parts, so count its earlier ones too
    for key, row in rows.items():
        for review in row["reviews"]:
            if (row["repo"], review["area"], review["tip"]) == (
                    outcome["repo"], outcome["area"], outcome["tip"]):
                judged[key] = review["outcome"]
    judged.update({f["lead"]["id"]: f["outcome"] for f in outcome["findings"]})
    for finding in outcome["findings"]:
        lead = finding["lead"]
        review = {
            "reviewer": outcome["reviewer"], "area": outcome["area"], "tip": outcome["tip"],
            "day": outcome["day"], "outcome": finding["outcome"], "held": finding["held"],
            "origin": finding["origin"], "searched": sorted(outcome["searched"]),
            "evidence": {key: lead[key] for key in EVIDENCE},
            "judgement": finding["judgement"]}
        old = rows.get(lead["id"])
        if old is None:
            new.append({KEY: lead["id"], "version": VERSION, "repo": outcome["repo"],
                        "path": lead["path"], "kind": lead["kind"], "reviews": [review],
                        "rulings": [], "results": []})
        elif review not in old["reviews"]:
            if ledger.is_ancestor(repo, old["reviews"][-1]["tip"], outcome["tip"]) is not True:
                raise Refused(f"{lead['id']} was reviewed at a later commit")
            new.append({KEY: lead["id"], "reviews": [review]})
    cycle = {
        KEY: f"{outcome['repo']}:{outcome['area']}@{outcome['tip'][:12]}", "version": VERSION,
        **{key: outcome[key] for key in ("repo", "area", "tip", "day", "reviewer", "files",
                                         "not_searched")},
        "leads": len({lead["id"] for lead in evidence["leads"]} | set(judged)),
        "judged": len(judged), "recommended": sum(o in ACT for o in judged.values()),
        "unassessed": len(set(outcome["unassessed"]) - set(judged))}
    return new, cycle


def record(mind, repo, evidence, assessment, save=False):
    new, cycle = updates(mind, repo, evidence, assessment, load(mind))
    cycles(mind)  # refuse before writing either when one cannot be read
    ledger.write(mind, FINDINGS_JSONL, new, validate, LINKS, save)
    ledger.write(mind, CYCLES_JSONL, [cycle], validate_cycle, (), save)
    return new, cycle


def ruling_update(row, ruling, words, source, day=None, gh=None, outcome=None):
    """The upsert row that adds the human's ruling, in their own words. `outcome` is the
    change they chose when it is not the one the review stands by, as when they answer an
    open question. The checks hold back a reviewer, never the human."""
    if ruling not in STATES:
        raise Refused(f"the ruling must be one of {', '.join(STATES)}")
    if outcome and (ruling != "approve" or outcome not in ACT):
        raise Refused(f"only an approval has an outcome, one of {', '.join(ACT)}")
    latest = row["reviews"][-1]
    if ruling == "approve" and not outcome and latest["outcome"] not in ACT:
        raise Refused("the latest review recommends no change to approve. If the human chose "
                      "one, give it as the outcome")
    day, chat = ledger.statement(words, source, day, gh)
    new = {"ruling": ruling, "words": words.strip(), "source": source.strip(), "day": day,
           "review": digest(latest)}
    if outcome and outcome != latest["outcome"]:
        new["outcome"] = outcome
    if new in row["rulings"][-1:]:
        return None
    ledger.refuse_repeat(row, new, chat)
    return {KEY: row[KEY], "rulings": [new]}


def approved_outcome(row):
    """What the last ruling approved: the human's own choice, or the review's outcome."""
    return row["rulings"][-1].get("outcome") or row["reviews"][-1]["outcome"]


def unsettled(review):
    """What a review left open, for whoever goes ahead without it."""
    return [*review["held"], *(u for u in review["judgement"]["unknowns"]
                              if not any(u in reason for reason in review["held"]))]


def result_update(row, result, source, measured, gh=None):
    """The upsert row that says what became of approved work. GitHub says whether the
    pull request was merged and when; `reversed` names the one that undid the work."""
    if result not in RESULTS:
        raise Refused(f"the result must be one of {', '.join(RESULTS)}")
    if not any(r["ruling"] == "approve" for r in row["rulings"]):
        raise Refused("nothing was approved, so nothing can have come of it")
    if result == "reversed" and not any(r["result"] == "shipped" for r in row["results"]):
        raise Refused("only shipped work can be reversed")
    match = _PULL.fullmatch(source)
    if not match:
        raise Refused("the source must be the pull request's URL")
    try:
        done = (gh or pa._gh_run)(["api", f"repos/{match[1]}/pulls/{match[2]}"])
        pull = json.loads(done.stdout) if done.returncode == 0 else {}
    except (OSError, ValueError, subprocess.SubprocessError):
        pull = {}
    if pull.get("state") != "closed" or pull.get("merged") is not (result != "abandoned"):
        raise Refused(f"GitHub does not say that {source} was "
                      + ("closed unmerged" if result == "abandoned" else "merged"))
    new = {"result": result, "source": source, "day": pull["closed_at"][:10],
           "measured": measured}
    return None if new in row["results"] else {KEY: row[KEY], "results": [new]}


def measurement(text):
    """`kind: before -> after unit (how)` as one measured effect."""
    match = re.fullmatch(
        r"([\w-]+): *(-?[\d.]+) *-> *(-?[\d.]+) *([^()]*?) *\((.+)\)", text.strip())
    if not match or match[1] not in EFFECTS:
        raise Refused("write a measurement as `kind: before -> after unit (how it was "
                      f"measured)`, with kind one of {', '.join(EFFECTS)}")
    return match[1], {"before": float(match[2]), "after": float(match[3]),
                      "unit": match[4], "how": match[5]}


# --- how Digestion is doing ------------------------------------------------------


def measures(rows, seen):
    """Counts that say whether Digestion helps. There is no total of lines or files
    deleted, and a rate with nothing behind it is null."""
    rows = list(rows.values())
    states = [state(row) for row in rows]
    # Only a ruling on a recommendation says whether the recommendation was right.
    ruled = [row["rulings"][-1]["ruling"] for row in rows if row["rulings"]
             and any(digest(r) == row["rulings"][-1]["review"] and r["outcome"] in ACT
                     for r in row["reviews"])]
    shipped = [row for row in rows if any(r["result"] == "shipped" for r in row["results"])]
    undone = [row for row in shipped if row["results"][-1]["result"] == "reversed"]
    settled = ruled.count("approve") + ruled.count("decline")
    effects = {}
    for row in shipped:
        if row not in undone:
            for kind, value in row["results"][-1]["measured"].items():
                effects.setdefault(kind, []).append({"subject": row[KEY], **value})
    return {
        "cycles": len(seen),
        "cycles_recommending_nothing": sum(not c["recommended"] for c in seen.values()),
        "subjects_reviewed": len(rows),
        "outcomes": {o: sum(r["reviews"][-1]["outcome"] == o for r in rows) for o in OUTCOMES},
        "held_back": sum(bool(r["reviews"][-1]["held"]) for r in rows),
        "states": {s: states.count(s) for s in dict.fromkeys(states)},
        "human_chose_otherwise": sum("outcome" in row["rulings"][-1] for row in rows
                                     if row["rulings"]),
        "false_positive_rate": ruled.count("decline") / settled if settled else None,
        "shipped": len(shipped), "reversed": len(undone),
        "reversal_rate": len(undone) / len(shipped) if shipped else None,
        "shipped_without_measurement": sum(
            not row["results"][-1]["measured"] for row in shipped if row not in undone),
        "measured": effects,
    }


def checkout(mind, name):
    from process_remodelling import checkout_reason

    why, repo = checkout_reason(Path(mind), name)
    if why:
        raise Refused(why)
    return repo
