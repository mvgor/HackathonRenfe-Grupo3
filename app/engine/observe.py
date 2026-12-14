"""Ciclo de captura: fetch -> normalize -> observaciones deduplicadas -> proyección."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select

from app.db.models import (
    Journey,
    JourneySnapshot,
    Observation,
    ServiceInstance,
    ServiceInstanceStop,
    SourceFetch,
    StationIdentifier,
)
from app.domain.contracts import FetchResult, NormalizedObservation, SourceScope
from app.demo.constants import TZ
from app.domain.enums import (
    Direction,
    FetchStatus,
    IdNamespace,
    Lifecycle,
    Mode,
    ObsField,
    SourceId,
)
from app.engine.common import canon, iso, parse_iso, sha, ttl_for_field

ACTIVE = (Lifecycle.MONITORING, Lifecycle.TRAIN_EN_ROUTE)
OK_STATUSES = (FetchStatus.OK, FetchStatus.EMPTY_VALID)
TRACK_WINDOW = timedelta(minutes=30)
#: Ventana de monitorización en LIVE: 24 h antes de la salida .. 30 min tras la llegada vigente.
WINDOW_BEFORE = timedelta(hours=24)
WINDOW_AFTER = timedelta(minutes=30)
#: Un servicio de ayer sigue "en curso" hasta 3 h después de su última hora programada.
OVERNIGHT_GRACE = timedelta(hours=3)


def active_journeys(session) -> list[Journey]:
    stmt = select(Journey).where(
        Journey.lifecycle.in_(ACTIVE), Journey.service_instance_id.is_not(None)
    )
    return list(session.scalars(stmt).all())


def monitoring_window(session, j: Journey) -> tuple[datetime, datetime] | None:
    """(inicio, fin) de la monitorización de un viaje emparejado; None si no hay horario."""
    if j.service_instance_id is None:
        return None
    rows = {s.stop_sequence: s for s in session.scalars(select(ServiceInstanceStop).where(
        ServiceInstanceStop.service_instance_id == j.service_instance_id))}
    o, d = rows.get(j.origin_stop_sequence), rows.get(j.destination_stop_sequence)
    if o is None or d is None:
        return None
    dep = o.scheduled_departure_at or o.scheduled_arrival_at
    arr = d.scheduled_arrival_at or d.scheduled_departure_at
    if dep is None or arr is None:
        return None
    snap = session.get(JourneySnapshot, j.current_snapshot_id) if j.current_snapshot_id else None
    est = parse_iso(((snap.facts or {}).get("estimated_arrival_at") or {}).get("value")) \
        if snap else None
    if est is not None and est > arr:
        arr = est
    return dep - WINDOW_BEFORE, arr + WINDOW_AFTER


def in_window(session, j: Journey, now: datetime) -> bool:
    w = monitoring_window(session, j)
    return w is not None and w[0] <= now <= w[1]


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

    def __init__(self, session, now: datetime | None = None) -> None:
        self.session = session
        self.now = now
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
        # Renfe publica tripId sin startDate y con variantes: índice trip_id (o alias) -> SI.
        self.by_trip: dict[str, list[tuple]] = {}
        for i, t, d, aliases in session.execute(
            select(ServiceInstance.id, ServiceInstance.gtfs_trip_id,
                   ServiceInstance.service_date, ServiceInstance.alias_trip_ids)
        ).all():
            for tid in {t, *(aliases or [])}:
                self.by_trip.setdefault(tid, []).append((d, i))
                self.si.setdefault((tid, d), i)
        self.last_sched: dict[Any, datetime] = {}
        for i, arr, dep in session.execute(
            select(ServiceInstanceStop.service_instance_id,
                   ServiceInstanceStop.scheduled_arrival_at,
                   ServiceInstanceStop.scheduled_departure_at)
        ).all():
            t = arr or dep
            if t is not None and (i not in self.last_sched or t > self.last_sched[i]):
                self.last_sched[i] = t
        self._stops: dict[Any, dict[str, int]] = {}
        self._track: dict[tuple, uuid.UUID | None] = {}
        #: Filtro LIVE: solo se guardan observaciones de trenes/estaciones monitorizados.
        self.relevant_trips: set[str] | None = None
        self.relevant_stations: set | None = None

    def station_of(self, ns: IdNamespace, ext: str | None):
        return self.station.get((ns, ext)) if ext else None

    def si_of(self, ref):
        if ref.trip_id and ref.start_date:
            return self.si.get((ref.trip_id, ref.start_date))
        if ref.trip_id and self.now is not None:
            today = self.now.astimezone(TZ).date()
            hits = set()
            for d, i in self.by_trip.get(ref.trip_id, []):
                if d == today:
                    hits.add(i)
                elif d == today - timedelta(days=1):
                    last = self.last_sched.get(i)
                    if last is not None and _aware(last) + OVERNIGHT_GRACE >= self.now:
                        hits.add(i)
            return hits.pop() if len(hits) == 1 else None
        return None

    def seq_of(self, si_id, stop_id: str | None) -> int | None:
        """stop_id -> stop_sequence dentro de la instancia (primera aparición)."""
        if si_id is None or stop_id is None:
            return None
        if si_id not in self._stops:
            m: dict[str, int] = {}
            for seq, sid in self.session.execute(
                select(ServiceInstanceStop.stop_sequence, ServiceInstanceStop.stop_id)
                .where(ServiceInstanceStop.service_instance_id == si_id)
                .order_by(ServiceInstanceStop.stop_sequence)
            ).all():
                m.setdefault(sid, seq)
            self._stops[si_id] = m
        return self._stops[si_id].get(stop_id)

    def relevant(self, o: NormalizedObservation) -> bool:
        if self.relevant_trips is None:
            return True
        field = ObsField(o.field)
        if field is ObsField.ALERT:
            st = self.station_of(IdNamespace.GTFS, o.ref.stop_id) or self.station_of(
                IdNamespace.ADIF, o.ref.station_code)
            return st is not None and st in (self.relevant_stations or set())
        if field is ObsField.TRACK:
            return True
        return bool(o.ref.trip_id) and o.ref.trip_id in self.relevant_trips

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
    keyed = [(o, scope_key(o)) for o in batch.observations if resolver.relevant(o)]
    if not keyed:
        return counts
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
        # LIVE: el header.timestamp de posiciones de Renfe va desfasado (3600 s); no sirve
        # para detectar replays. Se ordena por la hora de fetch (cada ciclo es posterior).
        replay_check = not (settings.mode is Mode.LIVE
                            and SourceId(o.source) is SourceId.RENFE_POSITIONS)
        if replay_check and cur and ts and cur.source_timestamp and ts < cur.source_timestamp:
            counts["ignored"] += 1  # replay fuera de orden
            continue
        h = sha(canon(o.value))
        valid_until = now + timedelta(seconds=ttl_for_field(o.field, settings))
        if cur and cur.content_hash == h:
            cur.last_observed_at = now
            cur.valid_until = valid_until
            if ts and (cur.source_timestamp is None or ts > cur.source_timestamp):
                cur.source_timestamp = ts
            if cur.service_instance_id is None and ObsField(o.field) is not ObsField.ALERT:
                cur.service_instance_id, _st = resolver.resolve(o)
                if cur.stop_sequence is None:
                    cur.stop_sequence = resolver.seq_of(cur.service_instance_id, cur.stop_id)
            counts["prolonged"] += 1
            continue
        si_id, st_id = resolver.resolve(o)
        r = o.ref
        stop_seq = r.stop_sequence
        if stop_seq is None and ObsField(o.field) in (ObsField.POSITION, ObsField.STOP_TIME):
            stop_seq = resolver.seq_of(si_id, r.stop_id)
        row = Observation(
            id=uuid.uuid4(), source=o.source, field=o.field, kind=o.kind,
            coverage=o.coverage, mode=settings.mode, trip_id=r.trip_id,
            start_date=r.start_date, train_number=r.train_number,
            station_code=r.station_code, stop_id=r.stop_id, stop_sequence=stop_seq,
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
    live = settings.mode is Mode.LIVE
    if live:
        # Fuera de su ventana un viaje no se sondea ni genera eventos; su estado temporal
        # sí se recalcula (barato, sin red).
        inside = [j for j in journeys if in_window(session, j, now)]
        for j in journeys:
            if j not in inside:
                snap, created, _ = _project(session, j.id, now, settings, events=False)
                counts["snapshots_created"] += int(created)
        journeys = inside
    if not journeys:
        session.flush()
        return counts
    resolver = Resolver(session, now)
    if live:
        resolver.relevant_trips = set()
        resolver.relevant_stations = set()
        for j in journeys:
            si = j.service_instance
            resolver.relevant_trips |= {si.gtfs_trip_id, *(si.alias_trip_ids or [])}
            resolver.relevant_stations |= {j.origin_station_id, j.destination_station_id}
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
        if src is SourceId.ADIF_STATION_BOARD and live and not settings.adif_live_enabled:
            scopes = [SourceScope(src)]  # sin acceso: un único registro por ciclo, sin red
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


def _aware(dt: datetime) -> datetime:
    from datetime import UTC

    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)
