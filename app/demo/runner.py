"""Ejecutor del guion DEMO-01 sobre el reloj virtual (SDD §12)."""

from __future__ import annotations

import copy
import uuid
from datetime import timedelta
from typing import Any

from sqlalchemy import select, update

from app.clock import DemoClock
from app.db.models import AppState, Base, Communication, IntakeMessage, Journey
from app.demo import constants as C
from app.domain.enums import CommStatus

STATE_KEY = "demo_runner"
MINUTE = timedelta(minutes=1)

#: (hora, minuto, acción o None si es hito observable, título)
STEPS: list[tuple[int, int, str | None, str]] = [
    (8, 0, "ingest", "Alta del viaje desde booking.v1 (AVE 00001, coche 3, asiento 8A)"),
    (8, 1, "reingest", "Reimportación del mismo mensaje: sin duplicados"),
    (9, 0, "match", "Catálogo GTFS y emparejamiento: monitorización activa"),
    (9, 20, None, "Retraso de +12 min: DELAY_DETECTED"),
    (9, 30, None, "Tablero Adif: vía 4 (PLATFORM_ASSIGNED y aviso simulado)"),
    (9, 35, None, "Misma vía 4 con nuevo fetch: sin nueva comunicación"),
    (9, 40, None, "Tablero Adif: vía 6 (PLATFORM_CHANGED urgente)"),
    (9, 41, None, "Replay del tablero anterior: ignorado"),
    (9, 42, "result", "Resultado simulado: el viajero pide deletrear el asiento"),
    (9, 43, None, "Aviso de ascensor de ámbito incierto: ACCESSIBILITY_REVIEW"),
    (9, 44, None, "Aviso confirmado de acceso relevante: ACCESSIBILITY_INCIDENT"),
    (9, 45, None, "Tablero Adif no disponible: la vía caduca (STALE)"),
    (9, 50, None, "Recuperación del tablero (vía 6) sin repetir el cambio"),
    (10, 12, None, "Tren en circulación (TRAIN_EN_ROUTE)"),
    (11, 27, None, "Llegada próxima a destino (DESTINATION_APPROACHING)"),
    (11, 42, None, "Tren detenido en destino (TRAIN_ARRIVED)"),
    (11, 50, "complete", "Cierre del acompañamiento (COMPLETED)"),
]

DEMO_RESULT = {
    "schema_version": "communication-result.v1",
    "external_result_id": "demo-result-001",
    "mode": "DEMO",
    "status": "COMPLETED",
    "delivery_confirmation": "ACKNOWLEDGED",
    "summary": "El viajero de prueba prefiere que se deletree el asiento.",
    "proposed_updates": [
        {"field": "speech_preferences.spell_seat", "value": True,
         "evidence": "synthetic:demo-utterance-01", "kind": "TRAVELER_REPORTED"}
    ],
    "follow_up": None,
}


def _load(session) -> dict[str, Any] | None:
    row = session.get(AppState, STATE_KEY)
    return copy.deepcopy(row.value) if row else None


def _save(session, st: dict[str, Any]) -> None:
    row = session.get(AppState, STATE_KEY)
    if row is None:
        session.add(AppState(key=STATE_KEY, value=st))
    else:
        row.value = copy.deepcopy(st)
    session.flush()


def reset(session, settings) -> dict:
    from app.catalog.seed import seed_demo_stations

    session.flush()
    session.execute(update(Journey).values(current_snapshot_id=None))
    session.execute(update(IntakeMessage).values(journey_id=None))
    for table in reversed(Base.metadata.sorted_tables):
        if table.name != "users":
            session.execute(table.delete())
    session.flush()
    session.expunge_all()
    clk = DemoClock(session)
    clk.set(C.DEMO_START)
    seed_demo_stations(session, clock=clk)
    _save(session, {"scenario": settings.demo_scenario, "done": [], "journey_id": None,
                    "last_processed": None, "log": []})
    return state(session, settings)


def _do(session, action: str, st: dict, clk) -> None:
    if action in ("ingest", "reingest"):
        from app.ingestion.service import ingest_booking

        out = ingest_booking(session, copy.deepcopy(C.BOOKING_PAYLOAD), actor="demo", clock=clk)
        if out.journey_id and not st.get("journey_id"):
            st["journey_id"] = str(out.journey_id)
        st["log"].append({"action": action, "status": out.status})
    elif action == "match":
        from app.catalog.seed import seed_demo_catalog
        from app.matching.service import resolve_journey

        seed_demo_catalog(session, clock=clk)
        if st.get("journey_id"):
            out = resolve_journey(session, uuid.UUID(st["journey_id"]), clock=clk, actor="demo")
            st["log"].append({"action": action, "status": str(out.status)})
    elif action == "result":
        from app.engine import record_result

        comm = session.scalars(select(Communication).where(
            Communication.status == CommStatus.SUBMITTED)
            .order_by(Communication.occurred_at.desc())).first()
        if comm is not None:
            record_result(session, comm.id, copy.deepcopy(DEMO_RESULT), actor="demo", clock=clk)
        st["log"].append({"action": action, "status": "OK" if comm else "NO_COMMUNICATION"})
    elif action == "complete":
        from app.engine import complete_journey

        if st.get("journey_id"):
            complete_journey(session, uuid.UUID(st["journey_id"]), actor="demo", clock=clk)
        st["log"].append({"action": action, "status": "OK"})


def advance(session, settings, *, minutes: int | None = None, to_end: bool = False) -> dict:
    from app.demo.feeds import demo01_adapters
    from app.engine import dispatch_pending, run_cycle
    from app.integrations.voice import MockVoiceProvider

    st = _load(session)
    if st is None:
        raise RuntimeError("La demo no está inicializada: ejecuta el reset")
    clk = DemoClock(session)
    now = clk.now()
    end = C.DEMO_END.astimezone(now.tzinfo)
    target = end if to_end else min(now + timedelta(minutes=max(0, minutes or 0)), end)
    last = st.get("last_processed")
    t = now if last is None or last < now.isoformat() else now + MINUTE
    adapters = demo01_adapters(clk)
    provider = MockVoiceProvider()
    processed = 0
    totals: dict[str, int] = {}
    while t <= target:
        clk.set(t)
        for hh, mm, action, _ in STEPS:
            if action and action not in st["done"] and C.local(hh, mm) <= t:
                _do(session, action, st, clk)
                st["done"].append(action)
        counts = run_cycle(session, adapters, clock=clk, settings=settings)
        for k, v in counts.items():
            totals[k] = totals.get(k, 0) + v
        totals["communications"] = totals.get("communications", 0) + len(
            dispatch_pending(session, provider, clock=clk, settings=settings))
        st["last_processed"] = t.isoformat()
        processed += 1
        t += MINUTE
    _save(session, st)
    out = state(session, settings)
    out["advanced_minutes"] = processed
    out["totals"] = totals
    return out


def state(session, settings) -> dict:
    st = _load(session)
    try:
        now = DemoClock(session).now()
    except RuntimeError:
        now = None
    done = set(st["done"]) if st else set()
    steps = []
    for hh, mm, action, title in STEPS:
        at = C.local(hh, mm)
        ok = (action in done) if action else (now is not None and st is not None and now >= at)
        steps.append({"at_local": f"{hh:02d}:{mm:02d}", "title_es": title, "done": ok,
                      "kind": "action" if action else "milestone"})
    return {
        "now": now.isoformat() if now else None,
        "now_local": now.astimezone(C.TZ).strftime("%H:%M") if now else None,
        "started": bool(st and st.get("last_processed")),
        "finished": bool(now and now >= C.DEMO_END and "complete" in done),
        "scenario": (st or {}).get("scenario", settings.demo_scenario),
        "journey_id": (st or {}).get("journey_id"),
        "log": (st or {}).get("log", []),
        "steps": steps,
    }
