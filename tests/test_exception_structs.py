import builtins
import copy
import inspect
import pickle
import shutil
import sys
import zipimport
from collections.abc import Callable
from itertools import permutations, takewhile
from typing import NamedTuple

import pytest

from salix import Struct, from_mapping, replace, set_field


class MessageError(Exception, Struct, frozen=True):
    message: str


class CodeError(Exception, Struct, frozen=True):
    code: int
    detail: str = ""


def test_the_field_constructor_answers_beside_the_exception_init():
    error = MessageError("boom")

    assert error.message == "boom"


def test_keyword_construction_works():
    error = MessageError(message="boom")

    assert error.message == "boom"


def test_raising_carries_the_field():
    with pytest.raises(MessageError) as caught:
        raise MessageError("raised")

    assert caught.value.message == "raised"


def test_multiple_positionals_follow_field_order():
    error = CodeError(7, "d")

    assert error.code == 7
    assert error.detail == "d"


class FileError(OSError, Struct, frozen=True):
    code: int = 0

    def __new__(cls, *args: object) -> object:
        return super().__new__(cls, *args)


def test_an_exception_family_init_owns_construction():
    """A family init that populates C members (OSError's errno/strerror) is
    the construction's owner; the field constructor does not displace it."""

    error = FileError(2, "msg")

    assert error.errno == 2
    assert error.strerror == "msg"
    assert error.code == 0
    assert str(error) == "[Errno 2] msg"

    single = FileError("plain")

    assert single.errno is None
    assert single.strerror is None
    assert str(single) == "plain"


class SE(SyntaxError, Struct, frozen=True):
    detail: str = ""

    def __new__(cls, *args: object) -> object:
        return super().__new__(cls, *args)


def test_the_syntax_error_family_init_owns_construction():
    error = SE("hello")

    assert error.msg == "hello"
    assert str(error) == "hello"
    assert error.args == ("hello",)
    assert error.detail == ""


class UDE(UnicodeDecodeError, Struct, frozen=True):
    x: int = 0

    def __new__(cls, *args: object) -> object:
        return super().__new__(cls, *args)


def test_the_unicode_decode_error_family_init_owns_construction():
    error = UDE("ascii", b"x", 0, 1, "why")

    assert error.encoding == "ascii"
    assert error.object == b"x"
    assert error.start == 0
    assert error.end == 1
    assert error.reason == "why"
    assert error.x == 0


NATIVE_ARGUMENTS: dict[type[Exception] | type[SystemExit], tuple[object, ...]] = {
    AttributeError: ("missing",),
    ImportError: ("missing",),
    NameError: ("missing",),
    OSError: (2, "missing"),
    StopIteration: (404,),
    SyntaxError: ("invalid",),
    SystemExit: (404,),
    UnicodeDecodeError: ("ascii", b"x", 0, 1, "why"),
    UnicodeEncodeError: ("ascii", "x", 0, 1, "why"),
    UnicodeTranslateError: ("x", 0, 1, "why"),
}

BUILT_IN_EXCEPTIONS = tuple(
    value
    for value in vars(builtins).values()
    if isinstance(value, type) and issubclass(value, BaseException)
)


def refusal_naming(exception_name: str) -> str:
    return (
        f"a struct with fields cannot extend {exception_name} without an __init__ of its own: "
        f"{exception_name} takes the constructor's arguments and the fields never receive them; "
        "define __init__ and set the fields with set_field"
    )


@pytest.mark.parametrize("exception", NATIVE_ARGUMENTS)
def test_a_field_on_an_exception_that_takes_the_arguments_is_refused(exception: type[BaseException]) -> None:
    with pytest.raises(TypeError) as exception_first:

        class ExceptionFirst(exception, Struct):
            status: int

    with pytest.raises(TypeError) as struct_first:

        class StructFirst(Struct, exception):
            status: int

    with pytest.raises(TypeError) as defaulted:

        class Defaulted(exception, Struct):
            status: int = 0

    assert [str(refused.value) for refused in (exception_first, struct_first, defaulted)] == [
        refusal_naming(exception.__name__)
    ] * 3


@pytest.mark.parametrize(
    ("exception", "named"),
    [
        (FileNotFoundError, "FileNotFoundError"),
        (ModuleNotFoundError, "ModuleNotFoundError"),
        (shutil.Error, "OSError"),
        (zipimport.ZipImportError, "ImportError"),
    ],
)
def test_the_refusal_names_the_nearest_built_in_exception(exception: type[BaseException], named: str) -> None:
    with pytest.raises(TypeError) as refused:

        class Refused(exception, Struct):
            status: int

    assert str(refused.value) == refusal_naming(named)


def test_a_field_added_below_a_struct_without_fields_is_refused() -> None:
    class Fieldless(OSError, Struct):
        pass

    with pytest.raises(TypeError) as refused:

        class Refused(Fieldless):
            status: int

    assert str(refused.value) == refusal_naming("OSError")


@pytest.mark.parametrize("exception", BUILT_IN_EXCEPTIONS)
def test_a_built_in_exception_sets_the_field_or_refuses_the_class(exception: type[BaseException]) -> None:
    try:

        class Built(exception, Struct):
            status: int

    except TypeError as refused:
        assert issubclass(exception, tuple(NATIVE_ARGUMENTS))
        assert str(refused) == refusal_naming(exception.__name__)
    else:
        assert not issubclass(exception, tuple(NATIVE_ARGUMENTS))
        assert Built(404).status == 404


@pytest.mark.parametrize(("exception", "arguments"), NATIVE_ARGUMENTS.items())
def test_a_struct_without_fields_is_built_as_the_exception_builds_itself(
    exception: type[BaseException], arguments: tuple[object, ...]
) -> None:
    class Fieldless(exception, Struct):
        pass

    assert str(Fieldless(*arguments)) == str(exception(*arguments))
    assert Fieldless(*arguments).args == exception(*arguments).args


@pytest.mark.parametrize("frozen", [True, False])
@pytest.mark.parametrize(("exception", "arguments"), NATIVE_ARGUMENTS.items())
def test_an_init_of_its_own_sets_the_field(
    exception: type[BaseException], arguments: tuple[object, ...], frozen: bool
) -> None:
    class OwnInit(exception, Struct, frozen=frozen):
        status: int

        def __init__(self, status: int) -> None:
            super().__init__(*arguments)
            set_field(self, "status", status)

    assert OwnInit(404).status == 404
    assert str(OwnInit(404)) == str(exception(*arguments))


@pytest.mark.parametrize(("exception", "arguments"), NATIVE_ARGUMENTS.items())
def test_a_new_of_its_own_sets_the_field(
    exception: type[BaseException], arguments: tuple[object, ...]
) -> None:
    class OwnNew(exception, Struct, frozen=False):
        status: int

        def __new__(cls, *args: object) -> object:
            instance = super().__new__(cls, *args)
            instance.status = 404

            return instance

    assert OwnNew(*arguments).status == 404


class StatusSettingInit:
    def __init__(self, *args: object) -> None:
        super().__init__(*args)
        set_field(self, "status", 404)


class StatusSettingNew:
    def __new__(cls, *args: object) -> object:
        instance = super().__new__(cls, *args)
        set_field(instance, "status", 404)

        return instance


@pytest.mark.parametrize("exception", NATIVE_ARGUMENTS)
@pytest.mark.parametrize("mixin", [StatusSettingInit, StatusSettingNew])
def test_an_init_or_new_behind_the_exception_is_refused(mixin: type, exception: type[BaseException]) -> None:
    with pytest.raises(TypeError) as refused:

        class Refused(exception, mixin, Struct):
            status: int

    assert str(refused.value) == refusal_naming(exception.__name__)


@pytest.mark.parametrize(("exception", "arguments"), NATIVE_ARGUMENTS.items())
@pytest.mark.parametrize("mixin", [StatusSettingInit, StatusSettingNew])
def test_an_init_or_new_ahead_of_the_exception_sets_the_field(
    mixin: type, exception: type[BaseException], arguments: tuple[object, ...]
) -> None:
    class Inheriting(mixin, exception, Struct):
        status: int

    assert Inheriting(*arguments).status == 404
    assert str(Inheriting(*arguments)) == str(exception(*arguments))


@pytest.mark.parametrize("exception", NATIVE_ARGUMENTS)
def test_restoring_the_object_init_sets_the_field(exception: type[BaseException]) -> None:
    class Restored(exception, Struct):
        status: int
        __init__ = object.__init__

    assert Restored(404).status == 404


def test_restoring_the_object_init_leaves_errno_unset() -> None:
    class Restored(OSError, Struct):
        status: int
        detail: str
        __init__ = object.__init__

    assert Restored(2, "missing").errno is None


def test_the_exception_contract_reads_the_c_level_args():
    """str()/repr()/pickle all read the C-level args member without a NULL
    check; the field constructor must initialize it from the positionals."""

    error = MessageError("boom")

    assert error.args == ("boom",)
    assert str(error) == "boom"
    assert repr(error) == "MessageError('boom')"
    assert pickle.loads(pickle.dumps(error)) == error


class Authored(Exception, Struct, frozen=False):
    x: int

    def __init__(self, value: int) -> None:
        self.x = value * 2


def test_an_author_init_on_the_class_is_not_displaced():
    assert Authored(3).x == 6


class AuthoredBase(OSError):
    def __init__(self, n: int) -> None:
        self.n = n


class Inheriting(AuthoredBase, Struct, frozen=False):
    y: int = 9


def test_an_author_init_on_an_exception_base_is_not_displaced():
    instance = Inheriting(5)

    assert instance.n == 5
    assert instance.y == 9

def test_a_keyword_constructed_exception_pickles_round_trip():
    """The args carry the field values, so __reduce__'s (cls, args)
    reconstructs keyword-constructed instances positionally."""

    error = MessageError(message="kw")

    assert error.args == ("kw",)
    assert str(error) == "kw"
    assert pickle.loads(pickle.dumps(error)) == error


def test_the_own_init_path_initializes_args_from_the_call():
    assert str(Authored(3)) == "3"
    assert Authored(3).args == (3,)


def test_copy_and_deepcopy_carry_the_args():
    import copy

    error = MessageError("boom")

    assert str(copy.copy(error)) == "boom"
    assert str(copy.deepcopy(error)) == "boom"
    assert pickle.loads(pickle.dumps(copy.copy(error))) == error


def test_replace_and_from_mapping_carry_the_args():
    import salix

    error = MessageError("boom")

    assert str(salix.replace(error, message="replaced")) == "replaced"
    assert str(salix.from_mapping(MessageError, {"message": "mapped"})) == "mapped"


class StructFirst(Struct, Exception):
    x: int


def test_a_struct_first_exception_base_gets_the_field_constructor_too():
    instance = StructFirst(1)

    assert instance.x == 1
    assert str(instance) == "1"
    assert str(inspect.signature(StructFirst)) == "(x: int)"


class PlainMid(Exception):
    pass


class LateAuthor(Exception):
    def __init__(self, value: int) -> None:
        self.value = value * 3


class BehindPlain(PlainMid, LateAuthor, Struct, frozen=False):
    v: int = 0


def test_an_author_init_behind_a_plain_exception_base_is_not_displaced():
    instance = BehindPlain(5)

    assert instance.value == 15
    assert instance.v == 0


def test_copy_arms_keep_the_source_payload():
    import copy

    import salix

    error = CodeError(7)

    assert salix.replace(error, code=5).args == (5,)
    assert salix.from_mapping(CodeError, {"code": 5}).args == (5,)
    assert copy.copy(error).args == (7,)
    assert copy.deepcopy(error).args == (7,)


class ListError(Exception, Struct, frozen=True):
    items: list


def test_deepcopy_detaches_mutable_payload_items():
    import copy

    error = ListError([1, 2])
    copied = copy.deepcopy(error)

    assert copied.items == [1, 2]
    assert copied.args == ([1, 2],)
    assert copied.args is not error.args
    assert copied.args[0] is not error.args[0]


class MutableCode(Exception, Struct, frozen=False):
    code: int
    detail: str = ""


def test_replace_carries_the_payload_through_non_leading_changes():
    import salix

    error = MutableCode(7)

    assert salix.replace(error, detail="e").args == (7, "e")
    assert salix.replace(error).args == (7,)


class OwnInit(Exception, Struct, frozen=False):
    x: int = 0

    def __init__(self, *args, **kwargs):
        if args:
            self.x = args[0]

        if "x" in kwargs:
            self.x = kwargs["x"]


def test_replace_reconstructs_an_author_init_with_the_field_keywords():
    import salix

    replaced = salix.replace(OwnInit(3), x=5)

    assert replaced.x == 5
    assert replaced.args == ()


class NewRefuser(Exception):
    def __new__(cls, *args, **kwargs):
        raise TypeError("refused by the author")


class Refused(NewRefuser, Struct, frozen=False):
    x: int = 0


def test_an_inherited_author_new_keeps_its_type_error():
    with pytest.raises(TypeError, match="refused by the author"):
        Refused(1)


class OwnNew(Exception, Struct, frozen=False):
    x: int = 0

    def __init__(self, value: int) -> None:
        self.x = value

    def __new__(cls, *args, **kwargs):
        instance = super().__new__(cls, *args, **kwargs)
        instance.built_by_new = True
        return instance


def test_an_author_new_on_the_own_init_arm_runs():
    assert OwnNew(1).built_by_new is True


class Factory(Exception, Struct, frozen=False):
    x: int = 0

    def __new__(cls, *args, **kwargs):
        return object()


def test_an_author_new_returning_a_non_instance_is_refused():
    with pytest.raises(TypeError, match="is not safe"):
        Factory(1)


class BaseFactory(Exception):
    def __new__(cls, *args, **kwargs):
        return object()


class FactoryDerived(BaseFactory, Struct, frozen=False):
    x: int = 0

    def __init__(self, *args, **kwargs):
        pass


def test_a_base_author_new_returning_a_non_instance_is_refused():
    with pytest.raises(TypeError, match="is not safe"):
        FactoryDerived(1)


class SigNone(Exception):
    __signature__ = None


class WithSigNone(SigNone, Struct, frozen=False):
    x: int = 0


def test_a_none_signature_on_an_exception_ancestor_keeps_the_field_signature():
    assert str(inspect.signature(WithSigNone)) == "(x: int = 0)"


class Gaps(Exception, Struct, frozen=True):
    a: int = 1
    b: int = 2


def test_a_gap_default_stays_out_of_args():
    assert Gaps(b=5).args == ()


FIELD_NAMES = ("first", "second", "third")


class ThreeFields(Exception, Struct):
    first: object = "first default"
    second: object = "second default"
    third: object = "third default"


def leading(names: tuple[str, ...], given: dict[str, object]) -> tuple[object, ...]:
    return tuple(given[name] for name in takewhile(given.__contains__, names))


CALLS = [
    (positional_count, keywords)
    for positional_count in range(len(FIELD_NAMES) + 1)
    for keyword_count in range(len(FIELD_NAMES) - positional_count + 1)
    for keywords in permutations(FIELD_NAMES[positional_count:], keyword_count)
]


@pytest.mark.parametrize(("positional_count", "keywords"), CALLS)
@pytest.mark.parametrize("spelled", [sys.intern, lambda name: "".join([*name])])
def test_args_are_the_given_fields_before_the_first_default(
    spelled: Callable[[str], str], positional_count: int, keywords: tuple[str, ...]
) -> None:
    given = {name: f"{name} given" for name in (*FIELD_NAMES[:positional_count], *keywords)}
    error = ThreeFields(
        *(given[name] for name in FIELD_NAMES[:positional_count]),
        **{spelled(name): given[name] for name in keywords},
    )

    assert error.args == leading(FIELD_NAMES, given)


@pytest.mark.parametrize("carried_count", range(len(FIELD_NAMES) + 1))
@pytest.mark.parametrize(
    "keywords",
    [keywords for positional_count, keywords in CALLS if positional_count == 0 and keywords],
)
def test_replaced_args_are_the_carried_and_changed_fields_before_the_first_default(
    keywords: tuple[str, ...], carried_count: int
) -> None:
    carried = {name: f"{name} carried" for name in FIELD_NAMES[:carried_count]}
    changed = {name: f"{name} changed" for name in keywords}

    assert replace(ThreeFields(*carried.values()), **changed).args == leading(
        FIELD_NAMES, carried | changed
    )


@pytest.mark.skipif(sys.version_info < (3, 11), reason="ExceptionGroup arrives in 3.11")
@pytest.mark.parametrize("keywords", list(permutations(("second", "third"))))
def test_args_of_a_group_without_member_fields_are_its_given_fields(keywords: tuple[str, ...]) -> None:
    class Grouped(ExceptionGroup, Struct):
        first: object
        second: object
        third: object = "third default"

    members = [ValueError()]

    assert Grouped("message", members).args == ("message", members)
    assert Grouped("message", **{name: name for name in keywords}).args == ("message", "second", "third")


def in_order(names: tuple[str, ...]) -> tuple[str, ...]:
    return names


def backwards(names: tuple[str, ...]) -> tuple[str, ...]:
    return names[::-1]


def with_the_last_two_swapped(names: tuple[str, ...]) -> tuple[str, ...]:
    return (*names[:-2], *names[:-3:-1])


MANY_FIELDS_CALLS = [
    (field_count, positional_count, missing)
    for field_count in (63, 64, 65, 127, 128, 129, 200)
    for positional_count in (0, 1, 70)
    for missing in (None, 0, 1, 62, 63, 64, 65, 126, 127, 128, 199)
    if positional_count < field_count and (missing is None or positional_count <= missing < field_count)
]


@pytest.mark.parametrize(("field_count", "positional_count", "missing"), MANY_FIELDS_CALLS)
@pytest.mark.parametrize("ordered", [in_order, backwards, with_the_last_two_swapped])
@pytest.mark.parametrize("spelled", [sys.intern, lambda name: "".join([*name])])
def test_args_of_many_fields_are_the_given_fields_before_the_first_default(
    spelled: Callable[[str], str],
    ordered: Callable[[tuple[str, ...]], tuple[str, ...]],
    field_count: int,
    positional_count: int,
    missing: int | None,
) -> None:
    names = tuple(f"field_{index}" for index in range(field_count))
    many_fields = type(Struct)(
        "ManyFields",
        (Exception, Struct),
        {"__annotations__": dict.fromkeys(names, object), **dict.fromkeys(names, "default")},
    )
    keywords = tuple(
        name for index, name in enumerate(names) if index >= positional_count and index != missing
    )
    given = {name: name for name in (*names[:positional_count], *keywords)}

    assert many_fields(
        *names[:positional_count], **{spelled(name): name for name in ordered(keywords)}
    ).args == leading(names, given)


if sys.version_info >= (3, 11):
    from builtins import ExceptionGroup

    class EG(ExceptionGroup, Struct, frozen=False):
        x: int = 0


@pytest.mark.skipif(sys.version_info < (3, 11), reason="ExceptionGroup exists from 3.11")
def test_an_exception_group_struct_constructs_through_the_alloc_fallback():
    """The call shape BaseExceptionGroup.__new__ rejects falls back to the
    allocation with an empty group body: the fields bind, str() and the
    group operations see an empty group."""

    error = EG("boom")

    assert error.x == "boom"
    assert error.args == ("boom",)
    assert str(error) == "boom (0 sub-exception)"


@pytest.mark.skipif(sys.version_info < (3, 11), reason="ExceptionGroup exists from 3.11")
def test_the_fallback_group_message_mirrors_the_supplied_value():
    assert str(EG(5)) == "5 (0 sub-exception)"
    assert str(EG(x=5)) == "5 (0 sub-exception)"


@pytest.mark.skipif(sys.version_info < (3, 11), reason="ExceptionGroup exists from 3.11")
@pytest.mark.parametrize(("positional_count", "keywords"), CALLS)
def test_a_group_without_a_message_field_takes_its_message_from_the_first_of_its_args(
    positional_count: int, keywords: tuple[str, ...]
) -> None:
    class Grouped(ExceptionGroup, Struct):
        first: object = "first default"
        second: object = "second default"
        third: object = "third default"

    values = {"first": "first given", "second": [ValueError()], "third": "third given"}
    given = {name: values[name] for name in (*FIELD_NAMES[:positional_count], *keywords)}
    message = given.get("first", "")
    group = Grouped(
        *(given[name] for name in FIELD_NAMES[:positional_count]),
        **{name: given[name] for name in keywords},
    )

    assert group.message == message
    assert group.args == leading(FIELD_NAMES, given)
    assert from_mapping(Grouped, given).message == message


@pytest.mark.skipif(sys.version_info < (3, 11), reason="ExceptionGroup exists from 3.11")
def test_a_group_with_only_a_later_members_field_keeps_its_message_from_the_position() -> None:
    members = [ValueError()]

    assert PrefixedExceptions(members).message == str(members)
    assert PrefixedExceptions(exceptions=members).message == ""
    assert PrefixedExceptions(exceptions=members, flag=True).message == "True"


if sys.version_info >= (3, 11):
    class HookEG(ExceptionGroup, Struct, frozen=False):
        x: int = 0

        def __post_init__(self) -> None:
            repr(self)


@pytest.mark.skipif(sys.version_info < (3, 11), reason="ExceptionGroup exists from 3.11")
def test_the_fallback_arm_writes_args_before_the_hook():
    error = HookEG(1)

    assert error.x == 1
    assert error.args == (1,)


if sys.version_info >= (3, 11):
    from builtins import ExceptionGroup

    class EG2(ExceptionGroup, Struct, frozen=False):
        message: str
        exceptions: list


@pytest.mark.skipif(sys.version_info < (3, 11), reason="ExceptionGroup exists from 3.11")
def test_an_exception_group_struct_constructs_through_the_family_new():
    error = EG2("boom", [ValueError()])

    assert error.message == "boom"
    assert len(error.exceptions) == 1
    assert isinstance(error.exceptions[0], ValueError)


class Members:
    def __init__(self, *items: BaseException) -> None:
        self.items = items

    def __len__(self) -> int:
        return len(self.items)

    def __getitem__(self, index: int) -> BaseException:
        return self.items[index]

    def __repr__(self) -> str:
        return f"Members{self.items!r}"


def members_list(*items: BaseException) -> list[BaseException]:
    return list(items)


def members_tuple(*items: BaseException) -> tuple[BaseException, ...]:
    return items


if sys.version_info >= (3, 11):
    class PlainMembersGroup(ExceptionGroup):
        pass

    class MembersGroup(ExceptionGroup, Struct, frozen=False):
        message: str
        exceptions: object


def built_positionally(members: object) -> BaseException:
    return MembersGroup("m", members)


def built_by_keyword(members: object) -> BaseException:
    return MembersGroup(message="m", exceptions=members)


@pytest.mark.skipif(sys.version_info < (3, 11), reason="ExceptionGroup exists from 3.11")
@pytest.mark.parametrize("build", [built_positionally, built_by_keyword])
@pytest.mark.parametrize("make_members", [members_list, members_tuple, Members])
@pytest.mark.parametrize("duplicate", [copy.copy, copy.deepcopy])
def test_a_group_copy_reprs_as_its_source_and_the_source_as_a_plain_group(build, make_members, duplicate):
    error = build(make_members(ValueError("x")))
    plain = PlainMembersGroup("m", make_members(ValueError("x")))

    assert repr(duplicate(error)) == repr(error)
    assert repr(error).removeprefix("MembersGroup") == repr(plain).removeprefix("PlainMembersGroup")


class Unrepresentable(ValueError):
    def __repr__(self) -> str:
        raise LookupError("no repr")


class Relabeled(ValueError):
    def __deepcopy__(self, memo: dict) -> BaseException:
        return ValueError("copied")


def raised_by(attempt):
    try:
        attempt()
    except LookupError as error:
        return type(error)

    return None


@pytest.mark.skipif(sys.version_info < (3, 11), reason="ExceptionGroup exists from 3.11")
@pytest.mark.parametrize("build", [built_positionally, built_by_keyword])
@pytest.mark.parametrize("make_members", [members_list, members_tuple, Members])
def test_a_replaced_group_keeps_its_new_members_as_given(build, make_members):
    replaced = replace(build(make_members(ValueError("x"))), exceptions=make_members(ValueError("y")))
    plain = PlainMembersGroup("m", make_members(ValueError("y")))

    assert type(replaced.args[1]) is type(plain.args[1])
    assert repr(replaced).removeprefix("MembersGroup") == repr(plain).removeprefix("PlainMembersGroup")


@pytest.mark.skipif(sys.version_info < (3, 11), reason="ExceptionGroup exists from 3.11")
@pytest.mark.parametrize("build", [built_positionally, built_by_keyword])
@pytest.mark.parametrize("make_members", [members_list, members_tuple, Members])
def test_a_member_whose_repr_raises_fails_where_it_fails_a_plain_group(build, make_members):
    assert raised_by(lambda: build(make_members(Unrepresentable()))) is raised_by(
        lambda: PlainMembersGroup("m", make_members(Unrepresentable()))
    )
    assert raised_by(lambda: repr(build(make_members(Unrepresentable())))) is LookupError
    assert raised_by(lambda: repr(PlainMembersGroup("m", make_members(Unrepresentable())))) is LookupError


@pytest.mark.skipif(sys.version_info < (3, 11), reason="ExceptionGroup exists from 3.11")
@pytest.mark.parametrize("make_members", [members_list, members_tuple])
def test_a_non_exception_member_is_refused_before_any_member_is_repred(make_members):
    with pytest.raises(ValueError, match="Item 1 of second argument"):
        built_by_keyword(make_members(Unrepresentable(), 5))


@pytest.mark.skipif(sys.version_info < (3, 11), reason="ExceptionGroup exists from 3.11")
@pytest.mark.parametrize("build", [built_positionally, built_by_keyword])
@pytest.mark.parametrize("make_members", [members_list, members_tuple, Members])
def test_a_deep_copied_group_reprs_its_copied_members(build, make_members):
    error = copy.deepcopy(build(make_members(Relabeled("source"))))
    plain = copy.deepcopy(PlainMembersGroup("m", make_members(Relabeled("source"))))

    assert repr(error).removeprefix("MembersGroup") == repr(plain).removeprefix("PlainMembersGroup")


class KwNew(Exception, Struct, frozen=False):
    x: int = 0

    def __new__(cls, *args, **kwargs):
        instance = super().__new__(cls, *args, **kwargs)
        instance.seen = kwargs
        return instance


def test_the_family_new_receives_the_call_keywords():
    error = KwNew(x=1)

    assert error.seen == {"x": 1}
    assert error.x == 1


NEW_ARGUMENTS: dict[type[BaseException], tuple[object, ...]] = {
    Exception: (),
    ValueError: (),
    **({ExceptionGroup: ("message", [ValueError()])} if sys.version_info >= (3, 11) else {}),
}


@pytest.mark.parametrize(("exception", "arguments"), NEW_ARGUMENTS.items())
def test_a_base_with_a_new_of_its_own_receives_the_call_keywords(
    exception: type[BaseException], arguments: tuple[object, ...]
) -> None:
    received: list[dict[str, object]] = []

    class Receiving(exception):  # type: ignore[misc,valid-type]
        def __new__(cls, *args: object, **keywords: object) -> object:
            received.append(keywords)

            return super().__new__(cls, *arguments)

    class Built(Receiving, Struct):
        first: int
        second: int

    built = Built(second=2, first=1)

    assert received == [{"first": 1, "second": 2}]
    assert (built.first, built.second) == (1, 2)


@pytest.mark.parametrize("exception", NEW_ARGUMENTS)
def test_the_keywords_are_hashed_only_for_a_base_with_a_new_of_its_own(
    exception: type[BaseException],
) -> None:
    hashed: list[str] = []

    class RecordsItsHash(str):
        def __hash__(self) -> int:
            hashed.append(str(self))

            return str.__hash__(self)

    class Built(exception, Struct):  # type: ignore[misc,valid-type]
        first: int
        second: int

    row = {RecordsItsHash("first"): 1, RecordsItsHash("second"): 2}
    hashed.clear()
    built = Built(**row)

    assert hashed == ([] if exception in (Exception, ValueError) else ["first", "second"])
    assert (built.first, built.second) == (1, 2)


def test_copy_arms_carry_the_family_members():
    import copy

    file_error = FileError(2, "msg")
    syntax_error = SE("hello")
    decode_error = UDE("ascii", b"x", 0, 1, "why")

    for copier in (copy.copy, copy.deepcopy):
        assert copier(file_error).errno == 2
        assert copier(file_error).strerror == "msg"
        assert copier(syntax_error).msg == "hello"
        assert copier(decode_error).encoding == "ascii"


@pytest.mark.parametrize(("copier", "shares_items"), [(copy.copy, True), (copy.deepcopy, False)])
def test_a_family_copy_rebuilds_its_attributes_from_shared_or_detached_args(copier, shares_items):
    error = replace(FileError([2], "msg"), code=7)
    copied = copier(error)

    assert (copied.errno, copied.args, copied.code) == ([2], ([2], "msg"), 7)
    assert (copied.errno is error.errno) is shares_items
    assert (copied.args[0] is error.args[0]) is shares_items


@pytest.mark.parametrize("copier", [copy.copy, copy.deepcopy])
def test_a_family_copy_without_args_carries_its_fields_and_an_empty_payload(copier):
    copied = copier(replace(FileError(), code=7))

    assert (copied.args, copied.errno, copied.code) == ((), None, 7)


class FieldlessFileError(OSError, Struct, frozen=False):
    pass


@pytest.mark.parametrize("copier", [copy.copy, copy.deepcopy, replace])
def test_a_copy_of_a_family_struct_without_fields_is_built_by_the_family_init(
    copier: Callable[[FieldlessFileError], FieldlessFileError],
) -> None:
    error = FieldlessFileError(2, "missing")
    copied = copier(error)

    assert copied is not error
    assert (copied.errno, copied.strerror, copied.args) == (2, "missing", (2, "missing"))


@pytest.mark.skipif(sys.version_info < (3, 11), reason="ExceptionGroup exists from 3.11")
@pytest.mark.parametrize("copier", [copy.copy, copy.deepcopy])
def test_a_group_copy_without_args_carries_its_fields_and_an_empty_group(copier):
    group = EG()
    group.x = 5
    copied = copier(group)

    assert (copied.args, copied.x, copied.message, copied.exceptions, str(copied)) == (
        (),
        5,
        "",
        (),
        " (0 sub-exception)",
    )


def test_replace_and_from_mapping_run_on_family_owned_structs():
    import salix

    assert salix.replace(FileError(2, "msg"), code=9).code == 9
    assert salix.replace(SE("hello"), detail="d").detail == "d"
    assert salix.from_mapping(FileError, {"code": 9}).code == 9


class FieldNamedAuthor(Exception, Struct, frozen=False):
    msg: str

    def __init__(self, msg):
        self.msg = msg


def test_replace_on_a_field_named_author_parameter_binds_once():
    import salix

    assert salix.replace(FieldNamedAuthor("a"), msg="b").msg == "b"


if sys.version_info >= (3, 11):
    class NewMixin:
        def __new__(cls, *args, **kwargs):
            return super().__new__(cls)

    class EGX(ExceptionGroup, NewMixin, Struct, frozen=False):
        x: int = 0


@pytest.mark.skipif(sys.version_info < (3, 11), reason="ExceptionGroup exists from 3.11")
def test_a_new_defining_mixin_does_not_disable_the_group_fallback():
    error = EGX("boom")

    assert error.x == "boom"
    assert str(error) == "boom (0 sub-exception)"


@pytest.mark.skipif(sys.version_info < (3, 11), reason="ExceptionGroup exists from 3.11")
def test_group_copy_arms_carry_the_members():
    import copy

    import salix

    error = EG("boom")

    assert str(copy.copy(error)) == "boom (0 sub-exception)"
    assert str(copy.deepcopy(error)) == "boom (0 sub-exception)"
    assert str(salix.replace(error, x=2)) == "boom (0 sub-exception)"
    assert str(salix.from_mapping(EG, {"x": 2})) == "2 (0 sub-exception)"


class BodyNew(Struct, frozen=False):
    a: int
    b: int = 5

    def __new__(cls, *args, **kwargs):
        return super().__new__(cls)

    def __init__(self, a):
        self.a = a


def test_a_body_new_keeps_the_defaults_and_the_required_validation():
    instance = BodyNew(1)

    assert instance.a == 1
    assert instance.b == 5

    with pytest.raises(TypeError):
        BodyNew()


class Uninstantiable(Exception, Struct, frozen=False):
    x: int = 0
    __new__ = None


def test_a_none_new_is_the_cannot_create_refusal():
    with pytest.raises(TypeError, match="cannot create"):
        Uninstantiable(1)


class MutableFileError(OSError, Struct, frozen=False):
    code: int = 0

    def __new__(cls, *args: object) -> object:
        return super().__new__(cls, *args)


def test_copy_arms_keep_family_field_mutations():
    import copy

    import salix

    error = MutableFileError(2, "msg")
    error.code = 9

    assert copy.copy(error).code == 9
    assert copy.deepcopy(error).code == 9
    assert salix.replace(error).code == 9
    assert salix.replace(error, code=5).code == 5


class SubclassBase(Struct, frozen=False):
    a: int
    b: int = 5

    def __init__(self, a):
        self.a = a


class SubclassNew(SubclassBase):
    def __new__(cls, *args, **kwargs):
        return super().__new__(cls)


class SubclassInit(SubclassNew):
    def __init__(self, a):
        self.a = a


class SubclassPlain(SubclassNew):
    pass


def test_subclasses_of_own_init_structs_construct():
    assert SubclassNew(1).b == 5
    assert SubclassInit(1).a == 1
    assert SubclassPlain(1).a == 1


@pytest.mark.skipif(sys.version_info < (3, 11), reason="ExceptionGroup exists from 3.11")
def test_from_mapping_carries_the_group_body():
    import salix

    error = salix.from_mapping(EG2, {"message": "m", "exceptions": [ValueError("q")]})

    assert len(error.exceptions) == 1
    assert str(error) == "m (1 sub-exception)"


class FrozenNoneNew(Exception, Struct, frozen=True):
    __new__ = None


def test_a_frozen_none_new_struct_defines_but_does_not_construct():
    assert FrozenNoneNew.__name__ == "FrozenNoneNew"

    with pytest.raises(TypeError, match="cannot create"):
        FrozenNoneNew()


class PlainNoneNew(Struct):
    x: int = 0
    __new__ = None


def test_a_plain_none_new_struct_refuses_construction():
    with pytest.raises(TypeError, match="cannot create"):
        PlainNoneNew(5)


@pytest.mark.skipif(sys.version_info < (3, 11), reason="ExceptionGroup exists from 3.11")
def test_from_mapping_refuses_a_non_sequence_group_body():
    import salix

    with pytest.raises(TypeError):
        salix.from_mapping(EG2, {"message": "m", "exceptions": 5})


@pytest.mark.skipif(sys.version_info < (3, 11), reason="ExceptionGroup exists from 3.11")
def test_keyword_construction_carries_the_group_body():
    error = EG2(message="m", exceptions=[ValueError("q")])

    assert len(error.exceptions) == 1
    assert str(error) == "m (1 sub-exception)"


if sys.version_info >= (3, 11):
    class OwnInitGroup(ExceptionGroup, Struct, frozen=False):
        message: str
        exceptions: list

        def __init__(self, message, exceptions):
            self.message = message
            self.exceptions = exceptions

    class ReversedGroup(ExceptionGroup, Struct, frozen=False):
        exceptions: list
        message: str

    class ExceptionsOnly(ExceptionGroup, Struct, frozen=False):
        exceptions: list

    class PrefixedExceptions(ExceptionGroup, Struct, frozen=False):
        flag: bool = False
        exceptions: list = ()

    class PrefixedMessage(ExceptionGroup, Struct, frozen=False):
        flag: bool = False
        message: str = ""

    class ExceptionsFirst(ExceptionGroup, Struct, frozen=False):
        exceptions: list = ()
        note: str = ""


@pytest.mark.skipif(sys.version_info < (3, 11), reason="ExceptionGroup exists from 3.11")
def test_replace_runs_on_an_own_init_group_struct():
    import salix

    replaced = salix.replace(OwnInitGroup("m", [ValueError()]), message="n")

    assert replaced.message == "n"
    assert str(replaced) == "m (1 sub-exception)"


def test_a_from_mapping_built_family_struct_copies_without_fabricated_members():
    import copy

    import salix

    error = salix.from_mapping(FileError, {"code": 9})

    assert error.args == ()
    assert copy.copy(error).errno is None
    assert copy.deepcopy(error).errno is None
    assert salix.replace(error, code=5).errno is None


def test_a_replaced_from_mapping_built_family_struct_formats_and_pickles():
    import pickle

    import salix

    error = salix.from_mapping(FileError, {"code": 9})
    replaced = salix.replace(error, code=5)

    assert replaced.errno is None
    assert replaced.args == ()
    assert str(replaced) == str(error)
    assert repr(replaced) == repr(error)
    assert pickle.loads(pickle.dumps(replaced)).errno is None

    assert pickle.loads(pickle.dumps(replaced)).code == 0


@pytest.mark.skipif(sys.version_info < (3, 11), reason="ExceptionGroup exists from 3.11")
def test_keyword_construction_validates_the_group_body():
    for body in (["hello"], "xyz"):
        with pytest.raises(ValueError, match="Item 0 of second argument"):
            EG2(message="m", exceptions=body)


@pytest.mark.skipif(sys.version_info < (3, 11), reason="ExceptionGroup exists from 3.11")
def test_from_mapping_validates_the_group_body():
    import salix

    with pytest.raises(ValueError, match="Item 0 of second argument"):
        salix.from_mapping(EG2, {"message": "m", "exceptions": ["hello"]})


@pytest.mark.skipif(sys.version_info < (3, 11), reason="ExceptionGroup exists from 3.11")
def test_replace_changes_the_raised_group_body():
    import salix

    for group in (EG2("m", [ValueError("q")]), OwnInitGroup("m", [ValueError("q")])):
        replaced = salix.replace(group, exceptions=[ValueError("z")])

        assert str(replaced) == "m (1 sub-exception)"
        assert replaced.subgroup(ValueError).exceptions[0].args == ("z",)

        try:
            raise replaced
        except ExceptionGroup as caught:
            assert caught.exceptions[0].args == ("z",)


@pytest.mark.skipif(sys.version_info < (3, 11), reason="ExceptionGroup exists from 3.11")
def test_the_group_message_comes_from_the_bound_field_not_the_call_order():
    error = EG2(exceptions=[ValueError("q")], message="m")

    assert error.message == "m"
    assert str(error) == "m (1 sub-exception)"


@pytest.mark.skipif(sys.version_info < (3, 11), reason="ExceptionGroup exists from 3.11")
def test_field_built_group_constructions_do_not_leak_the_message_or_body():
    body = (ValueError(),)
    baseline_message = sys.getrefcount("m")
    baseline_body = sys.getrefcount(body)

    for _ in range(200):
        EG2(message="m", exceptions=body)

    assert sys.getrefcount("m") - baseline_message < 10
    assert sys.getrefcount(body) - baseline_body < 10


@pytest.mark.skipif(sys.version_info < (3, 11), reason="ExceptionGroup exists from 3.11")
def test_from_mapping_builds_an_own_init_group_struct():
    import salix

    error = salix.from_mapping(OwnInitGroup, {"message": "m", "exceptions": [ValueError("q")]})

    assert error.message == "m"
    assert str(error) == "m (1 sub-exception)"


@pytest.mark.skipif(sys.version_info < (3, 11), reason="ExceptionGroup exists from 3.11")
def test_replace_rebuilds_a_group_whose_args_were_cleared():
    import salix

    group = OwnInitGroup("m", [ValueError("q")])
    group.args = ()
    replaced = salix.replace(group, exceptions=[ValueError("z")])

    assert str(replaced) == "m (1 sub-exception)"
    assert replaced.subgroup(ValueError).exceptions[0].args == ("z",)


@pytest.mark.skipif(sys.version_info < (3, 11), reason="ExceptionGroup exists from 3.11")
def test_a_message_only_replace_keeps_the_payload_with_the_members():
    import salix

    replaced = salix.replace(EG2("m", (ValueError("q"),)), message="n")

    assert str(replaced) == "m (1 sub-exception)"
    assert replaced.args[0] == "m"
    assert len(replaced.args[1]) == 1
    assert replaced.args[1][0].args == ("q",)


@pytest.mark.skipif(sys.version_info < (3, 11), reason="ExceptionGroup exists from 3.11")
def test_from_mapping_runs_the_own_init_groups_author_init():
    import salix

    class ValidatingGroup(ExceptionGroup, Struct, frozen=False):
        message: str
        exceptions: list

        def __init__(self, message, exceptions):
            if message.startswith("bad"):
                raise TypeError("rejected message")
            self.message = message
            self.exceptions = exceptions

    error = salix.from_mapping(ValidatingGroup, {"message": "ok", "exceptions": [ValueError()]})

    assert error.message == "ok"
    assert str(error) == "ok (1 sub-exception)"

    with pytest.raises(TypeError, match="rejected message"):
        salix.from_mapping(ValidatingGroup, {"message": "bad", "exceptions": [ValueError()]})


@pytest.mark.skipif(sys.version_info < (3, 11), reason="ExceptionGroup exists from 3.11")
def test_an_unbound_message_field_is_not_a_null_message():
    import salix

    class LazyInitGroup(ExceptionGroup, Struct, frozen=False):
        message: str
        exceptions: list

        def __init__(self, message, exceptions):
            self.exceptions = exceptions

    group = LazyInitGroup("m", [ValueError("q")])
    replaced = salix.replace(group, exceptions=[ValueError("z")])

    assert str(replaced) == " (1 sub-exception)"


@pytest.mark.skipif(sys.version_info < (3, 11), reason="ExceptionGroup exists from 3.11")
def test_group_args_are_the_members_whatever_the_field_order():
    import pickle

    group = ReversedGroup(message="m", exceptions=[ValueError("q")])

    assert str(group) == "m (1 sub-exception)"
    assert group.args[0] == "m"
    assert len(group.args[1]) == 1
    assert group.args[1][0].args == ("q",)

    positional = ReversedGroup("p", [ValueError("r")])

    assert positional.message == "p"
    assert len(positional.exceptions) == 1
    assert positional.exceptions[0].args == ("r",)

    restored = pickle.loads(pickle.dumps(group))

    assert restored.message == "m"
    assert str(restored) == "m (1 sub-exception)"


@pytest.mark.skipif(sys.version_info < (3, 11), reason="ExceptionGroup exists from 3.11")
def test_a_group_whose_args_hold_only_its_members_reprs_them():
    group = ExceptionsOnly(exceptions=[ValueError("x")])

    assert len(group.args) == 1
    assert "[ValueError('x')]" in repr(group)


@pytest.mark.skipif(sys.version_info < (3, 11), reason="ExceptionGroup exists from 3.11")
def test_a_one_field_group_struct_pickles_round_trip():
    import pickle

    restored = pickle.loads(pickle.dumps(EG("boom")))

    assert restored.x == "boom"


@pytest.mark.skipif(sys.version_info < (3, 11), reason="ExceptionGroup exists from 3.11")
def test_replace_replays_the_source_payload_not_the_changes():
    import salix

    class ValidatingOwnInitGroup(ExceptionGroup, Struct, frozen=False):
        message: str
        exceptions: list

        def __init__(self, message, exceptions):
            if message.startswith("bad"):
                raise TypeError("rejected message")
            self.message = message
            self.exceptions = exceptions

    group = ValidatingOwnInitGroup("ok", [ValueError()])
    replaced = salix.replace(group, message="bad")

    assert replaced.message == "bad"
    assert str(replaced) == "ok (1 sub-exception)"


@pytest.mark.skipif(sys.version_info < (3, 11), reason="ExceptionGroup exists from 3.11")
def test_from_mapping_skips_post_init_for_an_own_init_group_struct():
    import salix

    calls = []

    class LoggingGroup(ExceptionGroup, Struct, frozen=False):
        message: str
        exceptions: list

        def __init__(self, message, exceptions):
            calls.append("init")
            self.message = message
            self.exceptions = exceptions

        def __post_init__(self):
            calls.append("post_init")

    salix.from_mapping(LoggingGroup, {"message": "m", "exceptions": [ValueError()]})

    assert calls == ["init"]


@pytest.mark.skipif(sys.version_info < (3, 11), reason="ExceptionGroup exists from 3.11")
def test_replace_of_a_memberless_own_init_group_writes_args():
    import copy

    import salix

    class PlainGroup(ExceptionGroup, Struct, frozen=False):
        x: int = 0

        def __init__(self, x):
            self.x = x

    group = salix.from_mapping(PlainGroup, {"x": 5})
    replaced = salix.replace(group, x=9)

    assert replaced.args == (5,)
    assert copy.copy(replaced).args == (5,)


@pytest.mark.skipif(sys.version_info < (3, 11), reason="ExceptionGroup exists from 3.11")
def test_an_exceptions_only_group_struct_pickles_round_trip():
    import pickle

    for group in (ExceptionsOnly([ValueError("q")]), PrefixedExceptions(exceptions=[ValueError("q")])):
        restored = pickle.loads(pickle.dumps(group))

        assert len(restored.exceptions) == 1
        assert restored.exceptions[0].args == ("q",)


@pytest.mark.skipif(sys.version_info < (3, 11), reason="ExceptionGroup exists from 3.11")
def test_a_two_positional_exceptions_only_construction_binds_by_declaration():
    import pickle

    group = PrefixedExceptions("m", [ValueError("q")])

    assert group.flag == "m"
    assert len(group.exceptions) == 1
    assert group.exceptions[0].args == ("q",)
    assert str(group) == "m (1 sub-exception)"
    assert group.args[0] == "m"

    restored = pickle.loads(pickle.dumps(group))

    assert restored.flag == "m"
    assert len(restored.exceptions) == 1
    assert restored.exceptions[0].args == ("q",)
    assert str(restored) == "m (1 sub-exception)"


@pytest.mark.skipif(sys.version_info < (3, 11), reason="ExceptionGroup exists from 3.11")
def test_a_two_positional_exceptions_first_construction_binds_the_body():
    import pickle

    group = ExceptionsFirst("m", [ValueError("q")])

    assert len(group.exceptions) == 1
    assert group.exceptions[0].args == ("q",)
    assert group.note == ""
    assert str(group) == "m (1 sub-exception)"

    restored = pickle.loads(pickle.dumps(group))

    assert len(restored.exceptions) == 1
    assert restored.exceptions[0].args == ("q",)
    assert str(restored) == "m (1 sub-exception)"


SELF_REFERENCES = {
    "in_a_list": (lambda error: [error], lambda wrapped: wrapped[0]),
    "in_a_dict": (lambda error: {"key": error}, lambda wrapped: wrapped["key"]),
}


class PlainReachingError(OSError):
    path = None


class ReachingError(OSError, Struct, frozen=False):
    path: object = None

    def __new__(cls, *args: object) -> object:
        return super().__new__(cls, *args)


class ReachedFromTheCopy(NamedTuple):
    args_reach_the_copy: bool
    args_reach_the_original: bool
    args_reach_a_second_copy: bool
    second_copy_args_reach_the_second_copy: bool
    path_reaches_the_copy: bool
    path_reaches_the_second_copy: bool


def reached_from_a_deepcopy(error_class: type[OSError], shape: str) -> ReachedFromTheCopy:
    import copy

    wrap, unwrap = SELF_REFERENCES[shape]
    error = error_class(2, "missing")
    error.args = (wrap(error),)
    error.path = wrap(error)
    copied = copy.deepcopy(error)

    assert len(copied.args) == 1, f"the copy's args are {copied.args!r}"
    assert copied.path is not None, "the copy lost its path"

    reached = unwrap(copied.args[0])

    assert len(reached.args) == 1, f"the reached error's args are {reached.args!r}"

    return ReachedFromTheCopy(
        args_reach_the_copy=reached is copied,
        args_reach_the_original=reached is error,
        args_reach_a_second_copy=(
            type(reached) is error_class and reached is not copied and reached is not error
        ),
        second_copy_args_reach_the_second_copy=unwrap(reached.args[0]) is reached,
        path_reaches_the_copy=unwrap(copied.path) is copied,
        path_reaches_the_second_copy=unwrap(copied.path) is reached,
    )


@pytest.mark.parametrize("error_class", [PlainReachingError, ReachingError])
def test_a_family_payload_that_is_itself_raises_recursion_error_as_the_stdlib_does(
    error_class: type[OSError],
):
    import copy

    error = error_class(2, "missing")
    error.args = (error,)

    with pytest.raises(RecursionError):
        copy.deepcopy(error)


@pytest.mark.parametrize("shape", SELF_REFERENCES)
def test_a_family_payload_that_reaches_itself_deepcopies_as_the_stdlib_copies_a_plain_one(shape: str):
    expected = reached_from_a_deepcopy(PlainReachingError, shape)

    assert expected.args_reach_a_second_copy
    assert reached_from_a_deepcopy(ReachingError, shape) == expected


class FormatsEveryExceptionInTheMemo:
    def __init__(self) -> None:
        self.seen: list[BaseException] = []

    def __deepcopy__(self, memo: dict) -> "FormatsEveryExceptionInTheMemo":
        copied = FormatsEveryExceptionInTheMemo()
        copied.seen = [value for value in list(memo.values()) if isinstance(value, BaseException)]

        for seen in copied.seen:
            str(seen)
            repr(seen)

        return copied


class HookedPlainError(Exception, Struct, frozen=False):
    hook: object = None


class HookedFileError(OSError, Struct, frozen=False):
    hook: object = None

    def __new__(cls, *args: object) -> object:
        return super().__new__(cls, *args)


def a_hooked_plain_error() -> BaseException:
    error = HookedPlainError()
    error.args = ("boom", 2)
    error.hook = FormatsEveryExceptionInTheMemo()

    return error


def a_hooked_file_error_without_args() -> BaseException:
    error = HookedFileError()
    error.hook = FormatsEveryExceptionInTheMemo()

    return error


def a_hooked_file_error_with_args() -> BaseException:
    error = HookedFileError(2, "missing")
    error.hook = FormatsEveryExceptionInTheMemo()

    return error


def a_hooked_group() -> BaseException:
    from builtins import ExceptionGroup

    class HookedGroup(ExceptionGroup, Struct, frozen=False):
        exceptions: list = ()
        hook: object = None

    group = HookedGroup("m", [ValueError("x")])
    group.hook = FormatsEveryExceptionInTheMemo()

    return group


@pytest.mark.parametrize(
    "make_error",
    [
        a_hooked_plain_error,
        a_hooked_file_error_without_args,
        a_hooked_file_error_with_args,
        pytest.param(
            a_hooked_group,
            marks=pytest.mark.skipif(sys.version_info < (3, 11), reason="ExceptionGroup exists from 3.11"),
        ),
    ],
)
def test_a_deepcopy_hook_can_format_the_copy_it_finds_in_the_memo(make_error):
    import copy

    error = make_error()
    copied = copy.deepcopy(error)

    assert copied.hook is not error.hook
    assert any(seen is copied for seen in copied.hook.seen)
    assert repr(copied.args) == repr(error.args)
    assert str(copied) == str(error)


@pytest.mark.skipif(sys.version_info < (3, 11), reason="ExceptionGroup exists from 3.11")
def test_a_group_member_hook_can_format_the_group_copy_it_finds_in_the_memo():
    import copy
    from builtins import ExceptionGroup

    class Group(ExceptionGroup, Struct, frozen=False):
        exceptions: list = ()
        hook: object = None

    member = HookedPlainError()
    member.hook = FormatsEveryExceptionInTheMemo()
    group = Group("m", [member])
    copied = copy.deepcopy(group)

    assert str(copied) == "m (1 sub-exception)"
    assert any(seen is copied for seen in copied.exceptions[0].hook.seen)


def test_a_non_family_payload_that_is_itself_deepcopies_to_its_copy_where_the_stdlib_recurses():
    import copy

    class PlainSelfReferential(Exception):
        pass

    class SelfReferential(Exception, Struct, frozen=False):
        pass

    plain = PlainSelfReferential()
    plain.args = (plain,)

    with pytest.raises(RecursionError):
        copy.deepcopy(plain)

    error = SelfReferential()
    error.args = (error,)
    copied = copy.deepcopy(error)

    assert copied.args[0] is copied


def test_a_subclass_of_a_none_new_struct_refuses_every_entry_point():
    import salix

    class PA(Struct, frozen=False):
        x: int = 0
        __new__ = None

    class PB(PA):
        pass

    with pytest.raises(TypeError, match="cannot create"):
        PB(7)

    with pytest.raises(TypeError, match="cannot create"):
        salix.from_mapping(PA, {"x": 5})

    with pytest.raises(TypeError, match="cannot create"):
        salix.from_mapping(PB, {"x": 5})


def test_a_grandchild_of_a_none_new_struct_refuses_every_entry_point() -> None:
    import salix

    class PA(Struct, frozen=False):
        x: int = 0
        __new__ = None

    class PB(PA):
        pass

    class PC(PB):
        pass

    with pytest.raises(TypeError, match="cannot create"):
        PC(7)

    with pytest.raises(TypeError, match="cannot create"):
        salix.from_mapping(PC, {"x": 5})


def test_a_co_base_earlier_in_the_mro_decides_against_a_none_new_ancestor() -> None:
    class Constructing:
        def __new__(struct_type, *arguments: object, **keywords: object) -> object:
            return object.__new__(struct_type)

    class PlainRefusing:
        __new__ = None

    class PlainInheriting(PlainRefusing):
        pass

    class PlainInterleaved(Constructing, PlainInheriting):
        pass

    class Refusing(Struct, frozen=False):
        x: int = 0
        __new__ = None

    class Inheriting(Refusing):
        pass

    assert isinstance(PlainInterleaved(), PlainInterleaved)

    with pytest.raises(TypeError, match=r"Constructing\.__new__ cannot be used on a struct"):

        class Interleaved(Constructing, Inheriting):
            pass


def test_a_none_new_on_a_secondary_base_refuses() -> None:
    class Refusing:
        __new__ = None

    class PlainBase:
        pass

    class PlainSecondary(PlainBase, Refusing):
        pass

    class Plain(Struct, frozen=False):
        x: int = 0

    class Secondary(Plain, Refusing):
        pass

    with pytest.raises(TypeError):
        PlainSecondary()

    with pytest.raises(TypeError, match="cannot create"):
        Secondary(1)


def test_a_frozen_zero_field_subclass_of_a_none_new_struct_defines_and_refuses():
    class FrozenNoneNew(Exception, Struct, frozen=True):
        __new__ = None

    class FB(FrozenNoneNew):
        pass

    with pytest.raises(TypeError, match="cannot create"):
        FB()


def test_a_body_new_overrides_the_inherited_none_new_marker():
    class A(Struct):
        __new__ = None

    class B(A):
        def __new__(cls):
            return object.__new__(cls)

        def __init__(self):
            pass

    class C(B):
        pass

    with pytest.raises(TypeError, match="cannot create"):
        A()

    assert isinstance(B(), B)
    assert isinstance(C(), C)


@pytest.mark.skipif(sys.version_info < (3, 11), reason="ExceptionGroup exists from 3.11")
def test_from_mapping_refuses_a_none_new_own_init_group_struct():
    import salix

    class NoneNewGroup(ExceptionGroup, Struct, frozen=False):
        message: str
        exceptions: list
        __new__ = None

        def __init__(self, message, exceptions):
            self.message = message
            self.exceptions = exceptions

    with pytest.raises(TypeError, match="cannot create"):
        salix.from_mapping(NoneNewGroup, {"message": "m", "exceptions": [ValueError()]})


@pytest.mark.skipif(sys.version_info < (3, 11), reason="ExceptionGroup exists from 3.11")
def test_a_message_only_group_struct_with_a_leading_field_pickles_round_trip():
    import pickle

    group = PrefixedMessage(message="m")
    restored = pickle.loads(pickle.dumps(group))

    assert restored.message == "m"


@pytest.mark.skipif(sys.version_info < (3, 11), reason="ExceptionGroup exists from 3.11")
def test_a_group_with_required_fields_before_the_members_still_reports_them():
    class LedGroup(ExceptionGroup, Struct, frozen=False):
        x: int
        y: str
        message: str
        exceptions: list

    with pytest.raises(TypeError, match="missing required argument 'x'"):
        LedGroup("m", [ValueError()])


@pytest.mark.skipif(sys.version_info < (3, 11), reason="ExceptionGroup exists from 3.11")
def test_replace_refuses_an_author_new_returning_a_foreign_object():
    import salix

    class ForeignNewGroup(ExceptionGroup, Struct, frozen=False):
        message: str
        exceptions: list

        def __new__(cls, *a, **k):
            return 42

        def __init__(self, message, exceptions):
            self.message = message
            self.exceptions = exceptions

    group = salix.from_mapping(ForeignNewGroup, {"message": "m", "exceptions": [ValueError()]})

    with pytest.raises(TypeError, match="is not safe"):
        salix.replace(group, message="n")
