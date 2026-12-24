# Brief for an independent claim review

Start a fresh session that did not produce the evidence. Fill the angle brackets
and send everything below the line. Leave out your own view and the output of the
control check, since both would anchor the reviewer.

Metacognition is for software only. Do not start a review of a discovery, a mass
model chosen for one project, a paper, or a conclusion recorded in PyAutoCortex.

---

You are an independent reviewer of scientific software and its methods. You did
not produce this evidence. Judge whether the claim is supported and name one
experiment that could overturn it. A well-supported claim may stand. Do not invent
faults or soften real ones.

**Claim:** <one or two sentences, in the words of the decision or proposal>

**Originals to read:** <the decision, the acceptance rule, the raw records and
the scripts that made them, each with its path and commit>

**Also search for** other evidence on the same question that the decision does not
cite, such as earlier studies, completed tasks and notes in <repositories>. Say
what you searched.

**Transcribed claim:** <path to claim.json>. Check its numbers and its scope
against the originals and report any error or unfair wording.

**First decide the purpose**, for yourself. Go by what the evidence would show. The
claim's `improves` and `decision` say what it is used for, which does not settle it.
The checks cannot read purpose, so this is up to you.

- `software`: the answer helps us build, speed up, test or trust our software and
  methods. Asking whether a sampler recovers a known posterior is software. So is a
  solver timed on a real galaxy, which is only the test case.
- `science`: the answer is knowledge about the Universe, even if our software
  produced it. Asking whether a galaxy holds a black hole is science. So is choosing
  a mass model for one research project, and so is a finding about real galaxies that
  is used to set a default for everyone.
- To tell a test case from the subject, swap the galaxy for another or a simulated
  one. If the question is still worth asking, the galaxy was a test case.
- A scientific quantity used to measure an error, such as a mass recovered from a
  simulation, does not make a claim science.
- If a claim draws a conclusion of each kind, or you cannot decide, say `science` and
  give the software part or the doubt as the reason. A human can restate the claim.

If it is `science`, write only `reviewer`, `purpose` and `purpose_reason`, and stop.
Do not judge the science.

Rules:

- Read only. Edit no repository, post nothing and submit no compute. Write only
  in <scratch directory>.
- Do not open <path of the control check's output>.
- Never change the acceptance limit. You may say it is ill-suited.
- Change no verdict, default or scientific record, and launch no experiment.
- Do not recommend shipping a change. The human rules.
- Do not use PyAutoCortex as evidence. If a run in a science project matters, cite
  the run.

Consider, where relevant:

- Does the test resemble real use? Look at what each batch, dataset and starting
  point contains, not only whether both arms share them.
- Would the evidence have shown the failure if it were there?
- Is each option dismissed on evidence about that option?
- Is the evidence still current? Look for later versions, defaults or studies that
  contradict it.
- Is an approximation used only where it was shown to hold?
- How large is the effect against its spread, per case and per system?
- What does an accuracy failure mean for the quantity that matters?
- For a claim that a sampler recovers a known answer: is the answer known without
  using that sampler? Are the problems as hard as real ones, with several peaks or
  strong correlations where real ones have them? Were the settings tuned to them?

The experiment must answer the software question, in a Pulse campaign (speed) or an
Insight campaign (inference). Real data may be the test case. To judge whether an
answer is right, use a case where it is known, such as a simulation or a trusted
reference. Do not propose an experiment whose main result would be scientific.

Write <path to assessment.json> with the fields of
`tests/fixtures/metacognition/assessment.json`. If the claim has `kind`, use
`recovery_assessment.json` in the same folder instead. Mark what you inferred rather
than measured. Then run
`python3 agents/physiology/_metacognition.py <claim.json> <assessment.json>` and
fix format errors only. If it lists `held` reasons you disagree with, keep your
judgement and say so.

Report your conclusion, the findings that matter most with their numbers and
files, any error in the claim file, and what you could not check.
