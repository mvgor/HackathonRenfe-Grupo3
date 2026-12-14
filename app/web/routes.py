"""UI del CRM beta (SDD §11): páginas Jinja2 renderizadas en servidor."""

from __future__ import annotations

import json
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.api.common import (
    ACTIVE_LIFECYCLES,
    comm_stmt,
    journey_stmt,
    mod,
    parse_day,
    traveler_stmt,
)
from app.api.v1 import _journey
from app.auth import (
    ADMIN,
    READ,
    WRITE,
    ApiError,
    Principal,
    authenticate,
    csrf_protect,
    get_clock,
    make_flash,
    make_session_cookie,
    principal_from_request,
    read_flash,
    settings_dep,
    web_roles,
    SESSION_COOKIE,
    SESSION_MAX_AGE,
)
from app.config import Settings
from app.db.models import Communication, Event, Journey, Station, Traveler
from app.db.session import get_session
from app.demo.constants import BOOKING_PAYLOAD, TZ
from app.domain.enums import (
    CommChannel,
    CommStatus,
    ContactPermission,
    EventStatus,
    Lifecycle,
    MatchStatus,
    Mode,
    Priority,
    ServiceStatus,
)
from app.domain.facts import ALERTS_KEY, seat_spoken_es
from app.web import i18n

BASE = Path(__file__).parent
templates = Jinja2Templates(directory=str(BASE / "templates"))
templates.env.filters.update(
    es=i18n.es, tone=i18n.tone, local=i18n.local, hm=i18n.hm, hms=i18n.hms, ago=i18n.ago
)
templates.env.globals.update(alert_text=i18n.alert_text, seat_spoken=seat_spoken_es)

router = APIRouter()
PAGE = 25
SCENARIOS = {
    "answered": "Contestada",
    "not_answered": "Sin respuesta",
    "failed": "Fallida",
    "timeout_unknown": "Tiempo agotado (entrega desconocida)",
}
LANGS = list(i18n.ES["lang"].items())


# --- Utilidades --------------------------------------------------------------
def safe_now(clock) -> datetime | None:
    try:
        return clock.now()
    except Exception:  # reloj demo sin inicializar
        return None


def render(request: Request, name: str, p: Principal | None, clock=None, status: int = 200, **ctx):
    settings = ctx.pop("settings", None) or settings_dep()
    flash = read_flash(request.cookies.get("crm_flash"))
    ctx.update(
        request=request, p=p, mode=settings.mode.value, is_demo=settings.mode is Mode.DEMO,
        now=safe_now(clock) if clock is not None else None, flash=flash,
        csrf=p.csrf if p else "", can_write=bool(p and p.role in WRITE),
        is_admin=bool(p and p.role in ADMIN),
    )
    ctx.setdefault("active", "")
    resp = templates.TemplateResponse(request, name, ctx, status_code=status)
    if flash:
        resp.delete_cookie("crm_flash")
    return resp


def back(url: str, text: str, level: str = "ok") -> RedirectResponse:
    resp = RedirectResponse(url, status_code=303)
    resp.set_cookie("crm_flash", make_flash(text, level), max_age=300, httponly=True, samesite="lax")
    return resp


def err_text(exc: Exception) -> str:
    if isinstance(exc, ApiError):
        return exc.message
    errs = getattr(exc, "errors", None)
    if errs and isinstance(errs, list):
        return "; ".join(str(e) for e in errs)
    return f"{type(exc).__name__}: {exc}"[:300]


def attempt(session: Session, fn, errors: list[str] | None = None, default: Any = None):
    """Ejecuta una llamada a un módulo ajeno; un fallo se convierte en un aviso legible."""
    try:
        return fn()
    except Exception as exc:  # noqa: BLE001
        session.rollback()
        if errors is not None:
            errors.append(err_text(exc))
        return default


def mask_email(email: str | None) -> str | None:
    if not email or "@" not in email:
        return email
    user, dom = email.split("@", 1)
    return user[:1] + "•••@" + dom


def mask_phone_ui(phone: str | None) -> str | None:
    return None if not phone else "•" * (len(phone) - 2) + phone[-2:]


def contact_masked(t: Traveler) -> str:
    return mask_phone_ui(t.phone_e164) or mask_email(t.email) or "Sin contacto"


NEED_LABELS_ES = {
    "technical_aid": "Ayuda técnica", "guide_dog": "Perro guía",
    "reduced_mobility": "Movilidad reducida", "hearing_difficulty": "Dificultad auditiva",
    "travels_alone": "Viaja solo/a", "luggage": "Equipaje",
    "visual_assistance_requested": "Asistencia visual solicitada",
    "needs_station_guidance": "Guiado en estación", "repeat_critical_details":
    "Repetir datos críticos", "declared_condition": "Condición declarada", "age": "Edad",
}


def needs_items(t: Traveler, j: Journey | None = None) -> list[tuple[str, str]]:
    """Necesidades de accesibilidad legibles: (etiqueta, valor). Ausente = no indicado."""
    prefs = t.accessibility_preferences or {}
    out = []
    for k in ("technical_aid", "guide_dog", "reduced_mobility", "hearing_difficulty",
              "travels_alone", "luggage"):
        v = prefs.get(k)
        out.append((NEED_LABELS_ES[k], "Sí" if v is True else "No" if v is False
                    else "No indicado" if v in (None, "") else str(v)))
    if j is not None:
        out.append(("Asistencia en origen", i18n.es(j.assistance_origin, "assist")))
        out.append(("Asistencia en destino", i18n.es(j.assistance_destination, "assist")))
    return out


def needs_summary(t: Traveler) -> str:
    items = []
    for k, v in {**(t.accessibility_preferences or {}), **(t.speech_preferences or {})}.items():
        label = NEED_LABELS_ES.get(k, k.replace("_", " "))
        if v is True:
            items.append(label)
        elif v not in (False, None, ""):
            items.append(f"{label}: {v}")
    return ", ".join(items) or "Sin necesidades registradas"


def track_blocked(settings: Settings | None = None) -> bool:
    s = settings or settings_dep()
    return s.mode is Mode.LIVE and not s.adif_live_enabled


TRACK_BLOCKED_TEXT = "Pendiente de integración con Adif"


def temporal_of(session: Session | None, j: Journey, now, settings: Settings | None = None):
    if session is None or now is None:
        return None
    from app.engine.project import current_temporal_state

    try:
        return current_temporal_state(session, j, now, settings or settings_dep())
    except Exception:  # noqa: BLE001 - nunca rompe la vista
        return None


def snap_summary(j: Journey, session: Session | None = None, now=None,
                 settings: Settings | None = None) -> dict[str, Any]:
    facts = j.current_snapshot.facts if j.current_snapshot else {}

    def val(key):
        f = facts.get(key) or {}
        return None if f.get("quality") == "STALE" else f.get("value"), f.get("quality")

    out = {"has_snapshot": bool(facts)}
    for key in ("estimated_departure_at", "departure_delay_s", "departure_track", "arrival_track"):
        v, q = val(key)
        out[key], out[key + "_q"] = v, q
    out["delay_text"] = (
        "Caducado" if out["departure_delay_s_q"] == "STALE"
        else i18n.delay_text(out["departure_delay_s"]) if facts else "—"
    )
    for key in ("departure_track", "arrival_track"):
        q = out[key + "_q"]
        out[key + "_text"] = (
            "Caducada" if q == "STALE" else out[key] if out[key] is not None else "No publicada"
        ) if facts else "—"
        if out[key] is None and track_blocked(settings):
            out[key + "_text"] = TRACK_BLOCKED_TEXT  # sin canal con Adif: nunca una vía inventada
    out["temporal"] = temporal_of(session, j, now, settings)
    return out


def local_to_iso(value: str) -> str:
    return datetime.fromisoformat(value).replace(tzinfo=TZ).isoformat()


def page_of(request: Request) -> int:
    try:
        return max(int(request.query_params.get("pagina", "1")), 1)
    except ValueError:
        return 1


def paged(session: Session, stmt, page: int):
    rows = list(session.scalars(stmt.offset((page - 1) * PAGE).limit(PAGE + 1)).unique())
    return rows[:PAGE], len(rows) > PAGE


def qs(request: Request, **over) -> str:
    from urllib.parse import urlencode

    params = {k: v for k, v in request.query_params.items() if k != "pagina"}
    params.update({k: v for k, v in over.items() if v})
    return urlencode(params)


# --- Acceso ------------------------------------------------------------------
@router.get("/login", response_class=HTMLResponse)
def login_form(request: Request, session: Session = Depends(get_session)):
    if principal_from_request(request, session, allow_token=False):
        return RedirectResponse("/", status_code=303)
    return render(request, "login.html", None)


@router.post("/login")
def login(
    request: Request,
    username: str = Form(""),
    password: str = Form(""),
    session: Session = Depends(get_session),
):
    user = authenticate(session, username.strip(), password)
    if user is None:
        return render(request, "login.html", None, status=401, error="Usuario o contraseña incorrectos.")
    value, _ = make_session_cookie(user.username)
    resp = RedirectResponse("/", status_code=303)
    resp.set_cookie(
        SESSION_COOKIE, value, max_age=SESSION_MAX_AGE, httponly=True, samesite="lax",
        secure=request.url.scheme == "https",
    )
    return resp


@router.post("/logout")
def logout(p: Principal = Depends(web_roles(*READ)), _c: None = Depends(csrf_protect)):
    resp = RedirectResponse("/login", status_code=303)
    resp.delete_cookie(SESSION_COOKIE)
    return resp


# --- Inicio ------------------------------------------------------------------
@router.get("/", response_class=HTMLResponse)
def home(
    request: Request,
    p: Principal = Depends(web_roles(*READ)),
    session: Session = Depends(get_session),
    clock=Depends(get_clock),
    settings: Settings = Depends(settings_dep),
):
    errors: list[str] = []
    now = safe_now(clock)
    eng = attempt(session, lambda: mod("app.engine"), errors)
    sources = attempt(session, lambda: eng.sources_status(session, clock=clock, settings=settings), errors, []) if eng else []
    ok_status = {"OK", "FRESH", "HEALTHY", "NEVER"}  # NEVER = aún sin consultar
    degraded = sum(1 for s in sources if str(getattr(s.get("status"), "value", s.get("status"))).upper() not in ok_status)

    def count(model, *where):
        return session.scalar(select(func.count()).select_from(model).where(*where)) or 0

    monitored = (Lifecycle.MONITORING, Lifecycle.TRAIN_EN_ROUTE, Lifecycle.TRAIN_ARRIVED)
    metrics = [
        ("Viajeros activos", count(Traveler, Traveler.service_status == ServiceStatus.ACTIVE)),
        ("Viajes monitorizados", count(Journey, Journey.lifecycle.in_(monitored))),
        ("Próximos viajes", count(Journey, Journey.lifecycle.in_((Lifecycle.PLANNED, Lifecycle.MONITORING)),
                                  *([Journey.booked_departure_at > now] if now else []))),
        ("Eventos pendientes", count(Event, Event.status == EventStatus.PENDING)),
        ("Comunicaciones simuladas", count(Communication, Communication.mode == Mode.DEMO)),
        ("Fuentes degradadas", degraded),
    ]
    active = list(session.scalars(
        journey_stmt().where(Journey.lifecycle.in_(ACTIVE_LIFECYCLES)).limit(10)
    ).unique())
    demo_state = None
    if settings.mode is Mode.DEMO:
        runner = attempt(session, lambda: mod("app.demo.runner"), errors)
        demo_state = attempt(session, lambda: runner.state(session, settings), errors) if runner else None
    return render(
        request, "home.html", p, clock, settings=settings, active="inicio", errors=errors,
        metrics=metrics, journeys=[(j, snap_summary(j, session, now, settings)) for j in active],
        sources=sources,
        demo=demo_state,
    )


@router.post("/demo/advance")
def demo_advance(
    minutes: str = Form(""),
    to_end: str = Form(""),
    p: Principal = Depends(web_roles(*ADMIN)),
    _c: None = Depends(csrf_protect),
    session: Session = Depends(get_session),
    settings: Settings = Depends(settings_dep),
):
    if settings.mode is not Mode.DEMO:
        raise ApiError(404, "not_found", "No encontrado")
    try:
        runner = mod("app.demo.runner")
        if to_end:
            runner.advance(session, settings, to_end=True)
            return back("/", "Demo avanzada hasta el final.")
        runner.advance(session, settings, minutes=int(minutes))
        return back("/", f"Reloj avanzado {int(minutes)} min.")
    except Exception as exc:  # noqa: BLE001
        session.rollback()
        return back("/", f"No se pudo avanzar la demo: {err_text(exc)}", "error")


@router.post("/demo/reset")
def demo_reset(
    confirm: str = Form(""),
    p: Principal = Depends(web_roles(*ADMIN)),
    _c: None = Depends(csrf_protect),
    session: Session = Depends(get_session),
    settings: Settings = Depends(settings_dep),
):
    if settings.mode is not Mode.DEMO:
        raise ApiError(404, "not_found", "No encontrado")
    if confirm != "yes":
        return back("/", "Reinicio no confirmado.", "error")
    try:
        mod("app.demo.runner").reset(session, settings)
        return back("/", "Demo reiniciada a las 08:00.")
    except Exception as exc:  # noqa: BLE001
        session.rollback()
        return back("/", f"No se pudo reiniciar la demo: {err_text(exc)}", "error")


# --- Viajeros ----------------------------------------------------------------
def traveler_form_data(f: dict[str, Any], existing: Traveler | None = None) -> dict[str, Any]:
    speech = dict(existing.speech_preferences or {}) if existing else {}
    access = dict(existing.accessibility_preferences or {}) if existing else {}
    speech["spell_seat"] = f.get("spell_seat") == "on"
    speech["pace"] = f.get("pace") or "normal"
    access["repeat_critical_details"] = f.get("repeat_critical_details") == "on"
    data = {
        "first_name": f.get("first_name", "").strip(),
        "last_name": f.get("last_name", "").strip(),
        "preferred_language": f.get("preferred_language") or "es-ES",
        "contact_permission": f.get("contact_permission") or "UNKNOWN",
        "speech_preferences": speech,
        "accessibility_preferences": access,
    }
    for key in ("phone_e164", "email", "external_ref"):
        if key in f:
            data[key] = f[key].strip() or None
    return data


@router.get("/viajeros", response_class=HTMLResponse)
def travelers(
    request: Request, q: str = "", estado: str = "",
    p: Principal = Depends(web_roles(*READ)),
    session: Session = Depends(get_session), clock=Depends(get_clock),
):
    pg = page_of(request)
    rows, more = paged(session, traveler_stmt(q or None, estado or None), pg)
    counts = dict(session.execute(
        select(Journey.traveler_id, func.count()).where(
            Journey.traveler_id.in_([t.id for t in rows] or [None])
        ).group_by(Journey.traveler_id)
    ).all())
    items = [(t, counts.get(t.id, 0), contact_masked(t), needs_summary(t)) for t in rows]
    return render(
        request, "trav_list.html", p, clock, active="viajeros", items=items, q=q, estado=estado,
        states=ServiceStatus, pg=pg, more=more, prev_qs=qs(request, pagina=str(pg - 1)),
        next_qs=qs(request, pagina=str(pg + 1)),
    )


@router.get("/viajeros/nuevo", response_class=HTMLResponse)
def traveler_new(
    request: Request, p: Principal = Depends(web_roles(*WRITE)), clock=Depends(get_clock),
):
    return render(request, "trav_form.html", p, clock, active="viajeros", langs=LANGS,
                  perms=ContactPermission, form={}, errors=[])


@router.post("/viajeros/nuevo", response_class=HTMLResponse)
async def traveler_create(
    request: Request,
    p: Principal = Depends(web_roles(*WRITE)), _c: None = Depends(csrf_protect),
    session: Session = Depends(get_session), clock=Depends(get_clock),
):
    form = {k: str(v) for k, v in (await request.form()).items()}
    data = traveler_form_data(form)
    errors: list[str] = []
    if not data["first_name"]:
        errors.append("El nombre es obligatorio.")
    t = None
    if not errors:
        t = attempt(session, lambda: mod("app.ingestion.service").create_traveler(
            session, data, actor=p.actor, clock=clock), errors)
    if t is None:
        return render(request, "trav_form.html", p, clock, status=422, active="viajeros",
                      langs=LANGS, perms=ContactPermission, form=form, errors=errors)
    return back(f"/viajeros/{t.id}", "Viajero creado.")


def _traveler(session: Session, tid: uuid.UUID) -> Traveler:
    t = session.get(Traveler, tid)
    if t is None:
        raise ApiError(404, "not_found", "Viajero no encontrado")
    return t


@router.get("/viajeros/{tid}", response_class=HTMLResponse)
def traveler_detail(
    request: Request, tid: uuid.UUID,
    p: Principal = Depends(web_roles(*READ)),
    session: Session = Depends(get_session), clock=Depends(get_clock),
):
    t = _traveler(session, tid)
    journeys = list(session.scalars(journey_stmt(traveler_id=tid)).unique())
    comms = list(session.scalars(comm_stmt(traveler_id=tid).limit(15)).unique())
    phone = t.phone_e164 if p.sees_phone else mask_phone_ui(t.phone_e164)
    return render(
        request, "trav.html", p, clock, active="viajeros", t=t, phone=phone,
        email=t.email if p.sees_phone else mask_email(t.email), journeys=journeys, comms=comms,
        langs=LANGS, perms=ContactPermission, errors=[],
        speech=t.speech_preferences or {}, access=t.accessibility_preferences or {},
        needs=needs_items(t),
    )


@router.post("/viajeros/{tid}/editar")
async def traveler_edit(
    request: Request, tid: uuid.UUID,
    p: Principal = Depends(web_roles(*WRITE)), _c: None = Depends(csrf_protect),
    session: Session = Depends(get_session), clock=Depends(get_clock),
):
    form = {k: str(v) for k, v in (await request.form()).items()}
    t = _traveler(session, tid)
    data = traveler_form_data(form, t)
    if not data["first_name"]:
        return back(f"/viajeros/{tid}", "El nombre es obligatorio.", "error")
    ing = mod("app.ingestion.service")
    try:
        ing.update_traveler(session, tid, data, expected_version=int(form.get("version", "0")),
                            actor=p.actor, clock=clock)
    except ing.VersionConflict:
        session.rollback()
        return back(f"/viajeros/{tid}", "Conflicto de versión: otra persona modificó este viajero. Revisa los datos y repite el cambio.", "error")
    except Exception as exc:  # noqa: BLE001
        session.rollback()
        return back(f"/viajeros/{tid}", f"No se pudo guardar: {err_text(exc)}", "error")
    return back(f"/viajeros/{tid}", "Cambios guardados.")


@router.post("/viajeros/{tid}/archivar")
def traveler_archive(
    tid: uuid.UUID, version: int = Form(0),
    p: Principal = Depends(web_roles(*WRITE)), _c: None = Depends(csrf_protect),
    session: Session = Depends(get_session), clock=Depends(get_clock),
):
    ing = mod("app.ingestion.service")
    try:
        ing.update_traveler(session, tid, {"service_status": "ARCHIVED"}, expected_version=version,
                            actor=p.actor, clock=clock)
    except Exception as exc:  # noqa: BLE001
        session.rollback()
        return back(f"/viajeros/{tid}", f"No se pudo archivar: {err_text(exc)}", "error")
    return back("/viajeros", "Viajero archivado.")


# --- Viajes ------------------------------------------------------------------
@router.get("/viajes", response_class=HTMLResponse)
def journeys(
    request: Request, fecha: str = "", estacion: str = "", tren: str = "", estado: str = "",
    p: Principal = Depends(web_roles(*READ)),
    session: Session = Depends(get_session), clock=Depends(get_clock),
):
    pg = page_of(request)
    stmt = journey_stmt(parse_day(fecha), estacion or None, tren or None, estado or None)
    rows, more = paged(session, stmt, pg)
    now = safe_now(clock)
    return render(
        request, "jrn_list.html", p, clock, active="viajes",
        items=[(j, snap_summary(j, session, now)) for j in rows], f=dict(fecha=fecha, estacion=estacion, tren=tren, estado=estado),
        states=Lifecycle, pg=pg, more=more, prev_qs=qs(request, pagina=str(pg - 1)),
        next_qs=qs(request, pagina=str(pg + 1)),
    )


def _journey_form_ctx(session: Session) -> dict[str, Any]:
    return dict(
        stations=list(session.scalars(select(Station).order_by(Station.name))),
        travelers=list(session.scalars(select(Traveler).where(
            Traveler.service_status != ServiceStatus.ARCHIVED).order_by(Traveler.first_name))),
        assists=[(k, i18n.ES["assist"][k]) for k in ("UNKNOWN", "NOT_REQUESTED", "REQUESTED")],
    )


@router.get("/viajes/nuevo", response_class=HTMLResponse)
def journey_new(
    request: Request, viajero: str = "", p: Principal = Depends(web_roles(*WRITE)),
    session: Session = Depends(get_session), clock=Depends(get_clock),
):
    return render(request, "jrn_form.html", p, clock, active="viajes", form={"traveler_id": viajero},
                  errors=[], **_journey_form_ctx(session))


@router.post("/viajes/nuevo", response_class=HTMLResponse)
async def journey_create(
    request: Request,
    p: Principal = Depends(web_roles(*WRITE)), _c: None = Depends(csrf_protect),
    session: Session = Depends(get_session), clock=Depends(get_clock),
):
    f = {k: str(v) for k, v in (await request.form()).items()}
    errors: list[str] = []
    j = None
    try:
        origin = session.get(Station, uuid.UUID(f.get("origin", "")))
        dest = session.get(Station, uuid.UUID(f.get("destination", "")))
        data = {
            "traveler_id": f.get("traveler_id", ""),
            "train_number": f.get("train_number", "").strip(),
            "train_type": f.get("train_type", "").strip() or "AVE",
            "operator": "RENFE",
            "origin_station_code": origin.code if origin else "",
            "destination_station_code": dest.code if dest else "",
            "booked_departure_at": local_to_iso(f.get("departure", "")),
            "booked_arrival_at": local_to_iso(f.get("arrival", "")),
            "booking_ref": f.get("booking_ref", "").strip() or None,
            "coach": f.get("coach", "").strip() or None,
            "seat": f.get("seat", "").strip() or None,
            "assistance_origin": f.get("assistance_origin") or "UNKNOWN",
            "assistance_destination": f.get("assistance_destination") or "UNKNOWN",
        }
        if not data["train_number"] or not origin or not dest:
            errors.append("Indica tren, estación de origen y estación de destino.")
        elif origin.id == dest.id:
            errors.append("Origen y destino deben ser distintos.")
        else:
            j = attempt(session, lambda: mod("app.ingestion.service").create_journey(
                session, data, actor=p.actor, clock=clock), errors)
    except ValueError:
        errors.append("Revisa las fechas y los datos seleccionados.")
    if j is None:
        return render(request, "jrn_form.html", p, clock, status=422, active="viajes", form=f,
                      errors=errors, **_journey_form_ctx(session))
    return back(f"/viajes/{j.id}", "Viaje creado.")


@router.get("/importar", response_class=HTMLResponse)
def import_form(
    request: Request, p: Principal = Depends(web_roles(*WRITE)), clock=Depends(get_clock),
    settings: Settings = Depends(settings_dep),
):
    text = json.dumps(BOOKING_PAYLOAD, indent=2, ensure_ascii=False) if settings.mode is Mode.DEMO else ""
    return render(request, "import.html", p, clock, active="viajes", text=text, outcome=None, error=None)


@router.post("/importar", response_class=HTMLResponse)
def import_run(
    request: Request, payload: str = Form(""),
    p: Principal = Depends(web_roles(*WRITE)), _c: None = Depends(csrf_protect),
    session: Session = Depends(get_session), clock=Depends(get_clock),
):
    try:
        data = json.loads(payload)
        if not isinstance(data, dict):
            raise ValueError("El JSON debe ser un objeto.")
    except ValueError as exc:
        return render(request, "import.html", p, clock, status=422, active="viajes", text=payload,
                      outcome=None, error=f"JSON no válido: {exc}")
    errors: list[str] = []
    outcome = attempt(session, lambda: mod("app.ingestion.service").ingest_booking(
        session, data, actor=p.actor, clock=clock), errors)
    if outcome is None:
        return render(request, "import.html", p, clock, status=500, active="viajes", text=payload,
                      outcome=None, error="; ".join(errors))
    return render(request, "import.html", p, clock, active="viajes", text=payload, outcome=outcome, error=None)


def _candidates(j: Journey) -> list[dict[str, Any]]:
    out = []
    for c in (j.match_evidence or {}).get("candidates") or []:
        if not isinstance(c, dict):
            continue
        cid = c.get("service_instance_id") or c.get("id") or c.get("candidate_key")
        out.append({"id": cid, "fields": {k: v for k, v in c.items() if k not in ("service_instance_id", "id", "candidate_key")}})
    return out


@router.get("/viajes/{jid}", response_class=HTMLResponse)
def journey_detail(
    request: Request, jid: uuid.UUID, contexto: str = "",
    p: Principal = Depends(web_roles(*READ)),
    session: Session = Depends(get_session), clock=Depends(get_clock),
    settings: Settings = Depends(settings_dep),
):
    j = _journey(session, jid)
    now = safe_now(clock)
    snap = j.current_snapshot
    errors: list[str] = []
    eng = attempt(session, lambda: mod("app.engine"), errors)
    timeline = attempt(session, lambda: eng.journey_timeline(session, jid), errors, []) if eng else []
    # Las versiones de snapshot (una por cambio de posición) saturan la cronología.
    timeline = [t for t in (timeline or []) if t.get("type") != "snapshot"]
    context_json = None
    if contexto and eng:
        ctx = attempt(session, lambda: eng.build_agent_context(session, jid, clock=clock, settings=settings), errors)
        if ctx is not None:
            context_json = json.dumps(ctx, indent=2, ensure_ascii=False, default=str)
    facts = snap.facts if snap else {}
    return render(
        request, "jrn.html", p, clock, settings=settings, active="viajes", j=j, snap=snap, errors=errors,
        rows=i18n.fact_rows(facts, now, track_blocked(settings)) if snap else [],
        alerts=facts.get(ALERTS_KEY) or [], next_stops=facts.get("next_stops") or [],
        needs=needs_items(j.traveler, j),
        timeline=timeline or [], context_json=context_json, candidates=_candidates(j),
        seat_es=seat_spoken_es(j.seat), scenarios=SCENARIOS,
        summary=snap_summary(j, session, now, settings), ambiguous=j.match_status in (MatchStatus.AMBIGUOUS, MatchStatus.UNRESOLVED),
        closed=j.lifecycle in (Lifecycle.COMPLETED, Lifecycle.CANCELLED, Lifecycle.ARCHIVED),
    )


@router.post("/viajes/{jid}/matching")
def journey_match(
    jid: uuid.UUID, approve: str = Form(""),
    p: Principal = Depends(web_roles(*WRITE)), _c: None = Depends(csrf_protect),
    session: Session = Depends(get_session), clock=Depends(get_clock),
):
    try:
        o = mod("app.matching.service").resolve_journey(
            session, jid, clock=clock, actor=p.actor,
            approve_service_instance_id=approve or None)
    except Exception as exc:  # noqa: BLE001
        session.rollback()
        return back(f"/viajes/{jid}", f"No se pudo revisar el matching: {err_text(exc)}", "error")
    return back(f"/viajes/{jid}#reserva", f"Matching: {i18n.es(o.status, 'match')}.")


@router.post("/viajes/{jid}/simular")
def journey_simulate(
    jid: uuid.UUID, scenario: str = Form("answered"),
    p: Principal = Depends(web_roles(*WRITE)), _c: None = Depends(csrf_protect),
    session: Session = Depends(get_session), clock=Depends(get_clock),
    settings: Settings = Depends(settings_dep),
):
    if settings.mode is not Mode.DEMO:
        raise ApiError(404, "not_found", "No encontrado")
    if scenario not in SCENARIOS:
        return back(f"/viajes/{jid}", "Escenario no válido.", "error")
    try:
        c = mod("app.engine").simulate_communication(
            session, jid, scenario=scenario, actor=p.actor, clock=clock, settings=settings)
    except Exception as exc:  # noqa: BLE001
        session.rollback()
        return back(f"/viajes/{jid}", f"No se pudo simular: {err_text(exc)}", "error")
    return back(f"/comunicaciones/{c.id}", "Comunicación simulada registrada.")


@router.post("/viajes/{jid}/cerrar")
def journey_close(
    jid: uuid.UUID,
    p: Principal = Depends(web_roles(*WRITE)), _c: None = Depends(csrf_protect),
    session: Session = Depends(get_session), clock=Depends(get_clock),
):
    try:
        mod("app.engine").complete_journey(session, jid, actor=p.actor, clock=clock)
    except Exception as exc:  # noqa: BLE001
        session.rollback()
        return back(f"/viajes/{jid}", f"No se pudo cerrar el acompañamiento: {err_text(exc)}", "error")
    return back(f"/viajes/{jid}", "Acompañamiento cerrado.")


# --- Comunicaciones ----------------------------------------------------------
@router.get("/comunicaciones", response_class=HTMLResponse)
def comms(
    request: Request, prioridad: str = "", canal: str = "", estado: str = "",
    p: Principal = Depends(web_roles(*READ)),
    session: Session = Depends(get_session), clock=Depends(get_clock),
):
    pg = page_of(request)
    rows, more = paged(session, comm_stmt(prioridad or None, canal or None, estado or None), pg)
    return render(
        request, "com_list.html", p, clock, active="comunicaciones", items=rows,
        f=dict(prioridad=prioridad, canal=canal, estado=estado), priorities=Priority,
        channels=CommChannel, states=CommStatus, pg=pg, more=more,
        prev_qs=qs(request, pagina=str(pg - 1)), next_qs=qs(request, pagina=str(pg + 1)),
    )


@router.get("/comunicaciones/{cid}", response_class=HTMLResponse)
def comm_detail(
    request: Request, cid: uuid.UUID,
    p: Principal = Depends(web_roles(*READ)),
    session: Session = Depends(get_session), clock=Depends(get_clock),
):
    c = session.scalar(
        comm_stmt().where(Communication.id == cid).options(selectinload(Communication.attempts))
    )
    if c is None:
        raise ApiError(404, "not_found", "Comunicación no encontrada")
    pretty = lambda v: json.dumps(v, indent=2, ensure_ascii=False, default=str) if v is not None else None  # noqa: E731
    return render(
        request, "com.html", p, clock, active="comunicaciones", c=c,
        previous=pretty(c.previous), current=pretty(c.current), context=pretty(c.context_payload),
        updates=[(pretty(u) if not isinstance(u, dict) else u) for u in (c.proposed_updates or [])],
    )


# --- Fuentes -----------------------------------------------------------------
@router.get("/fuentes", response_class=HTMLResponse)
def sources_page(
    request: Request, p: Principal = Depends(web_roles(*READ)),
    session: Session = Depends(get_session), clock=Depends(get_clock),
    settings: Settings = Depends(settings_dep),
):
    errors: list[str] = []
    eng = attempt(session, lambda: mod("app.engine"), errors)
    rows = attempt(session, lambda: eng.sources_status(session, clock=clock, settings=settings), errors, []) if eng else []
    return render(request, "src.html", p, clock, settings=settings, active="fuentes", sources=rows, errors=errors)
