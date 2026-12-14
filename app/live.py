"""Sondeo en vivo (modo LIVE): arranque y bucle en segundo plano.

Arranque: catálogo real (GTFS Renfe) -> seed -> primer ciclo. Después, un hilo daemon
ejecuta `run_cycle` + `dispatch_pending(MockVoiceProvider)` cada
`trip_update_poll_seconds` (mín. 30 s) con su propia sesión. Un solo sondeo por feed y
ciclo, nunca por viajero; si no hay viajes en su ventana no se consulta nada. Las
comunicaciones son siempre simuladas (VOICE_MOCK).
"""

from __future__ import annotations

import logging
import threading

from app.clock import SystemClock

log = logging.getLogger("crm.live")
MIN_POLL_SECONDS = 30


def run_once(session_factory, settings, clock=None) -> dict:
    from app.connectors import build_adapters
    from app.engine import dispatch_pending, run_cycle
    from app.integrations.voice import MockVoiceProvider

    clock = clock or SystemClock()
    with session_factory() as session:
        try:
            counts = run_cycle(session, build_adapters(settings, clock), clock=clock,
                               settings=settings)
            comms = dispatch_pending(session, MockVoiceProvider(), clock=clock,
                                     settings=settings)
            counts["communications_simulated"] = len(comms)
            session.commit()
            return counts
        except Exception:
            session.rollback()
            raise


def bootstrap(session_factory, settings, clock=None) -> None:
    from app.catalog.live import ensure_live_catalog
    from app.seed import load_seed, retry_unresolved

    clock = clock or SystemClock()
    with session_factory() as session:
        imp = ensure_live_catalog(session, settings, clock=clock)
        session.commit()
        rows = load_seed(session, clock=clock)
        retry_unresolved(session, clock=clock)
        session.commit()
    summary: dict[str, int] = {}
    for r in rows:
        summary[r["status"]] = summary.get(r["status"], 0) + 1
    log.info("Catálogo live %s; seed %s", imp.sha256[:12], summary)


class LivePoller:
    def __init__(self, session_factory, settings) -> None:
        self.session_factory = session_factory
        self.settings = settings
        self.interval = max(int(settings.trip_update_poll_seconds), MIN_POLL_SECONDS)
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def _loop(self) -> None:
        while not self._stop.wait(self.interval):
            try:
                counts = run_once(self.session_factory, self.settings)
                log.info("Ciclo live: %s", counts)
            except Exception:  # noqa: BLE001 - el hilo no debe morir
                log.exception("Fallo en el ciclo live")

    def start(self) -> None:
        self._thread = threading.Thread(target=self._loop, name="live-poller", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 20.0) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout)


def start_live(session_factory, settings) -> LivePoller:
    """Arranque completo; los fallos del arranque se registran y el sondeo sigue."""
    try:
        bootstrap(session_factory, settings)
        log.info("Primer ciclo live: %s", run_once(session_factory, settings))
    except Exception:  # noqa: BLE001
        log.exception("Fallo en el arranque live")
    poller = LivePoller(session_factory, settings)
    poller.start()
    return poller
