"""Autonomic (master orchestrator)'s attention: its rules and record (epic
physiology-life, phase 5a, PyAutoBrain#833).

Nothing here starts a session or applies a repair: phase 5a fixes in code which
reflexes earn a session, the caps and the token sub-budget, the allowed steering
commands and repair ops, and the `interventions.jsonl` record the digest shows.
The watcher's tick does not call `_attention` yet. Fictional fixtures only.
"""

from __future__ import annotations

import datetime as _dt
import json
import sys
from pathlib import Path

import pytest

import test_orchestrator_dispatch as d  # noqa: E402 — the fake-shift fixtures
from test_orchestrator_dispatch import _brief  # noqa: E402
import _digest  # noqa: E402

BRAIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BRAIN / "agents" / "physiology"))
import _attention as att  # noqa: E402
import _reflexes  # noqa: E402

NOW = _dt.datetime(2026, 12, 8, 9, 0, tzinfo=_dt.timezone.utc)


def _brief_of(**kv) -> dict:
    return {k: {"value": str(v), "children": []} for k, v in kv.items()}


def _anomaly(reflex="worker-blocked", subject="t1", since="2026-12-08T08:50:00Z"):
    return {"reflex": reflex, "subject": subject, "since": since}


ON = att.budget(_brief_of(**{"attention": "on", "token-budget": 2_000_000}))


# --- the allowlists ----------------------------------------------------------------

def test_attended_and_never_attended_reflexes_split_every_reflex():
    assert set(att.ATTENTION_REFLEXES) == {"worker-blocked", "mind-checkout",
                                           "early-close-held", "idle-with-room",
                                           "ledger-stuck", "refusal-repeats"}
    assert set(att.NEVER_ATTENDED) == {"watcher-silent", "token-burn", "ral-breach"}
    assert set(att.ATTENTION_REFLEXES) | set(att.NEVER_ATTENDED) == set(_reflexes.REFLEXES)
    assert not set(att.ATTENTION_REFLEXES) & set(att.NEVER_ATTENDED)


def test_allowed_commands_are_the_ruled_subset_never_add():
    assert att.ALLOWED_COMMANDS == ("pause", "resume", "drop", "cap", "kill", "stop",
                                    "clear-sweep")
    assert "add" not in att.ALLOWED_COMMANDS
    # `/go <packet>` releases RAL compute: the human's alone (phase 5).
    assert "go" not in att.ALLOWED_COMMANDS


@pytest.mark.parametrize("cmd", ["pause", "/resume", "Drop", " cap ", "kill", "stop",
                                 "clear-sweep"])
def test_an_allowed_command_passes(cmd):
    assert att.check_command(cmd) in att.ALLOWED_COMMANDS


@pytest.mark.parametrize("cmd", ["add", "/add", "merge", "", None, "pause;stop"])
def test_any_other_command_is_refused(cmd):
    with pytest.raises(att.AttentionError):
        att.check_command(cmd)


def test_repair_ops_are_exactly_the_five_reversible_ones():
    assert set(att.REPAIR_OPS) == {"drop-branchless-claim", "release-stale-lease",
                                   "refetch-mind", "add-exclude", "rekick-watcher"}
    for op in att.REPAIR_OPS:
        assert att.check_repair(op) == op


@pytest.mark.parametrize("op", ["force-push", "merge-pr", "edit-dotfile", "raise-budget",
                                "ack-heart", "", None, "refetch-mind "+"x"])
def test_any_other_repair_is_refused(op):
    with pytest.raises(att.AttentionError):
        att.check_repair(op)


@pytest.mark.parametrize("action,want", [
    ("none", "none"), ("command:pause", "command:pause"), ("command:/kill", "command:kill"),
    ("repair:refetch-mind", "repair:refetch-mind")])
def test_an_action_names_a_command_a_repair_or_none(action, want):
    assert att.check_action(action) == want


@pytest.mark.parametrize("action", ["command:add", "repair:merge-pr", "pause", "comment:x",
                                    "github:label"])
def test_an_action_off_the_lists_is_refused(action):
    with pytest.raises(att.AttentionError):
        att.check_action(action)


# --- the budget --------------------------------------------------------------------

def test_budget_defaults_on_cap_3_and_a_tenth_of_the_token_budget():
    assert att.ATTENTION_DEFAULT == _brief.ATTENTION_DEFAULT == "on"
    b = att.budget(_brief_of(**{"token-budget": 5_000_000}))
    assert b == {"on": True, "cap": 3, "tokens": 500_000, "token_budget": 5_000_000,
                 "session_minutes": 20, "session_tokens": 150_000}


def test_budget_takes_the_brief_keys():
    b = att.budget(_brief_of(**{"attention": "on", "attention-cap": 5,
                                "attention-tokens": 900_000, "token-budget": 5_000_000}))
    assert (b["on"], b["cap"], b["tokens"]) == (True, 5, 900_000)


def test_the_sub_budget_never_exceeds_the_token_budget():
    b = att.budget(_brief_of(**{"attention-tokens": 9_000_000, "token-budget": 1_000_000}))
    assert b["tokens"] == 1_000_000


def test_a_cap_on_the_token_budget_lowers_the_default_sub_budget():
    brief = _brief_of(**{"attention": "on", "token-budget": 4_000_000})
    lowered = _brief.effective(brief, {"caps": {"token-budget": {"value": 1_000_000}}})
    assert att.budget(brief)["tokens"] == 400_000
    assert att.budget(lowered)["tokens"] == 100_000


def test_no_token_budget_is_no_sub_budget():
    assert att.budget(_brief_of(attention="on"))["tokens"] == 0


# --- wants_session -----------------------------------------------------------------

def test_a_fired_attended_reflex_starts_a_session_within_its_caps():
    got = att.wants_session(_anomaly(), {}, ON)
    assert got["start"] and got["session_tokens"] == 150_000
    assert got["key"] == _reflexes.key_of(_anomaly())


@pytest.mark.parametrize("value", ["off", "OFF", "maybe"])
def test_attention_off_is_report_only(value):
    off = att.budget(_brief_of(**{"attention": value, "token-budget": 2_000_000}))
    got = att.wants_session(_anomaly(), {}, off)
    assert not got["start"] and "report only" in got["why"]


@pytest.mark.parametrize("reflex", ["watcher-silent", "token-burn", "made-up"])
def test_a_never_attended_reflex_starts_nothing(reflex):
    got = att.wants_session(_anomaly(reflex=reflex), {}, ON)
    assert not got["start"] and "never earns a session" in got["why"]


def test_one_session_per_anomaly_key():
    key = _reflexes.key_of(_anomaly())
    got = att.wants_session(_anomaly(), {"attention": {"keys": [key], "tokens": 1}}, ON)
    assert not got["start"] and "already started" in got["why"]
    # A new episode of the same reflex is a new key.
    later = _anomaly(since="2026-12-08T10:00:00Z")
    assert att.wants_session(later, {"attention": {"keys": [key], "tokens": 1}}, ON)["start"]


def test_the_event_key_is_used_when_the_anomaly_carries_one():
    got = att.wants_session({"reflex": "ledger-stuck", "key": "anomaly:ledger-stuck:x:y"},
                            {}, ON)
    assert got["key"] == "anomaly:ledger-stuck:x:y"


def test_the_cap_stops_a_fourth_session():
    counters = {"attention": {"keys": ["a", "b", "c"], "tokens": 10}}
    got = att.wants_session(_anomaly(), counters, ON)
    assert not got["start"] and "attention-cap 3 reached" in got["why"]


def test_a_spent_sub_budget_stops_a_session_and_a_short_one_is_capped_to_what_is_left():
    spent = {"attention": {"keys": ["a"], "tokens": 200_000}}
    got = att.wants_session(_anomaly(), spent, ON)
    assert not got["start"] and "attention-tokens 200000 spent" in got["why"]
    some = {"attention": {"keys": ["a"], "tokens": 150_000}}
    assert att.wants_session(_anomaly(), some, ON)["session_tokens"] == 50_000


def test_the_source_key_drops_the_episode_start():
    assert att.source_key_of(_anomaly()) == "attention:worker-blocked:t1"
    assert att.source_key_of(_anomaly(since="x")) == att.source_key_of(_anomaly())


# --- the record ----------------------------------------------------------------------

ROW = {"reflex": "worker-blocked", "anomaly": "anomaly:worker-blocked:t1:2026-12-08T08:50:00Z",
       "source_key": "attention:worker-blocked:t1", "action": "command:kill",
       "outcome": "killed the blocked worker; it re-dispatched", "draft": "draft/bug/x.md",
       "tokens": 42_000, "minutes": 6}


def test_a_row_round_trips_numbered_in_order(tmp_path):
    first = att.append_intervention(tmp_path, ROW, now=NOW)
    second = att.append_intervention(tmp_path, {**ROW, "action": ["repair:refetch-mind",
                                                                  "command:resume"]}, now=NOW)
    rows = att.read_interventions(tmp_path)
    assert rows == [first, second]
    assert [r["row"] for r in rows] == [1, 2]
    assert rows[0]["at"] == "2026-12-08T09:00:00Z"
    assert rows[0]["action"] == ["command:kill"]
    assert rows[1]["action"] == ["repair:refetch-mind", "command:resume"]
    assert list(rows[0]) == [k for k in att.ROW_FIELDS if k in rows[0]]


def test_a_row_is_bounded_and_unknown_fields_dropped(tmp_path):
    row = att.append_intervention(tmp_path, {**ROW, "outcome": "x\n" * 500, "note": "n" * 900,
                                             "secret": "dropped"}, now=NOW)
    assert "secret" not in row
    assert len(row["outcome"]) <= att.FIELD_MAX and "\n" not in row["outcome"]
    assert len(row["note"]) <= att.NOTE_MAX
    line = (tmp_path / att.INTERVENTIONS_FILE).read_text().splitlines()[0]
    assert json.loads(line) == row


@pytest.mark.parametrize("bad", [
    {"reflex": "token-burn"}, {"reflex": "watcher-silent"}, {"action": "command:add"},
    {"action": "repair:merge-pr"}, {"action": ["none"] * 6}, {"tokens": -1},
    {"tokens": "lots"}, {"minutes": True}])
def test_a_row_off_the_lists_is_refused_and_nothing_written(tmp_path, bad):
    with pytest.raises(att.AttentionError):
        att.append_intervention(tmp_path, {**ROW, **bad}, now=NOW)
    assert not (tmp_path / att.INTERVENTIONS_FILE).exists()


def test_reading_skips_corrupt_lines_and_a_missing_file_is_none(tmp_path):
    assert att.read_interventions(tmp_path) == []
    att.append_intervention(tmp_path, ROW, now=NOW)
    with (tmp_path / att.INTERVENTIONS_FILE).open("a") as f:
        f.write("{not json\n[1, 2]\n")
    att.append_intervention(tmp_path, ROW, now=NOW)
    rows = att.read_interventions(tmp_path)
    assert [r["row"] for r in rows] == [1, 2]


def test_the_module_is_imported_by_the_tick():
    # Phase 5a held attention out of the tick; phase 5b (PyAutoBrain#835) wires
    # it in through the orchestrator only.
    assert "import _attention" in (BRAIN / "agents/conductors/batch/_orchestrator.py").read_text(
        encoding="utf-8")


# --- the digest ----------------------------------------------------------------------

def test_the_digest_file_name_matches_the_record():
    assert _digest.INTERVENTIONS_FILE == att.INTERVENTIONS_FILE


def test_no_rows_no_section(tmp_path):
    assert _digest.interventions_lines(tmp_path) == []
    (tmp_path / att.INTERVENTIONS_FILE).write_text("garbage\n")
    assert _digest.interventions_lines(tmp_path) == []


def test_the_interventions_table_has_a_blank_ruling_column(tmp_path):
    slot = tmp_path / "2026-12-08-am"
    att.append_intervention(slot, ROW, now=NOW)
    att.append_intervention(slot, {**ROW, "reflex": "ledger-stuck",
                                   "action": ["repair:refetch-mind", "command:resume"],
                                   "outcome": "a | pipe <b>", "draft": ""}, now=NOW)
    lines = _digest.interventions_lines(slot)
    assert lines[:4] == ["", "### Interventions",
                         "| row | reflex | action | outcome | draft | ruling |",
                         "|---|---|---|---|---|---|"]
    assert lines[4] == ("| 1 | worker-blocked | command:kill | killed the blocked worker; "
                        "it re-dispatched | draft/bug/x.md |  |")
    assert lines[5] == ("| 2 | ledger-stuck | repair:refetch-mind, command:resume | "
                        "a \\| pipe &lt;b&gt; |  |  |")
    assert not any(ln.startswith("- finding") for ln in lines)


def test_a_source_key_in_two_shifts_is_a_finding(tmp_path):
    home = tmp_path / "home"
    att.append_intervention(home / "2026-12-06-pm", ROW, now=NOW)
    att.append_intervention(home / "2026-12-07-am", {**ROW, "source_key": "attention:other"},
                            now=NOW)
    (home / "2026-12-07-pm").mkdir(parents=True)
    (home / "2026-12-07-pm" / att.INTERVENTIONS_FILE).write_text("{corrupt\n")
    att.append_intervention(home / "2026-12-09-am", ROW, now=NOW)   # later: not counted
    here = home / "2026-12-08-am"
    att.append_intervention(here, ROW, now=NOW)
    findings = [ln for ln in _digest.interventions_lines(here) if ln.startswith("- finding")]
    assert findings == ["- finding: `attention:worker-blocked:t1` intervened on in 2 shifts "
                        "(this one and 2026-12-06-pm) — its fix is overdue"]


def test_the_digest_places_interventions_after_reflexes_and_still_validates(tmp_path):
    _mind, brief_path, _home = d._shift(tmp_path)
    brief = _brief.parse(brief_path.read_text())["brief"]
    slot = tmp_path / "home" / "shift"
    slot.mkdir(parents=True)
    (slot / "events.jsonl").write_text("")
    att.append_intervention(slot, ROW, now=NOW)
    text = _digest.build(brief, slot, {}, health=lambda url: {})
    assert text.index("### Reflexes") < text.index("### Interventions")
    assert "### Interventions" not in _digest.SECTIONS
    record = brief_path.read_text() + "\n" + text
    assert _digest.validate(record) == []


# --- the brief keys and the organ rule ----------------------------------------------

@pytest.mark.parametrize("extra", [
    "", "  - attention: on\n", "  - attention: off\n",
    "  - attention: on\n  - attention-cap: 2\n  - attention-tokens: 10000\n",
    "  - attention-tokens: 100000\n"])
def test_brief_check_accepts_the_attention_keys(tmp_path, extra):
    mind, brief, _ = d._shift(tmp_path, extra=extra)
    res = _brief.check(brief, mind)
    assert res["ok"], res["errors"]


@pytest.mark.parametrize("extra,error", [
    ("  - attention: maybe\n", "brief.attention:"),
    ("  - attention-cap: 0\n", "brief.attention-cap:"),
    ("  - attention-cap: three\n", "brief.attention-cap:"),
    ("  - attention-tokens: 0\n", "brief.attention-tokens:"),
    ("  - attention-tokens: -5\n", "brief.attention-tokens:"),
    ("  - attention-tokens: 100001\n", "brief.attention-tokens: 100001 exceeds token-budget"),
])
def test_brief_check_refuses_bad_attention_keys(tmp_path, extra, error):
    mind, brief, _ = d._shift(tmp_path, extra=extra)       # token-budget: 100000
    res = _brief.check(brief, mind)
    assert not res["ok"] and any(e.startswith(error) for e in res["errors"]), res["errors"]


def test_self_paths_cover_the_physiology_code():
    assert "agents/physiology/" in _brief.SELF_PATHS["PyAutoBrain"]
    assert "agents/conductors/batch/" in _brief.SELF_PATHS["PyAutoBrain"]


@pytest.mark.parametrize("body", [
    "Change `agents/physiology/_attention.py`.",
    "Change `PyAutoBrain/agents/physiology/_reflexes.py`.",
    "Change `/home/u/PyAutoBrain/agents/physiology/_attention.py`."])
def test_a_named_task_editing_the_physiology_code_is_refused(tmp_path, body):
    from test_batch_named_tasks import _organ
    errors, _, _ = _organ(tmp_path, body, target="PyAutoBrain",
                          repos=["PyAutoBrain", "PyAutoHeart"])
    assert errors and "watcher, writer or release path" in errors[0], errors


# --- review findings (physiology-life p5a) ---------------------------------------------

def test_attention_cap_0_means_no_session_never_the_default():
    b = att.budget(_brief_of(**{"attention-cap": 0, "token-budget": 2_000_000}))
    assert b["cap"] == 0
    got = att.wants_session(_anomaly(), {}, b)
    assert not got["start"] and "attention-cap 0 reached" in got["why"]


@pytest.mark.parametrize("anomaly", [{"reflex": "worker-blocked", "subject": "t1"},
                                     {"reflex": "worker-blocked"}, {}])
def test_an_anomaly_with_no_key_and_no_since_is_refused_not_raised(anomaly):
    got = att.wants_session(anomaly, {}, ON)
    assert not got["start"] and "no key" in got["why"] and got["key"] == ""


def _deep_line() -> str:
    return "[" * 100_000 + "]" * 100_000


def test_a_deeply_nested_line_is_skipped(tmp_path):
    att.append_intervention(tmp_path, ROW, now=NOW)
    with (tmp_path / att.INTERVENTIONS_FILE).open("a") as f:
        f.write(_deep_line() + "\n")
    assert [r["row"] for r in att.read_interventions(tmp_path)] == [1]
    lines = _digest.interventions_lines(tmp_path)
    assert lines[1] == "### Interventions" and len(lines) == 5


def test_cells_are_clipped_and_rows_capped_for_rows_written_directly(tmp_path):
    big = {"row": 1, "reflex": "r" * 5000, "action": ["a" * 5000], "outcome": "o" * 5000,
           "draft": "d" * 5000, "source_key": "k" * 5000}
    rows = [dict(big, row=i) for i in range(1, 26)]
    (tmp_path / att.INTERVENTIONS_FILE).write_text(
        "".join(json.dumps(r) + "\n" for r in rows))
    lines = _digest.interventions_lines(tmp_path)
    table = [ln for ln in lines if ln.startswith("| ") and ln[2:3].isdigit()]
    assert len(table) == _digest.INTERVENTIONS_ROWS_MAX == 20
    for ln in table:
        cells = [c.strip() for c in ln.strip("|").split(" | ")]
        assert all(len(c) <= _digest.INTERVENTIONS_CELL_MAX for c in cells), ln[:80]
    assert "- +5 more in `interventions.jsonl`" in lines


def test_a_current_file_too_large_is_a_notice_not_a_silent_drop(tmp_path, monkeypatch):
    monkeypatch.setattr(_digest, "_INTERVENTIONS_READ_MAX", 100)
    att.append_intervention(tmp_path, ROW, now=NOW)
    size = (tmp_path / att.INTERVENTIONS_FILE).stat().st_size
    assert size > 100
    assert _digest.interventions_lines(tmp_path) == [
        "", "### Interventions",
        f"- interventions file too large ({size} bytes) — read `interventions.jsonl` "
        "in the slot"]


def test_the_repeat_scan_reads_only_the_newest_30_earlier_slots(tmp_path):
    home = tmp_path / "home"
    att.append_intervention(home / "2026-10-01-am", ROW, now=NOW)        # the oldest
    for day in range(1, 31):                                              # 30 newer
        (home / f"2026-11-{day:02d}-am").mkdir(parents=True)
    here = home / "2026-12-08-am"
    att.append_intervention(here, ROW, now=NOW)
    assert not any(ln.startswith("- finding") for ln in _digest.interventions_lines(here))
    att.append_intervention(home / "2026-11-30-am", ROW, now=NOW)
    assert any("2026-11-30-am" in ln for ln in _digest.interventions_lines(here)
               if ln.startswith("- finding"))


def test_brief_check_warns_never_refuses_attention_on_with_no_token_budget(tmp_path):
    for extra in ("", "  - attention: on\n"):
        mind, brief, _ = d._shift(tmp_path / str(len(extra)), budget=0, extra=extra)
        res = _brief.check(brief, mind)
        assert res["ok"], res["errors"]
        assert any(w.startswith("brief.attention: on but no token-budget") for w in res["warnings"])
    mind, brief, _ = d._shift(tmp_path / "off", budget=0, extra="  - attention: off\n")
    res = _brief.check(brief, mind)
    assert res["ok"] and not any(w.startswith("brief.attention") for w in res["warnings"])
    mind, brief, _ = d._shift(tmp_path / "some", budget=100000)
    assert not any(w.startswith("brief.attention") for w in _brief.check(brief, mind)["warnings"])
    assert _brief.attention_warnings({"attention": {"value": "on", "children": []}})
