#!/usr/bin/env python3
"""pyauto-brain remodelling plan <library>... [--days N]
pyauto-brain remodelling list [--library L] [--repo <clone>]
pyauto-brain remodelling record <library> <clone> <report.json> <assessment.json> [--write]
pyauto-brain remodelling rule <id> approve|defer|decline --words "<the human's words>"
    --source <comment url | "chat YYYY-MM-DD"> [--write]
pyauto-brain remodelling status
pyauto-brain remodelling check <id> <clone>
pyauto-brain remodelling file <id> <clone> [--write]
pyauto-brain remodelling bugs list|filed|dropped ...

Remodelling (architecture orchestrator): one door to the tools docs/concepts/remodelling.md
describes. It adds nothing of its own. `plan` prints the reviews a brief can name. `list`,
`record` and `rule` keep the findings. `status` says what became of each one you approved,
`check` whether an approval can still be acted on, and `file` writes its prompt. `bugs` are
the ones a review noticed in passing.

Each verb takes the options of the tool behind it (`pyauto-brain remodelling <verb> --help`),
and `--mind <path>` before the verb for another PyAutoMind checkout.
"""

import sys
from pathlib import Path

BRAIN_HOME = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(BRAIN_HOME / "agents"), str(BRAIN_HOME / "agents" / "physiology")]

#: {verb: the module that answers it}. `plan` and `bugs` are words of this door only.
VERBS = {"plan": "process_remodelling", "bugs": "_remodelling_bugs",
         **dict.fromkeys(("list", "record", "rule"), "_remodelling_findings"),
         **dict.fromkeys(("status", "check", "file"), "_remodelling_handoff")}


def main(argv=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    mind = None
    if args[:1] == ["--mind"] and len(args) > 1:
        mind, args = args[1], args[2:]
    if not args or args[0] in ("-h", "--help"):
        print(__doc__)
        return 0 if args else 2
    verb, rest = args[0], args[1:]
    if verb not in VERBS:
        print(f"remodelling: no verb {verb!r}: one of {', '.join(VERBS)}", file=sys.stderr)
        return 2
    if mind is None:
        from _pyauto_root import pyauto_root
        from _repo_paths import repo_path
        mind = str(repo_path(pyauto_root(), "PyAutoMind"))
    tool = __import__(VERBS[verb])
    return tool.main(["--mind", mind, *([] if verb in ("plan", "bugs") else [verb]), *rest])


if __name__ == "__main__":
    raise SystemExit(main())
