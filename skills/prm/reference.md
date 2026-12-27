# /prm — reference

Mechanics for [`prm.md`](prm.md). Lazy-loaded: read it when you actually run the
step. `gh` in this workspace is old (2.4.0) — it has **no `gh search`** and some
newer flags are absent, so everything below sticks to `gh pr` / `gh api`.

> **GitHub surface.** These are the `gh` mechanics. A Claude Code remote
> session has no `gh` and reaches GitHub through the `mcp__github__*` tools
> instead — each snippet below names an *operation* that
> [`../GITHUB_ACCESS.md`](../GITHUB_ACCESS.md) maps onto its MCP equivalent.
> Probe once (`command -v gh`) and read this page through that lens.

## Resolving the PR

```bash
# From the current branch (local checkout)
gh pr view --json number,url,title,headRefName,state,labels

# Explicit target, no checkout needed (remote session)
gh pr view <n> -R <owner>/<repo> --json number,url,title,headRefName,state

# Candidates when nothing is claimed: open PRs in one repo
gh pr list -R <owner>/<repo> --state open --json number,title,headRefName,labels

# The claimed task's PRs, read straight from Mind without a checkout
gh api repos/PyAutoLabs/PyAutoMind/contents/active.md --jq '.content' \
  | base64 -d | grep -iE 'library-pr:|workspace-pr:|issue:|  - '
```

Published-set library PRs from `/ship_library` carry the `pending-release`
label (organ and workspace PRs never do) — a useful filter, never a merge
blocker (the label describes the release state of the change, not
the mergeability of the PR).

## CI: every run, every leg

`pyauto-brain ci-verdict <owner/repo>#<n>` (`bin/ci_verdict.py`,
PyAutoBrain#628) runs this recipe and judges it; step 2 obeys its verdict. A
merged PR reads MERGED (exit 3) from the PR read alone, never GREEN: skip the
merge and close out once no other session holds it (PyAutoBrain#790). The
recipe stays here for a surface where it cannot run and for reading one leg
by hand.

A single head sha gets **two** runs of each workflow (`push` + `pull_request`,
created seconds apart), each with its own matrix legs (e.g. py3.12 + py3.13). So
one `success` row is 1 of 4 signals. Enumerate all of them:

```bash
repo=<owner>/<repo>; pr=<n>
sha=$(gh api repos/$repo/pulls/$pr --jq '.head.sha')

# Every run for the sha
gh api "repos/$repo/actions/runs?head_sha=$sha" \
  --jq '.workflow_runs[] | "\(.name) [\(.event)]: \(.status)/\(.conclusion)"'

# Every job within every run
for run in $(gh api "repos/$repo/actions/runs?head_sha=$sha" --jq '.workflow_runs[].id'); do
  gh api repos/$repo/actions/runs/$run/jobs --jq '.jobs[] | "  \(.name)=\(.conclusion)"'
done

# Not-ready test: non-zero means keep waiting, NOT "green so far"
gh api "repos/$repo/actions/runs?head_sha=$sha" \
  --jq '[.workflow_runs[] | select(.status!="completed")] | length'
```

Cross-check the PR's own view — mergeability is independent of the checks:

```bash
gh pr view $pr -R $repo --json state,mergeable,mergeStateStatus,reviewDecision,statusCheckRollup
```

- `mergeStateStatus`: `CLEAN` → mergeable · `UNSTABLE` → a check is pending or
  failed · `BLOCKED` → protection rule / review missing · `BEHIND` → base moved ·
  `DIRTY` → conflicts. Only `CLEAN` merges without a human decision.
- `mergeable`: `CONFLICTING` stops the run regardless of check colour.

An empty run list is not green — it means no workflow fired for that sha. The
usual causes, in order of likelihood: **the PR is `CONFLICTING`/`DIRTY`**, so
GitHub cannot build the merge ref and no `pull_request` run is created (observed
2026-08-23 on this very skill's PR — merge `main` in, and the runs appear on the
new head); a path filter excluded the change; the branch's workflow only fires on
`main`; or Actions is degraded. Say which one it is rather than reporting
"no failures".

## A red leg: grab the log *now*

GitHub purges job logs; once purged, `BlobNotFound` leaves the failure
unnameable forever. Fetch before reporting. `ci-verdict` prints the command for
each red job on a `log:` line (`job_id` and `url` in its `--json` rows); by hand:

```bash
job=$(gh api repos/$repo/actions/runs/$run/jobs --jq '.jobs[] | select(.conclusion=="failure") | .id')
gh api repos/$repo/actions/jobs/$job/logs > /tmp/prm-failing-job.log
grep -nE 'FAILED|Error|assert|Traceback' /tmp/prm-failing-job.log | tail -40
```

Report the failing job name, the failing step, and the quoted error. A failure
that matches a known flake is still a failure — the user decides whether to
re-run; `/prm` does not decide that for them.

## Merging in gate order

```bash
# 0. the freeze window — library PRs only; exit 3 means a validation is open
pyauto-heart freeze --show || echo "frozen: stop unless /prm --thaw \"<why>\""

# 1. library PR
gh pr merge <lib_n> -R <owner>/<lib_repo> --merge --match-head-commit <judged sha>
gh pr view <lib_n> -R <owner>/<lib_repo> --json state --jq '.state'   # must print MERGED

# 2. only then the workspace PR
gh pr view <ws_n> -R <owner>/<ws_repo> --json body --jq '.body' | grep -iE 'PyAuto[A-Za-z]+/pull/[0-9]+'
gh pr merge <ws_n> -R <owner>/<ws_repo> --merge --match-head-commit <judged sha>
```

The library-first gate is `../ship_workspace/reference.md` → "Library-first merge
gate": a workspace PR linked to an upstream library PR may only merge once that
PR reads `MERGED`. There is no workaround — not `--auto`, not `--admin`.

The freeze gate is `PyAutoHeart/REFERENCE.md` → "The release freeze window":
Heart owns the flag, `/prm` is the one surface that stops on it, and it stops
only for **library** repos. `--thaw "<why>"` merges anyway and appends the
override row to `PyAutoMind/autonomy_log.md` (`## Freeze overrides`). An
expired flag reads as clear, so a forgotten `--set` never blocks anyone.

## Tiered merge

Since 2026-10-02 a PR may also reach this procedure **without** a human typing
`/prm`: `ship_library` / `ship_workspace` hand a declared-`notify` or
witnessed-`glance` task here after PR-open, under the merge authorization the
approved plan (or `--auto` / batch launch) stated. The rule is
[`../../AUTONOMY.md`](../../AUTONOMY.md) "Merge authority follows Consequence —
2026-10-02"; this procedure runs from step 2 exactly as written, with these
differences:

- **The wait (step 3).** One background `gh pr checks <n> --watch`, capped
  ~60 min by the Bash call's own timeout, then the full step-2 judgment. It is
  a process of this session — never a `send_later`, wake-up, cron, routine or
  subscription — so `end_at_deliverable` holds as written. Cap reached, or no
  authenticated `gh` (mobile, web): judge once, merge only if already green,
  else report and end; the human runs `/prm`.
- **Extra refusals (step 4).** Never merge a `decision-taken` PR, a Heart
  RED-override or corrective-PR-exception ship, red / pending / conflicting
  CI, a SKIPPED test leg, or a head with **no completed check** — at least one
  completed check, all green, is required (PyAutoHeart#343: for a repo Heart
  does not gate, the PR's checks are the only CI evidence, so a repo with no
  CI, such as the website, stays a human merge) — report and stop; the human
  runs `/prm`. The library-first, sibling-branch and data-worktree guards
  apply verbatim.
- **Public names (step 4, every tier).** Run `pyauto-brain public-names
  <owner/repo>#<n>` on each PR (`bin/public_names.py`, PyAutoBrain#641).
  Exit 1 — a public library name added or renamed — or 2 — it cannot tell —
  refuses: report its first line and stop; the human runs `/prm`
  (`AUTONOMY.md` "Public-name narrowing of `glance` — 2026-11-16"). A repo
  outside the five libraries prints CLEAN, exit 0.
- **`docs:` scope (step 4, every tier).** Run `pyauto-brain docs-scope
  <owner/repo>#<n> --prompt <the task's prompt>` on each PR
  (`bin/docs_scope.py`, M6). Any non-zero exit refuses: 1 — a `docs:`
  hygiene task whose PR touches a path outside `docs/` — 2 — it cannot tell —
  or a usage error (a wrong prompt path). Report its line and stop; the human
  runs `/prm`. A task that is not `docs:` exits 0. The watcher runs the same
  check before a close-out.
- **R3 witness condition (step 4).** A `notify` task whose work-type cap
  lowered its level (`bug · safe` runs `supervised`) merges under `--auto`
  only with its `Witness:` held; with none declared, stop — the human runs
  `/prm`. `pyauto-brain merge-mode <prompt> --auto` says which (AUTONOMY.md
  "`notify` merges under `--auto` and inside a shift — 2026-11-17").
- **Inside a shift, a merge slot first.** When `PYAUTO_SHIFT_WORKER` is set,
  run `pyauto-brain merge-slot take <pr-url> --task <slug>` (the full
  `https://github.com/<owner>/<repo>/pull/<n>` URL and the task's slug) as
  its **own bare call** right before the merge call. Exit 0 → merge. Exit 1
  (no slot left under `merge-cap:`, the shift is paused, or the slot is
  another task's) or 2 (it cannot tell) → do not merge: report its line and
  stop, leaving the PR for `/prm`. Never wrap the merge in it. A close-out
  session takes its own slot as a bare call just before it starts this skill
  (M3.7b, decision A), so the take for the same PR and task succeeds again.
  If the take succeeded and the merge call then fails, run
  `pyauto-brain merge-slot release <pr-url> --task <slug> --why "merge failed"` so the
  slot returns to the shift, then stop as above.
- **The merge call.** `gh pr merge <n> --merge --match-head-commit <judged sha>`
  as a **bare, unchained** Bash
  call (no `&&`, `;` or pipe); if the permission layer denies it, stop and
  report — never retry it another way. For `glance`, the close-out appends the
  Shadow-window row (`merged-unchanged`, closeout.md 3b) and the ledger is the
  human's post-merge summary.

## Shadow row (tier-`glance`)

The other row `/prm` appends to `PyAutoMind/autonomy_log.md`, and the only one
that is routine: one per tier-`glance` candidate, under `## Shadow window`
(closeout.md step 5.3b). Until 2026-10-02 the window counted tier-`notify`
candidates toward 40; `notify` auto-merge was then granted at 13/40, all
clean, and the window re-scoped to `glance` auto-merges, counted to **20**
clean rows (`AUTONOMY.md` "Merge authority follows Consequence — 2026-10-02").

```
| date | task | tier | gate (tests/smoke/review/heart/witness[/adversary]) | human action | stage | merge actor | read by human |
```

| cell | where it comes from |
|------|---------------------|
| `date` | the merge date — when the PR actually went in, not when `/prm` ran |
| `task` | the slug plus the PR refs, e.g. `my-task (PyAutoBrain#364 / PR#365)` |
| `tier` | `glance`, and only `glance` — the prompt's **declared** `Consequence:` header; an auto-merge never comes from a sizing-inferred tier |
| `gate` | copied verbatim from the task's ship calibration row (written at PR-open by `ship_library` / `ship_workspace`); absent → the legs from the `/prm` step-2 judgement, same form |
| `human action` | `merged-unchanged` / `merged-after-substantive-change` / `not-merged` / `reverted` — nothing else; an auto-merge records `merged-unchanged` at merge and the human amends it |
| `stage` | `2` if an independent-model adversary leg ran, else `1`; never pooled |
| `merge actor` | `--actor`, **required** (a missing one refuses, nothing written): `human-/prm` (a human-typed `/prm`), `in-turn-human-commanded` (an in-turn merge on the human's explicit merge command), `in-turn-autonomous` (an in-turn tiered merge with no human command), `unattended-watcher` (the watcher writes it), `unknown` only when passed explicitly; the tool adds `(mergedBy <login>)` from `gh pr view`. The count leaves out the first two (`AUTONOMY.md` "Merge actor and random audit — 2026-11-12") |
| `read by human` | the date the human read the post-merge summary (`--read-by-human`), empty until then; recorded, does not gate the count |

`not-merged` is for a close-out that stopped on a guard before the question was
asked, never a guess at the answer. **Append only after every branch reads
`MERGED`** (close-out sub-step 1): the row's subject is what the human did with
the PR, so before the merge there is nothing to record.

`python3 scripts/lifecycle.py shadow-row … --actor <class> --apply` writes the
row and rewrites the section's `Count toward 20:` line from the table; without
`--apply` it prints both and writes nothing. The row rides the close-out's
existing Mind commit and push — never its own. Audits draw
`lifecycle.py audit-sample --seed <n>` (1 in 5, audited within a week), never
hand-picked rows; `lifecycle.py shadow-recount` prints the window by actor.

**Substantive** is canonical in `autonomy_log.md`, which fixed it in advance —
a change the human would have minded finding already merged: a changed default,
a user-visible error message, a removed or weakened test, a renamed public
thing, a wrong docs claim. Typos, wording, formatting and comment polish are
not. It is restated in the question `/prm` asks (prm.md step 5.3b) so the human
hears the definition at the moment they answer; on any difference between the
two wordings the ledger wins, and the fix is to re-copy it, never to reword a
pre-registered rule in a skill.

## The close-out

### 1. Prove every branch merged (before recording anything)

A `complete/` record is a write-up, not a merge receipt — a task that shipped in
waves gets its record on the first wave while later branches keep living on
origin. Prove it per repo, never from the record and never from a clean
`git status`:

```bash
git -C <repo> fetch origin --quiet
git merge-base --is-ancestor origin/feature/<task> origin/main && echo MERGED || echo UNMERGED
git rev-list --count origin/main..origin/feature/<task>          # want 0
```

`UNMERGED` with no open PR → stop the close-out and report which repo. Squash
merges break `--is-ancestor`; fall back to the PR's `state=MERGED`.

**On a shallow clone this answer is a lie, not a verdict.** A remote session
clones shallow (measured 2026-08-27: PyAutoMind arrived with 78 of 4478
commits), and `--is-ancestor` reports "not an ancestor" for a commit whose
ancestry is merely *absent* — so a merged branch reads `UNMERGED` and the
close-out stops on nothing. `session_bootstrap.sh` unshallows every checkout,
which is one more reason it is the first thing a session runs; if you did not
run it, `git rev-parse --is-shallow-repository` before trusting this step.

### 2. Issue: comment, then close

`gh issue close` prints its usage string and exits non-zero in this gh (2.4.0) —
use the REST path:

```bash
gh issue comment <n> -R <owner>/<repo> --body "$(cat <<'EOF'
## Shipped
<summary, PR links, what changed>
EOF
)"
gh api -X PATCH repos/<owner>/<repo>/issues/<n> -f state=closed --jq .state   # → "closed"
```

### 3. Mind: active/ → complete/

```bash
cd "${PYAUTO_MIND:-$(test -d "$PYAUTO_MAIN/organs/PyAutoMind" && echo "$PYAUTO_MAIN/organs/PyAutoMind" || echo "$PYAUTO_MAIN/PyAutoMind")}"
git rev-parse --abbrev-ref HEAD          # must be main — check BEFORE writing
python3 scripts/lifecycle.py record <slug>   --date <YYYY-MM-DD> --from-file <body.md> --prompt <prompt.md> --apply
```

`--prompt` is tried as a Mind-root-relative path, then as `active/<prompt>`,
then by filename anywhere under `draft/` and `active/`; a `--prompt` that
matches nothing **exits 1**. With no `--prompt`, `record` finds
`active/<slug>.md`, then the registries' own `prompt:` path, then `draft/`.
It refuses to overwrite a record of that slug in any month, folds a `draft/`
prompt as readily as an `active/` one, and drops the task's registry rows (its
slug heading, or a row pointing at the folded prompt). Success prints
`(+folds <path>)`. With no `--prompt` and nothing resolvable it still writes
the record, without `## Original prompt`, and **exits 0** — the first check
below is the guard. Verify all four:

```bash
grep -c "## Original prompt" complete/<YYYY>/<MM>/<slug>.md   # want 1
test ! -e <the path +folds printed> && echo gone              # want "gone"
grep -n "^## <task>" active.md                                # want no match
python3 scripts/lifecycle.py check                            # want clean exit
```

Do **not** commit yet — the dashboard leg below belongs in the same commit.

`lifecycle.py check` will not catch the partial-ship case: it compares
`active.md` slugs against `complete/` records and knows nothing about how much
of a prompt's scope the merge actually covered. That judgement is yours. Where
the merge covered part of it, write the record for the shipped part and re-file
the rest before committing:

```bash
# the remainder, as a fresh backlog prompt pointing back at the record
cat > draft/<work-type>/<target>/<remainder>.md <<'EOF'
# <remainder title>

- Status: split out of `<slug>` at close-out — phases 1-2 shipped in
  `complete/<YYYY>/<MM>/<slug>.md` (<PR links>); this is what remains.
...
EOF
```

### 4. Mind: leave the page true

`dashboard.md` / `dashboard.html` are generated from `draft/`, `active/` and the
registry files. `dashboard_refresh.yml` re-renders them on any push touching
those paths, so the *render* self-heals — but a prompt the merge finished and
nobody retired renders faithfully, as pickable backlog. That is the drift this
step exists for, and `intake reconcile` measures it: the whole-backlog run on
2026-08-25 ranked **24 suspects of 138 scanned** while the page itself was
current.

**Sweep what this task is named in** — the merge falsifies more than its own
prompt:

```bash
cd "${PYAUTO_MIND:-$(test -d "$PYAUTO_MAIN/organs/PyAutoMind" && echo "$PYAUTO_MAIN/organs/PyAutoMind" || echo "$PYAUTO_MAIN/PyAutoMind")}"
grep -rn "<slug>\|<prompt-filename>" draft/ active/ epics.md \
     active.md planned.md parked.md condemned.md
```

Repoint or remove each hit: a `blocked-by:` this PR unblocked, an epic phase now
done, a `superseded-by:` chain that now ends in a record.

**Reconcile the neighbourhood** — folder-scoped, not whole-backlog. Both are
fast (~5s bare, <1s scoped); the cost is *adjudication*, not runtime. The bare
run hands you 24 suspects spanning work this task never touched, none of which
`/prm` has proof for — a backlog chore, and incompatible with running to the end
without asking. A folder is the handful this merge could plausibly have
finished:

```bash
BRAIN="${PYAUTO_BRAIN:-$(test -d "$PYAUTO_MAIN/organs/PyAutoBrain" && echo "$PYAUTO_MAIN/organs/PyAutoBrain" || echo "$PYAUTO_MAIN/PyAutoBrain")}/agents/conductors/intake/_intake.py"
python3 "$BRAIN" --mind . reconcile draft/<work-type>/<target>
```

It is **read-only by design**: `--apply` is ignored with *"intake reconcile is
read-only — retiring prompts stays human"*, and the emit closes with the same
rule. Under `/prm` that human authorization is the typed `/prm` — but it extends
only as far as *proof*:

| Evidence | Action |
|---|---|
| The sibling's issue was closed by this PR (`Closes #N`), or its scope sits inside the record you just wrote, or its own body names a now-merged PR | Write its record (`lifecycle.py record …`), `git rm` the prompt, repoint references |
| `shared-identifiers` / `rare-topic-overlap` / `stale-status` only | Leave it filed; name it in the ledger with the prefix to re-run |

`record` serves a `draft/` prompt too: pass `--prompt draft/<work-type>/<target>/<name>.md`
(or the bare filename) and it folds the draft under `## Original prompt` and
removes it, like an `active/` one. Everything else (`complete/index.md`, the
`active.md` prune, the task's registry rows) is folded into
`record` already.

**Why this is a skill step and not a `record` step.** Two chores that used to sit
here were folded into `lifecycle.py record` precisely because a separate step was
easy to forget — `complete/index.md` and the `active.md` prune, both after their
own drift-alarm email storms. The dashboard cannot follow them: the state is
Mind's but the renderer is Brain's (`agents/conductors/intake/_intake.py`), and a
Mind script importing a Brain module inverts the organ boundary — which is why
`dashboard_refresh.yml` checks out both repos to do it. So the render stays a
step someone has to take, and `/prm` is the door that takes it.

**Regenerate, and commit the render with the record.** Unconditional — the
sweep and the reconcile above may both come back empty, this does not:
`lifecycle.py record` alone changes what the page shows.

```bash
python3 "$BRAIN" --mind . --apply dashboard      # writes dashboard.md + dashboard.html + state.json
python3 "$BRAIN" --mind . dashboard --check      # "…are current"; exit 1 = drift
python3 scripts/lifecycle.py check
```

Or through the router, identically — `pyauto-brain intake --apply dashboard` and
`pyauto-brain intake dashboard --check`; use whichever the environment resolves.

Running it on an already-current tree is a **no-op**: the renderer rewrites both
files byte-identically and `git status` stays clean, so there is never a reason
to guess whether it is needed. `--apply` prints
`Wrote: dashboard.md + dashboard.html (<n> prompts, <n> hygiene flag(s))`.

`--check` exits **1** for drift and anything higher for a renderer failure
(Brain/Mind version skew) — a non-1 code is not a stale page, so read the
message rather than re-rendering.

Then commit + push. `prompt_sync_push` commits only the paths it is given, and
refuses, committing nothing, when anything else in the tree has changed (another
session's work, or a path you forgot), when a changed file holds conflict
markers, or when a changed `state.json` does not parse.

`lifecycle.py close` prints the exact call as its last line, built from what it
wrote: the record, the prompt it removed (`active/` **or** `draft/`, as the dry
run's `remove:` line says), `complete/index.md`, every registry it pruned
(`active.md`, plus `planned.md` / `parked.md` whenever the dry run's `registry:`
lines name them), `autonomy_log.md` whenever it wrote the glance shadow row, and
the render's `dashboard.md dashboard.html state.json`. Run that line, adding
every file the sweep and reconcile above changed (retired prompts, their
records, repointed `epics.md` / `draft/` references):

```bash
git status --short                                            # every line: close's list or your sweep
source scripts/prompt_sync.sh && prompt_sync_push "complete: <slug>" \
  complete/<YYYY>/<MM>/<slug>.md <removed-prompt-path> complete/index.md \
  active.md [planned.md] [parked.md] [autonomy_log.md] \
  dashboard.md dashboard.html state.json [sweep paths…]       # [..] = when close named it
git show --stat HEAD                                          # names dashboard.md + dashboard.html?
```

On a refusal for changes outside the paths, add the ones that are this
close-out's; leave another session's work alone and tell the human.

That last line is the leg's own check: a close-out commit that does not carry
`dashboard.md` and `dashboard.html` beside the record did not regenerate, and
the ledger's dashboard line would be a claim you cannot back.

One commit carrying the record, the retirements and the regenerated pages is the
goal. The workflow's fallback is strictly worse: its heal commit is made with
`GITHUB_TOKEN`, which triggers no other workflow, so it must dispatch
`pages_dashboard.yml` itself for the Pages site to catch up — and it can only
heal the render, never the retirements from the sweep above.

### 5. Worktree

Removal deletes the whole task root, including untracked and ignored files
that only live there (a reduced dataset and a 55-frame archive cache were lost
this way on 2026-07-09). So `worktree_remove` checks every such file against
the human-ruled allowlist in `bin/worktree_regenerable.py` first: simulated
datasets, test-mode output and tool caches are deleted; anything else makes it
refuse and print the paths. You never judge what is regenerable yourself.
Remove it properly — never `rm -rf`:

```bash
export PYAUTO_MAIN=$HOME/Code/PyAutoLabs
source "${PYAUTO_BRAIN:-$(test -d organs/PyAutoBrain && echo organs/PyAutoBrain || echo PyAutoBrain)}/bin/worktree.sh" && worktree_remove <task>
```

It **refuses** on a dirty repo, and on a merged task whose `active.md` claim is
still registered — that refusal means step 3 has not finished, so fix the cause.
When it refuses on files outside the allowlist, do not delete them by hand,
move them or clean the tree to get past it: quote the paths it named, with
sizes (`du -sh <path>`), in the ledger and ask the human once (prm.md step 6).
They delete them, or the worktree stays and the rest of the close-out finishes.
Extending the allowlist is the human's ruling too.
`PYAUTO_WT_FORCE=1` exists for abandoned/unmerged work only, and it is the
human's alone: an agent never sets it, and `worktree_remove` refuses it in any
agent session — one carrying `PYAUTO_SHIFT_WORKER=1` (a shift), `CLAUDECODE`
(Claude Code: a chat, its sub-agents and its `!` commands) or
`PYAUTO_AGENT_SESSION` (installed by the human for Codex;
`docs/agent_session_marker.md`). The human runs it from a plain terminal. A
close-out never needs it. Outside a shift, when the
stale-claim guard refuses because a clean Mind checkout lags origin,
fast-forward it and retry; a shift close-out queues its `drop-section` release
in its ledger instead and never pulls the canonical checkout. A `PyAutoLabs-wt/<task>/` dir whose worktrees are already gone survives as a shell
of symlinks + `activate.sh` and `git worktree list` will not name it — a
directory listing is the only way to find it.

### 6. Branches

Local branches go with the worktree. **The remote branch is not `/prm`'s to
delete, on any surface** — GitHub removes a merged PR's head itself, kept on per
repo by the `delete_branch_on_merge` setting, and `branch_sweep.yml` /
`branch_sweep_all.yml` collect whatever escapes that: a head pushed without a
PR, a PR closed unmerged, a repo whose setting is off. `/repo_cleanup` Bucket B
does the same locally. So run no `git push --delete`, and write no branch line
in the ledger — not "deleted", not "deferred", not "blocked". There is nothing
to say.

```bash
git -C <repo> branch -d feature/<task>        # if one survives in the canonical checkout
git -C <repo> fetch --prune                   # drop tracking refs GitHub already deleted
```

Only branches proven merged in step 1.

**Why the remote half was removed rather than made conditional.** It used to be
a step with a probe in front of it, and the probe is what failed. In a proxied
web session a ref deletion dies on the `git-receive-pack` POST:

```
error: RPC failed; HTTP 403 curl 22 The requested URL returned error: 403
send-pack: unexpected disconnect while reading sideband packet
fatal: the remote end hung up unexpectedly
Everything up-to-date
```

Read the last line and the exit status: **`Everything up-to-date`, exit 0.** The
403 goes to stderr and git then reports success, so a close-out that ran the
delete could not tell it had failed — it reported branches deleted that were
still on origin. That 403 is generated in front of GitHub — the ref
advertisement to the same host seconds earlier returns 200 with an
`X-Github-Request-Id`, the 403 carries none — so credentials, `gh` scopes and
branch protection are **not** the cause, and no retry, repo, or token changes
it. The GitHub MCP surface has no delete verb either (`create_branch` exists;
nothing deletes a ref).

A step that is impossible on one surface and silently lies about it there is
worse than no step. And once GitHub deletes the head at merge it is redundant on
the surfaces where it *did* work — on a local CLI it would now fail on an
already-deleted ref, trading one spurious error for another.

If the user **asks** where a branch went: merged heads are deleted by GitHub at
merge; anything still standing belongs to the sweeper, and `branch_sweep.yml` in
`audit` mode lists it per repo without deleting anything.

### 7. The ledger

Report, per line: PR(s) merged (URL + `MERGED`), issue closed (number + state),
record path under `complete/<YYYY>/<MM>/`, `active.md` claim released, the
dashboard regenerated (and any sibling prompt retired, and any suspect left
standing with the prefix to re-run), worktree removed, and **anything skipped**
with the reason. A close-out that quietly skipped a step reads exactly like one
that finished — with one deliberate exception: remote branches are not a line at
all, since step 6 no longer touches them.

The dashboard lines carry the drift, so give them numbers rather than a verb:

```
dashboard: regenerated (dashboard.md + dashboard.html, same commit as the record)
  retired:  draft/bug/priors/15_transformed_message_logpdf_jacobian.md — PyAutoFit#1498 merged, scope inside this record
  standing: draft/bug/priors/14_replace_transform_stack_with_bijectors.md — resemblance only
            → /intake reconcile draft/bug/priors
```

## Why the wait ends with the turn

A mobile `/prm` that armed a subscription and an hourly check-in kept renewing it all night with no task active and drained a day's usage (2026-09-03, 02:39 → 12:11 UTC); five batch members did the same on 2026-08-31.

## Notes (moved from prm.md)


- `/prm` merges an **existing** PR. No PR yet → `/ship_library` or
  `/ship_workspace` first; `/prm` will say so rather than opening one. The one
  exception is Mind's own close-out commit, which needs no PR at all: pushing
  the branch is what lands it (step 5.4).
- It never bypasses the Heart readiness gate — that ran at ship time, and a red
  Heart is not something a merge shortcut may re-judge. The **freeze** flag
  (step 4) is a different thing and does not re-run anything: readiness answers
  "is the organism healthy", the freeze answers "is a validation window open
  right now". Merge stops being a human-typed act only where a declared
  `notify` / witnessed `glance` tier and an approved plan or launch grant it
  ("Tiered merge"); otherwise `/prm` is a human-typed door, never
  invoked by the `--auto` queue.
- A task with no issue, no Mind prompt, or no worktree (a direct wiring change,
  say) skips those sub-steps and says so — not an error. That licence does **not**
  extend to the dashboard regen, skippable only where the close-out wrote nothing
  to Mind at all: re-rendering a current tree is a clean-`git status` no-op, so
  when in doubt run it.
