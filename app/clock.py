"""Reloj inyectable (SDD §12). Todo instante de dominio sale de un Clock, nunca de now()."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Protocol

from sqlalchemy.orm import Session

DEMO_CLOCK_KEY = "demo_clock"


class Clock(Protocol):
    def now(self) -> datetime:
        """Instante actual, siempre con zona UTC."""
        ...


class SystemClock:
    def now(self) -> datetime:
        return datetime.now(UTC)


class FixedClock:
    """Reloj manual para pruebas."""

    def __init__(self, at: datetime) -> None:
        self._at = _utc(at)

    def now(self) -> datetime:
        return self._at

    def set(self, at: datetime) -> None:
        self._at = _utc(at)

    def advance(self, **kwargs: float) -> datetime:
        self._at = self._at + timedelta(**kwargs)
        return self._at


class DemoClock:
    """Reloj virtual persistido en la tabla app_state, compartido entre peticiones."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def now(self) -> datetime:
        from app.db.models import AppState

        row = self._session.get(AppState, DEMO_CLOCK_KEY)
        if row is None:
            raise RuntimeError("El reloj demo no está inicializado: ejecuta el reset de la demo")
        return _utc(datetime.fromisoformat(row.value["now"]))

    def set(self, at: datetime) -> None:
        from app.db.models import AppState

        row = self._session.get(AppState, DEMO_CLOCK_KEY)
        value = {"now": _utc(at).isoformat()}
        if row is None:
            self._session.add(AppState(key=DEMO_CLOCK_KEY, value=value))
        else:
            row.value = value
        self._session.flush()


def _utc(at: datetime) -> datetime:
    if at.tzinfo is None:
        raise ValueError("Se requiere un datetime con zona horaria")
    return at.astimezone(UTC)
