#!/usr/bin/env python3
"""deps: stale dependency caps, one finding per stale cap, read from DNA.

PyAutoDNA publishes ``caps.json`` (schema ``dna_caps/1``) on its Pages site
once a day: every upper bound or pin in the library and organ pyprojects,
judged against the newest stable PyPI release and marked ``stale``,
``current``, ``exempt`` or ``error``. This helper never asks PyPI itself, so
the laptop and the cloud board read the same record and get the same keys.

Each ``stale`` row is one finding ``{repo, file: "pyproject.toml",
reference: <package>}``, so its ledger key is
``deps:<repo>:pyproject.toml:<package>``. The specifier, ``latest`` and
``compatible_stable`` are evidence, never the key: a new release keeps the
key. ``exempt`` rows (a recorded reason) are never filed.

The row is ``partial``, never ``clean``, when the record is missing or
unreachable (DNA writes no file for a partial run, so a missing record means
"not checked"), older than 36 h or dated more than an hour ahead (clock
skew), holds an ``error`` row or a row it cannot key, or names a repository in
``not_scanned`` for any reason other than "no pyproject.toml". DNA's
``withheld`` count (repositories outside its public allowlist) is shown in the
summary only.

URL: the Pages base the Heart feed URL derives from (``BOARD_PAGES_BASE``
overrides it) plus the policy's ``board: boards: dna``, then ``caps.json``,
fetched with ``?ts=<epoch>`` and no-cache headers: the headers alone are served
from the Pages CDN cache (``x-cache: HIT``), the query string misses it, as in
``brain_board.yml``.
``--caps-json PATH`` (or ``HYGIENE_DEPS_CAPS_JSON``) reads a saved record
instead, for tests and offline runs. Stdlib only; read-only.

Usage: _hygiene_deps.py --root ROOT [--caps-json PATH] [--json-row | --summary]
"""

from __future__ import annotations

import argparse
import datetime as _dt
import http.client
import importlib.util
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _hygiene_scan import finding_row

BRAIN = Path(__file__).resolve().parents[3]
POLICY_PATH = BRAIN / "config" / "policy.yaml"
DELEGATE = "/dep_audit"
CAPS_NAME = "caps.json"
CAPS_ENV = "HYGIENE_DEPS_CAPS_JSON"
SCHEMA = "dna_caps/1"
#: DNA publishes daily (03:41 UTC); a record older than this missed a run.
MAX_AGE_HOURS = 36
#: A record dated further ahead than this is clock skew, never fresh.
MAX_SKEW_HOURS = 1
#: The one `not_scanned` reason that is not a gap: the repository ships no
#: distribution, so it has no caps to read.
EXPECTED_NOT_SCANNED = "no pyproject.toml"
TIMEOUT = 30  # seconds


@dataclass(frozen=True)
class DepsFinding:
    repo: str
    file: str
    reference: str
    specifier: str
    latest: str
    compatible_stable: str


@dataclass(frozen=True)
class ScanError:
    repo: str
    error: str


def _heart_feed():
    spec = importlib.util.spec_from_file_location("_heart_feed_deps",
                                                  BRAIN / "bin" / "heart_feed.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def dna_board(policy_path: Path = POLICY_PATH) -> str | None:
    """`board: boards: dna` from the policy — read inside the `board:` block's
    `boards:` mapping only, never another `dna:` key elsewhere. Stdlib (the
    board's `load_policy` needs PyYAML, which hygiene helpers never import);
    the block keeps one `name: Repo` pair per line, as the policy says."""
    try:
        lines = Path(policy_path).read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    pair = re.compile(r"^(\s*)([A-Za-z0-9_.-]+):\s*([^#\s]*)\s*(?:#.*)?$")
    path: list[tuple[int, str]] = []
    for line in lines:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        m = pair.match(line)
        if not m:
            continue
        indent, key, value = len(m.group(1)), m.group(2), m.group(3)
        while path and path[-1][0] >= indent:
            path.pop()
        if [k for _, k in path] == ["board", "boards"] and key == "dna":
            return value or None
        if not value:
            path.append((indent, key))
    return None


def caps_url() -> tuple[str | None, str]:
    """(url, why): DNA's published caps.json, on the Pages base the Heart feed
    URL derives from — the pattern of `_maintain.ledger_url`."""
    try:
        url, why = _heart_feed().feed_url()
    except Exception as exc:  # noqa: BLE001 — an underivable base is unread
        return None, f"cannot derive the pages base ({str(exc)[:80]})"
    if not url:
        return None, why or "no pages base"
    board = dna_board()
    if not board:
        return None, "no `board: boards: dna` in config/policy.yaml"
    return f"{url.rsplit('/', 2)[0]}/{board}/{CAPS_NAME}", ""


def fetch_text(url: str, timeout=TIMEOUT) -> tuple[str | None, str]:
    """(text, why) — GET with the Pages CDN cache bypassed; a 404 is "not
    published" (not checked, never "no stale caps")."""
    req = urllib.request.Request(url, headers={"Cache-Control": "no-cache",
                                               "Pragma": "no-cache"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read().decode("utf-8", "replace"), ""
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None, f"no caps record published at {url} (404)"
        return None, f"caps record unreachable (HTTP {exc.code})"
    except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError) as exc:
        return None, f"caps record unreachable ({exc.__class__.__name__}: {str(exc)[:80]})"


def load_record(caps_json: str | None) -> tuple[dict | None, str, str]:
    """(record, why, source): the saved file when given, else the published one."""
    if caps_json:
        source = caps_json
        try:
            text = Path(caps_json).read_text(encoding="utf-8")
        except OSError as exc:
            return None, f"no caps record at {caps_json} ({exc.__class__.__name__})", source
    else:
        url, why = caps_url()
        if not url:
            return None, f"caps record URL unknown ({why})", "?"
        source = url
        text, why = fetch_text(f"{url}?ts={int(time.time())}")
        if text is None:
            return None, why, source
    try:
        record = json.loads(text)
    except ValueError:
        return None, f"caps record at {source} is not JSON", source
    if not isinstance(record, dict) or record.get("schema") != SCHEMA \
            or not isinstance(record.get("rows"), list):
        return None, f"caps record at {source} is not {SCHEMA}", source
    return record, "", source


def _age_hours(date: object, now: _dt.datetime) -> float | None:
    try:
        when = _dt.datetime.fromisoformat(str(date).replace("Z", "+00:00"))
    except ValueError:
        return None
    if when.tzinfo is None:
        return None
    return (now - when).total_seconds() / 3600


def row_for(root: Path, caps_json: str | None = None,
            now: _dt.datetime | None = None) -> dict:
    del root  # the record is published; no checkout is read
    now = now or _dt.datetime.now(_dt.timezone.utc)
    caps_json = caps_json or os.environ.get(CAPS_ENV) or None
    record, why, source = load_record(caps_json)
    errors: list[ScanError] = []
    findings: list[DepsFinding] = []
    unexpected: list[str] = []
    if record is None:
        errors.append(ScanError("", why))
        summary = f"stale dependency caps NOT CHECKED — {why}"
    else:
        age = _age_hours(record.get("date"), now)
        if age is None:
            errors.append(ScanError("", f"caps record date unreadable ({record.get('date')!r})"))
        elif age > MAX_AGE_HOURS:
            errors.append(ScanError("", f"caps record is {age:.0f} h old "
                                        f"(> {MAX_AGE_HOURS} h; DNA missed its daily run)"))
        elif age < -MAX_SKEW_HOURS:
            errors.append(ScanError("", f"caps record is dated {-age:.1f} h in the future "
                                        "(clock skew; its age is unknown)"))
        seen: dict[tuple[str, str], int] = {}
        exempt = error = 0
        for i, row in enumerate(record["rows"]):
            if not isinstance(row, dict):
                errors.append(ScanError("", f"caps row {i} is not an object"))
                continue
            state = row.get("state")
            if state == "stale" and not (row.get("repo") and row.get("package")):
                errors.append(ScanError(str(row.get("repo") or ""),
                                        f"stale caps row {i} has no repo or package"))
                continue
            if state == "exempt":
                exempt += 1
            elif state == "error":
                error += 1
                errors.append(ScanError(str(row.get("repo") or ""),
                                        f"{row.get('package')}: {row.get('error') or 'PyPI unread'}"))
            elif state == "stale":
                pair = (str(row.get("repo") or ""), str(row.get("package") or ""))
                finding = DepsFinding(pair[0], "pyproject.toml", pair[1],
                                      str(row.get("specifier") or ""),
                                      str(row.get("latest") or ""),
                                      str(row.get("compatible_stable") or ""))
                if pair in seen:   # one key per package per pyproject
                    old = findings[seen[pair]]
                    findings[seen[pair]] = DepsFinding(
                        pair[0], "pyproject.toml", pair[1],
                        f"{old.specifier}; {finding.specifier}", old.latest,
                        old.compatible_stable)
                else:
                    seen[pair] = len(findings)
                    findings.append(finding)
        for entry in record.get("not_scanned") or []:
            if isinstance(entry, dict) and entry.get("reason") == EXPECTED_NOT_SCANNED:
                continue
            name = str(entry.get("repo") if isinstance(entry, dict) else entry)
            unexpected.append(name)
            reason = entry.get("reason") if isinstance(entry, dict) else "?"
            errors.append(ScanError(name, f"not scanned by DNA ({reason})"))
        per_repo: dict[str, int] = {}
        for f in findings:
            per_repo[f.repo] = per_repo.get(f.repo, 0) + 1
        detail = " ".join(f"{r}:{n}" for r, n in per_repo.items())
        summary = (f"{len(findings)} stale dependency caps (DNA {record.get('date')}, "
                   f"python {record.get('python')}): {detail or '-'}; {exempt} exempt, "
                   f"{error} unread")
        withheld = record.get("withheld")
        if isinstance(withheld, int) and not isinstance(withheld, bool) and withheld:
            summary += f"; {withheld} withheld outside DNA's public allowlist"
        if errors:
            more = f" (+{len(errors) - 1} more)" if len(errors) > 1 else ""
            where = f"{errors[0].repo}: " if errors[0].repo else ""
            summary += f"; PARTIAL — {where}{errors[0].error}{more}"
    row = finding_row("deps", findings, summary, errors=errors or None,
                      not_scanned=unexpected or None)
    row["delegate"] = DELEGATE
    row["source"] = source
    if record is not None:
        row["record_date"] = record.get("date")
    return row


def render_human(row: dict) -> None:
    print(row["summary"])
    for f in row["findings"]:
        print(f"  {f['repo']}/{f['file']}  {f['reference']} {f['specifier']} "
              f"(latest {f['latest']}, compatible {f['compatible_stable']})")
    for error in row.get("parse_errors", []):
        where = f"{error['repo']}: " if error["repo"] else ""
        print(f"  unread  {where}{error['error']}")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--caps-json", help=f"a saved caps.json (default: ${CAPS_ENV}, "
                                            "else DNA's published record)")
    output = parser.add_mutually_exclusive_group()
    output.add_argument("--json-row", action="store_true")
    output.add_argument("--summary", action="store_true")
    args = parser.parse_args(argv)
    row = row_for(args.root.resolve(), caps_json=args.caps_json)
    if args.json_row:
        print(json.dumps(row, sort_keys=True))
    elif args.summary:
        print(f"{row['count']}|{row['summary']}")
    else:
        render_human(row)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
