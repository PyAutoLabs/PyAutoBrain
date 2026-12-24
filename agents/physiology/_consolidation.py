"""Check lessons drawn from finished software work and suggest what Memory should do.

This process belongs to the software domain. A lesson whose contribution is
scientific knowledge is set aside with a reason and never becomes a candidate.

An author writes the lessons and an independent reviewer judges them. This script
checks each lesson against its record, merges repeats without widening their
limits, separates a contradiction from a boundary, compares the result with
Memory and holds what the reviewer did not accept. It reads local checkouts only
and writes nothing.
"""

import argparse
import json
import re
import sys
from pathlib import Path

import yaml

from _metacognition import fields, is_number, is_text, require, texts

BRAIN = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BRAIN / "agents" / "faculties" / "memory"))
import _memory as recall

sys.path.pop(0)

RECORD = re.compile(r"PyAutoMind/complete/\d{4}/\d{2}/.+\.md")
#: Well formed, so it can be named when it is set aside. It is never opened.
SCIENCE_RECORD = re.compile(r"PyAutoCortex/.+\.md")
#: The wikis this process may suggest changing. It reads all of them.
OUR_WIKIS = ("methods",)
PAGE = re.compile(r"PyAutoMemory/wiki/([\w-]+)/(concepts|entities|sources)/[\w-]+\.md")
#: Below this heading a record repeats what was asked for, not what happened.
REQUEST = re.compile(r"^#+ .*\b(original|starting) (prompt|request)", re.I | re.M)
#: An experiment step writes its result below its request, under this heading.
STEP = re.compile(r"# Adaptation step\b")
STEP_RESULT = re.compile(r"^## Step result\b", re.M)
TARGET = re.compile(r"^[*_ ]*Target:[*_ ]*(\S+)", re.M)
#: A target, wherever it is written.
WITNESS = re.compile(r"^Witness:.*$", re.M)
#: Without a request heading, a record in one of these states is still a request.
UNWORKED = re.compile(r"^(?:Status|State): *(?:draft|formalised|issued|planned)\b", re.M)
RESULT = re.compile(r"^#+ Outcome\b", re.M)
WORK = re.compile(r"([\w.-]+)(?:/(?:pull|issues)/|#)(\d+)")
#: A unit may follow, as in 3.7x. A version such as 1.2.3 is not a number.
NUMBER = re.compile(r"(?<![\w.])-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?(?![\d]|\.\d)")
THOUSANDS = re.compile(r"(?<![\w.,])(?<!\w\()[1-9]\d{0,2}(?:,\d{3})+(?!\d|,\d)")
#: Memory asks for two or three pages per question, so the check asks for no more.
CLOSEST = 3

LESSON = {
    "id", "claim", "kind", "improves", "why", "assumptions", "revisit_if",
    "observations", "memory",
}
OBSERVATION = {"record", "work", "outcome", "limits", "quotes"}
MEMORY = {"search", "read", "relation", "page", "quote"}
#: "project" stays in its record. "general" is guidance other work could reuse.
KINDS = ("general", "project")
OUTCOMES = ("holds", "fails")
VERDICTS = ("keep", "narrow", "reject")
PURPOSES = ("software", "science")
ACTIONS = {
    "absent": "add",
    "related": "amend",
    "covered": "duplicate",
    "contradicts": "seek judgment",
}


def flat(text):
    """Records wrap their lines, so compare text without its line breaks."""
    return " ".join(text.replace("\N{MINUS SIGN}", "-").split())


def contains(quote, text):
    """Whether text holds the quote without cutting a number or a word at its ends."""
    quote = flat(quote)
    before = r"(?<!\w)(?<!\w[-.,])" if re.match(r"\w", quote) else ""
    # "3." must not match the start of 3.7, nor "-6" the end of 1e-6.
    before += r"(?<!\w)" if re.match(r"[-+.,]\w", quote) else ""
    before += r"(?<!-)" if quote[0].isdigit() else ""
    after = r"(?!\w|[-.,]\w)" if re.search(r"\w$", quote) else ""
    after += r"(?!\w)" if re.search(r"\w[-+.,]$", quote) else ""
    return re.search(before + re.escape(quote) + after, flat(text)) is not None


def outcome_of(text):
    """What a record says happened, without the request it answers."""
    heading = REQUEST.search(text)
    if heading:
        result = STEP.match(text) and STEP_RESULT.search(text, heading.end())
        text = text[: heading.start()] + (text[result.start() :] if result else "")
    elif UNWORKED.search(text):
        result = RESULT.search(text)
        text = text[result.start() :] if result else ""
    return WITNESS.sub("", text)


def numbers(text):
    """Numbers in a quote, leaving out issue numbers and dates."""
    text = re.sub(r"#\d+|\d{4}-\d{2}-\d{2}", " ", flat(text))
    text = THOUSANDS.sub(lambda found: found[0].replace(",", ""), text)
    return {float(found) for found in NUMBER.findall(text)}


def named(word, text):
    """Whether a whole word is present, so log-uniform does not count as Uniform."""
    pattern = rf"(?<![\w-]){re.escape(flat(word))}(?![\w-])"
    return re.search(pattern, flat(text), re.I) is not None


def validate_limit(value, label):
    if isinstance(value, dict):
        fields(value, ("min", "max"), label)
        low, high = value["min"], value["max"]
        require(
            all(end is None or is_number(end, low=-1e300) for end in (low, high))
            and (low, high) != (None, None)
            and (None in (low, high) or low <= high),
            f"{label}: min and max are numbers in order, or one of them is null",
        )
    else:
        texts(value, label)


def validate_lesson(lesson, label):
    """Refuse a malformed lesson. Missing evidence is null or empty, not left out."""
    fields(lesson, LESSON, label)
    for name in ("id", "claim", "why", "revisit_if"):
        require(is_text(lesson[name]), f"{label}: {name} is empty")
    require(lesson["kind"] in KINDS, f"{label}: kind must be one of {KINDS}")
    require(
        lesson["improves"] is None or is_text(lesson["improves"]),
        f"{label}: improves names a repository, or is null for scientific knowledge",
    )
    texts(lesson["assumptions"], f"{label}: assumptions", empty=True)
    require(
        isinstance(lesson["observations"], list) and lesson["observations"],
        f"{label}: no observations",
    )
    for number, seen in enumerate(lesson["observations"], 1):
        place = f"{label} observation {number}"
        fields(seen, OBSERVATION, place)
        require(
            is_text(seen["record"])
            and (RECORD.fullmatch(seen["record"]) or SCIENCE_RECORD.fullmatch(seen["record"]))
            and ".." not in Path(seen["record"]).parts
            and Path(seen["record"]).as_posix() == seen["record"],
            f"{place}: record must be a dated PyAutoMind completion",
        )
        require(
            seen["work"] is None or (is_text(seen["work"]) and WORK.search(seen["work"])),
            f"{place}: work names an issue or pull request, or is null",
        )
        require(seen["outcome"] in OUTCOMES, f"{place}: outcome must be one of {OUTCOMES}")
        texts(seen["quotes"], f"{place}: quotes")
        require(isinstance(seen["limits"], dict), f"{place}: limits must be an object")
        for name, value in seen["limits"].items():
            require(is_text(name), f"{place}: a limit has no name")
            validate_limit(value, f"{place}: limit {name}")
    memory = lesson["memory"]
    fields(memory, MEMORY, f"{label} memory")
    require(is_text(memory["search"]), f"{label}: say what was searched for in Memory")
    texts(memory["read"], f"{label}: pages read", empty=True)
    require(
        memory["relation"] in tuple(ACTIONS), f"{label}: relation must be one of {tuple(ACTIONS)}"
    )
    require(
        memory["relation"] == "absent"
        if memory["page"] is None
        else is_text(memory["page"]) and PAGE.fullmatch(memory["page"]),
        f"{label}: page must be a concepts, entities or sources page in PyAutoMemory/wiki, "
        "or null when Memory has no place for an absent lesson",
    )
    require(
        memory["quote"] is None or (memory["page"] is not None and is_text(memory["quote"])),
        f"{label}: the Memory quote is text from the page, or null",
    )


def merge(documents):
    """Join lessons with one id. Only their observations may differ."""
    merged = {}
    for document in documents:
        fields(document, ("author", "lessons"), "file")
        require(is_text(document["author"]), "file: author is empty")
        require(
            isinstance(document["lessons"], list) and document["lessons"],
            "file: no lessons",
        )
        for number, lesson in enumerate(document["lessons"], 1):
            validate_lesson(lesson, f"lesson {number}")
            known = merged.setdefault(
                lesson["id"], {**lesson, "observations": [], "authors": []}
            )
            changed = sorted(
                name for name in LESSON - {"observations"} if known[name] != lesson[name]
            )
            require(
                not changed,
                f"lesson {lesson['id']}: two versions differ in {', '.join(changed)}",
            )
            if document["author"] not in known["authors"]:
                known["authors"].append(document["author"])
            known["observations"] += [
                seen for seen in lesson["observations"] if seen not in known["observations"]
            ]
    return list(merged.values())


def reviews(document, lessons):
    """The reviewer's verdicts by lesson. Every lesson needs exactly one."""
    fields(document, ("reviewer", "reviews"), "review")
    require(is_text(document["reviewer"]), "review: reviewer is empty")
    reviewer = document["reviewer"].strip().casefold()
    require(
        all(reviewer != a.strip().casefold() for item in lessons for a in item["authors"]),
        "review: the author cannot review their own lessons",
    )
    require(isinstance(document["reviews"], list), "review: reviews must be a list")
    found = {}
    for number, entry in enumerate(document["reviews"], 1):
        label = f"review {number}"
        fields(entry, ("id", "purpose", "verdict", "reason", "should_say"), label)
        require(is_text(entry["id"]) and is_text(entry["reason"]), f"{label}: text is empty")
        require(entry["purpose"] in PURPOSES, f"{label}: purpose must be one of {PURPOSES}")
        require(entry["verdict"] in VERDICTS, f"{label}: verdict must be one of {VERDICTS}")
        require(
            is_text(entry["should_say"])
            if entry["verdict"] == "narrow" else entry["should_say"] is None,
            f"{label}: should_say is the new wording for narrow, and null otherwise",
        )
        require(entry["id"] not in found, f"{label}: {entry['id']} is reviewed twice")
        found[entry["id"]] = entry
    unmatched = sorted(set(found) ^ {lesson["id"] for lesson in lessons})
    require(not unmatched, f"review: lessons and reviews do not match: {unmatched}")
    return found


def read(root, path):
    """The text of a file inside the workspace, or None."""
    root = root.resolve()
    target = (root / path).resolve()
    if not target.is_relative_to(root) or not target.is_file():
        return None
    return target.read_text(encoding="utf-8", errors="replace")


def check_observation(root, seen, claim):
    """Faults against the record, and numbers the quotes give but the lesson omits."""
    text = read(root, seen["record"])
    if text is None:
        return [f"{seen['record']} is not in the local checkout"], []
    faults = []
    outcome = outcome_of(text)
    for quote in map(flat, seen["quotes"]):
        if contains(quote, outcome):
            continue
        faults.append(
            f"found only with the original request, not the outcome: {quote!r}"
            if contains(quote, text)
            else f"not in {seen['record']}: {quote!r}"
        )
    if seen["work"] is not None and work_id(seen) not in {
        (repo.casefold(), number) for repo, number in WORK.findall(outcome)
    }:
        faults.append(f"{seen['work']} is not in the outcome of {seen['record']}")
    quoted = " ".join(seen["quotes"])
    stated = numbers(quoted)
    if not seen["limits"]:
        faults.append("no limits recorded, so the lesson would read as always true")
    used = numbers(claim)
    for name, value in seen["limits"].items():
        if isinstance(value, dict):
            ends = {float(end) for end in value.values() if end is not None}
            used |= ends
            missing = [f"{end:g}" for end in sorted(ends - stated)]
        else:
            used |= numbers(" ".join(value))  # a name such as U(0,20)
            missing = [word for word in value if not named(word, quoted)]
        if missing:
            faults.append(f"limit {name} is not in the quotes: {', '.join(missing)}")
    return faults, sorted(stated - used)


def work_id(seen):
    """What counts as one piece of evidence: the named work, or else the record."""
    if seen["work"] is None:
        return seen["record"]
    repo, number = WORK.search(seen["work"]).groups()
    return repo.casefold(), number


def pieces_of_work(observations):
    """Count evidence once when it shares a record or a pull request."""
    groups = []
    for seen in observations:
        joined = {seen["record"], work_id(seen)}
        for group in [g for g in groups if g & joined]:
            groups.remove(group)
            joined |= group
        groups.append(joined)
    return len(groups)


def apart(name, first, second):
    """Whether two values of one limit share no ground."""
    require(
        isinstance(first, dict) == isinstance(second, dict),
        f"limit {name}: one observation gives a range and another gives names",
    )
    if not isinstance(first, dict):
        # One name inside another, such as "a Uniform prior", may be the same thing.
        return not any(named(a, b) or named(b, a) for a in first for b in second)
    low = max(v["min"] if v["min"] is not None else float("-inf") for v in (first, second))
    high = min(v["max"] if v["max"] is not None else float("inf") for v in (first, second))
    return low > high


def compare(observations):
    """Sort each opposing pair into a boundary or a conflict."""
    boundaries, conflicts = [], []
    for good in (seen for seen in observations if seen["outcome"] == "holds"):
        for bad in (seen for seen in observations if seen["outcome"] == "fails"):
            shared = sorted(good["limits"].keys() & bad["limits"].keys())
            separating = [
                name for name in shared
                if apart(name, good["limits"][name], bad["limits"][name])
            ]
            pair = {"holds": good["record"], "fails": bad["record"]}
            if separating:
                boundaries.append({**pair, "separated_by": separating})
            else:
                conflicts.append({
                    **pair,
                    # A condition only one record gives might explain the difference.
                    "recorded_once": sorted(good["limits"].keys() ^ bad["limits"].keys()),
                })
    return boundaries, conflicts


def closest_pages(root, search):
    """The pages the Memory faculty ranks first, without indexes and logs."""
    memory = root / "PyAutoMemory"
    require(memory.is_dir(), f"no PyAutoMemory checkout in {root}")
    found = recall.digest(search, memory, None, None, None)["pages"]
    paths = (f"PyAutoMemory/{page['page']}" for page in found)
    return [path for path in paths if PAGE.fullmatch(path)][:CLOSEST]


def ours(page):
    """Whether this process may suggest changing a page. It may read any."""
    return page is not None and PAGE.fullmatch(page).group(1) in OUR_WIKIS


def check_memory(root, lesson):
    """Faults in the comparison with Memory."""
    memory, faults = lesson["memory"], []
    closest = closest_pages(root, memory["search"])
    if not closest and memory["page"] is not None:
        faults.append(f"the Memory search found no page: {memory['search']!r}")
    unread = [path for path in closest if path not in memory["read"]]
    if unread:
        faults.append(f"close Memory pages were not read: {', '.join(unread)}")
    absent = [path for path in memory["read"] if read(root, path) is None]
    if absent:
        faults.append(f"not in the local checkout: {', '.join(absent)}")
    if memory["page"] is None:
        return faults
    if (
        lesson["kind"] == "general"
        and memory["relation"] in ("absent", "related")
        and not ours(memory["page"])
    ):
        faults.append(
            f"{memory['page']} holds scientific knowledge, which this process may read "
            f"but not change: name a page in {', '.join(OUR_WIKIS)}, or null"
        )
    if memory["relation"] == "absent":
        domain = (root / memory["page"]).parents[1]
        if not domain.is_dir():
            faults.append(f"Memory has no {domain.name} wiki")
        if read(root, memory["page"]) is not None:
            faults.append(f"{memory['page']} exists, so the lesson is not absent there")
        return faults
    page = read(root, memory["page"])
    if memory["page"] not in memory["read"]:
        faults.append(f"{memory['page']} is named but was not read")
    if memory["quote"] is None:
        faults.append(f"no quote from {memory['page']} supports '{memory['relation']}'")
    elif page is not None and not contains(memory["quote"], page):
        faults.append(f"not in {memory['page']}: {memory['quote']!r}")
    return faults


def suggest(root, lesson, conflicts):
    """The action and its reason. Only a lesson with no faults gets here."""
    memory = lesson["memory"]
    if conflicts:
        return "seek judgment", "records disagree under limits that overlap"
    if memory["relation"] == "contradicts":
        return "seek judgment", f"disagrees with {memory['page']}"
    if lesson["kind"] == "project":
        return "leave in its record", "specific to one project"
    if memory["page"] is None:
        found = closest_pages(root, memory["search"])
        return "seek judgment", "the author found no place for it in Memory" + (
            "" if found else f", and the search found no page: {memory['search']!r}"
        )
    return ACTIONS[memory["relation"]], f"Memory: {memory['relation']}"


def registry(root):
    """Every repository and where it lives, from the Mind's body map."""
    path = root / "PyAutoMind/repos.yaml"
    try:
        known = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as error:
        raise ValueError(f"{path} is not valid YAML") from error
    require(
        isinstance(known, dict) and isinstance(known.get("repos"), dict),
        f"{path} lists no repos",
    )
    return known["repos"]


def plain(name):
    """One name for a repository and its package, so PyExample matches example."""
    return name.casefold().removeprefix("py")


def science_names(root, repos):
    """What the Cortex's map calls each science project and its repository.

    Benchmarking repositories are in both maps. They test our software, so they
    are not science here.
    """
    path = root / "PyAutoCortex/projects.yaml"
    try:
        known = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as error:
        raise ValueError(f"{path} is not valid YAML") from error
    require(
        isinstance(known, dict) and known
        and all(isinstance(row, dict) and is_text(row.get("remote")) for row in known.values()),
        f"{path} does not give every project a remote",
    )
    remotes = {plain(row["remote"].rpartition("/")[2]) for row in known.values()}
    names = remotes | {plain(str(key)) for key in known}
    return names - {"none"} - {plain(name) for name in repos}


def target_of(text):
    """The repository a record gives as its target, without owner or markup, or None."""
    found = TARGET.search(text)
    if not found:
        return None
    name = found[1].strip("`@\"'<>*_,").rstrip(".").rpartition("/")[2]
    return name.removesuffix(".git") or None


def projects_named(text, science):
    """The science projects a record's target or outcome names."""
    named = [target_of(text) or "", *(repo for repo, _ in WORK.findall(outcome_of(text)))]
    return sorted({name for name in named if plain(name) in science})


def scope_faults(root, repos, science, lesson, verdict):
    """Why a lesson is not about software.

    A Cortex record never counts. A development record that names a science
    project may still be software, but only an independent reviewer can say so.
    """
    purpose = verdict["purpose"] if verdict else None
    faults = []
    if lesson["improves"] is None:
        faults.append("the author says it improves no software")
    else:
        name = plain(lesson["improves"].rpartition("/")[2])
        if name in science:
            faults.append(f"{lesson['improves']} is a science project, not software")
        else:
            # Perhaps a typing mistake, which says nothing about scope.
            require(
                name in {plain(repo) for repo in repos},
                f"lesson {lesson['id']}: {lesson['improves']} is not in repos.yaml",
            )
    for seen in lesson["observations"]:
        record = seen["record"]
        if SCIENCE_RECORD.fullmatch(record):
            faults.append(f"{record} is a science record")
            continue
        named = projects_named(read(root, record) or "", science)
        named += [repo for repo, _ in WORK.findall(seen["work"] or "") if plain(repo) in science]
        if named and purpose != "software":
            faults.append(
                f"{record} names the science project {', '.join(dict.fromkeys(named))}, "
                "and no reviewer has said the lesson is software"
            )
    if purpose == "science":
        faults.append(f"the reviewer said its purpose is science: {verdict['reason']}")
    return list(dict.fromkeys(faults))


def link(repos, path):
    repo, _, rest = path.partition("/")
    require("github" in repos.get(repo, {}), f"repos.yaml has no GitHub home for {repo}")
    return f"https://github.com/{repos[repo]['github']}/blob/main/{rest}"


def limits_of(lesson, outcome):
    """The different sets of limits behind one outcome."""
    found = []
    for seen in lesson["observations"]:
        if seen["outcome"] == outcome and seen["limits"] not in found:
            found.append(seen["limits"])
    return found


def candidate(root, repos, lesson, verdict):
    """One lesson with its evidence, its limits and a suggestion."""
    held, evidence = [], []
    for seen in lesson["observations"]:
        faults, left_out = check_observation(root, seen, lesson["claim"])
        held += [fault for fault in faults if fault not in held]
        evidence.append({
            **seen,
            "link": link(repos, seen["record"]),
            # For the reader: a condition may be among them.
            "numbers_left_out": left_out,
        })
    held += check_memory(root, lesson)
    if verdict and verdict["verdict"] != "keep":
        held.append(f"the reviewer said {verdict['verdict']}: {verdict['reason']}")
    boundaries, conflicts = compare(lesson["observations"])
    holding = [seen for seen in lesson["observations"] if seen["outcome"] == "holds"]
    action, reason = (None, None) if held else suggest(root, lesson, conflicts)
    return {
        "id": lesson["id"],
        "claim": lesson["claim"],
        "kind": lesson["kind"],
        "improves": lesson["improves"],
        "why": lesson["why"],
        "assumptions": lesson["assumptions"],
        "revisit_if": lesson["revisit_if"],
        "authors": lesson["authors"],
        "reviewed": bool(verdict),
        # Work, not independence: two pieces of work can share one data set.
        "pieces_of_work": pieces_of_work(holding or lesson["observations"]),
        # Each set of limits stays separate: nobody tested the space between them.
        "holds_where": limits_of(lesson, "holds"),
        "fails_where": limits_of(lesson, "fails"),
        "boundaries": boundaries,
        "conflicts": conflicts,
        "evidence": evidence,
        "memory": lesson["memory"],
        "held": held,
        "should_say": verdict["should_say"] if verdict else None,
        "action": action,
        "reason": reason,
        "destination": (
            lesson["memory"]["page"]
            if action in ACTIONS.values() and ours(lesson["memory"]["page"]) else None
        ),
    }


def consolidate(root, documents, review=None):
    """Check every lesson. The output is a draft for a human to rule on."""
    lessons, repos = merge(documents), registry(root)
    science = science_names(root, repos)
    verdicts = reviews(review, lessons) if review is not None else {}
    candidates, excluded = [], []
    for item in lessons:
        verdict = verdicts.get(item["id"])
        faults = scope_faults(root, repos, science, item, verdict)
        if faults:
            excluded.append({
                "id": item["id"], "claim": item["claim"],
                "authors": item["authors"], "reasons": faults,
            })
        else:
            candidates.append(candidate(root, repos, item, verdict))
    return {
        "status": "draft: a human decides what Memory keeps",
        "lessons": candidates,
        "out_of_scope": excluded,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("lessons", type=Path, nargs="+", help="JSON written by an author")
    parser.add_argument("--review", type=Path, help="JSON written by the reviewer")
    parser.add_argument(
        "--root", type=Path, default=BRAIN.parent,
        help="folder holding the PyAutoMind, PyAutoMemory and PyAutoCortex checkouts. Only "
        "the Cortex's project map is read, to recognise science repositories",
    )
    args = parser.parse_args()
    try:
        loaded = [json.loads(path.read_text(encoding="utf-8")) for path in args.lessons]
        review = args.review and json.loads(args.review.read_text(encoding="utf-8"))
        outcome = consolidate(args.root, loaded, review)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(outcome, indent=2))
