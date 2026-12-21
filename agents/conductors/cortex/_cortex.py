#!/usr/bin/env python3
"""agents/conductors/cortex/_cortex.py — core for the Cortex Agent.

The Cortex Agent is the *learning function* of PyAutoBrain: the conductor
over PyAutoCortex, the organ where the organism keeps track of what is true.
The Cortex is **one ledger per science project** (`projects/<key>.md`): a
`## Now` the human rewrites, the `## Runs` on the cluster right now, and a
dated `## Log`, newest first. This conductor renders that ledger as the
board, reads the ledger back by project, and — on the laptop, where the
science actually lives — pulls every active project through its own sync CLI
and shows where each run stands. It **records cluster facts and the human's
words, never a verdict of its own**: it never scores a
result, never drafts a ruling, never writes a `result` or `lesson` entry —
those are the human's words, written on their ask through the Cortex's own
`scripts/cortex.py`. The same split as Heart ↔ vitals and Gut ↔ hygiene.

Three constraints shape this module:

- **Stdlib only (plus PyYAML through the Cortex script), and Mind-free.** The
  renderer runs bare inside the Cortex's own `dashboard_refresh.yml`, which
  checks out no PyAutoMind, so nothing from the Mind's conductors is imported.
- **The Cortex script is the API.** `<cortex_root>/scripts/cortex.py` exposes
  pure functions (`load_projects`, `load_ledgers`, `check_problems`,
  `issue_block`, `issue_url`) and is imported at runtime from the resolved
  root, so this conductor always reads the schema the checkout implements.
- **No path is named here.** Science projects live outside the workspace;
  the one place that carries such a path is the Cortex's own `projects.yaml`,
  and every path this module prints is read from a row of it at runtime.

The verbs split along the one line the surfaces actually draw: a science
project's `local_path` is a laptop path, so only the laptop can pull it,
while stamping and rendering the board work anywhere.

Verbs: `pull [--project KEY] [--dry-run]` (the laptop leg) · `checkin
[--dry-run|--apply] [--push|--no-push] [--project KEY]` (the door, reaches no
cluster) · `census [--json]` · `drift [--science-root PATH] [--json]`
(the laptop Science tree against `projects.yaml`; reads, never writes) ·
`birth <key> --category active|development --assistant A --summary S
[--writeup NAME] [--apply] [--no-push]` (a scaffolded project's row and
ledger, written by the Cortex's own `cortex.py birth` on
`claude/birth-<key>`) ·
`dashboard --check|--apply` (`--apply`, like the check-in, also writes
the status tables to `<science_root>/STATE.md` when that root is on this
machine) · `issue [--project KEY] [--apply]`.

Exit codes: 0 ok · 1 dashboard drift (the `dashboard_refresh.yml` contract),
a failed pull, a tree that does not check, or an error-severity Science drift
finding · 2 bad args / no Cortex
checkout / no project's `local_path` is on this machine · 3 the Cortex tree
could not be read.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import html as _html
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

BRAIN_HOME = Path(__file__).resolve().parents[3]

# The one workspace-root resolver (agents/_pyauto_root.py, mirrored by
# bin/_pyauto_root.sh) — never a literal path.
sys.path.insert(0, str(BRAIN_HOME / "agents"))
from _repo_paths import repo_path
import _pyauto_root  # noqa: E402

# The shared board theme: the one place that answers "what does a one-tap
# board look like". Presentation only — stylesheet, hero, pills, stats — so
# this page is visibly the same family as the Mind's and the Brain's.
sys.path.insert(0, str(BRAIN_HOME / "board"))
from _theme import (  # noqa: E402
    section_layout,
    JS as _THEME_JS, boards_footer, css as _theme_css, hero, orchestration_panel,
    normalize_refresh_stamp,
    attr as _attr, md_cell as _cell, pages_url as _pages_url,
)
# The organ-cockpit feed contract (board/_state.py, state.json v1) — the same
# constructor the Brain board uses, so this renderer cannot write a feed the
# cockpit would reject.
from _state import build_state  # noqa: E402

THEME_ORGAN = "cortex"  # whose logo this page wears
CORTEX_REPO = "PyAutoCortex"  # an organ name, not an instance fact

# Exit codes — the `dashboard_refresh.yml` contract lives on these.
RC_OK, RC_DRIFT, RC_USAGE, RC_UNREADABLE = 0, 1, 2, 3

#: How much of a run's `what` and a log entry's text a card shows.
RUN_CLIP, LOG_CLIP = 160, 240
NOTE_CLIP = 120  # a retired note in the phone-width Summary table; the card keeps it whole


class CortexUnavailable(Exception):
    """No usable PyAutoCortex checkout at the resolved root."""


# ----------------------------------------------------------------- roots ---
def resolve_root(explicit: str | None = None) -> Path:
    """Where the Cortex is: `--cortex` → `$PYAUTO_CORTEX` → beside this
    Brain checkout → `$PYAUTO_ROOT/<organ>`.

    Deliberately its own resolver rather than an extension of the Mind's:
    the two organs are resolved independently, so a session holding one and
    not the other still works.
    """
    if explicit:
        return Path(explicit).expanduser()
    env = os.environ.get("PYAUTO_CORTEX")
    if env:
        return Path(env).expanduser()
    sibling = BRAIN_HOME.parent / CORTEX_REPO
    if sibling.is_dir():
        return sibling
    return repo_path(_pyauto_root.pyauto_root(), CORTEX_REPO)


_SCRIPTS: dict[str, object] = {}


def find_script(root: Path) -> Path | None:
    """The `scripts/cortex.py` that governs the tree at `root`: in the root,
    then its ancestors (a fixture tree lives inside its checkout), then the
    resolved checkout — the schema that reads a tree is the one beside it."""
    for candidate in (root, *root.absolute().parents):
        script = candidate / "scripts" / "cortex.py"
        if script.is_file():
            return script
    fallback = resolve_root() / "scripts" / "cortex.py"
    return fallback if fallback.is_file() else None


def load_cortex(root: Path):
    """Import the Cortex's own schema module for the tree at `root`, under a
    per-path module name so two checkouts can be read in one process."""
    if not root.is_dir():
        raise CortexUnavailable(
            f"no Cortex tree at {root}. Set PYAUTO_CORTEX, clone "
            f"{CORTEX_REPO} beside PyAutoBrain, or pass --cortex <dir>.")
    script = find_script(root)
    if script is None:
        raise CortexUnavailable(
            f"no Cortex checkout at {root} (expected "
            f"{root / 'scripts' / 'cortex.py'}). Set PYAUTO_CORTEX, clone "
            f"{CORTEX_REPO} beside PyAutoBrain, or pass --cortex <dir>.")
    key = str(script.resolve())
    if key in _SCRIPTS:
        return _SCRIPTS[key]
    parent = str(script.parent)
    if parent not in sys.path:
        sys.path.insert(0, parent)
    spec = importlib.util.spec_from_file_location(
        f"_cortex_script_{abs(hash(key))}", script)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    _SCRIPTS[key] = mod
    return mod


OWNER_IN_DOCS = re.compile(r"https://github\.com/([\w.-]+)/PyAuto[\w.-]*")


def _home(root: Path) -> str:
    """`https://github.com/<owner>/<organ>` for this checkout, `''` if unknown.

    Read from a file that travels with the repo (its own README/AGENTS links)
    so a laptop and the refresh workflow render byte-identical pages; the git
    remote is only the fallback. No org is named here.
    """
    for name in ("README.md", "AGENTS.md"):
        f = root / name
        if f.is_file():
            m = OWNER_IN_DOCS.search(_read(f))
            if m:
                return f"https://github.com/{m.group(1)}/{CORTEX_REPO}"
    return _home_from_git(root)


def _home_from_git(root: Path) -> str:
    """The fallback: the checkout's own `origin` (toplevel-guarded so a fixture
    inside another repo does not borrow its remote)."""
    try:
        top = subprocess.run(["git", "-C", str(root), "rev-parse",
                              "--show-toplevel"], capture_output=True,
                             text=True, timeout=20)
        if top.returncode != 0:
            return ""
        if Path(top.stdout.strip()).resolve() != root.resolve():
            return ""
        r = subprocess.run(["git", "-C", str(root), "remote", "get-url",
                            "origin"], capture_output=True, text=True,
                           timeout=20)
    except (OSError, subprocess.SubprocessError):
        return ""
    if r.returncode != 0:
        return ""
    url = r.stdout.strip()
    m = re.match(r"^(?:https://github\.com/|git@github\.com:)"
                 r"([\w.-]+)/([\w.-]+?)(?:\.git)?$", url)
    return f"https://github.com/{m.group(1)}/{m.group(2)}" if m else ""


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _utc_now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%MZ")


# --------------------------------------------------------------- check-in ---
#: The one-key file the check-in door writes and this page reads back. It
#: means *last check-in*, not last render: a doc-only push re-renders the
#: board and must not be able to fake freshness.
CHECKIN_FILE = "checkin.yaml"
CHECKIN_STAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2})?Z$")
CHECKIN_LABEL = "check in since last time"
CHECKIN_NEVER = "never checked in"

#: How old a check-in may be before the board calls it stale, in minutes. It
#: is interpolated into the page's script — never into the rendered stamp,
#: which is a fact and does not age between renders.
CHECKIN_FRESH_MINUTES = 180


def read_checkin(root: Path) -> tuple[str, list[str]]:
    """`(stamp, problems)` from `<root>/checkin.yaml`. Missing is not a
    problem (never checked in); a file with no readable `refreshed:` is."""
    path = root / CHECKIN_FILE
    if not path.is_file():
        return "", []
    m = re.search(r"^refreshed:\s*(\S+)\s*$", _read(path), re.M)
    value = (m.group(1) if m else "").strip().strip('"')
    if not CHECKIN_STAMP.match(value):
        return "", [f"{CHECKIN_FILE}: no readable `refreshed: <UTC ISO>` — "
                    "read as never checked in"]
    return value, []


def write_checkin(root: Path, stamp: str) -> Path:
    """Persist the refresh stamp before the pages are rendered: the board is
    meant to show the check-in that produced it, and `push_ledger` picks the
    file up in the same commit."""
    path = root / CHECKIN_FILE
    path.write_text(f"refreshed: {stamp}\n", encoding="utf-8")
    return path


# ----------------------------------------------------------------- census ---
STATUS_RANK = {"active": 0, "planned": 1, "dormant": 2, "retired": 3}


def results_site_of(row: dict) -> str:
    """The row's optional `results_site` URL (Cortex schema decision 67), or ""
    when it has none — absent, empty or `none`. Read from the row directly, so
    a Cortex checkout older than the field simply renders no link."""
    site = str(row.get("results_site") or "").strip()
    return site if site.startswith("https://") else ""


def _ledger_dict(mod, led, row: dict) -> dict:
    issue = led.issue
    return {
        "key": led.key,
        "rel": led.rel,
        "summary": led.summary,
        "issue": issue,
        "issue_url": mod.issue_url(issue) if issue != "none" else "",
        "status": row.get("status", ""),
        "partition": row.get("partition", ""),
        "local_path": row.get("local_path", ""),
        "ral_root": row.get("ral_root", ""),
        "results_site": results_site_of(row),
        "category": category_of(row),
        "kind": kind_of(row),
        "now": led.now,
        "runs": [{"ident": r.ident, "state": r.state, "partition": r.partition,
                  "date": r.date, "what": r.text()} for r in led.runs],
        "log": [{"date": e.date, "kind": e.kind, "text": e.text()}
                for e in led.log],
        "updated": led.updated(),
        "n_log": len(led.log),
    }


def census(root: Path) -> dict:
    """Everything the board and the check-in need, in one read: the rows of
    `projects.yaml`, one dict per ledger, the counts, the stamp, the
    problems `cortex.py check` would report."""
    mod = load_cortex(root)
    projects, _ = mod.load_projects(root)
    ledgers, _ = mod.load_ledgers(root)
    checkin, checkin_problems = read_checkin(root)
    problems = mod.check_problems(root) + checkin_problems
    rows = [_ledger_dict(mod, led, projects.get(led.key, {})) for led in ledgers]
    # projects.yaml order within a status, active first.
    order = {key: i for i, key in enumerate(projects)}
    rows.sort(key=lambda d: (STATUS_RANK.get(d["status"], 9),
                             order.get(d["key"], len(order)), d["key"]))
    counts = {
        "running": sum(1 for d in rows for r in d["runs"] if r["state"] == "running"),
        "open": sum(1 for d in rows for r in d["runs"] if r["state"] == "open"),
        "active": sum(1 for row in projects.values() if row.get("status") == "active"),
        "dormant": sum(1 for row in projects.values() if row.get("status") == "dormant"),
        "retired": sum(1 for row in projects.values() if row.get("status") == "retired"),
    }
    return {
        "root": str(root),
        "home": _home(root),
        "generated": _dt.date.today().isoformat(),
        "refreshed_at": _now().strftime("%Y-%m-%dT%H:%M:%SZ"),
        "checkin": checkin,
        "problems": problems,
        "projects": projects,
        "ledgers": rows,
        "counts": counts,
        "sections": section_counts(projects, rows),
    }


def section_counts(projects: dict, rows: list[dict]) -> dict:
    """Per-kind Running / Open / Projects (schema decision 63). `projects`
    counts the kind's rows that are not retired; the overall `counts` stay
    as they are (the Brain board and `state.json` read them)."""
    out = {}
    for kind in KINDS:
        mine = [d for d in rows if kind_of(projects.get(d["key"], {})) == kind]
        out[kind] = {
            "running": sum(1 for d in mine for r in d["runs"] if r["state"] == "running"),
            "open": sum(1 for d in mine for r in d["runs"] if r["state"] == "open"),
            "projects": sum(1 for row in projects.values()
                            if kind_of(row) == kind
                            and (row.get("status") or "").strip() != "retired"),
        }
    return out


def ledger_of(c: dict, key: str) -> dict | None:
    for d in c["ledgers"]:
        if d["key"] == key:
            return d
    return None


def no_ledger_rows(c: dict, kind: str | None = None) -> list[tuple[str, dict]]:
    """Rows of `projects.yaml` with no `projects/<key>.md` at all (of one
    kind, when given)."""
    have = {d["key"] for d in c["ledgers"]}
    return [(k, row) for k, row in c["projects"].items() if k not in have
            and (kind is None or kind_of(row) == kind)]


def emit_census(c: dict) -> None:
    n = c["counts"]
    print("== Cortex census ==")
    print(f"Root:            {c['root']}")
    print(f"Projects:        {len(c['projects'])} in projects.yaml · "
          f"{n['active']} active · {len(c['ledgers'])} with a ledger")
    print(f"Runs:            {n['running']} running · {n['open']} open")
    for kind in KINDS:
        k = _sections(c)[kind]
        print(f"{KIND_TITLES[kind] + ':':<17}{k['projects']} projects · "
              f"{k['running']} running · {k['open']} open")
    print(f"Last check-in:   {c['checkin'] or CHECKIN_NEVER}")
    for d in c["ledgers"]:
        runs = " · ".join(f"{r['ident']} {r['state']}" for r in d["runs"]) or "no runs"
        print(f"  {d['key']:<24} {d['category'] or '-':<11} {d['status']:<8} "
              f"{runs} · {d['n_log']} entries · updated {d['updated'] or '-'}")
    if c["problems"]:
        print(f"Problems:        {len(c['problems'])} — run "
              "`python3 scripts/cortex.py check`")
        for p in c["problems"][:10]:
            print(f"  - {p}")


# ------------------------------------------------------------ the chips ---
def _clip(text: str, n: int) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= n else text[:n - 1].rstrip() + "…"


def _clipped(text: str, n: int) -> bool:
    """Whether `_clip` would shorten the text."""
    return len(" ".join((text or "").split())) > n


def _md_text(value: str) -> str:
    """Ledger prose inside a markdown fold: `<` and `&` as entities, so a
    literal `</details>` in a ledger line cannot close the card on GitHub."""
    return str(value).replace("&", "&amp;").replace("<", "&lt;")


def _esc(value: str) -> str:
    """Text content for the HTML page."""
    return _html.escape(str(value), quote=False)



def _task_row(summary: str, payload: str) -> str:
    """One 📋 row as a collapsed `<details>` whose summary IS the line and
    whose body is the fenced payload GitHub renders a copy button on."""
    return "\n".join([f"<details><summary>📋 {summary}</summary>", "", "```",
                      payload, "```", "", "</details>"])


def _html_task(text_html: str, payload: str) -> str:
    """One row on the HTML page: a real copy button, then the text."""
    return (f'<div class="task"><button class="copy" '
            f'data-cmd="{_attr(payload)}" aria-label="Copy the AI '
            f'command">📋</button><p>{text_html}</p></div>')


def _board_links(home: str, current: str) -> list:
    """The cross-board footer nav from `config/policy.yaml` `board: boards:`,
    skipping this page's own entry — a stdlib regex, as the renderer runs bare."""
    m = re.match(r"https://github\.com/([^/]+)/", home or "")
    policy = BRAIN_HOME / "config" / "policy.yaml"
    if not m or not policy.is_file():
        return []
    owner = m.group(1).lower()
    block = re.search(r"^  boards:\n((?:    \w+: \S+\n)+)",
                      policy.read_text(encoding="utf-8"), re.M)
    if not block:
        return []
    pairs = re.findall(r"^    (\w+): (\S+)$", block.group(1), re.M)
    return [(name, f"https://{owner}.github.io/{repo}/")
            for name, repo in pairs if name != current]


def checkin_payload(c: dict) -> str:
    """The ongoing science check-in prompt, with the last review as context."""
    return (
        "Use the cortex skill and treat this chat as an ongoing place to review scientific "
        "projects, discuss results and decide what to investigate next. Read "
        "PyAutoCortex/AGENTS.md, its project registry and the relevant project ledgers. "
        "Follow project-specific instructions when working within a project.\n\n"
        "When I give no particular direction, check in across active projects. On the laptop, "
        "use the Cortex pull procedure to retrieve updates through each project’s own sync "
        "CLI and report run status. Where that access is unavailable, use the available "
        "evidence and state what could not be checked. Follow the Cortex check-in procedure "
        "to refresh the board and read back each project’s current position, recent activity, "
        "outstanding questions and recorded next steps.\n\n"
        "When I name a project, result, question or idea, make that the main focus. Help me "
        "recall where we left off, inspect available results, compare measured outputs and "
        "retrieve relevant records. Help develop scientific questions or explore explanations "
        "only when I ask. Bring in other projects where relevant; do not repeat the full "
        "project review on every follow-up.\n\n"
        "Present factual results, run status and my previously recorded conclusions. Do not "
        "offer scientific interpretations, explanations or hypotheses unless I explicitly "
        "ask. When I request interpretation, distinguish evidence from speculation and keep "
        "proposed interpretations separate from my accepted conclusions. Record scientific "
        "conclusions only when I tell you what to preserve.\n\n"
        "Record the observations, conclusions and decisions I ask you to preserve using the "
        "Cortex ledger procedures. Keep run records, dated discussion notes and next steps "
        "consistent, with links to supporting evidence. Keep scientific records in Cortex and "
        "bounded development tasks in Mind.\n\n"
        "Help plan follow-up analyses or runs when requested, using the project’s own "
        "execution workflow. Submit compute only when I explicitly ask, and preserve the "
        "applicable resource and approval requirements. Route implementation changes through "
        "the development workflow.\n\n"
        "Continue from decisions and authorizations already established in this conversation. "
        "After taking action, report what changed, what was recorded and what remains "
        "unresolved."
    ) + f"\n\nLast check-in: {c.get('checkin') or CHECKIN_NEVER}."


def resume_payload(key: str, row: dict) -> str:
    """The one chip a project card carries: pick up where the human left off.
    Every path is the row's; the assistant is named, never read here."""
    ledger = f"{row.get('local_path', '')}/{row.get('ledger', '')}"
    text = (f"Use the cortex skill. — resume {key}: read {CORTEX_REPO} projects/{key}.md "
            f"(Now, Runs, Log) and then {ledger}")
    assistant = (row.get("assistant") or "none").strip()
    if assistant != "none":
        text += f" and the assistant {assistant}'s AGENTS.md"
    return text + ("; tell me where I left off and what I said I would do "
                   "next. Submit nothing and log nothing until I say.")


# ------------------------------------------------------------- the pages ---
INTRO = ("One ledger per science project: what is on the cluster right now, "
         "what the human said they would do next, and the last few things they "
         "wrote down. Nothing here is inferred from a result — the board hands "
         "you the check-in and the resume prompt; what a run meant is yours to "
         "log.")


def _ledger_link(d: dict, blob: str) -> str:
    return f"{blob}{d['rel']}" if blob else d["rel"]


def run_line(r: dict) -> str:
    """One run as a terminal line (the check-in read-back)."""
    return (f"{r['ident']} — {r['state']} — {r['partition']} — {r['date']} — "
            f"{_clip(r['what'], RUN_CLIP)}")


# A project is one disclosure: the closed summary is everything a glance
# needs (name, purpose, the recorded run counts, the ledger's newest date);
# opening it shows registration and locations, then current position with
# an icon-only resume action, the runs table and collapsed recent history.
# Every field is the parsed ledger's own; nothing is read out of a run's prose.
LOG_SHOWN = 5


def _overview(d: dict) -> tuple[int, int, str]:
    running = sum(1 for r in d["runs"] if r["state"] == "running")
    open_ = sum(1 for r in d["runs"] if r["state"] == "open")
    return running, open_, d["updated"] or "-"


def _overview_text(d: dict) -> str:
    """The closed card's meta line, in words (both pages)."""
    running, open_, updated = _overview(d)
    runs = (f"{running} running · {open_} open" if d["runs"]
            else "no runs recorded")
    status = "" if d["status"] == "active" else f"{d['status']} · "
    return f"{status}{runs} · updated {updated}"


def _history_label(d: dict) -> str:
    shown = min(LOG_SHOWN, len(d["log"]))
    if not d["log"]:
        return "Recent log — empty"
    noun = "entry" if len(d["log"]) == 1 else "entries"
    return f"Recent log — {shown} of {len(d['log'])} {noun}"


def _registration(d: dict) -> tuple[str, str]:
    """Display explicit registration facts without changing the source ledger."""
    now = d["now"]
    match = re.match(
        r"Registered (\d{4}-\d{2}-\d{2})(?: \(PyAutoCortex#\d+\))?:\s*", now
    )
    if match:
        try:
            _dt.date.fromisoformat(match[1])
        except ValueError:
            pass  # malformed metadata remains visible as source prose
        else:
            return match[1], now[match.end():]
    opened = [e["date"] for e in d["log"]
              if e["kind"] == "note" and e["text"].strip() == "ledger opened"]
    return min(opened) if opened else "not recorded", now


def _run_key(r: dict) -> tuple:
    """Newest-first sort key: the full date, then the job id — numerically
    where it leads with digits (`3002_[0-3]` sorts as 3002)."""
    m = re.match(r"\d+", r["ident"])
    job = (1, int(m.group()), r["ident"]) if m else (0, 0, r["ident"])
    return (r["date"] or "", job)


def runs_newest_first(d: dict) -> list[dict]:
    """A card's runs, newest first (the ledger keeps them in recorded order)."""
    return sorted(d["runs"], key=_run_key, reverse=True)


def _run_date(date: str) -> str:
    """The runs table's Date cell: `MM-DD` — the year is the board's, and the
    sort above still reads the full date."""
    return date[5:] if re.fullmatch(r"\d{4}-\d{2}-\d{2}", date or "") else date


#: The board's status sections, in page order. `planned` gets its own
#: section only when some project is planned.
STATUS_SECTIONS = ("active", "planned", "dormant", "retired")


def _section_of(status: str) -> str:
    """The section a project's status lands in; an unknown status is not
    hidden — it sits with the dormant ones, its status on the card."""
    return status if status in STATUS_SECTIONS else "dormant"


def _status_sections(c: dict) -> list[str]:
    """The sections this board shows: always Active, Dormant, Retired; Planned
    only when a row or ledger is planned."""
    planned = any(row.get("status") == "planned" for row in c["projects"].values()) \
        or any(d["status"] == "planned" for d in c["ledgers"])
    return [s for s in STATUS_SECTIONS if s != "planned" or planned]


def _summary_rows(c: dict, section: str,
                  kind: str | None = None) -> list[tuple[str, dict, dict | None]]:
    """`(key, row, ledger-or-None)` for every projects.yaml row in a section
    (of one kind, when given)."""
    return [(k, row, ledger_of(c, k)) for k, row in c["projects"].items()
            if _section_of(row.get("status", "")) == section
            and (kind is None or kind_of(row) == kind)]


def _section_ledgers(c: dict, section: str, kind: str | None = None) -> list[dict]:
    return [d for d in c["ledgers"] if _section_of(d["status"]) == section
            and (kind is None or kind_of(c["projects"].get(d["key"], {})) == kind)]


def _sections(c: dict) -> dict:
    """The per-kind counts — the census's, else derived (a hand-built census)."""
    return c.get("sections") or section_counts(c["projects"], c["ledgers"])


def board_kinds(c: dict) -> list[str]:
    """The kinds the board shows: Science always, Development only when a
    row sits in `development/`."""
    return [k for k in KINDS if k == "science"
            or any(kind_of(row) == k for row in c["projects"].values())]


def _anchor(kind: str, name: str) -> str:
    """An HTML id: Science keeps the bare names the hero links to
    (`#summary`, `#active`, …); Development's are prefixed."""
    return name if kind == "science" else f"{kind}-{name}"


def _card_md(d: dict, row: dict, blob: str) -> list[str]:
    issue =(f"[{d['issue']}]({d['issue_url']})" if d["issue_url"]
             else "no issue yet")
    registered, now = _registration(d)
    L = [f'<details id="project-{_attr(d["key"])}"><summary><b>{_esc(d["key"])}</b> — '
         f"{_esc(d['summary'])} · {_esc(_overview_text(d))}</summary>", "",
         f"**Registered:** {registered}", "",
         f"**Local:** `` {d['local_path']} ``", "",
         f"**RAL:** `` {d['ral_root']} ``", "",
         "**Current position**", "", _md_text(now) or "_(nothing yet)_", ""]
    if d["status"] == "active":
        L += [_task_row("", resume_payload(d["key"], row)).replace(
            "<summary>📋 </summary>",
            f'<summary title="Copy resume prompt for {_attr(d["key"])}">📋</summary>'), ""]
    L += [f"**Runs** ({len(d['runs'])})", ""]
    if d["runs"]:
        L += ["| Job | State | Partition | Date | Description |",
              "|---|---|---|---|---|"]
        runs = runs_newest_first(d)
        L += [f"| `{r['ident']}` | {r['state']} | {_cell(r['partition'])} | "
              f"{_run_date(r['date'])} | {_cell(_md_text(_clip(r['what'], RUN_CLIP)))} |"
              for r in runs]
        clipped = [r for r in runs if _clipped(r["what"], RUN_CLIP)]
        if clipped:
            L += ["", f"<details><summary>Full descriptions ({len(clipped)} "
                  "shortened above)</summary>", ""]
            L += [f"- `{r['ident']}` — {_md_text(r['what'])}" for r in clipped]
            L += ["", "</details>"]
    else:
        L.append("_nothing on the cluster_")
    L += ["", f"<details><summary>{_history_label(d)}</summary>", ""]
    L += [f"- {e['date']} — *{e['kind']}* — {_md_text(e['text'])}"
          for e in d["log"][:LOG_SHOWN]] or ["- _empty_"]
    site = d.get("results_site", "")
    L += ["", f"[full log]({_ledger_link(d, blob)})"
          + (f" · [results site →]({site})" if site else ""), "",
          f"{d['status']} · {d['partition']} · {issue}", "",
          "</details>", "", "</details>", ""]
    return L


def _full_text_html(text: str, clip: int, *, clauses: bool = False) -> str:
    """A description that fits is plain text; a longer one is a disclosure
    whose summary is the clipped line and whose body is the whole text —
    keyboard-reachable (`<summary>` is focusable) and never truncated away."""
    def display(value: str) -> str:
        # Split literal prose separators before escaping; never split entities.
        return ";<br> ".join(_esc(part) for part in value.split("; ")) if clauses else _esc(value)

    if not _clipped(text, clip):
        return display(text)
    short = _clip(text, clip)
    return (f'<details class="full"><summary><span class="clip">{display(short)}</span>'
            f'<span class="less">show less</span></summary>'
            f"<p>{display(text)}</p></details>")


def _runs_table_html(d: dict) -> list[str]:
    if not d["runs"]:
        return ['<p class="muted">nothing on the cluster</p>']
    H = [f'<table class="runs" aria-label="Runs recorded for {_attr(d["key"])}">',
         '<thead><tr><th scope="col">Job</th><th scope="col">State</th>'
         '<th scope="col">Partition</th><th scope="col">Date</th>'
         '<th scope="col">Description</th></tr></thead>', "<tbody>"]
    for r in runs_newest_first(d):
        tone = "y" if r["state"] == "running" else "n"
        H.append(f'<tr><td class="job"><code>{_esc(r["ident"])}</code></td>'
                 f'<td class="state" data-label="State"><span class="pill {tone}">{_esc(r["state"])}</span></td>'
                 f'<td class="part" data-label="Partition">{_esc(r["partition"])}</td>'
                 f'<td class="date" title="{_attr(r["date"])}">{_esc(_run_date(r["date"]))}</td>'
                 f'<td class="what">{_full_text_html(r["what"], RUN_CLIP, clauses=True)}</td></tr>')
    H += ["</tbody>", "</table>"]
    return H


def _card_html(d: dict, row: dict, blob: str) -> list[str]:
    issue = (f'<a href="{_attr(d["issue_url"])}">{_esc(d["issue"])}</a>'
             if d["issue_url"] else "no issue yet")
    registered, now = _registration(d)
    H = [f'<details class="project" id="project-{_attr(d["key"])}">',
         f'<summary><h3>{_esc(d["key"])}</h3>'
         f'<span class="purpose">{_esc(d["summary"])}</span>'
         f'<span class="meta">{_esc(_overview_text(d))}</span></summary>',
         '<div class="project-body">',
         '<dl class="where">',
         f'<dt>Registered:</dt><dd>{_esc(registered)}</dd>',
         f'<dt>Local:</dt><dd>{_esc(d["local_path"])}</dd>',
         f'<dt>RAL:</dt><dd>{_esc(d["ral_root"])}</dd>',
         '</dl><div class="position"><div class="position-text">',
         "<h4>Current position</h4>",
         "<p>" + ("<br>".join(_esc(x) for x in now.split("\n"))
                  if now else '<span class="muted">(nothing yet)</span>')
         + "</p></div>"]
    if d["status"] == "active":
        label = _attr(f"Copy resume prompt for {d['key']}")
        H.append(f'<button class="copy resume" aria-label="{label}" title="{label}" '
                 f'data-cmd="{_attr(resume_payload(d["key"], row))}">📋</button>')
    H.append("</div>")
    H.append(f"<h4>Runs ({len(d['runs'])})</h4>")
    H += _runs_table_html(d)
    H.append(f'<details class="sub"><summary>{_esc(_history_label(d))}</summary>')
    if d["log"]:
        H += ['<ul class="log">'] + [
            f"<li>{_esc(e['date'])} — <i>{_esc(e['kind'])}</i> — "
            f"{_full_text_html(e['text'], LOG_CLIP)}</li>"
            for e in d["log"][:LOG_SHOWN]] + ["</ul>"]
    else:
        H.append('<p class="muted">empty</p>')
    site = d.get("results_site", "")
    H += [f'<p class="muted"><a href="{_attr(_ledger_link(d, blob))}">full log</a>'
          + (f' · <a href="{_attr(site)}">results site →</a>' if site else "") + "</p>",
          f'<p class="muted">{_esc(d["status"])} · {_esc(d["partition"])} · {issue}</p>',
          "</details>", "</div>", "</details>"]
    return H


def _kind_md(c: dict, kind: str, sections: list[str], blob: str) -> list[str]:
    """One kind's part of `dashboard.md`: its counts, then the Summary and
    the Projects."""
    k = _sections(c)[kind]
    L = [f"## {KIND_TITLES[kind]}", "", KIND_BLURBS[kind], "",
         f"| {KIND_TITLES[kind]} | Count |", "|-------|------:|",
         f"| Running | {k['running']} |", f"| Open | {k['open']} |",
         f"| Projects | {k['projects']} |", ""]
    L += ["### Summary", ""]
    for section in sections:
        rows = _summary_rows(c, section, kind)
        L += [f"#### {section.title()}", ""]
        if section == "retired":
            L += ["| Project | Note | Last update |", "|---|---|---|"]
            L += [f"| {key} | {_cell(_clip(row.get('note') or '-', NOTE_CLIP))} | "
                  f"{(d['updated'] if d else '') or '-'} |" for key, row, d in rows]
            if not rows:
                L.append("| _(no retired project)_ | | |")
        else:
            L += ["| Project | Running | Open | Last update |", "|---|---:|---:|---|"]
            for key, row, d in rows:
                running, open_, updated = _overview(d) if d else (0, 0, "-")
                L.append(f"| {key} | {running} | {open_} | {updated} |")
            if not rows:
                L.append(f"| _(no {section} project)_ | | | |")
        L.append("")

    L += ["### Projects", ""]
    for section in sections:
        L += [f"#### {section.title()}", ""]
        ledgers = _section_ledgers(c, section, kind)
        if section == "retired":
            L += [f"- [{d['key']}]({_ledger_link(d, blob)}) — {_cell(d['summary'])} — "
                  f"{_cell(c['projects'].get(d['key'], {}).get('note') or '-')} — "
                  f"updated {d['updated'] or '-'}" for d in ledgers]
        else:
            for d in ledgers:
                L += _card_md(d, c["projects"].get(d["key"], {}), blob)
        if section == "retired" or not ledgers:
            if not ledgers:
                L.append(f"_(no {section} project with a ledger)_")
            L.append("")
    bare = no_ledger_rows(c, kind)
    if bare:
        L += ["#### No ledger", "", "| Project | Status | Note |", "|---|---|---|"]
        L += [f"| {k} | {_cell(row.get('status', ''))} | "
              f"{_cell(row.get('note') or '-')} |" for k, row in bare]
        L.append("")

    return L


def render_dashboard(c: dict) -> str:
    """The Cortex board as `dashboard.md`."""
    home = c.get("home", "")
    blob = f"{home}/blob/main/" if home else ""
    n = c["counts"]
    L = ["# PyAutoCortex Dashboard", "",
         f"<!-- generated by `pyauto-brain cortex dashboard --apply` on "
         f"{c['generated']} — regenerate, do not hand-edit -->", ""]
    pages = _pages_url(home)
    if pages:
        L += [f"This is the markdown version of the "
              f"[PyAutoCortex Dashboard]({pages}), which puts the check-in "
              "and each project's resume prompt on your clipboard with a "
              "single tap of 📋.", ""]
    L += [INTRO, "", f"> **Last updated {c['generated']}.**", "",
          "| Where | Count |", "|-------|------:|",
          f"| [Running](#projects) | {n['running']} |",
          f"| [Open](#projects) | {n['open']} |",
          f"| [Active](#active) | {n['active']} |",
          f"| [Dormant](#dormant) | {n['dormant']} |",
          f"| [Retired](#retired) | {n['retired']} |", ""]
    if c["problems"]:
        L += ["> ⚠️ **The tree does not check** — `python3 scripts/cortex.py "
              "check` reports:", ""]
        L += [f"> - `{_cell(p)}`" for p in c["problems"][:10]]
        L += [""]
    L += [_task_row(CHECKIN_LABEL, checkin_payload(c)), "",
          f"### Last check-in: {c.get('checkin') or CHECKIN_NEVER}", ""]

    sections = _status_sections(c)
    for kind in board_kinds(c):
        L += _kind_md(c, kind, sections, blob)

    links = _board_links(home, THEME_ORGAN)
    if links:
        L += ["---", "", "Boards: " + " · ".join(f"[{name.title()}]({url})"
                                                 for name, url in links), ""]
    return "\n".join(L) + "\n"


_FRESH_CSS = (
    ".fresh{padding:.1rem .9rem;margin:1.2rem 0;background:var(--tint)}"
    ".fresh p{margin:.5rem 0}"
    "table.map{width:100%;border-collapse:collapse;font-size:.95em}"
    "table.map th{text-align:left;color:var(--muted);font-weight:600}"
    "table.map td,table.map th{border-bottom:1px solid var(--line);padding:.4rem .5rem .4rem 0;vertical-align:top}"
    # one project = one disclosure; the closed summary is a wrapping row
    "details.project{margin:.6rem 0;border:1px solid var(--line);border-radius:10px;padding:0}"
    "details.project>summary{display:flex;flex-wrap:wrap;align-items:baseline;gap:.2rem .7rem;padding:.75rem 1rem;min-height:48px;list-style:none;color:var(--fg);font-weight:400}"
    "details.project>summary::-webkit-details-marker{display:none}"
    "details.project>summary::before{content:\"\u25b8\";color:var(--accent);flex:none}"
    "details.project[open]>summary::before{content:\"\u25be\"}"
    "details.project>summary:focus-visible,details.full>summary:focus-visible,details.sub>summary:focus-visible{outline:3px solid var(--accent);outline-offset:2px}"
    "details.project>summary h3{display:inline;margin:0;padding:0;border:0;font-size:1.1rem;font-weight:700}"
    "details.project .purpose{flex:1 1 18rem;min-width:0}"
    "details.project .meta{color:var(--muted);font-size:.88em;font-variant-numeric:tabular-nums}"
    ".project-body{padding:0 1rem .8rem;border-top:1px solid var(--line)}"
    ".project-body h4{margin:1rem 0 .4rem;font-size:1rem}"
    # the runs: aligned columns on a wide screen, stacked rows on a phone
    "table.runs{width:100%;border-collapse:collapse;font-size:.92em}"
    "table.runs th{text-align:left;color:var(--muted);font-weight:600;white-space:nowrap;overflow-wrap:normal}"
    "table.runs td,table.runs th{border-bottom:1px solid var(--line);padding:.35rem .7rem .35rem 0;vertical-align:top}"
    "table.runs td.job,table.runs td.date,table.runs td.part,table.runs td.state{white-space:nowrap;font-variant-numeric:tabular-nums}"
    "table.runs td.what{width:100%}"
    "details.full,details.sub{margin:0}"
    "details.full>summary{font-weight:400;color:inherit;padding:0}"
    "details.full>summary .less{display:none;color:var(--muted)}"
    "details.full[open]>summary .clip{display:none}"
    "details.full[open]>summary .less{display:inline}"
    "details.full>p{margin:.2rem 0 0}"
    "details.sub{margin:.6rem 0}"
    "ul.log{margin:.3rem 0;padding-left:1.2rem}"
    "dl.where{display:grid;grid-template-columns:max-content minmax(0,1fr);gap:.3rem .8rem;margin:1rem 0;color:var(--accent)}"
    "dl.where dd{margin:0;min-width:0}"
    ".position{display:flex;align-items:flex-start;gap:.8rem}"
    ".position-text{flex:1;min-width:0}"
    ".position-text h4{margin-top:.3rem}"
    ".position .resume{flex:none;min-width:44px;min-height:44px;margin-top:.2rem}"
    "table.runs td.what{line-height:1.6}"
    "@media(max-width:34rem){"
    "table.runs,table.runs tbody{display:block}"
    "table.runs thead{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0)}"
    "table.runs tr{display:flex;flex-wrap:wrap;align-items:baseline;gap:0 .6rem;padding:.5rem 0;border-bottom:1px solid var(--line)}"
    "table.runs td{display:block;border:0;padding:0}"
    "table.runs td[data-label]::before{content:attr(data-label) \": \";color:var(--muted);font-size:.85em}"
    "table.runs td.what{flex:1 0 100%;margin-top:.15rem}}"
    ".pathchip{display:inline-block;background:var(--accent);color:#fff;font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:.88em;padding:.12em .5em;border-radius:.3rem;overflow-wrap:anywhere}"
    "@media(prefers-color-scheme:dark){.pathchip{background:color-mix(in srgb,var(--accent) 55%,#000)}}"
    ".stale{color:var(--bad);font-weight:600}"
    "h4.status-section{margin:1.4rem 0 .4rem}h2.kind{margin-top:2.2rem}"
    "ul.retired{margin:.3rem 0;padding-left:1.2rem}ul.retired li{margin:.3rem 0}")


def _kind_html(c: dict, kind: str, sections: list[str], blob: str) -> list[str]:
    """One kind's part of the HTML page — the twin of `_kind_md`."""
    k = _sections(c)[kind]
    H = [f'<h2 class="kind" id="{kind}">{KIND_TITLES[kind]}</h2>',
         f"<p>{_md_inline_html(KIND_BLURBS[kind])}</p>",
         f'<table class="map kind-counts" aria-label="{KIND_TITLES[kind]} counts">',
         "<tr><th>Running</th><th>Open</th><th>Projects</th></tr>",
         f"<tr><td>{k['running']}</td><td>{k['open']}</td>"
         f"<td>{k['projects']}</td></tr>", "</table>"]
    H.append(f'<a id="{_anchor(kind, "summary")}"></a><h3>Summary</h3>')
    for section in sections:
        rows = _summary_rows(c, section, kind)
        H += [f"<h4>{section.title()}</h4>",
              f'<table class="map" aria-label="{section.title()} {KIND_NOUNS[kind]} projects">']
        if section == "retired":
            H.append("<tr><th>Project</th><th>Note</th><th>Last update</th></tr>")
            H += [f"<tr><td><b>{_esc(key)}</b></td>"
                  f"<td>{_esc(_clip(row.get('note') or '-', NOTE_CLIP))}</td>"
                  f"<td>{_esc((d['updated'] if d else '') or '-')}</td></tr>"
                  for key, row, d in rows]
            if not rows:
                H.append(f'<tr><td colspan="3" class="muted">(no retired project)</td></tr>')
        else:
            H.append("<tr><th>Project</th><th>Running</th><th>Open</th>"
                     "<th>Last update</th></tr>")
            for key, row, d in rows:
                running, open_, updated = _overview(d) if d else (0, 0, "-")
                H.append(f"<tr><td><b>{_esc(key)}</b></td><td>{running}</td>"
                         f"<td>{open_}</td><td>{_esc(updated)}</td></tr>")
            if not rows:
                H.append(f'<tr><td colspan="4" class="muted">(no {section} project)</td></tr>')
        H.append("</table>")

    H.append(f'<a id="{_anchor(kind, "projects")}"></a><h3>Projects</h3>')
    for section in sections:
        ledgers = _section_ledgers(c, section, kind)
        H.append(f'<h4 class="status-section" id="{_anchor(kind, section)}">'
                 f'{section.title()}</h4>')
        if section == "retired":
            if ledgers:
                H.append('<ul class="retired">')
                H += [f'<li><a href="{_attr(_ledger_link(d, blob))}">'
                      f'<b>{_esc(d["key"])}</b></a> — {_esc(d["summary"])} — '
                      f"{_esc(c['projects'].get(d['key'], {}).get('note') or '-')} "
                      f'<span class="muted">· updated {_esc(d["updated"] or "-")}</span></li>'
                      for d in ledgers]
                H.append("</ul>")
        else:
            for d in ledgers:
                H += _card_html(d, c["projects"].get(d["key"], {}), blob)
        if not ledgers:
            H.append(f'<p class="muted">(no {section} project with a ledger)</p>')
    bare = no_ledger_rows(c, kind)
    if bare:
        H += ["<h4>No ledger</h4>", '<table class="map">',
              "<tr><th>Project</th><th>Status</th><th>Note</th></tr>"]
        H += [f"<tr><td>{_esc(k)}</td><td>{_esc(row.get('status', ''))}</td>"
              f"<td>{_esc(row.get('note') or '-')}</td></tr>" for k, row in bare]
        H.append("</table>")

    return H


def _md_inline_html(text: str) -> str:
    """A blurb's `code` spans as `<code>`, the rest escaped."""
    parts = _esc(text).split("`")
    return "".join(f"<code>{p}</code>" if i % 2 else p for i, p in enumerate(parts))


def render_dashboard_html(c: dict) -> str:
    """The one-tap-copy twin GitHub Pages serves — same content, real buttons."""
    home = c.get("home", "")
    blob = f"{home}/blob/main/" if home else ""
    n = c["counts"]
    work_links = [{"label": "Open Cortex repository", "href": home}] if home else []
    seen = {home}
    for key, project in c["projects"].items():
        remote = str(project.get("remote") or "")
        if project.get("status") == "active" and re.fullmatch(r"[\w.-]+/[\w.-]+", remote):
            url = "https://github.com/" + remote
            if url not in seen:
                work_links.append({"label": "Open " + key, "href": url})
                seen.add(url)
    H = [
        "<!doctype html>", '<html lang="en">', "<head>",
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        "<title>PyAutoCortex Dashboard</title>",
        f"<!-- generated by `pyauto-brain cortex dashboard --apply` on "
        f"{c['generated']} — regenerate, do not hand-edit -->",
        f"<style>{_theme_css(THEME_ORGAN)}{_FRESH_CSS}</style>",
        "</head>", "<body>",
        hero(THEME_ORGAN, "Dashboard", _esc(INTRO), navigation=[
            {"label": "Running", "href": "#summary", "count": n["running"]},
            {"label": "Open", "href": "#summary", "count": n["open"]},
            {"label": "Active", "href": "#active", "count": n["active"]},
            {"label": "Dormant", "href": "#dormant", "count": n["dormant"]},
            {"label": "Retired", "href": "#retired", "count": n["retired"]},
            {"label": "Check in", "href": "#orchestration-cortex"},
        ]),
        orchestration_panel(
            "cortex", "Check in on the science",
            "Review projects and runs together, then record what you have learned.",
            checkin_payload(c), work_links=work_links, organ="cortex",
            refreshed_at=c.get("refreshed_at") if not c.get("problems") else None,
            refresh_url=home + "/actions/workflows/dashboard_refresh.yml" if home else None),
    ]
    if c["problems"]:
        H += ['<p>⚠️ <b>The tree does not check</b> — '
              "<code>scripts/cortex.py check</code> reports:</p>", "<ul>"]
        H += [f"<li><code>{_esc(p)}</code></li>" for p in c["problems"][:10]]
        H += ["</ul>"]
    sections = _status_sections(c)
    for kind in board_kinds(c):
        H += _kind_html(c, kind, sections, blob)

    footer = boards_footer(dict(_board_links(home, THEME_ORGAN)), THEME_ORGAN)
    if footer:
        H.append(footer)
    H += [f"<script>{_THEME_JS}</script>", "</body>", "</html>"]
    return section_layout("\n".join(H) + "\n")


# The two lines that change on a re-render without the page changing: the
# generation comment and the visible freshness banner. The Mind's normaliser
# strips only the comment, which is why its `--check` drifts every day and
# self-heals with an empty commit; the Cortex strips both.
def dashboard_body(page: str) -> str:
    """The page minus every stamp `--check` must not read as drift."""
    def keep(line: str) -> bool:
        return not (line.startswith("<!-- generated by")
                    or line.startswith("> **Last updated")
                    or line.startswith('<div class="fresh">'))
    return normalize_refresh_stamp("\n".join(l for l in page.splitlines() if keep(l)))


# ------------------------------------------------------- the cockpit feed ---
# The third render of the one census: `state.json`, the per-organ machine
# surface the cockpit and the phone read (board/_state.py, contract v1). Every
# prompt is a payload the page already copies — `checkin_payload`,
# `resume_payload` — composed, never re-derived.
STATE_ITEM_CAP = 20


def _now() -> _dt.datetime:
    """The render clock (one seam, so tests can move it)."""
    return _dt.datetime.now(_dt.timezone.utc)


def checkin_stale(stamp: str, now: _dt.datetime | None = None) -> bool:
    """The cockpit feed's check-in freshness rule: a missing
    or unparseable stamp, or one older than CHECKIN_FRESH_MINUTES, is stale.
    The feed judges at render; the panel refresh clock is independent."""
    if not stamp:
        return True
    try:
        then = _dt.datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except ValueError:
        return True
    if then.tzinfo is None:
        return True
    now = now or _now()
    return (now - then).total_seconds() / 60 > CHECKIN_FRESH_MINUTES


def _problem_ledger(c: dict, problem: str) -> dict | None:
    """The ledger a `cortex.py check` problem names (`projects/<key>.md: …`)."""
    for d in c["ledgers"]:
        if problem.startswith(f"{d['rel']}:"):
            return d
    return None


def _state_items(c: dict, stale: bool) -> list:
    items = []
    for p in c["problems"]:
        d = _problem_ledger(c, p)
        items.append({"severity": "red", "text": " ".join(p.split()),
                      "url": (d or {}).get("issue_url") or None,
                      "prompt": None})
    if stale:
        items.append({"severity": "yellow",
                      "text": f"check-in stale — last "
                              f"{c.get('checkin') or CHECKIN_NEVER}",
                      "url": None, "prompt": checkin_payload(c)})
    for d in c["ledgers"]:
        row = c["projects"].get(d["key"], {})
        for r in d["runs"]:
            if r["state"] != "running":
                continue
            items.append({
                "severity": "info",
                "text": " ".join(f"{d['key']}: {r['ident']} running "
                                 f"({r['partition'] or '?'})".split()),
                "url": d.get("issue_url") or None,
                "prompt": resume_payload(d["key"], row)})
    order = {"red": 0, "yellow": 1, "info": 2}
    items.sort(key=lambda i: order[i["severity"]])  # stable: section order kept
    return items[:STATE_ITEM_CAP]


def render_state(c: dict) -> str:
    """`state.json` — the Cortex's organ-cockpit feed, as JSON text.

    Status: red when `cortex.py check` reports problems; yellow when a run is
    on the cluster or the check-in is stale; green otherwise; grey when there
    is no ledger at all. Headline `A active · R running`, state-word prefixed
    when not green."""
    now = _now().replace(microsecond=0)
    n = c["counts"]
    stale = checkin_stale(c.get("checkin") or "", now)
    if not c["ledgers"]:
        status = "grey"
    elif c["problems"]:
        status = "red"
    elif n["running"] > 0 or stale:
        status = "yellow"
    else:
        status = "green"
    line = f"{n['active']} active · {n['running']} running"
    if status == "grey":
        line = "no project ledgers"
    home = c.get("home", "")
    state = build_state(
        organ="cortex",
        repo=home.rstrip("/").rsplit("/", 1)[-1] if home else CORTEX_REPO,
        status=status,
        headline=line if status == "green" else f"{status.upper()} — {line}",
        updated=now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        # the Pages site this feed is served from; relative when underivable
        pages_url=_pages_url(home) or "./",
        items=_state_items(c, stale) if c["ledgers"] else [],
    )
    return json.dumps(state, indent=2) + "\n"


def state_body(text: str) -> str:
    """The feed minus its `updated` render stamp — what `--check` compares
    (`dashboard_body`'s job for the pages)."""
    try:
        obj = json.loads(text)
    except ValueError:
        return text
    if isinstance(obj, dict):
        obj.pop("updated", None)
    return json.dumps(obj, sort_keys=True)


def page_body(name: str, text: str) -> str:
    return state_body(text) if name == "state.json" else dashboard_body(text)


def render_pages(c: dict) -> dict:
    return {"dashboard.md": render_dashboard(c),
            "dashboard.html": render_dashboard_html(c),
            "state.json": render_state(c)}


#: The Science-side status page: not a copy of the board but a few tables to
#: eyeball on the laptop in the Science folder — no check-in prompt, no cards,
#: no logs.
SCIENCE_MIRROR = "STATE.md"

#: A STATE.md Now/Note cell: its first sentence, capped at this many chars.
STATE_CLIP = 120

#: Sentence ends: `.`, `!` or `?` followed by whitespace or the end of the
#: text — so the period inside `0.089` or `v1.2` never cuts. A short
#: abbreviation (`e.g.`, `i.e.`, `cf.`, `vs.`) is not an end either.
_SENTENCE_END = re.compile(r"(?<!\be\.g)(?<!\bi\.e)(?<!\bcf)(?<!\bvs)[.!?](?=\s|$)")

def first_sentence(text: str, n: int = STATE_CLIP) -> str:
    """Whitespace collapsed, cut after the first sentence end, capped at `n`
    characters with `…`."""
    text = " ".join((text or "").split())
    m = _SENTENCE_END.search(text)
    if m:
        text = text[:m.end()]
    return _clip(text, n)


def state_note(note: str) -> str:
    """A projects.yaml note for STATE.md: the history from `; previously:` on
    dropped, then its first sentence."""
    note = re.split(r";\s*previously:", note or "", maxsplit=1)[0]
    return first_sentence(note.rstrip(" ;,"))


def _code_roots() -> list[str]:
    """The workspace (code) root from the one resolver — and, when this
    Brain runs from a task worktree (`<root>-wt/<task>/…`), the canonical
    root that worktree sits beside, where the rows' paths point."""
    root = _norm(str(_pyauto_root.pyauto_root()))
    roots = [root] if root else []
    for parent in Path(root).parents if root else ():
        if parent.name.endswith("-wt") and len(parent.name) > 3:
            roots.append(str(parent.with_name(parent.name[:-3])))
            break
    return roots


def state_where(path: str, science: str | None) -> str:
    """A row's tree for STATE.md: relative to the Science root when under it,
    `Code/<rest>` under the workspace (code) root, else the path as written."""
    path = _norm(path)
    if not path:
        return "-"
    for root, prefix in [(science, "")] + [(r, "Code/") for r in _code_roots()]:
        root = _norm(root or "")
        if root and path.startswith(root + os.sep):
            return prefix + path[len(root) + 1:]
    return path


def _state_runs(d: dict | None) -> str:
    if not d or not d["runs"]:
        return "-"
    running, open_, _ = _overview(d)
    return f"{running} running · {open_} open"


#: STATE.md's sections, in page order: the ones to look at least, last.
STATE_SECTIONS = ("active", "dormant", "planned", "retired")


def render_science_state(c: dict) -> str:
    """`<science_root>/STATE.md`: a title line, then a Science and (when any)
    a Development section, each one table per status — Active, Dormant,
    Planned (only when any), Retired (schema decision 63)."""
    pages = _pages_url(c.get("home", ""))
    board = f"[PyAutoCortex board]({pages})" if pages else "PyAutoCortex board"
    checkin = (f"last check-in {c['checkin']}" if c.get("checkin")
               else CHECKIN_NEVER)
    science = science_root_from(c.get("projects") or {})
    L = ["# Science projects", "",
         f"Generated from the {board} on {c['generated']} · {checkin}. "
         "Do not edit — changes go through `cortex.py`."]
    for kind in board_kinds(c):
        k = _sections(c)[kind]
        L += ["", f"## {KIND_TITLES[kind]}", "",
              f"{k['running']} running · {k['open']} open · "
              f"{k['projects']} projects. {KIND_BLURBS[kind]}"]
        L += _state_kind_rows(c, kind, science)
    return "\n".join(L) + "\n"


def _state_kind_rows(c: dict, kind: str, science: str | None) -> list[str]:
    """One kind's tables in STATE.md, one per status."""
    L: list[str] = []
    for section in STATE_SECTIONS:
        rows = _summary_rows(c, section, kind)
        if section == "planned" and not rows:
            continue
        retired = section == "retired"
        third = "Note" if retired else "Now"
        L += ["", f"### {section.capitalize()} ({len(rows)})", ""]
        if retired:
            L += [f"| Project | Where | {third} | Last update |", "|---|---|---|---|"]
        else:
            L += [f"| Project | Where | {third} | Runs | Last update |",
                  "|---|---|---|---|---|"]
        if not rows:
            L.append(f"| _none_ | | | |{'' if retired else ' |'}")
        for key, row, d in rows:
            where = state_where(local_root(row), science)
            where = f"`{_cell(where)}`" if where != "-" else "-"
            text = state_note(row.get("note") or "") if retired \
                else first_sentence(d["now"] if d else (row.get("note") or ""))
            cells = [_cell(key), where, _cell(text or "-")]
            if not retired:
                cells.append(_state_runs(d))
            cells.append((d or {}).get("updated") or "-")
            L.append("| " + " | ".join(cells) + " |")
    return L


def write_science_mirror(c: dict) -> Path | None:
    """Write `render_science_state(c)` to `<science_root>/STATE.md`, where the
    root is the one `projects.yaml` agrees on. Off the laptop (no root, or the
    directory is not here) it is skipped silently; a failed write is one
    line on stderr and never fails the render. Returns the path written."""
    science = science_root_from(c.get("projects") or {})
    if not science or not Path(science).is_dir():
        return None
    target = Path(science) / SCIENCE_MIRROR
    try:
        target.write_text(render_science_state(c), encoding="utf-8")
    except OSError as exc:
        print(f"note: could not write the Science mirror {target}: {exc}",
              file=sys.stderr)
        return None
    return target


def cmd_dashboard(root: Path, c: dict, a) -> int:
    pages = render_pages(c)
    if a.check:
        stale = []
        for name, want in pages.items():
            target = root / name
            on_disk = _read(target) if target.is_file() else ""
            if page_body(name, on_disk) != page_body(name, want):
                stale.append(name)
        if not stale:
            print("dashboard.md + dashboard.html + state.json are current")
            return RC_OK
        print(f"{' + '.join(stale)} stale — regenerate with "
              "`pyauto-brain cortex dashboard --apply`", file=sys.stderr)
        return RC_DRIFT
    if a.apply:
        for name, want in pages.items():
            (root / name).write_text(want, encoding="utf-8")
        mirror = write_science_mirror(c)
        wrote = list(pages) + ([str(mirror)] if mirror else [])
        print(f"Wrote: {' + '.join(wrote)} ({len(c['ledgers'])} ledger(s), "
              f"{c['counts']['running']} running, {c['counts']['open']} open)")
        return RC_OK
    print(pages["dashboard.md"], end="")
    return RC_OK


# ------------------------------------------------------------- the pull ---
def _cli(row: dict, verb: str) -> tuple | None:
    """`(argv, cwd)` for this project's own `<sync_cli> <verb>`, or None when
    the row has no such verb. Every path comes from the row."""
    local = (row.get("local_path") or "").strip()
    cli = (row.get("sync_cli") or "").strip()
    if not local or not cli or verb not in (row.get("sync_verbs") or []):
        return None
    return [str(Path(local) / cli), verb], local


def pull_cmd(row: dict) -> tuple | None:
    return _cli(row, "pull")


def pull_shell(row: dict) -> str:
    """The pull as a human would type it — what `--dry-run` prints."""
    cmd = pull_cmd(row)
    if not cmd:
        return "(no `pull` verb in projects.yaml)"
    return f"cd {cmd[1]} && {row.get('sync_cli')} pull"


def run_pull_streamed(projects: dict, keys: list) -> dict:
    """`{key: (rc, note)}` — each project's own pull, **streamed** (a pull runs
    for minutes). A non-zero exit is recorded and the sweep continues."""
    results: dict[str, tuple] = {}
    for key in keys:
        row = projects.get(key, {})
        cmd = pull_cmd(row)
        if cmd is None:
            results[key] = (None, "no `pull` verb in projects.yaml — not pulled")
            continue
        argv, cwd = cmd
        print(f"\n$ {pull_shell(row)}", flush=True)
        try:
            rc = subprocess.run(argv, cwd=cwd).returncode
        except (OSError, subprocess.SubprocessError) as e:
            results[key] = (None, f"pull could not run ({e}) — the sweep went on")
            continue
        results[key] = (rc, "" if rc == 0 else
                        f"pull exited {rc} — the rest of the sweep ran")
    return results


#: What a surface without the science on it is told, once, instead of seven
#: failed pulls: the split this module is built around.
NOT_THE_LAPTOP = ("this is not the laptop — run `checkin` here and `pull` on "
                  "the laptop")


def local_root(row: dict) -> str:
    return (row.get("local_path") or "").strip()


def _root_of(projects: dict, key: str) -> str:
    """A project's `local_path` as a line names it, or why there is none."""
    return local_root(projects.get(key, {})) or "(no local_path in projects.yaml)"


def split_by_root(projects: dict, keys: list) -> tuple:
    """`(present, missing)` — which of `keys` have their `local_path` on this
    machine. The one question that decides whether a pull can happen at all:
    a project's root is a laptop path, and nothing else can stand in for it."""
    present, missing = [], []
    for key in keys:
        root = local_root(projects.get(key, {}))
        (present if root and Path(root).is_dir() else missing).append(key)
    return present, missing


# ------------------------------------------------------------ the drift ---
# The laptop Science tree is `<root>/<category>/<project>`, mirrored on RAL
# (schema decision 61). A category says what a status may be; a folder the
# rows do not name, or a row naming no folder, is the register and the tree
# disagreeing — and then `pull` silently reaches only some of the projects.
SCIENCE_CATEGORIES = ("active", "development", "complete", "archive")
CATEGORY_STATUSES = {
    "active": ("active", "dormant", "planned"),
    "development": ("active", "dormant", "planned"),
    "complete": ("retired", "dormant"),
    "archive": ("retired", "dormant"),
}
# Folders in these categories are expected to have a row; in the others a
# tree with no row is storage, said as a warning.
REGISTERED_CATEGORIES = ("active", "development")


def _norm(path: str) -> str:
    return os.path.normpath(path.strip()) if path and path.strip() else ""


def _real(path: str) -> str:
    """`_norm`, then symlinks resolved — so a root reached through a link
    (the launch folder's `~/Science/Science`) matches the rows' real paths."""
    return os.path.realpath(_norm(path)) if _norm(path) else ""


def _category_of(path: str) -> tuple[str, str] | None:
    """`(science_root, category)` when `path` reads `<root>/<category>/<name>`."""
    if not path:
        return None
    p = Path(_norm(path))
    if p.parent.name in SCIENCE_CATEGORIES:
        return str(p.parent.parent), p.parent.name
    return None


# The board's two kinds (schema decision 63): a row's kind is its category
# folder's — `development/` is Development, every other category (and a root
# in no category, e.g. a repo under ~/Code) is Science. Derived from the
# `local_path` string alone, never the disk, so the CI render agrees with the
# laptop's; there is no `category` field in projects.yaml to drift.
KINDS = ("science", "development")
KIND_TITLES = {"science": "Science", "development": "Development"}
KIND_NOUNS = {"science": "science", "development": "development"}
KIND_BLURBS = {
    "science": "Paper-bound science projects (`active/`, and `complete/` or "
               "`archive/` once retired).",
    "development": "Development projects (`development/`): exploratory work "
                   "that develops or validates the software; its outcome is "
                   "library issues and PRs, not a paper.",
}


def category_of(row: dict) -> str:
    """The Science category folder a row's `local_path` names, `''` when it
    names none. Reads the string only — never the filesystem."""
    cat = _category_of(local_root(row))
    return cat[1] if cat else ""


def kind_of(row: dict) -> str:
    """`development` for a row in `development/`, else `science`."""
    return "development" if category_of(row) == "development" else "science"


def science_root_from(projects: dict) -> str | None:
    """The Science root the rows agree on: the most common `<root>` among
    non-retired `local_path`s that sit in a category, else among all rows.
    Derived, never named — `projects.yaml` stays the one place with a path."""
    for live_only in (True, False):
        roots = [cat[0] for row in projects.values()
                 if not (live_only and row.get("status") == "retired")
                 for cat in [_category_of(local_root(row))] if cat]
        if roots:
            return max(sorted(set(roots)), key=roots.count)
    return None


def _finding(kind: str, severity: str, key: str, path: str, message: str) -> dict:
    return {"kind": kind, "severity": severity, "key": key, "path": path,
            "message": message}


def drift_findings(projects: dict, science_root: str) -> list[dict]:
    """Where `projects.yaml` and the Science tree under `science_root`
    disagree. Reads the filesystem, writes nothing. Severity `error` is
    drift; `warning` is worth knowing but not a failure."""
    root = Path(_real(science_root))
    named = {_real(local_root(row)) for row in projects.values()}
    out = []

    for category in SCIENCE_CATEGORIES:
        cat_dir = root / category
        if not cat_dir.is_dir():
            continue
        for child in sorted(cat_dir.iterdir()):
            if child.name.startswith((".", "_")) or not child.is_dir():
                continue
            if _real(str(child)) in named:
                continue
            registered = category in REGISTERED_CATEGORIES
            out.append(_finding(
                "unregistered", "error" if registered else "warning", "",
                str(child),
                f"{category}/{child.name} has no row in projects.yaml"
                + ("" if registered else " (storage, or a project to register)")))

    for key, row in projects.items():
        path, status = _norm(local_root(row)), row.get("status", "")
        exists = bool(path) and Path(path).is_dir()
        if status != "retired" and not exists:
            out.append(_finding("missing", "error", key, path,
                                f"{key} is {status} but "
                                + ("its local_path does not exist" if path
                                   else "it has no local_path")))
        cat = _category_of(path)
        if not (cat and Path(_real(cat[0])) == root):
            continue  # a repo-backed root (e.g. under ~/Code): no category
        category = cat[1]
        if exists and status not in CATEGORY_STATUSES[category]:
            out.append(_finding(
                "category_status", "error", key, path,
                f"{key} sits in {category}/ but is {status} "
                f"(expected {' or '.join(CATEGORY_STATUSES[category])})"))
        if status != "retired":
            ral = _norm(row.get("ral_root", ""))
            ral_cat = Path(ral).parent.name if ral else ""
            if ral and ral_cat != category:
                where = f"{ral_cat}/" if ral_cat in SCIENCE_CATEGORIES else "the top level"
                out.append(_finding(
                    "ral_category", "warning", key, ral,
                    f"{key} is under {category}/ here but under {where} on RAL"))
    return out


def handoff_findings(projects: dict, mod) -> list[dict]:
    """What each non-retired project still owes its write-up, as warnings: the
    Cortex script's own `handoff_problems`. Nothing on a Cortex without one."""
    problems_of = getattr(mod, "handoff_problems", None)
    if problems_of is None:
        return []
    return [_finding("handoff", "warning", key, str(mod.handoff_path(row)), problem)
            for key, row in projects.items() if row.get("status") != "retired"
            for problem in problems_of(key, row)]


def drift_report(projects: dict, science_root: str | None = None, mod=None) -> dict:
    """The drift as one dict: the root, whether it is on this machine, and
    the findings (none when it is not — the tree is a laptop tree). `mod`, the
    loaded Cortex script, adds the handoff warnings."""
    root = science_root or science_root_from(projects)
    root_here = bool(root) and Path(root).is_dir()
    # Any row whose folder exists means this is the laptop — so a Science
    # root that does not exist is itself drift (the tree moved and every
    # row went stale), not a reason to skip. The evidence is a repo-backed
    # row under the workspace: were every row a Science row and all stale,
    # this would read as "not the laptop" — the limit is tested and stated.
    laptop = root_here or any(
        Path(_norm(local_root(r))).is_dir() for r in projects.values() if local_root(r))
    present = bool(root) and laptop
    findings = []
    if present:
        if not root_here:
            findings.append(_finding(
                "science_root", "error", "", root,
                f"the Science root {'given' if science_root else 'the rows name'}, "
                f"{root}, does not exist here"))
        findings += drift_findings(projects, root)
        findings += handoff_findings(projects, mod)
    return {"science_root": root, "present": present, "findings": findings,
            "errors": sum(f["severity"] == "error" for f in findings),
            "warnings": sum(f["severity"] == "warning" for f in findings)}


def drift_line(report: dict) -> str:
    """One line for `census` and `checkin`."""
    if not report["science_root"]:
        return "Drift: skipped — no row places a project in a Science category"
    if not report["present"]:
        return (f"Drift: skipped — {report['science_root']} is not on this "
                "machine (the laptop checks it)")
    if not report["findings"]:
        return "Drift: none — projects.yaml and the Science tree agree"
    return (f"Drift: {report['errors']} error(s), {report['warnings']} "
            "warning(s) — run `pyauto-brain cortex drift`")


def cmd_drift(root: Path, mod, a) -> int:
    """Report where `projects.yaml` and the Science tree disagree. Writes
    nothing; exit 1 only on an error-severity finding."""
    projects, _ = mod.load_projects(root)
    report = drift_report(projects, a.science_root or None, mod)
    if a.as_json:
        print(json.dumps(report, indent=2))
    elif not report["present"] or not report["findings"]:
        print(drift_line(report))
    else:
        print(f"== Cortex drift — {report['science_root']} ==")
        for f in sorted(report["findings"],
                        key=lambda f: (f["severity"] != "error", f["kind"], f["path"])):
            print(f"  {f['severity']:<8} {f['kind']:<16} {f['message']}")
        print(drift_line(report))
    return RC_DRIFT if report["errors"] else RC_OK


# ------------------------------------------------------------ the birth ---
# Scaffolding belongs to the domain assistant (`start-new-project`); the
# birth is the Cortex half — a row and a ledger for a project folder that
# already exists. The conductor derives the row and hands it to the Cortex's
# own `scripts/cortex.py birth`, the verb that writes; it writes nothing of
# its own here but a git branch.
BIRTH_BRANCH_PREFIX = "claude/birth-"
BIRTH_CATEGORIES = ("active", "development")
_DISPATCH_RE = re.compile(r'^case "\$\{?cmd\}?" in$(.*?)^esac$', re.M | re.S)
_LABEL_RE = re.compile(r"^\s+([a-z][a-z0-9-]*)(?:\|[^)\n]*)?\)", re.M)
_GITHUB_RE = re.compile(r"github\.com[:/]([\w.-]+/[\w.-]+?)(?:\.git)?/?$")
LEDGER_CANDIDATES = ("wiki/project/state.md", "README.md", "AGENTS.md")
#: how a reduction project is named (skills/reduction_pipeline): a warning only.
REDUCTION_KEY_RE = re.compile(r"^reduce_[a-z0-9]+_[a-z0-9]+$")
HANDOFF_TEMPLATE = BRAIN_HOME / "skills" / "reduction_pipeline" / "handoff_template.md"


def sync_verbs_of(cli: Path) -> list[str]:
    """The verbs a project's sync CLI dispatches: the labels of its
    `case "$cmd" in … esac` block, in order — `help` aside, which is the
    CLI's usage, not a verb a conductor runs. Empty when there is none."""
    if not cli.is_file():
        return []
    m = _DISPATCH_RE.search(cli.read_text(encoding="utf-8", errors="replace"))
    verbs: list[str] = []
    for verb in _LABEL_RE.findall(m.group(1)) if m else []:
        if verb != "help" and verb not in verbs:
            verbs.append(verb)
    return verbs


def remote_of(local: Path) -> str:
    """`owner/repo` of the project's GitHub `origin`, else `none`."""
    r = _git(local, "remote", "get-url", "origin")
    m = _GITHUB_RE.search(r.stdout.strip()) if r.returncode == 0 else None
    return m.group(1) if m else "none"


def ral_base_from(projects: dict) -> str | None:
    """The RAL base the rows agree on: the most common `<base>` of the
    non-retired `ral_root`s shaped `<base>/<category>/<project>`."""
    bases = [str(Path(ral).parent.parent) for row in projects.values()
             if row.get("status") != "retired"
             for ral in [_norm(row.get("ral_root", ""))]
             if ral and Path(ral).parent.name in SCIENCE_CATEGORIES]
    return max(sorted(set(bases)), key=bases.count) if bases else None


def birth_row(projects: dict, key: str, category: str, assistant: str, *,
              science_root: str | None = None, partition: str = "ral",
              sync_verbs: list | None = None) -> tuple[dict, list[str]]:
    """`(row, problems)` — the `projects.yaml` row a birth would write for
    `<science root>/<category>/<key>`, derived from the folder itself and from
    the other rows. Any problem refuses the birth."""
    problems: list[str] = []
    root = science_root or science_root_from(projects)
    if category not in BIRTH_CATEGORIES:
        problems.append(f"a project is born into {' or '.join(BIRTH_CATEGORIES)}/, "
                        f"not {category}/")
    if not root:
        return {}, problems + ["no row places a project in a Science category, so "
                               "the Science root is unknown — pass --science-root"]
    local = Path(_norm(root)) / category / key
    if key in projects:
        problems.append(f"{key} is already a projects.yaml key")
    if any(_real(local_root(r)) == _real(str(local)) for r in projects.values()):
        problems.append(f"{local} is already some row's local_path")
    if not local.is_dir():
        problems.append(f"{local} does not exist — scaffold it first (the "
                        "assistant's start-new-project)")
    verbs = list(sync_verbs or sync_verbs_of(local / "hpc" / "sync"))
    if local.is_dir() and not verbs:
        problems.append(f"no verbs found in {local}/hpc/sync (its `case \"$cmd\" "
                        "in` block) — scaffold hpc/ or pass --sync-verbs")
    base = ral_base_from(projects)
    if not base:
        problems.append("no row's ral_root is shaped <base>/<category>/<project>, "
                        "so the RAL base is unknown")
    ledger = next((c for c in LEDGER_CANDIDATES if (local / c).is_file()),
                  LEDGER_CANDIDATES[0])
    row = {
        "remote": remote_of(local) if local.is_dir() else "none",
        "local_path": str(local),
        "ral_root": f"{base}/{category}/{key}" if base else "",
        "mirror": "none",
        "sync_cli": "hpc/sync",
        "sync_verbs": verbs,
        "ledger": ledger,
        "assistant": assistant,
        "partition": partition,
        "status": "active",
    }
    return row, problems


def _birth_argv(root: Path, key: str, row: dict, a) -> list[str]:
    argv = [sys.executable, str(root / "scripts" / "cortex.py"), "birth", key,
            "--root", str(root), "--summary", a.summary, "--issue", a.issue,
            "--sync-verbs", ",".join(row["sync_verbs"])]
    for field in ("local_path", "ral_root", "remote", "mirror", "sync_cli",
                  "ledger", "assistant", "partition", "status"):
        argv += [f"--{field.replace('_', '-')}", row[field]]
    if a.note:
        argv += ["--note", a.note]
    if row.get("writeup"):
        argv += ["--writeup", row["writeup"]]
    return argv


def _abandon_birth(root: Path, branch: str) -> None:
    """Leave the Cortex as the birth found it: nothing staged or written,
    back on `main`, the birth branch gone."""
    _git(root, "reset", "-q")
    _git(root, "checkout", "--", ".")
    _git(root, "clean", "-fdq", "--", "projects")
    _git(root, "checkout", "main")
    _git(root, "branch", "-D", branch)


def cmd_birth(root: Path, mod, a) -> int:
    """Register a scaffolded Science project: a row and a ledger, on
    `claude/birth-<key>`. Dry run by default; never creates a remote and
    never reaches RAL."""
    projects, problems = mod.load_projects(root)
    if problems:
        print("cortex birth: projects.yaml does not check — fix it first", file=sys.stderr)
        return RC_DRIFT
    row, refused = birth_row(projects, a.key, a.category, a.assistant,
                             science_root=a.science_root or None,
                             partition=a.partition,
                             sync_verbs=[v for v in a.sync_verbs.split(",") if v] or None)
    if a.writeup and row:
        row["writeup"] = a.writeup
    owes_handoff = bool(a.writeup) and a.writeup == getattr(mod, "HANDOFF_WRITEUP", None)
    print(f"== Cortex birth — {a.key} ({'apply' if a.apply else 'dry run'}) ==")
    for field, value in row.items():
        shown = f"[{', '.join(value)}]" if isinstance(value, list) else value
        print(f"  {field + ':':<14} {shown}")
    words = len(a.summary.split())
    if words > mod.SUMMARY_MAX_WORDS:
        refused.append(f"--summary is {words} words; the ledger title takes at most "
                       f"{mod.SUMMARY_MAX_WORDS}")
    if refused:
        for p in refused:
            print(f"  cannot: {p}")
        return RC_USAGE
    if owes_handoff and not REDUCTION_KEY_RE.match(a.key):
        print(f"  warning: {a.key} is not named reduce_<instrument>_<filter>")
    if not a.apply:
        print(f"\nwould cut {BIRTH_BRANCH_PREFIX}{a.key} from origin/main, write this row "
              f"and projects/{a.key}.md through scripts/cortex.py birth, and "
              f"{'push it' if a.push else 'leave it committed locally'}. "
              "Run with --apply to do it.")
        return RC_OK

    ok, why = push_preflight(root)
    if not ok:
        print(f"cortex birth: REFUSED — {why}; a birth is cut from a clean `main`",
              file=sys.stderr)
        return RC_DRIFT
    branch = f"{BIRTH_BRANCH_PREFIX}{a.key}"
    mine: list[dict] = []
    for step in (("fetch", "origin"), ("checkout", "-b", branch, "origin/main")):
        r = _git(root, *step)
        if r.returncode != 0:
            print(f"cortex birth: REFUSED — `git {' '.join(step)}`: "
                  f"{r.stderr.strip()[:200]}", file=sys.stderr)
            _git(root, "checkout", "main")
            return RC_DRIFT
    rc = RC_OK
    try:
        r = subprocess.run(_birth_argv(root, a.key, row, a), capture_output=True, text=True)
        if r.returncode != 0:
            print((r.stderr or r.stdout).strip(), file=sys.stderr)
            _abandon_birth(root, branch)
            return RC_DRIFT
        print(r.stdout.strip())
        for step in (("add", "--", "projects.yaml", f"projects/{a.key}.md"),
                     ("commit", "-m", f"cortex: birth of {a.key}\n\n{a.summary}\n")):
            g = _git(root, *step)
            if g.returncode != 0:
                print(f"cortex birth: `git {step[0]}` failed — nothing committed, "
                      f"the branch is dropped: {(g.stderr or g.stdout).strip()[:200]}",
                      file=sys.stderr)
                _abandon_birth(root, branch)
                return RC_DRIFT
        # The path-only classifier calls projects.yaml code; against a base it
        # recognises an add-only row-plus-ledger diff as a birth.
        birth = subprocess.run(
            [sys.executable, str(root / "scripts" / "ledger_merge.py"), "classify",
             "--base", "origin/main"], cwd=str(root), capture_output=True, text=True
        ).returncode == 0
        mine = [f for f in drift_report(mod.load_projects(root)[0],
                                         a.science_root or None, mod)["findings"]
                if f["key"] == a.key or f["path"] == row["local_path"]]
        if not birth:
            rc = RC_DRIFT
            print(f"push: REFUSED — the classifier does not call this a birth; "
                  f"`{branch}` is committed locally for a human")
        elif a.push:
            pushed = _git(root, "push", "-u", "origin", branch)
            if pushed.returncode != 0:
                rc = RC_DRIFT
            print(f"push: `{branch}` pushed — `ledger_merge.yml` lands a birth by itself"
                  if pushed.returncode == 0 else
                  f"push: FAILED — {pushed.stderr.strip()[:200]}; the commit is on `{branch}`")
        else:
            print(f"push: off — `{branch}` is committed locally")
    finally:
        _git(root, "checkout", "main")

    print(drift_line({"science_root": row["local_path"], "present": True,
                      "findings": mine, "errors": sum(f["severity"] == "error" for f in mine),
                      "warnings": sum(f["severity"] == "warning" for f in mine)}))
    print("\nNext, by hand:")
    if row["remote"] == "none":
        owners = [r["remote"].split("/")[0] for r in projects.values()
                  if "/" in (r.get("remote") or "")]
        owner = max(sorted(set(owners)), key=owners.count) if owners else "<owner>"
        print(f"  gh repo create {owner}/{a.key} --private --source {row['local_path']}")
    if owes_handoff and not mod.handoff_path(row).exists():
        target = mod.handoff_path(row)
        mkdir = "" if target.parent.is_dir() else f"mkdir -p {target.parent} && "
        print(f"  {mkdir}cp {HANDOFF_TEMPLATE} {target}")
    print(f"  cd {row['local_path']} && hpc/sync push      # the RAL tree, {row['ral_root']}")
    print(f"  git -C {root} pull                 # once the birth has landed on main")
    return rc


def _run_verbatim(cmd: tuple | None, verb: str) -> str | None:
    """A project CLI call's stdout and stderr as they came, no parsing. None
    when there is no such call."""
    if cmd is None:
        return None
    argv, cwd = cmd
    try:
        r = subprocess.run(argv, cwd=cwd, capture_output=True, text=True)
    except (OSError, subprocess.SubprocessError) as e:
        return f"({verb} could not run: {e})"
    out = r.stdout + (r.stderr if r.stderr else "")
    if r.returncode != 0:
        out += f"\n({verb} exited {r.returncode})"
    return out.rstrip("\n") or f"({verb} printed nothing)"


def run_jobs(row: dict) -> str | None:
    """The project's own `<sync_cli> jobs`, verbatim — stdout and stderr as
    they came, no parsing. None when the row has no `jobs` verb."""
    return _run_verbatim(_cli(row, "jobs"), "jobs")


# A project whose runs are campaigns (`campaign_file:` in its row)
# is read through the campaign digest, not raw squeue: `<sync_cli> status
# <campaign.yaml>` collects the campaign on the cluster and pulls its
# `digest.json`, and the Cortex's own `sync-runs` reads that digest (schema
# decision 64). `pull` runs `sync-runs` as a dry run only — what the digest
# would change is printed, and recording it stays the Cortex script's verb.
def campaign_status_cmd(row: dict) -> tuple | None:
    """`(argv, cwd)` for `<sync_cli> status <campaign_file>`, or None when the
    row names no campaign or its CLI has no `status` verb."""
    campaign = (row.get("campaign_file") or "").strip()
    cmd = _cli(row, "status")
    if not campaign or cmd is None:
        return None
    argv, cwd = cmd
    return argv + [campaign], cwd


def campaign_status_shell(row: dict) -> str:
    return (f"cd {row.get('local_path')} && {row.get('sync_cli')} status "
            f"{row.get('campaign_file')}")


def run_campaign_status(row: dict) -> str | None:
    """The project's own `<sync_cli> status <campaign_file>`, verbatim."""
    return _run_verbatim(campaign_status_cmd(row), "status")


def digest_path(row: dict) -> Path | None:
    """The row's `digest:` resolved against its `local_path`, as the Cortex's
    `sync-runs` resolves it; None when the row names no digest."""
    given = (row.get("digest") or "").strip()
    if not given:
        return None
    p = Path(given)
    return p if p.is_absolute() else Path(local_root(row)) / p


def read_digest_dry(mod, root: Path, key: str, row: dict) -> list[str] | None:
    """What `sync-runs <key>` would change, from the pulled digest — a dry run,
    so nothing is written. None when the row names no digest."""
    path = digest_path(row)
    if path is None:
        return None
    sync = getattr(mod, "sync_runs", None)
    if sync is None:
        return ["(this Cortex checkout has no `sync-runs` — update PyAutoCortex)"]
    try:
        return sync(root, key, path, _dt.date.today(), dry_run=True)
    except mod.CortexError as e:
        return [f"(the digest could not be read: {e})"]


# ------------------------------------------------------------- the push ---
CHECKIN_BRANCH_PREFIX = "claude/checkin-"

#: The rule the `--push` default resolves by, stated wherever it is applied.
PUSH_RULE = ("`--push` needs the Cortex checkout clean on `main` with a "
             "resolvable `origin`")


def _git(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(root), *args],
                          capture_output=True, text=True)


def push_preflight(root: Path) -> tuple:
    """`(ok, reason)` — may this check-in push its own ledger diff? Read
    **before** anything is written, and asked of **git alone**.

    No `gh` probe: a session can push a branch without `gh` (git credentials
    are not the GitHub CLI). The preflight asks only what git can answer — a
    checkout, on `main`, clean, with an `origin` to push to — and the push
    itself is the real gate: it either succeeds or `push_ledger` says exactly
    how it failed.
    """
    head = _git(root, "rev-parse", "--abbrev-ref", "HEAD")
    if head.returncode != 0:
        return False, "the Cortex checkout is not a git repo"
    branch = head.stdout.strip()
    if branch != "main":
        return False, f"the Cortex checkout is on `{branch}`, not `main`"
    origin = _git(root, "remote", "get-url", "origin")
    if origin.returncode != 0 or not origin.stdout.strip():
        return False, "the Cortex checkout has no `origin` to push to"
    dirty = _git(root, "status", "--porcelain")
    if dirty.returncode != 0 or dirty.stdout.strip():
        return False, "the Cortex checkout has uncommitted changes"
    return True, "the Cortex is clean on `main` with an `origin`"


def dirty_paths(root: Path) -> list[str]:
    """Every path the check-in's own writes left changed. Safe to read as
    *ours* only because the preflight demanded a clean tree first."""
    out = _git(root, "status", "--porcelain")
    paths = []
    for line in out.stdout.splitlines():
        if not line.strip():
            continue
        path = line[3:].strip().strip('"')
        if " -> " in path:  # a rename: the destination is what we commit
            path = path.split(" -> ", 1)[1].strip().strip('"')
        if path not in paths:
            paths.append(path)
    return sorted(paths)


def classify_paths(root: Path, paths: list) -> tuple:
    """`(rc, text)` from the Cortex's own `scripts/ledger_merge.py classify`:
    0 = ledger, 1 = holds code (a human's call), 2 = the gate could not run."""
    script = root / "scripts" / "ledger_merge.py"
    if not script.is_file():
        return 2, "no scripts/ledger_merge.py in this checkout"
    r = subprocess.run([sys.executable, str(script), "classify", *paths],
                       cwd=str(root), capture_output=True, text=True)
    return r.returncode, (r.stdout + r.stderr).strip()


def push_ledger(root: Path, date: str, paths: list) -> tuple:
    """Commit the check-in's ledger diff on `claude/checkin-<date>` and push.

    Never `main`, never `--force`, never a path the classifier calls code.
    Returns `(ok, lines)` — the lines are the summary's push block.
    """
    L: list[str] = []
    if not paths:
        return True, ["push: nothing changed — no branch cut"]
    rc, text = classify_paths(root, paths)
    if rc != 0:
        L.append("push: REFUSED — " + ("the diff holds code, which is a "
                                       "human's call" if rc == 1 else
                                       "the classifier could not run"))
        L += [f"  {line}" for line in text.splitlines()[:8]]
        L.append("  nothing was pushed; the changes are in the checkout")
        return False, L
    branch = f"{CHECKIN_BRANCH_PREFIX}{date}"
    fetch = _git(root, "fetch", "origin")
    if fetch.returncode != 0:
        return False, ["push: REFUSED — `git fetch origin` failed",
                       f"  {fetch.stderr.strip()[:200]}"]
    exists = _git(root, "rev-parse", "--verify", "--quiet", branch).returncode == 0
    # A same-day re-check-in reuses its branch rather than resetting it: the
    # branch may already be pushed, and moving a pushed ref needs a force.
    co = (_git(root, "checkout", branch) if exists else
          _git(root, "checkout", "-b", branch, "origin/main"))
    if co.returncode != 0:
        return False, [f"push: REFUSED — could not cut `{branch}` from a fresh "
                       "origin/main", f"  {co.stderr.strip()[:200]}",
                       "  the changes are still in the checkout"]
    add = _git(root, "add", "--", *paths)
    if add.returncode != 0:
        return False, ["push: REFUSED — `git add` failed",
                       f"  {add.stderr.strip()[:200]}"]
    if _git(root, "diff", "--cached", "--quiet").returncode == 0:
        return True, [f"push: nothing staged on `{branch}` — already recorded"]
    msg = (f"cortex: check-in {date}\n\n"
           "The check-in stamp and the re-rendered board from "
           "`pyauto-brain cortex checkin --apply`.\n")
    commit = _git(root, "commit", "-m", msg)
    if commit.returncode != 0:
        return False, ["push: REFUSED — `git commit` failed",
                       f"  {commit.stderr.strip()[:200]}"]
    push = _git(root, "push", "-u", "origin", branch)
    if push.returncode != 0:
        return False, [f"push: FAILED — `git push -u origin {branch}`",
                       f"  {push.stderr.strip()[:200]}",
                       "  the commit is on the branch; push it by hand"]
    L.append(f"push: `{branch}` pushed ({len(paths)} path(s), ledger-only)")
    L.append("  `ledger_merge.yml` merges a ledger-only `claude/**` push into "
             "main and deletes the branch — no PR to open, nothing to merge "
             "by hand")
    return True, L


# ------------------------------------------------------------- the door ---
def checkin_keys(projects: dict, ledgers: list, only: list,
                 category: str | None = None) -> tuple:
    """`(keys, notes)` — the projects one check-in sweeps: every `status:
    active` row, plus any project whose ledger lists a run (a dormant project
    with a job still out there is still out there). `category` narrows the
    sweep to rows whose `local_path` sits in that category folder."""
    notes: list[str] = []
    keys = {key for key, row in projects.items()
            if (row.get("status") or "").strip() == "active"}
    keys |= {led.key for led in ledgers if led.runs}
    for key in sorted(keys - set(projects)):
        notes.append(f"{key}: a ledger lists runs but projects.yaml has no "
                     "such row — not pulled")
    keys &= set(projects)
    if only:
        for key in only:
            if key not in projects:
                notes.append(f"{key}: no such project in projects.yaml")
        keys &= set(only)
    if category:
        keys = {k for k in keys if category_of(projects[k]) == category}
    return [k for k in projects if k in keys], notes


def next_commands(key: str, d: dict | None) -> str:
    """The three `cortex.py` lines most likely typed next for this project.
    They are offered, never run: what a run meant is the human's to say."""
    jobid = d["runs"][0]["ident"] if d and d["runs"] else "<jobid>"
    return "\n".join([
        f"python3 scripts/cortex.py done {key} {jobid} [--wall H:MM]",
        f'python3 scripts/cortex.py log {key} "<what I learned>" --kind result|lesson',
        f'python3 scripts/cortex.py now {key} "<where I am>"'])


def project_digest(key: str, c: dict) -> list[str]:
    """One project as the check-in reads it back: what the human said they
    were doing, what the ledger says is on the cluster, what they last wrote
    down, and the three lines they are most likely to type next.

    No pull column and no `jobs` block: this digest is the ledger, and the
    ledger is readable on any surface. What the cluster says is `pull`'s to
    print, on the laptop that can ask it.
    """
    d = ledger_of(c, key)
    L = [f"## {key} — {d['summary'] if d else '(no ledger)'}", "",
         f"Category: {category_of(c['projects'].get(key, {})) or '-'}", ""]
    if d is None:
        L += ["(no projects/<key>.md — `python3 scripts/cortex.py new "
              f"{key} --summary ...` opens one)", ""]
        return L
    L += ["Now:", d["now"] or "(nothing yet)", "", "Runs:"]
    L += [f"- {run_line(r)}" for r in d["runs"]] or ["- nothing on the cluster"]
    L += ["", "Last 5:"]
    L += [f"- {e['date']} — {e['kind']} — {_clip(e['text'], LOG_CLIP)}"
          for e in d["log"][:5]] or ["- empty"]
    L += ["", "```", next_commands(key, d), "```", ""]
    return L


# -------------------------------------------------------------- the pull ---
def cmd_pull(root: Path, mod, a) -> int:
    """The laptop leg: each project's own `<sync_cli> pull`, then its `jobs`
    output verbatim — or, for a campaign project, its `status <campaign_file>`
    output and what `sync-runs` would change from the pulled digest. Nothing
    else — no stamp, no render, no push, no ledger write.

    It is a separate verb because it has a separate precondition: every path
    it runs under is a `local_path` out of `projects.yaml`, which exists on
    exactly one machine. Asked anywhere else it says so once, by project,
    rather than failing a pull per project.
    """
    projects, _ = mod.load_projects(root)
    ledgers, _ = mod.load_ledgers(root)
    keys, notes = checkin_keys(projects, ledgers, a.project,
                               getattr(a, "category", None))
    runs_by_key = {led.key: len(led.runs) for led in ledgers}
    present, missing = split_by_root(projects, keys)

    def jobs_line(key: str) -> str:
        row = projects[key]
        return f"cd {row.get('local_path')} && {row.get('sync_cli')} jobs"

    def asks_campaign(key: str) -> bool:
        return campaign_status_cmd(projects[key]) is not None

    def reads_digest(key: str) -> bool:
        return asks_campaign(key) or digest_path(projects[key]) is not None

    def asks_jobs(key: str) -> bool:
        # A campaign project is read through its digest; squeue is not asked.
        return bool(runs_by_key.get(key)) and not reads_digest(key) and \
            "jobs" in (projects[key].get("sync_verbs") or [])

    if a.dry_run:
        print("== Cortex pull — dry run (nothing is reached) ==")
        for key in keys:
            row = projects[key]
            here = "" if key in present else "   (not on this machine)"
            print(f"\n{key} — {row.get('status')}{here}")
            print(f"  $ {pull_shell(row)}")
            if asks_campaign(key):
                print(f"  $ {campaign_status_shell(row)}")
            elif asks_jobs(key):
                print(f"  $ {jobs_line(key)}")
            if digest_path(row) is not None:
                print(f"  then sync-runs {key} --dry-run, reading "
                      f"{digest_path(row)}")
        for n in notes:
            print(f"\nnote: {n}")
        print(f"\n{len(present)} of {len(keys)} project(s) would be pulled. "
              "Run without --dry-run to pull.")
        return RC_OK

    for n in notes:
        print(f"note: {n}")
    if not keys:
        print("no project to pull — no `status: active` row and no ledger "
              "lists a run.")
        return RC_OK
    if not present:
        print("cortex pull: no project's `local_path` is on this machine:",
              file=sys.stderr)
        for key in missing:
            print(f"  - {key}: {_root_of(projects, key)} is not here",
                  file=sys.stderr)
        print(f"  {NOT_THE_LAPTOP}", file=sys.stderr)
        return RC_USAGE

    pulls = run_pull_streamed(projects, present)
    status_out: dict[str, str] = {}
    digest_out: dict[str, list] = {}
    for key in present:
        if not asks_campaign(key):
            continue
        out = run_campaign_status(projects[key])
        status_out[key] = out
        print(f"\n$ {campaign_status_shell(projects[key])}", flush=True)
        print(out, flush=True)
    for key in present:
        lines = read_digest_dry(mod, root, key, projects[key])
        if lines is not None:
            digest_out[key] = lines
    jobs_out: dict[str, str] = {}
    for key in present:
        if not asks_jobs(key):
            continue
        out = run_jobs(projects[key])
        if out is None:
            continue
        jobs_out[key] = out
        print(f"\n$ {jobs_line(key)}", flush=True)
        print(out, flush=True)

    failed = [k for k, (rc, _n) in pulls.items() if rc not in (0, None)]
    print("\n# The cluster by project — pull\n")
    for key in present:
        rc, note = pulls.get(key, (None, "not run"))
        print(f"{key}: " + ("pull ok" if rc == 0 else
                            (note or f"pull exited {rc}")))
        if key in status_out:
            print(status_out[key])
        if key in digest_out:
            print("\n".join(digest_out[key]))
        elif asks_campaign(key):
            print("  sync-runs: no `digest:` in projects.yaml — not read")
        if reads_digest(key):
            continue
        if key in jobs_out:
            print(jobs_out[key])
        elif asks_jobs(key):
            print("  (jobs printed nothing)")
        else:
            has = "jobs" in (projects[key].get("sync_verbs") or [])
            print("  jobs: " + ("no runs listed — not asked" if has
                                else "no jobs verb"))
    for key in missing:
        print(f"{key}: skipped — {_root_of(projects, key)} is not on this "
              "machine")
    if missing:
        print(f"  {NOT_THE_LAPTOP}")
    print("\nRecord what the jobs output says with `python3 scripts/cortex.py "
          "running|done <key> <jobid>` in the Cortex checkout — or, for a "
          "campaign project, `python3 scripts/cortex.py sync-runs <key>`, "
          "which records what its digest says; a result or a "
          "lesson is written only in the human's words. Then "
          "`pyauto-brain cortex checkin --apply` stamps and re-renders the "
          "board.")
    return RC_DRIFT if failed else RC_OK


# -------------------------------------------------------------- the door ---
def cmd_checkin(root: Path, mod, a) -> int:
    """The door, on any surface: stamp, render, push, read the ledger back.

    It reaches no cluster and shells out to no sync CLI — every path such a
    CLI runs under exists on the laptop alone, and the check-in must work on
    any surface. `pull` is that leg.
    """
    projects, _ = mod.load_projects(root)
    ledgers, _ = mod.load_ledgers(root)
    keys, notes = checkin_keys(projects, ledgers, a.project,
                               getattr(a, "category", None))
    if a.skip_pull:
        notes.append("--skip-pull: accepted and ignored — `checkin` no longer "
                     "pulls; the pull is `pyauto-brain cortex pull`, on the "
                     "laptop")

    if not a.apply:
        print("== Cortex check-in — dry run (nothing is written) ==")
        for key in keys:
            cat = category_of(projects[key])
            print(f"\n{key} — {projects[key].get('status')}"
                  + (f" · {cat}" if cat else ""))
        for n in notes:
            print(f"\nnote: {n}")
        print(f"\n{drift_line(drift_report(projects, mod=mod))}")
        print(f"\nwould stamp {CHECKIN_FILE}, re-render dashboard.md + "
              "dashboard.html + state.json, and read back "
              f"{len(keys)} project(s). Run with --apply to check in.")
        print("The pull is its own verb, on the laptop: "
              "`pyauto-brain cortex pull`.")
        return RC_OK

    # The push decision is read before anything is written.
    push_ok, push_why = push_preflight(root)
    push = push_ok if a.push is None else a.push
    push_note = ""
    if push and not push_ok:
        push, push_note = False, f"push: REFUSED — {push_why} ({PUSH_RULE})"
    elif not push:
        push_note = f"push: off — {push_why if a.push is None else '--no-push'}"

    stamp = _utc_now()
    write_checkin(root, stamp)
    c = census(root)
    pages = render_pages(c)
    for name, page in pages.items():
        (root / name).write_text(page, encoding="utf-8")
    mirror = write_science_mirror(c)

    push_lines = [push_note] if push_note else []
    if push:
        _ok, push_lines = push_ledger(root, stamp[:10], dirty_paths(root))

    print(f"\n# The Cortex by project — check-in {stamp}\n")
    print(f"{len(keys)} project(s) · {c['counts']['running']} running · "
          f"{c['counts']['open']} open · pages re-rendered")
    if mirror:
        print(f"Wrote: {mirror}")
    for line in notes + push_lines:
        print(line)
    if c["problems"]:
        print(f"the tree does not check ({len(c['problems'])} problem(s)) — "
              "run `python3 scripts/cortex.py check`")
    print(drift_line(drift_report(projects, mod=mod)))
    print()
    for key in keys:
        print("\n".join(project_digest(key, c)))
    print("The runs above are what the ledger says, not what the cluster "
          "says: `pyauto-brain cortex pull` on the laptop asks the cluster, "
          "and `python3 scripts/cortex.py running|done <key> <jobid>` records "
          "what it answered. A result or a lesson is written only in the "
          "human's words.")
    return RC_DRIFT if c["problems"] else RC_OK


# ------------------------------------------------------------ the issue ---
def sync_issue_body(body: str, block: str, begin: str, end: str) -> str:
    """`body` with the fenced ledger block replaced, or the block prepended
    (plus a blank line) when the markers are absent. The begin marker is
    matched by its constant prefix so a stale key still gets replaced."""
    prefix = begin.split("{", 1)[0].split(" begin", 1)[0] + " begin"
    lines = body.split("\n")
    start = next((i for i, ln in enumerate(lines) if ln.startswith(prefix)), None)
    stop = next((i for i, ln in enumerate(lines) if ln.strip() == end), None)
    new = block.rstrip("\n").split("\n")
    if start is not None and stop is not None and stop >= start:
        return "\n".join(lines[:start] + new + lines[stop + 1:])
    return "\n".join(new + [""] + lines)


def cmd_issue(root: Path, mod, a) -> int:
    projects, _ = mod.load_projects(root)
    ledgers, _ = mod.load_ledgers(root)
    home = _home(root)
    rc = RC_OK
    shown = 0
    for led in ledgers:
        if a.project and led.key not in a.project:
            continue
        if led.issue == "none":
            continue
        shown += 1
        block = mod.issue_block(led, projects.get(led.key, {}), mod.LOG_WINDOW, home)
        url = mod.issue_url(led.issue)
        print(f"== {led.key} → {url}")
        print(block, end="")
        if not a.apply:
            continue
        if shutil.which("gh") is None:
            print(f"issue: no `gh` on PATH — would write the block above to {url}")
            rc = RC_DRIFT
            continue
        view = subprocess.run(["gh", "issue", "view", url, "--json", "body",
                               "-q", ".body"], capture_output=True, text=True)
        if view.returncode != 0:
            print(f"issue: `gh issue view {url}` failed: {view.stderr.strip()[:200]}")
            rc = RC_DRIFT
            continue
        begin = mod.ISSUE_BEGIN.format(key=led.key)
        new_body = sync_issue_body(view.stdout, block, begin, mod.ISSUE_END)
        with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False,
                                         encoding="utf-8") as fh:
            fh.write(new_body)
            tmp = fh.name
        try:
            edit = subprocess.run(["gh", "issue", "edit", url, "--body-file", tmp],
                                  capture_output=True, text=True)
        finally:
            os.unlink(tmp)
        if edit.returncode != 0:
            print(f"issue: `gh issue edit {url}` failed: {edit.stderr.strip()[:200]}")
            rc = RC_DRIFT
        else:
            print(f"issue: {url} updated")
    if not shown:
        print("no project carries an `Issue:` — nothing to sync")
    return rc


# -------------------------------------------------------------------- CLI ---
def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="cortex",
        description="The Cortex Agent — the per-project science ledger over "
                    "PyAutoCortex: the board, the check-in, the issue block. "
                    "It records cluster facts and the human's words, never a "
                    "verdict of its own; a run is submitted only on the "
                    "human's ask.")
    sub = ap.add_subparsers(dest="verb")

    def common(p):
        p.add_argument("--cortex", default="",
                       help="the PyAutoCortex checkout (default: $PYAUTO_CORTEX, "
                            "then beside this Brain checkout)")
        return p

    c = common(sub.add_parser("census", help="what the Cortex is holding"))
    c.add_argument("--json", dest="as_json", action="store_true")

    d = common(sub.add_parser("dashboard", help="render dashboard.md/.html"))
    d.add_argument("--check", action="store_true",
                   help="exit 1 if the committed pages are stale")
    d.add_argument("--apply", action="store_true", help="write both pages")

    u = common(sub.add_parser(
        "pull", help="the laptop leg: pull every active project through its "
                     "own sync CLI and print its `jobs` output verbatim"))
    u.add_argument("--project", action="append", default=[], metavar="KEY",
                   help="pull only these projects (repeatable)")
    u.add_argument("--category", choices=SCIENCE_CATEGORIES, default=None,
                   help="pull only projects whose local_path sits in this "
                        "category folder (e.g. development)")
    u.add_argument("--dry-run", dest="dry_run", action="store_true",
                   help="name every pull and reach nothing")

    n = common(sub.add_parser(
        "checkin", help="the check-in door, on any surface: stamp, re-render "
                        "the board, push the ledger and read it back by "
                        "project (it reaches no cluster — that is `pull`)"))
    n.add_argument("--dry-run", dest="dry_run", action="store_true",
                   help="the default — say what would be written and write "
                        "nothing")
    n.add_argument("--apply", action="store_true",
                   help="do it: stamp, render (and push, per the push rule)")
    n.add_argument("--push", dest="push", action="store_const", const=True,
                   default=None,
                   help="push the ledger diff on `claude/checkin-<date>` "
                        "(allowed when the Cortex checkout is clean on `main` "
                        "with an `origin`; also the default when neither flag "
                        "is given)")
    n.add_argument("--no-push", dest="push", action="store_const", const=False,
                   help="never push — leave the check-in in the checkout")
    n.add_argument("--project", action="append", default=[], metavar="KEY",
                   help="read back only these projects (repeatable)")
    n.add_argument("--category", choices=SCIENCE_CATEGORIES, default=None,
                   help="read back only projects whose local_path sits in "
                        "this category folder (e.g. development)")
    n.add_argument("--skip-pull", dest="skip_pull", action="store_true",
                   help="accepted and ignored — `checkin` no longer pulls "
                        "(kept so an old paste still runs)")

    r = common(sub.add_parser(
        "drift", help="where projects.yaml and the laptop Science tree "
                      "disagree (reads, never writes; laptop only)"))
    r.add_argument("--science-root", dest="science_root", default="",
                   help="the Science tree (default: derived from the rows' "
                        "local_path)")
    r.add_argument("--json", dest="as_json", action="store_true")

    b = common(sub.add_parser(
        "birth", help="register a scaffolded Science project: its projects.yaml "
                      "row and ledger on claude/birth-<key> (dry run by default)"))
    b.add_argument("key", help="the project key = its folder name")
    b.add_argument("--category", required=True, choices=BIRTH_CATEGORIES)
    b.add_argument("--assistant", required=True,
                   help="the domain assistant it was scaffolded from, or none")
    b.add_argument("--summary", required=True, help="the ledger title, one line")
    b.add_argument("--issue", default="none", help="Repo#N or an issue URL")
    b.add_argument("--note", default="", help="a free-text note for the row")
    b.add_argument("--writeup", default="",
                   help="the workspace its findings are written up in "
                        "(a reduction project: autoreduce_workspace)")
    b.add_argument("--partition", default="ral", choices=("ral", "gpu", "both"))
    b.add_argument("--sync-verbs", dest="sync_verbs", default="",
                   help="comma-separated; default: read from the project's hpc/sync")
    b.add_argument("--science-root", dest="science_root", default="")
    b.add_argument("--apply", action="store_true", help="cut the branch and write")
    b.add_argument("--no-push", dest="push", action="store_false",
                   help="commit on the branch but do not push")

    i = common(sub.add_parser(
        "issue", help="the ledger block that sits at the top of each "
                      "project's issue; --apply writes it there with gh"))
    i.add_argument("--project", action="append", default=[], metavar="KEY")
    i.add_argument("--apply", action="store_true",
                   help="edit the issue body through `gh` (never creates one)")
    return ap


def main(argv=None) -> int:
    ap = build_parser()
    a = ap.parse_args(argv)
    verb = a.verb or "census"
    if verb == "census" and not hasattr(a, "cortex"):  # bare `cortex`
        a = ap.parse_args(["census"])

    root = resolve_root(getattr(a, "cortex", "") or None)
    try:
        mod = load_cortex(root)
    except CortexUnavailable as e:
        print(f"cortex: {e}", file=sys.stderr)
        return RC_USAGE

    try:
        if verb == "pull":
            return cmd_pull(root, mod, a)
        if verb == "checkin":
            return cmd_checkin(root, mod, a)
        if verb == "issue":
            return cmd_issue(root, mod, a)
        if verb == "drift":
            return cmd_drift(root, mod, a)
        if verb == "birth":
            return cmd_birth(root, mod, a)
        c = census(root)
    except mod.CortexError as e:
        print(f"cortex: {root}: {e}", file=sys.stderr)
        return RC_UNREADABLE
    except OSError as e:
        print(f"cortex: cannot read {root}: {e}", file=sys.stderr)
        return RC_UNREADABLE

    if verb == "census":
        # Drift is laptop state, so it stays out of census() — the board
        # rendered in CI must not depend on which machine ran it.
        drift = drift_report(c["projects"], mod=mod)
        if a.as_json:
            print(json.dumps({**c, "drift": drift}, indent=2))
        else:
            emit_census(c)
            print(drift_line(drift))
        return RC_OK
    if verb == "dashboard":
        return cmd_dashboard(root, c, a)
    ap.print_help(sys.stderr)
    return RC_USAGE


if __name__ == "__main__":
    sys.exit(main())
