"""Importación de GTFS estático (SDD §4.1): valida en memoria y promueve atómicamente."""

from __future__ import annotations

import csv
import hashlib
import io
import re
import stat
import zipfile
from datetime import date
from pathlib import Path, PurePosixPath

import sqlalchemy as sa
from sqlalchemy.orm import Session

from app.db.models import (
    GtfsCalendar,
    GtfsCalendarDate,
    GtfsImport,
    GtfsStop,
    GtfsStopTime,
    GtfsTrip,
)
from app.domain.enums import GtfsImportStatus

REQUIRED = ["agency.txt", "stops.txt", "routes.txt", "trips.txt", "stop_times.txt"]
OPTIONAL = ["calendar.txt", "calendar_dates.txt", "feed_info.txt"]
MAX_FILE_BYTES = 200 * 1024 * 1024
MAX_TOTAL_BYTES = 400 * 1024 * 1024
_TIME_RE = re.compile(r"^\s*(\d+):([0-5]\d):([0-5]\d)\s*$")


class GtfsError(ValueError):
    pass


def parse_gtfs_time(value: str | None) -> int | None:
    if value is None or not value.strip():
        return None
    m = _TIME_RE.match(value)
    if not m:
        raise GtfsError(f"Hora GTFS inválida: {value!r}")
    h, mi, s = (int(x) for x in m.groups())
    return h * 3600 + mi * 60 + s


def _parse_date(value: str) -> date:
    v = value.strip()
    try:
        return date(int(v[:4]), int(v[4:6]), int(v[6:8]))
    except (ValueError, IndexError) as exc:
        raise GtfsError(f"Fecha GTFS inválida: {value!r}") from exc


def _read_source(source: Path) -> dict[str, bytes]:
    files: dict[str, bytes] = {}
    known = set(REQUIRED + OPTIONAL)
    if source.is_dir():
        for name in known:
            p = source / name
            if p.is_file():
                if p.stat().st_size > MAX_FILE_BYTES:
                    raise GtfsError(f"{name} demasiado grande")
                files[name] = p.read_bytes()
    elif source.is_file() and zipfile.is_zipfile(source):
        total = 0
        with zipfile.ZipFile(source) as zf:
            for info in zf.infolist():
                name = info.filename
                pp = PurePosixPath(name)
                if pp.is_absolute() or ".." in pp.parts or "\\" in name or ":" in name:
                    raise GtfsError(f"Ruta insegura en ZIP: {name!r}")
                if stat.S_ISLNK(info.external_attr >> 16):
                    raise GtfsError(f"Enlace simbólico en ZIP: {name!r}")
                if info.is_dir():
                    continue
                total += info.file_size
                if info.file_size > MAX_FILE_BYTES or total > MAX_TOTAL_BYTES:
                    raise GtfsError("ZIP con tamaño anómalo")
                if name in known:
                    with zf.open(info) as fh:
                        data = fh.read(MAX_FILE_BYTES + 1)
                    if len(data) > MAX_FILE_BYTES:
                        raise GtfsError(f"{name} demasiado grande")
                    files[name] = data
    else:
        raise GtfsError("Origen GTFS no válido: se esperaba directorio o ZIP")
    missing = [n for n in REQUIRED if n not in files]
    if missing:
        raise GtfsError("Faltan archivos GTFS: " + ", ".join(missing))
    if "calendar.txt" not in files and "calendar_dates.txt" not in files:
        raise GtfsError("Falta calendar.txt o calendar_dates.txt")
    return files


def _rows(files: dict[str, bytes], name: str, cols: list[str]) -> list[dict[str, str]]:
    if name not in files:
        return []
    raw = files[name]
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        # El GTFS real de Renfe mezcla nombres en cp1252/latin-1.
        text = raw.decode("cp1252", errors="replace")
    reader = csv.reader(io.StringIO(text, newline=""))
    header = [h.strip().lstrip("\ufeff") for h in next(reader, [])]
    missing = [c for c in cols if c not in header]
    if missing:
        raise GtfsError(f"{name}: faltan columnas {missing}")
    n = len(header)
    out = []
    for r in reader:
        if not r or (len(r) == 1 and not r[0].strip()):
            continue
        vals = [v.strip() for v in r[:n]]
        if len(vals) < n:
            vals += [""] * (n - len(vals))
        out.append(dict(zip(header, vals, strict=True)))
    return out


def _sha(files: dict[str, bytes]) -> str:
    h = hashlib.sha256()
    for name in sorted(files):
        h.update(name.encode())
        h.update(b"\0")
        h.update(hashlib.sha256(files[name]).digest())
    return h.hexdigest()


def _parse(files: dict[str, bytes]) -> dict:
    agencies = _rows(files, "agency.txt", ["agency_name", "agency_timezone"])
    tz = agencies[0]["agency_timezone"] if agencies else "Europe/Madrid"
    stops = _rows(files, "stops.txt", ["stop_id", "stop_name"])
    routes = _rows(files, "routes.txt", ["route_id"])
    trips = _rows(files, "trips.txt", ["route_id", "service_id", "trip_id"])
    sts = _rows(
        files,
        "stop_times.txt",
        ["trip_id", "arrival_time", "departure_time", "stop_id", "stop_sequence"],
    )
    cal = _rows(
        files,
        "calendar.txt",
        ["service_id", "monday", "tuesday", "wednesday", "thursday", "friday",
         "saturday", "sunday", "start_date", "end_date"],
    )
    cdates = _rows(files, "calendar_dates.txt", ["service_id", "date", "exception_type"])

    stop_ids = {s["stop_id"] for s in stops}
    route_ids = {r["route_id"] for r in routes}
    if len(stop_ids) != len(stops):
        raise GtfsError("stops.txt: stop_id duplicado")
    trip_ids = {t["trip_id"] for t in trips}
    if len(trip_ids) != len(trips):
        raise GtfsError("trips.txt: trip_id duplicado")
    service_ids = {c["service_id"] for c in cal} | {c["service_id"] for c in cdates}
    for t in trips:
        if t["route_id"] not in route_ids:
            raise GtfsError(f"trip {t['trip_id']}: route_id inexistente {t['route_id']}")
        if t["service_id"] not in service_ids:
            raise GtfsError(f"trip {t['trip_id']}: service_id inexistente {t['service_id']}")
    st_rows = []
    seqs: dict[str, list[int]] = {}
    for r in sts:
        if r["trip_id"] not in trip_ids:
            raise GtfsError(f"stop_time: trip_id inexistente {r['trip_id']}")
        if r["stop_id"] not in stop_ids:
            raise GtfsError(f"stop_time: stop_id inexistente {r['stop_id']}")
        try:
            seq = int(r["stop_sequence"])
        except ValueError as exc:
            raise GtfsError(f"stop_sequence inválido: {r['stop_sequence']!r}") from exc
        arr = parse_gtfs_time(r["arrival_time"])
        dep = parse_gtfs_time(r["departure_time"])
        arr = dep if arr is None else arr
        dep = arr if dep is None else dep
        seqs.setdefault(r["trip_id"], []).append(seq)
        st_rows.append((r["trip_id"], seq, r["stop_id"], arr, dep))
    for tid, lst in seqs.items():
        if len(set(lst)) != len(lst):
            raise GtfsError(f"trip {tid}: stop_sequence duplicada")
    # Llegadas decrecientes = viaje inconsistente: se descarta ese viaje (el GTFS real trae
    # alguna errata de salida, p. ej. llegada 18:57 / salida 19:59), no el feed entero.
    last: dict[str, int | None] = {}
    bad: set[str] = set()
    for tid, seq, _s, arr, dep in sorted(st_rows, key=lambda x: (x[0], x[1])):
        prev = last.get(tid)
        if prev is not None and arr is not None and arr < prev:
            bad.add(tid)
        if arr is not None:
            last[tid] = arr
    if bad:
        if len(bad) > max(10, len(trips) // 20):
            raise GtfsError(f"Demasiados viajes con horas decrecientes ({len(bad)})")
        trips = [t for t in trips if t["trip_id"] not in bad]
        st_rows = [r for r in st_rows if r[0] not in bad]
    if not st_rows:
        raise GtfsError("stop_times.txt vacío")
    for c in cal:
        for k in ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"):
            if c[k] not in ("0", "1"):
                raise GtfsError(f"calendar {c['service_id']}: {k} debe ser 0/1")
    return {
        "tz": tz, "stops": stops, "trips": trips, "st_rows": st_rows,
        "cal": cal, "cdates": cdates, "routes": {r["route_id"]: r for r in routes},
        "skipped_trips": sorted(bad),
    }


def import_gtfs(session: Session, source: Path, *, clock) -> GtfsImport:
    source = Path(source)
    now = clock.now()
    try:
        files = _read_source(source)
        sha = _sha(files)
    except (GtfsError, OSError, zipfile.BadZipFile) as exc:
        return _failed(session, "", str(source.name), now, str(exc))
    existing = session.scalars(
        sa.select(GtfsImport).where(
            GtfsImport.sha256 == sha, GtfsImport.status == GtfsImportStatus.ACTIVE
        )
    ).first()
    if existing:
        return existing
    try:
        data = _parse(files)
        with session.begin_nested():
            imp = GtfsImport(
                sha256=sha, source_ref=source.name, status=GtfsImportStatus.STAGING,
                imported_at=now, timezone=data["tz"],
                counts={
                    "stops": len(data["stops"]), "trips": len(data["trips"]),
                    "stop_times": len(data["st_rows"]),
                    "skipped_trips": data["skipped_trips"][:50],
                },
            )
            session.add(imp)
            session.flush()
            iid = imp.id
            # Inserción masiva (executemany): el GTFS real tiene ~55 000 stop_times.
            def _bulk(model, rows):
                if rows:
                    session.execute(sa.insert(model), rows)

            _bulk(GtfsStop, [
                {"import_id": iid, "stop_id": s["stop_id"], "name": s["stop_name"],
                 "lat": float(s["stop_lat"]) if s.get("stop_lat") else None,
                 "lon": float(s["stop_lon"]) if s.get("stop_lon") else None}
                for s in data["stops"]
            ])
            _bulk(GtfsTrip, [
                {"import_id": iid, "trip_id": t["trip_id"], "route_id": t["route_id"],
                 "service_id": t["service_id"],
                 "trip_short_name": t.get("trip_short_name") or None,
                 "trip_headsign": t.get("trip_headsign") or None,
                 "route_short_name": data["routes"][t["route_id"]].get("route_short_name")
                 or None}
                for t in data["trips"]
            ])
            _bulk(GtfsStopTime, [
                {"import_id": iid, "trip_id": tid, "stop_sequence": seq, "stop_id": sid,
                 "arrival_secs": arr, "departure_secs": dep}
                for tid, seq, sid, arr, dep in data["st_rows"]
            ])
            _bulk(GtfsCalendar, [
                {"import_id": iid, "service_id": c["service_id"],
                 "weekdays": "".join(c[k] for k in ("monday", "tuesday", "wednesday",
                                                    "thursday", "friday", "saturday",
                                                    "sunday")),
                 "start_date": _parse_date(c["start_date"]),
                 "end_date": _parse_date(c["end_date"])}
                for c in data["cal"]
            ])
            _bulk(GtfsCalendarDate, [
                {"import_id": iid, "service_id": c["service_id"], "date": _parse_date(c["date"]),
                 "exception_type": int(c["exception_type"])}
                for c in data["cdates"]
            ])
            session.flush()
            session.execute(
                sa.update(GtfsImport)
                .where(GtfsImport.status == GtfsImportStatus.ACTIVE)
                .values(status=GtfsImportStatus.SUPERSEDED)
            )
            session.refresh(imp)
            imp.status = GtfsImportStatus.ACTIVE
            session.flush()
        return imp
    except (GtfsError, ValueError, sa.exc.SQLAlchemyError) as exc:
        return _failed(session, sha, source.name, now, str(exc))


def _failed(session: Session, sha: str, ref: str, now, error: str) -> GtfsImport:
    imp = GtfsImport(
        sha256=sha, source_ref=ref, status=GtfsImportStatus.FAILED,
        imported_at=now, error=error[:1000], counts={},
    )
    session.add(imp)
    session.flush()
    return imp
