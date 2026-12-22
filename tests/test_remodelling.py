"""Exercise real Git snapshots offline, including dirty and incomplete inputs."""

import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "agents" / "physiology"))
import _remodelling as pilot  # noqa: E402

sys.path.pop(0)


def git(repo, *args):
    return subprocess.check_output(["git", "-C", repo, *args])


def commit(repo):
    git(repo, "add", ".")
    git(
        repo,
        "-c",
        "user.name=Replay",
        "-c",
        "user.email=test@example.org",
        "commit",
        "-qm",
        "update",
    )
    git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")


@pytest.fixture
def repos(tmp_path):
    array, galaxy = tmp_path / "array", tmp_path / "galaxy"
    for repo, files in ((array, pilot.ARRAY), (galaxy, pilot.GALAXY)):
        repo.mkdir()
        git(repo, "init", "-q")
        for name in files:
            path = repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(
                "def simulate(transformer, image):\n    return transformer.visibilities_from(image)\n"
            )
    (array / pilot.TRANSFORM).write_text(
        "def forward(x): return transformer_util.visibilities_from(x)\n"
        "def inverse(x): return transformer_util.image_direct_from(x)\n"
    )
    source = (Path(__file__).parent / "fixtures/remodelling/pair.txt").read_text()
    (array / pilot.UTIL).write_text(source.replace("-uv_wavelengths", "uv_wavelengths"))
    commit(array)
    commit(galaxy)
    (array / pilot.UTIL).write_text(source)
    commit(array)
    return array, galaxy


def snapshot(repo):
    return (
        git(repo, "show-ref"),
        (repo / ".git/index").read_bytes(),
        {
            p.relative_to(repo): p.read_bytes()
            for p in repo.rglob("*")
            if p.is_file() and ".git" not in p.parts
        },
    )


def test_paired_correction_preserves_dirty_trees(repos):
    for repo in repos:
        (repo / "staged").write_text("pending")
        git(repo, "add", "staged")
        (repo / "staged").write_text("edited")
        (repo / "untracked").write_text("local")
    before = list(map(snapshot, repos))
    report = pilot.review(*repos)
    assert report == pilot.review(*repos)
    assert list(map(snapshot, repos)) == before
    (finding,) = report["findings"]
    assert len(finding["callers"]) == 2
    assert "initial" in finding["change"]
    assert "Independent" in finding["handoff"]
    assert git(repos[0], "rev-parse", "HEAD").decode().strip() in finding["cost"]


@pytest.mark.parametrize(
    "change", ["frame", "sign", "shared", "missing", "caller", "stale", "history"]
)
def test_no_speculative_handoff(repos, change):
    array, galaxy = repos
    path = array / pilot.UTIL
    source = path.read_text()
    if change == "frame":
        path.write_text(source.replace("MeasurementSet", "image grid", 1))
    elif change == "sign":
        path.write_text(source.replace("-uv_wavelengths", "uv_wavelengths", 1))
    elif change == "shared":
        expr = "xp.stack([uv_wavelengths[:, 0], -uv_wavelengths[:, 1]], axis=1)"
        path.write_text(
            f"def {pilot.HELPER}(uv_wavelengths, xp): return {expr}\n"
            + source.replace(expr, pilot.HELPER + "(uv_wavelengths, xp)")
        )
    elif change == "missing":
        path.write_text("broken(")
    elif change == "caller":
        (array / pilot.TRANSFORM).write_text("pass")
    elif change == "stale":
        git(galaxy, "update-ref", "-d", "refs/remotes/origin/main")
    elif change == "history":
        git(array, "checkout", "--orphan", "fresh")
    if change != "stale":
        commit(array)
    report = pilot.review(*repos)
    assert not report["findings"]
    if change == "shared":
        assert report["helper_users"] == list(pilot.KERNELS[:2])
    elif change in ("frame", "sign"):
        assert "Preserve" in report["decision"]
    else:
        assert report["gaps"]


def test_identical_calculation_without_a_paired_correction_is_held(repos):
    array, galaxy = repos
    git(array, "checkout", "--orphan", "initial")
    commit(array)
    (array / pilot.TRANSFORM).write_text(
        (array / pilot.TRANSFORM).read_text() + "# unrelated\n"
    )
    commit(array)
    report = pilot.review(array, galaxy)
    assert not report["findings"]
    assert any("No paired" in gap for gap in report["gaps"])
