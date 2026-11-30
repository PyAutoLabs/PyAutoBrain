"""M7d (PyAutoBrain#784): the maintenance `noise` source.

Witness: fixture boards only (placeholder repo and package names, rows shaped
like Heart's `performance.noise` block, M7c). One judge finding per noise key,
Heart's key verbatim; a first-party module maps to its file and a third-party
one has no path, the first test that triggered it in the evidence; a repo
Heart lists as missing files and closes nothing while the others still file;
a repo with more keys than the block shows never closes a key below the cut;
a board with no block is a partial read; a monitoring `cli_noise` row is never
a generic finding; the writer's re-check, action and witness; the brief's
third-party line.
"""

from __future__ import annotations

import copy
import datetime as dt
import io
import json
from contextlib import redirect_stderr, redirect_stdout

import pytest

from _shift_fixtures import _batch  # noqa: F401 — puts the batch package on sys.path
import _maintain  # noqa: E402
import _maintain_write as W  # noqa: E402

NOW = dt.datetime(2026, 11, 27, 15, 0, tzinfo=dt.timezone.utc)
TS = "2026-11-27T14:00:00+00:00"
H = dt.timedelta(hours=1)
OK = {"ok": True, "stale": False, "partial": False, "source": "fixture", "age_hours": 1.0}
SLOT = "2026-11-28-am"
REVIEW_AT = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=1)).strftime("%Y-%m-%dT%H:%MZ")

K_ENRICH = ("noise:libalpha:log.WARNING:pkgalpha.results.enrich:enrich x: <hash>: fn "
            "returned a float; return a dict, list, str, bytes, a path or None.")
K_FORK = ("noise:libalpha:DeprecationWarning:multiprocessing.popen_fork:This process "
          "(pid=<n>) is multi-threaded, use of fork() may lead to deadlocks in the child.")
K_TOP = "noise:libalpha:UserWarning:pkgalpha:top-level package warning <n>"
K_TEST = ("noise:libalpha:FutureWarning:test_pkgalpha.non_linear.test_fitness:"
          "Fitness(use_jax_jit=...) is deprecated")
K_GAMMA = "noise:libgamma:UserWarning:pkggamma.plot.mle:Data has no positive values"
K_BETA = "noise:libbeta:UserWarning:pkgbeta.grid:an old warning"


def _row(key, repo, warncls, module, msg, origin, count, nodeid):
    return {"repo": repo, "key": key, "warncls": warncls, "module": module, "msg": msg,
            "origin": origin, "kind": "log" if warncls.startswith("log.") else "warning",
            "count": count, "by_leg": {"unit/3.12": count // 3, "unit/3.13": count - count // 3},
            "first_nodeid": nodeid}


def _block(rows=None, missing=("libbeta",), alpha_distinct=4, gamma=True):
    """A `performance.noise` block shaped like Heart's `_noise_block` (M7c)."""
    rows = rows if rows is not None else [
        _row(K_FORK, "libalpha", "DeprecationWarning", "multiprocessing.popen_fork",
             K_FORK.split(":", 4)[4], "third_party", 978,
             "test_pkgalpha/mcp/test_mcp_tools.py::test_list_searches"),
        _row(K_ENRICH, "libalpha", "log.WARNING", "pkgalpha.results.enrich",
             K_ENRICH.split(":", 4)[4], "first_party", 300,
             "test_pkgalpha/results/test_enrich.py::test_declined"),
        _row(K_TOP, "libalpha", "UserWarning", "pkgalpha", "top-level package warning <n>",
             "first_party", 20, "test_pkgalpha/test_top.py::test_a"),
        _row(K_TEST, "libalpha", "FutureWarning", "test_pkgalpha.non_linear.test_fitness",
             "Fitness(use_jax_jit=...) is deprecated", "first_party", 66,
             "test_pkgalpha/non_linear/test_fitness.py::test_jit"),
    ] + ([_row(K_GAMMA, "libgamma", "UserWarning", "pkggamma.plot.mle",
               "Data has no positive values", "first_party", 147,
               "test_pkggamma/plot/test_mle.py::test_log")] if gamma else [])
    repos = {"libalpha": {"total": 1364, "distinct": alpha_distinct, "first_party": 386,
                          "third_party": 978,
                          "shown": sum(r["repo"] == "libalpha" for r in rows),
                          "run_urls": ["https://example.invalid/runs/555"]}}
    if gamma:
        repos["libgamma"] = {"total": 147, "distinct": 1, "first_party": 147,
                             "third_party": 0, "shown": 1, "run_urls": []}
    return {"schema": 1, "observed_at": TS, "top_n": 10, "rows": rows, "repos": repos,
            "totals": {"repos": len(repos), "keys": sum(r["distinct"] for r in repos.values()),
                       "count": 0},
            "coverage": {"repos_read": sorted(repos),
                         "repos_missing": [{"repo": m, "reason": "no cli_noise.json in the "
                                            "artifact (it predates the M7a recorder)"}
                                           for m in missing],
                         "legs_missing": [], "errors": []}}


def _board(block=None, monitoring=()):
    perf = {} if block is False else {"noise": block if block is not None else _block()}
    return {"ts": TS, "performance": perf, "monitoring": {"findings": list(monitoring)}}


def _read(board):
    return _maintain.noise_read(dict(OK, data=board))


def _at(mind, findings, now, reads, cap=10, **kw):
    return W.file_findings(findings, reads, mind, cap=cap,
                           state_path=mind.parent / "home" / W.STATE_NAME, now=now, **kw)


@pytest.fixture
def plain_mind(tmp_path):
    m = tmp_path / "mind"
    for d in ("draft", "active"):
        (m / d).mkdir(parents=True, exist_ok=True)
    (m / "queue.md").write_text("# Queue\n\n## Live\n", encoding="utf-8")
    return m


@pytest.fixture(autouse=True)
def _hermetic(monkeypatch):
    """Never the network, and never a local checkout deciding a path."""
    monkeypatch.setattr(_maintain, "ledger_url", lambda: (None, "tests: no ledger URL"))
    monkeypatch.setattr(_maintain, "noise_checkouts", lambda: {}, raising=False)
    monkeypatch.setattr(_maintain, "noise_packages", lambda: {}, raising=False)


# --- findings ----------------------------------------------------------------------

def test_m7d_noise_is_a_source_after_timing():
    assert _maintain.SOURCES.index("noise") == _maintain.SOURCES.index("timing") + 1
    import _brief
    assert "noise" in _brief.MAINTENANCE_SOURCES


def test_m7d_one_judge_finding_per_key_with_paths_and_evidence():
    fs = {f.key: f for f in _maintain.noise_findings(_board())}
    assert set(fs) == {K_FORK, K_ENRICH, K_TOP, K_TEST, K_GAMMA}
    assert all(f.source == "noise" and f.tier_floor == "judge" and f.lane == "local-dev"
               and f.witness == _maintain.NOISE_WITNESS for f in fs.values())
    # first party: the module's file, repo-relative
    assert fs[K_ENRICH].paths == ["pkgalpha/results/enrich.py"]
    assert fs[K_TOP].paths == ["pkgalpha/__init__.py"]
    assert fs[K_TEST].paths == ["test_pkgalpha/non_linear/test_fitness.py"]
    assert fs[K_GAMMA].repo == "libgamma" and fs[K_GAMMA].paths == ["pkggamma/plot/mle.py"]
    # third party: no path; the first test that triggered it is the call site
    fork = fs[K_FORK]
    assert fork.paths == []
    ev = fork.evidence
    assert ev["origin"] == "third_party"
    assert ev["first_nodeid"] == "test_pkgalpha/mcp/test_mcp_tools.py::test_list_searches"
    assert ev["count"] == 978 and ev["legs"] == {"unit/3.12": 326, "unit/3.13": 652}
    assert ev["msg"].startswith("This process (pid=<n>)") and ev["action"] == _maintain.NOISE_ACTION
    assert "third-party" in fork.summary and "978 records" in fork.summary
    assert fs[K_ENRICH].evidence["origin"] == "first_party"
    # stable: two reads give the same keys
    assert [f.key for f in _maintain.noise_findings(_board())] == \
        [f.key for f in _maintain.noise_findings(copy.deepcopy(_board()))]


def test_m7d_a_local_checkout_tells_a_package_from_a_module(tmp_path):
    co = tmp_path / "libalpha"
    (co / "pkgalpha" / "results" / "enrich").mkdir(parents=True)
    (co / "pkgalpha" / "results" / "enrich" / "__init__.py").write_text("")
    fs = {f.key: f for f in _maintain.noise_findings(_board(), {"LibAlpha": co})}
    assert fs[K_ENRICH].paths == ["pkgalpha/results/enrich/__init__.py"]
    assert _maintain.noise_module_path("<frozen importlib._bootstrap>", "third_party") == ""
    # a first-party module of another library: its path is relative to that library
    fs = {f.key: f for f in _maintain.noise_findings(_board(), packages={"pkgalpha": "libdelta"})}
    assert fs[K_ENRICH].repo == "libalpha" and fs[K_ENRICH].paths == ["pkgalpha/results/enrich.py"]
    assert fs[K_ENRICH].evidence["path_repo"] == "libdelta"
    assert "path_repo" not in fs[K_GAMMA].evidence and "path_repo" not in fs[K_FORK].evidence
    assert _maintain.noise_module_path("<script>", "first_party", "scripts/a.py") == "scripts/a.py"


# --- honest reads, per repo ---------------------------------------------------------

def test_m7d_a_missing_repo_files_and_closes_nothing_while_others_file(plain_mind):
    # An earlier run filed every key, libbeta's included (it was covered then).
    then = _block(rows=_block()["rows"] + [_row(K_BETA, "libbeta", "UserWarning",
                                                "pkgbeta.grid", "an old warning",
                                                "first_party", 5, "t.py::t")],
                  missing=())
    then["coverage"]["repos_read"].append("libbeta")
    then["repos"]["libbeta"] = {"distinct": 1, "shown": 1}
    first = _maintain.noise_findings(_board(then))
    filed = _at(plain_mind, first, NOW, reads={"noise": _read(_board(then))})["filed"]
    assert {r["key"] for r in filed} == {f.key for f in first}
    # Now libbeta is missing and libgamma's key is fixed (gone from a covered repo).
    board = _board(_block(gamma=False, missing=("libbeta",)))
    board["performance"]["noise"]["coverage"]["repos_read"].append("libgamma")
    board["performance"]["noise"]["repos"]["libgamma"] = {"distinct": 0, "shown": 0}
    reads = {"noise": _read(board)}
    assert reads["noise"]["repos_missing"][0]["repo"] == "libbeta"
    assert not W.unusable(reads["noise"])       # the read is usable for the others
    raw = _maintain.collect_raw(board=board, sources=("noise",))
    assert not any(f.repo == "libbeta" for f in raw["noise"])
    assert K_ENRICH in {f.key for f in raw["noise"]}             # covered repos still file
    carried = _maintain.carried_keys(raw, reads)
    assert K_BETA not in carried and _maintain.read_carries(K_BETA, reads)
    assert not _maintain.read_carries(K_GAMMA, reads)
    for h in (1, 26):
        res = _at(plain_mind, raw["noise"], NOW + h * H, reads=reads, carried=carried)
    closed = {c["key"] for c in res["closed"]}
    assert K_GAMMA in closed and K_BETA not in closed            # missing: never closed
    assert "not covered: libbeta" in _maintain._read_line("noise", reads["noise"])


def test_m7d_a_repo_over_the_top_n_cut_carries_its_prefix():
    board = _board(_block(alpha_distinct=40))
    reads = {"noise": _read(board)}
    assert reads["noise"]["over_cut"] == ["libalpha"]
    below = "noise:libalpha:UserWarning:pkgalpha.other:a key below the cut"
    assert _maintain.read_carries(below, reads)
    assert not _maintain.read_carries("noise:libgamma:UserWarning:pkggamma.x:gone", reads)
    # within the cut, an unlisted key of a covered repo is not carried
    assert not _maintain.read_carries(below, {"noise": _read(_board())})
    # the plain board read is enough: the board decides
    assert _maintain.read_carries(below, {"noise": dict(OK, data=board)})
    assert "over the top-N cut: libalpha" in _maintain._read_line("noise", reads["noise"])


def test_m7d_a_board_with_no_noise_block_is_partial():
    r = _read(_board(block=False))
    assert r["partial"] and r["stale"] and r["has_noise"] is False
    assert W.unusable(r).startswith("partial read")
    assert _maintain.noise_findings(_board(block=False)) == []
    assert "pre-M7c" in _maintain._read_line("noise", r)
    # no block: any noise: key is carried, never closed
    assert _maintain.read_carries(K_ENRICH, {"noise": dict(OK, data=_board(block=False))})


def test_m7d_a_monitoring_cli_noise_row_is_never_a_generic_finding():
    rows = [{"id": f"{fam}:libalpha", "family": fam, "subject": "libalpha", "status": "red",
             "summary": "noisy", "observed_at": TS, "fresh": True, "source": "snapshot",
             "evidence": {"repo": "libalpha"}} for fam in ("cli_noise", "noise")]
    assert {"cli_noise", "noise"} <= _maintain.EXCLUDED_FAMILIES
    board = _board(monitoring=rows)
    assert _maintain.monitoring_findings(board) == []
    raw = _maintain.collect_raw(board=board, sources=("monitoring", "noise"))
    assert all(f.source == "noise" for fs in raw.values() for f in fs)


# --- prompt text ----------------------------------------------------------------------

def test_m7d_the_draft_carries_the_noise_recheck_action_and_witness(plain_mind):
    board = _board()
    fs = [f for f in _maintain.noise_findings(board) if f.key == K_FORK]
    rel = _at(plain_mind, fs, NOW, reads={"noise": _read(board)})["filed"][0]["path"]
    text = (plain_mind / rel).read_text()
    assert W.RECHECK["noise"] in text and "--sources noise" in W.RECHECK["noise"]
    assert "filterwarnings" in text and "Never silence a whole category" in text
    assert f"Witness: {_maintain.NOISE_WITNESS}" in text and "cli_noise.json" in text
    assert "Consequence: judge" in text and f"Source-key: {K_FORK}" in text
    assert "test_list_searches" in text                  # the call site, in the evidence


def test_m7d_hygiene_noise_mode_is_keyed_by_the_noise_source():
    assert "noise` source (M7d)" in _maintain.HYGIENE_UNKEYED_WHY["noise"]


# --- the brief --------------------------------------------------------------------------

def test_m7d_the_brief_counts_third_party_noise_on_its_own_line(plain_mind, tmp_path):
    b = tmp_path / "board.json"
    b.write_text(json.dumps(_board()))
    h = tmp_path / "heart.json"
    h.write_text(json.dumps({"verdict": "GREEN", "ts": TS, "repository_reasons": [],
                             "red_reasons": []}))
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = _batch.main(["brief", "--new", SLOT, "--maintenance", "--review-at", REVIEW_AT,
                          "--board-json", str(b), "--heart-json", str(h),
                          "--census-json", str(tmp_path / "absent.json"),
                          "--home", str(tmp_path / "home"), "--sources", "noise",
                          "--at", NOW.isoformat(), "--mind", str(plain_mind)])
    assert rc == 0, err.getvalue()
    text = out.getvalue()
    assert "### CLI noise" in text
    assert "- third-party: 1 of 5 noise finding(s)" in text
    assert "- not covered: libbeta" in text
