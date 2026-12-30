"""Gather evidence about possible software waste in one bounded area. It judges nothing.

One repository, one path in it, one commit. The report lists `leads`: definitions,
files, configuration keys, dependencies, copies and stale-looking notes about which
the search found little sign of use. A lead is a question for a reviewer. Finding no
caller never means code is dead, so every lead also carries `cautions`: ways it could
be in use that this search cannot see. The reviewer must answer each one.

The search covers every repository in the Mind's `repos.yaml` that has a checkout
beside it, at a recorded commit. The others are named in `not_searched`.

Reads committed Git objects only, never the working files, and imports nothing it
inspects. Branches, stashes and leaked outputs belong to Hygiene: its own pre-scan is
quoted under `hygiene`, not repeated.
"""

import argparse
import ast
import hashlib
import json
import os
import re
import subprocess
import warnings
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path, PurePosixPath

import process_adaptation as pa  # puts the batch and agents directories on the path
from _remodelling_discovery import git, is_test, symbols
from _repo_paths import manifest_field, manifest_repos

BRAIN = Path(__file__).resolve().parents[2]
VERSION = 1
LIMITS = {"files": 400, "subjects": 4000, "leads": 40}
#: A word in more files than this is in wide use, so its uses are not read.
WIDE = 60
#: A function smaller than this many syntax nodes is not reported as a copy.
COPY_NODES = 60
#: Where a mention was found. Only `code` and `downstream` show use.
ROLES = ("code", "downstream", "tests", "exports", "imports", "strings", "config", "prose")
LIVE = ("code", "downstream")
SIGNALS = {
    "no-mention": "nothing searched mentions it outside its own definition",
    "prose-only": "only comments and documentation mention it",
    "exported-only": "it is exported or imported, and nothing searched uses it",
    "named-only": "only strings or configuration name it",
    "tests-only": "only tests use it",
    "used-by-leads": "only code that is itself a lead uses it",
    "same-body": "another function has the same body",
    "says-stale": "its own words say it is deprecated, temporary or superseded",
}
CAUTIONS = {
    "public-name": "Users outside every searched repository can call it.",
    "saved-by-name": "Saved results may name this class or its module by import path.",
    "hook": "Its class has bases, so a base class or framework may call it.",
    "decorated": "A decorator may register it or call it.",
    "named-in-string": "A string holds exactly this name, so it may be looked up by name.",
    "named-in-config": "A configuration file names it.",
    "dynamic-module": "Its module, or the package's __init__, looks names up at run time.",
    "run-by-hand": "It can be run directly, by a person or a scheduler.",
    "runs-itself": "Automation starts it, with no caller to find.",
    "tested": "Tests use it, so someone meant it to work. Removing it removes that coverage.",
    "open-in-mind": "An open, parked or condemned Mind record names it.",
    "recent": "It is under 30 days old, so its caller may not have landed.",
    "built-key": "Configuration keys are often built from class or section names at run time.",
    "other-import-name": "A dependency can be imported under another name, or be needed by another package.",
    "separate-on-purpose": "Copies can be kept apart on purpose, for different owners or backends.",
    "still-needed": "What it supports may still be in use, in old files or old installs.",
}
_STALE = re.compile(
    r"deprecat|backwards?[- ]compat|back-compat|\blegacy\b|\bshim\b|\bsuperseded\b|\bobsolete\b"
    r"|\bno longer (?:used|needed|required)|\btemporary (?:fix|hack|workaround|shim)"
    r"|\bremove (?:this|once|after|when)\b",
    re.I,
)
_PLAIN = {"staticmethod", "classmethod", "property", "abstractmethod", "cached_property",
          "wraps", "setter", "override", "dataclass"}
#: Files that tools find by name, so nothing mentions them.
_BY_NAME = {"__init__.py", "__main__.py", "conftest.py", "setup.py", "README.md", "AGENTS.md",
            "CLAUDE.md", "SKILL.md", "LICENSE", "CONTRIBUTING.md", "MANIFEST.in", "conf.py",
            "AI_POLICY.md", "CODE_OF_CONDUCT.md", "index.md", "pyproject.toml", "setup.cfg"}
#: Mind records about work that is not finished, and about work that is.
_OPEN = ("draft/", "active/", "active.md", "parked.md", "planned.md", "condemned.md", "queue.md")
_CONFIG = (".yaml", ".yml", ".toml", ".json", ".ini", ".cfg")
_PROSE = (".md", ".rst", ".txt", ".ipynb", ".tex", ".html", ".jsonl")
#: Digestion's own records name every subject it reviewed, which is not a use.
_OWN = "batches/digestion/"
#: Code in a package that is there for tests, so a test that uses it is its use.
_HELPER = re.compile(r"(^|/)(mocks?/|mock\.py$|fixtures\.py$|conftest\.py$)")
_CODE_FILES = (".py", ".sh", ".js", ".cjs", ".yml", ".yaml", "")


def _blobs(repo, commit, paths):
    """{path: text} at `commit`. A path Git cannot give is absent."""
    paths = [path for path in paths if "\n" not in path]
    done = subprocess.run(
        ["git", "--no-optional-locks", "-C", str(repo), "cat-file", "--batch"],
        input="".join(f"{commit}:{path}\n" for path in paths).encode(),
        env={**os.environ, "GIT_ALLOW_PROTOCOL": "", "GIT_NO_LAZY_FETCH": "1"},
        capture_output=True, timeout=60,
    )
    out, data, at = {}, done.stdout, 0
    for path in paths:
        end = data.find(b"\n", at)
        if end < 0:
            break
        head = data[at:end].split()
        at = end + 1
        if len(head) != 3 or not head[2].isdigit():
            continue  # "<name> missing"
        size = int(head[2])
        out[path] = data[at:at + size].decode("utf-8", "replace")
        at += size + 1
    return out


def _hits(repo, commit, words):
    """{word: {path: {line numbers}}} for whole-word mentions in tracked text."""
    found = defaultdict(lambda: defaultdict(set))
    words = sorted(words)
    for start in range(0, len(words), 1000):
        # One pattern, as Git matches many fixed strings several times more slowly.
        pattern = rf"\b(?:{'|'.join(map(re.escape, words[start:start + 1000]))})\b"
        try:
            out = git(repo, "grep", "-I", "-z", "-n", "-o", "-P", "--full-name",
                      "-e", pattern, commit, "--")
        except subprocess.CalledProcessError as error:
            if error.returncode == 1:  # no match
                continue
            raise
        for line in out.decode("utf-8", "replace").splitlines():
            path, number, word = line.split("\0")
            found[word][path.partition(":")[2]].add(int(number))
    return found


def _parse(text):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        try:
            return ast.parse(text)
        except (SyntaxError, ValueError, RecursionError):
            return None


class Module:
    """How each word on each line of one Python file is used."""

    def __init__(self, path, text):
        self.tree = _parse(text)
        self.how, self.imported = {}, set()
        if self.tree is None:
            return
        package = PurePosixPath(path).with_suffix("").parts[:-1]
        docs = set()  # a statement comes before its own value in the walk
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Expr):
                docs.add(id(node.value))
            elif isinstance(node, ast.Name):
                self._add(node.lineno, node.id, "code")
            elif isinstance(node, ast.Attribute):
                self._add(node.end_lineno, node.attr, "code")
            elif isinstance(node, ast.keyword) and node.arg:
                self._add(node.lineno, node.arg, "code")
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                self._add(node.lineno, node.name, "definition")
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                self._imports(node, package)
            elif isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs:
                exact = node.value.strip()
                for number in range(node.lineno, node.end_lineno + 1):
                    self.how.setdefault((number, None), []).append(exact)

    def _add(self, line, word, how):
        order = ("code", "definition", "imports")
        old = self.how.get((line, word))
        if old is None or order.index(how) < order.index(old):
            self.how[line, word] = how

    def _imports(self, node, package):
        base = ""
        if isinstance(node, ast.ImportFrom):
            up = package[:len(package) - node.level + 1] if node.level else ()
            base = ".".join([*up, *([node.module] if node.module else [])])
            if base:
                self.imported.add(base)
        for alias in node.names:
            self.imported.add(f"{base}.{alias.name}" if base else alias.name)
            for number in range(node.lineno, node.end_lineno + 1):
                for word in (*alias.name.split("."), *base.split(".")):
                    self._add(number, word, "imports")

    def use(self, line, word):
        """How `word` is used there: a role, `definition`, `text` for a word inside a
        longer string, or `prose` for a comment or docstring."""
        found = self.how.get((line, word))
        if found:
            return found
        strings = self.how.get((line, None), [])
        if word in strings:
            return "strings"
        if any(re.search(rf"(?<!\w){re.escape(word)}(?!\w)", text) for text in strings):
            return "text"
        return "prose"


def _digest(value):
    text = value if isinstance(value, str) else json.dumps(value, sort_keys=True)
    return hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()[:12]


def _body(node):
    """The code of a function without its name, docstring or decorators."""
    body = node.body[1:] if ast.get_docstring(node) is not None else node.body
    return ast.dump(node.args) + "".join(map(ast.dump, body))


class Inspection:
    def __init__(self, mind, name, area, tip, at=None, limits=None):
        self.mind, self.name = Path(mind), name
        self.area = "" if area in (".", "") else str(PurePosixPath(area))
        self.limits = {**LIMITS, **(limits or {})}
        self.manifest = (self.mind / "repos.yaml").read_text(encoding="utf-8")
        self.repo = pa.organ_beside(self.mind, name)
        self.tip = git(self.repo, "rev-parse", "--verify", "--end-of-options",
                       f"{tip}^{{commit}}").decode().strip()
        self.package = manifest_field(self.manifest, "package").get(name, "").strip("'\" ")
        self.gaps, self.modules, self.subjects = [], {}, {}
        self.skipped = []
        if git(self.repo, "rev-parse", "--is-shallow-repository").strip() == b"true":
            self.gaps.append("shallow history: the origin of a lead cannot be read")
        rows = git(self.repo, "ls-tree", "-r", "-z", self.tip).decode("utf-8", "replace")
        self.tracked = {}
        for row in filter(None, rows.split("\0")):
            head, path = row.split("\t", 1)
            mode, kind, sha = head.split()
            if kind == "blob" and mode != "120000":
                self.tracked[path] = (mode, sha)
        self.repos, self.searched, self.not_searched = self._where(at)

    def _where(self, at):
        """The checkouts to search, each at one commit, and the repos with none."""
        repos, searched, missing = {}, {}, []
        for name in manifest_repos(self.manifest):
            if name == self.name:
                repos[name], searched[name] = self.repo, self.tip
                continue
            path = pa.organ_beside(self.mind, name)
            commit = None
            if (path / ".git").exists() and (at is None or name in at):
                try:
                    ref = at[name] if at else "origin/HEAD"
                    try:
                        commit = git(path, "rev-parse", "--verify", f"{ref}^{{commit}}")
                    except subprocess.CalledProcessError:
                        commit = None if at else git(
                            path, "rev-parse", "--verify", "origin/main^{commit}")
                    git(path, "cat-file", "-e", commit.decode().strip()) if commit else None
                except (OSError, subprocess.SubprocessError):
                    commit = None
            if commit is None:
                missing.append(name)
            else:
                repos[name], searched[name] = path, commit.decode().strip()
        return repos, searched, sorted(missing)

    # --- what is in the area ---------------------------------------------------

    def _inside(self, path):
        return not self.area or path == self.area or path.startswith(self.area + "/")

    def add(self, sid, kind, path, name, body, span=(0, 0), cautions=(), **more):
        self.subjects[sid] = {
            "id": sid, "kind": kind, "path": path, "name": name, "lines": list(span),
            "body": _digest(body), "cautions": set(cautions), "refs": defaultdict(set), **more}

    def collect(self):
        paths = sorted(path for path in self.tracked if self._inside(path))
        if not paths:
            raise ValueError(f"no tracked file under {self.area or '.'} at {self.tip[:12]}")
        if len(paths) > self.limits["files"]:
            self.gaps.append(f"{len(paths)} files, over the limit of {self.limits['files']}: "
                             "inspect a smaller area")
            paths = paths[:self.limits["files"]]
        self.files = paths
        texts = _blobs(self.repo, self.tip, [p for p in paths if not p.endswith(".ipynb")])
        for path, text in texts.items():
            if path.endswith(".py"):
                self._python(path, text)
            elif path.endswith((".yaml", ".yml")) and "config" in PurePosixPath(path).parts:
                self._config(path, text)
            self._file(path, text)
            self._stale(path, text)
        if "pyproject.toml" in self.tracked and self.area in ("", "pyproject.toml", self.package):
            self._dependencies()
        self._copies()
        if len(self.subjects) > self.limits["subjects"]:
            self.gaps.append(f"{len(self.subjects)} subjects, over the limit of "
                             f"{self.limits['subjects']}: inspect a smaller area")
            self.subjects = dict(list(self.subjects.items())[:self.limits["subjects"]])

    def _public(self, path, qualname):
        """Whether a user can import it: this repo ships its package and no part is private."""
        parts = [*PurePosixPath(path).with_suffix("").parts, *qualname.split(".")]
        return bool(self.package) and parts[0] == self.package and not any(
            part.startswith("_") and not part.endswith("__") for part in parts)

    def _python(self, path, text):
        module = self.modules[self.name, path] = Module(path, text)
        if module.tree is None:
            self.skipped.append([path, "cannot be parsed"])
            return
        init = str(PurePosixPath(path).parent / "__init__.py")
        dynamic = _dynamic(module.tree) or (
            init in self.tracked and _dynamic(_parse(self._text(init)) or ast.Module([], [])))
        found = [(node.name, node, None) for node in module.tree.body
                 if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))]
        for node in module.tree.body:
            if isinstance(node, ast.ClassDef):
                found += [(name, method, node) for name, method in symbols(node_module(node))]
        for qualname, node, owner in found:
            name = qualname.split(".")[-1]
            if name.startswith("__") and name.endswith("__"):
                continue  # Python calls it
            if is_test(path) and name.lower().startswith("test"):
                continue  # pytest finds it
            cautions = set()
            if self._public(path, qualname):
                cautions.add("public-name")
                if isinstance(node, ast.ClassDef):
                    cautions.add("saved-by-name")
            if owner is not None and owner.bases:
                cautions.add("hook")
            decorators = {_last(d) for d in node.decorator_list}
            if decorators - _PLAIN:
                cautions.add("decorated")
            if dynamic:
                cautions.add("dynamic-module")
            start = min([node.lineno, *(d.lineno for d in node.decorator_list)])
            kind = "class" if isinstance(node, ast.ClassDef) else "function"
            self.add(f"{self.name}:{path}::{qualname}", kind, path, name, ast.dump(node),
                     (start, node.end_lineno), cautions, qualname=qualname,
                     deprecated="deprecat" in ast.dump(node).lower())

    def _file(self, path, text):
        pure = PurePosixPath(path)
        workflow = path.startswith(".github/workflows/")
        if pure.name in _BY_NAME or is_test(path) or (
                pure.parts[0].startswith(".") and not workflow):
            return
        if pure.suffix not in (*_CODE_FILES, ".md") or (
                pure.suffix in (".yml", ".yaml") and not workflow):
            return
        if pure.suffix == "" and not text.startswith("#!"):
            return
        cautions = set()
        if workflow:
            cautions.add("runs-itself")
        elif text.startswith("#!") or "__main__" in text or self.tracked[path][0] == "100755":
            cautions.add("run-by-hand")
        if self._public(path, "x"):
            cautions |= {"public-name", "saved-by-name"}
        self.add(f"{self.name}:{path}", "file", path, pure.name, text, cautions=cautions)

    def _config(self, path, text):
        stack = []
        for number, line in enumerate(text.splitlines(), 1):
            match = re.match(r"^( *)([A-Za-z_][\w.-]*):(?=\s|$)", line)
            if not match:
                continue
            depth = len(match[1])
            stack = [item for item in stack if item[0] < depth] + [(depth, match[2])]
            keys = ".".join(key for _, key in stack)
            sid = f"{self.name}:{path}::{keys}"
            if sid not in self.subjects:
                self.add(sid, "config-key", path, match[2], line.strip(), (number, number),
                         {"built-key", *({"public-name"} if self.package else ())})

    def _stale(self, path, text):
        """One lead per function or file whose own words call it stale."""
        if is_test(path) or not path.endswith((".py", ".sh", ".yml", ".yaml", ".toml")):
            return
        module = self.modules.get((self.name, path))
        spans = [s for s in self.subjects.values() if s["path"] == path and "qualname" in s]
        notes = defaultdict(list)
        for number, line in enumerate(text.splitlines(), 1):
            match = _STALE.search(line)
            if not match:
                continue
            word = re.match(r"\w+", line[match.start():])
            if module and module.tree and word and module.how.get((number, word[0])) == "code":
                continue  # the word is an identifier, not a note
            inside = [s for s in spans if s["lines"][0] <= number <= s["lines"][1]]
            owner = max(inside, key=lambda s: s["lines"][0])["qualname"] if inside else ""
            notes[owner].append((number, line.strip()[:160]))
        for owner, lines in notes.items():
            sid = f"{self.name}:{path}" + (f"::{owner}" if owner else "") + "#note"
            self.add(sid, "note", path, (owner or PurePosixPath(path).name).split(".")[-1],
                     [text for _, text in lines], (lines[0][0], lines[-1][0]), {"still-needed"},
                     signal="says-stale", notes=[[n, text] for n, text in lines])

    def _dependencies(self):
        import tomllib

        try:
            data = tomllib.loads(self._text("pyproject.toml"))
        except tomllib.TOMLDecodeError:
            self.skipped.append(["pyproject.toml", "cannot be parsed"])
            return
        project = data.get("project", {})
        groups = {"": project.get("dependencies", []), **project.get("optional-dependencies", {})}
        for group, needs in groups.items():
            for need in needs:
                name = re.match(r"[\w.-]+", need)
                if name and not need.lower().startswith(self.package or "\0"):
                    self.add(f"{self.name}:pyproject.toml::{group or 'dependencies'}.{name[0]}",
                             "dependency", "pyproject.toml", name[0].lower().replace("-", "_"),
                             need, cautions={"other-import-name"}, written=name[0])

    def _copies(self):
        """Functions in the area whose body also appears elsewhere in this repository."""
        bodies = defaultdict(list)
        others = [p for p in self.tracked if p.endswith(".py")]
        texts = _blobs(self.repo, self.tip, [p for p in others if (self.name, p) not in self.modules])
        for path in sorted(others):
            module = self.modules.get((self.name, path))
            tree = module.tree if module else _parse(texts.get(path, ""))
            for name, node in symbols(tree) if tree else ():
                if sum(1 for _ in ast.walk(node)) >= COPY_NODES:
                    bodies[_body(node)].append([path, name, node.lineno])
        for body, places in bodies.items():
            inside = [place for place in places if self._inside(place[0])]
            if len(places) > 1 and inside:
                key = _digest(body)
                self.add(f"{self.name}:copy:{key}", "copy", inside[0][0], inside[0][1], body,
                         (inside[0][2],) * 2, {"separate-on-purpose"}, signal="same-body",
                         places=places)

    def _text(self, path):
        return _blobs(self.repo, self.tip, [path]).get(path, "")

    # --- who mentions it ---------------------------------------------------------

    def search(self):
        """Fill each subject's references from every searched repository."""
        wanted = defaultdict(list)
        for subject in self.subjects.values():
            if "signal" in subject:
                continue
            wanted[subject["name"]].append(subject)
            if subject.get("written", subject["name"]) != subject["name"]:
                wanted[subject["written"]].append(subject)
            if subject["kind"] == "file" and subject["path"].endswith(".py"):
                wanted[PurePosixPath(subject["path"]).stem].append(subject)
        with ThreadPoolExecutor(4) as pool:
            def look(name):
                plain = {word for word in wanted if re.fullmatch(r"\w+", word)}
                try:
                    found = _hits(self.repos[name], self.searched[name], plain)
                    # Apart, as one match cannot be reported for two patterns.
                    found.update(_hits(self.repos[name], self.searched[name], set(wanted) - plain))
                except (OSError, subprocess.SubprocessError):
                    return name, None
                return name, found
            results = dict(pool.map(look, self.repos))
        spread = defaultdict(int)
        for name, found in results.items():
            if found is None:  # an incomplete clone, say
                self.not_searched = sorted({*self.not_searched, name})
                self.searched.pop(name)
                continue
            for word, files in found.items():
                for path in [p for p in files if p.startswith(_OWN)]:
                    del files[path]
                spread[word] += sum(not path.endswith(_PROSE) for path in files)
        if self.name not in self.searched:
            raise ValueError(f"{self.name} could not be searched at {self.tip[:12]}")
        for name in self.searched:
            found = results[name]
            words = [word for word in found if spread[word] <= WIDE]
            need = {p for word in words for p in found[word]
                    if p.endswith(".py") and (name, p) not in self.modules}
            for path, text in _blobs(self.repos[name], self.searched[name], sorted(need)).items():
                self.modules[name, path] = Module(path, text)
            for word in words:
                for path, lines in found[word].items():
                    for subject in wanted[word]:
                        self._refer(subject, name, path, lines, word)
        for word, count in spread.items():
            if count > WIDE:
                for subject in wanted[word]:
                    subject["wide"] = count

    def _refer(self, subject, name, path, lines, word):
        home = name == self.name
        module = self.modules.get((name, path))
        own = home and path == subject["path"]
        is_file = subject["kind"] in ("file", "dependency")
        if is_file and own:
            return
        for line in lines:
            if own and subject["lines"][0] <= line <= subject["lines"][1]:
                continue
            how = module.use(line, word) if module else (
                "prose" if path.endswith(_PROSE) else
                "config" if path.endswith(_CONFIG) and ".github/" not in path else "text")
            if how == "definition":
                subject["others"] = subject.get("others", 0) + 1
                continue
            role = how
            if is_file:
                role = self._file_role(subject, module, how, word)
            elif how == "text":
                role = "code" if not module else "strings" if subject["kind"] == "config-key" else "prose"
            elif how == "strings" and subject["kind"] == "config-key":
                role = "code"
            if role is None:
                continue
            if role == "imports" and path.endswith("__init__.py"):
                role = "exports"
            if role == "code":
                role = "tests" if home and is_test(path) else "code" if home else "downstream"
            subject["refs"][role].add((name, path, line))

    @staticmethod
    def _file_role(subject, module, how, word):
        """What a mention of a file or a dependency shows. A bare module name counts only
        where that module is imported or named exactly."""
        if word == subject["name"] and subject["kind"] == "file":
            return "code" if how == "text" or how == "strings" or subject["path"].endswith(
                ".md") else how
        if how == "strings":
            return "strings"
        if how != "imports":
            return None if how in ("code", "text", "prose") else how
        full = str(PurePosixPath(subject["path"]).with_suffix("")).replace("/", ".")
        if subject["kind"] == "dependency":
            return "code" if any(m.split(".")[0].lower() == word for m in module.imported) else None
        return "code" if module.imported & {full, word} or any(
            m.startswith(full + ".") for m in module.imported) else None

    # --- what is thin ------------------------------------------------------------

    @staticmethod
    def _helps_tests(subject):
        return bool(_HELPER.search(subject["path"]) and subject["refs"]["tests"])

    def signals(self):
        """Give each subject with no use in code a signal, and drop the rest."""
        for subject in self.subjects.values():
            if "signal" in subject or "wide" in subject:
                continue
            refs = subject["refs"]
            if any(refs[role] for role in LIVE) or self._helps_tests(subject):
                continue
            subject["signal"] = (
                "tests-only" if refs["tests"] else
                "named-only" if refs["strings"] or refs["config"] else
                "exported-only" if refs["exports"] or refs["imports"] else
                "prose-only" if refs["prose"] else "no-mention")
        while True:  # code used only by leads is a lead
            spans = defaultdict(list)
            for s in self.subjects.values():
                if s.get("signal") and s["kind"] in ("function", "class"):
                    spans[s["path"]].append(s["lines"])
            fresh = [
                s for s in self.subjects.values()
                if "signal" not in s and "wide" not in s and s["kind"] in ("function", "class")
                and not s["refs"]["downstream"] and not self._helps_tests(s)
                and all(repo == self.name and any(a <= line <= b for a, b in spans[path])
                        for repo, path, line in s["refs"]["code"])]
            if not fresh:
                break
            for subject in fresh:
                subject["signal"] = "used-by-leads"
                subject["used_by"] = sorted(
                    s["id"] for s in self.subjects.values()
                    if s.get("signal") and s is not subject and s["kind"] in ("function", "class")
                    and any(path == s["path"] and s["lines"][0] <= line <= s["lines"][1]
                            for _, path, line in subject["refs"]["code"]))
        leads = {sid: s for sid, s in self.subjects.items() if "signal" in s}
        classes = {(s["path"], s["qualname"]) for s in leads.values() if s["kind"] == "class"}
        for sid, s in list(leads.items()):
            owner = s.get("qualname", "").rpartition(".")[0]
            if owner and (s["path"], owner) in classes and s["kind"] == "function":
                del leads[sid]  # its class is the lead
        families = defaultdict(list)
        for sid, s in leads.items():
            if s["kind"] == "function" and s.get("others"):
                families[s["name"], s["signal"]].append(sid)
        for first, *rest in families.values():
            # One method's implementations stand or fall together.
            for sid in rest:
                other = leads.pop(sid)
                leads[first].setdefault("with", []).append(sid)
                leads[first]["body"] = _digest(leads[first]["body"] + other["body"])
                leads[first]["cautions"] |= other["cautions"]
                for role, found in other["refs"].items():
                    leads[first]["refs"][role] |= found
        self.shared = sum(1 for s in self.subjects.values()
                          if "signal" not in s and (s.get("wide") or s.get("others")))
        return leads

    def _origin(self, subject):
        """[first, latest] commits that changed how often its name appears, newest last."""
        if subject["kind"] == "file":
            args = ("--follow", "--", subject["path"])
        else:
            word = subject["notes"][0][1] if subject["kind"] == "note" else subject.get(
                "written", subject["name"])
            args = (f"-S{word}", "--", *(
                [subject["path"]] if subject["kind"] in ("note", "config-key", "dependency")
                else ["*.py"]))
        try:
            out = git(self.repo, "log", "--format=%H%x09%cs%x09%s", self.tip, *args[:-1], args[-1])
        except (OSError, subprocess.SubprocessError):
            return []
        rows = [line.split("\t", 2) for line in out.decode("utf-8", "replace").splitlines()]
        return [dict(zip(("commit", "day", "subject"), row)) for row in (rows[-1:] + rows[:1])]

    def report(self):
        self.collect()
        self.search()
        leads = self.signals()
        # In turn from each signal, so that a common one does not crowd out the others.
        turn, ranked = defaultdict(int), []
        for s in sorted(leads.values(), key=lambda s: s["id"]):
            turn[s["signal"]] += 1
            ranked.append((turn[s["signal"]], list(SIGNALS).index(s["signal"]), s["id"], s))
        ranked = [row[-1] for row in sorted(ranked, key=lambda row: row[:3])]
        kept = ranked[:self.limits["leads"]]
        with ThreadPoolExecutor(4) as pool:
            origins = list(pool.map(self._origin, kept))
        day = git(self.repo, "log", "-1", "--format=%cs", self.tip).decode().strip()
        return {
            "version": VERSION, "repo": self.name, "area": self.area or ".", "tip": self.tip,
            "day": day, "limits": self.limits, "gaps": self.gaps, "searched": self.searched,
            "not_searched": self.not_searched, "skipped": self.skipped,
            "files": len(self.files), "subjects": len(self.subjects),
            "shared_names": self.shared, "not_listed": [s["id"] for s in ranked[len(kept):]],
            "leads": [self._lead(s, o, day) for s, o in zip(kept, origins)],
        }

    def _lead(self, subject, origin, day):
        refs = {role: sorted(subject["refs"][role]) for role in ROLES if subject["refs"][role]}
        cautions = set(subject["cautions"])
        for role, caution in (("strings", "named-in-string"), ("config", "named-in-config")):
            if role in refs:
                cautions.add(caution)
        if "tests" in refs:
            cautions.add("tested")
        mind = sorted({p for repo, p, _ in refs.get("prose", ()) if repo == "PyAutoMind"})
        records = {"open": [p for p in mind if p.startswith(_OPEN)],
                   "done": [p for p in mind if p.startswith("complete/")]}
        if records["open"]:
            cautions.add("open-in-mind")
        if origin and _days(origin[0]["day"], day) < 30:
            cautions.add("recent")
        out = {
            "id": subject["id"], "kind": subject["kind"], "path": subject["path"],
            "name": subject.get("written", subject["name"]), "lines": subject["lines"], "signal": subject["signal"], "body": subject["body"],
            "refs": {role: {"count": len(found), "at": [f"{r}:{p}:{n}" for r, p, n in found[:5]]}
                     for role, found in refs.items()},
            # What a later run compares: where it is mentioned, not on which line.
            "seen_in": sorted({f"{role} {r}:{p}" for role, found in refs.items()
                               if role != "prose" for r, p, _ in found}),
            "same_name": subject.get("others", 0),
            "cautions": sorted(cautions), "history": origin,
            "mind": {kind: found[:8] for kind, found in records.items()},
            "deprecated": bool(subject.get("deprecated")),
        }
        for extra in ("notes", "places", "with", "used_by"):
            if extra in subject:
                out[extra] = subject[extra]
        return out


def _days(old, new):
    from datetime import date

    return (date.fromisoformat(new) - date.fromisoformat(old)).days


def node_module(node):
    """A class as `symbols` expects it, so that its methods come back qualified."""
    return ast.Module([node], [])


def _last(node):
    node = node.func if isinstance(node, ast.Call) else node
    return getattr(node, "attr", None) or getattr(node, "id", "?")


def _dynamic(tree):
    """Whether a module finds names at run time: a `__getattr__`, `globals()`, an import by
    name, or `getattr` with a name that is not written out."""
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "__getattr__" and node in tree.body:
            return True
        if isinstance(node, ast.Call):
            name = _last(node)
            if name in ("globals", "import_module", "__import__"):
                return True
            if name == "getattr" and len(node.args) > 1 and not isinstance(node.args[1], ast.Constant):
                return True
    return False


def inspect(mind, name, area, tip="origin/main", at=None, limits=None):
    """The evidence for one area. `at` pins the commits of an earlier report."""
    return Inspection(mind, name, area, tip, at, limits).report()


def same(old, new):
    """Whether two reports hold the same evidence, once their notes are set aside."""
    drop = ("known", "remodelling", "hygiene")
    return json.loads(json.dumps({k: v for k, v in old.items() if k not in drop})) == json.loads(
        json.dumps({k: v for k, v in new.items() if k not in drop}))


def hygiene(mind, name):
    """What Hygiene's own pre-scans say about this repository, as they say it. Hygiene
    owns these: they are condemned by `hygiene tidy` and voided by the Gut, not here."""
    root = pa.mind_bases(Path(mind))[0]
    repo = pa.organ_beside(Path(mind), name)
    here = BRAIN / "agents" / "conductors" / "hygiene"
    env = {**os.environ, "PYAUTO_ROOT": str(root), "PYAUTO_MIND": str(mind)}
    out = {"branches_and_stashes": None, "artifacts": None}
    try:
        done = subprocess.run(["bash", here / "hygiene.sh", "tidy", "--json"], env=env,
                              capture_output=True, text=True, timeout=120)
        rows = [r for r in json.loads(done.stdout)["candidates"] if r["repo"] == name]
        for row in rows:
            if row["type"] == "branch":
                said = subprocess.run(["bash", BRAIN / "bin" / "branch_contribution.sh", repo,
                                       row["locator"]], capture_output=True, text=True, timeout=60)
                row["contribution"] = said.stdout.strip()
        out["branches_and_stashes"] = rows
        done = subprocess.run(
            ["python3", here / "_hygiene_artifacts.py", "--root", root, "--json-row"],
            capture_output=True, text=True, timeout=120)
        row = json.loads(done.stdout)
        if name not in {*row.get("not_scanned", ()),
                        *(error["repo"] for error in row.get("parse_errors", ()))}:
            out["artifacts"] = [f["file"] for f in row["findings"] if f["repo"] == name]
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        pass  # null is "not read", never "none"
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("repo")
    parser.add_argument("area")
    parser.add_argument("--mind", type=Path, required=True)
    parser.add_argument("--tip", default="origin/main")
    args = parser.parse_args()
    print(json.dumps(inspect(args.mind, args.repo, args.area, args.tip), indent=2))
