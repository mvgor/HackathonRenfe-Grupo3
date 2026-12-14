"""Outbox, contexto del agente, despacho al proveedor de voz y resultados."""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any

from sqlalchemy import and_, case, func, or_, select

from app.db.models import (
    AuditLog,
    Communication,
    CommunicationAttempt,
    Event,
    Journey,
    JourneySnapshot,
    Outbox,
)
from app.domain.contracts import NotEnabledError, VoiceSubmission
from app.domain.enums import (
    CommChannel,
    CommDirection,
    CommKind,
    CommStatus,
    ContactPermission,
    Coverage,
    DeliveryConfirmation,
    EventStatus,
    EventType,
    Lifecycle,
    OutboxState,
    Priority,
    TravelerProgress,
)
from app.domain.facts import (
    ALERTS_KEY,
    FACT_KEYS,
    NEXT_STOPS_KEY,
    empty_snapshot_facts,
    seat_spoken_es,
)
from app.engine.common import as_uuid, iso

RESTRICTIONS = ["DO_NOT_INVENT_TRACK", "DO_NOT_CONFIRM_ASSISTANCE", "NO_REAL_CALLS"]
#: Claves funcionales de accessibility_preferences que se entregan al agente.
NEED_KEYS = ("technical_aid", "guide_dog", "reduced_mobility", "hearing_difficulty",
             "travels_alone", "luggage")


def accessibility_needs(t, j) -> dict[str, Any]:
    """Necesidades funcionales del viajero; ausente = None (desconocido), nunca False."""
    prefs = t.accessibility_preferences or {}
    out: dict[str, Any] = {k: prefs.get(k) for k in NEED_KEYS}
    out["assistance_requested_origin"] = j.assistance_origin.value if j.assistance_origin else None
    out["assistance_requested_destination"] = (
        j.assistance_destination.value if j.assistance_destination else None)
    return out
REMINDER_TYPES = (EventType.DEPARTURE_APPROACHING, EventType.DESTINATION_APPROACHING)
TRACK_TYPES = (EventType.PLATFORM_ASSIGNED, EventType.PLATFORM_CHANGED)


class LeaseError(Exception):
    """Lease inexistente, caducado o con token distinto."""


class ResultError(ValueError):
    """Resultado de comunicación inválido (communication-result.v1)."""


def _audit(session, now, actor, action, entity_type, entity_id, changes) -> None:
    session.add(AuditLog(id=uuid.uuid4(), at=now, actor=actor, action=action,
                         entity_type=entity_type, entity_id=str(entity_id), changes=changes))


def event_dict(e: Event) -> dict[str, Any]:
    return {
        "id": str(e.id), "journey_id": str(e.journey_id), "type": EventType(e.type).value,
        "priority": Priority(e.priority).value, "status": EventStatus(e.status).value,
        "object_key": e.object_key, "sequence": e.sequence, "previous": e.previous,
        "current": e.current, "evidence_refs": e.evidence_refs,
        "communication_allowed": e.communication_allowed,
        "snapshot_id": str(e.snapshot_id) if e.snapshot_id else None,
        "occurred_at": iso(e.occurred_at), "detected_at": iso(e.detected_at),
    }


# --- Contexto del agente -------------------------------------------------------
def build_agent_context(session, journey_id, *, clock, settings, event=None) -> dict:
    j = session.get(Journey, as_uuid(journey_id))
    if j is None:
        raise LookupError("Viaje inexistente")
    t = j.traveler
    snap = session.get(JourneySnapshot, j.current_snapshot_id) if j.current_snapshot_id else None
    facts = snap.facts if snap else empty_snapshot_facts(settings.mode)
    journey: dict[str, Any] = {
        "train_number": j.train_number, "train_type": j.train_type,
        "origin": j.origin_station.name if j.origin_station else None,
        "destination": j.destination_station.name if j.destination_station else None,
        "coach": j.coach, "seat": j.seat, "seat_spoken_es": seat_spoken_es(j.seat),
        "booked_departure_at": iso(j.booked_departure_at),
        "booked_arrival_at": iso(j.booked_arrival_at),
        "lifecycle": Lifecycle(j.lifecycle).value,
        "traveler_progress": TravelerProgress(j.traveler_progress).value,
    }
    for k in FACT_KEYS:
        journey[k] = facts.get(k)
    journey[ALERTS_KEY] = facts.get(ALERTS_KEY, [])
    journey["assistance_status"] = j.assistance_origin.value if j.assistance_origin else None
    journey["assistance_destination_status"] = (
        j.assistance_destination.value if j.assistance_destination else None)
    journey["accessibility_coverage"] = Coverage(
        snap.accessibility_coverage if snap else Coverage.PARTIAL).value
    from app.engine.project import current_temporal_state
    from app.engine.status import sources_status

    journey["temporal_state"] = current_temporal_state(session, j, clock.now(), settings)
    journey["next_stops"] = facts.get(NEXT_STOPS_KEY) or []
    sources = {s["source"]: {"status": s["status"], "last_ok_at": s["last_ok_at"],
                             "last_fetch_at": s["last_fetch_at"], "error": s["error"]}
               for s in sources_status(session, clock=clock, settings=settings)}
    ctx: dict[str, Any] = {
        "schema_version": "agent-context.v1",
        "mode": settings.mode.value,
        "as_of": iso(clock.now()),
        "journey_id": str(j.id),
        "traveler_id": str(t.id),
        "snapshot_version": snap.version if snap else None,
        "traveler": {
            "first_name": t.first_name, "language": t.preferred_language,
            "speech": dict(t.speech_preferences or {}),
            "accessibility": dict(t.accessibility_preferences or {}),
            "accessibility_needs": accessibility_needs(t, j),
        },
        "sources": sources,
        "journey": journey,
        "event": None,
        "restrictions": list(RESTRICTIONS),
    }
    if event is not None:
        e = event_dict(event) if isinstance(event, Event) else dict(event)
        ctx["event"] = {k: e.get(k) for k in ("type", "priority", "communication_allowed",
                                               "previous", "current")}
    return ctx


# --- Outbox ----------------------------------------------------------------------
_PRIO = case((Outbox.priority == Priority.URGENT, 0),
             (Outbox.priority == Priority.IMPORTANT, 1), else_=2)


def _claim(session, consumer_id: str, limit: int, now, settings) -> list[Outbox]:
    rows = session.scalars(
        select(Outbox).where(
            or_(Outbox.state == OutboxState.PENDING,
                and_(Outbox.state == OutboxState.LEASED, Outbox.lease_until < now)),
            Outbox.available_at <= now,
        ).order_by(_PRIO, Outbox.available_at).limit(limit)
    ).all()
    for r in rows:
        r.state = OutboxState.LEASED
        r.lease_token = str(uuid.uuid4())
        r.lease_until = now + timedelta(seconds=settings.outbox_lease_seconds)
        r.consumer_id = consumer_id
        r.attempts = (r.attempts or 0) + 1
    session.flush()
    return list(rows)


def claim_events(session, *, consumer_id: str, limit: int, clock, settings) -> list[dict]:
    rows = _claim(session, consumer_id, max(1, min(int(limit), 100)), clock.now(), settings)
    return [{
        "outbox_id": str(r.id), "lease_token": r.lease_token, "lease_until": iso(r.lease_until),
        "event": event_dict(r.event),
        "context": build_agent_context(session, r.event.journey_id, clock=clock,
                                       settings=settings, event=r.event),
    } for r in rows]


def ack_event(session, outbox_id, *, lease_token: str, result: str, clock) -> None:
    now = clock.now()
    r = session.get(Outbox, as_uuid(outbox_id))
    if r is None or r.state != OutboxState.LEASED or r.lease_token != lease_token \
            or (r.lease_until is not None and r.lease_until < now):
        raise LeaseError("Lease inválido o caducado")
    failed = str(result).upper() in {"FAILED", "ERROR"}
    r.state = OutboxState.FAILED if failed else OutboxState.DONE
    r.last_error = str(result)[:200] if failed else None
    r.event.status = EventStatus.DISPATCHED
    session.flush()


# --- Despacho ----------------------------------------------------------------------
def _superseded(session, ev: Event, j: Journey) -> str | None:
    if j.lifecycle in (Lifecycle.COMPLETED, Lifecycle.ARCHIVED):
        return "JOURNEY_CLOSED"
    if ev.type in REMINDER_TYPES and j.lifecycle == Lifecycle.CANCELLED:
        return "CANCELLED"
    newer = session.scalar(select(func.count()).select_from(Event).where(
        Event.journey_id == ev.journey_id, Event.object_key == ev.object_key,
        Event.sequence > ev.sequence))
    if newer:
        return "SUPERSEDED"
    if ev.type in TRACK_TYPES and j.current_snapshot_id:
        snap = session.get(JourneySnapshot, j.current_snapshot_id)
        cur = (snap.facts.get(ev.object_key) or {}).get("value") if snap else None
        if cur != (ev.current or {}).get("value"):
            return "SUPERSEDED"
    return None


def _submit(session, comm: Communication, provider, now) -> VoiceSubmission:
    if comm.channel == CommChannel.VOICE_LIVE:
        sub = VoiceSubmission(accepted=False, error_code="VOICE_LIVE_FORBIDDEN")
    else:
        try:
            sub = provider.submit(comm.context_payload or {}, comm.idempotency_key)
        except NotEnabledError:
            sub = VoiceSubmission(accepted=False, error_code="NOT_ENABLED")
        except Exception as exc:
            sub = VoiceSubmission(accepted=False, error_code=type(exc).__name__)
    if sub.accepted:
        comm.status = CommStatus.SUBMITTED
        comm.provider_call_id = sub.provider_call_id
        comm.provider_call_uuid = sub.provider_call_uuid
        result = "SUBMITTED"
    elif sub.unknown_delivery:
        comm.status = CommStatus.UNKNOWN_DELIVERY
        result = "UNKNOWN_DELIVERY"
    else:
        comm.status = CommStatus.FAILED
        result = "FAILED"
    comm.attempts.append(CommunicationAttempt(
        id=uuid.uuid4(), attempt_no=len(comm.attempts) + 1,
        correlation_id=comm.idempotency_key, result=result,
        detail={"provider": getattr(provider, "name", "unknown"), "error_code": sub.error_code,
                "simulated": True},
        started_at=now, finished_at=now,
    ))
    return sub


def _new_comm(session, j: Journey, *, kind, priority, now, ctx, idem, event=None,
              settings) -> Communication:
    comm = Communication(
        id=uuid.uuid4(), traveler_id=j.traveler_id, journey_id=j.id,
        event_id=event.id if event is not None else None, kind=kind,
        channel=CommChannel.VOICE_MOCK, direction=CommDirection.CRM_TO_AGENT,
        priority=priority, status=CommStatus.QUEUED, mode=settings.mode, occurred_at=now,
        context_snapshot_id=j.current_snapshot_id, context_payload=ctx,
        previous=event.previous if event is not None else None,
        current=event.current if event is not None else None,
        idempotency_key=idem, proposed_updates=[],
    )
    session.add(comm)
    return comm


def dispatch_pending(session, provider, *, clock, settings) -> list[Communication]:
    now = clock.now()
    out: list[Communication] = []
    for r in _claim(session, "crm-dispatcher", 100, now, settings):
        ev = r.event
        j = session.get(Journey, ev.journey_id)
        reason = _superseded(session, ev, j)
        if reason is None and j.traveler.contact_permission == ContactPermission.WITHDRAWN:
            reason = "CONTACT_WITHDRAWN"
        if reason:
            r.state, r.last_error, ev.status = OutboxState.SUPPRESSED, reason, EventStatus.SUPPRESSED
            continue
        existing = session.scalars(select(Communication).where(
            Communication.idempotency_key == r.idempotency_key)).first()
        if existing is None:
            kind = CommKind.REMINDER if ev.type in REMINDER_TYPES else CommKind.EVENT_NOTICE
            ctx = build_agent_context(session, j.id, clock=clock, settings=settings, event=ev)
            existing = _new_comm(session, j, kind=kind, priority=ev.priority, now=now, ctx=ctx,
                                 idem=r.idempotency_key, event=ev, settings=settings)
            _submit(session, existing, provider, now)
            out.append(existing)
        r.state, ev.status = OutboxState.DONE, EventStatus.DISPATCHED
    session.flush()
    return out


# --- Simulación, resultados y cierre ----------------------------------------------
def simulate_communication(session, journey_id, *, scenario: str = "answered", actor: str,
                           clock, settings) -> Communication:
    from app.integrations.voice import MockVoiceProvider

    provider = MockVoiceProvider(scenario)
    now = clock.now()
    j = session.get(Journey, as_uuid(journey_id))
    if j is None:
        raise LookupError("Viaje inexistente")
    ctx = build_agent_context(session, j.id, clock=clock, settings=settings)
    comm = _new_comm(session, j, kind=CommKind.MANUAL_QUERY, priority=Priority.INFO, now=now,
                     ctx=ctx, idem=f"manual:{j.id}:{uuid.uuid4()}", settings=settings)
    sub = _submit(session, comm, provider, now)
    if sub.accepted:
        st = provider.get_status(comm.provider_call_id or "")
        comm.status = CommStatus.COMPLETED
        if st.answered:
            comm.delivery_confirmation = DeliveryConfirmation.ACKNOWLEDGED
            comm.summary = "Llamada simulada contestada (interacción ficticia)."
        else:
            comm.summary = "Llamada simulada no contestada (interacción ficticia)."
        comm.attempts.append(CommunicationAttempt(
            id=uuid.uuid4(), attempt_no=len(comm.attempts) + 1,
            correlation_id=comm.idempotency_key, result=st.state,
            detail={"provider": provider.name, "simulated": True},
            started_at=now, finished_at=now))
    _audit(session, now, actor, "communication.simulate", "communication", comm.id,
           {"scenario": scenario, "status": CommStatus(comm.status).value})
    session.flush()
    return comm


PREF_ALLOWLIST = {
    "speech_preferences": {"pace", "repeat_critical_details", "spell_seat", "preferred_voice"},
    "accessibility_preferences": {"visual_assistance_requested", "needs_station_guidance",
                                  "repeat_critical_details"},
    "notification_preferences": {"reminder_minutes"},
}


def _validate_result(payload: dict) -> None:
    errors = []
    if not isinstance(payload, dict):
        raise ResultError("El resultado debe ser un objeto JSON")
    if payload.get("schema_version") != "communication-result.v1":
        errors.append("schema_version debe ser communication-result.v1")
    if not isinstance(payload.get("external_result_id"), str) or not payload["external_result_id"]:
        errors.append("external_result_id obligatorio")
    if payload.get("status") not in {s.value for s in CommStatus}:
        errors.append("status inválido")
    dc = payload.get("delivery_confirmation", "UNKNOWN")
    if dc not in {d.value for d in DeliveryConfirmation}:
        errors.append("delivery_confirmation inválido")
    if not isinstance(payload.get("proposed_updates", []), list):
        errors.append("proposed_updates debe ser una lista")
    if errors:
        raise ResultError("; ".join(errors))


def _apply_update(comm: Communication, upd: Any) -> dict[str, Any]:
    if not isinstance(upd, dict):
        return {"field": None, "value": None, "applied": False, "reason": "FORMATO_INVALIDO"}
    field, value = upd.get("field"), upd.get("value")
    rec = {"field": field, "value": value, "evidence": upd.get("evidence"),
           "kind": upd.get("kind"), "applied": False, "reason": None}
    if field == "traveler_progress":
        try:
            comm.journey.traveler_progress = TravelerProgress(value)
        except ValueError:
            rec["reason"] = "VALOR_INVALIDO"
            return rec
        rec.update(applied=True, reason="DECLARADO_POR_EL_VIAJERO")
        return rec
    group, _, key = str(field).partition(".")
    if key not in PREF_ALLOWLIST.get(group, set()):
        rec["reason"] = "FUERA_DE_ALLOWLIST"
        return rec
    if key == "reminder_minutes" and not (isinstance(value, int) and 0 <= value <= 180):
        rec["reason"] = "VALOR_INVALIDO"
        return rec
    if key not in ("pace", "preferred_voice", "reminder_minutes") and not isinstance(value, bool):
        rec["reason"] = "VALOR_INVALIDO"
        return rec
    t = comm.traveler
    prefs = dict(getattr(t, group) or {})
    prefs[key] = value
    setattr(t, group, prefs)
    t.version = (t.version or 1) + 1
    rec.update(applied=True, reason="ALLOWLIST")
    return rec


def record_result(session, communication_id, payload: dict, *, actor: str,
                  clock) -> Communication:
    now = clock.now()
    comm = session.get(Communication, as_uuid(communication_id))
    if comm is None:
        raise LookupError("Comunicación inexistente")
    _validate_result(payload)
    if comm.result_external_id == payload["external_result_id"]:
        return comm
    comm.status = CommStatus(payload["status"])
    comm.delivery_confirmation = DeliveryConfirmation(
        payload.get("delivery_confirmation", "UNKNOWN"))
    comm.summary = payload.get("summary")
    comm.follow_up = payload.get("follow_up")
    comm.result_external_id = payload["external_result_id"]
    resolved = [_apply_update(comm, u) for u in payload.get("proposed_updates", [])]
    comm.proposed_updates = list(comm.proposed_updates or []) + resolved
    comm.version = (comm.version or 1) + 1
    _audit(session, now, actor, "communication.result", "communication", comm.id,
           {"external_result_id": payload["external_result_id"], "status": payload["status"],
            "proposed_updates": [{k: r[k] for k in ("field", "applied", "reason")}
                                 for r in resolved]})
    session.flush()
    return comm


def complete_journey(session, journey_id, *, actor: str, clock) -> Journey:
    from app.engine.project import EventWriter

    now = clock.now()
    j = session.get(Journey, as_uuid(journey_id))
    if j is None:
        raise LookupError("Viaje inexistente")
    prev = Lifecycle(j.lifecycle).value
    j.lifecycle = Lifecycle.COMPLETED
    j.completed_at = now
    snap = session.get(JourneySnapshot, j.current_snapshot_id) if j.current_snapshot_id else None
    ev = EventWriter(session, j, j.current_snapshot_id, now, snap.mode if snap else None)
    if ev.mode is None:
        from app.config import get_settings

        ev.mode = get_settings().mode
    ev.emit(EventType.JOURNEY_COMPLETED, "lifecycle", Priority.INFO, {"value": prev},
            {"value": Lifecycle.COMPLETED.value, "actor": actor,
             "note": "Cierre del acompañamiento; no implica desembarque"},
            communicable=False)
    _audit(session, now, actor, "journey.complete", "journey", j.id,
           {"lifecycle": [prev, Lifecycle.COMPLETED.value]})
    session.flush()
    return j
