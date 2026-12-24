"""walk.py <walker> <shape> <children> <walks>. Shapes: wide (4,681 nodes, 8 wide), star N (a root with N leaves).
"bare" children: the nodes are the tuples or lists themselves, and the function is `lambda node: node`."""

import os
import sys

import salix
from salix import Struct, getter, preorder

assert salix.__file__.startswith(os.environ["PYTHONPATH"]), salix.__file__


class Node(Struct, eq=False):
    children: object = ()


def tree(make, depth, width, container):
    return make(container(tree(make, depth - 1, width, container) for _ in range(width if depth > 1 else 0)))


def with_getter(root):
    for node in preorder(READ, root):
        pass


def with_function(root):
    for node in preorder(FUNCTION, root):
        pass


def with_bare_function(root):
    for node in preorder(BARE, root):
        pass


def iterators(root):
    stack = []
    push, pop = stack.append, stack.pop
    iterator = iter((root,))
    while True:
        for node in iterator:
            if found := node.children:
                push(iterator)
                iterator = iter(found)
                break
        else:
            if not stack:
                return
            iterator = pop()


READ = getter(Node, Node.children)
FUNCTION = lambda node: node.children
BARE = lambda node: node

_, walker, shape, children, walks = sys.argv
walk = {"getter": with_getter, "function": with_function, "bare": with_bare_function, "loop": iterators}[walker]
container = {"tuple": tuple, "list": list}[children]
make = (lambda items: items) if walker == "bare" else Node
root = tree(make, 5, 8, container) if shape == "wide" else tree(make, 2, int(shape), container)
for _ in range(int(walks)):
    walk(root)
