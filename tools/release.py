import os
import re
import subprocess
import sys
from collections.abc import Iterator
from enum import Enum, auto
from pathlib import Path
from typing import NamedTuple

from check_tag import CANONICAL_VERSION, declared_version

VERSION_FILES = re.compile(r"\w+(?=\t(pyproject\.toml|uv\.lock)$)", re.MULTILINE)
SALIX_VERSION = re.compile(r'^(name = "salix"\nversion = ")[^"\n]+(?=")', re.MULTILINE)
PUSH = ("push", "--atomic", "--no-follow-tags", "--recurse-submodules=no", "origin")


def main() -> None:
    match sys.argv[1:]:
        case [version]:
            os.chdir(git("rev-parse", "--show-toplevel").strip())
            head = git("rev-parse", "HEAD").strip()
            for refusal in refusals(version, f"v{version}", head):
                raise SystemExit(explained(refusal))
            publish(f"v{version}", release_commit(version, head))
        case _:
            raise SystemExit("usage: release.py VERSION")


class Reason(Enum):
    NOT_CANONICAL = auto()
    ALREADY_DECLARED = auto()
    NOT_ON_MAIN = auto()
    WORKING_TREE_CHANGED = auto()
    TAG_EXISTS = auto()
    MAIN_DIFFERS = auto()


class Refusal(NamedTuple):
    reason: Reason
    detail: str


def refusals(version: str, tag: str, head: str) -> Iterator[Refusal]:
    if CANONICAL_VERSION.fullmatch(version) is None:
        yield Refusal(Reason.NOT_CANONICAL, version)
    if shortest(version) == shortest(declared := declared_version(Path("pyproject.toml"))):
        yield Refusal(Reason.ALREADY_DECLARED, declared)
    if (branch := git("rev-parse", "--abbrev-ref", "HEAD").strip()) != "main":
        yield Refusal(Reason.NOT_ON_MAIN, branch)
    if changes := git("status", "--porcelain", "--untracked-files=normal"):
        yield Refusal(Reason.WORKING_TREE_CHANGED, changes)
    for same in (name for name in git("tag").split() if shortest(name) == shortest(tag)):
        yield Refusal(Reason.TAG_EXISTS, f"{same} already exists in this repository")
    origin = git("ls-remote", "origin", "refs/heads/main", "refs/tags/v*").split()
    for same in (name for name in origin if shortest(name) == shortest(f"refs/tags/{tag}")):
        yield Refusal(Reason.TAG_EXISTS, f"{same.removeprefix('refs/tags/')} already exists on origin: git pull --ff-only --tags gets it")
    if (main_there := origin[0] if "refs/heads/main" in origin else "no commit") != head:
        yield Refusal(Reason.MAIN_DIFFERS, f"{head}, but origin/main is at {main_there}")


def shortest(version: str) -> str:
    return re.sub(r"(\.0)+(?=a|b|rc|\.post|\.dev|$)", "", version)


def explained(refusal: Refusal) -> str:
    match refusal.reason:
        case Reason.NOT_CANONICAL:
            return f"{refusal.detail} is not a canonical PEP 440 version: write 0.1.0a3, not 0.1.0-a3"
        case Reason.ALREADY_DECLARED:
            return f"pyproject.toml already declares {refusal.detail}"
        case Reason.NOT_ON_MAIN:
            return f"on {refusal.detail}, not main"
        case Reason.WORKING_TREE_CHANGED:
            return f"the working tree has changes:\n{refusal.detail}"
        case Reason.TAG_EXISTS:
            return f"tag {refusal.detail}"
        case Reason.MAIN_DIFFERS:
            return f"main is at {refusal.detail}"


def release_commit(version: str, head: str) -> str:
    def with_version(blob: re.Match[str]) -> str:
        text, count = SALIX_VERSION.subn(rf"\g<1>{version}", git("cat-file", "blob", blob[0]))
        if count != 1:
            raise SystemExit(f"{blob[1]} names salix's version {count} times, not once: nothing was released")
        return git("hash-object", "-w", "--stdin", given=text).strip()

    git("cat-file", "-e", f"{head}:uv.lock")
    tree = git("mktree", given=VERSION_FILES.sub(with_version, git("ls-tree", head))).strip()
    return git("commit-tree", tree, "-p", head, "-m", f"release: version {version}").strip()


def publish(tag: str, commit: str) -> None:
    if not succeeds(*PUSH, f"{commit}:refs/heads/main", f"{commit}:refs/tags/{tag}"):
        raise SystemExit(f"the push failed, and this checkout is as it was. A second run tries again, and refuses if {tag} did arrive")
    if not (succeeds("merge", "--ff-only", "--quiet", commit) and succeeds("tag", "--no-sign", tag, commit)):
        raise SystemExit(f"{tag} is pushed, but this checkout did not follow: run git pull --ff-only --tags")


def succeeds(*arguments: str) -> bool:
    return subprocess.run(("git", *arguments), check=False).returncode == 0


def git(*arguments: str, given: str = "") -> str:
    completed = subprocess.run(("git", *arguments), input=given.encode(), stdout=subprocess.PIPE, check=False)
    if completed.returncode != 0:
        raise SystemExit(f"git {arguments[0]} failed: nothing was released, and this checkout is as it was")
    return completed.stdout.decode()


if __name__ == "__main__":
    main()
