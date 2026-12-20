"""agents/physiology/_allocate.py — per-process ceilings and the allocator.

Epic physiology-life phase 6b. A brief with several process blocks gives each
process its own ceiling for every budget (tokens, sessions, merges) from its
one `share:` (ruling 1), and the watcher's tick runs them in one loop. This
module holds the two pure rules that turn shares into ceilings and move an
idle process's unspent budget; the tick (`_orchestrator._tick_body`) calls
them and enforces the result. No subprocess, no network, no file.

- `ceilings(brief, totals)`: largest-remainder rounding, ties by brief order,
  so the ceilings of one budget sum exactly to the shares' part of its total
  (70/30 of 8 sessions is 6 and 2). A brief without process blocks, or with
  one block, gets the totals themselves.
- `allocate(ceilings, used, idle, refused)`: ruling 2, deterministic. It
  moves budget only to a process that had a task refused this tick by its
  own ceiling of that budget, only from an idle process (no live worker, no
  startable task), and moves that process's whole unspent remainder (its
  ceiling less what it has spent or committed). The same rule runs both
  ways every tick. Spent and committed budget never moves, and no total is
  ever raised: a move only shifts a ceiling from one process to another.
  Since p6c a merge close-out refused only by its own process's merge cap
  waits, and counts as that process's own-ceiling refusal of `merges`
  (`_orchestrator._start_closeouts`), so merge budget moves the same way.
"""

from __future__ import annotations

#: The budgets a share applies to (ruling 1), in the order moves are made.
KINDS = ("tokens", "sessions", "merges")


def _brief():
    import _brief  # noqa: E402 — the batch conductor's directory is on sys.path
    return _brief


def totals_of(brief: dict) -> dict:
    """{kind: the shift's total, or None for an unbounded one} for a parsed
    (effective) brief: `token-budget:`, `max-sessions:` (`cap_of`, with its
    default) and `merge-cap:`. In a multi-process brief the token total is
    net of the attention sub-budget (`_attention.budget`), which is carved
    out of `token-budget:` for Autonomic (master orchestrator) and so is no
    process's. A single-process brief's ceilings are its totals as the
    shift-wide checks read them: the gross budget."""
    b = _brief()
    tokens = b._nonneg_int((brief.get("token-budget") or {}).get("value", ""))
    if tokens is not None and b.is_multi(brief):
        import _attention  # noqa: E402 — beside this file
        att = _attention.budget(brief)
        tokens = max(tokens - (att["tokens"] if att["on"] else 0), 0)
    return {"tokens": tokens, "sessions": b.cap_of(brief, "max-sessions"),
            "merges": b._nonneg_int((brief.get("merge-cap") or {}).get("value", ""))}


def split(total: int | None, shares: dict[str, int | None]) -> dict[str, int | None]:
    """One total split by whole-percent shares with largest-remainder
    rounding: each process gets the floor of its exact part, and what is left
    of the shares' whole part goes one each to the largest fractions, ties by
    the shares' (brief) order. None (unbounded) stays None for every process."""
    if total is None:
        return {p: None for p in shares}
    parts = {p: total * int(s or 0) for p, s in shares.items()}
    out = {p: n // 100 for p, n in parts.items()}
    left = total * sum(int(s or 0) for s in shares.values()) // 100 - sum(out.values())
    order = sorted(shares, key=lambda p: -(parts[p] % 100))   # stable: brief order on ties
    for p in order[:max(left, 0)]:
        out[p] += 1
    return out


def merges_nothing(process: str) -> bool:
    """Whether the registry grants `process` no merge tier (Adaptation: its
    results PRs wait for the human's /prm). Such a process merges nothing
    unattended, in a single-block shift as in a multi-block one, and never
    receives merge budget from the allocator. An unknown name keeps its
    ceiling (it is no registry process to judge)."""
    return not _brief().PROCESSES.get(process, {}).get("merge_tiers", ("?",))


def ceilings(brief: dict, totals: dict) -> dict[str, dict]:
    """{process: {kind: ceiling}} for each process block, in brief order.
    One block (or none): that process's ceilings are the totals. Either way
    a process the registry grants no merge tier (`merges_nothing`) gets a 0
    merge ceiling, whatever its share; the others keep their split."""
    blocks = _brief().processes_of(brief or {})
    if len(blocks) == 1:
        out = {next(iter(blocks)): {k: totals.get(k) for k in KINDS}}
    else:
        shares = {p: b["share"] for p, b in blocks.items()}
        by_kind = {k: split(totals.get(k), shares) for k in KINDS}
        out = {p: {k: by_kind[k][p] for k in KINDS} for p in blocks}
    for p in out:
        if merges_nothing(p):
            out[p]["merges"] = 0
    return out


def moved(moves: list[dict], process: str) -> tuple[dict, dict]:
    """({kind: moved in}, {kind: moved out}) for one process, over `moves`."""
    din = {k: 0 for k in KINDS}
    dout = {k: 0 for k in KINDS}
    for m in moves or []:
        if m.get("kind") not in KINDS:
            continue
        if m.get("to") == process:
            din[m["kind"]] += int(m.get("amount") or 0)
        if m.get("from") == process:
            dout[m["kind"]] += int(m.get("amount") or 0)
    return din, dout


def effective(base: dict[str, dict], moves: list[dict]) -> dict[str, dict]:
    """The ceilings after every move so far: base, plus what moved in, less
    what moved out, never below 0. The sum over processes never passes the
    base sum (a move takes from one what it gives another). A process that
    merges nothing (`merges_nothing`) keeps a 0 merge ceiling whatever a
    recorded move says: no move can grant it unattended merges."""
    out = {}
    for p, c in base.items():
        din, dout = moved(moves, p)
        out[p] = {k: (None if c.get(k) is None else max(int(c[k]) + din[k] - dout[k], 0))
                  for k in KINDS}
        if merges_nothing(p):
            out[p]["merges"] = 0
    return out


def remainder(ceiling: dict, used: dict, kind: str) -> int:
    """What a process has not spent or committed of one budget (0 for an
    unbounded one: there is nothing to move)."""
    c = ceiling.get(kind)
    if c is None:
        return 0
    return max(int(c) - int((used or {}).get(kind) or 0), 0)


def allocate(ceilings_now: dict[str, dict], used: dict[str, dict], idle,
             refused: dict[str, set]) -> list[dict]:
    """The moves this tick makes, as [{from, to, kind, amount}] in a fixed
    order (kind, then donor in brief order). For each budget the receivers
    are the processes refused this tick by their own ceiling of it that are
    not idle (for merges, never one that `merges_nothing`); the first in brief order receives. Each idle process with an
    unspent remainder of that budget moves all of it there. Nothing moves
    when no process was refused, or none is idle, or nothing is left."""
    order = list(ceilings_now)
    idle = set(idle or ())
    out = []
    for kind in KINDS:
        # A process that merges nothing never receives merge budget.
        receivers = [p for p in order if kind in (refused.get(p) or ()) and p not in idle
                     and not (kind == "merges" and merges_nothing(p))]
        if not receivers:
            continue
        to = receivers[0]
        for q in order:
            if q == to or q not in idle:
                continue
            amount = remainder(ceilings_now[q], used.get(q) or {}, kind)
            if amount > 0:
                out.append({"from": q, "to": to, "kind": kind, "amount": amount})
    return out


def could_receive(ceilings_now: dict[str, dict], used: dict[str, dict], process: str,
                  kind: str) -> bool:
    """Whether the allocator could still move budget of `kind` to `process`
    on a later tick: another process holds an unspent remainder of it. A
    task refused by its own ceiling is then still startable (it keeps the
    shift open); with nothing left anywhere it is final."""
    return any(remainder(c, used.get(q) or {}, kind) > 0
               for q, c in ceilings_now.items() if q != process)


def annotate(processes: dict, base: dict[str, dict], moves: list[dict]) -> dict:
    """`counters["processes"]` with each process's `ceiling` (its base
    ceilings), `moved_in` and `moved_out` (per budget) added in place."""
    for p, row in processes.items():
        if p not in base:
            continue
        din, dout = moved(moves, p)
        row["ceiling"] = dict(base[p])
        row["moved_in"] = din
        row["moved_out"] = dout
    return processes
