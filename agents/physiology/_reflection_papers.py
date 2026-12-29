"""Find and fetch published papers for a Reflection lookup.

A script does the fetching, not the session, so that every quotation can be checked
against the words the server sent. Each paper is kept in the cycle's own folder under
`papers/`: `<id>.json` for the check and `<id>.txt` for reading. None is ever put in a
repository, as PyAutoMemory asks.

arXiv gives a paper's full text. A DOI gives at most its abstract, and is marked so.
Requests carry a generic client name and scientific search terms, nothing about us.
"""

import html
import json
import re
import shutil
import subprocess
import tempfile
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

from _checks import require
from _reflection_memory import flat

BUDGET = {"searches": 6, "papers": 4, "web": 8}
FULL, ABSTRACT = "full text", "abstract only"
HOSTS = ("export.arxiv.org", "arxiv.org", "api.crossref.org", "api.openalex.org",
         "api.semanticscholar.org")
CLIENT = "literature-lookup/1.0"
PAUSE = 3.0         # arXiv asks for one request every three seconds
RETRY = (5, 15, 30)
AGAIN = {406, 429, 500, 502, 503, 504}
SIZE = 60 * 1024 * 1024
_ATOM = "{http://www.w3.org/2005/Atom}"
_ARXIV = re.compile(
    r"(?:arxiv:|https?://arxiv\.org/(?:abs|pdf|html)/)?"
    r"(\d{4}\.\d{4,5}|[a-z-]+(?:\.[A-Z]{2})?/\d{7})(?:v\d+)?(?:\.pdf)?", re.I)
_DOI = re.compile(r"(?:doi:|https?://(?:dx\.)?doi\.org/)?(10\.\d{4,9}/\S+)", re.I)


def get(url, sleep=time.sleep, waits=RETRY, timeout=60):
    """The bytes at a URL. Only the hosts above are ever asked."""
    require(urllib.parse.urlparse(url).hostname in HOSTS, f"{url} is not a place papers are read")
    ask = urllib.request.Request(url, headers={"User-Agent": CLIENT})
    for wait in (*waits, None):
        try:
            with urllib.request.urlopen(ask, timeout=timeout) as reply:
                got = reply.read(SIZE + 1)
            require(len(got) <= SIZE, f"{url} is too large")
            return got
        except urllib.error.HTTPError as error:
            if error.code == 404:
                raise ValueError(f"nothing at {url}") from error
            if error.code not in AGAIN or wait is None:
                raise OSError(f"{url}: HTTP {error.code}") from error
        except (urllib.error.URLError, TimeoutError, ConnectionError) as error:
            if wait is None or "Tunnel connection failed" in str(error):
                raise OSError(f"{url} cannot be reached from here: {error}") from error
        sleep(wait)


def ready():
    """Refuse when a lookup could read nothing here, before a session is spent on one that
    would then report finding nothing."""
    require(shutil.which("pdftotext"), "pdftotext is not installed, so no paper can be read")
    _entries(get("https://export.arxiv.org/api/query?search_query=all:gravity&max_results=1",
                 waits=(5,), timeout=15))


#: What no search may carry: our repositories, a file path or an address.
_OURS = re.compile(r"pyauto|(?:^|[\s\"'(])(?:~|\.{0,2}/\w)[\w.-]*/|\b[a-z]:\\|\w@\w", re.I)


def refuse_private(terms, projects):
    """Refuse a search that says who we are or what we work on."""
    ours = [name for name in projects if name.casefold() in terms.casefold()]
    require(not ours, f"a search must not name our own projects: {', '.join(ours)}")
    require(not _OURS.search(terms), "a search must hold scientific terms only: no "
            "repository, file path or address")


def paper_id(text):
    """`arXiv:<id>` or `doi:<doi>`, however it was written."""
    text = text.strip()
    found = _ARXIV.fullmatch(text)
    if found:
        return f"arXiv:{found[1]}"
    found = _DOI.fullmatch(text)
    require(found, f"{text!r} is neither an arXiv id nor a DOI")
    return f"doi:{found[1].casefold()}"


# --- the cycle's folder --------------------------------------------------------------


def shelf(folder):
    return Path(folder) / "papers"


def _name(paper):
    return re.sub(r"[^\w.-]", "_", paper)


def held(folder):
    """{id: paper} of everything fetched for this cycle."""
    out = {}
    for path in sorted(shelf(folder).glob("*.json")):
        if path.name not in ("searches.json", "web.json"):
            paper = json.loads(path.read_text(encoding="utf-8"))
            out[paper["id"]] = paper
    return out


def searches(folder, name="searches.json"):
    path = shelf(folder) / name
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else []


def _keep(folder, name, text):
    shelf(folder).mkdir(parents=True, exist_ok=True)
    (shelf(folder) / name).write_text(text, encoding="utf-8")


# --- searching -------------------------------------------------------------------------


def _entries(raw):
    try:
        feed = ET.fromstring(raw)
    except ET.ParseError as error:
        raise OSError("arXiv sent something that is not an answer") from error
    out = []
    for entry in feed.findall(f"{_ATOM}entry"):
        name = (entry.findtext(f"{_ATOM}id") or "").strip().partition("/abs/")[2]
        link = _ARXIV.fullmatch(name)
        if link:
            out.append({
                "id": f"arXiv:{link[1]}",
                "url": f"https://arxiv.org/abs/{name}",     # the version that was read
                "title": flat(entry.findtext(f"{_ATOM}title") or ""),
                "authors": [flat(a.findtext(f"{_ATOM}name") or "")
                            for a in entry.findall(f"{_ATOM}author")],
                "year": int((entry.findtext(f"{_ATOM}published") or "0")[:4]),
                "abstract": flat(entry.findtext(f"{_ATOM}summary") or ""),
            })
    return out


def _arxiv(sleep, fetch, **asked):
    raw = fetch("https://export.arxiv.org/api/query?" + urllib.parse.urlencode(asked))
    sleep(PAUSE)
    return _entries(raw)


def search(folder, terms, projects=(), limit=8, fetch=get, sleep=time.sleep):
    """Papers on arXiv that match every word. Remembers the search, found or not."""
    words = re.findall(r"[\w-]+", terms)
    require(words, "search for something")
    refuse_private(terms, projects)
    done = searches(folder)
    require(len(done) < BUDGET["searches"], f"the {BUDGET['searches']} searches are used")
    found = _arxiv(sleep, fetch, search_query=" AND ".join(f"all:{w}" for w in words),
                   max_results=limit, sortBy="relevance")
    done.append({"terms": terms, "found": [paper["id"] for paper in found]})
    _keep(folder, "searches.json", json.dumps(done, indent=1))
    return found


def allow_web(folder, query, projects=()):
    """Let one web search out, and remember it. Only a shift can hold a session to this."""
    require(isinstance(query, str) and query.strip(), "search for something")
    refuse_private(query, projects)
    done = searches(folder, "web.json")
    require(len(done) < BUDGET["web"], f"the {BUDGET['web']} web searches are used")
    _keep(folder, "web.json", json.dumps([*done, query], indent=1, ensure_ascii=False))


# --- fetching ----------------------------------------------------------------------------


def words_of(pdf):
    """A PDF's text, with words split across lines joined again."""
    with tempfile.NamedTemporaryFile(suffix=".pdf") as file:
        file.write(pdf)
        file.flush()
        done = subprocess.run(["pdftotext", "-enc", "UTF-8", file.name, "-"],
                              capture_output=True, timeout=120)
    if done.returncode:
        raise ValueError("the PDF could not be read")
    text = unicodedata.normalize("NFKC", done.stdout.decode("utf-8", "replace"))
    return re.sub(r"([a-z])-\n([a-z])", r"\1\2", text)


def _from_arxiv(paper, fetch, sleep):
    number = paper.partition(":")[2]
    found = [p for p in _arxiv(sleep, fetch, id_list=number) if p["id"].casefold() == paper.casefold()]
    require(found, f"arXiv has no paper {number}")
    try:
        text, read = words_of(fetch(found[0]["url"].replace("/abs/", "/pdf/"))), FULL
    except FileNotFoundError:       # no pdftotext on this machine
        text, read = "", ABSTRACT
    except ValueError:              # withdrawn, or a PDF with no text in it
        text, read = "", ABSTRACT
    if len(text) < 2000:
        text, read = "", ABSTRACT
    return {**found[0], "text": text, "read": read}


def _from_doi(paper, fetch):
    doi = urllib.parse.quote(paper.partition(":")[2])
    record = json.loads(fetch(f"https://api.crossref.org/works/{doi}"))["message"]
    parts = (record.get("issued") or {}).get("date-parts") or [[None]]
    abstract = re.sub(r"<[^>]+>", " ", record.get("abstract") or "")
    for other in (_openalex, _semantic_scholar):
        if not abstract:
            try:
                abstract = other(doi, fetch)
            except (OSError, ValueError, KeyError, TypeError):
                pass
    return {
        "id": paper, "title": flat(html.unescape(" ".join(record.get("title") or []))),
        "authors": [flat(f"{a.get('given', '')} {a.get('family') or a.get('name', '')}")
                    for a in record.get("author") or []],
        "year": parts[0][0], "abstract": flat(html.unescape(abstract)), "text": "",
        "read": ABSTRACT, "url": f"https://doi.org/{doi}",
    }


def _openalex(doi, fetch):
    index = json.loads(fetch(f"https://api.openalex.org/works/doi:{doi}"))["abstract_inverted_index"]
    placed = sorted((at, word) for word, places in (index or {}).items() for at in places)
    return " ".join(word for _, word in placed)


def _semantic_scholar(doi, fetch):
    return json.loads(fetch("https://api.semanticscholar.org/graph/v1/paper/"
                            f"DOI:{doi}?fields=abstract"))["abstract"] or ""


def obtain(folder, asked, fetch=get, sleep=time.sleep):
    """One paper, from this cycle's folder or from its publisher's public record."""
    paper = paper_id(asked)
    have = held(folder)
    if paper in have:
        return have[paper]
    require(len(have) < BUDGET["papers"], f"the {BUDGET['papers']} papers are used")
    got = _from_arxiv(paper, fetch, sleep) if paper.startswith("arXiv:") \
        else _from_doi(paper, fetch)
    require(got["abstract"] or got["text"], f"{paper} exists, but nothing of it could be read")
    _keep(folder, f"{_name(paper)}.json", json.dumps(got, indent=1, ensure_ascii=False))
    _keep(folder, f"{_name(paper)}.txt", "\n".join([
        got["title"], ", ".join(got["authors"]), str(got["year"]), got["url"],
        f"[{got['read']}]", "", "ABSTRACT", got["abstract"], "", got["text"]]))
    return got


def said_in(paper):
    return paper["abstract"] + "\n\n" + paper["text"]


def citation(paper):
    """How a person would find it."""
    first = (paper["authors"] or ["Unknown"])[0].rstrip(" :")
    first = first if "collaboration" in first.casefold() else first.split()[-1]
    more = " et al." if len(paper["authors"]) > 1 else ""
    return f"{first}{more} {paper['year']}, {paper['title']} ({paper['id']})"
