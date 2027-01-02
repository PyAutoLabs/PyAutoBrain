"""`pyauto-brain remodelling`: one door to Remodelling's tools, which adds nothing of its own."""

import subprocess
import sys
from pathlib import Path

import pytest

BRAIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BRAIN / "bin"))
import remodelling  # noqa: E402


@pytest.mark.parametrize("args, module, passed", [
    (["plan", "A", "--days", "9"], "process_remodelling", ["A", "--days", "9"]),
    (["status"], "_remodelling_handoff", ["status"]),
    (["rule", "x", "defer"], "_remodelling_findings", ["rule", "x", "defer"]),
    (["bugs", "list"], "_remodelling_bugs", ["list"]),
])
def test_each_verb_reaches_its_tool(monkeypatch, args, module, passed):
    got = []
    monkeypatch.setattr(__import__(module), "main", lambda argv: got.append(argv) or 0)
    assert remodelling.main(["--mind", "/m", *args]) == 0
    assert got == [["--mind", "/m", *passed]]


def test_the_command_is_routed_and_an_unknown_verb_is_refused(tmp_path):
    run = lambda *a: subprocess.run(  # noqa: E731
        [str(BRAIN / "bin" / "pyauto-brain"), "remodelling", *a], capture_output=True, text=True,
        timeout=60)
    (tmp_path / "batches").mkdir()
    assert run("--mind", str(tmp_path), "list").returncode == 0
    bad = run("nope")
    assert bad.returncode == 2 and "no verb 'nope'" in bad.stderr
