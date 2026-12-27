"""The Lane backfill (PyAutoBrain#608, M1.3 slice 2): `bin/lane_backfill.py`
and the intake inference words it shares.

Witness (b): the proposal covers every planner-pool draft that lacks a valid
`Lane:`, and applying it to a copy leaves none without one.
"""

from __future__ import annotations

import importlib.util
import shutil
import sys
from pathlib import Path

import pytest

BRAIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BRAIN / "agents" / "faculties" / "sizing"))
sys.path.insert(0, str(BRAIN / "agents" / "conductors" / "intake"))
import _intake  # noqa: E402
from _sizing import declared_header  # noqa: E402

_spec = importlib.util.spec_from_file_location("lane_backfill", BRAIN / "bin" / "lane_backfill.py")
lb = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(lb)


# --- intake learns the missing words ---------------------------------------------

@pytest.mark.parametrize("text,lane", [
    ("Re-run the timing leg on the A100 for @PyAutoBrain.", "ral"),
    ("Profile it on two A100s.", "ral"),
    ("Submit the sweep to the HPC queue.", "ral"),
    ("Submit it with SLURM.", "ral"),
    ("Outputs live under /mnt/ral/jnightin/out.", "ral"),
    ("Run the benchmark on the GPU.", "gpu"),
    ("This needs a GPU.", "gpu"),
    ("# Wrong likelihoods on an A100\n\nBody.", "ral"),
    ("Body.\nWitness: the cell completes on the RAL A100\n", "ral"),
    ("Request one with --gres=gpu:1.", "ral"),
    ("Read the cutouts from /mnt/d/archive.", "wsl-data"),
    ("Fit the Euclid private data release.", "local-dev"),
    ("Needs the private datasets on the laptop.", "local-dev"),
    # A negation ends at a dash:
    ("This needs the A100 — not the laptop.", "ral"),
    ("This needs a GPU - not a CPU node.", "gpu"),
    ("Not the laptop -- run it on RAL.", "ral"),
    # Housekeeping on RAL needs RAL as much as a run does:
    ("Clean up the stale worktrees and clones on RAL.", "ral"),
    ("Delete the p2/p3 mirrors from the RAL.", "ral"),
    ("**RAL leftover cleanup.** The clones are still present.", "ral"),
    ("rsync the outputs from RAL.", "ral"),
    # ...an aside after a negation does not swallow the next clause:
    ("Not the laptop - it is slow - re-run this on RAL.", "ral"),
])
def test_intake_infers_the_new_lane_words(text, lane):
    assert _intake.infer_lane(text) == lane
    assert f"\nLane: {lane}" in _intake.analyse(text + " @PyAutoBrain", "test")["header"]


@pytest.mark.parametrize("text", [
    "Tidy a docstring.",
    "The PyAutoGPU venv path is documented.",     # no word boundary: not the GPU
    "A general refactor of the parser.",          # `RAL` must be its own word
    "Point the gpu flag at the right default.",  # lower-case code identifier
    # Mentions, not requirements (the review's false positives, 2026-11-12):
    "It is not a CPU-vs-GPU limitation — the wheels were dropped.",
    "Today's production GPU runs, which fit the plain dataset, are unaffected.",
    "Compare the GPU and CPU timings.",
    "The chunked vmap for inversion-heavy A100 likelihoods was removed with NSS.",
    "Either scrape output, or doing large reruns on the HPC, if elegant.",
    "We do not run this on RAL.",
    "Do not re-run this on RAL - it is CPU work.",
    "The clones were deleted from RAL in September.",
    "Do not clean up the worktrees on RAL.",
    "Remove the dead branch in the parser; the RAL notes stay.",
    # Documentation about RAL, not work on it:
    "Delete the section on RAL in AGENTS.md.",
    "Remove the hard dependence on RAL from the docs.",
    "Wire `hpc/sync publish` (on RAL by default) into the card.",
    # The dash opens an aside inside the negated clause:
    "Do not - under any circumstances - re-run this on RAL.",
    "Never — whatever the queue says — run this on RAL.",
])
def test_intake_stays_narrow(text):
    assert _intake.infer_lane(text) == "any"


def test_ral_outranks_gpu_and_evidence_is_the_matching_words():
    lane, snippet, why = _intake.infer_lane_reason(
        "Benchmark on the GPU. The full sweep runs on the RAL A100 nodes.")
    assert lane == "ral" and "RAL" in snippet and why.startswith("requirement:")


# --- the backfill ------------------------------------------------------------------

def _prompt(lane_line: str, body: str, unattended="ready") -> str:
    return (f"# T\n\nType: feature\nTarget: PyAutoBrain\nRepos:\n- PyAutoBrain\n"
            f"Autonomy: safe\nConsequence: glance\nWitness: w\nReview-minutes: 3\n"
            f"Unattended: {unattended}\n{lane_line}\n\n{body}\n")


def _mind(tmp_path) -> Path:
    mind = tmp_path / "mind"
    d = mind / "draft" / "feature" / "pyautobrain"
    d.mkdir(parents=True)
    files = {
        "ral.md": _prompt("", "Time it on the A100 via sbatch."),
        "gpu.md": _prompt("", "Run the throughput leg on the GPU."),
        "mention.md": _prompt("", "GPU runs are unaffected."),
        "wsl.md": _prompt("", "Data under /mnt/c/Users/x/data."),
        "private.md": _prompt("", "Needs the private data on disk."),
        "plain.md": _prompt("", "Tidy a docstring."),
        "invalid.md": _prompt("Lane: any | local-dev", "Tidy."),
        "declared.md": _prompt("Lane: local-dev", "Mentions RAL but declares."),
        "not_ready.md": _prompt("", "On RAL.", unattended="needs-slicing"),
    }
    for name, text in files.items():
        (d / name).write_text(text)
    return mind


def _lane_less_pool(mind: Path) -> set[str]:
    return {d["path"] for d in lb.lane_less(mind)}


def test_witness_b_proposal_covers_the_pool_and_apply_leaves_none(tmp_path):
    mind = _mind(tmp_path)
    before = _lane_less_pool(mind)
    rows = lb.propose(mind)
    assert {r["path"] for r in rows} == before          # covers every one
    by = {Path(r["path"]).stem: r for r in rows}
    assert {k: by[k]["lane"] for k in by} == {
        "ral": "ral", "gpu": "gpu", "wsl": "wsl-data", "private": "local-dev",
        "plain": "any", "invalid": "any", "mention": "any"}
    assert "A100" in by["ral"]["evidence"] and by["plain"]["evidence"] == ""
    assert by["ral"]["why"] == "names 'sbatch'"
    assert by["plain"]["why"] == "no resource required"
    assert "not_ready" not in by and "declared" not in by   # outside the pool / declared

    # Applied to a COPY, through the human-skimmable table, edits honoured.
    copy = tmp_path / "copy"
    shutil.copytree(mind, copy)
    table = tmp_path / "proposals.md"
    text = lb.table(rows, scope="test")
    table.write_text(text.replace("| `draft/feature/pyautobrain/gpu.md` | `gpu` |",
                                  "| `draft/feature/pyautobrain/gpu.md` | `any` |"))
    assert lb.main(["--mind", str(copy), "--apply", "--from", str(table)]) == 0
    assert _lane_less_pool(copy) == set()               # none left without one
    gpu = (copy / "draft/feature/pyautobrain/gpu.md").read_text()
    assert declared_header(gpu)["lane"] == "any"        # the human's overrule won
    # Lane: lands after Unattended:, the invalid line is replaced, the rest kept.
    ral = (copy / "draft/feature/pyautobrain/ral.md").read_text()
    assert "Unattended: ready\nLane: ral\n" in ral
    inv = (copy / "draft/feature/pyautobrain/invalid.md").read_text()
    assert inv.count("Lane:") == 1 and "Lane: any\n" in inv
    # The original Mind is untouched: proposing never writes.
    assert _lane_less_pool(mind) == before


def test_apply_without_a_table_reproposes_and_all_widens_the_scope(tmp_path):
    mind = _mind(tmp_path)
    assert lb.main(["--mind", str(mind), "--apply"]) == 0
    assert _lane_less_pool(mind) == set()
    assert {Path(d["path"]).stem for d in lb.lane_less(mind, every=True)} == {"not_ready"}


def test_apply_refuses_a_bad_lane_and_a_declared_one(tmp_path):
    mind = _mind(tmp_path)
    written, refused = lb.apply(mind, [
        {"path": "draft/feature/pyautobrain/plain.md", "lane": "cloud"},
        {"path": "draft/feature/pyautobrain/declared.md", "lane": "any"},
        {"path": "draft/feature/pyautobrain/missing.md", "lane": "any"}])
    assert written == [] and len(refused) == 3


def test_proposal_mode_writes_only_the_table(tmp_path, capsys):
    mind = _mind(tmp_path)
    before = {f: f.read_text() for f in mind.rglob("*.md")}
    out = tmp_path / "scratch" / "proposals.md"
    assert lb.main(["--mind", str(mind), "--out", str(out)]) == 0
    assert {f: f.read_text() for f in mind.rglob("*.md")} == before
    text = out.read_text()
    assert "Counts: `any` 3" in text and text.count("| `draft/") == 7
    assert "| draft | lane | why | evidence |" in text
    assert "--from belongs" not in capsys.readouterr().err
    assert lb.main(["--mind", str(mind), "--from", str(out)]) == 2


def test_apply_rerun_with_nothing_left_is_a_clean_no_op(tmp_path, capsys):
    mind = _mind(tmp_path)
    table = tmp_path / "proposals.md"
    table.write_text(lb.table(lb.propose(mind), scope="test"))
    assert lb.main(["--mind", str(mind), "--apply", "--from", str(table)]) == 0
    capsys.readouterr()
    assert lb.main(["--mind", str(mind), "--apply", "--from", str(table)]) == 0
    assert "nothing to apply" in capsys.readouterr().out
    assert lb.main(["--mind", str(mind), "--apply"]) == 0
