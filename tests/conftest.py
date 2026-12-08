"""Gemeinsame Test-Hilfen.

Die echte KNX-Integration wird nicht geladen: Wir melden "knx" als geladen an und
ersetzen den Dienst knx.send durch eine Attrappe, die alle Aufrufe mitschreibt.
"""

from __future__ import annotations

from typing import Any

import pytest

from homeassistant.core import HomeAssistant, ServiceCall

from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.knx_bridge.const import DOMAIN, SUBENTRY_BINDING


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Custom Integrations in allen Tests erlauben."""


@pytest.fixture
def knx_sent(hass: HomeAssistant) -> list[dict[str, Any]]:
    """Attrappe für knx.send und knx.event_register; liefert die gesendeten Telegramme."""
    sent: list[dict[str, Any]] = []

    async def _send(call: ServiceCall) -> None:
        sent.append(dict(call.data))

    async def _noop(call: ServiceCall) -> None:
        return None

    hass.config.components.add("knx")
    hass.services.async_register("knx", "send", _send)
    hass.services.async_register("knx", "event_register", _noop)
    return sent


def make_entry(*bindings: dict[str, Any]) -> MockConfigEntry:
    """Config Entry mit den angegebenen Zuordnungen (Subentries) bauen."""
    return MockConfigEntry(
        domain=DOMAIN,
        title="KNX Bridge",
        data={},
        unique_id=DOMAIN,
        subentries_data=[
            {
                "data": data,
                "subentry_type": SUBENTRY_BINDING,
                "title": f"Zuordnung {i}",
                "unique_id": None,
            }
            for i, data in enumerate(bindings)
        ],
    )


def calls_recorder(hass: HomeAssistant, domain: str, *services: str) -> list[ServiceCall]:
    """Dienste eines Domains durch Attrappen ersetzen und Aufrufe sammeln."""
    calls: list[ServiceCall] = []

    async def _record(call: ServiceCall) -> None:
        calls.append(call)

    for service in services:
        hass.services.async_register(domain, service, _record)
    return calls
