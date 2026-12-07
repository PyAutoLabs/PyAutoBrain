"""agents/physiology/process_growth.py — Growth (dev orchestrator).

Runs development work: the brief's named tasks, the queue and the backlog dip.
Every answer delegates to the batch conductor's planner (`_batch.survey`,
`_batch.planner_pool`, `_brief.scope`); see `_contract.py`.
"""

from __future__ import annotations

from pathlib import Path

from _contract import Process, batch  # noqa: E402 — on sys.path beside this file


class Growth(Process):
    NAME = "growth"

    def candidates(self, mind: Path, brief: dict) -> list[dict]:
        """Every surveyed prompt the planner would consider before a lane
        filters it: `_batch.survey` then `_batch.planner_pool`."""
        b = batch()
        return b.planner_pool(b.survey(Path(mind)))

    def digest_line(self, brief: dict) -> str:
        """Growth adds no line of its own beyond the digest's `Process:` line."""
        return ""


PROCESS = Growth()
