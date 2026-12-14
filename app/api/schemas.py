"""Esquemas Pydantic de entrada y salida de la API v1 (el ORM no se serializa directamente)."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any, Generic, TypeVar

from pydantic import BaseModel, Field, field_validator

from app.auth import Principal, mask_phone
from app.db.models import Communication, Event, Journey, Station, Traveler
from app.domain.enums import (
    AssistanceStatus,
    CommChannel,
    CommKind,
    ContactPermission,
    Priority,
    ServiceStatus,
)
from app.domain.facts import seat_spoken_es

T = TypeVar("T")


class Page(BaseModel, Generic[T]):
    items: list[T]
    next_cursor: str | None = None


# --- Entrada -----------------------------------------------------------------
class TravelerIn(BaseModel):
    first_name: str = Field(min_length=1, max_length=120)
    last_name: str = Field(default="", max_length=120)
    external_ref: str | None = None
    external_ref_issuer: str | None = None
    phone_e164: str | None = Field(default=None, pattern=r"^\+[1-9]\d{6,14}$")
    email: str | None = Field(default=None, max_length=254)
    preferred_language: str = "es-ES"
    accessibility_preferences: dict[str, Any] = {}
    speech_preferences: dict[str, Any] = {}
    notification_preferences: dict[str, Any] = {}
    contact_permission: ContactPermission = ContactPermission.UNKNOWN


class TravelerPatch(BaseModel):
    version: int | None = None
    first_name: str | None = Field(default=None, min_length=1, max_length=120)
    last_name: str | None = None
    phone_e164: str | None = Field(default=None, pattern=r"^\+[1-9]\d{6,14}$")
    email: str | None = None
    preferred_language: str | None = None
    accessibility_preferences: dict[str, Any] | None = None
    speech_preferences: dict[str, Any] | None = None
    notification_preferences: dict[str, Any] | None = None
    service_status: ServiceStatus | None = None
    contact_permission: ContactPermission | None = None


class JourneyIn(BaseModel):
    traveler_id: uuid.UUID
    train_number: str = Field(min_length=1, max_length=20)
    train_type: str = "AVE"
    operator: str = "RENFE"
    origin_station_code: str
    destination_station_code: str
    booked_departure_at: datetime
    booked_arrival_at: datetime
    booking_ref: str | None = None
    ticket_ref: str | None = None
    coach: str | None = None
    seat: str | None = None
    assistance_origin: AssistanceStatus = AssistanceStatus.UNKNOWN
    assistance_destination: AssistanceStatus = AssistanceStatus.UNKNOWN

    @field_validator("booked_departure_at", "booked_arrival_at")
    @classmethod
    def _tz(cls, v: datetime) -> datetime:
        if v.tzinfo is None:
            raise ValueError("Se requiere zona horaria (p. ej. +01:00)")
        return v


class JourneyPatch(BaseModel):
    version: int | None = None
    reason: str = Field(min_length=3, max_length=300)
    coach: str | None = None
    seat: str | None = None
    assistance_origin: AssistanceStatus | None = None
    assistance_destination: AssistanceStatus | None = None
    assistance_meeting_point_origin: str | None = None
    assistance_meeting_point_destination: str | None = None


class ResolveIn(BaseModel):
    approve_service_instance_id: uuid.UUID | None = None


class ClaimIn(BaseModel):
    consumer_id: str = Field(min_length=1, max_length=80)
    limit: int = Field(default=10, ge=1, le=50)


class AckIn(BaseModel):
    lease_token: str
    result: str = "consumed"


class CommIn(BaseModel):
    journey_id: uuid.UUID
    kind: CommKind = CommKind.MANUAL_QUERY
    channel: CommChannel = CommChannel.AGENT_CRM
    priority: Priority = Priority.INFO
    summary: str | None = Field(default=None, max_length=500)


class CommPatch(BaseModel):
    status: str | None = None
    summary: str | None = Field(default=None, max_length=500)
    follow_up: str | None = Field(default=None, max_length=500)


class DemoAdvanceIn(BaseModel):
    minutes: int | None = Field(default=None, ge=1, le=240)
    to_end: bool = False


class DemoResetIn(BaseModel):
    confirm: bool = False


# --- Salida ------------------------------------------------------------------
class TravelerOut(BaseModel):
    id: uuid.UUID
    external_ref: str | None
    first_name: str
    last_name: str
    phone: str | None
    email: str | None
    preferred_language: str
    accessibility_preferences: dict[str, Any]
    speech_preferences: dict[str, Any]
    notification_preferences: dict[str, Any]
    service_status: str
    contact_permission: str
    version: int


def traveler_out(t: Traveler, p: Principal) -> TravelerOut:
    full = p.sees_phone
    return TravelerOut(
        id=t.id,
        external_ref=t.external_ref,
        first_name=t.first_name,
        last_name=t.last_name,
        phone=t.phone_e164 if full else mask_phone(t.phone_e164),
        email=t.email if full else None,
        preferred_language=t.preferred_language,
        accessibility_preferences=t.accessibility_preferences or {},
        speech_preferences=t.speech_preferences or {},
        notification_preferences=t.notification_preferences or {},
        service_status=t.service_status.value,
        contact_permission=t.contact_permission.value,
        version=t.version,
    )


class StationRef(BaseModel):
    id: uuid.UUID
    code: str
    name: str


def _st(s: Station) -> StationRef:
    return StationRef(id=s.id, code=s.code, name=s.name)


class JourneyOut(BaseModel):
    id: uuid.UUID
    traveler_id: uuid.UUID
    booking_ref: str | None
    operator: str
    train_type: str
    train_number: str
    service_date: date | None
    origin: StationRef
    destination: StationRef
    booked_departure_at: datetime
    booked_arrival_at: datetime
    coach: str | None
    seat: str | None
    seat_spoken_es: str | None
    assistance_origin: str
    assistance_destination: str
    match_status: str
    lifecycle: str
    traveler_progress: str
    service_instance_id: uuid.UUID | None
    snapshot_version: int | None
    version: int
    completed_at: datetime | None


class JourneyDetail(JourneyOut):
    facts: dict[str, Any] | None = None
    snapshot_as_of: datetime | None = None
    accessibility_coverage: str | None = None
    match_evidence: dict[str, Any] = {}


def journey_out(j: Journey, detail: bool = False) -> JourneyOut | JourneyDetail:
    snap = j.current_snapshot
    base = dict(
        id=j.id,
        traveler_id=j.traveler_id,
        booking_ref=j.booking_ref,
        operator=j.operator,
        train_type=j.train_type,
        train_number=j.train_number,
        service_date=j.service_date,
        origin=_st(j.origin_station),
        destination=_st(j.destination_station),
        booked_departure_at=j.booked_departure_at,
        booked_arrival_at=j.booked_arrival_at,
        coach=j.coach,
        seat=j.seat,
        seat_spoken_es=seat_spoken_es(j.seat),
        assistance_origin=j.assistance_origin.value,
        assistance_destination=j.assistance_destination.value,
        match_status=j.match_status.value,
        lifecycle=j.lifecycle.value,
        traveler_progress=j.traveler_progress.value,
        service_instance_id=j.service_instance_id,
        snapshot_version=snap.version if snap else None,
        version=j.version,
        completed_at=j.completed_at,
    )
    if not detail:
        return JourneyOut(**base)
    return JourneyDetail(
        **base,
        facts=snap.facts if snap else None,
        snapshot_as_of=snap.as_of if snap else None,
        accessibility_coverage=snap.accessibility_coverage.value if snap else None,
        match_evidence=j.match_evidence or {},
    )


class AttemptOut(BaseModel):
    attempt_no: int
    correlation_id: str
    result: str
    detail: dict[str, Any]
    started_at: datetime
    finished_at: datetime | None


class CommunicationOut(BaseModel):
    id: uuid.UUID
    traveler_id: uuid.UUID
    journey_id: uuid.UUID
    event_id: uuid.UUID | None
    kind: str
    channel: str
    direction: str
    priority: str
    status: str
    mode: str
    simulated: bool
    occurred_at: datetime
    previous: dict[str, Any] | None
    current: dict[str, Any] | None
    delivery_confirmation: str
    summary: str | None
    follow_up: str | None
    proposed_updates: list[Any]
    version: int


class CommunicationDetail(CommunicationOut):
    context_payload: dict[str, Any] | None
    attempts: list[AttemptOut]


def comm_out(c: Communication, detail: bool = False) -> CommunicationOut | CommunicationDetail:
    base = dict(
        id=c.id,
        traveler_id=c.traveler_id,
        journey_id=c.journey_id,
        event_id=c.event_id,
        kind=c.kind.value,
        channel=c.channel.value,
        direction=c.direction.value,
        priority=c.priority.value,
        status=c.status.value,
        mode=c.mode.value,
        simulated=c.mode.value == "DEMO",
        occurred_at=c.occurred_at,
        previous=c.previous,
        current=c.current,
        delivery_confirmation=c.delivery_confirmation.value,
        summary=c.summary,
        follow_up=c.follow_up,
        proposed_updates=c.proposed_updates or [],
        version=c.version,
    )
    if not detail:
        return CommunicationOut(**base)
    return CommunicationDetail(
        **base,
        context_payload=c.context_payload,
        attempts=[
            AttemptOut(
                attempt_no=a.attempt_no,
                correlation_id=a.correlation_id,
                result=a.result,
                detail=a.detail or {},
                started_at=a.started_at,
                finished_at=a.finished_at,
            )
            for a in c.attempts
        ],
    )


class EventOut(BaseModel):
    id: uuid.UUID
    journey_id: uuid.UUID
    type: str
    priority: str
    status: str
    object_key: str
    previous: dict[str, Any] | None
    current: dict[str, Any] | None
    communication_allowed: bool
    occurred_at: datetime


def event_out(e: Event) -> EventOut:
    return EventOut(
        id=e.id,
        journey_id=e.journey_id,
        type=e.type.value,
        priority=e.priority.value,
        status=e.status.value,
        object_key=e.object_key,
        previous=e.previous,
        current=e.current,
        communication_allowed=e.communication_allowed,
        occurred_at=e.occurred_at,
    )


class SourceOut(BaseModel):
    source: str
    label_es: str | None = None
    status: str | None = None
    last_fetch_at: datetime | None = None
    last_ok_at: datetime | None = None
    age_seconds: int | None = None
    coverage: str | None = None
    error: str | None = None
    mode: str | None = None


class IntakeOut(BaseModel):
    status: str
    intake_id: uuid.UUID | None = None
    traveler_id: uuid.UUID | None = None
    journey_id: uuid.UUID | None = None
    errors: list[str] = []
