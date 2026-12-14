"""Traducciones al castellano de los enums y formateo de hechos para la UI."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from app.demo.constants import TZ
from app.domain.facts import FACT_KEYS, FACT_LABELS_ES

ES: dict[str, dict[str, str]] = {
    "lifecycle": {
        "DRAFT": "Borrador", "PLANNED": "Planificado", "MONITORING": "Monitorizando",
        "TRAIN_EN_ROUTE": "Tren en circulación", "TRAIN_ARRIVED": "Tren llegado",
        "COMPLETED": "Completado", "CANCELLED": "Cancelado", "ARCHIVED": "Archivado",
    },
    "match": {
        "UNRESOLVED": "Sin resolver", "MATCHED": "Asociado", "AMBIGUOUS": "Ambiguo",
        "MANUAL_VERIFIED": "Verificado manualmente",
    },
    "service": {"ACTIVE": "Activo", "PAUSED": "En pausa", "ARCHIVED": "Archivado"},
    "perm": {"UNKNOWN": "Desconocido", "ALLOWED": "Permitido", "WITHDRAWN": "Retirado"},
    "assist": {
        "UNKNOWN": "Desconocida", "NOT_REQUESTED": "No solicitada",
        "REQUESTED": "Solicitada, no confirmada", "CONFIRMED": "Confirmada",
        "CANCELLED": "Cancelada",
    },
    "progress": {
        "UNKNOWN": "Desconocido", "AT_STATION_REPORTED": "En estación (declarado)",
        "BOARDED_REPORTED": "Embarcado (declarado)",
        "DISEMBARKED_REPORTED": "Desembarcado (declarado)",
    },
    "priority": {"INFO": "Informativa", "IMPORTANT": "Importante", "URGENT": "Urgente"},
    "channel": {
        "AGENT_CRM": "Agente–CRM", "VOICE_MOCK": "Voz simulada", "VOICE_LIVE": "Voz real",
    },
    "kind": {
        "EVENT_NOTICE": "Aviso de evento", "REMINDER": "Recordatorio",
        "MANUAL_QUERY": "Consulta manual", "FOLLOW_UP": "Seguimiento", "SYSTEM_NOTE": "Nota del sistema",
    },
    "comm": {
        "DRAFT": "Borrador", "QUEUED": "En cola", "LEASED": "Reservada por el agente",
        "SUBMITTED": "Enviada (sin respuesta)", "ANSWERED": "Contestada", "COMPLETED": "Completada",
        "FAILED": "Fallida", "SUPPRESSED": "Suprimida", "UNKNOWN_DELIVERY": "Entrega desconocida",
    },
    "delivery": {"UNKNOWN": "Sin confirmar", "ACKNOWLEDGED": "Confirmada", "DECLINED": "Rechazada"},
    "quality": {
        "FRESH": "Vigente", "STALE": "Caducado", "UNKNOWN": "Desconocida",
        "CONFLICT": "En conflicto", "UNAVAILABLE": "No disponible",
    },
    "factkind": {
        "BOOKED": "Reserva", "SCHEDULED": "Programado", "OBSERVED": "Observado",
        "ESTIMATED": "Estimado", "TRAVELER_REPORTED": "Declarado por el viajero",
        "OPERATOR_VERIFIED": "Verificado por operador",
    },
    "coverage": {"PARTIAL": "Parcial", "UNKNOWN": "Desconocida", "CONFIRMED_SCOPE": "Ámbito confirmado"},
    "source": {
        "RENFE_GTFS_STATIC": "Renfe · horarios (GTFS)", "RENFE_POSITIONS": "Renfe · posiciones",
        "RENFE_TRIP_UPDATES": "Renfe · actualizaciones de viaje", "RENFE_ALERTS": "Renfe · avisos",
        "ADIF_STATION_BOARD": "Adif · tablero de estación", "ADIF_STATION_INFO": "Adif · info de estación",
        "ADIF_ASSISTANCE": "Adif · asistencia", "INTAKE": "Alta / reserva", "OPERATOR": "Operador",
    },
    "event": {
        "PLATFORM_ASSIGNED": "Vía asignada", "PLATFORM_CHANGED": "Cambio de vía",
        "DELAY_DETECTED": "Retraso detectado", "DELAY_CHANGED": "Retraso modificado",
        "DELAY_CLEARED": "Retraso resuelto", "TRAIN_CANCELLED": "Tren cancelado",
        "STOP_SKIPPED": "Parada omitida", "ACCESSIBILITY_INCIDENT": "Incidencia de accesibilidad",
        "ACCESSIBILITY_REVIEW": "Posible incidencia de accesibilidad",
        "ASSISTANCE_REMINDER": "Recordatorio de asistencia", "DEPARTURE_APPROACHING": "Salida próxima",
        "DESTINATION_APPROACHING": "Llegada próxima", "TRAIN_DEPARTED": "Tren en marcha",
        "TRAIN_ARRIVED": "Tren llegado", "SOURCE_STALE": "Fuente caducada",
        "DATA_CONFLICT": "Datos en conflicto", "JOURNEY_COMPLETED": "Acompañamiento completado",
    },
    "event_status": {
        "PENDING": "Pendiente", "DISPATCHED": "Despachado", "SUPPRESSED": "Suprimido", "INTERNAL": "Interno",
    },
    "service_status": {"SCHEDULED": "Programado", "CANCELLED": "Cancelado", "STOP_SKIPPED": "Parada omitida"},
    "alert": {
        "CONFIRMED": "Incidencia confirmada", "REVIEW": "Pendiente de revisión",
        "NOT_OBSERVED": "Dejó de publicarse",
    },
    "category": {
        "ELEVATOR_OUTAGE": "Ascensor fuera de servicio", "ESCALATOR_OUTAGE": "Escalera mecánica fuera de servicio",
        "ACCESS_RESTRICTION": "Restricción de acceso", "SERVICE_DISRUPTION": "Perturbación del servicio",
        "OTHER": "Otra", "UNKNOWN": "Sin clasificar",
    },
    "scope": {"CERCANIAS": "Cercanías", "AVLD": "Alta velocidad / Larga distancia", "UNKNOWN": "Sin confirmar"},
    "src_status": {
        "OK": "Operativa", "FRESH": "Operativa", "HEALTHY": "Operativa", "STALE": "Caducada",
        "DEGRADED": "Degradada", "ERROR": "Con error", "DOWN": "No disponible",
        "UNAVAILABLE": "No disponible", "UNKNOWN": "Sin datos", "BLOCKED": "Pendiente de acceso",
        "NEVER": "Sin datos",
    },
    "role": {"admin": "Administrador", "operator": "Operador", "viewer": "Lector", "agent_service": "Servicio de agente"},
    "intake": {"CREATED": "Creado", "DUPLICATE": "Duplicado (sin cambios)", "CONFLICT": "Conflicto", "REJECTED": "Rechazado"},
    "mode": {"DEMO": "Demo", "LIVE": "Live"},
    "lang": {"es-ES": "Castellano", "ca-ES": "Catalán", "gl-ES": "Gallego", "eu-ES": "Euskera", "en-GB": "Inglés"},
    "timeline": {"event": "Evento", "communication": "Comunicación", "snapshot": "Situación"},
}

#: Sufijo de estado → clase CSS del distintivo (siempre acompañado de texto).
OK_STATES = {"OK", "FRESH", "HEALTHY", "MATCHED", "MANUAL_VERIFIED", "ACTIVE", "COMPLETED", "ANSWERED", "CONFIRMED", "ALLOWED", "ACKNOWLEDGED", "CREATED"}
WARN_STATES = {"STALE", "DEGRADED", "AMBIGUOUS", "PENDING", "REVIEW", "IMPORTANT", "SUBMITTED", "UNKNOWN_DELIVERY", "QUEUED", "LEASED", "DUPLICATE", "PAUSED", "NOT_OBSERVED", "CONFLICT", "BLOCKED"}
BAD_STATES = {"ERROR", "FAILED", "URGENT", "CANCELLED", "UNAVAILABLE", "DOWN", "REJECTED", "WITHDRAWN", "DECLINED"}


def es(value: Any, group: str | None = None) -> str:
    if value is None:
        return "—"
    v = getattr(value, "value", value)
    if group and v in ES.get(group, {}):
        return ES[group][v]
    for table in ES.values():
        if v in table:
            return table[v]
    return str(v)


def tone(value: Any) -> str:
    v = str(getattr(value, "value", value))
    return "ok" if v in OK_STATES else "warn" if v in WARN_STATES else "bad" if v in BAD_STATES else "neutral"


def local(dt: datetime | str | None, fmt: str = "%d/%m/%Y %H:%M") -> str:
    if dt is None:
        return "—"
    if isinstance(dt, str):
        try:
            dt = datetime.fromisoformat(dt)
        except ValueError:
            return dt
    if dt.tzinfo is None:
        return dt.isoformat()
    return dt.astimezone(TZ).strftime(fmt)


def hm(dt: datetime | str | None) -> str:
    return local(dt, "%H:%M")


def hms(dt: datetime | str | None) -> str:
    return local(dt, "%H:%M:%S")


def ago(dt: datetime | str | None, now: datetime | None) -> str:
    if dt is None or now is None:
        return "—"
    if isinstance(dt, str):
        dt = datetime.fromisoformat(dt)
    secs = int((now - dt).total_seconds())
    if secs < 0:
        return "en el futuro"
    if secs < 60:
        return f"hace {secs} s"
    if secs < 3600:
        return f"hace {secs // 60} min"
    return f"hace {secs // 3600} h {(secs % 3600) // 60} min"


def delay_text(seconds: Any) -> str:
    if seconds is None:
        return "Desconocido"
    mins = round(seconds / 60)
    return "Sin retraso publicado (0 min)" if mins == 0 else f"{mins:+d} min"


def _fmt_value(key: str, value: Any) -> str:
    if value is None:
        return "No publicada" if key.endswith("track") else "Desconocido"
    if key.endswith("_at"):
        return local(value, "%H:%M (%d/%m)")
    if key.endswith("delay_s"):
        return delay_text(value)
    if key == "train_position" and isinstance(value, dict):
        parts = []
        if value.get("lat") is not None and value.get("lon") is not None:
            parts.append(f"lat {value['lat']}, lon {value['lon']}")
        if value.get("current_status"):
            parts.append(str(value["current_status"]))
        if value.get("stop_id"):
            parts.append(f"parada {value['stop_id']}")
        return " · ".join(parts) or "Sin detalle"
    if key == "service_status":
        return es(value, "service_status")
    return str(value)


def fact_rows(facts: dict[str, Any], now: datetime | None,
              track_blocked: bool = False) -> list[dict[str, Any]]:
    """Una fila por hecho del snapshot, con etiqueta, valor, tipo, fuente, calidad y antigüedad."""
    rows = []
    for key in FACT_KEYS:
        f = facts.get(key) or {}
        quality = f.get("quality") or "UNKNOWN"
        value = f.get("value")
        stale = quality == "STALE"
        last = f.get("last_known_value")
        text = "Caducado: no vigente" if stale else _fmt_value(key, value)
        if track_blocked and key.endswith("track") and value is None and not stale:
            text = "Pendiente de integración con Adif"
        rows.append(
            {
                "key": key,
                "label": FACT_LABELS_ES.get(key, key),
                "text": text,
                "unknown": value is None and not stale,
                "stale": stale,
                "last_known": _fmt_value(key, last) if stale and last is not None else None,
                "kind": es(f["kind"], "factkind") if f.get("kind") else "—",
                "source": es(f["source"], "source") if f.get("source") else "—",
                "quality": es(quality, "quality"),
                "quality_raw": quality,
                "age": ago(f.get("observed_at"), now) if f.get("observed_at") else "Sin observación",
                "conflicting": f.get("conflicting") or [],
                "note": "Posición del tren; no es la ubicación del viajero." if key == "train_position" else f.get("note"),
            }
        )
    return rows


def alert_text(a: dict[str, Any]) -> str:
    st = a.get("status")
    if st == "REVIEW":
        return "Posible incidencia en zona Cercanías, ámbito sin confirmar"
    if st == "CONFIRMED":
        return "Incidencia confirmada"
    if st == "NOT_OBSERVED":
        return "Dejó de publicarse, sin confirmar reparación"
    return es(st, "alert")
