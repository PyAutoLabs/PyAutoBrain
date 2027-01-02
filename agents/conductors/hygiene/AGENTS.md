# Hygiene agent

> **Tier: conductor** — a front-door agent you *drive*. The *maintenance
> function* — the organism's sense of its own upkeep: it owns the code-quality
> debt that neither proves the organism works (that is Heart) nor measures the
> speed of modelling (that is profiling). It consults the read-only vitals
> faculty like every conductor, reasons over the quality signals, and emits a
> `HygieneDecision` the human/session executes — delegating the actual fixes to
> the dev-flow conductors. It never issues health verdicts and never releases.

Hygiene never looks for unused code. That is Digestion (software waste orchestrator),
which reads `tidy` and `artifacts` and deletes nothing (`docs/concepts/digestion.md`).

Grown from demonstrated need: the hygiene reasoning already exists, scattered —
the `repo_cleanup` skill (whose SKILL.md explicitly foreshadowed this "Cleanup
Agent"), `cli_noise_clean`, `dep_audit` and `audit_docs` — plus recurring manual
perf-hygiene work (slow unit tests, slow integration-mode scripts, import cost).
This conductor unifies and prioritises them. Design decision (conductor, **no
paired repo**, boundaries) recorded in PyAutoMind
`complete/2026/07/hygiene-agent-decision.md`; the founding prompt is folded
into `complete/2026/07/hygiene-agent.md`.

## Modes

All modes are live. Each does a cheap, read-only local **pre-scan** and
**delegates** the full audit + any execution to the owning skill — the conductor
never runs a heavy audit and never mutates a repo. A pre-scan is one of a few
kinds, which is what makes its count comparable (or not):

- **debris** — finds directly-removable items; a real, rankable count (`tidy`,
  `crlf`, `artifacts`, `packaging`).
- **finding** — confirms a source-quality defect; a real, rankable count
  (`docstrings`, `escapes`, `refs`, `optdeps`, `extras`, `config`, `tokens`, `docs`, `deps`).
- **timing** — measures import cost; a real, rankable count of *slow* imports (`perf`).
- **surface** — only *sizes* the audit; the real problems emerge when the
  delegated skill runs, so the count is **not** a problem count (none today).
- **advisory** — no cheap local signal at all (`noise`).

A mode also carries a **status**, and one of them is not a count at all:
**`unscanned`** means the mode read *no repository* — the scan root holds no
managed checkout, or the body map could not be reached. It is reported instead
of `clean` because a zero from "nothing was examined" and a zero from "nothing
was wrong" are indistinguishable to a reader, and the first is not good news.

## Which repositories it scans

**Derived from the body map (`repos.yaml`), never listed here or in the script.**
The conductor takes `library`, `organ` and `workspace` from the map via
`_hygiene_repos.py`; adding a repo to the map adds it to the scan.

This was a bash array once, and it drifted: five libraries where the map
declared six, four organs of seven, and a CRLF count of **5** against a true
**127**. The drift was invisible precisely because an unscanned repo yields no
findings — the conductor reported clean and was believed. `repos_sync.py`'s
`check_hygiene_coverage` now fails if the derived sets stop matching the map, or
if a repo name is written back into a `*_REPOS=(…)` array.

`docs` needs a narrower set, read from what a checkout **contains** rather than
its category (`deps` reads DNA's published record, not the checkouts):

| Set | Rule | Modes |
|-----|------|-------|
| code repos | `library` + `organ` | `tidy`, `docs`, `packaging` |
| scanned repos | code repos + `workspace` | `crlf`, `artifacts` |
| ships api docs | tracks a top-level `docs/api/*.rst` | `docs` |

The helper-backed modes (`optdeps`, `extras`, `config`, `tokens`) are **not**
on this list: they find their own targets under the scan root, and keep
reporting even when the repo-array modes are `unscanned`.

A change to what a scanner flags also bumps that mode's number in
`board/_homeostasis_history.py` (`RULES`); otherwise the Homeostasis history reads
the change as findings appearing or going away.

The workspace scanners (`docstrings`, `escapes`, `refs`) read the body map's
`workspace` + `howto` categories (`_hygiene_scan.scan_set`) — the SAME declared
set on a laptop and on the cloud board, whose clone step takes the same
categories. A declared repo with no `scripts/` under the root is named in the
row's `not_scanned` and summary (`NOT SCANNED`), and with no findings the row is
`partial`, never `clean`. Disk discovery is only the fallback for a root that
holds no body map (fixtures). `refs` also resolves against each repo's
**committed tree** (`git ls-tree -r HEAD`), not the disk, and treats every repo
name the map declares as a sibling prefix. The cloud board clones every other
declared repo reference-only (blobless, no checkout) so such references resolve
there as on a laptop; a reference into a repo absent from the root is skipped,
not dead, named with its count in the summary and the row's `absent_repos`,
and the row is then `partial`: those references went unchecked. PyAutoBrain#735: the
cloud board reported 55 dead refs and the laptop 0 because the cloud's sparse
clone hid extension-less tracked files (`submit`), its sibling set held only
cloned repos (so `<x>_workspace_test/…` resolved as a folder of the citing repo),
and it never cloned the HowTo courses (5 repos scanned against 8).

The board keeps each day's rows and per-finding keys in the hygiene ledger
(`board/_hygiene_ledger.py`, see `board/AGENTS.md`). `crlf`, `artifacts`,
`config` and `tokens` list one finding per defect in their JSON row (helpers
`_hygiene_crlf.py`, `_hygiene_artifacts.py`, `_hygiene_config.py --json-row`,
`_hygiene_tokens.py --json-row`), so the ledger keys them:
`crlf:<repo>:<path>`, `artifacts:<repo>:<path>`,
`config:<repo>:config/<file>:<keypath|orphan>` and
`tokens:<repo>:<file>:<budget id>` (`agents-total`, `start_dev-lines`,
`prm-lines`, `skill-200`; the measured number is evidence, never the key).
`crlf`/`artifacts` count exactly the file sets the bash pre-scan counted.
`tokens` measures only files inside the declared repos — the AGENTS total is
the organ AGENTS.md files token_load lists (never the laptop-only
workspace-root AGENTS.md) and the skill scan covers the library, organ,
workspace and howto repos the board checks out — so a laptop and the cloud
read the same thing (the workspace-root AGENTS.md is reported in the summary
only, with no budget and no finding). Each of the four is `partial`, never
`clean`, when it did not read everything: a declared repo missing on disk
(named in `not_scanned` — SCAN_REPOS for `crlf`/`artifacts`, where a clone
never checked out (empty index, `HEAD` resolves) counts as missing, a pair's repo for
`config`, an organ for `tokens`), an unreadable YAML or ambiguous checkout
layout (`config`), or no PyYAML (`config`). A partial mode is never filed or
cleared, so a missing repo can never close a draft.
`docs` (`_hygiene_docs.py`, stdlib `ast`, no import) resolves every entry of
each library + organ repo's TRACKED top-level `docs/api/*.rst` (`git ls-files`,
so the gitignored `_autosummary/`/`generated/` Sphinx output never counts and a
laptop agrees with the cloud) and files each broken one as
`docs:<repo>:docs/api/<f>.rst:<module>.<Name>`, its line as evidence. What
the AST cannot settle (an open module `__getattr__`, an external star import, a
member of a class with bases, a package no present repo ships or two ship, a
dynamic namespace write such as `setattr`/`globals()`/`sys.modules`, a class
patched or given `__getattr__`) is counted `unknown` in the summary, never
broken; a module `__getattr__` is closed only when it is one `def` on literal
dispatch or a module-level literal no other module of the package grows. The package-to-repo map is
each present repo's own top-level packages. Missing and never-checked-out repos
are `not_scanned` (`partial`). Its fixes are `glance` while the diff is `docs/`
only; `pyauto-brain docs-scope` refuses a `docs:` task's PR that touches
anything else, run by the watcher before a close-out and by `/prm`'s tiered merge.
`deps` (`_hygiene_deps.py`) reads PyAutoDNA's published `caps.json` (Pages base
plus `boards: dna`, fetched with `?ts=` to miss the CDN; `--caps-json`/`HYGIENE_DEPS_CAPS_JSON`
replays a saved one), so laptop and cloud share one record and never ask PyPI.
Each `stale` row is `deps:<repo>:pyproject.toml:<package>`, its specifier and
versions as evidence; `exempt` rows are never filed. It is `partial` when the
record is missing (404 included), unreachable, older than 36 h or dated over
1 h ahead, has an `error` or unkeyable row, or names a `not_scanned` repo for
any reason but "no pyproject.toml"; DNA's `withheld` count is summary only.
Still count-only: `tidy`, `packaging`, `noise`, `perf`. The `noise` mode's
keys come instead from the maintenance `noise` source (M7d, PyAutoBrain#784),
which reads Heart's `performance.noise` board block.

| Mode | Pre-scan (kind) | Delegates to |
|------|-----------------|--------------|
| `ci` | the slowest parts of CI, read off the Heart board's published `performance` block — smoke-script rows (python legs folded; the slowest leg is the cost, since the gate waits for it), the slowest unit tests, and every gate's wall-clock median (**timing**). Each item carries its evidence (seconds, share of its leg, `cache_jax` state, run URL) and, when the script is checked out under the scan root, the *levers* read from its text: `env_knob` (an `os.environ.get` sizing knob → a `profile_smoke.yaml` `set:`), `simulates`, `jax_jit`, `full_datasets`, `real_search`, `subprocess`, `plots`. Reads Pages, `HYGIENE_HEART_BOARD`, or a local Heart checkout; an unreachable board is exit 3, never a clean zero. On demand only — never the default scan | `/ci_speedup` (executes one item through `/start_dev` → `ship_*`; a *slowdown* row is `/bug`'s, a hang is the board's kill-timer prompt) |
| `perf` | dev-loop timing — prefers Heart's tracked timing legs when present (`import_time`, `unit_test_timing`, `workspace_testmode_timing`), else times `import <pkg>` per library in a **subprocess** (**timing**) | `/refactor` / `/bug` (+ Heart timing legs) |
| `tidy` | git debris — stale branches, stashes, `[gone]` refs, dirty checkouts (**debris**) | **condemn** → files candidates into `condemned.md` async (PyAutoGut archives the fragile forms); no synchronous per-item gate |
| `sweep` | reads `condemned.md`, classifies entries by their transit clock (**due** / pending / undated) | `pyauto-gut void` for past-due entries, behind the existing `repo_cleanup` safety gates |
| `noise` | none — needs a pytest + workspace-script run (**advisory**) | `/cli_noise_clean` (Heart) |
| `deps` | stale caps from DNA's published `caps.json`, one finding per stale non-exempt cap (**finding**) | bump one cap per PR (judge); `/dep_audit` (Heart) for the full audit |
| `docs` | every entry of the tracked top-level `docs/api/*.rst` in the library + organ repos, resolved by AST against the source — one finding per entry that no longer resolves; unknowns counted, never filed (**finding**) | fix the rst entry; `/audit_docs` (Heart, imports) settles an unknown |
| `crlf` | executable scripts (`.sh` + shebang-`755` `.py`) with CRLF — the shebang breaks on Linux/HPC (**debris**, the ranked count); plain `.py` CRLF is reported separately as *cosmetic* (Python reads it fine — don't mass-normalise) | `/refactor` + `.gitattributes eol=lf` |
| `docstrings` | consecutive module-level triple-quoted expressions separated only by whitespace in user-facing `*_workspace` and `HowTo*` root `*.py` entry scripts and `scripts/**/*.py` files (**finding**) | `/refactor` (mechanically merge each confirmed boundary) |
| `escapes` | LaTeX in non-raw docstrings eaten by Python's escape handling in user-facing `*_workspace` and `HowTo*` `scripts/**/*.py`, in **two** classes (**finding**). `\s`/`\l`/`\[` are escapes Python does not recognise: it keeps them literal but warns. `\t` in `\theta`, `\f` in `\frac`, `\r` in `\rm`, `\b` in `\beta` are escapes it **does** recognise: the value is silently corrupted (`\theta_E` becomes TAB + `heta_E`) with **no diagnostic of any kind**, so a warning-only sweep reports a clean repo over a corrupted one. Both classes are counted separately and files with **only** silent damage are marked, because those are exactly the ones a warning sweep misses. The scan collects `DeprecationWarning` as well as `SyntaxWarning`: invalid escapes are only the latter on Python 3.12+, so a `SyntaxWarning`-only sweep returns a vacuous zero on 3.11 that is indistinguishable from "already fixed" | `/refactor` (prefix `r` on the enclosing docstring — **not** doubling the backslashes, which would leak into the rendered notebook prose) |
| `refs` | file/folder references in user-facing `*_workspace` and `HowTo*` prose (`scripts/**/*.py` docstrings + comments, every `scripts/**/README.md` and `config/**/README.md`, and the top-level README) whose target no longer exists — restructure debt no health sweep can see, since the scripts still run (**finding**). Covers the README idioms a `scripts/`-anchored matcher cannot see: structure-list bullets (``- `slam_pipeline`: ``), slash-less relative folder paths (`data_preparation/imaging`), and config YAML names. Scans the **inverse direction** too: a folder that exists but whose own parent README never names it — a package can ship fully working, with every reference resolving, and still be invisible to a reader browsing the folder list (`interferometer/features/datacube` sat unlisted for three months) | `/refactor` (re-point each dead reference; add an entry for each undocumented folder, sourced from that folder's own README or a script docstring) |
| `optdeps` | smoke-listed workspace scripts that construct an optional-dependency-gated API (`TransformerNUFFT` → `nufftax`) without the house `find_spec` skip guard, so they hard-fail the CI matrices that omit the extras (**finding**). AST-confirmed — prose mentions don't count; scripts outside `smoke_tests.txt` are never flagged | `/refactor` (add the skip guard) |
| `extras` | the complement of `optdeps`: an optional dependency a library **declares** (in the `[optional]` extra `mode=release` installs) that the `workspace-validation.yml` **`mode=smoke`** leg never installs (**finding**). The extras chain only reaches each library's own `[jax]`, never a sibling's `[optional]`, so those need hand-adding and silently drift — the symptom is a script red in smoke and **green in release** | `/bug` (add the install; fix the install set, **never** the script) |
| `config` | library `config/**/*.yaml` keys missing (not `priors/`, which is resolved by class path) from the matching workspace config — recursive diff — plus workspace config files no library ships (orphans), one finding each (**finding**) | `/refactor` (mirror keys, judge each) |
| `tokens` | the organism's token-load budgets, from PyAutoMind `scripts/token_load.py`'s per-file sizes (organ AGENTS.md total ≤ 7500 tokens, start_dev ≤ 400 / prm ≤ 450 procedure lines) plus skills whose SKILL.md + body exceed 200 lines (`bin/check_skill_line_counts.sh`); measured inside the declared repos only, and a file token_load cannot find there makes the row partial (**finding**; advisory when no Mind checkout is present) | `/refactor` (move detail verbatim into the skill's `reference.md`; no rule removed) |
| `artifacts` | tracked files that look like leaked run outputs / stray data (under `output/`, or data-ext outside fixtures) (**debris**) | `/repo_cleanup` (gitignore + `git rm --cached`) |
| `packaging` | ignored, fully-untracked top-level `*.egg-info/` and `build/` directories in the managed code repos (**debris**) | preview then run `PyAutoBrain/bin/clean_slate.sh --packaging`; repo-set, exact-name, root-depth and tracked-file guards apply |
| *(default)* | all of the above (**perf timing deferred** — it spawns real imports) | a ranked `HygieneDecision` worklist — recommends the highest-count direct mode (`tidy`/`crlf`/`docstrings`/`escapes`/`refs`/`optdeps`/`extras`/`config`/`docs`/`deps`/`tokens`/`artifacts`/`packaging`), then `hygiene perf`, then the periodic `noise` audit |

```
pyauto-brain hygiene              # pre-scan across modes → ranked worklist
pyauto-brain hygiene perf         # import cost (subprocess) → /refactor + Heart legs
pyauto-brain hygiene perf --profile <script>   # cProfile a normal-mode run → rank NON-likelihood hotspots → /refactor
pyauto-brain hygiene ci [--top N] [--lane scripts|tests|gates|all]   # slowest parts of CI from the Heart board → /ci_speedup
pyauto-brain hygiene tidy         # git debris → condemn into condemned.md (async, no per-item gate)
pyauto-brain hygiene sweep        # void condemned.md entries past sweep-after → pyauto-gut void (repo_cleanup gates)
pyauto-brain hygiene noise        # CLI noise → /cli_noise_clean
pyauto-brain hygiene deps         # stale caps from DNA's caps.json → one cap per PR
pyauto-brain hygiene docs         # broken docs/api/*.rst entries (AST) → fix the rst; /audit_docs imports
pyauto-brain hygiene crlf         # CRLF .py files → /refactor
pyauto-brain hygiene docstrings   # adjacent top-level documentation → /refactor
pyauto-brain hygiene escapes      # LaTeX eaten by string escapes (warned + SILENT) → /refactor
pyauto-brain hygiene refs         # folder-list drift in workspace prose → /refactor
pyauto-brain hygiene optdeps      # smoke-listed scripts missing an optional-dep skip guard → /refactor
pyauto-brain hygiene extras       # optional deps the smoke CI leg never installs → /bug
pyauto-brain hygiene config       # library→workspace config drift → /refactor
pyauto-brain hygiene tokens       # token-load budgets (AGENTS.md, procedures, skill lines) → /refactor
pyauto-brain hygiene artifacts    # tracked leaked outputs/data → /repo_cleanup
pyauto-brain hygiene packaging    # ignored root packaging dirs → clean_slate.sh
pyauto-brain hygiene <mode> --json
```

Repos are read under `PYAUTO_ROOT` (default `~/Code/PyAutoLabs`). `noise`/`deps`/
`docs` route to **read-only PyAutoHeart observation skills** — measurement lives
in Heart; hygiene pre-scans, prioritises and routes. `perf` times imports in a
**subprocess** (`HYGIENE_PYTHON`, default `python3` — point it at the PyAuto venv
to time the science libs), so the conductor itself never imports the JAX stack;
the slow-test / slow-script signal is read from Heart, not re-run. A *standing*
Heart `import_time` (or `cli_noise`) leg — promoting the import pre-scan to a
tracked Heart signal — is a deferred optional follow-up (a PyAutoHeart change).

**`ci` (CI cost).** The Heart measures CI and publishes it (`board.json`
`performance`: `scripts.rows`, `unit.tests`, `gates`); this mode is the
conductor's read of that surface, and `_hygiene_ci.py` is the stdlib helper
behind it. It ranks, folds the python legs of a script into one candidate,
attaches the levers it can read from the script file, and hands each item to
`/ci_speedup` as a 📋. It never re-times CI and never edits a script — "measure
in Heart, act in hygiene", the same split as `perf`. The board's own caveats
travel with the item: a `cache_jax: miss` leg paid every compile, a cold
dataset cache paid the simulator inside the script's timing.

**`perf --profile <script>` (function profiling).** An on-demand action: run a
**normal-mode** script under `cProfile` in a subprocess (`HYGIENE_PYTHON`), then
rank the slowest dev-loop functions by *self* time as `/refactor` candidates (a
clear win may be flagged a JAX-adaptation candidate — a judgement, never
automatic). **Scope is broad by default** — simulation, data prep, model
composition, plotting, the aggregator, config, and general utilities (including
ones called *during* a fit). The **one hard boundary** is the **likelihood
function itself** (`log_likelihood_function` / `figure_of_merit` / `Fitness` +
its JAX/XLA compile) — that compute is `/profiling`'s domain. `_hygiene_profile.py`
draws it in two tiers: the likelihood boundary (self-ranking already drops the
entry points, which wrap the fit at ~0 self time) and non-refactorable noise
(no-source built-ins — not a scope choice). It is a **transparent heuristic, not
a perfect separator**: a hotspot inside the likelihood compute is `/profiling`'s,
a human/refactor judgement surfaced not enforced. `HYGIENE_PROFILE_EXCLUDE`
overrides the boundary tier to profile even more broadly. Heavy + per-target →
on-demand only (never the default scan, never a Heart tick).

## Fundamental principles

- **Find and prioritise; delegate the fix.** Hygiene surfaces quality debt and
  ranks it; the actual repair is ordinary dev-flow work routed to `refactor`
  (restructure), `bug` (regression-shaped), or a `feature` — shipped through
  `ship_library` / `ship_workspace`. The conductor never reinvents fix machinery.
- **Measurement lives in Heart; hygiene acts.** Heart already observes and tracks
  the dev-loop timing signals (`script_timing`, `test_run`); hygiene reads them
  and acts, the same split the health conductor follows. New standing signals
  (import cost, CLI noise) become Heart *legs*, not a new repo — hygiene has no
  persistent artifact lifecycle of its own to house (the reason it is a
  conductor with no paired organ).
- **Stdlib / bash only** in the conductor itself — like profiling, it must never
  drag the JAX stack into the Brain.

## Boundaries

- **vs profiling** — split by *what is measured*. Profiling owns the product's
  modelling / compute speed (likelihood on the science grid, GPU tiers, vram,
  A100, baselines/pins); hygiene owns the *developer loop's* cost (unit tests,
  `PYAUTO_TEST_MODE` / `PYAUTO_SMALL_DATASETS` integration scripts, import time).
  Hunting generally-slow functions flagged by integration tests is hygiene's
  `perf` mode (moved here from profiling's staged future modes). JAX-adaptation
  is shared: hygiene flags a dev-loop function and delegates; a likelihood on the
  science grid is profiling's call.
- **vs health** — Heart observes and verdicts; hygiene acts on the observations.
  Consults the vitals faculty; never issues a health verdict.
- **vs bug / refactor** — hygiene finds and prioritises debt and *delegates* the
  fix to them; they own the repair.
- **vs build** — hygiene is upkeep, not release; it never touches PyAutoHands.
- **vs Gut (PyAutoGut)** — the `tidy`/`sweep` modes are the **hygiene → PyAutoGut
  drive seam**, mirroring the **Heart ↔ vitals** template: the organ *holds and
  voids*, this conductor *decides what to condemn and when to sweep* and owns none
  of the storage. `tidy` enumerates 95%-sure debris and emits an async
  condemnation plan (proposed `condemned.md` entries + the exact `pyauto-gut
  archive` calls) — no synchronous per-item interrogation; `sweep` reads the
  manifest and emits the batch void plan for entries past their `sweep-after`
  transit date. The conductor stays a **planner** (never mutates a repo): it emits
  the plan, `pyauto-gut` archives/voids, and the existing `repo_cleanup` safety
  gates guard the sweep — there is no second gate. Design:
  PyAutoMind `complete/2026/07/pyautogut-organ-decision.md`.

## Capability audit — what `tidy`/`sweep` drive

- **PyAutoGut** (`bin/pyauto-gut`): `archive <local-ref> <slug>` (materialise a
  fragile form under `refs/heads/archive/condemned/<slug>` before deletion),
  `recover <slug>` (reabsorb during transit), `void <slug>` (eliminate on sweep),
  `list`. Resolved via `PYAUTO_GUT` or PATH; the conductor names the commands in
  its plan, it does not run them.
- **PyAutoMind `condemned.md`**: the catalog (symmetric to `parked.md`). `tidy`
  proposes entries; `sweep` reads them. Located via `resolve_mind` (`PYAUTO_MIND`
  → `$PYAUTO_ROOT/PyAutoMind`). `HYGIENE_CONDEMN_TRANSIT_DAYS` (default 30) sets
  the default transit window `tidy` writes into `sweep-after`.
