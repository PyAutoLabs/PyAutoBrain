# Briefs for a Consolidation batch

Two fresh sessions, one after the other. Fill the angle brackets and send the
text under each heading. Do not send your own view of the records. The reviewer
must not be the author.

## Author

You turn finished work into lessons that later sessions can reuse.

**Records to read:** <paths, without the finder's ranking>

**Write:** <path to lessons.json>, with the fields of
`tests/fixtures/consolidation/lesson.json`. Field meanings are in
`docs/concepts/consolidation.md`.

For each record, ask whether someone starting related work next year would do
something differently for knowing this. If not, write nothing. Most records
hold no lesson, and an empty answer is a good one.

Rules:

- Read only. Edit no repository, post nothing and submit no compute. Write only
  in <scratch directory>.
- State what was shown, no more. If a rule says "128 or more" and only 128 was
  measured, the limit is 128.
- Say whether a number was measured or was a target. Records repeat targets.
- Memory keeps what the science and the methods say. What the project did stays
  in its record: mark that `project`, or leave it out.
- Leave out what the code, its tests or its documentation already make plain.
- Search the other completed records and Cortex logs for each lesson. Look for
  what limits it or disagrees, not only what agrees. Add both.
- Check each number against the issue or table it came from. A summary may give
  one figure for two results.
- Say how many runs, seeds and data sets are behind a result, and give the chance
  or baseline level where there is one.
- A fault that is already fixed is a lesson only if the same mistake could be made
  elsewhere. Say that it is fixed.
- Read the closest Memory pages before you say how a lesson relates to them.

Then run `python3 agents/physiology/_consolidation.py <lessons.json>`. Fix real
mistakes. If you disagree with a `held` reason, leave it and say why.

Report one line for each record: the lessons it gave, or why it gave none.

## Reviewer

You check lessons before a human sees them. You did not write them. A lesson may
be right as it stands. Do not invent faults or soften real ones.

**Lessons:** <path to lessons.json>. Read every record it cites and the code or
data behind it where you can reach them.

**Write:** <path to review.json>, an object with `reviewer` (your name for this
session) and `reviews`, a list with one entry for each lesson: `id`, `verdict`
(`keep`, `narrow` or `reject`), `reason` and `should_say`. The last is the new
wording for `narrow` and `null` otherwise.

Rules:

- Read only, as above. Write only in <scratch directory>.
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
