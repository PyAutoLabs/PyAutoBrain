"""Homeostasis summaries reuse the shared review table and recorded evidence."""

from pathlib import Path

import pytest

from test_digest_counters import MAINT_BRIEF, DEV_BRIEF, GEN_REL, TPR
from test_orchestrator_dispatch import _brief, _digest
from test_physiology_allocate import _shift


def summary(text):
    assert text.count(_digest.HOME_DIGEST) == 1
    assert text.count(_digest.HOME_LINK) == 1
    assert not _digest.validate(text)
    return "\n".join(_digest._sections(text)[_digest.HOME_DIGEST])


def test_auto_uses_existing_review_numbers_and_only_homeostasis_costs(tmp_path):
    _, path, _ = _shift(tmp_path, ["science"], ["restore", "held"])
    source = path.read_text() + """
## Maintenance

### Skipped by the writer (2)

- key1 (monitoring): deferred — judge cap 3 reached; next run
- key2 (hygiene): existing prompt

### Passed over (1)
- task: over the judge cap (3)
"""
    growth = "https://github.com/o/lens/pull/42"
    picks = {"science": {"process": "growth", "tier": "judge", "review_minutes": 50},
             "restore": {"process": "homeostasis", "tier": "judge", "review_minutes": 6,
                         "title": "Restore routine checks"}}
    counters = {"picks": picks,
                "outcomes": {task: {"prs": [url], "merged": []}
                             for task, url in (("science", growth), ("restore", TPR))},
                "backlog_gates": {"named": {"held.md": "over review budget"}},
                "usage": {"g": {"kind": "worker", "task": "science", "total": 99999},
                          "h": {"kind": "worker", "task": "restore", "total": 2900},
                          "c": {"kind": "closeout", "task": "restore", "total": 100}},
                "merge_waits": {TPR: {"behind": [growth]}}}
    proofs = tmp_path / "proofs"
    proofs.mkdir()
    (proofs / "restore.md").write_text(
        "#### restore\n- claim: The example runs again.\n- before/after: skipped → passed\n"
        "- not checked: next scheduled run\n")
    reads = []
    text = _digest.build(_brief.parse(source)["brief"], tmp_path, counters, record=source,
                         issue="https://github.com/o/Mind/issues/1", health=lambda u: "HEALTHY",
                         body=lambda u: reads.append(u))
    block = summary(text)
    assert text.count(_digest.REVIEW_HEADING) == 1
    assert "2 selected · 1 attempted · 1 reported an outcome" in block
    assert "3,000 tokens" in block and "6 min" in block and "99,999" not in block
    assert "science" not in block and reads == [TPR]
    assert "limit on changes needing human review deferred 1 finding" in block
    assert "over review budget" in block and "after lens#42" in block
    assert "row 2" in block and "| 2 | Restore routine checks" in text
    assert "example runs again" in block and "skipped → passed" in block
    assert "Still to check: next scheduled run" in block and "Full Auto digest" in block
    assert "github.io/PyAutoBrain/homeostasis/)" in block and "[Shift issue]" in block
    assert _digest.validate(text.replace(_digest.HOME_DIGEST, "### Missing"))
    assert _digest.validate(text + "\n" + _digest.HOME_DIGEST + "\n")


def test_standalone_close_and_missing_proof_never_imply_recovery(tmp_path):
    task = Path(GEN_REL).stem
    counters = {"picks": {task: {"tier": "judge"}},
                "outcomes": {task: {"prs": [TPR], "merged": [TPR]}},
                "closeouts": {TPR: {"state": "merged"}},
                "usage": {"w": {"task": task, "kind": "worker", "pending": True}}}
    block = summary(_digest.build(_brief.parse(MAINT_BRIEF)["brief"], tmp_path, counters))
    assert "1 unattended" in block and "Recovery still needs" in block
    assert "No proof supplied" in block and "Usage incomplete" in block
    assert "Full Auto digest" not in block and "unavailable" in block


def test_verdict_explains_existing_growth_work(tmp_path):
    task = Path(GEN_REL).stem
    proof = tmp_path / "proofs"
    proof.mkdir()
    (proof / f"{task}.md").write_text(f"#### {task} — verdict: duplicate of Growth work\n")
    counters = {"picks": {task: {}}, "outcomes": {task: {"issues": [TPR.replace("pull", "issues")],
                "verdicts": [TPR.replace("pull", "issues")], "merged": []}}}
    block = summary(_digest.build(_brief.parse(MAINT_BRIEF)["brief"], tmp_path, counters))
    assert "without a PR" in block and "duplicate of Growth work" in block
    assert "Needs your attention" not in block


def test_legacy_and_growth_only_records(tmp_path):
    text = _digest.build(_brief.parse(DEV_BRIEF)["brief"], tmp_path, {})
    assert _digest.HOME_LINK not in text and _digest.HOME_DIGEST not in text
    assert not _digest.validate(text)


def test_tasks_for_a_chat_that_wait_are_counted():
    line = "- a (k): deferred — 3 judge task(s) for a chat filed this run; next run\n"
    said = _digest._deferral_summary(
        "## Maintenance\n### Skipped by the writer (2)\n" + line
        + "- b (k2): deferred — judge cap 3 reached; next run\n")
    assert "tasks for a chat deferred 1 finding." in said and "human review deferred 1" in said


@pytest.mark.parametrize("source", ["", "## Maintenance\n### Skipped by the writer (2)\n- one\n"])
def test_no_false_zero_from_missing_or_incomplete_writer(source):
    assert "unavailable" in _digest._deferral_summary(source)


def test_shadow_and_unattributed_work_do_not_count_as_maintenance(tmp_path):
    _, path, _ = _shift(tmp_path, ["growth"], ["unknown", "proposal"])
    counters = {"picks": {"unknown": {"title": "Unattributed change"},
                          "proposal": {"process": "homeostasis", "proposed": True}},
                "usage": {"w": {"task": "unknown", "kind": "worker", "total": 9456}}}
    block = summary(_digest.build(_brief.parse(path.read_text())["brief"], tmp_path, counters))
    assert "Unattributed change" not in block and "9,456" not in block
    assert "ownership" in block and "0 attempted" in block


def test_obsolete_work_and_delayed_verification(tmp_path):
    task = Path(GEN_REL).stem
    counters = {"picks": {task: {}}, "outcomes": {task: _digest.parse_done(
        "obsolete Already resolved by the existing Growth task")}}
    block = summary(_digest.build(_brief.parse(MAINT_BRIEF)["brief"], tmp_path, counters))
    assert "Obsolete" in block and "Already resolved" in block
    assert "Recovery still needs" not in block
    assert not _digest.validate("## Digest\n" + "\n".join(
        [*_digest.SECTIONS, _digest.SHADOW_COUNTERS]))


def test_growth_dependency_in_legacy_proof():
    evidence = _digest._maintenance_evidence(
        "#### smoke — verdict: duplicate of the named task\n"
        "- The fix is the named Growth task `restore_examples`.\n")
    assert "duplicate" in evidence and "restore_examples" in evidence
