"""compare.py <patch>...: instructions per node of the wide tree, tuple / list, for each patch, and the change from the base with the same compiler."""
import json, pathlib, sys
HERE = pathlib.Path(__file__).parent
load = lambda build: json.loads((HERE / f"split-{build}.json").read_text())
total = lambda rows, *row: rows["|".join(row)]["node"]["total"]
for compiler in ("zig", "gcc"):
    base = load(f"base-{compiler}")
    versions = dict.fromkeys(row.split("|")[0] for row in base)
    for walker in ("function", "getter"):
        print(f"{compiler + ' ' + walker:22}", *(f"{version:28}" for version in versions))
        for patch in ("base", *sys.argv[1:]):
            if not (HERE / f"split-{patch}-{compiler}.json").exists(): continue
            rows = load(f"{patch}-{compiler}")
            print(f"{patch:22}", *("{:28}".format(" / ".join(f"{total(rows, version, walker, children):.1f} {100 * (total(rows, version, walker, children) / total(base, version, walker, children) - 1):+.1f}%" for children in ("tuple", "list"))) for version in versions))
