## witt-wynne-b-norm-sky-pa
- issued: 2026-12-02
- status: awaiting-review
- worktree: none (pushed to origin; local removed 2026-12-03)
- repos:
  - euclid_strong_lens_modeling_pipeline: feature/witt-wynne-b-norm-sky-pa (PR https://github.com/PyAutoLabs/euclid_strong_lens_modeling_pipeline/pull/147)
  - ECLIPSE_lens_catalogue: feature/witt-wynne-frame-note (PR https://github.com/PyAutoLabs/ECLIPSE_lens_catalogue/pull/14)
## pyautolens-ii-case-studies
- issued: 2026-11-12
- session: (a session)
- status: workspace-dev
- worktree: (a worktree)
- repos:
  - autolens_workspace_developer: feature/pyautolens-ii-case-studies
- prompt: active/pyautolens_ii_case_studies.md
- coordination: human approved PyAutoLens/paper_jax/paper.md-only edits alongside magnification-maps-wiring; no library code changes
- conflict-override: cluster-tutorial-timing shares autolens_workspace_developer (human approved 2026-12-10); it only adds cluster_tutorial_timing/, disjoint from this task's files
## numba-wtilde-validation-legs-stall
- issued: 2026-11-20
- session: (a session)
- status: awaiting-input
- prompt: active/numba_wtilde_validation_legs_stall_nautilus.md
## adapt-mesh-weighting
- issued: 2026-11-25
- session: (a session)
- status: research (phases 1-2 run in the science project Science/development/adapt_snr_cap; no claim/worktree until gate 2)
- prompt: active/make_the_source_adapt_image_hilbert_image.md
## nautilus-ring-latent-placement
- issued: 2026-11-25
- status: workspace-dev
- prompt: active/nautilus_ring_latent_placement.md
- worktree: (a worktree)
- repos:
  - autolens_inference: feature/nautilus-ring-latent-placement
- conflict-override: multi-galaxy-hard-n40 (human 2026-12-02, autolens_profiling#540): adds new multi_galaxy_hard files in autolens_inference only — CLOSED 2026-12-07 (autolens_inference#78 merged; complete/2026/12/multi-galaxy-hard-n40.md)
- conflict-override: source-label-switching (human 2026-12-09, autolens_inference#79): feature/nautilus-ring-latent-placement has no diff from main (last commit 2026-11-25), so the file sets cannot collide
- conflict-override: fixed-stage-problems-2a (human 2026-12-09, autolens_inference#81): adds new fixed-problem files under scripts/misc/searches/ and a figures field in export_inference_summary.py on feature/fixed-stage-problems-2a; file sets are disjoint
## intake-memory-workspace-root
- issued: 2026-11-25
- status: issued
- prompt: active/intake_apply_crashes_on_memory_citations_when.md
## vmap-jit-recompiles-per-nautilus-batch-length
- issued: 2026-11-26
- session: (a session)
- status: awaiting-input
- prompt: active/vmap_jit_recompiles_per_nautilus_batch_length.md
## maintenance-scope-review
- issued: 2026-11-29
- session: (a session)
- status: research — plan approved by the human 2026-11-29; slices M1–M8 filed as drafts; awaiting human close
- prompt: active/fable_review_maintenance_orchestrator_scope.md
## multi-galaxy-hard-pixelized
- issued: 2026-12-04
- status: workspace-dev
- prompt: active/multi_galaxy_hard_pixelized.md
- worktree: (a worktree)
- repos:
  - autolens_profiling: feature/multi-galaxy-hard-pixelized
  - autolens_inference: feature/multi-galaxy-hard-pixelized
- coordination: autolens_profiling shared with multi-galaxy-hard-n40 (its profiling PR #541 merged; human override 2026-12-04). autolens_inference is added at phase 2; UNBLOCKED 2026-12-07: multi-galaxy-hard-n40's inference PR autolens_inference#78 merged (854e6f28) and the task closed (complete/2026/12/multi-galaxy-hard-n40.md)
- workspace-pr: https://github.com/PyAutoLabs/autolens_profiling/pull/548 (MERGED 2026-12-07, 68e6546c)
- conflict-override: fixed-stage-problems-2a (human 2026-12-09, autolens_inference#81): adds new fixed-problem files under scripts/misc/searches/ and a figures field in export_inference_summary.py on feature/fixed-stage-problems-2a; file sets are disjoint
- coordination: certified-solver-profiling (autolens_profiling#545) also works in autolens_profiling from 2026-12-06 (its brief, approved by the human in chat 2026-12-06, anticipated the shared repo); file sets are disjoint (point_source_image / cluster image-plane cells, _profile_cli point-solver flag, migration-map token)
- conflict-override: source-label-switching (human 2026-12-09, autolens_inference#79): starts now on its own branch feature/source-label-switching from main; both branches rewrite build_model_realistic in _multi_galaxy_hard.py, so whichever merges second rebases by hand; never push it to the RAL pixelized worktree
## interferometer-dirty-map-noise
- issued: 2026-12-03
- status: filed
- prompt: active/interferometer_dirty_maps_noise_units.md
- repos:
  - PyAutoArray (no branch — filed, not started; primary; suggested feature/interferometer-dirty-map-noise)
  - PyAutoGalaxy (no branch — filed, not started)
  - PyAutoLens (no branch — filed, not started)
## ep-scaling-community-48
- issued: 2026-12-03
- status: filed (umbrella; each PR is its own /start_dev at pick-up)
- prompt: active/ep_scaling_community_48.md
- repos:
  - PyAutoFit (no branch — umbrella; each PR claims at its own /start_dev)
## adopt-setup-flag-when-revived
- issued: 2026-12-06
- session: (a session)
- status: awaiting-input
- prompt: active/adopt_setup_flag_when_revived.md
## results-library-p5c-dr1-census
- issued: 2026-12-06
- session: (a session)
- status: awaiting-job
- prompt: active/results_library_p5c_dr1_census.md
## rectangular-mesh-coverage
- issued: 2026-12-08
- session: (a session)
- status: research (offline, in the science project Science/development/adapt_snr_cap; no claim/worktree, no library or workspace edits)
- prompt: active/adaptive_rectangular_meshes_repeat_the_adapt_ima_s1_offline_rectangular_mesh_coverage.md
## rectangular-fit-arms
- issued: 2026-12-08
- session: (a session)
- status: parked (waiting on slice 1's arms question on PyAutoArray#725; no edits made)
- prompt: active/adaptive_rectangular_meshes_repeat_the_adapt_ima_s2_rectangular_fit_arms_prepared_not.md
## route-a-star-selection-wfc3-ir
- issued: 2026-12-08
- session: (a session)
- status: awaiting-input (parked before the first edit: point-source reference for the IR star test; question on the issue)
- prompt: active/route_a_star_selection_on_wfc3_ir.md
## source-label-switching
- issued: 2026-12-09
- session: (a session)
- status: awaiting-merge
- workspace-pr: https://github.com/PyAutoLabs/autolens_inference/pull/80 (opened 2026-12-09, b84cd4b; merge mode human /prm)
- prompt: active/source_label_switching_in_multi_galaxy_hard.md
- worktree: (a worktree)
- repos:
  - autolens_inference: feature/source-label-switching
- coordination: autolens_inference shared with multi-galaxy-hard-pixelized and nautilus-ring-latent-placement by human override 2026-12-09 (was queued in planned.md); pixelized also rewrites build_model_realistic, second to merge rebases
- conflict-override: fixed-stage-problems-2a (human 2026-12-09, autolens_inference#81): adds new fixed-problem files under scripts/misc/searches/ and a figures field in export_inference_summary.py on feature/fixed-stage-problems-2a; file sets are disjoint
## cluster-tutorial-timing
- issued: 2026-12-10
- session: (a session)
- status: awaiting-merge
- pr: https://github.com/PyAutoLabs/autolens_workspace_developer/pull/149
- worktree: (a worktree)
- repos:
  - autolens_workspace_developer: feature/cluster-tutorial-timing
- prompt: active/cluster_usability_p4a_slow_path_timings.md
- coordination: shares autolens_workspace_developer with pyautolens-ii-case-studies (#147), human approved 2026-12-10; disjoint files (new cluster_tutorial_timing/ only)
## cluster-critical-curve-speed
- issued: 2026-12-10
- session: (a session)
- status: library-dev
- worktree: (a worktree)
- repos:
  - PyAutoGalaxy: feature/cluster-critical-curve-speed
  - PyAutoLens: feature/cluster-critical-curve-speed
- prompt: active/cluster_usability_p4b_critical_curve_speed.md
## fixed-stage-problems-2b
- issued: 2026-12-10
- session: (a session)
- status: running-on-ral
- prompt: active/fixed_stage_comparison_problems_phase2b_pixelized.md
- worktree: (a worktree)
- repos:
  - autolens_inference: feature/fixed-stage-problems-2b
- conflict-override: autolens_inference shared with multi-galaxy-hard-pixelized, source-label-switching and nautilus-ring-latent-placement (human 2026-12-10, in chat): this task adds new PROBLEMS entries, pixelized builders and a truth adapt-image helper in scripts/misc/searches/_fixed_problem.py plus new samplers/fixed_search.py leaves and submit scripts; file sets are disjoint
