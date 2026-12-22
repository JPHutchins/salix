from salix import Struct


class Narrow(Struct):
    value: object


class Wide(Struct):
    first: object
    second: object
    third: object
    fourth: object
    fifth: object
    sixth: object
    seventh: object


result = {
    "narrow": Narrow(1),
    "wide": Wide(1, 2, 3, 4, 5, 6, 7),
}
