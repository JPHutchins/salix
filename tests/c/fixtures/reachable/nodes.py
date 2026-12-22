from salix import Struct, getter


class Node(Struct):
    children: tuple


leaf = Node(())
root = Node((leaf,))

result = {
    "children": getter(Node, Node.children),
    "root": root,
    "roots": (root,),
    "reached": frozenset({root, leaf}),
}
