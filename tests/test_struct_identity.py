import collections.abc
import copy
import pickle
import sysconfig
import weakref
from typing import ClassVar, NoReturn

import pytest

import salix
from salix import FrozenInstanceError, Struct

MIXIN = Struct.__mro__[1]
META = type(Struct)


class Forwarding(META):
    def __new__(metacls, name, bases, namespace, **keywords):
        return super().__new__(metacls, name, bases, namespace, **keywords)


class Plain(META):
    def __new__(metacls, name, bases, namespace):
        return super().__new__(metacls, name, bases, namespace)


def WeakrefDefaulting(metatype: type) -> type:
    class Defaulting(metatype):
        def __new__(metacls, name, bases, namespace, *, weakref=False):
            return super().__new__(metacls, name, bases, namespace, weakref=weakref)

    return Defaulting


def NeedWeakref(metatype: type) -> type:
    class Requiring(metatype):
        def __new__(metacls, name, bases, namespace, *, weakref):
            return super().__new__(metacls, name, bases, namespace, weakref=weakref)

    return Requiring


def Caching(finished: dict[str, type]) -> type:
    class ReturnsFinished(META):
        def __new__(
            metacls,
            name: str,
            bases: tuple[type, ...],
            namespace: dict[str, object],
            **keywords: object,
        ) -> type:
            if name not in finished:
                finished[name] = super().__new__(metacls, name, bases, namespace, **keywords)

            return finished[name]

    return ReturnsFinished


def ReturnsFirst(held: list[type]) -> type:
    class Returning(META):
        def __new__(
            metacls,
            name: str,
            bases: tuple[type, ...],
            namespace: dict[str, object],
            **keywords: object,
        ) -> type:
            return held[0] if held else super().__new__(metacls, name, bases, namespace, **keywords)

    return Returning


def FrozenOnly(metatype: type) -> type:
    class Only(metatype):
        def __new__(metacls, name, bases, namespace, *, frozen=None):
            return super().__new__(metacls, name, bases, namespace, frozen=frozen)

    return Only


METADATA_NAMES = (
    "_struct_fields_",
    "_struct_defaults_",
    "_struct_annotations_",
    "_struct_metadata_",
    "__struct_fields__",
    "__struct_defaults__",
    "__struct_annotations__",
    "__struct_metadata__",
)


class ReturnsPublished(META):
    def __new__(
        metacls,
        name: str,
        bases: tuple[type, ...],
        namespace: dict[str, object],
        **keywords: object,
    ) -> type:
        return (
            Published if name == "Built" else super().__new__(metacls, name, bases, namespace, **keywords)
        )


class Published(Struct, metaclass=ReturnsPublished):
    x: int


class Point(Struct):
    x: int


class Ordered(Struct, order=True):
    x: int


@pytest.fixture
def impostor():
    """A mixin subclass. The co-base supplies the tp_new the mixin withholds,
    which is what makes one of these constructible at all.
    """

    return type("Impostor", (MIXIN, list), {"__slots__": ("z",)})()


class TestAMixinSubclass:
    def test_a_struct_does_not_compare_equal_to_one(self, impostor):
        assert Point(1) != impostor
        assert impostor != Point(1)
        assert (Point(1) == impostor) is False

    def test_it_does_not_order_against_a_struct(self, impostor):
        with pytest.raises(TypeError):
            _ = Ordered(1) < impostor

        with pytest.raises(TypeError):
            _ = impostor < Ordered(1)

    def test_it_reprs_as_the_object_it_is(self, impostor):
        assert "Impostor object at" in repr(impostor)

    def test_it_is_unhashable(self, impostor):
        """#66: it is compared by its co-base, because rich_compare answers
        NotImplemented and the reflected operation gets there. An identity hash
        beside that made it equal to a value it could not be looked up beside,
        so hashing refuses instead and the pair is consistent again.
        """

        with pytest.raises(TypeError, match="unhashable type: 'Impostor'"):
            hash(impostor)

    def test_it_is_an_instance_of_Hashable_all_the_same(self, impostor):
        """The ABC asks whether tp_hash is non-NULL rather than calling it, and
        the mixin's is -- the slot every struct hashes through. So the operator
        and `isinstance` disagree, which is what a writable memoryview does too.
        """

        assert isinstance(impostor, collections.abc.Hashable)

        view = memoryview(bytearray(b"ab"))

        assert isinstance(view, collections.abc.Hashable)

        with pytest.raises(ValueError, match="cannot hash writable memoryview"):
            hash(view)

    def test_equality_between_two_of_them_is_intransitive(self):
        """A consequence of the fallback policy rather than a decision of its
        own, and #66's fix does not change it: `rich_compare` answers
        NotImplemented for a non-struct, so two content-equal impostors fall
        back to identity, while each compares equal to the plain value they
        wrap through the co-base's reflected `__eq__`.
        """

        pair = type("Tupleish", (MIXIN, tuple), {"__slots__": ()})
        left, right = pair((1, 2)), pair((1, 2))

        assert left == (1, 2)
        assert right == (1, 2)
        assert left != right

    def test_the_co_base_setter_is_overridden_rather_than_deferred_to(self):
        """Setattr falls back to object's, which for a co-base that defines its
        own `__setattr__` means overriding it rather than falling back: the
        write lands and the co-base never sees it. Same trade as repr.
        """

        seen = []

        class Recording(list):
            def __setattr__(self, name, value):
                seen.append(name)
                object.__setattr__(self, name, value)

        impostor = type("Sub", (MIXIN, Recording), {"__slots__": ("z",)})()
        impostor.z = 1

        assert impostor.z == 1
        assert seen == []

        Recording().z = 1

        assert seen == ["z"]

    def test_it_cannot_be_equal_to_something_it_hashes_differently_from(self):
        """The contract the fallback used to break, over a co-base that is
        itself a value type: `==` said yes and the dict said no.
        """

        equal_to_a_tuple = type("Tupleish", (MIXIN, tuple), {"__slots__": ()})((1, 2))

        assert equal_to_a_tuple == (1, 2)

        with pytest.raises(TypeError, match="unhashable type"):
            {(1, 2): "from the tuple"}[equal_to_a_tuple]

    def test_it_is_not_frozen(self, impostor):
        impostor.z = 1

        assert impostor.z == 1

    @pytest.mark.parametrize("attribute", METADATA_NAMES)
    def test_it_has_no_metadata_to_report(self, impostor, attribute):
        """An AttributeError rather than a TypeError, because that is what the
        two facilities for asking whether an attribute is there catch.
        """

        with pytest.raises(AttributeError, match=f"{attribute} is defined on structs"):
            getattr(impostor, attribute)

        assert not hasattr(impostor, attribute)
        assert getattr(impostor, attribute, "absent") == "absent"

    def test_set_field_still_refuses_it(self, impostor):
        with pytest.raises(TypeError, match="expects a struct"):
            salix.set_field(impostor, "z", 1)


class TestTheMetaclassWithoutTheMixin:
    def test_the_module_does_not_offer_it(self):
        """#15: reaching the metaclass takes `type(Struct)`, which is what the
        rest of this class does. What is gone is the invitation to.

        The second assertion is the relationship rather than the spelling: the
        name a repr shows is not a name the module answers to, whatever that
        name is later changed to.
        """

        assert not hasattr(salix, "StructMeta")
        assert not hasattr(salix, META.__name__)

    def test_a_class_body_naming_it_is_refused(self):
        with pytest.raises(TypeError, match="a struct class inherits salix"):

            class Bare(metaclass=META):
                x: int

    def test_calling_it_with_no_bases_is_refused(self):
        with pytest.raises(TypeError, match="a struct class inherits salix"):
            META("Bare", (), {})

    def test_a_co_base_that_is_not_a_struct_does_not_smuggle_one_through(self):
        with pytest.raises(TypeError, match="a struct class inherits salix"):
            META("Bare", (list,), {})

    def test_calling_it_with_a_struct_base_still_works(self):
        built = META("Extended", (Point,), {"__annotations__": {"y": int}})

        assert built._struct_fields_ == ("x", "y")
        assert built(1, 2) == built(1, 2)

    @pytest.mark.parametrize("attribute", METADATA_NAMES)
    def test_its_own_metadata_getters_are_never_handed_the_metaclass(self, attribute):
        """They read fields that live past the end of a PyTypeObject, so what
        they are handed has to be an instance of the metaclass -- sized by its
        basicsize -- and never the metaclass itself, which is an instance of
        `type` and shorter by the difference the third assertion names.

        Two things keep it that way, and neither is salix's: `type(META)` is
        `type`, so an attribute lookup on META finds the descriptor and returns
        it unread, and the descriptor refuses any other object outright.
        """

        descriptor = META.__dict__[attribute]

        assert type(META) is type
        assert getattr(META, attribute) is descriptor
        assert META.__basicsize__ > type.__basicsize__

        for wrong in (META, type, int, object()):
            with pytest.raises(TypeError, match="doesn't apply to"):
                descriptor.__get__(wrong)


def metaclass_subclass_that_builds_with_type_new():
    class Substituting(META):
        def __new__(mcls, *args, **keywords):
            return type.__new__(mcls, *args, **keywords)

    return Substituting


class TestTheUninstalledClassCannotBeBuilt:
    """`is_struct` asks the metaclass, so every instance of it has to have
    a field table. What guarantees it is CPython's own `tp_new_wrapper`: the
    most derived non-heap base of the requested type is the metaclass, whose
    `tp_new` is not `type`'s, so `type.__new__` refuses to build one.

    That guard is load-bearing and it is CPython's, not salix's, so these pin it
    on every supported version rather than trusting it. What a class that got
    past it would do to the guarded slots is not asserted here, because the
    guard cannot be turned off to find out -- only that the invariant every one
    of those slots reads holds.
    """

    @pytest.mark.parametrize(
        "metatype",
        [
            pytest.param(lambda: META, id="the-metaclass"),
            pytest.param(lambda: type("Inheriting", (META,), {}), id="a-plain-subclass"),
            pytest.param(
                metaclass_subclass_that_builds_with_type_new,
                id="one-that-substitutes-type-new",
            ),
        ],
    )
    def test_type_new_refuses_every_route_to_the_metatype(self, metatype):
        """One assertion, three ways in: the refusal follows the metatype rather
        than the call site.
        """

        with pytest.raises(TypeError, match="is not safe"):
            type.__new__(metatype(), "S", (Point,), {})

    def test_the_substituting_new_is_refused_through_its_own_call_too(self):
        """The route the parametrization above cannot express: not
        `type.__new__` directly, but the metaclass call that reaches it.
        """

        Substituting = metaclass_subclass_that_builds_with_type_new()

        with pytest.raises(TypeError, match="is not safe"):
            Substituting("S", (Point,), {})

    def test_the_supported_route_still_installs(self):
        """types.new_class goes the long way round and comes out a real struct,
        so the refusals above are not refusing everything.
        """

        import types

        built = types.new_class("S", (Point,), {"metaclass": META})

        assert built._struct_fields_ == ("x",)
        assert built(1) == built(1)


class TestAMetaclassSubclass:
    def test_one_that_delegates_produces_a_struct(self):
        class Delegating(META):
            pass

        class Delegated(Struct, metaclass=Delegating):
            a: int

        assert Delegated(1)._struct_fields_ == ("a",)
        assert type(Delegated) is Delegating

    def test_a_keyword_option_survives_the_handoff_to_a_derived_metatype(self):
        """type.__new__ would hand off to the derived metatype, which re-entered
        here with no keywords at all and planned the class without them.
        """

        class Delegating(META):
            pass

        class Base(Struct, metaclass=Delegating):
            x: int

        built = META("Built", (Base,), {"__annotations__": {"y": int}}, order=True)

        assert built(1, 2) < built(1, 3)
        assert type(built) is Delegating

    @pytest.mark.parametrize("keywords", [{}, {"order": True}], ids=["no-keywords", "a-salix-option"])
    def test_an_own_init_survives_the_handoff_to_a_derived_metatype(self, keywords):
        class Base(Struct, metaclass=Forwarding, frozen=False):
            x: int

        calls = []

        def __init__(self, x, y):
            calls.append((x, y))
            self.x = x
            self.y = y

        built = META("Built", (Base,), {"__annotations__": {"y": int}, "__init__": __init__}, **keywords)
        made = built(1, 2)

        assert calls == [(1, 2)]
        assert (made.x, made.y) == (1, 2)

    def test_weakref_survives_the_handoff_to_a_derived_metatype(self):
        class Base(Struct, metaclass=Forwarding):
            x: int

        built = META("Built", (Base,), {"__annotations__": {"y": int}}, weakref=True)
        held = built(1, 2)

        assert weakref.ref(held)() is held

    def test_a_keyword_only_delegate_that_names_weakref_can_add_the_slot(self):
        class Base(Struct, metaclass=WeakrefDefaulting(META)):
            x: int

        built = META("Built", (Base,), {"__annotations__": {"y": int}}, weakref=True)
        held = built(1, 2)

        assert weakref.ref(held)() is held

    def test_a_keyword_only_delegate_that_names_only_weakref_gets_weakref_alone(self):
        """The one option the settle cannot repair rides by itself; the rest
        takes the keyword-less path and the settle restores it.
        """

        class Base(Struct, metaclass=WeakrefDefaulting(META)):
            x: int

        built = META("Built", (Base,), {"__annotations__": {"y": int}}, weakref=True, eq=False)
        held = built(1, 2)

        assert weakref.ref(held)() is held
        assert built(1, 2) != built(1, 2)

    def test_an_explicit_weakref_still_rides_a_delegate_over_a_carrying_base(self):
        """weakref=True over a carried slot is not needed for the slot, but it
        is what keeps the re-invoked delegate's own weakref=False default from
        riding instead and refusing the build.
        """

        class Base(Struct, metaclass=WeakrefDefaulting(META), weakref=True):
            x: int

        built = META("Built", (Base,), {"__annotations__": {"y": int}}, weakref=True, eq=False)
        held = built(1, 2)

        assert weakref.ref(held)() is held

    def test_a_behaviour_records_weakref_rides_when_the_rest_cannot(self):
        class Base(Struct, metaclass=WeakrefDefaulting(META), weakref=True):
            x: int

        built = META("Built", (Base,), {"__annotations__": {"y": int}}, eq=False)
        held = built(1, 2)

        assert weakref.ref(held)() is held

    def test_a_delegate_requiring_weakref_gets_it_over_a_carrying_base(self):
        class Base(Struct, metaclass=NeedWeakref(META), weakref=True):
            x: int

        built = META("Built", (Base,), {"__annotations__": {"y": int}}, eq=False)
        held = built(1, 2)

        assert weakref.ref(held)() is held

    def test_a_delegate_without_keywords_still_gets_none_handed_over(self):
        """A delegate whose __new__ takes no **keywords would be handed the
        options and raise; it gets the keyword-less hand-off it declared, and
        the settle restores what the keyword meant.
        """

        class Base(Struct, metaclass=Plain):
            x: int

        built = META("Built", (Base,), {"__annotations__": {"y": int}}, order=True)

        assert built(1, 2) < built(1, 3)

    def test_a_delegate_that_cannot_take_the_options_cannot_add_the_weakref_slot(self):
        """A readable chain whose __new__ cannot take the keywords is refused
        up front by the probe: the keywords cannot ride, and the refusal says
        so instead of blaming the entry salix itself wrote.
        """

        class Base(Struct, metaclass=Plain):
            x: int

        with pytest.raises(TypeError, match="cannot cross"):
            META("Built", (Base,), {"__annotations__": {"y": int}}, weakref=True)

    def test_an_unowned_keyword_cannot_cross_a_delegate_that_rejects_it(self):
        """Before the refusal the chain machinery handed the build over with no
        keywords at all, so the typo vanished without a TypeError and any owned
        option riding along was dropped with it.
        """

        class Base(Struct, metaclass=Plain):
            x: int

        with pytest.raises(TypeError, match="cannot reach __init_subclass__"):
            META("Built", (Base,), {"__annotations__": {"y": int}}, frozn=False)

    def test_an_unowned_keyword_cannot_ride_a_delegate_that_names_only_frozen(self):
        """frozen=True was silently dropped -- the delegate's frozen=None
        default rode the re-entry and read as falsy -- so the class built
        mutable. The unowned keyword now refuses the whole call instead; the
        match is the salix message, because CPython's own __new__ binding
        error also names plugin.
        """

        class Base(Struct, metaclass=FrozenOnly(META)):
            x: int

        with pytest.raises(TypeError, match="cannot reach __init_subclass__"):
            META("Built", (Base,), {"__annotations__": {"y": int}}, frozen=True, plugin="x")

    def test_a_forwarding_delegate_delivers_an_unowned_keyword_to_init_subclass(self):
        class Base(Struct, metaclass=Forwarding):
            x: int

            def __init_subclass__(cls, plugin=None, **kw):
                super().__init_subclass__(**kw)
                cls.plugin = plugin

        built = META("Built", (Base,), {"__annotations__": {"y": int}}, plugin="x")

        assert built.plugin == "x"
        assert built(1, 2).y == 2

    def test_a_delegate_naming_the_keyword_delivers_it_beside_a_salix_option(self):
        """The delegate accepts the unowned keyword and not the salix one; the
        unowned subset rides by itself and the settle restores what the option
        meant. The claimer lives on a parent: a body __init_subclass__ on the
        very class a keyword-carrying __new__ is building is refused by CPython
        itself (measured on a plain Python metaclass too), so the claimer sits
        where type_new's lookup reaches it.
        """

        class PluginOnly(META):
            def __new__(metacls, name, bases, namespace, *, plugin=None):
                return super().__new__(metacls, name, bases, namespace, plugin=plugin)

        class Claiming(Struct):
            x: int

            def __init_subclass__(cls, plugin=None, **kw):
                super().__init_subclass__(**kw)
                cls.plugin = plugin

        class Base(Claiming, metaclass=PluginOnly):
            pass

        built = META("Built", (Base,), {"__annotations__": {"y": int}}, order=True, plugin="x")

        assert built.plugin == "x"
        assert built(1, 2) < built(1, 3)

    def test_a_c_slot_delegate_still_builds(self):
        """A __new__ that is a slot wrapper, not a Python function, used to be
        refused as unreadable; the ladder attempts it, and the record comes
        out right whichever rung carried the keyword.
        """

        class SlottedNew(META):
            __new__ = type.__new__

        class Base(Struct, metaclass=SlottedNew):
            x: int

        built = META("Built", (Base,), {"__annotations__": {"y": int}}, order=True)

        assert built(1, 2) < built(1, 3)

    def test_a_classmethod_delegate_keeps_cpythons_own_error(self):
        """The classmethod shape double-binds at CPython's own call
        convention (five args into four, measured on the pre-PR head too), so
        every build through it fails with that error -- the ladder surfaces
        it rather than a gate-side refusal.
        """

        class ClassMethod(META):
            @classmethod
            def __new__(metacls, name, bases, namespace, **keywords):
                return super().__new__(metacls, name, bases, namespace, **keywords)

        with pytest.raises(TypeError, match="takes 4 positional arguments but 5 were given"):

            class Base(Struct, metaclass=ClassMethod):
                x: int

    def test_a_body_type_error_with_a_verbatim_binding_phrase_propagates(self):
        """Even a verbatim CPython binding phrase in a body TypeError does
        not make it one: readable chains are decided by the probe without
        calling the body, and the body's own error propagates with it having
        run once.
        """

        calls = []

        class PhraseRaising(META):
            def __new__(metacls, name, bases, namespace, **keywords):
                if keywords:
                    calls.append(1)
                    raise TypeError("got an unexpected keyword argument 'inner'")

                return super().__new__(metacls, name, bases, namespace)

        class Base(Struct, metaclass=PhraseRaising):
            x: int

        with pytest.raises(TypeError, match="got an unexpected keyword argument"):
            META("Built", (Base,), {"__annotations__": {"y": int}}, order=True)

        assert calls == [1]

    def test_a_validation_type_error_with_binding_words_propagates(self):
        """A delegate body that raises a TypeError whose message merely
        contains binding words is not a binding failure; it propagates and
        the body ran once.
        """

        calls = []

        class Validating(META):
            def __new__(metacls, name, bases, namespace, **keywords):
                if keywords:
                    calls.append(1)
                    raise TypeError("missing something is not a binding failure")

                return super().__new__(metacls, name, bases, namespace)

        class Base(Struct, metaclass=Validating):
            x: int

        with pytest.raises(TypeError, match="not a binding failure"):
            META("Built", (Base,), {"__annotations__": {"y": int}}, order=True)

        assert calls == [1]

    def test_a_body_type_error_propagates_without_a_retry(self):
        """Only binding failures fall to the next rung; a TypeError the
        delegate's body raises propagates, and the body ran exactly once.
        """

        calls = []

        class BodyRaising(META):
            def __new__(metacls, name, bases, namespace, **keywords):
                if keywords:
                    calls.append(1)
                    raise TypeError("boom")

                return super().__new__(metacls, name, bases, namespace)

        class Base(Struct, metaclass=BodyRaising):
            x: int

        with pytest.raises(TypeError, match="boom"):
            META("Built", (Base,), {"__annotations__": {"y": int}}, order=True)

        assert calls == [1]

    def test_a_declining_chain_still_gets_the_frozen_record(self):
        """The declining delegate's chain drops the frozen keyword from the
        hand-off, the re-entered build inherits mutability, and the outer
        settle restores the frozen block it never planned."""

        class MutableRoot(Struct, frozen=False):
            x: int

        class Base(MutableRoot, metaclass=Plain):
            pass

        Built = META("Built", (Base,), {"__annotations__": {}}, frozen=True)

        with pytest.raises(FrozenInstanceError, match="cannot assign to field 'x'"):
            Built(1).x = 9

    def test_a_delegate_that_swallows_the_options_gets_the_displaced_slot_advice(self):
        """The boundary: a delegate that accepts the options and drops them
        re-enters keyword-less, and the advice blames the entry salix wrote.
        """

        class Swallowing(META):
            def __new__(metacls, name, bases, namespace, **keywords):
                return super().__new__(metacls, name, bases, namespace)

        class Base(Struct, metaclass=Swallowing):
            x: int

        with pytest.raises(TypeError, match="carries no weakref slot"):
            META("Built", (Base,), {"__annotations__": {"y": int}}, weakref=True)

    def test_a_cobase_weakref_slot_needs_no_duplicate_entry(self):
        class Slotted:
            __slots__ = ("__weakref__",)

        class WithSlot(Struct, Slotted, weakref=True):
            x: int

        held = WithSlot(1)

        assert weakref.ref(held)() is held

    def test_a_keyword_only_delegate_still_gets_the_class_statement_keywords(self):
        """The class statement hands its keywords to the metaclass's own
        __new__, so a delegate that names them as keyword-only parameters
        builds without any hand-off from salix.
        """

        class Base(Struct, metaclass=WeakrefDefaulting(META)):
            x: int

        class Built(Base, weakref=True):
            y: int = 0

        held = Built(1)

        assert weakref.ref(held)() is held

    def test_a_staticmethod_delegate_accepts_the_handoff_keywords(self):
        class Staticmethoded(META):
            @staticmethod
            def __new__(metacls, name, bases, namespace, **keywords):
                return META.__new__(metacls, name, bases, namespace, **keywords)

        class Base(Struct, metaclass=Staticmethoded):
            x: int

        built = META("Built", (Base,), {"__annotations__": {"y": int}}, weakref=True)
        held = built(1, 2)

        assert weakref.ref(held)() is held

    def test_a_keyword_rides_only_a_chain_that_takes_it_end_to_end(self):
        """A chain whose intermediate __new__ takes no **keywords would raise
        on the options, so the hand-off stays keyword-less and the settle
        restores what the keyword meant.
        """

        class Mid(META):
            def __new__(metacls, name, bases, namespace):
                return super().__new__(metacls, name, bases, namespace)

        class Low(Mid):
            def __new__(metacls, name, bases, namespace, **keywords):
                return super().__new__(metacls, name, bases, namespace, **keywords)

        class Base(Struct, metaclass=Low):
            x: int

        built = META("Built", (Base,), {"__annotations__": {"y": int}}, order=True)

        assert built(1, 2) < built(1, 3)

    def test_two_unrelated_metatypes_still_raise_the_conflict(self):
        """Picking the winner ourselves must not swallow the case that has no
        winner: type_new is handed the requested metatype and says so.
        """

        class Left(META):
            pass

        class Right(META):
            pass

        class FromLeft(Struct, metaclass=Left):
            x: int

        class FromRight(Struct, metaclass=Right):
            y: int

        with pytest.raises(TypeError, match="metaclass conflict"):
            META("Both", (FromLeft, FromRight), {})

    def test_a_default_survives_the_handoff_to_a_derived_metatype(self):
        """The re-entered call read the namespace after drop_class_variables had
        taken the field names out of it, so every default declared in the body
        was gone by the time it planned the fields.
        """

        class Delegating(META):
            pass

        class Base(Struct, metaclass=Delegating):
            x: int

        namespace = {"__annotations__": {"y": int}, "y": 42}
        built = META("Built", (Base,), namespace)

        assert built(1).y == 42

    def test_a_delegate_returning_a_foreign_class_is_refused(self):
        """The class the delegate hands back is settled only when it is the
        class this call describes; a class the delegate found lying around
        keeps the refusal, so the caller never receives one whose fields are
        not what was asked for.
        """

        calls = []

        class Wrong(META):
            def __new__(metacls, name, bases, namespace, **keywords):
                calls.append(1)

                if len(calls) == 1:
                    return super().__new__(metacls, name, bases, namespace, **keywords)

                return Base

        class Base(Struct, metaclass=Wrong):
            x: int

        with pytest.raises(TypeError, match="did not plan"):
            META("Built", (Base,), {"__annotations__": {"y": int}})

    @pytest.mark.parametrize(
        ("operation", "expected"),
        [
            pytest.param(lambda: Published(1).x, 1, id="construct"),
            pytest.param(lambda: copy.copy(Published(1)), Published(1), id="copy"),
            pytest.param(lambda: copy.deepcopy(Published(1)), Published(1), id="deepcopy"),
            pytest.param(lambda: salix.replace(Published(1), x=2), Published(2), id="replace"),
            pytest.param(lambda: pickle.loads(pickle.dumps(Published(1))), Published(1), id="pickle"),
            pytest.param(lambda: [field.name for field in salix.fields(Published)], ["x"], id="fields"),
        ],
    )
    def test_a_published_class_survives_being_refused(
        self,
        operation: collections.abc.Callable[[], object],
        expected: object,
    ) -> None:
        with pytest.raises(TypeError, match="did not plan"):
            META("Built", (Published,), {"__annotations__": {"y": int}})

        assert operation() == expected

    def test_a_published_class_handed_back_is_returned_untouched(self) -> None:
        class Base(Struct, metaclass=Caching({})):
            pass

        class Cached(Base):
            x: int = 1

        defaults = Cached.__struct_defaults__

        assert META("Cached", (Base,), {"__annotations__": {"x": int}, "x": 2}) is Cached
        assert Cached.__struct_defaults__ is defaults
        assert Cached().x == 1

    def test_a_finished_class_with_an_inherited_weakref_slot_is_returned_untouched(self) -> None:
        class Base(Struct, metaclass=Caching({}), weakref=True):
            pass

        class Built(Base):
            pass

        assert META("Built", (Base,), {}) is Built

    def test_a_class_finished_inside_a_hook_is_returned_untouched(self) -> None:
        finished: dict[str, type] = {}
        handed_back: list[type] = []

        class Base(Struct, metaclass=Caching(finished)):
            pass

        class Hooked:
            __slots__ = ()

            def __init_subclass__(cls) -> None:
                class Inner(Base):
                    x: int = 1

                handed_back.append(META("Inner", (Base,), {"__annotations__": {"x": int}, "x": 2}))

        class Outer(Hooked, Base):
            pass

        assert handed_back == [finished["Inner"]]
        assert finished["Inner"]().x == 1

    def test_a_class_finished_inside_a_hook_is_untouched_beside_an_unrelated_build(self) -> None:
        finished: dict[str, type] = {}

        class Distracted(Caching(finished)):
            def __new__(
                metacls,
                name: str,
                bases: tuple[type, ...],
                namespace: dict[str, object],
                **keywords: object,
            ) -> type:
                class Unrelated(Struct):
                    pass

                return super().__new__(metacls, name, bases, namespace, **keywords)

        class Base(Struct, metaclass=Distracted):
            pass

        class Hooked:
            __slots__ = ()

            def __init_subclass__(cls) -> None:
                class Inner(Base):
                    x: int = 1

                META("Inner", (Base,), {"__annotations__": {"x": int}, "x": 2})

        class Outer(Hooked, Base):
            pass

        assert finished["Inner"]().x == 1

    def test_a_class_finished_inside_a_hook_survives_being_refused(self) -> None:
        finished: dict[str, type] = {}

        class Base(Struct, metaclass=Caching(finished)):
            pass

        class Hooked:
            __slots__ = ()

            def __init_subclass__(cls) -> None:
                class Inner(Base):
                    x: int = 1

                with pytest.raises(TypeError, match="did not plan"):
                    META("Inner", (Base,), {"__annotations__": {"y": int}})

        class Outer(Hooked, Base):
            pass

        assert copy.copy(finished["Inner"](3)) == finished["Inner"](3)
        assert [field.name for field in salix.fields(finished["Inner"])] == ["x"]

    def test_a_class_refused_by_the_build_around_it_stays_failed(self) -> None:
        delegated: list[type] = []

        class Renaming(META):
            def __new__(
                metacls,
                name: str,
                bases: tuple[type, ...],
                namespace: dict[str, object],
                **keywords: object,
            ) -> type:
                delegated.append(
                    super().__new__(metacls, f"Renamed{name}", bases, namespace, **keywords)
                )

                return delegated[-1]

        class Base(Struct, metaclass=Renaming):
            pass

        with pytest.raises(TypeError, match="did not plan"):
            META("Built", (Base,), {})

        with pytest.raises(TypeError, match="because its class failed to build"):
            delegated[-1]()

    def test_a_class_statement_outlives_a_refused_call_for_its_own_class(self) -> None:
        under_construction: list[type] = []

        class Base(Struct, metaclass=ReturnsFirst(under_construction)):
            pass

        class Hooked:
            __slots__ = ()

            def __init_subclass__(cls) -> None:
                under_construction.append(cls)

                with pytest.raises(RuntimeError, match="could not find slot offset for 'y'"):
                    META("Other", (Base,), {"__annotations__": {"y": int}})

        class Built(Hooked, Base):
            x: int = 1

        assert Built is under_construction[0]

    @pytest.mark.parametrize("delegated", [False, True])
    def test_a_class_published_during_its_own_build_keeps_its_own_default(self, delegated: bool) -> None:
        under_construction: list[type] = []

        class Base(Struct, metaclass=ReturnsFirst(under_construction)):
            pass

        class Hooked:
            __slots__ = ()

            def __init_subclass__(cls) -> None:
                class HelperHooked:
                    __slots__ = ()

                    def __init_subclass__(helper) -> None:
                        under_construction.append(cls)
                        META("Built", (Hooked, Base), {"__annotations__": {"x": int}, "x": 2})

                class Helper(HelperHooked, Struct):
                    pass

        built = (META if delegated else type(Base))(
            "Built", (Hooked, Base), {"__annotations__": {"x": int}, "x": 1}
        )

        assert built is under_construction[0]
        assert built().x == 1

    def test_a_failed_class_handed_back_for_a_matching_call_stays_failed(self) -> None:
        leaked: list[type] = []

        class Leaks:
            __slots__ = ()

            def __init_subclass__(cls) -> None:
                leaked.append(cls)

        class Base(Struct, metaclass=ReturnsFirst(leaked)):
            pass

        def refuse(self: object) -> NoReturn:
            raise LookupError("no instance yet")

        with pytest.raises(LookupError, match="no instance yet"):
            type(Base)("Leaked", (Leaks, Base), {"__post_init__": refuse})

        assert META("Leaked", (Leaks, Base), {"__post_init__": refuse}) is leaked[0]

        with pytest.raises(TypeError, match="because its class failed to build"):
            leaked[0]()

    def test_a_finished_class_handed_back_does_not_read_a_base_default_again(self) -> None:
        reads: list[type] = []

        class Recorded:
            def __get__(self, instance: object, owner: type) -> int:
                reads.append(owner)
                return 5

        class Defaulting:
            __slots__ = ()
            x = Recorded()

        class Base(Struct, metaclass=ReturnsFirst(reads)):
            x: ClassVar[int] = 1

        built = type(Base)("Built", (Defaulting, Base), {"__annotations__": {"x": int}})

        assert META("Built", (Defaulting, Base), {"__annotations__": {"x": int}}) is built
        assert reads == [built]

    @pytest.mark.skipif(
        bool(sysconfig.get_config_var("Py_GIL_DISABLED")),
        reason="a free-threaded build copies the caller's namespace",
    )
    def test_a_hash_the_delegate_adds_to_the_callers_namespace_is_kept(self) -> None:
        namespace: dict[str, object] = {"__annotations__": {"y": int}}

        class Adding(META):
            def __new__(
                metacls,
                name: str,
                bases: tuple[type, ...],
                transformed: dict[str, object],
                **keywords: object,
            ) -> type:
                built = super().__new__(metacls, name, bases, transformed, **keywords)

                if name == "Built":
                    namespace["__hash__"] = lambda self: 7

                return built

        class Base(Struct, metaclass=Adding, frozen=False):
            x: int

        assert hash(META("Built", (Base,), namespace)(1, 2)) == 7

    @pytest.mark.skipif(
        bool(sysconfig.get_config_var("Py_GIL_DISABLED")),
        reason="a free-threaded build copies the caller's namespace",
    )
    def test_a_hash_a_base_default_adds_to_the_callers_namespace_is_kept(self) -> None:
        namespace: dict[str, object] = {"__annotations__": {"x": int}}
        delegated: list[type] = []

        class Adding:
            def __get__(self, instance: object, owner: type) -> int:
                if delegated:
                    namespace["__hash__"] = lambda self: 7

                return 5

        class Defaulting:
            __slots__ = ()
            x = Adding()

        class Delegating(META):
            def __new__(
                metacls,
                name: str,
                bases: tuple[type, ...],
                transformed: dict[str, object],
                **keywords: object,
            ) -> type:
                built = super().__new__(metacls, name, bases, transformed, **keywords)

                if name == "Built":
                    delegated.append(built)

                return built

        class Base(Struct, metaclass=Delegating, frozen=False):
            x: ClassVar[int] = 1

        assert hash(META("Built", (Defaulting, Base), namespace)()) == 7

    def test_a_class_whose_build_failed_before_its_fields_is_refused(self) -> None:
        leaked: list[type] = []

        class Unreadable:
            def __get__(self, instance: object, owner: type) -> NoReturn:
                raise LookupError("no default here")

        class Leaks:
            __slots__ = ()
            x = Unreadable()

            def __init_subclass__(cls) -> None:
                leaked.append(cls)

        class Base(Struct, metaclass=ReturnsFirst(leaked)):
            x: ClassVar[int] = 1

        with pytest.raises(LookupError, match="no default here"):
            type(Base)("Leaked", (Leaks, Base), {"__annotations__": {"x": int}})

        with pytest.raises(TypeError, match="did not plan"):
            META("Leaked", (Leaks, Base), {"__annotations__": {"x": int}, "x": 2})

    def test_a_delegate_that_diverts_a_base_setattr_still_builds_a_frozen_class(self) -> None:
        def diverted(self: object, name: str, value: object) -> None:
            object.__setattr__(self, name, value)

        class Diverting(META):
            def __new__(
                metacls,
                name: str,
                bases: tuple[type, ...],
                namespace: dict[str, object],
                **keywords: object,
            ) -> type:
                if name == "Built":
                    Base.__setattr__ = diverted

                return super().__new__(metacls, name, bases, namespace, **keywords)

        class Base(Struct, metaclass=Diverting):
            x: int

        built = META("Built", (Base,), {"__annotations__": {"y": int}})

        with pytest.raises(FrozenInstanceError):
            built(1, 2).y = 3

    def test_a_delegate_that_renames_the_class_is_refused(self):
        """The fields and the base can both match and the class still not be
        the one this call describes, so the name is part of the check.
        """

        class Renaming(META):
            def __new__(metacls, name, bases, namespace, **keywords):
                return super().__new__(
                    metacls,
                    "Seeded" if name == "Seeded" else "Fake",
                    bases,
                    namespace,
                    **keywords
                )

        class Seeded(Struct, metaclass=Renaming):
            x: int

        with pytest.raises(TypeError, match="did not plan"):
            META("Built", (Seeded,), {"__annotations__": {"y": int}})

    def test_the_class_statement_reaches_none_of_that(self):
        """The hand-off only happens for an explicit metaclass call over a base
        whose metatype wins. Written out, because the refusal above would be a
        serious regression if it reached the ordinary spelling.
        """

        class Base(Struct, metaclass=Forwarding):
            x: int

        class Statement(Base, order=True):
            y: int = 42

        assert Statement._struct_fields_ == ("x", "y")
        assert Statement(1).y == 42
        assert Statement(1) < Statement(1, 43)

    def test_both_survive_a_delegate_that_writes_its_own_new(self):
        """A Python __new__ -- even one that only forwards -- makes type_new
        hand the build to it with no keywords and a namespace
        drop_class_variables has already taken the defaults out of. The class
        the delegate built is the one this call planned, so the call's own
        options and defaults are applied to it.
        """

        class Base(Struct, metaclass=Forwarding):
            x: int

        namespace = {"__annotations__": {"y": int}, "y": 42}
        built = META("Built", (Base,), namespace, order=True)

        assert built(1).y == 42
        assert built(1) < built(1, 43)

    def test_a_delegate_can_turn_frozen_off(self):
        class Base(Struct, metaclass=Forwarding):
            pass

        built = META("Built", (Base,), {"__annotations__": {"y": int}}, frozen=False)
        instance = built(1)
        instance.y = 2

        assert instance.y == 2
        assert built.__hash__ is None

        with pytest.raises(TypeError, match="unhashable"):
            hash(instance)

    def test_a_delegate_can_turn_eq_off(self):
        class Base(Struct, metaclass=Forwarding):
            x: int

        built = META("Built", (Base,), {"__annotations__": {"y": int}}, eq=False)

        assert built(1, 2) != built(1, 2)

        with pytest.raises(TypeError, match="not supported between instances"):
            _ = built(1, 2) < built(1, 2)

    def test_a_delegate_can_turn_repr_off(self):
        class Base(Struct, metaclass=Forwarding):
            x: int

        built = META("Built", (Base,), {"__annotations__": {"y": int}}, repr=False)
        instance = built(1, 2)

        assert repr(instance) == object.__repr__(instance)

    def test_a_delegate_can_turn_match_args_off(self):
        class Base(Struct, metaclass=Forwarding):
            x: int

        built = META("Built", (Base,), {"__annotations__": {"y": int}}, match_args=False)

        assert "__match_args__" not in built.__dict__

    def test_a_body_match_args_survives_the_delegate_when_turned_off(self):
        """The fresh build only ever adds __match_args__ when wanted, so a
        body-defined one survives match_args=False; the settle restores it
        where the re-entered build has overwritten it.
        """

        class Base(Struct, metaclass=Forwarding):
            x: int

        namespace = {"__annotations__": {"y": int}, "__match_args__": ("first",)}
        built = META("Built", (Base,), namespace, match_args=False)

        assert built.__match_args__ == ("first",)

    def test_a_delegate_that_defaults_weakref_off_refuses_a_slot_carrying_base(self):
        """The delegate fills its own weakref=False default and forwards it,
        and the build honours the request it received: the drop refuses."""

        class Base(Struct, metaclass=Forwarding, weakref=True):
            x: int

        with pytest.raises(TypeError, match="weakref=False cannot drop"):
            WeakrefDefaulting(META)("Built", (Base,), {"__annotations__": {}})

    def test_the_defaulting_delegate_refuses_over_a_later_base_carrying_the_slot(self):
        """The refusal keys on the keywords the build receives, not on which
        base carries the slot: the delegate's own default over a record-false
        first base and a carrying later base is the same refusal.
        """

        class Fielded(Struct, metaclass=Forwarding):
            x: int

        class Weak(Struct, metaclass=Forwarding, weakref=True):
            y: int

        with pytest.raises(TypeError, match="weakref=False cannot drop"):
            WeakrefDefaulting(META)("Built", (Fielded, Weak), {"__annotations__": {}})

    def test_a_weakref_base_refuses_the_delegate_that_turns_weakref_off(self):
        """weakref=False over a base carrying the slot is a drop salix
        refuses, through the delegate's hand-off too.
        """

        class Base(Struct, metaclass=Forwarding, weakref=True):
            x: int

        with pytest.raises(TypeError, match="weakref=False cannot drop"):
            META("Built", (Base,), {"__annotations__": {"y": int}}, weakref=False)

    def test_weakref_false_without_a_carrying_base_still_builds(self):
        """Without a carrying base the same request is not a drop: the class
        builds and its instances reject weak references.
        """

        class Slotless(Struct, weakref=False):
            x: int

        with pytest.raises(TypeError):
            weakref.ref(Slotless(1))

    def test_a_delegate_can_add_the_weakref_slot_the_call_planned(self):
        """The keywords ride the hand-off, so the re-entered build plans the
        same slot and the direct spelling builds like the subclass spelling.
        """

        class Base(Struct, metaclass=Forwarding):
            x: int

        built = META("Built", (Base,), {"__annotations__": {"y": int}}, weakref=True)
        held = built(1, 2)

        assert weakref.ref(held)() is held

    def test_a_delegate_that_strips_the_dunders_is_settled(self):
        """A delegate that removes the dunders from the namespace leaves the
        built class with the mixin's C slots, which ignore dict writes; the
        settle rebinds through the type so the slots follow.
        """

        class Stripping(META):
            def __new__(metacls, name, bases, namespace, **keywords):
                for dunder in (
                    "__eq__",
                    "__ne__",
                    "__lt__",
                    "__le__",
                    "__gt__",
                    "__ge__",
                    "__repr__",
                    "__setattr__",
                    "__delattr__",
                    "__hash__",
                ):
                    namespace.pop(dunder, None)

                return super().__new__(metacls, name, bases, namespace, **keywords)

        class Base(Struct, metaclass=Stripping):
            pass

        built = META("Built", (Base,), {"__annotations__": {"y": int}}, frozen=False, eq=False, repr=False)
        instance = built(1)
        instance.y = 2

        assert instance.y == 2
        assert built(1) != built(1)
        assert repr(instance) == object.__repr__(instance)
        assert hash(instance) == object.__hash__(instance)

    def test_a_delegate_that_strips_a_body_dunder_restores_it(self):
        """The fresh build keeps a body-defined dunder; a delegate that strips
        it leaves the built class without it, and the settle restores the
        body's own definition.
        """

        class Stripping(META):
            def __new__(metacls, name, bases, namespace, **keywords):
                namespace.pop("__eq__", None)
                namespace.pop("__hash__", None)

                return super().__new__(metacls, name, bases, namespace, **keywords)

        def by_x(self, other):
            return self.x == other.x

        def hash_x(self):
            return hash(self.x)

        class Base(Struct, metaclass=Stripping):
            x: int

        namespace = {
            "__annotations__": {"y": int},
            "__eq__": by_x,
            "__hash__": hash_x,
        }
        built = META("Built", (Base,), namespace)

        assert built(1, 7) == built(1, 8)
        assert hash(built(1, 7)) == hash(1)

    def test_a_delegate_that_injects_a_dunder_is_refused(self):
        """A dunder the delegate adds while the plan binds nothing for it
        would behave differently from the fresh build, so the settle refuses
        rather than silently keep it.
        """

        class Injecting(META):
            def __new__(metacls, name, bases, namespace, **keywords):
                if name == "Base":
                    return super().__new__(metacls, name, bases, namespace, **keywords)

                namespace["__eq__"] = lambda self, other: True

                return super().__new__(metacls, name, bases, namespace, **keywords)

        class Base(Struct, metaclass=Injecting):
            x: int

        with pytest.raises(TypeError, match="did not plan"):
            META("Built", (Base,), {"__annotations__": {"y": int}})

    def test_a_delegate_returning_a_weakref_slotted_class_is_refused(self):
        """A lying-around class built with weakref=True carries a slot the
        fresh build of this call would not, so the settle refuses it.
        """

        calls = []

        class Substituting(META):
            def __new__(metacls, name, bases, namespace, **keywords):
                calls.append(1)

                if len(calls) <= 2:
                    return super().__new__(metacls, name, bases, namespace, **keywords)

                return Built

        class Base(Struct, metaclass=Substituting):
            x: int

        class Built(Base, weakref=True):
            y: int = 99

        with pytest.raises(TypeError, match="did not plan"):
            META("Built", (Base,), {"__annotations__": {"y": int}})

    def test_a_delegate_that_strips_init_is_settled(self):
        """install_fields' construction decision is re-applied: the body's
        __init__ is restored so tp_new routes through it (a body __init__
        displaces the constructor that would run __post_init__, exactly as
        a fresh build behaves).
        """

        class Stripping(META):
            def __new__(metacls, name, bases, namespace, **keywords):
                if name == "Base":
                    return super().__new__(metacls, name, bases, namespace, **keywords)

                namespace.pop("__init__", None)

                return super().__new__(metacls, name, bases, namespace, **keywords)

        class Base(Struct, metaclass=Stripping):
            x: int

        namespace = {
            "__annotations__": {"y": int},
            "__init__": lambda self, y: salix.set_field(self, "y", y + 100),
        }
        built = META("Built", (Base,), namespace)

        assert built(1).y == 101

    def test_a_delegate_that_strips_post_init_is_settled(self):
        """install_fields' post_init decision is re-applied: the body's hook
        is restored and runs.
        """

        class Stripping(META):
            def __new__(metacls, name, bases, namespace, **keywords):
                if name == "Base":
                    return super().__new__(metacls, name, bases, namespace, **keywords)

                namespace.pop("__post_init__", None)

                return super().__new__(metacls, name, bases, namespace, **keywords)

        class Base(Struct, metaclass=Stripping):
            x: int

        namespace = {
            "__annotations__": {"y": int},
            "__post_init__": lambda self: salix.set_field(self, "y", self.y * 2),
        }
        built = META("Built", (Base,), namespace)

        assert built(0, 4).y == 8

    def test_a_delegate_that_injects_ne_when_the_body_answers_eq_is_overwritten(self):
        """The answered arm binds object's __ne__ whenever the body did not
        define one, overwriting whatever the delegate injected.
        """

        class Injecting(META):
            def __new__(metacls, name, bases, namespace, **keywords):
                if name == "Base":
                    return super().__new__(metacls, name, bases, namespace, **keywords)

                namespace["__ne__"] = lambda self, other: True

                return super().__new__(metacls, name, bases, namespace, **keywords)

        def by_x(self, other):
            return self.x == other.x

        class Base(Struct, metaclass=Injecting):
            x: int

        namespace = {"__annotations__": {"y": int}, "__eq__": by_x}
        built = META("Built", (Base,), namespace)

        assert (built(1, 7) != built(1, 8)) is False

    def test_a_body_new_is_refused_though_a_delegate_strips_it(self):

        class Stripping(META):
            def __new__(metacls, name, bases, namespace, **keywords):
                if name == "Base":
                    return super().__new__(metacls, name, bases, namespace, **keywords)

                namespace.pop("__new__", None)

                return super().__new__(metacls, name, bases, namespace, **keywords)

        def body_new(cls, *args):
            return super(cls, cls).__new__(cls, *args)

        class Base(Struct, metaclass=Stripping):
            x: int

        namespace = {"__annotations__": {"y": int}, "__new__": body_new}

        with pytest.raises(TypeError, match=r"Built\.__new__ cannot be used on a struct"):
            META("Built", (Base,), namespace)

    def test_a_delegate_that_injects_new_is_refused(self):

        class Injecting(META):
            def __new__(metacls, name, bases, namespace, **keywords):
                if name == "Base":
                    return super().__new__(metacls, name, bases, namespace, **keywords)

                namespace["__new__"] = lambda cls, *args: None

                return super().__new__(metacls, name, bases, namespace, **keywords)

        class Base(Struct, metaclass=Injecting):
            x: int

        with pytest.raises(TypeError, match=r"Built\.__new__ cannot be used on a struct"):
            META("Built", (Base,), {"__annotations__": {"y": int}})

    def test_a_delegate_that_adds_a_non_struct_base_is_refused(self):
        """The identity gate compares the bases tuple, not just the layout
        base; an extra base would route construction through its __init__.
        """

        calls = []

        class Substituting(META):
            def __new__(metacls, name, bases, namespace, **keywords):
                calls.append(1)

                if len(calls) <= 2:
                    return super().__new__(metacls, name, bases, namespace, **keywords)

                return Built

        class Base(Struct, metaclass=Substituting):
            x: int

        class InitBase:
            pass

        class Built(Base, InitBase):
            y: int = 99

        with pytest.raises(TypeError, match="did not plan"):
            META("Built", (Base,), {"__annotations__": {"y": int}})

    def test_a_delegate_returning_same_count_defaults_keeps_the_published_ones(self) -> None:
        """A lying-around class can match the plan's name, fields, and default
        count while carrying different default values.
        """

        calls = []

        class Substituting(META):
            def __new__(metacls, name, bases, namespace, **keywords):
                calls.append(1)

                if len(calls) <= 2:
                    return super().__new__(metacls, name, bases, namespace, **keywords)

                return Built

        class Base(Struct, metaclass=Substituting):
            x: int

        class Built(Base):
            y: int = 99

        namespace = {"__annotations__": {"y": int}, "y": 42}
        built = META("Built", (Base,), namespace)

        assert built is Built
        assert built(1).y == 99

    def test_a_body_qualname_does_not_upset_the_settle(self):
        """The name check reads ht_name; a body-set __qualname__ is legal and
        the fresh path accepts it.
        """

        class Base(Struct, metaclass=Forwarding):
            x: int

        namespace = {"__annotations__": {"y": int}, "__qualname__": "Wrapped.Built"}
        built = META("Built", (Base,), namespace)

        assert built.__qualname__ == "Wrapped.Built"
        assert built(1, 2).y == 2

    @pytest.mark.parametrize("produced", ["not a type", bytearray(8192), 0])
    def test_one_that_returns_a_non_type_is_refused(self, produced):
        """type.__new__ hands off to the winning metatype, so the object
        create_class gets back is whatever this __new__ chose to return.

        A __new__ that builds its substitute with an inline `type(name, bases,
        ns)` never gets here: the bases carry the same metaclass, so `type` re-
        enters it and CPython raises RecursionError before anything is returned.
        That is metaclass semantics rather than salix's -- the same __new__ on a
        plain `type` subclass recurses identically -- so the refusal covers what
        a __new__ returns, not every way one can fail to return.
        """

        calls = []

        class Wrong(META):
            def __new__(mcls, *args, **keywords):
                calls.append(1)

                if len(calls) == 1:
                    return super().__new__(mcls, *args, **keywords)

                return produced

        class Seeded(Struct, metaclass=Wrong):
            a: int

        with pytest.raises(TypeError, match=r"Wrong\.__new__ returned .*is not a struct class"):
            META("Z", (Seeded,), {"__annotations__": {"b": int}})


class HostileKey(str):
    __hash__ = str.__hash__

    def __eq__(self, other):
        raise ValueError("nope")


@pytest.mark.parametrize(
    "probed",
    (
        "__eq__",
        "__ne__",
        "__lt__",
        "__le__",
        "__gt__",
        "__ge__",
        "__hash__",
        "__repr__",
        "__setattr__",
        "__delattr__",
        "__init__",
        "__post_init__",
        "__new__",
        "__slots__",
        "__match_args__",
        "_struct_fields_",
        "_struct_defaults_",
        "__struct_fields__",
        "__struct_defaults__",
    ),
)
def test_a_hostile_namespace_key_propagates_instead_of_reading_as_absent(probed):
    """A namespace key whose __eq__ raises makes the class-build dict probes
    fail; a probe that cannot see has not learned the name is absent, so the
    error propagates instead of the class building as if it were. One name
    per probe the minimal build always makes, plus every settle-table name
    the pre-build sweep reads.
    """

    namespace = {"__annotations__": {"x": int}, HostileKey(probed): 1}

    with pytest.raises(ValueError, match="nope"):
        type(Struct)("Hostile", (Struct,), namespace)


def test_a_hostile_not_equal_key_propagates_when_the_body_answers_equality():
    """The __ne__ probe runs only when the body answered equality; the same
    hostile key then propagates there too.
    """

    namespace = {
        "__annotations__": {"x": int},
        "__eq__": lambda self, other: True,
        HostileKey("__ne__"): 1,
    }

    with pytest.raises(ValueError, match="nope"):
        type(Struct)("Hostile", (Struct,), namespace)


def test_a_handoff_build_with_a_hostile_settle_name_propagates():
    """The settle tables own __init__, and the handoff build used to hand a
    body key that poisons its lookup to type.__new__, which misread the
    failure as absence and built a half-settled class with no error.
    """

    class Delegating(META):
        pass

    class Base(Struct, metaclass=Delegating):
        x: int

    namespace = {"__annotations__": {"y": int}, HostileKey("__init__"): 1}

    with pytest.raises(ValueError, match="nope"):
        META("Built", (Base,), namespace, order=True)


def test_a_hostile_key_for_a_defaulted_field_name_propagates():
    """append_declared probes the namespace for each declared field name to
    pick up its default; a key that poisons that probe propagates.
    """

    namespace = {"__annotations__": {"y": int}, HostileKey("y"): 5}

    with pytest.raises(ValueError, match="nope"):
        type(Struct)("Hostile", (Struct,), namespace)


def test_a_hostile_annotations_key_propagates():
    namespace = {HostileKey("__annotations__"): 1}

    with pytest.raises(ValueError, match="nope"):
        type(Struct)("Hostile", (Struct,), namespace)


def test_a_hostile_key_injected_by_a_metaclass_new_propagates():
    """A metaclass __new__ can write into the namespace before the build sees
    it; a hostile key injected there is refused by the same sweep instead of
    reaching type.__new__.
    """

    class Injecting(META):
        def __new__(cls, name, bases, namespace, **kwargs):
            namespace[HostileKey("__init__")] = 1

            return super().__new__(cls, name, bases, namespace, **kwargs)

    with pytest.raises(ValueError, match="nope"):
        class Base(Struct, metaclass=Injecting):
            x: int


def test_a_hostile_key_injected_during_the_reentered_handoff_propagates():
    """The injection above lands before the first build frame; this one lands
    between the outer frame's sweep and the re-entered frame's, so only the
    re-entered frame's sweep can refuse it.
    """

    class Injecting(META):
        def __new__(cls, name, bases, namespace, **kwargs):
            if "__slots__" in namespace:
                namespace[HostileKey("__init__")] = 1

            return super().__new__(cls, name, bases, namespace, **kwargs)

    class Base(Struct, metaclass=Injecting):
        x: int

    with pytest.raises(ValueError, match="nope"):
        META("Built", (Base,), {"__annotations__": {"y": int}}, order=True)


def entry_in_the_mro(cls: type, name: str) -> object:
    return next(vars(entry)[name] for entry in cls.__mro__ if name in vars(entry))


def CachesInItsHook(name: str, held: list[object]) -> type:
    class Hooked:
        __slots__ = ()

        def __init_subclass__(cls) -> None:
            held.extend(getattr(cls, name) for _ in range(2))

    return Hooked


class TestAReadBeforeTheClassIsSettled:
    @pytest.mark.parametrize(
        ("body", "options", "expected"),
        [
            pytest.param({}, {}, ("x",), id="the fields"),
            pytest.param({"__match_args__": ("own",)}, {"match_args": False}, ("own",), id="the body's own"),
            pytest.param({}, {"match_args": False}, (), id="none"),
        ],
    )
    def test_match_args_are_the_settled_ones(
        self,
        body: dict[str, object],
        options: dict[str, bool],
        expected: tuple[str, ...],
    ) -> None:
        held: list[object] = []

        class Base(Struct, metaclass=Plain):
            pass

        built = META(
            "Built",
            (CachesInItsHook("__match_args__", held), Base),
            {"__annotations__": {"x": int}, "__hash__": lambda self: 0, **body},
            **options,
        )

        assert len(held) == 2
        assert built.__match_args__ == expected
        assert built.__match_args__ is entry_in_the_mro(built, "__match_args__")

    @pytest.mark.parametrize(("inherited", "requested"), [(False, True), (True, False)])
    def test_hash_is_the_settled_none(self, inherited: bool, requested: bool) -> None:
        held: list[object] = []

        class First(Struct, eq=inherited):  # noqa: PLW1641
            def __eq__(self, other: object) -> bool:
                return True

        class Second(Struct):
            x: int

        class Both(CachesInItsHook("__hash__", held), First, Second, eq=requested):
            pass

        assert len(held) == 2
        assert None not in held
        assert Both.__hash__ is None

    def test_a_subclass_inherits_the_settled_match_args(self) -> None:
        subclasses: list[type] = []
        held: list[object] = []

        class Subclassed(META):
            def __new__(
                metacls, name: str, bases: tuple[type, ...], namespace: dict[str, object]
            ) -> type:
                built = super().__new__(metacls, name, bases, namespace)

                if name == "Built":
                    subclasses.append(metacls("Sub", (built,), {}))
                    del subclasses[0].__match_args__
                    held.extend(subclasses[0].__match_args__ for _ in range(2))

                return built

        class Base(Struct, metaclass=Subclassed):
            pass

        built = META("Built", (Base,), {"__annotations__": {"x": int}, "__hash__": lambda self: 0})

        assert held[0] is not built.__match_args__
        assert subclasses[0].__match_args__ is built.__match_args__

    def test_the_finalizer_of_a_replaced_value_reads_the_settled_one(self) -> None:
        delegated: list[type] = []
        read: list[object] = []

        class Replaced(tuple[str, ...]):
            def __del__(self) -> None:
                read.append(delegated[0].__match_args__)

        class Replacing(META):
            def __new__(
                metacls, name: str, bases: tuple[type, ...], namespace: dict[str, object]
            ) -> type:
                if name != "Built":
                    return super().__new__(metacls, name, bases, namespace)

                delegated.append(
                    super().__new__(
                        metacls,
                        name,
                        bases,
                        {**namespace, "__match_args__": Replaced()},
                        match_args=False,
                    )
                )
                assert all(type(delegated[0].__match_args__) is Replaced for _ in range(2))

                return delegated[0]

        class Base(Struct, metaclass=Replacing):
            pass

        built = META("Built", (Base,), {"__annotations__": {"x": int}, "__hash__": lambda self: 0})

        assert read == [("x",)]
        assert read[0] is built.__match_args__

    @pytest.mark.parametrize("vanishing_lookup", [1, 2, 3])
    def test_match_args_that_vanish_while_they_are_dropped_are_no_error(
        self, vanishing_lookup: int
    ) -> None:
        delegated: list[type] = []
        lookups: list[object] = []

        class DeletesTheEntry(str):
            __hash__ = str.__hash__

            def __eq__(self, other: object) -> bool:
                if delegated and other == "__match_args__":
                    lookups.append(other)

                    if len(lookups) == vanishing_lookup:
                        del delegated[0].__match_args__

                return False

        class Vanishing(META):
            def __new__(
                metacls, name: str, bases: tuple[type, ...], namespace: dict[str, object]
            ) -> type:
                built = super().__new__(metacls, name, bases, namespace)

                if name == "Built":
                    delegated.append(built)

                return built

        class Base(Struct, metaclass=Vanishing):
            pass

        built = META(
            "Built",
            (Base,),
            {DeletesTheEntry("__match_args__"): None, "__annotations__": {"x": int}},
            match_args=False,
        )

        assert len(lookups) >= vanishing_lookup
        assert built.__match_args__ == ()
