<p align="center">
  <img src="logo.png" alt="PyAutoBrain" width="400">
</p>

# PyAutoBrain

[![PyAutoScientist GitHub](https://img.shields.io/badge/%E2%9A%9B%EF%B8%8F%20PyAutoScientist-GitHub-181717?style=flat-square)](https://github.com/PyAutoLabs/PyAutoScientist) [![PyAutoScientist ReadTheDocs](https://img.shields.io/badge/%F0%9F%93%96%20PyAutoScientist-ReadTheDocs-8CA1AF?style=flat-square)](https://pyautoscientist.readthedocs.io)

**PyAutoBrain is the Brain of the PyAutoScientist** — the reasoning layer that
turns intent into shipped software. It decides *how* work gets done: it
classifies each task, plans it, and routes it to specialist agents — and it
delegates everything else: it holds no state (the Mind's job), runs no health
checks (the Heart's), and never releases anything itself (the Hands').

See the **[PyAutoBrain Dashboard](https://pyautolabs.github.io/PyAutoBrain/)**
for agents and workflows, a starting point for unspecified tasks, overnight
exceptions and maintenance. Brain interprets intent and coordinates work;
operational evidence stays with its owning organ.

## How PyAutoBrain works

You drive it in plain English, through discoverable skills in Codex or slash commands in Claude Code
chat: `/intake` to file an idea, `/start_dev` to begin a task, `/health` for a
check-up — or just `/route <what you want>` and the Brain picks the right
door. The generated table in [AGENTS.md](AGENTS.md) is the roster — every
conductor and faculty, regenerated from the router.

1. **A task arrives.** Usually from the Mind's backlog — pick a task on the
   [PyAutoMind dashboard](https://pyautolabs.github.io/PyAutoMind/) and paste
   its `/start_dev` command — or free-form, via `/route` or any conductor's
   own door.
2. **A conductor takes it.** Conductors ([`agents/conductors/`](agents/conductors))
   are the front doors a human drives; they decide *and* act: `intake`
   conceives tasks, `feature`/`bug`/`refactor` plan development, `health`
   runs the clinic, `release` drives a release, and so on.
3. **Faculties advise.** Faculties ([`agents/faculties/`](agents/faculties))
   are read-only opinions the conductors consult: `vitals` reads the Heart's
   verdict, `sizing` estimates difficulty, `memory` recalls what the organism
   knows, `review` judges a branch. A conductor never consults another
   conductor — an opinion worth sharing becomes a faculty.
4. **The organs execute.** Always in the same order — **Brain → Heart (gate)
   → Build (execute)**: work happens on task worktrees, ships as pull
   requests behind the Heart's health verdict, and is packaged and released
   by the Hands.
5. **Autonomy is a contract.** How much a run may do without a human is
   defined per task in [AUTONOMY.md](AUTONOMY.md) — a safe-capped task may
   carry itself to an open pull request; merging and releasing always stay
   human.

## CLI examples

The same agents are runnable directly — every slash command is a verb of one
CLI, which runs straight from this checkout (no pip install):

```bash
bin/pyauto-brain help                      # list every conductor and faculty
bin/pyauto-brain route "fix the failing lens smoke test"   # plain English in
bin/pyauto-brain vitals                    # read the Heart's readiness verdict
bash bin/install.sh                        # install shared skills for Claude Code and Codex
```

Project discovery is generated separately from the registered repository body
map. For example, after adding an assistant skill:

```bash
bash bin/install.sh --write-project-discovery autolens_assistant
bash bin/install.sh --check-project-discovery autolens_assistant
```

Without repository arguments these commands cover registered checkouts with
canonical `skills/` content. Flat assistant skills keep their Claude names and
get namespaced Codex adapters; workspace skills use neutral
`skills/<name>/SKILL.md` bodies. Codex discovery descriptions are bounded summaries;
the linked canonical file retains the full instructions. Commit the generated
adapters with the skill. Regeneration checks name collisions across the installed
repository inventory and refuses conflicting user-owned destinations.

A skill that depends on a data reduction can wait for that reduction to be
approved. Give its frontmatter two keys: `requires_maturity: <instrument>
<filter> <product> <bar>` (the bar is `bar1_stars` or `bar2_lensing`) and
`maturity_record: <Repo>:<path in repo>`, the YAML record that holds the
verdicts. The skill is published only when exactly one row of the record matches
and that bar has `status: passed` and `ruled: true`. Otherwise it is left off
every surface, a `HIDDEN` line gives the reason, and the next write removes it if
it was already published. If the record's repository is not checked out or PyYAML
is not installed, the check prints `UNVERIFIED` and accepts the skill either way,
but a write hides it. Run the write where the record is available.

The eleven organs the Brain coordinates — Brain (reasoning), Mind (intent),
Cortex (learning what is true), Memory (knowledge), Eyes (seeing the
figures), Ears (community listening), Heart (health), Hands (release), Pulse (feeling how fast it runs), Insight (inference campaigns and evidence),
Nerves (configuration), Gut (shedding) —
are defined once in
[ORGANISM.md](ORGANISM.md), which this
repo hosts. Agent contracts and the generated command table are in
[AGENTS.md](AGENTS.md). The full organism documentation — including how to
fork it and lead your own — is at <https://pyautoscientist.readthedocs.io>,
whose source lives here in [`docs/`](docs).

<sub><i><a href="https://music.apple.com/us/song/1640464474">courage, my soul, and let us journey on</a></i></sub>
