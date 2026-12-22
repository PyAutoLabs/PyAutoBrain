#!/usr/bin/env python3
"""The Homeostasis page's graphs and the plain sentence beside each
(PyAutoBrain#906). `_homeostasis_trends.py` works out every number; this only
draws and words them.

Inline SVG, so the page needs no library and loads nothing. One axis per graph,
no line across a missing day, and every plotted value is also in the table at
the end of the page or in the shift list. The four `--c-*` colours were checked
for colour-blind separation on the light and the dark page.
"""

from __future__ import annotations

import html
from datetime import datetime
from statistics import median

W, H = 360, 128
LEFT, RIGHT, TOP, FLOOR = 34, 8, 12, 104

CSS = """
.trends{--c-new:#f47230;--c-back:#6a4ce2;--c-fixed:#00b894;--c-gone:#257de0}
@media(prefers-color-scheme:dark){.trends{--c-new:#e76624;--c-back:#9887ef;--c-fixed:#00a888;--c-gone:#338ced}}
.trends .say{max-width:none;margin:.3rem 0 .8rem}
.period{display:flex;flex-wrap:wrap;gap:.5rem;align-items:center;margin:.8rem 0 .3rem}
.period button{min-height:44px;padding:.4rem 1rem;border:1px solid var(--line);border-radius:8px;background:var(--btn);color:var(--fg);font:inherit;cursor:pointer}
.period button[aria-pressed=true]{border-color:var(--accent);box-shadow:inset 0 0 0 1px var(--accent);font-weight:650}
.period button:disabled{color:var(--muted);cursor:not-allowed;border-style:dashed}
.now{font-size:1.7rem;font-weight:650;line-height:1.2}
.now small{font-size:.85rem;font-weight:400;color:var(--muted)}
.chart{display:block;width:100%;max-width:30rem;height:auto;margin:.4rem 0;overflow:visible}
.chart text{fill:var(--muted);font-size:12px;font-variant-numeric:tabular-nums}
.chart .grid{stroke:var(--line);stroke-width:1}
.chart .line{fill:none;stroke:var(--c-gone);stroke-width:2;stroke-linejoin:round;stroke-linecap:round}
.chart .dot{fill:var(--c-gone);stroke:var(--bg);stroke-width:2}
.chart rect[class^=fill],.key i{forced-color-adjust:none}
.chart .hit{fill:transparent}
.chart .hit.on{fill:var(--fg);fill-opacity:.09}
.fill-new{fill:var(--c-new);background:var(--c-new)}.fill-back{fill:var(--c-back);background:var(--c-back)}
.fill-fixed{fill:var(--c-fixed);background:var(--c-fixed)}.fill-gone{fill:var(--c-gone);background:var(--c-gone)}
.key{display:flex;flex-wrap:wrap;gap:.3rem 1.1rem;list-style:none;padding:0;margin:.3rem 0;font-size:.9rem}
.key i{display:inline-block;width:11px;height:11px;border-radius:3px;margin-right:.4rem}
.two{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:.75rem 1.6rem;align-items:start}
.sum{width:100%;border-collapse:collapse;font-size:.95rem}
.sum th,.sum td{text-align:left;padding:.4rem 0;border-top:1px solid var(--line);font-weight:400}
.sum td{text-align:right;font-variant-numeric:tabular-nums}
.sum tr.total>*{font-weight:650}
.scroll{overflow-x:auto;margin:.6rem 0}
.days{border-collapse:collapse;font-size:.9rem;min-width:52rem;width:100%}
.days th,.days td{padding:.4rem .7rem .4rem 0;border-top:1px solid var(--line);text-align:right;vertical-align:bottom;font-variant-numeric:tabular-nums}
.days th{font-weight:600;color:var(--muted);overflow-wrap:normal;word-break:normal}
.days th:first-child{text-align:left;white-space:nowrap}
#tip{position:fixed;z-index:9;pointer-events:none;max-width:18rem;padding:.4rem .65rem;border:1px solid var(--line);border-radius:8px;background:var(--bg);color:var(--fg);font-size:.88rem;box-shadow:0 2px 10px #0003}
@media(max-width:64rem){.two{grid-template-columns:1fr}}
@media(forced-colors:active){.chart .line{stroke:CanvasText}}
"""

#: Range buttons, and one tooltip for every graph. A graph takes focus once; the
#: arrow keys then move through its days, as the pointer does.
JS = """
(function(){
  var buttons=[].slice.call(document.querySelectorAll('.period button'));
  document.querySelectorAll('.period').forEach(function(p){p.hidden=false});
  buttons.forEach(function(b){b.addEventListener('click',function(){
    hide();
    buttons.forEach(function(o){o.setAttribute('aria-pressed',String(o===b))});
    document.querySelectorAll('[data-view]').forEach(function(v){v.hidden=v.dataset.view!==b.dataset.days});
  })});
  var tip=document.createElement('div'),on=null;
  tip.id='tip';tip.hidden=true;tip.setAttribute('role','status');document.body.appendChild(tip);
  function show(h){
    if(on)on.classList.remove('on');
    on=h;h.classList.add('on');tip.textContent=h.dataset.tip;tip.hidden=false;
    var r=h.getBoundingClientRect(),t=tip.getBoundingClientRect();
    tip.style.left=Math.max(8,Math.min(innerWidth-t.width-8,r.left+r.width/2-t.width/2))+'px';
    tip.style.top=(r.top-t.height-6>4?r.top-t.height-6:r.bottom+6)+'px';
  }
  function hide(){if(on)on.classList.remove('on');on=null;tip.hidden=true}
  document.querySelectorAll('.chart').forEach(function(c){
    var hits=[].slice.call(c.querySelectorAll('.hit'));
    c.addEventListener('pointermove',function(e){if(e.target.dataset&&e.target.dataset.tip)show(e.target)});
    c.addEventListener('pointerdown',function(e){if(e.target.dataset&&e.target.dataset.tip)show(e.target)});
    c.addEventListener('pointerleave',function(e){if(e.pointerType==='mouse')hide()});
    c.addEventListener('blur',hide);
    c.addEventListener('keydown',function(e){
      var step=e.key==='ArrowRight'?1:e.key==='ArrowLeft'?-1:0,at=hits.indexOf(on);
      if(e.key==='Escape')hide();
      if(!step||!hits.length)return;
      e.preventDefault();
      show(hits[at<0?(step>0?0:hits.length-1):Math.max(0,Math.min(hits.length-1,at+step))]);
    });
  });
  addEventListener('scroll',hide,{passive:true});
})();
"""

VERDICT_WORDS = (("better", "Fewer"), ("worse", "More"), ("level", "No net change"),
                 ("seen", "No change seen, but not everything could be checked"),
                 ("unclear", "Cannot be compared"), ("early", "Too early to say"),
                 ("unread", "Not read today"))


#: Why a source has no number today, from its state in the history.
GAP_WORDS = {"unread": "it could not be read", "partial": "it was only partly read",
             "stale": "the last reading is too old"}


def _e(text) -> str:
    return html.escape(str(text), quote=True)


def _date(text: str, *, year: bool = False) -> str:
    d = datetime.strptime(text, "%Y-%m-%d")
    return f"{d.day} {d:%B}" + (f" {d.year}" if year else "")


def _short(text: str) -> str:
    d = datetime.strptime(text, "%Y-%m-%d")
    return f"{d.day} {d:%b}"


def _n(count: int, one: str, many: str = "") -> str:
    return f"{count:,} {one if count == 1 else many or one + 's'}"


def _join(parts: list) -> str:
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]


def _least(value: int, at_least: bool) -> str:
    return f"at least {value:,}" if at_least else f"{value:,}"


def _span(a: str, b: str) -> int:
    return (datetime.strptime(b, "%Y-%m-%d") - datetime.strptime(a, "%Y-%m-%d")).days


def nice(value: int) -> int:
    """The round number at or above `value` that labels the top of an axis."""
    if value <= 1:
        return 1
    size = 10 ** (len(str(value)) - 1)
    return next(m * size // 10 for m in (10, 12, 15, 20, 30, 40, 50, 60, 80, 100)
                if m * size % 10 == 0 and m * size // 10 >= value)


def _tick(value: int) -> str:
    return f"{value / 1e6:g}M" if value >= 1e6 else f"{value / 1e3:g}K" if value >= 1e4 else f"{value:,}"


def _svg(label: str, parts: list, height: int = H) -> str:
    return (f'<svg class="chart" viewBox="0 0 {W} {height}" role="img" tabindex="0" '
            f'aria-label="{_e(label)}">{"".join(parts)}</svg>')


def _rule(y: float, text: str) -> str:
    return (f'<line class="grid" x1="{LEFT}" x2="{W - RIGHT}" y1="{y:g}" y2="{y:g}"/>'
            f'<text x="{LEFT - 6}" y="{y + 4:g}" text-anchor="end">{text}</text>')


def _ends(first: str, last: str, y: int = H - 8) -> str:
    return (f'<text x="{LEFT}" y="{y}">{first}</text>'
            f'<text x="{W - RIGHT}" y="{y}" text-anchor="end">{last}</text>')


def line(points: list, breaks: list, today: str, title: str) -> str:
    """A line over time. It stops at a missing day and at a changed check."""
    first, days = points[0]["date"], max(1, _span(points[0]["date"], today))
    top = nice(max(p["value"] for p in points))
    step = (W - LEFT - RIGHT - 12) / days
    xy = [(LEFT + 6 + step * _span(first, p["date"]),
           FLOOR - (FLOOR - TOP) * p["value"] / top) for p in points]
    runs: list = []
    for i, p in enumerate(points):
        if i and p["date"] not in breaks and _span(points[i - 1]["date"], p["date"]) == 1:
            runs[-1].append(i)
        else:
            runs.append([i])
    out = [_rule(TOP, _tick(top)), _rule(FLOOR, "0"), _ends(_short(first), _short(today))]
    for run in runs:
        if len(run) > 1:
            out.append('<polyline class="line" points="' + " ".join(
                f"{xy[i][0]:.1f},{xy[i][1]:.1f}" for i in run) + '"/>')
    dots = {r[0] for r in runs if len(r) == 1} | {len(points) - 1}
    out += [f'<circle class="dot" cx="{xy[i][0]:.1f}" cy="{xy[i][1]:.1f}" r="4.5"/>'
            for i in sorted(dots)]
    wide = max(step, 4)
    out += [f'<rect class="hit" x="{x - wide / 2:.1f}" y="0" width="{wide:.1f}" height="{FLOOR}" '
            f'data-tip="{_e(_date(p["date"]))}: {_least(p["value"], p["at_least"])}"/>'
            for (x, _y), p in zip(xy, points)]
    return _svg(f"{title}, {_date(first)} to {_date(today)}. Last value "
                f"{_least(points[-1]['value'], points[-1]['at_least'])}.", out)


def _bar(x: float, y: float, w: float, h: float, name: str) -> str:
    return (f'<rect class="fill-{name}" x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" '
            f'height="{h:.1f}" rx="{min(2, h / 2):.1f}"/>')


def columns(rows: list, title: str, unit: str) -> str:
    """One column a shift, from [(date, value or None)]. None draws nothing."""
    top = nice(max((v for _d, v in rows if v is not None), default=0))
    slot = (W - LEFT - RIGHT) / len(rows)
    wide = min(24, slot - 2)
    out = [_rule(TOP, _tick(top)), _rule(FLOOR, "0"), _ends(_short(rows[0][0]), _short(rows[-1][0]))]
    for i, (date, value) in enumerate(rows):
        x = LEFT + slot * i
        if value:
            tall = (FLOOR - TOP) * value / top
            out.append(_bar(x + (slot - wide) / 2, FLOOR - tall, wide, tall, "gone"))
        words = "not recorded" if value is None else _n(value, unit) if unit else f"{value:,}"
        out.append(f'<rect class="hit" x="{x:.1f}" y="0" width="{slot:.1f}" height="{FLOOR}" '
                   f'data-tip="Shift of {_e(_date(date))}: {words}"/>')
    return _svg(f"{title}, one column for each of {_n(len(rows), 'shift')}.", out)


#: (name, legend, the `flow` counts it adds up)
ABOVE = (("new", "New", ("new",)), ("back", "Came back", ("back",)))
BELOW = (("fixed", "Went away, fix confirmed", ("fixed",)),
         ("gone", "Went away, no confirmed fix", ("gone", "alarm")))


def updown(days: list, since: str, today: str) -> str:
    """New findings above the line, the ones that went away below it."""
    def total(day, side):
        return sum(day[f] for _n, _l, fields in side for f in fields)
    up = nice(max((total(d, ABOVE) for d in days), default=0))
    down = nice(max((total(d, BELOW) for d in days), default=0))
    floor, tall = 176, 164
    unit = tall / (up + down)
    zero = TOP + up * unit
    count = max(1, _span(since, today))
    slot = (W - LEFT - RIGHT) / count
    wide = min(24, slot - 2)
    by = {d["date"]: d for d in days}
    out = [_rule(TOP, _tick(up)), _rule(zero, "0"), _rule(floor, _tick(down)),
           _ends(_short(since), _short(today), 198)]
    for date, day in by.items():
        x = LEFT + slot * (_span(since, date) - 1)
        words = []
        for side, sign in ((ABOVE, -1), (BELOW, 1)):
            at = zero
            for name, label, fields in side:
                value = sum(day[f] for f in fields)
                if not value:
                    continue
                size = value * unit
                y = at - size if sign < 0 else at
                out.append(_bar(x + (slot - wide) / 2, y + (1 if sign > 0 else 0), wide,
                                max(1, size - 1), name))
                at += sign * size
                words.append(f"{value} {label.lower()}")
        words += [f"{day['changed']:+} because a check changed"] if day["broken"] else []
        words += [f"{_n(day['doubt'], 'change')} could not be compared"] if day["doubt"] else []
        out.append(f'<rect class="hit" x="{x:.1f}" y="0" width="{slot:.1f}" height="{floor}" '
                   f'data-tip="{_e(_date(date))}: {_e(_join(words) if words else "no change")}"/>')
    return _svg(f"New findings and findings that went away, {_date(since)} to {_date(today)}.",
                out, 206)


# --- the sentences ---------------------------------------------------------------

def moves(moved: dict) -> list[str]:
    away = moved["fixed"] + moved["alarm"] + moved["gone"]
    return [t for n, t in ((moved["new"], f"{moved['new']} new"),
                           (moved["back"], f"{moved['back']} came back"),
                           (away, f"{away} went away")) if n]


def kind_sentence(view: dict) -> str:
    if view["now"] is None:
        state = view["why"].partition(" ")[0]
        return "Not known today: " + GAP_WORDS.get(state, "it was not recorded") + "."
    if view["verdict"] == "early":
        return ("Too early for a trend: " + ("only one" if view["points"] else "no")
                + " day in this period can be compared.")
    since = _date(view["since"])
    if view["breaks"]:
        return (f"The check itself changed on {_join([_date(d) for d in view['breaks']])}, "
                "so earlier days cannot be compared.")
    moved = view["moved"]
    parts = moves(moved)
    if view["verdict"] == "unclear":
        return (f"Unclear since {since}: " + (f"{_join(parts)}, but " if parts else "")
                + f"{_n(moved['doubt'], 'change')} could not be compared.")
    if not parts:
        what = "None" if not view["now"] else "No change"
        return (f"{what} seen since {since}, but not everything could be checked."
                if view["partial"] else f"{what} since {since}.")
    head = {"better": "Fewer", "worse": "More", "level": "No net change"}[view["verdict"]]
    return (f"{head} since {since}: {_join(parts)}."
            + (f" Another {_n(moved['doubt'], 'change')} could not be compared." if moved["doubt"] else ""))


def health_sentence(kinds: list) -> str:
    out = []
    for verdict, words in VERDICT_WORDS:
        names = [k["title"][0].lower() + k["title"][1:] for k in kinds
                 if ("seen" if k["verdict"] == "level" and k["partial"] and not moves(k["moved"])
                     else k["verdict"]) == verdict]
        if names:
            out.append(f"{words}: {_join(names)}.")
    return " ".join(out)


def demand_sentence(d: dict, kinds: int, today: str, fixes_read: bool) -> str:
    if not d["sources"]:
        return "Not known yet. No check has enough history for this period."
    m = d["moved"]
    came, away = m["new"] + m["back"], m["fixed"] + m["alarm"] + m["gone"]
    when = f"Since {_date(d['since'])}" if d["until"] == today else \
        f"Between {_date(d['since'])} and {_date(d['until'])}"
    text = f"{when}, {_n(came, 'finding')} arrived and {away} went away"
    if m["broken"] or m["doubt"]:
        text += "."
        if m["doubt"]:
            text += f" Another {_n(m['doubt'], 'change')} could not be compared."
        if m["broken"]:
            text += " A check itself also changed, so not every day can be compared."
    else:
        text += (f", so the list grew by {came - away}." if came > away else
                 f", so the list shrank by {away - came}." if away > came else
                 ", so the list stayed the same length.")
    if d["partial"]:
        text += " Some checks could not see everything, so there may be more."
    if away:
        text += (f" {m['fixed'] or 'None'} of those that went away could be matched to a "
                 "confirmed fix." if fixes_read else
                 " Whether fixes explain it could not be read.")
    left = len(d["left_out"])
    if left:
        text += (f" This leaves out all or part of {left} of the {kinds} kinds of finding, which "
                 "were not read on both days.")
    return text


def _median(values: list) -> str:
    value = median(values)
    return f"{value:,.0f}" if value >= 100 or value == int(value) else f"{value:,.1f}"


def series_sentence(rows: list, field: str, one: str, many: str) -> str:
    """The last shift against the middle of the ones before it."""
    known = [r[field] for r in rows if r[field] is not None]
    last = rows[-1][field]
    if last is None or not known:
        return "The last shift did not record it."
    text = f"The last shift: {_n(last, one, many)}."
    before = known[:-1]
    if len(before) >= 3:
        text += f" Usual before that: {_median(before)}."
    return text


# --- the sections ----------------------------------------------------------------

def _kind_card(view: dict, today: str) -> str:
    now = ("Not known" if view["now"] is None else
           f"{view['now']:,}" + (" <small>or more</small>" if view["at_least"] else ""))
    chart = line(view["points"], view["breaks"], today, view["title"]) \
        if len(view["points"]) > 1 else ""
    return (f'<article class="organ-card"><h3>{_e(view["title"])}</h3><div class="now">{now}</div>'
            f"{chart}<p>{_e(kind_sentence(view))}</p></article>")


def _sum_table(d: dict) -> str:
    m = d["moved"]
    rows = [(f"In these checks on {_date(d['since'])}", d["start"], "total"), ("New", m["new"], "+"),
            ("Came back", m["back"], "+"), ("Went away, fix confirmed", m["fixed"], "-"),
            ("Went away, no confirmed fix", m["gone"], "-")]
    if m["alarm"]:
        rows.append(("Went away, false alarm", m["alarm"], "-"))
    if m["broken"]:
        rows.append(("A check changed", m["changed"], "±"))
    if m["doubt"]:
        rows.append(("Changes that could not be compared", m["unclear"], "±"))
    rows.append((f"In these checks on {_date(d['until'])}", d["end"], "total"))
    out = []
    for label, value, sign in rows:
        shown = (f"{value:,}" if sign == "total" or not value else
                 f"{value:+,}" if sign == "±" else f"{'+' if sign == '+' else '−'}{value:,}")
        out.append(f'<tr{" class=total" if sign == "total" else ""}><th scope="row">{_e(label)}</th>'
                   f"<td>{shown.replace('-', '−')}</td></tr>")
    return f'<table class="sum"><tbody>{"".join(out)}</tbody></table>'


def _demand(d: dict, kinds: int, today: str, fixes_read: bool) -> str:
    out = f'<p class="say">{_e(demand_sentence(d, kinds, today, fixes_read))}</p>'
    if not d["sources"]:
        return out
    key = "".join(f'<li><i class="fill-{name}"></i>{_e(label)}</li>'
                  for name, label, _f in (*ABOVE, *BELOW))
    return (out + f'<div class="two"><div>{updown(d["days"], d["since"], d["until"])}'
            f'<ul class="key">{key}</ul></div>{_sum_table(d)}</div>')


def _list(heading: str, note: str, rows: list) -> str:
    items = "".join(f"<li><b>{_e(title)}</b> <span class=\"muted\">{_e(where)}</span>"
                    f"<p>{text}</p></li>" for title, where, text in rows)
    return (f'<article class="organ-card"><h3>{_e(heading)}</h3><p>{_e(note)}</p>'
            + (f'<ul class="work">{items}</ul>' if items else "") + "</article>")


def _shared(n: int) -> str:
    return f", reported {n} times over" if n > 1 else ""


def turns_sentence(t: dict | None) -> str:
    if not t:
        return "Not known: the shift records could not be read at this refresh."
    if not t["shifts"]:
        return "No shift has recorded this yet."
    late = [r for r in t["kinds"] if r["waited"] > 1 and r["waiting"]]
    gone = [r["name"] for r in t["kinds"] if r["waited"] > 1 and r["waiting"] is None]
    text = ("A shift can take on only a few tasks that need your review, so each one is a turn. "
            f"This covers {_n(t['shifts'], 'shift')}. ")
    if not late and gone:
        return (text + f"{_join(gone)} had been passed over, but the last shift put none off: "
                "they may have cleared, not been read, or be waiting for another reason.")
    if not late:
        return text + "No kind of problem waiting now has been passed over twice since its last turn."
    top = [r for r in late if r["waited"] == late[0]["waited"]]
    return (text + f"{_join([r['name'] for r in top])} waited longest: passed over in "
            f"{late[0]['waited']} shifts without a turn.")


def _turns(t: dict | None) -> str:
    """Which kinds of problem shifts take on. The last column replays every shift
    with the longest wait first; `in_use` says whether shifts choose that way."""
    use = ("Shifts now choose this way, except that something newly broken goes first. It changes"
           if t and t.get("in_use") else "Shifts do not use that order, and it would change")
    out = f'<h3>Who gets a turn?</h3><p class="say">{_e(turns_sentence(t))}</p>'
    if not t or not t["kinds"]:
        return out
    rows = "".join(
        f'<tr><th scope="row">{_e(r["name"])}</th><td>{r["waited"]}</td>'
        f'<td>{"–" if r["waiting"] is None else format(r["waiting"], ",")}</td>'
        f'<td>{r["turns"]}</td><td>{r["fairer_turns"]}</td></tr>' for r in t["kinds"])
    return (out + '<div class="scroll" tabindex="0" role="region" aria-label="Turns by kind">'
            '<table class="days"><thead><tr><th scope="col">Kind of problem</th>'
            '<th scope="col">Shifts missed</th><th scope="col">Put off last shift</th>'
            '<th scope="col">Turns so far</th><th scope="col">Turns if longest wait went first</th>'
            f'</tr></thead><tbody>{rows}</tbody></table></div>'
            '<p class="say muted">Shifts missed counts those since its last turn. A dash means the '
            "last shift put none off: they may have cleared, not been read, or be waiting for "
            f"another reason. The last column replays these shifts with the longest wait first. {use} "
            "which problems are tried, not how many.</p>")


def _why_lasting(r: dict) -> str:
    said = [f"Reported in {r['repos']} repositories"] * (r["repos"] > 1)
    said += [f"{'c' if said else 'C'}losed or cleared up "
             f"{_n(r['returned'], 'time')} and listed now"] * (r["returned"] > 1)
    return "; ".join(said) + "."


def _waiting(w: dict, title, where) -> str:
    least = "at least " if w["at_least"] else ""
    text = (f"{least}{_n(w['findings'], 'finding')} listed now, from {least}"
            f"{_n(w['problems'], 'separate problem')}.")
    text = "Not known today." if w["unread"] and not w["findings"] else text[0].upper() + text[1:]
    if w["unread"]:
        text += " Some checks were not read today."
    if w["findings"]:
        text += (f" {_n(w['over_30'], 'problem has', 'problems have')} been listed for more than 30 days."
                 if w["over_30"] else " None is known to have been listed for more than 30 days.")
        if w["minimums"]:
            text += (f" Counting every problem, {w['minimums']} may have waited longer than shown, "
                     "because the record does not reach back to the day they began.")
    old = [(title(r["key"]), where(r["key"]),
            _e(f"{'At least ' if r['at_least'] else ''}{_n(r['days'], 'day')}{_shared(r['findings'])}"))
           for r in w["oldest"]]
    off = [(title(r["key"]), where(r["key"]),
            _e(f"Put off in {r['times']} of {w['lists']} shifts{_shared(r['findings'])}"))
           for r in w["put_off"]]
    back = [(title(r["key"]), where(r["key"]), _e(f"Came back {_n(r['times'], 'time')}"))
            for r in w["returned"]]

    last = [(title(r["key"]), "" if r["repos"] > 1 else where(r["key"]), _e(_why_lasting(r)))
            for r in w["prevent"]]

    def more(shown, total, words):
        return f"{shown} of {total:,}, {words}." if total > shown else f"{words[0].upper()}{words[1:]}."
    lists = [_list("Waiting longest", more(len(old), w["problems"], "longest first")
                   if old else "Not known: some checks were not read today."
                   if w["unread"] else "Nothing is waiting.", old),
             _list("Put off most often", more(len(off), w["put_off_total"], "most often first")
                   if off else "Not known: fewer than two shifts recorded what they put off."
                   if w["lists"] < 2 else
                   "No problem known to be listed now was put off more than once.", off),
             _list("Came back", more(len(back), w["returned_total"], "most often first") if back else
                   "No problem listed now is known to have gone away and returned.", back),
             _list("Worth one lasting fix?", more(len(last), w["prevent_total"],
                                                  "most often returned first, then most widespread")
                   if last else "Not known: some checks or task records were not read today."
                   if w["unread"] or not w["prevent_read"] else "Nothing listed now keeps returning or spans many repositories.",
                   last)]
    return f'<p class="say">{_e(text)}</p><div class="organ-grid">{"".join(lists)}</div>'


def _cost(t: dict) -> str:
    rows = t["shifts"]
    if not rows:
        return '<p class="say">No completed shift is on record.</p>'
    which = (f"The latest {len(rows)} of {t['shifts_total']} completed shifts"
             if t["shifts_total"] > len(rows) else f"All {len(rows)} completed shifts"
             if len(rows) > 1 else "The only completed shift")
    timed = [r["review_minutes"] for r in rows if r["review_minutes"] is not None]
    review = (f"Your review time was recorded for {_n(len(timed), 'maintenance-only shift')}: "
              + (f"usually {_median(timed)} min" if len(timed) > 2 else
                 _join([f"{v} min" for v in timed])) + ". Shifts shared with other work do not time "
              "maintenance separately." if timed else
              "Your review time is not known: no maintenance-only shift recorded it.")
    cards = []
    for field, title, unit, many in (("tokens", "Tokens used", "token", "tokens"),
                                     ("put_off", "Findings put off", "finding put off", "findings put off"),
                                     ("merged", "Fixes merged", "fix merged", "fixes merged")):
        data = [(r["date"], r[field]) for r in rows if r["date"]]
        chart = columns(data, title, "") if len(data) > 1 else ""
        cards.append(f'<article class="organ-card"><h3>{title}</h3>{chart}'
                     f"<p>{_e(series_sentence(rows, field, unit, many))}</p></article>")
    return (f'<p class="say">{_e(which)}, whatever period is chosen above. {_e(review)}</p>'
            f'<div class="organ-grid">{"".join(cards)}</div>')


STOPPED = {"cap": "the limit on tasks", "unfilled": "picked tasks that never ran",
           "review": "the review budget", "tokens": "the token allowance",
           "time": "the end of the shift", "work": "nothing was left waiting",
           "unknown": "not known"}


def limits_sentence(c: dict) -> str:
    """What stopped the shifts and what more slots could have added."""
    rows = c["rows"]
    why = [r["stopped"] for r in rows]
    parts = [f"{STOPPED[w]} in {why.count(w)}" for w in
             sorted(set(why), key=lambda w: (-why.count(w), w)) if w not in ("work", "unknown")]
    text = f"This covers {_n(len(rows), 'shift')}. "
    if parts:
        text += f"What stopped another task was {_join(parts)}. "
    early = [r for r in rows if r["ran_out"] and r["waiting"]]
    if early:
        text += (f"{_n(len(early), 'shift')} finished early while problems were still waiting: allowing "
                 f"{c['trial']} tasks that need your review could have started up to "
                 f"{sum(r['at_most'] or 0 for r in early)} more there. ")
    return text + ("The evidence is enough to try a higher limit: that is your decision."
                   if c["ready"] else "The evidence is not enough yet to change the limit.")


def _need(t: dict, c: dict) -> str:
    if t["met"] is None:
        have = "not known at this refresh"
    elif t["id"] == "share":
        have = "none judged yet" if t["have"] is None else f"{round(100 * t['have'])}% so far"
    else:
        have = f"{t['have']} so far"
    need = {"held": f"{t['need']} shifts that used every slot and finished early with problems waiting",
            "timed": f"{t['need']} maintenance-only shifts with your review time recorded",
            "judged": f"{t['need']} maintenance fixes that later checks could judge",
            "share": f"At least {round(100 * t['need'])}% of those fixes confirmed"}[t["id"]]
    return f"<li><b>{'Met' if t['met'] else 'Not met'}:</b> {_e(need)} ({_e(have)}).</li>"


def _limits(c: dict | None) -> str:
    if not c or c.get("error"):
        return '<p class="say">Not known: the shift records could not be read at this refresh.</p>'
    if not c["rows"]:
        return '<p class="say">No completed shift has recorded its limits yet.</p>'

    def of(used, total, unit=""):
        shown = ["not known" if v is None else f"{v:,}" for v in (used, total)]
        return f"{shown[0]} of {shown[1]}{unit}"

    def share(r):
        return "not known" if r["tokens"] is None or not r["token_limit"] \
            else f"{round(100 * r['tokens'] / r['token_limit'])}%"
    def early(r):
        return "no" if r["to_the_end"] else "not known" if r["early_minutes"] is None \
            else f"{r['early_minutes']} min"
    rows = "".join(
        f'<tr><th scope="row">{_e(r["slot"])}</th><td>{_e(STOPPED[r["stopped"]])}</td>'
        f'<td>{early(r)}</td><td>{"not known" if r["at_most"] is None else r["at_most"]}</td>'
        f'<td>{of(r["review_forecast"], r["review_budget"], " min")}</td>'
        f'<td>{"not known" if r["review_actual"] is None else str(r["review_actual"]) + " min"}</td>'
        f'<td>{share(r)}</td></tr>' for r in reversed(c["rows"]))
    full = sum(r["workers_full"] for r in c["rows"])
    names = {"reactive": "New breakages", "debt": "Older problems"}
    dash = lambda v: "not known" if v is None else f"{v:,}"  # noqa: E731
    kinds = "".join(
        f'<tr><th scope="row">{names[w["group"]]}</th><td>{w["picked"]:,}</td>'
        f'<td>{dash(w["merged"])}</td><td>{dash(w["confirmed"])}</td><td>{dash(w["elsewhere"])}</td><td>{w["waiting"]:,}</td></tr>'
        for w in c["work"])

    def table(label, heads, body):
        return (f'<div class="scroll" tabindex="0" role="region" aria-label="{label}">'
                '<table class="days"><thead><tr>'
                + "".join(f'<th scope="col">{h}</th>' for h in heads)
                + f"</tr></thead><tbody>{body}</tbody></table></div>")
    return (f'<p class="say">{_e(limits_sentence(c))}</p>'
            + table("Limits by shift", ("Shift", "What stopped another task", "Finished early",
                                        f"Most more tasks if {c['trial']} were allowed",
                                        "Review time forecast", "Review time you recorded",
                                        "Token allowance used"), rows)
            + '<p class="say muted">The most more tasks is an upper bound: some might have been refused, and '
            "starting a task does not mean fixing a problem. The review forecast is not a fixed limit, so a "
            f"shift can pass it. It allows {c['minutes']} minutes for most tasks that need your review, and "
            "covers the whole shift, with work carried in. Your recorded time is for the whole shift too."
            + (f" All worker places were in use at some point in {_n(full, 'shift')}." if full else "")
            + "</p>"
            + "<h3>What the work went on</h3>"
            + table("Work by kind", ("Kind of work", "Problems picked", "Maintenance fix merged",
                                     "Of those, confirmed", "Fixed by other work", "Put off by the last shift"), kinds)
            + '<p class="say muted">Tokens are recorded for each shift, not each task, so the cost of each '
            "kind is not known. Work to prevent problems is not marked in shift records.</p>"
            "<h3>Before trying a higher limit</h3>"
            f'<ul class="work">{"".join(_need(t, c) for t in c["tests"])}</ul>')


def _achieved(rows: list | None, title, where, link) -> str:
    if rows is None:
        return '<p class="say">Not known: the results of past fixes could not be read.</p>'
    if not rows:
        return '<p class="say">No fix has been confirmed yet.</p>'
    items = "".join(
        f"<li><b>{_e(title(r['key']))}</b> <span class=\"muted\">{_e(where(r['key']))}</span>"
        f"<p>Fixed {_date(r['merged_at'][:10])}, confirmed gone {_date(r['confirmed_on'])}"
        + (f" · {link('https://github.com/' + r['pr'].replace('#', '/pull/'), r['pr'].partition('/')[2])}"
           if r["pr"] else "") + "</p></li>" for r in rows)
    return f'<ul class="work">{items}</ul>'


def _table(view: dict) -> str:
    kinds, moved = view["kinds"], {d["date"]: d for d in view["demand"]["days"]}
    by = [{p["date"]: p for p in k["points"]} for k in kinds]
    days = sorted({d for k in by for d in k} | set(moved), reverse=True)
    head = "".join(f'<th scope="col">{_e(k["title"])}</th>' for k in kinds)
    rows = []
    for d in days:
        cells = [f"{k[d]['value']:,}{'+' if k[d]['at_least'] else ''}" if d in k else "–" for k in by]
        m = moved.get(d)
        star = "*" if m and (m["broken"] or m["doubt"]) else ""
        cells += [f"{n}{star}" for n in (m["new"] + m["back"], m["fixed"] + m["alarm"] + m["gone"])] if m \
            else ["–", "–"]
        rows.append(f'<tr><th scope="row">{_date(d)}</th>'
                    + "".join(f"<td>{c}</td>" for c in cells) + "</tr>")
    return ('<div class="scroll" tabindex="0" role="region" aria-label="Findings by day">'
            f'<table class="days"><thead><tr><th scope="col">Day</th>{head}<th scope="col">Arrived</th>'
            f'<th scope="col">Went away</th></tr></thead><tbody>{"".join(rows)}</tbody></table></div>')


def _views(t: dict, draw) -> str:
    return "".join(f'<div data-view="{n}"{" hidden" if i else ""}>{draw(v)}</div>'
                   for i, (n, v) in enumerate(t["views"].items()))


def _period(t: dict) -> str:
    shown = next(iter(t["views"]))
    buttons = "".join(
        f'<button type="button" data-days="{r["days"]}" aria-pressed="{str(r["days"] == shown).lower()}"'
        f'{"" if r["ready"] else " disabled"}>{r["days"]} days</button>' for r in t["ranges"])
    later = [f"{r['days']} days from {_date(r['from'], year=True)} at the earliest"
             for r in t["ranges"] if not r["ready"] and r["from"]]
    return (f'<div class="period" role="group" aria-label="Period shown" hidden>{buttons}</div>'
            + (f'<p class="muted say">Not enough history yet: {_e("; ".join(later))}.</p>'
               if later else ""))


def analysis(t: dict | None, title, where, link) -> list[str]:
    """The page's analysis sections. `title` and `where` name a finding from its
    key and `link` makes an anchor, all from the page's own module."""
    if not t:
        return []
    if t.get("error"):
        return ['<h2 id="trends">Trends</h2>',
                "<p>Not known: the maintenance history could not be read at this refresh.</p>"]
    kinds = len(next(iter(t["views"].values()))["kinds"])
    return ['<div class="trends">', '<h2 id="trends">Is the code getting healthier?</h2>',
            _period(t),
            _views(t, lambda v: f'<p class="say">{_e(health_sentence(v["kinds"]))}</p>'
                   '<div class="organ-grid">'
                   + "".join(_kind_card(k, t["today"]) for k in
                             sorted(v["kinds"], key=lambda k: len(k["points"]) < 2)) + "</div>"),
            '<h2 id="demand">Is maintenance keeping up?</h2>',
            _views(t, lambda v: _demand(v["demand"], kinds, t["today"], t["fixes_read"])),
            '<h2 id="waiting">What keeps waiting?</h2>',
            _waiting(t["waiting"], title, where), _turns(t.get("turns")),
            '<h2 id="cost">What does it cost?</h2>', _cost(t),
            '<h2 id="limits">Do shifts have the right limits?</h2>', _limits(t.get("capacity")),
            '<h2 id="achieved">What was achieved?</h2>',
            _achieved(t["achievements"], title, where, link), "</div>"]


def numbers(t: dict | None) -> list[str]:
    """The table behind the graphs."""
    if not t or t.get("error"):
        return []
    return ['<div class="trends">', '<h2 id="numbers">The numbers behind the graphs</h2>',
            f'<p class="say muted">Read up to {_date(t["today"], year=True)}. A dash is a day that '
            "cannot be compared. A plus means there may be more. Arrived and went away cover only "
            "the checks read on both the first and the last day of the period, and a star means that some "
            "findings could not be compared that day.</p>",
            _views(t, _table), "</div>"]
