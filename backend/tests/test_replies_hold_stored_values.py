"""
A reply's fields can hold what the database stores in them.

A reply goes through its response model, and a value of the wrong type makes
the whole reply fail: the record is saved, and every screen that loads it shows
an error. That happened wherever a field was declared as text over a column
that stores a list or a record (a floor plan's points, a plan's locations), and
only for a museum that had filled the field in.
"""

import datetime
import decimal
import enum
import types
import typing
import uuid

import pydantic

# What a reply may declare for a column's type. Dates, ids and amounts are
# commonly sent as text, already converted.
_HOLDS = {
    str: (str,),
    int: (int, float),
    bool: (bool,),
    float: (float,),
    decimal.Decimal: (decimal.Decimal, float, str),
    datetime.date: (datetime.date, str),
    datetime.datetime: (datetime.datetime, str),
    datetime.time: (datetime.time, str),
    uuid.UUID: (uuid.UUID, str),
    dict: (dict, list),
    list: (list,),
    object: (dict, list),  # JSON
}


def _leaves(annotation):
    origin = typing.get_origin(annotation)
    if origin in (typing.Union, types.UnionType):
        return [leaf for part in typing.get_args(annotation) for leaf in _leaves(part)]
    if origin is typing.Annotated:
        return _leaves(typing.get_args(annotation)[0])
    return [origin or annotation]


def _reply_models():
    from app.asgi import _fastapi_app

    found = {}

    def walk(annotation):
        for part in typing.get_args(annotation) or ():
            walk(part)
        if isinstance(annotation, type) and issubclass(annotation, pydantic.BaseModel) and annotation not in found:
            found[annotation] = True
            for field in annotation.model_fields.values():
                walk(field.annotation)

    def routes(items):
        for route in items:
            if getattr(route, "response_model", None):
                walk(route.response_model)
            inner = getattr(route, "original_router", route)
            if inner is not route or hasattr(route, "routes"):
                routes(getattr(inner, "routes", ()) or ())

    routes(_fastapi_app.routes)
    return list(found)


def _stored(tables, fields):
    """The table a reply describes: the one it shares most fields with, if enough."""
    best = max(tables, key=lambda t: (len(fields & tables[t].keys()), -len(tables[t])))
    shared = fields & tables[best].keys()
    return (best, shared) if len(shared) >= 3 and len(shared) >= len(fields) * 0.4 else (None, set())


def test_every_reply_field_holds_its_column():
    import app.models  # noqa: F401  (loads every table)
    from app.database import Base

    tables = {
        m.class_: {c.key: c.columns[0] for c in m.column_attrs}
        for m in Base.registry.mappers
    }
    models = _reply_models()
    compared, wrong = 0, []
    for model in models:
        table, shared = _stored(tables, set(model.model_fields))
        for name in sorted(shared):
            try:
                stored = tables[table][name].type.python_type
            except NotImplementedError:
                continue
            if isinstance(stored, type) and issubclass(stored, enum.Enum):
                stored = str
            declared = [leaf for leaf in _leaves(model.model_fields[name].annotation) if leaf is not type(None)]
            if any(
                leaf in (typing.Any, typing.Literal)
                or (isinstance(leaf, type) and issubclass(leaf, (enum.Enum, pydantic.BaseModel)))
                for leaf in declared
            ):
                continue
            compared += 1
            if not any(leaf in _HOLDS.get(stored, (stored,)) for leaf in declared):
                names = " or ".join(getattr(leaf, "__name__", str(leaf)) for leaf in declared)
                wrong.append(f"{model.__name__}.{name} is {names}; {table.__name__}.{name} stores {stored.__name__}")

    assert len(models) > 300 and compared > 1500, (len(models), compared)
    assert not wrong, "\n".join(wrong)
