"""M6 review (PyAutoBrain#780): the docs scanner never calls a valid name broken.

A broken entry is filed as a `glance` task to "fix" the docs, so a name the AST
cannot settle must read UNKNOWN, never BROKEN. These are the review's
adversarial fixtures (a neutral `pkg`), resolved directly through the scanner's
index: each binding form the module walker must see, each dynamic namespace
write that makes a module open, class bodies, and a lazy literal another module
grows.
"""

from __future__ import annotations

import pytest

from _helpers import load_module

docs = load_module("_hygiene_docs", "agents/conductors/hygiene/_hygiene_docs.py")

FIXTURE = {
    "pkg/__init__.py": (
        "from .sub import *\n"
        "from . import lazy\n"
        "try:\n    from .fast import Accel\nexcept ImportError:\n    from .slow import Accel\n"
        "A, (B, *C) = 1, (2, 3, 4)\n"
        "(WALRUS := 3)\n"
        "for LOOPVAR in range(1):\n    pass\n"
        "with open(__file__) as WITHVAR:\n    pass\n"
        "match 1:\n    case [MATCHED]:\n        pass\n    case _:\n        pass\n"
        "try:\n    pass\nexcept* ValueError as EGROUP:\n    pass\n"
        "try:\n    pass\nexcept* TypeError:\n    STARBODY = 1\n"
        "def _init():\n    global GlobalName\n    GlobalName = 1\n"
        "_init()\n"),
    "pkg/fast.py": "import nonexistent_c_ext\nclass Accel: pass\n",
    "pkg/slow.py": "class Accel: pass\n",
    "pkg/setattr_mod.py": "import sys as _sys\nsetattr(_sys.modules[__name__], 'X', 1)\n",
    "pkg/vars_mod.py": "vars()['X'] = 1\n",
    "pkg/sysmod.py": "import sys\nsys.modules[__name__].X = 1\n",
    "pkg/funcglobals.py": "def _reg():\n    globals()['X'] = 1\n_reg()\n",
    "pkg/sub/__init__.py": "from .mod import Thing\nfrom .mod import *\n",
    "pkg/sub/mod.py": (
        "class Thing:\n    x: int\n    a, b = 1, 2\n"
        "    if True:\n        cond_member = 1\n"
        "    try:\n        tried = 1\n    except Exception:\n        pass\n"
        "    def __init__(self):\n        self.inst_attr = 1\n"
        "class Thing2:\n    pass\n"
        "Thing2.later = lambda self: 1\n"
        "class NoBase:\n    def __getattr__(self, n): return 1\n"
        "class Dyn:\n    def __init__(self, **kw):\n"
        "        for k, v in kw.items():\n            setattr(self, k, v)\n"
        "class Plain:\n    def run(self): pass\n"),
    "pkg/lz1.py": ("import lazy_loader as lazy\n"
                   "__getattr__, __dir__, __all__ = lazy.attach(__name__, submod_attrs={})\n"),
    "pkg/lz2.py": "from ._lazyhelp import __getattr__\n",
    "pkg/lz3.py": ("def _make():\n    def g(name): return 1\n    return g\n"
                   "__getattr__ = _make()\n"),
    "pkg/lz4.py": ("import sys\nclass _M(type(sys)):\n    def __getattr__(self, n): return 1\n"
                   "sys.modules[__name__].__class__ = _M\n"),
    "pkg/lazy/__init__.py": (
        "_LAZY = {'Lazy1': '.a'}\n"
        "def __getattr__(name):\n    try:\n        mod = _LAZY[name]\n"
        "    except KeyError:\n        raise AttributeError(name)\n    return mod\n"
        "from . import reg\n"),
    "pkg/lazy/reg.py": "from . import _LAZY\n_LAZY['Lazy2'] = '.b'\n",
    "pkg/closed.py": ("_LAZY = {'Fast': 1}\n"
                      "def __getattr__(name):\n    try:\n        return _LAZY[name]\n"
                      "    except KeyError:\n        raise AttributeError(name)\n"),
    "pkg/mymod.py": "import numpy\n",
}


@pytest.fixture(scope="module")
def index(tmp_path_factory):
    repo = tmp_path_factory.mktemp("repo")
    for rel, body in FIXTURE.items():
        p = repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body)
    return docs.Index({"pkg": repo})


def _status(index, *candidates):
    return docs.judge(index, list(candidates))[0]


@pytest.mark.parametrize("name", ["lz1", "lz2", "lz3", "lz4"])
def test_a_getattr_bound_by_anything_but_a_def_is_open(index, name):
    assert _status(index, f"pkg.{name}.Anything") == "unknown"


@pytest.mark.parametrize("name", ["A", "B", "C", "Accel", "WALRUS", "LOOPVAR", "WITHVAR",
                                  "MATCHED", "EGROUP", "STARBODY", "GlobalName"])
def test_every_binding_form_binds(index, name):
    assert _status(index, f"pkg.{name}") == "ok"


@pytest.mark.parametrize("module", ["setattr_mod", "vars_mod", "sysmod", "funcglobals"])
def test_a_dynamic_namespace_write_makes_the_module_open(index, module):
    assert _status(index, f"pkg.{module}.X") == "unknown"


@pytest.mark.parametrize("member", ["x", "a", "b", "cond_member", "tried", "inst_attr"])
def test_class_bodies_are_walked_like_modules(index, member):
    assert _status(index, f"pkg.Thing.{member}") == "ok"


@pytest.mark.parametrize("ref", ["pkg.sub.mod.Thing2.later", "pkg.sub.mod.NoBase.foo",
                                 "pkg.sub.mod.Dyn.anything"])
def test_dynamically_set_members_are_unknown(index, ref):
    assert _status(index, ref) == "unknown"


def test_a_lazy_literal_another_module_grows_is_open(index):
    assert _status(index, "pkg.lazy.Lazy2") == "unknown"


def test_controls_a_true_absence_is_still_broken(index):
    assert _status(index, "pkg.Missing") == "broken"
    assert _status(index, "pkg.sub.mod.Plain.missing") == "broken"
    assert _status(index, "pkg.closed.Slow") == "broken"
    assert _status(index, "pkg.closed.Fast") == "ok"


def test_under_currentmodule_an_external_bare_reading_is_unknown(index):
    # numpy is no scanned package and not bound in `pkg`: a real external name.
    assert _status(index, *docs._candidates("numpy.ndarray", "pkg")) == "unknown"
    # Bound in the current module: the relative reading is the meaning.
    assert _status(index, *docs._candidates("Thing.missing", "pkg.sub.mod")) == "broken"
    assert _status(index, *docs._candidates("numpy.ndarray", "pkg.mymod")) == "unknown"


def test_literal_blocks_and_comments_are_not_parsed():
    text = ("Example::\n\n    .. autoclass:: pkg.Gone\n\n"
            ".. code-block:: rst\n\n   .. currentmodule:: pkg\n   .. autosummary::\n\n      Gone2\n\n"
            ".. this is a comment\n   .. autoclass:: pkg.Gone3\n\n"
            ".. currentmodule:: pkg\n\n.. autosummary::\n\n   Real\n")
    assert docs.entries(text) == [(19, ["pkg.Real"])]


def test_parsing_a_library_with_invalid_escapes_prints_no_warning(tmp_path, recwarn):
    (tmp_path / "noisy.py").write_text('x = "\\d"\n')
    assert docs._parse(tmp_path / "noisy.py") is not None
    assert not [w for w in recwarn if issubclass(w.category, SyntaxWarning)]
