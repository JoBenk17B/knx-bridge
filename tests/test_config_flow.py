"""Config Flow: Formulare lassen sich anzeigen und speichern."""

from __future__ import annotations

import voluptuous_serialize

from homeassistant.config_entries import SOURCE_USER
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import config_validation as cv, entity_registry as er

from .conftest import make_entry


def _serializable(result) -> None:
    """Wie das Frontend: Schema muss sich serialisieren lassen."""
    voluptuous_serialize.convert(result["data_schema"], custom_serializer=cv.custom_serializer)


async def _entry(hass: HomeAssistant, knx_sent, *bindings):
    entry = make_entry(*bindings)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def _start(hass: HomeAssistant, entry):
    return await hass.config_entries.subentries.async_init(
        (entry.entry_id, "binding"), context={"source": SOURCE_USER}
    )


async def test_add_starts_with_device_selection(hass: HomeAssistant, knx_sent) -> None:
    """Kein Menü mehr: direkt Geräte wählen (mehrere möglich)."""
    entry = await _entry(hass, knx_sent)
    result = await _start(hass, entry)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "listen"
    _serializable(result)


async def test_create_group_of_locks(hass: HomeAssistant, knx_sent) -> None:
    hass.states.async_set("lock.haustuer", "locked", {"friendly_name": "Haustür"})
    hass.states.async_set("lock.garage", "locked", {"friendly_name": "Garage"})
    # Nur Helfer zählen: Template-Binärsensor ja, normaler Sensor eines Geräts nein
    registry = er.async_get(hass)
    registry.async_get_or_create("binary_sensor", "template", "tueren", suggested_object_id="tueren_offen")
    registry.async_get_or_create("binary_sensor", "zwave", "kontakt", suggested_object_id="fensterkontakt")
    hass.states.async_set("binary_sensor.tueren_offen", "off", {"friendly_name": "Türen offen"})
    hass.states.async_set("binary_sensor.fensterkontakt", "off", {"friendly_name": "Fensterkontakt"})
    hass.states.async_set("light.flur", "off", {"friendly_name": "Flur"})  # passt nicht zu Schlössern
    entry = await _entry(hass, knx_sent)
    result = await _start(hass, entry)
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"name": "Alle Türen", "entity_ids": ["lock.haustuer", "lock.garage"]}
    )
    assert result["step_id"] == "listen_addresses"
    assert result["description_placeholders"] == {"entity": "Alle Türen"}
    _serializable(result)
    fields = [str(k) for k in result["data_schema"].schema]
    assert fields[:2] == ["status_source", "status_helper"]
    selector = result["data_schema"].schema[next(k for k in result["data_schema"].schema if str(k) == "status_source")]
    assert [o["value"] for o in selector.config["options"]] == ["lock.haustuer", "lock.garage", "helper"]
    helper = result["data_schema"].schema[next(k for k in result["data_schema"].schema if str(k) == "status_helper")]
    # Auswahlliste wie "Rückmeldung von", nur passende Entitäten, nicht die gesteuerten Schlösser
    assert [o["value"] for o in helper.config["options"]] == ["binary_sensor.tueren_offen"]

    # Helfer gewählt, aber keiner angegeben -> Fehler
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"status_source": "helper", "lock_address": "4/0/1", "lock_state_address": "4/0/2"}
    )
    assert result["errors"] == {"status_helper": "helper_required"}
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {
            "status_source": "helper",
            "status_helper": "binary_sensor.tueren_offen",
            "lock_address": "4/0/1",
            "lock_state_address": "4/0/2",
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    sub = next(iter(entry.subentries.values()))
    assert sub.data["status_entity_id"] == "binary_sensor.tueren_offen"
    assert sub.title == "Alle Türen ← 4/0/1"
    assert sub.data["kind"] == "lock"
    assert sub.data["entity_ids"] == ["lock.haustuer", "lock.garage"]
    assert sub.data["entity_id"] == "lock.haustuer"
    assert sub.data["name"] == "Alle Türen"


async def test_title_without_name(hass: HomeAssistant, knx_sent) -> None:
    hass.states.async_set("light.flur", "off", {"friendly_name": "Flur"})
    hass.states.async_set("switch.radio", "off", {"friendly_name": "Radio"})
    entry = await _entry(hass, knx_sent)
    result = await _start(hass, entry)
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"entity_ids": ["light.flur", "switch.radio"]}
    )
    # Licht + Schalter -> Ein/Aus (keine Helligkeitsfelder)
    fields = {str(k) for k in result["data_schema"].schema}
    assert "switch_address" in fields and "brightness_address" not in fields
    result = await hass.config_entries.subentries.async_configure(result["flow_id"], {"switch_address": "1/0/1"})
    sub = next(iter(entry.subentries.values()))
    assert sub.data["status_entity_id"] == "light.flur"  # Standard: erstes Gerät
    assert sub.title == "Flur, Radio ← 1/0/1"
    assert sub.data["kind"] == "onoff"
    assert "name" not in sub.data


async def test_mixed_kinds_rejected(hass: HomeAssistant, knx_sent) -> None:
    entry = await _entry(hass, knx_sent)
    result = await _start(hass, entry)
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"entity_ids": ["light.flur", "cover.kueche"]}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"entity_ids": "mixed_kinds"}


async def test_reconfigure_old_single_entity(hass: HomeAssistant, knx_sent) -> None:
    """Zuordnungen mit nur entity_id lassen sich bearbeiten und um Geräte erweitern."""
    entry = await _entry(
        hass,
        knx_sent,
        {"entity_id": "light.flur", "kind": "light", "switch_address": ["1/0/1"], "switch_mode": "toggle"},
    )
    sub_id = next(iter(entry.subentries))
    result = await entry.start_subentry_reconfigure_flow(hass, sub_id)
    assert result["step_id"] == "listen"
    schema = result["data_schema"].schema
    key = next(k for k in schema if str(k) == "entity_ids")
    assert key.description == {"suggested_value": ["light.flur"]}
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"entity_ids": ["light.flur", "light.kueche"]}
    )
    assert result["step_id"] == "listen_addresses"
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"switch_address": "1/0/1", "switch_mode": "toggle"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert entry.subentries[sub_id].data["entity_ids"] == ["light.flur", "light.kueche"]

    # Erneut bearbeiten: Dropdown zeigt die gespeicherte Rückmeldung
    result = await entry.start_subentry_reconfigure_flow(hass, sub_id)
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"entity_ids": ["light.flur", "light.kueche"]}
    )
    schema = result["data_schema"].schema
    key = next(k for k in schema if str(k) == "status_source")
    assert key.default() == "light.flur"
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"status_source": "light.kueche", "switch_address": "1/0/1"}
    )
    assert entry.subentries[sub_id].data["status_entity_id"] == "light.kueche"


async def test_single_entity_has_no_status_choice(hass: HomeAssistant, knx_sent) -> None:
    entry = await _entry(hass, knx_sent)
    result = await _start(hass, entry)
    result = await hass.config_entries.subentries.async_configure(result["flow_id"], {"entity_ids": ["light.flur"]})
    assert "status_source" not in [str(k) for k in result["data_schema"].schema]


async def test_trigger_form_with_scene(hass: HomeAssistant, knx_sent) -> None:
    hass.states.async_set("scene.abend", "unknown")
    entry = await _entry(hass, knx_sent)
    result = await _start(hass, entry)
    result = await hass.config_entries.subentries.async_configure(result["flow_id"], {"entity_ids": ["scene.abend"]})
    assert result["step_id"] == "listen_addresses"
    _serializable(result)
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"trigger_address": "5/0/1", "trigger_on": "1", "scene_number": 7}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert next(iter(entry.subentries.values())).data["scene_number"] == 7

