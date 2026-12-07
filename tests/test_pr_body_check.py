"""bin/pr_body_check.py — a PR body must close exactly the task's issue."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

BIN = Path(__file__).resolve().parents[1] / "bin"
sys.path.insert(0, str(BIN))
import pr_body_check as pbc  # noqa: E402

ISSUE = "ExampleOrg/ExampleRepo#42"


def _run(tmp_path, body, issue=ISSUE):
    f = tmp_path / "body.md"
    f.write_text(body)
    return subprocess.run(
        [sys.executable, str(BIN / "pr_body_check.py"), "--body-file", str(f), "--issue", issue],
        capture_output=True,
        text=True,
    )


def test_right_issue_passes(tmp_path):
    r = _run(tmp_path, "## Summary\nDoes the thing.\n\nCloses #42\n")
    assert r.returncode == 0, r.stdout
    assert "exampleorg/examplerepo#42" in r.stdout


def test_wrong_issue_fails_and_names_both(tmp_path):
    r = _run(tmp_path, "Closes #41\n")
    assert r.returncode == 1
    assert "#41" in r.stdout and "#42" in r.stdout


def test_no_keyword_fails(tmp_path):
    r = _run(tmp_path, "Related to #42, see the issue.\n")
    assert r.returncode == 1
    assert "none" in r.stdout


def test_two_issues_fail(tmp_path):
    r = _run(tmp_path, "Fixes #42\nResolves #43\n")
    assert r.returncode == 1


def test_cross_repo_form(tmp_path):
    assert _run(tmp_path, "closes exampleorg/examplerepo#42").returncode == 0
    # Same number in another repo is a different issue.
    r = _run(tmp_path, "Closes OtherOrg/OtherRepo#42")
    assert r.returncode == 1
    assert "otherorg/otherrepo#42" in r.stdout


def test_url_form(tmp_path):
    body = "Resolved: https://github.com/ExampleOrg/ExampleRepo/issues/42\n"
    assert _run(tmp_path, body).returncode == 0
    assert _run(tmp_path, body, "https://github.com/ExampleOrg/ExampleRepo/issues/42").returncode == 0
    assert _run(tmp_path, body.replace("/42", "/7")).returncode == 1


@pytest.mark.parametrize("kw", ["close", "CLOSED", "fix", "Fixed", "resolve", "fixes:"])
def test_keyword_variants(kw):
    assert pbc.closed_issues(f"{kw} #42", "a/b") == {("a/b", 42)}


def test_non_keywords_ignored():
    assert pbc.closed_issues("prefix #42, refs #43, unclosed #44, fixture #45", "a/b") == set()


def test_bad_issue_exits_2(tmp_path):
    assert _run(tmp_path, "Closes #42", issue="42").returncode == 2


def test_stdin_body():
    r = subprocess.run(
        [sys.executable, str(BIN / "pr_body_check.py"), "--body-file", "-", "--issue", ISSUE],
        input="Fixes #42",
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0


def test_allow_none_passes_empty_but_not_wrong():
    assert pbc.check("No keywords here.", ISSUE, allow_none=True)[0]
    assert not pbc.check("No keywords here.", ISSUE)[0]
    assert not pbc.check("Closes #41", ISSUE, allow_none=True)[0]
    assert pbc.check("Closes #42", ISSUE, allow_none=True)[0]
