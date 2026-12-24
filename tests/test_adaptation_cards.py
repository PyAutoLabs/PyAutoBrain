"""Campaign cards for small local experiments (adaptation-pulse-insight phase 4).

`CASES` is one table of good and bad cards. It runs through the Brain's own
check (`process_adaptation.card_state`) and through `card.py` of each organ
checked out beside this Brain, so the three cannot drift apart. The rest is
what the Brain does with the new fields: a step its shift cannot run is held
with the reason, the worker is told the limits, and the experiment record
keeps the card's `depends-on`.

An organ whose `card.py` never mentions the new fields (Brain's CI checks out each
organ's `main`) still runs every case in the old form and skips the rest.
"""

from __future__ import annotations

import copy
import importlib.util
import sys
from pathlib import Path

import pytest
import yaml

import _shift_fixtures as sf  # puts the batch conductor on sys.path
import _brief  # noqa: E402
import _orchestrator as orch  # noqa: E402

BRAIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BRAIN / "agents" / "physiology"))
import _experiments as ex  # noqa: E402
import process_adaptation as pa  # noqa: E402
import test_adaptation_experiments as tae  # noqa: E402 — the experiment record's fake shift
import test_adaptation_step_executor as tse  # noqa: E402 — the 15d shift fixtures
import test_physiology_adaptation as tpa  # noqa: E402 — the 15c board fixtures

ORGANS = {"pulse": BRAIN.parent / "PyAutoPulse", "insight": BRAIN.parent / "PyAutoInsight"}

NO_COMPUTE = {"packets": 0, "partition": "none", "cpu-hours": 0, "gpu-hours": 0}
LINK = "https://github.com/example-org/proj_a/blob/abc123/results/runtime.json#L3-L9"
RAL = tpa.CARD
LOCAL = {**RAL, "compute": NO_COMPUTE,
         "limits": {"wall-minutes": 20, "memory-gb": 8, "threads": 4},
         "runs": {"enough": 10, "why": "Ten runs separate 95% from 60% success."}}
REVIEW = {**RAL, "kind": "review", "compute": NO_COMPUTE, "depends-on": [LINK]}
EXTRAS = {"kind": "experiment",
          "limits": {"wall-minutes": 20.5, "memory-gb": 0.5, "threads": 1, "evaluations": 1,
                     "compile-minutes": 20.5},
          "dataset": "The simulated gaussian_x1 example.",
          "small-version-of": {"task": "phase1", "differs": "20 components, not 40."},
          "depends-on": [LINK, "proj_b/results/summary.json"]}
HUGE = 10 ** 400


def _but(card: dict, path: str, value=None, drop=False) -> dict:
    """`card` with the field at dotted `path` set to `value`, or dropped."""
    out = copy.deepcopy(card)
    *parents, last = path.split(".")
    at = out
    for key in parents:
        at = at[key]
    if drop:
        del at[last]
    else:
        at[last] = value
    return out


def _bad(card: dict, path: str, *values) -> list[tuple[str, dict, bool]]:
    return [(f"{path}={str(v)[:30]!r}", _but(card, path, v), False) for v in values]


#: (name, card, valid) in today's form: every organ must agree, old or new.
OLD_CASES = [
    ("ral card", _but(RAL, "compute.partition", "ral"), True),
    ("gpu card", RAL, True),
    ("no packets on ral", {**RAL, "compute": {**NO_COMPUTE, "partition": "ral"}}, True),
    ("no protocol", _but(RAL, "protocol", drop=True), False),
    ("no compute hours", _but(RAL, "compute.gpu-hours", drop=True), False),
    ("unknown field", {**RAL, "extra": "typo"}, False),
    *_bad(RAL, "compute.partition", "ral,gpu", None, ["gpu"], "None", ""),
    *_bad(RAL, "compute.packets", -1, True, 1.0, float("nan"), "1"),
    *_bad(RAL, "compute.cpu-hours", -1, True, float("nan"), {}),
    *_bad(RAL, "hypothesis", "", " ", ["a"]),
    *_bad(RAL, "proposer", "adaptation", {}),
    *_bad(RAL, "routes", [], ["pulse", "slack"], ["pulse", "pulse"], [["pulse"]]),
]
NOT_A_COUNT = (0, -1, True, 1.5, 2.0, "4", None, [1], float("nan"), float("inf"), HUGE)
NOT_ABOVE_ZERO = (0, -1, True, "20", None, {}, float("nan"), float("inf"), HUGE)
NOT_TEXT = ("", "  ", None, 3, ["a"], {})
BAD_LINKS = (
    "a/../b", "../a/b", "a/..#L1", "https://x.org/../y", "http://x.org/a", "javascript:alert(1)",
    "README.md", "/etc/passwd", "", "a b/c", "https://x.org/a b", "https://x.org/a\n",
    "https://x.org/<a>", 'https://x.org/"', "https://x.org/'", "https://x.org/(a)",
    "https://x.org/[a]", "https://x.org/`a`", "https://x.org/a\\b", "https://x.org/a\u200bb",
    "https://x.org/" + "a" * 300, 3, None, ["a/b"])
#: The same, for cards that use the new fields.
NEW_CASES = [
    ("local experiment", LOCAL, True),
    ("local experiment, kind stated", {**LOCAL, "kind": "experiment"}, True),
    ("local experiment, every field", {**LOCAL, **EXTRAS}, True),
    ("local hours as 0.0", _but(LOCAL, "compute.cpu-hours", 0.0), True),
    ("no compile time", _but({**LOCAL, **EXTRAS}, "limits.compile-minutes", 0), True),
    ("review", REVIEW, True),
    ("review with limits and dataset",
     {**REVIEW, "limits": LOCAL["limits"], "dataset": "x"}, True),
    ("gpu card with every new field", {**RAL, **EXTRAS, "runs": LOCAL["runs"]}, True),
    ("ral card with only limits",
     {**_but(RAL, "compute.partition", "ral"), "limits": LOCAL["limits"]}, True),
    ("longest link", {**REVIEW, "depends-on": ["https://x.org/" + "a" * 286]}, True),
    # What `partition: none` and each kind require.
    ("none with a packet", _but(LOCAL, "compute.packets", 1), False),
    ("none with cpu-hours", _but(LOCAL, "compute.cpu-hours", 0.1), False),
    ("none with gpu-hours", _but(LOCAL, "compute.gpu-hours", float("inf")), False),
    ("none without limits", _but(LOCAL, "limits", drop=True), False),
    ("none without runs", _but(LOCAL, "runs", drop=True), False),
    ("review on ral", _but(REVIEW, "compute.partition", "ral"), False),
    ("review without depends-on", _but(REVIEW, "depends-on", drop=True), False),
    ("review with runs", {**REVIEW, "runs": LOCAL["runs"]}, False),
    ("review with small-version-of",
     {**REVIEW, "small-version-of": EXTRAS["small-version-of"]}, False),
    # The shape of each field.
    *_bad(LOCAL, "compute.partition", None, "None", "local"),
    *_bad(LOCAL, "kind", None, "", "Review", "pilot", ["review"], {}),
    *_bad(LOCAL, "limits", None, {}, [], 20, {"wall-minutes": 20}, {**LOCAL["limits"], "gpu": 1},
          {**LOCAL["limits"], 1: 1}),
    *((f"limits without {k}", _but(LOCAL, f"limits.{k}", drop=True), False)
      for k in ("wall-minutes", "memory-gb", "threads")),
    *_bad(LOCAL, "limits.wall-minutes", *NOT_ABOVE_ZERO),
    *_bad(LOCAL, "limits.memory-gb", *NOT_ABOVE_ZERO),
    *_bad(LOCAL, "limits.threads", *NOT_A_COUNT),
    *_bad(LOCAL, "limits.evaluations", *NOT_A_COUNT),
    *_bad(LOCAL, "limits.compile-minutes", *NOT_ABOVE_ZERO[1:], 20.1),
    *_bad(LOCAL, "runs", None, {}, 10, {"enough": 10}, {"why": "x"}, {**LOCAL["runs"], "of": 3}),
    *_bad(LOCAL, "runs.enough", *NOT_A_COUNT),
    *_bad(LOCAL, "runs.why", *NOT_TEXT),
    *_bad(LOCAL, "dataset", *NOT_TEXT),
    *_bad(LOCAL, "small-version-of", None, {}, "phase1", {"task": "phase1"},
          {**EXTRAS["small-version-of"], "of": 1}),
    *_bad({**LOCAL, **EXTRAS}, "small-version-of.task", *NOT_TEXT),
    *_bad({**LOCAL, **EXTRAS}, "small-version-of.differs", *NOT_TEXT),
    *_bad(LOCAL, "depends-on", None, [], {}, LINK, [LINK, LINK], *([v] for v in BAD_LINKS)),
]
CASES = [(*c, False) for c in OLD_CASES] + [(*c, True) for c in NEW_CASES]
#: Adaptation is for software, so no card reports to the Cortex.
CORTEX_ROUTES = (["cortex"], ["pulse", "cortex"], ["insight", "cortex"])
#: Cards only their text can spell: (name, a line put at the top of `LOCAL`'s
#: YAML, valid).
TEXT_CASES = [
    ("bare none", "", True),
    ("a number too long to parse", "dataset: " + "9" * 5000, False),
    ("a date that is no date", "dataset: 2026-13-45", False),
    ("a hexadecimal key", "0x" + "f" * 5000 + ": 1", False),
    ("nesting too deep to parse", "dataset: " + "[" * 5000 + "]" * 5000, False),
]


def _organ_card(organ: str):
    """An organ's `card.py`, loaded alone; skips without its checkout."""
    path = ORGANS[organ] / organ / "card.py"
    if not path.is_file():
        pytest.skip(f"no {ORGANS[organ].name} checkout beside this Brain")
    spec = importlib.util.spec_from_file_location(f"_{organ}_card", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _knows_new_fields(mod) -> bool:
    """Read from the text, so a renamed constant fails here and never skips."""
    return "small-version-of" in Path(mod.__file__).read_text(encoding="utf-8")


def _needs_software_routes(mod) -> None:
    """Brain's CI checks out each organ's `main`, which may still list the Cortex."""
    if '"cortex"' in Path(mod.__file__).read_text(encoding="utf-8"):
        pytest.skip(f"{mod.__name__} still accepts the cortex route")


def _accepts(check: str, path: Path, new: bool = False) -> bool:
    """Whether `check` (`brain` or an organ) accepts the card in `path`. Only
    an organ's own `CardError` counts as a refusal."""
    if check == "brain":
        state, why = pa.card_state(path)
        assert (state, bool(why)) in {("complete", False), ("incomplete", True)}, (state, why)
        return state == "complete"
    mod = _organ_card(check)
    if new and not _knows_new_fields(mod):
        pytest.skip(f"{ORGANS[check].name}'s card.py predates the new card fields (#929)")
    try:
        assert mod.read(path) is not None
    except mod.CardError as e:
        assert str(e)
        return False
    return True


@pytest.mark.parametrize("check", ["brain", *ORGANS])
@pytest.mark.parametrize("card, valid, new", [
    pytest.param(card, valid, new, id=f"{i}-{name}".encode("ascii", "replace").decode())
    for i, (name, card, valid, new) in enumerate(CASES)])
def test_every_check_agrees_on_the_table(tmp_path, check, card, valid, new):
    path = tmp_path / "t.md"
    path.write_text(tpa._card_text(card), encoding="utf-8")
    assert _accepts(check, path, new) is valid


@pytest.mark.parametrize("check", ["brain", *ORGANS])
@pytest.mark.parametrize("routes", CORTEX_ROUTES)
def test_no_card_reports_to_the_cortex(tmp_path, check, routes):
    if check != "brain":
        _needs_software_routes(_organ_card(check))
    path = tmp_path / "t.md"
    path.write_text(tpa._card_text(_but(RAL, "routes", routes)), encoding="utf-8")
    assert _accepts(check, path) is False


@pytest.mark.parametrize("check", ["brain", *ORGANS])
@pytest.mark.parametrize("line, valid", [pytest.param(line, valid, id=name)
                                         for name, line, valid in TEXT_CASES])
def test_a_card_that_cannot_be_parsed_is_refused_not_a_crash(tmp_path, check, line, valid):
    text = tpa._card_text(LOCAL)
    assert "partition: none\n" in text
    path = tmp_path / "t.md"
    path.write_text(text.replace("card:\n", f"card:\n  {line}\n" if line else "card:\n"))
    assert _accepts(check, path, new=True) is valid


@pytest.mark.parametrize("check", ["brain", *ORGANS])
@pytest.mark.parametrize("body", [tpa._card_text(RAL), "# No card\n"])
def test_a_task_file_that_is_not_utf8_is_refused(tmp_path, check, body):
    path = tmp_path / "t.md"
    path.write_bytes(body.encode() + b"caf\xe9\n")
    assert _accepts(check, path, new=True) is False


@pytest.mark.parametrize("organ", ORGANS)
def test_every_real_card_is_valid_everywhere(organ):
    mod = _organ_card(organ)
    _needs_software_routes(mod)
    seen = 0
    for path in sorted((ORGANS[organ] / "tasks").glob("*.md")):
        card = mod.read(path)                       # raises on a malformed one
        state, why = pa.card_state(path)
        assert state == ("complete" if card else "missing"), f"{path.name}: {why}"
        seen += card is not None
    assert seen


def test_the_two_organs_hold_the_same_card_py():
    pulse, insight = _organ_card("pulse"), _organ_card("insight")
    if _knows_new_fields(pulse) != _knows_new_fields(insight):
        pytest.skip("one organ's card.py has the new card fields and the other's PR is unmerged")
    _needs_software_routes(pulse)
    _needs_software_routes(insight)
    assert Path(pulse.__file__).read_bytes() == Path(insight.__file__).read_bytes()


def test_a_link_a_card_accepts_is_one_the_record_accepts():
    for link in (LINK, "proj_b/results/summary.json", *BAD_LINKS):
        ok = pa._card_fault({**REVIEW, "depends-on": [link]}) == ""
        assert ex._links([link]) is ok, link


# --- a step this shift cannot run ---------------------------------------------------------

def _brief_with(lanes: str | None) -> dict:
    line = f"  - lanes: {lanes}\n" if lanes is not None else ""
    return _brief.parse("- brief:\n  - goals:\n    - 1. x\n" + line + "  - processes:\n"
                        "    - adaptation:\n      - share: 100\n      - campaigns:\n"
                        "        - hard\n")["brief"]


NO_RAL = "card needs RAL packets and the brief's lanes ({}) do not include ral"
TOO_LONG = "card wall-minutes 31 is above the 30-minute pilot cap"
LONG = _but(LOCAL, "limits.wall-minutes", 31)
CPU = _but(RAL, "compute.partition", "ral")


@pytest.mark.parametrize("card, lanes, reason", [
    (RAL, "any local-dev", NO_RAL.format("any, local-dev")),
    (CPU, "local-dev", NO_RAL.format("local-dev")),
    (CPU, "gpu local-dev", NO_RAL.format("gpu, local-dev")),
    (CPU, "any local-dev ral", ""),
    (CPU, None, ""), (CPU, "", ""),
    ({**RAL, "compute": {**NO_COMPUTE, "partition": "ral"}}, "local-dev", ""),
    (LOCAL, "local-dev", ""), (LOCAL, None, ""),
    (_but(LOCAL, "limits.wall-minutes", 30), "local-dev", ""),
    (LONG, "local-dev", TOO_LONG), (LONG, None, TOO_LONG),
    ({**RAL, "compute": {**NO_COMPUTE, "partition": "ral"}, "limits": LONG["limits"]},
     "local-dev", TOO_LONG),
    # The cap is not for a card with packets, nor for a review.
    ({**CPU, "limits": LONG["limits"]}, "local-dev", NO_RAL.format("local-dev")),
    ({**CPU, "limits": LONG["limits"]}, "local-dev ral", ""),
    ({**REVIEW, "limits": LONG["limits"]}, "local-dev", ""),
    ({**LOCAL, "depends-on": ["nowhere/at/all.json"]}, "local-dev", ""),
    (REVIEW, "local-dev", ""),
])
def test_a_step_its_shift_cannot_run_is_held_with_the_reason(tmp_path, card, lanes, reason):
    mind = tpa.boards(tmp_path, insight_body=tpa._card_text(card))
    before = copy.deepcopy(pa.board(mind))
    brief = _brief_with(lanes)
    [rec] = pa.PROCESS.report(mind, brief)
    assert rec["reason"] == reason and rec["eligible"] is (reason == "")
    assert rec["campaign"] == "hard"
    assert [r["task"] for r in pa.PROCESS.candidates(mind, brief)] == ([] if reason else ["phase1"])
    line = pa.PROCESS.digest_line(brief, mind)
    assert line == "Adaptation: hard (insight) — " + (
        f"not eligible: phase1: {reason}" if reason else
        "phase1 ready; runs; the human's /prm merge of the results PR resumes the next step")
    # The board itself does not depend on the brief.
    assert pa.board(mind) == before
    assert before["hard"]["tasks"][0]["eligible"] and pa.campaign_reason(before["hard"]) == ""


def test_a_held_step_does_not_hide_an_eligible_one_beside_it(tmp_path):
    mind = tpa.boards(tmp_path)
    tpa._board(tmp_path / "PyAutoInsight", [tpa._camp("hard")],
               [tpa._task("phase1", "hard"), tpa._task("small", "hard")],
               {"phase1": tpa._card_text(RAL), "small": tpa._card_text(LOCAL)})
    brief = _brief_with("local-dev")
    assert [r["task"] for r in pa.PROCESS.candidates(mind, brief)] == ["small"]
    assert "small ready; runs" in pa.PROCESS.digest_line(brief, mind)


def test_another_reason_stands_before_the_shifts(tmp_path):
    mind = tpa.boards(tmp_path, insight_status="parked", insight_body=tpa._card_text(LONG))
    [rec] = pa.PROCESS.report(mind, _brief_with("local-dev"))
    assert rec["reason"] == "campaign parked"


REFUSED = "brief.processes.adaptation.campaigns: hard (insight) — not eligible: phase1: "


def _check(tmp_path, *cards, lanes="any local-dev", extra="", **kw) -> list[str]:
    """`_brief.check`'s campaign errors for the brief of a shift over `hard`,
    whose tasks (`phase1`, then `small`) carry `cards`."""
    mind = tpa.boards(tmp_path)
    names = ["phase1", "small"][:len(cards)]
    tpa._board(tmp_path / "PyAutoInsight", [tpa._camp("hard")],
               [tpa._task(n, "hard") for n in names],
               {n: tpa._card_text(c) for n, c in zip(names, cards)})
    text = tse.BRIEF.format(half="am", issue=tse.ISSUE)
    text = text.replace("  - lanes: any local-dev\n", f"  - lanes: {lanes}\n" if lanes else "")
    path = tmp_path / "brief.md"
    path.write_text(text + extra)
    return [e for e in _brief.check(path, mind, **kw)["errors"] if "campaigns" in e]


@pytest.mark.parametrize("cards, lanes, errors", [
    ((RAL,), "any local-dev", [REFUSED + NO_RAL.format("any, local-dev")]),
    ((LONG,), "any local-dev", [REFUSED + TOO_LONG]),
    ((RAL,), "any local-dev ral", []),
    ((RAL, LOCAL), "any local-dev", []),            # one held, one runnable
    ((LONG, REVIEW), "any local-dev", []),
    ((RAL,), None, []),                             # `lanes:` missing is its own error
    ((LOCAL,), "any local-dev", []),
])
def test_brief_check_refuses_a_campaign_whose_only_steps_are_held(tmp_path, cards, lanes, errors):
    assert _check(tmp_path, *cards, lanes=lanes) == errors


def test_a_held_step_is_named_before_a_ready_task_that_has_no_card(tmp_path):
    (tmp_path / "tasks").mkdir()
    (tmp_path / "tasks" / "b.md").write_text(tpa._card_text(RAL))
    a, b = ({"path": f"PyAutoPulse/tasks/{n}.md", "task": n, "task_status": pa.READY,
             "eligible": not why, "reason": why} for n, why in (("a", "card missing"), ("b", "")))
    camp = {"status": pa.ACTIVE, "tasks": [a, b]}
    assert pa.campaign_reason(camp) == ""
    held = pa.for_shift(camp, _brief_with("local-dev"), tmp_path)
    assert pa.campaign_reason(held) == f"b: {NO_RAL.format('local-dev')}"
    assert pa.campaign_reason({**camp, "tasks": [a]}) == "a: card missing"


def test_a_shift_that_runs_or_ran_is_not_refused_for_a_held_step(tmp_path):
    assert _check(tmp_path, RAL, campaign_eligibility=False) == []
    assert _check(tmp_path, RAL, extra="\n## Digest\n") == []
    mind = tmp_path / "PyAutoMind"
    path = tmp_path / "brief.md"
    path.write_text(tse.BRIEF.format(half="am", issue=tse.ISSUE))
    ok, why, _ = orch.brief_open(path, mind, sf.NOW)
    assert ok, why


def test_the_composer_does_not_see_a_hold(tmp_path):
    mind = tpa.boards(tmp_path, insight_body=tpa._card_text(LONG))
    assert _brief.campaign_refusal(pa.board(mind), "hard") == ""


def test_a_brief_without_an_adaptation_block_reads_no_board(tmp_path, monkeypatch):
    monkeypatch.setattr(pa, "board", lambda *a, **kw: pytest.fail("read the boards"))
    text = tse.BRIEF.format(half="am", issue=tse.ISSUE).split("  - processes:")[0]
    path = tmp_path / "brief.md"
    path.write_text(text + "  - backlog: none\n")
    res = _brief.check(path, tpa.boards(tmp_path))
    assert res["ok"], res["errors"]


def test_the_pilot_cap_is_the_orchestrators():
    assert pa.PILOT_CAP_MINUTES == orch.CAMPAIGN_PILOT_CAP_MINUTES


# --- a fake shift -------------------------------------------------------------------------

def _shift(tmp_path, monkeypatch, card):
    s = tae.Shift(tmp_path, monkeypatch)
    (tmp_path / "PyAutoInsight" / "tasks" / "phase1.md").write_text(
        tpa._card_text(card).replace("# Task", f"Target: {tse.PRODUCER}\n\n# Task"))
    return s


@sf.needs_ledger_merge
@pytest.mark.parametrize("card, reason", [
    (RAL, NO_RAL.format("any, local-dev")), (LONG, TOO_LONG)])
def test_a_held_step_never_starts_and_its_reason_is_recorded(tmp_path, monkeypatch, card, reason):
    s = _shift(tmp_path, monkeypatch, card)
    assert s.tick()["spawned"] == []
    s.tick(tae.AFTER)
    assert f"not eligible: phase1: {reason}" in (s.slot / "digest.md").read_text()
    [row] = s.rows().values()
    assert row["kind"] == "nothing-ran" and reason in row["reason"]


@sf.needs_ledger_merge
def test_the_record_joins_the_cards_depends_on_with_the_workers(tmp_path, monkeypatch):
    theirs = tae.REPORT["depends_on"][0]
    s = _shift(tmp_path, monkeypatch, {**LOCAL, "depends-on": [LINK, theirs]})
    s.tick()
    s.end({**tae.REPORT, "depends_on": ["proj_b/results/a.json", LINK, theirs]})
    s.tick(tae.AFTER)
    assert s.rows()[tae.ROW]["depends_on"] == [LINK, theirs, "proj_b/results/a.json"]


@sf.needs_ledger_merge
def test_the_cards_depends_on_is_recorded_without_a_report(tmp_path, monkeypatch):
    s = _shift(tmp_path, monkeypatch, REVIEW)
    s.tick()
    s.end(report=None)
    s.tick(tae.AFTER)
    assert s.rows()[tae.ROW]["depends_on"] == [LINK]


@sf.needs_ledger_merge
def test_a_card_that_cannot_be_read_at_the_close_is_noted(tmp_path, monkeypatch):
    s = _shift(tmp_path, monkeypatch, {**LOCAL, "depends-on": [LINK]})
    s.tick()
    s.end()
    (tmp_path / "PyAutoInsight" / "tasks" / "phase1.md").unlink()
    s.tick(tae.AFTER)
    row = s.rows()[tae.ROW]
    assert row["depends_on"] == tae.REPORT["depends_on"]
    assert row["notes"] == ["card not read: any depends-on link it names may be missing here"]


# --- the worker's instructions --------------------------------------------------------------

def test_the_worker_is_told_the_limits_and_what_a_review_does(tmp_path):
    spec = {"slug": "s", "organ": "insight", "campaign_id": "hard", "task": "phase1",
            "task_file": "t.md", "producer": "proj_hard"}
    text = " ".join(orch.campaign_worker_prompt(
        tae.STEP, spec, tmp_path / "b.md", tmp_path / "leases").split())
    for said in (*(f"`{k}`" for k in pa.LIMITS_FIELDS), "`runs: enough` runs",
                 "OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS",
                 "NUMBA_NUM_THREADS", "does not enforce these limits yet",
                 "what was left undone", "never settles the larger experiment",
                 "**A `kind: review` card runs nothing.**", "`depends-on:`",
                 "where `proj_hard`'s `AGENTS.md` puts review notes",
                 "`wiki/research/<YYYY-MM-DD>_phase1.md`",
                 "Keep to the card's `limits:` when it has them."):
        assert said in text, said
