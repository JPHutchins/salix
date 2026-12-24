"""compare.py <build>: against base-zig, change in %, and both numbers."""
import json, pathlib, sys
HERE = pathlib.Path(__file__).parent
base, new = (json.loads((HERE / f"{build}.json").read_text()) for build in ("base-zig", sys.argv[1]))
versions = dict.fromkeys(row.split("|")[0] for row in base)
print(f"{'':24}", *(f"{version:22}" for version in versions))
for row in dict.fromkeys(row.split("|", 1)[1] for row in base):
    print(f"{row:24}", *("{:22}".format(f"{base[f'{v}|{row}']:.0f} {new[f'{v}|{row}']:.0f} {100 * (new[f'{v}|{row}'] / base[f'{v}|{row}'] - 1):+.1f}%") for v in versions))
