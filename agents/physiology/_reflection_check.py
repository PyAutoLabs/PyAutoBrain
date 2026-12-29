"""Hold a Reflection review to the evidence it read.

An author reads the pack `_reflection_memory.collect` made and writes down what Memory
claims, what the evidence bears and what is wrong or missing. A second reader who is
not the author judges each part. This script checks both against the pack.

It cannot tell whether the science is right. It can tell whether a quotation is on the
page, whether an entry says what a paper found or only its title, whether two passages
share their conditions, and whether a paper is one Memory knows. A review that goes
beyond any of these is held, with the reason. Missing evidence is reported as missing.
"""

import re

import _reflection_memory as memory_reader
from _checks import fields, is_text, require, texts
from _consolidation import apart, contains, validate_limit
from _reflection_memory import CLAIMS, PAGE

#: What a finding is about. The first group is understanding, the second is records.
SUBSTANTIVE = {
    "incorrect": "wrong as written",
    "contradiction": "two passages disagree",
    "unsupported": "stated without evidence that shows it",
    "overgeneralised": "stated more widely than was shown",
    "speculative": "a conjecture written as a result",
    "outdated": "newer evidence changes it",
    "narrow-sources": "rests on too few or too similar sources",
    "poorly-explained": "needed elsewhere and not explained",
    "missing-connection": "two ideas that bear on each other are not joined",
    "open-question": "an important question nobody has answered here",
}
STRUCTURAL = {
    "citation": "a missing, wrong or duplicated citation",
    "record": "an incomplete link or record",
}
KINDS = {**SUBSTANTIVE, **STRUCTURAL}

ABOUT = ("knowledge", "software", "project")
PRESENTED = ("fact", "qualified", "open")
#: How far the evidence in the pack carries a claim. "not shown" says nothing about
#: whether the claim is true.
SUPPORT = ("supported", "partly", "not shown", "opposed")
BEARS = ("supports", "narrows", "opposes")
LEVELS = ("high", "medium", "low")
READINGS = ("genuine", "compatible", "undetermined")
VERDICTS = ("keep", "narrow", "reject")

EDIT, EVIDENCE, READ, PERSON, NOTHING = (
    "edit", "evidence", "read", "person", "nothing")
ACTIONS = {
    "clarify": EDIT, "narrow": EDIT, "mark-uncertain": EDIT, "improve-page": EDIT,
    "connect": EDIT, "correct": EDIT, "add-evidence": EVIDENCE, "read-paper": READ,
    "investigate": PERSON, "retain": NOTHING,
}
#: Where each recommendation goes next. Reflection takes none of these steps itself.
ROUTES = {
    EDIT: "A human accepts the wording. The page is then edited in a PyAutoMemory pull "
          "request, with a line in the sub-wiki's log.md.",
    EVIDENCE: "Someone reads the paper and upgrades its source entry, as "
              "PyAutoMemory/bibliography/README.md describes.",
    READ: "A human decides whether to read it. A new paper joins reading-queue.md only "
          "when they add it.",
    PERSON: "A human who knows the subject. Reflection does not do the research.",
    NOTHING: "Nothing to do. It is recorded so that it is not raised again.",
}

REVIEW = {"author", "topic", "fingerprint", "opened", "claims", "findings", "unchecked"}
SAYS = {"page", "quote"}
CLAIM = {"id", "says", "about", "presented", "support", "evidence", "derivation",
         "assumptions", "infers", "unknown"}
FINDING = {"id", "kind", "claims", "says", "evidence", "derivation", "comparison",
           "looked_for", "infers", "unknown", "consequence", "confidence", "recommendation"}
CITED = {"page", "entry", "quote", "bears"}
SIDE = {"says", "quote", "page", "conditions", "inferred"}
RECOMMENDATION = {"action", "page", "proposal", "paper", "question"}
SECOND = {"reviewer", "topic", "fingerprint", "verdicts", "missed", "unchecked"}
VERDICT = {"id", "verdict", "reason", "should_say", "reworked"}
_ID = re.compile(r"[a-z0-9][a-z0-9-]*")


def optional(value, label):
    require(value is None or is_text(value), f"{label} is text, or null when there is none")


def rows(value, label, limit=None):
    require(isinstance(value, list), f"{label} must be a list")
    require(limit is None or len(value) <= limit, f"{label}: more than the budget of {limit}")
    return value


# --- shape: a malformed review is refused whole ------------------------------------


def validate_passages(passages, label):
    require(rows(passages, label), f"{label}: quote what Memory says")
    for passage in passages:
        fields(passage, SAYS, label)
        require(is_text(passage["quote"]), f"{label}: a quote is empty")
        require(is_text(passage["page"]) and PAGE.fullmatch(passage["page"]),
                f"{label}: {passage['page']!r} is not a concepts, entities or sources page "
                "of PyAutoMemory, the only place this process reads")


def validate_evidence(evidence, label):
    for seen in rows(evidence, label):
        fields(seen, CITED, label)
        require(all(is_text(seen[name]) for name in ("page", "entry", "quote")),
                f"{label}: page, entry and quote are required")
        require(PAGE.fullmatch(seen["page"]) and "/sources/" in seen["page"],
                f"{label}: evidence comes from a sources page of PyAutoMemory, "
                f"not {seen['page']!r}")
        require(seen["bears"] in BEARS, f"{label}: bears must be one of {BEARS}")


def validate_comparison(comparison, label):
    fields(comparison, ("sides", "reading", "why"), label)
    require(isinstance(comparison["sides"], list) and len(comparison["sides"]) == 2,
            f"{label}: a comparison has two sides")
    for side in comparison["sides"]:
        fields(side, SIDE, label)
        require(is_text(side["says"]), f"{label}: say what each side holds")
        validate_passages([{"page": side["page"], "quote": side["quote"]}], label)
        require(isinstance(side["conditions"], dict), f"{label}: conditions must be an object")
        for name, value in side["conditions"].items():
            require(is_text(name), f"{label}: a condition has no name")
            validate_limit(value, f"{label}: condition {name}")
        texts(side["inferred"], f"{label}: inferred", empty=True)
        require(set(side["inferred"]) <= set(side["conditions"]),
                f"{label}: inferred names conditions the side does not give")
    require(comparison["reading"] in READINGS, f"{label}: reading must be one of {READINGS}")
    require(is_text(comparison["why"]), f"{label}: say why")


def validate_review(review, pack):
    budget = pack["budget"]
    fields(review, REVIEW, "review")
    require(is_text(review["author"]), "review: author is empty")
    require(review["topic"] == pack["topic"], "review: it is about another topic")
    require(review["fingerprint"] == pack["fingerprint"],
            "review: Memory or the pack has changed since it was written: collect again")
    texts(review["opened"], "review: opened", empty=True)
    require(len(set(review["opened"])) <= budget["follow"],
            f"review: opened more than the budget of {budget['follow']} further pages")
    outside = sorted(set(review["opened"]) - set(pack["may_open"]))
    require(not outside, f"review: opened pages the pack does not offer: {outside}")
    texts(review["unchecked"], "review: unchecked", empty=True)
    ids = set()
    for claim in rows(review["claims"], "claims", budget["claims"]):
        label = f"claim {claim.get('id') if isinstance(claim, dict) else claim!r}"
        fields(claim, CLAIM, label)
        _new_id(claim["id"], ids, label)
        validate_passages(claim["says"], f"{label}: says")
        require(claim["about"] in ABOUT, f"{label}: about must be one of {ABOUT}")
        require(claim["presented"] in PRESENTED, f"{label}: presented must be one of {PRESENTED}")
        require(claim["support"] in SUPPORT, f"{label}: support must be one of {SUPPORT}")
        validate_evidence(claim["evidence"], f"{label}: evidence")
        optional(claim["derivation"], f"{label}: derivation")
        texts(claim["assumptions"], f"{label}: assumptions", empty=True)
        require(is_text(claim["infers"]), f"{label}: say what you infer, apart from the quotes")
        texts(claim["unknown"], f"{label}: unknown", empty=True)
    require(review["claims"], "review: no claims. Say first what Memory holds")
    claims = set(ids)
    for finding in rows(review["findings"], "findings", budget["findings"]):
        label = f"finding {finding.get('id') if isinstance(finding, dict) else finding!r}"
        fields(finding, FINDING, label)
        _new_id(finding["id"], ids, label)
        require(finding["kind"] in tuple(KINDS), f"{label}: kind must be one of {tuple(KINDS)}")
        texts(finding["claims"], f"{label}: claims", empty=finding["kind"] in STRUCTURAL)
        require(set(finding["claims"]) <= claims, f"{label}: names a claim that is not listed")
        validate_passages(finding["says"], f"{label}: says")
        validate_evidence(finding["evidence"], f"{label}: evidence")
        optional(finding["derivation"], f"{label}: derivation")
        require((finding["comparison"] is not None) == (finding["kind"] == "contradiction"),
                f"{label}: a contradiction, and nothing else, has a comparison")
        if finding["comparison"] is not None:
            validate_comparison(finding["comparison"], f"{label}: comparison")
        texts(finding["looked_for"], f"{label}: looked_for (what would overturn this, "
              "where you looked, and what you found)")
        require(is_text(finding["infers"]), f"{label}: say what you infer, apart from the quotes")
        texts(finding["unknown"], f"{label}: unknown", empty=True)
        for name in ("consequence", "confidence"):
            require(finding[name] in LEVELS, f"{label}: {name} must be one of {LEVELS}")
        advice = finding["recommendation"]
        fields(advice, RECOMMENDATION, f"{label}: recommendation")
        require(advice["action"] in tuple(ACTIONS), f"{label}: action must be one of {tuple(ACTIONS)}")
        require(is_text(advice["proposal"]), f"{label}: proposal is empty")
        for name in ("page", "paper", "question"):
            optional(advice[name], f"{label}: {name}")
        require(ACTIONS[advice["action"]] != EDIT or advice["page"],
                f"{label}: {advice['action']} names the page to edit")
        require(advice["page"] is None or PAGE.fullmatch(advice["page"]),
                f"{label}: page must be a concepts, entities or sources page of PyAutoMemory")
        require((advice["paper"] is not None) == (advice["action"] == "read-paper"),
                f"{label}: paper goes with read-paper, and with nothing else")
        require(advice["action"] != "investigate" or advice["question"],
                f"{label}: investigate needs the question to answer")


def _new_id(value, seen, label):
    require(is_text(value) and _ID.fullmatch(value), f"{label}: id must be short, such as c1")
    require(value not in seen, f"{label}: the id is used twice")
    seen.add(value)


def validate_second(second, review):
    fields(second, SECOND, "second reading")
    require(is_text(second["reviewer"]), "second reading: reviewer is empty")
    require(second["reviewer"].strip().casefold() != review["author"].strip().casefold(),
            "second reading: the author cannot judge their own review")
    for name in ("topic", "fingerprint"):
        require(second[name] == review[name], f"second reading: its {name} is another review's")
    for name in ("missed", "unchecked"):
        texts(second[name], f"second reading: {name}", empty=True)
    found = {}
    parts = {part["id"]: part for part in (*review["claims"], *review["findings"])}
    for entry in rows(second["verdicts"], "second reading: verdicts"):
        fields(entry, VERDICT, "verdict")
        label = f"verdict on {entry['id']}"
        require(is_text(entry["id"]) and entry["id"] in parts, f"{label}: no such claim or finding")
        require(entry["id"] not in found, f"{label}: judged twice")
        require(entry["verdict"] in VERDICTS, f"{label}: must be one of {VERDICTS}")
        require(is_text(entry["reason"]), f"{label}: give a reason")
        require(is_text(entry["should_say"]) if entry["verdict"] == "narrow"
                else entry["should_say"] is None,
                f"{label}: should_say is the new wording for narrow, and null otherwise")
        optional(entry["reworked"], f"{label}: reworked")
        require(not parts[entry["id"]]["derivation"] or is_text(entry["reworked"]),
                f"{label}: it rests on a derivation, so work it through yourself in `reworked`")
        found[entry["id"]] = entry
    missing = sorted(set(parts) - set(found))
    require(not missing, f"second reading: no verdict on {missing}")
    return found


# --- substance: a part that goes too far is held, with the reason -------------------


class Bench:
    """The pack and the Memory it came from, for checking quotations."""

    def __init__(self, memory, pack, opened, projects=()):
        self.memory, self.pack, self.projects = memory, pack, projects
        self.pages = {page["page"]: page["text"] for page in pack["pages"]}
        self.pages.update({page: memory.pages[page] for page in opened})
        self.entries = {(e["page"], e["entry"]): e for e in pack["entries"]}
        self.mentions = {}
        for seen in pack["mentions"]:
            self.mentions.setdefault(seen["page"], []).append(seen["text"])

    def quote(self, passage):
        """Why a quotation cannot stand, or ""."""
        page, quote = passage["page"], passage["quote"]
        if page in self.pages:
            texts_read = [self.pages[page]]
        else:
            texts_read = [*self.mentions.get(page, []),
                          *(e["entry"] + "\n" + e["text"] for (p, _), e in self.entries.items()
                            if p == page)]
        if not texts_read:
            return f"{page} was quoted but not read"
        if any(contains(quote, text) for text in texts_read):
            return ""
        return f"not in {page}: {quote!r}"

    def cited(self, seen):
        """(why a piece of evidence cannot stand or "", the entry)."""
        entry = self.entries.get((seen["page"], seen["entry"]))
        if entry is None:
            return f"no entry {seen['entry']!r} was read in {seen['page']}", None
        if not contains(seen["quote"], entry["text"]):
            return f"not in the entry {seen['entry']!r}: {seen['quote']!r}", entry
        if entry["grade"] == CLAIMS:
            if seen["bears"] == "narrows" or any(
                contains(seen["quote"], claim) for claim in entry["claims"]
            ):
                return "", entry
            return (f"{seen['entry']!r} is quoted outside what it says the paper supports", entry)
        return (f"{seen['entry']!r} cannot show this: it "
                f"{memory_reader.GRADES[entry['grade']]}", entry)

    def strangers(self, *text):
        """Papers named in the reviewer's own words that Memory does not know."""
        return self.memory.unknown_papers(" ".join(filter(None, text)))

    def private(self, passages):
        """Science projects named in the quoted text."""
        said = " ".join(p["quote"] for p in passages).casefold()
        return [name for name in self.projects
                if re.search(rf"(?<![\w-]){re.escape(name)}(?![\w-])", said)]


def read_comparison(comparison):
    """What the two sides' stated conditions show, whatever the author thinks."""
    first, second = (side["conditions"] for side in comparison["sides"])
    shared = sorted(first.keys() & second.keys())
    separating = [name for name in shared if apart(name, first[name], second[name])]
    once = sorted(first.keys() ^ second.keys())
    unstated = {name for side in comparison["sides"] for name in side["inferred"]}
    return {
        "reading": "compatible" if separating else "undetermined" if once or not shared
        else "genuine",
        "separated_by": separating,
        "given_once": once,
        "not_on_the_page": sorted(unstated),
    }


def check_part(bench, part):
    """(faults common to claims and findings, the evidence that stands)."""
    held = list(filter(None, map(bench.quote, part["says"])))
    stands = []
    for seen in part["evidence"]:
        fault, entry = bench.cited(seen)
        if fault:
            held.append(fault)
        else:
            stands.append({**seen, "key": entry["key"], "year": entry["year"]})
    strange = bench.strangers(part["infers"], part["derivation"], *part["unknown"])
    if strange:
        held.append("names a paper Memory has no record of: " + ", ".join(strange))
    return held, stands


def check_claim(bench, claim):
    held, stands = check_part(bench, claim)
    bears = {seen["bears"] for seen in stands}
    support = claim["support"]
    if support in ("supported", "partly") and not ({"supports", "narrows"} & bears
                                                    or claim["derivation"]):
        held.append(f"called {support}, but nothing read says so: that is 'not shown'")
    if support == "supported" and bears & {"narrows", "opposes"}:
        held.append("called supported, but its own evidence narrows or opposes it")
    if support == "opposed" and "opposes" not in bears and not claim["derivation"]:
        held.append("called opposed with nothing against it: missing evidence is 'not shown'")
    if support == "not shown" and "supports" in bears:
        held.append("called not shown, but it cites evidence that supports it")
    return {**claim, "evidence": stands, "held": held}


def basis(finding, stands, reading):
    """What a finding rests on. The reader should weigh them in this order."""
    if finding["derivation"]:
        return "worked through from what Memory itself states"
    if stands:
        return "what a source entry says its paper found"
    if reading:
        return "two passages of Memory set side by side"
    if finding["kind"] in ("unsupported", "narrow-sources", "open-question") or \
            finding["kind"] in STRUCTURAL:
        return "what Memory's own records lack"
    return "the reviewers' judgement"


def check_finding(bench, finding, claims):
    held, stands = check_part(bench, finding)
    bears = {seen["bears"] for seen in stands}
    kind, advice = finding["kind"], finding["recommendation"]
    reading, asked = None, bench.strangers(advice["question"])
    if finding["comparison"]:
        for side in finding["comparison"]["sides"]:
            held += filter(None, [bench.quote(side)])
        reading = read_comparison(finding["comparison"])
        given = finding["comparison"]["reading"]
        if given != reading["reading"]:
            held.append(
                f"called {given}, but the conditions given make it {reading['reading']}"
                + (f": {', '.join(reading['separated_by'])} differs" if reading["separated_by"]
                   else f": only one side gives {', '.join(reading['given_once'])}"
                   if reading["given_once"] else ""))
        if reading["reading"] == "compatible" and advice["action"] in ("correct", "mark-uncertain"):
            held.append("the two sides are compatible, so neither needs correcting")
        if reading["reading"] == "undetermined" and advice["action"] == "correct":
            held.append("the disagreement is not settled, so neither side can be corrected yet")
    solid = "opposes" in bears or finding["derivation"]
    if kind == "incorrect" and not solid:
        held.append("called incorrect with nothing against it: missing evidence is 'unsupported'")
    if kind == "outdated" and not bears & {"opposes", "narrows"}:
        held.append("called outdated without newer evidence that narrows or opposes it")
    if kind == "overgeneralised" and not (bears & {"opposes", "narrows"} or finding["derivation"]):
        held.append("called overgeneralised with nothing that shows a narrower scope")
    if kind == "unsupported" and "supports" in bears:
        held.append("called unsupported, but it cites evidence that supports it")
    if advice["action"] == "correct" and not (solid or kind in STRUCTURAL
                                              or reading and reading["reading"] == "genuine"):
        held.append("a correction needs evidence against the page, or a derivation")
    page = advice["page"]
    if page and page not in bench.memory.pages and advice["action"] != "improve-page":
        held.append(f"{page} does not exist")
    if advice["paper"]:
        paper = advice["paper"]
        listed = any(contains(paper, line) for _, line in bench.memory.reading)
        if paper not in bench.memory.papers and not listed:
            held.append(f"{paper!r} is neither a bibliography key nor a line of a reading list: "
                        "ask for it as a question instead")
    strange = bench.strangers(advice["proposal"], *finding["looked_for"])
    if strange:
        held.append("names a paper Memory has no record of: " + ", ".join(strange))
    about = {claims[name]["about"] for name in finding["claims"]}
    outside = []
    if "software" in about:
        outside.append("it judges our software, which is for Metacognition "
                       "(docs/concepts/metacognition.md)")
    if "project" in about:
        outside.append("it concerns one project's results, which are for the human and that "
                       "project's own record")
    named = bench.private(finding["says"])
    if named:
        outside.append(f"the quoted text names the science project {', '.join(named)}")
    return {
        **finding,
        "evidence": stands,
        "comparison": finding["comparison"] and {**finding["comparison"], "found": reading},
        "basis": basis(finding, stands, reading),
        "substantive": kind in SUBSTANTIVE,
        "leads": asked,
        "route": ROUTES[ACTIONS[advice["action"]]],
        "held": held,
        "out_of_scope": outside,
    }


def judged(bench, part, verdict):
    """A part with the second reader's view of it."""
    if verdict is None:
        return {**part, "second": None}
    strange = bench.strangers(verdict["should_say"], verdict["reason"], verdict["reworked"])
    held = part["held"] + (
        [f"the second reader names a paper Memory has no record of: {', '.join(strange)}"]
        if strange else [])
    return {**part, "held": held, "second": verdict}


def decision(finding):
    """What became of a finding: `recommend`, `retain`, `rejected`, `held`,
    `out-of-scope`, or `unreviewed` until someone else has read it."""
    if finding["out_of_scope"]:
        return "out-of-scope"
    if finding["second"] and finding["second"]["verdict"] == "reject":
        return "rejected"
    if finding["held"]:
        return "held"
    if finding["second"] is None:
        return "unreviewed"
    return "retain" if finding["recommendation"]["action"] == "retain" else "recommend"


def check(memory, pack, review, second=None, projects=()):
    """The whole review, each part with what holds it. Nothing here is a ruling.

    The pack is made again from Memory, so an edited or out-of-date one is refused."""
    require(isinstance(pack, dict) and isinstance(pack.get("budget"), dict)
            and is_text(pack.get("topic")) and (
                pack.get("commit") is None or is_text(pack["commit"])), "this is not a pack from `collect`")
    again = memory_reader.collect(memory, pack["topic"], pack["budget"], pack.get("question", ""))
    require(all(again[k] == pack.get(k) for k in again if k not in ("commit", "signals")),
            "Memory no longer gives this pack: collect again")
    validate_review(review, again)
    verdicts = validate_second(second, review) if second is not None else {}
    bench = Bench(memory, again, review["opened"], projects)
    claims = {c["id"]: judged(bench, check_claim(bench, c), verdicts.get(c["id"]))
              for c in review["claims"]}
    findings = []
    for one in review["findings"]:
        one = judged(bench, check_finding(bench, one, claims), verdicts.get(one["id"]))
        findings.append({**one, "decision": decision(one)})
    order = {level: n for n, level in enumerate(LEVELS)}
    findings.sort(key=lambda f: (
        not f["substantive"], order[f["consequence"]], order[f["confidence"]], f["id"]))
    raised = {name for f in findings for name in f["claims"]}
    return {
        "status": "proposals: a human decides what Memory changes",
        "topic": pack["topic"],
        "question": pack.get("question", ""),
        "fingerprint": pack["fingerprint"],
        "commit": pack.get("commit"),
        "author": review["author"],
        "reviewer": second["reviewer"] if second else None,
        "read": [*(p["page"] for p in pack["pages"]), *review["opened"]],
        "claims": [{**c, "raised": c["id"] in raised} for c in claims.values()],
        "findings": findings,
        "signals": again["signals"],
        "missed": second["missed"] if second else [],
        "unchecked": [*review["unchecked"], *(second["unchecked"] if second else [])],
        "left_out": pack["left_out"],
        "evidence": {
            grade: [e["entry"] for e in pack["entries"] if e["grade"] == grade]
            for grade in memory_reader.GRADES
        },
    }
