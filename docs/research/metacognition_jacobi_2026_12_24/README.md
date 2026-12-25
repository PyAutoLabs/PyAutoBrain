---
orphan: true
---

# Metacognition review: Jacobi as the Mapper default

Reviewed on 24 December 2026 by a separate session that did not produce the
evidence. It read the original records and ran no solver. The
[decision of 8 October](https://github.com/PyAutoLabs/PyAutoPulse/blob/main/decisions/linear-solver-mapper-default-jacobi.md)
is unchanged, and only the human may change it.

This is software Metacognition. The data come from lens models, but the question is how
reliable and fast a solver is, not what the lenses are like.

## Result

**Keeping `pdip_jacobi` is reasonable. The cost reason is weaker than recorded,
and its stability is tested directly only near the truth.** Jacobi converged on all
24 Mapper systems and matches `pdip_raw` at any level the likelihood would notice.

| Source | Cost of `pdip_raw` relative to Jacobi, recorded batch of 8 (A100) | Solved alone at the dataset's noise, median ms (raw, Jacobi) |
| --- | --- | --- |
| Delaunay | 1.05 | 23.6, 29.8 |
| Mixed MGE and Delaunay | 1.15 | 31.1, 33.3 |
| Rectangular | 1.62 | 32.5, 23.5 |

- **The recorded batch is not what a search runs.** It mixes three noise levels,
  and a batch takes as long as its slowest system. The low-noise systems slow
  raw down. A search uses one noise map, where raw may be the cheaper solver for
  Delaunay and mixed sources. That batch has not been timed.
- **Direct stability tests cover four nearby parameter vectors per source type.** If
  mixed systems failed as often as the 48 MGE-only systems in `slam48_hst`, four would
  all converge by chance 22 to 39 percent of the time. A stronger probe compared
  batched and single solves and found no sensitive lane. By the same reasoning that
  would happen by chance about 7 percent of the time.
- **Rectangular misses the accuracy limit with both solvers.** The error is in
  pixels about a million times fainter than the brightest, so it does not matter
  for the likelihood. It is not a reason to prefer either solver.
- **The decision's cost figure for `certified` was measured for `pdip_raw`.** Setting
  `certified` aside for now looks right, for a reason the decision does not cite. See
  the next section.

## Evidence the review missed

`assessment.json` is the reviewer's own record. It is as written, except that `purpose`
and `purpose_reason` were added later, when Metacognition became software only. Checking
it afterwards turned up an
[earlier study](https://github.com/PyAutoLabs/autolens_profiling/blob/24050efbb60a2a437a7c87a21e3b6a59d2136718/wiki/campaigns/imaging/certified_solver_phase_c1_lane_rate_2026_09.md)
that neither the decision nor the reviewer's main findings used. It replayed real
Nautilus batches of Mapper-only systems on the A100.

- **With its current fallback, `certified` was slower.** Whole likelihoods took 27 to
  58 percent longer than with library PDIP in batches of 16 and 20. Without the
  fallback they were faster, but some were wrong by up to 141 nats.
- **That study is not a verdict.** Every timed run failed its strict accuracy gate,
  and it says its timings support no production recommendation. In
  batches of 50 every solver gave wrong values, library PDIP included.
- **A guarded `certified` is still open.** It was projected to be cheaper on three of
  four cells and the human let it proceed in September. It has not started. The draft
  is PyAutoMind's `draft/feature/autofit/certified_solver_batched_guard_c2.md`.
- **Jacobi has been used far from the truth on Mapper-only systems.** Library PDIP
  means Jacobi there. In batches of 16 and 20 it disagreed with itself, or returned
  NaN, only on lanes tens of thousands of nats or more below the peak. Whether it
  converged was not recorded, so this is reassuring and not a test.
- **Mixed systems were not replayed.** For them the stability gap stands.

## Tests that could change this

1. Time the four systems at the dataset's own noise as one batch, on the A100.
   `timing.py --groups <group> --batch-sizes 4` selects them, one group per run. This
   checks the cost reason alone, and only near the truth. Real search batches are harder.
2. Solve 32 mixed systems drawn from the full priors. One failure by Jacobi alone
   overturns the decision. Estimated at up to one A100 hour, with a small new
   capture script.

The first is filed in PyAutoMind as a draft that needs a human go for the A100. The
second is the draft card in `assessment.json` and is not filed. Neither has run.

## What the pilot learned

The control check read `narrowed` and passed three cases. The reviewer accepted
none. The check compares what the claim file states, so it could not see that the
batch was unlike a real search. The reviewer also corrected the claim file, which
first said the solver was cheaper on CPU. The decision quotes A100 costs only.
The reviewer was pointed at the cited evidence and so missed the earlier study. The
brief now asks for a search beyond it.

`claim.json` was built from the raw records by script. `improves` and `decision` were
added later. To repeat the check, run
this from PyAutoBrain, with PyAutoMind and PyAutoCortex beside it.

```bash
python3 agents/physiology/_metacognition.py \
  docs/research/metacognition_jacobi_2026_12_24/claim.json \
  docs/research/metacognition_jacobi_2026_12_24/assessment.json
```
