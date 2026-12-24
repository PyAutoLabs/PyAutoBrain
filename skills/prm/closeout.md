# Post-merge close-out

On MCP use [mcp.md](mcp.md); consult [GITHUB_ACCESS.md](../GITHUB_ACCESS.md)
only for an operation missing from that lane.

Read this procedure only after the merge gates in [prm.md](prm.md) pass.
Read [reference.md](reference.md) by the corresponding section, not in full.
All Mind paths below are relative to the resolved Mind checkout.

## 5. Close the task out

Typing `/prm` authorized all of this — and so did the approved plan or launch
of a tiered merge (prm.md "Tiered merge"), which runs this same close-out
in-turn after its bounded wait; the shipping session never leaves a waiter,
timer or subscription behind to do it later. The only questions are the guards
in step 6. Order is forced by the tooling, so do not reorder:

1. **Prove every branch merged, per repo** — a `complete/` record is a write-up,
   not a merge receipt, and a task may have shipped in waves. Ask git, per repo
   the task claims, never the record. Any repo with unmerged commits and no open
   PR **stops the close-out**: a half-merged task must not be recorded complete.
2. **Issue** — post the "Shipped" comment (template: `../ship_library/reference.md`
   → "Issue comments + Mind state"), then close it. `gh issue close` is broken in
   this gh; use the REST path.
3. **Mind: `active/` → `complete/`** — draft the completion body, then one
   verb does the whole Mind-side close-out — the record, the prompt's
   removal, the `active.md` row (and any `parked.md`/`planned.md` pointer),
   the shadow row when the tier is `glance`, and `complete/index.md`:

   ```bash
   python3 scripts/lifecycle.py close <slug> --date <merge date> \
     --from-file <body.md> --pr <Repo#N …> [--tier glance --gate "<cell>" \
     --action <action> --stage <1|2> --actor <class>]  # glance: all required
   python3 scripts/lifecycle.py close … --apply  # then does them
   ```

   **Campaign step row** (an `- adaptation-step:` line, phase 15d): first run
   `pyauto-brain adaptation resume <slug>`. It refuses an unmerged results PR,
   and a results step whose `active/<slug>.md` has no `## Step result` (add it
   from the PR, never from memory, then run it again). Otherwise it
   fires the board refresh and prints the `close` line to use here. A verdict
   PR (row `- verdict:`) resumes the same way; a proposal PR (row
   `awaiting-ruling`) is read, not ruled: resume refuses and the row stays.
   A proposal or verdict PR the human closed unmerged: `pyauto-brain
   adaptation withdraw <slug>`, then apply the close line and every op it
   prints. A `jsonl-upsert` op clears a ruling from the experiment record: apply
   it with `jsonl_upsert(text, key, row)` from Brain's
   `agents/conductors/batch/_mind_writer.py`.

   Read the dry run before `--apply`: it names the record path, the file it
   removes, the entry it drops and every cross-reference you must repoint
   (`draft/`, `active/`, `epics.md`, the registries — it never rewrites those
   itself). It refuses a record that already exists and a slug it cannot
   resolve; `--prompt <path or filename>` names the prompt when the slug does
   not. `lifecycle.py record …` remains underneath for the record alone.

   **Record the scope you merged, not the scope you filed.** On a partial merge,
   record what shipped and re-file the remainder as a fresh
   `draft/<work-type>/<target>/` prompt pointing back at the record. Recording a
   prompt whole on a partial merge is what leaves half-done work on the dashboard
   as pickable backlog.

   **Carry `pending-release:` into the record.** A library PR merged here is not
   a released library, and the `active.md` row that held that fact is about to
   be pruned. Copy every uncleared, well-formed
   `- pending-release: <lib>@<pr-url>` line from the row into the completion
   body verbatim, so the obligation outlives the row and the dashboard's
   **Pending release** section keeps showing it. Carry **only** those: a row
   with none gets none in the record — never a `pending-release: none …`
   placeholder, never a `Repo#N` short form, never a link to a repo outside the
   published set (PyAutoNerves, PyAutoFit, PyAutoArray, PyAutoGalaxy,
   PyAutoLens). Drop such a line rather than copying it; `lifecycle.py check`
   fails on it. `/prm` never
   clears the key — only `/review_release` does, on a release that actually
   published (`PyAutoMind/REFERENCE.md` → "The pending-release chain").

   **3b. Shadow row — tier-`glance` only.** Since 2026-10-02 the window
   counts tier-`glance` merges toward **20 clean rows** (`notify` was granted
   then at 13/40, all clean — `../../AUTONOMY.md` "Merge authority follows
   Consequence — 2026-10-02"). Do it only after sub-step 1 proved every branch
   `MERGED` — the row records what happened to the PR, and before the merge
   there is nothing to record.

   1. **Tier.** The prompt's **declared** `Consequence:` header — never a
      tier `bin/pyauto-brain sizing` would infer. Anything but `glance` —
      **do nothing and say nothing**: no row, no question, no ledger line.
   2. **Gate cell.** Copy it from the task's ship calibration row in
      `PyAutoMind/autonomy_log.md` — `ship_library` / `ship_workspace` wrote
      it at PR-open. No such row (a task that never went through ship)? Write
      the legs from your own step-2 judgement, in the same
      `tests/smoke/review/heart/witness[/adversary]` form. Never invent a
      greener gate than the one that ran.
   3. **Stage.** `2` if an independent-model adversary leg ran on this task,
      else `1`. Stage 1 and stage 2 are never pooled, so this is not a
      judgement call: the leg either ran or it did not.
   4. **The action.**
      - **Tiered merge** (prm.md "Tiered merge" — the shipping session merged
        it): record `merged-unchanged` at merge and **ask nothing**. The
        human reads the post-merge summary and amends the row to
        `merged-after-substantive-change` if they find something
        substantive, or `reverted` if it was backed out — a `reverted` row
        demotes `glance` back to a human `/prm`.
      - **Human-typed `/prm`**: ask exactly this, and nothing else:

        > Merged unchanged, or did you change something substantive first?
        > (substantive = a change you would have minded finding already merged:
        > a changed default, a user-visible error message, a removed or weakened
        > test, a renamed public thing, a wrong docs claim)

        → `merged-unchanged` / `merged-after-substantive-change`.
      `not-merged` is what gets recorded when `/prm` stopped on a guard (step 6)
      and never reached the merge — never a guess at what would have happened.
   5. **Append** — the `--tier glance --gate "<cell>" --action <action>
      --stage <1|2> --actor <class>` flags on the `close` verb above do it
      (`shadow-row` is the verb underneath). `--actor` is required — a
      missing one refuses: human-typed `/prm` → `human-/prm`; in-turn merge
      on the human's explicit merge command → `in-turn-human-commanded`;
      in-turn tiered merge with no human command → `in-turn-autonomous`.
      The first two are left out of the count (reference.md); the tool adds
      `mergedBy`. The dry run prints the row and the new count line
      before anything is written; the row rides the same commit and push as
      the record and the dashboard, never a commit of its own.
   6. **Name it in the ledger** (sub-step 7): "shadow row appended, count
      N/20" — and, for a tiered merge, end the ledger with the post-merge
      summary the human reads in place of the PR: what merged, the witness
      result, and the one-command revert.

   The window's header in `PyAutoMind/autonomy_log.md` carries the rule; the
   earlier tier-`notify` protocol is folded under `## Original prompt` in
   `PyAutoMind/complete/2026/09/prm-shadow-row-notify-tier.md`.
4. **Mind: leave the page true** — the close-out is finished when `dashboard.md`
   stops offering this work, not when the claim is released.
   `dashboard_refresh.yml` heals a stale *render*, never a stale *prompt*, so
   this leg belongs to `/prm` and to nothing else.

   1. **Sweep** — grep the slug and the prompt filename across `draft/`,
      `active/`, `epics.md` and the registry files; repoint or remove every hit
      the merge falsified (an unblocked `blocked-by:`, a finished epic phase, a
      `superseded-by:` chain that now ends in a record).
   2. **Reconcile** — `pyauto-brain intake reconcile draft/<work-type>/<target>`
      over the shipped prompt's folder plus any the merged diff lands in;
      folder-scoped, never whole-backlog. **Proof retires, resemblance reports**:
      a sibling this merge provably covers gets its own record and `git rm` under
      the same `/prm` authorization; one that merely *looks* alike gets a ledger
      line and the `/intake reconcile` door — never a second question (step 6
      owns the only one).
   3. **Regenerate — always**, whatever 1 and 2 found; moving a prompt into
      `complete/` changes the page by itself, so this leg has no "nothing
      changed" exit, only a `--check` that says the render is current:

      ```bash
      pyauto-brain intake --apply dashboard     # writes dashboard.md + dashboard.html + state.json
      pyauto-brain intake dashboard --check     # must print "…are current"
      ```

   Never hand-edit either page. Commit the render **with** the record, then
   `lifecycle.py check` and push Mind with the `prompt_sync_push` line `close`
   printed, plus any sweep paths ([reference.md](reference.md) → "4. Mind: leave
   the page true"). `git show --stat HEAD` must name both
   dashboard files beside the record, or leg 3 did not happen.

   **Push the branch you are on — never force `main`.** On a laptop that branch
   *is* `main`. On a branch-scoped surface (the phone, claude.ai/code, any
   `claude/**` or `codex/**` flow) it is the session's branch, and pushing it is the whole
   job: a close-out diff is ledger by construction, so
   `mind_ledger_merge.yml` merges it into `main` and can delete the branch after its checks pass — no PR, and no "merge that branch too" left for the human. Say in
   the ledger that the Mind branch was pushed and will land itself. Two things
   change that: the close-out also touched `scripts/`, `.github/`, `skills/` or
   another code path (then the branch waits for a human — say so plainly), or
   `lifecycle.py check` fails (then it was never going to merge; fix the drift).
   `python3 scripts/ledger_merge.py classify --base origin/main` in the Mind
   checkout tells you which of the three you are in.
5. **Worktree** — `worktree_remove <task>`, never `rm -rf`. It refuses on a dirty
   repo and on a claim still registered in `active.md` — which is exactly why
   step 3 comes first. Untracked and ignored files go only if the human-ruled
   allowlist in `bin/worktree_regenerable.py` covers them (simulated datasets,
   test-mode output, tool caches); anything else makes it refuse and name the
   paths. You never judge what is regenerable and never clean the tree to get
   past a refusal: quote the named paths, with sizes, and ask the human once
   (prm.md step 6).
6. **Local branches only** — delete a local `feature/<task>` left in the
   canonical checkout, never one whose merge you did not prove in sub-step 1.
   **The remote branch is not yours to delete**: GitHub removes a merged head
   itself, and `branch_sweep*.yml` / `/repo_cleanup` collect what escapes.
   Nothing to do, and no ledger line — not "deferred", not "blocked".
7. **Report the ledger** — PRs merged, issue closed, record path, `active.md`
   released, **dashboard regenerated** (plus any sibling retired, any suspect
   left standing with its `/intake reconcile` prefix), worktree removed, and
   anything skipped. That dashboard line is not prose: if you cannot write it,
   leg 4.3 did not run — go back and run it.

**On `mcp`:** 1 and 2 run as usual; 3 works if PyAutoMind is checked out, else
the record is pending. Leg 4 needs **both** checkouts (state is Mind's, renderer
is Brain's): with only Mind, sweep and reconcile and leave the render to
`dashboard_refresh.yml`; with neither, call the leg pending rather than implying
the page is true. 5 and 6 are local-only — name 5 outstanding, say nothing of 6.
