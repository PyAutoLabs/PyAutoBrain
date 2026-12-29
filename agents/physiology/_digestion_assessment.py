"""Check a reviewer's assessment of Digestion leads against the evidence.

The reviewer judges. This holds back a recommendation whose evidence is incomplete and
turns it into `investigate`. It never makes a recommendation stronger, and nothing it
prints says that code is safe to remove. It edits and files nothing.
"""

import subprocess

from _checks import fields, is_text, require, texts
from _digestion_evidence import CAUTIONS
from _remodelling_discovery import git

OUTCOMES = ("retain", "investigate", "simplify", "deprecate", "condemn", "remove")
#: Outcomes that ask for a change, and the two that take something away.
ACT = OUTCOMES[2:]
TAKE = ("condemn", "remove")
LEVELS = ("low", "medium", "high")
#: What a change may be worth. Lines and files deleted are left out on purpose.
EFFECTS = ("complexity", "maintenance", "dependency", "test-runtime")
TEXT = ("purpose", "reason", "keep_case", "consequence", "recovery")
FINDING = ("subject", "outcome", *TEXT, "smallest_change", "origin", "answers",
           "confidence", "risk", "benefit", "effects", "checks", "unknowns")
#: Who carries each outcome out. Digestion does none of it.
ROUTES = {
    "retain": "Nothing to do. The record stops it being raised again.",
    "investigate": "A question. `/intake` files it if a person wants it answered.",
    "simplify": "Your approval, then a Mind refactor prompt, then Growth and a PR you merge.",
    "deprecate": "Your approval, then a Mind prompt, then Growth and a PR you merge. "
                 "It keeps working and warns; removal is a later decision.",
    "condemn": "Your approval, then a PR through Growth, and an entry in the Mind's "
               "`condemned.md` with the commit before the deletion. The Gut's transit "
               "window applies.",
    "remove": "Your approval, then a Mind refactor prompt, then Growth and a PR you merge. "
              "Git history keeps the old code.",
}


def validate(finding, label):
    """Refuse an incomplete form. An empty list is an answer, a missing one is not."""
    fields(finding, FINDING, label)
    require(finding["outcome"] in OUTCOMES, f"{label}: outcome must be one of {OUTCOMES}")
    for field in TEXT:
        require(is_text(finding[field]), f"{label}: {field} is empty")
    require(
        is_text(finding["smallest_change"])
        or (finding["outcome"] not in ACT and finding["smallest_change"] == ""),
        f"{label}: smallest_change is empty",
    )
    for field in ("confidence", "risk", "benefit"):
        require(finding[field] in LEVELS, f"{label}: {field} must be one of {LEVELS}")
    for field in ("origin", "checks", "unknowns"):
        texts(finding[field], f"{label}: {field}", empty=True)
    answers = finding["answers"]
    require(isinstance(answers, dict) and all(map(is_text, answers.values())),
            f"{label}: answers must give text for each caution")
    require(isinstance(finding["effects"], list), f"{label}: effects must be a list")
    for effect in finding["effects"]:
        fields(effect, ("kind", "claim"), f"{label}: an effect")
        require(effect["kind"] in EFFECTS and is_text(effect["claim"]),
                f"{label}: an effect needs a claim and one of {EFFECTS}")


def origin_of(repo, tip, commits, paths, lead):
    """The cited commits, resolved. Each must lead to the tip and be in the lead's own
    history, which follows renames, or touch its file or a line that names it."""
    found, name = [], lead["name"]
    listed = {row["commit"] for row in lead["history"]}
    for commit in commits:
        try:
            sha = git(repo, "rev-parse", "--verify", "--end-of-options",
                      f"{commit}^{{commit}}").decode().strip()
            git(repo, "merge-base", "--is-ancestor", sha, tip)
            names = git(repo, "show", "-m", "--format=", "--name-status", "-M", sha).decode(
                "utf-8", "replace")
        except (OSError, subprocess.SubprocessError):
            raise ValueError(f"origin {commit} is not a commit behind the tip") from None
        touched = {part for line in names.splitlines() for part in line.split("\t")[1:]}
        stems = {path.rsplit("/", 1)[-1] for path in paths}
        # A file that moved keeps its name more often than its folder.
        near = sha in listed or touched & set(paths) or any(t.rsplit("/", 1)[-1] in stems for t in touched)
        require(near or name in git(repo, "show", "-m", "--format=", "-U0", sha).decode(
            "utf-8", "replace"), f"origin {commit} does not touch {name}")
        found.append(sha)
    return found


def holds(finding, lead, evidence, outcomes):
    """Why a recommendation to change something cannot stand yet."""
    outcome = finding["outcome"]
    if outcome not in ACT:
        return []
    take = outcome in TAKE
    missing = evidence["not_searched"]
    unanswered = [c for c in lead["cautions"] if c not in finding["answers"]]
    users = [u for u in lead.get("used_by", ()) if outcomes.get(u) not in TAKE]
    other = evidence.get("remodelling", {}).get(lead["id"])
    checks = (
        (evidence["gaps"], "the evidence has gaps: " + "; ".join(evidence["gaps"])),
        (unanswered, "cautions not answered: " + ", ".join(unanswered)),
        (not finding["origin"], "why it was written is not traced to a commit"),
        (not finding["checks"], "no check named for the change"),
        (finding["risk"] == "high", "high risk: needs an independent look first"),
        (finding["confidence"] == "low", "low confidence"),
        (other, f"Remodelling already has this pair: {other}"),
        (take and finding["confidence"] == "medium",
         f"{outcome} needs high confidence"),
        (take and finding["unknowns"], "open unknowns: " + "; ".join(finding["unknowns"])),
        (take and "public-name" in lead["cautions"] and not lead["deprecated"],
         "a public name is deprecated before it is removed"),
        (take and missing, f"{len(missing)} repositories were not searched (`not_searched`)"),
        (take and users, "its users are staying: " + ", ".join(users)),
    )
    return [reason for failed, reason in checks if failed]


def judge(repo, evidence, assessment):
    """The checked findings, recommendations first."""
    require(isinstance(evidence, dict) and evidence.get("version") == 1
            and isinstance(evidence.get("leads"), list), "this is not a Digestion evidence report")
    fields(assessment, ("reviewer", "findings"), "assessment")
    require(is_text(assessment["reviewer"]) and isinstance(assessment["findings"], list),
            "assessment needs a reviewer and a list of findings")
    leads = {lead["id"]: lead for lead in evidence["leads"]}
    known = evidence.get("known", {})
    asked, results = {}, []
    for number, finding in enumerate(assessment["findings"], 1):
        label = f"finding {number}"
        validate(finding, label)
        subject = finding["subject"]
        require(subject in leads, f"{label}: {subject} is not a lead in this report")
        require(subject not in asked, f"{label}: {subject} is assessed twice")
        strange = set(finding["answers"]) - set(CAUTIONS)
        require(not strange, f"{label}: unknown cautions {sorted(strange)}")
        asked[subject] = finding["outcome"]
    # A recommendation held back can hold back the ones that rest on it.
    outcomes = dict(asked)
    while True:
        held = {f["subject"]: holds(f, leads[f["subject"]], evidence, outcomes)
                for f in assessment["findings"]}
        after = {s: "investigate" if held[s] else outcome for s, outcome in asked.items()}
        if after == outcomes:
            break
        outcomes = after
    for finding in assessment["findings"]:
        subject, lead = finding["subject"], leads[finding["subject"]]
        paths = {lead["path"], *(p[0] for p in lead.get("places", ()))}
        origin = origin_of(repo, evidence["tip"], finding["origin"], paths, lead)
        results.append({
            "subject": subject, "outcome": outcomes[subject], "held": held[subject],
            "origin": origin, "route": ROUTES[outcomes[subject]], "lead": lead,
            "judgement": {k: v for k, v in finding.items() if k != "subject"}})
    order = [*reversed(OUTCOMES)]
    results.sort(key=lambda r: (
        order.index(r["outcome"]), -LEVELS.index(r["judgement"]["confidence"]),
        -LEVELS.index(r["judgement"]["benefit"]), LEVELS.index(r["judgement"]["risk"]),
        r["subject"]))
    return {
        "reviewer": assessment["reviewer"],
        **{key: evidence[key] for key in ("repo", "area", "tip", "day", "gaps", "searched",
                                          "not_searched", "files", "subjects", "shared_names",
                                          "not_listed")},
        "recommendations": sum(r["outcome"] in ACT for r in results),
        "findings": results,
        "known": known,
        "unassessed": sorted(set(leads) - set(asked) - set(known)),
        "hygiene": evidence.get("hygiene"),
    }
