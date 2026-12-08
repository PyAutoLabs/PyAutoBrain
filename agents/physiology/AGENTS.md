# agents/physiology — the processes behind one contract

The Physiology layer (ORGANISM.md "Physiology: processes and Life") in code.

- `_physiology.py` — the registry as a Python dict. Its block is generated from
  `config/physiology.yaml` by `bin/physiology_sync.py --write`; never edit it by hand.
- `_contract.py` — the questions every process answers: candidates, what a brief
  admits, unattended merge tiers, executor, sources, digest line.
- `process_growth.py` — Growth (dev orchestrator).
- `process_homeostasis.py` — Homeostasis (maintenance orchestrator).
- `_reflexes.py` — Autonomic (master orchestrator)'s reflexes (phase 4, report
  only): eight checks with set points. `tick_anomalies` runs in the event
  deriver (no subprocess, no network), `watcher_silence` runs from outside the
  watcher, and `replay` reads a recorded slot. None of them acts.
- `_attention.py` — Autonomic (master orchestrator)'s attention (phase 5a,
  nothing acts): the reflexes that earn a session (`ATTENTION_REFLEXES`), the
  steering commands and repair ops a session may use (`ALLOWED_COMMANDS`,
  `REPAIR_OPS`; anything else is refused), `budget` and `wants_session`, and
  the `interventions.jsonl` record (`append_intervention`,
  `read_interventions`). Pure functions; the tick does not import it yet.

Epic physiology-life phase 3: each answer delegates to the batch conductor's existing
code, and the watcher's tick does not call these modules for decisions yet. A brief's
`process:` line (`_brief.process_of`) and the event, counter and digest tags say which
process a shift runs as. Metabolism (science orchestrator) and Adaptation (experiment
orchestrator) are planned and have no module. Autonomic (master orchestrator) is not a
process. Life names the processes running together, one cycle per shift (renamed
2026-12-08; it was the master's name). Never write a bare `life` identifier: it
matches `lifecycle`.

This directory is in `_brief.SELF_PATHS`: a shift never edits it.
