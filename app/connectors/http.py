"""Transporte HTTP real (solo feeds Renfe). Sin PII en los códigos de error."""

from __future__ import annotations

from urllib.parse import urljoin, urlparse

from app.domain.contracts import SourceScope
from app.domain.enums import FetchStatus

MAX_BYTES = 5 * 1024 * 1024
MAX_REDIRECTS = 3
#: User-Agent genérico, sin datos personales ni de contacto.
USER_AGENT = "renfe-contigo-crm-beta/0.1"
ADIF_PENDING_CODE = "ADIF_CHANNEL_PENDING"


def adif_pending_transport(scope: SourceScope):
    """La integración con Adif necesita un canal autorizado: hasta tenerlo no se consulta."""
    return FetchStatus.BLOCKED, None, ADIF_PENDING_CODE, None


def make_http_transport(url: str, allowed_hosts: set[str]):
    def transport(scope: SourceScope):
        import json

        import httpx

        timeout = httpx.Timeout(15.0, connect=5.0)
        cur = url
        try:
            with httpx.Client(timeout=timeout, follow_redirects=False) as client:
                for _ in range(MAX_REDIRECTS + 1):
                    if urlparse(cur).hostname not in allowed_hosts:
                        return FetchStatus.ERROR, None, "HOST_NOT_ALLOWED", None
                    with client.stream("GET", cur, headers={"Accept": "application/json",
                                                              "User-Agent": USER_AGENT}) as r:
                        if r.is_redirect and r.headers.get("location"):
                            cur = urljoin(cur, r.headers["location"])
                            continue
                        if r.status_code in (403, 429):
                            return FetchStatus.BLOCKED, None, f"HTTP_{r.status_code}", r.status_code
                        if r.status_code != 200:
                            return FetchStatus.ERROR, None, f"HTTP_{r.status_code}", r.status_code
                        body = b""
                        for chunk in r.iter_bytes():
                            body += chunk
                            if len(body) > MAX_BYTES:
                                return FetchStatus.ERROR, None, "RESPONSE_TOO_LARGE", 200
                        try:
                            return FetchStatus.OK, json.loads(body), None, 200
                        except ValueError:
                            return FetchStatus.ERROR, None, "INVALID_JSON", 200
                return FetchStatus.ERROR, None, "TOO_MANY_REDIRECTS", None
        except httpx.TimeoutException:
            return FetchStatus.ERROR, None, "TIMEOUT", None
        except httpx.HTTPError:
            return FetchStatus.ERROR, None, "NETWORK_ERROR", None

    return transport
