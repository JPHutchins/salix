import json
import sys
from pathlib import Path


def main(path: str) -> None:
    for line in Path(path).read_text().splitlines():
        row = json.loads(line)
        print(
            f"{row['version']:28} {row['shape']:8} {row['nodes']:8} {row['operation']:32}",
            *(
                f"{name}={counts[0] / row['reached']:.2f}-{counts[1] / row['reached']:.2f}"
                for name, counts in row.items()
                if name.startswith(("instructions", "demand", "table"))
            ),
        )


if __name__ == "__main__":
    main(sys.argv[1])
