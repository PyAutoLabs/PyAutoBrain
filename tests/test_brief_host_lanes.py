"""Shift reliability 1c (PyAutoBrain#801): `brief --new` writes every lane the
host has.

Incident 5 of the epic: queued epics whose phases are `Lane: wsl-data` gave a
laptop shift nothing, because `brief --new` always wrote `any local-dev ral`.
Now the default lanes come from the host (`wsl-data` on WSL with the data
mount, `gpu` only when a GPU is visible), an explicit `--lanes` overrides
them, and `brief --check` names the lanes and the lane that would admit a
queued epic's skipped member. Fictional fixtures only.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from _shift_fixtures import _batch  # noqa: E402
_brief = _batch._brief

ISSUE = "https://github.com/example-org/PyAutoMind/issues/7"

LEDGER = """\
# Widgets epic

Type: feature
Target: LibAlpha
Difficulty: too-large
Autonomy: human-required
Status: campaign map — phases route one at a time
Epic: widgets
Lane: local-dev
"""

PHASE = """\
# Widgets phase 1: re-grid the widget cache

Type: feature
Target: LibAlpha
Repos:
- LibAlpha
Difficulty: small
Autonomy: safe
Priority: high
Status: draft
Consequence: judge
Witness: `pytest test_widgets.py` passes on the re-gridded cache
Review-minutes: 10
Unattended: ready
Lane: {lane}
Epic: widgets
Phase: 1

## Background

The widget cache lives on the data drive.
"""

QUEUE = """\
# Queue

## 1. Widgets epic
- kind: prompt
- ref: draft/feature/libalpha/widgets_epic.md
"""


def _mind(tmp_path: Path, lane: str = "wsl-data") -> Path:
    mind = tmp_path / "mind"
    folder = mind / "draft" / "feature" / "libalpha"
    folder.mkdir(parents=True)
    (mind / "batches").mkdir()
    (mind / "goals.md").write_text("# Goals\n\n## 1. Clear the queue\n")
    (folder / "widgets_epic.md").write_text(LEDGER)
    (folder / "widgets_p1_regrid.md").write_text(PHASE.format(lane=lane))
    (mind / "queue.md").write_text(QUEUE)
    return mind


def _host(monkeypatch, *, wsl: bool, gpu: bool = False) -> None:
    """A host with or without the WSL data mount and a GPU, probes on."""
    monkeypatch.delenv(_batch.HOST_PROBE_ENV, raising=False)
    monkeypatch.setattr(_batch, "_wsl_data_visible", lambda: wsl)
    monkeypatch.setattr(_batch, "_gpu_visible", lambda: gpu)


def _new(mind: Path, tmp_path: Path, capsys, *extra: str) -> tuple[Path, str]:
    out = tmp_path / "brief.md"
    capsys.readouterr()
    assert _batch.main(["brief", "--new", "2026-12-07-am", "--review-at",
                        "2099-01-01T12:00Z", "--mind", str(mind), "--out", str(out),
                        "--issue", ISSUE, *extra]) == 0
    return out, capsys.readouterr().err


def _lanes(brief: Path) -> list[str]:
    return _brief.lanes_of(_brief.parse(brief.read_text())["brief"])


@pytest.fixture(autouse=True)
def _empty_watcher_home(monkeypatch, tmp_path):
    """No real watcher home: the forecast reads only what a test writes."""
    monkeypatch.setenv("PYAUTO_ORCHESTRATOR_HOME", str(tmp_path / "home"))


def test_laptop_host_writes_wsl_data_and_the_queued_epic_yields_a_member(
        tmp_path, monkeypatch, capsys):
    """The Witness, part 1: on a host detected as the laptop (WSL with the
    data mount), `brief --new` grants `wsl-data`, and a queued epic whose
    next phase is `Lane: wsl-data` gives the shift that phase as a member."""
    _host(monkeypatch, wsl=True)
    mind = _mind(tmp_path)
    brief, err = _new(mind, tmp_path, capsys)
    assert _lanes(brief) == ["any", "local-dev", "ral", "wsl-data"]
    assert "lanes: any local-dev ral wsl-data (what this host has)" in err
    # `ral` is still granted, so its allowance block is still written.
    assert "ral-allowance:" in brief.read_text()
    d, _held, _note = _batch.check_plan(_brief.parse(brief.read_text())["brief"], mind)
    assert [Path(m["path"]).name for m in d["members"]] == ["widgets_p1_regrid.md"]


def test_host_without_wsl_data_keeps_the_default_lanes(tmp_path, monkeypatch, capsys):
    """The Witness, part 2: no WSL data and no GPU, the lanes stay
    `any local-dev ral`, and the wsl-data phase is not a member."""
    _host(monkeypatch, wsl=False)
    mind = _mind(tmp_path)
    brief, _err = _new(mind, tmp_path, capsys)
    assert _lanes(brief) == ["any", "local-dev", "ral"]
    d, _held, _note = _batch.check_plan(_brief.parse(brief.read_text())["brief"], mind)
    assert d["members"] == []


def test_gpu_lane_only_when_a_gpu_is_visible(tmp_path, monkeypatch, capsys):
    _host(monkeypatch, wsl=False, gpu=True)
    brief, _err = _new(_mind(tmp_path), tmp_path, capsys)
    assert _lanes(brief) == ["any", "local-dev", "ral", "gpu"]


def test_explicit_lanes_override_the_host(tmp_path, monkeypatch, capsys):
    """The Witness, part 3: `--lanes` is written exactly, whatever the host
    has; a lane list without `ral` writes no `ral-allowance:`."""
    _host(monkeypatch, wsl=True, gpu=True)
    mind = _mind(tmp_path)
    brief, err = _new(mind, tmp_path, capsys, "--lanes", "any,local-dev")
    assert _lanes(brief) == ["any", "local-dev"]
    assert "ral-allowance:" not in brief.read_text()
    assert "(from --lanes)" in err


def test_an_unknown_lane_in_lanes_is_a_usage_error(tmp_path, monkeypatch, capsys):
    _host(monkeypatch, wsl=True)
    rc = _batch.main(["brief", "--new", "2026-12-07-am", "--review-at",
                      "2099-01-01T12:00Z", "--mind", str(_mind(tmp_path)),
                      "--issue", ISSUE, "--lanes", "any laptop"])
    assert rc == _batch.RC_USAGE
    assert "--lanes laptop" in capsys.readouterr().err


def test_probe_off_writes_the_defaults(tmp_path, monkeypatch, capsys):
    """`PYAUTO_HOST_PROBE=off` (the suite's default) never probes."""
    monkeypatch.setenv(_batch.HOST_PROBE_ENV, "off")
    monkeypatch.setattr(_batch, "_wsl_data_visible", lambda: pytest.fail("probed"))
    monkeypatch.setattr(_batch, "_gpu_visible", lambda: pytest.fail("probed"))
    assert _batch.host_lanes() == ["any", "local-dev", "ral"]


def test_check_names_the_lanes_and_the_lane_that_admits_an_idle_epic(
        tmp_path, monkeypatch, capsys):
    """`brief --check` notes the brief's lanes, and a queued epic whose next
    phase only `wsl-data` would admit gets that fix on its fate line."""
    _host(monkeypatch, wsl=False)
    mind = _mind(tmp_path)
    brief, _err = _new(mind, tmp_path, capsys)
    capsys.readouterr()
    _batch.main(["brief", "--check", str(brief), "--mind", str(mind), "--no-premise"])
    out = capsys.readouterr().out
    assert "lanes: any local-dev ral" in out
    fate = next(line for line in out.splitlines() if "queue.md #1 widgets_epic" in line)
    assert "not in the brief's lanes" in fate
    assert "fix: add lane wsl-data to the brief's lanes:" in fate


def test_lanes_fix_wording():
    assert _batch.lanes_fix([]) == ""
    assert _batch.lanes_fix(["gpu"]) == "add lane gpu to the brief's lanes:"
    assert _batch.lanes_fix(["gpu", "wsl-data"]) == \
        "add lanes gpu wsl-data to the brief's lanes:"
