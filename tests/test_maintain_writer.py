"""Phase 14.2 maintenance prompt writer (PyAutoBrain#733).

Witness: two runs file each `draft/maintenance/<target>/maint_<key>.md`
exactly once (Source-key header, key mark and `maintain.json` dedupe); every
file passes Mind's `lifecycle.py check` and is graded by sizing; the cap
holds; queue.md and active/ dedupe; an unread, stale or partial read files
nothing and clears nothing; a fixed finding releases its key; a judge finding
is `Unattended: ready` unless it needs RAL or a human (M1); a main git checkout is refused; and the
keep-Heart-green lane files through this writer. Placeholder repos and
fixture boards only — nothing reads a real Heart, the network or the shared
Mind.
"""

from __future__ import annotations

import ast
import datetime as dt
import io
import json
import os
import re
import shutil
import subprocess
import sys
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import pytest

from _shift_fixtures import _batch, git_as_t as _git  # noqa: E402
import _green  # noqa: E402
import _maintain  # noqa: E402
import _maintain_write as W  # noqa: E402

BRAIN = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def _no_published_ledger(monkeypatch):
    """Never the network: the published hygiene ledger reads as unread."""
    monkeypatch.setattr(_maintain, "ledger_url", lambda: (None, "tests: no ledger URL"))
MIND_SCRIPTS = BRAIN.parent / "PyAutoMind" / "scripts"
NOW = dt.datetime(2026, 11, 27, 15, 0, tzinfo=dt.timezone.utc)
TS = "2026-11-27T14:00:00+00:00"
OK = {"ok": True, "stale": False, "partial": False, "source": "fixture", "age_hours": 1.0}


def _f(key, source="census", repo="ws_alpha", tier="judge", lane="local-dev",
       paths=None, stale=False, summary=None):
    return _maintain.Finding(
        key=key, source=source, repo=repo, paths=paths if paths is not None else
        ["scripts/x.py", "no_run.yaml"], summary=summary or f"SLOW since 2026-07-30: {key}",
        witness="the entry is gone from the repo's no_run.yaml and the script passes "
                "under the smoke cap", tier_floor=tier, lane=lane,
        evidence={"repo": repo, "marker": "SLOW"}, stale=stale)


def _mk(m: Path) -> Path:
    for d in ("draft", "active"):
        (m / d).mkdir(parents=True, exist_ok=True)
    (m / "queue.md").write_text("# Queue\n\n## Live\n", encoding="utf-8")
    return m


@pytest.fixture
def plain_mind(tmp_path):
    """A Mind that is not a git checkout."""
    return _mk(tmp_path / "mind")


@pytest.fixture
def main_mind(tmp_path):
    """A main git checkout — what the shared canonical Mind is."""
    m = _mk(tmp_path / "main")
    _git(m, "init", "-q")
    _git(m, "add", "queue.md")
    _git(m, "commit", "-qm", "seed")
    return m


@pytest.fixture
def wt_mind(main_mind, tmp_path):
    wt = tmp_path / "wt"
    _git(main_mind, "worktree", "add", "-q", "--detach", str(wt))
    return _mk(wt)


@pytest.fixture(params=["plain", "wt"])
def mind(request):
    return request.getfixturevalue(f"{request.param}_mind")


def _file(mind, findings, reads=None, cap=3, **kw):
    reads = reads if reads is not None else {"census": OK, "monitoring": OK, "release": OK}
    return W.file_findings(findings, reads, mind, cap=cap,
                           state_path=mind.parent / "home" / W.STATE_NAME, now=NOW, **kw)


def _state(mind):
    return json.loads((mind.parent / "home" / W.STATE_NAME).read_text())["keys"]


FINDINGS = [_f("no_run:ws_alpha/imaging/slow_one"),
            _f("no_run:ws_beta/graphical/ep.py", repo="ws_beta"),
            _f("ci:OrganA:tests", source="monitoring", repo="OrganA", tier="glance",
               lane="any", paths=[".github/workflows/tests.yml"],
               summary="[red] ci_status: OrganA/workflows/tests — failure")]


# --- filing and dedupe --------------------------------------------------------

def test_two_runs_file_each_prompt_exactly_once(mind):
    first = _file(mind, FINDINGS)
    # Filed in the writer's rank (glance first), not input order (PyAutoBrain#737).
    assert [r["key"] for r in first["filed"]] == [f.key for f in W.rank(FINDINGS)]
    by_key = {r["key"]: r["path"] for r in first["filed"]}
    for r in first["filed"]:
        assert r["path"].startswith("draft/maintenance/") and "/maint_" in r["path"]
        text = (mind / r["path"]).read_text()
        for need in (f"Source-key: {r['key']}", f"<!-- maint-key: {r['key']} -->",
                     "Re-check first", "Autonomy: supervised", "Status: draft",
                     "Filed: 2026-11-27", "Witness: ", "Review-minutes: ", "Lane: "):
            assert need in text, (need, r["path"])
        # The tier-raise rule is for a glance floor only; judge never lowers.
        glance = r["tier"] == "glance"
        assert ("raise `Consequence:` to `judge`" in text) is glance, r["path"]
        assert glance or "never lower it" in text
    census = (mind / by_key[FINDINGS[0].key]).read_text()
    assert "Consequence: judge" in census and "Tier rule" not in census
    ci = (mind / by_key[FINDINGS[2].key]).read_text()
    assert "excludes `.github/workflows/`, dependency pins and public names" in ci
    second = _file(mind, FINDINGS)
    assert second["filed"] == []
    assert all(s["reason"].startswith("existing draft/maintenance/")
               for s in second["skipped"])
    assert len(list(mind.glob("draft/maintenance/*/maint_*.md"))) == 3
    rows = _state(mind)
    assert {k: rows[k]["filed"] for k in rows} == {r["key"]: r["path"] for r in first["filed"]}


def test_state_stops_a_refile_after_the_prompt_left_the_backlog(plain_mind):
    rel = _file(plain_mind, FINDINGS[:1])["filed"][0]["path"]
    (plain_mind / rel).unlink()
    again = _file(plain_mind, FINDINGS[:1])
    assert again["filed"] == [] and "since left the backlog" in again["skipped"][0]["reason"]


@pytest.mark.skipif(not (MIND_SCRIPTS / "lifecycle.py").is_file(),
                    reason="sibling PyAutoMind with lifecycle.py not checked out")
def test_filed_prompts_pass_lifecycle_check_and_are_graded_by_sizing(plain_mind):
    res = _file(plain_mind, FINDINGS)
    (plain_mind / "scripts").mkdir()
    shutil.copy(MIND_SCRIPTS / "lifecycle.py", plain_mind / "scripts" / "lifecycle.py")
    paths = [r["path"] for r in res["filed"]]
    chk = subprocess.run([sys.executable, "scripts/lifecycle.py", "check", "--paths", *paths],
                         cwd=plain_mind, env=dict(os.environ, LIFECYCLE_NO_GH="1"),
                         capture_output=True, text=True)
    assert chk.returncode == 0 and "lifecycle check: OK" in chk.stdout, chk.stdout + chk.stderr
    for r in res["filed"]:
        p = _batch.parse_prompt(plain_mind / r["path"], plain_mind)
        level, _s, factors, derived = _batch.effective_difficulty(p)
        assert p["work_type"] == "maintenance"
        assert level == derived == r["difficulty"], "Difficulty is sizing's own grade"
        grade = _batch.effective_unattended(p, level, factors, derived)[0]
        assert grade == r["unattended"]
        assert p["declared_consequence"] == r["tier"]


# --- M1 (PyAutoBrain#770): `judge` maintenance tasks may start -------------------

#: Real reasons from the live no-run census (Heart board, 2026-11-29).
SMOKE_CAP_REASON = "re-measured: times out at the 300s cap; JIT + full visualization pipeline"
FULL_SEARCH_REASON = ("re-measured: times out at the real 300s cap (full search, no test "
                      "mode)")
OOM_REASON = ("historically >300s cap; local re-measurement OOM-killed (SIGKILL) at 132s - "
              "memory-heavy interferometer JIT")
RELEASE_CAP_REASON = ("real-search JAX shapelet fit exceeds the 1800s mode=release cap "
                      "(>30min); speedup tracked by the Profiling Agent (PyAutoHeart#72). "
                      "Not a bug.")
HOURS_REASON = ("evidence-grid acceptance test of LibA#672 (156-point one-shot + "
                "25-point iterative-to-convergence scan): ~1-2h by design; run by hand, "
                "results recorded on the issue. Deliberately a manual validation script, "
                "not a smoke/release entry - its 300s-scale sibling "
                "imaging/subhalo_recovery.py stays the automated gate.")
CLUSTER_REASON = ("per-plane critical-curve + caustic computation on the required "
                  "full-extent 250x250 viz_grid (multi-plane marching squares) totals "
                  "~580s, over the 300s cap; same perf family as the "
                  "modeling_visualization_jit scripts.")
EP_REASON = ("EP parked as not release-ready alongside graphical/ep.py. Passes today, but "
             "shares the EP machinery whose message projection is unstable. See LibB "
             "#1332 F10.")


def _census(entry, reason, repo="ws_alpha", marker="SLOW"):
    row = {"repo": repo, "entry": entry, "marker": marker, "date": "2026-07-30",
           "reason": reason}
    return _maintain.census_findings({"rows": [row]})[0]


@pytest.mark.parametrize("reason,ral", [
    (SMOKE_CAP_REASON, False), (FULL_SEARCH_REASON, False), (CLUSTER_REASON, False),
    (EP_REASON, False), (OOM_REASON, True), (RELEASE_CAP_REASON, True),
    (HOURS_REASON, True)])
def test_needs_ral_reason_reads_real_census_reasons(reason, ral):
    """A timeout at the 300 s smoke cap is a laptop run; a kill, a release cap
    or an hours-long run needs RAL or a human."""
    f = _census("imaging/x", reason, marker="SLOW" if "EP" not in reason else "NEEDS_FIX")
    assert f.tier_floor == "judge"
    assert bool(_maintain.needs_ral_reason(f)) is ral, _maintain.needs_ral_reason(f)


def test_a_judge_finding_that_fits_one_run_is_filed_ready(plain_mind):
    """The writer no longer forces `never` on judge: a census timeout at the
    smoke cap is filed `Unattended: ready`, and stays `Consequence: judge`."""
    f = _census("imaging/visualization/modeling_visualization_jit", SMOKE_CAP_REASON)
    res = _file(plain_mind, [f])
    [r] = res["filed"]
    text = (plain_mind / r["path"]).read_text()
    assert r["tier"] == "judge" and r["unattended"] == "ready"
    assert "Unattended: ready" in text and "Consequence: judge" in text


@pytest.mark.parametrize("reason", [OOM_REASON, RELEASE_CAP_REASON, HOURS_REASON])
def test_a_ral_sized_judge_finding_is_filed_never(plain_mind, reason):
    res = _file(plain_mind, [_census("imaging/heavy", reason)])
    [r] = res["filed"]
    assert r["unattended"] == "never"
    assert "Unattended: never" in (plain_mind / r["path"]).read_text()


def test_judge_census_and_timing_actions_say_speed_evidence_is_ci(plain_mind):
    t = _maintain.Finding(
        key="timing:gate:ws_alpha:Smoke Tests", source="timing", repo="ws_alpha",
        paths=[], summary="[warn] slowed CI gate ws_alpha: Smoke Tests: 341s vs 183s "
                          "baseline", witness=_maintain.TIMING_WITNESS, tier_floor="judge",
        lane="any", evidence={"kind": "gate", "name": "Smoke Tests", "status": "yellow",
                              "action": _maintain.TIMING_ACTION, "rows": []})
    res = _file(plain_mind, [_census("imaging/slow", SMOKE_CAP_REASON), t],
                reads={"census": OK, "timing": OK})
    assert len(res["filed"]) == 2
    for r in res["filed"]:
        text = (plain_mind / r["path"]).read_text()
        assert "Speed evidence is CI" in text and "Laptop wall-clock is advisory" in text
        assert "Before → after: <before> → <after> (<CI run URL>)" in text


def test_caps_are_per_tier(plain_mind):
    glance = [_f(f"ci:Organ{i}:tests", source="monitoring", repo=f"Organ{i}", tier="glance",
                 lane="any", paths=[".github/workflows/tests.yml"],
                 summary=f"[red] ci_status: Organ{i}/workflows/tests — failure")
              for i in range(7)]
    judge = [_f(f"no_run:ws_alpha/j{i}.py") for i in range(5)]
    res = _file(plain_mind, glance + judge, cap={"glance": 5, "judge": 3})
    tiers = [r["tier"] for r in res["filed"]]
    assert tiers.count("glance") == 5 and tiers.count("judge") == 3
    assert sum("judge cap 3 reached" in s["reason"] for s in res["skipped"]) == 2
    assert sum("glance cap 5 reached" in s["reason"] for s in res["skipped"]) == 2


def _timing_f(i):
    return _maintain.Finding(
        key=f"timing:script:ws_alpha:scripts/t{i}.py", source="timing", repo="ws_alpha",
        paths=[f"scripts/t{i}.py"], summary=f"[warn] slowed smoke script ws_alpha: t{i}",
        witness=_maintain.TIMING_WITNESS, tier_floor="judge", lane="local-dev",
        evidence={"kind": "script", "action": _maintain.TIMING_ACTION, "rows": []})


def test_a_tier_round_robins_by_source(plain_mind):
    """Six census rows cannot crowd out the two timing ones."""
    census = [_f(f"no_run:ws_alpha/c{i}.py") for i in range(6)]
    res = _file(plain_mind, census + [_timing_f(0), _timing_f(1)],
                reads={"census": OK, "timing": OK}, cap={"glance": 5, "judge": 3})
    assert [r["key"].split(":")[0] for r in res["filed"]] == ["no_run", "timing", "no_run"]


def _escapes_finding():
    file = "scripts/imaging/features/pixelization/likelihood_function.py"
    return _maintain.Finding(
        key=f"escapes:ws_alpha:{file}:latex-escapes", source="hygiene:escapes",
        repo="ws_alpha", paths=[file],
        summary=f"LaTeX eaten by string escapes in ws_alpha/{file}",
        witness=_maintain.HYGIENE_WITNESS, tier_floor="glance", lane="local-dev",
        evidence={"mode": "escapes", "date": "2026-11-27", "sha": "abc1234",
                  "mode_status": "finding", "mode_count": 1, "reference": "latex-escapes",
                  "action": _maintain.HYGIENE_ACTION["escapes"]})


def test_sizing_reads_the_finding_not_the_boilerplate(plain_mind):
    """A one-file escapes fix in a likelihood script is not `large`: sizing
    reads the finding (title, Repos, summary, action, Paths), never the
    re-check paragraph, the evidence JSON or the tier rule."""
    unit = _maintain.Finding(
        key="timing:unit:LibA:test_liba/imaging/test_likelihood_function.py::"
            "test_pixelization", source="timing", repo="LibA",
        paths=["test_liba/imaging/test_likelihood_function.py"],
        summary="[warn] slowed unit test LibA: test_liba/imaging/"
                "test_likelihood_function.py::test_pixelization: 12s vs 4s baseline",
        witness=_maintain.TIMING_WITNESS, tier_floor="judge", lane="local-dev",
        evidence={"kind": "unit", "action": _maintain.TIMING_ACTION, "status": "yellow",
                  "rows": [{"from": "performance", "seconds": 12, "baseline_s": 4,
                            "state": "warn"}]})
    res = _file(plain_mind, [_escapes_finding(), unit],
                reads={"hygiene:escapes": OK, "timing": OK})
    by = {r["key"]: r for r in res["filed"]}
    assert by[_escapes_finding().key]["difficulty"] in ("small", "medium"), by
    r = by[unit.key]
    assert r["difficulty"] in ("small", "medium"), r
    # A judge finding's review minutes follow its size: no longer the large nudge.
    text = (plain_mind / r["path"]).read_text()
    minutes = int(re.search(r"^Review-minutes: (\d+)$", text, re.M).group(1))
    from _sizing import estimate_review_minutes
    assert minutes < estimate_review_minutes("judge", "large")


# --- the one-off regrade ----------------------------------------------------------

def _old_never(mind, findings):
    """Drafts as the pre-M1 writer filed them: judge stamped `never`."""
    res = _file(mind, findings, guard=False)
    for r in res["filed"]:
        p = mind / r["path"]
        p.write_text(re.sub(r"^Unattended: \w[\w-]*$", "Unattended: never", p.read_text(),
                            count=1, flags=re.M))
    return [r["path"] for r in res["filed"]]


def test_regrade_dry_run_lists_and_writes_nothing(wt_mind):
    fit, oom = _old_never(wt_mind, [_census("imaging/a", SMOKE_CAP_REASON),
                                    _census("interferometer/b", OOM_REASON)])
    before = {p: (wt_mind / p).read_text() for p in (fit, oom)}
    res = W.regrade(wt_mind)
    assert [(r["path"], r["to"]) for r in res["change"]] == [(fit, "ready")]
    assert [r["path"] for r in res["keep"]] == [oom]
    assert "needs RAL or a human: killed" in res["keep"][0]["why"]
    assert {p: (wt_mind / p).read_text() for p in (fit, oom)} == before


def test_regrade_write_changes_only_the_unattended_line(wt_mind):
    fit, oom = _old_never(wt_mind, [_census("imaging/a", SMOKE_CAP_REASON),
                                    _census("interferometer/b", OOM_REASON)])
    before = (wt_mind / fit).read_text().splitlines()
    oom_text = (wt_mind / oom).read_text()
    res = W.regrade(wt_mind, write=True)
    assert not res["hold"] and [r["path"] for r in res["change"]] == [fit]
    after = (wt_mind / fit).read_text().splitlines()
    diff = [(a, b) for a, b in zip(before, after) if a != b]
    assert len(before) == len(after) and diff == [("Unattended: never", "Unattended: ready")]
    assert (wt_mind / oom).read_text() == oom_text
    assert W.regrade(wt_mind)["change"] == []          # idempotent


def test_regrade_write_is_refused_in_a_main_checkout(main_mind, tmp_path):
    (path,) = _old_never(main_mind, [_census("imaging/a", SMOKE_CAP_REASON)])
    text = (main_mind / path).read_text()
    res = W.regrade(main_mind, write=True)
    assert "main git checkout" in res["hold"] and res["change"] == []
    assert (main_mind / path).read_text() == text
    rc, out, err = _cli(["maintain", "--regrade", "--write", "--mind", str(main_mind)])
    assert rc == 2 and "refused" in err
    rc, out, _ = _cli(["maintain", "--regrade", "--mind", str(main_mind)])
    assert rc == 0 and "Would rewrite (1)" in out and path in out
    assert (main_mind / path).read_text() == text


def test_regrade_leaves_hand_written_and_glance_prompts_alone(wt_mind):
    hand = wt_mind / "draft" / "maintenance" / "x" / "hand.md"
    hand.parent.mkdir(parents=True)
    hand.write_text("# Hand\n\nType: maintenance\nConsequence: judge\nUnattended: never\n"
                    "Source-key: no_run:ws_alpha/imaging/a\n\nBody.\n")
    res = W.regrade(wt_mind, write=True)
    assert res["change"] == [] and res["keep"] == []
    assert "Unattended: never" in hand.read_text()


def test_the_cap_holds_and_the_rest_file_next_run(plain_mind):
    many = [_f(f"no_run:ws_alpha/s{i}.py") for i in range(5)]
    first = _file(plain_mind, many, cap=2)
    assert len(first["filed"]) == 2
    assert sum("cap 2 reached" in s["reason"] for s in first["skipped"]) == 3
    assert len(_file(plain_mind, many, cap=2)["filed"]) == 2
    assert len(_file(plain_mind, many, cap=2)["filed"]) == 1
    assert _file(plain_mind, many, cap=2)["filed"] == []


def test_queue_md_and_active_dedupe(plain_mind):
    a, b, c = FINDINGS
    (plain_mind / "queue.md").write_text(f"# Queue\n\n## 1. fix {a.key}\n")
    (plain_mind / "active" / "task.md").write_text(f"# Task\n\nSource-key: {b.key}\n")
    (plain_mind / "draft" / "maintenance" / "x").mkdir(parents=True)
    (plain_mind / "draft/maintenance/x/human.md").write_text(f"# Human\n\nSee {c.key}.\n")
    res = _file(plain_mind, FINDINGS)
    assert res["filed"] == []
    why = {s["key"]: s["reason"] for s in res["skipped"]}
    assert why[a.key].startswith("already named in queue.md")
    assert why[b.key] == "existing active/task.md"
    assert why[c.key].startswith("mentioned by draft/maintenance/x/human.md")


def test_legacy_heart_green_mark_counts_as_existing(plain_mind):
    rel = plain_mind / "draft/bug/x/old.md"
    rel.parent.mkdir(parents=True)
    rel.write_text(f"# Old\n\n{_green.KEY_MARK.format('ci:OrganA:tests')}\n")
    res = _file(plain_mind, FINDINGS[2:])
    assert res["filed"] == [] and res["skipped"][0]["reason"] == "existing draft/bug/x/old.md"


# --- read gating and clearing -------------------------------------------------

@pytest.mark.parametrize("read,why", [
    ({"ok": False, "stale": True, "partial": False, "why": "board unreachable"}, "read failed"),
    (dict(OK, stale=True), "stale read"),
    (dict(OK, partial=True, why="board census rows not read"), "partial read"),
    (None, "not read"),
])
def test_an_unread_stale_or_partial_read_files_nothing_and_clears_nothing(plain_mind,
                                                                         read, why):
    _file(plain_mind, FINDINGS[:1])
    (plain_mind / _state_rel(plain_mind, FINDINGS[0].key)).unlink()
    reads = {"census": read} if read is not None else {}
    res = _file(plain_mind, [], reads=reads)  # the source lists nothing
    assert res["cleared"] == [] and FINDINGS[0].key in _state(plain_mind)
    res = _file(plain_mind, [_f("no_run:ws_alpha/new.py")], reads=reads)
    assert res["filed"] == [] and why in res["skipped"][0]["reason"]


def _state_rel(mind, key):
    return _state(mind)[key]["filed"]


def test_a_stale_finding_is_never_filed(plain_mind):
    res = _file(plain_mind, [_f("no_run:ws_alpha/x.py", stale=True)])
    assert res["filed"] == [] and "stale finding" in res["skipped"][0]["reason"]


def test_a_fixed_finding_clears_its_key_so_a_recurrence_files_again(plain_mind):
    gone = FINDINGS[0]
    rel = {r["key"]: r["path"] for r in _file(plain_mind, FINDINGS)["filed"]}[gone.key]
    res = _file(plain_mind, FINDINGS[1:])  # fresh ok read without it
    assert res["cleared"] == [gone.key] and gone.key not in _state(plain_mind)
    assert FINDINGS[2].key in _state(plain_mind)
    (plain_mind / rel).unlink()  # the fix shipped and its prompt closed
    assert [r["key"] for r in _file(plain_mind, FINDINGS)["filed"]] == [gone.key]


def test_only_the_freshly_read_source_clears(plain_mind):
    _file(plain_mind, FINDINGS)
    res = _file(plain_mind, [], reads={"census": OK})  # monitoring not read
    assert sorted(res["cleared"]) == sorted(f.key for f in FINDINGS[:2])
    assert list(_state(plain_mind)) == [FINDINGS[2].key]


def test_heart_green_state_is_migrated_once(plain_mind):
    home = plain_mind.parent / "home"
    home.mkdir()
    (home / W.LEGACY_STATE_NAME).write_text(json.dumps(
        {"version": 1, "reasons": {"ci:RepoX": {"first_seen": "t", "filed": "draft/a.md",
                                                "filed_at": "2026-11-20"}}}))
    _file(plain_mind, [], reads={"census": OK})
    assert _state(plain_mind)["ci:RepoX"]["source"] == "release"
    _file(plain_mind, [], reads={"release": OK})  # a fresh verdict without it
    _file(plain_mind, [], reads={"census": OK})
    assert "ci:RepoX" not in _state(plain_mind), "a cleared legacy key never comes back"


# --- classification ---------------------------------------------------------------

def test_an_intake_lane_refusal_is_skipped_never_filed(plain_mind):
    res = _file(plain_mind, [_f("no_run:ws_alpha/lane_less.py", lane="")])
    assert res["filed"] == [] and "lane refusal" in res["skipped"][0]["reason"]


# --- the write guard ------------------------------------------------------------

def test_a_main_git_checkout_is_refused(main_mind):
    res = _file(main_mind, FINDINGS)
    assert res["filed"] == [] and "main git checkout" in res["hold"]
    assert not list(main_mind.glob("draft/maintenance/**/*.md"))
    assert not (main_mind.parent / "home").exists(), "no state written either"


def _cli(argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = _batch.main(argv)
    return rc, out.getvalue(), err.getvalue()


def _board(rows):
    return {"ts": TS, "monitoring": {"findings": [
        {"id": f"no_run_census:{r['repo']}/{r['entry']}", "family": "no_run_census",
         "subject": f"{r['repo']}/{r['entry']}", "status": "yellow", "summary": "parked",
         "observed_at": TS, "fresh": True, "source": "snapshot", "evidence": r}
        for r in rows]}}


ROWS = [{"repo": "ws_alpha", "entry": "imaging/slow_one", "marker": "SLOW",
         "date": "2026-07-30", "reason": "slow"},
        {"repo": "ws_beta", "entry": "graphical/ep.py", "marker": "NEEDS_FIX",
         "date": "2026-08-03", "reason": "EP parked"}]


def _cli_args(tmp_path, mind, *extra):
    board = tmp_path / "board.json"
    board.write_text(json.dumps(_board(ROWS)))
    return ["maintain", "--file", "--mind", str(mind), "--sources", "census,monitoring",
            "--board-json", str(board), "--census-json", str(tmp_path / "absent.json"),
            "--home", str(tmp_path / "home"), "--at", NOW.isoformat(), *extra]


def test_cli_files_once_then_nothing(plain_mind, tmp_path):
    rc, out, err = _cli(_cli_args(tmp_path, plain_mind))
    assert rc == 0, err
    assert "Filed (2, cap glance 5, judge 3)" in out and "maint_no_run_ws_alpha_imaging_slow_one.md" in out
    rc, out, _ = _cli(_cli_args(tmp_path, plain_mind, "--json"))
    doc = json.loads(out)
    assert rc == 0 and doc["write"]["filed"] == []
    assert len(list(plain_mind.glob("draft/maintenance/*/maint_*.md"))) == 2


def test_cli_refuses_a_main_checkout_and_a_missing_mind(main_mind, tmp_path):
    rc, out, err = _cli(_cli_args(tmp_path, main_mind))
    assert rc == 2 and "main git checkout" in err and not out
    assert not (tmp_path / "home").exists()
    rc, _, err = _cli(["maintain", "--file"])
    assert rc == 2 and "--mind" in err


def test_cli_exits_3_when_a_source_is_unread(plain_mind, tmp_path):
    args = _cli_args(tmp_path, plain_mind)
    args[args.index("--board-json") + 1] = str(tmp_path / "missing_board.json")
    rc, out, err = _cli(args)
    assert rc == 3 and "not read" in err
    assert not list(plain_mind.glob("draft/maintenance/**/*.md"))


# --- one filing path --------------------------------------------------------------

def test_green_file_mode_goes_through_the_writer(plain_mind, monkeypatch):
    calls = []
    real = W.file_findings

    def spy(findings, reads, mind, **kw):
        calls.append(([f.key for f in findings], dict(reads), kw.get("only")))
        return real(findings, reads, mind, **kw)

    monkeypatch.setattr(W, "file_findings", spy)
    heart = _green.from_doc({"verdict": "red", "ts": TS, "repository_reasons": [],
                             "red_reasons": ["RepoX: CI failure"]})
    heart.update(source="fixture", why="", age_hours=1.0)
    res = _green.run(plain_mind, heart, mode="file", state_path=plain_mind.parent / "home"
                     / W.STATE_NAME, now=NOW)
    assert calls and calls[0][0] == ["ci:RepoX"] and calls[0][2] == {"ci:RepoX"}
    assert calls[0][1]["release"]["ok"] and not calls[0][1]["release"]["stale"]
    assert res["filed"] == ["draft/maintenance/repox/maint_ci_repox.md"]
    text = (plain_mind / res["filed"][0]).read_text()
    # A judge CI fix fits one run: `Unattended: ready`; it still stops at an
    # open PR for /prm (M1, PyAutoBrain#770).
    assert "Source-key: ci:RepoX" in text and "Consequence: judge" in text \
        and "Unattended: ready" in text
    assert _state(plain_mind)["ci:RepoX"]["source"] == "release"


def test_writer_imports_no_network_module():
    tree = ast.parse((BRAIN / "agents/conductors/batch/_maintain_write.py").read_text())
    mods = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    mods |= {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert not mods & {"urllib", "urllib.request", "http.client", "socket", "subprocess"}, mods
    names = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    assert not names & {"load_board", "fetch_board", "load_census", "load_release",
                        "read_heart", "urlopen"}


# --- review fixes (69049d6 FINDINGS) ------------------------------------------------

def test_a_glance_census_finding_keeps_the_no_run_yaml_rule(plain_mind):
    res = _file(plain_mind, [_f("no_run:ws_alpha/fast.py", tier="glance")])
    text = (plain_mind / res["filed"][0]["path"]).read_text()
    assert "anything other than `no_run.yaml`" in text
    assert "raise `Consequence:` to `judge`" in text


def _heart(red, verdict="red", hours_ago=1.0):
    ts = (NOW - dt.timedelta(hours=hours_ago)).isoformat()
    heart = _green.from_doc({"verdict": verdict, "ts": ts, "repository_reasons": [],
                             "red_reasons": list(red)})
    heart.update(source="fixture", why="", age_hours=hours_ago)
    return heart


def _grun(mind, heart, mode="file"):
    return _green.run(mind, heart, mode=mode, state_path=mind.parent / "home" / W.STATE_NAME,
                      now=NOW)


def test_a_green_verdict_still_listing_a_key_does_not_clear_it(plain_mind):
    assert _grun(plain_mind, _heart(["RepoX: CI failure"]))["filed"]
    _grun(plain_mind, _heart(["RepoX: CI failure"], verdict="green"))
    assert "ci:RepoX" in _state(plain_mind), "still listed: never cleared"
    _grun(plain_mind, _heart([], verdict="green"))
    assert "ci:RepoX" not in _state(plain_mind), "a fresh read without it clears it"


def test_cli_and_green_lane_share_maintain_json_without_clearing_each_other(plain_mind,
                                                                           tmp_path):
    reasons = ["OrganA/workflows/tests: failure", "RepoX: CI failure"]
    hj = tmp_path / "heart.json"
    hj.write_text(json.dumps({"verdict": "red", "ts": TS, "repository_reasons": [],
                              "red_reasons": reasons}))
    cli = ["maintain", "--file", "--mind", str(plain_mind), "--sources", "release",
           "--heart-json", str(hj), "--home", str(plain_mind.parent / "home"),
           "--at", NOW.isoformat()]
    rc, out, err = _cli(cli)
    assert rc == 0, err
    keys = set(_state(plain_mind))
    assert {"ci:OrganA:tests", "ci:RepoX"} <= keys, keys
    _grun(plain_mind, _heart(reasons))  # the brief's lane, same state file
    assert keys <= set(_state(plain_mind)), "the lane cleared a key the CLI filed"
    rc, _, _ = _cli(cli)
    assert rc == 0 and keys <= set(_state(plain_mind))


def test_a_stale_row_winning_the_dedupe_cannot_clear_a_freshly_listed_key(plain_mind):
    key = "ci:OrganA:tests"
    _file(plain_mind, [_f(key, source="release", repo="OrganA", lane="any", paths=[])],
          reads={"release": OK})
    stale_mon = _f(key, source="monitoring", repo="OrganA", lane="any", paths=[])
    fresh_rel = _f(key, source="release", repo="OrganA", lane="any", paths=[])
    reads = {"monitoring": dict(OK, stale=True), "release": OK}
    raw = {"monitoring": [stale_mon], "release": [fresh_rel]}
    found = _maintain.collect(raw=raw, stale_sources={"monitoring"})
    assert [f.source for f in found] == ["monitoring"], "monitoring wins the dedupe"
    res = _file(plain_mind, found, reads=reads, present=W.present_keys(raw, reads))
    assert res["cleared"] == [] and key in _state(plain_mind)


def test_in_git_checkout_fails_closed_when_git_answers_non_zero(tmp_path, monkeypatch):
    import _mind_guard
    repo, plain = tmp_path / "repo", tmp_path / "plain"
    (repo / ".git").mkdir(parents=True)
    (repo / "sub").mkdir()
    plain.mkdir()
    monkeypatch.setattr(_mind_guard.subprocess, "run", lambda *a, **k:
                        subprocess.CompletedProcess(a[0], 128, "", "dubious ownership"))
    assert _mind_guard.in_git_checkout(repo / "sub") is True
    assert _mind_guard.in_git_checkout(plain) is False
    assert W.write_hold(repo / "sub")


#: Heart's real line shapes (placeholder repo/path): bare per-test status lines
#: plus the separate roll-up that marks them as timing rows.
TIMING_LINE = "RepoX/test_repox/pkg/test_mod.py::test__case__reapplied: red"
ROLLUP = "Unit-test timing: 2 test regressions (>3× baseline), 0 slow (>1.5×)"


@pytest.mark.parametrize("reasons,why", [
    ([TIMING_LINE, ROLLUP], "unit-test timing line"),
    (["RepoX: release.yml failure on main"], "release-execution workflow"),
])
def test_timing_lines_and_release_runs_are_human_only(plain_mind, reasons, why):
    res = _grun(plain_mind, _heart(reasons))
    assert res["filed"] == []
    f = res["findings"][0]
    assert f["cls"] == "human-only" and why in f["action"]
    assert why in _green.section(res).split("### Needs the human", 1)[1]


def test_the_cli_skips_a_timing_line_under_a_rollup(plain_mind, tmp_path):
    hj = tmp_path / "heart.json"
    hj.write_text(json.dumps({"verdict": "red", "ts": TS, "repository_reasons": [],
                              "red_reasons": [TIMING_LINE, ROLLUP]}))
    rc, out, err = _cli(["maintain", "--file", "--mind", str(plain_mind), "--sources",
                         "release", "--heart-json", str(hj), "--home",
                         str(plain_mind.parent / "home"), "--at", NOW.isoformat()])
    assert rc == 0, err
    assert "Filed (0" in out and "unit-test timing line" in out
    assert not list(plain_mind.glob("draft/maintenance/**/*.md"))


@pytest.mark.parametrize("reasons", [
    [TIMING_LINE],  # the same shape, no timing roll-up: a failing test
    ["RepoX/test_repox/pkg/test_mod.py::test__case__reapplied: AssertionError: 1 != 2",
     ROLLUP],  # failure text, even beside a roll-up
])
def test_a_genuine_failing_test_is_still_filed(plain_mind, reasons):
    res = _grun(plain_mind, _heart(reasons))
    assert res["filed"] == ["draft/maintenance/repox/maint_test_repox_test_repox_pkg_test_mod_py.md"]


CUT_LINE = "RepoX/test_repox/pkg/test_mod.py::test__long_case_name[ParamA-…"


def test_with_the_board_read_a_bare_status_line_is_timing_only_if_listed():
    ctx = (True, frozenset({"R/t.py::test_slow"}))
    slow = {"rule": "unit-test", "text": "R/t.py::test_slow: red"}
    fail = {"rule": "unit-test", "text": "R/t.py::test_fail: red"}
    assert _maintain.is_timing(slow, ctx)
    assert not _maintain.is_timing(fail, ctx), \
        "a failing test beside an unrelated timing roll-up must stay fileable"
    assert _maintain.is_timing(fail, (True, frozenset())), "no board: the roll-up decides"


def test_a_feed_cut_test_line_is_timing_under_a_rollup_or_a_board_subject():
    heart = _heart([CUT_LINE, ROLLUP])
    assert _maintain.release_findings(heart)[0].evidence.get("timing")
    board = {"monitoring": {"findings": [
        {"family": "unit_test_timing", "status": "red",
         "subject": "RepoX/test_repox/pkg/test_mod.py::test__long_case_name[ParamA-p0]"}]}}
    assert _maintain.release_findings(_heart([CUT_LINE]), board=board)[0].evidence["timing"]
    other = {"monitoring": {"findings": [dict(board["monitoring"]["findings"][0],
                                             subject="RepoX/other.py::test_x")]}}
    assert not _maintain.release_findings(heart, board=other)[0].evidence.get("timing"), \
        "with the board read, only its own timing subjects count"
    assert not _maintain.release_findings(_heart([CUT_LINE]))[0].evidence.get("timing")


def test_the_board_timing_subjects_mark_a_line_without_a_rollup():
    board = {"monitoring": {"findings": [
        {"family": "unit_test_timing", "status": "red",
         "subject": "RepoX/test_repox/pkg/test_mod.py::test__case__reapplied/3.13"}]}}
    heart = _heart([TIMING_LINE])
    assert not _maintain.release_findings(heart)[0].evidence.get("timing")
    f = _maintain.release_findings(heart, board=board)[0]
    assert f.evidence["timing"] and "timing" in _maintain.human_only_reason(f)


@pytest.mark.parametrize("wf,exec_", [
    ("PyAuto Release", True), ("Nightly Release", True), ("Release", True),
    (" release.yml ", True), ("Pre-release checks", False), ("release-notes lint", False),
    ("tests", False)])
def test_release_execution_is_a_narrow_match(wf, exec_):
    assert _maintain.release_exec(wf) is exec_


@pytest.mark.parametrize("wf", ["Pre-release checks", "release-notes lint"])
def test_a_release_named_check_is_filed_as_judge(plain_mind, wf):
    board = {"monitoring": {"findings": [
        {"id": f"ci_status:OrganA/workflows/{wf}:1", "family": "ci_status",
         "subject": f"OrganA/workflows/{wf}", "status": "red", "summary": "failure",
         "fresh": True, "evidence": {"run_id": 1, "on_head": True}}]}}
    found = _maintain.monitoring_findings(board, organs={"OrganA"})
    assert found[0].tier_floor == "judge", "the broad match still lowers the tier"
    res = _file(plain_mind, found, reads={"monitoring": OK})
    assert [r["tier"] for r in res["filed"]] == ["judge"], res["skipped"]


def test_a_failed_legacy_rename_is_a_note_not_a_crash(plain_mind, monkeypatch):
    home = plain_mind.parent / "home"
    home.mkdir()
    (home / W.LEGACY_STATE_NAME).write_text(json.dumps({"reasons": {"ci:RepoX": {}}}))

    def boom(self, target):
        raise OSError("read-only file system")

    monkeypatch.setattr(W.Path, "replace", boom)
    res = _file(plain_mind, [], reads={"census": OK})
    assert res["notes"] and "could not rename" in res["notes"][0]
    assert _state(plain_mind)["ci:RepoX"]["source"] == "release"
    assert "Note: could not rename" in W.render(res)


def test_the_writer_never_files_a_release_execution_workflow(plain_mind):
    f = _f("ci:OrganA:PyAuto Release", source="monitoring", repo="OrganA", lane="any",
           paths=[])
    res = _file(plain_mind, [f])
    assert res["filed"] == [] and "release-execution" in res["skipped"][0]["reason"]


def test_mentions_are_whole_tokens(plain_mind):
    d = plain_mind / "draft/maintenance/x"
    d.mkdir(parents=True)
    (d / "other.md").write_text("# Other\n\nSee ci:RepoX:wf and no_run:ws_alpha/foo_bar.\n")
    res = _file(plain_mind, [_f("ci:RepoX", source="release", repo="RepoX", lane="any",
                                paths=[]), _f("no_run:ws_alpha/foo")],
                reads={"release": OK, "census": OK})
    assert len(res["filed"]) == 2, res["skipped"]
    assert W.mentions("ci:RepoX", "fix ci:RepoX.") and W.mentions("ci:RepoX", "`ci:RepoX`")
    assert not W.mentions("ci:RepoX", "ci:RepoX:wf")
    assert not W.mentions("no_run:r/a/foo", "no_run:r/a/foo_bar")


def test_the_legacy_state_is_renamed_after_migration(plain_mind):
    home = plain_mind.parent / "home"
    home.mkdir()
    legacy = home / W.LEGACY_STATE_NAME
    legacy.write_text(json.dumps({"version": 1, "reasons": {"ci:RepoX": {"filed": "a.md"}}}))
    assert W.load_state(home / W.STATE_NAME)["keys"]["ci:RepoX"]["source"] == "release"
    assert legacy.exists(), "a read alone renames nothing"
    _file(plain_mind, [], reads={"census": OK})
    assert not legacy.exists() and (home / (W.LEGACY_STATE_NAME + ".migrated")).exists()
    (home / W.STATE_NAME).write_text("{corrupt")
    assert W.load_state(home / W.STATE_NAME)["keys"] == {}, "never re-migrated"


def test_a_negative_age_is_unknown_so_stale():
    assert _maintain._read({"ts": TS}, "x", "", -1.0)["stale"] is True
    assert _green._read_flags({"status": "red", "source": "f", "age_hours": -1.0})["stale"]


def test_green_files_nothing_from_a_negative_age(plain_mind):
    res = _grun(plain_mind, _heart(["RepoX: CI failure"], hours_ago=-1.0))
    assert res["filed"] == [] and "unknown age" in res["note"]


# --- review fixes (M1 FINDINGS) -------------------------------------------------------

def _release_f(i, tier):
    return _f(f"ci:Repo{tier}{i}", source="release", repo=f"Repo{tier}{i}", tier=tier,
              lane="any", paths=[], summary=f"Repo{tier}{i}: CI failure")


def test_a_total_cap_bounds_every_tier_together(plain_mind):
    """The keep-Heart-green lane's cap is a TOTAL per brief: 5 glance + 5
    judge Heart findings under a cap of 3 file exactly 3, not 3 per tier."""
    fs = [_release_f(i, "glance") for i in range(5)] + [_release_f(i, "judge")
                                                         for i in range(5)]
    res = _file(plain_mind, fs, reads={"release": OK}, cap=3, total_cap=3)
    assert len(res["filed"]) == 3
    assert sum("cap 3 reached" in s["reason"] for s in res["skipped"]) == 7


def test_a_total_cap_sets_no_mind_task_apart(plain_mind):
    """The extra room for tasks that edit PyAutoMind is the maintenance writer's
    only (PyAutoBrain#942): under a total cap they count like any other."""
    fs = [_f(f"census:PyAutoMind:s{i}", repo="PyAutoMind", paths=[f"skills/s{i}.md"])
          for i in range(3)] + [_f(f"census:ws_alpha:s{i}") for i in range(3)]
    res = _file(plain_mind, fs, reads={"census": OK}, cap=2, total_cap=2)
    assert [r["key"] for r in res["filed"]] == ["census:PyAutoMind:s0", "census:PyAutoMind:s1"]
    assert sum("cap 2 reached" in s["reason"] for s in res["skipped"]) == 4
    res = _file(plain_mind, fs, reads={"census": OK}, cap=2)     # the maintenance writer
    assert any(r.get("chat") for r in res["filed"])


def test_the_green_lane_passes_its_cap_as_a_total(plain_mind, monkeypatch):
    seen = []
    real = W.file_findings

    def spy(findings, reads, mind, **kw):
        seen.append(kw)
        return real(findings, reads, mind, **kw)

    monkeypatch.setattr(W, "file_findings", spy)
    red = [f"Repo{i}: CI failure" for i in range(8)]
    heart = _green.from_doc({"verdict": "red", "ts": TS, "repository_reasons": [],
                             "red_reasons": red})
    heart.update(source="fixture", why="", age_hours=1.0)
    res = _green.run(plain_mind, heart, mode="file", cap=3,
                     state_path=plain_mind.parent / "home" / W.STATE_NAME, now=NOW)
    assert seen and seen[0].get("total_cap") == 3
    assert len(res["filed"]) == 3


@pytest.mark.parametrize("text,ral", [
    ("takes 2400 seconds", True), ("runs ~40 min", True), ("45 minutes", True),
    ("timeout 3600", True), ("exits 137", True), ("exit code 137 on the runner", True),
    ("~1-2h by design", True), ("runs for 3 hours", True),
    ("times out at the 300s cap", False), ("1.5x slower", False),
    (SMOKE_CAP_REASON, False), ("head a1b2c3d4e5f6", False), ("runs 12 min", False),
    ("scripts/test_2h.py is slow", False), ("finishes in under an hour", False),
    ("timeout 300", False)])
def test_needs_ral_reason_reads_units_and_kills(text, ral):
    f = _census("imaging/x", text)
    assert bool(_maintain.needs_ral_reason(f)) is ral, _maintain.needs_ral_reason(f)


# --- M8 (PyAutoBrain#772): re-file a lost prompt, close a stale generated draft ------

H = dt.timedelta(hours=1)
KEY0 = FINDINGS[0].key


def _at(mind, findings, now, reads=None, cap=3, **kw):
    reads = reads if reads is not None else {"census": OK}
    return W.file_findings(findings, reads, mind, cap=cap,
                           state_path=mind.parent / "home" / W.STATE_NAME, now=now, **kw)


def _full_state(mind):
    return json.loads((mind.parent / "home" / W.STATE_NAME).read_text())


def test_m8a_a_lost_prompt_is_refiled_only_after_24h_gone(plain_mind):
    rel = _at(plain_mind, FINDINGS[:1], NOW)["filed"][0]["path"]
    (plain_mind / rel).unlink()
    first = _at(plain_mind, FINDINGS[:1], NOW + H)
    assert first["filed"] == []
    assert "gone since 2026-11-27T16:00Z" in first["skipped"][0]["reason"]
    assert _full_state(plain_mind)["keys"][KEY0]["gone_since"] == "2026-11-27T16:00Z"
    early = _at(plain_mind, FINDINGS[:1], NOW + 24 * H)
    assert early["filed"] == [] and "gone since" in early["skipped"][0]["reason"]
    again = _at(plain_mind, FINDINGS[:1], NOW + 25 * H)
    assert [r["key"] for r in again["filed"]] == [KEY0]
    assert "refiled_from" not in again["filed"][0]
    assert (plain_mind / again["filed"][0]["path"]).is_file()
    row = _full_state(plain_mind)["keys"][KEY0]
    assert row["filed"] == again["filed"][0]["path"] and "gone_since" not in row


def test_m8a_a_refiled_draft_points_to_the_complete_record(plain_mind):
    rel = _at(plain_mind, FINDINGS[:1], NOW)["filed"][0]["path"]
    record = plain_mind / "complete" / "2026" / "11" / Path(rel).name
    record.parent.mkdir(parents=True)
    record.write_text("Closed unfixed.\n\n## Original prompt\n\n"
                      + (plain_mind / rel).read_text())
    (plain_mind / rel).unlink()
    _at(plain_mind, FINDINGS[:1], NOW + H)
    res = _at(plain_mind, FINDINGS[:1], NOW + 26 * H)
    want = f"complete/2026/11/{Path(rel).name}"
    assert res["filed"][0]["refiled_from"] == want
    text = (plain_mind / res["filed"][0]["path"]).read_text()
    assert (f"Previously filed and closed as `{want}`; the key is listed again — "
            "read that record before starting.") in text
    assert f"closed as {want}" in W.render(res)


def test_m8a_a_prompt_back_in_active_still_stops_the_refile(plain_mind):
    rel = _at(plain_mind, FINDINGS[:1], NOW)["filed"][0]["path"]
    text = (plain_mind / rel).read_text()
    (plain_mind / rel).unlink()
    _at(plain_mind, FINDINGS[:1], NOW + H)
    assert "gone_since" in _full_state(plain_mind)["keys"][KEY0]
    (plain_mind / "active" / Path(rel).name).write_text(text)
    back = _at(plain_mind, FINDINGS[:1], NOW + 2 * H)
    assert back["filed"] == [] and back["skipped"][0]["reason"].startswith("existing active/")
    assert "gone_since" not in _full_state(plain_mind)["keys"][KEY0]
    later = _at(plain_mind, FINDINGS[:1], NOW + 30 * H)
    assert later["filed"] == [] and later["skipped"][0]["reason"].startswith("existing active/")


def _filed_draft(mind):
    """A real generated census draft for KEY0, filed at NOW."""
    return _at(mind, FINDINGS[:1], NOW)["filed"][0]["path"]


def test_m8b_an_absent_key_closes_its_draft_after_24h(mind):
    rel = _filed_draft(mind)
    text = (mind / rel).read_text()
    kept = _at(mind, [], NOW + H)
    assert kept["closed"] == [] and (mind / rel).is_file()
    assert _full_state(mind)["absent"][KEY0] == {"since": "2026-11-27T16:00Z", "path": rel}
    assert _at(mind, [], NOW + 24 * H)["closed"] == []
    res = _at(mind, [], NOW + 25 * H)
    record = f"complete/2026/11/{Path(rel).stem}.md"
    assert res["closed"] == [{
        "key": KEY0, "path": rel, "record": record,
        "reason": f"Closed by the maintenance writer on 2026-11-28: {KEY0} absent from "
                  "census since 2026-11-27T16:00Z (fresh reads; no fix recorded)."}]
    assert not (mind / rel).exists()
    body = (mind / record).read_text()
    assert body == res["closed"][0]["reason"] + "\n\n## Original prompt\n\n" + text
    assert W.complete_keys(mind) == {KEY0: [record]}
    assert KEY0 not in _full_state(mind)["absent"]
    assert "Closed (1):" in W.render(res) and record in W.render(res)


def test_m8b_a_key_listed_again_resets_the_clock(plain_mind):
    rel = _filed_draft(plain_mind)
    _at(plain_mind, [], NOW + H)
    assert KEY0 in _full_state(plain_mind)["absent"]
    _at(plain_mind, FINDINGS[:1], NOW + 2 * H)
    assert KEY0 not in _full_state(plain_mind).get("absent", {})
    _at(plain_mind, [], NOW + 20 * H)
    res = _at(plain_mind, [], NOW + 26 * H)
    assert res["closed"] == [] and (plain_mind / rel).is_file()
    assert _full_state(plain_mind)["absent"][KEY0]["since"] == "2026-11-28T11:00Z"


@pytest.mark.parametrize("reads", [
    {"census": dict(OK, stale=True)}, {"census": dict(OK, partial=True)},
    {"census": dict(OK, ok=False)}, {"monitoring": OK}])
def test_m8b_a_stale_partial_or_unread_source_never_closes(plain_mind, reads):
    rel = _filed_draft(plain_mind)
    for h in (1, 30, 60):
        res = _at(plain_mind, [], NOW + h * H, reads=reads)
        assert res["closed"] == [] and (plain_mind / rel).is_file()
    assert KEY0 not in _full_state(plain_mind).get("absent", {})
    assert not (plain_mind / "complete").exists()


@pytest.mark.parametrize("claim", ["## {stem}\n- status: library-dev\n",
                                   "## other-slug\n- prompt: {rel}\n"])
def test_m8b_a_draft_claimed_in_active_md_is_kept(plain_mind, claim):
    rel = _filed_draft(plain_mind)
    (plain_mind / "active.md").write_text(
        "# Active\n\n" + claim.format(stem=Path(rel).stem, rel=rel))
    _at(plain_mind, [], NOW + H)
    res = _at(plain_mind, [], NOW + 26 * H)
    assert res["closed"] == [] and (plain_mind / rel).is_file()
    assert any(s["key"] == KEY0 and "claimed in active.md" in s["reason"]
               for s in res["skipped"]), res["skipped"]


def test_m8b_a_draft_with_no_source_key_header_is_untouched(plain_mind):
    rel = _filed_draft(plain_mind)
    text = (plain_mind / rel).read_text()
    (plain_mind / rel).write_text(re.sub(r"^Source-key: .*\n", "", text, flags=re.M))
    assert W.generated_keys((plain_mind / rel).read_text()) == set()
    _at(plain_mind, [], NOW + H)
    res = _at(plain_mind, [], NOW + 26 * H)
    assert res["closed"] == [] and (plain_mind / rel).is_file()
    assert _full_state(plain_mind).get("absent", {}) == {}


def test_m8b_a_record_name_clash_takes_a_hashed_name_and_overwrites_nothing(plain_mind):
    rel = _filed_draft(plain_mind)
    taken = plain_mind / "complete" / "2026" / "11" / f"{Path(rel).stem}.md"
    taken.parent.mkdir(parents=True)
    taken.write_text("someone else's record\n")
    _at(plain_mind, [], NOW + H)
    res = _at(plain_mind, [], NOW + 26 * H)
    import hashlib
    want = (f"complete/2026/11/{Path(rel).stem}_"
            f"{hashlib.sha1(KEY0.encode()).hexdigest()[:8]}.md")
    assert [r["record"] for r in res["closed"]] == [want]
    assert taken.read_text() == "someone else's record\n"
    assert (plain_mind / want).read_text().startswith("Closed by the maintenance writer")
    assert not (plain_mind / rel).exists()


def test_m8b_a_main_checkout_is_refused_before_any_close(main_mind, plain_mind):
    rel = _filed_draft(plain_mind)
    dest = main_mind / rel
    dest.parent.mkdir(parents=True)
    dest.write_text((plain_mind / rel).read_text())
    home = main_mind.parent / "home"
    home.mkdir(exist_ok=True)
    (home / W.STATE_NAME).write_text(json.dumps(
        {"version": 1, "keys": {}, "migrated": "x",
         "absent": {KEY0: {"since": "2026-11-26T00:00Z", "path": rel}}}))
    res = _at(main_mind, [], NOW + H)
    assert res["hold"] and res["closed"] == [] and dest.is_file()
    assert not (main_mind / "complete").exists()


def test_m8b_close_false_closes_nothing(plain_mind):
    """`close=False` (the keep-Heart-green lane's calls) closes no draft, even
    a release one whose key the release read has not listed for a day."""
    release_rel = _at(plain_mind, [_release_f(0, "judge")], NOW,
                      reads={"release": OK})["filed"][0]["path"]
    for h in (1, 26, 50):
        res = W.file_findings([], {"release": OK}, plain_mind, cap=0,
                              state_path=plain_mind.parent / "home" / W.STATE_NAME,
                              now=NOW + h * H, guard=False, only=set(), close=False)
        assert res["closed"] == []
    assert (plain_mind / release_rel).is_file()
    assert _full_state(plain_mind).get("absent", {}) == {}

# --- M8 follow-ups -------------------------------------------------------------------

def test_m8_a_key_closed_by_rule_b_that_comes_back_points_to_its_record(plain_mind):
    rel = _filed_draft(plain_mind)
    _at(plain_mind, [], NOW + H)
    closed = _at(plain_mind, [], NOW + 26 * H)["closed"]
    assert [r["key"] for r in closed] == [KEY0]
    back = _at(plain_mind, FINDINGS[:1], NOW + 30 * H)
    assert [r["key"] for r in back["filed"]] == [KEY0]
    assert back["filed"][0]["refiled_from"] == closed[0]["record"]
    text = (plain_mind / back["filed"][0]["path"]).read_text()
    assert (f"Previously filed and closed as `{closed[0]['record']}`; the key is listed "
            "again — read that record before starting.") in text


def test_m8_a_timing_ci_gate_finding_gets_the_gate_failure_recheck(plain_mind):
    f = _maintain.Finding(
        key="ci:ws_eps:Smoke Tests", source="timing", repo="ws_eps", paths=[],
        summary="[red] failing CI gate ws_eps: Smoke Tests — conclusion failure",
        witness=_maintain.MONITORING_WITNESS, tier_floor="judge", lane="any",
        evidence={"kind": "gate", "failure": "conclusion failure", "rows": []})
    rel = _at(plain_mind, [f], NOW, reads={"timing": OK})["filed"][0]["path"]
    text = (plain_mind / rel).read_text()
    assert "`batch maintain --dry-run --sources timing,monitoring`" in text
    assert "no longer failing" in text and "failing run's own log" in text
    assert "confirm the slowdown" not in text
    slow = _maintain.Finding(
        key="timing:gate:ws_eps:Tests", source="timing", repo="ws_eps", paths=[],
        summary="slow", witness=_maintain.TIMING_WITNESS, tier_floor="judge", lane="any",
        evidence={"kind": "gate", "rows": []})
    rel = _at(plain_mind, [slow], NOW, reads={"timing": OK})["filed"][0]["path"]
    assert "confirm the slowdown" in (plain_mind / rel).read_text()


def _green_heart(verdict="green", red=()):
    h = _green.from_doc({"verdict": verdict, "ts": TS, "repository_reasons": [],
                         "red_reasons": list(red)})
    h.update(source="fixture", why="", age_hours=1.0)
    return h


def test_m8_the_green_lane_never_closes_a_draft(plain_mind):
    """The lane reads `release` alone, so it cannot see another source still
    listing a key: it never closes (only the maintenance lane does)."""
    rel = _at(plain_mind, [_release_f(0, "judge")], NOW, reads={"release": OK})
    rel = rel["filed"][0]["path"]
    state = plain_mind.parent / "home" / W.STATE_NAME
    for h in (1, 26, 50):
        res = _green.run(plain_mind, _green_heart(), mode="file", cap=3, state_path=state,
                         now=NOW + h * H)
        assert res["closed"] == []
    assert (plain_mind / rel).is_file() and not (plain_mind / "complete").exists()
    assert "Closed (stale" not in _green.section(res)


# --- M8 review fixes ------------------------------------------------------------------

GREY_KEY = "ci:OrganA:tests"


def _mon_f(key=GREY_KEY):
    return _f(key, source="monitoring", repo="OrganA", tier="judge", lane="any", paths=[],
              summary="[red] ci_status: OrganA/workflows/tests — failure")


def _grey_board(status="grey"):
    return {"ts": TS, "monitoring": {"findings": [
        {"id": "ci_status:OrganA/workflows/tests:999", "family": "ci_status",
         "subject": "OrganA/workflows/tests", "status": status, "summary": "no data",
         "observed_at": TS, "fresh": True, "source": "snapshot",
         "evidence": {"run_id": 999}}]}}


def test_m8r_a_grey_board_row_carries_its_key_so_the_draft_is_kept(plain_mind):
    rel = _at(plain_mind, [_mon_f()], NOW, reads={"monitoring": OK})["filed"][0]["path"]
    reads = {"monitoring": dict(OK, data=_grey_board())}
    raw = _maintain.collect_raw(board=_grey_board(), sources=("monitoring",))
    assert raw["monitoring"] == []                         # not listed...
    carried = _maintain.carried_keys(raw, reads)
    assert GREY_KEY in carried                             # ...but carried
    for h in (1, 26, 50):
        res = _at(plain_mind, [], NOW + h * H, reads=reads, carried=carried)
        assert res["closed"] == []
    assert (plain_mind / rel).is_file()


def test_m8r_carried_keys_counts_stale_release_reasons_and_skips_unusable_reads():
    heart = _green.from_doc({"verdict": "red", "ts": TS, "repository_reasons": [],
                             "stale_reasons": ["RepoS: CI failure"]})
    assert _maintain.release_findings(heart) == []
    assert "ci:RepoS" in _maintain.carried_keys({}, {"release": dict(OK, data=heart)})
    assert _maintain.carried_keys({}, {"release": dict(OK, data=heart, stale=True)}) == set()
    assert _maintain.carried_keys({}, {"monitoring": dict(OK, data=_grey_board(),
                                                          partial=True)}) == set()


def test_m8r_the_cli_closes_nothing_a_grey_row_still_carries(plain_mind, tmp_path):
    rel = _at(plain_mind, [_mon_f()], NOW, reads={"monitoring": OK})["filed"][0]["path"]
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    (home / W.STATE_NAME).write_text(json.dumps(
        {"version": 1, "keys": {}, "migrated": W.LEGACY_STATE_NAME,
         "absent": {GREY_KEY: {"since": "2026-11-26T00:00Z", "path": rel}}}))
    board = tmp_path / "grey_board.json"
    board.write_text(json.dumps(_grey_board()))
    rc, out, err = _cli(["maintain", "--file", "--mind", str(plain_mind), "--sources",
                         "monitoring", "--board-json", str(board), "--home", str(home),
                         "--at", NOW.isoformat()])
    assert rc == 0, err
    assert "Closed (0):" in out and (plain_mind / rel).is_file()


def test_m8r_a_key_another_fresh_source_lists_keeps_the_draft(plain_mind):
    rel = _at(plain_mind, [_mon_f()], NOW, reads={"monitoring": OK})["filed"][0]["path"]
    also = _f(GREY_KEY, source="release", repo="OrganA", tier="judge", lane="any",
              paths=[], summary="OrganA: CI failure")
    reads = {"monitoring": OK, "release": OK}
    for h in (1, 26, 50):
        res = _at(plain_mind, [also], NOW + h * H, reads=reads)
        assert res["closed"] == []
    assert (plain_mind / rel).is_file()


def test_m8r_a_deferred_refile_is_not_held_back_again(plain_mind):
    other = _f("no_run:ws_alpha/imaging/other")
    rel = _at(plain_mind, FINDINGS[:1], NOW)["filed"][0]["path"]
    (plain_mind / rel).unlink()
    _at(plain_mind, FINDINGS[:1], NOW + H)
    deferred = _at(plain_mind, [other, FINDINGS[0]], NOW + 26 * H, cap={"judge": 1})
    assert [r["key"] for r in deferred["filed"]] == [other.key]
    assert any(s["key"] == KEY0 and "cap 1 reached" in s["reason"]
               for s in deferred["skipped"]), deferred["skipped"]
    nxt = _at(plain_mind, [other, FINDINGS[0]], NOW + 27 * H, cap={"judge": 1})
    assert [r["key"] for r in nxt["filed"]] == [KEY0]


def test_m8r_the_green_lane_refiles_a_lost_prompt_after_24h(plain_mind):
    state = plain_mind.parent / "home" / W.STATE_NAME
    red = ["RepoG: CI failure"]
    first = _green.run(plain_mind, _green_heart("red", red), mode="file", cap=3,
                       state_path=state, now=NOW)
    assert len(first["filed"]) == 1
    (plain_mind / first["filed"][0]).unlink()
    gone = _green.run(plain_mind, _green_heart("red", red), mode="file", cap=3,
                      state_path=state, now=NOW + H)
    assert gone["filed"] == []
    assert "gone since" in gone["findings"][0]["outcome"], gone["findings"][0]["outcome"]
    again = _green.run(plain_mind, _green_heart("red", red), mode="file", cap=3,
                       state_path=state, now=NOW + 26 * H)
    assert again["filed"] == first["filed"] and (plain_mind / again["filed"][0]).is_file()


def test_m8r_the_pointer_names_every_record_newest_month_first(plain_mind):
    rel = _at(plain_mind, FINDINGS[:1], NOW)["filed"][0]["path"]
    text = (plain_mind / rel).read_text()
    recs = ["complete/2026/09/a.md", "complete/2026/11/b.md", "complete/2026/10/c.md",
            "complete/2026/11/a.md"]
    for r in recs:
        (plain_mind / r).parent.mkdir(parents=True, exist_ok=True)
        (plain_mind / r).write_text("Closed.\n\n## Original prompt\n\n" + text)
    assert W.complete_keys(plain_mind)[KEY0] == [
        "complete/2026/11/a.md", "complete/2026/11/b.md", "complete/2026/10/c.md",
        "complete/2026/09/a.md"]
    (plain_mind / rel).unlink()
    _at(plain_mind, FINDINGS[:1], NOW + H)
    res = _at(plain_mind, FINDINGS[:1], NOW + 26 * H)
    assert res["filed"][0]["refiled_from"] == "complete/2026/11/a.md"
    body = (plain_mind / res["filed"][0]["path"]).read_text()
    assert ("Previously filed and closed as `complete/2026/11/a.md`, "
            "`complete/2026/11/b.md`, `complete/2026/10/c.md` +1 more; the key is listed "
            "again — read those records before starting.") in body


# --- M3b (PyAutoBrain#774): over-budget drafts ---------------------------------------

def _slow_board(complete=True, rows=True):
    over = [{"id": "unit:libalpha:tests/test_slow.py::test_a:3.12", "kind": "unit",
             "repo": "libalpha", "name": "tests/test_slow.py::test_a", "python": "3.12",
             "measured_s": 30.6, "budget_s": 5.0, "carried": False, "absent_reads": 0,
             "run_url": "https://ci.example/libalpha/1", "since": "2026-11-27"}]
    return {"ts": TS, "performance": {
        "over_budget": over if rows else [],
        "budget": {"complete": {"libalpha/3.12": complete, "libalpha/3.13": True}}},
        "monitoring": {"findings": []}}


SLOW_KEY = "slow:unit:libalpha:tests/test_slow.py"


def test_m3b_a_slow_draft_gets_the_slow_recheck_and_action_text(plain_mind):
    fs = _maintain.slow_findings(_slow_board())
    assert [f.key for f in fs] == [SLOW_KEY]
    rel = _at(plain_mind, fs, NOW, reads={"timing": OK})["filed"][0]["path"]
    text = (plain_mind / rel).read_text()
    assert W.RECHECK["slow"] in text
    assert "under 0.8 × its budget" in text and "never on one laptop run" in text
    assert "confirm the slowdown" not in text
    assert "Before → after:" in text and "Never raise a budget here" in text
    assert "Consequence: judge" in text
    imp = _maintain.Finding(
        key="timing:import:libbeta:pkgbeta", source="timing", repo="libbeta", paths=[],
        summary="[over budget] import pkgbeta (libbeta) — 2.9 s vs 2.5 s budget",
        witness=_maintain.SLOW_WITNESS, tier_floor="judge", lane="local-dev",
        evidence={"kind": "import", "action": _maintain.IMPORT_ACTION, "rows": []})
    rel = _at(plain_mind, [imp], NOW, reads={"timing": OK})["filed"][0]["path"]
    text = (plain_mind / rel).read_text()
    assert W.RECHECK["slow"] in text and "-X importtime" in text


def test_m3b_an_incomplete_budget_repos_slow_draft_is_never_closed(plain_mind):
    fs = _maintain.slow_findings(_slow_board())
    rel = _at(plain_mind, fs, NOW, reads={"timing": OK})["filed"][0]["path"]
    board = _slow_board(complete=False, rows=False)   # leg unread: its rows are gone
    reads = {"timing": _maintain.timing_read(dict(OK, data=board))}
    assert reads["timing"]["budget_incomplete"] == ["libalpha/3.12"]
    raw = _maintain.collect_raw(board=board, sources=("timing",))
    assert raw["timing"] == []
    carried = _maintain.carried_keys(raw, reads)
    assert type(carried) is set and SLOW_KEY not in carried   # a plain set...
    assert _maintain.read_carries(SLOW_KEY, reads)            # ...the read decides
    for h in (1, 26, 50):
        res = _at(plain_mind, [], NOW + h * H, reads=reads, carried=carried)
        assert res["closed"] == []
    assert (plain_mind / rel).is_file()
    # A complete budget with the rows gone closes it after the grace.
    board = _slow_board(complete=True, rows=False)
    reads = {"timing": _maintain.timing_read(dict(OK, data=board))}
    carried = _maintain.carried_keys({"timing": []}, reads)
    assert SLOW_KEY not in carried and not _maintain.read_carries(SLOW_KEY, reads)
    _at(plain_mind, [], NOW + 51 * H, reads=reads, carried=carried)
    res = _at(plain_mind, [], NOW + 76 * H, reads=reads, carried=carried)
    assert [c["key"] for c in res["closed"]] == [SLOW_KEY]


# --- M3b review fixes ----------------------------------------------------------------

@pytest.mark.parametrize("wrap", [
    lambda c: c, lambda c: frozenset() | c, lambda c: set(c), lambda c: c.copy(),
    lambda c: c - {"nothing"}, lambda c: c & c, lambda c: None])
def test_m3b_r_close_stale_reads_the_timing_read_however_carried_is_combined(plain_mind,
                                                                            wrap):
    fs = _maintain.slow_findings(_slow_board())
    rel = _at(plain_mind, fs, NOW, reads={"timing": OK})["filed"][0]["path"]
    board = _slow_board(complete=False, rows=False)
    reads = {"timing": dict(OK, data=board)}     # the plain board read is enough
    raw = _maintain.collect_raw(board=board, sources=("timing",))
    carried = wrap(_maintain.carried_keys(raw, reads))
    for h in (1, 26, 50):
        assert _at(plain_mind, [], NOW + h * H, reads=reads, carried=carried)["closed"] == []
    assert (plain_mind / rel).is_file()


def test_m3b_r_an_incomplete_repos_import_draft_is_never_closed(plain_mind):
    over = [{"id": "import:libalpha:pkgalpha:3.12", "kind": "import", "repo": "libalpha",
             "name": "pkgalpha", "python": "3.12", "measured_s": 2.9, "budget_s": 2.5}]
    board = dict(_slow_board(), performance=dict(_slow_board()["performance"],
                                                  over_budget=over))
    fs = _maintain.slow_findings(board)
    assert [f.key for f in fs] == ["timing:import:libalpha:pkgalpha"]
    rel = _at(plain_mind, fs, NOW, reads={"timing": OK})["filed"][0]["path"]
    gone = _slow_board(complete=False, rows=False)
    reads = {"timing": dict(OK, data=gone)}
    assert _maintain.read_carries("timing:import:libalpha:pkgalpha", reads)
    assert not _maintain.read_carries("timing:import:libbeta:pkgbeta", reads)
    for h in (1, 26, 50):
        assert _at(plain_mind, [], NOW + h * H, reads=reads,
                   carried=_maintain.carried_keys({"timing": []}, reads))["closed"] == []
    assert (plain_mind / rel).is_file()


FOLD_TEST = "tests/test_slow.py::test_a"


def _fold_board(over=True):
    b = _slow_board(rows=over)
    b["performance"]["unit"] = {"slowed_tests": [
        {"repo": "libalpha", "nodeid": FOLD_TEST, "seconds": 30.6, "prev_s": 5.0,
         "ratio": 6.1, "state": "warn", "python": "3.12"}]}
    return b


def test_m3b_r_an_existing_draft_for_a_folded_key_stops_the_slow_draft(plain_mind, tmp_path):
    # Yesterday's board: the regression alone, filed as its own timing:unit draft.
    old = _maintain.timing_findings(_fold_board(over=False))
    assert [f.key for f in old] == [f"timing:unit:libalpha:{FOLD_TEST}"]
    rel = _at(plain_mind, old, NOW, reads={"timing": OK})["filed"][0]["path"]
    # Today's: the test's file is over budget, so the regression folds.
    fs = _maintain.timing_findings(_fold_board())
    assert [f.key for f in fs] == [SLOW_KEY]
    assert _maintain.fold_needles(fs) == {SLOW_KEY: [SLOW_KEY,
                                                     f"timing:unit:libalpha:{FOLD_TEST}"]}
    board = tmp_path / "fold_board.json"
    board.write_text(json.dumps(_fold_board()))
    home = tmp_path / "home"
    rc, out, err = _cli(["maintain", "--file", "--json", "--mind", str(plain_mind),
                         "--sources", "timing", "--board-json", str(board), "--home",
                         str(home), "--at", NOW.isoformat()])
    assert rc == 0, err
    w = json.loads(out)["write"]
    assert w["filed"] == []
    assert [s["reason"] for s in w["skipped"] if s["key"] == SLOW_KEY] == [
        f"mentioned by {rel} — not filed (check it covers this)"]
    assert (plain_mind / rel).is_file()      # the folded key is carried: kept open


def test_m3b_r_an_under_budget_row_shows_heart_s_leave_threshold():
    over = [{"id": "import:libalpha:pkgalpha:3.12", "kind": "import", "repo": "libalpha",
             "name": "pkgalpha", "python": "3.12", "measured_s": 2.396, "budget_s": 2.5},
            {"id": "gate:libalpha/Tests", "kind": "gate", "repo": "libalpha",
             "name": "Tests", "python": None, "measured_s": 470.0, "budget_s": 480.0,
             "leave_s": 400.0},
            {"id": "gate:libalpha/Docs", "kind": "gate", "repo": "libalpha",
             "name": "Docs", "python": None, "measured_s": 500.0, "budget_s": 480.0}]
    board = {"ts": TS, "performance": {"over_budget": over,
                                       "budget": {"complete": {}, "leave_factor": 0.8}}}
    by = {f.key: f.summary for f in _maintain.slow_findings(board)}
    assert by["timing:import:libalpha:pkgalpha"] == (
        "[over budget] import pkgalpha (libalpha) — 2.4 s, budget 2.5 s (listed until "
        "< 2 s) on py 3.12")
    assert by["slow:gate:libalpha:Tests"].endswith(
        "470 s, budget 480 s (listed until < 400 s)")
    assert by["slow:gate:libalpha:Docs"].endswith("500 s vs 480 s budget")


def test_a_long_title_ends_at_a_word_and_says_it_was_cut():
    text = ("[over budget] 1 unit test in `test_widgets/point/model/test_point_family.py` "
            "(PyWidgets; slowest 153 s vs 5 s budget)")
    title = W._title_text(text)
    assert len(title) <= 91 and title.endswith("…")
    assert title[:-1] in text and text[len(title) - 1] in " (;"
    assert W._title_text("a short summary") == "a short summary"
