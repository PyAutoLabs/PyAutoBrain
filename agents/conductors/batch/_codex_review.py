"""Accounted independent review for one Codex shift worker.

Invoked synchronously by the worker, never a timer or an autonomous close-out.
The reviewer gets the existing faculty contract and repository paths, not the
writer's conversation. All review attempts remain part of that worker's spend.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import uuid

from _codex import isolated_command, write_json

SCHEMA = {"type": "object", "properties": {
    "verdict": {"type": "string", "enum": ["CLEAN", "FINDINGS", "BLOCKED"]},
    "report": {"type": "string"}}, "required": ["verdict", "report"],
    "additionalProperties": False}


def codex_result(result, output: Path) -> dict:
    # A fresh exec has one turn. Require complete usage before accepting a verdict.
    events = [json.loads(line) for line in result.stdout.splitlines() if line.strip()]
    turns = [e for e in events if isinstance(e, dict) and e.get("type") == "turn.completed"]
    if len(turns) != 1 or not isinstance(turns[0].get("usage"), dict):
        raise ValueError("expected one completed review turn with usage")
    usage = turns[0]["usage"]
    total, cached, generated = (usage.get(k) for k in
                                ("input_tokens", "cached_input_tokens", "output_tokens"))
    if any(type(n) is not int or n < 0 for n in (total, cached, generated)) or cached > total:
        raise ValueError("invalid Codex review usage")
    try:
        verdict = json.loads(output.read_text())
    except (ValueError, OSError):
        verdict = {}
    return {"structured_output": verdict, "is_error": any(
        isinstance(e, dict) and e.get("type") == "turn.failed" for e in events),
        "usage": {"input_tokens": total - cached, "output_tokens": generated,
                  "cache_creation_input_tokens": 0, "cache_read_input_tokens": cached}}


def review(task: str, repos: list[Path], *, run=None) -> dict:
    directory = os.environ.get("PYAUTO_CODEX_SESSION_DIR")
    if os.environ.get("PYAUTO_SHIFT_WORKER") != "1" or not directory:
        raise ValueError("review helper is only for a registered Codex shift worker")
    directory = Path(directory)
    state = json.loads((directory / "state.json").read_text())
    if state.get("state") != "working" or state.get("agent_id") != "codex:" + directory.name:
        raise ValueError("Codex worker session is not running")
    repos = [p.resolve(strict=True) for p in repos]
    backend = os.environ.get("PYAUTO_REVIEW_BACKEND", "claude")
    if backend not in {"codex", "claude"}:
        raise ValueError("unrecognized reviewer backend")
    session = str(uuid.uuid4())
    prefix = directory / f"review-{session}"
    # Create evidence before the call; a killed/incomplete reviewer is unknown
    # spend, never silently zero. Each fresh attempt has a different identity.
    write_json(prefix.with_suffix(".request.json"), {"session_id": session, "task": task, "backend": backend,
                                                    "repos": list(map(str, repos))})
    faculty = Path(__file__).resolve().parents[2] / "faculties" / "review" / "AGENTS.md"
    brain = Path(__file__).resolve().parents[3]
    prompt = (f"You are the independent review faculty for task {task}. "
              f"Read {faculty}, then use {brain}/bin/pyauto-brain review --task {task} "
              "to prepare its review surface (use explicit repo paths if needed). "
              "Review both committed and uncommitted changes against origin/main in "
              + ", ".join(map(str, repos)) + ". "
              "Follow the faculty's code-review and verify pass. Read the task's "
              "Mind prompt and its Witness. Never edit source, fix findings, write "
              "Mind state, commit, push, merge or contact anyone. Never delegate or "
              "start another model. If evidence or permissions are insufficient, "
              "return BLOCKED. Return the structured verdict and full findings/evidence; "
              "CLEAN only when the faculty's requirements pass. This is ship leg 3, "
              "not the close-out adversary or merge authority.")
    argv = ["claude", "--print", "--model", "opus", "--effort", "medium",
            "--session-id", session, "--permission-mode", "auto", "--max-turns", "40",
            "--tools", "Read,Glob,Grep,Bash", "--output-format", "json",
            "--json-schema", json.dumps(SCHEMA), "--add-dir", *map(str, repos)]
    if backend == "codex":
        model = os.environ.get("PYAUTO_REVIEW_MODEL")
        if not model:
            raise ValueError("missing Codex reviewer model")
        schema = prefix.with_suffix(".schema.json")
        output = prefix.with_suffix(".verdict.json")
        write_json(schema, SCHEMA)
        argv = isolated_command(model, os.environ.get("PYAUTO_REVIEW_EFFORT", "medium"),
                                directory, readonly=True)
        argv[-1:-1] = ["--output-schema", str(schema), "--output-last-message", str(output)]
    run = run or subprocess.run
    try:
        result = run(argv, input=prompt, text=True, capture_output=True, cwd=brain.parent,
                     timeout=1800)
        payload = codex_result(result, output) if backend == "codex" else json.loads(result.stdout)
        if not isinstance(payload, dict):
            raise ValueError("review output is not an object")
        write_json(prefix.with_suffix(".result.json"), payload)
        verdict = payload.get("structured_output") or {}
        if result.returncode or payload.get("is_error") or not isinstance(verdict, dict):
            raise ValueError("review session failed")
        if (verdict.get("verdict") not in {"CLEAN", "FINDINGS", "BLOCKED"}
                or not isinstance(verdict.get("report"), str) or not verdict["report"].strip()):
            raise ValueError("review returned no recognized verdict")
        return {**verdict, "session_id": session, "evidence": str(prefix.with_suffix(".result.json"))}
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        return {"verdict": "BLOCKED", "report": str(exc), "session_id": session}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--task", required=True)
    parser.add_argument("--repo", type=Path, action="append", required=True)
    args = parser.parse_args()
    try:
        result = review(args.task, args.repo)
    except (ValueError, OSError) as exc:
        result = {"verdict": "BLOCKED", "report": str(exc)}
    print(json.dumps(result))
    return 0 if result["verdict"] == "CLEAN" else 1


if __name__ == "__main__":
    raise SystemExit(main())
