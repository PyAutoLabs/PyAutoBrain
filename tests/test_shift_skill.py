"""The `/shift` door (physiology-life p6c, PyAutoBrain#843; ruling 1 of
2026-12-09): its own skill, a thin door that links `/batch`'s launch steps
rather than copying them, listed in COMMANDS.md and pointed at from `/batch`."""

from __future__ import annotations

from pathlib import Path

BRAIN = Path(__file__).resolve().parents[1]
SKILL = BRAIN / "skills" / "shift"


def test_the_skill_ships_and_is_discoverable():
    front = (SKILL / "SKILL.md").read_text()
    assert front.startswith("---\nname: shift\n")
    assert (BRAIN / ".claude" / "skills" / "shift").resolve() == SKILL
    assert (BRAIN / ".codex" / "skills" / "shift").resolve() == SKILL
    assert (BRAIN / ".claude" / "commands" / "shift.md").read_text() == \
        (SKILL / "shift.md").read_text()


def test_it_links_the_batch_launch_steps_and_does_not_copy_them():
    body = (SKILL / "shift.md").read_text()
    assert '../batch/reference.md' in body and '"Launching a shift brief"' in body
    launch = (BRAIN / "skills" / "batch" / "reference.md").read_text()
    copied = "compare the local file's `git hash-object`"
    assert copied in launch and copied not in body


def test_it_states_the_merge_split_and_stops_at_go():
    body = (SKILL / "shift.md").read_text()
    assert "--processes growth=N,homeostasis=M" in body
    assert "Growth may merge 4\n  glance tasks unattended" in body
    assert "heart-ack" in body and "## 5. Stop at Go" in body


def test_commands_and_batch_point_to_it():
    assert "**`/shift`**" in (BRAIN / "skills" / "COMMANDS.md").read_text()
    assert "(../shift/shift.md)" in (BRAIN / "skills" / "batch" / "batch.md").read_text()
