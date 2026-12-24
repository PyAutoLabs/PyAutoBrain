# Consolidation lessons

Consolidation turns finished work into lessons that later sessions can reuse. If
a result only held above some quadrature order, the lesson has to say so. This is
a pilot. It prints JSON for a human to rule on. It never writes to Memory and
never changes a record.

## Check a lesson

An author reads completed records and writes the lessons as JSON. Run the script
from PyAutoBrain, with one or more files. This example is synthetic. It gives the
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
| `record` | A completed task in PyAutoMind, or a Cortex project or archive file. |
| `work` | The issue or pull request behind it. Use `null` if there is none. |
| `outcome` | `holds` or `fails`. Failed approaches are worth keeping. |
| `limits` | The conditions it was shown under, as a range or a list of names. |
| `quotes` | The record's own words, including every limit. |

## Repeats, boundaries and conflicts

- **Repeats** count pieces of work. Two records of one pull request count once.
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

A lesson with a fault gets no action. `held` lists the reasons:

- a quote is not in the record, or comes from the original request and so says
  what was wanted, not what happened;
- a limit is not in the quotes, or no limits were given;
- the record is not in the local copy, or does not mention the work;
- one of the three closest Memory pages was not read;
- the quote from Memory is missing or not on the page.

## What it cannot see

- It checks that the words are there, not that they support the lesson. Read the
  quotes.
- `numbers_left_out` lists numbers in the quotes that the lesson does not use. A
  dropped condition may be among them. A condition given in words will not be.
- The author decides whether a lesson is general and how it relates to Memory.
- Limits match by name, so use the same names and units each time. Ranges include
  their ends, so "above 64" and "at 64" read as a conflict.
- An issue and its pull request count as two pieces of work. Give the pull
  request where there is one.
- The Memory search matches words. A page that uses other words can be missed.
