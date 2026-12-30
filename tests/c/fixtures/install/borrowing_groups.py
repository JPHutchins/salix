from builtins import BaseExceptionGroup, ExceptionGroup

from salix import Struct


class Borrowing(ExceptionGroup, Struct, frozen=False):
    __init__ = BaseExceptionGroup.__init__


result = Borrowing
