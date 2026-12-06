#!/usr/bin/env python3
"""bin/navigator_regen.py — regenerate a workspace's navigator catalogue and
check it is current, before a PR and after a sibling merge.

    pyauto-brain navigator-regen check   <workspace>   [--regen <script>]
    pyauto-brain navigator-regen refresh <workspace>   [--regen <script>]
    pyauto-brain navigator-regen merge-main <workspace> [--base origin/main] [--regen <script>]
    pyauto-brain navigator-regen pr-update <pr-url>    [--regen <script>]

WHY. Two shift PRs on one workspace failed CI `navigator / Catalogue
staleness` (shift-reliability 3a, incident 7): workers added scripts without
regenerating `llms-full.txt` + `workspace_index.json`, and sibling PRs then
collided on those generated files. The CI check is PyAutoHands'
`regenerate_navigator.py <project>` followed by `git diff --exit-code` on the
two files; this runs the same check locally, and regenerates the two files
mechanically after a sibling merge.

WHAT. A workspace has the navigator when it holds
`.github/workflows/navigator_check.yml`; its `project:` line names the
generator project. A workspace without it is skipped (exit 0, `skipped`).

- `check` regenerates and reports whether the two files drifted (exit 1 when
  they did). It commits nothing; the regenerated files stay in the tree.
- `check` and `refresh` refuse (exit 2) a working tree with uncommitted
  changes or untracked files outside the two files: the generator reads the
  tree, CI reads the pushed head. Commit your work first.
- `refresh` (the pre-PR gate) regenerates, commits the two files alone when
  they drifted, then regenerates again and runs `git diff --exit-code` on
  them: the local staleness check. Exit 0 when it is clean.
- `merge-main` merges the base into the checked-out branch. When every
  conflicted path is one of the two files it regenerates them and commits
  the merge; any other conflict aborts the merge and exits 2, naming the
  paths — a human resolves it. Then it runs `refresh`.
- `pr-update` (the shift's branch-update session) clones the PR's head
  branch blobless into a temporary directory, runs `merge-main` when the
  base is not in the branch, runs `refresh`, and pushes the new head with a
  plain `git push` (never a force-push: a branch that moved meanwhile
  rejects it). It prints one JSON line: `{"result": "regenerated" |
  "current" | "skipped" | "refused", "head": "<sha>", "why": "..."}`.

Only the two generated files are ever written or committed here.

The generator script is `--regen`, else `$PYAUTO_NAVIGATOR_REGEN`, else
`autohands/regenerate_navigator.py` in the PyAutoHands checkout of this
organism's root. CI runs PyAutoHands' main (or its branch of the same name as
the workspace branch), so keep that checkout current: a generator that differs
from CI's shows as red CI on the pushed head, never as a merge.

EXIT. 0 = current (or regenerated and now current, or skipped); 1 = stale;
2 = refused (a conflict outside the two files, a push rejected, a fork PR);
3 = cannot tell (no generator, the generator failed, git or gh failed).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

BRAIN_HOME = Path(__file__).resolve().parents[1]

#: The navigator's generated files — the only paths this tool writes.
NAV_FILES = ("llms-full.txt", "workspace_index.json")
#: The workflow whose presence marks a workspace as having the navigator.
NAV_WORKFLOW = Path(".github/workflows/navigator_check.yml")
#: The commit message of a regeneration commit.
REGEN_MESSAGE = "chore: regenerate navigator catalogue (llms-full.txt, workspace_index.json)"

OK, STALE, REFUSED, CANNOT = 0, 1, 2, 3


class NavError(Exception):
    """Cannot tell: the generator or git failed."""


class Refused(Exception):
    """A human decides: a conflict outside the two files, or a rejected push."""


def _git(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    res = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    if check and res.returncode != 0:
        tail = ((res.stderr or res.stdout or "").strip().splitlines() or ["no output"])[-1]
        raise NavError(f"git {' '.join(args[:3])} exited {res.returncode}: {tail[:200]}")
    return res


def project_of(repo: Path) -> str | None:
    """The generator project the workspace's navigator workflow names, or
    None when the workspace has no navigator workflow."""
    wf = Path(repo) / NAV_WORKFLOW
    if not wf.is_file():
        return None
    m = re.search(r"^\s*project:\s*['\"]?([A-Za-z0-9_.-]+)", wf.read_text(encoding="utf-8"),
                  re.MULTILINE)
    if not m:
        raise NavError(f"{NAV_WORKFLOW} names no `project:`")
    return m.group(1)


def regen_script(explicit: str | None = None) -> Path:
    """The generator: --regen, $PYAUTO_NAVIGATOR_REGEN, or PyAutoHands'."""
    cand = explicit or os.environ.get("PYAUTO_NAVIGATOR_REGEN")
    if not cand:
        sys.path.insert(0, str(BRAIN_HOME / "agents"))
        try:
            import _pyauto_root  # noqa: E402
            from _repo_paths import repo_path  # noqa: E402
            cand = str(repo_path(_pyauto_root.pyauto_root(), "PyAutoHands")
                       / "autohands" / "regenerate_navigator.py")
        except Exception as e:  # noqa: BLE001 — any failure is "cannot tell"
            raise NavError(f"cannot find PyAutoHands' regenerate_navigator.py: {e}") from e
    path = Path(cand)
    if not path.is_file():
        raise NavError(f"no navigator generator at {path}")
    return path


def regenerate(repo: Path, project: str, script: Path) -> None:
    """Run the generator with the workspace as its working directory."""
    res = subprocess.run([sys.executable, str(script), project], cwd=str(repo),
                         capture_output=True, text=True)
    if res.returncode != 0:
        tail = ((res.stderr or res.stdout or "").strip().splitlines() or ["no output"])[-1]
        raise NavError(f"regenerate_navigator.py {project} exited {res.returncode}: {tail[:200]}")


def drifted(repo: Path) -> list[str]:
    """Which of the two files differ from HEAD — what CI's clean checkout of
    the pushed head would see after regenerating."""
    res = _git(repo, "diff", "HEAD", "--name-only", "--", *NAV_FILES)
    return [p for p in res.stdout.split() if p]


def require_clean(repo: Path) -> None:
    """The generator reads the working tree, CI a clean checkout of HEAD: any
    uncommitted change or untracked file outside the two files would be
    catalogued without being in the pushed head. Refuse it."""
    out = _git(repo, "status", "--porcelain", "--untracked-files=all").stdout
    other = sorted({line[3:].split(" -> ")[-1] for line in out.splitlines()
                    if line[3:].split(" -> ")[-1] not in NAV_FILES})
    if other:
        raise Refused("uncommitted changes outside the navigator files (commit or remove "
                      "them first): " + ", ".join(other[:10])
                      + (f" and {len(other) - 10} more" if len(other) > 10 else ""))


def check(repo: Path, script: Path) -> tuple[int, str]:
    project = project_of(repo)
    if project is None:
        return OK, "skipped: no navigator workflow"
    require_clean(repo)
    regenerate(repo, project, script)
    stale = drifted(repo)
    if stale:
        return STALE, "stale: " + ", ".join(stale)
    return OK, "current"


def refresh(repo: Path, script: Path) -> tuple[int, str]:
    """Regenerate, commit the two files when they drifted, then the staleness
    check: regenerate again and `git diff --exit-code` on them."""
    project = project_of(repo)
    if project is None:
        return OK, "skipped: no navigator workflow"
    require_clean(repo)
    regenerate(repo, project, script)
    stale = drifted(repo)
    committed = ""
    if stale:
        _git(repo, "add", "--", *stale)
        _git(repo, "commit", "-q", "-m", REGEN_MESSAGE, "--", *stale)
        committed = _git(repo, "rev-parse", "HEAD").stdout.strip()
    regenerate(repo, project, script)
    still = drifted(repo)
    if still:
        return STALE, ("stale after regeneration (the generator is not deterministic): "
                       + ", ".join(still))
    return OK, f"regenerated: committed {committed[:12]}" if committed else "current"


def merge_main(repo: Path, script: Path, base: str = "origin/main") -> tuple[int, str]:
    """Merge `base`; resolve conflicts on the two files only, by regeneration."""
    project = project_of(repo)
    res = _git(repo, "merge", "--no-ff", "--no-edit", base, check=False)
    if res.returncode != 0:
        unmerged = [p for p in _git(repo, "diff", "--name-only", "--diff-filter=U")
                    .stdout.split() if p]
        if not unmerged:
            raise NavError(f"git merge {base} failed: "
                           + ((res.stderr or res.stdout).strip().splitlines() or ["?"])[-1])
        other = [p for p in unmerged if p not in NAV_FILES]
        if other or project is None:
            _git(repo, "merge", "--abort", check=False)
            raise Refused("conflicts with main outside the navigator files: "
                          + ", ".join(other or unmerged))
        regenerate(repo, project, script)
        _git(repo, "add", "--", *unmerged)
        _git(repo, "commit", "-q", "--no-edit")
    code, msg = refresh(repo, script)
    return code, f"merged {base}; {msg}"


def _gh_json(*args: str) -> dict:
    res = subprocess.run(["gh", *args], capture_output=True, text=True)
    if res.returncode != 0:
        tail = ((res.stderr or res.stdout or "").strip().splitlines() or ["no output"])[-1]
        raise NavError(f"gh {' '.join(args[:3])} exited {res.returncode}: {tail[:200]}")
    return json.loads(res.stdout)


def update_branch(remote: str, head: str, base: str, script: Path,
                  workdir: Path) -> dict:
    """Clone `head` of `remote`, bring `base` in (regenerating the two files
    on conflict), refresh, and push a changed head without force."""
    repo = workdir / "ws"
    res = subprocess.run(["git", "clone", "-q", "--filter=blob:none", "--branch", head,
                          remote, str(repo)], capture_output=True, text=True)
    if res.returncode != 0:
        tail = ((res.stderr or res.stdout).strip().splitlines() or ["?"])[-1]
        raise NavError(f"git clone exited {res.returncode}: {tail[:200]}")
    for key, value in (("user.name", "pyauto-shift"),
                       ("user.email", "pyauto-shift@users.noreply.github.com")):
        if not _git(repo, "config", key, check=False).stdout.strip():
            _git(repo, "config", key, value)
    if project_of(repo) is None:
        return {"result": "skipped", "head": _git(repo, "rev-parse", "HEAD").stdout.strip(),
                "why": "no navigator workflow"}
    before = _git(repo, "rev-parse", "HEAD").stdout.strip()
    _git(repo, "fetch", "-q", "origin", base)
    in_branch = _git(repo, "merge-base", "--is-ancestor", "FETCH_HEAD", "HEAD",
                     check=False).returncode == 0
    if in_branch:
        code, msg = refresh(repo, script)
    else:
        code, msg = merge_main(repo, script, "FETCH_HEAD")
    if code != OK:
        raise NavError(msg)
    after = _git(repo, "rev-parse", "HEAD").stdout.strip()
    if after == before:
        return {"result": "current", "head": after, "why": msg}
    push = _git(repo, "push", "-q", "origin", f"HEAD:refs/heads/{head}", check=False)
    if push.returncode != 0:
        tail = ((push.stderr or push.stdout).strip().splitlines() or ["?"])[-1]
        raise Refused(f"push failed (rejected if the branch moved; or no push access): "
                      f"{tail[:200]}")
    return {"result": "regenerated", "head": after, "why": msg}


def pr_update(pr_url: str, script: Path) -> dict:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from ci_verdict import parse_ref  # noqa: E402
    repo, number = parse_ref(pr_url)
    pr = _gh_json("pr", "view", str(number), "--repo", repo, "--json",
                  "state,headRefName,baseRefName,isCrossRepository")
    if pr.get("state") != "OPEN":
        raise Refused(f"PR is {pr.get('state')} — not updated")
    if pr.get("isCrossRepository"):
        raise Refused("a fork PR's branch is not this organism's to push")
    with tempfile.TemporaryDirectory(prefix="navigator-regen-") as tmp:
        return update_branch(f"https://github.com/{repo}.git", pr["headRefName"],
                             pr["baseRefName"], script, Path(tmp))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="pyauto-brain navigator-regen",
                                 description=__doc__.split("\n\n")[0])
    ap.add_argument("mode", choices=("check", "refresh", "merge-main", "pr-update"))
    ap.add_argument("target", help="the workspace checkout, or the PR URL for pr-update")
    ap.add_argument("--regen", help="the generator script (default: PyAutoHands')")
    ap.add_argument("--base", default="origin/main", help="merge-main: the ref to merge")
    args = ap.parse_args(argv)
    try:
        script = regen_script(args.regen)
        if args.mode == "pr-update":
            out = pr_update(args.target, script)
            print(json.dumps(out))
            return OK
        repo = Path(args.target)
        if not (repo / ".git").exists():
            raise NavError(f"{repo} is not a git checkout")
        if args.mode == "check":
            code, msg = check(repo, script)
        elif args.mode == "refresh":
            code, msg = refresh(repo, script)
        else:
            code, msg = merge_main(repo, script, args.base)
    except Refused as e:
        if args.mode == "pr-update":
            print(json.dumps({"result": "refused", "head": "", "why": str(e)}))
        else:
            print(f"refused: {e}", file=sys.stderr)
        return REFUSED
    except (NavError, OSError, ValueError) as e:
        if args.mode == "pr-update":
            print(json.dumps({"result": "refused", "head": "", "why": f"cannot tell: {e}"}))
        else:
            print(f"cannot tell: {e}", file=sys.stderr)
        return CANNOT
    print(msg)
    return code


if __name__ == "__main__":
    sys.exit(main())
