from salix import Struct, getter


class Node(Struct):
    children: object


result = {
    "children": getter(Node, Node.children),
    "node": Node((1, 2)),
    "nodes": [Node((1, 2)), Node([3])],
    "joined": (1, 2, 3),
}
