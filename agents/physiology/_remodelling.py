"""Offline, read-only review of the MeasurementSet conversion boundary."""

import argparse
import ast
import json
import subprocess
from pathlib import Path

UTIL = "autoarray/operators/transformer_util.py"
TRANSFORM = "autoarray/operators/transformer.py"
ARRAY = (
    UTIL,
    TRANSFORM,
    "autoarray/dataset/interferometer/simulator.py",
    "autoarray/inversion/inversion/interferometer/sparse.py",
)
GALAXY = (
    "autogalaxy/interferometer/fit_interferometer.py",
    "autogalaxy/operate/image.py",
)
HELPER = "uv_wavelengths_sky_frame_from"
KERNELS = ("visibilities_from", "image_direct_from", "transformed_mapping_matrix_from")
CHECKS = [
    "Keep imports, signatures, defaults, array types, shapes and dtypes unchanged.",
    "Test an off-axis point against independent MeasurementSet visibilities and the adjoint identity.",
    "Compare NumPy and JAX eager/JIT results to the baseline at dtype-specific tolerances agreed before editing.",
    "Compare autodiff to finite differences and baseline gradients on nonzero offsets.",
    "Benchmark compile time, synchronised warm runtime and peak memory at fixed shapes and hardware.",
]


def git(repo, *args):
    result = subprocess.run(
        ["git", "--no-optional-locks", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    return result.stdout.rstrip() if result.returncode == 0 else None


def read_tree(repo, revision, path):
    source = git(repo, "show", f"{revision}:{path}")
    if not source:
        return None
    try:
        return ast.parse(source)
    except SyntaxError:
        return None


def functions(tree, prefix=""):
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            yield from functions(node, prefix + node.name + ".")
        elif isinstance(node, ast.FunctionDef):
            yield prefix + node.name, node


def calls(node):
    for call in ast.walk(node):
        if isinstance(call, ast.Call):
            yield ast.unparse(call.func), call.lineno


def conversion(fn):
    """Only compare the initial rebinding, before either kernel uses the data."""
    body = fn.body[1:] if ast.get_docstring(fn) is not None else fn.body
    if body and isinstance(body[0], ast.Assign):
        return ast.dump(body[0])


def paired_change(repo, commits, current):
    """Require a real edit to both conversions, excluding initial creation."""
    for sha in commits:
        tree = read_tree(repo, sha, UTIL)
        parent = read_tree(repo, sha + "^", UTIL)
        if tree is None or parent is None:
            continue
        before, after = dict(functions(parent)), dict(functions(tree))
        if all(
            name in before
            and name in after
            and conversion(before[name]) not in (None, current)
            and conversion(after[name]) == current
            for name in KERNELS[:2]
        ):
            return sha


def review(array, galaxy, array_ref="origin/main", galaxy_ref="origin/main"):
    report = {
        "revisions": {},
        "gaps": [],
        "calls": [],
        "findings": [],
        "checks_proposed_only": CHECKS,
    }
    gaps = report["gaps"]
    trees = {}
    for label, repo, paths, ref in (
        ("PyAutoArray", array, ARRAY, array_ref),
        ("PyAutoGalaxy", galaxy, GALAXY, galaxy_ref),
    ):
        sha = git(repo, "rev-parse", "--verify", "--end-of-options", ref + "^{commit}")
        upstream = git(repo, "rev-parse", "--verify", "refs/remotes/origin/main")
        report["revisions"][label] = {"reviewed": sha, "local_origin_main": upstream}
        if not sha or sha != upstream:
            gaps.append(
                f"{label}: missing revision or different from local origin/main"
            )
        if not sha:
            continue
        for path in paths:
            tree = read_tree(repo, sha, path)
            if tree is None:
                gaps.append(f"{path}: unavailable or unparseable")
                continue
            trees[path] = tree
            for name, fn in functions(tree):
                for callee, line in calls(fn):
                    if callee.split(".")[-1] in (
                        *KERNELS,
                        HELPER,
                        "image_from",
                        "_forward_native",
                    ):
                        report["calls"].append(f"{path}:{line} {name} -> {callee}")

    sha = report["revisions"]["PyAutoArray"]["reviewed"]
    for path in (*ARRAY[2:], *GALAXY):
        if not any(
            line.startswith(path + ":") and line.endswith(".visibilities_from")
            for line in report["calls"]
        ):
            gaps.append(f"{path}: forward caller not verified")
    if not sha or UTIL not in trees:
        return report
    history = git(
        array, "log", "-20", "--no-merges", "--format=%H", sha, "--", UTIL, TRANSFORM
    )
    commits = history.splitlines() if history else []
    report["co_edits"] = []
    if (
        len(commits) < 2
        or git(array, "rev-parse", "--is-shallow-repository") != "false"
    ):
        gaps.append("Limited history: cannot establish repeated maintenance")
    for commit in commits:
        paths = git(
            array,
            "diff-tree",
            "--no-commit-id",
            "--name-only",
            "-r",
            commit,
            "--",
            UTIL,
            TRANSFORM,
        )
        if paths and set(paths.splitlines()) == {UTIL, TRANSFORM}:
            report["co_edits"].append(commit)

    report["historical_conversion"] = "unavailable in bounded history"
    for commit in commits:
        if commit.startswith("77a4cadd"):
            old = read_tree(array, commit + "^", UTIL)
            new = read_tree(array, commit, UTIL)
            if (
                old
                and new
                and HELPER not in dict(functions(old))
                and HELPER in dict(functions(new))
            ):
                report["historical_conversion"] = f"{commit} introduced {HELPER}"
    kernels = dict(functions(trees[UTIL]))
    shared = [
        name
        for name in KERNELS
        if name in kernels and any(c == HELPER for c, _ in calls(kernels[name]))
    ]
    report["helper_users"] = shared
    if any(name not in kernels for name in KERNELS[:2]):
        gaps.append("Missing forward or adjoint kernel")
        return report
    if set(KERNELS[:2]) <= set(shared) and HELPER in kernels:
        report["decision"] = (
            "Preserve shared conversion. Forward and adjoint have distinct phase semantics."
        )
        return report

    # A narrow positive witness. Never infer equivalence from co-edits or names alone.
    expected = ast.dump(
        ast.parse(
            "uv_wavelengths = xp.stack([uv_wavelengths[:, 0], -uv_wavelengths[:, 1]], axis=1)"
        ).body[0]
    )
    pair = [kernels[name] for name in KERNELS[:2]]
    if not all(
        conversion(fn) == expected
        and (ast.get_docstring(fn) or "").splitlines()[:1]
        == ["Input frame: MeasurementSet."]
        and {"uv_wavelengths", "xp"} <= {a.arg for a in fn.args.args}
        and not fn.decorator_list
        for fn in pair
    ):
        report["decision"] = (
            "Preserve: equivalent conversion and input conventions not established."
        )
        return report
    if HELPER in kernels:
        gaps.append(
            "Existing helper needs manual comparison before proposing consolidation"
        )
    evidence = paired_change(array, commits, expected)
    callers = [
        line
        for line in report["calls"]
        if line.startswith(TRANSFORM + ":")
        and line.endswith(tuple(" -> transformer_util." + name for name in KERNELS[:2]))
    ]
    if not all(
        any(line.endswith("." + name) for line in callers) for name in KERNELS[:2]
    ):
        gaps.append("Missing transformer callers")
    if not evidence:
        gaps.append(
            "No paired conversion correction established in the bounded history"
        )
    if gaps:
        return report
    report["findings"].append(
        {
            "rank": 1,
            "symbols": [f"{UTIL}:{fn.lineno} {fn.name}" for fn in pair],
            "callers": callers,
            "cost": f"{evidence} edited both copies of the same UV conversion",
            "benefit": "Maintain the sign convention once.",
            "risk": "High: an axis flip can yield plausible but mirrored images.",
            "change": "Share only the initial (u, -v) calculation inside transformer_util.",
            "preserve": "Keep separate if callers supply different frames. Leave phase signs and backend paths intact.",
            "handoff": "Independent scientific reviewer must confirm input frames and tolerances. Seek human approval before Growth.",
        }
    )
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("array", type=Path)
    parser.add_argument("galaxy", type=Path)
    parser.add_argument("--array-ref", default="origin/main")
    parser.add_argument("--galaxy-ref", default="origin/main")
    print(json.dumps(review(**vars(parser.parse_args())), indent=2))
