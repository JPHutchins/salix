import functools
import traceback
import weakref

import pytest

from salix import Struct

META = type(Struct)


def takes_only_a_name(metacls: type, name: str) -> type:
    raise AssertionError


class Refusing(META):
    __new__ = functools.partial(takes_only_a_name)


REFUSING_BASE = META.__new__(Refusing, "Base", (Struct,), {"__module__": __name__})
REFUSAL = r"takes_only_a_name\(\) takes 2 positional arguments but 4 were given"


def refused_class() -> type:
    return META("Built", (REFUSING_BASE,), {"__annotations__": {"x": int}}, eq=False)


def test_the_refusal_keeps_its_message_and_its_traceback() -> None:
    with pytest.raises(TypeError, match=REFUSAL) as caught:
        refused_class()

    assert "_handoff_attempt" in [frame.name for frame in traceback.extract_tb(caught.tb)]


def test_the_refusal_releases_the_locals_of_its_caller() -> None:
    class Local:
        pass

    def reference_to_a_local() -> weakref.ref[Local]:
        local = Local()

        with pytest.raises(TypeError, match=REFUSAL):
            refused_class()

        return weakref.ref(local)

    assert reference_to_a_local()() is None


def test_the_refusal_links_the_exception_being_handled() -> None:
    handled = KeyError("handled")

    with pytest.raises(TypeError, match=REFUSAL) as caught:
        try:
            raise handled
        except KeyError:
            refused_class()

    assert caught.value.__context__ is handled


def test_the_refusal_links_nothing_when_nothing_is_handled() -> None:
    with pytest.raises(TypeError, match=REFUSAL) as caught:
        refused_class()

    assert caught.value.__context__ is None


def test_a_refusal_inside_another_handoff_is_not_taken_for_its_own() -> None:
    keywords_of_each_call: list[dict[str, object]] = []

    def build_a_refused_class_first(
        metacls: type,
        name: str,
        bases: tuple[type, ...],
        namespace: dict[str, object],
        **keywords: object,
    ) -> type:
        keywords_of_each_call.append(keywords)
        refused_class()

        return META.__new__(metacls, name, bases, namespace, **keywords)

    class Outer(META):
        __new__ = functools.partial(build_a_refused_class_first)

    outer_base = META.__new__(Outer, "OuterBase", (Struct,), {"__module__": __name__})

    with pytest.raises(TypeError, match=REFUSAL):
        META("Built", (outer_base,), {"__annotations__": {"x": int}}, eq=False)

    assert keywords_of_each_call == [{"eq": False}]
