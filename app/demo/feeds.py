"""Feeds sintéticos del guion DEMO-01 (SDD §12). Dependen solo de clock.now()."""

from __future__ import annotations

from datetime import datetime, timedelta

from app.connectors.adif import AdifBoardAdapter
from app.connectors.renfe import (
    RenfeAlertsAdapter, RenfePositionsAdapter, RenfeTripUpdatesAdapter,
)
from app.demo import constants as C
from app.domain.contracts import SourceScope
from app.domain.enums import Direction, FetchStatus, SourceId

START_DATE = "20261214"
DELAY_S = 720
DEP, ARR = C.local(10, 0), C.local(11, 30)
POS_FROM, POS_TO = C.local(10, 12), C.local(11, 42)
A = (40.4065, -3.6890)  # coordenadas sintéticas
B = (41.6560, -0.8773)
OK = FetchStatus.OK


def _now(clock) -> datetime:
    return clock.now().astimezone(C.TZ).replace(microsecond=0)


def _hdr(now: datetime) -> dict:
    return {"gtfsRealtimeVersion": "2.0", "timestamp": str(int(now.timestamp()))}


def _trip() -> dict:
    return {"tripId": C.GTFS_TRIP_ID, "startDate": START_DATE}


def _updates(clock):
    def transport(scope: SourceScope):
        now = _now(clock)
        ents = []
        if now >= C.local(9, 0):
            d = DELAY_S if now >= C.local(9, 20) else 0
            sec = timedelta(seconds=d)
            ents.append({"id": "tu-1", "tripUpdate": {
                "trip": {**_trip(), "scheduleRelationship": "SCHEDULED"},
                "delay": d, "timestamp": str(int(now.timestamp())),
                "stopTimeUpdate": [
                    {"stopSequence": 1, "stopId": C.ORIGIN_GTFS_STOP,
                     "scheduleRelationship": "SCHEDULED",
                     "departure": {"time": str(int((DEP + sec).timestamp())), "delay": d}},
                    {"stopSequence": 2, "stopId": C.DEST_GTFS_STOP,
                     "scheduleRelationship": "SCHEDULED",
                     "arrival": {"time": str(int((ARR + sec).timestamp())), "delay": d}},
                ]}})
        return OK, {"header": _hdr(now), "entity": ents}, None, 200
    return transport


def _positions(clock):
    def transport(scope: SourceScope):
        now = _now(clock)
        ents = []
        if now >= POS_FROM:
            stopped = now >= POS_TO
            f = 1.0 if stopped else (now - POS_FROM) / (POS_TO - POS_FROM)
            ents.append({"id": "vp-1", "vehicle": {
                "trip": _trip(), "vehicle": {"label": C.TRAIN_NUMBER},
                "position": {"latitude": round(A[0] + (B[0] - A[0]) * f, 5),
                             "longitude": round(A[1] + (B[1] - A[1]) * f, 5)},
                "currentStatus": "STOPPED_AT" if stopped else "IN_TRANSIT_TO",
                "stopId": C.DEST_GTFS_STOP, "currentStopSequence": 2,
                "timestamp": str(int(now.timestamp()))}})
        return OK, {"header": _hdr(now), "entity": ents}, None, 200
    return transport


def _alerts(clock):
    def alert(aid, header, desc, start, extra=None):
        al = {"activePeriod": [{"start": str(int(start.timestamp()))}],
              "informedEntity": [{"stopId": C.ORIGIN_GTFS_STOP}],
              "headerText": {"translation": [{"text": header, "language": "es"}]},
              "descriptionText": {"translation": [{"text": desc, "language": "es"}]}}
        al.update(extra or {})
        return {"id": aid, "alert": al}

    def transport(scope: SourceScope):
        now = _now(clock)
        ents = []
        if now >= C.local(9, 43):
            ents.append(alert("DEMO-ALERT-1", "Aviso sintético: ascensor averiado",
                              "Ascensor averiado en la estación (dato sintético de demo).",
                              C.local(9, 43)))
        if now >= C.local(9, 44):
            ents.append(alert("DEMO-ALERT-2", "Aviso sintético: acceso restringido",
                              "Acceso restringido en la estación (dato sintético de demo).",
                              C.local(9, 44),
                              {"x_network_scope": "AVLD", "x_coverage": "CONFIRMED_SCOPE"}))
        return OK, {"header": _hdr(now), "entity": ents}, None, 200
    return transport


def _board_payload(station: str, direction: str, gen: datetime, track, sched, with_row: bool):
    rows = []
    if with_row:
        rows.append({"train_number": C.TRAIN_NUMBER, "operator": "RENFE",
                     "product": C.TRAIN_TYPE, "origin": C.ORIGIN_NAME,
                     "destination": C.DEST_NAME, "scheduled_at": sched.isoformat(),
                     "estimated_at": None, "track": track, "status": None})
    return {"station_code": station, "direction": direction,
            "generated_at": gen.isoformat(), "rows": rows}


def _board(clock):
    def transport(scope: SourceScope):
        now = _now(clock)
        if C.local(9, 45) <= now < C.local(9, 50):
            return FetchStatus.ERROR, None, "ADIF_UNAVAILABLE", 503
        if scope.station_code == C.ORIGIN_ADIF_CODE:
            d, gen = Direction.DEPARTURE.value, now
            if now < C.local(9, 30):
                track = None
            elif now < C.local(9, 40):
                track = "4"
            elif now == C.local(9, 41):  # REPLAY del payload de las 09:39
                return OK, _board_payload(scope.station_code, d, C.local(9, 39), "4", DEP,
                                          True), None, 200
            elif now < C.local(9, 41) or now < C.local(9, 50) or now < C.local(10, 13):
                track = "6"
            return OK, _board_payload(scope.station_code, d, gen, track, DEP,
                                      now < C.local(10, 13)), None, 200
        if scope.station_code == C.DEST_ADIF_CODE:
            return OK, _board_payload(scope.station_code, Direction.ARRIVAL.value, now, None,
                                      ARR, True), None, 200
        d = scope.direction.value if scope.direction else Direction.DEPARTURE.value
        return OK, {"station_code": scope.station_code, "direction": d,
                    "generated_at": now.isoformat(), "rows": []}, None, 200
    return transport


def demo01_adapters(clock) -> list:
    return [
        RenfePositionsAdapter(_positions(clock), clock),
        RenfeTripUpdatesAdapter(_updates(clock), clock),
        RenfeAlertsAdapter(_alerts(clock), clock),
        AdifBoardAdapter(_board(clock), clock),
    ]


__all__ = ["demo01_adapters", "SourceId"]
