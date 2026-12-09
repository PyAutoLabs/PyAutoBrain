"""`/add <task> [<process>]` (physiology-life p6c, PyAutoBrain#843).

In a brief with process blocks an optional second word names the block the
added task joins; without it the task joins Growth's block, as since 6a. A
word that is not a process, or a process the shift does not run, is refused
and nothing is added. A single-process brief takes its own process's name as
a no-op. Fixture repos come from the body map (the tenant firewall);
fictional prompts only; nothing reaches GitHub.
"""

from __future__ import annotations

import pytest

import test_orchestrator_dispatch as d  # noqa: E402 — the fake `claude`
import test_orchestrator_steering as st  # noqa: E402 — the /add git fixtures
import _brief  # noqa: E402
import _orchestrator as orch  # noqa: E402

X = st.X
LOGIN = st.LOGIN

#: The base brief's single block, as `_two_workers` leaves it.
_SINGLE = "  - tasks:\n    - draft/feature/pyautobrain/t1.md\n  - backlog: none\n" \
          "  - max-workers: 2\n"
_MULTI = """\
  - processes:
    - growth:
      - share: 70
      - tasks:
        - draft/feature/pyautobrain/t1.md
      - backlog: none
    - homeostasis:
      - share: 30
      - backlog: none
      - maintenance:
        - sources: census
  - max-workers: 2
"""


def _two_blocks(text: str) -> str:
    text = st._two_workers(text)
    assert _SINGLE in text, text
    return text.replace(_SINGLE, _MULTI).replace(
        "    - 1. sandbox shift\n", "    - 1. sandbox shift\n    - 2. maintenance: board findings\n")


def _run(tmp_path, monkeypatch, comment, edit=_two_blocks):
    mind, brief, home, slot, publish = st._add_shift(
        tmp_path, monkeypatch, drafts=[(X, st.LIB, "local-dev")], brief_edit=edit)
    claude, gh = d.FakeClaude(), st.FakeGitHub()
    st._tick(brief, mind, home, 0, claude, gh)
    publish()
    gh.add(LOGIN, comment, 1)
    r = st._tick(brief, mind, home, 2, claude, gh, {"t1": "working"})
    return r, orch.read_counters(slot), claude, brief


def test_parse_takes_an_optional_process_word():
    assert orch._parse_command("/add x homeostasis") == ("add", "x homeostasis")
    assert orch._parse_command("/add x") == ("add", "x")
    assert orch._parse_command("/drop x y") is None          # still one argument


def test_add_names_the_homeostasis_block(tmp_path, monkeypatch):
    r, c, claude, brief = _run(tmp_path, monkeypatch, "/add x homeostasis")
    ack = r["commands"][0]["ack"]
    assert ack == "added x (glance) to homeostasis: starts this tick; max-workers 2, 1 running."
    assert c["added"]["x"]["process"] == "homeostasis"
    assert c["picks"]["x"]["process"] == "homeostasis"
    eff = _brief.effective(_brief.parse(brief.read_text())["brief"], c)
    assert _brief.record_block(eff, "x.md") == "homeostasis"
    assert "x.md" not in {t.rsplit("/", 1)[-1] for t in
                          _brief.tasks_of(_brief.block_view(eff, "growth"))}


def test_add_without_a_process_joins_growth_as_before(tmp_path, monkeypatch):
    r, c, _claude, brief = _run(tmp_path, monkeypatch, "/add x")
    assert r["commands"][0]["ack"] == ("added x (glance): starts this tick; "
                                       "max-workers 2, 1 running.")
    assert "process" not in c["added"]["x"]
    assert c["picks"]["x"]["process"] == "growth"


@pytest.mark.parametrize("word, ack", [
    ("nosuch", "refused: /add: 'nosuch' is not a process — one of growth, homeostasis "
               "in this shift"),
    ("metabolism", "refused: /add: this shift has no metabolism process — its processes: "
                   "growth, homeostasis"),
])
def test_an_unknown_or_absent_process_is_refused(tmp_path, monkeypatch, word, ack):
    r, c, claude, _brief_path = _run(tmp_path, monkeypatch, f"/add x {word}")
    assert r["commands"][0]["ack"] == ack
    assert "added" not in c and st._spawned(claude) == ["shift:t1"]


def test_a_single_process_brief_refuses_another_process(tmp_path, monkeypatch):
    r, c, _claude, _b = _run(tmp_path, monkeypatch, "/add x homeostasis",
                             edit=st._two_workers)
    assert r["commands"][0]["ack"] == ("refused: /add: this shift has no homeostasis "
                                       "process — its processes: growth")
    assert "added" not in c


def test_a_single_process_brief_takes_its_own_process_name(tmp_path, monkeypatch):
    r, c, _claude, _b = _run(tmp_path, monkeypatch, "/add x growth", edit=st._two_workers)
    assert r["commands"][0]["ack"] == ("added x (glance): starts this tick; "
                                       "max-workers 2, 1 running.")
    assert "process" not in c["added"]["x"]


def test_effective_routes_each_added_task_to_its_block():
    brief = _brief.parse("# Batch\n- brief:\n  - goals:\n    - 1. g\n    - 2. maintenance: m\n"
                         + _MULTI + "  - merge-cap: 0\n")["brief"]
    counters = {"added": {"a": {"prompt": "draft/x/a.md"},
                          "b": {"prompt": "draft/x/b.md", "process": "homeostasis"}}}
    eff = _brief.effective(brief, counters)
    assert eff[_brief.ADDED_PROCESS_KEY]["value"] == "b.md=homeostasis"
    assert _brief.record_block(eff, "a.md") == "growth"
    assert _brief.record_block(eff, "b.md") == "homeostasis"
    # Nothing routed: the 6a rule, unchanged.
    plain = _brief.effective(brief, {"added": {"a": {"prompt": "draft/x/a.md"}}})
    assert _brief.ADDED_PROCESS_KEY not in plain
