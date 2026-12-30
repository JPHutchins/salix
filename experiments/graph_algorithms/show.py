import json
import sys
from pathlib import Path

FROM_ONE_ROOT = ("reachable", "breadth first", "dominators")


def main(path: str) -> None:
    for line in Path(path).read_text().splitlines():
        row = json.loads(line)
        visited = row["reached" if row["operation"].startswith(FROM_ONE_ROOT) else "nodes"]
        print(
            f"{row['version']:8} {row['shape']:14} {row['nodes']:8} {row['last_level']} "
            f"{row['operation']:34}"
            f"{row['instructions'] / visited:10.1f}"
            f"{row['first_misses'] / visited:8.2f}"
            f"{row['last_misses'] / visited:8.2f}"
        )


if __name__ == "__main__":
    main(sys.argv[1])
