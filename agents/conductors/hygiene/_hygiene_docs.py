#!/usr/bin/env python3
"""docs: API-doc entries that no longer resolve, one finding per broken entry.

Every entry a tracked top-level ``docs/api/*.rst`` names — a
``currentmodule`` + ``autosummary`` entry (the shape in use), or an
``automodule`` / ``autoclass`` / ``autofunction`` (and the other ``auto*``)
argument, parsed defensively — is resolved against the source by ``ast``. No
library is imported, so the scan needs no science stack and reads the same on a
laptop and in the cloud.

Resolution of ``a.b.Name``: the longest dotted prefix that is a module file in
a present repository; the next part must be bound in it — by a ``def`` or
``class``, any assignment form (unpacking, ``for`` / ``with`` / ``except``
targets, walrus, ``match`` captures, through every ``if`` / ``try`` /
``try*`` / ``match`` body), an import alias, a submodule, a ``global`` a
module function declares, a name an in-repo star import brings in (followed),
or a name in a CLOSED module ``__getattr__``. Closed means a ``def`` that
returns only under a guard testing the name against literals (``name ==
"plot"``, ``name in ("a", "b")``) or against the keys of a module-level literal
(``_LAZY_ATTRS[name]`` under ``except KeyError: raise AttributeError``), and
raises ``AttributeError`` otherwise. ``Class.member`` is checked in the class
body (walked the same way, plus every ``self.<name> = ...`` a method stores),
the class found through in-repo imports and star imports.

Anything the AST cannot settle is UNKNOWN, never broken — a broken entry
becomes a glance task to "fix" the docs, so a false one costs a wrong edit:

* an open namespace: ``__getattr__`` bound any way but one closed ``def``
  (``lazy.attach(...)``, an import, an assignment), a module-level
  ``setattr`` / ``vars()`` / ``locals()`` / ``globals()`` / ``exec`` call, a
  store on ``sys.modules[...]`` (a ``__class__`` swap), or a function that
  writes globals other than by ``global`` (``globals()[k] = v``);
* a closed ``__getattr__`` whose literal another module of the same package
  grows in place (``from .pkg import _LAZY; _LAZY["X"] = ...``). A literal
  grown from another top-level package, or through an indirection the import
  scan does not follow, is NOT seen: such a name reads broken;
* a member of a class with bases, decorators or keywords (it may be
  inherited), of a class patched at module level (``Cls.attr = ...``), or of
  one that defines ``__getattr__`` / ``__getattribute__`` or sets attributes
  dynamically (``setattr(self, ...)``, ``self.__dict__``);
* a star import from outside the scanned repositories, a package no present
  repository ships or that two of them ship, and under a ``currentmodule`` a
  dotted name whose first segment is neither a scanned package nor bound in
  that module (``numpy.ndarray``).

Unknowns are counted in the summary and never filed. A literal block (the
indented text after a paragraph ending ``::``, or a code directive's body)
and an rst comment are never parsed for entries.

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
import warnings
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
    getattr_literals: set = field(default_factory=set) # module literals it reads
    open_namespace: bool = False                       # names the AST cannot list
    classes: dict = field(default_factory=dict)        # {name: ast.ClassDef}
    origins: dict = field(default_factory=dict)        # {alias: (level, module, name)}
    patched: set = field(default_factory=set)          # classes given `Cls.attr = ...`


_NAMESPACE = object()   # a package directory without __init__.py

#: Calls that write a namespace the AST cannot list (`setattr(module, ...)`,
#: `vars()[...] = ...`, `globals().update(...)`, `exec(...)`).
_DYNAMIC_CALLS = ("globals", "exec", "vars", "locals", "setattr")
#: Methods that grow a literal in place.
_MUTATORS = ("update", "setdefault", "add", "append", "extend", "insert", "__setitem__",
             "__ior__")


class Index:
    """Module files of the present repositories, parsed on demand."""

    def __init__(self, packages: dict[str, Path]):
        self.packages = packages        # {top-level package: repository path}
        self._cache: dict[Path, ModuleInfo | None] = {}
        self._mutated: dict[tuple, bool] = {}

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
            tree = _parse(path)
            self._cache[path] = module_info(tree) if tree is not None else None
        return self._cache[path]

    def mutated_elsewhere(self, modname: str, path: Path, names: set) -> bool:
        """Whether any other module of the same top-level package grows one of
        ``names`` — the literals of module ``modname`` — in place, through
        ``from <modname> import NAME`` (``NAME[k] = v``, ``NAME.update(...)``,
        ``NAME += ...``) or an import of ``modname`` itself
        (``mod.NAME[k] = v``): a closed ``__getattr__`` reading that literal
        is then open. A growth from another top-level package is not seen."""
        if not names:
            return False
        key = (modname, frozenset(names))
        if key not in self._mutated:
            top = modname.split(".")[0]
            repo = self.packages[top]
            self._mutated[key] = any(
                _grows(other, _module_name(repo, other), modname, names)
                for other in sorted((repo / top).rglob("*.py")) if other != path)
        return self._mutated[key]


def _module_name(repo: Path, path: Path) -> str:
    parts = list(path.relative_to(repo).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def _parse(path: Path) -> ast.Module | None:
    """The module's AST, or None when unreadable. Warnings (a library's
    invalid string escapes) are silenced: this scan prints no CLI noise."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            return ast.parse(text)
    except (OSError, SyntaxError, ValueError):
        return None


def _grows(path: Path, own: str, modname: str, names: set) -> bool:
    """Whether module ``own`` (at ``path``) grows a literal of ``modname``."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    if not any(n in text for n in names):
        return False
    tree = _parse(path)
    if tree is None:
        return True       # cannot read it: it may grow the literal
    local, aliases = set(), set()
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom):
            source = _absolute(path, n.level, n.module, own)
            for a in n.names:
                if source == modname and a.name in names:
                    local.add(a.asname or a.name)
                elif f"{source}.{a.name}" == modname:
                    aliases.add(a.asname or a.name)
        elif isinstance(n, ast.Import):
            for a in n.names:
                if a.name == modname and a.asname:
                    aliases.add(a.asname)
    if not local and not aliases:
        return False
    return any(_grows_node(n, local, aliases, names) for n in ast.walk(tree))


def _named(node: ast.AST, local: set, aliases: set, names: set) -> bool:
    """``NAME`` imported from the module, or ``alias.NAME`` of it."""
    return (isinstance(node, ast.Name) and node.id in local) or (
        isinstance(node, ast.Attribute) and node.attr in names
        and isinstance(node.value, ast.Name) and node.value.id in aliases)


def _grows_node(n: ast.AST, local: set, aliases: set, names: set) -> bool:
    if isinstance(n, ast.Subscript) and isinstance(n.ctx, ast.Store) \
            and _named(n.value, local, aliases, names):
        return True
    if isinstance(n, ast.AugAssign) and _named(n.target, local, aliases, names):
        return True
    return isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) \
        and n.func.attr in _MUTATORS and _named(n.func.value, local, aliases, names)


class Scope:
    """What one module or class body binds, walked through every compound
    statement (``if``/``try``/``try*``/``with``/``for``/``while``/``match``)
    and every binding form (unpacking, ``for``/``with``/``except`` targets,
    walrus, ``match`` captures, imports)."""

    def __init__(self):
        self.defs: set = set()
        self.assigned: set = set()      # bound by anything but a def / class
        self.functions: list = []
        self.classes: dict = {}
        self.stars: list = []
        self.origins: dict = {}
        self.patched: set = set()       # `Cls.attr = ...` stores
        self.open = False

    def bind(self, name: str) -> None:
        self.defs.add(name)
        self.assigned.add(name)

    def target(self, node: ast.AST) -> None:
        if isinstance(node, ast.Name):
            self.bind(node.id)
        elif isinstance(node, (ast.Tuple, ast.List)):
            for e in node.elts:
                self.target(e)
        elif isinstance(node, ast.Starred):
            self.target(node.value)
        elif isinstance(node, (ast.Attribute, ast.Subscript)):
            if _touches_sys_modules(node) or (
                    isinstance(node, ast.Attribute) and node.attr in ("__class__", "__dict__")):
                self.open = True          # the module object itself is swapped
            elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
                self.patched.add(node.value.id)

    def walk(self, body) -> None:
        for stmt in body:
            self.statement(stmt)

    def statement(self, stmt: ast.AST) -> None:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            self.defs.add(stmt.name)
            self.functions.append(stmt)
            self.expressions(stmt.decorator_list)
            return
        if isinstance(stmt, ast.ClassDef):
            self.defs.add(stmt.name)
            self.classes[stmt.name] = stmt
            self.expressions(stmt.decorator_list + stmt.bases)
            return
        if isinstance(stmt, ast.Import):
            for alias in stmt.names:
                self.bind(alias.asname or alias.name.split(".")[0])
            return
        if isinstance(stmt, ast.ImportFrom):
            for alias in stmt.names:
                if alias.name == "*":
                    self.stars.append((stmt.level, stmt.module))
                else:
                    self.bind(alias.asname or alias.name)
                    self.origins[alias.asname or alias.name] = (
                        stmt.level, stmt.module, alias.name)
            return
        if isinstance(stmt, ast.Assign):
            for t in stmt.targets:
                self.target(t)
        elif isinstance(stmt, (ast.AnnAssign, ast.AugAssign)):
            self.target(stmt.target)
        elif isinstance(stmt, (ast.For, ast.AsyncFor)):
            self.target(stmt.target)
        elif isinstance(stmt, (ast.With, ast.AsyncWith)):
            for item in stmt.items:
                if item.optional_vars is not None:
                    self.target(item.optional_vars)
        elif isinstance(stmt, (ast.Try, getattr(ast, "TryStar", ast.Try))):
            for handler in stmt.handlers:
                if handler.name:
                    self.bind(handler.name)
                self.walk(handler.body)
        elif isinstance(stmt, ast.Match):
            for case in stmt.cases:
                for n in ast.walk(case.pattern):
                    for attr in ("name", "rest"):
                        if isinstance(getattr(n, attr, None), str):
                            self.bind(getattr(n, attr))
                self.walk(case.body)
        for attr in ("body", "orelse", "finalbody"):
            sub = getattr(stmt, attr, None)
            if isinstance(sub, list) and sub and isinstance(sub[0], ast.stmt):
                self.walk(sub)
        self.expressions([stmt], shallow=True)

    def expressions(self, nodes, shallow: bool = False) -> None:
        """Walrus targets and dynamic namespace writes in this scope's
        expressions; nested function, class and lambda bodies are skipped
        (``shallow`` also skips the statement's nested statement bodies,
        which ``walk`` visits itself)."""
        stack = list(nodes)
        while stack:
            node = stack.pop()
            for child in ast.iter_child_nodes(node):
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef,
                                      ast.Lambda)):
                    continue
                if shallow and isinstance(child, ast.stmt):
                    continue
                if isinstance(child, (ast.excepthandler, ast.match_case)):
                    continue
                if isinstance(child, ast.NamedExpr):
                    self.target(child.target)
                elif isinstance(child, ast.Call) and isinstance(child.func, ast.Name) \
                        and child.func.id in _DYNAMIC_CALLS:
                    self.open = True
                stack.append(child)


def _touches_sys_modules(node: ast.AST) -> bool:
    return any(isinstance(n, ast.Attribute) and n.attr == "modules"
               and isinstance(n.value, ast.Name) and n.value.id == "sys"
               for n in ast.walk(node))


def _function_writes_globals(fn: ast.AST) -> bool:
    """A function (or anything nested in it) that writes module globals the
    AST cannot list: ``globals()[k] = v``, ``globals().update(...)``,
    ``exec(...)``, or a store or ``setattr`` on ``sys.modules[...]``. A
    ``globals()`` read (``sorted(globals())``) and a ``setattr`` on an
    ordinary object are not."""
    for n in ast.walk(fn):
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name):
            if n.func.id == "exec":
                return True
            if n.func.id == "setattr" and n.args and _touches_sys_modules(n.args[0]):
                return True
        if isinstance(n, ast.Subscript) and isinstance(n.ctx, ast.Store) and _is_globals(n.value):
            return True
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) \
                and n.func.attr in _MUTATORS and _is_globals(n.func.value):
            return True
        if isinstance(n, (ast.Subscript, ast.Attribute)) and isinstance(
                getattr(n, "ctx", None), ast.Store) and _touches_sys_modules(n):
            return True
    return False


def _is_globals(node: ast.AST) -> bool:
    return isinstance(node, ast.Call) and isinstance(node.func, ast.Name) \
        and node.func.id in ("globals", "vars", "locals")


def _declared_global(fn: ast.AST) -> set:
    """The names a function's ``global`` statements declare: it binds them
    at module level when it runs."""
    return {name for n in ast.walk(fn) if isinstance(n, ast.Global) for name in n.names}


def module_info(tree: ast.Module) -> ModuleInfo:
    scope = Scope()
    scope.walk(tree.body)
    info = ModuleInfo(defs=scope.defs, stars=scope.stars, classes=scope.classes,
                      origins=scope.origins, patched=scope.patched,
                      open_namespace=scope.open)
    getattr_defs = [f for f in scope.functions if f.name == "__getattr__"]
    if "__getattr__" in scope.assigned or len(getattr_defs) > 1:
        # Bound by an import, an assignment (`lazy.attach(...)`) or more than
        # one def: what it admits cannot be read.
        info.open_namespace = True
    elif getattr_defs:
        used: set = set()
        names = closed_getattr(getattr_defs[0], tree, used)
        if names is None:
            info.open_namespace = True
        else:
            info.getattr_names, info.getattr_literals = names, used
    for fn in scope.functions:
        # `global X` in a function binds X at module level (a def of X); a
        # function that writes globals by any other way (`globals()[k] = v`,
        # `exec`) binds names the AST cannot list. `__getattr__`'s own caching
        # (`globals()[name] = value`) only stores a name it already admitted.
        info.defs |= _declared_global(fn)
        if fn.name != "__getattr__" and _function_writes_globals(fn):
            info.open_namespace = True
    return info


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


def _guard(test: ast.AST, param: str, tree: ast.Module, used: set) -> set | None:
    """The names a guard admits: ``param == "x"``, ``param in <literal>`` or
    ``param in <module-level literal>``, or an ``or`` of guards."""
    if isinstance(test, ast.BoolOp) and isinstance(test.op, ast.Or):
        out: set = set()
        for value in test.values:
            names = _guard(value, param, tree, used)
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
            used.add(right.id)
            return _module_literal(tree, right.id)
        return _literal_strings(right)
    return None


def _raises_attribute_error(node: ast.AST) -> bool:
    if not isinstance(node, ast.Raise) or node.exc is None:
        return False
    exc = node.exc.func if isinstance(node.exc, ast.Call) else node.exc
    return isinstance(exc, ast.Name) and exc.id == "AttributeError"


def _keyed_try(node: ast.Try, param: str, tree: ast.Module, used: set) -> set | None:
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
        used.add(n.value.id)
        keys = _module_literal(tree, n.value.id)
        if keys is None:
            return None
        names |= keys
    return names


def closed_getattr(fn: ast.FunctionDef, tree: ast.Module, used: set | None = None,
                   ) -> set | None:
    """The names a module ``__getattr__`` can return, when it is CLOSED: its
    top-level statements are guards (``if`` on literals, or a keyed ``try``
    on a literal dict) and it ends by raising ``AttributeError``. None when it
    is open — any other statement before the raise, a guard the AST cannot
    reduce to literals (``name in other_module.NAMES``), or no final raise.
    ``used`` collects the module-level literals it reads: another module that
    grows one in place (``reg._LAZY["X"] = ...``) makes it open
    (`Index.mutated_elsewhere`)."""
    used = set() if used is None else used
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
            admitted = _guard(stmt.test, param, tree, used)
            if admitted is None or (stmt.orelse and not (
                    len(stmt.orelse) == 1 and _raises_attribute_error(stmt.orelse[0]))):
                return None
            names |= admitted
            if stmt.orelse:
                return names
            continue
        if isinstance(stmt, ast.Try):
            admitted = _keyed_try(stmt, param, tree, used)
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
    if info.getattr_names is not None and \
            index.mutated_elsewhere(modname, f, info.getattr_literals):
        return UNKNOWN          # another module grows the literal it reads
    if info.getattr_names is not None and name in info.getattr_names:
        return True
    if info.open_namespace:
        return UNKNOWN
    return result


def _submodule(index: Index, modname: str, name: str):
    f = index.module_file(f"{modname}.{name}")
    return f not in (None, "external")


def find_class(index: Index, modname: str, name: str, seen: frozenset = frozenset()):
    """``(ClassDef, the defining module's info)`` for ``modname.name``,
    followed through in-repo ``from x import name`` aliases and star imports;
    None when it is not a class defined in a scanned repository (or the trail
    cannot be read)."""
    f = index.module_file(modname)
    if not isinstance(f, Path) or modname in seen or len(seen) > 16:
        return None
    info = index.info(f)
    if info is None:
        return None
    if name in info.classes:
        return info.classes[name], info
    seen = seen | {modname}
    if name in info.origins:
        level, module, original = info.origins[name]
        return find_class(index, _absolute(f, level, module, modname), original, seen)
    for level, module in info.stars:
        found = find_class(index, _absolute(f, level, module, modname), name, seen)
        if found is not None:
            return found
    return None


def class_members(cls: ast.ClassDef) -> tuple[set, bool]:
    """``(members, open)`` of a class: its body walked as a module body is
    (unpacking, ``if``/``try`` bodies, nested defs), plus every
    ``self.<name> = ...`` a method stores. Open when the body writes names
    dynamically or defines ``__getattr__`` / ``__getattribute__``."""
    scope = Scope()
    scope.walk(cls.body)
    members = set(scope.defs)
    for fn in scope.functions:
        if not fn.args.args:
            continue
        me = fn.args.args[0].arg
        for n in ast.walk(fn):
            if isinstance(n, ast.Attribute) and isinstance(n.ctx, ast.Store) \
                    and isinstance(n.value, ast.Name) and n.value.id == me:
                members.add(n.attr)
        if any(_sets_self_dynamically(n, me) for n in ast.walk(fn)):
            # `setattr(self, k, v)` / `self.__dict__.update(...)`: instance
            # attributes the AST cannot list.
            scope.open = True
    dynamic = scope.open or bool({"__getattr__", "__getattribute__"} & members)
    return members, dynamic


def _sets_self_dynamically(n: ast.AST, me: str) -> bool:
    if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "setattr":
        return bool(n.args) and isinstance(n.args[0], ast.Name) and n.args[0].id == me
    return isinstance(n, ast.Attribute) and n.attr == "__dict__" \
        and isinstance(n.value, ast.Name) and n.value.id == me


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
        found_cls = find_class(index, module, rest[0])
        if found_cls is None:
            return UNKNOWN, "member of a re-exported name"
        cls, owner = found_cls
        members, dynamic = class_members(cls)
        if rest[1] in members:
            return (OK, "") if len(rest) == 2 else (UNKNOWN, "nested member")
        if cls.bases or cls.keywords or cls.decorator_list:
            return UNKNOWN, "member may be inherited"
        if dynamic or cls.name in owner.patched or owner.open_namespace:
            return UNKNOWN, "members set dynamically"
        return BROKEN, f"{rest[0]} has no member {rest[1]}"
    return BROKEN, f"no module file for {full}"


# --- rst parsing ------------------------------------------------------------------

#: Directives whose indented body is literal text (code), never rst to read.
_LITERAL_DIRECTIVES = ("code-block", "code", "sourcecode", "literalinclude",
                       "parsed-literal", "doctest", "testcode", "testoutput", "testsetup",
                       "ipython", "jupyter-execute", "raw", "highlight")


def entries(text: str) -> list[tuple[int, list[str]]]:
    """``[(line number, candidate references)]`` for every entry in one rst.
    The first candidate is the reference a finding names. A literal block
    (the indented text after a paragraph ending ``::``, or a code
    directive's body) and an rst comment are skipped: a directive written
    there is an example, not a real one."""
    out: list[tuple[int, list[str]]] = []
    current: str | None = None
    block_indent: int | None = None     # inside an autosummary body
    skip_indent: int | None = None      # inside a literal block or comment
    for number, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        indent = len(line) - len(line.lstrip())
        if skip_indent is not None:
            if not stripped or indent > skip_indent:
                continue
            skip_indent = None
        m = _DIRECTIVE.match(line)
        if m:
            block_indent = None
            directive, arg = m.group(2).split(":")[-1], m.group(3)
            if directive in _MODULE_DIRECTIVES:
                current = None if arg in ("", "None") else arg
            elif directive == "autosummary":
                block_indent = indent
            elif directive == "automodule" and arg:
                out.append((number, [arg]))
            elif directive in _NAME_DIRECTIVES and arg:
                out.append((number, _candidates(arg, current)))
            elif directive in _LITERAL_DIRECTIVES:
                skip_indent = indent
            continue
        if stripped.startswith("..") and not stripped.startswith(".. _") \
                and "::" not in stripped:
            block_indent, skip_indent = None, indent      # an rst comment
            continue
        if block_indent is not None and stripped and indent <= block_indent:
            block_indent = None
        if stripped.endswith("::") and not stripped.startswith(".."):
            block_indent, skip_indent = None, indent      # a literal block follows
            continue
        if block_indent is None:
            continue
        if not stripped or stripped.startswith(":") or stripped.startswith(".. "):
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
    broken). With a ``currentmodule``, the candidates are ``current.name``
    and, for a dotted name, the bare ``name``. The bare reading is resolved
    when its first segment is a scanned package; dropped when that segment is
    bound in the current module (``Thing.run`` under ``demopkg`` means
    ``demopkg.Thing.run``); otherwise it stays UNKNOWN (``numpy.ndarray``
    under ``currentmodule:: pkg`` is a real external name, never broken)."""
    results = [resolve(index, candidates[0])]
    if len(candidates) == 2:
        bare = candidates[1]
        current = candidates[0][: -len(bare) - 1]
        first = bare.split(".")[0]
        if first in index.packages:
            results.append(resolve(index, bare))
        elif has_name(index, current, first) is not True:
            results.append((UNKNOWN, f"{first} is neither a scanned package nor bound "
                                     f"in {current}"))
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
