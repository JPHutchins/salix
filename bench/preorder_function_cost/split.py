"""split.py <build> [version...]: instructions per node, from callgrind, as (2n walks - n walks) / n.

leaf: (star of 2,048 - star of 1,024) / 1,024.  inner: what is left of the wide tree's walk, per inner node."""

import collections
import json
import os
import pathlib
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

HERE = pathlib.Path(__file__).parent


def sh(line):
    return subprocess.run(["bash", "-c", f". {HERE}/env.sh; {line}"], capture_output=True, text=True, check=True).stdout.strip()


B, CAP, VALGRIND, FOUR = (sh(f"echo ${name}") for name in ("B", "CAP", "VALGRIND", "FOUR"))
WALKS = {"wide": 4, "1024": 8, "2048": 8}


def profile(build, version, walker, shape, children, walks):
    out = pathlib.Path(f"{B}/callgrind/{build}-{version}-{walker}-{shape}-{children}-{walks}")
    out.parent.mkdir(exist_ok=True)
    ran = subprocess.run(
        ["bash", CAP, "2G", VALGRIND, "--tool=callgrind", "--compress-strings=no", "--compress-pos=no",
         f"--callgrind-out-file={out}", sh(f"base {version}"), HERE / "walk.py", walker, shape, children, str(walks)],
        cwd=f"{B}/empty", capture_output=True, text=True,
        env={**os.environ, "PYTHONPATH": f"{B}/{build}/{version}", "PYTHONHASHSEED": "0", "PYTHONDONTWRITEBYTECODE": "1",
             "MALLOC_TRIM_THRESHOLD_": "200000000", "MALLOC_MMAP_THRESHOLD_": "200000000"})
    assert ran.returncode == 0, ran.stderr[-900:]
    costs, name, obj, callee, called = collections.Counter(), "", "", None, False
    for line in out.read_text().splitlines():
        if line.startswith("ob="):
            obj = "salix" if "salix" in line else "python"
        elif line.startswith("cob="):
            cobj = "salix" if "salix" in line else "python"
        elif line.startswith("fn="):
            name, cobj = f"{obj}:{line[3:]}", None
        elif line.startswith("cfn="):
            callee, called = f"{cobj or obj}:{line[4:]}", False
        elif line.startswith("calls="):
            called, count = True, int(line[6:].split()[0])
            costs["calls", name, callee] += count
        elif re.match(r"[0-9+*-]", line):
            cost = int(line.split()[1])
            if called:
                costs["into", name, callee] += cost
                called, cobj = False, None
            else:
                costs["self", name, ""] += cost
                costs["total", "", ""] += cost
    out.unlink()
    return costs


def per_walk(job):
    n = WALKS[job[3]]
    once, twice = profile(*job, n), profile(*job, 2 * n)
    return job, {key: (twice[key] - once[key]) / n for key in twice if abs(twice[key] - once[key]) >= n}


if __name__ == "__main__":
    build, *versions = sys.argv[1:]
    jobs = [(build, version, walker, shape, children) for version in versions or FOUR.split()
            for walker in ("getter", "function", "bare", "loop") for shape in WALKS for children in ("tuple", "list")]
    with ThreadPoolExecutor(12) as pool:
        found = dict(pool.map(per_walk, jobs))
    results = {}
    for _, version, walker, shape, children in jobs:
        if shape == "wide":
            wide, small, large = (found[build, version, walker, each, children] for each in WALKS)
            keys = wide.keys() | large.keys()
            leaf = {key: (large.get(key, 0) - small.get(key, 0)) / 1024 for key in keys}
            results["|".join((version, walker, children))] = {
                part: {" ".join(key).strip(): round(value, 2) for key, value in sorted(costs.items(), key=lambda each: -each[1]) if abs(value) >= 0.05}
                for part, costs in {
                    "node": {key: wide.get(key, 0) / 4681 for key in keys},
                    "leaf": leaf,
                    "inner": {key: (wide.get(key, 0) - 4096 * leaf[key]) / 585 for key in keys},
                }.items()}
    (HERE / f"split-{build}.json").write_text(json.dumps(results, indent=1))
    for row, parts in results.items():
        print(f"{row:26}", *(f"{part} {costs['total']:8.1f}" for part, costs in parts.items()))
