"""A small Mind, library and consumer for the Digestion tests, with known waste in it."""

import subprocess
import sys
from pathlib import Path

BRAIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BRAIN / "agents" / "physiology"))
import _allocate  # noqa: E402,F401
import _digestion_assessment  # noqa: E402,F401 — so that the tests can import them
import _digestion_evidence as evidence  # noqa: E402
import _digestion_findings  # noqa: E402,F401
import _digestion_report  # noqa: E402,F401
import process_digestion  # noqa: E402,F401

sys.path.pop(0)

LOOP = "".join(f"    total = total + values[{n}] * weights[{n}]\n" for n in range(9))
FILES = {
    "pyproject.toml": '[project]\nname = "library"\ndependencies = ["used-dep>=1", "Spare-Dep>=2"]\n',
    "library/__init__.py": "from .core import exported_only, used_by_consumer\n",
    "library/core.py": (
        "import used_dep\n\n"
        "def nobody():\n    return used_dep.go()\n\n"
        "def exported_only():\n    return 1\n\n"
        "def used_by_consumer():\n    return 2\n\n"
        "def tested_only():\n    return _helper()\n\n"
        "def _helper():\n    return 3\n\n"
        "def by_name():\n    return 4\n\n"
        "def in_config():\n    return 5\n\n"
        "def used_here():\n    return 6\n\n"
        "VALUE = used_here()\n\n"
        "def old_reader():\n    # legacy files have no header\n    return VALUE\n\n"
        "READER = old_reader\n"),
    "library/saving.py": (
        "import pickle\n\n"
        "class Pickler(pickle.Pickler):\n    def persistent_id(self, obj):\n        return None\n\n"
        "def save(obj, out):\n    Pickler(out).dump(obj)\n"),
    "library/sums.py": f"def first(values, weights):\n    total = 0\n{LOOP}    return total\n\n"
                       f"def second(values, weights):\n    total = 0\n{LOOP}    return total\n",
    "library/plugins.py": (
        "import library.core\n\n"
        "def run(name):\n    return getattr(library.core, name)()\n\n"
        "def quiet():\n    return 7\n"),
    "library/config/general.yaml": "used_key: 1\nspare_key: 2\n",
    "library/settings.py": 'def read(conf):\n    return conf["used_key"]\n',
    "test_library/test_core.py": (
        "from library.core import tested_only\n\ndef test_it():\n    assert tested_only() == 3\n"),
}
CONSUMER = {
    "scripts/run.py": (
        "import library\nfrom library.plugins import run\nfrom library.saving import save\n"
        "from library.sums import first, second\nfrom library.settings import read\n"
        'library.used_by_consumer()\nrun("by_name")\nsave(first, second)\nread({})\n'),
    "config/steps.yaml": "step: in_config\n",
}


def git(repo, *args):
    identity = ("-c", "user.name=Replay", "-c", "user.email=test@example.org")
    return subprocess.check_output(["git", "-C", repo, *identity, *args], text=True).strip()


def commit(repo, files, message="change", day="2026-01-01"):
    """Write `files` (None deletes one), commit, and move origin/main there."""
    for name, text in files.items():
        path = repo / name
        if text is None:
            path.unlink()
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
    git(repo, "add", "-A")
    subprocess.run(
        ["git", "-C", repo, "-c", "user.name=Replay", "-c", "user.email=test@example.org",
         "commit", "-q", "--allow-empty", "-m", message, "--date", f"{day}T12:00:00Z"],
        check=True, env={"PATH": "/usr/bin:/bin:/usr/local/bin", "HOME": "/nonexistent",
                         "GIT_COMMITTER_DATE": f"{day}T12:00:00Z"})
    head = git(repo, "rev-parse", "HEAD")
    git(repo, "update-ref", "refs/remotes/origin/main", head)
    return head


def build(root, absent=True):
    """{mind, library, consumer} under `root`. `absent` adds a repo with no checkout."""
    out = {name: root / folder for name, folder in
           (("mind", "PyAutoMind"), ("library", "library"), ("consumer", "consumer"))}
    for repo in out.values():
        repo.mkdir(parents=True)
        git(repo, "init", "-q", "-b", "main")
    names = ["library", "consumer", *(["elsewhere"] if absent else [])]
    manifest = "repos:\n" + "".join(
        f"  {n}:\n    github: example-org/{n}\n" + ("    package: library\n" if n == "library" else "")
        for n in names)
    commit(out["mind"], {"repos.yaml": manifest})
    commit(out["library"], FILES, "write the library")
    commit(out["library"], {}, "later", "2026-06-01")
    commit(out["consumer"], CONSUMER)
    return out


def inspect(space, area="library", **more):
    return evidence.inspect(space["mind"], "library", area, **more)


def named(report, name):
    """The one lead whose id ends with `name`."""
    (lead,) = [one for one in report["leads"] if one["id"].endswith(name)]
    return lead


def finding(lead, first, outcome="remove", **changes):
    """A complete assessment of one lead, ready to be made worse."""
    return {
        "subject": lead["id"], "outcome": outcome, "purpose": "It was written for a report.",
        "reason": "Nothing calls it.", "keep_case": "It is short.", "consequence": "An import fails.",
        "recovery": "Revert the commit.", "smallest_change": "Take the function out.",
        "origin": [first] if first else [], "answers": {c: "Looked, and it is not." for c in lead["cautions"]},
        "confidence": "high", "risk": "low", "benefit": "low",
        "effects": [{"kind": "maintenance", "claim": "One less function to keep working."}],
        "checks": ["Run the tests."], "unknowns": [], **changes}


def assessment(*findings):
    return {"reviewer": "A reviewer", "findings": list(findings)}
