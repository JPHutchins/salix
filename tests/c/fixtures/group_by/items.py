from salix import Struct, getter


class Item(Struct, eq=False):
    key: str


first, middle, last = items = (Item("a"), Item("b"), Item("a"))

result = {
    "key": getter(Item, Item.key),
    "item": first,
    "items": items,
    "expected": {"a": (first, last), "b": (middle,)},
}
