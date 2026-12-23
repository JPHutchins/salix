import copy

from hypothesis import given, settings
from hypothesis import strategies as st
from values import HASHABLE, Coordinate, Frozen, Inner

from salix import Struct


class Pair(Struct):
    x: object
    y: object


class RefusesItsHashWithValueError:
    def __hash__(self) -> int:
        raise ValueError("refuses its hash")


IDENTIFIERS = st.from_regex(r"\A[a-z][a-z0-9_]{0,10}\Z")

LEAVES = (
    st.sampled_from(HASHABLE)
    | st.none()
    | st.booleans()
    | st.integers()
    | st.floats(allow_nan=False)
    | st.text()
    | st.binary()
)
VALUES = st.recursive(
    LEAVES,
    lambda children: st.tuples(children)
    | st.frozensets(children)
    | st.builds(Inner, children)
    | st.builds(Coordinate, st.floats(allow_nan=False), st.floats(allow_nan=False))
    | st.builds(Frozen, st.text()),
    max_leaves=5,
)
UNHASHABLE_VALUES = (
    st.lists(LEAVES)
    | st.dictionaries(LEAVES, LEAVES)
    | st.sets(LEAVES)
    | st.builds(bytearray, st.binary())
    | st.builds(lambda payload: memoryview(bytearray(payload)), st.binary())
)

COPYABLE_UNHASHABLE_VALUES = (
    st.lists(LEAVES)
    | st.dictionaries(LEAVES, LEAVES)
    | st.sets(LEAVES)
    | st.builds(bytearray, st.binary())
    | st.builds(RefusesItsHashWithValueError)
)
DEFAULT_FIELD_VALUES = (
    VALUES | COPYABLE_UNHASHABLE_VALUES | st.tuples(COPYABLE_UNHASHABLE_VALUES, LEAVES)
)


def hashes(value: object) -> bool:
    try:
        hash(value)
    except (TypeError, ValueError):
        return False

    return True


def deep_copies(value: object) -> bool:
    try:
        copy.deepcopy(value)
    except TypeError:
        return False

    return True


def test_property_tests_have_no_deadline() -> None:
    assert settings().deadline is None


@given(VALUES, VALUES)
def test_a_field_reads_back_as_the_object_that_was_passed(first, second):
    pair = Pair(first, second)

    assert pair.x is first
    assert pair.y is second


@given(VALUES, VALUES)
def test_equal_values_make_equal_structs(first, second):
    assert Pair(first, second) == Pair(first, second)


@given(VALUES, VALUES)
def test_a_struct_hashes_as_the_tuple_of_its_values(first, second):
    assert hash(Pair(first, second)) == hash((first, second))


@given(VALUES, VALUES)
def test_equality_implies_equal_hashes(first, second):
    left, right = Pair(first, second), Pair(first, second)

    assert not (left == right) or hash(left) == hash(right)  # noqa: SIM201


@given(st.lists(IDENTIFIERS, min_size=0, max_size=6, unique=True))
def test_field_names_survive_a_round_trip(names):
    struct_class = type(Struct)(
        "Generated", (Struct,), {"__annotations__": {name: object for name in names}}
    )
    values = tuple(range(len(names)))
    instance = struct_class(*values)

    assert instance._struct_fields_ == tuple(names)
    assert instance.__match_args__ == tuple(names)
    assert tuple(getattr(instance, name) for name in names) == values


@given(st.lists(IDENTIFIERS, min_size=1, max_size=5, unique=True), st.data())
def test_every_field_is_reachable_by_keyword(names, data):
    struct_class = type(Struct)(
        "Generated", (Struct,), {"__annotations__": {name: object for name in names}}
    )
    arguments = {name: data.draw(st.integers()) for name in names}
    instance = struct_class(**arguments)

    assert {name: getattr(instance, name) for name in names} == arguments


@given(UNHASHABLE_VALUES, UNHASHABLE_VALUES)
def test_an_unhashable_field_still_round_trips_and_compares(first, second):
    pair = Pair(first, second)

    assert pair.x is first
    assert pair.y is second
    assert pair == Pair(first, second)


@given(DEFAULT_FIELD_VALUES, DEFAULT_FIELD_VALUES)
def test_a_frozen_struct_default_is_copied_exactly_when_its_hash_fails_and_a_deepcopy_succeeds(
    first, second
):
    declared = Pair(first, second)

    class Holder(Struct):
        pair: Pair = declared

    assert (Holder().pair is not Holder().pair) == (
        not hashes(declared) and deep_copies(declared)
    )
