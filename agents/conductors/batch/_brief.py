"""Shift briefs — parse and validate the `brief:` block of a batch record.

The schema is `PyAutoMind/batches/AGENTS.md` "Shift brief"; the doctrine that
makes a brief the launch act is `AUTONOMY.md` "Shift briefs and unattended
`glance`". This module only READS: `check` says whether a brief is
well-formed, and `scope` says which backlog records it admits. Nothing here
dispatches, merges or writes a file.

Every error names the key it is about (`brief.lanes: ...`), because the person
fixing a brief is reading the file, not this code.
"""

from __future__ import annotations

import datetime as _dt
import re
from pathlib import Path

from _sizing import (  # noqa: E402 — the caller puts the faculty on sys.path
    CONSEQUENCE_TIERS, LANE_VALUES, effective_consequence, effective_difficulty,
    parse_prompt,
)

# The Physiology registry (generated from config/physiology.yaml). Its
# directory goes on the path here, not by the caller: every caller already
# imports this module, and none of them knows the physiology package.
import sys as _sys  # noqa: E402

_PHYSIOLOGY_DIR = str(Path(__file__).resolve().parents[2] / "physiology")
if _PHYSIOLOGY_DIR not in _sys.path:
    _sys.path.append(_PHYSIOLOGY_DIR)
from _physiology import LIVE_PROCESSES, PROCESSES  # noqa: E402

BACKLOG_POLICIES = ("none", "fill-idle", "scoped")
#: Optional usage caps and their defaults when a brief omits them.
CAP_DEFAULTS = {"max-workers": 4, "max-sessions": 8}
#: Permission modes a real worker may run in. `auto` is the default: a worker
#: that still needs a person shows `blocked` and is parked.
#: `bypassPermissions` is never a worker mode.
WORKER_MODES = ("auto", "dontAsk", "acceptEdits")
DEFAULT_WORKER_MODE = "auto"
SCOPED_KEYS = ("epics", "tags", "tiers", "sources")
#: `scoped: sources:` values. `maintenance` is a prompt the maintenance writer
#: generated (it carries a `Source-key:` header, Phase 14.2): a maintenance
#: brief's backlog dips stay within those (Phase 14.3).
SCOPED_SOURCES = ("maintenance",)
#: The `maintenance:` block of a maintenance brief (Phase 14.3,
#: PyAutoBrain#737): the board sources its tasks come from, how many it names
#: and the Consequence tiers it may name. `gate-open:` is retired (the M3 gate
#: was granted 2026-11-29, PyAutoBrain#757): an old brief carrying it still
#: parses, and the line has no effect. A live shift's word is `--live` plus
#: `merge-cap:` above 0, as for a dev shift.
MAINTENANCE_SOURCES = ("census", "monitoring", "release", "hygiene", "timing", "noise")
MAINTENANCE_KEYS = ("sources", "cap", "tiers", "gate-open")
#: How many generated prompts a maintenance brief files and names, per
#: Consequence tier (M1, PyAutoBrain#770); `notify` shares glance's number.
#: `cap:` reads `glance 5, judge 3`; a bare integer (old briefs) sets every
#: tier to it, and a tier the line leaves out keeps its default.
MAINTENANCE_DEFAULT_CAPS = {"notify": 5, "glance": 5, "judge": 3}
MAINTENANCE_CAP_TIERS = ("notify", "glance", "judge")
#: `judge` is named and starts in a maintenance shift; it stops at an open PR
#: for `/prm`. Only `glance` (and `notify`) merge unattended, which the merge
#: gates enforce (AUTONOMY.md "`judge` maintenance tasks may start —
#: 2026-11-29").
MAINTENANCE_DEFAULT_TIERS = ("glance", "judge")
#: The goal line that names a brief a maintenance shift (the digest reads it).
MAINTENANCE_GOAL_PREFIX = "maintenance:"
_SOURCE_KEY_HEADER_RE = re.compile(r"(?m)^Source-key:[ \t]*(\S.*?)\s*$")
#: `first:` values: `glance` sorts ready glance work first.
FIRST_VALUES = ("glance",)
#: `attention:` values: whether Autonomic (master orchestrator) may start
#: attention sessions (agents/physiology/_attention.py).
#: A brief without the line is `on` (both amendments ruled 2026-12-08);
#: phase 5b wires the watcher (`_orchestrator.attend`).
ATTENTION_VALUES = ("on", "off")
ATTENTION_DEFAULT = "on"
#: The organs a shift runs on: its watcher and planner (Brain), its one Mind
#: writer (Mind) and its release path (Hands). A shift never changes them, so
#: the planner never dips a draft that targets one. A brief's named task is
#: the human's own pick and is not gated.
SELF_ORGANS = ("PyAutoBrain", "PyAutoMind", "PyAutoHands")
#: The one size `backlog: scoped` may dip beyond `queue.md`: small and
#: single-repo only.
SCOPED_REACH_DIFFICULTY = "small"
#: The late window: the watcher's digest and late sweep run from `review-at:`
#: to this long after it, and then it stops ticking the slot.
#: `batch watch --stream` ends at the same time.
LATE_WINDOW_S = 45 * 60
#: A shift issue: the brief's `issue:` value.
ISSUE_RE = re.compile(r"https://github\.com/[\w.-]+/[\w.-]+/issues/\d+")

_ITEM_RE = re.compile(r"^(\s*)-\s+(.*?)\s*$")
_KEY_RE = re.compile(r"^([a-z][a-z0-9-]*):\s*(.*)$")
# A trailing comment needs whitespace before the `#`, so `Repo#1554` and
# `#anchor` paths survive.
_COMMENT_RE = re.compile(r"\s+#\s.*$")


class BriefError(ValueError):
    """The file is not a batch record at all (unreadable, no bullets)."""


# --- parse ---------------------------------------------------------------------

def _tree(text: str) -> list[dict]:
    """The record's bullets as a tree: `{"text", "children"}` per item.

    Indentation decides nesting; the first `## ` heading (the digest, appended
    at collect) ends the record's terms.
    """
    root: list[dict] = []
    stack: list[tuple[int, list[dict]]] = [(-1, root)]
    for line in text.splitlines():
        if line.startswith("## "):
            break
        m = _ITEM_RE.match(line)
        if not m:
            continue
        indent, body = len(m.group(1).expandtabs(2)), _COMMENT_RE.sub("", m.group(2))
        while stack[-1][0] >= indent:
            stack.pop()
        node = {"text": body.strip(), "children": []}
        stack[-1][1].append(node)
        stack.append((indent, node["children"]))
    return root


def _keyed(nodes: list[dict]) -> dict[str, dict]:
    """First occurrence of each `key: value` node, by key."""
    out: dict[str, dict] = {}
    for n in nodes:
        m = _KEY_RE.match(n["text"])
        if m and m.group(1) not in out:
            out[m.group(1)] = {"value": m.group(2).strip(), "children": n["children"]}
    return out


def parse(text: str) -> dict:
    """The record's top-level keys, with the `brief:` block broken out."""
    nodes = _tree(text)
    if not nodes:
        raise BriefError("no `- key: value` bullets — not a batch record")
    top = _keyed(nodes)
    brief = top.get("brief")
    return {"top": top, "brief": _keyed(brief["children"]) if brief else None}


def _csv(value: str) -> list[str]:
    return [v for v in re.split(r"[,\s]+", value.strip()) if v]


def _iso(value: str):
    try:
        return _dt.datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None


def _nonneg_int(value: str):
    return int(value) if re.fullmatch(r"\d+", value.strip()) else None


def campaigns_of(brief: dict) -> list[str]:
    """The campaigns a brief's adaptation block names (phase 15c), in order,
    repeats dropped: its `campaigns:` children, or a comma-separated value.
    Takes a whole brief (its adaptation block's) or a block view.

    Only an Adaptation block names campaigns: a brief without `processes:`
    that carries a top-level `campaigns:` names none (`processes_errors`
    refuses it), and so does any block view but Adaptation's."""
    if has_blocks(brief):
        if ADAPTATION not in processes_of(brief):
            return []
        brief = block_view(brief, ADAPTATION)
    elif ((brief or {}).get(PROCESS_KEY) or {}).get("value", "").strip() != ADAPTATION:
        return []
    node = (brief or {}).get("campaigns")
    if not node:
        return []
    out: list[str] = []
    for v in _csv(node["value"]) + [c["text"] for c in node["children"]]:
        if v not in out:
            out.append(v)
    return out


def tasks_of(brief: dict) -> list[str]:
    """The brief's named tasks. A brief with process blocks (`processes:`)
    names the tasks of every block, in block order (`block_view`)."""
    if has_blocks(brief):
        out: list[str] = []
        for name in processes_of(brief):
            out += [t for t in tasks_of(block_view(brief, name)) if t not in out]
        return out
    node = brief.get("tasks")
    return [c["text"] for c in node["children"]] if node else []


def scoped_of(brief: dict) -> dict[str, list[str]]:
    node = brief.get("scoped")
    out = {}
    for k, v in _keyed(node["children"]).items() if node else ():
        out[k] = _csv(v["value"])
    return out


def excluded_of(brief: dict) -> tuple[set[str], dict[str, list[str]]]:
    """Excluded prompt paths, and excluded `epics:` / `tags:` lists."""
    node = brief.get("exclude")
    paths, keyed = set(), {}
    for c in node["children"] if node else ():
        m = _KEY_RE.match(c["text"])
        if m and m.group(1) in SCOPED_KEYS:
            keyed.setdefault(m.group(1), []).extend(_csv(m.group(2)))
        else:
            paths.add(c["text"])
    return paths, keyed


#: Tokens one worker session is assumed to need at least, for a session cap
#: derived from the budget: the cap is
#: `max(2 × max-workers, ceil(token-budget / SESSION_TOKEN_FLOOR))`, so the
#: token budget binds before the session count does.
SESSION_TOKEN_FLOOR = 150_000


def cap_of(brief: dict, key: str) -> int:
    """A usage cap from the brief, or its default when the brief omits it.
    With no `max-sessions:`, a brief with a `token-budget:` gets a cap derived
    from it and `max-workers:`, so a fixed session count never stops new
    starts while most of the budget is unspent."""
    value = _nonneg_int(brief.get(key, {}).get("value", ""))
    if value is not None:
        return value
    if key == "max-sessions":
        budget = _nonneg_int(brief.get("token-budget", {}).get("value", ""))
        if budget:
            return max(2 * cap_of(brief, "max-workers"), -(-budget // SESSION_TOKEN_FLOOR))
    return CAP_DEFAULTS[key]


def cap_source(brief: dict, key: str) -> str:
    """Where `cap_of` took a cap from: `brief`, `from token-budget` or `default`."""
    if _nonneg_int(brief.get(key, {}).get("value", "")) is not None:
        return "brief"
    if key == "max-sessions" and _nonneg_int(brief.get("token-budget", {}).get("value", "")):
        return "from token-budget"
    return "default"


#: The caps a `/cap` steering command may lower for one shift.
CAP_KEYS = ("merge-cap", "max-workers", "max-sessions", "token-budget")


def effective(brief: dict, counters: dict | None) -> dict:
    """The brief as this shift now runs it: a copy with each `/cap` override's
    value (`counters["caps"]`) swapped in, and each task the human `/add`ed
    (`counters["added"]`) appended to `tasks:` and taken out of `exclude:` —
    the human's newer word, as a brief that names a task again. Each path an
    attention session of Autonomic (master orchestrator) excluded
    (`counters["excluded"]`, the `add-exclude` repair, physiology-life p5b)
    is added to `exclude:` for this shift, unless the human `/add`ed it. The
    brief file is never changed; with nothing steered it is `brief` itself."""
    caps = (counters or {}).get("caps") or {}
    added = (counters or {}).get("added") or {}
    excluded = (counters or {}).get("excluded") or {}
    if not brief or not (caps or added or excluded):
        return brief
    out = dict(brief)
    for key, ov in caps.items():
        if key in CAP_KEYS and isinstance(ov, dict) and "value" in ov:
            out[key] = {**(brief.get(key) or {"children": []}), "value": str(ov["value"])}
    prompts = [a["prompt"] for a in added.values() if isinstance(a, dict) and a.get("prompt")]
    if prompts:
        tasks = brief.get("tasks") or {"value": "", "children": []}
        have = {Path(c["text"]).name for c in tasks["children"]}
        out["tasks"] = {**tasks, "children": list(tasks["children"]) + [
            {"text": p, "children": []} for p in prompts if Path(p).name not in have]}
        names = {Path(p).name for p in prompts}
        if brief.get("exclude"):
            ex = brief["exclude"]
            out["exclude"] = {**ex, "children": [c for c in ex["children"]
                                                 if Path(c["text"]).name not in names]}
        out["added"] = {"value": " ".join(sorted(names)), "children": []}
        # `/add <task> <process>` (p6c): the block each such task joins.
        routed = sorted(f"{Path(a['prompt']).name}={a['process']}" for a in added.values()
                        if isinstance(a, dict) and a.get("prompt") and a.get("process"))
        if routed:
            out[ADDED_PROCESS_KEY] = {"value": " ".join(routed), "children": []}
    names = {Path(p).name for p in prompts}
    extra = [p for p in excluded if isinstance(p, str) and Path(p).name not in names]
    if extra:
        ex = out.get("exclude") or {"value": "", "children": []}
        have = {c["text"] for c in ex["children"]}
        out["exclude"] = {**ex, "children": list(ex["children"]) + [
            {"text": p, "children": []} for p in sorted(extra) if p not in have]}
    return out


def backend_of(brief: dict) -> str:
    return brief.get("worker-backend", {}).get("value", "claude")


def support_backend(brief: dict) -> str:
    """Fresh review, close-out, update and attention sessions."""
    return brief.get("support-backend", {}).get("value", "claude")


def backend_errors(brief: dict) -> list[str]:
    backend = backend_of(brief)
    if backend not in {"claude", "codex"}:
        return ["brief.worker-backend: must be claude or codex"]
    errors = []
    support = support_backend(brief)
    if support not in {"claude", "codex"} or (support == "codex" and backend != "codex"):
        errors.append("brief.support-backend: choose claude, or codex with Codex workers")
    if backend == "codex":
        model = brief.get("codex-model", {}).get("value", "")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", model):
            errors.append("brief.codex-model: explicit Codex model id required")
        if worker_mode_of(brief) not in {"auto", "dontAsk"}:
            errors.append("brief.worker-mode: Codex supports auto or dontAsk; no acceptEdits equivalent")
        effort = brief.get("codex-effort", {}).get("value", "medium")
        if effort not in {"low", "medium", "high", "xhigh"}:
            errors.append("brief.codex-effort: must be low, medium, high or xhigh")
    elif any(k.startswith("codex-") for k in brief):
        errors.append("brief.worker-backend: codex settings require worker-backend: codex")
    return errors


def worker_mode_of(brief: dict) -> str:
    return brief.get("worker-mode", {}).get("value") or DEFAULT_WORKER_MODE


_CAP_PART_RE = re.compile(r"^([a-z]+)\s+(\d+)$")


def parse_caps(value) -> dict | None:
    """A maintenance `cap:` as {tier: n}, or None when it is malformed.
    `glance 5, judge 3` sets those tiers (the rest keep
    `MAINTENANCE_DEFAULT_CAPS`); a bare whole number sets every tier; an
    empty value is the defaults. An unknown tier, a repeated tier or a
    number that is not a whole number is malformed."""
    if isinstance(value, int) and not isinstance(value, bool):
        return {t: value for t in MAINTENANCE_CAP_TIERS} if value >= 0 else None
    value = str(value or "").strip()
    if not value:
        return dict(MAINTENANCE_DEFAULT_CAPS)
    n = _nonneg_int(value)
    if n is not None:
        return {t: n for t in MAINTENANCE_CAP_TIERS}
    caps, seen = dict(MAINTENANCE_DEFAULT_CAPS), set()
    for part in [x.strip() for x in value.split(",")]:
        m = _CAP_PART_RE.match(part)
        if not m or m.group(1) not in MAINTENANCE_CAP_TIERS or m.group(1) in seen:
            return None
        seen.add(m.group(1))
        caps[m.group(1)] = int(m.group(2))
    return caps


def caps_text(caps: dict, tiers=("glance", "judge")) -> str:
    """{tier: n} as a `cap:` value for `tiers` (`glance 5, judge 3`)."""
    return ", ".join(f"{t} {caps.get(t, 0)}" for t in tiers)


def maintenance_of(brief: dict) -> dict | None:
    """The `maintenance:` block as {sources, caps, cap, tiers}, with the
    defaults for what it omits; None when the brief has no such block.
    `caps` is {tier: n}; `cap` is their total over `tiers`, for display. A
    retired `gate-open:` line (PyAutoBrain#757) is accepted and ignored."""
    node = (brief or {}).get("maintenance")
    if node is None:
        return None
    kv = _keyed(node["children"])
    caps = parse_caps(kv.get("cap", {}).get("value", "")) \
        or dict(MAINTENANCE_DEFAULT_CAPS)
    tiers = _csv(kv["tiers"]["value"]) if "tiers" in kv else list(MAINTENANCE_DEFAULT_TIERS)
    return {"sources": _csv(kv["sources"]["value"]) if "sources" in kv
            else list(MAINTENANCE_SOURCES),
            "caps": caps, "cap": sum(caps.get(t, 0) for t in tiers),
            "tiers": tiers}


#: Why a maintenance brief (a `maintenance:` block, shadow or live) leaves a
#: task an answer released alone: only its own work runs (human ruling
#: 2026-11-28, PyAutoBrain#741) — a task it names, its own pick, or a
#: generated prompt (human ruling 2026-11-29: generated drafts are a
#: maintenance shift's own work, PyAutoBrain#762). The answer stays in hand;
#: the next ordinary shift resumes it. `scope()`, the watcher and the digest
#: say it alike.
ANSWERED_RESTART_REASON = ("answered restart — resumes in the next ordinary shift "
                           "(human ruling 2026-11-28)")


def is_maintenance(brief: dict) -> bool:
    """Whether the brief is a maintenance shift's (it has a `maintenance:` block)."""
    return maintenance_of(brief) is not None


#: Live processes the watcher has no runner for, so no brief may name them: a person runs
#: Digestion (software waste orchestrator) from a chat, or a cloud shift gives it a share.
NO_RUNNER = ("digestion",)
#: The processes a brief may name.
BRIEF_PROCESSES = tuple(n for n in LIVE_PROCESSES if n not in NO_RUNNER)


def _not_in_a_brief(name: str) -> str:
    """Why no brief may name this process."""
    if name in NO_RUNNER:
        return "the watcher cannot run it: use a chat, or a cloud shift"
    return "not live yet" if PROCESSES.get(name, {}).get("kind") == "process" else "not a process"


#: The brief line naming the process a shift runs as (epic physiology-life
#: phase 3): `process: growth` or `process: homeostasis`, the live processes
#: of config/physiology.yaml. Optional: without it the process is derived as
#: phase 1 ruled — a `maintenance:` block is Homeostasis (maintenance
#: orchestrator), any other brief Growth (dev orchestrator). A tag only: no
#: pick, cap, merge or close decision reads it.
PROCESS_KEY = "process"


def derived_process(brief: dict) -> str:
    """The process the brief's shape says: `homeostasis` with a `maintenance:`
    block, `growth` without."""
    return "homeostasis" if is_maintenance(brief) else "growth"


def process_of(brief: dict) -> str:
    """The process a shift runs as: the brief's `process:` line when it names a
    live process, else `derived_process`. `process_errors` refuses a line that
    does not; a watcher ticking such a brief still tags it by its shape."""
    if has_blocks(brief):
        live = [n for n in processes_of(brief) if n in BRIEF_PROCESSES]
        return live[0] if live else "growth"
    value = ((brief or {}).get(PROCESS_KEY) or {}).get("value", "").strip().lower()
    return value if value in BRIEF_PROCESSES and value not in BLOCK_ONLY_PROCESSES \
        else derived_process(brief or {})


def process_label(brief: dict) -> str:
    """The paired name of `process_of(brief)`: `Growth (dev orchestrator)`.
    A brief with several process blocks names each with its share:
    `Growth (dev orchestrator) 70% · Homeostasis (maintenance orchestrator) 30%`."""
    if is_multi(brief):
        return " · ".join(f"{PROCESSES[n]['label'] if n in PROCESSES else n} "
                          f"{b['share'] if b['share'] is not None else '?'}%"
                          for n, b in processes_of(brief).items())
    return PROCESSES[process_of(brief)]["label"]


def process_errors(brief: dict) -> list[str]:
    """`brief --check`'s refusals for a `process:` line (none without one): an
    unknown or not-live process, or one the brief's shape contradicts."""
    node = (brief or {}).get(PROCESS_KEY)
    if node is None or has_blocks(brief):
        return []   # beside `processes:`, `processes_errors` refuses it
    value = node["value"].strip().lower()
    if value in BLOCK_ONLY_PROCESSES:
        return [f"brief.{PROCESS_KEY}: {value} — {PROCESSES[value]['label']} runs only "
                "as a block under processes:"]
    if value not in BRIEF_PROCESSES:
        return [f"brief.{PROCESS_KEY}: {node['value'] or 'empty'} — {_not_in_a_brief(value)}; "
                "one of " + " | ".join(BRIEF_PROCESSES)]
    if value != derived_process(brief):
        shape = ("has a `maintenance:` block" if is_maintenance(brief)
                 else "has no `maintenance:` block")
        return [f"brief.{PROCESS_KEY}: {value} but the brief {shape} — a "
                "Homeostasis brief has one and a Growth brief does not"]
    return []


# --- process blocks (physiology-life phase 6a) -------------------------------------

#: The brief's process blocks: one key per process under one `processes:`
#: block, each with its `share:` of the shift's budgets and its own task
#: lists. `_keyed` keeps the first occurrence of a key, so a second
#: `process:` or `maintenance:` block would be dropped silently: processes
#: are keys under ONE `processes:` block instead. A brief without it is one
#: block, share 100, in today's `process:` / `maintenance:` shape.
PROCESSES_KEY = "processes"
#: The keys a process block may carry. `maintenance:` only in Homeostasis's,
#: `campaigns:` only in Adaptation's.
BLOCK_KEYS = ("share", "tasks", "backlog", "scoped", "exclude", "maintenance", "campaigns",
              "reviews", "topics")
#: The block keys that stand in for the brief's own in a `block_view`.
_BLOCK_VIEW_KEYS = ("tasks", "backlog", "scoped", "exclude", "maintenance", "campaigns")
#: Keys a `processes:` brief carries only inside its blocks.
_BLOCK_ONLY_KEYS = ("process", "maintenance", "tasks", "backlog", "scoped", "campaigns",
                    "reviews", "topics")
#: Adaptation (experiment orchestrator), phase 15c: its block names campaigns
#: on the Pulse and Insight boards, never Mind tasks, and it runs only as a
#: block under `processes:`.
ADAPTATION = "adaptation"
#: The processes whose work is campaigns, not Mind tasks.
CAMPAIGN_PROCESSES = (ADAPTATION,)
#: Remodelling (architecture orchestrator): its block names read-only reviews.
REMODELLING = "remodelling"
#: The processes that take no Mind task and run only as a block.
#: Reflection (knowledge review orchestrator): its block names PyAutoMemory topics.
REFLECTION = "reflection"
#: {process whose block names read-only reviews: (the key that names them, what they are)}.
REVIEW_PROCESSES = {REMODELLING: ("reviews", "reviews"), REFLECTION: ("topics", "topics")}
BLOCK_ONLY_PROCESSES = (*CAMPAIGN_PROCESSES, *REVIEW_PROCESSES)
#: The keys an Adaptation block refuses: they name or dip Mind tasks.
_MIND_TASK_KEYS = ("tasks", "backlog", "scoped", "maintenance")
#: The whole-brief share of a brief without process blocks.
WHOLE_SHARE = 100
def has_blocks(brief: dict | None) -> bool:
    """Whether the brief carries a `processes:` block."""
    return PROCESSES_KEY in (brief or {})


def _block_nodes(brief: dict) -> list[tuple[str, dict]]:
    """Each child of `processes:` as (name, node), in order, repeats kept."""
    node = (brief or {}).get(PROCESSES_KEY)
    out = []
    for c in node["children"] if node else ():
        m = _KEY_RE.match(c["text"])
        out.append((m.group(1), {"value": m.group(2).strip(), "children": c["children"]})
                   if m else (c["text"], {"value": "", "children": c["children"]}))
    return out


def processes_of(brief: dict) -> dict[str, dict]:
    """{process: {"share", "block"}}, in the brief's order. `share` is the
    block's whole-number percent (None when missing or malformed: `check`
    refuses it) and `block` its keys. A brief without `processes:` is one
    block, `process_of(brief)` at share 100, with `block` None (the brief
    itself is the block)."""
    if not has_blocks(brief):
        return {process_of(brief or {}): {"share": WHOLE_SHARE, "block": None}}
    out: dict[str, dict] = {}
    for name, node in _block_nodes(brief):
        if name not in out:
            kv = _keyed(node["children"])
            out[name] = {"share": _nonneg_int((kv.get("share") or {}).get("value", "")),
                         "block": kv}
    return out


def takes_mind_tasks(name: str) -> bool:
    """Whether process `name` takes Mind tasks: every process but Adaptation
    (experiment orchestrator), which takes campaigns, and the two that
    take read-only reviews, Remodelling (architecture orchestrator) and Reflection
    (knowledge review orchestrator)."""
    return name not in BLOCK_ONLY_PROCESSES


def _task_fallback(names: list[str], source_key: str | None = None) -> str:
    """The block an unnamed Mind task joins: Homeostasis's for a generated
    prompt (`source_key`) and Growth's for any other, else the first block
    that takes Mind tasks; "" when none does (an Adaptation-only brief)."""
    want = "homeostasis" if source_key else "growth"
    if want in names:
        return want
    return next((n for n in names if takes_mind_tasks(n)), "")


def is_multi(brief: dict | None) -> bool:
    """Whether the brief has more than one process block."""
    return has_blocks(brief) and len(processes_of(brief)) > 1


#: The key `effective` writes for `/add <task> <process>` (physiology-life
#: p6c): `<prompt name>=<process>` pairs, space-separated. Never in a file.
ADDED_PROCESS_KEY = "added-process"


def _added_block(brief: dict, name: str = "") -> str:
    """The block a task `/add`ed to a `processes:` brief joins (`effective`
    lists it under the brief's own `tasks:`): the block its `/add` named
    (`ADDED_PROCESS_KEY`, p6c) when the brief has it, else Growth's, else the
    first that takes Mind tasks — never Adaptation's; "" when none does."""
    names = list(processes_of(brief))
    if name:
        for pair in (brief.get(ADDED_PROCESS_KEY) or {}).get("value", "").split():
            task, _, p = pair.rpartition("=")
            if task == name and p in names and takes_mind_tasks(p):
                return p
    return "growth" if "growth" in names else _task_fallback(names)


def block_view(brief: dict, name: str) -> dict:
    """A brief-shaped view of one process block, so every per-brief rule
    (`scope`, `pick_reason`, `takes_answered_restart`, …) runs per block:
    the brief's shared keys (goals, caps, lanes, …) with the block's
    `tasks:`, `backlog:`, `scoped:`, `exclude:` and `maintenance:` in place
    of the brief's, and `process: <name>`. A shift-wide `exclude:` (an
    attention session's, via `effective`) holds in every block; a task the
    human `/add`ed joins `_added_block`. A brief without `processes:` is its
    own one block: the view is the brief itself, unchanged."""
    if not has_blocks(brief):
        return brief
    kv = (processes_of(brief).get(name) or {}).get("block") or {}
    out = {k: v for k, v in brief.items()
           if k not in (PROCESSES_KEY, PROCESS_KEY) + _BLOCK_VIEW_KEYS}
    for key in _BLOCK_VIEW_KEYS:
        if key in kv:
            out[key] = kv[key]
    out[PROCESS_KEY] = {"value": name, "children": []}
    top_ex = brief.get("exclude")
    if top_ex and top_ex["children"]:
        ex = out.get("exclude") or {"value": "", "children": []}
        out["exclude"] = {**ex, "children": list(ex["children"]) + list(top_ex["children"])}
    top_tasks = brief.get("tasks")
    mine = [c for c in (top_tasks or {}).get("children") or []
            if _added_block(brief, Path(c["text"]).name) == name]
    if mine:
        own = out.get("tasks") or {"value": "", "children": []}
        have = {Path(c["text"]).name for c in own["children"]}
        out["tasks"] = {**own, "children": list(own["children"]) + [
            c for c in mine if Path(c["text"]).name not in have]}
    return out


def record_block(brief: dict, name: str, source_key: str | None = None,
                 campaign: str | None = None) -> str:
    """The process block a task (prompt file name `name`) belongs to: the
    block that names it; else, unnamed, Homeostasis's for a generated prompt
    (`source_key`) and Growth's for any other — generated drafts are
    admissible only in the Homeostasis block (PyAutoBrain#741, #762, per
    block) — or the first block that takes Mind tasks when the brief has not
    that one. A brief without `processes:` has one block: `process_of(brief)`.

    A campaign task (`campaign`, phase 15c) belongs to Adaptation's block
    when that block names its campaign, else to none (""). A Mind task never
    belongs to Adaptation's; in an Adaptation-only brief it belongs to none."""
    if not has_blocks(brief):
        return process_of(brief)
    blocks = processes_of(brief)
    if campaign:
        return ADAPTATION if campaign in campaigns_of(brief) else ""
    for b in blocks:
        if takes_mind_tasks(b) and name in {Path(t).name for t in tasks_of(block_view(brief, b))}:
            return b
    return _task_fallback(list(blocks), source_key)


def record_view(brief: dict, record: dict) -> dict:
    """`block_view` of the record's own block (`record_block`)."""
    if not has_blocks(brief):
        return brief
    return block_view(brief, record_block(brief, Path(record["path"]).name,
                                          record.get("source_key"), record.get("campaign")))


def maintenance_view(brief: dict | None) -> dict | None:
    """The brief (or, with process blocks, its Homeostasis block's view) when
    it has a `maintenance:` block; else None."""
    if has_blocks(brief):
        if "homeostasis" not in processes_of(brief):
            return None
        brief = block_view(brief, "homeostasis")
    return brief if maintenance_of(brief) is not None else None


def homeostasis_only(brief: dict | None) -> bool:
    """Whether every block of the brief is a maintenance one: a brief without
    `processes:` that has a `maintenance:` block, or one whose every process
    block has one. What only a whole-Homeostasis shift is granted (the Heart
    stale exemption at launch) reads this, so a Growth block never runs
    under it."""
    if not brief:
        return False
    return all(is_maintenance(block_view(brief, n)) for n in processes_of(brief))


def processes_errors(brief: dict) -> list[str]:
    """`brief --check`'s refusals for a `processes:` block (none without one):
    a top-level key that belongs in a block, an unknown or not-live process,
    a process named twice, an unknown block key, a share outside 1-100 or
    shares summing over 100, a task named in two blocks, and `maintenance:`
    in the wrong process. A brief without one refuses only a top-level
    `campaigns:`: only an Adaptation block names campaigns."""
    if not has_blocks(brief):
        return (["brief.campaigns: only an Adaptation block under `processes:` names "
                 "campaigns"] if "campaigns" in (brief or {}) else [])
    errors = []
    for key in _BLOCK_ONLY_KEYS:
        if key in brief:
            errors.append(f"brief.{key}: not beside `processes:` — "
                          + ("each process is a block under it"
                             if key in (PROCESS_KEY, "maintenance")
                             else "it belongs in a process block"))
    nodes = _block_nodes(brief)
    if not nodes:
        return errors + ["brief.processes: empty — one block per process: "
                         + ", ".join(f"{n}:" for n in BRIEF_PROCESSES)]
    seen: set[str] = set()
    for name, node in nodes:
        if name in seen:
            errors.append(f"brief.processes.{name}: named twice — one block per process")
            continue
        seen.add(name)
        if name not in BRIEF_PROCESSES:
            errors.append(f"brief.processes.{name}: {_not_in_a_brief(name)}; one of "
                          + " | ".join(BRIEF_PROCESSES))
        if node["value"]:
            errors.append(f"brief.processes.{name}: {node['value']!r} — a block takes "
                          "no value; its `share:` and lists go under it")
        for key in _keyed(node["children"]):
            if key not in BLOCK_KEYS:
                errors.append(f"brief.processes.{name}.{key}: unknown — one of "
                              + ", ".join(BLOCK_KEYS))
    blocks = processes_of(brief)
    total = 0
    for name, b in blocks.items():
        raw = ((b["block"] or {}).get("share") or {}).get("value")
        if raw is None:
            errors.append(f"brief.processes.{name}.share: missing — a whole percent, 1-100")
        elif b["share"] is None or not 1 <= b["share"] <= 100:
            errors.append(f"brief.processes.{name}.share: {raw!r} — a whole percent, 1-100")
        else:
            total += b["share"]
    if total > 100:
        errors.append(f"brief.processes: shares sum to {total} — at most 100, carved out "
                      "of the shift's budgets, never added to them")
    owner: dict[str, str] = {}
    for name in blocks:
        node = (blocks[name]["block"] or {}).get("tasks")
        for t in [c["text"] for c in node["children"]] if node else ():
            first = owner.setdefault(Path(t).name, name)
            if first != name:
                errors.append(f"brief.processes: {t} is named in both {first} and {name} "
                              "— a task belongs to one process")
    errors.extend(_adaptation_block_errors(blocks))
    errors.extend(_review_block_errors(brief, blocks))
    for name, b in blocks.items():
        has = "maintenance" in (b["block"] or {})
        if name == "homeostasis" and not has:
            errors.append("brief.processes.homeostasis: no `maintenance:` block — a "
                          "Homeostasis block has one")
        elif name == "growth" and has:
            errors.append("brief.processes.growth.maintenance: a Growth block has none — "
                          "maintenance is Homeostasis's")
    return errors


def _adaptation_block_errors(blocks: dict[str, dict]) -> list[str]:
    """`processes_errors`' refusals for campaigns (phase 15c): an Adaptation
    block names at least one campaign, once each, and no Mind tasks; no other
    block names campaigns. Whether a named campaign exists and is eligible
    needs the boards: `check` asks `campaign_errors`."""
    errors = []
    for name, b in blocks.items():
        kv = b["block"] or {}
        if name != ADAPTATION:
            if "campaigns" in kv:
                errors.append(f"brief.processes.{name}.campaigns: only an Adaptation block "
                              "names campaigns")
            continue
        for key in _MIND_TASK_KEYS:
            if key in kv:
                errors.append(f"brief.processes.{name}.{key}: Adaptation takes campaigns, "
                              "not Mind tasks")
        node = kv.get("campaigns")
        named = (_csv(node["value"]) + [c["text"] for c in node["children"]]) if node else []
        if not named:
            errors.append(f"brief.processes.{name}.campaigns: missing or empty — name the "
                          "campaigns Adaptation may run")
        seen: set[str] = set()
        for c in named:
            if c in seen:
                errors.append(f"brief.processes.{name}.campaigns: {c} named twice")
            seen.add(c)
    return errors


def _review_block_errors(brief: dict, blocks: dict[str, dict]) -> list[str]:
    """`processes_errors`' refusals for reviews: only a Remodelling block names
    `reviews:` and only a Reflection block `topics:`, each once and well formed,
    and such a block names no Mind task."""
    import process_reflection  # noqa: E402 — the physiology directory is on sys.path
    import process_remodelling  # noqa: E402
    errors = []
    for owner, (key, what) in REVIEW_PROCESSES.items():
        title = PROCESSES[owner]["display"]
        errors += [f"brief.processes.{name}.{key}: only a {title} block names {what}"
                   for name, b in blocks.items() if name != owner and key in b["block"]]
        errors += [f"brief.processes.{owner}.{task}: {title} takes {what}, not Mind tasks"
                   for task in _MIND_TASK_KEYS if task in (blocks.get(owner) or {}).get("block", ())]
    return errors + process_remodelling.scope_errors(brief) + process_reflection.scope_errors(brief)


def campaign_refusal(camps: dict[str, dict], name: str, eligibility: bool = True) -> str:
    """Why campaign `name` cannot be named in an Adaptation block, read from
    `process_adaptation.board`'s `camps`, starting with the name: an id both
    boards hold unqualified, one on neither board, or one with no eligible
    task, with why. "" when it is eligible. `campaign_errors` and the brief
    composer's `--campaigns` (PyAutoBrain#877) both say this."""
    import process_adaptation  # noqa: E402 — the physiology directory is on sys.path
    both = process_adaptation.ambiguous(camps, name)
    if both:
        return (f"{name} — on both the {' and '.join(both)} boards; name it "
                + " or ".join(f"{o}:{name}" for o in both))
    camp = process_adaptation.resolve(camps, name)
    if camp is None:
        return f"{name} — on neither the Pulse nor the Insight board"
    if not eligibility:
        return ""
    why = process_adaptation.campaign_reason(camp)
    return f"{name} ({camp['organ']}) — not eligible: {why}" if why else ""


def campaign_duplicates(camps: dict[str, dict], names: list[str]) -> list[str]:
    """A refusal for each name that resolves to a campaign an earlier name
    already named (`tools` and `pulse:tools` are one campaign): the
    resolved (organ, id) pairs are compared, not the spellings."""
    import process_adaptation  # noqa: E402 — the physiology directory is on sys.path
    seen: dict[tuple[str, str], str] = {}
    out = []
    for name in names:
        camp = process_adaptation.resolve(camps, name)
        if camp is None:
            continue
        key = (camp["organ"], camp["id"])
        if key in seen:
            out.append(f"{name} — the same campaign as {seen[key]} ({camp['organ']}:"
                       f"{camp['id']}); name it once")
        else:
            seen[key] = name
    return out


def campaign_errors(brief: dict, mind: Path, eligibility: bool = True,
                    holds: bool = True) -> list[str]:
    """`check`'s refusals for the campaigns an Adaptation block names, read
    from the Pulse and Insight boards beside `mind` (`process_adaptation`):
    a campaign on neither board, one named twice under two spellings, or —
    with `eligibility`, the Go-time check — one with no eligible task, with
    why (`campaign_refusal`). With `holds` too, a task whose card a shift
    under this brief cannot run (`process_adaptation.shift_reason`) is not
    eligible either; the composer's `--campaigns` has no brief yet and does
    not see that. The watcher's tick passes `eligibility=False`:
    mid-shift a campaign Adaptation parked only removes its own picks (the
    digest says why), never the whole brief."""
    names = campaigns_of(brief)
    if not names:
        return []
    import process_adaptation  # noqa: E402 — the physiology directory is on sys.path
    camps = process_adaptation.named_board(mind, names if eligibility else [])
    if eligibility and holds:
        at = process_adaptation.board_roots(mind)
        camps = {k: process_adaptation.for_shift(c, brief, at[c["organ"]])
                 for k, c in camps.items()}
    whys = [campaign_refusal(camps, c, eligibility) for c in names]
    whys += campaign_duplicates(camps, names)
    return [f"brief.processes.{ADAPTATION}.campaigns: {why}" for why in whys if why]


def share_warnings(brief: dict) -> list[str]:
    """A warning, never a refusal (physiology-life p6b): a process whose share
    of `max-sessions:` rounds to 0 sessions can start nothing until the
    allocator moves an idle process's sessions to it."""
    if not is_multi(brief):
        return []
    from _allocate import split  # noqa: E402 — the physiology directory is on sys.path
    sessions = split(cap_of(brief, "max-sessions"),
                     {n: b["share"] for n, b in processes_of(brief).items()})
    return [f"brief.processes.{n}.share: rounds to 0 of max-sessions "
            f"{cap_of(brief, 'max-sessions')} — this process starts nothing until "
            "the allocator moves it an idle process's sessions"
            for n, s in sessions.items() if s == 0]


#: Why an ordinary (dev) brief keeps a generated prompt it does not name out:
#: `scope()` says it; the digest lists it with the other rejections.
DEV_SHIFT_GENERATED_REASON = ("a generated maintenance prompt (`Source-key:`) — dipped "
                              "only by a maintenance shift; a dev shift runs it only "
                              "when named (human decision 2026-11-29)")


def takes_answered_restart(brief: dict, name: str, resume: dict | None,
                           source_key: str | None = None) -> bool:
    """Whether the brief may start this task on an answer's release. Any
    brief without a `maintenance:` block may; a maintenance brief only for
    a task it names (its generated tasks, or one the human `/add`ed), its
    own pick restarted in-shift (`resume["own"]`, set by the watcher), or a
    generated prompt (`source_key`, its `Source-key:` header) — human ruling
    2026-11-28 (#741), and 2026-11-29: generated drafts are a maintenance
    shift's own work (#762)."""
    if maintenance_of(brief) is None:
        return True
    return name in {Path(t).name for t in tasks_of(brief)} \
        or bool((resume or {}).get("own")) or bool(source_key)


def dev_takes_generated(brief: dict, name: str, source_key: str | None) -> bool:
    """Whether the brief may start a task that is (`source_key`) or is not a
    generated prompt: a maintenance brief may, a dev brief only when it names
    it (`tasks:`, an `/add`). `scope()`'s `DEV_SHIFT_GENERATED_REASON` rule,
    for the watcher's in-shift restart (PyAutoBrain#762)."""
    if not source_key or is_maintenance(brief):
        return True
    added = set(_csv((brief.get("added") or {}).get("value", "")))
    return name in {Path(t).name for t in tasks_of(brief)} or name in added


def maintenance_goal(brief: dict) -> str:
    """The brief's maintenance goal line (`maintenance: …`), or ""."""
    node = (brief or {}).get("goals")
    for c in node["children"] if node else ():
        text = re.sub(r"^\d+\.\s*", "", c["text"])
        if text.lower().startswith(MAINTENANCE_GOAL_PREFIX):
            return text
    return ""


def source_key(text: str) -> str:
    """A prompt's `Source-key:` header (the maintenance writer's), or ""."""
    m = _SOURCE_KEY_HEADER_RE.search(text or "")
    return m.group(1) if m else ""


def maintenance_errors(brief: dict) -> list[str]:
    """`brief --check`'s refusals for a `maintenance:` block (none without one)."""
    node = brief.get("maintenance")
    if node is None:
        return []
    errors = []
    kv = _keyed(node["children"])
    for key in kv:
        if key not in MAINTENANCE_KEYS:
            errors.append(f"brief.maintenance.{key}: unknown — one of "
                          + ", ".join(MAINTENANCE_KEYS))
    m = maintenance_of(brief)
    bad = [x for x in m["sources"] if x not in MAINTENANCE_SOURCES]
    if bad or not m["sources"]:
        errors.append(f"brief.maintenance.sources: {', '.join(bad) or 'empty'} — a "
                      "subset of " + ", ".join(MAINTENANCE_SOURCES))
    if "cap" in kv and parse_caps(kv["cap"]["value"]) is None:
        errors.append(f"brief.maintenance.cap: {kv['cap']['value']!r} — a whole number, "
                      "or per tier as `glance 5, judge 3` (tiers "
                      + " | ".join(MAINTENANCE_CAP_TIERS) + ")")
    bad = [t for t in m["tiers"] if t not in CONSEQUENCE_TIERS]
    if bad or not m["tiers"]:
        errors.append(f"brief.maintenance.tiers: {', '.join(bad) or 'empty'} — tiers are "
                      + " | ".join(CONSEQUENCE_TIERS))
    if not maintenance_goal(brief):
        errors.append(f"brief.goals: a maintenance brief names its goal "
                      f"`{MAINTENANCE_GOAL_PREFIX} board findings …` (the digest reads it)")
    return errors


def maintenance_line(brief: dict) -> str:
    """The digest's line naming a maintenance shift, or "" for any other. A
    brief with process blocks names its Homeostasis block's, if it has one."""
    brief = maintenance_view(brief) or {}
    m = maintenance_of(brief)
    if m is None:
        return ""
    goal = maintenance_goal(brief) or MAINTENANCE_GOAL_PREFIX + " board findings"
    return (f"Maintenance shift — goal: {goal} (cap {caps_text(m['caps'], m['tiers'])}; "
            f"tiers {', '.join(m['tiers'])})")


def is_shadow(brief: dict) -> bool:
    """A shadow shift plans and records proposals but spawns nothing."""
    return brief.get("shadow", {}).get("value", "").lower() == "yes"


def lanes_of(brief: dict) -> list[str]:
    node = brief.get("lanes")
    return _csv(node["value"]) if node else []


# --- check ---------------------------------------------------------------------

def _resolve(mind: Path, path: str) -> Path | None:
    """A named task's prompt: where the brief says, or moved to `active/`."""
    for cand in (mind / path, mind / "active" / Path(path).name):
        if cand.is_file():
            return cand
    return None


def _tier(path: Path, mind: Path) -> str:
    p = parse_prompt(path, mind)
    _level, _score, factors, _derived = effective_difficulty(p)
    return effective_consequence(p, factors)[0]


def _previous_record(mind: Path, this: Path) -> Path | None:
    """The newest batch record before this one, by its date-sorted name."""
    batches = mind / "batches"
    try:
        here = this.resolve()
    except OSError:
        here = this
    older = sorted(f for f in batches.glob("*.md")
                   if f.name != "AGENTS.md" and f.resolve() != here
                   and f.name < this.name)
    return older[-1] if older else None


def _has_minutes(text: str) -> bool:
    try:
        return bool(parse(text)["top"].get("review-minutes-actual", {}).get("value"))
    except BriefError:
        return False


def origin_text(mind: Path, rel: str, ref: str = "origin/main") -> str | None:
    """`rel` as Mind's local `ref` holds it — a local, read-only `git show`,
    never a fetch. None when `mind` is not a git checkout of its own or the
    ref has no such file."""
    import subprocess
    try:
        top = subprocess.run(["git", "-C", str(mind), "rev-parse", "--show-toplevel"],
                             capture_output=True, text=True, timeout=30)
        if top.returncode != 0 or Path(top.stdout.strip()).resolve() != Path(mind).resolve():
            return None
        res = subprocess.run(["git", "-C", str(mind), "show", f"{ref}:{rel}"],
                             capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    return res.stdout if res.returncode == 0 else None


def _measured(mind: Path, prev: Path) -> bool:
    """Whether the previous record carries `review-minutes-actual:` — in the
    canonical working tree, or on Mind's local `origin/main` ref.

    No one pulls the working tree mid-shift, but a check-in pushed from a
    linked worktree of the canonical checkout moves the local `origin/main`
    ref at once, so the next tick counts it. Nothing is fetched: the
    watcher's network surface is unchanged."""
    if _has_minutes(prev.read_text(encoding="utf-8", errors="replace")):
        return True
    text = origin_text(mind, f"batches/{prev.name}")
    return bool(text) and _has_minutes(text)


def revert_errors(brief: dict, mind: Path, here: Path, text: str) -> list[str]:
    """The revert condition (physiology-life p7a, AUTONOMY.md "Autonomic
    (master orchestrator) and its interventions"): while a `wrong` ruling
    stands with no later `attention-regrant:`, a brief with attention on
    (`attention: on`, or no line: `ATTENTION_DEFAULT`) is refused. The records
    at or before this one are read as `_measured` reads them: the working
    tree and Mind's local `origin/main`, never a fetch; `text` stands in for
    this record."""
    if (brief.get("attention", {}).get("value", "").lower() or ATTENTION_DEFAULT) != "on":
        return []
    import _rulings  # noqa: E402 — agents/physiology, on the path above
    rev = _rulings.revert_standing(
        _rulings.read_records(mind, upto=here.stem, current=(here.stem, text)))
    if not rev["standing"]:
        return []
    return [f"brief.attention: on while a revert stands ({rev['record']} row "
            f"{rev['row']} ruled wrong) — write attention: off, or record the "
            "human's attention-regrant:"]


def check(path: Path, mind: Path, record: str | None = None,
          campaign_eligibility: bool = True) -> dict:
    """Validate one brief. `errors` refuse it; `warnings` do not. `record` is
    the brief's path inside Mind when `path` is a copy of it (the watcher
    ticks a copy in its slot): the calibration gate then judges it as that
    record. `campaign_eligibility=False` (the watcher's tick, mid-shift)
    skips whether each named campaign still has an eligible task: that is a
    Go-time check (`brief --check`), and a campaign Adaptation parks during
    the shift only removes Adaptation's picks. A record that already has its
    digest is a shift that ran: its brief is not refused for a step its card
    holds (`campaign_errors`' `holds`)."""
    import _digest  # noqa: E402 — deferred: _digest imports this module
    errors: list[str] = []
    warnings: list[str] = []
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
        rec = parse(text)
    except (OSError, BriefError) as e:
        return {"ok": False, "errors": [f"{path}: {e}"], "warnings": []}
    top, brief = rec["top"], rec["brief"]

    # The shift: the grant expires at review-at, so without it there is none.
    disp = _iso(top["dispatched"]["value"]) if "dispatched" in top else None
    if "dispatched" not in top:
        errors.append("dispatched: missing")
    elif disp is None:
        errors.append(f"dispatched: not an ISO timestamp ({top['dispatched']['value']!r})")
    if "review-at" not in top:
        errors.append("review-at: missing — a brief without it grants nothing "
                      "(AUTONOMY.md, \"What a batch launch is\")")
    else:
        at = _iso(top["review-at"]["value"])
        if at is None:
            errors.append(f"review-at: not an ISO timestamp ({top['review-at']['value']!r})")
        elif disp is not None and at <= disp:
            errors.append("review-at: not after dispatched:")
    warnings += drafted_effects_warnings(top)

    if brief is None:
        errors.append("brief: missing — this is a batch record, not a shift brief")
        return {"ok": False, "errors": errors, "warnings": warnings}

    if not (brief.get("goals") and brief["goals"]["children"]):
        errors.append("brief.goals: missing or empty — name at least one goal")

    # The dip policy and the `maintenance:` block: the brief's own, or each
    # process block's (`block_view`), its keys named under `processes:`.
    if has_blocks(brief):
        block_errors = processes_errors(brief)
        errors.extend(block_errors)
        if not block_errors:
            warnings.extend(share_warnings(brief))
        views = {n: block_view(brief, n) for n in processes_of(brief)
                 if n in BRIEF_PROCESSES and takes_mind_tasks(n)}
        for name, view in views.items():
            pre = f"brief.{PROCESSES_KEY}.{name}."
            errors.extend(_dip_errors(view, pre))
            errors.extend(pre + e[len("brief."):] if e.startswith("brief.maintenance")
                          else e for e in maintenance_errors(view))
        if not block_errors:
            errors.extend(campaign_errors(brief, mind, campaign_eligibility,
                                          holds=_digest.DIGEST_HEADING not in text.splitlines()))
            if campaign_eligibility and _digest.DIGEST_HEADING not in text.splitlines():
                import process_reflection  # noqa: E402
                import process_remodelling  # noqa: E402
                for owner, module in ((REMODELLING, process_remodelling),
                                      (REFLECTION, process_reflection)):
                    errors.extend(
                        f"brief.processes.{owner}.{REVIEW_PROCESSES[owner][0]}: "
                        f"{r['name']}: {r['reason']}"
                        for r in module.PROCESS.report(mind, brief) if not r["eligible"])
    else:
        views = {process_of(brief): brief}
        errors.extend(processes_errors(brief))   # only a top-level `campaigns:`
        errors.extend(_dip_errors(brief, "brief."))
        errors.extend(maintenance_errors(brief))
        errors.extend(process_errors(brief))

    for key in ("review-minutes", "merge-cap", "token-budget"):
        if key not in brief:
            errors.append(f"brief.{key}: missing")
        elif _nonneg_int(brief[key]["value"]) is None:
            errors.append(f"brief.{key}: not a whole number "
                          f"({brief[key]['value']!r})")

    for key in CAP_DEFAULTS:
        if key in brief and _nonneg_int(brief[key]["value"]) is None:
            errors.append(f"brief.{key}: not a whole number ({brief[key]['value']!r})")

    errors.extend(backend_errors(brief))
    errors.extend(attention_errors(brief))
    warnings.extend(attention_warnings(brief))
    if "worker-mode" in brief and brief["worker-mode"]["value"] not in WORKER_MODES:
        errors.append(f"brief.worker-mode: {brief['worker-mode']['value']} — one of "
                      + ", ".join(WORKER_MODES)
                      + (" (bypassPermissions is never a worker mode)"
                         if brief["worker-mode"]["value"] == "bypassPermissions" else ""))
    # `first: glance`: ready glance work starts before named judge tasks.
    if "first" in brief and brief["first"]["value"] not in FIRST_VALUES:
        errors.append(f"brief.first: {brief['first']['value'] or 'empty'} — only "
                      + " | ".join(FIRST_VALUES) + " (or leave the line out)")
    for key in ("sandbox", "shadow"):
        if key in brief and brief[key]["value"].lower() not in ("yes", "no"):
            errors.append(f"brief.{key}: {brief[key]['value']} — yes or no")

    lanes = lanes_of(brief)
    if not lanes:
        errors.append("brief.lanes: missing — any subset of "
                      + " ".join(LANE_VALUES))
    bad = [ln for ln in lanes if ln not in LANE_VALUES]
    if bad:
        errors.append(f"brief.lanes: {', '.join(bad)} — not a lane; one of "
                      + " ".join(LANE_VALUES))
    if "ral" in lanes:
        allow = _keyed(brief["ral-allowance"]["children"]) if "ral-allowance" in brief else {}
        if not allow:
            errors.append("brief.ral-allowance: missing — `lanes:` includes ral")
        for key in ("packets", "partition", "cpu-hours"):
            if allow and key not in allow:
                errors.append(f"brief.ral-allowance.{key}: missing")
        # `gpu-hours` is optional (phase 5): a brief without it grants none.
        for key in ("packets", "cpu-hours", "gpu-hours"):
            if key in allow and _nonneg_int(allow[key]["value"]) is None:
                errors.append(f"brief.ral-allowance.{key}: not a whole number")

    # Named tasks. An unresolved path warns rather than refuses: a brief kept
    # as an example outlives the prompts it names.
    tiers = []
    for view in views.values():
        maint = "maintenance" in view
        for t in tasks_of(view):
            f = _resolve(mind, t)
            if f is None:
                warnings.append(f"brief.tasks: {t} resolves to no prompt in draft/ or active/")
            else:
                tiers.append(_tier(f, mind))
                if maint and not source_key(f.read_text(encoding="utf-8", errors="replace")):
                    warnings.append(f"brief.tasks: {t} has no `Source-key:` — a maintenance "
                                    "brief names only generated prompts, none by hand")
    backlog_none = bool(views) and all(
        v.get("backlog", {}).get("value", "") == "none" for v in views.values())
    cap = _nonneg_int(brief.get("merge-cap", {}).get("value", ""))
    if cap and tiers and all(t == "judge" for t in tiers) and backlog_none:
        errors.append(f"brief.merge-cap: {cap} but every named task is judge and "
                      "backlog: none — nothing this shift may merge unattended; "
                      "set 0")

    # Calibration (batches/AGENTS.md): no new brief while the last record is
    # unmeasured. Only for a record that lives among the records.
    here = Path(mind) / record if record else path
    if here.parent.resolve() == (mind / "batches").resolve():
        prev = _previous_record(mind, here)
        if prev is not None and not _measured(mind, prev):
            errors.append(f"review-minutes-actual: missing on the previous "
                          f"record {prev.name} — measure it before a new brief")
        errors.extend(revert_errors(brief, mind, here,
                                    path.read_text(encoding="utf-8", errors="replace")))

    # The digest, once collect has appended one.
    errors += _digest.validate(path.read_text(encoding="utf-8", errors="replace"))

    return {"ok": not errors, "errors": errors, "warnings": warnings}


def _dip_errors(brief: dict, pre: str) -> list[str]:
    """`check`'s refusals for a brief's (or one process block's) dip policy:
    `backlog:`, `scoped:` and `exclude: sources:`, each named under `pre`."""
    errors = []
    backlog = brief.get("backlog", {}).get("value", "")
    if backlog not in BACKLOG_POLICIES:
        errors.append(f"{pre}backlog: {backlog or 'missing'!s} — one of "
                      + " | ".join(BACKLOG_POLICIES))
    scoped = scoped_of(brief)
    if backlog == "scoped" and not scoped:
        errors.append(f"{pre}scoped: missing — `backlog: scoped` needs epics, "
                      "tags, tiers or sources")
    for key in scoped:
        if key not in SCOPED_KEYS:
            errors.append(f"{pre}scoped.{key}: unknown — one of "
                          + ", ".join(SCOPED_KEYS))
    bad_tiers = [t for t in scoped.get("tiers", []) if t not in CONSEQUENCE_TIERS]
    if bad_tiers:
        errors.append(f"{pre}scoped.tiers: {', '.join(bad_tiers)} — tiers are "
                      + " | ".join(CONSEQUENCE_TIERS))
    _ex_paths, ex_keyed = excluded_of(brief)
    for where, vals in (("scoped", scoped.get("sources", [])),
                        ("exclude", ex_keyed.get("sources", []))):
        bad_src = [x for x in vals if x not in SCOPED_SOURCES]
        if bad_src:
            errors.append(f"{pre}{where}.sources: {', '.join(bad_src)} — one of "
                          + ", ".join(SCOPED_SOURCES))
    return errors


def attention_errors(brief: dict) -> list[str]:
    """The attention keys: `attention: on|off`, `attention-cap:` (sessions per
    shift) and `attention-tokens:` (the token sub-budget), each a whole number
    above 0. The sub-budget is carved out of `token-budget:`, never added to
    it, so it may not exceed it."""
    errors = []
    if "attention" in brief and brief["attention"]["value"].lower() not in ATTENTION_VALUES:
        errors.append(f"brief.attention: {brief['attention']['value'] or 'empty'} — "
                      + " | ".join(ATTENTION_VALUES) + " (or leave the line out)")
    for key in ("attention-cap", "attention-tokens"):
        if key in brief and not _nonneg_int(brief[key]["value"]):
            errors.append(f"brief.{key}: not a whole number above 0 "
                          f"({brief[key]['value']!r})")
    sub = _nonneg_int(brief.get("attention-tokens", {}).get("value", ""))
    total = _nonneg_int(brief.get("token-budget", {}).get("value", ""))
    if sub and total is not None and sub > total:
        errors.append(f"brief.attention-tokens: {sub} exceeds token-budget {total} — "
                      "the sub-budget is carved out of it, never added")
    return errors


def attention_warnings(brief: dict) -> list[str]:
    """A warning, never a refusal: attention is on (explicitly or by default)
    but the brief has no token budget, so its sub-budget is 0 and no attention
    session can start."""
    on = (brief.get("attention", {}).get("value", "").lower() or ATTENTION_DEFAULT) == "on"
    if on and not _nonneg_int(brief.get("token-budget", {}).get("value", "")):
        return ["brief.attention: on but no token-budget above 0 — the attention "
                "sub-budget is 0, so no attention session can start"]
    return []


def launch_errors(top: dict, brief: dict | None) -> list[str]:
    """What only a launch needs: `batch brief --check` adds these to `check`;
    the watcher does not. A live brief (not `shadow: yes`) needs its shift
    issue: the status comment, the steering commands and the digest all go
    there."""
    if brief is None or is_shadow(brief):
        return []
    issue = (top.get("issue") or {}).get("value", "").strip()
    if not issue:
        return ["issue: missing — a live brief needs its shift issue "
                "(batch brief --new creates it)"]
    if not ISSUE_RE.fullmatch(issue):
        return [f"issue: {issue!r} is not a GitHub issue URL — a live brief needs its "
                "shift issue (batch brief --new creates it)"]
    return []


# --- expected-effects: the leg-4 licence (ruling R8, 2026-12-07) -----------------

#: The marker on an `expected-effects:` line `brief --new` drafted. Leg 4
#: refuses a line that still carries it: the human confirms a line by deleting
#: the marker, so the human stays the writer of the licence (AUTONOMY.md, "Leg
#: 4 under a batch launch"; ruling R8, epic shift-reliability).
EXPECTED_EFFECTS_DRAFT_MARKER = "[draft]"
#: How much of a prompt's Witness a drafted line quotes.
_DRAFT_WITNESS_CHARS = 160


def _member_key(name: str) -> str:
    """A member's name as lines and callers compare it: a prompt path or stem,
    case, `-` and `_` alike."""
    return Path(name.strip()).stem.lower().replace("-", "_")


def draft_effect_line(member: str, libraries: list[str], witness: str = "") -> str:
    """One drafted `expected-effects:` line for a member that merges into
    `libraries`. It carries `EXPECTED_EFFECTS_DRAFT_MARKER`, so leg 4 refuses
    it until the human removes the marker."""
    libs = ", ".join(libraries)
    line = (f"{_member_key(member)}: {EXPECTED_EFFECTS_DRAFT_MARKER} merges into "
            f"{libs} and may stale {libs} release validation")
    w = " ".join((witness or "").split())
    if w:
        w = w if len(w) <= _DRAFT_WITNESS_CHARS else w[:_DRAFT_WITNESS_CHARS - 1] + "…"
        line += f" (witness: {w})"
    return line


def is_drafted(text: str) -> bool:
    """True while an `expected-effects:` line still carries the draft marker."""
    return EXPECTED_EFFECTS_DRAFT_MARKER in text.lower()


def expected_effects(top: dict) -> list[dict]:
    """The record's `expected-effects:` lines: `{"member", "text", "draft"}`
    each, in order. A line names its member before its first `:`; one with
    no `:` has member "" and licenses no one."""
    out = []
    for n in (top.get("expected-effects") or {}).get("children") or []:
        text = n["text"]
        member, sep, _ = text.partition(":")
        out.append({"member": _member_key(member) if sep else "",
                    "text": text, "draft": is_drafted(text)})
    return out


def leg4_licence(top: dict, member: str) -> dict:
    """The leg-4 matcher for one member: its confirmed `expected-effects:`
    lines, and the drafted ones it refuses.

    `ok` is True only when the member has at least one confirmed line — a
    line the human wrote, or a drafted one whose marker the human removed.
    A line still carrying the marker is never a licence. Whether a new
    YELLOW reason matches a confirmed line stays the member's reading of
    that line, as before; this only decides which lines exist to match."""
    key = _member_key(member)
    mine = [e for e in expected_effects(top) if e["member"] == key]
    lines = [e["text"] for e in mine if not e["draft"]]
    refused = [e["text"] for e in mine if e["draft"]]
    if lines:
        why = f"{len(lines)} confirmed expected-effects line(s) for {key}"
    elif refused:
        why = (f"expected-effects for {key} still carry the "
               f"{EXPECTED_EFFECTS_DRAFT_MARKER} marker — a drafted line is not a "
               "licence until the human removes the marker; no match, the run parks")
    else:
        why = f"no expected-effects line for {key} — no match, the run parks"
    return {"ok": bool(lines), "member": key, "lines": lines,
            "refused": refused, "why": why}


def drafted_effects_warnings(top: dict) -> list[str]:
    """`brief --check`'s word on each line still drafted: it launches, but
    leg 4 refuses that line until the human removes the marker."""
    return [f"expected-effects: {e['member'] or e['text']} still carries "
            f"{EXPECTED_EFFECTS_DRAFT_MARKER} — leg 4 refuses it until you confirm "
            "it by removing the marker (ruling R8)"
            for e in expected_effects(top) if e["draft"]]


# --- the organ rule for a named task ---------------------------------------------

#: The shift's own code, per organ it runs on: its watcher and planner, and the
#: reflexes and attention of Autonomic (master orchestrator) (Brain),
#: its one Mind writer and lifecycle (Mind) and its release path (all of Hands,
#: so the empty prefix). A named task that names a path here is refused at
#: `brief --check`: a shift never changes what runs it.
SELF_PATHS = {
    "PyAutoBrain": ("agents/conductors/batch/", "agents/physiology/"),
    "PyAutoMind": ("scripts/", ".github/workflows/"),
    "PyAutoHands": ("",),
}
#: Self prefixes no other repo has: unprefixed, they still name that organ's
#: code (`.github/workflows/` and `scripts/` are every repo's).
DISTINCT_PREFIXES = ("agents/conductors/batch/", "agents/physiology/")
_SELF_PREFIXES = {pre.lower() for pres in SELF_PATHS.values() for pre in pres if pre}
#: Path candidates in a prompt: any backticked token, and an unbackticked
#: token that looks like a file path (segments and a lettered extension).
_TICKED_RE = re.compile(r"`([^`\s]+)`")
_BARE_PATH_RE = re.compile(r"(?<![\w/.-])((?:[\w.-]+/)+[\w.-]+\.[A-Za-z]\w*)")
#: Mind's own records: a prompt that cites another prompt or record says
#: nothing about which code it changes, so such a path is neutral.
MIND_DOCS = ("draft/", "active/", "complete/", "batches/")


def _path_parts(token: str) -> tuple[list[str], bool] | None:
    """(lower-cased path segments, glob) of a token, or None when it is not a
    file path: a URL, `Repo#N`, an `action@ref`, a slash command (`/prm`), a
    bare `/`, or a two-segment token with no extension (`origin/main`). A
    `:line` suffix and a leading `@` or `./` are dropped; a glob keeps the
    segments before its first `*`."""
    t = token.strip().rstrip(".,;)").removeprefix("@")
    if "://" in t or "#" in t or "@" in t:
        return None
    t = re.sub(r":\d[\d,-]*$", "", t).removeprefix("./")
    glob = "*" in t
    if glob:
        t = t.split("*", 1)[0].rsplit("/", 1)[0] + "/"
    parts = [x.lower() for x in t.split("/") if x and x not in (".", "..")]
    # A self prefix written without its slash (`.github/workflows`, `scripts`)
    # is still that directory.
    if "/".join(parts) + "/" in _SELF_PREFIXES or "/".join(parts[1:]) + "/" in _SELF_PREFIXES:
        t = t.rstrip("/") + "/"
    is_dir = t.endswith("/")
    if not parts or (len(parts) == 1 and not is_dir):
        return None
    if len(parts) == 2 and not is_dir and not glob and "." not in parts[-1]:
        return None
    return parts + ([""] if is_dir else []), glob


def _own_files(mind: Path) -> dict[str, set[str]]:
    """File names of the shift's own code, per organ, for a prompt that names
    one bare (`_orchestrator.py`, `worker_template.md`): this conductor's
    directory (bar its AGENTS.md) and Mind's `scripts/`."""
    def names(d: Path, keep) -> set[str]:
        return {f.name for f in d.iterdir() if f.is_file() and keep(f)} if d.is_dir() else set()
    return {"PyAutoBrain": names(Path(__file__).parent, lambda f: f.name != "AGENTS.md"),
            "PyAutoMind": names(Path(mind) / "scripts", lambda f: f.suffix in (".py", ".sh"))}


def _classify(parts: list[str], hit: list[str], only_self: bool, organs: dict,
              known, declared: set[str]) -> str:
    """"own" | "maybe" | "other" | "neutral" for one path's segments."""
    from _sizing import normalise_repo  # noqa: E402
    # `parts` ends in "" for a directory token: its last name may then be a
    # repo (`PyAutoBrain/`), which the attribution below reads.
    rel = "/".join(x for x in parts if x) + "/"
    if rel.startswith(MIND_DOCS):
        return "neutral"          # a Mind record, wherever its folder is named
    # An explicit repo segment (never the file name itself) attributes the path.
    at = next((i for i, seg in enumerate(parts[:-1])
               if normalise_repo(seg) in organs or normalise_repo(seg) in known), None)
    if at is not None:
        organ = organs.get(normalise_repo(parts[at]))
        rest = "/".join(x for x in parts[at + 1:] if x) + "/"
        if rest == "/":
            return "neutral"                       # the repo itself, not a path in it
        if organ and any(rest.startswith(pre.lower()) for pre in SELF_PATHS[organ]):
            return "own"
        if organ == "PyAutoMind" and rest.startswith(MIND_DOCS):
            return "neutral"
        # A path in a repo the task declares shows what it changes; one in a
        # repo it does not declare shows nothing either way.
        return "other" if normalise_repo(parts[at]) in declared else "neutral"
    # A multi-segment self prefix found anywhere (a worktree or absolute path).
    # Inside a longer path only (a worktree or an absolute path), and only
    # for an organ this task targets: at the start it is plainly unprefixed,
    # which `cands` judges below (another repo's `.github/workflows/` is not
    # Mind's).
    # A prefix only that organ has (`DISTINCT_PREFIXES`) is its code at the
    # start of a path too, whatever else the task declares.
    deep = any(rel.startswith(pre) or f"/{pre}" in rel[1:] for pre in DISTINCT_PREFIXES) \
        or any(f"/{pre.lower()}" in rel[1:]
               for o in hit for pre in SELF_PATHS[o] if pre.count("/") > 1)
    cands = [o for o in hit if any(rel.startswith(pre.lower()) for pre in SELF_PATHS[o])]
    if deep or (cands and only_self):
        return "own"
    return "maybe" if cands else "other"


def organ_findings(name: str, path: Path, mind: Path) -> tuple[list[str], list[str], list[str]]:
    """(errors, warnings, notes) of the organ rule for one named task.

    A named task is the human's pick, so the dip rule (`_batch.self_organ_why`)
    does not gate it; this says at launch whether it would change what runs
    the shift, for a task that targets an organ the shift runs on:

    - refused when it names the shift's own code: a path under an organ's
      `SELF_PATHS` with that organ written in it, under a multi-segment self
      prefix anywhere in the path, unprefixed when the task declares only
      self organs, or a bare file name of that code;
    - a warning when an unprefixed path could be a self organ's own code but
      the task also declares another repo (the human's call), or when it names
      no path that shows what it changes;
    - otherwise passed, with a line saying so. A path in an undeclared repo,
      a repo name alone and a Mind record (`MIND_DOCS`) show nothing either way."""
    from _sizing import KNOWN_REPOS, normalise_repo  # noqa: E402 — on sys.path
    p = parse_prompt(path, mind)
    text = p.get("text") or ""
    organs = {normalise_repo(o): o for o in SELF_ORGANS}
    # The `Target:` header (every repo it names), else `parse_prompt`'s
    # target (the draft's folder); then the `Repos:` block.
    head = re.search(r"(?m)^Target:[ \t]*(.+)$", text)
    targets = re.findall(r"[\w.-]+", head.group(1)) if head else [p.get("target") or ""]
    declared = {normalise_repo(x) for x in [*targets,
                                            *re.findall(r"(?m)^- (\S+)", _repos_block(p))] if x}
    hit = [organs[k] for k in organs if k in declared]
    if not hit:
        return [], [], []
    only_self = declared <= set(organs)
    own_files = _own_files(mind)
    bare_names = {n for o in hit for n in own_files.get(o, ())}
    own, maybe, paths = [], [], []
    for n in sorted(bare_names):
        if re.search(rf"(?<![\w/.-]){re.escape(n)}(?![\w-])", text):
            own.append(n)
    for tok in dict.fromkeys(_TICKED_RE.findall(text) + _BARE_PATH_RE.findall(text)):
        got = _path_parts(tok)
        if got is None:
            continue
        kind = _classify(got[0], hit, only_self, organs, KNOWN_REPOS, declared)
        rel = "/".join(x for x in got[0] if x)
        if kind == "own":
            own.append(rel)
        elif kind == "maybe":
            maybe.append(rel)
        elif kind == "other" and not got[1]:
            paths.append(rel)
    if own:
        return [f"organ rule: {name} names {own[0]} — the shift's own watcher, writer "
                "or release path; a shift never changes it (run it in chat)"], [], []
    if maybe:
        return [], [f"organ rule: {name} names {maybe[0]}, which may be "
                    f"{'/'.join(hit)} code the shift runs on, and declares other repos "
                    "too — the human decides"], []
    if not paths:
        return [], [f"organ rule: {name} targets {', '.join(hit)} and names no path that "
                    "shows what it changes — the human decides whether it touches the "
                    "watcher, writer or release path"], []
    return [], [], [f"organ rule: {name} targets {', '.join(hit)} but names only "
                     f"{', '.join(paths[:3])}" + (" …" if len(paths) > 3 else "")
                     + " — not the watcher, writer or release path; passes"]


# --- the Mind rule: what no shift can finish (PyAutoBrain#942) ---------------------

#: The repo no shift worker commits to (`bin/worker_git_hooks/pre-commit`).
MIND_REPO = "PyAutoMind"
_PATHS_LINE_RE = re.compile(r"(?m)^Paths:[ \t]*(`.+)$")


def mind_refusal(repos: list[str], paths: list[str], mind: Path) -> str:
    """Why no shift can finish a task that edits PyAutoMind, or "".

    A worker's commit there is refused by its git hook. All it can do is hand
    the orchestrator an op on a ledger file, so the accepted paths are the
    ledger's own (`ledger_merge.is_ledger_path` of the checkout at `mind`,
    which `shift_ledger.py` judges by), never a copy.

    `repos` is in the prompt's order: a path with no repo in front of it is in
    the first. A task whose every path is in another repo, and that PyAutoMind
    only showed first, passes. One that names no PyAutoMind file, or whose
    accepted paths cannot be read, does not: a task that may be one no shift
    can finish is never named."""
    from _sizing import KNOWN_REPOS, normalise_repo  # noqa: E402 — on sys.path
    me, names = normalise_repo(MIND_REPO), [normalise_repo(r) for r in repos if r]
    if me not in names:
        return ""
    mine = []
    for p in paths:
        head, sep, rest = p.partition("/")
        owner = normalise_repo(head) if sep else ""
        if owner not in KNOWN_REPOS and owner not in names:
            owner, rest = names[0], p
        if owner == me:
            mine.append(rest)
    cannot = (f"a shift worker cannot commit to {MIND_REPO}, only hand in changes to its "
              "ledger files: do it in a chat")
    if not mine:
        return "" if paths and names[0] == me else \
            f"it changes {MIND_REPO} and names no file there; {cannot}"
    import _mind_writer  # noqa: E402 — deferred: only a Mind task needs it
    try:
        accepts = _mind_writer._ledger_merge(mind).is_ledger_path
        code = [p for p in mine if not accepts(p)]
    except Exception as exc:  # noqa: BLE001 — unread is not accepted
        return (f"it changes {MIND_REPO}/{mine[0]}, and which files the ledger accepts could "
                f"not be read ({type(exc).__name__}); {cannot}")
    return f"it changes {MIND_REPO}/{code[0]}; {cannot}" if code else ""


def _prompt_repos(text: str, mind: Path, path: Path | None) -> list[str]:
    """The repos a prompt says it changes, in its order: its `Repos:` block, else
    every one its `Target:` names, else the folder it is filed in. A backtick or an
    owner in front of a name (`owner/repo`) is left out."""
    from _sizing import KNOWN_REPOS, normalise_repo  # noqa: E402 — on sys.path
    head = re.search(r"(?m)^Target:[ \t]*(.+)$", text)
    found = re.findall(r"(?m)^- (\S+)", _repos_block({"text": text})) or \
        (re.findall(r"[\w./-]+", head.group(1)) if head else [])
    if not found and path:
        found = [parse_prompt(path, mind).get("target") or ""]
    found = [r.strip("`:,") for r in found]
    return [r if normalise_repo(r) in KNOWN_REPOS else r.partition("/")[2] or r for r in found]


def mind_task_why(text: str, mind: Path, path: Path | None = None) -> str:
    """`mind_refusal` for a prompt (filed at `path`), from its `_prompt_repos` and
    the files it names: a generated one's `Paths:` line, which the maintenance
    writer gives it, else every path in the text."""
    if source_key(text):
        line = _PATHS_LINE_RE.search(text)
        paths = re.findall(r"`([^`]+)`", line.group(1)) if line else []
    else:
        paths = [t for t in dict.fromkeys(_TICKED_RE.findall(text) + _BARE_PATH_RE.findall(text))
                 if _path_parts(t)]
    paths = [re.sub(r"(?::\d+(?:-\d+)?)+$", "", p) for p in paths]  # `open.md:12`
    return mind_refusal(_prompt_repos(text, mind, path), paths, mind)


def mind_findings(name: str, path: Path, mind: Path,
                  maintenance: bool) -> tuple[list[str], list[str]]:
    """(errors, warnings) of the Mind rule for one named task. A maintenance
    shift refuses a generated prompt no shift can finish. It warns on a
    hand-written one, whose paths may only be cited, and any other shift warns
    on a generated one."""
    text = path.read_text(encoding="utf-8", errors="replace")
    generated = bool(source_key(text))
    why = mind_task_why(text, mind, path) if generated or maintenance else ""
    line = [f"brief.tasks: {name} cannot be finished in a shift — {why}"] if why else []
    return (line, []) if generated and maintenance else ([], line)


def _repos_block(p: dict) -> str:
    m = re.search(r"^Repos:\n((?:- .+\n)+)", p.get("text") or "", re.M)
    return m.group(1) if m else ""


# --- scope ---------------------------------------------------------------------

def scope(records: list[dict], brief: dict) -> tuple[list[dict], list[tuple[str, str]], list[str]]:
    """Split survey records into what the brief admits and what it does not.

    Named tasks first (returned as the order the planner must honour), then
    the dip policy. Backlog the brief does not cover is never dipped.

    Each record is decided by its own process block (`record_view`, phase
    6a): a brief without `processes:` is its own one block, so it decides
    exactly as before.
    """
    if not has_blocks(brief):
        # A campaign record is admitted only by an Adaptation block that
        # names its campaign: a brief without blocks has none.
        camps = [(r["path"], CAMPAIGN_UNNAMED_REASON) for r in records if r.get("campaign")]
        kept, rejected, named = _scope([r for r in records if not r.get("campaign")], brief)
        return kept, camps + rejected, named
    kept, rejected = [], []
    for r in records:
        block = record_block(brief, Path(r["path"]).name, r.get("source_key"),
                             r.get("campaign"))
        if not block:
            rejected.append((r["path"], CAMPAIGN_UNNAMED_REASON if r.get("campaign")
                             else NO_BLOCK_REASON))
            continue
        if r.get("campaign"):
            k, rej = _scope_campaign(r, block_view(brief, block))
        else:
            k, rej, _named = _scope([r], block_view(brief, block))
        kept += k
        rejected += rej
    return kept, rejected, tasks_of(brief)


#: `scope`'s reason for a Mind task no block of a `processes:` brief takes
#: (an Adaptation-only brief), and for a campaign task whose campaign the
#: Adaptation block does not name (phase 15c).
NO_BLOCK_REASON = "no process block of this brief takes it"
CAMPAIGN_UNNAMED_REASON = "campaign not named by the brief's adaptation block"


def _scope_campaign(r: dict, view: dict) -> tuple[list[dict], list[tuple[str, str]]]:
    """`scope` for a campaign task in the Adaptation block that names its
    campaign: kept unless `exclude:` names its task file or campaign, or
    `process_adaptation` found it ineligible (its `reason`). No dip policy
    applies: the block named it."""
    ex_paths, _ex_keyed = excluded_of(view)
    ex_names = {Path(p).name for p in ex_paths}
    # A planned step's path is its step path; `task_path` is the task file.
    names = {Path(r["path"]).name, Path(r.get("task_path") or r["path"]).name}
    if names & ex_names or r["campaign"] in ex_names:
        return [], [(r["path"], "excluded by the brief")]
    if r.get("eligible") is False:
        return [], [(r["path"], r.get("reason") or "not eligible")]
    # A planned step declares its lane (phase 15d): the brief's `lanes:` binds.
    lanes = set(lanes_of(view)) or {"any"}
    if r.get("lane") and r["lane"] not in lanes:
        return [], [(r["path"], f"lane {r['lane']} not in the brief's lanes")]
    return [r], []


def _scope(records: list[dict], brief: dict) -> tuple[list[dict], list[tuple[str, str]], list[str]]:
    """`scope` for one block: a brief without `processes:`, or a `block_view`."""
    named = tasks_of(brief)
    named_names = {Path(t).name for t in named}
    backlog = brief.get("backlog", {}).get("value", "none")
    scoped = scoped_of(brief)
    ex_paths, ex_keyed = excluded_of(brief)
    ex_names = {Path(p).name for p in ex_paths}
    lanes = set(lanes_of(brief)) or {"any"}
    # `/add`ed this shift (`effective`): no `exclude:` rule holds it back.
    added = set(_csv(brief.get("added", {}).get("value", "")))
    maintenance = is_maintenance(brief)

    kept, rejected = [], []
    for r in records:
        name = Path(r["path"]).name
        themes = set(r.get("themes") or [])
        if name not in added and (name in ex_names or r.get("epic") in ex_keyed.get("epics", [])
                                  or themes & set(ex_keyed.get("tags", []))
                                  or _source_match(r, ex_keyed.get("sources", []))):
            rejected.append((r["path"], "excluded by the brief"))
            continue
        # A maintenance brief runs only its own work (a generated prompt
        # is its own): any other task an answer released waits for the
        # next ordinary shift, answer kept.
        if r.get("resume") and not takes_answered_restart(
                brief, name, r["resume"] if isinstance(r["resume"], dict) else None,
                r.get("source_key")):
            rejected.append((r["path"], ANSWERED_RESTART_REASON))
            continue
        # The shift-type rule (human decision 2026-11-29, "keep them
        # separate"): only a maintenance shift dips a generated prompt
        # (fill-idle, scoped, an answered restart). A dev shift runs one only
        # when it names it in `tasks:` or the human `/add`s it.
        if r.get("source_key") and not maintenance \
                and name not in named_names and name not in added:
            rejected.append((r["path"], DEV_SHIFT_GENERATED_REASON))
            continue
        # A task an answer released (the inbox) is the human's word, as
        # naming it would be: no dip policy keeps it out.
        if name not in named_names and not r.get("resume"):
            if backlog == "none":
                rejected.append((r["path"], "outside the brief (backlog: none)"))
                continue
            if backlog == "scoped" and not _scoped_match(r, scoped):
                rejected.append((r["path"], "outside the brief's scoped backlog"))
                continue
        if (r.get("lane") or "any") not in lanes:
            rejected.append((r["path"], f"lane {r.get('lane')} not in the brief's lanes"))
            continue
        kept.append(r)
    return kept, rejected, named


def _source_match(record: dict, sources: list[str]) -> str:
    """The `sources:` value a record carries, or "": `maintenance` is a
    prompt with a `Source-key:` header (survey's `source_key`)."""
    if "maintenance" in sources and record.get("source_key"):
        return "maintenance"
    return ""


def _scoped_match(record: dict, scoped: dict[str, list[str]]) -> str:
    """The `scoped:` rule a record matches, as the digest names it; "" if none.

    `sources:` narrows the others: with it, a record must carry one of those
    sources, AND match an `epics:`/`tags:`/`tiers:` rule when any is given."""
    sources = scoped.get("sources", [])
    if sources:
        src = _source_match(record, sources)
        if not src:
            return ""
        rest = {k: v for k, v in scoped.items() if k != "sources" and v}
        if not rest:
            return f"scoped source {src}"
        rule = _scoped_match(record, rest)
        return f"{rule} · source {src}" if rule else ""
    if record.get("epic") in scoped.get("epics", []):
        return f"scoped epic {record['epic']}"
    tags = sorted(set(record.get("themes") or []) & set(scoped.get("tags", [])))
    if tags:
        return f"scoped tag {tags[0]}"
    if record.get("consequence") in scoped.get("tiers", []):
        return f"scoped tier {record['consequence']}"
    return ""


def pick_reason(record: dict, brief: dict) -> str:
    """Why the brief admits this record, then why it ranked where it did — the
    digest's one-line `why:`.

    Recorded at dispatch, when the record is in hand: by `review-at:` the
    prompt may have moved to `complete/` and its headers with it. Read from
    the record's own process block (`record_view`).
    """
    if record.get("campaign") and has_blocks(brief):
        return ("named campaign" if record_block(brief, "", None, record["campaign"])
                else "NOT RECORDED")
    brief = record_view(brief, record)
    if Path(record["path"]).name in {Path(t).name for t in tasks_of(brief)}:
        return "named task"
    backlog = brief.get("backlog", {}).get("value", "none")
    if backlog == "fill-idle":
        rule = "backlog: fill-idle"
    elif backlog == "scoped":
        rule = _scoped_match(record, scoped_of(brief))
    else:
        rule = ""
    if not rule:
        if not record.get("resume"):
            return "NOT RECORDED"
        # Admitted by the answer alone (`scope()`'s resume exemption), not a
        # dip rule: say so, rather than the digest's missing-rule marker.
        rule = RESUME_RULE
    rank = rank_note(record)
    return f"{rule} · {rank}" if rank else rule


#: The rule a resumed pick ran under when no dip rule covers it.
RESUME_RULE = "the answer's release (no dip rule applies)"


def rank_note(record: dict) -> str:
    """The planner's order, as it applied to this record (`_batch.plan`):
    queue.md position first; below the queue, priority, then cheapest review,
    then a recent `Verified:` stamp, then the path — so a tie is alphabetical,
    and says so."""
    parts = []
    if record.get("queued"):
        parts.append(f"queue.md #{record['queue_rank'] + 1}"
                     + (f" via epic {record['queued_via']}" if record.get("queued_via") else ""))
    elif "queue_rank" in record:
        parts.append("not in queue.md")
        parts.append(f"priority {record.get('priority') or 'normal'}")
        if record.get("review_minutes") is not None:
            parts.append(f"~{record['review_minutes']} review-min")
        if record.get("recently_verified"):
            parts.append("premise verified recently")
    if record.get("epic"):
        phase = record.get("phase")
        parts.append(f"epic {record['epic']}" + (f" phase {phase:g}" if isinstance(phase, (int, float))
                                                 and phase != float("inf") else ""))
    return " · ".join(parts)
