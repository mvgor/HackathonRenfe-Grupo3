"""Contratos entre conectores y motor (SDD §4.6) y frontera de voz (SDD §10.3).

Los conectores producen `NormalizedBatch`; el motor los consume. Nadie más conoce el
formato crudo de una fuente. Las observaciones llevan la identidad ferroviaria TAL COMO
LA PUBLICA LA FUENTE (`RailRef`); resolverla a una instancia de servicio o estación del
CRM es trabajo del motor, de forma conservadora (cero o varias coincidencias = sin dato).

Forma de `NormalizedObservation.value` según `field` (claves siempre presentes; None =
desconocido / no publicado, nunca 0 ni cadena vacía):

POSITION      ref: trip_id, start_date (stop_id/stop_sequence si constan)
    {"lat": float, "lon": float,
     "current_status": "IN_TRANSIT_TO" | "INCOMING_AT" | "STOPPED_AT" | None,
     "stop_id": str | None, "stop_sequence": int | None, "vehicle_label": str | None}

STOP_TIME     ref: trip_id, start_date, stop_id y/o stop_sequence
    {"arrival_time": ISO-8601 UTC | None, "arrival_delay_s": int | None,
     "departure_time": ISO-8601 UTC | None, "departure_delay_s": int | None,
     "schedule_relationship": "SCHEDULED" | "SKIPPED" | "NO_DATA" | None}

TRIP_STATUS   ref: trip_id, start_date
    {"schedule_relationship": "SCHEDULED" | "CANCELED" | "ADDED" | "UNSCHEDULED" | None,
     "delay_s": int | None}

TRACK         ref: station_code (código Adif), direction, train_number, scheduled_at
    {"track": str | None,                       # literal, puede ser alfanumérico
     "track_state": "PUBLISHED" | "NOT_PUBLISHED",
     "board_status": str | None,                # estado publicado en el tablero
     "estimated_at": ISO-8601 UTC | None,       # solo si la columna lo identifica
     "origin_name": str | None, "destination_name": str | None,
     "operator": str | None, "product": str | None}

ALERT         ref: stop_id y/o station_code, trip_id si consta
    {"alert_id": str, "category": IncidentCategory, "network_scope": NetworkScope,
     "header": str | None, "description": str | None, "language": str | None,
     "cause": str | None, "effect": str | None, "url": str | None,
     "active_from": ISO-8601 UTC | None, "active_until": ISO-8601 UTC | None,
     "route_ids": list[str]}
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Protocol

from app.domain.enums import (
    Completeness,
    Coverage,
    Direction,
    FactKind,
    FetchStatus,
    ObsField,
    SourceId,
)


@dataclass(frozen=True)
class SourceScope:
    """Qué se consulta. Los feeds globales no llevan estación; Adif va por estación/sentido."""

    source_id: SourceId
    station_code: str | None = None  # código de estación en el espacio de la fuente
    direction: Direction | None = None

    @property
    def key(self) -> str:
        parts = [self.source_id.value, self.station_code or "*"]
        parts.append(self.direction.value if self.direction else "*")
        return ":".join(parts)


@dataclass
class FetchResult:
    source_id: SourceId
    scope: SourceScope
    request_id: str
    status: FetchStatus
    fetched_at: datetime  # UTC
    http_status: int | None = None
    source_timestamp: datetime | None = None  # UTC, solo si la fuente lo publica
    payload_sha256: str | None = None
    error_code: str | None = None
    retry_after: float | None = None
    latency_ms: int | None = None
    payload: Any = None  # contenido crudo en memoria; nunca se persiste ni se loguea


@dataclass(frozen=True)
class RailRef:
    """Identidad ferroviaria tal como la publica la fuente. Todo opcional."""

    trip_id: str | None = None
    start_date: date | None = None
    train_number: str | None = None  # literal, conserva ceros iniciales
    station_code: str | None = None
    stop_id: str | None = None
    stop_sequence: int | None = None
    direction: Direction | None = None
    scheduled_at: datetime | None = None  # UTC


@dataclass(frozen=True)
class NormalizedObservation:
    source: SourceId
    field: ObsField
    value: dict[str, Any]
    kind: FactKind
    ref: RailRef
    source_ref: str  # evidencia trazable, p. ej. "fixture:board-01:row-7"
    source_timestamp: datetime | None = None  # UTC; None si la fuente no lo da
    coverage: Coverage = Coverage.UNKNOWN


@dataclass(frozen=True)
class RejectedRecord:
    source_ref: str
    reason: str


@dataclass
class NormalizedBatch:
    source_id: SourceId
    scope: SourceScope
    schema_version: str
    completeness: Completeness
    observations: list[NormalizedObservation] = field(default_factory=list)
    rejected: list[RejectedRecord] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


class SourceAdapter(Protocol):
    """Adaptador de fuente. Síncrono en la beta (desviación registrada en ADR)."""

    source_id: SourceId

    def fetch(self, scope: SourceScope) -> FetchResult:
        """Nunca lanza por un fallo de la fuente: devuelve status ERROR/BLOCKED."""
        ...

    def normalize(self, result: FetchResult) -> NormalizedBatch:
        """Solo se llama con status OK o EMPTY_VALID."""
        ...


# --- Frontera de voz ----------------------------------------------------------
class NotEnabledError(RuntimeError):
    """El proveedor real de voz no está habilitado en la beta."""


@dataclass
class VoiceSubmission:
    accepted: bool
    provider_call_id: str | None = None
    provider_call_uuid: str | None = None
    unknown_delivery: bool = False  # timeout tras posible aceptación
    error_code: str | None = None


@dataclass
class VoiceStatus:
    state: str  # "SUBMITTED" | "ANSWERED" | "NOT_ANSWERED" | "FAILED" | "UNKNOWN"
    answered: bool = False
    simulated: bool = True


class VoiceProvider(Protocol):
    name: str

    def submit(self, context: dict[str, Any], idempotency_key: str) -> VoiceSubmission: ...

    def get_status(self, provider_ref: str) -> VoiceStatus: ...

    def handle_result(self, payload: dict[str, Any]) -> dict[str, Any]: ...
