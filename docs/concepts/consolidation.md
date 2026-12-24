# Consolidation lessons

Consolidation turns finished work into lessons that later sessions can reuse. If
a result only held above some quadrature order, the lesson has to say so. This is
a pilot. It prints JSON for a human to rule on. It never writes to Memory and
never changes a record.

## Run a batch

1. **Find records.** This lists finished work whose wording often marks a lesson.
   It leaves out our own tooling and takes at most two records from one repository.

   ```bash
   python3 agents/physiology/_consolidation_finder.py --since 2026-12 > found.json
   ```

   Add `--done found.json` next time to skip the records already read. A Cortex
   log carries on after the date in its `read_to`, so an entry added later that
   same day is missed.
2. **Write the lessons.** Send a fresh session the author's brief in
   `agents/physiology/consolidation_brief_template.md`.
3. **Review them.** Send another fresh session the reviewer's brief. Do not skip
   this: in the first batch every lesson passed the checks and five of seven
   still claimed too much.
4. **Check both files.** Add `--review review.json` to the command below.
5. **Rule on each lesson.** Nothing reaches Memory until a human decides.

## Check a lesson

Run the script from PyAutoBrain, with one or more lesson files. This example is synthetic. It gives the
same lesson from two pieces of work, then a record that disagrees.

```bash
python3 agents/physiology/_consolidation.py \
  --root tests/fixtures/consolidation \
  tests/fixtures/consolidation/lesson.json \
  tests/fixtures/consolidation/repeat.json \
  tests/fixtures/consolidation/contradiction.json
```

Leave out `--root` to read the PyAutoMind, PyAutoCortex and PyAutoMemory folders
beside PyAutoBrain. Pull them first, since only local copies are read.

Lessons with the same `id` become one. Their observations are joined and
everything else must match, so copy the earlier lesson when adding evidence.

## What an observation needs

| Field | Meaning |
| --- | --- |
| `record` | A dated completion in PyAutoMind, or a Cortex project or archive file. |
| `work` | The issue or pull request the outcome names. Use `null` if none. |
| `outcome` | `holds` or `fails`. Failed approaches are worth keeping. |
| `limits` | The conditions it was shown under, as a range or a list of names. |
| `quotes` | The record's own words, including every limit. |

## Repeats, boundaries and conflicts

- **Repeats** are counted in `pieces_of_work`. One record, or two records of one
  pull request, counts once. Two pieces of work can still share a data set, so this is not a
  count of independent tests.
- **A boundary** is a success and a failure whose limits do not overlap, such as
  128 nodes or more against 64.
- **A conflict** is a success and a failure whose limits overlap. If only one
  record gives a condition, it stays a conflict and is listed in `recorded_once`.

Different limits are listed one by one and never joined, because nobody tested
the space between them.

## What it suggests

| Action | When |
| --- | --- |
| `add` | Memory has nothing on it. |
| `amend` | A Memory page covers the subject but not this lesson. |
| `duplicate` | Memory already says it. |
| `seek judgment` | The records conflict, or Memory says otherwise. |
| `leave in its record` | It is specific to one project. |

## When evidence is missing

A lesson with a fault gets no action. `reviewed` is false until a reviewer has
judged it. `held` lists the reasons:

- a quote is not in the record, or cuts a number or word short;
- a quote is found only with the original request, so it says what was wanted;
- a limit is not in the quotes, or no limits were given;
- the record is not in the local copy, or its outcome does not name the work;
- the Memory search found nothing, or one of its three closest pages was not read;
- the quote from Memory is missing or not on the page;
- the reviewer narrowed or rejected it. `should_say` gives the new wording.

## What it cannot see

- It checks that the words are there, not that they support the lesson. A limit
  passes even if the quote gives it for a different result.
- It trusts the record. If the record is wrong or vague, so is the lesson.
- It cannot see evidence the author left out.
- Everything below a request heading counts as the request. About 50 older records
  give a result there, so a true quote can be held. A human can overrule it.
- `numbers_left_out` lists numbers in the quotes that the lesson does not use. A
  dropped condition may be among them. A condition given in words will not be.
- The author decides whether a lesson is general and how it relates to Memory.
- Limits match by name, so use the same names and units each time. Ranges include
  their ends, so "above 64" and "at 64" read as a conflict.
- An issue and its pull request count as two pieces of work. Give the pull
  request where there is one.
- The Memory search matches words. A page that uses other words can be missed.

## A real batch

[December 2026](https://github.com/PyAutoLabs/PyAutoBrain/blob/main/docs/research/consolidation_batch_2026_12/README.md)
read 15 records and gave 7 lessons. The reviewer kept 2 and narrowed 5. Six of
the finder's 10 records gave a lesson. None of the 5 random ones gave one of its
own.

## Recommendation

**Run a batch by hand once a month. Do not make it a process of its own yet.**
This is a recommendation for the human, written on 24 December 2026. Nothing has
been registered, scheduled or wired in.

- **There is regular work for it.** December alone gave 283 records to consider,
  and the finder can pick from them without being told where to look.
- **It cannot run unattended.** Every lesson passed the automatic checks, and most
  needed new wording. A reviewer and a human ruling are both needed.
- **Its value is not shown yet.** A lesson is only worth its cost if later work
  uses it. That takes time to see.

The next step, if the human agrees, is to rule on these seven lessons and add the
accepted ones to Memory. After two more monthly batches, count how many lessons
were accepted, how many later tasks used one, and which mistakes were repeated
anyway. If few are accepted or used, stop.

If it earns a regular place, run it inside a shift as a read-only review, next to
Remodelling (architecture orchestrator), whose reviews already work that way. A
human would still rule on every lesson.
