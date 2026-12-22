# Reduction pipeline: commands, names and rules

Read the section for the rung you are on ([`SKILL.md`](SKILL.md)).

## Rung 1: start the project

Scaffold it with the domain assistant's `start-new-project`, then register it:

```bash
pyauto-brain cortex birth reduce_<instrument>_<filter> --category development \
  --assistant autolens_assistant --summary "<one line>" --writeup autoreduce_workspace
```

Dry run by default. With `--apply` it also prints the `cp` line that puts the
handoff template in place. A name that does not follow
`reduce_<instrument>_<filter>` gets a warning, not a refusal.

## Rung 2: the handoff file

PyAutoCortex `REFERENCE.md` ("The handoff file") owns the format, and
`scripts/cortex.py` owns the only reader. In short:

- A finding is a table row whose id is capitals then a number (`B1`).
- Columns are found by header name, so keep the names; their order is free.
- Write a pipe inside a cell as `\|`.
- Longer notes go below the table. The row stays.

Choosing the tag:

| Tag | The evidence needs | Examples |
|---|---|---|
| `STAR` | stars, blank sky or the reduction products | PSF core residuals, noise correlation, registration, cosmic-ray clipping |
| `LENS` | a lens or galaxy fit | lens-core residuals, a mass slope or subhalo that changes with the reduction |

If a LENS finding can be shown on stars, show it on stars too: only then can
PyAutoReduce test it.

## Rung 3: what counts as routed

| `Routed to` | Example |
|---|---|
| An issue | `PyAutoReduce#97` |
| A Mind prompt | `draft/feature/autoreduce/<name>.md` |
| An epic phase | `data-reduction phase 6a` |
| Dropped on purpose | `none: superseded by a later finding` |

Where each kind usually goes:

| Kind | Target |
|---|---|
| bug, feature | PyAutoReduce |
| library | PyAutoArray or PyAutoLens |
| guidance | the write-up (rung 4), or the assistant's guidance |

Moving a prototype into the library: keep the numbers it produced as the check,
write unit tests on small arrays (no network, no `drizzlepac`), and record the
script it came from in the issue.

## Rung 4: where the write-up goes

| Repo | Path |
|---|---|
| autoreduce_workspace | `scripts/<instrument>/start_here.py` |
| autolens_workspace | `scripts/imaging/data_preparation/<instrument>_<filter>.py` |

`<instrument>` here is the workspace folder, such as `hst_acs` or `hst_wfc3_ir`.
Precedents: autoreduce_workspace `scripts/hst_wfc3_ir/start_here.py` and
`exposure_stars.py`; autolens_workspace `hst_wfc3_ir_f160w.py`. Extend an
existing file rather than add a second one for the same filter. Prose follows
[`../TUTORIAL_WRITING_STYLE.md`](../TUTORIAL_WRITING_STYLE.md).

## Rung 5: the maturity rows

PyAutoReduce `docs/maturity/README.md` owns the rules. Each row is one
instrument, filter and product (`mosaic` or `exposures`), with two bars:
`bar1_stars` for STAR evidence and `bar2_lensing` for LENS evidence.

1. Run the autoreduce_workspace script on released PyAutoReduce code. Note the
   full commit SHA and where the numbers are. `git tag --contains <SHA>` must
   list a release.
2. Show the human the numbers and the proposed status. They rule it.
3. Edit the row and its decision page. A `passed` bar needs a `reproduction:`
   block with `script`, `pyautoreduce_revision` and `result`.
4. Run `python -m pytest test_autoreduce/test_maturity.py` in PyAutoReduce.
5. Run `python tools/maturity_surfaces.py --write` in autoreduce_workspace.
6. Ship PyAutoReduce first.

A bar that fails, or that nobody has checked, stays in the record. That is a
result too.
