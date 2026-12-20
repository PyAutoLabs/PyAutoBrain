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
gives one line per named campaign and says who resumes a parked one. The
watcher's tick does not call this module yet (phase 15d): it is the seam.

Stdlib and `yaml` only. Board roots come from the Mind checkout's parent
(`_repo_paths.repo_path`), so a test fixture puts the boards beside its Mind;
`roots={"pulse": path, "insight": path}` overrides either.
"""

from __future__ import annotations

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
    if not isinstance(card, dict):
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
    if not isinstance(compute, dict) or set(compute) != COMPUTE_FIELDS:
        return f"card compute lacks exactly {', '.join(sorted(COMPUTE_FIELDS))}"
    packets = compute["packets"]
    if not isinstance(packets, int) or isinstance(packets, bool) or packets < 0:
        return "card compute packets is not a whole number"
    if compute["partition"] not in PARTITIONS:
        return f"card compute partition is not one of {', '.join(sorted(PARTITIONS))}"
    for field in ("cpu-hours", "gpu-hours"):
        if not _number(compute[field]):
            return f"card compute {field} is not a number >= 0"
    if card["proposer"] not in PROPOSERS:
        return f"card proposer is not one of {', '.join(sorted(PROPOSERS))}"
    routes = card["routes"]
    if (not isinstance(routes, list) or not routes
            or len(set(map(str, routes))) != len(routes) or not set(routes) <= ROUTES):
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
    if set(data) != {"card"}:
        return "incomplete", "the card block holds more than the card: key"
    fault = _card_fault(data["card"])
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


def board(mind: Path | None, roots: dict | None = None) -> dict[str, dict]:
    """{campaign id: {"organ", "status", "row", "tasks": [record, …]}} over
    every board, Pulse first. Each task record is
    `{path, organ, campaign, task, campaign_status, task_status, card,
    card_why, eligible, reason}`; `path` is `<organ repo>/<task path>`. A
    board that is not on disk adds nothing."""
    out: dict[str, dict] = {}
    for organ, root in board_roots(mind, roots).items():
        repo = BOARDS[organ]
        data = _load(Path(root) / CAMPAIGNS_FILE)
        for row in data.get("campaigns") or []:
            if isinstance(row, dict) and row.get("id") and row["id"] not in out:
                out[str(row["id"])] = {"organ": organ, "status": str(row.get("status") or ""),
                                       "row": row, "tasks": []}
        for t in data.get("tasks") or []:
            if not isinstance(t, dict):
                continue
            camp = out.get(str(t.get("campaign") or ""))
            if camp is None or camp["organ"] != organ:
                continue
            rel = str(t.get("path") or f"tasks/{t.get('id')}.md")
            card, why = card_state(Path(root) / rel)
            rec = {"path": f"{repo}/{rel}", "organ": organ, "campaign": str(t["campaign"]),
                   "task": str(t.get("id") or Path(rel).stem),
                   "campaign_status": camp["status"],
                   "task_status": str(t.get("status") or ""), "card": card, "card_why": why}
            rec["reason"] = _reason(rec)
            rec["eligible"] = not rec["reason"]
            camp["tasks"].append(rec)
    return out


def _reason(rec: dict) -> str:
    """Why a campaign task is not eligible, or "" when it is."""
    status = rec["campaign_status"]
    if status != ACTIVE:
        return EXCLUDED.get(status, f"campaign status {status or 'missing'}, not active")
    if rec["task_status"] != READY:
        return f"task status {rec['task_status'] or 'missing'}, not ready"
    if rec["card"] == "missing":
        return "card missing"
    if rec["card"] == "incomplete":
        return f"card incomplete ({rec['card_why']})"
    return ""


def campaign_reason(camp: dict) -> str:
    """Why a campaign has no eligible task, or "" when it has one."""
    if camp["status"] != ACTIVE:
        return EXCLUDED.get(camp["status"],
                            f"campaign status {camp['status'] or 'missing'}, not active")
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


class Adaptation(Process):
    NAME = "adaptation"

    def report(self, mind: Path, brief: dict, *, roots: dict | None = None) -> list[dict]:
        """Every task record of every campaign the brief's adaptation block
        names, eligible or not, each with its `reason` ("" when eligible), in
        the block's order. A named campaign on no board adds nothing."""
        camps = board(mind, roots)
        return [t for c in named(brief) if c in camps for t in camps[c]["tasks"]]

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
            camp = camps.get(cid)
            if camp is None:
                lines.append(f"Adaptation: {cid} — not on the Pulse or Insight board")
                continue
            head = f"Adaptation: {cid} ({camp['organ']}) — "
            status = camp["status"]
            if status == "awaiting-compute-go":
                packet = camp["row"].get("packet") or "<packet>"
                state = f"awaiting-compute-go; resumes on the human's /go {packet}"
            elif status == "awaiting-ruling":
                state = "awaiting-ruling; resumes on the human's ruling"
            else:
                ready = [t for t in camp["tasks"] if t["eligible"]]
                state = (f"{ready[0]['task']} ready; runs; the human's /prm merge of the "
                         "results PR resumes the next step") if ready \
                    else f"not eligible: {campaign_reason(camp)}"
            lines.append(head + state)
        return "\n".join(lines)


PROCESS = Adaptation()
