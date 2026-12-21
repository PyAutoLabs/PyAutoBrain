"""One maintenance task per cause (PyAutoBrain#908): one warning text in
several repos is one prompt, and a `Covers-keys:` draft is a known cause.

Witness shape: the 2026-12-10 pm shift (four red Pages workflows with one
cause, and one warning repeated across repos) in placeholder names."""

from __future__ import annotations

import datetime as dt
import json

import pytest

from _shift_fixtures import _batch  # noqa: F401 — puts the batch package on sys.path
import _digest  # noqa: E402
import _maintain  # noqa: E402
import _maintain_write as W  # noqa: E402

NOW = dt.datetime(2026, 12, 10, 15, 0, tzinfo=dt.timezone.utc)
DAY = dt.timedelta(days=1)
OK = {"ok": True, "stale": False, "partial": False, "source": "fixture", "age_hours": 1.0}
READS = {"noise": OK, "monitoring": OK, "census": OK}
TEXT = "UserWarning:pkgalpha.grid:No image, given: this may change results"
FIX = "draft/bug/ws_a/pages_race.md"
REDS = [f"ci:organ_{x}:Pages Dashboard" for x in "abcd"]


def _f(key, source, tier="judge", **ev):
    repo = key.split(":")[1].split("/")[0]
    return _maintain.Finding(key=key, source=source, repo=repo, paths=[], summary=f"about {key}",
                             witness="gone", tier_floor=tier, lane="local-dev", evidence=ev)


def _noise(repo, text=TEXT, owner="libalpha"):
    ev = {"first_nodeid": f"test_{repo}/t.py::t"}
    if owner and owner != repo:
        ev["path_repo"] = owner
    return _f(f"noise:{repo}:{text}", "noise", **ev)


@pytest.fixture
def mind(tmp_path):
    m = tmp_path / "mind"
    for d in ("draft/bug/ws_a", "active"):
        (m / d).mkdir(parents=True)
    (m / "queue.md").write_text("# Queue\n", encoding="utf-8")
    return m


def _file(mind, findings, now=NOW, cap=3, **kw):
    return W.file_findings(findings, READS, mind, cap=cap,
                           state_path=mind.parent / "home" / W.STATE_NAME, now=now, **kw)


def _state(mind):
    return json.loads((mind.parent / "home" / W.STATE_NAME).read_text())


def _cover(mind, keys, rel=FIX, extra=""):
    f = mind / rel
    f.write_text("# Fix the race\n\nType: bug\nRepos:\n- ws_a\nCovers-keys:\n"
                 + "".join(f"- {k}\n" for k in keys) + "Difficulty: small\n\nBody.\n" + extra,
                 encoding="utf-8")
    return f


def _why(res):
    return {r["key"]: r["reason"] for r in res["skipped"]}


# --- one message, several repos ---------------------------------------------------

def test_one_warning_in_three_repos_is_one_task_with_three_keys(mind):
    group = [_noise(r) for r in ("ws_a", "libalpha", "libgamma")]
    other = _noise("ws_a", "UserWarning:pkgalpha.grid:another text")
    res = _file(mind, [*group, other], cap=2)
    assert len(res["filed"]) == 2   # the group spent one slot
    row = res["filed"][0]
    assert row["key"] == group[1].key   # filed from the repo the fix lands in
    text = (mind / row["path"]).read_text()
    assert W.generated_keys(text) == {f.key for f in group}
    assert text.partition("Difficulty:")[0].count("\n- ") == 1 and "- libalpha\n" in text
    assert "Witness: every `Source-key:` of this prompt" in text and "One message, 3 repos" in text
    assert {f.key for f in group} <= {k for k, r in _state(mind)["keys"].items()
                                      if r.get("filed") == row["path"]}
    assert all("filed together as" in _why(res)[f.key] for f in (group[0], group[2]))


def test_a_fix_that_lands_in_several_repos_names_them_all(mind):
    row = _file(mind, [_noise(r, owner="") for r in ("ws_a", "libgamma")])["filed"][0]
    head = (mind / row["path"]).read_text().partition("Difficulty:")[0]
    assert "- ws_a\n- libgamma\n" in head


def test_a_different_text_or_module_is_never_joined(mind):
    res = _file(mind, [_noise("ws_a"), _noise("libgamma", TEXT + "."),
                       _noise("libalpha", TEXT.replace("grid", "mask"))])
    assert len(res["filed"]) == 3
    assert _maintain.cause_of("ci:a:Pages") != _maintain.cause_of("ci:b:Pages")


def test_a_group_closes_only_when_every_key_is_gone(mind):
    a, b = _noise("ws_a"), _noise("libgamma")
    path = mind / _file(mind, [a, b])["filed"][0]["path"]
    for n in (1, 3):
        assert not _file(mind, [b], NOW + n * DAY)["closed"] and path.exists()
    assert not _file(mind, [], NOW + 4 * DAY)["closed"]
    closed = _file(mind, [], NOW + 6 * DAY)["closed"]
    assert {r["key"] for r in closed} == {a.key, b.key} and not path.exists()
    # Back again: one new task that names the old record.
    row = _file(mind, [a, b], NOW + 8 * DAY)["filed"][0]
    assert row["refiled_from"] == closed[0]["record"] and row["also"]


def test_a_repo_joining_later_waits_for_the_open_task(mind):
    a, late = _noise("ws_a"), _noise("libgamma")
    path = _file(mind, [a])["filed"][0]["path"]
    before = (mind / path).read_bytes()
    res = _file(mind, [a, late], NOW + DAY)
    assert not res["filed"] and path in _why(res)[late.key]
    assert _why(res)[late.key].startswith("same message as")
    assert (mind / path).read_bytes() == before


def test_a_deferred_group_defers_every_key(mind):
    group = [_noise(r) for r in ("ws_a", "libgamma")]
    why = _why(_file(mind, group, cap=0))
    assert len(why) == 2 and all(w.startswith("deferred — judge cap 0") for w in why.values())


# --- a known cause ----------------------------------------------------------------

def test_covered_keys_are_skipped_and_free_their_slot(mind):
    draft = _cover(mind, REDS)
    before = draft.read_bytes()
    reds = [_f(k, "monitoring") for k in REDS]
    nxt = [_f(f"no_run:ws_a/s{i}.py", "census") for i in range(3)]
    res = _file(mind, reds + nxt, shift="2026-12-10-pm")
    assert {r["key"] for r in res["filed"]} == {f.key for f in nxt}
    assert all(_why(res)[k] == f"known cause, waits for {FIX}" for k in REDS)
    assert draft.read_bytes() == before
    assert not [p for p in (mind / "draft").rglob("maint_ci_*")]
    assert res["known"] == [{"path": FIX, "keys": sorted(REDS), "shifts": 1,
                             "first": "2026-12-10"}]


def test_each_shift_counts_once_and_the_count_follows_the_draft(mind):
    draft = _cover(mind, REDS)
    reds = [_f(k, "monitoring") for k in REDS]
    for slot in ("s1", "s1", "s2", ""):
        res = _file(mind, reds, shift=slot)
    assert res["known"][0]["shifts"] == 2
    moved = draft.rename(mind / "active" / draft.name)
    assert _file(mind, reds, shift="s3")["known"][0]["shifts"] == 3
    moved.unlink()   # fixed or dropped: the keys come back, the count goes
    res = _file(mind, reds, shift="s4")
    assert len(res["filed"]) == 3 and "causes" not in _state(mind)


def test_only_the_header_covers_keys(mind):
    (mind / FIX).write_text("# Fix\n\nType: bug\n\nWrite this header:\n\nCovers-keys:\n- "
                            "ci:other:X\n", encoding="utf-8")
    assert W.covers_keys((mind / FIX).read_text()) == []
    assert W.covers_keys("Type: bug\nCovers-keys: `ci:a:B`\nRepos:\n- x\n") == ["ci:a:B"]
    assert W.covers_keys("Covers-keys:\n  - noise:a:b, c: d\n- ci:a:B\nLane: any\n- no\n") \
        == ["noise:a:b, c: d", "ci:a:B"]


def test_covering_one_repos_warning_covers_the_message(mind):
    _cover(mind, [_noise("ws_a").key])
    res = _file(mind, [_noise("ws_a"), _noise("libgamma")])
    assert not res["filed"] and len(res["known"][0]["keys"]) == 2


# --- the brief and the digest -----------------------------------------------------

def _pick(mind, findings, cap=3):
    ral = {}
    return _batch.pick_generated(mind, READS, {f.key for f in findings}, cap,
                                 ["glance", "judge"], ral=ral)


def test_a_brief_never_names_a_known_cause_or_one_message_twice(mind):
    a, b = _noise("ws_a"), _noise("libgamma")
    red = _f(REDS[0], "monitoring")
    one = _file(mind, [a, red])["filed"]
    # A second draft for the same text, filed apart before #908.
    old = mind.parent / "old"
    (old / "draft").mkdir(parents=True)
    rel = _file(old, [b])["filed"][0]["path"]
    (mind / rel).parent.mkdir(parents=True, exist_ok=True)
    (mind / rel).write_bytes((old / rel).read_bytes())
    _cover(mind, REDS)
    named, passed = _pick(mind, [a, b, red])
    why = dict(passed)
    assert len(named) == 1
    red_path = next(r["path"] for r in one if r["key"] == red.key)
    assert why[red_path] == f"known cause, waits for {FIX}"
    assert [w for w in why.values() if w.startswith("same message as ")]


def test_a_group_task_is_named_while_any_repo_still_lists_it(mind):
    a, b = _noise("ws_a"), _noise("libgamma")
    path = _file(mind, [a, b])["filed"][0]["path"]
    first = W.source_key_of((mind / path).read_text())
    left = b if first == a.key else a
    assert [r["path"] for r in _pick(mind, [left])[0]] == [path]
    assert not _pick(mind, [])[0]


def test_the_digest_says_how_long_a_cause_has_waited():
    record = ("## Maintenance\n\n### Known causes (2)\n\n"
              f"- {FIX}: 4 finding(s) wait for it; met in 3 shift(s) since 2026-12-10\n"
              "- draft/b.md: 1 finding(s) wait for it; met in 1 shift(s) since 2026-12-10\n"
              "\n### Out of tier (0)\n\n- none\n")
    assert _digest._known_causes(record) == [
        f"Known cause: 4 findings wait for `{FIX}`. Met in 3 shifts so far.",
        "Known cause: 1 finding waits for `draft/b.md`. Met in 1 shift so far."]
    assert _digest._known_causes("") == []
