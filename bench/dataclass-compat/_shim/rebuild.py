import dataclasses
import inspect
import sys
from collections.abc import Callable
from types import FrameType, FunctionType
from typing import Any, TypeVar, cast

import salix
from salix import Struct

from .methods import (
    _dataclass_params,
    _declared_keyword_only,
    _deepcopy_factory,
    _make_eq,
    _make_hash,
    _make_init,
    _make_ordering,
    _make_post_init,
    _make_repr,
    _mutable_default_or_raise,
    _needs_factory_default,
    _params_equal,
    _rebind_class_cells,
    _specifiers,
    _stock_mutable_raises,
    _translate_field,
)
from .state import (
    _PLACEHOLDER,
    _factories,
    _field_flags,
    _field_metadata,
    _is_non_field_annotation,
    _merged_field_flags,
    _merged_flags_cache,
    _no_init,
    _redeclared,
    _redeclared_names,
)
from .stock import (
    _SALIX_MEMBERS,
    _initvar_plan,
    _keyword_only_flags,
    _merged_dataclass_fields,
    _pseudo_field,
    _pseudo_init_param,
    _stash_pseudo_defaults,
    _with_keyword_only,
    is_struct,
)

_T = TypeVar("_T")


def _called_from_init_subclass(cls: type[Any]) -> bool:
    frame: FrameType | None = sys._getframe(1)
    while frame is not None:
        if frame.f_code.co_name == "__init_subclass__" and frame.f_locals.get("cls") is cls:
            return True
        frame = frame.f_back
    return False


def _rebuild_struct_subclass(
    cls: type[_T],
    init: bool,
    repr: bool,
    eq: bool,
    order: bool,
    unsafe_hash: bool,
    frozen: bool,
    match_args: bool,
    kw_only: bool,
) -> type[_T]:
    struct = cast(type[Struct], cls)
    names = struct.__struct_fields__
    records = {record.name: record for record in salix.fields(struct)}
    inherited_factories: dict[str, Callable[[], Any]] = {}
    no_init: set[str] = set()
    for base in reversed(struct.__mro__[1:]):
        no_init.difference_update(_redeclared.get(base, frozenset()))
        no_init.update(_no_init.get(base, frozenset()))
    for base in reversed(struct.__mro__):
        inherited_factories.update(_factories.get(base, {}))
    redeclared = _redeclared_names(struct)
    no_init.difference_update(inspect.get_annotations(cls))
    inherited_factories = {
        name: factory
        for name, factory in inherited_factories.items()
        if name not in redeclared
    }
    default_map = {
        name: record.default for name, record in records.items() if record.default is not salix.MISSING
    }
    if _params_equal(
        cls.__dict__.get("__dataclass_params__"),
        _dataclass_params(init, repr, eq, order, unsafe_hash, frozen, match_args, kw_only),
    ):
        return cls
    namespace: dict[str, Any] = {}
    factories: list[tuple[str, Callable[[], Any]]] = []
    field_metadata: dict[str, Any] = {}
    field_flags_map: dict[str, tuple[bool, bool, bool | None]] = {}
    for name in redeclared:
        if not isinstance(default_map.get(name), dataclasses.Field):
            field_flags_map[name] = (True, True, None)
    for name, value in default_map.items():
        if value is _PLACEHOLDER and (name in redeclared or name not in inherited_factories):
            continue
        if isinstance(value, dataclasses.Field):
            translated = _translate_field(cls.__name__, name, value)
            if translated.factory is not None:
                factories.append((name, translated.factory))
            if translated.default is not dataclasses.MISSING:
                namespace[name] = translated.default
            if translated.metadata:
                field_metadata[name] = translated.metadata
            if not translated.init:
                no_init.add(name)
            field_flags_map[name] = (translated.compare, translated.repr, translated.hash)
            continue
        if _stock_mutable_raises(value):
            _mutable_default_or_raise(name, value)
            continue
        if _needs_factory_default(value):
            factories.append((name, _deepcopy_factory(value)))
            namespace[name] = _PLACEHOLDER
            continue
        namespace[name] = value
    for key, value in cls.__dict__.items():
        if key in names or key in _SALIX_MEMBERS:
            continue
        if key == "__annotations_cache__":
            continue
        if key == "__annotate_func__" and value is None:
            continue
        if key in ("__setattr__", "__delattr__") and value is getattr(object, key):
            continue
        if key == "__hash__" and value is None and eq:
            continue
        if key.startswith("__struct_") or key.startswith("_struct_"):
            continue
        namespace[key] = value
    own_annotations = inspect.get_annotations(cls)
    inherited_fields = {
        name: entry
        for base in reversed(struct.__mro__[1:])
        for name, entry in base.__dict__.get("__dataclass_fields__", {}).items()
    }
    inherited_defaults = {
        name: default
        for name, default in [
            *((name, entry.default) for name, entry in inherited_fields.items()),
            *(
                (record.name, record.default)
                for base in filter(is_struct, reversed(cls.__bases__))
                for record in salix.fields(cast(type[Struct], base))
            ),
        ]
        if name in no_init or "__init__" in cls.__dict__
        if default is not salix.MISSING and default is not dataclasses.MISSING
    }
    pseudo_fields = {
        name: _pseudo_field(cls, name, own_annotations[name])
        if name in own_annotations
        else inherited_fields[name]
        for name in dict.fromkeys([*inherited_fields, *own_annotations])
        if name not in names
        and _is_non_field_annotation(
            own_annotations[name] if name in own_annotations else inherited_fields[name].type
        )
    }
    _stash_pseudo_defaults(namespace, pseudo_fields, own_annotations)
    initvar_names, initvar_options = _initvar_plan(pseudo_fields)
    merged = {
        name: factory
        for name, factory in {**inherited_factories, **dict(factories)}.items()
        if namespace.get(name) is _PLACEHOLDER
    }
    if merged:
        namespace["__post_init__"] = _make_post_init(
            list(merged.items()), getattr(cls, "__post_init__", None), initvar_names
        )
    declared = {**default_map, **pseudo_fields}
    kw_only_choices = {
        name: declared[name].kw_only
        if isinstance(declared.get(name), dataclasses.Field)
        else dataclasses.MISSING
        if "__dataclass_params__" in cls.__dict__ or not records[name].kw_only
        else True
        for name in own_annotations
        if name in records or name in initvar_names
    }
    is_exception = issubclass(cls, BaseException)
    new_fields = own_annotations.keys() & set(names) - redeclared
    unfilled = {name for name in new_fields if namespace.get(name, _PLACEHOLDER) is _PLACEHOLDER}
    synthesizes_init = "__init__" not in namespace and (
        no_init
        or initvar_options
        or (
            (init or (is_exception and (unfilled if isinstance(cls.__init__, FunctionType) else new_fields)))
            and (
                kw_only
                or any(isinstance(entry, dataclasses.Field) and entry.kw_only is True for entry in declared.values())
                or redeclared
                or (init and isinstance(cls.__init__, FunctionType))
            )
        )
    )
    own_initvars = own_annotations.keys() & set(initvar_names)
    keyword_only = {
        **_keyword_only_flags(struct),
        **(
            _declared_keyword_only(own_annotations, kw_only_choices, kw_only)
            if synthesizes_init or own_initvars or is_exception
            else {}
        ),
    }
    pseudo_fields.update(
        {name: _with_keyword_only(pseudo_fields[name], keyword_only[name]) for name in own_initvars}
    )
    annotation_map: dict[str, Any] = {}
    for base in reversed(struct.__mro__):
        annotation_map.update(inspect.get_annotations(base))
    field_order = tuple(
        name
        for name in dict.fromkeys([*annotation_map, *names])
        if name in names or name in pseudo_fields
    )
    if synthesizes_init:
        namespace["__init__"] = _make_init(
            [
                _pseudo_init_param(pseudo_fields[name])
                if name in pseudo_fields
                else (
                    name,
                    namespace.get(name, dataclasses.MISSING),
                    keyword_only[name] or (is_exception and not init and name in new_fields),
                    False,
                )
                for name in field_order
                if name not in no_init
                and (name not in pseudo_fields or (name in initvar_names and pseudo_fields[name].init))
            ],
            hasattr(cls, "__post_init__") or bool(merged),
        )
    merged_flags = {
        **_merged_field_flags(struct),
        **field_flags_map,
    }
    hash_restricted = any(
        flags[2] is False or not flags[0] for flags in merged_flags.values()
    )
    compare_restricted = any(not flags[0] for flags in merged_flags.values())
    if eq and compare_restricted:
        namespace["__eq__"] = _make_eq()
    if order and compare_restricted:
        namespace["__lt__"] = _make_ordering("__lt__")
        namespace["__le__"] = _make_ordering("__le__")
        namespace["__gt__"] = _make_ordering("__gt__")
        namespace["__ge__"] = _make_ordering("__ge__")
    if repr and any(not flags[1] for flags in merged_flags.values()):
        namespace["__repr__"] = _make_repr()
    if unsafe_hash or (eq and frozen and hash_restricted):
        namespace["__hash__"] = _make_hash()
    namespace["__dataclass_params__"] = _dataclass_params(init, repr, eq, order, unsafe_hash, frozen, match_args, kw_only)
    namespace["__qualname__"] = cls.__qualname__
    if not names and _called_from_init_subclass(cls):
        return cls

    built = cast(Any, type(cls))(
        cls.__name__,
        cls.__bases__,
        {
            **{key: value for key, value in namespace.items() if key not in names},
            **_specifiers(
                dict.fromkeys(kw_only_choices, dataclasses.MISSING) if is_exception else kw_only_choices,
                namespace,
                {
                    name: _PLACEHOLDER
                    for index, name in enumerate(names)
                    if is_exception and any(keyword_only.values())
                    if not {
                        *namespace,
                        *inherited_defaults,
                        *(entry for entry in names if keyword_only[entry] and (synthesizes_init or entry not in own_annotations)),
                    }.isdisjoint(names[: index + 1])
                }
                | inherited_defaults,
            ),
        },
        frozen=frozen,
        eq=eq,
        order=order,
        repr=repr,
        match_args=match_args,
        weakref=True,
        kw_only=kw_only and not is_exception,
    )
    if match_args:
        built.__match_args__ = tuple(name for name in built.__match_args__ if name not in no_init)  # type: ignore[misc]
    if merged:
        _factories[built] = merged
    if no_init:
        _no_init[built] = frozenset(no_init)
    _field_metadata[built] = {**_field_metadata.get(struct, {}), **field_metadata}
    if merged_flags:
        _merged_flags_cache.pop(built, None)
        _field_flags[built] = merged_flags
    _redeclared[built] = redeclared
    built.__dataclass_fields__ = _merged_dataclass_fields(
        field_order,
        built,
        pseudo_fields,
        keyword_only if is_exception else {record.name: record.kw_only for record in salix.fields(built)},
    )
    _rebind_class_cells(cast(type[Any], built), cls)
    return cast(type[_T], built)
