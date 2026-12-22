---
name: reduction-pipeline
description: Take a data-reduction finding from a science project to PyAutoReduce and its write-up via research → handoff → promote → write-up → gate. Use to start, hand over, promote or write up a reduce_* project.
---

# Reduction Pipeline: Research → Handoff → Promote → Write-up → Gate

The fixed route from a reduction science project to code on PyAutoReduce `main`
and an example a user can run. Each rung is ordinary work through an existing
door; this skill says what must exist before you climb to the next one. Commands,
file names and the evidence rules are in [`reference.md`](reference.md).

Find the rung first: `python3 scripts/cortex.py handoff <project>` in the
PyAutoCortex checkout lists what the project has handed over and where each
finding went.

## 1. Research

A Cortex project named `reduce_<instrument>_<filter>` (for example
`reduce_hst_f160w`), born with `--writeup autoreduce_workspace`. It is
exploratory: scripts may be rough and may use PyAutoLens. Its results count as
evidence for "in research", never as a pass.

**Done when** the project can say what works, what does not, and what
PyAutoReduce should do differently.

## 2. Handoff

Copy [`handoff_template.md`](handoff_template.md) to the project's
`wiki/project/handoff_pyautoreduce.md` and give every finding a row:

- **Kind**: bug (`B1`), feature (`F1`), library (`L1`) or guidance (`G1`).
- **Evidence tag**: `STAR` when stars, blank sky or the reduction products alone
  show it; `LENS` when it needs a lens or galaxy fit. Use both when both do.
- **Evidence** (a path) and **Status**.
- **Routed to**: empty until rung 3.

Write it while the project is live. Guidance goes in the table too, or it is
lost.

**Done when** every finding has a row, a tag and an evidence path.

## 3. Promote

Every row becomes a Mind prompt through `/intake`, one prompt per piece of work
(several rows may share one). Prototype scripts become library features through
`/start_dev` and `/ship_library`: rewritten and tested in PyAutoReduce, never
imported from the project. Fill in `Routed to` as you go. A finding you decide
not to pursue says `none: <reason>`.

**Done when** `cortex.py handoff <project>` shows nothing unrouted.

## 4. Write-up

- **STAR findings**: the instrument's `scripts/<instrument>/start_here.py` in
  autoreduce_workspace, using library code only. It says why the reduction is
  done this way and shows the limits.
- **LENS findings**: one short script in
  `autolens_workspace/scripts/imaging/data_preparation/`, linking back to the
  autoreduce_workspace example.

Both go through `/start_dev` and `/ship_workspace`, after the library work has
merged.

**Done when** the scripts run on PyAutoReduce `main`.

## 5. Gate

The human rules the rows in PyAutoReduce `autoreduce/maturity.yaml`. Propose a
verdict with its evidence and stop; never set `ruled: true` yourself. A bar
passes only when released PyAutoReduce code reproduces the result through the
autoreduce_workspace script; code that is only on `main` waits for a release. The generated status surfaces follow the ruling.

Then retire the project with `cortex.py retire`, on the human's ask.

## Boundary

- PyAutoReduce and autoreduce_workspace never import `autolens` or
  `autogalaxy`. STAR evidence lives there; LENS evidence lives downstream.
- `cortex drift` and `cortex.py retire` warn about a missing handoff file and
  about unrouted or untagged findings. They never block.
- This skill edits nothing outside the dev workflow and submits no cluster run.
