"""Ciclo de captura: fetch -> normalize -> observaciones deduplicadas -> proyección."""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any

from sqlalchemy import select

from app.db.models import (
    Journey,
    Observation,
    ServiceInstance,
    ServiceInstanceStop,
    SourceFetch,
    StationIdentifier,
)
from app.domain.contracts import FetchResult, NormalizedObservation, SourceScope
from app.domain.enums import (
    Direction,
    FetchStatus,
    IdNamespace,
    Lifecycle,
    ObsField,
    SourceId,
)
from app.engine.common import canon, iso, sha, ttl_for_field

ACTIVE = (Lifecycle.MONITORING, Lifecycle.TRAIN_EN_ROUTE)
OK_STATUSES = (FetchStatus.OK, FetchStatus.EMPTY_VALID)
TRACK_WINDOW = timedelta(minutes=30)


def active_journeys(session) -> list[Journey]:
    stmt = select(Journey).where(
        Journey.lifecycle.in_(ACTIVE), Journey.service_instance_id.is_not(None)
    )
    return list(session.scalars(stmt).all())


def scope_key(o: NormalizedObservation) -> str:
    r = o.ref
    field = ObsField(o.field)
    if field is ObsField.TRACK:
        d = r.direction.value if r.direction else None
        return f"TRACK|{r.station_code}|{d}|{r.train_number}|{iso(r.scheduled_at)}"
    if field is ObsField.STOP_TIME:
        stop = r.stop_id if r.stop_id is not None else r.stop_sequence
        return f"STOP_TIME|{r.trip_id}|{r.start_date}|{stop}"
    if field is ObsField.ALERT:
        return f"ALERT|{o.value.get('alert_id')}|{r.stop_id or r.station_code}"
    return f"{field.value}|{r.trip_id}|{r.start_date}"


class Resolver:
    """Resolución conservadora de RailRef a instancia de servicio / estación."""

    def __init__(self, session) -> None:
        self.session = session
        rows = session.execute(
            select(StationIdentifier.namespace, StationIdentifier.external_id,
                   StationIdentifier.station_id)
        ).all()
        self.station = {(IdNamespace(ns), ext): sid for ns, ext, sid in rows}
        self.adif_by_station = {
            sid: ext for ns, ext, sid in rows if IdNamespace(ns) is IdNamespace.ADIF
        }
        self.si = {
            (t, d): i
            for i, t, d in session.execute(
                select(ServiceInstance.id, ServiceInstance.gtfs_trip_id,
                       ServiceInstance.service_date)
            ).all()
        }
        self._track: dict[tuple, uuid.UUID | None] = {}

    def station_of(self, ns: IdNamespace, ext: str | None):
        return self.station.get((ns, ext)) if ext else None

    def si_of(self, ref):
        if ref.trip_id and ref.start_date:
            return self.si.get((ref.trip_id, ref.start_date))
        return None

    def track_si(self, station_id, ref):
        if not (station_id and ref.train_number and ref.scheduled_at):
            return None
        key = (station_id, ref.train_number, ref.direction, ref.scheduled_at)
        if key not in self._track:
            rows = self.session.execute(
                select(ServiceInstanceStop.service_instance_id,
                       ServiceInstanceStop.scheduled_arrival_at,
                       ServiceInstanceStop.scheduled_departure_at)
                .join(ServiceInstance)
                .where(ServiceInstance.train_number == ref.train_number,
                       ServiceInstanceStop.station_id == station_id)
            ).all()
            hits = set()
            for sid, arr, dep in rows:
                if ref.direction == Direction.DEPARTURE:
                    t = dep
                elif ref.direction == Direction.ARRIVAL:
                    t = arr
                else:
                    t = dep or arr
                if t is not None and abs(t - ref.scheduled_at) <= TRACK_WINDOW:
                    hits.add(sid)
            self._track[key] = hits.pop() if len(hits) == 1 else None
        return self._track[key]

    def resolve(self, o: NormalizedObservation):
        """Devuelve (service_instance_id, station_id)."""
        field = ObsField(o.field)
        r = o.ref
        if field is ObsField.TRACK:
            st = self.station_of(IdNamespace.ADIF, r.station_code)
            return self.track_si(st, r), st
        if field is ObsField.ALERT:
            st = self.station_of(IdNamespace.GTFS, r.stop_id) or self.station_of(
                IdNamespace.ADIF, r.station_code)
            return None, st
        st = self.station_of(IdNamespace.GTFS, r.stop_id)
        return self.si_of(r), st


def store_batch(session, batch, fetch_id, resolver: Resolver, now, settings) -> dict[str, int]:
    counts = {"inserted": 0, "prolonged": 0, "ignored": 0}
    if not batch.observations:
        return counts
    keyed = [(o, scope_key(o)) for o in batch.observations]
    sources = {o.source for o, _ in keyed}
    existing = session.scalars(
        select(Observation).where(
            Observation.source.in_(sources),
            Observation.scope_key.in_({k for _, k in keyed}),
        )
    ).all()
    latest: dict[tuple, Observation] = {}
    for e in sorted(existing, key=lambda e: e.first_observed_at):
        latest[(e.source, e.field, e.scope_key)] = e
    for o, key in keyed:
        idx = (SourceId(o.source), ObsField(o.field), key)
        cur = latest.get(idx)
        ts = o.source_timestamp
        if cur and ts and cur.source_timestamp and ts < cur.source_timestamp:
            counts["ignored"] += 1  # replay fuera de orden
            continue
        h = sha(canon(o.value))
        valid_until = now + timedelta(seconds=ttl_for_field(o.field, settings))
        if cur and cur.content_hash == h:
            cur.last_observed_at = now
            cur.valid_until = valid_until
            if ts and (cur.source_timestamp is None or ts > cur.source_timestamp):
                cur.source_timestamp = ts
            counts["prolonged"] += 1
            continue
        si_id, st_id = resolver.resolve(o)
        r = o.ref
        row = Observation(
            id=uuid.uuid4(), source=o.source, field=o.field, kind=o.kind,
            coverage=o.coverage, mode=settings.mode, trip_id=r.trip_id,
            start_date=r.start_date, train_number=r.train_number,
            station_code=r.station_code, stop_id=r.stop_id, stop_sequence=r.stop_sequence,
            direction=r.direction, scheduled_at=r.scheduled_at,
            service_instance_id=si_id, station_id=st_id, scope_key=key,
            value=dict(o.value), content_hash=h, source_ref=o.source_ref,
            source_timestamp=ts, first_observed_at=now, last_observed_at=now,
            valid_until=valid_until, fetch_id=fetch_id,
        )
        session.add(row)
        latest[idx] = row
        counts["inserted"] += 1
    return counts


def _fetch(adapter, scope: SourceScope, now) -> FetchResult:
    try:
        return adapter.fetch(scope)
    except Exception as exc:  # el contrato dice que no lanza; por si acaso
        return FetchResult(source_id=scope.source_id, scope=scope,
                           request_id=str(uuid.uuid4()), status=FetchStatus.ERROR,
                           fetched_at=now, error_code=type(exc).__name__)


def run_cycle(session, adapters, *, clock, settings) -> dict[str, Any]:
    from app.engine.project import _project

    now = clock.now()
    counts = {"fetches": 0, "fetch_errors": 0, "observations_inserted": 0,
              "observations_prolonged": 0, "observations_ignored": 0,
              "journeys_projected": 0, "snapshots_created": 0, "events_created": 0}
    journeys = active_journeys(session)
    if not journeys:
        return counts
    resolver = Resolver(session)
    adif_scopes: list[SourceScope] = []
    seen: set[tuple] = set()
    for j in journeys:
        for st, d in ((j.origin_station_id, Direction.DEPARTURE),
                      (j.destination_station_id, Direction.ARRIVAL)):
            code = resolver.adif_by_station.get(st)
            if code and (code, d) not in seen:
                seen.add((code, d))
                adif_scopes.append(SourceScope(SourceId.ADIF_STATION_BOARD, code, d))

    for adapter in adapters:
        src = SourceId(adapter.source_id)
        scopes = adif_scopes if src is SourceId.ADIF_STATION_BOARD else [SourceScope(src)]
        for scope in scopes:
            result = _fetch(adapter, scope, now)
            fetch = SourceFetch(
                id=uuid.uuid4(), source=src, scope_key=scope.key, mode=settings.mode,
                status=result.status, request_id=result.request_id or str(uuid.uuid4()),
                http_status=result.http_status, fetched_at=result.fetched_at or now,
                source_timestamp=result.source_timestamp,
                payload_sha256=result.payload_sha256, latency_ms=result.latency_ms,
                error_code=(result.error_code or None),
            )
            session.add(fetch)
            counts["fetches"] += 1
            if FetchStatus(result.status) not in OK_STATUSES:
                counts["fetch_errors"] += 1
                continue
            try:
                batch = adapter.normalize(result)
            except Exception as exc:
                fetch.error_code = f"NORMALIZE_{type(exc).__name__}"
                counts["fetch_errors"] += 1
                continue
            fetch.records_ok = len(batch.observations)
            fetch.records_rejected = len(batch.rejected)
            c = store_batch(session, batch, fetch.id, resolver, now, settings)
            counts["observations_inserted"] += c["inserted"]
            counts["observations_prolonged"] += c["prolonged"]
            counts["observations_ignored"] += c["ignored"]
    session.flush()

    for j in journeys:
        snap, created, n_events = _project(session, j.id, now, settings)
        if snap is not None:
            counts["journeys_projected"] += 1
        counts["snapshots_created"] += int(created)
        counts["events_created"] += n_events
    session.flush()
    return counts
