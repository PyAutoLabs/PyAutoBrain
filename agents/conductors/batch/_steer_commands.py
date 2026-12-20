"""The shift's steering verbs, in one place (stdlib only).

`_orchestrator` parses the human's comments on the shift issue with
`COMMAND_RE`; `bin/shift_worker_guard.py` (a PreToolUse hook) refuses a
shift worker's comment whose first non-empty line starts with one of these
verbs (`starts_with_command`), so a worker posting under the human's login
can never steer the shift. Both import from here, so the verbs are never
copied by hand.
"""

from __future__ import annotations

import re

#: The steering commands, read from the human's comments on the shift issue.
#: `/go <packet>` (phase 5) releases one parked RAL packet; human-only — it is
#: never in `_attention.ALLOWED_COMMANDS`.
COMMANDS = ("pause", "resume", "drop", "stop", "add", "cap", "kill", "clear-sweep", "go")
_VERBS = "|".join(re.escape(c) for c in COMMANDS)
#: A comment's first non-empty line, as the watcher enacts it.
COMMAND_RE = re.compile(rf"^/({_VERBS})\b[ \t]*(\S+)?(?:[ \t]+(\S+))?[ \t]*$")
#: Any first line that opens with a steering verb: wider than `COMMAND_RE`,
#: so the guard refuses everything the watcher could ever read as a command.
VERB_RE = re.compile(rf"^[`*_>\s]*/({_VERBS})\b", re.IGNORECASE)
#: The env marker only a RAL packet's submit session carries: its packet id
#: (set by `RealSpawner.spawn_packet` and the dry shift's `fake_submit`).
SUBMIT_SESSION_ENV = "PYAUTO_RAL_SUBMIT_SESSION"


def first_line(body: str) -> str:
    return next((ln.strip() for ln in str(body or "").splitlines() if ln.strip()), "")


def starts_with_command(body: str) -> str:
    """The steering verb `body`'s first non-empty line opens with, or ""."""
    m = VERB_RE.match(first_line(body))
    return m.group(1).lower() if m else ""
