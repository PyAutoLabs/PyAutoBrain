#!/usr/bin/env python3
"""The Homeostasis page's trend numbers (PyAutoBrain#906).

Reads the Homeostasis history (`_homeostasis_history.py`), the results of merged
fixes (`_homeostasis_recovery.py`) and the shift records, and works out what the
page's graphs show. No HTML here: `_homeostasis_charts.py` draws it.

The rules:

* **Only comparable days are plotted.** A day counts for a source when it was
  read whole and recorded its coverage (`_good`). Every other day is a gap.
* **A range needs history to fill it** (`window`): a comparable day no more than
  `SLACK` days before the range starts, and another as close to today.
* **Totals add up.** For each source, start + new + came back - went away +
  unclear + check changed = end (`flow`). A change across a different coverage is
  `changed`, never new or gone. A key one of the days cannot speak for is
  `unclear`; `doubt` counts every such key, since `unclear` is a net number.
* **A trend must survive its doubts.** "Fewer" and "more" are said only when the
  proven change is larger than the number of keys in doubt (`verdict`).
* **One period for every total** (`shared`). The checks added up in `demand` are
  all read on the same first and last day.
* **Going away is not a fix.** Only a finding whose merged fix was confirmed
  later counts as `fixed`, and only if the reading that missed it is later than
  that merge. Every render scans hygiene afresh, and its `source_at` is only the
  start of the scan's day, so there the render's own time counts. An imported day
  has no time and counts as the start of that day, so a same-day fix may be missed
  but never invented.

A workflow that also blocks a release is listed by two checks, and `demand` counts
it in each.

Standard library only, like every board helper.
"""

from __future__ import annotations

import sys
from datetime import date as Date, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _homeostasis_history as history  # noqa: E402

SCHEMA = 1
RANGES = (7, 30, 90)
#: Days a missing reading may push the start or the end of a range.
SLACK = 3
TOP = 5
#: The most shifts drawn, newest kept.
SHIFTS = 30

#: (id, title, sources). A source in none of them is shown as "other" once it
#: lists anything, so a new check can never be left out of the totals unseen.
KINDS = (
    ("skipped", "Skipped scripts", ("census",)),
    ("failing", "Failing checks", ("monitoring",)),
    ("release", "Release problems", ("release",)),
    ("slow", "Slow tests and scripts", ("timing",)),
    ("warnings", "Warnings in tests", ("noise",)),
    ("versions", "Old version limits", ("hygiene:deps", "hygiene:optdeps", "hygiene:extras")),
    ("settings", "Settings out of step", ("hygiene:config",)),
    ("docs", "Docs and tidiness", ("hygiene:refs", "hygiene:docstrings", "hygiene:escapes",
                                   "hygiene:crlf", "hygiene:docs", "hygiene:tokens")),
    ("files", "Generated files committed", ("hygiene:artifacts",)),
)
FLOWS = ("new", "back", "fixed", "alarm", "gone", "unclear", "changed", "doubt", "broken")


def _day(text: str) -> Date:
    return datetime.strptime(text, "%Y-%m-%d").date()


def _before(text: str, days: int) -> str:
    return (_day(text) - timedelta(days=days)).isoformat()


def _good(obs: dict | None) -> bool:
    return history.usable(obs) and obs.get("basis") is not None


def good_days(lines: list, source: str) -> list[str]:
    return [e["date"] for e in lines if _good(history._obs(e, source))]


def window(days: list[str], today: str, length: int) -> tuple[str, str] | None:
    """The comparable days that open and close a range of `length` days ending
    `today`, or None when the history cannot fill it."""
    first = _before(today, length)
    opens = [d for d in days if _before(first, SLACK) <= d <= first]
    closes = [d for d in days if _before(today, SLACK) <= d <= today]
    return (opens[-1], closes[-1]) if opens and closes else None


def shared(days: dict, today: str, length: int) -> tuple[str, str] | None:
    """The first and last day that let the most checks be added up over the same
    period, latest first on a tie. `days` is {source: its comparable days}."""
    first = _before(today, length)
    spans = [(a, b) for a in {d for v in days.values() for d in v if _before(first, SLACK) <= d <= first}
             for b in {d for v in days.values() for d in v if _before(today, SLACK) <= d <= today}]
    best = max(((sum(a in v and b in v for v in days.values()), b, a) for a, b in spans),
               default=(0, "", ""))
    return (best[2], best[1]) if best[0] else None


def kinds_of(lines: list) -> list[tuple]:
    """`KINDS`, plus "other" when a source outside them has listed anything."""
    known = {s for _i, _t, sources in KINDS for s in sources}
    other = sorted({s for e in lines for s, o in e["sources"].items()
                    if s not in known and o.get("keys")})
    return [*KINDS, *([("other", "Other findings", tuple(other))] if other else [])]


def _fixes(result: dict | None) -> dict:
    """{key: [(merged_at, "fixed" | "alarm")]} from the results of merged fixes."""
    out: dict = {}
    for e in (result or {}).get("episodes") or []:
        what = "alarm" if e["false_alarm"] else "fixed" if e["status"] == "confirmed" else ""
        if what and e.get("merged_at"):
            for key in e["keys"]:
                out.setdefault(key, []).append((e["merged_at"], what))
    return out


def flow(lines: list, source: str, start: str, end: str, fixes: dict) -> dict:
    """What moved in one source from `start` to `end`, both comparable days, as
    {start, end, days: [{date, <FLOWS>}]}. Each step compares two comparable
    days next to each other in the record."""
    days = [d for d in good_days(lines, source) if start <= d <= end]
    by = {e["date"]: history._obs(e, source) for e in lines}
    runs = history.spans(lines, source=source)
    out = []
    for a, b in zip(days, days[1:]):
        row = dict.fromkeys(FLOWS, 0)
        diff = len(by[b]["keys"]) - len(by[a]["keys"])
        step = history.compare(lines, source=source, start=a, end=b)
        if not step["comparable"]:
            row.update(changed=diff, broken=1)
            out.append({"date": b, **row})
            continue
        for key in step["appeared"]:
            n = next((i for i, r in enumerate(runs[key]) if r["first"] <= b <= r["last"]), 0)
            row["back" if n else "new"] += 1
        for key in step["gone"]:
            # Only its last disappearance can be the one a fix explains.
            own = None if source.partition(":")[0] == "hygiene" else by[b]["source_at"]
            read = own or by[b]["observed_at"] or ""
            whats = {w for at, w in fixes.get(key, ()) if at <= read} \
                if runs[key][-1]["last"] < b else set()
            row["fixed" if "fixed" in whats else "alarm" if "alarm" in whats else "gone"] += 1
        row.update(unclear=diff - step["net"], doubt=len(step["unknown"]) + len(step["carried"]))
        out.append({"date": b, **row})
    return {"start": len(by[start]["keys"]), "end": len(by[end]["keys"]), "days": out}


def _sum(flows: list) -> dict:
    return {f: sum(d[f] for x in flows for d in x["days"]) for f in FLOWS}


def kind_view(lines: list, kind: tuple, today: str, length: int, fixes: dict) -> dict:
    """One kind of finding over one range: its points, and what moved between
    the first and the last of them."""
    name, title, sources = kind
    common = set.intersection(*(set(good_days(lines, s)) for s in sources))
    by = {e["date"]: e for e in lines}
    full = window(sorted(common), today, length)
    first = full[0] if full else _before(today, length)
    days = sorted(d for d in common if d >= first)
    points = []
    for d in days:
        got = [history.listed(lines, source=s, date=d) for s in sources]
        points.append({"date": d, "value": sum(g["value"] for g in got),
                       "at_least": any(g["at_least"] for g in got)})
    out = {"id": name, "title": title, "points": points, "moved": None, "breaks": [],
           "now": None, "at_least": False, "why": "", "since": None, "partial": False}
    gaps = [g for s in sources if (g := history._gap(history._obs(by[today], s)))]
    if gaps:
        out["why"] = gaps[0]
    else:
        got = [history.listed(lines, source=s, date=today) for s in sources]
        out.update(now=sum(g["value"] for g in got), at_least=any(g["at_least"] for g in got))
    if len(days) > 1:
        flows = [flow(lines, s, days[0], days[-1], fixes) for s in sources]
        out["since"], out["moved"] = days[0], _sum(flows)
        out["breaks"] = sorted({d["date"] for x in flows for d in x["days"] if d["broken"]})
        out["partial"] = any(p["at_least"] for p in points)
    out["verdict"] = verdict(out)
    return out


def verdict(view: dict) -> str:
    """better, worse, level, early (one comparable day or none), unclear (its
    coverage changed, or the keys in doubt could reverse it) or unread (no reading today)."""
    moved = view["moved"]
    if view["now"] is None:
        return "unread"
    if moved is None:
        return "early"
    if view["breaks"]:
        return "unclear"
    net = moved["new"] + moved["back"] - moved["fixed"] - moved["alarm"] - moved["gone"]
    if moved["doubt"] and abs(net) <= moved["doubt"]:
        return "unclear"
    return "worse" if net > 0 else "better" if net else "level"


def demand(lines: list, kinds: list, today: str, length: int, fixes: dict) -> dict:
    """New findings against those that went away, over the checks read on both
    the first and the last day of the period. The rest are named in `left_out`."""
    flows, left = [], []
    every = {s: good_days(lines, s) for _i, _t, sources in kinds for s in sources}
    span = shared(every, today, length)
    by_day = {e["date"]: e for e in lines}
    for name, _title, sources in kinds:
        for s in sources:
            if span and span[0] in every[s] and span[1] in every[s]:
                partial = any(history._blind(history._obs(by_day[d], s))
                              for d in every[s] if span[0] <= d <= span[1])
                flows.append(dict(flow(lines, s, *span, fixes), partial=partial))
            else:
                left.append((name, s))
    by: dict = {}
    for x in flows:
        for d in x["days"]:
            row = by.setdefault(d["date"], dict.fromkeys(FLOWS, 0))
            for f in FLOWS:
                row[f] += d[f]
    return {"sources": len(flows), "since": span[0] if flows else None,
            "until": span[1] if flows else None, "partial": any(x["partial"] for x in flows),
            "start": sum(x["start"] for x in flows), "end": sum(x["end"] for x in flows),
            "moved": _sum(flows), "days": [{"date": d, **by[d]} for d in sorted(by)],
            "left_out": list(dict.fromkeys(n for n, _s in left))}


def _grouped(items: dict, pick) -> list:
    """One entry per cause, from {key: value}: (a key, how many share it, `pick`
    of their values)."""
    groups: dict = {}
    for key in sorted(items):
        groups.setdefault(history.cause_of(key), []).append(key)
    return [(keys[0], len(keys), pick([items[k] for k in keys])) for keys in groups.values()]


def waiting(lines: list, kinds: list, today: str, shifts: list, result: dict | None,
            closed: dict | None = None) -> dict:
    """What is still listed today: how much, the oldest, what shifts put off most
    often, what came back, and what may deserve one lasting fix (`_turns.prevention`,
    with `closed`: how often a task for it was closed)."""
    ages, returned, unread, short = {}, {}, [], False
    for name, _title, sources in kinds:
        for s in sources:
            got = history.ages(lines, source=s, date=today)
            if got["value"] is None:
                unread.append(name)
                continue
            short |= history.listed(lines, source=s, date=today)["at_least"]
            for key, age in got["value"].items():
                if key not in ages or age["days"] > ages[key]["days"]:
                    ages[key] = age
            runs = history.spans(lines, source=s)
            returned.update({k: len(runs[k]) - 1 for k in got["value"] if len(runs[k]) > 1})
    for e in (result or {}).get("episodes") or []:
        if e["status"] == "came-back":
            returned.update({k: max(1, returned.get(k, 0)) for k in e["keys"] if k in ages})
    lists = [set(map(history.cause_of, s["deferred"])) for s in shifts if s["deferred"] is not None]
    put_off = {k: n for k in ages if (n := sum(history.cause_of(k) in one for one in lists)) > 1}
    old = _grouped(ages, lambda v: max(v, key=lambda x: (x["days"], x["at_least"])))
    old.sort(key=lambda g: (-g[2]["days"], g[0]))
    off = sorted(_grouped(put_off, max), key=lambda g: (-g[2], g[0]))
    back = sorted(_grouped(returned, max), key=lambda g: (-g[2], g[0]))
    history._batch()
    import _turns
    prevent = _turns.prevention(sorted(ages), closed or {}, returned)
    return {"prevent_total": len(prevent), "prevent": prevent[:TOP],
            "prevent_read": closed is not None,
            "findings": len(ages), "problems": len(old), "at_least": short or bool(unread),
            "unread": list(dict.fromkeys(unread)),
            "over_30": sum(g[2]["days"] > history.OVER_DAYS for g in old),
            "minimums": sum(g[2]["at_least"] for g in old),
            "oldest": [{"key": k, "findings": n, **v} for k, n, v in old[:TOP]],
            "lists": len(lists), "put_off_total": len(off),
            "put_off": [{"key": k, "findings": n, "times": v} for k, n, v in off[:TOP]],
            "returned_total": len(back),
            "returned": [{"key": k, "findings": n, "times": v} for k, n, v in back[:TOP]]}


def shift_rows(shifts: list) -> list[dict]:
    """Completed shifts, oldest first. Review time only where the whole shift was
    maintenance, because a shared one was timed as a whole."""
    done = [s for s in shifts if s["state"] == "completed"]
    return [{"slot": s["slot"], "date": s["started"].strftime("%Y-%m-%d") if s["started"] else "",
             "tokens": s["tokens"],
             "put_off": len(s["deferred"]) if s["deferred"] is not None else None,
             "merged": sum(t["now"] == "merged" for t in s["tasks"]),
             "review_minutes": None if s["combined"] else s["review_actual"]}
            for s in reversed(done)]


def achievements(result: dict | None) -> list | None:
    """The latest confirmed fixes, or None when the results could not be read."""
    if not result or result.get("error"):
        return None
    good = [e for e in result["episodes"] if e["status"] == "confirmed" and not e["false_alarm"]]
    good.sort(key=lambda e: (e["confirmed_on"] or "", e["merged_at"] or ""), reverse=True)
    return [{"key": e["keys"][0], "findings": len(e["keys"]), "pr": e["prs"][0] if e["prs"] else "",
             "merged_at": e["merged_at"], "confirmed_on": e["confirmed_on"]} for e in good[:TOP]]


def build(lines: list, shifts: list, result: dict | None, turns: dict | None = None) -> dict:
    """`turns`: the activity reader's `turns_of`; its `closed` map stays out of
    the published numbers."""
    if not lines:
        raise ValueError("no history")
    today, kinds, fixes = lines[-1]["date"], kinds_of(lines), _fixes(result)
    comparable = {s: good_days(lines, s) for _i, _t, sources in kinds for s in sources}
    every = {d for days in comparable.values() for d in days}
    ranges, views = [], {}
    for n in RANGES:
        ready = any(window(d, today, n) for d in comparable.values())
        ranges.append({"days": n, "ready": ready, "from": None if ready else min(
            (max(_before(d, -n), _before(today, -1)) for d in every
             if _before(d, -n - SLACK) > today), default=None)})
    for n in [r["days"] for r in ranges if r["ready"]] or [RANGES[0]]:
        views[n] = {"kinds": [kind_view(lines, k, today, n, fixes) for k in kinds],
                    "demand": demand(lines, kinds, today, n, fixes)}
    rows = shift_rows(shifts)
    return {"today": today, "began": min(every, default=None), "ranges": ranges, "views": views,
            "fixes_read": achievements(result) is not None,
            "waiting": waiting(lines, kinds, today, [s for s in shifts if s["state"] == "completed"],
                               result, (turns or {}).get("closed")),
            "turns": {k: v for k, v in turns.items() if k != "closed"} if turns else None,
            "shifts": rows[-SHIFTS:], "shifts_total": len(rows),
            "achievements": achievements(result)}


def collect(path: Path, activity: dict) -> dict:
    """`build`, failing soft: the page then says the trends could not be read."""
    try:
        return build(history.read_history(Path(path)), activity.get("shifts") or [],
                     activity.get("fixes"), activity.get("turns"))
    except Exception as exc:  # noqa: BLE001 — this page never stops the board
        return {"error": exc.__class__.__name__}


def feed(trends: dict) -> dict:
    """trends.json: every number the graphs show."""
    return {"schema_version": SCHEMA, **trends}
