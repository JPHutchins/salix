# Known gaps

Where the shim and salix differ from stock dataclasses. CPython's own
`test_dataclasses` measures the gap as a whole; see README.md.

## salix-level

1. **Two unrelated fielded struct bases are refused at class creation**,
   as `dataclass(slots=True)` refuses them. `class Child(Left, Right)`, where
   Left and Right both add fields, raises `TypeError: multiple bases have
   instance lay-out conflict: Left and Right each add fields, and a struct
   keeps its fields in slots, so like dataclass(slots=True) a class can
   extend only one base that adds slots` (measured 2026-10-09, f7cb728).

2. **Dataclass-era pickles do not load**, for example omegaconf's
   `test_pickle_backward_compatibility[2.0.6]`. Structs
   pickle since salix #99; these pickles were written when omegaconf's
   metadata classes were dataclasses, so their state is an instance dict a
   struct does not have. Out of scope by the #13 ruling.

3. **No instance `__dict__`**.
   Stock non-slots dataclasses accept arbitrary instance attributes
   (`obj.extra = 1`); structs are closed. Omegaconf's `to_container` sets
   non-init fields via `setattr`, which fails for fields not in the struct.
   Salix core's builder injects a plain-assignment `__setattr__` divert into
   the class dict (not set_field-backed); declared fields assign correctly
   through it, undeclared ones cannot exist.

4. **A ClassVar or a field name cannot be rebound or deleted on the class**
   (the #134 and #255 rulings). In `test_class_var` and
   `test_class_var_frozen`, `C.z += 1` raises `TypeError: cannot set 'z'
   attribute of struct class 'C': it is a ClassVar, and a class variable is
   a constant` (measured 2026-10-10). Assigning `__bases__` is refused for
   the same reason. Two consequences remain outside salix's reach:
   assigning to a plain (non-struct) mixin that already sits ahead of a
   struct base, as in `Mixin.y = 5`, still shadows that base's field or
   ClassVar; and `type.__setattr__(struct_class, ...)` is refused for every
   name, because CPython refuses it on any class whose metaclass sets its
   own C-level `tp_setattro`.

## shim-level

- `install()` rebinds `dataclasses.FrozenInstanceError` to salix's class.
  Stock dataclasses captures the class into a frozen class's generated
  `__setattr__` at decoration time. So a frozen dataclass decorated before
  `install()` still raises stock's class, which then neither pickles nor
  matches `except dataclasses.FrozenInstanceError`.
- Decorator-level `init=False` raises `NotImplementedError` (field-level
  `init=False` is shimmed).
- A `ClassVar` annotated without a value is left out of the class and of
  `__dataclass_fields__`: salix requires a class variable to carry its
  value. Stock lists it as a pseudo-field with no default.
- InitVar and ClassVar pseudo-fields come from stock's own
  `dataclasses._get_field`, so they follow its rules. A salix-native struct
  base contributes no pseudo-fields, as stock treats any base without
  `__dataclass_fields__`.
- The shim needs Python 3.12+: `_dataclass_params` builds 3.12's
  `_DataclassParams`.
- `inspect.signature` of the synthesized `__init__` shows the `_INIT_UNSET`
  sentinel as parameter defaults instead of the real values (stock shows
  real defaults; mutable/factory defaults have no real value to show).
- `init=False` fields with `default_factory`: the class attribute is a salix
  member descriptor, not the factory result stock stores on the class (the
  instance value is correct).
- `__match_args__` of a subclass includes `init=False` fields (stock excludes
  them), unless it is decorated with `match_args=True`, the default. salix
  replaces a `__match_args__` written in the body with its own, except in a
  first-level class with `match_args=False`. At the first level the replacement
  includes `init=False` fields.
- A hashable-class default with unhashable content (a tuple holding a
  list) is copied per instance, where stock shares one value.
- Annotation-only redeclarations keep non-factory base defaults
  (matching stock's class-attribute inheritance), while factory-backed
  base fields become required; the flags/init/kw_only resets are the
  real behavior to rely on.
- `asdict` recurses through list/dict/tuple containers of structs like
  stock but does not honor `dict_factory` options; `replace` is a
  dict-comprehension `salix.replace` equivalent.
- The ordering rule counts a default on an `init=False` field, which stock
  ignores: CPython's `test_class_marker` errors with `non-default field 'z'
  follows a field with a default`.
- A subclass body's class statement already makes a struct, so salix's
  ordering rule runs before the decorator does. It takes any
  `dataclasses.field()` for a default and does not see
  `@dataclass(kw_only=True)`, so a required field after one, or after an
  inherited default, raises. `_: KW_ONLY` in the body works, except over an
  exception struct, where salix refuses it. The rule holds for a subclass
  without a decorator too, and the fields such a subclass declares count as
  fields, which stock ignores.
- Decorating a class twice with different options puts its `init=False` fields
  into `__match_args__`. A different `kw_only` changes `__match_args__` too, and
  the constructor unless the class already has an `__init__`, written in its
  body or generated by the first decorator. Stock keeps both from the first
  decorator.
- On 3.14 and later `make_dataclass` stays stock, because its `decorator`
  default was bound before `install()`. Over a shimmed base `fields()`
  leaves its own fields out, and construction raises when the base has a
  generated `__init__`: one with keyword-only fields, a docstring or an
  `init=False` field, for example.
- salix refuses keyword-only fields on an exception struct. A dataclass over
  an exception class, with no struct among its bases, therefore stays a stock
  dataclass, and over an exception struct the shim itself keeps the
  keyword-only names, in the generated `__init__` and `__dataclass_fields__`.
  salix's `__match_args__` lists them. If the class has a
  keyword-only field, a field without a value can read as the shim's internal
  placeholder, where salix's ordering rule would refuse the class otherwise:
  one that the class's own `__init__` leaves out, or an `init=False` one.
- salix has no `init=False`, so for `@dataclass(init=False)` the shim decides
  whether the class gets a generated `__init__`. Stock keeps the inherited one,
  which does not take the fields the class adds.
  - Usually the constructor takes the added fields, and one without a default is
    required.
  - Over an exception struct, a generated `__init__` takes them by keyword
    only. With `x: int` and `z: int = field(init=False, default=0)`, `D(x=1)`
    works and `D(1)` raises `TypeError`.
  - Over a base whose `__init__` is written in Python or generated by the shim,
    the class can keep that `__init__`, which does not set the added fields. A
    `default_factory` field then reads as the shim's internal placeholder,
    unless that `__init__` calls `__post_init__`. Over an exception struct with
    a keyword-only field, an added field without a default can read as the
    placeholder too, and leaving it out does not raise.
- The shim does not write stock's generated `__doc__`, the class's
  signature for a body without a docstring: 12 of CPython's 14
  `TestDocString` tests error on its absence.
- A body `__init__` suppresses `__post_init__` and factory fills — the same
  degenerate state stock dataclasses produce (its `init` parameter is ignored
  when the body defines `__init__`, and the generated init that would call
  `__post_init__` is never created).
- Body `__setattr__` hooks that assign through `object.__setattr__` raise
  `TypeError: can't apply this __setattr__ to <cls> object` on CPython 3.12
  with the repo-built salix wheel (salix's C `tp_setattro` is custom and
  `object.__setattr__` refuses non-generic setattro). Measured on 3.14.6 the
  same pattern works on fresh, frozen, and rebuilt shimmed structs — the
  failure is version-dependent. Assignment hooks should go through
  `super().__setattr__` or salix's assignment path; a salix-core follow-up
  could let `object.__setattr__` apply.
