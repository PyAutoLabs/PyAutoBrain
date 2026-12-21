"""Board deltas for a maintenance shift — Phase 14.4 (PyAutoBrain#764).

What a maintenance shift changed on the boards, as a `## Board deltas`
section of its record:

- the keys each source lists, before and after (findings cleared or new);
- the no-run census entries removed or added;
- the hygiene count per mode;
- CI minutes, from Heart's daily `timings/gates.jsonl`.

`batch brief --new --maintenance --out <record>` saves the before snapshot
(`board_before.<slot>.json`, in the shift's maintain home beside `maintain.json`)
from the reads it already made. `batch deltas <record>` reads the same
sources again and appends the section; the next maintenance `brief --new`
does the same for the previous shift, as a backstop.

**CI minutes.** The change in each gate's p50 (the median success run,
`p50_s`), summed over the gates both timings lines carry: minutes for one
pass through every gate. Not p50 × runs: the shift's own PRs add runs, so a
volume product would count the shift's activity as CI cost. `runs` is shown
beside each gate, since coverage travels beside time. The daily line lags a
day, so CI minutes are shown only when the latest line is dated after the
snapshot's day; until then the section says pending.

Everything here is pure except `read_gates_jsonl` (and `heart_gates_path`,
which only resolves where it is); `_batch.py` reads and writes the snapshot
and the record.
The watcher's tick never imports this module: it never reads Heart
(`tests/test_maintain_findings.py` guards it).
"""

from __future__ import annotations

import datetime as _dt
import json
import re
import sys
from pathlib import Path

#: The legacy single-file name (one per maintain home); still read. New
#: snapshots are per slot (`snapshot_name`), since a shared `--home` holds
#: several shifts' snapshots at once.
SNAPSHOT_NAME = "board_before.json"
SNAPSHOT_GLOB = "board_before.*.json"
SECTION = "## Board deltas"
#: The line that marks CI minutes not yet in; the backstop refreshes on it.
PENDING_MARK = "CI minutes: pending"
VERSION = 1
LIST_CAP = 20
GATE_LINES = 10


def snapshot_name(slot: str, *, after=False) -> str:
    """One file per shift and observation in a maintain home."""
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", str(slot or "")) or "unknown"
    return f"board_{'after' if after else 'before'}.{safe}.json"


# --- reading Heart's timings ---------------------------------------------------

def heart_gates_path() -> Path | None:
    """`timings/gates.jsonl` in the Heart checkout (`$PYAUTO_HEART`, else the
    shared repo resolver), or None when there is no checkout."""
    import _sweep  # noqa: E402 — the one Heart resolver in this package
    root = _sweep.heart_root()
    return Path(root) / "timings" / "gates.jsonl" if root else None


def read_gates_jsonl(path) -> dict:
    """{date, ts, gates, source, why}: the latest dated line of a
    `gates.jsonl` (or one saved JSON object). An unreadable or malformed
    file gives `gates: None` and a `why` — never an empty "no gates"."""
    if path is None:
        return {"date": None, "ts": None, "gates": None, "source": "none",
                "why": "no PyAutoHeart checkout found"}
    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        return {"date": None, "ts": None, "gates": None, "source": str(path),
                "why": f"{path} unreadable ({str(exc)[:80]})"}
    lines, bad = [], 0
    for raw in text.splitlines():
        if not raw.strip():
            continue
        try:
            obj = json.loads(raw)
        except ValueError:
            bad += 1
            continue
        if isinstance(obj, dict) and isinstance(obj.get("date"), str) \
                and isinstance(obj.get("gates"), dict):
            lines.append(obj)
        else:
            bad += 1
    if not lines:
        try:   # one saved, pretty-printed JSON object
            one = json.loads(text)
        except ValueError:
            one = None
        if isinstance(one, dict) and isinstance(one.get("date"), str) \
                and isinstance(one.get("gates"), dict):
            lines, bad = [one], 0
    skipped = f"{bad} malformed line(s) skipped" if bad else ""
    if not lines:
        return {"date": None, "ts": None, "gates": None, "source": str(path),
                "why": f"{path}: no dated lines" + (f" ({skipped})" if skipped else "")}
    line = max(lines, key=lambda e: e["date"])
    return {"date": line["date"], "ts": line.get("ts"), "gates": line["gates"],
            "source": str(path), "why": f"{path}: {skipped}" if skipped else ""}


# --- the snapshot ---------------------------------------------------------------

def _usable(r) -> bool:
    return bool(r) and bool(r.get("ok")) and not r.get("stale") and not r.get("partial")


def _flags(r) -> dict:
    r = r or {}
    return {"ok": bool(r.get("ok")), "stale": bool(r.get("stale", True)),
            "partial": bool(r.get("partial")), "why": str(r.get("why") or "")[:200]}


def _census_keys(read) -> list[str]:
    rows = ((read or {}).get("data") or {}).get("rows") or []
    return sorted({f"no_run:{r['repo']}/{r['entry']}" for r in rows
                   if isinstance(r, dict) and r.get("repo") and r.get("entry")})


def _hygiene_counts(read) -> dict:
    import _maintain  # noqa: E402
    line = (read or {}).get("data") if (read or {}).get("ok") else None
    if not isinstance(line, dict):
        return {}
    rows = line.get("rows") or {}
    return {m: rows[m] for m in _maintain.hygiene_modes(line)
            if isinstance(rows.get(m), int) and not isinstance(rows.get(m), bool)}


def _gates(timings: dict | None) -> dict:
    t = timings or {}
    gates = t.get("gates") if isinstance(t.get("gates"), dict) else None
    p50, runs = {}, {}
    for k, g in (gates or {}).items():
        if isinstance(g, dict) and isinstance(g.get("p50_s"), (int, float)) \
                and not isinstance(g.get("p50_s"), bool):
            p50[k] = float(g["p50_s"])
            if isinstance(g.get("runs"), int):
                runs[k] = g["runs"]
    return {"date": t.get("date"), "ok": gates is not None, "why": t.get("why") or "",
            "source": t.get("source") or "none", "p50_s": p50, "runs": runs}


def snapshot(reads: dict, raw: dict, timings: dict | None, *, now=None,
             slot: str = "", record: str = "") -> dict:
    """A JSON-able board snapshot from reads already made (`read_sources`)
    and the latest timings line (`read_gates_jsonl`)."""
    now = now or _dt.datetime.now(_dt.timezone.utc)
    names = sorted(set(reads) | set(raw))
    return {
        "version": VERSION, "slot": slot, "record": record,
        "ts": now.astimezone(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "sources": {n: {**_flags(reads.get(n)),
                        "keys": sorted({f.key for f in raw.get(n) or []})}
                    for n in names},
        "census": {**_flags(reads.get("census")), "keys": _census_keys(reads.get("census"))}
        if "census" in reads else None,
        "hygiene": {**_flags(reads.get("hygiene")),
                    "counts": _hygiene_counts(reads.get("hygiene")),
                    "modes": {n.partition(":")[2]: _flags(r) for n, r in reads.items()
                              if n.startswith("hygiene:")}}
        if "hygiene" in reads else None,
        "gates": _gates(timings),
    }


# --- the deltas -----------------------------------------------------------------

def _unusable_why(before, after) -> str:
    for side, r in (("before", before), ("after", after)):
        if not r:
            return f"not read {side}"
        if not r.get("ok"):
            return f"unread {side}" + (f" ({r['why']})" if r.get("why") else "")
        if r.get("stale"):
            return f"stale {side}"
        if r.get("partial"):
            return f"partial {side}" + (f" ({r['why']})" if r.get("why") else "")
    return ""


def _key_delta(b, a) -> dict:
    why = _unusable_why(b, a)
    if why:
        return {"compared": False, "why": why}
    bk, ak = set(b.get("keys") or []), set(a.get("keys") or [])
    return {"compared": True, "cleared": sorted(bk - ak), "new": sorted(ak - bk),
            "before": len(bk), "after": len(ak)}


def _day(ts: str):
    return str(ts or "")[:10] or None


def ci_delta(before: dict, after: dict) -> dict:
    """The CI-minute change, or pending/unavailable with the reason."""
    bg, ag = before.get("gates") or {}, after.get("gates") or {}
    since = _day(before.get("ts"))
    if not bg.get("ok") or not bg.get("date"):
        return {"state": "unavailable",
                "why": f"no timings line read before ({bg.get('why') or 'none'})"}
    if not ag.get("ok") or not ag.get("date"):
        return {"state": "unavailable",
                "why": f"no timings line read after ({ag.get('why') or 'none'})"}
    if not since or ag["date"] <= since:
        return {"state": "pending", "before_date": bg["date"], "after_date": ag["date"],
                "since": since}
    common = sorted(set(bg["p50_s"]) & set(ag["p50_s"]))
    rows = [{"gate": k, "before_s": bg["p50_s"][k], "after_s": ag["p50_s"][k],
             "delta_s": ag["p50_s"][k] - bg["p50_s"][k],
             "runs_before": bg.get("runs", {}).get(k), "runs_after": ag.get("runs", {}).get(k)}
            for k in common]
    return {"state": "present", "before_date": bg["date"], "after_date": ag["date"],
            "minutes": round(sum(r["delta_s"] for r in rows) / 60, 2),
            "gates": len(common),
            "rows": sorted([r for r in rows if r["delta_s"]],
                           key=lambda r: (-abs(r["delta_s"]), r["gate"])),
            "dropped": sorted(set(bg["p50_s"]) - set(ag["p50_s"])),
            "added": sorted(set(ag["p50_s"]) - set(bg["p50_s"]))}


def deltas(before: dict, after: dict) -> dict:
    """Cleared and new keys per source, census entries removed and added,
    the hygiene count change per mode, and the CI-minute change. A source
    that is unread, stale or partial on either side is not compared."""
    bs, as_ = before.get("sources") or {}, after.get("sources") or {}
    out = {"before_ts": before.get("ts"), "after_ts": after.get("ts"),
           "observation": after.get("observation"),
           "slot": before.get("slot") or "",
           "sources": {n: _key_delta(bs.get(n), as_.get(n))
                       for n in sorted(set(bs) | set(as_))
                       if n != "hygiene"}}
    bc, ac = before.get("census"), after.get("census")
    if bc is not None or ac is not None:
        d = _key_delta(bc, ac)
        if d["compared"]:
            d = {"compared": True, "removed": d["cleared"], "added": d["new"],
                 "before": d["before"], "after": d["after"]}
        out["census"] = d
    bh, ah = before.get("hygiene"), after.get("hygiene")
    if bh is not None or ah is not None:
        why = _unusable_why(bh, ah)
        if why:
            out["hygiene"] = {"compared": False, "why": why}
        else:
            modes = {}
            for m in sorted(set(bh["counts"]) | set(ah["counts"])):
                mw = _unusable_why(bh.get("modes", {}).get(m), ah.get("modes", {}).get(m))
                b, a = bh["counts"].get(m), ah["counts"].get(m)
                if not mw and (b is None or a is None):
                    mw = f"count unknown {'before' if b is None else 'after'}"
                modes[m] = ({"compared": False, "why": mw, "before": b, "after": a} if mw
                            else {"compared": True, "before": b, "after": a,
                                  "change": a - b})
            out["hygiene"] = {"compared": True, "modes": modes}
    out["ci"] = ci_delta(before, after)
    return out


# --- the section ----------------------------------------------------------------

def _keys_line(label: str, keys: list[str]) -> list[str]:
    if not keys:
        return []
    more = f", and {len(keys) - LIST_CAP} more" if len(keys) > LIST_CAP else ""
    return [f"  - {label}: " + ", ".join(f"`{k}`" for k in keys[:LIST_CAP]) + more]


def _signed(x, unit="") -> str:
    return f"{'+' if x > 0 else ''}{x:g}{unit}"


def section_lines(d: dict) -> list[str]:
    """`## Board deltas` for the record, from `deltas()`."""
    note = " (observed at a later brief)" if d.get("observation") == "later brief" else ""
    L = [SECTION, "",
         f"Written by `batch deltas` (Phase 14.4). Before: {d.get('before_ts')} "
         f"(`brief --new`). After: {d.get('after_ts')}{note}. A source unread, stale or "
         "partial on either side is not compared.", "", "### Findings", ""]
    for n, s in d["sources"].items():
        if not s["compared"]:
            L.append(f"- {n}: not compared ({s['why']})")
            continue
        if not s["cleared"] and not s["new"]:
            L.append(f"- {n}: unchanged ({s['after']} listed)")
            continue
        L.append(f"- {n}: {len(s['cleared'])} cleared, {len(s['new'])} new "
                 f"({s['before']} before, {s['after']} after)")
        L += _keys_line("cleared", s["cleared"]) + _keys_line("new", s["new"])
    if not d["sources"]:
        L.append("- no sources")
    c = d.get("census")
    if c is not None:
        L += ["", "### No-run census", ""]
        if not c["compared"]:
            L.append(f"- not compared ({c['why']})")
        elif not c["removed"] and not c["added"]:
            L.append(f"- unchanged ({c['after']} entries)")
        else:
            L.append(f"- {len(c['removed'])} removed, {len(c['added'])} added "
                     f"({c['before']} before, {c['after']} after)")
            L += _keys_line("removed", c["removed"]) + _keys_line("added", c["added"])
    h = d.get("hygiene")
    if h is not None:
        L += ["", "### Hygiene counts", ""]
        if not h["compared"]:
            L.append(f"- not compared ({h['why']})")
        else:
            for m, r in h["modes"].items():
                if not r["compared"]:
                    L.append(f"- {m}: not compared ({r['why']})")
                else:
                    L.append(f"- {m}: {r['before']} → {r['after']} "
                             f"({_signed(r['change'])})")
            if not h["modes"]:
                L.append("- no modes")
    return L + [""] + ci_lines(d["ci"])


def ci_lines(ci: dict) -> list[str]:
    """The `### CI minutes` subsection, from `ci_delta()`."""
    L = ["### CI minutes", "",
         "The change in each gate's p50 (median success run) from Heart's "
         "`timings/gates.jsonl`, summed over the gates in both lines: minutes "
         "for one pass through every gate. Not p50 × runs, since the shift's own "
         "PRs add runs.", ""]
    if ci["state"] == "pending":
        L.append(f"- {PENDING_MARK} — no timings line dated after {ci['since']} yet "
                 f"(latest {ci['after_date']}). The next maintenance `brief --new` "
                 "fills in just this part; `batch deltas <record> --refresh` re-reads "
                 "everything.")
    elif ci["state"] == "unavailable":
        L.append(f"- CI minutes: unavailable — {ci['why']}")
    else:
        L.append(f"- CI minutes: {_signed(ci['minutes'], ' min')} per pass over "
                 f"{ci['gates']} gate(s), timings {ci['before_date']} → {ci['after_date']}")
        for r in ci["rows"][:GATE_LINES]:
            L.append(f"  - {r['gate']}: {r['before_s']:g} s → {r['after_s']:g} s "
                     f"({_signed(round(r['delta_s'], 1), ' s')}; runs "
                     f"{r['runs_before']} → {r['runs_after']})")
        if len(ci["rows"]) > GATE_LINES:
            L.append(f"  - and {len(ci['rows']) - GATE_LINES} more changed gate(s)")
        if ci["added"] or ci["dropped"]:
            L.append(f"  - gates only after: {len(ci['added'])}; only before: "
                     f"{len(ci['dropped'])} (not counted)")
    return L


# --- the record -----------------------------------------------------------------

def _span(text: str):
    m = re.search(rf"^{re.escape(SECTION)}[ \t]*$", text, re.M)
    if not m:
        return None
    nxt = re.search(r"^## ", text[m.end():], re.M)
    return m.start(), (m.end() + nxt.start()) if nxt else len(text)


def section_of(text: str) -> str:
    sp = _span(text)
    return text[sp[0]:sp[1]] if sp else ""


def needs_deltas(text: str) -> bool:
    """No section yet, or one whose CI minutes are still pending."""
    sec = section_of(text)
    return not sec or PENDING_MARK in sec


def ci_pending_only(text: str) -> bool:
    """A section is there, and only its CI minutes are still pending."""
    sec = section_of(text)
    return bool(sec) and PENDING_MARK in sec


def with_ci(text: str, lines: list[str]) -> str:
    """`text` with only the section's `### CI minutes` subsection replaced;
    the findings from the first after-read are kept."""
    sp = _span(text)
    if not sp:
        return text
    sec = text[sp[0]:sp[1]]
    m = re.search(r"^### CI minutes[ \t]*$", sec, re.M)
    if not m:
        new = sec.rstrip("\n") + "\n\n" + "\n".join(lines).rstrip() + "\n"
    else:
        nxt = re.search(r"^#{2,3} ", sec[m.end():], re.M)
        end = m.end() + nxt.start() if nxt else len(sec)
        tail = sec[end:]
        new = sec[:m.start()] + "\n".join(lines).rstrip() + "\n" + ("\n" + tail if tail else "")
    rest = text[sp[1]:]
    if rest and not new.endswith("\n\n"):
        new = new.rstrip("\n") + "\n\n"
    return text[:sp[0]] + new + rest


def with_section(text: str, lines: list[str]) -> str:
    """`text` with the section replaced, or appended at the end."""
    body = "\n".join(lines).rstrip() + "\n"
    sp = _span(text)
    if sp:
        rest = text[sp[1]:]
        return text[:sp[0]] + body + ("\n" + rest if rest else "")
    return text.rstrip("\n") + "\n\n" + body


def record_slot(text: str) -> str:
    """The slot from the record's `# Batch <date> <part>` heading, or ""."""
    m = re.search(r"^# Batch (\S+) (\S+)", text, re.M)
    return f"{m.group(1)}-{m.group(2)}" if m else ""


if __name__ == "__main__":  # pragma: no cover
    sys.exit("run through `batch deltas <record>`")
