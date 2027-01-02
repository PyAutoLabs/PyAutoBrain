# Physiology: processes and Life

The organism is described in three layers:

- **Anatomy** is the organs, one repository each. The Mind's `repos.yaml`
  lists them.
- **Cognition** is the Brain's agents: conductors that decide and act, and
  faculties that only give an opinion. The router, `bin/pyauto-brain`, lists
  them.
- **Physiology** is the work that runs in cycles: the processes, and
  Autonomic (master orchestrator), which supervises them.

**Life** is the processes running together, one cycle per shift.
**Consciousness** is a name kept for later: setting goals and reflecting
without you. The process called Reflection is something else. It reviews our notes
on a topic you name.

This page is about the third layer.

## The processes

Each process has a physiology name and a plain one. You always see the two
together, as in "Growth (dev orchestrator)".

A process works for software or for science, never both. They may share code. (Human
decision, 2026-12-24.) Reflection (knowledge review orchestrator) works for neither: it
is the first process for knowledge, which is what PyAutoMemory holds. (Human decision,
2026-12-29.)

Two more are pilots, both for software only. You run them by hand, and they are not in
the list below. [Metacognition](metacognition.md) challenges the evidence behind our
software and methods. [Consolidation](consolidation.md) turns finished software work
into lessons.

<!-- physiology_sync:begin -->
| Process | What it does | Status |
|---|---|---|
| **Growth (dev orchestrator)** | Runs development work: named tasks, the queue and the backlog dip. | live |
| **Homeostasis (maintenance orchestrator)** | Keeps the organism healthy from the boards' findings: hygiene, timing, noise and keep-Heart-green work. | live |
| **Metabolism (science orchestrator)** | Will run science work. | planned |
| **Adaptation (experiment orchestrator)** | Runs experiment campaigns: picks the eligible, carded Pulse and Insight campaigns the brief names; their boards show them. | live |
| **Remodelling (architecture orchestrator)** | Reviews a library's history for recurring maintenance costs and reports what it finds. It changes no code. | live |
| **Digestion (software waste orchestrator)** | Inspects one area of the software for material that may no longer be needed and recommends what to do. It removes nothing. | live |
| **Reflection (knowledge review orchestrator)** | Reviews how sound our recorded knowledge of a topic is and proposes corrections. It changes no page and does no research. | live |
<!-- physiology_sync:end -->

A **shift** is one unattended working session: you write a short plan for it
(the brief), a background script (the watcher) runs it, and you review the
results afterwards in a summary (the digest). Growth and Homeostasis both run
inside shifts today. The brief says which one with a `process:` line; an
older brief without that line is Homeostasis if it has a `maintenance:`
section and Growth if it doesn't. The digest's first line names the process,
and so does the Mind's dashboard while a shift is running.

Testing is part of Homeostasis, not a process of its own.

Remodelling (architecture orchestrator) runs only the reviews a brief names, in room
nothing else wants. [Remodelling reviews](remodelling.md) explains it. Reflection
(knowledge review orchestrator) does the same for the topics a brief names, and you can
also run it by hand. [Reflection](reflection.md) explains it.

Digestion (software waste orchestrator) runs by hand, or with a share of a cloud shift. The
laptop's watcher cannot run it, so no brief can name it. [Digestion inspections](digestion.md) explains how, and how it differs
from the other processes.

## Autonomic (master orchestrator)

Autonomic (master orchestrator) supervises Life, the processes running
together, within one shift. Until 2026-12-08 it was itself called Life. It has
two halves:

- **Reflexes** are quick health checks that the watcher runs every time it
  looks at the shift. They follow fixed rules and use no AI model.
- **Attention** is a short AI session that starts only when a reflex fires.
  It works out what went wrong, acts, writes a record of what it did, and
  ends.

Every action it takes is recorded, and you mark each one right or wrong in
the shift's digest. What it may and may never do is in the Brain's
[AUTONOMY.md](https://github.com/PyAutoLabs/PyAutoBrain/blob/main/AUTONOMY.md),
under "Autonomic (master orchestrator) and its interventions". It is still
being built.

The reflexes run now, and only report. Each has a threshold. When one is
crossed, the shift's event stream gets a line and the digest's **Reflexes**
section lists it. The eight reflexes are:

- the watcher has stopped ticking (checked from outside, by `batch watch`);
- no worker is running while time, budget and waiting tasks remain;
- the same task is refused tick after tick;
- a worker is stuck waiting at a prompt;
- the Mind checkout has uncommitted changes, cannot be read, or cannot fetch;
- a Mind ledger change was set aside or is still waiting;
- the shift closes early while tasks are still held;
- a worker spends far more tokens than it was given.

`pyauto-brain physiology reflexes` lists them with their thresholds.
`pyauto-brain physiology reflexes --replay <slot>` shows what they would have
said about a past shift.

### Attention: how a session acts

When a reflex fires, the watcher may start one attention session for it. The
session reads the shift's Autonomic log first (`autonomic_log.md` in the
slot), looks into the fault, and acts only by writing two files in the slot:
steering commands, and repair requests. The watcher applies them on its next
tick, as `autonomic`, and refuses and records anything not on its lists. The
session never comments on GitHub and never opens a PR. Its last act is a short
report; the watcher then writes its row and files one bug draft about the
fault. The same fault in a later shift adds one to that draft's `Seen:` count
instead of filing a second draft. When the shift is about to close early with
tasks still held, the close waits for one session to look first.

- Only six reflexes can start a session: a stuck worker, a bad Mind checkout,
  an early close with tasks held, an idle shift with room (a named task
  held only by another task's claim row with no branch counts as work it
  could run), a stuck ledger change, and a refusal that keeps repeating. A silent watcher or a heavy
  token spend never does.
- A shift starts at most three sessions, unless its brief sets
  `attention-cap:`. They share a token allowance taken out of the shift's
  `token-budget:`, never added to it: a tenth of it, unless the brief sets
  `attention-tokens:`. Each session stops after 20 minutes or 150,000 tokens:
  the watcher stops it. No session starts with fewer than 50,000 tokens left
  in the allowance, when 20 minutes plus one tick do not remain before
  `review-at:`, or while the login has expired.
- `attention: off` in the brief keeps the shift report-only. A brief without
  the line has attention on. A brief whose `token-budget:` is 0 gets a
  warning: there are no tokens for attention, so no session can start.
- A session may pause, resume its own pause, drop, lower a cap, kill or stop
  work, or clear the workspace sweep's block. It may never add work. It may also make one of
  five small repairs that can be undone: drop a claim row with no branch,
  release a stale lease, refetch the Mind, exclude a task for this shift, or
  wake the watcher early. A stale lease's worker is stopped before the lease
  is released, and the task is recorded as released, never as done.
- A session still running at its cap, at STOP, at the shift's end or after
  an early close is stopped with `claude stop`; a failed stop is retried.

Each session writes one row to the shift's `interventions.jsonl`. The digest
shows the rows in an **Interventions** table with a blank `ruling` column for
you to mark each row right, wrong, or should have asked. If the same problem
needs a session in two or more shifts, the digest says its fix is overdue.

### A shift from the cloud

The watcher runs only on the laptop. In a cloud session, the chat you start the shift in
is Autonomic for the whole shift. You ask for the shift, see the plan and say go.

- Each process gets a share of the workers' time, and each repository belongs to one
  process. One worker at a time writes to it, and it gets one pull request.
- The shift does not start if a repository is missing, claimed or has an open pull
  request, or if Heart is not green and you have not acknowledged it.
- Health checks look for work that is not pushed, silent or late workers, two writers in
  one repository, and a shift past its end. They use no AI model.
- No new work starts in the last quarter, which is for review and CI.
- It merges and releases nothing. At the end you get one record, with every intervention
  and experiment to rule on together.

Ask for it with `/shift --cloud`. `pyauto-brain autonomic --help` lists the commands.

## One list, kept in one place

The names live in one file, `config/physiology.yaml` in the Brain. Each entry
also says where the process gets its tasks, what runs its work and which
review tiers it may merge without you. To see it:

```bash
bin/pyauto-brain physiology          # a readable list
bin/pyauto-brain physiology --json   # the registry as JSON
```

The other places that show the names are generated from that file: the list
in the Brain's
[ORGANISM.md](https://github.com/PyAutoLabs/PyAutoBrain/blob/main/ORGANISM.md),
the Physiology group on the Brain board, and the dashboard's shift label. To
change a name, edit the yaml and run:

```bash
python3 bin/physiology_sync.py --write
```

The Brain's tests run `bin/physiology_sync.py --check`, which fails if any
generated list no longer matches the file.
