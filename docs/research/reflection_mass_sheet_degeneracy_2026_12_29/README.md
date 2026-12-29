---
orphan: true
---

# Pilot: the mass-sheet degeneracy

The first real run of Reflection (knowledge review orchestrator), 29 December 2026, on
`lensing/mass-sheet-degeneracy` at PyAutoMemory commit `9a66c05e88f5`. PyAutoMemory was
only read. One session wrote the review and another judged it. Neither was told what
anyone expected. No human has ruled on the findings yet.

[report.md](report.md) is the page to read. `review.json`, `second.json`, `lookup.json` and
`lookup_second.json` hold what the four sessions wrote, `asked.json` what the lookup was
asked, and `outcome.json` what the check made of it all.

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

## What the papers said about f2

f2 could not be settled from our notes, so a [lookup](../../concepts/reflection.md) took it
to the papers later the same day. One session fetched the full text of four papers and
read the parts that bear on it. Another checked its answer against their text.

Our page says that allowing an internal mass sheet gave "a larger H0 uncertainty (~8%) that
converges towards Planck". That sentence joins two results:

| Data (Birrer et al. 2020) | H0 (km/s/Mpc) | Error |
| --- | --- | --- |
| Seven time-delay lenses alone | 74.5 +5.6/−6.1 | 8–9%, central value unchanged |
| With 33 SLACS lenses added | 67.4 +4.1/−3.2 | about 5%, at Planck's value |

- The shift between the two was never statistically significant.
- The same collaboration has since said that the second value "should be discarded" ([2025](https://arxiv.org/abs/2506.03023)),
  because the older velocity dispersions behind it were not good enough.
- With better data the shift does not come back: 71.6 +3.9/−3.3 in 2025 and 71.1 +2.4/−2.3 in
  [2026](https://arxiv.org/abs/2610.14781) for the time-delay lenses.

PyAutoMemory already listed newer papers, and nothing in it said the 2020 value had been
withdrawn. The second reader narrowed the answer: the first version left out that the shift
was not significant, and that the 2025 combined value moved up, to 74.3 +3.1/−3.7.

All four papers share authors, so this is one collaboration's account. The searches also
found three papers that nobody read, and the report lists them.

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
- **Cost:** 206,259 tokens and about 4 minutes for the review. The lookup used 257,341
  tokens and about 3 minutes, for one finding.
