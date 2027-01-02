# /shift --cloud — one cloud session supervises the shift

The laptop's watcher runs a shift from a pushed brief. A cloud session has no watcher, so
here this session is Autonomic (master orchestrator) for the whole shift. The rules are
[`../../AUTONOMY.md`](../../AUTONOMY.md) "A cloud session may supervise a whole shift". Read
them first. `bin/pyauto-brain autonomic --help` describes every verb, and the tool refuses
what the rules forbid: relay a refusal as it is printed, and never work around it.

Never push a brief for a cloud shift: a brief on the Mind's `main` is a launch, and the
laptop would run it too.

## 1. Plan

Ask only what the human has not said: the length, the processes and their shares. Then read
what each process would do:

| Process | Where its work comes from |
|---|---|
| Growth (dev orchestrator) | `batch plan`, then `queue.md` |
| Homeostasis (maintenance orchestrator) | what is red now, then `batch ready` and the boards |
| Adaptation (experiment orchestrator) | `adaptation suggest`; it needs the Pulse and Insight checkouts |
| Remodelling (architecture orchestrator) | `remodelling plan <library>`, for a library the human names |
| Reflection (knowledge review orchestrator) | `reflection plan` |
| Digestion (software waste orchestrator) | `digestion areas <repo>`; an inspection is a worker without `--repo` |

Give each repository to one process. Read Heart (`bin/pyauto-brain vitals`). If it is not
GREEN, show every reason and ask for the human's words on them. Give each reason to
`autonomic open` with `--heart-reason`, so that the record says what was acknowledged. Never
write the human's words yourself. A Heart that is not GREEN for the release alone needs no
words: without `--heart-ack`, `open` reads Heart itself and refuses any other reason.

Run `autonomic open` without `--write` and show the human the plan it prints, with the tasks
you would start. A repository that is missing needs a session that has it (`add_repo`). An
open pull request is merged or closed first, or the human says to work beside it
(`--accept-pull <url>`).

**Stop for the human's "Go."** Then run `autonomic open --write`, with `--words` holding
what they said, open the shift issue if they want one, and push the state.

## 2. Run

- **Start each worker** with `autonomic start` before its session, a worktree of its own
  (`--path`, once per worktree) and one task. A Homeostasis worker also names the finding it
  takes (`--key`).
  Tell it: push after every commit, one branch and one pull request per repository, merge
  nothing, and report what it did not verify.
- **Whoever wrote a change does not review it.** Start a reviewer with `--reviewer`, without
  `--repo`, and with a worktree of its own (`--path`). The files it changes there, to see a
  test fail, are then not read as a second writer, and a worktree it only reads is not read
  as silence. Its minutes still bound it.
- **End each worker** with `autonomic end` as soon as it reports, with its pull request and
  the tokens its session used (`--tokens`). Leave them out when you were not told: unknown is
  never 0.
- **Push the state** after every start and end. A lost container takes everything else.
- **Keep `autonomic check --wait 30` running** in the background while workers run. It
  reads only git here (and asks the remote, at most every 5 minutes, about a clone that
  tracks one branch), and returns at the first new problem, when new work ends, and at the
  end of the shift. Start it again when it returns, until the shift closes. Nothing else
  may wait: no reminder, subscription, schedule or loop, and nothing that polls GitHub.
- **When a check reports a problem**, look first. Pushing commits, or asking a worker what
  it is doing, needs no record. Steering does: `autonomic act <problem> <action> --why`.
  After three, or with attention off, tell the human instead.
- **An experiment** outside a campaign is recorded with `adaptation record --slot <slot>`,
  so the close finds it.

If the container was replaced, the pushed state is on the Mind's `main`: run `autonomic
show` and `check`, `end` each worker that is gone as `partial`, and say what was lost.

## 3. Close

New work stops with a quarter of the time left. Use it for review, fixes and CI.

1. `autonomic close`. It refuses while a worker runs or a commit is not pushed. Read the
   record, then add `--write`.
2. Push the record, the state and the experiment rows. The Mind merges them by itself.
3. Report: the pull requests in merge order, what was not verified, and the record's
   **Yours to rule on** list. Then stop. Merging is the human's `/prm`.

When the human says how many minutes their review took, write it with `autonomic reviewed
<slot> <minutes>`. Ask once, and leave it out if they do not say. Tell them that the laptop then
refuses its next brief until the figure is there.

When the human rules, write their words with `autonomic rule <slot> --source "chat
YYYY-MM-DD" 1=right <experiment id>="<their words>"`. An intervention takes `right`, `wrong`
or `asked`. One `wrong` returns Autonomic to reports only, here and on the laptop, until the
human grants it again.

## Never

- Start a shift the human did not ask for in this conversation.
- Merge, release, acknowledge Heart, or raise a share or the time.
- Give a process that is not live a share.
