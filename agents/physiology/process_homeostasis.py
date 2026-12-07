"""agents/physiology/process_homeostasis.py — Homeostasis (maintenance orchestrator).

Keeps the organism healthy from the boards' findings. Its candidates are the
maintenance writer's generated prompts the brief names (`Source-key:`), its
digest line is the maintenance goal line, and a brief is its own when it has
a `maintenance:` block. Every answer delegates to the existing code
(`_batch.maintenance_tasks`, `_brief.maintenance_line`); see `_contract.py`.
"""

from __future__ import annotations

from pathlib import Path

from _contract import Process, batch, brief_module  # noqa: E402 — beside this file


class Homeostasis(Process):
    NAME = "homeostasis"

    def candidates(self, mind: Path, brief: dict) -> list[dict]:
        """The brief's named generated prompts, each with its tier, Witness,
        `Source-key:` and any repo claim holding it: `_batch.maintenance_tasks`."""
        return batch().maintenance_tasks(brief, Path(mind))

    def digest_line(self, brief: dict) -> str:
        """The maintenance goal line the digest already prints."""
        return brief_module().maintenance_line(brief)


PROCESS = Homeostasis()
