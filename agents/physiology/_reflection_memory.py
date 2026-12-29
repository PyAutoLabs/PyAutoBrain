"""Read PyAutoMemory for a Reflection review: one topic and the evidence near it.

`collect` gathers a bounded pack: the topic's page, its closest pages, the source
entries behind them, and the places elsewhere that rely on the topic. It grades each
source entry by what the entry itself says, because most of Memory's entries record a
paper's title and nothing it found. `survey` ranks topics from counts alone.

It judges no science. It reads one local checkout, opens no paper and writes nothing.
Pages are found by slug, as Memory's own link check does, never by a fixed path.
"""

import hashlib
import json
import re
import subprocess
from pathlib import Path

#: What one review may read. Memory asks for the index and two or three pages, so
#: that is what is read whole. Everything else is a single entry or passage.
BUDGET = {"pages": 3, "follow": 2, "entries": 16, "mentions": 24, "claims": 10, "findings": 8}
TOPIC = re.compile(r"[a-z0-9-]+/[a-z0-9-]+")
#: A page a review may quote. `seed/` is left out: Memory says never to cite it.
PAGE = re.compile(r"wiki/([\w-]+)/(concepts|entities|sources)/[\w-]+\.md")

#: What a source entry can bear, best first.
CLAIMS, TITLE_ONLY, NO_CLAIMS, UNVERIFIED = "claims", "title only", "no claims", "unverified"
GRADES = {
    CLAIMS: "says what the paper found",
    TITLE_ONLY: "records the paper's title and scope, not what it found",
    NO_CLAIMS: "names the paper and says nothing it supports",
    UNVERIFIED: "not checked against the paper: Memory says not to use it as evidence",
}
#: The filled-in sentences of an entry nobody has read the paper for.
_BOILERPLATE = re.compile(
    r"verified public title/reference scope|^Provides citable context for .*verified scope"
)
_ENTRY = re.compile(r"^## (?!See also\s*$)(.+?)\n(.*?)(?=^## |\Z)", re.M | re.S)
_KEY = re.compile(r"^\*\*Canonical BibTeX key:\*\*\s*`([^`]+)`\s*$", re.M)
_SUPPORTS = re.compile(r"^\*\*Supports:\*\*[ \t]*\n(.*?)(?=^\*\*|\Z)", re.M | re.S)
_LINK = re.compile(r"\[\[([^\[\]]{1,200}?)\]\]", re.S)
_CODE = re.compile(r"^\s*(```|~~~).*?^\s*\1\s*$|`[^`\n]*`", re.M | re.S)
_FRONT = re.compile(r"\A---\n(.*?)\n---\n", re.S)
_SEE_ALSO = re.compile(r"^## See also\s*$.*", re.M | re.S)
_YEAR = re.compile(r"(?<!\d)(?:19|20)\d\d(?!\d)")
_BIB = re.compile(r"^\s*@(?!comment|string|preamble)\w+\s*[({]\s*([^,\s]+)\s*,(.*?)(?=^\s*@|\Z)",
                  re.M | re.S | re.I)
_BIB_FIELD = r"\b{}\s*=\s*[{{\"]?(.*?)[}}\"]?\s*,?\s*$"
_ARXIV = re.compile(r"(?<![\w./])(\d{4}\.\d{4,5}|astro-ph/\d{7})(?!\d)")
_DOI = re.compile(r"\b10\.\d{4,9}/[^\s;,)\]]+")
#: "Birrer 2020", "Birrer et al. (2020)", "Schneider & Sluse 2014".
_CITED = re.compile(
    r"\b([A-Z][\w'’]+(?:-[A-Z]\w+)?)(?:\s+et\s+al\.?|\s+(?:&|and)\s+[A-Z][\w'’-]+)?"
    r",?\s*(?:/\s*)?\(?((?:19|20)\d\d)(?!\d)"
)
_NOT_AUTHORS = frozenset(
    "January February March April May June July August September October November December "
    "In Since By Before After Until From The Pre Post Early Late".split()
)
READING = ("reading-queue.md", "arxiv-inbox.md", "arxiv-interests.md")


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()[:16]


def flat(text):
    return " ".join(text.split())


def body_of(text):
    """A page without its frontmatter or its closing list of links."""
    return _SEE_ALSO.sub("", _FRONT.sub("", text))


def targets(text):
    """The slugs a text links to, in order, without anchors or labels."""
    found = (re.split(r"[#|]", raw)[0] for raw in _LINK.findall(_CODE.sub(" ", text)))
    return list(dict.fromkeys(filter(None, map(flat, found))))


class Memory:
    """One checkout, read once."""

    def __init__(self, root):
        self.root = Path(root)
        if not (self.root / "wiki").is_dir():
            raise ValueError(f"no PyAutoMemory checkout at {self.root}")
        self.pages = {}
        for path in sorted(self.root.glob("wiki/*/*/*.md")):
            name = path.relative_to(self.root).as_posix()
            self.pages[name] = path.read_text(encoding="utf-8", errors="replace")
        self.slugs = {}
        for name in self.pages:
            _, _, folder, _ = name.split("/")
            stem = Path(name).stem
            self.slugs.setdefault(stem, name)
            if folder in ("sources", "seed"):
                self.slugs[f"{folder}-{stem}"] = name
        for path in self.root.glob("wiki/**/*.md"):  # indexes and logs may be linked too
            self.slugs.setdefault(path.stem, path.relative_to(self.root).as_posix())
        self.entries = [entry for name in self.pages for entry in self._entries(name)]
        self.links = {name: targets(text) for name, text in self.pages.items()}
        bib = self.root / "bibliography" / "pyautomemory.bib"
        text = bib.read_text(encoding="utf-8", errors="replace") if bib.is_file() else ""
        self.papers = {}
        for key, fields in _BIB.findall(text):
            author, year = (
                re.search(_BIB_FIELD.format(field), fields, re.I | re.M)
                for field in ("author", "year")
            )
            self.papers[key] = {
                "author": author[1].casefold() if author else "",
                "year": int(_YEAR.search(year[1])[0]) if year and _YEAR.search(year[1]) else None,
                "text": fields.casefold(),
            }
        self.reading = []
        for name in READING:
            path = self.root / name
            lines = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
            self.reading += [(name, flat(line)) for line in lines if " — " in line]
        self._all = "\n".join([*self.pages.values(), text, *(t for _, t in self.reading)]).casefold()

    def _entries(self, page):
        """The per-paper sections of a source or seed page."""
        _, wiki, folder, _ = page.split("/")
        if folder not in ("sources", "seed"):
            return []
        out = []
        for heading, body in _ENTRY.findall(self.pages[page]):
            key, supports = _KEY.search(body), _SUPPORTS.search(body)
            bullets = [
                flat(bullet)
                for bullet in re.split(r"^\s*[-*] ", supports[1], flags=re.M)[1:]
            ] if supports else []
            claims = [
                b for b in bullets if not b.startswith("TODO") and not _BOILERPLATE.search(b)
            ]
            if folder == "seed" or not key or "**Supports TODO:**" in body:
                grade = UNVERIFIED
            elif claims:
                grade = CLAIMS
            else:
                grade = TITLE_ONLY if bullets else NO_CLAIMS
            years = _YEAR.findall(heading) or _YEAR.findall(key[1] if key else "")
            out.append({
                "page": page,
                "entry": flat(heading),
                "key": key[1] if key else None,
                "grade": grade,
                "year": int(years[0]) if years else None,
                "claims": claims if grade == CLAIMS else [],
                "text": body.strip(),
            })
        return out

    def topic(self, name):
        """The page of a `<wiki>/<slug>` topic."""
        if not TOPIC.fullmatch(name):
            raise ValueError(f"{name!r} is not a topic such as lensing/mass-sheet-degeneracy")
        wiki, slug = name.split("/")
        for folder in ("concepts", "entities"):
            page = f"wiki/{wiki}/{folder}/{slug}.md"
            if page in self.pages:
                return page
        raise ValueError(f"Memory has no concept or entity page for {name}")

    def topics(self):
        return [
            f"{page.split('/')[1]}/{Path(page).stem}"
            for page in self.pages
            if page.split("/")[2] == "concepts"
        ]

    def relies_on(self, page):
        """The other concept and entity pages that link to this one."""
        slug = Path(page).stem
        return [
            name for name, links in self.links.items()
            if name != page and slug in links and name.split("/")[2] in ("concepts", "entities")
        ]

    def concerning(self, page):
        """The source entries filed under a topic, best evidence first."""
        slug = Path(page).stem
        named = {(author.casefold(), year) for author, year in cited(body_of(self.pages[page]))}
        found = []
        for entry in self.entries:
            if entry["page"].split("/")[2] == "seed":
                continue
            on_page = any(
                author in entry["entry"].casefold() and entry["year"]
                and abs(entry["year"] - year) <= 1
                for author, year in named
            )
            if slug in targets(entry["text"]) or on_page:
                found.append({**entry, "named_on_page": on_page})
        order = tuple(GRADES)
        found.sort(key=lambda e: (
            order.index(e["grade"]), not e["named_on_page"], -(e["year"] or 0), e["entry"]))
        return found

    def unknown_papers(self, text):
        """Papers a text names that Memory holds no record of, anywhere."""
        out = [found for found in _ARXIV.findall(text) if found not in self._all]
        out += [found for found in _DOI.findall(text) if found.casefold().rstrip(".") not in self._all]
        for author, year in cited(text):
            name = author.casefold()
            known = any(
                name in paper["author"] and paper["year"] and abs(paper["year"] - year) <= 1
                for paper in self.papers.values()
            ) or re.search(
                rf"\b{re.escape(name)}\b[^.\n]{{0,40}}\b{year}\b", self._all
            )
            if not known:
                out.append(f"{author} {year}")
        return list(dict.fromkeys(out))

    def commit(self):
        try:
            done = subprocess.run(
                ["git", "-C", str(self.root), "rev-parse", "HEAD"],
                capture_output=True, text=True, timeout=30,
            )
        except (OSError, subprocess.SubprocessError):
            return None
        return done.stdout.strip() if done.returncode == 0 else None


def cited(text):
    """(author, year) of each paper a text names in words, in order."""
    found = [
        (author, int(year)) for author, year in _CITED.findall(_CODE.sub(" ", text))
        if author not in _NOT_AUTHORS and not author.isupper()
    ]
    return list(dict.fromkeys(found))


def names_of(memory, page):
    """What prose calls a topic: its title without brackets, and its short name."""
    heading = re.search(r"^# (.+)$", memory.pages[page], re.M)
    title = heading[1] if heading else Path(page).stem.replace("-", " ")
    short = re.findall(r"\(([A-Z][A-Za-z0-9]{1,7})\)", title)
    return [flat(re.sub(r"\(.*?\)", "", title)), *short]


def _passages(text):
    """Bullets and paragraphs, one string each."""
    return [flat(p) for p in re.split(r"\n\s*\n|\n(?=\s*[-*] )", body_of(text)) if p.strip()]


def _mentions(memory, page, skip):
    """(passages elsewhere that link to the topic, pages that name it with no link)."""
    slug, names = Path(page).stem, names_of(memory, page)
    said = re.compile(r"\b(?:" + "|".join(map(re.escape, names)) + r")\b", re.I)
    found, unlinked = [], []
    for name, text in memory.pages.items():
        if name in skip or name.split("/")[2] not in ("concepts", "entities"):
            continue
        linked = slug in memory.links[name]
        for passage in _passages(text):
            if slug in targets(passage) or said.search(_LINK.sub(" ", passage)):
                found.append({"page": name, "text": passage[:600]})
                if not linked:
                    unlinked.append(name)
    return found, list(dict.fromkeys(unlinked))


def _signals(memory, page, entries, unlinked):
    """What counting can show: gaps in the records, not faults in the science."""
    out = []
    body = body_of(memory.pages[page])
    for author, year in cited(body):
        match = [e for e in entries if author.casefold() in e["entry"].casefold()
                 and e["year"] and abs(e["year"] - year) <= 1]
        best = match[0]["grade"] if match else None
        if best != CLAIMS:
            out.append({
                "signal": "weak citation",
                "text": f"the page names {author} {year}, and Memory "
                + (f"has only an entry that is {best}" if best else "has no entry for it here"),
            })
    for entry in entries:
        if entry["grade"] == CLAIMS and not entry["named_on_page"]:
            out.append({
                "signal": "evidence not on the page",
                "text": f"{entry['entry']} is filed under this topic and the page does not name it",
            })
    keys = {}
    for entry in entries:
        if entry["key"]:
            keys.setdefault(entry["key"], []).append(entry["entry"])
    out += [{"signal": "one paper, several entries", "text": f"{key}: {'; '.join(names)}"}
            for key, names in keys.items() if len(names) > 1]
    out += [{"signal": "no such page", "text": f"[[{slug}]]"}
            for slug in memory.links[page] if slug not in memory.slugs]
    out += [{"signal": "named without a link", "text": name} for name in unlinked]
    return out


def collect(memory, topic, budget=None, question=""):
    """The pack one review reads. The same Memory and arguments give the same pack."""
    budget = {**BUDGET, **(budget or {})}
    anchor = memory.topic(topic)
    back = memory.relies_on(anchor)
    near = [memory.slugs[s] for s in memory.links[anchor] if s in memory.slugs]
    near = [p for p in dict.fromkeys(near) if p != anchor and p.split("/")[2:3] == ["concepts"]]
    # A page that links back and shares more evidence is closer.
    filed = {(e["page"], e["entry"]) for e in memory.concerning(anchor)}
    near.sort(key=lambda p: (
        p not in back,
        -len(filed & {(e["page"], e["entry"]) for e in memory.concerning(p)}), p))
    chosen = [anchor, *near[: budget["pages"] - 1]]
    entries = memory.concerning(anchor)
    kept = entries[: budget["entries"]]
    mentions, unlinked = _mentions(memory, anchor, chosen)
    pack = {
        "topic": topic,
        "question": question,
        "budget": budget,
        "pages": [
            {"page": p, "role": "topic" if p == anchor else "close", "text": memory.pages[p]}
            for p in chosen
        ],
        "entries": kept,
        "mentions": mentions[: budget["mentions"]],
        "signals": _signals(memory, anchor, entries, unlinked),
        "may_open": list(dict.fromkeys(
            p for p in (*near, *(m["page"] for m in mentions)) if p not in chosen)),
        "left_out": {
            "entries": [f"{e['entry']} ({e['grade']})" for e in entries[budget["entries"]:]],
            "mentions": max(0, len(mentions) - budget["mentions"]),
        },
    }
    # What the review rests on. A change to any of it makes the review out of date.
    return {
        **pack,
        "fingerprint": digest([pack[k] for k in (
            "topic", "question", "budget", "pages", "entries", "mentions")]),
        "commit": memory.commit(),
    }


def page_print(memory, page):
    """A short name for one page's exact text, or None when it is gone."""
    return digest(memory.pages[page]) if page in memory.pages else None


def basis_print(memory, topic):
    """A short name for a topic's page and the evidence filed under it."""
    page = memory.topic(topic)
    return digest([memory.pages[page], [
        [e["page"], e["entry"], e["text"]] for e in memory.concerning(page)]])


def survey(memory):
    """Every concept page with the counts that say how much a review could matter."""
    out = []
    for topic in memory.topics():
        page = memory.topic(topic)
        entries = memory.concerning(page)
        grades = {g: sum(e["grade"] == g for e in entries) for g in GRADES}
        fresh = [e["entry"] for e in entries if e["grade"] == CLAIMS and not e["named_on_page"]]
        out.append({
            "topic": topic, "page": page, "reach": len(memory.relies_on(page)),
            "grades": grades, "fresh": fresh, "words": len(body_of(memory.pages[page]).split()),
        })
    return out
