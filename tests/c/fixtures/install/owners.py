from collections import deque
from typing import Protocol

from salix import Struct, set_field


class Plain(Struct):
    x: int


class Authored(Struct):
    x: int

    def __init__(self, x: int) -> None:
        set_field(self, "x", x)


class Raised(Exception, Struct, frozen=True):
    message: str


class SystemFailure(OSError, Struct, frozen=True):
    message: str

    def __new__(cls, *args: object) -> object:
        return super().__new__(cls, *args)


class Keyed(dict, Struct):
    x: int

    def __new__(cls, *args: object) -> object:
        return super().__new__(cls, *args)


class Queued(deque, Struct):
    pass


class AuthoredList(list, Struct):
    x: int

    def __init__(self, x: int) -> None:
        set_field(self, "x", x)


class Foreign(Struct, frozen=False):
    __init__ = OSError.__init__


class Broad:
    __init__ = Exception.__init__


class RaisedBroadly(Broad, ValueError, Struct, frozen=False):
    pass


class Misfitted(ValueError, Struct, frozen=False):
    __init__ = OSError.__init__


class Reassigned(OSError, Struct, frozen=False):
    __init__ = OSError.__init__


class Restored(ValueError, Struct, frozen=False):
    x: int
    __init__ = object.__init__


class Builder(Protocol):
    def build(self) -> object: ...


class BuilderStructMeta(type(Struct), type(Builder)):
    pass


class Built(Struct, Builder, metaclass=BuilderStructMeta):
    bar: str = "foo"


class BuiltSubclass(Built):
    extra: int = 0


def init(self: object) -> None:
    pass


result = {
    "plain": Plain,
    "authored": Authored,
    "raised": Raised,
    "system_failure": SystemFailure,
    "keyed": Keyed,
    "queued": Queued,
    "authored_list": AuthoredList,
    "deque": deque,
    "foreign": Foreign,
    "raised_broadly": RaisedBroadly,
    "misfitted": Misfitted,
    "reassigned": Reassigned,
    "restored": Restored,
    "protocol_placeholder": Built,
    "protocol_subclass": BuiltSubclass,
    "authored_namespace": {"__init__": init},
    "empty_namespace": {},
}
