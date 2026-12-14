"""Configuración de la aplicación y guardas de modo (SDD §12, §14.1)."""

from __future__ import annotations

from functools import lru_cache

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.domain.enums import Mode


DEMO_DB_URL = "sqlite:///./var/demo.db"
LIVE_DB_URL = "sqlite:///./var/live.db"


class ConfigError(ValueError):
    """Configuración rechazada por una guarda de seguridad."""


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_mode: str = "demo"
    app_env: str = "development"
    database_url: str = DEMO_DB_URL
    auth_secret: str = ""
    timezone: str = "Europe/Madrid"

    voice_live_enabled: bool = False
    adif_live_enabled: bool = False
    renfe_live_enabled: bool = False

    renfe_static_url: str = "https://ssl.renfe.com/gtransit/Fichero_AV_LD/google_transit.zip"
    renfe_positions_url: str = "https://gtfsrt.renfe.com/vehicle_positions_LD.json"
    renfe_updates_url: str = "https://gtfsrt.renfe.com/trip_updates_LD.json"
    renfe_alerts_url: str = "https://gtfsrt.renfe.com/alerts.json"

    position_poll_seconds: int = 15
    trip_update_poll_seconds: int = 30
    alert_poll_seconds: int = 20

    # Caducidad operativa de cada fuente (SDD §8), en segundos.
    position_ttl_seconds: int = 90
    trip_update_ttl_seconds: int = 180
    alert_ttl_seconds: int = 120
    adif_board_ttl_seconds: int = 180
    future_timestamp_tolerance_seconds: int = 120

    # Reglas de eventos (SDD §9), hipótesis de producto configurables.
    delay_threshold_seconds: int = 300
    delay_change_threshold_seconds: int = 300
    delay_cleared_below_seconds: int = 180
    departure_reminder_minutes: int = 30
    destination_reminder_minutes: int = 15
    boarding_window_minutes: int = 30
    time_delay_tolerance_seconds: int = 60
    match_tolerance_minutes: int = 10
    outbox_lease_seconds: int = 60

    demo_scenario: str = "DEMO-01"

    @property
    def mode(self) -> Mode:
        return Mode(self.app_mode.upper())

    @model_validator(mode="after")
    def _guards(self) -> Settings:
        if self.app_mode.upper() not in {m.value for m in Mode}:
            raise ConfigError(f"APP_MODE inválido: {self.app_mode!r}")
        # La beta prohíbe la voz real en cualquier modo, exista o no un token.
        if self.voice_live_enabled:
            raise ConfigError("VOICE_LIVE_ENABLED=true está prohibido en la beta")
        # El modo demo no admite ninguna fuente live.
        if self.mode is Mode.DEMO and (self.adif_live_enabled or self.renfe_live_enabled):
            raise ConfigError("El modo demo rechaza cualquier habilitación live")
        # Live nunca comparte base de datos con la demo.
        if self.mode is Mode.LIVE and self.database_url == DEMO_DB_URL:
            self.database_url = LIVE_DB_URL
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
