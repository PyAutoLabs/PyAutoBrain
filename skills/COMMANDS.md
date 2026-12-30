# PyAutoBrain command surface — shared reference

The short verb commands (`/intake`, `/batch`, `/community`, `/feature`, `/build`, `/health`, `/bug`,
`/refactor`, `/workspace`, `/eyes`, `/profiling`, `/cortex`, `/hygiene`, `/docs`, `/research`, `/route`, `/brain`) are a thin, human-friendly **veneer**
over the PyAutoBrain router (`bin/pyauto-brain`). This file is the shared context
every command file points at, so each command body stays a few lines long.

> **Users speak in short commands; PyAutoBrain performs the routing.**

## The Brain is implicit

You don't tell a brain to "activate the visual cortex" — you *look*, and it
routes. Same here: a user types a short verb (or plain natural language) and the
Brain routes it to the right specialist agent. **Normal usage never says
"PyAutoBrain".** The only explicit-Brain surface is `/brain`, the debug door.

## Never bypass the Brain

Every command routes **through** PyAutoBrain — either its CLI (`bin/pyauto-brain
<agent>`) or the `start_dev` workflow entry point, which itself routes reasoning
through the Brain Feature Agent. A command is a *shortcut into* the Brain, never a
*replacement for* it. No command file re-implements classification, planning, the
readiness gate, or execution — those belong to the organs.

## The command tiers

**1. Real conductors** — route straight to an existing agent in
`agents/conductors/` (`AGENTS.md` is authoritative):

| Command | Agent | Chain |
|---------|-------|-------|
| `/intake` | Intake Agent | `bin/pyauto-brain intake` → files a PyAutoMind prompt (**before** `start_dev`); `census`/`dashboard` = backlog inventory / `PyAutoMind/dashboard.md` |
| `/batch` | Batch Agent | `bin/pyauto-brain batch` → the BatchDecision for one unattended shift, budgeted in review minutes; proposes only — the human's shift brief launches it; the watcher's digest reports what came back |
| `/community` | Community Agent | `bin/pyauto-brain community` → scan/triage the Discussions hub + user-filed issues/PRs (read-only surfaces) → session drafts replies for human approval → answer in the thread, or `/start_dev_for_user` for a report with a reproducer |
| `/feedback` | Community Agent (session-side drafting) | Current session or explicitly selected logs → user-reviewed feedback draft → human submits to the existing Discussions hub; no CLI scan, new conductor or automatic posting |
| `/feature` | Feature Agent | `bin/pyauto-brain feature` → `start_dev` → `ship_*` |
| `/bug` | Bug Agent | `bin/pyauto-brain bug` → `start_dev` → `ship_*` (health mode → vitals + Heart issues) |
| `/refactor` | Refactor Agent | `bin/pyauto-brain refactor` → `start_dev [--auto]` → `ship_*` (behaviour-preserving; default-safe) |
| `/workspace` | Workspace Agent | `bin/pyauto-brain workspace` → WorkspaceDecision (plan/survey example authorship) → `start_dev` → `start_workspace` → `ship_workspace` |
| `/docs` | Documentation Agent | `bin/pyauto-brain docs` → DocsDecision (surface, target repo, WRITING_STYLE.md template, siblings in step; tutorial prose deferred to `/workspace`) → `start_dev` (work type `docs/`); `docs audit <page>` scores a page read-only |
| `/eyes` | Eyes Agent | `bin/pyauto-brain eyes` → survey/review a visualization workspace's figures; render via its `gallery_run.sh`; accepted critiques → `/intake` → `start_dev` |
| `/profiling` | Profiling Agent | `bin/pyauto-brain profiling` → campaign/ingest/triage plans over the autolens_profiling workspace |
| `/cortex` | Cortex Agent | `bin/pyauto-brain cortex pull` (laptop) → every active project pulled through its own sync CLI, its `jobs` output verbatim; `bin/pyauto-brain cortex checkin` (anywhere) → stamp, re-render the board, push the ledger and read it back by project — Now, runs, the last entries (`census`/`dashboard`/`issue` are the verbs beside them); it records cluster facts and the human's words with `scripts/cortex.py`, never a verdict of its own; a run is submitted only on the human's ask |
| `/hygiene` | Hygiene Agent | `bin/pyauto-brain hygiene` → perf/tidy/noise/deps/docs/docstrings upkeep plans; delegates fixes to refactor/bug/feature |
| `/build` | Build Agent | `bin/pyauto-brain build` → vitals faculty → Heart → PyAutoHands |
| `/health` | Health Agent | `bin/pyauto-brain health` loop → vitals faculty → Heart → GREEN |
| `clone` | Clone Agent | `bin/pyauto-brain clone` → CloneDecision; a birth only under `--apply --mode lightweight-seed`, behind the human's clone-mode and repo-creation answers (skill only, no slash command) |
| `release` | Release Agent | `bin/pyauto-brain release` → the Build Agent's release mode (single gate); `rehearse`/`validate`/`nightly` beside it; a manual release stays human-authorized (skill only, no slash command) |

**2. Work-type entries** — no dedicated conductor exists **yet**, so these route
through the Brain dev-flow with their PyAutoMind work-type fixed. Still through
the Brain (via `start_dev` → Feature Agent), so nothing is bypassed:

| Command | PyAutoMind work-type |
|---------|----------------------|
| `/research` | `research/` |

(`/docs` graduated to a real conductor — the Documentation Agent,
`agents/conductors/docs/` — and now sits in tier 1 above; it defers tutorial
science prose to the Workspace Agent.)

(`/refactor` graduated to a real conductor — the Refactor Agent,
`agents/conductors/refactor/` — and now sits in tier 1 above.)

These are honest doors — they do **not** pretend an agent exists that doesn't,
and a dedicated conductor is added only on demonstrated need, never for
symmetry. The taxonomy they tag is `PyAutoMind/ROUTING.md`.

**3. Router + debug door:**

- **`/route <free text>`** — the natural-language door (the "look at this" path):
  infer the work-type from the request and dispatch to the matching command
  above. This is the primary interface; the verbs are typed shortcuts into it.
- **`/brain <agent> [args]`** — explicit, un-veneered passthrough to
  `bin/pyauto-brain` for debugging. Free-text `/brain` defers to `/route`.

**4. Composition doors** — orchestrate existing doors + workspace-ops scripts;
own no agent and re-implement no reasoning (all judgment defers to the doors they
call, so the Brain is not bypassed):

- **`/prm`** — the wrap-up door and **full task close-out**: *"PR, CI green, then
  merge"* — the last thing a human types for a task. Watches the feature PR's
  checks until **every** workflow run and **every** matrix leg for the head sha is
  green, merges in library-first order, then closes the task out end to end:
  Shipped comment, issue closed, `lifecycle.py record` moving the prompt
  `active/` → `complete/` (claim released, Mind pushed), the Mind's
  `dashboard.md` reconciled and regenerated in that same commit,
  `worktree_remove`, merged branches deleted, and a ledger of what it did.
  Typing `/prm` authorizes all of it, so it does not stop to ask again. The
  dashboard leg is the one thing here nothing else covers: `dashboard_refresh.yml`
  self-heals a stale *render*, never a prompt the merge finished and nobody
  retired, so a close-out that skips it is how shipped and half-shipped tasks
  pile up on the page as pickable backlog. Owns no gate of its own — it refuses on
  red/pending/conflicting checks, an unmerged upstream library PR, an unmerged
  sibling branch (the shipped-in-waves trap), or a `worktree_remove` refusal, and
  asks exactly once before deleting a worktree holding irreplaceable data
  products. Mostly `gh`, so the merge/issue half runs on the CLI, mobile Claude
  Code chat and Codex alike; the worktree half is local-only and is reported as
  outstanding elsewhere.

- **`sampler_pipeline`** — the ingest → prototype → profile → promote trial of a
  new non-linear sampler: reason with the samplers faculty, then do each stage
  as ordinary dev work through `/start_dev` → `ship_*`. Promotion to a PyAutoFit
  `NonLinearSearch` is the last stage, not the first.

- **`reduction_pipeline`** — the research → handoff → promote → write-up → gate
  route from a `reduce_<instrument>_<filter>` Cortex project to PyAutoReduce and
  its autoreduce_workspace example. Each finding is filed through `/intake` and
  built through `/start_dev` → `ship_*`; the human rules the maturity rows.

- **`/queue`** — keep `PyAutoMind/queue.md`, the human's ranked list, from
  chat (PyAutoBrain#640; its only writer). In a chat that ran `/queue`, a pasted
  prompt, prompt path, title or dashboard 📋 line (`Use the start-dev skill.
  <path>`) means **add to the queue — never start dev, plan or build**, and
  `/route` must not send it to `start_dev`. Verbs: add (note, place), remove
  (to `## Retired`, `shelved-as:`), move up/down/top/bottom/to n, show. The
  edit is the Mind's `scripts/queue_edit.py` in a temporary worktree detached
  on `origin/main`, committed with `prompt_sync_push`, then `lifecycle.py
  check`. The dashboard only reads the queue (★ and rank on each queued task).

- **`/questions`** — clear `PyAutoMind/questions.md`, the inbox of questions
  shift workers parked on (PyAutoBrain#645; the one chat writer). A sitting
  goes oldest first: answer (posted on the question's issue as the human,
  then appended to the task's prompt so the next shift resumes it), later
  (defer), drop (the task is shelved) or skip. A pasted `Use the questions skill. Q17`
  (the dashboard's 📋) opens that question — **never start dev**. Writes through
  the Mind's `scripts/questions_edit.py` in a temporary worktree detached on
  `origin/main`, committed with `prompt_sync_push`, then `lifecycle.py check`,
  as `/queue` writes the queue.

- **`/shift`** — launch one shift that runs Growth (dev work) and Homeostasis
  (maintenance) together (physiology-life p6c, PyAutoBrain#843): `batch brief
  --new <slot> --processes growth=N,homeostasis=M` composes one brief with both
  blocks, `brief --check` checks it, and the door shows each process's share,
  tasks and merge split in plain words ("Growth may merge 4 glance tasks
  unattended"), takes the heart-ack in the human's words and pushes on their
  "Go." A thin door over `/batch`'s launch steps, which it links. `/shift --cloud`
  runs one from a cloud session, where no watcher runs: the chat supervises any
  of the live processes itself through `pyauto-brain autonomic` (`skills/shift/cloud.md`).

- **`/cockpit`** — watch a running shift from chat and steer it
  (PyAutoBrain#646). Codex reads in the current turn; Claude uses one Monitor on the canonical `batch watch --stream`
  command, inside the shift's window, re-armed only at `segment-end`; the one
  watch a session may hold (Mind `policy/shift_cockpit_watch.md`, enforced by
  the end-at-deliverable hook). Steering is one comment on the shift issue from
  the human's login: `/pause`, `/resume`, `/drop`, `/stop`, `/kill`, `/cap`,
  `/add` (`/stop` and `/kill` confirmed first). In a chat that ran `/cockpit`, a
  pasted prompt, prompt path, title or dashboard 📋 line means **`/add` it to
  the shift — never start dev**, and `/route` must not send it to `start_dev`.
  Questions go to `/questions`. When more than one of `/queue`, `/questions`
  and `/cockpit` ran in one chat, a paste is asked about, never guessed.

- **`update_issue`** — post a progress update (commits, summary, what is left)
  to the active task's GitHub issue, read from the PyAutoMind registry. The
  dev-lifecycle's progress leg; `start_dev_for_user` calls it at milestones.

**5. Maintenance doors** — periodic sweeps that reason about accumulated debris
and then execute their own cleanup after per-bucket human confirmation. They own
no agent, but unlike the composition doors they *mutate*, so each is
audit-first and confirmation-gated:

- **`/repo_cleanup`** — git debris across the canonical checkouts and worktrees:
  stale feature branches, `[gone]` tracking refs, stashes, dirty checkouts,
  orphan worktrees. Local-dev only (needs the checkouts). The Hygiene Agent's
  `tidy` mode is its front door; this skill is the executor.
- **`/issue_cleanup`** — the GitHub **issue trackers**: audit every open issue
  against the PyAutoMind completion records and merged PRs, bucket them
  (shipped / weak evidence / deliberately open / in flight / external /
  unreconciled), close only what a human confirms. Runs anywhere `gh` is
  authenticated, including mobile/Codex. Closing needs **two independent
  evidence legs**, and the record header *key* decides meaning — `issue:`
  completes, `followup-issue:` / `parent-issue:` / `plan:` mean the record
  *spawned* a still-open issue. The Brain board surfaces the open-issue count
  and points here; the audit itself stays this door's job.

- **`/ci_speedup`** — the **CI clock**: the slowest smoke scripts, unit tests
  and workflow gates, read off the Heart board's published timings by the
  Hygiene Agent's `ci` mode (`pyauto-brain hygiene ci`), then fixed one item
  at a time through `/start_dev` → `ship_*` — a smoke-profile override, an
  in-script reduction, a cache or workflow change — with the number re-timed
  under the smoke profile before it ships. Never demotes or skips a script to
  get the number down (a coverage decision, a human's), never touches the
  likelihood compute (`/profiling`'s), and a *slowdown* row is `/bug`'s.

These are complements, not overlaps: `/repo_cleanup` never touches issues,
`/issue_cleanup` never touches git, `/ci_speedup` touches neither. Neither handles **external** users' issues —
that is `/community`, whose drafts stay human-approved.

Codex skills also expose the read-only faculties directly — `vitals`, `review`,
`memory`, `sizing`, `samplers`. Faculties and the two skill-only conductors gain
no slash command; `brain` remains Claude's low-level passthrough.

## How these are installed

Each command directory keeps `<verb>.md` as its canonical command body and may
add a thin `SKILL.md` discovery wrapper. `bin/install.sh` treats the two files
independently: it installs the command into `~/.claude/commands/` and the skill
into both `~/.claude/skills/` and `~/.codex/skills/` (using the skill's
hyphenated frontmatter name for Codex). This file (`COMMANDS.md`)
sits at the `skills/` root, so the directory scan skips it; it is reference-only.
Keep wrappers and command bodies short and keep shared architecture prose here
(guarded by `bin/check_skill_line_counts.sh`).
