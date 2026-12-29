# PyAutoBrain/bin/

Executable tooling for the PyAuto organism.

- **`pyauto-brain`** — the PyAutoBrain CLI (reasoning-layer entry point).
- **`install.sh`** — the cross-organ Claude/Codex skill and command installer.
- **`check_skill_line_counts.sh`** — the skill line-count **guard** (primary
  skill `.md` files must stay < 200 lines).
- **`heart_feed.py`** — "Heart at the door": reads the Heart's published
  `state.json` (fallback: local `pyauto-heart readiness --json`), read-only,
  never ticks; exit 0 green · 1 yellow/stale · 2 red · 3 grey. A feed older
  than 6 h is never GREEN (STALE, `pass: false`); `--repos A,B` asks the local
  Heart's scoped dev-ship gate (PyAutoHeart#340). Run first by `start_dev`
  step 0a and `route`.
- **`ci_verdict.py`** — `pyauto-brain ci-verdict <owner/repo>#<n> [--json]`:
  the one CI judgement for a PR (PyAutoBrain#628). REST head sha (empty is
  refused), every check-run, commit status, workflow run and job, and
  mergeability → GREEN / PENDING / RED with reasons; exit 0 · 2 · 1. `/prm`
  step 2 and the shift close-out run it; the watcher's `pr_health` feeds its
  `gh pr checks` rows to the same `judge`.
- **`pr_body_check.py`** — `--body-file <F|-> --issue <owner/repo#N | URL>
  [--allow-none]`: exit 0 only when the body's closing keywords name exactly
  the task's issue, else 1 with found vs expected (PyAutoBrain#819, a shared
  scratch file swapped two PRs' bodies). The ship skills run it before
  `gh pr create` and on the live body; `/prm` runs it before `gh pr merge`.
- **`public_names.py`** — `pyauto-brain public-names <owner/repo>#<n>`, or
  `--repo <path> --range a..b`: does a change add or rename a public name in
  a library package (PyAutoBrain#641; AUTONOMY.md "Public-name narrowing of
  `glance` — 2026-11-16")? `ast` over each changed module before and after;
  exit 0 CLEAN (or not a library repo) · 1 HIT · 2 cannot tell. The shift
  watcher refuses on 1 or 2 before any close-out session spawns, the
  close-out and the in-turn tiered merge stop on them too, and the review
  faculty lists the delta in its ReviewSurface.
- **`docs_scope.py`** — `pyauto-brain docs-scope <owner/repo>#<n> --prompt <p>`
  (or `--source-key <k>`): a `docs:` hygiene task (a stale `docs/api/*.rst`
  entry, M6) merges unattended only while every path its PR changes is under
  `docs/`; exit 0 passes (or not a `docs:` task) · 1 outside `docs/` · 2
  cannot tell. The watcher refuses a close-out on 1 or 2, and the in-turn
  tiered merge stops on them.
- **`merge_slot.py`** — `pyauto-brain merge-slot take|release|status <pr-url> --task <slug>`:
  inside a shift, one merge slot against the brief's `merge-cap:`
  (PyAutoBrain#661; AUTONOMY.md ruling R3, 2026-11-17). A worker runs `take`
  as its own bare call before a bare `gh pr merge`; the watcher's close-outs
  take from the same file-locked count. Exit 0 taken (or not a shift) · 1
  refused · 2 cannot tell.
- **`merge_mode.py`** — `pyauto-brain merge-mode <prompt> [--auto]
  [--in-shift]`: prints `effective level: <level>; merge mode: <mode>`, the
  line `start_dev` step 3 puts in the plan. Read-only.
- **`adaptation.py`** — `pyauto-brain adaptation resume <step> [--dry-run]
  [--json]` and `adaptation status [--json]`: Adaptation's campaign steps at
  the human's `/prm` (phase 15d). `resume` checks the step's results PR is
  merged (merge state, never checks), dispatches `pulse-refresh` or
  `insight-refresh`, writes the completion body and prints the
  `lifecycle.py close` line. Never run by the watcher. Phase 15e adds
  `propose` (the worker's verdict proposal), `rule` (the human's ruling, in
  their own words, from their own session: refused in a shift session and by
  the shift worker guard; `--status` required; a comment-URL source is fetched
  and must hold the ruling verbatim) and `withdraw` (after the human closes a
  proposal or verdict PR unmerged). `rule` and `withdraw` print the Mind op the
  human's session applies. `suggest` ranks what to try next, with reasons, and
  runs nothing (`--minutes N`, `--all`, `--show <id>`). Exit 0 done · 1 refused.
- **`digestion.py`** — `pyauto-brain digestion areas|inspect|check|record|list|rule|
  handoff|result|measures`: Digestion (software waste orchestrator) by hand. Looks for
  software waste in one area of one repository, checks a reviewer's assessment of it and
  remembers what was decided. Deletes, condemns and files nothing; `--write` changes only
  `batches/digestion/` in the Mind checkout. Exit 0 done · 1 refused. How to use it:
  `docs/concepts/digestion.md`.
- **`lane_backfill.py`** — proposes a `Lane:` for every lane-less draft in
  the planner pool, from intake's own lane signals, as a table for a human to
  skim; `--apply [--from <table>]` writes the headers (commits nothing).
- **`gh_app_token.py`** — mints a fresh pyautolabs-bot App installation token
  (stdlib + `openssl`) so the nightly release driver can outlive the 60-minute
  token the workflow starts with. Prints only the token.

The installer and guard used to live in `admin_jammy/skills/`. They moved here
because they are organism-wide infrastructure, not admin_jammy's own tooling —
admin_jammy hosts no skills and is slated to leave `PyAutoLabs/`.

## install.sh

Auto-discovers (no hardcoded skill list) by scanning each organ repo's
`skills/` dir for `*/` subdirs, then symlinks each supported surface into its
harness home:

- **`PyAutoMind/skills/`** — registry-coupled skills (`create_issue`).
- **`PyAutoBrain/skills/`** — development-workflow skills (`start_dev`,
  `start_dev_for_user`, `start_library`, `start_workspace`,
  `ship_library`, `ship_workspace`, `repo_cleanup`, `update_issue`).
- **`PyAutoHeart/skills/`** — status / readiness / validation skills
  (`worktree_status`, `smoke_test`, `dep_audit`, `verify_install`,
  `review_release`, `audit_docs`, `cli_noise_clean`), plus the reference-only
  `/health` legs `health_sweep/`, `pyauto-status/`, `pyauto-status-full/` (driven
  by the Brain's `/health` door, not installed as standalone commands).
- **`PyAutoHands/skills/`** — release-execution skills **only** (`pre_build`).
  Build owns no dev-workflow skills; `ship_*` (Brain) only *call* its release step.
- **`autolens_profiling/skills/`** — science-profiling skills (`profile_likelihood`).
- **`admin_jammy/skills/`** — vestigial: hosts no skills; scanned only so an old
  checkout still resolves, auto-skipped once admin_jammy leaves.

Discovery rules per root are independent, so a directory may expose both:

- `SKILL.md` → skill directory symlinked to Claude under its source-directory
  name and to Codex under the hyphenated frontmatter `name`.
- `<dirname>.md` → command symlinked to `~/.claude/commands/<name>.md`.

Roots that aren't checked out are skipped. It is idempotent — existing symlinks
are replaced, non-symlink files are left alone, and broken symlinks pointing into
a PyAuto root are pruned. `CLAUDE_HOME` and `CODEX_HOME` may override the
destinations for isolated tests or non-default installations. Re-run it after
pulling updates.

## Bootstrap on a new machine

```bash
cd ~/Code/PyAutoLabs
git clone git@github.com:PyAutoLabs/PyAutoBrain.git
git clone git@github.com:PyAutoLabs/PyAutoMind.git
git clone git@github.com:PyAutoLabs/PyAutoHeart.git
bash PyAutoBrain/bin/install.sh
```

## Execution environments

There is **no special "mobile" or "phone" mode**. Skills run the same logic in
any environment and only differ in where they read state from: a `local-dev`
checkout uses local git + task worktrees; a `web-github` / `ci-only` session uses
the clones present in the working directory (and the GitHub API for branch
state). The full environment model is in `PyAutoBrain/skills/WORKFLOW.md`.
