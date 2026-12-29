"""Doc-contract tests for the 2026-09-07 decide-and-flag extension
(PyAutoBrain#363).

Under an explicit `--auto` launch an effective-`supervised` run's ship
checkpoint no longer parks: it resolves to decide-and-flag and the run ends at
PR-open, where the PR review is the human approval the level exists to provide.
That is doctrine, not code, so it is pinned against the canonical text of
AUTONOMY.md — an edit that quietly drops the scope sentence or the revert
condition fails loudly here rather than leaving the planner admitting work the
contract no longer covers.
"""

from pathlib import Path

BRAIN_HOME = Path(__file__).resolve().parents[1]
AUTONOMY = (BRAIN_HOME / "AUTONOMY.md").read_text()

SECTION_HEADER = "### Decide-and-flag"


def _norm(text):
    """Lowercase, strip markdown emphasis, and collapse whitespace so assertions
    ignore ``**``/``` ` ``` and line wrapping."""
    return " ".join(text.replace("*", "").replace("`", "").lower().split())


def _heading():
    """The decide-and-flag heading line, verbatim."""
    for line in AUTONOMY.splitlines():
        if line.startswith(SECTION_HEADER):
            return line
    raise AssertionError("decide-and-flag heading not found in AUTONOMY.md")


def _section():
    """The decide-and-flag section body (header line to the next ``## ``)."""
    head = _heading()
    start = AUTONOMY.index(head)
    rest = AUTONOMY[start + len(head):]
    end = rest.find("\n## ")
    return _norm(rest if end == -1 else rest[:end])


def test_heading_records_the_extension_date():
    # The heading is the dated audit trail: the rule was born 2026-08-30 for
    # batch launches and widened 2026-09-07 to every explicit --auto launch.
    head = _norm(_heading())
    assert "extended 2026-09-07" in head
    assert "--auto launches" in head


def test_section_carries_the_dated_extension_paragraph():
    sec = _section()
    assert "extended 2026-09-07" in sec
    assert "ship checkpoint" in sec


def test_extension_is_scoped_to_auto_launches_only():
    # Interactive supervised runs keep park-and-ask, and the levels that never
    # run unattended are untouched.
    sec = _section()
    assert "explicit --auto launches only" in sec
    for untouched in ("human-required", "unattended: never", "blocked-by:"):
        assert untouched in sec, untouched


def test_the_judge_tier_limit_survives_the_extension():
    # The extension changes WHERE the ship checkpoint lands, never a limit.
    sec = _section()
    assert "never for a judge-tier task" in sec


def test_levels_table_supervised_ship_cell_names_decide_and_flag():
    row = next(line for line in AUTONOMY.splitlines()
               if line.startswith("| Ship PR sign-off |"))
    supervised = _norm(row.split("|")[3])
    assert "decide-and-flag" in supervised
    assert "--auto" in supervised
    assert "2026-09-07" in supervised


def test_revert_condition_returns_the_ship_checkpoint_to_park_and_ask():
    sec = _section()
    assert "revert condition:" in sec
    assert "park-and-ask" in sec
    # the second, 2026-09-07 condition: one unwanted PR retires the extension
    assert "would have wanted stopped before it existed" in sec


# --- Shift briefs and unattended glance (2026-11-03, PyAutoBrain#551) -------

SHIFT_HEADER = "## Shift briefs and unattended `glance` — 2026-11-03"
SHIFT_SUBRULES = (
    "### Shift brief = launch — 2026-11-03",
    "### Unattended `glance` merges — 2026-11-03",
    "### One Mind writer per shift — 2026-11-03",
    "### Goal decomposition files drafts only — 2026-11-03",
    "### The push-notification test — 2026-11-03",
)


def _shift_section():
    """The shift-brief H2 body, raw (header line to the next ``## ``)."""
    assert AUTONOMY.count(SHIFT_HEADER) == 1, "shift-brief heading missing or duplicated"
    rest = AUTONOMY[AUTONOMY.index(SHIFT_HEADER) + len(SHIFT_HEADER):]
    return rest[:rest.find("\n## ")]


def test_shift_section_sits_after_merge_authority():
    # It extends the 2026-10-02 section, so it is read after it.
    assert AUTONOMY.index("## Merge authority follows Consequence — 2026-10-02") \
        < AUTONOMY.index(SHIFT_HEADER)


def test_shift_section_has_five_dated_subrules_each_with_a_revert_condition():
    sec = _shift_section()
    for head in SHIFT_SUBRULES:
        assert head in sec, head
    assert _norm(sec).count("revert condition:") == len(SHIFT_SUBRULES)


def test_unattended_glance_never_reaches_judge_or_decision_taken():
    sec = _norm(_shift_section())
    assert "never judge" in sec
    assert "never a decision-taken pr" in sec
    assert "never a release" in sec
    assert "merge-cap:" in sec
    assert "independent session" in sec


def test_brief_is_the_launch_and_no_brief_dispatches_nothing():
    sec = _norm(_shift_section())
    assert "is the launch act" in sec
    assert "no open brief dispatches nothing" in sec


def test_consumers_and_invariant_name_the_shift_section():
    consumers = AUTONOMY[AUTONOMY.index("## Consumers"):]
    assert "Shift briefs and unattended `glance`" in consumers
    invariants = _norm(AUTONOMY[AUTONOMY.index("## Hard invariants"):])
    assert "\"shift briefs and unattended glance\" (2026-11-03) grant them" in invariants


# --- The watcher's network surface (2026-11-03, PyAutoBrain#555) -------------

WATCHER_HEADER = "## The watcher's network surface — 2026-11-03"


def _watcher_section():
    assert AUTONOMY.count(WATCHER_HEADER) == 1
    rest = AUTONOMY[AUTONOMY.index(WATCHER_HEADER) + len(WATCHER_HEADER):]
    return _norm(rest[:rest.find("\n## ")])


def test_watcher_section_names_exactly_its_surface_and_a_revert_condition():
    sec = _watcher_section()
    for surface in ("gh pr checks", "claude agents --json", "one comment per shift"):
        assert surface in sec, surface
    assert "revert condition:" in sec
    assert "laptop-only" in sec and "never" in sec


def test_the_network_invariant_points_at_the_watcher_section():
    invariants = AUTONOMY[AUTONOMY.index("## Hard invariants"):]
    assert "A third exception, added 2026-11-03" in invariants
    assert "The watcher's network surface — 2026-11-03" in invariants
    assert "Any *further* network surface in the Brain is a new decision" in invariants


def test_watcher_section_is_a_consumer_entry():
    consumers = AUTONOMY[AUTONOMY.index("## Consumers"):]
    assert "The watcher's network surface" in consumers


# --- The `glance` Shadow-window ruling (2026-11-04, PyAutoBrain#566) --------

RULING_HEADER = "## The `glance` Shadow-window ruling — 2026-11-04"


def _ruling_section():
    assert AUTONOMY.count(RULING_HEADER) == 1, "ruling heading missing or duplicated"
    rest = AUTONOMY[AUTONOMY.index(RULING_HEADER) + len(RULING_HEADER):]
    return _norm(rest[:rest.find("\n## ")])


def test_ruling_sits_between_merge_authority_and_shift_briefs():
    assert AUTONOMY.index("## Merge authority follows Consequence — 2026-10-02") \
        < AUTONOMY.index(RULING_HEADER) < AUTONOMY.index(SHIFT_HEADER)


def test_a_witness_that_did_not_pass_never_auto_merges():
    sec = _ruling_section()
    assert "a witness: that did not pass means a human /prm" in sec
    for form in ("none", "n/a", "partial", "waived"):
        assert form in sec, form


def test_ruling_records_the_audit_outcome():
    sec = _ruling_section()
    assert "confirmed, narrowed" in sec
    assert "8 of 8 ok" in sec
    assert "69 counted rows" in sec
    # The tier-drift narrowing was conditional on a `minded` row; none was.
    assert "not adopted" in sec
    assert "the declared consequence: stays the authority" in sec


def test_unattended_glance_counts_in_its_own_stage_two_sub_window():
    sec = _ruling_section()
    assert "stage-2 sub-window" in sec
    assert "first 10 needs the independent different-model adversary leg actually run" in sec
    assert "counted apart from the stage-1 rows" in sec
    # The shift section's unattended sub-rule points back at the ruling.
    assert "The `glance` Shadow-window ruling — 2026-11-04" in AUTONOMY[AUTONOMY.index(SHIFT_HEADER):]


def test_ruling_keeps_the_revert_condition_and_is_a_consumer_entry():
    sec = _ruling_section()
    assert sec.count("revert condition:") == 1
    assert "any reverted row demotes glance" in sec
    consumers = AUTONOMY[AUTONOMY.index("## Consumers"):]
    assert "Shadow-window ruling" in consumers


# --- Stage-2 adversary amendment (2026-11-04, PyAutoBrain#572) ----------------

AMEND_HEADER = "## Stage-2 adversary amendment — 2026-11-04"


def _amend_section():
    assert AUTONOMY.count(AMEND_HEADER) == 1
    rest = AUTONOMY[AUTONOMY.index(AMEND_HEADER) + len(AMEND_HEADER):]
    return _norm(rest[:rest.find("\n## ")])


def test_amendment_follows_the_ruling_it_amends():
    assert AUTONOMY.index(RULING_HEADER) < AUTONOMY.index(AMEND_HEADER) \
        < AUTONOMY.index(SHIFT_HEADER)


def test_amendment_allows_same_model_only_for_an_independent_session():
    sec = _amend_section()
    assert "may be the same model as the author" in sec
    assert "fresh close-out session" in sec
    assert "runs the witness: itself" in sec
    assert "only \"different-model\" is replaced" in sec


def test_amendment_names_its_revert_condition():
    sec = _amend_section()
    assert sec.count("revert condition:") == 1
    assert "restores the different-model requirement" in sec
    for trigger in ("reverted", "merged-after-substantive-change"):
        assert trigger in sec


# --- Adversary model default (2026-11-22) -------------------------------------

DEFAULT_HEADER = "## Adversary model default — 2026-11-22"


def test_the_adversary_default_is_an_independent_opus_session():
    assert AUTONOMY.count(DEFAULT_HEADER) == 1
    assert AUTONOMY.index(AMEND_HEADER) < AUTONOMY.index(DEFAULT_HEADER)
    rest = AUTONOMY[AUTONOMY.index(DEFAULT_HEADER) + len(DEFAULT_HEADER):]
    sec = _norm(rest[:rest.find("\n## ")])
    assert "the default reader is opus" in sec
    assert "fable only when asked" in sec
    assert "a self-run adversary leg is still an absent leg" in sec
    assert sec.count("revert condition:") == 1
    assert "Adversary model default" in _norm_ws(AUTONOMY[AUTONOMY.index("## Consumers"):])
    brain = Path(__file__).resolve().parents[1]
    for doc in ("skills/MODEL_DELEGATION.md", "agents/faculties/review/AGENTS.md",
                "agents/conductors/batch/AGENTS.md", "skills/cockpit/cockpit.md"):
        assert "Adversary model default" in _norm_ws((brain / doc).read_text()), doc


def _norm_ws(text: str) -> str:
    return " ".join(text.split())


def test_unattended_rule_and_consumers_point_at_the_amendment():
    shift = AUTONOMY[AUTONOMY.index(SHIFT_HEADER):]
    assert "Stage-2\nadversary amendment — 2026-11-04" in shift \
        or "Stage-2 adversary amendment — 2026-11-04" in shift
    consumers = AUTONOMY[AUTONOMY.index("## Consumers"):]
    assert "Stage-2 adversary amendment" in consumers


# --- Autonomic (master orchestrator) and its interventions (2026-12-07, PyAutoBrain#825;
# renamed from Life and amended A1/A2 2026-12-08, PyAutoBrain#833)

AUTONOMIC_HEADER = "## Autonomic (master orchestrator) and its interventions — 2026-12-07"


def _autonomic_section():
    assert AUTONOMY.count(AUTONOMIC_HEADER) == 1, "Autonomic heading missing or duplicated"
    rest = AUTONOMY[AUTONOMY.index(AUTONOMIC_HEADER) + len(AUTONOMIC_HEADER):]
    return _norm(rest[:rest.find("\n## ")])


def test_autonomic_section_sits_after_the_watcher_section():
    assert AUTONOMY.index(WATCHER_HEADER) < AUTONOMY.index(AUTONOMIC_HEADER) \
        < AUTONOMY.index("## Human override for Heart RED (development only)")


def test_autonomic_section_names_both_halves_and_ends_at_its_deliverable():
    sec = _autonomic_section()
    assert "reflexes" in sec and "attention" in sec
    assert "never a long-lived session" in sec
    assert "end_at_deliverable.md" in sec
    assert "physiology_life_epic.md" in sec


def test_autonomic_section_names_each_never_item():
    sec = _autonomic_section()
    for never in (
        "merge beyond the existing consequence tiers",
        "acknowledge heart yellow or red, or invoke the heart red override",
        "set a force flag (pyauto_wt_force",
        "raise any total the brief sets (token-budget:",
        "edit dotfiles or ssh config",
        "reorder, hold or cancel another campaign's ral jobs",
        "merge a fix to an organ mid-shift",
        "propose-only",
    ):
        assert never in sec, never


def test_autonomic_section_points_at_both_ruled_amendments():
    sec = _autonomic_section()
    assert "shift brief = launch" in sec
    assert "the watcher's network surface" in sec
    assert "nothing in this section is granted" not in sec
    assert "amendment a1 under" in sec and "amendment a2 under" in sec
    assert "never add" in sec and "phase 5b wires them" in sec
    assert "only through the one mind writer or the slot directory" in sec
    assert "never by a direct commit to the mind" in sec


def test_autonomic_section_records_interventions_and_carries_a_revert_condition():
    sec = _autonomic_section()
    assert "interventions.jsonl" in sec
    assert "source-key:" in sec
    assert sec.count("revert condition:") == 1
    assert "returns autonomic to report-only" in sec


def test_autonomic_section_states_the_tick_rule():
    sec = _autonomic_section()
    assert "decisions live in conductors and processes, never in the watcher's tick logic" in sec
    assert "deterministic script" in sec


def test_autonomic_section_is_a_consumer_entry():
    consumers = _norm_ws(AUTONOMY[AUTONOMY.index("## Consumers"):])
    assert "Autonomic (master orchestrator) and its interventions" in consumers


ORGANISM = (BRAIN_HOME / "ORGANISM.md").read_text()
PAIRED_NAMES = (
    "Growth (dev orchestrator)",
    "Homeostasis (maintenance orchestrator)",
    "Metabolism (science orchestrator)",
    "Adaptation (experiment orchestrator)",
    "Remodelling (architecture orchestrator)",
    "Digestion (software waste orchestrator)",
    "Reflection (knowledge review orchestrator)",
    "Autonomic (master orchestrator)",
)


def test_organism_pairs_each_process_with_its_descriptive_name():
    text = _norm_ws(ORGANISM)
    assert "## Physiology: processes and Life" in ORGANISM
    for name in PAIRED_NAMES:
        assert name in text, name


def test_feature_conductor_no_longer_calls_itself_the_growth_agent():
    feature = BRAIN_HOME / "agents" / "conductors" / "feature"
    for path in feature.rglob("*"):
        if path.is_file() and "__pycache__" not in path.parts:
            assert "growth agent" not in path.read_text(errors="ignore").lower(), path
