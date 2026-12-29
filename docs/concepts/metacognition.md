# Metacognition reviews

Metacognition challenges the evidence behind our **software** and methods. If mesh B
looks faster than mesh A, were both equally accurate, and did anyone time a complex
source? This is a pilot. It prints JSON. It opens no link, runs no experiment, files
nothing and never changes a verdict, a default or an acceptance limit.

It is separate from Adaptation (experiment orchestrator). Adaptation runs experiments.
Metacognition asks whether the experiments, assumptions and conclusions are sound,
including Adaptation's own. When it wants a new experiment it drafts a card, and a
human decides whether Adaptation gets it.

## Software only

Metacognition belongs to software (human decision, 24 December 2026). What decides is
**the purpose of the work**. Asking whether a sampler recovers a known posterior is
software. Using that sampler to ask whether a galaxy holds a black hole is science.

| In scope | Out of scope |
| --- | --- |
| Speed and profiling claims | Astrophysical hypotheses and discoveries |
| Numerical accuracy, stability and approximations | What observed or simulated data mean |
| Inference methods and sampler checks | Choosing a model for one research project |
| Benchmark design, algorithm comparisons and defaults | Conclusions recorded in PyAutoCortex |
| Design decisions, and old decisions whose evidence may be out of date | Criticism of papers and literature |
| Conclusions from Adaptation, PyAutoPulse and PyAutoInsight | Experiments meant to discover something scientific |

Some cases that look alike:

| Claim | Scope |
| --- | --- |
| Jacobi is the right default solver for lens inversions. | Software, although the data are lenses. |
| A sampler finds the known black hole mass in simulated lenses. | Software: the answer was known. |
| A model with a black hole fits this galaxy better. | Science, even though our sampler compared them. |
| A power-law mass profile suits these lenses better than an isothermal one. | Science: it is about the lenses, even if used to set a library's default. |
| Repeated fits to one real lens disagree by more than their stated error. | Software: the lens is only the test case. |

A separate science process may challenge scientific conclusions one day. It does not
exist, and nothing here should be stretched to cover it.

### What the code enforces

These claims get their reasons under `out_of_scope`, and no reading, test or card:

- `improves` and `decision` are `null`, so there is no software decision at stake;
- `improves` is a science project;
- any evidence is in PyAutoCortex. A reviewer cannot clear this. Cite the run instead;
- any evidence is in a science project, and no reviewer has said the `purpose` is
  `software`. Science projects are the ones in the Cortex's `projects.yaml` that are not
  also in `repos.yaml`. Our benchmark repositories are in both, so they are software;
- the reviewer says the `purpose` is `science`.

**The code cannot read purpose.** A scientific claim that names a real repository and
cites a benchmark passes every check above. Links are matched by project name, so
evidence kept under any other name is not recognised either. Only the reviewer can catch it, so never act
on a report that says `"reviewed": false`. `tests/fixtures/metacognition/boundary.json`
holds worked examples, this one included.

## Check a claim

There are two forms. This one compares two methods on one metric. For whether a sampler
finds a known answer, see [Check a sampler](#check-a-sampler).

Write the claim and its evidence as JSON. `improves` names the repository in
`repos.yaml` that the claim is about, and `decision` the software decision it supports.
Then run the script from PyAutoBrain. This example is synthetic and has no accuracy
recorded for either mesh.

```bash
python3 agents/physiology/_metacognition.py --root tests/fixtures/metacognition \
  tests/fixtures/metacognition/mesh_without_accuracy.json
```

Leave out `--root` for a real claim. It then reads `repos.yaml` and `projects.yaml` from
the PyAutoMind and PyAutoCortex folders beside PyAutoBrain, and stops if either is
missing. It opens no project ledger.

Each case the claim covers is checked against four controls.

| Control | Met when |
| --- | --- |
| `accuracy` | Both arms are inside a limit that was already set. |
| `sample` | Both arms were measured on this case. |
| `setup` | Hardware, precision, software, problem size and timing method match. |
| `repeats` | Both arms were repeated and their spread was recorded. |

A control is `met`, `not met` or `missing`. Missing means nobody recorded the
evidence, so write `null` and never a guess. `intended` lists setup differences
the claim makes on purpose, each with a reason. They are always shown, and their
values must still be recorded.

| Reading | Meaning |
| --- | --- |
| `stands` | The candidate is ahead in every case, with every control met. |
| `narrowed` | That holds for some cases only, listed in `supported_cases`. |
| `not shown` | It holds for none. This does not mean the claim is false. |

`contrary_cases` were measured properly and the candidate was not ahead.
`proposed_test` addresses the first open control, starting with accuracy.

## Check a sampler

Use this form to ask whether a sampler, or another inference method, recovers an answer
that was known beforehand. Set `kind` to `recovery`. This example is synthetic: one of
its two problems was run only 8 times.

```bash
python3 agents/physiology/_metacognition.py --root tests/fixtures/metacognition \
  tests/fixtures/metacognition/recovery_few_runs.json
```

`tolerance` is set by a human before the runs. It holds the `limit` on the error, the
share of runs that must be inside it (`at_least`), and the allowed `width`. Each case
gives how many independent runs were made (`trials`) and how many were inside the limit
(`recovered`).

| Control | Met when |
| --- | --- |
| `truth` | The answer is known without using this method: analytic, simulated or a reference. |
| `tolerance` | It was set before the runs. |
| `sample` | The case was measured. |
| `start` | The runs started from the prior, not near the truth. |
| `completed` | No run that was started was left out. |
| `width` | The posterior's width was compared with the right one. |
| `setup` | The software and settings were recorded. |
| `trials` | There are enough runs to settle the share either way. |

- **`width` matters because a posterior that is too wide always covers the truth.**
  `width_ratio` is the reported width over the right one. Give the lowest and highest
  over all runs and parameters, since an average hides errors that cancel. Where the right posterior is not
  known, use the scatter of the estimates over simulated noise.
- **`trials` allows a 5% chance of being wrong.** With no failures, a share of 0.9 needs
  29 runs and 0.95 needs 59. So 8 out of 8 settles neither.
- `at_least` must be from 0.5 to below 1, since no number of runs shows that a sampler always works.

The readings are the same. Here `contrary_cases` were measured properly and the sampler
was shown to miss too often, or gave a posterior of the wrong width. A review works the same way, with
`recovery_assessment.json` as the example.

## Add an independent review

The controls cannot judge whether the cases are representative or the limit is
sensible. A reviewer who did not produce the evidence reads the originals and
writes an assessment. It first gives the `purpose`, `software` or `science`, with a
reason, and stops there if it is science. Otherwise it separates observations from
assumptions, covers convergence, sample, priors and tests, and ends with one experiment
that could overturn the claim.

```bash
python3 agents/physiology/_metacognition.py --root tests/fixtures/metacognition \
  tests/fixtures/metacognition/mesh_without_accuracy.json \
  tests/fixtures/metacognition/assessment.json
```

`handoff` holds a draft card for Adaptation (experiment orchestrator). A human
decides whether to file it. The card states the software decision at stake, and it must
belong to a Pulse or Insight campaign. There is no card while `held` gives a reason:

- the reviewer accepts a case the evidence does not support;
- the experiment does not test an open control;
- the experiment changes the accuracy limit;
- the experiment reports to neither Pulse nor Insight;
- nobody has set an accuracy limit or, for a sampler, a range for the width.

Adaptation accepts no card that reports to the Cortex, so one that does is refused.

A reviewer may always be stricter than the controls. Start one with
`agents/physiology/metacognition_reviewer_template.md`.

## What it cannot see

- The claim file is a transcription. Check its numbers and its scope against the
  linked evidence, since a scope that is too narrow hides an untested case.
- Both arms can share an unrepresentative setup and still match. The reviewer has
  to ask whether the test resembles real use.
- The sampler form has been tried on synthetic examples only.
- Only `cases` and `accuracy_limit` are checked against the evidence. Read the
  reviewer's sentences and the draft card, which could still contradict them.
- **Only the two forms above exist.** An approximation's validity or a design decision
  is in scope but has no form yet.
- A reference made with the sampler under test is caught only if its name is given.
- The sampler form cannot tell whether runs were independent, whether the settings were
  tuned to the test problems, or whether those problems are as hard as real ones.
- The code cannot tell whether a proposed experiment is scientific. Read the card.
- A spread within one job says nothing about differences between jobs or nodes.
- The reviewer's independence is declared. Only a matching name is refused.

## A real review

[Jacobi as the Mapper default](https://github.com/PyAutoLabs/PyAutoBrain/blob/main/docs/research/metacognition_jacobi_2026_12_24/README.md)
applied this to a recorded solver decision. The controls passed three cases and
the reviewer accepted none, because the timed batch was unlike a real search.

[A one-hour shift on 29 December](https://github.com/PyAutoLabs/PyAutoBrain/blob/main/docs/research/metacognition_shift_2026_12_29/README.md)
reviewed several claims by hand, including the first of the two Adaptation verdicts that the
recommendation below asks for.

## Recommendation

**Keep this a pilot, run on request. Do not make it a recurring process yet.** This is a
recommendation for the human, written on 24 December 2026. Nothing has been registered,
scheduled or wired in. It stays separate from Adaptation, although Adaptation's verdicts
are its most likely subject.

- **The reviewer gives the value.** On the Jacobi decision the script found gaps
  the decision already listed. The reviewer found that the timed batch was unlike
  a real search. That needs judgement, so a frequent automatic check adds little.
- **There is no regular work for it.** It matters when a verdict is waiting. In
  Adaptation that is after `adaptation propose` and before the human's
  `adaptation rule`.
- **One review is little evidence.** It took a separate session about four minutes
  and 240,000 tokens. It also missed an earlier study that answers part of its own
  criticism, which a later check found. Its main finding is still untested.

The next step, if the human agrees, is to run it by hand on the next two verdict
proposals from Adaptation. For each, record whether it narrowed the claim, corrected an error or
improved the experiment. If it does so for neither, stop. If it helps, add an
optional link to the review in the proposal file. Reconsider a regular process
only if verdicts start to wait for reviews.
