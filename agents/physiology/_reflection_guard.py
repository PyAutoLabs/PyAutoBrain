"""Decide whether one web search of a shift's Reflection lookup may go out.

Claude Code runs this before every WebSearch of that session and gives it the call as
JSON. Exit 2 stops the search and shows the session why. Anything this script cannot
read or decide is stopped too.

    _reflection_guard.py <the lookup's folder> <the folder holding the checkouts>
"""

import json
import signal
import sys


def main(folder, root):
    signal.alarm(30)        # a hook that runs out of time would let the search go
    from pathlib import Path

    import _reflection_papers as papers
    from process_reflection import project_names

    query = json.load(sys.stdin)["tool_input"]["query"]
    papers.allow_web(Path(folder), query, project_names(Path(root)))


if __name__ == "__main__":
    try:
        main(*sys.argv[1:])
    except BaseException as error:  # noqa: BLE001 — a search is let out only by finishing
        print(f"This search was not sent: {str(error) or type(error).__name__}", file=sys.stderr)
        raise SystemExit(2)
