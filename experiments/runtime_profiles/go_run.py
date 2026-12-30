"""Run goatools' main uses on a real ontology and real annotations, and count each step."""

import hashlib
import random
import sys
import time
from collections.abc import Callable, Mapping
from typing import NamedTuple

from goatools.anno.gaf_reader import GafReader
from goatools.goea.go_enrichment_ns import GOEnrichmentStudyNS
from goatools.obo_parser import GODag
from goatools.semantic import TermCounts, lin_sim, resnik_sim

from counter import spent

type Association = dict[str, set[str]]


class Step[T](NamedTuple):
    result: T
    text: str


def step[T](name: str, work: Callable[[], T], digest: Callable[[T], object]) -> Step[T]:
    results: list[T] = []
    began = time.process_time()
    count = spent(lambda: results.append(work()))
    seconds = time.process_time() - began
    return Step(
        results[0],
        f"{name:34} {count / 1e9:9.3f} G {seconds:8.2f} s  {hashlib.sha256(repr(digest(results[0])).encode()).hexdigest()[:12]}",
    )


def quiet_dag(path: str) -> GODag:
    return GODag(path, prt=None)


def pairs(dag: GODag, association: Association, terms: int) -> list[tuple[str, str]]:
    annotated = sorted(
        {
            go
            for gos in association.values()
            for go in gos
            if go in dag and dag[go].namespace == "biological_process"
        }
    )
    chosen = random.Random(1).sample(annotated, terms)
    return [
        (left, right) for index, left in enumerate(chosen) for right in chosen[index:]
    ]


def updated(dag: GODag, association: Association) -> Association:
    copy = {gene: set(gos) for gene, gos in association.items()}
    dag.update_association(copy)
    return copy


def enrichment(
    dag: GODag, association: Mapping[str, Association], study: list[str]
) -> list[tuple[str, float]]:
    genes = {gene for by_gene in association.values() for gene in by_gene}
    results = GOEnrichmentStudyNS(
        genes,
        association,
        dag,
        propagate_counts=True,
        alpha=0.05,
        methods=["fdr_bh"],
        log=None,
    ).run_study(study, prt=None, log=None)
    return sorted((result.GO, result.p_fdr_bh) for result in results)


def by_gene(association: Association) -> object:
    return sorted((gene, sorted(gos)) for gene, gos in association.items())


def main(only: str, ontology: str, annotations: str, terms: int) -> None:
    dag = step(
        "load the ontology",
        lambda: quiet_dag(ontology),
        lambda dag: sorted((go, term.level, term.depth) for go, term in dag.items()),
    )
    print(dag.text)
    if only == "load":
        return
    read = step(
        "read the annotations",
        lambda: GafReader(annotations, prt=None).get_ns2assc(),
        lambda found: sorted((ns, by_gene(a)) for ns, a in found.items()),
    )
    print(read.text)
    process = read.result["BP"]
    if only in ("all", "similarity"):
        counts = step(
            "TermCounts",
            lambda: TermCounts(dag.result, process),
            lambda counts: sorted(counts.gocnts.items()),
        )
        print(counts.text)
        chosen = pairs(dag.result, process, terms)
        print(len(chosen), "pairs")
        print(
            step(
                "resnik_sim",
                lambda: [
                    resnik_sim(a, b, dag.result, counts.result) for a, b in chosen
                ],
                lambda found: found,
            ).text
        )
        print(
            step(
                "lin_sim",
                lambda: [lin_sim(a, b, dag.result, counts.result) for a, b in chosen],
                lambda found: found,
            ).text
        )
    if only in ("all", "update"):
        print(
            step(
                "GODag.update_association",
                lambda: updated(dag.result, process),
                by_gene,
            ).text
        )
    if only in ("all", "enrichment"):
        study = random.Random(2).sample(sorted(process), 400)
        print(
            step(
                "enrichment of 400 genes",
                lambda: enrichment(dag.result, read.result, study),
                lambda found: found,
            ).text
        )


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4]))
