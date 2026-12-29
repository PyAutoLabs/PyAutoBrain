"""Contract tests for the Brain board (board/_board.py).

Hermetic: PYAUTO_ROOT points at a fabricated PyAutoMind, BOARD_GH at a stub
`gh` serving fixture JSON, and BOARD_PAGES_BASE at file:// fixtures for the
sibling boards' badge.json — so the surface is asserted structurally with no
network and no real checkouts. The board is a read-only SURFACE: the stub
records every call so the tests can prove no mutating endpoint is ever hit,
and --apply writes only inside its --out directory.

Names here are fakes (ExampleOrg/RepoA) per the tenant firewall — the org is
derived from the fabricated body map at runtime, never asserted as an
instance fact. Repo names that DO appear (PyAutoBrain, PyAutoHeart, ...) come
from config/policy.yaml `board:`, the declared config surface.
"""

import base64
import html
import json
import os
import re
import stat
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

BRAIN_HOME = Path(__file__).resolve().parents[1]
BRAIN = BRAIN_HOME / "bin" / "pyauto-brain"

SURFACE_KEYS = {
    "generated", "org", "repo", "overnight", "heart", "heart_blockers",
    "heart_plan", "heart_monitoring", "performance",
    "hands", "versions", "community", "resume", "open_issues", "hygiene",
    "devbox", "autonomy", "doors", "boards", "degraded", "history",
    # The science organ's own counts (its dashboard.md counts table), None
    # when no Cortex is checked out.
    "cortex",
    # The Eyes organ's own counts (the head of its dashboard.md), None when
    # no Eyes is checked out.
    "eyes",
    # The Pulse organ's own counts (the head of its dashboard.md), None when
    # no Pulse is checked out.
    "pulse",
    "insight",
    # Homeostasis (maintenance orchestrator): counts and reads, None unless
    # BOARD_HOMEOSTASIS=1 (PyAutoBrain#747); its lists are homeostasis.json's.
    "homeostasis",
}

AUTONOMY_LOG = """\
# Autonomy calibration log

| date | task | effective level | gates | outcome |
|------|------|-----------------|-------|---------|
| 2026-08-01 | first-task (#1) | safe | tests pass | merged-unchanged |
| 2026-08-02 | second-task (#2) | supervised | tests pass | amended |
"""

HEART_PERFORMANCE = {
    "schema": 1,
    "gates": [
        {"repo": "RepoA", "workflow": "Smoke Tests", "median_s": 612.0,
         "pr_median_s": 640.0, "max_s": 745.0, "runs_counted": 14,
         "state": "warn", "spark": "▁▂▄▅",
         "actions_url": "https://example.invalid/RepoA/actions",
         "prompt": "Use the bug skill. smoke gate RepoA: median 9m12s over 14 runs, was 7m"},
        {"repo": "RepoB", "workflow": "Unit Tests", "median_s": 61.0,
         "max_s": 74.0, "runs_counted": 12, "state": "ok", "prompt": None,
         "actions_url": "https://example.invalid/RepoB/actions"},
    ],
    "history": [],
    # No hang events by default: the shared fixture is the all-green morning
    # the verdict tests assert against. HEART_BOARD_WITH_EVENT adds one.
    "events": [],
    "no_run": {
        "totals": {"slow": 21, "needs_fix": 4, "permanent": 46,
                   "unmeasured_slow": 7},
        "repos": [],
        "rows": [{"repo": "RepoA", "entry": "scripts/x.py", "marker": "SLOW",
                  "date": "2026-07-14", "measured": False,
                  "prompt": "Use the bug skill. no_run: RepoA scripts/x.py SLOW since "
                            "2026-07-14 with no measurement — retime it"}],
    },
}

HEART_PERFORMANCE_EVENT = {
    "kind": "timed_out",
    "repo": "RepoA",
    "workflow": "Smoke Tests",
    "run_url": "https://example.invalid/run/12",
    "duration_s": 300,
    "prompt": "Use the bug skill. kill timer: RepoA Smoke Tests TIMEOUT (300s) on "
              "https://example.invalid/run/12",
}

HEART_BOARD_JSON = {
    "schema_version": 3,
    "blockers": [{
        "text": "RepoA: nightly smoke red",
        "severity": "red",
        "repo": "RepoA",
        "repo_url": "https://example.invalid/RepoA",
        "run_url": "https://example.invalid/run/9",
        "prompt": "Use the bug skill. Heart board: RepoA nightly smoke red — https://example.invalid/run/9",
        # v3: a stale row carries the command that re-runs its check; a red
        # one has no such remedy — the fix is code, not a re-run.
        "command": None,
    }],
    # Additive to schema v2 — an older Heart publish simply omits it.
    "performance": HEART_PERFORMANCE,
}

HEART_BOARD_WITH_EVENT = {
    **HEART_BOARD_JSON,
    "performance": {**HEART_PERFORMANCE, "events": [HEART_PERFORMANCE_EVENT]},
}

HEART_BOARD_NO_PERFORMANCE = {
    k: v for k, v in HEART_BOARD_JSON.items() if k != "performance"}

BRAIN_PREV_BOARD_JSON = {
    "history": [{"date": "2026-08-20", "need_you": 3}],
}

REPOS_YAML = """\
repos:
  RepoA:
    github: ExampleOrg/RepoA
    category: library
  RepoB:
    github: ExampleOrg/RepoB
    category: workspace
"""

DASHBOARD_MD = """\
# Dashboard

| Where | Count |
|-------|------:|
| [In flight](#in-flight) (`active/`) | 1 |
| [Parked](#parked) (`parked.md`) | 3 |
| [Planned](#planned) (`planned.md`) | 6 |
| [Backlog](#backlog) (`draft/`) | 152 |
"""

VERSION = "2026.8.17.1"
RECENT = (datetime.now(timezone.utc) - timedelta(hours=3)).strftime(
    "%Y-%m-%dT%H:%M:%SZ")

EMPTY_SEARCH = {"items": []}


def _run_json(runs_conclusion="success"):
    return {"workflow_runs": [{
        "conclusion": runs_conclusion,
        "status": "completed",
        "created_at": RECENT,
        "id": 1,
        "html_url": "https://example.invalid/run/1",
    }]}


def _default_fixtures(**overrides):
    fx = {
        "runs.json": _run_json(),
        "jobs.json": {"jobs": [{"steps": [
            {"name": "ordinary step", "conclusion": "success"}]}]},
        "contents.json": {"content": base64.b64encode(
            f'__version__ = "{VERSION}"\n'.encode()).decode()},
        "release.json": {"tag_name": VERSION},
        "pending.json": {"items": [{
            "repository_url": "https://api.github.com/repos/ExampleOrg/RepoA",
            "number": 5,
            "title": "waiting release train",
            "html_url": "https://example.invalid/pr/5",
        }]},
        "issue_count.json": {"total_count": 42},
        "annotations.json": [],
        "comm_issues.json": EMPTY_SEARCH,
        "comm_prs.json": EMPTY_SEARCH,
        "comm_discussions.json": [],
        "comments.json": [],
    }
    fx.update(overrides)
    return fx


CORTEX_DASHBOARD_MD = """\
# PyAutoCortex Dashboard

| Where | Count |
|-------|------:|
| [Running](#projects) | 1 |
| [Open](#projects) | 4 |
| [Projects](#projects) | 3 |
"""

# The head of the Eyes' generated board is its counts table; its body carries
# one table per figure domain, which the strip must not count.
EYES_DASHBOARD_MD = """\
# PyAutoEyes — visualization dashboard

| Where | Count |
|-------|------:|
| [Instances](#instances) | 2 |
| [Figures](#instances) | 40 |
| [Behind](#instances) | 1 |
| [Critiques](#instances) | 3 |

## Instances

| [alpha](#alpha) | 7 | 9 |

## alpha

| [fit.png](https://example.invalid/fit.png) | 5 |
"""

# The head of the Pulse's generated board is its counts table; its body
# carries one table per project, which the strip must not count.
PULSE_DASHBOARD_MD = """\
# PyAutoPulse — profiling dashboard

| Where | Count |
|-------|------:|
| [Projects](#projects) | 1 |
| [Records](#projects) | 159 |
| [Comparisons](#projects) | 145 |
| [Drifted](#projects) | 0 |
| [Refused pairs](#projects) | 0 |
| [Cached](#projects) | 0 |
| [Failed](#projects) | 0 |

## Projects

| [alpha_profiling](#alpha_profiling) | 7 | 9 |
"""


def _fabricate(tmp_path, fixtures, heart_board=None):
    """A PYAUTO_ROOT with a fabricated Mind, file:// sibling-board badges, and
    a stub gh serving per-endpoint fixture JSON, logging every invocation.
    `heart_board` overrides the Heart's published machine surface."""
    mind = tmp_path / "PyAutoMind"
    (mind / "active").mkdir(parents=True)
    (mind / "repos.yaml").write_text(REPOS_YAML)
    (mind / "dashboard.md").write_text(DASHBOARD_MD)
    # The shape the intake conductor writes: a title, a blank line, then the
    # header block — `Status:` included, which is not a board facet.
    (mind / "active" / "some_task.md").write_text(
        "# Fix the fixture widget\n"
        "\n"
        "Type: bug\n"
        "Target: RepoA\n"
        "Difficulty: large\n"
        "Autonomy: supervised\n"
        "Priority: high\n"
        "Status: formalised\n"
        "\n"
        "The body, which mentions Priority: low to prove only the header "
        "block is read.\n")
    (mind / "queue.md").write_text(
        "# Queue\n\ndraft/feature/repoa/one.md\ndraft/feature/repoa/two.md\n")
    (mind / "autonomy_log.md").write_text(AUTONOMY_LOG)

    # The Cortex beside it, with the board its own renderer generates: the
    # Brain board composes those counts rather than recomputing them.
    cortex = tmp_path / "PyAutoCortex"
    cortex.mkdir()
    (cortex / "dashboard.md").write_text(CORTEX_DASHBOARD_MD)
    eyes = tmp_path / "PyAutoEyes"
    eyes.mkdir()
    (eyes / "dashboard.md").write_text(EYES_DASHBOARD_MD)
    pulse = tmp_path / "PyAutoPulse"
    pulse.mkdir()
    (pulse / "dashboard.md").write_text(PULSE_DASHBOARD_MD)

    # One badge per sibling board named in the declared config surface —
    # read from policy.yaml so no board repo name is hardcoded here.
    import yaml
    board_cfg = yaml.safe_load(
        (BRAIN_HOME / "config" / "policy.yaml").read_text())["board"]
    pages = tmp_path / "pages"
    board_repos = set((board_cfg.get("boards") or {}).values())
    board_repos.add(board_cfg["heart_board"])
    for board_repo in board_repos:
        (pages / board_repo).mkdir(parents=True)
        (pages / board_repo / "badge.json").write_text(json.dumps({
            "schemaVersion": 1, "label": board_repo.lower(),
            "message": "GREEN", "color": "brightgreen"}))
    # The Heart's machine surface (structured blockers) and the Brain's own
    # previous page (the self-carrying trend history).
    (pages / board_cfg["heart_board"] / "board.json").write_text(
        json.dumps(heart_board if heart_board is not None else HEART_BOARD_JSON))
    brain_repo = (board_cfg.get("boards") or {}).get("brain", "PyAutoBrain")
    (pages / brain_repo).mkdir(parents=True, exist_ok=True)
    (pages / brain_repo / "board.json").write_text(
        json.dumps(BRAIN_PREV_BOARD_JSON))

    # Community comes only from the organ's published snapshot/state pair.
    from ears_fixtures import row, write_feed
    community_rows = []
    for key, kind in (("comm_issues.json", "issue"), ("comm_prs.json", "pr"),
                      ("comm_discussions.json", "discussion")):
        raw = fixtures.get(key, [])
        raw = raw.get("items", []) if isinstance(raw, dict) else raw
        for item in raw:
            repo = item.get("repository_url", "https://api.github.com/repos/ExampleOrg/.github").split("/repos/")[-1]
            actor = (item.get("user") or {}).get("login", "visitor")
            community_rows.append(row(kind, item["number"], repo,
                awaiting=item.get("ears_awaiting", True), author=actor, title=item["title"]))
    write_feed(pages / board_cfg["boards"].get("ears", "PyAutoEars"), community_rows)

    fixture_dir = tmp_path / "fixtures"
    fixture_dir.mkdir()
    for name, payload in fixtures.items():
        (fixture_dir / name).write_text(json.dumps(payload))

    stub = tmp_path / "gh"
    stub.write_text(f"""#!/usr/bin/env bash
echo "$@" >> "{tmp_path}/gh_calls.log"
for arg in "$@"; do
  case "$arg" in
    repos/*/actions/workflows/*)      cat "{fixture_dir}/runs.json"; exit 0 ;;
    repos/*/actions/runs/*/jobs)      cat "{fixture_dir}/jobs.json"; exit 0 ;;
    repos/*/check-runs/*/annotations) cat "{fixture_dir}/annotations.json"; exit 0 ;;
    repos/*/contents/*)               cat "{fixture_dir}/contents.json"; exit 0 ;;
    repos/*/releases/latest)          cat "{fixture_dir}/release.json"; exit 0 ;;
    search/issues?q=*pending-release*) cat "{fixture_dir}/pending.json"; exit 0 ;;
    "search/issues?q="*"is:issue+is:open&per_page=1") cat "{fixture_dir}/issue_count.json"; exit 0 ;;
    q=org:*is:issue*)                 cat "{fixture_dir}/comm_issues.json"; exit 0 ;;
    q=org:*is:pr*)                    cat "{fixture_dir}/comm_prs.json"; exit 0 ;;
    q=repo:*)                         cat "{fixture_dir}/comm_prs.json"; exit 0 ;;
    repos/*/discussions)              cat "{fixture_dir}/comm_discussions.json"; exit 0 ;;
    */comments)                       cat "{fixture_dir}/comments.json"; exit 0 ;;
  esac
done
exit 1
""")
    stub.chmod(stub.stat().st_mode | stat.S_IEXEC)
    return stub


def _run(args, tmp_path, stub, env_extra=None):
    env = {
        **os.environ,
        "PYAUTO_ROOT": str(tmp_path),
        "BOARD_GH": str(stub),
        "BOARD_PAGES_BASE": f"file://{tmp_path}/pages",
        # Isolated from any devbox observation committed to this checkout.
        "BOARD_DEVBOX_FILE": str(tmp_path / "devbox_board.json"),
        "COMMUNITY_GH": str(stub),
        "COMMUNITY_SEARCH_PAUSE": "0",
    }
    env.pop("BOARD_HYGIENE_SCAN", None)  # scans are opt-in per test
    env.pop("BOARD_HYGIENE_LEDGER", None)  # so is the ledger
    env.update(env_extra or {})
    return subprocess.run(
        [str(BRAIN), "board", *args],
        capture_output=True, text=True, env=env, cwd=tmp_path,
    )


def _surface(tmp_path, fixtures=None):
    stub = _fabricate(tmp_path, fixtures or _default_fixtures())
    r = _run(["--json"], tmp_path, stub)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout), tmp_path / "gh_calls.log"


# ----------------------------------------------------------------- surface --








def test_json_surface_is_complete_and_derives_org(tmp_path):
    data, log = _surface(tmp_path)
    assert set(data) == SURFACE_KEYS
    assert data["org"] == "ExampleOrg"
    assert data["heart"] is None and data["community"] is None
    assert data["resume"]["tasks"] == [] and data["versions"]["stamps"] == []
    assert data["autonomy"] == data["history"] == []
    assert data["performance"] is not None
    assert {"intake", "health", "vitals", "prm", "start_dev"} <= {d["verb"] for d in data["doors"]}
    assert "wake_up" not in {d["verb"] for d in data["doors"]}
    calls = log.read_text()
    assert "/contents/" not in calls
    assert "graphql" not in calls
    assert "search/issues?q=is:pr" not in calls


def test_all_green_is_clear_to_work(tmp_path):
    stub = _fabricate(tmp_path, _default_fixtures())
    r = _run(["--badge"], tmp_path, stub)
    badge = json.loads(r.stdout)
    assert badge == {"schemaVersion": 1, "label": "brain",
                     "message": "Agents & workflows", "color": "brightgreen"}


def test_overnight_runs_no_longer_change_brain_badge_or_feed(tmp_path):
    stub = _fabricate(tmp_path, _default_fixtures(**{
        "runs.json": _run_json("failure")}))
    badge = json.loads(_run(["--badge"], tmp_path, stub).stdout)
    assert badge["message"] == "Agents & workflows"
    assert badge["color"] == "brightgreen"
    assert json.loads(_run(["--json"], tmp_path, stub).stdout)["overnight"] == []
    assert json.loads(_run(["--state"], tmp_path, stub).stdout)["items"] == []
    assert "Review overnight work" not in _run([], tmp_path, stub).stdout


# -------------------------------------------------------------------- html --


def test_html_is_self_contained_with_one_tap_payloads(tmp_path):
    stub = _fabricate(tmp_path, _default_fixtures(**{
        "runs.json": _run_json("failure")}))
    r = _run(["--html"], tmp_path, stub)
    page = r.stdout
    import sys
    sys.path.insert(0, str(BRAIN_HOME / "board"))
    from copy_contract import assert_portable_copy_payloads
    assert_portable_copy_payloads(page)
    assert "unspecified task into a concrete next step" in page
    # Self-containment: inline script and href anchors are allowed; external
    # ASSETS are not (the invariant the Heart board's tests settled on).
    # data-cmd payloads legitimately carry URLs, so strip them first.
    import re
    stripped = re.sub(r'data-cmd="[^"]*"', 'data-cmd=""', page)
    assert "<link" not in stripped
    assert " src=" not in stripped
    assert "fetch(" not in stripped
    assert "@import" not in stripped
    # One-tap payloads for each actionable row family.
    assert 'data-cmd="Use the start-dev skill."' in page
    assert 'data-cmd="Use the health skill."' in page
    assert 'data-cmd="Use the community skill."' in page
    assert 'data-cmd="Use the issue-cleanup skill."' in page
    assert 'data-cmd="Use the prm skill."' in page
    assert "Use the bug skill. overnight:" not in page  # Scientist owns this entry
    # The local morning leg is a TERMINAL chip, not a Claude payload.
    assert "morning.sh" not in page
    # The doors roster is on the page.
    assert 'data-cmd="Use the intake skill."' in page
    # Keep the Markdown source without the redundant repository link.
    assert '<a href="board.md" class="board-source-link" title="Markdown version" aria-label="Markdown version"><svg' in page
    assert 'GitHub Page</a>' not in page


# --------------------------------------------------------------- the look --
# The page dresses in the shared theme's vocabulary (board/_theme.py): the
# accent is identity, a tone is judgement. These assert that each section
# spends colour on a FACET rather than on decoration — a row's repo, its
# state, its tier — so the board is scannable rather than merely blue.


def test_navigation_matches_the_reduced_scope(tmp_path):
    stub = _fabricate(tmp_path, _default_fixtures())
    page = _run(["--html"], tmp_path, stub).stdout
    nav = re.search(r'<nav class="board-nav".*?</nav>', page, re.S).group()
    targets = re.findall(r'href="#([^"]+)"', nav)
    assert targets == ["agents", "maintenance", "homeostasis"]
    for target in targets:
        assert f'id="{target}"' in page
    assert page.index('<h2>Agents &amp; workflows') < page.index('<h2>Maintenance')
    assert 'id="overnight"' not in page


def test_unavailable_performance_is_local_to_maintenance(tmp_path):
    stub = _fabricate(tmp_path, _default_fixtures())
    page = _run(["--html"], tmp_path, stub, {"BOARD_PAGES_BASE": "file:///nope"}).stdout
    assert "Performance evidence unavailable" in page
    assert "Degraded" not in page
    assert 'id="readiness"' not in page


def test_a_door_is_accented_only_when_it_acts(tmp_path):
    stub = _fabricate(tmp_path, _default_fixtures())
    page = _run(["--html"], tmp_path, stub).stdout
    assert '<span class="pill">conductor</span>' in page
    assert '<span class="pill n">faculty</span>' in page
    assert '<span class="pill n">skill</span>' in page


def test_apply_writes_the_four_pages_files(tmp_path):
    stub = _fabricate(tmp_path, _default_fixtures())
    out = tmp_path / "site"
    r = _run(["--apply", "--out", str(out)], tmp_path, stub)
    assert r.returncode == 0, r.stderr
    for name in ("index.html", "badge.json", "board.json", "board.md"):
        assert (out / name).is_file(), name
    badge = json.loads((out / "badge.json").read_text())
    assert badge["label"] == "brain"


def _community_item(repo, number, login, title, comments=0):
    return {
        "number": number,
        "title": title,
        "user": {"login": login, "type": "User"},
        "html_url": f"https://github.com/{repo}/issues/{number}",
        "labels": [],
        "comments": comments,
        "updated_at": "2026-07-10T00:00:00Z",
        "repository_url": f"https://api.github.com/repos/{repo}",
    }






def test_boards_footer_lists_the_family_without_self(tmp_path):
    stub = _fabricate(tmp_path, _default_fixtures())
    page = _run(["--html"], tmp_path, stub).stdout
    footer = page[page.rindex("Boards:"):]
    # Each sibling is a chip tagged with its organ key (which is also what
    # tints it — board/_theme.py); the label is the organ's display name.
    for name in ("mind", "heart", "hands", "memory", "organism"):
        assert f'data-organ="{name}"' in footer, name
    assert 'data-organ="brain"' not in footer  # a board never links itself




HEART_BOARD_STALE = {
    "schema_version": 3,
    "blockers": [
        {"text": "install verification not run", "severity": "stale",
         "repo": None, "repo_url": None, "run_url": None,
         "command": "pyauto-heart verify_install --report-json",
         "prompt": "Use the health skill. run `pyauto-heart verify_install --report-json` — …"},
        {"text": "no release validation for current source", "severity": "stale",
         "repo": None, "repo_url": None, "run_url": None, "command": None,
         "prompt": "Use the health skill. dispatch a release rehearsal with `/release rehearse` — …"},
    ],
    "stale_plan": {
        "count": 2,
        "command": None,
        "prompt": "Use the health skill. clear the Heart's 2 evidence gap(s) — …\n1. …\n2. …",
    },
}


















def test_blocked_gate_annotation_is_not_aggregated_on_brain(tmp_path):
    stub = _fabricate(tmp_path, _default_fixtures(**{
        "jobs.json": {"jobs": [{"id": 77, "steps": [
            {"name": "Blocked at a gate — no release made",
             "conclusion": "success"}]}]},
        "annotations.json": [
            {"title": "Nightly release blocked",
             "message": "The driver stopped at a gate (exit 3); no release "
                        "was made.",
             "annotation_level": "warning"}]}))
    page = _run(["--html"], tmp_path, stub).stdout
    assert "The driver stopped at a gate (exit 3)" not in page


def _devbox_payload(ts):
    return {
        "schema": 1,
        "ts": ts,
        "hygiene": {"rows": [
            {"mode": "artifacts", "status": "debris", "count": 4,
             "summary": "4 generated packaging leftovers across 2 repos",
             "delegate": "Use the repo-cleanup skill."},
            {"mode": "crlf", "status": "clean", "count": 0,
             "summary": "clean", "delegate": "/refactor"},
        ]},
        "worktrees": [
            {"repo": "RepoA", "branch": "feature/x", "ahead": 2,
             "dirty": False, "stashes": 1}],
    }


def test_devbox_observation_renders_age_stamped(tmp_path):
    stub = _fabricate(tmp_path, _default_fixtures())
    fresh = (datetime.now(timezone.utc) - timedelta(hours=5)).strftime(
        "%Y-%m-%dT%H:%M:%SZ")
    (tmp_path / "devbox_board.json").write_text(
        json.dumps(_devbox_payload(fresh)))
    page = _run(["--html"], tmp_path, stub).stdout
    assert "Local observations" in page and "5h" in page
    assert "packaging leftovers" in page
    assert 'data-cmd="Use the repo-cleanup skill."' in page  # the row's own delegate door
    assert "<b>crlf</b>" not in page  # clean rows are not rendered
    assert "feature/x" in page and "2 unpushed" in page


def _hygiene_stub(tmp_path):
    hyg = tmp_path / "hygiene_stub.sh"
    decision = {"decision": "HygieneDecision", "repos_declared": 14,
                "repos_present": 12, "rows": [
                    {"mode": "deps", "kind": "surface", "status": "debris",
                     "count": 3, "summary": "3 dependency caps trail the floor",
                     "delegate": "Use the bug skill."},
                    {"mode": "crlf", "kind": "debris", "status": "clean",
                     "count": 0, "summary": "clean", "delegate": "/refactor"}]}
    hyg.write_text("#!/usr/bin/env bash\ncat <<'EOF'\n"
                   + json.dumps(decision) + "\nEOF\n")
    hyg.chmod(hyg.stat().st_mode | stat.S_IEXEC)
    return hyg


def test_cloud_hygiene_scan_renders_and_supersedes_devbox_rows(tmp_path):
    stub = _fabricate(tmp_path, _default_fixtures())
    fresh = (datetime.now(timezone.utc) - timedelta(hours=2)).strftime(
        "%Y-%m-%dT%H:%M:%SZ")
    (tmp_path / "devbox_board.json").write_text(
        json.dumps(_devbox_payload(fresh)))
    env = {"BOARD_HYGIENE_SCAN": "1",
           "BOARD_HYGIENE_CMD": str(_hygiene_stub(tmp_path))}
    page = _run(["--html"], tmp_path, stub, env_extra=env).stdout
    # The cloud scan is its own section, honest about coverage, chips = the
    # rows' own delegate doors; clean rows stay quiet.
    assert "Hygiene" in page and "12/14" in page
    assert "dependency caps trail the floor" in page
    assert 'data-cmd="Use the bug skill."' in page
    # The dev-box section keeps only what the cloud cannot see: worktrees.
    assert "packaging leftovers" not in page
    assert "feature/x" in page
    # Without the env, the scan never runs (terminal digests stay instant).
    s = json.loads(_run(["--json"], tmp_path, stub).stdout)
    assert s["hygiene"] is None


def test_hygiene_ledger_fills_history_and_draws_a_sparkline_per_row(tmp_path):
    """PyAutoBrain#735: with a ledger, the render upserts today's line (once,
    however often it re-runs), board.json carries one history point per day,
    every hygiene row gets a sparkline, and --apply publishes the sidecar."""
    stub = _fabricate(tmp_path, _default_fixtures())
    path = tmp_path / "hygiene_ledger.jsonl"
    path.write_text(json.dumps({"date": "2000-01-01", "sha": "old",
                                "rows": {"deps": 1, "crlf": 2},
                                "findings": {}}) + "\n")
    env = {"BOARD_HYGIENE_SCAN": "1",
           "BOARD_HYGIENE_CMD": str(_hygiene_stub(tmp_path)),
           "BOARD_HYGIENE_LEDGER": str(path)}
    for _ in range(2):  # a same-day re-run must not add a line
        r = _run(["--json"], tmp_path, stub, env_extra=env)
        assert r.returncode == 0, r.stderr
    s = json.loads(r.stdout)
    assert len(path.read_text().splitlines()) == 2
    assert [h["date"] for h in s["history"]][0] == "2000-01-01"
    assert len(s["history"]) == 2
    assert s["history"][1]["rows"] == {"deps": 3, "crlf": 0}
    assert all(row["spark"] for row in s["hygiene"]["rows"])
    page = _run(["--html"], tmp_path, stub, env_extra=env).stdout
    assert "Hygiene trend (2 days" in page
    assert s["hygiene"]["rows"][0]["spark"] in page
    marker = tmp_path / "hygiene_ledger.jsonl.fetched.json"
    # A run that skipped the fetch (no marker) publishes nothing at all.
    r = _run(["--apply", "--out", str(tmp_path / "site0")], tmp_path, stub,
             env_extra=env)
    assert r.returncode == 5 and "marker is missing" in r.stderr
    assert not (tmp_path / "site0").exists()
    marker.write_text('{"days": 1, "outcome": "fetched"}')  # what fetch wrote
    assert _run(["--apply", "--out", str(tmp_path / "site")], tmp_path, stub,
                env_extra=env).returncode == 0
    assert (tmp_path / "site" / "hygiene_ledger.jsonl").read_text() == path.read_text()
    # A ledger holding fewer days than its fetch read is never published.
    marker.write_text('{"days": 9}')
    r = _run(["--apply", "--out", str(tmp_path / "site2")], tmp_path, stub,
             env_extra=env)
    assert r.returncode == 5 and "shorter ledger" in r.stderr
    assert not (tmp_path / "site2").exists()
    marker.unlink()
    # No ledger configured: no history, as before.
    env.pop("BOARD_HYGIENE_LEDGER")
    assert json.loads(_run(["--json"], tmp_path, stub,
                           env_extra=env).stdout)["history"] == []


def test_a_partial_refs_row_is_visible_on_the_board(tmp_path):
    """An absent repo makes refs `partial` (PyAutoBrain#735): the board must
    show that row, not hide it among the quiet clean ones."""
    stub = _fabricate(tmp_path, _default_fixtures())
    hyg = tmp_path / "hygiene_partial.sh"
    decision = {"decision": "HygieneDecision", "repos_declared": 2, "repos_present": 2,
                "rows": [{"mode": "refs", "kind": "finding", "status": "partial",
                          "count": 1, "summary": "1 folder-list defects; refs into "
                          "repos not present here: RepoB (3)", "delegate": "/refactor",
                          "findings": [], "absent_repos": {"RepoB": 3}}]}
    hyg.write_text("#!/usr/bin/env bash\ncat <<'EOF'\n" + json.dumps(decision) + "\nEOF\n")
    hyg.chmod(hyg.stat().st_mode | stat.S_IEXEC)
    env = {"BOARD_HYGIENE_SCAN": "1", "BOARD_HYGIENE_CMD": str(hyg)}
    page = _run(["--html"], tmp_path, stub, env_extra=env).stdout
    assert "repos not present here: RepoB (3)" in page and ">partial<" in page
    md = _run([], tmp_path, stub, env_extra=env).stdout
    assert "repos not present here: RepoB (3)" in md
    s = json.loads(_run(["--json"], tmp_path, stub, env_extra=env).stdout)
    assert s["hygiene"]["rows"][0]["absent_repos"] == {"RepoB": 3}


def test_expired_devbox_observation_is_dropped(tmp_path):
    stub = _fabricate(tmp_path, _default_fixtures())
    old = (datetime.now(timezone.utc) - timedelta(days=9)).strftime(
        "%Y-%m-%dT%H:%M:%SZ")
    (tmp_path / "devbox_board.json").write_text(
        json.dumps(_devbox_payload(old)))
    s = json.loads(_run(["--json"], tmp_path, stub).stdout)
    assert s["devbox"] is None


# ----------------------------------------------------------------- publish --


def _publish_env(tmp_path, hygiene_json=None):
    """A fabricated Brain repo (with a bare origin), workspace, and stub
    hygiene entrypoint for board publish."""
    workspace = tmp_path / "ws"
    dirty_repo = workspace / "RepoA"
    dirty_repo.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", "-b", "main", str(dirty_repo)], check=True)
    (dirty_repo / "f.txt").write_text("x")
    subprocess.run(["git", "-C", str(dirty_repo), "add", "."], check=True)
    subprocess.run(["git", "-C", str(dirty_repo), "-c", "user.email=t@t",
                    "-c", "user.name=t", "commit", "-qm", "seed"], check=True)
    subprocess.run(["git", "-C", str(dirty_repo), "checkout", "-qb",
                    "feature/task"], check=True)

    origin = tmp_path / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)],
                   check=True)
    brain = tmp_path / "brainrepo"
    subprocess.run(["git", "clone", "-q", str(origin), str(brain)], check=True)
    (brain / "seed.txt").write_text("seed")
    subprocess.run(["git", "-C", str(brain), "add", "."], check=True)
    subprocess.run(["git", "-C", str(brain), "-c", "user.email=t@t",
                    "-c", "user.name=t", "commit", "-qm", "seed"], check=True)
    subprocess.run(["git", "-C", str(brain), "push", "-q", "-u", "origin",
                    "main"], check=True)

    hyg = tmp_path / "hygiene_stub.sh"
    home = os.path.expanduser("~")
    default_decision = {"decision": "HygieneDecision", "rows": [
        {"mode": "artifacts", "kind": "debris", "status": "debris", "count": 2,
         "summary": f"2 leftovers under {home}/Code somewhere",
         "delegate": "Use the repo-cleanup skill."}]}
    hyg.write_text("#!/usr/bin/env bash\ncat <<'EOF'\n"
                   + json.dumps(hygiene_json or default_decision)
                   + "\nEOF\n")
    hyg.chmod(hyg.stat().st_mode | stat.S_IEXEC)

    return {
        **os.environ,
        "PYAUTO_ROOT": str(workspace),
        "BOARD_PUBLISH_REPO": str(brain),
        "BOARD_DEVBOX_FILE": str(brain / "state" / "devbox_board.json"),
        "BOARD_HYGIENE_CMD": str(hyg),
        "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
        "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
    }, brain, origin


def test_publish_dry_run_distills_and_scrubs(tmp_path):
    env, brain, _origin = _publish_env(tmp_path)
    r = subprocess.run([str(BRAIN), "board", "publish", "--dry-run"],
                       capture_output=True, text=True, env=env, cwd=tmp_path)
    assert r.returncode == 0, r.stderr
    payload = json.loads(r.stdout)
    assert payload["schema"] == 1
    # Worktree scan sees the off-main repo; only names travel.
    assert payload["worktrees"][0]["repo"] == "RepoA"
    assert payload["worktrees"][0]["branch"] == "feature/task"
    # The hygiene summary's home path was collapsed before leaving the box.
    summary = payload["hygiene"]["rows"][0]["summary"]
    assert os.path.expanduser("~") not in summary
    assert "~/Code" in summary
    # Dry run wrote nothing.
    assert not (brain / "state" / "devbox_board.json").exists()


def test_publish_commits_and_pushes_to_main_only(tmp_path):
    env, brain, origin = _publish_env(tmp_path)
    r = subprocess.run([str(BRAIN), "board", "publish", "--no-hygiene"],
                       capture_output=True, text=True, env=env, cwd=tmp_path)
    assert r.returncode == 0, r.stderr
    # The observation landed on the bare origin's main.
    shown = subprocess.run(
        ["git", "-C", str(origin), "show", "main:state/devbox_board.json"],
        capture_output=True, text=True)
    assert shown.returncode == 0
    assert json.loads(shown.stdout)["worktrees"][0]["repo"] == "RepoA"
    assert "hygiene" not in json.loads(shown.stdout)  # --no-hygiene
    # Re-publishing an identical observation pushes nothing new — and the
    # comparison ignores the timestamp by design (an unchanged observation
    # must not re-trigger the board just because the clock moved).
    r2 = subprocess.run([str(BRAIN), "board", "publish", "--no-hygiene"],
                        capture_output=True, text=True, env=env, cwd=tmp_path)
    assert "nothing to push" in r2.stdout
    state_file = brain / "state" / "devbox_board.json"
    stored = json.loads(state_file.read_text())
    stored["ts"] = "2020-01-01T00:00:00Z"
    state_file.write_text(json.dumps(stored, indent=2, sort_keys=True) + "\n")
    r2b = subprocess.run([str(BRAIN), "board", "publish", "--no-hygiene"],
                         capture_output=True, text=True, env=env, cwd=tmp_path)
    assert "nothing to push" in r2b.stdout
    # Off main, publish refuses (guard against feature-branch commits).
    subprocess.run(["git", "-C", str(brain), "checkout", "-qb", "other"],
                   check=True)
    r3 = subprocess.run([str(BRAIN), "board", "publish", "--no-hygiene"],
                        capture_output=True, text=True, env=env, cwd=tmp_path)
    assert r3.returncode == 2
    assert "main only" in r3.stderr


# --------------------------------------------------------------- read-only --


def test_board_never_hits_a_mutating_endpoint(tmp_path):
    s, log = _surface(tmp_path)
    calls = log.read_text().splitlines()
    assert calls, "the stub gh was never consulted"
    for call in calls:
        args = call.split()
        assert "-X" not in args or args[args.index("-X") + 1] == "GET", call
        for verb in ("POST", "PATCH", "PUT", "DELETE"):
            assert verb not in args, call


# --------------------------------------------------------------- degrading --


def test_retired_sections_absent_from_html_and_markdown(tmp_path):
    stub = _fabricate(tmp_path, _default_fixtures())
    for args in (["--html"], []):
        page = _run(args, tmp_path, stub).stdout
        for label in ("Morning sync", "Readiness &", "Version consistency", "Community Ears", "## Resume", "Autonomous runs", "Degraded", "need you", " · trend", "GitHub Page"):
            assert label not in page
        assert "Investigate slow tests" in page
        assert "ci-speedup skill" in page


# ------------------------------------------------------- the autonomy chips --






def test_legacy_copy_payload_is_portable_but_terminal_payload_is_unchanged():
    import sys
    sys.path.insert(0, str(BRAIN_HOME / "board"))
    import _board as b
    page = b._row("Legacy", "/health Inspect <repo> & preserve edits")
    assert 'data-cmd="Use the health skill. Inspect &lt;repo&gt; &amp; preserve edits"' in page
    assert 'data-cmd="/health"' in b._row("Terminal", "/health", term=True)


# ------------------------------------------------------------- physiology --
# Epic physiology-life phase 2: the directory gains a Physiology group built
# from the router's generated roster (config/physiology.yaml), never typed here.

PHYSIOLOGY_LABELS = ["Growth (dev orchestrator)", "Homeostasis (maintenance orchestrator)",
                     "Metabolism (science orchestrator)", "Adaptation (experiment orchestrator)",
                     "Remodelling (architecture orchestrator)",
                     "Digestion (software waste orchestrator)",
                     "Reflection (knowledge review orchestrator)",
                     "Autonomic (master orchestrator)"]


def test_directory_lists_the_physiology_group_with_paired_names(tmp_path):
    stub = _fabricate(tmp_path, _default_fixtures())
    data = json.loads(_run(["--json"], tmp_path, stub).stdout)
    procs = [d for d in data["doors"] if d["tier"] == "physiology"]
    assert [d["label"] for d in procs] == PHYSIOLOGY_LABELS
    assert {d["verb"]: d["status"] for d in procs}["growth"] == "live"
    # Listed, not driven: never a skill door, never a copy payload.
    assert "growth" not in {d["verb"] for d in data["doors"] if d["tier"] == "skill"}
    md = _run([], tmp_path, stub).stdout
    assert "### Physiology — processes and Autonomic" in md
    for label in PHYSIOLOGY_LABELS:
        assert f"- **{label}** — " in md
    assert "Use the growth skill" not in md
    page = _run(["--html"], tmp_path, stub).stdout
    assert "<summary>Physiology — processes and Autonomic (listed, not driven)</summary>" in page
    assert "<b>Autonomic (master orchestrator)</b>" in page
    assert 'data-cmd="Use the growth skill."' not in page
