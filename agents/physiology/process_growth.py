"""agents/physiology/process_growth.py — Growth (dev orchestrator).

Runs development work: the brief's named tasks, the queue and the backlog dip.
Every answer delegates to the batch conductor (`_batch.survey`,
`_brief.scope`); see `_contract.py`.
"""

from __future__ import annotations

from pathlib import Path

from _contract import Process, batch  # noqa: E402 — on sys.path beside this file


class Growth(Process):
    NAME = "growth"

    def candidates(self, mind: Path, brief: dict) -> list[dict]:
        """The survey the tick's plan starts from: `_batch.survey`. The tick
        then adds the human's `/add` records, sets aside tasks parked on a
        question and plans with the brief (`_orchestrator._tick_body`'s
        `plan()`, a closure phase 3 does not restructure). Those steps stay
        in the tick until a later phase moves them behind this contract."""
        return batch().survey(Path(mind))

    def digest_line(self, brief: dict) -> str:
        """Growth adds no line of its own beyond the digest's `Process:` line."""
        return ""


PROCESS = Growth()
