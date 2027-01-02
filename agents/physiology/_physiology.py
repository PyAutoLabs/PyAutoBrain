"""agents/physiology/_physiology.py — the Physiology registry, importable.

The processes and Autonomic (master orchestrator), as `config/physiology.yaml`
holds them, for code that needs them at run time: the brief's `process:` key
(`_brief.process_of`) and the process contract modules beside this file.

Stdlib only, and nothing here is typed by hand: the block below is generated
by `bin/physiology_sync.py --write` and checked by `--check` in the suite.
No bare `life` identifier is ever written (it would match `lifecycle`
everywhere); the master's registry key is `autonomic` (renamed 2026-12-08).
"""

from __future__ import annotations

# physiology_sync:begin — generated from config/physiology.yaml; edit the yaml, then run bin/physiology_sync.py --write
#: Every registry entry, by name, as config/physiology.yaml holds it.
PROCESSES = {
    'growth': {
        'label': 'Growth (dev orchestrator)',
        'display': 'Growth',
        'descriptive': 'dev orchestrator',
        'kind': 'process',
        'status': 'live',
        'executor': 'pr-worker',
        'merge_tiers': ('notify', 'glance'),
        'sources': ('tasks', 'queue', 'backlog'),
        'board': '',
        'goals_prefix': '',
        'code': 'agents/physiology/process_growth.py',
    },
    'homeostasis': {
        'label': 'Homeostasis (maintenance orchestrator)',
        'display': 'Homeostasis',
        'descriptive': 'maintenance orchestrator',
        'kind': 'process',
        'status': 'live',
        'executor': 'pr-worker',
        'merge_tiers': ('notify', 'glance'),
        'sources': ('census', 'monitoring', 'release', 'hygiene', 'timing', 'noise'),
        'board': 'board/_homeostasis.py',
        'goals_prefix': 'maintenance:',
        'code': 'agents/physiology/process_homeostasis.py',
    },
    'metabolism': {
        'label': 'Metabolism (science orchestrator)',
        'display': 'Metabolism',
        'descriptive': 'science orchestrator',
        'kind': 'process',
        'status': 'planned',
        'executor': 'ral-packet',
        'merge_tiers': (),
        'sources': (),
        'board': '',
        'goals_prefix': '',
        'code': '',
    },
    'adaptation': {
        'label': 'Adaptation (experiment orchestrator)',
        'display': 'Adaptation',
        'descriptive': 'experiment orchestrator',
        'kind': 'process',
        'status': 'live',
        'executor': 'campaign',
        'merge_tiers': (),
        'sources': ('pulse', 'insight'),
        'board': '',
        'goals_prefix': '',
        'code': 'agents/physiology/process_adaptation.py',
    },
    'remodelling': {
        'label': 'Remodelling (architecture orchestrator)',
        'display': 'Remodelling',
        'descriptive': 'architecture orchestrator',
        'kind': 'process',
        'status': 'live',
        'executor': 'review',
        'merge_tiers': (),
        'sources': ('reviews',),
        'board': '',
        'goals_prefix': '',
        'code': 'agents/physiology/process_remodelling.py',
    },
    'digestion': {
        'label': 'Digestion (software waste orchestrator)',
        'display': 'Digestion',
        'descriptive': 'software waste orchestrator',
        'kind': 'process',
        'status': 'live',
        'executor': 'review',
        'merge_tiers': (),
        'sources': ('inspections',),
        'board': '',
        'goals_prefix': '',
        'code': 'agents/physiology/process_digestion.py',
    },
    'reflection': {
        'label': 'Reflection (knowledge review orchestrator)',
        'display': 'Reflection',
        'descriptive': 'knowledge review orchestrator',
        'kind': 'process',
        'status': 'live',
        'executor': 'review',
        'merge_tiers': (),
        'sources': ('topics',),
        'board': '',
        'goals_prefix': '',
        'code': 'agents/physiology/process_reflection.py',
    },
    'autonomic': {
        'label': 'Autonomic (master orchestrator)',
        'display': 'Autonomic',
        'descriptive': 'master orchestrator',
        'kind': 'supervisor',
        'status': 'building',
        'executor': '',
        'merge_tiers': (),
        'sources': (),
        'board': '',
        'goals_prefix': '',
        'code': '',
    },
}
#: The live processes: the values a brief's `process:` line may take.
LIVE_PROCESSES = ('growth', 'homeostasis', 'adaptation', 'remodelling', 'digestion', 'reflection')
# physiology_sync:end


def label(name: str) -> str:
    """The paired name every rendering shows: `Growth (dev orchestrator)`."""
    return PROCESSES[name]["label"]
