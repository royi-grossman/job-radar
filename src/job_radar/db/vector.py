"""The pgvector ``vector(n)`` column type, without the pgvector Python package.

A value is a list of floats. It is sent as the text literal ``'[0.1,0.2]'`` cast to the
column type, and read back from the text form Postgres returns.
"""

from typing import Any

from sqlalchemy import Float, cast
from sqlalchemy.dialects.postgresql.base import ischema_names
from sqlalchemy.engine import Dialect
from sqlalchemy.sql.elements import BindParameter, ColumnElement
from sqlalchemy.types import UserDefinedType

__all__ = ["Vector"]


class Vector(UserDefinedType[list[float]]):
    """``vector(dimensions)``; the cosine distance operator is ``column.cosine_distance(other)``."""

    cache_ok = True

    def __init__(self, dimensions: int) -> None:
        self.dimensions = dimensions

    def get_col_spec(self, **kw: Any) -> str:
        return f"vector({self.dimensions})"

    def bind_processor(self, dialect: Dialect) -> Any:
        def process(value: list[float] | None) -> str | None:
            if value is None:
                return None
            return "[" + ",".join(repr(float(x)) for x in value) + "]"

        return process

    def bind_expression(self, bindvalue: BindParameter[Any]) -> ColumnElement[Any]:
        return cast(bindvalue, self)

    def result_processor(self, dialect: Dialect, coltype: Any) -> Any:
        def process(value: str | list[float] | None) -> list[float] | None:
            if value is None or isinstance(value, list):
                return value
            inner = value.strip().removeprefix("[").removesuffix("]")
            return [float(x) for x in inner.split(",")] if inner else []

        return process

    class comparator_factory(UserDefinedType.Comparator[list[float]]):
        def cosine_distance(self, other: Any) -> Any:
            return self.op("<=>", return_type=Float)(other)


# So that reflection (alembic check) knows the type instead of warning about it.
ischema_names["vector"] = Vector
