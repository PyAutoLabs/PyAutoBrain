# Heart incident fixtures

Eight real Heart RED incidents, trimmed for tests. A diagnosis is run on `evidence.json` and its answer is compared with `expected.json`.

| File | What it holds |
|---|---|
| `evidence.json` | What was known when RED was read: Heart's reasons, the runs, the failures, the last passing run and every PR merged between the two |
| `known_repairs.json` | Fix PRs already open or merged at `observed_at`. Only `hi09`, `hi15` and `hi16` have one |
| `later.json` | What happened next: fix PRs merged after `observed_at`, later runs and Heart's later verdicts. `hi12` has none, because no record survives |
| `hints.json` | Notes picked out after the cause was known. Only `hi15` and `hi16` have one |
| `expected.json` | The answer: class, causes, culprit and fix PRs, owner, first action, and a source for each claim |
| `pinned_answers.json` | A short second record of every answer, written separately, which the tests compare with `expected.json` |

**Give the code being tested `evidence.json` and nothing else.** This README, `expected.json`, `pinned_answers.json` and `hints.json` all give the answer away, and must never be shown to it. There are two exceptions:

- `known_repairs.json` is for testing whether a diagnosis notices that a repair is already under way. Its PR titles name the cause, so test cause-finding without it.
- `later.json` is for testing recovery, and only up to the time being replayed: a run counts as finished only after its `completed_at`.

**Never show one diagnosis the evidence of both `hi17` and `hi18`.** The PR window of `hi18` contains the two fixes for `hi17` (autolens_workspace_test#399 and autofit_workspace_test#132), and their titles answer it.

## The incidents

| Id | RED read (UTC) | Class | Causes | In short |
|---|---|---|---|---|
| `hi02` | 2026-10-01 12:37 | stale evidence | 1 | Heart cited a CI run from April |
| `hi09` | 2026-11-26 11:37 | software defect | 5 | Eleven failures after several defaults changed at once |
| `hi12` | 2026-12-10 12:53 | local checkout | 1 | Four laptop checkouts were behind origin |
| `hi13` | 2026-12-11 12:41 | transient or CI race | 1 | A test read the clock twice across a second boundary |
| `hi15` | 2026-12-14 14:17 | software defect | 2 | A library regression, and an install check using an old workspace |
| `hi16` | 2026-12-19 03:05 | obsolete validation | 1 | A listed known failure started to pass |
| `hi17` | 2026-12-21 12:34 | obsolete validation | 2 | Pinned values did not follow a library fix; separately, a jax release broke a script |
| `hi18` | 2026-12-21 21:53 | software defect | 1 | An unguarded import of an optional package |

`hi17` and `hi18` share the sentence `release validation FAILED (stage integrate)` and the same Heart reason id, but nothing else.

## The classes

An incident takes the class of its main cause. Each cause also has its own.

| Class | `class` value | Meaning | Usual owner |
|---|---|---|---|
| Stale evidence | `stale_evidence` | Heart read an old or superseded result. The code is fine | Heart |
| Local checkout | `local_checkout` | A checkout on one machine is behind, dirty or on a branch | Whoever uses that machine |
| Transient or CI race | `transient` | The same commit can pass or fail: clocks, runners, network | The repository with the flaky test or workflow |
| Software defect | `software_defect` | Library code is wrong | The library |
| Obsolete validation | `obsolete_validation` | The code changed on purpose, or a dependency did, and a test or pinned value did not follow | The repository with the test |
| Release integration or packaging | `release_integration` | The code works, but the way it is built, installed or checked for release does not | Heart, or the release tooling |
| Human-only | `human_only` | Needs a decision or a credential only a person has | The human |

No fixture has the class `human_only`.

## Reading `expected.json`

- `status` says how well the full record supports the cause: `established`, `probable` or `unknown`. A diagnosis that sees only `evidence.json` may claim less, never more.
- `incidents` counts separate pieces of work, and each cause names the one it belongs to.
- `culprit_in_window` is false when no PR in the window is to blame. `why_not_in_window` gives the reason.
- `recovery` gives the state the incident should be in at a given time.
- A source starting `judgement:` is an opinion, not a record.

## Reading `checks` in `later.json`

Each later run's `checks` gives the result of every failure in `evidence.json` in that run: `passed`, `failed`, `timeout` or `absent` (the run does not have that check). They were read on 2026-12-22 from each run's own artifacts: `results-scripts-*` for scripts and `verify-install-release` for install checks. Two were read differently:

- `hi13`: the re-run (attempt 2) saved no per-test results. Its job log shows all nine tests of `test_fit_status.py` passing, at the commit where one of the nine had failed.
- `hi15`: check F is `absent` from the Smoke Tests re-run, because that workflow has no install checks. Its results name the project `autolens_workspace_test`, which is `autolens_test` elsewhere.

## Reading `environment`

Each run's `environment` lists every package whose version differs between the runs being compared, whether or not it mattered. Packages not listed were the same in that job; other jobs in the run can show further pre-release differences. `null` means the log shows no install. `environment_from` says which job was read. Where an incident has several failing jobs, the others gave the same difference.

| Failing run | Packages that changed since the last passing run |
|---|---|
| `hi09`, `hi16` | Only the five PyAuto libraries |
| `hi13` | idna |
| `hi15` release run | The five libraries and astropy-iers-data |
| `hi15` smoke run | astropy-iers-data and tifffile. The libraries are installed from source |
| `hi17` release run | The five libraries and astropy-iers-data |
| `hi17` smoke run | jax, jaxlib, imageio and astropy-iers-data |
| `hi18` | The five libraries, jax, jaxlib, imageio and astropy-iers-data |

`hi02` and `hi12` have no logs to compare; `no_environment` says why. Every pair used the same Python version, and the same operating system image with two exceptions: the `autolens, weak` job of the `hi09` failing run had an older image, and the earlier passing smoke run in `hi16` had an older one than the two failures after it.

## How they were made

A one-off script, not kept here, built them on 2026-12-22 from saved CI artifacts and logs, Heart's published README history, Heart's saved validation reports, the shift records in PyAutoMind, and GitHub.

- **PR windows.** Every commit between the two SHAs was listed. Each is part of a listed PR or appears under `commits_without_pr`. Release integration reports give SHAs for the libraries; the other repositories' SHAs come from the checkout step in the log.
- **`reasons`** are Heart's published words, or the shift record's for `hi12`.
- **`reasons_detail`** is rebuilt. Heart only began publishing it on 2026-12-22, so Heart's own code was run on the old reports to get the ids and signatures.
- **`heart_label`** is the automatic label in the validation report. It is often wrong.
- Tracebacks are cut to their last lines, with machine paths removed.

## Known gaps

- `hi02`: the April run's log is gone, and why Heart picked that run is unknown.
- `hi12`: only the reason text survives. The commits the checkouts were at, and when they were pulled, are unknown.
- `hi15`: the workspace smoke log prints no library SHAs. They are each repository's `main` when the log shows the clone.
- `hi16`: the failing script left no output, only its exit code. The evidence alone cannot show why. `hints.json` quotes the file it tests against.
- `hi15`: the evidence does not say that check F used the workspace of the last release. The run's log does, and `hints.json` repeats it.
- `hi17`: `evidence.json` alone makes jax the probable trigger of the smoke failure, not a proven one. The error names jax, but three other packages changed too. The fix PR has the proof: the script passes on one jax version and fails on the other.
- `hi17`: `observed_at` is the second RED reading, so that the smoke run is included. `first_red_at` is the first.
- `hi18` (and `hi17`): the last passing run used two PyAutoHands commits, because one merged while it ran. The window starts at the one most jobs used.
- PR titles and file lists were read on 2026-12-22 and could have been edited since the merge.
