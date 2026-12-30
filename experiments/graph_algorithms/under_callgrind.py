import json
import re
import sys
from pathlib import Path

import graph_algorithms as c
from operations import prepared

import salix

LONG_LOOPS = (
    "components: Python",
    "dominators: Python",
    "topological: Python, counting",
    "topological: graphlib",
)


def main(
    build: str, library: str, shape: str, size: str, warm: str, wanted: str, finished: str
) -> None:
    assert all(str(module.__file__).startswith(build) for module in (salix, c))
    work = prepared(shape, int(size), Path(library))
    chosen = {
        name: operation
        for name, operation in work.operations.items()
        if any(name.startswith(prefix) for prefix in wanted.split(";"))
        and name not in finished.split(";")
        and not needs_too_much_memory(name, work.nodes)
    }
    for name, operation in chosen.items():
        c.measured(operation, warm == "warm")
        print(
            json.dumps(
                {
                    "nodes": work.nodes,
                    "edges": work.edges,
                    "reached": work.reached,
                    "operation": name,
                    "peak_kilobytes": peak_kilobytes(),
                }
            ),
            flush=True,
        )


def needs_too_much_memory(name: str, nodes: int) -> bool:
    return (nodes >= 100_000 and name.startswith(LONG_LOOPS)) or (
        nodes >= 1_000_000 and ("Python" in name or "graphlib" in name)
    )


def peak_kilobytes() -> int:
    found = re.search(r"VmHWM:\s+(\d+)", Path("/proc/self/status").read_text())
    assert found is not None

    return int(found[1])


if __name__ == "__main__":
    main(*sys.argv[1:8])
