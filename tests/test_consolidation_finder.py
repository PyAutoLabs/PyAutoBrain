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
        "repos:\n  PyAutoBrain: {category: organ}\n  PyAutoFit: {category: library}\n"
    )
    return tmp_path


def record(root, name, outcome, target="PyAutoFit", month="2026/12", request=""):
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


def test_our_own_tooling_is_left_out(root):
    record(root, "a", RICH, target="pyautobrain")
    assert finder.find(root, "2026-12")["counts"] == {"about our own tooling": 1}


def test_one_subject_cannot_fill_the_batch(root):
    for number in range(3):
        record(root, f"fit{number}", RICH, target=("PyAutoFit", "autofit")[number % 2])
    other = record(root, "lens", "It failed.", target="PyAutoLens")
    found = picked(root)
    assert len(found) == 3 and other in found


def test_the_batch_is_bounded_and_older_or_read_work_is_skipped(root):
    first = record(root, "a", RICH, target="one")
    second = record(root, "b", RICH, target="two")
    record(root, "old", RICH, month="2026/11")
    assert picked(root, limit=1) == [first]
    assert picked(root, limit=1, done={first: ""}) == [second]


def test_only_recent_lines_of_a_cortex_log_count(root):
    log = root / "PyAutoCortex/projects/lens.md"
    log.parent.mkdir(parents=True)
    log.write_text(f"## Log\n\n- 2026-12-02 — note — tidy\n- 2026-11-01 — note — {RICH}\n")
    assert picked(root) == []
    log.write_text(f"## Log\n\n- 2026-12-02 — note — tidy\n  {RICH}\n")
    assert picked(root) == ["PyAutoCortex/projects/lens.md"]


def test_a_log_that_was_read_is_resumed_from_its_newest_entry(root):
    log = root / "PyAutoCortex/projects/lens.md"
    log.parent.mkdir(parents=True)
    log.write_text(f"- 2026-12-02 — note — {RICH}\n")
    (first,) = finder.find(root, "2026-12")["records"]
    assert first["read_to"] == "2026-12-02"
    done = {first["record"]: first["read_to"]}
    assert picked(root, done=done) == []
    log.write_text(f"- 2026-12-09 — note — It failed.\n- 2026-12-02 — note — {RICH}\n")
    (again,) = finder.find(root, "2026-12", done=done)["records"]
    assert (again["signs"], again["read_to"]) == (["failure"], "2026-12-09")


@pytest.mark.parametrize("order", [(0, 1, 2), (2, 1, 0)])
def test_the_latest_date_wins_in_any_order(root, tmp_path, order):
    log = root / "PyAutoCortex/projects/lens.md"
    log.parent.mkdir(parents=True)
    log.write_text(f"- 2026-12-09 — note — {RICH}\n- 2026-12-02 — note — {RICH}\n")
    name = "PyAutoCortex/projects/lens.md"
    files = []
    for number, extra in enumerate([{"read_to": "2026-12-02"}, {"read_to": "2026-12-09"}, {}]):
        files.append(tmp_path / f"{number}.json")
        files[-1].write_text(json.dumps({"records": [{"record": name, **extra}]}))
    done = subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(root), "--since", "2026-12",
         "--done", *(str(files[n]) for n in order)],
        capture_output=True, text=True, check=True,
    )
    assert json.loads(done.stdout)["records"] == []


def test_the_guidance_file_is_not_a_log(root):
    guide = root / "PyAutoCortex/projects/AGENTS.md"
    guide.parent.mkdir(parents=True)
    guide.write_text(f"- 2026-12-02 — note — {RICH}\n")
    assert picked(root) == []


@pytest.mark.parametrize("target", ["@PyAutoBrain", "`PyAutoBrain`"])
def test_the_target_may_be_marked_up(root, target):
    record(root, "a", RICH, target=target)
    assert finder.find(root, "2026-12")["counts"] == {"about our own tooling": 1}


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
    earlier.write_text(json.dumps({"records": [{"record": first}]}))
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
