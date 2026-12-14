"""Alta de viajeros y viajes (SDD §6.1): idempotente, transaccional y auditada."""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from dataclasses import dataclass, field
from typing import Any

import sqlalchemy as sa
from pydantic import AwareDatetime, BaseModel, ConfigDict, ValidationError, field_validator
from sqlalchemy.orm import Session

from app.db.models import (
    AuditLog,
    BookingRevision,
    IntakeMessage,
    Journey,
    Station,
    Traveler,
)
from app.domain.enums import AssistanceStatus, ContactPermission, IntakeStatus, Lifecycle
from app.matching.service import resolve_journey

_E164 = re.compile(r"^\+[1-9]\d{6,14}$")
_PARAM = "booking.v1"


class IntakeError(ValueError):
    def __init__(self, errors: list[str]) -> None:
        super().__init__("; ".join(errors))
        self.errors = errors


class VersionConflict(Exception):
    pass


@dataclass
class IntakeOutcome:
    status: str  # CREATED | DUPLICATE | CONFLICT | REJECTED
    intake_id: uuid.UUID | None = None
    traveler_id: uuid.UUID | None = None
    journey_id: uuid.UUID | None = None
    errors: list[str] = field(default_factory=list)


class TravelerIn(BaseModel):
    model_config = ConfigDict(extra="ignore")
    external_ref: str | None = None
    first_name: str
    last_name: str = ""
    phone_e164: str | None = None
    email: str | None = None
    preferred_language: str = "es-ES"
    contact_permission: ContactPermission = ContactPermission.UNKNOWN
    accessibility_preferences: dict[str, Any] = {}
    speech_preferences: dict[str, Any] = {}
    notification_preferences: dict[str, Any] = {}

    @field_validator("first_name")
    @classmethod
    def _name(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("first_name obligatorio")
        return v

    @field_validator("phone_e164")
    @classmethod
    def _phone(cls, v: str | None) -> str | None:
        if v is not None and not _E164.match(v):
            raise ValueError("phone_e164 no cumple E.164")
        return v


class JourneyIn(BaseModel):
    model_config = ConfigDict(extra="ignore")
    booking_ref: str | None = None
    ticket_ref: str | None = None
    operator: str = "RENFE"
    train_type: str = "AVE"
    train_number: str
    origin_station_code: str
    destination_station_code: str
    booked_departure_at: AwareDatetime
    booked_arrival_at: AwareDatetime
    coach: str | None = None
    seat: str | None = None
    assistance_origin: AssistanceStatus = AssistanceStatus.UNKNOWN
    assistance_destination: AssistanceStatus = AssistanceStatus.UNKNOWN

    @field_validator("train_number")
    @classmethod
    def _tn(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("train_number obligatorio")
        return v


class BookingV1(BaseModel):
    model_config = ConfigDict(extra="ignore")
    schema_version: str
    external_message_id: str
    sender_ref: str
    traveler: TravelerIn
    journey: JourneyIn

    @field_validator("schema_version")
    @classmethod
    def _sv(cls, v: str) -> str:
        if v != _PARAM:
            raise ValueError(f"schema_version debe ser {_PARAM}")
        return v


def _errs(exc: ValidationError) -> list[str]:
    return [f"{'.'.join(str(x) for x in e['loc'])}: {e['msg']}" for e in exc.errors()]


def _sha(payload: dict) -> str:
    canon = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                       default=str)
    return hashlib.sha256(canon.encode()).hexdigest()


def _audit(session, clock, actor, action, entity, entity_id, changes=None):
    session.add(AuditLog(
        at=clock.now(), actor=actor, action=action, entity_type=entity,
        entity_id=str(entity_id), changes=changes or {},
    ))


def _station(session: Session, code: str, label: str, errors: list[str]) -> Station | None:
    st = session.scalars(sa.select(Station).where(Station.code == code)).first()
    if st is None:
        errors.append(f"{label}: estación desconocida {code!r}")
    return st


def _new_journey(session, j: JourneyIn, traveler_id, origin, dest, intake_id) -> Journey:
    journey = Journey(
        traveler_id=traveler_id, intake_id=intake_id, booking_ref=j.booking_ref,
        ticket_ref=j.ticket_ref, operator=j.operator, train_type=j.train_type,
        train_number=j.train_number, origin_station_id=origin.id,
        destination_station_id=dest.id, booked_departure_at=j.booked_departure_at,
        booked_arrival_at=j.booked_arrival_at, coach=j.coach, seat=j.seat,
        assistance_origin=j.assistance_origin, assistance_destination=j.assistance_destination,
        lifecycle=Lifecycle.PLANNED,
    )
    session.add(journey)
    session.flush()
    return journey


def _check_dates(j: JourneyIn, errors: list[str]) -> None:
    if j.booked_arrival_at <= j.booked_departure_at:
        errors.append("journey: la llegada debe ser posterior a la salida")


def _revision(session, journey: Journey, author: str, reason: str) -> None:
    session.add(BookingRevision(
        journey_id=journey.id, revision=1, reason=reason, author=author,
        fields={
            "train_number": journey.train_number,
            "booked_departure_at": journey.booked_departure_at.isoformat(),
            "booked_arrival_at": journey.booked_arrival_at.isoformat(),
            "origin_station_id": str(journey.origin_station_id),
            "destination_station_id": str(journey.destination_station_id),
            "coach": journey.coach, "seat": journey.seat,
        },
    ))


def ingest_booking(session: Session, payload: dict, *, actor: str, clock) -> IntakeOutcome:
    sha = _sha(payload)
    sender = payload.get("sender_ref") if isinstance(payload, dict) else None
    msg_id = payload.get("external_message_id") if isinstance(payload, dict) else None
    ids_ok = isinstance(sender, str) and isinstance(msg_id, str) and sender and msg_id

    if ids_ok:
        prev = session.scalars(sa.select(IntakeMessage).where(
            IntakeMessage.sender_ref == sender, IntakeMessage.external_message_id == msg_id
        )).first()
        if prev is not None:
            if prev.payload_sha256 == sha:
                return IntakeOutcome("DUPLICATE", prev.id, prev.traveler_id, prev.journey_id,
                                     list(prev.errors or []))
            return IntakeOutcome(
                "CONFLICT", prev.id, prev.traveler_id, prev.journey_id,
                ["Mismo external_message_id con contenido distinto"],
            )

    def _reject(errors: list[str]) -> IntakeOutcome:
        intake_id = None
        if ids_ok:
            with session.begin_nested():
                msg = IntakeMessage(
                    sender_ref=sender, external_message_id=msg_id, payload_sha256=sha,
                    schema_version=str(payload.get("schema_version", "")),
                    status=IntakeStatus.REJECTED, payload=payload, errors=errors,
                    received_at=clock.now(),
                )
                session.add(msg)
                session.flush()
                intake_id = msg.id
        return IntakeOutcome("REJECTED", intake_id, None, None, errors)

    try:
        booking = BookingV1.model_validate(payload)
    except ValidationError as exc:
        return _reject(_errs(exc))

    errors: list[str] = []
    _check_dates(booking.journey, errors)
    jn = booking.journey
    with session.no_autoflush:
        origin = _station(session, jn.origin_station_code, "origin_station_code", errors)
        dest = _station(session, jn.destination_station_code, "destination_station_code", errors)
    if errors:
        return _reject(errors)

    with session.begin_nested():
        msg = IntakeMessage(
            sender_ref=booking.sender_ref, external_message_id=booking.external_message_id,
            payload_sha256=sha, schema_version=booking.schema_version,
            status=IntakeStatus.ACCEPTED, payload=payload, errors=[], received_at=clock.now(),
        )
        session.add(msg)
        session.flush()
        t = booking.traveler
        traveler = None
        if t.external_ref:
            traveler = session.scalars(sa.select(Traveler).where(
                Traveler.external_ref_issuer == booking.sender_ref,
                Traveler.external_ref == t.external_ref,
            )).first()
        if traveler is None:
            traveler = _make_traveler(session, t, booking.sender_ref if t.external_ref else None,
                                      actor, clock)
        journey = _new_journey(session, jn, traveler.id, origin, dest, msg.id)
        _revision(session, journey, actor, "intake booking.v1")
        msg.traveler_id = traveler.id
        msg.journey_id = journey.id
        _audit(session, clock, actor, "intake.created", "journey", journey.id,
               {"intake_id": str(msg.id), "traveler_id": str(traveler.id)})
        session.flush()
    resolve_journey(session, journey.id, clock=clock, actor=actor)
    return IntakeOutcome("CREATED", msg.id, traveler.id, journey.id, [])


def _make_traveler(session, t: TravelerIn, issuer: str | None, actor: str, clock) -> Traveler:
    traveler = Traveler(
        external_ref_issuer=issuer if t.external_ref else None, external_ref=t.external_ref,
        first_name=t.first_name, last_name=t.last_name, phone_e164=t.phone_e164, email=t.email,
        preferred_language=t.preferred_language, contact_permission=t.contact_permission,
        accessibility_preferences=t.accessibility_preferences,
        speech_preferences=t.speech_preferences,
        notification_preferences=t.notification_preferences,
    )
    session.add(traveler)
    session.flush()
    _audit(session, clock, actor, "traveler.created", "traveler", traveler.id)
    return traveler


def create_traveler(session: Session, data: dict, *, actor: str, clock) -> Traveler:
    try:
        t = TravelerIn.model_validate(data)
    except ValidationError as exc:
        raise IntakeError(_errs(exc)) from exc
    issuer = data.get("external_ref_issuer") or actor
    if t.external_ref and session.scalars(sa.select(Traveler).where(
        Traveler.external_ref_issuer == issuer, Traveler.external_ref == t.external_ref
    )).first():
        raise IntakeError([f"external_ref ya existe para el emisor {issuer!r}"])
    return _make_traveler(session, t, issuer, actor, clock)


_EDITABLE = {
    "first_name", "last_name", "phone_e164", "email", "preferred_language",
    "accessibility_preferences", "speech_preferences", "notification_preferences",
    "service_status", "contact_permission", "permission_evidence_ref",
    "contact_permission_at", "processing_basis_ref",
}


def update_traveler(session: Session, traveler_id, changes: dict, *,
                    expected_version: int | None, actor: str, clock) -> Traveler:
    traveler = session.get(Traveler, traveler_id)
    if traveler is None:
        raise IntakeError([f"Viajero inexistente: {traveler_id}"])
    if expected_version is not None and traveler.version != expected_version:
        raise VersionConflict(
            f"Versión esperada {expected_version}, actual {traveler.version}"
        )
    unknown = set(changes) - _EDITABLE
    if unknown:
        raise IntakeError([f"Campos no editables: {sorted(unknown)}"])
    if changes.get("phone_e164") is not None and not _E164.match(changes["phone_e164"]):
        raise IntakeError(["phone_e164 no cumple E.164"])
    if changes.get("first_name") is not None and not str(changes["first_name"]).strip():
        raise IntakeError(["first_name obligatorio"])
    diff = {}
    for k, v in changes.items():
        if k == "contact_permission" and v is not None:
            v = ContactPermission(v)
        old = getattr(traveler, k)
        if old != v:
            setattr(traveler, k, v)
            diff[k] = "<redactado>" if k in ("phone_e164", "email") else str(v)
    traveler.version = (traveler.version or 1) + 1
    _audit(session, clock, actor, "traveler.updated", "traveler", traveler.id,
           {"fields": sorted(diff), "version": traveler.version})
    session.flush()
    return traveler


def create_journey(session: Session, data: dict, *, actor: str, clock) -> Journey:
    data = dict(data)
    traveler_id = data.pop("traveler_id", None)
    try:
        jn = JourneyIn.model_validate(data)
    except ValidationError as exc:
        raise IntakeError(_errs(exc)) from exc
    errors: list[str] = []
    _check_dates(jn, errors)
    if traveler_id is None or session.get(Traveler, traveler_id) is None:
        errors.append("traveler_id inexistente")
    origin = _station(session, jn.origin_station_code, "origin_station_code", errors)
    dest = _station(session, jn.destination_station_code, "destination_station_code", errors)
    if errors:
        raise IntakeError(errors)
    journey = _new_journey(session, jn, traveler_id, origin, dest, None)
    _revision(session, journey, actor, "alta manual")
    _audit(session, clock, actor, "journey.created", "journey", journey.id,
           {"traveler_id": str(traveler_id)})
    session.flush()
    resolve_journey(session, journey.id, clock=clock, actor=actor)
    return journey
