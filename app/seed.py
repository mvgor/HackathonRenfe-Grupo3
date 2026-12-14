"""Carga de reservas semilla por el mismo camino que los correos: `ingest_booking`.

Uso: python -m app.seed [ruta.json]   (por defecto data/seed/ave_2026-12-14.json)
Idempotente: una segunda ejecución devuelve DUPLICATE en todos los registros.
En LIVE prepara antes el catálogo real (GTFS de Renfe) para que existan las estaciones.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from sqlalchemy import select

from app.db.models import Journey
from app.domain.enums import MatchStatus
from app.ingestion.service import ingest_booking
from app.matching.service import resolve_journey

DEFAULT_SEED = Path(__file__).resolve().parent.parent / "data" / "seed" / "ave_2026-12-14.json"
ACTOR = "seed"


def load_seed(session, path: Path | str = DEFAULT_SEED, *, clock) -> list[dict]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    out = []
    for payload in data.get("bookings", []):
        res = ingest_booking(session, payload, actor=ACTOR, clock=clock)
        out.append({"ref": payload.get("external_message_id"), "status": res.status,
                     "journey_id": res.journey_id, "errors": res.errors})
    return out


def retry_unresolved(session, *, clock) -> int:
    """Reintenta el matching de viajes sin servicio (p. ej. si el GTFS llegó después)."""
    n = 0
    for j in session.scalars(select(Journey).where(
            Journey.service_instance_id.is_(None),
            Journey.match_status == MatchStatus.UNRESOLVED)).all():
        resolve_journey(session, j.id, clock=clock, actor=ACTOR)
        n += 1
    return n


def main(argv: list[str]) -> int:
    from app.clock import SystemClock
    from app.config import get_settings
    from app.db.session import get_engine, init_db, session_factory
    from app.domain.enums import Mode

    settings = get_settings()
    path = Path(argv[0]) if argv else DEFAULT_SEED
    init_db(get_engine())
    clock = SystemClock()
    with session_factory()() as session:
        if settings.mode is Mode.LIVE:
            from app.catalog.live import ensure_live_catalog

            ensure_live_catalog(session, settings, clock=clock)
        rows = load_seed(session, path, clock=clock)
        session.commit()
    counts: dict[str, int] = {}
    for r in rows:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
        err = f"  {'; '.join(r['errors'])}" if r["errors"] else ""
        print(f"{r['ref']}: {r['status']}{err}")
    print("Resumen: " + ", ".join(f"{k}={v}" for k, v in sorted(counts.items())))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
