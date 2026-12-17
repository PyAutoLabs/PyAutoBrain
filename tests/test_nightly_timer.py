"""tests/test_nightly_timer.py — who may start the nightly, and when (#860).

The timer starts it, the backup covers a missed start, and the pause switch
stops both but never a human's own run.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import subprocess
import tomllib
from datetime import datetime, timezone
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
RELEASE = ROOT / "agents" / "conductors" / "release"
NIGHTLY = ROOT / ".github" / "workflows" / "nightly-release.yml"
TIMER = ROOT / "nightly_timer"

spec = importlib.util.spec_from_file_location("nightly_backup", RELEASE / "nightly_backup.py")
backup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(backup)


def utc(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=timezone.utc)


def run(status="completed", conclusion="success", marker="success"):
    steps = [{"name": "Started automatically", "conclusion": marker}]
    return {"status": status, "conclusion": conclusion, "steps": steps, "html_url": "URL"}


# --- the backup's decision ---------------------------------------------------


@pytest.mark.parametrize(
    "now, slot",
    [
        ("2026-12-18T11:00", "2026-12-18T02:00"),
        ("2026-12-18T02:31", "2026-12-18T02:00"),
        # Delivered nearly a day late: the timer's slot has only just arrived.
        ("2026-12-18T02:10", "2026-12-17T02:00"),
        ("2026-12-18T00:30", "2026-12-17T02:00"),
    ],
)
def test_latest_slot(now, slot):
    assert backup.latest_slot(utc(now)) == utc(slot)


@pytest.mark.parametrize(
    "runs, start",
    [
        ([], True),
        ([run()], False),  # shipped, quiet and blocked nights are all green
        ([run(conclusion="failure")], True),
        ([run(conclusion="cancelled")], True),
        ([run(status="in_progress", conclusion=None)], False),
        ([run(status="in_progress", conclusion=None, marker=None)], False),
        ([{"status": "queued", "conclusion": None}], False),
        ([run(marker="skipped")], True),  # only a human's own run
        ([run(status="in_progress", conclusion=None, marker="skipped")], True),
        ([run(marker="skipped"), run()], False),
        ([run(), run(conclusion="failure")], False),
    ],
)
def test_decide(runs, start):
    assert backup.decide(runs)[0] is start


@pytest.fixture
def fake_gh(tmp_path, monkeypatch):
    """A `gh` that logs its calls and serves one JSON body to every `api` read."""
    log = tmp_path / "calls"
    log.write_text("")
    gh = tmp_path / "gh"

    def install(body: str | None):
        read = f"echo '{body}'" if body is not None else "echo boom >&2; exit 1"
        gh.write_text(f'#!/bin/sh\necho "$@" >> "{log}"\nif [ "$1" = api ]; then {read}; fi\n')
        gh.chmod(0o755)
        return log

    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")
    monkeypatch.delenv("PYAUTO_RELEASE_WEBHOOK_URL", raising=False)
    monkeypatch.setenv("NIGHTLY_RELEASES", "true")
    monkeypatch.setattr(backup, "REPO", "o/r")
    return install


def test_backup_starts_a_missed_night(fake_gh):
    log = fake_gh(json.dumps({"workflow_runs": []}))
    assert backup.main() == 0
    assert "workflow run nightly-release.yml" in log.read_text()
    assert "trigger=backup" in log.read_text()


def test_backup_paused_touches_nothing(fake_gh, monkeypatch):
    log = fake_gh(json.dumps({"workflow_runs": []}))
    monkeypatch.setenv("NIGHTLY_RELEASES", "false")
    assert backup.main() == 0
    assert log.read_text() == ""


def test_backup_never_starts_on_a_failed_read(fake_gh):
    log = fake_gh(None)
    assert backup.main() == 1
    assert "workflow run" not in log.read_text()


# --- the pause switch in nightly.sh ------------------------------------------


def drive(tmp_path, trigger, switch, event="workflow_dispatch"):
    """Run the driver with a `gh` that always fails: past step 0 it exits 1."""
    gh = tmp_path / "gh"
    gh.write_text('#!/bin/sh\n[ "$1" = --version ] || [ "$1" = auth ] && exit 0\nexit 1\n')
    gh.chmod(0o755)
    env = {k: v for k, v in os.environ.items() if k != "PYAUTO_RELEASE_WEBHOOK_URL"}
    env.update(
        PATH=f"{tmp_path}:{env['PATH']}",
        NIGHTLY_RELEASES=switch,
        GITHUB_EVENT_NAME=event,
        GH_TOKEN="x",
    )
    env.pop("NIGHTLY_TRIGGER", None)
    if trigger is not None:
        env["NIGHTLY_TRIGGER"] = trigger
    return subprocess.run(
        ["bash", str(RELEASE / "nightly.sh"), "--dry-run"],
        env=env, capture_output=True, text=True,
    )


@pytest.mark.parametrize(
    "trigger, event, switch, paused",
    [
        ("timer", "workflow_dispatch", "", True),
        ("backup", "workflow_dispatch", "false", True),
        (None, "schedule", "", True),
        ("timer", "workflow_dispatch", "true", False),
        ("manual", "workflow_dispatch", "", False),
        (None, "workflow_dispatch", "", False),
    ],
)
def test_pause_covers_automatic_runs_only(tmp_path, trigger, event, switch, paused):
    out = drive(tmp_path, trigger, switch, event)
    assert ("paused" in out.stdout) is paused
    if paused:
        assert out.returncode == 0
    else:  # it went on to step 0b, where the failing gh stops it
        assert "cannot authenticate" in out.stdout


def test_unknown_trigger_is_a_driver_error(tmp_path):
    out = drive(tmp_path, "tmier", "true")
    assert out.returncode == 1
    assert "unknown NIGHTLY_TRIGGER" in out.stderr


# --- the pieces agree with each other ----------------------------------------


def test_workflow_matches_the_timer_and_backup():
    workflow = yaml.safe_load(NIGHTLY.read_text())
    on = workflow[True]  # YAML 1.1 reads `on:` as a boolean
    assert "schedule" not in on
    trigger = on["workflow_dispatch"]["inputs"]["trigger"]
    assert trigger["default"] == "manual"
    assert {"timer", "backup"} < set(trigger["options"])
    assert "run-name" not in workflow  # it would replace the name Heart matches
    first = workflow["jobs"]["nightly"]["steps"][0]
    assert first["name"].startswith(backup.AUTOMATIC_STEP_PREFIX)

    timer = tomllib.loads((TIMER / "wrangler.toml").read_text())
    assert timer["triggers"]["crons"] == [f"0 {backup.SLOT_HOUR} * * *"]
    assert timer["vars"]["WORKFLOW"] == NIGHTLY.name == backup.WORKFLOW
    assert timer["workers_dev"] is False and timer["preview_urls"] is False


# --- the Worker --------------------------------------------------------------


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
@pytest.mark.parametrize(
    "replies, calls, ok",
    [
        ([204], 1, True),
        ([200], 1, True),
        ([502, 0, 204], 3, True),  # 0: the network call itself failed
        ([429, 204], 2, True),
        ([401], 1, False),  # a retry cannot fix a bad token
        ([404], 1, False),
        ([500, 500, 500, 500], 4, False),
    ],
)
def test_worker_retries_then_fails_loudly(tmp_path, replies, calls, ok):
    script = tmp_path / "t.mjs"
    script.write_text(f"""
import {{ startNightly }} from "{(TIMER / 'dispatch.mjs').as_uri()}";
const replies = {json.dumps(replies)}; const seen = [];
const fetch = async (url, init) => {{
  seen.push([url, init]);
  const status = replies[seen.length - 1];
  if (status === 0) throw new TypeError("network");
  return new Response(status === 204 ? null : "body", {{ status }});
}};
let ok = true;
try {{
  await startNightly({{ GITHUB_TOKEN: "secret-x", REPO: "o/r", WORKFLOW: "w.yml" }}, {{ fetch, wait: async () => {{}} }});
}} catch (e) {{ ok = false; if (String(e).includes("secret-x")) throw e; }}
console.log("RESULT " + JSON.stringify({{ ok, calls: seen.length, url: seen[0][0], body: JSON.parse(seen[0][1].body) }}));
""")
    out = subprocess.run(["node", str(script)], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    assert "secret-x" not in out.stdout + out.stderr
    result = json.loads(re.search(r"RESULT (.*)", out.stdout).group(1))
    assert (result["ok"], result["calls"]) == (ok, calls)
    assert result["url"] == "https://api.github.com/repos/o/r/actions/workflows/w.yml/dispatches"
    assert result["body"] == {"ref": "main", "inputs": {"trigger": "timer", "dry_run": "false"}}
