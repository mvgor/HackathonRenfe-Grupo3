"""Catálogo live: GTFS estático real de Renfe (AV/LD) con caché local de 24 h.

Descarga solo de `settings.renfe_static_url` (mismo host, sin redirecciones a otros), con
tamaño máximo y timeout. Si la descarga falla y hay caché, usa la caché. Cada parada del
GTFS se convierte en una `Station` (code = stop_id) con identificadores GTFS y ADIF iguales
al stop_id (Renfe y Adif comparten el código de estación de 5 cifras).
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
from urllib.parse import urljoin, urlparse

import sqlalchemy as sa
from sqlalchemy.orm import Session

from app.catalog.gtfs import import_gtfs
from app.connectors.http import USER_AGENT
from app.db.models import GtfsImport, GtfsStop, Station, StationIdentifier
from app.domain.enums import GtfsImportStatus, IdNamespace, MappingStatus

log = logging.getLogger("crm.catalog")

CACHE_PATH = Path("var/cache/gtfs.zip")
MAX_AGE_SECONDS = 24 * 3600
MAX_ZIP_BYTES = 50 * 1024 * 1024


def _download(url: str, dest: Path) -> None:
    import httpx

    host = urlparse(url).hostname
    tmp = dest.with_suffix(".part")
    dest.parent.mkdir(parents=True, exist_ok=True)
    cur = url
    with httpx.Client(timeout=httpx.Timeout(60.0, connect=10.0), follow_redirects=False) as c:
        for _ in range(4):
            if urlparse(cur).hostname != host:
                raise RuntimeError("GTFS_HOST_NOT_ALLOWED")
            with c.stream("GET", cur, headers={"User-Agent": USER_AGENT}) as r:
                if r.is_redirect and r.headers.get("location"):
                    cur = urljoin(cur, r.headers["location"])
                    continue
                if r.status_code != 200:
                    raise RuntimeError(f"GTFS_HTTP_{r.status_code}")
                size = 0
                with tmp.open("wb") as fh:
                    for chunk in r.iter_bytes():
                        size += len(chunk)
                        if size > MAX_ZIP_BYTES:
                            raise RuntimeError("GTFS_TOO_LARGE")
                        fh.write(chunk)
                os.replace(tmp, dest)
                return
    raise RuntimeError("GTFS_TOO_MANY_REDIRECTS")


def _ensure_zip(settings, clock, cache: Path) -> Path:
    fresh = cache.is_file() and (
        clock.now().timestamp() - cache.stat().st_mtime < MAX_AGE_SECONDS)
    if fresh:
        return cache
    try:
        _download(settings.renfe_static_url, cache)
    except Exception as exc:  # noqa: BLE001
        if cache.is_file():
            log.warning("Descarga del GTFS fallida (%s); se usa la caché", exc)
            return cache
        raise
    return cache


def _sync_stations(session: Session, imp: GtfsImport) -> int:
    stops = session.execute(
        sa.select(GtfsStop.stop_id, GtfsStop.name, GtfsStop.lat, GtfsStop.lon)
        .where(GtfsStop.import_id == imp.id)
    ).all()
    by_code = {s.code: s for s in session.scalars(sa.select(Station))}
    idents = set(session.execute(
        sa.select(StationIdentifier.namespace, StationIdentifier.external_id)).all())
    idents = {(IdNamespace(ns), ext) for ns, ext in idents}
    changed = 0
    for stop_id, name, lat, lon in stops:
        st = by_code.get(stop_id)
        if st is None:
            st = Station(code=stop_id, name=name, lat=lat, lon=lon,
                         mapping_status=MappingStatus.VERIFIED, source_version=imp.sha256)
            session.add(st)
            by_code[stop_id] = st
            changed += 1
        elif st.source_version != imp.sha256:
            st.name, st.lat, st.lon = name, lat, lon
            st.mapping_status, st.source_version = MappingStatus.VERIFIED, imp.sha256
            changed += 1
    session.flush()
    for stop_id, *_ in stops:
        for ns in (IdNamespace.GTFS, IdNamespace.ADIF):
            if (ns, stop_id) not in idents:
                session.add(StationIdentifier(station_id=by_code[stop_id].id, namespace=ns,
                                              external_id=stop_id))
                idents.add((ns, stop_id))
    session.flush()
    return changed


def ensure_live_catalog(session: Session, settings, *, clock,
                        cache_path: Path | None = None) -> GtfsImport:
    """Idempotente: si el ZIP no cambió (mismo sha ACTIVE) no reimporta."""
    path = _ensure_zip(settings, clock, Path(cache_path or CACHE_PATH))
    imp = import_gtfs(session, path, clock=clock)
    if imp.status != GtfsImportStatus.ACTIVE:
        active = session.scalars(sa.select(GtfsImport).where(
            GtfsImport.status == GtfsImportStatus.ACTIVE)).first()
        log.error("Importación GTFS fallida: %s", imp.error)
        if active is None:
            raise RuntimeError(f"GTFS no importado: {imp.error}")
        imp = active
    _sync_stations(session, imp)
    return imp
