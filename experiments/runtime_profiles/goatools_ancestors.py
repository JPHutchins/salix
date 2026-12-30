"""Count what goatools' ancestor query costs over every term of an ontology."""

import statistics
import sys
import time

from goatools.obo_parser import GODag

from counter import spent


def main(ontology: str) -> None:
    dag = GODag(ontology, prt=None)
    terms = list({term.item_id: term for term in dag.values()}.values())
    began = time.process_time()
    first = spent(lambda: [term.get_all_parents() for term in terms])
    seconds = time.process_time() - began
    second = spent(lambda: [term.get_all_parents() for term in terms])
    sizes = [len(term.get_all_parents()) for term in terms]
    links = statistics.mean(len(term.parents) for term in terms)
    print(
        f"{len(terms)} terms, {links:.2f} parents and {statistics.mean(sizes):.1f} ancestors on average, at most {max(sizes)}"
    )
    print(
        f"all terms once: {first / 1e9:.3f} G instructions, {seconds:.2f} s; each: {first / len(terms):.0f}; each again: {second / len(terms):.0f}"
    )


if __name__ == "__main__":
    main(sys.argv[1])
