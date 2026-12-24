"""work.py <function> <callable> <rounds>: the five functions, each over a fixed workload.

count_by, group_by: 2,048 items, 8 keys that are strings.  flat_tuple: 2,048 items with 2 pieces each.  reachable, preorder: the tree of
4,681 nodes, 8 wide.  The class is str for the first two, and
tuple for the others: the items are then strings or tuples, and for reachable 2,048 strings of one character."""

import operator
import os
import sys

import salix
from salix import Struct, count_by, flat_tuple, getter, group_by, preorder, reachable

assert salix.__file__.startswith(os.environ["PYTHONPATH"]), salix.__file__


class Node(Struct, eq=False):
    children: object = ()


def tree(make, depth):
    return make(tuple(tree(make, depth - 1) for _ in range(8 if depth > 1 else 0)))


def walk(children, root):
    for node in preorder(children, root):
        pass


_, name, kind, rounds = sys.argv
call = {
    "function": lambda node: node.children,
    "getter": getter(Node, Node.children),
    "class": str if name in ("count_by", "group_by") else tuple,
    "attrgetter": operator.attrgetter("children"),
}[kind]
make = (lambda children: children) if kind == "class" else Node
KEYS = tuple(f"key {index}" for index in range(8))
run, items = {
    "count_by": lambda: (count_by, [make(KEYS[index % 8]) for index in range(2048)]),
    "group_by": lambda: (group_by, [make(KEYS[index % 8]) for index in range(2048)]),
    "flat_tuple": lambda: (flat_tuple, [make((index, index)) for index in range(2048)]),
    "reachable": lambda: (reachable, tuple(map(chr, range(1000, 3048))) if kind == "class" else (tree(make, 5),)),
    "preorder": lambda: (walk, tree(make, 5)),
}[name]()
for _ in range(int(rounds)):
    run(call, items)
