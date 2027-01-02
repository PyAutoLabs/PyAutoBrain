# agents/physiology — the processes behind one contract

The Physiology layer (ORGANISM.md "Physiology: processes and Life") in code.

- `_physiology.py` — the registry as a Python dict. Its block is generated from
  `config/physiology.yaml` by `bin/physiology_sync.py --write`; never edit it by hand.
- `_contract.py` — the questions every process answers: candidates, what a brief
  admits, unattended merge tiers, executor, sources, digest line.
- `_cloud_shift.py` — Autonomic (master orchestrator) in a cloud session, where no watcher
  runs (`pyauto-brain autonomic`, `skills/shift/cloud.md`): the plan and its refusals, one
  writer and one pull request per repository, its own reflexes (`REFLEXES`, `SET_POINTS`),
  interventions, the record and the human's rulings. State is Mind
  `batches/autonomic/<slot>.json`. Its record has `cloud-shift: yes` and never a `brief:`
  block, because the watcher would run that. `_turns` reads its maintenance turns, `batch
  interventions` counts its rows and says which they are, and a `wrong` ruling counts
  everywhere.
- `process_growth.py` — Growth (dev orchestrator).
- `process_homeostasis.py` — Homeostasis (maintenance orchestrator).
- `process_adaptation.py` — Adaptation (experiment orchestrator), phase 15c: reads
  the Pulse and Insight `campaigns.yaml` boards and each task's card (`card_state`,
  `board`); `report` lists every task of the campaigns a brief's `adaptation:` block
  names with its reason, `candidates` the eligible ones (campaign `active`, task
  `ready`, card complete), and `digest_line` names who resumes each. The
  watcher's tick plans steps from `report` (`_orchestrator.campaign_steps`). Mind
  tasks never route to it.
  The card check mirrors `pulse/card.py` and `insight/card.py`, whose docstring
  describes every field; change all three together (`tests/test_adaptation_cards.py`
  runs one table of cards through them). These three answers also hold a task this
  shift cannot run (`shift_reason`): its card has RAL packets and the brief's `lanes:`
  leave out `ral`, or it is an experiment without packets whose `limits: wall-minutes`
  is above the 30-minute pilot cap. A brief without `lanes:` holds nothing for its
  lane, and `depends-on` never holds a task. `batch brief --check` refuses a campaign
  whose only ready tasks are held, with the same reason; the watcher's tick and a
  record that already has its digest are not refused for it. `board` does not know the
  brief, so `batch brief --new --campaigns` does not see holds: run `--check`.
- `_suggest.py` — what Adaptation could try next (`pyauto-brain adaptation
  suggest`), phase 15. `suggest` turns the committed Pulse and Insight records into
  bounded questions of four kinds (speed, check, gradient, sampler), scores each with its
  reasons, and holds back what is closed (`config/adaptation_suggestions.yaml`), already
  answered in `experiments.jsonl`, no longer changing, or not runnable on this machine.
  `process_adaptation.board` adds a `self-directed` campaign per board, on no board file: a
  brief that names `pulse:self-directed` or `insight:self-directed` lets a shift take the
  top suggestion (`with_suggestion`) once no planned task it names is ready. Naming it is
  the human's go, so Adaptation never makes a campaign active. Its worker also gets
  `agents/conductors/batch/self_directed_note.md`. One open self-directed step per
  programme: its row parks the next one until the human merges.
- `_experiments.py` — the record of every Adaptation experiment, one row per
  step, and one per programme that ran none saying why, in Mind's
  `batches/experiments/experiments.jsonl`: `rows` builds a shift's rows, `ops`
  the upserts its close queues, `ruling_op` and `unruling_op` the ones `rule` and
  `withdraw` return, `read` and `validate` check the file. A session outside a shift
  adds its own row with `pyauto-brain adaptation record` (`solo_row`). Unknown is null; a
  later write never erases a known value, a link or a ruling; the worker's report
  is a checked proposal. `depends_on` is the card's `depends-on`, then the worker's.
  Read the rows through `current`: it leaves out a
  `nothing-ran` row when the same slot and programme has an experiment row (the
  step ran after all). Nothing writes `changes` or `also_used_by` yet; later
  phases fill them. Escape every text field you render.
- `_remodelling_discovery.py`, `_remodelling_judgement.py`, `_remodelling_findings.py` —
  Remodelling reviews: find repeated joint edits in Git, check a reviewer's
  assessment against them, and remember each finding with the human's rulings in
  Mind's `batches/remodelling/findings.jsonl`. A finding's state is worked out from
  its reviews and rulings, never stored. `_remodelling.py` is the phase 1 pilot.
  `_remodelling_leads.py` gives the reading order and keeps what a review left unread
  (`unread.jsonl`), `_remodelling_bugs.py` keeps the bugs it noticed until a person
  files or drops each (`bugs.jsonl`). `_remodelling_record.py` checks one review and
  gives every ledger row for it: the watcher, `record` and a cloud record all use it.
  How to use them: `docs/concepts/remodelling.md`.
- `_remodelling_handoff.py` — writes one refactor prompt for one approved finding,
  with Intake's writer, outside any shift. It refuses an approval that no longer
  stands or was filed before. The prompt's `Remodelling-finding:` and
  `Remodelling-approval:` lines stay with it, so where the work got to is read from
  the Mind's own files and stored nowhere else.
- `process_remodelling.py` — Remodelling (architecture orchestrator): the reviews a
  brief's `remodelling:` block names (`<library> <base>..<tip>`), why each cannot
  run, and a planner that prints the lines to name. A third word, `unread` or
  `recheck`, limits what it reads. Such a review never counts as covering its range. Its executor, `review`, only
  reads, and the registry refuses it a merge tier. The batch conductor's
  `_reviews.py` runs them.
- `process_digestion.py` — Digestion (software waste orchestrator): the inspections a
  brief's `digestion:` block would name (`<repo> <area> <tip>`), why each cannot run, and
  `areas`, which lists where to look. `brief --check` refuses the block, as the watcher has
  no runner for it: a person runs it (`bin/digestion.py`), or a cloud shift. Software only.
- `_digestion_evidence.py`, `_digestion_assessment.py`, `_digestion_findings.py`,
  `_digestion_report.py` — one Digestion cycle. The first gathers evidence and judges
  nothing. The second checks a reviewer's assessment and may only hold a recommendation
  back. The third keeps `findings.jsonl` and `cycles.jsonl` in Mind's `batches/digestion/`
  with Remodelling's ledger functions. The last writes the report and the handoff prompt.
  Never add a rule that says code is safe to remove, a count of lines deleted, a scan
  Hygiene already has, or a way to delete. `digestion_reviewer_template.md` is the
  reviewer's brief. How to use it: `docs/concepts/digestion.md`.
- `process_reflection.py` — Reflection (knowledge review orchestrator), **knowledge
  only** (human, 2026-12-29): how sound what PyAutoMemory says about a topic is. One
  session writes a review, a second judges it, and a human rules. It never writes to
  PyAutoMemory or reads a Cortex ledger. A review opens no paper. The lookup that
  ends a cycle does: `_reflection_papers.py` fetches from arXiv or by DOI,
  `_reflection_lookup.py` holds each answer to the fetched text, and in a shift
  `_reflection_guard.py` passes each web search before it goes out. `_reflection_memory.py` makes
  the bounded pack and grades each source entry, `_reflection_check.py` holds a review
  to that pack, `_reflection_ledger.py` remembers findings, rulings and cycles in the
  Mind's `batches/reflection/`, `_reflection_report.py` writes the page a human reads,
  and `reflection_brief_template.md` is every session's instructions. The batch
  conductor's `_reviews.py` runs it for the topics a brief's `reflection:` block names.
  How to use it: `docs/concepts/reflection.md`.
- `_metacognition.py` — the Metacognition pilot, **software only** (human,
  2026-12-24): challenges the evidence behind our software and methods. It checks a
  comparison's controls (accuracy, sample, setup, repeats), then an independent
  reviewer's judgement, and drafts one Adaptation card for a human.
  `_metacognition_recovery.py` holds the second claim form, sampler validation:
  whether a method recovers a known answer. A claim about science gets `out_of_scope` reasons and nothing else. It is separate from
  Adaptation, which runs the experiments. Read-only, run by hand and not registered.
  Do not add scientific claims to it: a separate science process may do that one
  day. `metacognition_reviewer_template.md` is the reviewer's brief. How to use it:
  `docs/concepts/metacognition.md`.
- `_consolidation.py` — the Consolidation pilot, **software only** (human,
  2026-12-24): checks lessons drawn from finished software work against their
  records and an independent review, then suggests what Memory should do. It lists
  lessons about science under `out_of_scope`, never opens a Cortex ledger, and may
  read any Memory wiki but only suggests changes to `methods`.
  `_consolidation_finder.py` picks the records and
  `consolidation_brief_template.md` briefs the author and the reviewer.
  Read-only, run by hand and not a process. Do not add scientific lessons to it:
  a separate science process may do that one day. How to use it:
  `docs/concepts/consolidation.md`.
- `_checks.py` — small checks on JSON fields, for the two software-only pilots and
  Digestion above.
- `_science_projects.py` — recognises a science project by name from `repos.yaml` and
  the Cortex's `projects.yaml`, for the two software-only pilots above.
- `_reflexes.py` — Autonomic (master orchestrator)'s reflexes (phase 4, report
  only): eight checks with set points. `tick_anomalies` runs in the event
  deriver (no subprocess, no network), `watcher_silence` runs from outside the
  watcher, and `replay` reads a recorded slot. None of them acts.
- `_allocate.py` — per-process ceilings and the allocator (phase 6b): `ceilings`
  splits the shift's token, session and merge totals by each block's `share:`
  (largest remainder; tokens net of the attention sub-budget), and `allocate`
  moves an idle process's whole unspent remainder of a budget to a process its
  own ceiling refused this tick (ruling 2). Pure: the tick enforces and records.
- `_attention.py` — Autonomic (master orchestrator)'s attention (phases 5a
  and 5b): the reflexes that earn a session (`ATTENTION_REFLEXES`), the
  steering commands and repair ops a session may use (`ALLOWED_COMMANDS`,
  `REPAIR_OPS`; anything else is refused), `budget`, `wants_session` and the
  shift's `admit` (one look before an early close, `MIN_SESSION_TOKENS`, the
  window, an expired login), `over_cap`, the session's slot files
  (`attention/<n>/commands.jsonl`, `repairs.jsonl`, `report.json`,
  `autonomic_log.md`), the keyed bug draft (`draft_path`, `draft_text`) and
  the `interventions.jsonl` record. No subprocess, no network; the watcher's
  tick (`_orchestrator.attend`, `attention_tick`) calls it.
- `_rulings.py` — the human's rulings on Autonomic's interventions (phase 7a):
  reads a record's digest Interventions table, its `intervention-rulings:`
  block and its `attention-regrant:` lines (header only, never the digest),
  and `revert_standing` says whether a `wrong` ruling still holds attention
  off. `read_records` reads the working tree and the local `origin/main` ref
  with read-only `git show` and `git rev-parse`, never a fetch. Mind's
  `scripts/lifecycle.py` keeps a twin of the parse.

Epic physiology-life phase 3: each answer delegates to the batch conductor's existing
code, and the watcher's tick does not call these modules for decisions yet. A brief's
`process:` line (`_brief.process_of`) and the event, counter and digest tags say which
process a shift runs as. Adaptation (experiment orchestrator) is live only as a block
under `processes:`. Metabolism (science orchestrator) is planned and has no module.
Digestion (software waste orchestrator) is live in a chat and in a cloud shift, and no
brief can name it: the watcher has no runner for it (`_brief.NO_RUNNER`). Autonomic (master orchestrator) is not a
process. Life names the processes running together, one cycle per shift (renamed
2026-12-08; it was the master's name). Never write a bare `life` identifier: it
matches `lifecycle`.

This directory is in `_brief.SELF_PATHS`: a shift never edits it.
