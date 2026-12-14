"""Aplicación ASGI: `uvicorn app.main:app`."""

from __future__ import annotations

import logging
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.auth import ApiError, LoginRequired, ensure_users
from app.clock import DEMO_CLOCK_KEY, DemoClock
from app.config import get_settings
from app.db.models import AppState
from app.db.session import get_engine, init_db, session_factory
from app.demo.constants import DEMO_START
from app.domain.enums import Mode

log = logging.getLogger("crm")
WEB = Path(__file__).parent / "web"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings = get_settings()
    init_db(get_engine())
    with session_factory()() as session:
        ensure_users(session)
        session.commit()
        if settings.mode is Mode.DEMO and session.get(AppState, DEMO_CLOCK_KEY) is None:
            try:
                from app.demo import runner

                runner.reset(session, settings)
                session.commit()
            except Exception as exc:  # noqa: BLE001 - módulo C puede no estar listo
                session.rollback()
                log.warning("No se pudo inicializar la demo con el runner: %s", exc)
            if session.get(AppState, DEMO_CLOCK_KEY) is None:
                DemoClock(session).set(DEMO_START)
                session.commit()
    poller = None
    if settings.mode is Mode.LIVE and settings.renfe_live_enabled:
        import anyio

        from app.live import start_live

        # Catálogo real + seed + primer ciclo, fuera del bucle de eventos; luego el hilo.
        poller = await anyio.to_thread.run_sync(start_live, session_factory(), settings)
    try:
        yield
    finally:
        if poller is not None:
            poller.stop()


app = FastAPI(title="Renfe Contigo · CRM beta", version="0.1.0", lifespan=lifespan)


@app.middleware("http")
async def request_context(request: Request, call_next):
    request.state.request_id = uuid.uuid4().hex[:12]
    response = await call_next(request)
    response.headers["X-Request-ID"] = request.state.request_id
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    if not request.url.path.startswith(("/docs", "/redoc", "/openapi")):
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'self'"
        )
    if request.url.path.startswith(("/api", "/login", "/viaj", "/comunic", "/fuentes", "/importar")) or request.url.path == "/":
        response.headers.setdefault("Cache-Control", "no-store")
    return response


# --- Errores -----------------------------------------------------------------
def _is_api(request: Request) -> bool:
    return request.url.path.startswith("/api/")


def _fail(request: Request, status: int, code: str, message: str):
    if _is_api(request):
        rid = getattr(request.state, "request_id", "")
        return JSONResponse(
            {"error": {"code": code, "message": message, "request_id": rid}}, status_code=status
        )
    from app.web.routes import render

    return render(request, "err.html", None, status=status, message=message, code=status)


@app.exception_handler(ApiError)
async def _api_error(request: Request, exc: ApiError):
    return _fail(request, exc.status, exc.code, exc.message)


@app.exception_handler(LoginRequired)
async def _login_required(request: Request, _exc: LoginRequired):
    return RedirectResponse("/login", status_code=303)


@app.exception_handler(StarletteHTTPException)
async def _http_error(request: Request, exc: StarletteHTTPException):
    msg = {404: "Recurso no encontrado", 405: "Método no permitido"}.get(exc.status_code, str(exc.detail))
    return _fail(request, exc.status_code, f"http_{exc.status_code}", msg)


@app.exception_handler(RequestValidationError)
async def _validation_error(request: Request, exc: RequestValidationError):
    parts = [f"{'.'.join(str(x) for x in e['loc'][1:])}: {e['msg']}" for e in exc.errors()[:5]]
    return _fail(request, 422, "validation_error", "; ".join(parts) or "Solicitud no válida")


@app.exception_handler(Exception)
async def _unexpected(request: Request, exc: Exception):
    log.exception("Error no controlado en %s", request.url.path)
    return _fail(request, 500, "internal_error", "Error interno. Inténtalo de nuevo.")


# --- Salud -------------------------------------------------------------------
@app.get("/healthz", include_in_schema=False)
def healthz():
    return {"status": "ok"}


@app.get("/readyz", include_in_schema=False)
def readyz():
    try:
        with get_engine().connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception:  # noqa: BLE001
        return JSONResponse({"status": "unavailable"}, status_code=503)
    return {"status": "ready"}


from app.api.v1 import router as api_router  # noqa: E402
from app.web.routes import router as web_router  # noqa: E402

app.mount("/static", StaticFiles(directory=str(WEB / "static")), name="static")
app.include_router(api_router)
app.include_router(web_router)
