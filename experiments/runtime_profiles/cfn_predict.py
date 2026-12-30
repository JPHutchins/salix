"""Predict cfn-lint's gains from the calls that cProfile counted and the measured instructions of each copy."""

import pstats
import re
import sys
from collections.abc import Mapping
from pathlib import Path

COPIES: Mapping[str, tuple[str, str]] = {
    "Context.evolve(path)": ("context/context.py", "evolve"),
    "Validator.evolve(schema, context)": ("jsonschema/validators.py", "evolve"),
    "Path.descend(path, cfn_path)": ("context/context.py", "descend"),
    "FunctionFilter.evolve": ("jsonschema/_filter.py", "evolve"),
    "Validator.extend": ("jsonschema/validators.py", "extend"),
}


def costs(text: str) -> Mapping[str, Mapping[str, int]]:
    return {
        part.partition("\n")[0].strip(): {
            name: int(count)
            for count, name in re.findall(r"^ *(\d+)  (.+)$", part, re.M)
        }
        for part in text.split("== ")[1:]
    }


def calls(profile: Path) -> Mapping[str, int]:
    found = pstats.Stats(str(profile)).stats  # type: ignore[attr-defined]
    return {
        name: max(
            entry[1]
            for (path, _, function), entry in found.items()
            if path.endswith(f"cfnlint/{file}") and function == wanted
        )
        for name, (file, wanted) in COPIES.items()
    }


def main(per_copy: Path, counted: Path, profiles: list[Path]) -> None:
    prices = costs(per_copy.read_text())
    totals = {
        tuple(line.split()[:2]): int(line.split()[2])
        for line in counted.read_text().splitlines()
    }
    for profile in profiles:
        run, total = calls(profile), totals[(profile.stem, "base")]
        spent = {
            variant: sum(count * prices[variant][name] for name, count in run.items())
            for variant in prices
        }
        rest = total - spent["base"]
        print(profile.stem, dict(run))
        print(
            f"  share {spent['base'] / total:.3f}, free {total / rest:.2f}, "
            + ", ".join(
                f"{variant} {total / (rest + cost):.2f}"
                for variant, cost in spent.items()
                if variant != "base"
            )
        )


if __name__ == "__main__":
    main(
        Path(sys.argv[1]),
        Path(sys.argv[2]),
        [Path(argument) for argument in sys.argv[3:]],
    )
