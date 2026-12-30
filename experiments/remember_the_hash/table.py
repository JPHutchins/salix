import json
import sys
from collections import defaultdict
from pathlib import Path
from statistics import median

Key = tuple[str, str, int, str]


def main(path: str, before: str, *afters: str) -> None:
    counts: dict[Key, dict[str, dict[int, float]]] = defaultdict(lambda: defaultdict(dict))
    for line in Path(path).read_text().splitlines():
        row = json.loads(line)
        for name, count in row["instructions"].items():
            counts[row["version"], row["kind"], row["fields"], name][row["build"]][row["layout"]] = count
    print("\t".join(("python", "kind", "fields", "operation", before, *afters)))
    for (version, kind, fields, name), builds in sorted(
        counts.items(), key=lambda item: (item[0][0], item[0][1], item[0][3], item[0][2])
    ):
        changes = (
            [builds[after][layout] - count for layout, count in builds[before].items()]
            for after in afters
        )
        cells = (
            f"{median(change):+.0f} ({min(change):+.0f} to {max(change):+.0f})" for change in changes
        )
        print("\t".join((version, kind, str(fields), name, f"{median(builds[before].values()):.0f}", *cells)))


if __name__ == "__main__":
    main(*sys.argv[1:])
