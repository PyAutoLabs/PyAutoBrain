"""Replay judgements over small offline histories. No library imports."""

import copy
import json
import subprocess
import sys
from pathlib import Path

import pytest

PHYSIOLOGY = Path(__file__).resolve().parents[1] / "agents" / "physiology"
sys.path.insert(0, str(PHYSIOLOGY))
from _remodelling_discovery import discover, is_test
from _remodelling_judgement import MAX_PROPOSALS, judge

sys.path.pop(0)

KERNEL = ["kernel_jax.py", "kernel_numba.py"]
CONVERT = ["chain_a.py", "chain_b.py"]
WRAPPER = ["api.py", "engine.py"]


def git(repo, *args):
    return subprocess.check_output(["git", "-C", repo, *args], text=True).strip()


def commit(repo, files):
    for path, code in files.items():
        file = repo / path
        file.parent.mkdir(exist_ok=True, parents=True)
        file.write_text(code)
    git(repo, "add", ".")
    identity = ("-c", "user.name=Replay", "-c", "user.email=test@example.org")
    git(repo, *identity, "commit", "-qm", "edit")
    return git(repo, "rev-parse", "HEAD")


def kernels(n):
    branches = "".join(f"    if x > {i}:\n        x -= {n}\n" for i in range(9))
    return {
        "kernel_jax.py": f"def solve(x, xp):\n{branches}    return xp.sum(x)\n",
        "kernel_numba.py": f"def solve(x):\n{branches}    return x\n",
    }


def converters(n):
    code = f"def convert(chain):\n    return chain.get('draws', {n})\n"
    return dict.fromkeys(CONVERT, code)


def wrapper(n):
    return {
        "api.py": f"from engine import run\ndef start(x, y={n}):\n    return run(x, y)\n",
        "engine.py": f"def run(x, y):\n    return x + y + {n}\n",
    }


@pytest.fixture(scope="module")
def replay(tmp_path_factory):
    repo = tmp_path_factory.mktemp("judgement")
    git(repo, "init", "-q")
    callers = (
        "def use(a, b):\n    a.convert(1)\n    solve(b)\n    return start(a)\n"
        "def idle():\n    return None\n"
        "def lazy(xs):\n    return map(convert, xs)\n"
    )
    base = commit(
        repo,
        {
            "main.py": callers,
            "tests/check.py": callers,
            **kernels(0),
            **converters(0),
            **wrapper(0),
        },
    )
    shas = {}
    for name, make in (("k", kernels), ("c", converters), ("w", wrapper)):
        shas[name] = [commit(repo, make(n)) for n in (1, 2)]
    report = discover(repo, base, shas["w"][-1])
    assert [lead["paths"] for lead in report["leads"]] == [
        tuple(WRAPPER),
        tuple(CONVERT),
        tuple(KERNEL),
    ]
    commit(repo, {"later.py": callers})  # after the reviewed tip
    # The command line hands over JSON, so judge what a reviewer would see.
    return repo, json.loads(json.dumps(report)), shas


def cost(sha, names, kind="correction"):
    return {"commit": sha, "kind": kind, "symbols": names, "note": "Same fix twice."}


def finding(paths, costs, calls, **changes):
    return {
        "paths": paths,
        "decision": "propose",
        "reason": "Both copies needed the same correction.",
        "smallest_change": "Share the conversion.",
        "prediction": "The next conversion fix edits one file.",
        "keep_current": "Two short functions are easy to read.",
        "behaviour": "unchanged",
        "confidence": "medium",
        "impact": "medium",
        "risk": "low",
        "costs": costs,
        "callers": [{"path": "main.py", "symbol": "use", "calls": calls}],
        "differences": [],
        "checks": ["Compare both outputs with the baseline."],
        "investigate": [],
        **changes,
    }


@pytest.fixture
def convert(replay):
    shas = replay[2]["c"]
    return finding(CONVERT, [cost(s, ["convert"] * 2) for s in shas], "convert")


def run(replay, *findings):
    repo, report, _ = replay
    return judge(repo, report, {"reviewer": "Reviewer", "findings": list(findings)})


def test_complex_kernel_and_wrapper_stay_while_cheaper_change_ranks_first(
    replay, convert
):
    _, _, shas = replay
    kernel = finding(
        KERNEL,
        [cost(s, ["solve"] * 2) for s in shas["k"]],
        "solve",
        decision="preserve",
        reason="Each backend needs its own control flow.",
        differences=["JAX traces the branches. Numba compiles them."],
    )
    wrapped = finding(
        WRAPPER, [], "start", decision="preserve", reason="It owns a public default."
    )
    result = run(replay, kernel, wrapped, convert)
    first, *others = result["findings"]
    assert (first["paths"], first["rank"]) == (CONVERT, 1)
    assert first["evidence"]["costs"]["correction"] == replay[2]["c"]
    assert [(f["decision"], f["rank"]) for f in others] == [("preserve", None)] * 2
    assert result["proposals"] == 1 and result["unassessed"] == []


@pytest.mark.parametrize(
    "change,reason",
    [
        ({"costs": [], "callers": []}, "no demonstrated cost"),
        ({"callers": []}, "no caller stated"),
        ({"checks": []}, "no equivalence checks"),
        ({"behaviour": "changes"}, "investigate independently"),
        ({"behaviour": "unknown"}, "investigate independently"),
        ({"risk": "high"}, "scientific review"),
    ],
)
def test_incomplete_proposals_are_deferred(replay, convert, change, reason):
    result = run(replay, {**convert, **change})
    (held,) = result["findings"]
    assert result["proposals"] == 0
    assert (held["decision"], held["rank"]) == ("defer", None)
    assert any(reason in why for why in held["held"])
    assert len(held["held"]) == (2 if "costs" in change else 1)
    assert held["judgement"]["decision"] == "propose"


@pytest.mark.parametrize(
    "caller",
    [
        {"path": "gone.py", "symbol": "use", "calls": "convert"},
        {"path": "main.py", "symbol": "idle", "calls": "convert"},
        {"path": "main.py", "symbol": "use", "calls": "solve"},
        {"path": "tests/check.py", "symbol": "use", "calls": "convert"},
        {"path": "later.py", "symbol": "use", "calls": "convert"},
    ],
)
def test_one_unverified_caller_holds_a_proposal(replay, convert, caller):
    convert["callers"].append(caller)
    (held,) = run(replay, convert)["findings"]
    assert held["held"] == ["a stated caller could not be verified"]
    assert held["evidence"]["callers"]["unverified"] == [caller]


def test_incomplete_history_holds_a_proposal(replay, convert):
    repo, report, shas = replay
    partial = {**report, "gaps": ["shallow history"]}
    result = run((repo, partial, shas), convert)
    assert result["proposals"] == 0
    assert result["findings"][0]["held"] == ["discovery evidence is incomplete"]


def test_ties_share_a_rank_and_order_does_not_matter(replay, convert):
    shas = replay[2]
    twin = finding(KERNEL, [cost(s, ["solve"] * 2) for s in shas["k"]], "solve")
    third = finding(
        WRAPPER, [cost(s, ["start", "run"], "coordination") for s in shas["w"]], "start"
    )
    result = run(replay, third, twin, convert)
    assert [f["rank"] for f in result["findings"]] == [1, 1, 3]
    assert result == run(replay, convert, third, twin)


def test_cost_outranks_opinion(replay, convert):
    favoured = finding(
        KERNEL,
        [cost(replay[2]["k"][0], ["solve"] * 2)],
        "solve",
        confidence="high",
        impact="high",
    )
    result = run(replay, favoured, convert)
    assert [f["paths"] for f in result["findings"]] == [CONVERT, KERNEL]


@pytest.mark.parametrize(
    "better,worse",
    [
        ({"confidence": "high"}, {"impact": "high"}),
        ({"impact": "high"}, {"risk": "low"}),
        ({"risk": "low"}, {}),
    ],
)
def test_opinion_breaks_equal_cost_in_the_documented_order(
    replay, convert, better, worse
):
    level = {"confidence": "low", "impact": "low", "risk": "medium"}
    twin = finding(
        KERNEL,
        [cost(s, ["solve"] * 2) for s in replay[2]["k"]],
        "solve",
        **{**level, **worse},
    )
    result = run(replay, twin, {**convert, **level, **better})
    assert [(f["paths"], f["rank"]) for f in result["findings"]] == [
        (CONVERT, 1),
        (KERNEL, 2),
    ]


def test_coordination_breaks_equal_corrections(replay, convert):
    first, second = replay[2]["k"]
    twin = finding(
        KERNEL,
        [cost(first, ["solve"] * 2), cost(second, ["solve"] * 2, "coordination")],
        "solve",
        confidence="low",
    )
    convert["costs"].pop()
    result = run(replay, convert, twin)
    assert [f["paths"] for f in result["findings"]] == [KERNEL, CONVERT]


def test_a_tie_across_the_limit_is_deferred_together(replay, convert, monkeypatch):
    assert MAX_PROPOSALS == 5
    monkeypatch.setattr("_remodelling_judgement.MAX_PROPOSALS", 2)
    weaker = {"impact": "low"}
    kernel = finding(
        KERNEL, [cost(s, ["solve"] * 2) for s in replay[2]["k"]], "solve", **weaker
    )
    wrapped = finding(
        WRAPPER, [cost(s, ["start", "run"]) for s in replay[2]["w"]], "start", **weaker
    )
    result = run(replay, convert, kernel, wrapped)
    assert [(f["decision"], f["rank"]) for f in result["findings"]] == [
        ("propose", 1),
        ("defer", None),
        ("defer", None),
    ]


def test_passing_a_function_on_counts_as_calling_it(replay, convert):
    convert["callers"] = [{"path": "main.py", "symbol": "lazy", "calls": "convert"}]
    assert run(replay, convert)["proposals"] == 1


def test_a_constructor_is_called_by_its_class_name(tmp_path):
    git(tmp_path, "init", "-q")

    def files(n):
        body = f"    def __init__(self, x):\n        self.x = x.get('scale', {n})\n"
        return {"a.py": f"class A:\n{body}", "b.py": f"class B:\n{body}"}

    use = {"main.py": "def use(x):\n    return A(x)\n"}
    base = commit(tmp_path, {**files(0), **use})
    shas = [commit(tmp_path, files(n)) for n in (1, 2)]
    report = discover(tmp_path, base, shas[-1])
    costs = [cost(s, ["A.__init__", "B.__init__"]) for s in shas]
    report["leads"][0]["paths"] = list(report["leads"][0]["paths"])
    result = run((tmp_path, report, None), finding(["a.py", "b.py"], costs, "A"))
    assert result["proposals"] == 1


def test_module_level_cost_is_recorded_but_cannot_support_a_proposal(tmp_path):
    git(tmp_path, "init", "-q")

    def files(n):
        return {"a.py": f"import b\nLIMIT = {n}\n", "b.py": f"LIMIT = {n}\n"}

    base = commit(tmp_path, {**files(0), "main.py": "def use():\n    return LIMIT\n"})
    shas = [commit(tmp_path, files(n)) for n in (1, 2)]
    report = discover(tmp_path, base, shas[-1])
    costs = [cost(s, ["<module>"] * 2) for s in shas]
    result = run((tmp_path, report, None), finding(["a.py", "b.py"], costs, "LIMIT"))
    (held,) = result["findings"]
    assert held["evidence"]["costs"]["correction"] == shas
    assert held["held"] == ["a stated caller could not be verified"]


@pytest.mark.parametrize(
    "change",
    [{"tip": "--output=written"}, {"tip": None}, {"leads": None}, {"gaps": None}],
)
def test_unusable_reports_are_refused(replay, convert, change):
    repo, report, shas = replay
    before = sorted(repo.iterdir())
    with pytest.raises(ValueError, match="report"):
        run((repo, {**report, **change}, shas), convert)
    assert sorted(repo.iterdir()) == before


def test_no_findings_is_a_result_and_lists_what_was_not_assessed(replay):
    result = run(replay)
    assert result["proposals"] == 0 and result["findings"] == []
    assert result["unassessed"] == [WRAPPER, CONVERT, KERNEL]


def test_claims_outside_the_evidence_are_refused(replay, convert):
    kernel_sha = replay[2]["k"][0]

    def bad(**changes):
        return {**copy.deepcopy(convert), **changes}

    cases = [
        (bad(paths=["a.py", "b.py"]), "not an unassessed lead"),
        (bad(costs=[cost(kernel_sha, ["convert"] * 2)]), "not a joint edit"),
        (bad(costs=[cost("", ["convert"] * 2)]), "not a joint edit"),
        (bad(costs=[convert["costs"][0]] * 2), "cited twice"),
        (bad(costs=[cost(replay[2]["c"][0], ["convert", "x"])]), "not both edited"),
        (bad(costs=[cost(replay[2]["c"][0][:6], ["convert"] * 2)]), "not a joint edit"),
        (bad(costs=[{**convert["costs"][0], "note": ""}]), "no note"),
        (bad(keep_current=" "), "keep_current is empty"),
        (bad(prediction=""), "prediction is empty"),
        (bad(checks=[" "]), "checks has a blank entry"),
        (bad(paths=None), "two file paths"),
        (bad(paths=[["a"], "b"]), "two file paths"),
        (bad(impact="huge"), "impact must be"),
        ({k: v for k, v in convert.items() if k != "differences"}, "differences"),
    ]
    for wrong, message in cases:
        with pytest.raises(ValueError, match=message):
            run(replay, wrong)
    with pytest.raises(ValueError, match="not an unassessed lead"):
        run(replay, convert, convert)


def test_command_line_leaves_the_repository_unchanged(replay, convert, tmp_path):
    repo, report, _ = replay
    before = {p: p.read_bytes() for p in repo.rglob("*") if p.is_file()}
    (tmp_path / "report.json").write_text(json.dumps(report))
    form = tmp_path / "assessment.json"

    def call():
        script = PHYSIOLOGY / "_remodelling_judgement.py"
        return subprocess.run(
            [sys.executable, script, repo, tmp_path / "report.json", form],
            capture_output=True,
            text=True,
        )

    form.write_text(json.dumps({"reviewer": "Reviewer", "findings": [convert]}))
    done = call()
    assert done.returncode == 0 and json.loads(done.stdout)["proposals"] == 1
    form.write_text(json.dumps({"reviewer": "", "findings": []}))
    refused = call()
    assert refused.returncode == 2 and "needs a reviewer" in refused.stderr
    assert "Traceback" not in refused.stderr and refused.stdout == ""
    form.unlink()
    missing = call()
    assert missing.returncode == 2 and "Traceback" not in missing.stderr
    assert before == {p: p.read_bytes() for p in repo.rglob("*") if p.is_file()}


def test_test_files_support_a_lead_without_becoming_one(tmp_path):
    git(tmp_path, "init", "-q")

    def files(n):
        return {
            **converters(n),
            "test_pkg/test_chain.py": f"def test_convert():\n    assert {n}\n",
        }

    base = commit(tmp_path, files(0))
    commit(tmp_path, files(1))
    added = {"test_pkg/test_new.py": "def test_new():\n    assert True\n"}
    report = discover(tmp_path, base, commit(tmp_path, {**files(2), **added}))
    (lead,) = report["leads"]
    assert lead["paths"] == tuple(CONVERT)
    assert lead["events"][0]["tests"] == [
        "test_pkg/test_chain.py",
        "test_pkg/test_new.py",
    ]
    assert report["test_pairs_excluded"] == 2
    costs = [cost(e["commit"], ["convert"] * 2) for e in lead["events"]]
    lead["paths"] = list(lead["paths"])
    keep = finding(CONVERT, costs, "convert", decision="preserve")
    (kept,) = run((tmp_path, report, None), keep)["findings"]
    assert kept["evidence"]["tests"] == lead["events"][0]["tests"]


def test_a_file_moved_out_of_the_tests_is_still_excluded(tmp_path):
    git(tmp_path, "init", "-q")

    def files(n, other):
        code = converters(n)[CONVERT[0]]
        return {"a.py": code, other: code}

    base = commit(tmp_path, files(0, "tests/b.py"))
    commit(tmp_path, files(1, "tests/b.py"))
    git(tmp_path, "mv", "tests/b.py", "b.py")
    commit(tmp_path, {})
    report = discover(tmp_path, base, commit(tmp_path, files(2, "b.py")))
    assert not report["leads"] and report["test_pairs_excluded"] == 1


def test_only_directories_and_conftest_mark_tests():
    assert is_test("test_autofit/non_linear/helpers.py")
    assert is_test("tests/data.py") and is_test("conftest.py")
    assert not is_test("autofit/non_linear/test_mode.py")
    assert not is_test("autofit/latest/search.py")
