"""agents/physiology/_contract.py — the one contract every process answers.

A process (ORGANISM.md "Physiology: processes and Life") answers the same
questions: where its candidates come from, what a brief admits, what it may
merge unattended, which executor runs its work, and the line it adds to the
digest. Epic physiology-life phase 3 gives Growth (dev orchestrator) and
Homeostasis (maintenance orchestrator) one module each behind this contract.

In this phase every answer delegates to the code that already decides it
(the batch conductor's `_batch`, `_brief` and `_maintain` modules). Nothing
is moved, and the watcher's tick does not call these modules for decisions
yet: they are the seam the later phases build on. Each answer names the
function it delegates to, and the tests hold it to that function; where the
tick does more than that function (Growth's candidates), the docstring says
what. Facts (status, merge tiers, executor,
sources) come from the registry, `_physiology.PROCESSES`.
"""

from __future__ import annotations

import sys
from pathlib import Path

BRAIN_HOME = Path(__file__).resolve().parents[2]
_BATCH_DIR = BRAIN_HOME / "agents" / "conductors" / "batch"
_SIZING_DIR = BRAIN_HOME / "agents" / "faculties" / "sizing"
for _d in (str(Path(__file__).resolve().parent), str(_SIZING_DIR), str(_BATCH_DIR)):
    if _d not in sys.path:
        sys.path.append(_d)

from _physiology import PROCESSES  # noqa: E402


def batch():
    """The batch conductor's `_batch` module, imported on first use: it reads
    the Mind's body map at import, which a registry read should not need."""
    import _batch  # noqa: E402
    return _batch


def brief_module():
    import _brief  # noqa: E402
    return _brief


class Process:
    """One process behind the contract. Subclasses set `NAME` and override
    `candidates` and `digest_line`; the rest is shared."""

    NAME = ""

    def entry(self) -> dict:
        """The registry entry (config/physiology.yaml, via `_physiology`)."""
        return PROCESSES[self.NAME]

    def label(self) -> str:
        return self.entry()["label"]

    def owns(self, brief: dict) -> bool:
        """Whether a shift with this brief runs as this process."""
        return brief_module().process_of(brief) == self.NAME

    def candidates(self, mind: Path, brief: dict) -> list[dict]:  # pragma: no cover
        raise NotImplementedError

    def admits(self, records: list[dict], brief: dict):
        """What the brief admits of `records`: `_brief.scope`, which already
        reads a maintenance brief's own-work rules."""
        return brief_module().scope(records, brief)

    def merge_tiers(self) -> tuple[str, ...]:
        """The Consequence tiers this process may merge unattended. The merge
        gates enforce them; this is the registry's statement of them."""
        return tuple(self.entry()["merge_tiers"])

    def executor(self) -> str:
        return self.entry()["executor"]

    def sources(self) -> tuple[str, ...]:
        return tuple(self.entry()["sources"])

    def digest_line(self, brief: dict) -> str:  # pragma: no cover
        raise NotImplementedError
