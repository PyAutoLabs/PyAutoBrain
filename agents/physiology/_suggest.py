"""agents/physiology/_suggest.py — what Adaptation could try next, ranked, with reasons.

`suggest` reads what is already measured and returns bounded questions nobody has answered:

- `speed` (Pulse): the largest step of a likelihood's breakdown, one per family and device;
- `check` (Pulse): a likelihood with no property record (repeatable, finite, smooth);
- `gradient` (Pulse): a gradient check that failed for a reason nobody has established;
- `sampler` (Insight): a sampler with no recorded run, or tried at one setting that is often
  rejected.

Each has a question, a first experiment, a decision rule and a stopping rule fixed before anything
runs, and four small scores with their reasons: value, unknown, cost and relevance. The order is
`2 x value + unknown + cost + relevance`; the scores only sort the list and measure nothing.

A suggestion is `held`, with why, when its topic is closed (`config/adaptation_suggestions.yaml`),
when an earlier self-directed experiment answered it, when repeats stopped changing the answer
(`STOP_AFTER`), or when this machine cannot run it. Each programme informs the other: Insight's
fits raise the likelihoods they use, and Pulse's gradient results set the relevance of samplers
that need gradients.

Reads committed files only (the boards' snapshots, the Mind): no network, no subprocess, no write.
Stdlib and `yaml` only.
"""

from __future__ import annotations

import datetime as _dt
import json
import re
import shutil
import statistics
from pathlib import Path

import process_adaptation as pa
from _contract import BRAIN_HOME

CLOSED_FILE = BRAIN_HOME / "config" / "adaptation_suggestions.yaml"
#: The board name a brief gives to let Adaptation take the top suggestion.
SELF_DIRECTED = pa.SELF_DIRECTED
#: The repo each programme's results PR goes to.
PRODUCERS = pa._load(CLOSED_FILE)["producers"]
SPEED, CHECK, GRADIENT, SAMPLER = "speed", "check", "gradient", "sampler"
#: Hosts whose timings Pulse compares; a likelihood's cost is read from these only.
HOSTS = {"hpc_ral_cpu": "cpu", "hpc_a100": "gpu"}
#: A step below this share of the breakdown cannot repay a change to it.
MIN_SHARE = 0.15
#: Steps adding up to more than this many calls overlap or are cumulative: no share is known.
MAX_SUM = 1.35
#: After this many answers in a row that agree, or say nothing, more runs are not worth it.
STOP_AFTER = 2
#: Evaluations one experiment needs: 20 alternating pairs; the standard property checks (the
#: epic plan's "about 600 to 650"); a step sweep at two points.
EVALUATIONS = {SPEED: 40, CHECK: 650, GRADIENT: 500}
#: Allowed for imports, compilation and building the dataset. A guess, not a measurement.
SETUP_MINUTES = 5
#: Reading, changing code, checking and the PR, for each experiment. Also a guess.
WORK_MINUTES = 25
SAMPLER_RUNS = 20
#: A sampler accepted at least this often is not suggested for other settings.
WELL_ACCEPTED = 0.9
#: Sampler families that need gradients.
GRADIENT_WORDS = ("hamiltonian", "gradient-based", "gradient hamiltonian", "nuts")
GRADIENT_SAMPLERS = ("nuts", "adam", "lion", "prodigy", "adabelief", "bfgs", "hmc")

#: The research area an experiment of each kind is recorded under.
AREA = {SPEED: "runtime", CHECK: "likelihood-properties", GRADIENT: "gradients",
        SAMPLER: "inference"}

NAMES = {"imaging": "imaging", "interferometer": "interferometer", "datacube": "datacube",
         "multi_dataset": "several-dataset", "multi_galaxy": "several-galaxy",
         "multi_galaxy_hard": "many-galaxy", "group": "group", "cluster": "cluster",
         "point_source_source": "point-source", "point_source_image": "point-source",
         "weak": "weak-lensing"}


# --- reading -------------------------------------------------------------------------------

def _json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _summary(root: Path, name: str) -> dict:
    data = _json(Path(root) / "snapshots" / f"{name}.json")
    found = data.get("summary") if isinstance(data, dict) else None
    return found if isinstance(found, dict) else {}


def has_gpu() -> bool:
    """Whether this machine shows an NVIDIA GPU. A cloud session has none."""
    return shutil.which("nvidia-smi") is not None


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(text).lower()).strip("-")


def _day(stamp) -> _dt.date | None:
    try:
        return _dt.date.fromisoformat(str(stamp)[:10])
    except ValueError:
        return None


def _family(record: dict) -> tuple[str, str]:
    of = record.get("likelihood") or {}
    return str(of.get("dataset_type") or ""), str(of.get("variant") or "")


def _name(family: tuple[str, str]) -> str:
    dataset, variant = family
    what = {"mge": "Gaussian-light (MGE)", "delaunay_nn": "Delaunay natural-neighbour",
            "delaunay": "Delaunay"}.get(variant, variant.replace("_", "-"))
    return f"{NAMES.get(dataset, dataset.replace('_', ' '))} {what}".strip()


def _standard(pulse: dict) -> list[dict]:
    """Current records of each default likelihood at the standard source size."""
    return [r for r in pulse.get("records") or [] if isinstance(r, dict)
            and r.get("status") == "current" and r.get("regime") == "standard"
            and r.get("model_variant") == "default" and isinstance(r.get("likelihood"), dict)]


def _seconds(record: dict) -> float | None:
    """Seconds per call on its own: the record's metric, else the single-call time."""
    values = record.get("values") or {}
    for key in (record.get("metric"), "single_jit_median", "single_jit_block"):
        value = values.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0:
            return float(value)
    return None


def _steps(record: dict, call: float) -> tuple[list[tuple[str, float]], float]:
    """([(step, share of the call)], largest first; the steps' sum over `call`). Shares are of
    whichever is longer, the call or the sum, so they never add up to more than the call."""
    steps = {k.removeprefix("steps."): v for k, v in (record.get("values") or {}).items()
             if k.startswith("steps.") and isinstance(v, (int, float)) and v > 0}
    total = sum(steps.values())
    return (sorted(((k, v / max(total, call)) for k, v in steps.items()),
                   key=lambda s: (-s[1], s[0])), total / call)


def _costs(records: list[dict]) -> dict[tuple, float]:
    """{(family, instrument, device): seconds per call} of the optimal set-ups."""
    out: dict[tuple, float] = {}
    for r in records:
        device = HOSTS.get(r.get("host_class"))
        if r.get("measurement") == "runtime" and r.get("class") == "optimal" and device:
            seconds = _seconds(r)
            if seconds:
                key = (_family(r), str(r.get("instrument")), device)
                out[key] = min(seconds, out.get(key, seconds))
    return out


def _fits(insight: dict) -> dict[tuple[str, str], dict[str, int]]:
    """{family: {sampler: recorded fits}} of Insight's lens fits."""
    out: dict = {}
    for r in insight.get("records") or []:
        if isinstance(r, dict) and r.get("likelihood") and not r.get("archived"):
            of = out.setdefault(_family(r), {})
            of[str(r.get("sampler"))] = of.get(str(r.get("sampler")), 0) + 1
    return out


# --- one suggestion ------------------------------------------------------------------------

def _scored(score: int, why: str) -> dict:
    return {"score": score, "why": why}


def _cost(minutes: float) -> dict:
    score = 3 if minutes <= 10 else 2 if minutes <= 20 else 1 if minutes <= pa.PILOT_CAP_MINUTES else 0
    return _scored(score, f"about {max(1, round(minutes))} minutes (estimate)")


def _make(kind: str, organ: str, name: str, *, question: str, value: dict, unknown: dict,
          minutes: float, relevance: dict, first: str, rule: str, stop: str, runs: int,
          terms: list[str], device: str = "cpu", evidence: list[str] = (), subject: str = "",
          topic: dict | None = None) -> dict:
    cost = _cost(minutes)
    return {"id": slug(name), "kind": kind, "programme": organ, "producer": PRODUCERS[organ],
            "question": question, "device": device, "minutes": round(minutes, 1),
            "value": value, "unknown": unknown, "cost": cost, "relevance": relevance,
            "score": 2 * value["score"] + unknown["score"] + cost["score"] + relevance["score"],
            "first": first, "rule": rule, "stop": stop, "runs": runs,
            "evidence": list(evidence), "terms": terms, "subject": subject or slug(name),
            "topic": {"kind": kind, **(topic or {})}, "held": "", "prior": []}


def _age(record: dict, today: _dt.date) -> tuple[int, str]:
    day = _day(record.get("measured_at"))
    if day is None:
        return 1, "measurement date not recorded"
    days = (today - day).days
    return (2 if days >= 45 else 1 if days >= 14 else 0), f"measured {days} days ago"


def _relevance(fits: dict[str, int], what: str = "Insight has {n} recorded fits of it") -> dict:
    n = sum(fits.values())
    return _scored(2 if n >= 30 else 1 if n else 0,
                   what.format(n=n) if n else "no recorded Insight fit uses it")


def _repo_path(record: dict) -> str:
    path = (record.get("evidence") or {}).get("path")
    return f"{PRODUCERS['pulse']}/{path}" if path else ""


def _speed(records, costs, fits, today) -> list[dict]:
    """One per family, device and large step: the middle instrument by cost says what a gain is
    worth, the quickest one with the same large step is where to try it first."""
    found: dict[tuple, dict[str, dict]] = {}
    for r in records:
        device = HOSTS.get(r.get("host_class"))
        if r.get("measurement") == "breakdown" and r.get("class") == "optimal" and device:
            found.setdefault((_family(r), device), {})[str(r.get("instrument"))] = r
    rows = []
    for (family, device), by_instrument in sorted(found.items()):
        timed = sorted((costs[(family, i, device)], i) for i in by_instrument
                       if (family, i, device) in costs)
        if not timed:
            continue
        read = {i: _steps(by_instrument[i], c) for c, i in timed}
        usable = [(c, i) for c, i in timed if read[i][0] and read[i][1] <= MAX_SUM]
        bad = "" if usable else (
            f"breakdown not usable — its steps add up to {read[timed[0][1]][1]:.1f} calls, so they "
            "overlap; it needs a breakdown that separates them")
        timed = usable or [t for t in timed if read[t[1]][0]]
        if not timed:
            continue
        cost, middle = timed[len(timed) // 2]
        for rank, (step, share) in enumerate(read[middle][0][:1 if bad else 3]):
            if share < MIN_SHARE:
                continue
            bench_cost, bench = next((c, i) for c, i in timed
                                     if dict(read[i][0]).get(step, 0) >= MIN_SHARE)
            rows.append((family, device, rank, step, share, cost, middle, bench_cost, bench,
                         by_instrument[middle], bad))
    out = []
    for family, device, rank, step, share, cost, middle, bench_cost, bench, record, bad in rows:
        # The saving is compared with the other likelihoods on the same device.
        savings = sorted(r[4] * r[5] for r in rows if r[1] == device)
        below = sum(s <= share * cost for s in savings) / len(savings)
        score = 3 if below > 2 / 3 else 2 if below > 1 / 3 else 1
        limit = f"at most {1 / (1 - share):.1f} times faster" if share < 0.95 else \
            "nearly all of the call"
        aged, when = _age(record, today)
        out.append(_make(
            SPEED, "pulse", f"speed-{'-'.join(family)}-{device}-{slug(step)[:40]}",
            question=(f"Can '{step}' be made faster in the {_name(family)} likelihood on "
                      f"{device.upper()}, without changing the answer?"),
            value=_scored(score, f"{share:.0%} of the call on {middle}, which takes "
                                 f"{cost:.3g} s; removing it all would make it {limit}"),
            unknown=_scored(max(0, aged - rank), f"{when}; no Adaptation experiment has tried it"),
            minutes=SETUP_MINUTES + EVALUATIONS[SPEED] * bench_cost / 60,
            relevance=_relevance(fits.get(family, {})), device=device,
            first=(f"Read the breakdown and the notes below, then change this step only. Time old "
                   f"and new code on {bench} in {EVALUATIONS[SPEED] // 2} alternating pairs on "
                   "one machine, after compiling."),
            rule=("Yes: the whole call is at least 10% faster (median of the pairs) and every log "
                  "likelihood agrees within the likelihood's committed tolerance. No: under 3% "
                  "faster, slower, or the answer moved. Otherwise unclear."),
            stop="The pairs are done, or the time limit is reached.",
            runs=EVALUATIONS[SPEED] // 2, evidence=[p for p in [_repo_path(record)] if p],
            terms=[family[1], family[0], *re.findall(r"[a-z]{5,}", step.lower())],
            subject=f"speed-{'-'.join(family)}-{device}",
            topic={"family": family, "device": device}))
        out[-1]["held"] = bad
    return out


def _local(costs: dict, family: tuple[str, str]) -> tuple[float, str] | None:
    """(seconds, instrument) of the family's quickest instrument on a CPU."""
    return min(((s, i) for (f, i, d), s in costs.items() if f == family and d == "cpu"),
               default=None)


def _check(records, costs, fits) -> list[dict]:
    """A property check for each family with no property record at all."""
    done = {_family(r) for r in records if r.get("measurement") == "properties"}
    out = []
    for family in sorted({f for f, _i, _d in costs} - done):
        quickest = _local(costs, family)
        if quickest is None:
            continue
        seconds, instrument = quickest
        out.append(_make(
            CHECK, "pulse", f"check-{'-'.join(family)}",
            question=(f"Is the {_name(family)} likelihood repeatable, finite across its priors "
                      "and smooth?"),
            value=_scored(2, "a search assumes all three, and nobody has checked"),
            unknown=_scored(3, "no property record for this likelihood"),
            minutes=SETUP_MINUTES + EVALUATIONS[CHECK] * seconds / 60,
            relevance=_relevance(fits.get(family, {})),
            first=(f"Run the standard property checks on {instrument}, its quickest instrument. "
                   "If its script has no --properties option, add one as "
                   "scripts/weak/isothermal/likelihood_runtime.py does."),
            rule=("Yes: repeatability, prior_finite and smoothness all pass. No: any fails. "
                  "Unclear: any is inconclusive or not measured, and none fails."),
            stop="One record is written. The checks fix their own points and draws.",
            runs=1, terms=[family[1], family[0], "smooth", "propert"],
            topic={"family": family}))
    return out


def _block_matches(block, record: dict) -> bool:
    """Whether a `gradient_notes.yaml` likelihood block selects a record."""
    def has(want, got) -> bool:
        return want is None or got in (want if isinstance(want, list) else [want])
    if isinstance(block, list):
        return any(_block_matches(b, record) for b in block)
    if not isinstance(block, dict):
        return False
    dataset, variant = _family(record)
    return (has(block.get("dataset_type"), dataset) and has(block.get("variant"), variant)
            and has(block.get("instrument"), record.get("instrument"))
            and has(block.get("device"), HOSTS.get(record.get("host_class")))
            and has(block.get("model_variant"), record.get("model_variant")))


def _explained(record: dict, notes: list[dict]) -> bool:
    """Whether every note Pulse holds on a failed gradient names an established cause."""
    mine = [n for n in notes if isinstance(n, dict) and _block_matches(n.get("likelihood"), record)]
    return bool(mine) and all(n.get("cause_known") is True for n in mine)


def _gradient(records, costs, fits, notes) -> list[dict]:
    """One per family whose gradient check fails for a reason nobody has established."""
    failing: dict[tuple, list[dict]] = {}
    for r in records:
        if r.get("measurement") == "gradient" and (r.get("gradient") or {}).get("fd_status") == "fail" \
                and not _explained(r, notes):
            failing.setdefault(_family(r), []).append(r)
    out = []
    for family, rows in sorted(failing.items()):
        quickest = _local(costs, family)
        if quickest is None:
            continue
        classes = [c for r in rows for c in (r["gradient"].get("fd_sweep_classes") or [])]
        wrong = "mismatch" in classes
        where = ", ".join(sorted({str(r.get("instrument")) for r in rows}))
        by_gradient = {s: n for s, n in fits.get(family, {}).items()
                       if any(w in s for w in GRADIENT_SAMPLERS)}
        out.append(_make(
            GRADIENT, "pulse", f"gradient-{'-'.join(family)}",
            question=(f"Why does the gradient check fail on the {_name(family)} likelihood "
                      f"({where})?"),
            value=_scored(3 if wrong else 2,
                          "the gradient settles on a different value from finite differences"
                          if wrong else "the likelihood looks rough at the test point"),
            unknown=_scored(3, "Pulse records no established cause"),
            minutes=SETUP_MINUTES + EVALUATIONS[GRADIENT] * quickest[0] / 60,
            relevance=_relevance(by_gradient, "Insight has {n} recorded gradient-based fits of it"),
            first=("Treat any filed cause as a guess. Reproduce the failure, measure the slope on "
                   "each side of the test point, then remove the suspected cause in the test "
                   "process only and see whether the check passes."),
            rule=("Yes (cause found): removing one thing makes the check pass, and putting it back "
                  "makes it fail again. No: the suspected cause is ruled out. Otherwise unclear."),
            stop="The suspected cause is confirmed or ruled out.",
            runs=2, evidence=[p for p in map(_repo_path, rows[:3]) if p],
            terms=[family[1], family[0], "gradient"], topic={"family": family}))
    return out


def _acceptance(path: Path) -> tuple[int, int, float] | None:
    """(accepted, judged, median seconds) of one record shard."""
    data = _json(path)
    rows = data.get("records") if isinstance(data, dict) else data
    rows = [r for r in rows or [] if isinstance(r, dict)]
    judged = [r for r in rows
              if (r.get("scientific") or {}).get("acceptance") in ("accepted", "rejected")]
    seconds = [s for r in rows if isinstance(s := (r.get("timings") or {}).get("total_s"),
                                             (int, float)) and s > 0]
    if not judged or not seconds:
        return None
    good = sum(r["scientific"]["acceptance"] == "accepted" for r in judged)
    return good, len(judged), statistics.median(seconds)


def _sampler(root: Path, fit: dict, pulse_records: list[dict]) -> list[dict]:
    shards = [s for s in fit.get("record_shards") or []
              if isinstance(s, dict) and str(s.get("id")).count("/") == 4]
    ids = [str(s["id"]).split("/") for s in shards]
    run = {i[2] for i in ids}
    checks = [r for r in pulse_records if r.get("measurement") == "gradient"]
    usable = {_family(r) for r in checks if (r.get("gradient") or {}).get("fd_status") == "pass"}
    every = {_family(r) for r in checks}
    needs = _scored(1 if usable else 0, f"it needs gradients, and Pulse's check passes for "
                                        f"{len(usable)} of {len(every)} likelihoods")
    free = _scored(1, "it needs no gradients, so it can be used with every likelihood")
    out = []
    candidates = _json(Path(root) / "sampler_candidates.json")
    for c in candidates if isinstance(candidates, list) else []:
        if not isinstance(c, dict) or not c.get("id"):
            continue
        key = slug(c["id"]).replace("-", "_")
        if any(name == key or name.startswith(key + "_") for name in run):
            continue
        ready = str(c.get("integration_status", "")).startswith("integrated")
        gradient = any(w in str(c.get("family", "")).lower() for w in GRADIENT_WORDS)
        out.append(_make(
            SAMPLER, "insight", f"sampler-{key}",
            question=(f"Does {c.get('name', key)} get the right answer on a problem whose answer is "
                      "known?"),
            value=_scored(2 if ready else 1, "the fitting library already runs it" if ready
                          else "the fitting library cannot run it yet, so this is a stand-alone trial"),
            unknown=_scored(3, "no recorded run"), minutes=SETUP_MINUTES + 15,
            relevance=needs if gradient else free,
            first=(f"{SAMPLER_RUNS // 2} runs with new seeds on a Gaussian whose evidence is known "
                   "exactly, before anything harder."),
            rule=(f"Yes: at least 9 of {SAMPLER_RUNS // 2} runs are within 1 of the exact ln Z (or "
                  "within 0.5 sigma of the exact posterior, if it gives no evidence). No: 5 or "
                  "fewer. Otherwise unclear. Failed runs count as wrong."),
            stop=f"{SAMPLER_RUNS // 2} runs, or the time limit.", runs=SAMPLER_RUNS // 2,
            evidence=[u for u in (c.get("paper_url"), c.get("code_url")) if u],
            terms=[key.split("_")[0]], topic={"sampler": key}))
    latest = max((i[0] for i in ids), default="")
    mine = [(i, s) for i, s in zip(ids, shards) if i[0] == latest and "jax_cpu" in i[4]]
    settings: dict[str, set[str]] = {}
    for i, _s in mine:
        settings.setdefault(i[2], set()).add(i[3])
    worst: dict[str, tuple] = {}
    for i, s in mine:
        if len(settings[i[2]]) != 1 or any(w in i[2] for w in ("bfgs", "multi_start")):
            continue    # optimisers are judged on another task
        path = Path(root) / "snapshots" / "fit" / str(s.get("path") or "")
        if ".." in Path(str(s.get("path") or "")).parts:
            continue
        got = _acceptance(path)
        if got and got[0] / got[1] < WELL_ACCEPTED:
            row = (got[0] / got[1], i[1], i[3], *got)
            worst[i[2]] = min(worst.get(i[2], row), row)
    for name, (rate, problem, setting, good, judged, seconds) in sorted(worst.items()):
        gradient = any(w in name for w in GRADIENT_SAMPLERS)
        out.append(_make(
            SAMPLER, "insight", f"settings-{name}",
            question=(f"Would other settings make {name} reliable on {problem}? It is accepted "
                      f"{rate:.0%} of the time at its only tested setting."),
            value=_scored(3 if seconds < 60 else 1, f"one run took {seconds:.0f} s on RAL"
                          + (", so a reliable setting would be useful" if seconds < 60 else "")),
            unknown=_scored(2, f"one setting tested ({setting}): {good} of {judged} accepted"),
            minutes=SETUP_MINUTES + 2 * SAMPLER_RUNS * seconds / 60,
            relevance=needs if gradient else free,
            first=(f"Name one changed setting. Run it and the old setting on {problem} with the "
                   f"same {SAMPLER_RUNS} new seeds, alternating."),
            rule=("Yes: the new setting is accepted on at least 5 more seeds than the old one. No: "
                  "it gains 1 or fewer. Otherwise unclear. A failed run counts as rejected."),
            stop=f"{SAMPLER_RUNS} seeds at each setting, or the time limit.",
            runs=2 * SAMPLER_RUNS, terms=[name.split("_")[0]], topic={"sampler": name}))
    return out


# --- holding back ----------------------------------------------------------------------------

def _closed_entries(path: Path) -> list[dict]:
    return [e for e in pa._load(path).get("closed") or [] if isinstance(e, dict)]


def _closed(s: dict, entries: list[dict], active: set[str]) -> str:
    """Why a human ruling or an earlier answer closes this topic, or ""."""
    topic = s["topic"]
    for e in entries:
        of = e.get("likelihood") or {}
        dataset, variant = topic.get("family") or ("", "")
        if (e.get("kind") == topic["kind"] and str(e.get("campaign") or "") not in active
                and of.get("dataset_type") in (None, dataset)
                and of.get("variant") in (None, variant)
                and e.get("device") in (None, topic.get("device"))
                and e.get("sampler") in (None, topic.get("sampler"))):
            return f"closed — {e.get('why')} ({e.get('source')})"
    return ""


def _step(row: dict) -> str:
    step, organ = str(row.get("step") or ""), str(row.get("programme") or "")
    prefix = pa.step_id(organ, SELF_DIRECTED, "")
    return prefix + pa.bare_task(organ, step) if step.startswith(prefix) else step


def _history(rows: list[dict], step_prefix: str) -> list[dict]:
    """Experiment rows whose step starts so, oldest first. A step with its prefix twice is
    read as if it had it once (`process_adaptation.bare_task`)."""
    rows = [{**r, "step": _step(r)} for r in rows]
    return sorted((r for r in rows if r["step"].startswith(step_prefix)),
                  key=lambda r: str(r.get("started") or r.get("slot") or ""))


def _said(rows: list[dict]) -> list[str]:
    """The outcome of each experiment that gave one. A crash or a parked step answers nothing."""
    return [str(r["proposed_outcome"]) for r in rows if r.get("proposed_outcome")]


def _answered(s: dict, rows: list[dict]) -> str:
    """Why earlier self-directed experiments hold this back, or ""."""
    prefix = pa.step_id(s["programme"], SELF_DIRECTED, "")
    mine = [r for r in _history(rows, prefix + s["id"]) if r["step"] == prefix + s["id"]]
    settled = next((r for r in reversed(mine) if r.get("proposed_outcome") in ("yes", "no")), None)
    if settled:
        return (f"answered — {settled['proposed_outcome']} in {settled.get('slot')}: "
                f"{settled.get('finding') or 'no finding recorded'}")
    if len(said := _said(mine)) >= STOP_AFTER:
        return f"stop — {len(said)} attempts gave no clear answer; needs a different question"
    if len(failed := [r for r in mine if r.get("state") == "failed"]) >= STOP_AFTER:
        return f"failed — the worker failed {len(failed)} times, last in {failed[-1].get('slot')}; look at why"
    # Steps of one likelihood: two in a row without a gain end the search for one.
    related = _said(_history(rows, prefix + s["subject"] + "-"))
    if s["kind"] == SPEED and len(related) >= STOP_AFTER \
            and all(o != "yes" for o in related[-STOP_AFTER:]):
        return (f"stop — the last {STOP_AFTER} speed experiments on this likelihood gained "
                "nothing; returns are diminishing")
    return ""


def _attempts(s: dict, rows: list[dict]) -> int:
    step = pa.step_id(s["programme"], SELF_DIRECTED, s["id"])
    return len(_said([r for r in _history(rows, step) if r["step"] == step]))


def stopping(rows: list[dict]) -> list[dict]:
    """Every step whose last `STOP_AFTER` finished runs gave the same outcome."""
    by_step: dict[str, list[dict]] = {}
    for r in _history(rows, ""):
        if r.get("state") == "finished" and r.get("proposed_outcome"):
            by_step.setdefault(r["step"], []).append(r)
    return [{"step": step, "outcome": runs[-1]["proposed_outcome"], "runs": len(runs),
             "why": f"the last {STOP_AFTER} runs both said {runs[-1]['proposed_outcome']}"}
            for step, runs in sorted(by_step.items())
            if len(runs) >= STOP_AFTER
            and len({r["proposed_outcome"] for r in runs[-STOP_AFTER:]}) == 1]


def _notes(mind: Path | None, roots: dict[str, Path]) -> list[tuple[str, str]]:
    """[(repo path, searchable words)] of the notes a worker should read first."""
    places = [(roots[o], pa.BOARDS[o], d) for o in roots for d in ("knowledge", "tasks", "decisions")]
    if mind is not None:
        places += [(Path(mind), "PyAutoMind", f"draft/{d}") for d in ("bug", "research")]
    out = []
    for root, repo, folder in places:
        for path in sorted((Path(root) / folder).rglob("*.md")):
            try:
                with path.open(encoding="utf-8", errors="replace") as f:
                    head = next((ln for ln, _ in zip(f, range(80)) if ln.startswith("# ")), "")
            except OSError:
                continue
            if path.name != "README.md":
                out.append((f"{repo}/{path.relative_to(root).as_posix()}",
                            f"{path.stem} {head}".lower().replace("_", " ").replace("-", " ")))
    return out


def _prior(s: dict, notes: list[tuple[str, str]], limit: int = 5) -> list[str]:
    """The notes most likely to have answered it already: a guess by title, not a search."""
    terms = [t.lower().replace("_", " ") for t in s["terms"] if t]
    if not terms:
        return []
    hits = [(sum(t in text for t in terms), path) for path, text in notes if terms[0] in text]
    return [p for _n, p in sorted(hits, key=lambda h: (-h[0], h[1]))[:limit]]


# --- the list ---------------------------------------------------------------------------------

def suggest(mind: Path | None, roots: dict | None = None, *, gpu: bool | None = None,
            today: _dt.date | None = None, closed: Path | None = None) -> list[dict]:
    """Every suggestion, open ones first, best first. Ties go by id, so the order is stable."""
    import _experiments  # noqa: E402 — it imports process_adaptation, which imports this lazily
    at = pa.board_roots(mind, roots)
    today = today or _dt.datetime.now(_dt.timezone.utc).date()
    gpu = has_gpu() if gpu is None else gpu
    records = _standard(_summary(at["pulse"], "lens"))
    costs, fits = _costs(records), _fits(_summary(at["insight"], "lens"))
    notes = pa._load(Path(at["pulse"]) / "gradient_notes.yaml").get("notes")
    notes = notes.get("lens") if isinstance(notes, dict) else None
    found = (_speed(records, costs, fits, today) + _check(records, costs, fits)
             + _gradient(records, costs, fits, notes if isinstance(notes, list) else [])
             + _sampler(at["insight"], _summary(at["insight"], "fit"), records))
    rows = _experiments.current(_experiments.read(_experiments.mind_text(mind))[0]) \
        if mind is not None else []
    active = {f"{o}:{c.get('id')}" for o in at
              for c in pa._load(Path(at[o]) / pa.CAMPAIGNS_FILE).get("campaigns") or []
              if isinstance(c, dict) and c.get("status") == pa.ACTIVE}
    entries, library = _closed_entries(closed or CLOSED_FILE), _notes(mind, at)
    for s in found:
        s["held"] = _closed(s, entries, active) or _answered(s, rows) or s["held"]
        if not s["held"] and s["device"] == "gpu" and not gpu:
            s["held"] = "needs a GPU — this machine has none"
        if not s["held"] and s["minutes"] > pa.PILOT_CAP_MINUTES:
            s["held"] = (f"too long — about {s['minutes']:.0f} minutes, over the "
                         f"{pa.PILOT_CAP_MINUTES}-minute limit for one step")
        if not s["held"] and (n := _attempts(s, rows)):
            s["score"] -= s["unknown"]["score"]
            s["unknown"] = _scored(0, f"tried {n} time(s) without a clear answer")
        s["prior"] = _prior(s, library)
    return sorted(found, key=lambda s: (bool(s["held"]), -s["score"], s["id"]))


def plan(found: list[dict], minutes: float) -> tuple[list[dict], float]:
    """(the open suggestions a session of `minutes` can finish, the minutes they need), in rank
    order and one per likelihood or sampler. Each also needs `WORK_MINUTES` around its runs."""
    left, out, taken = minutes, [], set()
    for s in found:
        need = s["minutes"] + WORK_MINUTES
        if not s["held"] and need <= left and s["subject"] not in taken:
            out.append(s)
            taken.add(s["subject"])
            left -= need
    return out, round(sum(s["minutes"] for s in out), 1)


def tokens_for(rows: list[dict], minutes: float) -> tuple[int, int] | None:
    """(tokens, experiments they come from) for `minutes` of work at the rate past experiments
    used them; None when none recorded both."""
    rates = []
    for r in rows:
        try:
            took = (_dt.datetime.fromisoformat(r["finished"].replace("Z", "+00:00"))
                    - _dt.datetime.fromisoformat(r["started"].replace("Z", "+00:00")))
            if r["tokens"] and took.total_seconds() > 0:
                rates.append(r["tokens"] * 60 / took.total_seconds())
        except (KeyError, TypeError, AttributeError, ValueError):
            continue
    return (round(statistics.median(rates) * minutes, -3), len(rates)) if rates else None


# --- text -------------------------------------------------------------------------------------

def line(s: dict, n: int | None = None) -> str:
    head = f"{n}. " if n else ""
    out = [f"{head}{s['question']}", f"   id: {s['id']}  score: {s['score']}"]
    if s["held"]:
        return "\n".join([*out[:1], f"   id: {s['id']}", f"   held: {s['held']}"])
    out += [f"   {k}: {s[k]['score']} — {s[k]['why']}"
            for k in ("value", "unknown", "cost", "relevance")]
    return "\n".join(out)


def handoff(s: dict) -> str:
    """The whole suggestion, as the session that runs it reads it."""
    def bullets(items, none):
        return [f"- {i}" for i in items] or [f"- {none}"]
    return "\n".join([
        f"# {s['question']}", "", f"- id: {s['id']}", f"- programme: {s['programme']}",
        f"- results PR: {s['producer']}", f"- machine: {s['device']}",
        f"- time: {s['cost']['why']}; the limit for one step is {pa.PILOT_CAP_MINUTES} minutes",
        *([f"- held: {s['held']}"] if s["held"] else []), "",
        "## Why this one", "",
        *(f"- {k}: {s[k]['why']}" for k in ("value", "unknown", "relevance")), "",
        "## First experiment", "", s["first"], "",
        "## Decision rule", "", s["rule"], "", "## Stop when", "",
        f"{s['stop']} Runs: {s['runs']}.", "",
        "## Read first: it may already be answered", "",
        "Found by title only, so also search for others.", "",
        *bullets(s["prior"], "no note found by title"), "",
        "## Evidence it came from", "", *bullets(s["evidence"], "the board's snapshot"), "",
        "## Record the outcome", "",
        "In a shift, the worker's report does this. In any other session, run this once the results",
        "PR is open, also for a no or an unclear, or the question will be suggested again:", "",
        f"    pyauto-brain adaptation record {s['id']} --outcome yes|no|unclear \\",
        '        --finding "<one sentence>" --evidence <results PR url>', "",
        "It writes to the PyAutoMind checkout; commit and push that."]) + "\n"
