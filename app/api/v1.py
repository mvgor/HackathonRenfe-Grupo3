"""API v1 (SDD §10). Los módulos ajenos se importan dentro de cada handler."""

from __future__ import annotations

import re
import uuid
from datetime import date
from typing import Any

from fastapi import APIRouter, Body, Depends, Header, Query, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.api import schemas as S
from app.api.common import audit, comm_stmt, journey_stmt, jsonable, mod, paginate, traveler_stmt
from app.auth import (
    ADMIN,
    AGENT,
    READ,
    RESULT,
    WRITE,
    ApiError,
    Principal,
    api_roles,
    get_clock,
    settings_dep,
)
from app.config import Settings
from app.db.models import BookingRevision, Communication, Event, Journey, Traveler
from app.db.session import get_session
from app.domain.enums import CommChannel, CommDirection, CommStatus, Mode

router = APIRouter(prefix="/api/v1")
Limit = Query(default=50, ge=1, le=100)

_IDEM: dict[tuple, tuple[int, Any]] = {}  # caché en memoria de respuestas idempotentes


def _idem_replay(request: Request, p: Principal) -> JSONResponse | None:
    key = request.headers.get("idempotency-key")
    hit = _IDEM.get((p.username, request.url.path, key)) if key else None
    if hit:
        return JSONResponse(hit[1], status_code=hit[0], headers={"Idempotent-Replay": "true"})
    return None


def _idem_store(request: Request, p: Principal, status: int, body: Any) -> None:
    key = request.headers.get("idempotency-key")
    if key:
        _IDEM[(p.username, request.url.path, key)] = (status, jsonable(body))


def _get(session: Session, model, id_: uuid.UUID, what: str):
    obj = session.get(model, id_)
    if obj is None:
        raise ApiError(404, "not_found", f"{what} no encontrado")
    return obj


def _journey(session: Session, id_: uuid.UUID) -> Journey:
    j = session.scalar(
        journey_stmt().where(Journey.id == id_)
    )
    if j is None:
        raise ApiError(404, "not_found", "Viaje no encontrado")
    return j


def _version(if_match: str | None, body_version: int | None) -> int | None:
    if if_match:
        m = re.search(r"\d+", if_match)
        if not m:
            raise ApiError(400, "bad_if_match", "If-Match no válido")
        return int(m.group())
    return body_version


# --- Salud y fuentes ---------------------------------------------------------
@router.get("/sources", response_model=list[S.SourceOut])
def sources(
    session: Session = Depends(get_session),
    clock=Depends(get_clock),
    settings: Settings = Depends(settings_dep),
    _p: Principal = Depends(api_roles(*READ)),
):
    rows = mod("app.engine").sources_status(session, clock=clock, settings=settings)
    out = []
    for r in rows:
        r = {k: (v.value if hasattr(v, "value") else v) for k, v in r.items()}
        out.append(S.SourceOut(**{k: r.get(k) for k in S.SourceOut.model_fields}))
    return out


# --- Altas -------------------------------------------------------------------
@router.post("/intakes", response_model=S.IntakeOut)
def intakes(
    response: Response,
    payload: dict[str, Any] = Body(...),
    session: Session = Depends(get_session),
    clock=Depends(get_clock),
    p: Principal = Depends(api_roles(*WRITE)),
    idempotency_key: str | None = Header(default=None),
):
    o = mod("app.ingestion.service").ingest_booking(session, payload, actor=p.actor, clock=clock)
    response.status_code = {"CREATED": 201, "DUPLICATE": 200, "CONFLICT": 409}.get(o.status, 422)
    return S.IntakeOut(
        status=o.status,
        intake_id=o.intake_id,
        traveler_id=o.traveler_id,
        journey_id=o.journey_id,
        errors=list(o.errors or []),
    )


# --- Viajeros ----------------------------------------------------------------
@router.get("/travelers", response_model=S.Page[S.TravelerOut])
def list_travelers(
    q: str | None = None,
    status: str | None = None,
    limit: int = Limit,
    cursor: str | None = None,
    session: Session = Depends(get_session),
    p: Principal = Depends(api_roles(*READ)),
):
    rows, nxt = paginate(session, traveler_stmt(q, status), limit, cursor)
    return S.Page(items=[S.traveler_out(t, p) for t in rows], next_cursor=nxt)


@router.post("/travelers", response_model=S.TravelerOut, status_code=201)
def create_traveler(
    request: Request,
    body: S.TravelerIn,
    session: Session = Depends(get_session),
    clock=Depends(get_clock),
    p: Principal = Depends(api_roles(*WRITE)),
    idempotency_key: str | None = Header(default=None),
):
    if (r := _idem_replay(request, p)) is not None:
        return r
    ing = mod("app.ingestion.service")
    try:
        t = ing.create_traveler(
            session, body.model_dump(mode="json", exclude_unset=True), actor=p.actor, clock=clock
        )
    except ing.IntakeError as exc:
        raise ApiError(422, "invalid", "; ".join(exc.errors)) from exc
    out = S.traveler_out(t, p)
    _idem_store(request, p, 201, out)
    return out


@router.get("/travelers/{traveler_id}", response_model=S.TravelerOut)
def get_traveler(
    traveler_id: uuid.UUID,
    response: Response,
    session: Session = Depends(get_session),
    p: Principal = Depends(api_roles(*READ)),
):
    t = _get(session, Traveler, traveler_id, "Viajero")
    response.headers["ETag"] = f'"{t.version}"'
    return S.traveler_out(t, p)


@router.patch("/travelers/{traveler_id}", response_model=S.TravelerOut)
def patch_traveler(
    traveler_id: uuid.UUID,
    body: S.TravelerPatch,
    response: Response,
    session: Session = Depends(get_session),
    clock=Depends(get_clock),
    p: Principal = Depends(api_roles(*WRITE)),
    if_match: str | None = Header(default=None),
):
    _get(session, Traveler, traveler_id, "Viajero")
    changes = body.model_dump(mode="json", exclude_unset=True, exclude={"version"})
    ing = mod("app.ingestion.service")
    try:
        t = ing.update_traveler(
            session,
            traveler_id,
            changes,
            expected_version=_version(if_match, body.version),
            actor=p.actor,
            clock=clock,
        )
    except ing.VersionConflict as exc:
        raise ApiError(409, "version_conflict", "El viajero fue modificado por otra persona") from exc
    except ing.IntakeError as exc:
        raise ApiError(422, "invalid", "; ".join(exc.errors)) from exc
    response.headers["ETag"] = f'"{t.version}"'
    return S.traveler_out(t, p)


# --- Viajes ------------------------------------------------------------------
@router.get("/journeys", response_model=S.Page[S.JourneyOut])
def list_journeys(
    date_: date | None = Query(default=None, alias="date"),
    station: str | None = None,
    train: str | None = None,
    lifecycle: str | None = None,
    traveler_id: uuid.UUID | None = None,
    limit: int = Limit,
    cursor: str | None = None,
    session: Session = Depends(get_session),
    _p: Principal = Depends(api_roles(*READ)),
):
    stmt = journey_stmt(date_, station, train, lifecycle, traveler_id)
    rows, nxt = paginate(session, stmt, limit, cursor)
    return S.Page(items=[S.journey_out(j) for j in rows], next_cursor=nxt)


@router.post("/journeys", response_model=S.JourneyOut, status_code=201)
def create_journey(
    request: Request,
    body: S.JourneyIn,
    session: Session = Depends(get_session),
    clock=Depends(get_clock),
    p: Principal = Depends(api_roles(*WRITE)),
    idempotency_key: str | None = Header(default=None),
):
    if (r := _idem_replay(request, p)) is not None:
        return r
    ing = mod("app.ingestion.service")
    data = body.model_dump(mode="json")
    data["traveler_id"] = str(body.traveler_id)
    try:
        j = ing.create_journey(session, data, actor=p.actor, clock=clock)
    except ing.IntakeError as exc:
        raise ApiError(422, "invalid", "; ".join(exc.errors)) from exc
    out = S.journey_out(_journey(session, j.id))
    _idem_store(request, p, 201, out)
    return out


@router.get("/journeys/{journey_id}", response_model=S.JourneyDetail)
def get_journey(
    journey_id: uuid.UUID,
    response: Response,
    session: Session = Depends(get_session),
    _p: Principal = Depends(api_roles(*READ)),
):
    j = _journey(session, journey_id)
    response.headers["ETag"] = f'"{j.version}"'
    return S.journey_out(j, detail=True)


@router.patch("/journeys/{journey_id}", response_model=S.JourneyDetail)
def patch_journey(
    journey_id: uuid.UUID,
    body: S.JourneyPatch,
    session: Session = Depends(get_session),
    clock=Depends(get_clock),
    p: Principal = Depends(api_roles(*WRITE)),
    if_match: str | None = Header(default=None),
):
    j = _journey(session, journey_id)
    expected = _version(if_match, body.version)
    if expected is not None and expected != j.version:
        raise ApiError(409, "version_conflict", "El viaje fue modificado por otra persona")
    changes = body.model_dump(exclude_unset=True, exclude={"version", "reason"})
    for k, v in changes.items():
        setattr(j, k, v)
    j.version += 1
    n = len(session.scalars(select(BookingRevision).where(BookingRevision.journey_id == j.id)).all())
    session.add(
        BookingRevision(
            journey_id=j.id,
            revision=n + 1,
            reason=body.reason,
            fields=jsonable(changes),
            author=p.actor,
        )
    )
    audit(session, clock, p.actor, "journey.revise", "journey", j.id, jsonable(changes))
    session.flush()
    return S.journey_out(j, detail=True)


@router.post("/journeys/{journey_id}/resolve")
def resolve_journey(
    journey_id: uuid.UUID,
    body: S.ResolveIn | None = None,
    session: Session = Depends(get_session),
    clock=Depends(get_clock),
    p: Principal = Depends(api_roles(*WRITE)),
):
    _journey(session, journey_id)
    approve = body.approve_service_instance_id if body else None
    o = mod("app.matching.service").resolve_journey(
        session, journey_id, clock=clock, actor=p.actor, approve_service_instance_id=approve
    )
    return {
        "status": getattr(o.status, "value", o.status),
        "service_instance_id": o.service_instance_id,
        "candidates": jsonable(o.candidates),
    }


@router.get("/journeys/{journey_id}/timeline")
def timeline(
    journey_id: uuid.UUID,
    session: Session = Depends(get_session),
    _p: Principal = Depends(api_roles(*READ)),
):
    _journey(session, journey_id)
    return {"items": jsonable(mod("app.engine").journey_timeline(session, journey_id))}


@router.get("/journeys/{journey_id}/context")
def context(
    journey_id: uuid.UUID,
    session: Session = Depends(get_session),
    clock=Depends(get_clock),
    settings: Settings = Depends(settings_dep),
    _p: Principal = Depends(api_roles(*READ)),
):
    _journey(session, journey_id)
    ctx = mod("app.engine").build_agent_context(session, journey_id, clock=clock, settings=settings)
    return jsonable(ctx)


# --- Eventos y agente --------------------------------------------------------
@router.get("/events", response_model=S.Page[S.EventOut])
def list_events(
    journey_id: uuid.UUID | None = None,
    status: str | None = None,
    type: str | None = None,
    limit: int = Limit,
    cursor: str | None = None,
    session: Session = Depends(get_session),
    _p: Principal = Depends(api_roles(*READ)),
):
    stmt = select(Event).order_by(Event.occurred_at.desc(), Event.id)
    for col, val in ((Event.journey_id, journey_id), (Event.status, status), (Event.type, type)):
        if val:
            stmt = stmt.where(col == val)
    rows, nxt = paginate(session, stmt, limit, cursor)
    return S.Page(items=[S.event_out(e) for e in rows], next_cursor=nxt)


@router.post("/agent/events/claim")
def claim(
    body: S.ClaimIn,
    session: Session = Depends(get_session),
    clock=Depends(get_clock),
    settings: Settings = Depends(settings_dep),
    _p: Principal = Depends(api_roles(*AGENT)),
    idempotency_key: str | None = Header(default=None),
):
    items = mod("app.engine").claim_events(
        session, consumer_id=body.consumer_id, limit=body.limit, clock=clock, settings=settings
    )
    return {"items": jsonable(items)}


@router.post("/agent/events/{outbox_id}/ack", status_code=200)
def ack(
    outbox_id: uuid.UUID,
    body: S.AckIn,
    session: Session = Depends(get_session),
    clock=Depends(get_clock),
    _p: Principal = Depends(api_roles(*AGENT)),
    idempotency_key: str | None = Header(default=None),
):
    eng = mod("app.engine")
    try:
        eng.ack_event(session, outbox_id, lease_token=body.lease_token, result=body.result, clock=clock)
    except eng.LeaseError as exc:
        raise ApiError(409, "lease_error", str(exc) or "Lease no válido o caducado") from exc
    return {"acknowledged": True}


# --- Comunicaciones ----------------------------------------------------------
_TRANSITIONS: dict[str, set[str]] = {
    "DRAFT": {"QUEUED", "SUPPRESSED"},
    "QUEUED": {"LEASED", "SUPPRESSED", "FAILED"},
    "LEASED": {"SUBMITTED", "FAILED", "QUEUED"},
    "SUBMITTED": {"ANSWERED", "FAILED", "UNKNOWN_DELIVERY"},
    "UNKNOWN_DELIVERY": {"ANSWERED", "FAILED", "COMPLETED"},
    "ANSWERED": {"COMPLETED"},
}


def _comm(session: Session, id_: uuid.UUID) -> Communication:
    c = session.scalar(
        select(Communication)
        .options(selectinload(Communication.attempts))
        .where(Communication.id == id_)
    )
    if c is None:
        raise ApiError(404, "not_found", "Comunicación no encontrada")
    return c


@router.get("/communications", response_model=S.Page[S.CommunicationOut])
def list_comms(
    priority: str | None = None,
    channel: str | None = None,
    status: str | None = None,
    journey_id: uuid.UUID | None = None,
    traveler_id: uuid.UUID | None = None,
    limit: int = Limit,
    cursor: str | None = None,
    session: Session = Depends(get_session),
    _p: Principal = Depends(api_roles(*READ)),
):
    rows, nxt = paginate(session, comm_stmt(priority, channel, status, journey_id, traveler_id), limit, cursor)
    return S.Page(items=[S.comm_out(c) for c in rows], next_cursor=nxt)


@router.post("/communications", response_model=S.CommunicationOut, status_code=201)
def create_comm(
    body: S.CommIn,
    session: Session = Depends(get_session),
    clock=Depends(get_clock),
    settings: Settings = Depends(settings_dep),
    p: Principal = Depends(api_roles(*WRITE)),
    idempotency_key: str | None = Header(default=None),
):
    if body.channel == CommChannel.VOICE_LIVE:
        raise ApiError(422, "forbidden_channel", "El canal VOICE_LIVE está prohibido en la beta")
    key = idempotency_key or f"api-{uuid.uuid4()}"
    existing = session.scalar(select(Communication).where(Communication.idempotency_key == key))
    if existing:
        return S.comm_out(existing)
    j = _journey(session, body.journey_id)
    c = Communication(
        traveler_id=j.traveler_id,
        journey_id=j.id,
        kind=body.kind,
        channel=body.channel,
        direction=CommDirection.CRM_TO_AGENT,
        priority=body.priority,
        status=CommStatus.DRAFT,
        mode=settings.mode,
        occurred_at=clock.now(),
        summary=body.summary,
        idempotency_key=key,
    )
    session.add(c)
    audit(session, clock, p.actor, "communication.create", "communication", None, {"journey": str(j.id)})
    session.flush()
    return S.comm_out(c)


@router.get("/communications/{comm_id}", response_model=S.CommunicationDetail)
def get_comm(
    comm_id: uuid.UUID,
    session: Session = Depends(get_session),
    _p: Principal = Depends(api_roles(*READ)),
):
    return S.comm_out(_comm(session, comm_id), detail=True)


@router.patch("/communications/{comm_id}", response_model=S.CommunicationDetail)
def patch_comm(
    comm_id: uuid.UUID,
    body: S.CommPatch,
    session: Session = Depends(get_session),
    clock=Depends(get_clock),
    p: Principal = Depends(api_roles(*WRITE)),
):
    c = _comm(session, comm_id)
    changes = body.model_dump(exclude_unset=True)
    new = changes.pop("status", None)
    if new is not None:
        if new not in _TRANSITIONS.get(c.status.value, set()):
            raise ApiError(409, "invalid_transition", f"Transición {c.status.value} → {new} no permitida")
        c.status = CommStatus(new)
    for k, v in changes.items():
        setattr(c, k, v)
    c.version += 1
    audit(session, clock, p.actor, "communication.patch", "communication", c.id, {"status": new, **changes})
    session.flush()
    return S.comm_out(c, detail=True)


@router.post("/communications/{comm_id}/result", response_model=S.CommunicationDetail)
def comm_result(
    comm_id: uuid.UUID,
    payload: dict[str, Any] = Body(...),
    session: Session = Depends(get_session),
    clock=Depends(get_clock),
    p: Principal = Depends(api_roles(*RESULT)),
    idempotency_key: str | None = Header(default=None),
):
    _comm(session, comm_id)
    try:
        c = mod("app.engine").record_result(session, comm_id, payload, actor=p.actor, clock=clock)
    except ValueError as exc:
        raise ApiError(422, "invalid_result", str(exc)) from exc
    return S.comm_out(_comm(session, c.id), detail=True)


# --- Demo --------------------------------------------------------------------
def _demo_only(settings: Settings = Depends(settings_dep)) -> None:
    if settings.mode is not Mode.DEMO:
        raise ApiError(404, "not_found", "No encontrado")


@router.post("/demo/reset")
def demo_reset(
    body: S.DemoResetIn,
    session: Session = Depends(get_session),
    settings: Settings = Depends(settings_dep),
    _p: Principal = Depends(api_roles(*ADMIN)),
    _m: None = Depends(_demo_only),
):
    if not body.confirm:
        raise ApiError(422, "confirmation_required", "Envía {\"confirm\": true} para reiniciar la demo")
    return jsonable(mod("app.demo.runner").reset(session, settings))


@router.post("/demo/advance")
def demo_advance(
    body: S.DemoAdvanceIn,
    session: Session = Depends(get_session),
    settings: Settings = Depends(settings_dep),
    _p: Principal = Depends(api_roles(*ADMIN)),
    _m: None = Depends(_demo_only),
):
    if body.minutes is None and not body.to_end:
        raise ApiError(422, "invalid", "Indica minutes o to_end")
    return jsonable(
        mod("app.demo.runner").advance(session, settings, minutes=body.minutes, to_end=body.to_end)
    )
