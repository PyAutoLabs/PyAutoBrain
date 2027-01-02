# Batch Agent

> **Tier: conductor** — a front-door agent a human *drives*. It *composes one
> unattended shift*: given the queue, the backlog and the review-queue state, it
> emits a **BatchDecision** — the members, what they will cost the human to
> review, and what it rejected and why. It **proposes; it never dispatches.**
> Approving the proposal in a slot is what launches a batch, and the human says
> at dispatch when they expect to be back (`review-at:`) — that horizon is the
> shift.

## What it is for

The organism has no throughput problem. August 2026 shipped **332 completion
records, about eleven a day**. The scarce resource is the human's judgement, and
a batch layer that plans by task count spends it faster rather than slower.

So the composition rule is a budget in **review-minutes**, not a count:

> Σ `Review-minutes:` over `glance` and `judge` members ≤ the slot's budget
> (default 45 — a slot also has to queue the next batch).

The budget is **the human's to set per slot**: they know whether the next one is
a quick morning check or a long afternoon, and the number follows the nature of
the work and their schedule rather than a rhythm. Read against the ledger, an
honest hour holds about three library-touching tasks. Planning by count
over-promises capacity roughly threefold, and the overflow lands on the human at
6am.

Everything above that budget is the **fill**: work costing zero review-minutes
(`notify`-tier work, slicing, witness authoring, backlog re-grading, deeper
verification of work that already passed). The fill is sized by the remaining
token allowance rather than by the human's hour, which is what lets the organism
spend its whole weekly budget without growing the review queue. **Research and
experiments are never fill** — they produce verdicts, and a verdict is the most
expensive review there is.

## What it consults, and what it owns

It owns **membership**, which is an act. Every *judgement* it uses — consequence
tier, review-minutes, readiness, difficulty — comes from the **sizing faculty**,
because `ORGANISM.md` makes faculties the opinion sinks and forbids a conductor
consulting a conductor. If a rule here starts needing to *judge* rather than
*select*, it belongs in the faculty.

## The constraints, and why each exists

| Constraint | Why |
|---|---|
| **Review-minute budget** | the human's hour is the binding resource; see above |
| **One member per *library* repo per shift** | concurrent members do not collide at dispatch (separate worktrees) — they collide at **merge**, because the first `/prm` moves `main` and invalidates the others' test and smoke evidence. Workspace, docs and organ repos are exempt: two docs changes in one shift cost nothing. Work concentrates in four repos (PyAutoFit 118/332 August records, PyAutoArray 98, PyAutoGalaxy 82, PyAutoLens 78), so effective parallelism is two or three, not six. |
| **One `Phase:` task per epic per batch** | epic phases are ordered, so two members could not run in parallel anyway — and this is what interleaves small pieces of long programmes with standalone work. A side task of the epic (no `Phase:`) is not counted and orders itself by `Blocked-by:` (ruling R5, M3.6b). Phases go in number order, except that a phase whose `Blocked-by:` waits for a later phase of its own epic is passed over until that one is done (`mark_later_phase_waits`) |
| **`Unattended: ready` only** | `needs-slicing` goes to the decomposition pass (`batch slice`); `never` never enters a batch |
| **Lane match** | a session detects its own lane and plans only that one |
| **No Lane, no unattended pick** | a backlog draft with no valid `Lane:` is excluded from every unattended plan (the default, and the watcher) and the plan says so; `--attended` reads it as `any`. A lane-less draft that needs the laptop, RAL or private data would otherwise reach a cloud worker (M2.3, `AUTONOMY.md` "M2 rulings — 2026-11-12") |
| **Empty queue, no dip** | an empty or absent `queue.md` stops an unattended shift's backlog dip; a brief's named tasks still run (M2.3) |
| **Not `looks-shipped`** | a draft the close-out guard (`intake looks-shipped`) flagged with strong evidence that its work already shipped waits until a human closes it or lists it in `PyAutoMind/looks_shipped_dismissed.md`; the flags are read from `PyAutoMind/looks_shipped.json` at plan time, so a dismissal takes effect at once. The 2026-11-05-am batch proposed two shipped drafts. |
| **Backpressure** | see below |
| **Brief scope** | under a shift brief, only its named tasks and the backlog its dip policy covers run; anything else is a dispatch outside the launch, which "What a batch launch is" forbids (`AUTONOMY.md`, 2026-11-03) |
| **Merge cap** | unattended `glance` merges stop at the brief's `merge-cap:`; each merge moves `main` and stales the next member's evidence, and the cap bounds what one unread shift can change |

Everything rejected says so, with its reason. A planner that silently drops work
teaches the human to distrust the number it reports.

## Backpressure ramps; it never deadlocks

Counted in **tasks awaiting review**, never in PRs — 94 of 332 August records
named two or more PRs, so a PR-count cap trips on a single healthy batch.

**Derived, not asked for.** The count is read from `PyAutoMind/active.md`: a
task counts when its row names an open PR (`library-pr:` / `workspace-pr:` —
the PR ledger, `PyAutoMind/REFERENCE.md` "The PR keys") or its `status:` says
`awaiting-merge` / `PR open` in words, which is how rows written before that
schema spelled it. `--awaiting-review <n>` still overrides, including `0` — a
human asserting the queue is empty outranks the derivation. Until 2026-09-03
the flag defaulted to `0` and nothing derived it, so every plan composed a
shift as though nothing were waiting: the one input that can SHRINK a batch
could only arrive by hand, and never did.

No `gh` call, here or anywhere in `plan`. `active.md` is the ledger and GitHub
is the truth about mergeability; a shift must be plannable offline
(`mind_post_cortex_epic.md`: no live PR state in Mind).

## The queue is the order

`PyAutoMind/queue.md` is the one file the human maintains by hand, and the only
statement of *importance* the planner has — everything else it reads is a
property of the work, not a preference about it. **Order is priority**: moving
an entry up *is* the act of prioritising it.

`plan` reads exactly three things, and nothing live:

1. `queue.md` — the `kind: prompt` entries, in file order;
2. the `draft/` backlog, graded through the sizing faculty;
3. the review-queue depth, derived from `active.md` as above.

A queued prompt outranks an unqueued one; among queued ones the file's order
wins; below the queue a declared `Priority:` comes first and cheapest review
second (M2.3, 2026-11-12 — cheapest-first let the cheapest review win and broke
ties by filename); at equal cost a draft whose `Verified:` stamp is at most 14
days old goes before one without. An unattended plan with an **empty or absent** `queue.md`
dips into no backlog at all: only a brief's named tasks run, and the plan and
the digest say so. `lifecycle.py check` (Mind) fails on a `kind: prompt` ref
that resolves to no draft or active prompt, so the list stays honest. A
queue entry written against `draft/…` still matches its prompt after it moves
to `active/` (matched on the basename), so an entry never silently loses its
priority. `retired`, `epic-slice` and `theme-sweep` entries are skipped rather
than resolved: resolving one is a decision (which phase? which chip?), and the
reader does not decide.

**A queued epic ledger queues its members** (PyAutoBrain#696). A `kind:
prompt` entry whose prompt is an epic ledger (`Epic:`, no `Phase:`, `Status:
campaign map`), or which `epics.md` lists as an epic's `- ledger:`, makes every
member of that epic count as queued at the ledger's rank (`queue_standing`, the
one test of "is this queued?"). So the backlog-reach ruling no longer keeps a
medium or multi-repo phase out. Every other gate still applies: phase order,
`human-required`, `Unattended:`, `Blocked-by:`, Witness, lane, repo holds and
budget. A queued phase or side task queues only itself. `batch plan` (text and
`--json` `queued_epics`), `brief --check` and the digest give one line per
queued epic: what it takes, or why nothing (its next phase and each member's
gate, or "no draft prompt" — file it from the epic's Continue prompt in an
attended chat).

`plan` also reports what the **previous slot carried**: the members its
`outcomes:` block marks `carried` are read first, because they are already
costing the human review-minutes in the slot being planned and a batch composed
as though they were not is over-sold by exactly that much.

- clear → the full budget;
- above half the cap → the review-bearing half is **halved** (the fill is not:
  it does not touch the queue);
- at the cap → the batch is **fill only**: zero-cost work still composes, and
  the human still dispatches it.

Backpressure is about review-queue **depth**, never about timing — timing is the
human's, declared as `review-at:` at dispatch, and if they do not come back
nothing new is dispatched at all. (The **floor** — a fill-only batch that
dispatched whether or not the human turned up — was **closed 2026-08-31** and
never built.) An **empty fill-only batch is a finding, not a deadlock** — it
means nothing in the backlog costs zero review-minutes, which is exactly what
the `notify` tier and the `Witness:` field exist to change, and the decision
says so in those words.

## Lane detection

`local-dev` or `web-github`, probed from the environment rather than declared,
and from the signal the organism already uses: a remote session has no `gh`
(measured; `skills/GITHUB_ACCESS.md`). No flag and no environment variable
decides it — a session that could lie about where it is could plan `local-dev`
work it cannot run. A session reports the other lane's ready count rather than
hiding it, by resource: *"4 laptop-lane task(s) are ready (3 ral, 1 local-dev) — run
`batch plan` from the laptop."* A task's `Lane:` is `any`, `local-dev`, or one
of the resource lanes `ral` / `gpu` / `wsl-data`, each of which implies
`local-dev` (`lane_is_local` in the sizing faculty is the one test). A draft
with **no** valid `Lane:` fails closed in an unattended plan
(`lane_absent_why`) and reads as `any` only under `batch plan --attended`;
intake refuses to file a draft whose lane is neither declared (`Lane:` header
or `--lane`) nor inferred.

## The premise check (`premise`) — before a run is spent

In the first live shift that worked (2026-11-06-pm), 2 of 3 dispatched tasks
were obsolete on `main`: one named a harness deleted five weeks earlier, the
other a smoke-cap overrun the timing record had not shown for days. The
close-out guard (`looks-shipped`) looks for work that *arrived*; it cannot see
a premise that has *gone away*. `batch premise <draft>` can (PyAutoBrain#608,
programme M1.3, `_premise.py`):

- On a fresh `main` of every repo the draft names (`git fetch`; `--no-fetch`
  reads the cached ref; `--at <ISO>` replays main as it stood), it checks the
  backticked paths and `name()` functions the draft names, reads the state of
  its `Repo#N` issues and PRs (`--offline` skips `gh`), and compares a title
  that claims a smoke duration with the Heart's timing record
  (`timings/scripts/<repo>.jsonl`, decisive only when fresh).
- It returns **`ok | obsolete | unknown`** with evidence: `obsolete` when the
  timing record contradicts the title, a file or function the title or
  `Witness:` names is gone (the deleting commit is the evidence), or every
  named path is gone; renames and newly-gitignored paths are *moved*, not
  gone, and a path with no history is work to create, never evidence. A
  path or function counts as gone only if it was removed after the draft's
  `Filed:` date (else `Issued:`, else the last 180 days), and a function only
  if no library or organ checkout still defines it. For a bug it also
  prints what a worker must reproduce. Exit 1 on `obsolete` only: a check
  that crashes prints `unknown (check failed: …)` and exits 0.
- `--write-verified` stamps `Verified: <date> <sha> (<repo>)` on an `ok`
  draft — inside a shift as a `set-header` ledger op the orchestrator
  commits (one Mind writer), outside one in place, uncommitted. A stamp for
  a draft that has left `main` since is skipped with a note, never raised.
- It is the **first step of every dispatched worker** (`worker_template.md`):
  on `obsolete` the worker writes its proof packet and an `obsolete <why>`
  `.done`, and stops; the digest shows it as `obsolete (premise check): <why>`.
  On `unknown` it goes on and says so in its proof packet. And it runs at
  **brief time**: `batch brief --check` adds a warning for each named task
  whose premise is obsolete (`--no-premise` skips the leg).

Mechanical by design — git reads and at most a few `gh api` calls, no LLM.
Replayed on the two obsolete tasks above it returns `obsolete` for both
(`tests/test_premise_check.py`).

## It proposes; the human launches

`AUTONOMY.md` ("What a batch launch is") defines a batch dispatch as **one
launch**: membership fixed at approval, the grant expiring with the shift — the
interval from dispatch to the `review-at:` the human states at dispatch — the
terms written into `PyAutoMind/batches/<date>-<am|pm>.md`, and the human
performing the dispatch. A scheduler may build the review packet and wake a
session; the act that starts work on the approved list is the human's. That is
the line that keeps "never ambient" true — the schedule carries the *timing*,
never the *authority*. A shift brief written with `review-at:` is that act in
writing (2026-11-03): the human dispatches by writing it, and its scope is the
whole grant (`AUTONOMY.md`, "Shift briefs and unattended `glance`").

`batch brief --new <YYYY-MM-DD-am|pm[2-9]> --review-at <ISO>` composes that writing:
a skeleton brief whose `goals:` are `PyAutoMind/goals.md`'s, in order, with
`backlog: scoped` to their `epics:`/`tags:` (else `scoped` by `tiers: notify,
glance`, M3.6b), plus the epics of `queue.md`'s queued ledgers, `merge-cap: 0`,
and `lanes:` with a `ral-allowance:` of 2 packets, partition `ral`, 64
cpu-hours and 0 gpu-hours (PyAutoBrain#696; edit either per shift; `gpu-hours`
is optional, absent means 0, and the shared packet ledger counts all three —
`agents/physiology/_ral_packet.py`, phase 5). It prints to stdout (`--out FILE` writes it) and never writes a
record into `batches/` — saving it there is the human's dispatch.
`goals.md` is written by the human alone (by hand or in chat), so every goal
is copied as their word; `--new` also prints on stderr how the goals changed
since the newest brief. `brief --check` warns when `goals.md`'s goal 1 is
missing from a brief (PyAutoMind#565; readers in `_steer.py`).

**Queued standalone prompts are named tasks (shift-reliability 1b,
PyAutoBrain#799; ruling R1, "name them in the brief").** `brief --new` writes
every queued standalone prompt (any `queue.md` entry that is not an epic
ledger) into `tasks:` by name, in queue order and whatever its consequence
tier, ahead of the heart-green picks (`queued_task_fates`). The `scoped:` tier
dip is not widened and `_brief._scoped_match` is unchanged, so an older brief
keeps exactly its grant. A named task skips the shift's dip gates, so
`--new` applies them itself and leaves a queued prompt out, naming why, when
it has a `Gate:` line, `Autonomy: human-required`, `Unattended: never` or
`needs-slicing` or an unknown `Unattended:` value, an open `Blocked-by:`, a
done or looks-shipped status, a phase that is not next, a self-organ target,
no `Witness:`, no `Lane:`, or a lane the brief does not grant. It prints one
fate line per queue entry on stderr: taken, or the reason and a one-line fix
(`fix_for`, e.g. "add lane wsl-data to the brief's lanes:").

The sizing faculty closes two gaps for every planner, not only `--new`: an
unknown `Unattended:` value (`no`, `needs-decision`) grades `never`, never the
derived grade, and a `Gate:` header line (above the first `## ` heading;
`Gate: none` is no gate) keeps a draft out of every pool (`pool_gate`). A
`Blocked-by:` whose every reference is a Mind prompt path stops blocking once
each named prompt has completed: none of that file name is left in `draft/`
or `active/`, and the newest Mind commit that deleted `active/<name>` also
added a `complete/` record — the lifecycle's own act, read from local git
(`_sizing.resolve_blocked_by`; kept visible as `blocked_by_resolved`). A
record merely mentioning the name (a never-filed next phase) is not
completion. Any other `Blocked-by:` (an issue, a release, a human
decision) still blocks.

**`lanes:` are what the host has (shift-reliability 1c, PyAutoBrain#801).**
`brief --new` writes `any local-dev ral`, plus `wsl-data` on WSL with the
Windows data mount (`/mnt/c/Users`) and `gpu` only when `nvidia-smi -L` lists
a GPU (`host_lanes`), so a laptop shift admits the `Lane: wsl-data` phases the
human queued (incident 5). `ral` stays in by default: its launch probe is a
warning only. `--lanes "<lanes>"` writes exactly those lanes instead, and
`ral-allowance:` is written only beside a granted `ral`. `--new` prints the
lanes and their source on stderr, and the same lanes feed its queue fates and
the keep-Heart-green lane. `PYAUTO_HOST_PROBE=off` skips the probes (the test
suite sets it). `brief --check` notes the brief's `lanes:`, and a queued epic
with a next-phase member refused for its lane gets the fix "add lane
<lane> to the brief's lanes:" on its fate line (`admit_lanes`).

**`brief --check` gives every queue entry's fate and a forecast.** One note
per `queue.md` entry: taken this shift, or the watcher's own reason (a claim,
a gate, a queued epic's line, `active/`, no prompt) and a one-line fix; a
queued prompt the dip leaves out also says what would still stop it were it
named (`queue_fates`). Then `startable_forecast`: the plan's members plus the
tasks held only by a member's library, times the watcher's measured median
finished-worker spend (`_orchestrator.worker_token_estimate`, the figure the
spawn reservation uses), against `token-budget:`. Under half the budget it
warns "likely to close early" (incident 12: a 10M budget closed with ~2M
spent); with no measured spend it says so. `--json` carries `queue_fates` and
`forecast`.

**`brief --check` reports goal reach and an Unblock before Go table
(PyAutoBrain#852, `_unblock.py`).** Shifts 2026-12-08-pm and 2026-12-10-pm led
with a goal no draft could serve, and ten rulings sat open for two weeks; the
check said neither. For each goal but the maintenance goal it now counts the
drafts that serve it: those in its `epics:` or `tags:`, or, with neither, those
whose target or repos name a repo the goal names AND whose title or file name
holds another of its words (stopwords such as "fix", "bugs" and "orchestrator"
do not count; a word in the body does not). A goal with nothing startable gets
a `brief.goals:` warning that says why: no draft, all drafts held, or none can
start. Then a Markdown table, after the notes: one row per blocker only the
human can clear, sorted by drafts held, then age. The rows are an open ruling
(one per Q-id, aged from its `- asked:`), a claim grouped by slug (the drafts
the check's claim gate holds for it, one holder per draft, aged from
`- issued:`), and a queued epic with no draft for its next phase. A claim
whose `status:` says `awaiting-merge` or `awaiting-review` anywhere is a `/prm`
row naming its PRs (any PR URL in the claim, from `library-pr:` or
`workspace-pr:`). A PR marked merged on its own line is left out; with no PR
left it is a plain claim row. Each row gives the drafts and queue entries it
holds and the action that clears it. Cells escape `|`, and a long status is
cut short.
Reporting only: `ok`, `errors` and the exit code are the same without it, and
if it fails the check keeps its verdict and adds an `unblock: … not computed`
note. Offline: the inbox and claims are read from Mind's local `origin/main`.
`--json` carries `goal_reach` and `unblock`.

**The launch preflight (M3.6a, PyAutoBrain#659).** With `--out`, `brief --new`
first makes the shift issue: one `gh issue create` on the Mind's `origin` repo
(`create_shift_issue`), written as `- issue: <url>`. It runs in the launch
chat, never in the watcher (AUTONOMY.md, the 2026-11-17 exception to "The
Brain reads no network"). A file that already names an `issue:` keeps it, so
a re-run never makes a second; `--issue <url>` names one by hand;
`PYAUTO_BRIEF_ISSUE=off` skips it. The issue is made last, just before the
write: if `gh` fails, no brief is written (exit 1), and if the write fails
after it, the URL is printed to re-run with `--issue <url>`.

**The RAL probe (2026-11-22).** For a live brief whose `lanes:` include `ral`,
`brief --check` runs one `ssh -o BatchMode=yes <host> true` (`_ral.py`) and
warns when unattended key auth fails — shift 2026-11-20-am granted `ral` and
its worker parked on "Too many authentication failures". A warning, never a
refusal; launch chat only, never the watcher. The host is
`PYAUTO_RAL_SSH_HOST`, else the "SSH alias" in the Mind's
`policy/hpc_ral.md`; `PYAUTO_RAL_PROBE=off` skips it.

**Workers get keychain's ssh agent (PyAutoBrain#798, ruling R7).** The watcher
runs as a systemd user unit, and a daemon spare keeps the daemon-starter's
env, so a worker had no `SSH_AUTH_SOCK` and could not use the
passphrase-protected key. `shift_env` and `worker_env` now add
`SSH_AUTH_SOCK` from `~/.keychain/<hostname>-sh` (`_ssh_agent.py`), read on
every call because the path changes each boot, and only when it names a live
socket. It is a socket path, not a secret. The RAL probe runs ssh with that
same env (the chat's own socket dropped), so its warning is true for workers.
**Boot limit:** after a reboot, workers cannot reach RAL until an interactive
terminal has run keychain and the passphrase was typed; the probe then says
"keychain has not been unlocked since boot". The human's own step (R7 option
4; agents never edit SSH config): add `BatchMode yes`,
`KbdInteractiveAuthentication no` and `PasswordAuthentication no` to the
`jump_finan` Host block in `~/.ssh/config`, so a missing agent fails fast with
`Permission denied (publickey)` instead of "Too many authentication failures".
`brief --check` then adds what only a launch needs (`_brief.launch_errors`,
`login_findings`): a live brief (not `shadow: yes`) without a GitHub issue URL
is refused (`issue: missing — …`), and so is a CLI login that has expired
("login: CLI login expired: run `claude /login`") or that expires before
`review-at:`. The login is read by `_login.probe`: `claude auth status
--json` (`loggedIn`, `loginExpiresAt`), no model call; a probe that cannot
tell only warns, and `PYAUTO_LOGIN_PROBE=off` skips it. `_brief.check` itself
is unchanged: the watcher's open-brief gate does not require `issue:`.

## The keep-Heart-green lane (`_green.py`, PyAutoBrain#625)

The human, 2026-11-13: "having the autonomous agent constantly trying to
ensure its green (without having it be overly eager doing releases)". So
`brief --new` reads Heart's release verdict first: the local
`pyauto-heart readiness --json` (it carries per-repo keys), else the published
feed, under `heart_feed.py`'s 6 h rule (a fresher feed wins over an over-age
snapshot). It runs at brief time, never in the watcher's tick, whose network
surface does not grow.

Every RED, YELLOW and STALE reason is sorted by the `RULES` table in
`_green.py` (first match wins; Heart's `repository_reasons` key wins over the
text; no match is `human-only`, fail closed):

| Class | Examples | The lane |
|---|---|---|
| `fixable-dev` | red CI on `main`, a failing workspace script, a red unit test, a yanked or unparseable floor, URL lint, Lifecycle Drift | files a maintenance draft (through the 14.2 writer); picks only on opt-in |
| `local-checkout` | behind, dirty, on a branch, worktree drift, every manifest-drift leg (they read the checkouts on disk, other sessions' worktrees included; `MANIFEST_FIXABLE` allowlists a leg that judges `main`) | reports only: another session's work may be in progress |
| `release-scope` | release integrate failed, install check F, rehearsal stale, a floor above the newest release | reports, and names the human's release action |
| `human-only` | open PR, quarantine doctrine, parked scripts, timing, credentials | reports |

For `fixable-dev` it dedupes on a key (`ci:<repo>`, `script:<path>` …):
a prompt in `draft/`/`active/` carrying the key (`Source-key:`,
`<!-- maint-key: <key> -->`, or the old `<!-- heart-key: <key> -->`), quoting
the reason or naming the script, a `queue.md` line, or the state file
(`<orchestrator home>/maintain.json`: a key it filed is not re-filed while
Heart keeps listing it; a fresh, valid, non-STALE read without the reason
clears the row, so a later recurrence files again). It files at most
`--green-cap` (3) new drafts per brief, red first, through the maintenance
writer (Phase 14.2, below — one filing path): `draft/maintenance/<target>/maint_<key>.md`,
`Consequence: judge`, `Unattended: ready` unless it needs RAL or a human (M1).

**Where it writes.** Modes are `--green off|report|file|pick` (or
`$PYAUTO_HEART_GREEN`); the default is `file`. It writes drafts and its state
only when `brief --new` has `--out` (a stdout preview writes nothing) and
`--mind` names a Mind that is not the canonical shared checkout — a temp
worktree on `origin/main`, committed and pushed from there. Otherwise it
reports what it would file and says why. `pick` is the human's opt-in: a filed
or existing `draft/` prompt whose `Lane:` the brief allows and that sizing
grades `Unattended: ready` (since 14.2 never a freshly filed Heart draft,
which is judge) becomes a named task under a last `heart-green`
goal. An active quarantine's bug task is picked only when a prompt carries the
lane's key mark or has the entry's bug ref as its `Issue:`; it is never filed.
The record gets a `## Heart` section: reasons by class, filed, picked, and what
needs the human. `batch green` is the same lane alone, `report` by default.

It never releases, rehearses, dispatches a workflow, forces, touches a
freeze, writes `queue.md`, edits another prompt, or quarantines (it may
propose one). `_green.py` imports no process or network module itself (the
writer, loaded lazily, reads no network and the lane never asks it to run
git); the tests pin that and record every process a full brief run starts.

## Heart incidents (`_incidents.py`, PyAutoBrain#923)

A record of each failure Heart was RED for, kept across shifts: one row per
incident in PyAutoMind's `batches/incidents/incidents.jsonl`, with a readable
`incidents.md` beside it. The recovery pass below writes it. `pyauto-brain batch incidents [--json]` lists the record, and `--replay
<reading.json>` prints what a saved reading would do. Neither writes.

- **Which failure.** The key is the script or check plus its error, with
  versions, numbers, times, paths and line numbers removed. Heart's sentence is
  never the key. An error that says nothing (`exit status 1`) identifies its own
  check only and never joins two checks, even when both failed in the same
  runner code.
- **What one incident holds.** Failures of one run and project family with the
  same error. Two weaker clues also open one, marked `probable` on its `opened`
  line: timeouts that hung in one library call, and pinned numbers that moved.
  `split` takes failures out into a linked incident.
- **Joining later.** Only a new check with the same error, reported as `joined`,
  and never once a repair is recorded, awaits validation or a check waits for a
  human: a linked incident opens instead. A held check that fails with another
  error also opens one, and counts against the first.
- **Stages.** `STAGES` lists every allowed move; any other raises. `recurring`
  (back within 30 days) and `escalated` are marks, not stages. A repair already
  under way is linked with its owner (`record_fixes`) and moves straight to
  `pr-open`.
- **Closing: `verified`.** One rule (`_weigh`): take the newest evidence against
  the failure, from the record, every attempt of every run given and the
  reading, then require a pass that started strictly later. Evidence against it
  without an id or a time refuses. The pass must be in every workflow Heart
  cites (else in one where it failed), contain every fix recorded now, and list
  the check as `passed` in `checks`. A run's success is enough only for a bare
  red workflow. A checkout failure needs a newer full reading from the same
  machine. A stale, partial, pending or unobserved reading closes nothing.
- **Closing: `retired`.** For what no run can answer, such as a deleted script.
  Needs a person's name (`retired_by`) and a reason. It is not a recovery: no
  `resolved_at`, and a later failure is linked, not called a return. A check the
  passing run did not run is shown as needing a human until then.
- **Coming back.** A verified failure that returns is a new incident linked by
  `episode_of`.
- **Names.** CI says `x_workspace_test` where a release run says `x_test`; both
  become the second, for scripts only. An install check includes its package
  index (`verify_install:testpypi:F`) where Heart's reason gives it.
- **What it cannot read** is reported: a row stays as it is, and a reading
  without `reasons_detail` (an older feed) opens and closes nothing.
- **Observe against fresh `main`, then commit at once.** The writer
  replaces a row whole, so `ops` takes the record's text as it is on main now and
  raises, returning nothing, if a row changed since it was read or is not valid.
  Give a re-run attempt its own start as `created_at`, and give every run you
  know of, not only the passing one.

An incident is not an acknowledgement: it changes no permission, `heart-ack`,
RED override or release gate.

### First-pass diagnosis (`_diagnose.py`, PyAutoBrain#926)

`pyauto-brain batch incidents --diagnose` reads the evidence behind Heart's
published RED and says, for each incident, what failed, what changed, who should
look first and whether a repair is under way. It prints only: no record, dispatch
or re-run. `--json` prints the evidence too, and `--diagnose --reading <file>`
repeats a diagnosis from that output, offline.
The recovery pass runs the same two halves.

- **Two halves.** `_diagnose_gather.py` alone reads GitHub and the Mind's prompts:
  at most 240 calls, 8 at once, none started after 300 s, so about 7 minutes at
  worst and 1 usually. `_diagnose.py` is pure. Everything that could not be read,
  or was read in part, is listed as `unread` with its reason, and exit code 1.
- **`established` needs a proof, which is printed.** Only three exist: a laptop
  checkout behind origin, a cited run that a newer pass replaced, and one commit
  that failed and later passed with the same packages. The last proves that the
  check can do both, not why. **Only a proof moves an incident on.**
- **A PR is only ever a suspect**, listed with what was seen ("changed the file
  where the error was raised"); that does not show it caused the error. `probable`
  is for a package alone: its version changed, the error says a name of it is gone,
  the check passed in the last passing run, nothing relevant is unread and, if
  other packages changed, the whole traceback is our code or that package's. It stays at `diagnosing`.
- **Every change in the window is in `--json`**, ranked by its best clue, never by a
  sum; `=` marks a tie. The text lists those with a clue and counts the others.
- **A run that tested nothing is no pass** (Workspace Smoke skips when nothing
  moved): the full run it names is read instead, or it is `unread`.
- **Class and owner are guesses** unless a proof gives them. Where a library
  raises on purpose, the class is blank and both sides are named.
- **Unit tests** are never confirmed as passed: a pytest log does not name the
  tests that passed. Such an incident waits for other evidence.
- **Repairs** are `known` when they name the failing check or run and came
  after it, `possible` (three at most) for a shared file or distinctive name.
  They never affect the cause. A fix that was reverted may still be reported as
  contained in a run, unless a merged PR says `Reverts #<number>`; if that search
  fails, no run is said to contain the fix.
- `fields` is what `move` accepts, with a probable cause marked as such.

### The recovery pass (`_recovery.py`, PyAutoBrain#932)

`brief --new` runs it for every kind of brief, whatever the shares, after the
keep-Heart-green lane and before the tasks are allocated. The brief ends with its
`## Recovery` section, which is also printed. `pyauto-brain batch recovery` runs it
alone (`/shift --recovery`): no brief, issue or launch. The watcher never runs it.

- **Every RED reason gets an owner and a next step**, even with no diagnosis: then
  the owner is the repository holding the failing check, and the gap is said.
- **Which Heart.** The choice the launch check makes (`_green.local_or_feed`): the
  laptop's reading if it is at most 6 h old, else the fresher of it and the published
  `board.json`. It says when the published one was not read. GREEN with nothing open
  costs that one read. When the laptop's reading was chosen and an open incident needs the
  published feed, that is read too, once: it speaks for the incidents seen only there, and
  for closing (below). The headline gives each place read, and marks a reading over 6 h old.
  A reason without an id is shown but cannot be recorded.
- **What it writes:** the record and its page, drafts (`Source-key: incident:<id>`)
  and questions. Only with `--out` or `--write`, and only into a linked Mind worktree
  that is not behind `origin/main` and has no uncommitted record. `--shadow --out` writes
  them too, as the maintenance writer does. Otherwise it says what it would do.
- **Who owns it**, first match: a pull request that names the failure, by an owner,
  member or collaborator; a Mind task that names it; a prompt that exists for the
  keep-Heart-green lane's key; the diagnosis. The first three get no second draft. A
  prompt generated for another reason, such as a slow test, never counts.
- **A failure that the keep-Heart-green lane or the maintenance writer can file** (class
  `fixable-dev`) never gets an incident draft, whatever the lane's mode or cap: those
  are tasks a shift runs unattended, and an incident's is not. That is judged by the
  incident's RED reasons, and by each failing check that Heart also gives as a finding
  of its own, such as a script in the YELLOW workspace validation line. One task is
  enough: the section names it, with the checks it does not cover, and names an incident
  draft it replaces as ready to close. Otherwise the section says what the lane did and
  what comes next. The tasks, tiers, budgets and other drafts of a brief are the same
  with and without the pass.
- **An incident's draft holds nothing until it is started.** Once it is in `active/`, or
  `active.md` claims it, the lane and the writer file and name nothing for the checks
  its incident records (`_maintain_write.held_checks`).
- **Drafts:** 3 filed per compose, those with a question first; a refused one does not
  count. One per incident, and a failure that returns reuses the draft of its last time
  while that is still there. None for a laptop checkout, for stale evidence, from a
  stale reading, or when the open pull requests could not be read. Homeostasis never
  names them by itself: a human does.
- **Questions**, in `questions.md`, `gate: heart-incident-<id>-<failures>-<hash>`. While
  one is open or deferred no other is added, and the section says how the failures have
  grown. Another comes only after an answer or a drop, and only if they changed since.
- **Closing** is `move(…, "verified")` only: Heart no longer lists it, in a reading from
  a place that saw it (laptop or published feed), nothing is unread or stale, and a
  named later run passed. A failure that no run tests (a checkout, a dependency floor)
  needs a clear reading from every place that saw it, in the same pass; one that is
  missing is named. The runs an open incident cites are read again for this. A draft
  that is then still open is named as ready to close, and is not closed.
- **The record on main.** Main is fetched before the pass and again at the write, 30 s
  at most each. If a row changed between them the pass is redone once, then reported and
  not written. Every op is checked before any is applied.
- **Counted:** each cause once, by its kind of next step (`KINDS` in `_recovery.py`): for
  example "3 questions, 2 repairs to merge, 9 tasks to name, 4 claimed".
  An incident whose task edits PyAutoMind counts as "task for a chat" and is never
  to be named: no shift can finish it (PyAutoBrain#942).
- **Fixed, not confirmed.** Once every recorded fix is merged the incident is
  `awaiting-validation`. The section then says which check must pass, in which workflow,
  with which fixes and commits (`validation`), and who or what starts that run. No single
  command starts a release rehearsal or a repository's CI, so none is given, and the pass
  itself never starts a run or waits for one. Why
  the incident is still open is noted as a `still open` line when it changes: a run in
  progress, a skipped check, a pass without the fix, stale or unread evidence.
- **Once closed,** a `recovered` line records what else ended in the same pass, what Heart
  still listed as RED and Heart's own verdict. `first_seen` is when Heart's log first shows
  the reason RED, unless another incident had the same reason since then.
- **No text says that the human is not needed.** The records cannot show it. The `Record` line
  gives what they hold, with the time of the pass: the `status:` under which `active.md` lists the
  task (its own block only, never a mention in another), or that this brief names the task, and
  that a launch is not recorded there. A shadow or preview brief stores no pick. The line also
  gives the failing checks that no task names with their project, or says that this is not on
  record. For a claimed task and one that this brief names, the step points to that line and says
  that whether it waits for the human is not judged.
- **A merged repair** waits for a run. The nightly release starts only when a release repository
  has changed, so a `/release` rehearsal is the sure way to confirm one.
- **The next step** of each open incident is stored on it as `next`: the `Next` line of this
  section, its `Record` line, its kind, the task, the time of the pass, and what the runs since the
  merge say of the repair. `incidents.md` and the Homeostasis page show those with their time and
  work out none of their own. After 24 h they are out of date.
- **"Did not hold"** is said only when a run that has the repair lists the check as failed. A
  cancelled run leaves the repair unconfirmed. A passing run that no longer lists the check settles
  nothing, so the human is asked.
- **In words** (PyAutoBrain#942): a checkout's stored check is a key (`lib_behind:alpha@laptop`). A person
  sees Heart's sentence and the machine, "alpha: 3 commit(s) behind origin (laptop)"
  (`_incidents.shown`), with the newest reading's count, in the brief, the digest, `incidents.md` and `batch incidents`.
- **Shown:** ten incidents, then a count. `batch recovery --json` lists them all.
- **A failure of the pass** is said in the section and never stops the brief.

An incident, a question or this section is never a `heart-ack:`, and `brief --check`
reads none of them. The digest repeats the rows with each incident's stage now, from
the local `origin/main` of the record, without Heart or the network.

## Hygiene ledger keys (Phase 14.0, PyAutoBrain#735)

The Brain board publishes `hygiene_ledger.jsonl` beside its board.json (spec in
`board/AGENTS.md`): one line per UTC day with each hygiene row's count, status,
`not_scanned` repos and per-finding keys `<mode>:<repo>:<file>:<reference>`,
never a line number, so a key survives line drift. Keyed modes: `refs`,
`docstrings`, `escapes` (both per file), `optdeps`, `extras`
(`extras:::<dependency>`), and since M4 `crlf`/`artifacts`
(`<mode>:<repo>:<path>`), `config` (ref: the key path or `orphan`) and `tokens`
(ref: a budget id; the number is evidence), and since M6 `docs` (ref: the
rst entry's `<module>.<Name>`; its line is evidence);
`board/_hygiene_ledger.finding_key` defines each.
**14.5's hygiene source reads these keys (below), and never files or clears
keys from a partial or unkeyed mode**: a mode whose status is `partial`,
`unscanned`, `error` or `deferred`, that has `not_scanned` or `absent_repos`
(references into a declared repo that was not present), or that is
listed in `unkeyed` (non-clean with no keys) proves nothing is fixed
(`_hygiene_ledger.mode_complete` is the test). The laptop and the cloud scan the
same declared set (`workspace` + `howto` from the body map).

## Maintenance findings (`_maintain.py`, Phase 14.1, PyAutoBrain#731)

`batch maintain --dry-run [--sources census,monitoring,release,hygiene,timing,noise] [--json]`
lists what needs fixing on `main` as one `Finding` shape — `key`, `source`,
`repo`, `paths`, `summary`, `witness`, `tier_floor`, `lane`, `evidence`,
`stale`. `--dry-run` writes nothing; `--file` hands the findings to the 14.2
writer (below). It is run by hand, and later by the 14.3 filing step;
the watcher's tick never calls it.

| Source | Read from | Key | Tier floor |
|---|---|---|---|
| `census` | ONE whole source, the fresher: Heart's local `no_run_census.json`, or the board's census rows (its `no_run_census` monitoring rows are the complete set; `performance.no_run` is a capped subset). Never merged — a stale local file must not resurrect entries the board has dropped | `no_run:<repo>/<entry>` | glance only for a SLOW row with structured evidence of a pass (`passed: true`, numeric `seconds`/`measured_s` ≤ numeric `cap_s`); free text is never parsed for seconds, NEEDS_FIX is never glance, and a reason naming OOM, SIGKILL, killed or a timeout forces judge |
| `monitoring` | the published Heart `board.json`, `monitoring.findings` (red and yellow only) | the Heart `id` with its `run_id`/`run_url` discriminator dropped; CI rows (and an un-namespaced `<repo>:ci`) become `ci:<repo>[:<workflow>]` | glance only for an organ's own workflow red on its head commit that is not a release-execution workflow; judge otherwise |
| `release` | `_green.read_heart` + `_green.classify` (unchanged); only `fixable-dev`, never `stale` reasons | `_green`'s key; organ lines `<Organ>/workflows/<name>: failure`, which no `_green` rule matches, become `ci:<Organ>:<name>` | judge (the verdict carries no `on_head`; the monitoring row for the same key, read first, does) |

Glance-eligible organs come from the body map: `category: organ`, minus a repo
that ships a `package:`, the Brain itself (`organ: Brain`) and the readiness
oracle this lane reads (the policy's `board: heart_board`, the surface
`heart_feed.py` reads). When unsure, judge. **14.2 must
raise a census finding's tier when its diff touches anything other than
`no_run.yaml`.**

The same defect has one key whichever source reports it: findings are deduped
by key (census, then monitoring, then release), and a repo-level `ci:<repo>`
gives way to any `ci:<repo>:<workflow>`. Left out: `worktree_drift` and
`repo_state` (local checkout state belongs to Gut and `/repo_cleanup`),
`release` (the release adapter reads the verdict: one filing path), open PRs,
the timing families (`smoke_timings`, `unit_test_timing`, `ci_timing`, script
and import timings — Heart-flagged rows only, in slice 14.5), `grey`/`stale`
rows (missing evidence is a collector refresh, not a fix) and `:coverage`
roll-ups. Each witness: census, the entry is gone from `no_run.yaml` and the
script passes under the smoke cap; monitoring, the key is absent or green on a
fresh board read; release, a fresh verdict no longer lists the reason.

**A failed read never looks like all-clear.** Every requested source reports
`ok`, `stale` (over the 6 h rule, or a `stale` verdict; a `grey` verdict is
unread) and `partial` (the census read only the local file because the board
could not be read; its `why` says so), and each finding reports `stale` (also
a row Heart marks `fresh: false`). The command exits 3 when any requested
source was not read. **14.2 must never file from, or clear keys for, an unread
or stale source, and never clear keys from a partial one.** `--board-json`,
`--census-json`, `--heart-json`, `--hygiene-json` and `--at` replay saved
documents.

### The hygiene and timing sources (Phase 14.5, PyAutoBrain#739)

Both are in the default `--sources` and in the 14.3 brief's `sources:`.

| Source | Read from | Key | Tier floor |
|---|---|---|---|
| `hygiene` | the latest day's line of the published `hygiene_ledger.jsonl` beside the Brain board's board.json (the policy's `board: boards: brain` on the Pages base the Heart feed URL derives; `--hygiene-json FILE` replays a saved ledger or line) | the ledger's own keys, unchanged: `refs:<repo>:<file>:<ref>`, `docstrings:<repo>:<file>:adjacent-docstrings`, `escapes:<repo>:<file>:latex-escapes`, `optdeps:<workspace>:<script>:<dep>`, `extras:::<dep>`, `crlf:<repo>:<path>`, `artifacts:<repo>:<path>`, `config:<repo>:config/<file>:<keypath\|orphan>`, `tokens:<repo>:<file>:<budget id>`, `docs:<repo>:docs/api/<f>.rst:<module>.<Name>`, `deps:<repo>:pyproject.toml:<package>` | glance for refs, docstrings, escapes and crlf (a text or line-ending fix in the one file the key names; touching anything else raises it to judge) and docs (an rst entry fix, glance only while the diff is `docs/` only — `pyauto-brain docs-scope` refuses a `docs:` task whose PR touches anything else, in the watcher's glance/notify close-out and in `/prm`'s tiered merge); judge for optdeps and extras (dependencies), artifacts (removes a tracked file), config (changes what a workspace configures), tokens (moves agent-file text) and deps (bumps one cap in one PR after re-checking `caps.json`; the library's own CI on the PR head is the proof; never an exempt pin or another package) |
| `timing` | the Heart board: `performance.gates`, `scripts` and `unit` rows whose `state` is warn, slowed or red (and the `slowed` lists), and the red/yellow `ci_timing`, `smoke_timings` and `unit_test_timing` monitoring rows (since M3b also `script_timing`, `workspace_testmode_timing` and `import_time`), plus `performance.over_budget` (M3b) — never `hygiene ci`'s raw ranking | `timing:gate:<repo>:<workflow>`, `timing:script:<repo>:<entry>`, `timing:unit:<repo>:<nodeid>` (run id and `/<py>` suffix dropped: one key per gate, script or test); `slow:<unit\|gate\|script>:<repo>:<file\|workflow\|entry>` and `timing:import:<repo>:<pkg>` (M3b) | judge always |

- **Unkeyed modes are listed.** The maintenance brief's `### Unkeyed hygiene
  modes (N)` lists every mode of the read ledger line that is not keyed and
  not clean (`noise`, `perf`, `tidy`, `packaging`), with its
  count, status and why it has no keys (`_maintain.HYGIENE_UNKEYED_WHY`), so
  such a mode never just vanishes from the brief; none is ever filed.
- **Per-mode gating.** Each hygiene mode is its own source,
  `hygiene:<mode>`, with its own read: `partial` (never filed, never cleared;
  findings listed with `*`) when the mode's status is partial, unscanned,
  error or deferred, it is `unkeyed`, or it has `not_scanned` or
  `absent_repos` (`_hygiene_ledger.mode_complete`). The writer's state rows
  carry the per-mode source, so a complete mode clears its keys (an empty
  complete mode clears them all) while a partial one clears none, and a mode
  missing from the day clears nothing.
- **Unread, not all-clear.** An unpublished (404), unreadable, empty or
  malformed ledger, or one whose latest day is over 48 h old (a daily
  ledger, so not the 6 h rule) or in the future, is unread: exit 3.
- **Failures are never slowdowns.** A flagged row Heart's monitoring walker
  reached under `failures`, `failing_scripts` or `events`, or with a non-zero
  `exit_code`, `ok: false`, a timeout or hang `kind`, a failing conclusion
  or status, or a summary saying it timed out, is a failure. A smoke script
  failure is filed as `smoke:<repo>:<entry>` (judge; "fix the failing or
  timed-out smoke script, reproduce first"; witness: the script passes under
  the smoke cap on a fresh run), never a `timing:` key. A gate is a slowdown
  only on `state` warn/slowed, or a red with duration evidence (ratio or
  delta) and no failing conclusion. A failing gate is the monitoring
  `ci_status` rows' to file when one in a known status (red, yellow or green)
  lists its `ci:<repo>:<workflow>` key or the repo-level `ci:<repo>`; a grey,
  stale or `na` row decides nothing. When none does, it is filed here under that `ci:` key (judge, lane
  `any`, monitoring's witness, a gate-failure re-check: re-read with `--sources
  timing,monitoring`, then reproduce from the failing run's log; M8,
  PyAutoBrain#772).
- **Escapes.** The glance floor holds only while every changed string is a
  docstring or a comment; a change to any other string literal (a plot
  label, a format string, a regex) changes runtime output and raises the
  tier to judge. The prompt body says so.
- **Timing.** Stale when Heart marks every monitoring row for the key not
  fresh (or `stale`) and none flags it fresh. The action text is "investigate
  whether the slowdown is real, then speed it up or re-baseline" — never "fix
  the failing test". Witness (slow, hence judge): post-merge runs back below
  Heart's flagged threshold. The monitoring adapter leaves every timing
  family to this source. A release-verdict unit-test timing line about a test
  the timing source lists is dropped from the release list (one slow test,
  one key); one it does not list stays human-only (14.2).
- **Over budget (M3b, PyAutoBrain#774).** The timing source also reads
  Heart's absolute budgets, `performance.over_budget` (M3a): slow-but-stable
  targets as well as regressions. Keys come from Heart's full row names, the
  python leg folded: `slow:unit:<repo>:<test file>` (one per file; the 10
  slowest tests in the evidence, each with its newest run beside Heart's
  median of some days), `slow:gate:<repo>:<workflow>`,
  `slow:script:<repo>:<entry>` and `timing:import:<repo>:<pkg>`, which also
  takes Heart's import regressions (`performance.unit.slowed_imports`, the
  red/yellow `import_time` rows). Judge always; lane `any` for a gate. A
  release-execution workflow is never one. One draft per target: a
  `timing:unit:` test inside a slow file, or a `timing:gate:`/`timing:script:`
  key with a `slow:` key, joins that finding's `regressed` evidence (`smoke:`
  and `ci:` never fold). The action: CI duration on the PR head against
  Heart's baseline proves the speed-up (`Before → after:` in the PR body),
  laptop numbers are advisory, a budget is never raised here, and a gate
  speed-up edits a workflow, so it is `judge`. The draft's re-check is
  `RECHECK["slow"]` (gone from a fresh read means back under 0.8 × budget).
  The timing read line names the budget-incomplete legs
  (`performance.budget.complete`); their repos' `slow:` and `timing:import:`
  drafts are never closed (`read_carries`, asked by `close_stale` per key;
  `carried_keys` stays a plain set). A board with no `over_budget` (pre-M3a)
  gives no `slow:` findings, says so, and closes no `slow:` draft. A draft
  already filed for a folded key stops the `slow:` draft ("mentioned by":
  both callers pass `fold_needles`). Under its budget but still listed
  (Heart's hysteresis), a summary reads `2.4 s, budget 2.5 s (listed until
  < 2 s)`.
- **Orphan families (M3b).** The dev-box `script_timing` and
  `workspace_testmode_timing` red/yellow rows are `timing:script:` keys
  (not `:coverage`, not grey). The cloud board carries only their coverage
  row, so this matters on a dev-box board only.
- **Witnesses.** Hygiene: the key is absent from a fresh ledger day whose
  mode is complete. Timing: as above; `slow:` and `timing:import:`: the key
  is gone from a fresh board read (every row back under 0.8 × budget, none
  flagged slowed).

### The noise source (M7d, PyAutoBrain#784)

In the default `--sources` and the brief's `sources:`, after `timing`. It
reads Heart's advisory CLI-noise block, `performance.noise` (M7c): the top
`top_n` (10) keys per repo, per-repo totals and `coverage`
(`repos_read`, `repos_missing` with reasons, `legs_missing`, `errors`).

- **Key and tier.** Heart's key verbatim,
  `noise:<repo>:<warncls>:<module>:<msg>`; one finding per key; judge always
  (decision 5), lane `local-dev`. Evidence: count, `legs` (`by_leg`), origin,
  `first_nodeid`, message and the repo's run URLs.
- **Paths.** A first-party module maps to its file in the library that owns
  its package (the body map's `package:`; none known, no path): `pkg.sub.mod`
  → `pkg/sub/mod.py`, a package → `pkg/sub/__init__.py`. A local checkout
  decides; without one only what is certain maps (a top-level package's
  `__init__.py`, a `test_*` pytest file), never a guess. A module of another
  library (one library's warning raised in another library's test) keeps the
  noise repo as the finding's repo, lists the owner under `Repos:` too, writes
  the path as `<owner>/<path>` with `path_repo` in the evidence, and the
  draft says the fix lands in the owner. One such call site gives one key per
  observing repo; the judge cap round-robins across sources. A third-party module has no path: `first_nodeid`, the first test
  that triggered it, is where the call site lives. Third-party rows are filed
  too, and the brief's `### CLI noise` counts them on their own line.
- **Honest reads, per repo.** A repo under `coverage.repos_missing` (no
  `cli_noise.json` since M7a), or not in `repos_read`, or with a leg missing
  or a plugin error, files nothing and closes nothing; the other repos still
  file. A repo with more keys than the block shows (`distinct` over `shown`)
  never closes a key below the cut. Both are `read_carries`, by the
  `noise:<repo>:` prefix, read from the board itself. A board with no
  `performance.noise` (pre-M7c) is a PARTIAL read: nothing filed or closed.
  The read line names every uncovered repo with why (missing, a leg missing,
  a plugin error, not in `repos_read`) and the over-cut repos; the Brain
  board's "No longer reported" list skips every key `read_carries` keeps
  (`noise:` and M3b's `slow:` alike), and names the `noise` kind and source.
- **Guard.** The monitoring families `cli_noise` and `noise` are in
  `EXCLUDED_FAMILIES`: a stray monitoring row is never a generic finding.
- **Prompt text.** `RECHECK["noise"]` (by the `noise:` prefix): re-read
  `--sources noise`; close only when the key is gone AND its repo is fully
  covered (read, all legs, no errors, within the cut), never by hand otherwise. `NOISE_ACTION`:
  fix the call site (or the deprecation), or add one narrow
  `filterwarnings` entry with a written reason; never silence a whole
  category. `NOISE_WITNESS`: the key is absent from the next `main` run's
  `cli_noise.json`, the PR's own CI leg as proof.
- **Hygiene.** The ledger's `noise` mode stays count-only; its
  `HYGIENE_UNKEYED_WHY` reason says the noise source keys it.

## The maintenance prompt writer (`_maintain_write.py`, Phase 14.2, PyAutoBrain#733)

`batch maintain --file --mind <dir> [--cap 'glance 5, judge 3'] [--home DIR] [--sources …]`
files each finding as `draft/maintenance/<target>/maint_<slug(key)>.md`. It
is the **one filing path**: the keep-Heart-green lane's `file`/`pick` modes
call the same `file_findings` for the release source.

- **Read gating.** Nothing is filed from a source whose read is not `ok`, or
  is `stale` or `partial`, nor from a finding flagged `stale`; each is listed
  as skipped with its reason. Exit 3 when a requested source was unread (as
  14.1), else 0; the output lists filed, skipped (with reasons) and cleared.
- **The prompt.** Type/Target/Repos/Difficulty/`Autonomy: supervised`/Priority/
  `Status: draft`/Filed/Consequence (the finding's tier floor)/Witness (the
  finding's)/Review-minutes/Lane/Unattended, then `Source-key: <key>`. The
  body carries the evidence and a re-check-first step for that source. A
  `glance` finding also carries the 14.1 tier rule: when the fix's diff
  touches anything beyond the finding's own surface, the worker raises
  `Consequence:` to `judge` — for a census row anything other than that
  repo's `no_run.yaml`; for a `ci:` row the surface excludes
  `.github/workflows/`, dependency pins and public names; for a hygiene key
  (14.5) the one file the key names, a text or documentation edit only. A
  `judge` finding says only that its floor is never lowered. A hygiene or
  timing finding also carries its source's action line.
- **Human-only, never filed.** The writer skips, and the green lane reports
  under `human-only`:
  - a release-execution workflow, whose witness needs a release run: a `ci:`
    workflow name that, trimmed and minus `.yml`, starts or ends with the word
    "release" ("PyAuto Release", "Nightly Release", "Release"). "Pre-release
    checks" or "release-notes lint" are filed normally, as judge: the broad
    "release" substring only lowers an organ CI red's tier (14.1's glance gate);
  - a release-verdict unit-test timing row: a `unit-test` reason that says
    "timing", or a bare `<path>::<test>[/<py>]: red|warn` status line when the
    verdict carries Heart's `Unit-test timing:` roll-up or the board lists it
    under `unit_test_timing`. The same line with failure text, or with no
    roll-up, is a failing test and is filed. Since 14.5 a timing row about a
    test the timing source lists is not in the release list at all: the
    timing finding files it.
- **Classify.** Intake `analyse()` (never writes) gives the work type, target
  (a declared, known repo; else the finding's repo) and lane; an intake lane
  refusal is skipped, never filed. Sizing gives Difficulty, Unattended and
  Review-minutes from the finding itself (`size_probe`: title, `Repos:`,
  summary, action, `Paths:`), never the writer's boilerplate. A `judge`
  finding is `Unattended: never` only when it needs RAL or a human
  (`_maintain.needs_ral_reason`: OOM, SIGKILL or killed; a release cap or
  mode; a run or cap of 1800 s or more; an hours-long run). A timeout at the
  300 s smoke cap is not one. `Consequence:` alone decides who merges
  (AUTONOMY "`judge` maintenance tasks may start — 2026-11-29", M1).
- **Speed evidence is CI.** The timing action and a judge census SLOW row's
  action say so: the PR head's CI time against Heart's baseline, never
  laptop wall-clock, with a `Before → after:` line in the PR body.
- **Dedupe.** The `<!-- maint-key: … -->` mark, the `Source-key:` header,
  `_green`'s old `<!-- heart-key: … -->` mark or a mention of the key in
  `draft/`, `active/` or `queue.md` (whole tokens: `ci:X` is not inside
  `ci:X:wf`), or a state row that already filed it.
  At most `--cap` new files per tier per run (default `glance 5, judge 3`;
  a bare number sets every tier); the rest wait.
- **One task per cause (PyAutoBrain#908).** `_maintain.cause_of` says which
  findings are one problem, and the Homeostasis history counts by the same
  rule: the same `noise:` text in several repos (human ruling 2026-12-21),
  nothing else. Such a group is one prompt in one slot, with a `Source-key:`
  and a mark per key. `Repos:` names the lead key's repo and where the fix lands
  (the owning library when known), never every repo that shows it, the witness needs every key gone, and it closes only then.
  While any key of the group has a prompt (a mark, never a bare mention) the
  rest are skipped as "same message as"; those left when that prompt closes
  are filed as a group. A fix needed in several repos is sized by that count.
- **Known causes (PyAutoBrain#908).** `ci:` keys carry no failure signature, so
  a human ties them once, in the header of the draft that fixes their cause:

  ```
  Covers-keys:
  - ci:PyAutoEyes:Pages Dashboard
  - ci:PyAutoMemory:Dashboard
  ```

  One key per line, only in the header block of a `draft/` or `active/` prompt.
  The writer skips them as "known cause, waits for", spends no slot and never
  edits the draft; a brief passes over a generated prompt whose keys are all
  covered. `maintain.json` `causes` counts the shifts that met each cause (once
  per slot), the record lists them under `### Known causes (N)` and the digest
  says how many shifts have met each. That line also names covered keys no
  source lists now, so a mistyped key shows (and says so only when every
  source was read). A draft with the header is the
  home of its cause, generated or not: a brief may name it while any of its own
  or covered keys is listed, only as `Consequence: judge`, and the writer never
  closes it. When it leaves
  `draft/` and `active/`, keys still listed are filed after the usual 24 h.
- **State.** `maintain.json` in the orchestrator home (beside
  `heart_green.json`, whose rows it migrates once, as `release` keys, then
  renames it `heart_green.json.migrated`; a rename that fails is a printed
  note, never a crash): first_seen / last_seen / source /
  filed / filed_at per key. A key is cleared only when its source was read
  `ok`, fresh and whole this run and NO freshly read source lists it —
  counted before the cross-source dedupe (`collect_raw`), so a stale row
  winning the dedupe cannot clear a key a fresh source lists. An unread,
  stale or partial read (a negative age, `--at` before the evidence, counts
  as stale) clears nothing. The green lane lists its keys through the same
  release adapter (`_maintain.release_findings`, organ CI reds included), on
  a GREEN verdict too, so the CLI and the lane share `maintain.json` without
  clearing each other's keys. One known, low-impact edge: the lane's own
  "still listed" set is the release source alone, so a `release` row whose key
  only a census or monitoring row still lists is cleared by a brief — the next
  `batch maintain --file` re-adds the row, and the open prompt's key mark still
  stops a second file.
- **Write guard.** Only into a Mind that is a linked worktree or not a git
  checkout (`_mind_guard`, the probe `_batch.write_hold` also uses); a main
  checkout — the shared canonical Mind may be one — is refused before
  anything is read, state included. `--file` without `--mind` refuses. Every
  write is a new file (opened `x`, never overwritten); no existing prompt is
  edited. The one removal is a stale generated draft, deleted only after its
  `complete/` record is written (below).
- **Re-file grace (M8, PyAutoBrain#772).** A `filed` state row stops a
  re-file only while its prompt is in `draft/`/`active/`. Once gone it gets
  `gone_since`; after 24 h, if a fresh read still lists the key, it is filed
  again. Any new draft whose key `complete/` records carry names them, newest
  month first (at most 3, then "+N more"; "previously filed and closed").
  The keep-Heart-green lane leaves a filed row whose prompt is gone to this
  rule.
- **Close stale (M8).** A generated draft (`Source-key:` plus the writer's
  mark, a known source) whose own source read is usable and whose key no
  fresh read has carried, in any status, for 24 h (`maintain.json` `absent`;
  `_maintain.carried_keys`: every listed key, every board row of any status,
  every release reason of any severity — a grey row is unknown, not fixed)
  is closed before filing: a
  `complete/<YYYY>/<MM>/<stem>.md` record (a reason line, `## Original
  prompt`, the draft; a hashed name on a clash) and the draft deleted —
  never one `active.md` claims. The brief lists it under `### Closed (N)`
  (a preview: "would close"). Only `batch maintain --file` and the
  maintenance brief close; the keep-Heart-green lane reads `release` alone,
  so it never closes (`close=False`).

- **Priority (PyAutoBrain#747).** A generated prompt's `Priority:` is the
  finding's own (`high` for a red finding, else `normal`), capped at
  `normal` (`PRIORITY_CAP`, `prompt_priority`), so generated work never tops
  the human's Start here. The writer still ranks by the uncapped priority.
  Drafts filed before the cap are not rewritten.

## Finished work and turns (PyAutoBrain#909)

- **Closed since the reading.** `_closings.recently_closed` holds a finding back when a
  `complete/` record that carries, covers or names it was added (by git time)
  after the reading that lists it: neither filed nor named until a newer
  reading. A hygiene day counts from its first minute, a failing workflow from
  its run's start; other boards can still show an older run, so they must be
  24 h newer (not for a record that only names the key). A failing workflow is held for 24 h at
  most, since its record lands after the merge; nothing else for more than 7 days, and a Mind outside git,
  or cloned shallow, holds nothing. A finding listed again after a closing is filed with the old
  record named ("listed again after").
- **Turns** (`_turns.py`). A turn is a `judge` task under `### Named`. The record's
  `### Waiting for a turn (N)` lists the kinds put off with no turn, longest first.
- **The order** (PyAutoBrain#915, the human's ruling of 2026-12-22). `judge` slots go
  to the kind that has waited most shifts, one per kind before any kind gets a
  second, both when filing (`file_findings`, which skips what it cannot file
  without using the kind's turn) and when naming (`pick_generated`). The first slot goes to a red
  breakage (`_turns.BREAKAGES`), unless one of the last 5 shifts (`NEW_FOR`) named it. The `glance` order,
  caps and tiers are unchanged. `config/maintenance_order.yaml` `judge: fixed`
  restores the order by source, which is also the fallback if the records cannot
  be read.
- **Shadow order.** `### Shadow order (N, not used)` lists about what the order not
  in use would have named.
- **Prevention candidates.** Causes in 4 or more repos, or closed twice or more
  and listed now. Listed for a human, never filed.

## The experiment record (adaptation-pulse-insight phase 1)

`_queue_pilot` also queues an Adaptation block's experiment rows
(`agents/physiology/_experiments.py`), at the close, an early close and the late
sweep. A failure there is `experiments_error` in the tick log and never stops a
close; a row that cannot be built is left out alone. The upserts join their link
lists to what Mind main holds (`union`). Each tick keeps why a planned campaign step was not picked
(`counters["passed_over"]`, latest only), so a quiet shift's row gives the real
reason. A shift without the block queues and counts what it always did.

## Homeostasis (maintenance orchestrator) on the Brain board (PyAutoBrain#747)

Homeostasis is the maintenance orchestrator of the Physiology layer. Its board
is a section of the Brain board (`board/_homeostasis.py`) until Physiology is
cut out of the Brain; it is not on Heart, whose job is the readiness verdict.
The section reads findings through `_maintain.read_sources` (the same
sources, flags and dedupe as `batch maintain --dry-run`, so the counts
agree) and derives each finding's status from the Mind by the writer's key
marks (`_maintain_write.generated_keys`: a `Source-key:` header with the
writer's `<!-- maint-key -->` mark for the same key, or the legacy heart-key mark): open, promoted, in-progress, done, and
`cleared` for a key the Mind carries that a fresh, complete read no longer
reports. See `board/AGENTS.md`. The Mind dashboard shows generated glance
prompts as one collapsed Homeostasis line and generated judge prompts in one
"Promoted from Homeostasis" group (intake `AGENTS.md`). Later, not yet: glance
prompts stop living in Mind `draft/` and are filed only when a shift names
them; shift workers and claims still need a prompt file.

## Growth, Autonomic and the Physiology layer (physiology-life epic)

This conductor's shift loop is the Physiology layer's (`ORGANISM.md`
"Physiology: processes and Life"). A brief without a `maintenance:` block runs
Growth (dev orchestrator); one with it runs Homeostasis (maintenance
orchestrator). Autonomic (master orchestrator), the supervisor of both, is
defined by `AUTONOMY.md` "Autonomic (master orchestrator) and its
interventions — 2026-12-07", including the tick rule: decisions live here and in the process
modules, never in the watcher's tick logic. The epic ledger is
`PyAutoMind/draft/feature/pyautobrain/physiology_life_epic.md`. A `process`
key on the brief, the events, the counters and the digest arrives in phase 3
of the epic; nothing in this conductor's behaviour has changed yet.

**Process blocks (phase 6a, PyAutoBrain#839).** A brief may carry one
`processes:` block with a key per process (`growth:`, `homeostasis:`), each
with `share:` (a whole percent, 1-100; shares sum to at most 100) and its own
`tasks:`, `backlog:`, `scoped:`, `exclude:` and, for Homeostasis only,
`maintenance:`. A brief without it is one block at share 100
(`_brief.processes_of`). `brief --check` refuses `processes:` beside a
top-level `process:`, `maintenance:`, `tasks:`, `backlog:` or `scoped:`; an
unknown or not-live process; a bad share or shares over 100; a task named in
two blocks; and `maintenance:` in the wrong block. Each record is admitted and
released by its own block (`_brief.record_block` / `block_view`): the block
naming it, else Homeostasis's for a generated (`Source-key:`) prompt and
Growth's for any other. The Heart STALE exemption at launch holds only when
every block is Homeostasis's. In a multi-process shift each pick records its
`process`; events about a pick take it, `counters.json` gains `processes`
(share, picks, sessions, tokens, merges per process), and the digest gains a
`### Process: …` section per process and a `process` column in Interventions
(`shift` when no pick is involved). A single-process shift's output is
unchanged bar `counters["processes"]`.

**One loop, per-process budgets (phase 6b, PyAutoBrain#841).** The tick runs
a multi-block brief in one loop. Each process's `share:` gives it its own
token, session and merge ceiling (`agents/physiology/_allocate.py`
`ceilings`: largest remainder, ties by brief order, so 70/30 of 8 sessions is
6 and 2; tokens are net of the attention sub-budget). The spawn loop checks a
pick against its process's ceilings beside the shift-wide caps, with reasons
that name the process (`growth max-sessions share 6 reached`, `homeostasis
token share 300: …`); `max-workers` stays shift-wide, and each worker reserves
the larger of the shift's and its process's per-worker share. Merge slots
publish `process_caps` and `task_process`, and a take or `room` is refused
when the task's process is at its own cap. Library contention (ruling 3): a
named task first, then the process furthest below its share (committed tokens
over its token ceiling, else sessions over its session ceiling; ties by brief
order), in the planner (`_batch.contention_order`) and the spawn order. The
allocator (`allocate`, ruling 2) runs after the spawn pass: an idle process
(no live worker, nothing startable) moves its whole unspent remainder of a
budget to a process refused this tick by its own ceiling of it, which then
gets one more pass; each move is a `reallocated` event (`from`, `to`,
`budget`, `amount`), a `counters["reallocations"]` entry and a digest row in
the receiving process's section, and `counters["processes"][p]` gains
`ceiling`, `moved_in` and `moved_out`. No total is ever raised. A task its own
share refused is `startable` while another process holds budget that could
move to it (`reallocatable`, which also holds the early close), else final.
`brief --check` warns when a share rounds to 0 sessions. A single-process
brief's ceilings are its totals; none of this runs for it. Deferred to 6c or
later: `/add <task> <process>`, `/cap … <process>` and a per-pick Heart stale
exemption.

**The `/shift` door, merge budget, `/add` by process (phase 6c,
PyAutoBrain#843; rulings of 2026-12-09).** `batch brief --new <slot>
--processes growth=N,homeostasis=M` writes one brief from the two composers
(`_batch.new_process_brief`): the header, `expected-effects:`, `goals:`
(goals.md's, then the maintenance goal), `review-minutes:`, `lanes:` (the dev
lanes: `--lanes`, else the host's), `token-budget:` and `ral-allowance:` stay
at the top; Growth's block takes `new_brief`'s `tasks:`, `backlog:` and
`scoped:`, Homeostasis's takes `new_maintenance_brief`'s `tasks:`, `backlog:`
and `maintenance:`; then `## Heart` and `## Maintenance`. It is live unless
`--shadow` (the whole shift), writes `merge-cap: 5` split by share
(`_allocate.split`; 70/30 gives Growth 4 and Homeostasis 1), makes the shift
issue as `brief --new` does (none for `--shadow`), and runs the maintenance
writer with exactly `--maintenance`'s side effects (`--mind` a linked worktree
or non-git directory with `--out`, `maintain.json` and `board_before.<slot>.json`
in `--home`, drafts filed and closed). It refuses `--maintenance` and `--live`
beside it. `brief --check` adds one `process …` note per block with its share
of sessions, tokens and merges and "may merge N glance tasks unattended"
(`process_split_lines`); `skills/shift/` shows them. Without `--processes`
both composers' output is unchanged. **Merge budget moves:** a merge close-out
refused only by its own process's merge cap (`_merge_slots.process_capped`:
the shift's cap had room) waits in `counters["merge_cap_waits"]` (no session,
no slot, no refusal; the digest says so) while `_allocate.could_receive(...,
"merges")`, and its process counts as refused by its own `merges` ceiling at
the allocator step, so an idle process's unspent merge budget moves (one
`reallocated` event) and the close-out starts on a later tick under the
published larger cap. Every other close-out refusal stays final. **`/add
<task> <process>`:** the optional second word names the block the task joins
(`effective` writes `added-process`, which `block_view` routes by); without it
Growth's, as before; a word that is not a process, or a process the shift
does not run, is refused. Filed as drafts, not built: `/cap … <process>` and
the per-pick Heart stale exemption.

## The maintenance brief (Phase 14.3, PyAutoBrain#737)

`batch brief --new <slot> --maintenance --review-at <ISO> --out <record> --mind <dir>`
writes a brief whose tasks come from the boards, not from a human. It reads
the sources (14.1, `_maintain.read_sources`), files through the writer (14.2,
`file_findings`, capped per tier at the brief's `cap`, only findings whose tier is in
`tiers:`) into `--mind`, then names as
`tasks:` the generated prompts in that Mind's `draft/` — newly filed and
already open alike, anything with a `Source-key:` header.

- **The block.** `maintenance:` holds `sources:` (default all of census,
  monitoring, release, hygiene, timing since 14.5; `--hygiene-json` replays a
  ledger), `cap:` (default `glance 5, judge 3`; a bare number, as in old
  briefs, sets every tier, and a tier the line leaves out keeps its default)
  and `tiers:` (default `glance, judge`). The one goal is `maintenance: board findings (…)`; the
  digest's first line names the shift as a maintenance shift from it.
  `brief --check` validates the block (known keys, sources, tiers, a `cap`
  that is a whole number or per tier, the goal), warns on a named task with no `Source-key:` ("none by
  hand"), and lists each named task with its tier, Witness and key.
- **The default sources since 14.5.** With hygiene and timing in the
  defaults, ranking is glance first, then judge, each under its own cap, so
  one shift takes both: up to 5 glance (organ CI reds, hygiene edits) and up
  to 3 judge (census, timing). Inside a tier the sources take turns.
  Narrow it with `--sources` (for example `--sources census,monitoring,release`
  for the 14.3 behaviour, or `--sources timing` for a slowdown shift) or with
  `--maintenance-tiers judge`.
- **What is named.** Cheapest tier first (glance, then judge), each up to
  its tier's cap; inside a tier the sources round-robin in `SOURCES` order,
  each by priority, then path. Passed over, each with its reason in the record's `## Maintenance`
  section: a prompt whose source is unread, stale or partial this run (the
  writer's own `unusable` — nothing is filed **or named** from it); one whose
  key the fresh read no longer lists (its re-check would close it); one
  claimed in `active.md`; blocked (`Blocked-by:` or `Status: blocked`) or
  done; a tier outside `tiers:`; a key that needs RAL or a human; past its
  tier's cap.
- **PyAutoMind files are for a chat** (PyAutoBrain#942). A worker's git hook refuses every
  commit in PyAutoMind; a worker can only hand the orchestrator an op on a
  ledger file. So a prompt whose fix edits any other PyAutoMind file, or that
  names none there (a grouped finding with one such part too), is filed and never named (`_brief.mind_refusal`; the
  accepted paths are `ledger_merge.is_ledger_path` of the `--mind` checkout,
  which `shift_ledger.py` uses). It is listed as passed over with the file. It takes no
  slot: the writer files these after the rest, up to the tier's number again,
  marked "for a chat, outside the cap". `brief --check` refuses one named by
  hand in a maintenance shift, and warns on one in any other shift and on a
  hand-written prompt that names such a file. The keep-Heart-green lane is unchanged.
- **Needs RAL or a human.** A finding `_maintain.needs_ral_reason` flags is
  filed `Unattended: never`, never named, and listed under `### Needs RAL or
  a human (N)` with its reason, so it never just vanishes.
- **Out of tier is listed, never dropped** (PyAutoBrain#767). A finding
  whose tier floor is outside `tiers:` is not filed. It is listed under
  `### Out of tier (N)` with the reason "tier judge not in the brief's tiers
  (glance)", in a preview too. Filed, skipped by the writer, and out of tier
  together account for every finding read. Before this, a `tiers: glance`
  brief hid every census and timing (`judge`) finding without a line.
- **Backlog: none.** A maintenance brief runs only its named tasks, so a
  prompt passed over (stale source, key no longer listed, claimed, past the
  cap) never comes back as a dip. The schema keeps `scoped:`/`exclude:`
  `sources: maintenance` (`sources:` narrows the other scoped keys) for later
  use; generated briefs do not write it. Lanes `any local-dev` (no RAL);
  `merge-cap: 0`. For a live shift the human sets `merge-cap: 5` at launch
  (AUTONOMY decision 3); no `--maintenance-tiers` flag is needed. A `judge`
  task stops at an open PR for `/prm`.
- **For /prm.** A maintenance shift's digest has a `### For /prm` block
  after the review table: each `judge` task with an open PR, its key, the
  before figure from the prompt's evidence and the after figure from the PR
  body's `Before → after:` line (one read-only `gh pr view --json body`,
  20 s timeout). A failed read says "unread"; the block never breaks the
  digest. A dev shift's digest has none.
- **Regrade (one-off).** `batch maintain --regrade --mind <dir>` lists the
  generated `judge` drafts stamped `Unattended: never` that the M1 rule
  grades otherwise. `--write` rewrites only their `Unattended:` line, and
  only in a linked Mind worktree or a non-git directory (`write_hold`).
- **No answered restarts (PyAutoBrain#741, human ruling 2026-11-28).** A
  brief with a `maintenance:` block, shadow or live, takes no task an answer
  released unless it names it or it is a generated prompt (`Source-key:`;
  human ruling 2026-11-29: generated drafts are a maintenance shift's own
  work, #762): `scope()` rejects the resume and the watcher
  does not restart another shift's park in-shift (its own pick still
  restarts). The answer is not used — the digest lists the task as "left for
  the next ordinary shift", which resumes it; a shadow proposal never uses a
  release either.
- **The M3 gate is granted (2026-11-29, PyAutoBrain#757).** `brief --check`
  and the watcher's `/add` no longer refuse a generated prompt
  (`Source-key:`) in a live brief, nor `scoped:`/`exclude:` `sources:
  maintenance`, and no `gate-open:` is needed. The merge guards (witness, CI,
  Heart, public names, merge slots, tiers) are unchanged.
- **Generated drafts stay with maintenance shifts** (human decision
  2026-11-29, "keep them separate"). `scope()` dips a generated prompt
  (`fill-idle`, `scoped`, an answered restart) only in a brief with a
  `maintenance:` block (Homeostasis). A dev shift runs one only when it
  names it in `tasks:` or the human `/add`s it; otherwise it is rejected
  with `DEV_SHIFT_GENERATED_REASON`. An answered generated prompt a dev
  shift turns down is deferred, answer kept, to the next maintenance shift
  (`waits_for: maintenance` in the digest's "answer kept" line, #762), which
  resumes it whether or not it names it.
- **Ranking.** The writer files in one order (`_maintain_write.rank`, shared
  with `batch maintain --file`): tier (glance before judge); inside a tier the
  sources round-robin in `SOURCES` order, each by priority (red first), then
  the finding's own place in the list (Heart's order kept). Each tier has its
  own cap, so twenty census rows cannot crowd out timing.
- **State home.** With `--out`, `maintain.json` goes to the real
  orchestrator home only when `--home` names it explicitly — the switch a
  real launch passes (`--home "$PYAUTO_ORCHESTRATOR_HOME"`, the home in
  `~/.config/pyauto/orchestrator.env`). Without `--home` it goes beside the
  record (`<record>.maintain/`), said on stderr, so a throwaway or
  experimental run (a scratch worktree of the canonical Mind included) never
  writes the real state — whose `filed` rows would stop real filings. The
  keep-Heart-green lane's own state handling is unchanged.
- **Shadow by default.** `shadow: yes` unless `--live`, and a shadow brief
  makes no shift issue. `--live` makes a live brief; the human's word for
  the shift is `--live` plus `merge-cap:` above 0, as for a dev shift. The
  `gate-open:` line was retired 2026-11-29 (AUTONOMY "Stage-2 unattended
  `glance` granted — 2026-11-29", PyAutoBrain#757): `--gate-open` is a
  no-op, `--live` writes no such line, and an old brief carrying it still
  parses, the line ignored.
- **Write guard.** With `--out`, an explicit `--mind` that is a linked
  worktree or not a git checkout (`_maintain_write.write_hold`), checked
  before any read; a main checkout is refused. Without `--out` it is a
  preview: it reads, files nothing, and prints the brief.
- **Reuse.** The keep-Heart-green lane does not run (the release source is
  filed through the same writer). The watcher, digest, planner gates and
  the R1 Heart launch read at `--check` are unchanged; there is no second
  watcher.

### Board deltas (Phase 14.4, PyAutoBrain#764)

A maintenance record gains a `## Board deltas` section: what the shift
changed on the boards (`_board_delta.py`).

- **Before.** `brief --new --maintenance --out <record>` saves
  `board_before.<slot>.json` in the shift's maintain home, beside
  `maintain.json`. One file per slot, so a shared `--home` keeps every
  shift's snapshot; an older `board_before.json` is still read when it is
  that slot's.
  It is built from the reads the brief already made, so there is no second
  fetch. It holds each source's keys and read flags, the census entries,
  the hygiene count per mode, and each gate's p50 from the latest line of
  Heart's `timings/gates.jsonl`, with that line's date. A preview writes none.
- **After.** `batch deltas <record>` reads the same sources again and
  appends the section, once. The human or the cockpit runs it after the
  late window closes. It finds the snapshot by the record's slot.
  `--refresh` re-reads every source and replaces the whole section;
  `--home` names the maintain home when it is not `<record>.maintain/`.
  It refuses a record
  with no `maintenance:` block, a record with no snapshot, and another
  shift's snapshot. Saved files replay it (`--board-json`, `--census-json`,
  `--heart-json`, `--hygiene-json`, `--gates-json`, `--at`).
- **Backstop.** The next maintenance `brief --new`, before it saves its own
  snapshot, retries every earlier maintenance record that still needs it,
  newest first, at most 5. A record with no section gets one from the
  brief's own reads (a source the brief does not read shows as not
  compared). A record whose CI minutes are pending gets only its
  `### CI minutes` replaced; its findings from the first after-read stay.
  A failure only warns.
- **What it shows.** Keys cleared and new per source; census entries
  removed and added; the hygiene count change per mode. A source unread,
  stale or partial on either side is not compared, and the section says so.
- **CI minutes.** The change in each gate's p50 (median success run),
  summed over the gates in both timings lines: minutes for one pass through
  every gate. Not p50 × runs, because the shift's own PRs add runs. `runs`
  is shown beside each gate. The daily line lags a day, so until a line is
  dated after the snapshot's day the section says `CI minutes: pending`.
  A malformed timings line is skipped, and the count is noted.
  The Heart checkout comes from `$PYAUTO_HEART` or the repo resolver.
- **The tick never reads Heart.** The watcher, the orchestrator and the
  digest never import `_board_delta` (`tests/test_maintain_findings.py`).

## The watcher (phases 3a–3d)

`bin/orchestrator_watch.py --mind <PyAutoMind>` finds the brief and runs **one
tick** of it (finding it is below, "Which brief"); `STOP` first, then the open-brief gate, the tick lock, the lease reap,
the plan inside the brief, the caps (`max-workers:`, default 4;
`max-sessions:`, default `max(2 × max-workers, ceil(token-budget / 150k))` when the
brief has a `token-budget:`, else 8 — M3.6c) and an exclusive-create lease per
spawn; `first: glance` starts ready glance work before named judge tasks (spawn
order only: what the plan selects is unchanged). The plan
is checked against Mind `origin/main` (#632): a draft not under its `draft/` or
claimed in its `active.md` is excluded unless this shift picked it, read from the
local `origin/main` ref after one `git fetch` per shift through the one Mind
writer's own fetch (never a pull); an unreadable ref fails closed. From
PyAutoBrain#637 the same read also skips a task whose declared repo (`Repos:`
header and target) a claim in that `active.md` holds, unless the claim's
`coordination:` or `conflict-override:` line names that task (ruling R2, M3.6b;
such a line frees every repo in that claim's `repos:` block for the named
task; the worker's own `worktree_check_conflict` applies the same rule — one
`coordinated_for` in `_claims.py`, which the guard runs and prints `OVERRIDE:`
for, matching the worker's slug or its prompt stem (`--prompt`, or its own
row's `prompt:` line), so a task the planner starts is not refused by its
worker, #751; a row filed and never started — status `filed`, no `worktree:`
line, no `branch:` key and no repos entry with branch text — holds nothing, in
both readers (`claim_sections` and `worktree.sh` `worktree_list_claimed`, which
also read an inline `- repos: A (note), B; prose` line the same way, held to
the same claimed repos by `tests/test_claims_filed_rows.py`), and
`brief --check` names each such row as filed-not-started with the repos it
leaves free; every other branchless row, such as a legacy canonical-checkout
claim, still holds, #796; the digest's "Repo claimed on Mind origin/main" line counts
backlog and generated (maintenance) drafts apart, from `origin_generated`, M8;
a shift's dip also skips a draft with no `Witness:`, counted in the digest, and
`brief --check` lists each named task that will not start and applies the
organ rule to it); a task an earlier shift in the same
home left parked on a question is not startable until a later shift finishes
it or a brief names it again; a dip never takes a Brain, Mind or Hands target;
a `backlog: scoped` dip beyond `queue.md` takes only small single-repo tasks
(ruling 2026-11-16; a queued epic ledger queues its members, #696); a re-dispatch goes first and may pass `max-sessions:` by
one; and a worker's token reservation is the larger of the even share and the
mean spend of finished workers in this and the last three shifts. State lives
under `$PYAUTO_ORCHESTRATOR_HOME` (default `.orchestrator` under the worktree
root), one directory per brief: `STOP`, `leases/`, `counters.json`, `tick.log`.
Until phase 3b it spawns only stub workers (`PYAUTO_ORCHESTRATOR_FAKE=1`); a real
dispatch is refused. `PYAUTO_ORCHESTRATOR_FAKE=attention` keeps the stub workers
but starts each attention session for real (`FakeWorkersLiveAttention`: the
`RealSpawner.spawn_attention` route, its deny settings and stripped env); the
live attention check `bin/attention_live_check.py` runs under it (PyAutoBrain#837).
Doctrine: `AUTONOMY.md` "The watcher's network surface —
2026-11-03"; the exemption it runs under, `PyAutoMind/policy/shift_watcher.md`.

**A library is held while its worker runs; merges wait in PR order (M3.6j,
2026-11-19, PyAutoBrain#683).** The plan admits one *live* task per library
repo, so two workers never share one. Work does not collide; merges do. A task
this shift picked holds its library while its worker runs and while a
re-dispatch is pending. A park holds it for 15 minutes from the park
(`PARK_HOLD_GRACE`; ruling d as amended 2026-11-24, PyAutoBrain#720): a lease
park (on a question or a person) and an outcome with an open question. The
park time is `counters["park_times"]` (the lease's `parked_at`, or when the
`.done` was read), else the inbox entry's `asked`, taken at the end of its
minute; with no known time the park keeps holding. A lease-parked task that
later writes a `.done` with a question keeps its lease park time. Only an open
question (not obsolete, not merged) is a park. Inside the 15 minutes the
waiting task is refused as `<repo> held by <task> (parked) until HH:MMZ` and
counted `startable`; it starts on the first tick after them.

A lease park's session is still alive, so its library is released only once
that session is stopped (human ruling 2026-11-27, "Stop, then release").
When its 15 minutes end, `stop_expired_parks` stops it through `/kill`'s stop
(`_stop_session`: `claude stop <id>`, or the Codex supervisor's STOP file),
records `park_released[task]` (`how: stopped`) and a `park-stopped` event, and
moves the task from `parked` to `done` with its newest `blocked` inbox question
added to the outcome's open questions. From then on it is a park on a question:
an answer restarts it with the answer (`released_here`) once its library is
free. Its library is released only when the reap sees the stopped session end
(`ended`, the lease reaped); until then the waiting task is refused as `<repo>
held by <task> (parked: stopped, its session is still ending)` and counted
`startable`. A session not seen to end within `PARK_STOP_END_S` (10 minutes)
raises one `park-stop-overdue` event (needs you); the library stays held and
the waiting task becomes final, so the shift may close early. The stop is
skipped while the shift is paused. Fail closed: no session id, no question in
the inbox, or a failed stop keeps the hold, is recorded in `park_stop_failed`
(one `park-stop-failed` event, needs you) and is tried again next tick. A new
park of the task, or a new worker for it, clears both records, so every park
is stopped at its own grace's end. A lease park whose session ended by itself
(`parked-ended`) is released by the 15 minutes alone (`how: ended`). An
answered park waiting to restart (`inshift_pending`) keeps its library until
it starts, so no other task on that library goes ahead of it. The plan, the
claim gate and the spawn loop give one wording for every park hold
(`park_hold_suffix`). Once its
worker has ended, the next tick may start the next task on that library, its
PR open, refused or merged alike (`released_picks`; first PyAutoBrain#679 freed
it only at merge, and one `/prm`-bound PR stalled the shift). A `/drop`ped task
with no live worker holds nothing. The finished task stays in the plan, so it
is never re-dispatched, and a claim its own shift worker left in `active.md`
holds nothing either. The next worker's prompt starts with `SIBLING_NOTE`,
naming this shift's open PRs on that library: branch from `main`, never stack;
end `obsolete` if a sibling already does the task; a `worktree_check_conflict`
hit naming only a listed sibling's slug is not a conflict (ruling e). The plan's
reason for a held task is `<repo> held by <task> — will start once <task>'s
worker ends` (named) or `<repo> held by <task> while its worker runs`.

**The open-brief gate is a window: `dispatched:` → `review-at:`.** A brief
that passes `batch brief --check` is open only from its `dispatched:` until its
`review-at:`. Before the start, a tick is idle (`not yet open: opens at
dispatched …`) and touches nothing, not even the slot directory, so a brief may
be landed early. Until 2026-11-05 the gate ignored `dispatched:` and a brief
opened the moment it landed (pilot shadow shift 1 opened a day early;
PyAutoBrain#589). `batch watch` says `not yet open — opens in …` before the
start.

**Which brief (M3.6a, PyAutoBrain#659).** The watcher reads the briefs itself
from Mind `origin/main` (`shift_briefs`: a local `git ls-tree` / `git show`,
never a fetch), so only a pushed brief opens. It ticks the one open brief
(`dispatched:` <= now < `review-at:`) and every late one (`review-at:` <= now
< + 45 min, for the digest and the late sweep). Two open briefs tick neither:
the tick prints `idle: two open briefs on origin/main (a, b)`.

**The idle fetch (physiology-life p6c, PyAutoBrain#843; AUTONOMY.md amendment
2026-12-09).** So a brief pushed from the phone opens, `watch` first makes
`idle_fetch`: while no brief is open (`brief_open_on_ref`: an override or a
brief in its window that has not closed early), one `_mind_writer.fetch` of
Mind `main` (refs and objects only) at most every `IDLE_FETCH_EVERY_S` (5
minutes), its time claimed in `<home>/idle_fetch.json` before the fetch.
Nothing while `<home>/STOP` exists, with `PYAUTO_IDLE_FETCH=off`, or for a Mind
that is not its own git checkout. The brief it finds is ticked from its
`origin/main` copy (`slot_brief`), as every brief is; the working tree is never
read or written. `watch` names the fetch as `idle_fetch` in its result.

**A fresh brief after an early close (shift-reliability 1d, PyAutoBrain#803;
ruling R2, "fresh brief only").** A shift that closed early (its digest
posted before `review-at:`, `closed_early`) is not open for that rule, so
the human can dispatch a fresh same-day brief beside it: `brief --new
2026-12-06-pm2` (or `-am2`, up to `-pm9`). The closed-early brief is still
ticked inside its window, but only as after `review-at:` — the late sweep
while something is owed, never a spawn, a close-out or a second digest. There
is no reopen route: no `--reopen` verb and no `/reopen` steering, and `/add`
after the close is still ignored. The calibration gate is unchanged: `brief
--check` refuses the `-pm2` record until the closed record carries
`review-minutes-actual:`. A pushed brief
is ticked from its copy in its slot (`<home>/<slot>/<slot>.md`, `slot_brief`,
shift-reliability 2), taken from the local `origin/main` ref by `git show`:
a shared Mind checkout that is dirty or behind no longer hides it, and the
watcher never fetches, fast-forwards or writes to that checkout to read it.
The copy keeps one path all shift, so `PYAUTO_SHIFT_BRIEF` is stable, and
`brief.rel` beside it names the Mind record the digest appends to. A brief past its late window is still ticked, for up
to a day, while its slot owes something (`late_owed`: no digest yet, a post
retry due, a queued Mind op), so a laptop that was off catches up. Past that
day it is not ticked again; the first tick after says once (`abandoned: <slot>
past catch-up (<what it owes>; N leases)`, marker `abandoned.noted`) so the
human runs `batch digest` and closes it by hand. The tick
reads the local `origin/main` ref and never fetches it: the Mind checkout it
reads must be fetched (or the brief pushed from it) before launch, or the
tick idles `no open brief`. `--brief` or `$PYAUTO_SHIFT_BRIEF` is an override:
while that brief is open it takes the open brief's place; in its late window
it is one more late brief, ticked beside the open one; otherwise it is
ignored, so a stale env file never displaces the next shift.

**The end: `review-at:` + 45 min.** Once the late window
(`_brief.LATE_WINDOW_S`) has closed and nothing is owed (the digest posted, no
post retry due, no queued Mind op), a tick of that brief returns
`idle: late window closed at …` before the lock: no reap, no lease renewed, no
`tick.log` line. A worker still out by then is in the digest, for the human.

**The tick, the kick and the early close (M3.7c, PyAutoBrain#690).** The timer
ticks every 60 seconds. `worker_env` sets `PYAUTO_SHIFT_KICK` to the kick file
(`kick_path`: `$XDG_STATE_HOME/pyauto/orchestrator.kick`, else
`~/.local/state/pyauto/orchestrator.kick`, systemd's `%S`). A worker appends a
line to it after its `.done`, and a close-out or branch update after its
`.closeout`, best effort. `bin/systemd/pyauto-orchestrator.path` starts a tick
when the file changes. `PathChanged` is edge-triggered: a kick that lands
while a tick runs is dropped, not queued, and the timer picks it up within 60
seconds. The service has no start limit (`StartLimitIntervalSec=0`) and the
path unit allows 20 triggers in 10 s. The
shift closes early on the tick that leaves nothing to do (`early_close_ready`):
not paused, not shadow, something started, no live lease, no re-dispatch owed,
no close-out or update running or waiting on its new head, every PR judged
(refused, merged, or waiting in merge order), and no task that could still
start (`startable`: a failed launch, an unreadable spend, an expired login).
Nothing this tick could not read: the steering comments (`commands_unread`)
or Mind `origin/main` (a draft held as `fail closed`) keeps it open. A
task held by a library, `max-sessions` or the token budget cannot start, and a
task parked on a question does not hold the shift open. A task held only by a
park whose 15 minutes still run can start when they end, so it is `startable`
and keeps the shift open until then (PyAutoBrain#720). `close_early` records
`counters["closed_early"]` and runs `finish_shift` with that time as the end.
The digest opens with `Closed early at <time>; review-at was <time>`. Later
ticks in the window run the late sweep while something is owed, else idle;
they read no steering, so an `/add` after the close does nothing.

**S7: `decision-taken` at PR-open (M3.7c).** `_start_closeouts` reads a new
PR's labels right after the tier check (`labels` in `gh_pr_state`, kept in
`counters["pr_labels"]`, once per PR per shift, after the carried-PR check;
unreadable means wait, at most one read a tick; after 3 misses over 15
minutes from first seen (`LABEL_READ_GRACE_S`) the PR goes to `/prm` as
`labels unreadable`, counted in the digest). A
`decision-taken` PR is refused (`decision-taken — the human's /prm`) with no
close-out, no merge slot and no CI read. It stays an earlier PR in the merge
order, so later PRs on its library wait until GitHub says MERGED or CLOSED.
The digest's `### Waited behind your /prm` names them, one line per library.

**S4: the shift-end sweep and the red block (M3.7e, PyAutoBrain#692).**
`_sweep.py` holds the mechanics; `config/policy.yaml` `shift_watcher:`
names the workflow (`sweep_repo`, `sweep_workflow`, `sweep_siblings`). At
close, `finish_shift` dispatches the Workspace Smoke workflow once
(`gh workflow run`, no inputs, marker `sweep.dispatched`) when GitHub
confirmed a merge this shift on a library, workspace or Heart chain repo.
`late_sweep` makes it instead when a close-out merged after the close. A
shadow shift never dispatches, and a failed dispatch is not retried. Separately,
`_board_dispatch` starts the board workflow (`config/shift_board.yaml`) once the
closed shift's record is pushed, and at most once more for late arrivals
(PyAutoBrain#914). Each shift tick makes one
`gh run list` of the workflow on `main`, before steering. Each run's
artifacts are downloaded once per run id, at most 3 tries, into
`<home>/sweep/`, which every shift shares. When the latest completed run (a
cancelled one is skipped) is red and not cleared, `_start_closeouts` refuses a PR on a failing
workspace's chain (Heart `config/repos.yaml` `smoke:`, read locally, plus
the workspace repo from Heart's validation workflow) as `workspace sweep
red: <url>`, right after the S7 check. An unmapped workspace or an
unreadable report blocks every library, chain and workspace repo. A run
list failing for 30 minutes from the streak's first failure holds those
PRs in `counters["sweep_waits"]` instead (a wait, re-judged each tick, no
refusal), and `early_close_ready` keeps the shift open. A failed read whose
previous read was another shift's (`read_shift`), or over 2 hours old
(`SWEEP_STREAK_GAP_S`), starts a fresh streak. A running close-out on a
blocked repo gets `leases/<task>.sweep-red` and refuses before it merges;
a marker the current block does not cover is removed.
A later green run clears the block, as does `/clear-sweep`. The latest
red run, cleared or not, files one bug draft (`draft/bug/<most upstream suspect library>/
workspace_sweep_red_<id>.md`, marker `sweep/drafted/<id>`) through the one
Mind writer, with suspect PRs from one compare read per affected repo. All
these calls use the human's own `gh` login (decision b). The digest's
`### Workspace sweep` names the dispatch, the verified SHA per library and
any red block. Nothing in the watcher reverts or bisects.

**Deploy.** Installing the units is the human's step, when no shift is live:

    cp bin/systemd/pyauto-orchestrator.{service,timer,path} ~/.config/systemd/user/
    systemctl --user daemon-reload
    systemctl --user restart pyauto-orchestrator.timer
    systemctl --user enable --now pyauto-orchestrator.path

If the path unit ever shows failed (trigger limit hit, systemd 250 or later),
run `systemctl --user restart pyauto-orchestrator.path`. On systemd 249 the
`TriggerLimit` keys are ignored with a warning.

**The login hold.** A real spawner probes the CLI login (`_login.probe`) when a
member waits to start and the last probe was not `ok` (the shift's first
spawning tick, and each tick after an expiry), and again whenever a worker
shows `blocked`. An expired login holds every spawn and is its own
`login-expired` event ("CLI login expired: run `claude /login`. No worker
starts until it passes."), a needs-you comment on the shift issue, never a
worker "blocked on a person". It is kept in `counters["login"]` and in the
tick's result.

**Real workers (phase 3b).** Without `PYAUTO_ORCHESTRATOR_FAKE=1` each spawn is
`claude --bg --name shift:<task> --model opus --effort medium --permission-mode
<worker-mode> <prompt>` (`WORKER_MODEL`/`WORKER_EFFORT`, PyAutoBrain#672), the
prompt filled from `worker_template.md` (the `/start_dev <path> --auto` line,
the end-at-deliverable contract, the brief path, "never commit to PyAutoMind
yourself", and the `<lease>/<task>.done` marker). The lease records the short
id `claude --bg` prints (`backgrounded · <id> · <name>`; `--session-id` is not
honoured by `--bg`). Each tick reads `claude agents --json --all` once:
`working` → heartbeat; `blocked` (waiting on a person) → `stalled_since`, and
after `STALL_GRACE_S` (15 min) the task is **parked** — never killed, never
re-dispatched, named in the digest; `done` with the marker → released, without
it → crashed (re-dispatched once). **Tokens (PyAutoBrain#610)** are read every
tick for every live, parked and close-out session from its local transcript
(named by the full `sessionId`): input, output and cache creation, once per
message id, with cache reads reported apart; each read **replaces** that
session's entry in `counters.json` `usage`, never adds. No transcript is
`None`, never 0: it keeps the last read and refuses the next spawn (`token usage
unavailable`) — until `UNREADABLE_READS` (3) reads in a row fail, when the
session is `unmeasured`: it stops blocking, its reservation counts as its
usage, and the pilot row's `tokens` is `null` (`unmeasured` in `pilot.md`),
never 0. Subagent transcripts (`<sid>/subagents/agent-*.jsonl`) are included
and reported as `subagents`. The digest's `### Refusals` lists every spawn
refusal with its reason: `counters.json` keeps one entry per task and reason
class (a token reason without its running figure) with its count and first and
last time, and each shift-wide reason (`max-workers`, `max-sessions`, a token
reason) is one line for all the tasks it held back (#632). A real worker holds a reservation from its spawn (default
`token-budget / max-sessions`) until its usage passes it, so the budget binds on
the first tick; `token-budget:` refuses a spawn once spent, or once committed
usage plus a new reservation would pass it. Every worker has one exit record
(`workers`: `spawned/finished`, `spawned/crashed`, `spawned/parked/late/finished`;
a failed launch is one `launch-failed` record per task) with its blocked minutes.
`worker-mode:` defaults to `auto` (human, 2026-11-03); `dontAsk` and
`acceptEdits` are allowed, `bypassPermissions` never.

**One Mind writer (phase 3c).** Workers never commit to PyAutoMind. Each Mind
change — the `active.md` claim, the `draft/ → active/` move, the close-out — is
queued as an op file in `<slot>/ledger/` by `bin/shift_ledger.py`
(`--task <task>` then `append | write | edit | move | remove | drop-section |
table-append | set-header | queue-retire`; every path must be *ledger* by
PyAutoMind's own `scripts/ledger_merge.py`, default deny). `write` only
creates; `edit` replaces an expected old text that must appear exactly once,
so it never clobbers a concurrent change. `shift_ledger.py` refuses at queue
time a `write` to a path already on Mind `origin/main` (or created by a queued
op), an `edit` whose base is not there, and a `table-append` whose `## `
heading or table is missing, so the worker can switch while it runs. Each tick, after
the reap, `_mind_writer.commit_ledger` applies all pending ops in a temporary
detached worktree on `origin/main`, commits once and pushes; if `main` moved it
replays the ops on the new `origin/main` (up to three tries). It never resets,
never forces, and never touches the canonical checkout's working tree.
Committed op files move to `ledger/committed/`. One bad op never strands the
rest (#632): a re-dispatched task's repeat of a claim this shift already
committed, with main's content matching it, is a skipped note; the same shape
from anyone else is a conflict, set aside; any other worker op that is invalid
or cannot apply is set aside in `ledger/set_aside/` — and the rest commit. A
task's ops land together (#660): its closing ops (the `complete/` record,
`drop-section`, the `active/` prompt's `remove`, `queue-retire`,
`question-retire`) apply last, and are *withheld* — set aside, not retried —
when any op of that task was set aside for a human this shift, so Mind never
records it shipped with a change missing. They apply as one group per task: if
one fails for a human the group is rolled back and withheld; while a sibling
op is *held* (retried) the group stays pending beside it; an op on a path the
group creates (an edit of the `complete/` record) is part of the group. A
`drop-section` paired with an `append` of the same task re-adding that
`## slug` to the same path is not closing but an *update* of the worker's own
claim (2026-11-18, PyAutoBrain#681: a worker's PR-open claim update was set
aside as a conflict): the drop applies just before its append, as one unit,
and only when main's section is one this shift committed or its `- session:`
names this slot's shift worker — anyone else's is a conflict, set aside. Two
limits: a `complete/` record committed in an earlier tick than a sibling that
fails later stays on main (the NEEDS YOU line and the digest say "already on
main"), and the block is sticky for the shift — a re-dispatched task's record
is withheld too, for the rest of the shift. An op that is already true on main
(an edit already applied, a write of the same text, a remove of a gone file) is
set aside as *mechanical*: a digest line, never a NEEDS YOU; a task's human
set-asides are one NEEDS YOU event naming the task. The
watcher's own ops (record appends, pilot row, live line, stage-2 rows) are never
set aside: they are held pending and retried. Every note, set-aside, conflict
and hold goes to `ledger/report.jsonl`, into the digest, and after `review-at:`
into a late line and the correction. A re-dispatched worker is told its claim
may already exist. **Enforced, not asked:** a worker runs with
`PYAUTO_SHIFT_WORKER=1`, `PYAUTO_SHIFT_LEDGER_DIR`, and `core.hooksPath` (via
`GIT_CONFIG_*`) pointing at `bin/worker_git_hooks/`, whose `pre-commit`
refuses any commit in a PyAutoMind repo — `prompt_sync_push`, `lifecycle close`
or a raw `git commit` alike — and otherwise chains to the repo's own hook.
These variables (and `PYAUTO_SHIFT_BRIEF`, `PYAUTO_SHIFT_KICK`) travel to every
worker, update and close-out as `claude --settings '{"env": …}'` (`shift_env`),
because `claude --bg` hosts a session on a daemon spare that keeps the
environment of whoever started the daemon, not the caller's (PyAutoBrain#724);
`worker_env` stays as the backstop. Every ledger reader refuses a ledger whose
slot is not the brief's: the Python readers through
`_mind_writer.shift_ledger_dir`, and `bin/worktree.sh`'s
`_worktree_release_queued` with the same check in shell (it warns and treats
the claim as still held). Not fixed: a human `claude --bg` on a daemon a worker
started can still inherit worker variables (CLI behaviour), `PYAUTO_SHIFT_BRIEF`
among them, which the watcher CLI honours as an override only inside that
brief's own window.
With that in place real dispatch no longer needs `sandbox: yes` (human,
2026-11-03); the key stays as a test-shift marker.

**The digest (phase 3d).** Every spawn records, in `counters.json` `picks`,
the prompt, its tier and **why the brief admitted it** (`_brief.pick_reason`:
`named task`, `scoped epic|tag|tier <x>`, or `backlog: fill-idle`) — at
dispatch, because by `review-at:` the prompt may have moved to `complete/`.
The reap keeps what the worker left before deleting its marker: the `.done`
lines go to `outcomes` (`<url>`; a `merged <url>` line, which no shift
worker writes since 2026-11-19, is still recorded as an in-turn merge), and `<task>.proof.md` moves to `<slot>/proofs/`. The first tick after
`review-at:` runs `finish_shift` once: `_digest.build` writes the `## Digest`
(`PyAutoMind/batches/AGENTS.md` format — first a numbered review table grouped
by the human's next action (#718), then brief work, backlog picks each with
its `why:`, one proof packet per started task or a stub that says none was
written, every counter) to `<slot>/digest.md`, appends it to the record through
the one Mind writer, writes `digest.html` only under `packet: yes`, then
**exclusive-creates `digest.posted` before** the one `gh issue comment` on the
brief's `issue:`. A crash between the two leaves no comment, never two; a post
`gh` said failed is retried by a later tick, three tries in all (#610), and a
timed-out one never. It reaps first, so a `.done` written after the last live
tick is in the digest, and reads each worker PR's `gh pr view` once: `merges`
counts the PRs GitHub shows merged by `review-at:`, whoever merged them, and
`workers-crashed` counts exit records, not a tally. A `### Workers` section
prints one line per worker (`<label> (<id>): spawned/crashed`). An issue URL in
a `.done` is kept in `issues`, never `prs`. Health per PR is one
read-only `gh pr checks --json`, judged per check by `bin/ci_verdict.py`'s
`judge` (PyAutoBrain#628; PyAutoHeart#343): any
failed or cancelled → FAILED, any pending → RUNNING, no completed check at all
(no CI, or only skipped) → NO-CHECKS, else HEALTHY — at least one completed
check, all green; unreadable → UNKNOWN. `glance-auto-merges`, `reverts`, `pushes`, `drafts-filed` and
`packets-sent` read `counters.json` and stay 0 until phases 4–5 move them
(human, 2026-11-04); since phase 5, `packets-sent` also reads the slot's RAL
packet ledger, and a `### RAL packets` section lists parked packets, refusals
and what was charged. `batch digest --record <file>` prints the digest and
writes nothing; `batch brief --check` refuses a digest missing a section, a
counter, a pick's `why:` or a started task's packet.

**Picks are named for a human (PyAutoBrain#579).** Each pick
(`_orchestrator.pick_record`, shared by dispatch and shadow) keeps the prompt's
title, size and repos, and the digest names it as
`[<title>](<Mind blob link>) (`<slug>`; <size> · <repos>)`. The link is built
from the brief's `issue:` repository; a pick recorded without a title falls
back to the bare slug, and `validate` reads the backticked slug either way. The
`why:` is the brief's admission rule plus `_brief.rank_note`, which is the
planner's actual order: `queue.md #k`, or `not in queue.md · priority P ·
~N review-min` (then the path, so a tie is alphabetical), plus `epic E phase X`.
Shadow shift 1 (2026-11-04) showed why: six bare slugs, each `why: scoped tier
notify`, could not be reviewed. A shadow digest prints its counters as one line
(`- all counters 0 — shadow shift, nothing dispatched · review-minutes-planned: N`),
which `validate` accepts in place of the nine.

**Shadow shifts and the pilot ledger (phase 4a).** Under `shadow: yes` a tick
runs the same plan inside the brief but, instead of spawning, records each
proposal in `picks` with `proposed: true` (`_propose`, capped by
`max-sessions:`): no lease, no worker, no session counted. The digest marks
them `proposed (shadow)` and its packet section says nothing was dispatched;
`brief --check` asks no packet of a proposal. `finish_shift` also appends one
row to `PyAutoMind/batches/pilot/pilot.md` (`_digest.pilot_row`: the digest's
counters plus slot and mode; `review-minutes-actual` and `overrules` land as
`?` for the human) in the same Mind commit as the digest. Since #610 the row
is `pilot.md`'s render of one line of `batches/pilot/pilot.jsonl` (slot, mode,
counters, tokens by component and session kind, merged PR URLs with `mergedBy`
and merge actor, per-worker exits, stall minutes, `amended`); both are
**upserted by slot** through the one Mind writer (`jsonl-upsert`,
`table-upsert`, which keeps the human's filled cells), so a rerun or a late
arrival never adds a second line. In a **shadow** row
`merges` is a `?` too: the orchestrator merges nothing, so the baseline is the
human's own work in the window (the epic: "the human works as today, minutes
are logged"), with `review-minutes-actual` the human's own review time and
`merges` their own merges, both counted at check-in. A shift whose
`digest.posted` exists writes nothing more — no second append, row or comment.

**Forecast, development minutes and the fair metric (PyAutoBrain#758).** The
pilot found planned review minutes 4-5x above actual because
`review-minutes-planned` is the brief's `review-minutes:` **budget**, a
ceiling, not a forecast. Two columns sit beside their pairs:

- `review-minutes-forecast` (after `review-minutes-planned`): the summed
  per-task estimate (sizing `effective_review_minutes`, kept on each pick by
  `pick_record` as `review_minutes`) of the tasks the shift **dispatched**.
  `_digest.review_forecast` computes it; the live digest prints it as
  `- review-minutes-forecast: N` right after the budget (not one of the
  required counters, so older digests still validate). `-` on a shadow row
  (nothing was dispatched) and wherever a pick was recorded without an
  estimate (never a partial sum).
- `dev-minutes-actual` (after `review-minutes-actual`): the human's
  **development** minutes in a shadow window, `?` until check-in (the shadow
  digest's `- check-in (shadow baseline): …` line asks for it with the review
  minutes and merges); `-` on a live row.

The fair "work per minute": **shadow** rows, merges per (review + development)
minute — the human's whole cost of their own merges; **live** rows, merges per
review minute — the review is the human's whole cost. Shadow rows before #758
counted review minutes only and are not comparable on this metric.

`pyauto-brain batch calibrate [--mind M] [--json]` (read-only) reads every
`batches/*.md` record with a numeric `review-minutes-actual:` and prints, per
shift, the budget, the forecast (the digest's counter, else recovered from the
digest's recorded tier and size with today's `REVIEW_MINUTES_SEED`; a
recovered forecast cannot see a declared `Review-minutes:`), the actual and
both ratios; the medians; and minutes per PR per tier, counted only from shifts
whose PRs are all one tier (it names the mixed shifts it cannot split). The
sizing seeds are re-seeded from it (`_sizing.REVIEW_MINUTES_SEED` cites the run).

Its last block is a cap report. It takes the last five live shifts with
dispatched work and a numeric actual. It splits each shift's measured minutes
across tiers in proportion to that shift's seed forecast, so the per-tier
minutes are apportioned, not measured; the single-tier minutes-per-PR lines are
the direct check. For each tier it prints tasks, PRs, minutes per task and the
cap the median brief budget would allow, by measurement and by seed, beside the
current cap. It names records it skipped. It is a report only: a maintenance
cap changes only by the human's dated ruling (`cap_report` in `_batch.py`).

`pyauto-brain batch interventions [--mind M] [--json]` (read-only,
physiology-life p7a) reads every record's digest Interventions table and the
human's `intervention-rulings:` (`agents/physiology/_rulings.py`). It prints
the shifts with an intervention; rows by reflex, action and ruling (right,
wrong, asked, unjudged), with unjudged rows named; tables cut short by the
digest's row cap; source keys intervened on in two or more shifts; each
filed draft's state and `Consequence:`; whether the proposed phase 7b
threshold (`THRESHOLD_*` in `_batch.py`) is met and what is missing; and the
revert state. While a `wrong` ruling has no later `attention-regrant:`,
`brief --check` refuses attention on (`_brief.revert_errors`) and the three
`brief --new` composers write `attention: off` (`revert_attention`).

**Unattended `glance` close-out (phase 4b).** A `glance` worker under a brief
ends at PR-open (`worker_template.md`). Each tick, `_closeouts` first reaps
running close-outs — `<task>.closeout` (`merged` | `refused`, `why`, `gate`,
`model`), or a session gone without one, which is recorded refused — then, for
each PR a worker named, judges the guards it can see with its own reads: the
recorded tier is `glance` or `notify` (ruling R3, 2026-11-17; since 2026-11-19
every `notify` PR comes here, its worker having ended at PR-open — ruling "ii",
PyAutoHeart#352), `gh pr checks` is running or green (ruling S5, M3.7b:
the close-out starts at PR-open; red or unknown is refused; none at all waits
`UPDATE_CHECKS_GRACE_S`, 600 s, from when the watcher first saw the PR in
`counters["pr_seen"]`, then is refused), the shift is not shadow,
`review-at:` is more than 20 minutes away, spend is under 1.5×
`token-budget:` (#632; AUTONOMY.md "Close-out budget — 2026-11-14"), and —
last — a merge slot is free under `merge-cap:` (`_merge_slots.room`, counting
the merge close-outs already running without one). The watcher takes no slot
for a merge close-out (decision A): the session takes it itself with
`pyauto-brain merge-slot take` immediately before the merge, and the reaper
frees it when the close-out refuses, whoever holds it for that task. Then the
watcher starts **one** close-out session
(`closeout_template.md`; `claude --bg --name shift-close:<task> --model opus --effort medium`),
with a CI deadline: `CLOSEOUT_CI_WAIT_S` (30 minutes) from now, never later
than `review-at:` minus `CLOSEOUT_MERGE_MARGIN_S` (5 minutes). That session is the independent leg: it runs the `Witness:`
itself on the PR head and records that head, reviews the diff adversarially,
checks the `decision-taken` label and Heart, then waits in-turn for CI
(`pyauto-brain ci-verdict <pr> --until <deadline>`, repeated while PENDING),
checks the head did not move, takes its slot (its output must say `taken: `)
and runs the `/prm` close-out, its merge pinned with `--match-head-commit` —
or refuses. It runs no full affected smoke (ruling S2); the cloud sweep runs
after the merge. A merge marks the PR merged; a `glance` one also bumps `glance_auto_merges`
and queues a `table-append` op that lands one row in
`autonomy_log.md` "Unattended `glance` sub-window (stage 2)" through the one Mind
writer. Every refusal is final for the shift and named in the digest
(`awaiting /prm — close-out refused: <why>`). Same-model close-out: AUTONOMY
"Stage-2 adversary amendment — 2026-11-04". The stage-2 sub-rule these merges count in was
granted on 2026-11-29: AUTONOMY "Stage-2 unattended `glance` granted —
2026-11-29".

**Merge order and the branch update (M3.6j, PyAutoBrain#683).** Before CI is
read, a library PR waits behind every earlier PR this shift knows on the same
GitHub repo (its outcomes and a carried outcome's `behind`; library repos only,
ruling f) until GitHub says that PR is MERGED or CLOSED, whatever this shift
made of it (ruling c); an unreadable one blocks. Waiting is not a refusal: no
close-out, no merge slot, an entry in `counters["merge_waits"]` (rebuilt each
tick, one `gh pr view` per blocking PR per tick, ruling b) and a `waiting`
event when what it waits behind changes. A workspace PR waits while its own
task's library PR waits or is being closed out. Once nothing is ahead, a PR
whose branch was cut before an earlier PR merged (merged after its task's first
worker started; for a carried PR, any merged earlier PR) gets a branch update
only when the two PRs' changed files overlap, a file list cannot be read, or
GitHub reports this PR `CONFLICTING` (ruling S6, M3.7b). The watcher reads
each PR's files once a shift (`gh pr view --json files`, kept in
`counters["pr_files"]`; an unreadable list is kept as unreadable, counts as
an overlap and is not read again) and `mergeable` from its usual `gh pr view`. A
disjoint earlier PR is not updated for: the close-out's step 4b names it
`merged ahead, disjoint files, not updated (S6)` and does not compare it. A
PR that needs the update has the watcher take its merge slot and gets one
**branch-update session** (`closeout_update_template.md`, `claude
--bg --name shift-update:<task>`), after the public-name gate: it runs `gh pr
update-branch` (a merge commit from `main`; never a rebase or force-push,
ruling a), then `pyauto-brain navigator-regen pr-update <pr>`
(`bin/navigator_regen.py`, shift-reliability 3a): on a workspace with the
navigator workflow it regenerates `llms-full.txt` + `workspace_index.json`
on the PR head, commits those two files alone and pushes without force; when
GitHub's update conflicted only on those two files it merges `main` itself
with them regenerated (any other conflict refuses). The session writes
`updated` (new head, the regenerated one when the tool pushed; and
`regenerated`), `current` or `refused` (`conflicts with main after <A>
merged → your /prm`) and ends. A workspace PR (no merge-order wait) is
updated for this shift's sibling PRs on the same workspace repo that merged
after its worker started (`_workspace_siblings`), under the same overlap
rule. Workers and `ship_workspace` run `navigator-regen refresh` (the local
staleness check) before PR-open. An `updated` or `current` PR
keeps its slot and is looked at again each tick: NO-CHECKS within
`UPDATE_CHECKS_GRACE_S` (600 s) waits; red refuses (`CI <verdict> on the
updated head → your /prm`) and frees the slot; running or green on the head
the update made starts the merge close-out (S5), which waits in-turn for CI
and whose step 4b checks every earlier PR is no longer OPEN and each merged
one it was updated for is in the branch. A PR needing a third update refuses (`main kept
moving`, `UPDATE_LIMIT` 2). A waiting or updated PR at `review-at:` is not
refused; the next shift carries it with what it waited behind. The digest says
`waits behind <A> (<A's state>) — merge <A> first` and lists a per-library
"Merge order" block, ▶ on the PR that needs your /prm now. Shift workers no
longer merge in-turn (2026-11-19, ruling "ii"); as a backstop `merge-slot take`
(`bin/merge_slot.py`) still refuses an in-turn merge while an earlier shift PR
on the same library is open (`in_turn_merge_blockers`, the close-out's rule). An `updated` PR's CI is read only
once GitHub shows the head the update made; a head that moved since refuses.
The spawn loop also refuses a task whose library a live, parked or
re-dispatch-pending task holds, whatever the plan's order made of it; a park
holds only for its 15 minutes, and a lease park until its session is stopped.

**Watching a shift live (`batch watch`, PyAutoBrain#575).** `batch watch
--record <brief> [--once] [--interval N]` (`_watch.py`) draws a running shift
in the terminal: SHADOW or LIVE, time left until `review-at:`, STOP and
`digest.posted`, each task's state with its pick reason, PR, CI health and
re-dispatch count, the budgets (live workers against `max-workers:`, sessions
against `max-sessions:`, tokens, merges against `merge-cap:`, crashes) and the last five ticks. It redraws every `--interval` seconds (at
least 30); `--once` prints one snapshot. Task wording is `_digest.task_state`,
the digest's own, plus the states only a held lease shows (`running`, `blocked
on a person`, `crashed — awaiting re-dispatch`). It is **read-only**: no write
to the slot, Mind or GitHub, no lock — safe beside the timer. Its reads are the
watcher's own: one `claude agents --json` per refresh, only on a live shift
holding real worker leases, and `gh pr checks` for unmerged PRs, cached for the
interval.

**Carry-over and in-shift restart (M3.6c, PyAutoBrain#669).** A shift's first
tick takes the newest earlier slot's late `glance`/`notify` PRs (never closed
out, or refused only for going green too near `review-at:`) into its own
close-out path under its own grant, and the digest names them ("Carried over
from …"). A carried PR the human merged between the shifts is settled: no
close-out, no entry, no proof packet, one line ("… PR(s) you had already
merged — nothing to do"), and it drops out of the merge order with any earlier
PR GitHub reads MERGED or CLOSED (2026-11-22). A task this shift parked on a question restarts this shift when the
inbox answers it with more than 30 minutes left (once per answer; a release
waits for its spawn, else the park stays for the next shift); the writer's
fetch repeats for that only while such a park is open, at most every 10 minutes.
A task an answer released is admitted whatever the brief's backlog scope.

**Late arrivals (PyAutoBrain#594).** A worker may finish after `review-at:`,
once the digest is posted. A closed shift with a lease still held, a close-out
still running or a ledger op still queued runs `late_sweep` on each tick: it
reaps workers and close-outs as a live tick does (a late close-out merge is
counted, its stage-2 row written and named as a late line, #632),
commits the queued ops through the one Mind writer, and appends one
`- late: <task> — <url> (after review-at, <time>)` line per arrival to the record
under `### Late arrivals`, amends the pilot line in place (`amended: true`) and
posts **one** correction comment for the shift (#610). It never spawns,
re-dispatches or starts a close-out, because the grant ended at `review-at:` and
what arrives late waits for `/prm` — or for the next shift's first tick, which
carries a late `glance`/`notify` PR over (M3.6c). It also runs while a failed digest or
correction post is due its retry.

**A blocked worker reaches the human through the questions inbox (M3.5,
PyAutoBrain#645).** A parked worker (`blocked` past the grace) or a `.done`
issue not marked `verdict:` (`question:`, bare or any other marker) @-mentions
nobody: the per-worker @mention of PyAutoBrain#611 was removed. The human's
login (`PYAUTO_SHIFT_MENTION`, else `config/policy.yaml` `shift_watcher:
mention_login:`) now only names whose comments steer the shift. The reap queues one `question-add` op per issue
(`land_question`): the task's prompt, the issue, `kind: question` (or
`blocked`, filed on the shift issue), the ask and options from the worker's
`{task}.question.json` sidecar (sanitised; `see the question on the issue`
without one; it sits in `leases/` and is never read as a lease — until
2026-11-22 each one held a worker slot to `review-at:`), the shift, the time and the worker. The one Mind writer lands
it in PyAutoMind `questions.md` through Mind's own `questions_edit.add_text`.
The digest gets one line under its heading (`Inbox: N questions added to your
inbox this shift (Q17, Q18), M open in all — <dashboard #inbox>`), and the
status comment a `- inbox:` count. Before planning, `_questions.read_origin`
reads `questions.md` from Mind origin/main (after the one fetch) and
`parked_elsewhere(slot, inbox, resumes)` rules on each earlier park: all its
entries answered → released and resumed at its old standing; one dropped →
shelved; one open or deferred → `waiting on Q<n> in your inbox`; none, or an
unreadable inbox → held as before. A released task a shift worker already
claimed (`- session: shift worker …`) is graded from `active/<task>.md` on
origin (`resume_records`), kept by `on_origin(…, resumes=)` (its own claim
does not hold its repos) and spawned with `RESUME_NOTE`; its pick's `why:`
starts `resumed after Q<n> was answered`. The human answers in a `/questions`
chat (`skills/questions`).

**The readiness pass (M3.3, PyAutoBrain#671, `_ready.py`).** `batch ready`
resolves each `queue.md` entry to its next unit(s) (an epic ledger to its open
members at the lowest phase, in `draft/` and `active/`), checks the gates
(`looks-shipped` and `obsolete` first, then `claimed`, `unattended`,
`human-required`, `blocked-by`, `no-lane`; an epic with no open member is
`no-next-phase`) and files each as an inbox entry of kind `ruling` (a `gate:`,
no `issue:`), skipping a task and gate already ruled on Mind origin/main in
any state (once answered or dropped it stays quiet; `/questions` reopen asks
again — the human's ruling, 2026-11-18) and filing none while Mind main has
no `ruling` kind. Dry run by default;
`--queue <slot>` queues `question-add` ops, `--apply` writes a session-branch
checkout (never main). `finish_shift` runs it offline before the digest, whose
last line is "The next shift needs N rulings from you." Rulings never hold or
release a parked task, and the inbox line leaves them out. The next `brief
--check` lists each open ruling in its Unblock before Go table, with its age
in days and `/questions Q<n>` as the action.

**Watching and steering a shift from its issue (PyAutoBrain#622).** Each open
tick ends with the shift's **status comment** on the brief's `issue:`: the
`batch watch` snapshot as Markdown (`_watch.render_status`, no tick log),
created once (`<slot>/status.json` claimed before the create) and then only
edited, at most once a tick, when the state changes or every 10 minutes
(`STATUS_REFRESH_S`). A create that may have landed is never made again; the
comments read adopts it by its hidden tag. A failed edit is retried next tick.
After the reap, one `gh api …/comments` read takes the human's commands, each
the first line of a comment by `mention_login`, made after `dispatched:`:
`/pause` (spawns, re-dispatches, shadow proposals and new close-outs are held
until `/resume`; reaps and mentions continue), `/resume`, `/drop <task>` (a
task of this shift only, else "no such task in this shift"; `counters.json`
`dropped` plus a `leases/<task>.dropped` marker; never picked, never
re-dispatched, its PR refused for close-out; a close-out already running checks
the marker just before merging and refuses, and a merge that lands anyway is
recorded as merged outside the close-out, with no stage-2 row; a live worker is
shown `dropped, still running` until the human stops it, by hand or by `/kill`)
and `/stop` (writes `STOP`; that tick commits nothing to Mind). PyAutoBrain#644
adds three, making seven: `/cap merges|workers|sessions|tokens <n>` (lowers a
cap for this shift, or raises it back, never above the brief's own value;
`_brief.effective` applies it from that tick), `/add <prompt> [<process>]` (one Mind fetch
per command; the draft on origin/main becomes a named task, refused within 30
min of `review-at:`; it overrides `exclude:` and an earlier shift's parked hold,
never the organ rule; in a brief with process blocks the optional process names
its block, p6c) and `/kill <task>` (the watcher runs a local `claude stop`
on that task's running worker; the reap marks the exit `killed`, not crashed,
and it is re-dispatched once unless dropped first). M3.7e adds `/clear-sweep`, making
eight: it clears the red sweep block for the latest red run id only
(`<home>/sweep/cleared.json`, kept for later shifts). Phase 5 adds `/go
<packet>`, making nine: it releases one RAL packet parked `awaiting-compute-go`
in this shift's slot (`agents/physiology/_ral_packet.py`). The tick only
records it and starts one submit session (`ral_submit_template.md`), which
charges the shared `ral_ledger.json` first and submits only through the
producer's `hpc/sync act submit`; `/go` is human-only, never an attention
session's. A packet awaiting `/go` holds the early close; while a packet is
submitted, the watcher makes one filtered read-only `sacct` at most every 15
minutes into `ral_jobs.json`, which the report-only `ral-breach` reflex reads
(AUTONOMY.md amendment pending the human's approval). Each comment acts once, by id, and is acknowledged
once in the status comment's `Commands` list. Without a login, nothing is read
and the comment says steering is off. The dashboard's copy is the record's `-
live:` line (`record-key` op, one Mind writer, on a change of state), shown in
the batch box. Doctrine: AUTONOMY.md watcher network surface, amendment
2026-11-13.

**The event stream (PyAutoBrain#644).** Every tick that does work appends what
it did to `<slot>/events.jsonl` (`_events.record_tick`, inside the tick lock,
local only), one plain line per event, deduplicated by key in the file itself;
`batch watch --stream` prints it until `shift-end`. A needs-you event (an
`ignored:`/`refused:` ack, commands unread three ticks running, the watcher
unable to post or write Mind, a dropped task's PR merged anyway) is also one
short comment on the brief's `issue:`, no `@`, marker `mentions/event.<seq>`,
at most 5 + 1 a shift, counted as `event_comments` apart from `pushes`.
Doctrine: AUTONOMY.md watcher network surface, amendment 2026-11-16 (#644).

**Autonomic (master orchestrator)'s reflexes (physiology-life phase 4, report
only).** The deriver also runs `agents/physiology/_reflexes.tick_anomalies`.
Each reflex that crosses its set point (`_reflexes.SET_POINTS`) writes one
`anomaly` event per episode, with key `anomaly:<reflex>:<subject>:<since>`,
fields `reflex`, `subject`, `since` and `evidence`, and `needs_you` false (no
comment). Streaks live in `events.state.json` under `reflexes`. The digest's
`### Reflexes` section lists the events (`_digest.reflex_lines`). The tick hands
the reflexes facts and decides nothing new:

- `tokens` and `sessions` (`used`, `max`) on every ticked result;
- `blocked` (task → the lease's `stalled_since`);
- `mind_checkout` (`dirty`, and `behind` as evidence only), from
  `mind_checkout_read`, two local git reads without optional locks, at most
  every 5 minutes;
- `early_close_holds` on the closing tick (`early_close_holds`), judged before
  the events are written.

The watcher's silence (reflex 1) is read from outside by `batch watch --once`
and `--stream` (`_reflexes.watcher_silence`), never by the tick itself.
`pyauto-brain physiology reflexes --replay <slot>` runs a recorded slot's
`tick.log` through the reflexes.

**Remodelling (architecture orchestrator) reviews.** `_reviews.py` runs the reviews
a brief's `remodelling:` block names, and nothing without one. `_tick_body` polls a
live one after attention, and starts the next after `_pass` and the allocator, when
no task is startable. A review has no lease, pick, PR or close-out: its state is
`counters["reviews"]`, its files `reviews/<n>/`, its usage kind `review`. It counts
toward `max-workers`, `max-sessions` and its own share, and is stopped when a task is
refused by `max-workers`. It runs with `ATTENTION_BLANK_ENV` blanked and
`REVIEW_DENY`. It holds `early_close_ready`, and STOP, the shift's end, the late
sweep and an early close end it. `_cloud_review.py` writes the same record for reviews
that ran in a session of their own. `docs/concepts/remodelling.md` has the rules.

**Reflection (knowledge review orchestrator) reviews.** The same driver and limits, for
the topics a brief's `reflection:` block names. `_reflection_reviews.py` holds what is its
own: each topic is two records, `<topic>` and `<topic> second reading`, and the second
waits until the first left a review that checks out. The watcher writes the pack and each
session's instructions into `reviews/<n>/`. `done.json` ends a session. A review that
leaves something open adds `<topic> lookup` and `<topic> lookup second reading`, after
every named topic's review. The lookup alone has WebSearch, behind the PreToolUse hook
`search_guard` gives it, and starts only with room for its judge. Only a second reading
queues ledger rows. `docs/concepts/reflection.md` has the rules.

**Autonomic (master orchestrator)'s attention (physiology-life phases 5a and
5b).** `agents/physiology/_attention.py` holds attention's rules and record;
the tick calls it. After `_record_events` (which now returns the new events),
`_orchestrator.attend` starts one session for each new anomaly
`_attention.admit` admits (`spawn_attention`: `claude --bg --name
autonomic:<key>`, `attention_template.md`, the workers' model and effort, the shift env less `ATTENTION_BLANK_ENV` (the ledger dir, the SSH agent and
every gh token) plus `ATTENTION_DENY` permission rules (gh, push/fetch/pull,
`git -C`, `git remote`, curl, wget, ssh, scp, the shift ledger, web tools); the dry `FakeSpawner` reports
at once; a spawner without the method starts none). In `_tick_body`, right
after `_steer`, `attention_tick` reads each running session's
`attention/<n>/commands.jsonl` (applied by `_apply_command` as `who:
autonomic`, only `ALLOWED_COMMANDS`, recorded in `counters["commands"]` with
no GitHub act; a `/cap` only below the effective value and a `/resume` only of
an `autonomic` pause, others refused; no-op acks logged, not applied) and `repairs.jsonl` (`REPAIRS`: an exact-text `edit` of `active.md`
through the Mind writer dropping a branchless non-`filed` row named once that
holds a named task's repo; for a parked/blocked/unlisted lease, `claude stop`
first unless its session has ended or is gone, then the lease released as
`counters["released"]` with exit `released`, never `done`; the writer's fetch
inside `ANSWER_FETCH_EVERY_S`, a `counters["excluded"]` overlay that
`_brief.effective` reads, a kick-file line), measures it
(`counters["usage"]["attention-<n>"]`, kind `attention`, never in
`usage_unavailable`), and ends it on `report.json`, its session ending, or its
20-minute / token cap; a session still alive is stopped with `claude stop`
first (a failed stop leaves it `stop_failed`, retried up to
`ATTENTION_STOP_TRIES` times). `end_all_attention` ends every live session at
STOP, at the shift's end (`finish_shift`, `late_sweep`) and after an early
close. Admission needs the time cap plus one tick (`TICK_INTERVAL_S`) before
review-at; only complete newline-ended lines are read. The end writes one `interventions.jsonl`
row and queues one `draft-keyed` op (create, or bump `Seen:` on a repeat). A
running session holds `early_close_ready`; the look before an early close is
taken once a shift. `counters["attention"]` holds `keys`, `tokens`,
`sessions`, `denied` and `close_looked`; `autonomic_log.md` is the shift's
log. With `attention: off` no session starts and no attention file is
written; the reflexes still record their events. `backlog_gates` also holds
`origin_branchless` ({named task: claim slug}, from `origin_branchless`: a
named task another task's branchless, non-`filed` claim row keeps out, read
locally from Mind `origin/main`), which idle-with-room counts as a
candidate (human ruling 2026-12-08). The brief keys
`attention: on|off` (absent is `on`), `attention-cap:` and
`attention-tokens:` (each above 0, the latter at most `token-budget:`) are
checked by `brief --check` (`_brief.attention_errors`); attention on with no
`token-budget:` above 0 is a warning (`_brief.attention_warnings`), never a
refusal. A slot may hold
`interventions.jsonl`; the digest's `### Interventions` table
(`_digest.interventions_lines`, outside `SECTIONS`) lists its rows with a blank
`ruling` column, plus a finding for a source key also intervened on in an
earlier slot under the same orchestrator home. `agents/physiology/` is in
`_brief.SELF_PATHS`: a shift never edits it. A slot also holds `events.jsonl`,
`events.state.json`, `digest.md`, `status.json`, `ledger/` and `proofs/`
besides the files named above.

**The watcher's GitHub identity (human rulings 2026-11-12, #611, and
2026-11-14, #630).** The watcher posts as its own minimal GitHub App,
`pyautolabs-watcher`, set by the human in the timer's environment
(`~/.config/pyauto/orchestrator.env`) with three variables, all or none:

- `PYAUTO_SHIFT_APP_ID` — the App id;
- `PYAUTO_SHIFT_APP_INSTALLATION_ID` — its installation on PyAutoMind's owner;
- `PYAUTO_SHIFT_APP_KEY` — the path of the App's private key (`.pem`, mode 600).

The App is minimal on purpose: **Issues read/write on PyAutoMind only** —
all the watcher does is comment on, edit its comment on and read the shift
issue. It is **not `pyautolabs-bot`**: that App is a ruleset bypass actor with
org-wide push, and a laptop timer must hold no bypass power. Posting as an App
also means the watcher's comments come from another account, so they
notify the human. `_app_token.py` signs an RS256 JWT (`iat` now − 60 s, `exp` now
+ 9 min, `iss` the App id; PyJWT, else `openssl dgst -sha256 -sign` with no
shell) and mints an installation token with one `POST
/app/installations/<id>/access_tokens` on the first watcher GitHub call of a
tick, reusing it for the rest of that tick. The token is held **in memory
only** — never written to disk, where a worker running as the same user could
read it; each tick that makes a watcher GitHub call mints its own. The token is
passed as `GH_TOKEN` to the watcher's own `gh` calls and to nothing else:
**every watcher write** (the status comment and its edits, event comments, the digest,
the correction) and the steering read of the shift issue's comments. Two
**reads** deliberately stay under the human's own `gh` auth, because the App
cannot see library repositories: `gh pr view` for the PRs its workers named
(`gh_pr_state`, the close-out's merge truth and the digest's `merges`) and
`gh pr checks` for their CI (`_digest.pr_health`). If minting fails, the tick
carries on but makes none of the App's calls — no write and no steering read,
never under the human's `gh` auth in their place. The reason goes into
`tick.log` (`github_auth`) and the digest ("GitHub writes held"); a held post
costs no try and is retried. A failed mint is not retried for 10 minutes; the
state directory keeps only its time and reason (`app_mint_failure.json`), no
secret. An App
configured in part (one or two variables) is the same failure. Without the
App, `PYAUTO_SHIFT_GH_TOKEN` (a static fine-grained token, PyAutoMind
issues:write only) is the fallback; with neither, comments post as the human's
account. Neither the App variables, the key path, the static token nor a
minted token reaches a worker or close-out (`worker_env`). When the status comment is adopted, the posting account is named — as the
App, `<slug>[bot]` from one `GET /app` with the JWT (`gh api user` does not
answer for an installation token), else `gh api user`. With nothing pending, the tick is
idle. The worker
prompt also forbids EnterWorktree (its permission prompt stalls an unattended
worker) and requires the `decision-taken` label on any PR carrying a flagged
decision (pilot live shift 1, 2026-11-06).

**Workers start in a trusted folder.** `claude --bg` refuses an untrusted one
at once ("Workspace not trusted", exit 1) — the spawn fails and leaves no lease.
The watcher launches from the workspace root; task worktrees under the
`-wt` root are not trusted by default, so trust that root once by hand if
workers are ever launched there.

**Installing the timer is the human's act** — no session runs these. Copy
`bin/systemd/pyauto-orchestrator.{service,timer}` to `~/.config/systemd/user/`,
write `~/.config/pyauto/orchestrator.env` with `PYAUTO_BRAIN`, `PYAUTO_MIND`
(and `PYAUTO_ORCHESTRATOR_FAKE=1` until 3b; `PYAUTO_SHIFT_BRIEF` only as an
override, see "Which brief"), then
`systemctl --user daemon-reload && systemctl --user enable --now
pyauto-orchestrator.timer`. The service carries `KillMode=process`: under the
default (`control-group`) systemd killed every process a tick started when the
tick exited, including the `claude --bg` daemon the first worker launched, so
live shift 1 (2026-11-06) lost all three workers about 30 seconds after spawn
(PyAutoBrain#592). A copy installed before then must be copied again
(`daemon-reload`). Since PyAutoBrain#634 every worker and close-out is
launched through `systemd-run --user --scope` when the tick runs inside a
unit (`INVOCATION_ID` set) and `systemd-run` is on PATH
(`_orchestrator.scope_command`): the transient `claude daemon run` and its
`bg-pty-host` spares then live in their own `app.slice/run-*.scope`, not in
the unit's cgroup, so systemd no longer logs "Found left-over process" on
every tick (211 lines in the 2026-11-14-pm shift). The daemon still quits
on its own 5 s after its last client; nothing in the watcher stops it.
Outside a unit, without `systemd-run`, or when systemd-run cannot reach the
user bus, the session is launched plain, as before. Separately, a worker or close-out whose `claude agents`
state is in `_digest.ENDED_STATES` (`failed`, `killed`, `error`, …) is reaped
at once, as a crash (worker, re-dispatched once) or a refusal (close-out),
never read as alive. To stop a shift, `touch <slot>/STOP` (or comment `/stop` on
its issue); to remove the
watcher, `systemctl --user disable --now pyauto-orchestrator.timer`.

## Codex execution workers

A brief may explicitly select `worker-backend: codex`; omitted means Claude.
The adapter changes execution, observations, stop and accounting only, retaining
this conductor's scheduling and autonomy contracts. Codex workers default to fresh Opus reviews, close-outs, updates and attention.
With explicit `support-backend: codex` each role runs in a separate Codex session.
Review usage counts toward the worker. Attention has only its own writable directory. The canonical keys live in Mind `batches/AGENTS.md`. Read
[Codex setup and first-run checks](../../../docs/codex_orchestrator.md) before
the first Codex shift. No live shift is authorized by selecting a backend.

## Running

```
pyauto-brain batch plan                      # the BatchDecision for this lane
pyauto-brain batch plan --budget 45          # review-minutes available
pyauto-brain batch plan --awaiting-review 6  # backpressure input
pyauto-brain batch plan --json
pyauto-brain batch calibrate                 # budget vs forecast vs actual review minutes; read-only
pyauto-brain batch interventions             # the window of judged interventions (phase 7b); read-only
pyauto-brain batch incidents                 # the Heart incident record; read-only
pyauto-brain batch incidents --diagnose      # what probably caused Heart's RED; read-only
pyauto-brain batch recovery [--write --mind DIR]  # an owner and next step for each RED reason

pyauto-brain batch watch --record <brief>         # live view of a running shift; read-only
pyauto-brain batch watch --record <brief> --once  # one snapshot
```

`plan` is stdlib-only, offline and writes nothing.

Exit codes: **0** ok · **1** findings · **2** usage · **4** no Mind.

**The one leg you must not skip.** A batch launch requires the independent
adversary (`AUTONOMY.md` leg 5). Run it before reading a PR:

```
pyauto-brain review --task <name> --witness "<the prompt's Witness:>" --adversary
```

in a session **that did not write the branch — by default a fresh Opus
session or sub-agent, even when your own chat is on Fable**; a more expensive
model reads only when the human asks (`AUTONOMY.md` "Adversary model default —
2026-11-22"). A self-run adversary leg is an absent leg, not a weak one. The
shift worker does not run this pass (`AUTONOMY.md` "Shift speed — 2026-11-19",
ruling S3): your read, or the close-out session for an unattended merge, is
the adversary.

The manual batch flow this conductor began with (a hand-dispatched batch
record, then `batch collect` scoring it into a review packet, with an optional
`integration/<slot>` preview) was retired in favour of the watcher above: a
shift is now a brief, and its digest is the report.

## Slicing a `needs-slicing` prompt (`slice`)

```
pyauto-brain batch slice <prompt>                      # propose; writes nothing
pyauto-brain batch slice <prompt> --slices plan.md     # cut from a plan file
pyauto-brain batch slice <prompt> --apply [--mind P]   # write children + epics.md
```

A prompt too large for one unattended run is a decomposition problem, not a
scheduling one. `slice` proposes **two to four** children of a prompt grading
`Unattended: needs-slicing`, offline and stdlib-only.

**The cut is declared, never invented.** Where work divides is a semantic
judgement no stdlib heuristic makes honestly, so the candidate slices come from
the parent's own `## Slices` (or `## Phases`) section, or from an
agent-authored plan file passed with `--slices` (the same numbered items; the
heading optional). One numbered item per slice:

```
1. **Library core.** What it does. *Repos:* PyAutoFit
   *Witness:* `pytest test_autofit/thing` passes. *Consequence:* glance.
2. **Workspace example.** ... *Witness:* the example runs in smoke. *Depends:* 1
```

`*Witness:*` is required; `*Repos:*`, `*Consequence:*`, `*Difficulty:*`,
`*Lane:*`, `*Review-minutes:*` and `*Depends:*` are optional (repos default to
the parent's repos the item names). The verb renders each child — the parent's
`Type`/`Autonomy`/`Priority`/`Themes`, `Epic:` + `Phase:`, and a `## Seam`
section naming what it owns and what comes before and after — and the sizing
faculty (`judge_slices`) judges it against the seam rules:

1. **one unattended run** — the child must grade `Unattended: ready`;
2. **its own witness** — none is refused as *a smaller judge task, not a
   slice*;
3. **independently revertible** — it names a repo, and depends on no later
   slice;
4. **repo-boundary seams, library before workspace** — warnings, not refusals.

Fewer than two or more than four slices is refused. Revertibility beyond rule 3
is the human's to read off the proposal.

Without `--apply` it only prints (`--json` too). `--apply` writes only a clean
proposal: the children beside the parent as `<parent>_s<N>_<title>.md`, never
overwriting, plus an `epics.md` entry with the parent as its **ledger** unless
the parent already is one. The parent is never renamed, retired or edited —
that is the human's call. `/intake` offers the verb when a freshly filed prompt
sizes `needs-slicing`. Exit: **0** proposed · **1** refused · **2** usage ·
**4** no Mind.
