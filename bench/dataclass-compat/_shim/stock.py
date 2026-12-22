import copy
import dataclasses
import inspect
from collections.abc import Callable, Iterable
from typing import Any, TypeVar, cast

import salix
from salix import Struct

from .state import (
    _PLACEHOLDER,
    _combined_metaclasses,
    _factories,
    _field_doc_required,
    _field_metadata,
    _is_initvar,
    _merged_field_flags,
    _no_init,
    _redeclared,
    _redeclared_names,
    _replace_refusal,
    _stock_asdict,
    _stock_dataclass,
    _stock_fields,
    _stock_is_dataclass,
    _stock_replace,
)

_T = TypeVar("_T")


def _to_stock(
    cls: type[_T],
    init: bool,
    repr: bool,
    eq: bool,
    order: bool,
    unsafe_hash: bool,
    frozen: bool,
    match_args: bool,
    kw_only: bool,
    slots: bool,
    weakref_slot: bool,
) -> type[_T]:
    return _stock_dataclass(
        cls,
        init=init,
        repr=repr,
        eq=eq,
        order=order,
        unsafe_hash=unsafe_hash,
        frozen=frozen,
        match_args=match_args,
        kw_only=kw_only,
        slots=slots,
        weakref_slot=weakref_slot,
    )


def _builder_for(metaclass: type[Any]) -> type[Any]:
    struct_meta = type(Struct)
    if metaclass is type:
        return struct_meta
    if issubclass(metaclass, struct_meta):
        return metaclass
    cached = _combined_metaclasses.get(metaclass)
    if cached is None:
        cached = _combined_metaclasses[metaclass] = type(
            f"_ShimMeta_{metaclass.__name__}",
            (struct_meta, metaclass),
            {},
        )
    return cached

_SALIX_MEMBERS = frozenset(
    {
        "__dict__",
        "__weakref__",
        "__slots__",
        "__static_attributes__",
        "__classcell__",
    }
)


def is_struct(cls_or_instance: object) -> bool:
    cls = cls_or_instance if isinstance(cls_or_instance, type) else type(cls_or_instance)
    return hasattr(cls, "__struct_fields__")


def is_dataclass(obj: object) -> bool:
    return _stock_is_dataclass(obj) or is_struct(obj)


def _build_field(
    record: salix.Field,
    factory: Callable[[], Any] | None,
    annotation: Any,
    metadata: dict[str, Any],
    init: bool,
    kw_only: bool,
    flags: tuple[bool, bool, bool | None],
) -> dataclasses.Field[Any]:
    compare, repr_flag, hash_flag = flags
    field_kwargs: dict[str, Any] = {
        "default": (
            dataclasses.MISSING
            if factory is not None or record.default is salix.MISSING or record.default is _PLACEHOLDER
            else record.default
        ),
        "default_factory": dataclasses.MISSING if factory is None else factory,
        "init": init,
        "repr": repr_flag,
        "hash": hash_flag,
        "compare": compare,
        "metadata": metadata or ({"extras": record.annotated_metadata} if record.annotated_metadata else {}),
        "kw_only": kw_only,
        **({"doc": None} if _field_doc_required else {}),
    }
    field = dataclasses.Field(**field_kwargs)
    field.name = record.name
    field.type = annotation
    field._field_type = dataclasses._FIELD  # type: ignore[attr-defined]
    return field


def _pseudo_field(cls: type[Any], name: str, annotation: Any) -> dataclasses.Field[Any]:
    return cast(
        dataclasses.Field[Any],
        dataclasses._get_field(cls, name, annotation, dataclasses.MISSING),  # type: ignore[attr-defined]
    )


def _with_keyword_only(pseudo: dataclasses.Field[Any], kw_only: bool) -> dataclasses.Field[Any]:
    changed = copy.copy(pseudo)
    changed.kw_only = kw_only
    return changed


def _initvar_plan(pseudo_fields: dict[str, dataclasses.Field[Any]]) -> tuple[tuple[str, ...], bool]:
    names = tuple(name for name, pseudo in pseudo_fields.items() if _is_initvar(pseudo.type))
    return names, any(not pseudo_fields[name].init for name in names)


def _pseudo_init_param(pseudo: dataclasses.Field[Any]) -> tuple[str, Any, bool, bool]:
    return (pseudo.name, pseudo.default, pseudo.kw_only is True, True)


def _stash_pseudo_defaults(
    namespace: dict[str, Any], pseudo_fields: dict[str, dataclasses.Field[Any]], names: Iterable[str]
) -> None:
    for name in names:
        if name in pseudo_fields:
            namespace.pop(name, None)
            if pseudo_fields[name].default is not dataclasses.MISSING:
                namespace[name] = pseudo_fields[name].default


def _merged_dataclass_fields(
    order: Iterable[str],
    struct: type[Any],
    pseudo_fields: dict[str, dataclasses.Field[Any]],
    keyword_only: dict[str, bool],
) -> dict[str, dataclasses.Field[Any]]:
    declared = {
        **pseudo_fields,
        **{field.name: _with_keyword_only(field, keyword_only[field.name]) for field in fields(struct)},
    }
    return {name: declared[name] for name in order if name in declared}


def _keyword_only_flags(struct: type[Struct]) -> dict[str, bool]:
    declared = getattr(struct, "__dataclass_fields__", {})
    return {
        record.name: field.kw_only is True if isinstance(field, dataclasses.Field) else record.kw_only
        for record in salix.fields(struct)
        for field in (declared.get(record.name, record.default),)
    }


def fields(cls: Any) -> tuple[dataclasses.Field[Any], ...]:
    if not is_struct(cls):
        return _stock_fields(cast(Any, cls))
    struct = cast(type[Struct], cls if isinstance(cls, type) else type(cls))
    factory_map: dict[str, Callable[[], Any]] = {}
    annotation_map: dict[str, Any] = {}
    metadata_map: dict[str, Any] = {}
    no_init_names: set[str] = set()
    redeclared = _redeclared.get(struct)
    if redeclared is None:
        redeclared = _redeclared_names(struct)
        _redeclared[struct] = redeclared
    for base in reversed(struct.__mro__):
        factory_map.update(_factories.get(base, {}))
        annotation_map.update(inspect.get_annotations(base))
        metadata_map.update(_field_metadata.get(base, {}))
        no_init_names.difference_update(_redeclared.get(base, frozenset()))
        no_init_names.update(_no_init.get(base, frozenset()))
    own_factories = _factories.get(struct, {})
    keyword_only = _keyword_only_flags(struct)
    return tuple(
        _build_field(
            record,
            factory_map.get(record.name)
            if record.name in own_factories
            or (record.name not in redeclared and record.default is _PLACEHOLDER)
            else None,
            annotation_map.get(record.name, record.type),
            metadata_map.get(record.name, {}),
            record.name not in no_init_names,
            keyword_only[record.name],
            _merged_field_flags(struct).get(record.name, (True, True, None)),
        )
        for record in salix.fields(struct)
    )


def _asdict_value(value: Any) -> Any:
    if is_dataclass(value) and not isinstance(value, type):
        return asdict(value)
    if isinstance(value, list):
        return [_asdict_value(item) for item in value]
    if isinstance(value, tuple):
        return tuple(_asdict_value(item) for item in value)
    if isinstance(value, dict):
        return {_asdict_value(key): _asdict_value(item) for key, item in value.items()}
    return copy.deepcopy(value)


def asdict(obj: object) -> dict[str, Any]:
    if not is_struct(obj):
        return _stock_asdict(cast(Any, obj))
    return {
        name: _asdict_value(getattr(obj, name))
        for name in cast(type[Struct], type(obj)).__struct_fields__
    }


def replace(obj: _T, /, **changes: Any) -> _T:
    if is_struct(obj):
        struct = cast(type[Struct], type(obj))
        declared = getattr(struct, "__dataclass_fields__", None) or {
            field.name: field for field in fields(struct)
        }
        for entry in declared.values():
            kind = getattr(entry, "_field_type", None)
            if kind is dataclasses._FIELD_CLASSVAR:  # type: ignore[attr-defined]
                continue
            if not entry.init and entry.name in changes:
                raise _replace_refusal(
                    f"field {entry.name} is declared with init=False, it cannot be specified with replace()"
                )
            if (
                kind is dataclasses._FIELD_INITVAR  # type: ignore[attr-defined]
                and entry.init
                and entry.default is dataclasses.MISSING
                and entry.name not in changes
            ):
                raise _replace_refusal(f"InitVar {entry.name!r} must be specified with replace()")
        return cast(
            _T,
            struct(
                **{
                    **{
                        field.name: getattr(obj, field.name)
                        for field in fields(struct)
                        if field.init
                    },
                    **changes,
                }
            ),
        )
    return cast(_T, _stock_replace(cast(Any, obj), **changes))
