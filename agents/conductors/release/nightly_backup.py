#!/usr/bin/env python3
"""Start the nightly release when the external timer did not.

The Cloudflare timer (nightly_timer/) starts nightly-release.yml at 02:00 UTC.
GitHub's own schedule runs this script hours later, whenever it is delivered.
If an automatic run already reached an outcome for the latest 02:00 slot, or
one is still going, this does nothing. Otherwise it starts the night itself and
says on Slack that the timer failed.

An automatic run is recognised by a step name, not a run title: a custom
`run-name` also replaces the `name` Heart matches nightly runs by.

Exit: 0 stood down, paused or started the night; 1 could not tell or could not
start it (nothing is dispatched on a failed read).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import urllib.request
from datetime import datetime, timedelta, timezone

REPO = os.environ.get("GITHUB_REPOSITORY", "")  # set by Actions
WORKFLOW = "nightly-release.yml"
# Keep in step with the cron in nightly_timer/wrangler.toml.
SLOT_HOUR = 2
# Leave the timer this long to act before calling its slot missed.
GRACE = timedelta(minutes=30)
# Keep in step with the step name in nightly-release.yml.
AUTOMATIC_STEP_PREFIX = "Started automatically"
NOT_STARTED = {"queued", "pending", "waiting", "requested"}


def latest_slot(now: datetime) -> datetime:
    """The most recent 02:00 UTC the timer has had time to act on."""
    reference = now - GRACE
    slot = reference.replace(hour=SLOT_HOUR, minute=0, second=0, microsecond=0)
    return slot if slot <= reference else slot - timedelta(days=1)


def is_automatic(steps: list[dict]) -> bool:
    return any(
        str(s.get("name") or "").startswith(AUTOMATIC_STEP_PREFIX)
        and s.get("conclusion") != "skipped"
        for s in steps
    )


def decide(runs: list[dict]) -> tuple[bool, str]:
    """(start the night?, why) from this slot's runs, each with its `steps`."""
    failed = None
    for run in runs:
        status = run.get("status")
        if status in NOT_STARTED:
            return False, f"a nightly run is queued: {run.get('html_url')}"
        if not is_automatic(run.get("steps") or []):
            continue  # a human's own run says nothing about the timer
        if status != "completed":
            return False, f"the nightly is running: {run.get('html_url')}"
        # Green covers shipped, quiet and blocked nights (OUTCOME CONTRACT in
        # nightly-release.yml); anything else means the night was not judged.
        if run.get("conclusion") == "success":
            return False, f"the night already has an outcome: {run.get('html_url')}"
        failed = failed or run
    if failed:
        return True, f"the automatic run ended without an outcome: {failed.get('html_url')}"
    return True, "the 02:00 UTC timer did not start it (expired token, or Cloudflare?)"


def gh_json(path: str) -> dict:
    out = subprocess.run(["gh", "api", path], capture_output=True, text=True)
    if out.returncode != 0:
        raise RuntimeError(f"gh api {path}: {out.stderr.strip()[:200]}")
    return json.loads(out.stdout)


def slot_runs(slot: datetime) -> list[dict]:
    since = slot.strftime("%Y-%m-%dT%H:%M:%SZ")
    runs = gh_json(
        f"repos/{REPO}/actions/workflows/{WORKFLOW}/runs?per_page=50&created=%3E%3D{since}"
    )["workflow_runs"]
    for run in runs:
        if run.get("status") not in NOT_STARTED:
            jobs = gh_json(f"repos/{REPO}/actions/runs/{run['id']}/jobs")["jobs"]
            run["steps"] = [s for job in jobs for s in job.get("steps") or []]
    return runs


def notify(text: str) -> None:
    print(text)
    url = os.environ.get("PYAUTO_RELEASE_WEBHOOK_URL")
    if not url:
        print("PYAUTO_RELEASE_WEBHOOK_URL not set: not posted to Slack", file=sys.stderr)
        return
    request = urllib.request.Request(
        url,
        data=json.dumps({"text": text}).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        urllib.request.urlopen(request, timeout=20).close()
    except OSError as error:
        print(f"Slack POST failed: {error}", file=sys.stderr)


def main() -> int:
    if os.environ.get("NIGHTLY_RELEASES") != "true":
        print("NIGHTLY_RELEASES is not 'true': paused")
        return 0
    if not REPO:
        print("GITHUB_REPOSITORY is not set", file=sys.stderr)
        return 1
    slot = latest_slot(datetime.now(timezone.utc))
    try:
        start, why = decide(slot_runs(slot))
    except (RuntimeError, KeyError, ValueError) as error:
        notify(f"🚨 *nightly backup error*: could not check the {slot:%Y-%m-%d} night, so nothing was started. {error}")
        return 1
    print(f"slot {slot:%Y-%m-%d %H:%M} UTC: {why}")
    if not start:
        return 0
    out = subprocess.run(
        ["gh", "workflow", "run", WORKFLOW, "-R", REPO, "--ref", "main",
         "-f", "trigger=backup", "-f", "dry_run=false"],
        capture_output=True, text=True,
    )
    if out.returncode != 0:
        notify(f"🚨 *nightly backup error*: {why}. The backup could not start it either: {out.stderr.strip()[:200]}")
        return 1
    notify(f"⚠️ *nightly release started late by the backup*: {why}. Setup: nightly_timer/README.md in {REPO}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
