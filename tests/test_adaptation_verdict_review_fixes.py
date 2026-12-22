"""PyAutoBrain#880: the Fable 5.2 review of phase 15e (verdict proposals) and
the brief composer's Adaptation block, every finding fixed.

1. `adaptation rule` refuses in a shift session, the guard refuses it too,
   a comment-URL source is fetched and must hold the ruling verbatim, and a
   future date is refused.
2. The composer finds the boards from a linked (temporary) Mind worktree.
3. `--status` is required; `awaiting-compute-go` is not a ruling's status;
   `propose` names the verdict an earlier proposal already has.
4. Re-runs after a failed PR are idempotent (files reused, the open PR found
   by branch); a failed cross-link still returns the row op and a re-run
   completes it; `withdraw` undoes a closed-unmerged proposal or verdict PR.
5. Mid-shift, a parked campaign only removes Adaptation's picks; `brief
   --check` before Go still refuses it.
6. After the ruling the digest says the verdict PR waits for /prm.
7. A comment-URL ruling is dated the comment's day; `--day` on the CLI.
8. One campaign named twice (`tools,pulse:tools`) is refused.
9. `--slug` is validated; a reasoning line that looks like a field is refused.
10. Behavioural "the tick never proposes or rules"; the composer's write path
    and printed lines match origin/main's for a two-process brief.
11. `organ_check` runs the organ's campaigns loader too.

Fake mode or injected runners only: no git remote, no GitHub, no RAL.
"""

from __future__ import annotations

import datetime as _dt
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

import _shift_fixtures as sf
from _helpers import hold_clock
from _shift_fixtures import NOW, git, _batch  # noqa: F401
import _brief  # noqa: E402
import _mind_writer as mw  # noqa: E402
import _orchestrator as orch  # noqa: E402

BRAIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BRAIN / "agents" / "physiology"))
sys.path.insert(0, str(BRAIN / "bin"))
import process_adaptation as pa  # noqa: E402
import shift_worker_guard as swg  # noqa: E402
import test_adaptation_step_executor as tse  # noqa: E402
import test_adaptation_verdict as tav  # noqa: E402
import test_physiology_adaptation as tpa  # noqa: E402
from test_adaptation_verdict import (P6_CAMPAIGN, P6_EVIDENCE, P6_REASONING,  # noqa: E402
                                     P6_RULING, P6_STEP, needs_organs)

SRC = "https://github.com/example-org/example-mind/issues/9#issuecomment-123"


@pytest.fixture(autouse=True)
def _no_shift_env(monkeypatch):
    for k in ("PYAUTO_SHIFT_WORKER", "PYAUTO_SHIFT_LEDGER_DIR", "PYAUTO_SHIFT_BRIEF"):
        monkeypatch.delenv(k, raising=False)


class Gh(tse.FakeGh):
    """`gh` that also answers a comment read (`gh api repos/.../comments/N`)."""

    def __init__(self, view=None, comment=None, rc=0, comment_rc=0):
        super().__init__(view, rc)
        self.comment, self.comment_rc = comment, comment_rc

    def __call__(self, argv, stdin=None):
        if argv[:1] == ["api"] and "/comments/" in argv[1] or \
                argv[:1] == ["api"] and "/reviews/" in argv[1]:
            self.calls.append((list(argv), stdin))
            return subprocess.CompletedProcess(argv, self.comment_rc,
                                               json.dumps(self.comment or {}), "")
        return super().__call__(argv, stdin)


def _comment(body, at="2026-12-19T22:10:00Z", url=SRC):
    return {"body": body, "created_at": at, "html_url": url}


def _wt(tmp_path, name="wt_v"):
    return tav._copy(tmp_path / "PyAutoPulse", tmp_path / name)


# --- 1. a shift worker cannot rule; the source is checked ---------------------------

@needs_organs
@pytest.mark.parametrize("env", ["PYAUTO_SHIFT_WORKER", "PYAUTO_SHIFT_LEDGER_DIR"])
def test_rule_refuses_in_a_shift_session(tmp_path, monkeypatch, env):
    """The reviewer's reproduction: a worker-invented ruling dated 2099 was
    indexed. Now refused before anything is read or written."""
    mind, _ = tav._ruled_p6(tmp_path)
    wt = _wt(tmp_path)
    monkeypatch.setenv(env, "1" if env == "PYAUTO_SHIFT_WORKER" else str(tmp_path / "ledger"))
    gh = Gh(tse.MERGED)
    out = pa.rule(P6_STEP, "Accept. (worker-invented)", "chat 2026-11-02", mind=mind,
                  worktree=wt, gh=gh, status="active", fake=True)
    assert not out["ok"] and env in out["why"] and "human's own session" in out["why"], out
    assert gh.calls == [] and not list((wt / "decisions").glob("*.md"))
    assert out["ops"] == [] and not out["queued"]


@needs_organs
def test_withdraw_refuses_in_a_shift_session(tmp_path, monkeypatch):
    mind, _ = tav._ruled_p6(tmp_path)
    monkeypatch.setenv("PYAUTO_SHIFT_WORKER", "1")
    out = pa.withdraw(P6_STEP, mind, gh=Gh({"state": "CLOSED"}))
    assert not out["ok"] and "PYAUTO_SHIFT_WORKER" in out["why"], out


@pytest.mark.parametrize("command", [
    "bin/pyauto-brain adaptation rule pulse-x-y --ruling yes --source 'chat 2026-12-20'",
    "pyauto-brain adaptation rule s --status active",
    "/x/PyAutoBrain/bin/pyauto-brain adaptation withdraw s",
    "python3 bin/adaptation.py rule s --ruling yes",
    "cd /x && ~/venv/PyAuto313/bin/python /x/bin/adaptation.py withdraw s",
    "env A=1 bash -c 'pyauto-brain adaptation rule s'",
])
def test_the_guard_refuses_rule_and_withdraw_in_a_worker(monkeypatch, command):
    monkeypatch.setenv("PYAUTO_SHIFT_WORKER", "1")
    payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": command}})
    why = swg.check_payload(payload)
    assert why and "adaptation" in why and "human" in why, (command, why)


@pytest.mark.parametrize("command", [
    "bin/pyauto-brain adaptation propose s --worktree w --title t",
    "bin/pyauto-brain adaptation status",
    "pyauto-brain adaptation resume s --dry-run",
])
def test_the_guard_allows_the_workers_adaptation_verbs(monkeypatch, command):
    monkeypatch.setenv("PYAUTO_SHIFT_WORKER", "1")
    payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": command}})
    assert swg.check_payload(payload) is None


def test_the_guard_never_judges_the_humans_session(monkeypatch):
    monkeypatch.delenv("PYAUTO_SHIFT_WORKER", raising=False)
    payload = json.dumps({"tool_name": "Bash",
                          "tool_input": {"command": "pyauto-brain adaptation rule s"}})
    assert swg.check_payload(payload) is None


@needs_organs
def test_a_future_chat_date_is_refused(tmp_path):
    mind, _ = tav._ruled_p6(tmp_path)
    wt = _wt(tmp_path)
    gh = Gh(tse.MERGED)
    out = pa.rule(P6_STEP, P6_RULING, "chat 2099-01-01", mind=mind, worktree=wt, gh=gh,
                  status="complete", fake=True)
    assert not out["ok"] and "in the future" in out["why"], out
    assert gh.calls == [] and not list((wt / "decisions").glob("*.md"))
    out = pa.rule(P6_STEP, P6_RULING, "chat 2026-02-30", mind=mind, worktree=wt, gh=gh,
                  status="complete", fake=True)
    assert not out["ok"] and "not a date" in out["why"], out


@needs_organs
def test_a_comment_url_ruling_must_appear_verbatim_in_the_fetched_comment(tmp_path):
    mind, _ = tav._ruled_p6(tmp_path)
    wt = _wt(tmp_path)
    gh = Gh(tse.MERGED, _comment("Thanks. I accept them,\nno follow up."))
    out = pa.rule(P6_STEP, "I accept them, and start phase 7.", SRC, mind=mind, worktree=wt,
                  gh=gh, status="complete", fake=True)
    assert not out["ok"] and "not in the comment" in out["why"], out
    assert ["api", "repos/example-org/example-mind/issues/comments/123"] in \
        [a for a, _ in gh.calls]
    assert not list((wt / "decisions").glob("*.md"))
    # Verbatim (whitespace runs aside): accepted.
    out = pa.rule(P6_STEP, P6_RULING, SRC, mind=mind, worktree=wt, gh=gh,
                  status="complete", fake=True)
    assert out["ok"], out


@needs_organs
@pytest.mark.parametrize("comment, rc, why", [
    (None, 1, "cannot read the comment"),
    ({"body": "I accept them, no follow up.", "created_at": "2026-12-19T10:00:00Z",
      "html_url": "https://github.com/example-org/example-mind/issues/10#issuecomment-123"},
     0, "does not match"),
    ({"created_at": "2026-12-19T10:00:00Z", "html_url": SRC}, 0, "cannot read the comment"),
])
def test_an_unreadable_or_mismatched_comment_is_refused(tmp_path, comment, rc, why):
    mind, _ = tav._ruled_p6(tmp_path)
    wt = _wt(tmp_path)
    out = pa.rule(P6_STEP, P6_RULING, SRC, mind=mind, worktree=wt,
                  gh=Gh(tse.MERGED, comment, comment_rc=rc), status="complete", fake=True)
    assert not out["ok"] and why in out["why"], out
    assert not list((wt / "decisions").glob("*.md"))


@pytest.mark.parametrize("src, api", [
    ("https://github.com/o/r/pull/4#discussion_r55", "repos/o/r/pulls/comments/55"),
    ("https://github.com/o/r/pull/4#pullrequestreview-66", "repos/o/r/pulls/4/reviews/66"),
    ("https://github.com/o/r/issues/4#issuecomment-77", "repos/o/r/issues/comments/77"),
])
def test_each_comment_kind_is_read_from_its_endpoint(src, api):
    gh = Gh(comment={"body": "yes", "submitted_at": "2026-12-01T01:00:00Z",
                     "html_url": src})
    got, why = pa.read_comment(gh, src)
    assert not why and got == {"body": "yes", "day": "2026-12-01"}
    assert gh.calls[0][0] == ["api", api]


# --- 2. boards from a linked Mind worktree ------------------------------------------

def _git_ok(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True,
                          check=True)


def test_the_composer_finds_the_boards_from_a_linked_mind_worktree(tmp_path):
    """`/shift` composes from a temporary Mind worktree with no boards beside
    it: the boards are read beside the main Mind checkout."""
    import test_batch_maintenance_brief as mb
    import test_batch_process_brief as pb
    organs = tmp_path / "organs"
    tpa.boards(organs)                              # boards beside the MAIN Mind
    main = mb._mk(organs / "PyAutoMind")
    (main / "goals.md").write_text(pb.GOALS, encoding="utf-8")
    (main / "draft" / ".keep").write_text("")
    (main / "active" / ".keep").write_text("")
    _git_ok(main, "init", "-q", "-b", "main")
    _git_ok(main, "add", "-A")
    _git_ok(main, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit",
            "-q", "-m", "seed")
    wt = tmp_path / "tmp" / "mind-wt"
    _git_ok(main, "worktree", "add", "-q", "--detach", str(wt))
    assert not (wt.parent / "PyAutoPulse").exists()
    assert pa.main_checkout(wt) == main.absolute()
    assert pa.main_checkout(main) is None
    assert pa.board_roots(wt)["pulse"] == organs / "PyAutoPulse"
    assert _batch.campaign_refusals(wt, ["tools", "insight:hard"]) == []
    assert _brief.campaign_errors(tpa._brief_naming("tools"), wt) == []
    rc, _, err = pb._new(tmp_path, wt, "--issue", mb.ISSUE, "--campaigns", "tools",
                         shares="growth=70,adaptation=30")
    assert rc == 0, err
    assert "        - tools" in (tmp_path / "brief.md").read_text()


def test_a_task_bundles_symlinked_mind_still_reads_its_sibling_boards(tmp_path):
    bundle = tmp_path / "bundle"
    tpa.boards(bundle)
    real = tmp_path / "elsewhere" / "PyAutoMind"
    real.mkdir(parents=True)
    shutil.rmtree(bundle / "PyAutoMind")
    (bundle / "PyAutoMind").symlink_to(real)
    assert pa.board_roots(bundle / "PyAutoMind")["pulse"] == bundle / "PyAutoPulse"


# --- 3. --status is required; propose names an earlier verdict ----------------------

@needs_organs
@pytest.mark.parametrize("status", [None, "", "awaiting-compute-go", "awaiting-ruling", "bogus"])
def test_rule_refuses_without_a_ruling_status(tmp_path, status):
    mind, _ = tav._ruled_p6(tmp_path)
    wt = _wt(tmp_path)
    gh = Gh(tse.MERGED)
    out = pa.rule(P6_STEP, P6_RULING, "chat 2026-11-02", mind=mind, worktree=wt, gh=gh,
                  status=status, fake=True)
    assert not out["ok"] and "--status is required" in out["why"], out
    assert gh.calls == [] and not list((wt / "decisions").glob("*.md"))


def test_the_cli_requires_status_and_offers_no_compute_go(tmp_path, capsys):
    import adaptation as cli
    base = ["rule", "x", "--ruling", "yes", "--source", "chat 2026-11-02",
            "--worktree", str(tmp_path), "--mind", str(tmp_path)]
    with pytest.raises(SystemExit) as e:
        cli.main(base)
    assert e.value.code == 2 and "--status" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        cli.main(base + ["--status", "awaiting-compute-go"])
    assert "awaiting-compute-go" not in pa.RULING_STATUSES and "complete" in pa.RULING_STATUSES


@needs_organs
def test_the_verdict_pr_body_shows_the_status_beside_the_ruling(tmp_path):
    mind, _ = tav._ruled_p6(tmp_path)
    out = pa.rule(P6_STEP, P6_RULING, "chat 2026-11-02", mind=mind, worktree=_wt(tmp_path),
                  gh=Gh(tse.MERGED), status="complete", fake=True)
    assert out["ok"] and out["status"] == "complete", out
    [create] = [c for c in out["commands"] if c[:3] == ["gh", "pr", "create"]]
    body = create[create.index("--body") + 1]
    assert f"> {P6_RULING}\n" in body
    assert "Campaign status set by this ruling: `complete`" in body


# --- 4. idempotent re-runs, the cross-link, withdraw -------------------------------

class Runner:
    """A real-mode `run(argv, cwd)` for `_open_pr`: answers each command,
    fails the ones named, and records every call."""

    def __init__(self, branch, fail=(), listed=""):
        self.branch, self.fail, self.listed, self.calls = branch, set(fail), listed, []
        self.staged = True

    def __call__(self, argv, cwd):
        self.calls.append((list(argv), Path(cwd)))
        head = " ".join(argv[:3])
        if head in self.fail:
            return 1, "HTTP 502"
        if argv[:3] == ["git", "rev-parse", "--abbrev-ref"]:
            return 0, self.branch(Path(cwd)) if callable(self.branch) else self.branch
        if argv[:4] == ["git", "diff", "--cached", "--quiet"]:
            return (1 if self.staged else 0), ""
        if argv[:2] == ["git", "commit"]:
            self.staged = False
            return 0, ""
        if argv[:3] == ["gh", "pr", "list"]:
            return 0, self.listed
        if argv[:3] == ["gh", "pr", "create"]:
            n = 500 + len(self.calls)
            repo = "PyAutoInsight" if "Insight" in argv[argv.index("--repo") + 1] else \
                "PyAutoPulse"
            return 0, f"https://github.com/{tav._owner()}/{repo}/pull/{n}\n"
        return 0, ""

    def ran(self, head):
        return [a for a, _ in self.calls if " ".join(a[:3]) == head]


@needs_organs
def test_a_failed_proposal_pr_leaves_the_files_and_a_rerun_reuses_them(tmp_path):
    mind = tav._p6(tmp_path)
    wt = tav._copy(tmp_path / "PyAutoPulse", tmp_path / "wt_p")
    slug = "pulse-lifecycle-p6-delaunay-hilbert-20261102-0900"
    kw = dict(worktree=wt, title="Delaunay roughness is intrinsic", evidence=P6_EVIDENCE,
              reasoning=P6_REASONING, slug=slug, day="2026-11-02", fake=False)
    run = Runner(f"adaptation/{slug}", fail={"gh pr create"})
    res = pa.propose(P6_STEP, mind, run=run, **kw)
    assert not res["ok"] and "re-run the same `adaptation propose`" in res["why"], res
    pid = "lifecycle-p6-delaunay-hilbert"
    assert (wt / "proposals" / f"{pid}.md").is_file()
    assert pa.campaign_status_in((wt / "campaigns.yaml").read_text(),
                                 P6_CAMPAIGN) == "awaiting-ruling"
    assert run.ran("git commit -q") and run.ran("git push -q")
    # Re-run: the file is reused, nothing new to commit, the PR opens.
    run.fail = set()
    res = pa.propose(P6_STEP, mind, run=run, **kw)
    assert res["ok"], res
    assert len(run.ran("git commit -q")) == 1
    assert "/PyAutoPulse/pull/" in res["pr"] and len(res["ops"]) == 2


@needs_organs
def test_a_rerun_finds_the_open_pr_by_its_branch(tmp_path):
    mind = tav._p6(tmp_path)
    wt = tav._copy(tmp_path / "PyAutoPulse", tmp_path / "wt_p")
    slug = "pulse-lifecycle-p6-delaunay-hilbert-20261102-0900"
    open_pr = f"https://github.com/{tav._owner()}/PyAutoPulse/pull/41"
    run = Runner(f"adaptation/{slug}", listed=open_pr + "\n")
    run.staged = False
    res = pa.propose(P6_STEP, mind, worktree=wt, title="t", evidence=P6_EVIDENCE,
                     reasoning=P6_REASONING, slug=slug, day="2026-11-02", fake=False, run=run)
    assert res["ok"] and res["pr"] == open_pr, res
    assert run.ran("gh pr create") == [] and run.ran("git commit -q") == []


@needs_organs
def test_a_failed_verdict_pr_leaves_the_ruling_and_a_rerun_reuses_it(tmp_path):
    mind, _ = tav._ruled_p6(tmp_path)
    wt = _wt(tmp_path)
    run = Runner("adaptation/pulse-lifecycle-p6-delaunay-hilbert-20261102-0900-verdict",
                 fail={"git push -q"})
    kw = dict(mind=mind, worktree=wt, gh=Gh(tse.MERGED), status="complete", fake=False)
    out = pa.rule(P6_STEP, P6_RULING, "chat 2026-11-02", run=run, **kw)
    assert not out["ok"] and "re-run the same `adaptation rule`" in out["why"], out
    assert out["ops"] == []
    vid = "lifecycle-p6-delaunay-hilbert-verdict"
    assert (wt / "decisions" / f"{vid}.md").is_file()
    run.fail = set()
    out = pa.rule(P6_STEP, P6_RULING, "chat 2026-11-02", run=run, **kw)
    assert out["ok"], out
    assert [d["id"] for d in tav._indexed(wt, "pulse")].count(vid) == 1
    assert len(out["ops"]) == 1 and out["prs"]
    # A different ruling over the same worktree is refused, never mixed in.
    other = pa.rule(P6_STEP, "Something else.", "chat 2026-11-02", run=run, **kw)
    assert not other["ok"] and "it is not this ruling" in other["why"], other


@needs_organs
def test_a_failed_cross_link_returns_the_row_op_and_a_rerun_completes_it(tmp_path):
    mind, res = tav._ruled_p6(tmp_path, routes=("pulse", "insight"))
    wt = _wt(tmp_path)
    other = tav._copy(tmp_path / "PyAutoInsight", tmp_path / "wt_x")
    base = "adaptation/pulse-lifecycle-p6-delaunay-hilbert-20261102-0900-verdict"
    fails = {"pr": True}

    class XRunner(Runner):
        def __call__(self, argv, cwd):
            if Path(cwd) == other and argv[:3] == ["gh", "pr", "create"] and fails["pr"]:
                self.calls.append((list(argv), Path(cwd)))
                return 1, "HTTP 502"
            return super().__call__(argv, cwd)

        @property
        def staged(self):
            return True

        @staged.setter
        def staged(self, value):
            pass

    run = XRunner(lambda cwd: base + ("-xlink" if cwd == other else ""))
    kw = dict(mind=mind, worktree=wt, other_worktree=other, gh=Gh(tse.MERGED),
              status="complete", fake=False, run=run)
    out = pa.rule(P6_STEP, P6_RULING, "chat 2026-11-02", **kw)
    assert not out["ok"] and "the cross-link PR failed" in out["why"], out
    assert len(out["prs"]) == 1 and len(out["ops"]) == 1
    assert f"- workspace-pr: {out['prs'][0]}\n" in out["ops"][0]["new"]
    tav._apply(mind, out["ops"])
    # resume will not close a ruled row whose card routes to both boards
    # until the cross-link PR is on it.
    gh = Gh(tse.MERGED)
    half = pa.resume(P6_STEP, mind, gh=gh, body_dir=tmp_path / "b")
    assert not half["ok"] and "names no cross-link PR" in half["why"], half
    assert gh.calls == []
    fails["pr"] = False
    done = pa.rule(P6_STEP, P6_RULING, "chat 2026-11-02", **kw)
    assert done["ok"] and len(done["prs"]) == 1 and "PyAutoInsight" in done["prs"][0], done
    tav._apply(mind, done["ops"])
    row = pa.find_step(mind, P6_STEP)
    assert len(row["prs"]) == 3 and row["prs"][2] == done["prs"][0]
    assert pa.resume(P6_STEP, mind, gh=Gh(tse.MERGED), body_dir=tmp_path / "b")["ok"]


@needs_organs
@pytest.mark.parametrize("state, why", [
    ("OPEN", "close it unmerged first"),
    ("MERGED", "a merged proposal is read, not withdrawn: rule it"),
])
def test_withdraw_refuses_an_open_or_merged_proposal_pr(tmp_path, state, why):
    mind, _ = tav._ruled_p6(tmp_path)
    out = pa.withdraw(P6_STEP, mind, gh=Gh({"state": state}))
    assert not out["ok"] and why in out["why"], out
    assert out["ops"] == [] and out["close"] == ""


@needs_organs
def test_withdraw_closes_a_proposal_row_whose_pr_closed_unmerged(tmp_path):
    mind = tav._p6(tmp_path)
    res, _wt_p = tav._propose_p6(mind, tmp_path)
    tav._apply(mind, res["ops"])                 # the PR closed unmerged: main untouched
    out = pa.withdraw(P6_STEP, mind, gh=Gh({"state": "CLOSED"}), day="2026-11-03",
                      body_dir=tmp_path / "b")
    assert out["ok"] and out["kind"] == "proposal", out
    assert out["close"].startswith(f"python3 scripts/lifecycle.py close {res['slug']} "
                                   "--date 2026-11-03 --pr PyAutoPulse#")
    assert "closed unmerged" in Path(out["body"]).read_text()
    # A proposal that reached main is ruled, not withdrawn.
    (tmp_path / "two").mkdir()
    mind2, _ = tav._ruled_p6(tmp_path / "two")
    out = pa.withdraw(P6_STEP, mind2, gh=Gh({"state": "CLOSED"}))
    assert not out["ok"] and "rule it instead" in out["why"], out


@needs_organs
def test_withdraw_returns_a_closed_verdict_row_to_awaiting_ruling(tmp_path):
    mind, _ = tav._ruled_p6(tmp_path)
    out = pa.rule(P6_STEP, P6_RULING, "chat 2026-11-02", mind=mind, worktree=_wt(tmp_path),
                  gh=Gh(tse.MERGED), status="complete", fake=True)
    tav._apply(mind, out["ops"])
    before = pa.find_step(mind, P6_STEP)
    assert before["verdict"] and len(before["prs"]) == 2
    wd = pa.withdraw(P6_STEP, mind, gh=Gh({"state": "CLOSED"}))
    assert wd["ok"] and wd["kind"] == "verdict", wd
    tav._apply(mind, wd["ops"])
    row = pa.find_step(mind, P6_STEP)
    assert row["status"] == "awaiting-ruling" and not row["verdict"]
    assert row["prs"] == before["prs"][:1]
    # The human can rule again, in a fresh worktree.
    again = pa.rule(P6_STEP, P6_RULING, "chat 2026-11-02", mind=mind,
                    worktree=_wt(tmp_path, "wt_v2"), gh=Gh(tse.MERGED), status="active",
                    fake=True)
    assert again["ok"], again


def test_the_cli_withdraw_prints_the_op_and_writes_ops_out(tmp_path, capsys, monkeypatch):
    import adaptation as cli
    op = [{"op": "edit", "path": "active.md", "task": "s", "old": "a", "new": "b"}]
    monkeypatch.setattr(pa, "withdraw", lambda step, mind, **kw: {
        "ok": True, "why": "", "step": step, "slug": "x", "kind": "verdict", "prs": [],
        "ops": op, "close": "", "body": ""})
    rc = cli.main(["withdraw", "s", "--mind", str(tmp_path), "--ops-out",
                   str(tmp_path / "ops.json")])
    assert rc == 0 and json.loads((tmp_path / "ops.json").read_text()) == op
    assert "temporary Mind worktree on origin/main" in capsys.readouterr().out


# --- 5. a parked campaign gates only Adaptation's picks mid-shift --------------------

def _shift_brief(tmp_path, campaigns=("hard",)):
    b = tmp_path / f"shift-{'-'.join(campaigns)}.md"
    b.write_text(tse.BRIEF.format(half="am", issue=tse.ISSUE).replace(
        "        - hard\n", "".join(f"        - {c}\n" for c in campaigns)))
    return b


def test_a_parked_campaign_does_not_refuse_the_brief_mid_shift(tmp_path):
    mind = tpa.boards(tmp_path, insight_status="awaiting-ruling")
    brief = _shift_brief(tmp_path)
    # Before Go, `brief --check` still refuses it ...
    res = _brief.check(brief, mind)
    assert not res["ok"] and any("hard (insight) — not eligible" in e for e in res["errors"])
    # ... but mid-shift the tick opens the brief; Adaptation just has no pick.
    ok, why, rec = orch.brief_open(brief, mind, NOW + _dt.timedelta(minutes=5))
    assert ok, why
    assert pa.PROCESS.candidates(mind, rec) == []
    assert "awaiting-ruling" in pa.PROCESS.digest_line(rec, mind)
    # A campaign on neither board is still refused at every tick.
    ok, why, _ = orch.brief_open(_shift_brief(tmp_path, ("nowhere",)), mind,
                                 NOW + _dt.timedelta(minutes=5))
    assert not ok and "on neither the Pulse nor the Insight board" in why


# --- 6. after the ruling the digest no longer asks for one ----------------------------

def test_the_digest_after_the_ruling_says_the_verdict_pr_waits_for_prm(tmp_path):
    mind = tpa.boards(tmp_path, insight_status="awaiting-ruling")   # board: verdict unmerged
    prop = "https://github.com/example-org/PyAutoInsight/pull/5"
    vpr = "https://github.com/example-org/PyAutoInsight/pull/6"
    (mind / "active.md").write_text(
        "# Active\n\n## insight-hard-phase1-20261104-0900\n"
        "- adaptation-step: insight/hard/phase1\n- status: awaiting-merge\n"
        "- proposal: PyAutoInsight/proposals/hard-phase1.md\n"
        f"- workspace-pr: {prop}\n- prompt: active/insight-hard-phase1-20261104-0900.md\n"
        "- verdict: PyAutoInsight/decisions/hard-phase1-verdict.md\n"
        f"- workspace-pr: {vpr}\n")
    line = pa.PROCESS.digest_line(tpa._brief_naming("hard"), mind)
    assert "your ruling" not in line and "awaiting-ruling" not in line, line
    assert f"the verdict PR {vpr} waits for your /prm" in line
    assert "pyauto-brain adaptation resume insight-hard-phase1" in line
    [rec] = [r for r in pa.PROCESS.report(mind, tpa._brief_naming("hard"))
             if r["task"] == "phase1"]
    assert "the human ruled" in rec["reason"] and vpr in rec["reason"]
    camp = pa.resolve(pa.board(mind), "hard")
    assert "the human ruled" in pa.campaign_reason(camp)


# --- 7. a URL ruling is dated the comment's day; --day on the CLI ---------------------

@needs_organs
def test_a_comment_url_ruling_is_dated_the_day_the_comment_was_posted(tmp_path):
    mind, _ = tav._ruled_p6(tmp_path)
    wt = _wt(tmp_path)
    gh = Gh(tse.MERGED, _comment("Accept.", at="2026-11-02T23:30:00Z"))
    out = pa.rule(P6_STEP, "Accept.", SRC, mind=mind, worktree=wt, gh=gh, status="active",
                  fake=True)
    assert out["ok"] and out["day"] == "2026-11-02", out
    [entry] = [d for d in tav._indexed(wt, "pulse") if d["kind"] == "verdict"]
    assert entry["date"] == "2026-11-02"
    assert f"Decision source: {SRC}\n" in (wt / "decisions" / f"{entry['id']}.md").read_text()
    assert pa.campaign_status_in((wt / "campaigns.yaml").read_text(), P6_CAMPAIGN) == "active"


@needs_organs
@pytest.mark.parametrize("day, ok", [("2026-11-03", True), ("2026-11-05", False)])
def test_day_may_differ_from_the_comment_by_one_day_only(tmp_path, day, ok):
    mind, _ = tav._ruled_p6(tmp_path)
    wt = _wt(tmp_path)
    gh = Gh(tse.MERGED, _comment("Accept.", at="2026-11-02T23:30:00Z"))
    out = pa.rule(P6_STEP, "Accept.", SRC, mind=mind, worktree=wt, gh=gh, status="active",
                  day=day, fake=True)
    assert out["ok"] is ok, out
    if ok:
        assert out["day"] == day
    else:
        assert "not the day the comment was posted" in out["why"]


def test_the_cli_passes_day_to_rule(tmp_path, monkeypatch):
    import adaptation as cli
    seen = {}

    def fake_rule(*a, **kw):
        seen.update(kw)
        return {"ok": False, "why": "x", "step": "s", "ops": [], "queued": False, "prs": []}
    monkeypatch.setattr(pa, "rule", fake_rule)
    cli.main(["rule", "s", "--ruling", "yes", "--source", SRC, "--status", "active",
              "--day", "2026-12-19", "--worktree", str(tmp_path), "--mind", str(tmp_path)])
    assert seen["day"] == "2026-12-19" and seen["status"] == "active"


@needs_organs
def test_a_chat_day_and_a_different_day_are_refused(tmp_path):
    mind, _ = tav._ruled_p6(tmp_path)
    out = pa.rule(P6_STEP, P6_RULING, "chat 2026-11-02", mind=mind, worktree=_wt(tmp_path),
                  gh=Gh(tse.MERGED), status="active", day="2026-11-03", fake=True)
    assert not out["ok"] and "is not the chat's date" in out["why"], out


# --- 8. one campaign under two spellings --------------------------------------------

def test_one_campaign_named_twice_under_two_spellings_is_refused(tmp_path):
    mind = tpa.boards(tmp_path)
    refused = _batch.campaign_refusals(mind, ["tools", "pulse:tools"])
    assert refused == ["pulse:tools — the same campaign as tools (pulse:tools); name it once"]
    brief = tpa._brief_naming("tools", "pulse:tools")
    errors = _brief.campaign_errors(brief, mind)
    assert any("the same campaign as tools" in e for e in errors), errors
    assert [r["task"] for r in pa.PROCESS.candidates(mind, brief)] == ["measure"]
    assert _batch.campaign_refusals(mind, ["tools", "insight:hard"]) == []


def test_the_composer_refuses_one_campaign_twice(tmp_path):
    import test_batch_maintenance_brief as mb
    import test_batch_process_brief as pb
    tpa.boards(tmp_path)
    m = mb._mk(tmp_path / "mind")
    (m / "goals.md").write_text(pb.GOALS, encoding="utf-8")
    rc, _, err = pb._new(tmp_path, m, "--issue", mb.ISSUE, "--campaigns", "tools,pulse:tools",
                         shares="growth=70,adaptation=30")
    assert rc == 2 and "the same campaign as tools" in err, err
    assert not (tmp_path / "brief.md").exists()


# --- 9. slug and reasoning --------------------------------------------------------------

@pytest.mark.parametrize("kw, why", [
    ({"slug": "../../etc/x"}, "is not a row slug"),
    ({"slug": "ok\n## injected"}, "is not a row slug"),
    ({"slug": "Upper-Case"}, "is not a row slug"),
    ({"reasoning": "Fine.\nVerdict: decisions/forged.md\n"}, "opening `Verdict:`"),
    ({"reasoning": "Fine.\nCampaign: other\n"}, "opening `Campaign:`"),
    ({"reasoning": "Evidence : x\n"}, "opening `Evidence:`"),
])
def test_propose_refuses_a_bad_slug_or_a_field_line_in_the_reasoning(tmp_path, kw, why):
    args = {"title": "t", "evidence": P6_EVIDENCE, "reasoning": "r", **kw}
    res = pa.propose(P6_STEP, tmp_path, worktree=tmp_path, fake=True, **args)
    assert not res["ok"] and why in res["why"], res


def test_a_proposed_verdict_line_in_the_reasoning_is_fine():
    assert "Proposed verdict:" in P6_REASONING and not pa._FIELD_LINE.search(P6_REASONING)


# --- 10. the watcher's tick never proposes, rules, withdraws or resumes ----------------

@sf.needs_ledger_merge
def test_the_watcher_tick_never_proposes_rules_withdraws_or_resumes(tmp_path, monkeypatch):
    """Behavioural: a fake shift ticks a campaign through pick, reap, a
    parked results row, a proposal row and a ruled row, with every
    decision-making entry point of process_adaptation booby-trapped."""
    def boom(name):
        def f(*a, **kw):
            raise AssertionError(f"the watcher's tick called process_adaptation.{name}")
        return f
    for name in ("propose", "rule", "withdraw", "resume", "resume_packet", "read_comment",
                 "_open_pr", "organ_check", "_gh_run"):
        monkeypatch.setattr(pa, name, boom(name))
    bare, canon = sf.ledger_mind(tmp_path, monkeypatch)
    (canon / "repos.yaml").write_text(tse.REPOS_YAML)
    (canon / "active.md").write_text("# Active\n")
    (canon / "queue.md").write_text("# Queue\n")
    sf.push(canon)
    tse._boards(tmp_path)
    producer = tmp_path / tse.PRODUCER
    producer.mkdir()
    git(producer, "init", "-q", "-b", "main")
    (producer / "README.md").write_text("producer\n")
    git(producer, "add", "-A")
    git(producer, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q",
        "-m", "seed")
    home = tmp_path / "home"
    sp = tse.StepSpawner(producer, canon)

    def tick(minutes, name):
        b = tmp_path / f"{name}.md"
        if not b.exists():
            b.write_text(tse.BRIEF.format(half=name, issue=tse.ISSUE))
        return orch.tick(b, canon, home=home, now=NOW + _dt.timedelta(minutes=minutes),
                         spawner=sp, agents=tse._Agents(), health=lambda u: "HEALTHY",
                         tokens=lambda sid: 0)

    assert [s["task"] for s in tick(0, "am")["spawned"]] == ["insight-hard-phase1"]
    tick(1, "am")                                   # reaped; the results row lands
    git(canon, "pull", "-q", "--ff-only", "origin", "main")
    assert tick(2, "pm")["spawned"] == []           # parked on the results PR
    slug = "insight-hard-phase1-20261104-0900"
    for i, extra in enumerate((
            "- status: awaiting-ruling\n- proposal: PyAutoInsight/proposals/p.md\n",
            "- verdict: PyAutoInsight/decisions/p-verdict.md\n"
            "- workspace-pr: https://github.com/example-org/PyAutoInsight/pull/8\n")):
        text = (canon / "active.md").read_text().replace(f"## {slug}\n", f"## {slug}\n" + extra)
        (canon / "active.md").write_text(text)
        sf.push(canon, "row")
        r = tick(3 + i, f"eve{i}")
        assert r["action"] == "ticked" and r["spawned"] == [], r


# --- 10. the composer's write path and printed lines match origin/main's -------------

def _main_main_process_brief(mind, a):
    """`_main_process_brief` frozen from origin/main 7958b82 (before
    PyAutoBrain#877), over the branch's helpers: the two-process reference."""
    B = _batch
    import _green  # noqa: E402
    import test_batch_process_brief_adaptation as ref
    shares, why = B.parse_process_shares(a.processes)
    args = B._maintenance_args(a)
    if args is None:
        return B.RC_USAGE
    lanes, lanes_from = B.brief_lanes(a)
    rc = B._maintenance_hold(mind, a)
    if rc is not None:
        return rc
    heart = B.green_lane(mind, a, os.environ.get(_green.MODE_ENV) or _green.DEFAULT_MODE,
                         preview=not a.out, lanes=lanes)
    if heart["filed"]:
        print(f"batch brief --new: heart-green filed {len(heart['filed'])} "
              f"draft(s) in {mind} (uncommitted — commit them with the "
              "record): " + ", ".join(heart["filed"]), file=sys.stderr)
    res = B._maintenance_run(mind, a, *args)
    for line in B.goals_report(mind):
        print(line, file=sys.stderr)
    issue = a.issue.strip() or (B._issue_in(Path(a.out)) if a.out else "")
    records = B.survey(mind)
    print(f"batch brief --new: lanes: {' '.join(lanes)} "
          f"({'from --lanes' if lanes_from == '--lanes' else 'what this host has'})",
          file=sys.stderr)
    fates = B.queued_task_fates(mind, records, B.read_queue(mind), lanes=lanes,
                                epic_ledgers=B.read_epic_ledgers(mind))
    for f in fates:
        print(f"batch brief --new: {B.fate_line(f)}", file=sys.stderr)
    growth = B.new_brief(mind, a.new, a.review_at, heart=heart, issue=issue,
                         fates=fates, records=records, lanes=lanes)
    maint = B.new_maintenance_brief(a.new, a.review_at, res, live=True, issue=issue)
    text = B.revert_attention(mind, ref._main_new_process_brief(growth, maint, shares,
                                                                shadow=a.shadow))
    text = B._with_providers(text, a)
    if not a.out:
        sys.stdout.write(text)
        return B.RC_OK
    rc = B._maintenance_save(a, res, text)
    if rc:
        return rc
    print(f"batch brief --new: wrote {a.out} — a {'shadow' if a.shadow else 'live'} "
          f"brief with process blocks growth {shares['growth']}% and homeostasis "
          f"{shares['homeostasis']}% ({len(B.read_goals(mind))} goal(s) from goals.md, "
          f"{len(res['named'])} generated task(s))")
    brief = _brief.parse(text)["brief"]
    for line in B.process_split_lines(brief):
        print(f"batch brief --new: {line}")
    return B.RC_OK


@pytest.mark.parametrize("extra", [(), ("--shadow",)])
def test_the_two_process_write_path_and_printed_lines_match_main(tmp_path, monkeypatch,
                                                                 extra):
    import test_batch_maintenance_brief as mb
    import test_batch_process_brief as pb
    hold_clock(monkeypatch)
    monkeypatch.setattr(mb._maintain, "ledger_url", lambda: (None, "tests: no ledger URL"))
    monkeypatch.setenv("PYAUTO_BRIEF_ISSUE", "off")
    monkeypatch.setenv("PYAUTO_HOST_PROBE", "off")
    # `## Recovery` came later (#932) and is tested in test_heart_recovery.py.
    monkeypatch.setattr(_batch, "recovery_pass", lambda mind, a: ("", ""))
    runs = {}
    for name, fn in (("main", _main_main_process_brief), ("branch", _batch._main_process_brief)):
        root = tmp_path / name
        root.mkdir()
        tpa.boards(root)
        m = mb._mk(root / "mind")
        (m / "goals.md").write_text(pb.GOALS, encoding="utf-8")
        monkeypatch.setattr(_batch, "_main_process_brief", fn)
        rc, out, err = pb._new(root, m, "--issue", mb.ISSUE, *extra,
                               shares="growth=70,homeostasis=30")
        assert rc == 0, err
        runs[name] = [s.replace(str(root), "<root>") for s in
                      (out, err, (root / "brief.md").read_text())]
        runs[name].append(sorted(str(p.relative_to(m)) for p in m.rglob("*.md")))
    assert runs["branch"] == runs["main"]


# --- 11. organ_check runs the organ's campaigns loader ---------------------------------

@needs_organs
def test_organ_check_refuses_a_campaigns_yaml_the_organ_loader_refuses(tmp_path):
    mind = tav._p6(tmp_path)
    board = tmp_path / "PyAutoPulse"
    assert pa.organ_check(board, "pulse")[1] == ""
    text = (board / "campaigns.yaml").read_text()
    (board / "campaigns.yaml").write_text(text.replace("next: n", "next: ''", 1))
    data, why = pa.organ_check(board, "pulse")
    assert not data and "missing text next" in why, why
    # propose refuses on it and restores both files.
    before = (board / "campaigns.yaml").read_text()
    res, wt = tav._propose_p6(mind, tmp_path)
    assert not res["ok"] and "missing text next" in res["why"], res
    assert (wt / "campaigns.yaml").read_text() == before
    assert not (wt / "proposals" / "lifecycle-p6-delaunay-hilbert.md").exists()


@needs_organs
def test_organ_check_fails_closed_without_the_campaigns_loader(tmp_path):
    tav._p6(tmp_path)
    board = tmp_path / "PyAutoPulse"
    (board / "pulse" / "campaigns.py").unlink()
    data, why = pa.organ_check(board, "pulse")
    assert not data and "campaigns.py" in why and "fail closed" in why
