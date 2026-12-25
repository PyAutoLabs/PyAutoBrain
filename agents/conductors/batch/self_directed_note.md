**This step is self-directed.** The brief named `{organ}:self-directed`, no planned task was ready,
and `{campaign_task}` was the top open suggestion. There is no task file and no card yet: the output
of `{brain_cli} adaptation suggest --show {campaign_task}` stands in for both wherever the steps
below say "the task file" or "the card". Do this before step 3, and skip steps 1b, 2 and 2b:

- **Software only.** You measure or change code. You never touch a science project or its data.
- **Is it already answered?** Read the notes the suggestion lists, then search the producer's
  `wiki/` and `results/`, the board's `knowledge/` and PyAutoMind's `draft/` and `complete/` for the
  same question. If it is answered, run nothing: say where, with the outcome that answer gives, and
  still open the results PR with that short note, so nobody asks again.
- **A filed cause is a guess.** Test it before you write a fix.
- **Commit the card before the first run.** Make step 4's worktree and branch first, then commit
  the card there, in
  `wiki/research/{slug}.md`: the question, the exact first experiment, the decision rule, the stop
  and the limits. Start from the suggestion's rule. You may make it stricter, never looser, and you
  never change it after the first run.
- **A speed experiment** compares old and new code in alternating pairs on this machine, after
  compiling, and checks that every log likelihood agrees within the likelihood's committed
  tolerance. Say which machine and how many cores. These are not reference speeds.
- **Library source changes only when they earn it.** Try the change in a worktree of the library
  made from its `origin/main`, and commit it to the producer as a patch beside the results. Only
  when the outcome is yes, open it as a separate draft PR on the library (branch
  `adaptation/{slug}`), run that library's tests, and link the two PRs. First read `active.md` on
  PyAutoMind's `origin/main`: if another section claims that library, open no library PR and leave
  the patch. When you do open one, add to the row of step 6, after its `workspace-pr:` line,
  `- library-pr: <its url>`, and list the library under `- repos:` with its branch. Otherwise the
  results PR is the whole output.
- **No and unclear are results.** Record them in the PR and in the report of step 7b, whose
  `proposed_outcome` answers the suggestion's question. That report is what stops a repeat, so
  always write it.
- **Never merge**, and never make a campaign active or add a task to a board.
