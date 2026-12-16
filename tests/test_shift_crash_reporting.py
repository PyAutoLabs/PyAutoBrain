"""Regression cases for the 12 December Growth pilot (Brain #858)."""
import json

import pytest

from _shift_fixtures import NOW, PROMPT, orch
import _codex
import _digest


def test_codex_exit_without_marker_and_late_usage(tmp_path):
    slot = tmp_path / "pilot"
    leases = slot / "leases"
    leases.mkdir(parents=True)
    sid = "codex:" + "1" * 32
    session = _codex.session_dir(sid, tmp_path)
    session.mkdir(parents=True)
    _codex.write_json(session / "state.json", dict(agent_id=sid, state="error",
                                                  returncode=7, error="private"))
    lease = dict(task="sed", agent_id=sid, session_id=sid, pid=0, backend="codex",
                 started=orch._iso(NOW), expires=orch._iso(NOW),
                 launch=dict(reserve=180000, pick={"path": "draft/sed.md"}))
    (leases / "sed.json").write_text(json.dumps(lease))
    c = orch.read_counters(slot)

    def reap():
        c["usage_unavailable"] = []
        orch._reap(slot, c, NOW, 0, orch.AgentsView(home=tmp_path),
                   lambda key: _codex.usage(key, tmp_path))

    reap()
    assert c["pending_redispatch"] == ["sed"]
    assert c["usage_unavailable"] == [sid]
    assert orch._committed_tokens(c) == 180000
    assert "CLI exit 7" in _digest.worker_lines(c)[0]
    assert "private" not in json.dumps(c)
    assert _digest.counter_values({}, c)["tokens"].startswith("unknown")
    c["pending_redispatch"].clear()  # grant expired
    event = dict(type="turn.completed", usage=dict(input_tokens=90, cached_input_tokens=20,
                                                   output_tokens=30))
    (session / "events.jsonl").write_text(json.dumps(event))
    reap()
    reap()
    assert c["tokens"] == orch._committed_tokens(c) == 100
    assert not c["pending_redispatch"] and c["sessions"] == 1
    assert _digest.task_state("sed", c, None)[0].startswith(_digest.NOT_REDISPATCHED)


@pytest.mark.parametrize("keys", [("claude",), ("codex:1",), ("claude", "codex:2")])
@pytest.mark.parametrize("live", [False, True])
def test_crash_survives_final_plan(keys, live):
    workers = [dict(task="sed", key=k, exits=["spawned", "crashed"]) for k in keys]
    c = dict(workers=workers, backlog_gates={"named": {"draft/sed.md": "no draft"}},
             refusals=[dict(task="sed", why="token usage unavailable", at="17:42")])
    state, tier = _digest.task_state("sed", c, None, live=live)
    assert state.startswith(_digest.NOT_REDISPATCHED) and not tier
    assert "token usage unavailable" in state
    assert _digest.task_state("sed", c, None, lease={})[0] == _digest.STILL_OUT
    c["outcomes"] = {"sed": {"prs": [], "merged": []}}
    assert _digest.task_state("sed", c, None)[0].startswith("finished")
    c["outcomes"].clear()
    c["workers"] = []
    assert "skipped: no draft" in _digest.task_state("sed", c, None)[0]


def test_only_previously_settled_pr_is_excluded():
    old, new = "https://example.org/pull/1", "https://example.org/pull/2"
    c = dict(outcomes={"t": dict(carried_from="before", prs=[old, new])},
             closeouts={old: dict(settled="merged"), new: dict(state="merged")},
             github={url: dict(in_window=True) for url in (old, new)})
    assert [row["url"] for row in _digest.merged_prs(c)] == [new]
    assert _digest.counter_values({}, c)["merges"] == 1
    assert _digest.settled_prs(c) == {old}


@pytest.mark.parametrize("case", ["ours", "stale", "human", "other", "held", "missing", "retired"])
def test_retry_after_claim_move(tmp_path, monkeypatch, case):
    session = {"human": "desktop", "other": "shift worker yesterday (a)"}.get(
        case, "shift worker pilot (a)")
    sections = {"sed": dict(session=session, prompt="active/sed.md", repos=["PyAutoBrain"])}
    if case == "held":
        sections["other"] = dict(repos=["PyAutoBrain"], session="desktop")
    if case == "retired":
        sections.clear()
    claims = dict(sections=sections, drafts=set(), active=set(sections))
    monkeypatch.setattr(orch, "origin_claims", lambda *a, **kw: claims)
    body = PROMPT.format(name="sed")
    monkeypatch.setattr(orch._brief, "origin_text", lambda *a: None if case == "missing" else body)
    records = [] if case == "ours" else [{"path": "draft/feature/pyautobrain/sed.md"}]
    kept, rejected = orch.on_origin(records, tmp_path, {"sed"}, slot_name="pilot", retries=["sed"])
    if case in {"ours", "stale"}:
        assert [r["path"] for r in kept] == ["active/sed.md"]
        assert "resume" not in kept[0] and not rejected
        brief = {"tasks": {"children": [{"text": "draft/feature/pyautobrain/sed.md"}]}}
        admitted, refused, _ = orch._brief.scope(kept, brief)
        assert admitted == kept, refused
    else:
        assert not kept and rejected


def test_merge_window_starts_at_dispatch():
    from datetime import timedelta

    urls = [f"https://example.org/pull/{i}" for i in range(4)]
    c = dict(outcomes={"t": dict(prs=urls)}, github={})

    def state(url):
        at = NOW + timedelta(seconds=urls.index(url) - 1)
        return dict(state="MERGED", mergedAt=orch._iso(at))

    orch._github_merges(c, NOW + timedelta(seconds=1), state, start=NOW)
    assert [m["url"] for m in _digest.merged_prs(c)] == urls[1:3]


def test_closed_retry_launch_failure_preserves_crash_and_current_hold():
    counters = dict(
        workers=[dict(task="sed", exits=["spawned", "crashed"]),
                 dict(task="sed", exits=["launch-failed"])],
        refusals=[dict(task="sed", why="spawn failed", at="17:42")],
        backlog_gates={"named": {"draft/sed.md": "no draft"}},
    )
    state, _ = _digest.task_state("sed", counters, None)
    assert state.startswith(_digest.NOT_REDISPATCHED) and "spawn failed" in state
    hold = "retry held: active prompt is not owned by this shift"
    counters["backlog_gates"]["origin"] = {"active/sed.md": hold}
    assert _digest.task_state("sed", counters, None)[0].endswith(hold)
