"""Matching reserva -> servicio ferroviario (SDD §7.1). Sin aproximaciones por nombre/GPS."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

import sqlalchemy as sa
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import (
    AuditLog,
    GtfsCalendar,
    GtfsCalendarDate,
    GtfsImport,
    GtfsStopTime,
    GtfsTrip,
    Journey,
    ServiceInstance,
    ServiceInstanceStop,
    StationIdentifier,
)
from app.demo.constants import TZ
from app.domain.enums import GtfsImportStatus, IdNamespace, Lifecycle, MatchStatus


@dataclass
class MatchOutcome:
    status: MatchStatus
    service_instance_id: uuid.UUID | None = None
    candidates: list[dict] = field(default_factory=list)


def _secs_to_utc(service_date: date, secs: int) -> datetime:
    noon = datetime.combine(service_date, time(12, 0), tzinfo=TZ).astimezone(UTC)
    return noon - timedelta(hours=12) + timedelta(seconds=secs)


def _service_active(session: Session, imp_id, service_id: str, d: date) -> bool:
    exc = session.get(GtfsCalendarDate, (imp_id, service_id, d))
    if exc is not None:
        return exc.exception_type == 1
    cal = session.get(GtfsCalendar, (imp_id, service_id))
    if cal is None or not (cal.start_date <= d <= cal.end_date):
        return False
    return cal.weekdays[d.weekday()] == "1"


def _stop_ids(session: Session, station_id) -> set[str]:
    return set(
        session.scalars(
            sa.select(StationIdentifier.external_id).where(
                StationIdentifier.station_id == station_id,
                StationIdentifier.namespace == IdNamespace.GTFS,
            )
        )
    )


def _evaluate(session, imp, trip: GtfsTrip, sd: date, o_ids, d_ids, journey, tol) -> dict | None:
    sts = session.scalars(
        sa.select(GtfsStopTime)
        .where(GtfsStopTime.import_id == imp.id, GtfsStopTime.trip_id == trip.trip_id)
        .order_by(GtfsStopTime.stop_sequence)
    ).all()
    best = None
    for o in (s for s in sts if s.stop_id in o_ids):
        for d in (s for s in sts if s.stop_id in d_ids and s.stop_sequence > o.stop_sequence):
            dep_s = o.departure_secs if o.departure_secs is not None else o.arrival_secs
            arr_s = d.arrival_secs if d.arrival_secs is not None else d.departure_secs
            if dep_s is None or arr_s is None:
                continue
            dep = _secs_to_utc(sd, dep_s)
            arr = _secs_to_utc(sd, arr_s)
            dd = abs((dep - journey.booked_departure_at).total_seconds()) / 60
            da = abs((arr - journey.booked_arrival_at).total_seconds()) / 60
            if tol is not None and (dd > tol or da > tol):
                continue
            best = {
                "candidate_key": f"{trip.trip_id}@{sd.isoformat()}",
                "gtfs_trip_id": trip.trip_id,
                "service_date": sd.isoformat(),
                "route_id": trip.route_id,
                "origin_stop_sequence": o.stop_sequence,
                "destination_stop_sequence": d.stop_sequence,
                "scheduled_departure_at": dep.isoformat(),
                "scheduled_arrival_at": arr.isoformat(),
                "departure_diff_min": round(dd, 1),
                "arrival_diff_min": round(da, 1),
            }
            return best
    return best


def _materialize(session: Session, imp: GtfsImport, journey: Journey, cand: dict) -> ServiceInstance:
    sd = date.fromisoformat(cand["service_date"])
    si = session.scalars(
        sa.select(ServiceInstance).where(
            ServiceInstance.service_date == sd,
            ServiceInstance.operator == journey.operator,
            ServiceInstance.gtfs_trip_id == cand["gtfs_trip_id"],
        )
    ).first()
    if si is None:
        si = ServiceInstance(
            service_date=sd, operator=journey.operator, train_number=journey.train_number,
            gtfs_trip_id=cand["gtfs_trip_id"], import_id=imp.id,
        )
        session.add(si)
        session.flush()
    if not session.scalars(
        sa.select(ServiceInstanceStop).where(ServiceInstanceStop.service_instance_id == si.id)
    ).first():
        sts = session.scalars(
            sa.select(GtfsStopTime)
            .where(GtfsStopTime.import_id == imp.id, GtfsStopTime.trip_id == si.gtfs_trip_id)
            .order_by(GtfsStopTime.stop_sequence)
        ).all()
        by_stop = {}
        for ident in session.scalars(
            sa.select(StationIdentifier).where(StationIdentifier.namespace == IdNamespace.GTFS)
        ):
            by_stop[ident.external_id] = ident.station_id
        for s in sts:
            session.add(
                ServiceInstanceStop(
                    service_instance_id=si.id, stop_sequence=s.stop_sequence, stop_id=s.stop_id,
                    station_id=by_stop.get(s.stop_id),
                    scheduled_arrival_at=(
                        _secs_to_utc(sd, s.arrival_secs) if s.arrival_secs is not None else None
                    ),
                    scheduled_departure_at=(
                        _secs_to_utc(sd, s.departure_secs) if s.departure_secs is not None else None
                    ),
                )
            )
        session.flush()
    return si


def resolve_journey(
    session: Session, journey_id, *, clock, actor: str = "system",
    approve_service_instance_id=None,
) -> MatchOutcome:
    journey = session.get(Journey, journey_id)
    if journey is None:
        raise LookupError(f"Viaje inexistente: {journey_id}")
    tol = get_settings().match_tolerance_minutes
    imp = session.scalars(
        sa.select(GtfsImport).where(GtfsImport.status == GtfsImportStatus.ACTIVE)
    ).first()

    def _unresolved(reason: str, cands: list[dict], status=MatchStatus.UNRESOLVED) -> MatchOutcome:
        journey.service_instance_id = None
        journey.origin_stop_sequence = None
        journey.destination_stop_sequence = None
        journey.match_status = status
        journey.match_evidence = {
            "reason": reason, "tolerance_minutes": tol, "candidates": cands,
            "evaluated_at": clock.now().isoformat(),
        }
        session.flush()
        return MatchOutcome(status, None, cands)

    if imp is None:
        return _unresolved("NO_ACTIVE_GTFS", [])

    o_ids = _stop_ids(session, journey.origin_station_id)
    d_ids = _stop_ids(session, journey.destination_station_id)
    local_day = journey.booked_departure_at.astimezone(TZ).date()
    trips = session.scalars(
        sa.select(GtfsTrip).where(
            GtfsTrip.import_id == imp.id, GtfsTrip.trip_short_name == journey.train_number
        )
    ).all()

    def _find(t):
        out = []
        for sd in (local_day, local_day - timedelta(days=1)):
            for trip in trips:
                if _service_active(session, imp.id, trip.service_id, sd):
                    c = _evaluate(session, imp, trip, sd, o_ids, d_ids, journey, t)
                    if c:
                        out.append(c)
        return out

    if approve_service_instance_id is not None:
        key = str(approve_service_instance_id)
        cands = _find(None)
        chosen = next((c for c in cands if c["candidate_key"] == key), None)
        if chosen is None:
            try:
                si0 = session.get(ServiceInstance, uuid.UUID(key))
            except ValueError:
                si0 = None
            if si0 is not None:
                chosen = next(
                    (c for c in cands if c["gtfs_trip_id"] == si0.gtfs_trip_id
                     and c["service_date"] == si0.service_date.isoformat()),
                    None,
                )
        if chosen is None:
            raise LookupError("El servicio aprobado no es compatible con el viaje")
        si = _materialize(session, imp, journey, chosen)
        _apply(journey, si, chosen, MatchStatus.MANUAL_VERIFIED, {
            "approved_by": actor, "candidates": cands, "tolerance_minutes": tol,
            "approved": chosen["candidate_key"],
        })
        session.add(AuditLog(
            at=clock.now(), actor=actor, action="journey.match_approved",
            entity_type="journey", entity_id=str(journey.id),
            changes={"service_instance_id": str(si.id), "candidate": chosen["candidate_key"]},
        ))
        session.flush()
        return MatchOutcome(MatchStatus.MANUAL_VERIFIED, si.id, cands)

    cands = _find(tol)
    if len(cands) == 1:
        si = _materialize(session, imp, journey, cands[0])
        _apply(journey, si, cands[0], MatchStatus.MATCHED, {
            "candidates": cands, "tolerance_minutes": tol, "gtfs_import_id": str(imp.id),
        })
        session.flush()
        return MatchOutcome(MatchStatus.MATCHED, si.id, cands)
    if not cands:
        return _unresolved("NO_CANDIDATE", [])
    variants = _equivalent_variants(cands, tol)
    if variants is not None:
        chosen, aliases = variants
        si = _materialize(session, imp, journey, chosen)
        si.alias_trip_ids = sorted(set(si.alias_trip_ids or []) | set(aliases))
        _apply(journey, si, chosen, MatchStatus.MATCHED, {
            "candidates": cands, "tolerance_minutes": tol, "gtfs_import_id": str(imp.id),
            "variant_resolution": {
                "rule": "SAME_TRAIN_SAME_TIMES",
                "chosen_trip_id": chosen["gtfs_trip_id"],
                "alias_trip_ids": aliases,
                "note": "Variantes del mismo tren con las mismas horas en el origen y el "
                        "destino del viajero: no es una ambigüedad real.",
            },
        })
        session.flush()
        return MatchOutcome(MatchStatus.MATCHED, si.id, cands)
    return _unresolved("MULTIPLE_CANDIDATES", cands, MatchStatus.AMBIGUOUS)


def _equivalent_variants(cands: list[dict], tol) -> tuple[dict, list[str]] | None:
    """Varios trip_id del mismo tren y día con las mismas horas del viajero -> uno, con alias."""
    if len({c["service_date"] for c in cands}) != 1:
        return None
    tol_s = (tol or 0) * 60
    for key in ("scheduled_departure_at", "scheduled_arrival_at"):
        times = [datetime.fromisoformat(c[key]) for c in cands]
        if (max(times) - min(times)).total_seconds() > tol_s:
            return None
    chosen = min(cands, key=lambda c: (c["departure_diff_min"] + c["arrival_diff_min"],
                                       c["gtfs_trip_id"]))
    return chosen, sorted({c["gtfs_trip_id"] for c in cands})


def _apply(journey: Journey, si: ServiceInstance, cand: dict, status, evidence: dict[str, Any]):
    journey.service_instance_id = si.id
    journey.service_date = si.service_date
    journey.origin_stop_sequence = cand["origin_stop_sequence"]
    journey.destination_stop_sequence = cand["destination_stop_sequence"]
    journey.match_status = status
    journey.match_evidence = evidence
    journey.lifecycle = Lifecycle.MONITORING
