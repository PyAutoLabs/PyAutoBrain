"""Drafted `expected-effects:` lines (ruling R8, epic shift-reliability, 4a).

`batch brief --new` drafts one `expected-effects:` line per named member that
merges into a library, each carrying the draft marker, and none for a
workspace-only member. The leg-4 matcher refuses a line that still carries
the marker and accepts it once the human removes it. Fictional repos only:
the library set is patched to a synthetic name.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from _shift_fixtures import _batch  # noqa: E402
from test_batch_brief_goals import _mind  # noqa: E402
_brief = _batch._brief

ISSUE = "https://github.com/example-org/PyAutoMind/issues/1"
MARK = _brief.EXPECTED_EFFECTS_DRAFT_MARKER
LIB_TASK = "draft/feature/x/widget_lib_speedup.md"
WS_TASK = "draft/feature/x/widget_examples_refresh.md"


@pytest.fixture(autouse=True)
def _synthetic_libraries(monkeypatch):
    monkeypatch.setattr(_batch, "LIBRARY_REPOS", {"examplelib", "otherlib"})


def _records() -> list[dict]:
    return [
        {"path": LIB_TASK, "declared_repos": ["examplelib", "example_workspace"],
         "repos": ["examplelib"], "witness": "pytest tests/ in examplelib passes"},
        {"path": WS_TASK, "declared_repos": ["example_workspace"],
         "repos": ["example_workspace"], "witness": "the example script runs"},
    ]


def _fates(*paths) -> list[dict]:
    return [{"rank": i + 1, "ref": p, "path": p, "taken": True, "epic_ledger": False,
             "why": _batch.FATE_TAKEN, "fix": ""} for i, p in enumerate(paths)]


def _new(tmp_path, *paths) -> str:
    return _batch.new_brief(_mind(tmp_path), "2026-12-07-pm", "2099-01-01T12:00Z",
                            issue=ISSUE, fates=_fates(*paths), records=_records())


def test_brief_new_drafts_a_marked_line_per_library_member_and_none_for_workspace_only(tmp_path):
    text = _new(tmp_path, LIB_TASK, WS_TASK)
    top = _brief.parse(text)["top"]
    effects = _brief.expected_effects(top)
    assert [e["member"] for e in effects] == ["widget_lib_speedup"]
    (line,) = effects
    assert line["draft"] and MARK in line["text"]
    assert "examplelib" in line["text"] and "example_workspace" not in line["text"]
    assert "pytest tests/ in examplelib passes" in line["text"]
    # It is a top-level key beside heart-ack:, before brief:.
    assert text.index("- expected-effects:") < text.index("- brief:")


def test_brief_new_writes_no_expected_effects_for_workspace_only_members(tmp_path):
    text = _new(tmp_path, WS_TASK)
    assert "expected-effects" not in text
    assert _brief.expected_effects(_brief.parse(text)["top"]) == []


def test_leg4_refuses_a_drafted_line_and_accepts_it_once_the_human_removes_the_marker(tmp_path):
    text = _new(tmp_path, LIB_TASK)
    drafted = _brief.leg4_licence(_brief.parse(text)["top"], LIB_TASK)
    assert not drafted["ok"]
    assert drafted["lines"] == [] and len(drafted["refused"]) == 1
    assert "not a licence" in drafted["why"]

    confirmed = text.replace(f" {MARK}", "")
    assert MARK not in confirmed
    res = _brief.leg4_licence(_brief.parse(confirmed)["top"], "widget-lib-speedup")
    assert res["ok"] and res["refused"] == []
    assert res["lines"][0].startswith("widget_lib_speedup: merges into examplelib")


def test_leg4_with_no_line_for_the_member_refuses():
    top = _brief.parse("- review-at: 2099-01-01T12:00Z\n- expected-effects:\n"
                       "  - other_task: merges into otherlib\n")["top"]
    res = _brief.leg4_licence(top, "widget_lib_speedup")
    assert not res["ok"] and res["lines"] == [] and res["refused"] == []
    assert _brief.leg4_licence(top, "other_task")["ok"]


def test_marker_is_found_whatever_its_case():
    assert _brief.is_drafted("t: [DRAFT] merges into examplelib")
    assert not _brief.is_drafted("t: merges into examplelib (drafted earlier)")


def test_check_warns_on_a_drafted_line_and_not_once_confirmed(tmp_path):
    text = _new(tmp_path, LIB_TASK)
    top = _brief.parse(text)["top"]
    (warning,) = _brief.drafted_effects_warnings(top)
    assert "widget_lib_speedup" in warning and MARK in warning
    assert _brief.drafted_effects_warnings(
        _brief.parse(text.replace(f" {MARK}", ""))["top"]) == []


def test_brief_leg4_cli_exits_1_on_a_draft_and_0_once_confirmed(tmp_path, capsys):
    rec = tmp_path / "2026-12-07-pm.md"
    text = _new(tmp_path, LIB_TASK)
    rec.write_text(text)
    assert _batch.main(["brief", "--leg4", "widget_lib_speedup",
                        "--record", str(rec)]) == _batch.RC_FINDINGS
    assert "refused (drafted)" in capsys.readouterr().out
    rec.write_text(text.replace(f" {MARK}", ""))
    assert _batch.main(["brief", "--leg4", "widget_lib_speedup",
                        "--record", str(rec)]) == 0
    assert "licence: widget_lib_speedup" in capsys.readouterr().out
    assert _batch.main(["brief", "--leg4", "widget_lib_speedup"]) == _batch.RC_USAGE
