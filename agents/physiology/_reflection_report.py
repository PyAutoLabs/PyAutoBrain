"""Write one Reflection outcome as a page a person can judge from.

Four voices stay apart in it: what Memory says, what the source entries bear, what the
reviewers infer, and what nobody knows.
"""

from textwrap import shorten

from _reflection_check import KINDS
from _reflection_memory import CLAIMS, GRADES

_SAID = {
    "recommend": "Waiting for your ruling",
    "retain": "Leave as it is",
    "rejected": "Rejected by the second reader",
    "held": "Held: it goes beyond the evidence",
    "out-of-scope": "Not for this process",
    "unreviewed": "Not yet read by a second reader",
}


def plain(text):
    """One line that cannot start HTML."""
    return " ".join(str(text).split()).replace("<", "&lt;")


def _quoted(passages):
    return [f"  - `{p['page']}`: “{plain(p['quote'])}”" for p in passages]


def _list(label, items):
    return [f"- **{label}**", *(f"  - {plain(item)}" for item in items)] if items else []


def _limit(value):
    """A condition as words: a list of names, or a range open at either end."""
    if not isinstance(value, dict):
        return ", ".join(value)
    low, high = value["min"], value["max"]
    if low is None:
        return f"up to {high}"
    return f"{low} and above" if high is None else f"{low} to {high}"


def _title(proposal):
    """The first sentence of a proposal, cut at a word."""
    return shorten(plain(proposal).split(". ")[0].rstrip("."), 110, placeholder=" …")


def _finding(number, one):
    advice, second = one["recommendation"], one["second"]
    out = [
        f"### {number}. {_title(second and second['should_say'] or advice['proposal'])}", "",
        f"- **{_SAID[one['decision']]}.** `{one['id']}`, {one['kind']} "
        f"({KINDS[one['kind']]}). Consequence {one['consequence']}, confidence "
        f"{one['confidence']}.",
        "- **Memory says**", *_quoted(one["says"]),
    ]
    comparison = one["comparison"]
    if comparison:
        found = comparison["found"]
        out.append(f"- **Side by side: {found['reading']}**")
        for side in comparison["sides"]:
            given = "; ".join(f"{k}: {_limit(v)}" for k, v in side["conditions"].items())
            out.append(f"  - `{side['page']}`: “{plain(side['quote'])}” [{plain(given)}]")
        if found["separated_by"]:
            out.append(f"  - They differ in {', '.join(found['separated_by'])}, so both can hold.")
        if found["given_once"]:
            out.append(f"  - Only one side gives {', '.join(found['given_once'])}.")
        if found["not_on_the_page"]:
            out.append(f"  - Supplied by the reviewer, not the page: "
                       f"{', '.join(found['not_on_the_page'])}.")
        out.append(f"  - {plain(comparison['why'])}")
    if one["evidence"]:
        out.append("- **The source entries say**")
        out += [f"  - {e['bears']}, `{e['key']}`: “{plain(e['quote'])}”" for e in one["evidence"]]
    else:
        out.append("- **The source entries** say nothing on this.")
    out.append(f"- **The reviewer infers** {plain(one['infers'])}")
    if one["derivation"]:
        out.append(f"- **Worked through:** {plain(one['derivation'])}")
        if second and second["reworked"]:
            out.append(f"  - The second reader, separately: {plain(second['reworked'])}")
    out += _list("Unknown", one["unknown"])
    out += _list("Looked for what would overturn it", one["looked_for"])
    out.append(f"- **Rests on** {one['basis']}.")
    where = f" in `{advice['page']}`" if advice["page"] else ""
    paper = f" ({plain(advice['paper'])})" if advice["paper"] else ""
    out.append(f"- **Recommendation: {advice['action']}**{where}{paper}. {plain(advice['proposal'])}")
    if second:
        out.append(f"  - Second reader: {second['verdict']}. {plain(second['reason'])}")
        if second["should_say"]:
            out.append(f"  - Their wording, which replaces the first: {plain(second['should_say'])}")
    if advice["question"]:
        out.append(f"  - Question: {plain(advice['question'])}")
    if one["leads"]:
        out.append("  - **Unconfirmed lead.** Named from the reviewer's own memory and in none "
                   f"of ours: {', '.join(one['leads'])}. Check that it exists.")
    if one["decision"] in ("recommend", "retain"):
        out.append(f"  - Next: {one['route']}")
    out += _list("Why it is held", one["held"]) + _list("Why it is not for this process",
                                                        one["out_of_scope"])
    if one.get("repeat"):
        out.append(f"- **Raised before:** {plain(one['repeat'])}.")
    if one.get("related"):
        out.append(f"- Earlier findings on the same words: {', '.join(one['related'])}.")
    return [*out, ""]


def _answer(one):
    """What the papers say about one finding."""
    advice, second = one["recommendation"], one["second"]
    said = {"recommend": "Waiting for your ruling"}.get(one["decision"], _SAID[one["decision"]])
    out = [f"### `{one['finding']}`: {one['answer']}", "",
           f"- **{said}.** This replaces the recommendation above." if one["decision"] ==
           "recommend" and one["sources"] else f"- **{said}.** The finding above stands as it was."]
    if one["sources"]:
        out.append("- **The papers say**")
        out += [f"  - {s['bears']}, [{plain(s['cite'])}]({s['url']}), {s['read']}: "
                f"“{plain(s['quote'])}”" for s in one["sources"]]
    if one["reading"]:
        found = one["reading"]
        out.append(f"- **Side by side: {found['reading']}**" + (
            f", as they differ in {', '.join(found['separated_by'])}"
            if found["separated_by"] else ""))
        for side in one["sides"]:
            given = "; ".join(f"{plain(k)}: {plain(_limit(v))}"
                              for k, v in side["conditions"].items()) or "no condition found"
            shown = f" ({side['paper']}: “{plain(side['quote'])}”)" if side["paper"] \
                else " (not from a paper)"
            out.append(f"  - {given}{shown}")
    out.append(f"- **The reader infers** {plain(one['infers'])}")
    out += _list("Unknown", one["unknown"]) + _list("Looked for", one["looked_for"])
    where = f" in `{advice['page']}`" if advice["page"] else ""
    out.append(f"- **Recommendation: {advice['action']}**{where}. {plain(advice['proposal'])}")
    if second:
        out.append(f"  - Second reader: {second['verdict']}. {plain(second['reason'])}")
        if second["should_say"]:
            out.append(f"  - Their wording, which replaces the first: {plain(second['should_say'])}")
    if one["decision"] == "recommend":
        out.append(f"  - Next: {one['route']}")
    if one["to_file"]:
        out.append("  - Not in PyAutoMemory yet. Filing it is your choice: "
                   + "; ".join(map(plain, one["to_file"])) + ".")
    return [*out, *_list("Why it is held", one["held"]), ""]


def _lookup(found):
    out = ["", "## What published papers say", "",
           f"Looked up by {plain(found['reader'])}. Judged by "
           f"{plain(found['reviewer'] or 'nobody yet')}. {len(found['searches'])} searches, "
           f"{len(found['fetched'])} papers fetched:", "",
           *(f"- [{plain(p['cite'])}]({p['url']}), {p['read']}" for p in found["fetched"]), ""]
    for one in found["answers"]:
        out += _answer(one)
    return out + _list("Found by the searches and not read", found["not_read"]) \
        + _list("Web searches", found["web"]) + _list("Not checked", found["unchecked"])


def markdown(outcome):
    """The whole report."""
    findings = outcome["findings"]
    fresh = [f for f in findings if f["decision"] == "recommend" and not f.get("repeat")]
    known = {grade: len(names) for grade, names in outcome["evidence"].items()}
    out = [
        f"# Reflection on {outcome['topic']}", "",
        f"{outcome['status'][0].upper()}{outcome['status'][1:]}. Nothing in PyAutoMemory was changed.", "",
        f"- **{len(fresh)} recommendation{'' if len(fresh) == 1 else 's'} for you to rule on**, "
        f"from {len(findings)} findings on {len(outcome['claims'])} claims.",
        f"- Read whole: {', '.join(f'`{p}`' for p in outcome['read'])}.",
        f"- Source entries: {sum(known.values())}, of which {known[CLAIMS]} say what the paper "
        "found. " + ("Papers were opened only for the lookup below." if outcome.get("lookup")
                     else "No paper was opened."),
        f"- Memory at commit `{(outcome['commit'] or 'unknown')[:12]}`. Author: "
        f"{plain(outcome['author'])}. Second reader: {plain(outcome['reviewer'] or 'none yet')}.",
    ]
    if outcome["question"]:
        out.append(f"- Asked: {plain(outcome['question'])}")
    groups = (
        ("Understanding", [f for f in findings if f["substantive"]
                           and f["decision"] in ("recommend", "retain", "unreviewed")]),
        ("Records", [f for f in findings if not f["substantive"]
                     and f["decision"] in ("recommend", "retain", "unreviewed")]),
        ("Set aside", [f for f in findings
                       if f["decision"] in ("held", "rejected", "out-of-scope")]),
    )
    number = 0
    for title, group in groups:
        if group:
            out += ["", f"## {title}", ""]
        for one in group:
            number += 1
            out += _finding(number, one)
    if outcome.get("lookup"):
        out += [*_lookup(outcome["lookup"]), ""]
    elif outcome.get("to_look_up"):
        out += ["", "## Not looked up yet", "",
                "Published papers may settle these: "
                + ", ".join(f"`{name}`" for name in outcome["to_look_up"]) + ".", ""]
    out += ["## What Memory claims, and how far its evidence goes", "",
            "“Not shown” is about our records. It does not mean the claim is false.", "",
            "| Claim | Written as | Evidence here | Second reader | Raised |",
            "| --- | --- | --- | --- | --- |"]
    for claim in outcome["claims"]:
        second = claim["second"]
        said = plain(claim["says"][0]["quote"]).replace("|", "\\|")
        view = "not yet" if not second else second["verdict"] + (
            f": {plain(second['should_say'] or second['reason'])}" if second["verdict"] != "keep"
            else "")
        out.append(f"| “{said}” | {claim['presented']} | {claim['support']}"
                   f"{' (held)' if claim['held'] else ''} | {view.replace('|', chr(92) + '|')} | "
                   f"{'yes' if claim['raised'] else 'no'} |")
    held = [f"{c['id']}: {why}" for c in outcome["claims"] for why in c["held"]]
    if held:
        out += ["", *_list("Held", held)]
    out += ["", "## What this review could not see", ""]
    for grade in list(GRADES)[1:]:
        names = outcome["evidence"][grade]
        if names:
            out.append(f"- **{len(names)} {grade}** ({GRADES[grade]}): {plain('; '.join(names))}.")
    left = outcome["left_out"]
    if left["entries"] or left["mentions"]:
        out.append(f"- **Over budget:** {len(left['entries'])} source entries and "
                   f"{left['mentions']} passages elsewhere were not read.")
    out += _list("Not checked", outcome["unchecked"])
    out += _list("The second reader says this review missed", outcome["missed"])
    if outcome["signals"]:
        out += ["", "## Gaps found by counting", "",
                "A script found these. Nobody has judged them.", ""]
        out += [f"- {s['signal']}: {plain(s['text'])}" for s in outcome["signals"]]
    return "\n".join(out).rstrip() + "\n"
