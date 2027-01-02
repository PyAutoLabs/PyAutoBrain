# The autonomy contract

The **one canonical page** for how much human checkpointing a workflow run
needs. Mind prompts carry `Autonomy: safe | supervised | human-required` in
their header (written at conception by the Intake Agent via the sizing
faculty — `PyAutoMind/README.md` "Prompt file format"); this page defines what
those levels *do* at each checkpoint. Every workflow skill links here instead
of restating checkpoint rules — if you are editing autonomy prose anywhere
else, stop and edit this file.

Levels are consumed **only as defined here**. A level is an input to a gate,
never a bypass of one.

## The checkpoints

Where the dev workflow stops for a human today:

| # | Checkpoint | Lives in |
|---|------------|----------|
| 1 | **Plan approval** — present the plan, wait for explicit approval before any edit | `start_dev` (Plan Mode) |
| 2 | **Ship PR sign-off** — review of `## API Changes` / `## Scripts Changed` before commit/push/PR | `ship_library` / `ship_workspace` |
| 3 | **Heart YELLOW acknowledgement** — warnings surfaced, proceed only on explicit go-ahead | ship gate (`skills/WORKFLOW.md` "Heart readiness gate") |
| 4 | **Merge / issue close** — by the declared `Consequence:` tier: `notify` / `glance` merged in-turn by the shipping session on green CI; `judge` or undeclared offered after shipping, never automatic ("Merge authority follows Consequence", 2026-10-02) | post-ship / `/prm` |
| 5 | **Version ask** — the minor-version choice | `pre_build` |
| 6 | **Post-merge cleanup confirmation** — worktree removal, branch deletion, registry moves | `ship_*` cleanup |

## Levels × checkpoints

| Checkpoint | `safe` | `supervised` | `human-required` |
|------------|--------|--------------|------------------|
| Plan approval | write plan to the issue, proceed | write plan to the issue, proceed | present + wait |
| Ship PR sign-off | proceed through the autonomous-ship gate; end at PR-open | park (`awaiting-input`), question to the issue, continue elsewhere — except under an explicit `--auto` launch, where it resolves to decide-and-flag (below; 2026-09-07) (a `notify` task merges in-turn under R3, "`notify` merges under `--auto` and inside a shift — 2026-11-17"; inside a shift it ends at PR-open and the close-out merges, 2026-11-19) | present + wait |
| Heart YELLOW | park, unless the reason set was human-acknowledged at launch (see the autonomous-ship gate) | same as `safe` | present + wait |
| Heart RED | stop, report | stop, report | stop, report — a live human may separately invoke the development override or corrective-PR exception below; neither is an autonomy level |
| Merge / close | by declared `Consequence:` (2026-10-02 section) | by declared `Consequence:` | by declared `Consequence:` |
| Version ask | n/a — release stays `human-required` (sole exception: the scheduled-nightly standing grant, dated below) | n/a | ask |
| Cleanup | proceed + log | proceed + log | confirm |

The difference between `safe` and `supervised` is the ship step and judgment
gates: `safe` runs end-to-end to an open PR; `supervised` proceeds wherever the
path is mechanical but converts each judgment gate into a batched question on
the issue and moves on — **checkpoint-and-continue**, defined in its own
section below.

## Per-work-type caps

A prompt's header never exceeds its work-type cap. The **effective level** is
`min(header, cap)`; a missing header means `human-required`.

| Work-type | Cap | Why |
|-----------|-----|-----|
| `refactor`, `test`, `maintenance` | `safe` | behaviour-preserving by definition; tests + review are a near-complete gate |
| `feature`, `docs` | `safe` at Difficulty ≤ `medium`; `supervised` at `large` and above | raised 2026-07-09 on calibration evidence (see "Calibration review — 2026-07-09") |
| `bug` | `supervised` | the log holds too few bug rows to justify raising (graduation rule below) |
| `research` | `supervised` | output is judgment-shaped |
| `release` | `human-required` | always, for manual and agent-initiated releases; the **sole** exception is the scheduled-nightly standing grant below (2026-07-09) |

Raising a cap is a doctrine edit to this page and must cite calibration-log
evidence.

### Graduation and demotion

A cap may rise one level only when the calibration log holds **≥ 10 clean
rows** for that work-type since the last doctrine edit — *clean* means outcome
`merged-unchanged`, or `amended` where the amendment was a human-directed
scope addition rather than a correction of the run's own work — and **zero
`rejected`** rows over the same window. Any `rejected` row demotes that
work-type's cap one level immediately, pending a review that cites the row.
Both directions are dated doctrine edits to the table above, citing rows.

### Multi-repo autonomy experiment — 2026-08-30

`infer_autonomy` (the conception heuristic in
`agents/conductors/intake/_intake.py`) returned `supervised` whenever a prompt
named more than one repo. Repo count is *blast radius*, and blast radius is
already priced — `estimate_difficulty` adds 2 points per repo beyond the first.
This field is supposed to encode whether a **human's judgement** is required, and
a change touching four repos mechanically needs no more judgement than the same
change touching one. The trigger is removed.

**This is an experiment, not a graduation, and it is deliberately not justified
by the calibration log.** The tempting argument — 238 rows, zero `rejected` —
does not survive reading: the rows run densely 2026-07-08 → 08-01 and then stop
(about seven cover all of August, against 332 completion records), so the base is
human-in-session work rather than the unattended regime this would license; the
human was in the loop for nearly every row, so failures were corrected before
they could become rows; `rejected` is structurally unreachable (a withdrawn
five-PR mechanism was logged `reverted`, a human rejecting a run's
recommendation `amended`, and two rows say verbatim "NOT a clean row for
graduation purposes"); and most of all, the 2026-07-09 review raised the
work-type caps **because** this heuristic stayed conservative about multi-repo
work. Every clean row was produced with the guard switched on. Evidence
collected under a safety device cannot license removing the device.

**Measured effect** (all 153 `draft/` prompts, re-derived, nothing written):
`safe` 30 → 55, `supervised` 117 → 92, `human-required` unchanged at 6.
`repo_count > 1` is the *sole* supervised trigger for **25** prompts — the
largest single one, ahead of `large`-or-above (20) and architectural risk (17).

Note what that also refutes: the multi-repo rule was **not** the cause of the
backlog reading 120-of-137 `supervised`. Those levels are declared, written by
earlier intake runs, and the triggers overlap heavily. Removing this one is
worth doing on its merits and frees 25 prompts; it is not the unblocking of the
backlog it was first taken for, and phase 3's ship-sign-off change is where that
actually lives.

**A first draft of this change also added `human_judgement` as a supervised
trigger in `repo_count`'s place. It was measured and reverted**: `safe` fell to
24, because the ambiguity keywords fire on 63% of prompts and catch well-written
ones indiscriminately. It was the same mistake as the rule it replaced — a loose
proxy standing in for a judgement it does not measure. Recorded here so nobody
re-proposes it.

**Terms of the experiment:**

- **20 unattended launches** under the new rule.
- The **independent-model adversarial review leg** is mandatory for them. Until
  that leg exists (batch epic phase 3), the experiment **does not start** — the
  rule change ships, but no launch counts toward the window.
- Calibration rows written **per work-type**, since the graduation rule is
  per-work-type and the figure usually cited is an aggregate.
- A new outcome value, **`rejected-at-review`**, stamped by the **human** in
  their review slot. Without it the demotion trigger cannot fire, and an
  experiment that cannot fail is not evidence.
- **Revert condition:** any `rejected-at-review` row, or a window that closes
  with fewer than 20 launches and no clean read, reverts this edit and restores
  the `repo_count > 1` trigger.

### The scheduled-nightly standing grant — 2026-07-09

The human decided (2026-07-09, recorded in
[PyAutoBuild#127](https://github.com/PyAutoLabs/PyAutoBuild/issues/127)) that
the **scheduled nightly release path** is human-pre-authorised as a standing
grant: once armed, nightly runs perform full live PyPI releases unattended,
with no per-release human approval. This is a deliberate, dated, scoped
exception to the release cap above — not a weakening of it.

**Scope — the grant attaches to the schedule, not to the pipeline:**

- It covers exactly the scheduled nightly driver defined in
  `PyAutoHands/docs/nightly_release_design.md`: activity-gated (quiet nights
  skip, loudly), Heart-GREEN-gated (STALE/YELLOW/RED stop the run — on this
  path YELLOW is never acknowledged by anyone; there is no force input), and
  kill-switchable (the `NIGHTLY_RELEASES` repo var).
- Its only automatic starters are the 02:00 UTC timer (`nightly_timer/`) and
  GitHub's schedule as its backup (`nightly-release-backup.yml`), because GitHub
  delivers schedules hours late (human decision 2026-12-17, PyAutoBrain#860).
  The kill switch applies to both.
- **Manual and agent-initiated releases remain `human-required`, unchanged.**
  No agent may dispatch or invoke the nightly path to route a release around
  a human — a release wanted *now* is a manual release and takes the human
  gate.
- `pre_build`'s minor-version ask is automated on this path only (the date
  scheme derives it, `YYYY.M.D.1`); the interactive ask is unchanged for
  manual releases.
- The human's role on this path: the kill switch, responding to pages
  (any stop/red/anomaly notifies), and reviewing the Brain board digest of what
  shipped.

Revoking the grant is one act (unset `NIGHTLY_RELEASES`) and needs no
doctrine edit; removing this section is the doctrine edit that retires it.

## Activation

- Levels bind **only** when the human launches with an explicit `--auto`.
  Default invocations behave exactly as before this page existed —
  present-and-wait at every checkpoint.
- Opt-in per invocation, never ambient: no config flag, no environment
  variable, no "remembered" mode.

### What a batch launch is — 2026-08-30

A batch dispatches work into a shift that outlasts the human's session, and
waves of it may start hours after they left. Read against the rule above, a wave
firing at 4am under an approval given at 17:00 is a **stored grant** — the exact
shape the corrective-PR section voids ("a stored, reused or 'standing'
authorization does not count — it must be for this RED, **now**"). So the term
is defined here rather than left for an implementation to settle by accident:

**A batch dispatch is ONE launch.** Specifically:

- Its **membership is fixed at approval**, in the slot, by the human. A task not
  on the approved list is not launched, however ready it looks and however much
  budget is left.
- Its **grant expires at the end of the shift.** A member not dispatched within
  it returns to the queue and needs the next slot's approval.
- Its **terms are written down** — members, the acknowledged Heart reason set,
  the effective level per member — in `batches/<date>-<am|pm>.md`, where they can
  be read afterwards against what actually happened.
- **The human performs the dispatch.** A scheduler may build the review packet
  and may wake a session, but the act that starts work on the approved list is
  theirs. This is the line that keeps "never ambient" true: the schedule carries
  the *timing*, never the *authority*.

What this deliberately does **not** grant: a standing batch, a recurring
approval, or a config flag that makes the next batch launch itself. Each shift
is approved in its own slot, or it does not run.

**Amendment 2026-08-31 — the shift is declared, not scheduled.** The text above
leaves "the end of the shift" to be settled by whatever rhythm the workflow
happens to run on. It is settled here instead, by the human: at dispatch they
state **`review-at:`** — an ISO timestamp for when they expect to be back — and
**the shift is the interval dispatch → `review-at:`**. It is written into
`batches/<date>-<am|pm>.md` beside `dispatched:`, and the grant expires there,
whether or not they actually return. A slot is whenever the human comes in;
there is no daily baseline and no second-slot assumption, so the horizon cannot
be inferred and must be stated. A batch dispatched with no `review-at:` in its
record has no defined expiry, which is the stored grant this section exists to
forbid — so it is not dispatched until the human says when.

*Revert condition:* if a batch is ever found to have launched work its approval
list did not name, batching returns to per-task `--auto` until the cause is
found.

## Checkpoint-and-continue (`supervised`)

The operational mechanics of the levels-table behaviour: a run writes a
clear question and stops at a judgment gate, and auto-advances between tasks
otherwise.

- **Trigger** — any judgment gate the levels table marks as a question for
  `supervised`: ship sign-off, a scope/design fork the plan didn't settle, an
  ambiguous classification, a FINDINGS verdict the run cannot resolve
  mechanically. Mechanical stretches never pause.
- **The question** — one batched comment per pause on the task's GitHub
  issue, written to be answerable cold: what was being done, the fork and the
  options, the run's recommendation, and what happens on each answer. Never a
  trickle of one-liners (match the conversational issue-update style).
- **Parking** — set the task's `active.md` entry to `status: awaiting-input`
  and add `- question: <issue-comment-url>`; push Mind. `active.md` is the
  shared cross-environment state — no new store, no daemon.
- **Continue policy** — in order: the next *independent* step of the same
  task (one whose outcome no pending answer can invalidate); else the next
  queued task; else end the run cleanly with a summary of every parked
  question.
- **Resume** — the human answers on the issue (or relaunches); any
  environment reads `active.md`, finds `awaiting-input` + the question
  pointer, and continues from the recorded state.
- **Hard blockers** are not questions — a thing that cannot work is written
  up per the prompt's fallback clause and the task parks as blocked; it never
  becomes a question for the human to answer.

An interactive `supervised` run parks at ship sign-off exactly as above —
the human is one message away, so the round-trip is free. Under an explicit
`--auto` launch the ship checkpoint instead resolves to **decide-and-flag**
(next section, extended to it 2026-09-07): the run ships to an open PR and the
decision is flagged there. A `decision-taken` PR is never auto-merged — its
merge stays a human act whatever its tier ("Merge authority follows
Consequence"), and no run ever bypasses the gate — checkpoint-and-continue frees the human's session, not the
checkpoint.

### Decide-and-flag (`--auto` launches) — 2026-08-30, extended 2026-09-07

Park-and-ask is the right behaviour when a human is one message away. Under an
unattended launch it costs the whole run: the run stops, the question waits until
the human next comes in, and the task needs a second dispatch. So a run under an
explicit **`--auto` launch** — a batch launch included — may, at a judgement
gate, take the more reversible option and record it instead of parking.

**Extended 2026-09-07 to every explicit `--auto` launch, and to the ship
checkpoint of an effective-`supervised` run.** The human's direction
(2026-08-31): *"I dont really want these parked at ship judgements, ideally we
send off a batch and then dont think about it again, the parked thing is an
annoying middle ground which requires human time."* The argument: every
autonomous run already ends at PR-open with merge left to the human (a `notify` task merges in-turn under R3, "`notify` merges under `--auto` and inside a shift — 2026-11-17"; inside a shift the close-out merges it since 2026-11-19), so **the PR
review IS the approval the `supervised` level exists to provide**. A mid-run park
at ship sign-off is a redundant *second* checkpoint — it costs a GitHub-issue
round-trip before a PR even exists, and then asks the human for the same
judgement again at merge. The evidence, 2026-08-31: two supervised-capped
`--auto` runs took decide-and-flag (PyAutoFit#1554, PyAutoMemory#76) and gave
exactly one review surface; three took the park branch (PyAutoHands#272,
PyAutoFit#1552, euclid#47) and each needed a separate human judgement before a PR
existed. The scope is **explicit `--auto` launches only** — an interactive
`supervised` run keeps park-and-ask, because there the human is one message away
and the round-trip is free. `human-required`, `Unattended: never` and
`Blocked-by:` are unchanged and never run unattended. Every limit below is
unchanged, **including "never for a `judge`-tier task"**: a `supervised` run that
reaches a judge-tier gate other than ship sign-off still parks.

**Narrowly**, because the agent deciding is the poorest available judge of its
own decision's scope. The base rate is measured, not feared: **68 of 332
completion records in 2026-08 (20%) carry a correction or a retraction**,
including one whose own claim was later marked "FALSE when this record was
written". And *reversible* is the wrong axis on its own — an API-philosophy fork
decided on behalf of an external reporter is trivially reversible in git and
irreversible in public.

The limits, all of them:

- **At most ONE flagged decision per PR.** A second judgement gate parks the run
  exactly as today. One is a note a reviewer can hold in their head; three is a
  design review they did not agree to do.
- The PR body must state the **rejected alternative** and the **one-command
  revert**. *If the run cannot write the revert, the decision was not reversible*
  — park.
- **Never** where the decision touches a public API, a default value, an error
  contract, or a file named in an external reporter's issue.
- **Never** for a `judge`-tier task (`Consequence:` — REFERENCE.md "The
  review-cost model"). A tier that costs a PI's quarter-hour is one where the PI
  makes the call.
- The PR carries a `decision-taken` label so the review surface sorts it above
  clean work, and the calibration row names it.

This moves review debt from the issue tracker into the diff, which is a real
cost — the diff is where an overloaded reviewer is least able to interrogate a
choice. The cap, the revert line and the tier exclusion are what keep that cost
to one bounded item per PR rather than an unmarked scatter.

*Revert condition:* two flagged decisions the human would not have taken retires
this section; it returns to park-and-ask. Or one `supervised` `--auto` run
opening a PR the human would have wanted stopped before it existed — the ship
checkpoint returns to park-and-ask (2026-09-07).

## The autonomous-ship gate

An unattended ship (checkpoint 2 at `safe`) requires **all four legs**, no
substitutions — **plus leg 5 under a batch launch**, where no human is reachable
and the review leg's independence stops being optional. Audited 2026-07-08
(issue #38); each leg carries an applicability rule so "n/a" is a stated fact,
never an assumption:

1. **Tests** — worktree pytest (full suite, `-x`) on every **shipped** repo,
   *plus* every downstream library repo when the diff touches public API
   (review-surface `python-source` flag with Removed/Renamed/Changed-Signature
   entries). The audit found the shipped-repos-only contract papers over
   downstream breakage with human PR review — an autonomous run doesn't have
   that reviewer, so it runs the dependents' suites too. Repos with no test
   dir (organism/doc repos): leg is n/a, stated in the PR body. Inside a
   shift the worker runs the changed and covering test modules plus the
   `Witness:` instead, and PR CI is the full-suite verdict: ruling S1 in
   "Shift speed — 2026-11-19" below.
2. **Smoke** — the curated `smoke_tests.txt` subsets, run with the task
   worktree's `activate.sh` sourced so they exercise the branch. Applies
   where the changed repo has a downstream script surface; organism/doc-only
   changes: n/a, stated in the PR body. Never grow the curated lists to make
   this leg feel stronger. **Split by who runs it (2026-11-19, PyAutoHeart#352,
   the human's "approve C"):**
   - *Worker (shift or `--auto`)* — a **targeted** smoke only, beside the
     changed repo's unit tests and the task's `Witness:`:
     `pyauto-heart smoke --targeted --changed-files <the diff's files>` runs
     the curated scripts that reference the changed code (a changed module's
     import path, or a public name the diff touches); none match → the
     cheapest script of the changed repo's own workspace, as an import check.
     The PR body says which smoke ran.
   - *Before any unattended merge* — no full smoke since ruling S2 ("Shift
     speed — 2026-11-19" below; M3.7b, PyAutoBrain#688). The pre-merge smoke
     is the worker's targeted smoke, and PR CI must be green. The full sweep
     runs in the cloud after the merge: the Workspace Smoke workflow, nightly
     (M3.7d), and at the close of every shift that merged a library or
     workspace PR (M3.7e, live; S4 below). Until S2 the close-out ran
     `pyauto-heart smoke --affected-by <the PR's repo> --jobs 3` on the PR
     head; S2's revert condition brings that back.
   - *PRs bound for the human's `/prm`* (`decision-taken`, `judge`, a
     public-name hit, a refusal) — no automatic full sweep: the worker's
     targeted smoke plus PR CI; the human runs `/smoke_test` if they want it.
   A human `/smoke_test` with no flags still runs every workspace serially.
3. **Review** — review-faculty verdict **CLEAN**
   (`agents/faculties/review/AGENTS.md`). FINDINGS → resolve and re-review, or
   park to a human checkpoint; BLOCKED → park. When the surface lifted any
   `claims to falsify`, CLEAN carries one disposition line per claim
   (basis-cited / idle / finding — faculty AGENTS.md step 2a); a bare CLEAN
   over a non-empty claims surface is malformed evidence, not CLEAN.
4. **Heart** — the **scoped development-ship verdict** (changed 2026-11-12,
   PyAutoHeart#340; ruling M2.1 in "M2 rulings — 2026-11-12" below):
   `pyauto-heart readiness --dev --repos A,B --json`, with the repos taken
   from the task's `repos:` in `PyAutoMind/active.md`
   (`consult_vitals_verdict --repos "$(active_task_repos <task>)"`). Only CI
   on `main` of the touched repos and their dependants blocks; every other
   reason comes back in `shown_reasons` and is listed in the PR body without
   blocking. A touched repo on Heart's `not_heart_gated:` list (profiling,
   inference, assistants, visualization, Scientist, Broca, Cortex; ruling
   2026-11-13, PyAutoHeart#343) is *gate-deferred*: shown, never STALE, and
   its PR checks decide at merge — at least one completed check, all green,
   or the merge is the human's. Only **GREEN** passes. **STALE** — in-scope evidence missing,
   unfinished, or older than 6 h — **never passes**: re-check, or park. With
   **no Heart CLI** (a web session) the one fallback is the *published*
   organism-wide feed: GREEN and under 6 h old passes, because it is at least
   as strict as any scope; anything else parks. Any other scoped read that
   cannot be made (an empty `repos:`, a Heart without the gate, an unknown
   repo name) is "unknown" and parks. Until this change the leg
   read the whole-organism verdict and let STALE pass; the scoped verdict has
   no YELLOW tier, so the YELLOW acknowledgement below (bound to the *exact
   reason list* at launch, for that launch only) applies only if a YELLOW
   verdict is ever returned. Releases are unaffected — they ask the unscoped
   verdict and always require GREEN.

5. **Independent adversary** — **added 2026-08-30, required for a BATCH
   launch** (below) and for any run counting toward the multi-repo autonomy
   experiment; optional elsewhere. A second reading of the same diff by a
   **different model from the one that wrote it** (since 2026-11-22 an
   independent Opus session by default: "Adversary model default —
   2026-11-22" below), whose job is not to review
   the change but to **falsify its claims — the `Witness:` first**. Run it as
   `pyauto-brain review --task <name> --witness "<the prompt's Witness:>"
   --adversary`.

   Why it exists, and why leg 3 does not already cover it:
   `complete/2026/08/falsified-by-checkpoint-efficacy-review.md` found that the
   review leg on autonomous ships was in practice **the branch's own author**,
   that "a healthy pass and a rote one write the identical ledger row", and that
   the one confirmed-wrong load-bearing claim of its window lived *outside* the
   surface the stage reads — "the stage could not have caught the one escape
   that actually happened". The catches that did happen came from an independent
   model reading the same diff.

   **A self-run adversary leg is an absent leg, not a weak one**, and recording
   it as run is a false ledger row. The verdict is recorded in the calibration
   row alongside the other four.

   *Revert condition:* if the leg produces no finding across 30 runs it is
   ceremony, and this clause is removed rather than left as theatre.

   Inside a shift the worker runs no adversary pass; the close-out session or
   the human at `/prm` is the adversary: ruling S3 in "Shift speed —
   2026-11-19" below.

A failed leg downgrades the run to a human checkpoint: state written to the
issue, nothing force-shipped, never modify code to make a leg pass.

### Leg 4 under a batch launch — 2026-08-30

Leg 4 as written assumes a human is reachable: YELLOW passes only where the
reason set is the one acknowledged *at launch*, and any new reason parks the
run. Overnight nobody can acknowledge anything, so a fifteen-hour shift would
ride on that set staying frozen. **It does not stay frozen for an afternoon.**
The log shows a drift count growing 2 → 4 → 6 across a single day, re-asked at
each ship; and a *benign new* reason appearing mid-session from a run's own
sibling merge ("release validation stale: source moved since rehearsal") — which
in a batch means **wave 1 can manufacture the reason that parks waves 2 and 3**.
The 2026-07-09 review records that Heart never read GREEN: every shipped run
went out on an acked YELLOW. The base rate says this leg blocks by default.

That pressure has already produced a violation rather than a park:
`complete/2026/08/cmap-magma-default.md` shipped under a **standing** ack, which
the corrective-PR section below explicitly voids. Doctrine moving deliberately is
the alternative to doctrine bending under load.

So, **for a batch launch only**:

- At slot time the human acknowledges a **named reason set for the shift**,
  written verbatim into `batches/<date>.md` and into each member's `active.md`
  `- heart-ack:` block.
- A run parks on a new **RED**, or on a new **YELLOW reason whose repo
  intersects the run's own repos**. A new YELLOW elsewhere in the organism does
  not park it — the reason is out of the branch's blast radius, and legs 1-3 and
  5 gate the branch itself.
- A reason **generated by an earlier member of the same batch** does not park
  later members — but that classification is not the run's to make
  (2026-08-31): it is valid **only where the new YELLOW reason matches an
  `expected-effects:` line the human wrote into the batch record at
  dispatch** ("member X merges into PyAutoArray and may stale release
  validation"). A run attributing a new reason to its sibling on its own
  authority is an autonomous acknowledgement, which the hard invariants
  forbid — the party with the incentive to ship does not get to write its own
  licence. No matching line, the run parks. **A drafted line is not a
  licence — ruling R8, 2026-12-07.** `batch brief --new` may write an
  `expected-effects:` line for each named member that merges into a library,
  carrying the `[draft]` marker; leg 4 refuses any line that still carries it
  (`batch brief --leg4 <member> --record <brief>`). Only the human's removal
  of the marker makes the line a licence, so the human stays its writer.
- The grant **expires with the shift** — that is, at the `review-at:` the human
  stated at dispatch (see the 2026-08-31 amendment above). It is not standing,
  not ambient, and not carried into the next batch.

Unchanged: RED still parks at every level; YELLOW is still never acknowledged
*autonomously* — the acknowledgement is a human act performed in the slot, and
this section only defines how far it reaches.

**How a member learns the shift's grant — 2026-08-31.** Dispatch hands a member
only `/start_dev <path> --auto`; nothing in the invocation names a shift. So the
mechanism is the record: **at its leg-4 check a member session reads
`PyAutoMind/batches/<date>-<slot>.md`**, and the `heart-ack:` block there is the
shift's acknowledgement — verbatim, human-written, scoped to that shift. **A
member that finds no batch record treats itself as a solo `--auto` launch**: the
exact-set rule applies, and any new YELLOW parks it. Without this line the leg-4
relaxation above never operates and every batch returns parked questions.

*Revert condition:* one escape traceable to a YELLOW reason this section let
through restores the exact-set rule for batches.

**Which record — 2026-09-02.** A member reads **its own organ's** batch record:
`PyAutoMind/batches/<slot>.md` for a dev member, `PyAutoCortex/batches/<slot>.md`
for a science one (`batch plan --kind cortex` writes it). The two surfaces hold
separate records with separate `review-at:`s, so a member that read the other
organ's would be reading another shift's grant. The "no record → solo `--auto`"
rule above is unchanged for dev members and **inapplicable to a cortex member**:
a science member is never `--auto` — a run is submitted only on the human's
ask and the human rules on it, so there is no autonomous acknowledgement for a
grant to license. A Cortex record therefore carries no `heart-ack:` and no
`expected-effects:` at all (the Cortex's
own `batches/AGENTS.md` drops both: the Heart gates releases, not runs), and
**their absence there is never read as an unacknowledged RED** — the fields are
not missing, they do not exist on that schema.

**A report-only RED needs no acknowledgement — ruling R1, 2026-11-17
(recorded 2026-11-27, PyAutoBrain#727).** At a shift launch, a Heart RED made
only of `report only` reasons (the keep-Heart-green lane's local-checkout
class: a library checkout behind or dirty, on another branch, worktree or
manifest drift), none of which names a repo the brief touches, needs no
`heart-ack:` from the human; the brief records the reason set under
`## Heart` instead. Anything else still needs the human's `heart-ack:`: a
human-only reason (an open PR, release validation, a quarantine), a
release-scope reason, a fixable one, a reason Heart's own per-repo key puts
in another class, or any reason on a repo the brief touches.

**The human's rulings of 2026-11-27 on R1's enforcement (PyAutoBrain#727
review).**

- **(a)** `batch brief --check` mechanically refuses any unacknowledged
  Heart RED or YELLOW at a launch. It also refuses, unless `heart-ack:` is
  present, when the Heart read is grey, unreadable or missing, or its
  evidence is older than 6 h. R1's exemption passes on a fresh read only.
- **(b)** R1 applies to a YELLOW made only of report-only reasons on
  untouched repos, as well as to a RED.
- **(c)** The touched set is the brief's named tasks plus the members the
  watcher's plan takes at launch — not the whole backlog scope. Later
  backlog picks, refills and `/add` are covered because each worker
  re-checks Heart scoped to its own repos at ship (the scoped dev-ship
  gate). Per prompt, its `Repos:` entries and the known repos it names
  count; `Target:` counts only when it resolves to a known repo, so a topic
  target (`priors`, `euclid`) is ignored. Only a named or planned prompt
  that yields no known repo at all fails closed (every repo touched).

How the check applies them: the human's `heart-ack:` passes any read and
nothing is written. A STALE reason is an evidence gap; it is recorded in the
launch read, marked "not judged", and does not decide the launch. The
touched set follows ruling (c); a named task that resolves to no prompt also
makes every repo touched, so R1 cannot pass, and `Target: workspaces`
touches every workspace. A later check that no longer qualifies removes the
earlier launch read. The check writes only outside git or in a linked
worktree (the main checkout of any clone may be the shared Mind): there R1
refuses with the reason. A record already on `origin/main` is a launched
shift, so a re-check only notes that its launch read was not written. The
watcher reads no Heart (its tick's network surface excludes the feed), and a
member's own leg-4 check is the scoped dev-ship gate
(`consult_vitals_verdict --repos`), unchanged by R1. Unchanged too: a run
still parks on a new RED, and nothing is acknowledged autonomously.

**The human's ruling of 2026-12-01 on maintenance launches (PyAutoBrain#790,
option (a)).** A maintenance shift's tasks never touch the release path, so
for a brief with a `maintenance:` block `batch brief --check` leaves the
STALE reason "release validation incomplete: no rehearsal for current
source" out of leg 4. It is listed as "not judged (ruling a, 2026-12-01)".
The match is that exact reason on a fresh read. Any other reason still needs
`heart-ack:`, and a brief without a `maintenance:` block is unchanged.
*(Widened by the ruling of 2027-01-02, next.)*

**The human's ruling of 2027-01-02 on reasons about the release alone.** Asked "Should a Heart
reason that is only about the release still need your acknowledgement before a shift? I suggest
recording it without asking, since shifts release nothing", the human answered: "Yes do all
that." It was read as agreeing to the suggestion.

- At a launch, a reason in Heart's `release-scope` class (`_green.RULES`: release validation
  failed, incomplete or stale, a rehearsal to rerun, install verification, a version floor
  waiting on a release, a stale push credential check) needs no `heart-ack:`, for any brief and
  for a cloud shift. It is written into the record with the others. This widens ruling (a)
  above, which covered one such reason in a maintenance brief, and replaces "a release-scope
  reason" and "release validation" in R1's list of what needs the human.
- Every other reason is judged as before, on a fresh read only. A refused push credential and a
  reason that no rule knows still need the human. Where a release reason is excused, each stale
  reason must be about the release too, so a worse verdict never launches more easily.
- A RED or YELLOW that lists no reason of its own severity needs the human. So does one with a
  reason in a form the check cannot read.
- A cloud shift without the human's words reads Heart itself, and a typed GREEN that the read
  does not bear out is refused. Typed reasons excuse nothing.
- *Limit:* Heart's published feed lists its monitoring rows among the reasons, so read from the
  feed a Heart is hardly ever "for the release alone" and the words are still needed. It works
  where `pyauto-heart readiness` has a fresh verdict.
- No release gate, merge gate or the RED override changes. An unattended merge is still judged
  on its own leg 4.

*Revert condition:* a shift launched this way that a release-scope reason should have stopped.

## Shift speed — 2026-11-19

The human's rulings, 2026-11-19, on the orchestrator speed review
(`Science/scratch/orchestrator_speed_review_2026-11-19/review.md`; M3.7a,
PyAutoBrain#686). They bring a shift worker's ship step close to a chat
build's loop. Measured over shifts 2026-11-18-pm, -pm2 and 2026-11-19-am
(7 workers), the real work took 10 to 16 minutes per task. The full local
unit suite added 5 to 19 minutes, and 10 to 15 more when laptop load caused
false failures and a rerun. PR CI runs the same suite on Python 3.12 and
3.13, and the merge reads that verdict. The worker's adversary pass cost 60
to 130k tokens per task, while the close-out session (unattended) or the
human (`/prm`) already reads the PR a second time.

- **S1, leg 1 in a shift.** The worker runs the test modules its diff
  changes or that cover the changed code, plus the `Witness:`. PR CI is the
  full-suite verdict for the shipped repo. The dependants' full suites still
  run locally when the diff changes public API (they are not in the PR's
  CI). A red CI after the worker has ended sends the PR to `/prm`, as now.
- **S3, leg 5 in a shift.** The worker runs one independent review (leg 3)
  and no adversary pass. The adversary is the close-out session for an
  unattended merge ("Stage-2 adversary amendment — 2026-11-04") and the
  human at `/prm` for everything else.

- **S2, leg 2 before an unattended merge** (M3.7b, PyAutoBrain#688). The
  pre-merge smoke is the worker's targeted smoke. The close-out runs no full
  affected smoke. The full sweep runs in the cloud after the merge (nightly,
  M3.7d; at shift end, M3.7e). *Revert condition:* one red sweep traced to
  an unattended merge restores the close-out's full affected smoke.
- **S5, close-out timing** (M3.7b). A close-out may start at PR-open, while
  CI still runs. It runs the `Witness:`, reads the diff adversarially and
  checks the label, public names and Heart first. Then it waits in-turn for
  CI and merges only on a green `ci-verdict`. The wait has a limit: 30
  minutes from the start, and never later than 5 minutes before
  `review-at:` (`CLOSEOUT_MERGE_MARGIN_S`, room for the `/prm` run after
  green, so no close-out merges after `review-at:`). The merge is pinned to
  the witnessed head (`gh pr merge --match-head-commit`). A CI that has not
  finished by then refuses to `/prm`. Every other guard of "Unattended
  `glance` merges — 2026-11-03" applies unchanged. The merge slot is taken
  immediately before the merge, by the close-out session itself
  (`pyauto-brain merge-slot take`, the human's decision A). The watcher only
  checks that one is free before it starts the session. A close-out that
  sees red CI after it started has spent its tokens; the digest counts them
  as before.
- **S6, M3.6j ruling (a) amended** (M3.7b). The branch update and the CI
  rerun on the new head are needed only when the PR's changed files overlap
  those of a PR of this shift merged ahead of it on that library, or when
  GitHub reports the branch as conflicting. A file list that cannot be read
  counts as an overlap. Otherwise the PR merges on its own green CI. Merge
  order (rulings b, c, f) is unchanged. Two disjoint PRs that are each green
  can still break `main` together; `main` CI and the shift-end sweep find
  that after the merge. *Revert condition:* one red `main` CI traced to two
  disjoint shift PRs merged this way restores the unconditional update.

A worker caps any pytest it runs at `-n 4`. It starts the review beside the
tests and the targeted smoke (leg 2), and opens the PR as soon as they pass
(`agents/conductors/batch/worker_template.md`).

Outside a shift (an `--auto` chat) nothing changes.

- **S7, `decision-taken` at PR-open** (M3.7c, PyAutoBrain#690). The
  watcher refuses a `decision-taken` PR when it first sees it, from the
  label alone. No close-out session starts, no merge slot is taken and CI
  is not read. It reads the label once per PR per shift; a label it cannot
  read is asked again next tick, never taken as absent, and after 3 misses
  over 15 minutes the PR goes to the human's `/prm` and the digest counts it. The PR keeps its
  place as an earlier PR in the merge order (M3.6j ruling c, unchanged), so
  later unattended merges on that library wait for the human's `/prm`. The
  digest names the PRs that waited behind a `/prm`-bound PR, one line per
  library. The close-out's own label check stays as a second layer.

Watcher latency (M3.7c, the human's plan decisions of 2026-11-19):

- The watcher ticks every 60 seconds. A worker writes its `.done`, and a
  close-out or branch update its `.closeout`, then appends a line to the
  kick file (`$PYAUTO_SHIFT_KICK`, `~/.local/state/pyauto/orchestrator.kick`).
  A systemd path unit starts a tick when it changes. The kick is best
  effort. A kick that lands while a tick runs is dropped (the path unit is
  edge-triggered), and the timer picks it up within 60 seconds.
- **Early close.** A shift posts its digest on the tick that leaves nothing
  to do: no worker live, no re-dispatch owed, no close-out or branch update
  running, every PR judged, no task that could still start, and nothing
  this tick could not read (the steering comments, Mind `origin/main`). A PR waiting
  behind a `/prm`-bound PR does not hold the shift open. The digest says
  "closed early at <time>; review-at was <time>", and merges count up to the
  close. A paused shift never closes early (decision 2). A task parked on a
  question does not hold the shift open (decision 3); an answer after the
  close resumes it in a later shift. A shift that never started anything,
  or a shadow shift, stays open to `review-at:`.

- **S4, the shift-end sweep** (M3.7e, PyAutoBrain#692). A shift that
  merged at least one library or workspace PR dispatches the Workspace
  Smoke workflow once at its close: after the last merge, before the digest.
  The dispatch has no inputs, so the workflow's own SHA gate decides whether
  to sweep; it is never forced. A shift with no such merge, or a shadow
  shift, dispatches nothing. A close-out that merges after the close, in
  the late window, makes the shift's one dispatch if none was made. A
  failed dispatch is not retried: the digest says "sweep not dispatched",
  and the human runs it from chat. The sweep
  takes about 30 minutes. The digest is not held for it: it says "sweep
  running" or "not yet listed", and the next shift's ticks read the result.
  Each tick of a shift reads the workflow's latest runs on `main`. The
  digest names, per library, the SHA the latest green sweep verified.
- **Red handling** (M3.7e). When the latest completed sweep on `main` is red
  (failure or timed out), no unattended close-out starts on a
  repo in a failing workspace's install chain (Heart `config/repos.yaml`
  `smoke:`) or on that workspace's own repo. The PR is refused for `/prm`
  as `workspace sweep red: <run url>`. PRs on other repos still close out.
  A cancelled run is no verdict: the run before it on `main` counts. A
  failing workspace the watcher cannot map, or a report it cannot read,
  blocks every library, chain and workspace repo. A run list that has
  failed on every read for 30 minutes (from the first failure; any good
  read resets it, and so does a new shift, or a gap of over 2 hours since
  the previous read) holds those repos' PRs instead: a wait, not a
  refusal, as `workspace sweep unknown: run list unreadable since <time>`. No
  session starts and no slot is taken; the next good read releases them,
  and the shift does not close early meanwhile. A close-out already
  running on a blocked repo finds a `.sweep-red` marker (red or unknown)
  and refuses with its line before it merges. The red block holds in this
  shift and the next, until a later sweep on `main` is green or the
  human posts `/clear-sweep` on the shift issue. `/clear-sweep` clears the
  latest red run only; a newer red run blocks again. The red run files one
  bug draft through the one Mind writer, naming the failing scripts, the
  blocked repos and the suspect PRs (merged between the last green sweep's
  SHAs and the red one's). Reverts are draft PRs opened for the human;
  nothing is reverted unattended. Bisection is dispatched from a chat
  session (`workspace-smoke-pinned.yml` with `commit_shas`), never by the
  watcher.

## Merge authority follows Consequence — 2026-10-02

**Who merges is decided by the task's declared `Consequence:` tier**
(`PyAutoMind/REFERENCE.md` "The review-cost model"), not by its autonomy level.
Approved by the human 2026-10-02; this section is that dated doctrine edit.

| Declared `Consequence:` | Who merges | What the human reads |
|---|---|---|
| `notify` | the **shipping session**: it waits for CI inside its turn, merges on green, then runs the `/prm` close-out itself | the close-out ledger |
| `glance` | the shipping session, exactly as `notify` — **only if the `Witness:` check passed** | a **post-merge summary**; each auto-merge appends one Shadow-window row (below) |
| `judge` | the human, by `/prm` — unchanged | the PR |
| *no header* | the human, by `/prm` — unchanged | the PR |

**Declared means written in the prompt.** A tier the sizing faculty would infer
for a header-less prompt never carries merge authority — a missing header is
`judge` for this purpose, whatever `bin/pyauto-brain sizing` says.

**The evidence** (cited for the grant, as "Graduation and demotion" requires):

- ~200 recent merged PRs across 8 repos carried **0 reviews**, and most merged
  **under an hour** after opening with 1–2 commits — the human merge on this
  organism's own low-consequence work is a click, not a review.
- `PyAutoMind/autonomy_log.md`, first table: **120 `merged-unchanged` / 12
  `amended` / 2 `rejected` / 2 `reverted`**.
- The tier-`notify` Shadow window stood at **13/40, all clean**. The human
  grants `notify` early by this edit rather than waiting out the window, and
  **re-scopes the window to `glance`**.

**The authorization is given at plan time, never assumed later.**

- **Plan approval at `start_dev` is the merge authorization.** The plan must
  state the declared tier and the **merge mode** (`auto-merge on green` or
  `human /prm`); approving that plan authorizes that merge. A plan that does not
  state them authorizes no merge.
- Under **`--auto`** or a **batch**, the launch / slot approval is the
  authorization, bounded exactly as the launch is ("What a batch launch is").
- **Multi-phase epics chain**: a phase that auto-merged hands to the next phase
  without re-asking, and the chain **stops** at a `judge`-tier phase, any
  failure, Heart RED, or scope the approved plan did not name.

**The in-turn wait.** After PR-open, the shipping session waits for CI **inside
its own turn**: one background `gh pr checks <n> --watch` capped at **~60 min**
(the Bash call's own timeout). That is a process of this session, not a timer:
no `send_later`, `ScheduleWakeup`, cron, routine or `subscribe_pr_activity`
(`PyAutoMind/policy/end_at_deliverable.md` stands as written). When it returns,
CI is judged exactly as `/prm` step 2 judges it — every run, every leg — and on
green the merge and close-out run per `skills/prm/` in full. Cap reached, or a
surface with no authenticated `gh` (mobile, web): judge once, merge only if
already green, otherwise report and end; the human runs `/prm`.

**Never auto-merged, at any tier:**

- a PR carrying the **`decision-taken`** label (decide-and-flag);
- a ship under the **Heart RED development override** or the **corrective-PR
  exception** — both keep their own separate human merge command;
- **red, pending or conflicting** CI, or a non-`CLEAN` merge state;
- a **SKIPPED** test leg — skipped is not green.

The `/prm` guards apply verbatim: the **library-first** gate, the
**sibling-branch** proof (every claimed branch merged before close-out) and the
**data-worktree** question. **`gh pr merge` is a bare, unchained Bash call**
(no `&&`, no `;`, no pipe) so the permission layer sees exactly one merge; if
it is denied, stop and report — never retry it another way. On MCP the merge
is the single `merge_pull_request` call, with the same rule.

**The `glance` Shadow window.** Each auto-merged `glance` PR appends one row to
`PyAutoMind/autonomy_log.md` "Shadow window" at close-out, recorded
`merged-unchanged` at merge (`lifecycle.py close … --tier glance --actor
<class>`, "Merge actor and random audit — 2026-11-12"). The human
reads the post-merge summary and **amends the row** if they find something
substantive (`merged-after-substantive-change`), or marks it `reverted`.
`glance` is **confirmed at 20 clean rows**. **Any revert demotes that tier back
to a human `/prm`** immediately, by dated doctrine edit citing the row — and a
reverted `notify` merge demotes `notify` the same way.

**Later step, not now:** GitHub's native `--auto` merge (`gh pr merge --auto`,
`enable_pr_auto_merge`) would let the wait outlive the turn without a timer.
It is not adopted here; it needs its own doctrine edit.

*Revert condition:* any reverted auto-merge demotes its tier (above); an
auto-merge found to have bypassed one of the never-auto-merge rules retires this
section and returns every merge to `/prm`.

### `notify` merges under `--auto` and inside a shift — 2026-11-17 (ruling R3)

The human's ruling R3, 2026-11-17, from the review of shift 2026-11-16-pm. Two workers on the same `bug · safe · notify` header did opposite things: PyAutoBrain#654 stopped at decide-and-flag because the `bug` cap lowered it to `supervised`, and PyAutoBrain#655 merged in-turn. The shift then read "2 merged of merge-cap 1".

- **A work-type cap does not stop a `notify` merge.** "Per-work-type caps" sets the effective level, and the level decides the checkpoints. Who merges is decided by the table above. A `notify` task whose cap lowered it to `supervised`, launched with `--auto` and with its `Witness:` held, merges in-turn on green. If the prompt declares no `Witness:`, it goes to `/prm`. A PR that took a decision under decide-and-flag carries `decision-taken` and is never auto-merged, as before.
- **Inside a shift, every merge counts against `merge-cap:`.** Before `gh pr merge`, a worker takes a merge slot with `pyauto-brain merge-slot take <pr-url>`, as its own bare call. If no slot is left, or the shift is paused, it does not merge and leaves the PR for `/prm`. The watcher's close-outs take slots from the same count. The digest says for each merge whether the worker merged it in-turn or a close-out did.
- **The watcher agrees with the worker.** It no longer refuses a `notify` PR as "only glance merges unattended". It closes out a `notify` PR a worker left open exactly as it closes out a `glance` one: Heart not RED, a merge slot free, the `Witness:` run by the close-out session, and nothing from "Never auto-merged". `judge`, an undeclared tier and `decision-taken` still go to `/prm`.
- **These are `notify` merges, not stage-2 rows.** They do not count toward the unattended `glance` sub-window. The 2026-11-16-pm overrun was two `notify` merges made in-turn, outside "Unattended `glance` merges — 2026-11-03", so it does not trigger that sub-rule's revert condition.
- Outside a shift, nothing changes.

*Revert condition:* one in-shift merge past `merge-cap:` after this is built returns every in-shift `notify` merge to `/prm`.

### Shift `notify` workers end at PR-open — 2026-11-19

The human's ruling, 2026-11-19 (option "ii", PyAutoHeart#352), with the smoke
split of leg 2: **notify workers no longer merge in-turn; they end at PR-open
and the close-out merges after the affected smoke.** This replaces R3's
in-turn path inside a shift (its first two bullets): a shift worker never runs
`merge-slot take` or `gh pr merge`, whatever its tier. The watcher closes out
a green `notify` PR exactly as a `glance` one (R3's third bullet, unchanged),
and that close-out runs the witness before it merges (it ran the full
affected smoke too, until ruling S2 of "Shift speed — 2026-11-19"). R3's
fourth bullet stands: these are `notify` merges, not stage-2 rows. Outside a
shift (an `--auto` chat, no close-out), R3's in-turn merge is unchanged.
`merge-slot take` keeps refusing an out-of-order in-turn merge as a backstop,
and the digest still flags any in-turn merge a worker makes.

## The `glance` Shadow-window ruling — 2026-11-04

**`glance` is confirmed, narrowed.** Ruled by the human 2026-11-04 under the
pre-registered rule (`PyAutoMind/complete/2026/09/prm-shadow-row-notify-tier.md`,
"The decision rule, pre-registered"): grant if no
`merged-after-substantive-change` or `not-merged` row; grant narrowed if every
case falls in one identifiable sub-class; refuse otherwise. This section is
that dated doctrine edit.

**The evidence.** The window stood at **69 counted rows (target 20), all
`merged-unchanged`, all stage 1**, about 21 with no independent review, most
under a non-GREEN Heart. A **spot audit** of 8 rows picked across every risk
class — witness missing or partial, Heart RED override, large library changes
with no independent review, a new public helper and API — returned **8 of 8
`ok`** (audit page
`Science/scratch/shadow_window_audit_2026-11-03/audit.md`). No row was amended.

**What the grant covers.** `glance` auto-merge by the **shipping session,
in-turn** — the 2026-10-02 table, unchanged — subject to one narrowing:

- **A `Witness:` that did not PASS means a human `/prm`.** None, `n/a`,
  partial and waived all count as not PASS. Four audited rows merged on such a
  witness; the 2026-10-02 table already required a pass, and this makes the
  forms explicit.

**Not adopted:** a rule that anything touching a public API, a default or a
library return value is `judge` whatever its declared tier. It was conditional
on the audit finding tier drift; the human marked the three rows that would
have shown it (a new public helper, a new public API surface, a library
return-value change) `ok`. The declared `Consequence:` stays the authority.

**Unattended `glance` opens a stage-2 sub-window.** Merges started by the
watcher ("Shift briefs and unattended `glance`", "Unattended `glance` merges")
are counted apart from the stage-1 rows, in their own table in
`PyAutoMind/autonomy_log.md`. **Each of the first 10 needs the independent
different-model adversary leg actually run** — not "where one is available".
The sub-rule is confirmed or refused on those 10 by the same pre-registered
decision rule; until then, an unattended merge without that leg is not
licensed. *(Confirmed 2026-11-29: see "Stage-2 unattended `glance` granted —
2026-11-29".)*

**Ledger accuracy.** The window counts only merges the organism made itself. A
row whose merge was a human-typed `/prm` is re-marked and left out of the
count. Row `fixed-model-json` (PyAutoFit#1708) was checked and stays counted:
the human did not recall typing that `/prm`.

*Revert condition:* any `reverted` row demotes `glance` back to a human `/prm`
immediately, by dated doctrine edit citing the row — stage 1 or stage 2 alike.

## Public-name narrowing of `glance` — 2026-11-16

Amends "The `glance` Shadow-window ruling — 2026-11-04" above. Ruled by the
human 2026-11-16 after the seeded audit (seed 20261114, 14 rows, read
2026-11-16): 13 `merged-unchanged`, and one amended to
`merged-after-substantive-change`. That was row `latent-profile-declarations`
(PyAutoGalaxy#656), which added seven public `latent_*_from` helpers to
`autogalaxy.convert` under a name the human would not have chosen. It is a
naming judgement no CI, witness or reviewer leg caught. Under the
pre-registered rule, a single identifiable sub-class means "grant narrowed".

**The narrowing.** A change that **adds or renames a public name in a library
package** goes to a human `/prm`, whatever its declared `Consequence:`. A public
name is a module-level function, class or constant without a leading
underscore, or anything exported from a package `__init__`, in PyAutoFit,
PyAutoArray, PyAutoGalaxy, PyAutoLens or PyAutoCTI. That covers both
unattended and in-turn merges. Workspace scripts, organ code and private
names are unaffected, and so is the rest of the 2026-11-04 grant. The
public-API rule "not adopted" on 2026-11-04 is adopted now, in this narrower
form.

**Enforcement.** Enforced by `bin/public_names.py` (PyAutoBrain#641): the
shift watcher runs it before any close-out session spawns, and refuses on an
added or renamed name or a diff it cannot read, and the ship skills and `/prm`
"Tiered merge" run it as a stop. Doubt means `/prm`.

## Stage-2 adversary amendment — 2026-11-04

Amends "The `glance` Shadow-window ruling — 2026-11-04" above, the same day,
by the human, at the phase-4b plan of the autonomous-orchestrators epic. This
section is that dated doctrine edit.

**The adversary leg of an unattended `glance` merge may be the same model as
the author** — Opus 5.5 for both, on cost: the alternatives were a more
expensive model (Fable) or a weaker one (Sonnet). What makes it the leg is
**independence, not the model**: a **fresh close-out session** the watcher
starts after CI lands (at PR-open since ruling S5, 2026-11-19), which did not write the PR, shares none of the worker's
context, **runs the `Witness:` itself** and reviews the diff adversarially
before it merges or refuses (`agents/conductors/batch/closeout_template.md`).
It applies to the first 10 rows of the stage-2 sub-window exactly as the ruling
says; only "different-model" is replaced.

**Why the ruling asked for a different model, and what is given up.** Two
runs of one model share blind spots, so a subtle error the author made is more
likely to pass a same-model reader. Independence of context still catches what
the leg is mostly for — a skipped or overclaimed witness, an unread label, an
ignored Heart state. The stage-2 window is how this is checked.

*Revert condition:* any stage-2 row `reverted`, or amended to
`merged-after-substantive-change`, restores the different-model requirement for
unattended merges at once, by dated doctrine edit citing the row.

## Same-model adversary kept — 2026-11-28

Amends "Stage-2 adversary amendment — 2026-11-04" above. Ruled by the human
in chat on 2026-11-28. This section is the dated doctrine edit its revert
condition calls for, citing the row.

**The row.** Stage-2 row autolens_workspace#714 (shift 2026-11-28-pm2) was
amended by the human on 2026-11-28 to `merged-after-substantive-change`. The
PR fixed a LaTeX escape in a module docstring by doubling the backslash
(`$\chi^2$` to `$\\chi^2$`). That is correct Python. But the workspace
notebook converter copies docstring source verbatim into notebook markdown,
so the notebook shows `\\chi`. A sibling PR (#715) used `r"""` instead and
kept the notebook intact. The same-model (Opus 5.5) close-out caught the miss
only after it had merged.

**The ruling.** Under the 2026-11-04 revert condition this row restores the
different-model requirement. The human ruled otherwise, verbatim: "opus 5.5
close out same model is ok" (earlier: "Fable shouldnt review as default that
wastes tokens"). So the revert condition is waived for this row, by this
dated edit. The fresh Opus 5.5 close-out session stays the adversary leg of
an unattended `glance` merge.

**Why.** The miss was a checklist gap, not a shared-model blind spot: no leg
checked how docstring text renders in the generated notebook. A different
model with the same checklist would have had the same gap. A Fable default
costs too much for that. The gap is fixed at its cause: the close-out
checklist (`agents/conductors/batch/closeout_template.md`, step 2) now checks
how changed docstring or markdown text renders in the notebook, and the
generated `escapes` task text prefers `r"""` for docstrings and says why
(PyAutoBrain#753).

**What still stands.** The revert condition holds for any later row. A
`reverted` row still demotes `glance` at once. A further row amended to
`merged-after-substantive-change` needs a fresh human ruling; this waiver
does not cover it.

**The count.** The amended row counts as not clean under the stage-2
decision rule: 11 of the 12 rows so far are clean.

## Stage-2 unattended `glance` granted — 2026-11-29

Confirms the stage-2 sub-rule that "The `glance` Shadow-window ruling —
2026-11-04" opened. Ruled by the human in chat on 2026-11-29, at the
close-out of the autonomous-orchestrators pilot (PyAutoBrain#574, the M3
gate), verbatim: **"Grant"**. This section is that dated doctrine edit.

**The rule, pre-registered.** Judged on the first 10 stage-2 rows: grant if
no row is `merged-after-substantive-change` or `not-merged`; grant narrowed
if every such case falls in one sub-class; refuse otherwise.

**The evidence.** `PyAutoMind/autonomy_log.md` "Unattended `glance`
sub-window (stage 2)" holds 12 rows. The first 10 are all
`merged-unchanged`, none reverted:

- autofit_workspace#185 (2026-11-14-pm)
- PyAutoLens#861 (2026-11-14-pm2)
- PyAutoGalaxy#722 (2026-11-18-pm)
- PyAutoGalaxy#728 (2026-11-19-am)
- euclid_strong_lens_modeling_pipeline#144, PyAutoLens#900, PyAutoCTI#134
  (2026-11-26-pm)
- autogalaxy_workspace#288, autolens_workspace#709 (2026-11-28-pm)
- autolens_workspace#715 (2026-11-28-pm2)

Each had a fresh Opus 5.5 close-out session as its adversary leg, which
"Stage-2 adversary amendment — 2026-11-04" allows. Row 11,
autolens_workspace#716 (2026-11-28-pm2), is also `merged-unchanged`. Row 12,
autolens_workspace#714 (2026-11-28-pm2), is
`merged-after-substantive-change`. It falls outside the 10, and "Same-model
adversary kept — 2026-11-28" covers it. So the rule gives grant: 10 of 10
clean, and 11 of 12 overall.

**What it licenses.** The watcher's close-out session may merge a `glance`
PR unattended. It may do so only on a live brief that sets `merge-cap:`
above 0, and only under the guards that already stand:

- the close-out runs the `Witness:` itself and it PASSES;
- CI is GREEN at the head it merges;
- Heart is scoped green, or its reasons are acknowledged as the brief rules
  say (`heart-ack:`, `expected-effects:`; never RED);
- the public-name check is clean ("Public-name narrowing of `glance` —
  2026-11-16");
- a merge slot is free under `merge-cap:`.

Every other guard of "Unattended `glance` merges — 2026-11-03" and every
`/prm` guard still applies.

**What still stands.**

- Any `reverted` row demotes `glance` back to a human `/prm` at once, stage 1
  or stage 2 alike.
- A further row amended to `merged-after-substantive-change` needs a fresh
  human ruling.
- The seeded 1-in-5 audit continues ("Merge actor and random audit —
  2026-11-12").
- Stage-2 rows keep being logged, one per unattended merge.

**The `gate-open:` line.** The code still requires `gate-open:
PyAutoBrain#574` in a live maintenance brief's `maintenance:` block
(`agents/conductors/batch/_brief.py`, `MAINTENANCE_GATE`). It stays for now,
read as the human's word for that one shift. Retiring or renaming it is a
separate follow-up, filed on its own.

Retired 2026-11-29 (PyAutoBrain#757): the code no longer requires
`gate-open:`. A live (non-shadow) brief may name generated prompts
(`Source-key:`), scope or exclude by `sources: maintenance`, and carry a live
`maintenance:` block without it; the watcher's `/add` no longer refuses a
generated prompt. Generated drafts are dipped only by maintenance shifts
(Homeostasis, a brief with a `maintenance:` block); a dev shift runs one only
when it names it in `tasks:` or the human `/add`s it (human decision
2026-11-29, "keep them separate"). The human's word for a live shift is `--live` plus
`merge-cap:` above 0, as for a dev shift, and every merge guard (witness, CI,
Heart, public names, merge slots, tiers) holds unchanged. An old brief that
carries the line still parses, the line ignored; `batch brief --new
--maintenance --live` no longer writes it, and `--gate-open` is a no-op.

**Board deltas (Phase 14.4, PyAutoBrain#764).** A maintenance shift's
record gains a `## Board deltas` section: findings cleared or new, census
entries removed, the hygiene count change and CI minutes. `brief --new`
saves the before snapshot; `batch deltas <record>`, run after the late
window by the human or the cockpit, reads the boards again and writes the
section; `--refresh` re-reads everything. The next maintenance `brief --new`
does it for earlier shifts as a backstop; where only the CI minutes are
pending, it replaces only those and keeps the findings. CI minutes come from Heart's committed `timings/gates.jsonl`
and lag a day; until then the section says pending. The watcher's tick
never reads Heart for this.

## `judge` maintenance tasks may start — 2026-11-29

Ruled by the human on 2026-11-29, on the maintenance scope review
(PyAutoBrain#770, slice M1). Decisions 1 to 3 of that review:

1. A `judge` maintenance task runs in a maintenance shift and stops at an
   open PR for `/prm`, as a `judge` task in a dev shift already does.
2. Caps are per tier: `glance 5`, `judge 3`. Inside a tier, findings are
   taken round-robin by source. The review budget stays 45 minutes.
3. A live maintenance shift uses `merge-cap: 5`. The human still sets it at
   launch.

`Unattended:` means "the work fits one run" again, for generated prompts as
for any other. `Consequence:` alone decides who merges. The merge gates do
not change: `judge` never merges unattended.

The exception is work that needs RAL or a human. A finding whose reason or
evidence names an OOM, SIGKILL or kill, a release cap or mode, a run of
1800 s or more, or an hours-long run is filed `Unattended: never`. The brief
lists it under "Needs RAL or a human". A timeout at the 300 s smoke cap is
not such a finding: a laptop can run it.

Speed evidence comes from CI: the PR head's run time against Heart's
baseline. Laptop wall-clock is advisory only. The worker writes a
`Before → after:` line in the PR body. The digest's "For /prm" block lists
each `judge` maintenance PR with its key, the before figure from the
finding and the after figure from that line. It reads the PR body with one
read-only `gh pr view` per PR, the same access the close-out already uses.

`batch maintain --regrade` re-grades the generated `judge` drafts filed
`never` before this ruling. It is a dry run unless `--write` is given, and
`--write` runs only in a linked Mind worktree or a directory that is not a
git checkout, never the shared canonical Mind. It rewrites only the
`Unattended:` line.

## Adversary model default — 2026-11-22

Amends leg 5 of "The autonomous-ship gate" and extends the "Stage-2 adversary
amendment — 2026-11-04" above from the unattended close-out to every
adversary and independent-review pass the orchestrator starts. Ruled by the
human 2026-11-22, in the review of shifts 2026-11-19-pm, -pm2 and
2026-11-20-am: "I dont think I want fable used by orchestrator as default as
fable eats more usage. Opus review default is fine". This section is that
dated doctrine edit.

**The default reader is Opus.** The independent review (leg 3) and the
adversary (leg 5) of shift work run on **Opus, in a fresh session or
sub-agent that did not write the branch** and shares none of the author's
context. That covers the worker's own review, the close-out session, and the
adversary pass a cockpit or review chat runs before the human's `/prm`. A
chat whose own model is Fable still starts the pass as an Opus sub-agent; it
does not read the diff adversarially itself.

**Explicit Codex support.** A human-approved shift with both
`worker-backend: codex` and `support-backend: codex` uses fresh Codex
sessions for the independent review and close-out. Each uses the brief's
model and effort. The evidence, independence and merge gates still apply.
Omitting the support selection preserves the Opus default.

**Fable only when asked.** A more expensive model reads a branch as the
adversary only when the human asks for it, for that pass. Nothing in a brief,
a skill or a record makes it the default.

**What keeps it the leg.** Independence of session, as in the 2026-11-04
amendment: the reader did not write the PR, runs the `Witness:` itself and
tries to falsify the claims. **A self-run adversary leg is still an absent
leg**: the author's own session re-reading its diff is not this pass,
whatever model it is on. Read it so: an adversary row whose
`model` equals its `author_model` passes only with `independent_session:
true`.

**What is given up** is what the 2026-11-04 amendment names: two runs of one
model share blind spots. Its revert condition stands for unattended merges and
is not widened here.

*Revert condition:* a defect that reaches `main` through a PR whose only
adversary was a same-model session, and that the human judges a different
model would have caught, reopens this default by dated doctrine edit citing
the PR.

## Merge actor and random audit — 2026-11-12

Amends "The `glance` Shadow-window ruling — 2026-11-04" above: it puts that
ruling's "Ledger accuracy" rule into code and replaces hand-picked audits.
Decided by the human 2026-11-12 in the programme session (task M1.4,
PyAutoBrain#606, finding FLOW-2 of the 2026-11-10 ecosystem review): "All three
as recommended". This section is that dated doctrine edit. The ruling itself,
its narrowing and the stage-2 adversary rules are unchanged.

The three decisions, verbatim:

1. **Merge-actor column**, tool-written, classes `human-/prm` |
   `in-turn-human-commanded` | `in-turn-autonomous` | `unattended-watcher` |
   `unknown`; the count **leaves out** `human-/prm` and
   `in-turn-human-commanded`.
2. **Audits** of the glance window are a **seeded 1-in-5 random sample**,
   audited within a week, instead of hand-picked rows.
3. A **`read-by-human` date column** is recorded but does **not** gate the
   count yet (gating is a judge question after the recount).

The stage-1 recount is printed only; if it changes what the 11-04 glance
ruling rests on, that is a separate judge question for the human.

**How it runs.** Both tables in `PyAutoMind/autonomy_log.md` (stage 1 and the
stage-2 sub-window) end in `merge actor` and `read by human`. The class comes
from the writer's explicit flag — `lifecycle.py close … --actor <class>` or
`shadow-row --actor <class>` at `/prm` close-out, and `unattended-watcher` from
the shift watcher — because how a merge started is known only to the session
that started it. The flag is **required** whenever a row is written — a
missing one refuses, so a forgotten flag can never land as a counted
`unknown`: a human-typed `/prm` → `human-/prm`; an in-turn merge on the
human's explicit merge command → `in-turn-human-commanded`; an in-turn tiered
merge with no human command → `in-turn-autonomous`; `unknown` only when passed
explicitly. `gh pr view --json mergedBy,mergedAt` adds the evidence,
`<class> (mergedBy <login>)`, never the class. Rows written before this edit
stop at `stage` and read as `unknown`, which still counts; they are not
rewritten. `lifecycle.py shadow-recount` prints the window by actor and the
historical rows classified from their completion records by a printed keyword
rule; `lifecycle.py audit-sample --seed <n>` draws the audit sample.

**The recount, as printed on 2026-11-12** (completion records, not re-marked):
of the 69 rows the 2026-11-04 ruling rested on, 31 human `/prm`, 10 automatic
or in-turn, 28 not stated. The three rows of 2026-11-12 —
`shift-watcher-state-gaps`, `prompt-sync-explicit-paths`,
`prompt-sync-detached-push`, merged in-turn on the human's explicit merge
command under a Heart RED override — are recorded `in-turn-human-commanded`
and left out of the count.

*Revert condition:* an audit that finds a tool-written merge actor wrong on any
row suspends the actor rule — the count goes back to every in-window row, with
"Ledger accuracy" applied by hand — until the writer is fixed, by dated
doctrine edit citing the row. A `reverted` row still demotes `glance` as the
ruling says.

## M2 rulings — 2026-11-12

Ruled by the human 2026-11-12 at the M1→M2 gate of the autonomous-orchestrators
programme, one ruling per M2 decision sheet; this section is the dated doctrine
record of all six. Each quotes, verbatim, the recommendation the human adopted
from the sheets' index, then names the build issue or the human act it awaits,
and the condition that reverts it. It records the rulings; the doctrine text
each one changes elsewhere in this file is edited by its own build, not here.

**M2.1 Heart branch scope.** *"Yes: enforce library CI for touched repos and
their dependants; show the rest. Feed: 6 h maximum age plus event triggers,
built first. Rule that an over-age feed re-checks or parks, never passes."* A
STALE feed never passes a development ship: over the maximum age the door
re-reads the touched repos' `main` CI at ship time, and an unattended run that
cannot parks. The override row stays, with its reason machine-readable.
Build: PyAutoHeart#340. *Revert condition:* any ship passed by the branch scope
that breaks `main` of a touched repo or a dependant, where the organism-wide RED
would have stopped it — return to the full verdict by dated doctrine edit.

**M2.2 Server-side merge gate.** *"Yes, staged: libraries and tested organs
first, workspaces after a week, Mind after M4.3. Require status checks, not
reviews. `--auto` for notify and glance only. A separate worker identity at
M4."* `judge` stays a human merge; the ban under the corrective-RED path stays.
Awaits a human act: the rulesets are applied by the human with their admin
credential. *Revert condition:* a ruleset that blocks a release, or leaves PRs
pending with no failing check more than twice in a week — set that repo's
ruleset to `disabled` and fix the check list; an auto-merge found to have
passed a never-auto-merge rule withdraws `--auto` by doctrine edit.

**M2.3 Lane fails closed; queue.md is the ranked list.** *"Fail closed in
unattended and cloud sessions only. Keep `queue.md` as a short ranked list,
validated; an empty list stops a shift; sort priority before review-minutes."*
As built: every plan `pyauto-brain batch plan` composes, and every watcher
tick, is unattended, and excludes a backlog draft with no valid `Lane:`, saying
so in the plan and the digest; `batch plan --attended` (a human picking for
their own session) reads an absent Lane as `any`. A brief's named tasks are the
human's own pick and are not gated. Intake refuses to file a new draft whose
lane is neither declared (a `Lane:` header, or the filer's `--lane`) nor
inferred from a resource signal, and says how to declare one. `lifecycle.py check`
fails on a `queue.md` prompt ref that resolves to no draft or active prompt
(`lifecycle.py close` retires a completed task's entry to the footer); an
empty or absent `queue.md` stops an unattended shift's backlog dip (named tasks
still run); below the queue the planner sorts priority, then review-minutes.
Build: PyAutoBrain#614. *Revert condition:* if fail-closed excludes more than a
handful of valid drafts in a week for a missing header, re-run
`bin/lane_backfill.py`; if that does not fix it, return to `any` for attended
filing. If `queue.md` goes two weeks without an edit, replace it with a
per-draft rank header set in a weekly review.

**M2.4 Release builds the rehearsed SHAs.** *"Yes: release the rehearsed
commits even if `main` moved; move the Colab bump off `main`."* The release log
prints the rehearsed commit, the released commit and `identical`. Build:
PyAutoHands#337. *Revert condition:* a release whose tag does not match the
rehearsed commit, or a Colab notebook that installs the wrong version because
the bump is off `main` — return to `ref: main` plus the freeze flag until fixed.

**M2.5 Always-apply rules.** *"Split the safety rules into a short file
imported by the home `CLAUDE.md`; set a size budget for the memory index
(21.8 KB today)."*
Awaits a human act: these are the human's home-folder files — a session may
draft the edits, the human applies them. *Revert condition:* if a new session's
loaded-file list does not show the rules file, or sessions lose the routing
they need, restore the previous files and fall back to importing the whole
workspace guidance file from the home `CLAUDE.md`.

**Quarantine (side ruling).** *"Yes: one retry; quarantine needs a bug task,
expires in 7 days, at most 3, shows YELLOW."* The nightly may retry a failing
script once. A script may be quarantined only with a filed bug task, for at
most 7 days, at most 3 entries at once, never a unit test or an install check;
while any entry is live the release shows Heart YELLOW and the digest lists
them. Build: to build. *Revert condition:* a release that ships with a
quarantined script hiding a real user-facing break — quarantine returns to
human-only.

## Shift briefs and unattended `glance` — 2026-11-03

Approved by the human 2026-11-03 as the rulings of the autonomous-orchestrators
epic (`PyAutoMind/draft/feature/pyautobrain/autonomous_orchestrators_epic.md`,
"Human decisions"). This section is that dated doctrine edit. It widens two
earlier sections — "What a batch launch is" and "Merge authority follows
Consequence" — and narrows nothing else. The record format is
`PyAutoMind/batches/AGENTS.md` "Shift brief"; the one process allowed to keep
time is `PyAutoMind/policy/shift_watcher.md`.

### Shift brief = launch — 2026-11-03

A human-written **shift brief** — a `brief:` block with `review-at:` in
`PyAutoMind/batches/<slot>.md` — **is the launch act** "What a batch launch is"
requires. The human performs the dispatch by writing it. The grant covers the
brief's named tasks, then its backlog-dip policy (`none` | `fill-idle` |
`scoped:` plus `exclude:`), and nothing else, until `review-at:`. Inside that
grant only, it replaces "never dispatch on a schedule": the deterministic
watcher may start sessions for work the brief covers. A watcher tick with **no
open brief dispatches nothing**, and a brief whose `review-at:` has passed is
not open.

**Human ruling 2026-11-16 (backlog reach, PyAutoBrain#637):** a `backlog:
scoped` dip takes `queue.md` first, then only `Difficulty: small` single-repo
backlog tasks; anything bigger must be queued by the human. Narrowed
2026-11-19 (human, PyAutoBrain#696): queuing an epic ledger queues its
members, at the ledger's rank; phase order and every other gate still apply.

**Human rulings R5 and R2 — 2026-11-17 (M3.6b, PyAutoBrain#667).** R5
(option a): the one-slice-per-epic limit and phase order bind only tasks with
a `Phase:` number; a side task of the epic shares the shift and orders itself
by `Blocked-by:`. Every named task that will not start is listed with its
reason at `batch brief --check` and in the digest. R2: the planner never
dispatches a task whose repo another active task claims, named or backlog; a
`coordination:` / `conflict-override:` line frees a repo only for the task it
names. Also approved: a shift dips only witnessed drafts (counted in the
digest); `brief --new` with no goal epic or tag writes `backlog: scoped` with
`tiers: notify, glance`; and `brief --check` applies the organ rule to named
tasks — refused when the prompt names the shift's own code (`_brief.SELF_PATHS`),
passed with a line when it names only other paths, a warning when it names none.

**Shift throughput — 2026-11-17 (M3.6c, PyAutoBrain#669), approved by the
human.** The first tick of a shift closes out the newest earlier slot's late
`glance`/`notify` PRs (never closed out, or refused only by the close-out
cutoff) under the new shift's grant; a PR refused for its tier, CI or `/drop`
stays the human's. A task an answer released is admitted whatever the brief's
backlog scope, and a task parked this shift restarts this shift when answered
with more than 30 minutes left. `first: glance` in a brief starts ready
`glance` work before named `judge` tasks (spawn order; the plan's selection is
unchanged), and a released or answered task counts as the human's pick. With no `max-sessions:` and a
`token-budget:`, the session cap is `max(2 × max-workers, ceil(token-budget /
150k))`; an explicit value wins.

**Launch preflight — 2026-11-17 (M3.6a, PyAutoBrain#659), approved by the
human.** A live brief (not `shadow: yes`) names its shift **`issue:`**: `batch
brief --new --out` creates it on PyAutoMind and writes it, and `batch brief
--check` refuses a live brief without it, and refuses the launch while the CLI
login has expired or expires before `review-at:`. **Only a pushed brief
opens:** the watcher finds the brief itself on Mind `origin/main`, read
locally and never fetched for this, taking the one whose `dispatched:` has
passed and whose `review-at:` has not. Two open briefs grant nothing: the
watcher idles and says so. `PYAUTO_SHIFT_BRIEF` (or `--brief`) is only an
override, honoured inside that brief's own window. **The watcher's part in a
shift ends at `review-at:` + 45 min:** once the digest is posted and that late
window has closed, it stops ticking the slot and renews no lease. A shift
with nothing left to do posts its digest early (M3.7c, "Shift speed —
2026-11-19"); from then on it is treated as after `review-at:`: no spawn, no
close-out, no second digest, and the late sweep only while something is owed.

*Revert condition:* one dispatch found outside a brief's scope returns batching
to per-task `--auto` until the cause is found.

**Amendment — 2026-12-08 (A1, physiology-life phase 5, PyAutoBrain#833), ruled
by the human.** The brief's grant also covers starting attention sessions of
Autonomic (master orchestrator) ("Autonomic (master orchestrator) and its
interventions — 2026-12-07"), and only:

- on a fired `worker-blocked`, `mind-checkout`, `early-close-held`,
  `idle-with-room`, `ledger-stuck` or `refusal-repeats` reflex; never on
  `watcher-silent` or `token-burn`;
- at most `attention-cap:` sessions per shift (default 3);
- from an `attention-tokens:` sub-budget (default 10% of `token-budget:`),
  carved out of the brief's total and never added to it;
- each session capped at 20 minutes and 150k tokens, which the watcher
  enforces by stopping the session.

The steering commands a session may issue are `pause`, `resume`, `drop`,
`cap`, `kill`, `stop` and `clear-sweep`; never `add`. `attention: off` in the
brief keeps the shift report-only: reflexes and the digest, no session. A
brief without an `attention:` line is `on`. Phase 5a records this rule and the
code that bounds it (`agents/physiology/_attention.py` and the brief keys
`brief --check` validates); nothing acts until phase 5b wires the watcher.
The revert condition above stands.

*Implementation note — 2026-12-08 (phase 5b, PyAutoBrain#835), narrowing
only.* Phase 5b wires the watcher to the amendment above and adds no grant.
Its code is narrower than the amendment: no session starts with fewer than
50,000 tokens of the sub-budget left, with less than the session's time cap
plus one tick interval before `review-at:`, or while the CLI login has
expired; each session runs with permission deny rules for `gh`, `git push`,
`git fetch`, `git pull`, `git -C`, `git remote`, `curl`, `wget`, `ssh`,
`scp`, the shift ledger script and web tools, and without the shift's
ledger directory, SSH agent or GitHub token in its environment; a session
may only lower a `/cap` and only `/resume` a pause it made; the
`release-stale-lease` repair releases a lease only once its session has
ended or been stopped, and records the task `released`, never done;
`drop-branchless-claim` drops only the exact row it checked; any running
session holds an early close until it ends (and is stopped), and the
`early-close-held` reflex earns one session per shift; a session's tokens
count in the shift's `token-budget:` total; and every session still running
when the shift ends, closes early or meets `STOP` is stopped and gets its
intervention row. One reflex reads more: idle-with-room also counts a named
task held by another task's branchless claim (human ruling 2026-12-08).

### Unattended `glance` merges — 2026-11-03

This extends the 2026-10-02 table. For a declared `glance` task under an open
brief, **the in-turn wait may be replaced by a watcher-started close-out**,
only when every one of these holds. Since ruling S5 ("Shift speed —
2026-11-19") the close-out starts at PR-open and merges only on green CI:

1. an **independent session** ran the `Witness:` — not the author; a different
   model where one is available, as leg 5 already requires of the adversary;
2. Heart is **not RED**, and any YELLOW reason not in the brief's `heart-ack:`
   matches one of its `expected-effects:` lines (leg 4 under a batch launch,
   applied per shift);
3. the brief's **`merge-cap:`** is not yet reached this shift;
4. the `glance` **Shadow window row is appended** at close-out, as today;
5. the task is `glance` — **never `judge`**, never a `decision-taken` PR, never
   a release, and never anything the "Never auto-merged" list above excludes.

Every `/prm` guard applies to that close-out verbatim. These merges count in
their own **stage-2 sub-window**, and each of the first 10 needs the adversary
leg actually run ("The `glance` Shadow-window ruling — 2026-11-04"). The
leg may be same-model when it is a fresh independent close-out session ("Stage-2
adversary amendment — 2026-11-04"). The sub-rule was granted on those 10 on
2026-11-29 ("Stage-2 unattended `glance` granted — 2026-11-29").

*Revert condition:* a `reverted` row demotes the tier exactly as the 2026-10-02
section says; one merge past a brief's cap retires this sub-rule.

**Close-out budget — 2026-11-14 (PyAutoBrain#632), the human's ruling.** A
close-out may take the shift past its `token-budget:`, but its tokens count
against that budget and the digest shows them, and no new close-out starts
once the shift's spend reaches 1.5× the budget.

**Merge order and the branch update — 2026-11-19 (M3.6j, PyAutoBrain#683),
the human's rulings ("approved, all six yes").** A shift holds a library repo
for *starting* only while a worker on it is live; it holds it for *merging*
while an earlier PR of the shift on it is open. Six rulings:

- **(a)** an unattended branch-update session may push a merge from `main` to a
  shift PR's branch (`gh pr update-branch`, never a rebase or force-push), then
  must end; a later close-out merges only on CI green at the new head. The
  watcher itself still pushes nothing. Since ruling S6 (2026-11-19, M3.7b)
  this applies only when the PR's changed files overlap a PR merged ahead of
  it, or GitHub reports a conflict. Extended 2026-12-06 (shift-reliability
  3a, PyAutoBrain#807, launched by the human under `--auto`; review at
  `/prm`): on a workspace with the navigator workflow the session may also
  push one regeneration of the generated navigator files
  (`llms-full.txt`, `workspace_index.json`) through
  `pyauto-brain navigator-regen pr-update`, and, when GitHub's update
  conflicts only on those two files, that tool's local merge of `main` with
  them regenerated. Never a force-push, never another path: any other
  conflict still goes to the human. A workspace PR is updated for the
  shift's sibling PRs on the same workspace repo, without waiting in PR
  order. The close-out still merges only on CI green at the head the
  session reports, the regenerated one;
- **(b)** the watcher may `gh pr view` the PRs a waiting PR waits behind every
  tick, carried ones included;
- **(c)** an earlier PR blocks until GitHub says MERGED or CLOSED, whatever its
  state in the shift (dropped, red, refused, abandoned);
- **(d)** a park on a question keeps holding its library's start. Since the
  human's amendment of 2026-11-24 ("Release after 15 min", in chat,
  PyAutoBrain#720) it holds for 15 minutes from the park, then releases the
  library. This covers a lease park (blocked on a person) and a worker that
  ended with an open question in its outcome. Inside the 15 minutes a task
  waiting on that library can still start, so the shift does not close early.
  An answer inside them restarts the task as before. A later answer restarts
  it only when its library is free: it waits like any task, and two workers
  never share a library. A park with no known time keeps holding.
  Amended again by the human on 2026-11-27 ("Stop, then release", review of
  PyAutoBrain#720): inside the 15 minutes a task waiting on that library is
  counted startable, and it starts when they end. A lease park's session is
  still alive, so when its 15 minutes end the watcher first stops that
  session (the `/kill` stop) and releases the library only once the session
  is seen to have ended. The stopped task becomes a park on its newest inbox
  question, and an answer restarts it with the answer once its library is
  free. A stop that fails, or a lease park with no question in the inbox,
  keeps holding; a stopped session not seen to end within 10 minutes keeps
  holding too, and the watcher tells the human once. Each park of a task is
  stopped at its own grace's end. An answered park waiting to restart keeps
  its library until it starts;
- **(e)** a worker may proceed past a `worktree_check_conflict` hit that names
  only a listed sibling PR's slug;
- **(f)** library repos only, and only PRs this shift knows (its outcomes and a
  carried PR's `behind`).

A waiting PR is never refused for waiting and takes no merge slot; a conflict
on update, red CI on the new head or a third update refuses it for `/prm`.
Every guard of this section still applies to the merge close-out.

### One Mind writer per shift — 2026-11-03

During a shift, **only the orchestrator commits to PyAutoMind**, from its own
temporary worktree (cherry-pick onto `origin/main`, never the canonical
checkout). Workers never touch Mind: they write their ledger lines — the
`active.md` claim, the close-out — as files in the lease directory, and the
orchestrator commits them. The reason is three losses on the shared checkout:
an unconditional `reset --hard` that wiped another session's edit
(2026-09-30), `pull --rebase --autostash` committing conflict markers into
`state.json` (2026-10-07), and `prompt_sync_push` sweeping another session's
dirty files into its own commit.

*Revert condition:* one lost Mind edit traced to a worker commit during a shift
returns that orchestrator to human-dispatched batches until the path is closed.

### Goal decomposition files drafts only — 2026-11-03

When the orchestrator breaks a brief's goal into tasks, each task is **filed as
a draft** with a proposed `Witness:`, `Consequence:` and `Lane:`, and approved
in bulk at check-in. Only already-formalised prompts run; a draft it filed this
shift never runs this shift.

*Revert condition:* never loosened before the `glance` Shadow window is
confirmed and the pilot's overrule rate says so — loosening is its own dated
edit.

**Kept after the pilot — 2026-11-29 (PyAutoBrain#574).** The human ruled
"Keep drafts-only". The pilot ran only named or backlog tasks and never
broke a goal into tasks, so there is no evidence to loosen it on.

### The push-notification test — 2026-11-03

A push to the human's phone is sent only when **waiting until `review-at:`
would cause harm or waste the shift**. Four classes qualify:

- data loss, or a destructive action at risk;
- a breach of the RAL rules, or runaway usage;
- the whole shift blocked on one human decision;
- a credential or security problem.

Everything else goes in the digest. The budget is **about one push per shift**,
and a second push in one shift is itself a digest finding.

*Revert condition:* two pushes in one shift that the human judged unnecessary
retire push for that orchestrator.

## The watcher's network surface — 2026-11-03

Approved by the human 2026-11-03 with the phase-3a plan of the
autonomous-orchestrators epic. The hard invariant below says any further
network surface in the Brain is a new decision; this is that decision for the
shift watcher (`bin/orchestrator_watch.py`, `agents/conductors/batch/_orchestrator.py`;
the exemption it runs under is `PyAutoMind/policy/shift_watcher.md`).

- **What it may reach, and nothing else:** read-only `gh pr checks` for PRs its
  own leases name, and for the PRs named in another task's `active.md` claim
  that holds a repo of one of the brief's named tasks (to tell a claim waiting
  only on the human's `/prm` from a final one; human-approved 2026-12-01,
  PyAutoBrain#790); read-only `claude agents --json` for the workers it started;
  and **one comment per shift** on the brief's `issue:` (the digest, phase 3d);
  and, inside "One Mind writer per shift", the writer's own `git fetch` of
  PyAutoMind `main` — at each commit, and once per shift before its first plan
  (2026-11-14, PyAutoBrain#632); and again, at most every 10 minutes, only
  while a task of the shift is parked on a question and more than 30 minutes
  remain before `review-at:`, so an answer given from the phone can restart it
  in-shift (human-approved 2026-11-17, M3.6c, PyAutoBrain#669), or while a
  named task waits on the human's `/prm` of such a claim's green PR, so the
  claim's release can start it in-shift (same cadence and cut-off;
  human-approved 2026-12-01, PyAutoBrain#790); and, only while a RAL packet
  of the shift is submitted, one read-only `sacct` over the RAL ssh host at
  most every 15 minutes, filtered to those packets' job ids ("RAL packets,
  `/go` and the shared allowance — 2026-12-20").
  It starts worker sessions (`claude --bg`, phase 3b) — that is dispatch, ruled
  by "Shift briefs and unattended `glance`", not a network read. Workers and
  close-outs start as Opus at medium effort (`WORKER_MODEL`/`WORKER_EFFORT`,
  PyAutoBrain#672).
- **Opt-in and laptop-only.** It runs only from a systemd user timer the human
  installs, only while a brief is open, and never while `STOP` exists. While
  no brief is open its one act is the idle fetch of the 2026-12-09 amendment
  below. No conductor, faculty or skill calls it; no session arms it.
- **Never:** a merge, a push, a label, a PR, a review, a second comment in the
  same shift, or any write to a repository. Merges stay with the `/prm`
  close-out the section above grants.

*Revert condition:* one network call outside the three named above — or a
second issue comment in one shift — retires the watcher to fake mode until the
cause is found and this section is re-approved.

**Amendment — 2026-11-12 (PyAutoBrain#610, #611).** The human ruled the
channel for a blocked worker on 2026-11-12: a GitHub @mention in a comment on
the shift's digest issue (GitHub mobile pushes it; no new credentials). The
watcher's comments on the brief's `issue:` are now, and only:

- **the digest**, once per shift;
- **one mention per worker per state that needs the human** — a worker
  `blocked` on a person past the stall grace (parked), or one that parked on
  its issue with a question — @-mentioning the login set by
  `PYAUTO_SHIFT_MENTION` or `config/policy.yaml` `shift_watcher:
  mention_login:` (never written in code). Each counts as a push under "The
  push-notification test" and in the digest's `pushes` counter; a crash, a
  refusal, an obsolete premise or a finished worker waits for the digest;
- **one correction comment per shift**, when a worker arrives after
  `review-at:` and the record and pilot row are amended.

Each comment's marker is created exclusively **before** its post, so a crash
leaves no comment rather than two. A post `gh` says failed is retried on a
later tick, at most three tries in all; one that timed out may have landed and
is never retried. The watcher also reads `gh pr view --json
state,mergedAt,mergedBy` for the PRs its own workers named — the close-out's
merge truth (#603) and, once at `review-at:`, the digest's `merges` (#610).
Since 2026-11-19 (M3.6j, PyAutoBrain#683, ruling b) it also reads that state
every tick for each earlier PR a waiting PR of the shift waits behind, carried
ones included. The branch-update session it starts pushes a merge from `main`
(ruling a); the watcher itself still makes no write to a repository.
It also makes one read-only `gh api user` per shift, under the posting token,
to warn when it equals the mention login (#611) — as the App, one `GET /app`
with its JWT instead, naming it `<slug>[bot]` (#630).
The revert condition now reads: one network call outside these, or a comment
beyond these (a second digest, a second mention for the same worker and
state, a second correction), retires the watcher to fake mode. **Posting identity, ruled
by the human 2026-11-12 (PyAutoLabs/PyAutoBrain#611):** the watcher's GitHub
writes use the watcher's App installation token (PyAutoBrain#630), minted by
one `POST /app/installations/<id>/access_tokens` call on each tick that makes
a watcher GitHub call and held in memory for that tick only. Without the App,
a separate account's static token, `PYAUTO_SHIFT_GH_TOKEN` (fine-grained,
PyAutoMind issues:write only), is the fallback. With neither set, the writes
post as the human's account and the digest warns that the mention will not
notify.

**Amendment — 2026-11-13 (PyAutoBrain#622), authorized by the human.** The
human approved the live shift view as drafted on 2026-11-13: a running shift
they can watch and steer from its digest issue. The watcher's network surface
gains, and only:

- **one status comment per shift** on the brief's `issue:`, created once and
  from then on only **edited** in place: at most one edit a tick, when the
  shift's state changes or every 10 minutes, and one last edit at
  `review-at:` marking it closed. It shows the picks and workers with their
  state, tokens against the budget, blocks and parks, refusals, time to
  `review-at:` and every command with its acknowledgement. It never
  @-mentions anyone, so an edit notifies nobody. Its marker is claimed
  exclusively before the create, as above. A create `gh` said failed is made
  again next tick. A create that timed out, or a claim whose tick died, is
  never made again: the comments read adopts it by its hidden tag if it
  landed, and only one written by the posting identity (`gh api user`, once
  per shift) — that read runs for adoption even when no login is set. A
  failed edit is retried next tick, and the tick carries on;
- **one read a tick of that issue's comments** (`gh api
  repos/<owner>/<repo>/issues/<n>/comments`, one page, under the posting
  token), for the steering commands;
- **the command set**, enacted from that read: `/pause` (spawns,
  re-dispatches and new close-outs are held until `/resume`; reaps and
  mentions continue), `/resume`, `/drop <task>` (a task of this shift only,
  else "no such task in this shift"; a pick not yet spawned is never picked;
  a running worker is not killed by the watcher: it is shown "dropped, still
  running", never re-dispatched and its PR never merged unattended, and
  stopping it stays the human's act, by hand; a close-out already running is
  told to refuse by a `<task>.dropped` marker it checks just before merging,
  and a merge that lands anyway is recorded as merged outside the close-out,
  never counted and with no stage-2 row) and `/stop` (writes the `STOP`
  kill-switch file, with exactly its effect: that tick commits nothing to
  Mind, and its one status edit is the acknowledgement). `/go <packet>`
  (added 2026-12-20) releases one parked RAL packet: the tick records it and
  starts its submit session (see "RAL packets, `/go` and the shared
  allowance — 2026-12-20"). A command
  counts only when it is the first line of a comment by the login in
  `PYAUTO_SHIFT_MENTION` or `config/policy.yaml` `shift_watcher:
  mention_login:`, made after the brief's `dispatched:`. The status comment
  is skipped by its tag and its id, so the watcher never reads its own text
  as a command. Each comment is enacted once, by id, and acknowledged once, as
  a line of the status comment, with no extra comment or reaction.

The dashboard shows the same status as a `- live:` line in the brief record,
written through the one Mind writer when the shift's state changes. That adds
no network act beyond the Mind push the writer already makes. The revert
condition now also covers a second status comment in one shift, more than
one comments read or one status write in a tick, and a command enacted from
any other login or enacted twice: any of these retires the watcher to fake
mode.

**Amendment — 2026-11-16 (PyAutoBrain#641), approved by the human.** For the
"Public-name narrowing of `glance` — 2026-11-16", the watcher may also make
read-only `gh api` GET calls (the PR itself for its base and head shas,
`compare` to find the merge base, the PR's file list, the before/after file
contents, and one `contents/<package>` read at head to confirm the package
directory exists) on the **library** PRs its own
workers named, once per close-out and before any close-out session spawns.
These calls make no writes, and a call that fails gives "cannot tell", which
refuses the merge. A PR in any other repo makes no call at all. The revert
condition covers these the same way: any other call, or a repeat for the same
close-out, retires the watcher to fake mode.

**Amendment — 2026-11-16 (M3.4/M3.5; PyAutoBrain#644, #645), approved by the human.**
The shift cockpit's engine (DESIGN `m3_4_m3_5_design`, rulings H4b, H5a, H6a,
H8a/a, H10a). The watcher's surface gains, and only:

1. **the per-shift `events.jsonl`** in its slot directory, appended inside the
   tick lock from what the tick already did — local, no network, no LLM. `batch
   watch --stream` reads it; it goes to neither Mind nor GitHub;
2. **`/add`** (one Mind `git fetch` per `/add` command, on top of the
   once-per-shift fetch), **`/cap`**, and **`/kill`** (a local `claude stop` of a
   worker the watcher started; not network). `/cap` lowers a cap, or raises it
   back, never above the brief's own value. `/add` is refused within 30 minutes
   of `review-at:`; it overrides the brief's `exclude:` and an earlier shift's
   parked hold, never the organ rule. A worker stopped by `/kill` is
   re-dispatched once, unless the human dropped the task first;
3. **needs-you event comments**, at most 5 + 1 per shift: one short comment on
   the brief's `issue:` per event that needs the human (an ignored or refused
   command, commands unread three ticks running, the watcher unable to post or
   to write Mind, a dropped task's PR merged anyway), with no `@`, each claimed
   by its marker before the post and counted in the digest apart from the
   per-worker pushes; after the fifth, one last comment saying the rest are in
   the status comment.

It makes no new CI read: `ci` lines come only from the `gh pr checks` the
close-outs already make (H10a). The 2026-11-13 `/drop` rule "a running worker is
not killed by the watcher" now reads "… unless the human commands `/kill`".
The revert condition now also covers a second Mind fetch for one `/add`
command, a `claude stop` of any session but a running worker of this shift the
human named in `/kill`, a needs-you comment beyond 5 + 1 in a shift or one with
an `@`, and any network call from writing or reading `events.jsonl`: any of
these retires the watcher to fake mode.

The questions inbox (M3.5, PyAutoBrain#645) changes the watcher's surface by:

4. **Questions no longer @-mention the human.** A worker that parks with a
   question, or is blocked on a person past the stall grace, gets no mention
   comment. Its question lands in PyAutoMind `questions.md` through the one
   Mind writer (a `question-add` op, no new network act), and the human's one
   notice is a line in the digest at `review-at:` (Decision H7 a: "N
   questions added to your inbox", with the dashboard link). The watcher's
   comment count goes down; the status comment shows the count as an edit,
   which notifies nobody.
5. **Reading `questions.md` from Mind `origin/main`** is a local `git show`
   after the shift's existing once-per-shift fetch, never a pull or a second
   fetch. An answered question releases its task's parked hold; the next
   shift resumes it at its old standing (Decision H11 a), reusing a shift
   worker's claim with the answer in its prompt. A dropped question shelves
   the task (H9 a). An unreadable inbox keeps every hold.

6. **The readiness pass (M3.3, PyAutoBrain#671)** runs offline at shift end (no fetch, no gh; Mind read from its local `origin/main`) and files each gate on the queue's next units as a `ruling` through the one Mind writer (`question-add`), never a direct push to Mind main.

The revert condition also covers these: an @mention for a parked question,
or any read of `questions.md` other than that local one, retires the watcher
to fake mode.

**Amendment — 2026-11-19 (M3.7b, PyAutoBrain#688), approved by the human
(decision B).** For ruling S6 ("Shift speed — 2026-11-19") the watcher may
read, read-only, the changed-file list (`gh pr view --json files`) of a
waiting library PR and of the earlier PRs of the shift merged ahead of it on
that library. It reads each PR's list at most once per shift and keeps it.
`mergeable` is a field of the `gh pr view` it already makes, not a new call.
A repeat read for the same PR in one shift falls under the existing revert
condition.

**Amendment — 2026-11-19 (M3.7c, PyAutoBrain#690), approved by the human.**
For ruling S7 the watcher reads `labels` as one more field of the `gh pr
view` it already makes for its own workers' PRs: kept once read, once per PR
per shift. When GitHub cannot say it reads again, at most once a tick; after
3 misses over 15 minutes from first seeing the PR, the PR goes to `/prm`. The
kick file that starts a tick early is local and adds no network act.

**Amendment — 2026-11-19 (M3.7e, PyAutoBrain#692), approved by the human
(ruling S4; decision b).** For the shift-end sweep ("Shift speed —
2026-11-19", S4 and red handling) the watcher's surface gains:

- **one `gh workflow run`** of the Workspace Smoke workflow per shift, at
  its close (or in the late window, when a close-out merged after the close
  and none was made), with no inputs. Its marker is claimed exclusively before the
  call, and a failed dispatch is never retried. This is the one watcher
  write not made under the App token: it runs under the human's own `gh`
  login (decision b);
- **one `gh run list`** of that workflow's runs on `main` a tick, while a
  shift's tick runs;
- **`gh run download`** of a run's two artifacts (`workspace-smoke-shas`,
  and `workspace-validation-report` for a run that did not succeed), once
  per run id, at most 3 tries ever, cached in the watcher's home;
- **one `compare` read** (`gh api repos/<owner>/<repo>/compare/…`) per
  affected repo per red run, cached, for the suspect PRs;
- **the bug draft** for a red run, one per run id, through the one Mind
  writer (no new network act);
- **`/clear-sweep`** joins the command set, under the same rules as the
  others (the configured login, the first line, after `dispatched:`, once by
  id). It clears the block for the latest red run only and is acknowledged
  in the status comment.

These reads use the human's `gh` login too. The run list, downloads and
compares make no writes. *Revert condition:* a second dispatch in one
shift, more than one run list a tick, or a download or compare for the same
run id beyond its tries retires the watcher to fake mode.

**Login probe — 2026-11-17.** The watcher runs `claude auth status --json` (local, no model call) on a shift's first tick and when a worker shows as blocked. `loggedIn: false`, or a `loginExpiresAt` already passed, is a `login-expired` event, never "blocked on a person", and no worker starts until it passes.

**RAL probe — 2026-11-22.** `batch brief --check`, for a brief whose `lanes:` include `ral`, runs one `ssh -o BatchMode=yes -o ConnectTimeout=10 <host> true` in the launch chat (`agents/conductors/batch/_ral.py`). It never prompts, sends nothing but `true`, and a failure is a warning, never a refusal. The watcher never runs it; its only RAL call is the scheduler read of the 2026-12-20 section ("RAL packets, `/go` and the shared allowance"). The host comes from `PYAUTO_RAL_SSH_HOST` or the Mind's `policy/hpc_ral.md`; `PYAUTO_RAL_PROBE=off` skips it. Asked for by the human 2026-11-22 after shift 2026-11-20-am granted a lane its worker could not reach.

**Amendment — 2026-12-08 (A2, physiology-life phase 5, PyAutoBrain#833), ruled
by the human.** For the attention sessions of Autonomic (master orchestrator)
("Shift brief = launch", amendment 2026-12-08):

- the watcher makes **no new network call**. Starting an attention session
  is dispatch, ruled by that amendment, not a network read;
- attention steering travels through a file in the slot directory, which the
  watcher applies as `who: autonomic` (the ruling's `who: life`, renamed
  2026-12-08), never through a GitHub comment. The steering rule above is
  unchanged: a command on the shift issue counts only from the human's login;
- an attention session makes **no GitHub write**: no comment, PR, label or
  review. Its only network act is the Mind refetch repair, inside the
  writer's existing 10-minute cadence;
- interventions reach the human in the existing digest, never in a new
  comment.

The revert condition above stands.

**Amendment — 2026-12-09 (physiology-life phase 6c, PyAutoBrain#843), approved
by the human at plan approval.** So that a shift can be launched from the phone
(or any machine but the laptop), the watcher's surface gains, and only:

- **the idle fetch.** While no brief is open, the watcher may run one
  read-only `git fetch` of PyAutoMind `main` (the one Mind writer's own fetch:
  refs and objects only) at most every 5 minutes, the time kept in its home
  (`idle_fetch.json`, claimed before the fetch, so a failed fetch waits for
  the next interval). It never pulls, merges or resets the shared checkout and
  never writes its working tree or index, and it does nothing while a `STOP`
  file exists in the watcher's home. `PYAUTO_IDLE_FETCH=off` turns it off;
- **a brief so found is ticked from `origin/main` content** (`git show`, into
  its slot), never from the working tree, as every brief has been since
  shift-reliability 2 (PyAutoBrain#805). Pushing the brief, from any machine,
  is still the launch.

A brief is open from its `dispatched:` to its `review-at:`, unless it closed
early; a late brief is not open, so the idle fetch may run beside its late
sweep. While a brief is open the shift's own fetches (once per shift, per
`/add`, and the parked-answer cadence above) are unchanged.

The revert condition now also covers a second idle fetch inside 5 minutes, an
idle fetch while a brief is open or `STOP` exists, and any pull or write to the
shared checkout: any of these retires the watcher to fake mode.

**Amendment — 2026-12-22 (PyAutoBrain#914), authorized by the human.** The
Homeostasis page should rebuild after each shift. The watcher's network surface
gains, and only: **one start of the board workflow** named in
`config/shift_board.yaml` (`gh workflow run`, no inputs, under the human's own
`gh` login), after a live shift's record is pushed at its close, and **at most
one more** when late arrivals change that record. Never from a shadow or fake
shift, never retried, and a failed start never holds up or fails the close: the
page's own schedule catches up. The workflow only publishes the read-only board.
This is the second watcher write under the human's login, beside M3.7e's sweep
start, whose own revert condition counts sweep starts only.
*Revert condition:* a third start for one shift, or a start of any other
workflow under this amendment, blanks `repo:` until this is re-approved.

## Autonomic (master orchestrator) and its interventions — 2026-12-07

Renamed 2026-12-08 by the human (was Life); Life now names the processes running together.

Human ruling 2026-12-07, recorded in the physiology-life epic
(`PyAutoMind/draft/feature/pyautobrain/physiology_life_epic.md`, "Human
decisions"). This section is the rule the epic's later phases build
Autonomic to. It widens no merge, Heart or budget rule above: Autonomic acts
only through the effects of the steering commands and a fixed list of
repairs. The process names are in `ORGANISM.md` "Physiology: processes and
Life".

**Names (human, 2026-12-08).** **Life** is the processes running together:
one cycle per shift. **Autonomic (master orchestrator)** supervises Life; its
two halves are its reflexes and its attention. This supersedes the
2026-12-07 note that turned the name Autonomic down because the master does
think: thinking, the attention half, is Autonomic's own. **Consciousness** is
reserved for future autonomous goal-setting and reflection.

**Two halves.** Autonomic (master orchestrator) supervises the processes of
one shift. Its **reflexes** are deterministic health checks computed in the
watcher's tick, each against a set point, with no LLM in them; a reflex that
fires emits an `anomaly` event with its evidence. Its **attention** is a
session started only when a reflex fires: it diagnoses, acts, writes an
intervention record and ends. Autonomic is never a long-lived session. Each
attention session ends at its deliverable, the intervention record, so
`PyAutoMind/policy/end_at_deliverable.md` and its hook are unchanged and
Autonomic needs no exemption from them. A per-shift Autonomic log in the slot
gives the sessions continuity; each session reads it first. No tokens are spent
watching.

**What an attention session may do.** It may read anything. It may act only
through:

- the steering commands `pause`, `resume`, `drop`, `cap`, `kill`, `stop`
  and `clear-sweep`, never `add` (amendment A1, 2026-12-08);
- an allowlist of reversible repair ops: clear a branchless claim row, release
  a stale lease, refetch origin, add a brief exclude, re-kick the watcher.
  They are applied only through the one Mind writer or the slot directory,
  never by a direct commit to the Mind. Phase 5a fixed the allowlist in code
  (`agents/physiology/_attention.py`, `REPAIR_OPS`), and anything not on it
  is not permitted;
- one bug draft per intervention, filed through the one Mind writer ("One Mind
  writer per shift") with a `Source-key:` header, so a repeat lands on the same
  draft and counts up.

Today a steering command counts only when it comes from the human's login
(`PYAUTO_SHIFT_MENTION` or `mention_login:`), a command from any other login
retires the watcher to fake mode, and the watcher starts only worker sessions
for work the brief covers. So starting an attention session, and an attention
session issuing a steering command, each needed a dated amendment to "Shift
brief = launch" and "The watcher's network surface". The human ruled both on
2026-12-08: amendment A1 under "Shift brief = launch" (which reflexes start a
session, the caps and the token sub-budget, the allowed commands) and
amendment A2 under "The watcher's network surface" (steering through a slot
file, no GitHub write, the Mind refetch the only network act). Phase 5a
records them with the code that bounds them; phase 5b wires them into the
watcher.

**What it may never do:**

- merge beyond the existing Consequence tiers ("Merge authority follows
  Consequence") and the brief's merge caps;
- acknowledge Heart YELLOW or RED, or invoke the Heart RED override;
- set a force flag (`PYAUTO_WT_FORCE` or any other);
- raise any total the brief sets (`token-budget:`, or the
  `ral-allowance:` totals `packets:`, `cpu-hours:` and `gpu-hours:`), or
  issue `/go`;
- edit dotfiles or SSH config;
- reorder, hold or cancel another campaign's RAL jobs;
- merge a fix to an organ mid-shift. Organ fixes are **propose-only**: the
  session works around the problem and files the draft, and the fix and its
  merge stay the human's. Under amendment A2 (2026-12-08) an attention session
  opens no PR; a session that opens the fix PR itself needs a new dated ruling
  (phase 7 of the epic).

The organ rule stays as it is: a shift never changes its own watcher, writer
or release path (`_brief.SELF_PATHS`, "Shift brief = launch").

**The record.** Every intervention writes one row to `interventions.jsonl` in
the slot directory. The digest shows the rows in an **Interventions** table,
which the human rules on row by row: right, wrong, or should have asked. A
per-shift intervention cap and a token sub-budget bound attention, and each
attention session also has its own token cap and time cap. A source
key intervened on in two or more shifts is a digest finding: its fix is
overdue.

**The tick rule.** Decisions live in conductors and processes, never in the
watcher's tick logic. The tick stays a deterministic script: it computes the
reflexes, records events and starts sessions. A new rule that needs judgment
is written as a conductor or process module that the tick calls, not into the
tick.

**Widening.** Mid-shift organ merges (pause, merge, pull, resume) need a new
dated ruling, made on a window of judged interventions (phase 7 of the epic).
Until then the never-list above stands whole.

*Revert condition:* one intervention the human rules harmful returns Autonomic to
report-only (reflexes and the digest; no attention session acts) until the
human re-grants it.

**Where rulings live, and the revert in code (2026-12-09, phase 7a).** This
clarifies the text above. It grants nothing and leaves the never-list whole.

- At review the human rules each Interventions row `right`, `wrong` or
  `asked` (should have asked). The review writes the rulings into the shift's
  Mind record as an `intervention-rulings:` block, beside
  `review-minutes-actual:` (PyAutoMind `batches/AGENTS.md`). A row with no
  ruling stays unjudged.
- A re-grant is a dated `attention-regrant:` line in a record, written only
  from the human's own words, like `heart-ack:`. An agent never writes one on
  its own.
- `pyauto-brain batch interventions` reads every record and reports the
  window: rows by reflex, action and ruling, unjudged rows, repeated source
  keys, the drafts filed, and whether the proposed phase 7b threshold is met.
- The revert condition is now enforced. While a `wrong` ruling has no later
  re-grant, `batch brief --check` refuses a brief with attention on (written
  or by default), and `batch brief --new` writes `attention: off`.

**Amendment — 2026-12-30, a cloud session may supervise a whole shift.** Asked in chat to
allow "one chat session to supervise for the whole shift", "only for shifts you start
yourself, with no unattended merges, Heart acknowledgements or releases", the human
answered: "Merge last night prs and then do thebautonomic work". So "Autonomic is never a
long-lived session", and the watcher being laptop-only, have one exception. The watcher
itself, and every shift that has one, is unchanged.

- **Who starts it.** A person, in the conversation that supervises, for one shift of at
  most 8 hours. Their words are in the record. No schedule, brief or other session starts
  one, and its end is its deliverable: it closes the record, reports and stops.
- **What it may run.** Live processes only, inside the shares the human saw. One process
  holds a repository, one worker writes to it at a time, and it gets one pull request. New
  work stops with a quarter of the time left.
- **What it may wait on.** Its own workers and `pyauto-brain autonomic check --wait`, which
  reads only this container's git, for at most an hour at a time and never past the end.
  `PyAutoMind/policy/end_at_deliverable.md` stands for everything else: no reminder,
  subscription, schedule or loop, and nothing that polls GitHub.
- **What it may do about a problem.** `pause`, `resume`, `drop`, `cap`, `kill` and `stop`
  (amendment A1, never `add`), at most three times, each one recorded for the human to rule
  on. A revert that stands holds here too, and a `wrong` ruling here holds on the laptop.
  (These rows were at first left out of the window that phase 7 is ruled on: see the
  amendment of 2027-01-02.)
- **What it may never do.** The never-list above stands whole. In addition it merges
  nothing at any tier, and it acknowledges, overrides and releases nothing.

*Revert condition for this amendment:* a cloud shift that merges, releases or acknowledges
Heart, or that starts without a person's words, retires the cloud mode until the human
grants it again.

**Amendment — 2027-01-02, a cloud shift's interventions count.** Told that giving Autonomic
more freedom needs 10 judged interventions, that it has 2, and that cloud shifts are left
out although every shift since 23 December was one, the human answered: "yes, file all three
as draft prompts and also do the 7 improvements you suggested".

- `batch interventions` now counts the rows of a cloud shift toward the proposed phase 7b
  threshold, as rows and as real shifts, and says how many are from cloud shifts.
- The supervisors differ: a chat that sees everything, against a session the watcher starts
  for one anomaly. So whoever rules on phase 7b reads that split, and may set the cloud rows
  aside.
- The threshold itself is unchanged, and it is still only reported. This grants no new
  action to either supervisor.

## Human override for Heart RED (development only)

Heart RED still parks every autonomous run and blocks every release. After the
agent has parked and reported — or at the equivalent gate in supervised or
human-required development — a **live human** may authorize a non-corrective
development branch to pass the RED gate. This is a development-shipping
override, not an acknowledgement that Heart is healthy, not an autonomy level,
and not evidence that the branch repairs Heart.

- **Evidence before the ask** — the agent surfaces every exact RED reason
  string from Heart's current verdict and shows that the branch has passed all
  applicable tests, smoke, and review. A failed branch test, smoke leg, or
  review cannot be overridden.
- **Authorization** — the live human names the specific task or issue and
  authorizes that branch contemporaneously. It is recorded verbatim, or
  faithfully quoted, on the issue. A standing, stored, batch, ambient, or
  earlier-session grant does not count.
- **Permitted development actions** — commit, push, and opening the task's
  pending-release PR.
- **Merge remains separate and checked** — merge requires a separate explicit
  human merge command and every required GitHub check green. One live message
  may explicitly authorize both development shipping and merge, but if the
  turn ends before the checks are green, the merge grant expires: do not arm
  auto-merge or a waiter; the human must invoke `/prm` again.
- **Forbidden** — release, release rehearsal, bypassing a failed test, smoke,
  review, required GitHub check or branch protection, force merge, and any
  claim that the branch fixes Heart. Heart remains RED for release purposes.
- **Recorded in four sinks** — the authorization, exact current RED reasons,
  and passed branch gates are recorded on the **GitHub issue**; in the **PR
  body**; in the task's **`PyAutoMind/active.md`** entry as a
  `- heart-red-override:` block; and in the **first** table of
  **`PyAutoMind/autonomy_log.md`** with outcome `red-override`.

This override is never inferred or exercised by `--auto`: RED parks the run
first, and only the live human act above can resume development shipping.

## Corrective-PR exception for Heart RED (human-authorized)

Heart RED forbids commit, push and PR-open at every autonomy level (the levels
table). But Heart cannot clear a RED until the fixing source reaches `main`,
fresh wheels are built, and release-integration validation passes — so a source
fix that directly repairs the exact defect named by the RED reason cannot be
shipped, and recovery is impossible without violating policy. This section is
the **narrow causal-fix path**, alongside the development-only human override
above, through that deadlock. It is a **human act**, not an autonomy level: it
never fires under `--auto` (the hard invariant "Heart
YELLOW/RED is never acknowledged autonomously" stands verbatim — an unattended
`--auto` run on RED still stops and reports). A human invokes it, live, per
incident.

- **Trigger** — Heart is RED, and a source fix directly repairs a defect named
  by a RED reason.
- **Authorization** — explicit, contemporaneous human authorization that
  (a) quotes the exact RED reason string and (b) approves the specific
  corrective issue. It is recorded as a human comment on that issue; a stored,
  reused or "standing" authorization does not count — it must be for this RED,
  now. **The agent provides the quote.** When the circumstance arises, the agent
  surfaces the exact RED reason string(s) **verbatim from Heart's current
  verdict** (`pyauto-heart readiness`) together with the specific corrective
  request it is asking the human to approve — so the human authorizes what the
  agent put in front of them, never a string reconstructed from memory. It is the
  human's judgement, on the agent-surfaced reason, that authorizes.
- **Permitted, and nothing else** — commit, push, and opening **one**
  pending-release feature PR whose issue, plan and diff all map to the named
  reason.
- **Forbidden** — automatic merge, issue close, release, release rehearsal, and
  any unrelated scope. Merge stays a separate human act; **every release stays
  blocked while Heart is RED**.
- **Recorded in four sinks** — the authorization, the exact RED reason, the
  causal mapping (reason → issue → plan → diff), the tests, and the validation
  plan are written to: the **GitHub issue**; the **PR body**; the corrective
  task's **`PyAutoMind/active.md`** entry (a `- corrective-red:` block naming
  the reason and pointing at the authorization comment); and a
  **`autonomy_log.md`** row whose outcome is tagged `corrective` (it is not an
  `--auto` run, but the calibration log still records that the exception was
  used).
- **Multiple RED reasons** — the authorization names exactly one. The PR body
  states which reason the diff clears and that any sibling RED reasons remain,
  so Heart stays RED and release stays blocked until every reason is cleared by
  its own corrective PR. A corrective PR never claims to clear a reason it does
  not address.

**Failure behaviour — park without shipping** (set the `active.md` entry to
`status: blocked` or `awaiting-input`, write why on the issue, open no PR):

- **Mixed-scope diff** — the diff touches anything beyond the named reason's
  fix. The narrow permission covers only the causal fix; bundle nothing with it.
- **Stale or changed RED reason** — re-read Heart's verdict at ship time; if the
  named reason string has changed, split, or cleared, the authorization no
  longer matches the world. Park and re-authorize against the current verdict.
- **Missing evidence** — no causal mapping, no tests, or no validation plan.
- **Review finds the patch is not causal** — the review faculty (or a human
  reviewer) judges the diff does not actually repair the named reason.

**Recovery sequence** — the exception opens a PR; it does not resume release
work. That resumes only along this path:

1. A **human merges** the corrective PR (a separate human act — the exception
   never merges).
2. **Fresh post-merge wheels are built** and **release-integration validation**
   is re-run on `main`.
3. Heart emits a **new verdict** over that fresh evidence.
4. Release work resumes only on that new verdict, and release stays
   `human-required` throughout (the release cap is untouched by this section).

## Calibration log

`PyAutoMind/autonomy_log.md` — append-only. Every `--auto` run appends a row
at PR-open (or on parking):

```markdown
| date | task | effective level | gates (tests/smoke/review/heart[/adversary]) | outcome |
```

Outcome ∈ `merged-unchanged` / `amended` / `rejected` / `rejected-at-review` /
`parked` / `corrective` / `red-override`. `corrective` records the causal-fix
exception; `red-override` records the development-only human override. Neither
is an `--auto` run, but both are logged in this first table so their use is
auditable alongside the autonomy rows. This is the evidence base for raising or
lowering caps — autonomy grows by demonstrated calibration, not by optimism.

**`rejected-at-review` — added 2026-08-30.** Stamped by the **human**, in their
review slot, when they would not have merged what the run produced. It exists
because `rejected` has never once been used in 238 rows, and reading why shows
the category was being routed around rather than earned: a human rejecting a
run's recommendation was logged `amended`, and an entire shipped mechanism
withdrawn on reflection — five PRs closed, branches deleted — was logged
`reverted`. A demotion trigger nothing can pull is not a safety device, and a
zero-`rejected` record produced that way is not evidence of anything. Use the
human-stamped value for any judgement about whether autonomy should rise.

### Calibration review — 2026-07-09

First review, over 59 rows (2026-07-08 → 2026-07-09): **zero `rejected`**;
26 runs reached merge — 23 `merged-unchanged`, 3 `amended`, and all three
amendments were human-directed scope additions mid-run, not corrections of the
run's own work. All 3 `safe`-level rows (refactors) merged unchanged through
the four-leg gate. Human ship sign-off added no delta in 23 of 26 merged
supervised runs — exactly the evidence the caps table anticipated.

Result: `feature` and `docs` raised to `safe` at Difficulty ≤ `medium`. The
conception heuristic (`infer_autonomy`) already marks large, multi-repo and
architecturally risky prompts `supervised`, so the work-type cap was the
binding clamp for small/medium single-repo work; raising it makes the
already-conservative header effective. `bug` stays `supervised` — the window
holds almost no pure bug rows.

One constant across all 59 rows: Heart never read GREEN — every shipped run
went out on an acked YELLOW. That is ack-fatigue risk, addressed by making
Heart's verdict distinguish stale evidence from bad evidence (the freshness
tier), never by weakening leg 4.

## Scheduler actions — 2026-10-31

A cluster queue is shared, and one CPU array on the wrong partition has idled
all eight RAL A100s (2026-09-30). So the queue changes in one place, the
project's own `hpc/sync`, and every change leaves a record (hpc-campaign phase
5, ruling F12). **`hpc/sync act` is the only way a campaign's jobs start or
change.**

| Verb | Effect | Who may run it |
|------|--------|----------------|
| `hpc/sync act submit <campaign.yaml> [--stage S] [--indices SPEC] [--dry-run]` | starts a campaign's jobs — a pilot is `--indices` with the pilot's slice — logged | an agent, only when the human asked for that run (a pilot, then the full campaign, each on its own go), or a shift's submit session after the human's `/go <packet>` |
| `hpc/sync act <resubmit \| hold \| release \| throttle \| update-pending \| cancel> <campaign> <arg …>` | changes a campaign's queued or running jobs, logged | an agent, only on the human's ask; never another campaign's jobs without their OK |
| `hpc/sync cancel <job>` | the older spelling of `act cancel`, logged the same way | as `act` |
| `hpc/sync submit \| push-submit [gpu\|cpu] <script> [sbatch arg …]` | sbatches one hand-written script, outside any campaign | an agent, only when the human asked for that run in the session |
| `hpc/sync status \| plan \| pilot \| resubmit \| report <campaign.yaml>`, `jobs`, `sacct`, `pull`; `squeue`, `sacct`, `sinfo`, `scontrol show` | read, or write a proposal that submits nothing | anyone, any time |

`act resubmit` takes a proposal file the human has approved; `hpc/sync
resubmit` only writes the proposal, and `hpc/sync pilot` only chooses a slice.
`update-pending` changes only the fields the template allows (never a
partition).

**The audit log.** Every `act` first checks that
`<project_root>/campaign/<name>/actions.log` on the cluster can be written, and
stops without acting if it cannot; then it acts, appends one JSON line, and
prints it:

```json
{"utc": "2026-10-31T09:00:00Z", "user": "<cluster user>", "campaign": "<name>", "action": "hold", "args": ["413011"], "exit": 0}
```

`exit` is the action's own exit code, so a refused action is recorded too.
`hpc/sync status <campaign.yaml>` pulls the log back with the digest, into
`hpc/campaign/<name>/`. It is append-only: nothing rewrites or trims it.

**What enforces it.** A raw `sbatch`, `scancel`, `srun`, `salloc`, mutating `scontrol` (any
subcommand but `show`, `ping`, `version`, `help`) or `python -m
autofit.campaign submit` (but `--dry-run`) is refused by
`bin/scheduler_action_guard.py`, a PreToolUse(Bash) hook for Claude and Codex —
typed directly, over `ssh`, in `bash -c`/`eval`, behind env assignments or
wrappers (`xargs`, `parallel`, `find -exec` …), chained, substituted, or in a
heredoc fed to a shell. Help, usage, version and `sbatch --test-only` only read
and are allowed, as is `scontrol show`,
which stays allowed because recording a run as GPU needs `gres/gpu` from
`scontrol show job`. `srun`/`salloc` are refused too (human ruling 2026-10-31):
they start work outside any log; only the command an agent types is judged, so
`srun` inside a batch script is untouched. A mention (a commit message, `grep sbatch`) is not a call. The hook
is textual: a scheduler call inside a script or a Python `subprocess` is not
seen, and this table is what governs it. Human-directed exception (kept by human ruling 2026-10-31):
`PYAUTO_SKIP_SCHEDULER_GUARD=1` in the environment or as the leading assignment
of the command it excuses — a mention elsewhere excuses nothing. Registration
(human-approved 2026-10-31) follows this source's merge: the workspace-root
`.claude/settings.json` Bash hooks and `PyAutoMind/scripts/repos_sync.py`'s
Codex hook list.

## RAL packets, `/go` and the shared allowance — 2026-12-20

Approved by the human on 2026-12-20, in chat, with the phase 5 plan of the
autonomous-orchestrators epic (PyAutoLabs/PyAutoBrain#873). It adds one way
for a shift to put work on RAL. That way needs the human's go for every
packet. There is no unattended submit.

**A packet.** One `hpc/sync act submit` of exactly one stage (`--stage` is
required) of a campaign YAML in the producer checkout, whose HEAD must be the
packet's commit. `park` reads that stage and refuses a packet whose partition
or resources differ from it. The packet records the commit, the campaign
YAML, the stage and indices, the partition and resources, an estimate above
0 (cpu-hours, or gpu-hours for a gres packet) and the pass/fail rule. It also
records a sha256 digest over the YAML's bytes and those fields, and its post
shows the digest's first 8 hex characters. A pilot and the full run are
separate stages, so they are separate packets, each with its own go. Every
process that needs RAL uses the same module and CLI
(`agents/physiology/_ral_packet.py`, `pyauto-brain ral-packet`).

**Who does what.**

- **A worker session** (Adaptation's campaign step worker now, Metabolism's
  later, or a conductor) parks the packet in the shift's slot as
  `awaiting-compute-go` and posts it on the shift issue. It never submits.
  `park` refuses CPU work on `gpu`, `ral,gpu` or `gpu,ral`. CPU work is
  anything without a gres of the form `gpu[:type]:N` with N ≥ 1, so `none`
  and `gpu:0` count as CPU work, as does a gpu stage whose script is not
  under `batch_gpu/`.
- **The worker guard.** Shift workers post under the human's login, so the
  login alone cannot tell a worker's `/go` from the human's (human ruling
  2026-12-20). A PreToolUse hook, `bin/shift_worker_guard.py`, active under
  `PYAUTO_SHIFT_WORKER=1`, which fails closed, refuses a shift session's
  comment whose first line opens with a steering command, and any
  `hpc/sync act` or `ral-packet submit` outside that packet's own submit
  session, which alone carries `PYAUTO_RAL_SUBMIT_SESSION=<packet>`, set by
  the watcher.
- **The human** releases one packet with a comment whose first line is
  `/go <packet>`, from the configured login, after the brief's
  `dispatched:`, under the same rules as the other steering commands.
  `/go` is the human's alone: Autonomic's attention sessions may never
  issue it.
- **The watcher's tick** only records the go, with the digest it released
  (the `/go` ack repeats it), in its one comments read a tick, and starts one
  submit session for that packet. It decides nothing. A packet waiting on
  its go keeps the shift from closing early. A submit session that ends
  without submitting is relaunched, three tries in all, after which the
  packet is `failed`. A session that ends mid-submit fails the packet at
  once and is never retried.
- **The submit session** runs `pyauto-brain ral-packet submit <packet>`
  once. It refuses a packet or YAML changed since park (the digest is
  recomputed) or a moved producer HEAD. It then charges the allowance, then
  runs the producer's `hpc/sync act submit`, which logs to the campaign's
  `actions.log` as "Scheduler actions" requires. Nothing else starts a job.
  The job ids it printed are kept even when the submit fails, and exit 0
  with no job id is a failure.
- **The result** comes back through `ral-packet finish <packet>`, but only
  once the latest scheduler read shows every job COMPLETED, or with
  `--force`, which is recorded on the packet. It becomes the task's
  `Witness:`, and the step row moves from `awaiting-ral-witness` to its ship
  step, through the shift's one Mind writer. An Adaptation step then resumes
  its campaign without a results PR. Re-running `finish` on a finished
  packet only redoes the resume.

**One shared allowance.** Every packet is counted against the shift brief's
own `ral-allowance:` (`packets`, `cpu-hours` and the new `gpu-hours`, 0 when
absent). The watcher snapshots it into the ledger once, and no packet can
name its own. A GPU packet needs `gpu-hours` above 0 and `gpu` in the
allowance's `partition`. The count is one ledger per shift (`ral_ledger.json`), shared
by every process and kept under an exclusive lock, so two processes cannot
together pass it. A packet that would pass it is refused before anything is
submitted. Each refusal goes in the digest, with the packets sent and what
was charged. An unreadable ledger refuses every packet.

**The watcher's scheduler read.** While at least one packet is submitted,
or failed with job ids, the watcher makes at most one read-only `sacct` call every 15 minutes. The
call goes over the RAL ssh host (`PYAUTO_RAL_SSH_HOST` or the Mind's
`policy/hpc_ral.md`), is filtered to those packets' job ids, and its rows go
to `ral_jobs.json` in the slot. It never holds, cancels or resubmits a job,
and with no such packet it makes no call. A failed read never stops the
tick. `PYAUTO_RAL_PROBE=off` turns it off.

**The RAL reflex.** `ral-breach` reads only `ral_jobs.json` and the ledger.
It reports a failed or stuck job, a CPU array on a partition naming `gpu`
(judged on ReqTRES, so a pending GPU job is not flagged), and burn past a packet's estimate or the allowance. It is report only and
never starts an attention session. It is the detector behind the "breach of
the RAL rules, or runaway usage" push class. Wiring it to a push needs its
own ruling.

*Revert condition:* a job started any other way than a released packet's
`act submit`, a packet submitted without the human's `/go`, a charge past
the allowance, or more than one scheduler read in a 15-minute window
retires packets to fake mode until the cause is found and this section is
re-approved.

## Hard invariants (every level, no exceptions)

- **Merge and issue-close are human acts, except as "Merge authority follows
  Consequence" (2026-10-02) and "Shift briefs and unattended `glance`"
  (2026-11-03) grant them** — a declared `notify` or witnessed `glance` task,
  authorized at plan or launch approval, merged in-turn on green CI, or a
  `glance` task merged by a watcher-started close-out under an open shift brief. Nothing else extends autonomy to merge; GitHub native auto-merge is not
  adopted and must not be assumed.
- **Releases are human acts, with one dated exception.** The scheduled-nightly
  standing grant (2026-07-09, above) is the only path that ships a release
  without a per-release human; it is activity-gated, Heart-GREEN-gated and
  kill-switchable. Every other release is `human-required`.
- **Autonomous runs end at PR-open**, with the PR body carrying the plan, the
  review verdict, test/smoke counts, and a validation checklist — or, for a
  declared `notify` / witnessed `glance` task, at the in-turn merge and
  close-out that section grants.
- **Never modify code to make tests or smoke tests pass.**
- **Heart YELLOW/RED is never acknowledged autonomously.** A launch-time
  human acknowledgement of a named reason set is a human acknowledgement — it
  binds to that exact set, for that launch, and never extends to new reasons.
- **The development-only human override for Heart RED is a live human act**
  after an autonomous run parks, never an autonomous acknowledgement. It can
  open a development PR and, only with a separate current human merge command
  plus green required checks, merge it; Heart remains RED for release.
- **The corrective-PR exception for Heart RED is a contemporaneous human act**
  (the section above), never reachable under `--auto`. It permits only commit,
  push and opening one pending-release PR that repairs the named RED reason —
  never merge, close, release or unrelated scope; every release stays blocked
  while Heart is RED.
- **Never rewrite history** (`AGENTS.md` rules apply verbatim to autonomous
  runs).
- **The Brain reads no network except one opt-in flag.** Every conductor and
  faculty is stdlib-only and offline. The sole exception is
  `intake reconcile --repo <target>` (PyAutoBrain#223), which makes a cached
  shallow clone of the named repo to check whether identifiers a prompt names
  already exist upstream. It is **read-only, opt-in and non-default**: without
  the flag no clone, socket or subprocess is used, and a test detonates on any
  attempt. It ranks prompts for human review in a `needs-review` band and never
  emits a shipped verdict, so it retires nothing on its own.

  A second exception, added 2026-09-02: `batch collect --integration` fetches
  and merges locally, and `--integration --push` publishes each
  `integration/<slot>` to `origin`. Both are **opt-in, non-default and
  laptop-only** (a remote session's credential cannot write a ref —
  `skills/GITHUB_ACCESS.md`). The push writes throwaway review refs under
  `integration/*` and nothing else: never `main`, never a release ref, never a
  pull request, never a base for one. It is **never forced** — a branch that is
  not a fast-forward of what is already published is pushed under a new `-N`
  name instead — and every pushed ref carries a `sweep-after:` date on the
  batch record, after which `bin/branch_sweep.sh` may delete it. (`batch
  collect` was retired on 2026-11-22; the sweep rule stays for refs already
  published.)

  A third exception, added 2026-11-03: the **shift watcher** — read-only
  `gh pr checks` and `claude agents --json`, and one issue comment per shift —
  opt-in through a human-installed timer and laptop-only; the full terms and
  their revert condition are "The watcher's network surface — 2026-11-03"
  above.

  A fourth exception, added 2026-11-17: `batch brief --new --out <file>` makes one `gh issue create` on PyAutoMind for the shift issue and writes its URL as `issue:`. It runs in the launch chat, never in the watcher; `--issue <url>` or `PYAUTO_BRIEF_ISSUE=off` skips it.

  A fifth exception, added 2026-12-30: `autonomic open` makes one `git fetch` of the
  Mind's `main` and one `gh api` read of the open pull requests of each repository it is
  given. It writes nothing there, and no other `autonomic` verb reaches the network.

  Any *further* network surface in the Brain is a new decision, not covered by
  this line.
- The `Autonomy:` header is a model's own estimate. The caps, the explicit
  `--auto` launch, and the calibration log are what make consuming it
  defensible — none of the three is optional.

## Consumers

- `start_dev` — `--auto` usage, effective-level computation, plan-to-issue
  for `safe`, launch-acknowledgement recording (its "--auto mode" section);
  the plan's tier + merge-mode line.
- `prm` — the CI judgment, merge guards and close-out every merge runs,
  human-typed or tiered.
- `ship_library` / `ship_workspace` — the four-leg gate at step 4 (five under a
  batch launch), stop at
  PR-open (or the tiered in-turn merge), validation checklist, calibration append; the RED-handling step
  points here for both the development-only human override and the narrower
  corrective-PR exception.
- `batch`, `start_dev`, `prm` — "Shift briefs and unattended `glance`"
  (2026-11-03): the brief as the launch act, the backlog-dip scope, the
  unattended `glance` close-out guards and the merge cap, one Mind writer per
  shift, drafts-only decomposition, the push test.
- `prm`, `ship_library` / `ship_workspace`, `batch` — "The `glance`
  Shadow-window ruling" (2026-11-04): a witness that did not PASS is a human
  `/prm`; unattended merges count in a stage-2 sub-window whose first 10 each
  need the adversary leg.
- `batch` (the close-out session) — "Stage-2 adversary amendment" (2026-11-04):
  the independent close-out session is the adversary leg, same model allowed.
- `batch` (the close-out session), `prm` — "Stage-2 unattended `glance`
  granted" (2026-11-29): the stage-2 sub-rule is confirmed; unattended
  `glance` merges run on a live brief with `merge-cap:` above 0, under the
  existing guards.
- `batch`, `cockpit`, `review`, `MODEL_DELEGATION.md` — "Adversary model
  default" (2026-11-22): every review and adversary pass the orchestrator
  starts is an independent Opus session; Fable only when the human asks.
- `batch` (the watcher) — "The watcher's network surface" (2026-11-03): what
  the watcher may reach, and that it is opt-in, laptop-only and never writes;
  amended 2026-11-12 (mentions, #611) and 2026-11-13 (the live status comment
  and the steering commands, #622).
- `batch` (the watcher, the digest and Autonomic's attention sessions) —
  "Autonomic (master orchestrator) and its interventions" (2026-12-07,
  renamed from Life 2026-12-08; amendments A1 and A2, 2026-12-08): reflexes and
  attention, what an attention session may and may never do, propose-only
  organ fixes, the intervention record and its digest table, and the tick
  rule. Later phases of the physiology-life epic build to it.
- `shift` (`--cloud`) and `pyauto-brain autonomic` — the amendment of 2026-12-30 in that
  section: one cloud session supervises a shift a person starts, and merges nothing.

Skills must link here rather than copying the tables.
