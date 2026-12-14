"""Prueba de humo de la API y la UI."""

from fastapi.testclient import TestClient

from app.config import get_settings
from app.db.session import make_engine, reset_engine_for_tests


def test_smoke(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{(tmp_path / 'web.db').as_posix()}")
    monkeypatch.setenv("APP_MODE", "demo")
    get_settings.cache_clear()
    reset_engine_for_tests(make_engine(get_settings().database_url))
    from app.main import app

    try:
        with TestClient(app, follow_redirects=False) as client:
            assert client.get("/healthz").status_code == 200
            r = client.get("/")
            assert r.status_code in (302, 303) and r.headers["location"] == "/login"
            assert client.get("/login").status_code == 200
            r = client.get("/api/v1/travelers")
            assert r.status_code == 401
            assert r.json()["error"]["code"] == "unauthenticated"
    finally:
        get_settings.cache_clear()
        reset_engine_for_tests(None)
