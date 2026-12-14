"""Enumeraciones de dominio. Los valores son parte del contrato de API y de la base de datos."""

from enum import StrEnum


class Mode(StrEnum):
    DEMO = "DEMO"
    LIVE = "LIVE"


# --- Viajero -----------------------------------------------------------------
class ServiceStatus(StrEnum):
    ACTIVE = "ACTIVE"
    PAUSED = "PAUSED"
    ARCHIVED = "ARCHIVED"


class ContactPermission(StrEnum):
    UNKNOWN = "UNKNOWN"
    ALLOWED = "ALLOWED"
    WITHDRAWN = "WITHDRAWN"


# --- Viaje -------------------------------------------------------------------
class AssistanceStatus(StrEnum):
    UNKNOWN = "UNKNOWN"
    NOT_REQUESTED = "NOT_REQUESTED"
    REQUESTED = "REQUESTED"
    CONFIRMED = "CONFIRMED"
    CANCELLED = "CANCELLED"


class MatchStatus(StrEnum):
    UNRESOLVED = "UNRESOLVED"
    MATCHED = "MATCHED"
    AMBIGUOUS = "AMBIGUOUS"
    MANUAL_VERIFIED = "MANUAL_VERIFIED"


class Lifecycle(StrEnum):
    DRAFT = "DRAFT"
    PLANNED = "PLANNED"
    MONITORING = "MONITORING"
    TRAIN_EN_ROUTE = "TRAIN_EN_ROUTE"
    TRAIN_ARRIVED = "TRAIN_ARRIVED"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"
    ARCHIVED = "ARCHIVED"


class TravelerProgress(StrEnum):
    UNKNOWN = "UNKNOWN"
    AT_STATION_REPORTED = "AT_STATION_REPORTED"
    BOARDED_REPORTED = "BOARDED_REPORTED"
    DISEMBARKED_REPORTED = "DISEMBARKED_REPORTED"


# --- Comunicación ------------------------------------------------------------
class CommKind(StrEnum):
    EVENT_NOTICE = "EVENT_NOTICE"
    REMINDER = "REMINDER"
    MANUAL_QUERY = "MANUAL_QUERY"
    FOLLOW_UP = "FOLLOW_UP"
    SYSTEM_NOTE = "SYSTEM_NOTE"


class CommChannel(StrEnum):
    AGENT_CRM = "AGENT_CRM"
    VOICE_MOCK = "VOICE_MOCK"
    VOICE_LIVE = "VOICE_LIVE"  # prohibido en la beta a nivel de backend


class CommDirection(StrEnum):
    CRM_TO_AGENT = "CRM_TO_AGENT"
    AGENT_TO_CRM = "AGENT_TO_CRM"
    BIDIRECTIONAL = "BIDIRECTIONAL"


class Priority(StrEnum):
    INFO = "INFO"
    IMPORTANT = "IMPORTANT"
    URGENT = "URGENT"


class CommStatus(StrEnum):
    DRAFT = "DRAFT"
    QUEUED = "QUEUED"
    LEASED = "LEASED"
    SUBMITTED = "SUBMITTED"
    ANSWERED = "ANSWERED"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    SUPPRESSED = "SUPPRESSED"
    UNKNOWN_DELIVERY = "UNKNOWN_DELIVERY"


class DeliveryConfirmation(StrEnum):
    UNKNOWN = "UNKNOWN"
    ACKNOWLEDGED = "ACKNOWLEDGED"
    DECLINED = "DECLINED"


# --- Hechos (SDD §5.5) -------------------------------------------------------
class FactQuality(StrEnum):
    FRESH = "FRESH"
    STALE = "STALE"
    UNKNOWN = "UNKNOWN"
    CONFLICT = "CONFLICT"
    UNAVAILABLE = "UNAVAILABLE"


class FactKind(StrEnum):
    BOOKED = "BOOKED"
    SCHEDULED = "SCHEDULED"
    OBSERVED = "OBSERVED"
    ESTIMATED = "ESTIMATED"
    TRAVELER_REPORTED = "TRAVELER_REPORTED"
    OPERATOR_VERIFIED = "OPERATOR_VERIFIED"


class Coverage(StrEnum):
    PARTIAL = "PARTIAL"
    UNKNOWN = "UNKNOWN"
    CONFIRMED_SCOPE = "CONFIRMED_SCOPE"


# --- Fuentes y adaptadores (SDD §4) ------------------------------------------
class SourceId(StrEnum):
    RENFE_GTFS_STATIC = "RENFE_GTFS_STATIC"
    RENFE_POSITIONS = "RENFE_POSITIONS"
    RENFE_TRIP_UPDATES = "RENFE_TRIP_UPDATES"
    RENFE_ALERTS = "RENFE_ALERTS"
    ADIF_STATION_BOARD = "ADIF_STATION_BOARD"
    ADIF_STATION_INFO = "ADIF_STATION_INFO"
    ADIF_ASSISTANCE = "ADIF_ASSISTANCE"
    INTAKE = "INTAKE"
    OPERATOR = "OPERATOR"


class ObsField(StrEnum):
    """Tipo de observación normalizada. La forma de `value` está en contracts.py."""

    POSITION = "POSITION"
    STOP_TIME = "STOP_TIME"
    TRIP_STATUS = "TRIP_STATUS"
    TRACK = "TRACK"
    ALERT = "ALERT"


class Direction(StrEnum):
    DEPARTURE = "DEPARTURE"
    ARRIVAL = "ARRIVAL"


class FetchStatus(StrEnum):
    OK = "OK"
    NOT_MODIFIED = "NOT_MODIFIED"
    EMPTY_VALID = "EMPTY_VALID"
    ERROR = "ERROR"
    BLOCKED = "BLOCKED"


class Completeness(StrEnum):
    FULL = "FULL"
    DIFFERENTIAL = "DIFFERENTIAL"
    UNKNOWN = "UNKNOWN"


class IdNamespace(StrEnum):
    """Espacio de nombres de los identificadores externos de estación."""

    GTFS = "GTFS"
    ADIF = "ADIF"


class MappingStatus(StrEnum):
    VERIFIED = "VERIFIED"
    PENDING_REVIEW = "PENDING_REVIEW"


class GtfsImportStatus(StrEnum):
    STAGING = "STAGING"
    ACTIVE = "ACTIVE"
    SUPERSEDED = "SUPERSEDED"
    FAILED = "FAILED"


class IntakeStatus(StrEnum):
    ACCEPTED = "ACCEPTED"
    REVIEW = "REVIEW"
    REJECTED = "REJECTED"


# --- Accesibilidad -----------------------------------------------------------
class IncidentCategory(StrEnum):
    ELEVATOR_OUTAGE = "ELEVATOR_OUTAGE"
    ESCALATOR_OUTAGE = "ESCALATOR_OUTAGE"
    ACCESS_RESTRICTION = "ACCESS_RESTRICTION"
    SERVICE_DISRUPTION = "SERVICE_DISRUPTION"
    OTHER = "OTHER"
    UNKNOWN = "UNKNOWN"


class IncidentStatus(StrEnum):
    ACTIVE = "ACTIVE"
    NOT_OBSERVED = "NOT_OBSERVED"
    ENDED = "ENDED"


class NetworkScope(StrEnum):
    CERCANIAS = "CERCANIAS"
    AVLD = "AVLD"
    UNKNOWN = "UNKNOWN"


class AssistanceMode(StrEnum):
    IMMEDIATE = "IMMEDIATE"
    ADVANCE_BOOKING = "ADVANCE_BOOKING"
    UNKNOWN = "UNKNOWN"


# --- Eventos y outbox (SDD §9) -----------------------------------------------
class EventType(StrEnum):
    PLATFORM_ASSIGNED = "PLATFORM_ASSIGNED"
    PLATFORM_CHANGED = "PLATFORM_CHANGED"
    DELAY_DETECTED = "DELAY_DETECTED"
    DELAY_CHANGED = "DELAY_CHANGED"
    DELAY_CLEARED = "DELAY_CLEARED"
    TRAIN_CANCELLED = "TRAIN_CANCELLED"
    STOP_SKIPPED = "STOP_SKIPPED"
    ACCESSIBILITY_INCIDENT = "ACCESSIBILITY_INCIDENT"
    ACCESSIBILITY_REVIEW = "ACCESSIBILITY_REVIEW"
    ASSISTANCE_REMINDER = "ASSISTANCE_REMINDER"
    DEPARTURE_APPROACHING = "DEPARTURE_APPROACHING"
    DESTINATION_APPROACHING = "DESTINATION_APPROACHING"
    TRAIN_DEPARTED = "TRAIN_DEPARTED"
    TRAIN_ARRIVED = "TRAIN_ARRIVED"
    SOURCE_STALE = "SOURCE_STALE"
    DATA_CONFLICT = "DATA_CONFLICT"
    JOURNEY_COMPLETED = "JOURNEY_COMPLETED"


class EventStatus(StrEnum):
    PENDING = "PENDING"  # con entrada de outbox pendiente de consumir
    DISPATCHED = "DISPATCHED"  # consumido por el agente o el simulador
    SUPPRESSED = "SUPPRESSED"  # superado antes del envío
    INTERNAL = "INTERNAL"  # solo registro interno, nunca genera comunicación


class OutboxState(StrEnum):
    PENDING = "PENDING"
    LEASED = "LEASED"
    DONE = "DONE"
    FAILED = "FAILED"
    SUPPRESSED = "SUPPRESSED"


# --- Seguridad ---------------------------------------------------------------
class Role(StrEnum):
    ADMIN = "admin"
    OPERATOR = "operator"
    VIEWER = "viewer"
    AGENT_SERVICE = "agent_service"
