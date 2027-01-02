# The PyAuto organism

The **one canonical page** for the organs, their boundaries, and the call
chain. Every other repo links here instead of restating this — if you are
editing organism prose anywhere else, stop and edit this file.

The organism is an agentic AI ecosystem for **human-led, natural-language
software development**: you describe what you want in plain English, the
organs plan, build, test and release it, and you make every judgment call.

## The organs

| Organ | Repo | Role and boundary |
|-------|------|-------------------|
| **Brain** | PyAutoBrain | Figures out *how* — reasoning, planning, decomposition, routing; hosts the specialist agents. Owns **no state, no health checks, no execution mechanics**. |
| **Mind** | PyAutoMind | Decides *what* — intent, goals, priorities, workflow state, the prompt registry and taxonomy. Also holds the body map (`repos.yaml`, the single source of repo identity). |
| **Cortex** | PyAutoCortex | Keeps track of *what is true* — the science body map (`projects.yaml`) and **one ledger per science project** (`## Now`, the `## Runs` on the cluster, a `## Log` that only gets longer); the science mirror of the Mind (runs and a dated log ↔ prompts and PRs). Not a task tracker: it records cluster facts and the human's words, never a verdict of its own. |
| **Memory** | PyAutoMemory | Long-term knowledge — *what the science says* (literature wikis, concepts, bibliographies). Operational history — *what the organism did* — lives in Mind (the `complete/` records, issues), not here. |
| **Eyes** | PyAutoEyes | Sees *what the figures look like* across the `<lib>_visualization` project repos. Owns the instance registry, the manifest read contract and the dashboard that links to project-owned PNGs. Project repos own producers, render harnesses, figures and manifests; Eyes renders no figures and copies none. The Brain's Eyes conductor drives review and judgment; accepted critiques route through intake, never directly into library plot code. |
| **Ears** | PyAutoEars | The Ears — the community listening organ: owns read-only public conversation collection, the versioned community snapshot contract, coverage receipts and the dashboard. GitHub conversations remain authoritative; Brain’s Community conductor owns judgement, reply drafts and development routing, and Mind owns task state. Never posts replies, labels or issues, exports raw transcripts or private sources, or treats unknown coverage as no work. |
| **Heart** | PyAutoHeart | Determines whether the organism is healthy. `pyauto-heart readiness` is the **authoritative** GREEN/YELLOW/RED "is it safe to release?" gate. An observer: never writes into other repos, never triggers Build. |
| **Hands** | PyAutoHands | Builds and releases — packaging, tagging, notebook generation, PyPI via `release.yml`. A pure executor: runs no readiness checks and never re-derives a gate decision. |
| **Pulse** | PyAutoPulse | Feels *how fast the organism runs* across the `<lib>_profiling` project repos. Owns profiling campaign intent and pending domain tasks, the profiling instance registry, the versioned `profiling-summary` read contract, the ingest receipts (resolved commit per project per render) and the cross-project board. Validates the exchange contract only; project repos own producers, results, pins, drift policy and their own Pages page. Never moves pins, combines unmatched timings, applies the compile threshold to runtime, computes an ecosystem-wide speed score or issues a readiness verdict; the Brain's profiling conductor (`triage`) is the only judge. |
| **Insight** | PyAutoInsight | Owns inference campaign intent and pending domain tasks, the cross-project inference instance registry, versioned `inference-summary` read contract, ingest receipts and evidence dashboard. Projects own execution, producers and raw samples; Cortex owns scientific run records, observations and human conclusions; Mind owns bounded implementation lifecycle and repository claims. Never infers scientific acceptance from execution, ranks incompatible runs or submits compute on refresh. |
| **Broca** | PyAutoBroca | Owns assistant evidence — evaluation history, collection receipts and the assistant upkeep board (public, so committed evidence must be publishable: no raw transcripts or private data). Public assistants keep their definitions and runners and never depend on Broca; Brain interprets the evidence and routes accepted changes through Mind. Missing or incomparable results never establish a pass, and Broca never launches model or HPC campaigns. |
| **DNA** | PyAutoDNA | Owns software-stack specifications, environment inventory receipts, compatibility decisions, upgrade campaigns and adoption history across local, RAL and CI. Brain coordinates updates; Heart owns validation/readiness; Hands owns release execution/provenance; Nerves owns runtime compatibility. Package repositories remain authoritative for requirements. Collection never upgrades an environment or treats missing observations as passing evidence. |
| **Nerves** | PyAutoNerves | The configuration/serialization layer (`autonerves`) — layered config with overrides, the workspace↔library version handshake, `test_mode`, FITS/JSON I/O. Connects the organism's conventions to every library; the base layer the scientific libraries all import. |
| **Gut** | PyAutoGut | Owns the lifecycle of *condemned self-material* — stale branches, stashes, dead code/tests. Holds each as a durable, recoverable git ref through a transit window and **voids** it on a sweep. The storage mirror of Memory (retention ↔ release); the hygiene conductor drives it, as vitals reads Heart. |

*Hands* and *Build* name the **same organ** (PyAutoHands) throughout this
document: the organ is the **Hands**, and *Build* is the call-chain step it
performs. (The Hands repo was renamed PyAutoBuild → PyAutoHands; the *Build*
call-chain shorthand and the `autohands` package/CLI keep their names. The
Nerves repo was likewise renamed PyAutoConf → PyAutoNerves, its package
`autoconf` → `autonerves`.)

The scientific libraries (PyAutoFit, PyAutoArray, PyAutoGalaxy, PyAutoLens) and
the workspaces are **capabilities the organism uses, not organs**. The full
inventory is `PyAutoMind/repos.yaml`.

## Routing campaign information

Route information by what it describes, not by how long it should be kept.
Inference campaign intent, coverage and evidence presentation belong to **Insight**;
profiling campaign intent, timings and drift presentation belong to **Pulse**.
The corresponding `*_inference` and `*_profiling` project repositories remain
canonical for protocols, detailed results and measurement provenance. Cortex
retains scientific run records, observations and human conclusions; Mind retains
bounded implementation tasks and completion history. Performance code changes
belong in the affected code repository, linked to their profiling evidence.

**Memory** retains reusable scientific or methodological lessons and short links
to those owners. Do not copy campaign counts, per-search status tables, timings or
pending work into Memory as a second campaign record. Before replacing an existing
summary with a pointer, verify that its evidence is preserved at a merged,
reachable destination; retain historical provenance until that is true.

## Responsibility roles

**Library, project and organ** name responsibilities, not levels in a strict
containment tree. A **repository** is the versioned container for those
responsibilities; it is not a separate middle level.

| Role | Responsibility | Examples |
|------|----------------|----------|
| **Library** | Reusable capabilities, their APIs and behavioral contracts. | The scientific libraries and the `autonerves` package. |
| **Project** | Concrete applications, examples or measurement environments; their producers, execution details and local artifacts. | User workspaces, tutorials, profiling, inference and visualization repos. |
| **Organ** | An organism-wide responsibility with explicitly owned state or effects and interfaces to other roles. | Mind's development intent, Cortex's science records, Eyes' cross-project view. |

Relationships can cross these roles: several projects can use one library,
and several organs can read evidence from one project. Nerves is an organ
that also supplies a library package. Eyes demonstrates a project-to-organ
read contract; it does not make evidence aggregation the definition of every
organ or move project producers into the organ. Cortex retains science
records and the human's observations; project artifacts do not replace them.

**Workspace** retains its established meaning for example/tutorial projects
and, when qualified, a local checkout environment. The broader project role
can include workspace-family, `howto` and `project` categories without renaming
them.
The category in `PyAutoMind/repos.yaml` still selects the repository's existing
workflow and validation/release contract, as described in the
[category contract](docs/satellites.md). In particular, the `project` category's
"no release mechanics" expectation does not transfer to every repo serving a
project role. A responsibility role is not a `category: project` filter or a new registry
field. The body map's existing `role` and `public_role` strings remain descriptive
text, not a responsibility-role classification.

## The call chain (always this order)

```
Brain  →  Heart (gate)  →  Build (execute)
```

The Brain asks `pyauto-heart readiness --json`, reasons over the verdict, and
only on **GREEN** triggers Build. Heart never triggers Build; Build never
re-derives a decision the Brain already made. A development ship asks the
scoped gate instead, `pyauto-heart readiness --dev --repos A,B --json` (the
branch's repos and their dependants; STALE never passes — PyAutoHeart#340).

## Agents: conductors and faculties

Brain agents live in two tiers, split by one question — *does it act, or only
opine?*

- **Conductors** (`agents/conductors/<name>/`) — front-door agents a human
  drives; they decide **and** act, delegating execution to the organs.
- **Faculties** (`agents/faculties/<name>/`) — read-only opinions the
  conductors consult; they judge and stop, never dispatch or mutate.

The consult graph is a DAG: **conductors consult faculties; faculties read
their sensor organ; only the vitals faculty talks to Heart.** A conductor never
*consults* another conductor — if it wants one's opinion, that opinion should
be a faculty. (A conductor may *delegate execution* to another conductor's
organ, which is the normal Brain → organ chain, not consultation.)

Keep the conductor set small and human-meaningful (bounded by the verbs a
human types); let faculties multiply behind them.

## Physiology: processes and Life

The organism is described in three layers:

| Layer | What it is | Where it is listed |
|-------|------------|--------------------|
| **Anatomy** | The organs, one repo each. | The body map, `PyAutoMind/repos.yaml`. |
| **Cognition** | The Brain's conductors (decide and act) and faculties (read-only opinions). | The `bin/pyauto-brain` rosters. |
| **Physiology** | Processes that run in cycles, supervised by Autonomic (master orchestrator). | The registry, `config/physiology.yaml`; `pyauto-brain physiology` lists it. |

The processes are always written with their descriptive name beside them.
The list below is generated from `config/physiology.yaml` by
`bin/physiology_sync.py --write`; edit the yaml, never the list.

<!-- physiology_sync:begin -->
- **Growth (dev orchestrator)** runs development work: named tasks, the queue and the backlog dip. Status: live.
- **Homeostasis (maintenance orchestrator)** keeps the organism healthy from the boards' findings: hygiene, timing, noise and keep-Heart-green work. Status: live.
- **Metabolism (science orchestrator)** will run science work. Status: planned.
- **Adaptation (experiment orchestrator)** runs experiment campaigns: picks the eligible, carded Pulse and Insight campaigns the brief names; their boards show them. Status: live.
- **Remodelling (architecture orchestrator)** reviews a library's history for recurring maintenance costs and reports what it finds. It changes no code. Status: live.
- **Digestion (software waste orchestrator)** inspects one area of the software for material that may no longer be needed and recommends what to do. It removes nothing. Status: live.
- **Reflection (knowledge review orchestrator)** reviews how sound our recorded knowledge of a topic is and proposes corrections. It changes no page and does no research. Status: live.
<!-- physiology_sync:end -->

**Life** is the processes running together: one cycle per shift.
**Autonomic (master orchestrator)** supervises Life within one shift. It has
two halves: **reflexes**, deterministic health checks in the watcher's tick
with no LLM in them, and **attention**, a session started only when a reflex
fires, which diagnoses, acts, writes an intervention record and ends.
**Consciousness** is reserved for future autonomous goal-setting and
reflection, which is not the process called Reflection: that one reviews recorded
knowledge on a topic a human names. (Renamed by the human 2026-12-08: the master was called Life.)

Status today: Growth (dev orchestrator) and Homeostasis (maintenance
orchestrator) run as one loop in `agents/conductors/batch/`; a brief's
`process:` line (or, without one, a `maintenance:` block) says which, and the
watcher tags every event, the counters and the digest with it. Each has a
contract module in `agents/physiology/` that answers for it by delegating to
that loop. Adaptation (experiment orchestrator) is live as a block under a
brief's `processes:`: its contract module (`process_adaptation.py`) reads the
Pulse and Insight campaign boards and names the eligible campaigns the block
names, and the watcher runs their steps beside the other tasks. Metabolism (science orchestrator)
is planned. Remodelling (architecture orchestrator) has a contract module
(`process_remodelling.py`) and a read-only executor that can never merge. A shift
runs it only when its brief names reviews, and only in room nothing else wants.
Reflection (knowledge review orchestrator) runs the same way
(`process_reflection.py`), for the PyAutoMemory topics a brief names, and also by hand.
It is the one process in the knowledge domain. It reads PyAutoMemory and writes only
proposals, to the Mind.
Digestion (software waste orchestrator) has a contract module
(`process_digestion.py`) and the same read-only executor. It is live in two places: a
person runs it with `pyauto-brain digestion`, and a cloud shift can give it a share. The
watcher has no runner for it, so no brief can name it.

Four processes touch the same code and each asks its own question. Homeostasis asks
whether it is healthy now, Remodelling whether its shape keeps costing us, Digestion
whether we still need it, and Growth makes the change a human approved. Only the
Gut, driven by Hygiene, eliminates condemned material: Digestion recommends, and has no
deletion path of its own. `docs/concepts/digestion.md` "Who does what" has the detail.

Autonomic (master orchestrator) is being built by the physiology-life epic
(`PyAutoMind/draft/feature/pyautobrain/physiology_life_epic.md`). Its
reflexes run and report only: eight checks in `agents/physiology/_reflexes.py`,
each with a set point, write `anomaly` events and the digest's Reflexes
section; the watcher's own silence is read from outside by `batch watch`. Its
attention's rules and record are in `agents/physiology/_attention.py`: which
reflexes earn a session, the caps and token sub-budget, the fixed list of
repairs, and the `interventions.jsonl` record the digest's Interventions table
shows. The watcher starts such a session for a new anomaly those rules admit
(`_orchestrator.attend`), unless the brief says `attention: off`. In a cloud shift the
supervising chat does this work itself (`agents/physiology/_cloud_shift.py`).

Vocabulary: a shift is one circadian cycle, a shadow shift is dreaming, and
the M3 gate is maturation.

The processes stay inside the Brain until Physiology is cut out; then the
Brain keeps the rules and Physiology keeps the loops. What Autonomic (master
orchestrator) may and may never do is `AUTONOMY.md` "Autonomic (master
orchestrator) and its interventions — 2026-12-07".

## No new organs by default

New capability grows as a **faculty** (cheap: one directory, one doc, one
script), not as a repo. A new organ costs an `AGENTS.md`, install wiring, a body-map row and boundary prose — it must earn that by
owning state or effects no existing organ can. Capabilities keep earning
organ status that way; the first five were these. Configuration/signalling is the **Nerves**
(PyAutoNerves), the base config/serialization layer every library imports — new
config surfaces belong there, not in a new organ. Keeping track of what is
true is the **Cortex** (PyAutoCortex), the second organ to earn it: it owns
state no organ owned before — the science body map and the per-project
ledgers — so science runs and the human's notes on them belong there, not in
the Mind. Seeing what the software shows is the **Eyes** (PyAutoEyes): it owns
the cross-project instance registry, manifest read contract and dashboard.
Each visualization project retains its render harness, figures and generated
manifest; the organ reads those manifests and links to the figures. The
Brain's Eyes conductor owns review and judgment. Feeling how fast the software
runs is the **Pulse** (PyAutoPulse), the fourth: the same layering over the
`<lib>_profiling` project repos — it owns the profiling instance registry, the
versioned `profiling-summary` read contract, the ingest receipts and the
cross-project board, while each profiling project keeps its producers, results
and drift policy and the Brain's profiling conductor stays the only judge. Community listening is the **Ears** (PyAutoEars), the fifth: it owns the
versioned public conversation snapshot, collection coverage receipts and board.
GitHub owns conversations; Brain owns judgement and approved response routing;
Mind owns tasks. Unknown or stale coverage never becomes a no-work claim.

**Insight** (PyAutoInsight) owns inference campaign coordination and pending
domain tasks, plus its inference exchange contract, instance registry, receipts
and evidence board. It uses project drivers and existing Brain routes, with no
new conductor. Cortex remains authoritative for scientific records and
conclusions; Mind retains implementation lifecycle and claims. A dashboard alone does not
waive the state-or-effects requirement for a new organ. The human interaction
layer is the command surface (`/route` + the verb commands), which is part of
Brain.

## Software-stack identity and adoption

DNA owns the persistent environment registry and immutable stack specifications,
plus support rationale, inventory receipts and upgrade/adoption history. This is
state distinct from runtime configuration in Nerves and readiness in Heart.
Source checkouts are identified by commit and dirty state; published wheels by
version and source provenance; workspace declarations are compatibility floors.
Frozen source version stamps are not compared to wheel versions as an equality
check. Upstream availability, declared compatibility, tested combinations,
recommended stacks and observed installations remain separate facts.

Brain coordinates proposals using DNA records and existing development/release
workflows. Heart retains the authoritative validation and readiness verdict;
DNA links evidence without re-deriving it. Hands retains release execution and
provenance. Mind tracks implementation tasks. Project campaigns retain their
original stack identity; adoption changes the default for new work only through
an explicit operation. Dashboard refreshes collect and render, never install,
submit compute or mutate live environments.

## Broca — assistant evidence

PyAutoBroca owns assistant evaluation history, collection receipts and the
assistant upkeep board. Broca is a public repository; committed evidence must be
suitable for publication, with raw transcripts and private project data excluded. Public assistants retain definitions and reproducible
runners, remain independently usable, and never depend on Broca. Brain interprets
evidence and routes accepted changes through Mind; Cortex retains science
records, Heart retains readiness. Benchmarks and maintenance inventory are
separate evidence kinds. Missing or incomparable results never establish a pass.
Broca's board consumes the shared presentation contract; its public board registration
links to the GitHub Pages dashboard. Broca’s Actions workflow publishes only the
rendered saved snapshot, without collecting evidence or advancing its freshness. Broca does not automatically launch model or HPC campaigns.
