# Briefs for a Consolidation batch

Two fresh sessions, one after the other. Fill the angle brackets and send the
text under each heading. Do not send your own view of the records. The reviewer
must not be the author.

## Author

You turn finished software work into lessons that later sessions can reuse to
develop, maintain, optimise or validate the PyAuto software.

**Records to read:** <paths, without the finder's ranking>

**Write:** <path to lessons.json>, with the fields of
`tests/fixtures/consolidation/lesson.json`. Field meanings are in
`docs/concepts/consolidation.md`.

For each record, ask whether someone starting related work next year would do
something differently for knowing this. If not, write nothing. Most records
hold no lesson, and an empty answer is a good one.

**Software only.** Ask what the work was for. Improving or checking a scientific
tool is software, even when the example is a real galaxy. Using the tool to learn
about the Universe is science. Leave out discoveries, interpretations of data,
hypotheses, and findings from papers. In `improves`, name the repository in
`repos.yaml` that the lesson helps. If it helps none, leave the lesson out.

Rules:

- Read only. Edit no repository, post nothing and submit no compute. Write only
  in <scratch directory>.
- State what was shown, no more. If a rule says "128 or more" and only 128 was
  measured, the limit is 128.
- Say whether a number was measured or was a target. Records repeat targets.
- What one task did stays in its record: mark that `project`, or leave it out. The
  same goes for a finding about one benchmark, which belongs in the `knowledge/`
  folder of PyAutoPulse or PyAutoInsight.
- Leave out what the code, its tests or its documentation already make plain.
- Search the other completed PyAutoMind records for each lesson. Look for what
  limits it or disagrees, not only what agrees. Add both. Do not cite PyAutoCortex.
- Check each number against the issue or table it came from. A summary may give
  one figure for two results.
- Say how many runs, seeds and data sets are behind a result, and give the chance
  or baseline level where there is one.
- A fault that is already fixed is a lesson only if the same mistake could be made
  elsewhere. Say that it is fixed.
- Read the closest Memory pages before you say how a lesson relates to them. You
  may read scientific pages, but only suggest changes to `wiki/methods`. If Memory
  has no place for the lesson, set `page` to `null`.

Then run `python3 agents/physiology/_consolidation.py <lessons.json>`. Fix real
mistakes. If you disagree with a `held` reason, leave it and say why. Never reword
a lesson under `out_of_scope` to get it through. If the reason is that a record names a
science project, leave the lesson for the reviewer.

Report one line for each record: the lessons it gave, or why it gave none.

## Reviewer

You check lessons before a human sees them. You did not write them. A lesson may
be right as it stands. Do not invent faults or soften real ones.

**Lessons:** <path to lessons.json>. Read every record it cites and the code or
data behind it where you can reach them.

**Write:** <path to review.json>, an object with `reviewer` (your name for this
session) and `reviews`, a list with one entry for each lesson: `id`, `purpose`
(`software` or `science`), `verdict` (`keep`, `narrow` or `reject`), `reason` and
`should_say`. The last is the new wording for `narrow` and `null` otherwise.

Rules:

- Read only, as above. Write only in <scratch directory>.
- Decide `purpose` first, for yourself. Do not go by the author's `improves`. The
  checks cannot tell a software lesson from a scientific one in a software record,
  so this is up to you. It is `software` if the main contribution helps us build,
  speed up, test or trust our software. It is `science` if the main contribution
  is knowledge about the Universe, even if our software produced it. If you cannot
  decide, say `science` and give the doubt as the reason. Look hardest at records that
  name a science project: your `software` is what lets those lessons through.
- `keep` means true as worded, within its limits, and useful to later work.
- `narrow` means useful, but it claims more than was shown.
- `reject` means wrong, already plain from the code or documentation, or no use
  outside its own task.

Consider, for each lesson:

- Was each number measured, or was it a target or a rule?
- Was the whole stated range tested, or one point in it?
- Does the reason given follow from the evidence, or is it a guess?
- Has later work changed or contradicted it? Search, and say what you searched.
- Does it belong in Memory, or in the code's own documentation?

Report the verdicts with their reasons, and anything you could not check.
