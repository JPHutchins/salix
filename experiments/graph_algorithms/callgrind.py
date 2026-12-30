import json
import os
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from itertools import zip_longest
from pathlib import Path
from typing import NamedTuple

HERE = Path(__file__).resolve().parent
LAST_LEVELS = {"L2": "524288,8,64", "L3": "33554432,16,64"}
LARGEST_WARMED = 200_000


class Job(NamedTuple):
    version: str
    shape: str
    size: int
    last_level: str
    wanted: str


class Limits(NamedTuple):
    at_once: int
    memory: str


def main(
    scratch: str,
    output: str,
    versions: str,
    shapes: str,
    sizes: str,
    last_levels: str,
    wanted: str,
) -> None:
    jobs = [
        Job(version, shape, int(size), last_level, wanted)
        for size in sizes.split(",")
        for version in versions.split(",")
        for shape in shapes.split(",")
        for last_level in last_levels.split(",")
    ]
    limits = limits_for(max(job.size for job in jobs))
    Path(output).mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(limits.at_once) as pool:
        failures = [*filter(None, pool.map(lambda job: finish(scratch, output, job, limits), jobs))]
    if failures:
        raise SystemExit("\n".join(failures))


def limits_for(size: int) -> Limits:
    return Limits(6, "2G") if size <= 100_000 else Limits(2, "4G")


def finish(scratch: str, output: str, job: Job, limits: Limits) -> str | None:
    name = f"{job.version}-{job.shape}-{job.size}-{job.last_level}"
    done, part = Path(output, f"{name}.jsonl"), Path(output, f"{name}.part")
    if done.exists():
        return None
    finished = [row["operation"] for row in rows_of(part)]
    with (
        tempfile.TemporaryDirectory(dir=f"{scratch}/temp") as folder,
        part.open("a") as rows,
        Path(output, f"{name}.log").open("w") as log,
        subprocess.Popen(
            command(scratch, job, limits, folder, finished),
            cwd=f"{scratch}/empty",
            env=environment(scratch, job),
            stdout=subprocess.PIPE,
            stderr=log,
            text=True,
        ) as running,
    ):
        assert running.stdout is not None
        for number, line in enumerate(running.stdout, 1):
            rows.write(json.dumps(row_of(job, line, Path(folder, f"out.{number}"))) + "\n")
            rows.flush()
    if running.returncode:
        return f"{name}: exit {running.returncode}, see {name}.log"
    part.rename(done)

    return None


def rows_of(path: Path) -> list[dict[str, str]]:
    return [*map(json.loads, path.read_text().splitlines())] if path.exists() else []


def command(
    scratch: str, job: Job, limits: Limits, folder: str, finished: list[str]
) -> tuple[str, ...]:
    return (
        os.environ["CAP"],
        limits.memory,
        "unshare",
        "-rn",
        os.environ["VALGRIND"],
        "--tool=callgrind",
        "--instr-atstart=no",
        "--cache-sim=yes",
        f"--LL={LAST_LEVELS[job.last_level]}",
        f"--callgrind-out-file={folder}/out",
        f"{scratch}/rustworkx/{job.version}/bin/python",
        str(HERE / "under_callgrind.py"),
        f"{scratch}/builds/{job.version}",
        f"{scratch}/library.json",
        job.shape,
        str(job.size),
        "warm" if job.size <= LARGEST_WARMED else "cold",
        job.wanted,
        ";".join(finished),
    )


def environment(scratch: str, job: Job) -> dict[str, str]:
    return {
        **os.environ,
        "PYTHONHASHSEED": "0",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONPATH": f"{scratch}/builds/{job.version}",
    }


def row_of(job: Job, line: str, dump: Path) -> dict[str, object]:
    return {**job._asdict(), **json.loads(line), **events(dump.read_text())}


def events(dump: str) -> dict[str, int]:
    names = matched(r"^events: (.*)$", dump).split()
    costs = map(int, matched(r"^(?:summary|totals): (.*)$", dump).split())
    total = dict(zip_longest(names, costs, fillvalue=0))

    return {
        "instructions": total["Ir"],
        "accesses": total["Dr"] + total["Dw"],
        "first_misses": total["D1mr"] + total["D1mw"],
        "last_misses": total["DLmr"] + total["DLmw"],
    }


def matched(pattern: str, text: str) -> str:
    found = re.search(pattern, text, re.MULTILINE)
    assert found is not None, pattern

    return found[1]


if __name__ == "__main__":
    main(*sys.argv[1:8])
