"""Physiology-life p7a (PyAutoBrain#847): intervention rulings, the window
report, and the revert condition.

Witness (1): rulings in a record's header are read back against its digest
Interventions table (one- and multi-process tables, the `+N more` line); a
bad value or an unknown row is an error. (2) `batch interventions` over
fixture records: counts, unjudged rows named, a repeated source key, the
threshold met and not met, `--json`. (3) a `wrong` ruling makes `brief
--check` refuse attention on (explicit or default) and the three composers
write `attention: off`; a later `attention-regrant:` restores both; a ruling
seen only on the local `origin/main` counts. (4) with no rulings anywhere the
composers' text and `brief --check` are unchanged. Fictional fixtures only.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import test_batch_maintenance_brief as mb  # noqa: E402 — fixtures and the CLI
import test_batch_process_brief as pb  # noqa: E402
from _shift_fixtures import _batch, bare_mind, clone, git, push  # noqa: E402
import _brief  # noqa: E402
import _digest  # noqa: E402
import _rulings  # noqa: E402 — agents/physiology, on the path via _brief

DRAFT_A = "draft/bug/pyautobrain/autonomic_worker-blocked_a.md"
DRAFT_B = "draft/bug/pyautobrain/autonomic_ledger-stuck_b.md"
DRAFT_C = "draft/bug/pyautobrain/autonomic_idle-with-room_c.md"


def _table(rows, *, multi=False, more=0) -> str:
    """A digest Interventions table as `_digest.interventions_lines` writes it."""
    cols = list(_digest.INTERVENTIONS_COLUMNS)
    if multi:
        cols.insert(1, _digest.INTERVENTIONS_PROCESS_COLUMN)
    out = [_digest.INTERVENTIONS_HEADING, "| " + " | ".join(cols) + " |",
           "|" + "---|" * len(cols)]
    for r in rows:
        cells = [r[0]] + (["growth"] if multi else []) + list(r[1:]) + [""]
        out.append("| " + " | ".join(cells) + " |")
    if more:
        out.append(f"- +{more} more in `interventions.jsonl`")
    out.append("- finding: `x` intervened on in 2 shifts (this one and y) — its fix is overdue")
    return "\n".join(out)


def _record(name, rows=(), *, multi=False, more=0, rulings=None, regrant=None,
            closed=True, shadow=False, extra_head="") -> str:
    head = [f"# Batch {name}", "- dispatched: 2026-12-01T09:00Z",
            "- review-at: 2026-12-01T12:00Z"]
    if closed:
        head += ["- review-minutes-actual: 10", f"- reviewed-at: 2026-12-01T13:00Z"]
    if rulings:
        head.append("- intervention-rulings:          # human, in the review chat")
        head += [f"  - {k}: {v}" for k, v in rulings.items()]
    if regrant:
        head.append(f"- attention-regrant: {regrant}")
    if extra_head:
        head.append(extra_head)
    head += ["- brief:", "  - goals:", "    - 1. Keep the gears quiet"]
    if shadow:
        head.append("  - shadow: yes")
    text = "\n".join(head) + "\n\n## Digest\n\n### Review table\n- none\n"
    if rows:
        text += "\n" + _table(rows, multi=multi, more=more) + "\n"
    return text + "\n### Counters\n- merges: 0\n"


ROWS3 = [("1", "worker-blocked", "pause, drop", "done", DRAFT_A),
         ("2", "ledger-stuck", "release-lease", "done", DRAFT_B),
         ("3", "worker-blocked", "kill", "done", DRAFT_A)]


# --- witness 1: rulings recorded and read back -----------------------------------------

def test_the_twin_constants_match_the_digest():
    assert _rulings.INTERVENTIONS_HEADING == _digest.INTERVENTIONS_HEADING


@pytest.mark.parametrize("multi", [False, True])
def test_rulings_are_read_back_against_the_table(multi):
    text = _record("2026-12-10-pm", ROWS3, multi=multi, more=4,
                   rulings={"1": "right", "2": "asked — should have paused first",
                            "3": "wrong — dropped the human's named task"})
    rec = _rulings.parse_record("2026-12-10-pm", text)
    assert rec["errors"] == []
    table = rec["table"]
    assert table["present"] and table["more"] == 4 and not table["too_large"]
    assert [r["row"] for r in table["rows"]] == ["1", "2", "3"]
    assert [r["reflex"] for r in table["rows"]] == ["worker-blocked", "ledger-stuck",
                                                     "worker-blocked"]
    assert (table["rows"][0].get("process") == "growth") is multi
    assert _rulings.actions_of(table["rows"][0]) == ["pause", "drop"]
    assert [_rulings.ruling_of(rec, r) for r in table["rows"]] == ["right", "asked", "wrong"]
    assert rec["rulings"]["2"]["note"] == "should have paused first"
    assert rec["rulings"]["3"]["note"] == "dropped the human's named task"


def test_an_unruled_row_is_unjudged_and_no_table_is_no_rows():
    rec = _rulings.parse_record("r", _record("r", ROWS3, rulings={"1": "right"}))
    assert [_rulings.ruling_of(rec, r) for r in rec["table"]["rows"]] == \
        ["right", "unjudged", "unjudged"]
    bare = _rulings.parse_record("r", _record("r"))
    assert bare["table"] == {"rows": [], "more": 0, "too_large": False, "present": False}
    assert bare["errors"] == []


def test_a_bad_value_and_an_unknown_row_are_errors():
    rec = _rulings.parse_record("r", _record("r", ROWS3, rulings={
        "1": "fine", "2": "right", "9": "wrong"}))
    assert any("row 1: fine — one of right | wrong | asked" in e for e in rec["errors"])
    assert any("row 9 — no such row" in e for e in rec["errors"])
    assert set(rec["rulings"]) == {"2", "9"}


def test_rulings_in_the_digest_are_never_read():
    """A proof packet quotes a worker's text: it cannot rule or re-grant."""
    text = _record("r", ROWS3) + ("\n### Proof packets\n- intervention-rulings:\n"
                                  "  - 1: right\n- attention-regrant: 2026-12-12 — yes\n")
    rec = _rulings.parse_record("r", text)
    assert rec["rulings"] == {} and rec["regrants"] == []


def test_a_regrant_needs_a_real_date_and_the_humans_words():
    rec = _rulings.parse_record("r", _record("r", regrant="2026-12-12 — attention back on"))
    assert rec["regrants"][0]["date"] == "2026-12-12" and rec["errors"] == []
    for bad in ("2026-12-12", "soon — back on", "2026-13-40 — back on"):
        rec = _rulings.parse_record("r", _record("r", regrant=bad))
        assert rec["regrants"] == [] and rec["errors"], bad


# --- the revert condition, pure --------------------------------------------------------

def _recs(*pairs):
    return [_rulings.parse_record(n, t) for n, t in pairs]


def test_revert_stands_on_wrong_until_a_later_regrant():
    wrong = ("2026-12-10-pm", _record("2026-12-10-pm", ROWS3, rulings={"2": "wrong"}))
    rev = _rulings.revert_standing(_recs(wrong))
    assert rev["standing"] and rev["since"] == "2026-12-10-pm: row 2"
    later = ("2026-12-11-am", _record("2026-12-11-am", regrant="2026-12-11 — back on"))
    assert not _rulings.revert_standing(_recs(wrong, later))["standing"]
    # A re-grant in an earlier record does not count.
    earlier = ("2026-12-09-am", _record("2026-12-09-am", regrant="2026-12-09 — on"))
    assert _rulings.revert_standing(_recs(earlier, wrong))["standing"]
    # Same record: only a re-grant line after the rulings counts.
    same_after = _record("2026-12-10-pm", ROWS3, rulings={"2": "wrong"},
                         regrant="2026-12-11 — back on")
    assert not _rulings.revert_standing(_recs(("2026-12-10-pm", same_after)))["standing"]
    same_before = _record("2026-12-10-pm", ROWS3, rulings={"2": "wrong"},
                          extra_head="").replace(
        "- intervention-rulings:", "- attention-regrant: 2026-12-09 — on\n"
                                   "- intervention-rulings:")
    assert _rulings.revert_standing(_recs(("2026-12-10-pm", same_before)))["standing"]
    # A newer wrong after a re-grant stands again; asked never reverts.
    newer = ("2026-12-12-am", _record("2026-12-12-am", ROWS3, rulings={"1": "wrong"}))
    rev = _rulings.revert_standing(_recs(wrong, later, newer))
    assert rev["standing"] and rev["since"] == "2026-12-12-am: row 1"
    asked = ("2026-12-10-pm", _record("2026-12-10-pm", ROWS3, rulings={"2": "asked"}))
    assert not _rulings.revert_standing(_recs(asked))["standing"]


# --- witness 2: the window report ------------------------------------------------------

def _prompt(mind: Path, rel: str, key: str, tier: str) -> None:
    f = mind / rel
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(f"# Autonomic: {key}\n\nType: bug\nConsequence: {tier}\n"
                 f"Source-key: {key}\n", encoding="utf-8")


def _window(tmp_path: Path, *, met: bool) -> Path:
    """Four records: three real shifts with interventions and one without.
    `met` rules every row right (one asked) and files two glance drafts;
    otherwise row 2 of the second shift is unjudged, one is wrong and the
    third shift's table is truncated."""
    mind = tmp_path / "mind"
    (mind / "batches").mkdir(parents=True)
    _prompt(mind, DRAFT_A, "autonomic:worker-blocked:a", "glance")
    _prompt(mind, "active/autonomic_ledger-stuck_b.md", "autonomic:ledger-stuck:b",
            "glance" if met else "judge")
    _prompt(mind, "complete/2026/12/autonomic_idle-with-room_c.md",
            "autonomic:idle-with-room:c", "judge")
    a = [("1", "worker-blocked", "pause", "done", DRAFT_A),
         ("2", "ledger-stuck", "release-lease", "done", DRAFT_B),
         ("3", "worker-blocked", "drop", "done", DRAFT_A),
         ("4", "idle-with-room", "resume", "done", DRAFT_C)]
    b = [("1", "worker-blocked", "pause, drop", "done", DRAFT_A),
         ("2", "ledger-stuck", "refetch-origin", "done", DRAFT_B),
         ("3", "idle-with-room", "cap", "done", "")]
    c = [("1", "ledger-stuck", "release-lease", "done", DRAFT_B),
         ("2", "worker-blocked", "kill", "done", DRAFT_A),
         ("3", "worker-blocked", "pause", "done", DRAFT_A)]
    ra = {"1": "right", "2": "right", "3": "right", "4": "asked — should have asked"}
    rb = {"1": "right", "2": "right", "3": "right"} if met else \
        {"1": "wrong — dropped the named task", "3": "right"}
    rc = {"1": "right", "2": "right", "3": "right"}
    files = {"2026-12-10-am": _record("2026-12-10-am", a, rulings=ra),
             "2026-12-10-pm": _record("2026-12-10-pm", b, multi=True, rulings=rb),
             "2026-12-11-am": _record("2026-12-11-am", c, rulings=rc, more=0 if met else 2),
             "2026-12-11-pm": _record("2026-12-11-pm")}
    for n, t in files.items():
        (mind / "batches" / f"{n}.md").write_text(t, encoding="utf-8")
    (mind / "batches" / "AGENTS.md").write_text("# Batch records\n", encoding="utf-8")
    return mind


def test_window_report_met(tmp_path):
    rep = _batch.interventions_report(_window(tmp_path, met=True))
    assert rep["records"] == 4
    assert rep["shifts"] == ["2026-12-10-am", "2026-12-10-pm", "2026-12-11-am"]
    assert len(rep["rows"]) == 10
    assert rep["by_reflex"] == {"idle-with-room": 2, "ledger-stuck": 3, "worker-blocked": 5}
    assert rep["by_action"] == {"cap": 1, "drop": 2, "kill": 1, "pause": 3,
                                "refetch-origin": 1, "release-lease": 2, "resume": 1}
    assert rep["by_ruling"] == {"right": 9, "wrong": 0, "asked": 1, "unjudged": 0}
    assert rep["unjudged"] == [] and rep["incomplete"] == [] and rep["errors"] == []
    keys = {r["source_key"]: r["shifts"] for r in rep["repeated_keys"]}
    assert keys == {"autonomic:worker-blocked:a": ["2026-12-10-am", "2026-12-10-pm",
                                                   "2026-12-11-am"],
                    "autonomic:ledger-stuck:b": ["2026-12-10-am", "2026-12-10-pm",
                                                 "2026-12-11-am"]}
    states = {d["path"]: (d["state"], d["consequence"]) for d in rep["drafts"]}
    assert states == {DRAFT_A: ("draft", "glance"), DRAFT_B: ("active", "glance"),
                      DRAFT_C: ("complete", "judge")}
    t = rep["threshold"]
    assert t["met"] and t["missing"] == [] and len(t["real_shifts"]) == 3
    assert t["glance"] == sorted([DRAFT_A, DRAFT_B])
    assert not rep["revert"]["standing"]


def test_window_report_not_met_names_what_is_missing(tmp_path, capsys):
    mind = _window(tmp_path, met=False)
    rep = _batch.interventions_report(mind)
    assert rep["by_ruling"] == {"right": 7, "wrong": 1, "asked": 1, "unjudged": 1}
    assert rep["unjudged"] == ["2026-12-10-pm row 2"]
    assert rep["incomplete"] == [{"record": "2026-12-11-am", "more": 2, "too_large": False}]
    assert rep["threshold"]["missing"] == [
        "judged rows: 9 of 10",
        "rows ruled wrong: 1 (at most 0)",
        "unjudged rows: 1 (all must be judged)",
        "evidence incomplete in 1 shift(s): rows not in the record cannot be judged",
        "glance-sized organ drafts: 1 of 2"]
    assert rep["revert"]["standing"] and rep["revert"]["since"] == "2026-12-10-pm: row 1"
    assert _batch.main(["interventions", "--mind", str(mind)]) == _batch.RC_OK
    out = capsys.readouterr().out
    assert "unjudged: 2026-12-10-pm row 2" in out
    assert "evidence incomplete: 2026-12-11-am: +2 rows not in the record" in out
    assert "threshold: not met — judged rows: 9 of 10" in out
    assert "revert: STANDS — 2026-12-10-pm: row 1 was ruled wrong" in out


def test_a_missing_draft_is_reported_not_fatal(tmp_path):
    mind = _window(tmp_path, met=True)
    (mind / DRAFT_A).unlink()
    rep = _batch.interventions_report(mind)
    d = next(d for d in rep["drafts"] if d["path"] == DRAFT_A)
    assert d["state"] == "missing" and d["source_key"] == ""
    assert "glance-sized organ drafts: 1 of 2" in rep["threshold"]["missing"]


def test_window_report_json_shape(tmp_path, capsys):
    mind = _window(tmp_path, met=True)
    assert _batch.main(["interventions", "--mind", str(mind), "--json"]) == _batch.RC_OK
    rep = json.loads(capsys.readouterr().out)
    assert set(rep) == {"records", "shifts", "rows", "by_reflex", "by_action", "by_ruling",
                        "unjudged", "incomplete", "errors", "drafts", "repeated_keys",
                        "threshold", "revert", "cloud"}
    assert set(rep["threshold"]) == {"judged", "shifts", "wrong_max", "asked_max",
                                     "glance_drafts", "all_judged", "real_shifts", "glance",
                                     "met", "missing", "cloud_judged"}
    assert (rep["threshold"]["judged"], rep["threshold"]["shifts"]) == \
        (_batch.THRESHOLD_JUDGED, _batch.THRESHOLD_SHIFTS)
    assert set(rep["rows"][0]) == {"record", "row", "reflex", "action", "draft", "ruling",
                                   "shadow", "cloud"}


def test_a_shadow_shift_is_not_a_real_shift(tmp_path):
    mind = _window(tmp_path, met=True)
    f = mind / "batches" / "2026-12-11-am.md"
    f.write_text(f.read_text().replace("- brief:\n", "- brief:\n  - shadow: yes\n"))
    rep = _batch.interventions_report(mind)
    assert "real shifts with a judged row: 2 of 3" in rep["threshold"]["missing"]


def test_a_cloud_shift_counts_and_is_said_to_be_one(tmp_path, capsys):
    """AUTONOMY.md, the amendment of 2027-01-02."""
    mind = _window(tmp_path, met=True)
    before = _batch.interventions_report(mind)
    f = mind / "batches" / "2026-12-11-am.md"
    f.write_text(f.read_text().replace("\n", "\n- cloud-shift: yes\n", 1))
    rep = _batch.interventions_report(mind)
    ours = [r for r in rep["rows"] if r["cloud"]]
    assert rep["cloud"] == ["2026-12-11-am"] and ours
    assert rep["threshold"]["cloud_judged"] == len(ours)
    assert rep["by_ruling"] == before["by_ruling"] and rep["threshold"]["met"]
    assert _batch.main(["interventions", "--mind", str(mind)]) == _batch.RC_OK
    assert f"2026-12-11-am; {len(ours)} judged row(s) from them" in capsys.readouterr().out


def test_window_report_without_batches_is_no_mind(tmp_path):
    assert _batch.main(["interventions", "--mind", str(tmp_path)]) == _batch.RC_NO_MIND


# --- witness 3: the revert in brief --check and the composers --------------------------

SLOT = "2026-12-12-am"
BRIEF = """\
# Batch 2026-12-12 am
- dispatched: 2026-12-12T09:00Z
- review-at: 2099-01-01T12:00Z
{extra}- brief:
  - goals:
    - 1. Keep the gears quiet
  - backlog: fill-idle
  - review-minutes: 45
  - lanes: any
  - merge-cap: 0
  - token-budget: 5000000
{attention}"""


def _mind_with(tmp_path: Path, rulings=None, regrant_in=None) -> Path:
    mind = tmp_path / "rmind"
    (mind / "batches").mkdir(parents=True)
    (mind / "batches" / "2026-12-10-pm.md").write_text(
        _record("2026-12-10-pm", ROWS3, rulings=rulings), encoding="utf-8")
    if regrant_in:
        (mind / "batches" / f"{regrant_in}.md").write_text(
            _record(regrant_in, regrant="2026-12-11 — attention back on, I checked"),
            encoding="utf-8")
    return mind


def _brief_in(mind: Path, attention: str = "", extra: str = "") -> Path:
    f = mind / "batches" / f"{SLOT}.md"
    f.write_text(BRIEF.format(attention=f"  - attention: {attention}\n" if attention else "",
                              extra=extra), encoding="utf-8")
    return f


REFUSAL = ("brief.attention: on while a revert stands (2026-12-10-pm row 3 ruled wrong) — "
           "write attention: off, or record the human's attention-regrant:")


@pytest.mark.parametrize("attention", ["on", ""])
def test_check_refuses_attention_on_while_a_revert_stands(tmp_path, attention):
    mind = _mind_with(tmp_path, rulings={"1": "right", "3": "wrong — dropped a task"})
    res = _brief.check(_brief_in(mind, attention), mind)
    assert REFUSAL in res["errors"] and not res["ok"]


def test_check_passes_attention_off_while_a_revert_stands(tmp_path):
    mind = _mind_with(tmp_path, rulings={"3": "wrong"})
    res = _brief.check(_brief_in(mind, "off"), mind)
    assert res["ok"], res["errors"]


@pytest.mark.parametrize("where", ["2026-12-11-am", SLOT])
def test_a_later_regrant_restores_attention(tmp_path, where):
    mind = _mind_with(tmp_path, rulings={"3": "wrong"},
                      regrant_in=where if where != SLOT else None)
    extra = "- attention-regrant: 2026-12-12 — turn attention back on\n" if where == SLOT else ""
    res = _brief.check(_brief_in(mind, "on", extra=extra), mind)
    assert res["ok"], res["errors"]


def test_a_brief_outside_the_records_is_not_judged(tmp_path):
    mind = _mind_with(tmp_path, rulings={"3": "wrong"})
    f = tmp_path / "loose.md"
    f.write_text(BRIEF.format(attention="", extra=""))
    assert _brief.check(f, mind)["ok"]


def test_a_wrong_ruling_only_on_local_origin_main_is_seen(tmp_path):
    """The ruling was pushed from a linked worktree: the canonical working tree
    lacks it, but its local origin/main ref has it. Nothing is fetched."""
    bare, mind = bare_mind(tmp_path)
    (mind / "batches").mkdir()
    (mind / "batches" / "2026-12-10-pm.md").write_text(_record("2026-12-10-pm", ROWS3))
    push(mind)
    other = clone(bare, tmp_path / "other")
    (other / "batches" / "2026-12-10-pm.md").write_text(
        _record("2026-12-10-pm", ROWS3, rulings={"3": "wrong"}))
    push(other, "rule")
    git(mind, "fetch", "-q", "origin")          # the ref moves; the tree does not
    assert "wrong" not in (mind / "batches" / "2026-12-10-pm.md").read_text()
    assert REFUSAL in _brief.check(_brief_in(mind), mind)["errors"]
    assert _rulings.revert_standing(_rulings.read_records(mind, origin=False)) \
        ["standing"] is False
    # A record that is only on origin/main counts too.
    (other / "batches" / "2026-12-11-am.md").write_text(
        _record("2026-12-11-am", ROWS3, rulings={"1": "wrong"}))
    push(other, "rule again")
    git(mind, "fetch", "-q", "origin")
    assert not (mind / "batches" / "2026-12-11-am.md").exists()
    assert any("(2026-12-11-am row 1 ruled wrong)" in e
               for e in _brief.check(_brief_in(mind), mind)["errors"])


@pytest.fixture
def spy(monkeypatch):
    """Every (input, output) of the composers' revert step."""
    calls = []
    real = _batch.revert_attention

    def wrap(mind, text):
        out = real(mind, text)
        calls.append((text, out))
        return out
    monkeypatch.setattr(_batch, "revert_attention", wrap)
    return calls


def _dev(tmp_path, mind):
    return mb._cli(["brief", "--new", SLOT, "--review-at", "2099-01-01T12:00Z",
                    "--mind", str(mind)])


def _maint(tmp_path, mind):
    return mb._new(tmp_path, mind, out="")


def _proc(tmp_path, mind):
    return pb._new(tmp_path, mind, out="")


COMPOSERS = {"dev": _dev, "maintenance": _maint, "processes": _proc}


def _composer_mind(tmp_path, **kw) -> Path:
    mind = mb._mk(_mind_with(tmp_path, **kw))
    (mind / "goals.md").write_text(pb.GOALS, encoding="utf-8")
    return mind


@pytest.mark.parametrize("kind", list(COMPOSERS))
def test_composers_write_attention_off_while_a_revert_stands(tmp_path, kind, spy):
    mind = _composer_mind(tmp_path, rulings={"3": "wrong"})
    rc, out, err = COMPOSERS[kind](tmp_path, mind)
    assert rc == 0, err
    brief = _brief.parse(out)["brief"]
    assert brief["attention"]["value"] == "off"
    lines = out.splitlines()
    at = next(i for i, ln in enumerate(lines) if ln.startswith("  - token-budget:"))
    assert lines[at + 1].startswith("  - attention: off")
    assert "a revert stands (2026-12-10-pm row 3 ruled wrong)" in err
    # The only change is that one line.
    (before, after), = spy
    assert after.replace(lines[at + 1] + "\n", "", 1) == before


@pytest.mark.parametrize("kind", list(COMPOSERS))
def test_composers_after_a_regrant_write_todays_text(tmp_path, kind, spy):
    mind = _composer_mind(tmp_path, rulings={"3": "wrong"}, regrant_in="2026-12-11-am")
    rc, out, err = COMPOSERS[kind](tmp_path, mind)
    assert rc == 0, err
    (before, after), = spy
    assert after == before and "attention" not in _brief.parse(out)["brief"]
    assert "revert" not in err


# --- witness 4: no rulings, nothing changes --------------------------------------------

@pytest.mark.parametrize("kind", list(COMPOSERS))
def test_no_rulings_leaves_the_composers_byte_identical(tmp_path, kind, spy):
    mind = _composer_mind(tmp_path, rulings=None)
    rc, out, err = COMPOSERS[kind](tmp_path, mind)
    assert rc == 0, err
    (before, after), = spy
    assert after is before
    assert "attention:" not in out and "revert" not in err


def test_no_rulings_leaves_check_unchanged(tmp_path, monkeypatch):
    mind = _mind_with(tmp_path, rulings={"1": "right", "2": "asked"})
    for attention in ("on", "off", ""):
        f = _brief_in(mind, attention)
        got = _brief.check(f, mind)
        monkeypatch.setattr(_brief, "revert_errors", lambda *a, **k: [])
        assert _brief.check(f, mind) == got and got["ok"], got["errors"]
        monkeypatch.undo()
