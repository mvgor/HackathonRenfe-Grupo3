"""Adaptadores GTFS-RT JSON de Renfe (SDD §4.2-§4.4). Texto externo = dato."""

from __future__ import annotations

import unicodedata
from typing import Any

from app.connectors.base import (
    BaseAdapter, as_list, g, iso, parse_start_date, parse_ts, to_float, to_int, to_str,
)
from app.domain.contracts import (
    NormalizedBatch, NormalizedObservation, RailRef, RejectedRecord,
)
from app.domain.enums import (
    Completeness, Coverage, FactKind, IncidentCategory, NetworkScope, ObsField, SourceId,
)

_POS_STATUS = {0: "INCOMING_AT", 1: "STOPPED_AT", 2: "IN_TRANSIT_TO"}
_POS_NAMES = set(_POS_STATUS.values())


def _entities(payload: Any) -> list:
    return as_list(g(payload, "entity"))


class _GtfsRtAdapter(BaseAdapter):
    def is_empty(self, payload: Any) -> bool:
        return not _entities(payload)

    def source_timestamp(self, payload: Any):
        return parse_ts(g(g(payload, "header"), "timestamp"))

    def _batch(self, result) -> NormalizedBatch:
        return NormalizedBatch(
            self.source_id, result.scope, self.schema_version, Completeness.FULL
        )


class RenfePositionsAdapter(_GtfsRtAdapter):
    source_id = SourceId.RENFE_POSITIONS
    schema_version = "gtfsrt-json-vp.v1"

    def normalize(self, result) -> NormalizedBatch:
        batch, hdr_ts = self._batch(result), result.source_timestamp
        for i, ent in enumerate(_entities(result.payload)):
            sref = f"{self.ref_prefix}:renfe-positions:{to_str(g(ent, 'id')) or i}"
            v = g(ent, "vehicle")
            trip, pos = g(v, "trip"), g(v, "position")
            lat, lon = to_float(g(pos, "latitude")), to_float(g(pos, "longitude"))
            if not to_str(g(trip, "tripId")):
                batch.rejected.append(RejectedRecord(sref, "MISSING_TRIP_ID"))
            elif lat is None or lon is None:
                batch.rejected.append(RejectedRecord(sref, "MISSING_COORDINATES"))
            elif not (-90 <= lat <= 90 and -180 <= lon <= 180):
                batch.rejected.append(RejectedRecord(sref, "COORDINATES_OUT_OF_RANGE"))
            else:
                st = g(v, "currentStatus")
                st = _POS_STATUS.get(st) if isinstance(st, int) else to_str(st)
                seq, sid = to_int(g(v, "currentStopSequence")), to_str(g(v, "stopId"))
                label = to_str(g(g(v, "vehicle"), "label"))
                batch.observations.append(NormalizedObservation(
                    source=self.source_id, field=ObsField.POSITION, kind=FactKind.OBSERVED,
                    value={"lat": lat, "lon": lon,
                           "current_status": st if st in _POS_NAMES else None,
                           "stop_id": sid, "stop_sequence": seq,
                           "vehicle_label": label},
                    # Renfe publica sin startDate: el motor resuelve el día (observe.Resolver).
                    ref=RailRef(trip_id=to_str(g(trip, "tripId")),
                                start_date=parse_start_date(g(trip, "startDate")),
                                train_number=label if label and label.isdigit() else None,
                                stop_id=sid, stop_sequence=seq),
                    source_ref=sref, source_timestamp=parse_ts(g(v, "timestamp")) or hdr_ts,
                    coverage=Coverage.UNKNOWN))
        return batch


class RenfeTripUpdatesAdapter(_GtfsRtAdapter):
    source_id = SourceId.RENFE_TRIP_UPDATES
    schema_version = "gtfsrt-json-tu.v1"

    def normalize(self, result) -> NormalizedBatch:
        batch, hdr_ts = self._batch(result), result.source_timestamp
        for i, ent in enumerate(_entities(result.payload)):
            sref = f"{self.ref_prefix}:renfe-updates:{to_str(g(ent, 'id')) or i}"
            tu = g(ent, "tripUpdate")
            trip = g(tu, "trip")
            tid = to_str(g(trip, "tripId"))
            if not tid:
                batch.rejected.append(RejectedRecord(sref, "MISSING_TRIP_ID"))
                continue
            sd = parse_start_date(g(trip, "startDate"))
            ts = parse_ts(g(tu, "timestamp")) or hdr_ts
            rel = to_str(g(trip, "scheduleRelationship"))
            batch.observations.append(NormalizedObservation(
                source=self.source_id, field=ObsField.TRIP_STATUS, kind=FactKind.ESTIMATED,
                value={"schedule_relationship": rel, "delay_s": to_int(g(tu, "delay"))},
                ref=RailRef(trip_id=tid, start_date=sd), source_ref=sref,
                source_timestamp=ts))
            for j, stu in enumerate(as_list(g(tu, "stopTimeUpdate"))):
                arr, dep = g(stu, "arrival"), g(stu, "departure")
                sid, seq = to_str(g(stu, "stopId")), to_int(g(stu, "stopSequence"))
                if sid is None and seq is None:
                    batch.rejected.append(RejectedRecord(f"{sref}:stu-{j}", "MISSING_STOP"))
                    continue
                batch.observations.append(NormalizedObservation(
                    source=self.source_id, field=ObsField.STOP_TIME, kind=FactKind.ESTIMATED,
                    value={"arrival_time": iso(parse_ts(g(arr, "time"))),
                           "arrival_delay_s": to_int(g(arr, "delay")),
                           "departure_time": iso(parse_ts(g(dep, "time"))),
                           "departure_delay_s": to_int(g(dep, "delay")),
                           "schedule_relationship": to_str(g(stu, "scheduleRelationship"))},
                    ref=RailRef(trip_id=tid, start_date=sd, stop_id=sid, stop_sequence=seq),
                    source_ref=f"{sref}:stu-{j}", source_timestamp=ts))
        return batch


def _fold(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s.lower())
                   if unicodedata.category(c) != "Mn")


# Reglas deterministas, por orden de prioridad (texto sin tildes y en minúsculas).
_RULES = (
    (("ascensor",), IncidentCategory.ELEVATOR_OUTAGE),
    (("escalera mecanica", "escaleras mecanicas"), IncidentCategory.ESCALATOR_OUTAGE),
    (("acceso cerrado", "acceso restringido", "acceso limitado", "acceso no disponible",
      "restriccion de acceso", "acceso clausurado"), IncidentCategory.ACCESS_RESTRICTION),
    (("interrumpid", "suspendid", "circulacion", "retraso", "incidencia en la linea"),
     IncidentCategory.SERVICE_DISRUPTION),
)


def classify_alert(text: str) -> IncidentCategory:
    t = _fold(text)
    for words, cat in _RULES:
        if any(w in t for w in words):
            return cat
    return IncidentCategory.UNKNOWN if not t.strip() else IncidentCategory.OTHER


def _tr(v: Any) -> tuple[str | None, str | None]:
    """TranslatedString -> (texto, idioma); acepta cadena simple."""
    if isinstance(v, str):
        return to_str(v), None
    tr = as_list(g(v, "translation"))
    first = tr[0] if tr else None
    return to_str(g(first, "text")), to_str(g(first, "language"))


class RenfeAlertsAdapter(_GtfsRtAdapter):
    """Feed de Cercanías: por defecto CERCANIAS/PARTIAL; `x_network_scope`/`x_coverage`
    (extensión sintética del fixture demo) los sustituyen si traen valores válidos."""

    source_id = SourceId.RENFE_ALERTS
    schema_version = "gtfsrt-json-al.v1"

    def normalize(self, result) -> NormalizedBatch:
        batch, hdr_ts = self._batch(result), result.source_timestamp
        for i, ent in enumerate(_entities(result.payload)):
            aid = to_str(g(ent, "id")) or str(i)
            sref = f"{self.ref_prefix}:renfe-alerts:{aid}"
            al = g(ent, "alert")
            if not isinstance(al, dict):
                batch.rejected.append(RejectedRecord(sref, "MISSING_ALERT"))
                continue
            header, lang = _tr(g(al, "headerText"))
            desc, lang2 = _tr(g(al, "descriptionText"))
            url, _ = _tr(g(al, "url"))
            period = (as_list(g(al, "activePeriod")) or [None])[0]
            informed = [e for e in as_list(g(al, "informedEntity")) if isinstance(e, dict)]
            stops = [to_str(g(e, "stopId")) for e in informed if to_str(g(e, "stopId"))]
            routes = sorted({to_str(g(e, "routeId")) for e in informed if to_str(g(e, "routeId"))})
            scope = NetworkScope.CERCANIAS
            if to_str(al.get("x_network_scope")) in {m.value for m in NetworkScope}:
                scope = NetworkScope(al["x_network_scope"])
            cov = Coverage.PARTIAL
            if to_str(al.get("x_coverage")) in {m.value for m in Coverage}:
                cov = Coverage(al["x_coverage"])
            value = {"alert_id": aid,
                     "category": classify_alert(f"{header or ''} {desc or ''}"),
                     "network_scope": scope, "header": header, "description": desc,
                     "language": lang or lang2, "cause": to_str(g(al, "cause")),
                     "effect": to_str(g(al, "effect")), "url": url,
                     "active_from": iso(parse_ts(g(period, "start"))),
                     "active_until": iso(parse_ts(g(period, "end"))), "route_ids": routes}
            for stop in (dict.fromkeys(stops) or [None]):
                batch.observations.append(NormalizedObservation(
                    source=self.source_id, field=ObsField.ALERT, kind=FactKind.OBSERVED,
                    value=dict(value), ref=RailRef(stop_id=stop),
                    source_ref=f"{sref}:{stop or 'no-stop'}", source_timestamp=hdr_ts,
                    coverage=cov))
        return batch
