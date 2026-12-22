# Remodelling pilot

Review one question. Are the forward and adjoint transforms still maintaining
separate copies of the MeasurementSet sign conversion? This pilot prints a JSON
report. It does not import the libraries, run scientific calculations, change
either checkout, file work or participate in Auto.

## Run a review

From PyAutoBrain, pass the two local Git repositories in this order. In a flat
task worktree use the following commands.

```bash
python3 agents/physiology/_remodelling.py ../PyAutoArray ../PyAutoGalaxy
python3 -m pytest -q tests/test_remodelling.py
```

Check each local `origin/main` against the remote before drawing conclusions.
For example, compare `git -C ../PyAutoArray rev-parse origin/main` with
`git -C ../PyAutoArray ls-remote origin refs/heads/main`. Repeat for PyAutoGalaxy.
The reviewer stays offline. It reads local tracking refs, ignoring working files
and the index. To revisit the example, append
`--array-ref 73fe33df1dfb6291ccd44a1fbd14339365cb6d84 --galaxy-ref ea3412d06d923dc7097c341149dce9edc6526336`.
A different tracking tip is a gap even if a historical revision is deliberate.

Read `gaps` first. Missing or unparseable files, unverified callers, stale
revisions and inadequate history can prevent a recommendation. An empty list of
findings alone cannot establish that code is healthy. The call list records
syntactic matches. Dynamic dispatch and callers outside these six files require
human inspection.

## Example review on 22 December 2026

**Zero proposals. Keep the shared conversion.** The two revisions above matched
the fetched main branches. Three of the last 20 non-merge changes touching
either transformer file touched both. Inspecting them explains why this count
alone overstates the cost of duplication.

| PyAutoArray commit | What the coordinated edit meant |
| --- | --- |
| `77a4cadd` | A sky orientation correction had to reach multiple transform paths. The change introduced `uv_wavelengths_sky_frame_from` to negate v once per path. |
| `b5ef2e89` | The adjoint caller and numerical kernel needed matching array backend support. Sharing forward and adjoint phase code would not remove that requirement. |
| `cf3bb23e` | Repository-wide line ending normalisation. Discard as maintenance evidence. |

In `autoarray/operators/transformer_util.py`, the forward, adjoint and chunked
mapping kernels call the conversion at lines 72, 126 and 171. The forward
phase has a negative sign and the adjoint phase a positive sign. Combining
them behind a flag would hide a physical distinction. In `transformer.py`,
`TransformerNUFFT.__init__` converts at line 450 before axis scaling.
Its native-grid scatter and backend selection differ from the direct sum.
Removing either public wrapper would also discard beam or array handling.

The forward interface is used by PyAutoArray's simulator (186) and sparse
inversion (683), and PyAutoGalaxy's `FitInterferometer.profile_visibilities`
(500) and `operate/image.py` (412, 587, 734). The conversion belongs below these
callers. Moving it into galaxy modelling would leave the simulator responsible
for its own convention. Line 734 omits the explicit backend seen at the other
two image calls. Its runtime context needs inspection before inferring a defect.
There is no demonstrated obsolete wrapper or reason to reverse this dependency.

## What would justify a proposal?

The offline positive replay uses a deliberately narrow input contract. Both
kernels declare `Input frame: MeasurementSet.` on the first docstring line,
take the same UV and backend inputs and start with the same explicit stack
of u and negative v. Both calculations changed in one previous correction,
both have visible transformer callers and neither delegates to an existing
helper. The report proposes sharing only that calculation. A different frame
or sign, an existing shared helper, or no observed paired correction holds
the proposal. Other spellings need manual review. This rule can yield at most
one finding and cannot establish numerical equivalence.

Before a Growth handoff, an independent scientist should confirm the frames,
phase signs and tolerances. Require unchanged public signatures, return types,
shapes and dtypes. Use the off-axis point in
`test_autoarray/operators/test_uv_sign_convention.py`, test the adjoint identity
and compare baseline and candidate NumPy and JAX outputs in eager and compiled
execution. Compare gradients with finite differences. Fix hardware, shapes
and precision before comparing cold compilation, synchronised warm runtime
and peak memory. These checks are proposed. No numerical implementation changed.

## Gate A

The replay distinguishes one documented duplicate from intentional differences.
The live review avoided reopening a resolved correction. It supplies no estimate
of how often actionable findings recur. Keep reviews manual for now. Before
considering a recurring process, have a human select a second historical
example with a known maintenance cost and assess it without revealing the
outcome to the reviewer. Phase 2 requires a human decision.
