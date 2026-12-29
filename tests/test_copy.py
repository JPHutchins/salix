import copy
import sysconfig
import weakref

import pytest
from platforms import printed_by_a_fresh_interpreter, starts_a_subprocess

from salix import Struct


class Point(Struct):
    x: int
    y: str = "seven"


class Mutable(Struct, frozen=False):
    x: int


@pytest.fixture(params=["post_init", "init"])
def hooked(request):
    calls: list[int] = []

    if request.param == "post_init":

        class Hooked(Struct, frozen=False):
            x: int

            def __post_init__(self) -> None:
                calls.append(self.x)

    else:

        class Hooked(Struct, frozen=False):
            x: int

            def __init__(self, x: int) -> None:
                calls.append(x)
                self.x = x

    return Hooked, calls


class Shadowing(Struct):
    x: int

    def __copy__(self) -> "Shadowing":
        return Shadowing(self.x + 1000)


class Dicted:
    pass


class WithDict(Struct, Dicted, frozen=False):
    x: int


class Impostor(Struct.__mro__[1], list):
    pass


def test_copy_returns_a_distinct_equal_instance():
    point = Point(1, "two")
    copied = copy.copy(point)

    assert copied is not point
    assert copied == point
    assert type(copied) is Point


def test_copy_is_shallow():
    holder = ["shared"]
    instance = Mutable(holder)
    copied = copy.copy(instance)

    assert copied is not instance
    assert copied.x is holder


def test_an_unset_field_stays_unset_in_the_copy():
    instance = Mutable(1)
    del instance.x
    copied = copy.copy(instance)

    with pytest.raises(AttributeError):
        _ = copied.x
    assert "x=<unset>" in repr(copied)


def test_a_constructor_hook_does_not_run_on_the_copy(hooked):
    hooked_class, calls = hooked
    source = hooked_class(1)
    copied = copy.copy(source)

    assert copied == source
    assert calls == [1]


def test_a_body_copy_shadows_the_mixin_one():
    copied = copy.copy(Shadowing(1))

    assert copied == Shadowing(1001)


def test_a_mixin_subclass_that_is_not_a_struct_copies_like_its_other_base():
    instance = Impostor([1, 2])
    instance.extra = "world"
    copied = copy.copy(instance)

    assert type(copied) is Impostor
    assert copied == [1, 2]
    assert copied.extra == "world"


def test_the_instance_dict_is_copied_shallowly():
    instance = WithDict(1)
    instance.extra = "world"
    copied = copy.copy(instance)

    assert copied is not instance
    assert copied.x == 1
    assert copied.extra == "world"
    assert copied.__dict__ is not instance.__dict__
    assert copied.__dict__["extra"] is instance.__dict__["extra"]


def test_a_field_named_like_a_mixin_copy_method_is_refused_at_class_creation():
    with pytest.raises(TypeError, match="__copy__"):
        class Colliding(Struct):
            __copy__: int


def test_a_subclass_copies_every_inherited_field():
    class Point3D(Point):
        z: float = 3.0

    copied = copy.copy(Point3D(1, "two"))

    assert copied == Point3D(1, "two")
    assert copied.z == 3.0


def test_a_weakref_slot_is_not_carried_into_the_copy():
    class Weak(Struct, weakref=True):
        x: int

    instance = Weak(1)
    source_ref = weakref.ref(instance)
    copied = copy.copy(instance)
    copied_ref = weakref.ref(copied)

    assert copied == Weak(1)
    assert source_ref() is instance
    assert copied_ref() is copied


def test_a_co_base_copy_is_deferred_to():
    class HasCopy:
        def __copy__(self) -> "HasCopy":
            copied = HasCopy()
            copied.was_copied = True

            return copied

    class RealStruct(Struct, HasCopy, frozen=False):
        x: int

    copied = copy.copy(RealStruct(1))

    assert type(copied) is HasCopy
    assert copied.was_copied is True


def test_a_classmethod_co_base_copy_fails_like_copy_dot_py():
    class CM:
        @classmethod
        def __copy__(cls) -> str:
            return "cm-copy"

    class RealStruct(Struct, CM, frozen=False):
        x: int

    with pytest.raises(TypeError, match="positional"):
        copy.copy(RealStruct(1))


def test_a_two_argument_classmethod_co_base_copy_receives_the_leaf_class():
    class CM:
        @classmethod
        def __copy__(cls, x: int) -> str:  # noqa: PLE0302
            return f"got class {cls.__name__}"

    class RealStruct(Struct, CM, frozen=False):
        x: int

    class PlainCM(CM):
        pass

    assert copy.copy(PlainCM()) == "got class PlainCM"
    assert copy.copy(RealStruct(7)) == "got class RealStruct"


def test_a_property_co_base_copy_fails_like_copy_dot_py():
    class Prop:
        @property
        def __copy__(self) -> str:
            return "prop-copy"

    class RealStruct(Struct, Prop, frozen=False):
        x: int

    with pytest.raises(TypeError, match="property"):
        copy.copy(RealStruct(1))


def test_a_member_descriptor_co_base_copy_fails_like_copy_dot_py():
    class Slotted:
        __slots__ = ("__copy__",)

    class RealStruct(Struct, Slotted, frozen=False):
        x: int

    with pytest.raises(TypeError, match="member_descriptor"):
        copy.copy(RealStruct(1))


def test_a_dispatch_table_copier_is_honored_for_a_real_struct():
    def special_copy(instance):
        return (type(instance), (999, "seven"), None)

    copy.dispatch_table[Point] = special_copy

    try:
        copied = copy.copy(Point(1, "two"))

        assert copied == Point(999, "seven")
    finally:
        del copy.dispatch_table[Point]


def test_an_impostor_delegates_to_a_co_base_copy():
    class HasCopy:
        def __copy__(self) -> "HasCopy":
            copied = HasCopy()
            copied.was_copied = True

            return copied

    class ImpostorWithCopy(Struct.__mro__[1], list, HasCopy):
        pass

    copied = copy.copy(ImpostorWithCopy())

    assert type(copied) is HasCopy
    assert copied.was_copied is True


def test_an_impostor_with_reduce_ex_none_falls_back_to_reduce():
    class Special(Struct.__mro__[1], list):
        __reduce_ex__ = None

        def __reduce__(self):
            return (list, ([1, 2, 3],))

    copied = copy.copy(Special())

    assert type(copied) is list
    assert copied == [1, 2, 3]


def test_an_uncopyable_impostor_raises_copy_dot_error():
    class Uncopyable(Struct.__mro__[1], list):
        __reduce_ex__ = None
        __reduce__ = None

    with pytest.raises(copy.Error, match=r"un\(shallow\)copyable object of type <class '.*Uncopyable'>"):
        copy.copy(Uncopyable())


def test_a_falsy_reduce_ex_is_called_like_copy_dot_py():
    class FalsyReduceEx(Struct.__mro__[1], list):
        __reduce_ex__ = 0

        def __reduce__(self):
            return (list, ([7, 8],))

    with pytest.raises(TypeError):
        copy.copy(FalsyReduceEx())


def test_a_none_co_base_copy_is_treated_as_absent():
    class NoneCopy:
        __copy__ = None

    class RealStruct(Struct, NoneCopy, frozen=False):
        x: int

    copied = copy.copy(RealStruct(1))

    assert type(copied) is RealStruct
    assert copied.x == 1


def test_a_dispatch_table_copier_is_honored_for_an_impostor():
    def special_copy(instance):
        return (list, ([1, 2, 3],))

    copy.dispatch_table[Impostor] = special_copy

    try:
        copied = copy.copy(Impostor())

        assert type(copied) is list
        assert copied == [1, 2, 3]
    finally:
        del copy.dispatch_table[Impostor]


def test_a_non_struct_base_slot_is_carried_into_the_copy():
    class WithSlots:
        __slots__ = ("a",)

    class S(Struct, WithSlots, frozen=False):
        x: int

    instance = S(1)
    instance.a = "base-slot-value"
    copied = copy.copy(instance)

    assert copied is not instance
    assert copied.x == 1
    assert copied.a == "base-slot-value"

    bare = copy.copy(S(2))

    with pytest.raises(AttributeError):
        _ = bare.a


def test_a_self_reference_in_a_field_still_points_at_the_source():
    class Loop(Struct, frozen=False):
        other: object = None

    instance = Loop()
    instance.other = instance
    copied = copy.copy(instance)

    assert copied is not instance
    assert copied.other is instance


@starts_a_subprocess
@pytest.mark.parametrize(
    ("kept", "instance"),
    [("Point([1])", "kept"), ("Point", "kept([1])")],
    ids=["instance", "class"],
)
def test_the_salix_module_lives_exactly_as_long_as_a_struct_object_can_reach_it(kept: str, instance: str) -> None:
    assert printed_by_a_fresh_interpreter(f"""
        import copy, gc, sys, weakref
        import salix
        module = weakref.ref(sys.modules['salix'])
        class Point(salix.Struct):
            x: list
        kept = {kept}
        del Point
        for name in [name for name in sys.modules if name == 'salix' or name.startswith('salix.')]:
            del sys.modules[name]
        del salix
        gc.collect()
        alive_before_the_copies = module() is not None
        instance = {instance}
        copies = copy.copy(instance).x is instance.x and copy.deepcopy(instance).x == [1]
        gc.collect()
        alive_after_the_copies = module() is not None
        imported_again = 'salix' in sys.modules
        del instance, kept
        gc.collect()
        print(alive_before_the_copies, copies, alive_after_the_copies, imported_again, module() is None)
    """) == "True True True False True"


@starts_a_subprocess
def test_a_second_salix_module_copies_pickles_refuses_and_describes_fields_from_its_own_state() -> None:
    assert printed_by_a_fresh_interpreter("""
        import copy, gc, sys, weakref
        import salix

        def used(kind):
            class Derived(kind):
                pass

            instance = Derived()
            instance.__reduce_ex__(2)
            copy.copy(instance)
            copy.deepcopy(instance)
            try:
                instance.x = [2]
            except AttributeError as error:
                return type(error).__name__

        first_module = weakref.ref(sys.modules['salix'])

        class First(salix.Struct):
            x: list = salix.field(default=[1])

        for name in [name for name in sys.modules if name == 'salix' or name.startswith('salix.')]:
            del sys.modules[name]
        del salix
        gc.collect()
        print(used(First))

        import salix

        class Second(salix.Struct):
            x: list = salix.field(default=[1], kw_only=salix.MISSING)

        copy._deepcopy_dispatch = {**copy._deepcopy_dispatch, list: lambda value, memo: 'rebound'}
        salix.fields(First)
        print(Second().x, copy.deepcopy(Second([1])).x, salix.fields(Second)[0].default_factory is salix.MISSING)
        del First
        gc.collect()
        print(first_module() is None, used(Second))
    """).splitlines() == ["FrozenInstanceError", "rebound rebound True", "True FrozenInstanceError"]


@starts_a_subprocess
def test_each_salix_module_copies_defaults_with_the_deepcopy_it_found_itself() -> None:
    assert printed_by_a_fresh_interpreter("""
        import copy, gc, sys, weakref

        real = copy.deepcopy
        copy.deepcopy = lambda value, memo=None: [*real(value, memo), 'replaced']
        replaced = weakref.ref(copy.deepcopy)
        import salix

        class First(salix.Struct):
            value: list = [1]

        first_module = weakref.ref(sys.modules['salix'])
        copy.deepcopy = real

        for name in [name for name in sys.modules if name == 'salix' or name.startswith('salix.')]:
            del sys.modules[name]
        import salix

        class Second(salix.Struct):
            value: list = [1]

        print(First().value, Second().value)
        del First
        gc.collect()
        gc.collect()
        print(first_module(), replaced(), Second().value)
    """).splitlines() == ["[1, 'replaced', 'replaced'] [1]", "None None [1]"]


@pytest.mark.skipif(
    bool(sysconfig.get_config_var("Py_GIL_DISABLED")),
    reason="a free-threaded build loads salix only in the main interpreter",
)
@starts_a_subprocess
def test_a_default_is_copied_after_the_interpreter_that_copied_one_first_has_ended() -> None:
    assert printed_by_a_fresh_interpreter("""
        import sys

        if sys.version_info >= (3, 13):
            import _interpreters as interpreters

            first = interpreters.create('legacy')
            run = interpreters.exec
        else:
            import _xxsubinterpreters as interpreters

            first = interpreters.create(isolated=False)
            run = interpreters.run_string

        failure = run(first, f'''if True:
            import sys
            sys.path[:] = {sys.path!r}
            import salix

            class Holder(salix.Struct):
                value: list = [[1]]

            assert Holder().value == [[1]]
        ''')
        import salix

        class Plain:
            pass

        class Holder(salix.Struct):
            value: list = [Plain()]

        copied = Holder().value
        interpreters.destroy(first)
        print(failure, type(copied[0]).__name__, type(Holder().value[0]).__name__, Holder().value[0] is copied[0])
    """) == "None Plain Plain False"
