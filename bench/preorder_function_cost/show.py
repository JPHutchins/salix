"""show.py <build> <row> <part>: the self costs, and what salix calls."""
import json, pathlib, sys
costs = json.loads((pathlib.Path(__file__).parent / f"split-{sys.argv[1]}.json").read_text())[sys.argv[2]][sys.argv[3]]
print("==", *sys.argv[1:], costs["total"])
for key, value in costs.items():
    if key.startswith("self ") or key.startswith("into salix:"):
        print(f"  {value:8.1f} {key}")
