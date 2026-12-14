"""Conectores de fuentes (SDD §4)."""

from __future__ import annotations

from urllib.parse import urlparse

from app.connectors.adif import AdifBoardAdapter
from app.connectors.http import adif_pending_transport, make_http_transport
from app.connectors.renfe import (
    RenfeAlertsAdapter, RenfePositionsAdapter, RenfeTripUpdatesAdapter,
)
from app.domain.contracts import SourceAdapter
from app.domain.enums import Mode


def build_adapters(settings, clock) -> list[SourceAdapter]:
    if settings.mode is Mode.DEMO:
        from app.demo.feeds import demo01_adapters

        return demo01_adapters(clock)
    adapters: list[SourceAdapter] = []
    if settings.renfe_live_enabled:
        urls = (settings.renfe_positions_url, settings.renfe_updates_url,
                settings.renfe_alerts_url, settings.renfe_static_url)
        hosts = {urlparse(u).hostname for u in urls}
        for cls, url in ((RenfePositionsAdapter, settings.renfe_positions_url),
                         (RenfeTripUpdatesAdapter, settings.renfe_updates_url),
                         (RenfeAlertsAdapter, settings.renfe_alerts_url)):
            adapters.append(cls(make_http_transport(url, hosts), clock, ref_prefix="renfe"))
    adapters.append(AdifBoardAdapter(adif_pending_transport, clock, ref_prefix="adif"))
    return adapters
