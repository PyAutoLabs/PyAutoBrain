"""PyAutoBrain#758: a review-minute forecast beside the budget, the human's
development minutes on a shadow row, and `batch calibrate`.

The pilot's `review-minutes-planned` is the brief's `review-minutes:` budget,
a ceiling — comparing it with the actual minutes read 4-5x high. The forecast
is the summed per-task estimate of the tasks the shift dispatched; a shadow
row's baseline is the human's review AND development minutes.
"""

from __future__ import annotations

import json

import test_orchestrator_dispatch as d  # noqa: E402 — the 3b fixtures
import test_orchestrator_digest as t  # noqa: E402 — the 3d fixtures
from test_orchestrator_dispatch import _brief, _digest, orch  # noqa: E402
import _batch  # noqa: E402
import _sizing  # noqa: E402

BRIEF = {"review-minutes": {"value": "30"}, "token-budget": {"value": "100"}}
SHADOW_BRIEF = {**BRIEF, "shadow": {"value": "yes"}}


def _cells(row: str) -> dict:
    return dict(zip(_digest.PILOT_COLUMNS,
                    [c.strip() for c in row.strip().strip("|").split("|")]))


# --- the forecast -----------------------------------------------------------------

def test_pick_record_keeps_the_planners_estimate():
    member = {"path": "draft/x/a.md", "consequence": "glance", "review_minutes": 2}
    assert orch.pick_record(member, {})["review_minutes"] == 2
    assert "review_minutes" not in orch.pick_record({"path": "draft/x/b.md"}, {})


def test_forecast_sums_dispatched_picks_and_skips_proposals():
    counters = {"picks": {"a": {"review_minutes": 2}, "b": {"review_minutes": 9},
                          "c": {"review_minutes": 9, "proposed": True}}}
    assert _digest.review_forecast(counters) == 11
    assert _digest.review_forecast({"picks": {}}) == 0
    # A pick recorded before #758 has no estimate: unknowable, never partial.
    counters["picks"]["old"] = {"tier": "judge"}
    assert _digest.review_forecast(counters) == _digest.NOT_APPLICABLE


def test_forecast_and_dev_columns_sit_beside_their_pairs():
    cols = _digest.PILOT_COLUMNS
    assert cols.index("review-minutes-forecast") == cols.index("review-minutes-planned") + 1
    assert cols.index("dev-minutes-actual") == cols.index("review-minutes-actual") + 1
    assert _digest.PILOT_HEADER.count("|---") == len(cols)


def test_a_live_row_has_the_forecast_and_no_dev_minutes(tmp_path):
    counters = orch.read_counters(tmp_path)
    counters["picks"] = {"a": {"review_minutes": 2}, "b": {"review_minutes": 9}}
    got = _cells(_digest.pilot_row("s", BRIEF, counters))
    assert got["mode"] == "live"
    assert got["review-minutes-planned"] == "30" and got["review-minutes-forecast"] == "11"
    assert got["dev-minutes-actual"] == "-" and got["review-minutes-actual"] == "?"


def test_a_shadow_row_asks_the_human_for_dev_minutes(tmp_path):
    counters = orch.read_counters(tmp_path)
    counters["picks"] = {"a": {"review_minutes": 2, "proposed": True}}
    rec = _digest.pilot_record("s", SHADOW_BRIEF, counters)
    assert rec["review-minutes-forecast"] == "-" and rec["dev-minutes-actual"] is None
    got = _cells(_digest.pilot_md_row(rec))
    assert got["mode"] == "shadow"
    assert got["review-minutes-forecast"] == "-"
    assert got["dev-minutes-actual"] == "?" and got["merges"] == "?"


def test_an_old_pilot_record_still_renders(tmp_path):
    rec = _digest.pilot_record("s", BRIEF, orch.read_counters(tmp_path))
    for key in ("review-minutes-forecast", "dev-minutes-actual"):
        rec.pop(key)
    got = _cells(_digest.pilot_md_row(rec))
    assert len(got) == len(_digest.PILOT_COLUMNS)
    assert got["review-minutes-forecast"] == "-" and got["dev-minutes-actual"] == "-"


def test_a_live_digest_prints_the_forecast_after_the_budget(tmp_path):
    mind, brief, home = d._shift(tmp_path)
    d._tick(brief, mind, home, d.NOW, d.FakeClaude(), grace_s=3600)
    slot = orch.slot_dir(brief, home)
    counters = orch.read_counters(slot)
    assert counters["picks"] and all("review_minutes" in p for p in counters["picks"].values())
    want = sum(p["review_minutes"] for p in counters["picks"].values())
    text = _digest.build(_brief.parse(brief.read_text())["brief"], slot, counters,
                         health=t._health)
    planned = text.index("- review-minutes-planned: ")
    assert text.index(f"- review-minutes-forecast: {want}\n") > planned
    assert _digest.SHADOW_CHECKIN not in text
    # Not a required counter: the digest still validates without it.
    assert "review-minutes-forecast" not in _digest.COUNTERS


def test_a_shadow_digest_asks_for_dev_minutes_at_check_in(tmp_path):
    import test_orchestrator_shadow as s
    mind, brief, home = s._shadow(tmp_path)
    orch.tick(brief, mind, home=home, now=t.NOW, spawner=s.NoSpawn())
    slot = orch.slot_dir(brief, home)
    text = _digest.build(_brief.parse(brief.read_text())["brief"], slot,
                         orch.read_counters(slot), health=t._health)
    line = _digest.SHADOW_COUNTERS + " · review-minutes-planned: 45\n" + _digest.SHADOW_CHECKIN
    assert line in text
    assert "dev-minutes-actual" in _digest.SHADOW_CHECKIN
    assert "- review-minutes-forecast:" not in text


# --- batch calibrate ----------------------------------------------------------------

LIVE = """# Batch 2026-11-20 am
- review-minutes-actual: 6        # human
- brief:
  - review-minutes: 45

## Digest

### Brief work
- **Merged** — [A](https://github.com/o/r/pull/1)
  <sub>`a` · glance · small · r · merged</sub>
- **Needs you — not merged unattended** — [B](https://github.com/o/r/pull/2)
  <sub>`b` · glance · medium · r · awaiting /prm</sub>
- **Not started** — never
  <sub>`c` · judge · small · r · not started</sub>

### Backlog picks
- none

### Proof packets
- none

### Counters
- merges: 1
"""

MIXED = """# Batch 2026-11-21 am
- review-minutes-actual: 12
- brief:
  - review-minutes: 30

## Digest

### Brief work
- [Old one](https://x) (`d`; small · r) — https://github.com/o/r/pull/3 — merged — judge
- [Old two](https://x) (`e`; large · r) — https://github.com/o/r/pull/4 — awaiting /prm — glance

### Backlog picks
- none

### Counters
- review-minutes-planned: 30
- review-minutes-forecast: 11
"""

SHADOW = """# Batch 2026-11-22 am
- review-minutes-actual: 4
- brief:
  - review-minutes: 20
  - shadow: yes
"""

NOT_GIVEN = """# Batch 2026-08-31 pm
- review-minutes-planned: 117
- review-minutes-actual: (not given)
"""


def _mind(tmp_path):
    b = tmp_path / "batches"
    (b / "pilot").mkdir(parents=True)
    (b / "2026-11-20-am.md").write_text(LIVE)
    (b / "2026-11-21-am.md").write_text(MIXED)
    (b / "2026-11-22-am.md").write_text(SHADOW)
    (b / "2026-08-31-pm.md").write_text(NOT_GIVEN)
    (b / "AGENTS.md").write_text("- review-minutes-actual: 99\n")
    (b / "pilot" / "pilot.md").write_text("- review-minutes-actual: 99\n")
    return tmp_path


def test_calibrate_reads_every_record_with_a_numeric_actual(tmp_path):
    rep = _batch.calibrate(_mind(tmp_path))
    rows = {r["slot"]: r for r in rep["records"]}
    assert sorted(rows) == ["2026-11-20-am", "2026-11-21-am", "2026-11-22-am"]
    live = rows["2026-11-20-am"]
    # Recovered from the digest's tiers: two glance tasks ran, one never started.
    assert live["forecast_source"] == "recovered" and live["dispatched"] == 2
    assert live["forecast"] == 2 * _sizing.REVIEW_MINUTES_SEED["glance"]
    assert live["budget"] == 45 and live["prs"] == 2 and live["pr_tiers"] == {"glance": 2}
    assert live["ratio_budget"] == round(6 / 45, 2)
    # A digest that carries the counter is read, not recovered.
    mixed = rows["2026-11-21-am"]
    assert (mixed["forecast"], mixed["forecast_source"]) == (11, "digest")
    assert mixed["pr_tiers"] == {"judge": 1, "glance": 1}
    shadow = rows["2026-11-22-am"]
    assert shadow["mode"] == "shadow" and shadow["forecast"] is None
    # Minutes per PR only from single-tier shifts; the mixed one is named.
    assert rep["per_tier"]["glance"]["pooled_minutes_per_pr"] == 3.0
    assert rep["per_tier"]["judge"]["prs"] == 0
    assert rep["mixed_tier_shifts"] == ["2026-11-21-am"]
    assert rep["median"]["actual_over_forecast_live_with_work"] == round((1.5 + round(12 / 11, 2)) / 2, 2)


def test_calibrate_text_says_where_tiers_cannot_be_split(tmp_path, capsys):
    assert _batch.main(["calibrate", "--mind", str(_mind(tmp_path))]) == _batch.RC_OK
    out = capsys.readouterr().out
    assert "3 record(s) with a numeric review-minutes-actual" in out
    assert "judge   cannot be counted: no live shift whose PRs are all judge" in out
    assert "mixed-tier shifts, not split: 2026-11-21-am" in out
    assert "2026-11-22-am    shadow" in out


def test_calibrate_json(tmp_path, capsys):
    assert _batch.main(["calibrate", "--mind", str(_mind(tmp_path)), "--json"]) == _batch.RC_OK
    rep = json.loads(capsys.readouterr().out)
    assert rep["n"] == 3 and rep["n_live"] == 2 and rep["n_live_with_work"] == 2
    assert rep["total"]["actual"] == 22


def test_calibrate_without_batches_is_no_mind(tmp_path):
    assert _batch.main(["calibrate", "--mind", str(tmp_path)]) == _batch.RC_NO_MIND
