"""agents/physiology/process_adaptation.py — Adaptation (experiment orchestrator).

Runs experiment campaigns (phase 15c of the autonomous-orchestrators epic). Its
work is not Mind tasks: it is the campaign tasks on the Pulse and Insight
boards (each organ's `campaigns.yaml`), and a brief names the campaigns it may
take in its `adaptation:` block (`processes: adaptation: {share: N,
campaigns: [<id>, …]}`).

A campaign task is eligible when its campaign's status is `active`, its own
status is `ready` and its task file opens with a complete card: the first
fenced YAML block before the first `# ` heading, holding only a `card:` key
(the shape PyAutoPulse's and PyAutoInsight's `card.py` check; mirrored here,
not imported, so the Brain reads a board without either organ's package;
their docstring describes every field, and the three change together).
A campaign without a card is reported, never picked.

An eligible task is still held when this shift cannot run its card
(`shift_reason`): the card has RAL packets and the brief's `lanes:` do not
include `ral`, or it is an experiment with no packets whose `limits:
wall-minutes` is above the pilot cap. That depends on the brief, so `report`,
`candidates`, `digest_line` and `brief --check` (`_brief.campaign_errors`)
apply it, and `board` does not.

`report` lists every task of the campaigns the brief names, eligible or not,
each with its reason; `candidates` keeps the eligible ones. `digest_line`
gives one line per named campaign and says who resumes a parked one. Since
phase 15d the watcher's tick plans eligible campaign tasks as steps
(`plan_record`), and `/prm` resumes a parked step (`resume`). Since phase
15e a step whose card `stop:` is met drafts a verdict proposal (`propose`,
parked at `awaiting-ruling`) and the human's ruling, in their own words,
becomes the indexed `kind: verdict` decision (`rule`).

Stdlib and `yaml` only. Board roots come from the Mind checkout's parent
(`_repo_paths.repo_path`), so a test fixture puts the boards beside its Mind;
for a linked Mind worktree (`/shift` composes from a temporary one) the main
checkout's parent is read too (`mind_bases`). `roots={"pulse": path,
"insight": path}` overrides either.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from _contract import BRAIN_HOME, Process, brief_module  # noqa: E402 — beside this file

if str(BRAIN_HOME / "agents") not in sys.path:
    sys.path.append(str(BRAIN_HOME / "agents"))

#: The boards Adaptation reads, by registry source name: the organ checkout
#: each one lives in.
BOARDS = {"pulse": "PyAutoPulse", "insight": "PyAutoInsight"}
#: The campaign file each board keeps at its root.
CAMPAIGNS_FILE = "campaigns.yaml"

#: A campaign status Adaptation may run under.
ACTIVE = "active"
#: The campaign a brief names (`pulse:self-directed`, `insight:self-directed`) to let Adaptation
#: take the programme's top suggestion (`_suggest.py`) when no planned task is ready. It is on
#: no board: naming it in the brief is the human's go, and no campaign is ever made active.
SELF_DIRECTED = "self-directed"
#: A task status Adaptation may pick.
READY = "ready"
#: Campaign statuses that hold every task back, each with the reason a
#: report gives. The last two are Adaptation's own parks: only the named human
#: act resumes them, never Adaptation itself.
EXCLUDED = {
    "parked": "campaign parked",
    "blocked": "campaign blocked",
    "complete": "campaign complete",
    "superseded": "campaign superseded",
    "needs-decision": "campaign needs a decision",
    "awaiting-compute-go": "campaign awaiting-compute-go: waits for the human's /go on its RAL packet",
    "awaiting-ruling": "campaign awaiting-ruling: waits for the human's ruling on a proposed verdict",
}

# The card's shape (PyAutoPulse / PyAutoInsight `card.py`).
TEXT_FIELDS = ("hypothesis", "protocol", "stop")
FIELDS = {*TEXT_FIELDS, "compute", "proposer", "routes"}
OPTIONAL_FIELDS = {"kind", "limits", "runs", "dataset", "small-version-of", "depends-on"}
COMPUTE_FIELDS = {"packets", "partition", "cpu-hours", "gpu-hours"}
PARTITIONS = {"ral", "gpu", "none"}
KINDS = {"experiment", "review"}
LIMITS_REQUIRED = {"wall-minutes", "memory-gb", "threads"}
LIMITS_FIELDS = {*LIMITS_REQUIRED, "evaluations", "compile-minutes"}
PROPOSERS = {"profiling-conductor", "samplers-faculty", "protocol"}
#: Not the Cortex: Adaptation is for software, and the Cortex records science.
ROUTES = {"pulse", "insight", "memory"}
#: The largest number a new field may hold: refuses inf and absurd integers.
MAX_NUMBER = 1e12
#: The longest link a card or the experiment record may hold.
MAX_LINK = 300
_FENCE = re.compile(r"^```(?:yaml|yml)\s*$")
#: What a link may not hold: a `..` segment, or a character that could end the
#: HTML attribute or Markdown link it is rendered in.
_UNSAFE_LINK = re.compile(r"""(?:^|[/?#])\.\.(?:[/?#]|$)|[<>"'()\[\]`\\]""")

#: The brief lane that offers RAL. `any` does not: it is a lane of its own, and
#: only `ral` comes with a `ral-allowance:`.
RAL_LANE = "ral"
#: The pilot cap a campaign worker runs under. `_orchestrator` holds the same
#: number (`CAMPAIGN_PILOT_CAP_MINUTES`) and imports this module; a test ties them.
PILOT_CAP_MINUTES = 30


# --- the card --------------------------------------------------------------------

def _card_block(text: str) -> tuple[str | None, str]:
    """(the first fenced YAML block before the first heading, "") or
    (None, why): None with "" when there is no block."""
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if line.startswith("# "):
            return None, ""
        if _FENCE.match(line):
            for j in range(i + 1, len(lines)):
                if lines[j].strip() == "```":
                    return "\n".join(lines[i + 1:j]), ""
            return None, "unclosed fenced block"
    return None, ""


def _number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value >= 0


def _text(value) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _within(value, low) -> bool:
    """A finite number from `low` to `MAX_NUMBER`."""
    return _number(value) and low <= value <= MAX_NUMBER


def _count(value) -> bool:
    return isinstance(value, int) and _within(value, 1)


def link_ok(value) -> bool:
    """An https URL or a repo path that is safe to render. A card's
    `depends-on` and every link of the experiment record follow this rule."""
    return (isinstance(value, str) and len(value) <= MAX_LINK and value.isprintable()
            and _EVIDENCE.fullmatch(value) is not None and _UNSAFE_LINK.search(value) is None)


def _optional_fault(card: dict) -> str:
    """Why an optional field the card has is malformed, or ""."""
    kind = card.get("kind", "experiment")
    if not isinstance(kind, str) or kind not in KINDS:
        return f"card kind is not one of {', '.join(sorted(KINDS))}"
    if "limits" in card:
        limits = card["limits"]
        if not isinstance(limits, dict) or not LIMITS_REQUIRED <= set(limits) <= LIMITS_FIELDS:
            return (f"card limits must have {', '.join(sorted(LIMITS_REQUIRED))} and may add only "
                    f"{', '.join(sorted(LIMITS_FIELDS - LIMITS_REQUIRED))}")
        for field in ("wall-minutes", "memory-gb"):
            if not _within(limits[field], 0) or limits[field] == 0:
                return f"card limits {field} is not a number > 0"
        for field in ("threads", "evaluations"):
            if field in limits and not _count(limits[field]):
                return f"card limits {field} is not a whole number >= 1"
        if "compile-minutes" in limits and not (
                _within(limits["compile-minutes"], 0)
                and limits["compile-minutes"] <= limits["wall-minutes"]):
            return "card limits compile-minutes is not a number from 0 to wall-minutes"
    if "runs" in card:
        runs = card["runs"]
        if not isinstance(runs, dict) or set(runs) != {"enough", "why"}:
            return "card runs lacks exactly enough, why"
        if not _count(runs["enough"]):
            return "card runs enough is not a whole number >= 1"
        if not _text(runs["why"]):
            return "card runs why is not nonempty text"
    if "dataset" in card and not _text(card["dataset"]):
        return "card dataset is not nonempty text"
    if "small-version-of" in card:
        larger = card["small-version-of"]
        if not isinstance(larger, dict) or set(larger) != {"task", "differs"}:
            return "card small-version-of lacks exactly differs, task"
        if not _text(larger["task"]) or not _text(larger["differs"]):
            return "card small-version-of task and differs are not nonempty text"
    if "depends-on" in card:
        links = card["depends-on"]
        if (not isinstance(links, list) or not links or not all(link_ok(v) for v in links)
                or len(set(links)) != len(links)):
            return "card depends-on is not a nonempty list of distinct https URLs or repo paths"
    return ""


def _together_fault(card: dict) -> str:
    """Why the card's `kind` and `compute` do not fit its other fields, or ""."""
    compute = card["compute"]
    local = compute["partition"] == "none"
    if local and any(compute[k] != 0 for k in ("packets", "cpu-hours", "gpu-hours")):
        return "card compute partition none needs 0 packets, cpu-hours and gpu-hours"
    if card.get("kind") == "review":
        if not local:
            return "a review card must have compute partition none"
        if "depends-on" not in card:
            return "a review card must have depends-on"
        extra = sorted({"runs", "small-version-of"} & set(card))
        return f"a review card must not have {', '.join(extra)}" if extra else ""
    missing = sorted({"limits", "runs"} - set(card)) if local else []
    return (f"an experiment with compute partition none lacks {', '.join(missing)}"
            if missing else "")


def _card_fault(card) -> str:
    """Why a card mapping is malformed, or "" when its shape is complete."""
    if not isinstance(card, dict) or not all(isinstance(k, str) for k in card):
        return "card is not a mapping"
    missing = sorted(FIELDS - set(card))
    if missing:
        return f"card lacks {', '.join(missing)}"
    extra = sorted(set(card) - FIELDS - OPTIONAL_FIELDS)
    if extra:
        return f"card has unknown field(s) {', '.join(extra)}"
    for field in TEXT_FIELDS:
        if not _text(card[field]):
            return f"card {field} is not nonempty text"
    compute = card["compute"]
    if not isinstance(compute, dict) or not all(isinstance(k, str) for k in compute) \
            or set(compute) != COMPUTE_FIELDS:
        return f"card compute lacks exactly {', '.join(sorted(COMPUTE_FIELDS))}"
    packets = compute["packets"]
    if not isinstance(packets, int) or isinstance(packets, bool) or packets < 0:
        return "card compute packets is not a whole number"
    # Each enum value is type-checked before a set lookup: a list or a
    # mapping there is a malformed card, never a TypeError.
    if not isinstance(compute["partition"], str) or compute["partition"] not in PARTITIONS:
        return f"card compute partition is not one of {', '.join(sorted(PARTITIONS))}"
    for field in ("cpu-hours", "gpu-hours"):
        if not _number(compute[field]):
            return f"card compute {field} is not a number >= 0"
    if not isinstance(card["proposer"], str) or card["proposer"] not in PROPOSERS:
        return f"card proposer is not one of {', '.join(sorted(PROPOSERS))}"
    routes = card["routes"]
    if (not isinstance(routes, list) or not routes
            or not all(isinstance(r, str) for r in routes)
            or len(set(routes)) != len(routes) or not set(routes) <= ROUTES):
        return f"card routes is not a nonempty list of distinct {', '.join(sorted(ROUTES))}"
    return _optional_fault(card) or _together_fault(card)


def card_state(path: Path) -> tuple[str, str]:
    """(state, why) of a task file's card: `complete`, `missing` (no file, no
    block, or a block without `card:`) or `incomplete` (a card whose shape
    fails, or a file that is not UTF-8, with why)."""
    import yaml
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError:
        return "missing", "task file not found"
    except UnicodeDecodeError:
        return "incomplete", "task file is not UTF-8"
    block, why = _card_block(text)
    if block is None:
        return ("incomplete", why) if why else ("missing", "no card")
    try:
        data = yaml.safe_load(block)
    except Exception:  # noqa: BLE001 — PyYAML raises more than its YAMLError
        return "incomplete", "card block is not YAML"
    if not (isinstance(data, dict) and "card" in data):
        return "missing", "no card"
    if not all(isinstance(k, str) for k in data) or set(data) != {"card"}:
        return "incomplete", "the card block holds more than the card: key"
    try:
        fault = _card_fault(data["card"])
    except (TypeError, ValueError) as e:   # a shape no rule above foresaw
        fault = f"card is malformed ({type(e).__name__})"
    return ("incomplete", fault) if fault else ("complete", "")


# --- the boards ------------------------------------------------------------------

def main_checkout(mind: Path) -> Path | None:
    """The main checkout of a Mind that is a LINKED git worktree (its `.git`
    is a file): `git rev-parse --git-common-dir`'s parent. None for a plain
    checkout, a directory that is not a worktree, or when git cannot say.
    Local only: no fetch, no network."""
    import subprocess
    if not (Path(mind) / ".git").is_file():
        return None
    try:
        res = subprocess.run(["git", "-C", str(mind), "rev-parse", "--path-format=absolute",
                              "--git-common-dir"], capture_output=True, text=True,
                             timeout=30, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return None
    common = Path(res.stdout.strip()) if res.returncode == 0 and res.stdout.strip() else None
    if common is None or common.name != ".git":
        return None
    return common.parent


def mind_bases(mind: Path) -> list[Path]:
    """Where the organs beside a Mind may sit, in order: the Mind's own
    parent (symlinks unresolved, so a task bundle's boards are its
    siblings), then, for a linked Mind worktree (`/shift` composes from a
    temporary one), its main checkout's parent."""
    # Not `resolve()`: a task bundle's Mind may be a symlink, and its
    # boards are the bundle's siblings, not the symlink target's.
    out = [Path(mind).absolute().parent]
    main = main_checkout(mind)
    if main is not None and main.parent not in out:
        out.append(main.parent)
    return out


def organ_beside(mind: Path, repo: str) -> Path:
    """The checkout of `repo` beside the Mind (`mind_bases`, first found),
    else where it would sit beside the Mind itself."""
    from _repo_paths import repo_path  # noqa: E402 — agents/ is on sys.path
    bases = mind_bases(mind)
    first = None
    for base in bases:
        try:
            path = repo_path(base, repo)
        except ValueError:      # an ambiguous checkout: not read from this base
            path = base / repo
        first = first or path
        if path.is_dir():
            return path
    # A cloud session clones a repo it adds under a lowercase name.
    return next((base / repo.lower() for base in bases if (base / repo.lower()).is_dir()), first)


def board_roots(mind: Path | None, roots: dict | None = None) -> dict[str, Path]:
    """{organ: checkout} of each board: `roots` when it names the organ, else
    the organ's checkout beside the Mind checkout (`organ_beside`: the
    Mind's parent, or a linked Mind worktree's main checkout's parent). With
    no Mind, the workspace root (`_pyauto_root.pyauto_root`)."""
    from _repo_paths import repo_path  # noqa: E402 — agents/ is on sys.path
    roots = roots or {}
    out = {}
    for organ, repo in BOARDS.items():
        if organ in roots:
            out[organ] = Path(roots[organ])
            continue
        if mind is not None:
            out[organ] = organ_beside(mind, repo)
            continue
        from _pyauto_root import pyauto_root  # noqa: E402
        base = pyauto_root()
        try:
            out[organ] = repo_path(base, repo)
        except ValueError:      # an ambiguous checkout: this board is not read
            out[organ] = base / repo
    return out


def _load(path: Path) -> dict:
    import yaml
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        return {}
    return data if isinstance(data, dict) else {}


#: Where a board keeps its task files: a task path must resolve inside it.
TASKS_DIR = "tasks"


def task_file(root: Path, row: dict) -> tuple[Path | None, str]:
    """(the task file, "") of one board task row, or (None, why) when its
    `path` cannot be trusted: missing (never synthesised), not relative, or
    resolving (symlinks followed) outside the board's `tasks/`; or when the
    file's stem is not the row's `id` (the ledger identity). Nothing outside
    the board is ever read."""
    tid, rel = row.get("id"), row.get("path")
    if not isinstance(tid, str) or not tid.strip():
        return None, "task has no id"
    if not isinstance(rel, str) or not rel.strip():
        return None, "task has no path"
    rp = Path(rel)
    if rp.is_absolute() or ".." in rp.parts:
        return None, f"task path {rel} is not inside the board's {TASKS_DIR}/"
    tasks = (Path(root) / TASKS_DIR).resolve()
    full = (Path(root) / rp).resolve()
    if tasks not in full.parents:
        return None, f"task path {rel} is not inside the board's {TASKS_DIR}/"
    if full.stem != tid:
        return None, f"task path {rel} does not match its id {tid}"
    return full, ""


def board(mind: Path | None, roots: dict | None = None) -> dict[str, dict]:
    """{campaign key: {"organ", "id", "status", "row", "tasks": [record, …]}}
    over every board, Pulse first. The key is the campaign's id, or
    `<organ>:<id>` for an id both boards hold (`ambiguous` names those: a
    brief must qualify them). Each task record is
    `{path, organ, campaign, task, campaign_status, task_status, card,
    card_why, eligible, reason}`; `path` is `<organ repo>/<task path>`. A
    task whose path fails `task_file` is reported ineligible, its card
    unread. A board that is not on disk adds nothing."""
    loaded = {organ: (Path(root), _load(Path(root) / CAMPAIGNS_FILE))
              for organ, root in board_roots(mind, roots).items()}
    rows = open_steps(_active_text(mind))
    known = _known_repos(mind)
    seen: dict[str, list[str]] = {}
    for organ, (_root, data) in loaded.items():
        for row in data.get("campaigns") or []:
            if isinstance(row, dict) and row.get("id"):
                organs = seen.setdefault(str(row["id"]), [])
                if organ not in organs:
                    organs.append(organ)
    out: dict[str, dict] = {}
    for organ, (root, data) in loaded.items():
        repo = BOARDS[organ]
        mine: dict[str, dict] = {}
        for row in data.get("campaigns") or []:
            if not (isinstance(row, dict) and row.get("id")):
                continue
            cid = str(row["id"])
            key = cid if len(seen[cid]) == 1 else f"{organ}:{cid}"
            if key not in out:
                out[key] = mine[cid] = {"organ": organ, "id": cid,
                                        "status": str(row.get("status") or ""),
                                        "row": row, "tasks": [],
                                        "step_row": rows.get((organ, cid))}
        for t in data.get("tasks") or []:
            if not isinstance(t, dict):
                continue
            camp = mine.get(str(t.get("campaign") or ""))
            if camp is None:
                continue
            full, bad = task_file(root, t)
            rel = str(t.get("path") or "")
            card, why = card_state(full) if full is not None else ("missing", bad)
            task = str(t.get("id") or Path(rel).stem)
            producer = _producer(full, camp["row"])
            rec = {"path": f"{repo}/{rel}", "organ": organ,
                   "campaign": next(k for k, v in out.items() if v is camp),
                   "campaign_id": camp["id"], "task": task,
                   "campaign_status": camp["status"],
                   "task_status": str(t.get("status") or ""), "card": card, "card_why": why,
                   # Phase 15d: what the tick plans and the worker runs by.
                   "step": step_id(organ, camp["id"], task),
                   "title": str(t.get("title") or task),
                   "repos": [producer] if producer else [],
                   "consequence": STEP_CONSEQUENCE}
            rec["reason"] = bad or _reason(rec, camp.get("step_row"), producer, known)
            rec["eligible"] = not rec["reason"]
            camp["tasks"].append(rec)
    for organ, (root, data) in loaded.items():
        if data and SELF_DIRECTED not in seen:
            out[f"{organ}:{SELF_DIRECTED}"] = {
                "organ": organ, "id": SELF_DIRECTED, "status": ACTIVE, "row": {}, "tasks": [],
                "step_row": rows.get((organ, SELF_DIRECTED)), "self_directed": True}
    return out


def named_board(mind: Path | None, names: list[str], roots: dict | None = None) -> dict:
    """`board`, with the top suggestion filled in for each self-directed campaign in `names`."""
    camps = board(mind, roots)
    return {k: with_suggestion(c, mind, roots) if k in names else c for k, c in camps.items()}


def with_suggestion(camp: dict, mind: Path | None, roots: dict | None = None) -> dict:
    """A self-directed campaign with its one task, the programme's top open suggestion; any
    other campaign as it is. Read only for a campaign a brief names, since it reads snapshots."""
    if not camp.get("self_directed") or camp["tasks"]:
        return camp
    import _suggest  # noqa: E402 — it imports this module
    try:
        top = next((s for s in _suggest.suggest(mind, roots)
                    if s["programme"] == camp["organ"] and not s["held"]), None)
    except Exception as e:  # noqa: BLE001 — a malformed record never stops the watcher's tick
        return {**camp, "unread": f"suggestions could not be read ({type(e).__name__}: {e})"}
    if top is None:
        return camp
    organ, producer, known = camp["organ"], top["producer"], _known_repos(mind)
    reason = step_row_reason(camp["step_row"]) if camp.get("step_row") else (
        f"producer {producer} is not a repo in the Mind's repos.yaml"
        if known and producer not in known else "")
    return {**camp, "tasks": [{
        # `path` names no file: the worker reads `adaptation suggest --show <id>`.
        "path": f"{BOARDS[organ]}/suggestions/{top['id']}.md", "organ": organ,
        "campaign": f"{organ}:{SELF_DIRECTED}", "campaign_id": SELF_DIRECTED, "task": top["id"],
        "campaign_status": ACTIVE, "task_status": READY, "card": "suggested", "card_why": "",
        "step": step_id(organ, SELF_DIRECTED, top["id"]), "title": top["question"],
        "repos": [producer], "consequence": STEP_CONSEQUENCE,
        "reason": reason, "eligible": not reason}]}


def ambiguous(camps: dict[str, dict], name: str) -> list[str]:
    """The organs whose boards both hold campaign id `name` (unqualified),
    in board order; [] when the id is unique or unknown."""
    return [c["organ"] for k, c in camps.items() if k == f"{c['organ']}:{name}"]


def resolve(camps: dict[str, dict], name: str) -> dict | None:
    """The campaign a brief's name means: `<organ>:<id>` names one board's,
    a bare id the one board that holds it. None when no board holds it, or
    a bare id both boards hold (`ambiguous`)."""
    if name in camps:
        return camps[name]
    organ, sep, cid = name.partition(":")
    if sep and organ in BOARDS:
        camp = camps.get(cid)
        return camp if camp is not None and camp["organ"] == organ else None
    return None


def _reason(rec: dict, step_row: dict | None = None, producer: str | None = "",
            known: set[str] | None = None) -> str:
    """Why a campaign task is not eligible, or "" when it is: the campaign's
    status, then an open step row (the campaign is parked on the human's
    /prm), then the task's status and card, then its producer repo."""
    status = rec["campaign_status"]
    # A ruled row first: the board still says awaiting-ruling until the
    # verdict PR merges, but the human has ruled.
    if step_row and step_row.get("verdict"):
        return step_row_reason(step_row)
    if status != ACTIVE:
        return EXCLUDED.get(status, f"campaign status {status or 'missing'}, not active")
    if step_row:
        return step_row_reason(step_row)
    if rec["task_status"] != READY:
        return f"task status {rec['task_status'] or 'missing'}, not ready"
    if rec["card"] == "missing":
        return "card missing"
    if rec["card"] == "incomplete":
        return f"card incomplete ({rec['card_why']})"
    if producer is not None:
        if not producer:
            return NO_PRODUCER
        if known and producer not in known:
            return f"producer {producer} is not a repo in the Mind's repos.yaml"
    return ""


def campaign_reason(camp: dict) -> str:
    """Why a campaign has no eligible task, or "" when it has one."""
    if (camp.get("step_row") or {}).get("verdict"):
        return step_row_reason(camp["step_row"])
    if camp["status"] != ACTIVE:
        return EXCLUDED.get(camp["status"],
                            f"campaign status {camp['status'] or 'missing'}, not active")
    if camp.get("step_row"):
        return step_row_reason(camp["step_row"])
    if any(t["eligible"] for t in camp["tasks"]):
        return ""
    if not camp["tasks"]:
        return camp.get("unread") or ("no open suggestion (`pyauto-brain adaptation suggest --all` says why)"
                if camp.get("self_directed") else "no tasks")
    ready = [t for t in camp["tasks"] if t["task_status"] == READY]
    if not ready:
        return "no ready task"
    # A held task first: it could run in another shift, so its reason is the
    # one the human can act on (`for_shift`).
    first = next((t for t in ready if t.get("held")), ready[0])
    return f"{first['task']}: {first['reason']}"


def shift_reason(card: dict, brief: dict) -> str:
    """Why a shift under `brief` cannot run a complete card, or "". A brief
    that states no `lanes:` holds nothing for its lane. The pilot cap is for an
    experiment that runs here: not one with RAL packets, nor a review.
    `depends-on` never holds a step."""
    if card["compute"]["packets"] > 0:
        lanes = brief_module().lanes_of(brief)
        return (f"card needs RAL packets and the brief's lanes ({', '.join(lanes)}) "
                f"do not include {RAL_LANE}") if lanes and RAL_LANE not in lanes else ""
    wall = (card.get("limits") or {}).get("wall-minutes", 0)
    if card.get("kind") != "review" and wall > PILOT_CAP_MINUTES:
        return f"card wall-minutes {wall} is above the {PILOT_CAP_MINUTES}-minute pilot cap"
    return ""


def for_shift(camp: dict, brief: dict, root: Path) -> dict:
    """`camp` (one of `board`'s) as a shift under `brief` sees it: a copy whose
    eligible tasks are held (`held: True`) where `shift_reason` gives one.
    `root` is the campaign's board checkout."""
    tasks = []
    for t in camp["tasks"]:
        card = card_of(Path(root) / _board_rel(t["path"])) if t["eligible"] else None
        why = shift_reason(card, brief) if card else ""
        tasks.append({**t, "eligible": False, "held": True, "reason": why} if why else t)
    return {**camp, "tasks": tasks}


def named(brief: dict) -> list[str]:
    """The campaigns the brief's adaptation block names (`_brief.campaigns_of`)."""
    return brief_module().campaigns_of(brief or {})


# --- the campaign step (phase 15d) ----------------------------------------------------
#
# A shift's Adaptation pick runs ONE step of a campaign: a local pilot whose
# results a worker commits on a branch of the producer repo and opens as a
# results PR. The step then parks as a row in Mind's `active.md` until the
# human's /prm merges that PR; `/prm`'s close-out runs `resume` (CLI
# `pyauto-brain adaptation resume <step>`), which checks the merge, fires the
# board's refresh and prints the `lifecycle.py close` line. The watcher never
# resumes a step: its network reach stays the read-only PR view of its own
# leases' PRs (AUTONOMY.md "The watcher's network surface — 2026-11-03").
#
# The step row (one naming scheme, used everywhere):
#
#     ## <row slug>                         <step id>-<YYYYMMDD>-<HHMM>, kebab-cased
#     - adaptation-step: <organ>/<campaign id>/<task id>
#     - status: awaiting-merge
#     - workspace-pr: <results PR url>      (the ledger refuses any other PR key)
#     - prompt: active/<row slug>.md
#     - repos:
#       - <producer repo>: <branch>
#
# The step id is `<organ>-<campaign id>-<task id>` (unique across both
# boards); the row slug adds when the step started (UTC), so a campaign's
# same task can run again after its earlier record is closed.

#: Every campaign step is reviewed by the human at /prm: never merged unattended.
STEP_CONSEQUENCE = "judge"
#: The review minutes one step's results PR costs the human (the 15d prompt's).
STEP_REVIEW_MINUTES = 30
#: The lane a step's pilot runs in: the laptop, within the brief's `lanes:`.
STEP_LANE = "local-dev"
#: The `active.md` key that marks a campaign step row.
STEP_KEY = "adaptation-step"
#: The status a step row waits in.
AWAITING_MERGE = "awaiting-merge"
#: A RAL step's row (phase 5): parked on its packet's /go, then on its result
#: (`agents/physiology/_ral_packet.py`).
AWAITING_COMPUTE_GO = "awaiting-compute-go"
AWAITING_RAL_WITNESS = "awaiting-ral-witness"
#: A proposal step's row (phase 15e): parked on the human's ruling, then on
#: the verdict PR's /prm merge (`awaiting-merge`).
AWAITING_RULING = "awaiting-ruling"
NO_PRODUCER = "no producer repo (task file has no Target: and the campaign no project:)"
_STEP_LINE = re.compile(r"(?m)^- " + re.escape(STEP_KEY) + r":[ \t]*(\S+)/(\S+)/(\S+)\s*$")
_PR_URL = re.compile(r"https://github\.com/[\w.-]+/([\w.-]+)/pull/(\d+)")
_TARGET = re.compile(r"(?m)^Target:[ \t]*(\S+)")


def kebab(text: str) -> str:
    """PyAutoMind `lifecycle.py` `safe_name`: the one slug form a record keeps."""
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "untitled"


def step_id(organ: str, campaign: str, task: str) -> str:
    """`<organ>-<campaign id>-<task id>`: a step's id, the tick's task id."""
    return f"{organ}-{campaign}-{task}"


def bare_task(organ: str, task: str) -> str:
    """A self-directed experiment's task, from the task or from its whole step id. Four rows
    of 2026-12-31 have the prefix twice, so it is taken off as often as it is there."""
    prefix = step_id(organ, SELF_DIRECTED, "")
    while task.startswith(prefix):
        task = task[len(prefix):]
    return task


def row_slug(step: str, started: str) -> str:
    """The `active.md` section (and `active/` prompt stem) of a step started
    at `started` (`YYYYMMDD-HHMM`, UTC): unique per run, so a campaign's same
    task can run again, even the same day, and its record is a new file."""
    return kebab(f"{step}-{started}")


def step_path(rec: dict) -> str:
    """The plan path of a step: unique per step, its stem the step id. It
    names no file; the task file is `task_path`."""
    return f"{BOARDS[rec['organ']]}/steps/{rec['step']}.md"


def _producer(task_file: Path | None, row: dict) -> str:
    """The step's producer repo: the task file's `Target:` (an `@` dropped),
    else the campaign's `project:`; "" when neither names one."""
    if task_file is not None:
        try:
            m = _TARGET.search(Path(task_file).read_text(encoding="utf-8", errors="replace"))
        except OSError:
            m = None
        if m:
            return m.group(1).lstrip("@").strip()
    project = row.get("project")
    return str(project).strip() if isinstance(project, str) and project.strip() else ""


def _known_repos(mind: Path | None) -> set[str]:
    """The repo names of the Mind's `repos.yaml`; empty (nothing checked)
    when it cannot be read."""
    if mind is None:
        return set()
    try:
        text = (Path(mind) / "repos.yaml").read_text(encoding="utf-8")
    except OSError:
        return set()
    from _repo_paths import manifest_repos  # noqa: E402 — agents/ is on sys.path
    return set(manifest_repos(text))


def _active_text(mind: Path | None) -> str:
    if mind is None:
        return ""
    try:
        return (Path(mind) / "active.md").read_text(encoding="utf-8")
    except OSError:
        return ""


def open_steps(active_text: str) -> dict[tuple[str, str], dict]:
    """{(organ, campaign id): row} for each step row of an `active.md`: its
    `slug`, `step`, `task`, `status` and `prs` (PR URLs, in order). A
    campaign with a row is parked until the human's /prm closes it."""
    out: dict[tuple[str, str], dict] = {}
    for chunk in re.split(r"(?m)^## ", active_text or "")[1:]:
        slug, _, body = chunk.partition("\n")
        m = _STEP_LINE.search(body)
        if not m:
            continue
        organ, cid, task = m.groups()
        status = re.findall(r"(?m)^- status:[ \t]*(.*?)\s*$", body)
        packet = re.findall(r"(?m)^- packet:[ \t]*(\S+)\s*$", body)
        proposal = re.findall(r"(?m)^- proposal:[ \t]*(\S+)\s*$", body)
        verdict = re.findall(r"(?m)^- verdict:[ \t]*(\S+)\s*$", body)
        out.setdefault((organ, cid), {
            "slug": slug.strip(), "organ": organ, "campaign": cid, "task": task,
            "step": step_id(organ, cid, task), "status": status[-1] if status else "",
            "packet": packet[-1] if packet else "",
            # Phase 15e: a proposal row names its proposal file, and once ruled
            # its verdict record; its first PR is the proposal PR.
            "proposal": proposal[-1] if proposal else "",
            "verdict": verdict[-1] if verdict else "",
            "section": "## " + chunk.rstrip("\n") + "\n",
            "prs": list(dict.fromkeys(m.group(0) for m in _PR_URL.finditer(body)))})
    return out


def step_row_reason(row: dict) -> str:
    """Why a campaign with an open step row is not eligible."""
    if row.get("packet") and row.get("status") == AWAITING_COMPUTE_GO:
        return (f"step row {row['slug']} open in active.md — RAL packet {row['packet']} "
                f"waits for the human's /go {row['packet']}")
    if row.get("packet") and row.get("status") == AWAITING_RAL_WITNESS:
        return (f"step row {row['slug']} open in active.md — RAL packet {row['packet']} "
                f"submitted; resumes on `pyauto-brain ral-packet finish {row['packet']}`")
    if row.get("verdict"):
        return (f"step row {row['slug']} open in active.md — the human ruled ({row['verdict']}); "
                f"the verdict PR {_waiting_pr(row) or '?'} waits for the human's /prm merge and "
                f"`pyauto-brain adaptation resume {row['step']}`")
    if row.get("status") == AWAITING_RULING:
        pr = f" on {row['prs'][0]}" if row.get("prs") else ""
        return (f"step row {row['slug']} open in active.md — proposal {row.get('proposal')} "
                f"awaiting-ruling: waits for the human's ruling{pr} (`pyauto-brain adaptation "
                f"rule {row['step']} --ruling ... --source ...`)")
    pr = f" ({_waiting_pr(row)})" if row.get("prs") else ""
    return (f"step row {row['slug']} open in active.md{pr} — waits for the human's /prm "
            f"merge and `pyauto-brain adaptation resume {row['step']}`")


def _waiting_pr(row: dict) -> str:
    """The PR a parked step row waits on: a ruled row's verdict PR (its
    second; the first is the proposal PR), otherwise its first PR."""
    prs = row.get("prs") or []
    if row.get("verdict") and len(prs) > 1:
        return prs[1]
    return prs[0] if prs else ""


def plan_record(rec: dict) -> dict:
    """A survey-shaped record of one eligible campaign task, for the planner
    (`_batch.plan`) and the spawn loop: `path` is `step_path` (its stem the
    step id) and `task_path` the task file. Named by the brief (its campaign
    is), `judge`, one local-dev lane, no epic, never human-required."""
    producer = (rec.get("repos") or [""])[0]
    return {**rec, "path": step_path(rec), "task_path": rec["path"],
            "autonomy": "supervised", "autonomy_cap": "", "declared_autonomy": "",
            "work_type": "experiment", "difficulty": "small", "score": 0,
            "consequence": STEP_CONSEQUENCE, "witness": "", "why": "",
            "review_minutes": STEP_REVIEW_MINUTES, "unattended": "ready",
            "ready_why": "", "epic": None, "phase": float("inf"), "phase_declared": False,
            "lane": STEP_LANE, "lane_invalid": None, "target": producer,
            "declared_repos": list(rec.get("repos") or []), "priority": "normal",
            "blocked": False, "blocked_by": [], "blocked_by_resolved": [], "gate": "",
            "unattended_unknown": "", "looks_shipped": False, "done": False,
            "ledger": False, "themes": [], "source_key": ""}


# --- resume, at the human's /prm --------------------------------------------------

def _gh_run(argv: list[str], stdin: str | None = None):
    import subprocess
    return subprocess.run(["gh", *argv], input=stdin, capture_output=True, text=True,
                          timeout=60)


def _home(mind: Path, repo: str) -> str:
    """A repo's GitHub home (`owner/name`) from the Mind's `repos.yaml`; ""
    when it names none."""
    from _repo_paths import manifest_field  # noqa: E402
    try:
        text = (Path(mind) / "repos.yaml").read_text(encoding="utf-8")
    except OSError:
        return ""
    home = manifest_field(text, "github").get(repo, "")
    return home if re.fullmatch(r"[\w.-]+/[\w.-]+", home) else ""


def find_step(mind: Path, step: str) -> dict | None:
    """The open step row a step id or row slug names, or None."""
    for row in open_steps(_active_text(mind)).values():
        if step in (row["step"], row["slug"]):
            return row
    return None


def _merge_state(gh, pr: str) -> tuple[dict, str]:
    """(the PR's `gh pr view` merge state, "") when it is MERGED, else
    ({}, why): open, closed unmerged, or unreadable (fail closed)."""
    res = gh(["pr", "view", pr, "--json", "state,mergedAt,mergedBy,mergeCommit"], None)
    try:
        data = json.loads(res.stdout) if res.returncode == 0 else None
    except ValueError:
        data = None
    if not isinstance(data, dict) or not data.get("state"):
        return {}, (f"cannot read {pr}'s merge state — refused (fail closed): "
                    + (getattr(res, "stderr", "") or "no state").strip()[:200])
    state = str(data["state"]).upper()
    if state == "OPEN":
        return {}, f"{pr} is not merged yet — merge it at /prm first"
    if state != "MERGED":
        return {}, (f"{pr} is {state.lower()} unmerged — nothing to resume; the human "
                    "decides the step row")
    return data, ""


def step_result(text: str) -> str:
    """What a step prompt says under `## Step result`, or ""."""
    found = re.search(r"^## Step result\b[^\n]*\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    return found.group(1).strip() if found else ""


def resume(step: str, mind: Path, *, gh=None, dry_run: bool = False,
           body_dir: Path | None = None) -> dict:
    """Resume one parked campaign step at the human's /prm.

    Reads the step row (`find_step`) for its results PR, then the PR's MERGE
    STATE (`gh pr view --json state,mergedAt,mergedBy,mergeCommit`), never
    its checks: OPEN refuses (not merged yet), CLOSED refuses (closed
    unmerged), and a read that fails refuses too (fail closed). Merged:
    dispatches the board's refresh (`<organ>-refresh` to the board repo's
    GitHub home in the Mind's `repos.yaml`, payload `project`,
    `source_commit` = the merge commit, `step`, `pr`), writes a completion
    body, and returns the `lifecycle.py close` line the close-out runs.
    `dry_run` dispatches and writes nothing. `gh(argv, stdin)` returns an
    object with returncode/stdout/stderr (default: the `gh` CLI).

    A merged results row also refuses until its step prompt says what happened
    under `## Step result` (human, 2026-12-24): the completion record keeps the
    prompt, so without it the record would only link to the result.

    Phase 15e: a row parked at `awaiting-ruling` refuses (its proposal PR's
    merge is the human reading it, not ruling). A ruled row (`- verdict:`)
    waits on every PR after its proposal PR (the verdict PR, then any
    cross-link PR); all merged, the body carries the verdict link (`verdict`)
    and the close line names every PR of the row.

    Returns {ok, why, step, slug, pr, merged_at, merged_by, merge_sha,
    dispatch, body, close} (and `verdict` for a ruled row)."""
    gh = gh or _gh_run
    out = {"ok": False, "why": "", "step": step, "slug": "", "pr": "", "merged_at": "",
           "merged_by": "", "merge_sha": "", "dispatch": None, "body": "", "close": ""}
    row = find_step(mind, step)
    if row is None:
        out["why"] = f"no step row for {step} in {Path(mind) / 'active.md'}"
        return out
    out.update(step=row["step"], slug=row["slug"])
    if row.get("status") == AWAITING_RULING:
        # Phase 15e: the human's /prm merge of a proposal PR is the human
        # reading it, not ruling; the row stays parked until `rule`.
        out["why"] = (f"step row {row['slug']} is {AWAITING_RULING}: merging the proposal PR "
                      f"{row['prs'][0] if row['prs'] else ''} means the human read it, not "
                      "ruled — the row stays parked until `pyauto-brain adaptation rule "
                      f"{row['step']} --ruling ... --source ...` opens the verdict PR")
        return out
    if not row["prs"]:
        out["why"] = f"step row {row['slug']} names no results PR"
        return out
    verdict = bool(row.get("verdict"))
    if verdict and len(row["prs"]) < 2:
        out["why"] = f"step row {row['slug']} names a verdict but no verdict PR"
        return out
    if verdict and len(row["prs"]) < 3:
        _, rec = _record(mind, row["step"], None)
        card = card_of(board_roots(mind)[row["organ"]] / _board_rel(rec["path"])) \
            if rec else None
        if _routes_both(card or {}, row["organ"]):
            out["why"] = (f"step row {row['slug']}'s card routes to both boards but the row "
                          "names no cross-link PR — re-run `pyauto-brain adaptation rule "
                          f"{row['step']} ... --other-worktree <other board>` to open it")
            return out
    # A results row waits on its one PR; a ruled row on every PR after its
    # proposal PR (the verdict PR, then any cross-link PR on the other board).
    waits = row["prs"][1:] if verdict else row["prs"][:1]
    pr = out["pr"] = waits[0]
    for each in waits:
        data, why = _merge_state(gh, each)
        if why:
            out["why"] = why
            return out
        if each == pr:
            first = data
    if not verdict:
        prompt = Path(mind) / "active" / f"{row['slug']}.md"
        text = prompt.read_text(encoding="utf-8", errors="replace") if prompt.is_file() else ""
        if not step_result(text):
            out["why"] = (f"active/{row['slug']}.md has no `## Step result` — add what ran and "
                          f"the numbers from {pr}, then resume again")
            return out
    data = first
    by = data.get("mergedBy") or {}
    commit = data.get("mergeCommit") or {}
    out["merged_at"] = str(data.get("mergedAt") or "")
    out["merged_by"] = by.get("login", "") if isinstance(by, dict) else str(by)
    out["merge_sha"] = str(commit.get("oid", "") if isinstance(commit, dict) else commit)
    day = out["merged_at"][:10] or "?"
    repo, num = _PR_URL.search(pr).groups()
    board_repo = BOARDS.get(row["organ"], "")
    home = _home(mind, board_repo) if board_repo else ""
    event = f"{row['organ']}-refresh"
    payload = {"event_type": event, "client_payload": {
        "project": repo, "source_commit": out["merge_sha"], "step": row["step"], "pr": pr}}
    out["dispatch"] = {"repo": home, "event": event, "payload": payload, "sent": False}
    body_dir = Path(body_dir) if body_dir else None
    body = (body_dir / f"{row['slug']}.md") if body_dir else None
    if body is None:
        import tempfile
        body = Path(tempfile.gettempdir()) / f"adaptation-{row['slug']}.md"
    out["body"] = str(body)
    refs = " ".join("{}#{}".format(*_PR_URL.search(p).groups())
                    for p in (row["prs"] if verdict else [pr]))
    out["close"] = (f"python3 scripts/lifecycle.py close {row['slug']} --date {day} "
                    f"--pr {refs} --from-file {body}")
    if not home:
        out["why"] = f"no GitHub home for {board_repo or row['organ']} in repos.yaml"
        return out
    if verdict:
        out["verdict"] = f"https://github.com/{home}/blob/main/{_board_rel(row['verdict'])}"
    if dry_run:
        out["ok"], out["why"] = True, "dry run — nothing dispatched or written"
        return out
    sent = gh(["api", "--method", "POST", f"repos/{home}/dispatches", "--input", "-"],
              json.dumps(payload))
    if sent.returncode != 0:
        out["why"] = (f"{event} dispatch to {home} failed — re-run, or run its "
                      "dashboard_refresh.yml by hand (the nightly refresh also ingests it): "
                      + (sent.stderr or "").strip()[:200])
        return out
    out["dispatch"]["sent"] = True
    body.parent.mkdir(parents=True, exist_ok=True)
    if verdict:
        body.write_text(
            f"# Adaptation step {row['step']} — verdict\n\n"
            f"Campaign `{row['campaign']}` ({row['organ']}), task `{row['task']}`: its stop "
            "was met, the proposer drafted a proposal, and the human ruled in their own "
            "words; the verdict PR was merged by the human at /prm.\n\n"
            f"- verdict: {out['verdict']}\n"
            f"- proposal: {row['proposal']} ({row['prs'][0]}; merged = read, not ruled)\n"
            f"- verdict-pr: {pr} (merged {out['merged_at']} by {out['merged_by'] or '?'}, "
            f"{out['merge_sha'][:12] or '?'})\n"
            + "".join(f"- cross-link-pr: {p}\n" for p in row["prs"][2:])
            + f"- refresh: `{event}` dispatched to {home}\n"
            "- next: the campaign resumes at the status the ruling set\n", encoding="utf-8")
        out["ok"] = True
        return out
    body.write_text(
        f"# Adaptation step {row['step']}\n\n"
        f"Campaign `{row['campaign']}` ({row['organ']}), task `{row['task']}`: one local "
        "step, its results committed on a branch by a shift worker and merged by the "
        "human at /prm (that merge is the human reading them).\n\n"
        f"- results-pr: {pr} (merged {out['merged_at']} by {out['merged_by'] or '?'}, "
        f"{out['merge_sha'][:12] or '?'})\n"
        f"- refresh: `{event}` dispatched to {home}\n"
        "- next: the campaign is eligible again; its board's task status is the "
        "human's to move\n", encoding="utf-8")
    out["ok"] = True
    return out


def resume_packet(step: str, mind: Path, packet: dict, *, gh=None, dry_run: bool = False,
                  body_dir: Path | None = None) -> dict:
    """Resume a campaign step whose RAL packet finished (phase 5): the no-PR
    path beside `resume`. The step row must name this packet and no results
    PR, and the packet must be `finished` with a result; nothing is read from
    GitHub. Dispatches the board's refresh (`source_commit` = the packet's
    commit, `packet` instead of `pr`), writes the completion body and returns
    the `lifecycle.py close` line (no `--pr`). Same keys as `resume`."""
    gh = gh or _gh_run
    out = {"ok": False, "why": "", "step": step, "slug": "", "pr": "", "merged_at": "",
           "merged_by": "", "merge_sha": "", "dispatch": None, "body": "", "close": "",
           "packet": packet.get("id", "")}
    row = find_step(mind, step)
    if row is None:
        out["why"] = f"no step row for {step} in {Path(mind) / 'active.md'}"
        return out
    out.update(step=row["step"], slug=row["slug"])
    if row["prs"]:
        out["why"] = (f"step row {row['slug']} names a results PR — resume it at /prm "
                      f"(`pyauto-brain adaptation resume {row['step']}`)")
        return out
    if row.get("packet") != packet.get("id"):
        out["why"] = (f"step row {row['slug']} names packet {row.get('packet') or 'none'}, "
                      f"not {packet.get('id')}")
        return out
    if packet.get("status") != "finished" or not str(packet.get("result") or "").strip():
        out["why"] = f"packet {packet.get('id')} has not finished with a result"
        return out
    out["merge_sha"] = str(packet.get("commit") or "")
    day = str((packet.get("history") or [{}])[-1].get("at") or "")[:10] or "?"
    board_repo = BOARDS.get(row["organ"], "")
    home = _home(mind, board_repo) if board_repo else ""
    event = f"{row['organ']}-refresh"
    payload = {"event_type": event, "client_payload": {
        "project": packet.get("producer", ""), "source_commit": out["merge_sha"],
        "step": row["step"], "packet": packet["id"]}}
    out["dispatch"] = {"repo": home, "event": event, "payload": payload, "sent": False}
    body = (Path(body_dir) / f"{row['slug']}.md") if body_dir else None
    if body is None:
        import tempfile
        body = Path(tempfile.gettempdir()) / f"adaptation-{row['slug']}.md"
    out["body"] = str(body)
    out["close"] = (f"python3 scripts/lifecycle.py close {row['slug']} --date {day} "
                    f"--from-file {body}")
    if not home:
        out["why"] = f"no GitHub home for {board_repo or row['organ']} in repos.yaml"
        return out
    if dry_run:
        out["ok"], out["why"] = True, "dry run — nothing dispatched or written"
        return out
    sent = gh(["api", "--method", "POST", f"repos/{home}/dispatches", "--input", "-"],
              json.dumps(payload))
    if sent.returncode != 0:
        out["why"] = (f"{event} dispatch to {home} failed — re-run, or run its "
                      "dashboard_refresh.yml by hand: " + (sent.stderr or "").strip()[:200])
        return out
    out["dispatch"]["sent"] = True
    body.parent.mkdir(parents=True, exist_ok=True)
    body.write_text(
        f"# Adaptation step {row['step']}\n\n"
        f"Campaign `{row['campaign']}` ({row['organ']}), task `{row['task']}`: one RAL "
        f"step, released by the human's `/go {packet['id']}` and submitted through "
        "`hpc/sync act submit`.\n\n"
        f"- packet: {packet['id']} ({packet.get('kind', '?')}, jobs "
        f"{', '.join(packet.get('jobs') or []) or '?'}, commit {out['merge_sha'][:12] or '?'})\n"
        f"- result: {packet['result']}\n"
        f"- refresh: `{event}` dispatched to {home}\n"
        "- next: the campaign is eligible again; its board's task status is the "
        "human's to move\n", encoding="utf-8")
    out["ok"] = True
    return out


# --- verdicts: propose, then the human's ruling (phase 15e) ---------------------------
#
# A campaign ends in a verdict, not a merged PR. When merged results meet the
# card's `stop:`, the campaign step worker drafts a PROPOSAL (`propose`): an
# unindexed `proposals/<id>.md` in the board organ, written in the terms of the
# proposer the card names, opened as a proposal PR that also sets the
# campaign to `awaiting-ruling`; its Mind step row parks at `awaiting-ruling`
# (no `- repos:` block: the wait for a ruling is open-ended and must not hold
# a board claim):
#
#     ## <row slug>
#     - adaptation-step: <organ>/<campaign id>/<task id>
#     - status: awaiting-ruling
#     - proposal: <board repo>/proposals/<id>.md
#     - workspace-pr: <proposal PR url>
#     - prompt: active/<row slug>.md
#
# The human's /prm merge of the proposal PR is the human READING it, not
# ruling (`resume` refuses the row). The human rules in their own words; then
# `rule` writes `decisions/<id>.md` (`Kind: verdict`, `## Ruling` verbatim),
# indexes it on the ruling day, adds `Verdict:` to the proposal (the organs
# keep the proposal file), cross-links the other board when the card routes
# to both, sets the campaign status from the ruling, opens the verdict PR(s)
# and moves the row to `awaiting-merge` with `- verdict:` and the verdict PR.
# /prm's close-out then runs `resume` as for a results PR. Every decision is
# the human's or this worker's, never the watcher's tick. Under
# `PYAUTO_ORCHESTRATOR_FAKE` nothing reaches git remotes or GitHub: the
# commands are recorded and the PR URL is made up.

PROPOSALS_DIR = "proposals"
DECISIONS_DIR = "decisions"
DECISIONS_FILE = "decisions.yaml"
#: Each board's own Python package (its `decisions.py` is the validator).
PACKAGES = {"pulse": "pulse", "insight": "insight"}
#: Where each proposer's criteria live; the proposal names them.
PROPOSER_CRITERIA = {
    "profiling-conductor": ("the Brain's profiling conductor (agents/conductors/profiling/"
                            "AGENTS.md): timing evidence read as like-for-like setups at "
                            "pinned commits, never a designation inferred from timings"),
    "samplers-faculty": ("the Brain's samplers faculty criteria (agents/faculties/samplers/"
                         "AGENTS.md): a sampler judged on finding the right answer, then "
                         "on its cost to get there"),
    "protocol": "the card's frozen protocol, applied as written before the results",
}
#: A ruling's source: an issue or PR comment URL, or a dated chat.
_SOURCE = re.compile(r"https://github\.com/(?P<owner>[\w.-]+)/(?P<repo>[\w.-]+)/(?:issues|pull)/"
                     r"(?P<num>\d+)#(?P<anchor>issuecomment-|discussion_r|pullrequestreview-)"
                     r"(?P<cid>\d+)"
                     r"|chat (?P<chat>\d{4}-\d{2}-\d{2})")
_EVIDENCE = re.compile(r"https://[\w.-]+/\S*|[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.@-]+)+"
                       r"(?:#L\d+(?:-L\d+)?)?")
_ID = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
#: The field lines a proposal's reader keys on (the organs' `proposals()` and
#: `rule`): a reasoning line opening with one would be read as the field.
PROPOSAL_FIELDS = ("Campaign", "Proposer", "Evidence", "Verdict")
_FIELD_LINE = re.compile(r"(?m)^(" + "|".join(PROPOSAL_FIELDS) + r") *:")
#: What a shift session carries (the watcher sets them for every worker,
#: close-out and submit session): `rule` and `withdraw` refuse in one.
SHIFT_ENVS = ("PYAUTO_SHIFT_WORKER", "PYAUTO_SHIFT_LEDGER_DIR")
#: The campaign statuses a ruling may set: active or any park but the two
#: Adaptation itself sets (a ruling never re-parks on a ruling, and only a
#: RAL packet parks at awaiting-compute-go).
RULING_STATUSES = frozenset({ACTIVE, *EXCLUDED} - {"awaiting-ruling", "awaiting-compute-go"})


def shift_session(env=None) -> str:
    """The shift variable set in this session (`SHIFT_ENVS`), or ""."""
    import os
    env = os.environ if env is None else env
    return next((k for k in SHIFT_ENVS if str(env.get(k) or "").strip()), "")


def _human_only(verb: str) -> str:
    """Why `adaptation <verb>` refuses here: a shift session; "" otherwise."""
    k = shift_session()
    return (f"refused: `adaptation {verb}` runs only in the human's own session, never in a "
            f"shift session ({k} is set) — the human rules, in their own words") if k else ""


def _day_fault(day: str) -> str:
    """Why `day` cannot date a ruling (not a date, or after today), or ""."""
    import datetime as _dt
    try:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day or ""):
            raise ValueError
        _dt.date.fromisoformat(day)
    except ValueError:
        return f"{day!r} is not a date (YYYY-MM-DD)"
    if day > _today():
        return f"{day} is in the future (today is {_today()}, UTC)"
    return ""


def _norm(text: str) -> str:
    return " ".join((text or "").split())


def read_comment(gh, url: str) -> tuple[dict, str]:
    """({body, day}, "") of the GitHub comment a ruling's source URL names,
    read with `gh api` (an issue comment, a PR review comment or a review;
    `day` is the UTC date it was posted), or ({}, why): unreadable, empty,
    or its `html_url` is not the URL given (fail closed)."""
    m = _SOURCE.fullmatch((url or "").strip())
    if not m or m["chat"]:
        return {}, f"{url!r} is not a comment URL"
    owner, repo, num, anchor, cid = m["owner"], m["repo"], m["num"], m["anchor"], m["cid"]
    kind = anchor.rstrip("-")
    api = {"issuecomment": f"repos/{owner}/{repo}/issues/comments/{cid}",
           "discussion_r": f"repos/{owner}/{repo}/pulls/comments/{cid}",
           "pullrequestreview": f"repos/{owner}/{repo}/pulls/{num}/reviews/{cid}"}[kind]
    res = gh(["api", api], None)
    try:
        data = json.loads(res.stdout) if res.returncode == 0 else None
    except ValueError:
        data = None
    body = data.get("body") if isinstance(data, dict) else None
    when = (data.get("created_at") or data.get("submitted_at")) if isinstance(data, dict) else None
    if not isinstance(body, str) or not body.strip() or not isinstance(when, str) \
            or not re.match(r"\d{4}-\d{2}-\d{2}", when):
        return {}, (f"cannot read the comment {url} (fail closed): "
                    + (getattr(res, "stderr", "") or "no body or date").strip()[:200])
    html = str(data.get("html_url") or "")
    if not re.fullmatch(rf"https://github\.com/{re.escape(owner)}/{re.escape(repo)}/"
                        rf"(?:issues|pull)/{num}#{anchor}{cid}", html, re.IGNORECASE):
        return {}, f"the comment read ({html or 'no html_url'}) does not match {url}"
    return {"body": body, "day": when[:10]}, ""


def fake_mode(env=None) -> bool:
    """`PYAUTO_ORCHESTRATOR_FAKE` is set: record git/gh commands, run none."""
    import os
    return bool(str((os.environ if env is None else env).get(
        "PYAUTO_ORCHESTRATOR_FAKE") or "").strip())


def card_of(path: Path) -> dict | None:
    """The card mapping of a task file whose card is complete, else None."""
    import yaml
    if card_state(path)[0] != "complete":
        return None
    block, _ = _card_block(Path(path).read_text(encoding="utf-8", errors="replace"))
    return yaml.safe_load(block)["card"]


def _record(mind: Path, step: str, roots: dict | None) -> tuple[dict | None, dict | None]:
    """(the campaign, the task record) of a step id over both boards."""
    for camp in board(mind, roots).values():
        for t in camp["tasks"]:
            if t["step"] == step:
                return camp, t
    return None, None


def _board_rel(repo_path: str) -> str:
    """`<board repo>/<path>` → `<path>` (the path inside the board)."""
    return repo_path.split("/", 1)[1] if "/" in repo_path else repo_path


def set_campaign_status(text: str, cid: str, status: str, day: str) -> str:
    """`campaigns.yaml` text with campaign `cid`'s `status:` (and `updated:`)
    lines replaced, every other byte kept. `ValueError` when the campaign or
    its status line is not under the top-level `campaigns:` list."""
    lines = text.splitlines(keepends=True)
    start = next((i for i, ln in enumerate(lines) if ln.rstrip() == "campaigns:"), None)
    if start is None:
        raise ValueError("campaigns.yaml has no top-level campaigns: list")
    end = next((i for i in range(start + 1, len(lines))
                if lines[i].strip() and lines[i][0] not in " -#"), len(lines))
    head = re.compile(r"^- +id: *['\"]?" + re.escape(cid) + r"['\"]? *$")
    item = next((i for i in range(start + 1, end) if head.match(lines[i].rstrip("\n"))), None)
    if item is None:
        raise ValueError(f"campaign {cid} is not in campaigns.yaml")
    stop = next((i for i in range(item + 1, end) if lines[i].startswith("-")), end)
    found = False
    for i in range(item + 1, stop):
        if re.match(r"^  status: ", lines[i]):
            lines[i], found = f"  status: {status}\n", True
        elif re.match(r"^  updated: ", lines[i]):
            lines[i] = f"  updated: '{day}'\n"
    if not found:
        raise ValueError(f"campaign {cid} has no status: line")
    return "".join(lines)


def campaign_status_in(text: str, cid: str) -> str:
    """The `status` campaigns.yaml text gives campaign `cid`, or ""."""
    import yaml
    try:
        data = yaml.safe_load(text) or {}
    except yaml.YAMLError:
        return ""
    for row in data.get("campaigns") or []:
        if isinstance(row, dict) and str(row.get("id")) == cid:
            return str(row.get("status") or "")
    return ""


_VALIDATOR = """\
import json, sys
from pathlib import Path
root = Path(sys.argv[1])
sys.path.insert(0, str(root))
mod = __import__(sys.argv[2] + ".decisions", fromlist=["decisions"])
camps = __import__(sys.argv[2] + ".campaigns", fromlist=["campaigns"])
try:
    camps.load(root)
    out = {"proposals": [r["id"] for r in mod.proposals(root)],
           "decisions": [{"id": r["id"], "kind": r.get("kind"), "date": r["date"],
                          "campaign": r.get("campaign")} for r in mod.load(root)]}
except ValueError as e:
    print(json.dumps({"error": str(e)}))
    sys.exit(1)
print(json.dumps(out))
"""


def organ_check(tree: Path, organ: str) -> tuple[dict, str]:
    """Run the board organ's OWN validators on a board tree, in a subprocess
    so the Brain imports neither organ: `<package>/campaigns.py` `load()`
    (the whole `campaigns.yaml`, its statuses and every task's card) and
    `<package>/decisions.py` `proposals()` and `load()` (the proposals'
    shape and the decision index). ({"proposals": [ids], "decisions":
    [rows]}, "") or ({}, why); a tree without either module fails closed."""
    import os
    import subprocess
    pkg = PACKAGES[organ]
    for mod in ("decisions", "campaigns"):
        if not (Path(tree) / pkg / f"{mod}.py").is_file():
            return {}, f"{tree} has no {pkg}/{mod}.py — cannot validate (fail closed)"
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    res = subprocess.run([sys.executable, "-I", "-c", _VALIDATOR, str(tree), pkg],
                         capture_output=True, text=True, timeout=120, env=env)
    try:
        data = json.loads(res.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {}, f"{pkg} validator failed: {(res.stderr or res.stdout).strip()[-300:]}"
    if res.returncode != 0 or "error" in data:
        return {}, f"{pkg} validator refused: {data.get('error', '?')}"
    return data, ""


def _run_real(argv: list[str], cwd: Path) -> tuple[int, str]:
    import subprocess
    res = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, timeout=300,
                         stdin=subprocess.DEVNULL)
    return res.returncode, (res.stdout or "") + (res.stderr or "")


def _open_pr(tree: Path, organ: str, home: str, branch: str, title: str, body: str,
             files: list[str], mind: Path, run=None, fake: bool = False) -> dict:
    """Commit the board change on its branch and open the PR: the board is
    regenerated offline first (its `check` refuses a stale dashboard), the
    named files and the regenerated ones are committed, the branch pushed and
    `gh pr create` run. In fake mode every command is recorded, none is run,
    and the URL is made up. {ok, why, url, branch, commands}."""
    import zlib
    tree = Path(tree)
    out = {"ok": False, "why": "", "url": "", "branch": branch, "commands": []}
    if not fake:
        run = run or _run_real
        rc, head = run(["git", "rev-parse", "--abbrev-ref", "HEAD"], tree)
        head = head.strip()
        if rc != 0 or head in ("", "HEAD", "main", "master"):
            out["why"] = (f"{tree} is not on a feature branch ({head or 'unknown'}) — create "
                          f"a worktree on `{branch}` from origin/main first")
            return out
        out["branch"] = branch = head
    staged = ["git", "diff", "--cached", "--quiet"]
    commit = ["git", "commit", "-q", "-m", title]
    lookup = ["gh", "pr", "list", "--repo", home, "--head", branch, "--state", "open",
              "--json", "url", "--jq", ".[0].url // empty"]
    create = ["gh", "pr", "create", "--repo", home, "--base", "main", "--head", branch,
              "--title", title, "--body", body]
    cmds = [[f"bin/pyauto-{organ}", "board", "--offline", "--mind", str(mind)],
            ["git", "add", "--", *files], ["git", "add", "-u"], staged, commit,
            ["git", "push", "-q", "-u", "origin", branch], lookup, create]
    out["commands"] = cmds
    if fake:
        out["url"] = f"https://github.com/{home}/pull/{1000 + zlib.crc32(branch.encode()) % 9000}"
        out["ok"] = True
        return out
    # Idempotent: a re-run after a failure commits only what is staged (an
    # earlier run may have committed it) and reuses the branch's open PR.
    text = ""
    for argv in cmds:
        if argv is commit:
            continue
        rc, text = run(argv, tree)
        if argv is staged:
            if rc not in (0, 1):
                out["why"] = f"`git diff --cached` failed: {text.strip()[-300:]}"
                return out
            if rc == 1:
                rc, text = run(commit, tree)
                if rc != 0:
                    out["why"] = f"`git commit -q` failed: {text.strip()[-300:]}"
                    return out
            continue
        if argv is lookup:
            m = _PR_URL.search(text) if rc == 0 else None
            if m:
                out["url"], out["ok"] = m.group(0), True
                return out
            continue
        if rc != 0:
            out["why"] = f"`{' '.join(argv[:3])}` failed: {text.strip()[-300:]}"
            return out
    m = _PR_URL.search(text)
    if not m:
        out["why"] = f"gh pr create printed no PR URL: {text.strip()[-200:]}"
        return out
    out["url"], out["ok"] = m.group(0), True
    return out


def _queue(ops: list[dict], mind: Path, ledger_dir: Path | None) -> tuple[bool, str]:
    """Validate each Mind op with the shift writer's rules and queue them in
    the shift's ledger when one is known (`ledger_dir`, else
    `$PYAUTO_SHIFT_LEDGER_DIR`). (queued, why-not); outside a shift nothing
    is queued and the caller hands the ops on."""
    agents = BRAIN_HOME / "agents"
    for d in (agents / "conductors" / "batch", agents / "faculties" / "sizing"):
        if str(d) not in sys.path:
            sys.path.append(str(d))
    import _mind_writer as mw  # noqa: E402
    for op in ops:
        errs = mw.pr_key_errors(op.get("text", "")) if op["op"] == "append" else []
        if errs:
            return False, "; ".join(errs)
    ledger = Path(ledger_dir) if ledger_dir else mw.shift_ledger_dir()
    if ledger is None:
        return False, "not in a shift — apply these Mind ops through a Mind worktree"
    try:
        lm = mw._ledger_merge(mind)
    except mw.MindWriteError:
        lm = None
    for op in ops:
        errs = mw.validate_op(op, lm) if lm is not None else []
        if errs:
            return False, "; ".join(errs)
    for op in ops:
        mw.queue_op(ledger, op)
    return True, ""


def _today() -> str:
    import datetime as _dt
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%d")


def _stamp() -> str:
    import datetime as _dt
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%d-%H%M")


def propose(step: str, mind: Path, *, worktree: Path, title: str, evidence: list[str],
            reasoning: str, slug: str | None = None, proposal_id: str | None = None,
            roots: dict | None = None, ledger_dir: Path | None = None, run=None,
            fake: bool | None = None, session: str = "", day: str | None = None) -> dict:
    """Draft the verdict proposal of a campaign step whose card `stop:` is met
    by merged results (the worker judged that; `evidence` links them).

    Writes `proposals/<id>.md` into `worktree` (a checkout of the step's board
    organ on its own branch): a title, `Campaign:`, `Proposer:` (the card's)
    and `Evidence:` lines, the card, the proposer's criteria and `reasoning`
    (the worker's, in the proposer's terms). Sets the campaign's status in
    the worktree's `campaigns.yaml` to `awaiting-ruling`. Runs the organ's own
    validators (`organ_check`): `campaigns.yaml` must load, the proposal must
    pass `proposals()` and must not be indexed in `decisions.yaml`; a
    refusal restores both files. Then opens the proposal PR (`_open_pr`;
    fake mode records it) and builds the Mind step prompt and row parked at
    `awaiting-ruling`, queued in the shift's ledger when there is one. It
    never writes a decision and never merges.

    Refuses a `slug` that is not lowercase kebab-case (it names a branch, a
    Mind section and a file) and a reasoning line opening with a proposal
    field (`PROPOSAL_FIELDS`). A proposal file already in the worktree that
    names a verdict is refused, naming it (a new proposal needs its own
    `proposal_id`); an unruled one of the same campaign, with no Mind row, is
    an earlier run whose PR failed: it is rewritten and the open PR found by
    its branch. When the PR step fails the files stay for that re-run.

    Returns {ok, why, step, slug, organ, campaign, proposal, proposal_path,
    pr, commands, ops, queued}."""
    fake = fake_mode() if fake is None else fake
    out = {"ok": False, "why": "", "step": step, "slug": "", "organ": "", "campaign": "",
           "proposal": "", "proposal_path": "", "pr": "", "commands": [], "ops": [],
           "queued": False}
    evidence = [e.strip() for e in evidence or [] if e and e.strip()]
    reasoning = (reasoning or "").strip()
    title = " ".join((title or "").split())
    if not title:
        out["why"] = "a proposal needs a title"
        return out
    if not evidence:
        out["why"] = "a proposal needs evidence: links to the merged results that met the stop"
        return out
    bad = [e for e in evidence if not _EVIDENCE.fullmatch(e) or ".." in e.split("/")]
    if bad:
        out["why"] = f"evidence must be https URLs or repo paths, not {bad[0]!r}"
        return out
    if not reasoning:
        out["why"] = "a proposal needs its reasoning, in the proposer's terms"
        return out
    field = _FIELD_LINE.search(reasoning)
    if field:
        out["why"] = (f"the reasoning has a line opening `{field.group(1)}:` — the proposal's "
                      f"readers would take it for the {field.group(1)} field; reword it")
        return out
    if slug is not None and not _ID.fullmatch(slug):
        out["why"] = f"--slug {slug!r} is not a row slug (lowercase kebab-case)"
        return out
    camp, rec = _record(mind, step, roots)
    if rec is None:
        out["why"] = f"no campaign task for step {step} on the Pulse or Insight board"
        return out
    organ, cid, task = rec["organ"], camp["id"], rec["task"]
    out.update(organ=organ, campaign=cid)
    if camp["status"] != ACTIVE:
        out["why"] = f"campaign {cid} is {camp['status'] or 'missing'}, not active"
        return out
    if camp.get("step_row"):
        out["why"] = f"campaign {cid} already has an open step row ({camp['step_row']['slug']})"
        return out
    card = card_of(board_roots(mind, roots)[organ] / _board_rel(rec["path"]))
    if card is None:
        out["why"] = f"task {task} has no complete card ({rec['card_why'] or rec['card']})"
        return out
    repo = BOARDS[organ]
    home = _home(mind, repo)
    if not home:
        out["why"] = f"no GitHub home for {repo} in repos.yaml"
        return out
    day = day or _today()
    slug = out["slug"] = slug or row_slug(step, _stamp())
    pid = out["proposal"] = proposal_id or kebab(f"{cid}-{task}")
    if not _ID.fullmatch(pid):
        out["why"] = f"proposal id {pid!r} is not lowercase kebab-case"
        return out
    wt = Path(worktree)
    path = wt / PROPOSALS_DIR / f"{pid}.md"
    out["proposal_path"] = f"{repo}/{PROPOSALS_DIR}/{pid}.md"
    existing = None
    if path.exists():
        existing = path.read_text(encoding="utf-8", errors="replace")
        ruled = re.search(r"(?m)^Verdict: *(\S+)", existing)
        if ruled:
            out["why"] = (f"{out['proposal_path']} was already ruled on: its verdict is "
                          f"{repo}/{ruled.group(1)} — a new proposal for campaign {cid} needs "
                          "its own id (--proposal-id)")
            return out
        if not re.search(rf"(?m)^Campaign: *{re.escape(cid)} *$", existing):
            out["why"] = (f"{out['proposal_path']} already exists for another campaign — "
                          "choose another id (--proposal-id)")
            return out
        # An unruled proposal of this campaign in this worktree, with no Mind
        # row (checked above): an earlier run whose PR failed. Re-run: the
        # file is rewritten and the open PR found by its branch.
    camps_file = wt / CAMPAIGNS_FILE
    try:
        before = camps_file.read_text(encoding="utf-8")
        after = set_campaign_status(before, cid, AWAITING_RULING, day)
    except (OSError, ValueError) as e:
        out["why"] = f"cannot set {cid} to {AWAITING_RULING} in {camps_file}: {e}"
        return out
    proposer = card["proposer"]
    text = (f"# {title}\n\n"
            f"Campaign: {cid}\n"
            f"Proposer: {proposer}\n"
            f"Evidence: {' '.join(evidence)}\n\n"
            "A proposal drafted by Adaptation's campaign step worker, not a decision: it is "
            "never indexed in `decisions.yaml`. Merging its PR means the human has read it; "
            "only the human's ruling, in their own words, makes it a verdict.\n\n"
            "## Card\n\n"
            f"- task: `{task}` ({rec['path']})\n"
            f"- hypothesis: {card['hypothesis']}\n"
            f"- protocol: {card['protocol']}\n"
            f"- stop: {card['stop']}\n"
            f"- routes: {', '.join(card['routes'])}\n\n"
            "## Criteria\n\n"
            f"Judged as {PROPOSER_CRITERIA[proposer]}.\n\n"
            "## Reasoning\n\n"
            f"{reasoning}\n")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    camps_file.write_text(after, encoding="utf-8")
    data, why = organ_check(wt, organ)
    if not why and pid not in data["proposals"]:
        why = f"the {organ} validator does not list proposal {pid}"
    if not why and pid in {d["id"] for d in data["decisions"]}:
        why = f"{pid} is indexed in {DECISIONS_FILE}: a proposal is never a decision"
    if why:
        if existing is None:
            path.unlink()
        else:
            path.write_text(existing, encoding="utf-8")
        camps_file.write_text(before, encoding="utf-8")
        out["why"] = why
        return out
    pr = _open_pr(wt, organ, home, f"adaptation/{slug}", f"Proposal: {title}",
                  f"Adaptation proposal for campaign `{cid}` (step `{step}`), drafted by "
                  f"the {proposer} criteria: `{PROPOSALS_DIR}/{pid}.md`, unindexed, and the "
                  f"campaign set to `{AWAITING_RULING}`.\n\nMerging this PR means the human "
                  "has read the proposal, not ruled. The ruling is recorded in the human's "
                  "own words by `pyauto-brain adaptation rule`, which opens the verdict PR.",
                  [f"{PROPOSALS_DIR}/{pid}.md", CAMPAIGNS_FILE], mind, run, fake)
    out["commands"] = pr["commands"]
    if not pr["ok"]:
        out["why"] = (f"{pr['why']} — the proposal and campaigns.yaml stay written in {wt}: "
                      "re-run the same `adaptation propose` command (same --slug); it reuses "
                      "them and finds an open PR by its branch")
        return out
    out["pr"] = pr["url"]
    prompt = (f"# Adaptation step {step} — proposal\n\n"
              f"Type: experiment\nTarget: {repo}\nConsequence: judge\n\n"
              f"Campaign `{cid}` ({organ}), task `{task}`: its stop was met; the "
              f"{proposer} proposal `{out['proposal_path']}` waits for the human's "
              f"ruling.\n\nProposal PR: {pr['url']}\n")
    row = (f"\n## {slug}\n"
           f"- {STEP_KEY}: {organ}/{cid}/{task}\n"
           f"- issued: {day}\n"
           + (f"- session: {session}\n" if session else "")
           + f"- status: {AWAITING_RULING}\n"
           f"- proposal: {out['proposal_path']}\n"
           f"- workspace-pr: {pr['url']}\n"
           f"- prompt: active/{slug}.md\n")
    out["ops"] = [{"op": "write", "path": f"active/{slug}.md", "task": step, "text": prompt},
                  {"op": "append", "path": "active.md", "task": step, "text": row}]
    out["queued"], note = _queue(out["ops"], mind, ledger_dir)
    out["ok"] = True
    out["why"] = "" if out["queued"] else note
    return out


def _index_entry(fields: dict) -> str:
    """One `decisions.yaml` list item, appended as text (never a re-dump)."""
    lines = []
    for i, (k, v) in enumerate(fields.items()):
        val = json.dumps(v, ensure_ascii=False) if k == "title" else (
            f"'{v}'" if k == "date" else v)
        lines.append(("- " if i == 0 else "  ") + f"{k}: {val}")
    return "\n".join(lines) + "\n"


def _append_index(path: Path, entry: str) -> None:
    text = path.read_text(encoding="utf-8")
    text = re.sub(r"(?m)^decisions:[ \t]*\[\][ \t]*$", "decisions:", text)
    if not text.endswith("\n"):
        text += "\n"
    path.write_text(text + entry, encoding="utf-8")


def _has_entry(index_text: str, vid: str) -> bool:
    return bool(re.search(rf"(?m)^- id: {re.escape(vid)} *$", index_text or ""))


def _row_with(section: str, status: str, verdict: str, prs: list[str]) -> str:
    """A step row's section with its status set and, when `verdict` is
    given, its `- verdict:` and `- workspace-pr:` lines appended."""
    new = re.sub(r"(?m)^- status:[ \t]*.*$", f"- status: {status}", section, count=1)
    new = new.rstrip("\n") + "\n"
    if verdict:
        new += f"- verdict: {verdict}\n"
    return new + "".join(f"- workspace-pr: {p}\n" for p in prs)


def _routes_both(card: dict, organ: str) -> list[str]:
    """The other board(s) a card routes to beside `organ`'s."""
    return [o for o in BOARDS if o != organ and o in ((card or {}).get("routes") or [])]


def rule(step: str, ruling: str, source: str, *, mind: Path, worktree: Path,
         other_worktree: Path | None = None,
         status: str | None = None, title: str | None = None, verdict_id: str | None = None,
         day: str | None = None, roots: dict | None = None, gh=None, run=None,
         fake: bool | None = None) -> dict:
    """Record the human's ruling on a step parked at `awaiting-ruling`.

    Runs only in the human's own session: a shift session
    (`PYAUTO_SHIFT_WORKER` or `PYAUTO_SHIFT_LEDGER_DIR` set) refuses before
    anything is read, and the shift worker guard refuses the command too.

    Refuses an empty ruling; a source that is neither a GitHub comment URL
    nor `chat YYYY-MM-DD`; a chat date or `day` that is not a date or is in
    the future; a `status` missing or not in `RULING_STATUSES`; a row not at
    `awaiting-ruling`; a proposal PR that is not merged (read by `gh pr
    view`; fail closed); and, for a comment URL, a comment `gh api` cannot
    read or whose body does not hold `ruling` verbatim (whitespace runs
    aside). The ruling is dated `day`, else the chat's date, else the
    comment's UTC posting date (`day` may differ from it by one day, for the
    human's timezone, no more).

    Otherwise, in `worktree` (the owning board on its own branch): writes
    `decisions/<id>.md` (`Kind: verdict`, `Decision source:`, `## Ruling`
    holding `ruling` verbatim), appends its `kind: verdict` index entry,
    adds `Verdict:` to the proposal (kept, per the organs' README) and sets
    the campaign status to `status`. When the card routes to both boards,
    `other_worktree` gets a plain cross-link entry. Each tree passes its
    organ's validators, then the verdict PR(s) open (fake mode records
    them) and one Mind `edit` op moves the row to `awaiting-merge` with
    `- verdict:` and the PR lines. The op is RETURNED, never queued: the
    human's session that ran `rule` applies it through a temporary Mind
    worktree on origin/main. Nothing goes to the Cortex, which records science.

    Re-runs are idempotent. When the worktree already holds this very
    ruling (an earlier run whose PR failed), the files are reused and the
    open PR found by its branch. When the verdict PR opened but the
    cross-link PR failed, the op is still returned (`ok` false, the verdict
    PR recorded); once it is applied, the same command again opens the
    cross-link PR and returns the op that adds it.

    Returns {ok, why, step, slug, verdict, verdict_path, day, status, prs,
    commands, ops, queued (always False), experiment}. A second op
    adds the ruling to the step's latest experiment row (`_experiments`);
    `experiment` says so, or that there is no row."""
    fake = fake_mode() if fake is None else fake
    gh = gh or _gh_run
    out = {"ok": False, "why": "", "step": step, "slug": "", "verdict": "", "experiment": "",
           "verdict_path": "", "day": "", "status": status or "", "prs": [], "commands": [],
           "ops": [], "queued": False}
    refused = _human_only("rule")
    if refused:
        out["why"] = refused
        return out
    if not (ruling or "").strip():
        out["why"] = "refused: the ruling is empty — record the human's own words"
        return out
    m = _SOURCE.fullmatch((source or "").strip())
    if not m:
        out["why"] = ("refused: --source must be the ruling's comment URL or `chat YYYY-MM-DD`"
                      f" (got {source!r})")
        return out
    if status not in RULING_STATUSES:
        out["why"] = ("refused: --status is required — the campaign status the ruling sets, "
                      f"one of {', '.join(sorted(RULING_STATUSES))} (got {status!r})")
        return out
    chat = m["chat"]
    for given in [d for d in (chat, day) if d is not None]:
        bad = _day_fault(given)
        if bad:
            out["why"] = f"refused: the ruling's date {bad}"
            return out
    if chat and day is not None and day != chat:
        out["why"] = f"refused: --day {day} is not the chat's date {chat}"
        return out
    row = find_step(mind, step)
    if row is None:
        out["why"] = f"no step row for {step} in {Path(mind) / 'active.md'}"
        return out
    out.update(step=row["step"], slug=row["slug"])
    camp, rec = _record(mind, row["step"], roots)
    if rec is None:
        out["why"] = f"no campaign task for step {row['step']} on the boards"
        return out
    organ, cid = row["organ"], row["campaign"]
    repo = BOARDS[organ]
    home = _home(mind, repo)
    if not home:
        out["why"] = f"no GitHub home for {repo} in repos.yaml"
        return out
    card = card_of(board_roots(mind, roots)[organ] / _board_rel(rec["path"])) or {}
    others = _routes_both(card, organ)
    if others and other_worktree is None:
        out["why"] = (f"the card routes to both boards: pass the {BOARDS[others[0]]} "
                      "worktree for the cross-link (--other-worktree)")
        return out
    if row.get("verdict") and row.get("status") == AWAITING_MERGE and others \
            and len(row["prs"]) < 3:
        return _complete_crosslink(out, row, mind, Path(worktree), Path(other_worktree),
                                   others[0], home, run, fake)
    if row.get("status") != AWAITING_RULING or not row.get("proposal") or not row["prs"]:
        out["why"] = (f"step row {row['slug']} is {row.get('status') or '?'}, not an "
                      f"{AWAITING_RULING} proposal row")
        return out
    _, why = _merge_state(gh, row["prs"][0])
    if why:
        out["why"] = f"the proposal PR must be merged (read) first: {why}"
        return out
    if not chat:
        comment, why = read_comment(gh, source)
        if why:
            out["why"] = f"refused: {why}"
            return out
        if _norm(ruling) not in _norm(comment["body"]):
            out["why"] = (f"refused: the ruling is not in the comment {source.strip()} verbatim "
                          "— record the human's own words as they wrote them there")
            return out
        import datetime as _dt
        if day is None:
            day = comment["day"]
        elif abs(_dt.date.fromisoformat(day) - _dt.date.fromisoformat(comment["day"])).days > 1:
            out["why"] = (f"refused: --day {day} is not the day the comment was posted "
                          f"({comment['day']}, UTC)")
            return out
    day = out["day"] = day or chat or _today()
    wt = Path(worktree)
    pid = Path(row["proposal"]).stem
    prop = wt / PROPOSALS_DIR / f"{pid}.md"
    try:
        ptext = prop.read_text(encoding="utf-8")
        camps_before = (wt / CAMPAIGNS_FILE).read_text(encoding="utf-8")
        index_before = (wt / DECISIONS_FILE).read_text(encoding="utf-8")
    except OSError:
        out["why"] = f"{row['proposal']} is not in {wt} — is the proposal PR merged there?"
        return out
    vid = verdict_id or kebab(f"{pid}-verdict")
    if not _ID.fullmatch(vid):
        out["why"] = f"verdict id {vid!r} is not lowercase kebab-case"
        return out
    vtitle = " ".join((title or ptext.split("\n", 1)[0][2:]).split())
    evidence = (re.search(r"(?m)^Evidence: *(.*)$", ptext) or [None, ""])[1].split()
    rel = f"{DECISIONS_DIR}/{vid}.md"
    out["verdict_path"] = f"{repo}/{rel}"
    url = f"https://github.com/{home.split('/')[0]}/{repo}/blob/main/{rel}"
    out["verdict"] = url
    record = (f"# {vtitle}\n\n"
              f"Date: {day}\n"
              "Kind: verdict\n"
              "Decision maker: human\n"
              f"Decision source: {source.strip()}\n\n"
              "## Campaign\n\n"
              f"`{cid}` ({repo}), task `{rec['task']}`.\n"
              + (f"Hypothesis: {card['hypothesis']}\nProtocol: {card['protocol']}\n"
                 f"Stop: {card['stop']}\n" if card else "")
              + "\n## Evidence\n\n"
              + "".join(f"- {e}\n" for e in evidence)
              + f"\n## Proposal\n\n`{PROPOSALS_DIR}/{pid}.md` ({row['prs'][0]}): the "
              "proposer's reading, not the decision.\n\n"
              "## Ruling\n\n"
              f"{ruling.strip()}\n\n"
              "## Decision\n\n"
              "The ruling above, in the human's words, is the decision. Campaign status: "
              f"{status}.\n")
    named = re.search(r"(?m)^Verdict: *(\S+)", ptext)
    resumed = False
    if named:
        # An earlier run wrote a ruling here: reuse it only when it is this
        # very ruling (its PR failed); anything else is refused.
        try:
            same = (named.group(1) == rel and (wt / rel).read_text(encoding="utf-8") == record
                    and campaign_status_in(camps_before, cid) == status
                    and _has_entry(index_before, vid))
        except OSError:
            same = False
        if not same:
            out["why"] = (f"{row['proposal']} already names a verdict ({named.group(1)}) in {wt}, "
                          "and it is not this ruling — use a fresh worktree from origin/main")
            return out
        resumed = True
    else:
        if campaign_status_in(camps_before, cid) != AWAITING_RULING:
            out["why"] = f"campaign {cid} is not {AWAITING_RULING} in {wt / CAMPAIGNS_FILE}"
            return out
        if (wt / rel).exists():
            out["why"] = f"{out['verdict_path']} already exists"
            return out
    index = {"id": vid, "title": vtitle, "date": day, "url": url, "kind": "verdict",
             "campaign": cid}
    touched = {wt / CAMPAIGNS_FILE: camps_before, prop: ptext, wt / DECISIONS_FILE: index_before}
    otree = Path(other_worktree) if others else None
    if otree is not None:
        touched[otree / DECISIONS_FILE] = (otree / DECISIONS_FILE).read_text(encoding="utf-8")

    def undo(why: str) -> dict:
        for p, t in touched.items():
            p.write_text(t, encoding="utf-8")
        if not resumed:
            (wt / rel).unlink(missing_ok=True)
        out["why"] = why
        return out

    if not resumed:
        (wt / rel).parent.mkdir(parents=True, exist_ok=True)
        (wt / rel).write_text(record, encoding="utf-8")
        _append_index(wt / DECISIONS_FILE, _index_entry(index))
        prop.write_text(re.sub(r"(?m)^(Evidence:.*)$",
                               lambda x: f"{x.group(1)}\nVerdict: {rel}", ptext, count=1),
                        encoding="utf-8")
        (wt / CAMPAIGNS_FILE).write_text(set_campaign_status(camps_before, cid, status, day),
                                         encoding="utf-8")
    data, why = organ_check(wt, organ)
    mine = next((d for d in data.get("decisions") or [] if d["id"] == vid), None)
    if not why and not (mine and mine["kind"] == "verdict" and mine["date"] == day):
        why = f"the {organ} validator does not index {vid} as a verdict dated {day}"
    if not why and pid in {d["id"] for d in data["decisions"]}:
        why = f"proposal {pid} is indexed: a proposal is never a decision"
    if why:
        return undo(why)
    if otree is not None:
        other = others[0]
        if not _has_entry(touched[otree / DECISIONS_FILE], vid):
            _append_index(otree / DECISIONS_FILE, _index_entry(
                {"id": vid, "title": vtitle, "date": day, "url": url}))
        odata, why = organ_check(otree, other)
        if not why and vid not in {d["id"] for d in odata["decisions"]}:
            why = f"the {other} validator does not list the cross-link {vid}"
        if why:
            return undo(why)
    quoted = "\n".join(f"> {ln}" if ln.strip() else ">" for ln in ruling.strip().split("\n"))
    pr_body = (f"The human's ruling on campaign `{cid}` (step `{row['step']}`), in their own "
               f"words, from {source.strip()}:\n\n{quoted}\n\n"
               f"**Campaign status set by this ruling: `{status}`.**\n\n"
               f"`{rel}` (`kind: verdict`, dated {day}), indexed. Proposal: {row['prs'][0]}.")
    branch = f"adaptation/{row['slug']}-verdict"
    retry = (" — the ruling stays written in the worktree(s): re-run the same `adaptation "
             "rule` command; it reuses the files and finds an open PR by its branch")
    pr = _open_pr(wt, organ, home, branch, f"Verdict: {vtitle}", pr_body,
                  [rel, DECISIONS_FILE, CAMPAIGNS_FILE, f"{PROPOSALS_DIR}/{pid}.md"],
                  mind, run, fake)
    out["commands"] += pr["commands"]
    if not pr["ok"]:
        out["why"] = pr["why"] + retry
        return out
    out["prs"].append(pr["url"])
    xfail = ""
    if otree is not None:
        xpr = _crosslink_pr(otree, others[0], mind, branch, vtitle, url, pr["url"], run, fake)
        out["commands"] += xpr["commands"]
        if xpr["ok"]:
            out["prs"].append(xpr["url"])
        else:
            xfail = xpr["why"]
    out["ops"] = [{"op": "edit", "path": "active.md", "task": row["step"],
                   "old": row["section"],
                   "new": _row_with(row["section"], AWAITING_MERGE, out["verdict_path"],
                                    out["prs"])}]
    import _experiments  # noqa: E402 — it imports this module
    op, out["experiment"] = _experiments.ruling_op(mind, row["step"], ruling, source, day)
    if op:
        out["ops"].append(op)
    if xfail:
        out["why"] = (f"the verdict PR {pr['url']} is open, but the cross-link PR failed: "
                      f"{xfail}. Apply the Mind op (it records the verdict PR), then re-run "
                      "the same `adaptation rule` command: it opens the cross-link PR and "
                      "returns the op that adds it")
        return out
    out["ok"] = True
    return out


def _crosslink_pr(otree: Path, other: str, mind: Path, branch: str, vtitle: str, url: str,
                  verdict_pr: str, run, fake: bool) -> dict:
    ohome = _home(mind, BOARDS[other])
    if not ohome:
        return {"ok": False, "why": f"no GitHub home for {BOARDS[other]}", "commands": []}
    return _open_pr(otree, other, ohome, branch + "-xlink", f"Cross-link verdict: {vtitle}",
                    f"A plain cross-link to {url} (merge after {verdict_pr}).",
                    [DECISIONS_FILE], mind, run, fake)


def _complete_crosslink(out: dict, row: dict, mind: Path, wt: Path, otree: Path, other: str,
                        home: str, run, fake: bool) -> dict:
    """`rule` re-run on a ruled row (`awaiting-merge`, `- verdict:`) whose
    card routes to both boards but whose cross-link PR never opened: append
    the cross-link entry when absent, check it, open the PR and return the
    op that adds it to the row."""
    rel = _board_rel(row["verdict"])
    vid = Path(rel).stem
    try:
        vtext = (wt / rel).read_text(encoding="utf-8")
        otext = (otree / DECISIONS_FILE).read_text(encoding="utf-8")
    except OSError:
        out["why"] = (f"{row['verdict']} is not in {wt}, or {otree} has no {DECISIONS_FILE} — "
                      "pass the verdict branch's worktree and the other board's")
        return out
    vtitle = vtext.split("\n", 1)[0][2:].strip()
    vday = (re.search(r"(?m)^Date: *(\S+)", vtext) or [None, ""])[1]
    url = f"https://github.com/{home.split('/')[0]}/{BOARDS[row['organ']]}/blob/main/{rel}"
    out.update(verdict=url, verdict_path=row["verdict"], day=vday)
    if not _has_entry(otext, vid):
        _append_index(otree / DECISIONS_FILE, _index_entry(
            {"id": vid, "title": vtitle, "date": vday, "url": url}))
    odata, why = organ_check(otree, other)
    if not why and vid not in {d["id"] for d in odata["decisions"]}:
        why = f"the {other} validator does not list the cross-link {vid}"
    if why:
        (otree / DECISIONS_FILE).write_text(otext, encoding="utf-8")
        out["why"] = why
        return out
    branch = f"adaptation/{row['slug']}-verdict"
    xpr = _crosslink_pr(otree, other, mind, branch, vtitle, url, _waiting_pr(row), run, fake)
    out["commands"] += xpr["commands"]
    if not xpr["ok"]:
        out["why"] = xpr["why"] + " — re-run the same `adaptation rule` command"
        return out
    out["prs"] = [xpr["url"]]
    out["ops"] = [{"op": "edit", "path": "active.md", "task": row["step"],
                   "old": row["section"],
                   "new": row["section"].rstrip("\n") + f"\n- workspace-pr: {xpr['url']}\n"}]
    out["ok"] = True
    return out


def _pr_state(gh, pr: str) -> tuple[str, str]:
    """(OPEN | MERGED | CLOSED, "") of a PR, or ("", why) when unreadable."""
    res = gh(["pr", "view", pr, "--json", "state,mergedAt"], None)
    try:
        data = json.loads(res.stdout) if res.returncode == 0 else None
    except ValueError:
        data = None
    if not isinstance(data, dict) or not data.get("state"):
        return "", (f"cannot read {pr}'s state — refused (fail closed): "
                    + (getattr(res, "stderr", "") or "no state").strip()[:200])
    state = str(data["state"]).upper()
    return ("MERGED" if state == "MERGED" or data.get("mergedAt") else state), ""


def withdraw(step: str, mind: Path, *, gh=None, day: str | None = None,
             body_dir: Path | None = None, roots: dict | None = None) -> dict:
    """Withdraw a proposal or verdict whose PR the human CLOSED UNMERGED.

    Human-only, like `rule` (a shift session refuses). A closed-unmerged PR
    never reached the board's main, so the board keeps the campaign status
    it had; only the Mind row moves:

    - a proposal row (`awaiting-ruling`) whose proposal PR is closed
      unmerged, the board's main still holding the campaign at its earlier
      status: the row closes (the `lifecycle.py close` line and a body, as
      `resume`), so the campaign is eligible again and a later stop drafts
      a fresh proposal;
    - a ruled row (`awaiting-merge`, `- verdict:`) whose verdict PR and any
      cross-link PR are closed unmerged, the board's main still holding the
      campaign at `awaiting-ruling`: one Mind `edit` op puts the row back at
      `awaiting-ruling` without its verdict and PR lines, so the human can
      rule again, and a second clears the ruling on the step's experiment
      row (`experiment` says so, or that there was none).

    An open PR refuses (close it first), a merged one too (a merged proposal
    is read: rule it; a merged verdict resumes at /prm). The op or close
    line is RETURNED: the human's session applies it through a temporary
    Mind worktree on origin/main. Returns {ok, why, step, slug, kind, prs,
    ops, close, body, experiment}."""
    gh = gh or _gh_run
    out = {"ok": False, "why": "", "step": step, "slug": "", "kind": "", "prs": [],
           "ops": [], "close": "", "body": "", "experiment": ""}
    refused = _human_only("withdraw")
    if refused:
        out["why"] = refused
        return out
    row = find_step(mind, step)
    if row is None:
        out["why"] = f"no step row for {step} in {Path(mind) / 'active.md'}"
        return out
    out.update(step=row["step"], slug=row["slug"])
    if row.get("verdict") and row.get("status") == AWAITING_MERGE and len(row["prs"]) > 1:
        out["kind"], waits, want = "verdict", row["prs"][1:], AWAITING_RULING
    elif row.get("status") == AWAITING_RULING and row.get("proposal") and row["prs"]:
        out["kind"], waits, want = "proposal", row["prs"][:1], None
    else:
        out["why"] = (f"step row {row['slug']} ({row.get('status') or '?'}) is neither a "
                      "proposal nor a ruled verdict row — nothing to withdraw")
        return out
    out["prs"] = list(waits)
    for pr in waits:
        state, why = _pr_state(gh, pr)
        if why:
            out["why"] = why
            return out
        if state == "OPEN":
            out["why"] = f"{pr} is open — close it unmerged first, then withdraw"
            return out
        if state == "MERGED":
            out["why"] = (f"{pr} is merged — " + (
                "a merged proposal is read, not withdrawn: rule it (`adaptation rule "
                f"{row['step']} --ruling ... --source ... --status ...`)"
                if out["kind"] == "proposal" else
                "a merged verdict stands; /prm resumes it (`adaptation resume "
                f"{row['step']}`), and a cross-link merged alone is reverted on its board"))
            return out
    camps = board(mind, roots)
    camp = next((c for c in camps.values()
                 if c["organ"] == row["organ"] and c["id"] == row["campaign"]), None)
    have = camp["status"] if camp else ""
    if want is not None and have != want:
        out["why"] = (f"campaign {row['campaign']} is {have or 'missing'} on the {row['organ']} "
                      f"board's main, not {want} — the verdict reached main; nothing to withdraw")
        return out
    if want is None and have == AWAITING_RULING:
        out["why"] = (f"campaign {row['campaign']} is {AWAITING_RULING} on the {row['organ']} "
                      "board's main — the proposal reached main; rule it instead")
        return out
    if out["kind"] == "verdict":
        keep = re.sub(r"(?m)^- verdict:.*\n", "", row["section"])
        for pr in waits:
            keep = re.sub(rf"(?m)^- workspace-pr: {re.escape(pr)}\n", "", keep)
        out["ops"] = [{"op": "edit", "path": "active.md", "task": row["step"],
                       "old": row["section"],
                       "new": _row_with(keep, AWAITING_RULING, "", [])}]
        import _experiments  # noqa: E402 — it imports this module
        op, out["experiment"] = _experiments.unruling_op(mind, row["step"])
        if op:
            out["ops"].append(op)
        out["ok"] = True
        return out
    day = day or _today()
    body = (Path(body_dir) / f"{row['slug']}.md") if body_dir else None
    if body is None:
        import tempfile
        body = Path(tempfile.gettempdir()) / f"adaptation-{row['slug']}.md"
    out["body"] = str(body)
    refs = " ".join("{}#{}".format(*_PR_URL.search(p).groups()) for p in waits)
    out["close"] = (f"python3 scripts/lifecycle.py close {row['slug']} --date {day} "
                    f"--pr {refs} --from-file {body}")
    body.parent.mkdir(parents=True, exist_ok=True)
    body.write_text(
        f"# Adaptation step {row['step']} — proposal withdrawn\n\n"
        f"Campaign `{row['campaign']}` ({row['organ']}), task `{row['task']}`: the "
        f"proposal `{row['proposal']}` was closed unmerged by the human, so it never "
        "reached the board's main and the campaign keeps its status there.\n\n"
        f"- proposal-pr: {waits[0]} (closed unmerged)\n"
        "- next: the campaign is eligible again; a later stop drafts a fresh proposal\n",
        encoding="utf-8")
    out["ok"] = True
    return out


def status(mind: Path) -> list[dict]:
    """Every open step row of the Mind's `active.md` (`open_steps`), read only."""
    return list(open_steps(_active_text(mind)).values())


class Adaptation(Process):
    NAME = "adaptation"

    def report(self, mind: Path, brief: dict, *, roots: dict | None = None,
               planned_first: bool = True) -> list[dict]:
        """Every task record of every campaign the brief's adaptation block
        names, eligible or not, each with its `reason` ("" when eligible), in
        the block's order. A task this shift cannot run is not eligible
        (`shift_reason`). A named campaign on no board adds nothing."""
        camps, at = board(mind, roots), board_roots(mind, roots)
        out, seen, directed = [], set(), []
        for c in named(brief):
            camp = resolve(camps, c)
            # One campaign under two spellings (`tools`, `pulse:tools`) is
            # reported once, under the first (`brief --check` refuses it).
            if camp is not None and (camp["organ"], camp["id"]) in seen:
                continue
            if camp is not None:
                seen.add((camp["organ"], camp["id"]))
                if camp.get("self_directed"):
                    camp = with_suggestion(camp, mind, roots)
                    directed += [t["path"] for t in camp["tasks"]]
                camp = for_shift(camp, brief, at[camp["organ"]])
            # Each record carries the name the brief used, so the brief's
            # block routing (`_brief.record_block`) finds it.
            out += [dict(t, campaign=c) for t in (camp or {}).get("tasks") or []]
        # Planned work first: a suggestion waits for every ready planned task the brief names.
        # The watcher decides this itself, after it has read the claims on Mind's origin/main.
        planned = next((t["task"] for t in out if planned_first and t["eligible"]
                        and t["path"] not in directed), "")
        return [dict(t, eligible=False, held=True, reason=f"waits for the planned task {planned}")
                if planned and t["eligible"] and t["path"] in directed else t for t in out]

    def candidates(self, mind: Path, brief: dict, *, roots: dict | None = None) -> list[dict]:
        """The eligible records of `report`: an `active` campaign the block
        names, a `ready` task and a complete card this shift can run. A
        campaign the block does not name is never a candidate."""
        return [r for r in self.report(mind, brief, roots=roots) if r["eligible"]]

    def digest_line(self, brief: dict, mind: Path | None = None, *,
                    roots: dict | None = None) -> str:
        """One line per campaign the brief's adaptation block names:
        `Adaptation: <campaign> (<organ>) — <state>`, naming who resumes it.
        A campaign parked at `awaiting-compute-go` resumes on the human's
        `/go <packet>`, one at `awaiting-ruling` on the human's ruling; an
        eligible ready step runs, and the human's `/prm` merge of its results
        PR resumes the next step. Any other campaign gives its reason. ""
        when the brief names none."""
        ids = named(brief)
        if not ids:
            return ""
        camps, at = named_board(mind, ids, roots), board_roots(mind, roots)
        planned = next((t["task"] for c in ids if (camp := resolve(camps, c)) is not None
                        and not camp.get("self_directed")
                        for t in for_shift(camp, brief, at[camp["organ"]])["tasks"]
                        if t["eligible"]), "")
        lines = []
        for cid in ids:
            camp = resolve(camps, cid)
            if camp is None:
                both = ambiguous(camps, cid)
                lines.append(f"Adaptation: {cid} — " + (
                    f"on both the {' and '.join(both)} boards; name it "
                    + " or ".join(f"{o}:{cid}" for o in both) if both
                    else "not on the Pulse or Insight board"))
                continue
            camp = for_shift(camp, brief, at[camp["organ"]])
            head = f"Adaptation: {cid} ({camp['organ']}) — "
            status = camp["status"]
            ruled = camp.get("step_row") or {}
            if ruled.get("verdict"):
                # Ruled: the board keeps awaiting-ruling until the verdict PR
                # merges, but the ruling is given — never ask for it again.
                state = (f"ruled ({ruled['verdict']}); the verdict PR "
                         f"{_waiting_pr(ruled) or '?'} waits for your /prm "
                         f"(`pyauto-brain adaptation resume {ruled['step']}`)")
            elif status == "awaiting-compute-go":
                packet = camp["row"].get("packet") or "<packet>"
                state = f"awaiting-compute-go; resumes on the human's /go {packet}"
            elif status == AWAITING_RULING or (camp.get("step_row") or {}).get(
                    "status") == AWAITING_RULING:
                row = camp.get("step_row") or {}
                state = (f"awaiting-ruling; resumes on your ruling on {row['prs'][0]} "
                         f"(`pyauto-brain adaptation rule {row['step']} --ruling ... "
                         "--source ...`)" if row.get("prs")
                         else "awaiting-ruling; resumes on the human's ruling")
            elif status == ACTIVE and (camp.get("step_row") or {}).get("packet"):
                row = camp["step_row"]
                state = (f"step {row['step']} {row['status'] or '?'}; "
                         + (f"resumes on the human's /go {row['packet']}"
                            if row["status"] == AWAITING_COMPUTE_GO else
                            f"resumes when RAL packet {row['packet']} finishes "
                            f"(`pyauto-brain ral-packet finish {row['packet']}`)"))
            elif status == ACTIVE and camp.get("step_row"):
                row = camp["step_row"]
                pr = f" {_waiting_pr(row)}" if row.get("prs") else ""
                state = (f"step {row['step']} {row['status'] or AWAITING_MERGE}{pr}; resumes "
                         f"at the human's /prm (`pyauto-brain adaptation resume {row['step']}`)")
            elif planned and camp.get("self_directed"):
                state = f"waits for the planned task {planned}"
            else:
                ready = [t for t in camp["tasks"] if t["eligible"]]
                state = (f"{ready[0]['task']} ready; runs; the human's /prm merge of the "
                         "results PR resumes the next step") if ready \
                    else f"not eligible: {campaign_reason(camp)}"
            lines.append(head + state)
        return "\n".join(lines)


PROCESS = Adaptation()
