# Consolidation lessons

Consolidation turns finished **software** work into lessons that help us develop,
maintain, optimise and validate PyAuto. If a result only held above some quadrature
order, the lesson has to say so. This is a pilot. It prints JSON for a human to rule
on. It never writes to Memory and never changes a record.

## Software only

Consolidation belongs to software (human decision, 24 December 2026). What decides
is **the purpose of the work**. Improving or checking a scientific tool is software.
Using it to discover something about the Universe is science.

| In scope | Out of scope |
| --- | --- |
| Completed PyAutoMind development tasks, bugs, fixes and design decisions | PyAutoCortex project records and archives |
| Approaches that worked, and ones that failed | Discoveries and scientific conclusions |
| Speed and profiling results | What observed or simulated data mean |
| Numerical accuracy, inference checks and benchmarks | Hypotheses, literature and paper conclusions |
| Testing, releases, environments and workflows | Anything whose main contribution is scientific knowledge |
| How PyAutoScientist itself runs, where the lesson is general | |

Some cases that look alike:

| Lesson | Scope |
| --- | --- |
| A sampler finds the wrong mode of a lens model with too few live points. | Software: it says how to use the sampler. |
| Lenses in one survey have larger shears than simulations predict. | Science, even though our software measured it. |
| A fit to a real lens showed that a gradient is wrong at a perfect circle. | Software: the lens was only the test case. |

A separate science process may do the same for scientific knowledge one day. It does
not exist, and nothing here should be stretched to cover it.

### What the code enforces

These lessons go to `out_of_scope` with the reasons, not to the list for the human:

- any observation cites PyAutoCortex, whose records are never opened;
- a cited PyAutoMind record, or its `work`, names a science project, and no reviewer
  has said the lesson's `purpose` is `software`. Science projects are the ones in the
  Cortex's `projects.yaml` that are not also in `repos.yaml`. Our benchmark
  repositories are in both, so they count as software;
- `improves` is `null`, or is a science project;
- the reviewer says the `purpose` is `science`, whatever their verdict.

The second rule exists because software work is often done on a science project, such as
profiling a fit or setting up a cluster. Only the independent reviewer can clear it.

If good software evidence was mixed with a science record, drop that observation and
check the lesson again on what is left.

**The code cannot read purpose.** An author can name a real repository on a scientific
lesson taken from a software record. A record can also discuss a science project
without giving it as a target or linking its work. Only the reviewer can catch these,
so never act on a lesson with `reviewed: false`.

## Run a batch

1. **Find records.** This lists finished work whose wording often marks a lesson.
   It reads PyAutoMind only. It takes at most two records from one repository, and at
   most two about our own organs together.

   ```bash
   python3 agents/physiology/_consolidation_finder.py --since 2026-12 > found.json
   ```

   Add `--done found.json` next time to skip the records already read.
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

Leave out `--root` to read the PyAutoMind, PyAutoMemory and PyAutoCortex folders
beside PyAutoBrain. Pull them first, since only local copies are read. From the
Cortex it reads only `projects.yaml`, and it stops if that file is missing.

Lessons with the same `id` become one. Their observations are joined and
everything else must match, so copy the earlier lesson when adding evidence. Each
lesson names in `improves` the repository it helps.

## What an observation needs

| Field | Meaning |
| --- | --- |
| `record` | A dated completion in PyAutoMind. |
| `work` | The issue or pull request the outcome names. Use `null` if none. |
| `outcome` | `holds` or `fails`. Failed approaches are worth keeping. |
| `limits` | The conditions it was shown under, as a range or a list of names. |
| `quotes` | The record's own words, including every limit. |

## Evidence from Pulse and Insight

Profiling and inference results come in through the PyAutoMind completion record of
the work that produced them. December 2026 has about 48 such records. An experiment
step's record has a `## Step result` section below the request, and that counts as the
outcome. A merged step cannot be closed without one. A step that ran on the cluster
gives its packet's `result:` line instead.

There is no direct reading of the Pulse or Insight boards, snapshots or experiment
rows. Both organs link finished work back to a PyAutoMind record, so a second route
would mostly find the same evidence twice. Two things follow:

- A result with no PyAutoMind record cannot be cited.
- The quote is checked against the record, not the result table behind it. The author
  and the reviewer have to open the linked table.

A finding about one benchmark belongs in the `knowledge/` folder of PyAutoPulse or
PyAutoInsight. Only a lesson that holds more widely belongs in Memory.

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
| `seek judgment` | The records conflict, Memory says otherwise, or Memory has no place for it. |
| `leave in its record` | It is specific to one project. |

### Shared knowledge in Memory

The search covers every wiki, and the closest pages must be read, scientific ones
included. Changes are only ever suggested for `wiki/methods`. A scientific page can
still show that a lesson is already covered, or disagree with it, but `destination`
is then empty.

Memory has no wiki for lessons about testing, releases or workflows. For those, set
`relation` to `absent` and `page` to `null`. The human then chooses where they go, and
`reason` says so if the search found no page at all. Check the search words then.

## When evidence is missing

A lesson with a fault gets no action. `reviewed` is false until a reviewer has
judged it. `held` lists the reasons:

- a quote is not in the record, or cuts a number or word short;
- a quote is found only with the original request, so it says what was wanted;
- a limit is not in the quotes, or no limits were given;
- the record is not in the local copy, or its outcome does not name the work;
- the Memory search found nothing (unless `page` is `null`), or one of its three
  closest pages was not read;
- a general lesson would change a scientific page in Memory;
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
own. The human accepted all seven.

**That batch had a broader scope** and included a scientific project. It is kept as
history. Under today's rules the lesson on SLACS shears would be out of scope. So
would the one on `af.NSS` steps, until its Cortex observations were dropped. The
human had the SLACS lesson removed from Memory on 24 December 2026, as it is science.
The other six stay. The Lenstool lesson is about software, because it guides
point-source development. It stays in the lensing wiki, where a new lesson could not
be added today.

The [second batch](https://github.com/PyAutoLabs/PyAutoBrain/blob/main/docs/research/consolidation_batch_2026_12_28/README.md),
on 28 December 2026, was the first under the software-only scope. It read 10 records and
gave 6 lessons. The reviewer kept 3 and narrowed 3, and the human accepted all six. Five
went to Memory and one to the `ship_library` skill.

## Recommendation

**Run a batch by hand once a month. Do not make it a process of its own yet.**
This is a recommendation for the human, written on 24 December 2026 and revised the
same day for the software-only scope. Nothing has been registered, scheduled or wired
in.

- **There is regular work for it.** December has over 400 software records, and the
  finder can pick from them without being told where to look.
- **The software-only scope has held up so far.** Its first batch gave 6 lessons from 10 records, and
  the reviewer judged all six to be software.
- **It cannot run unattended.** Every lesson passed the automatic checks, and most
  needed new wording. A reviewer and a human ruling are both needed.
- **Its value is not shown yet.** A lesson is only worth its cost if later work
  uses it. That takes time to see.

The next step is a second software-only batch. After that, count how many
lessons were accepted, how many later tasks used one, and which mistakes were
repeated anyway. If few are accepted or used, stop.

If it earns a regular place, run it inside a shift as a read-only review, next to
Remodelling (architecture orchestrator), whose reviews already work that way. A
human would still rule on every lesson.
