"""agents/physiology/_experiments.py — the record of every Adaptation experiment.

One JSON line per experiment in the Mind's `batches/experiments/experiments.jsonl`,
keyed by `id` and written through the one Mind writer (`jsonl-upsert`). Two kinds:

- `experiment`, id `<slot>/<step id>`: one campaign step a worker ran.
- `nothing-ran`, id `<slot>/<pulse|insight>`: the brief's Adaptation block
  named that programme's campaigns and none of their steps ran, with the
  reason (`<slot>/adaptation` when no board says whose campaign it is).

A session outside a shift records its own experiments (`solo_row`, called by
`adaptation record`); its slot is `<day>-solo` unless it names another.

A shift without an Adaptation block has no row. The rows are built when a
shift closes, early or not, and again when the late sweep amends its pilot
row (`ops`, called by `_orchestrator._queue_pilot`).

Unknown is null (an empty list for the link lists), never 0 or "". A later
write names only what it adds (`amend`), so it never erases a known value or
the human's ruling. `depends_on` joins the card's `depends-on` with what the
worker reports. The worker's report (`report_path`) is a proposal and is
untrusted: each field is checked, and a refused one stays null with a note.
Only `process_adaptation.rule`, or `_cloud_shift.rule` for a cloud shift's row, records a ruling and `withdraw` clears it. A
row that cannot be built or would not validate is left out alone and named.

A step can run after its programme's `nothing-ran` row was written; readers
go through `current`, which leaves such a row out. `changes` and
`also_used_by` have no writer yet: later phases fill them.

Reads files only: no network, no subprocess, no write.
"""

from __future__ import annotations

import datetime as _dt
import errno
import json
import os
import re
import stat
from pathlib import Path

import process_adaptation as pa

EXPERIMENTS_JSONL = "batches/experiments/experiments.jsonl"
KEY = "id"
EXPERIMENT, NOTHING_RAN = "experiment", "nothing-ran"
#: The research areas each programme may name. Insight has one, so it is
#: known without a report.
AREAS = {"pulse": ("runtime", "likelihood-properties", "gradients"),
         "insight": ("inference",)}
STATES = ("finished", "failed", "parked", "still-running")
OUTCOMES = ("yes", "no", "unclear")
#: The figures `measured` labels, each measured, estimated or unknown.
#: The worker may report all but the first: tokens are the watcher's count.
FIGURES = ("tokens", "cpu_seconds", "gpu_seconds", "peak_memory_mb")
MEASURES = ("measured", "estimated", "unknown")
LINKS = ("evidence", "depends_on", "changes")
FIELDS = ("id", "slot", "kind", "step", "programme", "campaign", "area", "question",
          "question_source", "started", "finished", "machine", *FIGURES, "measured", "state",
          "proposed_outcome", "finding", "evidence", "depends_on", "also_used_by", "ruling",
          "changes", "notes")
NOTHING_FIELDS = ("id", "slot", "kind", "programme", "campaigns", "reason")

#: What a worker's report may hold; `estimated` names its unmeasured figures.
REPORT_FIELDS = ("area", "proposed_outcome", "finding", "evidence", "depends_on", "machine",
                 "cpu_seconds", "gpu_seconds", "peak_memory_mb", "estimated")
REPORT_BYTES = 64_000
MAX_TEXT = {"finding": 500, "machine": 100}
MAX_QUESTION = 2000
#: Links in one report field (a row's list only grows), and one link's length.
MAX_LINKS, MAX_LINK = 20, pa.MAX_LINK
MAX_FIGURE = 1e12

_STAMP = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z")
_DIGEST_LINE = re.compile(r"(?m)^- Adaptation: (\S+) \((pulse|insight)\) — (.+)$")


# --- checks -------------------------------------------------------------------------

def _text(value, limit: int) -> bool:
    return (isinstance(value, str) and bool(value.strip()) and len(value) <= limit
            and value.isprintable())


def _line(value) -> str:
    """`value` as one printable line, cut to `MAX_QUESTION`."""
    return "".join(c for c in " ".join(str(value or "").split())
                   if c.isprintable())[:MAX_QUESTION].strip()


def _figure(value) -> bool:
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and 0 <= value <= MAX_FIGURE)       # false for nan, inf and a huge integer


def _links(value) -> bool:
    return isinstance(value, list) and all(pa.link_ok(v) for v in value)


def _choice(value, choices) -> bool:
    return isinstance(value, str) and value in choices


def validate(row) -> list[str]:
    """Problems with one whole row; empty when it may be written."""
    if not isinstance(row, dict):
        return ["not an object"]
    kind = row.get("kind")
    if not _choice(kind, (EXPERIMENT, NOTHING_RAN)):
        return [f"kind {kind!r} is not {EXPERIMENT} or {NOTHING_RAN}"]
    fields = FIELDS if kind == EXPERIMENT else NOTHING_FIELDS
    errs = [f"no {k}" for k in fields if k not in row] \
        + [f"unknown field {k}" for k in sorted(set(row) - set(fields))]
    if errs:
        return errs
    null = lambda k, ok: row[k] is None or ok   # noqa: E731
    programme = row["programme"]
    tail = row["step"] if kind == EXPERIMENT else programme or pa.PROCESS.NAME
    checks = {
        "slot": _text(row["slot"], 100),
        "programme": null("programme", _choice(programme, AREAS)),
        "id": row["id"] == f"{row['slot']}/{tail}",
    }
    if kind == NOTHING_RAN:
        checks["campaigns"] = (isinstance(row["campaigns"], list)
                               and all(_text(c, MAX_LINK) for c in row["campaigns"]))
        checks["reason"] = _text(row["reason"], MAX_QUESTION)
        return [f"bad {k}: {row[k]!r}" for k, ok in checks.items() if not ok]
    measured, ruling = row["measured"], row["ruling"]
    checks |= {
        "step": _text(row["step"], MAX_LINK),
        "campaign": _text(row["campaign"], MAX_LINK),
        "area": null("area", _choice(row["area"], AREAS.get(programme, ()))),
        "question": null("question", _text(row["question"], MAX_QUESTION)),
        "question_source": _choice(row["question_source"], ("card", "title"))
        if row["question"] else row["question_source"] is None,
        "state": _choice(row["state"], STATES),
        "proposed_outcome": null("proposed_outcome", _choice(row["proposed_outcome"], OUTCOMES)),
        "also_used_by": null("also_used_by", _links([row["also_used_by"]])),
        "measured": (isinstance(measured, dict) and set(measured) == set(FIGURES)
                     and all(_choice(measured[k], MEASURES)
                             and (measured[k] == "unknown") == (row[k] is None)
                             for k in FIGURES)),
        "ruling": null("ruling", isinstance(ruling, dict)
                       and set(ruling) == {"ruling", "source", "day"}
                       and isinstance(ruling["ruling"], str) and bool(ruling["ruling"].strip())
                       and isinstance(ruling["source"], str)
                       and bool(pa._SOURCE.fullmatch(ruling["source"]))
                       and isinstance(ruling["day"], str)
                       and bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}", ruling["day"]))),
        "notes": (isinstance(row["notes"], list)
                  and all(_text(n, MAX_QUESTION) for n in row["notes"])),
    }
    for k in ("started", "finished"):
        checks[k] = null(k, isinstance(row[k], str) and bool(_STAMP.fullmatch(row[k])))
    for k, limit in MAX_TEXT.items():
        checks[k] = null(k, _text(row[k], limit))
    for k in FIGURES:
        checks[k] = null(k, _figure(row[k]))
    for k in LINKS:
        checks[k] = _links(row[k])
    return [f"bad {k}: {row[k]!r}" for k, ok in checks.items() if not ok]


def read(text: str) -> tuple[list[dict], list[str]]:
    """(the rows of the file, its problems by line number)."""
    rows, errs, seen = [], [], set()
    for n, line in enumerate(text.splitlines(), start=1):
        try:
            row = json.loads(line)
        except ValueError:
            errs.append(f"line {n}: not JSON")
            continue
        errs += [f"line {n}: {e}" for e in validate(row)]
        if not isinstance(row, dict):
            continue
        if str(row.get(KEY)) in seen:
            errs.append(f"line {n}: a second row for {row.get(KEY)}")
        seen.add(str(row.get(KEY)))
        rows.append(row)
    return rows, errs


def mind_text(mind: Path) -> str:
    """The Mind checkout's experiments file, "" when it has none."""
    path = Path(mind) / EXPERIMENTS_JSONL
    return path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""


# --- the worker's report ---------------------------------------------------------------

def report_path(slot: Path, step: str) -> Path:
    """Where a campaign step worker leaves its report: beside the kept proof
    packets, not in `leases/`, where a `.json` is a lease."""
    return Path(slot) / "proofs" / f"{step}.experiment.json"


def _read_regular(path: Path) -> bytes:
    """The first bytes of a regular file. The worker owns the path, so neither
    it nor its folder may be a link, and a FIFO must not block the close.
    ValueError for anything but a regular file."""
    path = Path(path)
    folder = fd = None
    try:
        folder = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        fd = os.open(path.name, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=folder)
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError("not a regular file")
        with os.fdopen(fd, "rb", closefd=False) as fh:
            return fh.read(REPORT_BYTES + 1)
    except OSError as e:
        if e.errno in (errno.ELOOP, errno.ENOTDIR, errno.ENXIO):
            raise ValueError("not a regular file") from None
        raise
    finally:
        for f in (fd, folder):
            if f is not None:
                os.close(f)


def read_report(path: Path, programme: str | None) -> tuple[dict, list[str]]:
    """(the report's accepted fields, notes on what was missing or refused)."""
    try:
        raw = _read_regular(path)
    except FileNotFoundError:
        return {}, ["no worker report"]
    except ValueError as e:
        return {}, [f"worker report refused: {e}"]
    except OSError as e:
        return {}, [f"worker report unread ({type(e).__name__})"]
    if len(raw) > REPORT_BYTES:
        return {}, ["worker report refused: too large"]
    try:
        data = json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError):
        return {}, ["worker report refused: not JSON"]
    if not isinstance(data, dict):
        return {}, ["worker report refused: not an object"]
    ok = {"area": lambda v: _choice(v, AREAS.get(programme, ())),
          "proposed_outcome": lambda v: _choice(v, OUTCOMES),
          "estimated": lambda v: isinstance(v, list) and all(_choice(x, FIGURES[1:]) for x in v),
          **{k: (lambda v: _links(v) and len(v) <= MAX_LINKS) for k in ("evidence", "depends_on")},
          **{k: (lambda v, n=n: _text(v, n)) for k, n in MAX_TEXT.items()},
          **{k: _figure for k in FIGURES[1:]}}
    out, notes = {}, []
    for k in REPORT_FIELDS:
        if data.get(k) is None:
            continue
        if ok[k](data[k]):
            out[k] = data[k]
        else:
            notes.append(f"worker report: {k} refused")
    if set(data) - set(REPORT_FIELDS):
        notes.append("worker report: unknown field(s) ignored")
    return out, notes


# --- one shift's rows --------------------------------------------------------------------

def _workers(counters: dict, step: str) -> list[dict]:
    """The step's workers that started (a failed launch is not one)."""
    return [w for w in counters.get("workers") or []
            if w.get("task") == step and w.get("exits") != ["launch-failed"]]


def _state(counters: dict, step: str, worker: dict) -> str:
    """The step's state from its last worker's exit words and its outcome."""
    last = (worker.get("exits") or ["spawned"])[-1]
    if ((counters.get("outcomes") or {}).get(step) or {}).get("questions") \
            or last in ("parked", "ended"):
        return "parked"
    return {"finished": "finished", "crashed": "failed", "killed": "failed"}.get(
        last, "still-running")


def _tokens(counters: dict, step: str) -> tuple[int | None, str]:
    """(the step's tokens over its worker sessions, a note). Unknown when any
    session was not measured: a part is not the total."""
    used = [u for u in (counters.get("usage") or {}).values()
            if u.get("kind") == "worker" and u.get("task") == step]
    bad = [u for u in used if u.get("total") is None or u.get("unmeasured")]
    if bad or not used:
        return None, f"tokens: {len(bad)} of {len(used)} session(s) unmeasured"
    return sum(int(u["total"]) for u in used), ""


def _card(pick: dict, mind: Path | None) -> dict:
    """The pick's card as the board holds it now, {} when it has none."""
    organ, rel = pick.get("organ"), str(pick.get("task_path") or "")
    if organ in pa.BOARDS and rel.startswith(pa.BOARDS[organ] + "/"):
        return pa.card_of(pa.board_roots(mind)[organ] / pa._board_rel(rel)) or {}
    return {}


def _question(pick: dict, card: dict) -> tuple[str | None, str | None]:
    """(the question, `card` or `title`): the card's hypothesis, else the
    pick's title."""
    if card:
        return _line(card["hypothesis"]), "card"
    title = _line(pick.get("title"))
    return (title, "title") if title else (None, None)


def _finished(slot: Path, step: str, started: str | None) -> str | None:
    """When the worker wrote its proof packet, its last act before `.done`."""
    try:
        at = _dt.datetime.fromtimestamp((Path(slot) / "proofs" / f"{step}.md").stat().st_mtime,
                                        _dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except OSError:
        return None
    return at if not started or at >= started else None


def _experiment(slot: Path, mind: Path | None, counters: dict, step: str, pick: dict,
                workers: list[dict], report_file: Path | None) -> dict:
    programme = pick.get("organ") if pick.get("organ") in AREAS else None
    report, notes = read_report(report_file or report_path(slot, step), programme)
    if report_file:
        notes.append("report fields supplied at backfill, not by the worker")
    state = _state(counters, step, workers[-1])
    tokens, why = _tokens(counters, step)
    if why:
        notes.append(why)
    elif state == "still-running":
        notes.append("tokens: read while the worker was still running")
    card = _card(pick, mind)
    if not card:
        notes.append("card not read: any depends-on link it names may be missing here")
    question, source = _question(pick, card)
    started = min((w["spawned"] for w in workers if w.get("spawned")), default=None)
    figures = {"tokens": tokens, **{k: report.get(k) for k in FIGURES[1:]}}
    areas = AREAS.get(programme, ())
    urls = _urls(counters, step)
    return {
        "id": f"{Path(slot).name}/{step}", "slot": Path(slot).name, "kind": EXPERIMENT,
        "step": step, "programme": programme,
        "campaign": str(pick.get("campaign") or "").removeprefix(f"{programme}:"),
        "area": report.get("area") or (areas[0] if len(areas) == 1 else None),
        "question": question, "question_source": source, "started": started,
        "finished": _finished(slot, step, started) if state == "finished" else None,
        "machine": report.get("machine"), **figures,
        "measured": {k: "unknown" if v is None else
                     "estimated" if k in report.get("estimated", ()) else "measured"
                     for k, v in figures.items()},
        "state": state, "proposed_outcome": report.get("proposed_outcome"),
        "finding": report.get("finding"),
        "evidence": list(dict.fromkeys(urls + report.get("evidence", []))),
        "depends_on": list(dict.fromkeys(card.get("depends-on", [])
                                         + report.get("depends_on", []))),
        "also_used_by": None, "ruling": None, "changes": [], "notes": notes,
    }


def solo_row(programme: str, task: str, question: str, *, outcome: str, finding: str,
             evidence: list[str], area: str | None = None, machine: str | None = None,
             tokens: int | None = None, started: str | None = None, finished: str | None = None,
             slot: str | None = None) -> dict:
    """The row of one experiment a session ran on its own, outside any shift. ValueError with
    every problem when it would not validate. `task` is the suggestion's id, or a new one for a
    question that was not on the list. A whole step id is read as its task."""
    task = pa.bare_task(programme, task)
    for other in pa.BOARDS:
        if task.startswith(pa.step_id(other, pa.SELF_DIRECTED, "")):
            raise ValueError(f"{task} belongs to {other}, not {programme}")
    if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", task):
        raise ValueError(f"bad id {task!r}: lower-case words joined by hyphens")
    now = _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    finished = finished or now
    slot = slot or f"{finished[:10]}-solo"
    areas = AREAS.get(programme, ())
    step = pa.step_id(programme, pa.SELF_DIRECTED, task)
    row = {
        "id": f"{slot}/{step}", "slot": slot, "kind": EXPERIMENT, "step": step,
        "programme": programme, "campaign": pa.SELF_DIRECTED,
        "area": area or (areas[0] if len(areas) == 1 else None),
        "question": _line(question) or None, "question_source": "title" if _line(question) else None,
        "started": started, "finished": finished, "machine": machine,
        **{k: None for k in FIGURES}, "tokens": tokens,
        "measured": {k: "measured" if k == "tokens" and tokens is not None else "unknown"
                     for k in FIGURES},
        "state": "finished", "proposed_outcome": outcome, "finding": finding,
        "evidence": list(dict.fromkeys(evidence)), "depends_on": [], "also_used_by": None,
        "ruling": None, "changes": [],
        "notes": ["recorded by the session that ran it, outside a shift"],
    }
    errs = validate(row)
    if not evidence:
        errs.append("no evidence: give the results PR or file")
    if not question:
        errs.append("no question")
    if not finding:
        errs.append("no finding")
    if started and started > finished:
        errs.append("started after it finished")
    if errs:
        raise ValueError("; ".join(errs))
    return row


def _urls(counters: dict, step: str) -> list[str]:
    """The PRs and issues the step's `.done` named."""
    out = (counters.get("outcomes") or {}).get(step) or {}
    return [u for u in [*(out.get("prs") or []), *(out.get("issues") or [])] if _links([u])]


def _bare(name: str) -> str:
    """A campaign's id without the `<organ>:` prefix a brief may give it."""
    return name.split(":")[-1]


def _programmes(slot: Path, mind: Path | None, names: list[str]) -> dict[str, str | None]:
    """{campaign as the brief names it: its programme}: from its `<organ>:`
    prefix, else the board that holds it, else its line in the digest."""
    out = {n: next((o for o in AREAS if n.startswith(f"{o}:")), None) for n in names}
    if None in out.values():
        camps, said = pa.board(mind), _digest_said(slot)
        for n in [n for n, o in out.items() if o is None]:
            camp = pa.resolve(camps, n)
            out[n] = camp["organ"] if camp else said.get(n, (None,))[0]
    return out


def _digest_said(slot: Path) -> dict[str, tuple[str, str]]:
    """{campaign: (programme, state)} from the shift's own digest, which read
    the boards at the close (`PROCESS.digest_line`)."""
    try:
        digest = (Path(slot) / "digest.md").read_text(encoding="utf-8")
    except OSError:
        return {}
    return {n: (organ, state) for n, organ, state in _DIGEST_LINE.findall(digest)}


def _held_steps(counters: dict) -> dict[str, str]:
    """{step: why it did not start}, the surest record last: a claim gate, a
    failed launch, a refusal, then what the last tick that planned it said."""
    out = {Path(p).stem: str(why) for p, why in
           ((counters.get("backlog_gates") or {}).get("origin") or {}).items()}
    out |= {w.get("task"): "launch failed" for w in counters.get("workers") or []
            if w.get("exits") == ["launch-failed"]}
    out |= {r.get("task"): str(r.get("why") or r.get("class"))
            for r in counters.get("refusals") or []}
    out |= {t: f"{r['why']} (last at {r['at']})"
            for t, r in (counters.get("passed_over") or {}).items()}
    return out


def _nothing_ran(slot: Path, brief: dict, counters: dict, programme: str | None,
                 names: list[str]) -> dict:
    """The row of one programme that ran no step: why each campaign the brief
    names for it ran none, from what the shift recorded (`_held_steps`), else
    the campaign's line in the digest."""
    said, held = _digest_said(slot), _held_steps(counters)
    prefixes = {n: pa.step_id(programme or "", _bare(n), "") for n in names}
    owner = {t: max((p for p in prefixes.values() if t.startswith(p)), key=len, default="")
             for t in held if t}        # campaigns `a` and `a-b` both prefix a step of `a-b`
    why = []
    for n in names:
        mine = [f"{t}: {w}" for t, w in held.items() if owner.get(t) == prefixes[n]]
        state = said.get(n, (None, ""))[1]
        ready = re.match(r"(\S+) ready; runs;", state)
        if mine:
            why += mine
        elif ready:
            why.append(f"{n}: {ready.group(1)} was eligible when the shift closed but was never "
                       "picked; the reason was not saved")
        else:
            why.append(f"{n}: {state or 'the reason was not saved'}")
    if pa.brief_module().is_shadow(brief):
        why = ["shadow shift: steps are proposed, never run"]
    return {"id": f"{Path(slot).name}/{programme or pa.PROCESS.NAME}", "slot": Path(slot).name,
            "kind": NOTHING_RAN, "programme": programme, "campaigns": names,
            "reason": _line("; ".join(why))}


def rows(slot: Path, mind: Path | None, brief: dict, counters: dict,
         report_file: Path | None = None, dropped: list | None = None) -> list[dict]:
    """The shift's whole rows, [] for a brief without an Adaptation block:
    one per step that ran, then one per programme the brief names that ran
    none. `report_file` stands in for the worker's report (a backfill). A row
    that cannot be built is named in `dropped` (raises without one)."""
    names = pa.named(brief)
    if not names:
        return []
    out, ran = [], []           # ran: (campaign, its programme), a dropped row's too
    for step, pick in (counters.get("picks") or {}).items():
        if not pick.get("step") or not (workers := _workers(counters, step)):
            continue
        ran.append((_bare(str(pick.get("campaign") or "")),
                    pick.get("organ") if pick.get("organ") in AREAS else None))
        try:
            out.append(_experiment(slot, mind, counters, step, pick, workers, report_file))
        except Exception as e:  # noqa: BLE001 — one bad row never costs the others
            _drop(dropped, step, f"{type(e).__name__}: {e}")
    of = {n: p or dict(ran).get(_bare(n)) for n, p in _programmes(slot, mind, names).items()}
    for p in dict.fromkeys(of.values()):
        if p in {organ for _, organ in ran}:
            continue
        try:
            out.append(_nothing_ran(slot, brief, counters, p, [n for n in names if of[n] == p]))
        except Exception as e:  # noqa: BLE001 — as above
            _drop(dropped, p or pa.PROCESS.NAME, f"{type(e).__name__}: {e}")
    return out


# --- reading ------------------------------------------------------------------------------

def _overtaken(quiet: dict, others: list[dict]) -> bool:
    """Whether every campaign of a `nothing-ran` row is in another row of its
    slot; a programme no board could name matches either."""
    seen = {(r.get("programme"), _bare(c)) for r in others if r.get("slot") == quiet["slot"]
            for c in r.get("campaigns") or [r.get("campaign") or ""]}
    mine = quiet["programme"]
    return all(any(c == _bare(name) and (p == mine or None in (p, mine)) for p, c in seen)
               for name in quiet["campaigns"])


def current(rows: list[dict]) -> list[dict]:
    """`rows` as a reader should see them: without a `nothing-ran` row whose
    slot and programme also has an experiment (its step ran after all)."""
    ran = [r for r in rows if r.get("kind") == EXPERIMENT and not validate(r)]
    keys = {(r["slot"], r["programme"]) for r in ran}
    return [r for r in rows if r.get("kind") != NOTHING_RAN or validate(r)
            or not ((r["slot"], r["programme"]) in keys if r["programme"]
                    else _overtaken(r, ran))]


# --- writing ------------------------------------------------------------------------------

def _drop(dropped: list | None, name: str, why: str) -> None:
    """Note one row left out, or raise when the caller keeps no such list."""
    if dropped is None:
        raise ValueError(f"{name}: {why}")
    dropped.append(f"{name}: {why}"[:300])


def amend(old: dict | None, new: dict) -> dict | None:
    """What to upsert so the stored row `old` gains what `new` knows, or None
    when it adds nothing. An unknown value is left out, a link list only
    grows, and the first reason and question stand."""
    if not old:
        return new
    if new["kind"] == NOTHING_RAN:
        return None
    out = {k: v for k, v in new.items() if v is not None
           and not (k in ("question", "question_source") and old.get("question"))}
    for k in LINKS:
        out[k] = list(dict.fromkeys([*(old.get(k) or []), *new[k]]))
    out["measured"] = {k: (old.get("measured") or {}).get(k, v) if v == "unknown" else v
                       for k, v in new["measured"].items()}
    out = {k: v for k, v in out.items() if v != old.get(k)}
    return {KEY: new[KEY], **out} if out else None


def updates(new_rows: list[dict], stored: dict[str, dict],
            dropped: list | None = None) -> list[dict]:
    """The upsert rows for `new_rows` over `stored` ({id: row}). A row that
    would not validate is named in `dropped` (raises without one). A
    `nothing-ran` row whose campaigns the slot's stored rows already answer
    for is not added: a rerun that cannot read a board names them anew."""
    out = []
    for new in new_rows:
        old = stored.get(new[KEY])
        try:
            if not old and new["kind"] == NOTHING_RAN and _overtaken(new, list(stored.values())):
                continue
            row = amend(old, new)
            errs = validate({**(old or {}), **row}) if row else []
        except Exception as e:  # noqa: BLE001 — one bad row never costs the others
            row, errs = None, [f"{type(e).__name__}: {e}"]
        if errs:
            _drop(dropped, new[KEY], "; ".join(errs))
        elif row:
            out.append(row)
    return out


def _op(row: dict) -> dict:
    """The upsert of one row. Its link lists join what Mind main holds when the
    op is applied: the checkout read here can be behind it."""
    return {"op": "jsonl-upsert", "path": EXPERIMENTS_JSONL, "key": KEY, "row": row,
            "union": list(LINKS)}


def by_id(text: str) -> dict[str, dict]:
    """{id: row} of the file's rows that have an id."""
    return {r[KEY]: r for r in read(text)[0] if isinstance(r.get(KEY), str)}


def ops(slot: Path, mind: Path, brief: dict, counters: dict,
        dropped: list | None = None) -> list[dict]:
    """The Mind ops that record this shift's rows, over the Mind's file and
    what this shift has queued or committed already."""
    new = rows(slot, mind, brief, counters, dropped=dropped)
    if not new:
        return []
    import _mind_writer as mw  # noqa: E402 — `_contract` put the batch directory on the path
    text = mind_text(mind)
    for op in mw.committed_ops(slot) + [mw._op_of(f) for f in mw.pending_ops(slot)]:
        if op.get("path") == EXPERIMENTS_JSONL and KEY in (op.get("row") or {}):
            text = mw.jsonl_upsert(text, KEY, op["row"], LINKS)
    return [_op(r) for r in updates(new, by_id(text), dropped)]


def _latest(mind: Path, step: str) -> tuple[dict | None, str]:
    """(the step's latest experiment row, ""), or (None, why)."""
    found = [r for r in read(mind_text(mind))[0]
             if r.get("kind") == EXPERIMENT and r.get("step") == step]
    if not found:
        return None, f"no experiment row for {step} in {EXPERIMENTS_JSONL}"
    return max(found, key=lambda r: (str(r.get("slot"))[:10], r.get("started") or "",
                                     str(r.get("slot")))), ""


def ruling_op(mind: Path, step: str, ruling: str, source: str,
              day: str) -> tuple[dict | None, str]:
    """(the op that records the human's ruling on the step's latest row, what
    it does); (None, why) when the Mind holds no row of the step."""
    row, why = _latest(mind, step)
    if row is None:
        return None, f"{why}: ruling not added there"
    return (_op({KEY: row[KEY], "ruling": {"ruling": ruling.strip(), "source": source.strip(),
                                           "day": day}}),
            f"ruling added to experiment row {row[KEY]}")


def unruling_op(mind: Path, step: str) -> tuple[dict | None, str]:
    """(the op that clears the ruling of a withdrawn verdict from the step's
    latest row, what it does); (None, why) when there is none to clear."""
    row, why = _latest(mind, step)
    if row is None:
        return None, f"{why}: no ruling to clear"
    if not row.get("ruling"):
        return None, f"experiment row {row[KEY]} holds no ruling"
    return _op({KEY: row[KEY], "ruling": None}), f"ruling cleared from experiment row {row[KEY]}"
