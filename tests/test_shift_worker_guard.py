"""tests/test_shift_worker_guard.py — shift workers never steer and never submit.

Phase 5 review, finding 5 (human ruling 2026-12-20: a PreToolUse guard).
Workers post under the human's login, so in a shift session
(`PYAUTO_SHIFT_WORKER=1`) the hook refuses a comment whose first line is a
steering command, and any RAL submit outside that packet's own submit
session (`PYAUTO_RAL_SUBMIT_SESSION=<packet>`). A human's session (no
marker) is never judged. Fails closed in a shift session.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

BRAIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BRAIN / "bin"))
sys.path.insert(0, str(BRAIN / "agents" / "conductors" / "batch"))
import shift_worker_guard as g  # noqa: E402
import _steer_commands as sc  # noqa: E402

HOOK = BRAIN / "bin" / "shift_worker_guard.py"


def run_hook(payload, env: dict) -> dict | None:
    body = payload if isinstance(payload, str) else json.dumps(payload)
    import os
    full = {k: v for k, v in os.environ.items()
            if k not in (g.WORKER_ENV, sc.SUBMIT_SESSION_ENV)}
    res = subprocess.run([sys.executable, str(HOOK)], input=body, capture_output=True,
                         text=True, env={**full, **env})
    assert res.returncode == 0, res.stderr
    return json.loads(res.stdout) if res.stdout.strip() else None


def bash(command: str) -> dict:
    return {"tool_name": "Bash", "tool_input": {"command": command}}


@pytest.fixture
def worker(monkeypatch):
    monkeypatch.setenv(g.WORKER_ENV, "1")
    monkeypatch.delenv(sc.SUBMIT_SESSION_ENV, raising=False)


# --- (a) steering comments -----------------------------------------------------------------

STEERING = [
    "gh issue comment 4242 --body '/go pk-1'",
    "gh issue comment 4242 -b '/go pk-1'",
    "gh issue comment 4242 --body='/pause'",
    'gh pr comment 7 --body "\n\n/stop"',
    "gh issue comment 4242 --edit-last --body '/drop t1'",
    "GH_PAGER= gh issue comment 4242 --body '/clear-sweep'",
    "cd x && gh issue comment 4242 --body '/cap merges 0'",
    "bash -c \"gh issue comment 1 --body '/go pk-1'\"",
    "gh issue comment 4242 --body-file - <<'EOF'\n/go pk-1\nEOF",
    "gh api repos/o/r/issues/4242/comments -f body='/go pk-1'",
    "gh api repos/o/r/issues/4242/comments --raw-field 'body=/resume'",
    "gh api -X PATCH repos/o/r/issues/comments/9 -f 'body=/kill t1'",
    "gh issue comment 4242 --body '**/go pk-1**'",
]


@pytest.mark.parametrize("command", STEERING)
def test_a_worker_comment_opening_with_a_steering_command_is_refused(worker, command):
    reason = g.check_command(command)
    assert reason and "steering command" in reason, command


def test_a_worker_posting_go_through_the_hook_is_refused_and_a_human_is_not():
    payload = bash("gh issue comment 4242 --body '/go pk-1'")
    out = run_hook(payload, {g.WORKER_ENV: "1"})
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert "`/go`" in out["hookSpecificOutput"]["permissionDecisionReason"]
    assert run_hook(payload, {}) is None                       # the human's own session


def test_body_files_are_read(worker, tmp_path):
    f = tmp_path / "post.md"
    f.write_text("\n/go pk-1\n")
    assert g.check_command(f"gh issue comment 4242 --body-file {f}")
    assert g.check_command(f"gh issue comment 4242 -F {f}")
    assert g.check_command(f"gh api repos/o/r/issues/1/comments -F body=@{f}")
    j = tmp_path / "c.json"
    j.write_text(json.dumps({"body": "/go pk-1"}))
    assert g.check_command(f"gh api repos/o/r/issues/1/comments --input {j}")
    f.write_text("**RAL packet `pk-1`** — pilot\n\nRelease it with `/go pk-1`.\n")
    assert g.check_command(f"gh issue comment 4242 --body-file {f}") is None


ALLOWED = [
    "gh issue comment 4242 --body 'parked pk-1; the human releases it with /go pk-1'",
    "gh issue view 4242 --comments",
    "gh api repos/o/r/issues/4242/comments",
    "gh pr view 7",
    "gh issue comment 4242 --body '/golden ratio'",
    "echo '/go pk-1'",
    "git commit -m '/go pk-1'",
]


@pytest.mark.parametrize("command", ALLOWED)
def test_ordinary_worker_commands_pass(worker, command):
    assert g.check_command(command) is None, command


BLIND = [
    "echo /go | gh issue comment 1 --body-file -",
    "gh issue comment 1 --body-file /no/such/file",
    "gh issue comment 1 --body \"$(cat post.md)\"",
    "gh issue comment 1",
    "gh api repos/o/r/issues/1/comments -X POST",
    "gh issue comment 1 --body 'unterminated",
]


@pytest.mark.parametrize("command", BLIND)
def test_a_body_the_guard_cannot_see_is_refused(worker, command):
    assert g.check_command(command), command


def test_unreadable_input_fails_closed_only_in_a_shift_session():
    out = run_hook("{not json", {g.WORKER_ENV: "1"})
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert run_hook("{not json", {}) is None


def test_mcp_comment_tools_are_judged(worker):
    assert g.check_mcp("mcp__github__add_issue_comment", {"body": "/go pk-1", "issue": 1})
    assert g.check_mcp("mcp__github__create_pull_request_review", {"body": "\n/stop"})
    assert g.check_mcp("mcp__github__add_issue_comment", {"body": "fine"}) is None
    assert g.check_mcp("mcp__github__get_issue", {"body": "/go pk-1"}) is None
    out = run_hook({"tool_name": "mcp__github__add_issue_comment",
                    "tool_input": {"body": "/go pk-1"}}, {g.WORKER_ENV: "1"})
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny"


def test_the_verbs_are_the_watchers_own_list():
    import _shift_fixtures  # noqa: F401,E402 — puts the batch conductor on the path
    import _orchestrator as orch  # noqa: E402
    assert orch.COMMANDS is sc.COMMANDS and orch._COMMAND_RE is sc.COMMAND_RE
    for verb in sc.COMMANDS:
        assert sc.starts_with_command(f"/{verb} x") == verb


# --- (b) RAL submits ---------------------------------------------------------------------------

SUBMITS = [
    "python3 /x/PyAutoBrain/bin/ral_packet.py --slot /s submit pk-1",
    "python3 /x/PyAutoBrain/bin/ral_packet.py submit pk-1",
    "pyauto-brain ral-packet submit pk-1",
    "/x/bin/pyauto-brain ral-packet --slot /s submit pk-1",
    "cd /x/producer && hpc/sync act submit hpc/campaign/hard.yaml --stage pilot",
    "/x/producer/hpc/sync act submit c.yaml --stage pilot --dry-run",
    "ssh-agent true; ./hpc/sync act cancel c.yaml",
]


@pytest.mark.parametrize("command", SUBMITS)
def test_a_submit_outside_the_submit_session_is_refused(worker, command):
    reason = g.check_command(command)
    assert reason and "submit session" in reason, command


def test_the_submit_session_may_submit_its_own_packet_only(worker, monkeypatch):
    monkeypatch.setenv(sc.SUBMIT_SESSION_ENV, "pk-1")
    assert g.check_command("python3 /x/bin/ral_packet.py --slot /s submit pk-1") is None
    assert g.check_command("hpc/sync act submit c.yaml --stage pilot") is None
    assert g.check_command("python3 /x/bin/ral_packet.py --slot /s submit pk-2")
    assert g.check_command("pyauto-brain ral-packet submit pk-2")


def test_parking_and_reading_stay_free(worker):
    for command in ("python3 /x/bin/ral_packet.py park --origin adaptation --task t",
                    "python3 /x/bin/ral_packet.py status --json",
                    "pyauto-brain ral-packet finish pk-1 --result ok",
                    "hpc/sync status c.yaml", "hpc/sync jobs"):
        assert g.check_command(command) is None, command


def test_a_human_session_may_submit():
    payload = bash("pyauto-brain ral-packet submit pk-1")
    assert run_hook(payload, {}) is None
    out = run_hook(payload, {g.WORKER_ENV: "1"})
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert run_hook(payload, {g.WORKER_ENV: "1", sc.SUBMIT_SESSION_ENV: "pk-1"}) is None
