#!/usr/bin/env python3
"""agents/conductors/intake/_intake.py — analysis core for the Intake Agent.

The Intake Agent (organism-facing: the **Conception Agent**) is where a task is
*conceived*: it turns raw input — a text-vomit idea, a bug report, an ideas.md
bullet — into a **formal, grouped, headed PyAutoMind prompt** that the Feature /
Bug / … agents can then reason over. It sits strictly *before* create_issue /
start_dev: it FILES a prompt, it does not start development.

    raw input  ->  Intake Agent  ->  PyAutoMind draft/<work-type>/<target>/<name>.md
                                      (with a light Type/Target/Difficulty/…
                                       header — no YAML)

Boundary (see AGENTS.md): `/route` infers a work-type and *dispatches* (starts
dev now); intake infers a work-type and *files a prompt* (defers). Low-confidence
classification lands in `triage/` — the existing unclassified bucket, reused not
reinvented. Difficulty is OWNED here (scope is decided during the intake
back-and-forth) and persisted into the header via the shared sizing faculty, so
the Feature Agent later trusts the same number — unless the author already
declared one in the raw text, which outranks the estimate (see "human-declared
header fields").

Stdlib only. Writes ONLY under --apply; every other path is read-only.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import math
import os
import re
import sys
from pathlib import Path

# The shared sizing faculty: prompt parsing, the PyAutoMind taxonomy/vocabulary,
# repo resolution (incl. the organism repos), and the difficulty heuristic. Both
# the Feature Agent and this agent consult it — one source of truth for sizing.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent / "faculties" / "sizing"))
try:
    from _sizing import (  # noqa: E402
        WORK_TYPES, HUMAN_REVIEW, MANUAL_ONLY_WORK_TYPES,
        LIBRARY_REPOS, WORKSPACE_REPOS, ORGANISM_REPOS, KNOWN_REPOS,
        normalise_repo, norm_work_type,
        declared_blocked, declared_header, LANE_VALUES, _STILL_WAITS, _body_map_specs,
        declared_inline, effective_difficulty, strip_declarations, _hits,
        effective_consequence, effective_unattended, effective_review_minutes,
        policy as _sizing_policy,
    )
except (OSError, ValueError) as exc:   # no Mind, or two under the root
    if __name__ != "__main__":
        raise
    print(f"intake: {exc}", file=sys.stderr)
    sys.exit(4)

# The memory faculty, imported rather than shelled out to: intake files prompts
# in bulk and a subprocess per prompt would pay the interpreter start-up every
# time. It is the same ranking function the `/memory` verb prints.
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "faculties" / "memory"))
import _memory  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from _pyauto_root import pyauto_root  # noqa: E402
from _repo_paths import manifest_field, repo_path  # noqa: E402

# The shared board theme: the one place that answers "what does a one-tap board
# look like". Presentation only — the stylesheet, the hero, the pills — so this
# page and the Brain board are visibly the same family (board/_theme.py).
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "board"))
from _theme import (  # noqa: E402
    section_layout,
    JS as _THEME_JS, boards_footer, css as _theme_css, hero, orchestration_panel, pills,
    normalize_refresh_stamp,
    attr as _attr, md_cell as _cell, pages_url as _pages_url,
)
# The organ-cockpit feed contract (board/_state.py, state.json v1) — the same
# constructor the Brain board uses, so this renderer cannot write a feed the
# cockpit would reject.
from _state import build_state  # noqa: E402

# The batch-status box: one reading of "is a batch in flight", shared with
# the Cortex's dashboard (agents/conductors/batch/_status.py). Not `_batch`
# itself: its `read_record` has no `member_re` param and its member grammar
# (outcomes hold spaces) needs a post-split `_status`'s generic groupdict
# extraction cannot carry — see `_dev_member` below.
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "agents"
                       / "conductors" / "batch"))
from _status import (  # noqa: E402
    PROCESS_LABEL, dev_status, pick_slot, process_label, read_record,
    render_html as _shift_html, render_md as _shift_md,
    badge as _shift_badge, is_live as _shift_live, to_review as _shift_to_review,
    runs as _shift_runs, last_shift, cloud_keys, cloud_status, is_cloud, UNDELIVERED,
)
# The human's steering files (queue.md, goals.md): readers shared with the
# batch planner and `batch brief --new`. `read_queue` IS the planner's reader,
# so a row's ★ `#n` is the planner's rank.
from _steer import queue_ranks, read_goals, read_queue, read_queue_entries  # noqa: E402
# The questions inbox: the batch conductor's reader, so the page and the
# watcher read `questions.md` one way.
import _questions  # noqa: E402

# The close-out guard (strong-evidence `looks-shipped` flags): the detector and
# the one reader the dashboard and the batch planner share.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _shipped  # noqa: E402

THEME_ORGAN = "mind"  # whose logo this page wears

# --- work-type classification -------------------------------------------------
# Keyword signals per work-type. The classifier scores each type by keyword hits
# (word-boundary prefix match via _sizing._hits) and picks the strongest; ties /
# zero-signal fall to `triage`. `feature` verbs are the natural default for "I
# want X", so they are broad — but bug/test/docs/etc. win when their signals fire.
WORK_TYPE_SIGNALS = {
    "bug": ["bug", "crash", "regression", "fails", "failing", "broken", "error",
            "traceback", "incorrect", "wrong", "nan", "exception", "does not work",
            "doesn't work", "raises", "stack trace", "segfault"],
    "test": ["test", "smoke test", "coverage", "parity", "unit test",
             "regression test", "pytest", "assert"],
    "docs": ["document", "docs", "tutorial", "notebook", "example script",
             "guide", "readme", "docstring", "walkthrough", "how-to", "howto"],
    "refactor": ["refactor", "restructure", "reorganise", "reorganize", "rename",
                 "tidy", "decouple", "clean up", "cleanup the", "extract into",
                 "split out", "no behaviour change", "no behavior change"],
    "release": ["release", "pypi", "changelog", "version bump", "tag a",
                "packaging", "deploy", "wheel"],
    "maintenance": ["dependency", "dependencies", "bump", "upgrade", "pin ",
                    "version cap", "tech debt", "hygiene", "housekeeping"],
    "research": ["research", "investigate", "explore", "study", "figure out",
                 "open question", "not sure", "design note", "scoping",
                 "literature", "compare approaches"],
    # `_hits` is word-boundary *prefix* matching, so keep bare stems that would
    # over-fire out: "add " (with the space) matches "add X" but not "address"/
    # "additional"; "new " not "renew".
    "feature": ["add ", "implement", "support", "introduce", "enable", "new ",
                "extend", "build a", "create a", "capability", "feature"],
}
# Order used to break exact-score ties (more specific intent wins over feature).
TYPE_PRECEDENCE = ["bug", "test", "docs", "refactor", "release", "maintenance",
                   "research", "feature"]

# --- target inference ---------------------------------------------------------
# When no @RepoName resolves a target, guess the domain from keywords. Maps a
# domain keyword -> the target folder (second-folder slug) it belongs under.
TARGET_SIGNALS = _sizing_policy()["target_signals"]

# Human-readable display name for the header's `Target:` line. Derived from the
# body map, which holds every repo's name in its real capitalisation; only the
# rows a body map cannot know are written out: the pre-rename spellings and the
# workspace bucket.
def _repo_display() -> dict:
    out = {
        normalise_repo(name): name
        for name in _body_map_specs()
    }
    out.update({
        "autoconf": out.get("autonerves", "autonerves"),      # pre-rename spelling
        "pyautobuild": out.get("pyautohands", "pyautohands"),  # pre-rename spelling
        "autobuild": out.get("pyautohands", "pyautohands"),    # pre-rename package
        "workspaces": "workspaces",                            # a bucket, not a repo
    })
    return out


REPO_DISPLAY = _repo_display()
PRIORITY_HIGH = ["urgent", "asap", "blocker", "blocking", "critical", "important",
                 "high priority", "must fix", "regression"]
PRIORITY_LOW = ["someday", "nice to have", "eventually", "low priority", "minor",
                "when there is time", "backlog"]


def _slug(text: str, maxwords: int = 7) -> str:
    words = re.findall(r"[A-Za-z0-9]+", text.lower())
    slug = "_".join(words[:maxwords])
    return slug[:48].strip("_") or "untitled"


# Words that must never be the last one in a truncated title: a cut landing
# on "the" or "which" reads as a rendering bug rather than a summary.
_DANGLING = {
    "a", "an", "and", "are", "as", "at", "but", "by", "can", "for", "from",
    "if", "in", "into", "is", "it", "its", "of", "on", "or", "our", "over",
    "one", "other", "per", "so", "than", "that", "the", "their", "then",
    "this", "to", "up", "via", "we", "what", "when", "which", "while",
    "with", "without",
}
# The part of `_DANGLING` that also never ends a whole title: "Turn the cache
# on" and "What the solver is for" are complete, "fix the" is not.
_CUT_ENDINGS = {"a", "an", "and", "but", "or", "our", "than", "the", "their"}
TITLE_WORDS = 12
# The maintenance writer used to cut a heading at 90 characters after its lead
# (`_maintain_write._title_text` now ends it at a word), so a heading of exactly
# that length stops wherever it fell: "excludes the newe".
_WRITER_CUT = re.compile(r"(?:Maintenance|Heart green): .{90}")


def _cut_short(text: str) -> bool:
    """Whether a heading was cut before it was filed: it leaves a bracket or a
    backtick open, or its last word is one no title ends with."""
    last = (text.split() or [""])[-1]   # as written: "Path A" is whole
    return (text.count("(") > text.count(")") or text.count("`") % 2 == 1
            or last in _CUT_ENDINGS)


def _shorten(words: list) -> str:
    """`words` cut to a title, ending somewhere a reader can stop.

    Trailing function words are dropped, an orphaned opening bracket is
    dropped with the fragment it opened, and an unpaired backtick is dropped
    so the code span cannot bleed into the rest of the page. An ellipsis
    marks that there was more — a silent cut is indistinguishable from a
    title that simply ends badly.
    """
    kept = list(words[:TITLE_WORDS])
    while kept and kept[-1].lower().strip("(,;:—-") in _DANGLING:
        kept.pop()
    out = " ".join(kept).rstrip(" ,;:—-([{")
    if out.count("(") > out.count(")"):
        out = out[:out.rindex("(")].rstrip(" ,;:—-")
    if out.count("`") % 2:
        out = out[:out.rindex("`")].rstrip(" ,;:—-")
    # Every guard above can eat the whole thing (a title that opens with a
    # bracket, say) — fall back to the plain cut rather than to nothing.
    return (out or " ".join(words[:TITLE_WORDS])) + "…"


# A full stop that does not end a sentence: after one of these words, or after
# a dotted abbreviation ("w.r.t.", "e.g.", "i.e.").
_ABBREVIATIONS = {"al", "approx", "cf", "eq", "etc", "fig", "ref", "sec", "vs"}


def _first_sentence(text: str) -> str:
    for m in re.finditer(r"(?<=[a-z])[.?!]\s", text):
        word = text[:m.start()].split()[-1].lstrip("([{'\"`").lower()
        if text[m.start()] == "." and ("." in word or word in _ABBREVIATIONS):
            continue
        return text[:m.start()]
    return text


def _after_front_matter(lines: list) -> list:
    """`lines` without a leading `---` … `---` YAML block, nor any header lines
    between it and the first heading."""
    start = next((i for i, line in enumerate(lines) if line.strip()), 0)
    if lines and lines[start].strip() == "---":
        for i in range(start + 1, len(lines)):
            if lines[i].strip() == "---":
                rest = lines[i + 1:]
                return next((rest[n:] for n, line in enumerate(rest)
                             if line.startswith("#")), rest)
    return lines


def _title(text: str) -> str:
    """First markdown heading, else first non-empty line, trimmed to a title."""
    for line in _after_front_matter(text.splitlines()):
        s = line.strip()
        if not s or re.fullmatch(r"-{3,}", s):
            continue
        s = s.lstrip("#").strip().rstrip(":").rstrip(".")
        # Keep it title-length: first sentence / ~12 words.
        s = _first_sentence(s)
        words = s.split()
        if not words:
            return "Untitled"
        if len(words) <= TITLE_WORDS and not _cut_short(s):
            return " ".join(words) + ("…" if _WRITER_CUT.fullmatch(s) else "")
        return _shorten(words)
    return "Untitled"


def _repos_in(text: str) -> list:
    # Resolve both @RepoName mentions and bare repo names — a raw text dump often
    # writes "autolens" / "pyautobrain", not "@PyAutoLens". The known-repo names
    # all carry an auto/pyauto/howto stem, so a word-boundary match is safe (it
    # will not fire on generic words, and \b keeps "autolens" out of
    # "autolens_workspace").
    found = {normalise_repo(m) for m in re.findall(r"@[A-Za-z0-9._/-]+", text)}
    low = text.lower()
    for token in KNOWN_REPOS:
        if re.search(r"\b" + re.escape(token) + r"\b", low):
            found.add(normalise_repo(token))
    return sorted(m for m in found if m in KNOWN_REPOS)


# --- the declared header block ------------------------------------------------
# Raw input is often a pasted prompt that already carries a header block. The
# sizing faculty's `declared_header` returns None for a value it does not
# recognise, so intake reads the RAW declared values itself and says what it
# did with them.
#
# Unknown declared types are not a hard error: an `intake ideas` batch must not
# abort on one bullet. Common near-misses map through this table with a visible
# note; anything else files to triage/ with a note naming the valid set.
_TYPE_ALIASES = {
    "hygiene": "maintenance",
    "upkeep": "maintenance",
    "tests": "test",
    "documentation": "docs",
}

# Keys that may sit in a prompt's leading header block. `Repos:`/`Themes:` are
# the list keys (a bare `Key:` then `- ` bullets).
_HEADER_BLOCK_KEYS = (
    "type", "target", "difficulty", "autonomy", "priority", "status", "issued",
    "filed", "epic", "phase", "blocked-by", "closes-when",
    "consequence", "witness", "review-minutes", "unattended", "lane", "memory",
    "repos", "themes",
)
_LIST_KEYS = ("repos", "themes")
# A block counts as a header only if it declares at least one of these — a lone
# free-text key ("Status: the dashboard is stale …") is a sentence, not a header.
_ANCHOR_KEYS = ("type", "target", "repos", "difficulty", "autonomy", "priority")
_BLOCK_KEY_RE = re.compile(
    r"^(" + "|".join(re.escape(k) for k in _HEADER_BLOCK_KEYS) + r")\s*:\s*(.*)$",
    re.I)


def _split_header(text: str):
    """(heading, header_lines, body) for a prompt-shaped raw input.

    Strips a leading `# heading` plus the contiguous header block that follows
    it, but only when that block is made of KNOWN header keys (with `Repos:` /
    `Themes:` bullets and blank lines), declares at least one anchor key, and is
    closed by a blank line or the end of the text. Anything else — a first line
    that merely opens with "Status:" in a running paragraph, say — is prose and
    is returned untouched as the body, with an empty heading and no header.
    """
    lines = text.splitlines()
    i, n = 0, len(lines)
    while i < n and not lines[i].strip():
        i += 1
    heading = ""
    if i < n and re.match(r"^#\s+\S", lines[i].strip()):
        heading = lines[i].strip().lstrip("#").strip()
        i += 1
    block, keys, in_list, j = [], set(), False, i
    while j < n:
        s = lines[j].strip()
        if not s:
            in_list = False
            if keys and j + 1 < n and lines[j + 1].strip() and \
                    not _BLOCK_KEY_RE.match(lines[j + 1].strip()):
                break  # blank line closing the block, prose follows
            j += 1
            continue
        if in_list and _LIST_BULLET.match(lines[j]):
            block.append(lines[j])
            j += 1
            continue
        m = _BLOCK_KEY_RE.match(s)
        if not m:
            break
        key = m.group(1).lower()
        if key in _LIST_KEYS and not m.group(2).strip():
            in_list = True
        elif key in _LIST_KEYS or m.group(2).strip():
            in_list = False
        else:
            break  # a bare non-list key is not a header line
        keys.add(key)
        block.append(lines[j])
        j += 1
    closed = j >= n or not lines[j].strip()
    body = "\n".join(lines[j:]).strip()
    if not (keys & set(_ANCHOR_KEYS)) or not closed or not re.search(r"\w", body):
        # No header block. A heading alone is still the title source, but the
        # body is left verbatim so nothing the author wrote is dropped.
        return heading, [], text
    return heading, block, body


def _declared_type(raw: str | None):
    """(work_type or None, note or None) for a raw declared `Type:` value."""
    if not raw:
        return None, None
    value = norm_work_type(raw.split(" #", 1)[0])
    if value in WORK_TYPES:
        return value, None
    if value in _TYPE_ALIASES:
        mapped = _TYPE_ALIASES[value]
        return mapped, (f"Type {raw.strip()} declared → unknown, using {mapped}.")
    return None, (f"Type {raw.strip()} declared is not a work type (valid: "
                  f"{', '.join(sorted(WORK_TYPES))}) — filed to triage/ for a "
                  "human to re-home.")


def _declared_target(raw: str | None):
    """(target key or None, note or None) for a raw declared `Target:` value."""
    if not raw:
        return None, None
    value = raw.split(" #", 1)[0].strip().strip("`*_")
    t = normalise_repo(value)
    if t in KNOWN_REPOS or t == "workspaces":
        return t, None
    return None, (f"Target {value} declared is not a known repo — inferred "
                  "the target from the prose instead.")


def _declared_repos(raw: list):
    """(repos in declared order, notes) for a raw declared `Repos:` list."""
    repos, notes = [], []
    for item in raw:
        value = item.split(" #", 1)[0].strip().strip("`*_").strip()
        r = normalise_repo(value)
        if r in KNOWN_REPOS:
            if r not in repos:
                repos.append(r)
        elif value:
            notes.append(f"Repos entry {value} declared is not a known repo — "
                         "dropped.")
    return repos, notes


def classify_work_type(text: str):
    """Return (work_type, confidence, per_type_hits).

    `MANUAL_ONLY_WORK_TYPES` (today: `human_review`) can never come out of here.
    They are not a reading of the prose — they are a human saying "this needs my
    eyes" — so they are filtered out of the signal sets rather than merely
    absent from them, and only a `Type:` declaration reaches them.
    """
    scores = {}
    for wt, sigs in WORK_TYPE_SIGNALS.items():
        if wt in MANUAL_ONLY_WORK_TYPES:
            continue
        # Word-boundary prefix match (shared _hits) — not plain substring, so
        # "add" does not fire on "address" and "test" not on "latest".
        hits = _hits(text, sigs)
        if hits:
            scores[wt] = hits
    if not scores:
        return "triage", "low", {}
    best = max(scores, key=lambda k: (len(scores[k]), -TYPE_PRECEDENCE.index(k)))
    top = len(scores[best])
    contenders = [k for k in scores if len(scores[k]) == top]
    # A confident call needs a clear winner; a tie across dissimilar types (e.g.
    # bug vs feature both at 1) is genuinely ambiguous -> triage.
    if len(contenders) > 1 and best != "feature" and "feature" not in contenders:
        # Distinct non-feature types tied: unclear which kind of work this is.
        if len({c for c in contenders}) > 1:
            return "triage", "low", scores
    conf = "high" if top >= 2 else "medium"
    return best, conf, scores


def infer_target(text: str, repos: list):
    """Return (target_folder, primary_repo_display, resolved_repos)."""
    lib = [r for r in repos if r in LIBRARY_REPOS]
    wsp = [r for r in repos if r in WORKSPACE_REPOS]
    org = [r for r in repos if r in ORGANISM_REPOS]
    # Primary target folder preference: library repo, then organism, then
    # workspace bucket. (A library+workspace task still targets its library.)
    if lib:
        return lib[0], REPO_DISPLAY.get(lib[0], lib[0]), repos
    if org:
        return org[0], REPO_DISPLAY.get(org[0], org[0]), repos
    if wsp:
        return "workspaces", "workspaces", repos
    # No @mention resolved — guess the domain from keywords.
    low = text.lower()
    for tgt, sigs in TARGET_SIGNALS.items():
        if any(re.search(r"\b" + re.escape(s), low) for s in sigs):
            return tgt, REPO_DISPLAY.get(tgt, tgt), repos
    return "?", "?", repos


def infer_workflow(target: str, repos: list):
    lib = [r for r in repos if r in LIBRARY_REPOS]
    wsp = [r for r in repos if r in WORKSPACE_REPOS]
    org = [r for r in repos if r in ORGANISM_REPOS]
    if lib and wsp:
        return "combined"
    if lib or target in LIBRARY_REPOS:
        return "library"
    if org or target in ORGANISM_REPOS:
        return "infrastructure"
    if wsp or target == "workspaces":
        return "workspace"
    return "unknown"


def infer_priority(text: str) -> str:
    low = text.lower()
    if any(k in low for k in PRIORITY_HIGH):
        return "high"
    if any(k in low for k in PRIORITY_LOW):
        return "low"
    return "normal"


def infer_autonomy(level: str, factors: dict) -> str:
    """safe | supervised | human-required.

    Repo count is deliberately not an input: it is blast radius, which
    `estimate_difficulty` already prices (2 points per repo beyond the first),
    while this field encodes whether a HUMAN'S JUDGEMENT is required. Nor are
    the ambiguity keywords a `supervised` trigger — they fire on most prompts,
    well-written or not. See AUTONOMY.md "Multi-repo autonomy experiment".
    """
    if factors["human_judgement"] and factors["repos_affected"] == 0:
        return "human-required"          # unscoped / needs a design decision
    if factors["architectural_risk"] or level in ("large", "too-large"):
        return "supervised"
    return "safe"


def analyse(text: str, source: str, themes=None, lane=None):
    """Classify raw text into a full IntakeDecision (never writes).

    `themes` is the optional `Themes:` keyword list the caller assigns at
    formalisation (primary first). Absent, any `Themes:` block the raw input
    already carries is kept; absent that too, the prompt is simply un-themed —
    formalisation never waits on a theme.

    `lane` is an EXPLICIT lane from the filer (`classify --lane any`). With
    none, a `Lane:` header in the text, else a lane inferred from a resource
    signal. With none of the three the decision carries `lane: None` and a
    `lane_refusal`, and `write_prompt` refuses to file it.
    """
    # A pasted prompt's own header block: read its raw Type/Target/Repos so a
    # value the faculty does not recognise is reported, not silently replaced
    # by inference, and keep it out of the title.
    heading, header_lines, body = _split_header(text)
    raw_header = parse_header(text)
    notes = []
    declared_repos, repo_notes = _declared_repos(parse_list_header(text, "Repos"))
    notes += repo_notes
    # Declared repos are taken as written, in order; prose mentions add nothing.
    repos = declared_repos or _repos_in(text)
    # What the input DECLARES outranks what its prose merely suggests — the same
    # rule the feature and bug conductors apply (the faculty owns it). Raw
    # conception input may carry a full header block (a pasted prompt) or state
    # a key mid-sentence, so both readers run; header lines win a tie.
    inline, decl_spans = declared_inline(text)
    header = declared_header(text)
    declared = {k: v for k, v in {
        "difficulty": header["declared_difficulty"] or inline.get("difficulty"),
        "autonomy": header["declared_autonomy"] or inline.get("autonomy"),
        "priority": header["priority"] or inline.get("priority"),
        "type": header["declared_type"] or inline.get("type"),
    }.items() if v}

    work_type, confidence, type_hits = classify_work_type(text)
    if not declared.get("type") and raw_header.get("type"):
        mapped, type_note = _declared_type(raw_header["type"])
        if type_note:
            notes.append(type_note)
        if mapped:
            declared["type"] = mapped
        else:
            # Unknown and unmapped: the inferred type rides along as the
            # provisional guess, but the filing goes to triage/.
            confidence = "low"
    if declared.get("type"):
        work_type, confidence = declared["type"], "high"
    declared_target, target_note = _declared_target(raw_header.get("target"))
    if target_note:
        notes.append(target_note)
    if declared_target:
        target, target_display = (declared_target,
                                  REPO_DISPLAY.get(declared_target, declared_target))
    else:
        target, target_display, repos = infer_target(text, repos)

    # Build a prompt-shaped dict the shared sizing faculty understands.
    p = {"text": text, "repos": repos, "words": len(text.split()),
         "target": target, "work_type": work_type,
         "declared_difficulty": declared.get("difficulty")}
    level, score, factors, estimated = effective_difficulty(p)

    # `Witness:` can never be derived: it is a promise about evidence the work
    # will produce, and the value of the field is that its ABSENCE is
    # informative. Read if declared, left absent otherwise, which correctly
    # grades the prompt `judge`.
    p["witness"] = header.get("witness")
    p["declared_consequence"] = header.get("declared_consequence")
    p["declared_unattended"] = header.get("declared_unattended")
    p["declared_review_minutes"] = header.get("declared_review_minutes")
    p["declared_autonomy"] = header["declared_autonomy"] or inline.get("autonomy")
    consequence, consequence_why, consequence_derived = effective_consequence(p, factors)
    unattended, unattended_why, unattended_derived = effective_unattended(
        p, level, factors, estimated)
    review_minutes, review_minutes_derived = effective_review_minutes(
        p, consequence, level)

    autonomy = declared.get("autonomy") or infer_autonomy(level, factors)
    priority = declared.get("priority") or infer_priority(text)
    workflow = infer_workflow(target, repos)

    themes = [k for k in dict.fromkeys(_theme_key(t) for t in (themes or []))
              if k] or parse_theme_list(text)

    if heading or header_lines:
        # Title from the heading, else the first line after the header block —
        # never a header line itself.
        title_src = heading or body
        title = _title(strip_declarations(title_src, declared_inline(title_src)[1]))
    else:
        title = _title(strip_declarations(text, decl_spans))
    slug = _slug(title)
    folder = work_type if confidence != "low" else "triage"
    if folder == HUMAN_REVIEW:
        # A declared human review is never demoted. `triage/` means "nobody has
        # classified this"; here a human has, and the thing being reviewed is
        # shipped work whose target may live in a completion record rather than
        # in an @RepoName the body happens to repeat. Unresolved target files
        # flat under the work-type, the way triage/ does.
        proposed = (f"draft/{folder}/{target}/{slug}.md" if target != "?"
                    else f"draft/{folder}/{slug}.md")
    elif folder == "triage":
        proposed = f"draft/triage/{slug}.md"
    elif target != "?":
        proposed = f"draft/{folder}/{target}/{slug}.md"
    else:
        proposed = f"draft/triage/{slug}.md"
        folder = "triage"

    # `Type:` matches the destination folder (PyAutoMind convention). For a
    # low-confidence triage filing that means `Type: triage`, not the provisional
    # guess — the guess still rides in the IntakeDecision's `work_type` field.
    # The filer's explicit lane wins, then a `Lane:` header in the text, then
    # a resource signal the text names. "No signal" is NOT `any` (AUTONOMY.md
    # "M2 rulings"): an unattended planner excludes a draft with no `Lane:`,
    # so where the work can run must be decided at filing, by a person or by
    # a signal — never defaulted. `write_prompt` refuses a decision with none.
    if lane:
        lane, lane_source = lane.lower(), "explicit"
    elif header.get("lane"):
        lane, lane_source = header["lane"], "declared"
    else:
        lane = infer_lane(text)
        lane, lane_source = (lane, "inferred") if lane != "any" else (None, None)
    header = _render_header(title, folder, target_display, repos, level,
                            autonomy, priority, themes,
                            consequence=consequence, witness=p["witness"],
                            review_minutes=review_minutes,
                            unattended=unattended,
                            passthrough=_declared_passthrough(header_lines),
                            lane=lane)
    decision_lane = {"lane": lane, "lane_source": lane_source,
                     "lane_refusal": "" if lane else LANE_REFUSAL}
    return {
        "source": source,
        "title": title,
        "work_type": work_type,
        "classification_confidence": confidence,
        "work_type_source": "declared" if declared.get("type") else "inferred",
        "type_signals": type_hits,
        "target": target,
        "target_display": target_display,
        "target_source": "declared" if declared_target else "inferred",
        "repos_affected": repos,
        "repos_source": "declared" if declared_repos else "inferred",
        "themes": themes,
        "difficulty": level,
        "difficulty_score": score,
        "difficulty_factors": factors,
        "difficulty_declared": declared.get("difficulty"),
        "difficulty_derived": estimated,
        "difficulty_disagreement": (
            "difficulty" in declared and estimated != level
        ),
        "difficulty_source": "declared" if "difficulty" in declared else "estimated",
        "autonomy": autonomy,
        "autonomy_source": "declared" if "autonomy" in declared else "inferred",
        "consequence": consequence,
        "consequence_derived": consequence_derived,
        "consequence_why": consequence_why,
        "witness": p["witness"],
        "review_minutes": review_minutes,
        "review_minutes_derived": review_minutes_derived,
        "unattended": unattended,
        "unattended_derived": unattended_derived,
        "unattended_why": unattended_why,
        "priority": priority,
        "priority_source": "declared" if "priority" in declared else "inferred",
        "declared_fields": declared,
        "workflow": workflow,
        "proposed_path": proposed,
        "header": header,
        "risks": notes + _risks(level, factors, confidence, target, declared,
                                estimated, witness=p["witness"],
                                consequence=consequence),
        "next_action": _next_action(proposed, confidence, folder),
        "slice_offer": slice_offer(proposed, unattended),
        **decision_lane,
    }


#: Why intake will not file a draft whose lane nobody decided, and how to
#: decide it (AUTONOMY.md "M2 rulings").
LANE_REFUSAL = (
    "refused — no Lane: the text names no resource (RAL, GPU, /mnt data, "
    "private data), so where this can run is undecided, and an unattended "
    "shift excludes a draft with no Lane. Declare one: add a header line "
    f"`Lane: <{' | '.join(LANE_VALUES)}>` to the text, or pass "
    "`--lane any` (or another lane) to `intake classify` / `intake ideas`.")


class LaneRequired(ValueError):
    """`write_prompt` was handed a decision with no lane."""


# Optional header keys a raw input may declare that classification never
# derives, so they are carried through verbatim — without them an epic member
# files as a standalone pick dated by file mtime. Written after `Status:` in
# `_HEADER_BLOCK_KEYS` order; `Lane:` rides with the review-cost keys instead,
# below `Unattended:`.
PASSTHROUGH_KEYS = ("filed", "epic", "phase", "blocked-by", "closes-when")
_PASSTHROUGH_RE = re.compile(
    r"^(Filed|Epic|Phase|Blocked-by|Closes-when):\s*(\S.*?)\s*$", re.I)


def _declared_passthrough(header_lines) -> list[tuple[str, str]]:
    """`(Key, value)` for each pass-through key in the input's header block.

    First occurrence wins, except `Blocked-by:` / `Closes-when:`, which a
    prompt may repeat (one gate per line) and so are all kept, in order.
    """
    found: dict[str, list[str]] = {}
    for line in header_lines:
        m = _PASSTHROUGH_RE.match(line.strip())
        if not m:
            continue
        key = m.group(1).lower()
        if key in ("blocked-by", "closes-when") or key not in found:
            found.setdefault(key, []).append(m.group(2))
    return [(k.capitalize(), v) for k in PASSTHROUGH_KEYS for v in found.get(k, [])]


# Resource lanes inferred from the text. Order is precedence: a prompt that
# needs RAL and the GPU is a RAL task, because RAL is the scarcer gateway.
# Deliberately narrow — a loose pattern routes cloud-runnable work off the
# cloud, which is the failure the lane exists to prevent.
#
# An unambiguous mechanism (`sbatch`, `SLURM`, `--gres`, a `/mnt/ral` or
# `/mnt/<drive>` path, CUDA, the laptop GPU, "private data") is a requirement
# wherever it appears. A bare resource NAME — RAL, A100, HPC, GPU — is not:
# drafts mention them as context ("GPU runs are unaffected"). Those count only
# in a requirement context: the title or the `Witness:` line, or a phrase that
# puts the work there ("re-run ... on the A100", "needs a GPU", "clean up ...
# on RAL"). A negated mention never counts. A100 and HPC are RAL resources; a
# GPU is the laptop's. The Lane backfill (`bin/lane_backfill.py`) reads this
# same table, so filing and backfill cannot drift apart.
LANE_ORDER = ("ral", "gpu", "wsl-data", "local-dev")
LANE_SIGNALS = (
    ("ral", re.compile(r"\bSLURM\b|\bsbatch\b|\bsqueue\b|--gres\b|euclid_jump"
                       r"|/mnt/ral\b")),
    ("gpu", re.compile(r"\bCUDA\b|laptop GPU|\bGPU\b on the laptop", re.I)),
    ("wsl-data", re.compile(r"/mnt/[a-z]\b|Workspace/Science\b")),
    ("local-dev", re.compile(r"\bprivate (?:data|datasets?|catalogues?)\b", re.I)),
)
#: Resource names that need a requirement context, by lane.
LANE_RESOURCES = (
    ("ral", r"RAL|A100s?|HPC"),
    ("gpu", r"GPUs?"),
)
_RUN_VERBS = (r"(?i:run|runs|ran|running|re-?run|reruns?|time|timed|profile[sd]?|"
              r"measure[sd]?|benchmark(?:ed|s)?|reproduce[sd]?|fit|fits|test(?:ed)?|"
              r"execute[sd]?)")


#: Housekeeping on a remote filesystem needs a login there as much as a run
#: does. Imperative forms only: "deleted from RAL" is history. What is cleaned
#: must be something on a disk, named right before "on RAL": "delete the section
#: on RAL" is documentation work.
_SITE_VERBS = r"(?i:clean(?:ing)?[ -]?up|delete|remove|prune|rsync)"
_SITE_OBJECTS = (r"(?i:clones?|checkouts?|worktrees?|mirrors?|files?|folders?|"
                 r"director(?:y|ies)|outputs?|leftovers?)")
#: The one resource that is a filesystem as well as a processor.
_SITES = "RAL"


def _requirement_patterns(names: str) -> tuple:
    # "rerun on the HPC" is how drafts weigh an OPTION; HPC needs the title,
    # the Witness:, a submit or a need — never a bare "on the HPC".
    placed = "|".join(n for n in names.split("|") if n != "HPC")
    site = () if _SITES not in names.split("|") else (
        re.compile(rf"\b{_SITE_VERBS}\b[^.\n]{{0,60}}?\b{_SITE_OBJECTS}\s+"
                   rf"(?:on|from)\s+(?:the\s+)?{_SITES}\b"),
        re.compile(rf"\b{_SITES}\s+(?:{_SITE_OBJECTS}\s+)?(?i:clean[ -]?up)\b"),
    )
    return site + (
        re.compile(rf"\b{_RUN_VERBS}\b[^.\n]{{0,40}}?\b(?:on|with)\s+"
                   rf"(?:the\s+|an?\s+|\d+\s+|two\s+|four\s+|eight\s+)?(?:RAL\s+)?"
                   rf"(?:{placed})\b"),
        re.compile(rf"\b(?i:submit)\w*\b[^.\n]{{0,30}}?\b(?:to|on)\s+(?:the\s+)?(?:{names})\b"),
        re.compile(rf"\b(?i:needs?|requires?|requiring)\b[^.\n]{{0,30}}?\b(?:{names})\b"),
    )


_NEGATION = re.compile(r"\bnot\b|n't\b|\bno longer\b|\bunaffected\b|\bwithout\b"
                       r"|\bnever\b|\bnor\b", re.I)


#: What ends a clause: a dash too ("needs the A100 — not the laptop"), but not
#: a hyphen inside a word or a flag (`CPU-only`, `--gres`).
_CLAUSE_END = re.compile(r"[.\n;—]|\s(?:–|--?)\s")


#: A dash straight after the negation word opens an aside; what it negates
#: comes after the aside: "do not - under any circumstances - re-run this".
_OPEN_NEGATION = re.compile(r"(?:\b(?:not|never|without)|n't)$", re.I)


def _negated(text: str, start: int, end: int) -> bool:
    """A negation word in the same clause as the match."""
    line = text.rfind("\n", 0, start) + 1
    ends = list(_CLAUSE_END.finditer(text, line, start))
    lo = ends[-1].end() if ends else line
    for m in reversed(ends[-2:]):   # the dash before the match, and its pair
        if m.group().strip() in (".", ";"):
            break
        if _OPEN_NEGATION.search(text[line:m.start()].rstrip()):
            return True
    after = _CLAUSE_END.search(text, end)
    return bool(_NEGATION.search(text[lo:after.start() if after else len(text)]))


def _snippet(text: str, start: int, end: int) -> str:
    lo, hi = max(0, start - 50), min(len(text), end + 50)
    return " ".join(text[lo:hi].split())


def _first(pattern, text: str, offset: int = 0):
    for m in pattern.finditer(text):
        if not _negated(text, m.start(), m.end()):
            return m.start() + offset, m.end() + offset, m.group(0)
    return None


def infer_lane_reason(text: str) -> tuple[str, str, str]:
    """`(lane, snippet, why)`: the first requirement signal, in lane
    precedence, with the words around it and the rule that fired — what a
    human skims to accept or reject a proposed lane. `("any", "", "no
    resource required")` when the text names none."""
    title = next((ln for ln in text.splitlines() if ln.startswith("# ")), "")
    witness = next((ln for ln in text.splitlines()[:40] if ln.startswith("Witness:")), "")
    for lane in LANE_ORDER:
        for sig_lane, pattern in LANE_SIGNALS:
            if sig_lane == lane and (hit := _first(pattern, text)):
                return lane, _snippet(text, hit[0], hit[1]), f"names {hit[2]!r}"
        names = dict(LANE_RESOURCES).get(lane)
        if not names:
            continue
        word = re.compile(rf"\b(?:{names})\b")
        for where, line in (("title", title), ("Witness:", witness)):
            if line and (hit := _first(word, line)):
                return lane, " ".join(line.split())[:160], f"the {where} names {hit[2]!r}"
        for pattern in _requirement_patterns(names):
            if hit := _first(pattern, text):
                return lane, _snippet(text, hit[0], hit[1]), \
                    f"requirement: {' '.join(hit[2].split())!r}"
    return "any", "", "no resource required"


def infer_lane_evidence(text: str) -> tuple[str, str]:
    """`(lane, snippet)` — `infer_lane_reason` without the rule."""
    return infer_lane_reason(text)[:2]


def infer_lane(text: str) -> str:
    """`ral` | `gpu` | `wsl-data` | `local-dev` when the text names that
    resource, else `any`."""
    return infer_lane_evidence(text)[0]


def _render_header(title, work_type, target_display, repos, level, autonomy,
                   priority, themes=None, consequence=None, witness=None,
                   review_minutes=None, unattended=None, passthrough=(),
                   lane=None):
    lines = [f"# {title}", "", f"Type: {work_type}", f"Target: {target_display}"]
    if repos:
        lines.append("Repos:")
        lines += [f"- {REPO_DISPLAY.get(r, r)}" for r in repos]
    # `Themes:` rides directly under `Repos:` — the same list shape, and the
    # pair reads as "where the code lives, then what the work is about"
    # (vocabulary: `PyAutoMind/themes.md`). Optional and never blocking: a
    # prompt formalises with or without it.
    if themes:
        lines.append("Themes:")
        lines += [f"- {t}" for t in themes]
    lines += [f"Difficulty: {level}", f"Autonomy: {autonomy}",
              f"Priority: {priority}", "Status: formalised"]
    lines += [f"{k}: {v}" for k, v in passthrough]
    # The review-cost model rides below the difficulty block: what the work
    # costs the organism, then what it costs the human. `Witness:` is written
    # ONLY when the author supplied one — see the note in `analyse`.
    if consequence:
        lines.append(f"Consequence: {consequence}")
    if witness:
        lines.append(f"Witness: {witness}")
    if review_minutes is not None:
        lines.append(f"Review-minutes: {review_minutes}")
    if unattended:
        lines.append(f"Unattended: {unattended}")
    if lane:
        lines.append(f"Lane: {lane}")
    return "\n".join(lines)


def _risks(level, factors, confidence, target, declared=None, estimated=None,
           witness=None, consequence=None):
    out = []
    declared = declared or {}
    if "difficulty" in declared and declared["difficulty"] != estimated:
        out.append(f"Difficulty {declared['difficulty']} declared in the raw text "
                   f"— it overrides the heuristic estimate ({estimated}).")
    for field in ("autonomy", "priority"):
        if field in declared:
            out.append(f"{field.capitalize()} {declared[field]} declared in the raw "
                       f"text — taken as written, not inferred.")
    if witness is None and consequence == "judge":
        out.append("No Witness: declared — this grades `judge` (a PI's "
                   "quarter-hour) whatever its size. Naming one machine-checkable "
                   "claim now is what makes the work reviewable in minutes later.")
    if confidence == "low":
        out.append("Low classification confidence — filed to triage/ for a human "
                   "to re-home once the work type is clear.")
    if declared.get("type") in MANUAL_ONLY_WORK_TYPES:
        out.append(f"Type {declared['type']} declared — it is never inferred, so "
                   "this filing exists because a human asked for it.")
    if target == "?" and declared.get("type") != HUMAN_REVIEW:
        out.append("No target repo resolved — add an @RepoName reference or set "
                   "Target: before start_dev.")
    if factors["architectural_risk"]:
        out.append("Architectural / API risk keywords present — review scope before build.")
    if level in ("large", "too-large"):
        out.append("Large: expect to split into phased PRs at start_dev time.")
    if not out:
        out.append("Low risk; ready to formalise.")
    return out


def _next_action(proposed, confidence, work_type=None):
    if confidence == "low":
        return (f"Re-run with a clearer description or --apply to file {proposed} "
                "in triage/ for manual re-homing.")
    if work_type == HUMAN_REVIEW:
        # A human review has no dev leg to route: the work already shipped.
        # It waits on the Human review section of the Mind dashboard until a
        # person reads it and signs it off.
        return (f"Review the header, then `--apply` to write {proposed}; "
                "afterwards it stands on the dashboard's Human review section "
                "until you sign it off.")
    return (f"Review the header, then `--apply` to write {proposed}; "
            "afterwards `Use the start-dev skill. {}` routes it.".format(proposed))


def slice_offer(path: str, unattended: str) -> str:
    """The `batch slice` suggestion for a prompt that sizes `needs-slicing`.

    An offer, never an act: intake files prompts and stops. Slicing renders the
    decomposition the prompt itself declares (`## Slices`), so the human — or
    the agent that wrote the prompt — authors the cut first."""
    if unattended != "needs-slicing":
        return ""
    return ("This sizes as `Unattended: needs-slicing` — too large for one "
            "unattended run. Add a `## Slices` section (2-4 numbered items, "
            "each with its own `*Witness:*`), then "
            f"`pyauto-brain batch slice {path}` proposes the children; it "
            "writes nothing without `--apply`.")


# --- apply (the only writing path) -------------------------------------------
# --- Memory citations ---------------------------------------------------------
# Every plan is meant to consult Memory, and a step a human has to remember is
# skipped, so intake does it mechanically: every prompt it files carries the
# top PyAutoMemory pages for its own text as a `Memory:` header line.
#
# PyAutoMemory ONLY — not Mind history, not the assistant. Those are
# operational recall; this line answers "what does the science say", which a
# plan cannot reconstruct from the repo. A prompt with no hits, or filed on a
# box with no PyAutoMemory, gets no line at all: an empty `Memory:` would read
# as "nothing is known", a claim this has no standing to make.
#
# Nor does a prompt that targets an organ (the body map's `category: organ`
# repos, i.e. ORGANISM_REPOS): its subject is the organism's own machinery, so
# there is no science question and any hit is shared vocabulary.
#
# Nor is a page cited that the prompt only shares vocabulary with. The digest
# ranks by raw term counts, so a long page full of "model", "profile" and "fit"
# tops it for any prompt. A page is cited only when the query terms it shares
# that are DISTINCTIVE in PyAutoMemory — on at most MEMORY_DISTINCT_SHARE of
# its pages — carry enough weight: each scores log(N/df)/log(N) (1 for a term
# on a single page, ~0.6 at the share cut-off), and the page needs
# MEMORY_FLOOR, or MEMORY_FLOOR_PER_TERM per distinct query term when that is
# lower (a one-line idea cannot accumulate what a 200-word prompt does).
# Navigation pages (index, log, AGENTS, README, reading-queue) are never
# cited: they list sources, they are not one.
MEMORY_CITATIONS = 3
MEMORY_QUERY_WORDS = 200
MEMORY_FLOOR = 9.0
MEMORY_FLOOR_PER_TERM = 0.15
MEMORY_DISTINCT_SHARE = 0.05
MEMORY_NAV_PAGES = frozenset({"index.md", "log.md", "AGENTS.md", "README.md",
                              "reading-queue.md"})


def _memory_home() -> Path | None:
    """The workspace's PyAutoMemory checkout, or None when it has none.

    `PYAUTO_MEMORY` first, then the workspace root, as the shell
    `resolve_memory` does. Never the Mind checkout's parent: for a Mind
    worktree that directory holds other tasks' checkouts, not the workspace.
    A checkout that cannot be resolved costs the citations, not the filing.
    """
    override = os.environ.get("PYAUTO_MEMORY", "")
    try:
        home = Path(override) if override else repo_path(pyauto_root(), "PyAutoMemory")
    except (OSError, ValueError) as exc:
        print(f"intake: no Memory citations: {exc}", file=sys.stderr)
        return None
    return home if home.is_dir() else None


def memory_citations(title: str, body_text: str,
                     limit: int = MEMORY_CITATIONS) -> list:
    """The top PyAutoMemory pages for this prompt, as repo-relative paths.

    The query is the title plus the head of the body: a prompt's opening states
    the problem, while its tail is usually acceptance criteria and file paths
    that match on vocabulary rather than subject. Only pages that clear the
    distinctive-term floor (see the block comment above) are returned, in the
    faculty's ranking order; navigation pages never are.
    """
    home = _memory_home()
    if home is None:
        return []
    query = " ".join(f"{title} {body_text}".split()[:MEMORY_QUERY_WORDS])
    try:
        d = _memory.digest(query, home, None, None, 10 ** 6)
        vocab = _memory_vocab(home)
    except (OSError, ValueError):
        return []
    n = len(vocab)
    terms = {t for t in d["terms"] if not t.isdigit()}
    df = {t: sum(t in words for words in vocab.values()) for t in terms}
    scale = math.log(n) if n > 1 else 1.0
    rare = {t: (math.log(n / df[t]) / scale if n > 1 else 1.0) for t in terms
            if 0 < df[t] <= max(1.0, n * MEMORY_DISTINCT_SHARE)}
    floor = min(MEMORY_FLOOR, MEMORY_FLOOR_PER_TERM * len(terms))
    cites = []
    for page in d["pages"]:  # the faculty's own order; the floor only filters
        if Path(page["page"]).name in MEMORY_NAV_PAGES:
            continue
        words = vocab.get(page["page"], set())
        if rare and sum(w for t, w in rare.items() if t in words) >= floor:
            cites.append(page["page"])
            if len(cites) >= limit:
                break
    return cites


def _memory_vocab(home: Path) -> dict:
    """{repo-relative page: its whole-word vocabulary} over PyAutoMemory."""
    vocab = {}
    for _name, base, f in _memory.surfaces(home, None, None):
        if f.stat().st_size > _memory.MAX_FILE_BYTES:
            continue
        text = f.read_text(encoding="utf-8", errors="replace").lower()
        vocab[str(f.relative_to(base))] = set(re.findall(r"[a-z0-9_]+", text))
    return vocab


def _organs_dir_repos() -> frozenset:
    """Normalised names of body-map repos checked out under `organs/`."""
    try:
        specs = _body_map_specs()
    except (OSError, KeyError, ValueError):
        return frozenset()
    return frozenset(normalise_repo(name) for name, spec in specs.items()
                     if str(spec.get("path", "")).startswith("organs/"))


_ORGANS_DIR_REPOS = _organs_dir_repos()


def _cites_memory(target: str | None) -> bool:
    """Whether a prompt with this `Target:` key carries a `Memory:` line.

    False for an organ target: see the block comment above. "Organ" here also
    covers any repo whose body-map `path` sits under `organs/` (e.g. the
    umbrella landing repo, `category: project` but organism machinery, not
    science).
    """
    key = normalise_repo(target or "")
    return key not in ORGANISM_REPOS and key not in _ORGANS_DIR_REPOS


def _with_memory(header: str, pages: list, target: str | None = None) -> str:
    """`Memory: a.md; b.md` under the optional keys, or the header unchanged.

    Unchanged when there are no pages, or when `target` is an organ repo.
    """
    if not pages or not _cites_memory(target):
        return header
    line = "Memory: " + "; ".join(pages)
    lines = header.split("\n")
    for i, text in enumerate(lines):
        if text.startswith("Priority:"):
            lines.insert(i + 1, line)
            return "\n".join(lines)
    lines.append(line)
    return "\n".join(lines)


def write_prompt(mind: Path, decision: dict, body_text: str, source_note: str):
    """Write the formal prompt file. Returns the path written (relative to mind).

    Refuses (`LaneRequired`) a decision with no lane — declared, explicit or
    inferred — before anything touches the disk."""
    if not decision.get("lane"):
        raise LaneRequired(LANE_REFUSAL)
    rel = Path(decision["proposed_path"])
    dest = mind / rel
    if dest.exists():
        stamp = _dt.date.today().isoformat().replace("-", "")
        dest = dest.with_name(f"{dest.stem}_{stamp}{dest.suffix}")
        rel = dest.relative_to(mind)
    dest.parent.mkdir(parents=True, exist_ok=True)
    date = _dt.date.today().isoformat()
    note = (f"\n\n<!-- formalised by the Intake (Conception) Agent on {date} "
            f"from {source_note} -->\n")
    # Consulted at FILING time, not at analysis time: `analyse` is pure and
    # touches no filesystem, and a citation is only worth computing for a
    # prompt that is actually going to exist. The decision carries the header
    # that was written, so `--json` reports the file's real contents.
    target = decision.get("target")
    cites = (memory_citations(decision.get("title", ""), body_text)
             if _cites_memory(target) else [])
    decision["memory"] = cites
    decision["header"] = _with_memory(decision["header"], cites, target)
    # The input's own header block (and its heading) is already rendered in
    # the decision's header — do not echo it into the body.
    _heading, header_lines, body = _split_header(body_text)
    if header_lines:
        body_text = body
    dest.write_text(decision["header"] + "\n\n" + body_text.strip() + note,
                    encoding="utf-8")
    return str(rel)


# --- census + dashboard ---------------------------------------------------------
# The header convention this agent writes (see _render_header); census parses the
# same fields back out of every filed prompt. Legacy prompts pre-date the header,
# so every field is optional — absence is reported, never fatal.
# `consequence` and `review-minutes` are in the hygiene set: both are DERIVED,
# so `intake formalise` can fill them in place like any other missing field.
#
# `witness` and `unattended` deliberately are NOT. `formalise` writes every
# field it finds missing, and a `Witness:` cannot be derived — an auto-written
# one would grade `notify` while offering a reviewer nothing to check.
# `unattended` is derived on read and never stored. The dashboard reports
# missing witnesses as its own hygiene row, where the fix is a human writing
# one.
HEADER_FIELDS = ("type", "target", "difficulty", "autonomy", "priority", "status",
                 "consequence", "review-minutes")

# `Fix:`-anchored PR reference in a draft prompt's body — the idiom a session
# writes when it fixes the bug but forgets to advance the prompt's lifecycle.
# Line-anchored so a prompt merely *citing* a PR as context is never flagged.
_FIX_PR_RE = re.compile(r"^Fix:.*(?:PR\s*#\d+|/pull/\d+)",
                        re.MULTILINE | re.IGNORECASE)

# The other half of the same failure: a prompt whose own `Status:` header says
# `shipped`, `superseded` or `absorbed` but still sits in `draft/`, rendering
# as pickable backlog. Read off the parsed header (not the body) so a prompt
# that merely *describes* shipped sibling work is never flagged.
DONE_STATUSES = ("shipped", "superseded", "absorbed", "complete", "completed",
                 "done", "retired")


#: A header line of a prompt, one that `parse_header` reads.
_HEADER_LINE = re.compile(
    r"(Type|Target|Difficulty|Autonomy|Priority|Status|"
    r"Issued|Filed|Epic|Phase|Blocked-by|"
    r"Consequence|Witness|Review-minutes|Unattended|Lane|"
    r"Memory|Source-key):\s*(\S.*)")


#: The lines at the top of a prompt in which its header is looked for.
HEADER_WINDOW = 30
_LIST_HEAD = re.compile(r"(Repos|Themes):$", re.I)
#: A header line which `parse_header` does not read (`Parent:`, `Depends-on:`), a list
#: item, or an indented line, which continues the value above it.
_HEADER_MORE = re.compile(r"[A-Za-z][\w-]*:(\s|$)|[-*]\s|\s+\S")
#: The fields of free text. Only these wrap onto lines which are not indented.
_FREE_TEXT = re.compile(r"(Witness|Blocked-by):", re.I)


def _header_lines(text: str) -> list:
    """The lines a header is read from: the first `HEADER_WINDOW`, and the rest
    of a header which is still open there (a long `Repos:` list). A header ends
    at the first line which is no part of one, so prose directly below it is not
    read. Plain lines are part of it only after a `Witness:` or `Blocked-by:`."""
    lines = text.splitlines()
    is_open = wraps = False
    for n, line in enumerate(lines):
        if not line.strip():
            is_open = wraps = False
        elif _HEADER_LINE.match(line.strip()) or _LIST_HEAD.match(line.strip()):
            # Past the window a field only goes on with a header, and opens none.
            is_open = is_open or n < HEADER_WINDOW
            wraps = wraps or bool(_FREE_TEXT.match(line.strip()))
        elif not (wraps or _HEADER_MORE.match(line)):
            is_open = False
        if n >= HEADER_WINDOW and not is_open:
            return lines[:n]
    return lines


def parse_header(text: str) -> dict:
    """Extract the light metadata header (`Field: value` lines) from a prompt.

    Only scans the top of the file (`_header_lines`) so a stray "Status:" deep in
    prose does not fire; first occurrence of each field wins. No YAML — the blessed convention.
    `Epic:`/`Phase:` are optional epic-membership fields (dashboard grouping),
    `Blocked-by:` is the declared gate the dashboard reads as "not startable on its own";
    `Filed:`/`Issued:` are the prompt's own date, keyed by the state it was in
    when that happened (PyAutoMind REFERENCE.md "Task dates"). `Source-key:`
    marks a prompt the maintenance writer generated (`generated_tier`). None
    are in HEADER_FIELDS, so their absence is never header hygiene.
    """
    fields = {}
    for line in _header_lines(text):
        m = _HEADER_LINE.match(line.strip())
        if m:
            fields.setdefault(m.group(1).lower(), m.group(2).strip())
    return fields


def _done_status(header: dict) -> str:
    """The first word of a `Status:` header that declares the work finished.

    Returns `""` for a status that is merely *about* finished work (`phases 1-3
    SHIPPED; phase 4 open`, `split (phases 1-2 SHIPPED; phase 3 open)`): only a
    status that *opens* on a done-word means the prompt itself is spent. Empty
    string is falsey, so callers read as a plain condition.
    """
    first = header.get("status", "").strip().lower().lstrip("*_`").split()
    return first[0].rstrip(":;,.") if first and \
        first[0].rstrip(":;,.") in DONE_STATUSES else ""


def _prefix_match(path: str, prefix: str) -> bool:
    """Match a census path against a user prefix, with or without `draft/`."""
    sans = path[len("draft/"):] if path.startswith("draft/") else path
    return path.startswith(prefix) or sans.startswith(prefix)


# The registry files (`active.md`, `parked.md`, `planned.md`) are the Mind's
# record of work that is no longer merely filed: an H2 slug per task, then
# `- key: value` bullets (REFERENCE.md "active.md schema"). Values run to
# paragraphs of prose, so the dashboard takes the first line of each and
# truncates — the registry file itself stays the full record.
_REG_HEAD = re.compile(r"^##\s+(\S.*?)\s*$")
_REG_FIELD = re.compile(r"^-\s+([a-z][a-z-]*):\s*(.*)$")
_ISSUE_URL = re.compile(r"https://github\.com/[^/\s]+/[^/\s]+/issues/(\d+)")
_ISO_DATE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")

# The Mind dates a task the moment it leaves the backlog (PyAutoMind
# REFERENCE.md "Task dates"). The KEY names the event; most-specific event
# first, so a task that was filed and later issued dates from its issue. A
# date sitting in some other field's prose is deliberately not read.
DATE_KEYS = ("issued", "registered", "started", "planned", "filed", "parked",
             "found", "completed", "shipped")


def _header_date(header: dict) -> str:
    """A prompt's own date from its `Issued:` / `Filed:` header, else ''.

    `Issued:` wins when a prompt carries both — it is the later, more specific
    event, and an issued prompt keeps the `Filed:` it had as a draft."""
    for key in ("issued", "filed"):
        m = _ISO_DATE.search(header.get(key) or "")
        if m:
            return m.group(1)
    return ""


def _entry_date(fields: dict) -> tuple:
    """(date, event) for a registry entry, or ('', '') when it carries none."""
    for key in DATE_KEYS:
        m = _ISO_DATE.search(fields.get(key) or "")
        if m:
            return m.group(1), key
    return "", ""


# The PR ledger keys. `library-pr:` / `workspace-pr:` are written by
# ship_library / ship_workspace, read by /prm, and schematised in
# PyAutoMind/REFERENCE.md ("The PR keys"). They are REPEATABLE — one task may
# open several PRs of a kind — so the parse below collects every occurrence
# rather than the first, which is what the rest of `parse_registry` does.
#
# `pending-release: <lib>@<pr-url>` and `release-gate: <lib>` carry the
# merged-but-unpublished chain (REFERENCE.md "The pending-release chain").
# Mind holds the LINK and the GATE; GitHub's label and the Hands release stay
# the source of truth, and this renderer never asks either at render time.
PR_KEYS = ("library-pr", "workspace-pr")
_PR_URL = re.compile(r"https://github\.com/[^/\s]+/([^/\s]+)/pull/(\d+)")
_PENDING_RELEASE = re.compile(r"([\w.-]+)@(https://\S+)")


def _pr_links(values: list) -> list:
    """`[{url, label}]` for every PR URL across a repeated key's values.

    Both written forms collapse here: one line per URL, and a single line of
    `<url>, <url>`. The label is `Repo#N`."""
    out, seen = [], set()
    for value in values or []:
        for m in _PR_URL.finditer(value):
            if m.group(0) in seen:
                continue
            seen.add(m.group(0))
            out.append({"url": m.group(0),
                        "label": f"{m.group(1)}#{m.group(2)}"})
    return out


def _pending_links(values: list) -> list:
    """`[{lib, url, label}]` for `pending-release: <lib>@<pr-url>` lines."""
    out, seen = [], set()
    for value in values or []:
        for m in _PENDING_RELEASE.finditer(value):
            url = m.group(2).rstrip(").,;")
            if url in seen:
                continue
            seen.add(url)
            pr = _PR_URL.search(url)
            out.append({"lib": m.group(1), "url": url,
                        "label": f"{pr.group(1)}#{pr.group(2)}" if pr else url})
    return out


def _gate_libs(values: list) -> list:
    """`release-gate: <lib>[, <lib>]` -> the library names, in order."""
    out = []
    for value in values or []:
        for lib in re.split(r"[,\s]+", value.strip()):
            lib = lib.strip("`")
            if lib and lib not in out:
                out.append(lib)
    return out


def parse_registry(path: Path) -> list:
    """Parse one registry file into `[{slug, issue, issue_no, status, prompt}]`.

    Tolerant by design: these files are hand-edited by many sessions, so an
    entry missing every field still yields a record (a slug alone is the task
    name a human picks from). Absent file -> empty list.
    """
    if not path.is_file():
        return []
    entries, cur = [], None
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        head = _REG_HEAD.match(line)
        if head:
            cur = {"slug": head.group(1), "issue": "", "issue_no": "",
                   "status": "", "prompt": "", "fields": {}, "multi": {},
                   "date": "", "event": ""}
            entries.append(cur)
            continue
        if cur is None:
            continue
        field = _REG_FIELD.match(line)
        if not field:
            continue
        key, value = field.group(1), field.group(2).strip()
        cur["fields"].setdefault(key, value)
        # `fields` is first-wins (how a reader scans a block); `multi` keeps
        # every occurrence, which is what the repeatable PR keys need.
        cur["multi"].setdefault(key, []).append(value)
        if key in ("issue", "status", "prompt") and not cur[key]:
            cur[key] = value
            if key == "issue":
                # The value often trails prose ("…/issues/20 (build gated)"),
                # so link the matched URL, never the whole field.
                m = _ISSUE_URL.search(value)
                if m:
                    cur["issue"], cur["issue_no"] = m.group(0), m.group(1)
    for e in entries:
        e["date"], e["event"] = _entry_date(e["fields"])
        e["prs"] = [dict(link, kind=key)
                    for key in PR_KEYS
                    for link in _pr_links(e["multi"].get(key))]
        e["pending_release"] = _pending_links(e["multi"].get("pending-release"))
        e["release_gate"] = _gate_libs(e["multi"].get("release-gate"))
    return entries


# `epics.md` — the Mind's registry of long-running multi-phase programmes.
# Same H2-slug + `- key: value` shape as active.md, but the fields differ:
# `ledger:` names the epic's canonical state file (may live in another repo),
# `title:`/`status:`/`notes:` are display prose. The dashboard's job is only
# to hand a session enough to WORK OUT where the epic stands — the ledger
# stays the single source of truth.
_EPIC_FIELDS = ("title", "ledger", "status", "notes")


def parse_epics(path: Path) -> list:
    """Parse `epics.md` into `[{slug, title, ledger, status, notes}]`.

    Tolerant like parse_registry: a slug alone still yields a record; absent
    file -> empty list (a freshly-spawned Mind has no epics).
    """
    if not path.is_file():
        return []
    entries, cur = [], None
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        head = _REG_HEAD.match(line)
        if head:
            cur = {"slug": head.group(1)}
            cur.update({k: "" for k in _EPIC_FIELDS})
            entries.append(cur)
            continue
        if cur is None:
            continue
        field = _REG_FIELD.match(line)
        if field and field.group(1) in _EPIC_FIELDS and not cur[field.group(1)]:
            cur[field.group(1)] = field.group(2).strip()
    return entries


def _epic_slug(header: dict, rel: str, ledgers: dict) -> str:
    """The epic a prompt belongs to, else "".

    Its `Epic:` header names one, sometimes with a note after the slug
    (`autonomous-orchestrators (programme M3.4)`). An epic's own ledger belongs
    to that epic with or without the header; `ledgers` is `{path: slug}`."""
    declared = header.get("epic", "").split()
    return declared[0] if declared else ledgers.get(rel, "")


def _ledger_href(e: dict) -> str:
    """The link target of an epic's ledger: a web address, or the path of a
    file of this Mind. "" for a file of another repository."""
    ledger = (e.get("ledger", "").split() or [""])[0].strip("`")
    return ledger if ledger.startswith(("https://", "draft/", "active/")) else ""


def _epic_prompt(e: dict) -> str:
    """The one-tap resume prompt: work out where the epic is, then continue.

    Deliberately a procedure, not a snapshot — any phase/issue state baked in
    here would go stale the moment the epic advances, which is exactly the
    problem the button exists to solve.

    The first line is the ledger's path when this Mind holds it: a `/queue`
    chat reads that line alone and queues the whole epic."""
    name = e.get("title") or e.get("slug", "this")
    ledger = e.get("ledger", "")
    href = _ledger_href(e)
    first = f"{href}\n" if href.endswith(".md") and not href.startswith("https://") else ""
    parts = [f"{first}Continue the '{name}' epic."]
    if ledger:
        parts.append(
            f"Its canonical state lives in {ledger} — read that ledger (and "
            "any DECISIONS/RESULTS files beside it) first.")
    parts.append(
        "Cross-check this epic's entry in PyAutoMind/epics.md, any related "
        "rows in PyAutoMind/active.md, and the referenced repos' open issues "
        "and PRs, to work out the last completed phase and what is currently "
        "in flight. Then pick the next logical step and continue it through "
        "the normal workflow (Use the start-dev skill — filing the phase's prompt first "
        "if none exists), updating the ledger as the work advances.")
    if e.get("notes"):
        parts.append(f"Note: {e['notes']}")
    return " ".join(parts)


# --- themes: what the work is ABOUT ------------------------------------------
# `Target:` says where a prompt's code LIVES — a mechanical key (one worktree
# per repo). `Themes:` says what the work is ABOUT, which may cross repos. Same list shape as `Repos:`: a bare
# `Themes:` line then `- keyword` bullets, first bullet = the PRIMARY theme.
_LIST_BULLET = re.compile(r"^\s*-\s+(\S.*?)\s*$")


def parse_list_header(text: str, field: str) -> list:
    """The `Repos:` / `Themes:` list header: a bare `Field:` then `- ` bullets.

    Scans only the top of the file — the same window `parse_header` reads — so
    a fenced example deep in a prompt's prose can never declare anything. The
    list closes at the first line that is not a bullet: the header block is
    contiguous by construction (see `_render_header`).
    """
    out, collecting = [], False
    head = re.compile(rf"^{field}:\s*$", re.I)
    for line in _header_lines(text):
        if head.match(line.strip()):
            collecting = True
            continue
        if not collecting:
            continue
        m = _LIST_BULLET.match(line)
        if not m:
            break
        out.append(m.group(1))
    return out


def _theme_key(value: str) -> str:
    """One `Themes:` bullet normalised to a vocabulary keyword."""
    return value.split("#")[0].strip().strip("`*_").strip().lower()


def parse_theme_list(text: str) -> list:
    """A prompt's `Themes:` keywords — normalised, de-duplicated, order kept.

    Preserve the author's order, with the primary theme first.
    """
    out = []
    for raw in parse_list_header(text, "Themes"):
        key = _theme_key(raw)
        if key and key not in out:
            out.append(key)
    return out


# `themes.md` — the Mind's controlled vocabulary for `Themes:`: prose plus one
# `- <keyword>: <meaning>` bullet each, so a human adds a theme by editing one
# markdown list and PyAutoBrain never holds a second copy of it.
_THEME_ENTRY = re.compile(r"^-\s+`?([A-Za-z0-9][A-Za-z0-9._-]*)`?\s*:\s*(\S.*)$")


def parse_themes(mind: Path) -> dict:
    """Parse `<mind>/themes.md` into `{keyword: one-line meaning}`.

    Tolerant like `parse_epics`, with one deliberate consequence: an absent or
    empty file yields `{}`, which DISABLES the unknown-keyword warning rather
    than flagging every keyword in the backlog. A freshly-spawned Mind has no
    vocabulary yet, and a renderer that shouted at all of it would be noise.
    """
    f = Path(mind) / "themes.md"
    if not f.is_file():
        return {}
    out: dict = {}
    for line in f.read_text(encoding="utf-8", errors="replace").splitlines():
        m = _THEME_ENTRY.match(line.strip())
        if m:
            out.setdefault(m.group(1).lower(), m.group(2).strip())
    return out


def unknown_themes(themes: list, vocab: dict) -> list:
    """The keywords a prompt declares that `themes.md` does not know."""
    if not vocab:
        return []
    return [t for t in themes if t not in vocab]


def _clip(text: str, limit: int = 130) -> str:
    """First line of a registry value, clipped at a word boundary."""
    text = text.strip().splitlines()[0].strip() if text.strip() else ""
    if len(text) <= limit:
        return text
    return text[:limit].rsplit(" ", 1)[0].rstrip(" .,;:—-") + "…"


# --- the recent feed -----------------------------------------------------------
# The one section that answers "what has been happening to the work in hand?":
# a task's recency is orthogonal to which state bucket it sits in, so the
# buckets are merged by date.
#
# Live work ONLY. The `complete/` ledger is not in this feed — it would turn
# the table into a list of receipts nobody can act on; `complete/index.md` is
# where shipped work is read.
#
# How deep the feed goes, and how much of it is on screen at once: a glance,
# not a log, with the rest one tap away.
RECENT_MAX = 50
RECENT_PAGE = 10

# The verb each event reads as in the feed. Past tense throughout — every row
# is something that already happened.
EVENT_LABEL = {"issued": "issued", "registered": "issued", "started": "started",
               "planned": "planned", "filed": "filed", "parked": "parked",
               "found": "found", "review": "flagged for review"}


def _anchor(heading: str) -> str:
    """GitHub's heading anchor for an `## <slug>` registry entry."""
    return re.sub(r"[^a-z0-9-]+", "-", heading.lower()).strip("-")


def recent_events(c: dict, limit: int = RECENT_MAX) -> list:
    """The newest events on the work in hand, newest first.

    One row per task, not per event: a task that was filed and later issued
    appears once, on its latest date (which is what `_entry_date` already picks
    per entry).

    Undated rows are absent rather than sorted to the bottom: `lifecycle.py
    dates` is where a missing date gets reported, and padding this table with
    unknowns would bury the answer it exists to give.
    """
    events = []
    for r in c.get("in_flight") or []:
        if r.get("date"):
            events.append({"date": r["date"], "event": r.get("event") or "issued",
                           "title": r["title"], "path": r["path"],
                           "payload": f"Use the start-dev skill. {r['path']}"})
    # The backlog is the LARGEST pool of work the Mind holds, so the feed
    # includes it. Epic members stay out, as they do in every pick list on the
    # page: they are worked in order through their epic.
    # A planned row and the draft its `prompt:` names are ONE task, so only
    # the later-dated of the pair is listed (a tie keeps the planned row: the
    # more specific event, with its own copy payload). An undated planned row
    # is not listed, so it hides nothing.
    planned_dates = {}
    for e in c.get("planned") or []:
        prompt = (e.get("prompt") or "").split()
        if prompt and e.get("date"):
            planned_dates[prompt[0]] = max(e["date"], planned_dates.get(prompt[0], ""))
    record_dates = {r["path"]: r["date"] for r in c.get("records") or []
                    if r.get("date") and not r.get("epic")}
    marks = _marks(c)
    for r in c.get("records") or []:
        if (r.get("date") and not r.get("epic") and r.get("generated") != "glance"
                and r["date"] > planned_dates.get(r["path"], "")):
            mark, payload = marks.get(r["path"], ("", ""))
            events.append({"date": r["date"], "event": "filed",
                           "title": r["title"], "path": r["path"], "mark": mark,
                           "payload": payload or _prompt_payload(r["path"])})
    # Flagging a task for review IS an event on the work in hand, and it hands
    # out its own payload rather than a the start-dev skill (there is nothing to start).
    for r in c.get("human_review") or []:
        if r.get("date"):
            events.append({"date": r["date"], "event": "review",
                           "title": r["title"], "path": r["path"],
                           "payload": _review_payload(r)})
    for key, verb in (("planned", "start"),):
        for e in c.get(key) or []:
            prompt = (e.get("prompt") or "").split()
            if prompt and record_dates.get(prompt[0], "") > (e.get("date") or ""):
                continue
            if e.get("date"):
                events.append({"date": e["date"],
                               "event": e.get("event") or key,
                               "title": e["slug"],
                               # The entry's own heading anchor — a registry
                               # file is long enough that landing at its top is
                               # not the same as landing on the task.
                               "path": f"{key}.md#{_anchor(e['slug'])}",
                               "payload": _registry_payload(e, key, verb)})
    events.sort(key=lambda e: (e["date"], e["title"]), reverse=True)
    for e in events:
        e["event"] = EVENT_LABEL.get(e["event"], e["event"])
    return events[:limit]


# The status a worker parks with (`awaiting-input`), the shift its row names, and
# the number of a comment of its issue.
_PARKED_ON_QUESTION = re.compile(r"\bawaiting-input\b")
_SHIFT_SLOT = re.compile(r"\b\d{4}-\d{2}-\d{2}-(?:am|pm)\d*\b")
_COMMENT_NO = re.compile(r"#issuecomment-(\d+)")
#: The worker's session id, which an inbox entry's `worker:` opens.
_SESSION_ID = re.compile(r"[0-9a-f][0-9a-f-]*")
_SESSION_WORKER = re.compile(rf"\(({_SESSION_ID.pattern})\)")


def _comment_no(url: str) -> int:
    m = _COMMENT_NO.search(url or "")
    return int(m.group(1)) if m else 0


def _parked_again(fields: dict, answered: list) -> bool:
    """Whether a row's park is newer than its shift's answered questions: its
    `question:` comment comes after every comment they name, or its session is
    another worker's than all of theirs. An answer given in chat may name no
    comment, and then the worker alone tells, if both ids are of one kind: the
    inbox also has `codex:<id>` workers, which no session id opens with."""
    known = max(_comment_no(e[key]) for e in answered for key in ("comment", "issue"))
    if _comment_no(fields.get("question")) > known > 0:
        return True
    worker = _SESSION_WORKER.search(fields.get("session", ""))
    return bool(worker) and all(
        _SESSION_ID.fullmatch(e["worker"]) and not worker.group(1).startswith(e["worker"]) for e in answered)


def _live_status(row: dict, inbox: dict) -> str:
    """An `active.md` row's `status:`, with `awaiting-input` read against the
    questions inbox.

    An answer in `questions.md` releases the parked task, but the row keeps
    `awaiting-input` until a shift resumes it: without this the page says that
    a task waits for an answer the human has already given. `hold_for` is the
    watcher's own reading of the release. A task still waits when another of
    its questions has no answer (the row may name an older shift), and when it
    parked again in the same shift (`_parked_again`)."""
    status = row.get("status", "")
    fields = row.get("fields") or {}
    slots = _SHIFT_SLOT.findall(fields.get("session", ""))
    if not slots or not _PARKED_ON_QUESTION.search(status):
        return status
    task = Path((row.get("prompt") or "").split(" ")[0]).stem
    verdict, held = _questions.hold_for(task, slots[-1], inbox)
    if verdict != "answered":
        return status
    asked = _questions.questions_only(inbox[task])
    answered = [e for e in asked if e["id"] in held["ids"]]
    if any(e["state"] != "answered" for e in asked) or _parked_again(fields, answered):
        return status
    days = [e["answered"][:10] for e in answered]
    said = f"answered {max(days)} ({', '.join(held['ids'])}), ready to resume"
    return _PARKED_ON_QUESTION.sub(said, status, count=1)


def _lane_of(header: dict) -> str:
    """The prompt's lane for the census: a value the sizing faculty does not
    accept counts as `any`. That is the ATTENDED reading only; an unattended
    planner excludes a draft with no valid lane (`_batch.lane_absent_why`)."""
    lane = (header.get("lane") or "any").lower()
    return lane if lane in LANE_VALUES else "any"


# An epic keeps its companions beside its ledger: `<name>_epic_report.md`,
# numbered surveys in `<name>_epic_surveys/` and reviews in `<name>_epic_reviews/`.
# They live under draft/ because the epic does, but they are read-only reports,
# not prompts — census() must not list them as pickable backlog work.
EPIC_COMPANION_DIR_SUFFIXES = ("_epic_surveys", "_epic_reviews")
EPIC_COMPANION_FILE_SUFFIX = "_epic_report.md"


def is_epic_companion(rel: Path) -> bool:
    """Whether a draft/ path is an epic's report, survey or review, not a prompt."""
    rel = Path(rel)
    if rel.name.endswith(EPIC_COMPANION_FILE_SUFFIX):
        return True
    return any(part.endswith(EPIC_COMPANION_DIR_SUFFIXES) for part in rel.parts[:-1])


# --- Homeostasis (maintenance orchestrator) prompts — PyAutoBrain#747 ----------
# Agent-generated maintenance prompts carry a `Source-key:` header (the batch
# writer, `_maintain_write`). They are Homeostasis's queue, shown on the Brain
# board: a generated GLANCE prompt needs no human, so it leaves Start here and
# every pickable list for one collapsed line pointing at that board; a
# generated JUDGE prompt needs the human, so it is listed in one collapsed
# "Promoted from Homeostasis" group. `census()["records"]` keeps them all
# (marked `generated`) for machine readers.
# The paired name comes from config/physiology.yaml, via _status.py's
# generated block (bin/physiology_sync.py).
HOMEOSTASIS_TITLE = PROCESS_LABEL["homeostasis"]
PROMOTED_TITLE = f"Promoted from {HOMEOSTASIS_TITLE}"
HOMEOSTASIS_ANCHOR = "homeostasis"


#: The writer's own key marks (`_maintain_write.KEY_MARK`, `_green.KEY_MARK`).
_WRITER_MARK_RX = re.compile(r"<!-- (?:maint|heart)-key: .+? -->")


def generated_tier(header: dict, text: str = "") -> str:
    """`glance` or `judge` for a generated prompt — a `Source-key:` header AND
    the writer's `<!-- maint-key -->` (or legacy `heart-key`) mark, so a header
    copied into a hand-written prompt never hides it — by its `Consequence:`
    (anything but glance is judge); "" otherwise."""
    if not header.get("source-key") or not _WRITER_MARK_RX.search(text or ""):
        return ""
    return "glance" if (header.get("consequence") or "").lower() == "glance" else "judge"


def _ordinary(records: list) -> list:
    """The records the pick lists, sections and epics show: a human's
    prompts, never a generated one."""
    return [r for r in records if not r.get("generated")]


def _tasks(c: dict) -> list:
    """`_ordinary` without the ledgers of epics, which map work and are none."""
    return [r for r in _ordinary(c["records"]) if not r.get("ledger")]


def _promoted(c: dict) -> list:
    """Generated judge prompts, pick-ordered, without the ones held out under
    `Looks shipped`: like the pick lists above it, the group offers work to
    start."""
    return _unflagged(c, sorted(
        (r for r in c["records"] if r.get("generated") == "judge"), key=_pick_key))


def homeostasis_board_url(home: str) -> str:
    """The Brain board's Homeostasis section, from the declared board family
    (`_board_links`, config/policy.yaml `board: boards: brain`); "" when the
    family or the owner is unknown."""
    url = dict(_board_links(home)).get("brain", "")
    return f"{url}#{HOMEOSTASIS_ANCHOR}" if url else ""


def _homeostasis_line(c: dict) -> str:
    n = (c.get("homeostasis") or {}).get("glance", 0)
    return (f"{HOMEOSTASIS_TITLE}: {n} generated glance prompt(s) — see the Brain "
            "board")


def census(mind: Path) -> dict:
    """Inventory the Mind's work — filed prompts plus the registry's live rows.

    Read-only, always. The backlog leg walks the WORK_TYPES folders under
    `draft/` (incl. `triage/`), one record per prompt file. The registry leg
    itemises what has left the backlog: `active/` prompts (issued — an open
    GitHub issue), and the `parked.md` / `planned.md` rows. This is the Mind's
    *work* view — health belongs to the Heart, never here.
    """
    records, hygiene, drift, theme_flags = [], [], [], []
    witness_flags = []
    # `human_review/` prompts are collected apart from the backlog: they are not
    # work to pick up, they are shipped work waiting on a person. Keeping them
    # out of `records` keeps them out of the pick lists, the work-type sections,
    # the epics and the backlog count in one move.
    reviews = []
    vocab = parse_themes(mind)
    epics = parse_epics(mind / "epics.md")
    ledgers = {e["ledger"].split()[0].strip("`"): e["slug"]
               for e in epics if e["ledger"]}
    for wt in WORK_TYPES:
        folder = mind / "draft" / wt
        if not folder.is_dir():
            continue
        for f in sorted(folder.rglob("*.md")):
            if f.name == "README.md":
                continue
            rel = f.relative_to(mind)
            if is_epic_companion(rel):
                continue
            text = f.read_text(encoding="utf-8", errors="replace")
            header = parse_header(text)
            missing = [h for h in HEADER_FIELDS if h not in header]
            themes = parse_theme_list(text)
            stray = unknown_themes(themes, vocab)
            # The leading number, as the batch planner reads it: `4b` is 4.
            number = re.match(r"\d+", header.get("phase", ""))
            phase = int(number.group()) if number else None
            (reviews if wt == HUMAN_REVIEW else records).append({
                "path": str(rel),
                "work_type": wt,
                # Only human_review rows read this; for a backlog prompt the
                # date's event is "filed", which `recent_events` supplies.
                "event": "review" if wt == HUMAN_REVIEW else "",
                # Folder after the work-type = target repo/domain (authoritative
                # — a header Target: is free prose and must not override the
                # taxonomy). rel is draft/<work-type>/<target>/<name>.md.
                "target": rel.parts[2] if len(rel.parts) > 3 else "-",
                "title": _title(text),
                "difficulty": header.get("difficulty", "-"),
                "autonomy": header.get("autonomy", "-"),
                # The review-cost model (sizing faculty). `witness` is the only
                # one that can be genuinely absent on a graded prompt — nothing
                # derives it — and its absence is what makes the prompt `judge`.
                "consequence": header.get("consequence", "-"),
                "witness": header.get("witness", ""),
                "review_minutes": header.get("review-minutes", "-"),
                "unattended": header.get("unattended", "-"),
                # The gate it declares (`Blocked-by:`, `Gate:` or `Status:
                # blocked`), else the one a registry row holds it with
                # (`_registry_gates`, below), else "". Never looked up: a closed gate is cleared
                # in the prompt, so every checkout renders the same page.
                "blocked": _declared_gate(text),
                # Where it can run. Absent reads as `any` here (the attended
                # reading); an unattended pick excludes it.
                "lane": _lane_of(header),
                "priority": header.get("priority", "-"),
                "status": header.get("status", "-"),
                "epic": _epic_slug(header, rel.as_posix(), ledgers),
                # The epic's own ledger: its map, not one of its tasks.
                "ledger": _epic_slug(header, rel.as_posix(), ledgers)
                == ledgers.get(rel.as_posix(), "-"),
                "phase": phase,
                # What the work is ABOUT (`themes.md` vocabulary).
                "themes": themes,
                "unknown_themes": stray,
                # `Filed:` normally; `Issued:` only on a prompt that has been
                # issued and moved back, which is still the later event.
                "date": _header_date(header),
                "header": header,
                "missing": missing,
                # Generated by the maintenance writer (Homeostasis): `glance`
                # or `judge`, "" for a human's prompt. Kept in `records` for
                # machine readers; the pages show them apart (PyAutoBrain#747).
                "source_key": header.get("source-key", ""),
                "generated": generated_tier(header, text),
            })
            if len(missing) == len(HEADER_FIELDS):
                hygiene.append(f"{rel} — no metadata header (pre-dates intake)")
            if not header.get("witness"):
                witness_flags.append(str(rel))
            if header.get("lane") and header["lane"].lower() not in LANE_VALUES:
                hygiene.append(f"{rel} — unknown Lane: {header['lane']!r} (read "
                               f"as any; one of {' | '.join(LANE_VALUES)})")
            if stray:
                theme_flags.append(f"{rel} — unknown theme keyword(s): "
                                   + ", ".join(stray))
            if wt == HUMAN_REVIEW:
                # The drift checks below read "this body names a merged PR /
                # calls itself shipped, so the prompt should have advanced".
                # For a human review both are the premise, not drift: the work
                # shipped, and the prompt exists to have someone check it.
                continue
            if _FIX_PR_RE.search(text):
                drift.append(f"{rel} — body records a fix PR, but the prompt "
                             "never left draft/ (reconcile its lifecycle)")
            elif _done_status(header):
                drift.append(f"{rel} — its own `Status:` says "
                             f"{_done_status(header)}, but the prompt never "
                             "left draft/ (reconcile its lifecycle)")

    def _count(key):
        out = {}
        for r in records:
            out[r[key]] = out.get(r[key], 0) + 1
        return dict(sorted(out.items(), key=lambda kv: (-kv[1], kv[0])))

    parked = parse_registry(mind / "parked.md")
    planned = parse_registry(mind / "planned.md")
    held = _registry_gates(parked, planned)
    for rec in records:
        rec["blocked"] = rec["blocked"] or held.get(rec["path"], "")
    # A registry row may name the prompt it drives (`- prompt: active/x.md`);
    # that is the only reliable issue link for an issued prompt, since an issue
    # URL in the prose body is as likely to be a cross-reference as the task's
    # own issue.
    by_prompt = {}
    for e in parse_registry(mind / "active.md") + parked + planned:
        if e["prompt"] and e["prompt"] not in by_prompt:
            by_prompt[e["prompt"]] = e

    # A parked task's prompt file legitimately stays in active/ (parked.md
    # holds "started, then parked" work), so a bare active/ glob would list it
    # under BOTH In flight and Parked — inflating the in-flight count with
    # tasks that are deliberately not in flight.
    parked_prompts = {e["prompt"] for e in parked if e["prompt"]}

    inbox = _questions.by_task(_questions.read(mind), asked=True)
    in_flight = []
    active = mind / "active"
    for f in sorted(active.glob("*.md")) if active.is_dir() else []:
        text = f.read_text(encoding="utf-8", errors="replace")
        rel = str(f.relative_to(mind))
        if rel in parked_prompts:
            continue
        header = parse_header(text)
        row = by_prompt.get(rel, {})
        # The registry row is the live record, so its date wins; the prompt's
        # own `Issued:` header is the fallback that keeps an orphan (no row
        # claims it) dated rather than dropping it out of the recent feed.
        date, event = row.get("date", ""), row.get("event", "")
        if not date:
            date, event = _header_date(header), "issued"
        in_flight.append({
            "path": rel,
            "title": _title(text),
            "target": header.get("target", "-"),
            "priority": header.get("priority", "-"),
            "date": date,
            "event": event,
            "issue": row.get("issue", ""),
            "issue_no": row.get("issue_no", ""),
            # The registry row only. A prompt's own `Status:` header is written
            # at conception ("filed"/"formalised") and is stale the moment the
            # task is issued, so it would report the opposite of live state.
            "status": _live_status(row, inbox),
            # The PR ledger (REFERENCE.md "The PR keys"). Empty lists for a row
            # that has shipped nothing yet — the common case, and the renderer
            # must draw nothing rather than an empty column.
            "prs": row.get("prs", []),
            "pending_release": row.get("pending_release", []),
            "release_gate": row.get("release_gate", []),
        })

    c = {
        "generated": _dt.date.today().isoformat(),
        "refreshed_at": _now_iso(),
        "home": _mind_home(mind),
        "total": len(records),
        "issued_count": len(in_flight),
        "by_work_type": _count("work_type"),
        "by_target": _count("target"),
        "by_difficulty": _count("difficulty"),
        "by_priority": _count("priority"),
        # Where the backlog can run: the resource lanes are what a shift
        # brief's `lanes:` admits.
        "by_lane": _count("lane"),
        "records": records,
        # Shipped work a human asked to check — never part of `records`, so
        # never part of the backlog count above (see the collection loop).
        "human_review": sorted(reviews, key=_pick_key),
        "in_flight": in_flight,
        "epics": epics,
        "theme_vocab": vocab,
        "theme_flags": theme_flags,
        "witness_flags": witness_flags,
        "parked": parked,
        "planned": planned,
        "hygiene": hygiene,
        "drift": drift,
        "batch": _batch_status(mind),
        # The latest shift, for the Autopilot block's quiet line once every
        # shift has been reviewed.
        "last_batch": _last_batch(mind),
        # Strong-evidence close-out flags (`intake looks-shipped`), minus what
        # a human dismissed or already closed — the "Looks shipped" section.
        "looks_shipped": _looks_shipped_rows(mind, records),
        # Drafts a running cloud shift works on. They stay in draft/ until
        # their pull request is merged, so only the shift's state says so.
        "in_shift": _in_shift(mind, records),
        # The human's steering, read-only: `queue_order` is the planner's own
        # read, so each row's ★ `#n` is its rank; `queue` gives the labels;
        # `goals` the Goals block.
        "queue": read_queue_entries(mind),
        "queue_order": read_queue(mind),
        "goals": read_goals(mind),
        # The questions inbox, read-only: the Questions part of the Autopilot
        # block, with a 📋 per question.
        "questions": _questions.read(mind),
    }
    c["homeostasis"] = {
        "glance": sum(1 for r in records if r["generated"] == "glance"),
        "promoted": sum(1 for r in records if r["generated"] == "judge"),
        "board": homeostasis_board_url(c["home"]),
    }
    c["recent"] = recent_events(c)
    # Needs `in_flight` in place, so it is derived after the dict is built.
    c["pending_release"] = pending_release(c, mind)
    return c


def _looks_shipped_rows(mind: Path, records: list) -> list:
    """The live `looks-shipped` flags, each joined to its backlog record."""
    by_path = {r["path"]: r for r in records}
    rows = []
    for f in _shipped.active_flags(mind):
        r = by_path.get(f.get("path", ""))
        if r is None:
            continue
        rows.append({"path": r["path"], "title": r["title"],
                     "target": r["target"],
                     "signals": [s for s in f.get("signals") or []
                                 if isinstance(s, dict)],
                     "close": f.get("close", ""),
                     "dismiss": f.get("dismiss", "")})
    return rows


LOOKS_SHIPPED_PAYLOAD = """\
`{path}` looks already shipped — confirm or dismiss it. Work in the PyAutoMind checkout.

Evidence (from `intake looks-shipped`):
{evidence}

1. Check each cited line: open the commit / definition / record and confirm it
   really is THIS draft's work, not a neighbour's.
2. If it shipped, close it (write the record body first; the command is a dry
   run without --apply):
   {close}
3. If it did not, dismiss the flag so the batch planner may pick it again:
   {dismiss}
4. Regenerate the dashboard: `pyauto-brain intake --apply dashboard`.

Report which you did and why."""


def _looks_shipped_payload(f: dict) -> str:
    ev = "\n".join(f"- {s.get('kind', '?')}: {s.get('evidence', '')}"
                   for s in f["signals"]) or "- (no evidence recorded)"
    return LOOKS_SHIPPED_PAYLOAD.format(path=f["path"], evidence=ev,
                                        close=f["close"], dismiss=f["dismiss"])


def _looks_shipped_head(f: dict) -> str:
    kinds = sorted({s.get("kind", "?") for s in f["signals"]})
    first = f["signals"][0].get("evidence", "") if f["signals"] else ""
    head = (f"<a href=\"{f['path']}\">{_summary_label(f['title'])}</a>"
            f" — {_summary_label(', '.join(kinds))}")
    if first:
        head += f" — {_summary_label(_clip(first))}"
    return head


def _named_drafts(task: str, paths: list) -> list:
    """The draft `paths` which a worker's task names: by path, with or without
    `.md`, or by file name (`draft/bug/<target>: one_name, another_name`). Whole
    path parts are compared. A file name alone stands for a draft in a folder
    the task names; when it names no folder, for the only draft of that name."""
    words = {w.rstrip("./").removesuffix(".md") for w in re.findall(r"[\w./-]+", task)}
    folders = {f for w in words if w.startswith("draft/") for f in (w, w.rpartition("/")[0])}
    stems = [Path(p).stem for p in paths]
    out = []
    for path, stem in zip(paths, stems):
        by_name = "_" in stem and stem in words and (
            str(Path(path).parent) in folders if folders else stems.count(stem) == 1)
        if path.removesuffix(".md") in words or by_name:
            out.append(path)
    return out


def _in_shift(mind: Path, records: list) -> dict:
    """`{draft path: "in progress in cloud shift <slot>"}` for the drafts which
    the workers of a running cloud shift name in their task (`_named_drafts`).
    A worker that ended without work to review gives its draft back."""
    today, held = _now_iso()[:10], {}
    paths = [r["path"] for r in records]
    for state in _cloud_states(mind):
        if cloud_status(state, today) is None:
            continue
        # Ended workers first: a draft one has done and another has now is in
        # progress.
        for w in sorted(state.get("workers") or [], key=lambda w: not w.get("ended")):
            if w.get("ended") and w.get("outcome") in UNDELIVERED:
                continue
            reads = "awaiting review" if w.get("ended") else "in progress"
            for path in _named_drafts(str(w.get("task") or ""), paths):
                held[path] = f"{reads} in cloud shift {state['slot']}"
    return held


def _unflagged(c: dict, rows: list) -> list:
    """Drop from a pick list what must not be offered as work to start: a
    `looks-shipped` draft, which a human is asked to confirm as finished, and
    one which a running shift works on."""
    held = {f["path"] for f in c.get("looks_shipped") or []} | set(c.get("in_shift") or {})
    return [r for r in rows if r["path"] not in held]


HELD_PAYLOAD = (
    "Where does `{path}` stand? It is {reads}: do not start it. Read its worker in "
    "`batches/autonomic/{slot}.json`, and tell me whether its pull request is open or merged.")


def _marks(c: dict) -> dict:
    """`{draft path: (mark, copy text)}` for the drafts which a row must not
    show as plain work to start, wherever the row stands. No copy text starts
    them: one that looks shipped copies the prompt which confirms it, and one
    that a shift has copies a question about where its work stands."""
    marks = {path: (f"🔧 {reads}", HELD_PAYLOAD.format(
                        path=path, reads=reads, slot=reads.split()[-1]))
             for path, reads in (c.get("in_shift") or {}).items()}
    for f in c.get("looks_shipped") or []:
        marks[f["path"]] = ("✋ looks shipped: confirm it first", _looks_shipped_payload(f))
    return marks


# `complete/` records carry `pending-release:` too — /prm copies the key over
# from the active.md row at close-out, so the obligation outlives the row that
# opened it. Only the head of each file is read: the ledger is large, the
# record's own fields sit at the top, and everything past `## Original prompt`
# is the starting prompt verbatim (which may quote another task's keys and
# must not be attributed to this record).
_RECORD_HEAD_BYTES = 4096
_ORIGINAL_PROMPT = re.compile(r"^##\s+Original prompt\s*$", re.M | re.I)


def _record_pending(mind: Path) -> list:
    """`[{lib, url, label, source, task}]` for uncleared `complete/` records."""
    comp = mind / "complete"
    if not comp.is_dir():
        return []
    archive = comp / "archive"
    out = []
    for f in sorted(comp.rglob("*.md")):
        if archive in f.parents or f.name == "index.md":
            continue
        with f.open(encoding="utf-8", errors="replace") as fh:
            head = _ORIGINAL_PROMPT.split(fh.read(_RECORD_HEAD_BYTES), 1)[0]
        if "pending-release:" not in head:
            continue
        task = ""
        values = []
        for line in head.splitlines():
            m = _REG_HEAD.match(line)
            if m and not task:
                task = m.group(1)
            fm = _REG_FIELD.match(line)
            if fm and fm.group(1) == "pending-release":
                values.append(fm.group(2).strip())
        rel = f.relative_to(mind).as_posix()
        for link in _pending_links(values):
            out.append(dict(link, source=rel, task=task or f.stem))
    return out


def pending_release(c: dict, mind: Path) -> list:
    """The merged-but-unpublished chain, grouped by library.

    `[{lib, prs: [...], gated: [...]}]`, empty when nothing is pending. Read
    from the LEDGER only — `active.md` rows plus `complete/` records — never a
    live GitHub query: the dashboard renders in CI and on a phone, and a page
    that needs a token to draw a section is a page that silently loses it.
    The Brain board's live `pending-release` search stays the fresh view."""
    groups: dict = {}
    for row in c["in_flight"]:
        for link in row.get("pending_release") or []:
            g = groups.setdefault(link["lib"], {"lib": link["lib"], "prs": [],
                                                "gated": []})
            g["prs"].append(dict(link, source=row["path"], task=row["title"]))
    for link in _record_pending(mind):
        g = groups.setdefault(link["lib"], {"lib": link["lib"], "prs": [],
                                            "gated": []})
        g["prs"].append(link)
    # A gate names a library that may have no pending PR recorded (the row was
    # written by hand, or the PR's own record has been cleared). Show it
    # anyway: a task declaring itself blocked is the more urgent half.
    for row in c["in_flight"]:
        for lib in row.get("release_gate") or []:
            g = groups.setdefault(lib, {"lib": lib, "prs": [], "gated": []})
            g["gated"].append(row)
    return [groups[k] for k in sorted(groups)]


def _pending_rows(group: dict) -> list:
    """The PRs of one library, each once, with every record which names it.

    One PR often closes several tasks, and each task's record carries it."""
    rows: dict = {}
    for pr in group["prs"]:
        row = rows.setdefault(pr["url"], dict(pr, sources=[]))
        if pr["source"] not in row["sources"]:
            row["sources"].append(pr["source"])
    return list(rows.values())


def pending_count(groups: list) -> int:
    """How many rows the Pending release section lists."""
    return sum(len(_pending_rows(g)) + len(g["gated"]) for g in groups)


def _mind_home(mind: Path) -> str:
    """The Mind repo's GitHub home (`https://github.com/<org>/PyAutoMind`).

    Read from `repos.yaml` — the single source of repo identity — so no
    tenant org name is baked into organ code (the tenant-firewall rule: a
    fork's Mind carries its own org there). Empty string when unknown; the
    renderers then degrade to relative links and skip the Pages pointer.
    """
    f = mind / "repos.yaml"
    if not f.is_file():
        return ""
    raw = manifest_field(f.read_text(encoding="utf-8", errors="replace"),
                         "github").get("PyAutoMind", "")
    m = re.match(r"[^\s#]+", raw)
    return f"https://github.com/{m.group(0)}" if m else ""


# The dev batch record's member grammar — duplicated from
# `agents/conductors/batch/_batch.py`'s `MEMBER_RE`/`parse_member`/`_dash`
# (not imported: see the `_status` import above). `  - <slug>: <path> —
# <tier> — <minutes> — <outcome…>`; the outcome is split last and kept whole
# however long it runs, because unlike the Cortex's grammar every real dev
# outcome sentence contains spaces.
_DEV_MEMBER_RE = re.compile(r"^  - (?P<slug>[^:]+): (?P<rest>.+)$")


def _dev_member(raw: str) -> dict | None:
    """One dev member row, or `None` when the line is not this grammar."""
    m = _DEV_MEMBER_RE.match(raw.replace(" -- ", " — "))
    if not m:
        return None
    fields = [f.strip() for f in m.group("rest").split(" — ", 3)]
    if len(fields) != 4:
        return None
    path, tier, minutes, outcome = fields
    if not path or " " in path:
        return None
    return {"slug": m.group("slug").strip(), "path": path, "tier": tier,
            "minutes": minutes, "outcome": outcome}


#: One file per cloud shift, written while it runs (`_cloud_shift.STATE_DIR`,
#: not imported: this renderer runs bare).
CLOUD_SHIFTS = "batches/autonomic"


def _is_cloud_state(state) -> bool:
    """Whether a parsed file has the shape of a cloud shift's state."""
    if not isinstance(state, dict) or not isinstance(state.get("slot"), str):
        return False
    workers, processes = state.get("workers") or [], state.get("processes") or {}
    return (bool(state["slot"])
            and isinstance(workers, list) and all(isinstance(w, dict) for w in workers)
            and isinstance(processes, dict)
            and all(isinstance(p, dict) for p in processes.values()))


def _cloud_states(mind: Path) -> list:
    """The state files of the cloud shifts, those which can be read: one that
    is not JSON, or has another shape, is left out and never stops the page."""
    out = []
    for path in sorted((mind / CLOUD_SHIFTS).glob("*.json")):
        try:
            state = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, RecursionError):   # the last: nested too deep
            continue
        if _is_cloud_state(state):
            out.append(state)
    return out


def _batch_status(mind: Path) -> dict | None:
    """`c["batch"]` — the batch-status box's reading of the Mind's side.

    Records live at `<mind>/batches/*.md`; a slot closes once it has been
    reviewed — `reviewed-at:` stamped in the record, or a
    `<mind>/batches/reviews/<slot>.md` file on disk (`dev_status` checks
    both). A cloud shift is open while it runs, read from its state file; its
    record is written when it ends, and is never the open slot.
    """
    batches = mind / "batches"
    if not batches.is_dir():
        return None
    readings = []
    for path in sorted(batches.glob("*.md")):
        text = path.read_text(encoding="utf-8", errors="replace")
        rec = read_record(text)
        if is_cloud(rec["keys"]):
            continue
        members = []
        for row in rec["members"]:
            parsed = _dev_member(row["raw"])
            members.append({**row, **parsed} if parsed else row)
        review_exists = (batches / "reviews" / f"{path.stem}.md").is_file()
        readings.append(dev_status(path.stem, rec["keys"], members,
                                   review_exists, process=process_label(text)))
    today = _now_iso()[:10]
    clouds = [cloud_status(s, today) for s in _cloud_states(mind)]
    picked = pick_slot(readings + clouds)
    # A record dispatched later, and which has stopped, does not hide a cloud
    # shift that still runs. `cloud_status` reads no other kind.
    return picked if _shift_runs(picked) else pick_slot(clouds) or picked


def _last_batch(mind: Path) -> dict | None:
    """The latest shift (`last_shift`), or None. A cloud shift which was never
    closed has a state file and no record."""
    batches = mind / "batches"
    if not batches.is_dir():
        return None
    records = {s["slot"]: cloud_keys(s) for s in _cloud_states(mind)}
    records.update({path.stem: read_record(path.read_text(
        encoding="utf-8", errors="replace"))["keys"] for path in sorted(batches.glob("*.md"))})
    return last_shift(list(records.items()))


def _board_links(home: str) -> list:
    """The cross-board footer nav every one-tap board carries: (name, url)
    pairs for the sibling boards, from PyAutoBrain's declared config surface
    (config/policy.yaml `board: boards:`), skipping this page's own entry.

    Stdlib regex on the one-pair-per-line block, not yaml — this renderer
    also runs bare in PyAutoMind's dashboard_refresh workflow, which installs
    nothing. The owner comes from the census home, so no org is named here.
    """
    m = re.match(r"https://github\.com/([^/]+)/", home or "")
    policy = Path(__file__).resolve().parents[3] / "config" / "policy.yaml"
    if not m or not policy.is_file():
        return []
    owner = m.group(1).lower()
    block = re.search(r"^  boards:\n((?:    \w+: \S+\n)+)",
                      policy.read_text(encoding="utf-8"), re.M)
    if not block:
        return []
    pairs = re.findall(r"^    (\w+): (\S+)$", block.group(1), re.M)
    return [(name, f"https://{owner}.github.io/{repo}/")
            for name, repo in pairs if name != "mind"]


def _homeostasis_url(home: str) -> str:
    """The published Homeostasis page, from the same policy file
    (`board: homeostasis_page:`, `<repo>/<folder>/`); "" when it declares none.
    Regex, not yaml, for the reason `_board_links` gives."""
    m = re.match(r"https://github\.com/([\w-]+)/", home or "")
    policy = Path(__file__).resolve().parents[3] / "config" / "policy.yaml"
    if not m or not policy.is_file():
        return ""
    page = re.search(r"^  homeostasis_page: ([\w.-]+/[\w-]+/)\s*$",
                     policy.read_text(encoding="utf-8"), re.M)
    return f"https://{m.group(1).lower()}.github.io/{page.group(1)}" if page else ""


def _summary_label(value: str) -> str:
    """Task text rendered inside a `<summary>` — HTML, not markdown.

    GitHub does not process markdown inside `<summary>`, so the text is
    HTML-escaped and the one markdown idiom Mind titles actually use —
    `code` spans — is translated to `<code>` tags by hand. Comment markers
    (some untriaged prompts open with `<!--`, which `_title` faithfully
    reports) are stripped rather than escaped: rendered literally they would
    just be noise in the row.
    """
    value = str(value).replace("<!--", "").replace("-->", "").strip()
    value = (value.replace("&", "&amp;").replace("<", "&lt;")
             .replace(">", "&gt;")) or "Untitled"
    return re.sub(r"`([^`]+)`", r"<code>\1</code>", value)


# Pick order. The dashboard exists to be *chosen from*, so every list is sorted
# most-pickable first: urgent before routine, small before enormous. Unknown
# (`-`, the headerless prompts) sorts last rather than being hidden.
PRIORITY_RANK = {"high": 0, "medium": 1, "normal": 2, "low": 3}
DIFFICULTY_RANK = {"small": 0, "medium": 1, "large": 2, "too-large": 3}
PICK_LIST_MAX = 12


def _pick_key(r: dict) -> tuple:
    return (PRIORITY_RANK.get(r["priority"], 9),
            DIFFICULTY_RANK.get(r["difficulty"], 9),
            r["target"], r["path"])


# --- human review -------------------------------------------------------------
# `human_review/` prompts are the one section of the page that is not work to
# start. The task already shipped; what is outstanding is a person reading it
# and saying it is sound. So its 📋 hands out a read-and-report prompt rather
# than a the start-dev skill, and it ends by naming both exits — sign off (retire the
# prompt) or don't (file the follow-up) — because a review that stops at
# "looks fine" leaves the row on the board forever.
HUMAN_REVIEW_PAYLOAD = """\
Walk me through the completed work described in `{path}` so I can sign it off.

1. Read the prompt: what was asked, and what it claims shipped.
2. Find the evidence — the merged PR(s), the commits, the `complete/` record —
   and read the actual diff, not the description of it.
3. Report what changed, what it does NOT cover, and anything you would have
   done differently. Call out behaviour changes and test gaps explicitly.

Change nothing while reviewing. When I sign it off, retire the prompt from the
PyAutoMind checkout (`python3 scripts/lifecycle.py record <slug> --date
<YYYY-MM-DD> --from-file <body> --apply`, then `git rm` the prompt) and
regenerate the dashboard. If I do not sign it off, file the follow-up with
`/intake` instead.
"""


def _review_payload(r: dict) -> str:
    return HUMAN_REVIEW_PAYLOAD.format(path=r["path"])


def _review_head(r: dict) -> str:
    """One human-review row's text — `_bullet`'s shape, minus difficulty.

    Difficulty sizes the work of BUILDING a thing; nothing was built here, so
    it would be noise. The date takes its place: how long a review has been
    waiting is exactly what a human reading this section wants to know.
    """
    facets = " · ".join(_summary_label(x) for x in
                        (r["target"], r["autonomy"], r["priority"]) if x != "-")
    head = f"<a href=\"{r['path']}\">{_summary_label(r['title'])}</a>"
    if facets:
        head += f" — {facets}"
    return head + _dated(r)


# --- freshness banner ----------------------------------------------------------
# The page is only as current as the files it is generated from, and the way it
# goes wrong is asymmetric: `dashboard_refresh.yml` self-heals a stale *render*
# on every push to main, but nothing self-heals a stale *prompt* — a task that
# shipped without its prompt advancing to complete/ keeps rendering as pickable
# backlog until a human reconciles it. So the banner states the generation date
# and hands over the whole reconcile-then-regenerate chore as one copyable
# message, in the same 📋 idiom as every task row.
REFRESH_PAYLOAD = """\
Bring the PyAutoMind dashboard up to date. Work in the PyAutoMind checkout:

1. `git fetch origin && git status`. If behind `origin/main`, `git pull --ff-only`
   before touching anything.
2. `python3 scripts/lifecycle.py check`, `orphans`, and `index --check`. Fix
   whatever drift they report.
3. Reconcile finished work — this is the part nothing automates. For every prompt
   under `draft/` and `active/`, decide whether it is already done: a `Status:`
   header saying shipped/superseded/absorbed, a merged PR named in its body, or a
   record in `complete/` whose scope already covers it (check `complete/index.md`
   and grep the dated buckets). Treat a same-subject record as evidence, not
   proof — read both and confirm the scope really matches before retiring a
   prompt.
4. For each one that IS done, write its record and retire the prompt:
   `python3 scripts/lifecycle.py record <slug> --date <YYYY-MM-DD> --from-file
   <body> --apply`, where <body> ends with `## Original prompt` followed by the
   prompt's full text. Then `git rm` the prompt file and repoint every
   cross-reference to it (grep the slug across `draft/`, `active/`, `epics.md`
   and the registry files).
5. Regenerate the page: `pyauto-brain intake --apply dashboard`. Never hand-edit
   `dashboard.md` or `dashboard.html` — they are generated.
6. Commit and push to `main`, so `dashboard_refresh.yml` agrees with the tree.

Report what you retired, what you deliberately left in the backlog and why, and
anything you could not verify."""

def _task_row(summary: str, payload: str) -> str:
    """One task as a single collapsed row: `▸ 📋 <task text>`.

    The page is read on GitHub (often a phone), where the only clipboard
    affordance static markdown offers is the copy button on fenced code
    blocks. So every task row is a `<details>` whose summary IS the task line
    and whose hidden body is the fenced message that routes the assistant to
    the task. The blank lines around the fence and after `</details>` are
    what make GitHub's renderer treat the fence as markdown and the next row
    as a new element rather than raw HTML — do not remove them. The summary
    is HTML (see `_summary_label`); markdown would not render there.
    """
    return "\n".join([f"<details><summary>📋 {summary}</summary>",
                      "",
                      "```",
                      payload,
                      "```",
                      "",
                      "</details>"])


def _items(chunks: list) -> list:
    """Blank-separate task rows so each `</details>` HTML block ends before
    the next row starts (see `_task_row`)."""
    out = []
    for chunk in chunks:
        out += [chunk, ""]
    return out[:-1] if out else []


def _prompt_payload(path: str) -> str:
    """A prompt row's copy text — the one line every page has always copied
    for a task. Pasted into a `/queue` chat it means "queue this" (Brain
    `skills/queue`); anywhere else it routes the task to start-dev."""
    return f"Use the start-dev skill. {path}"


def _registry_payload(e: dict, key: str, verb: str) -> str:
    """The copy payload for a parked/planned registry row.

    A registry row may name its prompt file; without one there is no
    start_dev target, so route the slug as free prose instead.
    """
    prompt = (e["prompt"].split() or [""])[0]
    if prompt.endswith(".md"):
        return f"Use the start-dev skill. {prompt}"
    return (f"Use the route skill. {verb} the {key} PyAutoMind task "
            f"{e['slug']} — its record is in {key}.md")


def _declared_gate(text: str) -> str:
    """What the prompt says it waits for, as `<header key>: <value>`, else ""."""
    header = declared_header(text)
    return declared_blocked(header) or (f"Gate: {header['gate']}" if header["gate"] else "")


#: `none — <task> shipped`: how a registry row says that its gate has closed. A
#: prompt's own header has a stricter grammar (`_sizing._says_no_gate`), for a
#: shift starts work on that answer; this one only marks a row of the page.
_GATE_CLOSED = re.compile(r"none\s*[—–-]+\s*(?P<why>.*\b(?:shipped|merged|landed|closed)\b.*)", re.I)


def _registry_gate(value: str) -> str:
    """The gate a registry row's `blocked-by:` declares, else ""."""
    closed = _GATE_CLOSED.fullmatch(value.strip())
    if closed and not _STILL_WAITS.search(closed.group("why")):
        return ""
    return _declared_gate(f"Blocked-by: {value}\n")


def _registry_gates(parked: list, planned: list) -> dict:
    """`{draft path: gate}` for the drafts which a registry row holds back: a
    `parked.md` row, or a `planned.md` row with a `blocked-by:`. The prompt
    itself often says nothing of it, so it read as work to start."""
    held = {}
    for e in planned:
        gate = _registry_gate(e["fields"].get("blocked-by", ""))
        if e["prompt"] and gate:
            held[e["prompt"].split()[0]] = gate
    for e in parked:
        if e["prompt"]:
            held[e["prompt"].split()[0]] = f"Parked: {e['date']}"
    return held


def _gate_label(r: dict) -> str:
    """`⏸ waits for: <gate>` for a prompt which declares a gate, `⏸ parked
    since <date>` for one `parked.md` holds, else ""."""
    key, _, gate = (r.get("blocked") or "").partition(": ")
    if key == "Parked":
        return f"⏸ parked since {gate}" if gate else "⏸ parked"
    if key in ("Blocked-by", "Gate"):
        return f"⏸ waits for: {_clip(gate)}"
    return "⏸ blocked" if key else ""


def _bullet(r: dict, marks: dict | None = None) -> str:
    """One backlog prompt as a row — the phone-readable unit of this page.

    A row wraps; a five-column table does not. GitHub's mobile view scrolls
    wide tables sideways, which makes a 133-row backlog unusable on a phone,
    so the metadata rides after an em dash instead of in columns. The title is
    an `<a>` because the row lives in a `<summary>`; its href is repo-root-
    relative, which resolves correctly from the page's own blob URL.
    """
    facets = " · ".join(_summary_label(x) for x in
                        (r["target"], r["difficulty"],
                         r["autonomy"], r["priority"]) if x != "-")
    head = f"<a href=\"{r['path']}\">{_summary_label(r['title'])}</a>"
    if facets:
        head += f" — {facets}"
    if r.get("blocked"):
        head += f" — {_summary_label(_gate_label(r))}"
    mark, payload = (marks or {}).get(r["path"], ("", ""))
    if mark:
        head += f" — {mark}"
    return _task_row(head, payload or _prompt_payload(r["path"]))


def _epic_members(c: dict) -> dict:
    """Backlog prompts grouped by their `Epic:` header slug, phase-ordered.

    Members are worked in order *through the epic*, so the dashboard pulls
    them out of the pick lists and work-type sections and shows them only
    inside their epic's group. Phases sort by number, then by what follows it
    (`4`, `4b`, `4c`, `5`); members with no phase number sort last, by
    filename. A member naming a slug that is not in `epics.md` still groups —
    a typo shows up on the page instead of silently rendering standalone.
    The epic's own ledger is not a member: its row is the resume row.
    """
    groups: dict = {}
    for r in _tasks(c):
        if r.get("epic"):
            groups.setdefault(r["epic"], []).append(r)
    for rows in groups.values():
        rows.sort(key=lambda r: (r["phase"] is None,
                                 r["phase"] if r["phase"] is not None else 0,
                                 r["header"].get("phase", "").lower()
                                 if r["phase"] is not None else "",
                                 r["path"]))
    return groups


def _dated(row: dict) -> str:
    """`— issued 2026-08-19`, the facet every live task row carries.

    The date is worth showing where the task IS, not only in the Recent feed:
    a status line reads very differently against a row issued yesterday than
    against one issued in May. Empty for an undated row rather than a
    placeholder — `lifecycle.py dates` is where the gap gets reported."""
    if not row.get("date"):
        return ""
    event = EVENT_LABEL.get(row.get("event", ""), row.get("event") or "dated")
    return f" — {event} {row['date']}"


RECENT_TABLE_HEAD = ["| Date | Event | Task |", "|------|-------|------|"]


def _recent_rows(rows: list) -> list:
    return [f"| {r['date']} | {r['event']} | {_cell(_recent_link(r))} |"
            for r in rows]


def _recent_pages(rows: list, page: int = RECENT_PAGE) -> list:
    """The feed as nested `<details>`: a page on screen, the rest one tap in.

    GitHub strips the JavaScript the Pages twin uses for this, so the markdown
    page reveals with the one interactive element it does render — `<details>`,
    NESTED, so each tap shows the next page and leaves another `…` behind it.
    Sibling blocks would let a reader open page 4 without page 3, which is not
    what "show me more" means when the list is ordered by date.

    Each page carries its own header row: a markdown table cannot span an HTML
    block boundary, so the alternative is a headerless slab of pipes. The blank
    lines are load-bearing — without them GitHub treats the table as raw text
    inside the `<details>` (same rule as `_task_row`).
    """
    head, rest = rows[:page], rows[page:]
    block = RECENT_TABLE_HEAD + _recent_rows(head)
    if not rest:
        return block
    shown = min(page, len(rest))
    return block + ["",
                    f"<details><summary>… {shown} more "
                    f"({len(rest)} left)</summary>",
                    ""] + _recent_pages(rest, page) + ["", "</details>"]


def _recent_link(e: dict) -> str:
    """The task cell of a Recent row — its title, linked to where it lives."""
    return (f"<a href=\"{e['path']}\">{_summary_label(_clip(e['title'], 70))}</a>"
            + (f" — {e['mark']}" if e.get("mark") else ""))


EPIC_ORDER_CAUTION = ("Members are worked in order through the epic's ledger "
                      "— continue the epic rather than starting one standalone.")


def _highest_priority(records: list) -> list:
    """The prompts filed as `high` which can start: one that declares a gate
    is left out, as in `_fits_a_slot`. The Backlog lists it, marked."""
    return [r for r in records if r["priority"] == "high" and not r.get("blocked")]


def _fits_a_slot(records: list) -> list:
    """The pick list for a human working in a bounded review slot: prompts
    that can finish unattended, cheapest to review first. A prompt which
    declares a gate is left out, as the batch planner leaves it out.

    Ordered by review-minutes ASCENDING rather than by priority: this list is
    read when the human has a slot to fill and wants to know what fits in it.
    `Highest priority` above is where importance is answered.
    """
    def cost(r):
        try:
            return int(r.get("review_minutes", "-"))
        except (TypeError, ValueError):
            return 99          # ungraded sorts last, never hidden
    ready = [r for r in records
             if r.get("unattended") == "ready" and not r.get("blocked")]
    return sorted(ready, key=lambda r: (cost(r), _pick_key(r)))


_MOVE_ORDER = {"red": 0, "yellow": 1, "": 2}


def _flight_rows(c: dict) -> list:
    """The In flight rows, those which wait on a person first (`_human_move`,
    the reading the cockpit feed uses)."""
    return sorted(c["in_flight"],
                  key=lambda r: _MOVE_ORDER[_human_move(r.get("status") or "")])


def _flight_waiting(c: dict) -> tuple:
    """(severity, `N wait for you`) for In flight; ("", "") when none waits."""
    moves = [m for m in (_human_move(r.get("status") or "") for r in c["in_flight"]) if m]
    if not moves:
        return "", ""
    return ("red" if "red" in moves else "yellow",
            f"{len(moves)} wait{'s' if len(moves) == 1 else ''} for you")


def _backlog_line(c: dict) -> str:
    """The line under the Backlog heading: what its badge counts, and where
    those prompts can run. The badge includes the phases of epics, which are
    listed under Epics, so without this the sections do not add up to it."""
    rows = _tasks(c)
    if not rows:
        return ""
    phases = sum(1 for r in rows if r.get("epic"))
    here = len(rows) - phases + len(c.get("human_review") or [])
    lanes: dict = {}
    for r in rows:
        lanes[r["lane"]] = lanes.get(r["lane"], 0) + 1
    parts = [f"{here} listed here"]
    if phases:
        parts.append(f"{phases} under Epics")
    ranked = sorted(lanes.items(), key=lambda kv: (-kv[1], kv[0]))
    return (" · ".join(parts) + ". Lanes: "
            + " · ".join(f"{k} {n}" for k, n in ranked))


EPIC_NAME_MAX = 90
# A colon this near the start leaves a stub ("A: …"), not a name.
EPIC_NAME_MIN = 12
_INLINE_SPAN = re.compile(r"`[^`]*`|\[([^\]]*)\]\([^)]*\)")


def _epic_name(e: dict) -> str:
    """An epic's name for its group heading: its title up to the first dash, or
    up to the first colon when that is still a whole description, else cut at a
    word. Never cut inside a code span or a link. The epic's own row, first in
    the group, carries the title in full."""
    name = (e.get("title") or e["slug"]).strip()
    # Each span as one solid word of the same length, so no cut falls in it.
    solid = _INLINE_SPAN.sub(lambda m: "x" * len(m.group()), name)
    cut = solid.find(" — ")
    if cut > 0:
        name, solid = name[:cut].strip(), solid[:cut].strip()
    if len(name) > EPIC_NAME_MAX:
        colon = solid.find(": ", EPIC_NAME_MIN)
        if colon > 0:
            name, solid = name[:colon], solid[:colon]
    if len(name) > EPIC_NAME_MAX:
        cut = solid.rfind(" ", 0, EPIC_NAME_MAX)
        if cut >= EPIC_NAME_MIN:
            return name[:cut].rstrip(" .,;:—-") + "…"
        # One span fills the heading: cut its plain text.
        name = _INLINE_SPAN.sub(lambda m: m.group(1) or m.group().strip("`"), name)
        return _clip(name, EPIC_NAME_MAX)
    return name or e["slug"]


def _dashboard_navigation(c: dict) -> list:
    """Eight stable destinations, counted from the content actually rendered.

    Autopilot leads: its number is `_autopilot_reading`'s, the same reading
    as the block's badge."""
    epics = {e["slug"] for e in c.get("epics") or []} | set(_epic_members(c))
    return [
        {"label": "Autopilot", "href": f"#{AUTOPILOT_ANCHOR}",
         "count": _autopilot_reading(c)[0]},
        {"label": "Start here", "href": "#start-here",
         "count": len(_start_here_picks(c))},
        {"label": "Epics", "href": "#epics", "count": len(epics)},
        {"label": "In flight", "href": "#in-flight", "count": c["issued_count"]},
        {"label": "Planned", "href": "#planned", "count": len(c["planned"])},
        {"label": "Backlog", "href": "#backlog",
         "count": len(_tasks(c)) + len(c.get("human_review") or [])},
        {"label": "Recent", "href": "#recent", "count": len(c.get("recent") or [])},
        {"label": "Pending release", "href": "#pending-release",
         "count": pending_count(c.get("pending_release") or [])},
    ]


def _homeostasis_md(c: dict) -> list:
    """Start here's Homeostasis blocks (markdown): the generated glance count
    as one collapsed line pointing at the Brain board, and the generated judge
    prompts in one collapsed group with their copy rows. Nothing when there
    are none."""
    L = []
    h = c.get("homeostasis") or {}
    if h.get("glance"):
        board = h.get("board")
        where = (f"[the Brain board]({board})" if board
                 else "the Brain board (its link is not derivable here)")
        L += ["<details>", f"<summary>{_summary_label(_homeostasis_line(c))}</summary>", "",
              f"Generated by the maintenance writer and worked by shifts — no human "
              f"needed, so not listed here. Their findings and status: {where}.", "",
              "</details>", ""]
    promoted = _promoted(c)
    if promoted:
        L += ["<details>", f"<summary><b>{_summary_label(PROMOTED_TITLE)}</b> — "
              f"{len(promoted)}</summary>", ""]
        L += _items([_bullet(r) for r in promoted])
        L += ["", "</details>", ""]
    return L


def _homeostasis_html(c: dict, record_row) -> list:
    """The HTML twin of `_homeostasis_md`."""
    H = []
    h = c.get("homeostasis") or {}
    if h.get("glance"):
        board = h.get("board")
        where = (f'<a href="{_attr(board)}">the Brain board</a>' if board
                 else "the Brain board (its link is not derivable here)")
        H += ['<details id="homeostasis">',
              f"<summary>{_summary_label(_homeostasis_line(c))}</summary>",
              f'<p class="muted">Generated by the maintenance writer and worked by shifts '
              f"— no human needed, so not listed here. Their findings and status: "
              f"{where}.</p>", "</details>"]
    promoted = _promoted(c)
    if promoted:
        H += ['<details id="promoted-homeostasis">',
              f"<summary>{_summary_label(PROMOTED_TITLE)} — {len(promoted)}</summary>"]
        H += [record_row(r) for r in promoted]
        H += ["</details>"]
    return H


def render_dashboard(c: dict) -> str:
    """Render the census as the Mind's task page (`dashboard.md`).

    Tasks only, by design: no readiness verdicts, no test state — that is the
    Heart's dashboard (`/health`). Two rules shape the layout: it must be
    *pickable* (the top of the page answers "what should I do now?"), and it
    must read on a phone (rows over wide tables, long sections behind
    `<details>`, every task one collapsed copy row — see `_task_row`). Links
    are repo-root-relative so they resolve from the page's GitHub blob URL.
    """
    records = sorted(_ordinary(c["records"]), key=_pick_key)
    marks = _marks(c)
    L = [
        "# PyAutoMind Dashboard",
        "",
        f"<!-- generated by `pyauto-brain intake dashboard --apply` on "
        f"{c['generated']} — regenerate, do not hand-edit -->",
        "",
    ]
    pages = _pages_url(c.get("home", ""))
    if pages:
        L += [f"[PyAutoMind Dashboard]({pages})", ""]
    L += [
        f"> **Last updated {c['generated']}.**",
        "",
        "| Where | Count |",
        "|-------|------:|",
    ]
    L += [f"| [{item['label']}]({item['href']}) | {item['count']} |"
          for item in _dashboard_navigation(c)]
    L += [""]
    if c.get("drift"):
        L += ["> ⚠️ **Needs lifecycle reconciliation** — these draft prompts "
              "record a fix PR in their body: the work looks done, but the "
              "prompt never advanced, so it still renders as backlog:", ""]
        L += [f"> - `{d}`" for d in c["drift"]]
        L += [""]
    flags = c.get("looks_shipped") or []
    if flags:
        L += ['<a id="looks-shipped"></a>', "## Looks shipped — confirm", "",
              f"{len(flags)} draft(s) with strong evidence the work already "
              "shipped (`intake looks-shipped`). Held out of the pick lists and "
              "the batch planner until closed or dismissed in "
              f"[`{_shipped.DISMISS_FILE}`]({_shipped.DISMISS_FILE}).", ""]
        L += _items([_task_row(_looks_shipped_head(f), _looks_shipped_payload(f))
                     for f in flags])
        L += [""]
    L += _autopilot_md(c)
    L += ["## Start here", ""]

    # Epic members never appear in the pick lists or the work-type sections —
    # they are worked in order through their epic below Start here.
    members = _epic_members(c)
    standalone = [r for r in records if not r.get("epic")]
    pickable = _unflagged(c, standalone)
    high = _highest_priority(pickable)
    quick = _fits_a_slot(pickable)
    for title, note, rows in (
        ("Highest priority", "filed as `high`", high),
        ("Fits a slot", "ready to run unattended, cheapest to review first",
         quick),
    ):
        shown = rows[:PICK_LIST_MAX]
        more = f" — showing {len(shown)} of {len(rows)}" if len(rows) > len(shown) else ""
        L += [f"**{title}** ({note}){more}", ""]
        L += _items([_bullet(r) for r in shown]) or ["- _(none right now)_"]
        L += [""]
    L += _homeostasis_md(c)

    known = {e["slug"] for e in c.get("epics") or []}
    stray = [s for s in members if s not in known]
    L += ["## Epics", ""]
    if not c.get("epics") and not stray:
        L += ["_(no epics)_", ""]
    if c.get("epics") or stray:
        L += [
              "Long-running multi-phase programmes. Each epic's 📋 prompt has "
              "the assistant read its ledger, work out where it stands, and continue "
              f"from the next logical point. {EPIC_ORDER_CAUTION} "
              "Full record in [`epics.md`](epics.md).", ""]
        for e in c.get("epics") or []:
            rows = members.get(e["slug"], [])
            head = f"<b>{_summary_label(e.get('title') or e['slug'])}</b>"
            if e.get("ledger"):
                ledger, href = _summary_label(f"`{e['ledger']}`"), _ledger_href(e)
                head += " — ledger: " + (f'<a href="{_attr(href)}">{ledger}</a>'
                                         if href else ledger)
            if e.get("status"):
                head += f" — {_summary_label(_clip(e['status']))}"
            resume = _task_row(head, _epic_prompt(e))
            if not rows:
                L += _items([resume]) + [""]
                continue
            L += ["<details>",
                  f"<summary><b>{_summary_label(_epic_name(e))}"
                  f"</b> — {len(rows)} queued prompt(s), in order</summary>", ""]
            L += _items([resume] + [_bullet(r, marks) for r in rows])
            L += ["", "</details>", ""]
        for slug in stray:
            rows = members[slug]
            L += ["<details>",
                  f"<summary><b>{_summary_label(slug)}</b> — {len(rows)} "
                  "queued prompt(s) — ⚠️ not in <code>epics.md</code></summary>", ""]
            L += _items([_bullet(r, marks) for r in rows])
            L += ["", "</details>", ""]

    L += ["## In flight", ""]
    if _flight_waiting(c)[1]:
        L += [f"_{_flight_waiting(c)[1]} (✋)_", ""]
    flight = []
    for r in _flight_rows(c):
        head = f"<a href=\"{r['path']}\">{_summary_label(r['title'])}</a>"
        if r["issue_no"]:
            head += f" — <a href=\"{r['issue']}\">issue #{r['issue_no']}</a>"
        head += _dated(r)
        if r["status"]:
            hand = "✋ " if _human_move(r["status"]) else ""
            head += f" — {hand}{_summary_label(_clip(r['status']))}"
        head += _pr_column(r)
        flight.append(_task_row(head, f"Use the start-dev skill. {r['path']}"))
    L += _items(flight) or ["- _(nothing in flight)_"]
    L += [""]

    for key, heading, verb, blurb in (
        ("planned", "Planned", "start",
         "Scoped but not started; some are not yet prompt "
         "files. Full detail in [`planned.md`](planned.md)."),
    ):
        rows = c[key]
        L += [f"## {heading}", "", blurb, "",
              "<details>", f"<summary><b>{len(rows)}</b> task(s)</summary>", ""]
        items = []
        for e in rows:
            head = f"<b>{_summary_label(e['slug'])}</b>"
            if e["issue_no"]:
                head += f" — <a href=\"{e['issue']}\">issue #{e['issue_no']}</a>"
            head += _dated(e)
            if e["status"]:
                head += f" — {_summary_label(_clip(e['status']))}"
            items.append(_task_row(head, _registry_payload(e, key, verb)))
        L += _items(items) or ["- _(none)_"]
        L += ["", "</details>", ""]

    L += ["## Backlog", ""]
    if _backlog_line(c):
        L += [_backlog_line(c), ""]
    reviews = c.get("human_review") or []
    L += ['<a id="human-review"></a>', "<details>",
          f"<summary><b>Human review</b> — {len(reviews)}</summary>", ""]
    L += _items([_task_row(_review_head(r), _review_payload(r))
                 for r in reviews]) or ["- _(nothing awaiting review)_"]
    L += ["", "</details>", ""]
    for wt in c["by_work_type"]:
        rows = [r for r in standalone if r["work_type"] == wt]
        if not rows:
            continue
        L += ["<details>", f"<summary><b>{wt}</b> — {len(rows)}</summary>", ""]
        L += _items([_bullet(r, marks) for r in rows])
        L += ["", "</details>", ""]

    # Recency is orthogonal to state, so it gets its own table rather than a
    # column on any section above. A table, not the page's usual copy rows:
    # this section is read, not picked from — the task's own section is where
    # it is picked up.
    recent = c.get("recent") or []
    L += ["## Recent", ""]
    if not recent:
        L += ["_(no recent activity)_", ""]
    if recent:
        L += _recent_pages(recent)
        L += ["", "_Dates come from each task's registry entry — "
              "`lifecycle.py dates` reports anything undated._", ""]

    # Hygiene is the page's only audit section: what a human should tidy, not
    # what to pick. Each flag class is its own count line + `<details>` list.
    blocks = []
    if c["hygiene"]:
        blocks.append(
            [f"{len(c['hygiene'])} prompt(s) without a metadata header — they "
             "show no facets above. Re-home or re-run intake on them when "
             "touched.", "",
             "<details>", "<summary>Headerless prompts</summary>", ""]
            + [f"- `{h.split(' — ')[0]}`" for h in c["hygiene"]]
            + ["", "</details>"])
    if c.get("witness_flags"):
        n = len(c["witness_flags"])
        blocks.append(
            [f"{n} prompt(s) with no `Witness:` — the machine-checkable claim "
             "that would make the work reviewable in minutes. Absent, a prompt "
             "grades `judge` (a PI's quarter-hour) whatever its size, which is "
             "the intended default and not a bug. Nothing derives or backfills "
             "a witness — an invented one is plausible prose with nothing "
             "behind it — so this is a human writing one, a prompt at a time.",
             "",
             "<details>", "<summary>Prompts with no witness</summary>", ""]
            + [f"- `{w}`" for w in c["witness_flags"][:40]]
            + ([f"- _… and {n - 40} more_"] if n > 40 else [])
            + ["", "</details>"])
    if c.get("theme_flags"):
        blocks.append(
            [f"{len(c['theme_flags'])} prompt(s) with unknown theme "
             "keyword(s) — not in [`themes.md`](themes.md), so they group "
             "loudly rather than silently. Correct the prompt, or add the "
             "keyword to the vocabulary.", "",
             "<details>", "<summary>Unknown theme keywords</summary>", ""]
            + ["- `{}` — {}".format(*t.split(" — ", 1))
               for t in c["theme_flags"]]
            + ["", "</details>"])
    if blocks:
        L += ["## Hygiene", ""]
        for i, block in enumerate(blocks):
            L += ([""] if i else []) + block

    L += [""] + _pending_release_section(c.get("pending_release") or [])

    boards = _board_links(c.get("home", ""))
    if boards:
        L += ["", "Boards: " + " · ".join(f"[{n}]({u})" for n, u in boards)]
    return "\n".join(L).rstrip("\n") + "\n"


# The dashboard-only half of the page script: the shared clipboard
# handler lives in the board theme, this reveals the Recent feed a page
# at a time.
# The freshness banner is a dashboard-only element (no other organ board carries
# one), so its rule lives here rather than in the shared theme.
_FRESH_CSS = """\
.fresh{margin:0 0 1.2rem;padding:.7rem .9rem .4rem;border:1px solid var(--edge);
 border-radius:11px;background:var(--tint)}
.fresh>p{margin:0 0 .3rem}
.fresh .task{border-bottom:0}
button.more[hidden]{display:none}
"""

_MORE_JS = """\
// Recent shows one page and reveals the next on each tap of the \u2026 button,
// which retires itself once the feed is exhausted. Every row is already in the
// DOM, and the page arrives with all of them in sight for a reader without
// scripts, so this never re-renders or re-sorts anything.
for(const b of document.querySelectorAll("button.more[hidden]")){
  const t=document.querySelector("table.recent"),page=Number(b.dataset.page)||10;
  if(!t)continue;
  [...t.querySelectorAll("tr")].slice(page).forEach(r=>{r.hidden=true;});
  b.hidden=false;}
document.addEventListener("click",e=>{
  const b=e.target.closest("button.more");if(!b)return;
  const t=document.querySelector("table.recent");if(!t)return;
  const hidden=[...t.querySelectorAll("tr[hidden]")];
  const page=Number(b.dataset.page)||10;
  hidden.slice(0,page).forEach(r=>r.removeAttribute("hidden"));
  const left=hidden.length-Math.min(page,hidden.length);
  if(left<=0){b.remove();return;}
  b.textContent="\u2026 "+Math.min(page,left)+" more ("+left+" left)";});
"""


# The PR column. In-flight rows render inside a `<summary>`, so this is HTML
# (see `_summary_label`) — and it is deliberately a suffix on the task line
# rather than a real table column: the page is read on a phone, where a
# five-column table wraps into unreadability.
def _pr_column(r: dict) -> str:
    """The `— PRs: Repo#N, Repo#N` suffix, plus the ledger's own badges."""
    out = ""
    prs = r.get("prs") or []
    if prs:
        links = ", ".join(f'<a href="{_attr(pr["url"])}">{pr["label"]}</a>'
                          for pr in prs)
        out += f" — PRs: {links}"
    # The badge is the LEDGER's `pending-release:` key, not a live label read.
    for link in r.get("pending_release") or []:
        out += f" — ⏳ pending release: {_summary_label(link['lib'])}"
    for lib in r.get("release_gate") or []:
        out += f" — ⏸ waiting on {_summary_label(lib)}'s release"
    return out


def _pending_release_section(groups: list) -> list:
    """Pending repositories, with a stable destination even when empty."""
    L = ["## Pending release", ""]
    if not groups:
        L += ["_(nothing pending release)_", ""]
    for g in groups:
        L += [f"**{_summary_label(g['lib'])}**", ""]
        rows = []
        for pr in _pending_rows(g):
            rows.append(f"- [{pr['label']}]({pr['url']}) — "
                        + ", ".join(f"`{s}`" for s in pr["sources"]))
        for row in g["gated"]:
            rows.append(f"- ⏸ waiting: [{_md_inline(row['title'])}]"
                        f"({row['path']})")
        L += rows or ["- _(no PR recorded — the gate names this library only)_"]
        L += [""]
    return L


def _md_inline(text: str) -> str:
    """Render the inline markdown this module authors (`code` spans only) as HTML.

    A line this module authors is written once and rendered on both pages; the
    markdown page takes it verbatim, this turns its backticks into `<code>` and
    its `**bold**` into `<b>` so the HTML twin does not print them literally.
    Deliberately not a markdown parser — it handles exactly the two constructs
    the text this module authors actually uses.
    """
    text = re.sub(r"`([^`]+)`", r"<code>\1</code>", text)
    return re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", text)


def _html_task(text_html: str, payload: str, star: str = "") -> str:
    """One task row on the HTML page: the ★ rank (a queued prompt row only),
    a real copy button, then the text."""
    return (f'<div class="task">{star}<button class="copy" '
            f'data-cmd="{_attr(payload)}" aria-label="Copy the AI '
            f'command">📋</button><p>{text_html}</p></div>')


def _queue_star(path: str, ranks: dict) -> str:
    """The read-only ★ and rank for a prompt row `queue.md` queues; else "".

    `ranks` is `queue_ranks(read_queue(mind))` — the planner's reader and
    order — matched by basename, as the lifecycle matches (an entry written
    against `draft/…` keeps its rank once the prompt is in `active/`). Plain
    text, no control: the queue is edited in a `/queue` chat, and the 📋
    beside it copies the text that chat takes."""
    rank = ranks.get(Path(path).name)
    if rank is None:
        return ""
    return (f'<span class="star" title="Queued: #{rank} in queue.md" '
            f'aria-label="Queued, rank {rank}">★<span class="qpos">#{rank}</span></span>')


def _mark_html(marks: dict, path: str) -> str:
    """The row's mark (`_marks`) in the page's quiet facet style, or ""."""
    mark = marks.get(path, ("", ""))[0]
    return f'<span class="facets"> — {mark}</span>' if mark else ""


def _queued_rows(c: dict) -> list:
    """(rank, label, ref) for each live `queue.md` prompt, in the planner's
    order: `read_queue` gives the refs, `read_queue_entries` their labels. An
    entry keeps its `draft/…` ref after its prompt moves to `active/`, so the
    row takes the path the prompt is at now, or its link would be dead."""
    active = {Path(r["path"]).name: r["path"] for r in c.get("in_flight") or []}
    active.update({Path(e["prompt"]).name: e["prompt"]
                   for e in c.get("parked") or [] if e.get("prompt")})
    drafts = {r["path"] for r in c.get("records") or []}
    labels = {}
    for e in c.get("queue") or []:
        if e["kind"] == "prompt" and e["ref"]:
            labels.setdefault(e["ref"], e["label"])
    return [(n, labels.get(ref, Path(ref).stem),
             ref if ref in drafts else active.get(Path(ref).name, ref))
            for n, ref in enumerate(c.get("queue_order") or [], 1)]


#: The Autopilot block: Goals, Queue, Questions and Shift in ONE ordinary
#: section straight above Start here, folded by the shared `section_layout`
#: like every other section. Empty states take the page's own form — a muted,
#: parenthesised line, as "(none right now)" is.
AUTOPILOT_TITLE = "Autopilot"
AUTOPILOT_ANCHOR = "autopilot"
GOALS_EMPTY = "(no goals yet — edit in chat)"
QUEUE_EMPTY = "(queue is empty — add with `/queue`)"
QUESTIONS_EMPTY = "(no open questions)"


def _md_inline_escape(text: str) -> str:
    return str(text).replace("<", "&lt;").replace(">", "&gt;").replace("[", "\\[").replace("]", "\\]")


# The ★ rank chip every queued prompt row carries, on whichever section the row
# is in.
_STEER_CSS = """\
span.star{flex:0 0 auto;display:inline-flex;align-items:center;gap:.15rem;
 min-height:2.75rem;padding:0 .4rem;font-size:1.05rem;color:#d4a017;
 border:1px solid var(--edge);border-radius:9px;background:var(--tint)}
span.star .qpos{font-size:.75rem;font-weight:700;color:var(--fg)}
"""


def _age(asked: str, today: str) -> str:
    """`asked` (an ISO time) as an age in whole days against the census date;
    "" when either cannot be read. Day-grained, so `--check` is stable."""
    try:
        days = (_dt.date.fromisoformat(today[:10]) - _dt.date.fromisoformat(asked[:10])).days
    except (TypeError, ValueError):
        return ""
    return "today" if days <= 0 else ("1 day" if days == 1 else f"{days} days")


def _is_ruling(e: dict) -> bool:
    return e["fields"].get("kind") == "ruling"


def _open_questions(c: dict) -> tuple:
    """(open, deferred) inbox questions, oldest first. Rulings (the readiness
    pass's) are counted apart, as the digest's inbox line counts them
    (`_open_rulings`)."""
    qs = sorted((e for e in c.get("questions") or [] if not _is_ruling(e)),
                key=lambda e: (e["fields"].get("asked", ""), e["n"]))
    return ([e for e in qs if e["state"] == "open"],
            [e for e in qs if e["state"] == "deferred"])


def _open_rulings(c: dict) -> list:
    """Open and deferred rulings, oldest first."""
    return sorted((e for e in c.get("questions") or [] if _is_ruling(e)
                   and e["state"] in ("open", "deferred")),
                  key=lambda e: (e["fields"].get("asked", ""), e["n"]))


def _subject(f: dict) -> str:
    """`ruling <gate>` for a ruling, else the entry's issue URL."""
    return f"ruling {f.get('gate') or '?'}" if f.get("kind") == "ruling" \
        else f.get("issue", "")


def _questions_payload(qid: str = "") -> str:
    """The 📋 text for the inbox: the `/questions` skill named portably."""
    return "Use the questions skill." + (f" {qid}" if qid else "")


def _autopilot_reading(c: dict) -> tuple:
    """(count, badge) — the one at-a-glance reading the Autopilot nav card and
    the block's badge share: `LIVE · N in progress` during a shift (count N),
    `N to review` after one (count N), else `N queued · M questions` (count
    the queued prompts)."""
    st = c.get("batch")
    shift = _shift_badge(st)
    if _shift_live(st):
        return st["in_progress"], shift
    if shift:
        return _shift_to_review(st), shift
    opened, _deferred = _open_questions(c)
    queued = len(c.get("queue_order") or [])
    return queued, (f"{queued} queued · "
                    f"{len(opened)} question{'' if len(opened) == 1 else 's'}")


def _autopilot_md(c: dict) -> list:
    """The markdown page's read-only Autopilot block, straight above Start
    here: the same four sub-parts as the HTML twin, in Start here's own
    sub-heading form (`**Title** (note)`)."""
    goals = c.get("goals") or []
    opened, deferred = _open_questions(c)
    L = [f"## {AUTOPILOT_TITLE}", "", f"_{_autopilot_reading(c)[1]}_", "",
         "**Goals** ([`goals.md`](goals.md))", ""]
    L += [f"{g['n']}. {_md_inline_escape(g['text'])}" for g in goals] or [f"_{GOALS_EMPTY}_"]
    L += ["", "**Queue** ([`queue.md`](queue.md)) — read-only; change it in a `/queue` chat", ""]
    marks = _marks(c)
    L += [f"{n}. [{_md_inline_escape(label)}]({ref})"
          + (f" — {marks[ref][0]}" if ref in marks else "")
          for n, label, ref in _queued_rows(c)] or [f"_{QUEUE_EMPTY}_"]
    n_rul = len(_open_rulings(c))
    L += ["", f"**Questions** ({len(opened)} open, {len(deferred)} deferred"
          + (f", {n_rul} ruling{'' if n_rul == 1 else 's'}" if n_rul else "") + " — "
          "[`questions.md`](questions.md))", ""]
    rulings = _open_rulings(c)
    for e in opened + rulings:
        f = e["fields"]
        age = _age(f.get("asked", ""), c.get("generated", ""))
        L.append(f"- {e['id']} — {_md_inline_escape(f.get('ask', ''))} "
                 f"({_subject(f)}" + (f", {age}" if age else "") + ")")
    if not opened and not rulings:
        L.append(f"_{QUESTIONS_EMPTY}_")
    L += ["", _shift_md(c.get("batch"), c.get("last_batch"),
                         _homeostasis_url(c.get("home", ""))), ""]
    return L


def _issue_link(url: str) -> str:
    """` — issue #N`, linked, as the In flight rows write an issue; "" if none."""
    if not str(url).startswith("https://"):
        return ""
    m = re.search(r"/(?:issues|pull)/(\d+)", url)
    return f' — <a href="{_attr(url)}">issue #{m.group(1) if m else "?"}</a>'


def _question_row(c: dict, e: dict, link) -> str:
    """One question as an ordinary task row: its 📋 copies `Use the questions
    skill. Q<n>`; the text is the id, the task, the ask, then the quiet facets."""
    f = e["fields"]
    task = f.get("task", "")
    age = _age(f.get("asked", ""), c.get("generated", ""))
    text = (f"<b>{_attr(e['id'])}</b> "
            + link(task, _summary_label(Path(task).stem or e["title"]))
            + f" — {_summary_label(f.get('ask', ''))}")
    if f.get("options"):
        text += f' — <span class="facets">{_summary_label(f["options"])}</span>'
    text += (f' — <span class="facets">{_summary_label(_subject(f))}</span>'
             if _is_ruling(e) else _issue_link(f.get("issue", "")))
    meta = f"from shift {_summary_label(f.get('shift', '?'))}" + (f" · {age}" if age else "")
    if e["state"] == "deferred":
        meta += f" · deferred until {_summary_label(f.get('until') or 'the next sitting')}"
    text += f'<span class="facets"> — {meta}</span>'
    return _html_task(text, _questions_payload(e["id"]))


def _autopilot_html(c: dict, link, h2) -> list:
    """The read-only Autopilot block, straight above Start here.

    One plain `<h2>` section, so the shared `section_layout` folds it like
    every other section, with one badge (`_autopilot_reading`, passed as its
    summary; the nav card shows the same reading's count). Inside, four
    sub-parts in Start here's conventions — an `<h3>` with a `facets` note,
    ordinary `.task` rows with their 📋, a muted parenthesised line when empty:

    - Goals, from `goals.md`, as a plain list (goals carry no action);
    - Queue, from `queue.md` via the planner's `read_queue`, each row with its
      ★ rank and the prompt's 📋;
    - Questions, each row's 📋 copying `Use the questions skill. Q<n>`;
      deferred ones fold behind a `<details>`;
    - Shift (`batch/_status.py`): the running or to-be-reviewed shift's
      detail, else one quiet line naming the last shift and its issue.

    Server-rendered, no script, no form or input: edits happen in chat."""
    goals = c.get("goals") or []
    queue = _queued_rows(c)
    opened, deferred = _open_questions(c)
    H = [h2(AUTOPILOT_TITLE, ""), '<h3 id="goals">Goals</h3>']
    if goals:
        H.append("<ol>" + "".join(f"<li>{_summary_label(g['text'])}</li>"
                                  for g in goals) + "</ol>")
    else:
        H.append(f'<p class="muted">{GOALS_EMPTY}</p>')
    H.append('<h3 id="queue">Queue <span class="facets">(read-only — paste a '
             "row's 📋 into a chat that ran <code>/queue</code> to change it)</span></h3>")
    marks = _marks(c)
    H += [_html_task(link(ref, _summary_label(label)) + _mark_html(marks, ref),
                     marks.get(ref, ("", ""))[1] or _prompt_payload(ref),
                     _queue_star(ref, {Path(ref).name: n}))
          for n, label, ref in queue] or [f'<p class="muted">{_md_inline(QUEUE_EMPTY)}</p>']
    rulings = _open_rulings(c)
    n_rul = (f", {len(rulings)} ruling{'' if len(rulings) == 1 else 's'}" if rulings else "")
    H.append(f'<h3 id="inbox">Questions <span class="facets">({len(opened)} open, '
             f"{len(deferred)} deferred{n_rul} — read-only; answer by pasting a 📋 into a "
             "chat)</span></h3>")
    if opened:
        H.append(_html_task("Answer the open questions in one sitting",
                            _questions_payload()))
        H += [_question_row(c, e, link) for e in opened]
    else:
        H.append(f'<p class="muted">{QUESTIONS_EMPTY}</p>')
    if deferred:
        H += ["<details>", f"<summary>{len(deferred)} deferred</summary>"]
        H += [_question_row(c, e, link) for e in deferred]
        H += ["</details>"]
    H += [_question_row(c, e, link) for e in rulings]
    H.append(_shift_html(c.get("batch"), c.get("last_batch"),
                         _homeostasis_url(c.get("home", ""))))
    return H


def _with_csp(page: str) -> str:
    """Pin the page's one inline script by hash and allow no connections at
    all (`default-src 'none'` covers `connect-src`: the page is read-only).
    A meta CSP because Pages cannot set headers; the hash is computed here,
    so `--check` stays deterministic."""
    import base64
    import hashlib
    scripts = re.findall(r"<script>(.*?)</script>", page, re.S)
    if len(scripts) != 1:
        raise ValueError(f"dashboard.html must carry exactly one inline script, "
                         f"found {len(scripts)}")
    digest = base64.b64encode(hashlib.sha256(scripts[0].encode("utf-8")).digest()).decode()
    csp = ("default-src 'none'; "
           f"script-src 'sha256-{digest}'; "
           "style-src 'unsafe-inline'; "
           "img-src data:; base-uri 'none'; form-action 'none'")
    meta = (f'<meta http-equiv="Content-Security-Policy" content="{csp}">\n'
            '<meta name="referrer" content="no-referrer">')
    return page.replace('<meta charset="utf-8">', '<meta charset="utf-8">\n' + meta, 1)


def render_dashboard_html(c: dict) -> str:
    """Render the census as `dashboard.html` — the one-tap-copy twin.

    Same content as `render_dashboard`, different constraint: this page is
    served by GitHub Pages (see PyAutoMind's `pages_dashboard.yml`), so it may
    carry the JavaScript that GitHub's markdown rendering strips — a real
    copy-to-clipboard button per task. Links are absolute (from the census
    `home`) because Pages serves this file away from the repo blobs; with no
    home they fall back to relative paths. The Hygiene section stays
    markdown-only — this page exists to pick from, not to audit.
    Self-contained by design: inline CSS/JS, no external assets.
    """
    records = sorted(_ordinary(c["records"]), key=_pick_key)
    home = c.get("home", "")
    blob = f"{home}/blob/main/" if home else ""

    def link(path, text_html):
        return f'<a href="{_attr(blob + path)}">{text_html}</a>'

    ranks = queue_ranks(c.get("queue_order") or [])
    marks = _marks(c)

    def star(path, title):
        return _queue_star(path, ranks)

    def record_row(r):
        text = link(r["path"], _summary_label(r["title"])) + pills(
            *(_summary_label(x) for x in (r["target"], r["difficulty"],
                                          r["autonomy"], r["priority"])),
            work_type=r["work_type"])
        if r.get("blocked"):
            text += f'<span class="facets">{_summary_label(_gate_label(r))}</span>'
        text += _mark_html(marks, r["path"])
        return _html_task(text, marks.get(r["path"], ("", ""))[1] or _prompt_payload(r["path"]),
                          star(r["path"], r["title"]))

    H = [
        "<!doctype html>",
        '<html lang="en">',
        "<head>",
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        "<title>PyAutoMind Dashboard</title>",
        f"<!-- generated by `pyauto-brain intake dashboard --apply` on "
        f"{c['generated']} — regenerate, do not hand-edit -->",
        f"<style>{_theme_css(THEME_ORGAN)}{_FRESH_CSS}{_STEER_CSS}</style>",
        "</head>",
        "<body>",
        hero(THEME_ORGAN, "Dashboard", navigation=_dashboard_navigation(c),
             navigation_columns=8),
    ]
    H.append(orchestration_panel(
        "mind", "Plan and coordinate development",
        "Review the task queue, choose priorities and carry accepted work through the development workflow.",
        (
            "Use this chat as an ongoing place to develop ideas and manage the PyAutoMind "
            "task queue. Read PyAutoMind/AGENTS.md and current task state, checking relevant "
            "prompts, claims and linked evidence before making recommendations.\n\n"
            "When I give no particular direction, review suggested starting points, active "
            "and planned work, epics, the backlog—including items awaiting human review—and "
            "work pending release. Summarize what needs attention, what is blocked and which "
            "decisions would move things forward. Recommend priorities with reasons, "
            "distinguishing verified progress from stale or missing evidence. Leave parked "
            "work out of the routine check-in unless I ask about it or it directly affects "
            "current work.\n\n"
            "When I supply an idea, question or task, make that the main focus. Help me "
            "explore requirements, write or improve a task prompt, compare approaches, define "
            "completion criteria, split substantial work into manageable phases, or "
            "reconsider priorities. Bring in related queue items and dependencies where "
            "useful; do not repeat the full queue review on every follow-up.\n\n"
            "Discuss unclear requirements with me and offer concrete wording or options. "
            "Preserve my original intent, identify assumptions and distinguish agreed "
            "decisions from suggestions. Check for overlapping tasks and existing work before "
            "proposing a new task.\n\n"
            "Help me select work to start or resume. When I ask to bundle work, find suitable "
            "tasks and agree their scope and grouping for that request; do not create or "
            "maintain a separate bundle backlog. When requested, plan a batch around my "
            "available review time.\n\n"
            "Use intake to record new intent and the established development workflow for "
            "accepted implementation. Use the appropriate lifecycle procedure for task-state "
            "changes, preserving existing claims and approvals. Carry clearly authorized work "
            "through its workflow, asking when a missing decision materially changes the next "
            "step. Do not infer authorization to start implementation, merge, close or "
            "discard work merely from its presence in the queue.\n\n"
            "Keep track of decisions and outstanding questions throughout this conversation. "
            "After changes, report what was recorded, where it lives and what remains to do."
        ),
        work_links=[{"label": "Open Mind repository", "href": home}] if home else [], organ="mind",
        refreshed_at=c.get("refreshed_at"),
        refresh_url=home + "/actions/workflows/dashboard_refresh.yml" if home else None))
    if c.get("drift"):
        H += ['<p>⚠️ <b>Needs lifecycle reconciliation</b> — draft prompts '
              "whose body records a fix PR (done, never advanced):</p>", "<ul>"]
        H += [f"<li><code>{_attr(d)}</code></li>" for d in c["drift"]]
        H += ["</ul>"]
    flags = c.get("looks_shipped") or []
    if flags:
        H += ['<a id="looks-shipped"></a><h2>Looks shipped — confirm</h2>',
              f'<p class="muted">{len(flags)} draft(s) with strong evidence the '
              "work already shipped. Held out of the pick lists and the batch "
              "planner until closed or dismissed in "
              f"<code>{_shipped.DISMISS_FILE}</code>.</p>"]
        for f in flags:
            kinds = ", ".join(sorted({s.get("kind", "?") for s in f["signals"]}))
            text = link(f["path"], _summary_label(f["title"]))
            text += f' — <span class="facets">{_summary_label(kinds)}</span>'
            if f["signals"]:
                text += (f'<br><span class="facets">'
                         f'{_summary_label(_clip(f["signals"][0].get("evidence", "")))}'
                         "</span>")
            H.append(_html_task(text, _looks_shipped_payload(f)))

    def h2(title, src):
        # Every section links the markdown file it is rendered from — the
        # registry file is the full record, the page is the view.
        a = (f' <a class="mdsrc" href="{_attr(blob + src)}">markdown '
             "version</a>") if blob and src else ""
        anchor = {"In flight": "in-flight",
                  "Planned": "planned", "Backlog": "backlog",
                  "Epics": "epics", AUTOPILOT_TITLE: AUTOPILOT_ANCHOR}.get(title)
        prefix = f'<a id="{anchor}"></a>' if anchor else ""
        return prefix + f"<h2>{title}{a}</h2>"

    H += _autopilot_html(c, link, h2)
    H += ['<a id="start-here"></a><h2>Start here</h2>']

    members = _epic_members(c)
    standalone = [r for r in records if not r.get("epic")]
    pickable = _unflagged(c, standalone)
    high = _highest_priority(pickable)
    quick = _fits_a_slot(pickable)
    for title, note, rows in (
        ("Highest priority", "filed as high", high),
        ("Fits a slot", "ready to run unattended, cheapest to review first",
         quick),
    ):
        shown = rows[:PICK_LIST_MAX]
        more = (f" — showing {len(shown)} of {len(rows)}"
                if len(rows) > len(shown) else "")
        H += [f'<h3>{title} <span class="facets">({note}){more}</span></h3>']
        H += [record_row(r) for r in shown] or ['<p class="muted">(none right now)</p>']
    H += _homeostasis_html(c, record_row)

    known = {e["slug"] for e in c.get("epics") or []}
    stray = [s for s in members if s not in known]
    H += [h2("Epics", "epics.md")]
    if not c.get("epics") and not stray:
        H.append('<p class="muted">(no epics)</p>')
    if c.get("epics") or stray:
        H += [
              '<p class="muted">Long-running multi-phase programmes — 📋 '
              "copies a prompt that works out where the epic stands from its "
              f"ledger and continues it from the next logical point. "
              f"{EPIC_ORDER_CAUTION}</p>"]
        for e in c.get("epics") or []:
            rows = members.get(e["slug"], [])
            text = f"<b>{_summary_label(e.get('title') or e['slug'])}</b>"
            href = _ledger_href(e)
            if e.get("ledger"):
                ledger = f"<code>{_attr(e['ledger'])}</code>"
                if href:
                    url = href if href.startswith("https://") else blob + href
                    ledger = f'<a href="{_attr(url)}">{ledger}</a>'
                text += f' — <span class="facets">ledger: {ledger}</span>'
            if e.get("status"):
                text += (f' — <span class="facets">'
                         f'{_summary_label(_clip(e["status"]))}</span>')
            resume = _html_task(text, _epic_prompt(e),
                                "" if href.startswith("https://") else star(href, ""))
            if not rows:
                H.append(resume)
                continue
            H += ["<details>",
                  f"<summary>{_summary_label(_epic_name(e))} — "
                  f"{len(rows)} queued prompt(s), in order</summary>",
                  resume]
            H += [record_row(r) for r in rows]
            H += ["</details>"]
        for slug in stray:
            rows = members[slug]
            H += ["<details>",
                  f"<summary>{_summary_label(slug)} — {len(rows)} queued "
                  "prompt(s) — ⚠️ not in epics.md</summary>"]
            H += [record_row(r) for r in rows]
            H += ["</details>"]

    H += [h2("In flight", "active.md")]
    for r in _flight_rows(c):
        text = link(r["path"], _summary_label(r["title"]))
        if r["issue_no"]:
            text += f' — <a href="{_attr(r["issue"])}">issue #{r["issue_no"]}</a>'
        if r.get("date"):
            text += f'<span class="facets">{_dated(r)}</span>'
        if r["status"]:
            hand = "✋ " if _human_move(r["status"]) else ""
            text += (f' — <span class="facets">{hand}'
                     f'{_summary_label(_clip(r["status"]))}</span>')
        text += _pr_column(r)
        H.append(_html_task(text, _prompt_payload(r["path"]),
                            star(r["path"], r["title"])))
    if not c["in_flight"]:
        H.append('<p class="muted">(nothing in flight)</p>')

    for key, heading, verb in (("planned", "Planned", "start"),):
        rows = c[key]
        H += [h2(heading, f"{key}.md"), "<details>",
              f"<summary>{len(rows)} task(s)</summary>"]
        for e in rows:
            text = f"<b>{_summary_label(e['slug'])}</b>"
            if e["issue_no"]:
                text += (f' — <a href="{_attr(e["issue"])}">'
                         f'issue #{e["issue_no"]}</a>')
            if e.get("date"):
                text += f'<span class="facets">{_dated(e)}</span>'
            if e["status"]:
                text += (f' — <span class="facets">'
                         f'{_summary_label(_clip(e["status"]))}</span>')
            H.append(_html_task(text, _registry_payload(e, key, verb)))
        if not rows:
            H.append('<p class="muted">(none)</p>')
        H.append("</details>")

    H += [h2("Backlog", "draft").replace("/blob/main/draft", "/tree/main/draft")]
    if _backlog_line(c):
        H.append(f"<p>{_backlog_line(c)}</p>")
    reviews = c.get("human_review") or []
    H += ['<details id="human-review">',
          f'<summary>Human review — {len(reviews)}</summary>']
    for r in reviews:
        text = link(r["path"], _summary_label(r["title"]))
        text += pills(*(_summary_label(x) for x in
                        (r["target"], r["autonomy"], r["priority"])),
                      work_type=HUMAN_REVIEW)
        if r.get("date"):
            text += f'<span class="facets">{_dated(r)}</span>'
        H.append(_html_task(text, _review_payload(r), star(r["path"], r["title"])))
    if not reviews:
        H.append('<p class="muted">(nothing awaiting review)</p>')

    H.append("</details>")

    for wt in c["by_work_type"]:
        rows = [r for r in standalone if r["work_type"] == wt]
        if not rows:
            continue
        H += ["<details>", f"<summary>{wt} — {len(rows)}</summary>"]
        H += [record_row(r) for r in rows]
        H += ["</details>"]

    recent = c.get("recent") or []
    H += ['<a id="recent"></a>' + h2("Recent", "dashboard.md#recent")]
    if not recent:
        H.append('<p class="muted">(no recent activity)</p>')
    if recent:
        H += ['<table class="recent">']
        for r in recent:
            # Every row ships in the DOM and in sight; the script hides the
            # ones past the first page and shows the button — so a reader
            # with JS off sees the whole feed rather than ten rows and a dead
            # button.
            H += ["<tr>",
                  f'<td class="when">{r["date"]}</td>',
                  f'<td class="what">{_summary_label(r["event"])}</td>',
                  f'<td>{link(r["path"], _summary_label(_clip(r["title"], 70)))}'
                  + (f'<span class="facets"> — {r["mark"]}</span>' if r.get("mark") else "")
                  + "</td>",
                  f'<td class="pick"><button class="copy" '
                  f'data-cmd="{_attr(r["payload"])}" aria-label="Copy the '
                  f'AI prompt">📋</button></td>',
                  "</tr>"]
        H += ["</table>"]
        rest = len(recent) - RECENT_PAGE
        if rest > 0:
            H += [f'<button class="more" data-page="{RECENT_PAGE}" hidden>'
                  f'… {min(RECENT_PAGE, rest)} more ({rest} left)</button>']

    groups = c.get("pending_release") or []
    H += ['<a id="pending-release"></a>' + h2("Pending release", "active.md")]
    if not groups:
        H.append('<p class="muted">(nothing pending release)</p>')
    if groups:
        for g in groups:
            H.append(f"<h3>{_summary_label(g['lib'])}</h3>")
            items = [f'<li><a href="{_attr(pr["url"])}">{pr["label"]}</a> '
                     f'<span class="facets">'
                     f'{_summary_label(", ".join(pr["sources"]))}</span></li>'
                     for pr in _pending_rows(g)]
            items += [f'<li>⏸ waiting: {link(row["path"], _summary_label(row["title"]))}'
                      "</li>" for row in g["gated"]]
            H.append("<ul>" + "".join(
                items or ["<li>(no PR recorded — the gate names this library "
                          "only)</li>"]) + "</ul>")

    footer = boards_footer(dict(_board_links(home)), THEME_ORGAN)
    if footer:
        H.append(footer)
    H += [f"<script>{_THEME_JS}{_MORE_JS}</script>", "</body>", "</html>"]
    # The Autopilot badge is a reading, not the nav card's bare number, so it
    # goes in through the shared layout's `summaries` — the one mechanism
    # every owner uses for that.
    badges = {AUTOPILOT_ANCHOR: {"count": _autopilot_reading(c)[1]}}
    severity, waiting = _flight_waiting(c)
    if waiting:
        badges["in-flight"] = {"count": c["issued_count"], "status": severity,
                               "label": waiting}
    return _with_csp(section_layout("\n".join(H) + "\n", badges))


def _dashboard_body(page: str) -> str:
    """The page minus its generation stamp — what `--check` compares.

    The stamp changes every day the generator runs; comparing it would make
    every re-render look like drift and the self-heal push a daily commit.
    """
    return normalize_refresh_stamp("\n".join(
        l for l in page.splitlines() if not l.startswith("<!-- generated by")))


# --- the cockpit feed (state.json) --------------------------------------------
# The third render of the one census: the per-organ machine surface the cockpit
# and the phone read (board/_state.py, contract v1). Every item's prompt is a
# payload the page already copies — `/start_dev <path>`, `_review_payload`,
# `REFRESH_PAYLOAD` — composed, never re-derived.
# The cap bounds what is only offered. A red or yellow row waits on the human and
# is always listed; the first suggested tasks are listed however many wait.
STATE_ITEM_CAP = 20
STATE_PICK_FLOOR = 3
# In-flight registry statuses that are a human's move. Red: the task cannot
# advance until someone answers; yellow: it is done on its side and waits on a
# merge or a release, or its status says in words that it waits on a person.
_WAITS = r"awaiting[-\s](?:(?:an?|the)[-\s])?"
_HUMAN_RED = re.compile(
    rf"(?<![\w-])(?:{_WAITS}(?:human(?:'s)?[-\s])?(?:input|ruling|compute[-\s]go)"
    r"|blocked)\b", re.I)
_HUMAN_YELLOW = re.compile(
    rf"(?<![\w-])(?:{_WAITS}(?:human|merge|review)|library-shipped"
    r"|prs?[-\s]open(?:ed)?)\b", re.I)
# "no PR open yet", "no longer awaiting human", "was awaiting-ruling": the
# words before a match, in the same clause, say that it does not hold.
_NOT_NOW = re.compile(r"\b(?:no|not|never|without|was|were)\s+(?:[^\s,;:()—]+\s+)?$", re.I)


def _human_move(status: str) -> str:
    """`red`, `yellow` or "" — whether, and how, an in-flight row's free-text
    `status:` says that it waits on a person."""
    for severity, rx in (("red", _HUMAN_RED), ("yellow", _HUMAN_YELLOW)):
        if any(not _NOT_NOW.search(status[:m.start()]) for m in rx.finditer(status)):
            return severity
    return ""


def _now_iso() -> str:
    """The render time, whole-second ISO-8601 UTC with a `Z`.

    The census `generated` is date-only (the page stamp), and the contract
    needs a time — so the feed carries the real render time and `--check`
    normalises it out (`_state_body`)."""
    now = _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0)
    return now.strftime("%Y-%m-%dT%H:%M:%SZ")


def _one(text: str) -> str:
    return " ".join(str(text).split())


def _start_here_picks(c: dict) -> list:
    """The Start-here pick lists as the page shows them — high priority, then
    fits-a-slot — de-duplicated, epic members excluded, each list capped at
    PICK_LIST_MAX exactly as rendered."""
    records = sorted(_ordinary(c["records"]), key=_pick_key)
    standalone = _unflagged(c, [r for r in records if not r.get("epic")])
    high = _highest_priority(standalone)[:PICK_LIST_MAX]
    quick = _fits_a_slot(standalone)[:PICK_LIST_MAX]
    out, seen = [], set()
    for r in high + quick:
        if r["path"] not in seen:
            seen.add(r["path"])
            out.append(r)
    return out


def _state_status(c: dict, picks: list) -> str:
    if not (c["records"] or c["in_flight"] or c.get("human_review")
            or c.get("parked") or c.get("planned")):
        return "grey"
    moves = {_human_move(r.get("status") or "") for r in c["in_flight"]}
    if c.get("drift") or "red" in moves:
        return "red"
    if ("yellow" in moves
            or c.get("human_review") or c.get("pending_release") or picks
            or c.get("looks_shipped") or _promoted(c)):
        return "yellow"
    return "green"


def _state_items(c: dict, picks: list) -> list:
    home = c.get("home", "")
    blob = f"{home}/blob/main/" if home else ""
    pages = _pages_url(home)

    def link(path):
        return blob + path if blob else None

    items = []
    if c.get("drift"):
        items.append({
            "severity": "red",
            "text": f"{len(c['drift'])} prompt(s) need lifecycle reconciliation",
            "url": None, "prompt": REFRESH_PAYLOAD})
    # One yellow summary first among the yellow rows: the item cap may cut the
    # per-prompt info rows below.
    promoted = _promoted(c)
    if promoted:
        items.append({"severity": "yellow",
                      "text": f"{PROMOTED_TITLE}: {len(promoted)} prompt(s) need you "
                              "— see the dashboard",
                      "url": f"{pages}#promoted-homeostasis" if pages else None,
                      "prompt": None,
                      "reason": f"generated by {HOMEOSTASIS_TITLE}"})
    for r in c["in_flight"]:
        sev = _human_move(r.get("status") or "")
        if not sev:
            continue
        prs = r.get("prs") or []
        items.append({
            "severity": sev,
            "text": _one(f"{r['title']} — {_clip(r['status'])}"),
            "url": prs[0]["url"] if prs else (r.get("issue") or None),
            # the row's own 📋 payload on the page
            "prompt": f"Use the start-dev skill. {r['path']}"})
    for f in c.get("looks_shipped") or []:
        kinds = ", ".join(sorted({s.get("kind", "?") for s in f["signals"]}))
        items.append({"severity": "yellow",
                      "text": _one(f"looks shipped — confirm: {f['title']} "
                                   f"({kinds})"),
                      "url": link(f["path"]),
                      "prompt": _looks_shipped_payload(f)})
    for r in c.get("human_review") or []:
        title = re.sub(r"^human review:\s*", "", r["title"], flags=re.I)
        items.append({"severity": "yellow",
                      "text": _one(f"human review: {title}"),
                      "url": link(r["path"]), "prompt": _review_payload(r)})
    for g in c.get("pending_release") or []:
        rows = _pending_rows(g)
        if len(rows) > 1:
            # One release clears them all, and a row for each would leave no
            # room for the suggested tasks: the page lists them.
            items.append({"severity": "yellow",
                          "text": f"pending release: {g['lib']} — {len(rows)} pull requests",
                          "url": f"{pages}#pending-release" if pages else None,
                          "prompt": None})
            rows = []
        for pr in rows:
            # The label names the repository, which is nearly always the library.
            lib = "" if pr["label"].startswith(f"{g['lib']}#") else f"{g['lib']} "
            more = len(pr["sources"]) - 1
            items.append({"severity": "yellow",
                          "text": _one(f"pending release: {lib}{pr['label']} — "
                                       f"{pr.get('task', '')}"
                                       + (f" and {more} more" if more else "")),
                          "url": pr["url"], "prompt": None})
        for row in g["gated"]:
            items.append({"severity": "yellow",
                          "text": _one(f"waiting on {g['lib']}'s release: "
                                       f"{row['title']}"),
                          "url": row.get("issue") or None,
                          "prompt": f"Use the start-dev skill. {row['path']}"})
    for r in picks:
        items.append({"severity": "info",
                      "text": _one(f"pick: {r['title']}"),
                      "url": link(r["path"]),
                      "prompt": f"Use the start-dev skill. {r['path']}"})
    # Generated prompts, marked: the judge ones need the human; the glance
    # ones are one summary row pointing at the Brain board's Homeostasis.
    for r in _promoted(c):
        items.append({"severity": "info",
                      "text": _one(f"promoted from Homeostasis: {r['title']}"),
                      "url": link(r["path"]),
                      "prompt": f"Use the start-dev skill. {r['path']}",
                      "reason": _one(f"generated by {HOMEOSTASIS_TITLE}; "
                                     f"Source-key: {r['source_key']}")})
    if (c.get("homeostasis") or {}).get("glance"):
        items.append({"severity": "info", "text": _homeostasis_line(c),
                      "url": c["homeostasis"].get("board") or None, "prompt": None,
                      "reason": f"generated by {HOMEOSTASIS_TITLE}"})
    order = {"red": 0, "yellow": 1, "info": 2}
    items.sort(key=lambda i: order[i["severity"]])  # stable: section order kept
    waiting = sum(i["severity"] != "info" for i in items)
    return items[:max(STATE_ITEM_CAP, waiting + STATE_PICK_FLOOR)]


def render_state(c: dict) -> str:
    """`state.json` — the Mind's organ-cockpit feed, as JSON text.

    Status: red when a task waits on a human's answer (awaiting-input,
    awaiting-ruling, awaiting-compute-go or blocked) or the prompts have
    lifecycle drift; yellow when work waits on a merge, a release, a review or
    a person, or there are picks to start; green otherwise;
    grey when the Mind holds nothing at all. The headline is the Start-here
    count line, state-word prefixed when not green."""
    home = c.get("home", "")
    picks = _start_here_picks(c)
    status = _state_status(c, picks)
    line = f"{len(picks)} picks · {c['issued_count']} in flight"
    if status == "grey":
        line = "no tasks held"
    headline = line if status == "green" else f"{status.upper()} — {line}"
    state = build_state(
        organ="mind",
        repo=home.rstrip("/").rsplit("/", 1)[-1] if home else "PyAutoMind",
        status=status,
        headline=headline,
        updated=_now_iso(),
        # the Pages site this feed is served from; relative when underivable
        pages_url=_pages_url(home) or "./",
        items=_state_items(c, picks),
    )
    return json.dumps(state, indent=2) + "\n"


def _state_body(text: str) -> str:
    """The feed minus its `updated` stamp — what `--check` compares.

    `updated` is the render time, so comparing it would make every re-render
    drift (the same reason `_dashboard_body` drops the page stamp)."""
    try:
        obj = json.loads(text)
    except ValueError:
        return text
    if isinstance(obj, dict):
        obj.pop("updated", None)
    return json.dumps(obj, sort_keys=True)


def _page_body(name: str, text: str) -> str:
    return _state_body(text) if name == "state.json" else _dashboard_body(text)


def emit_census(c: dict):
    def _fmt(counts, top=None):
        items = list(counts.items())[:top]
        s = " · ".join(f"{k} {n}" for k, n in items)
        return s + (" · …" if top and len(counts) > top else "")

    print("== Mind census ==")
    print(f"Filed prompts:   {c['total']}   (already issued: {c['issued_count']})")
    print(f"Registry:        in flight {c['issued_count']} · parked "
          f"{len(c['parked'])} · planned {len(c['planned'])}")
    print(f"Human review:    {len(c.get('human_review') or [])} shipped task(s) "
          "flagged for a human to sign off")
    print(f"By work-type:    {_fmt(c['by_work_type'])}")
    print(f"By target:       {_fmt(c['by_target'], top=8)}")
    print(f"By difficulty:   {_fmt(c['by_difficulty'])}")
    print(f"By priority:     {_fmt(c['by_priority'])}")
    print(f"By lane:         {_fmt(c['by_lane'])}")
    print(f"Hygiene:         {len(c['hygiene'])} prompt(s) without a metadata "
          "header (--json lists them)")


# --- formalise (retroactive conception) ----------------------------------------
# The backlog's raw prompts are intended word-vomit — conception deferred, not
# defects (hence *formalise*, not "repair"). Formalise derives the missing header
# fields and inserts them without touching a single existing line of prose.
_FIELD_LINE = re.compile(
    r"(Type|Target|Difficulty|Autonomy|Priority|Status):\s*\S")


def _derive_fields(text: str, work_type: str, target: str) -> dict:
    """Derive a full header for a prompt body, folder identity authoritative.

    Type/Target come from the taxonomy folder; the rest runs the same
    sizing-faculty path `analyse` uses at conception time. Every key of
    `HEADER_FIELDS` is in the answer: `formalise` fills whichever is missing.
    """
    repos = _repos_in(text)
    tgt = normalise_repo(target) if target != "-" else "?"
    if tgt in KNOWN_REPOS and tgt not in repos:
        repos = sorted(set(repos) | {tgt})
    # Same precedence as conception: what the author already stated wins.
    inline, _spans = declared_inline(text)
    header = declared_header("\n".join(_header_lines(text)))
    declared = {k: v for k, v in {
        "difficulty": header["declared_difficulty"] or inline.get("difficulty"),
        "autonomy": header["declared_autonomy"] or inline.get("autonomy"),
        "priority": header["priority"] or inline.get("priority"),
    }.items() if v}
    p = {"text": text, "repos": repos, "words": len(text.split()),
         "target": target, "work_type": work_type,
         "declared_difficulty": declared.get("difficulty")}
    level, _score, factors, _derived = effective_difficulty(p)
    p.update({k: header.get(k) for k in
              ("witness", "declared_consequence", "declared_review_minutes")})
    consequence, _why, _tier = effective_consequence(p, factors)
    minutes, _estimate = effective_review_minutes(p, consequence, level)
    return {
        "type": work_type,
        "target": REPO_DISPLAY.get(tgt, target if target != "-" else "?"),
        "difficulty": level,
        "autonomy": declared.get("autonomy") or infer_autonomy(level, factors),
        "priority": declared.get("priority") or infer_priority(text),
        "status": "formalised",
        "consequence": consequence,
        "review-minutes": str(minutes),
    }


def _insert_fields(text: str, add: dict, has_header: bool, title: str) -> str:
    """Insert the missing `Field: value` lines, preserving every existing line.

    Partial header -> append after the last recognised field line in the leading
    block (non-field lines like `Repos:` / `Milestone:` stay put). A header with
    none of those fields (only `Filed:`, say) -> insert above its first line, so a
    value that runs over several lines is never split. No header but
    a leading `# heading` -> insert below it. Neither -> prepend a derived
    `# <title>` so the file lands on the blessed shape.
    """
    lines = text.splitlines()
    field_lines = [f"{f.capitalize()}: {add[f]}" for f in HEADER_FIELDS if f in add]
    if has_header:
        header = _header_lines(text)
        at = max((i + 1 for i, ln in enumerate(header)
                  if _FIELD_LINE.match(ln.strip())), default=None)
        if at is None:
            at = next(i for i, ln in enumerate(header) if _HEADER_LINE.match(ln.strip()))
        lines[at:at] = field_lines
    else:
        first = next((i for i, ln in enumerate(lines) if ln.strip()), 0)
        if lines and lines[first].lstrip().startswith("#"):
            lines[first + 1:first + 1] = [""] + field_lines
        else:
            lines[:0] = [f"# {title}", ""] + field_lines + [""]
    # Preserve the file's own line endings — "verbatim" includes bytes, and a
    # CRLF prompt must not come back LF-normalised with every line rewritten.
    nl = "\r\n" if "\r\n" in text else "\n"
    return nl.join(lines) + (nl if text.endswith("\n") else "")


def formalise(mind: Path, prefix: str = "", apply: bool = False) -> dict:
    """Retroactively formalise headerless / incomplete backlog prompts in place.

    Reuses the census to select records with missing fields; writes ONLY under
    --apply. Never moves or deletes a file — a work-type disagreement between
    the body classifier and the taxonomy folder becomes a re-home *suggestion*
    for a human, because the folder is authoritative.
    """
    c = census(mind)
    proposals, suggestions = [], []
    for r in c["records"]:
        if prefix and not _prefix_match(r["path"], prefix):
            continue
        if not r["missing"]:
            continue
        path = mind / r["path"]
        # newline="" keeps \r\n intact — read_text's universal-newline mode
        # would silently translate it and defeat the verbatim write-back.
        with path.open(encoding="utf-8", errors="replace", newline="") as fh:
            text = fh.read()
        derived = _derive_fields(text, r["work_type"], r["target"])
        add = {f: derived[f] for f in r["missing"]}
        proposals.append({"path": r["path"], "title": r["title"],
                          "add": add, "keep": r["header"]})
        if apply:
            new = _insert_fields(text, add, bool(r["header"]), r["title"])
            stamp = (f"<!-- formalised retroactively by the Intake (Conception) "
                     f"Agent on {_dt.date.today().isoformat()} -->")
            if "formalised retroactively" not in new:
                nl = "\r\n" if "\r\n" in new else "\n"
                new = new.rstrip("\r\n") + nl + nl + stamp + nl
            path.write_text(new, encoding="utf-8", newline="")
        wt_guess, conf, _hits_ = classify_work_type(text)
        if (conf != "low" and wt_guess != r["work_type"]
                and r["work_type"] != "triage"):
            suggestions.append(f"{r['path']} — classifier reads as {wt_guess} "
                               f"({conf}); filed under {r['work_type']}/")
    return {
        "generated": _dt.date.today().isoformat(),
        "scanned": c["total"],
        "formalised": len(proposals),
        "applied": bool(apply),
        "proposals": proposals,
        "rehome_suggestions": suggestions,
    }


def emit_formalise(res: dict):
    verb = "formalised" if res["applied"] else "to formalise"
    print(f"== Intake formalise: {res['formalised']} prompt(s) {verb} "
          f"(of {res['scanned']} scanned) ==")
    for p in res["proposals"]:
        adds = " · ".join(f"{f.capitalize()}: {v}" for f, v in p["add"].items())
        print(f"  {p['path']}")
        print(f"      + {adds}")
    if res["rehome_suggestions"]:
        print(f"Re-home suggestions ({len(res['rehome_suggestions'])}) — "
              "folder stays authoritative; move by hand if the classifier is right:")
        for s in res["rehome_suggestions"]:
            print(f"  - {s}")
    if not res["applied"]:
        print("\n(dry-run — re-run `intake --apply formalise` to write the headers)")


# --- reconcile (shipped-but-stale audit) ----------------------------------------
# A prompt's Status: header is NOT a completeness signal — formalise preserves an
# existing Status verbatim, so shipped work can still read "Status: planned".
# Reconcile cross-references the backlog against the Mind's shipped-state
# records and RANKS suspects for a human to retire. Read-only, always: retiring
# a prompt (to the complete/ archive) stays a human act, and the final
# verification — the target repo's git log / merged PRs — is out of scope.
_STOPWORDS = frozenset(
    "the a an of to in for and or is are be with on by via from into as at it "
    "this that use using make add new fix update support get set can we i you "
    "our my need should will when once each all its".split())
# Wording in a completion-record reference line that marks the prompt as a
# deferred follow-up (still open) rather than the shipped task itself.
_FOLLOWUP_WORDS = ("follow", "restore", "parked", "remain", "blocked", "later",
                   "next step", "next-step", "deferred")
# Wording that makes a reference line an assertion the work is DONE, rather than
# a passing mention — the difference between a citation and a completion claim.
_SHIPPED_WORDS = ("shipped", "delivered", "merged", "completed", "closed out",
                  "close-out", "landed", "is done", "now on main")
#: A rare identifier says far more than a shared English word. Backticked
#: snake_case / CamelCase with at least two segments — `chunk_size`,
#: `_validate_convolve_over_sample_size`, `RectangularAdaptDensity`.
_IDENT_RE = re.compile(
    r"`([A-Za-z_][A-Za-z0-9_]*(?:_[A-Za-z0-9_]+)+"
    r"|[A-Z][a-z0-9]+(?:[A-Z][a-z0-9]+)+)`")
#: An identifier in this many records or more is vocabulary, not evidence.
_IDENT_COMMON_DF = 6
#: Ditto for stem tokens: a token like `jax` is everywhere and links nothing.
_TOKEN_COMMON_DF = 12
_W_SHIPPED = 7.0        # a record asserting the work is done — on its own
                        # enough to qualify
_W_IDENT = 2.0          # per shared rare identifier beyond the first
_SUSPECT_THRESHOLD = 7.0
_HIGH_THRESHOLD = 12.0
# The thresholds favour precision. Three shapes are deliberately out of this
# ranker's reach and must not be chased by lowering the bar:
#
#   * a prompt that states its own exit condition — PyAutoMind's
#     `Closes-when:` header key grades that;
#   * a prompt with NO completion record (its evidence sits inside a sibling
#     PROMPT), which nothing Mind-local can see;
#   * a fix that shipped upstream without a record. Only reading the target
#     repo finds that shape.
#
# Forcing them in (e.g. a loose `<work-type>/<target>/` series match) flags
# unshipped prompts off references to unrelated siblings — the mis-grade this
# tool must never make.


def _tokens(s: str) -> set:
    return {w for w in re.findall(r"[a-z0-9]+", s.lower())
            if len(w) > 2 and w not in _STOPWORDS}


def _idents(text: str) -> set:
    return set(_IDENT_RE.findall(text))


# --- literal quotes and named paths (legs 4 and 5) ------------------------------
#: Fence languages whose content is SOURCE, mapped to the file extension it
#: would live in. Deliberately narrow. A prompt quoting a traceback, a pytest
#: summary or a log excerpt writes it in a BARE fence or one tagged `text`, and
#: those lines are absent from every repo by construction — scoring them would
#: make leg 4 fire on every prompt that quotes its own evidence.
_FENCE_LANGS = {
    "python": ".py", "py": ".py",
    "bash": ".sh", "sh": ".sh", "shell": ".sh", "zsh": ".sh",
    "yaml": ".yaml", "yml": ".yaml",
    "toml": ".toml", "cfg": ".cfg", "ini": ".cfg",
}
#: A path a prompt names, e.g. `scripts/interferometer/jax_likelihood/mge.py`.
#: The left edge is a lookbehind, NOT `\b`: a word boundary cannot match before
#: a leading dot, so `\b` would truncate `.github/workflows/release.yml` to
#: `github/workflows/release.yml`, which resolves against no file.
_PATH_RE = re.compile(
    r"(?<![\w./-])((?:[\w.-]+/)*[\w.-]+\.(?:py|pyi|sh|yaml|yml|toml|cfg|txt|ipynb))\b")
#: `PyAutoFit#1473` / `some_workspace#266` — a tracking reference.
_ISSUE_RE = re.compile(r"\b([A-Za-z_][A-Za-z0-9_]*)#(\d{1,5})\b")
#: Mind-internal paths are cross-references between prompts and records, not
#: shared upstream artefacts. Two prompts both citing `draft/…` say nothing.
_MIND_DIRS = ("draft/", "active/", "complete/", "scripts/lifecycle.py")


def _looks_like_source(line: str) -> bool:
    """Is this fenced line plausibly a line OF a source file?

    Length and punctuation only — the discrimination that matters is the fence
    language above, and (for leg 4) that the prompt also names a file which
    actually exists upstream. This just drops fence padding and one-word lines.
    """
    s = line.strip()
    return 8 <= len(s) <= 200 and any(ch in s for ch in "=(){}[]\"':/,")


def _quoted_source_lines(text: str) -> dict:
    """`.ext` -> {literal line, …} for every source-tagged fence in a prompt."""
    out: dict = {}
    inside, ext = False, None
    for line in text.splitlines():
        m = re.match(r"^\s*```+\s*([A-Za-z0-9_+.-]*)\s*$", line)
        if m:
            inside, ext = (False, None) if inside else (
                True, _FENCE_LANGS.get(m.group(1).lower()))
            continue
        if inside and ext and _looks_like_source(line):
            out.setdefault(ext, set()).add(line.strip())
    return out


def _named_paths(text: str, mind_internal: bool = False) -> set:
    """Source paths a prompt names. Mind-internal paths dropped by default."""
    found = set(_PATH_RE.findall(text))
    if mind_internal:
        return found
    return {f for f in found if not any(f.startswith(d) for d in _MIND_DIRS)}


#: Files under `draft/` that describe a folder's prompts rather than being one.
_INDEX_NAMES = ("README.md", "index.md", "AGENTS.md")


def _indexed_together(mind: Path, a: str, b: str, base_a: str, base_b: str) -> bool:
    """Does an index in these prompts' common folder name them both?"""
    folder = a.rsplit("/", 1)[0]
    if folder != b.rsplit("/", 1)[0]:
        return False
    for name in _INDEX_NAMES:
        f = mind / folder / name
        try:
            text = f.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if base_a in text and base_b in text:
            return True
    return False


def _qualified_path(path: str) -> bool:
    """Is this path specific enough to be evidence that two prompts share work?

    A bare basename is not. `start_here.py` and `modeling.py` are workspace-wide
    conventions repeated across hundreds of example folders — a prompt naming
    one has said nothing about which work it is. Requiring a directory component
    is what separates `interferometer/jax_likelihood/mge.py` (one file in one
    repo) from `mge.py` (dozens). `X.py` and friends are prose placeholders.
    """
    return "/" in path and len(Path(path).stem) > 2


def _issue_refs(text: str) -> set:
    """`{'PyAutoFit#1473', …}`, repo name normalised so `#1473` alone is ignored."""
    return {f"{normalise_repo(repo)}#{num}" for repo, num in _ISSUE_RE.findall(text)}


# --- the upstream read (--repo) -------------------------------------------------
# Leg 3. Everything above this line is Mind-local: it cross-references `draft/`
# against `complete/` and `active/`, and so cannot see work whose evidence sits
# in a sibling PROMPT or whose fix shipped upstream with no record. Only
# reading the target repo can.
#
# THIS IS THE ONLY NETWORK ACCESS IN PyAutoBrain. Every other conductor and
# faculty is stdlib-only and offline, and the default `reconcile` path stays
# that way — `--repo` is strictly opt-in, and `test_default_path_is_offline`
# pins it. The upstream read goes through the `source_reader` seam so the
# hermetic tests never clone anything.
#
# What it must NEVER do is call a prompt shipped. Every identifier a prompt
# names can be on upstream main while the requested fix is not: presence of a
# name is not presence of the fix. So this leg contributes evidence and a
# `needs-review` band, never a verdict.
_W_UPSTREAM = 1.5       # per upstream identifier beyond the first. Deliberately
                        # below _W_SHIPPED (7.0): an upstream hit must never on
                        # its own carry a prompt into the top band.
_UPSTREAM_MIN_IDENTS = 2   # one shared name is a coincidence, not a signal

# --- leg 4: the absence signal --------------------------------------------------
# Leg 3 above tests PRESENCE — "the prompt names things that exist upstream" —
# which says nothing when the defect a prompt describes is an ABSENCE: work
# that shipped with no Mind-side trace, whose named files still exist. A
# backlog prompt quoting a source line that no longer exists in a file it names
# is close to a proof the work shipped.
#
# Three filters keep it from firing on every prompt that quotes its own
# evidence, and all three must hold:
#
#   1. the fence carries an explicit SOURCE language (_FENCE_LANGS). A quoted
#      traceback, pytest summary or log excerpt goes in a bare or `text` fence,
#      and those are absent from every repo by construction.
#   2. the prompt names a file that EXISTS upstream with that extension. Without
#      an anchor the question "absent from what?" has no answer.
#   3. the line is absent from the WHOLE tree, not just that file — otherwise a
#      refactor that moved a line reads as a shipped fix.
#
# Like leg 3 it feeds `upstream_score`, never `score`: a quoted line can vanish
# for reasons other than the prompt shipping (an unrelated refactor, a reworded
# quote), so it ranks for review and never retires.
_W_QUOTE_ABSENT = 4.0   # per absent quoted line. Above _W_UPSTREAM (1.5):
                        # absence is the stronger evidence, and the ordering
                        # inside `needs-review` should say so. Still below
                        # _W_SHIPPED (7.0), a Mind-local band this leg must
                        # never reach.

# --- leg 5: duplicate candidates ------------------------------------------------
# Every signal above scores a prompt against the completion ARCHIVE; this one
# scores the live prompts against EACH OTHER. Near-duplicate filings are a
# standing hazard of a backlog several independent sessions file into, and no
# other guard sees them: a draft is under no lifecycle invariant, and reconcile
# compares prompt text to RECORD text — a record covering one twin carries
# that twin's words.
#
# Shared upstream file paths are the load-bearing signal: two prompts naming the
# same source files are almost never independent work. Identifiers and issue
# references corroborate. Mutual reference is the precision filter — a phased
# parent and its child name each other, and that is a series, not a duplicate.
_W_DUP_PATH = 4.0       # per shared upstream source path
_W_DUP_IDENT = 1.0      # per shared rare identifier
_W_DUP_ISSUE = 2.0      # per shared tracking reference
_DUP_THRESHOLD = 8.0
#: An identifier this many live prompts or more name is backlog vocabulary.
_DUP_IDENT_COMMON = 4
#: Ditto for paths — and this one is load-bearing. `start_here.py`,
#: `modeling.py`, `simulator.py`, `no_run.yaml`, `smoke_tests.txt` are
#: workspace-wide filenames that dozens of unrelated prompts name; two prompts
#: sharing one share a convention, not a task.
_DUP_PATH_COMMON = 4


def _upstream_noise() -> set:
    """Identifiers whose presence upstream says nothing about a prompt.

      * **Python builtins** — `TypeError` is in many files of any repo.
      * **Repo names** — every repo names its siblings; that is vocabulary,
        not evidence.

    A name list, not an upstream file-spread threshold: spread does not
    separate noise from real signals (a widely used method name is evidence).
    """
    import builtins

    return set(dir(builtins)) | set(KNOWN_REPOS)


def _body_map_slugs() -> dict:
    """normalised target -> `owner/repo`, from the Mind's body map.

    repos.yaml is the single source of repo identity, and `normalise_repo`
    already folds `PyAutoArray`/`pyautoarray`/`autoarray` together — reuse both
    rather than adding a third mapping.
    """
    out = {}
    for name, spec in _body_map_specs().items():
        slug = spec.get("github", "")
        if slug:
            out[normalise_repo(name)] = slug
    return out


def _target_candidates(mind: Path, target: str) -> list:
    """Repos actually referenced by the prompts filed under `draft/**/<target>/`.

    Used only to make the refusal below useful: `--repo priors` should say which
    repos those six prompts are about, not just "no".
    """
    found = set()
    for wt in WORK_TYPES:
        folder = mind / "draft" / wt / target
        if not folder.is_dir():
            continue
        for f in folder.rglob("*.md"):
            text = f.read_text(encoding="utf-8", errors="replace")
            for m in re.findall(r"@([A-Za-z_][A-Za-z0-9_]*)", text):
                key = normalise_repo(m)
                if key in KNOWN_REPOS:
                    found.add(key)
    return sorted(found)


def resolve_repo(mind: Path, target: str) -> tuple:
    """`target` -> (`owner/repo`, ""), or ("", <error>) if it is not one repo.

    The second folder of a prompt path is a target *or domain*: `autoarray` is a
    repo, but `workspaces`, `health_fixes`, `priors` and `graphical_ep` are topic
    clusters spanning several, and among the LARGEST buckets in `draft/`.
    Guessing one repo for them would produce confident nonsense, so refuse
    instead and name the real candidates.
    """
    key = normalise_repo(target)
    slugs = _body_map_slugs()
    if key in slugs:
        return slugs[key], ""
    cands = _target_candidates(mind, target)
    if cands:
        hint = ("  the prompts filed under it reference: " + ", ".join(cands)
                + "\n  re-run --repo with one of those.")
    else:
        hint = ("  no @RepoName references found in the prompts filed under it"
                "\n  re-run --repo with a repo name from the body map.")
    return "", (f"--repo {target!r} is not a single repository in the body map "
                f"(PyAutoMind/repos.yaml).\n{hint}")


def _clone_upstream(slug: str, cache: Path) -> tuple:
    """Cached shallow clone of `slug`'s default branch -> (path, sha).

    Plain `--depth 1`, NOT a `--filter=blob:none` treeless clone: this leg
    greps the source, and a treeless clone refetches every blob on demand to
    answer that. GIT_LFS_SKIP_SMUDGE keeps an LFS-using repo from aborting at
    the smudge filter.
    """
    import subprocess

    dest = cache / slug.replace("/", "__")
    env = {**os.environ, "GIT_LFS_SKIP_SMUDGE": "1", "GIT_TERMINAL_PROMPT": "0"}

    def _git(*args, cwd=None):
        return subprocess.run(["git", *args], cwd=cwd, env=env,
                              capture_output=True, text=True, timeout=600)

    if (dest / ".git").is_dir():
        _git("fetch", "--depth", "1", "origin", cwd=dest)
        _git("reset", "--hard", "FETCH_HEAD", cwd=dest)
    else:
        dest.parent.mkdir(parents=True, exist_ok=True)
        r = _git("clone", "--depth", "1",
                 f"https://github.com/{slug}", str(dest))
        if r.returncode != 0:
            raise RuntimeError(f"clone of {slug} failed: {r.stderr.strip()}")
    sha = _git("rev-parse", "HEAD", cwd=dest).stdout.strip()
    return dest, sha


def _grep_source(root: Path, idents: set) -> dict:
    """ident -> ['<relpath>:<lineno>', …] over the source files under `root`.

    One pass over the tree scoring every identifier at once: the alternative,
    one grep per identifier per prompt, is O(prompts x idents) walks of the
    same checkout.
    """
    if not idents:
        return {}
    pat = re.compile(r"\b(" + "|".join(re.escape(i) for i in sorted(idents))
                     + r")\b")
    hits: dict = {}
    for f in root.rglob("*"):
        if not f.is_file() or ".git" in f.parts:
            continue
        if f.suffix not in (".py", ".pyi", ".sh", ".yaml", ".yml", ".cfg",
                            ".toml", ".rst", ".md", ".ipynb"):
            continue
        try:
            text = f.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if not pat.search(text):
            continue
        rel = f.relative_to(root)
        for n, line in enumerate(text.splitlines(), 1):
            for m in pat.finditer(line):
                hits.setdefault(m.group(1), [])
                if len(hits[m.group(1)]) < 3:      # 3 lines is enough to judge
                    hits[m.group(1)].append(f"{rel}:{n}")
    return hits


_QUOTE_SUFFIXES = (".py", ".pyi", ".sh", ".yaml", ".yml", ".toml", ".cfg")


def _check_quotes(root: Path, named: set, quoted: dict) -> dict:
    """Leg 4: which lines a prompt quotes are GONE from the files it names.

    `named` are path fragments the prompt mentions; `quoted` is
    `{'.ext': {line, …}}` from its source-tagged fences. Returns
    `{"files": [rel, …], "absent": [(line, rel), …]}` — `files` is the anchor
    (the named paths that actually exist upstream), `absent` the lines that
    occur in NONE of them and nowhere else in the tree either.

    A line found elsewhere in the tree is reported as neither: it moved, and a
    moved line is a refactor, not a shipped fix.
    """
    resolved: dict = {}
    for cand in sorted(named):
        if len(resolved) >= 12:            # a prompt naming more is a survey
            break
        for f in root.rglob("*"):
            if not f.is_file() or ".git" in f.parts:
                continue
            if f.as_posix().endswith("/" + cand) or f.name == cand:
                resolved[cand] = f
                break
    if not resolved:
        return {"files": [], "absent": []}

    # One read of each resolved file, plus one lazy pass over the tree only for
    # the lines that were not found in them.
    bodies = {}
    for cand, f in resolved.items():
        try:
            bodies[cand] = f.read_text(encoding="utf-8", errors="replace")
        except OSError:
            bodies[cand] = ""

    missing: dict = {}
    for ext, lines in quoted.items():
        anchors = {c: b for c, b in bodies.items()
                   if Path(c).suffix == ext}
        if not anchors:
            continue                        # nothing of that kind was named
        gone = {ln for ln in lines
                if not any(ln in b for b in anchors.values())}
        # THE ANCHOR MUST BE CORROBORATED. If not one of the lines this prompt
        # quotes for `ext` is present in the file(s) it names, the anchor is
        # unproven and absence means nothing: the lines may be PROPOSED code
        # that has never existed, or the prompt may be about another repo.
        # One quoted line still present proves the prompt is talking about this
        # file, in this checkout — and then a sibling line's absence is a change
        # that happened.
        if len(gone) == len(lines):
            continue
        for line in gone:
            missing[line] = sorted(anchors)[0]
    if missing:
        # Absent from the named file is not enough — the line may have moved.
        for f in root.rglob("*"):
            if not missing:
                break
            if (not f.is_file() or ".git" in f.parts
                    or f.suffix not in _QUOTE_SUFFIXES):
                continue
            try:
                text = f.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            for line in [ln for ln in missing if ln in text]:
                del missing[line]
    # Two named candidates can resolve to one file (`smoke_install.sh` and
    # `<repo>/.github/scripts/smoke_install.sh` are the same
    # anchor) — report the anchor once.
    return {"files": sorted({f.relative_to(root).as_posix()
                             for f in resolved.values()}),
            "absent": sorted(missing.items())}


class _UpstreamReader:
    """The `--repo` seam: identifier presence (leg 3) and quote absence (leg 4).

    Callable for leg 3; leg 4 hangs off `.quotes`, and `reconcile` probes for
    it with `getattr`, so a fake that is a plain lambda exercises leg 3 alone.
    """

    def __init__(self, root: Path, slug: str = ""):
        self._root = root
        self.slug = slug

    def __call__(self, idents: set) -> dict:
        return _grep_source(self._root, idents)

    def quotes(self, named: set, quoted: dict) -> dict:
        return _check_quotes(self._root, named, quoted)


def upstream_reader(mind: Path, target: str, cache: Path = None):
    """Build the `source_reader` seam for `reconcile(repo=…)`.

    Returns `(reader, sha, slug, err)`. `reader(idents) -> {ident: [file:line]}`.
    Kept separate from `reconcile` so the tests can inject a fake tree and stay
    hermetic — nothing under `tests/` ever clones.
    """
    slug, err = resolve_repo(mind, target)
    if err:
        return None, "", "", err
    cache = cache or Path(os.environ.get(
        "PYAUTO_BRAIN_CACHE", Path.home() / ".pyauto-brain" / "upstream"))
    try:
        root, sha = _clone_upstream(slug, cache)
    except Exception as exc:                      # network/git failure
        return None, "", slug, f"could not read {slug}: {exc}"
    return _UpstreamReader(root, slug), sha, slug, ""


def duplicate_candidates(mind: Path, records: list, prefix: str = "") -> list:
    """Leg 5: pairs of LIVE prompts that look like the same work filed twice.

    Offline and Mind-local. Scores every unordered pair on the artefacts both
    name — upstream source paths, rare identifiers, tracking references — and
    returns the pairs over `_DUP_THRESHOLD`, strongest first.

    Two filters carry the precision:

      * **Mutual reference disqualifies.** A phased parent and its child name
        each other, as do deliberate siblings; that is a series, and reconcile
        must not offer to merge one.
      * **Rare identifiers only.** An identifier `_DUP_IDENT_COMMON` or more
        live prompts share is backlog vocabulary, the same reasoning `ident_df`
        applies against the records.

    Advisory, like every other reconcile output: merging or retiring a prompt
    stays a human act.
    """
    import itertools

    texts: dict = {}
    for r in records:
        if prefix and not _prefix_match(r["path"], prefix):
            continue
        if r["path"].rsplit("/", 1)[-1] in _INDEX_NAMES:
            continue            # an index is not a filing; it describes them
        try:
            texts[r["path"]] = (mind / r["path"]).read_text(
                encoding="utf-8", errors="replace")
        except OSError:
            continue

    ident_pdf: dict = {}
    path_pdf: dict = {}
    feats: dict = {}
    for path, text in texts.items():
        idents = _idents(text)
        named = {f for f in _named_paths(text) if _qualified_path(f)}
        feats[path] = {
            "paths": named,
            "idents": idents,
            "issues": _issue_refs(text),
            "base": path.rsplit("/", 1)[-1],
            "text": text,
        }
        for i in idents:
            ident_pdf[i] = ident_pdf.get(i, 0) + 1
        for f in named:
            path_pdf[f] = path_pdf.get(f, 0) + 1

    out = []
    for a, b in itertools.combinations(sorted(feats), 2):
        fa, fb = feats[a], feats[b]
        # Mutual reference: these two prompts know about each other.
        if fa["base"] in fb["text"] or fb["base"] in fa["text"]:
            continue
        # A DECLARED series knows about itself without any member naming
        # another: prompts split out of one run by CAUSE share their failing
        # scripts, and the folder's own README.md names them all. That index IS
        # the declaration — the same reasoning leg 1 applies to a record that
        # resolves a folder of prompts as a group.
        if _indexed_together(mind, a, b, fa["base"], fb["base"]):
            continue
        shared_paths = sorted(f for f in fa["paths"] & fb["paths"]
                              if path_pdf.get(f, 0) <= _DUP_PATH_COMMON)
        shared_idents = sorted(i for i in fa["idents"] & fb["idents"]
                               if ident_pdf.get(i, 0) <= _DUP_IDENT_COMMON)
        shared_issues = sorted(fa["issues"] & fb["issues"])
        score = (_W_DUP_PATH * len(shared_paths)
                 + _W_DUP_IDENT * len(shared_idents)
                 + _W_DUP_ISSUE * len(shared_issues))
        if score < _DUP_THRESHOLD:
            continue
        shared = []
        if shared_paths:
            shared.append(("shared-paths", ", ".join(shared_paths[:5])))
        if shared_idents:
            shared.append(("shared-identifiers", ", ".join(shared_idents[:5])))
        if shared_issues:
            shared.append(("shared-issues", ", ".join(shared_issues[:5])))
        out.append({"paths": [a, b], "score": round(score, 2),
                    "shared": [{"kind": k, "evidence": e} for k, e in shared]})
    out.sort(key=lambda d: (-d["score"], d["paths"]))
    return out


def reconcile(mind: Path, prefix: str = "", source_reader=None,
              upstream_meta: dict = None) -> dict:
    """Rank backlog prompts that look already-shipped, for a human to retire.

    Mind-local signals per prompt: a completion-record line referencing its
    path (follow-up wording downgrades it), a duplicate basename in `active/`
    or the `complete/` archive, token overlap with a completed task's header /
    archive record, and a hand-set Status the formalise pass deliberately
    preserved. Never writes anything.

    `source_reader` is the optional upstream leg (`--repo`): a callable taking
    the identifiers a prompt names and returning `{ident: ['file:line', …]}`
    from the target repo's source. It ADDS evidence and can raise a prompt into
    the `needs-review` band; it never produces a shipped verdict, and it is
    never consulted unless the caller passes it. Default: offline.
    """
    c = census(mind)
    comp_dir = mind / "complete"
    comp_files = ([p for p in comp_dir.rglob("*.md")
                   if "archive" not in p.parts
                   and p.name not in ("AGENTS.md", "index.md")]
                  if comp_dir.is_dir() else [])
    comp_names = {p.name for p in comp_files}
    # reference lines + `## <slug>` topic headers live inside the dated records
    comp_lines: list = []
    comp_bodies: dict = {}
    for p in comp_files:
        body = p.read_text(encoding="utf-8", errors="replace")
        comp_bodies[p.name] = body
        comp_lines.extend(body.splitlines())

    # Document frequency over the records: how ORDINARY a token/identifier is.
    # Without this every prompt matches on `jax`, `test`, `workspace` and the
    # ranking is noise.
    token_df: dict = {}
    ident_df: dict = {}
    for name, body in comp_bodies.items():
        for w in _tokens(name.replace("-", " ").replace(".md", "")) | _tokens(body):
            token_df[w] = token_df.get(w, 0) + 1
        for i in _idents(body):
            ident_df[i] = ident_df.get(i, 0) + 1
    headers = [(ln[3:].strip(), _tokens(ln[3:].replace("-", " ")))
               for ln in comp_lines
               if ln.startswith("## ") and ln[3:].strip() != "Original prompt"]
    headers += [(f"complete/{p.relative_to(comp_dir)}",
                 _tokens(p.stem.replace("_", " "))) for p in comp_files]
    # Record STEMS specifically: a rare token appearing in several record stems
    # is a phased series, which is a far stronger claim than one in their prose.
    header_stems = [_tokens(p.stem.replace("-", " ")) for p in comp_files]
    n_records = max(len(comp_files), 1)
    active = mind / "active"
    issued_names = ({p.name for p in active.glob("*.md")}
                    if active.is_dir() else set())
    _noise = _upstream_noise() if source_reader is not None else set()

    suspects = []
    for r in c["records"]:
        if prefix and not _prefix_match(r["path"], prefix):
            continue
        path = r["path"]
        base = path.rsplit("/", 1)[-1]
        sans_wt = path.split("/", 1)[1] if "/" in path else path
        findings = []
        score = 0.0

        # 1. A record line that NAMES this prompt and CLAIMS it is done. A bare
        #    mention is not evidence.
        # A record may resolve a whole FOLDER of prompts at once ("the 4
        # `jax_substructure/` prompts shipped to `main`"). But
        # `<work-type>/<target>/` is also just a path prefix that every sibling
        # reference contains, so matching it bare would make a prompt "named"
        # by any mention of its neighbours. Require the line to be talking
        # about the folder's prompts as a group.
        series = f"{r['work_type']}/{r.get('target', '')}/"
        for ln in comp_lines:
            low = ln.lower()
            named = base in ln or sans_wt in ln
            if not named and series in ln and "prompt" in low:
                named = True
            if not named:
                continue
            if any(w in low for w in _FOLLOWUP_WORDS):
                findings.append(("referenced-followup", ln.strip()))
            elif any(w in low for w in _SHIPPED_WORDS):
                findings.append(("record-says-shipped", ln.strip()))
                score += _W_SHIPPED
            else:
                # Evidence, not score: a record merely NAMING a prompt is the
                # single biggest source of noise.
                findings.append(("referenced", ln.strip()))

        if base in issued_names:
            findings.append(("issued-duplicate", f"active/{base} already exists"))
            score += _W_SHIPPED
        if base in comp_names:
            findings.append(("complete-duplicate",
                             f"{base} already in the complete/ archive"))
            score += _W_SHIPPED

        # 2. Rare stem tokens, IDF-weighted, with a fan-out bonus. Raw Jaccard
        #    misses a phased series: the signal there is ONE very rare token
        #    appearing in several record stems, which a two-shared-tokens
        #    requirement scores exactly 0.
        sig = _tokens(base.replace("_", " ")) | _tokens(r["title"])
        tok_score, evidence, best_fan = 0.0, [], 0
        for w in sig:
            d = token_df.get(w, 0)
            if not (0 < d <= _TOKEN_COMMON_DF):
                continue
            fan = sum(1 for st in header_stems if w in st)
            if not fan:
                continue
            best_fan = max(best_fan, fan)
            tok_score += math.log(n_records / d) * (2.0 if fan >= 3 else 1.0)
            evidence.append(f"{w} ({d} records" +
                            (f", {fan} in the stem" if fan >= 3 else "") + ")")
        if tok_score:
            score += tok_score
            findings.append(("rare-topic-overlap",
                             "rare tokens shared with the records: "
                             + ", ".join(sorted(evidence))))

        # 3. Rare identifiers the prompt names, appearing in a record body —
        #    what a human grader actually reads.
        # census() deliberately does not carry the prompt body (it is serialised
        # into the dashboard JSON); read it here instead.
        try:
            prompt_text = (mind / path).read_text(encoding="utf-8", errors="replace")
        except OSError:
            prompt_text = ""
        pid = {i for i in _idents(prompt_text)
               if 0 < ident_df.get(i, 0) <= _IDENT_COMMON_DF}
        if pid:
            hits = {}
            for p, body in comp_bodies.items():
                shared = {i for i in pid if i in body}
                if len(shared) >= 2:
                    hits[p] = shared
            if hits:
                top = max(hits, key=lambda p: len(hits[p]))
                n = len(hits[top])
                score += _W_IDENT * (n - 1)   # 2 shared is weak, 7 is decisive
                findings.append(("shared-identifiers",
                                 f"record '{top}' names {n} of this prompt's "
                                 f"identifiers: {', '.join(sorted(hits[top])[:5])}"))

        # 4. The upstream leg (--repo): identifiers this prompt names that are
        #    ALREADY PRESENT in the target repo's source. This is the only leg
        #    that can see a prompt with no Mind-side trace at all.
        #
        #    It deliberately does NOT add to `score` (presence of a name is
        #    not presence of the fix): upstream evidence gets its own weaker
        #    band and ordering key, and can never inflate a Mind-local verdict.
        upstream_score = 0.0
        if source_reader is not None:
            all_ids = {i for i in _idents(prompt_text)
                       if normalise_repo(i) not in _noise and i not in _noise}
            up = source_reader(all_ids) if all_ids else {}
            if len(up) >= _UPSTREAM_MIN_IDENTS:
                upstream_score = _W_UPSTREAM * (len(up) - 1)
                shown = sorted(up)[:5]
                findings.append((
                    "upstream-identifier-present",
                    f"{len(up)} of this prompt's identifiers already exist "
                    f"upstream: " + "; ".join(
                        f"{i} ({up[i][0]})" for i in shown)))

            # 4b. The absence signal: lines this prompt QUOTES that are gone
            #     from a file it names. The only leg that fires on a prompt
            #     which shipped leaving no Mind-side trace AND whose named
            #     files still exist — the shape leg 3 is blind to.
            quotes = getattr(source_reader, "quotes", None)
            if quotes is not None:
                named = _named_paths(prompt_text)
                quoted = _quoted_source_lines(prompt_text)
                # A prompt that never mentions the repo being read is not about
                # it, and its quotes are absent from it by construction.
                slug = getattr(source_reader, "slug", "")
                about = (not slug) or normalise_repo(slug.rsplit("/", 1)[-1]) in {
                    normalise_repo(x) for x in re.findall(
                        r"[@`/\s]([A-Za-z_][A-Za-z0-9_]*)", prompt_text)}
                q = (quotes(named, quoted)
                     if (named and quoted and about) else {})
                absent = q.get("absent") or []
                if absent:
                    upstream_score += _W_QUOTE_ABSENT * len(absent)
                    findings.append((
                        "upstream-quote-absent",
                        f"{len(absent)} line(s) this prompt quotes are gone "
                        f"from the file(s) it names ("
                        + ", ".join(q["files"][:3]) + "): "
                        + "; ".join(repr(ln) for ln, _ in absent[:3])))

        # `Status:` alone is not evidence — it fires on every hand-set draft. Kept
        # as context on prompts something else already flagged, never as a reason.
        if (score > 0 or upstream_score > 0) and r["status"] not in ("-", "formalised"):
            findings.append(("stale-status",
                             f"Status: {r['status']} — hand-set; verify against "
                             "shipped state"))

        if score >= _SUSPECT_THRESHOLD or upstream_score > 0:
            if score >= _HIGH_THRESHOLD:
                conf = "high"
            elif score >= _SUSPECT_THRESHOLD:
                conf = "medium"
            else:
                # Upstream evidence only — the prompt has no Mind-side signal.
                # This is the band leg 3 exists to produce.
                conf = "needs-review"
            suspects.append({
                "path": path, "title": r["title"], "confidence": conf,
                "upstream_score": round(upstream_score, 2),
                "overlap_score": round(score, 2),
                "findings": [{"kind": k, "evidence": e} for k, e in findings],
            })

    # `needs-review` sorts BELOW the Mind-local bands: an upstream name-match is
    # weaker evidence than a record saying the work shipped, and the ordering
    # should say so.
    order = {"high": 0, "medium": 1, "low": 2, "needs-review": 3}
    suspects.sort(key=lambda s: (order[s["confidence"]], -s["overlap_score"],
                                 -s.get("upstream_score", 0.0), s["path"]))
    return {"generated": _dt.date.today().isoformat(), "scanned": c["total"],
            "upstream": upstream_meta or {}, "suspects": suspects,
            "duplicates": duplicate_candidates(mind, c["records"], prefix)}


def emit_reconcile(res: dict):
    print(f"== Intake reconcile: {len(res['suspects'])} suspect(s) of "
          f"{res['scanned']} scanned ==")
    up = res.get("upstream") or {}
    if up:
        # The sha is what makes a verdict re-checkable: "these names were on
        # main at THIS commit" is a claim someone can go and re-run.
        print(f"   upstream: {up['slug']} @ {up['sha'][:12]} "
              f"(read {up['when']})")
    if not res["suspects"]:
        print("  backlog reconciles clean against the complete/ records "
              "and active/.")
    # Column width follows the widest band actually present, so the default
    # (Mind-local) run keeps a stable layout — only a run that emits
    # `needs-review` widens.
    width = max((len(s["confidence"]) for s in res["suspects"]), default=6)
    width = max(width, 6)
    for s in res["suspects"]:
        print(f"[{s['confidence']:>{width}}] {s['path']}")
        for f in s["findings"]:
            ev = f["evidence"]
            if len(ev) > 160:
                ev = ev[:157] + "…"
            print(f"{' ' * (width + 3)}{f['kind']}: {ev}")
    dups = res.get("duplicates") or []
    if dups:
        print(f"\n== Duplicate candidates: {len(dups)} pair(s) ==")
        print("  Live prompts naming the same artefacts, neither referencing "
              "the other.")
        for d in dups:
            print(f"[{d['score']:>6}] {d['paths'][0]}")
            print(f"{' ' * 9}{d['paths'][1]}")
            for s in d["shared"]:
                ev = s["evidence"]
                if len(ev) > 160:
                    ev = ev[:157] + "\u2026"
                print(f"{' ' * 9}{s['kind']}: {ev}")
    print("\nRetiring a prompt stays human: verify against the target repo's "
          "git log / merged\nPRs, then retire it to the complete/ archive by hand.")
    if dups:
        print("A duplicate candidate is a PAIR to read together, not a verdict: "
              "two prompts can\nshare files and still be different work. Merge "
              "or retire by hand.")
    if up:
        print("`needs-review` means the prompt NAMES things that exist upstream "
              "— NOT that it\nshipped. A fix can land next to the name without "
              "being the fix the prompt asks for;\nread the cited lines before "
              "retiring anything.")


# --- ideas.md scanning --------------------------------------------------------
def scan_ideas(mind: Path):
    """Yield (bullet_text, context_header) for substantive ideas.md lines."""
    f = mind / "ideas.md"
    if not f.is_file():
        return []
    out, ctx = [], ""
    for raw in f.read_text(encoding="utf-8", errors="replace").splitlines():
        s = raw.strip()
        if not s or set(s) <= set("-# "):
            continue
        if s.endswith(":") and not s.startswith("-"):
            ctx = s.rstrip(":")
            continue
        text = s.lstrip("-*").strip()
        if text.startswith("[formalised"):   # already reconciled — skip
            continue
        if len(text) < 4:
            continue
        out.append((text, ctx))
    return out


def mark_ideas(mind: Path, formalised: dict):
    """Conservatively annotate formalised ideas.md bullets in place.

    Rewrites each formalised bullet line as `- [formalised -> <path>] <text>` —
    it never deletes the original text, so nothing is lost until a human (or a
    later, trusted pass) prunes it.
    """
    f = mind / "ideas.md"
    if not f.is_file():
        return
    lines = f.read_text(encoding="utf-8", errors="replace").splitlines()
    out = []
    for raw in lines:
        content = raw.strip().lstrip("-*").strip()
        if content in formalised and not content.startswith("[formalised"):
            indent = raw[:len(raw) - len(raw.lstrip())]
            out.append(f"{indent}- [formalised -> {formalised[content]}] {content}")
        else:
            out.append(raw)
    f.write_text("\n".join(out) + "\n", encoding="utf-8")


# --- emit ---------------------------------------------------------------------
def emit_human(d: dict):
    print("== IntakeDecision ==")
    print(f"Source:               {d['source']}")
    print(f"Title:                {d['title']}")
    wt_mark = ("declared" if d.get("work_type_source") == "declared"
               else f"confidence: {d['classification_confidence']}")
    print(f"Work-type:            {d['work_type']}  ({wt_mark})")
    t_mark = " (declared)" if d.get("target_source") == "declared" else ""
    r_mark = " (declared)" if d.get("repos_source") == "declared" else ""
    print(f"Target:               {d['target_display']}{t_mark}")
    print(f"Repos resolved:       {', '.join(d['repos_affected']) or '(none)'}{r_mark}")
    if d.get("difficulty_source") == "declared":
        print(f"Difficulty:           {d['difficulty']} (declared; heuristic derived "
              f"{d['difficulty_derived']}, score {d['difficulty_score']})")
    else:
        print(f"Difficulty:           {d['difficulty']} (score {d['difficulty_score']})")
    for field in ("autonomy", "priority"):
        mark = " (declared)" if d.get(f"{field}_source") == "declared" else ""
        print(f"{field.capitalize() + ':':<22}{d[field]}{mark}")
    print(f"Workflow:             {d['workflow']}")
    print(f"Proposed path:        {d['proposed_path']}")
    print("Header to be written:")
    for ln in d["header"].splitlines():
        print(f"  {ln}")
    print("Risks / notes:")
    for r in d["risks"]:
        print(f"  - {r}")
    print(f"Next action:          {d['next_action']}")
    if d.get("lane_refusal"):
        print(f"Lane:                 {d['lane_refusal']}")
    if d.get("slice_offer"):
        print(f"Offer:                {d['slice_offer']}")


#: `classify --apply` / `ideas --apply` refused a draft with no lane.
RC_LANE_REQUIRED = 6


def main(argv=None):
    ap = argparse.ArgumentParser(prog="intake", add_help=True)
    ap.add_argument("--mind", required=True)
    ap.add_argument("--json", action="store_true", dest="as_json")
    ap.add_argument("--apply", action="store_true",
                    help="write the formal prompt file(s); default is dry-run")
    sub = ap.add_subparsers(dest="cmd", required=True)

    cl = sub.add_parser("classify", help="classify raw text or a file")
    cl.add_argument("text", nargs="*", help="raw idea text")
    cl.add_argument("--file", default="", help="read raw text from a file")
    cl.add_argument("--themes", default="",
                    help="comma-separated Themes: keywords, primary first "
                         "(vocabulary: PyAutoMind/themes.md)")
    lane_help = ("declare where the work can run; required when the text has "
                 "no `Lane:` header and names no resource")
    cl.add_argument("--lane", default="", choices=("",) + LANE_VALUES, help=lane_help)

    idp = sub.add_parser("ideas", help="scan ideas.md and propose one prompt per bullet")
    idp.add_argument("--lane", default="", choices=("",) + LANE_VALUES,
                     help=lane_help + "; applies to every bullet without one")

    sub.add_parser("census", help="inventory all filed prompts (always read-only)")

    db = sub.add_parser("dashboard", help="render the census as the Mind task "
                                          "page; --apply writes dashboard.md "
                                          "+ its one-tap-copy dashboard.html "
                                          "+ the state.json cockpit feed")
    db.add_argument("--check", action="store_true",
                    help="exit 1 if the committed dashboard.md / .html / "
                         "state.json have drifted from what this run renders "
                         "(the generation date and the feed's `updated` are "
                         "ignored, so a re-render on an unchanged Mind is not "
                         "drift)")

    fm = sub.add_parser("formalise", help="retroactively header the backlog "
                                          "prompts census flags; --apply writes")
    fm.add_argument("prefix", nargs="?", default="",
                    help="only formalise prompts under this path prefix "
                         "(e.g. bug/)")

    rc = sub.add_parser("reconcile", help="rank backlog prompts that look "
                                          "already-shipped (always read-only)")
    rc.add_argument("prefix", nargs="?", default="",
                    help="only reconcile prompts under this path prefix")
    rc.add_argument("--repo", default="",
                    help="ALSO read this target repo's source for identifiers "
                         "the prompts name (the only leg that sees prompts with "
                         "no Mind-side trace). Opt-in: the default path makes no "
                         "network access. Ranks for review; never says shipped.")

    rc.add_argument("--strong", action="store_true",
                    help="ALSO run the close-out guard's strong-evidence legs "
                         "(see `looks-shipped`) and list them first, graded "
                         "`looks-shipped` above every vocabulary band")
    rc.add_argument("--root", default="",
                    help="with --strong: the directory holding the organism "
                         "checkouts as siblings (default: the Mind's parent)")
    rc.add_argument("--pr-cache", default="",
                    help="with --strong: a JSON list of merged PRs "
                         "({repo, number, merged_at, title, body}) to read")

    ls = sub.add_parser("looks-shipped",
                        help="the close-out guard: flag open drafts with "
                             "STRONG evidence they already shipped (witness "
                             "test now defined, a commit naming the draft, a "
                             "complete/ record duplicating it); --apply writes "
                             "looks_shipped.json — never anything under draft/")
    ls.add_argument("prefix", nargs="?", default="",
                    help="only scan drafts under this path prefix")
    ls.add_argument("--root", default="",
                    help="the directory holding the organism checkouts as "
                         "siblings (default: the Mind's parent); absent "
                         "checkouts are skipped")
    ls.add_argument("--pr-cache", default="",
                    help="a JSON list of merged PRs ({repo, number, merged_at, "
                         "title, body}); optional, offline")

    a = ap.parse_args(argv)
    mind = Path(a.mind)

    if a.cmd == "looks-shipped":
        root = Path(a.root) if a.root else mind.resolve().parent
        res = _shipped.detect(mind, root, prefix=a.prefix,
                              pr_cache=Path(a.pr_cache) if a.pr_cache else None)
        written = _shipped.write(mind, res) if a.apply else None
        if a.as_json:
            print(json.dumps({**res, "written": written}, indent=2))
        else:
            _shipped.emit(res, written)
        return 0

    if a.cmd == "formalise":
        res = formalise(mind, prefix=a.prefix, apply=a.apply)
        print(json.dumps(res, indent=2)) if a.as_json else emit_formalise(res)
        return 0

    if a.cmd == "reconcile":
        if a.apply:
            print("intake reconcile is read-only — retiring prompts stays "
                  "human (--apply ignored).", file=sys.stderr)
        reader, meta = None, None
        if a.repo:
            reader, sha, slug, err = upstream_reader(mind, a.repo)
            if err:
                print(f"intake reconcile: {err}", file=sys.stderr)
                return 5
            meta = {"slug": slug, "sha": sha,
                    "when": _dt.date.today().isoformat()}
        res = reconcile(mind, prefix=a.prefix, source_reader=reader,
                        upstream_meta=meta)
        if a.strong:
            root = Path(a.root) if a.root else mind.resolve().parent
            strong = _shipped.detect(
                mind, root, prefix=a.prefix,
                pr_cache=Path(a.pr_cache) if a.pr_cache else None)
            res["looks_shipped"] = strong
            # A strong flag outranks every vocabulary band for the same prompt.
            flagged = {f["path"] for f in strong["flags"]}
            res["suspects"] = [s for s in res["suspects"]
                               if s["path"] not in flagged]
        if a.as_json:
            print(json.dumps(res, indent=2))
        else:
            if a.strong:
                _shipped.emit(res["looks_shipped"])
                print()
            emit_reconcile(res)
        return 0

    if a.cmd == "census":
        c = census(mind)
        print(json.dumps(c, indent=2)) if a.as_json else emit_census(c)
        return 0

    if a.cmd == "dashboard":
        c = census(mind)
        # Two renderings of one census: the markdown page GitHub renders in
        # the repo, and its one-tap-copy HTML twin GitHub Pages serves.
        # The third is the organ-cockpit feed (state.json, board/_state.py).
        pages = {"dashboard.md": render_dashboard(c),
                 "dashboard.html": render_dashboard_html(c),
                 "state.json": render_state(c)}
        if a.check:
            stale = []
            for name, want in pages.items():
                target = mind / name
                on_disk = (target.read_text(encoding="utf-8")
                           if target.is_file() else "")
                if _page_body(name, on_disk) != _page_body(name, want):
                    stale.append(name)
            if not stale:
                print("dashboard.md + dashboard.html + state.json are current")
                return 0
            print(f"{' + '.join(stale)} stale — regenerate with "
                  "`pyauto-brain intake dashboard --apply`", file=sys.stderr)
            return 1
        written = None
        if a.apply:
            for name, want in pages.items():
                (mind / name).write_text(want, encoding="utf-8")
            written = " + ".join(pages)
        if a.as_json:
            summary = {k: v for k, v in c.items() if k != "records"}
            print(json.dumps({"census": summary, "page": pages["dashboard.md"],
                              "html": pages["dashboard.html"],
                              "state": json.loads(pages["state.json"]),
                              "written": written}, indent=2))
        elif written:
            print(f"Wrote: {written} ({c['total']} prompts, "
                  f"{len(c['hygiene'])} hygiene flag(s))")
        else:
            print(pages["dashboard.md"], end="")
        return 0

    if a.cmd == "classify":
        if a.file:
            src_path = Path(a.file)
            if not src_path.is_file():
                print(f"intake: file not found: {src_path}", file=sys.stderr)
                return 4
            text = src_path.read_text(encoding="utf-8", errors="replace")
            source = f"file:{a.file}"
        elif a.text:
            text = " ".join(a.text)
            source = "user-intake"
        else:
            text = sys.stdin.read()
            source = "stdin"
        if not text.strip():
            print("intake: no input text to classify.", file=sys.stderr)
            return 4
        decision = analyse(text, source, [t for t in (
            getattr(a, "themes", "") or "").split(",") if t.strip()],
            lane=a.lane or None)
        if a.apply and not decision["lane"]:
            print(f"intake: {decision['lane_refusal']}", file=sys.stderr)
            return RC_LANE_REQUIRED
        if a.apply:
            written = write_prompt(mind, decision, text, source)
            decision["written"] = written
            decision["slice_offer"] = slice_offer(written,
                                                  decision["unattended"])
        if a.as_json:
            print(json.dumps(decision, indent=2))
        else:
            emit_human(decision)
            if a.apply:
                print(f"\nWrote: {decision['written']}")
        return 0

    if a.cmd == "ideas":
        bullets = scan_ideas(mind)
        if not bullets:
            print("intake: no un-formalised ideas found in ideas.md.", file=sys.stderr)
            return 4
        results = []
        formalised = {}
        refused: list[str] = []
        for text, ctx in bullets:
            ctx_text = f"{ctx}: {text}" if ctx else text
            d = analyse(ctx_text, f"ideas.md ({ctx or 'top'})", lane=a.lane or None)
            if a.apply and not d["lane"]:
                refused.append(d["title"])
            elif a.apply:
                d["written"] = write_prompt(mind, d, ctx_text, d["source"])
                d["slice_offer"] = slice_offer(d["written"], d["unattended"])
                formalised[text] = d["written"]
            results.append(d)
        if a.apply and formalised:
            mark_ideas(mind, formalised)
        if a.as_json:
            print(json.dumps(results, indent=2))
        else:
            print(f"== Intake: {len(results)} idea(s) from ideas.md ==")
            for d in results:
                mark = (f" -> WROTE {d['written']}" if d.get("written")
                        else " -> REFUSED (no Lane)" if a.apply else "")
                print(f"  [{d['work_type']}/{d['target']}, {d['difficulty']}, "
                      f"conf {d['classification_confidence']}] {d['title']}"
                      f"  =>  {d['proposed_path']}{mark}")
                if d.get("slice_offer"):
                    print(f"      offer: {d['slice_offer']}")
            if not a.apply:
                print("\n(dry-run — re-run `intake ideas --apply` to write these + "
                      "mark the bullets in ideas.md)")
        if refused:
            print(f"intake: {len(refused)} idea(s) not filed — {LANE_REFUSAL}",
                  file=sys.stderr)
            for t in refused:
                print(f"  - {t}", file=sys.stderr)
            return RC_LANE_REQUIRED
        return 0

    return 5


if __name__ == "__main__":
    sys.exit(main())
