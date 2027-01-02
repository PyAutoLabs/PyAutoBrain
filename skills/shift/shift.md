# /shift — one shift, two processes

A shift can run two processes in one loop (physiology-life phase 6): **Growth**,
the dev orchestrator (the goals, `queue.md` and the dip), and **Homeostasis**,
the maintenance orchestrator (the maintenance writer's generated prompts). Each
gets a share of every budget: tokens, sessions and merges (ruling 1). This door
composes that brief, shows the human what each process will do, and pushes it on
their "Go." Everything else is `/batch`'s: read [`../batch/batch.md`](../batch/batch.md)
"The three things a human says", and follow
[`../batch/reference.md`](../batch/reference.md) "Launching a shift brief" for
the check, the heart-ack and the push. Constraints and why: `agents/conductors/batch/AGENTS.md`.

Shared routing context: `PyAutoBrain/skills/COMMANDS.md`.

Choose providers when composing the brief. Both default to Claude. For mixed
shifts add `--worker-backend codex --codex-model MODEL` to `batch brief --new`.
For Codex-only shifts also add `--support-backend codex`. Use the operator's
model selection. Show both providers and the dispatch budget before Go.
[Run the matching prerequisite check](../../docs/codex_orchestrator.md).
The chat client does not change an existing brief.

**`/shift --cloud`**, or any shift asked for in a cloud session: follow
[cloud.md](cloud.md) instead of this page. No watcher runs there, so this chat supervises.

**`/shift --recovery`** composes and launches nothing. It gives each reason Heart is
RED for an owner and a next step. Preview it with `bin/pyauto-brain batch recovery`,
with `timeout: 600000`, and relay it as step 3 says. If they want it kept, run it from a temporary Mind
worktree on `origin/main` with `--write --mind <mind-worktree>`, commit the files it
names, push them to Mind `main`, and stop. That push launches nothing.

## 1. Ask for what only the human decides

- **The shares.** `growth=N,homeostasis=M`, whole percents that sum to at most
  100. If they did not say, offer 70/30 and ask.
- **An Adaptation share, only if they want a campaign run.** Add `adaptation=K`
  (homeostasis then optional) and ask which campaign(s): `--campaigns <id>[,<id>]`,
  eligible on the Pulse or Insight board (`pulse:<id>`/`insight:<id>` if both
  hold it). Never pick one for them; Adaptation merges nothing. An
  Adaptation-only shift is `--processes adaptation=K --campaigns <ids>`
  (growth and homeostasis then optional): no Growth block, no queue.md task.
  If they want Adaptation to choose its own work, name `pulse:self-directed` or
  `insight:self-directed`: planned tasks go first, then its top suggestion.
  `pyauto-brain adaptation suggest` shows what it would pick.
- **`review-at:`**, when they expect to be back. Never infer it.
- **Live or shadow.** Live by default; `--shadow` makes the whole shift
  propose only.

## 2. Compose

From a temporary Mind worktree on `origin/main` (the maintenance writer files
and closes drafts there, never in the shared checkout):

```bash
bin/pyauto-brain batch brief --new <slot> --processes growth=N,homeostasis=M \
  --review-at <ISO> --mind <mind-worktree> --home "$PYAUTO_ORCHESTRATOR_HOME" \
  --out <mind-worktree>/batches/<slot>.md [--shadow]
```

First it runs the same recovery pass, whatever the shares. When Heart is RED this takes
about a minute and can take 7, so give the command the longest limit, `timeout: 600000`
(10 minutes). It ends the brief with `## Recovery` and prints it. The incident record,
tasks and questions it names are in the worktree: push them with the brief. A compose
with `--shadow` files them too, as it does the maintenance drafts.

It writes one brief: goals.md's goals then the maintenance goal, Growth's block
(the dev composer's named tasks, `backlog: scoped` and the keep-Heart-green
lane), Homeostasis's block (the generated prompts and `maintenance:`), the dev
lanes, and `merge-cap: 5`. A live brief gets its shift issue. It prints one
line per process with its share of each budget. With `adaptation=K
--campaigns <ids>` it adds an Adaptation block (`share:` and `campaigns:` only)
and refuses an unknown, ineligible or twice-named campaign with why; relay that.
The boards are read beside the main Mind checkout, so the temporary worktree
needs none. Eligibility is checked here and at Go; mid-shift a parked campaign
only stops Adaptation's picks.

## 3. Check and show the plan

Run `bin/pyauto-brain batch brief --check <file>` (reference.md, same section).
Relay its refusals and warnings as written, then show the plan **per process**:

- each process's share, sessions, tokens and merges, from the check's
  `process …` notes;
- its named tasks with tier and Witness (Homeostasis's are the check's
  `maintenance task:` lines; Growth's are its named tasks and dip);
- the forecast review minutes against the **one** `review-minutes:` budget
  (ruling 4: review is never split), from `bin/pyauto-brain batch plan
  --brief <file>` ("Planned: N review-minutes"); say which members are each
  process's;
- **the merge split in plain words**, from the same notes: "Growth may merge 4
  glance tasks unattended; Homeostasis may merge 1." The cap is split by share,
  so if that is not what they want, they change the shares or `merge-cap:`
  before Go. Merge budget an idle process does not use can move to the other
  during the shift; nothing raises the total.

Then relay the check's **Unblock before Go** table as it is printed. Each row
is something only the human can clear (a ruling, a claim, the unmerged PRs of
a claim whose status says `awaiting-merge` or `awaiting-review`, which wait on
`/prm`, an epic with no next-phase draft), with the drafts and queue entries it
holds and the action that clears it. The rows with the most drafts held come
first. If a `brief.goals:` warning says a goal has nothing this shift can do
for it, say so beside the table. Neither one changes the check's result; the
human decides whether to clear anything before Go.

Then relay `## Recovery` in plain words: what is failing, who has it, what happens
next, and any question for them. Say if Heart, GitHub or the record could not be read,
or if the pass failed. It acknowledges nothing: step 4 is the same with or without it.

## 4. Heart, in the human's words

When the check refuses for Heart, ask the human to acknowledge the reason set
for this shift and write their words as `heart-ack:` (batch.md, "Go.", step 1).
A reason about the release alone needs no acknowledgement (ruling of 2027-01-02).
Re-run the check until it passes.

## 5. Stop at Go

Wait for the human's "Go." Then push the brief exactly as reference.md
"Launching a shift brief" says (pushing is the launch), confirm what launched,
and stop. The watcher finds it on Mind `origin/main`; a brief pushed from the
phone or another machine opens within about 5 minutes (AUTONOMY.md, amendment
2026-12-09). To watch it, load `/cockpit` in this chat. Mid-shift,
`/add <task> <process>` puts a task in a named block; without a process it
joins Growth.

## Never

- Push without the human's "Go." in this conversation.
- Write a `heart-ack:` the human did not say, or reuse an earlier shift's.
- Hand-edit a second `process:` or `maintenance:` block into a brief: processes
  are blocks under one `processes:` key, and the composer writes them.
