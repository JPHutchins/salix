from salix import Struct


def struct_on(exception: type[BaseException]) -> type[BaseException]:
    class Built(exception, Struct, frozen=False):
        pass

    return Built


result = {"struct_on": struct_on}
