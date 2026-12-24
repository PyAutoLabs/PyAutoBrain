"""Recognise a science project by name, for the two software-only pilots.

`_consolidation.py` and `_metacognition.py` read the same two maps: the Mind's
`repos.yaml` and the Cortex's `projects.yaml`. No project ledger is opened.
"""

import yaml


def registry(root):
    """Every repository and where it lives, from the Mind's body map."""
    path = root / "PyAutoMind/repos.yaml"
    try:
        known = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as error:
        raise ValueError(f"{path} is not valid YAML") from error
    if not (isinstance(known, dict) and isinstance(known.get("repos"), dict)):
        raise ValueError(f"{path} lists no repos")
    return known["repos"]


def plain(name):
    """One name for a repository and its package, so PyExample matches example."""
    return name.casefold().removeprefix("py")


def science_names(root, repos):
    """What the Cortex's map calls each science project and its repository.

    Benchmarking repositories are in both maps. They test our software, so they
    are not science here.
    """
    path = root / "PyAutoCortex/projects.yaml"
    try:
        known = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as error:
        raise ValueError(f"{path} is not valid YAML") from error
    if not (
        isinstance(known, dict) and known
        and all(
            isinstance(row, dict) and isinstance(row.get("remote"), str) and row["remote"].strip()
            for row in known.values()
        )
    ):
        raise ValueError(f"{path} does not give every project a remote")
    remotes = {plain(row["remote"].rpartition("/")[2]) for row in known.values()}
    names = remotes | {plain(str(key)) for key in known}
    return names - {"none"} - {plain(str(name)) for name in repos}
