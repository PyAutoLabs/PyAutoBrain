"""Contract tests for `intake dashboard` — the PyAutoMind task page.

The dashboard is the one Mind surface a human reads *away from a terminal*
(GitHub web, or a phone), so its failures are rendering failures rather than
crashes: a page that silently swallows itself, a link pointing at prose, a
"status" that reports conception state as if it were live state. Each test here
drives an input that produced one of those.

Hermetic: every fixture is a fictional Mind in tmp_path, so the assertions are
about the renderer, not about whatever backlog happens to be checked out.
"""

import re
import sys
from pathlib import Path

import pytest

from _helpers import load_module

BRAIN_HOME = Path(__file__).resolve().parents[1]
_intake = load_module("_intake_dashboard_under_test", "agents/conductors/intake/_intake.py")


# --------------------------------------------------------------------------- #
# fixtures
# --------------------------------------------------------------------------- #
def _prompt(title, difficulty="medium", autonomy="supervised", priority="normal",
            status="formalised", unattended=None, review_minutes=None,
            consequence=None, witness=None):
    extra = ""
    for key, value in (("Consequence", consequence), ("Witness", witness),
                       ("Review-minutes", review_minutes),
                       ("Unattended", unattended)):
        if value is not None:
            extra += f"{key}: {value}\n"
    return (f"# {title}\n\nType: feature\nTarget: widgets\n"
            f"Difficulty: {difficulty}\nAutonomy: {autonomy}\n"
            f"Priority: {priority}\nStatus: {status}\n{extra}\nBody prose.\n")


def _mind(root: Path, drafts=None, active=None, registries=None,
          complete=None, batches=None) -> Path:
    for rel, body in (drafts or {}).items():
        p = root / "draft" / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body, encoding="utf-8")
    for rel, body in (complete or {}).items():
        p = root / "complete" / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body, encoding="utf-8")
    for name, body in (active or {}).items():
        p = root / "active" / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body, encoding="utf-8")
    for name, body in (registries or {}).items():
        (root / name).write_text(body, encoding="utf-8")
    # `rel` is relative to `batches/` itself, so `reviews/<slot>.md` lands the
    # review file the batch-status box's "is this slot reviewed?" check reads.
    for rel, body in (batches or {}).items():
        p = root / "batches" / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body, encoding="utf-8")
    root.mkdir(parents=True, exist_ok=True)
    return root


def _page(mind: Path) -> str:
    return _intake.render_dashboard(_intake.census(mind))


# --------------------------------------------------------------------------- #
# picking: the top of the page answers "what should I do now?"
# --------------------------------------------------------------------------- #
def test_start_here_leads_with_high_priority_smallest_first(tmp_path):
    mind = _mind(tmp_path, drafts={
        "feature/widgets/later.md": _prompt("Later thing", priority="low"),
        "feature/widgets/huge.md": _prompt("Huge urgent thing",
                                           difficulty="too-large", priority="high"),
        "feature/widgets/tiny.md": _prompt("Tiny urgent thing",
                                           difficulty="small", priority="high"),
    })
    page = _page(mind)
    head = page.split("## In flight")[0]
    assert head.index("Tiny urgent thing") < head.index("Huge urgent thing"), \
        "high-priority picks must be sorted smallest-first"
    assert "Later thing" not in head, "a low-priority prompt is not a pick"


def test_fits_a_slot_lists_only_unattended_ready_work(tmp_path):
    """Replaced "Quick wins" (`small and safe`), which was near-empty: ten
    prompts in the live backlog carried `safe`, so the surface that exists to
    hand out unattended work had almost nothing to hand out. The question is
    not how small the work is — it is whether it can finish without the human."""
    mind = _mind(tmp_path, drafts={
        "feature/widgets/a.md": _prompt("Ready and cheap", unattended="ready",
                                        review_minutes="0"),
        "feature/widgets/b.md": _prompt("Needs slicing", difficulty="too-large",
                                        unattended="needs-slicing"),
        "feature/widgets/c.md": _prompt("Never unattended", unattended="never"),
        "feature/widgets/d.md": _prompt("Ungraded"),
    })
    slot = _page(mind).split("**Fits a slot**")[1].split("## In flight")[0]
    assert "Ready and cheap" in slot
    assert "Needs slicing" not in slot
    assert "Never unattended" not in slot
    assert "Ungraded" not in slot


def test_fits_a_slot_leaves_out_a_prompt_which_declares_a_gate(tmp_path):
    """`Unattended: ready` says how the work runs, not that it can start: the
    batch planner refuses these prompts, so the list must not offer them."""
    gated = _prompt("Waits for a release", unattended="ready", review_minutes="0")
    mind = _mind(tmp_path, drafts={
        "feature/widgets/a.md": _prompt("Free to start", unattended="ready"),
        "feature/widgets/b.md": gated.replace(
            "\nBody prose.", "Blocked-by: widgets#956\n\nBody prose."),
        "feature/widgets/c.md": _prompt("Marked blocked", unattended="ready",
                                        status="blocked"),
    })
    page = _page(mind)
    slot = page.split("**Fits a slot**")[1].split("## In flight")[0]
    assert "Free to start" in slot
    assert "Waits for a release" not in slot and "Marked blocked" not in slot
    # Still backlog, only not offered as ready.
    assert "Waits for a release" in page.split("## Backlog")[1]
    html = _html(mind).split("Fits a slot")[1].split("<h2>Epics")[0]
    assert "Free to start" in html and "Waits for a release" not in html


def test_a_prompt_which_declares_a_gate_is_marked_with_it_and_is_no_pick(tmp_path):
    """Without the mark, a task which waits for a release or a decision reads
    as one to start: its copy button hands out the same start line."""
    def gated(title, value):
        return _prompt(title, priority="high").replace(
            "\nBody prose.", f"Blocked-by: {value}\n\nBody prose.")
    mind = _mind(tmp_path, drafts={
        "feature/widgets/a.md": gated("Waits for a release", "widgets#956"),
        "feature/widgets/b.md": _prompt("Marked blocked", priority="high", status="blocked"),
        "feature/widgets/c.md": gated("Free again", "none — RESOLVED: widgets#1 shipped"),
        "feature/widgets/d.md": gated("Partly free", "none for the first half; widgets#2"),
        "feature/widgets/e.md": _prompt("Needs a go", priority="high", unattended="ready").replace(
            "\nBody prose.", "Gate: a human go for the big job\n\nBody prose."),
    })
    md, html = _page(mind), _html(mind)
    for page, epics, backlog in ((md, "## Epics", "## Backlog"),
                                 (html, "<h2>Epics", "<h2>Backlog")):
        picks = page.split("Highest priority")[1].split(epics)[0]
        assert "Free again" in picks
        assert not any(t in picks for t in ("Waits for a release", "Marked blocked", "Partly free",
                                              "Needs a go"))
        rows = [ln for ln in page.split(backlog)[1].splitlines() if "Copy the AI" in ln
                or ln.startswith("<details><summary>📋")]
        row = {t: next(ln for ln in rows if t in ln) for t in (
            "Waits for a release", "Marked blocked", "Free again", "Partly free", "Needs a go")}
        assert "⏸ waits for: widgets#956<" in row["Waits for a release"]
        assert "⏸ blocked<" in row["Marked blocked"]
        assert "⏸ waits for: none for the first half" in row["Partly free"]
        assert "⏸ waits for: a human go for the big job<" in row["Needs a go"]
        assert "⏸" not in row["Free again"]
    picks = [i["text"] for i in _feed(mind)["items"]]
    assert picks == ["pick: Free again"]


def test_fits_a_slot_is_ordered_by_what_review_costs(tmp_path):
    """Ordered by review-minutes ascending, not by priority. This list is read
    when the human has a slot to fill and wants to know what fits in it;
    `Highest priority` above is where importance is answered."""
    mind = _mind(tmp_path, drafts={
        "feature/widgets/a.md": _prompt("Expensive but urgent", priority="high",
                                        unattended="ready", review_minutes="20"),
        "feature/widgets/b.md": _prompt("Cheap and dull", priority="low",
                                        unattended="ready", review_minutes="2"),
    })
    slot = _page(mind).split("**Fits a slot**")[1].split("## In flight")[0]
    assert slot.index("Cheap and dull") < slot.index("Expensive but urgent")


def test_an_ungraded_prompt_sorts_last_rather_than_being_hidden(tmp_path):
    """A prompt that is `ready` with no review-minutes is still pickable; the
    page's standing rule is that unknown sorts last, never disappears."""
    mind = _mind(tmp_path, drafts={
        "feature/widgets/a.md": _prompt("No cost recorded", unattended="ready"),
        "feature/widgets/b.md": _prompt("Costed", unattended="ready",
                                        review_minutes="5"),
    })
    slot = _page(mind).split("**Fits a slot**")[1].split("## In flight")[0]
    assert slot.index("Costed") < slot.index("No cost recorded")


def test_a_prompt_with_no_witness_is_reported_as_hygiene(tmp_path):
    """Not an error — the intended default. But the human is the only thing
    that can write one, so the page has to say which prompts are waiting."""
    mind = _mind(tmp_path, drafts={
        "feature/widgets/a.md": _prompt("Has one", witness="ids bit-identical"),
        "feature/widgets/b.md": _prompt("Has none"),
    })
    page = _page(mind)
    hygiene = page.split("## Hygiene")[1]
    assert "no `Witness:`" in hygiene
    assert "feature/widgets/b.md" in hygiene
    assert "feature/widgets/a.md" not in hygiene


def test_every_backlog_prompt_is_one_collapsed_row_not_a_wide_table(tmp_path):
    """Wide tables scroll sideways on a phone; rows wrap. Pin the shape: one
    `<details>` per task whose summary is `📋 <linked title> — facets`."""
    mind = _mind(tmp_path, drafts={
        "bug/widgets/one.md": _prompt("Bug one"),
        "feature/widgets/two.md": _prompt("Feature two"),
    })
    page = _page(mind)
    # Limit this assertion to Backlog; Recent has its own table.
    backlog = page.split("## Backlog")[1].split("\n## ")[0]
    assert ('<details><summary>📋 <a href="draft/bug/widgets/one.md">'
            "Bug one</a> — ") in backlog
    assert '<a href="draft/feature/widgets/two.md">Feature two</a>' in backlog
    # No table in the backlog itself — a wide table is what this pins against.
    assert backlog.count("|") == 0, "the backlog must not render as tables"
    assert "<summary><b>bug</b> — 1</summary>" in backlog, \
        "long sections must be collapsible"


# --------------------------------------------------------------------------- #
# in flight: the issue link is the registry's, and the status is live
# --------------------------------------------------------------------------- #
# The issue URLs are deliberately synthetic (ExampleOrg/Widgets): the dashboard
# regex captures whole URLs and never inspects the owner, so a real GitHub
# owner here would be an instance fact in organ code — the tenant firewall's
# concern (PyAutoMind/scripts/repos_sync.py) — for no test value.
ACTIVE_MD = """# Active Tasks

## widget-rework
- issue: https://github.com/ExampleOrg/Widgets/issues/42 (opened after the spike)
- status: library-dev — branch pushed, awaiting review
- prompt: active/widget_rework.md
"""


def test_in_flight_links_the_registry_issue_and_its_live_status(tmp_path):
    mind = _mind(tmp_path,
                 active={"widget_rework.md": _prompt("Widget rework")},
                 registries={"active.md": ACTIVE_MD})
    flight = _page(mind).split("## In flight")[1].split("## Planned")[0]
    assert ('<a href="https://github.com/ExampleOrg/Widgets/issues/42">'
            "issue #42</a>") in flight, \
        "the link must be the matched URL, not the field's trailing prose"
    assert "(opened after the spike)" not in flight
    assert "library-dev" in flight
    assert "formalised" not in flight, \
        "a prompt's conception-time Status: is stale once issued — never show it"


def test_in_flight_says_how_many_tasks_wait_for_the_reader_and_lists_them_first(tmp_path):
    """The sections open folded and the rows were in file-name order, so a task
    could wait on an answer for weeks with nothing on the page to say so."""
    def mind(root, *statuses):
        names = [f"t{i}" for i in range(len(statuses))]
        return _mind(root, active={f"{n}.md": _prompt(f"Task {n}") for n in names},
                     registries={"active.md": "# Active\n\n" + "".join(
                         f"## {n}\n- status: {s}\n- prompt: active/{n}.md\n\n"
                         for n, s in zip(names, statuses))})
    waits = mind(tmp_path / "a", "library-dev", "awaiting human close", "awaiting-input")
    md, html = _page(waits), _html(waits)
    for page in (md, html):
        flight = page.split("In flight</h2>" if page is html else "## In flight")[1]
        assert flight.index("Task t2") < flight.index("Task t1") < flight.index("Task t0")
        assert "✋ awaiting-input" in flight and "✋ awaiting human close" in flight
        assert "✋ library-dev" not in flight
    assert "\n_2 wait for you (✋)_\n" in md
    badge = '<span class="section-badge section-status-{}">{}</span>'
    assert badge.format("red", "2 wait for you") in html
    one = _html(mind(tmp_path / "b", "library-dev", "awaiting human close"))
    assert badge.format("yellow", "1 waits for you") in one
    none = mind(tmp_path / "c", "library-dev")
    for page in (_page(none), _html(none)):
        assert "for you" not in page.split("In flight")[-1] and "✋" not in page


def test_parked_prompt_still_in_active_is_not_listed_in_flight(tmp_path):
    """A parked task's prompt file legitimately stays in active/ (parked.md
    holds started-then-parked work), so the in-flight list must exclude it —
    otherwise the same task renders under BOTH In flight and Parked and the
    in-flight count inflates with tasks deliberately not in flight."""
    mind = _mind(
        tmp_path,
        active={"widget_rework.md": _prompt("Widget rework"),
                "gadget_polish.md": _prompt("Gadget polish")},
        registries={
            "active.md": ("# Active\n\n## gadget-polish\n"
                          "- prompt: active/gadget_polish.md\n"),
            "parked.md": ("# Parked\n\n## widget-rework\n"
                          "- prompt: active/widget_rework.md\n"
                          "- parked: deliberate deferral\n"),
        },
    )
    page = _page(mind)
    flight = page.split("## In flight")[1].split("## Planned")[0]
    assert "gadget_polish.md" in flight
    assert "widget_rework.md" not in flight, \
        "a parked prompt must not double-list as in flight"
    assert "## Parked" not in page
    assert "widget_rework.md" not in page
    assert _intake.census(mind)["parked"][0]["slug"] == "widget-rework"
    assert "| [In flight](#in-flight) | 1 |" in page


def test_in_flight_prompt_with_no_registry_row_claims_no_issue(tmp_path):
    """Silence beats a wrong link: prose issue URLs are usually cross-references."""
    body = _prompt("Orphan task") + \
        "\nFollow-up to https://github.com/ExampleOrg/Widgets/issues/7 (unrelated).\n"
    mind = _mind(tmp_path, active={"orphan.md": body})
    flight = _page(mind).split("## In flight")[1].split("## Planned")[0]
    assert "Orphan task" in flight
    assert "issues/7" not in flight


def test_registry_entry_without_fields_still_lists(tmp_path):
    mind = _mind(tmp_path, registries={"planned.md": "# Planned\n\n## lonely-slug\n"})
    planned = _page(mind).split("## Planned")[1].split("## Backlog")[0]
    assert "<b>lonely-slug</b>" in planned


# --------------------------------------------------------------------------- #
# copy blocks: every task row's 📋 toggle hides a paste-ready message
# --------------------------------------------------------------------------- #
def test_backlog_and_picks_carry_a_start_dev_copy_block(tmp_path):
    """GitHub's copy button lives on fenced code blocks — the one clipboard a
    static page has, and the whole point of the row's hidden body on a phone."""
    mind = _mind(tmp_path, drafts={
        "bug/widgets/one.md": _prompt("Bug one", priority="high")})
    page = _page(mind)
    fence = "```\nUse the start-dev skill. draft/bug/widgets/one.md\n```"
    head, backlog = page.split("## In flight")[0], page.split("## Backlog")[1]
    assert fence in head and "<details><summary>📋 " in head, \
        "the Start-here picks must carry the copy block"
    assert fence in backlog and "<details><summary>📋 " in backlog, \
        "backlog rows must carry the copy block"


def test_task_row_is_one_line_with_no_repeated_label(tmp_path):
    """The 📋 toggle rides at the left of the task text on the SAME line —
    an extra 'copy for Claude' line per task doubled the page's height."""
    mind = _mind(tmp_path, drafts={
        "bug/widgets/one.md": _prompt("Bug one", priority="high")})
    page = _page(mind)
    assert "copy for Claude" not in page
    assert ('<details><summary>📋 <a href="draft/bug/widgets/one.md">'
            "Bug one</a>") in page, \
        "the summary line must open with 📋 then the task text"


def test_in_flight_copy_block_targets_the_active_prompt(tmp_path):
    mind = _mind(tmp_path, active={"widget_rework.md": _prompt("Widget rework")})
    flight = _page(mind).split("## In flight")[1].split("## Planned")[0]
    assert "\nUse the start-dev skill. active/widget_rework.md\n" in flight


def test_registry_row_copy_block_prefers_its_prompt_path(tmp_path):
    """A planned row naming its prompt gets `/start_dev`; a bare slug has no
    start_dev target, so it routes as free prose instead."""
    mind = _mind(tmp_path, registries={"planned.md": (
        "# Planned\n\n## with-prompt\n- prompt: active/widget_rework.md\n"
        "\n## lonely-slug\n")})
    planned = _page(mind).split("## Planned")[1].split("## Backlog")[0]
    assert "\nUse the start-dev skill. active/widget_rework.md\n" in planned
    assert ("\nUse the route skill. start the planned PyAutoMind task lonely-slug — "
            "its record is in planned.md\n") in planned


def test_copy_details_never_swallow_the_next_row(tmp_path):
    """GitHub's renderer treats lines after `</details>` as raw HTML until a
    blank line — a row directly beneath one would vanish from the page."""
    mind = _mind(tmp_path, drafts={
        "bug/widgets/one.md": _prompt("Bug one"),
        "bug/widgets/two.md": _prompt("Bug two"),
    }, active={"a.md": _prompt("A"), "b.md": _prompt("B")})
    page = _page(mind)
    assert "</details>\n<details>" not in page
    assert "</details>\n-" not in page


# --------------------------------------------------------------------------- #
# the HTML twin: real one-tap copy buttons, served by GitHub Pages
# --------------------------------------------------------------------------- #
# The org is fictional for the same tenant-firewall reason as the issue URLs:
# renderers read the GitHub home from repos.yaml, never from organ code.
REPOS_YAML = "repos:\n  PyAutoMind:\n    github: ExampleOrg/PyAutoMind\n"


def _html(mind: Path) -> str:
    from copy_contract import assert_portable_copy_payloads
    page = _intake.render_dashboard_html(_intake.census(mind))
    if 'data-cmd="' in page:
        assert_portable_copy_payloads(page)
    return page


def test_html_task_has_a_copy_button_holding_the_command(tmp_path):
    mind = _mind(tmp_path, drafts={"bug/widgets/one.md": _prompt("Bug one")})
    html = _html(mind)
    assert ('<button class="copy" data-cmd="Use the start-dev skill. '
            'draft/bug/widgets/one.md"') in html
    assert "navigator.clipboard.writeText" in html, \
        "the page must carry its own clipboard script — that is its point"


def test_html_links_use_the_github_home_from_repos_yaml(tmp_path):
    """Pages serves the file away from the repo blobs, so links must be
    absolute — and the org comes from repos.yaml, never organ code."""
    mind = _mind(tmp_path, drafts={"bug/widgets/one.md": _prompt("Bug one")},
                 registries={"repos.yaml": REPOS_YAML})
    html = _html(mind)
    assert ('<a href="https://github.com/ExampleOrg/PyAutoMind/blob/main/'
            'draft/bug/widgets/one.md">Bug one</a>') in html


def test_markdown_page_points_at_the_pages_twin_only_when_home_known(tmp_path):
    mind = _mind(tmp_path, drafts={"bug/widgets/one.md": _prompt("Bug one")},
                 registries={"repos.yaml": REPOS_YAML})
    assert "https://exampleorg.github.io/PyAutoMind/" in _page(mind)
    bare = _mind(tmp_path / "bare", drafts={"bug/widgets/x.md": _prompt("X")})
    assert "github.io" not in _page(bare), \
        "a Mind without repos.yaml must not invent a Pages link"


def test_check_covers_the_html_twin(tmp_path, capsys):
    mind = _mind(tmp_path, drafts={"bug/widgets/one.md": _prompt("Bug one")})
    assert _intake.main(["--mind", str(mind), "--apply", "dashboard"]) == 0
    html = mind / "dashboard.html"
    html.write_text(
        html.read_text(encoding="utf-8").replace("Bug one", "Bug gone"),
        encoding="utf-8")
    assert _intake.main(["--mind", str(mind), "dashboard", "--check"]) == 1
    assert "dashboard.html" in capsys.readouterr().err


# --------------------------------------------------------------------------- #
# rendering safety
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("text, title", [
    ("# NFW gradient w.r.t. kappa_s alone is slow\n", "NFW gradient w.r.t. kappa_s alone is slow"),
    ("# Scale lengths, e.g. of discs, drift. More.\n", "Scale lengths, e.g. of discs, drift"),
    ("# Jacobi vs. raw PDIP\n", "Jacobi vs. raw PDIP"),
    ("# Fix the plot. It is broken.\n", "Fix the plot"),
    ("# Is the plot right? It looks odd\n", "Is the plot right"),
    ("---\ntype: feature\nepic: gears\n---\n\n# Stack the gears\n", "Stack the gears"),
    ("---\n\n# Under a rule\n", "Under a rule"),
    ("---\nepic: gears\n---\n\nFiled: 2026-12-17\n\n# Oil the gears\n", "Oil the gears"),
])
def test_a_title_is_the_first_whole_sentence_of_the_prompt(text, title):
    assert _intake._title(text) == title


def test_a_prompt_titled_with_an_html_comment_cannot_swallow_the_page(tmp_path):
    """`_title` faithfully reports a leading `<!--`; unescaped it hides the rest."""
    mind = _mind(tmp_path, drafts={
        "triage/widgets/raw.md": "<!-- TRIAGE: needs manual review\n\nBody.\n",
        "feature/widgets/after.md": _prompt("Visible after the comment"),
    })
    page = _page(mind)
    assert "<!--" not in page.split("## Start here")[1]
    assert "Visible after the comment" in page


def test_a_long_title_is_cut_where_a_reader_can_stop(tmp_path):
    """A silent cut is indistinguishable from a title that just ends badly —
    the page read "kernel-CDF numba fast path (the" for months. Long titles
    now end on a real word and say that there was more."""
    # The plain cut would land on "... convolution kernels for".
    assert _intake._title(
        "Numba CPU likelihood phase 2 kernel-CDF numba fast path convolution "
        "kernels for the batched dataset"
    ) == "Numba CPU likelihood phase 2 kernel-CDF numba fast path convolution "\
         "kernels…"
    # An orphaned bracket goes with the fragment it opened.
    assert _intake._title(
        "Rectangular mesh split Bilinear fast CPU default versus RTU "
        "(advanced GPU backend variant)"
    ) == "Rectangular mesh split Bilinear fast CPU default versus RTU…"
    # An unpaired backtick would let the code span bleed into the page.
    assert _intake._title(
        "Give every fitted search a proper `seed today because no search can "
        "set it now"
    ) == "Give every fitted search a proper…"


def test_a_short_title_is_left_exactly_alone(tmp_path):
    assert _intake._title("Fix the mask edge case") == "Fix the mask edge case"
    assert not _intake._title("Fix the mask edge case").endswith("…")


def test_the_dashboard_row_shows_the_work_type(tmp_path):
    """The facet `draft/` is organised around, and the one the page never
    showed — carried as a glyph so colour stays reserved for judgement."""
    mind = _mind(tmp_path, drafts={"bug/widgets/b.md": _prompt("Bug one")})
    html = _intake.render_dashboard_html(_intake.census(mind))
    assert '<span class="pill w">🐛 bug</span>' in html


def test_title_markup_survives_the_html_summary(tmp_path):
    """Summaries are HTML: brackets pass through untouched, raw angle brackets
    are escaped, and a title's `code` span renders as <code> (GitHub does not
    process markdown inside <summary>)."""
    mind = _mind(tmp_path, drafts={
        "bug/widgets/b.md": _prompt("[JAX] `grad(x)` fails on x<0",
                                    priority="high")})
    page = _page(mind)
    assert ('<a href="draft/bug/widgets/b.md">'
            "[JAX] <code>grad(x)</code> fails on x&lt;0</a>") in page


# --------------------------------------------------------------------------- #
# --check: drift is content, not the calendar
# --------------------------------------------------------------------------- #
def test_check_ignores_the_generation_stamp_but_sees_content_drift(tmp_path, capsys):
    mind = _mind(tmp_path, drafts={"bug/widgets/one.md": _prompt("Bug one")})
    assert _intake.main(["--mind", str(mind), "--apply", "dashboard"]) == 0

    stale_stamp = (mind / "dashboard.md").read_text(encoding="utf-8").replace(
        "<!-- generated by", "<!-- generated by [1999-01-01 rerun]")
    (mind / "dashboard.md").write_text(stale_stamp, encoding="utf-8")
    assert _intake.main(["--mind", str(mind), "dashboard", "--check"]) == 0, \
        "a re-render on an unchanged Mind is not drift"

    (mind / "draft" / "bug" / "widgets" / "two.md").write_text(
        _prompt("Bug two"), encoding="utf-8")
    assert _intake.main(["--mind", str(mind), "dashboard", "--check"]) == 1
    assert "stale" in capsys.readouterr().err


def test_check_on_a_missing_dashboard_is_drift(tmp_path):
    mind = _mind(tmp_path, drafts={"bug/widgets/one.md": _prompt("Bug one")})
    assert _intake.main(["--mind", str(mind), "dashboard", "--check"]) == 1


# --------------------------------------------------------------------------- #
# epics: long-running programmes resume from their ledger, not a paired issue
# --------------------------------------------------------------------------- #
_EPICS = """# Epics

## jax-profiling
- title: JAX inference programme
- ledger: widgets/results/notes/inference/PROGRAMME.md
- notes: slices ship as widgets issues/PRs, not Mind prompts

## bare-epic
"""


def test_epics_section_follows_start_here_with_a_resume_prompt(tmp_path):
    """Epics follow Start here, with their members and resume prompt together."""
    mind = _mind(tmp_path, registries={"epics.md": _EPICS})
    page = _page(mind)
    assert page.index("## Start here") < page.index("## Epics") < page.index("## In flight")
    epics = page.split("## Epics")[1]
    assert "JAX inference programme" in epics
    assert "PROGRAMME.md" in epics
    # The copy payload is a procedure — work out the state, then continue.
    assert "work out the last completed phase" in epics
    assert "Use the start-dev skill" in epics
    # A slug-only entry still lists (tolerant, like the other registries).
    assert "bare-epic" in epics


def test_epic_summaries_render_code_spans_as_html_not_backticks(tmp_path):
    """An epic row is a one-line `<summary>` HTML block, where GitHub does not
    process markdown: its ledger path (and the stray-epic `epics.md` note)
    must be `<code>`, never literal backticks."""
    mind = _mind(tmp_path, registries={"epics.md": _EPICS}, drafts={
        "feature/widgets/orphan.md": _epic_prompt_body("Orphan phase", "no-such-epic", 1),
    })
    page = _page(mind)
    epics = page[page.index("## Epics"):page.index("## In flight")]
    assert "ledger: <code>widgets/results/notes/inference/PROGRAMME.md</code>" in epics
    assert "not in <code>epics.md</code>" in epics
    summaries = [ln for ln in page.splitlines() if "<summary>" in ln]
    assert summaries and not [ln for ln in summaries if "`" in ln]


def _epic_prompt_body(title, epic, phase=None, priority="high"):
    phase_line = f"Phase: {phase}\n" if phase is not None else ""
    return (f"# {title}\n\nType: feature\nTarget: widgets\n"
            f"Difficulty: medium\nAutonomy: supervised\nPriority: {priority}\n"
            f"Status: formalised\nEpic: {epic}\n{phase_line}\nBody.\n")


def test_epic_members_leave_the_pick_lists_and_work_type_sections(tmp_path):
    """An `Epic:` member must be workable only through its epic — never
    pickable standalone from Start here or a work-type dropdown, whatever its
    priority says."""
    mind = _mind(tmp_path, registries={"epics.md": _EPICS}, drafts={
        "feature/widgets/phase_two.md": _epic_prompt_body("Phase two", "jax-profiling", 2),
        "feature/widgets/phase_one.md": _epic_prompt_body("Phase one", "jax-profiling", 1),
        "feature/widgets/loner.md": _prompt("Standalone thing", priority="high"),
    })
    page = _page(mind)
    epics_at = page.index("## Epics")
    flight_at = page.index("## In flight")
    body, epics = page[:epics_at] + page[flight_at:], page[epics_at:flight_at]
    assert "Phase one" not in body and "Phase two" not in body
    assert "Standalone thing" in body
    # Grouped under the epic, phase order, with the resume prompt first and
    # the start-in-order caution present.
    assert epics.index("work out the last completed phase") \
        < epics.index("Phase one") < epics.index("Phase two")
    assert "2 queued prompt(s), in order" in epics
    assert "in order through the epic" in epics
    assert "belong to an epic" not in body


def test_phaseless_members_sort_after_phased_by_filename(tmp_path):
    mind = _mind(tmp_path, registries={"epics.md": _EPICS}, drafts={
        "feature/widgets/b_unphased.md": _epic_prompt_body("B unphased", "jax-profiling"),
        "feature/widgets/a_unphased.md": _epic_prompt_body("A unphased", "jax-profiling"),
        "feature/widgets/last_phase.md": _epic_prompt_body("The phased one", "jax-profiling", 7),
    })
    epics = _page(mind).split("## Epics")[1]
    assert epics.index("The phased one") < epics.index("A unphased") \
        < epics.index("B unphased")


def test_lettered_phases_sort_between_the_numbers(tmp_path):
    """`4b` and `4c` are phases of 4: they come before 9, not after it."""
    phases = {"nine": 9, "four_c": "4c", "eight_b": "8b", "four_b": "4b",
              "four": 4, "ten": 10, "label": "C2"}
    mind = _mind(tmp_path, registries={"epics.md": _EPICS}, drafts={
        f"feature/widgets/{name}.md": _epic_prompt_body(
            f"Phase {phase} work", "jax-profiling", phase)
        for name, phase in phases.items()})
    for page in (_page(mind).split("## Epics")[1].split("## In flight")[0],
                 _html(mind).split("<h2>Epics")[1].split("<h2>In flight")[0]):
        at = [page.index(f"Phase {p} work") for p in (4, "4b", "4c", "8b", 9, 10, "C2")]
        assert at == sorted(at)


def test_a_member_of_an_unregistered_epic_still_groups_loudly(tmp_path):
    """A typo'd or unfiled slug must not silently return the member to the
    standalone backlog — it groups under the stray slug with a warning."""
    body = _prompt("Orphan phase").replace("Status: formalised",
                                           "Status: formalised\nEpic: no-such-epic")
    mind = _mind(tmp_path, drafts={"feature/widgets/orphan.md": body})
    page = _page(mind)
    assert "## Epics" in page
    epics = page.split("## Epics")[1]
    assert "Orphan phase" in epics and "not in <code>epics.md</code>" in epics
    assert "Orphan phase" not in page.split("## Epics")[0]


def test_a_note_after_the_epic_slug_keeps_the_member_in_its_epic(tmp_path):
    mind = _mind(tmp_path, registries={"epics.md": _EPICS}, drafts={
        "feature/widgets/noted.md": _epic_prompt_body(
            "Noted phase", "jax-profiling (programme M3.4)", 1)})
    page = _page(mind)
    assert "not in <code>epics.md</code>" not in page
    epic = page.split("<summary><b>JAX inference programme")[1].split("bare-epic")[0]
    assert "Noted phase" in epic
    assert "| [Epics](#epics) | 2 |" in page


def test_an_epics_ledger_is_linked_from_its_epic_and_is_no_task_anywhere(tmp_path):
    """The ledger is the map of the epic: offered as a task, it tells a reader
    to start as one what the page says to work in order. The epic's own row
    links it; it is no row and no "queued prompt" of its own."""
    ledger = _prompt("Widget campaign map", priority="high", unattended="ready")
    mind = _mind(tmp_path, registries={"epics.md": (
        "# Epics\n\n## widget-campaign\n- title: Widget campaign\n"
        "- ledger: draft/feature/widgets/campaign_epic.md\n")},
        drafts={"feature/widgets/campaign_epic.md": ledger,
                "feature/widgets/loner.md": _prompt("Standalone thing", priority="high")})
    ledger = "draft/feature/widgets/campaign_epic.md"
    for page, epics, flight in ((_page(mind), "## Epics", "## In flight"),
                                (_html(mind), "<h2>Epics", "<h2>In flight")):
        before, rest = page.split(epics)
        inside, after = rest.split(flight)
        after = after.split("## Hygiene")[0]  # the audit list names every prompt
        assert "Standalone thing" in before
        assert f'<a href="{ledger}"><code>{ledger}</code></a>' in inside
        assert ledger not in before + after
        assert "Widget campaign map" not in page
        assert f"start-dev skill. {ledger}" not in page
        assert "queued prompt(s)" not in page
        assert "1 listed here. Lanes: any 1" in after
    nav = {i["label"]: i["count"] for i in _intake._dashboard_navigation(_intake.census(mind))}
    assert (nav["Epics"], nav["Backlog"]) == (1, 1)


def test_a_queued_ledger_keeps_its_star_on_the_epics_own_row(tmp_path):
    ledger = "draft/feature/widgets/campaign_epic.md"
    mind = _mind(tmp_path, registries={
        "epics.md": f"# Epics\n\n## widget-campaign\n- ledger: {ledger}\n\n"
                    "## far\n- ledger: https://example.org/x/campaign_epic.md\n",
        "queue.md": f"# Queue\n\n## 1. Campaign\n- kind: prompt\n- ref: {ledger}\n"},
        drafts={"feature/widgets/campaign_epic.md": _prompt("Widget campaign map"),
                "feature/widgets/phase.md": _epic_prompt_body("Phase one", "widget-campaign", 1)})
    epics = _html(mind).split("<h2>Epics")[1].split("<h2>In flight")[0]
    assert epics.count("★") == 1
    assert epics.index("1 queued prompt(s), in order") < epics.index("★") < epics.index("Phase one")
    assert '<a href="https://example.org/x/campaign_epic.md"><code>' in epics


# --------------------------------------------------------------------------- #
# drift: a fixed-but-never-advanced draft must not masquerade as backlog
# --------------------------------------------------------------------------- #
def test_a_draft_recording_a_fix_pr_is_flagged_for_reconciliation(tmp_path):
    body = _prompt("Numba-style bug") + \
        "\n## Root cause\n\nFix: @PyAutoThing PR #456 (branch x) — merged.\n"
    mind = _mind(tmp_path, drafts={"bug/widgets/fixed_bug.md": body})
    page = _page(mind)
    assert "Needs lifecycle reconciliation" in page
    assert "bug/widgets/fixed_bug.md" in page.split("## Start here")[0]


def test_a_prompt_merely_citing_a_pr_is_not_drift(tmp_path):
    body = _prompt("Cites context") + \
        "\nBackground: superseded by workspace PR #60, see also pull/152.\n"
    mind = _mind(tmp_path, drafts={"bug/widgets/cites.md": body})
    assert "Needs lifecycle reconciliation" not in _page(mind)


def test_a_draft_whose_own_status_says_shipped_is_flagged(tmp_path):
    """The commonest way a finished task keeps advertising itself as backlog:
    the shipping session writes the outcome into the prompt's `Status:` header
    and leaves the file in `draft/`."""
    mind = _mind(tmp_path, drafts={
        "bug/widgets/done.md": _prompt("Already fixed",
                                       status="shipped 2026-08-24 (#277)")})
    page = _page(mind)
    assert "Needs lifecycle reconciliation" in page
    head = page.split("## Start here")[0]
    assert "bug/widgets/done.md" in head and "shipped" in head


def test_superseded_and_absorbed_statuses_are_drift_too(tmp_path):
    for status in ("superseded by the epic", "ABSORBED 2026-08-10", "retired"):
        mind = _mind(tmp_path / status.split()[0],
                     drafts={"bug/widgets/x.md": _prompt("Spent", status=status)})
        assert "Needs lifecycle reconciliation" in _page(mind), status


def test_a_partly_shipped_status_is_not_drift(tmp_path):
    """A tracker reporting *some* phases shipped is still live work — only a
    status that OPENS on a done-word means the prompt itself is spent."""
    for status in ("phases 1-3 SHIPPED; phase 4 open",
                   "split (phases 1-2 SHIPPED 2026-08-23; phase 3 open)",
                   "in progress — core landed, real-data swap-in remains"):
        mind = _mind(tmp_path / status.split()[0],
                     drafts={"bug/widgets/x.md": _prompt("Live", status=status)})
        assert "Needs lifecycle reconciliation" not in _page(mind), status


# --------------------------------------------------------------------------- #
# freshness: the page says how current it is, and hands over its own refresh
# --------------------------------------------------------------------------- #
def test_the_page_states_when_it_was_generated_without_usage_prose(tmp_path):
    mind = _mind(tmp_path, drafts={"bug/widgets/x.md": _prompt("A task")})
    c = _intake.census(mind)
    page = _intake.render_dashboard(c)
    banner = page.split("| Where | Count |")[0]
    assert f"Last updated {c['generated']}" in banner
    assert "This page is generated" not in banner
    assert "Every task the Mind is holding" not in banner


def test_redundant_refresh_prompt_is_removed(tmp_path):
    mind = _mind(tmp_path, drafts={"bug/widgets/x.md": _prompt("A task")})
    banner = _page(mind).split("| Where | Count |")[0]
    assert "Refresh this page" not in banner
    assert "lifecycle.py record" not in banner


def test_html_retains_update_button_without_redundant_refresh_prompt(tmp_path):
    mind = _mind(tmp_path, drafts={"bug/widgets/x.md": _prompt("A task")})
    c = _intake.census(mind)
    c['home'] = 'https://github.com/Example/Mind'
    html = _intake.render_dashboard_html(c)
    assert f'data-refreshed-at="{c["refreshed_at"]}"' in html
    assert '/actions/workflows/dashboard_refresh.yml' in html
    assert 'Refresh this page' not in html
    assert '<div class="fresh">' not in html


def test_no_epics_file_renders_an_empty_destination(tmp_path):
    page = _page(_mind(tmp_path, active={"one.md": _prompt("Solo task")}))
    assert "## Epics" in page and "_(no epics)_" in page


def test_html_sections_link_their_markdown_source(tmp_path):
    mind = _mind(tmp_path, registries={"epics.md": _EPICS,
                                       "repos.yaml": REPOS_YAML})
    html = _html(mind)
    for src in ("active.md", "epics.md", "planned.md"):
        assert f'/blob/main/{src}" title="Markdown version" aria-label="Markdown version"><svg' in html, src
    assert '/tree/main/draft" title="Markdown version" aria-label="Markdown version"><svg' in html
    # Redundant header links are removed; section source icons remain.
    assert '/blob/main/README.md">GitHub Page</a>' not in html


# --------------------------------------------------------------------------- #
# recent: the one section laid out by date rather than by state
# --------------------------------------------------------------------------- #
def _record(slug, date):
    return f"## {slug}\n- completed: {date}\n- summary: it shipped.\n"


def _recent_mind(root, n_records=0, month="08"):
    """A Mind with one task in each live state plus `n_records` completions."""
    return _mind(
        root,
        active={"sprocket_calibration.md": _prompt("Sprocket calibration")},
        complete={f"2026/{month}/shipped-{i:02d}.md": _record(f"shipped-{i:02d}",
                                                              f"2026-{month}-2{i % 10}")
                  for i in range(n_records)},
        registries={
            "active.md": "## sprocket-calibration\n- issued: 2026-08-19\n"
                         "- prompt: active/sprocket_calibration.md\n",
            "parked.md": "## flywheel-balance\n- parked: 2026-08-18 — deferred\n",
            "planned.md": "## gearbox-survey\n- filed: 2026-07-01\n",
        })


def test_recent_merges_every_live_state_into_one_dated_feed(tmp_path):
    """Recency is orthogonal to state, so it is the one question no other
    section on the page can answer."""
    page = _page(_recent_mind(tmp_path))
    recent = page.split("## Recent")[1]
    for slug in ("Sprocket calibration", "gearbox-survey"):
        assert slug in recent
    assert "| Date | Event | Task |" in recent


def test_shipped_work_is_not_in_the_feed(tmp_path):
    """The `complete/` ledger is a thousand records deep and ships ~200 a
    month, so including it made this a list of receipts — twenty things nobody
    can act on, on the page whose whole job is work in hand."""
    mind = _recent_mind(tmp_path, n_records=40)
    rows = _intake.census(mind)["recent"]
    assert len(rows) == 2
    assert not any("shipped" in r["title"] for r in rows)
    assert "shipped-00" not in _page(mind)


def test_the_complete_ledger_is_never_opened(tmp_path):
    """Not merely filtered out afterwards — a 20-row table of live work must
    not read a thousand records to render."""
    assert not hasattr(_intake, "completed_records")
    assert "completed" not in _intake.census(_recent_mind(tmp_path, n_records=5))


def test_recent_names_the_event_each_date_records(tmp_path):
    """A bare date says nothing; `parked` / `issued` / `filed` says what
    happened — the whole reason the registry key is the event name."""
    rows = _intake.census(_recent_mind(tmp_path))["recent"]
    assert {r["title"]: r["event"] for r in rows} == {
        "Sprocket calibration": "issued",
        "gearbox-survey": "filed",
    }


def _planned_with_draft(root, planned_date, filed_date):
    """A Mind whose planned row names a dated draft as its `prompt:`."""
    draft = _prompt("Gearbox survey").replace(
        "Status: formalised\n", f"Status: formalised\nFiled: {filed_date}\n")
    planned = "# Planned\n\n## gearbox-survey\n"
    if planned_date:
        planned += f"- filed: {planned_date}\n"
    planned += "- prompt: draft/feature/widgets/gearbox_survey.md\n"
    return _mind(root, drafts={"feature/widgets/gearbox_survey.md": draft},
                 registries={"planned.md": planned})


def test_planned_row_and_its_draft_are_one_recent_row(tmp_path):
    """`recent_events` promises one row per task. A planned row and the draft
    its `prompt:` names are one task; listing both spent three of the fifty
    feed rows on duplicates (PyAutoBrain#652)."""
    rows = _intake.census(_planned_with_draft(tmp_path, "2026-08-12",
                                              "2026-08-05"))["recent"]
    assert [(r["date"], r["path"]) for r in rows] == [
        ("2026-08-12", "planned.md#gearbox-survey")]


def test_planned_draft_pair_keeps_the_later_date(tmp_path):
    """A draft dated after its planned row is the newer event, so it is the
    one row shown; a tie keeps the planned row."""
    rows = _intake.census(_planned_with_draft(tmp_path / "later", "2026-08-05",
                                              "2026-08-12"))["recent"]
    assert [(r["date"], r["path"]) for r in rows] == [
        ("2026-08-12", "draft/feature/widgets/gearbox_survey.md")]
    rows = _intake.census(_planned_with_draft(tmp_path / "tie", "2026-08-12",
                                              "2026-08-12"))["recent"]
    assert [r["path"] for r in rows] == ["planned.md#gearbox-survey"]


def test_undated_planned_row_does_not_hide_its_draft(tmp_path):
    """An undated planned row is not in the feed, so its draft must stay."""
    rows = _intake.census(_planned_with_draft(tmp_path, "", "2026-08-05"))["recent"]
    assert [r["path"] for r in rows] == ["draft/feature/widgets/gearbox_survey.md"]


def test_recent_is_newest_first(tmp_path):
    rows = _intake.census(_recent_mind(tmp_path))["recent"]
    assert [r["date"] for r in rows] == sorted(
        (r["date"] for r in rows), reverse=True)


def test_recent_sits_after_backlog_and_before_pending_release(tmp_path):
    mind = _recent_mind(tmp_path)
    (mind / "epics.md").write_text(_EPICS, encoding="utf-8")
    page = _page(mind)
    assert page.index("## Backlog") < page.index("## Recent") < page.index("## Pending release")


def test_an_undated_task_is_absent_rather_than_sorted_to_the_bottom(tmp_path):
    """`lifecycle.py dates` is where a missing date gets reported; padding the
    feed with unknowns would bury the answer it exists to give."""
    mind = _mind(tmp_path, registries={
        "planned.md": "## gearbox-survey\n- status: planned\n"})
    assert _intake.census(mind)["recent"] == []
    assert "_(no recent activity)_" in _page(mind)


def test_recent_links_a_registry_row_to_its_own_entry_not_the_file_top(tmp_path):
    """parked.md is long enough that landing at its top is not the same as
    landing on the task."""
    page = _page(_recent_mind(tmp_path))
    assert 'href="planned.md#gearbox-survey"' in page
    assert "flywheel-balance" not in page


@pytest.mark.parametrize("headers", [
    # The prompt's `Issued:` header is its own copy of the registry date, so
    # an orphan (no row claims it) still dates rather than dropping out.
    pytest.param("Issued: 2026-08-19", id="an-in-flight-prompt-can-be-dated-by-its-own-header"),
    # An issued prompt keeps the `Filed:` it had as a draft; the later, more
    # specific event is the one the feed reports.
    pytest.param("Filed: 2026-07-01\nIssued: 2026-08-19",
                 id="issued-beats-filed-on-a-prompt-carrying-both"),
])
def test_an_in_flight_prompt_is_dated_by_its_issued_header(tmp_path, headers):
    body = _prompt("Sprocket calibration").replace(
        "Status: formalised", f"Status: formalised\n{headers}")
    rows = _intake.census(
        _mind(tmp_path, active={"sprocket_calibration.md": body}))["recent"]
    assert [(r["date"], r["event"]) for r in rows] == [("2026-08-19", "issued")]



def test_a_registry_date_beats_the_prompts_own_copy(tmp_path):
    """The registry row is the live record; the header is the fallback."""
    body = _prompt("Sprocket calibration").replace(
        "Status: formalised", "Status: formalised\nIssued: 2026-07-01")
    mind = _mind(tmp_path, active={"sprocket_calibration.md": body},
                 registries={"active.md": "## sprocket-calibration\n"
                                          "- issued: 2026-08-19\n"
                                          "- prompt: active/sprocket_calibration.md\n"})
    assert _intake.census(mind)["recent"][0]["date"] == "2026-08-19"


def test_a_date_in_another_fields_prose_does_not_count_as_a_date(tmp_path):
    """`- issue: …/1501 (issued 2026-08-19)` is the un-parseable habit the
    convention replaced — reading it back would re-legitimise it."""
    mind = _mind(tmp_path, registries={
        "planned.md": "## gearbox-survey\n"
                      "- issue: https://example.invalid/issues/1 (filed 2026-08-19)\n"})
    assert _intake.census(mind)["recent"] == []


def test_the_html_twin_carries_the_same_feed_with_real_copy_buttons(tmp_path):
    html = _intake.render_dashboard_html(_intake.census(_recent_mind(tmp_path)))
    assert "<h2>Recent" in html
    assert html.index("<h2>Backlog") < html.index("<h2>Recent") < html.index("<h2>Pending release")
    assert '<table class="recent">' in html
    assert 'data-cmd="Use the start-dev skill. active/sprocket_calibration.md"' in html


def test_a_live_row_wears_its_date_where_the_task_is(tmp_path):
    """A status line reads very differently against a row issued yesterday
    than against one issued in May, so the date rides on the row too — not
    only down in the Recent feed."""
    page = _page(_recent_mind(tmp_path))
    flight = page.split("## In flight")[1].split("## Planned")[0]
    assert "issued 2026-08-19" in flight
    assert "flywheel-balance" not in page
    assert "filed 2026-07-01" in page.split("## Planned")[1].split("## Backlog")[0]


def test_an_undated_row_gets_no_placeholder(tmp_path):
    """`lifecycle.py dates` reports the gap; the page must not invent one."""
    mind = _mind(tmp_path, active={"sprocket_calibration.md": _prompt("Sprocket")},
                 registries={"active.md": "## sprocket-calibration\n"
                                          "- prompt: active/sprocket_calibration.md\n"})
    row = _page(mind).split("## In flight")[1].split("<details>")[1]
    assert "—" not in row.split("</summary>")[0]


# --------------------------------------------------------------------------- #
# recent: fifty deep, ten on screen
# --------------------------------------------------------------------------- #
def _many(root, n):
    """A Mind whose planned.md holds `n` dated tasks, newest first by slug."""
    return _mind(root, registries={"planned.md": "".join(
        f"## task-{i:03d}\n- filed: 2026-01-01\n\n" for i in range(n))})


def test_the_feed_runs_deeper_than_the_page(tmp_path):
    """Fifty is what the feed HOLDS; ten is what it SHOWS."""
    rows = _intake.census(_many(tmp_path, 80))["recent"]
    assert len(rows) == _intake.RECENT_MAX == 50
    assert _intake.RECENT_PAGE == 10


def test_markdown_shows_one_page_then_nests_the_rest(tmp_path):
    """GitHub strips the JS the Pages twin uses, so the markdown page reveals
    with `<details>` — nested, so each tap shows the next page and leaves
    another one behind it."""
    page = _page(_many(tmp_path, 80))
    section = page.split("## Recent")[1]
    before = section.split("<details>")[0]
    assert before.count("| 2026-01-01 |") == 10
    assert section.count("<details>") == 4
    assert "… 10 more (40 left)" in section
    assert "… 10 more (10 left)" in section


def test_each_revealed_page_carries_its_own_table_header(tmp_path):
    """A markdown table cannot span an HTML block boundary — without a header
    per page the reveal is a headerless slab of pipes."""
    section = _page(_many(tmp_path, 80)).split("## Recent")[1]
    assert section.count("| Date | Event | Task |") == 5


def test_a_feed_that_fits_on_one_page_has_no_reveal(tmp_path):
    page = _page(_many(tmp_path, 6))
    section = page.split("## Recent")[1]
    assert "<details>" not in section
    assert "…" not in section
    assert "opens the next" not in section


def test_html_arrives_whole_and_the_script_folds_the_feed(tmp_path):
    """Without JavaScript the page showed ten rows and a button that did nothing.
    The rows arrive in sight and the button hidden; the script swaps that."""
    html = _intake.render_dashboard_html(_intake.census(_many(tmp_path, 80)))
    section, script = html.split("<h2>Recent")[1].split("<script>")
    assert section.count("<tr>") == section.count("<tr") == 50
    assert ('<button class="more" data-page="10" hidden>… 10 more (40 left)</button>'
            in section)
    assert "button.more[hidden]{display:none}" in html   # the theme gives it a display
    assert 'querySelectorAll("button.more[hidden]")' in script and "r.hidden=true" in script


def _prose(html: str) -> str:
    """The page minus every copy payload.

    A `data-cmd` attribute is a clipboard literal — the message a human pastes
    into a Claude chat — so it legitimately carries markdown that the page must
    NOT render. Assertions about how the page *reads* have to exclude it.
    """
    return re.sub(r'data-cmd="[^"]*"', "data-cmd=\"\"", html)


def test_recent_explanatory_blurb_is_removed(tmp_path):
    html = _prose(_intake.render_dashboard_html(_intake.census(_many(tmp_path, 80))))
    assert "<code>complete/index.md</code>" not in html
    assert "newest things to happen" not in html
    assert "`complete/index.md`" not in html


# --------------------------------------------------------------------------- #
# recent: the backlog is most of the work
# --------------------------------------------------------------------------- #
def test_a_dated_draft_is_in_the_feed(tmp_path):
    """The backlog is the largest pool of work the Mind holds, so a feed that
    skipped it saw almost none of what has been happening."""
    mind = _mind(tmp_path, drafts={
        "feature/widgets/sprocket.md":
            _prompt("Sprocket work").replace("Status: formalised",
                                             "Status: formalised\nFiled: 2026-08-20")})
    rows = _intake.census(mind)["recent"]
    assert [(r["date"], r["event"], r["title"]) for r in rows] == [
        ("2026-08-20", "filed", "Sprocket work")]
    assert rows[0]["payload"] == "Use the start-dev skill. draft/feature/widgets/sprocket.md"


def test_an_undated_draft_stays_out(tmp_path):
    mind = _mind(tmp_path, drafts={"feature/widgets/sprocket.md": _prompt("S")})
    assert _intake.census(mind)["recent"] == []


def test_an_epic_member_is_not_offered_standalone_in_the_feed(tmp_path):
    """Members are worked in order through their epic — every other pick list
    on the page excludes them, and a Recent row hands out a `/start_dev`."""
    member = _epic_prompt_body("Phase one", "jax-profiling", phase=1).replace(
        "Status: formalised", "Status: formalised\nFiled: 2026-08-20")
    mind = _mind(tmp_path, registries={"epics.md": _EPICS},
                 drafts={"feature/widgets/phase_one.md": member,
                         "feature/widgets/loose.md":
                             _prompt("Loose end").replace(
                                 "Status: formalised",
                                 "Status: formalised\nFiled: 2026-08-21")})
    assert [r["title"] for r in _intake.census(mind)["recent"]] == ["Loose end"]





# Optional thematic metadata remains useful when selecting work.
_THEMES = """# Themes

The controlled vocabulary for a prompt's `Themes:` header.

## Vocabulary

- `mge`: Multi-Gaussian Expansion profiles, and fitting with them.
- `jax-gradient`: JAX autodiff — gradient correctness and gradient-based search.
- `interferometer`: Visibility-space datasets and their fits.
- `dashboard`: The Mind dashboard and its sibling boards.
"""


def _themed(title, *themes, target="widgets", **kw):
    """A prompt carrying a `Themes:` list, in the same shape as `Repos:`."""
    body = _prompt(title, **kw).replace("Target: widgets", f"Target: {target}")
    bullets = "".join(f"- {t}\n" for t in themes)
    return body.replace("Difficulty:", f"Themes:\n{bullets}Difficulty:", 1)


def test_the_vocabulary_is_read_from_the_minds_own_markdown(tmp_path):
    """`themes.md` is the source of truth — one editable markdown list, never
    a second copy inside the renderer."""
    mind = _mind(tmp_path, registries={"themes.md": _THEMES})
    vocab = _intake.parse_themes(mind)
    assert list(vocab) == ["mge", "jax-gradient", "interferometer", "dashboard"]
    assert vocab["mge"].startswith("Multi-Gaussian")
    assert _intake.parse_themes(tmp_path / "nowhere") == {}


def test_a_prompts_theme_list_keeps_the_order_it_was_written_in(tmp_path):
    """The first bullet is the grouping key and the rest are affinity, so the
    list is a sequence — parsing must never sort or de-order it."""
    text = _themed("Ordered", "jax-gradient", "mge", "mge")
    assert _intake.parse_theme_list(text) == ["jax-gradient", "mge"]
    assert _intake.parse_list_header(text, "Themes") == ["jax-gradient", "mge",
                                                         "mge"]


def test_an_unknown_keyword_is_counted_in_hygiene(tmp_path):
    """The list must not rot into free-text tags, so a keyword `themes.md`
    does not know still groups — visibly, the way an unregistered `Epic:`
    slug does — and the page says how many prompts carry one."""
    mind = _mind(tmp_path, registries={"themes.md": _THEMES}, drafts={
        "feature/widgets/a.md": _themed("Odd one", "no-such-theme"),
        "feature/widgets/b.md": _themed("Odd two", "no-such-theme", "mge"),
    })
    c = _intake.census(mind)
    assert [r["unknown_themes"] for r in c["records"]] == [["no-such-theme"]] * 2
    page = _page(mind)
    assert "2 prompt(s) with unknown theme keyword(s)" in page
    assert "draft/feature/widgets/a.md` — unknown theme keyword(s): " \
        "no-such-theme" in page


def test_formalising_writes_themes_under_repos_and_never_waits_for_one(tmp_path):
    """Intake assigns the keywords at formalisation — but a prompt formalises
    with or without them."""
    # An organ repo, not a satellite one: the tenant firewall bars instance
    # repo names from organ code, and a made-up name would resolve to no repo
    # at all — leaving no `Repos:` block for the themes to land under.
    text = "Speed up the @PyAutoMind MGE gradient path."
    themed = _intake.analyse(text, "test", ["mge", "jax-gradient"])
    assert themed["themes"] == ["mge", "jax-gradient"]
    assert ("Repos:\n- PyAutoMind\nThemes:\n- mge\n- jax-gradient\n"
            "Difficulty:") in themed["header"]
    bare = _intake.analyse(text, "test")
    assert bare["themes"] == [] and "Themes:" not in bare["header"]
    # A pasted header block that already carries the list keeps it.
    pasted = _intake.analyse(_themed("Pasted", "mge"), "test")
    assert pasted["themes"] == ["mge"]


# --------------------------------------------------------------------------- #
# human review — the manual-only work-type (a complete task a human must check)
# --------------------------------------------------------------------------- #
def _review(title, target="widgets", priority="normal", date="2026-08-29"):
    return (f"# {title}\n\nType: human_review\nTarget: {target}\n"
            f"Difficulty: small\nAutonomy: human-required\n"
            f"Priority: {priority}\nStatus: formalised\nFiled: {date}\n\n"
            "Shipped in PR #99. Wanted eyes on it before calling it done.\n")


def test_human_review_is_never_inferred_only_declared():
    """The one work-type no classifier may reach.

    Every other type is a reading of the prose; this one is a human saying
    "my eyes are needed", which no keyword carries. Prose that talks about
    reviewing shipped work still classifies as ordinary work.
    """
    prose = ("Someone should review and assess the finished work on the "
             "widget pipeline and check it is ok before we call it done.")
    assert _intake.classify_work_type(prose)[0] != "human_review"
    assert _intake.analyse(prose, "test")["work_type"] != "human_review"
    for declaration in ("Type: human review", "Type: human-review",
                        "Type: human_review"):
        d = _intake.analyse(f"{declaration}\n\nCheck the @PyAutoMind widget "
                            "work shipped in PR #99.", "test")
        assert d["work_type"] == "human_review", declaration
        assert d["work_type_source"] == "declared"
        assert d["proposed_path"].startswith("draft/human_review/")


def test_declared_human_review_is_never_demoted_to_triage():
    """`triage/` means nobody classified this; here somebody did.

    A review's subject is shipped work whose repo may only be named in a
    completion record, so an unresolved target must not send it to triage the
    way it would an ordinary prompt.
    """
    d = _intake.analyse("Type: human review\n\nCheck last week's thing.", "test")
    assert d["work_type"] == "human_review"
    assert d["proposed_path"] == "draft/human_review/check_last_week_s_thing.md"
    assert "triage" not in d["proposed_path"]
    assert not any("No target repo resolved" in r for r in d["risks"])
    assert "start_dev" not in d["next_action"]
    # The same input WITHOUT the declaration is the ordinary triage filing.
    assert _intake.analyse("Check last week's thing.",
                           "test")["proposed_path"].startswith("draft/triage/")


def test_declaring_a_type_does_not_leak_into_the_derived_title(tmp_path):
    """A declaration that opens the input must not name the file after itself."""
    d = _intake.analyse("Type: human review. Check the widget fit quality.",
                        "test")
    assert d["title"] == "Check the widget fit quality"
    assert d["proposed_path"].endswith("check_the_widget_fit_quality.md")


def test_human_review_is_nested_in_backlog_without_becoming_a_dev_pick(tmp_path):
    """Shipped work waiting on a person is not work to pick up.

    It must not inflate the backlog count, appear in the pick lists, or sink
    into a work-type section under 140 other prompts.
    """
    mind = _mind(tmp_path, drafts={
        "feature/widgets/a.md": _prompt("Widget A", priority="high"),
        "human_review/widgets/checked.md": _review("Check the widget rollout",
                                                   priority="high")})
    c = _intake.census(mind)
    assert c["total"] == 1
    assert [r["path"] for r in c["human_review"]] == [
        "draft/human_review/widgets/checked.md"]
    assert "human_review" not in c["by_work_type"]
    assert all(r["work_type"] != "human_review" for r in c["records"])

    page = _page(mind)
    section = page.split('<a id="human-review"></a>')[1].split("<summary><b>feature</b>")[0]
    assert "Check the widget rollout" in section
    assert "Widget A" not in section
    assert "| [Backlog](#backlog) | 2 |" in page
    assert "| [Human review]" not in page
    assert page.index("## Backlog") < page.index('<a id="human-review"></a>') < page.index("## Recent")
    # The row hands out a review prompt, never a /start_dev.
    assert "Use the start-dev skill. draft/human_review" not in page
    assert "so I can sign it off" in section
    # Highest priority is a pick list; a review is not pickable work.
    assert "Check the widget rollout" not in page.split("## In flight")[0]


def test_human_review_section_renders_empty_rather_than_vanishing(tmp_path):
    """An absent section reads as "nothing to review"; so must an empty one —
    but only the section says which, so it is always drawn."""
    page = _page(_mind(tmp_path, drafts={"feature/widgets/a.md": _prompt("A")}))
    section = page.split('<a id="human-review"></a>')[1].split("<summary><b>feature</b>")[0]
    assert "_(nothing awaiting review)_" in section
    assert "nothing has been flagged, not that nothing shipped" not in section


def test_human_review_body_may_name_its_shipped_pr_without_reading_as_drift(
        tmp_path):
    """For every other prompt a merged PR in the body means the lifecycle
    stalled. For a review it is the premise."""
    mind = _mind(tmp_path, drafts={
        "human_review/widgets/checked.md": _review("Check it"),
        "feature/widgets/stalled.md": _prompt("Stalled") + "\nFix: PR #12\n"})
    drift = _intake.census(mind)["drift"]
    assert any("stalled.md" in d for d in drift)
    assert not any("human_review" in d for d in drift)


def test_human_review_appears_in_the_recent_feed_as_its_own_event(tmp_path):
    mind = _mind(tmp_path, drafts={
        "human_review/widgets/checked.md": _review("Check it")})
    row = _intake.census(mind)["recent"][0]
    assert row["event"] == "flagged for review"
    assert row["payload"].startswith("Walk me through the completed work")


def test_human_review_renders_on_the_html_twin(tmp_path):
    mind = _mind(tmp_path, drafts={
        "human_review/widgets/checked.md": _review("Check the widget rollout")})
    html = _intake.render_dashboard_html(_intake.census(mind))
    section = html.split('<details id="human-review">')[1].split("</details>")[0]
    assert "Check the widget rollout" in section
    assert "so I can sign it off" in section
    assert "Shipped work waiting on" not in section


# --------------------------------------------------------------------------- #
# the batch-status box: c["batch"], shared with the Cortex's own dashboard
# --------------------------------------------------------------------------- #
DEV_RECORD_IN_FLIGHT = """# Batch 2026-09-03 pm
- dispatched: 2026-09-03T18:00Z
- members:
  - autofit-resampling-info: draft/bug/autofit/resampling.md — glance — 3 — RUNNING
"""

DEV_RECORD_COLLECTED = """# Batch 2026-09-03 pm
- dispatched: 2026-09-03T18:00Z
- collected: 2026-09-03T20:00Z
- members:
  - autofit-resampling-info: draft/bug/autofit/resampling.md — glance — 3 — DELIVERED (Widgets#1554)
  - autonerves-colab-silence: draft/feature/autonerves/colab_silence.md — glance — 5 — MERGED
"""

DEV_RECORD_REVIEWED = """# Batch 2026-09-02 pm
- dispatched: 2026-09-02T18:00Z
- collected: 2026-09-02T20:00Z
- reviewed-at: 2026-09-02T21:00Z
- members:
  - autofit-resampling-info: draft/bug/autofit/resampling.md — glance — 3 — DELIVERED
"""


def test_in_flight_batch_reads_as_in_progress_with_no_button(tmp_path):
    mind = _mind(tmp_path, batches={"2026-09-03-pm.md": DEV_RECORD_IN_FLIGHT})
    page, html = _page(mind), _html(mind)
    # The heading names the shift's process (epic physiology-life phase 2):
    # this record's brief has no `maintenance:` block, so it is Growth.
    assert ("**Shift** (2026-09-03-pm · Growth (dev orchestrator) — "
            "1 in progress · 0 awaiting review)") in page
    assert "autofit-resampling-info" in page and "autofit-resampling-info" in html
    assert "in progress" in page
    assert "_(nothing to review yet)_" in page
    # The Shift part of the Autopilot block; a live shift leads its badge and
    # its nav card (PyAutoBrain#650). No batch block of its own.
    assert ('<details class="board-section"><summary><h2>Autopilot</h2>'
            '<span class="section-badge">LIVE · 1 in progress</span>') in html
    assert ('board-nav-count">1</span><span class="board-nav-label">Autopilot<') in html
    assert '<h3 id="shift">Shift <span class="facets">(2026-09-03-pm' in html
    assert "<h2>Batch" not in html and "## Batch" not in page
    assert 'class="verdict' not in html
    assert '<a class="go"' not in html


def test_an_old_collected_record_renders_with_no_button(tmp_path):
    """`collected:` was stamped by the retired `batch collect`; a record that
    still carries it renders its members, offers no review button or packet
    link, and the Autopilot badge still reads what is to review."""
    mind = _mind(tmp_path, batches={"2026-09-03-pm.md": DEV_RECORD_COLLECTED},
                registries={"repos.yaml": REPOS_YAML})
    page, html = _page(mind), _html(mind)
    assert "Review this batch" not in page and "Review this batch" not in html
    assert "packets/2026-09-03-pm.html" not in page + html
    assert '<a class="go"' not in html
    n = re.search(r'<span class="section-badge">(\d+) to review</span>', html)
    assert n and int(n.group(1)) >= 1
    assert (f'board-nav-count">{n.group(1)}</span><span class="board-nav-label">'
            "Autopilot<") in html


def test_a_reviewed_batch_disappears_from_the_box(tmp_path):
    mind = _mind(tmp_path, batches={"2026-09-02-pm.md": DEV_RECORD_REVIEWED})
    assert "No batch in flight." not in _page(mind)
    assert "No batch in flight." not in _html(mind)


def test_a_review_file_on_disk_closes_the_slot_without_a_reviewed_at_key(tmp_path):
    # A migrated/transcribed record can carry no `reviewed-at:` line at all —
    # the review file's existence must still close the box.
    mind = _mind(tmp_path, batches={
        "2026-09-03-pm.md": DEV_RECORD_COLLECTED,
        "reviews/2026-09-03-pm.md": "# Batch review 2026-09-03-pm\n",
    })
    assert "No batch in flight." not in _page(mind)


def test_empty_mind_omits_batch_placeholder(tmp_path):
    mind = _mind(tmp_path)
    assert "No batch in flight." not in _page(mind)
    assert "No batch in flight." not in _html(mind)


def test_batch_box_md_and_html_agree_on_slugs(tmp_path):
    mind = _mind(tmp_path, batches={"2026-09-03-pm.md": DEV_RECORD_COLLECTED},
                registries={"repos.yaml": REPOS_YAML})
    page, html = _page(mind), _html(mind)
    for slug in ("autofit-resampling-info", "autonerves-colab-silence"):
        assert slug in page and slug in html


# --------------------------------------------------------------------------- #
# the PR ledger — `library-pr:` / `workspace-pr:` / `pending-release:`
#
# The keys were written by ship_library and read by /prm for months while the
# page rendered only the free-text `status:`, so a reader on a phone could see
# that a task was "awaiting-merge" and had no way to reach the PR. The whole
# section is a LEDGER render: no `gh` call may happen here, at any input.
# --------------------------------------------------------------------------- #
PR_LEDGER_ACTIVE = """# Active

## widget-rework
- issue: https://github.com/ExampleOrg/Widgets/issues/42
- prompt: active/widget_rework.md
- status: library-shipped, awaiting-merge
- library-pr: https://github.com/ExampleOrg/Widgets/pull/7
- library-pr: https://github.com/ExampleOrg/Gadgets/pull/8
- workspace-pr: https://github.com/ExampleOrg/widgets_workspace/pull/9
"""


def test_in_flight_rows_link_every_pr_key_labelled_by_repo(tmp_path):
    mind = _mind(tmp_path,
                 active={"widget_rework.md": _prompt("Widget rework")},
                 registries={"active.md": PR_LEDGER_ACTIVE})
    flight = _page(mind).split("## In flight")[1].split("## Planned")[0]
    for label, url in (("Widgets#7", "https://github.com/ExampleOrg/Widgets/pull/7"),
                       ("Gadgets#8", "https://github.com/ExampleOrg/Gadgets/pull/8"),
                       ("widgets_workspace#9",
                        "https://github.com/ExampleOrg/widgets_workspace/pull/9")):
        assert f'<a href="{url}">{label}</a>' in flight, \
            "every *-pr: key must render as one repo-labelled link"


def test_the_older_single_line_comma_form_of_a_pr_key_still_links(tmp_path):
    """Rows written before the key was schematised must not lose their links."""
    mind = _mind(
        tmp_path,
        active={"widget_rework.md": _prompt("Widget rework")},
        registries={"active.md": (
            "# Active\n\n## widget-rework\n"
            "- prompt: active/widget_rework.md\n"
            "- status: shipped\n"
            "- library-pr: https://github.com/ExampleOrg/Widgets/pull/7, "
            "https://github.com/ExampleOrg/Gadgets/pull/8\n")})
    flight = _page(mind).split("## In flight")[1].split("## Planned")[0]
    assert "Widgets#7" in flight and "Gadgets#8" in flight


PENDING_ACTIVE = """# Active

## widget-rework
- issue: https://github.com/ExampleOrg/Widgets/issues/42
- prompt: active/widget_rework.md
- status: library-shipped, awaiting-merge
- library-pr: https://github.com/ExampleOrg/Widgets/pull/7
- pending-release: Widgets@https://github.com/ExampleOrg/Widgets/pull/7

## gadget-polish
- prompt: active/gadget_polish.md
- status: workspace-dev
- release-gate: Widgets
"""


def test_a_pending_release_badge_is_read_from_the_ledger_not_github(tmp_path):
    mind = _mind(tmp_path,
                 active={"widget_rework.md": _prompt("Widget rework"),
                         "gadget_polish.md": _prompt("Gadget polish")},
                 registries={"active.md": PENDING_ACTIVE})
    flight = _page(mind).split("## In flight")[1].split("## Planned")[0]
    assert "⏳ pending release: Widgets" in flight
    assert "⏸ waiting on Widgets's release" in flight


def test_pending_release_groups_the_prs_and_the_tasks_waiting_on_them(tmp_path):
    mind = _mind(
        tmp_path,
        active={"widget_rework.md": _prompt("Widget rework"),
                "gadget_polish.md": _prompt("Gadget polish")},
        registries={"active.md": PENDING_ACTIVE},
        complete={"2026/01/sprocket_fix.md": (
            "## sprocket-fix\n- completed: 2026-01-01\n"
            "- pending-release: Sprockets@https://github.com/ExampleOrg/Sprockets/pull/3\n"
            "\n## Original prompt\n\n"
            "- pending-release: Decoys@https://github.com/ExampleOrg/Decoys/pull/99\n")})
    section = _page(mind).split("## Pending release")[1].split("## Planned")[0]
    assert "**Widgets**" in section and "**Sprockets**" in section
    assert "[Widgets#7](https://github.com/ExampleOrg/Widgets/pull/7)" in section
    assert "Sprockets#3" in section, \
        "a complete/ record's uncleared pending-release: belongs in the section"
    assert "Decoys" not in section, \
        "the appended Original prompt is not the record's own fields"
    assert "⏸ waiting: [Gadget polish]" in section
    assert "never a live GitHub query" not in section


def test_an_empty_pending_release_section_keeps_its_destination(tmp_path):
    mind = _mind(tmp_path,
                 active={"widget_rework.md": _prompt("Widget rework")},
                 registries={"active.md": ACTIVE_MD})
    page = _page(mind)
    assert "## Pending release" in page and "nothing pending release" in page
    assert 'id="pending-release"' in _intake.render_dashboard_html(_intake.census(mind))


def test_pending_release_renders_on_the_html_page_too(tmp_path):
    mind = _mind(tmp_path,
                 active={"widget_rework.md": _prompt("Widget rework"),
                         "gadget_polish.md": _prompt("Gadget polish")},
                 registries={"active.md": PENDING_ACTIVE})
    html = _intake.render_dashboard_html(_intake.census(mind))
    assert 'id="pending-release"' in html
    assert '<a href="https://github.com/ExampleOrg/Widgets/pull/7">Widgets#7</a>' in html


def test_pending_release_lists_a_pr_once_and_counts_what_it_lists(tmp_path):
    def record(name, pr):
        return (f"## {name}\n- completed: 2026-01-01\n- pending-release: "
                f"Sprockets@https://github.com/ExampleOrg/Sprockets/pull/{pr}\n")
    mind = _mind(tmp_path, complete={
        "2026/01/one.md": record("one", 3), "2026/01/two.md": record("two", 3),
        "2026/01/three.md": record("three", 4)})
    section = _page(mind).split("## Pending release")[1]
    assert section.count("Sprockets#3]") == 1 and section.count("Sprockets#4]") == 1
    assert "`complete/2026/01/one.md`, `complete/2026/01/two.md`" in section
    html = _intake.render_dashboard_html(_intake.census(mind))
    assert html.count(">Sprockets#3</a>") == 1
    assert ('board-nav-count">2</span><span class="board-nav-label">Pending release'
            in html), "two PRs of one library are two rows, not one"


@pytest.mark.parametrize("heading, title", [
    ("Show a pixelized source + fix the", "Show a pixelized source + fix…"),
    ("Magnification at cluster scale (no meshes", "Magnification at cluster scale…"),
    ("2 slow tests in `test_refusal.py` (Wid", "2 slow tests in `test_refusal.py`…"),
    # The maintenance writer's old cut: 90 characters after its lead.
    ("Maintenance: dependency cap on `widget-toolkit` `<=1.8.0` in Widgets/pyproject.toml "
     "excludes the releas",
     "Maintenance: dependency cap on `widget-toolkit` `<=1.8.0` in Widgets/pyproject.toml "
     "excludes the releas…"),
    ("Maintenance: speed up the widget tests", "Maintenance: speed up the widget tests"),
    ("Follow-up to issue #322 and Path A", "Follow-up to issue #322 and Path A"),
    ("Turn the result cache on", "Turn the result cache on"),
    ("Noise of a bright source (S/N above 100)", "Noise of a bright source (S/N above 100)"),
])
def test_a_heading_which_was_cut_is_marked_as_cut(heading, title):
    assert _intake._title(f"# {heading}\n\nType: bug\n") == title


def test_an_unknown_theme_is_not_part_of_the_path(tmp_path):
    c = _intake.census(_mind(tmp_path))
    c["theme_flags"] = ["draft/bug/widgets/a.md — unknown theme keyword(s): x, y"]
    page = _intake.render_dashboard(c)
    assert "- `draft/bug/widgets/a.md` — unknown theme keyword(s): x, y" in page


# --------------------------------------------------------------------------- #
# the cockpit feed — state.json (board/_state.py, contract v1; PyAutoBrain#418)
#
# The third render of the one census. Its items carry the payloads the page
# already copies, and `--check` must ignore its `updated` render stamp the way
# it ignores the page's generation date — or the self-heal commits hourly.
# --------------------------------------------------------------------------- #
sys.path.insert(0, str(BRAIN_HOME / "board"))
import json  # noqa: E402

import _state  # noqa: E402


def _feed(mind: Path) -> dict:
    return json.loads(_intake.render_state(_intake.census(mind)))


def test_apply_writes_a_state_feed_that_satisfies_the_contract(tmp_path):
    mind = _mind(tmp_path, drafts={
        "feature/widgets/urgent.md": _prompt("Urgent widget", priority="high")},
        registries={"repos.yaml": REPOS_YAML})
    assert _intake.main(["--mind", str(mind), "--apply", "dashboard"]) == 0
    state = json.loads((mind / "state.json").read_text(encoding="utf-8"))
    assert _state.validate_state(state) == []
    assert (state["organ"], state["repo"]) == ("mind", "PyAutoMind")
    assert state["pages_url"] == "https://exampleorg.github.io/PyAutoMind/"
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", state["updated"])
    # a pick is waiting: yellow, and the pick carries the page's own payload
    assert state["status"] == "yellow"
    assert state["headline"] == "YELLOW — 1 picks · 0 in flight"
    pick = state["items"][-1]
    assert pick["severity"] == "info"
    assert pick["prompt"] == "Use the start-dev skill. draft/feature/widgets/urgent.md"
    assert pick["url"] == ("https://github.com/ExampleOrg/PyAutoMind/blob/main/"
                           "draft/feature/widgets/urgent.md")


def test_an_awaiting_merge_row_is_a_yellow_item_linking_its_pr(tmp_path):
    mind = _mind(tmp_path,
                 active={"widget_rework.md": _prompt("Widget rework")},
                 registries={"active.md": PR_LEDGER_ACTIVE})
    state = _feed(mind)
    assert _state.validate_state(state) == []
    assert state["status"] == "yellow"
    item = state["items"][0]
    assert item["severity"] == "yellow"
    assert item["text"].startswith("Widget rework — library-shipped, awaiting-merge")
    assert item["url"] == "https://github.com/ExampleOrg/Widgets/pull/7", \
        "the first PR is the door, not the issue"
    assert item["prompt"] == "Use the start-dev skill. active/widget_rework.md"
    # no repos.yaml: nothing to derive a Pages site from, still a valid feed
    assert state["pages_url"] == "./"


def test_an_awaiting_input_row_turns_the_feed_red(tmp_path):
    mind = _mind(tmp_path,
                 active={"widget_rework.md": _prompt("Widget rework")},
                 registries={"active.md": PR_LEDGER_ACTIVE.replace(
                     "library-shipped, awaiting-merge", "awaiting-input")})
    state = _feed(mind)
    assert state["status"] == "red"
    assert state["headline"].startswith("RED — ")
    assert state["items"][0]["severity"] == "red"


@pytest.mark.parametrize("status, severity", [
    ("awaiting-ruling", "red"),
    ("awaiting-compute-go", "red"),
    ("awaiting-review", "yellow"),
    ("PR open, CI red on a known test, awaiting the human", "yellow"),
    ("research (offline grid done, awaiting human judgement)", "yellow"),
    ("research — plan approved by the human; awaiting human close", "yellow"),
    ("awaiting review", "yellow"),
    ("awaiting a human", "yellow"),
    ("awaiting-human", "yellow"),
    ("awaiting ruling", "red"),
    ("awaiting the human's ruling", "red"),
    ("blocked on Sprockets#4", "red"),
    ("was approved, PR open", "yellow"),
    ("library-dev", None),
    ("library-dev (no PR open yet)", None),
    ("library-dev, no longer awaiting human", None),
    ("was awaiting-ruling, ruled 12-20", None),
    ("unblocked 2026-12-20", None),
    ("not blocked", None),
    ("research (offline, no claim)", None),
])
def test_every_status_which_waits_on_a_person_is_in_the_feed(tmp_path, status, severity):
    mind = _mind(tmp_path,
                 active={"widget_rework.md": _prompt("Widget rework")},
                 registries={"active.md": PR_LEDGER_ACTIVE.replace(
                     "library-shipped, awaiting-merge", status)})
    rows = [i for i in _feed(mind)["items"] if i["text"].startswith("Widget rework")]
    assert [i["severity"] for i in rows] == ([severity] if severity else [])


def test_the_feed_lists_a_pull_request_once_and_names_its_library_once(tmp_path):
    record = ("## {slug}\n- pending-release: Sprockets@https://github.com/ExampleOrg/"
              "Sprockets/pull/3\n- completed: 2026-01-02\n")
    mind = _mind(tmp_path)
    for slug in ("one", "two", "three"):
        path = mind / "complete" / "2026" / "01" / f"{slug}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(record.format(slug=slug), encoding="utf-8")
    rows = [i["text"] for i in _intake._state_items(_intake.census(mind), [])]
    assert rows == ["pending release: Sprockets#3 — one and 2 more"]


def test_pending_releases_leave_room_for_the_tasks_in_the_feed(tmp_path):
    """47 pull requests which waited for a release filled the item cap, and
    no suggested task was in the feed."""
    libs = {"Cogs": 1, "Sprockets": 16, "Widgets": 30}
    mind = _mind(
        tmp_path,
        drafts={f"feature/widgets/pick{i}.md": _prompt(f"Pick {i}", priority="high")
                for i in range(5)},
        active={f"t{i}.md": _prompt(f"Waits {i}") for i in range(6)},
        registries={
            "repos.yaml": "repos:\n  PyAutoMind:\n    github: ExampleOrg/PyAutoMind\n",
            "active.md": "# Active\n\n" + "".join(
                f"## t{i}\n- status: awaiting-input\n- prompt: active/t{i}.md\n\n"
                for i in range(6))},
        complete={f"2026/01/{lib.lower()}-{n}.md":
                  f"## {lib.lower()}-{n}\n- pending-release: {lib}@https://github.com/"
                  f"ExampleOrg/{lib}/pull/{n}\n- completed: 2026-01-02\n"
                  for lib, count in libs.items() for n in range(1, count + 1)})
    state = _feed(mind)
    assert _state.validate_state(state) == []
    texts = [i["text"] for i in state["items"]]
    assert len([t for t in texts if t.startswith("Waits ")]) == 6
    assert [t for t in texts if t.startswith("pending release")] == [
        "pending release: Cogs#1 — cogs-1",
        "pending release: Sprockets — 16 pull requests",
        "pending release: Widgets — 30 pull requests"]
    assert [t for t in texts if t.startswith("pick: ")] == [f"pick: Pick {i}" for i in range(5)]
    row = next(i for i in state["items"] if "Widgets — 30" in i["text"])
    assert row["url"] == "https://exampleorg.github.io/PyAutoMind/#pending-release"


def test_the_feed_never_drops_a_row_which_waits_on_the_human(tmp_path):
    """The item cap cut the end of the list, whatever the row said: past 20 waiting
    tasks it dropped the others, the pending releases and every suggested task."""
    mind = _mind(
        tmp_path,
        drafts={f"feature/widgets/pick{i}.md": _prompt(f"Pick {i}", priority="high")
                for i in range(5)},
        active={f"t{i}.md": _prompt(f"Waits {i}") for i in range(24)},
        registries={"active.md": "# Active\n\n" + "".join(
            f"## t{i}\n- status: {'awaiting-input' if i % 2 else 'PR open'}\n"
            f"- prompt: active/t{i}.md\n\n" for i in range(24))},
        complete={f"2026/01/w{n}.md":
                  f"## w{n}\n- pending-release: Widgets@https://github.com/ExampleOrg/"
                  f"Widgets/pull/{n}\n- completed: 2026-01-02\n" for n in range(1, 48)})
    state = _feed(mind)
    assert _state.validate_state(state) == []
    texts = [i["text"] for i in state["items"]]
    assert {t.split(" — ")[0] for t in texts if t.startswith("Waits ")} == {
        f"Waits {i}" for i in range(24)}
    assert "pending release: Widgets — 47 pull requests" in texts
    assert texts[-_intake.STATE_PICK_FLOOR:] == [
        f"pick: Pick {i}" for i in range(_intake.STATE_PICK_FLOOR)]


def test_an_empty_mind_is_a_grey_feed(tmp_path):
    state = _feed(_mind(tmp_path))
    assert _state.validate_state(state) == []
    assert state["status"] == "grey" and state["items"] == []


def test_check_is_clean_after_apply_when_only_the_clock_moved(tmp_path, monkeypatch):
    mind = _mind(tmp_path, drafts={"bug/widgets/one.md": _prompt("Bug one")})
    monkeypatch.setattr(_intake, "_now_iso", lambda: "2026-01-01T00:00:00Z")
    assert _intake.main(["--mind", str(mind), "--apply", "dashboard"]) == 0
    monkeypatch.setattr(_intake, "_now_iso", lambda: "2027-12-31T23:59:59Z")
    assert _intake.main(["--mind", str(mind), "dashboard", "--check"]) == 0
    # ...but a changed feed body is drift
    feed = mind / "state.json"
    feed.write_text(feed.read_text(encoding="utf-8").replace(
        '"status": "green"', '"status": "red"'), encoding="utf-8")
    assert _intake.main(["--mind", str(mind), "dashboard", "--check"]) == 1


def test_navigation_cards_follow_banner_and_have_existing_targets(tmp_path):
    page = _html(_mind(tmp_path, drafts={"feature/widgets/one.md": _prompt("One")}))
    assert page.index('class="hero"') < page.index('class="orchestration-panel"') < page.index('class="board-nav"')
    nav = re.search(r'<nav class="board-nav".*?</nav>', page, re.S).group()
    for target in re.findall(r'href="#([^"]+)"', nav):
        assert f'id="{target}"' in page
    assert 'board-nav-count">0</span><span class="board-nav-label">In flight' in nav


def test_start_here_summary_counts_unique_visible_tasks(tmp_path):
    mind = _mind(tmp_path, drafts={
        'feature/widgets/one.md': _prompt('One', priority='high', autonomy='safe', difficulty='small')})
    page = _html(mind)
    assert '<h2>Start here</h2><span class="section-badge">1</span>' in page



def test_seven_navigation_counts_and_nested_review(tmp_path):
    mind = _mind(tmp_path, drafts={
        "feature/widgets/one.md": _prompt("One", priority="high", unattended="ready"),
        "feature/widgets/two.md": _prompt("Two", unattended="ready"),
        "feature/widgets/phase.md": _epic_prompt_body("Phase", "unregistered", 1),
        "human_review/widgets/review.md": _review("Review shipped work"),
    }, registries={"epics.md": _EPICS, "active.md": PENDING_ACTIVE})
    c = _intake.census(mind)
    page = _intake.render_dashboard_html(c)
    nav = re.search(r'<nav class="board-nav".*?</nav>', page, re.S).group()
    counts = re.findall(r'board-nav-count">(\d+)</span><span class="board-nav-label">([^<]+)', nav)
    assert [(label, int(count)) for count, label in counts] == [
        ("Autopilot", 0), ("Start here", 2), ("Epics", len(c["epics"]) + 1),
        ("In flight", c["issued_count"]), ("Planned", 0), ("Backlog", 4),
        ("Recent", len(c["recent"])),
        ("Pending release", 0)]
    assert 'style="--nav-columns:8"' in nav
    assert "Human review" not in nav and "Parked" not in nav and "Bundles" not in nav
    backlog = page.split('<a id="backlog"></a>')[1].split('<a id="recent"></a>')[0]
    assert '<details id="human-review">' in backlog
    assert 'Review shipped work' in backlog
    assert '<h2>Human review' not in page
    assert 'Use the start-dev skill. draft/human_review' not in page


def test_empty_mind_has_seven_zero_count_destinations(tmp_path):
    c = _intake.census(_mind(tmp_path))
    page = _intake.render_dashboard_html(c)
    nav = re.search(r'<nav class="board-nav".*?</nav>', page, re.S).group()
    assert nav.count('board-nav-count">0</span>') == 8
    for target in re.findall(r'href="#([^"]+)"', nav):
        assert page.count(f'id="{target}"') == 1
    # Eight destinations, Autopilot first (PyAutoBrain#650), one block each.
    assert page.count('<details class="board-section">') == 8
    assert "nothing pending release" in page and "no epics" in page


def test_legacy_bundle_registry_and_headers_do_not_create_functionality(tmp_path):
    mind = _mind(tmp_path, drafts={
        "feature/widgets/a.md": _prompt("A") + "\nBundle: legacy\n",
        "feature/widgets/b.md": _prompt("B"),
    }, registries={"bundles.md": "# Bundles\n\n## legacy\n- members:\n  - draft/feature/widgets/a.md\n"})
    c = _intake.census(mind)
    assert "bundles" not in c
    assert all("bundle" not in r and "bundle" not in r["header"] for r in c["records"])
    assert c["total"] == 2
    for page in (_intake.render_dashboard(c), _intake.render_dashboard_html(c)):
        assert "Bundles" not in page and "start-bundle" not in page
        assert "draft/feature/widgets/a.md" in page and "draft/feature/widgets/b.md" in page


def test_epic_reports_surveys_and_reviews_are_not_backlog_work(tmp_path):
    # An epic's companions sit beside its ledger under draft/ (the epic format),
    # but they are read-only reports: the dashboard once offered 29 of them as
    # pickable prompts with "Use the start-dev skill".
    mind = _mind(tmp_path, drafts={
        "research/widgets/gizmo_epic.md": _prompt("Gizmo epic"),
        "research/widgets/gizmo_epic_report.md": "# Gizmo report\n",
        "research/widgets/gizmo_epic_surveys/01_code.md": "# Survey 01\n",
        "research/widgets/gizmo_epic_reviews/01_model_scope.md": "# Review 01\n",
        "feature/widgets/real_task.md": _prompt("A real task"),
    })
    paths = {r["path"] for r in _intake.census(mind)["records"]}
    assert paths == {"draft/research/widgets/gizmo_epic.md",
                     "draft/feature/widgets/real_task.md"}
    page = _page(mind)
    assert "Survey 01" not in page and "Review 01" not in page
    assert "Gizmo report" not in page
    assert "A real task" in page


def test_is_epic_companion_matches_only_the_epic_format_names():
    yes = ["draft/research/x/a_epic_report.md",
           "draft/research/x/a_epic_surveys/01.md",
           "draft/feature/x/a_epic_reviews/sub/02.md"]
    no = ["draft/research/x/a_epic.md", "draft/bug/x/report.md",
          "draft/research/x/surveys/01.md", "draft/research/x/epic_report_fix.md"]
    assert all(_intake.is_epic_companion(Path(p)) for p in yes)
    assert not any(_intake.is_epic_companion(Path(p)) for p in no)


# --------------------------------------------------------------------------- #
# the Homeostasis page, linked from the Shift block (PyAutoBrain#896)
# --------------------------------------------------------------------------- #
def test_shift_block_links_the_homeostasis_page_the_policy_declares(tmp_path):
    import yaml
    page = yaml.safe_load((BRAIN_HOME / "config" / "policy.yaml").read_text())["board"]["homeostasis_page"]
    c = dict(_intake.census(_mind(tmp_path)), home="https://github.com/SomeOrg/Mind")
    url = f"https://someorg.github.io/{page}"
    html, md = _intake.render_dashboard_html(c), _intake.render_dashboard(c)
    assert html.count(f'href="{url}"') == 1 and md.count(f"]({url})") == 1
    assert html.index('id="autopilot') < html.index(f'href="{url}"')
    assert url not in _intake.render_state(c)  # no new state for other boards


def test_no_homeostasis_link_without_an_owner_or_a_well_formed_address(tmp_path, monkeypatch):
    assert _intake._homeostasis_url("") == ""
    policy = tmp_path / "config" / "policy.yaml"
    policy.parent.mkdir()
    monkeypatch.setattr(_intake, "__file__", str(tmp_path / "agents/conductors/intake/_intake.py"))
    home = "https://github.com/SomeOrg/Mind"
    for text, want in (
            ("board:\n  heart_board: X\n", ""),
            ("board:\n  homeostasis_page: https://evil.test/\n", ""),
            ("board:\n  homeostasis_page: Brain/homeostasis/\n",
             "https://someorg.github.io/Brain/homeostasis/")):
        policy.write_text(text)
        assert _intake._homeostasis_url(home) == want


_LONG_EPICS = """# Epics

## widget-programme
- title: Widget programme — ten phases of widgets, their boards, and `every` tool they need
- ledger: draft/feature/widgets/ledger.md
"""


def test_backlog_line_accounts_for_every_prompt_in_the_badge(tmp_path):
    """The badge counts epic phases, which are listed under Epics, and leaves out
    the maintenance writer's prompts. The line under it must add up the same way."""
    lane = "Consequence: judge\nLane: {}\n"
    mind = _mind(tmp_path, registries={"epics.md": _LONG_EPICS}, drafts={
        "feature/widgets/one.md": _prompt("One").replace("\nBody", "Lane: ral\n\nBody"),
        "feature/widgets/two.md": _prompt("Two").replace("\nBody", "Lane: any\n\nBody"),
        "feature/widgets/phase.md": _epic_prompt_body("Phase", "widget-programme", 1),
        "maintenance/widgets/made.md": _prompt("Made").replace(
            "\nBody", lane.format("local-dev") + "Source-key: ci:widgets\n\n<!-- maint-key: ci:widgets -->\n\nBody"),
        "human_review/widgets/review.md": _review("Review shipped work"),
    })
    c = _intake.census(mind)
    badge = {i["label"]: i["count"] for i in _intake._dashboard_navigation(c)}["Backlog"]
    assert badge == 4
    line = "3 listed here · 1 under Epics. Lanes: any 2 · ral 1"
    assert f"\n{line}\n" in _intake.render_dashboard(c)
    assert f"<p>{line}</p>" in _intake.render_dashboard_html(c)


def test_epic_heading_is_its_name_and_the_full_title_is_given_once(tmp_path):
    mind = _mind(tmp_path, registries={"epics.md": _LONG_EPICS}, drafts={
        "feature/widgets/phase.md": _epic_prompt_body("Phase", "widget-programme", 1)})
    c = _intake.census(mind)
    md = _intake.render_dashboard(c)
    assert "<summary><b>Widget programme</b> — 1 queued prompt(s), in order</summary>" in md
    page = _intake.render_dashboard_html(c)
    assert "<summary>Widget programme — 1 queued prompt(s), in order</summary>" in page
    for text in (md, page):
        assert text.count("<b>Widget programme — ten phases of widgets") == 1


@pytest.mark.parametrize("title, name", [
    # No dash: the name ends at the colon.
    ("Widget pipeline formalised around PyWidget: " + "write-ups, a maturity record, " * 12,
     "Widget pipeline formalised around PyWidget"),
    # Neither: it is cut at a word.
    ("widget " * 30, " ".join(["widget"] * 12) + "…"),
    # A colon or a space in a code span or a link is not a place to cut.
    ("Use `a: b` spans in every widget: " + "words and " * 12,
     "Use `a: b` spans in every widget"),
    ("Rework of [the widget: a guide](https://example.org/guide) for each "
     + "kind of widget " * 8,
     "Rework of [the widget: a guide](https://example.org/guide) for each kind of widget kind…"),
    ("Rework `" + "one two " * 14 + "`", "Rework " + ("one two " * 10).strip() + "…"),
    # A colon near the start would leave a stub.
    ("A: " + "word " * 30, "A: " + ("word " * 17).strip() + "…"),
    # Short enough to stand as it is.
    ("Widget meshes: repeat the experiment", "Widget meshes: repeat the experiment"),
])
def test_an_epic_heading_without_a_dash_is_still_short(title, name):
    assert _intake._epic_name({"slug": "widgets", "title": title.strip()}) == name


# --------------------------------------------------------------------------- #
# a parked task whose question the human has answered
# --------------------------------------------------------------------------- #
def _parked_on_a_question(root, state="Answered", question=100, comment=200,
                          slot="2026-12-21-pm", worker="abc", answered_in="issue",
                          asked_at="", newer="", asked_by="abc"):
    """`answered_in="chat"`: the answer names no comment. `asked_at`: the
    comment the inbox entry asks in. `newer`: the section of a second question
    of the task, from a later shift."""
    issue = "https://github.com/ExampleOrg/Widgets/issues/42"
    sections = {s: "" for s in ("Open", "Deferred", "Answered", "Dropped")}
    sections[state] = (
        "### Q7. widget_rework — Which gear?\n- task: active/widget_rework.md\n"
        f"- issue: {issue}{asked_at}\n- kind: question\n- ask: Which gear?\n"
        "- options: (a) brass · (b) steel\n- shift: 2026-12-21-pm\n"
        f"- asked: 2026-12-21T15:51Z\n- worker: {asked_by}\n"
        + ("- answered: 2026-12-22T09:02Z by human (issue)\n- answer: b\n"
           + (f"- answer-comment: {issue}#issuecomment-{comment}\n"
              if answered_in == "issue" else "") if state == "Answered" else ""))
    if newer:
        sections[newer] += (
            "\n### Q9. widget_rework — Which spring?\n- task: active/widget_rework.md\n"
            f"- issue: {issue}\n- kind: question\n- ask: Which spring?\n"
            "- shift: 2026-12-29-am\n- asked: 2026-12-29T09:00Z\n- worker: def\n")
    return _mind(root, active={"widget_rework.md": _prompt("Widget rework")}, registries={
        "active.md": (f"# Active\n\n## widget-rework\n- issue: {issue}\n"
                      f"- session: shift worker {slot} ({worker}-12)\n- status: awaiting-input\n"
                      f"- question: {issue}#issuecomment-{question}\n"
                      "- prompt: active/widget_rework.md\n"),
        "questions.md": "# Questions\n\n" + "".join(
            f"## {s}\n\n{body}\n" for s, body in sections.items())})


def test_a_task_whose_question_is_answered_no_longer_waits_for_you(tmp_path):
    """The row keeps `awaiting-input` until a shift resumes the task, so the
    page asked the human for answers they had given weeks before, in red, beside
    `0 questions`."""
    mind = _parked_on_a_question(tmp_path)
    for page in (_page(mind), _html(mind)):
        flight = page.split("In flight</h2>" if "<html" in page else "## In flight")[1]
        assert "answered 2026-12-22 (Q7), ready to resume" in flight
        assert "awaiting-input" not in flight and "✋" not in flight
        assert "for you" not in flight.split("Planned")[0]
    c = _intake.census(mind)
    assert _intake._flight_waiting(c) == ("", "")
    assert _intake._state_status(c, []) != "red"


def test_a_worker_id_of_another_kind_does_not_say_that_the_task_parked_again(tmp_path):
    """The inbox names a Codex worker by its thread, the row by its session."""
    c = _intake.census(_parked_on_a_question(
        tmp_path, worker="01a20c95", asked_by="codex:996ec11541bd"))
    assert c["in_flight"][0]["status"] == "answered 2026-12-22 (Q7), ready to resume"


@pytest.mark.parametrize("asked_at", ["", "#issuecomment-100"])
def test_an_answer_in_chat_which_names_no_comment_still_releases(tmp_path, asked_at):
    c = _intake.census(_parked_on_a_question(tmp_path, answered_in="chat", asked_at=asked_at))
    assert c["in_flight"][0]["status"] == "answered 2026-12-22 (Q7), ready to resume"


@pytest.mark.parametrize("case", [
    {"state": "Open"}, {"state": "Deferred"}, {"state": "Dropped"},
    {"question": 300},                 # parked again, after the answer
    {"slot": "2026-12-29-am"},         # another shift's park, not in the inbox
    # parked again, after an answer in chat, which names no comment
    {"question": 300, "answered_in": "chat", "asked_at": "#issuecomment-100"},
    {"question": 300, "answered_in": "chat", "worker": "def"},
    {"newer": "Open"}, {"newer": "Deferred"},   # the row names the older shift
])
def test_a_task_which_still_has_a_question_keeps_waiting(tmp_path, case):
    c = _intake.census(_parked_on_a_question(tmp_path, **case))
    assert c["in_flight"][0]["status"] == "awaiting-input"
    assert _intake._flight_waiting(c) == ("red", "1 waits for you")


# --------------------------------------------------------------------------- #
# cloud shifts: a state file while they run, a record with no `- dispatched:`
# --------------------------------------------------------------------------- #
LAPTOP_SHIFT = "# Batch 2026-12-23 am\n- dispatched: 2026-12-23T10:39Z\n- review-at: 2026-12-23T12:30Z\n"


def _cloud_mind(root, monkeypatch, today="2026-12-30", close=False, before=LAPTOP_SHIFT,
                outcome="done"):
    """A Mind whose latest shift is a cloud one, written by the shift's own
    code, so its state file and record cannot drift from what is read here."""
    monkeypatch.syspath_prepend(str(BRAIN_HOME / "agents" / "physiology"))
    import datetime as dt

    import _cloud_shift as cs
    at = dt.datetime(2026, 12, 30, 14, 0, tzinfo=dt.timezone.utc)
    later = at + dt.timedelta(minutes=30)
    state = cs.plan(slot="2026-12-30-pm", now=at, minutes=180, workers=4, words="Go.",
                    shares={"growth": 75, "homeostasis": 25}, heart="GREEN",
                    repos={"growth": ["alpha", "beta"], "homeostasis": ["gamma"]})
    for name, repo in (("gears", "alpha"), ("springs", "beta")):
        cs.start(state, at, name=name, process="growth", task=f"Fix the {name}",
                 minutes=60, repos=[repo])
    cs.end(state, later, name="gears", outcome=outcome)
    if close:
        cs.end(state, later, name="springs", outcome="done")
        cs.close(state, later, {"trees": {}})
    mind = _mind(root, batches={"2026-12-23-am.md": before, **(
        {"2026-12-30-pm.md": cs.record(state, [])} if close else {})})
    cs.save(mind, state, later)
    monkeypatch.setattr(_intake, "_now_iso", lambda: f"{today}T15:00:00Z")
    return mind


def test_a_running_cloud_shift_is_shown_as_the_shift_which_runs(tmp_path, monkeypatch):
    """The page read records alone, so while a cloud shift ran it said that the
    last shift was the laptop's, days before, and closed."""
    mind = _cloud_mind(tmp_path, monkeypatch)
    page, html = _page(mind), _html(mind)
    assert ("**Shift** (2026-12-30-pm · Growth (dev orchestrator) 75% · Homeostasis "
            "(maintenance orchestrator) 25% — 1 in progress · 1 awaiting review)") in page
    assert "LIVE · cloud shift · ends 2026-12-30 17:00 UTC" in page
    assert "- `springs` — in progress — Fix the springs" in page
    assert "- `gears` — awaiting review — Fix the gears" in page
    assert '<span class="section-badge">LIVE · 1 in progress</span>' in html
    assert "2026-12-23-am" not in page + html


def _shift_holds(tmp_path, monkeypatch, task, outcome=None):
    """The census of a Mind with three drafts ready to start, and a cloud shift one of
    whose workers has `task` (ended with `outcome`, when given)."""
    mind = _cloud_mind(tmp_path, monkeypatch)
    path = mind / "batches" / "autonomic" / "2026-12-30-pm.json"
    state = json.loads(path.read_text())
    state["workers"] = [{**state["workers"][0], "task": task, "outcome": outcome or "",
                         "ended": state["workers"][0]["ended"] if outcome else None}]
    path.write_text(json.dumps(state))
    for rel in ("bug/alpha/gears_slip", "bug/beta/gears_slip", "bug/alpha/springs_rust"):
        draft = mind / "draft" / f"{rel}.md"
        draft.parent.mkdir(parents=True, exist_ok=True)
        draft.write_text(f"# {rel}\n\nType: bug\nTarget: alpha\nPriority: high\nStatus: draft\n"
                         "Filed: 2026-12-29\nUnattended: ready\nLane: any\n\nBody.\n")
    return _intake.census(mind)


@pytest.mark.parametrize("task, outcome, held, reads", [
    ("draft/bug/alpha: gears_slip, springs_rust", None,
     ["alpha/gears_slip", "alpha/springs_rust"], "in progress"),
    ("Goal 1; then draft/bug/beta/gears_slip.md", None, ["beta/gears_slip"], "in progress"),
    ("draft/bug/alpha/springs_rust.md", "partial", ["alpha/springs_rust"], "awaiting review"),
    ("draft/bug/alpha/springs_rust.md", "blocked", [], ""),
    ("gears_slip", None, [], ""),           # two drafts have the name: neither is guessed
    ("Review of the springs", None, [], ""),
    ("springs_rust", None, ["alpha/springs_rust"], "in progress"),
    ("draft/bug/alpha/springs_rust, then CI.", None, ["alpha/springs_rust"], "in progress"),
    # A folder is a whole name, and a draft of the same name elsewhere is another draft.
    ("draft/bug/alpha_two/gears_slip.md", None, [], ""),
    ("draft/bug/alpha_two: gears_slip", None, [], ""),
    ("draft/bug/gamma/springs_rust.md", None, [], ""),
])
def test_a_draft_which_a_running_cloud_shift_has_is_not_offered_as_work_to_start(
        tmp_path, monkeypatch, task, outcome, held, reads):
    """The page listed the drafts a shift was working on under Start here, with a button
    that starts them a second time. They stay in the Backlog, and say who has them."""
    c = _shift_holds(tmp_path, monkeypatch, task, outcome)
    held = {f"draft/bug/{h}.md" for h in held}
    assert set(c["in_shift"]) == held
    offered = {r["path"] for r in _intake._start_here_picks(c)}
    assert offered == {r["path"] for r in c["records"]} - held
    md, html = _intake.render_dashboard(c), _intake.render_dashboard_html(c)
    mark = f"🔧 {reads} in cloud shift 2026-12-30-pm"
    # Once in the Backlog and once in Recent, on each page.
    assert md.count(f"{mark}</summary>") + md.count(f"{mark} |") == 2 * len(held)
    assert html.count(f"{mark}</span>") == 2 * len(held)
    for path in held:   # no button starts it, wherever its row stands
        assert f"Use the start-dev skill. {path}" not in md + html
        assert f"Where does `{path}` stand? It is {reads}" in md
        assert f"Where does `{path}` stand? It is {reads}" in html
    assert {i["prompt"].split()[-1] for i in _intake._state_items(c, _intake._start_here_picks(c))
            if i["text"].startswith("pick: ")} == offered


def test_a_closed_cloud_shift_holds_no_draft(tmp_path, monkeypatch):
    c = _shift_holds(tmp_path, monkeypatch, "draft/bug/alpha/springs_rust.md")
    path = tmp_path / "batches" / "autonomic" / "2026-12-30-pm.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), "closed": "2026-12-30T15:00:00Z"}))
    assert c["in_shift"] and not _intake.census(tmp_path)["in_shift"]


@pytest.mark.parametrize("outcome, reads", [
    ("done", "awaiting review — Fix"), ("partial", "awaiting review — Fix"),
    ("killed", "not delivered — killed: Fix"), ("blocked", "not delivered — blocked: Fix"),
    ("obsolete", "not delivered — obsolete: Fix")])
def test_a_cloud_worker_which_delivered_nothing_does_not_wait_for_review(
        tmp_path, monkeypatch, outcome, reads):
    page = _page(_cloud_mind(tmp_path, monkeypatch, outcome=outcome))
    assert f"- `gears` — {reads} the gears" in page
    assert f"1 in progress · {int('awaiting' in reads)} awaiting review" in page


def test_a_cloud_shift_which_ended_is_the_last_shift(tmp_path, monkeypatch):
    mind = _cloud_mind(tmp_path, monkeypatch, close=True)
    for page in (_page(mind), _html(mind)):
        assert "(last shift 2026-12-30-pm — ended)" in page
        assert "LIVE" not in page and "2026-12-23-am" not in page


def test_a_cloud_shift_whose_session_was_lost_does_not_read_as_live_for_ever(
        tmp_path, monkeypatch):
    mind = _cloud_mind(tmp_path, monkeypatch, today="2026-12-31")
    page = _page(mind)
    assert "(last shift 2026-12-30-pm — not closed)" in page and "LIVE" not in page


def test_a_later_cloud_shift_does_not_hide_a_shift_which_waits_for_review(
        tmp_path, monkeypatch):
    waits = LAPTOP_SHIFT + "- members:\n  - cogs: draft/bug/w/cogs.md — glance — 3 — DELIVERED\n"
    mind = _cloud_mind(tmp_path, monkeypatch, close=True, before=waits)
    page = _page(mind)
    assert "**Shift** (2026-12-23-am" in page and "_1 to review_" in page


@pytest.mark.parametrize("later", ["", *(
    f"- members:\n  - cogs: draft/bug/w/cogs.md — glance — 3 — {outcome}\n"
    for outcome in ("DELIVERED", "CARRIED to the next batch"))])
def test_a_later_shift_which_has_stopped_does_not_hide_a_running_cloud_shift(
        tmp_path, monkeypatch, later):
    """The latest dispatch won, so a laptop shift which came and went while a
    cloud shift ran made the page say "last shift … closed" of a live one."""
    mind = _cloud_mind(tmp_path, monkeypatch,
                       before=LAPTOP_SHIFT.replace("2026-12-23T10:39Z", "2026-12-30T15:00Z") + later)
    page = _page(mind)
    assert "**Shift** (2026-12-30-pm" in page and "LIVE · cloud shift" in page


def test_a_later_shift_which_runs_is_shown_before_a_running_cloud_shift(tmp_path, monkeypatch):
    mind = _cloud_mind(tmp_path, monkeypatch, before=LAPTOP_SHIFT.replace(
        "2026-12-23T10:39Z", "2026-12-30T15:00Z") + "- live: LIVE · 1 worker\n")
    assert "**Shift** (2026-12-23-am" in _page(mind)


@pytest.mark.parametrize("text", [
    "{broken", "[" * 100_000 + "]" * 100_000, "[]", '{"slot": ["2026-12-30-pm"]}',
    *('{"slot": "2026-12-30-pm", "started": "2026-12-30T14:00:00Z", '
      '"review-at": "2026-12-30T17:00:00Z", %s}' % wrong for wrong in (
          '"workers": ["gears"]', '"workers": {"gears": {}}', '"workers": 3',
          '"processes": ["growth"]', '"processes": {"growth": 75}')),
])
def test_an_unreadable_cloud_shift_file_does_not_stop_the_page(tmp_path, monkeypatch, text):
    """Not JSON, or JSON of another shape: both are left out."""
    monkeypatch.setattr(_intake, "_now_iso", lambda: "2026-12-30T15:00:00Z")
    mind = _mind(tmp_path, batches={"2026-12-23-am.md": LAPTOP_SHIFT,
                                    "autonomic/2026-12-30-pm.json": text})
    assert "last shift 2026-12-23-am — closed, nothing to review" in _page(mind)


# --------------------------------------------------------------------------- #
# a draft which a registry row holds back
# --------------------------------------------------------------------------- #
def test_a_draft_parked_or_blocked_in_a_registry_is_marked_and_is_no_pick(tmp_path):
    """`parked.md` keeps a task the human deferred, and its prompt may still be
    a draft that says nothing of it: the Backlog offered it like any other, and
    Highest priority counted it."""
    drafts = {f"feature/widgets/{n}.md": _prompt(t, priority="high", unattended="ready")
              for n, t in (("a", "Deferred design"), ("b", "Waits for demand"),
                           ("c", "Gate is gone"), ("d", "Free to start"))}
    mind = _mind(tmp_path, drafts=drafts, registries={
        "parked.md": ("# Parked\n\n## deferred-design\n"
                      "- prompt: draft/feature/widgets/a.md\n"
                      "- parked: 2026-08-18 — human-confirmed deferral\n"),
        "planned.md": ("# Planned\n\n## waits-for-demand\n- status: planned\n"
                       "- prompt: draft/feature/widgets/b.md\n"
                       "- blocked-by: (1) demand for remote access\n\n"
                       "## gate-is-gone\n- status: planned\n"
                       "- prompt: draft/feature/widgets/c.md\n- blocked-by: none\n"
                       "\n## no-gate\n- prompt: draft/feature/widgets/d.md\n"),
    })
    c = _intake.census(mind)
    assert {r["title"] for r in _intake._start_here_picks(c)} == {"Gate is gone", "Free to start"}
    for page, backlog in ((_page(mind), "## Backlog"), (_html(mind), ">Backlog")):
        start = page.split("Highest priority")[1].split("Epics</h2>" if "<html" in page
                                                        else "## Epics")[0]
        assert "Free to start" in start and "Gate is gone" in start
        assert "Deferred design" not in start and "Waits for demand" not in start
        rows = page.split(backlog)[-1]
        assert rows.count("⏸ parked since 2026-08-18") == 1
        assert rows.count("⏸ waits for: (1) demand for remote access") == 1
        assert rows.count("⏸") == 2


@pytest.mark.parametrize("value, held", [
    ("none — gears-rework shipped (Widgets PR #194 merged 2026-07-22; complete/2026/07/x.md)", False),
    ("none — shipped 2026-07-22", False),
    ("none - Widgets#3 merged", False),
    ("none — gears-rework shipped, but wait for Widgets#4", True),
    ("none — gears-rework has not shipped", True),
    ("none — a human decision", True),
    ("gears-rework shipped its first half", True),
])
def test_a_registry_row_whose_gate_shipped_holds_nothing(tmp_path, value, held):
    mind = _mind(tmp_path, drafts={"feature/widgets/a.md": _prompt("Springs")}, registries={
        "planned.md": ("# Planned\n\n## springs\n- prompt: draft/feature/widgets/a.md\n"
                       f"- blocked-by: {value}\n")})
    assert bool(_intake.census(mind)["records"][0]["blocked"]) is held
