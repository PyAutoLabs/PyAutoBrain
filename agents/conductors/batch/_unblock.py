"""Goal reach and the "Unblock before Go" table, for `batch brief --check`.

Two reports the launch check prints beside its notes (PyAutoBrain#852):

- **Goal reach** (`goal_reach`): for each goal in the brief, how many drafts
  serve it, how many a claim holds and how many could start. A goal with
  nothing startable gets a warning that says why: no draft, all drafts held,
  or no draft startable. Shifts 2026-12-08-pm and 2026-12-10-pm both led with
  a goal no draft could serve, and nothing said so.
- **Unblock before Go** (`unblock_rows`, `render`): one row per blocker only
  the human can clear — an open ruling, a claim, a claim whose PRs await
  `/prm`, a queued epic with no draft for its next phase — with its age, the
  drafts and queue entries it holds, and the one action that clears it,
  sorted by drafts held, then age.

Reporting only. Nothing here changes what the check refuses or what the
planner picks, and nothing reads the network: every input is what the check
already built (`_batch.check_plan`'s plan, with its `surveyed` records and
claim `holders`) plus the inbox and `active.md` read locally. The functions
are pure; the caller (`_batch.unblock_report`) gathers the inputs.
"""

from __future__ import annotations

import datetime as _dt
import re
from pathlib import Path

import _batch  # noqa: E402 — the batch conductor puts this directory on sys.path
import _brief  # noqa: E402
from _sizing import KNOWN_REPOS, normalise_repo  # noqa: E402

#: Words that say how, how often or how much work is done, not what it is
#: about. A goal with no `epics:` or `tags:` matches a draft only on its
#: other words, and these would match almost any draft ("Fix …", "… every
#: orchestrator run"). English function words are in the same set.
STOPWORDS = frozenset("""
a an and are as at be by each every for from in into is it its no not of on
or per that the this to via with all any
add adds bug bugs fix fixes fixed improve issue issues make new run runs
running orchestrator orchestrators shift shifts task tasks update work
""".split())
#: The shortest goal word that counts.
MIN_WORD = 3

_WORD_RE = re.compile(r"[a-z0-9_]+")
_PR_RE = re.compile(r"https://github\.com/[\w.-]+/([\w.-]+)/pull/(\d+)")


# --- goal reach -----------------------------------------------------------------------

def _stem(word: str) -> str:
    """A word without a plural `s`, so "dashboards" matches "dashboard"."""
    return word[:-1] if len(word) > MIN_WORD + 1 and word.endswith("s") else word


def _words(text: str) -> list[str]:
    return _WORD_RE.findall((text or "").lower())


def goal_terms(text: str) -> tuple[list[str], list[str]]:
    """(the repos a goal's text names, its other words) — normalised, in
    order, each once. A repo is a word the body map knows; the other words
    leave out stopwords, numbers and words shorter than `MIN_WORD`."""
    repos, words = [], []
    for w in _words(text):
        key = normalise_repo(w)
        if key in KNOWN_REPOS:
            if key not in repos:
                repos.append(key)
        elif len(w) >= MIN_WORD and not w.isdigit() and w not in STOPWORDS:
            if _stem(w) not in words:
                words.append(_stem(w))
    return repos, words


def brief_goals(brief: dict, goals_md: list[dict]) -> list[dict]:
    """The brief's goals, top first: `{n, text, epics, tags, maintenance}`.
    The `epics:` and `tags:` come from `goals.md` (`read_goals`) for the goal
    of the same text; a brief's goal names neither itself."""
    node = (brief or {}).get("goals")
    by_text = {g["text"].strip().lower(): g for g in goals_md or []}
    out = []
    for i, c in enumerate(node["children"] if node else (), 1):
        m = re.match(r"^(\d+)\.\s*(.*)$", c["text"].strip())
        n, text = (int(m.group(1)), m.group(2)) if m else (i, c["text"].strip())
        g = by_text.get(text.strip().lower()) or {}
        out.append({"n": n, "text": text, "epics": list(g.get("epics") or []),
                    "tags": list(g.get("tags") or []),
                    "maintenance": text.lower().startswith(
                        _brief.MAINTENANCE_GOAL_PREFIX)})
    return out


def _record_repos(r: dict) -> set[str]:
    names = list(r.get("declared_repos") or r.get("repos") or [])
    if r.get("target"):
        names.append(r["target"])
    return {normalise_repo(x) for x in names}


def _matches(goal: dict, r: dict, repos: list[str], words: list[str]) -> bool:
    if goal["epics"] or goal["tags"]:
        return (bool(r.get("epic")) and r["epic"] in goal["epics"]) or \
            bool(set(r.get("themes") or []) & set(goal["tags"]))
    # Strict: a repo the goal names, AND another goal word in the title or
    # file name. A word in the body is not enough: 44 drafts mention
    # "dashboard" in theirs, and a loose match would hide the gap.
    if not repos or not words or not (_record_repos(r) & set(repos)):
        return False
    name = re.sub(r"[_-]+", " ", Path(r.get("path") or "").stem)
    have = {_stem(w) for w in _words(r.get("title") or "") + _words(name)}
    return bool(have & set(words))


def goal_reach(goals: list[dict], records: list[dict],
               planned: tuple[dict, dict, str]) -> list[dict]:
    """One entry per goal that is not the maintenance goal: the drafts that
    serve it (`matched`, open prompts only — no epic ledger, nothing done),
    those a claim holds (`held`, the check's own claim gate), those the
    planner's pool admits and no claim holds (`startable`), and those this
    shift takes (`taken`). `reason` says why nothing is startable, "" when
    something is; `how` is what matched: `epics`, `tags`, `epics+tags` or
    `words`."""
    d, held, _note = planned
    members = {m["path"] for m in d.get("members") or []}
    nxt = _batch.next_phases(records)
    out = []
    for g in goals:
        if g.get("maintenance"):
            continue
        repos, words = goal_terms(g["text"])
        how = "+".join(k for k in ("epics", "tags") if g.get(k)) or "words"
        matched = [r for r in records if not r.get("ledger") and not r.get("done")
                   and _matches(g, r, repos, words)]
        held_ = [r["path"] for r in matched if r["path"] in held]
        startable = [r["path"] for r in matched if r["path"] not in held
                     and not _batch.pool_gate(r, nxt)]
        taken = [r["path"] for r in matched if r["path"] in members]
        e = {"n": g["n"], "text": g["text"], "how": how, "repos": repos, "words": words,
             "matched": [r["path"] for r in matched], "held": held_,
             "startable": startable, "taken": taken, "reason": ""}
        if not startable:
            e["reason"] = _no_reach_why(g, e)
        out.append(e)
    return out


def _no_reach_why(g: dict, e: dict) -> str:
    n, held = len(e["matched"]), len(e["held"])
    if e["how"] == "words" and not e["repos"]:
        return ("no draft: it names no epics: or tags: and no repo, so no draft can be "
                "matched to it — add epics: or tags: to it in goals.md")
    if not n and e["how"] == "words":
        return ("no draft: none names " + ", ".join(e["repos"])
                + (" with another of its words (" + ", ".join(e["words"]) + ")"
                   if e["words"] else "")
                + " in its title or file name, and it has no epics: or tags: — "
                "file a draft for it, or give it epics: or tags: in goals.md")
    if not n:
        return f"no draft in its {e['how']} ({', '.join(g['epics'] + g['tags'])})"
    if held == n:
        return f"all {n} of its drafts are held by claims (see Unblock before Go)"
    return (f"none of its {n} draft(s) can start — {held} held by claims, the rest "
            "gated (Autonomy, Unattended, Blocked-by, Gate or phase order)")


def goal_lines(reach: list[dict]) -> tuple[list[str], list[str]]:
    """(warnings, notes): a warning per goal nothing this shift can serve,
    a note with the counts for every other goal."""
    warns, notes = [], []
    for e in reach:
        if e["reason"]:
            warns.append(f"brief.goals: goal {e['n']} (\"{e['text']}\"): nothing this "
                         f"shift can do for it — {e['reason']}")
        else:
            notes.append(f"goal {e['n']}: {len(e['startable'])} startable draft(s) "
                         f"({len(e['taken'])} taken this shift), {len(e['held'])} held "
                         f"by claims, of {len(e['matched'])} by its {e['how']}")
    return warns, notes


# --- Unblock before Go ------------------------------------------------------------------

def _date(text: str) -> _dt.date | None:
    m = re.match(r"(\d{4}-\d{2}-\d{2})", (text or "").strip())
    try:
        return _dt.date.fromisoformat(m.group(1)) if m else None
    except ValueError:
        return None


def age_days(since: str, now: _dt.datetime) -> int | None:
    """Whole calendar days from the date `since` starts with to `now`'s
    date (UTC), or None when it has none. Asked 2026-11-26, read on
    2026-12-10: 14."""
    day = _date(since)
    if day is None:
        return None
    today = (now.astimezone(_dt.timezone.utc) if now.tzinfo else now).date()
    return max((today - day).days, 0)


#: A claim status that says its PRs wait on the human's /prm: `awaiting-merge`
#: or `awaiting-review` anywhere in it ("library-shipped, awaiting-merge").
PRM_STATUS_RE = re.compile(r"awaiting-(?:merge|review)", re.I)
#: The most of a claim's free-text status a Blocker cell shows.
STATUS_MAX = 60


def _clip(text: str, limit: int = STATUS_MAX) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def pr_ref(url: str) -> str:
    """`repo#n` for a GitHub PR URL; the URL itself otherwise."""
    m = _PR_RE.match(url or "")
    return f"{m.group(1)}#{m.group(2)}" if m else url


def unblock_rows(planned: tuple[dict, dict, str], *, queue: list[str],
                 inbox: dict | None, sections: dict | None,
                 now: _dt.datetime) -> list[dict]:
    """One row per blocker only the human can clear, sorted by drafts held,
    then age (oldest first). Each row: `kind` (`ruling`, `claim`, `prm`,
    `epic`), `blocker`, `age_days` (None when unknown), `drafts` and `queue`
    (the drafts and queue.md entries it holds) and `action`.

    - an open or deferred inbox entry of kind `ruling`, one row per Q-id: it
      holds its own task;
    - a claim in `active.md`, grouped by its slug: the drafts the check's
      claim gate keeps out for it (`holders`, one holder per draft, so a draft
      two claims hold counts once, under the first). A claim whose status
      says `awaiting-merge` or `awaiting-review` and that names a PR not marked
      merged is a `prm` row naming each such PR;
    - a queued epic that gives nothing and has no draft for its next phase."""
    d, _held, _note = planned
    records = d.get("surveyed") or []
    holders = d.get("holders") or {}
    sections = sections or {}
    drafts = {r["path"] for r in records}
    draft_names = {Path(p).name for p in drafts}
    qnames = [Path(q).name for q in queue]
    rows = []

    for task, entries in sorted((inbox or {}).items()):
        for x in entries:
            if x.get("kind") != "ruling" or x.get("state") not in ("open", "deferred"):
                continue
            path = x.get("task") or ""
            name = Path(path).name
            gate = x.get("gate") or "a gate"
            rows.append({
                "kind": "ruling", "ref": x["id"],
                "blocker": f"ruling {x['id']}: {Path(path).stem or task} — {gate}"
                           + (" (deferred)" if x["state"] == "deferred" else ""),
                "age_days": age_days(x.get("asked") or "", now),
                "drafts": int(path in drafts or name in draft_names),
                "queue": int(name in qnames), "action": f"/questions {x['id']}"})

    by_slug: dict[str, list[str]] = {}
    for path, h in holders.items():
        by_slug.setdefault(h["slug"], []).append(path)
    epics = [e for e in d.get("queued_epics") or [] if not e.get("taken")]
    # A queued epic ledger is held through its next phase, never through the
    # ledger file itself: no worker edits a ledger, so a claim on its repos
    # holds nothing a shift would start from it.
    ledgers = {Path(e["ledger"]).name for e in d.get("queued_epics") or []
               if e.get("ledger")}
    for slug, paths in by_slug.items():
        sec = sections.get(slug) or {}
        names = {Path(p).name for p in paths} - ledgers
        held_q = {i for i, n in enumerate(qnames) if n in names}
        for e in epics:   # a queued epic whose next phase this claim holds
            if any(m["path"] in paths for m in e.get("members") or []) and e.get("ledger"):
                held_q |= {i for i, n in enumerate(qnames) if n == Path(e["ledger"]).name}
        prs = list(sec.get("prs") or []) or sorted(
            {u for p in paths for u in holders[p].get("prs") or []})
        merged = set(sec.get("merged_prs") or [])
        prs = [u for u in prs if u not in merged]
        status = sec.get("status") or ""
        row = {"kind": "claim", "ref": slug, "age_days": age_days(sec.get("issued") or "", now),
               "drafts": len(paths), "queue": len(held_q)}
        if PRM_STATUS_RE.search(status) and prs:
            refs = [pr_ref(u) for u in prs]
            row.update(kind="prm", blocker=f"PR {', '.join(refs)} awaiting /prm "
                                           f"(claim `{slug}`)",
                       action="/prm " + " ".join(refs), prs=prs)
        else:
            row.update(blocker=f"claim `{slug}`" + (f" ({_clip(status)})" if status else ""),
                       action=f"finish `{slug}` (its /prm releases the claim) or "
                              "release the claim in active.md")
        rows.append(row)

    for e in epics:
        if e.get("next_phase") is not None:
            continue
        ledger = Path(e.get("ledger") or "").name
        rows.append({"kind": "epic", "ref": e["epic"],
                     "blocker": f"epic `{e['epic']}`: no draft for its next phase",
                     "age_days": None, "drafts": 0, "queue": int(ledger in qnames),
                     "action": "run the epic's Continue prompt in an attended chat"})

    rows.sort(key=lambda r: (-r["drafts"], -(r["age_days"] if r["age_days"] is not None
                                             else -1), -r["queue"], r["blocker"]))
    return rows


def _cell(text) -> str:
    """One Markdown table cell: newlines collapsed to a space, `|` escaped."""
    return re.sub(r"\s*\n\s*", " ", str(text)).replace("|", "\\|")


def render(rows: list[dict]) -> list[str]:
    """The table as lines: a heading, then a Markdown table the launch chat
    relays as it is. Every cell is escaped (`_cell`)."""
    if not rows:
        return ["Unblock before Go: nothing — no blocker only you can clear"]
    out = [f"Unblock before Go — {len(rows)} blocker(s) only you can clear, "
           "by drafts held, then age:",
           "| Blocker | Age | Drafts held | Queue entries held | Clears it |",
           "|---|---|---|---|---|"]
    for r in rows:
        age = "—" if r["age_days"] is None else f"{r['age_days']}d"
        out.append("| " + " | ".join(_cell(c) for c in (
            r["blocker"], age, r["drafts"], r["queue"], r["action"])) + " |")
    return out
