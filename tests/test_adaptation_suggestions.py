"""What Adaptation suggests trying next (`_suggest.py`), and how a shift takes the top one."""

from __future__ import annotations

import datetime as _dt
import json
import sys
from pathlib import Path

import pytest
import yaml

BRAIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BRAIN / "bin"))
import test_physiology_adaptation as tpa  # noqa: E402 — first: it sets the import paths

import _brief  # noqa: E402
import _experiments  # noqa: E402
import _orchestrator as orch  # noqa: E402
import _suggest as S  # noqa: E402
import adaptation  # noqa: E402
import process_adaptation as pa  # noqa: E402

TODAY = _dt.date(2026, 12, 25)


def _pulse(measurement, dataset="imaging", variant="mge", host="hpc_ral_cpu", instrument="hst",
           day="2026-10-01", **extra):
    return {"status": "current", "regime": "standard", "model_variant": "default",
            "class": "optimal", "measurement": measurement, "host_class": host,
            "likelihood": {"dataset_type": dataset, "variant": variant},
            "instrument": instrument, "measured_at": day + "T00:00:00Z", **extra}


def _runtime(seconds, **k):
    return _pulse("runtime", metric="single_jit_median", values={"single_jit_median": seconds}, **k)


def _breakdown(steps, **k):
    return _pulse("breakdown", values={f"steps.{n}": v for n, v in steps.items()}, **k)


def _gradient(status, classes=(), **k):
    return _pulse("gradient", gradient={"fd_status": status, "fd_sweep_classes": list(classes)}, **k)


RECORDS = [
    _runtime(0.1), _breakdown({"solve": 0.06, "blur": 0.03, "tiny": 0.01}),
    _gradient("fail", ["mismatch"]),
    _runtime(0.01, host="hpc_a100"), _breakdown({"solve": 0.01}, host="hpc_a100"),
    _runtime(0.02, dataset="weak", variant="isothermal"), _pulse("properties", dataset="weak",
                                                               variant="isothermal"),
    _gradient("pass", dataset="weak", variant="isothermal"),
]


def _dump(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data))


@pytest.fixture
def world(tmp_path):
    """A Mind with both boards beside it, holding a few fictional records."""
    mind = tpa.boards(tmp_path)
    pulse, insight = tmp_path / "PyAutoPulse", tmp_path / "PyAutoInsight"
    _dump(pulse / "snapshots" / "lens.json", {"summary": {"records": RECORDS}})
    _dump(insight / "snapshots" / "lens.json", {"summary": {"records": [
        {"sampler": "nss", "likelihood": {"dataset_type": "imaging", "variant": "mge"}}] * 3}})
    shard = "p@2/toy/slowish/default/ral_jax_cpu"
    _dump(insight / "snapshots" / "fit.json", {"summary": {"record_shards": [
        {"id": shard, "path": f"records/{shard}.json"}]}})
    _dump(insight / "snapshots" / "fit" / "records" / f"{shard}.json", {"records": [
        {"scientific": {"acceptance": a}, "timings": {"total_s": 2.0}}
        for a in ["accepted"] * 2 + ["rejected"] * 8]})
    _dump(insight / "sampler_candidates.json", [
        {"id": "newone", "name": "NewOne", "family": "nested", "integration_status": "prospective"},
        {"id": "slowish", "name": "Slowish", "integration_status": "integrated"}])
    return mind


def _suggest(mind, **k):
    k.setdefault("closed", Path("/nonexistent"))
    return S.suggest(mind, gpu=k.pop("gpu", False), today=TODAY, **k)


def _by_id(found):
    return {s["id"]: s for s in found}


def _row(step_task, outcome, slot="2026-11-01-am", state="finished", organ="pulse", **extra):
    step = pa.step_id(organ, pa.SELF_DIRECTED, step_task)
    return {"id": f"{slot}/{step}", "slot": slot, "kind": _experiments.EXPERIMENT, "step": step,
            "programme": organ, "campaign": pa.SELF_DIRECTED, "state": state, "tokens": None,
            "started": f"{slot[:10]}T09:00:00Z", "finished": f"{slot[:10]}T09:30:00Z",
            "proposed_outcome": outcome, "finding": "what it found", **extra}


def _record(monkeypatch, *rows):
    monkeypatch.setattr(_experiments, "read", lambda _t: (list(rows), []))
    monkeypatch.setattr(_experiments, "current", lambda r: r)


def test_each_source_gives_a_whole_suggestion(world):
    found = _by_id(_suggest(world))
    assert set(found) == {"speed-imaging-mge-cpu-solve", "speed-imaging-mge-cpu-blur",
                          "speed-imaging-mge-gpu-solve", "check-imaging-mge",
                          "gradient-imaging-mge", "sampler-newone", "settings-slowish"}
    for s in found.values():
        assert s["question"].endswith(("?", "setting."))
        assert all(s[k]["why"] and 0 <= s[k]["score"] <= 3
                   for k in ("value", "unknown", "cost", "relevance"))
        assert s["first"] and s["rule"] and s["stop"] and s["runs"] >= 1
    assert "60%" in found["speed-imaging-mge-cpu-solve"]["value"]["why"]
    assert "2 of 10 accepted" in found["settings-slowish"]["unknown"]["why"]
    assert "3 recorded" in found["check-imaging-mge"]["relevance"]["why"]


def test_the_order_is_by_score_with_held_last_and_repeats_exactly(world):
    found = _suggest(world)
    assert [s["id"] for s in found] == [s["id"] for s in _suggest(world)]
    open_ = [s for s in found if not s["held"]]
    assert found[:len(open_)] == open_
    assert [s["score"] for s in open_] == sorted((s["score"] for s in open_), reverse=True)


def test_gpu_work_is_held_only_without_a_gpu(world):
    assert "needs a GPU" in _by_id(_suggest(world))["speed-imaging-mge-gpu-solve"]["held"]
    assert _by_id(_suggest(world, gpu=True))["speed-imaging-mge-gpu-solve"]["held"] == ""


def test_an_established_cause_is_not_asked_again(world):
    notes = world.parent / "PyAutoPulse" / "gradient_notes.yaml"
    block = {"likelihood": {"dataset_type": "imaging", "variant": ["mge"]}, "cause_known": True}
    notes.write_text(yaml.safe_dump({"notes": {"lens": [block]}}))
    assert "gradient-imaging-mge" not in _by_id(_suggest(world))
    notes.write_text(yaml.safe_dump({"notes": {"lens": [block, {**block, "cause_known": False}]}}))
    assert "gradient-imaging-mge" in _by_id(_suggest(world))


def test_a_closed_topic_is_held_until_its_campaign_is_active(world, tmp_path):
    closed = tmp_path / "closed.yaml"
    entry = {"kind": "speed", "likelihood": {"dataset_type": "imaging"}, "device": "cpu",
             "why": "the human said so", "source": "here", "campaign": "pulse:old"}
    closed.write_text(yaml.safe_dump({"closed": [entry]}))
    found = _by_id(_suggest(world, closed=closed))
    assert found["speed-imaging-mge-cpu-solve"]["held"].startswith("closed — the human said so")
    assert found["check-imaging-mge"]["held"] == ""
    closed.write_text(yaml.safe_dump({"closed": [{**entry, "campaign": "pulse:tools"}]}))
    assert _by_id(_suggest(world, closed=closed))["speed-imaging-mge-cpu-solve"]["held"] == ""


@pytest.mark.parametrize("outcome", ["yes", "no"])
def test_an_answered_question_is_not_repeated(world, monkeypatch, outcome):
    _record(monkeypatch, _row("check-imaging-mge", outcome))
    held = _by_id(_suggest(world))["check-imaging-mge"]["held"]
    assert held == f"answered — {outcome} in 2026-11-01-am: what it found"


def test_an_unclear_answer_drops_then_stops(world, monkeypatch):
    first = _row("check-imaging-mge", "unclear")
    before = _by_id(_suggest(world))["check-imaging-mge"]["score"]
    _record(monkeypatch, first)
    once = _by_id(_suggest(world))["check-imaging-mge"]
    assert once["held"] == "" and once["score"] < before and "tried 1" in once["unknown"]["why"]
    _record(monkeypatch, first, _row("check-imaging-mge", "unclear", "2026-11-02-am"))
    assert _by_id(_suggest(world))["check-imaging-mge"]["held"].startswith("stop — 2 attempts")


def test_two_speed_experiments_without_a_gain_stop_the_likelihood(world, monkeypatch):
    past = [_row("speed-imaging-mge-cpu-old-a", "no"),
            _row("speed-imaging-mge-cpu-old-b", "no", "2026-11-02-am")]
    _record(monkeypatch, *past)
    found = _by_id(_suggest(world, gpu=True))
    assert "returns are diminishing" in found["speed-imaging-mge-cpu-solve"]["held"]
    assert found["speed-imaging-mge-gpu-solve"]["held"] == ""       # the other device goes on
    _record(monkeypatch, *past, _row("speed-imaging-mge-cpu-old-c", "yes", "2026-11-03-am"))
    assert _by_id(_suggest(world))["speed-imaging-mge-cpu-solve"]["held"] == ""


def test_a_crash_or_a_parked_step_is_not_an_answer(world, monkeypatch):
    before = _by_id(_suggest(world))["check-imaging-mge"]["score"]
    _record(monkeypatch, _row("check-imaging-mge", None, state="parked"),
            _row("check-imaging-mge", None, "2026-11-02-am", "failed"))
    got = _by_id(_suggest(world))["check-imaging-mge"]
    assert got["held"] == "" and got["score"] == before
    _record(monkeypatch, *(_row("check-imaging-mge", None, f"2026-11-0{n}-am", "failed")
                           for n in (1, 2)))
    assert _by_id(_suggest(world))["check-imaging-mge"]["held"].startswith("failed — the worker")


def test_a_breakdown_whose_steps_overlap_names_no_share(world):
    path = world.parent / "PyAutoPulse" / "snapshots" / "lens.json"
    _dump(path, {"summary": {"records": [_runtime(0.1), _breakdown({"all": 0.1, "part": 0.08})]}})
    held = [s for s in _suggest(world) if s["kind"] == S.SPEED]
    assert len(held) == 1 and held[0]["held"].startswith("breakdown not usable")
    # Steps that cover only part of the call are shares of the call, not of their sum.
    _dump(path, {"summary": {"records": [_runtime(0.1), _breakdown({"half": 0.05})]}})
    assert "50% of the call" in _by_id(_suggest(world))["speed-imaging-mge-cpu-half"]["value"]["why"]


def test_a_malformed_record_never_stops_the_tick(world, monkeypatch):
    path = world.parent / "PyAutoPulse" / "snapshots" / "lens.json"
    _dump(path, {"summary": {"records": [{**RECORDS[0], "likelihood": "text"}, RECORDS[0]]}})
    assert _suggest(world)
    monkeypatch.setattr(S, "suggest", lambda *_a, **_k: 1 / 0)
    assert orch.campaign_steps(world, tpa._brief_naming("pulse:self-directed")) == []
    camps = pa.named_board(world, ["pulse:self-directed"])
    assert "ZeroDivisionError" in pa.campaign_reason(camps["pulse:self-directed"])


def test_repeats_that_agree_are_said_to_stop():
    rows = [_row("x", "unclear"), _row("x", "yes", "2026-11-02-am"), _row("y", "no")]
    assert S.stopping(rows) == []
    [got] = S.stopping([*rows, _row("x", "yes", "2026-11-03-am")])
    assert got["step"].endswith("x") and got["outcome"] == "yes" and got["runs"] == 3


def test_a_session_plan_fits_the_time_and_takes_one_per_likelihood(world):
    found = _suggest(world)
    assert S.plan(found, 10) == ([], 0)
    chosen, needed = S.plan(found, 90)
    assert needed + S.WORK_MINUTES * len(chosen) <= 90 and chosen
    assert len({s["subject"] for s in S.plan(found, 1000)[0]}) == len(S.plan(found, 1000)[0])


def test_tokens_come_from_the_time_past_experiments_took():
    assert S.tokens_for([_row("x", "yes")], 60) is None
    assert S.tokens_for([_row("x", "yes", tokens=300_000)], 60) == (600_000, 1)


def test_the_shipped_closed_topics_are_well_formed():
    entries = S._closed_entries(S.CLOSED_FILE)
    assert entries
    for e in entries:
        assert e["kind"] in (S.SPEED, S.CHECK, S.GRADIENT, S.SAMPLER) and e["why"] and e["source"]
        assert set(e) <= {"kind", "likelihood", "device", "sampler", "why", "source", "campaign"}


# --- a shift taking the top suggestion ---------------------------------------------------------

def test_a_named_self_directed_campaign_takes_the_top_open_suggestion(world, monkeypatch):
    monkeypatch.setattr(S, "has_gpu", lambda: False)
    top = next(s for s in S.suggest(world) if s["programme"] == "pulse" and not s["held"])
    [got] = tpa.ADAPT.candidates(world, tpa._brief_naming("pulse:self-directed"))
    assert got["task"] == top["id"] and got["repos"] == [S.PRODUCERS["pulse"]]
    assert got["title"] == top["question"] and got["consequence"] == pa.STEP_CONSEQUENCE
    assert pa.plan_record(got)["path"] == f"PyAutoPulse/steps/{got['step']}.md"


def test_planned_tasks_go_first(world):
    brief = tpa._brief_naming("pulse:self-directed", "tools")
    assert [r["task"] for r in tpa.ADAPT.candidates(world, brief)] == ["measure"]
    held = next(r for r in tpa.ADAPT.report(world, brief) if r["campaign"].endswith("directed"))
    assert held["reason"] == "waits for the planned task measure"
    assert "waits for the planned task measure" in tpa.ADAPT.digest_line(brief, world)


def test_a_shift_goes_on_to_its_own_work_when_the_planned_task_ends(world):
    recs = orch.campaign_steps(world, tpa._brief_naming("pulse:self-directed", "tools"))
    own, planned = recs
    assert own["eligible"] and planned["task"] == "measure"
    first = orch.planned_steps_first
    kept, claimed = first(recs, None, {}, set())
    assert kept == [planned] and claimed == {own["path"]: "waits for the planned task measure"}
    assert first(recs, None, {}, {orch.task_id(planned["path"])})[0] == recs     # it ended
    assert first([own], {"x": "claimed"}, {}, set()) == ([own], {"x": "claimed"})  # it was held
    assert first(recs, None, {orch.task_id(own["path"]): {}}, set())[0] == recs  # already running


def test_an_open_step_row_parks_it(world):
    step = pa.step_id("pulse", pa.SELF_DIRECTED, "x")
    (world / "active.md").write_text(
        f"## {step}-20261225\n- adaptation-step: pulse/self-directed/x\n"
        "- status: awaiting-merge\n- workspace-pr: https://github.com/e/p/pull/1\n")
    assert tpa.ADAPT.candidates(world, tpa._brief_naming("pulse:self-directed")) == []
    assert [r["organ"] for r in
            tpa.ADAPT.candidates(world, tpa._brief_naming("insight:self-directed"))] == ["insight"]


def test_the_brief_check_accepts_it_only_with_its_programme(world):
    names = ["pulse:self-directed", "insight:self-directed"]
    camps = pa.named_board(world, names)
    assert [_brief.campaign_refusal(camps, n, True) for n in names] == ["", ""]
    assert _brief.campaign_refusal(camps, "self-directed", True)
    assert pa.board(world)["pulse:self-directed"]["tasks"] == []     # read only when named


def test_nothing_to_suggest_is_refused_with_why(tmp_path):
    mind = tpa.boards(tmp_path)         # boards without records
    camps = pa.named_board(mind, ["pulse:self-directed"])
    assert "no open suggestion" in _brief.campaign_refusal(camps, "pulse:self-directed", True)


def test_the_worker_is_told_how_a_self_directed_step_differs(world):
    [rec] = tpa.ADAPT.candidates(world, tpa._brief_naming("insight:self-directed"))
    now = _dt.datetime(2026, 12, 25, 9, tzinfo=_dt.timezone.utc)
    spec = orch.campaign_spec(pa.plan_record(rec), {}, world, now)
    text = orch.campaign_worker_prompt(rec["step"], spec, Path("b.md"), Path("s/leases"))
    assert f"adaptation suggest --show {rec['task']}" in text
    assert text.index("This step is self-directed") < text.index("1. **Read the card")
    assert "Commit the card before the first run" in text
    [planned] = tpa.ADAPT.candidates(world, tpa._brief_naming("tools"))
    spec = orch.campaign_spec(pa.plan_record(planned), {}, world, now)
    assert spec["task_file"].endswith("PyAutoPulse/tasks/measure.md")
    assert "self-directed" not in orch.campaign_worker_prompt(
        planned["step"], spec, Path("b.md"), Path("s/leases"))


def test_a_lowercase_clone_is_found(tmp_path):
    mind = tpa.boards(tmp_path)
    (tmp_path / "PyAutoPulse").rename(tmp_path / "pyautopulse")
    assert "tools" in pa.board(mind)


# --- the command ---------------------------------------------------------------------------------

def test_the_command_lists_shows_and_refuses(world, capsys):
    run = lambda *a: adaptation.main(["suggest", "--mind", str(world), *a])
    assert run("--minutes", "90") == 0
    assert "In 90 minutes" in capsys.readouterr().out
    assert run("--all", "--json") == 0
    data = json.loads(capsys.readouterr().out)
    assert len(data["suggestions"]) == 7 and data["session"] is None
    assert run("--show", "check-imaging-mge") == 0
    assert "## Decision rule" in capsys.readouterr().out
    assert run("--show", "nope") == 1
    (world.parent / "PyAutoPulse" / "snapshots" / "lens.json").unlink()
    assert run() == 1
    assert "PyAutoPulse" in capsys.readouterr().err


# --- a session outside a shift -----------------------------------------------------------------

SPEED_ID = "speed-imaging-mge-cpu-solve"
PR = "https://github.com/example/results/pull/1"


@pytest.fixture
def solo(world, capsys):
    """(run `adaptation record`, the rows it has written)."""
    path = world / _experiments.EXPERIMENTS_JSONL
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("")

    def run(name, outcome, *extra, finding="6% faster", evidence=PR):
        return adaptation.main(["record", name, "--mind", str(world), "--outcome", outcome,
                                "--finding", finding, "--evidence", evidence, *extra])

    def rows():
        found, errs = _experiments.read(path.read_text())
        assert errs == []
        return found
    return run, rows


def test_a_recorded_answer_is_not_suggested_again(world, solo):
    run, rows = solo
    assert not _by_id(_suggest(world))[SPEED_ID]["held"]
    assert run(SPEED_ID, "no", "--finished", "2026-12-25T14:00:00Z") == 0
    row, = rows()
    assert row["id"] == f"2026-12-25-solo/pulse-self-directed-{SPEED_ID}"
    assert row["area"] == "runtime" and row["question"].startswith("Can 'solve' be made faster")
    assert row["tokens"] is None and row["ruling"] is None
    assert _by_id(_suggest(world))[SPEED_ID]["held"].startswith("answered — no in 2026-12-25-solo")


def test_an_unclear_solo_run_lowers_it_and_a_second_stops_it(world, solo):
    run, rows = solo
    assert run(SPEED_ID, "unclear") == 0
    once = _by_id(_suggest(world))[SPEED_ID]
    assert not once["held"] and once["unknown"]["why"].startswith("tried 1 time")
    # A slot of the past: the first run is in the slot of today, and one slot holds one run.
    assert run(SPEED_ID, "unclear", "--slot", "2026-12-01-solo") == 0
    assert len(rows()) == 2 and _by_id(_suggest(world))[SPEED_ID]["held"].startswith("stop")


def test_a_question_off_the_list_needs_its_programme_and_question(solo, capsys):
    run, rows = solo
    assert run("trim-the-psf", "yes") == 1
    assert "--programme and --question" in capsys.readouterr().err
    assert run("trim-the-psf", "yes", "--programme", "pulse", "--question", "Can it?") == 0
    assert [r["question"] for r in rows()] == ["Can it?"]


def test_a_record_is_changed_only_on_purpose_and_never_once_ruled(world, solo, capsys):
    run, rows = solo
    day = ("--finished", "2026-12-25T14:00:00Z")
    assert run(SPEED_ID, "unclear", *day) == 0
    assert run(SPEED_ID, "unclear", *day) == 0
    assert run(SPEED_ID, "yes", *day) == 1
    assert "--replace" in capsys.readouterr().err
    assert [r["proposed_outcome"] for r in rows()] == ["unclear"]
    assert run(SPEED_ID, "yes", *day, "--replace") == 0
    row, = rows()
    assert row["proposed_outcome"] == "yes"
    row["ruling"] = {"ruling": "agreed", "source": "chat 2026-12-25", "day": "2026-12-25"}
    (world / _experiments.EXPERIMENTS_JSONL).write_text(json.dumps(row) + "\n")
    assert run(SPEED_ID, "no", *day, "--replace") == 1
    assert rows() == [row]


@pytest.mark.parametrize("extra", [
    {"finding": "x" * 501}, {"evidence": "../secret"}, {"finding": ""}])
def test_a_bad_record_is_refused_and_writes_nothing(solo, extra):
    run, rows = solo
    assert run(SPEED_ID, "no", **extra) == 1
    assert rows() == []


@pytest.mark.parametrize("flags", [
    ("--started", "yesterday"), ("--slot", " "), ("--area", "inference"),
    ("--programme", "insight"),
    ("--started", "2026-12-25T15:00:00Z", "--finished", "2026-12-25T14:00:00Z")])
def test_a_bad_option_is_refused_and_writes_nothing(solo, flags):
    run, rows = solo
    assert run(SPEED_ID, "no", *flags) == 1
    assert rows() == []


def test_a_dry_run_writes_nothing(solo, capsys):
    run, rows = solo
    assert run(SPEED_ID, "no", "--dry-run") == 0
    assert json.loads(capsys.readouterr().out)["proposed_outcome"] == "no" and rows() == []


def test_the_suggestion_says_how_to_record_it(world):
    assert f"adaptation record {SPEED_ID} " in S.handoff(_by_id(_suggest(world))[SPEED_ID])


def test_a_whole_step_id_is_read_as_its_task(world, monkeypatch):
    """Four rows of 2026-12-31 have the prefix twice, so their questions were asked again."""
    found = next(s for s in _suggest(world) if s["programme"] == "pulse")
    prefix = pa.step_id("pulse", pa.SELF_DIRECTED, "")
    row = _experiments.solo_row("pulse", prefix + found["id"], "Is it?", outcome="no", finding="No.",
                      evidence=["https://github.com/acme/a/pull/1"])
    assert row["step"] == prefix + found["id"]
    twice = {**row, "step": prefix + row["step"]}
    assert S._answered(found, [twice]).startswith("answered — no")
    unclear = {**twice, "proposed_outcome": "unclear"}
    assert S._attempts(found, [unclear]) == 1
    assert [s["runs"] for s in S.stopping([twice, row])] == [2]


def test_the_command_takes_a_listed_question_by_its_whole_step_id(world, solo):
    found = next(s for s in _suggest(world) if s["programme"] == "pulse")
    run, rows = solo
    step = pa.step_id("pulse", pa.SELF_DIRECTED, found["id"])
    assert run(step, "yes") == 0 and [r["step"] for r in rows()] == [step]
    assert run(step, "yes", "--programme", "insight", "--question", "Q?") == 1


def test_a_row_with_its_prefix_twice_is_corrected_in_place(world, solo):
    run, rows = solo
    day = ("--finished", "2026-12-25T14:00:00Z")
    assert run(SPEED_ID, "unclear", *day) == 0
    row, = rows()
    twice = f"pulse-self-directed-{row['step']}"
    row.update(step=twice, id=f"{row['slot']}/{twice}")
    (world / _experiments.EXPERIMENTS_JSONL).write_text(json.dumps(row) + "\n")
    assert run(SPEED_ID, "yes", *day) == 1
    assert run(SPEED_ID, "yes", *day, "--replace") == 0
    assert [(r["id"], r["proposed_outcome"]) for r in rows()] == [(row["id"], "yes")]
    once = {**row, "step": row["step"][len("pulse-self-directed-"):]}
    once["id"] = f"{row['slot']}/{once['step']}"
    (world / _experiments.EXPERIMENTS_JSONL).write_text(
        "".join(json.dumps(r) + "\n" for r in (row, once)))
    assert run(SPEED_ID, "yes", *day, "--replace") == 0   # the exact row comes first
    assert {r["id"]: r["proposed_outcome"] for r in rows()} == {
        row["id"]: "unclear", once["id"]: "yes"}
