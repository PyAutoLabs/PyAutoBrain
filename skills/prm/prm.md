# /prm — PR, CI green, then merge

The last thing you type for a task: judge the feature PR's checks, merge when
they are genuinely green, then close the task out — issue closed, prompt moved
`active/` → `complete/`, `dashboard.md` regenerated, worktree and local
branches removed — and hand back a ledger.

Each step has a matching section in [`reference.md`](reference.md) (the
close-out's sub-steps are its §1-7); read it when you run the step, and the
close-out only after merging. `/prm` sequences owners it never second-guesses
([`SKILL.md`](SKILL.md)): it never re-runs the readiness gate, edits code to
make a check pass, opens a PR (that is `/ship_*`) or hand-writes a generated
page. Routing: `PyAutoBrain/skills/COMMANDS.md`.

## Usage

```
/prm                      # the PR for the current branch / current task
/prm 380                  # PR #380 in the current or inferred repo
/prm PyAutoArray#42       # or Jammy2211/PyAutoArray#42, or the full PR URL
/prm --no-wait            # judge CI once and report; merge only if already green
/prm --thaw "<why>"       # merge a LIBRARY PR through an active Heart freeze (logged)
```

## Environment: decide your GitHub surface first

Probe once and remember the answer:

```bash
if command -v gh >/dev/null 2>&1 && gh api repos/PyAutoLabs/PyAutoBrain --silent 2>/dev/null; then
    gh auth status >/dev/null 2>&1 && echo "gh" || echo "gh-rest"
else echo "mcp"; fi
```

- **`gh`** (local CLI) — `$PYAUTO_ROOT` (`bin/_pyauto_root.sh`) holds the
  sibling repos; branch detection and worktree cleanup are available.
- **`gh-rest`** (a cloud session with a preinstalled `gh`) — `ci-verdict`
  and `pr_body_check.py` run as written. Every `gh pr`/`gh issue` step becomes
  its `gh api` REST call: see
  [`../GITHUB_ACCESS.md`](../GITHUB_ACCESS.md) → "Measured 2026-12-20". Merge
  with `gh api -X PUT …/pulls/<n>/merge -f merge_method=merge -f sha=<judged
  sha>`. The Mind close-out runs from the session's Mind checkout.
- **`mcp`** — GitHub is the `mcp__github__*` surface, mapped in
  [`../GITHUB_ACCESS.md`](../GITHUB_ACCESS.md): read [mcp.md](mcp.md) for the
  exact calls (not the local recipes), skip the local-only cleanup with a
  one-line note, never `cd` into a repo that isn't there, and never report the
  close-out blocked for want of `gh`. `/prm` deletes no remote branch on any
  surface (step 5.6).

## Tiered merge — the shipping session runs this procedure

Since 2026-10-02 `ship_*` hands a declared-`notify` or witnessed-`glance` task
here after PR-open, authorized by its approved plan or launch (`AUTONOMY.md`
"Merge authority follows Consequence"). Run from step 2, with the bounded wait,
extra refusals and bare merge call in [`reference.md`](reference.md) → "Tiered
merge".

## 1. Resolve the target PR(s)

Explicit argument → current branch (`gh pr view --json`) → the claimed task's
`library-pr:` / `workspace-pr:` in `PyAutoMind/active.md` → `gh pr list` across
the claimed repos. More than one candidate → **list them numbered and ask
once**; never guess. Report each as `owner/repo#N — title — branch`. A task with
a library and a workspace PR is **one** run over both, in gate order (step 4).

## 2. Judge CI honestly — run `ci-verdict` and obey it

```bash
pyauto-brain ci-verdict <owner/repo>#<n>      # --json for the full rows
```

It is the one CI judgement (PyAutoBrain#628; the close-out and the watcher
use it too): REST head sha (an empty sha is refused), every check-run, commit
status, workflow run and job on it, and mergeability. **GREEN** (exit 0) — at
least one completed check, every one `success` or a named skip, and
`mergeable_state` `clean` (or `has_hooks`). **PENDING** (exit 2) — a check or
run not completed, mergeability not computed yet, or a head commit under 2
minutes old with no check yet, or commit statuses only. **RED** (exit 1) — a
check failed, was cancelled or timed out; no check at all, or only skipped ones;
`conflicting` / `behind` / `blocked` / draft. **MERGED** (exit 3,
`MERGED (<sha>, <when>, by <who>)`) — already merged, often by another
session: skip the merge. Check that no other session holds the close-out (the
task's `active.md` row is still there, and no other open close-out names this
PR), then do the close-out (step 5). Each case prints its reason, and every
verdict ends with the full head sha it judged, which step 4 pins (a waived RED
too).
Obey the verdict: never re-judge GREEN as red or RED as green by hand. A
GREEN that names a skipped **test** leg: say so — a tiered merge stops on it.
Where `pyauto-brain` cannot run (mcp), apply the same rules by hand
([mcp.md](mcp.md); the recipe is [`reference.md`](reference.md) → "CI").

## 3. Wait, or stop

- **Pending** (`ci-verdict` PENDING) — wait only by a mechanism that ends
  with this turn. Under `--no-wait`, judge once, report and stop.
  - **Stop (mobile, web — required there).** Report each PR's state (per-leg
    counts, `2/4 legs done`, red or pending named), **end the turn** and tell
    the human to re-run `/prm` once CI is green. Never `subscribe_pr_activity`,
    never `send_later`, never a routine, cron or wake-up: **sessions end at
    their deliverable** (`PyAutoMind/policy/end_at_deliverable.md`; the
    incidents are in [`reference.md`](reference.md) → "Why the wait ends with
    the turn"). Waiting for CI is the human's next `/prm`.
  - **Poll (local CLI).** Re-run `ci-verdict` every ~90s, one compact line
    per poll, capped at ~30 min so it finishes **inside this turn**; at the
    cap, stop and hand back.
    (A tiered merge's ~60-min watch is the one other in-turn wait.)
- **Red on a check** — **fetch the failing job's log immediately** (GitHub
  purges it; `ci-verdict` prints the command on its `log:` line), quote the
  failing step, and stop: no merge, no re-run, no
  waiting for the flake. Offer `/bug`, or a named re-run if the user judges
  it a flake.
- **Red on mergeability** (`conflicting`, `behind`, `blocked`, draft) — quote
  the reason and stop; resolving it is the PR author's, not `/prm`'s.
- **No completed check on the head** (RED `no-checks` / `skipped-only`) — say
  so; a human-typed `/prm` asks before merging (the one RED a human may
  waive), a tiered or unattended merge refuses: at least one completed check, all green (PyAutoHeart#343).

## 4. Merge

`ci-verdict` GREEN → merge, in this order.

**PRs shipped under the Heart RED development override:** the shipping grant
is not merge authority. Require a separate explicit human merge command and
every required GitHub check green; never force, override protection, or treat
Heart RED as cleared. A live message may authorize both shipping and merge,
but that merge grant lasts only for the current turn: if the turn ends before
checks are green it expires — arm no waiter or auto-merge, stop, and require
the human to invoke `/prm` again. This never reaches a release or rehearsal.

1. **Library freeze gate:** for library PRs read [freeze.md](freeze.md) and
   check Heart's freeze flag; stop when frozen unless the human supplied
   `--thaw "<why>"` (record it). Never thaw past red CI.
2. **Library PR first.** A workspace PR may not merge until its upstream library
   PR is `MERGED` ([`../ship_workspace/reference.md`](../ship_workspace/reference.md));
   no `--auto`-flag workaround.
3. **PR body closes exactly the task's issue** (PyAutoBrain#819: a shared
   scratch file once swapped two tasks' bodies, and a merge closed the wrong
   issue). Per PR: `gh pr view <n> -R <owner/repo> --json body --jq .body |
   python3 "$BRAIN/bin/pr_body_check.py" --body-file - --issue <task issue URL>`
   (`$BRAIN` = the resolved Brain checkout; the URL is the `issue:` of the
   task's active.md row). Exit ≠ 0 → stop, do not merge; report its output
   so the human fixes the description. A PR outside the issue's repo may
   close nothing (`--allow-none`).
4. `gh pr merge <n> --merge --match-head-commit <judged sha>` per PR
   (`-R owner/repo` without a checkout), the sha being the one `ci-verdict`
   judged GREEN (or the RED a human waived), never one read afterwards: a push
   since then makes GitHub refuse, and the new head goes back to step 2. One
   bare, unchained call per PR; a denied merge stops the run — then confirm
   `MERGED` (queued or auto-merge is not merged). Never `--delete-branch`: it
   takes the local branch too, orphaning a task worktree.
5. **Clear anything an older run left armed** — a subscription or `send_later`
   reminder on a target PR (`unsubscribe_pr_activity`, cancel it). Never create
   one.

Never force, override a protection or rewrite history. A merge GitHub refuses:
report the reason verbatim and stop.

## 5. Close the task out

After every target PR is confirmed merged, **read and execute
[closeout.md](closeout.md)** in order: prove each claimed branch merged, close
the issue, `lifecycle.py close`, carry pending-release obligations, the
glance-tier shadow row, reconcile and regenerate the dashboard, then remove the
worktree and local branches. No close-out on partial evidence. A task with no
issue, prompt or worktree skips those sub-steps and says so; the dashboard
regen is skipped only when the close-out wrote nothing to Mind.

## 6. The only guards that stop you

- a branch in the task is **unmerged** with no open PR (step 5.1);
- a PR body's closing keywords do not name exactly the task's issue (step 4.3);
- Heart's **freeze** is active for a library PR and no `--thaw "<why>"` was given;
- `worktree_remove` **refuses** (dirty repo, stale claim) — fix the cause, never
  `PYAUTO_WT_FORCE=1`;
- `worktree_remove` **names files outside the regenerable allowlist**
  (`bin/worktree_regenerable.py`) — quote the paths with sizes and **ask once**:
  the human deletes them, or the worktree stays and you finish the rest.
  `/prm`'s only question.

More notes (no PR yet, Mind's own close-out, freeze vs readiness):
[`reference.md`](reference.md) → "Notes (moved from prm.md)".
