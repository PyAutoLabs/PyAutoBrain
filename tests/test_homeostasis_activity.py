"""The published Homeostasis page says only what the shift records prove
(PyAutoBrain#892). Placeholder repos and records only; nothing reads GitHub."""

import datetime as dt
import json
import re
import sys
from pathlib import Path

import pytest

BRAIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BRAIN / "board"))
import _homeostasis_activity as A  # noqa: E402
import _theme  # noqa: E402

NOW = dt.datetime(2026, 12, 21, 16, 0, tzinfo=dt.timezone.utc)
GH = "https://github.com/o"
BOARDS = {"brain": "https://o.github.io/PyAutoBrain/", "heart": "https://o.github.io/PyAutoHeart/"}
BLOB = GH + "/PyAutoMind/blob/main/draft/maintenance/ws_test/"


def record(slot="2026-12-20-pm", *, start="2026-12-20T14:00Z", end="2026-12-20T16:00Z",
           live="closed at review-at — the digest is below", digest=True, combined=True,
           rows=None, skipped=3, listed=3, extra="", shadow=False):
    """A shift record with one maintenance PR, one verdict and one unstarted task."""
    maint = """      - maintenance:
        - sources: census
        - cap: glance 5, judge 3
        - tiers: glance, judge
"""
    names = ["maint_no_run_ws_test_graphical_ep_py", "maint_timing_unit_pylib_test_mass",
             "maint_config_ws_test_general_yaml"]
    tasks = "".join(f"        - draft/maintenance/ws_test/{n}.md\n" for n in names)
    if combined:
        brief = ("  - processes:\n    - growth:\n      - share: 70\n      - tasks:\n"
                 "        - draft/feature/lib/grow.md\n    - homeostasis:\n      - share: 30\n"
                 f"      - tasks:\n{tasks}{maint}")
    else:
        brief = ("  - tasks:\n" + tasks + maint).replace("\n      ", "\n  ").replace(
            "\n    - ", "\n    - ").replace("  - tasks:\n        ", "  - tasks:\n    ").replace(
            "\n  - tiers", "\n    - tiers").replace("        - ", "    - ")
    text = (f"# Batch {slot}\n- dispatched: {start}\n- review-at: {end}\n"
            f"- issue: {GH}/PyAutoMind/issues/9\n- live: {live}\n- review-minutes-actual: 15\n"
            f"- brief:\n{'  - shadow: yes' + chr(10) if shadow else ''}{brief}"
            f"  - review-minutes: 45\n\n## Maintenance\n\n### Skipped by the writer ({skipped})\n\n"
            + "".join(f"- key:{i} (census): deferred — judge cap 3 reached; next run\n"
                      for i in range(listed)) + "\n### Passed over (0)\n")
    if not digest:
        return text
    if rows is None:
        rows = (f"| | **Merge: your /prm** | | | |\n"
                f"| 1 | [Grow](https://github.com/o/m/blob/x/active/grow.md) | glance | "
                f"[lib#1]({GH}/lib/pull/1) | — |\n"
                f"| 2 | [EP \\| parked]({BLOB}{names[0]}.md) | judge | [ws_test#2]({GH}/ws_test/pull/2) "
                "| tier judge |\n| | **Blocked or not started** | | | |\n"
                f"| 3 | {names[2]} | — | — | 9 min would exceed the budget |\n"
                f"| | **Done** | | | |\n| 4 | [slow]({BLOB}{names[1]}.md) | judge | "
                f"[lib#3]({GH}/lib/issues/3) | Verdict posted |\n")
    return text + f"""
## Digest

### Review table
3 rows

| # | Task | Tier | Work | Note |
|---|---|---|---|---|
{rows}
### Proof packets
#### grow — {GH}/lib/pull/1
- claim: a growth claim

#### {names[0]} — {GH}/ws_test/pull/2
- claim: `graphical/ep` runs again; log in /home/someone/private/run.log <script>x</script>
- before/after: SECRET-DETAIL skipped → passed
- witness: SECRET-DETAIL

### Counters
- tokens: 900000 of 5000000 (close-outs 1)
- review-minutes-forecast: 40

### Process: Growth (dev orchestrator) — share 70%
- picks: 1 (grow)
- tokens: 800000

### Process: Homeostasis (maintenance orchestrator) — share 30%
- picks: 2 ({names[0]}, {names[1]})
- sessions: 2
- tokens: 100000
- review-minutes-forecast: 18 of the shift's 45
- ceilings: tokens 1000000, sessions 9, merges 1 — spent: tokens 100000

{extra}
"""


def mind(tmp_path, **records):
    folder = tmp_path / "PyAutoMind" / "batches"
    folder.mkdir(parents=True, exist_ok=True)
    for name, text in records.items():
        (folder / (name.lstrip("_").replace("_", "-") + ".md")).write_text(text)
    return folder.parent


def github(states):
    def read(endpoint):
        state = states.get(endpoint)
        if state == "merged":
            return {"state": "closed", "pull_request": {"merged_at": "2026-12-20T17:00:00Z"}}
        return {"state": state} if state else None
    return read


OPEN = github({"repos/o/ws_test/issues/2": "open", "repos/o/lib/issues/1": "open"})
MERGED = github({"repos/o/ws_test/issues/2": "merged"})


def render(data, tmp_path):
    out = tmp_path / "_site"
    A.write(data, out, _theme, org="o", repo="PyAutoBrain", boards=BOARDS,
            address="PyAutoBrain/homeostasis/")
    page = out / "homeostasis"
    return page, (page / "index.html").read_text(), json.loads((page / "activity.json").read_text())


def words(page):
    body = page.split("</header>", 1)[1].split("<script>", 1)[0]
    return " ".join(re.sub(r"<[^>]+>", " ", body).split())


def test_combined_shift_shows_only_maintenance_and_leads_with_the_decision(tmp_path):
    data = A.build(mind(tmp_path, _2026_12_20_pm=record()), OPEN, NOW)
    page, index, feed = render(data, tmp_path)
    text = words(index)
    assert "One change needs your review" in text and "ws_test#2" in text
    assert "Skipped script: graphical ep" in text
    assert "lib#1" not in index and "growth claim" not in index and "800,000" not in index
    assert "100,000 of 1,000,000 allowed (10%)" in text
    assert "15 min for everything in the shared shift" in text and "18 min" in text
    assert "Did not start: 9 min would exceed the budget" in text
    assert "3 findings were put off, because one shift may file only 3" in text
    assert "no later health check" in text.lower()
    assert feed["schema_version"] == 1 and feed["decisions"] == 1 and feed["running"] is None
    assert feed["latest"]["outcomes"] == {"review": 1, "waiting": 1, "looked-into": 1}
    assert index.index('id="decisions"') < index.index('id="latest"') < index.index('id="history"')


def test_merge_state_comes_from_github_and_unread_is_never_settled(tmp_path):
    m = mind(tmp_path, _2026_12_20_pm=record())
    data = A.build(m, MERGED, NOW)
    assert A.lead(data)[0] == "Nothing needs you"
    assert data["latest"]["tasks"][0]["now"] == "merged"
    data = A.build(m, lambda endpoint: None, NOW)
    assert A.lead(data)[0] == "Some items could not be checked"
    text = words(render(data, tmp_path)[1])
    assert "Nothing needs you" not in text and "current state not checked" in text


def test_only_the_claim_is_published_and_it_is_escaped(tmp_path):
    data = A.build(mind(tmp_path, _2026_12_20_pm=record()), OPEN, NOW)
    page, _index, _feed = render(data, tmp_path)
    for f in page.rglob("*.*"):
        text = f.read_text()
        assert "SECRET-DETAIL" not in text and "/home/someone" not in text
        assert "<script>x" not in text
    assert "graphical/ep runs again" in (page / "shifts" / "2026-12-20-pm.html").read_text()


LIVE = ("LIVE · 3 running, 7 finished · tokens 5 of 9 · review-at x (as of {}) — status: "
        + GH + "/PyAutoMind/issues/9#issuecomment-1")


def running(as_of, end="2026-12-21T18:00Z"):
    return record("2026-12-21-pm", start="2026-12-21T15:00Z", end=end, digest=False,
                  live=LIVE.format(as_of))


def test_running_shift_sits_above_the_last_completed_one(tmp_path):
    data = A.build(mind(tmp_path, _2026_12_20_pm=record(),
                        _2026_12_21_pm=running("2026-12-21T15:50:00Z")), OPEN, NOW)
    _page, index, feed = render(data, tmp_path)
    text = words(index)
    assert "A shift is running" in text and "3 running, 7 finished" in text
    assert "Three maintenance tasks selected. Across the whole shared shift" in text
    # The browser drops the badge an hour after the last sign of life.
    assert 'data-live-until="2026-12-21T16:50:00Z"' in index
    assert feed["running"]["as_of"] == "2026-12-21T15:50:00Z"
    assert feed["latest"]["slot"] == "2026-12-20-pm" and "One change needs your review" in text


@pytest.mark.parametrize("as_of, end, state", [
    ("2026-12-21T14:30:00Z", "2026-12-21T18:00Z", "unconfirmed"),  # quiet for too long
    ("2026-12-21T15:55:00Z", "2026-12-21T15:58Z", "unconfirmed"),  # past its end
    ("2026-12-21T19:00:00Z", "2026-12-21T20:00Z", "unconfirmed"),  # stamped in the future
    ("never", "2026-12-21T18:00Z", "unconfirmed"),
    ("2026-12-19T10:00:00Z", "2026-12-19T12:00Z", "unfinished"),
])
def test_no_live_badge_without_a_recent_sign_of_life(tmp_path, as_of, end, state):
    data = A.build(mind(tmp_path, _2026_12_21_pm=running(as_of, end)), OPEN, NOW)
    assert data["shifts"][0]["state"] == state
    index = render(data, tmp_path)[1]
    assert "A shift is running" not in index and 'data-live="yes"' not in index


def test_live_badge_never_outlives_the_planned_end(tmp_path):
    data = A.build(mind(tmp_path, _2026_12_21_pm=running(
        "2026-12-21T15:55:00Z", "2026-12-21T16:10Z")), OPEN, NOW)
    assert 'data-live-until="2026-12-21T16:10:00Z"' in render(data, tmp_path)[1]


def test_early_close_and_repeated_deferrals(tmp_path):
    early = "closed early at 2026-12-20T14:45:00Z — the digest is below"
    data = A.build(mind(tmp_path, _2026_12_20_pm=record(live=early),
                        _2026_12_19_pm=record("2026-12-19-pm", start="2026-12-19T14:00Z",
                                              end="2026-12-19T16:00Z", skipped=2, listed=2)),
                   OPEN, NOW)
    text = words(render(data, tmp_path)[1])
    assert "45 min" in text and "(finished early)" in text
    assert "2 of them were put off in all of the last 2 shifts" in text


def test_cut_deferral_list_is_unknown_not_low(tmp_path):
    data = A.build(mind(tmp_path, _2026_12_20_pm=record(skipped=180, listed=3)), OPEN, NOW)
    assert data["latest"]["deferred"] is None and data["repeated"] is None
    assert "does not list the findings" in words(render(data, tmp_path)[1])


def test_practice_run_is_listed_but_never_the_last_shift(tmp_path):
    data = A.build(mind(tmp_path, _2026_12_20_pm=record(shadow=True)), OPEN, NOW)
    page, index, feed = render(data, tmp_path)
    assert data["latest"] is None and "No completed shift yet" in words(index)
    assert feed["shifts"][0]["state"] == "practice"
    assert (page / "shifts" / "2026-12-20-pm.html").is_file()


def test_growth_only_records_are_not_maintenance_shifts(tmp_path):
    text = "# Batch x\n- dispatched: 2026-12-20T14:00Z\n- brief:\n  - tasks:\n    - draft/a.md\n"
    assert A.build(mind(tmp_path, _2026_12_20_pm=text), OPEN, NOW)["shifts"] == []


def test_merged_row_under_another_name_is_joined_by_its_pull_request(tmp_path):
    rows = (f"| | **Done** | | | |\n| 1 | [EP]({GH}/m/blob/x/complete/other-name.md) | judge | "
            f"[ws_test#2]({GH}/ws_test/pull/2) | Merged |\n")
    data = A.build(mind(tmp_path, _2026_12_20_pm=record(rows=rows)), OPEN, NOW)
    now = {t["task"]: t["now"] for t in data["latest"]["tasks"]}
    assert now["maint_no_run_ws_test_graphical_ep_py"] == "merged"
    # The others have no row: said so, and no all-clear is drawn from it.
    assert now["maint_timing_unit_pylib_test_mass"] == "unreported"
    assert A.lead(data)[0] == "No open decision found"


def test_late_pull_request_reaches_the_review_list(tmp_path):
    name = "maint_no_run_ws_test_graphical_ep_py"
    rows = f"| | **Still running** | | | |\n| 1 | [EP]({BLOB}{name}.md) | judge | — | x |\n"
    extra = f"### Late arrivals\n- late: {name} — {GH}/ws_test/pull/2 (after review-at)\n"
    data = A.build(mind(tmp_path, _2026_12_20_pm=record(rows=rows, extra=extra)), OPEN, NOW)
    assert [t["task"] for t in data["decisions"]] == [name]


def test_one_bad_record_is_named_and_blocks_the_all_clear(tmp_path):
    m = mind(tmp_path, _2026_12_20_pm=record())
    (m / "batches" / "2026-12-18-pm.md").write_bytes(b"\xff\xfe broken")
    data = A.build(m, MERGED, NOW)
    assert data["unread"] == ["2026-12-18-pm"] and data["latest"]
    index = render(data, tmp_path)[1]
    assert "Nothing needs you" not in index and "2026-12-18-pm" in index


def test_missing_mind_publishes_an_unread_page_not_an_empty_one(tmp_path):
    data = A.collect(tmp_path / "absent", OPEN, NOW)
    page, index, feed = render(data, tmp_path)
    assert "could not be read" in index and "Nothing needs you" not in index
    assert "Last updated unavailable" in index
    assert feed["status"] == "unread" and feed["decisions"] is None
    assert not (page / "archive.html").exists()


def test_every_local_link_resolves_and_the_archive_lists_every_shift(tmp_path):
    many = {f"_2026_12_{d:02d}_pm": record(f"2026-12-{d:02d}-pm", start=f"2026-12-{d:02d}T14:00Z",
                                           end=f"2026-12-{d:02d}T16:00Z") for d in range(1, 13)}
    page, index, feed = render(A.build(mind(tmp_path, **many), OPEN, NOW), tmp_path)
    assert index.count('<tr><td><a href="shifts/') == A.RECENT and len(feed["shifts"]) == 12
    assert (page / "archive.html").read_text().count('<tr><td><a href="shifts/') == 12
    for f in page.rglob("*.html"):
        for href in re.findall(r'href="([^"#]+)', f.read_text().split("<script>")[0]):
            if not href.startswith("https://") and href != "../":
                assert (f.parent / href).is_file(), (f.name, href)


@pytest.mark.parametrize("address", ["PyAutoBrain/", "PyAutoBrain/../x/", "homeostasis"])
def test_address_must_name_a_folder(tmp_path, address):
    with pytest.raises(ValueError):
        A.write({"error": "x", "generated": NOW}, tmp_path, _theme, org="o", repo="r",
                boards=BOARDS, address=address)


@pytest.mark.parametrize("task, repo, title", [
    ("maint_no_run_ws_test_graphical_ep_py", "ws_test", "Skipped script: graphical ep"),
    ("maint_slow_unit_pyautolib_test_point", "autolib", "Slow test: test point"),
    ("maint_ci_organ_pages_0a1b2c3d", "organ", "Failing workflow: pages"),
    ("unknown_task", "", "unknown task"),
])
def test_plain_titles(task, repo, title):
    assert A.plain_title(task, repo) == title


def test_standalone_shift_owns_its_whole_record(tmp_path):
    """A maintenance-only record has no process section; its counters are its own."""
    text = record(combined=False).partition("### Process: Growth")[0]
    path = tmp_path / "2026-12-20-pm.md"
    path.write_text(text)
    shift = A.read_shift(path)
    assert shift and not shift["combined"]
    assert shift["tokens"] == 900000 and shift["token_limit"] == 5000000


def test_brain_board_and_policy_share_one_address():
    import yaml
    import _homeostasis as H
    address = yaml.safe_load((BRAIN / "config" / "policy.yaml").read_text())["board"]["homeostasis_page"]
    html = "\n".join(H.render_html(None, str, lambda *a: "", str, page="https://o.github.io/" + address))
    assert f'href="https://o.github.io/{address}"' in html
