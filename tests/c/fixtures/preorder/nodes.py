from itertools import islice

from salix import Struct, getter


class Node(Struct):
    name: str
    children: tuple = ()


last = Node("last")
first = Node("first", (last,))
root = Node("root", (first, last))

result = {
    "children": getter(Node, Node.children),
    "root": root,
    "take": lambda walk: tuple(islice(walk, 10)),
    "walked": (root, first, last, last),
}
