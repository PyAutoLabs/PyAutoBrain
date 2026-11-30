"""M6 review (PyAutoBrain#780): the docs/-only merge limit, one mechanical check.

`pyauto-brain docs-scope` exits non-zero for a `docs:` hygiene task whose PR
touches a path outside `docs/` (or whose files cannot be read). The watcher's
close-out guard and `/prm`'s in-turn tiered merge run the same check.
"""

from __future__ import annotations

import json
import subprocess
from types import SimpleNamespace

import pytest

from _helpers import BRAIN_HOME, load_module

scope = load_module("docs_scope", "bin/docs_scope.py")
PR = "demo-org/demo_lib#7"
KEY = "docs:demo_lib:docs/api/data.rst:demopkg.Gone"


def _gh(rows=None, rc=0):
    calls = []

    def run(argv, **kw):
        calls.append(argv)
        out = "\n".join(json.dumps(r) for r in (rows or []))
        return SimpleNamespace(returncode=rc, stdout=out, stderr="boom" if rc else "")
    run.calls = calls
    return run


@pytest.mark.parametrize("rows, code", [
    pytest.param([{"filename": "docs/api/data.rst", "previous_filename": None}], 0,
                 id="docs-only"),
    pytest.param([{"filename": "docs/api/data.rst"}, {"filename": "demopkg/core.py"}], 1,
                 id="a-source-file"),
    pytest.param([{"filename": "docs/api/new.rst", "previous_filename": "demopkg/old.rst"}], 1,
                 id="renamed-from-outside-docs"),
])
def test_docs_scope_exit_codes(rows, code, capsys):
    assert scope.main([PR, "--source-key", KEY], run=_gh(rows)) == code
    if code:
        assert "outside docs/" in capsys.readouterr().out


def test_unreadable_files_cannot_tell():
    assert scope.main([PR, "--source-key", KEY], run=_gh(rc=1)) == 2


def test_a_task_that_is_not_docs_passes_without_reading_github():
    run = _gh(rc=1)
    assert scope.main([PR, "--source-key", "crlf:demo_lib:bin/run.sh"], run=run) == 0
    assert run.calls == []


def test_the_key_is_read_from_the_prompt(tmp_path):
    prompt = tmp_path / "maint_docs.md"
    prompt.write_text(f"# Fix\n\nConsequence: glance\nSource-key: {KEY}\n\nbody\n")
    run = _gh([{"filename": "demopkg/core.py"}])
    assert scope.main([PR, "--prompt", str(prompt)], run=run) == 1
    assert "pulls/7/files" in " ".join(run.calls[0])


def test_the_cli_dispatches_docs_scope():
    r = subprocess.run([str(BRAIN_HOME / "bin" / "pyauto-brain"), "docs-scope", PR,
                        "--source-key", "refs:x:y:z"], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert "not a docs: task" in r.stdout


def test_prm_tiered_merge_runs_the_check():
    text = (BRAIN_HOME / "skills" / "prm" / "reference.md").read_text()
    tiered = text.split("## Tiered merge", 1)[1].split("\n## ", 1)[0]
    assert "pyauto-brain docs-scope" in tiered and "--prompt" in tiered
