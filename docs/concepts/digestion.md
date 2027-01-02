# Digestion inspections

Digestion (software waste orchestrator) looks for software that may no longer be needed
and recommends what to do about it. It covers software only. It deletes nothing, changes
no branch, condemns nothing and files no task. A person runs it. No shift can yet.

A cycle that finds nothing worth removing is a good result.

## Run a cycle

```bash
pyauto-brain digestion areas PyAutoNerves
pyauto-brain digestion inspect PyAutoNerves autonerves --out evidence.json
# a reviewer reads the code and writes assessment.json
pyauto-brain digestion check evidence.json assessment.json
pyauto-brain digestion record evidence.json assessment.json --write
```

| Step | Who does it |
| --- | --- |
| 1. Choose a bounded area | `areas` lists them, never inspected first, then the oldest. |
| 2. Gather evidence | `inspect`, from committed files in every checkout beside the Mind. |
| 3. Find out why it exists | The reviewer, from the code, its history and Mind records. |
| 4. Check who uses it | `inspect` searches. The reviewer answers what a search cannot see. |
| 5. Judge the consequences and recovery | The reviewer. |
| 6. Give confidence, risk and benefit | The reviewer. |
| 7. Recommend | `check` holds back whatever is not backed by evidence, and prints the report. |
| 8. Route approved work | You rule. `handoff` prints the prompt for `/intake`. |
| 9. Remember | `record`, in the Mind's `batches/digestion/`. |

The reviewer's brief is `agents/physiology/digestion_reviewer_template.md`. Add `--json`
to any command for the machine-readable form. Pull every checkout first, as `inspect`
reads each one's `origin/main` and never fetches.

## What the evidence is

`inspect` lists **leads**: functions, classes, files, configuration keys, dependencies,
copied functions, and comments that call their own code stale. Each lead says how little
use was found, such as "only tests use it".

**A lead is a question. Finding no caller never means that code is dead.** So each lead
also carries cautions, which are ways it could be in use that a search cannot see:

| Caution | Why the search can miss it |
| --- | --- |
| `public-name`, `saved-by-name` | Outside users, and saved results that name a class. |
| `hook`, `decorated`, `dynamic-module` | A framework or a registry calls it, or names are looked up at run time. |
| `named-in-string`, `named-in-config`, `built-key` | Something may find it by its name. |
| `run-by-hand`, `runs-itself` | A person or a schedule starts it. |
| `tested`, `open-in-mind`, `recent` | Someone meant it to work, plans to use it, or has only just written it. |
| `other-import-name`, `separate-on-purpose`, `still-needed` | A dependency's import name differs, copies are kept apart, or old files still exist. |

Repositories with no checkout are named in `not_searched`. Names shared by a lot of code
are counted but not judged.

## What the check does

It refuses an assessment that is incomplete or cites a commit that has nothing to do with
the subject. It turns a recommendation into a question (`investigate`) when:

- the evidence has gaps, or a caution has no answer;
- nobody traced why the code was written, or named a check for the change;
- the risk is high or the confidence is low;
- Remodelling already has the same pair of copies;
- it would condemn or remove, and a repository was not searched, a question is open,
  confidence is not high, the name is public and not yet deprecated, or code that is
  staying uses it.

It never makes a recommendation stronger. It cannot tell whether an answer is true, so
read the answers before you approve anything. What the reviewer first said stays in the
report beside the reasons it was held.

## Decide, and hand over

```bash
pyauto-brain digestion list
pyauto-brain digestion rule "<id>" approve --words "Yes, drop it." --source "chat 2026-12-29" --write
pyauto-brain digestion handoff "<id>"
```

Your ruling is `approve`, `defer` or `decline`, in your own words, and a shift cannot
record one. The checks hold back a reviewer, never you. If you answer an open question
with a change, add `--outcome remove`, or whichever you chose. The ruling keeps your
choice apart from the review's, and the prompt lists what the review had not settled. `handoff` inspects the area again and refuses if anything now uses the
subject. The prompt it prints is marked so that no shift may take it, and a person merges
the pull request.

| Outcome | What carries it out |
| --- | --- |
| `retain` | Nothing. It is not raised again until its evidence changes. |
| `investigate` | `/intake`, if you want the question answered. |
| `simplify`, `deprecate`, `remove` | A Mind refactor prompt, then Growth and a PR you merge. |
| `condemn` | The same, then an entry in the Mind's `condemned.md`. The Gut's waiting time applies. |

A subject is raised again when its code changes, when something new mentions it or an old
mention goes, or when a caution such as `recent` no longer holds. One that was held back
is raised again when a repository can be searched that could not be before.

## Who does what

| Process | Its question |
| --- | --- |
| Homeostasis (maintenance orchestrator) | Is the software healthy now? Hygiene is part of it. |
| Remodelling (architecture orchestrator) | Which parts keep costing us, and should be reshaped? It reads what changed together. |
| Digestion (software waste orchestrator) | What might we no longer need? It reads what is no longer used. |
| Growth (dev orchestrator) | Carry out the change that was approved. |
| The Gut | Hold condemned material until it is safe to let go. |

No Hygiene work moved. Its modes were checked one by one:

- `tidy` and `sweep` already own stale branches and stashes, with the Gut. `artifacts` owns
  leaked outputs. Digestion quotes both and does not scan for them.
- `deps` owns version limits. Digestion asks only whether a dependency is used at all.
- `config` owns drift between a library's configuration and a workspace's. Digestion asks
  only whether a key is read.
- `perf`, `ci` and Heart own slow tests. Digestion never times a test. It can raise a
  copied one.
- `docs`, `refs`, `tokens`, `noise` and the rest are repairs, not removals.

Nothing in Hygiene looked for unused code, and that is the gap Digestion fills. A pair of
copies can interest Remodelling too. Whichever recorded it first keeps it.

## Is it helping?

```bash
pyauto-brain digestion result "<id>" shipped https://github.com/<owner>/<repo>/pull/<n> \
  --measured "test-runtime: 95 -> 61 s (pytest --durations, same machine)" --write
pyauto-brain digestion measures
```

`measures` gives the share of recommendations you declined (false positives), the share of
shipped removals later reversed, how many were held back, and each measured effect on
complexity, maintenance, dependencies or test time. A rate with nothing behind it is
unknown. Work that shipped without a measurement is counted as such. Lines and files
deleted are not measured, because they reward the wrong thing.

## What it cannot do yet

- The laptop's watcher cannot run it, so `batch brief --check` refuses a `digestion:` block.
  That needs a runner like the one Remodelling has in
  `agents/conductors/batch/_reviews.py`, and the `inspections` key in `_brief.py`. A chat
  can run it, and so can a cloud shift (`/shift --cloud`), where each inspection is a worker
  that holds no repository.
- It reads Python in depth. For other files it only asks whether anything names them.
- It cannot see external users or private code.
- It does not find a test that is redundant because another covers the same behaviour. That
  needs coverage data.

## Example: PyAutoNerves on 29 December 2026

The first cycle read `autonerves` at `ea9ec4e4f71e`: 24 files, 218 subjects, 19 leads. It
searched 21 repositories and could not search 32. The reviewer was the Claude session that
built Digestion, so this was not an independent review.

| Result | What |
| --- | --- |
| Deprecate (4) | `make_config_for_class`, whose last caller was deleted in July 2026. `Site.check_cpu_job` and the two properties only it uses, which PyAutoFit's own partition check replaced two days after they were written. |
| Held as a question (1) | Removing the `typing-inspect` dependency. PyAutoNerves has never imported it and its tests pass without it. Held because 32 repositories were not searched. |
| Questions for you (2) | `Config.push_site`, which the code that followed does not use. `Site.energy_accounting`, a setting that nothing reads. |
| Keep (12) | Among them the `setup_colab.for_*` functions, which notebooks people saved may call, and `jaxlib`, which nothing imports by name but which must stay pinned. |

Three things worth knowing:

- **More checkouts mean fewer false leads.** With 13 repositories searched there were 23
  leads. One was `setup_notebook`, which looked unused and is called in hundreds of
  workspace files.
- **Words like "legacy" are weak evidence.** All four leads they gave were comments about
  users' old files, in code that is needed.
- **The reviewer can be wrong.** The first draft said a project was still open. Its record
  in the Mind said it had finished, and reading that changed three findings.

## Example: PyAutoFit's mapper on 30 December 2026

The second cycle read `autofit/mapper` at `2606d46888bd`: 39 files and 713 subjects. It
searched 50 repositories and could not search 3. The reviewer was a separate Claude agent
that was given only the brief. It judged 51 subjects in two parts, because the first
report reached its limit of 40 leads.

| Result | What |
| --- | --- |
| Deprecate (20) | Mostly methods whose caller was removed years ago, such as `path_for_object`, and matrix builders that nothing ever called. |
| Simplify (1) | `RectVariableOperator.update`, a copied method that fails when called. |
| Held as a question (4) | Four removals, held because 3 repositories were not searched. |
| Keep (26) | Mostly test classes. Also `AbsoluteWidthModifier` and `random_instance_from_priors_within_limits`, below. |

What it taught:

- **A name can be built from part of itself.** `AbsoluteWidthModifier` looked as if only
  tests used it. Settings say `type: Absolute`, and the code finds the class from that
  word. The search does not see this, so the reviewer has to.
- **Public GitHub can show a use that no checkout has.** A copy of an older workspace calls
  `random_instance_from_priors_within_limits`. The brief now asks for that search.
- **Test helpers crowded out real leads.** Mock classes used by tests took half the places.
  A helper that tests use is no longer a lead.
- **`tests-only` covers two cases.** Some tests check the code. Others use it as a tool,
  which is a real use.
