"""PyAutoBrain#877: the brief composer writes an Adaptation block.

Witness: `batch brief --new <slot> --processes growth=60,homeostasis=20,
adaptation=20 --campaigns <eligible id>` writes a brief with an `adaptation:`
block (`share:` and `campaigns:` only) that passes `brief --check`, and its
split lines show Adaptation merging nothing; `growth=N,adaptation=K` leaves
Homeostasis (and the maintenance writer) out. `--campaigns` naming an unknown
or ineligible campaign, `adaptation=` without `--campaigns`, and `--campaigns`
without `adaptation=` are refused before anything is written. The existing
`growth=N,homeostasis=M` output is byte-identical to origin/main's composer
(frozen below as `_main_new_process_brief`).

Fixture boards (the 15c ones) beside a fixture Mind; placeholder names only.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

import test_batch_maintenance_brief as mb  # noqa: E402 — fixtures and the CLI
import test_batch_process_brief as pb  # noqa: E402 — the two-process CLI fixture
import test_physiology_adaptation as pa_fx  # noqa: E402 — the 15c board fixtures
from _shift_fixtures import _batch  # noqa: E402
import _brief  # noqa: E402


@pytest.fixture(autouse=True)
def _offline(monkeypatch):
    monkeypatch.setattr(mb._maintain, "ledger_url", lambda: (None, "tests: no ledger URL"))
    monkeypatch.setenv("PYAUTO_BRIEF_ISSUE", "off")
    monkeypatch.setenv("PYAUTO_HOST_PROBE", "off")


@pytest.fixture
def mind(tmp_path):
    """A Mind with goals, and the 15c Pulse and Insight boards beside it:
    Pulse `tools` (eligible) and `old` (superseded); Insight `hard`
    (eligible) and `plain` (its ready task has no card)."""
    pa_fx.boards(tmp_path)
    m = mb._mk(tmp_path / "mind")
    (m / "goals.md").write_text(pb.GOALS, encoding="utf-8")
    return m


def _new(tmp_path, mind, *extra, shares, out="brief.md"):
    """The composer CLI with the shift issue named (no issue is made)."""
    return pb._new(tmp_path, mind, "--issue", mb.ISSUE, *extra, out=out, shares=shares)


def _adaptation_block(text: str) -> list[str]:
    lines = text.split("\n")
    at = lines.index("    - adaptation:")
    block = [lines[at]]
    for ln in lines[at + 1:]:
        if not ln.startswith("      "):
            break
        block.append(ln)
    return block


def _checked(tmp_path, path, mind):
    rc, out, err = mb._check(tmp_path, path, mind)
    res = json.loads(out)
    assert rc == 0 and res["ok"], res["errors"]
    return [n for n in res["notes"] if n.startswith("process ")]


# --- the witness: three processes, and growth + adaptation -------------------------

def test_three_process_brief_has_an_adaptation_block_that_passes_check(mind, tmp_path):
    rc, out, err = _new(tmp_path, mind, "--campaigns", "tools,insight:hard",
                        shares="growth=60,homeostasis=20,adaptation=20")
    assert rc == 0, err
    text = (tmp_path / "brief.md").read_text()
    brief = _brief.parse(text)["brief"]
    blocks = _brief.processes_of(brief)
    assert list(blocks) == ["growth", "homeostasis", "adaptation"]
    assert [b["share"] for b in blocks.values()] == [60, 20, 20]
    block = _adaptation_block(text)
    assert block[1] == "      - share: 20"
    assert block[2].startswith("      - campaigns:")
    assert block[3:] == ["        - tools", "        - insight:hard"]
    assert _brief.campaigns_of(brief) == ["tools", "insight:hard"]
    view = _brief.block_view(brief, "adaptation")
    for key in ("tasks", "backlog", "scoped", "maintenance"):
        assert key not in view, key
    assert "## Maintenance" in text                 # Homeostasis still composed
    # The merge-cap comment and the split lines: Adaptation merges nothing.
    assert re.search(r"merge-cap: 5 .*growth \d, homeostasis \d, adaptation 0", text)
    assert "Adaptation may merge no task unattended" in out
    split = _checked(tmp_path, tmp_path / "brief.md", mind)
    assert len(split) == 3, split
    assert split[2].startswith("process Adaptation")
    assert split[2].endswith("Adaptation may merge no task unattended")


def test_growth_and_adaptation_leave_homeostasis_out(mind, tmp_path):
    rc, out, err = _new(tmp_path, mind, "--campaigns", "tools",
                        shares="growth=70,adaptation=30")
    assert rc == 0, err
    text = (tmp_path / "brief.md").read_text()
    brief = _brief.parse(text)["brief"]
    assert list(_brief.processes_of(brief)) == ["growth", "adaptation"]
    assert _adaptation_block(text)[1:] == [
        "      - share: 30", _adaptation_block(text)[2], "        - tools"]
    # No maintenance writer: no Homeostasis block, goal, section or filings.
    assert "    - homeostasis:" not in text and "## Maintenance" not in text
    assert not any(c["text"].split(". ", 1)[-1].startswith("maintenance:")
                   for c in brief["goals"]["children"])
    assert not list(mind.glob("draft/maintenance/**/*.md"))
    assert not (tmp_path / "home" / "maintain.json").exists()
    assert "growth 70% and adaptation 30%" in out
    split = _checked(tmp_path, tmp_path / "brief.md", mind)
    assert len(split) == 2 and split[1].endswith("Adaptation may merge no task unattended")


# --- refusals: nothing is written --------------------------------------------------

@pytest.mark.parametrize("shares, extra, needle", [
    ("growth=60,homeostasis=20,adaptation=20", (), "--campaigns <id>[,<id>] is required"),
    ("growth=70,homeostasis=30", ("--campaigns", "tools"), "--campaigns belongs to"),
    ("growth=60,adaptation=20", ("--campaigns", "nowhere"),
     "--campaigns nowhere — on neither the Pulse nor the Insight board"),
    ("growth=60,adaptation=20", ("--campaigns", "old"),
     "--campaigns old (pulse) — not eligible: "),
    ("growth=60,adaptation=20", ("--campaigns", "plain"),
     "--campaigns plain (insight) — not eligible: nocard: card missing"),
    ("growth=60,adaptation=20", ("--campaigns", "pulse:hard"), "on neither"),
    ("growth=60,adaptation=20", ("--campaigns", "tools,tools"), "tools named twice"),
    ("growth=60,homeostasis=30,adaptation=20", ("--campaigns", "tools"), "sum to 110"),
    ("homeostasis=30,adaptation=20", ("--campaigns", "tools"), "name growth beside"),
    ("growth=60,adaptation=0", ("--campaigns", "tools"), "whole percent"),
])
def test_refusals_write_nothing(mind, tmp_path, shares, extra, needle):
    rc, _, err = _new(tmp_path, mind, *extra, shares=shares)
    assert rc == 2 and needle in err, err
    assert not (tmp_path / "brief.md").exists()
    assert not list(mind.glob("draft/maintenance/**/*.md"))


def test_superseded_campaign_says_why(mind, tmp_path):
    from process_adaptation import EXCLUDED
    rc, _, err = _new(tmp_path, mind, "--campaigns", "old",
                      shares="growth=60,adaptation=20")
    assert rc == 2 and EXCLUDED["superseded"] in err, err


def test_campaigns_without_processes_is_refused(tmp_path):
    rc, _, err = mb._cli(["brief", "--new", mb.SLOT, "--review-at", mb.REVIEW_AT,
                          "--campaigns", "tools"])
    assert rc == 2 and "--campaigns belongs to" in err


def test_ambiguous_campaign_is_refused_unqualified(tmp_path):
    pa_fx.boards(tmp_path)
    pa_fx._board(tmp_path / "PyAutoInsight", [pa_fx._camp("tools")],
                 [pa_fx._task("probe", "tools")], {"probe": pa_fx._card_text()})
    m = tmp_path / "mind"
    m.mkdir()
    refused = _batch.campaign_refusals(m, ["tools", "pulse:tools", "insight:tools"])
    assert refused == ["tools — on both the pulse and insight boards; name it "
                       "pulse:tools or insight:tools"]


def test_the_merge_split_zeroes_adaptation():
    assert _batch.merge_split({"growth": 60, "homeostasis": 20, "adaptation": 20}, 5) == \
        {"growth": 3, "homeostasis": 1, "adaptation": 0}


# --- regression: the two-process brief is byte-identical to origin/main's ----------

def test_two_process_output_is_byte_identical_to_main(mind, tmp_path, monkeypatch):
    seen = []
    real = _batch.new_process_brief

    def spy(growth, maintenance, shares, **kw):
        text = real(growth, maintenance, shares, **kw)
        seen.append((text, _main_new_process_brief(growth, maintenance, shares,
                                                   shadow=kw.get("shadow", False))))
        return text
    monkeypatch.setattr(_batch, "new_process_brief", spy)
    for extra in ((), ("--shadow",)):
        rc, _, err = _new(tmp_path, mind, *extra, out="", shares="growth=70,homeostasis=30")
        assert rc == 0, err
    assert len(seen) == 2
    for branch, main in seen:
        assert branch == main


# Frozen from origin/main (7958b82) before PyAutoBrain#877: the reference the
# two-process output must still match byte for byte.
_M_ORDER = ("growth", "homeostasis")
_M_FROM = {"growth": ("tasks", "backlog", "scoped"),
           "homeostasis": ("tasks", "backlog", "scoped", "maintenance")}
_M_DROPPED = ("process", "goals", "merge-cap")
_M_CHUNK = re.compile(r"^  - ([A-Za-z0-9_-]+):")


def _main_composed_parts(text):
    head, _, sections = text.partition("\n\n")
    lines = head.rstrip("\n").split("\n")
    at = lines.index("- brief:")
    chunks = []
    for ln in lines[at + 1:]:
        m = _M_CHUNK.match(ln)
        if m:
            chunks.append((m.group(1), [ln]))
        else:
            chunks[-1][1].append(ln)
    return lines[:at], chunks, sections


def _main_new_process_brief(growth, maintenance, shares, *, shadow=False, merge_cap=5):
    import _allocate  # noqa: E402
    g_head, g_chunks, g_sections = _main_composed_parts(growth)
    _m_head, m_chunks, m_sections = _main_composed_parts(maintenance)
    g, m = dict(g_chunks), dict(m_chunks)
    goals = [ln for ln in (g.get("goals") or [])[1:]]
    m_goals = [re.sub(r"^(\s*- )\d+\.", rf"\g<1>{len(goals) + i + 1}.", ln)
               for i, ln in enumerate((m.get("goals") or [])[1:])]
    L = list(g_head) + ["- brief:",
                        "  - goals:                          # goals.md's, then the "
                        "maintenance goal"] + goals + m_goals
    L.append("  - processes:                      # each block's share of every "
             "budget (ruling 1)")
    blocks = {"growth": g, "homeostasis": m}
    for name in _M_ORDER:
        L += [f"    - {name}:", f"      - share: {shares[name]}"]
        for key in _M_FROM[name]:
            L += ["    " + ln for ln in blocks[name].get(key) or []]
    if shadow:
        L.append("  - shadow: yes                     # the whole shift proposes only")
    split = _allocate.split(merge_cap, shares)
    for key, lines in g_chunks:
        if key in _M_DROPPED or key in _M_FROM["growth"]:
            if key == "merge-cap":
                L.append(f"  - merge-cap: {merge_cap}                     # unattended "
                         "glance merges, split by share: "
                         + ", ".join(f"{p} {n}" for p, n in split.items()))
            continue
        L += lines
    text = "\n".join(L) + "\n"
    for sec in (g_sections, m_sections):
        if sec:
            text += "\n" + sec
    return text
