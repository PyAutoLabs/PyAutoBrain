"""Contract tests for the hygiene conductor's CLI footing.

Hermetic: PYAUTO_ROOT points at an empty temp dir so the read-only pre-scans
return zero/empty signals — the JSON *structure* and exit codes are asserted
without depending on the state of the real checkouts.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from _helpers import load_module, run_brain

BRAIN_HOME = Path(__file__).resolve().parents[1]
BRAIN = BRAIN_HOME / "bin" / "pyauto-brain"
MODES = {
    "perf", "tidy", "noise", "deps", "docs", "crlf", "config", "artifacts",
    "packaging", "docstrings", "escapes", "refs", "optdeps", "extras", "tokens",
}

_PROFILE_TARGET = """
def my_hot_function():
    s = 0
    for i in range(400000):
        s += i
    return s

def log_likelihood_function():
    s = 0
    for i in range(600000):
        s += i * i
    return s

def top():
    my_hot_function()
    log_likelihood_function()

top()
"""


def _run(args, root, extra=None):
    return run_brain("hygiene", args, root, extra)


@pytest.fixture(scope="module")
def empty_root_default(tmp_path_factory):
    """The default `--json` scan of a root holding no checkout at all, run once
    for the tests that only read it."""
    result = _run(["--json"], tmp_path_factory.mktemp("empty_root"))
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def test_json_stays_parseable_when_a_helper_crashes(tmp_path):
    """A NONEXISTENT scan root crashes the helper-backed pre-scans (listdir).
    That must degrade to per-mode `error` rows — the Brain board's cloud
    render parses this document, so one crashed helper may never corrupt it
    (it did: bare helper failures emitted empty rows, leaving `,,`)."""
    r = _run(["--json"], tmp_path / "does_not_exist")
    assert r.returncode == 0, r.stderr
    doc = json.loads(r.stdout)  # the contract under test
    by_mode = {row["mode"]: row for row in doc["rows"]}
    assert by_mode["refs"]["status"] == "error"
    assert "pyauto-brain hygiene refs" in by_mode["refs"]["summary"]


def test_default_json_is_a_hygiene_decision_with_all_modes(empty_root_default):
    doc = empty_root_default
    assert doc["decision"] == "HygieneDecision"
    assert doc["mode"] == "default"
    assert {row["mode"] for row in doc["rows"]} == MODES
    # Every pre-scan mode carries its kind; perf's timing is deferred in the
    # fast default scan (it spawns real imports).
    kinds = {row["mode"]: row.get("kind") for row in doc["rows"]}
    assert kinds["tidy"] == "debris"
    assert kinds["crlf"] == "debris" and kinds["artifacts"] == "debris"
    assert kinds["packaging"] == "debris"
    assert kinds["docstrings"] == "finding"
    assert kinds["escapes"] == "finding"
    assert kinds["refs"] == "finding"
    assert kinds["optdeps"] == "finding"
    assert kinds["extras"] == "finding"
    assert kinds["tokens"] == "finding"
    assert kinds["deps"] == "finding" and kinds["docs"] == "finding"
    assert kinds["config"] == "finding"
    assert kinds["noise"] == "advisory"
    perf = next(row for row in doc["rows"] if row["mode"] == "perf")
    assert perf["status"] == "deferred"
    # Nothing is staged any more — all modes are live.
    assert all(row.get("status") != "staged" for row in doc["rows"])


# perf defers (own test); tidy is now an action mode (the PyAutoGut condemn
# plan, its own test), not a generic delegating scan-row.
@pytest.mark.parametrize("mode", sorted(MODES - {"perf", "tidy"}))
def test_single_mode_json_round_trips(tmp_path, mode):
    r = _run([mode, "--json"], tmp_path)
    assert r.returncode == 0, r.stderr
    doc = json.loads(r.stdout)
    assert doc["mode"] == mode
    assert doc["row"]["mode"] == mode
    if mode == "packaging":
        assert doc["row"]["delegate"].endswith("bin/clean_slate.sh --packaging")
    else:
        assert doc["row"]["delegate"].startswith("/")


def _init_git_repo(path):
    path.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(path)], check=True)


def _write_docstring_fixture(root):
    script = root / "demo_workspace" / "scripts" / "cases.py"
    script.parent.mkdir(parents=True)
    script.write_text(
        "\n".join(
            [
                '\"\"\"π first\"\"\"',
                "",
                "'''second'''",
                '\"\"\"third\"\"\"',
                'assigned = "ordinary string"',
                '"ordinary expression"',
                '\"\"\"after ordinary expression\"\"\"',
                "separator_one = 1",
                '\"\"\"before comment\"\"\"',
                "# comments are not whitespace",
                '\"\"\"after comment\"\"\"',
                "separator_two = 2",
                '\"\"\"inline one\"\"\"; \"\"\"inline two\"\"\"',
                "def function():",
                '    \"\"\"nested one\"\"\"',
                '    \"\"\"nested two\"\"\"',
                "class Example:",
                '    \"\"\"nested class one\"\"\"',
                '    \"\"\"nested class two\"\"\"',
                "",
            ]
        )
    )
    return script


def test_docstrings_reports_only_adjacent_top_level_triple_quoted_blocks(tmp_path):
    _write_docstring_fixture(tmp_path)

    result = _run(["docstrings", "--json"], tmp_path)

    assert result.returncode == 0, result.stderr
    row = json.loads(result.stdout)["row"]
    assert row["kind"] == "finding"
    assert row["status"] == "finding"
    assert row["count"] == 2
    assert row["delegate"] == "/refactor"
    assert row["parse_errors"] == []
    assert [
        (finding["first_end_line"], finding["second_line"])
        for finding in row["findings"]
    ] == [(1, 3), (3, 4)]


def test_docstrings_includes_root_level_entry_scripts(tmp_path):
    scripts = tmp_path / "demo_workspace" / "scripts"
    scripts.mkdir(parents=True)
    entry_script = tmp_path / "demo_workspace" / "start_here.py"
    entry_script.write_text('"""first"""\n\n"""second"""\n')

    result = _run(["docstrings", "--json"], tmp_path)

    assert result.returncode == 0, result.stderr
    row = json.loads(result.stdout)["row"]
    assert row["count"] == 1
    assert row["findings"][0]["file"] == "start_here.py"
    assert row["findings"][0]["first_end_line"] == 1
    assert row["findings"][0]["second_line"] == 3


def test_docstrings_human_output_includes_exact_locations(tmp_path):
    _write_docstring_fixture(tmp_path)

    result = _run(["docstrings"], tmp_path)

    assert result.returncode == 0, result.stderr
    assert "2 adjacent documentation boundaries in 1 file" in result.stdout
    assert "demo_workspace/scripts/cases.py:1 -> 3" in result.stdout
    assert "demo_workspace/scripts/cases.py:3 -> 4" in result.stdout
    assert "route the mechanical merges to /refactor" in result.stdout


def test_default_json_includes_docstring_finding_locations(tmp_path):
    _write_docstring_fixture(tmp_path)

    result = _run(["--json"], tmp_path)

    assert result.returncode == 0, result.stderr
    rows = {row["mode"]: row for row in json.loads(result.stdout)["rows"]}
    assert rows["docstrings"]["count"] == 2
    assert len(rows["docstrings"]["findings"]) == 2
    # docstrings/refs/optdeps/extras discover their own targets by walking the
    # root, so they can legitimately find material the body map never names
    # (this root holds no body-map repo). Suppressing them alongside the
    # repo-array modes would hide real findings.
    assert rows["docstrings"]["status"] != "unscanned"


def test_default_human_worklist_ranks_docstring_findings(tmp_path):
    _write_docstring_fixture(tmp_path)

    result = _run([], tmp_path)

    assert result.returncode == 0, result.stderr
    assert "docstrings 2 findings" in result.stdout
    assert "Recommended next: hygiene docstrings (2 items)" in result.stdout
    assert "route exact findings to /refactor" in result.stdout


def test_docstrings_parse_errors_keep_json_valid_and_mark_scan_partial(tmp_path):
    script = tmp_path / "HowToBroken" / "scripts" / "broken.py"
    script.parent.mkdir(parents=True)
    script.write_text("if True print('broken')\n")

    result = _run(["docstrings", "--json"], tmp_path)

    assert result.returncode == 0, result.stderr
    row = json.loads(result.stdout)["row"]
    assert row["status"] == "partial"
    assert row["count"] == 0
    assert row["findings"] == []
    assert row["parse_errors"][0]["repo"] == "HowToBroken"
    assert row["parse_errors"][0]["file"] == "scripts/broken.py"


def test_packaging_finds_only_ignored_untracked_root_products(tmp_path):
    galaxy = tmp_path / "PyAutoGalaxy"
    _init_git_repo(galaxy)
    (galaxy / ".gitignore").write_text("*.egg-info/\nbuild/\n")
    (galaxy / "autogalaxy.egg-info").mkdir()
    (galaxy / "build").mkdir()
    (galaxy / "src" / "build").mkdir(parents=True)  # nested: out of scope

    fit = tmp_path / "PyAutoFit"
    _init_git_repo(fit)
    (fit / ".gitignore").write_text("build/\n")
    (fit / "build").mkdir()
    (fit / "build" / "tracked.txt").write_text("keep")
    subprocess.run(
        ["git", "-C", str(fit), "add", "-f", "build/tracked.txt"], check=True
    )

    array = tmp_path / "PyAutoArray"
    _init_git_repo(array)
    (array / "autoarray.egg-info").mkdir()  # not ignored: out of scope

    r = _run(["packaging", "--json"], tmp_path)
    assert r.returncode == 0, r.stderr
    row = json.loads(r.stdout)["row"]
    assert row["count"] == 2
    assert "PyAutoGalaxy:2" in row["summary"]
    assert "PyAutoFit" not in row["summary"]


def test_tidy_emits_an_async_condemn_plan(tmp_path):
    # tidy drives PyAutoGut: with an empty root there are no candidates, but the
    # plan's structure (the condemn contract) is asserted.
    r = _run(["tidy", "--json"], tmp_path)
    assert r.returncode == 0, r.stderr
    doc = json.loads(r.stdout)
    assert doc["decision"] == "HygieneDecision"
    assert doc["mode"] == "tidy" and doc["action"] == "condemn"
    assert doc["candidates"] == []
    assert "transit_days" in doc and "sweep_after" in doc


def test_tidy_prescan_counts_gone_upstream_refs(tmp_path):
    # Regression for #205: the counter used `git branch -vv | grep -c '[gone]'`,
    # but porcelain prints the upstream as `[origin/<branch>: gone]`, never the
    # bare `[gone]`, so the count was 0 unconditionally. The fixture is chosen
    # to HAVE a gone ref — a green run on a tree with zero proves nothing.
    fit = tmp_path / "PyAutoFit"
    _init_git_repo(fit)
    git = ["git", "-C", str(fit), "-c", "user.email=t@t", "-c", "user.name=t"]
    subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "init"], check=True)
    # A branch whose configured upstream no longer exists on the remote — the
    # `[gone]` state, without needing a live remote to push to and prune from.
    subprocess.run([*git, "branch", "doomed"], check=True)
    subprocess.run([*git, "remote", "add", "origin", str(tmp_path / "gone.git")], check=True)
    subprocess.run([*git, "config", "branch.doomed.remote", "origin"], check=True)
    subprocess.run([*git, "config", "branch.doomed.merge", "refs/heads/doomed"], check=True)

    r = _run(["--json"], tmp_path)
    assert r.returncode == 0, r.stderr
    tidy = next(row for row in json.loads(r.stdout)["rows"] if row["mode"] == "tidy")
    # doomed is both the 1 stale branch and the 1 [gone] ref; the default
    # branch is excluded from the stale count and has no upstream.
    assert "1 [gone] refs" in tidy["summary"], tidy["summary"]
    assert tidy["count"] == 2, tidy


def test_sweep_classifies_manifest_entries_by_transit_clock(tmp_path):
    mind = tmp_path / "PyAutoMind"
    mind.mkdir()
    (mind / "condemned.md").write_text(
        "# Condemned material\n"
        "## due-one\n- type: branch\n- locator: feature/old\n- sweep-after: 2000-01-01\n"
        "## pending-one\n- type: stash\n- locator: stash@{0}\n- sweep-after: 2999-12-31\n"
        "<!-- ## ignored\n- type: branch\n- locator: feature/example -->\n"
    )
    r = _run(["sweep", "--json"], tmp_path, extra={"PYAUTO_MIND": str(mind)})
    assert r.returncode == 0, r.stderr
    doc = json.loads(r.stdout)
    assert doc["total"] == 2  # the HTML-commented example is excluded
    assert [e["name"] for e in doc["due"]] == ["due-one"]
    assert [e["name"] for e in doc["pending"]] == ["pending-one"]


def _no_heart(tmp_path):
    # Point HEART_STATE_DIR at an empty dir so perf falls back to its own
    # subprocess timing instead of reading a real ~/.pyauto-heart import_time leg.
    return str(tmp_path / "noheart")


def test_perf_times_imports_in_a_subprocess(tmp_path):
    # Fast stdlib modules keep the test hermetic + quick; the point is the row
    # shape, not the science libs (which need the PyAuto venv).
    r = _run(["perf", "--json"], tmp_path,
             extra={"HYGIENE_PERF_LIBS": "sys json", "HEART_STATE_DIR": _no_heart(tmp_path)})
    assert r.returncode == 0, r.stderr
    row = json.loads(r.stdout)["row"]
    assert row["mode"] == "perf"
    assert row["kind"] == "timing"
    assert row["delegate"] == "/refactor"
    assert row["status"] in {"clean", "timing"}  # sys/json import well under threshold


def test_perf_advisory_when_nothing_importable(tmp_path):
    r = _run(["perf", "--json"], tmp_path,
             extra={"HYGIENE_PERF_LIBS": "nope_not_a_module_xyz", "HEART_STATE_DIR": _no_heart(tmp_path)})
    assert r.returncode == 0, r.stderr
    row = json.loads(r.stdout)["row"]
    assert row["status"] == "advisory" and row["count"] is None


def test_perf_prefers_heart_timing_legs_when_present(tmp_path):
    # When a Heart dev-loop timing leg has produced a reading, perf surfaces the
    # tracked baseline/regression view instead of its own one-shot timing.
    heart = tmp_path / "heart"
    heart.mkdir()
    (heart / "import_time.json").write_text(json.dumps({"red_count": 1, "yellow_count": 1}))
    r = _run(["perf", "--json"], tmp_path, extra={"HEART_STATE_DIR": str(heart)})
    assert r.returncode == 0, r.stderr
    row = json.loads(r.stdout)["row"]
    assert row["mode"] == "perf" and row["kind"] == "timing"
    assert row["count"] == 2  # red + yellow regressions
    assert "import_time" in row["summary"]


def test_perf_aggregates_multiple_heart_timing_legs(tmp_path):
    heart = tmp_path / "heart"
    heart.mkdir()
    (heart / "import_time.json").write_text(json.dumps({"red_count": 1, "yellow_count": 1}))
    (heart / "unit_test_timing.json").write_text(json.dumps({"red_count": 2, "yellow_count": 0}))
    r = _run(["perf", "--json"], tmp_path, extra={"HEART_STATE_DIR": str(heart)})
    row = json.loads(r.stdout)["row"]
    assert row["count"] == 4  # 2 + 2 regressions across both legs
    assert "import_time" in row["summary"] and "unit_test_timing" in row["summary"]


def test_unknown_mode_exits_2(tmp_path):
    r = _run(["bogus"], tmp_path)
    assert r.returncode == 2
    assert "unknown argument" in r.stderr


def test_profile_missing_script_exits_2(tmp_path):
    r = _run(["perf", "--profile", str(tmp_path / "nope.py")], tmp_path)
    assert r.returncode == 2


def test_profile_needs_a_script_arg(tmp_path):
    r = _run(["perf", "--profile"], tmp_path)
    assert r.returncode == 2


def test_profile_ranks_nonlikelihood_and_excludes_likelihood(tmp_path):
    # A real cProfile run of a tiny normal-mode script: the likelihood entry
    # point must be excluded; the ordinary hot function must be surfaced.
    script = tmp_path / "prof_target.py"
    script.write_text(_PROFILE_TARGET)
    r = _run(["perf", "--profile", str(script), "--json"], tmp_path,
             extra={"HYGIENE_PYTHON": sys.executable})
    assert r.returncode == 0, r.stderr
    doc = json.loads(r.stdout)
    assert doc["mode"] == "perf-profile" and doc["delegate"] == "/refactor"
    names = [c["function"] for c in doc["candidates"]]
    assert "my_hot_function" in names
    assert "log_likelihood_function" not in names


def _load_config_helper():
    return load_module("_hygiene_config", "agents/conductors/hygiene/_hygiene_config.py",
                       register=False)


def test_config_helper_recursive_key_diff(tmp_path):
    cfg = _load_config_helper()  # skips (SystemExit) if PyYAML absent
    import yaml
    lib = tmp_path / "lib" / "config"; ws = tmp_path / "ws" / "config"
    lib.mkdir(parents=True); ws.mkdir(parents=True)
    # library adds a nested key + a top-level key the workspace lacks.
    (lib / "general.yaml").write_text(yaml.safe_dump(
        {"a": {"x": 1, "y": 2}, "b": 3, "c": 4}))
    (ws / "general.yaml").write_text(yaml.safe_dump(
        {"a": {"x": 1}, "b": 3}))  # missing a.y and c
    total, detail = cfg.diff(str(tmp_path), pairs=[("lib/config", "ws/config")])
    assert total == 2  # 'a.y' and 'c'


def test_config_diff_reads_sub_folders_but_not_build(tmp_path):
    """A key missing from `config/visualize/` or `config/priors/` was never reported:
    only the files directly in `config/` were compared."""
    cfg = _load_config_helper()
    _fake_library(tmp_path, {
        "visualize/general.yaml": {"general": {"backend": 1, "dpi": 2}},
        "priors/model.yaml": {"Model": {"x": {"type": 1}, "y": {"type": 1}}},
        "priors/not_copied.yaml": {"Other": {"x": 1}},
        "build/env.yaml": {"a": 1},
    })
    _fake_workspace(tmp_path, "autofit_workspace", {
        "visualize/general.yaml": {"general": {"backend": 1}},
        "priors/model.yaml": {"Model": {"x": {"type": 2}}, "Mine": {"z": 1}},
        "build/env.yaml": {},
    })
    records = cfg.diff_detail(str(tmp_path))
    assert records == [
        ("autofit_workspace", "priors/model.yaml", ["Model.y", "Model.y.type"]),
        ("autofit_workspace", "visualize/general.yaml", ["general.dpi"])]
    assert [f.file for f in cfg.findings(records, [])] == [
        "config/priors/model.yaml", "config/priors/model.yaml", "config/visualize/general.yaml"]


def test_config_diff_compares_lens_priors_with_the_ones_of_the_galaxy_library(tmp_path):
    """PyAutoLens ships no priors: its workspace copies those of PyAutoGalaxy. Only the
    priors are compared with that library, not its other files."""
    import yaml
    cfg = _load_config_helper()
    for rel, data in {
        "PyAutoLens/autolens/config/general.yaml": {"a": 1},
        "PyAutoGalaxy/autogalaxy/config/general.yaml": {"a": 1, "galaxy_only": 1},
        "PyAutoGalaxy/autogalaxy/config/priors/mass/sie.yaml": {"Sie": {"x": 1, "y": 1}},
        "autolens_workspace/config/general.yaml": {"a": 1},
        "autolens_workspace/config/priors/mass/sie.yaml": {"Sie": {"x": 1}},
    }.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(yaml.safe_dump(data))
    assert cfg.diff_detail(str(tmp_path)) == [
        ("autolens_workspace", "priors/mass/sie.yaml", ["Sie.y"])]


def _body_map(root, *repos):
    """A Mind under `root` whose map declares `(name, family, category)` repos."""
    mind = root / "PyAutoMind"
    mind.mkdir(parents=True, exist_ok=True)
    (mind / "repos.yaml").write_text("repos:\n  PyAutoMind:\n    category: organ\n" + "".join(
        f"  {name}:\n    path: {family}/{name}\n    category: {category}\n"
        for name, family, category in repos))


def test_config_diff_compares_every_workspace_and_course_of_the_body_map(tmp_path):
    """Only three workspaces were compared. A course, or the workspace of another
    library, was not, and nothing said so."""
    cfg = _load_config_helper()
    _body_map(tmp_path, ("PyAutoFit", "fit", "library"), ("FitCourse", "fit", "howto"),
              ("fit_examples", "fit", "workspace"), ("fit_examples_test", "fit", "workspace_test"),
              ("gears_workspace", "gears", "workspace"))
    _fake_library(tmp_path, {"general.yaml": {"a": 1, "b": 2}})
    for name in ("FitCourse", "fit_examples", "fit_examples_test", "gears_workspace"):
        _fake_workspace(tmp_path, name, {"general.yaml": {"a": 1}})
    assert cfg.diff(str(tmp_path)) == (2, ["FitCourse:1", "fit_examples:1"])
    missing = cfg.json_row(str(tmp_path))["not_scanned"]
    assert "PyAutoMind" not in missing and "FitCourse" not in missing


def _fake_library(root, files):
    """Write a fake PyAutoFit library config tree under `root`; `files` maps a
    config-relative path to a trivial mapping."""
    import yaml
    for rel, data in files.items():
        p = root / "PyAutoFit" / "autofit" / "config" / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(yaml.safe_dump(data))


def _fake_workspace(root, name, files):
    import yaml
    for rel, data in files.items():
        p = root / name / "config" / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(yaml.safe_dump(data))


def test_orphan_files_flags_unmirrored_and_suppresses_owned(tmp_path):
    """The core reachability contract: a workspace config file with no library
    counterpart is an orphan (flagged), UNLESS it lives under an owned subtree
    (build/, priors/). This is the grids.yaml / non_linear regression: the
    library ships non_linear/GridSearch.yaml (kept) but not nest.yaml (flagged).
    """
    cfg = _load_config_helper()
    _fake_library(tmp_path, {
        "general.yaml": {"a": 1},
        "non_linear/GridSearch.yaml": {"grid": 1},  # the LIVE non_linear file
    })
    _fake_workspace(tmp_path, "some_workspace", {
        "general.yaml": {"a": 1},                    # shared -> this IS a mirror
        "grids.yaml": {"radial_minimum": 1},         # orphan  -> FLAG (the 2025 bug)
        "non_linear/nest.yaml": {"Nautilus": 1},     # orphan  -> FLAG (dead)
        "non_linear/GridSearch.yaml": {"grid": 1},   # mirrored -> keep (live)
        "build/env_vars.yaml": {"X": 1},             # owned by Hands -> suppress
        "priors/MyClass.yaml": {"p": 1},             # user class prior -> suppress
    })
    total, detail = cfg.orphan_files(str(tmp_path))
    assert total == 2, detail                        # grids.yaml + non_linear/nest.yaml
    assert detail == ["some_workspace:2"]


def test_orphan_files_skips_non_mirror_repos(tmp_path):
    """A repo whose config/ shares nothing with the library set (an organ repo
    like Brain/Heart with its own config) is not a mirror and is not scanned —
    so its own files are never mis-flagged as orphans."""
    cfg = _load_config_helper()
    _fake_library(tmp_path, {"general.yaml": {"a": 1}})
    _fake_workspace(tmp_path, "some_organ", {
        "policy.yaml": {"own": 1},     # nothing shared with the library set
        "internal.yaml": {"own": 2},
    })
    total, detail = cfg.orphan_files(str(tmp_path))
    assert total == 0 and detail == []


# --- config --detail: the routable view of both signals. ----------------------
# The count alone cannot be routed to /refactor — these lock the fact that the
# key paths and orphan paths are printed, AND that asking for them never moves
# the default `count|summary` line the conductor's summary table parses.

CONFIG_HELPER = (
    BRAIN_HOME / "agents" / "conductors" / "hygiene" / "_hygiene_config.py"
)


def _run_config_helper(root, *args):
    _load_config_helper()  # skips (SystemExit) if PyYAML absent
    return subprocess.run(
        [sys.executable, str(CONFIG_HELPER), "--root", str(root), *args],
        capture_output=True, text=True,
    )


def _drifted_pair(root):
    """A real PAIRS pair (PyAutoFit <-> autofit_workspace) with nested and
    top-level key drift across two config files."""
    _fake_library(root, {
        "general.yaml": {"output": {"search_internal": 1}, "keep": 2},
        "logging.yaml": {"total_files_open": 1},
    })
    _fake_workspace(root, "autofit_workspace", {
        "general.yaml": {"output": {}, "keep": 2},   # missing output.search_internal
        "logging.yaml": {},                          # missing total_files_open
    })


def test_config_detail_groups_drifted_keys_under_the_file_missing_them(tmp_path):
    _drifted_pair(tmp_path)
    r = _run_config_helper(tmp_path, "--detail")
    assert r.returncode == 0, r.stderr
    # The key paths themselves — the thing the count could not hand over.
    assert "- output.search_internal" in r.stdout
    assert "- total_files_open" in r.stdout
    # ...each under the workspace file it is absent from, not a flat list.
    general = r.stdout.index("autofit_workspace/config/general.yaml")
    logging_ = r.stdout.index("autofit_workspace/config/logging.yaml")
    assert general < r.stdout.index("- output.search_internal") < logging_
    assert logging_ < r.stdout.index("- total_files_open")


def test_config_detail_groups_orphan_files_under_their_repo(tmp_path):
    """The orphan signal gets the same treatment, owner suppression intact."""
    _fake_library(tmp_path, {
        "general.yaml": {"a": 1},
        "non_linear/GridSearch.yaml": {"grid": 1},
    })
    _fake_workspace(tmp_path, "some_workspace", {
        "general.yaml": {"a": 1},                    # shared -> this IS a mirror
        "grids.yaml": {"radial_minimum": 1},         # orphan -> named
        "non_linear/nest.yaml": {"Nautilus": 1},     # orphan -> named
        "non_linear/GridSearch.yaml": {"grid": 1},   # mirrored -> absent
        "build/env_vars.yaml": {"X": 1},             # owned -> suppressed
    })
    r = _run_config_helper(tmp_path, "--detail")
    assert r.returncode == 0, r.stderr
    repo = r.stdout.index("some_workspace/config")
    assert repo < r.stdout.index("- grids.yaml")
    assert repo < r.stdout.index("- non_linear/nest.yaml")
    assert "GridSearch.yaml" not in r.stdout   # has a library counterpart
    assert "env_vars.yaml" not in r.stdout     # ORPHAN_OWNERS suppression


def test_config_default_output_is_still_one_count_summary_line(tmp_path):
    """The regression guard: `prescan_config` parses `${out%%|*}`, so adding
    --detail must not add a line, a prefix, or a newline to the default."""
    _drifted_pair(tmp_path)
    r = _run_config_helper(tmp_path)
    assert r.returncode == 0, r.stderr
    assert r.stdout.splitlines() == [
        "2|2 library config keys absent downstream (review/mirror): "
        "autofit_workspace:2"
    ]


def test_config_detail_on_a_clean_tree_reports_in_sync_and_lists_nothing(tmp_path):
    r = _run_config_helper(tmp_path, "--detail")
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "config in sync (no key drift or orphan files)"


def test_hygiene_config_mode_hands_over_the_drifted_key_paths(tmp_path):
    """The whole point: `hygiene config` must surface routable findings, not a
    tally the operator has to re-derive by importing the module."""
    _load_config_helper()  # skips (SystemExit) if PyYAML absent
    _drifted_pair(tmp_path)
    r = _run(["config"], tmp_path)
    assert r.returncode == 0, r.stderr
    assert "output.search_internal" in r.stdout
    assert "total_files_open" in r.stdout
    assert "/refactor" in r.stdout


def test_hygiene_config_json_row_lists_findings_not_the_summary(tmp_path):
    """The machine row carries the drifted keys as findings; the summary stays
    the count sentence."""
    _load_config_helper()  # skips (SystemExit) if PyYAML absent
    _drifted_pair(tmp_path)
    r = _run(["config", "--json"], tmp_path)
    assert r.returncode == 0, r.stderr
    row = json.loads(r.stdout)["row"]
    assert row["mode"] == "config" and row["kind"] == "finding"
    assert row["count"] == 2 and row["status"] == "finding"
    assert "output.search_internal" not in row["summary"]


def test_help_lists_the_usage_block(tmp_path):
    r = _run(["--help"], tmp_path)
    assert r.returncode == 0
    assert "hygiene.sh" in r.stdout
    assert "--json" in r.stdout


def _write_optdeps_fixture(root):
    """
    A workspace with one script of each interesting kind:

      unguarded.py   smoke-listed, constructs a gated API, no guard  -> FLAG
      guarded.py     smoke-listed, constructs it, has the guard      -> clean
      loose.py       NOT smoke-listed, constructs it, no guard       -> ignored
      prose.py       smoke-listed, names it only in a doc block      -> ignored
    """
    ws = root / "autolens_workspace"
    (ws / "scripts").mkdir(parents=True)
    (ws / ".git").mkdir()
    (ws / "smoke_tests.txt").write_text("unguarded.py\nguarded.py\nprose.py\n")

    (ws / "scripts" / "unguarded.py").write_text(
        "import autolens as al\n"
        "d = al.Interferometer.from_fits(transformer_class=al.TransformerNUFFT)\n"
    )
    (ws / "scripts" / "guarded.py").write_text(
        "import importlib.util, sys\n"
        'if importlib.util.find_spec("nufftax") is None:\n'
        '    print("Skipping"); sys.exit(0)\n'
        "import autolens as al\n"
        "d = al.Interferometer.from_fits(transformer_class=al.TransformerNUFFT)\n"
    )
    (ws / "scripts" / "loose.py").write_text(
        "import autolens as al\nx = al.TransformerNUFFT\n"
    )
    (ws / "scripts" / "prose.py").write_text(
        '"""\nWe describe TransformerNUFFT here but never build it.\n"""\nx = 1\n'
    )
    return ws


def test_optdeps_flags_only_the_unguarded_smoke_listed_script(tmp_path):
    _write_optdeps_fixture(tmp_path)

    result = _run(["optdeps", "--json"], tmp_path)

    assert result.returncode == 0, result.stderr
    row = json.loads(result.stdout)["row"]
    assert row["count"] == 1
    assert row["mode"] == "optdeps" and row["kind"] == "finding"
    assert [f["script"] for f in row["findings"]] == ["unguarded.py"]
    assert row["findings"][0]["dependency"] == "nufftax"


def test_optdeps_is_clean_when_every_smoke_listed_script_is_guarded(tmp_path):
    ws = _write_optdeps_fixture(tmp_path)
    (ws / "smoke_tests.txt").write_text("guarded.py\nprose.py\n")

    result = _run(["optdeps", "--json"], tmp_path)

    assert result.returncode == 0, result.stderr
    row = json.loads(result.stdout)["row"]
    assert row["count"] == 0 and row["status"] == "clean"


_SMOKE_WORKFLOW = """\
jobs:
  run_scripts:
    steps:
      - name: "Install third-party deps (libs run from source) [mode=smoke]"
        if: needs.find_scripts.outputs.mode == 'smoke'
        run: |
          pip install "top-layer[optional]"
{extra_installs}\
      - name: "Install TestPyPI wheels [mode=release]"
        if: needs.find_scripts.outputs.mode == 'release'
        run: |
          pip install \\
            "base-layer[optional]==$V" \\
            "mid-layer[optional]==$V" \\
            "top-layer[optional]==$V"
"""

# Keyed by CHECKOUT DIRECTORY, deliberately named nothing like the distribution
# each one declares: the scan derives its library set from the [mode=release]
# install step above and resolves each name through `project.name`, so a folder
# name must not be able to influence the result. (Instance-free by the same
# rule the tenant firewall applies to organ code.)
_PYPROJECTS = {
    # the base layer; its [jax] extra is what the chain reaches.
    "checkout_a": """\
[project]
name = "base-layer"
dependencies = []
[project.optional-dependencies]
jax = ["jax>=0.7"]
optional = ["base-layer[jax]", "astropy>=5.0"]
""",
    # mid-layer declares an optional dep NO sibling's chain reaches — the drift.
    "checkout_b": """\
[project]
name = "mid-layer"
dependencies = ["base-layer"]
[project.optional-dependencies]
jax = ["base-layer[jax]"]
optional = ["mid-layer[jax]", "numba", "tfp-nightly==0.26.0.dev1"]
""",
    # top-layer[optional] chains to top-layer[jax] -> base-layer[jax]; it never
    # reaches mid-layer[optional], which is the whole point of the scan.
    "checkout_c": """\
[project]
name = "top-layer"
dependencies = ["mid-layer", "base-layer"]
[project.optional-dependencies]
jax = ["base-layer[jax]"]
optional = ["top-layer[jax]", "numba", "astropy>=5.0"]
""",
}


def _write_extras_fixture(root, extra_installs=""):
    """Library checkouts + a PyAutoHeart workflow whose smoke leg under-installs.

    `numba` is reachable from `top-layer[optional]`. `astropy` is declared
    optional by TWO libraries — base-layer (not reached) and top-layer (reached)
    — so it must NOT be flagged; only a dependency no reached extra supplies is
    drift. `tfp-nightly` is declared ONLY by `mid-layer[optional]`, which the
    chain never reaches -> FLAG.
    """
    for repo, body in _PYPROJECTS.items():
        (root / repo).mkdir(parents=True, exist_ok=True)
        (root / repo / "pyproject.toml").write_text(body)

    workflow = root / "PyAutoHeart" / ".github" / "workflows"
    workflow.mkdir(parents=True, exist_ok=True)
    (workflow / "workspace-validation.yml").write_text(
        _SMOKE_WORKFLOW.format(extra_installs=extra_installs)
    )
    return root


def test_extras_flags_an_optional_dep_the_smoke_leg_never_installs(tmp_path):
    _write_extras_fixture(tmp_path)

    result = _run(["extras", "--json"], tmp_path)

    assert result.returncode == 0, result.stderr
    row = json.loads(result.stdout)["row"]
    assert row["count"] == 1
    assert row["mode"] == "extras" and row["kind"] == "finding"
    assert row["delegate"] == "/bug"
    finding = row["findings"][0]
    assert finding["dependency"] == "tfp-nightly"
    assert finding["declared_by"] == ["mid-layer[optional]"]
    # Named by the CHECKOUT the distribution was resolved to, not by any
    # assumption about what that folder is called.
    assert finding["repos"] == ["checkout_b"]


def test_extras_resolves_libraries_by_distribution_not_by_folder(tmp_path):
    # A checkout the [mode=release] step never installs is NOT a library, so its
    # unreachable optional dep is none of this scan's business — even though it
    # sits beside the real ones and declares the same shape of extra.
    _write_extras_fixture(tmp_path)
    outsider = tmp_path / "checkout_z"
    outsider.mkdir()
    (outsider / "pyproject.toml").write_text(
        '[project]\nname = "not-a-library"\ndependencies = []\n'
        '[project.optional-dependencies]\noptional = ["never-installed-pkg"]\n'
    )

    result = _run(["extras", "--json"], tmp_path)

    row = json.loads(result.stdout)["row"]
    assert [f["dependency"] for f in row["findings"]] == ["tfp-nightly"]


def test_extras_is_clean_once_the_declaring_extra_is_installed(tmp_path):
    # The house fix: install the declaring library's whole [optional] extra.
    _write_extras_fixture(
        tmp_path, extra_installs='          pip install "mid-layer[optional]"\n'
    )

    result = _run(["extras", "--json"], tmp_path)

    assert result.returncode == 0, result.stderr
    row = json.loads(result.stdout)["row"]
    assert row["count"] == 0 and row["status"] == "clean"


def test_extras_is_clean_when_the_single_package_is_pinned_directly(tmp_path):
    # Pinning the one package also closes it (it just does not self-heal).
    _write_extras_fixture(
        tmp_path,
        extra_installs='          pip install "tfp-nightly==0.26.0.dev1"\n',
    )

    result = _run(["extras", "--json"], tmp_path)

    row = json.loads(result.stdout)["row"]
    assert row["count"] == 0 and row["status"] == "clean"


def test_extras_reports_not_scannable_without_the_workflow(tmp_path):
    # Library checkouts but no PyAutoHeart workflow: report nothing rather than
    # inventing findings — an absent workflow is not exposure drift.
    for repo, body in _PYPROJECTS.items():
        (tmp_path / repo).mkdir(parents=True, exist_ok=True)
        (tmp_path / repo / "pyproject.toml").write_text(body)

    result = _run(["extras", "--json"], tmp_path)

    row = json.loads(result.stdout)["row"]
    assert row["count"] == 0 and row["status"] == "clean"
    assert "not scannable" in row["summary"]


@pytest.mark.parametrize("fixture,row,route", [
    pytest.param(_write_optdeps_fixture, "optdeps   1 findings",
                 "route exact findings to /refactor", id="optdeps"),
    pytest.param(_write_extras_fixture, "extras    1 findings",
                 "route the missing installs to /bug", id="extras"),
])
def test_findings_reach_the_default_worklist(tmp_path, fixture, row, route):
    fixture(tmp_path)

    result = _run([], tmp_path)

    assert result.returncode == 0, result.stderr
    assert row in result.stdout
    assert route in result.stdout


def _write_refs_fixture(root):
    """A workspace whose READMEs drift from its real tree.

    Real layout: scripts/{imaging/{data_preparation/,features/},guides/advanced/}
    plus config/{general.yaml,priors/}.
    """
    workspace = root / "demo_workspace"
    for folder in (
        "scripts/imaging/data_preparation",
        "scripts/imaging/features",
        "scripts/guides/advanced",
        "config/priors",
    ):
        (workspace / folder).mkdir(parents=True)
    (workspace / "scripts/imaging/modeling.py").write_text("x = 1\n")
    (workspace / "config/general.yaml").write_text("a: 1\n")

    # Root README: a structure list whose quorum holds, with two dead entries.
    (workspace / "README.md").write_text(
        "\n".join(
            [
                "# Demo",
                "",
                "- `scripts`: example scripts.",
                "- `config`: configuration files.",
                "- `slam_pipeline`: the SLaM pipelines.",
                "",
            ]
        )
    )
    # A parameter glossary — nothing resolves, so the whole block is skipped.
    (workspace / "scripts/imaging/README.md").write_text(
        "\n".join(
            [
                "- `intensity`: the brightness of the profile.",
                "- `effective_radius`: the half-light radius.",
                "- `sersic_index`: the concentration.",
                "",
            ]
        )
    )
    # Reversed relative path + a typo'd leading segment; `modeling` resolves via
    # the dropped-extension rule, and `bulge/disk` is prose, not a path.
    (workspace / "scripts/guides/advanced/README.md").write_text(
        "\n".join(
            [
                "The `data_preparation/imaging` folder prepares data.",
                "The `guide/advanced` folder holds guides.",
                "See `imaging/modeling` for the workflow.",
                "A `bulge/disk` decomposition is standard.",
                "Results land in `/hpc/data/username/output` on the cluster.",
                "",
            ]
        )
    )
    # Config inventory listing YAML that is no longer shipped.
    (workspace / "config/README.md").write_text(
        "\n".join(
            [
                "- `general.yaml`: general settings.",
                "- `mcmc.yaml`: MCMC settings.",
                "",
            ]
        )
    )
    return workspace


def _refs_row(tmp_path):
    result = _run(["refs", "--json"], tmp_path)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)["row"]


def test_refs_reports_dead_structure_list_entries(tmp_path):
    _write_refs_fixture(tmp_path)

    found = {(f["file"], f["reference"]) for f in _refs_row(tmp_path)["findings"]}

    # `slam_pipeline` is dead; `scripts`/`config` resolve and form the quorum
    # that proves this block is a structure list rather than prose.
    assert ("README.md", "slam_pipeline") in found


def test_refs_skips_bullet_lists_that_are_not_structure_lists(tmp_path):
    _write_refs_fixture(tmp_path)

    found = {f["reference"] for f in _refs_row(tmp_path)["findings"]}

    # A parameter glossary: no name resolves, so the quorum is never met and the
    # whole block is skipped rather than reported as three dead references.
    assert {"intensity", "effective_radius", "sersic_index"}.isdisjoint(found)


def test_refs_reports_config_yaml_that_is_no_longer_shipped(tmp_path):
    _write_refs_fixture(tmp_path)

    found = {(f["file"], f["reference"]) for f in _refs_row(tmp_path)["findings"]}

    # An extension-bearing name bypasses the quorum — one dead entry beside one
    # live one is still a finding.
    assert ("config/README.md", "mcmc.yaml") in found
    assert ("config/README.md", "general.yaml") not in found


def test_refs_reports_slashless_directory_paths(tmp_path):
    _write_refs_fixture(tmp_path)

    found = {f["reference"] for f in _refs_row(tmp_path)["findings"]}

    # Reversed order (real path is imaging/data_preparation) and a typo'd head.
    assert "data_preparation/imaging" in found
    assert "guide/advanced" in found


def test_refs_suppresses_prose_slashes_and_absolute_paths(tmp_path):
    _write_refs_fixture(tmp_path)

    found = {f["reference"] for f in _refs_row(tmp_path)["findings"]}

    # `bulge/disk` is prose shorthand, not a path; an absolute cluster path can
    # never resolve against a checkout; `imaging/modeling` resolves through the
    # dropped-extension rule (the file is modeling.py).
    assert "bulge/disk" not in found
    assert "/hpc/data/username/output" not in found
    assert "imaging/modeling" not in found


def test_refs_resolves_dot_directory_references(tmp_path):
    workspace = tmp_path / "demo_workspace"
    (workspace / "scripts").mkdir(parents=True)
    (workspace / ".claude" / "skills").mkdir(parents=True)
    # `.github/` exists but holds no `workflows/`, so the reference below is
    # anchored (the guard will judge it) yet genuinely dead.
    (workspace / ".github").mkdir()
    (workspace / "README.md").write_text(
        "\n".join(
            [
                "- `scripts`: example scripts.",
                "See `.claude/skills` for agent skills and `.github/workflows` for CI.",
                "",
            ]
        )
    )

    found = {f["reference"] for f in _refs_row(tmp_path)["findings"]}

    # A leading dot must survive prefix-stripping. Before the fix, `lstrip("./")`
    # ate it: `.claude/skills` became `claude/skills` and was reported dead even
    # though it exists, and `.github/workflows` was reported under a mangled name.
    assert ".claude/skills" not in found
    assert ".github/workflows" in found
    assert "github/workflows" not in found
    assert "claude/skills" not in found


def test_refs_findings_reach_the_default_worklist(tmp_path):
    _write_refs_fixture(tmp_path)

    result = _run(["--json"], tmp_path)

    assert result.returncode == 0, result.stderr
    rows = {row["mode"]: row for row in json.loads(result.stdout)["rows"]}
    assert rows["refs"]["count"] == len(_refs_row(tmp_path)["findings"]) > 0


def _init_git_repo_with_branch(path, branch, default="main"):
    """A checkout whose HEAD is `branch`, cut from an unpushed `default`.

    Mirrors the state every agent session starts in: the working branch exists
    locally, shares its tip with the default branch, and has no commits of its
    own yet.
    """
    _init_git_repo(path)
    run = lambda *a: subprocess.run(  # noqa: E731
        ["git", "-C", str(path), *a], check=True, capture_output=True
    )
    run("config", "user.email", "t@example.com")
    run("config", "user.name", "t")
    run("checkout", "-q", "-b", default)
    (path / "f.txt").write_text("x\n")
    run("add", "f.txt")
    run("commit", "-q", "-m", "base")
    run("checkout", "-q", "-b", branch)


def test_tidy_never_condemns_the_checked_out_branch(tmp_path):
    # Regression: a freshly cut agent branch is an ancestor of the default
    # branch until its first commit, so it reads merged=yes. Without a HEAD
    # guard the conductor recommends "straight delete" of the branch the
    # session is actively working on.
    _init_git_repo_with_branch(
        tmp_path / "PyAutoBrain", "claude/some-agent-run-abc123"
    )

    result = _run(["tidy", "--json"], tmp_path)

    assert result.returncode == 0, result.stderr
    doc = json.loads(result.stdout)
    assert [c["locator"] for c in doc["candidates"]] == []


def test_tidy_prescan_does_not_count_the_checked_out_branch(tmp_path):
    # The same guard on the counting leg, so the ranked worklist and the
    # condemn plan cannot disagree about what is debris.
    _init_git_repo_with_branch(
        tmp_path / "PyAutoBrain", "claude/some-agent-run-abc123"
    )

    result = _run(["--json"], tmp_path)
    rows = {row["mode"]: row for row in json.loads(result.stdout)["rows"]}
    assert rows["tidy"]["count"] == 0
    assert "0 stale branches" in rows["tidy"]["summary"]


def test_tidy_still_condemns_a_branch_that_is_not_checked_out(tmp_path):
    # The guard is narrow: only HEAD is spared, not every merged branch.
    repo = tmp_path / "PyAutoBrain"
    _init_git_repo_with_branch(repo, "claude/some-agent-run-abc123")
    subprocess.run(
        ["git", "-C", str(repo), "branch", "feature/spent"],
        check=True,
        capture_output=True,
    )

    doc = json.loads(_run(["tidy", "--json"], tmp_path).stdout)

    assert [c["locator"] for c in doc["candidates"]] == ["feature/spent"]



def test_tidy_never_condemns_a_branch_held_by_another_worktree(tmp_path):
    # Regression for #586: a task branch lives in its OWN worktree, so it is
    # never the canonical HEAD; with no commits yet it reads merged=yes and
    # tidy recommended a straight delete of live task branches.
    repo = tmp_path / "PyAutoBrain"
    _init_git_repo_with_branch(repo, "claude/some-agent-run-abc123")
    git = ["git", "-C", str(repo)]
    subprocess.run([*git, "branch", "feature/spent"], check=True, capture_output=True)
    subprocess.run(
        [*git, "worktree", "add", "-q", "-b", "feature/live-task", str(tmp_path / "wt")],
        check=True,
        capture_output=True,
    )

    doc = json.loads(_run(["tidy", "--json"], tmp_path).stdout)

    assert [c["locator"] for c in doc["candidates"]] == ["feature/spent"]


def test_tidy_never_condemns_a_branch_claimed_in_the_registry(tmp_path):
    # Claimed in PyAutoMind/active.md but with no worktree on disk yet (or one
    # on another machine): still live work, never debris (#586).
    repo = tmp_path / "PyAutoBrain"
    _init_git_repo_with_branch(repo, "claude/some-agent-run-abc123")
    git = ["git", "-C", str(repo)]
    for branch in ("feature/spent", "feature/claimed-task"):
        subprocess.run([*git, "branch", branch], check=True, capture_output=True)
    mind = tmp_path / "PyAutoMind"
    mind.mkdir()
    (mind / "active.md").write_text(
        "## claimed-task\n"
        "- status: library-dev\n"
        "- repos:\n"
        "  - PyAutoBrain: feature/claimed-task\n"
    )

    doc = json.loads(_run(["tidy", "--json"], tmp_path).stdout)

    assert [c["locator"] for c in doc["candidates"]] == ["feature/spent"]

# --- Body-map-derived coverage -------------------------------------------------
#
# The conductor scans repositories, so WHICH repositories must come from the body
# map rather than from arrays in the script. It used to come from arrays, and they
# drifted: five libraries where the map declared six, four organs of seven, and a
# CRLF count of 5 against a true 127. Nothing caught it, because a repo that is
# never scanned produces no findings and reads as clean.
#
# These tests name no repository. That is deliberate on two counts: a literal here
# would be an instance fact in an organ test (the tenant firewall's concern), and
# a test that hardcodes the very list under test can only ever agree with itself.

HELPER = BRAIN_HOME / "agents" / "conductors" / "hygiene" / "_hygiene_repos.py"


def _derived(category, root=None, parser="auto", mind=None):
    env = {**os.environ}
    if root is not None:
        env["PYAUTO_ROOT"] = str(root)
    if mind is not None:
        env["PYAUTO_MIND"] = str(mind)
    result = subprocess.run(
        [sys.executable, str(HELPER), "--category", category, "--parser", parser],
        capture_output=True, text=True, env=env,
    )
    return result, [line for line in result.stdout.splitlines() if line.strip()]


def _manifest_categories():
    """The declared sets, read straight from the body map."""
    import yaml

    path = BRAIN_HOME.parent / "PyAutoMind" / "repos.yaml"
    if not path.is_file():
        return None
    data = yaml.safe_load(path.read_text())
    grouped = {}
    for name, entry in data["repos"].items():
        grouped.setdefault(entry["category"], set()).add(name)
    return grouped


@pytest.mark.parametrize("parser", [
    pytest.param("auto", id="derived-repo-sets-equal-the-body-map"),
    # The fallback runs only where PyYAML is absent, so nothing else would ever
    # catch it silently dropping a repo — the exact shape of the original bug.
    pytest.param("minimal", id="the-pyyaml-free-reader-agrees-with-the-body-map"),
])
def test_derived_repo_sets_equal_the_body_map(tmp_path, parser):
    declared = _manifest_categories()
    if declared is None:
        return  # body map not checked out here; the drift check owns this leg
    for category in ("library", "organ", "workspace"):
        result, names = _derived(category, tmp_path, parser=parser)
        assert result.returncode == 0, result.stderr
        assert set(names) == declared[category], category


def test_crlf_covers_every_library_the_body_map_declares(tmp_path):
    # One checkout per declared library, each with a single CRLF .py. The count
    # must equal the number of libraries: any repo the conductor fails to derive
    # is one this assertion misses. No library is named here — that is the point.
    _, libraries = _derived("library", tmp_path)
    assert libraries, "body map returned no libraries"
    for name in libraries:
        repo = tmp_path / name
        _init_git_repo(repo)
        (repo / "mod.py").write_bytes(b"x = 1\r\ny = 2\r\n")
        subprocess.run(["git", "-C", str(repo), "add", "-f", "mod.py"], check=True)

    row = json.loads(_run(["crlf", "--json"], tmp_path).stdout)["row"]

    assert row["status"] != "unscanned"
    assert f"{len(libraries)} .py w/ CRLF" in row["summary"]


ARRAY_MODES = {"tidy", "crlf", "artifacts", "deps", "docs", "packaging"}


def test_repo_array_modes_report_unscanned_not_clean_on_an_empty_root(empty_root_default):
    # A zero from "nothing was scanned" and a zero from "nothing was wrong" are
    # indistinguishable to a consumer, so the first must not be called `clean`.
    rows = {row["mode"]: row for row in empty_root_default["rows"]}

    for mode in ARRAY_MODES:
        assert rows[mode]["status"] == "unscanned", mode
        assert rows[mode]["count"] is None, mode
        assert rows[mode]["repos_present"] == 0, mode
        assert "no managed checkouts" in rows[mode]["reason"], mode


def test_an_empty_root_is_reported_in_the_default_envelope_and_banner(tmp_path, empty_root_default):
    doc = empty_root_default
    assert doc["repos_present"] == 0
    assert doc["repos_declared"] > 0
    assert "no managed checkouts" in doc["unscanned_reason"]

    human = _run([], tmp_path).stdout
    assert "SCANNED 0 REPOS" in human
    assert "NOT a clean bill of health" in human


def test_an_unreachable_body_map_reports_unscanned_rather_than_clean(tmp_path):
    # Pointed at a directory holding no body map: the conductor knows of no
    # repository at all, which must not read as a clean organism.
    mind = tmp_path / "no-map"
    mind.mkdir()
    root = tmp_path / "root"
    root.mkdir()

    result = subprocess.run(
        [str(BRAIN), "hygiene", "crlf", "--json"],
        capture_output=True, text=True,
        env={**os.environ, "PYAUTO_ROOT": str(root), "PYAUTO_MIND": str(mind)},
    )

    assert result.returncode == 0, result.stderr
    row = json.loads(result.stdout)["row"]
    assert row["status"] == "unscanned"
    assert "body map unreachable" in row["reason"]


def test_an_explicit_body_map_override_is_authoritative(tmp_path):
    # Falling through to a sibling checkout would scan a different organism than
    # the operator named, and silently.
    mind = tmp_path / "no-map"
    mind.mkdir()

    result, names = _derived("library", tmp_path, mind=mind)

    assert result.returncode == 3
    assert names == []


# --- escapes: LaTeX eaten by Python's string-escape handling ------------------


def _write_escapes_fixture(tmp_path):
    """Four scripts covering both damage classes and both non-findings.

    `silent_only` is the important one: it emits NO diagnostic of any kind, so
    a warning-driven scan reports it clean while its docstring value is already
    corrupted.
    """
    scripts = tmp_path / "demo_workspace" / "scripts"
    scripts.mkdir(parents=True)

    # `\t` in `\theta` and `\f` in `\frac` are escapes Python RECOGNISES: the
    # value silently becomes TAB + "heta_E". Zero warnings.
    (scripts / "silent_only.py").write_text(
        '"""\nEinstein radius $\\theta_E$ and $\\frac{a}{b}$.\n"""\nx = 1\n'
    )
    # `\s` and `\l` are NOT recognised: kept literal, but warned about.
    (scripts / "warned_only.py").write_text(
        '"""\nDispersion $\\sigma$ and $\\lambda$.\n"""\nx = 1\n'
    )
    # Already raw: the escape never happened.
    (scripts / "clean_raw.py").write_text(
        'r"""\nEinstein radius $\\theta_E$.\n"""\nx = 1\n'
    )
    # A DELIBERATE newline, not a mangled macro — must never be flagged.
    (scripts / "deliberate.py").write_text('print("\\nreal newline")\n')
    return scripts


def test_escapes_reports_warned_and_silent_classes_separately(tmp_path):
    _write_escapes_fixture(tmp_path)

    result = _run(["escapes", "--json"], tmp_path)

    assert result.returncode == 0, result.stderr
    row = json.loads(result.stdout)["row"]
    assert row["kind"] == "finding"
    assert row["status"] == "finding"
    assert row["delegate"] == "/refactor"
    assert row["parse_errors"] == []

    # `warned` counts warnings; `silent` counts corrupted LITERALS, so one
    # docstring carrying both `\theta` and `\frac` is a single silent hit.
    found = {f["file"]: (f["warned"], f["silent"]) for f in row["findings"]}
    assert found == {
        "scripts/silent_only.py": (0, 1),
        "scripts/warned_only.py": (1, 0),
    }


def test_escapes_ignores_raw_docstrings_and_deliberate_escapes(tmp_path):
    _write_escapes_fixture(tmp_path)

    row = json.loads(_run(["escapes", "--json"], tmp_path).stdout)["row"]

    flagged = {finding["file"] for finding in row["findings"]}
    # An `r"""` docstring is already correct, and `print("\nreal newline")`
    # wants its newline — raw-ifying that one would be the regression.
    assert "scripts/clean_raw.py" not in flagged
    assert "scripts/deliberate.py" not in flagged


def test_escapes_summary_marks_files_a_warning_only_sweep_would_miss(tmp_path):
    _write_escapes_fixture(tmp_path)

    row = json.loads(_run(["escapes", "--json"], tmp_path).stdout)["row"]

    # The silent-only count is the whole reason this mode exists: a sweep
    # driven by warnings alone reports `silent_only.py` as clean.
    assert "1 file(s) have ONLY silent damage" in row["summary"]


def test_escapes_human_output_names_the_silent_only_file(tmp_path):
    _write_escapes_fixture(tmp_path)

    result = _run(["escapes"], tmp_path)

    assert result.returncode == 0, result.stderr
    assert "scripts/silent_only.py: 0 warned, 1 silent  <- silent only" in result.stdout
    # The fix is the `r` prefix, NOT doubling backslashes (which would leak
    # into the rendered notebook prose).
    assert "r-prefix" in result.stdout


def test_escapes_clean_repo_reports_no_findings(tmp_path):
    scripts = tmp_path / "demo_workspace" / "scripts"
    scripts.mkdir(parents=True)
    (scripts / "fine.py").write_text('r"""\nAll LaTeX is raw: $\\theta_E$.\n"""\nx = 1\n')

    row = json.loads(_run(["escapes", "--json"], tmp_path).stdout)["row"]

    assert row["status"] == "clean"
    assert row["count"] == 0
    assert row["findings"] == []


def _companion_pair():
    """A made-up course and the workspace the naming convention pairs it with."""
    return "HowToDemo", "autodemo_workspace"


def _write_cross_repo_refs_fixture(root):
    """A HowTo course, its companion workspace and an assistant (PyAutoBrain#583)."""
    course_name, workspace_name = _companion_pair()
    workspace = root / workspace_name
    (workspace / "scripts/interferometer").mkdir(parents=True)
    (workspace / "scripts/interferometer/modeling.py").write_text("x = 1\n")

    assistant = root / "demo_assistant"
    (assistant / "colab").mkdir(parents=True)
    (assistant / "colab/contexts.yaml").write_text("a: 1\n")
    (assistant / "scripts").mkdir()

    course = root / course_name
    (course / "scripts/chapter_1").mkdir(parents=True)
    (course / "scripts/chapter_1/tutorial_1.py").write_text(
        '"""\n'
        "The workspace's `scripts/interferometer/modeling.py` shows the full fit.\n"
        "The `scripts/interferometer/missing_example.py` example was removed.\n"
        "Instructions come from demo_assistant's `colab/contexts.yaml`.\n"
        "Fits write `files/search_internal` and cache to `cache_root/crds/`.\n"
        '"""\n'
    )
    (course / "README.md").write_text(
        "\n".join(
            [
                "- `scripts`: the tutorials.",
                "- `config`: configuration.",
                "- `notebooks`: generated at release time.",
                "- `cache`: downloads, re-used across runs.",
                "",
            ]
        )
    )
    (course / "config").mkdir()
    return course


def test_refs_checks_companion_workspace_and_named_sibling(tmp_path):
    _write_cross_repo_refs_fixture(tmp_path)

    found = {f["reference"] for f in _refs_row(tmp_path)["findings"]}

    # Resolves in the course's companion workspace / the sibling named on the line.
    assert "scripts/interferometer/modeling.py" not in found
    assert "colab/contexts.yaml" not in found
    # Dead in the course AND in the companion: still a finding.
    assert "scripts/interferometer/missing_example.py" in found


def test_refs_treats_run_output_and_generated_folders_as_unresolvable(tmp_path):
    _write_cross_repo_refs_fixture(tmp_path)

    found = {f["reference"] for f in _refs_row(tmp_path)["findings"]}

    assert {"files/search_internal", "cache_root/crds/", "notebooks", "cache"}.isdisjoint(found)


def test_tokens_is_advisory_without_a_mind_checkout(tmp_path):
    """No token_load.py under the scan root: nothing was measured, so the row
    must not read `clean`."""
    r = _run(["tokens", "--json"], tmp_path)
    assert r.returncode == 0, r.stderr
    row = json.loads(r.stdout)["row"]
    assert row["mode"] == "tokens" and row["kind"] == "finding"
    assert row["status"] == "advisory" and row["count"] is None
    assert row["delegate"] == "/refactor"


def test_tokens_counts_budget_breaches_not_absent_files(tmp_path):
    """A stub token_load.py reports one real breach, one absent file inside a
    repo and one absent workspace-root file: the count is the breach alone,
    --detail lists the in-repo absence, and the workspace-root file is not
    hygiene's to measure."""
    scripts = tmp_path / "PyAutoMind" / "scripts"
    scripts.mkdir(parents=True)
    gone = tmp_path / "PyAutoMind" / "GONE.md"
    (scripts / "token_load.py").write_text(
        "import json\n"
        "print(json.dumps({'totals': {'start_dev_lines': 360, 'prm_lines': 460},"
        f" 'files': {{'workspace AGENTS': {{'path': '{tmp_path}/AGENTS.md', 'missing': True}},"
        f" 'Mind reference': {{'path': '{gone}', 'missing': True}}}},"
        " 'violations': ['missing: workspace AGENTS: /x/AGENTS.md',"
        " 'prm_lines: 460 > 450 lines']}))\n"
    )
    helper = BRAIN_HOME / "agents/conductors/hygiene/_hygiene_tokens.py"
    out = subprocess.run(
        [sys.executable, str(helper), "--root", str(tmp_path),
         "--mind", str(tmp_path / "PyAutoMind"), "--detail"],
        capture_output=True, text=True,
    )
    assert out.returncode == 0, out.stderr
    first, *detail = out.stdout.splitlines()
    assert first.startswith("1|1 token-load budgets broken")
    assert "prm 460" in first
    assert any("budget  prm_lines: 460 > 450" in line for line in detail)
    absent = [line.strip() for line in detail if line.strip().startswith("absent")
              and "declared organ repo" not in line]
    assert len(absent) == 1 and "GONE.md" in absent[0], detail


# --- keyed config / crlf / artifacts / tokens rows ---------------------------
#
# The four modes that used to report a count only now list one finding per
# defect, so the hygiene ledger can key them. Repository names come from the
# body map (`_derived`) or are invented, never written out (tenant firewall).

HYG_DIR = BRAIN_HOME / "agents" / "conductors" / "hygiene"


def _helper_row(module, root, *args, env=None):
    r = subprocess.run(
        [sys.executable, str(HYG_DIR / module), "--root", str(root), "--json-row", *args],
        capture_output=True, text=True, env=env,
    )
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_config_json_row_lists_each_drifted_key_and_orphan_file(tmp_path):
    _load_config_helper()  # skips (SystemExit) if PyYAML absent
    _drifted_pair(tmp_path)
    _fake_workspace(tmp_path, "autofit_workspace", {"stray.yaml": {"x": 1}})
    row = _helper_row("_hygiene_config.py", tmp_path)
    assert row["mode"] == "config" and row["kind"] == "finding"
    assert row["status"] == "finding" and row["count"] == 3
    assert sorted((f["repo"], f["file"], f["reference"]) for f in row["findings"]) == [
        ("autofit_workspace", "config/general.yaml", "output.search_internal"),
        ("autofit_workspace", "config/logging.yaml", "total_files_open"),
        ("autofit_workspace", "config/stray.yaml", "orphan"),
    ]


def test_config_json_row_on_an_empty_tree_is_partial_naming_the_missing_pairs(tmp_path):
    """Nothing was compared, so the row must not read clean: under the
    maintenance writer a clean, complete mode clears (and later closes) its
    drafts."""
    cfg = _load_config_helper()
    row = _helper_row("_hygiene_config.py", tmp_path)
    assert row["status"] == "partial" and row["count"] == 0 and row["findings"] == []
    pair_repos = {rel.partition("/")[0] for pair in cfg.PAIRS for rel in pair}
    # Without the body map, the pairs it declares are not known either.
    assert set(row["not_scanned"]) == pair_repos | {"PyAutoMind"}


def _all_pairs_in_sync(root, cfg):
    import yaml
    _body_map(root)
    for lib_rel, ws_rel in cfg.PAIRS:
        for rel in (lib_rel, ws_rel):
            d = root / rel
            d.mkdir(parents=True, exist_ok=True)
            (d / "general.yaml").write_text(yaml.safe_dump({"a": 1}))


def test_config_json_row_is_clean_only_when_every_pair_was_compared(tmp_path):
    cfg = _load_config_helper()
    _all_pairs_in_sync(tmp_path, cfg)
    row = _helper_row("_hygiene_config.py", tmp_path)
    assert row["status"] == "clean" and row["count"] == 0
    assert "not_scanned" not in row and "parse_errors" not in row


def test_config_json_row_with_an_unreadable_yaml_is_partial(tmp_path):
    cfg = _load_config_helper()
    _all_pairs_in_sync(tmp_path, cfg)
    ws_rel = cfg.PAIRS[0][1]
    (tmp_path / ws_rel / "general.yaml").write_text("a: [unclosed\n")
    row = _helper_row("_hygiene_config.py", tmp_path)
    assert row["status"] == "partial"
    assert [e["error"] for e in row["parse_errors"]] == ["unreadable YAML"]


def test_config_json_row_with_an_ambiguous_layout_is_partial(tmp_path):
    """Two checkouts of one repo (flat and one family down): the resolver
    refuses the layout, and the orphan scan must say so, not drop repos."""
    cfg = _load_config_helper()
    _all_pairs_in_sync(tmp_path, cfg)
    for where in (tmp_path / "dup_workspace", tmp_path / "family" / "dup_workspace"):
        (where / ".git").mkdir(parents=True)
    row = _helper_row("_hygiene_config.py", tmp_path)
    assert row["status"] == "partial"
    assert any("ambiguous" in e["error"] for e in row["parse_errors"])


def test_config_json_row_without_pyyaml_is_partial_never_clean(tmp_path):
    blocker = tmp_path / "noyaml"
    blocker.mkdir()
    (blocker / "yaml.py").write_text("raise ImportError('PyYAML blocked for this test')\n")
    env = {**os.environ, "PYTHONPATH": str(blocker)}
    row = _helper_row("_hygiene_config.py", tmp_path / "root", env=env)
    assert row["status"] == "partial" and row["count"] is None
    assert "PyYAML" in row["summary"] and row["findings"] == []


def test_config_orphan_scan_reads_a_grouped_workspace(tmp_path):
    """A workspace one family directory down (the grouped laptop layout) is
    scanned like a flat one."""
    cfg = _load_config_helper()
    _fake_library(tmp_path, {"general.yaml": {"a": 1}})
    ws = tmp_path / "family" / "demo_workspace"
    (ws / ".git").mkdir(parents=True)
    _fake_workspace(tmp_path / "family", "demo_workspace", {
        "general.yaml": {"a": 1}, "grids.yaml": {"r": 1}})
    total, detail = cfg.orphan_files(str(tmp_path))
    assert total == 1 and detail == ["demo_workspace:1"]


def _git_commit_all(repo):
    subprocess.run(["git", "-C", str(repo), "add", "-A", "-f"], check=True)


#: Today's bash pipelines, verbatim from the pre-scan they replace: the new
#: helpers must count exactly what these count.
_BASE_CRLF = r"""
dir="$1"
sh_n=$(git -C "$dir" grep -Il $'\r$' -- '*.sh' 2>/dev/null | wc -l | tr -d ' ')
exe_n=0
exe_list=$(git -C "$dir" ls-files --stage -- '*.py' 2>/dev/null | awk '$1 ~ /755$/ {print $4}')
[[ -n "$exe_list" ]] && exe_n=$(git -C "$dir" grep -Il $'\r$' -- $exe_list 2>/dev/null | wc -l | tr -d ' ')
echo $((sh_n + exe_n))
"""
_BASE_ARTIFACTS = r"""
dir="$1"
{ git -C "$dir" ls-files 2>/dev/null | grep -E '(^|/)outputs?/' \
     | grep -vE '(^|/)\.gitignore$';
   git -C "$dir" ls-files -- '*.fits' '*.hdf5' '*.npy' '*.npz' '*.pkl' '*.pt' 2>/dev/null \
     | grep -vE '(^|/)(dataset|test_[A-Za-z0-9_]*|files|output_test)/'; } | sort -u | wc -l | tr -d ' '
"""


def _base_count(script, repo):
    r = subprocess.run(["bash", "-c", script, "base", str(repo)],
                       capture_output=True, text=True, check=True)
    return int(r.stdout.strip())


def _crlf_fixture(root):
    """Two declared repos: CRLF in a .sh, an executable .py, a library .py
    (cosmetic) and an executable .py with LF; one repo has no CRLF at all."""
    _, libraries = _derived("library", root)
    _, workspaces = _derived("workspace", root)
    first, second = root / libraries[0], root / workspaces[0]
    for repo in (first, second):
        _init_git_repo(repo)
    (first / "bin").mkdir()
    (first / "bin" / "run.sh").write_bytes(b"#!/bin/bash\r\necho hi\r\n")
    (first / "bin" / "ok.sh").write_bytes(b"#!/bin/bash\necho hi\n")
    (first / "tool.py").write_bytes(b"#!/usr/bin/env python3\r\nx = 1\r\n")
    (first / "tool.py").chmod(0o755)
    (first / "lib.py").write_bytes(b"x = 1\r\n")
    (first / "fine.py").write_bytes(b"#!/usr/bin/env python3\nx = 1\n")
    (first / "fine.py").chmod(0o755)
    (second / "plain.py").write_bytes(b"x = 1\n")
    for repo in (first, second):
        _git_commit_all(repo)
    return first, second


def test_crlf_helper_keys_each_script_and_counts_exactly_what_the_bash_count_did(tmp_path):
    first, second = _crlf_fixture(tmp_path)
    row = _helper_row("_hygiene_crlf.py", tmp_path)
    assert row["mode"] == "crlf" and row["kind"] == "debris"
    assert row["status"] == "debris" and row["delegate"] == "/refactor"
    assert sorted((f["repo"], f["file"]) for f in row["findings"]) == [
        (first.name, "bin/run.sh"), (first.name, "tool.py")]
    assert row["count"] == _base_count(_BASE_CRLF, first) + _base_count(_BASE_CRLF, second)
    assert "2 .py w/ CRLF (cosmetic" in row["summary"]   # tool.py + lib.py, as before
    json_row = json.loads(_run(["crlf", "--json"], tmp_path).stdout)["row"]
    assert json_row["count"] == row["count"] and json_row["findings"] == row["findings"]


def _artifacts_fixture(root):
    _, libraries = _derived("library", root)
    repo = root / libraries[0]
    _init_git_repo(repo)
    files = {
        "outputs/run1/result.json": "leak",          # run-output dir -> flag
        "sub/output/a.txt": "leak",                  # nested output/ -> flag
        "output/.gitignore": "*",                    # the ignore file itself -> skip
        "output_test/x.fits": "fixture",             # fixture dir -> skip
        "dataset/img.fits": "data",                  # dataset -> skip
        "files/arr.npy": "data",                     # files/ -> skip
        "test_case/p.pkl": "data",                   # test_* -> skip
        "stray.npz": "data",                         # stray data -> flag
        "test/model.pt": "data",                     # `test/` is not `test_*` -> flag
        "outputs/also.fits": "both patterns",        # one finding, not two
        "src/code.py": "x = 1",
    }
    for rel, body in files.items():
        p = repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body)
    _git_commit_all(repo)
    return repo


def test_artifacts_helper_keys_each_file_and_counts_exactly_what_the_bash_count_did(tmp_path):
    repo = _artifacts_fixture(tmp_path)
    row = _helper_row("_hygiene_artifacts.py", tmp_path)
    assert row["mode"] == "artifacts" and row["kind"] == "debris"
    assert row["status"] == "debris" and row["delegate"] == "/repo_cleanup"
    assert sorted(f["file"] for f in row["findings"]) == [
        "outputs/also.fits", "outputs/run1/result.json", "stray.npz",
        "sub/output/a.txt", "test/model.pt"]
    assert {f["repo"] for f in row["findings"]} == {repo.name}
    assert row["count"] == _base_count(_BASE_ARTIFACTS, repo) == 5
    json_row = json.loads(_run(["artifacts", "--json"], tmp_path).stdout)["row"]
    assert json_row["count"] == 5 and json_row["findings"] == row["findings"]


#: A pyproject.toml declaring package data the way a library ships runtime
#: lookup tables (the certified solver tables case), plus a package-dir mapping, a
#: multi-line array, a trailing comment and a wildcard key the scan ignores.
_PACKAGE_DATA_PYPROJECT = """\
[project]
name = "lib"

[tool.setuptools.package-dir]
"lib.mapped" = "src/mapped"

[tool.setuptools.package-data]
"lib.config" = ["*"]
"lib.point.solver.certified" = ["data/*"]  # runtime tables
"lib.mapped" = [
    "tables/**/*.npy",
]
"*" = ["*.pkl"]

[tool.pytest.ini_options]
testpaths = ["test_lib"]
"""


def _package_data_fixture(root):
    _, libraries = _derived("library", root)
    repo = root / libraries[0]
    _init_git_repo(repo)
    files = {
        "pyproject.toml": _PACKAGE_DATA_PYPROJECT,
        "lib/point/solver/certified/data/tables.npz": "shipped",   # declared -> skip
        "lib/point/solver/certified/data/deep/x.npz": "nested",   # `*` is one folder -> flag
        "lib/point/solver/certified/stray.npz": "leak",           # outside data/ -> flag
        "lib/config/grid.npy": "shipped",                         # "*" in lib.config -> skip
        "src/mapped/tables/a/b.npy": "shipped",                   # package-dir + ** -> skip
        "lib/mapped/tables/a/b.npy": "leak",                      # unmapped twin -> flag
        "lib/other/model.pkl": "leak",                            # "*" key not read -> flag
        "src/mapped/tables/top.npy": "shipped",                   # ** is zero folders -> skip
        "src/mapped/tables/.cache/c.npy": "hidden",               # ** skips dot-folders -> flag
        "lib/point/solver/certified/data/.tmp.npz": "hidden",     # * skips dot-names -> flag
    }
    for rel, body in files.items():
        p = repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body)
    _git_commit_all(repo)
    return repo


_PACKAGE_DATA_FLAGGED = [
    "lib/mapped/tables/a/b.npy", "lib/other/model.pkl",
    "lib/point/solver/certified/data/.tmp.npz",
    "lib/point/solver/certified/data/deep/x.npz", "lib/point/solver/certified/stray.npz",
    "src/mapped/tables/.cache/c.npy"]


def test_artifacts_skip_files_the_repo_declares_as_package_data(tmp_path):
    repo = _package_data_fixture(tmp_path)
    row = _helper_row("_hygiene_artifacts.py", tmp_path)
    assert sorted(f["file"] for f in row["findings"]) == _PACKAGE_DATA_FLAGGED
    assert {f["repo"] for f in row["findings"]} == {repo.name}


def test_artifacts_package_data_fallback_reader_matches_the_toml_parser(tmp_path, monkeypatch):
    """Without tomllib/tomli (Python 3.10) the stdlib reader gives the same answer."""
    repo = _package_data_fixture(tmp_path)
    module = load_module("_hygiene_artifacts", "agents/conductors/hygiene/_hygiene_artifacts.py")
    if module.tomllib is not None:
        parsed = module._setuptools_tables(repo)
        monkeypatch.setattr(module, "tomllib", None)
        assert module._setuptools_tables(repo) == parsed
    monkeypatch.setattr(module, "tomllib", None)
    assert module.leaked_files(repo) == _PACKAGE_DATA_FLAGGED


def test_artifacts_unreadable_pyproject_declares_no_package_data(tmp_path):
    repo = _package_data_fixture(tmp_path)
    (repo / "pyproject.toml").write_text("[tool.setuptools.package-data\nbroken = [")
    row = _helper_row("_hygiene_artifacts.py", tmp_path)
    assert row["status"] == "debris" and row["count"] == 10


@pytest.mark.parametrize("path, pattern, shipped", [
    ("d/x.npz", "d/*", True),
    ("d/a/x.npz", "d/*", False),             # * stays in one folder
    ("d/.x.npz", "d/*", False),              # glob skips dot-names
    ("d/x.npz", "d/**/*.npz", True),         # ** is zero folders too
    ("d/a/b/x.npz", "d/**/*.npz", True),
    ("d/a/xb/c.npz", "d/**/x*.npz", False),  # * after ** does not cross folders
    ("d/.git/x.npz", "d/**/*.npz", False),
])
def test_artifacts_package_data_glob_follows_setuptools(path, pattern, shipped):
    module = load_module("_hygiene_artifacts", "agents/conductors/hygiene/_hygiene_artifacts.py")
    assert module._glob_match(path, pattern) is shipped


#: A token_load stand-in with the real script's shape for the parts hygiene
#: reads: per-file entries (the workspace-root AGENTS.md included, reported
#: missing when absent) and an AGENTS total that only exists when all three
#: files do — the laptop/cloud split the hygiene row must not inherit.
_TOKEN_LOAD_STUB = r'''
import json, math, sys
from pathlib import Path
root = Path(sys.argv[sys.argv.index("--root") + 1])
entries = {"workspace AGENTS": root / "AGENTS.md",
           "Brain AGENTS": root / "PyAutoBrain" / "AGENTS.md",
           "Mind AGENTS": root / "PyAutoMind" / "AGENTS.md"}
files = {}
for name, path in entries.items():
    if path.is_file():
        files[name] = {"path": str(path), "tokens_approx": math.ceil(path.stat().st_size / 4),
                       "lines": 1}
    else:
        files[name] = {"path": str(path), "missing": True}
totals, violations = {}, [f"missing: {n}: {r['path']}" for n, r in files.items() if r.get("missing")]
if all("missing" not in r for r in files.values()):
    totals["agents_tokens_approx"] = sum(r["tokens_approx"] for r in files.values())
    if totals["agents_tokens_approx"] > 7500:
        violations.append(f"AGENTS total: {totals['agents_tokens_approx']} > 7500 approximate tokens")
print(json.dumps({"files": files, "totals": totals, "violations": violations}))
'''


def _tokens_fixture(root, brain_bytes, mind_bytes, all_organs=True):
    if all_organs:   # every declared organ present, so the row can be complete
        for organ in _derived("organ", root)[1]:
            (root / organ).mkdir(parents=True, exist_ok=True)
    for organ, size in (("PyAutoBrain", brain_bytes), ("PyAutoMind", mind_bytes)):
        (root / organ).mkdir(parents=True, exist_ok=True)
        (root / organ / "AGENTS.md").write_text("x" * size)
    (root / "PyAutoMind" / "scripts").mkdir(exist_ok=True)
    (root / "PyAutoMind" / "scripts" / "token_load.py").write_text(_TOKEN_LOAD_STUB)


def _tokens_row(root):
    return _helper_row("_hygiene_tokens.py", root, "--mind", str(root / "PyAutoMind"))


def test_tokens_rows_agree_with_and_without_a_workspace_root_agents_file(tmp_path):
    """Laptop/cloud agreement: the workspace-root AGENTS.md exists on a laptop
    only. Brain + Mind are under budget and that file would push the total
    over, yet the hygiene row is the same with it absent or present."""
    _tokens_fixture(tmp_path, brain_bytes=12000, mind_bytes=8000)   # ~5000 tokens
    cloud = _tokens_row(tmp_path)
    (tmp_path / "AGENTS.md").write_text("x" * 16000)                 # +4000 tokens
    laptop = _tokens_row(tmp_path)
    assert cloud["status"] == laptop["status"] == "clean"
    assert cloud["findings"] == laptop["findings"] == []
    assert cloud["count"] == laptop["count"] == 0


def test_tokens_keys_carry_a_budget_id_never_a_measured_number(tmp_path):
    sys.path.insert(0, str(BRAIN_HOME / "board"))
    import _hygiene_ledger as ledger_mod

    _tokens_fixture(tmp_path, brain_bytes=24000, mind_bytes=8000)   # ~8000 tokens
    rows = []
    for size in (None, 16000):                                      # absent, present
        if size:
            (tmp_path / "AGENTS.md").write_text("x" * size)
        rows.append(_tokens_row(tmp_path))
    first, second = rows
    assert first["findings"] == second["findings"]                  # the agreement again
    (finding,) = first["findings"]
    assert (finding["repo"], finding["file"], finding["reference"]) == (
        "PyAutoBrain", "AGENTS.md", "agents-total")
    assert finding["measured"] == 8000 and finding["budget"] == 7500
    line = ledger_mod.day_line([first], "2026-11-29", None)
    assert line["findings"]["tokens"] == ["tokens:PyAutoBrain:AGENTS.md:agents-total"]
    assert not any(ch.isdigit() for ch in line["findings"]["tokens"][0])
    assert line["evidence"]["tokens:PyAutoBrain:AGENTS.md:agents-total"]["measured"] == 8000


# --- review fixes: a missing declared repo is a partial scan, never clean ------

def test_crlf_and_artifacts_name_missing_declared_repos_and_read_partial(tmp_path):
    _, libraries = _derived("library", tmp_path)
    _init_git_repo(tmp_path / libraries[0])
    (tmp_path / libraries[0] / "ok.py").write_text("x = 1\n")
    _git_commit_all(tmp_path / libraries[0])
    for module in ("_hygiene_crlf.py", "_hygiene_artifacts.py"):
        row = _helper_row(module, tmp_path)
        assert row["status"] == "partial" and row["count"] == 0, module
        assert libraries[0] not in row["not_scanned"], module
        assert set(libraries[1:]) <= set(row["not_scanned"]), module
        assert "NOT SCANNED" in row["summary"], module


def test_crlf_and_artifacts_are_clean_when_every_declared_repo_is_present(tmp_path):
    names = [n for c in ("library", "organ", "workspace") for n in _derived(c, tmp_path)[1]]
    for name in names:
        _init_git_repo(tmp_path / name)
    for module in ("_hygiene_crlf.py", "_hygiene_artifacts.py"):
        row = _helper_row(module, tmp_path)
        assert row["status"] == "clean" and "not_scanned" not in row, module


def test_tokens_is_partial_when_a_declared_organ_is_missing(tmp_path):
    _tokens_fixture(tmp_path, brain_bytes=4000, mind_bytes=4000, all_organs=False)
    row = _tokens_row(tmp_path)
    assert row["status"] == "partial" and row["findings"] == []
    organs = set(_derived("organ", tmp_path)[1]) - {"PyAutoBrain", "PyAutoMind"}
    assert set(row["not_scanned"]) == organs


def test_tokens_summary_reports_the_workspace_agents_file_without_a_finding(tmp_path):
    _tokens_fixture(tmp_path, brain_bytes=4000, mind_bytes=4000)
    cloud = _tokens_row(tmp_path)
    assert "workspace AGENTS.md absent (laptop-only; not budgeted)" in cloud["summary"]
    (tmp_path / "AGENTS.md").write_text("x" * 4000)
    laptop = _tokens_row(tmp_path)
    assert "workspace AGENTS.md ~1000 tokens (laptop-only; not budgeted)" in laptop["summary"]
    assert laptop["findings"] == cloud["findings"] == []
    assert laptop["status"] == cloud["status"] == "clean"


def test_a_clone_never_checked_out_is_not_scanned_and_a_checked_out_one_is(tmp_path):
    """The board clones `--no-checkout` and only warns when the checkout
    fails, leaving `.git` with an empty index: no tracked file is on disk, so
    that repo must be named in `not_scanned`, never read as clean."""
    names = [n for c in ("library", "organ", "workspace") for n in _derived(c, tmp_path)[1]]
    source = tmp_path / "source"
    _init_git_repo(source)
    (source / "run.sh").write_bytes(b"#!/bin/bash\r\necho hi\r\n")
    subprocess.run(["git", "-C", str(source), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(source), "-c", "user.name=t", "-c", "user.email=t@t",
                    "commit", "-qm", "x"], check=True)
    root = tmp_path / "root"
    root.mkdir()
    bare, full = names[0], names[1]
    subprocess.run(["git", "clone", "-q", "--no-checkout", str(source), str(root / bare)],
                   check=True)
    subprocess.run(["git", "clone", "-q", str(source), str(root / full)], check=True)
    for name in names[2:]:
        _init_git_repo(root / name)
    crlf = _helper_row("_hygiene_crlf.py", root)
    assert crlf["not_scanned"] == [bare]
    assert [(f["repo"], f["file"]) for f in crlf["findings"]] == [(full, "run.sh")]
    (root / full / "run.sh").write_bytes(b"#!/bin/bash\necho hi\n")   # LF now
    for module in ("_hygiene_crlf.py", "_hygiene_artifacts.py"):
        row = _helper_row(module, root)
        assert row["status"] == "partial" and row["not_scanned"] == [bare], module
    subprocess.run(["git", "-C", str(root / bare), "checkout", "-q"], check=True)
    (root / bare / "run.sh").write_bytes(b"#!/bin/bash\necho hi\n")
    for module in ("_hygiene_crlf.py", "_hygiene_artifacts.py"):
        row = _helper_row(module, root)
        assert row["status"] == "clean" and "not_scanned" not in row, module


# --- M6: docs — stale docs/api/*.rst entries, resolved by AST (PyAutoBrain#780) ---

#: A neutral package the fixtures document: a star import, a closed module
#: `__getattr__` on literal dispatch, one on a literal dict, an open one, and
#: classes with and without bases.
_DEMOPKG = {
    "demopkg/__init__.py": (
        "from .core import *\n"
        "from demopkg.models import Model\n\n"
        "def __getattr__(name):\n"
        "    if name == 'plot':\n"
        "        from . import plot\n"
        "        return plot\n"
        "    raise AttributeError(name)\n"),
    "demopkg/core.py": (
        "class Base:\n    pass\n\n"
        "class Thing:\n    def run(self):\n        pass\n\n"
        "class Child(Base):\n    pass\n\n"
        "def helper():\n    pass\n"),
    "demopkg/models.py": "class Model:\n    pass\n",
    "demopkg/plot.py": "",
    "demopkg/lazydict.py": (
        "_LAZY = {'Fast': ('demopkg.core', 'Thing')}\n\n"
        "def __getattr__(name):\n"
        "    try:\n"
        "        module, attr = _LAZY[name]\n"
        "    except KeyError:\n"
        "        raise AttributeError(name)\n"
        "    import importlib\n"
        "    return getattr(importlib.import_module(module), attr)\n"),
    "demopkg/lazyopen/__init__.py": (
        "from demopkg import core as _core\n\n"
        "def __getattr__(name):\n"
        "    return getattr(_core, name)\n"),
}


def _docs_row(root, rst, extra=None, all_present=True, add_force=True):
    """The first declared library holds `demopkg` and `docs/api/api.rst`;
    with `all_present`, every other library + organ is an empty git repo, so
    the row is complete. Returns the helper's JSON row."""
    names = [n for c in ("library", "organ") for n in _derived(c, root)[1]]
    repo = root / names[0]
    if not repo.exists():
        _init_git_repo(repo)
    for rel, body in {**_DEMOPKG, "docs/api/api.rst": rst, **(extra or {})}.items():
        p = repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body)
    subprocess.run(["git", "-C", str(repo), "add", "-A", *(["-f"] if add_force else [])],
                   check=True)
    if all_present:
        for name in names[1:]:
            if not (root / name).exists():
                _init_git_repo(root / name)
    return names[0], _helper_row("_hygiene_docs.py", root)


def _rst(module, *entries):
    body = "\n".join(f"   {e}" for e in entries)
    return (f"API\n===\n\n.. currentmodule:: {module}\n\n.. autosummary::\n"
            f"   :toctree: _autosummary\n\n{body}\n")


def _refs(row):
    return sorted(f["reference"] for f in row["findings"])


def test_m6_a_seeded_broken_entry_is_found_and_a_valid_one_resolves(tmp_path):
    repo, row = _docs_row(tmp_path, _rst("demopkg", "Model", "core.helper", "Gone"))
    assert row["mode"] == "docs" and row["kind"] == "finding"
    assert row["status"] == "finding" and row["count"] == 1
    (finding,) = row["findings"]
    assert finding == {"repo": repo, "file": "docs/api/api.rst",
                       "reference": "demopkg.Gone", "line": 11}
    assert (row["entries"], row["resolved"], row["unknown"]) == (3, 2, 0)
    assert "1 broken API-doc entries" in row["summary"] and "2 resolved" in row["summary"]
    json_row = json.loads(_run(["docs", "--json"], tmp_path).stdout)["row"]
    assert json_row["findings"] == row["findings"] and json_row["kind"] == "finding"


def test_m6_a_closed_getattr_admits_only_its_own_names(tmp_path):
    rst = _rst("demopkg", "plot", "Missing") + "\n" + _rst("demopkg.lazydict", "Fast", "Slow")
    _, row = _docs_row(tmp_path, rst)
    assert _refs(row) == ["demopkg.Missing", "demopkg.lazydict.Slow"]
    assert (row["resolved"], row["unknown"]) == (2, 0)


def test_m6_an_open_getattr_is_unknown_never_broken(tmp_path):
    _, row = _docs_row(tmp_path, _rst("demopkg.lazyopen", "Anything", "Else"))
    assert row["findings"] == [] and row["status"] == "clean"
    assert row["unknown"] == 2 and "2 unknown" in row["summary"]


def test_m6_a_star_import_is_followed(tmp_path):
    # `Thing` and `Child` reach `demopkg` only through `from .core import *`.
    _, row = _docs_row(tmp_path, _rst("demopkg", "Thing", "Child", "Thing.run"))
    assert row["findings"] == [] and row["resolved"] == 3


def test_m6_a_member_of_a_class_with_bases_is_unknown(tmp_path):
    _, row = _docs_row(tmp_path, _rst("demopkg.core", "Child.inherited", "Thing.missing"))
    assert _refs(row) == ["demopkg.core.Thing.missing"]    # no bases: truly absent
    assert row["unknown"] == 1                              # may be inherited


def test_m6_ignored_autosummary_output_does_not_change_the_count(tmp_path):
    rst = _rst("demopkg", "Model", "Gone")
    _, cloud = _docs_row(tmp_path, rst, extra={".gitignore": "docs/api/_autosummary/\n"},
                         add_force=False)
    generated = {"docs/api/_autosummary/demopkg.Model.rst":
                 ".. currentmodule:: demopkg\n\n.. autoclass:: NotThere\n",
                 "docs/api/_autosummary/extra.rst": _rst("demopkg", "AlsoGone")}
    _, laptop = _docs_row(tmp_path, rst, extra=generated, add_force=False)
    assert laptop == cloud
    assert _refs(laptop) == ["demopkg.Gone"] and laptop["entries"] == 2


def test_m6_missing_and_never_checked_out_repos_make_the_row_partial(tmp_path):
    names = [n for c in ("library", "organ") for n in _derived(c, tmp_path)[1]]
    source = tmp_path / "source"
    _init_git_repo(source)
    (source / "x.txt").write_text("x")
    subprocess.run(["git", "-C", str(source), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(source), "-c", "user.name=t", "-c", "user.email=t@t",
                    "commit", "-qm", "x"], check=True)
    root = tmp_path / "root"
    root.mkdir()
    subprocess.run(["git", "clone", "-q", "--no-checkout", str(source), str(root / names[1])],
                   check=True)
    _, row = _docs_row(root, _rst("demopkg", "Model"), all_present=False)
    assert row["status"] == "partial" and row["count"] == 0
    assert names[1] in row["not_scanned"] and names[0] not in row["not_scanned"]
    assert set(names[2:]) <= set(row["not_scanned"])
    assert "NOT SCANNED" in row["summary"]
    for name in names[2:]:
        _init_git_repo(root / name)
    subprocess.run(["git", "-C", str(root / names[1]), "checkout", "-q"], check=True)
    _, row = _docs_row(root, _rst("demopkg", "Model"))
    assert row["status"] == "clean" and "not_scanned" not in row


# --- M6 review: what the AST cannot settle is unknown, never broken ---------------

def test_m6_a_package_two_repos_ship_and_an_external_bare_name_are_unknown(tmp_path):
    names = [n for c in ("library", "organ") for n in _derived(c, tmp_path)[1]]
    other = tmp_path / names[1]
    _init_git_repo(other)
    (other / "demopkg").mkdir()
    (other / "demopkg" / "__init__.py").write_text("")         # demopkg twice: ambiguous
    rst = _rst("demopkg", "Gone", "numpy.ndarray")
    _, row = _docs_row(tmp_path, rst)
    assert row["findings"] == [] and row["unknown"] == 2 and row["status"] == "clean"


def test_m6_an_external_bare_name_under_currentmodule_is_not_broken(tmp_path):
    _, row = _docs_row(tmp_path, _rst("demopkg", "numpy.ndarray", "Gone"))
    assert _refs(row) == ["demopkg.Gone"] and row["unknown"] == 1


def test_m6_scanning_a_library_with_invalid_escapes_prints_nothing_on_stderr(tmp_path):
    _docs_row(tmp_path, _rst("demopkg", "noisy.PATTERN"),
              extra={"demopkg/noisy.py": 'PATTERN = "\\d+"\n'})
    r = subprocess.run([sys.executable, str(HYG_DIR / "_hygiene_docs.py"), "--root",
                        str(tmp_path), "--json-row"], capture_output=True, text=True)
    assert r.returncode == 0 and r.stderr == ""
