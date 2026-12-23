"""Local history fixtures for the discovery stage. No library imports."""

import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "agents" / "physiology"))
from _remodelling_discovery import discover

sys.path.pop(0)


def git(repo, *args):
    return subprocess.check_output(["git", "-C", repo, *args], text=True).strip()


def commit(repo, changes):
    for path, code in changes.items():
        file = repo / path
        file.parent.mkdir(exist_ok=True, parents=True)
        file.write_text(code)
    git(repo, "add", ".")
    git(
        repo,
        "-c",
        "user.name=Replay",
        "-c",
        "user.email=test@example.org",
        "commit",
        "-qm",
        "edit",
    )
    return git(repo, "rev-parse", "HEAD")


def pair(value):
    source = f"def apply(x):\n    return x + settings.get('offset', {value})\n"
    return {"a.py": "import b\n" + source, "b.py": source}


@pytest.fixture
def history(tmp_path):
    git(tmp_path, "init", "-q")
    base = commit(tmp_path, pair(0))
    first = commit(tmp_path, pair(1))
    tip = commit(tmp_path, pair(2))
    return tmp_path, base, first, tip


def test_repeated_changes_with_evidence_and_dirty_checkout(history):
    repo, base, first, tip = history
    (repo / "a.py").write_text("staged")
    git(repo, "add", "a.py")
    (repo / "a.py").write_text("dirty")
    (repo / "local").write_text("private")

    def snapshot():
        return {p: p.read_bytes() for p in repo.rglob("*") if p.is_file()}

    before = snapshot()
    report = discover(repo, base, tip)
    assert report == discover(repo, base, tip)
    assert snapshot() == before
    (lead,) = report["leads"]
    assert [e["commit"] for e in lead["events"]] == [tip, first]
    event = lead["events"][0]
    assert event["imports"] == [["a.py", "b.py"]]
    assert event["same_shape"]
    assert event["shared_lookup_keys"] == ["offset"]
    assert event["edits"]["a.py"]["symbols"] == ["apply"]


def test_rename_keeps_earlier_symbol_locations(history):
    repo, base, first, tip = history
    git(repo, "mv", "b.py", "renamed file.py")
    move = commit(repo, {})
    end = commit(
        repo,
        {
            "a.py": "def apply(x): return forward(x)\n",
            "renamed file.py": "def apply(x): return x if x else 2\n",
        },
    )
    report = discover(repo, base, end)
    assert report["renames"] == [[move, "b.py", "renamed file.py"]]
    (lead,) = report["leads"]
    assert [e["commit"] for e in lead["events"]] == [end, tip, first]
    signals = lead["events"][0]["edits"]
    assert "single call" in signals["a.py"]["signals"][0]
    assert "conditional" in signals["renamed file.py"]["signals"][0]
    assert "b.py" in lead["events"][-1]["edits"]


def test_unchanged_syntax_and_broad_churn(history):
    repo, _, first, tip = history
    end = commit(
        repo,
        {k: v.replace(" + ", "+").replace("\n", "\r\n") for k, v in pair(2).items()},
    )
    report = discover(repo, first, end)
    assert not report["leads"]
    assert [item[-1] for item in report["skipped"]] == ["unchanged syntax"] * 2
    wide = discover(repo, first, end, width=1)
    assert not wide["leads"] and wide["files_seen"] == 0
    assert [row[-1] for row in wide["skipped"]] == ["broad Python change"] * 2


@pytest.mark.parametrize(
    "option,reason",
    [("files", "file budget"), ("commits", "commit budget"), ("size", "byte limit")],
)
def test_limits_never_emit_partial_pair(history, option, reason):
    repo, base, _, tip = history
    report = discover(repo, base, tip, **{option: 1})
    assert not report["leads"]
    assert reason in str(report["gaps"] + report["skipped"])


def test_generated_and_unparseable_files(history):
    repo, _, _, tip = history
    end = commit(repo, {"a.py": "# @generated\nx = 3", "b.py": "def broken("})
    report = discover(repo, tip, end)
    assert [row[-1] for row in report["skipped"]] == ["generated header", "SyntaxError"]


def test_shallow_missing_and_quiet_ranges(history):
    repo, base, _, tip = history
    quiet = discover(repo, tip, tip)
    assert quiet["commits_seen"] == 0 and not quiet["leads"] and not quiet["gaps"]
    assert discover(repo, "no-such-ref", tip)["gaps"]
    (repo / ".git/shallow").write_text(tip + "\n")
    assert "shallow history" in discover(repo, base, tip)["gaps"]
    with pytest.raises(ValueError):
        discover(repo, base, tip, files=0)


def test_disjoint_edits_are_not_a_recurring_symbol(history):
    repo, _, _, tip = history

    def modules(a, b):
        code = f"def f(): return {a}\ndef g(): return {b}\n"
        return {"a.py": code, "b.py": code}

    base = commit(repo, modules(1, 1))
    commit(repo, modules(1, 2))
    end = commit(repo, modules(2, 2))
    report = discover(repo, base, end)
    assert report["pairs_without_signals"] == 1
    assert not report["leads"]


def test_deleted_path_reuse_does_not_join_unrelated_histories(history):
    repo, _, first, tip = history
    (repo / "b.py").unlink()
    commit(repo, {})
    commit(repo, pair(5))
    end = commit(repo, pair(6))
    assert not discover(repo, first, end)["leads"]
