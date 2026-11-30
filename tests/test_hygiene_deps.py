"""M5b (PyAutoBrain#782): the hygiene `deps` mode files one finding per stale cap.

The record is PyAutoDNA's published `caps.json` (`dna_caps/1`); every test
reads a saved one (or a stubbed fetch), never the network. Neutral names only.
"""

from __future__ import annotations

import datetime as dt
import io
import json
import subprocess
import sys
import urllib.error

import pytest
from _helpers import BRAIN_HOME, load_module, run_brain

deps = load_module("_hygiene_deps", "agents/conductors/hygiene/_hygiene_deps.py")
ledger = load_module("_hygiene_ledger", "board/_hygiene_ledger.py")

NOW = dt.datetime(2026, 11, 30, 12, 0, tzinfo=dt.timezone.utc)


def _row(repo, package, state, specifier="<=1.0", latest="2.0", **extra):
    return {"repo": repo, "file": "pyproject.toml", "package": package,
            "specifier": specifier, "latest": latest, "compatible_stable": latest,
            "state": state, **extra}


def _record(rows, *, date="2026-11-30T03:41:00Z", not_scanned=None):
    counts = {s: sum(r["state"] == s for r in rows)
              for s in ("stale", "current", "exempt", "error")}
    return {"schema": "dna_caps/1", "date": date, "python": "3.12",
            "sources": {"lib_a": "a" * 40, "lib_b": "b" * 40},
            "not_scanned": not_scanned if not_scanned is not None else [
                {"repo": "organ_c", "reason": "no pyproject.toml"}],
            "withheld": 0, "counts": counts, "rows": json.loads(json.dumps(rows))}


BASE_ROWS = [
    _row("lib_a", "alpha", "stale", specifier="==1.2.3", latest="1.4.0"),
    _row("lib_a", "beta", "current", specifier="<3", latest="2.5"),
    _row("lib_a", "gamma", "exempt", specifier="==0.9", latest="1.1",
         reason="doctrine (review by 2027-05-29; exemptions.yaml)"),
    _row("lib_b", "delta", "stale", specifier="<2.1.0,>=2.0.32", latest="2.1.9"),
]


def _save(tmp_path, record, name="caps.json"):
    path = tmp_path / name
    path.write_text(json.dumps(record))
    return str(path)


def _scan(tmp_path, record, now=NOW):
    return deps.row_for(tmp_path, caps_json=_save(tmp_path, record), now=now)


# --- findings ------------------------------------------------------------------

def test_a_stale_cap_is_one_finding_with_its_versions_as_evidence(tmp_path):
    row = _scan(tmp_path, _record(BASE_ROWS))
    assert row["mode"] == "deps" and row["kind"] == "finding"
    assert row["status"] == "finding" and row["count"] == 2
    by = {f["reference"]: f for f in row["findings"]}
    assert set(by) == {"alpha", "delta"}                 # exempt + current: none
    alpha = by["alpha"]
    assert (alpha["repo"], alpha["file"]) == ("lib_a", "pyproject.toml")
    assert ledger.finding_key("deps", alpha) == "deps:lib_a:pyproject.toml:alpha"
    assert ledger._evidence("deps", alpha) == {
        "specifier": "==1.2.3", "latest": "1.4.0", "compatible_stable": "1.4.0"}


def test_exempt_and_current_rows_are_never_filed(tmp_path):
    rows = [r for r in BASE_ROWS if r["state"] != "stale"]
    row = _scan(tmp_path, _record(rows))
    assert row["findings"] == [] and row["status"] == "clean"


def test_the_key_never_carries_a_version_number(tmp_path):
    before = _scan(tmp_path, _record(BASE_ROWS))
    moved = json.loads(json.dumps(BASE_ROWS))
    moved[0].update(specifier="==1.3.0", latest="1.5.2", compatible_stable="1.5.2")
    after = _scan(tmp_path, _record(moved))
    keys = sorted(ledger.finding_key("deps", f) for f in before["findings"])
    assert keys == sorted(ledger.finding_key("deps", f) for f in after["findings"])
    assert keys == ["deps:lib_a:pyproject.toml:alpha", "deps:lib_b:pyproject.toml:delta"]
    assert not any(ch.isdigit() for k in keys for ch in k.split(":", 3)[3])
    for version in ("1.2.3", "1.4.0", "2.1.9", "2.0.32"):
        assert all(version not in k for k in keys)


# --- partial, never clean --------------------------------------------------------

def test_a_missing_record_reads_partial(tmp_path):
    row = deps.row_for(tmp_path, caps_json=str(tmp_path / "absent.json"), now=NOW)
    assert row["status"] == "partial" and row["count"] == 0
    assert "NOT CHECKED" in row["summary"]


def test_an_unreachable_record_reads_partial(tmp_path, monkeypatch):
    monkeypatch.delenv(deps.CAPS_ENV, raising=False)
    monkeypatch.setattr(deps, "caps_url", lambda: ("https://pages.invalid/dna/caps.json", ""))

    def refused(req, timeout=None):
        raise urllib.error.URLError("connection refused")
    monkeypatch.setattr(deps.urllib.request, "urlopen", refused)
    row = deps.row_for(tmp_path, now=NOW)
    assert row["status"] == "partial" and "unreachable" in row["summary"]


def test_a_404_reads_partial_and_the_fetch_bypasses_the_cache(tmp_path, monkeypatch):
    monkeypatch.delenv(deps.CAPS_ENV, raising=False)
    url = "https://pages.invalid/dna/caps.json"
    monkeypatch.setattr(deps, "caps_url", lambda: (url, ""))
    seen = {}

    def not_found(req, timeout=None):
        seen.update(req.headers)
        raise urllib.error.HTTPError(url, 404, "Not Found", {}, io.BytesIO(b""))
    monkeypatch.setattr(deps.urllib.request, "urlopen", not_found)
    row = deps.row_for(tmp_path, now=NOW)
    assert row["status"] == "partial" and "(404)" in row["summary"]
    assert seen.get("Cache-control") == "no-cache" and seen.get("Pragma") == "no-cache"


def test_a_fetched_record_is_read_like_a_saved_one(tmp_path, monkeypatch):
    monkeypatch.delenv(deps.CAPS_ENV, raising=False)
    monkeypatch.setattr(deps, "caps_url", lambda: ("https://pages.invalid/dna/caps.json", ""))
    body = json.dumps(_record(BASE_ROWS)).encode()

    class Resp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False
    monkeypatch.setattr(deps.urllib.request, "urlopen", lambda req, timeout=None: Resp(body))
    row = deps.row_for(tmp_path, now=NOW)
    assert row["status"] == "finding" and row["count"] == 2


def test_the_url_is_the_dna_board_on_the_pages_base(monkeypatch):
    monkeypatch.setenv("BOARD_PAGES_BASE", "https://example.invalid")
    url, why = deps.caps_url()
    assert why == "" and url == "https://example.invalid/PyAutoDNA/caps.json"


@pytest.mark.parametrize("hours,status", [(35, "finding"), (37, "partial")])
def test_a_record_older_than_36_hours_reads_partial(tmp_path, hours, status):
    date = (NOW - dt.timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")
    row = _scan(tmp_path, _record(BASE_ROWS, date=date))
    assert row["status"] == status
    assert row["count"] == 2                              # findings still listed
    if status == "partial":
        assert "h old" in row["summary"]


def test_an_error_row_reads_partial(tmp_path):
    rows = [*BASE_ROWS, _row("lib_b", "epsilon", "error", latest="",
                             error="PyPI unreachable after one retry")]
    row = _scan(tmp_path, _record(rows))
    assert row["status"] == "partial" and row["count"] == 2
    assert any("epsilon" in e["error"] for e in row["parse_errors"])


def test_an_unexpected_not_scanned_repo_reads_partial(tmp_path):
    record = _record(BASE_ROWS, not_scanned=[
        {"repo": "organ_c", "reason": "no pyproject.toml"},
        {"repo": "lib_d", "reason": "same commit as another"}])
    row = _scan(tmp_path, record)
    assert row["status"] == "partial" and row["not_scanned"] == ["lib_d"]


def test_only_no_pyproject_not_scanned_entries_stay_complete(tmp_path):
    rows = [r for r in BASE_ROWS if r["state"] != "stale"]
    record = _record(rows, not_scanned=[
        {"repo": "organ_c", "reason": "no pyproject.toml"},
        {"repo": "organ_e", "reason": "no pyproject.toml"}])
    row = _scan(tmp_path, record)
    assert row["status"] == "clean" and "not_scanned" not in row


# --- the conductor and the ledger --------------------------------------------------

def test_the_conductor_routes_deps_through_the_helper(tmp_path):
    record = _record(BASE_ROWS, date=dt.datetime.now(dt.timezone.utc)
                     .strftime("%Y-%m-%dT%H:%M:%SZ"))
    caps = _save(tmp_path, record)
    root = tmp_path / "root"
    root.mkdir()
    # One declared checkout (its name read from the body map, never written
    # here), so the repo-array guard does not report the scan root empty.
    names = subprocess.run(
        [sys.executable, str(BRAIN_HOME / "agents/conductors/hygiene/_hygiene_repos.py"),
         "--category", "library"], capture_output=True, text=True, check=False).stdout.split()
    assert names, "body map returned no libraries"
    subprocess.run(["git", "init", "-q", str(root / names[0])], check=True)
    r = run_brain("hygiene", ["deps", "--json"], root, {"HYGIENE_DEPS_CAPS_JSON": caps})
    assert r.returncode == 0, r.stderr
    row = json.loads(r.stdout)["row"]
    assert row["kind"] == "finding" and row["status"] == "finding" and row["count"] == 2
    line = ledger.day_line([row], "2026-11-30", "abc")
    assert line["findings"]["deps"] == ["deps:lib_a:pyproject.toml:alpha",
                                        "deps:lib_b:pyproject.toml:delta"]
    assert line["unkeyed"] == []
    human = run_brain("hygiene", [], root, {"HYGIENE_DEPS_CAPS_JSON": str(tmp_path / "no.json")})
    assert any(ln.split()[:2] == ["deps", "partial"] for ln in human.stdout.splitlines())


def test_the_ledger_keys_deps_with_versions_as_evidence():
    assert "deps" in ledger.KEYED_MODES
    rows = [{"mode": "deps", "kind": "finding", "status": "finding", "count": 1,
             "findings": [{"repo": "lib_a", "file": "pyproject.toml", "reference": "alpha",
                           "specifier": "==1.2.3", "latest": "1.4.0",
                           "compatible_stable": "1.4.0"}]}]
    line = ledger.day_line(rows, "2026-11-30", "abc")
    key = "deps:lib_a:pyproject.toml:alpha"
    assert line["findings"]["deps"] == [key]
    assert line["evidence"][key] == {"specifier": "==1.2.3", "latest": "1.4.0",
                                     "compatible_stable": "1.4.0"}
    assert "deps" not in line["unkeyed"] and ledger.mode_complete(line, "deps")
    partial = [dict(rows[0], status="partial")]
    assert not ledger.mode_complete(ledger.day_line(partial, "2026-11-30", "abc"), "deps")


# --- review nits ------------------------------------------------------------------

def test_the_fetch_adds_a_cache_busting_query(tmp_path, monkeypatch):
    monkeypatch.delenv(deps.CAPS_ENV, raising=False)
    url = "https://pages.invalid/dna/caps.json"
    monkeypatch.setattr(deps, "caps_url", lambda: (url, ""))
    seen = []

    def not_found(req, timeout=None):
        seen.append(req.full_url)
        raise urllib.error.HTTPError(req.full_url, 404, "Not Found", {}, io.BytesIO(b""))
    monkeypatch.setattr(deps.urllib.request, "urlopen", not_found)
    deps.row_for(tmp_path, now=NOW)
    assert len(seen) == 1 and seen[0].startswith(url + "?ts=")
    assert seen[0].split("?ts=", 1)[1].isdigit()


@pytest.mark.parametrize("hours_ahead,status", [(0.5, "finding"), (2, "partial")])
def test_a_future_dated_record_reads_partial(tmp_path, hours_ahead, status):
    date = (NOW + dt.timedelta(hours=hours_ahead)).strftime("%Y-%m-%dT%H:%M:%SZ")
    row = _scan(tmp_path, _record(BASE_ROWS, date=date))
    assert row["status"] == status
    if status == "partial":
        assert "in the future" in row["summary"]


def test_the_summary_shows_withheld_without_making_it_partial(tmp_path):
    record = _record(BASE_ROWS)
    record["withheld"] = 8
    row = _scan(tmp_path, record)
    assert row["status"] == "finding"
    assert "8 withheld outside DNA's public allowlist" in row["summary"]


@pytest.mark.parametrize("bad", ["not-a-row",
                                 {"repo": "lib_a", "state": "stale", "specifier": "<1"},
                                 {"package": "zeta", "state": "stale", "specifier": "<1"}])
def test_an_unkeyable_row_reads_partial_and_is_never_keyed(tmp_path, bad):
    record = _record(BASE_ROWS)
    record["rows"].append(bad)
    row = _scan(tmp_path, record)
    assert row["status"] == "partial" and row["count"] == 2
    assert any("row 4" in e["error"] for e in row["parse_errors"])
    keys = [ledger.finding_key("deps", f) for f in row["findings"]]
    assert all("::" not in k and not k.endswith(":") for k in keys)


def test_two_stale_rows_for_one_package_merge_into_one_finding(tmp_path):
    rows = [*BASE_ROWS, _row("lib_a", "alpha", "stale", specifier="<1.3",
                             latest="1.4.0", markers=['sys_platform == "darwin"'])]
    row = _scan(tmp_path, _record(rows))
    alphas = [f for f in row["findings"] if f["reference"] == "alpha"]
    assert len(alphas) == 1 and row["count"] == 2
    assert alphas[0]["specifier"] == "==1.2.3; <1.3"


def test_a_record_of_another_schema_reads_partial(tmp_path):
    record = _record(BASE_ROWS)
    record["schema"] = "dna_caps/2"
    row = _scan(tmp_path, record)
    assert row["status"] == "partial" and row["count"] == 0
    assert "is not dna_caps/1" in row["summary"]


def test_dna_is_read_from_the_boards_mapping_only(tmp_path):
    policy = tmp_path / "policy.yaml"
    policy.write_text(
        "elsewhere:\n  dna: WrongRepo\n"
        "board:\n  heart_board: HeartRepo\n  other:\n    dna: AlsoWrong\n"
        "  boards:\n    brain: BrainRepo\n    dna: DnaRepo  # the genome board\n"
        "    gut: GutRepo\n")
    assert deps.dna_board(policy) == "DnaRepo"
    policy.write_text("elsewhere:\n  dna: WrongRepo\nboard:\n  boards:\n    brain: B\n")
    assert deps.dna_board(policy) is None
