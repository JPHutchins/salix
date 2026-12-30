"""Read a large random tree with TreeSwift and take its walks and statistics, in one of several variants of its walks."""

import hashlib
import importlib
import random
import sys
import time
from collections.abc import Callable, Iterable
from pathlib import Path

from counter import spent


def newick(leaves: int) -> str:
    source = random.Random(1)

    def length() -> str:
        return f":{source.randrange(1, 4096) / 1024}"

    parts = [f"L{leaf}{length()}" for leaf in range(leaves)]
    while len(parts) > 1:
        source.shuffle(parts)
        parts = [
            f"({left},{right}){length()}"
            for left, right in zip(parts[::2], parts[1::2], strict=False)
        ] + parts[len(parts) // 2 * 2 :]
    return parts[0].rpartition(":")[0] + ";"


def step[T](name: str, work: Callable[[], T]) -> T:
    results: list[T] = []
    began = time.process_time()
    count = spent(lambda: results.append(work()))
    seconds = time.process_time() - began
    value = results[0] if isinstance(results[0], (int, float)) else ""
    print(
        f"{name:24} {count / 1e6:10.1f} M {seconds:7.2f} s  {hashlib.sha256(repr(value).encode()).hexdigest()[:12]}",
        flush=True,
    )
    return results[0]


def walked(nodes: Callable[[], Iterable[object]]) -> int:
    return sum(1 for _ in nodes())


def main(variant: str, leaves: int, folder: Path) -> None:
    treeswift = importlib.import_module("treeswift")
    if variant != "base":
        importlib.import_module("treeswift_variants").install(variant)
    path = folder / f"tree-{leaves}.nwk"
    if not path.exists():
        path.write_text(newick(leaves))
    tree = step("read the tree", lambda: treeswift.read_tree_newick(str(path)))
    step("preorder", lambda: walked(tree.traverse_preorder))
    step("postorder", lambda: walked(tree.traverse_postorder))
    step("levelorder", lambda: walked(tree.traverse_levelorder))
    step("inorder", lambda: walked(tree.traverse_inorder))
    step("rootdistorder", lambda: walked(tree.traverse_rootdistorder))
    step("edge_length_sum", tree.edge_length_sum)
    step("avg_branch_length", tree.avg_branch_length)
    step("height", tree.height)
    step("diameter", tree.diameter)
    step("colless", tree.colless)
    step("ladderize", tree.ladderize)
    step(
        "mrca of all leaves",
        lambda: tree.mrca({f"L{leaf}" for leaf in range(leaves)}).num_children(),
    )


if __name__ == "__main__":
    main(sys.argv[1], int(sys.argv[2]), Path(sys.argv[3]))
