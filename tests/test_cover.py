"""Rollladen/Jalousie: Position, Lamelle, Stopp/Schritt, Rückmeldung."""

from __future__ import annotations

from homeassistant.core import HomeAssistant

from custom_components.knx_bridge.const import KIND_COVER

from .conftest import calls_recorder, make_entry
from .helpers import telegram

COVER = "cover.wohnzimmer"


async def _setup(hass: HomeAssistant) -> list:
    calls = calls_recorder(
        hass, "cover", "stop_cover", "set_cover_position", "set_cover_tilt_position"
    )
    entry = make_entry(
        {
            "entity_id": COVER,
            "kind": KIND_COVER,
            "stop_address": ["2/1/1"],
            "position_address": ["2/1/2"],
            "position_state_address": "2/1/3",
            "tilt_address": ["2/1/4"],
            "tilt_state_address": "2/1/5",
            "knx_position_convention": True,
        }
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return calls


async def test_stop_while_moving(hass: HomeAssistant, knx_sent) -> None:
    hass.states.async_set(COVER, "closing", {"current_position": 60, "current_tilt_position": 50})
    calls = await _setup(hass)
    await telegram(hass, "2/1/1", 1)
    assert [c.service for c in calls] == ["stop_cover"]


async def test_step_tilt_when_standing(hass: HomeAssistant, knx_sent) -> None:
    hass.states.async_set(COVER, "open", {"current_position": 60, "current_tilt_position": 50})
    calls = await _setup(hass)
    await telegram(hass, "2/1/1", 1)  # Schritt zu
    await telegram(hass, "2/1/1", 0)  # Schritt auf
    assert [(c.service, c.data["tilt_position"]) for c in calls] == [
        ("set_cover_tilt_position", 40),
        ("set_cover_tilt_position", 60),
    ]


async def test_stop_without_tilt(hass: HomeAssistant, knx_sent) -> None:
    """Rollladen ohne Lamelle: nur Stopp."""
    hass.states.async_set(COVER, "open", {"current_position": 60})
    calls = await _setup(hass)
    await telegram(hass, "2/1/1", 0)
    assert [c.service for c in calls] == ["stop_cover"]


async def test_position_and_tilt_commands(hass: HomeAssistant, knx_sent) -> None:
    hass.states.async_set(COVER, "open", {"current_position": 100, "current_tilt_position": 100})
    calls = await _setup(hass)
    await telegram(hass, "2/1/2", [191])  # 75 % zu (KNX) -> 25 % offen (HA)
    await telegram(hass, "2/1/4", [255])  # Lamelle ganz zu
    assert [(c.service, dict(c.data)) for c in calls] == [
        ("set_cover_position", {"entity_id": COVER, "position": 25}),
        ("set_cover_tilt_position", {"entity_id": COVER, "tilt_position": 0}),
    ]


async def test_status_feedback(hass: HomeAssistant, knx_sent) -> None:
    hass.states.async_set(COVER, "open", {"current_position": 100, "current_tilt_position": 100})
    await _setup(hass)
    hass.states.async_set(COVER, "open", {"current_position": 30, "current_tilt_position": 20})
    await hass.async_block_till_done()
    last = {s["address"]: s["payload"] for s in knx_sent}
    assert last["2/1/3"] == [178]  # 70 % zu (178,5 gerundet)
    assert last["2/1/5"] == [204]  # 80 % zu


async def test_status_without_position(hass: HomeAssistant, knx_sent) -> None:
    """Rollladen ohne Positionsangabe meldet offen = 0 %, geschlossen = 100 % (KNX)."""
    hass.states.async_set(COVER, "open", {})
    await _setup(hass)
    assert [s["payload"] for s in knx_sent if s["address"] == "2/1/3"] == [[0]]
    hass.states.async_set(COVER, "closed", {})
    await hass.async_block_till_done()
    assert [s["payload"] for s in knx_sent if s["address"] == "2/1/3"] == [[0], [255]]
