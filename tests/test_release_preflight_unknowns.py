"""`release validate` stage 0: a checkout Heart could not read holds the release.

Heart writes null for a checkout git could not read. The preflight counted null as 0, so
such a library looked clean and nobody was told. Since the ruling of 2027-01-02 it blocks.
Offline: a fake `pyauto-heart` on PATH.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path

import pytest

BRAIN_HOME = Path(__file__).resolve().parents[1]
VALIDATE = BRAIN_HOME / "agents" / "conductors" / "release" / "validate.sh"
LIBRARIES = re.search(r"^LIBRARIES=\((.*?)\)", VALIDATE.read_text(), re.M | re.S)[1].split()
LIB = LIBRARIES[0]
CLEAN = {"branch": "main", "dirty_real": 0, "dirty_files": 0, "behind": 0}


def preflight(tmp_path, repo_state=CLEAN, conclusion="success", status=None, others=CLEAN):
    """(exit code, blockers, unknowns) with this state for the first library and `others`
    for the rest, or with `status` for the whole of what Heart prints."""
    repos = {lib: {"ci_status": {"conclusion": "success"}, "repo_state": others}
             for lib in LIBRARIES}
    repos[LIB] = {"ci_status": {"conclusion": conclusion}, "repo_state": repo_state}
    (tmp_path / "status.json").write_text(
        json.dumps({"repos": repos}) if status is None else status)
    fake = tmp_path / "bin" / "pyauto-heart"
    fake.parent.mkdir()
    fake.write_text(f'#!/usr/bin/env bash\n[ "$1" = status ] && cat "{tmp_path}/status.json"\n'
                    "exit 0\n")
    fake.chmod(0o755)
    env = dict(os.environ, PATH=f"{fake.parent}{os.pathsep}{os.environ['PATH']}")
    r = subprocess.run(["bash", str(VALIDATE), "--json"], capture_output=True, text=True,
                       env=env, timeout=120)
    out = json.loads(r.stdout)
    return (r.returncode, out.get("blockers", []),
            out["warnings"] if "warnings" in out else out["preflight"]["warnings"])


@pytest.mark.parametrize("repo_state, said", [
    ({**CLEAN, "dirty_real": None, "dirty_files": None, "error": "git status failed"},
     [f"{LIB}: dirty count not read by Heart (git status failed) — not assuming clean"]),
    ({**CLEAN, "behind": None},
     [f"{LIB}: behind count not read by Heart — not assuming up-to-date"]),
    ({"branch": "main", "dirty_files": None},
     [f"{LIB}: dirty count not read by Heart — not assuming clean"]),
    ({**CLEAN, "behind": "many"},
     [f"{LIB}: behind count unparseable ('many') — not assuming up-to-date"]),
])
def test_a_checkout_heart_could_not_read_blocks(tmp_path, repo_state, said):
    assert preflight(tmp_path, repo_state) == (3, said, [])


@pytest.mark.parametrize("repo_state", [
    CLEAN,
    {"branch": "main"},   # an older snapshot leaves a clean count out
])
def test_a_clean_checkout_passes(tmp_path, repo_state):
    assert preflight(tmp_path, repo_state) == (0, [], [])


@pytest.mark.parametrize("repo_state", [{"present": False}, {}])
def test_a_runner_with_no_library_checkout_is_not_blocked(tmp_path, repo_state):
    """The nightly's runner checks out only the Brain and Heart: blocking on a checkout
    that is not there would stop every nightly release."""
    assert preflight(tmp_path, repo_state, others=repo_state) == (0, [], [
        f"{lib}: no checkout observed by Heart — not assuming clean or up-to-date"
        for lib in LIBRARIES])


def test_a_ci_conclusion_not_known_yet_is_said_and_does_not_block(tmp_path):
    assert preflight(tmp_path, conclusion=None) == (0, [], [f"{LIB}: CI conclusion unknown"])


@pytest.mark.parametrize("status", ["", "{}", "not json"])
def test_no_snapshot_blocks(tmp_path, status):
    rc, blockers, _ = preflight(tmp_path, status=status)
    assert rc == 3 and blockers[0].startswith("no Heart state snapshot")
    assert blockers[1:] == [f"{lib}: status unknown (not observed by Heart)" for lib in LIBRARIES]


def test_a_null_beside_a_real_fault_hides_neither(tmp_path):
    rc, blockers, unknowns = preflight(tmp_path, {**CLEAN, "dirty_real": None, "behind": 2})
    assert rc == 3 and unknowns == []
    assert "dirty count not read" in blockers[0]
    assert blockers[1:] == [f"{LIB}: 2 commit(s) behind origin"]
