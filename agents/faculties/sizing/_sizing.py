#!/usr/bin/env python3
"""agents/faculties/sizing/_sizing.py — the shared sizing substrate.

The **sizing faculty** is a read-only opinion sink (it never writes, never
dispatches): given a PyAutoMind prompt, it parses its structure and estimates how
hard the work is. Both conductors that reason over Mind intent consult it:

  - the **Feature Agent** (`agents/conductors/feature/`) sizes a task at
    *selection / planning* time;
  - the **Intake Agent** (`agents/conductors/intake/`) sizes a task at
    *conception* time and persists the estimate into the prompt's `Difficulty:`
    header, so the number you see up front is the same one the Feature Agent
    acts on later.

`estimate_difficulty` is the heuristic; `effective_difficulty` is the PRECEDENCE
RULE over it — a difficulty the author DECLARED wins, with the derived level
returned alongside so a disagreement stays visible. The rule lives here, not in
the conductors, so no conductor can reconcile it differently. `declared_header`
reads the keys a filed prompt declares; `declared_inline` reads the same keys out
of unheadered conception prose. Neither reads a code fence — a prompt QUOTING a
header is documenting it, not declaring it.

One definition of the heuristic, imported by both conductors: a value Intake
persists that the Feature Agent recomputed with a divergent copy would be a
drift bug. This module therefore also owns the shared prompt-parsing primitives
and the PyAutoMind taxonomy/vocabulary both agents key off (mirrors
PyAutoMind/ROUTING.md).

Dependency-free (stdlib only); never writes anything.

`too-large` is a routing signal, not a difficulty grade: such prompts go to a
decomposition pass, never straight to dispatch (intake AGENTS.md).
"""
from __future__ import annotations

import argparse
import os
import re
from pathlib import Path

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from _pyauto_root import pyauto_root
from _repo_paths import repo_path  # noqa: E402

# --- the PyAutoMind taxonomy (mirrors PyAutoMind/ROUTING.md) -----------------
# work-type folder -> the kind of work it holds.
WORK_TYPES = {
    "feature": "new user-facing or scientific capability",
    "bug": "incorrect behaviour, crash or regression",
    "refactor": "internal restructuring, no behaviour change",
    "docs": "documentation, tutorials, notebooks, examples",
    "test": "test coverage, smoke tests, validation",
    "release": "packaging, versions, deployment, readiness",
    "maintenance": "dependency updates, hygiene, small tech debt",
    "research": "exploratory scientific/algorithmic investigation",
    "human_review": "shipped work a human must read and sign off",
    "triage": "classification still unclear",
}

# `human_review` is the one work-type nothing may INFER. Every other type is a
# guess a classifier is allowed to make from prose; this one says "a human has
# decided this shipped work needs their eyes", which is a judgement no keyword
# carries. It is therefore reachable only through an explicit `Type:`
# declaration (see `MANUAL_ONLY_WORK_TYPES` below and the intake classifier),
# and a task never acquires it by default — review is opt-in, not a stage.
HUMAN_REVIEW = "human_review"

# Work-types a classifier must never select on its own; only a declaration wins
# them. Kept beside the vocabulary so every conductor reads the same rule.
MANUAL_ONLY_WORK_TYPES = frozenset({HUMAN_REVIEW})


def norm_work_type(value: str) -> str:
    """"Human Review" / "human-review" -> the canonical folder key.

    Work-type folders are single lowercase tokens, so the only normalisation a
    multi-word type needs is separator collapsing — but it needs it in both
    readers (`Type: human review` in a header, "type: human-review" in prose)
    and in the folder name, so it is defined once here.
    """
    return re.sub(r"[\s-]+", "_", value.strip().lower())

# --- policy + body-map loaders ------------------------------------------------
# Vocabulary lives in PyAutoBrain/config/policy.yaml (a declared config
# surface an adopting fork replaces); repo IDENTITY derives from the body map
# (PyAutoMind/repos.yaml) at runtime. Both loads are strict — these tables
# are load-bearing for routing, so a missing file is a setup bug that must
# fail loudly, never silently degrade.

BRAIN_HOME = Path(__file__).resolve().parents[3]
POLICY_PATH = BRAIN_HOME / "config" / "policy.yaml"


def _named_mind() -> str:
    """The Mind this command was given: its `--mind`, else `PYAUTO_MIND`.

    `--mind` means a PyAutoMind checkout in every command that takes it. It is
    read here because the tables below are built when this module is imported,
    before any command has parsed its arguments."""
    early = argparse.ArgumentParser(add_help=False)
    early.add_argument("--mind", nargs="?", default="")   # the command reports a missing value
    return early.parse_known_args(sys.argv[1:])[0].mind or os.environ.get("PYAUTO_MIND", "")


def _body_map_path() -> Path:
    """`repos.yaml` of the named Mind, else the workspace's.

    A named Mind without one (a partial fixture) uses the workspace's. The
    workspace is not searched for a Mind when one is named: it may hold none,
    or several."""
    named = _named_mind()
    if named and (Path(named) / "repos.yaml").is_file():
        return Path(named).absolute() / "repos.yaml"
    return repo_path(pyauto_root(), "PyAutoMind") / "repos.yaml"


def _or_exit(read):
    """`read()`; when this file is the command, one line and exit 4 if there is
    no Mind, or two. An importing command prints its own."""
    try:
        return read()
    except (OSError, ValueError) as exc:
        if __name__ != "__main__":
            raise
        print(f"sizing: {exc}", file=sys.stderr)
        sys.exit(4)


BODY_MAP_PATH = _or_exit(_body_map_path)

_POLICY_CACHE: dict = {}


def policy() -> dict:
    if not _POLICY_CACHE:
        import yaml

        _POLICY_CACHE.update(yaml.safe_load(POLICY_PATH.read_text()))
    return _POLICY_CACHE


_BODY_MAP_CACHE: dict = {}


def _body_map_specs() -> dict:
    """repo name -> its full body-map spec (the single source of repo identity).

    Cached: every call site below reads it, and it is a file the process never
    writes.
    """
    if not _BODY_MAP_CACHE:
        import yaml

        if not BODY_MAP_PATH.is_file():
            raise FileNotFoundError(f"no PyAutoMind body map at {BODY_MAP_PATH} "
                                    "(set PYAUTO_MIND to a PyAutoMind checkout)")
        _BODY_MAP_CACHE.update(yaml.safe_load(BODY_MAP_PATH.read_text())["repos"])
    return _BODY_MAP_CACHE


_or_exit(_body_map_specs)   # the tables below read it at import


def _body_map_categories() -> dict:
    """repo name -> category, from the body map (the single source of repo
    identity)."""
    return {name: spec["category"] for name, spec in _body_map_specs().items()}


# --- the canonical-key rule ---------------------------------------------------
# One repo, one key. A prompt may spell a repo three ways — `@PyAutoFit`,
# `@autofit`, `PyAutoFit/` — and every one of them has to reach the SAME key, or
# whichever spelling the author happened to type silently decides whether the
# policy maps (test_witness, target_default_wiki, ...) resolve.
#
# THE RULE: the canonical key is the package the repo SHIPS where it ships one,
# and the repo name where it does not — which is what prompts actually write. A
# library is named by its import (`@autofit`); an organ ships no package, so the
# only name it has is the repo's (`@PyAutoBrain`).
#
# The authority for "does it ship a package" is the body map's `package:` field.


def _hand_aliases() -> dict:
    """The alias rows a body map cannot derive.

    Two kinds only: the short forms prompts use for the libraries (`aa`, `af`),
    and the pre-rename spellings that keep archived Mind prompts routing to the
    repo they now name. Neither is inferable from a body map that records only
    what the organism is called TODAY.
    """
    return policy()["repo_aliases"]


def canonical_key(name: str, spec: dict | None = None) -> str:
    """The one key every spelling of body-map repo `name` must reach."""
    if spec is None:
        spec = _body_map_specs().get(name, {})
    package = spec.get("package")
    if package:
        return package.lower()
    # Fallback for a body map without `package:` (an adopting fork, or a
    # sibling Mind checkout pinned to an older `main`): the hand table still
    # carries the library rows, so the answer is the same one `package:` gives.
    low = name.lower()
    return _hand_aliases().get(low, low)


def spellings_of(name: str, spec: dict | None = None) -> set:
    """Every form of `name` that `_target_sets` registers as a known target.

    The repo name, the `PyAuto`-stripped bare form, and the package it ships.
    These are the spellings a guard must prove all reach one key; they are NOT
    every string that could mention the repo (an org-qualified path like
    `@<org>/<repo>` is handled by `normalise_repo`'s truncation).
    """
    if spec is None:
        spec = _body_map_specs().get(name, {})
    low = name.lower()
    out = {low}
    if low.startswith("pyauto"):
        out.add(low[2:])
    if spec.get("package"):
        out.add(spec["package"].lower())
    return out


def unreachable_repos() -> dict:
    """Body-map repos an @-mention can never name -> why.

    ``normalise_repo`` truncates at the first ``.`` or ``/`` (so `@aa.decorators`
    and an org-qualified `@<org>/<repo>` path both resolve to their head token).
    A repo whose NAME contains one of those separators therefore cannot survive
    normalisation, and registering it as a known target would be a lie. Aliasing
    the truncated head instead would be worse — where the head happens to be the
    ORG's own name, every org-qualified mention would resolve to that one repo.

    Derived from the names themselves, not a hand-kept exclusion list.
    """
    return {
        name: "name contains a '.' or '/', which normalise_repo truncates — "
              "no @-mention can reach it"
        for name in _body_map_specs()
        if re.split(r"[./]", name, maxsplit=1)[0] != name
    }


def _derived_aliases() -> dict:
    """Every registered spelling of every body-map repo -> its canonical key.

    This is the half of ``repo_aliases`` that must NOT be typed by hand: the
    known-target set is derived from the body map, and a hand-kept alias table
    drifts from it silently, surfacing only as a wrong-but-plausible conductor
    message. Deriving the join means a repo added to the body map arrives with
    its spellings already joined.
    """
    grouping = policy()["sizing_categories"]
    registered = {cat for kinds in grouping.values() for cat in kinds}
    unreachable = unreachable_repos()
    out = {}
    for name, spec in _body_map_specs().items():
        if spec["category"] not in registered or name in unreachable:
            continue
        canonical = canonical_key(name, spec)
        for spelling in spellings_of(name, spec):
            out[spelling] = canonical
    return out


def _repo_aliases() -> dict:
    """The effective alias table: derived join + the rows only a human can know.

    A hand row that CONTRADICTS the derivation is drift, so it raises here
    rather than quietly winning. A hand row the derivation does not cover (a
    short form, a rename) passes through untouched.
    """
    derived = _derived_aliases()
    hand = _hand_aliases()
    conflicts = {
        alias: (derived[alias], hand[alias])
        for alias in hand
        if alias in derived and hand[alias] != derived[alias]
    }
    if conflicts:
        raise ValueError(
            "config/policy.yaml repo_aliases contradicts the body map "
            "(alias -> (derived, hand)): "
            f"{conflicts}. The body map's `package:` field is the authority for "
            "a repo's canonical key; fix the hand row or the package name."
        )
    return {**derived, **hand}


def _target_sets() -> tuple[set, set, set]:
    specs = _body_map_specs()
    pol = policy()
    grouping = pol["sizing_categories"]
    unreachable = unreachable_repos()

    def names_for(kind):
        wanted = set(grouping[kind])
        out = set()
        for name, spec in specs.items():
            # An unreachable repo is deliberately NOT registered: a known target
            # nothing can resolve to is the same silent lie as a split spelling.
            if spec["category"] in wanted and name not in unreachable:
                out |= spellings_of(name, spec)
                out.add(canonical_key(name, spec))
        return out

    libraries = names_for("library")
    workspaces = names_for("workspace") | set(pol["extra_workspace_targets"])
    organism = names_for("organism") | set(pol["extra_organism_targets"])
    return libraries, workspaces, organism


# Normalise an @-mention or folder name to a canonical key. Built before the
# target sets because `canonical_key`'s pre-`package:` fallback reads the hand
# table, and the sets register the canonical key it returns.
REPO_ALIASES = _repo_aliases()

# Targets that are source *libraries* (work classifies as library vs workspace),
# workspaces/tutorials/example repos, and the organism's own organs — all
# derived from the body map's categories per the policy's grouping.
LIBRARY_REPOS, WORKSPACE_REPOS, ORGANISM_REPOS = _target_sets()

# --- PyAutoMemory sub-wiki routing (shared science vocabulary) ----------------
# Map keywords -> the PyAutoMemory sub-wiki that holds relevant context. This is
# also the canonical *science vocabulary* difficulty scoring keys off (see
# SCIENCE_KEYWORDS), so it lives here in the shared substrate rather than being
# duplicated. Source of truth for the sub-wiki list: PyAutoMemory/index.md.
MEMORY_WIKIS = policy()["memory_wikis"]

SCIENCE_KEYWORDS = sorted({kw for kws in MEMORY_WIKIS.values() for kw in kws})
RISK_KEYWORDS = ["api", "breaking", "backwards", "migrat", "deprecat",
                 "cross-repo", "interface", "refactor", "rename", "public api"]
AMBIGUITY_KEYWORDS = ["unclear", "investigate", "explore", "research", "decide",
                      "figure out", "not sure", "tbd", "open question", "design",
                      "proof of concept", "prototype", "spike", "?"]
TEST_KEYWORDS = ["test", "smoke", "parity", "jax", "likelihood", "vmap",
                 "validation", "regression"]

KNOWN_REPOS = LIBRARY_REPOS | WORKSPACE_REPOS | ORGANISM_REPOS


def normalise_repo(name: str) -> str:
    # Take the head token before any '.' or '/': an @-mention may be an API path
    # (e.g. @aa.decorators.to_vector_yx -> aa) or a repo path, not just a name.
    key = re.split(r"[./]", name.strip().lstrip("@").lower(), 1)[0]
    return REPO_ALIASES.get(key, key)


def _within(path: Path, base: Path) -> bool:
    try:
        path.relative_to(base)
        return True
    except ValueError:
        return False


def _hits(text: str, keywords) -> list:
    """Keyword hits using word-boundary *prefix* matching.

    A leading \\b stops short tokens ("cti", "api", "mge") matching inside other
    words ("function", "rapid"), while leaving the end open so stems still fire
    ("interpolat" -> "interpolation", "migrat" -> "migration").
    """
    low = text.lower()
    out = []
    for k in keywords:
        if re.search(r"\b" + re.escape(k), low):
            out.append(k)
    return out


def discover_prompts(mind: Path, work_type: str) -> list[Path]:
    """Every backlog prompt of one work-type, across the Mind lifecycle layout.

    The discovery counterpart to `parse_prompt`, shared so every conductor
    walks the same roots:

      - `draft/<work-type>/<target>/*.md` — the current layout;
      - `<work-type>/<target>/*.md`       — legacy flat.

    `active/` is deliberately NOT discovered: it is flat (so its paths carry no
    work-type to filter on) and holds issued, in-flight work, whereas selection
    answers "what should I start next". `complete/` — records, not backlog — is
    excluded by construction, since neither root above can reach into it.
    """
    seen, out = set(), []
    for root in (mind / "draft" / work_type, mind / work_type):
        if not root.is_dir():
            continue
        for p in root.rglob("*.md"):
            # READMEs document a folder; they are never themselves tasks.
            if p.name.lower() == "readme.md":
                continue
            key = p.resolve()
            if key in seen:
                continue
            seen.add(key)
            out.append(p)
    return sorted(out)


def empty_discovery_reason(mind: Path, work_type: str) -> str:
    """Explain an empty `discover_prompts` result — is it a bare backlog or a bad root?

    A flat "no prompts found" reads identically whether the backlog is genuinely
    empty or discovery is pointed somewhere wrong, so the empty case is
    diagnosed. Diagnosis only; callers keep their own exit codes.
    """
    if not mind.is_dir():
        return f"PyAutoMind path is not a directory: {mind}"

    draft = mind / "draft"
    # A Mind always carries its registry; `draft/` alone can be absent on a
    # freshly-spawned one that has taken no work yet.
    if not draft.is_dir() and not (mind / "active.md").is_file():
        return (f"{mind} does not look like a PyAutoMind checkout "
                f"(no draft/ and no active.md) — check PYAUTO_MIND")

    roots = [r for r in (draft / work_type, mind / work_type) if r.is_dir()]
    if not roots:
        known = sorted(p.name for p in draft.iterdir() if p.is_dir()) if draft.is_dir() else []
        have = f"; work-types present: {', '.join(known)}" if known else ""
        return (f"no '{work_type}' work-type folder under {mind}/draft/ "
                f"(nor a legacy flat {work_type}/){have}")

    where = ", ".join(str(r.relative_to(mind)) for r in roots)
    return f"{where} exists under {mind} but holds no prompts (backlog genuinely empty)"


# --- the declared metadata header -------------------------------------------
#
# PyAutoMind/REFERENCE.md ("Optional metadata header") defines these keys and
# states the contract this parser exists to honour: Intake persists `Difficulty:`
# "so the value shown up front is the one the Feature Agent later acts on".
# Parsing them here — beside the derivation — keeps declared and derived in one
# place, and gives the bug/refactor conductors the same reading for free.
DIFFICULTY_LEVELS = ("small", "medium", "large", "too-large")
AUTONOMY_LEVELS = ("safe", "supervised", "human-required")

# --- the review-cost model ----------------------------------------------------
# `Difficulty:` is static blast radius. It cannot answer the only question a
# batch needs answered, which is what a task will cost the HUMAN once it lands.
# These three do. They are graded by RULES over repo class and surface, never by
# an agent's reading of its own work: agents mis-scope their own changes often
# enough that self-assessment is not an input here.
CONSEQUENCE_TIERS = ("notify", "glance", "judge")
UNATTENDED_LEVELS = ("ready", "needs-slicing", "never")
# Where the work can run. Spelled in the environment vocabulary
# `skills/WORKFLOW.md` already defines (`local-dev` / `web-github` / `ci-only` /
# `analysis-only`) rather than a parallel cloud/laptop one — `local-dev` means
# the work needs the local dataset and output trees, an SSH endpoint, or the
# human at the machine. An absent `Lane:` is `any` only in an ATTENDED
# session; every unattended or cloud pick excludes it (AUTONOMY.md "M2
# rulings"; `_batch.lane_absent_why`), and intake refuses to file a draft
# whose lane is neither declared nor inferred.
#
# `ral`, `gpu` and `wsl-data` name the resource the work needs: RAL test runs,
# the laptop GPU, data under `/mnt/c`. Each REFINES `local-dev` rather than
# replacing it, so every consumer that only asks "laptop or not?" goes through
# `lane_is_local`. `none` is spelled `any` (`PyAutoMind/REFERENCE.md`).
LANE_VALUES = ("any", "local-dev", "ral", "gpu", "wsl-data")


def lane_is_local(lane) -> bool:
    """True for every lane but `any`. A missing lane is not local here — the
    question this answers is "laptop or not?"; whether a missing lane may run
    at all is the planner's call (unattended: no)."""
    return (lane or "any") != "any"

# Surfaces that make a change a PI's decision whatever repo it lives in: a
# public API, a default value, an error contract, a science-policy call, or an
# external contributor's request. Judged from the prompt's own words.
# Kept deliberately specific. A loose keyword here does not fail safe: it
# grades everything `judge`, the tier starves, and the model stops
# discriminating at all. Crash descriptions are not error-contract changes —
# hence `error contract`, not a bare `raises `.
JUDGE_SURFACE_KEYWORDS = [
    "public api", "default value", "defaults to", "error contract",
    "science policy", "external contributor", "external reporter",
    "user-filed", "reported by", "backwards-compat", "backwards compat",
    "breaking change",
]
# A witness claiming exact equality is the one machine-checkable claim strong
# enough to carry a behaviour-preserving change on its own.
BYTE_EQUALITY_MARKERS = [
    "byte-equal", "byte equality", "byte-identical", "bit-identical",
    "bit identical", "byte-for-byte", "identical output", "unchanged output",
]
# Repo categories (PyAutoMind/repos.yaml) whose contents nobody outside this
# workshop consumes. Everything else is somebody's dependency.
INTERNAL_REPO_CATEGORIES = frozenset({"organ", "admin"})
# Seeds, NOT measurements: batch records carry the minutes the human actually
# spent, and those are what correct these (`pyauto-brain batch calibrate`).
#
# Re-seeded 2026-11-29 (PyAutoBrain#758) from `batch calibrate` over the 24
# Mind batch records with a numeric `review-minutes-actual:` (20 live, 17 live
# with dispatched work). Under the old seeds (glance 3, judge 20) the median
# actual/forecast of the 17 was 0.43 (median actual 5 min vs forecast 15).
# - glance 2: measured directly, 9 all-glance shifts, 65 min over 30 PRs
#   (pooled 2.17 min/PR, median 2.5).
# - judge 9: NOT separable — no shift's PRs were all judge (6 mixed shifts).
#   The old seed scaled by the measured ratio, 20 x 0.43 = 8.6, rounded up
#   (over-planning is the safe direction). Replayed, glance 2 / judge 9 give a
#   median actual/forecast of 0.79 (forecast 261 vs actual 147 minutes).
# - notify 0: doctrine (notify is fill and costs no review); one notify-only
#   shift took 2 min, too little to move it.
# Keep judge > glance > notify; re-run the calibration as records accrue.
REVIEW_MINUTES_SEED = {"notify": 0, "glance": 2, "judge": 9}
# `medium` is not a documented Priority: value but occurs in the live backlog;
# read it as normal rather than dropping the prompt's stated intent.
PRIORITY_RANK = {"high": 0, "normal": 1, "medium": 1, "low": 2}
DEFAULT_PRIORITY_RANK = 1

_HEADER_KEY_RE = re.compile(
    r"^\s*(difficulty|type|autonomy|status|priority|blocked-by|closes-when"
    r"|consequence|witness|review-minutes|unattended|lane|gate)"
    r"\s*:\s*(.+?)\s*$", re.I
)


def _strip_trailing_comment(value: str) -> str:
    """Header values may carry a trailing `# note` (the live backlog does, e.g.
    `Blocked-by: PyAutoFit#1334   # WP1 gate (MERGED)`). Split on ` #` so a
    `Repo#123` ref — which has no space before the hash — survives intact."""
    return value.split(" #", 1)[0].strip()


# The forms of `Blocked-by:` which say that nothing blocks (`_says_no_gate`).
_NO_GATE = re.compile(
    r"none\s*(?:[—–-]+|,)\s*resolved(?:\s+\d{4}-\d{2}-\d{2})?(?P<resolved>|\s*[:.(—–-].*)"
    r"|none\s*\((?P<aside>(?:[^()]|\([^()]*\))*)\)\.?"
    r"|(?:none|n/?a)\.?(?P<comment>|\s+#(?!\s*\d).*)", re.I)
# Words of a condition which is still open.
_STILL_WAITS = re.compile(
    r"\b(?:but|except|until|unless|before|after|once|when|if|then|now|next|first|only"
    r"|not|still|pending|open|a?wait\w*|needs?|must|requires?|remain\w*|part(?:ly|ial\w*)?|go)\b", re.I)
# In an aside, a reference or a human's step is one too, unless it opens with "was".
_NAMES_A_GATE = re.compile(r"#\d|/|\.md\b|\b(?:releases?|human|decision|approval|ruling)\b", re.I)


def _says_no_gate(value: str) -> bool:
    """Whether a raw `Blocked-by:` value says that nothing blocks: a bare `none`
    or `n/a`, `none — RESOLVED …`, or `none (…)` with nothing after it.

    The batch planner starts work on this answer, so any doubt is a gate: text
    after `none` in another form, or a word of a condition which is still open."""
    m = _NO_GATE.fullmatch(value.strip())
    if not m:
        return False
    aside = m.group("aside") or ""
    rest = m.group("resolved") or aside or m.group("comment") or ""
    # A `;` adds a second statement, unless the history in `(was: …` holds it.
    return not (_STILL_WAITS.search(rest) or ";" in rest.split("(was")[0] or (
        _NAMES_A_GATE.search(aside) and not re.match(r"\s*was\b", aside, re.I)))


def declared_header(text: str) -> dict:
    """The header keys a prompt *declares*, as opposed to what we infer.

    Fenced blocks are documentation, not declarations — a prompt that quotes
    another prompt's header in a ```-block must not be read as declaring it.
    Same rule as PyAutoMind `lifecycle.py:draft_gate_refs`.
    """
    out = {"declared_difficulty": None, "declared_type": None,
           "declared_autonomy": None, "status": None,
           "priority": None, "blocked_by": [], "closes_when": [],
           "declared_consequence": None, "witness": None,
           "witness_none_reason": None, "unknown_unattended": None,
           "declared_review_minutes": None, "declared_unattended": None,
           "lane": None, "lane_invalid": None, "gate": None}
    in_fence = False
    in_body = False
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        if line.startswith("## "):
            # The header ends at the first section heading. Only `Gate:` is
            # bounded by it: a body that explains another task's gate is
            # prose, not this prompt's declaration.
            in_body = True
        m = _HEADER_KEY_RE.match(line)
        if not m:
            continue
        key = m.group(1).lower()
        # `Witness:` is free text and routinely carries a `PR #123` reference,
        # which the trailing-comment split would truncate. Take it raw.
        value = m.group(2).strip() if key == "witness" \
            else _strip_trailing_comment(m.group(2))
        if not value:
            continue
        if key == "difficulty":
            v = value.lower()
            if v in DIFFICULTY_LEVELS and out["declared_difficulty"] is None:
                out["declared_difficulty"] = v
        elif key == "type":
            v = norm_work_type(value)
            if v in WORK_TYPES and out["declared_type"] is None:
                out["declared_type"] = v
        elif key == "autonomy":
            v = _norm_level(value)
            if v in AUTONOMY_LEVELS and out["declared_autonomy"] is None:
                out["declared_autonomy"] = v
        elif key == "status" and out["status"] is None:
            out["status"] = value.lower()
        elif key == "priority" and out["priority"] is None:
            out["priority"] = value.lower()
        elif key == "blocked-by":
            raw = m.group(2)
            if not _says_no_gate(raw):
                # `none #644` is a reference, not `none` with a comment.
                out["blocked_by"].append(raw if value.lower().startswith("none") else value)
        elif key == "closes-when":
            out["closes_when"].append(value)
        elif key == "consequence":
            v = value.lower()
            if v in CONSEQUENCE_TIERS and out["declared_consequence"] is None:
                out["declared_consequence"] = v
        elif key == "witness" and out["witness"] is None \
                and out["witness_none_reason"] is None:
            none = re.match(r"^none\b\s*[—-]?\s*(.*)", value, re.I)
            if none:
                out["witness_none_reason"] = none.group(1)
            else:
                out["witness"] = value
        elif key == "review-minutes" and out["declared_review_minutes"] is None:
            m2 = re.search(r"\d+", value)
            if m2:
                out["declared_review_minutes"] = int(m2.group(0))
        elif key == "lane":
            v = value.lower()
            if v in LANE_VALUES and out["lane"] is None:
                out["lane"] = v
            elif v not in LANE_VALUES and out["lane_invalid"] is None:
                # Not adopted, so the prompt reads as `any` — but recorded, so
                # the census can flag it (`any | local-dev` is not a lane).
                out["lane_invalid"] = value
        elif key == "gate":
            # A human-held condition (`Gate: the project is revived`): no
            # unattended pick takes the draft while the line stands. `none`
            # (or `n/a`) declares no gate.
            if not in_body and out["gate"] is None \
                    and not re.match(r"^(none|n/?a)\b", value, re.I):
                out["gate"] = value
        elif key == "unattended":
            v = _norm_level(value)
            if v in UNATTENDED_LEVELS and out["declared_unattended"] is None:
                out["declared_unattended"] = v
            elif v not in UNATTENDED_LEVELS and out["unknown_unattended"] is None:
                out["unknown_unattended"] = value
    return out


# --- declarations in unstructured prose ---------------------------------------
# `declared_header` reads header LINES, which is what a filed prompt carries.
# Conception input has no header yet: the ideas.md house style ends a bullet
# with "Difficulty large, supervised.", and a pasted report writes
# "… Difficulty: medium." mid-sentence. Same precedence, a looser reader — kept
# here beside the header reader so "what counts as a declaration" is defined
# once for every conductor.
_DIFFICULTY_ALT = r"too[-\s]large|small|medium|large"
_AUTONOMY_ALT = r"human[-\s]required|supervised|safe"
_PRIORITY_ALT = r"high|normal|low"
# A multi-word type is written "human review" or "human-review" as often as
# "human_review", so every separator is accepted and `norm_work_type` folds the
# match back to the folder key.
_TYPE_ALT = "|".join(t.replace("_", r"[\s_-]")
                     for t in sorted(WORK_TYPES, key=len, reverse=True))
# Between key and value: a colon/equals, "is", or nothing ("Difficulty large").
_DECL_SEP = r"\s*(?::|=|\bis\b)?\s*"
_DECLARATION = re.compile(
    rf"\bdifficulty{_DECL_SEP}({_DIFFICULTY_ALT})\b"
    rf"(?:\s*[,/&]?\s*(?:and\s+)?({_AUTONOMY_ALT})\b)?"
    rf"|\bautonomy{_DECL_SEP}({_AUTONOMY_ALT})\b"
    rf"|\bpriority{_DECL_SEP}({_PRIORITY_ALT})\b"
    rf"|\btype{_DECL_SEP}({_TYPE_ALT})\b",
    re.IGNORECASE)
_CODE_SPAN = re.compile(r"```.*?```|`[^`\n]*`", re.DOTALL)


def _mask_code(text: str) -> str:
    """`text` with code spans blanked to spaces (offsets and lines preserved)."""
    return _CODE_SPAN.sub(lambda m: re.sub(r"\S", " ", m.group(0)), text)


def _norm_level(value: str) -> str:
    """"Too Large" / "human required" -> the canonical hyphenated header value."""
    return re.sub(r"[\s-]+", "-", value.strip().lower())


def declared_inline(text: str):
    """(fields, spans) — declarations made in prose, for unheadered raw input.

    Fenced blocks and inline code spans are masked first: a prompt that *quotes*
    a `Difficulty:` line (a repro, a transcript) is documenting, not declaring.
    Same rule as `declared_header`. First declaration of each key wins; `spans`
    are its offsets in `text`, so a caller can keep the clause out of a derived
    title.
    """
    fields, spans = {}, []
    for m in _DECLARATION.finditer(_mask_code(text)):
        difficulty, trailing_autonomy, autonomy, priority, work_type = m.groups()
        if difficulty:
            fields.setdefault("difficulty", _norm_level(difficulty))
        if trailing_autonomy or autonomy:
            fields.setdefault("autonomy", _norm_level(trailing_autonomy or autonomy))
        if priority:
            fields.setdefault("priority", _norm_level(priority))
        if work_type:
            fields.setdefault("type", norm_work_type(work_type))
        spans.append(m.span())
    return fields, spans


def strip_declarations(text: str, spans: list) -> str:
    """`text` with the declaration clauses removed — for title derivation only.

    The prompt body itself stays verbatim (word-vomit is intent); this exists so
    "Fix the docstring. Difficulty: large." does not title the task — and name
    the file — after its own difficulty declaration.
    """
    if not spans:
        return text
    chars = list(text)
    for start, end in spans:
        chars[start:end] = " " * (end - start)
    out = "".join(chars)
    # Tidy the punctuation the removed clause left stranded (title use only).
    out = re.sub(r"[ \t]+", " ", out)
    out = re.sub(r"\s+([.,;:])", r"\1", out)
    out = re.sub(r"([.,;:])(\s*[.,;:])+", r"\1", out)
    # A declaration that OPENED the line ("Type: human review. Check the …")
    # leaves its terminator stranded at the front; without this the derived
    # title — and the filename — start with a bare full stop.
    out = re.sub(r"^[ \t]*[.,;:]+[ \t]*", "", out, flags=re.M)
    return out if re.search(r"\w", out) else text


def priority_rank(p: dict) -> int:
    return PRIORITY_RANK.get(p.get("priority") or "", DEFAULT_PRIORITY_RANK)


def declared_blocked(p: dict):
    """Why the prompt declares itself un-startable, or None.

    Deliberately conservative: this faculty is offline, so it cannot resolve
    whether a `Blocked-by:` gate has since closed — that is
    `PyAutoMind/scripts/lifecycle.py issues --drafts`, which talks to GitHub. An
    unresolved gate therefore reads as blocked. Being wrongly held back is cheap
    and visible (the prompt is still listed, in its own band); being wrongly
    recommended is the failure this exists to stop.

    Only three forms say that nothing blocks (`_says_no_gate`): a bare `none`
    or `n/a`, `none — RESOLVED …`, and `none (…)` whose aside names nothing
    still to wait for. `none` with any other text after it is a gate.
    """
    if (p.get("status") or "") == "blocked":
        return "Status: blocked"
    if p.get("blocked_by"):
        return "Blocked-by: " + "; ".join(p["blocked_by"])
    return None


# A `Blocked-by:` reference to another Mind prompt, by its path.
_PROMPT_REF_RE = re.compile(r"^(?:draft|active)/[\w./-]+\.md$")
# Mind prompt basenames whose completion has been found in git, per Mind.
# Only hits are kept: completion is permanent, a miss may not be.
_COMPLETED_NAMES: set[tuple[str, str]] = set()


def blocked_by_prompt_refs(value: str) -> list[str] | None:
    """The Mind prompt paths a `Blocked-by:` value names, or None when it
    names anything else as well (an issue, a release, a human decision).
    Asides in parentheses are dropped first:
    `draft/x/y.md (ship y first)` names one prompt."""
    v = value
    while True:
        stripped = re.sub(r"\([^()]*\)", " ", v)
        if stripped == v:
            break
        v = stripped
    tokens = [t.strip("`'\".,;") for t in re.split(r"[\s,;]+", v)]
    tokens = [t for t in tokens if t]
    if not tokens or not all(_PROMPT_REF_RE.match(t) for t in tokens):
        return None
    return tokens


def _git_out(mind: Path, *args: str) -> str | None:
    """A local git read in the Mind (no network); None when it fails."""
    import subprocess
    try:
        r = subprocess.run(["git", "-C", str(mind), *args], capture_output=True,
                           text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout if r.returncode == 0 else None


def prompt_completed(mind: Path, ref: str) -> bool:
    """Whether the Mind prompt `ref` names has completed.

    The lifecycle's own act is the evidence: `lifecycle.py record` removes
    the issued prompt from `active/` in the same commit that adds its
    `complete/` record. So: no prompt of that file name is left in `draft/`
    or `active/`, and the newest Mind commit that deleted `active/<name>`
    also added a file under `complete/`. A prompt that was never issued, was
    renamed, or was dropped without a record still blocks; so does a Mind
    that is not a git checkout. Read from local git only (no fetch)."""
    mind = Path(mind)
    name = Path(ref).name
    if not name or not mind.is_dir():
        return False
    if (mind / "active" / name).exists():
        return False
    draft = mind / "draft"
    if draft.is_dir() and next(draft.rglob(name), None) is not None:
        return False
    key = (str(mind.resolve()), name)
    if key in _COMPLETED_NAMES:
        return True
    sha = (_git_out(mind, "log", "--no-renames", "--diff-filter=D", "-1",
                    "--format=%H", "--", f"active/{name}") or "").strip()
    if not sha:
        return False
    files = _git_out(mind, "show", "--no-renames", "--name-status", "--format=", sha) or ""
    if any(ln.startswith("A\tcomplete/") for ln in files.splitlines()):
        _COMPLETED_NAMES.add(key)
        return True
    return False


def resolve_blocked_by(values: list[str], mind: Path) -> tuple[list[str], list[str]]:
    """(still blocking, resolved) — a `Blocked-by:` value stops blocking when
    every reference in it is a Mind prompt path (`blocked_by_prompt_refs`)
    that has completed (`prompt_completed`). Any other value — an issue, a
    release, a human decision — still blocks: this faculty cannot read
    GitHub, so an unresolved gate reads as blocked (`declared_blocked`)."""
    still, resolved = [], []
    for v in values:
        refs = blocked_by_prompt_refs(v)
        if refs and all(prompt_completed(mind, r) for r in refs):
            resolved.append(v)
        else:
            still.append(v)
    return still, resolved


def parse_prompt(path: Path, mind: Path, text: str | None = None):
    """Read a prompt file and extract structure: work-type, target, repos, body.

    `text`, when given, is the prompt's content and `path` need not exist yet —
    how `batch slice` sizes a proposed child before anything is written."""
    if text is None:
        text = path.read_text(encoding="utf-8", errors="replace")
    try:
        rel = path.relative_to(mind)
        parts = rel.parts
    except ValueError:
        parts = path.parts
    # Lifecycle layout: backlog prompts live under draft/ — the taxonomy
    # folders (<work-type>/<target>/) sit below the state folder. active/ is
    # FLAT (issued prompts, no taxonomy folders), so its path carries no
    # work-type/target at all — the header fallback below supplies them there.
    if parts and parts[0] == "draft":
        parts = parts[1:]
    elif parts and parts[0] == "active":
        parts = ()
    work_type = parts[0] if parts else "?"
    target = parts[1] if len(parts) > 1 else "?"

    # Formalised prompts carry Type:/Target: header lines — authoritative
    # whenever the path yields no valid taxonomy (active/, stray layouts).
    if work_type not in WORK_TYPES:
        m = re.search(r"^Type:\s*([A-Za-z][A-Za-z _-]*?)\s*$", text, re.M)
        if m and norm_work_type(m.group(1)) in WORK_TYPES:
            work_type = norm_work_type(m.group(1))
    if target == "?":
        m = re.search(r"^Target:\s*(\S+)\s*$", text, re.M)
        if m:
            t = normalise_repo(m.group(1))
            if t in KNOWN_REPOS or t == "workspaces":
                target = t

    mentions = {normalise_repo(m) for m in re.findall(r"@[A-Za-z0-9._/-]+", text)}
    # Keep only mentions that resolve to a repo we know — drops project refs
    # (@z_projects), bare libraries (@jax) and noise, so the repo count is real.
    repos = {m for m in mentions if m in KNOWN_REPOS}
    # An intake-written header lists the resolved repos explicitly — trust it
    # alongside @-mentions (bodies often name repos without the @ sigil).
    header_block = re.search(r"^Repos:\n((?:- .+\n)+)", text, re.M)
    if header_block:
        for ln in header_block.group(1).splitlines():
            r = normalise_repo(ln[1:].strip())
            if r in KNOWN_REPOS:
                repos.add(r)
    if target not in ("?", "workspaces") and target not in WORK_TYPES:
        t = normalise_repo(target)
        if t in KNOWN_REPOS:
            repos.add(t)

    header = declared_header(text)
    # A `Blocked-by:` naming only prompts that have since completed no longer
    # blocks; kept visible as `blocked_by_resolved`.
    header["blocked_by"], header["blocked_by_resolved"] = resolve_blocked_by(
        header["blocked_by"], mind)
    return {
        "path": str(path.relative_to(mind)) if _within(path, mind) else str(path),
        "work_type": work_type,
        "target": target,
        "repos": sorted(repos),
        "text": text,
        "lines": text.count("\n") + 1,
        "words": len(text.split()),
        **header,
    }


def estimate_difficulty(p: dict):
    """Heuristic difficulty estimate -> (level, score, factors).

    Considers: repos affected, prompt size, scientific complexity, architectural
    risk, test burden, and whether human judgement / memory context is needed.
    """
    text = p["text"]
    lib = [r for r in p["repos"] if r in LIBRARY_REPOS]
    wsp = [r for r in p["repos"] if r in WORKSPACE_REPOS]
    org = [r for r in p["repos"] if r in ORGANISM_REPOS]
    repo_count = len(set(p["repos"]))
    science = _hits(text, SCIENCE_KEYWORDS)
    risk = _hits(text, RISK_KEYWORDS)
    tests = _hits(text, TEST_KEYWORDS)
    ambiguity = _hits(text, AMBIGUITY_KEYWORDS)

    score = 0
    score += max(0, repo_count - 1) * 2          # multi-repo is the big driver
    score += 2 if (lib and wsp) else 0           # library+workspace coordination
    score += min(p["words"] // 150, 4)           # size of the description
    score += min(len(science), 3)                # scientific complexity
    score += min(len(risk) * 2, 4)               # architectural risk
    score += 1 if tests else 0                   # test burden
    score += 1 if science else 0                 # memory context likely needed

    if score <= 2:
        level = "small"
    elif score <= 5:
        level = "medium"
    elif score <= 9:
        level = "large"
    else:
        level = "too-large"

    factors = {
        "repos_affected": repo_count,
        "library_repos": lib,
        "workspace_repos": wsp,
        "organism_repos": org,
        "library_and_workspace": bool(lib and wsp),
        "size_words": p["words"],
        "scientific_complexity": science,
        "architectural_risk": risk,
        "test_burden": tests,
        "human_judgement": ambiguity,
        "memory_context_required": bool(science),
    }
    return level, score, factors


def _repo_categories_of(p: dict) -> set:
    """The body-map categories of the repos this prompt names.

    Repo *identity* is declared once, in `PyAutoMind/repos.yaml`. Reading the
    category from there rather than keeping a second list here is the same rule
    that governs every other repo fact in this module: one source, or the two
    drift and whichever the reader happened to consult decides the answer.
    """
    cats = _body_map_categories()
    out = set()
    for r in p["repos"]:
        for name, spec in _body_map_specs().items():
            if canonical_key(name, spec) == r:
                out.add(cats.get(name, "?"))
                break
    return out


def estimate_consequence(p: dict, factors: dict | None = None):
    """Heuristic consequence tier -> (tier, reasons).

    `notify` costs the human nothing, `glance` costs a couple of minutes reading
    the WITNESS, `judge` costs a PI's quarter-hour. The rules are ordered and the
    first match wins, so every uncertain case falls through to `judge`: the tier
    decides how little review something gets, and the safe direction for a
    grader that is unsure is always more.

    The load-bearing rule is the last fallthrough — **no witness means judge**.
    Without it the field would be aspirational: a prompt could claim a cheap tier
    while offering the reviewer nothing to check but the diff. With it, choosing
    a cheap tier means committing at CONCEPTION to producing evidence, which is
    what actually makes work reviewable in minutes. The corollary is deliberate:
    a prompt carrying no `Witness:` grades `judge` however small it looks.
    """
    if factors is None:
        _, _, factors = estimate_difficulty(p)
    # Mask fenced blocks and inline code first, on the module's own standing
    # rule: a prompt QUOTING a surface is documenting it, not touching it.
    text = _mask_code(p["text"]).lower()
    witness = (p.get("witness") or "").strip()
    reasons = []

    # 1. Work types whose deliverable is never a quietly-mergeable diff.
    if p["work_type"] == "triage":
        return "judge", ["work-type triage: classification still open"]
    if p["work_type"] in ("release", HUMAN_REVIEW):
        return "judge", [f"work-type {p['work_type']} is a human act by contract"]

    # 2. Surfaces that are a PI's call wherever they live.
    surface = _hits(text, JUDGE_SURFACE_KEYWORDS)
    if surface:
        return "judge", [f"names a judged surface: {', '.join(surface[:3])}"]

    # 3. The default that makes the model bite.
    if not witness:
        if p.get("witness_none_reason") is not None:
            reason = "Witness: none declared"
            if p["witness_none_reason"]:
                reason += f" — {p['witness_none_reason']}"
            return "judge", [reason]
        return "judge", ["no Witness: declared — nothing to check but the diff"]
    reasons.append(f"witness declared: {witness[:60]}")

    cats = _repo_categories_of(p)
    internal = bool(cats) and cats <= INTERNAL_REPO_CATEGORIES

    # 4. A behaviour-preserving change proving exact equality reviews itself.
    if p["work_type"] == "refactor" and _hits(witness.lower(), BYTE_EQUALITY_MARKERS):
        return "notify", reasons + ["refactor with a byte-equality witness"]

    # 5. Work nobody outside this workshop consumes.
    if internal:
        return "notify", reasons + [f"internal repos only ({', '.join(sorted(cats))})"]
    if p["work_type"] in ("docs", "test") and not (factors["library_repos"]):
        return "notify", reasons + [f"{p['work_type']}, no library repo touched"]

    return "glance", reasons + ["witnessed change to a consumed repo"]


def estimate_unattended(p: dict, level: str, factors: dict | None = None):
    """Can this finish without the human? -> (grade, reasons).

    Deliberately NOT difficulty renamed. Difficulty asks how big the blast
    radius is; this asks whether one unattended run can carry the task to
    PR-open. The rule that separates them is the compaction rule: **a task that
    would need context compaction to finish is too big to run unattended** —
    a plan drifts after compaction, and nothing downstream of the run catches
    it.
    """
    if factors is None:
        _, _, factors = estimate_difficulty(p)
    if p["work_type"] == "triage":
        return "never", ["work-type triage: classification still open"]
    if p["work_type"] in ("release", HUMAN_REVIEW):
        return "never", [f"work-type {p['work_type']} is human-driven by contract"]
    if p.get("declared_autonomy") == "human-required":
        return "never", ["declared Autonomy: human-required"]
    if level == "too-large":
        return "needs-slicing", ["too-large is a routing signal, not a grade"]
    if level == "large" and factors["repos_affected"] > 2:
        return "needs-slicing", [
            f"large across {factors['repos_affected']} repos — would compact"]
    return "ready", ["fits one unattended run"]


# --- seam rules: is a proposed decomposition really a set of slices? ---------
# `batch slice` (the conductor) parses and renders; the judgement of whether a
# proposed child IS a slice is an opinion, so it lives here with the other
# grades. The rules, in priority order (PyAutoMind
# draft/feature/pyautobrain/batch_slice.md):
#   1. a slice is one unattended run      -> the child grades `Unattended: ready`
#   2. a slice carries its own witness    -> no `Witness:` = a smaller judge task
#   3. a slice is independently revertible -> it names a repo (a PR to revert)
#      and depends on no LATER slice
#   4. prefer repo-boundary seams, library before workspace -> warnings only
SLICE_MIN, SLICE_MAX = 2, 4


def judge_slices(children: list) -> dict:
    """Judge a proposed decomposition against the seam rules -> verdict.

    `children` is ordered; each is `{"index": int, "p": parse_prompt(...) of
    the rendered child, "depends": [int]}`. Returns `{"ok", "refusals",
    "warnings", "per": {index: {refusals, warnings, difficulty, consequence,
    review_minutes, unattended}}}`. Read-only: this judges, it never fixes —
    a refused child is the author's to re-cut, not this faculty's.
    """
    refusals, warnings, per = [], [], {}
    n = len(children)
    if not SLICE_MIN <= n <= SLICE_MAX:
        refusals.append(
            f"{n} slice(s) proposed — a decomposition is {SLICE_MIN} to "
            f"{SLICE_MAX} children; fewer is not a split, more is a programme "
            "that wants its own epic ledger")
    indices = [c["index"] for c in children]
    for pos, c in enumerate(children):
        p, i = c["p"], c["index"]
        mine, notes = [], []
        if not p.get("witness"):
            why = p.get("witness_none_reason")
            mine.append("no witness" + (f" ({why})" if why else "")
                        + " — a smaller judge task, not a slice")
        level, _, factors, derived = effective_difficulty(p)
        tier, _, _ = effective_consequence(p, factors)
        ready, ready_why, _ = effective_unattended(p, level, factors, derived)
        minutes, _ = effective_review_minutes(p, tier, level)
        if ready != "ready":
            mine.append(f"grades Unattended: {ready} ({ready_why[0]}) — a slice "
                        "is one unattended run")
        if not p["repos"]:
            mine.append("names no repo — nothing to review or revert on its own")
        for dep in c.get("depends") or []:
            if dep not in indices:
                mine.append(f"depends on slice {dep}, which is not in this "
                            "decomposition")
            elif indices.index(dep) >= pos:
                mine.append(f"depends on slice {dep}, which is not before it — "
                            "it could not be reviewed or reverted in order")
        lib = [r for r in p["repos"] if r in LIBRARY_REPOS]
        wsp = [r for r in p["repos"] if r in WORKSPACE_REPOS]
        if lib and wsp:
            notes.append("spans library and workspace repos — prefer a seam at "
                         "that boundary (library slice first)")
        per[i] = {"refusals": mine, "warnings": notes, "difficulty": level,
                  "consequence": tier, "review_minutes": minutes,
                  "unattended": ready, "library": bool(lib),
                  "workspace_only": bool(wsp) and not lib}
    seen_ws = None
    for c in children:
        v = per[c["index"]]
        if v["workspace_only"] and seen_ws is None:
            seen_ws = c["index"]
        elif v["library"] and seen_ws is not None:
            v["warnings"].append(
                f"a library slice ordered after workspace-only slice {seen_ws} — "
                "library before workspace, as the merge gate works")
    ok = not refusals and not any(v["refusals"] for v in per.values())
    return {"ok": ok, "refusals": refusals, "warnings": warnings, "per": per}


def estimate_review_minutes(tier: str, level: str) -> int:
    """A SEED, not a measurement.

    Derived from the tier plus a nudge for size; the honest numbers are the
    minutes batch records carry. Read a value from this function as "what to
    plan with until measured", never as evidence about how long anything took.
    """
    minutes = REVIEW_MINUTES_SEED.get(tier, REVIEW_MINUTES_SEED["judge"])
    if tier == "judge" and level in ("large", "too-large"):
        minutes += 5
    return minutes


def effective_consequence(p: dict, factors: dict | None = None):
    """(tier, reasons, derived_tier) — the DECLARED tier wins.

    Same precedence rule as `effective_difficulty`, for the same reason: a value
    the author declared is a judgement the heuristic does not have, and a
    disagreement is evidence about the heuristic worth reporting rather than
    silently resolving.
    """
    derived, reasons = estimate_consequence(p, factors)
    return p.get("declared_consequence") or derived, reasons, derived


def effective_unattended(p: dict, level: str, factors: dict | None = None,
                         derived_level: str | None = None):
    """(grade, reasons, derived_grade) — the DECLARED grade wins.

    `derived_level` is the difficulty the heuristic derived, as opposed to the
    one the author declared. It changes no verdict — declared still wins, per
    the module's precedence rule — but a prompt the heuristic reads as
    `too-large` and the author calls `medium` is exactly the case the compaction
    rule exists to catch, so the tension is named in the reasons rather than
    disappearing behind the precedence.
    """
    derived, reasons = estimate_unattended(p, level, factors)
    grade = p.get("declared_unattended") or derived
    if p.get("unknown_unattended") is not None:
        # An author who wrote `Unattended: no` meant "not unattended": an
        # unknown value never falls back to the derived (often `ready`)
        # grade. It grades `never` everywhere until it is spelled right.
        if not p.get("declared_unattended"):
            grade = "never"
        reasons = reasons + [
            f"unknown Unattended: {p['unknown_unattended']} — expected "
            + ", ".join(UNATTENDED_LEVELS)]
    if grade == "ready" and derived_level == "too-large":
        reasons = reasons + [
            "CAUTION: the heuristic derives too-large; the declared level won."
            " Re-read before dispatching this unattended"]
    return grade, reasons, derived


def effective_review_minutes(p: dict, tier: str, level: str):
    """(minutes, derived_minutes) — a DECLARED estimate wins."""
    derived = estimate_review_minutes(tier, level)
    declared = p.get("declared_review_minutes")
    return (declared if declared is not None else derived), derived


# The per-work-type autonomy caps, mirrored from `AUTONOMY.md` "Per-work-type
# caps". Held as data so every consumer computes what a prompt's autonomy
# resolves to the same way — the batch planner must not propose work that
# would park at the ship checkpoint.
#
# Editing this table is a doctrine change: edit AUTONOMY.md first, then mirror.
WORK_TYPE_AUTONOMY_CAPS = {
    "refactor": "safe", "test": "safe", "maintenance": "safe",
    "bug": "supervised", "research": "supervised",
    "release": "human-required", "human_review": "human-required",
    "triage": "human-required",
}
_AUTONOMY_RANK = {"safe": 0, "supervised": 1, "human-required": 2}


def autonomy_cap(work_type: str, difficulty: str) -> str:
    """The most autonomy this work-type may ever have, whatever it declares."""
    if work_type in ("feature", "docs"):
        # `large` and above still checkpoints, because size is where the
        # heuristic is least trustworthy.
        return "safe" if difficulty in ("small", "medium") else "supervised"
    return WORK_TYPE_AUTONOMY_CAPS.get(work_type, "human-required")


def effective_autonomy(p: dict, difficulty: str):
    """(level, cap, declared) — what a run's autonomy ACTUALLY resolves to.

    `min(header, cap)` in the doctrine's sense: the more restrictive of the two
    wins, and a missing header means `human-required` rather than a default.

    This is the difference between a task that reaches PR-open unattended and
    one that parks on a question the moment it gets there, and it is not the
    same question as `Unattended:`. Readiness asks whether the work FITS one
    run; this asks whether the run is allowed to finish it without a human.
    A batch planner that reads only the first will fill a shift with tasks that
    all stop at the ship checkpoint.
    """
    declared = p.get("declared_autonomy")
    cap = autonomy_cap(p.get("work_type", "?"), difficulty)
    if not declared:
        return "human-required", cap, None
    level = max(declared, cap, key=lambda v: _AUTONOMY_RANK[v])
    return level, cap, declared


#: The merge modes `merge_mode` can return (AUTONOMY.md "Merge authority
#: follows Consequence").
MERGE_HUMAN = "human /prm"
MERGE_ON_GREEN = "auto-merge on green"
MERGE_ON_GREEN_WITNESS = "auto-merge on green if the Witness passes"
#: Appended inside a shift: every merge first takes a slot against `merge-cap:`.
MERGE_SLOT_SUFFIX = " after a merge slot"


def merge_mode(p: dict, level: str, *, auto: bool = False, in_shift: bool = False) -> str:
    """Who merges this task, in the words `start_dev` step 3 prints.

    The merge mode follows the DECLARED `Consequence:` alone (a tier the
    sizing faculty would infer never carries merge authority): `judge` or no
    header is a human `/prm`; `glance` auto-merges on green only if the
    `Witness:` passes; `notify` auto-merges on green. The effective `level`
    decides the checkpoints, not who merges — except that a `notify` task
    whose work-type cap lowered its level, run under `--auto`, merges only
    when it declares a `Witness:`, else it is a human `/prm`. A shift is an
    `--auto` launch, and inside one the merge waits for a merge slot
    (`pyauto-brain merge-slot take`).
    """
    tier = p.get("declared_consequence")
    witness = bool((p.get("witness") or "").strip())
    if tier == "notify":
        declared = p.get("declared_autonomy")
        lowered = bool(declared) and level != declared
        if (auto or in_shift) and lowered and not witness:
            return MERGE_HUMAN
        mode = MERGE_ON_GREEN
    elif tier == "glance":
        if not witness:
            return MERGE_HUMAN
        mode = MERGE_ON_GREEN_WITNESS
    else:
        return MERGE_HUMAN
    return mode + (MERGE_SLOT_SUFFIX if in_shift else "")


def effective_difficulty(p: dict):
    """(level, score, factors, derived_level) — the DECLARED level wins.

    The single precedence rule, defined here rather than per conductor, so the
    three conductors that size a prompt (feature, bug, intake) cannot
    reconcile it differently.

    REFERENCE.md promises that the `Difficulty:` Intake persists is "the value
    the Feature Agent later acts on", so a declared level overrides the
    re-derived one. Length is the heuristic's biggest input and a bad size proxy
    — a prompt is long when it carries a design, not when the work is large —
    which is what declaring a level exists to correct. The derived score is
    kept (it still orders prompts within a level) and the derived LEVEL is
    returned alongside, so a disagreement is reported rather than silently
    resolved.
    """
    derived_level, score, factors = estimate_difficulty(p)
    return p.get("declared_difficulty") or derived_level, score, factors, derived_level


# --- runnable read-only entrypoint (parity with the other faculties) ---------
# The heuristic above is a shared *substrate* imported by intake + feature; this
# thin CLI lets a human (or `pyauto-brain sizing`) read the SizingSurface for one
# prompt without dispatching anything. It writes nothing.


def _disagree(field: str, declared, derived) -> None:
    """Report a declared/derived split rather than resolving it silently.

    The precedence rule is that declared wins; the point of printing the other
    value is that the split is evidence about the heuristic, and the heuristic
    only improves if somebody sees it.
    """
    if declared != derived:
        print(f"    ! declared {declared} but derived {derived}"
              f" — declared wins; the disagreement is worth a look")


def _main(argv=None):
    import json

    ap = argparse.ArgumentParser(
        description="Sizing faculty — the SizingSurface for one PyAutoMind prompt."
    )
    ap.add_argument("prompt", help="path to a PyAutoMind prompt (.md)")
    ap.add_argument(
        "--mind",
        type=Path,
        default=BODY_MAP_PATH.parent,
        help="PyAutoMind root (default: $PYAUTO_MIND, else the workspace's)",
    )
    ap.add_argument("--json", action="store_true", help="machine-readable output")
    args = ap.parse_args(argv)

    p = parse_prompt(Path(args.prompt).resolve(), args.mind.resolve())
    level, score, factors, derived_level = effective_difficulty(p)
    tier, tier_why, derived_tier = effective_consequence(p, factors)
    grade, grade_why, derived_grade = effective_unattended(
        p, level, factors, derived_level)
    minutes, derived_minutes = effective_review_minutes(p, tier, level)
    surface = {
        "path": p["path"],
        "work_type": p["work_type"],
        "target": p["target"],
        "repos": p["repos"],
        "lines": p["lines"],
        "words": p["words"],
        "difficulty": {"level": level, "derived": derived_level,
                       "score": score, "factors": factors},
        "consequence": {"tier": tier, "derived": derived_tier,
                        "reasons": tier_why},
        "witness": p.get("witness"),
        "review_minutes": {"minutes": minutes, "derived": derived_minutes,
                           "note": "a seed, not a measurement"},
        "unattended": {"grade": grade, "derived": derived_grade,
                       "reasons": grade_why},
    }
    if args.json:
        print(json.dumps(surface, indent=2))
        return
    witness = p.get("witness")
    print(f"SizingSurface: {p['path']}")
    print(f"  work-type : {p['work_type']}")
    print(f"  target    : {p['target']}")
    print(f"  repos     : {', '.join(p['repos']) or '(none)'}")
    print(f"  size      : {p['lines']} lines / {p['words']} words")
    print(f"  difficulty: {level} (score {score})")
    _disagree("difficulty", level, derived_level)
    print(f"  witness   : {witness if witness else '(none declared)'}")
    print(f"  consequence: {tier} — {tier_why[0] if tier_why else ''}")
    _disagree("consequence", tier, derived_tier)
    print(f"  review    : ~{minutes} min (seed, not a measurement)")
    if derived_minutes != minutes:
        print(f"    ! declared {minutes} but seeded {derived_minutes}")
    print(f"  unattended: {grade} — {grade_why[0] if grade_why else ''}")
    for extra in grade_why[1:]:
        print(f"    ! {extra}")
    _disagree("unattended", grade, derived_grade)


if __name__ == "__main__":
    _main()
