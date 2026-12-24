# Metacognition review: Jacobi as the Mapper default

Reviewed on 24 December 2026 by a separate session that did not produce the
evidence. It read the original records and ran no solver. The
[decision of 8 October](https://github.com/PyAutoLabs/PyAutoPulse/blob/main/decisions/linear-solver-mapper-default-jacobi.md)
is unchanged, and only the human may change it.

## Result

**Keeping `pdip_jacobi` is reasonable. The cost reason is weaker than recorded,
and stability is shown only near the truth.** Jacobi converged on all 24 Mapper
systems and matches `pdip_raw` at any level the likelihood would notice.

| Source | Cost of `pdip_raw` relative to Jacobi, recorded batch of 8 (A100) | Solved alone at the dataset's noise, median ms (raw, Jacobi) |
| --- | --- | --- |
| Delaunay | 1.05 | 23.6, 29.8 |
| Mixed MGE and Delaunay | 1.15 | 31.1, 33.3 |
| Rectangular | 1.62 | 32.5, 23.5 |

- **The recorded batch is not what a search runs.** It mixes three noise levels,
  and a batch takes as long as its slowest system. The low-noise systems slow
  raw down. A search uses one noise map, where raw may be the cheaper solver for
  Delaunay and mixed sources. That batch has not been timed.
- **Stability rests on four nearby parameter vectors per source type.** If mixed
  systems failed as often as the MGE-only ones did, four would all pass by
  chance 21 to 38 percent of the time.
- **Rectangular misses the accuracy limit with both solvers.** The error is in
  pixels about a million times fainter than the brightest, so it does not matter
  for the likelihood. It is not a reason to prefer either solver.
- **`certified` was set aside on a cost that was measured for `pdip_raw`.** Solved
  alone it took 5.7 ms against Jacobi's 29.9 on Delaunay. It has no batched timing
  in this evidence, and it failed to certify one mixed system.

## Tests that could change this

1. Time the four systems at the dataset's own noise as one batch, on the A100.
   `timing.py --batch-sizes 4` selects them. This checks the cost reason alone.
2. Solve 32 mixed systems drawn from the full priors. One failure by Jacobi alone
   overturns the decision. Estimated at up to one A100 hour, with a small new
   capture script.

The second is the draft card in `assessment.json`. Neither has been filed or run.

## What the pilot learned

The control check read `narrowed` and passed three cases. The reviewer accepted
none. The check compares what the claim file states, so it could not see that the
batch was unlike a real search. The reviewer also corrected the claim file, which
first said the solver was cheaper on CPU. The decision quotes A100 costs only.

`claim.json` was built from the raw records by script. To repeat the check, run
this from PyAutoBrain.

```bash
python3 agents/physiology/_metacognition.py \
  docs/research/metacognition_jacobi_2026_12_24/claim.json \
  docs/research/metacognition_jacobi_2026_12_24/assessment.json
```
