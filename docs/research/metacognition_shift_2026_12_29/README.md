---
orphan: true
---

# Metacognition shift, 29 December 2026

Ten software claims, each reviewed by a separate session that did not produce the
evidence. The reviewers read the original records and ran no solver, sampler
or likelihood. Every number below marked "checked" was recomputed from the
committed records a second time. No verdict, default or acceptance limit changed, and
no experiment was filed.

## Results

| | Claim | Finding | What it affects |
| --- | --- | --- | --- |
| 1 | The PyAutoFit release did not change NSS | **Supported**, by stronger evidence than the proposal cites | The verdict in PyAutoInsight#58, waiting for a ruling |
| 2 | `smooth_counts=True` helps gradient searches and does no harm | **Not supported as worded**; it helps on one mesh of three | A default that is merged but not released |
| 3 | The new PSF blur is 25 to 35% faster | **Holds on a CPU**, about 23% in batches; no GPU timing | A change that is merged but not released |
| 4 | 800 live points make NSS reliable | **Not shown**; less noisy, but tried on one dataset of five | The settings planned for the next scored wave |
| 5 | The route gate picks the faster interferometer route | **Wrong in one of eight cells**, by 18% | A default since October |
| 6 | Numba gives the most likelihoods per CPU node | **Direction likely right, size overstated** | 31 October designations |
| 7 | NSS is the best search on the blend problem | **Only where a likelihood is almost free** | How the search ranking is read |
| 8 | Dense likelihoods are best on an A100, with matching values | **Faster: yes. Values: only in the batches tested** | A rule in the library that names no batch limit |
| 9 | A 1.0" starting grid is right for cluster point sources | **No longer holds**; already replaced in practice | A decision record that was never updated |
| 10 | Only Prodigy finds the best fit on three Gaussians | **Only at default settings** | Advice on maximum-posterior searches |

## 1. NSS release check (waiting for a ruling)

[PyAutoInsight#58](https://github.com/PyAutoLabs/PyAutoInsight/pull/58) (merged, not yet ruled on)
proposes that `af.NSS` at PyAutoFit 2026.12.20.1 is accepted at a rate consistent with wave 2.

**Supported, by better evidence than the proposal uses.** It rests on 12 of 22 runs
accepted, a 95% interval of 35 to 73%, which is weak. The same seeds were also run in wave
2, and that comparison is now on `main`. Checked: all 21 pairs used the same number of
likelihood evaluations, and ln Z agrees to 3e-12 nat. They are separate runs, on
different machines and JAX versions.

- This passes the rule frozen in the second card, `tasks/nss_release_paired_review.md`
  (19 of 21 within 0.01 nat). No verdict is proposed for that card yet.
- "Consistent" does not mean reliable. In wave 2, 92 of 250 runs were rejected.
- It covers one dataset, 200 live points, 50 steps and 64-bit CPU. The four other
  datasets, and every release since, are untested.

**Test that could overturn it:** 18 same-seed runs on the other four datasets, about 25
minutes on a laptop (estimated). It is overturned if a pair differs by more than 0.01 nat
and a rerun of the old commit on the same machine matches wave 2.

## 2. Smooth ray counts as the `Adapt` default

[PyAutoArray#802](https://github.com/PyAutoLabs/PyAutoArray/pull/802) merged on 28
December. No release contains it yet.

**Not supported as worded.** The claim reviewed was that it makes gradient searches find
the best fit without harming the lens. Removing a known jump may still justify the
default, but that is a different argument.

| Mesh | L-BFGS starts that succeed, off | On |
| --- | --- | --- |
| RTU | 3 of 12 | 11 of 12 |
| Delaunay | 1 of 12 | 1 of 12 |
| DelaunayNN | 1 of 12 | 1 of 12 |

- Adam never succeeded on RTU, with the option on or off.
- "No harm to the lens" rests on one simulated lens and two Nautilus seeds. In the
  Delaunay scripts the mass centre is fixed at the truth, the adapt image is the noiseless
  true image and the priors are narrow. The reviewer inferred the same for RTU.
- The RTU rows and scripts were not found in any repository. The Delaunay ones are only on
  an unmerged autolens_profiling branch, `claude/optimistic-lamport-a2t7zf`.
- Evidence the decision does not cite mostly favours it. The largest irregularity fell from
  125 to 2.9 for group Delaunay, and interferometer steps fell from 0.9 to 0.035.
- The completion record asks for a real lens before the release that carries this. No
  task for that test was found.

**Test that could overturn it:** the option off and on for four new simulated lenses, with
12 starts from wide priors, a free mass centre and an adapt image from an earlier fit. The
cost is a guess, about 120 CPU hours.

## 3. Faster PSF blur

[PyAutoArray#796](https://github.com/PyAutoLabs/PyAutoArray/pull/796) merged on 27
December and is used on every JAX backend.

**Holds on a CPU. Not timed on a GPU.** Checked: it is faster in all seven measured
cases, with the same answer to rounding.

| Case | Time saved |
| --- | --- |
| HST, one model per call | 35% |
| JWST, one model per call | 29% |
| Euclid, one model per call | 25% |
| JWST, four models per call | 23% |
| JWST gradient | 11% |

- **"25 to 35%" describes one model per call.** A default Nautilus fit sends 100
  at a time. The nearest measurement is four, at 23%.
- **The pull request itself asks for a GPU timing first.** No task for it was found.
- **The GPU gradient is the likeliest place for a slowdown** (inferred). About 13,000 empty
  pixels all read the same element, so the backward pass adds them all into one.

**Test that could overturn it:** old and new code on one A100 for JWST and HST, with 1 and
64 models and a gradient. Up to one GPU hour. It is overturned if any row is more
than 3% slower.

## 4. 800 live points for NSS

**Less noisy: yes. Reliable: not shown.** Checked on one data realisation: 800 live points
were accepted on 19 of 20 seeds against 13 of 20 with 200, and the scatter in ln Z fell
from 1.78 to 0.51 nat.

- 19 of 20 still allows a true rate as low as 78%.
- Realisation 2 is where 200 live points twice ended in a wrong mode, in 50 runs. 800 was
  never tried there, or on the other three.
- The runs used 50 steps. The library default is 5, so raising live points alone is not
  what was tested.
- With 200 live points, ln Z on a 50-parameter Gaussian is 14 to 18 nat too high on all 10
  seeds. Whether 800 helps with that error is unknown. PyAutoInsight's ready card
  `tasks/nss_evidence_bias_d20.md` asks whether that error exists at 20 parameters.

This bears on PyAutoMind's `draft/feature/autofit_inference/nss_800_live_points_next_wave.md`,
which plans 800 for the next wave. That wave would supply the missing evidence, so this is
not a reason to stop it. It is a reason not to recommend 800 to users before it reports.

**Test that could overturn it:** 120 new runs on realisations 2 to 5, about 2 to 4 CPU
hours. A human needs to set the share that counts as reliable. The reviewer suggests 0.9.

## 5. Interferometer route gate

A cost model picks between two routes for the curvature matrix, `direct_conv` and an FFT. The
[decision](https://github.com/PyAutoLabs/PyAutoPulse/blob/main/decisions/interferometer-route-gate-cost-model.md)
is from 15 October.

**Right in seven of eight measured cells, wrong in one.** Checked: for the Delaunay source
at `alma_high` on a quiet RAL node it picks the FFT at 9.3 s, but `direct_conv` takes 7.9 s.
An earlier run on a loaded node showed the same.

- The answers agree, so the cost is time only: the call takes 18% longer in this cell.
- The miss was noted on a loaded node and left for later. The quiet rerun confirms it, and
  the decision names such a timing as a reason to revisit it.
- Refitting the constants may not be enough. An earlier RAL timing on another dataset has the
  FFT faster than the model expects. Here it is slower. (Our inference.)
- The unit test would not notice. It checks 12 stored points, one of them this case marked as
  "fft", and does not include the later faster kernel.

**Test that could overturn it:** both routes timed on one quiet node for `alma_high` with a
larger mask, at four source sizes. Up to three hours of one exclusive node.

## 6. Numba on a many-core CPU node

The [designations of 31 October](https://github.com/PyAutoLabs/PyAutoPulse/blob/main/decisions/interferometer-delaunay-standard-cpu-many-core.md)
rank setups by likelihoods per second on a full node.

**Numba probably does lead, but by much less than recorded.** No full node was ever run.
Each rate is one timing multiplied by the number of copies that fit.

| Interferometer cells | Numba lead as recorded | If JAX needs one core, not eight |
| --- | --- | --- |
| `sma` | 22.7 to 22.9 | 2.8 |
| `alma` | 17.7 to 22.6 | 2.2 to 2.8 |
| `alma_high` | 6.6 to 6.8 | 1.9 to 2.0 |
| `jvla` | 2.2 to 2.3 | 1.5 to 1.6 |

- **JAX is charged eight cores per likelihood and seems to use one or two.** Checked: the
  one-minute load on the quiet node was 1.0 to 1.6 at the start and end of all eight
  JAX runs. Its multi-threading was switched off by a flag. The right-hand column is our
  calculation, not a measurement.
- **JAX has since got faster.** That flag cost 18 to 50% on pixelized likelihoods, and JAX 0.12
  no longer needs it. The rows were not repeated.
- **Perfect scaling is assumed.** Later numba fits kept 28% efficiency at 32 cores. That
  includes the sampler's own work, so it may not apply to slow likelihoods. Nothing comparable
  was found for JAX. The decision says a measured efficiency that reorders the setups
  supersedes it.

**Test that could overturn it:** fill one node with numba, then with JAX on 1, 2, 4 and 8 cores
each, for the Delaunay `jvla` case, and count likelihoods. Up to four hours of one
exclusive node.

## 7. NSS ranked first on the blend problem

**The numbers are right. "Best search" is not supported.** Checked: NSS needs 33 s per right
answer and Nautilus 247 s, over 250 runs each.

- **NSS is wrong in 92 of 250 runs and gives no warning.** Nautilus was right in all 250. Time
  per right answer counts the wrong runs, but assumes that a user can spot them.
- **The lead needs an almost free likelihood.** NSS makes 3.3 million calls per right answer,
  Nautilus 19,000. The order reverses once a call costs about 64 microseconds more
  (inferred). At 39 ms, the HST Gaussian-light call on a CPU, that is 36 hours against
  17 minutes. Batching or a GPU would change this.
- **At 50 parameters NSS passed 0 of 10** at these settings. Nautilus with 400 live points
  passed 19 of 20.
- In its favour, NSS also leads on the separated problem, and most failures are noise in
  ln Z. For the posterior alone it passed 248 of 250 (the reviewer's count).

The README ranks one task on one dataset and says so. The risk is reading that rank as
advice for lens models.

**Test that could overturn it:** 60 NSS runs with 800 live points against 10 Nautilus runs on
the same hardware, counting calls. A human sets the required share of right runs first.

## 8. Dense likelihoods for pixelized imaging on an A100

**Dense is faster in all eight cases, by 1.2 to 3 times. The matching values were shown only at
the batch sizes tested**, which are 1 to 64 depending on the dataset and 16 for HST.

- **An HST batch of 50 gave wrong likelihoods in September.** Checked: all 50 Delaunay models
  differ from the same models run alone, by a median of 6,400 in log likelihood. So do
  all 44 rectangular models with finite values. Batches of 16 and 20 were right.
- **The bug is still an open draft**, PyAutoMind's
  `draft/bug/autoarray/batched_jit_vmap_b50_wrong_log_likelihood_a100.md`. No fix or rerun was
  found. The designations do not mention it.
- **Added after the shift: the cause is very probably a known XLA bug.** An inverse FFT with 2^31
  or more output values skips part of its scaling, which HST with 1,500 source pixels reaches at
  a batch of 45. Copying that error on a CPU gives the wrong A100 values for all four models
  tested, to within 0.03. No jaxlib release has the fix yet, and a GPU run has still to confirm
  it. The draft has the details.
- **The rule names no batch limit.** `setup_rules.yaml` in PyAutoArray says "any imaging
  dataset", and Nautilus sends 100 models at a time by default. At 100 this case ran out of
  memory, which at least fails visibly. The recorded HST fits used 20.
- **The parity check could not see it.** It runs one model alone. The batched check uses copies
  of one model.

**Test that could overturn it:** 50 different HST models from real searches in batches of 16, 20,
32 and 50, each compared with the same model run alone. Up to one A100 hour.

## 9. Starting grid for cluster point sources

The [decision of 23 October](https://github.com/PyAutoLabs/PyAutoPulse/blob/main/decisions/cluster-pointsolver-starting-grid.md)
keeps a 1.0" grid and adds a check for missed images.

**Later evidence contradicts it, and practice has moved on.** Checked: on nine new cluster sets,
some built to be hard, the 1.0" grid lost 420 of 2,745 images. The certified solver lost none on
the 12 sets it accepts. The workspace scripts now use that solver.

- The record still reads as current. It has no note that it was replaced.
- It also omits that 1.0" missed 12 of 108 images on one of its own three datasets.
- The check was never built. Its draft,
  `draft/feature/autolens_workspace/cluster_point_solver_validation_check.md`, may no longer be needed.
- The certified solver refuses lenses with mass in more than one plane. No evidence was found on
  the best grid for those.

No experiment is needed unless the 1.0" grid is still wanted somewhere.

## 10. Only Prodigy finds the best fit

**The counts are right, but they compare default settings, not methods.** Prodigy succeeded in 152
of 250 blended runs and 250 of 250 separated ones. Five other searches never did.

- **BFGS and LBFGS had one start against Prodigy's 48.** Checked: most of their blended runs, about
  84% and 92% for LBFGS and BFGS, ended with the Gaussians in a forbidden order and a
  non-finite value. Most probably started that way (inferred).
- **LBFGS does find the blended best fit from a better start.** Checked: started from a long Adam
  run, it matches the reference to within 0.01 on all five datasets. On the separated problem
  the same route fails.
- **Adam and Lion could not travel far enough** (inferred). The best fit needs a normalisation
  near 50 and starts go up to about 25. At their default step sizes, 300 steps cover 3 and 0.3.
- **On a lens the picture differs.** In an earlier HST test Adam, ADABelief and Lion each reached the
  right solution from 15 to 18% of 128 starts.

**Test that could overturn it:** LBFGS from the same 48 starts as Prodigy, 50 runs of each search per
problem. About 20 CPU hours, a guess.

## What the pilot learned

- **The reviewers gave the value again.** The script read "not shown" for seven of the eight
  claims it could take and "narrowed" for one, mostly because no human had set a limit. It did flag the
  missing GPU case.
- **A real Adaptation verdict did not fit either claim form.** "Nothing changed" is neither
  a speed claim nor a recovery claim. A ranking of two searches fits badly too, because
  the recovery form has no place for a rival.
- **The proposal test.** `metacognition.md` asks for a trial on the next two Adaptation
  verdicts, recording whether each review narrowed the claim, corrected an error or improved the
  experiment. The NSS release check is the first. The review found stronger evidence than
  the proposal cites and named the next experiment. One verdict is left to try.
- **Cost.** Ten reviews used about 2.1 million tokens, 167,000 to 255,000 each, and took about three
  minutes each. The shift took under half an hour of its hour. Reading the results now takes
  longer than producing them.

## Errors in the claim files

The claim files are kept as the reviewers saw them. The reviewers found these errors, which
do not change the results above.

- `nss_800`: the 63% pools five realisations, and the like-for-like figure is 58%. The run
  listed as left out most likely belongs to the 200-point arm. The 1 nat limit already existed.
- `smooth_counts`: the off arms are missing, one evidence label is wrong, and the claim is
  worded more strongly than the pull requests.
- `psf_fft`: "as a search makes it" describes one model per call, which no default search uses.
- `route_gate`: a third constant, 1.32, has shipped since the decision. The ranges
  cover fewer calls than the repeats listed.
- `ranking`: it leaves out Nautilus's own results, the times and the protocol's limits.
- `cpu_node`: "one likelihood per core" is wrong where memory is the limit, for example 78
  copies on 236 cores. The software and nodes differ between arms in the imaging rows, and
  the file says they match.
- `a100`: both arms used the same batch size, although the file says each had its own.
- `prodigy`: it hides that the searches had different numbers of starts.

## Files

Each folder holds `assessment.json`, the reviewer's own record, and `claim.json` where a
claim form fitted. To repeat a check, run this from PyAutoBrain:

```bash
python3 agents/physiology/_metacognition.py \
  docs/research/metacognition_shift_2026_12_29/psf_fft/claim.json \
  docs/research/metacognition_shift_2026_12_29/psf_fft/assessment.json
```

Sources were read at autofit_inference `8927a0f9` and autolens_profiling `50339807`.
