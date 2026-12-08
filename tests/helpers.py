"""Hilfen zum Simulieren von KNX-Telegrammen."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant


async def telegram(
    hass: HomeAssistant, address: str, payload: Any, telegramtype: str = "GroupValueWrite"
) -> None:
    """Ein eingehendes Telegramm über knx_event simulieren (Rückfallebene der Bridge)."""
    hass.bus.async_fire(
        "knx_event",
        {
            "destination": address,
            "telegramtype": telegramtype,
            "direction": "Incoming",
            "data": payload,
            "value": None,
        },
    )
    await hass.async_block_till_done()
