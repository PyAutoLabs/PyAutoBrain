"""`release validate` stage 0: a count Heart could not read is said, never read as clean.

Heart writes null for a checkout git could not read. The preflight counted null as 0, so
such a library looked clean and nobody was told. Offline: a fake `pyauto-heart` on PATH.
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


def preflight(tmp_path, repo_state):
    """(exit code, blockers, unknowns) with `repo_state` for the first library."""
    repos = {lib: {"ci_status": {"conclusion": "success"}, "repo_state": CLEAN}
             for lib in LIBRARIES}
    repos[LIB]["repo_state"] = repo_state
    (tmp_path / "status.json").write_text(json.dumps({"repos": repos}))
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
    ({"present": False},
     [f"{LIB}: checkout not observed by Heart — not assuming clean or up-to-date"]),
    (CLEAN, []),
    ({"branch": "main"}, []),   # an older snapshot leaves a clean count out
])
def test_an_unread_count_is_an_unknown_and_does_not_block(tmp_path, repo_state, said):
    assert preflight(tmp_path, repo_state) == (0, [], said)


def test_a_null_beside_a_real_fault_hides_neither(tmp_path):
    rc, blockers, unknowns = preflight(tmp_path, {**CLEAN, "dirty_real": None, "behind": 2})
    assert rc == 3 and blockers == [f"{LIB}: 2 commit(s) behind origin"]
    assert len(unknowns) == 1 and "dirty count not read" in unknowns[0]
