"""Frontera de voz (SDD §10.3). La beta nunca llama a nadie: solo simulador."""

from __future__ import annotations

import hashlib
import uuid
from typing import Any

from app.domain.contracts import NotEnabledError, VoiceStatus, VoiceSubmission

SCENARIOS = ("answered", "not_answered", "failed", "timeout_unknown")


class MockVoiceProvider:
    """Simulador determinista. Todas sus interacciones son ficticias."""

    name = "mock"

    def __init__(self, scenario: str = "answered") -> None:
        if scenario not in SCENARIOS:
            raise ValueError(f"Escenario de simulación desconocido: {scenario!r}")
        self.scenario = scenario

    def submit(self, context: dict[str, Any], idempotency_key: str) -> VoiceSubmission:
        ref = hashlib.sha256(idempotency_key.encode("utf-8")).hexdigest()
        if self.scenario == "failed":
            return VoiceSubmission(accepted=False, error_code="MOCK_FAILED")
        if self.scenario == "timeout_unknown":
            return VoiceSubmission(accepted=False, unknown_delivery=True,
                                   error_code="MOCK_TIMEOUT")
        return VoiceSubmission(accepted=True, provider_call_id=f"mock-{ref[:12]}",
                               provider_call_uuid=str(uuid.UUID(ref[:32])))

    def get_status(self, provider_ref: str) -> VoiceStatus:
        state = {"answered": "ANSWERED", "not_answered": "NOT_ANSWERED",
                 "failed": "FAILED", "timeout_unknown": "UNKNOWN"}[self.scenario]
        return VoiceStatus(state=state, answered=self.scenario == "answered", simulated=True)

    def handle_result(self, payload: dict[str, Any]) -> dict[str, Any]:
        return {**payload, "simulated": True}


class TalkingbitsProvider:
    """Stub del proveedor real. No implementa endpoints ni credenciales."""

    name = "talkingbits"

    def submit(self, context: dict[str, Any], idempotency_key: str) -> VoiceSubmission:
        raise NotEnabledError("TALKINGbits no está habilitado en la beta")

    def get_status(self, provider_ref: str) -> VoiceStatus:
        raise NotEnabledError("TALKINGbits no está habilitado en la beta")

    def handle_result(self, payload: dict[str, Any]) -> dict[str, Any]:
        raise NotEnabledError("TALKINGbits no está habilitado en la beta")
