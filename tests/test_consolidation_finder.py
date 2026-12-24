"""Find records that may hold a lesson, in a small made-up workspace."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

BRAIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BRAIN / "agents" / "physiology"))
import _consolidation_finder as finder

sys.path.pop(0)

SCRIPT = BRAIN / "agents/physiology/_consolidation_finder.py"
RICH = "It failed because the step was 3e-4, worse than before. Holds only above 128."
PLAIN = "Renamed a function."


@pytest.fixture
def root(tmp_path):
    (tmp_path / "PyAutoMind").mkdir()
    (tmp_path / "PyAutoMind/repos.yaml").write_text(
        "repos:\n  PyAutoBrain: {category: organ}\n  PyAutoHeart: {category: organ}\n"
        "  PyExample: {category: library}\n  example_inference: {category: project}\n"
    )
    (tmp_path / "PyAutoCortex").mkdir()
    (tmp_path / "PyAutoCortex/projects.yaml").write_text(
        "survey: {remote: Example/lens_survey}\nbench: {remote: Example/example_inference}\n"
    )
    return tmp_path


def record(root, name, outcome, target="PyExample", month="2026/12", request=""):
    path = root / f"PyAutoMind/complete/{month}/{name}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"{outcome}\n\n## Original prompt\n\nTarget: {target}\n\n{request}\n")
    return path.relative_to(root).as_posix()


def picked(root, **options):
    return [r["record"] for r in finder.find(root, "2026-12", **options)["records"]]


def test_records_with_more_signs_come_first(root):
    low = record(root, "a", "It failed.")
    high = record(root, "b", RICH)
    assert picked(root) == [high, low]


def test_a_routine_record_is_not_listed(root):
    record(root, "a", PLAIN)
    found = finder.find(root, "2026-12")
    assert found["records"] == []
    assert found["counts"] == {"considered": 1}


def test_wording_in_the_request_does_not_count(root):
    record(root, "a", PLAIN, request=RICH)
    assert picked(root) == []


def test_length_does_not_beat_variety(root):
    record(root, "long", "It failed. " * 50)
    varied = record(root, "varied", "It failed because of rounding.")
    assert picked(root)[0] == varied


def test_our_own_tooling_counts_but_shares_one_limit(root):
    targets = ("pyautobrain", "@PyAutoBrain", "`PyAutoHeart`", "PyAutoHeart")
    for number, target in enumerate(targets):
        record(root, f"organ{number}", RICH, target=target)
    library = record(root, "z", "It failed.")
    found = finder.find(root, "2026-12")
    assert found["counts"] == {"considered": 5}
    assert [r["subject"] for r in found["records"]] == ["our own tooling"] * 2 + ["example"]
    assert found["records"][-1]["record"] == library


def test_one_subject_cannot_fill_the_batch(root):
    for number in range(3):
        record(root, f"fit{number}", RICH, target=("PyExample", "example")[number % 2])
    other = record(root, "lens", "It failed.", target="PyOther")
    found = picked(root)
    assert len(found) == 3 and other in found


def test_the_batch_is_bounded_and_older_or_read_work_is_skipped(root):
    first = record(root, "a", RICH, target="one")
    second = record(root, "b", RICH, target="two")
    record(root, "old", RICH, month="2026/11")
    assert picked(root, limit=1) == [first]
    assert picked(root, limit=1, done={first}) == [second]


def test_science_ledgers_are_never_listed(root):
    log = root / "PyAutoCortex/projects/lens.md"
    log.parent.mkdir(parents=True)
    log.write_text(f"- 2026-12-02 — note — {RICH}\n")
    assert finder.find(root, "2026-12") == {"since": "2026-12", "counts": {}, "records": []}


def test_a_mind_record_about_a_science_project_is_left_out(root):
    record(root, "a", RICH, target="lens_survey")
    record(root, "b", f"{RICH} See Example/lens_survey#3.", target="unlisted")
    found = finder.find(root, "2026-12")
    assert (found["counts"], found["records"]) == ({"about a science project": 2}, [])


def test_a_benchmark_or_a_library_fix_from_science_is_listed(root):
    benchmark = record(root, "a", RICH, target="example_inference")
    fix = record(root, "b", f"{RICH} Example/lens_survey#3, PyExample#4.", target="unlisted")
    assert sorted(picked(root)) == [benchmark, fix]


def test_a_broken_registry_is_reported(root):
    (root / "PyAutoMind/repos.yaml").write_text("repos: [")
    done = subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(root), "--since", "2026-12"],
        capture_output=True, text=True,
    )
    assert done.returncode == 2 and "Traceback" not in done.stderr


def test_the_command_skips_an_earlier_batch(root, tmp_path):
    first = record(root, "a", RICH, target="one")
    second = record(root, "b", RICH, target="two")
    command = [sys.executable, str(SCRIPT), "--root", str(root), "--since", "2026-12"]
    earlier = tmp_path / "earlier.json"
    earlier.write_text(json.dumps({"records": [
        {"record": first},
        # An entry from the earlier, broader scope.
        {"record": "PyAutoCortex/projects/lens.md", "read_to": "2026-12-03"},
    ]}))
    done = subprocess.run(
        [*command, "--done", str(earlier)], capture_output=True, text=True, check=True
    )
    assert [r["record"] for r in json.loads(done.stdout)["records"]] == [second]


@pytest.mark.parametrize("since", ["december", "2026-13", "2026"])
def test_a_bad_month_is_refused(root, since):
    done = subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(root), "--since", since],
        capture_output=True, text=True,
    )
    assert done.returncode == 2 and "YYYY-MM" in done.stderr
