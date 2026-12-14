"""Modelo de datos (SDD §5). Tres entidades de negocio y tablas auxiliares.

Convenciones: UUID como PK, instantes en UTC (`UTCDateTime`), `Date` para el día de
servicio, texto para identificadores comerciales (conservan ceros), JSON solo para
extensiones y snapshots. Los instantes de dominio los pone quien escribe, con un Clock.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from typing import Any

import sqlalchemy as sa
from sqlalchemy import ForeignKey, Index, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from app.db.types import UTCDateTime, enum_col
from app.domain.enums import (
    AssistanceStatus,
    CommChannel,
    CommDirection,
    CommKind,
    CommStatus,
    ContactPermission,
    Coverage,
    DeliveryConfirmation,
    Direction,
    EventStatus,
    EventType,
    FactKind,
    FetchStatus,
    GtfsImportStatus,
    IdNamespace,
    IncidentCategory,
    IncidentStatus,
    IntakeStatus,
    Lifecycle,
    MappingStatus,
    MatchStatus,
    Mode,
    NetworkScope,
    ObsField,
    OutboxState,
    Priority,
    Role,
    ServiceStatus,
    SourceId,
    TravelerProgress,
)


def _now() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    type_annotation_map = {dict[str, Any]: sa.JSON, list[Any]: sa.JSON}


class IdMixin:
    id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, primary_key=True, default=uuid.uuid4)


class StampMixin:
    """Auditoría técnica (hora real del sistema, no del reloj de dominio)."""

    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=_now)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=_now, onupdate=_now)


class VersionMixin:
    """Control optimista: quien edita incrementa `version` y compara con la recibida."""

    version: Mapped[int] = mapped_column(sa.Integer, default=1)


# =============================================================================
# Entidades de negocio
# =============================================================================
class Traveler(Base, IdMixin, StampMixin, VersionMixin):
    __tablename__ = "travelers"
    __table_args__ = (UniqueConstraint("external_ref_issuer", "external_ref"),)

    #: Emisor que autoriza `external_ref` (sender_ref del intake). Único por emisor.
    external_ref_issuer: Mapped[str | None] = mapped_column(sa.Text)
    external_ref: Mapped[str | None] = mapped_column(sa.Text)
    first_name: Mapped[str] = mapped_column(sa.Text)
    last_name: Mapped[str] = mapped_column(sa.Text, default="")
    phone_e164: Mapped[str | None] = mapped_column(sa.Text)
    email: Mapped[str | None] = mapped_column(sa.Text)
    preferred_language: Mapped[str] = mapped_column(sa.Text, default="es-ES")
    accessibility_preferences: Mapped[dict[str, Any]] = mapped_column(default=dict)
    speech_preferences: Mapped[dict[str, Any]] = mapped_column(default=dict)
    notification_preferences: Mapped[dict[str, Any]] = mapped_column(default=dict)
    service_status: Mapped[ServiceStatus] = mapped_column(
        enum_col(ServiceStatus), default=ServiceStatus.ACTIVE
    )
    contact_permission: Mapped[ContactPermission] = mapped_column(
        enum_col(ContactPermission), default=ContactPermission.UNKNOWN
    )
    permission_evidence_ref: Mapped[str | None] = mapped_column(sa.Text)
    contact_permission_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    processing_basis_ref: Mapped[str | None] = mapped_column(sa.Text)

    journeys: Mapped[list[Journey]] = relationship(back_populates="traveler")

    @property
    def full_name(self) -> str:
        return f"{self.first_name} {self.last_name}".strip()


class Journey(Base, IdMixin, StampMixin, VersionMixin):
    __tablename__ = "journeys"
    __table_args__ = (
        sa.CheckConstraint("booked_arrival_at > booked_departure_at", name="ck_journey_dates"),
        Index("ix_journeys_active", "service_date", "lifecycle"),
        Index("ix_journeys_service_instance", "service_instance_id"),
    )

    traveler_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("travelers.id", ondelete="RESTRICT"))
    booking_ref: Mapped[str | None] = mapped_column(sa.Text)
    ticket_ref: Mapped[str | None] = mapped_column(sa.Text)
    intake_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("intake_messages.id"))
    operator: Mapped[str] = mapped_column(sa.Text, default="RENFE")
    train_type: Mapped[str] = mapped_column(sa.Text, default="AVE")
    train_number: Mapped[str] = mapped_column(sa.Text)
    service_date: Mapped[date | None] = mapped_column(sa.Date)
    origin_station_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("stations.id"))
    destination_station_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("stations.id"))
    #: Datos contractuales: inmutables salvo nueva revisión de reserva auditada.
    booked_departure_at: Mapped[datetime] = mapped_column(UTCDateTime)
    booked_arrival_at: Mapped[datetime] = mapped_column(UTCDateTime)
    coach: Mapped[str | None] = mapped_column(sa.Text)
    seat: Mapped[str | None] = mapped_column(sa.Text)
    assistance_origin: Mapped[AssistanceStatus] = mapped_column(
        enum_col(AssistanceStatus), default=AssistanceStatus.UNKNOWN
    )
    assistance_destination: Mapped[AssistanceStatus] = mapped_column(
        enum_col(AssistanceStatus), default=AssistanceStatus.UNKNOWN
    )
    assistance_meeting_point_origin: Mapped[str | None] = mapped_column(sa.Text)
    assistance_meeting_point_destination: Mapped[str | None] = mapped_column(sa.Text)
    assistance_meeting_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    # --- Asociación ferroviaria (la escribe el matching) ---
    service_instance_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("service_instances.id")
    )
    origin_stop_sequence: Mapped[int | None] = mapped_column(sa.Integer)
    destination_stop_sequence: Mapped[int | None] = mapped_column(sa.Integer)
    match_status: Mapped[MatchStatus] = mapped_column(
        enum_col(MatchStatus), default=MatchStatus.UNRESOLVED
    )
    #: Candidatos y evidencias de la última resolución, para la revisión manual.
    match_evidence: Mapped[dict[str, Any]] = mapped_column(default=dict)

    # --- Estado dinámico (lo escribe el motor) ---
    lifecycle: Mapped[Lifecycle] = mapped_column(enum_col(Lifecycle), default=Lifecycle.PLANNED)
    current_snapshot_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("journey_snapshots.id", use_alter=True, name="fk_journey_current_snapshot")
    )
    traveler_progress: Mapped[TravelerProgress] = mapped_column(
        enum_col(TravelerProgress), default=TravelerProgress.UNKNOWN
    )
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    traveler: Mapped[Traveler] = relationship(back_populates="journeys")
    origin_station: Mapped[Station] = relationship(foreign_keys=[origin_station_id])
    destination_station: Mapped[Station] = relationship(foreign_keys=[destination_station_id])
    service_instance: Mapped[ServiceInstance | None] = relationship()
    current_snapshot: Mapped[JourneySnapshot | None] = relationship(
        foreign_keys=[current_snapshot_id], post_update=True
    )


class Communication(Base, IdMixin, StampMixin, VersionMixin):
    __tablename__ = "communications"
    __table_args__ = (Index("ix_comms_journey", "journey_id", "occurred_at"),)

    traveler_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("travelers.id", ondelete="RESTRICT"))
    journey_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("journeys.id", ondelete="RESTRICT"))
    event_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("events.id"))
    kind: Mapped[CommKind] = mapped_column(enum_col(CommKind))
    channel: Mapped[CommChannel] = mapped_column(enum_col(CommChannel))
    direction: Mapped[CommDirection] = mapped_column(enum_col(CommDirection))
    priority: Mapped[Priority] = mapped_column(enum_col(Priority), default=Priority.INFO)
    status: Mapped[CommStatus] = mapped_column(enum_col(CommStatus), default=CommStatus.DRAFT)
    mode: Mapped[Mode] = mapped_column(enum_col(Mode), default=Mode.DEMO)
    #: Instante de dominio (reloj inyectado) en que se originó la comunicación.
    occurred_at: Mapped[datetime] = mapped_column(UTCDateTime)
    context_snapshot_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("journey_snapshots.id")
    )
    #: Contexto exacto entregado al agente (agent-context.v1). Sin teléfono.
    context_payload: Mapped[dict[str, Any] | None] = mapped_column(sa.JSON)
    payload_version: Mapped[str] = mapped_column(sa.Text, default="agent-context.v1")
    previous: Mapped[dict[str, Any] | None] = mapped_column(sa.JSON)
    current: Mapped[dict[str, Any] | None] = mapped_column(sa.JSON)
    provider_call_id: Mapped[str | None] = mapped_column(sa.Text)
    provider_call_uuid: Mapped[str | None] = mapped_column(sa.Text)
    delivery_confirmation: Mapped[DeliveryConfirmation] = mapped_column(
        enum_col(DeliveryConfirmation), default=DeliveryConfirmation.UNKNOWN
    )
    transcript_ref: Mapped[str | None] = mapped_column(sa.Text)
    summary: Mapped[str | None] = mapped_column(sa.Text)
    follow_up: Mapped[str | None] = mapped_column(sa.Text)
    #: Propuestas de actualización recibidas y su resolución (aplicada / rechazada).
    proposed_updates: Mapped[list[Any]] = mapped_column(default=list)
    #: external_result_id del resultado ya aplicado (idempotencia de resultados).
    result_external_id: Mapped[str | None] = mapped_column(sa.Text)
    idempotency_key: Mapped[str] = mapped_column(sa.Text, unique=True)

    traveler: Mapped[Traveler] = relationship()
    journey: Mapped[Journey] = relationship()
    event: Mapped[Event | None] = relationship()
    attempts: Mapped[list[CommunicationAttempt]] = relationship(
        back_populates="communication", order_by="CommunicationAttempt.attempt_no"
    )


# =============================================================================
# Alta
# =============================================================================
class IntakeMessage(Base, IdMixin, StampMixin):
    __tablename__ = "intake_messages"
    __table_args__ = (UniqueConstraint("sender_ref", "external_message_id"),)

    sender_ref: Mapped[str] = mapped_column(sa.Text)
    external_message_id: Mapped[str] = mapped_column(sa.Text)
    payload_sha256: Mapped[str] = mapped_column(sa.Text)
    schema_version: Mapped[str] = mapped_column(sa.Text)
    status: Mapped[IntakeStatus] = mapped_column(enum_col(IntakeStatus))
    #: Solo datos sintéticos en la beta. Nunca correo crudo real.
    payload: Mapped[dict[str, Any]] = mapped_column(default=dict)
    errors: Mapped[list[Any]] = mapped_column(default=list)
    traveler_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("travelers.id"))
    journey_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("journeys.id", use_alter=True, name="fk_intake_journey")
    )
    received_at: Mapped[datetime] = mapped_column(UTCDateTime)


class BookingRevision(Base, IdMixin, StampMixin):
    __tablename__ = "booking_revisions"
    __table_args__ = (UniqueConstraint("journey_id", "revision"),)

    journey_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("journeys.id", ondelete="CASCADE"))
    revision: Mapped[int] = mapped_column(sa.Integer)
    reason: Mapped[str] = mapped_column(sa.Text)
    fields: Mapped[dict[str, Any]] = mapped_column(default=dict)
    author: Mapped[str] = mapped_column(sa.Text)


# =============================================================================
# Catálogo ferroviario
# =============================================================================
class Station(Base, IdMixin, StampMixin):
    __tablename__ = "stations"

    #: Código canónico del CRM; es el que llega en booking.v1 (origin_station_code).
    code: Mapped[str] = mapped_column(sa.Text, unique=True)
    name: Mapped[str] = mapped_column(sa.Text)
    aliases: Mapped[list[Any]] = mapped_column(default=list)
    lat: Mapped[float | None] = mapped_column(sa.Float)
    lon: Mapped[float | None] = mapped_column(sa.Float)
    adif_url: Mapped[str | None] = mapped_column(sa.Text)
    mapping_status: Mapped[MappingStatus] = mapped_column(
        enum_col(MappingStatus), default=MappingStatus.PENDING_REVIEW
    )
    source_version: Mapped[str | None] = mapped_column(sa.Text)

    identifiers: Mapped[list[StationIdentifier]] = relationship(back_populates="station")


class StationIdentifier(Base, IdMixin):
    """Código de una estación en una fuente (stop_id GTFS, código Adif)."""

    __tablename__ = "station_identifiers"
    __table_args__ = (UniqueConstraint("namespace", "external_id"),)

    station_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("stations.id", ondelete="CASCADE"))
    namespace: Mapped[IdNamespace] = mapped_column(enum_col(IdNamespace))
    external_id: Mapped[str] = mapped_column(sa.Text)

    station: Mapped[Station] = relationship(back_populates="identifiers")


class StationFact(Base, IdMixin, StampMixin):
    """Instalaciones y modalidad de asistencia genérica (no confirmación individual)."""

    __tablename__ = "station_facts"

    station_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("stations.id", ondelete="CASCADE"))
    fact_type: Mapped[str] = mapped_column(sa.Text)  # ASSISTANCE_MODE | FACILITY | ...
    value: Mapped[dict[str, Any]] = mapped_column(default=dict)
    source: Mapped[SourceId] = mapped_column(enum_col(SourceId))
    source_ref: Mapped[str | None] = mapped_column(sa.Text)
    observed_at: Mapped[datetime] = mapped_column(UTCDateTime)
    valid_until: Mapped[datetime | None] = mapped_column(UTCDateTime)


class GtfsImport(Base, IdMixin, StampMixin):
    __tablename__ = "gtfs_imports"

    sha256: Mapped[str] = mapped_column(sa.Text)
    source_ref: Mapped[str] = mapped_column(sa.Text)
    status: Mapped[GtfsImportStatus] = mapped_column(enum_col(GtfsImportStatus))
    imported_at: Mapped[datetime] = mapped_column(UTCDateTime)
    timezone: Mapped[str] = mapped_column(sa.Text, default="Europe/Madrid")
    counts: Mapped[dict[str, Any]] = mapped_column(default=dict)
    error: Mapped[str | None] = mapped_column(sa.Text)


class GtfsStop(Base):
    __tablename__ = "gtfs_stops"

    import_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("gtfs_imports.id", ondelete="CASCADE"), primary_key=True
    )
    stop_id: Mapped[str] = mapped_column(sa.Text, primary_key=True)
    name: Mapped[str] = mapped_column(sa.Text)
    lat: Mapped[float | None] = mapped_column(sa.Float)
    lon: Mapped[float | None] = mapped_column(sa.Float)


class GtfsTrip(Base):
    __tablename__ = "gtfs_trips"
    __table_args__ = (Index("ix_gtfs_trips_short_name", "import_id", "trip_short_name"),)

    import_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("gtfs_imports.id", ondelete="CASCADE"), primary_key=True
    )
    trip_id: Mapped[str] = mapped_column(sa.Text, primary_key=True)
    route_id: Mapped[str] = mapped_column(sa.Text)
    service_id: Mapped[str] = mapped_column(sa.Text)
    trip_short_name: Mapped[str | None] = mapped_column(sa.Text)
    trip_headsign: Mapped[str | None] = mapped_column(sa.Text)
    route_short_name: Mapped[str | None] = mapped_column(sa.Text)


class GtfsStopTime(Base):
    __tablename__ = "gtfs_stop_times"

    import_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("gtfs_imports.id", ondelete="CASCADE"), primary_key=True
    )
    trip_id: Mapped[str] = mapped_column(sa.Text, primary_key=True)
    stop_sequence: Mapped[int] = mapped_column(sa.Integer, primary_key=True)
    stop_id: Mapped[str] = mapped_column(sa.Text)
    #: Segundos desde "mediodía menos 12 h" del día de servicio; puede superar 86400.
    arrival_secs: Mapped[int | None] = mapped_column(sa.Integer)
    departure_secs: Mapped[int | None] = mapped_column(sa.Integer)


class GtfsCalendar(Base):
    __tablename__ = "gtfs_calendars"

    import_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("gtfs_imports.id", ondelete="CASCADE"), primary_key=True
    )
    service_id: Mapped[str] = mapped_column(sa.Text, primary_key=True)
    #: Siete caracteres 0/1, de lunes a domingo.
    weekdays: Mapped[str] = mapped_column(sa.String(7))
    start_date: Mapped[date] = mapped_column(sa.Date)
    end_date: Mapped[date] = mapped_column(sa.Date)


class GtfsCalendarDate(Base):
    __tablename__ = "gtfs_calendar_dates"

    import_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("gtfs_imports.id", ondelete="CASCADE"), primary_key=True
    )
    service_id: Mapped[str] = mapped_column(sa.Text, primary_key=True)
    date: Mapped[date] = mapped_column(sa.Date, primary_key=True)
    exception_type: Mapped[int] = mapped_column(sa.Integer)  # 1 añadido, 2 eliminado


class ServiceInstance(Base, IdMixin, StampMixin):
    """Un tren concreto un día de servicio concreto. La crea el matching."""

    __tablename__ = "service_instances"
    __table_args__ = (UniqueConstraint("service_date", "operator", "gtfs_trip_id"),)

    service_date: Mapped[date] = mapped_column(sa.Date)
    operator: Mapped[str] = mapped_column(sa.Text, default="RENFE")
    train_number: Mapped[str] = mapped_column(sa.Text)
    gtfs_trip_id: Mapped[str] = mapped_column(sa.Text)
    #: Otros trip_id equivalentes (variantes del mismo tren con las mismas horas del viajero).
    alias_trip_ids: Mapped[list[Any]] = mapped_column(default=list)
    import_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("gtfs_imports.id"))

    stops: Mapped[list[ServiceInstanceStop]] = relationship(
        back_populates="service_instance", order_by="ServiceInstanceStop.stop_sequence"
    )


class ServiceInstanceStop(Base):
    """Horario programado materializado en UTC. El motor lee de aquí, no del GTFS."""

    __tablename__ = "service_instance_stops"

    service_instance_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("service_instances.id", ondelete="CASCADE"), primary_key=True
    )
    stop_sequence: Mapped[int] = mapped_column(sa.Integer, primary_key=True)
    stop_id: Mapped[str] = mapped_column(sa.Text)
    station_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("stations.id"))
    scheduled_arrival_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    scheduled_departure_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    service_instance: Mapped[ServiceInstance] = relationship(back_populates="stops")
    station: Mapped[Station | None] = relationship()


# =============================================================================
# Fuentes, observaciones y proyección
# =============================================================================
class SourceFetch(Base, IdMixin):
    __tablename__ = "source_fetches"
    __table_args__ = (Index("ix_fetch_source_time", "source", "fetched_at"),)

    source: Mapped[SourceId] = mapped_column(enum_col(SourceId))
    scope_key: Mapped[str] = mapped_column(sa.Text)
    mode: Mapped[Mode] = mapped_column(enum_col(Mode))
    status: Mapped[FetchStatus] = mapped_column(enum_col(FetchStatus))
    request_id: Mapped[str] = mapped_column(sa.Text)
    http_status: Mapped[int | None] = mapped_column(sa.Integer)
    fetched_at: Mapped[datetime] = mapped_column(UTCDateTime)
    source_timestamp: Mapped[datetime | None] = mapped_column(UTCDateTime)
    payload_sha256: Mapped[str | None] = mapped_column(sa.Text)
    latency_ms: Mapped[int | None] = mapped_column(sa.Integer)
    records_ok: Mapped[int] = mapped_column(sa.Integer, default=0)
    records_rejected: Mapped[int] = mapped_column(sa.Integer, default=0)
    error_code: Mapped[str | None] = mapped_column(sa.Text)  # sin PII


class Observation(Base, IdMixin):
    """Hecho observado e inmutable en su contenido.

    Una re-observación de contenido idéntico NO crea fila: prolonga `last_observed_at`
    y `valid_until` de la existente. Una transición A->B->A sí crea tres filas.
    """

    __tablename__ = "observations"
    __table_args__ = (
        Index("ix_obs_scope", "source", "field", "scope_key", "last_observed_at"),
        Index("ix_obs_service", "service_instance_id", "field"),
    )

    source: Mapped[SourceId] = mapped_column(enum_col(SourceId))
    field: Mapped[ObsField] = mapped_column(enum_col(ObsField))
    kind: Mapped[FactKind] = mapped_column(enum_col(FactKind))
    coverage: Mapped[Coverage] = mapped_column(enum_col(Coverage), default=Coverage.UNKNOWN)
    mode: Mapped[Mode] = mapped_column(enum_col(Mode))

    # Identidad tal como la publicó la fuente (RailRef).
    trip_id: Mapped[str | None] = mapped_column(sa.Text)
    start_date: Mapped[date | None] = mapped_column(sa.Date)
    train_number: Mapped[str | None] = mapped_column(sa.Text)
    station_code: Mapped[str | None] = mapped_column(sa.Text)
    stop_id: Mapped[str | None] = mapped_column(sa.Text)
    stop_sequence: Mapped[int | None] = mapped_column(sa.Integer)
    direction: Mapped[Direction | None] = mapped_column(enum_col(Direction))
    scheduled_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    # Identidad resuelta por el motor (None = no resuelta o ambigua).
    service_instance_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("service_instances.id")
    )
    station_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("stations.id"))
    #: Clave canónica de "lo observado" (qué vía, de qué tren, en qué estación...).
    scope_key: Mapped[str] = mapped_column(sa.Text)

    value: Mapped[dict[str, Any]] = mapped_column(default=dict)
    content_hash: Mapped[str] = mapped_column(sa.Text)
    source_ref: Mapped[str] = mapped_column(sa.Text)
    source_timestamp: Mapped[datetime | None] = mapped_column(UTCDateTime)
    first_observed_at: Mapped[datetime] = mapped_column(UTCDateTime)
    last_observed_at: Mapped[datetime] = mapped_column(UTCDateTime)
    valid_until: Mapped[datetime | None] = mapped_column(UTCDateTime)
    fetch_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("source_fetches.id"))


class AccessibilityIncident(Base, IdMixin, StampMixin):
    __tablename__ = "accessibility_incidents"
    __table_args__ = (UniqueConstraint("source", "external_id"),)

    source: Mapped[SourceId] = mapped_column(enum_col(SourceId))
    external_id: Mapped[str] = mapped_column(sa.Text)
    station_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("stations.id"))
    network_scope: Mapped[NetworkScope] = mapped_column(enum_col(NetworkScope))
    category: Mapped[IncidentCategory] = mapped_column(enum_col(IncidentCategory))
    coverage: Mapped[Coverage] = mapped_column(enum_col(Coverage), default=Coverage.UNKNOWN)
    status: Mapped[IncidentStatus] = mapped_column(enum_col(IncidentStatus))
    #: Aviso original tal como se publicó (texto, periodo, entidades afectadas).
    evidence: Mapped[dict[str, Any]] = mapped_column(default=dict)
    content_hash: Mapped[str] = mapped_column(sa.Text)
    active_from: Mapped[datetime | None] = mapped_column(UTCDateTime)
    active_until: Mapped[datetime | None] = mapped_column(UTCDateTime)
    first_observed_at: Mapped[datetime] = mapped_column(UTCDateTime)
    last_observed_at: Mapped[datetime] = mapped_column(UTCDateTime)

    station: Mapped[Station | None] = relationship()


class JourneySnapshot(Base, IdMixin):
    """Proyección versionada de los hechos de un viaje (forma en domain/facts.py)."""

    __tablename__ = "journey_snapshots"
    __table_args__ = (UniqueConstraint("journey_id", "version"),)

    journey_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("journeys.id", ondelete="CASCADE"))
    version: Mapped[int] = mapped_column(sa.Integer)
    mode: Mapped[Mode] = mapped_column(enum_col(Mode))
    as_of: Mapped[datetime] = mapped_column(UTCDateTime)
    facts: Mapped[dict[str, Any]] = mapped_column(default=dict)
    accessibility_coverage: Mapped[Coverage] = mapped_column(
        enum_col(Coverage), default=Coverage.PARTIAL
    )
    #: Hash semántico (valores y calidades, sin fetched_at) para no versionar ruido.
    semantic_hash: Mapped[str] = mapped_column(sa.Text)


# =============================================================================
# Eventos, outbox y comunicaciones
# =============================================================================
class Event(Base, IdMixin):
    __tablename__ = "events"
    __table_args__ = (Index("ix_events_journey_type", "journey_id", "type"),)

    journey_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("journeys.id", ondelete="CASCADE"))
    type: Mapped[EventType] = mapped_column(enum_col(EventType))
    priority: Mapped[Priority] = mapped_column(enum_col(Priority))
    status: Mapped[EventStatus] = mapped_column(enum_col(EventStatus))
    mode: Mapped[Mode] = mapped_column(enum_col(Mode))
    #: Sobre qué versa: "departure_track", "arrival_delay", "alert:<id>", ...
    object_key: Mapped[str] = mapped_column(sa.Text)
    #: Secuencia monotónica por viaje / tipo / objeto.
    sequence: Mapped[int] = mapped_column(sa.Integer)
    previous: Mapped[dict[str, Any] | None] = mapped_column(sa.JSON)
    current: Mapped[dict[str, Any] | None] = mapped_column(sa.JSON)
    evidence_refs: Mapped[list[Any]] = mapped_column(default=list)
    #: Si el evento puede motivar una comunicación al viajero.
    communication_allowed: Mapped[bool] = mapped_column(sa.Boolean, default=False)
    snapshot_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("journey_snapshots.id"))
    occurred_at: Mapped[datetime] = mapped_column(UTCDateTime)
    detected_at: Mapped[datetime] = mapped_column(UTCDateTime)
    #: Hash de la transición (no solo del valor final): hace idempotente el replay.
    dedup_key: Mapped[str] = mapped_column(sa.Text, unique=True)

    journey: Mapped[Journey] = relationship()


class Outbox(Base, IdMixin):
    __tablename__ = "outbox"
    __table_args__ = (Index("ix_outbox_state", "state", "available_at"),)

    event_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("events.id", ondelete="CASCADE"))
    destination: Mapped[str] = mapped_column(sa.Text, default="agent")
    payload: Mapped[dict[str, Any]] = mapped_column(default=dict)
    priority: Mapped[Priority] = mapped_column(enum_col(Priority))
    state: Mapped[OutboxState] = mapped_column(enum_col(OutboxState), default=OutboxState.PENDING)
    available_at: Mapped[datetime] = mapped_column(UTCDateTime)
    lease_until: Mapped[datetime | None] = mapped_column(UTCDateTime)
    lease_token: Mapped[str | None] = mapped_column(sa.Text)
    consumer_id: Mapped[str | None] = mapped_column(sa.Text)
    attempts: Mapped[int] = mapped_column(sa.Integer, default=0)
    last_error: Mapped[str | None] = mapped_column(sa.Text)
    idempotency_key: Mapped[str] = mapped_column(sa.Text, unique=True)

    event: Mapped[Event] = relationship()


class CommunicationAttempt(Base, IdMixin):
    __tablename__ = "communication_attempts"
    __table_args__ = (UniqueConstraint("communication_id", "attempt_no"),)

    communication_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("communications.id", ondelete="CASCADE")
    )
    attempt_no: Mapped[int] = mapped_column(sa.Integer)
    correlation_id: Mapped[str] = mapped_column(sa.Text)
    result: Mapped[str] = mapped_column(sa.Text)  # SUBMITTED | ANSWERED | FAILED | ...
    detail: Mapped[dict[str, Any]] = mapped_column(default=dict)
    started_at: Mapped[datetime] = mapped_column(UTCDateTime)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    communication: Mapped[Communication] = relationship(back_populates="attempts")


# =============================================================================
# Usuarios, auditoría y estado de la aplicación
# =============================================================================
class User(Base, IdMixin, StampMixin):
    __tablename__ = "users"

    username: Mapped[str] = mapped_column(sa.Text, unique=True)
    password_hash: Mapped[str] = mapped_column(sa.Text)
    role: Mapped[Role] = mapped_column(enum_col(Role))
    is_active: Mapped[bool] = mapped_column(sa.Boolean, default=True)


class AuditLog(Base, IdMixin):
    """Quién, cuándo y qué cambió. `changes` va redactado: sin secretos ni PII de más."""

    __tablename__ = "audit_log"

    at: Mapped[datetime] = mapped_column(UTCDateTime)
    actor: Mapped[str] = mapped_column(sa.Text)
    action: Mapped[str] = mapped_column(sa.Text)
    entity_type: Mapped[str] = mapped_column(sa.Text)
    entity_id: Mapped[str | None] = mapped_column(sa.Text)
    changes: Mapped[dict[str, Any]] = mapped_column(default=dict)


class AppState(Base):
    """Clave-valor para estado de la aplicación (reloj demo, paso del escenario...)."""

    __tablename__ = "app_state"

    key: Mapped[str] = mapped_column(sa.Text, primary_key=True)
    value: Mapped[dict[str, Any]] = mapped_column(default=dict)
