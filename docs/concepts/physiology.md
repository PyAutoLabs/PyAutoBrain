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

Growth and Homeostasis run today as one loop, the shift watcher. A shift
whose brief has a `maintenance:` block is Homeostasis; any other shift is
Growth. The Mind's dashboard labels a running shift with its process.

There are four processes and no fifth. Testing is part of Homeostasis.

## Life (master orchestrator)

Life supervises the processes within one shift. It has two halves:

- **Reflexes** are quick health checks that run on every tick of the
  watcher. They follow fixed rules and use no AI model.
- **Attention** is a short AI session that starts only when a reflex fires.
  It works out what went wrong, acts, writes a record of what it did, and
  ends.

Every action Life takes is recorded, and you rule on each one in the shift's
digest. What Life may and may never do is in the Brain's
[AUTONOMY.md](https://github.com/PyAutoLabs/PyAutoBrain/blob/main/AUTONOMY.md),
under "Life (master orchestrator) and its interventions". Life is still being
built.

The words carry on from there: a shift is one circadian cycle, a shadow shift
is dreaming, and the M3 gate is maturation.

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
