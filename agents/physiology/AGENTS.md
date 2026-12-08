# agents/physiology — the processes behind one contract

The Physiology layer (ORGANISM.md "Physiology: processes and Life") in code.

- `_physiology.py` — the registry as a Python dict. Its block is generated from
  `config/physiology.yaml` by `bin/physiology_sync.py --write`; never edit it by hand.
- `_contract.py` — the questions every process answers: candidates, what a brief
  admits, unattended merge tiers, executor, sources, digest line.
- `process_growth.py` — Growth (dev orchestrator).
- `process_homeostasis.py` — Homeostasis (maintenance orchestrator).
- `_reflexes.py` — Life (master orchestrator)'s reflexes (phase 4, report only):
  eight checks with set points. `tick_anomalies` runs in the event deriver (no
  subprocess, no network), `watcher_silence` runs from outside the watcher, and
  `replay` reads a recorded slot. None of them acts.

Epic physiology-life phase 3: each answer delegates to the batch conductor's existing
code, and the watcher's tick does not call these modules for decisions yet. A brief's
`process:` line (`_brief.process_of`) and the event, counter and digest tags say which
process a shift runs as. Metabolism (science orchestrator) and Adaptation (experiment
orchestrator) are planned and have no module. Life (master orchestrator) is not a process
and never gets a bare `life` identifier.
