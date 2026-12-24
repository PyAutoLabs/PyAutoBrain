# Metacognition reviews

Metacognition checks whether a performance claim is supported by its evidence.
If mesh B looks faster than mesh A, were both equally accurate, and did anyone
time a complex source? This is a pilot. It prints JSON. It opens no link, runs
no experiment, files nothing and never changes a verdict or an acceptance limit.

## Check a claim

Write the claim and its evidence as JSON, then run the script from PyAutoBrain.
This example is synthetic and has no accuracy recorded for either mesh.

```bash
python3 agents/physiology/_metacognition.py tests/fixtures/metacognition/mesh_without_accuracy.json
```

Each case the claim covers is checked against four controls.

| Control | Met when |
| --- | --- |
| `accuracy` | Both arms are inside a limit that was already set. |
| `sample` | Both arms were measured on this case. |
| `setup` | Hardware, precision, software, problem size and timing method match. |
| `repeats` | Both arms were repeated and their spread was recorded. |

A control is `met`, `not met` or `missing`. Missing means nobody recorded the
evidence, so write `null` and never a guess. `intended` lists setup differences
the claim makes on purpose, each with a reason. They are always shown.

| Reading | Meaning |
| --- | --- |
| `stands` | The candidate is ahead in every case, with every control met. |
| `narrowed` | That holds for some cases only, listed in `supported_cases`. |
| `not shown` | It holds for none. This does not mean the claim is false. |

`contrary_cases` were measured properly and the candidate was not ahead.
`proposed_test` addresses the first open control, starting with accuracy.

## Add an independent review

The controls cannot judge whether the cases are representative or the limit is
sensible. A reviewer who did not produce the evidence reads the originals and
writes an assessment. It separates observations from assumptions, covers
convergence, sample, priors and tests, and ends with one experiment that could
overturn the claim.

```bash
python3 agents/physiology/_metacognition.py \
  tests/fixtures/metacognition/mesh_without_accuracy.json \
  tests/fixtures/metacognition/assessment.json
```

`handoff` holds a draft card for Adaptation (experiment orchestrator). A human
decides whether to file it. There is no card while `held` gives a reason:

- the reviewer accepts a case the evidence does not support;
- the experiment does not test an open control;
- the experiment changes the accuracy limit;
- nobody has set an accuracy limit.

A reviewer may always be stricter than the controls.

## What it cannot see

- The claim file is a transcription. Check its numbers and its scope against the
  linked evidence, since a scope that is too narrow hides an untested case.
- Both arms can share an unrepresentative setup and still match. The reviewer has
  to ask whether the test resembles real use.
- A spread within one job says nothing about differences between jobs or nodes.
- The reviewer's independence is declared. Only a matching name is refused.

## A real review

[Jacobi as the Mapper default](https://github.com/PyAutoLabs/PyAutoBrain/blob/main/docs/research/metacognition_jacobi_2026_12_24/README.md)
applied this to a recorded solver decision. The controls passed three cases and
the reviewer accepted none, because the timed batch was unlike a real search.
