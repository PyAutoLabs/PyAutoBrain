"""Problems closed since the reading that still lists them (PyAutoBrain#909).

On 2026-12-18 a shift started a fix that had merged the night before, because
the scan it read was older than the merge. `complete/` records carry no closing
time, so it comes from the commit that added each one. Local git only: no
network, and nothing here writes.
"""

from __future__ import annotations

import datetime as _dt
import subprocess
from pathlib import Path

import _maintain
import _maintain_write

#: How long a closing may hold its cause back while no newer reading comes,
#: so a scan that stopped running cannot hide a real problem for ever.
HOLD_MAX = _dt.timedelta(days=7)
#: A failing workflow is held for far less. Its record is committed minutes to
#: days after the merge, so the first run that has the fix, and still fails, can
#: look older than the closing.
CI_HOLD = _dt.timedelta(hours=24)


def recent_closings(mind: Path, now) -> list[tuple]:
    """[(when, rel, causes, text)] for the `complete/` records added in the last
    `HOLD_MAX`, newest first. `when` is the commit that added the record, so it
    is never earlier than the fix. [] outside git, and in a shallow clone, whose
    oldest commit seems to add every record: with no true time, nothing is held."""
    since = (now - HOLD_MAX).strftime("%Y-%m-%dT%H:%M:%SZ")
    def git(*args):
        return subprocess.run(["git", "-C", str(mind), *args], capture_output=True, text=True,
                              timeout=30)
    try:
        if git("rev-parse", "--is-shallow-repository").stdout.strip() != "false":
            return []
        got = git("log", f"--since={since}", "-M", "--diff-filter=A", "--relative",
                  "--name-only", "--format=@%cI", "--", "complete")
    except (OSError, subprocess.SubprocessError):
        return []
    out, when, seen = [], None, set()
    for line in got.stdout.splitlines() if got.returncode == 0 else []:
        if line.startswith("@"):
            when = _dt.datetime.fromisoformat(line[1:].replace("Z", "+00:00"))
        elif line.endswith(".md") and line not in seen and line.count("/") > 1:
            seen.add(line)
            try:
                text = (Path(mind) / line).read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            keys = _maintain_write.generated_keys(text) | set(_maintain_write.covers_keys(
                text.partition("\n## Original prompt\n")[2]))
            out.append((when, line, {_maintain.cause_of(k) for k in keys}, text))
    return out


def reading_time(f, read: dict | None, now) -> tuple:
    """(when the evidence for `f` was taken, how much later than a fix it must
    be to say anything about it). A failing workflow has its run's own start. A
    hygiene day speaks from its first minute. Any other board is refreshed while
    still showing older runs, so it must be `GRACE` later."""
    detail = (f.evidence or {}).get("detail")
    if f.key.startswith("ci:") and isinstance(detail, dict):
        try:
            at = _dt.datetime.fromisoformat(str(detail.get("created_at")).replace("Z", "+00:00"))
            if at.tzinfo:
                return at, _dt.timedelta(0)
        except ValueError:
            pass
    age = (read or {}).get("age_hours")
    at = None if age is None else now - _dt.timedelta(hours=age)
    return at, _dt.timedelta(0) if _maintain.base_source(f.source) == "hygiene" else _maintain_write.GRACE


def recently_closed(findings, reads: dict, mind: Path, now) -> dict:
    """{key: why} for each finding whose cause a record closed after the reading
    that still lists it (PyAutoBrain#909): the fix may be in already, so it waits
    for a newer reading. The record carries the key, covers it, or names it."""
    closings, out = recent_closings(mind, now), {}
    for f in findings if closings else ():
        at, margin = reading_time(f, reads.get(f.source), now)
        if at is None:
            continue
        cause = _maintain.cause_of(f.key)
        for when, rel, causes, text in closings:
            if when > now or (f.key.startswith("ci:") and now - when > CI_HOLD):
                continue
            # A record that only names the key may not have fixed it, so it gets
            # no margin: it must be later than the reading itself.
            if (when + margin > at if cause in causes else
                    when > at and f.key in text and _maintain_write.mentions(f.key, text)):
                out[f.key] = (f"closed {when:%Y-%m-%d %H:%M}Z by {rel}, after or close to the "
                              f"reading that lists it ({at:%Y-%m-%d %H:%M}Z) — waits for a "
                              "newer reading")
                break
    return out
