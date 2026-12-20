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
not imported, so the Brain reads a board without either organ's package).
A campaign without a card is reported, never picked.

`report` lists every task of the campaigns the brief names, eligible or not,
each with its reason; `candidates` keeps the eligible ones. `digest_line`
gives one line per named campaign and says who resumes a parked one. Since
phase 15d the watcher's tick plans eligible campaign tasks as steps
(`plan_record`), and `/prm` resumes a parked step (`resume`).

Stdlib and `yaml` only. Board roots come from the Mind checkout's parent
(`_repo_paths.repo_path`), so a test fixture puts the boards beside its Mind;
`roots={"pulse": path, "insight": path}` overrides either.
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
COMPUTE_FIELDS = {"packets", "partition", "cpu-hours", "gpu-hours"}
PARTITIONS = {"ral", "gpu"}
PROPOSERS = {"profiling-conductor", "samplers-faculty", "protocol"}
ROUTES = {"pulse", "insight", "cortex", "memory"}
_FENCE = re.compile(r"^```(?:yaml|yml)\s*$")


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


def _card_fault(card) -> str:
    """Why a card mapping is malformed, or "" when its shape is complete."""
    if not isinstance(card, dict) or not all(isinstance(k, str) for k in card):
        return "card is not a mapping"
    missing = sorted(FIELDS - set(card))
    if missing:
        return f"card lacks {', '.join(missing)}"
    extra = sorted(set(card) - FIELDS)
    if extra:
        return f"card has unknown field(s) {', '.join(extra)}"
    for field in TEXT_FIELDS:
        if not isinstance(card[field], str) or not card[field].strip():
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
    return ""


def card_state(path: Path) -> tuple[str, str]:
    """(state, why) of a task file's card: `complete`, `missing` (no file, no
    block, or a block without `card:`) or `incomplete` (a card whose shape
    fails, with why)."""
    import yaml
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return "missing", "task file not found"
    block, why = _card_block(text)
    if block is None:
        return ("incomplete", why) if why else ("missing", "no card")
    try:
        data = yaml.safe_load(block)
    except yaml.YAMLError:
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

def board_roots(mind: Path | None, roots: dict | None = None) -> dict[str, Path]:
    """{organ: checkout} of each board: `roots` when it names the organ, else
    the organ's checkout beside the Mind checkout (`_repo_paths.repo_path`
    of the Mind's parent, symlinks unresolved). With no Mind, the workspace root
    (`_pyauto_root.pyauto_root`)."""
    from _repo_paths import repo_path  # noqa: E402 — agents/ is on sys.path
    roots = roots or {}
    if mind is not None:
        # Not `resolve()`: a task bundle's Mind may be a symlink, and its
        # boards are the bundle's siblings, not the symlink target's.
        base = Path(mind).absolute().parent
    else:
        from _pyauto_root import pyauto_root  # noqa: E402
        base = pyauto_root()
    out = {}
    for organ, repo in BOARDS.items():
        if organ in roots:
            out[organ] = Path(roots[organ])
            continue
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
    return out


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
    if camp["status"] != ACTIVE:
        return EXCLUDED.get(camp["status"],
                            f"campaign status {camp['status'] or 'missing'}, not active")
    if camp.get("step_row"):
        return step_row_reason(camp["step_row"])
    if any(t["eligible"] for t in camp["tasks"]):
        return ""
    if not camp["tasks"]:
        return "no tasks"
    ready = [t for t in camp["tasks"] if t["task_status"] == READY]
    if not ready:
        return "no ready task"
    return f"{ready[0]['task']}: {ready[0]['reason']}"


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
        out.setdefault((organ, cid), {
            "slug": slug.strip(), "organ": organ, "campaign": cid, "task": task,
            "step": step_id(organ, cid, task), "status": status[-1] if status else "",
            "packet": packet[-1] if packet else "",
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
    pr = f" ({row['prs'][0]})" if row.get("prs") else ""
    return (f"step row {row['slug']} open in active.md{pr} — waits for the human's /prm "
            f"merge and `pyauto-brain adaptation resume {row['step']}`")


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

    Returns {ok, why, step, slug, pr, merged_at, merged_by, merge_sha,
    dispatch, body, close}."""
    gh = gh or _gh_run
    out = {"ok": False, "why": "", "step": step, "slug": "", "pr": "", "merged_at": "",
           "merged_by": "", "merge_sha": "", "dispatch": None, "body": "", "close": ""}
    row = find_step(mind, step)
    if row is None:
        out["why"] = f"no step row for {step} in {Path(mind) / 'active.md'}"
        return out
    out.update(step=row["step"], slug=row["slug"])
    if not row["prs"]:
        out["why"] = f"step row {row['slug']} names no results PR"
        return out
    pr = out["pr"] = row["prs"][0]
    res = gh(["pr", "view", pr, "--json", "state,mergedAt,mergedBy,mergeCommit"], None)
    try:
        data = json.loads(res.stdout) if res.returncode == 0 else None
    except ValueError:
        data = None
    if not isinstance(data, dict) or not data.get("state"):
        out["why"] = (f"cannot read {pr}'s merge state — refused (fail closed): "
                      + (getattr(res, "stderr", "") or "no state").strip()[:200])
        return out
    state = str(data["state"]).upper()
    if state == "OPEN":
        out["why"] = f"{pr} is not merged yet — merge it at /prm first"
        return out
    if state != "MERGED":
        out["why"] = (f"{pr} is {state.lower()} unmerged — nothing to resume; the human "
                      "decides the step row")
        return out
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
    out["close"] = (f"python3 scripts/lifecycle.py close {row['slug']} --date {day} "
                    f"--pr {repo}#{num} --from-file {body}")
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
                      "dashboard_refresh.yml by hand (the nightly refresh also ingests it): "
                      + (sent.stderr or "").strip()[:200])
        return out
    out["dispatch"]["sent"] = True
    body.parent.mkdir(parents=True, exist_ok=True)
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


def status(mind: Path) -> list[dict]:
    """Every open step row of the Mind's `active.md` (`open_steps`), read only."""
    return list(open_steps(_active_text(mind)).values())


class Adaptation(Process):
    NAME = "adaptation"

    def report(self, mind: Path, brief: dict, *, roots: dict | None = None) -> list[dict]:
        """Every task record of every campaign the brief's adaptation block
        names, eligible or not, each with its `reason` ("" when eligible), in
        the block's order. A named campaign on no board adds nothing."""
        camps = board(mind, roots)
        out = []
        for c in named(brief):
            camp = resolve(camps, c)
            # Each record carries the name the brief used, so the brief's
            # block routing (`_brief.record_block`) finds it.
            out += [dict(t, campaign=c) for t in (camp or {}).get("tasks") or []]
        return out

    def candidates(self, mind: Path, brief: dict, *, roots: dict | None = None) -> list[dict]:
        """The eligible records of `report`: an `active` campaign the block
        names, a `ready` task and a complete card. A campaign the block does
        not name is never a candidate."""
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
        camps = board(mind, roots)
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
            head = f"Adaptation: {cid} ({camp['organ']}) — "
            status = camp["status"]
            if status == "awaiting-compute-go":
                packet = camp["row"].get("packet") or "<packet>"
                state = f"awaiting-compute-go; resumes on the human's /go {packet}"
            elif status == "awaiting-ruling":
                state = "awaiting-ruling; resumes on the human's ruling"
            elif status == ACTIVE and (camp.get("step_row") or {}).get("packet"):
                row = camp["step_row"]
                state = (f"step {row['step']} {row['status'] or '?'}; "
                         + (f"resumes on the human's /go {row['packet']}"
                            if row["status"] == AWAITING_COMPUTE_GO else
                            f"resumes when RAL packet {row['packet']} finishes "
                            f"(`pyauto-brain ral-packet finish {row['packet']}`)"))
            elif status == ACTIVE and camp.get("step_row"):
                row = camp["step_row"]
                pr = f" {row['prs'][0]}" if row.get("prs") else ""
                state = (f"step {row['step']} {row['status'] or AWAITING_MERGE}{pr}; resumes "
                         f"at the human's /prm (`pyauto-brain adaptation resume {row['step']}`)")
            else:
                ready = [t for t in camp["tasks"] if t["eligible"]]
                state = (f"{ready[0]['task']} ready; runs; the human's /prm merge of the "
                         "results PR resumes the next step") if ready \
                    else f"not eligible: {campaign_reason(camp)}"
            lines.append(head + state)
        return "\n".join(lines)


PROCESS = Adaptation()
