"""Claims in a Mind `active.md`: the parse, and the human-approved sharing rule.

One implementation for both readers that gate a worker on another task's claim
(PyAutoBrain#751): the batch planner (`_orchestrator`, which re-exports these
names) and the worker's own guard, `worktree_check_conflict` in
`bin/worktree.sh`, which runs this file as a CLI:

    python3 _claims.py coordinated <active.md> <holder-slug> <task> [<prompt>]

exits 0 when the `## <holder-slug>` section's `coordination:` /
`conflict-override:` line names the requester (`coordinated_for`), 1 when it
does not, and 2 when it cannot tell (no such section, unreadable file, bad
usage). The requester answers to `<task>` (a worker's short kebab slug) and to
its prompt's stem — the name the planner and an override use — taken from the
optional `<prompt>` path and from the `prompt:` line of the requester's own
`## <task>` section when it is already registered (a parked or resumed worker).
Each name is matched whole, so a near-miss of either still conflicts.
The guard treats anything but 0 as a conflict, so a failure here fails safe.

Standard library only, so the shell can run it without the batch conductor's
other modules. Names no repository and no owner.
"""

from __future__ import annotations

import re
import sys
from pathlib import PurePath

#: A claim that records human-authorized sharing of its repos.
_COORDINATION_RE = re.compile(r"^- (coordination|conflict-override):\s*\S", re.M)
_CLAIM_REPO_RE = re.compile(r"^\s+- ([A-Za-z0-9_.-]+)")
_COORDINATION_LINE_RE = re.compile(r"(?m)^- (?:coordination|conflict-override):(.*)$")
#: A PR URL anywhere in a claim (`workspace-pr:`, `library-pr:`, `prs:`).
_CLAIM_PR_RE = re.compile(r"https://github\.com/[\w.-]+/[\w.-]+/pull/\d+")


#: A PR marked merged after its URL on the same line, e.g.
#: `- workspace-pr: <url> (MERGED 2026-12-07, 68e6546c)`.
_MERGED_RE = re.compile(r"\bmerged\b", re.I)


def merged_prs(text: str) -> list[str]:
    """The PR URLs in a claim's text that a note after them on the same
    line marks merged (the text up to the next URL or the line's end)."""
    out = set()
    for line in text.splitlines():
        hits = list(_CLAIM_PR_RE.finditer(line))
        for i, m in enumerate(hits):
            end = hits[i + 1].start() if i + 1 < len(hits) else len(line)
            if _MERGED_RE.search(line[m.end():end]):
                out.add(m.group(0))
    return sorted(out)


def _slug_form(text: str) -> str:
    return re.sub(r"[-_]+", "-", text.lower())


def coordinated_for(sec: dict, task: str) -> bool:
    """Whether a claim's `coordination:` / `conflict-override:` line frees its
    repos for `task`: only when it names the task, by its slug or prompt stem
    (`-` and `_` alike). Such a line records sharing the human approved with
    one named task — never a free pass for any other."""
    text = _slug_form(sec.get("coordination") or "")
    name = _slug_form(task or "")
    return bool(name) and bool(re.search(rf"(?<![\w-]){re.escape(name)}(?![\w-])", text))


def _claim_branch(line: str) -> str:
    """The branch text of one `- repos:` bullet, parsed as `worktree.sh`
    does: `Repo: branch` (legacy) or `Repo (branch)`; "" for a bare name."""
    rest = re.sub(r"^\s+- ", "", line).rstrip()
    if ": " in rest:
        return rest.split(": ", 1)[1].strip()
    m = re.search(r" *\((.*)\)[^)]*$", rest)
    return m.group(1).strip() if m else ""


#: A repo-shaped first word of one inline `- repos:` item.
_INLINE_REPO_RE = re.compile(r"[A-Za-z][A-Za-z0-9_.-]*")
#: A section's status that says it was filed and never started (incident 3 of
#: the shift-reliability epic): `- status: filed`, with or without a note.
_FILED_STATUS_RE = re.compile(r"filed\b")
_STATUS_LINE_RE = re.compile(r"(?m)^- status:[ \t]*(.*)$")
#: A section-level branch key (`- branch:` / `- branches:`).
_BRANCH_KEY_RE = re.compile(r"(?m)^- branch(?:es)?:[ \t]*\S")


def _inline_repos(text: str) -> list[str]:
    """The repos an inline `- repos: A (primary), B, C; note …` line names,
    read as `worktree.sh` reads it: the text before the first `;`, with its
    `(…)` notes dropped, split on commas, and the first word of each item when
    it is a repo-shaped name. Free text (`suggested branch feature/x`) after
    the `;` names nothing. Inline items carry no branch."""
    text = re.sub(r"\([^)]*\)", " ", text.split(";", 1)[0])
    out = []
    for item in text.split(","):
        words = item.split()
        if words and _INLINE_REPO_RE.fullmatch(words[0]):
            out.append(words[0])
    return out


def _has_branch(branch: str) -> bool:
    """Whether a repos entry's branch text names a branch: non-empty and not
    the `(no branch …)` marker."""
    b = branch.strip().lower()
    return bool(b) and not (b.startswith("(no branch") or b.startswith("no branch"))


def filed_not_started(text: str, entries) -> bool:
    """Whether a section is a filed task nobody started, which holds nothing:
    its (last) status line is `filed`, as `worktree.sh` reads it, and it has no `worktree:` line, no `- branch:` key
    and no repos entry with branch text. Only that shape: a branchless row
    with any other status (a legacy canonical-checkout claim, a parked
    worker) keeps today's reading. `entries` are `(repo, branch)` pairs."""
    statuses = _STATUS_LINE_RE.findall(text)
    return (bool(statuses) and _FILED_STATUS_RE.match(statuses[-1]) is not None
            and re.search(r"(?m)^- worktree:", text) is None
            and _BRANCH_KEY_RE.search(text) is None
            and not any(_has_branch(br) for _, br in entries))


def _not_a_claim(branch: str, parked: bool) -> bool:
    """A `- repos:` entry that holds nothing (PyAutoBrain#742): its branch text
    says `(no branch …)`, or it is branchless in a section parked on a
    question (`status: awaiting-input`) that never made a worktree — a worker
    that parks before its first edit. Every other entry claims its repo."""
    b = branch.strip().lower()
    if b.startswith("(no branch") or b.startswith("no branch"):
        return True
    return parked and not b


def claim_sections(active_text: str) -> dict[str, dict]:
    """The `## slug` sections of an `active.md`: each one's claimed repos (its
    `- repos:` block, in either schema `worktree.sh` reads) and whether it
    records human-authorized coordination (`coordination:` or
    `conflict-override:`), and the PR URLs it names (`prs`). Entries that
    are not claims (`_not_a_claim`) are left out of `repos`; a section that
    is `filed_not_started` claims nothing, and `unclaimed` lists the repos
    it names, for `brief --check` to say why they are free. `issued` is the
    date of its `- issued:` line ("" without one), `status` its last
    `- status:` value, and `merged_prs` those of its `prs` marked merged
    on their own line (`merged_prs`)."""
    out: dict[str, dict] = {}
    slug, body = None, []

    def flush():
        if slug is None:
            return
        entries, inside = [], False
        for ln in body:
            if ln.startswith("- repos:"):
                inside = True
                entries += [(x, "") for x in _inline_repos(ln[len("- repos:"):])]
                continue
            if inside:
                m = _CLAIM_REPO_RE.match(ln)
                if m:
                    entries.append((m.group(1), _claim_branch(ln)))
                    continue
                if ln.strip():
                    inside = False
        text = "\n".join(body)
        parked = (re.search(r"(?m)^- status:[ \t]*awaiting-input\b", text) is not None
                  and re.search(r"(?m)^- worktree:", text) is None)
        filed = filed_not_started(text, entries)
        repos = [] if filed else [r for r, br in entries if not _not_a_claim(br, parked)]
        keys = dict(re.findall(r"(?m)^- (session|prompt|adaptation-step):[ \t]*(.*?)\s*$",
                               "\n".join(body)))
        issued = re.search(r"(?m)^- issued:[ \t]*(\d{4}-\d{2}-\d{2})", text)
        statuses = _STATUS_LINE_RE.findall(text)
        out[slug] = {"repos": repos,
                     "coordinated": bool(_COORDINATION_RE.search("\n".join(body))),
                     "coordination": " ".join(m.group(1) for m in
                                              _COORDINATION_LINE_RE.finditer("\n".join(body))),
                     "session": keys.get("session", ""), "prompt": keys.get("prompt", ""),
                     # A campaign step row (phase 15d): `<organ>/<campaign>/<task>`.
                     "step": keys.get("adaptation-step", ""),
                     "prs": sorted(set(_CLAIM_PR_RE.findall(text))),
                     "merged_prs": merged_prs(text),
                     "filed_not_started": filed,
                     "unclaimed": [r for r, _ in entries] if filed else [],
                     # For `brief --check`'s Unblock before Go table: the
                     # claim's age, and whether it only waits on a /prm.
                     "issued": issued.group(1) if issued else "",
                     "status": statuses[-1].strip() if statuses else ""}
    for ln in active_text.splitlines():
        if ln.startswith("## "):
            flush()
            slug, body = ln[3:].strip(), []
        elif slug is not None:
            body.append(ln)
    flush()
    return out


def _section_for(sections: dict[str, dict], holder: str) -> dict | None:
    """The section `worktree.sh` calls `holder`: its awk keys a `## ` heading
    by the first word, this parse by the whole heading — accept either."""
    if holder in sections:
        return sections[holder]
    return next((sec for slug, sec in sections.items()
                 if slug.split()[:1] == [holder]), None)


def requester_names(sections: dict[str, dict], task: str,
                    prompts=()) -> list[str]:
    """Every name the requesting task answers to: `task` itself, the stem of
    each given prompt path, and the stem of its own section's `prompt:` line."""
    own = _section_for(sections, task) or {}
    stems = [PurePath(p.strip()).stem for p in (*prompts, own.get("prompt") or "")
             if p and p.strip()]
    return list(dict.fromkeys([task, *stems]))


def main(argv: list[str]) -> int:
    if len(argv) not in (4, 5) or argv[0] != "coordinated":
        print("usage: _claims.py coordinated <active.md> <holder-slug> <task> [<prompt>]",
              file=sys.stderr)
        return 2
    path, holder, task, *prompts = argv[1:]
    try:
        with open(path, encoding="utf-8") as fh:
            sections = claim_sections(fh.read())
    except OSError as e:
        print(f"_claims: cannot read {path}: {e}", file=sys.stderr)
        return 2
    sec = _section_for(sections, holder)
    if sec is None:
        return 2
    names = requester_names(sections, task, prompts)
    return 0 if any(coordinated_for(sec, n) for n in names) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
