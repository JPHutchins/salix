import re
import shutil
import subprocess
from pathlib import Path
from typing import NamedTuple

import pytest
from platforms import run_tool, starts_a_subprocess

tomllib = pytest.importorskip("tomllib", reason="release.py needs tomllib")

ROOT = Path(__file__).resolve().parent.parent
RELEASE = ROOT / "tools" / "release.py"

pytestmark = [
    pytest.mark.skipif(not RELEASE.exists(), reason="tools/ is not beside these tests"),
    pytest.mark.skipif(shutil.which("git") is None, reason="a release needs git"),
    starts_a_subprocess,
]

VERSION = "9999.0.0a1"
GIT_CONFIG = """
[user]
name = Releaser
email = releaser@example.com
[init]
defaultBranch = main
[push]
followTags = true
[tag]
gpgSign = true
"""


class Repositories(NamedTuple):
    origin: Path
    checkout: Path


def git(where: Path, *arguments: str) -> str:
    return subprocess.run(
        ["git", *arguments], cwd=where, capture_output=True, encoding="utf-8", check=True, timeout=60
    ).stdout


def declared(where: Path) -> str:
    return tomllib.loads((where / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]


def commit(where: Path, message: str) -> None:
    git(where, "commit", "--quiet", "--allow-empty", "--all", "--message", message)


def state(repositories: Repositories) -> tuple[str, ...]:
    return (
        git(repositories.origin, "for-each-ref"),
        git(repositories.checkout, "for-each-ref"),
        git(repositories.checkout, "rev-parse", "--abbrev-ref", "HEAD"),
        git(repositories.checkout, "status", "--porcelain"),
        git(repositories.checkout, "diff", "HEAD"),
    )


def hook(git_directory: Path, name: str, script: str) -> None:
    (git_directory / "hooks").mkdir(exist_ok=True)
    (git_directory / "hooks" / name).write_text(f"#!/bin/sh\n{script}\n", newline="\n")
    (git_directory / "hooks" / name).chmod(0o755)


@pytest.fixture
def repositories(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Repositories:
    for name in git(tmp_path, "rev-parse", "--local-env-vars").split():
        monkeypatch.delenv(name, raising=False)
    (tmp_path / "gitconfig").write_text(GIT_CONFIG)
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "gitconfig"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")

    git(tmp_path, "init", "--quiet", "--bare", "origin.git")
    git(tmp_path, "clone", "--quiet", "origin.git", "checkout")

    checkout = tmp_path / "checkout"
    for name in ("pyproject.toml", "uv.lock"):
        (checkout / name).write_text((ROOT / name).read_text(encoding="utf-8"), encoding="utf-8", newline="\n")
    (checkout / "nested").mkdir()
    (checkout / "nested" / "pyproject.toml").write_text('[project]\nversion = "0"\n', newline="\n")
    git(checkout, "add", ".")
    commit(checkout, "first")
    git(checkout, "push", "--quiet", "origin", "main")

    return Repositories(tmp_path / "origin.git", checkout)


def refuses(repositories: Repositories, version: str = VERSION) -> str:
    before = state(repositories)
    result = run_tool(RELEASE, version, cwd=repositories.checkout)

    assert result.returncode != 0
    assert "Traceback" not in result.stderr
    assert state(repositories) == before

    return result.stderr


def test_a_release_is_one_commit_of_the_version_and_one_tag(repositories: Repositories) -> None:
    git(repositories.checkout, "tag", "--no-sign", "--annotate", "--message", "local", "unrelated")
    old_head = git(repositories.checkout, "rev-parse", "HEAD")
    old_version = declared(repositories.checkout)

    result = run_tool(RELEASE, VERSION, cwd=repositories.checkout)

    assert result.returncode == 0, result.stderr

    new_head = git(repositories.origin, "rev-parse", "main")

    assert git(repositories.origin, "rev-parse", "main^") == old_head
    assert git(repositories.origin, "log", "-1", "--format=%B", "main").strip() == f"release: version {VERSION}"
    assert git(repositories.origin, "for-each-ref", "--format=%(objecttype) %(objectname) %(refname)") == "".join(
        f"commit {new_head.strip()} {reference}\n" for reference in ("refs/heads/main", f"refs/tags/v{VERSION}")
    )

    changes = git(repositories.origin, "diff", "--unified=0", "main^", "main")

    assert re.findall(r"^diff --git a/(\S+)", changes, re.MULTILINE) == ["pyproject.toml", "uv.lock"]
    assert re.findall(r"^[-+](?![-+]).*", changes, re.MULTILINE) == [
        f'-version = "{old_version}"',
        f'+version = "{VERSION}"',
    ] * 2


def test_a_release_brings_the_checkout_along(repositories: Repositories) -> None:
    result = run_tool(RELEASE, VERSION, cwd=repositories.checkout)

    assert result.returncode == 0, result.stderr
    assert declared(repositories.checkout) == VERSION
    assert git(repositories.checkout, "status", "--porcelain", "--branch") == "## main...origin/main\n"
    assert (
        git(repositories.checkout, "rev-parse", "HEAD")
        == git(repositories.checkout, "rev-parse", f"refs/tags/v{VERSION}")
        == git(repositories.origin, "rev-parse", "main")
    )


def test_a_version_pypi_would_rename_is_refused(repositories: Repositories) -> None:
    assert "not a canonical PEP 440 version" in refuses(repositories, VERSION.replace("a1", "-a1"))


def test_the_declared_version_is_refused(repositories: Repositories) -> None:
    assert "already declares" in refuses(repositories, declared(repositories.checkout))


@pytest.mark.parametrize("spelling", ["9999.0a1", "9999a1", "9999.0.0.0a1"])
def test_a_released_version_is_refused_in_any_spelling(spelling: str, repositories: Repositories) -> None:
    git(repositories.checkout, "tag", "--no-sign", f"v{VERSION}")
    assert f"tag v{VERSION} already exists in this repository" in refuses(repositories, spelling)

    git(repositories.checkout, "push", "--quiet", "origin", f"v{VERSION}")
    git(repositories.checkout, "tag", "--delete", f"v{VERSION}")
    assert f"tag v{VERSION} already exists on origin" in refuses(repositories, spelling)

    run_tool(RELEASE, "9999.0.0a2", cwd=repositories.checkout)
    assert "already declares 9999.0.0a2" in refuses(repositories, spelling.replace("a1", "a2"))


@pytest.mark.parametrize("neighbour", ["9999.0.2a1", "9999.0.10a1", "9999.1a1", "99990.0a1", "9999.0.0a10", "9999"])
def test_a_neighbouring_version_is_not_taken_for_the_same(neighbour: str, repositories: Repositories) -> None:
    git(repositories.checkout, "tag", "--no-sign", f"v{VERSION}")
    git(repositories.checkout, "tag", "--no-sign", "v9999.0.1a1")

    assert run_tool(RELEASE, neighbour, cwd=repositories.checkout).returncode == 0


def test_a_release_from_a_subdirectory_keeps_the_whole_tree(repositories: Repositories) -> None:
    result = run_tool(RELEASE, VERSION, cwd=repositories.checkout / "nested")

    assert result.returncode == 0, result.stderr
    assert git(repositories.origin, "diff", "--name-only", "main^", "main") == "pyproject.toml\nuv.lock\n"


def test_another_branch_is_refused(repositories: Repositories) -> None:
    git(repositories.checkout, "switch", "--quiet", "--create", "other")

    assert "on other, not main" in refuses(repositories)


def test_a_detached_head_is_refused(repositories: Repositories) -> None:
    git(repositories.checkout, "switch", "--quiet", "--detach")

    assert "on HEAD, not main" in refuses(repositories)


def test_an_untracked_file_is_refused_although_git_hides_it(repositories: Repositories) -> None:
    git(repositories.checkout, "config", "status.showUntrackedFiles", "no")
    (repositories.checkout / "untracked").touch()

    assert "?? untracked" in refuses(repositories)


def test_a_release_arrives_although_git_pushes_only_submodules(repositories: Repositories) -> None:
    git(repositories.checkout, "config", "push.recurseSubmodules", "only")

    result = run_tool(RELEASE, VERSION, cwd=repositories.checkout)

    assert result.returncode == 0, result.stderr
    assert (
        git(repositories.checkout, "rev-parse", "HEAD")
        == git(repositories.origin, "rev-parse", "main")
        == git(repositories.origin, "rev-parse", f"refs/tags/v{VERSION}")
    )
    assert git(repositories.origin, "log", "-1", "--format=%s", "main") == f"release: version {VERSION}\n"


@pytest.mark.parametrize("name", ["uv.lock", "untracked"])
def test_a_changed_working_tree_is_refused(name: str, repositories: Repositories) -> None:
    with (repositories.checkout / name).open("a") as changed:
        changed.write("# changed\n")

    refusal = refuses(repositories)

    assert "the working tree has changes" in refusal
    assert name in refusal


def test_a_staged_change_is_refused(repositories: Repositories) -> None:
    (repositories.checkout / "staged").touch()
    git(repositories.checkout, "add", "staged")

    assert "the working tree has changes" in refuses(repositories)


def test_a_tag_that_exists_here_is_refused(repositories: Repositories) -> None:
    git(repositories.checkout, "tag", "--no-sign", f"v{VERSION}")

    assert f"tag v{VERSION} already exists in this repository" in refuses(repositories)


def test_a_tag_that_exists_only_on_origin_is_refused(repositories: Repositories) -> None:
    git(repositories.origin, "tag", "--no-sign", f"v{VERSION}", "main")

    assert f"tag v{VERSION} already exists on origin" in refuses(repositories)


def test_a_main_with_a_commit_that_origin_lacks_is_refused(repositories: Repositories) -> None:
    commit(repositories.checkout, "unreviewed")

    assert "but origin/main is at" in refuses(repositories)


def test_a_main_behind_origin_is_refused(repositories: Repositories) -> None:
    commit(repositories.checkout, "merged elsewhere")
    git(repositories.checkout, "push", "--quiet", "origin", "main")
    git(repositories.checkout, "reset", "--quiet", "--hard", "HEAD^")
    git(repositories.checkout, "update-ref", "refs/remotes/origin/main", "HEAD")

    assert "but origin/main is at" in refuses(repositories)


def test_an_origin_with_tags_and_no_main_is_refused(repositories: Repositories) -> None:
    git(repositories.origin, "tag", "--no-sign", "v0.0.1", "main")
    git(repositories.origin, "branch", "--move", "main", "renamed")

    assert "but origin/main is at no commit" in refuses(repositories)


def test_an_unreachable_origin_changes_nothing(repositories: Repositories) -> None:
    git(repositories.checkout, "remote", "set-url", "origin", "../absent.git")

    assert "git ls-remote failed: nothing was released" in refuses(repositories)


def test_a_file_that_does_not_name_the_version_changes_nothing(repositories: Repositories) -> None:
    (repositories.checkout / "uv.lock").write_text("version = 1\n")
    commit(repositories.checkout, "a lock without salix")
    git(repositories.checkout, "push", "--quiet", "origin", "main")

    assert "uv.lock names salix's version 0 times" in refuses(repositories)


def test_a_missing_lock_changes_nothing(repositories: Repositories) -> None:
    (repositories.checkout / "uv.lock").unlink()
    commit(repositories.checkout, "no lock")
    git(repositories.checkout, "push", "--quiet", "origin", "main")

    assert "git cat-file failed: nothing was released" in refuses(repositories)


def test_a_refused_main_leaves_no_tag_on_origin(repositories: Repositories) -> None:
    hook(repositories.origin, "update", 'test "$1" != refs/heads/main')

    assert f"A second run tries again, and refuses if v{VERSION} did arrive" in refuses(repositories)

    (repositories.origin / "hooks" / "update").unlink()

    assert run_tool(RELEASE, VERSION, cwd=repositories.checkout).returncode == 0
    assert git(repositories.origin, "tag", "--list") == f"v{VERSION}\n"


@pytest.mark.parametrize("lock", ["index.lock", f"refs/tags/v{VERSION}.lock"])
def test_a_checkout_that_cannot_follow_its_release_is_told_how(lock: str, repositories: Repositories) -> None:
    hook(repositories.checkout / ".git", "pre-push", f"touch .git/{lock}")

    result = run_tool(RELEASE, VERSION, cwd=repositories.checkout)

    assert result.returncode != 0
    assert f"v{VERSION} is pushed, but this checkout did not follow: run git pull --ff-only --tags" in result.stderr

    (repositories.checkout / ".git" / lock).unlink()
    git(repositories.checkout, "pull", "--ff-only", "--tags")

    assert declared(repositories.checkout) == VERSION
    assert git(repositories.checkout, "tag", "--list") == f"v{VERSION}\n"


def test_no_version_is_refused(repositories: Repositories) -> None:
    assert "usage" in run_tool(RELEASE, cwd=repositories.checkout).stderr
