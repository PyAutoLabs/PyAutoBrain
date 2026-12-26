"""The maintenance prompt writer — Phase 14.2 (PyAutoBrain#733).

Each `_maintain.Finding` (14.1) becomes a sized, tiered draft prompt that no
human writes: `draft/maintenance/<target>/maint_<slug(key)>.md`, with a
`Source-key: <key>` header and a `<!-- maint-key: <key> -->` mark, the
finding's evidence, a re-check-first step and the tier-raise rule.

It is the ONE filing path (human decision 3): `batch maintain --file` calls it
for every source, and the keep-Heart-green lane's `file`/`pick` modes call it
for the release source. Since 14.5 (PyAutoBrain#739) the hygiene source files
per mode (`hygiene:<mode>` is the source name, so each mode's read gates its
own filing and clearing) and the timing source files with timing's action text.
Since M3b (PyAutoBrain#774) a timing `slow:` or `timing:import:` draft gets the
over-budget re-check (`RECHECK["slow"]`, by key prefix, as M8 picks the gate
failure re-check for a timing `ci:` key) and the slow/import action text; a
budget-incomplete repo's `slow:` or `timing:import:` draft is never closed
(`_maintain.read_carries`), and a draft already filed for a key folded into a
`slow:` finding stops it being filed (the callers pass `fold_needles`).
Since M7d (PyAutoBrain#784) a `noise:` draft gets the CLI-noise re-check
(`RECHECK["noise"]`, by key prefix) and `_maintain.NOISE_ACTION`; a draft of a
repo Heart lists as missing, or over the block's top-N cut, is never closed
(`_maintain.read_carries`).

- **Read gating.** Nothing is filed from a source whose read is not `ok`, or
  is `stale` or `partial`, nor from a finding flagged `stale`; each is listed
  as skipped with its reason. Keys are cleared only for a source whose read
  is `ok`, not stale and not partial.
- **Classify.** Intake `analyse()` (never writes) gives the work type, target
  and lane; a lane refusal is a skip, never a filing. Sizing
  (`parse_prompt`, `effective_difficulty`, `effective_unattended`,
  `effective_review_minutes`) fills Difficulty, Unattended and
  Review-minutes, sized from the finding itself (`size_probe`: title,
  `Repos:`, summary, action and `Paths:`), never the writer's boilerplate.
  Consequence is the finding's tier floor (decision 2) and alone decides
  who merges. `Unattended:` means "fits one run": a `judge` finding is
  `never` only when it needs RAL or a human (`_maintain.needs_ral_reason`:
  a kill, a release cap, an hours-long run), else sizing's grade (M1,
  PyAutoBrain#770).
- **Name.** `maint_<slug(key)>.md`, else `maint_<slug>_<sha1(key)[:8]>.md`,
  else `…_<h>_2.md`, `_3`, … (`draft_name`, PyAutoBrain#785): a name is taken
  by any `complete/` record of that name, whoever owns it, or by a `draft/` /
  `active/` prompt another key owns (`stem_taken`). A slug is not unique, and
  a reused name would close the new task onto an old record — another key's,
  or a re-filed key's own.
- **PyAutoMind files.** No shift worker commits to PyAutoMind, so a finding
  whose fix edits a file there that the shift ledger does not take
  (`_brief.mind_refusal`) is filed for a chat: never named by a brief, and
  counted apart, up to the same number again per tier, so it takes no slot.
- **Dedupe.** The key mark, the `Source-key:` header, `_green`'s legacy
  `<!-- heart-key: … -->` mark or a mention in `draft/`, `active/` or
  `queue.md`, or a state row that already filed it. At most `caps[tier]`
  new files per tier per run (`glance 5, judge 3`), taken round-robin by
  source inside a tier (`rank`).
- **One task per cause (PyAutoBrain#908).** The same warning text in several
  repos is one prompt with a `Source-key:` and a mark per key (`also`), in one
  slot; `Repos:` names the lead key's repo and where the fix lands, never every
  repo that shows it, and it closes only when every key
  is gone. While one of the repos has a prompt, the others wait for it. A
  human ties any other keys to a draft once with a `Covers-keys:` header
  (`covers_keys`): they are skipped as a known cause, take no slot, and
  `state["causes"]` counts the shifts that met them (`count_causes`), and
  they get the same 24 h grace once that draft is gone. A draft with the
  header is the human's: never closed here.
- **State.** `maintain.json` beside the old `heart_green.json` (whose rows
  are migrated once): first_seen / last_seen / filed / filed_at per key, and
  `gone_since` while a filed prompt is missing; `absent` (below) apart.
- **Re-file a lost prompt (M8, PyAutoBrain#772).** A `filed` row stops a
  re-file only while its prompt is in `draft/`/`active/` (or mentioned, or
  queued). Once it is gone the row gets `gone_since`; 24 h later, if a fresh
  read still lists the key, the row is cleared and the key filed again. The
  grace keeps a merged fix whose board row has not refreshed yet (Heart ticks
  daily) from being re-filed at once. Any new draft whose key a `complete/`
  record carries (`complete_keys`, read once per run on the first filing) names
  those records, newest month first: closed once, listed again.
- **Close a stale generated draft (M8).** A `draft/` prompt with the writer's
  marks (`generated_keys`) and a known source (`source_of`) whose source
  read is usable and whose key no fresh read CARRIES in any status
  (`_maintain.carried_keys`: a grey board row or a stale release reason is
  unknown, not fixed) is recorded in
  `state["absent"][key] = {since, path}`; a run that lists it again drops the
  entry. At 24 h absent it is closed (`close_stale`): a record in
  `complete/<YYYY>/<MM>/<stem>.md` (a one-line reason, then `## Original
  prompt` and the draft) and the draft deleted — unless `active.md` names it.
  Closing runs before filing, behind the same write guard; a source not read
  this run changes nothing. Only a caller that reads every source closes:
  the keep-Heart-green lane reads `release` alone and passes `close=False`.
- **Write guard.** Only into a Mind that is a linked worktree or not a git
  checkout (`_mind_guard`); never the shared canonical checkout. Every write
  is a NEW file (opened `x`, never overwritten) and no existing prompt is
  edited; the one removal is a stale generated draft, deleted only after its
  `complete/` record is written.

Stdlib only; it reads no network (the loaders in `_maintain` do that) and
spawns only `git rev-parse` (the guard).
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import re
import sys
from pathlib import Path

import _brief
import _green
import _maintain
from _mind_guard import in_git_checkout, is_linked_worktree
from _sizing import (  # noqa: E402 — the caller puts the faculty on sys.path
    effective_difficulty, effective_review_minutes, effective_unattended,
    normalise_repo, parse_prompt,
)

BRAIN = Path(__file__).resolve().parents[3]
STATE_NAME = _green.STATE_NAME           # maintain.json
LEGACY_STATE_NAME = _green.LEGACY_STATE_NAME  # heart_green.json, migrated once
#: New prompts per tier per run (M1): `notify` shares glance's number.
DEFAULT_CAPS = dict(_brief.MAINTENANCE_DEFAULT_CAPS)
KEY_MARK = "<!-- maint-key: {} -->"
WORK_TYPE = "maintenance"
_SOURCE_KEY_RX = re.compile(r"^Source-key:\s*(.+?)\s*$", re.M)

MAIN_CHECKOUT_HOLD = (
    "{} is a main git checkout, which may be the shared canonical Mind — the "
    "maintenance writer files only into a linked worktree (`git -C <mind> "
    "worktree add --detach <dir> origin/main`, then pass --mind <dir>) or a "
    "directory that is not a git checkout")

RECHECK = {
    "census": ("re-read the no-run census (`batch maintain --dry-run --sources census`) "
               "and the repo's `no_run.yaml`: if the entry is gone, close this draft as "
               "already fixed and stop."),
    "monitoring": ("re-read the Heart board (`batch maintain --dry-run --sources "
                   "monitoring`): if the key is absent or green, close this draft as "
                   "already fixed and stop."),
    "release": ("re-read Heart (`bin/heart_feed.py`, or `pyauto-heart readiness "
                "--json`): if the reason below is gone, close this draft as already "
                "green and stop."),
    "hygiene": ("re-read the hygiene ledger (`batch maintain --dry-run --sources "
                "hygiene`): if the key is absent from the latest day and that mode is "
                "complete, close this draft as already fixed and stop; if the mode reads "
                "partial, check the file by hand before any edit."),
    "timing": ("re-read the Heart board (`batch maintain --dry-run --sources timing`): "
               "if the key is no longer flagged (warn, slowed or red), close this draft "
               "as already back under its threshold and stop. Then confirm the slowdown "
               "is real (compare several post-merge runs, not one) before changing "
               "anything."),
    # Filed by the recovery pass (`_recovery`), one per Heart incident.
    "incident": ("run `batch incidents`: if the incident is `verified` or `retired`, close "
                 "this draft and stop. If it names a pull request that is under way, stop too. "
                 "The cause below is a first pass, not a finding: confirm it yourself."),
    # A `ci:` key the timing source files is a FAILING gate no ci_status row
    # covers (M8 rule (c)), never a slowdown: its own re-check.
    "gate": ("re-read the Heart board (`batch maintain --dry-run --sources "
             "timing,monitoring`): if the gate is no longer failing, close this draft as "
             "already fixed and stop. Then reproduce from the failing run's own log before "
             "changing anything."),
    # An over-budget target (M3b, PyAutoBrain#774): a `slow:` key, or a
    # `timing:import:` key (over budget and/or regressed), chosen by prefix.
    "slow": ("re-read the Heart board (`batch maintain --dry-run --sources timing`): if "
             "the key is gone (Heart has it back under 0.8 × its budget and no longer "
             "flags it slowed), close this draft as already fixed and stop. Then confirm "
             "where the time goes on CI runs (Heart's `run_url` rows), never on one laptop "
             "run, before changing anything."),
    "smoke": ("re-read the Heart board (`batch maintain --dry-run --sources timing`): if "
              "the `smoke:` key is gone, close this draft as already fixed and stop. Then "
              "reproduce: run the script on main under the smoke cap and read its own "
              "error before changing anything."),
    # CLI noise (M7d, PyAutoBrain#784): a `noise:` key, chosen by prefix.
    "noise": ("re-read the Heart board (`batch maintain --dry-run --sources noise`). "
              "Close this draft as already fixed only when every `Source-key:` of this "
              "prompt is gone AND its repo is fully covered: in `repos_read`, not named on the read line's \"not "
              "covered\" (missing, a leg missing, a plugin error) or \"over the top-N "
              "cut\" lists. If the repo is named there, the key's state is unknown: "
              "never close it by hand; check the repo's newest main `cli_noise.json` "
              "artifact before any edit. Then reproduce: run the named test "
              "(`first_nodeid`) with `-W default` and find the call site."),
}


# --- intake (loaded on first use: it imports the dashboard stack) -------------

def _intake():
    if "_intake" not in sys.modules:
        d = str(BRAIN / "agents" / "conductors" / "intake")
        if d not in sys.path:
            sys.path.append(d)
    import _intake  # noqa: E402
    return _intake


# --- guard, state, marks ------------------------------------------------------

def write_hold(mind: Path) -> str:
    """Why the writer may not write into `mind`, or "" (linked worktree, or
    not a git checkout)."""
    mind = Path(mind)
    if not mind.is_dir():
        return f"{mind} is not a directory"
    if in_git_checkout(mind) and not is_linked_worktree(mind):
        return MAIN_CHECKOUT_HOLD.format(mind)
    return ""


def load_state(path: Path | None) -> dict:
    """`maintain.json`, migrating `heart_green.json`'s rows (as `release`
    keys) the first time — once, so a key cleared since never comes back."""
    try:
        data = json.loads(path.read_text()) if path else {}
    except (OSError, ValueError):
        data = {}
    state = data if isinstance(data.get("keys"), dict) else {"version": 1, "keys": {}}
    if path and not state.get("migrated"):
        legacy = path.parent / LEGACY_STATE_NAME
        try:
            old = json.loads(legacy.read_text()).get("reasons") or {}
        except (OSError, ValueError, AttributeError):
            old = {}
        for k, row in old.items():
            if isinstance(row, dict):
                state["keys"].setdefault(_maintain._norm_ci(k), dict(row, source="release"))
        state["migrated"] = LEGACY_STATE_NAME
        if legacy.exists():
            state["_legacy"] = str(legacy)  # renamed on the first save, never re-read
    return state


def save_state(state: dict, path: Path | None) -> str:
    """Write the state; a legacy file migrated this run is renamed
    `heart_green.json.migrated`, so even a lost `maintain.json` cannot
    re-migrate keys cleared since."""
    legacy = state.pop("_legacy", None)
    if path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(state, indent=1, sort_keys=True) + "\n")
        if legacy and Path(legacy).exists():
            try:
                Path(legacy).replace(legacy + ".migrated")
            except OSError as exc:  # a note, never a crash: maintain.json is saved
                return (f"could not rename {legacy} to .migrated ({exc}); it is "
                        "migrated already (`migrated` is set in maintain.json)")
    return ""


def key_marked(text: str, key: str) -> bool:
    """The writer's mark, a `Source-key:` header or `_green`'s legacy mark."""
    return (KEY_MARK.format(key) in text or _green.KEY_MARK.format(key) in text
            or key in _SOURCE_KEY_RX.findall(text))


_MARK_RXS = (_SOURCE_KEY_RX,
             re.compile(re.escape(KEY_MARK).replace(r"\{\}", "(.+?)")),
             re.compile(re.escape(_green.KEY_MARK).replace(r"\{\}", "(.+?)")))


def generated_keys(text: str) -> set:
    """The keys a GENERATED prompt or its record carries: a `Source-key:`
    header line together with the writer's `<!-- maint-key -->` mark for the
    same key, or `_green`'s legacy `<!-- heart-key -->` mark (whose drafts had
    no header). A mark or header quoted in a hand-written prompt's prose alone
    never counts (PyAutoBrain#747)."""
    header = {k.strip() for k in _MARK_RXS[0].findall(text)}
    maint = {k.strip() for k in _MARK_RXS[1].findall(text)}
    legacy = {k.strip() for k in _MARK_RXS[2].findall(text)}
    return {k for k in (header & maint) | legacy if k and k != "…"}


_FILED_FROM_RX = re.compile(r"Filed from the `(\w+(?::\w+)?)` source")


def source_key_of(text: str) -> str:
    """A generated prompt's `Source-key:` header, or ""."""
    keys = _SOURCE_KEY_RX.findall(text)
    return keys[0] if keys else ""


def source_of(text: str) -> str:
    """The source a generated prompt was filed from (its "Filed from the
    `<source>` source" line, which `draft_text` writes), or "" when unknown."""
    m = _FILED_FROM_RX.search(text)
    return m.group(1) if m and _maintain.base_source(m.group(1)) in _maintain.SOURCES \
        else ""


def source_keys_of(text: str) -> list:
    """Every `Source-key:` header, in order: a noise task filed for one
    message in several repos carries one per key (PyAutoBrain#908)."""
    return list(dict.fromkeys(_SOURCE_KEY_RX.findall(text)))


_FIELD_RX = re.compile(r"^[A-Z][A-Za-z-]*:")


def covers_header(text: str) -> list | None:
    """The keys a prompt's `Covers-keys:` header names (PyAutoBrain#908), or
    None when it has no such header ([]: a header that names nothing): one
    on the header's own line, or one per `- ` line under it. A human writes it
    once, on the draft that fixes their shared cause. Only the header block
    counts (up to the first blank line after a field), never prose. A key is
    a line of its own because keys may hold spaces and commas."""
    out, fields, inside, found = [], False, False, False
    for line in text.splitlines():
        if not line.strip():
            if fields:
                break
            continue
        if _FIELD_RX.match(line):
            fields = True
            name, _, value = line.partition(":")
            inside = name.lower() == "covers-keys"
            found = found or inside
            if inside and value.strip():
                out.append(value)
        elif inside and line.lstrip().startswith(("- ", "* ")):
            out.append(line.lstrip()[2:])
        else:
            inside = False
    keys = (_maintain._norm_ci(k.strip().strip("`").strip()) for k in out)
    return list(dict.fromkeys(k for k in keys if k)) if found else None


def covers_keys(text: str) -> list:
    return covers_header(text) or []


def covering(docs: dict) -> dict:
    """{cause: path} for every key a `draft/` or `active/` prompt covers. By
    cause, so covering one repo's warning covers the same text elsewhere."""
    out: dict = {}
    for path, text in docs.items():
        for k in covers_keys(text):
            out.setdefault(_maintain.cause_of(k), path)
    return out


def known_cause(key: str, covers: dict) -> str:
    """The prompt that covers `key`, or ""."""
    return covers.get(_maintain.cause_of(key), "")


def complete_keys(mind: Path) -> dict:
    """{key: [rel, …]} — every `complete/` record carrying each generated key
    (`generated_keys`: a closed draft's folded `## Original prompt` keeps its
    header and mark), newest month first (`complete/<YYYY>/<MM>/`; inside a
    month, by name)."""
    out: dict = {}
    files = sorted((Path(mind) / "complete").glob("**/*.md"), key=lambda f: f.name)
    files.sort(key=lambda f: f.parent.as_posix(), reverse=True)  # stable: names a→z
    for f in files:
        try:
            text = f.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for k in generated_keys(text):
            out.setdefault(k, []).append(f.relative_to(mind).as_posix())
    return out


def corpus(mind: Path) -> tuple[dict, str]:
    out = {}
    for sub in ("draft", "active"):
        for f in sorted((mind / sub).glob("**/*.md")):
            out[f.relative_to(mind).as_posix()] = f.read_text(encoding="utf-8",
                                                              errors="replace")
    try:
        queue = (mind / "queue.md").read_text(encoding="utf-8")
    except OSError:
        queue = ""
    return out, queue


def mentions(needle: str, text: str) -> bool:
    """`needle` in `text` as a whole token: `ci:X` is not inside `ci:X:wf`,
    `no_run:r/a/foo` is not inside `…/foo_bar` (a trailing `.` before a
    non-word, as at a sentence end, still counts)."""
    if not needle:
        return False
    rx = r"(?<![\w])" + re.escape(needle) + r"(?![\w:/-]|\.\w)"
    return re.search(rx, text) is not None


def present_keys(raw: dict, reads: dict) -> set:
    """Every key a freshly read (ok, not stale, not partial) source lists,
    before the cross-source dedupe (`_maintain.collect_raw`)."""
    return {f.key for s, fs in raw.items() if not unusable(reads.get(s)) for f in fs}


def of_incident(text: str) -> bool:
    """A Heart incident's draft (`_recovery`). It quotes checks and scripts, and
    never stops another finding being filed by that: once started it holds its
    failing checks alone (`held_checks`)."""
    return source_key_of(text).startswith("incident:")


def active_text(mind: Path) -> str:
    path = Path(mind) / "active.md"
    return path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""


def started(path: str, active: str) -> bool:
    """Someone works on this prompt: it is in `active/`, or `active.md` claims it."""
    return path.startswith("active/") or bool(path) and re.search(
        rf"(?m)^## {re.escape(Path(path).stem)}\s*$|/{re.escape(Path(path).name)}\b",
        active) is not None


def listed(path: str, issue: str, active: str) -> tuple[bool, str]:
    """(does `active.md` list this prompt or `<repo>#<number>` as a task, its `status:`).
    Only a task's own heading, `prompt:` or `issue:` line counts, and no mention of it in
    another block. For what is said of a task: `started` decides what is held."""
    repo, _, number = issue.partition("#")
    own = ([rf"\A## {re.escape(Path(path).stem)}[ \t]*$",
            rf"^- prompt:.*(?<![\w.-]){re.escape(Path(path).name)}(?![\w-])"] if path else []) + (
        [rf"^- issue:.*/{re.escape(repo)}/issues/{re.escape(number)}(?![\w/])"] if issue else [])
    for block in re.split(r"(?m)^(?=## )", active):
        if block.startswith("## ") and any(re.search(p, block, re.M) for p in own):
            said = re.search(r"(?m)^- status:[ \t]*(.*)$", block)
            return True, said.group(1).strip() if said else ""
    return False, ""


def key_check(key: str) -> str:
    """The failing check that a finding's key names, as an incident's record spells
    it (`<project>:<script>`), or ""."""
    import _incidents  # noqa: E402 - it imports _green, which imports this module
    m = re.fullmatch(r"(?:script|test):([^/]+)/(.+)", key)
    return _incidents._check(f"{m[1]}:{m[2]}").partition("::")[0] if m else ""


def held_checks(mind: Path, docs: dict) -> dict[str, str]:
    """{failing check: prompt} of each open Heart incident whose own task is started.
    From the record and not the prompt: that is cut short, and an incident grows."""
    active = active_text(mind)
    own = {source_key_of(t).partition(":")[2]: p for p, t in docs.items()
           if of_incident(t) and started(p, active)}
    if not own:
        return {}
    import _incidents as inc  # noqa: E402
    out: dict[str, str] = {}
    try:
        records = {r[inc.KEY]: r for r in inc.parse(
            (Path(mind) / inc.JSONL).read_text(encoding="utf-8", errors="replace"))[0]}
    except OSError:
        return out
    for rec in filter(inc.is_open, records.values()):
        seen, r = [], rec
        while r and r[inc.KEY] not in seen:   # a failure that returned keeps its first task
            seen.append(r[inc.KEY])
            r = records.get(r["episode_of"])
        path = next((own[i] for i in seen if i in own), "")
        out |= {e["check"].partition("::")[0]: path for e in rec["failures"].values() if path}
    return out


def match(key: str, needles, docs: dict, queue: str) -> tuple[str, str]:
    """(how, path): `exact` (a key mark), `mentions` (a needle in a prompt),
    `queued` (the key or a needle in queue.md), or ("", "")."""
    for path, text in docs.items():
        if key_marked(text, key):
            return "exact", path
    for path, text in docs.items():
        if any(mentions(n, text) for n in needles) and not of_incident(text):
            return "mentions", path
    if any(mentions(n, queue) for n in [key, *needles]):
        return "queued", "queue.md"
    return "", ""


def unusable(read: dict | None) -> str:
    """Why a source's read may not file (or clear), or ""."""
    if not read:
        return "source not read this run"
    if not read.get("ok"):
        return f"source read failed ({read.get('why') or read.get('status') or 'no data'})"
    if read.get("partial"):
        return f"partial read ({read.get('why') or 'incomplete'}) — never filed or cleared"
    if read.get("stale"):
        return "stale read (over the 6 h rule, or a stale verdict) — never filed or cleared"
    return ""


# --- the prompt -----------------------------------------------------------------

def slug(key: str) -> str:
    return _green._slugify(key) or "finding"


def _surface_rule(f) -> str:
    """The 14.1 tier rule, for a `glance` floor only: the floor holds while the
    fix stays on the finding's own surface."""
    if f.tier_floor != "glance":
        return (f"**Tier.** `Consequence: {f.tier_floor}` is this finding's floor; "
                "never lower it.")
    repo = f.repo or "the repo"
    if f.source == "census":
        scope = (f"its own surface (`no_run.yaml` in {repo}). If your diff touches "
                 "anything other than `no_run.yaml` (the script itself, a library, a "
                 "config or a workflow)")
    elif _maintain.base_source(f.source) == "hygiene":
        surface = ", ".join(f"`{p}`" for p in f.paths) or "the file the key names"
        scope = (f"its own surface (the file the key names, {surface} in {repo}: a text, "
                 "comment or documentation edit). If your diff touches any other file, "
                 "or changes what the code does")
        if f.key.startswith("escapes:"):
            scope += (", or changes any string that is not a docstring or a comment (a "
                      "plot label, a format string, a regex — any string literal the code "
                      "uses at runtime: fixing its escapes changes runtime output)")
    elif f.key.startswith("ci:"):
        scope = (f"its own surface (the code the red workflow runs in {repo}), which "
                 "excludes `.github/workflows/`, dependency pins and public names. If "
                 "your diff touches any of those, or another repo")
    else:
        surface = ", ".join(f"`{p}`" for p in f.paths) or "the failing check named above"
        scope = f"its own surface ({surface} in {repo}). If your diff touches anything else"
    return (f"**Tier rule (Phase 14.1).** `Consequence: glance` is this finding's floor "
            f"and holds only while the fix stays on {scope}, raise `Consequence:` to "
            "`judge` before shipping and say why in the PR; never lower it.")


def _priority(f) -> str:
    """The finding's own priority: `high` for a red one, else `normal`. The
    writer ranks by it (`rank`); the prompt carries it capped (`prompt_priority`)."""
    ev = f.evidence or {}
    return "high" if "red" in (ev.get("severity"), ev.get("status")) else "normal"


#: A generated prompt's highest `Priority:` (PyAutoBrain#747). Agent-generated
#: maintenance is Homeostasis's queue, shown on the Brain board; `high` would
#: put it at the top of the human's Start here, so it is capped here.
PRIORITY_CAP = "normal"
_PRIORITY_ORDER = ("low", "normal", "high")


def prompt_priority(f) -> str:
    """The `Priority:` a generated prompt carries: the finding's own
    (`_priority`), at most `PRIORITY_CAP`."""
    own = _priority(f)
    if _PRIORITY_ORDER.index(own) > _PRIORITY_ORDER.index(PRIORITY_CAP):
        return PRIORITY_CAP
    return own


def action_of(f) -> str:
    """The finding's action sentence: its evidence's own `action`, or for a
    judge census SLOW row the census action (retime against the real cap;
    speed evidence is CI, M1), for a glance one the marker removal alone (M2b)."""
    ev = f.evidence or {}
    if ev.get("action"):
        return str(ev["action"])
    if f.source == "census" and f.tier_floor == "judge" and ev.get("marker") == "SLOW":
        return _maintain.CENSUS_ACTION
    if f.source == "census" and f.tier_floor == "glance" and ev.get("marker") == "SLOW":
        return _maintain.CENSUS_GLANCE_ACTION
    return ""


def fix_repo(f) -> str:
    """The repo a noise finding's fix lands in: the library that owns the call
    site when it is known, else the repo whose tests showed it."""
    return str((f.evidence or {}).get("path_repo") or "") or f.repo


def repos_of(f, also=()) -> list[str]:
    """The repos a prompt's `Repos:` lists, the lead key's first, then where
    the fix lands: never every repo that shows the finding."""
    owner = str((f.evidence or {}).get("path_repo") or "") if f.source == "noise" else ""
    return [r for r in dict.fromkeys([f.repo, owner, *map(fix_repo, also)]) if r]


def lead_of(group: list):
    """The finding a group is filed as: one seen in the repo its fix lands in,
    else the first (rank order)."""
    return next((f for f in group if fix_repo(f) == f.repo), group[0])


def _for_chat(group: list, mind: Path) -> str:
    """Why no shift can finish the group's one prompt (`_brief.mind_refusal`), or ""."""
    f = lead_of(group)
    return _brief.mind_refusal(repos_of(f, [g for g in group if g is not f]), f.paths, mind)


GROUP_WITNESS = ("every `Source-key:` of this prompt is absent from the next `main` run's "
                 "`cli_noise.json` of its own repo (Heart's `performance.noise` block, with "
                 "that repo read and not over the published cut); the PR's own CI leg's "
                 "`cli_noise.json` is the proof")


def _title_text(text: str, limit: int = 90) -> str:
    """`text` cut to a title at the end of a word, marked where it was cut."""
    text = " ".join(str(text).split())
    if len(text) <= limit:
        return text
    return text[:limit].rsplit(" ", 1)[0].rstrip(" .,;:([—-") + "…"


def draft_text(f, read: dict, today: str, *, target: str, lane: str,
               difficulty: str, unattended: str, review_minutes,
               closed_as=(), also=()) -> str:
    """The prompt. `also`: the other findings of the same cause it covers (one
    warning text in several repos), each with its own header and mark, so the
    draft closes only once every key is gone. `Repos:` names the lead key's
    repo and where the fix lands, not every repo that shows it."""
    ev = f.evidence or {}
    lead = "Heart green" if f.source == "release" else "Maintenance"
    title = f"{lead}: {_title_text(ev.get('text') or f.summary)}"
    head = [f"# {title}", "", f"Type: {WORK_TYPE}", f"Target: {target}"]
    owner = str(ev.get("path_repo") or "") if f.source == "noise" else ""
    repos = [f"- {r}" for r in repos_of(f, also)]
    repos = ["Repos:", *repos] if repos else []
    head += [] if also else repos
    head += [f"Difficulty: {difficulty}", "Autonomy: supervised",
             f"Priority: {prompt_priority(f)}", "Status: draft", f"Filed: {today}",
             f"Consequence: {f.tier_floor}",
             f"Witness: {GROUP_WITNESS if also else f.witness}",
             f"Review-minutes: {review_minutes}", f"Lane: {lane}",
             f"Unattended: {unattended}", f"Source-key: {f.key}"]
    if also:   # the long lists last: header readers stop after 30 lines
        head += repos + [f"Source-key: {g.key}" for g in also]
    when = read.get("age_hours")
    read_line = (f"Filed from the `{f.source}` source ({read.get('source') or '?'}, "
                 + ("age unknown" if when is None else f"{when:.1f} h old") + ").")
    body = [f"**Re-check first.** {read_line} Before any work, "
            + RECHECK.get("noise" if f.key.startswith("noise:")
                          else "smoke" if f.key.startswith("smoke:")
                          else "gate" if f.source == "timing" and f.key.startswith("ci:")
                          else "slow" if f.source == "timing" and f.key.startswith(
                              ("slow:", "timing:import:"))
                          else _maintain.base_source(f.source),
                          "re-read the source; if the finding is gone, stop."),
            "", f"Finding (`{f.source}`, key `{f.key}`):", f"> {f.summary}", ""]
    if also:
        body += [f"**One message, {len(also) + 1} repos.** The same text is reported by "
                 "each repo below, so this is one task (PyAutoBrain#908). Re-check every "
                 "key; it is done only when all of them are gone.", ""]
        body += [f"- `{g.repo}`: first seen in "
                 f"`{(g.evidence or {}).get('first_nodeid') or '?'}`" for g in (f, *also)]
        body += [""]
    if closed_as:  # M8: complete/ records carry the key, yet it is listed again
        named = ", ".join(f"`{r}`" for r in closed_as[:3]) + (
            f" +{len(closed_as) - 3} more" if len(closed_as) > 3 else "")
        body += [f"Previously filed and closed as {named}; the key is listed again — "
                 f"read {'that record' if len(closed_as) == 1 else 'those records'} "
                 "before starting. If one of them merged a fix, the problem is still there "
                 "after it: say what that fix missed.", ""]
    if f.source == "release":
        body += [f"Heart reason ({ev.get('severity')}, verbatim):", f"> {ev.get('text')}",
                 "", f"Rule `{ev.get('rule')}` → fixable-dev: {ev.get('action')}.", ""]
    elif action_of(f):
        action = action_of(f)
        body += [f"**Action.** {action[:1].upper()}{action[1:]}.", ""]
    if f.source == "noise" and owner and owner != f.repo:
        body += [f"**Owning library.** The call site is in `{owner}` (`{ev.get('module')}`), "
                 f"not in `{f.repo}`, whose tests only observe it: the fix lands in "
                 f"`{owner}`. `{f.repo}`'s next `main` run is still the witness.", ""]
    body += ["Evidence:", "```json",
             json.dumps(ev, indent=1, sort_keys=True, default=str)[:3000], "```", ""]
    if f.paths:
        body += ["Paths: " + ", ".join(f"`{p}`" for p in f.paths), ""]
    body += [_surface_rule(f), "",
             "Never: release, rehearse, dispatch a release or build workflow, force, or "
             "add a quarantine entry. A fix in a repo whose `main` CI is red needs the "
             "human's corrective exception to ship (AUTONOMY.md).", "",
             *(KEY_MARK.format(g.key) for g in (f, *also)),
             f"<!-- filed {today} by the maintenance writer (PyAutoBrain#733) -->"]
    return "\n".join(head) + "\n\n" + "\n".join(body) + "\n"


#: Hashed-name candidates tried before a finding is skipped (`draft_name`).
NAME_TRIES = 100


def stem_taken(mind: Path, name: str, key: str) -> bool:
    """True when a file named `name` blocks a new draft of `key`
    (PyAutoBrain#785): any record under `complete/` (whoever owns it — a
    re-filed key's close would land on its own old record too), or a prompt
    under `draft/` or `active/` that another key owns. Ownership is
    `generated_keys` (header + mark, or the legacy mark); a file with no
    readable key counts as another key's. (A prompt `key` owns in `draft/`
    or `active/` never reaches here: the dedupe skips the finding.)"""
    mind = Path(mind)
    if any((mind / "complete").glob(f"**/{name}")):
        return True
    for sub in ("draft", "active"):
        for hit in (mind / sub).glob(f"**/{name}"):
            try:
                text = hit.read_text(encoding="utf-8", errors="replace")
            except OSError:
                return True
            if key not in generated_keys(text):
                return True
    return False


def draft_name(mind: Path, folder: str, key: str) -> str:
    """The new draft's rel path: `<folder>/maint_<slug>.md`, else
    `maint_<slug>_<sha1(key)[:8]>.md`, else `…_<h>_2.md`, `_3`, … — the first
    that neither exists nor is `stem_taken`; "" after `NAME_TRIES`."""
    mind = Path(mind)
    base = f"maint_{slug(key)}"
    h = hashlib.sha1(key.encode()).hexdigest()[:8]
    names = [f"{base}.md", f"{base}_{h}.md"] + \
        [f"{base}_{h}_{n}.md" for n in range(2, NAME_TRIES + 1)]
    for name in names:
        rel = f"{folder}/{name}"
        if not (mind / rel).exists() and not stem_taken(mind, name, key):
            return rel
    return ""


def classify(f, read: dict, mind: Path, today: str, closed_as=(), also=()) -> dict:
    """Intake + sizing for one finding: {rel, text, target, lane, difficulty,
    unattended, refusal}. Never writes. `closed_as` (the `complete/` records
    carrying the key) adds the re-file pointer line to the draft. The name is
    `draft_name`'s: the plain form unless a `complete/` record or another
    key's prompt holds it (`stem_taken`)."""
    target0 = normalise_repo(f.repo) if f.repo else "workspaces"
    probe = draft_text(f, read, today, target=target0, lane=f.lane or "any", also=also,
                       difficulty="medium", unattended="never", review_minutes=10)
    # Intake reads the probe with no Lane/Difficulty/Unattended of its own: the
    # finding's lane is the explicit one, the rest are sizing's.
    probe_in = re.sub(r"^(Lane|Difficulty|Unattended|Review-minutes):.*\n", "", probe,
                      flags=re.M)
    dec = _intake().analyse(probe_in, f"maintain:{f.key}", lane=f.lane or None)
    if dec.get("lane_refusal"):
        return {"refusal": f"intake lane refusal: {dec['lane_refusal'][:120]}"}
    work_type = dec["work_type"] if dec.get("classification_confidence") != "low" \
        else WORK_TYPE
    target = dec["target"] if dec.get("target_source") == "declared" else target0
    lane = dec["lane"]
    rel = draft_name(mind, f"draft/{work_type}/{target}", f.key)
    if not rel:
        return {"refusal": f"no free name for maint_{slug(f.key)} after "
                           f"{NAME_TRIES} tries — not filed"}
    text = draft_text(f, read, today, target=target, lane=lane, difficulty="medium",
                      unattended="never", review_minutes=10, also=also)
    level, grade, minutes = size(text, mind / rel, mind, f.tier_floor,
                                 repos={normalise_repo(fix_repo(g))
                                        for g in (f, *also)} if also else ())
    if _maintain.needs_ral_reason(f):
        grade = "never"  # RAL or a human: never one unattended run (M1)
    text = draft_text(f, read, today, target=target, lane=lane, difficulty=level,
                      unattended=grade, review_minutes=minutes, closed_as=closed_as,
                      also=also)
    return {"rel": rel, "text": text, "target": target, "lane": lane,
            "work_type": work_type, "difficulty": level, "unattended": grade,
            "refusal": ""}


def size_probe(text: str) -> str:
    """The part of a generated draft sizing reads (M1): its header (title,
    Type, Target, Repos …), the finding's summary, its action and `Paths:`.
    The re-check paragraph, the evidence JSON, the tier rule, the `Never:`
    line and the marks are the writer's boilerplate and never count."""
    head, _, body = text.partition("\n\n")
    keep, lines = [head], body.splitlines()
    for i, ln in enumerate(lines):
        if ln.startswith("> ") and i and lines[i - 1].startswith("Finding ("):
            keep.append(ln[2:])
        elif ln.startswith(("**Action.**", "Paths: ", "Rule `")):
            keep.append(ln)
    return "\n\n".join(keep) + "\n"


def size(text: str, path: Path, mind: Path, tier: str, repos=()) -> tuple[str, str, int]:
    """(Difficulty, Unattended, Review-minutes) sizing gives a generated
    draft, read from its `size_probe` with no declared grade of its own.
    `repos`: where a group's fix lands, so one needed in several repos is
    never sized as one."""
    p = parse_prompt(path, mind, text=size_probe(text))
    if repos:
        p["repos"] = sorted(repos)
    p.update(declared_difficulty=None, declared_unattended=None,
             unknown_unattended=None, declared_review_minutes=None)
    level, _score, factors, derived = effective_difficulty(p)
    grade = effective_unattended(p, level, factors, derived)[0]
    return level, grade, effective_review_minutes(p, tier, level)[0]


# --- the writer -----------------------------------------------------------------

TIER_ORDER = ("notify", "glance", "judge")


def round_robin(groups: list[list]) -> list:
    """The groups' items interleaved: the first of each, then the second of
    each, and so on (an empty group drops out)."""
    out, i = [], 0
    while any(i < len(g) for g in groups):
        out += [g[i] for g in groups if i < len(g)]
        i += 1
    return out


def rank(findings) -> list:
    """The order the writer files in, so `batch maintain --file` and the
    maintenance brief agree on what each tier's cap takes: tier (cheapest
    first: glance before judge); inside a tier the sources are interleaved
    round-robin in `_maintain.SOURCES` order (census, monitoring, release,
    hygiene, timing), so twenty census rows cannot crowd out timing (M1);
    inside a source, priority (a red finding first), then the finding's own
    place in the list (Heart's order is kept)."""
    tiers = {t: i for i, t in enumerate(TIER_ORDER)}
    srcs = list(_maintain.SOURCES)
    out = []
    for tier in sorted({f.tier_floor for f in findings}, key=lambda t: tiers.get(t, 9)):
        by_src: dict = {}
        for i, f in enumerate(findings):
            if f.tier_floor == tier:
                by_src.setdefault(_maintain.base_source(f.source), []).append((i, f))
        order = sorted(by_src, key=lambda s: (srcs.index(s) if s in srcs else 9, s))
        out += round_robin([[f for _i, f in sorted(
            by_src[s], key=lambda ix: (0 if _priority(ix[1]) == "high" else 1, ix[0]))]
            for s in order])
    return out


def caps_of(cap) -> dict:
    """A cap as {tier: n}: a dict (missing tiers keep `DEFAULT_CAPS`), or an
    int, which applies to every tier (old callers, a bare `cap: 8`)."""
    if isinstance(cap, dict):
        return {**DEFAULT_CAPS, **cap}
    return {t: int(cap) for t in TIER_ORDER}


#: M8 (PyAutoBrain#772): how long a generated draft's key must be absent from
#: fresh reads of its source before the draft is closed, and how long a filed
#: prompt must be gone before its key is filed again. Heart ticks daily, so a
#: merged fix's board row may take a day to clear: one day.
GRACE = _dt.timedelta(hours=24)
_STAMP_FMT = "%Y-%m-%dT%H:%MZ"


def _stamp_time(stamp) -> _dt.datetime | None:
    """A state stamp (`2026-11-29T08:00Z`) as an aware time, or None."""
    try:
        return _dt.datetime.strptime(str(stamp), _STAMP_FMT).replace(
            tzinfo=_dt.timezone.utc)
    except ValueError:
        return None


def close_record(mind: Path, rel: str, keys, now) -> str:
    """Where a closed draft's record goes: `complete/<YYYY>/<MM>/<stem>.md`,
    or, when that name is taken, `<stem>_<sha1(key)[:8]>.md` — never an
    existing file (filing avoids another key's name, `stem_taken`; this only
    refuses to overwrite). "" when both are taken."""
    stem = Path(rel).stem
    base = f"complete/{now:%Y}/{now:%m}/{stem}"
    for cand in (f"{base}.md",
                 f"{base}_{hashlib.sha1(sorted(keys)[0].encode()).hexdigest()[:8]}.md"):
        if not (Path(mind) / cand).exists():
            return cand
    return ""


def close_stale(mind: Path, reads: dict, carried: set, state: dict, now, *,
                write: bool = True) -> dict:
    """Rule (b), M8: close the generated drafts whose key a fresh, complete
    read of their own source has not listed for `GRACE`.

    A candidate is a `draft/` prompt with the writer's marks
    (`generated_keys`) and a known source (`source_of`); a legacy draft with
    no "Filed from" line is never one. Its key is absent only when that
    source's read is usable (`unusable` is "") and the key is not in
    `carried` (every key a fresh read carries in any status,
    `_maintain.carried_keys`; at least the listed `present`) nor one the
    timing read cannot know (`_maintain.read_carries`: a `slow:` or
    `timing:import:` key of a budget-incomplete repo, any `slow:` key on a
    pre-M3a board, M3b); then
    `state["absent"][key]` records `{since, path}`. A listed key drops its
    entry, so a reappearance resets the clock; a source not read this run
    changes nothing. At `GRACE` the draft is closed unless `active.md`
    mentions its path, file name or stem (kept: claimed). Closing writes the
    record (`close_record`, opened `x`) — the reason line, `## Original
    prompt` and the draft text, so the header and mark survive for
    `complete_keys` — then deletes the draft. `write=False` (a preview)
    lists what would close and touches no file; the caller does not save
    the state then.

    Returns {closed: [{key, path, record, reason}], kept: [{key, source,
    reason}]}. The caller has passed the write guard."""
    mind = Path(mind)
    stamp, today = now.strftime(_STAMP_FMT), now.date().isoformat()
    absent = state.setdefault("absent", {})
    try:
        active = (mind / "active.md").read_text(encoding="utf-8", errors="replace")
    except OSError:
        active = ""
    out: dict = {"closed": [], "kept": []}
    on_drafts = set()
    for f in sorted((mind / "draft").glob("**/*.md")):
        text = f.read_text(encoding="utf-8", errors="replace")
        keys, src = sorted(generated_keys(text)), source_of(text)
        if not keys or not src or covers_header(text) is not None:
            continue   # a human made this draft the home of a cause: theirs to close
        rel = f.relative_to(mind).as_posix()
        on_drafts.update(keys)
        due = True
        for k in keys:
            if k in carried or _maintain.read_carries(k, reads):
                absent.pop(k, None)
                due = False
            elif unusable(reads.get(src)):
                due = False   # unread, stale or partial: proves nothing either way
            elif not isinstance(absent.get(k), dict) or \
                    _stamp_time(absent[k].get("since")) is None:
                absent[k] = {"since": stamp, "path": rel}
                due = False
            else:
                absent[k]["path"] = rel
                due = due and now - _stamp_time(absent[k]["since"]) >= GRACE
        if not due:
            continue
        since = min(absent[k]["since"] for k in keys)
        if any(mentions(n, active) for n in (rel, f.name, f.stem)):
            out["kept"] += [{"key": k, "source": src,
                             "reason": f"absent from {src} since {since}, but claimed in "
                                       f"active.md ({rel}) — not closed"} for k in keys]
            continue
        reason = (f"Closed by the maintenance writer on {today}: {', '.join(keys)} absent "
                  f"from {src} since {since} (fresh reads; no fix recorded).")
        record = close_record(mind, rel, keys, now)
        if not record:
            out["kept"] += [{"key": k, "source": src, "reason": f"absent from {src} since "
                             f"{since}, but its complete/ record names are taken — "
                             "never overwritten, not closed"} for k in keys]
            continue
        if write:
            dest = mind / record
            dest.parent.mkdir(parents=True, exist_ok=True)
            with open(dest, "x", encoding="utf-8") as fh:
                fh.write(f"{reason}\n\n## Original prompt\n\n{text}")
            f.unlink()
            for k in keys:
                absent.pop(k, None)
        out["closed"] += [{"key": k, "path": rel, "record": record, "reason": reason}
                          for k in keys]
    for k in [k for k in absent if k not in on_drafts]:
        del absent[k]   # its draft is gone (closed, claimed or removed by hand)
    return out


def known_line(r: dict) -> str:
    """One covering prompt as the brief and the CLI print it."""
    line = f"{r['path']}: {len(r['keys'])} finding(s) wait for it; met in {r['shifts']} shift(s)"
    line += f" since {r['first']}" if r["first"] else ""
    if r["empty"]:
        line += "; its `Covers-keys:` names no key (one `- ` line each, no blank line)"
    elif r["unlisted"]:
        line += ("; not listed now, so fixed or mistyped: " if r["all_read"] else
                 "; not seen in this run's reads: ") + ", ".join(r["unlisted"])
    return line


def count_causes(state: dict, met: dict, docs: dict, shift: str, today: str,
                 listed=(), reads=None) -> list:
    """Record in `state["causes"]` that `shift` met each known cause, once per
    shift however often its brief is rebuilt, and return the run's rows. Rows
    are kept by the prompt's file name, which survives `draft/` → `active/`; a
    row goes when its prompt has left both. Every prompt with the header gives
    a row, with the keys no read lists now (`unlisted`). They are fixed or
    mistyped only when every source was read whole (`all_read`); a key a read
    could not know (`_maintain.read_carries`) is left out."""
    reads = reads or {}
    whole = {_maintain.base_source(s) for s in reads} >= set(_maintain.SOURCES) \
        and not any(unusable(r) for r in reads.values())
    causes = state.get("causes") if isinstance(state.get("causes"), dict) else {}
    open_ = {Path(p).name for p in docs}
    causes = {n: r for n, r in causes.items() if n in open_ and isinstance(r, dict)}
    out = []
    causes_now = {_maintain.cause_of(k) for k in listed}
    heads = {p: k for p, t in docs.items() if (k := covers_header(t)) is not None}
    for path in sorted(heads):
        keys = met.get(path, [])
        name = Path(path).name
        row = causes.get(name) or {}
        shifts = row.get("shifts") if isinstance(row.get("shifts"), list) else []
        if shift and keys:
            shifts = [*shifts, *([shift] if shift not in shifts else [])]
            causes[name] = {"path": path, "first": row.get("first") or today, "last": today,
                            "shifts": shifts, "keys": sorted(keys)}
        out.append({"path": path, "keys": sorted(keys), "shifts": len(shifts),
                    "first": row.get("first") or (today if shift and keys else ""),
                    "unlisted": [k for k in heads[path]
                                 if _maintain.cause_of(k) not in causes_now
                                 and not _maintain.read_carries(k, reads)],
                    "all_read": whole,
                    "empty": not heads[path]})
    if causes:
        state["causes"] = causes
    else:
        state.pop("causes", None)
    return out


def file_findings(findings, reads: dict, mind: Path, *, cap=None, total_cap=None,
                  state_path: Path | None = None, now=None, guard: bool = True,
                  only=None, needles: dict | None = None,
                  present: set | None = None, carried: set | None = None,
                  close: bool = True, shift: str = "", settled: dict | None = None,
                  order: dict | None = None) -> dict:
    """File at most `cap[tier]` new prompts per tier for `findings` (every
    finding the reads listed). `cap` is {tier: n} (default `DEFAULT_CAPS`),
    or an int that applies to every tier. `total_cap`, when given, also
    bounds the run's filings across all tiers (the keep-Heart-green lane's
    cap is a total: at most that many drafts per brief). `reads` maps a
    source name to its read ({ok, stale, partial, …}).

    `only` (keys) limits which findings may be filed — the keep-Heart-green
    lane passes the ones its own dedupe left — while every finding still
    counts as listed for clearing. `needles` maps a key to the strings whose
    mention counts as covered (default: the key). `guard=False` is for a
    caller that already refused anything but a linked worktree
    (`_batch.write_hold`). `present` is every key the fresh sources list
    before the cross-source dedupe (`present_keys`); default, the keys of
    `findings` from fresh sources.

    Before filing, the stale generated drafts are closed (`close_stale`,
    rule (b) of M8), so nothing closed is filed or named this run: those
    whose key is absent from `carried` (every key a fresh read carries in
    any status, `_maintain.carried_keys`; default `present`). `close=False`
    is for a caller that reads one source only (the keep-Heart-green lane):
    it cannot see another source still carrying a key, so it closes nothing. A filed
    key whose prompt has left `draft/`/`active/` is filed again once it has
    been gone `GRACE` and a fresh read still lists it (rule (a)).

    One task per cause (PyAutoBrain#908). Findings of one cause
    (`_maintain.cause_of`: a warning text in several repos) are filed as one
    prompt, in one slot, and wait together while any of them already has a
    prompt. A finding whose cause a `Covers-keys:` header names (`covering`)
    is a known cause: skipped, spending no slot, the prompt never edited.
    `shift` (a brief's slot) counts the shifts that met each cause, in
    `state["causes"]`; without it nothing is counted.

    A finding its cause's record closed after the reading that lists it is not
    filed until a newer reading (`settled`, default
    `_closings.recently_closed`).

    A finding that no shift can fix, because it edits PyAutoMind
    (`_brief.mind_refusal`), is filed after the others and outside `cap`, up to
    the same number per tier again; its row has `chat`, why. Under `total_cap`
    (the keep-Heart-green lane) nothing is set apart.

    `order` (`_turns.policy`) gives the `judge` slots to the longest-waiting
    kinds; None keeps `rank`'s order.

    Returns {known: [{path, keys, shifts, first}], filed: [{key, also, path, tier, unattended, difficulty, lane,
    refiled_from?, chat?}], skipped: [{key, source, reason}], cleared: [keys],
    closed: [{key, path, record, reason}], hold}."""
    mind = Path(mind)
    now = now or _dt.datetime.now(_dt.timezone.utc)
    stamp, today = now.strftime("%Y-%m-%dT%H:%MZ"), now.date().isoformat()
    caps = caps_of(DEFAULT_CAPS if cap is None else cap)
    res = {"filed": [], "skipped": [], "cleared": [], "closed": [], "hold": "",
           "cap": _brief.caps_text(caps), "caps": caps, "notes": [], "known": []}
    hold = write_hold(mind) if guard else ""
    if hold:
        res["hold"] = hold
        res["skipped"] = [{"key": f.key, "source": f.source, "reason": "write refused: " + hold}
                          for f in findings]
        return res
    state = load_state(state_path)
    fresh = {s for s, r in reads.items() if not unusable(r)}
    if present is None:
        present = {f.key for f in findings if f.source in fresh}
    for key, row in list(state["keys"].items()):
        if row.get("source", "release") in fresh and key not in present:
            del state["keys"][key]
            res["cleared"].append(key)
    if close:
        shut = close_stale(mind, reads, present | (carried or set()), state, now)
        res["closed"], res["skipped"] = shut["closed"], res["skipped"] + shut["kept"]
    docs, queue = corpus(mind)
    started_for = held_checks(mind, docs)
    records = None   # complete_keys(mind), built on the run's first filing
    covers = covering(docs)
    if settled is None:
        import _closings  # noqa: E402 — it reads local git; this module spawns nothing
        settled = _closings.recently_closed(findings, reads, mind, now)
    met: dict = {}   # covering prompt -> the keys it spared this run
    groups: dict = {}
    for f in rank(findings):
        if only is None or f.key in only:
            group = groups.setdefault(_maintain.cause_of(f.key), {})
            group.setdefault(f.key, f)

    def skip(f, reason):
        res["skipped"].append({"key": f.key, "source": f.source, "reason": reason})

    waiting = []   # the groups that may be filed, in `rank`'s order
    for group in (list(g.values()) for g in groups.values()):
        ready, held = [], ""
        for f in group:
            read = reads.get(f.source)
            why = unusable(read)
            if why:
                skip(f, why)
                continue
            if f.stale:
                skip(f, "stale finding (Heart marks its row not fresh) — never filed")
                continue
            human = _maintain.human_only_reason(f)
            if human:
                skip(f, human)
                continue
            row = state["keys"].setdefault(f.key, {"first_seen": stamp})
            row.update(last_seen=stamp, source=f.source, summary=f.summary[:160])
            how, path = match(f.key, (needles or {}).get(f.key) or [f.key], docs, queue)
            if key_check(f.key) in started_for:
                how, path = "held", started_for[key_check(f.key)]
            if how == "" and row.get("known") and not known_cause(f.key, covers):
                # Its draft has just gone, most likely fixed: the same `GRACE`.
                row.setdefault("filed", row["known"])
                row.setdefault("filed_at", today)
                row.pop("known")
            if how == "" and row.get("filed"):
                # Rule (a), M8: the prompt is gone. After `GRACE` the key is filed
                # again; until then the row still holds it.
                gone = _stamp_time(row.get("gone_since"))
                if gone is None:
                    row["gone_since"], gone = stamp, now
                if now - gone >= GRACE:
                    for k in ("filed", "filed_at", "gone_since"):
                        row.pop(k, None)
            if how == "exact":
                row.pop("gone_since", None)
            cause = known_cause(f.key, covers)
            if cause:
                row["known"] = cause
                row.pop("gone_since", None)
                met.setdefault(cause, []).append(f.key)
                skip(f, f"known cause, waits for {cause}")
                continue
            if how == "held":
                reason = f"held by {path}, which is under way — not filed"
            elif how == "exact":
                reason = f"existing {path}"
            elif how == "mentions":
                reason = f"mentioned by {path} — not filed (check it covers this)"
            elif how == "queued":
                reason = "already named in queue.md — not filed; the planner ranks it"
            elif row.get("filed") in docs:   # only its `Covers-keys:` line went
                reason = (f"{row['filed']} no longer covers it; filed after 24 h if still "
                          "listed")
            elif row.get("filed"):
                reason = (f"filed {row.get('filed_at')} as {row['filed']}, since left the "
                          "backlog while the source still lists it — prompt gone since "
                          f"{row.get('gone_since')}; re-filed after 24 h if still listed")
            elif f.key in settled:
                reason = settled[f.key]
            else:
                ready.append(f)
                continue
            if how in ("", "exact") and reason != settled.get(f.key):   # a bare mention is not the cause's task
                held = held or f"{f.key}: {reason}"
            skip(f, reason)
        if held:   # one cause, one task: the rest wait for the one it has
            for f in ready:
                skip(f, f"same message as {held}")
            continue
        if ready:
            waiting.append(ready)
    # What no shift can fix is filed too, but after the rest and by a count of its own: a
    # slot it took would be one the brief cannot use.
    chat = {} if total_cap is not None else {
        lead_of(g).key: why for g in waiting if (why := _for_chat(g, mind))}
    waiting.sort(key=lambda g: lead_of(g).key in chat)
    per_tier: dict = {}   # {(tier, for a chat): filed}
    slots: dict = {False: {}, True: {}}   # {for a chat: {kind: judge slots given}}
    while waiting:
        i, apart = 0, lead_of(waiting[0]).key in chat
        if (order and lead_of(waiting[0]).tier_floor == "judge"
                and per_tier.get(("judge", apart), 0) < caps.get("judge", 0)):
            import _turns  # noqa: E402
            judged = [n for n, g in enumerate(waiting) if lead_of(g).tier_floor == "judge"
                      and (lead_of(g).key in chat) == apart]
            i = judged[_turns.next_turn(
                [[lead_of(waiting[n]).key, *(g.key for g in waiting[n])] for n in judged],
                order, slots[apart])]
        ready = waiting.pop(i)
        f = lead_of(ready)
        also = [g for g in ready if g is not f]
        refusal = ""
        if total_cap is not None and len(res["filed"]) >= total_cap:
            refusal = f"deferred — cap {total_cap} reached; next run"
        elif per_tier.get((f.tier_floor, apart), 0) >= (n := caps.get(f.tier_floor, 0)):
            refusal = (f"deferred — {n} {f.tier_floor} task(s) for a chat filed this run"
                       if apart else f"deferred — {f.tier_floor} cap {n} reached") + "; next run"
        else:
            if records is None:
                records = complete_keys(mind)
            closed_as = list(dict.fromkeys(r for g in (f, *also)
                                           for r in records.get(g.key) or []))
            c = classify(f, reads.get(f.source), mind, today, closed_as, also)
            refusal = c["refusal"]
            dest = mind / c.get("rel", "")
            if not refusal and dest.exists():
                refusal = f"{c['rel']} already exists — never overwritten"
        if refusal:
            for g in ready:
                skip(g, refusal)
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        with open(dest, "x", encoding="utf-8") as fh:
            fh.write(c["text"])
        for g in ready:
            state["keys"][g.key].update(filed=c["rel"], filed_at=today, tier=f.tier_floor)
        for g in also:
            skip(g, f"same message as {f.key}: filed together as {c['rel']}")
        per_tier[f.tier_floor, apart] = per_tier.get((f.tier_floor, apart), 0) + 1
        if order and f.tier_floor == "judge":
            given, k = slots[apart], _turns.kind(f.key)
            given[k] = given.get(k, 0) + 1
        res["filed"].append({"key": f.key, "path": c["rel"], "tier": f.tier_floor,
                             "unattended": c["unattended"],
                             "difficulty": c["difficulty"], "lane": c["lane"],
                             **({"also": [g.key for g in also]} if also else {}),
                             **({"refiled_from": closed_as[0]} if closed_as else {}),
                             **({"chat": chat[f.key]} if apart else {})})
    res["known"] = count_causes(state, met, docs, shift, today,
                                {f.key for f in findings} | present | (carried or set()),
                                reads)
    note = save_state(state, state_path)
    if note:
        res["notes"].append(note)
    return res


# --- the one-off regrade (M1, PyAutoBrain#770) -----------------------------------

_EVIDENCE_RX = re.compile(r"^Evidence:\n```json\n(.*?)\n```", re.M | re.S)
_FINDING_RX = re.compile(r"^Finding \(.*\n> (.*)$", re.M)
_UNATTENDED_NEVER_RX = re.compile(r"^Unattended: never[ \t]*$", re.M)


def _draft_finding(text: str, key: str):
    """The finding a generated draft was filed from, as far as
    `needs_ral_reason` reads it: its summary and its evidence block (a block
    the writer cut at 3000 characters is read as text)."""
    m = _EVIDENCE_RX.search(text)
    raw = m.group(1) if m else ""
    try:
        ev = json.loads(raw) if raw else {}
    except ValueError:
        ev = {"text": raw}
    s = _FINDING_RX.search(text)
    return _maintain.Finding(key=key, source=source_of(text), repo="", paths=[],
                             summary=s.group(1) if s else "", witness="",
                             tier_floor="judge", lane="",
                             evidence=ev if isinstance(ev, dict) else {"text": raw})


def regrade(mind: Path, *, write: bool = False) -> dict:
    """Re-grade the generated `judge` drafts stamped `Unattended: never` under
    the M1 rule. A draft counts only with a `Source-key:` header, the
    writer's `<!-- maint-key -->` mark for it, `Consequence: judge` and
    `Unattended: never`. Its grade is recomputed: `never` while it needs RAL
    or a human (`_maintain.needs_ral_reason`), else sizing's grade from its
    `size_probe`. A dry run (the default) lists what would change; `write`
    rewrites only the `Unattended:` line, and only in a Mind `write_hold`
    allows (a linked worktree or not a git checkout).

    Returns {change: [{path, key, to}], keep: [{path, key, why}], hold}."""
    mind = Path(mind)
    res = {"change": [], "keep": [], "hold": "", "write": write}
    if write:
        res["hold"] = write_hold(mind)
        if res["hold"]:
            return res
    for f in sorted((mind / "draft").glob("**/*.md")):
        text = f.read_text(encoding="utf-8", errors="replace")
        key = source_key_of(text)
        if not key or key not in generated_keys(text):
            continue
        hdr = parse_prompt(f, mind, text=text)
        if hdr.get("declared_consequence") != "judge" or \
                not _UNATTENDED_NEVER_RX.search(text):
            continue
        rel = f.relative_to(mind).as_posix()
        why = _maintain.needs_ral_reason(_draft_finding(text, key))
        if why:
            res["keep"].append({"path": rel, "key": key, "why": "needs RAL or a human: " + why})
            continue
        grade = size(text, f, mind, "judge")[1]
        if grade == "never":
            res["keep"].append({"path": rel, "key": key, "why": "sizing grades it never"})
            continue
        res["change"].append({"path": rel, "key": key, "to": grade})
        if write:
            f.write_text(_UNATTENDED_NEVER_RX.sub(f"Unattended: {grade}", text, count=1),
                         encoding="utf-8")
    return res


def render_regrade(res: dict) -> str:
    verb = "Rewrote" if res.get("write") else "Would rewrite"
    if res.get("hold"):
        return f"\nRegrade refused: {res['hold']}\n"
    L = ["", f"{verb} ({len(res['change'])}): Unattended: never → the new grade"]
    L += [f"  {r['path']}  never → {r['to']}  {r['key']}" for r in res["change"]] or ["  none"]
    L += ["", f"Kept never ({len(res['keep'])}):"]
    L += [f"  {r['path']}  {r['key']}: {r['why']}" for r in res["keep"]] or ["  none"]
    if not res.get("write") and res["change"]:
        L += ["", "Dry run: nothing written. `--write` rewrites only the `Unattended:` "
                  "line, in a linked Mind worktree or a non-git directory."]
    return "\n".join(L) + "\n"


def render(res: dict) -> str:
    L = ["", f"Filed ({len(res['filed'])}, cap {res.get('cap')}):"]
    L += [f"  {r['path']}  [{r['tier']}, Unattended {r['unattended']}, "
          f"{r['difficulty']}, lane {r['lane']}]  {r['key']}"
          + (f"  (re-filed; closed as {r['refiled_from']})" if r.get("refiled_from") else "")
          + ("  (for a chat, outside the cap)" if r.get("chat") else "")
          for r in res["filed"]] or ["  none"]
    if res.get("hold"):
        L += ["", f"Write refused: {res['hold']}"]
    if res.get("known"):
        L += ["", f"Known causes ({len(res['known'])}):"]
        L += ["  " + known_line(r) for r in res["known"]]
    L += ["", f"Skipped ({len(res['skipped'])}):"]
    L += [f"  {r['key']} ({r['source']}): {r['reason']}" for r in res["skipped"]] \
        or ["  none"]
    closed = res.get("closed") or []
    L += ["", f"Closed ({len(closed)}):"]
    L += [f"  {r['path']} → {r['record']}  {r['key']}: {r['reason']}" for r in closed] \
        or ["  none"]
    L += ["", f"Cleared ({len(res['cleared'])}): " + (", ".join(res["cleared"]) or "none")]
    L += [f"Note: {n}" for n in res.get("notes") or []]
    return "\n".join(L) + "\n"
