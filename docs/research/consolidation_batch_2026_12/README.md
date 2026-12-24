---
orphan: true
---

# Consolidation batch: December 2026

Run on 24 December 2026. A script picked the records, one session wrote the
lessons and a second session judged them. Nothing has been added to Memory. A
human rules on each lesson below.

## Result

**Finished work does hold lessons worth keeping, but they need an independent
reader.** The author wrote 7 lessons. All 7 passed the automatic checks. The
reviewer kept 2 as written and narrowed 5. None was rejected.

| Lesson | Review | What the reviewer changed |
| --- | --- | --- |
| Check a gradient away from a perfect circle as well as at it. | keep | |
| Lenstool's local image search misses images nobody observed. | keep | |
| Surroundings and line of sight do not explain the large, aligned shears fitted to SLACS lenses. | narrow | Add the chance level for alignment (33%) and the redshifts it was measured at. |
| The default 5 inner steps of `af.NSS` are too few. | narrow | Best fits were right in three 5-step runs with 500 live points. The error in log Z can be high or low. |
| Nautilus with 150 live points can finish in a wrong mode. | narrow | One system, one run per model, with wide priors. The PyAutoFit default is 3000. |
| A clip that avoids a NaN can leave wrong finite values. | narrow | The shear was 16% wrong, not 5.6%. |
| Tied coordinates can make NumPy and JAX evidences differ. | narrow | Check first that JAX is in 64-bit. Near-ties count too, not only exact ones. |

The full lessons are in `lessons.json`. The reasons and the new wording are in
`review.json`.

## What the automatic checks missed

- **A wrong number.** The finished record gives one error, 5.6%, for convergence
  and shear together. The original issue measured 16% for shear. The quote was
  real, so the check passed.
- **Evidence that was left out.** The reviewer found records the author had not
  cited that limited the sampler and NumPy against JAX lessons.
- **Limits beside the wrong result.** "Pandora" passed as a limit on a 75% figure
  because it was in the same sentence, next to a timing.

## Did the finder help?

The finder considered 283 records from December that were not about our own
tooling, and picked 10. Five more were drawn at random and mixed in. The author
was not told there were two groups.

| Records | Read | Gave a lesson | Cited by a lesson |
| --- | --- | --- | --- |
| Picked by the finder | 10 | 6 | 6 |
| Drawn at random | 5 | 0 | 1 |

"Gave a lesson" is the author's own account. The random record that was cited
supports the NumPy and JAX lesson. If the finder made no difference, a split at
least this uneven would happen about 4% of the time on the first count and 18% on
the second. The finder looks useful, but 15 records are too few to show it.
`found.json` lists the 10 and `control.json` the 5.

## Cost and gaps

- The two sessions used about 590,000 tokens and ten minutes.
- The reviewer could not open the `autolens_profiling` and `autolens_inference`
  pull requests or the science project files. The sampler, shear and Lenstool
  numbers rest on our own records of them.
- The author and the reviewer were separate sessions of the same kind of model, so
  they may share blind spots.

## Run it again

```bash
python3 agents/physiology/_consolidation_finder.py --since 2026-12 \
  --done docs/research/consolidation_batch_2026_12/found.json \
  docs/research/consolidation_batch_2026_12/control.json
python3 agents/physiology/_consolidation.py \
  docs/research/consolidation_batch_2026_12/lessons.json \
  --review docs/research/consolidation_batch_2026_12/review.json
```

The first command gives the next batch. The second reads today's records and
Memory pages, so its answer can change as they do.
