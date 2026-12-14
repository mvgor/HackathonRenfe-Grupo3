"""Genera en docs/demo una copia estática (solo lectura) del CRM con la demo DEMO-01 terminada.

Uso (desde la raíz del repo):  python tools/export_site.py
No usa red. Los datos son los sintéticos de la demo. Sin formularios ni inicio de sesión.
"""

from __future__ import annotations

import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
OUT = REPO / "docs" / "demo"
BANNER = (
    '<div role="note" style="background:#2a0322;color:#fff;font:600 14px/1.4 system-ui,sans-serif;'
    'padding:8px 16px;text-align:center">Demostración estática de solo lectura · Prototipo de hackathon, '
    'no es un servicio oficial de Renfe · Datos de ejemplo · <a style="color:#f3c4e8" href="../index.html">'
    "Volver a la portada</a></div>"
)
LOGIN = """<!doctype html>
<html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Acceso a la demo · Renfe Contigo</title>
<link rel="icon" href="static/brand/isotipo.svg" type="image/svg+xml">
<style>
body{margin:0;font:18px/1.5 system-ui,-apple-system,"Segoe UI",Arial,sans-serif;background:#5B064B;color:#1F0F1C;min-height:100vh;display:flex;flex-direction:column}
.aviso{background:#2a0322;color:#fff;font-size:14px;font-weight:600;text-align:center;padding:8px 16px}
main{flex:1;display:flex;align-items:center;justify-content:center;padding:24px}
.caja{background:#fff;border-radius:16px;padding:32px;width:100%;max-width:420px}
h1{margin:0 0 4px;color:#5B064B;font-size:28px} label{display:block;font-weight:700;margin:16px 0 6px}
input{width:100%;font:inherit;padding:12px;border:2px solid #6B5A68;border-radius:8px;box-sizing:border-box}
button{margin-top:22px;width:100%;font:inherit;font-weight:700;padding:14px;border:0;border-radius:10px;background:#5B064B;color:#fff;cursor:pointer}
input:focus-visible,button:focus-visible{outline:3px solid #FFB000;outline-offset:2px}
.pista{background:#F6EEF4;border-radius:10px;padding:12px 14px;margin-top:14px} .error{color:#B00020;font-weight:700;min-height:1.5em;margin:10px 0 0}
</style></head><body>
<div class="aviso" role="note">Prototipo de hackathon. No es un servicio oficial de Renfe: no escribas aquí tus datos reales.</div>
<main><div class="caja">
<h1>Contigo · CRM</h1><p style="margin:0">Acceso a la demo de solo lectura</p>
<p class="pista">Usuario: <strong>demo</strong> · Contraseña: <strong>demo</strong></p>
<form id="f" autocomplete="off">
<label for="u">Usuario</label><input id="u" value="demo" autocomplete="off" autocapitalize="none">
<label for="p">Contraseña</label><input id="p" type="text" value="demo" autocomplete="off" autocapitalize="none">
<button type="submit">Entrar</button><p class="error" id="e" role="alert"></p>
</form>
<p style="margin:4px 0 12px"><a href="index.html" style="font-weight:700;color:#5B064B">Entrar directamente en la demo</a></p>
<p style="font-size:14px;margin:8px 0 0"><a href="../index.html">Volver a la portada</a></p>
</div></main>
<script>
document.getElementById("f").addEventListener("submit", function (ev) {
  ev.preventDefault();  // no se envía nada a ningún servidor
  var ok = document.getElementById("u").value.trim().toLowerCase() === "demo" && document.getElementById("p").value.trim().toLowerCase() === "demo";
  if (ok) { location.href = "index.html"; } else { document.getElementById("e").textContent = "Usa demo / demo."; }
});
</script></body></html>
"""
LIST_PAGES = {"/": "index.html", "/viajeros": "viajeros.html", "/viajes": "viajes.html",
              "/comunicaciones": "coms.html", "/fuentes": "fuentes.html"}
DETAIL = {"viajeros": "viajero", "viajes": "viaje", "comunicaciones": "com"}
DETAIL_RE = re.compile(r"^/(viajeros|viajes|comunicaciones)/([0-9a-f-]{32,36})$")


NOMBRES = ["Lucía", "Antonio", "Carmen", "Manuel", "Pilar", "Javier", "Rosa", "Andrés", "Teresa", "Rafael",
           "Elena", "Fernando", "Marta", "Joaquín", "Nuria", "Emilio", "Beatriz", "Ramón", "Inés", "Ignacio",
           "Amparo", "Vicente", "Silvia", "Gonzalo", "Mercedes", "Héctor", "Julia", "Tomás"]
APELLIDOS = ["García", "Fernández", "Moreno", "Navarro", "Iglesias", "Romero", "Vidal", "Castro", "Ortega",
             "Pascual", "Herrero", "Molina", "Serrano", "Blanco", "Cano", "Prieto", "Gallego", "Santos",
             "Rubio", "Marín", "Soler", "Lozano", "Cabrera", "Fuentes"]
PERFILES = [
    {"declared_condition": "Baja visión", "technical_aid": "Bastón blanco", "guide_dog": False},
    {"declared_condition": "Baja visión", "technical_aid": "Lupa electrónica", "guide_dog": False},
    {"declared_condition": "Ceguera total", "technical_aid": "Bastón blanco", "guide_dog": False},
    {"declared_condition": "Ceguera total", "technical_aid": "Perro guía", "guide_dog": True},
    {"declared_condition": "Persona mayor sin teléfono inteligente", "technical_aid": None, "guide_dog": False},
    {"declared_condition": "Baja visión y dificultad auditiva", "technical_aid": "Audífono", "guide_dog": False,
     "hearing_difficulty": True},
]
EXTRA = 34          # viajeros de ejemplo además de la semilla de diez
DAY = (2026, 12, 14)


def fill_demo(session, settings, clock, zip_path: Path) -> dict:
    """Viajeros ficticios sobre horarios reales (GTFS de Renfe en caché) y llamadas simuladas.

    No crea retrasos, posiciones ni vías: solo reservas, horario programado y llamadas marcadas
    como simuladas. Reproducible (semilla fija).
    """
    import random
    from datetime import date, datetime, timedelta
    from zoneinfo import ZoneInfo

    import sqlalchemy as sa

    from app.catalog.gtfs import import_gtfs
    from app.catalog.live import _sync_stations
    from app.db.models import GtfsCalendar, GtfsCalendarDate, GtfsStopTime, GtfsTrip, Journey
    from app.domain.enums import MatchStatus
    from app.engine import project_journey, simulate_communication
    from app.ingestion.service import ingest_booking
    from app.seed import load_seed, retry_unresolved

    rng = random.Random(20261214)
    imp = import_gtfs(session, zip_path, clock=clock)
    _sync_stations(session, imp)
    seed_rows = load_seed(session, clock=clock)

    day = date(*DAY)
    removed = {s for s, in session.execute(sa.select(GtfsCalendarDate.service_id).where(
        GtfsCalendarDate.import_id == imp.id, GtfsCalendarDate.date == day,
        GtfsCalendarDate.exception_type == 2))}
    active = {s for s, in session.execute(sa.select(GtfsCalendarDate.service_id).where(
        GtfsCalendarDate.import_id == imp.id, GtfsCalendarDate.date == day,
        GtfsCalendarDate.exception_type == 1))}
    for c in session.scalars(sa.select(GtfsCalendar).where(GtfsCalendar.import_id == imp.id)):
        if c.start_date <= day <= c.end_date and c.weekdays[day.weekday()] == "1" and c.service_id not in removed:
            active.add(c.service_id)
    used = {j.train_number for j in session.scalars(sa.select(Journey))}
    trips = {}
    for tr in session.scalars(sa.select(GtfsTrip).where(GtfsTrip.import_id == imp.id).order_by(GtfsTrip.trip_id)):
        if tr.service_id in active and tr.trip_short_name and tr.trip_short_name not in used:
            trips.setdefault(tr.trip_short_name, tr)
    chosen = rng.sample(sorted(trips), min(len(trips), EXTRA * 2))

    tz = ZoneInfo("Europe/Madrid")
    midnight = datetime(*DAY, tzinfo=tz)
    made = 0
    for short in chosen:
        if made >= EXTRA:
            break
        tr = trips[short]
        sts = list(session.scalars(sa.select(GtfsStopTime).where(
            GtfsStopTime.import_id == imp.id, GtfsStopTime.trip_id == tr.trip_id).order_by(GtfsStopTime.stop_sequence)))
        if len(sts) < 2:
            continue
        i = rng.randrange(0, len(sts) - 1)
        k = rng.randrange(i + 1, len(sts))
        dep, arr = sts[i].departure_secs, sts[k].arrival_secs
        if dep is None or arr is None or arr <= dep:
            continue
        n = 11 + made
        perfil = dict(rng.choice(PERFILES))
        asist = rng.choice(["REQUESTED", "REQUESTED", "CONFIRMED", "NOT_REQUESTED"])
        payload = {
            "schema_version": "booking.v1", "external_message_id": f"site-VIA-{n:03d}", "sender_ref": "demo-site",
            "traveler": {
                "external_ref": f"VIA-{n:03d}", "first_name": rng.choice(NOMBRES),
                "last_name": " ".join(rng.sample(APELLIDOS, 2)), "phone_e164": None,
                "email": f"via-{n:03d}@example.invalid", "preferred_language": "es-ES",
                "contact_permission": "UNKNOWN",
                "accessibility_preferences": {
                    "visual_assistance_requested": True, "needs_station_guidance": asist != "NOT_REQUESTED",
                    "repeat_critical_details": True, "reduced_mobility": False, "hearing_difficulty": False,
                    "travels_alone": rng.random() < 0.6,
                    "luggage": rng.choice(["Maleta", "Mochila", "Bolso de mano", "Maleta y bolso"]),
                    "age": rng.randint(24, 86), **perfil,
                },
            },
            "journey": {
                "booking_ref": f"SIM{n:03d}", "ticket_ref": f"SIM{n:03d}-TKT", "operator": "RENFE",
                "train_type": tr.route_short_name or "AVE", "train_number": short,
                "origin_station_code": sts[i].stop_id, "destination_station_code": sts[k].stop_id,
                "booked_departure_at": (midnight + timedelta(seconds=dep)).isoformat(),
                "booked_arrival_at": (midnight + timedelta(seconds=arr)).isoformat(),
                "coach": str(rng.randint(1, 8)), "seat": f"{rng.randint(1, 16)}{rng.choice('ABCD')}",
                "assistance_origin": asist, "assistance_destination": asist,
            },
        }
        res = ingest_booking(session, payload, actor="demo-site", clock=clock)
        if res.status == "CREATED":
            made += 1
    retry_unresolved(session, clock=clock)
    session.flush()

    calls = 0
    for j in session.scalars(sa.select(Journey).where(Journey.match_status == MatchStatus.MATCHED)).all():
        if j.train_number == "00001":
            continue  # el viaje de la demo guiada ya tiene sus comunicaciones
        project_journey(session, j.id, clock=clock, settings=settings)
        for _ in range(rng.choice([1, 1, 2, 2, 3])):
            sc = rng.choice(["answered"] * 6 + ["not_answered"] * 2 + ["failed", "timeout_unknown"])
            simulate_communication(session, j.id, scenario=sc, actor="demo-site", clock=clock, settings=settings)
            calls += 1
    by = {}
    for j in session.scalars(sa.select(Journey)):
        by[str(j.match_status)] = by.get(str(j.match_status), 0) + 1
    return {"semilla": len(seed_rows), "extra": made, "llamadas": calls, "viajes": by}


def main() -> None:
    tmp = Path(tempfile.mkdtemp(prefix="crm_site_"))
    os.environ["DATABASE_URL"] = f"sqlite:///{(tmp / 'site.db').as_posix()}"
    os.environ["DEMO_DB_URL"] = os.environ["DATABASE_URL"]
    os.environ["APP_MODE"] = "demo"
    sys.path.insert(0, str(REPO))
    os.chdir(tmp)  # el archivo de credenciales de la demo se escribe aquí, no en el repo

    from fastapi.testclient import TestClient

    from app.auth import SESSION_COOKIE, make_session_cookie
    from app.config import get_settings
    from app.db.session import session_factory
    from app.demo import runner
    from app.main import app

    names: dict[str, str] = dict(LIST_PAGES)
    counters = {k: 0 for k in DETAIL}

    def norm(href: str) -> str:
        """Ruta sin filtros; conserva solo ?page=N (N>1) de los listados."""
        from urllib.parse import parse_qs, urlsplit
        u = urlsplit(href.replace("&amp;", "&"))
        path = u.path.rstrip("/") or "/"
        page = (parse_qs(u.query).get("page") or ["1"])[0]
        return f"{path}?page={page}" if page.isdigit() and int(page) > 1 and path in LIST_PAGES else path

    def name_for(url: str) -> str | None:
        if url in names:
            return names[url]
        if "?page=" in url:
            path, page = url.split("?page=")
            names[url] = LIST_PAGES[path].replace(".html", f"-p{page}.html")
            return names[url]
        m = DETAIL_RE.match(url)
        if not m:
            return None
        counters[m.group(1)] += 1
        names[url] = f"{DETAIL[m.group(1)]}-{counters[m.group(1)]}.html"
        return names[url]

    import app.web.routes as web_routes

    web_routes.PAGE = 500  # listados completos en una sola página estática
    pages: dict[str, str] = {}
    with TestClient(app, follow_redirects=False) as client:
        settings = get_settings()
        with session_factory()() as s:
            runner.reset(s, settings)
            runner.advance(s, settings, to_end=True)
            s.commit()
            zip_path = Path(os.environ.get("GTFS_ZIP") or REPO.parent / "var" / "cache" / "gtfs.zip")
            if zip_path.exists():
                from app.clock import DemoClock

                print("Datos de ejemplo:", fill_demo(s, settings, DemoClock(s), zip_path))
                s.commit()
            else:
                print("Sin GTFS en caché: solo la demo guiada (indica GTFS_ZIP para añadir viajes)")
        cookie, _ = make_session_cookie("demo")
        client.cookies.set(SESSION_COOKIE, cookie)
        queue = list(LIST_PAGES)
        while queue:
            url = queue.pop(0)
            if url in pages:
                continue
            r = client.get(url)
            if r.status_code != 200:
                raise SystemExit(f"{url}: HTTP {r.status_code}")
            pages[url] = r.text
            for href in re.findall(r'href="(/[^"]*)"', r.text):
                clean = norm(href)
                if name_for(clean) and clean not in pages and clean not in queue:
                    queue.append(clean)

    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)
    shutil.copytree(REPO / "app" / "web" / "static", OUT / "static")

    def fix_href(m: re.Match) -> str:
        href = m.group(1)
        if href.startswith("/static/"):
            return f'href="{href[1:]}"'
        target = names.get(norm(href))
        return f'href="{target}"' if target else 'href="#" aria-disabled="true" tabindex="-1"'

    for url, html in pages.items():
        html = re.sub(r"<form\b.*?</form>", "", html, flags=re.S)       # sin acciones ni datos que enviar
        html = re.sub(r"<script\b[^>]*></script>", "", html)            # el JS de la app no hace falta
        html = re.sub(r'href="(/[^"]*)"', fix_href, html)
        html = html.replace('src="/static/', 'src="static/')
        html = re.sub(r"(<body[^>]*>)", r"\1" + BANNER, html, count=1)
        (OUT / names[url]).write_text(html, encoding="utf-8")
    (OUT / "login.html").write_text(LOGIN, encoding="utf-8")
    print(f"{len(pages)} páginas en {OUT}")


if __name__ == "__main__":
    main()
