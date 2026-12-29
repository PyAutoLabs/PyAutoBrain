---
orphan: true
---

# Reflection on lensing/mass-sheet-degeneracy

Proposals: a human decides what Memory changes. Nothing in PyAutoMemory was changed.

- **8 recommendations for you to rule on**, from 8 findings on 10 claims.
- Read whole: `wiki/lensing/concepts/mass-sheet-degeneracy.md`, `wiki/lensing/concepts/time-delay-cosmography.md`, `wiki/lensing/concepts/kinematics-and-lensing.md`, `wiki/lensing/concepts/external-convergence-shear.md`, `wiki/lensing/concepts/einstein-radius.md`.
- Source entries: 14, of which 9 say what the paper found. Papers were opened only for the lookup below.
- Memory at commit `9a66c05e88f5`. Author: reflection pilot session. Second reader: reflection pilot second reader.

## Understanding

### 1. Write κ → λκ + (1 − λ), β → λβ, Δt → λΔt, and say that λ = 1 means no change

- **Waiting for your ruling.** `f1`, incorrect (wrong as written). Consequence high, confidence high.
- **Memory says**
  - `wiki/lensing/concepts/mass-sheet-degeneracy.md`: “β → (1 − λ) β”
  - `wiki/lensing/concepts/mass-sheet-degeneracy.md`: “rescales the source size by (1 − λ) leaves all image positions and image shapes invariant but rescales **time delays** by (1 − λ).”
- **The source entries** say nothing on this.
- **The reviewer infers** The page mixes two conventions: λ as the factor on κ, and λ as the convergence of the sheet.
- **Worked through:** Take the page's κ' = λκ + (1 − λ). A uniform convergence (1 − λ) deflects by (1 − λ)θ, so α' = λα + (1 − λ)θ. Then β' = θ − α' = λ(θ − α) = λβ, not (1 − λ)β. For the delays, ψ' = λψ + (1 − λ)θ²/2, and φ' = (θ − λβ)²/2 − ψ' = λφ + a term that does not depend on θ. So every delay scales by λ, not (1 − λ). Limit check: at λ = 1 the convergence is unchanged, so β and the delays must be unchanged, but the page's rule sends both to zero. The factor (1 − λ) would be right only if λ meant the convergence of the added sheet, in which case the first formula would read κ → (1 − λ)κ + λ.
  - The second reader, separately: Magnification matrix: A = 1 − ∂α/∂θ. A sheet of convergence s has A = 1 − s. With κ' = λκ + (1 − λ), A' = 1 − λ∂α/∂θ − (1 − λ) = λA. Integrating, β' = λβ. Delays: ½(θ − λβ)² − λψ − ½(1 − λ)θ² = λ(½θ² − θ·β − ψ) + ½λ²β² = λφ + ½λ(λ − 1)β². The last term is the same for every image, so Δt' = λΔt. The page's (1 − λ) is wrong for its own κ formula. I reach the author's result.
- **Looked for what would overturn it**
  - A second definition of λ on the page that would make (1 − λ) right: the summary speaks of a sheet κ_λ, but the formula defines λ as the factor on κ.
  - How other pages scale it: the external convergence page scales H0 with (1 − κ_ext), which agrees with λ = 1 − κ_ext and so with delays scaling by λ.
- **Rests on** worked through from what Memory itself states.
- **Recommendation: correct** in `wiki/lensing/concepts/mass-sheet-degeneracy.md`. Write κ → λκ + (1 − λ), β → λβ, Δt → λΔt, and say that λ = 1 means no change. In the summary, say that the lens convergence is multiplied by λ as well as a sheet (1 − λ) being added. Add that for a line-of-sight sheet λ = 1 − κ_ext.
  - Second reader: keep. This is the most important fault on the page, and the correction is right. The same wrong factor also appears in the source-size bullet, which the proposal does not mention; see missed. When adding λ = 1 − κ_ext, say that it takes a model fitted without the sheet to the true mass.
  - Next: A human accepts the wording. The page is then edited in a PyAutoMemory pull request, with a line in the sub-wiki's log.md.

### 2. Read Birrer 2020 and record the H0 value and error for the time-delay lenses alone and with SLACS added

- **Waiting for your ruling.** `f2`, unsupported (stated without evidence that shows it). Consequence high, confidence high.
- **Memory says**
  - `wiki/lensing/concepts/mass-sheet-degeneracy.md`: “relaxed the power-law assumption and allowed an internal MSD, yielding a larger H0 uncertainty (~8%) that converges towards Planck.”
  - `wiki/lensing/concepts/time-delay-cosmography.md`: “TDCOSMO 2020, releasing the power-law assumption, broadened the uncertainty to overlap Planck.”
  - `wiki/lensing/entities/tdcosmo.md`: “Combining with external velocity-dispersion data from SLACS partially closed the [[mass-sheet-degeneracy]] and tightened the posterior.”
- **The source entries** say nothing on this.
- **The reviewer infers** A wider error that overlaps Planck and a central value that moves to Planck mean different things for the Hubble tension. The pages do not say which data give which.
- **Unknown**
  - Which data set each of ~8% and "towards Planck" belongs to.
- **Looked for what would overturn it**
  - Any entry that records an H0 value or error from this paper: the Birrer 2020 entry holds only the title and warns against quoting numbers from it.
  - Whether the pages tell one story: they give three, namely a value moving towards Planck, an error growing until it overlaps Planck, and extra SLACS data tightening the result.
- **Rests on** what Memory's own records lack.
- **Recommendation: read-paper** in `wiki/lensing/concepts/mass-sheet-degeneracy.md` (Birrer2020). Until the paper is read, mark the ~8% and the move towards Planck as unverified. Then give the value and error separately for the time-delay lenses alone and for those lenses with SLACS added.
  - Second reader: narrow. The need to read the paper is real. But the finding says the pages do not say which data give which, and it leaves out the TDCOSMO sentence before the one it quotes. That sentence ties ~8% to the free λ_int, and the next says that adding SLACS tightened the result. So the pages already agree on the error. The central value is what is unclear.
  - Their wording, which replaces the first: Read Birrer 2020 and record the H0 value and error for the time-delay lenses alone and with SLACS added. Until then, mark ~8% and "towards Planck" as unverified on the mass-sheet, time-delay and TDCOSMO pages. The TDCOSMO page already ties ~8% to the free λ_int, before SLACS is added. What no page says is which case moves the central value towards Planck. An error does not "converge towards Planck", so reword that sentence.
  - Question: Does the ~8% error belong to the time-delay lenses alone, with the shift towards Planck appearing only once the SLACS lenses are added? That is my unconfirmed recollection.
  - Next: A human decides whether to read it. A new paper joins reading-queue.md only when they add it.

### 3. Define the internal kind as the same transformation applied to the lens's own profile

- **Waiting for your ruling.** `f4`, poorly-explained (needed elsewhere and not explained). Consequence high, confidence high.
- **Memory says**
  - `wiki/lensing/concepts/mass-sheet-degeneracy.md`: “The internal MSD (a rescaling of the lens's own density slope) is separately distinct from the line-of-sight MSD (an actual sheet of mass along the LOS).”
  - `wiki/lensing/concepts/mass-sheet-degeneracy.md`: “**Independent line-of-sight measurements**”
  - `wiki/lensing/concepts/external-convergence-shear.md`: “κ_ext is estimated by counting galaxies along the LOS to the lens”
- **The source entries** say nothing on this.
- **The reviewer infers** Galaxy counts measure mass outside the lens, so they cannot limit an internal transformation. The list reads as though any one item were enough.
- **Worked through:** Start from a power law κ = Aθ^−(γ−1). After the transformation κ' = λAθ^−(γ−1) + (1 − λ). Its logarithmic slope is −(γ − 1)·λκ/(λκ + 1 − λ), which varies with radius. So the result is not a power law with a rescaled slope: the normalisation changes too, and a constant term appears.
  - The second reader, separately: Slope as in c5: −(γ − 1)λκ/(λκ + 1 − λ), which varies with radius. For both kinds together, start from a model κ_m fitted without a sheet. The lens is (1 − κ_ext)[λ_int κ_m + 1 − λ_int], and adding κ_ext gives λκ_m + (1 − λ) with λ = λ_int(1 − κ_ext). The source scales by this product. So does the part of the lens mass that follows κ_m, and hence σ², if the internal sheet is spread out enough to add little mass in the centre.
- **Unknown**
  - How large an internal transformation real galaxies allow: the entry filed on this, Xu 2016, is unverified.
- **Looked for what would overturn it**
  - A statement of which measurement limits which kind: the topic page lists three ways to break the degeneracy without saying.
  - A better definition of the internal kind on the other pages given: the TDCOSMO passage mentions a free λ_int but does not define it.
- **Rests on** worked through from what Memory itself states.
- **Recommendation: clarify** in `wiki/lensing/concepts/mass-sheet-degeneracy.md`. Define the internal kind as the same transformation applied to the lens's own profile, which changes its normalisation and gives a slope that varies with radius. For each item in the list, say whether it limits the internal part, the line-of-sight part or their product, and say that galaxy counts and weak lensing reach only the line-of-sight part.
  - Second reader: narrow. The definition does need fixing, and galaxy counts do not reach an internal transformation. But the proposal says the same of weak lensing with nothing to show it. Weak lensing around the lens also responds to the lens's own mass at large radius. The claim that the new slope varies with radius separates the two cases only for a power law.
  - Their wording, which replaces the first: Define the internal kind as the same transformation applied to the lens's own profile. It changes the normalisation, and changes the slope by an amount that depends on radius. For each item in the list, say what it limits: galaxy counts reach only the line-of-sight part, while source size and, nearly, stellar kinematics respond to the product of the two. Do not say that weak lensing reaches only the line-of-sight part unless a source is found.
  - Next: A human accepts the wording. The page is then edited in a PyAutoMemory pull request, with a line in the sub-wiki's log.md.

### 4. Do not offer "power-law with multipoles" as enough flexibility for H0: multipoles add angular freedom only …

- **Waiting for your ruling.** `f5`, overgeneralised (stated more widely than was shown). Consequence high, confidence high.
- **Memory says**
  - `wiki/lensing/concepts/time-delay-cosmography.md`: “must use a flexible mass model (composite or power-law with [[multipoles]])”
  - `wiki/lensing/concepts/time-delay-cosmography.md`: “relaxed power-law assumption in 2020”
- **The source entries say**
  - narrows, `Li2026WFI2033`: “finds that the H0–halo-scale-radius degeneracy prevents a robust standalone H0 constraint.”
- **The reviewer infers** Someone following this advice could keep the radial assumption that the page itself warns about, and report an H0 error that is too small. A composite model does add radial freedom, but choosing one does not by itself secure H0.
- **Worked through:** A multipole term varies as cos(mφ) or sin(mφ) with m ≥ 1, so its average around a circle is zero. The mass-sheet term (1 − λ) is constant around every circle, so it lies wholly in the m = 0 part. Adding multipoles to a power law therefore leaves the circular average a power law and adds none of the freedom that the transformation needs.
  - The second reader, separately: The average of cos(mφ) over a circle is 0 for m ≥ 1. The average of an elliptical power law over circles is still a power law of the same slope, because its shape is the same at every radius. The transformation adds a constant to that average, which no multipole can supply. I agree with the author.
- **Unknown**
  - How much radial freedom is enough for a given lens.
- **Looked for what would overturn it**
  - Any passage showing that multipoles loosen the radial profile: none does.
  - Whether "flexible" was meant only for angular structure: the same page names the power-law assumption as the possible source of the H0 tension, so radial freedom is what matters there.
- **Rests on** worked through from what Memory itself states.
- **Recommendation: correct** in `wiki/lensing/concepts/time-delay-cosmography.md`. Drop "power-law with multipoles" as an example of enough flexibility. Say that the model needs radial freedom, such as an internal mass-sheet parameter or a composite profile, limited by kinematics, and that multipoles deal with angular structure, which is a separate matter.
  - Second reader: narrow. The page's advice is wrong for the mass sheet, and the high consequence is fair. Two parts of the proposal go too far. Multipoles are not a wholly separate matter: the pack links the slope to the radial-angular degeneracy, so missing angular structure can still affect the slope. How much radial freedom an H0 analysis needs is also a matter of expert judgement, and the pack does not settle it.
  - Their wording, which replaces the first: Do not offer "power-law with multipoles" as enough flexibility for H0: multipoles add angular freedom only and leave the mass-sheet freedom untouched. Say that an H0 analysis should test radial freedom, for example with an internal mass-sheet parameter or a composite profile, and use kinematics to limit it. Keep multipoles as a separate requirement, because angular structure can also affect the inferred slope.
  - Next: A human accepts the wording. The page is then edited in a PyAutoMemory pull request, with a line in the sub-wiki's log.md.

### 5. On the Einstein radius page, say that the transformation leaves θ_E and the total projected mass inside it …

- **Waiting for your ruling.** `f3`, incorrect (wrong as written). Consequence medium, confidence high.
- **Memory says**
  - `wiki/lensing/concepts/einstein-radius.md`: “The recovered θ_E is subject to the [[mass-sheet-degeneracy]] — a uniform sheet rescales it.”
  - `wiki/lensing/concepts/einstein-radius.md`: “It is also the radius inside which the mean convergence equals one”
  - `wiki/lensing/concepts/mass-sheet-degeneracy.md`: “For science cases that quote **absolute** masses or H0, MSD must be broken by external data or strong priors.”
- **The source entries** say nothing on this.
- **The reviewer infers** The Einstein radius page contradicts its own definition and the topic page, which says image positions do not change. The topic page goes too far the other way, because it does not exempt the total mass inside θ_E from the absolute masses at risk.
- **Worked through:** θ_E is the radius inside which the mean total convergence is 1. Under κ' = λκ + (1 − λ), the mean inside θ_E becomes λ·1 + (1 − λ) = 1, so θ_E is unchanged for every λ. What changes is how that mass is shared: the rescaled lens has mean λ and the sheet has (1 − λ). If the sheet is line-of-sight mass κ_ext, the lens galaxy holds a fraction (1 − κ_ext) of the enclosed mass.
  - The second reader, separately: Take the circle where the mean of κ is 1. The mean is linear, so the mean of κ' is λ·1 + (1 − λ) = 1 on the same circle, for any λ. The enclosed projected mass is πθ_E² times the critical density, so it is unchanged too at fixed distances. For a line-of-sight sheet the galaxy's share is λ = 1 − κ_ext. For an internal transformation all the mass is still the lens's, and only its radial distribution changes.
- **Looked for what would overturn it**
  - A reading that saves the sentence: adding a real sheet to a fixed lens does enlarge θ_E, but that is a change in the lens, not the degeneracy, and it moves the images.
  - A statement on the Einstein radius page that the lens galaxy's share of the mass is meant: there is none.
- **Rests on** worked through from what Memory itself states.
- **Recommendation: correct** in `wiki/lensing/concepts/einstein-radius.md`. Say that the transformation leaves θ_E and the total projected mass inside it unchanged, and that what is uncertain is how that mass divides between the lens galaxy and a sheet. On the mass-sheet page, make the same exception where it speaks of absolute masses.
  - Second reader: narrow. The correction to θ_E is right. The proposed wording then describes only a line-of-sight sheet. For an internal transformation there is no separate sheet, and all the mass belongs to the lens.
  - Their wording, which replaces the first: On the Einstein radius page, say that the transformation leaves θ_E and the total projected mass inside it unchanged, at fixed distances. What stays uncertain is the lens galaxy's share of that mass, if the sheet is along the line of sight, or how the lens's own mass is spread in radius, if the transformation is internal. On the mass-sheet page, make the same exception where it speaks of absolute masses.
  - Next: A human accepts the wording. The page is then edited in a PyAutoMemory pull request, with a line in the sub-wiki's log.md.

### 6. Say that kinematics limits the degeneracy, to a precision set by the velocity errors and by what is assumed …

- **Waiting for your ruling.** `f6`, overgeneralised (stated more widely than was shown). Consequence medium, confidence high.
- **Memory says**
  - `wiki/lensing/concepts/mass-sheet-degeneracy.md`: “Multiple authors argue that combining [[kinematics-and-lensing|spatially-resolved kinematics]] with imaging closes the MSD”
  - `wiki/lensing/concepts/mass-sheet-degeneracy.md`: “the velocity dispersion of the deflector depends on the absolute mass, not its scaled image-plane effect.”
  - `wiki/lensing/concepts/kinematics-and-lensing.md`: “giving the absolute radial mass profile.”
- **The source entries say**
  - supports, `Ballard2026`: “the kinematic constraint is essential to move the preferred cosmology out of tension with other dark-energy probes (lifting the multi-plane mass-sheet degeneracy).”
  - narrows, `Knabel2026`: “average uncertainty drops from 3.7% to 2.4%”
- **The reviewer infers** Kinematics limits the degeneracy as far as the data and the assumed orbits allow. "Closes" and "the absolute radial mass profile" are stronger than anything recorded. "Multiple authors" are not named.
- **Worked through:** If the lens's own mass is rescaled by λ and the orbits are held fixed, then σ² ∝ λ, so a fractional error in λ is about twice that in σ. This shows why σ carries information on λ. It also shows that the constraint has a finite width, and that any error in the assumed orbits enters λ directly.
  - The second reader, separately: σ² ∝ λ at fixed orbits, so δλ/λ = 2 δσ/σ. The width is never zero, and a change in assumed anisotropy that moves the predicted σ² by x% moves λ by x%. Resolved data can limit the orbits as well, so the size of that error is not fixed by this argument. I agree with the author.
- **Unknown**
  - How much of the λ error is left after resolved kinematics, with the orbits free.
- **Looked for what would overturn it**
  - An entry showing resolved kinematics closing the degeneracy for a time-delay lens: Knabel 2026 supplies better velocity data for three lenses but no H0.
  - A caveat about orbits: the kinematics page mentions choosing an anisotropy form but draws no limit from it.
  - How other pages put it: the TDCOSMO page says "partially closed", and the H0LiCOW page adds "under the power-law assumption".
- **Rests on** worked through from what Memory itself states.
- **Recommendation: narrow** in `wiki/lensing/concepts/mass-sheet-degeneracy.md`. Say that kinematics limits the degeneracy, to a precision set by the velocity errors and by what is assumed about stellar orbits and the lens's shape in depth. Cite Ballard 2026 for a double-source-plane case and Knabel 2026 for the data on three time-delay lenses, and name the authors or drop "multiple authors argue". Make the same change on the kinematics page.
  - Second reader: narrow. "Limits" is better than "closes". But the finding says the authors are not named, and its quote stops just before the page's links to H0LiCOW and TDCOSMO. The page also reports this as what authors argue, not as settled. The finding should admit that the Knabel 2026 entry itself describes the data as "used to break the MSD".
  - Their wording, which replaces the first: Say that kinematics limits the degeneracy, to a precision set by the velocity errors and by what is assumed about stellar orbits and the lens's shape in depth. Keep the links to H0LiCOW and TDCOSMO, but cite a paper for the claim. Cite Ballard 2026 for a double-source-plane lens, and Knabel 2026 only for the velocity data on three time-delay lenses, since it reports no H0. On the kinematics page, change "breaks" and "the absolute radial mass profile" to match.
  - Next: A human accepts the wording. The page is then edited in a PyAutoMemory pull request, with a line in the sub-wiki's log.md.

### 7. Limit the sentence to one source plane with no prior on the mass profile

- **Waiting for your ruling.** `f7`, missing-connection (two ideas that bear on each other are not joined). Consequence medium, confidence high.
- **Memory says**
  - `wiki/lensing/concepts/mass-sheet-degeneracy.md`: “Imaging data cannot break the degeneracy on its own because they measure only relative deflections and magnifications.”
  - `wiki/lensing/concepts/mass-sheet-degeneracy.md`: “What can break it:”
- **The source entries say**
  - narrows, `Johnson2026DoublePlane`: “Double-plane lenses are still subject to the mass-sheet degeneracy, but with a prior on the relative expansion history (the cosmological scaling factor) the imaging alone constrains it, with no time delays, velocity dispersions or H0 prior needed.”
  - narrows, `Li2026WFI2033`: “within each, time delays restrict mass-sheet freedom and allow the stellar and dark components to be separated.”
  - narrows, `Bowden2026`: “In double-source-plane lenses, compound lensing by the first source introduces extra mass-sheet transformations that bias the recovered distance ratio β.”
- **The reviewer infers** Two routes are missing: a second source plane, and time delays with cosmology held fixed. Both take cosmology as an input, so using either to measure cosmology risks arguing in a circle. The first source's own mass also adds a further mass sheet.
- **Unknown**
  - How strongly each route constrains the sheet in practice.
- **Looked for what would overturn it**
  - Whether the new entries overturn the sentence: they do not. The degeneracy remains with two source planes, and both routes need outside knowledge of cosmology.
  - Any mention of second source planes or of time delays as a constraint on the topic page: there is none.
- **Rests on** what a source entry says its paper found.
- **Recommendation: connect** in `wiki/lensing/concepts/mass-sheet-degeneracy.md`. Limit the sentence to one source plane. Add both routes to the list, with the cosmological prior each needs (Johnson 2026, Li 2026 on WFI2033), and warn that the first source's mass can bias double-plane results (Bowden 2026, from simulations).
  - Second reader: narrow. The two missing routes are real and worth adding. But the warning about arguing in a circle is too broad. Johnson 2026 needs a prior on the relative expansion history and no H0 prior, and says a second source can improve H0 by up to ~50%. Using it for H0 is not circular. The finding also omits that the images fix only one combination of the two planes' sheets.
  - Their wording, which replaces the first: Limit the sentence to one source plane with no prior on the mass profile. Add two routes. A second source plane, given a prior on the relative expansion history but not on H0, constrains one combination of the two planes' mass sheets, and is forecast to improve H0 from a time-delay lens by up to ~50% (Johnson 2026). Time delays, given an external cosmology, restrict the sheet (Li 2026 on WFI2033), so that result cannot also be used to measure the same cosmology. Warn that the first source's mass can bias double-plane distance ratios (Bowden 2026, from simulations).
  - Next: A human accepts the wording. The page is then edited in a PyAutoMemory pull request, with a line in the sub-wiki's log.md.

### 8. Keep image positions, flux ratios and subhalo detections in the list of relative quantities, and take …

- **Waiting for your ruling.** `f8`, overgeneralised (stated more widely than was shown). Consequence low, confidence medium.
- **Memory says**
  - `wiki/lensing/concepts/mass-sheet-degeneracy.md`: “For science cases that quote **relative** quantities (image positions, flux ratios, substructure inference), MSD is mostly benign”
- **The source entries** say nothing on this.
- **The reviewer infers** Substructure inference mixes relative quantities with an absolute one. Detections and flux ratios are safe, but the masses share the scaling of the main lens.
- **Worked through:** Split κ = κ_macro + κ_sub. The transformation gives κ' = λκ_macro + (1 − λ) + λκ_sub. The images are unchanged, but the subhalo's convergence, and so its mass at fixed critical density, is multiplied by λ. Detecting a subhalo and fitting flux ratios are unaffected; its mass is not.
  - The second reader, separately: κ' = λκ_macro + (1 − λ) + λκ_sub, so the subhalo's projected mass inside a fixed angle scales by λ at fixed critical density. Flux ratios are unchanged, since every magnification scales by 1/λ². A virial mass need not scale by exactly λ: raising an NFW amplitude at fixed scale radius also changes its concentration and virial radius.
- **Unknown**
  - Whether the effect is ever larger than the other errors on subhalo masses.
- **Looked for what would overturn it**
  - An entry that tests the effect on substructure: Adam 2026 is filed here, but its entry says the paper does not settle the question.
  - Whether "mostly benign" already covers it: its one exception is the radial slope, not subhalo mass.
- **Rests on** worked through from what Memory itself states.
- **Recommendation: narrow** in `wiki/lensing/concepts/mass-sheet-degeneracy.md`. Move substructure out of the list of relative quantities. Say that flux ratios and detections are unaffected, but that a subhalo mass is multiplied by λ along with the rest of the lens.
  - Second reader: narrow. The point is right and its low rank is fair. The working covers projected mass inside a fixed angle, but the proposal says it of any subhalo mass. A quoted virial mass need not scale by exactly λ.
  - Their wording, which replaces the first: Keep image positions, flux ratios and subhalo detections in the list of relative quantities, and take subhalo masses out. Say that a subhalo's convergence, and so its projected mass at fixed distances, is multiplied by λ along with the rest of the lens, and that nothing recorded here shows whether this matters next to other errors.
  - Next: A human accepts the wording. The page is then edited in a PyAutoMemory pull request, with a line in the sub-wiki's log.md.


## What published papers say

Looked up by lookup pilot reader. Judged by lookup pilot second reader. 5 searches, 4 papers fetched:

- [Birrer et al. 2020, TDCOSMO IV: Hierarchical time-delay cosmography -- joint inference of the Hubble constant and galaxy density profiles (arXiv:2007.02941)](https://arxiv.org/abs/2007.02941v3), full text
- [Knabel et al. 2024, Spatially Resolved Kinematics of SLACS Lens Galaxies. I: Data and Kinematic Classification (arXiv:2409.10631)](https://arxiv.org/abs/2409.10631v2), full text
- [TDCOSMO Collaboration et al. 2025, TDCOSMO 2025: Cosmological constraints from strong lensing time delays (arXiv:2506.03023)](https://arxiv.org/abs/2506.03023v4), full text
- [TDCOSMO Collaboration et al. 2026, TDCOSMO 2026: A 3% measurement of the Hubble constant from strong lensing and stellar kinematics (arXiv:2610.14781)](https://arxiv.org/abs/2610.14781v2), full text

### `f2`: answered

- **Waiting for your ruling.** This replaces the recommendation above.
- **The papers say**
  - narrows, [Birrer et al. 2020, TDCOSMO IV: Hierarchical time-delay cosmography -- joint inference of the Hubble constant and galaxy density profiles (arXiv:2007.02941)](https://arxiv.org/abs/2007.02941v3), full text: “We apply the method to the TDCOSMO sample of 7 lenses (6 from H0LiCOW) and measure $H_0=74.5^{+5.6}_{-6.1}$ km s$^{-1}{\rm Mpc}^{-1}$.”
  - narrows, [Birrer et al. 2020, TDCOSMO IV: Hierarchical time-delay cosmography -- joint inference of the Hubble constant and galaxy density profiles (arXiv:2007.02941)](https://arxiv.org/abs/2007.02941v3), full text: “From the joint analysis of the TDCOSMO+SLACS sample, we measure $H_0=67.4^{+4.1}_{-3.2}$ km s$^{-1}{\rm Mpc}^{-1}$, assuming that the TDCOSMO and SLACS galaxies are drawn from the same parent population.”
  - narrows, [Birrer et al. 2020, TDCOSMO IV: Hierarchical time-delay cosmography -- joint inference of the Hubble constant and galaxy density profiles (arXiv:2007.02941)](https://arxiv.org/abs/2007.02941v3), full text: “Adding the SLACS dataset shrinks the uncertainty to 5% and shifts the mean inferred H0 to a value about 6 km s−1 Mpc−1 lower than the TDCOSMO-only analysis.”
  - opposes, [Knabel et al. 2024, Spatially Resolved Kinematics of SLACS Lens Galaxies. I: Data and Kinematic Classification (arXiv:2409.10631)](https://arxiv.org/abs/2409.10631v2), full text: “We therefore conclude that the inference in TDCOSMO-IV based on the SLACS SDSS velocity dispersions underestimated the overall uncertainty because while it boosted the individual errors it did not include the covariance.”
  - opposes, [TDCOSMO Collaboration et al. 2025, TDCOSMO 2025: Cosmological constraints from strong lensing time delays (arXiv:2506.03023)](https://arxiv.org/abs/2506.03023v4), full text: “Therefore, the TDCOSMO+SLACS measurement in TDCOSMO-4 should be discarded and replaced with one based on better data.”
  - narrows, [TDCOSMO Collaboration et al. 2025, TDCOSMO 2025: Cosmological constraints from strong lensing time delays (arXiv:2506.03023)](https://arxiv.org/abs/2506.03023v4), full text: “Our primary result is based on the TDCOSMO-2025 sample, in combination with $Ω_{\rm m}$ constraints from the Pantheon+ Type Ia supernovae (SN) dataset. In the flat $Λ$ cold dark matter (CDM), we find $H_0=71.6^{+3.9}_{-3.3}$ km s$^{-1}$ Mpc$^{-1}$.”
  - supports, [TDCOSMO Collaboration et al. 2026, TDCOSMO 2026: A 3% measurement of the Hubble constant from strong lensing and stellar kinematics (arXiv:2610.14781)](https://arxiv.org/abs/2610.14781v2), full text: “the uncertainty increased from 2% to 8% as a result,”
  - opposes, [TDCOSMO Collaboration et al. 2026, TDCOSMO 2026: A 3% measurement of the Hubble constant from strong lensing and stellar kinematics (arXiv:2610.14781)](https://arxiv.org/abs/2610.14781v2), full text: “Our baseline H0 lies 1.6σ above the Planck value. Combining the time-delay lenses with the SLACS and SL2S samples raises this to 1.9σ with DES-Dovekie and 2.2σ”
- **The reader infers** The ~8% error belongs to the seven time-delay lenses alone, whose central value (74.5) did not move from the earlier power-law result. The move to 67.4, the same central value as Planck, appears only when the 33 SLACS lenses with SDSS spectroscopy are added, and the error is then ~5%, not ~8%. Adding only the nine SLACS lenses with resolved kinematics gave 73.3 +/- 5.8. So the mass-sheet page joins the error of one data set to the central value of another. By simple arithmetic, the 1-sigma range of the time-delay-only result reaches down to 68.4, just above Planck's 67.4 +/- 0.5, so 'overlap Planck' is loose wording for a difference of a little over 1 sigma. Later papers from largely the same collaboration withdraw the 2020 TDCOSMO+SLACS value, because the SDSS velocity dispersions had underestimated errors and neglected covariance. With better kinematics, neither the 2025 nor the 2026 analysis repeats the shift to 67.4.
- **Unknown**
  - How much of the 2020 downward shift came from the SDSS velocity dispersions, from the anisotropy prior, from real differences between the two lens samples, or from chance. The 2020 paper offers several explanations. arXiv:2409.10631 finds no measurable mean bias in the SDSS dispersions of the lenses it re-observed, but does say the 2020 H0 has underestimated uncertainties and a potential bias.
- **Looked for**
  - Fetched arXiv:2007.02941 (full text), the paper our pages rely on: it gives H0 separately for the time-delay lenses alone and for three combinations with SLACS data.
  - Two command searches for later TDCOSMO H0 papers: found arXiv:2506.03023 and arXiv:2610.14781, and fetched both (full text). Both describe the 2020 result and revise its SLACS part.
  - Two command searches, on SLACS velocity-dispersion systematics and on selection differences between lens samples: they printed nothing.
  - One command search for the SLACS resolved-kinematics paper: found arXiv:2409.10631 and fetched it (full text, v2). It tests the SDSS velocity dispersions used in 2020.
  - Two web searches, on criticism of the 2020 SLACS step and on the SLACS kinematics paper. They led to no other paper that was read.
- **Recommendation: correct** in `wiki/lensing/concepts/mass-sheet-degeneracy.md`. Replace the sentence ending 'yielding a larger H0 uncertainty (~8%) that converges towards Planck' with: 'Birrer et al. 2020 (TDCOSMO IV, arXiv:2007.02941) relaxed the power-law assumption and allowed an internal MSD constrained only by stellar kinematics. The seven time-delay lenses alone gave H0 = 74.5 +5.6/-6.1 km/s/Mpc (~8%): a wider error with the central value unchanged. Adding 33 SLACS lenses, assumed to come from the same parent population, gave 67.4 +4.1/-3.2 (~5%), at the Planck central value. The collaboration has since said that this TDCOSMO+SLACS value should be discarded (arXiv:2506.03023), because the SDSS velocity dispersions behind it had underestimated errors and neglected covariance (arXiv:2409.10631). With new kinematics the time-delay lenses give 71.6 +3.9/-3.3 (2025, 8 lenses, with Pantheon+) and 71.1 +2.4/-2.3 (2026, 11 lenses, with DES-Dovekie, arXiv:2610.14781); adding SLACS and SL2S in 2026 gives 71.3 +2.2/-2.1.' On wiki/lensing/concepts/time-delay-cosmography.md, replace 'broadened the uncertainty to overlap Planck' with 'broadened the uncertainty to ~8% (74.5 +5.6/-6.1, time-delay lenses alone), a little over 1 sigma above Planck'. On wiki/lensing/entities/tdcosmo.md, keep the sentence on SLACS but add the value (67.4 +4.1/-3.2, ~5%), the shared-population assumption, and that the collaboration no longer uses this result.
  - Second reader: narrow. The main answer is right. All eight quotations are in the paper texts, and the values, lens counts and external data are copied correctly. In arXiv:2007.02941 the time-delay lenses alone give 74.5 +5.6/-6.1, and only the runs that add the SLACS lenses with SDSS spectra give 67.4. These are that paper's own results. arXiv:2506.03023 does say the TDCOSMO+SLACS value should be discarded. The proposed page text needs narrowing for five reasons. (1) It leaves out that the shift is not significant. The 2020 abstract says the analyses are 'in mutual statistical agreement', and arXiv:2610.14781, in the sentence after the one quoted, calls it a 'non-statistically significant shift'. Our finding is about what a shift means as against a wider error, so the page needs this. (2) It gives the later result with SLACS and SL2S only for 2026 (71.3). In 2025 the same step moved H0 up, from 71.6 to 74.3 +3.1/-3.7, which both later papers report and the answer omits. (3) 'A little over 1 sigma above Planck' is the reader's own arithmetic. The numbers do give about 1.2 sigma, but the proposal puts it on the page without saying whose it is. arXiv:2506.03023 (section 8.2.4) says TDCOSMO-1 and TDCOSMO-4 'showed significant tension' with Planck, with no figure, and the answer does not mention that this reads differently. (4) The papers differ on the size of the error: arXiv:2007.02941 and arXiv:2506.03023 say 9%, arXiv:2409.10631 and arXiv:2610.14781 say 8% (7.9%). The answer gives only ~8%. (5) The answer's inference ties ~5% to adding the SDSS lenses. With SDSS spectra alone the result is 67.4 +4.3/-4.7, about 7%. The ~5% also needs the resolved kinematics of nine of those lenses. One smaller point: the 'unknown' is a little too wide, because the 2020 discussion does trace the shift to lower anisotropy (about 2 km/s/Mpc) and to a lambda_int about 8% lower for SLACS, while leaving the cause open.
  - Their wording, which replaces the first: On wiki/lensing/concepts/mass-sheet-degeneracy.md, replace the sentence ending 'converges towards Planck' with: 'Birrer et al. 2020 (TDCOSMO IV, arXiv:2007.02941) relaxed the power-law assumption and allowed an internal MSD constrained only by stellar kinematics. The seven time-delay lenses alone gave H0 = 74.5 +5.6/-6.1 km/s/Mpc: a wider error (8-9%, against ~2% for the power law) with the central value essentially unchanged. Adding 33 SLACS lenses, nine of them with resolved kinematics, and assuming they come from the same parent population, gave 67.4 +4.1/-3.2 (~5%). That matches the Planck central value, but the shift from 74.5 is not statistically significant. The collaboration has since said that this TDCOSMO+SLACS value should be discarded (arXiv:2506.03023), because the SDSS velocity dispersions behind it had underestimated errors and neglected covariance (arXiv:2409.10631). With new kinematics the time-delay lenses give 71.6 +3.9/-3.3 (2025, 8 lenses, with Pantheon+) and 71.1 +2.4/-2.3 (2026, 11 lenses, with DES-Dovekie, arXiv:2610.14781). Adding new SLACS and SL2S data gives 74.3 +3.1/-3.7 in 2025 and 71.3 +2.2/-2.1 in 2026, so the move to 67.4 is not repeated.' On wiki/lensing/concepts/time-delay-cosmography.md, replace 'broadened the uncertainty to overlap Planck' with 'broadened the uncertainty to 8-9% without moving the central value (74.5 +5.6/-6.1, time-delay lenses alone)'. If a distance from Planck is wanted, write 'about 1.2 sigma above Planck's 67.4 +/- 0.5, by our own arithmetic'. On wiki/lensing/entities/tdcosmo.md, keep the sentence on SLACS and add the value (67.4 +4.1/-3.2, ~5%), the shared-population assumption, that the shift is not statistically significant, and that the collaboration says the result should no longer be used.
  - Next: A human accepts the wording. The page is then edited in a PyAutoMemory pull request, with a line in the sub-wiki's log.md.
  - Not in PyAutoMemory yet. Filing it is your choice: Knabel et al. 2024, Spatially Resolved Kinematics of SLACS Lens Galaxies. I: Data and Kinematic Classification (arXiv:2409.10631); TDCOSMO Collaboration et al. 2025, TDCOSMO 2025: Cosmological constraints from strong lensing time delays (arXiv:2506.03023); TDCOSMO Collaboration et al. 2026, TDCOSMO 2026: A 3% measurement of the Hubble constant from strong lensing and stellar kinematics (arXiv:2610.14781).

- **Found by the searches and not read**
  - arXiv:2604.12155
  - arXiv:2604.14145
  - arXiv:2606.03634
- **Not checked**
  - The four fetches are used, so no paper independent of the TDCOSMO collaboration was read. The three later papers share authors with the 2020 paper.
  - A web search result pointed to work on selection differences between SLACS and time-delay lenses (arXiv:2410.16171). It was not read, so nothing here rests on it.
  - Our three wiki pages were seen only as the sentences quoted in asked.json, so I did not check how the new wording fits around them.
  - The saved command searches also found arXiv:2604.14145, arXiv:2606.03634 and arXiv:2604.12155. The answer neither names them nor says they were left unread. I did not read them either, so I cannot say whether they change anything.
  - The two web searches the answer mentions are not in the saved search record, so I could not check them.
  - I read the passages around each quotation and the related results and discussion sections, not all four papers from start to finish. No paper independent of the TDCOSMO authors was available.

## What Memory claims, and how far its evidence goes

“Not shown” is about our records. It does not mean the claim is false.

| Claim | Written as | Evidence here | Second reader | Raised |
| --- | --- | --- | --- | --- |
| “rescales the source size by (1 − λ) leaves all image positions and image shapes invariant but rescales **time delays** by (1 − λ).” | fact | opposed | keep | yes |
| “it is the dominant systematic in [[time-delay-cosmography\|H0 from strong lensing]].” | fact | not shown | narrow: No entry in the pack ranks the systematics on H0, so "dominant" is not shown here. That does not make it doubtful. Williams 2026 concerns clusters and does not bear on it. | no |
| “Imaging data cannot break the degeneracy on its own because they measure only relative deflections and magnifications.” | fact | partly | keep | yes |
| “the velocity dispersion of the deflector depends on the absolute mass, not its scaled image-plane effect.” | fact | partly | keep | yes |
| “The internal MSD (a rescaling of the lens's own density slope) is separately distinct from the line-of-sight MSD (an actual sheet of mass along the LOS).” | fact | not shown | keep | yes |
| “any radial reparameterisation of the source plane that leaves multiple images consistent acts as an approximate degeneracy.” | fact | not shown | keep | no |
| “relaxed the power-law assumption and allowed an internal MSD, yielding a larger H0 uncertainty (~8%) that converges towards Planck.” | fact | not shown | keep | yes |
| “The recovered θ_E is subject to the [[mass-sheet-degeneracy]] — a uniform sheet rescales it.” | fact | opposed | keep | yes |
| “must use a flexible mass model (composite or power-law with [[multipoles]])” | fact | not shown | narrow: A power law with multipoles is flexible in angle only. A composite model has radial freedom, but for WFI2033, analysed without stellar kinematics, it left H0 degenerate with the halo scale radius. | yes |
| “For science cases that quote **relative** quantities (image positions, flux ratios, substructure inference), MSD is mostly benign” | qualified | not shown | keep | yes |

## What this review could not see

- **2 title only** (records the paper's title and scope, not what it found): Birrer 2020 — TDCOSMO IV (H0); Birrer 2019 — shear from weak + strong lensing.
- **3 unverified** (not checked against the paper: Memory says not to use it as evidence): Wertz 2018 — pySPT; Tagore 2017 — error on H0; Xu 2016 — inner structure MST in ETGs.
- **Not checked**
  - No paper was opened, so no statement about what a paper found was checked against the paper.
  - The Source Position Transformation page was seen only through the passages in the pack. The formal claims about that transformation rest on Wertz 2018, whose entry is unverified.
  - The TDCOSMO and H0LiCOW pages were seen only through the passages in the pack, so a fuller account of the 2020 result may be there.
  - That the mass sheet is the dominant systematic for H0 could not be tested: no entry ranks the systematics.
  - The page's statements about what PyAutoLens supports were not reviewed.
  - No paper was opened, so neither of us checked what any paper found, including the author's recollection about Birrer 2020.
  - Whether Memory holds an entry for Schneider & Sluse, which the page cites, outside the entries in the pack.
  - Whether PyAutoLens accepts velocity-dispersion or κ_ext priors in the way the page says.
  - Whether the mass sheet is the largest systematic on H0, and how large an internal transformation real galaxies allow.
  - The TDCOSMO, H0LiCOW, Hubble tension and Source Position Transformation pages were seen only as passages in the pack.
- **The second reader says this review missed**
  - The bullet on source size repeats the wrong factor, "the (1-λ) source-plane rescaling", so correcting only the summary and the formula would leave the page contradicting itself.
  - The page never says that absolute magnifications scale by 1/λ², which is why a source of known luminosity breaks the degeneracy, and it does not link to the lensed supernovae page, which already lists this use of Type Ia supernovae.
  - The page does not warn that assuming a power law removes the degeneracy by assumption, so a fit to images alone can give a tight slope or H0 whose small error comes from the model and not the data.
  - The Source Position Transformation page says these transformations bias time delays "in the same direction as the MSD", but the mass sheet has no fixed direction, because λ can be above or below 1.
  - Claim c6 leads to no finding, though the page could say when the wider transformation is exact: always for a constant rescaling, for any radial one if the lens is axisymmetric, and in general not otherwise, because the deflection it needs is not the gradient of a potential.

## Gaps found by counting

A script found these. Nobody has judged them.

- weak citation: the page names Wertz 2018, and Memory has only an entry that is unverified
- weak citation: the page names Birrer 2020, and Memory has only an entry that is title only
- evidence not on the page: Adam 2026 — Fisher information geometry of subhalo populations is filed under this topic and the page does not name it
- evidence not on the page: Ballard 2026 — kinematics-informed dark energy from SDSS J0946+1006 is filed under this topic and the page does not name it
- evidence not on the page: Bowden 2026 — compound-lens mass-sheet biases in double-source-plane cosmology is filed under this topic and the page does not name it
- evidence not on the page: Johnson 2026 — double-plane lenses constrain the mass sheet is filed under this topic and the page does not name it
- evidence not on the page: Knabel 2026 — TDCOSMO XXIX: JWST resolved kinematics of three time-delay lenses is filed under this topic and the page does not name it
- evidence not on the page: Li 2026 — Jackpot stellar–dark-matter decomposition is filed under this topic and the page does not name it
- evidence not on the page: Li 2026 — WFI2033 composite time-delay modelling is filed under this topic and the page does not name it
- evidence not on the page: Williams 2026 — shape degeneracies in cluster mass models is filed under this topic and the page does not name it
- evidence not on the page: Sahu 2025 — AGEL150745+052256 double-source-plane cosmography is filed under this topic and the page does not name it
