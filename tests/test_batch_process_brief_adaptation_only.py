"""PyAutoBrain#882: the brief composer writes an Adaptation-only brief.

Witness: `batch brief --new <slot> --processes adaptation=K --campaigns <id>`
writes a brief whose only process block is Adaptation's (`share:` and
`campaigns:`), with the dev composer's shared keys, no Growth `tasks:`,
`backlog:` or `scoped:`, no queue.md entry taken, a held keep-Heart-green
lane and a `merge-cap:` line saying Adaptation merges nothing. `brief --check`
accepts it, `batch plan --brief` plans no Mind task, and the planner over the
brief's campaign steps plans only the campaign step. Every other `--processes`
shape composes byte for byte as origin/main 6017275 did (frozen below).

Fixture boards (the 15c ones) beside a fixture Mind; placeholder names only;
no issue is made (`--issue` names one, `PYAUTO_BRIEF_ISSUE=off`).
"""

from __future__ import annotations

import io
import json
import os
import re
import sys
import types
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import pytest

import _shift_fixtures as sf
from _helpers import hold_clock
import test_batch_maintenance_brief as mb  # noqa: E402 — fixtures and the CLI
import test_batch_process_brief as pb  # noqa: E402 — the process-brief CLI fixture
import test_physiology_adaptation as pa_fx  # noqa: E402 — the 15c board fixtures
from _shift_fixtures import _batch  # noqa: E402
import _brief  # noqa: E402
import _orchestrator as orch  # noqa: E402

QUEUED = "draft/feature/example_lib/qtask.md"


@pytest.fixture(autouse=True)
def _offline(monkeypatch):
    monkeypatch.setattr(mb._maintain, "ledger_url", lambda: (None, "tests: no ledger URL"))
    monkeypatch.setenv("PYAUTO_BRIEF_ISSUE", "off")
    monkeypatch.setenv("PYAUTO_HOST_PROBE", "off")


def _mind(root: Path) -> Path:
    """A Mind with goals and one queued ready draft, and the 15c Pulse and
    Insight boards beside it (Pulse `tools`, Insight `hard` eligible)."""
    pa_fx.boards(root)
    m = mb._mk(root / "mind")
    (m / "goals.md").write_text(pb.GOALS, encoding="utf-8")
    (m / QUEUED).parent.mkdir(parents=True)
    (m / QUEUED).write_text(sf.PROMPT.format(name="qtask").replace(
        "PyAutoBrain", "example_lib").replace("Witness:", "Lane: local-dev\nWitness:"),
        encoding="utf-8")
    (m / "queue.md").write_text(f"# Queue\n\n## 1. Q task\n- kind: prompt\n- ref: {QUEUED}\n",
                                encoding="utf-8")
    return m


@pytest.fixture
def mind(tmp_path):
    return _mind(tmp_path)


def _new(root, mind, *extra, shares, out="brief.md"):
    return pb._new(root, mind, "--issue", mb.ISSUE, *extra, out=out, shares=shares)


def _top_keys(text: str) -> list[str]:
    return re.findall(r"^  - ([A-Za-z0-9_-]+):", text.split("\n\n", 1)[0], re.M)


# --- the parser --------------------------------------------------------------------

@pytest.mark.parametrize("text, shares", [
    ("adaptation=100", {"adaptation": 100}),
    ("adaptation=30", {"adaptation": 30}),
    (" adaptation = 1 ", {"adaptation": 1}),
])
def test_adaptation_alone_is_accepted(text, shares):
    assert _batch.parse_process_shares(text) == (shares, "")


@pytest.mark.parametrize("text", [
    "", "growth=70", "homeostasis=30", "homeostasis=30,adaptation=20",
    "growth=60,homeostasis=30,adaptation=20", "adaptation=0", "adaptation=101",
    "adaptation=60,adaptation=40", "adaptation", "adaptation=x", "autonomic=30",
    "growth=70,homeostasis=30", "growth=60,adaptation=20",
    "growth=60,homeostasis=20,adaptation=20", "growth=0,homeostasis=30",
])
def test_every_other_shape_parses_as_on_main(text):
    assert _batch.parse_process_shares(text) == _main_parse_process_shares(text)


@pytest.mark.parametrize("text, needle", [
    ("homeostasis=30", "name both growth and homeostasis"),
    ("growth=70", "name both growth and homeostasis"),
    ("homeostasis=30,adaptation=20", "name growth beside adaptation"),
    ("adaptation=0", "whole percent 1-100"),
    ("adaptation=101", "whole percent 1-100"),
    ("adaptation=60,adaptation=40", "each named once"),
    ("growth=60,homeostasis=30,adaptation=20", "sum to 110"),
])
def test_the_old_refusals_still_refuse(text, needle):
    shares, why = _batch.parse_process_shares(text)
    assert shares is None and needle in why, why


# --- the composed brief --------------------------------------------------------------

def test_an_adaptation_only_brief_has_one_block_and_the_shared_keys(mind, tmp_path):
    rc, out, err = _new(tmp_path, mind, "--campaigns", "insight:hard",
                        shares="adaptation=100")
    assert rc == 0, err
    text = (tmp_path / "brief.md").read_text()
    brief = _brief.parse(text)["brief"]
    assert list(_brief.processes_of(brief)) == ["adaptation"]
    assert _brief.processes_of(brief)["adaptation"]["share"] == 100
    assert _brief.campaigns_of(brief) == ["insight:hard"]
    keys = _top_keys(text)
    assert keys == ["goals", "processes", "review-minutes", "lanes", "merge-cap",
                    "token-budget", "ral-allowance"], keys
    for key in ("tasks", "backlog", "scoped", "process", "maintenance"):
        assert f"  - {key}:" not in text, key
    assert "- expected-effects:" not in text and f"- issue: {mb.ISSUE}" in text
    # goals.md's goals only: no maintenance goal, no heart-green goal.
    assert [c["text"] for c in brief["goals"]["children"]] == [
        "1. Land the flywheel rework", "2. Keep the gears quiet"]
    assert re.search(r"^  - merge-cap: 5 +# unattended glance merges: adaptation 0 — "
                     r"Adaptation merges nothing$", text, re.M)
    assert "\n## Heart\n" in text and "## Maintenance" not in text
    assert f"Nothing written: {_batch.ADAPTATION_ONLY_HOLD}." in text
    # No queue.md entry is taken; nothing filed; no maintenance writer.
    assert QUEUED not in text and "queue.md #1" not in err
    assert "queue.md: nothing taken — an Adaptation-only brief has no Growth block" in err
    assert not list(mind.glob("draft/maintenance/**/*.md"))
    assert not (tmp_path / "home" / "maintain.json").exists()
    assert "with process block adaptation 100% (2 goal(s) from goals.md, " \
           "campaign(s) insight:hard)" in out
    line = [ln for ln in out.splitlines() if "process Adaptation" in ln]
    assert len(line) == 1 and line[0].startswith(
        "batch brief --new: process Adaptation (experiment orchestrator) 100%: sessions ")
    assert line[0].endswith("merges 0 of 5 — Adaptation may merge no task unattended")


def test_the_growth_composer_would_have_taken_the_queued_task(mind, tmp_path):
    """The control: the same Mind's queued draft is taken beside Growth."""
    rc, _, err = _new(tmp_path, mind, "--campaigns", "insight:hard",
                      shares="growth=70,adaptation=30")
    assert rc == 0, err
    assert QUEUED in (tmp_path / "brief.md").read_text() and "queue.md #1" in err, err


def test_a_shadow_adaptation_only_preview_prints_the_brief(mind, tmp_path):
    rc, out, err = _new(tmp_path, mind, "--campaigns", "tools", "--shadow",
                        shares="adaptation=30", out="")
    assert rc == 0, err
    brief = _brief.parse(out)["brief"]
    assert _brief.is_shadow(brief)
    assert list(_brief.processes_of(brief)) == ["adaptation"]
    assert "      - share: 30" in out


def test_check_and_plan_accept_it_and_plan_only_the_campaign_step(mind, tmp_path,
                                                                  capsys):
    rc, _, err = _new(tmp_path, mind, "--campaigns", "insight:hard",
                      shares="adaptation=100")
    assert rc == 0, err
    path = tmp_path / "brief.md"
    rc, out, err = mb._check(tmp_path, path, mind)
    res = json.loads(out)
    assert rc == 0 and res["ok"], res["errors"]
    # `brief --check` notes are unchanged for one block: no split line.
    assert not [n for n in res["notes"] if n.startswith("process ")]
    rc, out, err = mb._cli(["plan", "--mind", str(mind), "--brief", str(path), "--json"])
    assert rc == 0, err
    plan = json.loads(out)
    assert plan["brief"] is True and plan["members"] == []   # no Mind task
    brief = _brief.parse(path.read_text())["brief"]
    steps = orch.campaign_steps(mind, brief)
    d = _batch.plan(_batch.survey(mind) + steps, session_lane="local-dev", brief=brief,
                    queue=_batch.read_queue(mind), contention={"adaptation": 0.0})
    assert [orch.task_id(m["path"]) for m in d["members"]] == ["insight-hard-phase1"]
    assert orch.executor_of(brief, d["members"][0]) == "campaign"
    assert (QUEUED, _brief.NO_BLOCK_REASON) in d["rejected"]


@pytest.mark.parametrize("campaigns, needle", [
    ("nowhere", "--campaigns nowhere — on neither the Pulse nor the Insight board"),
    ("old", "--campaigns old (pulse) — not eligible: "),
    ("plain", "--campaigns plain (insight) — not eligible: nocard: card missing"),
    ("tools,tools", "tools named twice"),
    ("", "--campaigns <id>[,<id>] is required"),
])
def test_an_unknown_or_ineligible_campaign_is_refused_and_nothing_written(
        mind, tmp_path, campaigns, needle):
    extra = ("--campaigns", campaigns) if campaigns else ()
    rc, _, err = _new(tmp_path, mind, *extra, shares="adaptation=100")
    assert rc == 2 and needle in err, err
    assert not (tmp_path / "brief.md").exists()


# --- regression: every other shape is byte-identical to origin/main 6017275 -------------

@pytest.mark.parametrize("shares, campaigns", [
    ("growth=70,homeostasis=30", ()),
    ("growth=70,adaptation=30", ("--campaigns", "tools")),
    ("growth=60,homeostasis=20,adaptation=20", ("--campaigns", "tools,insight:hard")),
])
@pytest.mark.parametrize("extra", [(), ("--shadow",)])
@pytest.mark.parametrize("out", ["brief.md", ""])
def test_other_shapes_compose_byte_identically_to_main(tmp_path, monkeypatch, shares,
                                                       campaigns, extra, out):
    hold_clock(monkeypatch)
    # `## Recovery` came later (#932) and is tested in test_heart_recovery.py.
    monkeypatch.setattr(_batch, "recovery_pass", lambda mind, a: ("", ""))
    runs = {}
    for name in ("main", "branch"):
        root = tmp_path / name
        root.mkdir()
        m = _mind(root)
        fn = _FROZEN["_main_process_brief"] if name == "main" else _BRANCH_MAIN
        monkeypatch.setattr(_batch, "_main_process_brief", fn)
        rc, o, e = _new(root, m, *campaigns, *extra, shares=shares, out=out)
        assert rc == 0, e
        written = (root / "brief.md").read_text() if out else ""
        runs[name] = [s.replace(str(root), "<root>") for s in (o, e, written)]
        runs[name].append(sorted(str(p.relative_to(root)) for p in root.rglob("*")
                                 if p.is_file()))
    assert runs["branch"] == runs["main"]
    assert QUEUED in (runs["main"][2] or runs["main"][0])   # the queue path ran


_BRANCH_MAIN = _batch._main_process_brief


# Frozen from origin/main 6017275 (before PyAutoBrain#882), verbatim, and run
# over the branch's own module globals (`_FROZEN`): the reference the
# composer's other shapes must still match byte for byte.
PROCESS_BRIEF_MERGE_CAP = _batch.PROCESS_BRIEF_MERGE_CAP


def _main_parse_process_shares(text: str):
    out: dict[str, int] = {}
    for part in (text or "").replace(" ", "").split(","):
        if not part:
            continue
        name, eq, raw = part.partition("=")
        n = _brief._nonneg_int(raw)
        if not eq or name not in PROCESS_BRIEF_ORDER or name in out \
                or n is None or not 1 <= n <= 100:
            return None, (f"--processes {text!r}: `growth=N,homeostasis=M`, each named "
                          "once with a whole percent 1-100 (`adaptation=K` optional)")
        out[name] = n
    if "adaptation" not in out and set(out) != {"growth", "homeostasis"}:
        return None, (f"--processes {text!r}: name both growth and homeostasis — a "
                      "one-process brief is plain `brief --new` or `--maintenance`")
    if "adaptation" in out and "growth" not in out:
        return None, (f"--processes {text!r}: name growth beside adaptation — the "
                      "shared keys (goals, lanes, budgets) come from the dev composer")
    if sum(out.values()) > 100:
        return None, (f"--processes {text!r}: the shares sum to {sum(out.values())} — "
                      "at most 100, carved out of the totals")
    return {p: out[p] for p in PROCESS_BRIEF_ORDER if p in out}, ""


PROCESS_BRIEF_ORDER = _batch.PROCESS_BRIEF_ORDER


# --- the frozen composer (origin/main 6017275, verbatim) ---

def new_process_brief(growth: str, maintenance: str | None, shares: dict[str, int], *,
                      shadow: bool = False,
                      merge_cap: int = PROCESS_BRIEF_MERGE_CAP,
                      campaigns: list[str] | tuple = ()) -> str:
    """One brief with a Growth and a Homeostasis block (physiology-life p6c)
    from the two composers' output: `growth` is `new_brief`'s text, and
    `maintenance` `new_maintenance_brief`'s (live). Shared keys stay at the
    top: the header, `expected-effects:`, the goals (goals.md's, then the
    maintenance goal), `review-minutes:`, `lanes:`, `token-budget:` and
    `ral-allowance:` from the dev composer, and `merge-cap:` (default
    `PROCESS_BRIEF_MERGE_CAP`, split by share). Growth's block takes the dev
    composer's `tasks:`, `backlog:` and `scoped:`; Homeostasis's the
    maintenance composer's `tasks:`, `backlog:` and `maintenance:`. With
    `shadow`, `shadow: yes` holds the whole shift. The `## Heart` and
    `## Maintenance` sections follow, in that order.

    With an `adaptation` share (PyAutoBrain#877) an Adaptation block follows,
    holding only its `share:` and `campaigns:` (one child per id). Without a
    `homeostasis` share `maintenance` is None: no Homeostasis block, no
    maintenance goal and no `## Maintenance` section."""
    g_head, g_chunks, g_sections = _composed_parts(growth)
    if maintenance is not None:
        _m_head, m_chunks, m_sections = _composed_parts(maintenance)
    else:
        m_chunks, m_sections = [], ""
    g, m = dict(g_chunks), dict(m_chunks)
    goals = [ln for ln in (g.get("goals") or [])[1:]]
    m_goals = [re.sub(r"^(\s*- )\d+\.", rf"\g<1>{len(goals) + i + 1}.", ln)
               for i, ln in enumerate((m.get("goals") or [])[1:])]
    L = list(g_head) + ["- brief:",
                        "  - goals:                          # goals.md's, then the "
                        "maintenance goal" if maintenance is not None else
                        "  - goals:                          # goals.md's"] + goals + m_goals
    L.append("  - processes:                      # each block's share of every "
             "budget (ruling 1)")
    blocks = {"growth": g, "homeostasis": m}
    for name in PROCESS_BRIEF_ORDER:
        if name not in shares:
            continue
        L += [f"    - {name}:", f"      - share: {shares[name]}"]
        for key in _PROCESS_BLOCK_FROM[name]:
            L += ["    " + ln for ln in blocks[name].get(key) or []]
        if name == "adaptation":
            L.append("      - campaigns:                  # the Pulse/Insight campaigns "
                     "it may run; it merges nothing")
            L += [f"        - {c}" for c in campaigns]
    if shadow:
        L.append("  - shadow: yes                     # the whole shift proposes only")
    split = merge_split(shares, merge_cap)
    for key, lines in g_chunks:
        if key in _PROCESS_DROPPED or key in _PROCESS_BLOCK_FROM["growth"]:
            if key == "merge-cap":
                L.append(f"  - merge-cap: {merge_cap}                     # unattended "
                         "glance merges, split by share: "
                         + ", ".join(f"{p} {n}" for p, n in split.items()))
            continue
        L += lines
    text = "\n".join(L) + "\n"
    for sec in (g_sections, m_sections):
        if sec:
            text += "\n" + sec
    return text


def process_split_lines(brief: dict) -> list[str]:
    """For a brief with several process blocks: one plain line per process —
    its share and its ceilings of each budget (`_allocate.ceilings`), then
    how many glance tasks it may merge unattended — the split `/shift` shows
    the human before Go (ruling 3, 2026-12-09). [] for one process."""
    if not _brief.is_multi(brief):
        return []
    import _allocate  # noqa: E402
    blocks = _brief.processes_of(brief)
    totals = _allocate.totals_of(brief)
    ceil = _allocate.ceilings(brief, totals)

    def of(n, total):
        return "unbounded" if n is None else f"{n} of {total}"
    out = []
    for p, c in ceil.items():
        label = _brief.PROCESSES.get(p, {}).get("label", p)
        merges = c.get("merges")
        said = ("may merge no task unattended" if not merges else
                f"may merge {merges} glance task{'s' if merges != 1 else ''} unattended")
        out.append(f"process {label} {blocks[p]['share']}%: sessions "
                   f"{of(c['sessions'], totals['sessions'])}, tokens "
                   f"{of(c['tokens'], totals['tokens'])}, merges "
                   f"{of(merges, totals['merges'])} — {label.split(' ')[0]} {said}")
    return out


def _main_process_brief(mind: Path, a) -> int:
    """`batch brief --new <slot> --processes growth=N,homeostasis=M[,adaptation=K]
    [--campaigns <id>[,<id>]] --review-at <ISO> [--out F --mind M --home H]
    [--shadow]` — physiology-life p6c, rulings of 2026-12-09: one brief with a
    Growth and a Homeostasis block. Live unless `--shadow`; the dev composer's
    lanes, goals and keep-Heart-green lane; the maintenance writer files and
    closes drafts exactly as for `--maintenance` (with `--out`: `--mind` a
    linked worktree, `maintain.json` in `--home`); `merge-cap: 5`, split by
    share. A live brief with `--out` makes its shift issue, as `brief --new`
    does. The caller has checked the slot, `--review-at` and `--issue`.

    `adaptation=K` (PyAutoBrain#877) adds an Adaptation block naming
    `--campaigns`, each eligible on the Pulse or Insight board, or nothing is
    written; `homeostasis=M` may then be left out, and with it the
    maintenance writer and everything it files."""
    if not a.processes:
        print("batch brief --new: --shadow belongs to --processes (a maintenance "
              "brief is shadow unless --live)", file=sys.stderr)
        return RC_USAGE
    if a.maintenance or a.live:
        print("batch brief --new --processes: it composes the Homeostasis block itself "
              "and is live unless --shadow — drop --maintenance / --live",
              file=sys.stderr)
        return RC_USAGE
    shares, why = parse_process_shares(a.processes)
    if shares is None:
        print(f"batch brief --new: {why}", file=sys.stderr)
        return RC_USAGE
    campaigns, why = parse_campaigns(getattr(a, "campaigns", ""), shares)
    if campaigns is None:
        print(f"batch brief --new: {why}", file=sys.stderr)
        return RC_USAGE
    refusals = campaign_refusals(mind, campaigns)
    if refusals:   # before any read or write: nothing is filed or written
        for why in refusals:
            print(f"batch brief --new: --campaigns {why}", file=sys.stderr)
        return RC_USAGE
    homeostasis = "homeostasis" in shares
    if homeostasis:
        args = _maintenance_args(a)
        if args is None:
            return RC_USAGE
    lanes, lanes_from = brief_lanes(a)
    if homeostasis:
        rc = _maintenance_hold(mind, a)
        if rc is not None:
            return rc
    heart = green_lane(mind, a, os.environ.get(_green.MODE_ENV) or _green.DEFAULT_MODE,
                       preview=not a.out, lanes=lanes)
    if heart["filed"]:
        print(f"batch brief --new: heart-green filed {len(heart['filed'])} "
              f"draft(s) in {mind} (uncommitted — commit them with the "
              "record): " + ", ".join(heart["filed"]), file=sys.stderr)
    if heart.get("closed"):
        print(f"batch brief --new: heart-green closed "
              f"{len({r['path'] for r in heart['closed']})} stale draft(s) in {mind} "
              "(uncommitted — commit them with the record): "
              + ", ".join(f"{r['path']} → {r['record']}" for r in heart["closed"]),
              file=sys.stderr)
    res = _maintenance_run(mind, a, *args) if homeostasis else None
    for line in goals_report(mind):
        print(line, file=sys.stderr)
    # As `brief --new`: the shift issue is made last, before the write; a
    # file that already names one keeps it. A shadow shift makes none.
    issue = a.issue.strip() or (_issue_in(Path(a.out)) if a.out else "")
    made = False
    if a.out and not issue and not a.shadow and \
            os.environ.get(BRIEF_ISSUE_ENV, "").strip().lower() != "off":
        issue, why = create_shift_issue(mind, a.new, a.review_at)
        if not issue:
            print(f"batch brief --new: no shift issue, so no brief written — {why}. "
                  "Pass --issue <url> to name one by hand.", file=sys.stderr)
            return RC_FINDINGS
        made = True
        print(f"batch brief --new: made the shift issue {issue}", file=sys.stderr)
    records = survey(mind)
    print(f"batch brief --new: lanes: {' '.join(lanes)} "
          f"({'from --lanes' if lanes_from == '--lanes' else 'what this host has'})",
          file=sys.stderr)
    fates = queued_task_fates(mind, records, read_queue(mind), lanes=lanes,
                              epic_ledgers=read_epic_ledgers(mind))
    for f in fates:
        print(f"batch brief --new: {fate_line(f)}", file=sys.stderr)
    growth = new_brief(mind, a.new, a.review_at, heart=heart, issue=issue,
                       fates=fates, records=records, lanes=lanes)
    maint = (new_maintenance_brief(a.new, a.review_at, res, live=True, issue=issue)
             if homeostasis else None)
    text = revert_attention(mind, new_process_brief(growth, maint, shares,
                                                    shadow=a.shadow,
                                                    campaigns=campaigns))
    text = _with_providers(text, a)
    if not read_goals(mind):
        print("batch brief --new: goals.md has no goals — Growth's block has only "
              "the maintenance goal beside it" if homeostasis else
              "batch brief --new: goals.md has no goals — `brief --check` refuses "
              "a brief without one", file=sys.stderr)
    if not a.out:
        sys.stdout.write(text)
        return RC_OK
    if homeostasis:
        rc = _maintenance_save(a, res, text)
    else:
        try:
            Path(a.out).write_text(text, encoding="utf-8")
            rc = RC_OK
        except OSError as e:
            print(f"batch brief --new: could not write {a.out} ({e})", file=sys.stderr)
            rc = RC_FINDINGS
    if rc:
        if issue and not a.issue.strip() and (made or homeostasis):
            print(f"batch brief --new: the shift issue {issue} exists: re-run with "
                  f"`--issue {issue}` so no second one is made.", file=sys.stderr)
        return rc
    named = [f"{p} {n}%" for p, n in shares.items()]
    tail = (f"{len(read_goals(mind))} goal(s) from goals.md"
            + (f", {len(res['named'])} generated task(s)" if homeostasis else "")
            + (f", campaign(s) {', '.join(campaigns)}" if campaigns else ""))
    print(f"batch brief --new: wrote {a.out} — a {'shadow' if a.shadow else 'live'} "
          f"brief with process blocks {', '.join(named[:-1])} and {named[-1]} "
          f"({tail})")
    brief = _brief.parse(text)["brief"]
    for line in process_split_lines(brief):
        print(f"batch brief --new: {line}")
    return RC_OK



def _rebind(*fns) -> dict:
    """The frozen functions over a copy of the branch's `_batch` globals, each
    seeing the others' frozen versions (and the branch's helpers)."""
    ns = dict(vars(_batch))
    out = {}
    for fn in fns:
        g = types.FunctionType(fn.__code__, ns, fn.__name__, fn.__defaults__,
                               fn.__closure__)
        g.__kwdefaults__ = fn.__kwdefaults__
        out[fn.__name__] = ns[fn.__name__] = g
    ns["parse_process_shares"] = _main_parse_process_shares
    return out


_FROZEN = _rebind(new_process_brief, process_split_lines, _main_process_brief)
