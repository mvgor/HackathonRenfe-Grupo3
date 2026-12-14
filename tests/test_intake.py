import copy

from app.catalog.seed import seed_demo_catalog
from app.demo.constants import BOOKING_PAYLOAD
from app.domain.enums import MatchStatus
from app.ingestion.service import ingest_booking


def test_intake_smoke(session, clock):
    seed_demo_catalog(session, clock=clock)
    out = ingest_booking(session, copy.deepcopy(BOOKING_PAYLOAD), actor="t", clock=clock)
    assert out.status == "CREATED", out.errors
    from app.db.models import Journey

    j = session.get(Journey, out.journey_id)
    assert j.match_status == MatchStatus.MATCHED
    assert j.origin_stop_sequence == 1 and j.destination_stop_sequence == 2

    again = ingest_booking(session, copy.deepcopy(BOOKING_PAYLOAD), actor="t", clock=clock)
    assert (again.status, again.journey_id, again.traveler_id, again.intake_id) == (
        "DUPLICATE", out.journey_id, out.traveler_id, out.intake_id)

    changed = copy.deepcopy(BOOKING_PAYLOAD)
    changed["journey"]["seat"] = "9B"
    assert ingest_booking(session, changed, actor="t", clock=clock).status == "CONFLICT"
