"""Tipos de columna portables entre SQLite y PostgreSQL."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import Enum

import sqlalchemy as sa
from sqlalchemy.types import TypeDecorator


class UTCDateTime(TypeDecorator):
    """Instante con zona. Guarda UTC y SIEMPRE devuelve datetime con tzinfo=UTC.

    SQLite descarta la zona al leer; este tipo la restituye. Rechaza valores naive.
    """

    impl = sa.DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect):  # noqa: ANN001
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("UTCDateTime requiere un datetime con zona horaria")
        return value.astimezone(UTC)

    def process_result_value(self, value: datetime | None, dialect):  # noqa: ANN001
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)


def enum_col(enum_cls: type[Enum]) -> sa.Enum:
    """Enum validado, almacenado como texto con el `value` del miembro."""
    return sa.Enum(
        enum_cls,
        native_enum=False,
        length=40,
        validate_strings=True,
        values_callable=lambda cls: [member.value for member in cls],
    )
