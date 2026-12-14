"""Prueba de humo del motor: vía asignada, re-observación, cambio, replay y despacho."""

from __future__ import annotations

import uuid

from sqlalchemy import select

from app.db.models import (
    Communication,
    Event,
    Journey,
    ServiceInstance,
    ServiceInstanceStop,
    Station,
    StationIdentifier,
    Traveler,
)
from app.demo.constants import DEMO_DATE, local
from app.domain.contracts import (
    FetchResult,
    NormalizedBatch,
    NormalizedObservation,
    RailRef,
)
from app.domain.enums import (
    Completeness,
    Direction,
    EventType,
    FactKind,
    FetchStatus,
    IdNamespace,
    Lifecycle,
    MatchStatus,
    ObsField,
    Priority,
    SourceId,
)
from app.engine import dispatch_pending, run_cycle
from app.integrations.voice import MockVoiceProvider

SCHED = local(10, 0)


class FakeBoard:
    source_id = SourceId.ADIF_STATION_BOARD

    def __init__(self) -> None:
        self.track: str | None = None
        self.ts = None

    def fetch(self, scope):
        rows = self.track is not None and scope.direction == Direction.DEPARTURE
        return FetchResult(source_id=self.source_id, scope=scope, request_id=str(uuid.uuid4()),
                           status=FetchStatus.OK if rows else FetchStatus.EMPTY_VALID,
                           fetched_at=self.ts, payload=(self.track, self.ts) if rows else None)

    def normalize(self, result):
        obs = []
        if result.payload:
            track, ts = result.payload
            obs.append(NormalizedObservation(
                source=self.source_id, field=ObsField.TRACK, kind=FactKind.OBSERVED,
                value={"track": track, "track_state": "PUBLISHED", "board_status": None,
                       "estimated_at": None, "origin_name": None, "destination_name": None,
                       "operator": "RENFE", "product": "AVE"},
                ref=RailRef(station_code=result.scope.station_code, train_number="00001",
                            direction=Direction.DEPARTURE, scheduled_at=SCHED),
                source_ref=f"test:board:{track}", source_timestamp=ts))
        return NormalizedBatch(source_id=self.source_id, scope=result.scope,
                               schema_version="test", completeness=Completeness.FULL,
                               observations=obs)


def _setup(session):
    a = Station(id=uuid.uuid4(), code="A", name="Estación A")
    b = Station(id=uuid.uuid4(), code="B", name="Estación B")
    session.add_all([a, b])
    session.add_all([
        StationIdentifier(station_id=a.id, namespace=IdNamespace.GTFS, external_id="90001"),
        StationIdentifier(station_id=a.id, namespace=IdNamespace.ADIF, external_id="D0001"),
        StationIdentifier(station_id=b.id, namespace=IdNamespace.GTFS, external_id="90002"),
        StationIdentifier(station_id=b.id, namespace=IdNamespace.ADIF, external_id="D0002"),
    ])
    si = ServiceInstance(id=uuid.uuid4(), service_date=DEMO_DATE, train_number="00001",
                         gtfs_trip_id="T1")
    session.add(si)
    session.add_all([
        ServiceInstanceStop(service_instance_id=si.id, stop_sequence=1, stop_id="90001",
                            station_id=a.id, scheduled_arrival_at=SCHED,
                            scheduled_departure_at=SCHED),
        ServiceInstanceStop(service_instance_id=si.id, stop_sequence=2, stop_id="90002",
                            station_id=b.id, scheduled_arrival_at=local(11, 30),
                            scheduled_departure_at=local(11, 30)),
    ])
    t = Traveler(id=uuid.uuid4(), first_name="Viajero", last_name="Demo")
    session.add(t)
    j = Journey(id=uuid.uuid4(), traveler_id=t.id, train_number="00001",
                service_date=DEMO_DATE, origin_station_id=a.id, destination_station_id=b.id,
                booked_departure_at=SCHED, booked_arrival_at=local(11, 30), coach="3",
                seat="8A", service_instance_id=si.id, origin_stop_sequence=1,
                destination_stop_sequence=2, match_status=MatchStatus.MATCHED,
                lifecycle=Lifecycle.MONITORING)
    session.add(j)
    session.flush()
    return j


def _events(session, j):
    return session.scalars(select(Event).where(Event.journey_id == j.id)
                           .order_by(Event.object_key, Event.sequence)).all()


def test_track_flow(session, clock, settings):
    j = _setup(session)
    board = FakeBoard()
    provider = MockVoiceProvider()

    def step(hh, mm, track, ts=None):
        clock.set(local(hh, mm))
        board.track, board.ts = track, ts or clock.now()
        return run_cycle(session, [board], clock=clock, settings=settings)

    step(9, 30, "4")
    evs = [e for e in _events(session, j) if e.object_key == "departure_track"]
    assert [e.type for e in evs] == [EventType.PLATFORM_ASSIGNED]
    assert evs[0].current["value"] == "4"
    kinds = sorted(c.kind.value for c in dispatch_pending(
        session, provider, clock=clock, settings=settings))
    assert kinds == ["EVENT_NOTICE", "REMINDER"]  # vía 4 + salida en T-30

    c = step(9, 31, "4")
    assert c["observations_prolonged"] == 1 and c["events_created"] == 0

    step(9, 40, "6")
    evs = [e for e in _events(session, j) if e.object_key == "departure_track"]
    assert [e.type for e in evs] == [EventType.PLATFORM_ASSIGNED, EventType.PLATFORM_CHANGED]
    assert evs[1].priority == Priority.URGENT
    assert evs[1].previous["value"] == "4" and evs[1].current["value"] == "6"

    c = step(9, 41, "4", ts=local(9, 30))
    assert c["observations_ignored"] == 1 and c["events_created"] == 0
    assert j.current_snapshot.facts["departure_track"]["value"] == "6"

    comms = dispatch_pending(session, provider, clock=clock, settings=settings)
    assert len(comms) == 1 and comms[0].status.value == "SUBMITTED"
    ctx = comms[0].context_payload
    assert ctx["journey"]["seat_spoken_es"] == "ocho, letra A"
    assert "phone_e164" not in str(ctx) and "email" not in str(ctx)
    assert session.scalar(select(Communication).where(
        Communication.journey_id == j.id).limit(1)) is not None
