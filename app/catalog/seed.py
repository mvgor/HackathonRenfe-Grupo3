"""Catálogo demo idempotente (estaciones, identificadores, GTFS sintético)."""

from __future__ import annotations

from pathlib import Path

import sqlalchemy as sa
from sqlalchemy.orm import Session

from app.catalog.gtfs import import_gtfs
from app.db.models import Station, StationIdentifier
from app.demo import constants as c
from app.domain.enums import IdNamespace, MappingStatus

FIXTURE_DIR = Path(__file__).parent / "fixtures" / "gtfs_demo"

_STATIONS = [
    (c.ORIGIN_CODE, c.ORIGIN_NAME, c.ORIGIN_GTFS_STOP, c.ORIGIN_ADIF_CODE),
    (c.DEST_CODE, c.DEST_NAME, c.DEST_GTFS_STOP, c.DEST_ADIF_CODE),
]


def seed_demo_stations(session: Session, *, clock) -> None:
    for code, name, gtfs_id, adif_id in _STATIONS:
        st = session.scalars(sa.select(Station).where(Station.code == code)).first()
        if st is None:
            st = Station(
                code=code, name=name, mapping_status=MappingStatus.VERIFIED,
                source_version="demo",
            )
            session.add(st)
            session.flush()
        for ns, ext in ((IdNamespace.GTFS, gtfs_id), (IdNamespace.ADIF, adif_id)):
            exists = session.scalars(
                sa.select(StationIdentifier).where(
                    StationIdentifier.namespace == ns, StationIdentifier.external_id == ext
                )
            ).first()
            if exists is None:
                session.add(StationIdentifier(station_id=st.id, namespace=ns, external_id=ext))
    session.flush()


def seed_demo_catalog(session: Session, *, clock) -> None:
    seed_demo_stations(session, clock=clock)
    import_gtfs(session, FIXTURE_DIR, clock=clock)
