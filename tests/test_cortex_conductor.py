"""Contract tests for the Cortex conductor — the Brain's science door.

These run against the **real** Cortex checkout's `tests/fixtures/skeleton`,
not a copy: that fixture is the schema's own witness (project `example`,
active on both partitions with two runs and seven log entries and an issue;
`single`, active on one partition with nothing out; `wound_down`, retired;
`sleeping`, dormant with no ledger at all; a `checkin.yaml`), and a copy here
would drift from the schema it claims to exercise. When no Cortex is checked
out every test skips cleanly — `tests.yml` checks the repo out so CI does
exercise them.

The module is imported directly wherever the assertion is about a value (the
census, a page, the normaliser); the CLI is exercised by subprocess where the
assertion is about exit codes, because those are the `dashboard_refresh.yml`
contract.
"""

import json
import os
import re
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from _helpers import git_in as _git, hold_clock, load_module

BRAIN_HOME = Path(__file__).resolve().parents[1]
CONDUCTOR = BRAIN_HOME / "agents" / "conductors" / "cortex" / "_cortex.py"
BRAIN = BRAIN_HOME / "bin" / "pyauto-brain"


_cortex = load_module("_cortex_under_test", CONDUCTOR, register=False)


def _owner() -> str:
    """The issue owner the Cortex script defaults to — read from it, never stated here."""
    return _cortex.load_cortex(cortex_root()).DEFAULT_ISSUE_OWNER


def cortex_root() -> Path:
    """The real PyAutoCortex checkout, or skip."""
    env = os.environ.get("PYAUTO_CORTEX")
    for candidate in ([Path(env)] if env else []) + [BRAIN_HOME.parent / "PyAutoCortex"]:
        if (candidate / "scripts" / "cortex.py").is_file():
            return candidate
    pytest.skip("no PyAutoCortex checkout beside PyAutoBrain")


@pytest.fixture(scope="module")
def skeleton():
    root = cortex_root() / "tests" / "fixtures" / "skeleton"
    if not (root / "projects" / "example.md").is_file():
        pytest.skip("PyAutoCortex checkout has no ledger skeleton fixture")
    return root


@pytest.fixture()
def tmp_skeleton(tmp_path, skeleton):
    """A writable copy of the fixture — outside any git repo, so the renderer
    derives no `home` and the pages are identical wherever this runs."""
    dst = tmp_path / "cortex"
    shutil.copytree(skeleton, dst)
    return dst


def _run(args, cwd=None, env=None):
    return subprocess.run([sys.executable, str(CONDUCTOR), *args],
                          capture_output=True, text=True, cwd=cwd, env=env)


FAKE_CLI = """#!/bin/sh
case "$1" in
  pull) echo "pulled {key}"; exit {pull_rc} ;;
  jobs) echo "JOBID        PARTITION  STATE"; echo "{jobs}"; exit 0 ;;
  status) echo "campaign status $2"; exit 0 ;;
  *) echo "unknown verb $1" >&2; exit 2 ;;
esac
"""


def wire_missing(root: Path, tmp_path: Path):
    """Point every `local_path` at a directory that is not there — the web and
    mobile surface, where a science root is a laptop path and nothing else."""
    text = (root / "projects.yaml").read_text(encoding="utf-8")
    for key in re.findall(r"^([a-z][a-z0-9_]*):$", text, re.M):
        text = text.replace(f"local_path: /tmp/{key}\n",
                            f"local_path: {tmp_path / 'not-here' / key}\n")
    (root / "projects.yaml").write_text(text, encoding="utf-8")


def wire_cli(root: Path, tmp_path: Path, fail=(), jobs="3002_[0-3]   ral   RUNNING"):
    """Point every `local_path` of the copied fixture at a directory holding a
    fake `hpc/sync` that echoes — so `--apply` pulls something that exists
    and reaches nothing."""
    text = (root / "projects.yaml").read_text(encoding="utf-8")
    for key in re.findall(r"^([a-z][a-z0-9_]*):$", text, re.M):
        local = tmp_path / "science" / key
        (local / "hpc").mkdir(parents=True, exist_ok=True)
        cli = local / "hpc" / "sync"
        cli.write_text(FAKE_CLI.format(key=key, pull_rc=3 if key in fail else 0,
                                       jobs=jobs), encoding="utf-8")
        cli.chmod(cli.stat().st_mode | stat.S_IXUSR)
        text = text.replace(f"local_path: /tmp/{key}\n", f"local_path: {local}\n")
    (root / "projects.yaml").write_text(text, encoding="utf-8")
    return tmp_path / "science"


# --- the census ------------------------------------------------------------
def test_the_census_counts_runs_by_state_and_projects_by_status(skeleton):
    c = _cortex.census(skeleton)
    assert c["counts"] == {"running": 1, "open": 1, "active": 2,
                           "dormant": 1, "retired": 1}
    assert [d["key"] for d in c["ledgers"]] == ["example", "single", "wound_down"]
    assert c["checkin"] == "2026-09-02T09:00Z"
    assert c["problems"] == []


def test_a_ledger_dict_carries_the_card_facts(skeleton):
    c = _cortex.census(skeleton)
    ex = _cortex.ledger_of(c, "example")
    assert ex["status"] == "active" and ex["partition"] == "both"
    assert ex["issue"] == "example#7"
    # the owner is the Cortex script's default, not a fact this test states
    assert ex["issue_url"].startswith("https://github.com/")
    assert ex["issue_url"].endswith("/example/issues/7")
    assert ex["rel"] == "projects/example.md"
    assert ex["local_path"] == "/tmp/example" and ex["ral_root"] == "/mnt/ral/example"
    assert [(r["ident"], r["state"]) for r in ex["runs"]] == \
        [("3002_[0-3]", "running"), ("3003", "open")]
    # a continuation line joins the run's text
    assert ex["runs"][1]["what"].endswith("chained after 3002 with afterok")
    assert ex["n_log"] == 7 and ex["updated"] == "2026-09-02"
    assert ex["log"][0] == {"date": "2026-09-02", "kind": "run",
                            "text": "3003 submitted: joint fit on the same four seeds"}
    assert _cortex.ledger_of(c, "single")["issue_url"] == ""
    assert _cortex.no_ledger_rows(c)[0][0] == "sleeping"


def test_census_json_is_the_same_dict(skeleton):
    r = _run(["census", "--json", "--cortex", str(skeleton)])
    assert r.returncode == 0, r.stderr
    c = json.loads(r.stdout)
    assert c["counts"] == {"running": 1, "open": 1, "active": 2,
                           "dormant": 1, "retired": 1}
    assert {d["key"] for d in c["ledgers"]} == {"example", "single", "wound_down"}


def test_census_text_names_every_ledger_and_the_stamp(skeleton):
    r = _run(["census", "--cortex", str(skeleton)])
    assert r.returncode == 0
    assert "1 running · 1 open" in r.stdout
    assert "Last check-in:   2026-09-02T09:00Z" in r.stdout
    assert "wound_down" in r.stdout and "retired" in r.stdout


# --- dashboard.md ----------------------------------------------------------
BOARD_ROW = re.compile(r"^\|\s*\[([^\]]+)\]\([^)]*\)[^|]*\|\s*(\d+)\s*\|", re.M)


def test_the_counts_table_counts_runs_and_every_status_section(skeleton):
    """Running · Open · Active · Dormant · Retired, each row linking to its
    section."""
    page = _cortex.render_dashboard(_cortex.census(skeleton))
    assert "| Where | Count |\n|-------|------:|\n" in page
    assert dict((k, int(n)) for k, n in BOARD_ROW.findall(page)) == \
        {"Running": 1, "Open": 1, "Active": 2, "Dormant": 1, "Retired": 1}
    for label in ("Active", "Dormant", "Retired"):
        assert f"| [{label}](#{label.lower()}) |" in page
    assert page.startswith("# PyAutoCortex Dashboard\n\n<!-- generated by ")
    assert "> **Last updated " in page


def _md_rows(block: str) -> list[str]:
    return [ln for ln in block.splitlines() if ln.startswith("| ") and
            not ln.startswith("| Project")]


def test_the_summary_splits_active_dormant_and_retired_tables(skeleton):
    page = _cortex.render_dashboard(_cortex.census(skeleton))
    summary = page.split("## Summary")[1].split("## Projects")[0]
    assert (summary.index("### Active") < summary.index("### Dormant")
            < summary.index("### Retired"))
    assert "### Planned" not in summary  # only when a project is planned
    active = summary.split("### Active")[1].split("### Dormant")[0]
    dormant = summary.split("### Dormant")[1].split("### Retired")[0]
    retired = summary.split("### Retired")[1]
    assert "| Project | Running | Open | Last update |" in active
    assert _md_rows(active) == ["| example | 1 | 1 | 2026-09-02 |",
                                "| single | 0 | 0 | 2026-09-01 |"]
    # a dormant row without a ledger is still listed
    assert "| Project | Running | Open | Last update |" in dormant
    assert _md_rows(dormant) == ["| sleeping | 0 | 0 | - |"]
    assert "| Project | Note | Last update |" in retired
    assert _md_rows(retired) == ["| wound_down | retired 2026-09-01: done | 2026-09-01 |"]


def test_an_empty_section_says_so_and_planned_gets_its_own_table(tmp_skeleton):
    yaml = tmp_skeleton / "projects.yaml"
    yaml.write_text(yaml.read_text(encoding="utf-8")
                    .replace("status: dormant", "status: planned"), encoding="utf-8")
    c = _cortex.census(tmp_skeleton)
    page = _cortex.render_dashboard(c)
    summary = page.split("## Summary")[1].split("## Projects")[0]
    assert (summary.index("### Active") < summary.index("### Planned")
            < summary.index("### Dormant"))
    assert _md_rows(summary.split("### Planned")[1].split("### Dormant")[0]) == \
        ["| sleeping | 0 | 0 | - |"]
    assert _md_rows(summary.split("### Dormant")[1].split("### Retired")[0]) == \
        ["| _(no dormant project)_ | | | |"]
    projects = page.split("## Projects")[1]
    assert "### Dormant\n\n_(no dormant project with a ledger)_" in projects
    html = _cortex.render_dashboard_html(c)
    assert '<h4 class="status-section" id="planned">Planned</h4>' in html
    assert "(no dormant project)" in html


def test_one_resume_chip_per_active_project_and_no_other_chips(skeleton):
    page = _cortex.render_dashboard(_cortex.census(skeleton))
    chips = re.findall(r"<summary>📋 ([^<]+)</summary>", page)
    assert chips == ["check in since last time"]
    assert page.count('<summary title="Copy resume prompt for ') == 2
    # the paste, verbatim
    assert ("Use the cortex skill. — resume example: read PyAutoCortex projects/example.md "
            "(Now, Runs, Log) and then /tmp/example/wiki/project/state.md and "
            "the assistant example_assistant's AGENTS.md; tell me where I left "
            "off and what I said I would do next. Submit nothing and log "
            "nothing until I say.") in page
    # `assistant: none` names no assistant
    assert ("and then /tmp/single/NOTES.md; tell me where I left off" in page)
    # The ongoing check-in retains the laptop/access split and human science gate.
    assert "On the laptop, use the Cortex pull procedure" in page
    assert "Where that access is unavailable" in page
    assert "Follow the Cortex check-in procedure to refresh the board" in page
    assert "Last check-in: 2026-09-02T09:00Z." in page
    assert "Do not offer scientific interpretations, explanations or hypotheses unless I explicitly ask." in page
    assert "Record scientific conclusions only when I tell you what to preserve." in page
    assert "### Last check-in: 2026-09-02T09:00Z" in page
    assert "retire" not in page.lower().replace("retired", "")


def _md_card(page: str, key: str) -> str:
    """One project's disclosure in dashboard.md, opening tag to its close."""
    start = page.index(f'<details id="project-{key}">')
    loc = page.index("[full log]", start)
    close = "</details>\n\n</details>"
    return page[start:page.index(close, loc) + len(close)]


def test_a_project_is_a_collapsed_disclosure_with_a_compact_overview(skeleton):
    page = _cortex.render_dashboard(_cortex.census(skeleton))
    card = _md_card(page, "example")
    head = card.splitlines()[0]
    assert head == ('<details id="project-example"><summary><b>example</b> — Does the '
                    "example pipeline recover the truth on the fixture lens · 1 running "
                    "· 1 open · updated 2026-09-02</summary>")
    assert "<details open" not in page  # every project starts collapsed
    single = _md_card(page, "single").splitlines()[0]
    assert single.endswith("· no runs recorded · updated 2026-09-01</summary>")


def test_an_expanded_card_shows_position_runs_table_history_and_locations(skeleton):
    page = _cortex.render_dashboard(_cortex.census(skeleton))
    card = _md_card(page, "example")
    assert (f"active · both · [example#7](https://github.com/{_owner()}/example/"
            "issues/7)") in card
    assert "**Current position**\n\nWave 2 is on the cluster" in card
    assert "**Runs** (2)\n\n| Job | State | Partition | Date | Description |\n|---|---|---|---|---|\n" in card
    assert "| `3002_[0-3]` | running | ral | 09-01 | wave 2, four seeds on the corrected settings |" in card
    assert ("| `3003` | open | gpu | 09-02 | joint fit on the same four seeds "
            "chained after 3002 with afterok |") in card
    assert (card.index("**Registered:**") < card.index("**Local:**")
            < card.index("**RAL:**") < card.index("**Current position**")
            < card.index('title="Copy resume prompt for example"') < card.index("**Runs**")
            < card.index("<summary>Recent log — 5 of 7 entries</summary>"))
    assert "<summary>Locations</summary>" not in card
    last = card.split("Recent log — 5 of 7 entries")[1].split("[full log]")[0]
    assert len([ln for ln in last.splitlines() if ln.startswith("- ")]) == 5
    assert "- 2026-09-01 — *lesson* — the adapt image" in last
    assert "3001_[0-3] submitted" not in last  # the sixth entry
    assert "[full log](projects/example.md)" in card
    assert "**Local:** `` /tmp/example ``" in card and "**RAL:** `` /mnt/ral/example ``" in card
    single = _md_card(page, "single")
    assert "no issue yet" in single and "**Runs** (0)\n\n_nothing on the cluster_" in single
    assert "<summary>Recent log — 1 of 1 entry</summary>" in single


def test_an_empty_ledger_renders_every_fold_without_inventing_content(tmp_skeleton):
    led = tmp_skeleton / "projects" / "single.md"
    led.write_text(led.read_text(encoding="utf-8").replace(
        "- 2026-09-01 — note — ledger opened\n", ""), encoding="utf-8")
    c = _cortex.census(tmp_skeleton)
    page = _cortex.render_dashboard(c)
    card = _md_card(page, "single")
    assert "· no runs recorded · updated -</summary>" in card
    assert "<summary>Recent log — empty</summary>\n\n- _empty_" in card
    html = _cortex.render_dashboard_html(c)
    body = html.split('id="project-single"')[1].split('id="project-')[0]
    assert "no runs recorded · updated -" in body
    assert '<p class="muted">nothing on the cluster</p>' in body
    assert "Recent log — empty" in body and '<p class="muted">empty</p>' in body


def test_long_run_and_log_text_is_shortened_with_the_full_text_one_step_away(tmp_skeleton):
    led = tmp_skeleton / "projects" / "example.md"
    text = led.read_text(encoding="utf-8")
    long_what = "w" * 300
    long_note = "n" * 400
    text = text.replace("- 3003 — open — gpu — 2026-09-02 — joint fit on the same four seeds",
                        f"- 3003 — open — gpu — 2026-09-02 — {long_what}")
    text = text.replace("- 2026-09-02 — run — 3003 submitted: joint fit on the same four seeds",
                        f"- 2026-09-02 — note — {long_note}")
    led.write_text(text, encoding="utf-8")
    c = _cortex.census(tmp_skeleton)
    page = _cortex.render_dashboard(c)
    run = re.search(r"^\| `3003` \| open \| gpu \| 09-02 \| (w+…) \|$", page, re.M)
    assert run and len(run.group(1)) == _cortex.RUN_CLIP
    full = page.split("<summary>Full descriptions (1 shortened above)</summary>")[1]
    assert f"- `3003` — {long_what} chained after 3002 with afterok" in full.split("</details>")[0]
    assert f"- 2026-09-02 — *note* — {long_note}" in page  # the folded history is whole
    led.write_text(led.read_text(encoding="utf-8").replace(long_note, "a </details> b"),
                   encoding="utf-8")
    assert "a &lt;/details> b" in _cortex.render_dashboard(_cortex.census(tmp_skeleton))
    html = _cortex.render_dashboard_html(c)
    cell = re.search(r'<td class="what"><details class="full"><summary>'
                     r'<span class="clip">(w+…)</span><span class="less">show less</span>'
                     r"</summary><p>(w+[^<]*)</p></details></td>", html)
    assert cell and len(cell.group(1)) == _cortex.RUN_CLIP
    assert cell.group(2) == f"{long_what} chained after 3002 with afterok"
    assert f'<span class="clip">{"n" * (_cortex.LOG_CLIP - 1)}…</span>' in html
    assert f"<p>{long_note}</p>" in html
    # a short description is plain text, not a disclosure
    assert ('<td class="what">wave 2, four seeds on the corrected settings</td>') in html


def test_retired_projects_are_visible_and_dormant_rows_without_a_ledger_table(skeleton):
    page = _cortex.render_dashboard(_cortex.census(skeleton))
    assert 'id="project-wound_down"' not in page  # compact, not a full card
    assert "retired</summary>" not in page  # no longer folded away
    projects = page.split("## Projects")[1]
    assert (projects.index("### Active") < projects.index("### Dormant")
            < projects.index("### Retired") < projects.index("#### No ledger"))
    retired = projects.split("### Retired")[1].split("#### No ledger")[0]
    assert ("- [wound_down](projects/wound_down.md) — A project that finished and was "
            "retired — retired 2026-09-01: done — updated 2026-09-01") in retired
    table = page.split("#### No ledger")[1]
    assert "| Project | Status | Note |" in table
    assert "| sleeping | dormant | no ledger yet |" in table
    assert 'id="project-sleeping"' not in page


def test_active_cards_lead_and_a_broken_tree_is_said_out_loud(tmp_skeleton):
    """The card order is projects.yaml order, active first; a tree that does
    not check says so on the page rather than rendering as if it did."""
    page = _cortex.render_dashboard(_cortex.census(tmp_skeleton))
    projects = page.split("## Projects")[1]
    assert (projects.index("### Active") < projects.index('id="project-example"')
            < projects.index('id="project-single"') < projects.index("### Dormant")
            < projects.index("[wound_down]"))
    led = tmp_skeleton / "projects" / "single.md"
    led.write_text(led.read_text(encoding="utf-8").replace("## Now\n\nNothing", "## Now\n\n\nNothing").replace(
        "Nothing submitted yet; the first run goes out once the dataset is on RAL.", ""),
        encoding="utf-8")
    c = _cortex.census(tmp_skeleton)
    assert any("`## Now` is empty" in p for p in c["problems"])
    assert "⚠️ **The tree does not check**" in _cortex.render_dashboard(c)


def _with_more_runs(root):
    """Two more runs on 3003's date, recorded after it: 999 (numerically
    older, string-wise newer) and 3010 (newer)."""
    led = root / "projects" / "example.md"
    led.write_text(led.read_text(encoding="utf-8").replace(
        "  chained after 3002 with afterok\n",
        "  chained after 3002 with afterok\n"
        "- 999 — open — gpu — 2026-09-02 — an older job id on the same day\n"
        "- 3010 — open — gpu — 2026-09-02 — the newest job\n"), encoding="utf-8")
    return _cortex.census(root)


def test_runs_read_newest_first_by_date_then_job_id(tmp_skeleton):
    c = _with_more_runs(tmp_skeleton)
    want = ["3010", "3003", "999", "3002_[0-3]"]
    assert [r["ident"] for r in _cortex.runs_newest_first(
        _cortex.ledger_of(c, "example"))] == want
    card = _md_card(_cortex.render_dashboard(c), "example")
    assert re.findall(r"^\| `([^`]+)` \|", card, re.M) == want
    html = _cortex.render_dashboard_html(c)
    body = html.split('id="project-example"')[1].split('id="project-single"')[0]
    assert re.findall(r'<td class="job"><code>([^<]+)</code>', body) == want


def test_the_runs_date_cell_drops_the_year_and_nothing_else_does(tmp_skeleton):
    c = _with_more_runs(tmp_skeleton)
    page = _cortex.render_dashboard(c)
    card = _md_card(page, "example")
    dates = re.findall(r"^\| `[^`]+` \| \w+ \| \w+ \| ([^|]+) \|", card, re.M)
    assert dates == ["09-02", "09-02", "09-02", "09-01"]
    # the log and the last-update column keep the full date
    assert "- 2026-09-02 — *run* — 3003 submitted" in card
    assert "| example | 3 | 3 | 2026-09-02 |" not in page  # 1 running, 3 open
    assert "| example | 1 | 3 | 2026-09-02 |" in page
    html = _cortex.render_dashboard_html(c)
    assert '<td class="date" title="2026-09-02">09-02</td>' in html
    assert "<li>2026-09-02 — <i>run</i> — 3003 submitted" in html


# --- dashboard.html --------------------------------------------------------
def test_the_html_twin_wears_the_theme_with_real_copy_buttons(skeleton):
    c = _cortex.census(skeleton)
    html = _cortex.render_dashboard_html(c)
    from copy_contract import assert_portable_copy_payloads
    assert_portable_copy_payloads(html)
    assert html.startswith("<!doctype html>")
    assert "<!-- generated by `pyauto-brain cortex dashboard --apply` on " in html
    assert _cortex._theme_css("cortex") in html
    assert html.index('class="hero"') < html.index('class="orchestration-panel"') < html.index('class="board-nav"')
    nav = re.search(r'<nav class="board-nav".*?</nav>', html, re.S).group()
    for target in re.findall(r'href="#([^"]+)"', nav):
        assert f'id="{target}"' in html
    assert html.count('<button class="copy resume"') == 2
    assert html.count('<button type="button" class="orchestration-copy"') == 1
    assert 'data-cmd="Use the cortex skill. — resume example:' in html
    assert 'data-orchestration-prompt readonly' in html
    assert "On the laptop, use the Cortex pull procedure" in html
    assert "Follow the Cortex check-in procedure to refresh the board" in html
    assert "Submit compute only when I explicitly ask" in html
    assert 'id="checkin-box"' not in html
    assert 'stale, paste the check-in' not in html
    assert 'Copy check-in prompt' in html
    assert 'data-freshness-stamp' in html
    assert 'GitHub Page</a>' not in html
    assert "<span class=\"board-nav-count\">1</span><span class=\"board-nav-label\">Running</span>" in html
    assert "<span class=\"board-nav-count\">1</span><span class=\"board-nav-label\">Open</span>" in html
    for count, label in ((2, "Active"), (1, "Dormant"), (1, "Retired")):
        assert (f'<span class="board-nav-count">{count}</span>'
                f'<span class="board-nav-label">{label}</span>') in html
    assert "table.map{width:100%" in html
    assert ("<tr><th>Project</th><th>Running</th><th>Open</th>"
            "<th>Last update</th></tr>") in html
    assert html.count('<details class="project" id="project-') == 2
    assert '<details class="project" id="project-example" open' not in html
    assert "retired</summary>" not in html
    for section in ("active", "dormant", "retired"):
        assert f'<h4 class="status-section" id="{section}">{section.title()}</h4>' in html
    projects = html.split('<a id="projects"></a>')[1]
    assert (projects.index('id="active"') < projects.index('id="project-example"')
            < projects.index('id="dormant"') < projects.index('id="retired"')
            < projects.index("<h4>No ledger</h4>"))
    retired = projects.split('id="retired"')[1].split("<h4>No ledger</h4>")[0]
    assert ('<ul class="retired"><li><a href="projects/wound_down.md"><b>wound_down</b></a>'
            " — A project that finished and was retired — retired 2026-09-01: done") \
        in retired.replace("\n", "")
    summary = html.split("<h3>Summary</h3>")[1].split('<a id="projects">')[0]
    assert (summary.index("<h4>Active</h4>") < summary.index("<h4>Dormant</h4>")
            < summary.index("<h4>Retired</h4>"))
    assert "<tr><td><b>sleeping</b></td><td>0</td><td>0</td><td>-</td></tr>" in summary
    assert ("<tr><th>Project</th><th>Note</th><th>Last update</th></tr>\n"
            "<tr><td><b>wound_down</b></td><td>retired 2026-09-01: done</td>"
            "<td>2026-09-01</td></tr>") in summary
    assert "<h4>No ledger</h4>" in html
    assert '<dt>Local:</dt><dd>/tmp/example</dd>' in html


def test_the_html_escapes_the_ledgers_text(tmp_skeleton):
    led = tmp_skeleton / "projects" / "single.md"
    led.write_text(led.read_text(encoding="utf-8").replace(
        "- 2026-09-01 — note — ledger opened",
        "- 2026-09-01 — note — a <script>alert(1)</script> & co"), encoding="utf-8")
    html = _cortex.render_dashboard_html(_cortex.census(tmp_skeleton))
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt; &amp; co" in html


def test_the_html_card_is_a_keyboard_disclosure_with_an_aligned_runs_table(skeleton):
    html = _cortex.render_dashboard_html(_cortex.census(skeleton))
    card = html.split('<details class="project" id="project-example">')[1]
    card = card.split('<details class="project" id="project-single">')[0]
    assert card.startswith('\n<summary><h3>example</h3><span class="purpose">Does the example '
                           'pipeline recover the truth on the fixture lens</span>'
                           '<span class="meta">1 running · 1 open · updated 2026-09-02</span></summary>')
    assert ('<table class="runs" aria-label="Runs recorded for example">'
            '\n<thead><tr><th scope="col">Job</th><th scope="col">State</th>'
            '<th scope="col">Partition</th><th scope="col">Date</th>'
            '<th scope="col">Description</th></tr></thead>') in card
    assert ('<tr><td class="job"><code>3002_[0-3]</code></td><td class="state" data-label="State">'
            '<span class="pill y">running</span></td><td class="part" data-label="Partition">ral</td>'
            '<td class="date" title="2026-09-01">09-01</td>') in card
    assert '<span class="pill n">open</span>' in card
    # the resume chip stays on the card, before the runs; history and paths fold
    assert card.index('data-cmd="Use the cortex skill. — resume example:') < card.index("<h4>Runs (2)</h4>")
    assert '<details class="sub"><summary>Recent log — 5 of 7 entries</summary>' in card
    assert '<summary>Locations</summary>' not in card
    assert '<dt>RAL:</dt><dd>/mnt/ral/example</dd>' in card
    assert card.index('<dl class="where">') < card.index('<h4>Current position</h4>')
    # keyboard focus is visible; the table stacks under the shared phone breakpoint
    assert "details.project>summary:focus-visible" in html
    assert "@media(max-width:34rem){table.runs,table.runs tbody{display:block}" in html
    # an anchor to a project opens it (the shared section script walks DETAILS)
    assert "p.tagName==='DETAILS'" in html


def test_the_card_overview_and_runs_table_escape_ledger_text(tmp_skeleton):
    led = tmp_skeleton / "projects" / "example.md"
    led.write_text(led.read_text(encoding="utf-8")
                   .replace("Does the example pipeline", "Does <b>x</b> & the example pipeline")
                   .replace("wave 2, four seeds on", "wave <img src=x> | 2 on"),
                   encoding="utf-8")
    c = _cortex.census(tmp_skeleton)
    html = _cortex.render_dashboard_html(c)
    assert "<b>x</b>" not in html and "<img src=x>" not in html
    assert '<span class="purpose">Does &lt;b&gt;x&lt;/b&gt; &amp; the example' in html
    assert "wave &lt;img src=x&gt; | 2 on" in html
    page = _cortex.render_dashboard(c)
    assert "<summary><b>example</b> — Does &lt;b&gt;x&lt;/b&gt; &amp; the example" in page
    # a pipe cannot split the markdown row; a tag cannot open or close a fold
    assert "wave &lt;img src=x> \\| 2 on" in page
    assert " \\| 2 on the corrected settings |" in page


# --- --check / --apply -----------------------------------------------------
def test_apply_then_check_is_clean_and_a_ledger_edit_is_drift(tmp_skeleton):
    assert _run(["dashboard", "--cortex", str(tmp_skeleton), "--apply"]).returncode == 0
    assert (tmp_skeleton / "dashboard.md").is_file()
    assert (tmp_skeleton / "dashboard.html").is_file()
    r = _run(["dashboard", "--cortex", str(tmp_skeleton), "--check"])
    assert r.returncode == 0, r.stderr
    led = tmp_skeleton / "projects" / "single.md"
    led.write_text(led.read_text(encoding="utf-8").replace(
        "Nothing submitted yet;", "The dataset landed;"), encoding="utf-8")
    r = _run(["dashboard", "--cortex", str(tmp_skeleton), "--check"])
    assert r.returncode == 1 and "stale" in r.stderr


def wire_science(root, science):
    """Point every non-retired `local_path` at `<science>/active/<key>` and the
    retired one at `<science>/complete/<key>` — the laptop layout the Science
    root is derived from."""
    text = (root / "projects.yaml").read_text(encoding="utf-8")
    for key in re.findall(r"^([a-z][a-z0-9_]*):$", text, re.M):
        category = "complete" if key == "wound_down" else "active"
        text = text.replace(f"local_path: /tmp/{key}\n",
                            f"local_path: {science / category / key}\n")
    (root / "projects.yaml").write_text(text, encoding="utf-8")


def test_apply_mirrors_the_markdown_board_into_the_science_root(tmp_skeleton, tmp_path):
    science = tmp_path / "Science"
    science.mkdir()
    wire_science(tmp_skeleton, science)
    r = _run(["dashboard", "--cortex", str(tmp_skeleton), "--apply"])
    assert r.returncode == 0, r.stderr
    mirror = science / "STATE.md"
    assert mirror.is_file() and str(mirror) in r.stdout.splitlines()[0]
    text = mirror.read_text(encoding="utf-8")
    assert text.startswith("# Science projects\n")
    assert "Do not edit — changes go through `cortex.py`." in text
    # its own status tables, not a copy of the board
    assert text == _cortex.render_science_state(_cortex.census(tmp_skeleton))
    assert "| example | `active/example` |" in text
    # --check is about the Cortex's own pages; the mirror is not one of them
    mirror.write_text("hand edit", encoding="utf-8")
    r = _run(["dashboard", "--cortex", str(tmp_skeleton), "--check"])
    assert r.returncode == 0 and "STATE.md" not in r.stdout + r.stderr
    # the check-in render writes it too
    mirror.unlink()
    r = _run(["checkin", "--apply", "--no-push", "--cortex", str(tmp_skeleton)])
    assert r.returncode == 0, r.stderr + r.stdout
    assert mirror.is_file() and f"Wrote: {mirror}" in r.stdout


def test_the_mirror_is_skipped_silently_off_the_laptop(tmp_skeleton, tmp_path):
    wire_science(tmp_skeleton, tmp_path / "Science")  # the root is not here
    r = _run(["dashboard", "--cortex", str(tmp_skeleton), "--apply"])
    assert r.returncode == 0 and r.stderr == ""
    assert "STATE.md" not in r.stdout
    assert not (tmp_path / "Science").exists()



def test_rows_in_no_science_category_derive_no_root_and_no_mirror(skeleton):
    """The fixture's own `/tmp/<key>` rows sit in no category at all."""
    c = _cortex.census(skeleton)
    assert _cortex.science_root_from(c["projects"]) is None
    assert _cortex.write_science_mirror(c) is None


def test_a_failed_mirror_write_is_one_line_and_never_fails_the_render(
        tmp_skeleton, tmp_path):
    science = tmp_path / "Science"
    (science / "STATE.md").mkdir(parents=True)  # a directory: the write fails
    wire_science(tmp_skeleton, science)
    r = _run(["dashboard", "--cortex", str(tmp_skeleton), "--apply"])
    assert r.returncode == 0
    assert len(r.stderr.strip().splitlines()) == 1
    assert "could not write the Science mirror" in r.stderr
    assert "STATE.md" not in r.stdout


# --- STATE.md: the status tables ------------------------------------------
def _state_census(projects, ledgers=(), checkin="2026-09-02T09:00Z", home=""):
    def led(key, now="Doing the thing.", runs=(), updated="2026-09-01"):
        return {"key": key, "now": now, "updated": updated,
                "runs": [{"state": s} for s in runs],
                "status": projects[key]["status"]}
    return {"home": home, "generated": "2026-09-03", "checkin": checkin,
            "projects": projects,
            "ledgers": [led(**kw) for kw in ledgers]}


def _sections(text):
    return re.findall(r"^### (\w+) \((\d+)\)$", text, re.M)


def test_state_md_is_tables_in_status_order_with_counts(skeleton):
    text = _cortex.render_science_state(_cortex.census(skeleton))
    assert _sections(text) == [("Active", "2"), ("Dormant", "1"), ("Retired", "1")]
    assert text.startswith("# Science projects\n\nGenerated from the PyAutoCortex "
                           "board on ")
    assert "· last check-in 2026-09-02T09:00Z. Do not edit" in text
    # tables only: no check-in prompt, no folds, no cards, no logs
    assert "<details>" not in text and "📋" not in text
    assert _cortex.CHECKIN_LABEL not in text and "Recent log" not in text
    assert [line for line in text.splitlines()[4:]
            if line and not line.startswith(("## ", "### ", "|"))
            and " running · " not in line] == []
    assert "| Project | Where | Now | Runs | Last update |" in text
    assert "| Project | Where | Note | Last update |" in text
    # a run count where there are runs, `-` where there are none
    assert re.search(r"^\| example \|.*\| 1 running · 1 open \| \S+ \|$", text, re.M)
    assert re.search(r"^\| single \|.*\| - \| \S+ \|$", text, re.M)
    # a row with no ledger still shows
    assert re.search(r"^\| sleeping \|.*\| - \| - \|$", text, re.M)


def test_state_md_shows_planned_only_when_present_and_a_placeholder_when_empty():
    projects = {"a": {"status": "active", "local_path": "/x/a"},
                "r": {"status": "retired", "local_path": "/x/r", "note": "done"}}
    text = _cortex.render_science_state(_state_census(projects, [{"key": "a"}]))
    assert _sections(text) == [("Active", "1"), ("Dormant", "0"), ("Retired", "1")]
    assert "| _none_ | | | | |" in text
    projects["p"] = {"status": "planned", "local_path": "/x/p", "note": "Soon."}
    text = _cortex.render_science_state(_state_census(projects, [{"key": "a"}]))
    assert _sections(text) == [("Active", "1"), ("Dormant", "0"),
                               ("Planned", "1"), ("Retired", "1")]
    assert "| p | `/x/p` | Soon. | - | - |" in text


def test_state_md_links_the_pages_board_and_says_never_checked_in():
    projects = {"a": {"status": "active", "local_path": "/x/a"}}
    text = _cortex.render_science_state(_state_census(
        projects, [{"key": "a"}], checkin="",
        home="https://github.com/SomeOrg/PyAutoCortex"))
    assert ("Generated from the [PyAutoCortex board]"
            "(https://someorg.github.io/PyAutoCortex/) on 2026-09-03 · "
            f"{_cortex.CHECKIN_NEVER}. Do not edit") in text


@pytest.mark.parametrize("text, want", [
    ("Fit gives 1.999 / 0.089 here. Then more.", "Fit gives 1.999 / 0.089 here."),
    ("Fixed by SomeLib#1632/#1634 in v2.1. Next", "Fixed by SomeLib#1632/#1634 in v2.1."),
    ("See #123, then #124.", "See #123, then #124."),
    ("It works, e.g. on N=5. Next", "It works, e.g. on N=5."),
    ("Done!  And  more", "Done!"),
    ("no  sentence\n end at all", "no sentence end at all"),
    ("", ""),
])
def test_state_md_cuts_at_the_first_sentence_end(text, want):
    assert _cortex.first_sentence(text) == want


def test_state_md_caps_a_cell_at_120_characters():
    long = "word " * 60
    got = _cortex.first_sentence(long)
    assert len(got) == 120 and got.endswith("…")
    assert _cortex.first_sentence("a" * 120) == "a" * 120
    assert len(_cortex.first_sentence("b" * 130 + ". Two.")) == 120


def test_state_md_note_drops_the_history():
    note = ("retired 2026-11-13: Complete, on the human's decision; "
            "previously: dormant 2026-10-29: waiting. More.")
    assert _cortex.state_note(note) == ("retired 2026-11-13: Complete, on the "
                                        "human's decision")
    assert _cortex.state_note("retired 2026-10-14: moved. Then x.") == \
        "retired 2026-10-14: moved."


def test_state_md_where_paths(tmp_path, monkeypatch):
    science = "/w/Science"
    assert _cortex.state_where("/w/Science/active/p", science) == "active/p"
    assert _cortex.state_where("/w/Science/development/q/", science) == "development/q"
    code = tmp_path / "ws"
    monkeypatch.setenv("PYAUTO_ROOT", str(code))
    assert _cortex.state_where(f"{code}/lib/toy_bench",
                               science) == "Code/lib/toy_bench"
    # from a task worktree, the canonical root beside `<root>-wt` counts too
    monkeypatch.setenv("PYAUTO_ROOT", str(tmp_path / "ws-wt" / "task"))
    assert _cortex.state_where(f"{code}/lens/x", science) == "Code/lens/x"
    assert _cortex.state_where("/old/Science/active/s", science) == "/old/Science/active/s"
    assert _cortex.state_where("/w/ScienceX/active/s", science) == "/w/ScienceX/active/s"
    assert _cortex.state_where("/w/Science/active/p", None) == "/w/Science/active/p"
    assert _cortex.state_where("", science) == "-"


def test_state_md_escapes_pipes_in_cells():
    projects = {"a": {"status": "active", "local_path": "/x/a"}}
    text = _cortex.render_science_state(_state_census(
        projects, [{"key": "a", "now": "x | y."}]))
    assert "| x \\| y. |" in text


def test_a_date_only_rerender_is_not_drift(skeleton):
    c = _cortex.census(skeleton)
    today = dict(c, generated="2026-01-01")
    later = dict(c, generated="2027-12-31")
    for name in ("dashboard.md", "dashboard.html"):
        a = _cortex.render_pages(today)[name]
        b = _cortex.render_pages(later)[name]
        assert a != b
        assert _cortex.dashboard_body(a) == _cortex.dashboard_body(b)


def test_successful_census_refresh_is_precise_and_not_content_drift(skeleton):
    c = _cortex.census(skeleton)
    assert re.fullmatch(r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ', c['refreshed_at'])
    c.update(home='https://github.com/Example/Cortex', problems=[])
    first = _cortex.render_dashboard_html(c)
    later = _cortex.render_dashboard_html(dict(c, refreshed_at='2027-12-31T10:00:00Z'))
    assert f'data-refreshed-at="{c["refreshed_at"]}"' in first
    assert '/actions/workflows/dashboard_refresh.yml' in first
    assert _cortex.dashboard_body(first) == _cortex.dashboard_body(later)
    failed = _cortex.render_dashboard_html(dict(c, problems=['unreadable ledger']))
    assert 'data-refreshed-at=' not in failed
    assert 'Last updated unavailable' in failed


def test_check_exit_codes_are_the_refresh_workflow_contract(tmp_path):
    assert _run(["dashboard", "--check", "--cortex", str(tmp_path / "nowhere")]).returncode == 2
    (tmp_path / "bare").mkdir()
    r = _run(["dashboard", "--check", "--cortex", str(tmp_path / "bare")])
    assert r.returncode in (1, 2, 3)


# --- the cockpit feed (state.json, board/_state.py v1; PyAutoBrain#418) ---
sys.path.insert(0, str(BRAIN_HOME / "board"))
import copy  # noqa: E402

import _state  # noqa: E402

import datetime as _dt  # noqa: E402

#: an hour after the skeleton's `checkin.yaml` stamp — inside the window
FRESH = _dt.datetime(2026, 9, 2, 10, 0, tzinfo=_dt.timezone.utc)
STALE = _dt.datetime(2026, 9, 10, 10, 0, tzinfo=_dt.timezone.utc)


def _feed(c, monkeypatch, now=FRESH):
    monkeypatch.setattr(_cortex, "_now", lambda: now)
    state = json.loads(_cortex.render_state(c))
    assert _state.validate_state(state) == []
    return state


def test_a_running_run_is_an_info_item_with_its_resume_payload(skeleton, monkeypatch):
    c = _cortex.census(skeleton)
    state = _feed(c, monkeypatch)
    assert (state["organ"], state["repo"]) == ("cortex", "PyAutoCortex")
    assert state["status"] == "yellow"
    assert state["headline"] == "YELLOW — 2 active · 1 running"
    assert state["updated"] == "2026-09-02T10:00:00Z"
    [item] = state["items"]
    assert item["severity"] == "info"
    assert item["text"] == "example: 3002_[0-3] running (ral)"
    assert item["prompt"] == _cortex.resume_payload("example", c["projects"]["example"])
    assert item["url"] == _cortex.ledger_of(c, "example")["issue_url"]


def test_a_stale_checkin_is_a_yellow_item_carrying_the_checkin_payload(skeleton, monkeypatch):
    assert _cortex.checkin_stale("2026-09-02T09:00Z", FRESH) is False
    assert _cortex.checkin_stale("2026-09-02T09:00Z", STALE) is True
    assert _cortex.checkin_stale("", FRESH) is True
    c = _cortex.census(skeleton)
    state = _feed(c, monkeypatch, STALE)
    first = state["items"][0]
    assert first["severity"] == "yellow" and "check-in stale" in first["text"]
    assert first["prompt"] == _cortex.checkin_payload(c)


def test_nothing_running_and_a_fresh_checkin_is_green(skeleton, monkeypatch):
    c = copy.deepcopy(_cortex.census(skeleton))
    for d in c["ledgers"]:
        d["runs"] = [r for r in d["runs"] if r["state"] != "running"]
    c["counts"]["running"] = 0
    state = _feed(c, monkeypatch)
    assert state["status"] == "green"
    assert state["headline"] == "2 active · 0 running"
    assert state["items"] == []


def test_no_ledgers_is_a_grey_feed(skeleton, monkeypatch):
    c = dict(_cortex.census(skeleton), ledgers=[])
    state = _feed(c, monkeypatch)
    assert state["status"] == "grey" and state["items"] == []


def test_a_problem_is_a_red_item_linked_to_its_ledger(skeleton, monkeypatch):
    c = dict(_cortex.census(skeleton),
             problems=["projects/example.md: run 3003 listed twice",
                       "projects.yaml: ghost is missing status"])
    state = _feed(c, monkeypatch)
    assert state["status"] == "red"
    red = [i for i in state["items"] if i["severity"] == "red"]
    assert [i["text"] for i in red] == c["problems"]
    assert red[0]["url"] == _cortex.ledger_of(c, "example")["issue_url"]
    assert red[1]["url"] is None, "a projects.yaml problem names no ledger"


def test_check_is_clean_after_apply_when_only_the_render_stamp_moved(tmp_skeleton):
    assert _run(["dashboard", "--cortex", str(tmp_skeleton), "--apply"]).returncode == 0
    feed = tmp_skeleton / "state.json"
    state = json.loads(feed.read_text())
    assert _state.validate_state(state) == []
    state["updated"] = "2020-01-01T00:00:00Z"
    feed.write_text(json.dumps(state, indent=2) + "\n")
    r = _run(["dashboard", "--cortex", str(tmp_skeleton), "--check"])
    assert r.returncode == 0, r.stderr
    state["headline"] = "GREEN — invented"
    feed.write_text(json.dumps(state, indent=2) + "\n")
    r = _run(["dashboard", "--cortex", str(tmp_skeleton), "--check"])
    assert r.returncode == 1 and "state.json" in r.stderr


# --- pull: the laptop leg ---------------------------------------------------
def _tree_bytes(root: Path) -> dict:
    return {p.relative_to(root).as_posix(): p.read_bytes()
            for p in root.rglob("*") if p.is_file()}


def test_a_pull_dry_run_names_every_active_pull_and_reaches_nothing(tmp_skeleton, tmp_path):
    wire_cli(tmp_skeleton, tmp_path)
    before = _tree_bytes(tmp_skeleton)
    r = _run(["pull", "--dry-run", "--cortex", str(tmp_skeleton)])
    assert r.returncode == 0, r.stderr
    assert "dry run" in r.stdout
    assert f"$ cd {tmp_path / 'science' / 'example'} && hpc/sync pull" in r.stdout
    assert f"$ cd {tmp_path / 'science' / 'single'} && hpc/sync pull" in r.stdout
    assert f"$ cd {tmp_path / 'science' / 'example'} && hpc/sync jobs" in r.stdout
    assert "wound_down" not in r.stdout and "sleeping" not in r.stdout
    assert "pulled example" not in r.stdout  # the fake CLI never ran
    assert _tree_bytes(tmp_skeleton) == before


def test_pull_streams_each_pull_then_prints_the_jobs_output_verbatim(tmp_skeleton, tmp_path):
    wire_cli(tmp_skeleton, tmp_path)
    before = _tree_bytes(tmp_skeleton)
    r = _run(["pull", "--cortex", str(tmp_skeleton)])
    assert r.returncode == 0, r.stderr + r.stdout
    out = r.stdout
    assert "pulled example" in out and "pulled single" in out
    # streamed as it came, then again in the by-project block
    assert out.count("3002_[0-3]   ral   RUNNING") >= 2
    assert "JOBID        PARTITION  STATE" in out
    assert "example: pull ok" in out and "single: pull ok" in out
    # jobs ran for the project with runs, not for the one without
    assert "jobs: no jobs verb" in out.split("single: pull ok")[1]
    # the pull writes nothing at all: no stamp, no pages, no ledger touched
    assert _tree_bytes(tmp_skeleton) == before
    assert not (tmp_skeleton / "dashboard.md").is_file()


def test_pull_without_a_local_root_names_each_one_and_exits_2(tmp_skeleton, tmp_path):
    """The one fact the split is built on: a science root is a laptop path.
    Asked anywhere else, `pull` says so once per project — it does not fail a
    pull per project — and points at the verb that does work there."""
    wire_missing(tmp_skeleton, tmp_path)
    before = _tree_bytes(tmp_skeleton)
    r = _run(["pull", "--cortex", str(tmp_skeleton)])
    assert r.returncode == 2
    for key in ("example", "single"):
        assert f"- {key}: {tmp_path / 'not-here' / key} is not here" in r.stderr
    assert ("this is not the laptop — run `checkin` here and `pull` on the "
            "laptop") in r.stderr
    assert "wound_down" not in r.stderr  # the sweep is the check-in's sweep
    assert _tree_bytes(tmp_skeleton) == before


def test_pull_pulls_the_roots_that_are_here_and_lists_the_rest_as_skipped(
        tmp_skeleton, tmp_path):
    science = wire_cli(tmp_skeleton, tmp_path)
    shutil.rmtree(science / "single")
    r = _run(["pull", "--cortex", str(tmp_skeleton)])
    assert r.returncode == 0, r.stderr
    assert "pulled example" in r.stdout and "pulled single" not in r.stdout
    assert f"single: skipped — {science / 'single'} is not on this machine" \
        in r.stdout
    assert "this is not the laptop" in r.stdout


def test_one_failing_pull_does_not_stop_the_sweep_and_exits_1(tmp_skeleton, tmp_path):
    wire_cli(tmp_skeleton, tmp_path, fail=("example",))
    r = _run(["pull", "--cortex", str(tmp_skeleton)])
    assert r.returncode == 1
    assert "pulled single" in r.stdout
    assert "example: pull exited 3 — the rest of the sweep ran" in r.stdout
    assert "single: pull ok" in r.stdout


def test_pull_project_narrows_the_sweep(tmp_skeleton, tmp_path):
    wire_cli(tmp_skeleton, tmp_path)
    r = _run(["pull", "--project", "single", "--cortex", str(tmp_skeleton)])
    assert r.returncode == 0, r.stderr
    assert "pulled single" in r.stdout and "pulled example" not in r.stdout
    r = _run(["pull", "--project", "nope", "--cortex", str(tmp_skeleton)])
    assert "nope: no such project" in r.stdout


def wire_campaign(root: Path, science: Path, tasks) -> Path:
    """Make `example` a campaign project: `campaign_file` + `digest` in its
    row, `status` among its verbs, and a pulled digest in the shape
    `autofit.campaign.digest` writes (schema 1, `tasks.jsonl` beside it)."""
    d = science / "example" / "output" / "campaign"
    d.mkdir(parents=True, exist_ok=True)
    (d / "digest.json").write_text(json.dumps(
        {"schema": 1, "campaign": "example_campaign",
         "updated": "2026-09-03T08:00:00Z", "totals": {}, "stages": {}}))
    (d / "tasks.jsonl").write_text("".join(json.dumps(t) + "\n" for t in tasks))
    yml = root / "projects.yaml"
    yml.write_text(yml.read_text(encoding="utf-8").replace(
        "  sync_verbs: [push, pull, submit, jobs, tail]\n",
        "  sync_verbs: [push, pull, submit, jobs, tail, status]\n"
        "  campaign_file: campaign.yaml\n"
        "  digest: output/campaign/digest.json\n", 1), encoding="utf-8")
    return d / "digest.json"


def test_a_campaign_project_is_read_through_its_digest_not_squeue(tmp_skeleton, tmp_path):
    science = wire_cli(tmp_skeleton, tmp_path)
    wire_campaign(tmp_skeleton, science, [
        {"stage": "s", "key": "3003_0", "job_id": "3003", "state": "running"}])
    before = _tree_bytes(tmp_skeleton)
    r = _run(["pull", "--cortex", str(tmp_skeleton)])
    assert r.returncode == 0, r.stderr + r.stdout
    out = r.stdout
    assert f"$ cd {science / 'example'} && hpc/sync status campaign.yaml" in out
    assert "campaign status campaign.yaml" in out
    # what the digest would change, read as a dry run ...
    assert "sync-runs: example: 1 changed (dry run)" in out
    # ... and squeue is not asked for the campaign project
    assert "hpc/sync jobs" not in out and "JOBID" not in out
    assert "sync-runs <key>" in out
    # pull still writes nothing — the ledger is untouched
    assert _tree_bytes(tmp_skeleton) == before


def test_a_campaign_dry_run_names_status_and_the_digest(tmp_skeleton, tmp_path):
    science = wire_cli(tmp_skeleton, tmp_path)
    digest = wire_campaign(tmp_skeleton, science, [])
    r = _run(["pull", "--dry-run", "--cortex", str(tmp_skeleton)])
    assert r.returncode == 0, r.stderr
    assert f"$ cd {science / 'example'} && hpc/sync status campaign.yaml" in r.stdout
    assert f"then sync-runs example --dry-run, reading {digest}" in r.stdout
    assert "hpc/sync jobs" not in r.stdout
    assert "campaign status" not in r.stdout  # the fake CLI never ran


def test_a_malformed_digest_is_said_and_the_sweep_goes_on(tmp_skeleton, tmp_path):
    science = wire_cli(tmp_skeleton, tmp_path)
    digest = wire_campaign(tmp_skeleton, science, [])
    digest.write_text("{not json")
    r = _run(["pull", "--cortex", str(tmp_skeleton)])
    assert r.returncode == 0, r.stderr + r.stdout
    assert "(the digest could not be read:" in r.stdout
    assert "single: pull ok" in r.stdout


# --- checkin: the door, on any surface --------------------------------------
def test_a_dry_run_says_what_it_would_write_and_writes_nothing(tmp_skeleton, tmp_path):
    wire_cli(tmp_skeleton, tmp_path)
    before = _tree_bytes(tmp_skeleton)
    r = _run(["checkin", "--cortex", str(tmp_skeleton)])
    assert r.returncode == 0, r.stderr
    assert "dry run" in r.stdout
    assert "example — active" in r.stdout and "single — active" in r.stdout
    assert "would stamp checkin.yaml" in r.stdout
    assert "`pyauto-brain cortex pull`" in r.stdout
    assert "pulled example" not in r.stdout
    assert _tree_bytes(tmp_skeleton) == before
    assert _run(["checkin", "--dry-run", "--cortex", str(tmp_skeleton)]).stdout \
        == r.stdout


def test_apply_stamps_renders_and_reads_each_ledger_back(tmp_skeleton, tmp_path):
    """The door reaches no cluster: the science roots here are fake CLIs that
    would echo if they ran, and nothing runs them."""
    wire_cli(tmp_skeleton, tmp_path)
    r = _run(["checkin", "--apply", "--no-push", "--cortex", str(tmp_skeleton)])
    assert r.returncode == 0, r.stderr + r.stdout
    out = r.stdout
    assert "pulled example" not in out and "3002_[0-3]   ral   RUNNING" not in out
    summary = out.split("# The Cortex by project")[1]
    ex = summary.split("## example — ")[1].split("## single — ")[0]
    assert "pull:" not in ex and "jobs:" not in ex
    assert "Now:\nWave 2 is on the cluster" in ex
    assert "- 3002_[0-3] — running — ral — 2026-09-01" in ex
    assert "- 2026-09-01 — lesson — the adapt image" in ex
    assert "python3 scripts/cortex.py done example 3002_[0-3] [--wall H:MM]" in ex
    assert 'python3 scripts/cortex.py log example "<what I learned>" --kind result|lesson' in ex
    assert 'python3 scripts/cortex.py now example "<where I am>"' in ex
    single = summary.split("## single — ")[1]
    assert "- nothing on the cluster" in single
    # the runs it read back are the ledger's, and it says so
    assert "not what the cluster says" in out
    # nothing was inferred: no state moved, the ledgers are untouched
    assert (tmp_skeleton / "projects" / "example.md").read_text() == \
        (cortex_root() / "tests" / "fixtures" / "skeleton" / "projects" / "example.md").read_text()
    stamp = (tmp_skeleton / "checkin.yaml").read_text()
    assert re.fullmatch(r"refreshed: \d{4}-\d{2}-\d{2}T\d{2}:\d{2}Z\n", stamp)
    assert stamp.split()[1] in (tmp_skeleton / "dashboard.md").read_text()
    assert (tmp_skeleton / "dashboard.html").is_file()
    assert "push: off" in out
    # the cockpit feed is rendered by the same check-in, fresh by construction
    feed = json.loads((tmp_skeleton / "state.json").read_text())
    assert _state.validate_state(feed) == []
    assert not any("check-in stale" in i["text"] for i in feed["items"])


def test_apply_checks_in_where_no_science_root_exists(tmp_skeleton, tmp_path):
    """The surface the split is for: not one `local_path` is here, and the
    check-in still stamps, renders and reads back."""
    wire_missing(tmp_skeleton, tmp_path)
    r = _run(["checkin", "--apply", "--no-push", "--cortex", str(tmp_skeleton)])
    assert r.returncode == 0, r.stderr + r.stdout
    assert "## example — " in r.stdout and "## single — " in r.stdout
    assert (tmp_skeleton / "dashboard.html").is_file()


def test_checkin_apply_never_shells_out_to_a_sync_cli(tmp_skeleton, tmp_path,
                                                      monkeypatch, capsys):
    """Asserted at the one place it could happen: every `subprocess.run` the
    door makes is inspected, and a `sync_cli` among them fails the test."""
    wire_cli(tmp_skeleton, tmp_path)
    real = subprocess.run

    def guard(argv, *args, **kwargs):
        seq = argv if isinstance(argv, (list, tuple)) else [argv]
        joined = " ".join(str(x) for x in seq)
        assert "hpc/sync" not in joined, f"the check-in shelled out: {joined}"
        return real(argv, *args, **kwargs)

    monkeypatch.setattr(_cortex.subprocess, "run", guard)
    a = _cortex.build_parser().parse_args(
        ["checkin", "--apply", "--no-push", "--cortex", str(tmp_skeleton)])
    assert _cortex.cmd_checkin(tmp_skeleton, _cortex.load_cortex(tmp_skeleton), a) == 0
    out = capsys.readouterr().out
    assert "# The Cortex by project" in out and "pulled example" not in out


def test_skip_pull_is_accepted_and_ignored_and_project_narrows_the_readback(
        tmp_skeleton, tmp_path):
    wire_cli(tmp_skeleton, tmp_path)
    r = _run(["checkin", "--apply", "--no-push", "--skip-pull",
              "--cortex", str(tmp_skeleton)])
    assert r.returncode == 0, r.stderr
    assert "--skip-pull: accepted and ignored" in r.stdout
    assert "`pyauto-brain cortex pull`" in r.stdout
    assert "## example — " in r.stdout
    r = _run(["checkin", "--apply", "--no-push", "--project", "single",
              "--cortex", str(tmp_skeleton)])
    assert r.returncode == 0, r.stderr
    assert "## single — " in r.stdout and "## example — " not in r.stdout
    r = _run(["checkin", "--apply", "--no-push", "--project", "nope",
              "--cortex", str(tmp_skeleton)])
    assert "nope: no such project" in r.stdout


def test_checkin_keys_sweep_active_rows_and_any_ledger_with_a_run(tmp_skeleton):
    mod = _cortex.load_cortex(tmp_skeleton)
    projects, _ = mod.load_projects(tmp_skeleton)
    ledgers, _ = mod.load_ledgers(tmp_skeleton)
    assert _cortex.checkin_keys(projects, ledgers, [])[0] == ["example", "single"]
    # a dormant project with a job still out there is still out there
    (tmp_skeleton / "projects" / "sleeping.md").write_text(
        "# sleeping — A dormant project with a run\n\nProject: sleeping\nIssue: none\n\n"
        "## Now\n\nOne job.\n\n## Runs\n\n- 42 — open — ral — 2026-09-01 — a job\n\n"
        "## Log\n\n- 2026-09-01 — run — 42 submitted: a job\n", encoding="utf-8")
    ledgers, _ = mod.load_ledgers(tmp_skeleton)
    assert _cortex.checkin_keys(projects, ledgers, [])[0] == ["example", "single", "sleeping"]


# --- the push rule ---------------------------------------------------------
def _init_repo(root: Path, origin: Path):
    origin.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q", "--bare", str(origin)], check=True)
    _git(root, "init", "-q", "-b", "main")
    _git(root, "remote", "add", "origin", str(origin))
    _git(root, "-c", "user.email=t@t", "-c", "user.name=t", "add", ".")
    _git(root, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "-m", "x")


def test_push_preflight_refuses_a_dirty_tree_or_a_branch(tmp_skeleton, tmp_path):
    _init_repo(tmp_skeleton, tmp_path / "origin.git")
    ok, why = _cortex.push_preflight(tmp_skeleton)
    assert ok, why
    (tmp_skeleton / "checkin.yaml").write_text("refreshed: 2026-09-03T09:00Z\n")
    ok, why = _cortex.push_preflight(tmp_skeleton)
    assert not ok and "uncommitted" in why
    _git(tmp_skeleton, "checkout", "-q", "-b", "feature")
    ok, why = _cortex.push_preflight(tmp_skeleton)
    assert not ok and "`feature`" in why


def test_push_preflight_passes_without_gh_on_path(tmp_skeleton, tmp_path, monkeypatch):
    """`gh` used to be the first leg, standing in for "this is a laptop" — so
    every surface that reaches GitHub another way was refused. The preflight
    is git's answer now, and git needs no `gh`."""
    _init_repo(tmp_skeleton, tmp_path / "origin.git")
    # a PATH with git on it and no `gh` anywhere — a remote session, exactly
    only_git = tmp_path / "bin"
    only_git.mkdir()
    (only_git / "git").symlink_to(shutil.which("git"))
    monkeypatch.setenv("PATH", str(only_git))
    assert shutil.which("gh") is None and shutil.which("git")
    ok, why = _cortex.push_preflight(tmp_skeleton)
    assert ok, why
    assert "gh" not in why


def test_push_preflight_refuses_a_checkout_with_no_origin(tmp_skeleton):
    _git(tmp_skeleton, "init", "-q", "-b", "main")
    _git(tmp_skeleton, "-c", "user.email=t@t", "-c", "user.name=t", "add", ".")
    _git(tmp_skeleton, "-c", "user.email=t@t", "-c", "user.name=t",
         "commit", "-q", "-m", "x")
    ok, why = _cortex.push_preflight(tmp_skeleton)
    assert not ok and "origin" in why


def test_push_preflight_refuses_a_tree_that_is_not_a_repo(tmp_skeleton):
    ok, why = _cortex.push_preflight(tmp_skeleton)
    assert not ok and "not a git repo" in why


def test_push_ledger_refuses_a_code_classified_diff(tmp_skeleton):
    """`scripts/ledger_merge.py classify` is the Cortex's own gate; a fixture
    tree has none, and that is a refusal too — not the same one."""
    ok, lines = _cortex.push_ledger(tmp_skeleton, "2026-09-12", ["projects.yaml"])
    assert not ok and lines[0].startswith("push: REFUSED")
    ok, lines = _cortex.push_ledger(tmp_skeleton, "2026-09-12", [])
    assert ok and "nothing changed" in lines[0]


# --- issue -----------------------------------------------------------------
def test_the_issue_block_prints_for_example_and_not_for_single(skeleton):
    r = _run(["issue", "--cortex", str(skeleton)])
    assert r.returncode == 0, r.stderr
    assert f"== example → https://github.com/{_owner()}/example/issues/7" in r.stdout
    assert "<!-- cortex:ledger begin — regenerated from projects/example.md; edit there -->" in r.stdout
    assert "<!-- cortex:ledger end -->" in r.stdout
    assert "**Now**" in r.stdout and "- `3002_[0-3]` — running" in r.stdout
    assert "single" not in r.stdout.replace("single-", "")
    r = _run(["issue", "--project", "single", "--cortex", str(skeleton)])
    assert "nothing to sync" in r.stdout


def test_issue_apply_without_gh_says_what_it_would_write_and_exits_1(skeleton, monkeypatch):
    monkeypatch.setenv("PATH", "/nonexistent")
    r = _run(["issue", "--apply", "--cortex", str(skeleton)],
             env={**os.environ, "PATH": "/nonexistent"})
    assert r.returncode == 1
    assert f"no `gh` on PATH — would write the block above to https://github.com/{_owner()}/example/issues/7" in r.stdout


def test_issue_apply_replaces_the_block_through_gh(skeleton, tmp_path):
    """A fake `gh`: `issue view` serves a body with a stale block, `issue
    edit` captures the file it was handed. Never `issue create`."""
    fake = tmp_path / "bin"
    fake.mkdir()
    log = tmp_path / "gh.log"
    gh = fake / "gh"
    gh.write_text(
        "#!/bin/sh\n"
        f'echo "$@" >> {log}\n'
        'if [ "$1 $2" = "issue view" ]; then\n'
        '  printf "<!-- cortex:ledger begin — regenerated from projects/example.md; edit there -->\\nold\\n<!-- cortex:ledger end -->\\n\\nThe human wrote this.\\n"; exit 0\n'
        "fi\n"
        'if [ "$1 $2" = "issue edit" ]; then\n'
        f'  cp "$5" {tmp_path / "body.md"}; exit 0\n'
        "fi\n"
        "exit 1\n", encoding="utf-8")
    gh.chmod(gh.stat().st_mode | stat.S_IXUSR)
    env = {**os.environ, "PATH": f"{fake}{os.pathsep}{os.environ['PATH']}"}
    r = _run(["issue", "--apply", "--cortex", str(skeleton)], env=env)
    assert r.returncode == 0, r.stdout + r.stderr
    body = (tmp_path / "body.md").read_text(encoding="utf-8")
    assert "\nold\n" not in body
    assert body.count("<!-- cortex:ledger begin") == 1
    assert body.rstrip().endswith("The human wrote this.")
    assert "**Now**" in body
    calls = log.read_text()
    assert f"issue view https://github.com/{_owner()}/example/issues/7" in calls
    assert f"issue edit https://github.com/{_owner()}/example/issues/7 --body-file" in calls
    assert "create" not in calls


def test_sync_issue_body_prepends_when_the_markers_are_absent():
    begin = "<!-- cortex:ledger begin — regenerated from projects/{key}.md; edit there -->"
    end = "<!-- cortex:ledger end -->"
    block = f"{begin.format(key='x')}\nnew\n{end}\n"
    out = _cortex.sync_issue_body("Prose.\n", block, begin.format(key="x"), end)
    assert out == f"{begin.format(key='x')}\nnew\n{end}\n\nProse.\n"
    stale = f"{begin.format(key='y')}\nold\n{end}\nProse.\n"
    assert _cortex.sync_issue_body(stale, block, begin.format(key="x"), end) == \
        f"{begin.format(key='x')}\nnew\n{end}\nProse.\n"


# --- footing ---------------------------------------------------------------
def test_root_resolution_order(tmp_path, monkeypatch):
    monkeypatch.setenv("PYAUTO_CORTEX", str(tmp_path / "env"))
    assert _cortex.resolve_root(str(tmp_path / "explicit")) == tmp_path / "explicit"
    assert _cortex.resolve_root() == tmp_path / "env"
    monkeypatch.delenv("PYAUTO_CORTEX")
    assert _cortex.resolve_root().name == "PyAutoCortex"


def test_a_fixture_tree_finds_the_schema_its_checkout_ships(skeleton):
    """A data root need not be a checkout: the fixture has no `scripts/`, and
    the script that governs it is the one shipped beside it."""
    assert (skeleton / "scripts").exists() is False
    assert _cortex.find_script(skeleton) == cortex_root() / "scripts" / "cortex.py"


def test_find_script_walks_the_symlinked_path_not_the_resolved_one(tmp_path):
    """A bundle worktree links `PyAutoCortex` to the canonical checkout: the
    script found for a tree under the link is named under the link, so it
    compares equal to the checkout the caller resolved (#471)."""
    real = tmp_path / "real"
    (real / "scripts").mkdir(parents=True)
    (real / "scripts" / "cortex.py").write_text("", encoding="utf-8")
    (real / "tests" / "fixtures" / "skeleton").mkdir(parents=True)
    wt = tmp_path / "wt"
    wt.mkdir()
    (wt / "PyAutoCortex").symlink_to(real, target_is_directory=True)
    tree = wt / "PyAutoCortex" / "tests" / "fixtures" / "skeleton"
    assert _cortex.find_script(tree) == wt / "PyAutoCortex" / "scripts" / "cortex.py"


def test_the_conductor_is_mind_free_and_names_no_instance_path():
    src = CONDUCTOR.read_text(encoding="utf-8")
    assert not re.search(r"^(?:from|import) _(?:intake|sizing)\b", src, re.M)
    assert not re.search(r"^(?:from|import) yaml\b", src, re.M), "PyYAML comes through the Cortex script"
    assert not re.search(r"/mnt/|/home/\w|Users/", src), "a science path leaked into organ code"
    assert _owner() not in src, "no org is named in organ code"


def test_the_conductor_never_writes_a_ledger():
    """Every ledger write is the Cortex script's; the conductor's own writes
    are the stamp and the two pages."""
    src = CONDUCTOR.read_text(encoding="utf-8")
    for verb in ("add_entry", "set_now", "finish_run", "set_running", "add_run",
                 "retire_project", "new_ledger"):
        assert f"mod.{verb}" not in src
    assert "awaiting-ruling" not in src and "witness" not in src.lower()


def test_the_dispatcher_lists_the_verb():
    assert "[cortex]=" in BRAIN.read_text(encoding="utf-8")
    r = _run(["--help"])
    for verb in ("census", "dashboard", "pull", "checkin", "issue"):
        assert verb in r.stdout
    assert "collect" not in r.stdout and "gates" not in r.stdout


@pytest.mark.parametrize("prefix,date", [
    ("Registered 2026-10-15 (PyAutoCortex#67): ", "2026-10-15"),
    ("Registered 2026-10-15: ", "2026-10-15"),
    ("", "2026-09-01"),
])
def test_registration_metadata_preserves_ledger_and_copy_payload(skeleton, prefix, date):
    from copy import deepcopy
    from html import unescape
    c = _cortex.census(skeleton)
    d = next(d for d in c["ledgers"] if d["key"] == "single")
    d["now"] = prefix + "SLACS sample <ready> & no runs yet."
    original = deepcopy(c)
    html = _cortex.render_dashboard_html(c)
    card = html.split('id="project-single"')[1]
    assert f'<dt>Registered:</dt><dd>{date}</dd>' in card
    assert "PyAutoCortex#67" not in card
    assert "SLACS sample &lt;ready&gt; &amp; no runs yet." in card
    button = re.search(r'<button class="copy resume"([^>]+)>📋</button>', card)
    assert button and 'aria-label="Copy resume prompt for single"' in button[1]
    payload = unescape(re.search(r'data-cmd="([^"]+)"', button[1])[1])
    assert payload == _cortex.resume_payload("single", c["projects"]["single"])
    assert c == original
    md = _md_card(_cortex.render_dashboard(c), "single")
    assert f"**Registered:** {date}" in md and "PyAutoCortex#67" not in md


def test_registration_missing_or_malformed_never_uses_updated_date(skeleton):
    c = _cortex.census(skeleton)
    d = next(d for d in c["ledgers"] if d["key"] == "single")
    d["log"] = []
    d["now"] = "Registered 2026-99-99 (PyAutoCortex#67): keep this text"
    assert _cortex._registration(d) == ("not recorded", d["now"])
    assert '<dt>Registered:</dt><dd>not recorded</dd>' in _cortex.render_dashboard_html(c)


def test_run_clauses_wrap_without_changing_scientific_text_or_escaping():
    from html import unescape
    text = "job B <test>; 1250-pixel mesh (8c / 96gb / 48 h); reloads A & keeps settings"
    for clip in (20, 200):
        result = _cortex._full_text_html(text, clip, clauses=True)
        full = re.search(r"<p>(.*?)</p>", result)[1] if clip == 20 else result
        assert ";<br> " in full and "<test>" not in full
        assert unescape(full.replace("<br>", "")) == text
    assert "<br>" not in _cortex._full_text_html(text, 200)


# --- the drift (projects.yaml against the laptop Science tree) --------------


def _science(tmp_path, folders):
    root = tmp_path / "Science"
    for rel in folders:
        (root / rel).mkdir(parents=True)
    return root


def _row(local, status="active", ral="/mnt/ral/u/active/x"):
    return {"local_path": str(local), "status": status, "ral_root": ral}


def _kinds(report):
    return sorted((f["kind"], f["severity"], f["key"] or Path(f["path"]).name)
                  for f in report["findings"])


def test_drift_is_clean_when_rows_and_folders_agree(tmp_path):
    root = _science(tmp_path, ["active/a", "development/d", "complete/c"])
    projects = {
        "a": _row(root / "active/a", ral="/mnt/ral/u/active/a"),
        "d": _row(root / "development/d", ral="/mnt/ral/u/development/d"),
        "c": _row(root / "complete/c", status="retired", ral="/mnt/ral/u/active/c"),
    }
    report = _cortex.drift_report(projects)
    assert report["science_root"] == str(root) and report["present"]
    assert report["findings"] == []
    assert _cortex.drift_line(report).startswith("Drift: none")


def test_drift_names_each_disagreement_with_its_severity(tmp_path):
    root = _science(tmp_path, ["active/a", "active/stray", "archive/old",
                               "development/moved", "complete/live"])
    (root / "active" / "notes.md").write_text("a file is not a project")
    (root / "active" / ".hidden").mkdir()
    projects = {
        "a": _row(root / "active/a", ral="/mnt/ral/u/active/a"),
        "gone": _row(root / "active/gone", ral="/mnt/ral/u/active/gone"),
        "moved": _row(root / "development/moved", ral="/mnt/ral/u/active/moved"),
        "live": _row(root / "complete/live", ral="/mnt/ral/u/complete/live"),
        "old_retired": _row(root / "archive/vanished", status="retired"),
    }
    report = _cortex.drift_report(projects)
    assert _kinds(report) == [
        ("category_status", "error", "live"),
        ("missing", "error", "gone"),
        ("ral_category", "warning", "moved"),
        ("unregistered", "error", "stray"),
        ("unregistered", "warning", "old"),
    ]
    assert (report["errors"], report["warnings"]) == (3, 2)


def test_a_repo_backed_row_is_exempt_from_the_category_rules(tmp_path):
    root = _science(tmp_path, ["active/a"])
    code = tmp_path / "Code" / "lens" / "inference"
    code.mkdir(parents=True)
    projects = {
        "a": _row(root / "active/a", ral="/mnt/ral/u/active/a"),
        "inference": _row(code, ral="/mnt/ral/u/inference/inference"),
    }
    assert _cortex.drift_report(projects)["findings"] == []


def test_a_science_root_that_moved_is_drift_on_the_laptop_not_a_skip(tmp_path):
    """The incident this check exists for: the tree moved, every row went
    stale, and the derived root no longer exists — but a repo-backed row
    proves this is the laptop."""
    code = tmp_path / "Code" / "inference"
    code.mkdir(parents=True)
    stale = tmp_path / "OldScience"
    projects = {
        "a": _row(stale / "active/a"),
        "b": _row(stale / "active/b"),
        "inference": _row(code, ral="/mnt/ral/u/inference/inference"),
    }
    report = _cortex.drift_report(projects)
    assert report["present"] and report["science_root"] == str(stale)
    assert _kinds(report) == [("missing", "error", "a"), ("missing", "error", "b"),
                              ("science_root", "error", "OldScience")]


def test_off_the_laptop_drift_is_a_one_line_skip(tmp_path):
    projects = {"a": _row(tmp_path / "nowhere" / "active" / "a")}
    report = _cortex.drift_report(projects)
    assert not report["present"] and report["findings"] == []
    assert "not on this machine" in _cortex.drift_line(report)


def test_the_science_root_follows_the_live_rows(tmp_path):
    new, old = tmp_path / "Workspace" / "Science", tmp_path / "Science"
    projects = {
        "a": _row(new / "active/a"),
        "r1": _row(old / "archive/r1", status="retired"),
        "r2": _row(old / "archive/r2", status="retired"),
    }
    assert _cortex.science_root_from(projects) == str(new)


def test_drift_cli_exit_codes_and_json(tmp_skeleton, tmp_path):
    root = _science(tmp_path, ["active/stray"])
    r = _run(["drift", "--cortex", str(tmp_skeleton), "--science-root", str(root),
              "--json"])
    assert r.returncode == 1, r.stderr
    report = json.loads(r.stdout)
    assert report["science_root"] == str(root) and report["errors"] >= 1
    assert {"kind", "severity", "key", "path", "message"} <= set(report["findings"][0])

    off = _run(["drift", "--cortex", str(tmp_skeleton)])
    assert off.returncode == 0 and "Drift: skipped" in off.stdout


def test_census_keeps_drift_out_of_the_rendered_dict(skeleton):
    """The board renders in CI from census(); drift is laptop state."""
    assert "drift" not in _cortex.census(skeleton)
    r = _run(["census", "--cortex", str(skeleton)])
    assert r.returncode == 0 and "Drift: " in r.stdout


def test_a_symlinked_science_root_matches_the_rows_real_paths(tmp_path):
    root = _science(tmp_path, ["active/a", "development/d"])
    link = tmp_path / "launch" / "Science"
    link.parent.mkdir()
    link.symlink_to(root)
    projects = {
        "a": _row(root / "active/a", ral="/mnt/ral/u/active/a"),
        "d": _row(root / "development/d", status="retired"),
    }
    report = _cortex.drift_report(projects, str(link))
    assert _kinds(report) == [("category_status", "error", "d")]


def test_a_row_with_no_local_path_says_so(tmp_path):
    root = _science(tmp_path, ["active/a"])
    projects = {"a": _row(root / "active/a", ral="/mnt/ral/u/active/a"),
                "blank": {"local_path": "", "status": "active", "ral_root": ""}}
    [f] = _cortex.drift_report(projects)["findings"]
    assert f["kind"] == "missing" and "has no local_path" in f["message"]


def test_with_no_repo_backed_row_a_fully_stale_tree_reads_as_off_laptop(tmp_path):
    """The stated limit of the laptop test: the evidence is a row whose folder
    exists. With none, a moved tree is indistinguishable from another machine."""
    stale = tmp_path / "OldScience"
    report = _cortex.drift_report({"a": _row(stale / "active/a")})
    assert not report["present"]


def test_checkin_dry_run_prints_the_drift_line(tmp_skeleton):
    r = _run(["checkin", "--dry-run", "--cortex", str(tmp_skeleton)])
    assert r.returncode == 0 and "Drift: " in r.stdout


# --- the birth (a scaffolded project's row and ledger) ----------------------

SYNC = """#!/bin/bash
case "${1:-}" in
    help|--help|-h) HELP=1 ;;
esac
cmd="$1"
tail_logs() { case "$1" in gpu) x ;; cpu) y ;; esac; }
case "$cmd" in
    push)            push ;;
    pull)            pull ;;
    help|--help|-h)  print_help ;;
    push-data-init)  push_data_init ;;
    *)
        exit 1
        ;;
esac
"""


def _scaffold(root, category="active", key="fresh", sync=SYNC, ledger="wiki/project/state.md"):
    local = root / category / key
    (local / "hpc").mkdir(parents=True)
    (local / "hpc" / "sync").write_text(sync)
    if ledger:
        (local / ledger).parent.mkdir(parents=True, exist_ok=True)
        (local / ledger).write_text("# state\n")
    return local


def _map(root):
    return {"a": _row(root / "active/a", ral="/mnt/ral/u/active/a"),
            "d": _row(root / "development/d", ral="/mnt/ral/u/development/d")}


def test_sync_verbs_are_the_dispatch_case_labels_only(tmp_path):
    cli = tmp_path / "sync"
    cli.write_text(SYNC)
    assert _cortex.sync_verbs_of(cli) == ["push", "pull", "push-data-init"]
    assert _cortex.sync_verbs_of(tmp_path / "missing") == []


def test_remote_is_the_github_origin_or_none(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    assert _cortex.remote_of(repo) == "none"
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "remote", "add", "origin",
                    "git@github.com:SomeOwner/fresh.git"], check=True)
    assert _cortex.remote_of(repo) == "SomeOwner/fresh"


def test_a_birth_row_is_derived_from_the_folder_and_the_other_rows(tmp_path):
    root = _science(tmp_path, ["active/a", "development/d"])
    local = _scaffold(root, "development")
    row, problems = _cortex.birth_row(_map(root), "fresh", "development",
                                      "some_assistant")
    assert problems == []
    assert row["local_path"] == str(local)
    assert row["ral_root"] == "/mnt/ral/u/development/fresh"
    assert row["sync_verbs"] == ["push", "pull", "push-data-init"]
    assert row["ledger"] == "wiki/project/state.md"
    assert (row["remote"], row["status"], row["assistant"]) == (
        "none", "active", "some_assistant")


def test_a_birth_refuses_what_it_cannot_register(tmp_path):
    root = _science(tmp_path, ["active/a", "development/d"])
    projects = _map(root)

    def why(key, category):
        return " | ".join(_cortex.birth_row(projects, key, category, "none")[1])

    assert "does not exist" in why("ghost", "active")
    assert "already a projects.yaml key" in why("a", "active")
    assert "born into active or development" in why("old", "archive")
    _scaffold(root, "active", "bare", sync="#!/bin/bash\necho no dispatch\n")
    assert "no verbs found" in why("bare", "active")


def test_birth_dry_run_writes_nothing(tmp_skeleton, tmp_path):
    root = _science(tmp_path, ["active/a"])
    _scaffold(root)
    text = (tmp_skeleton / "projects.yaml").read_text()
    text = text.replace("local_path: /tmp/example\n", f"local_path: {root / 'active/a'}\n")
    (tmp_skeleton / "projects.yaml").write_text(text)
    text = re.sub(r"ral_root: \S+", "ral_root: /mnt/ral/u/active/a", text, count=1)
    (tmp_skeleton / "projects.yaml").write_text(text)
    before = _tree_bytes(tmp_skeleton)
    r = _run(["birth", "fresh", "--category", "active", "--assistant", "none",
              "--summary", "x", "--science-root", str(root), "--cortex", str(tmp_skeleton)])
    assert r.returncode == 0, r.stdout + r.stderr
    assert "would cut claude/birth-fresh" in r.stdout
    assert _tree_bytes(tmp_skeleton) == before


def _git_out(*args, cwd=None):
    return subprocess.run(["git", *args], cwd=cwd, check=True,
                          capture_output=True, text=True).stdout.strip()


def _birth_clone(tmp_path):
    """A Cortex copy on `main` with a local bare origin, and a Science tree
    holding a scaffolded `active/fresh` — `--apply` reaches nothing real."""
    src = cortex_root()
    if "def birth_project" not in (src / "scripts" / "cortex.py").read_text():
        pytest.skip("this Cortex checkout has no `cortex.py birth` yet")
    work = tmp_path / "cortex"
    shutil.copytree(src, work, ignore=shutil.ignore_patterns(".git", "__pycache__"))
    root = _science(tmp_path, ["active/a"])
    _scaffold(root)
    env = ["-c", "user.name=t", "-c", "user.email=t@t"]
    _git_out("init", "-q", "-b", "main", cwd=work)
    _git_out(*env, "add", "-A", cwd=work)
    _git_out(*env, "commit", "-qm", "base", cwd=work)
    _git_out("clone", "-q", "--bare", str(work), str(tmp_path / "origin.git"))
    _git_out("remote", "add", "origin", str(tmp_path / "origin.git"), cwd=work)
    _git_out("fetch", "-q", "origin", cwd=work)
    run_env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
               "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
    argv = ["birth", "fresh", "--category", "active", "--assistant", "none",
            "--summary", "a probe", "--science-root", str(root),
            "--cortex", str(work), "--apply"]
    return work, root, argv, run_env


def test_a_failed_commit_leaves_main_clean_and_exits_nonzero(tmp_path):
    work, _root, argv, run_env = _birth_clone(tmp_path)
    hook = work / ".git" / "hooks" / "pre-commit"
    hook.write_text("#!/bin/sh\nexit 1\n")
    hook.chmod(0o755)
    r = _run(argv, env=run_env)
    assert r.returncode == 1 and "nothing committed" in r.stderr
    assert _git_out("branch", "--show-current", cwd=work) == "main"
    assert _git_out("status", "--porcelain", cwd=work) == ""
    assert "claude/birth-fresh" not in _git_out("branch", cwd=work)


def test_a_failed_push_exits_nonzero_with_the_commit_kept(tmp_path):
    work, _root, argv, run_env = _birth_clone(tmp_path)
    _git_out("remote", "set-url", "--push", "origin", str(tmp_path / "nowhere.git"), cwd=work)
    r = _run(argv, env=run_env)
    assert r.returncode == 1 and "push: FAILED" in r.stdout
    assert _git_out("branch", "--show-current", cwd=work) == "main"
    assert "claude/birth-fresh" in _git_out("branch", cwd=work)


def test_birth_apply_cuts_a_branch_pushes_it_and_returns_to_main(tmp_path):
    work, root, argv, run_env = _birth_clone(tmp_path)
    git = _git_out
    r = _run(argv, env=run_env)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "pushed" in r.stdout
    assert git("branch", "--show-current", cwd=work) == "main"
    assert git("status", "--porcelain", cwd=work) == ""
    assert "claude/birth-fresh" in git("branch", cwd=tmp_path / "origin.git")
    shown = git("show", "claude/birth-fresh:projects.yaml", cwd=work)
    assert "fresh:" in shown and f"local_path: {root / 'active' / 'fresh'}" in shown
    again = _run(argv, env=run_env)
    assert again.returncode != 0 and "REFUSED" in again.stderr
    assert git("branch", "--show-current", cwd=work) == "main"


def test_an_over_long_summary_is_refused_in_the_dry_run(tmp_skeleton, tmp_path):
    root = _science(tmp_path, ["active/a"])
    _scaffold(root)
    r = _run(["birth", "fresh", "--category", "active", "--assistant", "none",
              "--summary", " ".join(["word"] * 30), "--science-root", str(root),
              "--cortex", str(tmp_skeleton)])
    assert r.returncode == 2 and "--summary is 30 words" in r.stdout


# --- science vs development (schema decision 63) --------------------------
@pytest.mark.parametrize("path, category", [
    ("/w/Science/active/p", "active"),
    ("/w/Science/development/q", "development"),
    ("/w/Science/development/q/", "development"),
    ("/w/Science/complete/r", "complete"),
    ("/w/Science/archive/s", "archive"),
    ("/home/u/Code/some_repo", ""),
    ("", ""),
])
def test_the_category_is_read_from_the_local_path_string(path, category):
    row = {"local_path": path}
    assert _cortex.category_of(row) == category
    assert _cortex.kind_of(row) == ("development" if category == "development"
                                    else "science")


def test_the_category_never_touches_the_filesystem(tmp_path):
    # no such folder exists: the string alone decides
    row = {"local_path": str(tmp_path / "nowhere" / "development" / "x")}
    assert _cortex.category_of(row) == "development"


def _with_development(tmp_skeleton):
    """`single` moves (on paper) into development/, the rest into active/."""
    yaml = tmp_skeleton / "projects.yaml"
    text = yaml.read_text(encoding="utf-8")
    text = text.replace("local_path: /tmp/single", "local_path: /w/Science/development/single")
    for key in ("example", "sleeping"):
        text = text.replace(f"local_path: /tmp/{key}", f"local_path: /w/Science/active/{key}")
    text = text.replace("local_path: /tmp/wound_down", "local_path: /w/Science/complete/wound_down")
    yaml.write_text(text, encoding="utf-8")
    return _cortex.census(tmp_skeleton)


def test_the_census_carries_a_category_and_per_kind_counts(tmp_skeleton):
    c = _with_development(tmp_skeleton)
    got = {d["key"]: d["category"] for d in c["ledgers"]}
    assert got == {"example": "active", "single": "development",
                   "wound_down": "complete"}
    assert c["sections"]["development"] == {"running": 0, "open": 0, "projects": 1}
    # sleeping counts (dormant), wound_down does not (retired)
    assert c["sections"]["science"] == {"running": 1, "open": 1, "projects": 2}
    # the overall counts are untouched
    assert set(c["counts"]) == {"running", "open", "active", "dormant", "retired"}
    assert json.loads(json.dumps(c))["ledgers"][0]["category"] == "active"


def test_the_board_has_a_science_and_a_development_section(tmp_skeleton):
    c = _with_development(tmp_skeleton)
    page = _cortex.render_dashboard(c)
    head, rest = page.split("## Science", 1)
    # the overall table stays exactly as it was
    for row in ("| [Running](#projects) | 1 |", "| [Open](#projects) | 1 |",
                "| [Active](#active) | 2 |", "| [Dormant](#dormant) | 1 |",
                "| [Retired](#retired) | 1 |"):
        assert row in head
    science, development = rest.split("## Development", 1)
    assert "| Running | 1 |\n| Open | 1 |\n| Projects | 2 |" in science
    assert "| Running | 0 |\n| Open | 0 |\n| Projects | 1 |" in development
    assert 'id="project-example"' in science and 'id="project-single"' not in science
    assert 'id="project-single"' in development and 'id="project-example"' not in development
    assert "| sleeping |" in science and "| sleeping |" not in development
    html = _cortex.render_dashboard_html(c)
    sci, dev = html.split('<h2 class="kind" id="development">', 1)
    assert '<h2 class="kind" id="science">' in sci
    assert 'id="project-example"' in sci and 'id="project-single"' in dev
    assert 'id="development-active"' in dev and 'id="active"' in sci
    state = _cortex.render_science_state(c)
    s_sci, s_dev = state.split("## Development", 1)
    assert "## Science" in s_sci and "| example |" in s_sci and "| single |" in s_dev
    assert "0 running · 0 open · 1 projects." in s_dev


def test_no_development_row_means_no_development_section(skeleton):
    c = _cortex.census(skeleton)
    for page in (_cortex.render_dashboard(c), _cortex.render_science_state(c)):
        assert "## Science" in page and "## Development" not in page


def test_the_category_filter_narrows_the_pull_and_the_checkin(tmp_skeleton):
    c = _with_development(tmp_skeleton)
    mod = _cortex.load_cortex(tmp_skeleton)
    ledgers, _ = mod.load_ledgers(tmp_skeleton)
    keys, _ = _cortex.checkin_keys(c["projects"], ledgers, [])
    assert keys == ["example", "single"]
    assert _cortex.checkin_keys(c["projects"], ledgers, [], "development")[0] == ["single"]
    assert _cortex.checkin_keys(c["projects"], ledgers, [], "active")[0] == ["example"]
    assert _cortex.checkin_keys(c["projects"], ledgers, ["example"], "development")[0] == []


# --- results_site (Cortex schema decision 67; results-library slice 6e) -----
SITE = "https://pyauto-results-site.pages.dev/example/"


def _set_site(root: Path, value: str) -> None:
    yml = root / "projects.yaml"
    text = yml.read_text(encoding="utf-8")
    old = '  note: "the fixture project"'
    assert old in text
    yml.write_text(text.replace(old, f"{old}\n  results_site: {value}", 1), encoding="utf-8")


def _site_field_known(root: Path) -> bool:
    return "results_site" in getattr(_cortex.load_cortex(root.parents[2]),
                                     "PROJECT_OPTIONAL_FIELDS", ())


def test_the_card_links_the_results_site_when_set(tmp_skeleton, skeleton):
    if not _site_field_known(skeleton):
        pytest.skip("this PyAutoCortex checkout predates results_site")
    _set_site(tmp_skeleton, f'"{SITE}"')
    c = _cortex.census(tmp_skeleton)
    assert c["problems"] == []
    assert _cortex.ledger_of(c, "example")["results_site"] == SITE
    card = _md_card(_cortex.render_dashboard(c), "example")
    assert f"[full log](projects/example.md) · [results site →]({SITE})\n" in card
    html = _cortex.render_dashboard_html(c)
    assert (f'<p class="muted"><a href="projects/example.md">full log</a> · '
            f'<a href="{SITE}">results site →</a></p>') in html
    # only the row that has it
    assert html.count("results site →") == 1


@pytest.mark.parametrize("value", [None, "none"])
def test_the_cards_are_unchanged_without_a_results_site(tmp_skeleton, skeleton, value,
                                                        monkeypatch):
    hold_clock(monkeypatch)
    before = _cortex.census(tmp_skeleton)
    md, html = _cortex.render_dashboard(before), _cortex.render_dashboard_html(before)
    assert "results site" not in md + html
    assert _cortex.ledger_of(before, "example")["results_site"] == ""
    if value is None:
        return
    if not _site_field_known(skeleton):
        pytest.skip("this PyAutoCortex checkout predates results_site")
    _set_site(tmp_skeleton, value)
    after = _cortex.census(tmp_skeleton)
    assert after["problems"] == []
    assert _cortex.render_dashboard(after) == md
    assert _cortex.render_dashboard_html(after) == html


def test_results_site_of_reads_only_an_https_url():
    assert _cortex.results_site_of({"results_site": SITE}) == SITE
    for row in ({}, {"results_site": ""}, {"results_site": "none"}, {"results_site": None}):
        assert _cortex.results_site_of(row) == ""


# --- the reduction handoff (Cortex schema decision 68) ----------------------
TEMPLATE = BRAIN_HOME / "skills" / "reduction_pipeline" / "handoff_template.md"


def _handoff_mod():
    mod = _cortex.load_cortex(cortex_root())
    if not hasattr(mod, "handoff_problems"):
        pytest.skip("this PyAutoCortex checkout predates the handoff reader")
    return mod


def _reduction(tmp_path, handoff=None, **row):
    """A clean Science tree holding one project that owes a handoff."""
    mod = _handoff_mod()
    root = _science(tmp_path, ["active/a"])
    projects = {"a": {**_row(root / "active/a", ral="/mnt/ral/u/active/a"),
                      "writeup": _handoff_mod().HANDOFF_WRITEUP, **row}}
    if handoff is not None:
        path = mod.handoff_path(projects["a"])
        path.parent.mkdir(parents=True)
        path.write_text(handoff, encoding="utf-8")
    return mod, projects


def _finding_table(tag, routed):
    return f"| # | Evidence tag | Routed to |\n|---|---|---|\n| B1 | {tag} | {routed} |\n"


@pytest.mark.parametrize("handoff, said", [
    (None, "no handoff file"),
    ("# Handoff\n", "lists no findings"),
    (_finding_table("STAR", "not filed"), "routed nowhere: B1"),
    (_finding_table("", "Repo#1"), "no STAR or LENS tag: B1"),
])
def test_drift_warns_about_a_handoff_without_failing(tmp_path, handoff, said):
    mod, projects = _reduction(tmp_path, handoff)
    report = _cortex.drift_report(projects, mod=mod)
    [f] = report["findings"]
    assert (f["kind"], f["severity"], f["key"]) == ("handoff", "warning", "a")
    assert said in f["message"] and f["path"].endswith("handoff_pyautoreduce.md")
    assert (report["errors"], report["warnings"]) == (0, 1)
    assert "1 warning(s)" in _cortex.drift_line(report)


@pytest.mark.parametrize("handoff, row", [
    (_finding_table("STAR", "Repo#1"), {}),
    (_finding_table("LENS", "none: superseded"), {}),
    (None, {"writeup": "none"}),
])
def test_drift_is_quiet_when_nothing_is_owed(tmp_path, handoff, row):
    mod, projects = _reduction(tmp_path, handoff, **row)
    assert _cortex.drift_report(projects, mod=mod)["findings"] == []


def test_a_retired_project_owes_no_handoff(tmp_path):
    mod, projects = _reduction(tmp_path, status="retired")
    assert _cortex.handoff_findings(projects, mod) == []


def test_drift_tolerates_a_cortex_without_the_handoff_reader(tmp_path):
    _mod, projects = _reduction(tmp_path)
    assert _cortex.drift_report(projects, mod=object())["findings"] == []
    assert _cortex.drift_report(projects)["findings"] == []


def test_handoff_warnings_exit_zero_and_reach_the_one_liners(tmp_skeleton, tmp_path):
    _handoff_mod()
    root = _science(tmp_path, ["active/example", "active/single", "active/sleeping"])
    yml = tmp_skeleton / "projects.yaml"
    text = yml.read_text(encoding="utf-8")
    for key in ("example", "single", "sleeping"):
        text = text.replace(f"local_path: /tmp/{key}\n", f"local_path: {root}/active/{key}\n")
    text = text.replace("/mnt/ral/", "/mnt/ral/active/")
    text = text.replace('  note: "the fixture project"\n',
                        f'  note: "the fixture project"\n  writeup: {_handoff_mod().HANDOFF_WRITEUP}\n')
    yml.write_text(text, encoding="utf-8")
    r = _run(["drift", "--cortex", str(tmp_skeleton)])
    assert r.returncode == 0, r.stdout + r.stderr
    assert "example has no handoff file" in r.stdout
    for verb in (["census"], ["checkin", "--dry-run"]):
        r = _run([*verb, "--cortex", str(tmp_skeleton)])
        assert r.returncode == 0 and "Drift: 0 error(s), 1 warning(s)" in r.stdout


def test_the_handoff_template_parses_and_its_example_rows_are_not_findings():
    mod = _handoff_mod()
    text = TEMPLATE.read_text(encoding="utf-8")
    assert mod.parse_handoff(text) == []
    for kind in "BFLG":
        row = f"| {kind}? | | | | | |"
        assert text.count(row) == 1
        text = text.replace(row, f"| {kind}1 | x | STAR | open | Repo#1 | y |")
    found = mod.parse_handoff(text)
    assert [f.ident for f in found] == ["B1", "F1", "L1", "G1"]
    assert all(f.item == "x" and f.tagged and f.routed for f in found)


def _rename(argv, old, new):
    return [new if x == old else x for x in argv]


def test_birth_with_a_writeup_records_it_and_prints_the_template_copy(tmp_path):
    _handoff_mod()
    work, root, argv, run_env = _birth_clone(tmp_path)
    key = "reduce_probe_f001w"
    (root / "active" / "fresh").rename(root / "active" / key)
    r = _run([*_rename(argv, "fresh", key), "--writeup", _handoff_mod().HANDOFF_WRITEUP], env=run_env)
    assert r.returncode == 0, r.stdout + r.stderr
    shown = _git_out("show", f"claude/birth-{key}:projects.yaml", cwd=work)
    assert shown.rstrip().endswith(f"writeup: {_handoff_mod().HANDOFF_WRITEUP}")
    target = root / "active" / key / "wiki/project/handoff_pyautoreduce.md"
    assert f"  cp {TEMPLATE} {target}\n" in r.stdout
    assert "warning: " not in r.stdout


def test_birth_does_not_offer_to_overwrite_a_handoff(tmp_path):
    _handoff_mod()
    _work, root, argv, run_env = _birth_clone(tmp_path)
    (root / "active/fresh/wiki/project/handoff_pyautoreduce.md").write_text("# mine\n")
    r = _run([*argv, "--writeup", _handoff_mod().HANDOFF_WRITEUP], env=run_env)
    assert r.returncode == 0 and "  cp " not in r.stdout
    assert "warning: fresh is not named reduce_<instrument>_<filter>" in r.stdout


def test_birth_unflagged_prints_what_it_always_did(tmp_path):
    work, _root, argv, run_env = _birth_clone(tmp_path)
    r = _run(argv, env=run_env)
    assert r.returncode == 0
    for word in ("writeup", "handoff", "warning: ", "  cp "):
        assert word not in r.stdout
    row = _git_out("show", "claude/birth-fresh:projects.yaml", cwd=work).split("\nfresh:\n")[1]
    assert "writeup" not in row
