import sys
from pathlib import Path

from setuptools import Extension, setup

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from build_config import BUILD, STRICT

setup(
    name="graph-algorithms",
    version="0",
    py_modules=[],
    ext_modules=[
        Extension(
            "graph_algorithms",
            sorted(map(str, Path("src").glob("*.c"))),
            include_dirs=["src", "../../src"],
            extra_compile_args=[*BUILD.c_flags, *STRICT],
        ),
    ],
)
