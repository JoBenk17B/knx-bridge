"""Mehrere Entitäten in einer Zuordnung: gemeinsam schalten, Rückmeldung automatisch zusammenfassen."""

from __future__ import annotations

from homeassistant.core import HomeAssistant

from custom_components.knx_bridge.const import group_kind

from .conftest import calls_recorder, make_entry
from .helpers import telegram


async def _setup(hass: HomeAssistant, data: dict) -> None:
    entry = make_entry(data)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


def _sent(knx_sent, address: str) -> list:
    return [s["payload"] for s in knx_sent if s["address"] == address]


async def _set(hass: HomeAssistant, entity_id: str, state: str, attributes: dict | None = None) -> None:
    hass.states.async_set(entity_id, state, attributes)
    await hass.async_block_till_done()


def test_group_kind() -> None:
    assert group_kind(["light.a", "light.b"]) == "light"
    assert group_kind(["light.a", "switch.b", "fan.c"]) == "onoff"
    assert group_kind(["lock.a", "lock.b"]) == "lock"
    assert group_kind(["cover.a"]) == "cover"
    assert group_kind(["scene.a", "script.b"]) == "trigger"
    assert group_kind(["light.a", "cover.b"]) is None
    assert group_kind(["lock.a", "switch.b"]) is None
    assert group_kind(["media_player.tv"]) is None
    assert group_kind([]) is None


async def test_locks_status_from_helper(hass: HomeAssistant, knx_sent) -> None:
    """Zwei Schlösser, Rückmeldung von einem Helfer (Binärsensor: an = offen)."""
    lock = calls_recorder(hass, "lock", "lock", "unlock")
    hass.states.async_set("lock.haustuer", "locked")
    hass.states.async_set("lock.garage", "unlocked")
    hass.states.async_set("binary_sensor.tueren_offen", "on")
    await _setup(
        hass,
        {
            "kind": "lock",
            "entity_ids": ["lock.haustuer", "lock.garage"],
            "entity_id": "lock.haustuer",
            "status_entity_id": "binary_sensor.tueren_offen",
            "lock_address": ["4/0/1"],
            "lock_state_address": "4/0/2",
        },
    )
    assert _sent(knx_sent, "4/0/2") == [0]  # Helfer: offen
    await _set(hass, "lock.garage", "locked")  # Schlösser selbst melden nichts
    assert _sent(knx_sent, "4/0/2") == [0]
    await _set(hass, "binary_sensor.tueren_offen", "off")
    assert _sent(knx_sent, "4/0/2") == [0, 1]

    await telegram(hass, "4/0/1", 1)
    assert [(c.service, c.data["entity_id"]) for c in lock] == [
        ("lock", ["lock.haustuer", "lock.garage"])
    ]


async def test_status_from_chosen_light(hass: HomeAssistant, knx_sent) -> None:
    hass.states.async_set("light.flur", "on", {"brightness": 100})
    hass.states.async_set("light.kueche", "on", {"brightness": 200})
    await _setup(
        hass,
        {
            "kind": "light",
            "entity_ids": ["light.flur", "light.kueche"],
            "status_entity_id": "light.kueche",
            "switch_address": ["1/0/1"],
            "switch_state_address": "1/0/2",
            "brightness_state_address": "1/0/3",
        },
    )
    assert _sent(knx_sent, "1/0/2") == [1]
    assert _sent(knx_sent, "1/0/3") == [[200]]
    await _set(hass, "light.flur", "off")  # nicht die Rückmelde-Entität
    assert _sent(knx_sent, "1/0/2") == [1]
    await _set(hass, "light.kueche", "off")
    assert _sent(knx_sent, "1/0/2") == [1, 0]
    assert _sent(knx_sent, "1/0/3") == [[200], [0]]


async def test_status_defaults_to_first_entity(hass: HomeAssistant, knx_sent) -> None:
    """Ohne gewählte Rückmeldung meldet das erste Gerät zurück."""
    hass.states.async_set("cover.links", "open", {"current_position": 100})
    hass.states.async_set("cover.rechts", "open", {"current_position": 40})
    await _setup(
        hass,
        {
            "kind": "cover",
            "entity_ids": ["cover.links", "cover.rechts"],
            "updown_address": ["2/0/1"],
            "position_state_address": "2/0/3",
        },
    )
    assert _sent(knx_sent, "2/0/3") == [[0]]  # links offen (KNX 0 % = offen)
    await _set(hass, "cover.rechts", "closed", {"current_position": 0})
    assert _sent(knx_sent, "2/0/3") == [[0]]


async def test_toggle_group_switches_all_together(hass: HomeAssistant, knx_sent) -> None:
    calls = calls_recorder(hass, "homeassistant", "turn_on", "turn_off")
    hass.states.async_set("light.flur", "on")
    hass.states.async_set("switch.radio", "off")
    await _setup(
        hass,
        {
            "kind": "onoff",
            "entity_ids": ["light.flur", "switch.radio"],
            "switch_address": ["1/0/1"],
            "switch_mode": "toggle",
        },
    )
    await telegram(hass, "1/0/1", 1)  # eins ist an -> alles aus
    assert calls[-1].service == "turn_off"
    assert calls[-1].data["entity_id"] == ["light.flur", "switch.radio"]
    await _set(hass, "light.flur", "off")
    await telegram(hass, "1/0/1", 1)  # alles aus -> alles an
    assert calls[-1].service == "turn_on"


async def test_cover_group_commands(hass: HomeAssistant, knx_sent) -> None:
    cover = calls_recorder(hass, "cover", "open_cover", "close_cover", "stop_cover", "set_cover_tilt_position")
    hass.states.async_set("cover.links", "open", {"current_position": 100})
    hass.states.async_set("cover.rechts", "open", {"current_position": 100, "current_tilt_position": 50})
    await _setup(
        hass,
        {
            "kind": "cover",
            "entity_ids": ["cover.links", "cover.rechts"],
            "updown_address": ["2/0/1"],
            "stop_address": ["2/0/2"],
        },
    )
    await telegram(hass, "2/0/1", 0)
    assert (cover[-1].service, cover[-1].data["entity_id"]) == ("open_cover", ["cover.links", "cover.rechts"])

    # Stopp/Schritt: links ohne Lamelle -> Stopp, rechts im Stand -> Lamelle
    cover.clear()
    await telegram(hass, "2/0/2", 1)
    assert [(c.service, c.data["entity_id"]) for c in cover] == [
        ("stop_cover", "cover.links"),
        ("set_cover_tilt_position", "cover.rechts"),
    ]


async def test_triggers_of_different_domains(hass: HomeAssistant, knx_sent) -> None:
    scene = calls_recorder(hass, "scene", "turn_on")
    button = calls_recorder(hass, "button", "press")
    await _setup(
        hass,
        {
            "kind": "trigger",
            "entity_ids": ["scene.abend", "button.klingel"],
            "trigger_address": ["5/0/1"],
            "trigger_on": "1",
        },
    )
    await telegram(hass, "5/0/1", 1)
    assert [c.data["entity_id"] for c in scene] == ["scene.abend"]
    assert [c.data["entity_id"] for c in button] == ["button.klingel"]


async def test_read_request_answered_for_group(hass: HomeAssistant, knx_sent) -> None:
    hass.states.async_set("light.flur", "off")
    hass.states.async_set("light.kueche", "on")
    await _setup(
        hass,
        {"kind": "light", "entity_ids": ["light.flur", "light.kueche"], "status_entity_id": "light.kueche",
         "switch_address": ["1/0/1"], "switch_state_address": "1/0/2"},
    )
    knx_sent.clear()
    await telegram(hass, "1/0/2", None, "GroupValueRead")
    assert knx_sent == [{"address": "1/0/2", "payload": 1, "response": True}]
