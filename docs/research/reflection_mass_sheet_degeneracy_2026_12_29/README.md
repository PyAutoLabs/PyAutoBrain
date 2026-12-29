# Pilot: the mass-sheet degeneracy

The first real run of Reflection (knowledge review orchestrator), 29 December 2026, on
`lensing/mass-sheet-degeneracy` at PyAutoMemory commit `9a66c05e88f5`. PyAutoMemory was
only read. One session wrote the review and another judged it. Neither was told what
anyone expected. No human has ruled on the findings yet.

[report.md](report.md) is the page to read. `review.json`, `second.json` and
`outcome.json` hold what the two sessions wrote and what the check made of it.

## What it found

Eight findings on ten claims. The second reader kept one as written, reworded seven and
rejected none.

| | Finding | Rests on |
| --- | --- | --- |
| f1 | The page scales the source and the time delays by (1 − λ). With its own formula they scale by λ | Calculation, done twice |
| f3 | The Einstein radius page says a mass sheet rescales θ_E. It does not | Calculation, done twice |
| f4 | The internal kind is defined wrongly, and the page does not say which measurement limits which kind | Calculation, done twice |
| f5 | "Power-law with multipoles" is offered as flexible enough for H0. Multipoles add no radial freedom | Calculation, done twice |
| f2 | The ~8% error and the move towards Planck rest on an entry that records only its paper's title | Gap in our records |
| f6 | Kinematics is said to "close" the degeneracy. What we hold shows that it limits it | Source entries and calculation |
| f7 | Double source planes, and time delays with a known cosmology, are missing as ways to limit it | Source entries |
| f8 | Substructure is listed as safe. Detections are, and subhalo masses are not | Calculation, done twice |

f1 and f3 were also checked numerically afterwards, outside the process. For a singular
isothermal sphere with λ = 0.8, the source position and the time delay are both multiplied
by 0.8, where the page gives 0.2, and the Einstein radius does not move.

An apparent contradiction turned out not to be one. The page says imaging cannot break the
degeneracy on its own, and a 2026 entry says imaging alone can constrain it. The entry is
about two source planes with a prior on the expansion history, so both hold. The advice is
to add the condition (f7), not to correct the page.

Nine entries filed under this topic say what their paper found, and the page names none of
them.

## What the pilot showed about the process

- **The second reader earned its cost.** It caught a claim about weak lensing that nothing
  supported (f4), a quote that stopped just before the sentence that mattered (f2), and a
  second place with the wrong factor that f1 had missed.
- **It rejected nothing.** That may mean the review was sound, or that both sessions think
  alike. One run cannot tell.
- **The strongest findings came from calculation,** not from newer papers. For six of the
  ten claims, no source entry shows them.
- **It did not try the side-by-side comparison.** Neither session raised a `contradiction`
  finding, so that part has only been tested on made-up pages.
- **Cost:** 206,259 tokens and about 4 minutes of session time.
