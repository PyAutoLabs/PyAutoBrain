# start_dev — reference detail

Long-form templates and procedures factored out of `start_dev.md` to keep the
primary skill concise. The body skill is authoritative for the flow; this file
holds the verbatim formats it points at.

> No `gh` on a remote session — map each `gh` step via [`../GITHUB_ACCESS.md`](../GITHUB_ACCESS.md).

## Issue body

The issue body is assembled and created by the Mind primitive `/create_issue`
(see `PyAutoMind/skills/create_issue/SKILL.md` → "Assemble + create the issue").
start_dev does **not** call `gh issue create` itself — it supplies the content
and delegates the write.

When delegating, pass these in the plan content so create_issue includes them in
the collapsible detailed block (they are start_dev-specific extras on top of
create_issue's base template):

- **Work Classification** — `Library / Workspace / Both`
- **Worktree root** — `~/Code/PyAutoLabs-wt/<name>/` (created later by `/start_library`)

## Registry entries

### active.md (no conflict — task can start)

Local/worktree-capable surface:

```markdown
## <task-name>
- issue: <issue-url>
- session: <actual harness; known session ID or URL, otherwise unavailable>
- status: <library-dev | workspace-dev>
- worktree: ~/Code/PyAutoLabs-wt/<task-name>
- repos:
```

GitHub-control-only surface:

```markdown
## <task-name>
- issue: <issue-url>
- session: <actual harness; known session ID or URL, otherwise unavailable>
- location: github-api-only (no local clone or task worktree)
- status: <library-dev | workspace-dev>
- repos:
  - <repo>: feature/<task-name>
```

`status` follows the classification: library work or both → `library-dev`;
workspace work → `workspace-dev`. Record a `worktree:` only when that path
really exists. The `repos:` bullets are the cross-environment claims; they are
required even when no local worktree exists.

### planned.md (conflict — task is queued)

```markdown
## <task-name>
- issue: <issue-url>
- planned: <YYYY-MM-DD>
- classification: <library | workspace | both>
- suggested-branch: feature/<name>
- blocked-by: <conflicting-task-name> (using <repo>)
- affected-repos:
  - <repo1>
  - <repo2>
```

A "conflict" means another `active.md` entry already claims one of the target
repos in its `repos:` block. `worktree:` is location metadata, not the claim.
Tasks editing different repos run in parallel; two tasks wanting the same repo
must serialise. After a blocking task ships,
`/health status` shows the queued task as ready, then `/start_library` or
`/start_workspace` begins it.

Legacy check: if a target repo's **main checkout** is on a feature branch not
referenced by any `worktree:` claim, warn (unregistered prior-session work) —
ask whether to proceed; don't treat it as an automatic conflict.

## Tier + merge mode line

`start_dev` step 3. The line follows the prompt's **declared** `Consequence:`
(never sizing-inferred), per [`../../AUTONOMY.md`](../../AUTONOMY.md) "Merge
authority follows Consequence — 2026-10-02":

```
Tier: notify — merge mode: auto-merge on green (in-turn wait, then /prm close-out)
Tier: glance — merge mode: auto-merge on green if the Witness passes, post-merge summary
Tier: judge (or undeclared) — merge mode: human /prm
```

Produce it with `pyauto-brain merge-mode <prompt>` (add `--auto` under
`--auto`, `--in-shift` in a shift worker). It prints one line, `effective
level: <level>; merge mode: <mode>`. Put that line in the plan before work
starts, so a worker and a reader see the same answer (ruling R3, AUTONOMY.md
"`notify` merges under `--auto` and inside a shift — 2026-11-17").

## Branch survey (the former /plan_branches)

Run after the plan is approved (start_dev step 4): survey every repository the plan will touch, report branch state, and propose a single working branch name for the task.

A PyAutoBrain planning entry point — branch/worktree setup is the dev workflow's
own feature-dev git mechanics (not Build, which is release-only); task state is
PyAutoMind. Shared organ boundary and the execution-environment model are in
[`../WORKFLOW.md`](../WORKFLOW.md).

## Steps

1. **Identify affected repositories**

   Review the approved plan and list every repository that will be modified. Only include repos that the plan actually touches — do not list all repos from `settings.json` if they are not relevant.

2. **Report current branch state for each affected repo**

   For each affected repository, run:
   ```bash
   git -C <repo_path> branch --show-current
   git -C <repo_path> status --short
   ```

   Display a table like:

   ```
   Repository              | Current Branch | Dirty?
   ------------------------|----------------|-------
   ./PyAutoFit             | main           | clean
   ./PyAutoArray           | feature/xyz    | 2 modified
   ```

   If a repo is on a non-main/non-master branch or has uncommitted changes, flag it with a warning — this may indicate another task or agent is active there.

3. **Check for active agents, recent branches, and worktree claims**

   Source the worktree helper and list anything already claimed by another task:

   ```bash
   source "${PYAUTO_BRAIN:-$(test -d organs/PyAutoBrain && echo organs/PyAutoBrain || echo PyAutoBrain)}/bin/worktree.sh"
   worktree_list_claimed
   ```

   This prints one line per `(task, repo, branch, worktree_path)` quadruple currently registered in `active.md`. For each affected repo the new plan wants to touch, check whether a different task already claims it via a `worktree:` field. If so, flag it as a **hard conflict** — the new task cannot start until the other one ships.

   **The guard fails closed (#225).** `worktree_check_conflict` resolves `active.md` under `$PYAUTO_MAIN` (default `$HOME/Code/PyAutoLabs`). When it cannot find the registry it exits **3** with `CANNOT VERIFY`, rather than reporting "no conflict" from a read that never happened — outside local-dev, set `PYAUTO_MAIN` to the directory holding your PyAutoMind checkout. `--allow-missing-registry` proceeds **unguarded** and says so; use it only when you have confirmed by other means that nothing else claims the repos. Exit `1` is a real conflict; `0` is genuinely clear. A claim whose `coordination:` / `conflict-override:` line names the requesting task (`-` and `_` alike, whole token) frees every repo in that claim's `repos:` block for that task only, as the planner does. The task answers to its `<task-name>` slug and to its prompt's stem — the name overrides and the planner use — from `--prompt <prompt-file>` (pass it: a worker's slug is usually shorter than its prompt stem) or from the `prompt:` line of its own `active.md` entry once registered: the guard prints `OVERRIDE: <repo> claimed by '<holder>' — shared with <task> (conflict-override)` and does not count it — the same `coordinated_for` rule the batch planner applies (`agents/conductors/batch/_claims.py`, #751); if the helper cannot run, the claim conflicts as before. The guard reads claims from `active.md` only (not `planned.md`/`parked.md`). It also prints `WARNING: <repo> has unregistered worktree <path> (<branch>)` for each on-disk linked worktree of a requested repo that no `active.md`/`parked.md` `worktree:` path covers (#470) — the exit code is unchanged; read the warning, and use the report-only `worktree_audit_orphans` for the cross-repo sweep (`ORPHAN` rows with ahead/behind/dirty, `STALE?` for zero-commit claims) before any `/repo_cleanup`.

   Then, for each affected repo, also run:
   ```bash
   git -C <repo_path> branch --sort=-committerdate | head -5
   ```

   Show the 5 most recent branches per repo so the user can spot ongoing work that pre-dates the worktree flow. A feature branch on the main checkout that is **not** referenced by any `worktree:` claim is unregistered work, not a conflict — surface it as a warning, not a block.

4. **Suggest a unified branch name**

   Propose a single branch name to be used across all affected repos. Use the format:
   ```
   feature/<short-description-of-plan>
   ```

   The name should be:
   - Descriptive of the task from the plan
   - Lowercase, kebab-case
   - Short (under 50 chars)

5. **Present summary for approval**

   Display the full summary:
   - List of affected repos
   - Current branch and dirty state for each
   - Recent branches for each
   - Any warnings about potential overlap
   - The suggested branch name

   Then ask the user:
   - "Does this branch name work, or would you like a different one?"
   - "Are any of the flagged repos a concern? Should we wait or coordinate?"

   **Do not proceed with any work until the user confirms the branch name and acknowledges any overlap warnings.**

6. **On resume: verify branches and worktree match the plan**

   When resuming work on an existing plan (e.g. a new conversation continuing previous work, or returning after a break), run this verification step **before making any edits**:

   a. Read the plan or `active.md` entry to find the agreed branch name, the worktree root path (`worktree:` field), and the list of affected repositories.

   b. **Verify the worktree root exists on disk:**
   ```bash
   test -d "$WT_ROOT" && echo "present" || echo "MISSING"
   test -f "$WT_ROOT/activate.sh" && echo "activate.sh ok" || echo "activate.sh MISSING"
   ```

   If the worktree root has been deleted but `active.md` still lists it, stop and ask the user whether to:
   - Re-create the worktree via `worktree_create <task-name> <repos...>` (resumes the task), or
   - Abandon the task and remove its entry from `active.md`.

   c. For each affected repo listed in the task, run `git -C "$WT_ROOT/<repo>" branch --show-current` and compare against the expected branch. Display the comparison table:

   ```
   Repository              | Expected Branch       | Actual Branch         | Status
   ------------------------|-----------------------|-----------------------|--------
   $WT_ROOT/PyAutoFit      | feature/my-task       | feature/my-task       | OK
   $WT_ROOT/PyAutoArray    | feature/my-task       | main                  | MISMATCH
   ```

   d. If **all repos match**: confirm and continue work. Remind the user to `source "$WT_ROOT/activate.sh"` if they're in a fresh shell.

   e. If **any repo is on an unexpected branch**:
      - Flag each mismatch with a warning
      - Ask the user whether to:
        - Switch the mismatched worktree to the expected branch (`git -C "$WT_ROOT/<repo>" checkout <expected>`)
        - Continue on the current branch (with acknowledgement)
        - Abort and investigate
      - **Do not proceed with any edits until the user responds.**

## Execution environments

The steps above assume a local-dev checkout with task worktrees. In other
execution environments (see [`../WORKFLOW.md`](../WORKFLOW.md)):

- **GitHub-control-only** (no local tree): read current branch state through the
  authenticated GitHub operation surface instead of local `git -C`. **Do not
  skip task-claim checks**: fetch current `PyAutoMind/active.md` and compare the
  target repos against every other entry's `repos:` bullets. If Mind cannot be
  read, the conflict check is unverifiable and the run **must fail closed**.
- **Remote/CI with clones:** use the clones for branch/dirty state, but the same
  current Mind `repos:` claims remain authoritative for cross-session
  conflicts.

Use the repo → owner mapping in WORKFLOW.md. Suggest the branch name and present
the same summary in every environment; on resume, verify the remote branch and
exact commit through GitHub when no clone exists.

This is the same reasoning in every environment — only the source of branch state
differs (local git vs GitHub API). It is not a separate "mobile mode".

Resume metadata must describe the active harness. Record `codex resume <id>` or
`claude --resume <id>` only when that harness and its real session ID are known;
otherwise retain the known harness and mark the ID unavailable. Preserve earlier
session records verbatim when resuming work from another harness.

## Prompt-path edge cases

If the user gives a development task with **no** prompt path, first write a
concise prompt file under the resolved Mind checkout’s `draft/<work-type>/<target>/` folder
(include the original request verbatim), then continue with that path. Never
write one under `human_review/` — that folder is shipped work awaiting a human's
sign-off, not work to start, and it is filed only by an explicit `/intake`
declaration.

A `draft/human_review/…` path handed to `/start_dev` is almost certainly a
mistake: the work it names already shipped. Say so and offer the review (read
the prompt, find the merged PR and the `complete/` record, report back) instead
of opening a worktree — unless the user confirms they want new development, in
which case file that as its own ordinary prompt.

## --auto mode (read only when launched with `--auto`)

Only when the human launches with an explicit `--auto` (never ambient — the
activation rule in [`../../AUTONOMY.md`](../../AUTONOMY.md)):

1. Compute the **effective level** = min(prompt `Autonomy:` header, work-type
   cap from the contract); missing header → `human-required`. Run
   `pyauto-brain merge-mode <prompt> --auto` (`--in-shift` too in a shift
   worker) and put its one line, `effective level: <level>; merge mode:
   <mode>`, on the issue with the plan.
2. **`safe`** → skip the Plan-Mode hold: write both plan levels into the issue
   (step 5 below) and proceed straight through steps 4–7 and into
   `start_library`/`start_workspace` and implementation. The plan the human
   would have approved is on the issue for post-hoc validation.
3. **`supervised`** → the **ship checkpoint does not park**: it resolves to
   decide-and-flag ([`../../AUTONOMY.md`](../../AUTONOMY.md),
   "Decide-and-flag") — ship through the autonomous-ship gate, flag the
   decision in the PR body, and **end at PR-open** (a `decision-taken` PR is
   never auto-merged, whatever its tier). Label the PR `decision-taken` only
   when a decision was actually taken. A `notify` task whose cap lowered it to
   `supervised`, with its `Witness:` held and no decision taken, goes on to the
   tiered merge (ruling R3, AUTONOMY.md "`notify` merges under `--auto` and
   inside a shift — 2026-11-17"); with no `Witness:` declared it ends at
   PR-open for `/prm`. Every
   *other* judgment gate — a scope/design fork the plan didn't settle, a second
   flagged decision, a hard blocker — still becomes a batched issue question
   with an `awaiting-input` park (the contract's "Checkpoint-and-continue"
   section: question → park → next independent step or task → resume from
   `active.md`); mechanical stretches proceed.
4. **`human-required`** → `--auto` changes nothing; today's flow.
5. If the human acknowledged a Heart YELLOW reason set at launch, record that
   exact list in the task's `active.md` entry (`- heart-ack:` block) — the
   ship gate's leg 4 reads it; it never extends to new reasons.

Everything downstream (`ship_*` under `--auto`) is gated by the four-leg
autonomous-ship gate and **ends at PR-open** — or, for a declared `notify` /
witnessed `glance` task, at the in-turn tiered merge, which the `--auto` or
batch launch approval authorizes (the plan's tier + merge-mode line, step 3).
Default runs without the flag are unchanged: present-and-wait.
