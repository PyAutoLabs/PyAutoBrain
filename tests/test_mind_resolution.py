"""Every command reads `repos.yaml` from the PyAutoMind it was given.

The import used to read the body map from the workspace root, whatever `--mind`
and `PYAUTO_MIND` said, so a root with no PyAutoMind, or with two, stopped every
command with a traceback. Each test runs the command in its own process, because
the body map is read once, at the first import.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

BRAIN = Path(__file__).resolve().parents[1]
INTAKE = BRAIN / "agents" / "conductors" / "intake" / "_intake.py"
BODY_MAP = BRAIN.parent / "PyAutoMind" / "repos.yaml"


def _mind(home: Path, *, body_map: bool = True, checkout: bool = False) -> Path:
    """A PyAutoMind under `home` holding one draft."""
    mind = home / "PyAutoMind"
    draft = mind / "draft" / "bug" / "widgetlib" / "a_task.md"
    draft.parent.mkdir(parents=True)
    draft.write_text("# A task\n\nType: bug\nTarget: WidgetLib\nStatus: formalised\n",
                     encoding="utf-8")
    if body_map:
        shutil.copy(BODY_MAP, mind / "repos.yaml")
    if checkout:
        (mind / ".git").write_text("gitdir: elsewhere\n", encoding="utf-8")
    return mind


def _run(root: Path, *args, mind_env: Path | None = None):
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYAUTO_")}
    env["PYAUTO_ROOT"] = str(root)
    if mind_env is not None:
        env["PYAUTO_MIND"] = str(mind_env)
    return subprocess.run([sys.executable, str(INTAKE), *map(str, args)],
                          env=env, capture_output=True, text=True, timeout=120)


def _body_map(script: Path, args: list, *, root: Path, mind_env: Path) -> Path:
    """The `repos.yaml` that `script` read when it was run with `args`."""
    probe = ("import runpy, sys\nsys.argv = sys.argv[1:]\n"
             "try: runpy.run_path(sys.argv[0], run_name='__main__')\n"
             "except SystemExit: pass\n"
             "print('BODY MAP', sys.modules['_sizing'].BODY_MAP_PATH)")
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYAUTO_")}
    res = subprocess.run([sys.executable, "-c", probe, str(script), *map(str, args)],
                         env={**env, "PYAUTO_ROOT": str(root), "PYAUTO_MIND": str(mind_env)},
                         capture_output=True, text=True, timeout=120)
    assert res.returncode == 0, res.stderr
    return Path(res.stdout.splitlines()[-1].removeprefix("BODY MAP "))


def _census(res) -> dict:
    assert res.returncode == 0, res.stderr
    return json.loads(res.stdout)


@pytest.fixture
def empty_root(tmp_path) -> Path:
    root = tmp_path / "workspace"
    root.mkdir()
    return root


@pytest.fixture
def two_minds(empty_root) -> Path:
    for task in ("task-a", "task-b"):
        _mind(empty_root / task, checkout=True)
    return empty_root


@pytest.mark.parametrize("spelling", ["--mind {}", "--mind={}"])
def test_mind_is_read_from_the_flag_when_the_root_has_none(tmp_path, empty_root, spelling):
    mind = _mind(tmp_path / "elsewhere")
    res = _run(empty_root, *spelling.format(mind).split(), "--json", "census")
    assert "a_task.md" in json.dumps(_census(res))


def test_mind_is_read_from_the_variable_when_the_root_has_none(tmp_path, empty_root):
    """The faculty honours `PYAUTO_MIND` too, for a caller with no flag."""
    mind = _mind(tmp_path / "elsewhere")
    (mind / "repos.yaml").write_text(
        "repos:\n  OnlyHere:\n    category: library\n", encoding="utf-8")
    env = {**os.environ, "PYAUTO_ROOT": str(empty_root), "PYAUTO_MIND": str(mind)}
    code = (f"import sys; sys.path.insert(0, {str(BRAIN / 'agents/faculties/sizing')!r}); "
            "import _sizing; print(sorted(_sizing.LIBRARY_REPOS))")
    res = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True,
                         text=True, timeout=120)
    assert res.returncode == 0, res.stderr
    assert res.stdout.strip() == "['onlyhere']"


def test_the_flag_wins_over_the_variable(tmp_path, empty_root):
    flag, variable = _mind(tmp_path / "flag"), _mind(tmp_path / "variable")
    (variable / "repos.yaml").write_text("repos: not a map\n", encoding="utf-8")
    _census(_run(empty_root, "--mind", flag, "--json", "census", mind_env=variable))


AGENTS = BRAIN / "agents"
#: One harmless call of each command that takes `--mind` and reads the body map.
COMMANDS = {
    "feature": (AGENTS / "conductors/feature/_feature.py", ["specific", "{draft}"]),
    "bug": (AGENTS / "conductors/bug/_bug.py", ["specific", "{draft}"]),
    "refactor": (AGENTS / "conductors/refactor/_refactor.py", ["{draft}"]),
    "intake": (INTAKE, ["census"]),
    "batch": (AGENTS / "conductors/batch/_batch.py", ["calibrate"]),
    "merge-mode": (BRAIN / "bin/merge_mode.py", ["{draft}"]),
    "lane_backfill": (BRAIN / "bin/lane_backfill.py", []),
    "orchestrator_watch": (BRAIN / "bin/orchestrator_watch.py", ["--help"]),
}


@pytest.mark.parametrize("command", COMMANDS)
def test_every_command_reads_the_body_map_of_its_mind_flag(tmp_path, command):
    named, other = _mind(tmp_path / "named"), _mind(tmp_path / "other")
    script, args = COMMANDS[command]
    args = [a.format(draft=named / "draft/bug/widgetlib/a_task.md") for a in args]
    flag = ["--mind", named]
    # `batch` takes its verb first; the conductors take `--mind` before theirs.
    argv = args + flag if command == "batch" else flag + args
    assert _body_map(script, argv, root=tmp_path / "named",
                     mind_env=other) == named / "repos.yaml"


def test_sizing_knows_the_repositories_of_the_named_mind(tmp_path):
    named, other = _mind(tmp_path / "named"), _mind(tmp_path / "other")
    for mind, repo in ((named, "OnlyInNamed"), (other, "OnlyInOther")):
        (mind / "repos.yaml").write_text(
            f"repos:\n  {repo}:\n    category: library\n", encoding="utf-8")
    draft = named / "draft/bug/widgetlib/a_task.md"
    draft.write_text("# A task\n\nType: bug\nRepos:\n- OnlyInNamed\n", encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYAUTO_")}
    res = subprocess.run(
        [sys.executable, str(AGENTS / "faculties/sizing/_sizing.py"), "--mind", str(named), str(draft), "--json"],
        env={**env, "PYAUTO_ROOT": str(tmp_path / "named"), "PYAUTO_MIND": str(other)},
        capture_output=True, text=True, timeout=120)
    assert res.returncode == 0, res.stderr
    assert json.loads(res.stdout)["repos"] == ["onlyinnamed"]


def test_a_mind_without_a_body_map_still_uses_the_workspace_one(tmp_path, empty_root):
    """A partial Mind (a fixture, a bare folder) has prompts and no `repos.yaml`."""
    _mind(empty_root)
    partial = _mind(tmp_path / "elsewhere", body_map=False)
    _census(_run(empty_root, "--mind", partial, "--json", "census"))
    other = _mind(tmp_path / "other")          # not the one the flag named
    assert _body_map(INTAKE, ["--mind", partial, "census"], root=empty_root,
                     mind_env=other) == empty_root / "PyAutoMind" / "repos.yaml"


def test_two_minds_under_the_root_do_not_stop_a_named_one(two_minds):
    _census(_run(two_minds, "--mind", two_minds / "task-b" / "PyAutoMind",
                 "--json", "census"))


def _one_line_error(res) -> str:
    assert res.returncode == 4, (res.returncode, res.stderr)
    assert res.stdout == ""
    (line,) = res.stderr.splitlines()
    assert line.startswith("intake: ")
    return line


def test_no_mind_anywhere_is_a_one_line_error(empty_root):
    line = _one_line_error(_run(empty_root, "census"))
    assert str(empty_root) in line and "PYAUTO_MIND" in line


def test_two_minds_and_none_named_is_a_one_line_error(two_minds):
    line = _one_line_error(_run(two_minds, "census"))
    assert "ambiguous checkouts" in line and "task-a" in line and "task-b" in line


def test_a_mind_that_is_not_there_is_a_one_line_error(tmp_path, empty_root):
    _one_line_error(_run(empty_root, "--mind", tmp_path / "typo", "census"))


def _pyauto_brain(root: Path, *args):
    """The command as a person types it, from a Brain with no PyAutoMind beside it."""
    lone = root / "PyAutoBrain"
    if not lone.exists():
        for part in ("agents", "bin", "config", "board"):
            shutil.copytree(BRAIN / part, lone / part, symlinks=True,
                            ignore=shutil.ignore_patterns("__pycache__"))
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYAUTO_")}
    return subprocess.run([str(lone / "bin/pyauto-brain"), *map(str, args)], cwd=root,
                          env={**env, "PYAUTO_ROOT": str(root), "HOME": str(root)},
                          capture_output=True, text=True, timeout=120)


NO_MIND = ["feature", "bug", "refactor", "intake", "batch", "sizing a.md", "merge-mode a.md"]


@pytest.mark.parametrize("command", NO_MIND)
def test_the_command_line_without_a_mind_gives_one_line(empty_root, command):
    res = _pyauto_brain(empty_root, *command.split())
    assert res.returncode != 0 and res.stdout == ""
    (line,) = res.stderr.splitlines()
    assert "PyAutoMind" in line and "PYAUTO_MIND" in line


@pytest.mark.parametrize("command", NO_MIND)
def test_the_command_line_with_two_minds_gives_one_line(two_minds, command):
    res = _pyauto_brain(two_minds, *command.split())
    assert res.returncode != 0 and res.stdout == ""
    (line,) = res.stderr.splitlines()
    assert "ambiguous checkouts" in line and "task-a" in line and "task-b" in line


@pytest.mark.parametrize("spelling", ["--mind {}", "--mind={}"])
def test_the_intake_command_line_takes_a_mind(tmp_path, empty_root, spelling):
    mind = _mind(tmp_path / "elsewhere")
    res = _pyauto_brain(empty_root, "intake", *spelling.format(mind).split(),
                        "--json", "census")
    assert "a_task.md" in json.dumps(_census(res))


def test_the_intake_command_line_refuses_a_mind_that_is_not_there(tmp_path, empty_root):
    assert "typo" in _one_line_error(
        _pyauto_brain(empty_root, "intake", "--mind", tmp_path / "typo", "census"))
    _one_line_error(_pyauto_brain(empty_root, "intake", "--mind"))
