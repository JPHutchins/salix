import sys
import tracemalloc
import weakref
from contextlib import suppress

import pytest
from platforms import recurses_through_c_until_recursion_error

from salix import Struct, set_field

NARROW = 3
WIDE = 40
NARROW_AND_WIDE = pytest.mark.parametrize("width", [NARROW, WIDE], ids=["narrow", "wide"])
EVERY_WIDTH_AROUND_THE_BUFFER = [*range(18), WIDE]

HASH_IN_PLACE_OF_AN_ERROR = 1546275796


class Hashed:
    def __init__(self, hashed: int) -> None:
        self.hashed = hashed

    def __hash__(self) -> int:
        return self.hashed


class Refusing:
    def __hash__(self) -> int:
        raise ValueError("refuses its hash")


def struct_of(width: int) -> type[Struct]:
    return type(Struct)(
        f"Of{width}", (Struct,), {"__annotations__": {f"field_{i}": object for i in range(width)}}
    )


def replaced_at(position: int, value: object, width: int) -> tuple[object, ...]:
    return (*range(position), value, *range(position + 1, width))


@pytest.mark.parametrize("width", EVERY_WIDTH_AROUND_THE_BUFFER)
@pytest.mark.parametrize(
    "values",
    [
        range(100, 100 + WIDE),
        [-1] * WIDE,
        [None] * WIDE,
        [f"text {i}" for i in range(WIDE)],
        [struct_of(2)(i, (i, None)) for i in range(WIDE)],
    ],
    ids=["integers", "minus one", "none", "text", "structs"],
)
def test_a_struct_of_any_width_hashes_as_the_tuple_of_its_values(width, values):
    assert hash(struct_of(width)(*values[:width])) == hash(tuple(values[:width]))


def value_whose_tuple_sums_to_minus_one() -> Hashed:
    bits = sys.hash_info.width
    modulus = 1 << bits
    prime_1, prime_2, prime_5, rotation = (
        (11400714785074694791, 14029467366897019727, 2870177450012600261, 31)
        if bits == 64
        else (2654435761, 2246822519, 374761393, 13)
    )
    multiplied = (-1 - (1 ^ prime_5 ^ 3527539)) % modulus
    rotated = multiplied * pow(prime_1, -1, modulus) % modulus
    accumulated = (rotated >> rotation | rotated << (bits - rotation)) % modulus
    lane = (accumulated - prime_5) * pow(prime_2, -1, modulus) % modulus

    return Hashed(lane - modulus if lane >= modulus // 2 else lane)


def test_a_sum_that_reads_as_an_error_is_replaced_as_a_tuple_replaces_it():
    value = value_whose_tuple_sums_to_minus_one()

    assert hash((value,)) == HASH_IN_PLACE_OF_AN_ERROR
    assert hash(struct_of(1)(value)) == HASH_IN_PLACE_OF_AN_ERROR


@NARROW_AND_WIDE
def test_a_value_that_rewrites_its_neighbour_does_not_change_the_hash_under_way(width):
    class RewritesTheNext:
        def __hash__(self) -> int:
            set_field(instance, "field_1", Hashed(99))

            return 0

    instance = struct_of(width)(RewritesTheNext(), Hashed(1), *range(2, width))

    assert hash(instance) == hash(tuple(range(width)))
    assert hash(instance) == hash(replaced_at(1, 99, width))


@NARROW_AND_WIDE
def test_an_unset_field_hashes_as_none(width):
    class PartlySet(struct_of(width)):
        def __init__(self, first):
            set_field(self, "field_0", first)

    assert hash(PartlySet(0)) == hash((0, *[None] * (width - 1)))


@recurses_through_c_until_recursion_error
@NARROW_AND_WIDE
def test_a_struct_that_contains_itself_raises_recursion_error(width):
    instance = struct_of(width)(*range(width))
    set_field(instance, f"field_{width - 1}", instance)

    with pytest.raises(RecursionError):
        hash(instance)


@NARROW_AND_WIDE
@pytest.mark.parametrize(
    "position_in",
    [lambda width: 0, lambda width: width // 2, lambda width: width - 1],
    ids=["first", "middle", "last"],
)
@pytest.mark.parametrize(
    ("value", "raised", "message"),
    [
        ([], TypeError, "unhashable type: 'list'"),
        (Refusing(), ValueError, "refuses its hash"),
    ],
    ids=["unhashable", "refusing"],
)
def test_a_value_without_a_hash_raises_its_own_error(
    width, position_in, value, raised, message
):
    with pytest.raises(raised, match=message):
        hash(struct_of(width)(*replaced_at(position_in(width), value, width)))


@NARROW_AND_WIDE
@pytest.mark.parametrize("middle", [lambda: Hashed(0), Refusing], ids=["hashes", "raises"])
def test_a_hash_releases_every_value(width, middle):
    values = [middle() if i == width // 2 else Hashed(i) for i in range(width)]
    references = [weakref.ref(value) for value in values]
    instance = struct_of(width)(*values)
    values.clear()

    with suppress(ValueError):
        hash(instance)

    assert all(reference() is not None for reference in references)

    del instance

    assert all(reference() is None for reference in references)


@NARROW_AND_WIDE
def test_a_hash_keeps_no_memory(width):
    instance = struct_of(width)(*range(width))
    hashes = 10_000

    tracemalloc.start()
    try:
        before, _ = tracemalloc.get_traced_memory()

        for _ in range(hashes):
            hash(instance)

        after, _ = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()

    assert after - before < hashes
