# Remodelling reviews

## Review the MeasurementSet conversion
Review one question. Are the forward and adjoint transforms still maintaining
separate copies of the MeasurementSet sign conversion? This pilot prints a JSON
report. It does not import the libraries, run scientific calculations, change
either checkout, file work or participate in Auto.

## Run a review

From PyAutoBrain, pass the two local Git repositories in this order. In a flat
task worktree use the following commands.

```bash
python3 agents/physiology/_remodelling.py ../PyAutoArray ../PyAutoGalaxy
python3 -m pytest -q tests/test_remodelling.py
```

Check each local `origin/main` against the remote before drawing conclusions.
For example, compare `git -C ../PyAutoArray rev-parse origin/main` with
`git -C ../PyAutoArray ls-remote origin refs/heads/main`. Repeat for PyAutoGalaxy.
The reviewer stays offline. It reads local tracking refs, ignoring working files
and the index. To revisit the example, append
`--array-ref 73fe33df1dfb6291ccd44a1fbd14339365cb6d84 --galaxy-ref ea3412d06d923dc7097c341149dce9edc6526336`.
A different tracking tip is a gap even if a historical revision is deliberate.

Read `gaps` first. Missing or unparseable files, unverified callers, stale
revisions and inadequate history can prevent a recommendation. An empty list of
findings alone cannot establish that code is healthy. The call list records
syntactic matches. Dynamic dispatch and callers outside these six files require
human inspection.

## Example review on 22 December 2026

**Zero proposals. Keep the shared conversion.** The two revisions above matched
the fetched main branches. Three of the last 20 non-merge changes touching
either transformer file touched both. Inspecting them explains why this count
alone overstates the cost of duplication.

| PyAutoArray commit | What the coordinated edit meant |
| --- | --- |
| `77a4cadd` | A sky orientation correction had to reach multiple transform paths. The change introduced `uv_wavelengths_sky_frame_from` to negate v once per path. |
| `b5ef2e89` | The adjoint caller and numerical kernel needed matching array backend support. Sharing forward and adjoint phase code would not remove that requirement. |
| `cf3bb23e` | Repository-wide line ending normalisation. Discard as maintenance evidence. |

In `autoarray/operators/transformer_util.py`, the forward, adjoint and chunked
mapping kernels call the conversion at lines 72, 126 and 171. The forward
phase has a negative sign and the adjoint phase a positive sign. Combining
them behind a flag would hide a physical distinction. In `transformer.py`,
`TransformerNUFFT.__init__` converts at line 450 before axis scaling.
Its native-grid scatter and backend selection differ from the direct sum.
Removing either public wrapper would also discard beam or array handling.

The forward interface is used by PyAutoArray's simulator (186) and sparse
inversion (683), and PyAutoGalaxy's `FitInterferometer.profile_visibilities`
(500) and `operate/image.py` (412, 587, 734). The conversion belongs below these
callers. Moving it into galaxy modelling would leave the simulator responsible
for its own convention. Line 734 omits the explicit backend seen at the other
two image calls. Its runtime context needs inspection before inferring a defect.
There is no demonstrated obsolete wrapper or reason to reverse this dependency.

## What would justify a proposal?

The offline positive replay uses a deliberately narrow input contract. Both
kernels declare `Input frame: MeasurementSet.` on the first docstring line,
take the same UV and backend inputs and start with the same explicit stack
of u and negative v. Both calculations changed in one previous correction,
both have visible transformer callers and neither delegates to an existing
helper. The report proposes sharing only that calculation. A different frame
or sign, an existing shared helper, or no observed paired correction holds
the proposal. Other spellings need manual review. This rule can yield at most
one finding and cannot establish numerical equivalence.

Before a Growth handoff, an independent scientist should confirm the frames,
phase signs and tolerances. Require unchanged public signatures, return types,
shapes and dtypes. Use the off-axis point in
`test_autoarray/operators/test_uv_sign_convention.py`, test the adjoint identity
and compare baseline and candidate NumPy and JAX outputs in eager and compiled
execution. Compare gradients with finite differences. Fix hardware, shapes
and precision before comparing cold compilation, synchronised warm runtime
and peak memory. These checks are proposed. No numerical implementation changed.

## Gate A

The replay distinguishes one documented duplicate from intentional differences.
The live review avoided reopening a resolved correction. It supplies no estimate
of how often actionable findings recur. Keep reviews manual for now. Before
considering a recurring process, have a human select a second historical
example with a known maintenance cost and assess it without revealing the
outcome to the reviewer. Phase 2 requires a human decision.

## Discover review areas from Git history

Use the phase 2 scanner when you have a repository and a range of commits
but no particular routine in mind. It runs locally with Python 3.10 or later
and Git. It writes JSON to standard output. It cannot file tasks, dispatch
work or decide whether code should be shared.

From the Brain checkout, run the two historical examples with a local
PyAutoArray checkout. Replace the checkout path if your layout differs.

```bash
python3 agents/physiology/_remodelling_discovery.py ../PyAutoArray 1482dd987193 8ebbd89514b9
python3 agents/physiology/_remodelling_discovery.py ../PyAutoArray 627576cf960f cf3bb23eb146
python3 -m pytest -q tests/test_remodelling_discovery.py
```

The two revisions are separate arguments. Git selects commits reachable from
the tip and absent from the base, newest first in topological order, excluding
merges. Only local committed objects are read. Check the resolved revisions,
`gaps` and `skipped` before interpreting an empty report.

| Option | Default | What happens at the limit |
| --- | ---: | --- |
| `--commits` | 100 | Older commits are omitted and a gap is recorded. |
| `--files` | 500 | Counts eligible file revisions across commits. An incomplete commit contributes no pairs. |
| `--width` | 20 | A commit touching more Python paths is recorded once as broad churn. No sources from it are parsed. |
| `--size` | 256000 | A larger source blob on either side excludes that edit. Units are bytes. |

Git still enumerates path metadata to identify wide commits and renames.
The limits bound source inspection. They do not guarantee wall time. Very
wide changes can hide important fixes. Examine them separately before
increasing the width, as the number of possible pairs grows quadratically.

The scanner compares syntax trees, disregarding comments and formatting.
It skips additions, deletions, non-regular files, common generated paths
and headers, and files it cannot parse. Git-detected renames link earlier
edits to newer paths. The event retains the path at the time. Renames with
extensive rewrites and divergent branch histories may break that link.

A lead needs two joint edits plus at least one supporting observation.
These include repeated changes to named functions on both sides, a direct
absolute import between them, matching sequences of syntax node types,
shared literal lookup keys, more conditional branches or a single returned
call. A shared key can come from an ordinary dictionary. Branch counts miss
some kinds of control flow. A similar syntax tree says nothing about units
or numerical equivalence. Use the recorded symbols and commits to check the
interpretation. Array ordering is by path and carries no priority. The
[reading order](#choose-what-to-read-first) does.

Pairs that include a test file are not leads. A change and its regression test
often belong together. The scanner counts them in `test_pairs_excluded` and
lists the tests changed alongside each joint edit under `tests`. It recognises
test files by directory (`test`, `tests` or `test_*`) and `conftest.py`, because
PyAutoFit has production modules named `test_mode.py` and `test_mode_bypass.py`.

### Worked example

The first range covered 37 non-merge commits and inspected 93 file revisions.
It returned 8 leads and excluded 11 pairs involving tests. One further repeated
pair had no supporting signal.

In `autoarray/inversion/mesh/interpolator/`, both `51a1f1fd` and `8ebbd895`
changed `_sibson_numba.py` and `sibson.py`. The evidence points to
`_sibson_from_tables` and `_sibson_single_from_tables`. The first change
corrected internal-edge weights. The second handled failed rows. A reviewer
could check whether both backends share the same boundary and fallback tests.
Keep the implementations separate pending scientific and performance evidence.

The second range was a line-ending conversion affecting 222 Python paths
across the repository. It yielded no leads. The width limit excluded it
before parsing. The small formatting replay in the test suite exercises
the separate syntax comparison.

Neither example ran science code. Deciding whether an intervention is worth
its cost belongs to the subsequent human-reviewed assessment.

## Choose what to read first

A review rarely has time for every lead. This prints the order to read them in:

```bash
python3 agents/physiology/_remodelling_leads.py report.json
```

Pairs edited together most often come first. A joint edit counts for less when its
commit appears in many leads, so one sweeping change cannot fill the top. The list
gives the first 20, then 4 picked from the rest, then the others in order. The same
report always gives the same list.

On the four libraries reviewed on 26 December 2026, the proposals the human approved
ranked 1, 3, 3 and 13 in their library. The declined ones ranked 19, 34, 37 and 89.
That is ten rulings, and nobody knows what the unread leads held. The picked ones are
there to test the order.

## Judge the leads

Discovery reports what changed together. A named reviewer then decides what, if
anything, to do about it. The reviewer reads the code and writes an assessment.
A second script checks that assessment against the evidence and ranks what is
left. It files nothing and edits nothing.

```bash
python3 agents/physiology/_remodelling_discovery.py ../PyAutoFit BASE TIP > report.json
python3 agents/physiology/_remodelling_judgement.py ../PyAutoFit report.json assessment.json
```

### Write an assessment

The file holds a `reviewer` name, a list of `findings` and, if you noticed any, a
list of [`bugs`](#report-a-bug). Assess only the leads you have read. The rest appear
under `unassessed`, and are saved for a later review when this one is recorded. An empty list of findings is
a valid result, and there is no target number of proposals. Every finding has
all of these fields. `smallest_change` and `prediction` may be empty strings
unless you propose a change.

| Field | What to write |
| --- | --- |
| `paths` | The two paths, exactly as the lead gives them. |
| `decision` | `preserve`, `defer` or `propose`. |
| `reason` | Why you chose that decision. |
| `smallest_change` | The least that would remove the cost. |
| `keep_current` | The best case for leaving the code alone. |
| `prediction` | What should be measurably simpler afterwards. |
| `differences` | Differences between the two sides that must survive. |
| `behaviour` | `unchanged`, `unknown` or `changes`, for the smallest change. |
| `confidence`, `impact`, `risk` | `low`, `medium` or `high`. |
| `costs` | Joint edits that show the cost. See below. |
| `callers` | Objects with `path`, `symbol` and `calls`. See below. |
| `checks` | The equivalence checks the change would need. |
| `investigate` | Behaviour or scientific questions to route separately. |

Each cost has a `commit` from the lead, a `kind`, the two `symbols` edited (one
per side, in path order) and a `note`. Use `correction` when one fault had to be
fixed on both sides. Use `coordination` when a feature or interface change had to
reach both. Leave out joint edits that were unrelated, or that only touched
imports or formatting. For a change outside any function the symbol is
`<module>`.

Each caller names a function at the tip (`path` and `symbol`) and the routine it
uses (`calls`). That routine must be one of the symbols cited as a cost. Give its
last name only, or the class name for a constructor. Passing a function on, as in
`vmap(convert)`, counts. The script cannot find callers outside a function or
constructors reached through `cls(...)`, and does not accept test files. A cost
in `<module>` therefore cannot support a proposal by itself.

If part of a change would alter behaviour, describe the part that would not as
the smallest change and list the rest under `investigate`.

### Report a bug

A review reads enough code to notice faults that no refactor covers. Put each one in
`bugs`, even when you leave the pair alone:

| Field | What to write |
| --- | --- |
| `file` | The file at fault, as it is named at the tip. |
| `symptom` | What goes wrong, and when. |
| `evidence` | `reproduced` if you ran something that showed it, else `read`. |

`investigate` is for a question about one finding. Nothing follows it up.

### What the script does with it

It refuses the whole file if a pair is not a lead, if a commit is not a joint
edit of the named symbols, or if a field is missing or blank. It defers a
proposal when:

- discovery reported gaps;
- no cost or no equivalence check is given;
- no caller is stated, or a stated caller cannot be found;
- behaviour may change, or the risk is high. Both need independent investigation.

It never turns `preserve` or `defer` into a proposal. The original decision stays
in the output beside the reason it was held.

Proposals are compared by number of corrections, then coordinated edits,
confidence, impact and lower risk. There is no combined score. Equal proposals
share a rank. At most five are kept. A tied group that would pass that limit is
deferred together.

The script cannot tell whether a commit was really a correction, whether the
list of callers is complete, or whether two routines are equivalent. Those are
the reviewer's claims, and a person should check them before any handoff. It
also sees only joint edits. A fix that reached one copy and missed the other
leaves no joint edit to cite.

### Worked example: a blind second case

A person chose this case for its known cost. In PyAutoFit, the Emcee and Zeus
searches each converted a sampler chain into samples. Both had paired parameters
with the wrong log posteriors, so the reported best fit was wrong. A fresh
reviewer received a copy of the history ending at `a7f2aa9885bd`, before the code
was consolidated, and was not told what to look for. The rules were committed
first, in `c28064f`.

```bash
python3 agents/physiology/_remodelling_discovery.py ../PyAutoFit d7cf9d49fbbd a7f2aa9885bd --commits 1500 --files 4000
```

Discovery read 350 commits and returned 84 leads. The reviewer read about ten of
them closely in the code and wrote 12 findings: one proposal, four deferred and
seven preserved. The other 72 leads have no written finding.

| Finding | Result | What happened later |
| --- | --- | --- |
| Emcee and Zeus chain conversion | Proposed, rank 1. `00d74e32` fixed the same fault twice. | Consolidated in `8889f3e8` and `8e7d8017`. |
| NSS copy of the likelihood guards | Held, because behaviour would change. The reviewer suspected that models with assertions failed. | `aeadaae4` removed the copy and fixed that failure. |
| Beta and Gamma constructors | Held. The script could not find the constructor's caller. | Not consolidated by December 2026. |

The reviewer listed Zeus's fallback for an empty chain as a difference to keep,
and asked separately whether Emcee should have one. The real consolidation did
give Emcee the fallback, which is a behaviour change.

This is one case, chosen because a cost was known to exist. It shows that the
method can find such a cost. It does not show how often it would find one, or how
many it misses. The reviewer had also been told that earlier phases found nothing
worth changing. No PyAutoFit code or tests were run.

The replay and a separate code review led to corrections after the result was
known: constructors and functions passed on can be verified as callers, callers
must use a routine whose cost was cited, and a prediction is required. Rechecking
the same assessment, with a placeholder prediction, gave the same decisions.

### Known limits

- One commit can create many leads. Three commits accounted for much of the list
  of search pairs, and edits to imports inflate the number of joint edits.
- A cause shared by several files has to be written against one pair.
- A completed consolidation still looks like repeated joint work.
- Counting commits before confidence and impact can favour a minor change. With a
  verified caller, the low-impact Beta and Gamma proposal would have outranked
  Emcee and Zeus, because it had one more coordinated edit.
- The best evidence for NSS was a fix that missed one copy. Discovery does not
  report those.

## One command

`bin/pyauto-brain remodelling` reaches the tools below without their paths, and finds your
PyAutoMind checkout by itself: `plan`, `list`, `record`, `rule`, `status`, `check`, `file`
and `bugs`. Start with `status`: it shows what became of each finding you approved, and
which approvals nobody has filed yet.

## Remember findings and rulings

A review is useful later only if its result, and what the human said about it,
can be found again. The record is one JSON line per pair of files in each
library, in the Mind's `batches/remodelling/findings.jsonl`.

```bash
F="python3 agents/physiology/_remodelling_findings.py --mind ../PyAutoMind"
$F record PyAutoFit ../PyAutoFit report.json assessment.json --write
$F list --library PyAutoFit --repo ../PyAutoFit
$F rule "ID" defer --words "Not worth it yet." --source "chat 2026-12-23" --write
```

Without `--write` nothing changes. Commit what it writes with `prompt_sync_push`,
like any other Mind state. `rule` changes that one file. `record` also saves the
review's [bugs and unread leads](#follow-up-what-a-review-leaves) beside it.

`record` reads the report and the assessment, not the output of the judgement
script. It runs discovery again and refuses a report that differs, then checks the
assessment against it. It needs a clone of that library with full history, and the
reviewed tip must be on `origin/main`. Recording the same review twice adds nothing.

`rule` takes `approve`, `defer` or `decline`, in the human's own words, with a
GitHub comment URL or `chat YYYY-MM-DD` as the source. A comment is fetched and
must hold those words, but nothing checks who wrote it or reads the rest of it. One
statement rules once: replaying it after new evidence is refused. Rulings are refused inside a shift. Approval starts
nothing by itself: [hand it over](#hand-an-approved-finding-to-growth) when you want it done.

### What a finding's state means

The state is worked out from the reviews and rulings each time.

| State | Meaning |
| --- | --- |
| `awaiting-ruling` | The latest review proposes a change and the human has not ruled. |
| `noted` | The latest review proposes nothing. No ruling is needed. |
| `approved`, `deferred`, `declined` | The last ruling, which still stands. |
| `reopened` | A later review cites a cost the human had not seen when ruling. |

A deferred finding reopens on any newly cited commit. A declined one needs another
correction. An approval stands. `--reopen-on` changes this for one ruling. A second
opinion on the same commits never reopens a finding. The earlier rulings and
reviews always stay in the row.

### When a review is left out

- **A file moved.** The finding keeps its first name and gains the new paths. If
  two recorded findings now match one pair, nothing is written and both are named.
- **The review is old.** It is left out if a later review of that finding exists.
- **A file is gone.** A pair with a file that is not in the reviewed tip is left out.
- **The order is unknown.** Missing history leaves it out.
- **The record cannot be read.** One bad line or unknown version stops all writes.

`list --repo` also says whether the files changed since the last review. It says
`unknown` when the clone cannot tell. Changed files mean the evidence should be
read again. They do not change the state.

Moves are followed commit by commit. Git finds one by similarity, so a file
rewritten in the commit that moves it becomes a new finding. If new files later take
both old names, that new pair cannot be recorded. Two different problems in the same
pair share one row.

## Follow up what a review leaves

### Bugs

Each bug is a line in the Mind's `batches/remodelling/bugs.jsonl`. It stays open, and
every digest that reviews its library lists it, until you say what became of it:

```bash
B="python3 agents/physiology/_remodelling_bugs.py --mind ../PyAutoMind"
$B list
$B filed "ID" draft/bug/autofit/the_prompt.md --write
$B dropped "ID" --reason "It is meant to do that." --write
```

File the prompt itself with Intake first. A shift cannot close a bug.

### Unread leads

The leads a review did not read are saved in `batches/remodelling/unread.jsonl`, one
line per reviewed range, best first. The planner offers them before new commits, and
the review it names reads only those. A pair leaves the list when a review of that
range, or of a later commit, assesses it.

### Approvals whose files changed

An approval cannot be handed over once either file changes. The planner offers a short
review of just those pairs, on the commits they were approved on and everything since.
You then rule again. It skips an approval whose work is under way, finished or was
removed.

## Hand an approved finding to Growth

This turns one approved finding into one ordinary refactor prompt. A person runs
it, outside any shift:

```bash
H="python3 agents/physiology/_remodelling_handoff.py --mind ../PyAutoMind"
$H file "ID" ../PyAutoFit           # show the prompt
$H file "ID" ../PyAutoFit --write   # write it to draft/refactor/
$H status                           # what became of each approved finding
```

Pull the Mind and fetch the library first. The command reads what you have and
fetches nothing. Commit the new file with `prompt_sync_push`. It writes
that one file. From there `/start_dev` treats it like any other prompt, with a
plan, an issue, claims and a human merge. It is marked `Unattended: never` and
`Autonomy: human-required`, so no shift picks it up and you approve the plan.

The prompt carries the finding's id, your words, the reviewed commits, the smallest
change, its costs, the callers found, the differences to keep, the case for leaving
it alone, the checks, and the need for an independent review.

It is refused when:

- the last ruling is not an approval, or new evidence reopened the finding;
- it was reviewed again after you approved it, even at the same commit;
- `origin/main` holds a ruling or review your Mind checkout does not;
- either file changed on `origin/main` since the review, or the clone cannot tell. The
  [planner](#run-reviews-in-a-shift) then offers a short review of it;
- a prompt for it is under way, or this approval was already filed, even if that
  prompt was later removed;
- it might change behaviour. That needs its own task.

`check "ID" ../PyAutoFit` asks the approval and file questions again. The prompt
tells whoever starts it to run that first, since a withdrawn approval does not
remove a filed prompt.

`status` and the feed's `handoffs` follow the finding's id through the Mind: draft,
active with its issue and PRs, then the completion record. `removed` means the prompt
was deleted, so filing it again needs a new ruling. Complete means the work
ended. Whether it made later changes simpler is not measured yet.

## Run reviews in a shift

Remodelling (architecture orchestrator) is a live process, but no shift runs it
unless its brief names reviews. No brief composer adds the block. A person does.

First plan, outside any shift. This reads local checkouts and can take a minute:

```bash
python3 agents/physiology/process_remodelling.py --mind ../PyAutoMind PyAutoFit PyAutoArray
```

For each library it prints up to three kinds of line, in this order:

| Line ends with | What the review reads |
| --- | --- |
| `recheck` | Approved findings whose files have changed. |
| `unread` | Leads an earlier review of that range did not read. |
| nothing | All leads from the last reviewed commit to `origin/main`, or the last 90 days for a first review. |

A brief takes one review per library, so the first line is ready to paste and the
others start with `# or:`. To read new commits first, paste that one. A `recheck` or
`unread` review never counts as having covered the commits up to its tip. Copy the
lines you want into the brief:

```text
  - processes:
    - growth:
      - share: 80
    - remodelling:
      - share: 20
      - reviews:
        - PyAutoFit d7cf9d49fbbd..a7f2aa9885bd
```

Name each library once. The checkout needs both commits, the base behind the tip,
the tip on `origin/main`, and no earlier review to that tip unless the line ends with
`recheck` or `unread`. `brief --check` says what is wrong.

### When a review starts

It takes only room that nothing else wants. One runs at a time, and each named
review is tried once a shift. It waits while:

- any task, retry or recovery could still start;
- every worker slot, or its share of sessions, is used;
- its share or the shift holds fewer than 500,000 tokens;
- fewer than 45 minutes, plus one watcher interval, are left;
- another task holds or claims that library;
- the CLI login has expired.

If a task needs a worker slot while a review runs, the review is stopped and the
task gets the slot. Unused share can move to a process that has work, so a busy
shift may run no review at all. The digest gives the reason for each one.

A 20% share needs a `token-budget:` of about 2.8 million, because a tenth is set
aside for attention sessions first.

### What it can and cannot do

| Part of the contract | Value |
| --- | --- |
| Executor | `review`. It reads and reports. |
| Limits | 45 minutes and 500,000 tokens. The watcher stops it at either. A Codex session reports its tokens only when it ends, so only the time limit stops one. |
| Unattended merges | None. The registry refuses a merge tier for this executor. |

The session has no lease, PR or close-out. Its settings deny edits, Git writes,
pushes, `gh`, network commands, Mind ledger writes and further sessions, and its
GitHub tokens are blanked. Those rules match commands. They are not a sandbox: a
script could still write a file.

It leaves a report and an assessment in the slot. The watcher runs discovery again,
checks both as `record` does and queues the findings for the Mind. That delays one
tick, by 14 seconds for 245 PyAutoGalaxy commits and 54 for 1,000 PyAutoFit ones. A result that
fails a check records nothing. No task is filed, and proposals wait for a ruling.

### What the digest shows

Every named review has one line: completed, no result or not run, with its tokens
and minutes. The line for a completed review is also how a later plan knows the
range is done, so one that found nothing is listed too. Under it:

- each bug the review noticed, and each older one in that library still open;
- each proposal waiting for your ruling;
- each deferred pair, and why a proposal was held;
- up to five pairs left alone, and a count of the rest;
- missing evidence, such as an unreadable diff;
- anything the findings ledger refused.

The last line says what is left for you, or that there is nothing. `brief --check`
refuses a record whose digest has no line, or more than one, for a named review.

### Reviews with no shift

A cloud session can run reviews without a watcher. Nothing then writes a digest, so
finish with this. It checks each review as the watcher does, then writes the findings,
bugs, unread leads and a batch record with the usual digest:

```bash
python3 agents/conductors/batch/_cloud_review.py --mind ../PyAutoMind \
  --slot 2026-12-26-am --started 2026-12-26T11:54Z --ended 2026-12-26T12:14Z \
  --review "PyAutoFit d7cf9d49fbbd..a7f2aa9885bd" out/PyAutoFit --write
```

Give `--review` once per library, with the planner's line and the folder that holds its
`report.json` and `assessment.json`. Use it instead of `record`, not after it. The slot
must be free. If one review is refused nothing is written. Without `--write` it prints
the record. What each review cost is not known, and the digest says so.

### The activity feed

The Brain board publishes `remodelling/activity.json`. There is no page yet. It
lists every shift that named a review, what each review found and cost, and the
findings waiting for you now, and where each approved one has got to. It also counts
open bugs and saved unread leads.

It reads the digest's Remodelling section and the findings ledger, and compares
them. A shift goes in `problems` when a review has no single line, when its counts
differ from the findings recorded under that shift's name, or when its tokens
differ from its section's total. Unknown stays null. A shift is `running` only
while its record was updated in the last hour. After that it is `unconfirmed`, then
`unfinished`.

The reviewer's own words stay in the Mind. Reasons are cut to one line, with local
paths and markup removed.
