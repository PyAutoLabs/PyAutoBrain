---
orphan: true
---

# Consolidation batch: 28 December 2026

The first batch under the [software-only scope](../../concepts/consolidation.md). A
script picked the records, one session wrote the lessons and a second session judged
them. The human then accepted all six, with the reviewer's wording and corrections.
Five were added to Memory and the one on library CI to the `ship_library` skill.

## Result

The author read 10 records and wrote 6 lessons from 5 of them. All 6 passed the
automatic checks. The reviewer called all 6 software, kept 3 and narrowed 3.

| Lesson | Review | What the reviewer changed |
| --- | --- | --- |
| Compare a fixed jitter or zero threshold with the matrix's own values. | narrow | The one example of a harmless fixed number was out of date. PyAutoArray#803 replaced it, because it was wrong too. |
| Before removing a jitter, test fits where only the jitter holds a direction. | narrow | Add mesh pixels with no neighbours. The change broke those fits as well as fits with two sources. |
| Time a JAX compile with an empty cache for each variant. | keep | |
| When a JAX fit is slow, count compiles made outside the likelihood. | keep | |
| Check hypergeometric series out to the edges of the priors. | narrow | Pfaff's transformation alone did not fix `PowerLawBroken`. It also needed 200 terms instead of 20. |
| Library CI tests against old dependency branches of the same name. | keep | It suits the `ship_library` skill or PyAutoHeart's documentation better than Memory. |

The full lessons are in `lessons.json`, as the author wrote them. The reasons and the
new wording are in `review.json`. `found.json` lists the records.

## Corrections made when they were added

The reviewer's new wording replaces only the claim. These lines were also corrected.
`lessons.json` keeps the original text:

- **Fixed jitter:** it now cites `complete/2026/12/mge-fits-independent-of-units.md`. The
  August record is no longer an exception. It also says that `ConstantZeroth` still
  adds a fixed 1e-8, which is filed as an open bug.
- **Removing a jitter:** the suite now has tests for two sources and for pixels with
  no neighbours, though not for every scheme.
- **JAX compile timing:** JAX's own cache key already includes the tuning flag. It is
  XLA's store of tuning choices that ignores it.
- **Compiles outside the likelihood:** tracing costs more than the calculation for a
  few points, not for a million. The reason given for keeping NumPy out of the
  likelihood was not shown.
- **Hypergeometric series:** the wrong sign appeared by an axis ratio of about 0.25,
  not at 1/3. NumPy keeps the direct call at every concentration.

## What the automatic checks missed

- **A record overtaken by later work.** The August record was quoted correctly, but a
  pull request merged on the day of this batch had reversed its conclusion.
- **Part of a cure.** The record says the series needed more terms too. The lesson
  left that out.

## Cost and gaps

- The two sessions used about 600,000 tokens and ten minutes.
- No random records were mixed in this time, so this batch does not test the finder.
- Neither session could open pull requests in `autolens_profiling` or the workspace
  repositories. The reviewer used a copy of `autolens_profiling` instead.
- No library code was run and no timing was reproduced.
- The author and the reviewer were separate sessions of the same kind of model, so
  they may share blind spots.

## Run it again

```bash
python3 agents/physiology/_consolidation.py \
  docs/research/consolidation_batch_2026_12_28/lessons.json \
  --review docs/research/consolidation_batch_2026_12_28/review.json
```

It reads today's records and Memory pages, so its answer can change as they do. For
the next batch, add this `found.json` to the finder's `--done` list.
