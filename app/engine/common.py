"""Utilidades compartidas del motor: hashes canónicos, fechas, hechos y textos."""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import date, datetime
from enum import Enum
from typing import Any

from app.domain.enums import (
    EventType,
    FactKind,
    FactQuality,
    ObsField,
    Priority,
    SourceId,
)
from app.domain.facts import Fact

PRIORITY_RANK = {Priority.URGENT: 0, Priority.IMPORTANT: 1, Priority.INFO: 2}

EVENT_TITLES_ES: dict[str, str] = {
    EventType.PLATFORM_ASSIGNED: "Vía asignada",
    EventType.PLATFORM_CHANGED: "Cambio de vía",
    EventType.DELAY_DETECTED: "Retraso detectado",
    EventType.DELAY_CHANGED: "Cambio en el retraso",
    EventType.DELAY_CLEARED: "Retraso recuperado",
    EventType.TRAIN_CANCELLED: "Tren cancelado",
    EventType.STOP_SKIPPED: "Parada omitida",
    EventType.ACCESSIBILITY_INCIDENT: "Incidencia de accesibilidad",
    EventType.ACCESSIBILITY_REVIEW: "Aviso de accesibilidad en revisión",
    EventType.ASSISTANCE_REMINDER: "Recordatorio de asistencia",
    EventType.DEPARTURE_APPROACHING: "Salida próxima",
    EventType.DESTINATION_APPROACHING: "Llegada a destino próxima",
    EventType.TRAIN_DEPARTED: "Tren en circulación",
    EventType.TRAIN_ARRIVED: "Tren en destino",
    EventType.SOURCE_STALE: "Dato caducado",
    EventType.DATA_CONFLICT: "Datos en conflicto",
    EventType.JOURNEY_COMPLETED: "Acompañamiento completado",
}

SOURCE_LABELS_ES: dict[str, str] = {
    SourceId.RENFE_POSITIONS: "Renfe · posiciones de trenes",
    SourceId.RENFE_TRIP_UPDATES: "Renfe · horarios en tiempo real",
    SourceId.RENFE_ALERTS: "Renfe · avisos",
    SourceId.ADIF_STATION_BOARD: "Adif · tablero de estación",
}


def _default(o: Any) -> Any:
    if isinstance(o, datetime | date):
        return o.isoformat()
    if isinstance(o, Enum):
        return o.value
    if isinstance(o, uuid.UUID):
        return str(o)
    return str(o)


def canon(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), default=_default,
                      ensure_ascii=False)


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def iso(dt: datetime | None) -> str | None:
    return dt.isoformat() if dt else None


def parse_iso(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if dt.tzinfo is None:
        return None
    return dt


def as_uuid(value: Any) -> uuid.UUID:
    return value if isinstance(value, uuid.UUID) else uuid.UUID(str(value))


def ttl_for_field(field: ObsField, settings) -> int:
    return {
        ObsField.POSITION: settings.position_ttl_seconds,
        ObsField.STOP_TIME: settings.trip_update_ttl_seconds,
        ObsField.TRIP_STATUS: settings.trip_update_ttl_seconds,
        ObsField.ALERT: settings.alert_ttl_seconds,
        ObsField.TRACK: settings.adif_board_ttl_seconds,
    }[ObsField(field)]


def ttl_for_source(source: SourceId, settings) -> int:
    return {
        SourceId.RENFE_POSITIONS: settings.position_ttl_seconds,
        SourceId.RENFE_TRIP_UPDATES: settings.trip_update_ttl_seconds,
        SourceId.RENFE_ALERTS: settings.alert_ttl_seconds,
        SourceId.ADIF_STATION_BOARD: settings.adif_board_ttl_seconds,
    }.get(SourceId(source), settings.trip_update_ttl_seconds)


def obs_fact(o, value: Any, now: datetime, kind: FactKind | None = None) -> dict[str, Any]:
    """Hecho a partir de una observación: FRESH si vigente; STALE conserva el valor."""
    fresh = o.valid_until is not None and o.valid_until >= now
    return Fact(
        value=value,
        source=o.source,
        source_ref=o.source_ref,
        source_timestamp=o.source_timestamp,
        observed_at=o.last_observed_at,
        fetched_at=o.last_observed_at,
        valid_until=o.valid_until,
        quality=FactQuality.FRESH if fresh else FactQuality.STALE,
        kind=kind or o.kind,
        coverage=o.coverage,
        mode=o.mode,
        last_known_value=None if fresh else value,
    ).as_json()


def brief(fact_dict: dict[str, Any] | None, /, **extra: Any) -> dict[str, Any]:
    fact_dict = fact_dict or {}
    keys = ("value", "quality", "source", "source_ref", "kind", "valid_until")
    out = {k: fact_dict.get(k) for k in keys}
    out.update(extra)
    return out
