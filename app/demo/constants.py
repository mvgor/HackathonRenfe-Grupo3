"""Constantes del escenario DEMO-01 (SDD §12). Todo es sintético."""

from datetime import date, datetime
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Europe/Madrid")
DEMO_DATE = date(2026, 12, 14)


def local(hh: int, mm: int = 0, ss: int = 0) -> datetime:
    """Instante del día demo en hora local de Madrid (con zona)."""
    return datetime(DEMO_DATE.year, DEMO_DATE.month, DEMO_DATE.day, hh, mm, ss, tzinfo=TZ)


DEMO_START = local(8, 0)  # el reset deja el reloj aquí
DEMO_END = local(11, 50)

SENDER_REF = "demo-source"
TRAIN_NUMBER = "00001"
TRAIN_TYPE = "AVE"
GTFS_TRIP_ID = "DEMO-TRIP-00001"
GTFS_ROUTE_ID = "DEMO-ROUTE-AVE"
GTFS_SERVICE_ID = "DEMO-SVC"

ORIGIN_CODE = "DEMO_ORIGIN"  # código canónico CRM (booking.v1)
ORIGIN_NAME = "Estación Demo A"
ORIGIN_GTFS_STOP = "90001"
ORIGIN_ADIF_CODE = "D0001"

DEST_CODE = "DEMO_DESTINATION"
DEST_NAME = "Estación Demo B"
DEST_GTFS_STOP = "90002"
DEST_ADIF_CODE = "D0002"

BOOKED_DEPARTURE = local(10, 0)
BOOKED_ARRIVAL = local(11, 30)

BOOKING_PAYLOAD = {
    "schema_version": "booking.v1",
    "external_message_id": "demo-booking-001",
    "sender_ref": SENDER_REF,
    "traveler": {
        "external_ref": "demo-person-001",
        "first_name": "Viajero",
        "last_name": "Demo",
        "phone_e164": None,
        "email": "demo@example.invalid",
        "preferred_language": "es-ES",
        "contact_permission": "UNKNOWN",
        "accessibility_preferences": {"repeat_critical_details": True},
    },
    "journey": {
        "booking_ref": "DEMO-001",
        "ticket_ref": "DEMO-TKT-001",
        "operator": "RENFE",
        "train_type": TRAIN_TYPE,
        "train_number": TRAIN_NUMBER,
        "origin_station_code": ORIGIN_CODE,
        "destination_station_code": DEST_CODE,
        "booked_departure_at": "2026-12-14T10:00:00+01:00",
        "booked_arrival_at": "2026-12-14T11:30:00+01:00",
        "coach": "3",
        "seat": "8A",
        "assistance_origin": "REQUESTED",
        "assistance_destination": "UNKNOWN",
    },
}
