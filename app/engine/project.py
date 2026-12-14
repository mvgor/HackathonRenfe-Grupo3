"""Proyección de un viaje (snapshot versionado), ciclo de vida y reglas de eventos."""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import and_, func, or_, select

from app.db.models import (
    AccessibilityIncident,
    Event,
    Journey,
    JourneySnapshot,
    Observation,
    Outbox,
    ServiceInstanceStop,
    Station,
)
from app.domain.enums import (
    Coverage,
    EventStatus,
    EventType,
    FactKind,
    FactQuality,
    IncidentCategory,
    IncidentStatus,
    Lifecycle,
    Mode,
    NetworkScope,
    ObsField,
    OutboxState,
    Priority,
    SourceId,
)
from app.domain.facts import (
    ALERTS_KEY,
    FACT_KEYS,
    NEXT_STOPS_KEY,
    TEMPORAL_KEY,
    AlertView,
    Fact,
    empty_snapshot_facts,
    unknown_temporal_state,
)
from app.engine.common import as_uuid, brief, canon, iso, obs_fact, parse_iso, sha

FRESH = FactQuality.FRESH.value
STALE = FactQuality.STALE.value
EVENT_LIFECYCLES = (Lifecycle.MONITORING, Lifecycle.TRAIN_EN_ROUTE, Lifecycle.TRAIN_ARRIVED,
                    Lifecycle.CANCELLED)
GLOBAL_DELAY_NOTE = ("Estimación a partir del retraso global del tren; no es un dato de esta "
                     "parada")
TEMPORAL_LABELS_ES = {
    "PENDING_DEPARTURE": "Pendiente de salida", "BOARDING": "Embarque",
    "IN_PROGRESS": "En curso", "ARRIVING_SOON": "Llegada próxima", "FINISHED": "Finalizado",
    "CANCELLED": "Cancelado", "UNKNOWN": "Desconocido",
}
BASIS_ES = {"OBSERVED": "observado", "ESTIMATED": "estimado con datos en tiempo real",
            "SCHEDULED": "según horario programado"}


def project_journey(session, journey_id, *, clock, settings) -> JourneySnapshot | None:
    snap, _, _ = _project(session, as_uuid(journey_id), clock.now(), settings)
    return snap


def _latest(items):
    return max(items, key=lambda o: (o.last_observed_at, o.first_observed_at)) if items else None


def _sched_fact(dt: datetime | None, ref: str, mode) -> dict[str, Any]:
    if dt is None:
        return Fact(mode=mode, source=SourceId.RENFE_GTFS_STATIC).as_json()
    return Fact(value=iso(dt), source=SourceId.RENFE_GTFS_STATIC, source_ref=ref,
                quality=FactQuality.FRESH, kind=FactKind.SCHEDULED, mode=mode).as_json()


def _stop_estimate(o, prefix: str, sched: datetime | None, now, settings, mode):
    """(estimated_fact, delay_fact) de una parada a partir de STOP_TIME."""
    unknown = Fact(mode=mode, source=SourceId.RENFE_TRIP_UPDATES).as_json()
    if o is None:
        return unknown, dict(unknown)
    v = o.value or {}
    t = parse_iso(v.get(f"{prefix}_time"))
    d = v.get(f"{prefix}_delay_s")
    est = t or (sched + timedelta(seconds=int(d)) if sched and d is not None else None)
    delay = d
    if delay is None and t is not None and sched is not None:
        delay = int((t - sched).total_seconds())
    est_f = obs_fact(o, iso(est), now, FactKind.ESTIMATED) if est else dict(unknown)
    del_f = obs_fact(o, int(delay), now, FactKind.ESTIMATED) if delay is not None else dict(unknown)
    if t is not None and d is not None and sched is not None:
        gap = abs((t - (sched + timedelta(seconds=int(d)))).total_seconds())
        if gap > settings.time_delay_tolerance_seconds:
            evid = [
                {"value": iso(t), "field": f"{prefix}_time", "source": o.source,
                 "source_ref": o.source_ref},
                {"value": int(d), "field": f"{prefix}_delay_s", "source": o.source,
                 "source_ref": o.source_ref},
            ]
            for f in (est_f, del_f):
                f["quality"] = FactQuality.CONFLICT.value
                f["conflicting"] = evid
    return est_f, del_f


def _build(session, j: Journey, stops, now, settings):
    mode = settings.mode
    o_stop = stops[j.origin_stop_sequence]
    d_stop = stops[j.destination_stop_sequence]
    o_st = o_stop.station_id or j.origin_station_id
    d_st = d_stop.station_id or j.destination_station_id
    obs = session.scalars(
        select(Observation).where(
            Observation.mode == mode,
            or_(Observation.service_instance_id == j.service_instance_id,
                and_(Observation.field == ObsField.ALERT,
                     Observation.station_id.in_([o_st, d_st]))),
        )
    ).all()
    latest: dict[tuple, Observation] = {}
    for o in sorted(obs, key=lambda o: o.first_observed_at):
        latest[(o.source, o.field, o.scope_key)] = o
    cur = list(latest.values())
    by_field = defaultdict(list)
    for o in cur:
        by_field[ObsField(o.field)].append(o)
    seq_of_stop = {s.stop_id: seq for seq, s in stops.items()}

    def seq(o):
        return o.stop_sequence if o.stop_sequence is not None else seq_of_stop.get(o.stop_id)

    f = empty_snapshot_facts(mode)
    tid = j.service_instance.gtfs_trip_id if j.service_instance else ""
    sched_dep = o_stop.scheduled_departure_at or o_stop.scheduled_arrival_at
    sched_arr = d_stop.scheduled_arrival_at or d_stop.scheduled_departure_at
    f["scheduled_departure_at"] = _sched_fact(sched_dep, f"gtfs:{tid}:{o_stop.stop_sequence}", mode)
    f["scheduled_arrival_at"] = _sched_fact(sched_arr, f"gtfs:{tid}:{d_stop.stop_sequence}", mode)

    st_o = _latest([o for o in by_field[ObsField.STOP_TIME] if seq(o) == j.origin_stop_sequence])
    st_d = _latest([o for o in by_field[ObsField.STOP_TIME]
                    if seq(o) == j.destination_stop_sequence])
    f["estimated_departure_at"], f["departure_delay_s"] = _stop_estimate(
        st_o, "departure", sched_dep, now, settings, mode)
    f["estimated_arrival_at"], f["arrival_delay_s"] = _stop_estimate(
        st_d, "arrival", sched_arr, now, settings, mode)
    ts = _latest(by_field[ObsField.TRIP_STATUS])
    gdelay = _global_delay(ts, now)
    for est_k, del_k, sched in (("estimated_departure_at", "departure_delay_s", sched_dep),
                                ("estimated_arrival_at", "arrival_delay_s", sched_arr)):
        if f[est_k]["value"] is None and gdelay is not None and sched is not None:
            f[est_k] = obs_fact(ts, iso(sched + timedelta(seconds=gdelay)), now,
                                FactKind.ESTIMATED) | {"note": GLOBAL_DELAY_NOTE}
            if f[del_k]["value"] is None:
                f[del_k] = obs_fact(ts, gdelay, now, FactKind.ESTIMATED) | {
                    "note": GLOBAL_DELAY_NOTE}

    tracks = by_field[ObsField.TRACK]
    for key, st, direction in (("departure_track", o_st, "DEPARTURE"),
                               ("arrival_track", d_st, "ARRIVAL")):
        t = _latest([o for o in tracks if o.station_id == st
                     and (o.direction.value if o.direction else None) == direction])
        if t is not None:
            f[key] = obs_fact(t, (t.value or {}).get("track"), now)
        else:
            f[key] = Fact(mode=mode, source=SourceId.ADIF_STATION_BOARD).as_json()

    pos = _latest(by_field[ObsField.POSITION])
    if pos is not None:
        pv = pos.value or {}
        val = {k: pv.get(k) for k in ("lat", "lon", "current_status", "stop_id", "stop_sequence")}
        if val["stop_sequence"] is None and val["stop_id"] is not None:
            val["stop_sequence"] = seq_of_stop.get(val["stop_id"])
        f["train_position"] = obs_fact(pos, val, now)

    skipped = [o for o in (st_o, st_d)
               if o is not None and (o.value or {}).get("schedule_relationship") == "SKIPPED"]
    if ts is not None and (ts.value or {}).get("schedule_relationship") == "CANCELED":
        f["service_status"] = obs_fact(ts, "CANCELLED", now)
    elif skipped:
        f["service_status"] = obs_fact(skipped[0], "STOP_SKIPPED", now)
    elif ts is not None:
        f["service_status"] = obs_fact(ts, "SCHEDULED", now)
    elif st_o is not None or st_d is not None:
        f["service_status"] = obs_fact(st_o or st_d, "SCHEDULED", now)

    # Alertas de las estaciones del viaje
    alert_obs = [o for o in by_field[ObsField.ALERT] if o.station_id in (o_st, d_st)]
    names = {}
    if alert_obs:
        names = dict(session.execute(
            select(Station.id, Station.name).where(Station.id.in_([o_st, d_st]))).all())
    alerts = []
    for o in sorted(alert_obs, key=lambda o: (str(o.value.get("alert_id")), str(o.station_id))):
        v = o.value or {}
        fresh = o.valid_until is not None and o.valid_until >= now
        if not fresh:
            status = "NOT_OBSERVED"
        elif Coverage(o.coverage) is Coverage.CONFIRMED_SCOPE and v.get("network_scope") == "AVLD":
            status = "CONFIRMED"
        else:
            status = "REVIEW"
        alerts.append(AlertView(
            alert_id=str(v.get("alert_id")), station_id=str(o.station_id),
            station_name=names.get(o.station_id), category=v.get("category") or "UNKNOWN",
            network_scope=v.get("network_scope") or "UNKNOWN", status=status,
            header=v.get("header"), description=v.get("description"), coverage=o.coverage,
            source=o.source, source_ref=o.source_ref,
            active_from=parse_iso(v.get("active_from")),
            active_until=parse_iso(v.get("active_until")), observed_at=o.last_observed_at,
        ).model_dump(mode="json"))
        _upsert_incident(session, o, fresh)
    f[ALERTS_KEY] = alerts
    f[NEXT_STOPS_KEY] = _next_stops(session, j, stops, f, gdelay)
    f[TEMPORAL_KEY] = compute_temporal_state(j, f, seq_of_stop, now, settings)
    return f, seq_of_stop


def _global_delay(ts, now) -> int | None:
    """Retraso a nivel de viaje (TRIP_STATUS) vigente; 0 publicado es 0, no None."""
    if ts is None or ts.valid_until is None or ts.valid_until < now:
        return None
    d = (ts.value or {}).get("delay_s")
    return None if d is None else int(d)


def _pos_seq(f, seq_of_stop) -> tuple[int | None, dict]:
    pos = f["train_position"]
    if pos.get("quality") != FRESH or not pos.get("value"):
        return None, {}
    pv = pos["value"]
    seq = pv.get("stop_sequence")
    if seq is None:
        seq = seq_of_stop.get(pv.get("stop_id"))
    return seq, pv


def _next_stops(session, j: Journey, stops, f, gdelay) -> list[dict[str, Any]]:
    seq_of_stop = {s.stop_id: q for q, s in sorted(stops.items(), reverse=True)}
    seq, pv = _pos_seq(f, seq_of_stop)
    if seq is None:
        return []
    stopped = pv.get("current_status") == "STOPPED_AT"
    nxt = [stops[q] for q in sorted(stops) if q > seq or (q == seq and not stopped)]
    ids = {s.station_id for s in nxt if s.station_id}
    names = dict(session.execute(select(Station.id, Station.name).where(
        Station.id.in_(ids))).all()) if ids else {}
    out = []
    for s in nxt:
        sched = s.scheduled_arrival_at or s.scheduled_departure_at
        est = sched + timedelta(seconds=gdelay) if sched and gdelay is not None else None
        out.append({
            "stop_sequence": s.stop_sequence, "stop_id": s.stop_id,
            "name": names.get(s.station_id) or s.stop_id,
            "scheduled_at": iso(sched), "estimated_at": iso(est),
            "estimated_kind": FactKind.ESTIMATED.value if est else None,
            "estimated_note": GLOBAL_DELAY_NOTE if est else None,
            "is_traveler_origin": s.stop_sequence == j.origin_stop_sequence,
            "is_traveler_destination": s.stop_sequence == j.destination_stop_sequence,
        })
    return out


def _ts(state: str, basis: str | None, evidence: dict[str, Any]) -> dict[str, Any]:
    label = TEMPORAL_LABELS_ES[state]
    if basis:
        label += f" ({BASIS_ES[basis]})"
    return {"state": state, "label_es": label, "basis": basis, "evidence": evidence}


def compute_temporal_state(j: Journey, f, seq_of_stop, now, settings) -> dict[str, Any]:
    """Estado temporal del viaje (del tren respecto al trayecto del viajero).

    Nunca afirma que el viajero haya embarcado o bajado: describe el tren y el horario.
    """
    if j.service_instance_id is None or j.origin_stop_sequence is None \
            or j.destination_stop_sequence is None:
        return unknown_temporal_state()
    svc = f.get("service_status") or {}
    if Lifecycle(j.lifecycle) is Lifecycle.CANCELLED or (
            svc.get("quality") == FRESH and svc.get("value") == "CANCELLED"):
        return _ts("CANCELLED", "OBSERVED", {"text": "Cancelación publicada por la fuente.",
                                             "source_ref": svc.get("source_ref")})
    dep, dep_b, _ = _when(f, "estimated_departure_at", "scheduled_departure_at")
    arr, arr_b, _ = _when(f, "estimated_arrival_at", "scheduled_arrival_at")
    if dep is None or arr is None:
        return unknown_temporal_state()
    ev: dict[str, Any] = {"departure_at": iso(dep), "departure_basis": dep_b,
                          "arrival_at": iso(arr), "arrival_basis": arr_b}
    boarding = timedelta(minutes=settings.boarding_window_minutes)
    soon = timedelta(minutes=settings.destination_reminder_minutes)
    seq, pv = _pos_seq(f, seq_of_stop)
    lc = Lifecycle(j.lifecycle)
    if lc in (Lifecycle.TRAIN_ARRIVED, Lifecycle.COMPLETED):
        ev["text"] = "El tren llegó al destino del viajero; no confirma el desembarque."
        return _ts("FINISHED", "OBSERVED", ev)
    if seq is not None:
        ev["position"] = {"stop_id": pv.get("stop_id"), "stop_sequence": seq,
                          "current_status": pv.get("current_status"),
                          "source_ref": f["train_position"].get("source_ref")}
        stopped = pv.get("current_status") == "STOPPED_AT"
        if seq > j.destination_stop_sequence or (seq == j.destination_stop_sequence and stopped):
            ev["text"] = ("Posición del tren en o tras el destino del viajero; no confirma el "
                          "desembarque.")
            return _ts("FINISHED", "OBSERVED", ev)
        if seq > j.origin_stop_sequence:
            ev["text"] = "Posición del tren entre el origen y el destino del viajero."
            return _ts("ARRIVING_SOON" if arr - now <= soon else "IN_PROGRESS", "OBSERVED", ev)
        if now >= dep - boarding:
            ev["text"] = ("Ventana de embarque del tren (aún no ha salido del origen); no "
                          "confirma que el viajero haya embarcado.")
            basis = "OBSERVED" if (seq == j.origin_stop_sequence and stopped) else dep_b
            return _ts("BOARDING", basis, ev)
        return _ts("PENDING_DEPARTURE", dep_b, ev)
    if now < dep - boarding:
        return _ts("PENDING_DEPARTURE", dep_b, ev)
    if now < dep and lc is not Lifecycle.TRAIN_EN_ROUTE:
        ev["text"] = "Ventana de embarque del tren; no confirma que el viajero haya embarcado."
        return _ts("BOARDING", dep_b, ev)
    if now < arr - soon:
        return _ts("IN_PROGRESS", arr_b, ev)
    if now < arr:
        return _ts("ARRIVING_SOON", arr_b, ev)
    ev["text"] = "Hora de llegada superada; no confirma el desembarque."
    return _ts("FINISHED", arr_b, ev)


def current_temporal_state(session, j: Journey, now, settings) -> dict[str, Any]:
    """Estado temporal recalculado al consultar (barato, sin red)."""
    if j.service_instance_id is None or j.origin_stop_sequence is None:
        return unknown_temporal_state()
    # Por id (no por la relación): la relación puede estar cacheada con una versión vieja.
    snap = session.get(JourneySnapshot, j.current_snapshot_id) if j.current_snapshot_id else None
    facts = dict(snap.facts) if snap else None
    if facts is None:
        stops = {s.stop_sequence: s for s in session.scalars(select(ServiceInstanceStop).where(
            ServiceInstanceStop.service_instance_id == j.service_instance_id)).all()}
        o, d = stops.get(j.origin_stop_sequence), stops.get(j.destination_stop_sequence)
        if o is None or d is None:
            return unknown_temporal_state()
        facts = empty_snapshot_facts(settings.mode)
        facts["scheduled_departure_at"] = _sched_fact(
            o.scheduled_departure_at or o.scheduled_arrival_at, "", settings.mode)
        facts["scheduled_arrival_at"] = _sched_fact(
            d.scheduled_arrival_at or d.scheduled_departure_at, "", settings.mode)
    for k in ("estimated_departure_at", "estimated_arrival_at", "train_position",
              "service_status"):
        fk = facts.get(k) or {}
        vu = parse_iso(fk.get("valid_until"))
        if fk.get("quality") == FRESH and vu is not None and vu < now:
            facts[k] = dict(fk, quality=STALE)
    return compute_temporal_state(j, facts, {}, now, settings)


def _enum(cls, value, default):
    try:
        return cls(value)
    except ValueError:
        return default


def _upsert_incident(session, o: Observation, fresh: bool) -> None:
    v = o.value or {}
    ext = str(v.get("alert_id"))
    inc = session.scalars(select(AccessibilityIncident).where(
        AccessibilityIncident.source == o.source,
        AccessibilityIncident.external_id == ext)).first()
    data = dict(
        station_id=o.station_id,
        network_scope=_enum(NetworkScope, v.get("network_scope"), NetworkScope.UNKNOWN),
        category=_enum(IncidentCategory, v.get("category"), IncidentCategory.UNKNOWN),
        coverage=o.coverage,
        status=IncidentStatus.ACTIVE if fresh else IncidentStatus.NOT_OBSERVED,
        evidence={k: v.get(k) for k in ("header", "description", "cause", "effect", "url",
                                         "route_ids", "language")} | {"source_ref": o.source_ref},
        content_hash=o.content_hash,
        active_from=parse_iso(v.get("active_from")),
        active_until=parse_iso(v.get("active_until")),
        last_observed_at=o.last_observed_at,
    )
    if inc is None:
        session.add(AccessibilityIncident(id=uuid.uuid4(), source=o.source, external_id=ext,
                                          first_observed_at=o.first_observed_at, **data))
    else:
        for k, val in data.items():
            if getattr(inc, k) != val:
                setattr(inc, k, val)


def semantic_hash(facts: dict[str, Any]) -> str:
    sem: dict[str, Any] = {
        k: {x: facts[k].get(x) for x in ("value", "quality", "kind", "source")}
        for k in FACT_KEYS
    }
    # La posición versiona por estado/parada, no por cada movimiento (sin lat/lon).
    pos = sem["train_position"]
    if isinstance(pos.get("value"), dict):
        pos["value"] = {k: v for k, v in pos["value"].items() if k not in ("lat", "lon")}
    ts = facts.get(TEMPORAL_KEY) or {}
    sem[TEMPORAL_KEY] = [ts.get("state"), ts.get("basis")]
    sem[NEXT_STOPS_KEY] = [[s.get("stop_id"), s.get("estimated_at")]
                           for s in facts.get(NEXT_STOPS_KEY) or []]
    sem[ALERTS_KEY] = [
        {x: a.get(x) for x in ("alert_id", "station_id", "status", "category",
                               "network_scope", "header", "coverage")}
        for a in facts[ALERTS_KEY]
    ]
    return sha(canon(sem))


class EventWriter:
    def __init__(self, session, journey: Journey, snapshot_id, now, mode) -> None:
        self.session, self.j, self.snapshot_id, self.now, self.mode = (
            session, journey, snapshot_id, now, mode)
        rows = session.scalars(select(Event).where(Event.journey_id == journey.id)).all()
        self.by_key: dict[str, list[Event]] = defaultdict(list)
        for e in sorted(rows, key=lambda e: e.sequence):
            self.by_key[e.object_key].append(e)
        self.created = 0

    def last(self, key: str) -> Event | None:
        lst = self.by_key.get(key)
        return lst[-1] if lst else None

    def types(self, key: str) -> set[str]:
        return {EventType(e.type) for e in self.by_key.get(key, [])}

    def emit(self, etype: EventType, key: str, priority: Priority, previous, current,
             evidence: list | None = None, communicable: bool = True) -> Event:
        seq = len(self.by_key[key]) + 1
        dedup = sha(f"{self.j.id}|{etype.value}|{key}|{seq}|{canon(previous)}|{canon(current)}")
        ev = Event(
            id=uuid.uuid4(), journey_id=self.j.id, type=etype, priority=priority,
            status=EventStatus.PENDING if communicable else EventStatus.INTERNAL,
            mode=self.mode, object_key=key, sequence=seq, previous=previous, current=current,
            evidence_refs=[e for e in (evidence or []) if e], communication_allowed=communicable,
            snapshot_id=self.snapshot_id, occurred_at=self.now, detected_at=self.now,
            dedup_key=dedup,
        )
        self.session.add(ev)
        if communicable:
            self.session.add(Outbox(
                id=uuid.uuid4(), event_id=ev.id, destination="agent", priority=priority,
                state=OutboxState.PENDING, available_at=self.now, attempts=0,
                idempotency_key=f"evt:{ev.id}:agent",
                payload={"event_id": str(ev.id), "journey_id": str(self.j.id),
                         "type": etype.value, "priority": priority.value,
                         "previous": previous, "current": current},
            ))
        self.by_key[key].append(ev)
        self.created += 1
        return ev


def _project(session, journey_id, now, settings, events: bool = True):
    """Devuelve (snapshot | None, snapshot_creado, eventos_creados)."""
    j = session.get(Journey, journey_id)
    if j is None or j.service_instance_id is None or j.origin_stop_sequence is None \
            or j.destination_stop_sequence is None:
        return None, False, 0
    stops = {s.stop_sequence: s for s in session.scalars(select(ServiceInstanceStop).where(
        ServiceInstanceStop.service_instance_id == j.service_instance_id)).all()}
    if j.origin_stop_sequence not in stops or j.destination_stop_sequence not in stops:
        return None, False, 0
    mode = settings.mode
    facts, seq_of_stop = _build(session, j, stops, now, settings)
    h = semantic_hash(facts)
    current = session.get(JourneySnapshot, j.current_snapshot_id) if j.current_snapshot_id else None
    created = False
    if current is not None and current.semantic_hash == h:
        snap = current
    else:
        last_v = session.scalar(select(func.max(JourneySnapshot.version)).where(
            JourneySnapshot.journey_id == j.id)) or 0
        snap = JourneySnapshot(id=uuid.uuid4(), journey_id=j.id, version=last_v + 1, mode=mode,
                               as_of=now, facts=facts, accessibility_coverage=Coverage.PARTIAL,
                               semantic_hash=h)
        session.add(snap)
        session.flush()
        j.current_snapshot_id = snap.id
        created = True
    if not events or Lifecycle(j.lifecycle) not in EVENT_LIFECYCLES:
        return snap, created, 0
    ev = EventWriter(session, j, snap.id, now, mode)
    _lifecycle(j, facts, seq_of_stop, ev)
    _evaluate(j, facts, ev, now, settings)
    return snap, created, ev.created


def _lifecycle(j: Journey, f, seq_of_stop, ev: EventWriter) -> None:
    svc = f["service_status"]
    if svc["quality"] == FRESH and svc["value"] == "CANCELLED" \
            and j.lifecycle != Lifecycle.CANCELLED:
        j.lifecycle = Lifecycle.CANCELLED
        return
    pos = f["train_position"]
    if pos["quality"] != FRESH or not pos["value"]:
        return
    if j.lifecycle not in (Lifecycle.MONITORING, Lifecycle.TRAIN_EN_ROUTE):
        return
    pv = pos["value"]
    seq = pv.get("stop_sequence")
    if seq is None:
        seq = seq_of_stop.get(pv.get("stop_id"))
    if seq is None:
        return
    evidence = [pos["source_ref"]]
    if j.lifecycle == Lifecycle.MONITORING and seq > j.origin_stop_sequence:
        j.lifecycle = Lifecycle.TRAIN_EN_ROUTE
        ev.emit(EventType.TRAIN_DEPARTED, "lifecycle", Priority.INFO,
                {"value": Lifecycle.MONITORING.value},
                brief(pos, value=Lifecycle.TRAIN_EN_ROUTE.value, position=pv),
                evidence, communicable=False)
    if pv.get("current_status") == "STOPPED_AT" and seq == j.destination_stop_sequence:
        prev = j.lifecycle.value if hasattr(j.lifecycle, "value") else str(j.lifecycle)
        j.lifecycle = Lifecycle.TRAIN_ARRIVED
        ev.emit(EventType.TRAIN_ARRIVED, "lifecycle", Priority.INFO, {"value": prev},
                brief(pos, value=Lifecycle.TRAIN_ARRIVED.value, position=pv), evidence)


def _when(f, est_key: str, sched_key: str):
    """Hora vigente: estimada FRESH; si no, programada (etiquetada)."""
    est = f[est_key]
    if est["quality"] == FRESH and est["value"]:
        return parse_iso(est["value"]), "ESTIMATED", est
    sch = f[sched_key]
    if sch["value"]:
        return parse_iso(sch["value"]), "SCHEDULED", sch
    return None, None, None


def _earliest(f, est_key, sched_key):
    times = [parse_iso(f[sched_key]["value"])]
    if f[est_key]["quality"] == FRESH:
        times.append(parse_iso(f[est_key]["value"]))
    times = [t for t in times if t]
    return min(times) if times else None


def _evaluate(j: Journey, f, ev: EventWriter, now, settings) -> None:
    lc = Lifecycle(j.lifecycle)
    window = timedelta(minutes=settings.boarding_window_minutes)
    # LIVE: un trayecto ya finalizado (por horario u observación) no genera retrasos ni vías.
    finished = settings.mode is Mode.LIVE and (f.get(TEMPORAL_KEY) or {}).get("state") in (
        "FINISHED", "CANCELLED")

    # --- Vías ---
    track_specs = [("arrival_track", _earliest(f, "estimated_arrival_at", "scheduled_arrival_at"))]
    if lc is Lifecycle.MONITORING:
        track_specs.insert(0, ("departure_track",
                               _earliest(f, "estimated_departure_at", "scheduled_departure_at")))
    for key, target in ([] if finished else track_specs):
        fact = f[key]
        if fact["quality"] != FRESH or fact["value"] is None:
            continue
        last = ev.last(key)
        cur = brief(fact, fact=key)
        if last is None:
            ev.emit(EventType.PLATFORM_ASSIGNED, key, Priority.IMPORTANT, None, cur,
                    [fact["source_ref"]])
        elif (last.current or {}).get("value") != fact["value"]:
            urgent = target is not None and target - now <= window
            ev.emit(EventType.PLATFORM_CHANGED, key,
                    Priority.URGENT if urgent else Priority.IMPORTANT, last.current, cur,
                    [fact["source_ref"]])

    # --- Retraso (un solo objeto por viaje) ---
    fk = "departure_delay_s" if lc is Lifecycle.MONITORING else "arrival_delay_s"
    fact = f[fk]
    if not finished and fact["quality"] == FRESH and fact["value"] is not None:
        d = int(fact["value"])
        last = ev.last("delay")
        active = last is not None and last.type != EventType.DELAY_CLEARED
        cur = brief(fact, fact=fk)
        if not active and d >= settings.delay_threshold_seconds:
            ev.emit(EventType.DELAY_DETECTED, "delay", Priority.IMPORTANT,
                    last.current if last else None, cur, [fact["source_ref"]])
        elif active:
            ann = (last.current or {}).get("value")
            if d < settings.delay_cleared_below_seconds:
                ev.emit(EventType.DELAY_CLEARED, "delay", Priority.INFO, last.current, cur,
                        [fact["source_ref"]])
            elif ann is None or abs(d - int(ann)) >= settings.delay_change_threshold_seconds:
                ev.emit(EventType.DELAY_CHANGED, "delay", Priority.IMPORTANT, last.current, cur,
                        [fact["source_ref"]])

    # --- Cancelación / parada omitida ---
    svc = f["service_status"]
    cancelled = lc is Lifecycle.CANCELLED or (svc["quality"] == FRESH
                                              and svc["value"] == "CANCELLED")
    if svc["quality"] == FRESH and svc["value"] in ("CANCELLED", "STOP_SKIPPED"):
        last = ev.last("service")
        if last is None or (last.current or {}).get("value") != svc["value"]:
            et = EventType.TRAIN_CANCELLED if svc["value"] == "CANCELLED" else EventType.STOP_SKIPPED
            ev.emit(et, "service", Priority.URGENT, last.current if last else None, brief(svc),
                    [svc["source_ref"]])

    # --- Accesibilidad ---
    for a in f[ALERTS_KEY]:
        key = f"alert:{a['alert_id']}"
        types = ev.types(key)
        if a["status"] == "CONFIRMED" and EventType.ACCESSIBILITY_INCIDENT not in types:
            ev.emit(EventType.ACCESSIBILITY_INCIDENT, key, Priority.IMPORTANT, None, a,
                    [a.get("source_ref")])
        elif a["status"] == "REVIEW" and not types:
            ev.emit(EventType.ACCESSIBILITY_REVIEW, key, Priority.INFO, None, a,
                    [a.get("source_ref")], communicable=False)

    # --- Recordatorios ---
    if not cancelled and not finished:
        specs = []
        if lc is Lifecycle.MONITORING:
            specs.append((EventType.DEPARTURE_APPROACHING, "departure_reminder",
                          "estimated_departure_at", "scheduled_departure_at",
                          settings.departure_reminder_minutes))
        if lc is Lifecycle.TRAIN_EN_ROUTE:
            specs.append((EventType.DESTINATION_APPROACHING, "destination_reminder",
                          "estimated_arrival_at", "scheduled_arrival_at",
                          settings.destination_reminder_minutes))
        for et, key, ek, sk, minutes in specs:
            if ev.last(key) is not None:
                continue
            target, basis, fact = _when(f, ek, sk)
            if target and target - timedelta(minutes=minutes) <= now < target:
                ev.emit(et, key, Priority.INFO, None,
                        brief(fact, value=iso(target), basis=basis, minutes_before=minutes),
                        [fact.get("source_ref")])

    # --- Caducidad (una vez por episodio) ---
    for k in ("departure_track", "arrival_track", "estimated_departure_at",
              "estimated_arrival_at"):
        fact = f[k]
        if fact["quality"] != STALE:
            continue
        key = f"staleness:{k}"
        last = ev.last(key)
        if last is not None and (last.current or {}).get("valid_until") == fact["valid_until"]:
            continue
        ev.emit(EventType.SOURCE_STALE, key, Priority.INFO,
                brief(fact, quality=FRESH), brief(fact, fact=k), [fact["source_ref"]],
                communicable=False)
