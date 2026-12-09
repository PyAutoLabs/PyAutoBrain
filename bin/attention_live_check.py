#!/usr/bin/env python3
"""attention_live_check — the live attention check of Autonomic (master orchestrator).

Stub workers, REAL `claude --bg` attention sessions, three injected faults over
an isolated throwaway Mind (PyAutoBrain#837). Writes evidence and a verdict;
`--build-only` seeds the isolated root and starts nothing. The logic lives in
agents/physiology/attention_live_check.py.

Exit: 0 PASS; 1 PARTIAL or FAIL; 2 usage.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "agents" / "physiology"))
from attention_live_check import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
