# Reflection reviews

Reflection (knowledge review orchestrator) asks how sound our recorded knowledge is. It
takes one topic from PyAutoMemory and looks for what we have wrong, what we believe
without enough evidence, and what we have not noticed.

It only makes proposals. It never edits PyAutoMemory or adds a paper to a reading list.
You decide what happens to each proposal. A review reads only our own notes. A
[lookup](#look-up-the-papers) then reads published papers on what the review could not
settle.

## Run a review

You need PyAutoBrain, PyAutoMemory, PyAutoMind and PyAutoCortex checked out side by side.
Of PyAutoCortex, only the list of project names is read.

```bash
bin/pyauto-brain reflection plan                     # which topics are worth a review, and why
bin/pyauto-brain reflection collect lensing/mass-sheet-degeneracy ~/msd
```

`collect` writes everything the review may read, and `author_brief.md`. Then:

1. Give `author_brief.md` to a fresh AI session. It writes `review.json`.
2. Run `bin/pyauto-brain reflection check ~/msd`. It checks the review and writes
   `reviewer_brief.md`.
3. Give that to **another** fresh session. It writes `second.json`.
4. Run `check` again. If it finds open questions, it also writes the instructions for a
   [lookup](#look-up-the-papers) of published papers.
5. Read `report.md`. `outcome.json` holds the same for a program.
6. Remember the result, then rule on each finding in your own words:

```bash
bin/pyauto-brain reflection record ~/msd --write
bin/pyauto-brain reflection list
bin/pyauto-brain reflection rule <id> accept --words "Yes, fix it." --source "chat 2026-12-29" --write
```

`record` and `rule` change files in your PyAutoMind checkout. Without `--write` they only
check. Accepting a finding starts nothing: someone still makes the edit in a PyAutoMemory
pull request.

When that pull request is merged, say so. GitHub is asked whether it was:

```bash
bin/pyauto-brain reflection result <id> shipped https://github.com/<owner>/PyAutoMemory/pull/<n> --write
```

`abandoned` is for one closed unmerged and `reversed` for one that undid shipped work. A
shipped correction is a change made, not proof that the page is now right.

To ask something specific, add `--question "Is this safe for quadruply imaged quasars?"`
to `collect`.

### Look up the papers

A cycle ends by taking its open questions to the published papers: a contradiction nobody
could settle, a claim resting on a paper's title, or a question for a specialist. After the
second reading, `check` writes the lookup's instructions by itself, for at most 4 findings.
If nothing is open, the cycle is over.

1. Give `lookup_brief.md` to a fresh session that can use the web. It writes `lookup.json`.
2. Run `check`, and give `lookup_reviewer_brief.md` to another fresh session.
3. Run `check` again. The report gains a section, "What published papers say".
4. Run `record`. The answers join their findings. You can also record before the lookup,
   and again after it.

To choose the findings yourself, run `bin/pyauto-brain reflection lookup ~/msd --finding f4`
before step 1. By itself, a cycle leaves alone a finding looked up in the last year, or one
you have ruled on, unless it cites something new.

The session may search the web to find papers, but **only a paper counts as evidence**. A
script fetches each one from arXiv, or its abstract by DOI, so every quotation is checked
against the paper's own words. The report says whether the full text or only the abstract
was read. One lookup may fetch 4 papers and make 6 arXiv searches and 8 web searches.

For a contradiction, the session looks for the definition, data and range behind each
passage. The code then decides again whether they are compatible.

- **Nothing is filed.** The report names any paper PyAutoMemory lacks. Adding it is yours.
- **Nothing about us is sent.** The brief forbids project names and unpublished results in
  any search. Code refuses an arXiv search that holds a repository name, a file path, an
  address, or a science project whose name has an underscore. In a shift, web searches pass
  the same check and are listed in the report. By hand, nothing checks a web search.
- **It needs** `pdftotext`, and access to `arxiv.org` and `export.arxiv.org`. DOIs also
  need `api.crossref.org`, and `api.openalex.org` or `api.semanticscholar.org` for
  abstracts Crossref lacks.

### In a shift

Name the topics in the brief. A shift runs none that you did not name.

```text
  - processes:
    - reflection:
      - share: 100
      - topics:
        - lensing/mass-sheet-degeneracy
```

Each topic uses two sessions, one after the other, and two more if it needs a lookup. Allow
four sessions a topic. Every named topic is reviewed before any lookup starts. A session
runs only when nothing else needs the room, and stops at 45 minutes or 500,000 tokens. The
digest lists what waits for your ruling. A review whose second session never ran records
nothing.

Only the session that reads the papers may search the web. No session may open a web page.
A lookup does not start if papers cannot be read from that machine, or if there is no room
for the session that judges it. The digest says why, and the review itself still counts.

## What it reads

One review is small, whatever the size of PyAutoMemory:

| Limit | Default |
| --- | --- |
| Pages read whole: the topic and its closest neighbours | 3 |
| Further pages the author may choose | 2 |
| Source entries | 16 |
| Passages elsewhere that rely on the topic | 24 |
| Claims weighed | 10 |
| Findings | 8 |

Change one with, for example, `collect --entries 30`. The report says what was left out.
It reads concept, entity and source pages only. `seed/` pages are never read.

## What counts as evidence

Most source entries record that a paper exists, not what it found. Reflection sorts them
before anyone reads them:

| Entry | What it can show |
| --- | --- |
| Says what the paper found | It can support, narrow or oppose a claim |
| Records only the title and scope | Nothing about the claim |
| Names the paper and no finding | Nothing about the claim |
| Not checked against the paper | Nothing about the claim |

So a claim resting on a title is **not shown**. That describes our records. It does not
mean the claim is false, and the check refuses a review that treats it so.

The report keeps four things apart: what Memory says, what the source entries say, what
the reviewer infers, and what nobody here knows.

## When two pages seem to disagree

The review sets both passages side by side with the definition, assumptions, data and
range behind each. The code then decides how they stand:

- **Compatible:** a condition separates them. "Speed grows as the square of the radius"
  and "as its square root" can both hold, one in smooth flow and one in a turbulent wake.
- **Genuine:** both give the same conditions and still disagree.
- **Undetermined:** only one side gives a condition. Neither may be corrected yet.

The reviewer often has to supply a condition the page leaves out. The report marks each
one, because the reading is only as good as that.

## What the code checks

It refuses or holds back a review that:

- quotes words that are not on the page, or evidence that is not in the entry;
- calls something wrong or outdated with nothing against it. A calculation counts, if the
  second reader worked it through separately;
- names a paper that PyAutoMemory has no record of. A paper the reviewer remembers may
  appear only as a question, marked **unconfirmed lead**;
- was judged by its own author, or not judged whole;
- is about pages that have changed since.

**It cannot check the science.** A review can quote exactly, reason badly and pass. The
second reader is there to catch that, and you are there to catch what both miss.

## Where each recommendation goes

| Recommendation | Next step, always after you accept |
| --- | --- |
| Clarify, narrow, mark uncertain, improve, connect, correct | An edit in a PyAutoMemory pull request, with a line in that wiki's `log.md` |
| Add evidence | Someone reads the paper and upgrades its source entry |
| Read a paper | You add it to `reading-queue.md`, if you want it |
| Investigate | Someone who knows the subject. Reflection does no research |
| Retain | Nothing. It is recorded so it is not raised again |

## How it differs from its neighbours

| Work | Question | Domain |
| --- | --- | --- |
| [Consolidation](consolidation.md) | What did finished software work teach us? | Software |
| [Metacognition](metacognition.md) | Is the evidence behind this software claim sound? | Software |
| **Reflection** | How sound is what our notes say? | Knowledge |
| Reading and filing papers (PyAutoMemory) | What new information should we hold? | Knowledge |
| Teaching | How do we explain it? | Knowledge |
| Science work | What is true of the universe? | Science |

A claim about our own software, or one of our projects' results, is set aside as out of
scope. The code also sets aside any quote that names a science project whose name has an
underscore, such as `silt_cores`. It cannot recognise the others, because a name such as
`euclid` is also ordinary science. The two readers must catch those.

## Over months and years

- **It remembers.** Each finding, its reviews and your rulings are kept in PyAutoMind's
  `batches/reflection/`. A finding you declined stays quiet until a new source entry is
  cited for it.
- **It rests.** A topic is not offered again until its page or its evidence changes, or a
  year passes.
- **It follows use and new evidence.** `plan` puts first the topics that many pages rely
  on, and those with papers filed under them that the page never mentions. So filing a
  paper brings its topic back.
- **It waits for you.** With 12 recommendations unanswered, `plan` asks you to rule on
  some first, and a shift starts no review.
- **It closes the loop.** When the words a finding was about leave the page, the finding
  shows as `changed`, and the topic can be reviewed again.
- **It hands over.** The next author sees earlier findings, your rulings, and what the
  last second reader said was missed.

## Limits

- A review sees our records and nothing else. A result we never filed is invisible, so
  "outdated" means only that something we already hold is newer.
- A lookup reads a few papers, not the literature. It can miss one that disagrees, and it
  cannot open a paper that is only behind a paywall.
- Both readers are AI sessions and may share a blind spot. Agreement between them is not
  proof.
- The order `plan` gives comes from counts. It does not know where the science is wrong.
- Rewording a claim can make an old finding look new, because findings are matched by the
  words they quote.

[The first pilot](https://github.com/PyAutoLabs/PyAutoBrain/tree/main/docs/research/reflection_mass_sheet_degeneracy_2026_12_29)
reviewed the mass-sheet degeneracy.
