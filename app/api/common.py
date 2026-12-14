"""Utilidades compartidas por la API y la UI: carga perezosa de módulos, consultas, auditoría."""

from __future__ import annotations

import base64
import importlib
from datetime import date, datetime, time, timedelta
from typing import Any

from sqlalchemy import Select, or_, select
from sqlalchemy.orm import Session, joinedload

from app.auth import ApiError
from app.db.models import AuditLog, Communication, Journey, Station, Traveler
from app.demo.constants import TZ
from app.domain.enums import Lifecycle

ACTIVE_LIFECYCLES = (
    Lifecycle.PLANNED,
    Lifecycle.MONITORING,
    Lifecycle.TRAIN_EN_ROUTE,
    Lifecycle.TRAIN_ARRIVED,
)


def mod(name: str):
    """Importa un módulo ajeno bajo demanda; si no existe aún, 503 legible."""
    try:
        return importlib.import_module(name)
    except ImportError as exc:
        raise ApiError(503, "module_unavailable", f"Módulo no disponible: {name}") from exc


def day_bounds(day: date) -> tuple[datetime, datetime]:
    start = datetime.combine(day, time.min, tzinfo=TZ)
    return start, start + timedelta(days=1)


def audit(session: Session, clock, actor: str, action: str, etype: str, eid, changes: dict) -> None:
    session.add(
        AuditLog(
            at=clock.now(),
            actor=actor,
            action=action,
            entity_type=etype,
            entity_id=str(eid) if eid else None,
            changes=changes,
        )
    )


# --- Paginación con cursor simple (desplazamiento opaco) ---------------------
def decode_cursor(cursor: str | None) -> int:
    if not cursor:
        return 0
    try:
        return max(int(base64.urlsafe_b64decode(cursor.encode()).decode()), 0)
    except (ValueError, UnicodeDecodeError) as exc:
        raise ApiError(400, "bad_cursor", "Cursor no válido") from exc


def paginate(session: Session, stmt: Select, limit: int, cursor: str | None):
    offset = decode_cursor(cursor)
    rows = list(session.scalars(stmt.offset(offset).limit(limit + 1)).unique())
    nxt = None
    if len(rows) > limit:
        rows = rows[:limit]
        nxt = base64.urlsafe_b64encode(str(offset + limit).encode()).decode()
    return rows, nxt


# --- Consultas filtradas (las usan API y UI) ----------------------------------
def traveler_stmt(q: str | None = None, status: str | None = None) -> Select:
    stmt = select(Traveler)
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                Traveler.first_name.ilike(like),
                Traveler.last_name.ilike(like),
                Traveler.external_ref.ilike(like),
                Traveler.email.ilike(like),
            )
        )
    if status:
        stmt = stmt.where(Traveler.service_status == status)
    return stmt.order_by(Traveler.created_at, Traveler.id)


def journey_stmt(
    day: date | None = None,
    station: str | None = None,
    train: str | None = None,
    lifecycle: str | None = None,
    traveler_id=None,
) -> Select:
    stmt = select(Journey).options(
        joinedload(Journey.traveler),
        joinedload(Journey.origin_station),
        joinedload(Journey.destination_station),
        joinedload(Journey.current_snapshot),
    )
    if day:
        start, end = day_bounds(day)
        stmt = stmt.where(Journey.booked_departure_at >= start, Journey.booked_departure_at < end)
    if station:
        ids = select(Station.id).where(
            or_(Station.code == station, Station.name.ilike(f"%{station}%"))
        )
        stmt = stmt.where(
            or_(Journey.origin_station_id.in_(ids), Journey.destination_station_id.in_(ids))
        )
    if train:
        stmt = stmt.where(Journey.train_number == train.strip())
    if lifecycle:
        stmt = stmt.where(Journey.lifecycle == lifecycle)
    if traveler_id:
        stmt = stmt.where(Journey.traveler_id == traveler_id)
    return stmt.order_by(Journey.booked_departure_at, Journey.id)


def comm_stmt(
    priority: str | None = None,
    channel: str | None = None,
    status: str | None = None,
    journey_id=None,
    traveler_id=None,
) -> Select:
    stmt = select(Communication).options(
        joinedload(Communication.traveler),
        joinedload(Communication.journey),
        joinedload(Communication.event),
    )
    for col, val in (
        (Communication.priority, priority),
        (Communication.channel, channel),
        (Communication.status, status),
        (Communication.journey_id, journey_id),
        (Communication.traveler_id, traveler_id),
    ):
        if val:
            stmt = stmt.where(col == val)
    return stmt.order_by(Communication.occurred_at.desc(), Communication.id)


def parse_day(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def jsonable(obj: Any) -> Any:
    from fastapi.encoders import jsonable_encoder

    return jsonable_encoder(obj)
