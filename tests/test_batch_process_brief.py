"""Physiology-life p6c (PyAutoBrain#843): the two-process brief composer.

Witness (1): `batch brief --new <slot> --processes growth=70,homeostasis=30
--out <file>` writes one brief with a Growth block (the dev composer's goals,
tasks and dip) and a Homeostasis block (the maintenance writer's generated
prompts and `maintenance:`), makes its shift issue (stubbed here), and passes
`brief --check`. Rulings of 2026-12-09: live unless `--shadow`; the dev lanes;
goals.md's goals then the maintenance goal; the maintenance writer's side
effects as for `--maintenance`; shared keys at the top; `merge-cap: 5`, split
by share and stated in plain words. Placeholder repos and fixture boards only.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import test_batch_maintenance_brief as mb  # noqa: E402 — fixtures and the CLI
from _shift_fixtures import _batch  # noqa: E402
import _brief  # noqa: E402

GOALS = """# Goals

## 1. Land the flywheel rework
- epics: flywheel-rework

## 2. Keep the gears quiet
"""


@pytest.fixture(autouse=True)
def _no_ledger(monkeypatch):
    monkeypatch.setattr(mb._maintain, "ledger_url", lambda: (None, "tests: no ledger URL"))


@pytest.fixture
def mind(tmp_path):
    m = mb._mk(tmp_path / "mind")
    (m / "goals.md").write_text(GOALS, encoding="utf-8")
    return m


def _new(tmp_path, mind, *extra, out="brief.md", shares="growth=70,homeostasis=30"):
    b, h = mb._inputs(tmp_path)
    args = ["brief", "--new", mb.SLOT, "--processes", shares, "--review-at", mb.REVIEW_AT,
            "--board-json", str(b), "--census-json", str(tmp_path / "absent.json"),
            "--heart-json", str(h), "--home", str(tmp_path / "home"),
            "--hygiene-json", str(tmp_path / "ledger.jsonl"),
            "--at", mb.NOW.isoformat(), "--mind", str(mind)]
    if out:
        args += ["--out", str(tmp_path / out)]
    return mb._cli(args + list(extra))


def test_witness_one_brief_with_both_blocks_and_its_shift_issue(mind, tmp_path,
                                                                 monkeypatch):
    made = []
    monkeypatch.delenv("PYAUTO_BRIEF_ISSUE", raising=False)
    monkeypatch.setattr(_batch, "create_shift_issue",
                        lambda m, slot, at, **k: made.append(slot) or (mb.ISSUE, ""))
    rc, out, err = _new(tmp_path, mind)
    assert rc == 0, err
    assert made == [mb.SLOT]                         # one shift issue, stubbed
    path = tmp_path / "brief.md"
    text = path.read_text()
    rec = _brief.parse(text)
    brief, top = rec["brief"], rec["top"]
    assert top["issue"]["value"] == mb.ISSUE
    assert _brief.is_multi(brief) and not _brief.is_shadow(brief)
    blocks = _brief.processes_of(brief)
    assert list(blocks) == ["growth", "homeostasis"]
    assert [b["share"] for b in blocks.values()] == [70, 30]
    # Growth: the dev composer's dip; Homeostasis: the generated prompts.
    g = _brief.block_view(brief, "growth")
    h = _brief.block_view(brief, "homeostasis")
    assert g["backlog"]["value"].startswith("scoped") and "maintenance" not in g
    assert _brief.maintenance_of(h) is not None
    assert h["backlog"]["value"].startswith("none")
    named = _brief.tasks_of(h)
    assert named and all(_brief.source_key((mind / t).read_text()) for t in named)
    # Goals: goals.md's in order, then the maintenance goal.
    goals = [c["text"] for c in brief["goals"]["children"]]
    assert goals[0] == "1. Land the flywheel rework"
    assert goals[1] == "2. Keep the gears quiet"
    assert goals[2].startswith("3. maintenance: board findings")
    # Shared keys at the top: the dev lanes and merge-cap 5, split by share.
    assert brief["lanes"]["value"] == "any local-dev ral"
    assert brief["merge-cap"]["value"] == "5"
    assert "ral-allowance" in brief and "token-budget" in brief
    assert "growth 4, homeostasis 1" in text
    for key in ("process", "tasks", "backlog", "scoped", "maintenance"):
        assert key not in brief, key
    # The maintenance writer's side effects, as for --maintenance.
    assert "## Maintenance" in text
    assert list(mind.glob("draft/maintenance/**/*.md"))
    assert (tmp_path / "home" / "maintain.json").is_file()
    assert (tmp_path / "home" / f"board_before.{mb.SLOT}.json").is_file()
    # The split, in plain words, on stdout.
    assert "Growth may merge 4 glance tasks unattended" in out
    assert "Homeostasis may merge 1 glance task unattended" in out
    # brief --check passes it, and notes the split per process.
    rc, out, err = mb._check(tmp_path, path, mind)
    res = json.loads(out)
    assert rc == 0 and res["ok"], res["errors"]
    split = [n for n in res["notes"] if n.startswith("process ")]
    assert len(split) == 2, res["notes"]
    assert split[0].startswith("process Growth (dev orchestrator) 70%: sessions ")
    assert split[0].endswith("merges 4 of 5 — Growth may merge 4 glance tasks unattended")
    assert split[1].startswith("process Homeostasis (maintenance orchestrator) 30%: ")
    assert split[1].endswith("merges 1 of 5 — Homeostasis may merge 1 glance task "
                             "unattended")
    assert [m["path"] for m in res["maintenance"]] == named


def test_shadow_holds_the_whole_shift_and_makes_no_issue(mind, tmp_path, monkeypatch):
    called = []
    monkeypatch.delenv("PYAUTO_BRIEF_ISSUE", raising=False)
    monkeypatch.setattr(_batch, "create_shift_issue", lambda *a, **k: called.append(a))
    rc, _, err = _new(tmp_path, mind, "--shadow")
    assert rc == 0, err
    assert called == []
    rec = _brief.parse((tmp_path / "brief.md").read_text())
    assert _brief.is_shadow(rec["brief"]) and "issue" not in rec["top"]
    assert _brief.check(tmp_path / "brief.md", mind)["ok"]


def test_a_preview_prints_and_files_nothing(mind, tmp_path):
    rc, out, err = _new(tmp_path, mind, out="")
    assert rc == 0, err
    assert "  - processes:" in out and "    - homeostasis:" in out
    assert not list(mind.glob("draft/maintenance/**/*.md"))
    assert not (tmp_path / "home" / "maintain.json").exists()


def test_the_maintenance_hold_applies(tmp_path):
    main = tmp_path / "main"
    mb._mk(main)
    mb._git(main, "init", "-q")
    mb._git(main, "add", "queue.md")
    mb._git(main, "commit", "-qm", "seed")
    rc, _, err = _new(tmp_path, main)
    assert rc == 2 and "refused" in err
    assert not (tmp_path / "brief.md").exists()


@pytest.mark.parametrize("shares, needle", [
    ("growth=70", "name both"),
    ("growth=70,homeostasis=40", "sum to 110"),
    ("growth=0,homeostasis=30", "whole percent"),
    ("growth=70,growth=30", "named once"),
    ("growth=70,autonomic=30", "named once"),
])
def test_bad_shares_are_refused(mind, tmp_path, shares, needle):
    rc, _, err = _new(tmp_path, mind, shares=shares)
    assert rc == 2 and needle in err, err


@pytest.mark.parametrize("flag", ["--maintenance", "--live"])
def test_processes_refuses_the_single_process_flags(mind, tmp_path, flag):
    rc, _, err = _new(tmp_path, mind, flag)
    assert rc == 2 and "drop --maintenance" in err


def test_shadow_alone_belongs_to_processes(tmp_path):
    rc, _, err = mb._cli(["brief", "--new", mb.SLOT, "--review-at", mb.REVIEW_AT,
                          "--shadow"])
    assert rc == 2 and "--shadow belongs to --processes" in err


def test_a_single_process_brief_has_no_split_lines():
    one = _brief.parse("# Batch x\n- brief:\n  - goals:\n    - 1. g\n  - merge-cap: 5\n")
    assert _batch.process_split_lines(one["brief"]) == []
    assert _batch.merge_split({"growth": 70, "homeostasis": 30}, 5) == \
        {"growth": 4, "homeostasis": 1}
