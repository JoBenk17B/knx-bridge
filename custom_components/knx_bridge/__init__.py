"""KNX Bridge: beliebige Home-Assistant-Entitäten per KNX-Gruppenadresse steuern."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .bridge import KnxBridge

type KnxBridgeConfigEntry = ConfigEntry[KnxBridge]


async def async_setup_entry(hass: HomeAssistant, entry: KnxBridgeConfigEntry) -> bool:
    """Bridge starten."""
    bridge = KnxBridge(hass, entry)
    await bridge.async_start()
    entry.runtime_data = bridge
    # Wird auch beim Hinzufügen, Ändern oder Löschen einer Zuordnung aufgerufen
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True


async def _async_update_listener(hass: HomeAssistant, entry: KnxBridgeConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: KnxBridgeConfigEntry) -> bool:
    """Bridge stoppen."""
    await entry.runtime_data.async_stop()
    return True
