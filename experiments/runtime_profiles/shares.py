"""Split a raw py-spy profile over the categories of a rules file, by the innermost frame that a rule matches."""

import json
import re
import sys
from collections import Counter
from collections.abc import Iterator, Mapping
from pathlib import Path


def samples(raw: str) -> Iterator[tuple[tuple[str, ...], int]]:
    return (
        (tuple(stack.split(";")), int(count))
        for stack, _, count in (
            line.rpartition(" ") for line in raw.splitlines() if line
        )
    )


def category(stack: tuple[str, ...], rules: Mapping[str, str]) -> str:
    return next(
        (
            name
            for frame in reversed(stack)
            for name, pattern in rules.items()
            if re.search(pattern, frame)
        ),
        "everything else",
    )


def shares(raw: str, rules: Mapping[str, str]) -> Counter[str]:
    return sum(
        (Counter({category(stack, rules): count}) for stack, count in samples(raw)),
        Counter(),
    )


def own(raw: str, rules: Mapping[str, str]) -> Counter[str]:
    return sum(
        (
            Counter({re.sub(r":\d+\)$", ")", stack[-1]): count})
            for stack, count in samples(raw)
            if category(stack, rules) == "everything else"
        ),
        Counter(),
    )


def table(counts: Counter[str], total: int) -> str:
    return "\n".join(
        f"{100 * count / total:6.1f}% {count:7} {name}"
        for name, count in counts.most_common(14)
    )


def main(profile: Path, rules: Path) -> None:
    raw, patterns = profile.read_text(), json.loads(rules.read_text())
    found = shares(raw, patterns)
    print(
        f"{found.total()} samples\n{table(found, found.total())}\n\nInside everything else, by the innermost function:\n{table(own(raw, patterns), found.total())}"
    )


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
