"""A skill gated on a maturity record is published only once a human ruled it good."""
import builtins
import sys

import pytest

from _helpers import BRAIN_HOME, load_module

discovery = load_module('gated_discovery', BRAIN_HOME / 'bin/project_discovery.py', register=False)

REQUIRES = 'cam_ir F100W exposures bar1_stars'
RECORD = 'sample_library:pkg/maturity.yaml'
FLAT = {'.claude/skills/reduce.md', '.claude/commands/reduce.md',
        '.codex/skills/sample-assistant-reduce/SKILL.md'}
DIRECTORY = {'.claude/skills/fit_stars', '.claude/commands/fit_stars.md',
             '.codex/skills/sample-assistant-fit-stars/SKILL.md'}
OPEN = {'.claude/skills/plain.md', '.claude/commands/plain.md',
        '.codex/skills/sample-assistant-plain/SKILL.md'}


class Workspace:
    def __init__(self, root):
        self.root = root
        self.repo = root / 'sample_assistant'
        self.library = root / 'sample_library'
        self.record = self.library / 'pkg/maturity.yaml'
        (root / 'PyAutoMind').mkdir()
        (root / 'PyAutoMind/repos.yaml').write_text(
            'repos:\n  sample_assistant:\n    category: assistant\n'
            '  sample_library:\n    category: library\n')
        (self.repo / 'skills/fit_stars').mkdir(parents=True)
        (self.repo / 'skills/plain.md').write_text('---\nname: plain\ndescription: Plain.\n---\n')
        self.record.parent.mkdir(parents=True)
        self.gate()
        self.rule()

    def gate(self, requires=REQUIRES, record=RECORD):
        keys = f'requires_maturity: {requires}\n'
        if record is not None:
            keys += f'maturity_record: {record}\n'
        for name, body in (('reduce', 'reduce.md'), ('fit_stars', 'fit_stars/SKILL.md')):
            (self.repo / 'skills' / body).write_text(
                f'---\nname: {name}\ndescription: Example.\n{keys}---\n')
        (self.repo / 'skills/fit_stars/fit_stars.md').write_text('Body.\n')

    def rule(self, status='passed', ruled='true', copies=1):
        row = ('  - instrument: cam_ir\n    filter: F100W\n    product: exposures\n'
               f'    bar1_stars: {{status: {status}, ruled: {ruled}}}\n'
               '    bar2_lensing: {status: in_research, ruled: true}\n')
        self.record.write_text('rows:\n' + row * copies)

    def write(self):
        return discovery.run(self.root, ['sample_assistant'], True)

    def check(self):
        return discovery.run(self.root, ['sample_assistant'], False)

    def published(self):
        return set(discovery.actual(self.repo))

    def remove_library(self):
        self.record.unlink()
        self.record.parent.rmdir()
        self.library.rmdir()


@pytest.fixture
def ws(tmp_path):
    return Workspace(tmp_path)


def assert_hidden(ws, capsys, reason):
    """Hidden by `write` and by `check`, from a published start, with the reason."""
    capsys.readouterr()
    assert ws.check() == 1
    assert 'stale' in capsys.readouterr().out
    assert ws.write() == 0
    assert ws.published() == OPEN
    capsys.readouterr()
    assert ws.check() == 0
    out = capsys.readouterr().out
    hidden = [line for line in out.splitlines() if line.startswith('HIDDEN: ')]
    assert [line.split(': ')[1:3] for line in hidden] == [
        ['sample_assistant', 'fit_stars'], ['sample_assistant', 'reduce']]
    assert all(reason in line for line in hidden)
    assert 'OK: sample_assistant' in out


def test_passed_and_ruled_publishes_on_every_surface(ws, capsys):
    assert ws.write() == 0
    assert ws.published() == FLAT | DIRECTORY | OPEN
    assert ws.check() == 0
    assert 'HIDDEN' not in capsys.readouterr().out


@pytest.mark.parametrize('ruling,reason', [
    pytest.param({'ruled': 'false'}, 'not ruled', id='unruled'),
    pytest.param({'ruled': '"true"'}, 'not ruled', id='ruled-is-a-string'),
    pytest.param({'status': 'in_research'}, 'is in_research', id='in-research'),
    pytest.param({'status': 'failed'}, 'is failed', id='failed'),
    pytest.param({'copies': 0}, 'no rows', id='no-rows'),
    pytest.param({'copies': 2}, '2 record rows', id='duplicate-row'),
])
def test_unapproved_verdict_hides(ws, capsys, ruling, reason):
    ws.write()
    ws.rule(**ruling)
    assert_hidden(ws, capsys, reason)


def test_flipping_the_record_publishes_then_hides_again(ws):
    ws.rule(status='in_research')
    ws.write()
    assert ws.published() == OPEN
    ws.rule()
    assert ws.check() == 1
    assert ws.write() == 0
    assert ws.published() == FLAT | DIRECTORY | OPEN
    ws.rule(status='failed')
    assert ws.write() == 0
    assert ws.published() == OPEN
    assert not (ws.repo / '.codex/skills/sample-assistant-reduce').exists()


@pytest.mark.parametrize('gate,reason', [
    pytest.param({'requires': 'cam_ir F999W exposures bar1_stars'}, '0 record rows', id='no-matching-row'),
    pytest.param({'requires': 'cam_ir F100W exposures bar2_lensing'}, 'is in_research', id='other-bar'),
    pytest.param({'record': None}, 'maturity_record is missing', id='record-key-absent'),
    pytest.param({'record': 'pkg/maturity.yaml'}, 'must be', id='record-without-repo'),
    pytest.param({'record': 'other_library:pkg/maturity.yaml'}, 'unregistered', id='unregistered-repo'),
    pytest.param({'record': 'sample_library:pkg/none.yaml'}, 'not found', id='file-missing'),
    pytest.param({'record': 'sample_library:../outside.yaml'}, 'must be', id='parent-escape'),
    pytest.param({'record': 'sample_library:/outside.yaml'}, 'must be', id='absolute'),
    pytest.param({'record': 'sample_library:link.yaml'}, 'outside', id='symlink-escape'),
])
def test_unusable_requirement_hides(ws, capsys, gate, reason):
    outside = ws.root / 'outside.yaml'
    outside.write_text(ws.record.read_text())  # would approve, if it were read
    (ws.library / 'link.yaml').symlink_to(outside)
    ws.write()
    ws.gate(**gate)
    assert_hidden(ws, capsys, reason)


@pytest.mark.parametrize('content', [b'rows: [', b'\xff\xfe\x00', b'- a list\n', b''])
def test_unreadable_record_hides(ws, capsys, content):
    ws.write()
    ws.record.write_bytes(content)
    assert_hidden(ws, capsys, 'maturity record')


def test_absent_record_repo_hides_on_write(ws, capsys):
    ws.write()
    ws.remove_library()
    assert ws.write() == 0
    assert ws.published() == OPEN
    assert 'HIDDEN: sample_assistant: reduce: sample_library is not checked out' in capsys.readouterr().out


@pytest.mark.parametrize('published', [True, False])
def test_absent_record_repo_is_unverified_on_check(ws, capsys, published):
    if not published:
        ws.rule(ruled='false')
    ws.write()
    before = ws.published()
    ws.remove_library()
    capsys.readouterr()
    assert ws.check() == 0
    out = capsys.readouterr().out
    assert 'UNVERIFIED: sample_assistant: reduce: sample_library is not checked out' in out
    assert 'HIDDEN' not in out
    assert ws.published() == before


def test_unverified_skill_must_still_be_published_whole(ws, capsys):
    ws.write()
    ws.remove_library()
    (ws.repo / '.claude/commands/reduce.md').unlink()
    assert ws.check() == 1
    assert "missing ['.claude/commands/reduce.md']" in capsys.readouterr().out


def test_without_pyyaml_check_is_unverified_and_ungated_repos_work(ws, capsys, monkeypatch):
    ws.write()
    real = builtins.__import__

    def no_yaml(name, *args, **kwargs):
        if name == 'yaml':
            raise ImportError(name)
        return real(name, *args, **kwargs)
    monkeypatch.delitem(sys.modules, 'yaml', raising=False)
    monkeypatch.setattr(builtins, '__import__', no_yaml)
    capsys.readouterr()
    assert ws.check() == 0
    assert 'PyYAML is not installed' in capsys.readouterr().out
    for name, body in (('reduce', 'reduce.md'), ('fit_stars', 'fit_stars/SKILL.md')):
        (ws.repo / 'skills' / body).write_text(f'---\nname: {name}\ndescription: Example.\n---\n')
    assert ws.write() == 0
    out = capsys.readouterr().out
    assert 'HIDDEN' not in out and 'UNVERIFIED' not in out


@pytest.mark.parametrize('requires', [
    '', 'cam_ir F100W bar1_stars', REQUIRES + ' extra', 'cam_ir F100W exposures bar3_other'])
def test_malformed_requirement_is_an_authoring_error(ws, requires):
    ws.write()
    before = ws.published()
    ws.gate(requires=requires)
    for run in (ws.write, ws.check):
        with pytest.raises(ValueError, match='requires_maturity'):
            run()
    assert ws.published() == before


def test_ungated_repo_ignores_the_record(ws, capsys):
    """`maturity_record` alone gates nothing, and no record is needed."""
    for body in ('reduce.md', 'fit_stars/SKILL.md'):
        path = ws.repo / 'skills' / body
        path.write_text(path.read_text().replace(f'requires_maturity: {REQUIRES}\n', ''))
    ws.remove_library()
    assert ws.write() == 0
    assert ws.published() == FLAT | DIRECTORY | OPEN
    assert ws.check() == 0
    out = capsys.readouterr().out
    assert 'HIDDEN' not in out and 'UNVERIFIED' not in out
