"""Adaptador del tablero Adif por estación y sentido (formato JSON sintético).

Formato (definido por la beta, no es el real de Adif):
{"station_code": "D0001", "direction": "DEPARTURE" | "ARRIVAL",
 "generated_at": "<ISO-8601 con zona>",
 "rows": [{"train_number": "00001", "operator": str|None, "product": str|None,
           "origin": str|None, "destination": str|None,
           "scheduled_at": ISO, "estimated_at": ISO|None,
           "track": str|None ("" / "-" / None = no publicada), "status": str|None}]}
Dos filas con el mismo tren y hora programada son ambiguas: ambas a `rejected`.
"""

from __future__ import annotations

from collections import Counter
from typing import Any

from app.connectors.base import BaseAdapter, as_list, iso, parse_ts, to_str
from app.domain.contracts import (
    NormalizedBatch, NormalizedObservation, RailRef, RejectedRecord,
)
from app.domain.enums import Completeness, Coverage, Direction, FactKind, ObsField, SourceId


class AdifBoardAdapter(BaseAdapter):
    source_id = SourceId.ADIF_STATION_BOARD
    schema_version = "adif-board-synth.v1"

    def is_empty(self, payload: Any) -> bool:
        return not as_list(payload.get("rows") if isinstance(payload, dict) else None)

    def source_timestamp(self, payload: Any):
        return parse_ts(payload.get("generated_at"))

    def normalize(self, result) -> NormalizedBatch:
        p = result.payload or {}
        batch = NormalizedBatch(self.source_id, result.scope, self.schema_version,
                                Completeness.FULL)
        station = to_str(p.get("station_code")) or result.scope.station_code
        try:
            direction = Direction(str(p.get("direction")))
        except ValueError:
            direction = result.scope.direction
        rows = [r for r in as_list(p.get("rows")) if isinstance(r, dict)]
        keys = [(to_str(r.get("train_number")), parse_ts(r.get("scheduled_at"))) for r in rows]
        counts = Counter(keys)
        for i, (r, (num, sched)) in enumerate(zip(rows, keys, strict=True)):
            sref = f"{self.ref_prefix}:adif-board:{station}:{num}:{i}"
            if num is None or sched is None:
                batch.rejected.append(RejectedRecord(sref, "MISSING_TRAIN_OR_TIME"))
            elif counts[(num, sched)] > 1:
                batch.rejected.append(RejectedRecord(sref, "AMBIGUOUS"))
            else:
                track = to_str(r.get("track"))
                track = None if track in (None, "-", "--", "—") else track
                batch.observations.append(NormalizedObservation(
                    source=self.source_id, field=ObsField.TRACK, kind=FactKind.OBSERVED,
                    value={"track": track,
                           "track_state": "PUBLISHED" if track else "NOT_PUBLISHED",
                           "board_status": to_str(r.get("status")),
                           "estimated_at": iso(parse_ts(r.get("estimated_at"))),
                           "origin_name": to_str(r.get("origin")),
                           "destination_name": to_str(r.get("destination")),
                           "operator": to_str(r.get("operator")),
                           "product": to_str(r.get("product"))},
                    ref=RailRef(station_code=station, direction=direction,
                                train_number=num, scheduled_at=sched),
                    source_ref=sref, source_timestamp=result.source_timestamp,
                    coverage=Coverage.CONFIRMED_SCOPE))
        return batch
