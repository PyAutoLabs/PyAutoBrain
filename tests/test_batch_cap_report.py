"""PyAutoBrain#854: `batch calibrate`'s cap report — the maintenance cap each
tier's measured review time would support. Report only: no cap changes.

A shift's measured minutes are split across tiers in proportion to its seed
forecast (`forecast_by_tier`), so the per-tier minutes are apportioned.
"""

from __future__ import annotations

import json

import _batch  # noqa: E402
import _brief  # noqa: E402

HEADER = ("maintenance caps the last five reviewed shifts support (report only; "
          "changing a cap is the human's dated ruling)")


def _record(slot: str, actual: str, budget: int, entries: str, counters: str = "") -> str:
    return f"""# Batch {slot}
- review-minutes-actual: {actual}
- brief:
  - review-minutes: {budget}

## Digest

### Brief work
{entries}
### Backlog picks
- none

### Counters
- merges: 1
{counters}"""


def _entry(slug: str, n: int, tier: str, size: str = "small") -> str:
    return (f"- **Merged** — [{slug}](https://github.com/o/r/pull/{n})\n"
            f"  <sub>`{slug}` · {tier} · {size} · r · merged</sub>\n")


GLANCE_ONLY = _record("2026-12-01-pm", "4", 40, _entry("a", 1, "glance") + _entry("b", 2, "glance"))
# glance 2 + judge 9 + notify 0 = an 11-minute seed split; the digest says 15.
MIXED = _record("2026-12-02-pm", "22", 50,
                _entry("c", 3, "glance") + _entry("d", 4, "judge") + _entry("e", 5, "notify"),
                "- review-minutes-forecast: 15\n")
NO_ACTUAL = "# Batch 2026-12-03-pm\n- review-minutes-actual: (not given)\n"
OLDER_NO_ACTUAL = "# Batch 2026-11-01-pm\n- review-minutes-actual:\n"


def _mind(tmp_path, *records):
    b = tmp_path / "batches"
    b.mkdir(parents=True)
    for name, text in records:
        (b / f"{name}.md").write_text(text)
    return tmp_path


def _full(tmp_path):
    return _mind(tmp_path, ("2026-12-01-pm", GLANCE_ONLY), ("2026-12-02-pm", MIXED),
                 ("2026-12-03-pm", NO_ACTUAL), ("2026-11-01-pm", OLDER_NO_ACTUAL))


def test_calibration_record_splits_the_seed_forecast_by_tier(tmp_path):
    row = _batch.calibration_record(tmp_path / "2026-12-02-pm.md", MIXED)
    assert row["forecast_by_tier"] == {"glance": 2, "judge": 9, "notify": 0}
    assert (row["forecast"], row["forecast_source"]) == (15, "digest")


def test_mixed_record_is_apportioned_by_its_seed_split(tmp_path):
    cr = _batch.calibrate(_full(tmp_path))["cap_report"]
    assert cr["window"] == ["2026-12-01-pm", "2026-12-02-pm"] and cr["budget"] == 45.0
    g, j, n = (cr["tiers"][t] for t in ("glance", "judge", "notify"))
    # glance: all 4 min of the glance-only shift + 22 * 2/11 of the mixed one.
    assert (g["tasks"], g["prs"], g["forecast_minutes"], g["apportioned_minutes"]) == (3, 3, 6, 8.0)
    assert g["minutes_per_task"] == 2.67
    assert (g["supported_cap_measured"], g["supported_cap_seed"]) == (16, 22)  # floors
    assert (j["apportioned_minutes"], j["minutes_per_task"]) == (18.0, 18.0)
    assert (j["supported_cap_measured"], j["supported_cap_seed"]) == (2, 5)
    assert j["current_cap"] == _brief.MAINTENANCE_DEFAULT_CAPS["judge"]
    # notify's seed is 0: no review time apportioned, no cap computed.
    assert (n["tasks"], n["apportioned_minutes"], n["minutes_per_task"]) == (1, 0.0, 0.0)
    assert n["supported_cap_measured"] is None and n["supported_cap_seed"] is None
    assert cr["forecast_counter_mismatch"] == [("2026-12-02-pm", 15, 11)]


def test_single_tier_record_gets_all_its_minutes(tmp_path):
    rows = [_batch.calibration_record(tmp_path / "2026-12-01-pm.md", GLANCE_ONLY)]
    cr = _batch.cap_report(rows)
    g = cr["tiers"]["glance"]
    assert (g["apportioned_minutes"], g["minutes_per_task"]) == (4.0, 2.0)
    assert (g["supported_cap_measured"], g["supported_cap_seed"]) == (20, 20)
    assert cr["tiers"]["judge"]["tasks"] == 0


def test_records_without_an_actual_in_the_window_are_listed(tmp_path):
    cr = _batch.calibrate(_full(tmp_path))["cap_report"]
    # 2026-11-01-pm predates the window's oldest slot and is not named.
    assert cr["skipped_no_actual"] == ["2026-12-03-pm"]


def test_a_zero_seed_shift_is_skipped_and_named(tmp_path):
    notify_only = _record("2026-12-04-pm", "3", 40, _entry("f", 6, "notify"))
    rows = [_batch.calibration_record(tmp_path / "2026-12-01-pm.md", GLANCE_ONLY),
            _batch.calibration_record(tmp_path / "2026-12-04-pm.md", notify_only)]
    cr = _batch.cap_report(rows)
    assert cr["skipped_zero_forecast"] == ["2026-12-04-pm"]
    assert cr["tiers"]["notify"]["tasks"] == 0


def test_the_window_is_the_last_n_live_shifts_with_work(tmp_path):
    rows = [_batch.calibration_record(tmp_path / "2026-12-01-pm.md", GLANCE_ONLY),
            _batch.calibration_record(tmp_path / "2026-12-02-pm.md", MIXED)]
    assert _batch.cap_report(rows, n=1)["window"] == ["2026-12-02-pm"]


def test_text_block_is_appended_after_the_existing_report(tmp_path, capsys):
    mind = _full(tmp_path)
    rep = _batch.calibrate(mind)
    old = _batch.calibrate_lines({k: v for k, v in rep.items() if k != "cap_report"})
    new = _batch.calibrate_lines(rep)
    assert new[:len(old)] == old and new[len(old) + 1] == HEADER
    assert _batch.main(["calibrate", "--mind", str(mind)]) == _batch.RC_OK
    out = capsys.readouterr().out
    assert "apportioned, not measured per tier" in out
    assert ("  glance  3 task(s), 3 PR(s): forecast 6 min, apportioned 8.0 min, 2.67 "
            "min/task; supported cap measured 16, by seed 22 (current cap 5)") in out
    assert "notify  1 task(s)" in out and "unbounded by review time (seed 0)" in out
    assert "skipped: no review-minutes-actual — 2026-12-03-pm" in out


def test_a_tier_without_tasks_gets_no_number(tmp_path, capsys):
    mind = _mind(tmp_path, ("2026-12-01-pm", GLANCE_ONLY))
    assert _batch.main(["calibrate", "--mind", str(mind)]) == _batch.RC_OK
    out = capsys.readouterr().out
    assert "  judge   no judge task in the window\n" in out
    assert "  notify  no notify task in the window\n" in out


def test_json_carries_the_cap_report(tmp_path, capsys):
    assert _batch.main(["calibrate", "--mind", str(_full(tmp_path)), "--json"]) == _batch.RC_OK
    cr = json.loads(capsys.readouterr().out)["cap_report"]
    assert cr["tiers"]["judge"]["supported_cap_measured"] == 2
