#!/usr/bin/env python3
"""_hygiene_config.py — the hygiene conductor's `config` prescan: two drift
signals over the workspace config tree, folded into one `count|summary` line.

1. **Key-mirror drift** (`diff`): when a library adds a key to one of its
   `config/**/*.yaml` files, the workspace config (which overrides library
   defaults) should usually gain it too. A *recursive* key-path diff
   (top-level-only would miss nested drift, which is where it happens) over the
   shared config files in each library↔workspace pair, sub-folders such as
   `visualize/` and `priors/` included. PyAutoLens ships no priors of its own, so
   those of its workspaces are compared with the ones of PyAutoGalaxy
   (``PRIORS_FROM``). A class or parameter missing from a workspace's prior file
   takes the library's prior, so it is a gap in what a user can read and edit, not
   a wrong model. ``build/`` is not compared.

2. **Orphan config files** (`orphan_files`): a workspace `config/**/*.yaml` with
   **no library counterpart** at the same relative path. This is the signal the
   key-mirror diff is structurally blind to — it skips any file lacking a
   workspace *or* library counterpart, so a workspace file the libraries never
   shipped is invisible to it.

   The honest test of a config file is **reachability** — does anything read it
   — not filename similarity. A pure filename check is far too noisy (~120 hits,
   nearly all legitimate) because whole config subtrees are owned by something
   *other* than the libraries and legitimately have no library default. Those
   owners are named in ``ORPHAN_OWNERS`` and suppressed; what remains is the
   review list. The library's *own* shipped set encodes the reachability verdict
   for us: e.g. it ships ``non_linear/GridSearch.yaml`` (live —
   ``conf.instance["non_linear"]["gridsearch"]``) but not
   ``non_linear/{nest,mle,mcmc}.yaml`` (dead — searches take their defaults from
   Python signatures), so the orphan pass keeps the first and surfaces the rest
   without any per-file rule.

Stdlib + PyYAML only — never imports the science stack. Emits one `count|summary`
line; exits non-zero (no output) if PyYAML is absent so the conductor falls back
gracefully. Each item is still a judgement — a workspace may omit a library key
deliberately — so every finding goes to review, never an automatic edit.

Both signals come in two views over **one** traversal. `diff_detail` /
`orphan_detail` return the items themselves; `diff` / `orphan_files` are the
count view layered on top, so a tally can never disagree with its own listing.
`--detail` prints the items grouped by the config file (or repo) they belong to
— the routable form the `/refactor` hand-off needs. Without it the output is the
single `count|summary` line the conductor's summary table parses, unchanged.

`--json-row` is the conductor's machine row: one finding per drifted key
(`{repo: <workspace>, file: config/<relpath>, reference: <keypath>}`) and per
orphan file (`{repo, file: config/<relpath>, reference: orphan}`), so the
ledger keys are `config:<repo>:config/<file>:<keypath|orphan>`. Without PyYAML
that row is `partial` (nothing was diffed), never a false `clean`; it is
`partial` too when a pair's repo is missing (named in `not_scanned`), a YAML
file cannot be read, or the checkout layout is ambiguous (`parse_errors`). Repos are
placed through the shared repo-path resolver, so a grouped layout (a repo one
family directory down) is scanned like a flat one.
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import sys
from dataclasses import make_dataclass
from pathlib import Path

# The one workspace-root resolver, shared with bin/_pyauto_root.sh, so a
# remote session (checkouts under /home/user, $HOME=/root) prescans the same
# tree a developer box does instead of an empty one.
sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))))
import _pyauto_root  # noqa: E402
from _repo_paths import (iter_checkouts, manifest_field, manifest_paths,  # noqa: E402
                         manifest_text, repo_path)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _hygiene_scan import finding_row  # noqa: E402


def _default_root() -> str:
    return str(_pyauto_root.pyauto_root())

try:
    import yaml
except Exception:
    yaml = None  # no PyYAML: the count line exits 1, the json row is partial

#: The pairs known without the body map; `pairs_of` adds the ones it declares.
PAIRS = [
    ("PyAutoFit/autofit/config", "autofit_workspace/config"),
    ("PyAutoGalaxy/autogalaxy/config", "autogalaxy_workspace/config"),
    ("PyAutoLens/autolens/config", "autolens_workspace/config"),
]

#: A library config tree without `priors/` -> the one whose priors its workspaces copy.
PRIORS_FROM = {"PyAutoLens/autolens/config": "PyAutoGalaxy/autogalaxy/config"}

# The library packages whose shipped `config/` tree is the reachability
# reference: a workspace config file is an orphan iff no library ships one at the
# same relative path. (repo dir, package dir).
LIBRARIES = [
    ("PyAutoFit", "autofit"),
    ("PyAutoGalaxy", "autogalaxy"),
    ("PyAutoLens", "autolens"),
    ("PyAutoArray", "autoarray"),
    ("PyAutoCTI", "autocti"),
    ("PyAutoReduce", "autoreduce"),
    ("PyAutoNerves", "autonerves"),
]

# Config subtrees owned by something OTHER than the libraries, so a workspace
# copy with no library counterpart is expected, not drift. Keyed by the top path
# segment under `config/`; the value names the owner and is documentation for the
# summary, not logic. Keep this list small and justified — every entry is a
# reachability claim ("something reads these, just not a library default").
ORPHAN_OWNERS = {
    "build": "PyAutoHands (release tooling reads workspace config/build/*)",
    "priors": "JSONPriorConfig (prior configs resolved by class path; "
              "workspace/user-defined classes have no library default)",
}


#: A file or layout the scan could not read; any one makes the json row partial.
ConfigError = make_dataclass("ConfigError", [("item", str), ("error", str)], frozen=True)


def key_paths(node, prefix: str = "") -> set[str]:
    """Every nested dict key path in `node` (dotted)."""
    out: set[str] = set()
    if isinstance(node, dict):
        for k, v in node.items():
            p = f"{prefix}.{k}" if prefix else str(k)
            out.add(p)
            out |= key_paths(v, p)
    return out


def load(path: str):
    try:
        with open(path) as f:
            return yaml.safe_load(f) or {}
    except Exception:
        return None


def _counts_by_repo(records) -> dict[str, int]:
    """`{repo: item count}` over `(repo, …, items)` records, preserving
    first-seen order. Both detail shapes fit: the repo is first, items last."""
    counts: dict[str, int] = {}
    for record in records:
        repo, items = record[0], record[-1]
        counts[repo] = counts.get(repo, 0) + len(items)
    return counts


def _summarise(records) -> tuple[int, list[str]]:
    """The count view of a detail record list: `(total, ["repo:N", …])`."""
    counts = _counts_by_repo(records)
    return sum(counts.values()), [f"{repo}:{n}" for repo, n in counts.items()]


def pairs_of(root: str, gaps=None) -> list[tuple[str, str]]:
    """`PAIRS`, and every workspace and tutorial course the body map declares
    beside a library (in its family directory), so a new one is compared
    without an edit here. Without the map only `PAIRS` are known: `gaps` says so."""
    try:
        text, paths = manifest_text(Path(root)), manifest_paths(Path(root))
    except ValueError as error:
        if gaps is not None:
            gaps["errors"].append(ConfigError("repos.yaml", str(error)))
        return list(PAIRS)
    if not text and gaps is not None:
        gaps["not_scanned"].add("PyAutoMind")
    library = {paths[repo].parent: f"{repo}/{pkg}/config" for repo, pkg in LIBRARIES
               if repo in paths and paths[repo].parent != Path(".")}
    declared = [(library[paths[repo].parent], f"{repo}/config")
                for repo, category in manifest_field(text, "category").items()
                if category in ("workspace", "howto") and paths[repo].parent in library]
    return list(dict.fromkeys([*PAIRS, *declared]))


def diff_detail(root: str, pairs=None, gaps=None) -> list[tuple[str, str, list[str]]]:
    """The key-mirror drift itself: one `(workspace repo, config file path under
    `config/`, sorted missing key paths)` record per file missing at least one key.

    `diff()` is the count view of this same walk — the skip rules (pair not
    checked out, no workspace counterpart, unparseable YAML) live here only.
    """
    records: list[tuple[str, str, list[str]]] = []
    pairs = pairs_of(root, gaps) if pairs is None else pairs
    walks = [(lib, ws, "") for lib, ws in pairs]
    walks += [(PRIORS_FROM[lib], ws, "priors/") for lib, ws in pairs if lib in PRIORS_FROM]
    for lib_rel, ws_rel, only in walks:
        lib_repo, _, lib_subdir = lib_rel.partition("/")
        ws_repo, _, ws_subdir = ws_rel.partition("/")
        lib_dir = str(repo_path(root, lib_repo) / lib_subdir)
        ws_dir = str(repo_path(root, ws_repo) / ws_subdir)
        if not (os.path.isdir(lib_dir) and os.path.isdir(ws_dir)):
            if gaps is not None:   # the pair was not compared: name what is missing
                gaps["not_scanned"].update(
                    r for r, d in ((lib_repo, lib_dir), (ws_repo, ws_dir))
                    if not os.path.isdir(d))
            continue
        repo = ws_rel.split("/")[0]
        for name in sorted(_yaml_relpaths(lib_dir)):
            if name.startswith("build/") or not name.startswith(only):
                continue
            lib_yaml, ws_yaml = os.path.join(lib_dir, name), os.path.join(ws_dir, name)
            if not os.path.isfile(ws_yaml):
                continue  # workspace may intentionally not copy this file
            lib_data, ws_data = load(lib_yaml), load(ws_yaml)
            if lib_data is None or ws_data is None:
                if gaps is not None:
                    gaps["errors"].extend(
                        ConfigError(path, "unreadable YAML")
                        for path, data in ((lib_yaml, lib_data), (ws_yaml, ws_data))
                        if data is None)
                continue
            missing = key_paths(lib_data) - key_paths(ws_data)
            # A missing section is one gap, not one more for each key inside it.
            missing = {p for p in missing if p.rpartition(".")[0] not in missing}
            if missing:
                records.append((repo, name, sorted(missing)))
    return records


def diff(root: str, pairs=None) -> tuple[int, list[str]]:
    return _summarise(diff_detail(root, pairs))


def _yaml_relpaths(config_dir: str) -> set[str]:
    """Relative paths of every `*.yaml` under `config_dir` (recursively),
    forward-slash-normalised so a dict lookup is platform-stable."""
    out: set[str] = set()
    for f in glob.glob(os.path.join(config_dir, "**", "*.yaml"), recursive=True):
        out.add(os.path.relpath(f, config_dir).replace(os.sep, "/"))
    return out


def library_config_relpaths(root: str, libraries=LIBRARIES) -> set[str]:
    """The union of every config-file relative path the libraries ship — the
    reachability reference the orphan check compares against."""
    out: set[str] = set()
    for repo, pkg in libraries:
        cfg = str(repo_path(root, repo) / pkg / "config")
        if os.path.isdir(cfg):
            out |= _yaml_relpaths(cfg)
    return out


def _candidate_repos(root: str, gaps=None) -> list[tuple[str, str]]:
    """``[(name, directory)]`` the orphan pass may scan: every checkout the
    repo-path resolver finds (flat or one family directory down) plus every
    plain directory directly under ``root`` (fixtures without ``.git``). An
    ambiguous layout is recorded in ``gaps`` (the row is then partial)."""
    found: dict[str, str] = {}
    try:
        for path in iter_checkouts(Path(root)):
            found.setdefault(path.name, str(path))
    except ValueError as error:
        if gaps is not None:
            gaps["errors"].append(ConfigError(str(root), str(error)))
    for name in sorted(os.listdir(root)):
        path = os.path.join(root, name)
        if os.path.isdir(path):
            found.setdefault(name, path)
    return sorted(found.items())


def orphan_detail(root: str, libraries=LIBRARIES, lib_relpaths=None,
                  owners=ORPHAN_OWNERS, gaps=None) -> list[tuple[str, list[str]]]:
    """The orphan files themselves: one `(repo, sorted orphan relpaths)` record
    per repo holding at least one, after owner-map suppression.

    Only repos whose `config/` *mirrors* the library tree (shares ≥1 file with
    the library set) are scanned — that self-scopes to the workspace/tutorial/
    test/assistant repos and excludes organ repos (Brain/Heart/Mind) whose
    `config/` is their own thing, without a hardcoded repo list to go stale.

    `orphan_files()` is the count view of this same walk.
    """
    if lib_relpaths is None:
        lib_relpaths = library_config_relpaths(root, libraries)
    lib_repos = {repo for repo, _ in libraries}
    records: list[tuple[str, list[str]]] = []
    for name, repo_dir in _candidate_repos(root, gaps):
        if name in lib_repos:
            continue
        cfg = os.path.join(repo_dir, "config")
        if not os.path.isdir(cfg):
            continue
        rels = _yaml_relpaths(cfg)
        if not (rels & lib_relpaths):
            continue  # not a library-config mirror (organ-internal config) — skip
        orphans = {r for r in (rels - lib_relpaths)
                   if not (r.split("/")[0] in owners)}
        if orphans:
            records.append((name, sorted(orphans)))
    return records


def orphan_files(root: str, libraries=LIBRARIES, lib_relpaths=None,
                 owners=ORPHAN_OWNERS) -> tuple[int, list[str]]:
    """Workspace config files with no library counterpart, after owner-map
    suppression — the count view of `orphan_detail()`."""
    return _summarise(orphan_detail(root, libraries, lib_relpaths, owners))


def _plural(n: int, noun: str) -> str:
    return f"{n} {noun}" if n == 1 else f"{n} {noun}s"


def render_detail(key_records, orphan_records) -> list[str]:
    """The routable form of both signals: every drifted key path under the
    workspace config file missing it, every orphan under its repo."""
    lines: list[str] = []
    if key_records:
        lines.append("Library config keys absent downstream, by the workspace file "
                     "missing them:")
        for repo, name, keys in key_records:
            lines.append(f"  {repo}/config/{name} — {_plural(len(keys), 'key')}")
            lines.extend(f"    - {k}" for k in keys)
    if orphan_records:
        if lines:
            lines.append("")
        lines.append("Orphan config files (no library ships one at this relative "
                     "path), by repo:")
        for repo, orphans in orphan_records:
            lines.append(f"  {repo}/config — {_plural(len(orphans), 'file')}")
            lines.extend(f"    - {o}" for o in orphans)
    return lines


# Built with make_dataclass (real types, no string annotations), so the module
# still loads when imported without being registered in sys.modules.
ConfigFinding = make_dataclass(
    "ConfigFinding", [("repo", str), ("file", str), ("reference", str)], frozen=True)


def findings(key_records, orphan_records) -> list[ConfigFinding]:
    """One finding per drifted key path and per orphan config file."""
    out = [ConfigFinding(repo, f"config/{name}", key)
           for repo, name, keys in key_records for key in keys]
    out += [ConfigFinding(repo, f"config/{rel}", "orphan")
            for repo, rels in orphan_records for rel in rels]
    return out


def json_row(root: str) -> dict:
    """The conductor's machine row (kind `finding`, delegate `/refactor`)."""
    if yaml is None:
        return {"mode": "config", "kind": "finding", "status": "partial", "count": None,
                "summary": "config not diffed: PyYAML is missing (pip install pyyaml)",
                "reason": "PyYAML missing", "delegate": "/refactor", "findings": []}
    gaps = {"not_scanned": set(), "errors": []}
    key_records = diff_detail(root, gaps=gaps)
    orphan_records = orphan_detail(root, gaps=gaps)
    return finding_row("config", findings(key_records, orphan_records),
                       summary_line(key_records, orphan_records),
                       errors=gaps["errors"] or None,
                       not_scanned=sorted(gaps["not_scanned"]) or None)


def summary_line(key_records, orphan_records) -> str:
    keys, key_tally = _summarise(key_records)
    orphans, orphan_tally = _summarise(orphan_records)
    parts = []
    if keys:
        parts.append(f"{keys} library config keys absent downstream "
                     f"(review/mirror): {' '.join(key_tally)}")
    if orphans:
        parts.append(f"{orphans} orphan config files with no library counterpart "
                     f"(review/remove): {' '.join(orphan_tally)}")
    return "; ".join(parts) or "config in sync (no key drift or orphan files)"


def main() -> int:
    ap = argparse.ArgumentParser(
        description="Config drift prescan for the hygiene conductor: library "
                    "config keys absent downstream, and workspace config files "
                    "with no library counterpart.")
    ap.add_argument("--root", default=_default_root(),
                    help="workspace root holding the organ checkouts "
                         "(default: PYAUTO_ROOT, else the parent of this "
                         "PyAutoBrain checkout)")
    ap.add_argument("--detail", action="store_true",
                    help="list every drifted key path and orphan file, grouped "
                         "by the config file / repo it belongs to. Default is "
                         "the single 'count|summary' line the conductor parses.")
    ap.add_argument("--json-row", action="store_true",
                    help="print the conductor's JSON row: one finding per "
                         "drifted key and per orphan file")
    ns = ap.parse_args()
    if ns.json_row:
        print(json.dumps(json_row(ns.root), sort_keys=True))
        return 0
    if yaml is None:
        return 1  # no output: the conductor's count line falls back
    key_records = diff_detail(ns.root)
    orphan_records = orphan_detail(ns.root)
    total = _summarise(key_records)[0] + _summarise(orphan_records)[0]
    summary = summary_line(key_records, orphan_records)
    if not ns.detail:
        print(f"{total}|{summary}")
        return 0
    # --detail is the human/routing view: the summary sentence without the
    # machine `count|` prefix, then the items themselves.
    print(summary)
    lines = render_detail(key_records, orphan_records)
    if lines:
        print()
        print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
