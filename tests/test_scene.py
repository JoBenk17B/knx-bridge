"""KNX-Szenen (DPT 17.001/18.001) lösen HA-Szenen/Skripte aus."""

from __future__ import annotations

from homeassistant.core import HomeAssistant

from custom_components.knx_bridge.config_flow import validate_listen
from custom_components.knx_bridge.const import KIND_TRIGGER

from .conftest import calls_recorder, make_entry
from .helpers import telegram


async def test_scene_number_selects_entity(hass: HomeAssistant, knx_sent) -> None:
    scene_calls = calls_recorder(hass, "scene", "turn_on")
    script_calls = calls_recorder(hass, "script", "turn_on")
    entry = make_entry(
        {"entity_id": "scene.abend", "kind": KIND_TRIGGER, "trigger_address": ["5/0/1"], "scene_number": 3},
        {"entity_id": "script.kino", "kind": KIND_TRIGGER, "trigger_address": ["5/0/1"], "scene_number": 4},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    await telegram(hass, "5/0/1", [2])  # Szene 3
    assert [c.data["entity_id"] for c in scene_calls] == ["scene.abend"]
    assert script_calls == []

    await telegram(hass, "5/0/1", [3])  # Szene 4
    assert [c.data["entity_id"] for c in script_calls] == ["script.kino"]

    await telegram(hass, "5/0/1", [0x80 | 2])  # Szene 3 speichern -> ignoriert
    await telegram(hass, "5/0/1", [10])  # andere Szene
    assert len(scene_calls) == 1
    assert len(script_calls) == 1


async def test_without_scene_number_old_behaviour(hass: HomeAssistant, knx_sent) -> None:
    """Zuordnungen ohne Szenennummer reagieren auf 1-Bit-Telegramme."""
    calls = calls_recorder(hass, "scene", "turn_on")
    entry = make_entry(
        {"entity_id": "scene.abend", "kind": KIND_TRIGGER, "trigger_address": ["5/0/2"], "trigger_on": "1"},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    await telegram(hass, "5/0/2", 0)
    assert calls == []
    await telegram(hass, "5/0/2", 1)
    assert len(calls) == 1


def test_validate_scene_number() -> None:
    data, errors = validate_listen(KIND_TRIGGER, {"trigger_address": "5/0/1", "scene_number": 12.0})
    assert errors == {}
    assert data["scene_number"] == 12

    data, errors = validate_listen(KIND_TRIGGER, {"trigger_address": "5/0/1"})
    assert errors == {}
    assert "scene_number" not in data

    for bad in (0, 65, 2.5):
        _, errors = validate_listen(KIND_TRIGGER, {"trigger_address": "5/0/1", "scene_number": bad})
        assert errors == {"scene_number": "invalid_scene"}
