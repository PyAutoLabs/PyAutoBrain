"""Shift reliability 1d (PyAutoBrain#803): a fresh same-day brief can start
after an early close.

Incident 6 of the epic: a shift closed early (`early_close_ready`), and a
follow-up brief was blocked because `brief --new` refused slot `-pm2` and the
closed-early brief still counted as open for the two-open-briefs rule. Ruling
R2, "fresh brief only": no reopen route of any kind, and the
review-minutes-actual gate is unchanged.

Safety: a closed-early brief leaves the open count only. It is still ticked
inside its window, and that tick never spawns, closes out or digests again.
Fictional fixtures only; nothing reaches GitHub.
"""

from __future__ import annotations

import datetime as _dt
import shutil
from pathlib import Path

import pytest

import test_orchestrator_preflight as pf  # noqa: E402 — origin + brief fixtures
import test_watcher_latency as wl  # noqa: E402 — the real early-close fixture
from test_orchestrator_preflight import orch  # noqa: E402
from _shift_fixtures import _batch  # noqa: E402
from _shift_fixtures import at as _at  # noqa: E402

_brief = _batch._brief
MIN = _dt.timedelta(minutes=1)
NOW = pf.NOW                                    # 2026-11-04T09:00Z
ISSUE = "https://github.com/example-org/PyAutoMind/issues/7"


@pytest.fixture(autouse=True)
def _steering_read(monkeypatch):
    """The shift issue reads as no comments (offline)."""
    monkeypatch.setattr(orch, "gh_issue_comments", lambda *a, **k: [])


def _close_slot(home: Path, name: str) -> Path:
    """A slot whose shift closed early: digest marker and `closed_early`."""
    slot = home / name
    (slot / "leases").mkdir(parents=True)
    (slot / orch.DIGEST_MARKER).write_text('{"at": "2026-11-04T08:40:00Z"}\n')
    c = orch.read_counters(slot)
    c["closed_early"] = "2026-11-04T08:40:00Z"
    orch._write_counters(slot, c)
    return slot


def _running_slot(home: Path, name: str) -> Path:
    """A slot whose shift is still running (or awaiting review): no digest."""
    slot = home / name
    (slot / "leases").mkdir(parents=True)
    orch._write_counters(slot, orch.read_counters(slot))
    return slot


# --- (a) find_briefs: a closed-early brief is not open -----------------------------

def test_closed_early_brief_does_not_count_toward_two_open_briefs(tmp_path):
    _, mind = pf._origin(tmp_path, {
        "2026-11-04-pm": (NOW - 60 * MIN, NOW + 150 * MIN),     # closed early
        "2026-11-04-pm2": (NOW - 5 * MIN, NOW + 180 * MIN)})    # the fresh brief
    home = tmp_path / "home"
    _close_slot(home, "2026-11-04-pm")
    paths, why = orch.find_briefs(mind, NOW, home=home)
    assert [p.stem for p in paths] == ["2026-11-04-pm2", "2026-11-04-pm"]
    assert "open briefs" not in why


def test_a_running_brief_still_counts_as_open(tmp_path):
    """Two briefs in their window, neither closed early: neither ticks, as
    before — a running slot (or one awaiting review) is open."""
    _, mind = pf._origin(tmp_path, {
        "2026-11-04-pm": (NOW - 60 * MIN, NOW + 150 * MIN),
        "2026-11-04-pm2": (NOW - 5 * MIN, NOW + 180 * MIN)})
    home = tmp_path / "home"
    _running_slot(home, "2026-11-04-pm")
    paths, why = orch.find_briefs(mind, NOW, home=home)
    assert paths == []
    assert why == "two open briefs on origin/main (2026-11-04-pm, 2026-11-04-pm2)"


def test_two_live_briefs_beside_a_closed_one_still_idle_the_live_ones(tmp_path):
    _, mind = pf._origin(tmp_path, {
        "2026-11-04-am": (NOW - 90 * MIN, NOW + 150 * MIN),     # closed early
        "2026-11-04-pm": (NOW - 60 * MIN, NOW + 150 * MIN),
        "2026-11-04-pm2": (NOW - 5 * MIN, NOW + 180 * MIN)})
    home = tmp_path / "home"
    _close_slot(home, "2026-11-04-am")
    paths, why = orch.find_briefs(mind, NOW, home=home)
    # Only the closed one is ticked, for its late sweep; no live grant holds.
    assert [p.stem for p in paths] == ["2026-11-04-am"]
    assert why == "two open briefs on origin/main (2026-11-04-pm, 2026-11-04-pm2)"


def test_a_closed_early_brief_alone_is_still_ticked_in_its_window_and_late(tmp_path):
    """Its slot keeps the late sweep: in the window and in the late window."""
    _, mind = pf._origin(tmp_path, {"2026-11-04-pm": (NOW - 60 * MIN, NOW + 150 * MIN)})
    home = tmp_path / "home"
    _close_slot(home, "2026-11-04-pm")
    paths, _why = orch.find_briefs(mind, NOW, home=home)
    assert [p.stem for p in paths] == ["2026-11-04-pm"]
    paths, _why = orch.find_briefs(mind, NOW + 160 * MIN, home=home)   # late window
    assert [p.stem for p in paths] == ["2026-11-04-pm"]


def test_a_closed_early_override_never_displaces_the_fresh_brief(tmp_path):
    """A stale `--brief` / env override naming the closed-early brief is
    ticked beside the open fresh brief, never in its place."""
    _, mind = pf._origin(tmp_path, {
        "2026-11-04-pm": (NOW - 60 * MIN, NOW + 150 * MIN),
        "2026-11-04-pm2": (NOW - 5 * MIN, NOW + 180 * MIN)})
    home = tmp_path / "home"
    _close_slot(home, "2026-11-04-pm")
    override = mind / "batches" / "2026-11-04-pm.md"
    paths, why = orch.find_briefs(mind, NOW, home=home, override=override)
    assert [p.stem for p in paths] == ["2026-11-04-pm2", "2026-11-04-pm"]
    assert "open briefs" not in why
    # The fresh brief as the override takes the open place, as before.
    fresh = mind / "batches" / "2026-11-04-pm2.md"
    paths, _why = orch.find_briefs(mind, NOW, home=home, override=fresh)
    assert [p.stem for p in paths] == ["2026-11-04-pm2", "2026-11-04-pm"]


def test_a_really_closed_slot_ticked_beside_the_fresh_brief_does_nothing_again(
        tmp_path, monkeypatch):
    """Safety: a slot the watcher itself closed early, ticked by `watch` beside
    a fresh `-pm2` brief, spawns nothing, closes nothing out and posts no
    second digest; the fresh brief ticks as the one open grant."""
    run = wl._early(tmp_path / "early", wl.PRS)
    r = run["tick"](1)
    assert r["closed_early"]
    real = orch.slot_dir(run["brief"], run["home"])
    posts = len(run["poster"].calls)
    assert posts == 1

    monkeypatch.setenv(orch.FAKE_ENV, "1")
    seed, mind = pf._origin(tmp_path, {
        "2026-11-04-pm": (NOW - 60 * MIN, NOW + 150 * MIN),
        "2026-11-04-pm2": (NOW + 3 * MIN, NOW + 180 * MIN)})
    home = tmp_path / "home"
    slot = home / "2026-11-04-pm"
    shutil.copytree(real, slot)
    marker = (slot / orch.DIGEST_MARKER).read_text()
    leases = sorted(p.name for p in (slot / "leases").iterdir())
    counters = orch.read_counters(slot)
    kw = {"home": home, "poster": run["poster"], "health": lambda u: "FAILED"}

    # The calibration gate is unchanged: the fresh brief grants nothing until
    # the closed record carries `review-minutes-actual:`.
    out = orch.watch(mind, now=_at(4), **kw)
    fresh = out["ticked"]["2026-11-04-pm2"]
    assert fresh["action"] == "idle" and "review-minutes-actual" in fresh["reason"], fresh

    rec = seed / "batches" / "2026-11-04-pm.md"
    rec.write_text(rec.read_text().replace("- brief:\n", "- review-minutes-actual: 5\n- brief:\n"))
    pf._git(seed, "commit", "-qam", "measured")
    pf._git(seed, "push", "-q", "origin", "HEAD:main")
    pf._git(mind, "pull", "-q")

    out = orch.watch(mind, now=_at(5), **kw)
    assert list(out["ticked"]) == ["2026-11-04-pm2", "2026-11-04-pm"], out
    assert out["ticked"]["2026-11-04-pm2"]["action"] == "ticked", out["ticked"]["2026-11-04-pm2"]
    closed = out["ticked"]["2026-11-04-pm"]
    assert closed["action"] == "idle" and "closed early" in closed["reason"]
    assert "spawned" not in closed and "closeouts" not in closed
    assert len(run["poster"].calls) == posts, "no second digest"
    assert (slot / orch.DIGEST_MARKER).read_text() == marker
    assert sorted(p.name for p in (slot / "leases").iterdir()) == leases
    after = orch.read_counters(slot)
    assert after["closed_early"] == counters["closed_early"]
    assert after.get("sessions") == counters.get("sessions")
    assert after.get("closeouts") == counters.get("closeouts")


# --- (b) brief --new accepts -pm2-style slots -------------------------------------

def _mind(tmp_path: Path) -> Path:
    mind = tmp_path / "mind"
    (mind / "draft").mkdir(parents=True)
    (mind / "batches").mkdir()
    (mind / "goals.md").write_text("# Goals\n\n## 1. Clear the queue\n")
    (mind / "queue.md").write_text("# Queue\n")
    return mind


@pytest.fixture
def _quiet_host(monkeypatch, tmp_path):
    monkeypatch.setenv(_batch.HOST_PROBE_ENV, "off")
    monkeypatch.setenv("PYAUTO_ORCHESTRATOR_HOME", str(tmp_path / "home"))


def _new(mind: Path, slot: str, out: Path) -> int:
    return _batch.main(["brief", "--new", slot, "--review-at", "2099-01-01T12:00Z",
                        "--mind", str(mind), "--out", str(out), "--issue", ISSUE])


@pytest.mark.parametrize("slot,label", [("2026-12-06-pm2", "afternoon"),
                                        ("2026-12-06-am2", "morning"),
                                        ("2026-12-06-pm9", "afternoon")])
def test_brief_new_accepts_a_fresh_same_day_slot(tmp_path, capsys, _quiet_host, slot, label):
    mind = _mind(tmp_path)
    out = tmp_path / f"{slot}.md"
    assert _new(mind, slot, out) == 0, capsys.readouterr().err
    text = out.read_text()
    assert text.startswith(f"# Batch 2026-12-06 {slot.rsplit('-', 1)[-1]}")
    assert label in text
    _brief.parse(text)


@pytest.mark.parametrize("slot", ["2026-12-06-pm1", "2026-12-06-pm0", "2026-12-06-pmx",
                                  "2026-12-06-pm22", "2026-12-06-night", "2026-12-06"])
def test_brief_new_still_refuses_other_slots(tmp_path, capsys, _quiet_host, slot):
    mind = _mind(tmp_path)
    assert _new(mind, slot, tmp_path / "out.md") == _batch.RC_USAGE
    assert "is not YYYY-MM-DD-am|pm" in capsys.readouterr().err
    assert not (tmp_path / "out.md").exists()


# --- (c) the review-minutes-actual gate is unchanged -------------------------------

CLOSED_RECORD = """\
# Batch 2026-12-06 pm
- dispatched: 2026-12-06T12:00Z
- review-at: 2026-12-06T18:00Z
{minutes}- brief:
  - goals:
    - 1. Clear the queue
  - backlog: none
"""


def test_the_fresh_brief_is_refused_until_the_closed_record_is_measured(
        tmp_path, capsys, _quiet_host):
    mind = _mind(tmp_path)
    closed = mind / "batches" / "2026-12-06-pm.md"
    closed.write_text(CLOSED_RECORD.format(minutes=""))
    fresh = mind / "batches" / "2026-12-06-pm2.md"
    assert _new(mind, "2026-12-06-pm2", fresh) == 0, capsys.readouterr().err
    gate = "review-minutes-actual: missing on the previous record 2026-12-06-pm.md"
    assert any(gate in e for e in _brief.check(fresh, mind)["errors"])
    closed.write_text(CLOSED_RECORD.format(minutes="- review-minutes-actual: 12\n"))
    assert not any("review-minutes-actual" in e for e in _brief.check(fresh, mind)["errors"])


# --- no reopen route ---------------------------------------------------------------

def test_no_reopen_route_exists(tmp_path, capsys):
    assert "reopen" not in orch.COMMANDS
    with pytest.raises(SystemExit):
        _batch.main(["brief", "--reopen", "2026-12-06-pm", "--mind", str(tmp_path)])
    capsys.readouterr()
