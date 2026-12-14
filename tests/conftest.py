"""Fixtures comunes: base SQLite en memoria y reloj fijo en el inicio de la demo."""

from __future__ import annotations

import pytest
from sqlalchemy.orm import Session, sessionmaker

from app.clock import FixedClock
from app.config import Settings
from app.db.session import init_db, make_engine
from app.demo.constants import DEMO_START


@pytest.fixture
def engine():
    eng = make_engine("sqlite://")
    init_db(eng)
    yield eng
    eng.dispose()


@pytest.fixture
def session(engine) -> Session:
    with sessionmaker(engine, expire_on_commit=False)() as s:
        yield s


@pytest.fixture
def clock() -> FixedClock:
    return FixedClock(DEMO_START)


@pytest.fixture
def settings() -> Settings:
    return Settings(_env_file=None, database_url="sqlite://")
