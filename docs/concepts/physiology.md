# Physiology: processes and Life

The organism is described in three layers:

- **Anatomy** is the organs, one repository each. The Mind's `repos.yaml`
  lists them.
- **Cognition** is the Brain's agents: conductors that decide and act, and
  faculties that only give an opinion. The router, `bin/pyauto-brain`, lists
  them.
- **Physiology** is the work that runs in cycles: the processes, and Life,
  which supervises them.

This page is about the third layer.

## The processes

Each process has a physiology name and a plain one. You always see the two
together, as in "Growth (dev orchestrator)".

<!-- physiology_sync:begin -->
| Process | What it does | Status |
|---|---|---|
| **Growth (dev orchestrator)** | Runs development work: named tasks, the queue and the backlog dip. | live |
| **Homeostasis (maintenance orchestrator)** | Keeps the organism healthy from the boards' findings: hygiene, timing, noise and keep-Heart-green work. | live |
| **Metabolism (science orchestrator)** | Will run science work. | planned |
| **Adaptation (experiment orchestrator)** | Will run experiments. | planned |
<!-- physiology_sync:end -->

A **shift** is one unattended working session: you write a short plan for it
(the brief), a background script (the watcher) runs it, and you review the
results afterwards in a summary (the digest). Growth and Homeostasis both run
inside shifts today. The brief says which one with a `process:` line; an
older brief without that line is Homeostasis if it has a `maintenance:`
section and Growth if it doesn't. The digest's first line names the process,
and so does the Mind's dashboard while a shift is running.

There are four processes and no fifth. Testing is part of Homeostasis.

## Life (master orchestrator)

Life supervises the processes within one shift. It has two halves:

- **Reflexes** are quick health checks that the watcher runs every time it
  looks at the shift. They follow fixed rules and use no AI model.
- **Attention** is a short AI session that starts only when a reflex fires.
  It works out what went wrong, acts, writes a record of what it did, and
  ends.

Every action Life takes is recorded, and you mark each one right or wrong in
the shift's digest. What Life may and may never do is in the Brain's
[AUTONOMY.md](https://github.com/PyAutoLabs/PyAutoBrain/blob/main/AUTONOMY.md),
under "Life (master orchestrator) and its interventions". Life is still being
built.

The reflexes run now, and only report. Each has a threshold. When one is
crossed, the shift's event stream gets a line and the digest's **Reflexes**
section lists it. The eight reflexes are:

- the watcher has stopped ticking (checked from outside, by `batch watch`);
- no worker is running while time, budget and waiting tasks remain;
- the same task is refused tick after tick;
- a worker is stuck waiting at a prompt;
- the Mind checkout is out of date, has uncommitted changes, or cannot fetch;
- a Mind ledger change was set aside or is still waiting;
- the shift closes early while tasks are still held;
- a worker spends far more tokens than it was given.

`pyauto-brain physiology reflexes` lists them with their thresholds.
`pyauto-brain physiology reflexes --replay <slot>` shows what they would have
said about a past shift.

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
