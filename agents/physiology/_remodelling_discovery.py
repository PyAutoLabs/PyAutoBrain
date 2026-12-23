"""Read committed Python edits and report evidence for human review only."""

import argparse
import ast
import itertools
import json
import os
import subprocess
from collections import Counter, defaultdict
from pathlib import Path
from dataclasses import dataclass


@dataclass
class Edit:
    path: str
    details: dict
    shapes: set
    keys: set
    imports: set


def git(repo, *args):
    # Disallow lazy network fetches from partial clones. Never read the index.
    return subprocess.check_output(
        ["git", "--no-optional-locks", "-C", repo, *args],
        env={**os.environ, "GIT_ALLOW_PROTOCOL": "", "GIT_NO_LAZY_FETCH": "1"},
        stderr=subprocess.DEVNULL,
        timeout=20,
    )


def changes(repo, commit):
    """Read NUL-separated paths and blob IDs, including Git-detected renames."""
    fields = iter(
        git(
            repo,
            "diff-tree",
            "--raw",
            "--no-abbrev",
            "--no-commit-id",
            "-z",
            "-r",
            "-M",
            "-l100",
            commit + "^",
            commit,
        ).split(b"\0")
    )
    for header in fields:
        if not header:
            break
        old_mode, mode, before, after, status = header.decode().split()
        old = os.fsdecode(next(fields))
        path = os.fsdecode(next(fields)) if status.startswith("R") else old
        if old.endswith(".py") or path.endswith(".py"):
            yield old, path, before, after, old_mode.startswith(
                ":100"
            ) and mode.startswith("100")


def is_test(path):
    """Judge by directory. Production modules such as test_mode.py also exist."""
    *folders, name = Path(path).parts
    return name == "conftest.py" or any(
        folder in ("test", "tests") or folder.startswith("test_") for folder in folders
    )


def tree(repo, blob, limit):
    if int(git(repo, "cat-file", "-s", blob)) > limit:
        raise ValueError("byte limit")
    src = git(repo, "cat-file", "blob", blob)
    if any(
        marker in src[:512].lower()
        for marker in (
            b"auto-generated",
            b"@generated",
            b"do not edit",
            b"automatically generated",
        )
    ):
        raise ValueError("generated header")
    return ast.parse(src)


def symbols(module):
    for node in module.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            yield node.name, node
        elif isinstance(node, ast.ClassDef):
            for name, method in symbols(node):
                yield node.name + "." + name, method


def branch_count(node):
    return sum(isinstance(n, (ast.If, ast.IfExp, ast.Match)) for n in ast.walk(node))


def imports(module):
    for node in ast.walk(module):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            for alias in node.names:
                if node.module:
                    yield node.module
                    yield node.module + "." + alias.name


def evidence(before, after):
    old, new = dict(symbols(before)), dict(symbols(after))
    names, signals, shapes, keys = [], [], set(), set()
    for name in sorted(old.keys() | new.keys()):
        fn = new.get(name)
        if name in old and fn and ast.dump(old[name]) == ast.dump(fn):
            continue
        names.append(name)
        if not fn:
            continue
        if name in old and branch_count(fn) > branch_count(old[name]):
            signals.append(f"{name}: more conditional branches")
        body = fn.body[1:] if ast.get_docstring(fn) is not None else fn.body
        if (
            len(body) == 1
            and isinstance(body[0], ast.Return)
            and isinstance(body[0].value, ast.Call)
        ):
            call = body[0].value
            if all(isinstance(a, ast.Name) for a in call.args) and not call.keywords:
                signals.append(f"{name}: single call to {ast.unparse(call.func)}")
        shape = tuple(type(n).__name__ for n in ast.walk(fn))
        if len(shape) >= 12:
            shapes.add(shape)
        for call in ast.walk(fn):
            if not isinstance(call, ast.Call) or not call.args:
                continue
            if isinstance(call.func, ast.Attribute) and call.func.attr in (
                "get",
                "getenv",
            ):
                key = call.args[0]
                if isinstance(key, ast.Constant) and isinstance(key.value, str):
                    keys.add(key.value)
    return (
        {"symbols": names or ["<module>"], "signals": signals},
        shapes,
        keys,
        set(imports(after)),
    )


def selection_reasons(events):
    """Distinguish related edits from coincidental work in large files."""
    reasons = set()
    names = [Counter(), Counter()]
    for event in events:
        for field in ("imports", "same_shape", "shared_lookup_keys"):
            if event[field]:
                reasons.add(field)
        # Edits follow the stable pair order, even across a rename.
        for counts, edit in zip(names, event["edits"].values()):
            counts.update(name for name in edit["symbols"] if name != "<module>")
            if edit["signals"]:
                reasons.add("branch or forwarding signal")
    if all(any(n > 1 for n in counts.values()) for counts in names):
        reasons.add("recurring symbols")
    return sorted(reasons)


def discover(repo, base, tip, *, commits=100, files=500, width=20, size=256000):
    if min(commits, files, width, size) < 1:
        raise ValueError("budgets must be positive")
    report = dict(
        leads=[],
        pairs_without_signals=0,
        test_pairs_excluded=0,
        skipped=[],
        gaps=[],
        renames=[],
        commits_seen=0,
        files_seen=0,
        limits=dict(commits=commits, files=files, width=width, bytes_per_blob=size),
    )
    gaps = report["gaps"]
    try:
        if git(repo, "rev-parse", "--is-shallow-repository").strip() == b"true":
            gaps.append("shallow history")
        start, end = [
            git(repo, "rev-parse", "--verify", "--end-of-options", ref + "^{commit}")
            .decode()
            .strip()
            for ref in (base, tip)
        ]
        report.update(base=start, tip=end)
        history = (
            git(
                repo,
                "rev-list",
                "--topo-order",
                "--no-merges",
                f"--max-count={commits+1}",
                start + ".." + end,
            )
            .decode()
            .splitlines()
        )
    except (OSError, subprocess.SubprocessError):
        gaps.append("repository, revision or history unavailable")
        return report
    if len(history) > commits:
        gaps.append("commit budget exhausted")
    pairs = defaultdict(list)
    aliases = {}
    for sha in history[:commits]:
        report["commits_seen"] += 1
        try:
            rows = list(changes(repo, sha))
        except subprocess.SubprocessError:
            gaps.append(f"{sha}: diff unavailable")
            continue
        edits = {}
        for old, path, before, after, regular in rows:
            identity = aliases.get(path, path)
            if old != path:
                aliases[old] = identity
                aliases[path] = path + "@" + sha[:12]
                report["renames"].append([sha, old, path])
            if not regular or not path.endswith(".py"):
                if len(rows) <= width:
                    report["skipped"].append(
                        [sha, path, "addition, deletion or non-regular file"]
                    )
                if not int(after, 16):
                    aliases[old] = old + "@" + sha[:12]
                continue
            if len(rows) > width:
                continue
            if report["files_seen"] >= files:
                gaps.append("file budget exhausted")
                break
            report["files_seen"] += 1
            try:
                if "generated" in Path(path).parts or path.endswith("_pb2.py"):
                    raise ValueError("generated path")
                a, b = tree(repo, before, size), tree(repo, after, size)
                if ast.dump(a) == ast.dump(b):
                    raise ValueError("unchanged syntax")
                edits[identity] = Edit(path, *evidence(a, b))
            except (
                SyntaxError,
                RecursionError,
                subprocess.SubprocessError,
                ValueError,
            ) as exc:
                reason = str(exc) if type(exc) is ValueError else type(exc).__name__
                report["skipped"].append([sha, path, reason])
        if len(rows) > width:
            report["skipped"].append([sha, len(rows), "broad Python change"])
            continue
        if "file budget exhausted" in gaps:
            break  # never count part of a commit
        tests = sorted(
            path for _, path, _, after, _ in rows if is_test(path) and int(after, 16)
        )
        for left, right in itertools.combinations(sorted(edits), 2):
            a, b = edits[left], edits[right]
            arrows = []
            for source, target in ((a, b), (b, a)):
                module = target.path[:-3].replace("/", ".")
                if module in source.imports:
                    arrows.append([source.path, target.path])
            pairs[left, right].append(
                {
                    "commit": sha,
                    "edits": {a.path: a.details, b.path: b.details},
                    "imports": arrows,
                    "same_shape": bool(a.shapes & b.shapes),
                    "shared_lookup_keys": sorted(a.keys & b.keys),
                    "tests": tests,
                }
            )
    for paths, events in sorted(pairs.items()):
        if len(events) >= 2:
            reasons = selection_reasons(events)
            if not reasons:
                report["pairs_without_signals"] += 1
            elif any(is_test(path) for event in events for path in event["edits"]):
                report["test_pairs_excluded"] += 1
            else:
                report["leads"].append(
                    {"paths": paths, "evidence": reasons, "events": events}
                )
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", type=Path)
    parser.add_argument("base")
    parser.add_argument("tip")
    for option, default in (
        ("commits", 100),
        ("files", 500),
        ("width", 20),
        ("size", 256000),
    ):
        parser.add_argument("--" + option, type=int, default=default)
    print(json.dumps(discover(**vars(parser.parse_args())), indent=2))
