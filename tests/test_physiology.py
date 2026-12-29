"""The Physiology registry (config/physiology.yaml), its sync and its listing.

Epic physiology-life, phase 2. The registry is the only place a process name
is typed; `bin/physiology_sync.py` renders it into generated blocks and
`--check` fails when one drifts. These tests are the phase's witness:

- `--check` exits 0 on the branch and 1 after a hand edit inside any block;
- `pyauto-brain physiology` lists the six processes and Autonomic (master
  orchestrator) with status;
- the names in the yaml equal the paired names in ORGANISM.md.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

BRAIN_HOME = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BRAIN_HOME / "bin"))
import physiology_sync  # noqa: E402

SYNC = BRAIN_HOME / "bin" / "physiology_sync.py"
ROUTER = BRAIN_HOME / "bin" / "pyauto-brain"

PAIRED = {
    "growth": "Growth (dev orchestrator)",
    "homeostasis": "Homeostasis (maintenance orchestrator)",
    "metabolism": "Metabolism (science orchestrator)",
    "adaptation": "Adaptation (experiment orchestrator)",
    "remodelling": "Remodelling (architecture orchestrator)",
    "digestion": "Digestion (software waste orchestrator)",
    "reflection": "Reflection (knowledge review orchestrator)",
    "autonomic": "Autonomic (master orchestrator)",
}


def _entries():
    return yaml.safe_load((BRAIN_HOME / "config" / "physiology.yaml")
                          .read_text(encoding="utf-8"))["physiology"]


def _copy_brain(tmp_path: Path) -> Path:
    """The registry and every sync target, copied into a scratch Brain."""
    brain = tmp_path / "brain"
    for rel in [physiology_sync.REGISTRY] + [t[0] for t in physiology_sync.TARGETS]:
        (brain / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(BRAIN_HOME / rel, brain / rel)
    return brain


def _sync(*args) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(SYNC), *args],
                          capture_output=True, text=True, timeout=60)


# --------------------------------------------------------------- registry ---

def test_registry_holds_seven_processes_and_autonomic_with_their_paired_names():
    entries = _entries()
    assert [e["name"] for e in entries] == list(PAIRED)
    assert {e["name"]: physiology_sync.label(e) for e in entries} == PAIRED
    kinds = {e["name"]: e["kind"] for e in entries}
    assert [n for n, k in kinds.items() if k == "supervisor"] == ["autonomic"]
    status = {e["name"]: e["status"] for e in entries}
    assert status == {"growth": "live", "homeostasis": "live", "metabolism": "planned",
                      "adaptation": "live", "remodelling": "live", "digestion": "building",
                      "reflection": "live", "autonomic": "building"}


def test_no_entry_merges_judge_unattended_and_only_live_processes_merge():
    for e in _entries():
        assert "judge" not in e["merge-tiers"]
        if e["merge-tiers"]:
            assert e["kind"] == "process" and e["status"] == "live"


def test_homeostasis_sources_are_the_maintenance_brief_sources():
    sys.path.insert(0, str(BRAIN_HOME / "agents" / "faculties" / "sizing"))
    sys.path.insert(0, str(BRAIN_HOME / "agents" / "conductors" / "batch"))
    import _brief
    homeostasis = next(e for e in _entries() if e["name"] == "homeostasis")
    assert tuple(homeostasis["sources"]) == _brief.MAINTENANCE_SOURCES
    assert homeostasis["goals-prefix"] == "maintenance:"


# ------------------------------------------------------------------ sync ---

def test_check_is_clean_on_the_branch():
    r = _sync("--check")
    assert r.returncode == 0, r.stderr
    assert "OK" in r.stdout


@pytest.mark.parametrize("target", [t[0] for t in physiology_sync.TARGETS],
                         ids=lambda p: str(p))
def test_a_hand_edit_inside_any_block_fails_check_and_write_restores_it(tmp_path, target):
    brain = _copy_brain(tmp_path)
    assert _sync("--check", "--brain", str(brain)).returncode == 0
    path = brain / target
    text = path.read_text(encoding="utf-8")
    edited = text.replace("Homeostasis (maintenance orchestrator)",
                          "Homeostasis (upkeep orchestrator)", 1)
    assert edited != text
    path.write_text(edited, encoding="utf-8")
    r = _sync("--check", "--brain", str(brain))
    assert r.returncode == 1
    assert f"DRIFT {target}" in r.stderr
    r = _sync("--write", "--brain", str(brain))
    assert r.returncode == 0, r.stderr
    assert path.read_text(encoding="utf-8") == text


def test_a_yaml_edit_without_write_is_drift(tmp_path):
    brain = _copy_brain(tmp_path)
    reg = brain / physiology_sync.REGISTRY
    reg.write_text(reg.read_text(encoding="utf-8")
                   .replace("descriptive: science orchestrator",
                            "descriptive: research orchestrator"), encoding="utf-8")
    r = _sync("--check", "--brain", str(brain))
    assert r.returncode == 1
    assert "DRIFT" in r.stderr


def test_a_missing_marker_pair_is_named(tmp_path):
    brain = _copy_brain(tmp_path)
    path = brain / "ORGANISM.md"
    path.write_text(path.read_text(encoding="utf-8")
                    .replace(physiology_sync.MD_END, ""), encoding="utf-8")
    r = _sync("--check", "--brain", str(brain))
    assert r.returncode == 1
    assert "ORGANISM.md: no single physiology_sync marker pair" in r.stderr


@pytest.mark.parametrize("edit, fault", [
    (("kind: supervisor", "kind: process"), "exactly one entry must be the supervisor"),
    (("status: planned", "status: someday"), "status must be one of"),
    (("merge-tiers: [notify, glance]", "merge-tiers: [notify, judge]"),
     "`judge` never merges unattended"),
    (("executor: campaign", "executor: cron"), "executor must be one of"),
    # A read-only review never merges, before or after it goes live.
    (("executor: review\n    merge-tiers: []", "executor: review\n    merge-tiers: [notify]"),
     "executor review is read-only and never merges"),
    (("status: live\n    sources: [reviews]\n    executor: review\n    merge-tiers: []",
      "status: building\n    sources: [reviews]\n    executor: review\n    merge-tiers: [glance]"),
     "executor review is read-only and never merges"),
    (("    code: \"\"\n", ""), "missing code"),
    (("    role: \"Will run science work.\"\n",
      "    role: \"Will run science work.\"\n    colour: red\n"), "unknown key colour"),
])
def test_an_invalid_registry_is_refused(tmp_path, edit, fault):
    brain = _copy_brain(tmp_path)
    reg = brain / physiology_sync.REGISTRY
    text = reg.read_text(encoding="utf-8")
    assert edit[0] in text
    reg.write_text(text.replace(edit[0], edit[1], 1), encoding="utf-8")
    r = _sync("--check", "--brain", str(brain))
    assert r.returncode == 1
    assert fault in r.stderr


# --------------------------------------------------- names agree with docs ---

def _physiology_section(text: str) -> str:
    start = text.index("## Physiology: processes and Life")
    end = text.index("\n## ", start + 1)
    return text[start:end]


def test_registry_names_equal_the_paired_names_in_organism_md():
    """Every `Name (… orchestrator)` pair in ORGANISM.md's Physiology section,
    the hand-written prose included, is a registry label, and every registry
    label appears there."""
    section = _physiology_section((BRAIN_HOME / "ORGANISM.md").read_text(encoding="utf-8"))
    found = set(re.findall(r"\b([A-Z][a-z]+ \([a-z ]+ orchestrator\))", section))
    assert found == set(PAIRED.values())


def test_every_paired_name_anywhere_in_the_brain_is_a_registry_label():
    """A paired name typed by hand outside the yaml (a board title, the help
    text, a docs heading, doctrine prose) must still be a registry label, so
    a rename in the yaml that misses one fails here, not on a page."""
    files = subprocess.run(["git", "-C", str(BRAIN_HOME), "ls-files"],
                           capture_output=True, text=True, timeout=60).stdout.split()
    pair = re.compile(r"\b([A-Z][a-z]+ \([a-z ]+ orchestrator\))")
    labels = set(PAIRED.values())
    stray = {}
    for rel in files:
        if rel.startswith("tests/") or not rel.endswith((".py", ".md", ".sh", ".yaml", ".yml", "pyauto-brain")):
            continue
        path = BRAIN_HOME / rel
        if not path.is_file():
            continue
        for found in pair.findall(path.read_text(encoding="utf-8", errors="replace")):
            if found not in labels:
                stray.setdefault(found, []).append(rel)
    assert stray == {}


def test_the_dashboard_labels_need_growth_and_homeostasis_live(tmp_path):
    brain = _copy_brain(tmp_path)
    reg = brain / physiology_sync.REGISTRY
    text = reg.read_text(encoding="utf-8")
    reg.write_text(text.replace("    status: live\n    sources: [census", "    status: planned\n    sources: [census", 1)
                   .replace("    merge-tiers: [notify, glance]\n    board: board/_homeostasis.py",
                            "    merge-tiers: []\n    board: board/_homeostasis.py", 1),
                   encoding="utf-8")
    r = _sync("--check", "--brain", str(brain))
    assert r.returncode == 1
    assert "`homeostasis` must be a live process" in r.stderr


def test_no_bare_life_identifier_in_the_new_code():
    """`life` matches `lifecycle` everywhere: in code it is only a registry
    value (a quoted key or a roster word), never an identifier."""
    for rel in ("bin/physiology_sync.py", "bin/physiology.py"):
        src = (BRAIN_HOME / rel).read_text(encoding="utf-8")
        assert not re.search(r"\blife\s*=|def life\b|\blife\(", src), rel


# --------------------------------------------------------------- listing ---

def test_listing_shows_each_paired_name_with_its_status():
    r = subprocess.run(["bash", str(ROUTER), "physiology"], capture_output=True,
                       text=True, timeout=60, env={**_env(), "PYAUTO_SKIP_BOOTSTRAP": "1"})
    assert r.returncode == 0, r.stderr
    for name, pair in PAIRED.items():
        line = next(ln for ln in r.stdout.splitlines() if pair in ln)
        status = next(e["status"] for e in _entries() if e["name"] == name)
        assert line.rstrip().endswith(status), line


def test_listing_json_is_the_registry_with_labels():
    r = subprocess.run(["bash", str(ROUTER), "physiology", "--json"], capture_output=True,
                       text=True, timeout=60, env={**_env(), "PYAUTO_SKIP_BOOTSTRAP": "1"})
    assert r.returncode == 0, r.stderr
    data = json.loads(r.stdout)
    assert [d["label"] for d in data] == list(PAIRED.values())
    assert data[0]["executor"] == "pr-worker"


def test_router_help_lists_physiology_as_a_surface_not_an_agent():
    r = subprocess.run(["bash", str(ROUTER), "help"], capture_output=True, text=True,
                       timeout=60, env=_env())
    assert r.returncode == 0
    assert "\n  physiology — " in r.stdout
    assert "\n    physiology " not in r.stdout  # never a 4-space agent roster row
    r = subprocess.run(["bash", str(ROUTER), "help", "physiology"], capture_output=True,
                       text=True, timeout=60, env=_env())
    assert r.returncode == 0 and "--json" in r.stdout


def test_router_roster_is_read_from_the_generated_block():
    script = (f'source "{ROUTER}"; echo "${{PHYSIOLOGY_ORDER[*]}}"; '
              'echo "${PHYSIOLOGY_LABEL[autonomic]}"')
    r = subprocess.run(["bash", "-c", script], capture_output=True, text=True,
                       timeout=60, env=_env())
    assert r.stdout.splitlines() == [" ".join(PAIRED), PAIRED["autonomic"]]


def _env():
    import os
    return {k: v for k, v in os.environ.items() if k != "CLAUDE_CODE_REMOTE"}
