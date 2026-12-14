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
<label for="u">Usuario</label><input id="u" value="demo">
<label for="p">Contraseña</label><input id="p" type="password" value="demo">
<button type="submit">Entrar</button><p class="error" id="e" role="alert"></p>
</form>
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

    def name_for(url: str) -> str | None:
        url = url.split("?")[0].split("#")[0].rstrip("/") or "/"
        if url in names:
            return names[url]
        m = DETAIL_RE.match(url)
        if not m:
            return None
        counters[m.group(1)] += 1
        names[url] = f"{DETAIL[m.group(1)]}-{counters[m.group(1)]}.html"
        return names[url]

    pages: dict[str, str] = {}
    with TestClient(app, follow_redirects=False) as client:
        settings = get_settings()
        with session_factory()() as s:
            runner.reset(s, settings)
            runner.advance(s, settings, to_end=True)
            s.commit()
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
                clean = href.split("?")[0].split("#")[0].rstrip("/") or "/"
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
        target = names.get(href.split("?")[0].split("#")[0].rstrip("/") or "/")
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
