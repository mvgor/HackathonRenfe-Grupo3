"""Estado de las fuentes y cronología de un viaje."""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy import func, select

from app.db.models import Communication, Event, JourneySnapshot, SourceFetch
from app.domain.enums import CommKind, CommStatus, Coverage, EventType, FetchStatus, Priority, SourceId
from app.engine.common import EVENT_TITLES_ES, SOURCE_LABELS_ES, as_uuid, iso, ttl_for_source

MONITORED = (SourceId.RENFE_POSITIONS, SourceId.RENFE_TRIP_UPDATES, SourceId.RENFE_ALERTS,
             SourceId.ADIF_STATION_BOARD)
OK_FETCH = (FetchStatus.OK, FetchStatus.EMPTY_VALID, FetchStatus.NOT_MODIFIED)
STATUS_ES = {"OK": "Operativa", "DEGRADED": "Degradada", "STALE": "Caducada",
             "NEVER": "Sin consultas", "BLOCKED": "Pendiente de acceso"}
BLOCKED_DETAIL_ES = {
    "ADIF_CHANNEL_PENDING": "Pendiente de canal autorizado con Adif",
}


def _sanitize(err: str | None) -> str | None:
    if not err:
        return None
    return re.sub(r"[^A-Za-z0-9_:.\- ]", "", err)[:80] or None


def sources_status(session, *, clock, settings) -> list[dict]:
    now = clock.now()
    out = []
    for src in MONITORED:
        last = session.scalars(select(SourceFetch).where(SourceFetch.source == src)
                               .order_by(SourceFetch.fetched_at.desc()).limit(1)).first()
        last_ok = session.scalar(select(func.max(SourceFetch.fetched_at)).where(
            SourceFetch.source == src, SourceFetch.status.in_(OK_FETCH)))
        if last is None:
            status = "NEVER"
        elif FetchStatus(last.status) is FetchStatus.BLOCKED:
            status = "BLOCKED"
        elif FetchStatus(last.status) not in OK_FETCH:
            status = "DEGRADED"
        elif last_ok is None or (now - last_ok).total_seconds() > ttl_for_source(src, settings):
            status = "STALE"
        else:
            status = "OK"
        out.append({
            "source": src.value,
            "label_es": SOURCE_LABELS_ES.get(src, src.value),
            "status": status,
            "status_es": (BLOCKED_DETAIL_ES.get(last.error_code or "", "Pendiente de acceso autorizado")
                          if status == "BLOCKED" else STATUS_ES[status]),
            "last_fetch_at": iso(last.fetched_at) if last else None,
            "last_ok_at": iso(last_ok),
            "age_seconds": int((now - last_ok).total_seconds()) if last_ok else None,
            "coverage": (Coverage.PARTIAL if src is SourceId.RENFE_ALERTS
                         else Coverage.UNKNOWN).value,
            "error": (_sanitize(last.error_code) if last and status in ("DEGRADED", "BLOCKED")
                      else None),
            "mode": settings.mode.value,
        })
    return out


COMM_KIND_ES = {CommKind.EVENT_NOTICE: "Aviso", CommKind.REMINDER: "Recordatorio",
                CommKind.MANUAL_QUERY: "Consulta manual", CommKind.FOLLOW_UP: "Seguimiento",
                CommKind.SYSTEM_NOTE: "Nota"}
COMM_STATUS_ES = {CommStatus.SUBMITTED: "enviada al simulador", CommStatus.COMPLETED: "completada",
                  CommStatus.ANSWERED: "contestada", CommStatus.FAILED: "fallida",
                  CommStatus.SUPPRESSED: "suprimida", CommStatus.QUEUED: "en cola",
                  CommStatus.UNKNOWN_DELIVERY: "entrega desconocida"}


def _event_title(e: Event) -> str:
    title = EVENT_TITLES_ES.get(EventType(e.type), e.type)
    cur, prev = e.current or {}, e.previous or {}
    t = EventType(e.type)
    if t is EventType.PLATFORM_CHANGED:
        title += f": vía {prev.get('value')} → {cur.get('value')}"
    elif t is EventType.PLATFORM_ASSIGNED:
        title += f": vía {cur.get('value')}"
    elif t in (EventType.DELAY_DETECTED, EventType.DELAY_CHANGED, EventType.DELAY_CLEARED):
        if isinstance(cur.get("value"), int):
            title += f": {round(cur['value'] / 60)} min"
    elif t is EventType.SOURCE_STALE and cur.get("fact"):
        title += f" ({cur['fact']})"
    return title


def journey_timeline(session, journey_id) -> list[dict]:
    jid = as_uuid(journey_id)
    items: list[dict[str, Any]] = []
    for e in session.scalars(select(Event).where(Event.journey_id == jid)).all():
        items.append({"at": iso(e.occurred_at), "type": "event", "title_es": _event_title(e),
                      "detail": {"event_type": EventType(e.type).value, "status": e.status.value,
                                 "object_key": e.object_key, "previous": e.previous,
                                 "current": e.current, "evidence_refs": e.evidence_refs},
                      "priority": Priority(e.priority).value, "ref_id": str(e.id), "_o": 1})
    for c in session.scalars(select(Communication).where(Communication.journey_id == jid)).all():
        title = (f"Comunicación simulada ({COMM_KIND_ES.get(CommKind(c.kind), c.kind)}): "
                 f"{COMM_STATUS_ES.get(CommStatus(c.status), c.status.value)}")
        items.append({"at": iso(c.occurred_at), "type": "communication", "title_es": title,
                      "detail": {"kind": c.kind.value, "status": c.status.value,
                                 "channel": c.channel.value,
                                 "delivery_confirmation": c.delivery_confirmation.value,
                                 "summary": c.summary, "event_id": str(c.event_id)
                                 if c.event_id else None,
                                 "proposed_updates": c.proposed_updates},
                      "priority": Priority(c.priority).value, "ref_id": str(c.id), "_o": 2})
    for s in session.scalars(select(JourneySnapshot).where(
            JourneySnapshot.journey_id == jid)).all():
        items.append({"at": iso(s.as_of), "type": "snapshot",
                      "title_es": f"Hechos del viaje, versión {s.version}",
                      "detail": {"version": s.version}, "priority": None,
                      "ref_id": str(s.id), "_o": 0})
    items.sort(key=lambda i: (i["at"] or "", i["_o"]))
    for i in items:
        i.pop("_o")
    return items
