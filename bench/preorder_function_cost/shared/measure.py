"""measure.py <build>...: instructions per item, (6 rounds - 3 rounds) / 3 / items, as JSON in shared/<build>.json."""
import json, os, pathlib, re, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
HERE = pathlib.Path(__file__).parent
sh = lambda line: subprocess.run(["bash", "-c", f". {HERE}/../env.sh; {line}"], capture_output=True, text=True, check=True).stdout.strip()
B, CAP, VALGRIND, FOUR = (sh(f"echo ${name}") for name in ("B", "CAP", "VALGRIND", "FOUR"))
NAMES, KINDS = ("preorder", "count_by", "group_by", "reachable", "flat_tuple"), ("function", "getter", "class", "attrgetter")
def total(build, version, name, kind, rounds):
    ran = subprocess.run(["bash", CAP, "2G", VALGRIND, "--tool=callgrind", "--callgrind-out-file=/dev/null", sh(f"base {version}"), HERE / "work.py", name, kind, str(rounds)],
        cwd=f"{B}/empty", capture_output=True, text=True, env={**os.environ, "PYTHONPATH": f"{B}/{build}/{version}", "PYTHONHASHSEED": "0", "PYTHONDONTWRITEBYTECODE": "1", "MALLOC_TRIM_THRESHOLD_": "200000000", "MALLOC_MMAP_THRESHOLD_": "200000000"})
    assert ran.returncode == 0, ran.stderr[-900:]
    return int(re.search(r"Collected : (\d+)", ran.stderr)[1])
def one(job):
    items = 4681 if job[2] == "preorder" or job[2] == "reachable" and job[3] != "class" else 2048
    return "|".join(job[1:]), round((total(*job, 6) - total(*job, 3)) / 3 / items, 1)
for build in sys.argv[1:]:
    with ThreadPoolExecutor(12) as pool:
        (HERE / f"{build}.json").write_text(json.dumps(dict(pool.map(one, [(build, v, n, k) for v in FOUR.split() for n in NAMES for k in KINDS])), indent=1))
