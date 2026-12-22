"""PyAutoBrain#914: a closed live shift starts the page rebuild once, after its
record is pushed; late arrivals at most once more. Nothing it does can cost a
shift its close."""

from __future__ import annotations

import json

import pytest

import test_orchestrator_closeout as tc
from test_orchestrator_closeout import FIT8, Agents
from test_orchestrator_digest import orch
from test_shift_end_sweep import FakeGH, _close, _merged_shift
from _shift_fixtures import at as _at

t = tc.t
REPO, WORKFLOW = "example-org/example-board", "board.yml"
START = ["gh", "workflow", "run", WORKFLOW, "-R", REPO]
PUSHED = {"committed": "abc"}
LIVE, SHADOW = {}, {"shadow": {"value": "yes"}}


@pytest.fixture
def gh(monkeypatch, tmp_path):
    cfg = tmp_path / "shift_board.yaml"
    cfg.write_text(f"repo: {REPO}\nworkflow: {WORKFLOW}\n")
    monkeypatch.delenv(orch.BOARD_ENV)
    monkeypatch.setattr(orch, "BOARD_CONFIG", cfg)
    monkeypatch.setattr(orch, "_sweep_cfg", dict)
    fake = FakeGH()
    monkeypatch.setattr(orch._sweep, "run_gh", fake)
    return fake


def starts(gh):
    return gh.of("gh", "workflow", "run")


@pytest.fixture
def pushed(monkeypatch):
    """Every Mind commit is pushed; `fail` makes the push raise instead."""
    state = {"fail": False, "commits": 0}

    def commit(*a, **k):
        state["commits"] += 1
        if state["fail"]:
            raise orch._mind_writer.MindWriteError("push rejected")
        return dict(PUSHED)
    monkeypatch.setattr(orch._mind_writer, "commit_ledger", commit)
    monkeypatch.setattr(orch, "_record_rel", lambda *a: "batches/x.md")
    return state


def _closed(tmp_path, extra=""):
    mind, brief, home, sp = _merged_shift(tmp_path, {"named": FIT8 + "\n", "picked": ""}, extra)
    return mind, brief, _close(mind, brief, home, sp)


def _late(mind, brief, slot, minutes, monkeypatch, *lines):
    """One late sweep with `lines` for the record and an op waiting to be pushed."""
    monkeypatch.setattr(orch, "ledger_unreported", lambda s: [{"file": n} for n in lines])
    monkeypatch.setattr(orch._digest, "report_line", lambda e: "- " + e["file"])
    monkeypatch.setattr(orch._mind_writer, "pending_ops", lambda s: ["op"])
    return orch.late_sweep(brief, mind, slot, _at(minutes), poster=t.Poster(), agents=Agents())


def test_the_close_starts_it_once_after_the_digest_is_posted(tmp_path, gh, pushed, monkeypatch):
    order = []
    real, post = orch._sweep.dispatch, orch.post_once
    monkeypatch.setattr(orch._sweep, "dispatch",
                        lambda *a, **k: (order.append("start"), real(*a, **k))[1])
    monkeypatch.setattr(orch, "post_once", lambda *a, **k: (order.append("post"), post(*a, **k))[1])
    mind, brief, slot = _closed(tmp_path)
    assert starts(gh) == [START] and order.index("post") < order.index("start")
    assert json.loads((slot / orch.BOARD_MARKER).read_text())["ok"] is True
    (slot / orch.DIGEST_MARKER).unlink()              # a crash lost the digest: the close reruns
    orch.finish_shift(brief, mind, slot, _at(182), poster=t.Poster(), agents=Agents())
    assert starts(gh) == [START]


def test_a_failed_push_starts_nothing_and_the_digest_still_goes(tmp_path, gh, pushed, monkeypatch):
    pushed["fail"] = True
    mind, brief, slot = _closed(tmp_path)
    assert pushed["commits"] and starts(gh) == []
    assert (slot / orch.DIGEST_MARKER).exists()
    pushed["fail"] = False                            # the late sweep lands the record
    _late(mind, brief, slot, 183, monkeypatch)
    assert starts(gh) == [START]


def test_late_sweeps_start_it_once_more_and_only_for_the_record(tmp_path, gh, pushed, monkeypatch):
    mind, brief, slot = _closed(tmp_path)
    _late(mind, brief, slot, 183, monkeypatch)        # an unrelated op: not the record
    assert starts(gh) == [START]
    for minutes in (184, 185, 186):
        _late(mind, brief, slot, minutes, monkeypatch, f"late {minutes}")
    assert starts(gh) == [START, START]


def test_a_shadow_shift_closes_without_starting_it(tmp_path, gh, pushed, monkeypatch):
    monkeypatch.setattr(orch._brief, "is_shadow", lambda b: True)
    mind, brief, slot = _closed(tmp_path)
    assert (slot / orch.DIGEST_MARKER).exists() and pushed["commits"]
    assert starts(gh) == []


def test_late_arrivals_start_it_at_most_once_more(tmp_path, gh):
    for _ in range(3):
        orch._board_dispatch(tmp_path, LIVE, PUSHED, _at(1))
        orch._board_dispatch(tmp_path, LIVE, PUSHED, _at(2), orch.BOARD_LATE_MARKER)
    assert starts(gh) == [START, START]


@pytest.mark.parametrize("ledger", [None, {}, {"committed": None, "ops": 0},
                                    {"committed": None, "error": "push rejected"}])
def test_a_record_that_was_not_pushed_starts_nothing(tmp_path, gh, ledger):
    assert orch._board_dispatch(tmp_path, LIVE, ledger, _at(1)) is None
    assert starts(gh) == [] and not (tmp_path / orch.BOARD_MARKER).exists()


def test_a_shadow_or_fake_shift_starts_nothing(tmp_path, gh, monkeypatch):
    monkeypatch.setattr(orch._brief, "is_shadow", lambda b: b is SHADOW)
    assert orch._board_dispatch(tmp_path, SHADOW, PUSHED, _at(1)) is None
    for mode in (orch.FAKE_DRY, orch.FAKE_LIVE_ATTENTION):
        monkeypatch.setenv(orch.FAKE_ENV, mode)
        assert orch._board_dispatch(tmp_path, LIVE, PUSHED, _at(1)) is None
    assert starts(gh) == []


def test_a_failed_start_is_kept_and_never_retried(tmp_path, gh):
    gh.dispatch_err = "HTTP 403: Resource not accessible"
    assert orch._board_dispatch(tmp_path, LIVE, PUSHED, _at(1))["ok"] is False
    assert "403" in json.loads((tmp_path / orch.BOARD_MARKER).read_text())["error"]
    assert orch._board_dispatch(tmp_path, LIVE, PUSHED, _at(2)) is None
    assert len(starts(gh)) == 1


def test_an_error_never_reaches_the_close(tmp_path, gh, monkeypatch):
    def boom(cfg, **k):
        raise RuntimeError("no")
    monkeypatch.setattr(orch._sweep, "dispatch", boom)
    assert orch._board_dispatch(tmp_path, LIVE, PUSHED, _at(1)) == {
        "ok": False, "error": "RuntimeError: no"}


@pytest.mark.parametrize("text", ["", "repo: ''\nworkflow: b.yml\n", "repo: x\nworkflow: b.yml\n",
                                  "repo: a/b\nworkflow: '--ref x'\n", ": ["])
def test_a_blank_or_broken_setting_turns_it_off(tmp_path, gh, text):
    orch.BOARD_CONFIG.write_text(text)
    assert orch._board_cfg() == {}


def test_the_shipped_setting_names_the_board_workflow(monkeypatch):
    monkeypatch.delenv(orch.BOARD_ENV)
    root = orch.BOARD_CONFIG.parents[1]
    assert (root / ".github" / "workflows" / orch._board_cfg()["workflow"]).is_file()
