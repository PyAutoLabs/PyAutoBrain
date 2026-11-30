#!/usr/bin/env python3
"""docs: API-doc entries that no longer resolve, one finding per broken entry.

Every entry a tracked top-level ``docs/api/*.rst`` names — a
``currentmodule`` + ``autosummary`` entry (the shape in use), or an
``automodule`` / ``autoclass`` / ``autofunction`` (and the other ``auto*``)
argument, parsed defensively — is resolved against the source by ``ast``. No
library is imported, so the scan needs no science stack and reads the same on a
laptop and in the cloud.

Resolution of ``a.b.Name``: the longest dotted prefix that is a module file in
a present repository; the next part must be a ``def``, ``class``, assignment,
import alias or submodule of it, a name an in-repo star import brings in
(followed), or a name in a CLOSED module ``__getattr__`` — one that returns
only under a guard testing the name against literals (``name == "plot"``,
``name in ("a", "b")``) or against the keys of a module-level literal dict
(``_LAZY_ATTRS[name]`` under ``except KeyError: raise AttributeError``), and
raises ``AttributeError`` otherwise. ``Class.member`` is checked in the body
of the class, found through in-repo imports and star imports. Anything else the AST cannot settle is UNKNOWN, never broken: an open
``__getattr__``, a star import from outside the scanned repositories, a member
of a class with bases (it may be inherited), a package no present repository
ships. Unknowns are counted in the summary and never filed.

The package-to-repository map comes from each present repository's own
top-level packages (a directory holding ``__init__.py``), never a list here.

The repositories are the body map's library + organ categories
(`_hygiene_scan.code_scan_set`). Only TRACKED files count (`git ls-files`):
Sphinx output under ``docs/api/_autosummary/`` or ``generated/`` is ignored by
git and never read, so the laptop and the cloud count the same entries. A
declared repository missing on disk, or a clone never checked out, is named in
``not_scanned`` and makes the row ``partial``. Each finding is
``{repo, file: "docs/api/<f>.rst", reference: "<module>.<Name>", line}``; the
ledger key drops the line (``docs:<repo>:<file>:<reference>``) and keeps it as
evidence. Stdlib plus `git`; read-only.

Usage: _hygiene_docs.py --root ROOT [--json-row | --summary]
"""

from __future__ import annotations

import ast
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _hygiene_scan import code_scan_set, finding_row, main  # noqa: E402

DELEGATE = "/audit_docs"
#: The body-map categories whose repositories can ship API docs.
DOC_CATEGORIES = ("library", "organ")

OK, BROKEN, UNKNOWN = "ok", "broken", "unknown"

#: Any directive (``.. name:: arg``, a ``py:`` domain prefix allowed): the
#: ones below are read, every other one ends an autosummary body.
_DIRECTIVE = re.compile(r"^(\s*)\.\.\s+([\w:-]+?)::\s*(\S*)")
_MODULE_DIRECTIVES = ("currentmodule", "module")
_NAME_DIRECTIVES = ("autoclass", "autofunction", "automethod", "autodata",
                    "autoattribute", "autoexception", "autoproperty")


@dataclass(frozen=True)
class DocsFinding:
    repo: str
    file: str
    reference: str
    line: int


@dataclass(frozen=True)
class ScanError:
    repo: str
    error: str


# --- the module index -------------------------------------------------------------

@dataclass
class ModuleInfo:
    defs: set = field(default_factory=set)
    stars: list = field(default_factory=list)          # [(level, module)]
    getattr_names: set | None = None                   # closed __getattr__'s names
    open_namespace: bool = False                       # open __getattr__ / globals()
    classes: dict = field(default_factory=dict)        # {name: ast.ClassDef}
    origins: dict = field(default_factory=dict)        # {alias: (level, module, name)}


_NAMESPACE = object()   # a package directory without __init__.py


class Index:
    """Module files of the present repositories, parsed on demand."""

    def __init__(self, packages: dict[str, Path]):
        self.packages = packages        # {top-level package: repository path}
        self._cache: dict[Path, ModuleInfo | None] = {}

    def module_file(self, module: str):
        """The module's file, ``_NAMESPACE``, None (no such module in a known
        package) or "external" (a package no present repository ships)."""
        parts = module.split(".")
        repo = self.packages.get(parts[0])
        if repo is None:
            return "external"
        base = repo.joinpath(*parts)
        if base.with_suffix(".py").is_file():
            return base.with_suffix(".py")
        if (base / "__init__.py").is_file():
            return base / "__init__.py"
        if base.is_dir():
            return _NAMESPACE
        return None

    def info(self, path: Path) -> ModuleInfo | None:
        if path not in self._cache:
            try:
                tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
            except (OSError, SyntaxError, ValueError):
                self._cache[path] = None
            else:
                self._cache[path] = module_info(tree)
        return self._cache[path]


def module_info(tree: ast.Module) -> ModuleInfo:
    info = ModuleInfo()

    def walk(body):
        for node in body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                info.defs.add(node.name)
                if isinstance(node, ast.ClassDef):
                    info.classes[node.name] = node
                elif node.name == "__getattr__":
                    names = closed_getattr(node, tree)
                    if names is None:
                        info.open_namespace = True
                    else:
                        info.getattr_names = names
            elif isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                for target in targets:
                    for e in ast.walk(target):
                        if isinstance(e, ast.Name):
                            info.defs.add(e.id)
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    info.defs.add(alias.asname or alias.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom):
                for alias in node.names:
                    if alias.name == "*":
                        info.stars.append((node.level, node.module))
                    else:
                        info.defs.add(alias.asname or alias.name)
                        info.origins[alias.asname or alias.name] = (
                            node.level, node.module, alias.name)
            elif isinstance(node, (ast.If, ast.Try, ast.With, ast.For, ast.While)):
                walk(getattr(node, "body", []))
                walk(getattr(node, "orelse", []))
                for handler in getattr(node, "handlers", []):
                    walk(handler.body)
                walk(getattr(node, "finalbody", []))
            if _uses_globals(node):
                info.open_namespace = True

    walk(tree.body)
    return info


def _uses_globals(node: ast.AST) -> bool:
    """A module-level ``globals()`` / ``exec`` call (outside any function or
    class body) writes names the AST cannot list."""
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
        return False
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) \
            and node.func.id in ("globals", "exec"):
        return True
    return any(_uses_globals(child) for child in ast.iter_child_nodes(node))


# --- a closed module __getattr__ ----------------------------------------------------

def _literal_strings(node: ast.AST) -> set | None:
    """The str constants of a literal tuple/list/set, or a dict's keys."""
    if isinstance(node, ast.Dict):
        elts = node.keys
    elif isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        elts = node.elts
    else:
        return None
    if not all(isinstance(e, ast.Constant) and isinstance(e.value, str) for e in elts):
        return None
    return {e.value for e in elts}


def _module_literal(tree: ast.Module, name: str) -> set | None:
    """The names a module-level literal bound once to ``name`` holds; None
    when it is not such a literal, is bound twice, or is mutated anywhere at
    module level (``name.update(...)``, ``name[k] = v``)."""
    values = []
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == name for t in node.targets):
            values.append(node.value)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) \
                and node.target.id == name and node.value is not None:
            values.append(node.value)
        elif isinstance(node, ast.AugAssign) and isinstance(node.target, ast.Name) \
                and node.target.id == name:
            return None
        for n in ast.walk(node):
            if isinstance(n, ast.Subscript) and isinstance(n.ctx, ast.Store) \
                    and isinstance(n.value, ast.Name) and n.value.id == name:
                return None
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) \
                    and isinstance(n.func.value, ast.Name) and n.func.value.id == name \
                    and n.func.attr in ("update", "setdefault", "add", "append",
                                        "extend", "insert", "__setitem__"):
                return None
    if len(values) != 1:
        return None
    return _literal_strings(values[0])


def _guard(test: ast.AST, param: str, tree: ast.Module) -> set | None:
    """The names a guard admits: ``param == "x"``, ``param in <literal>`` or
    ``param in <module-level literal>``, or an ``or`` of guards."""
    if isinstance(test, ast.BoolOp) and isinstance(test.op, ast.Or):
        out: set = set()
        for value in test.values:
            names = _guard(value, param, tree)
            if names is None:
                return None
            out |= names
        return out
    if not (isinstance(test, ast.Compare) and len(test.ops) == 1):
        return None
    left, op, right = test.left, test.ops[0], test.comparators[0]
    if isinstance(op, ast.Eq):
        for a, b in ((left, right), (right, left)):
            if isinstance(a, ast.Name) and a.id == param \
                    and isinstance(b, ast.Constant) and isinstance(b.value, str):
                return {b.value}
        return None
    if isinstance(op, ast.In) and isinstance(left, ast.Name) and left.id == param:
        if isinstance(right, ast.Name):
            return _module_literal(tree, right.id)
        return _literal_strings(right)
    return None


def _raises_attribute_error(node: ast.AST) -> bool:
    if not isinstance(node, ast.Raise) or node.exc is None:
        return False
    exc = node.exc.func if isinstance(node.exc, ast.Call) else node.exc
    return isinstance(exc, ast.Name) and exc.id == "AttributeError"


def _keyed_try(node: ast.Try, param: str, tree: ast.Module) -> set | None:
    """``try: ... = LIT[param] except KeyError: raise AttributeError`` — the
    try body only reads the literal dict by the name; every handler raises."""
    lookups = [n for stmt in node.body for n in ast.walk(stmt)
               if isinstance(n, ast.Subscript) and isinstance(n.slice, ast.Name)
               and n.slice.id == param]
    uses = [n for stmt in node.body for n in ast.walk(stmt)
            if isinstance(n, ast.Name) and n.id == param]
    if not lookups or len(uses) != len(lookups) or node.orelse or node.finalbody:
        return None
    if not all(isinstance(n.value, ast.Name) for n in lookups):
        return None
    if not node.handlers or not all(
            h.body and _raises_attribute_error(h.body[-1])
            and isinstance(h.type, ast.Name) and h.type.id in ("KeyError", "LookupError")
            for h in node.handlers):
        return None
    names: set = set()
    for n in lookups:
        keys = _module_literal(tree, n.value.id)
        if keys is None:
            return None
        names |= keys
    return names


def closed_getattr(fn: ast.FunctionDef, tree: ast.Module) -> set | None:
    """The names a module ``__getattr__`` can return, when it is CLOSED: its
    top-level statements are guards (``if`` on literals, or a keyed ``try``
    on a literal dict) and it ends by raising ``AttributeError``. None when it
    is open — any other statement before the raise, a guard the AST cannot
    reduce to literals (``name in other_module.NAMES``), or no final raise."""
    if not fn.args.args:
        return None
    param = fn.args.args[0].arg
    names: set = set()
    for i, stmt in enumerate(fn.body):
        if i == 0 and isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant):
            continue   # docstring
        if _raises_attribute_error(stmt):
            return names
        if isinstance(stmt, ast.If):
            admitted = _guard(stmt.test, param, tree)
            if admitted is None or (stmt.orelse and not (
                    len(stmt.orelse) == 1 and _raises_attribute_error(stmt.orelse[0]))):
                return None
            names |= admitted
            if stmt.orelse:
                return names
            continue
        if isinstance(stmt, ast.Try):
            admitted = _keyed_try(stmt, param, tree)
            if admitted is None:
                return None
            return names | admitted   # past the try, only these names remain
        return None
    return None   # falls off the end: returns None for every name


# --- resolution -------------------------------------------------------------------

def _absolute(path: Path, level: int, module: str | None, modname: str) -> str:
    if level == 0:
        return module or ""
    package = modname.split(".") if path.name == "__init__.py" else modname.split(".")[:-1]
    if level > 1:
        package = package[:-(level - 1)]
    return ".".join(package + ([module] if module else []))


def has_name(index: Index, modname: str, name: str, seen: frozenset = frozenset()):
    """True, False, or UNKNOWN: does module ``modname`` bind ``name``?"""
    f = index.module_file(modname)
    if f == "external":
        return UNKNOWN
    if f is _NAMESPACE:
        return True if _submodule(index, modname, name) else UNKNOWN
    if f is None:
        return False
    info = index.info(f)
    if info is None:
        return UNKNOWN          # unparsable: the AST cannot tell
    if name in info.defs:
        return True
    if _submodule(index, modname, name) is True:
        return True
    result = False
    for level, module in info.stars:
        target = _absolute(f, level, module, modname)
        if not target or target in seen or len(seen) > 16:
            result = UNKNOWN if not target else result
            continue
        r = has_name(index, target, name, seen | {modname})
        if r is True:
            return True
        if r == UNKNOWN:
            result = UNKNOWN
    if info.getattr_names is not None and name in info.getattr_names:
        return True
    if info.open_namespace:
        return UNKNOWN
    return result


def _submodule(index: Index, modname: str, name: str):
    f = index.module_file(f"{modname}.{name}")
    return f not in (None, "external")


def find_class(index: Index, modname: str, name: str, seen: frozenset = frozenset()):
    """The ``ClassDef`` that ``modname.name`` is, followed through in-repo
    ``from x import name`` aliases and star imports; None when it is not a
    class defined in a scanned repository (or the trail cannot be read)."""
    f = index.module_file(modname)
    if not isinstance(f, Path) or modname in seen or len(seen) > 16:
        return None
    info = index.info(f)
    if info is None:
        return None
    if name in info.classes:
        return info.classes[name]
    seen = seen | {modname}
    if name in info.origins:
        level, module, original = info.origins[name]
        return find_class(index, _absolute(f, level, module, modname), original, seen)
    for level, module in info.stars:
        found = find_class(index, _absolute(f, level, module, modname), name, seen)
        if found is not None:
            return found
    return None


def _class_members(cls: ast.ClassDef) -> set:
    members = set()
    for node in cls.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            members.add(node.name)
        elif isinstance(node, ast.Assign):
            members |= {t.id for t in node.targets if isinstance(t, ast.Name)}
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            members.add(node.target.id)
    return members


def resolve(index: Index, full: str) -> tuple[str, str]:
    """``(ok | broken | unknown, why)`` for one dotted reference."""
    parts = [p for p in full.split(".") if p]
    if not parts or parts[0] not in index.packages:
        return UNKNOWN, "package not in a scanned repository"
    for i in range(len(parts), 0, -1):
        module = ".".join(parts[:i])
        f = index.module_file(module)
        if f in (None, "external"):
            continue
        rest = parts[i:]
        if not rest:
            return OK, ""
        if f is _NAMESPACE:
            return UNKNOWN, f"{module} is a namespace package"
        found = has_name(index, module, rest[0])
        if found == UNKNOWN:
            return UNKNOWN, "star import or open __getattr__"
        if found is not True:
            return BROKEN, f"module {module} defines no {rest[0]}"
        if len(rest) == 1:
            return OK, ""
        cls = find_class(index, module, rest[0])
        if cls is None:
            return UNKNOWN, "member of a re-exported name"
        if rest[1] in _class_members(cls):
            return (OK, "") if len(rest) == 2 else (UNKNOWN, "nested member")
        if cls.bases or cls.keywords or cls.decorator_list:
            return UNKNOWN, "member may be inherited"
        return BROKEN, f"{rest[0]} has no member {rest[1]}"
    return BROKEN, f"no module file for {full}"


# --- rst parsing ------------------------------------------------------------------

def entries(text: str) -> list[tuple[int, list[str]]]:
    """``[(line number, candidate references)]`` for every entry in one rst.
    The first candidate is the reference a finding names."""
    out: list[tuple[int, list[str]]] = []
    current: str | None = None
    block_indent: int | None = None     # inside an autosummary body
    for number, line in enumerate(text.splitlines(), start=1):
        m = _DIRECTIVE.match(line)
        if m:
            block_indent = None
            indent, directive, arg = len(m.group(1)), m.group(2).split(":")[-1], m.group(3)
            if directive in _MODULE_DIRECTIVES:
                current = None if arg in ("", "None") else arg
            elif directive == "autosummary":
                block_indent = indent
            elif directive == "automodule" and arg:
                out.append((number, [arg]))
            elif directive in _NAME_DIRECTIVES and arg:
                out.append((number, _candidates(arg, current)))
            continue
        if block_indent is None:
            continue
        stripped = line.strip()
        if not stripped or stripped.startswith(":") or stripped.startswith(".. "):
            continue
        if len(line) - len(line.lstrip()) <= block_indent:
            block_indent = None
            continue
        name = stripped.split()[0].lstrip("~")
        out.append((number, _candidates(name, current)))
    return out


def _candidates(name: str, current: str | None) -> list[str]:
    cands = [f"{current}.{name}"] if current else []
    if "." in name or not current:
        cands.append(name)
    return cands


def judge(index: Index, candidates: list[str]) -> tuple[str, str]:
    """The best verdict over an entry's candidates (ok, then unknown, then
    broken). An absolute candidate whose package no scanned repository ships
    is dropped when a candidate under ``currentmodule`` names a known one:
    ``Thing.run`` under ``demopkg`` is ``demopkg.Thing.run``, not a package
    ``Thing``."""
    known = [c for c in candidates if c.split(".")[0] in index.packages]
    results = [resolve(index, c) for c in (known or candidates)]
    for status in (OK, UNKNOWN):
        for r in results:
            if r[0] == status:
                return r
    return results[0]


# --- the row ----------------------------------------------------------------------

def _git_lines(repo: Path, *args: str) -> list[str]:
    proc = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, check=False)
    if proc.returncode != 0:
        raise OSError(proc.stderr.decode(errors="replace").strip()[:200]
                      or f"git {args[0]} exited {proc.returncode}")
    return [p for p in proc.stdout.decode(errors="surrogateescape").split("\0") if p]


def api_rst_files(repo: Path) -> list[str]:
    """Tracked top-level ``docs/api/*.rst`` (never ``docs/api/_autosummary/``)."""
    return sorted(p for p in _git_lines(repo, "ls-files", "-z", "--", "docs/api")
                  if p.endswith(".rst") and p.count("/") == 2)


def top_level_packages(repo: Path) -> list[str]:
    try:
        return sorted(p.name for p in repo.iterdir()
                      if p.is_dir() and p.name.isidentifier() and (p / "__init__.py").is_file())
    except OSError:
        return []


def row_for(root: Path) -> dict:
    try:
        present, missing = code_scan_set(root, DOC_CATEGORIES)
    except ValueError as error:
        present, missing = [], []
        errors = [ScanError("", str(error))]
    else:
        errors = []
    packages: dict[str, Path] = {}
    shared: set = set()
    for _, path in present:
        for package in top_level_packages(path):
            if package in packages:
                shared.add(package)   # two repos ship it: which one is meant is unknown
            packages.setdefault(package, path)
    for package in shared:
        del packages[package]
    index = Index(packages)
    findings: list[DocsFinding] = []
    tally = {OK: 0, BROKEN: 0, UNKNOWN: 0}
    rst_n, doc_repos, detail = 0, 0, []
    for name, path in present:
        try:
            files = api_rst_files(path)
        except OSError as error:
            errors.append(ScanError(name, str(error)))
            continue
        if files:
            doc_repos += 1
        rst_n += len(files)
        broken_here = 0
        for rel in files:
            try:
                text = (path / rel).read_text(encoding="utf-8", errors="replace")
            except OSError as error:
                errors.append(ScanError(name, f"{rel}: {error}"))
                continue
            for number, candidates in entries(text):
                status, _ = judge(index, candidates)
                tally[status] += 1
                if status == BROKEN:
                    broken_here += 1
                    findings.append(DocsFinding(name, rel, candidates[0], number))
        if broken_here:
            detail.append(f"{name}:{broken_here}")
    total = sum(tally.values())
    summary = (f"{tally[BROKEN]} broken API-doc entries"
               + (f" ({' '.join(detail)})" if detail else "")
               + f"; {tally[UNKNOWN]} unknown (the AST cannot settle them; never filed), "
               f"{tally[OK]} resolved, of {total} entries in {rst_n} tracked docs/api/*.rst "
               f"across {doc_repos} repos with API docs; "
               f"{len(present)}/{len(present) + len(missing)} library+organ repos scanned")
    row = finding_row("docs", findings, summary, errors=errors or None,
                      not_scanned=missing or None)
    row["delegate"] = DELEGATE
    row["entries"] = total
    row["resolved"] = tally[OK]
    row["unknown"] = tally[UNKNOWN]
    return row


def render_human(row: dict) -> None:
    print(row["summary"])
    for f in row["findings"]:
        print(f"  {f['repo']}/{f['file']}:{f['line']}  {f['reference']}")
    for error in row.get("parse_errors", []):
        print(f"  unread  {error['repo']}: {error['error']}")


if __name__ == "__main__":
    raise SystemExit(main(row_for, render_human))
