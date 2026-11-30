"""The maintenance writer never reuses another key's filename (PyAutoBrain#785).

Witness: a finding whose `maint_<slug>.md` name is already taken in
`complete/`, `active/` or another `draft/` folder by a file a DIFFERENT key
owns (or no readable key) is filed under the hashed name
`maint_<slug>_<sha1(key)[:8]>.md`; a name its own key owns, or a free name,
keeps the plain form. Placeholder repos only — no real Mind.
"""

from __future__ import annotations

import datetime as dt
import hashlib
from pathlib import Path

import pytest

from _shift_fixtures import _batch  # noqa: E402,F401  (puts the batch modules on sys.path)
import _maintain  # noqa: E402
import _maintain_write as W  # noqa: E402

NOW = dt.datetime(2026, 11, 27, 15, 0, tzinfo=dt.timezone.utc)
TODAY = NOW.date().isoformat()
OK = {"ok": True, "stale": False, "partial": False, "source": "fixture", "age_hours": 1.0}
KEY = "no_run:ws_alpha/imaging/slow_one"
OTHER = "no_run:ws_alpha/imaging/slow-one"   # a different key, the same slug


@pytest.fixture(autouse=True)
def _no_published_ledger(monkeypatch):
    monkeypatch.setattr(_maintain, "ledger_url", lambda: (None, "tests: no ledger URL"))


def _f(key=KEY):
    return _maintain.Finding(
        key=key, source="census", repo="ws_alpha", paths=["scripts/x.py", "no_run.yaml"],
        summary=f"SLOW since 2026-07-30: {key}",
        witness="the entry is gone from the repo's no_run.yaml", tier_floor="judge",
        lane="local-dev", evidence={"repo": "ws_alpha", "marker": "SLOW"})


@pytest.fixture
def mind(tmp_path):
    m = tmp_path / "mind"
    for d in ("draft", "active"):
        (m / d).mkdir(parents=True)
    (m / "queue.md").write_text("# Queue\n\n## Live\n", encoding="utf-8")
    return m


def _owned_by(key: str) -> str:
    """A generated prompt (or a record folding one) that `key` owns."""
    return (f"# Old task\n\nSource-key: {key}\n\nBody.\n\n"
            f"{W.KEY_MARK.format(key)}\n")


def _plain(mind) -> str:
    rel = W.classify(_f(), OK, mind, TODAY)["rel"]
    assert W.slug(KEY) == W.slug(OTHER) and rel.endswith(f"/maint_{W.slug(KEY)}.md")
    return rel


def _hashed(rel: str) -> str:
    return rel[:-3] + "_" + hashlib.sha1(KEY.encode()).hexdigest()[:8] + ".md"


def _put(mind: Path, rel: str, text: str) -> Path:
    p = mind / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


def test_no_collision_keeps_the_plain_name(mind):
    rel = _plain(mind)
    assert "_" + hashlib.sha1(KEY.encode()).hexdigest()[:8] not in rel


def test_a_complete_record_of_another_key_takes_the_hashed_name(mind):
    rel = _plain(mind)
    _put(mind, f"complete/2026/10/{Path(rel).name}", _owned_by(OTHER))
    assert W.classify(_f(), OK, mind, TODAY)["rel"] == _hashed(rel)


def test_an_active_prompt_of_another_key_takes_the_hashed_name(mind):
    rel = _plain(mind)
    _put(mind, f"active/{Path(rel).name}", _owned_by(OTHER))
    assert W.classify(_f(), OK, mind, TODAY)["rel"] == _hashed(rel)


def test_a_draft_of_another_key_in_another_folder_takes_the_hashed_name(mind):
    rel = _plain(mind)
    _put(mind, f"draft/feature/other_target/{Path(rel).name}", _owned_by(OTHER))
    assert W.classify(_f(), OK, mind, TODAY)["rel"] == _hashed(rel)


def test_a_file_with_no_readable_key_counts_as_another_owner(mind):
    rel = _plain(mind)
    _put(mind, f"complete/2026/10/{Path(rel).name}", "# A hand-written record\n")
    assert W.classify(_f(), OK, mind, TODAY)["rel"] == _hashed(rel)


def test_a_record_its_own_key_owns_keeps_the_plain_name(mind):
    rel = _plain(mind)
    _put(mind, f"complete/2026/10/{Path(rel).name}",
         "Closed unfixed.\n\n## Original prompt\n\n" + _owned_by(KEY))
    assert W.classify(_f(), OK, mind, TODAY)["rel"] == rel


def test_filing_end_to_end_never_lands_on_a_finished_record(mind):
    rel = _plain(mind)
    rec = _put(mind, f"complete/2026/10/{Path(rel).name}", _owned_by(OTHER))
    before = rec.read_text()
    res = W.file_findings([_f()], {"census": OK}, mind, cap=3,
                          state_path=mind.parent / "home" / W.STATE_NAME, now=NOW)
    assert [r["path"] for r in res["filed"]] == [_hashed(rel)]
    assert (mind / _hashed(rel)).is_file() and rec.read_text() == before
