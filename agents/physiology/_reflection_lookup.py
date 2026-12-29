"""Ask published papers about what a Reflection review could not settle.

A review sees only what Memory holds. The last step of a cycle takes its open findings, such
as a contradiction whose conditions nobody gives, to the papers themselves. One session
looks and answers, another judges the answers, and this script checks both: a quotation
must be in the paper that was fetched, and two passages are compatible only when the
conditions found for them say so.

An answer is still a proposal. No paper joins Memory or a reading list through it.
"""

import json

import _reflection_papers as papers
from _checks import fields, is_text, require, texts
from _consolidation import contains, validate_limit
from _reflection_check import (
    ACTIONS, BEARS, EDIT, PAGE, READ, ROUTES, VERDICTS, optional, read_comparison, rows)
from _reflection_memory import cited, flat

FINDINGS = 4
ANSWERS = ("answered", "partly", "not found")
OPEN = ("unsupported", "speculative", "outdated", "open-question", "narrow-sources")
ASKS = ("read-paper", "investigate", "add-evidence")

LOOKUP = {"reader", "topic", "fingerprint", "answers", "unchecked"}
ANSWER = {"finding", "answer", "sources", "sides", "looked_for", "infers", "unknown",
          "recommendation"}
SOURCE = {"paper", "quote", "bears"}
SIDE = {"conditions", "paper", "quote"}
ADVICE = {"action", "page", "proposal"}
SECOND = {"reviewer", "topic", "fingerprint", "verdicts", "unchecked"}
VERDICT = {"finding", "verdict", "reason", "should_say"}
BASIS = "what a paper says, read for this lookup"


def open_findings(outcome):
    """The findings a paper could settle, most important first. One that was looked up
    lately, or that the human has ruled on, is left alone unless something new is cited."""
    out = []
    for one in outcome["findings"]:
        unsettled = one["comparison"] and one["comparison"]["found"]["reading"] != "compatible"
        if one["decision"] in ("recommend", "held") and not one["out_of_scope"] \
                and not one.get("leave") and (
            unsettled or one["kind"] in OPEN or one["recommendation"]["action"] in ASKS
            or one["recommendation"]["question"]
        ):
            out.append(one)
    return out[:FINDINGS]


def asked(memory, outcome, chosen=()):
    """What the reader is given: each open finding, and the public ids Memory already has
    for the papers it is about."""
    findings = {f["id"]: f for f in outcome["findings"]}
    unknown = sorted(set(chosen) - set(findings))
    require(not unknown, f"no such finding: {', '.join(unknown)}")
    require(len(chosen) <= FINDINGS, f"at most {FINDINGS} findings a lookup")
    picked = [findings[name] for name in chosen] or open_findings(outcome)
    outside = [f["id"] for f in picked if f["out_of_scope"]]
    require(not outside, f"out of scope, so not looked up: {', '.join(outside)}")
    require(picked, "every finding is settled by what Memory holds: nothing to look up")
    return {
        "topic": outcome["topic"], "fingerprint": outcome["fingerprint"],
        "chosen": list(chosen),
        "findings": [{
            **{k: f[k] for k in ("id", "kind", "says", "evidence", "comparison", "infers",
                                 "unknown", "recommendation")},
            "second_reader": f["second"], "papers_we_name": _ids(memory, outcome, f),
        } for f in picked],
    }


def _ids(memory, outcome, finding):
    """{bibliography key: arXiv id or DOI} for the papers a finding names."""
    said = " ".join([*(p["quote"] for p in finding["says"]), finding["infers"],
                     *finding["looked_for"], finding["recommendation"]["proposal"]])
    keys = {finding["recommendation"]["paper"], *(e["key"] for e in finding["evidence"])}
    for author, year in cited(said):
        keys |= {key for key, paper in memory.papers.items()
                 if paper["year"] == year and paper["author"].startswith(author.casefold())}
    out = {}
    for key in sorted(filter(None, keys)):
        text = memory.papers.get(key, {}).get("text", "")
        for name in ("eprint", "arxivid", "doi"):
            _, found, rest = text.partition(f"\n{name} = {{")
            if not found:
                _, found, rest = text.partition(f"\n  {name} = {{")
            try:
                out[key] = papers.paper_id(rest.partition("}")[0])
                break
            except ValueError:
                continue
    return out


# --- shape -----------------------------------------------------------------------------


def validate(lookup, question, shelf):
    fields(lookup, LOOKUP, "lookup")
    require(is_text(lookup["reader"]), "lookup: reader is empty")
    for name in ("topic", "fingerprint"):
        require(lookup[name] == question[name], f"lookup: its {name} is another review's")
    texts(lookup["unchecked"], "lookup: unchecked", empty=True)
    wanted, seen = {f["id"]: f for f in question["findings"]}, set()
    for answer in rows(lookup["answers"], "lookup: answers", FINDINGS):
        fields(answer, ANSWER, "answer")
        name = answer["finding"]
        label = f"answer to {name}"
        require(is_text(name) and name in wanted, f"{label}: it was not asked")
        require(name not in seen, f"{label}: answered twice")
        seen.add(name)
        require(answer["answer"] in ANSWERS, f"{label}: answer must be one of {ANSWERS}")
        for source in rows(answer["sources"], f"{label}: sources"):
            fields(source, SOURCE, label)
            require(is_text(source["paper"]) and is_text(source["quote"]),
                    f"{label}: a source needs a paper and a quote")
            require(source["bears"] in BEARS, f"{label}: bears must be one of {BEARS}")
        if answer["sides"] is not None:
            require(wanted[name]["kind"] == "contradiction",
                    f"{label}: sides are for a contradiction")
            require(isinstance(answer["sides"], list) and len(answer["sides"]) == 2,
                    f"{label}: a contradiction has two sides")
            for side in answer["sides"]:
                fields(side, SIDE, label)
                require(isinstance(side["conditions"], dict),
                        f"{label}: conditions must be an object")
                for key, value in side["conditions"].items():
                    validate_limit(value, f"{label}: condition {key}")
                optional(side["paper"], f"{label}: paper")
                optional(side["quote"], f"{label}: quote")
                require((side["paper"] is None) == (side["quote"] is None),
                        f"{label}: a side's paper and quote go together")
        texts(answer["looked_for"], f"{label}: looked_for (what you searched and read)")
        require(is_text(answer["infers"]), f"{label}: say what you infer, apart from the quotes")
        texts(answer["unknown"], f"{label}: unknown", empty=True)
        advice = answer["recommendation"]
        fields(advice, ADVICE, f"{label}: recommendation")
        require(is_text(advice["action"]) and advice["action"] in ACTIONS
                and ACTIONS[advice["action"]] != READ,
                f"{label}: action must be one of "
                f"{tuple(a for a, kind in ACTIONS.items() if kind != READ)}")
        require(is_text(advice["proposal"]), f"{label}: proposal is empty")
        optional(advice["page"], f"{label}: page")
        require(ACTIONS[advice["action"]] != EDIT or advice["page"],
                f"{label}: {advice['action']} names the page to edit")
        require(advice["page"] is None or PAGE.fullmatch(advice["page"]),
                f"{label}: page must be a concepts, entities or sources page of PyAutoMemory")
    missing = sorted(set(wanted) - seen)
    require(not missing, f"lookup: no answer for {missing}. 'not found' is an answer")


def validate_second(second, lookup):
    fields(second, SECOND, "second reading of the lookup")
    require(is_text(second["reviewer"]), "second reading of the lookup: reviewer is empty")
    require(second["reviewer"].strip().casefold() != lookup["reader"].strip().casefold(),
            "second reading of the lookup: the reader cannot judge their own answers")
    for name in ("topic", "fingerprint"):
        require(second[name] == lookup[name],
                f"second reading of the lookup: its {name} is another review's")
    texts(second["unchecked"], "second reading of the lookup: unchecked", empty=True)
    found, given = {}, {a["finding"] for a in lookup["answers"]}
    for entry in rows(second["verdicts"], "second reading of the lookup: verdicts"):
        fields(entry, VERDICT, "verdict")
        name = entry["finding"]
        require(is_text(name) and name in given and name not in found,
                f"verdict on {name}: no such answer, or judged twice")
        require(entry["verdict"] in VERDICTS, f"verdict on {name}: must be one of {VERDICTS}")
        require(is_text(entry["reason"]), f"verdict on {name}: give a reason")
        require(is_text(entry["should_say"]) if entry["verdict"] == "narrow"
                else entry["should_say"] is None,
                f"verdict on {name}: should_say is the new wording for narrow, else null")
        found[name] = entry
    require(set(found) == given,
            f"second reading of the lookup: no verdict on {sorted(given - set(found))}")
    return found


# --- substance ---------------------------------------------------------------------------


def _quoted(shelf, paper, quote):
    """(why a quotation from a paper cannot stand or "", the paper)."""
    got = shelf.get(paper)
    if got is None:
        return f"{paper} was not fetched, so nothing can be quoted from it", None
    if not contains(quote, papers.said_in(got)):
        return f"not in {paper}: {quote!r}", got
    return "", got


def _strangers(memory, shelf, *text):
    """Papers named that neither Memory nor anything fetched knows."""
    said = flat("\n".join(papers.said_in(p) for p in shelf.values())).casefold()
    out = []
    for name in memory.unknown_papers(" ".join(filter(None, text))):
        author, _, year = name.casefold().rpartition(" ")
        ours = any(author and str(p["year"]) == year and
                   any(author in a.casefold() for a in p["authors"]) for p in shelf.values())
        fetched = any(name.casefold() in paper.casefold() for paper in shelf)
        if not (ours or fetched or (author and f"{author} et al. {year}" in said)
                or (author and f"{author} et al. ({year}" in said)):
            out.append(name)
    return out


def judge(memory, finding, answer, shelf, verdict):
    held, stands = [], []
    for source in answer["sources"]:
        fault, paper = _quoted(shelf, source["paper"], source["quote"])
        if fault:
            held.append(fault)
        else:
            stands.append({**source, "read": paper["read"], "cite": papers.citation(paper),
                           "url": paper["url"]})
    said, advice = answer["answer"], answer["recommendation"]
    bears = {source["bears"] for source in stands}
    if said == "not found" and answer["sources"]:
        held.append("called not found, but it quotes a paper: that is 'partly'")
    if said != "not found" and not stands:
        held.append(f"called {said}, but no quotation from a paper stands behind it")
    reading = None
    if finding["kind"] == "contradiction":
        if answer["sides"]:
            shown = 0
            for side in answer["sides"]:
                if side["paper"]:
                    fault, _ = _quoted(shelf, side["paper"], side["quote"])
                    held += [fault] if fault else []
                    shown += not fault
            reading = read_comparison({"sides": [
                {**side, "inferred": []} for side in answer["sides"]]})
            if said != "not found" and not shown:
                held.append("neither side's conditions come from a paper")
        if said == "answered" and (reading is None or reading["reading"] == "undetermined"):
            held.append("called answered, but the conditions given still do not settle "
                        "which passage holds: that is 'partly'")
    if advice["action"] == "correct" and not (
        bears & {"opposes", "narrows"} and (
            finding["kind"] != "contradiction" or reading and reading["reading"] == "genuine")
    ):
        held.append("a correction needs a paper that opposes or narrows the page"
                    + (", and two sides that really disagree"
                       if finding["kind"] == "contradiction" else ""))
    if advice["page"] and advice["page"] not in memory.pages:
        held.append(f"{advice['page']} does not exist")
    strange = _strangers(memory, shelf, answer["infers"], advice["proposal"], *answer["unknown"],
                         verdict and verdict["reason"], verdict and verdict["should_say"])
    if strange:
        held.append("names a paper that nobody fetched and Memory has no record of: "
                    + ", ".join(strange))
    decision = "unreviewed" if verdict is None else \
        "rejected" if verdict["verdict"] == "reject" else "held" if held else "recommend"
    return {
        **answer, "sources": stands, "reading": reading, "held": held, "second": verdict,
        "decision": "held" if held and verdict is None else decision,
        "basis": BASIS if stands else "a search that found nothing",
        "route": ROUTES[ACTIONS[advice["action"]]],
        "to_file": sorted({s["cite"] for s in stands if not _in_memory(memory, shelf[s["paper"]])}),
    }


def _in_memory(memory, paper):
    """Whether the bibliography already has it."""
    title = flat(paper["title"]).casefold()
    number = paper["id"].partition(":")[2].casefold()
    return any(number in known["text"] or title in flat(
        known["text"].replace("{", "").replace("}", "")) for known in memory.papers.values())


def check(memory, folder, outcome, question, lookup, second=None):
    """The answers, each with what holds it back."""
    shelf = papers.held(folder)
    require(question["fingerprint"] == outcome["fingerprint"],
            "the lookup was asked about another review: ask again")
    validate(lookup, question, shelf)
    verdicts = validate_second(second, lookup) if second is not None else {}
    findings = {f["id"]: f for f in outcome["findings"]}
    return {
        "reader": lookup["reader"], "reviewer": second["reviewer"] if second else None,
        "answers": [judge(memory, findings[a["finding"]], a, shelf, verdicts.get(a["finding"]))
                    for a in lookup["answers"]],
        "searches": papers.searches(folder), "web": papers.searches(folder, "web.json"),
        "fetched": [{"cite": papers.citation(p), "read": p["read"], "url": p["url"]}
                    for p in shelf.values()],
        "not_read": sorted({name for search in papers.searches(folder)
                            for name in search["found"]} - set(shelf)),
        "unchecked": [*lookup["unchecked"], *(second["unchecked"] if second else [])],
    }


def read(folder, name):
    path = folder / name
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None
