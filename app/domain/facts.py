"""Contrato de un hecho (SDD §5.5) y forma del snapshot de un viaje.

`JourneySnapshot.facts` es un dict JSON con EXACTAMENTE estas claves. El motor lo
escribe; la API y la UI lo leen. Un hecho sin dato se representa con `unknown_fact`,
nunca omitiendo la clave ni usando 0 / "".

Claves de tipo hecho (`Fact`):
    scheduled_departure_at   ISO UTC, hora programada GTFS en la parada de origen
    scheduled_arrival_at     ISO UTC, hora programada GTFS en la parada de destino
    estimated_departure_at   ISO UTC, ETD en origen
    estimated_arrival_at     ISO UTC, ETA en destino
    departure_delay_s        int (con signo); 0 publicado es distinto de None
    arrival_delay_s          int (con signo)
    departure_track          str literal de la vía en origen
    arrival_track            str literal de la vía en destino
    train_position           {"lat","lon","current_status","stop_id","stop_sequence"}
    service_status           "SCHEDULED" | "CANCELLED" | "STOP_SKIPPED"

Clave de tipo lista:
    alerts                   list[AlertView]
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict

from app.domain.enums import Coverage, FactKind, FactQuality, Mode, SourceId

FACT_KEYS: tuple[str, ...] = (
    "scheduled_departure_at",
    "scheduled_arrival_at",
    "estimated_departure_at",
    "estimated_arrival_at",
    "departure_delay_s",
    "arrival_delay_s",
    "departure_track",
    "arrival_track",
    "train_position",
    "service_status",
)
ALERTS_KEY = "alerts"
#: Claves derivadas (no son `Fact`): estado temporal del viaje y próximas paradas del tren.
TEMPORAL_KEY = "temporal_state"
NEXT_STOPS_KEY = "next_stops"

#: Texto en castellano de cada hecho, para la UI.
FACT_LABELS_ES: dict[str, str] = {
    "scheduled_departure_at": "Salida programada",
    "scheduled_arrival_at": "Llegada programada",
    "estimated_departure_at": "Salida estimada",
    "estimated_arrival_at": "Llegada estimada",
    "departure_delay_s": "Retraso en salida",
    "arrival_delay_s": "Retraso en llegada",
    "departure_track": "Vía de salida",
    "arrival_track": "Vía de llegada",
    "train_position": "Posición del tren",
    "service_status": "Estado del servicio",
}


class Fact(BaseModel):
    model_config = ConfigDict(use_enum_values=True)

    value: Any = None
    source: SourceId | None = None
    source_ref: str | None = None
    source_timestamp: datetime | None = None
    observed_at: datetime | None = None
    fetched_at: datetime | None = None
    valid_until: datetime | None = None
    quality: FactQuality = FactQuality.UNKNOWN
    kind: FactKind | None = None
    coverage: Coverage = Coverage.UNKNOWN
    mode: Mode = Mode.DEMO
    #: En CONFLICT, las evidencias enfrentadas (cada una con value/source/source_ref).
    conflicting: list[dict[str, Any]] | None = None
    #: Último valor conocido cuando el vigente ha caducado; solo para auditoría/UI.
    last_known_value: Any = None
    #: Aclaración de cómo se obtuvo el valor (p. ej. estimación por retraso global).
    note: str | None = None

    def as_json(self) -> dict[str, Any]:
        return self.model_dump(mode="json")


def unknown_fact(mode: Mode, source: SourceId | None = None) -> dict[str, Any]:
    return Fact(mode=mode, source=source).as_json()


class AlertView(BaseModel):
    """Aviso de accesibilidad asociado a un viaje dentro del snapshot."""

    model_config = ConfigDict(use_enum_values=True)

    alert_id: str
    station_id: str | None = None
    station_name: str | None = None
    category: str = "UNKNOWN"
    network_scope: str = "UNKNOWN"
    #: CONFIRMED = ámbito aplicable al viaje; REVIEW = posible, sin confirmar;
    #: NOT_OBSERVED = dejó de publicarse (no implica reparación).
    status: str = "REVIEW"
    header: str | None = None
    description: str | None = None
    coverage: Coverage = Coverage.UNKNOWN
    source: SourceId = SourceId.RENFE_ALERTS
    source_ref: str | None = None
    active_from: datetime | None = None
    active_until: datetime | None = None
    observed_at: datetime | None = None


def empty_snapshot_facts(mode: Mode) -> dict[str, Any]:
    facts: dict[str, Any] = {key: unknown_fact(mode) for key in FACT_KEYS}
    facts[ALERTS_KEY] = []
    facts[TEMPORAL_KEY] = unknown_temporal_state()
    facts[NEXT_STOPS_KEY] = []
    return facts


def unknown_temporal_state() -> dict[str, Any]:
    return {"state": "UNKNOWN", "label_es": "Desconocido", "basis": None, "evidence": None}


def seat_spoken_es(seat: str | None) -> str | None:
    """Locución del asiento: '8A' -> 'ocho, letra A'. No interpreta el asiento como número."""
    if not seat:
        return None
    digits = "".join(ch for ch in seat if ch.isdigit())
    letters = "".join(ch for ch in seat if ch.isalpha()).upper()
    parts: list[str] = []
    if digits:
        parts.append(_number_es(int(digits)))
    if letters:
        parts.append(
            "letra " + " ".join(letters) if len(letters) == 1 else "letras " + " ".join(letters)
        )
    return ", ".join(parts) if parts else None


_UNITS = [
    "cero", "uno", "dos", "tres", "cuatro", "cinco", "seis", "siete", "ocho", "nueve", "diez",
    "once", "doce", "trece", "catorce", "quince", "dieciséis", "diecisiete", "dieciocho",
    "diecinueve", "veinte", "veintiuno", "veintidós", "veintitrés", "veinticuatro",
    "veinticinco", "veintiséis", "veintisiete", "veintiocho", "veintinueve",
]  # fmt: skip
_TENS = {30: "treinta", 40: "cuarenta", 50: "cincuenta", 60: "sesenta", 70: "setenta",
         80: "ochenta", 90: "noventa"}  # fmt: skip


def _number_es(n: int) -> str:
    if n < 30:
        return _UNITS[n]
    if n < 100:
        tens, unit = divmod(n, 10)
        return _TENS[tens * 10] if unit == 0 else f"{_TENS[tens * 10]} y {_UNITS[unit]}"
    return " ".join(_UNITS[int(d)] for d in str(n))
