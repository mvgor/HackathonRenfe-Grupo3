"""Base común de adaptadores: transporte separado de parseo (SDD §4.6)."""

from __future__ import annotations

import hashlib
import json
import re
import time
import uuid
from collections.abc import Callable
from datetime import UTC, date, datetime
from typing import Any

from app.clock import Clock
from app.domain.contracts import FetchResult, SourceScope
from app.domain.enums import FetchStatus, SourceId

# scope -> (status, payload | None, error_code | None, http_status | None)
Transport = Callable[[SourceScope], tuple[FetchStatus, Any, str | None, int | None]]

_SNAKE = re.compile(r"(?<!^)(?=[A-Z])")


def g(d: Any, name: str) -> Any:
    """Lee `name` (camelCase) o su equivalente snake_case; None si falta o es nulo."""
    if not isinstance(d, dict):
        return None
    if d.get(name) is not None:
        return d[name]
    return d.get(_SNAKE.sub("_", name).lower())


def as_list(v: Any) -> list:
    return v if isinstance(v, list) else []


def parse_ts(v: Any) -> datetime | None:
    """Epoch (int/str) o ISO-8601 con zona -> UTC. Desconocido/0/naive -> None."""
    if v is None or v == "" or isinstance(v, bool):
        return None
    try:
        if isinstance(v, (int, float)) or (isinstance(v, str) and v.strip().isdigit()):
            n = float(v)
            return datetime.fromtimestamp(n, UTC) if n > 0 else None
        dt = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except (ValueError, OverflowError, OSError):
        return None
    return dt.astimezone(UTC) if dt.tzinfo else None


def iso(dt: datetime | None) -> str | None:
    return dt.astimezone(UTC).isoformat() if dt else None


def to_int(v: Any) -> int | None:
    try:
        return None if v is None or v == "" or isinstance(v, bool) else int(float(v))
    except (ValueError, TypeError):
        return None


def to_float(v: Any) -> float | None:
    try:
        return None if v is None or v == "" or isinstance(v, bool) else float(v)
    except (ValueError, TypeError):
        return None


def to_str(v: Any) -> str | None:
    s = None if v is None else str(v).strip()
    return s or None


def parse_start_date(v: Any) -> date | None:
    s = to_str(v)
    if not s:
        return None
    try:
        return datetime.strptime(s, "%Y%m%d").date() if len(s) == 8 and s.isdigit() \
            else date.fromisoformat(s)
    except ValueError:
        return None


class BaseAdapter:
    source_id: SourceId
    schema_version = "v1"

    def __init__(self, transport: Transport, clock: Clock, ref_prefix: str = "fixture") -> None:
        self.transport = transport
        self.clock = clock
        self.ref_prefix = ref_prefix

    def is_empty(self, payload: Any) -> bool:
        return not payload

    def source_timestamp(self, payload: Any) -> datetime | None:
        return None

    def fetch(self, scope: SourceScope) -> FetchResult:
        t0 = time.perf_counter()
        try:
            status, payload, err, http = self.transport(scope)
        except Exception:  # el transporte nunca debe tumbar el ciclo
            status, payload, err, http = FetchStatus.ERROR, None, "TRANSPORT_EXCEPTION", None
        res = FetchResult(
            source_id=self.source_id, scope=scope, request_id=str(uuid.uuid4()), status=status,
            fetched_at=self.clock.now(), http_status=http, error_code=err,
            latency_ms=int((time.perf_counter() - t0) * 1000),
        )
        if status in (FetchStatus.OK, FetchStatus.EMPTY_VALID) and payload is not None:
            try:
                res.status = FetchStatus.EMPTY_VALID if self.is_empty(payload) else FetchStatus.OK
                raw = json.dumps(payload, sort_keys=True, default=str).encode()
                res.payload_sha256 = hashlib.sha256(raw).hexdigest()
                res.source_timestamp = self.source_timestamp(payload)
                res.payload = payload
            except Exception:
                res.status, res.error_code = FetchStatus.ERROR, "INVALID_PAYLOAD"
        elif status in (FetchStatus.OK, FetchStatus.EMPTY_VALID):
            res.status, res.error_code = FetchStatus.ERROR, "EMPTY_BODY"
        return res
