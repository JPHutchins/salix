import json
import os
import re
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import NamedTuple

HERE = Path(__file__).resolve().parent
MEMORY_CAP = (os.environ["CAP"], "2G") if "CAP" in os.environ else ()


class Job(NamedTuple):
    build: str
    version: str
    kind: str
    fields: int
    layout: int


def python_of(version: str) -> str:
    release = version[:-1] + "+freethreaded" if version.endswith("t") else version

    return os.path.expanduser(
        f"~/.local/share/uv/python/cpython-{release}-linux-x86_64-gnu/bin/python3"
    )


def command(scratch: str, job: Job) -> tuple[str, ...]:
    return (
        python_of(job.version),
        "-B",
        str(HERE / "operations.py"),
        f"{scratch}/builds/{job.build}/{job.version}",
        job.kind,
        str(job.fields),
        str(job.layout),
    )


def environment(scratch: str, job: Job) -> dict[str, str]:
    return {
        **os.environ,
        "PYTHONHASHSEED": "0",
        "PYTHONPATH": f"{scratch}/builds/{job.build}/{job.version}",
    }


def output(scratch: str, job: Job, before: tuple[str, ...], after: tuple[str, ...]) -> str:
    ran = subprocess.run(
        (*MEMORY_CAP, *before, *command(scratch, job), *after),
        cwd=f"{scratch}/empty",
        env=environment(scratch, job),
        capture_output=True,
        text=True,
        timeout=500,
        check=False,
    )

    if ran.returncode:
        raise SystemExit(f"{job}: {ran.returncode}\n{ran.stderr[-2000:]}")

    return ran.stdout


def total(dump: Path) -> int:
    return sum(int(found) for found in re.findall(r"^totals: (\d+)", dump.read_text(), re.MULTILINE))


def dumps(folder: Path) -> list[Path]:
    return sorted(folder.glob("out.*"), key=lambda path: int(path.name.split(".")[1].split("-")[0]))


def counted(scratch: str, job: Job) -> dict[str, float]:
    with tempfile.TemporaryDirectory(dir=scratch) as folder:
        output(
            scratch,
            job,
            (
                os.environ["VALGRIND"],
                "--tool=callgrind",
                "--dump-before=hcreate*",
                f"--callgrind-out-file={folder}/out",
            ),
            (),
        )
        totals = [total(dump) for dump in dumps(Path(folder))]

    names = [line.split("\t") for line in output(scratch, job, (), ("names",)).splitlines()]

    return {
        name: count / int(times)
        for (times, name), count in zip(names, totals[1::2], strict=True)
    }


def layouts_of(version: str, wanted: int) -> int:
    return wanted * 4 if version.endswith("t") else wanted


def jobs(builds: str, versions: str, kinds: str, fields: str, layouts: int) -> Iterator[Job]:
    return (
        Job(build, version, kind, int(count), layout)
        for version in versions.split(",")
        for kind in kinds.split(",")
        for count in fields.split(",")
        for layout in range(layouts_of(version, layouts))
        for build in builds.split(",")
    )


def main(scratch: str, builds: str, versions: str, kinds: str, fields: str, layouts: str) -> None:
    wanted = [*jobs(builds, versions, kinds, fields, int(layouts))]

    with ThreadPoolExecutor(int(os.environ.get("AT_ONCE", "6"))) as pool:
        for job, found in zip(wanted, pool.map(lambda job: counted(scratch, job), wanted), strict=True):
            print(json.dumps({**job._asdict(), "instructions": found}), flush=True)


if __name__ == "__main__":
    main(*sys.argv[1:7])
