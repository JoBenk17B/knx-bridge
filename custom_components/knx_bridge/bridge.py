"""Laufzeitlogik: KNX-Telegramme empfangen, Entitäten schalten, Status zurücksenden."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_ENTITY_ID, STATE_OFF, STATE_ON
from homeassistant.core import (
    CALLBACK_TYPE,
    Event,
    EventStateChangedData,
    HomeAssistant,
    State,
    callback,
)
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.trigger import (
    async_initialize_triggers,
    async_validate_trigger_config,
)

from .const import (
    CONF_BRIGHTNESS_CMD,
    CONF_BRIGHTNESS_STATE,
    CONF_DIM_CMD,
    CONF_INVERT,
    CONF_KIND,
    CONF_KNX_POSITION,
    CONF_LOCK_CMD,
    CONF_LOCK_STATE,
    CONF_POSITION_CMD,
    CONF_POSITION_STATE,
    CONF_SCENE_NUMBER,
    CONF_SETPOINT_CMD,
    CONF_SETPOINT_STATE,
    CONF_STOP_CMD,
    CONF_SWITCH_CMD,
    CONF_SWITCH_MODE,
    CONF_STATUS_ENTITY,
    CONF_SWITCH_STATE,
    CONF_TEMPERATURE_STATE,
    CONF_TILT_CMD,
    CONF_TILT_STATE,
    CONF_TRIGGER_CMD,
    CONF_TRIGGER_ON,
    CONF_UPDOWN_CMD,
    DIM_INTERVAL,
    DIM_MAX_STEPS,
    DIM_MIN_BRIGHTNESS,
    DIM_STEP,
    DOMAIN,
    KIND_CLIMATE,
    KIND_COVER,
    KIND_LIGHT,
    KIND_LOCK,
    KIND_ONOFF,
    KIND_TRIGGER,
    KNX_DOMAIN,
    SUBENTRY_BINDING,
    SWITCH_MODE_TOGGLE,
    TILT_STEP,
    TRIGGER_ON_0,
    TRIGGER_ON_1,
    binding_entities,
    group_kind,
)
from .dpt import (
    decode_bool,
    decode_dim,
    decode_float16,
    decode_percent,
    decode_scene,
    decode_u8,
    encode_percent,
    ha_to_knx_position,
    knx_to_ha_position,
    tilt_step,
)

_LOGGER = logging.getLogger(__name__)

TELEGRAM_WRITE = "GroupValueWrite"
TELEGRAM_READ = "GroupValueRead"
DIRECTION_INCOMING = "Incoming"

# Handler für eingehende Schreib-Telegramme: (payload, dekodierter Wert aus dem ETS-Projekt)
CommandHandler = Callable[[Any, Any], Awaitable[None]]
# Liefert aus den Zuständen aller Entitäten der Zuordnung das zu sendende
# (payload, dpt_type) oder None, wenn nichts Sinnvolles gesendet werden kann.
StatusGetter = Callable[[list[State]], "tuple[Any, str | None] | None"]

UNKNOWN_STATES = ("unavailable", "unknown")
# "on" = offen bei einem Binärsensor/Helfer (Geräteklasse Schloss: an = entriegelt)
LOCK_OPEN_STATES = ("unlocked", "open", STATE_ON)
LOCK_CLOSED_STATES = ("locked", STATE_OFF)


@dataclass(slots=True)
class StatusOutput:
    """Ein Statusausgang: Gruppenadresse + Umrechnung aus den HA-Zuständen."""

    address: str
    getter: StatusGetter


def _as_list(value: Any) -> list[str]:
    if not value:
        return []
    if isinstance(value, str):
        return [value]
    return list(value)


def _number(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _known(states: list[State]) -> list[State]:
    return [s for s in states if s.state not in UNKNOWN_STATES]


def group_on(states: list[State]) -> bool | None:
    """An, solange mindestens eine Entität an ist. None, wenn keine an/aus meldet."""
    values = [s.state for s in states if s.state in (STATE_ON, STATE_OFF)]
    if not values:
        return None
    return STATE_ON in values


def group_locked(states: list[State]) -> bool | None:
    """Verriegelt nur, wenn alle verriegelt sind. Ist eins offen, gilt die Gruppe als offen.

    Solange ein Schloss gerade fährt oder klemmt (und keins offen ist), wird nichts gemeldet.
    """
    known = _known(states)
    if any(s.state in LOCK_OPEN_STATES for s in known):
        return False
    if known and all(s.state in LOCK_CLOSED_STATES for s in known):
        return True
    return None


def _cover_position(state: State) -> float | None:
    position = _number(state.attributes.get("current_position"))
    if position is None:
        # Rollladen ohne Positionsangabe: nur offen/geschlossen bekannt
        position = {"open": 100.0, "closed": 0.0}.get(state.state)
    return position


def group_position(states: list[State]) -> float | None:
    """Position in HA-Zählung (100 = offen) für mehrere Rollläden.

    Offen nur, solange alle offen sind: gemeldet wird der am weitesten geschlossene.
    """
    positions = [p for s in _known(states) if (p := _cover_position(s)) is not None]
    return min(positions) if positions else None


def group_tilt(states: list[State]) -> float | None:
    tilts = [t for s in _known(states) if (t := _number(s.attributes.get("current_tilt_position"))) is not None]
    return min(tilts) if tilts else None


def _mean(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 2) if values else None


class Binding:
    """Eine Zuordnung: eine oder mehrere HA-Entitäten <-> eine Reihe von KNX-Gruppenadressen.

    Mehrere Entitäten werden gemeinsam geschaltet. Die Rückmeldung fasst ihre Zustände
    automatisch zusammen (siehe group_on, group_locked, group_position).
    """

    def __init__(self, hass: HomeAssistant, title: str, data: dict[str, Any]) -> None:
        self.hass = hass
        self.title = title
        self.data = data
        self.entity_ids: list[str] = binding_entities(data)
        # Woher die Rückmeldung kommt: gewählte Entität oder Helfer, sonst die erste Entität
        status_entity = data.get(CONF_STATUS_ENTITY) or (self.entity_ids[0] if self.entity_ids else None)
        self.status_entity_ids: list[str] = [status_entity] if status_entity else []
        self.kind: str | None = data.get(CONF_KIND) or group_kind(self.entity_ids)
        self.commands: dict[str, list[CommandHandler]] = {}
        self.outputs: list[StatusOutput] = []
        self._dim_task: asyncio.Task | None = None
        self._build()

    # ------------------------------------------------------------------ Aufbau

    def _cmd(self, field: str, handler: CommandHandler) -> None:
        for ga in _as_list(self.data.get(field)):
            self.commands.setdefault(ga, []).append(handler)

    def _out(self, field: str, getter: StatusGetter) -> None:
        if ga := self.data.get(field):
            self.outputs.append(StatusOutput(ga, getter))

    def _build(self) -> None:
        kind = self.kind
        if not self.entity_ids:
            _LOGGER.warning("%s: keine Entität ausgewählt", self.title)
            return
        if kind in (KIND_ONOFF, KIND_LIGHT):
            self._cmd(CONF_SWITCH_CMD, self._on_switch)
            self._out(CONF_SWITCH_STATE, self._get_onoff)
        if kind == KIND_LIGHT:
            self._cmd(CONF_BRIGHTNESS_CMD, self._on_brightness)
            self._cmd(CONF_DIM_CMD, self._on_dim)
            self._out(CONF_BRIGHTNESS_STATE, self._get_brightness)
        elif kind == KIND_COVER:
            self._cmd(CONF_UPDOWN_CMD, self._on_updown)
            self._cmd(CONF_STOP_CMD, self._on_stop)
            self._cmd(CONF_POSITION_CMD, self._on_position)
            self._cmd(CONF_TILT_CMD, self._on_tilt)
            self._out(CONF_POSITION_STATE, self._get_position)
            self._out(CONF_TILT_STATE, self._get_tilt)
        elif kind == KIND_LOCK:
            self._cmd(CONF_LOCK_CMD, self._on_lock)
            self._out(CONF_LOCK_STATE, self._get_lock)
        elif kind == KIND_CLIMATE:
            self._cmd(CONF_SETPOINT_CMD, self._on_setpoint)
            self._out(CONF_SETPOINT_STATE, self._get_setpoint)
            self._out(CONF_TEMPERATURE_STATE, self._get_current_temperature)
        elif kind == KIND_TRIGGER:
            self._cmd(CONF_TRIGGER_CMD, self._on_trigger)
        elif kind not in (KIND_ONOFF,):
            _LOGGER.warning("%s: diese Entitäten passen nicht zusammen: %s", self.title, self.entity_ids)

    # ------------------------------------------------------------- Hilfen

    @property
    def _invert(self) -> bool:
        return bool(self.data.get(CONF_INVERT, False))

    @property
    def _knx_position(self) -> bool:
        return bool(self.data.get(CONF_KNX_POSITION, True))

    def states(self) -> list[State]:
        """Aktuelle Zustände aller Entitäten (fehlende werden übersprungen)."""
        return [s for e in self.entity_ids if (s := self.hass.states.get(e)) is not None]

    def status_states(self) -> list[State]:
        """Zustände, aus denen die Rückmeldung gebildet wird."""
        return [s for e in self.status_entity_ids if (s := self.hass.states.get(e)) is not None]

    async def _call(
        self,
        domain: str,
        service: str,
        data: dict[str, Any] | None = None,
        entity_ids: list[str] | None = None,
    ) -> None:
        targets = entity_ids if entity_ids is not None else self.entity_ids
        service_data = {ATTR_ENTITY_ID: targets[0] if len(targets) == 1 else targets, **(data or {})}
        try:
            await self.hass.services.async_call(domain, service, service_data, blocking=True)
        except Exception as err:  # noqa: BLE001 - Fehler nur protokollieren, Bus-Verarbeitung nicht abbrechen
            _LOGGER.warning("%s: %s.%s fehlgeschlagen: %s", self.title, domain, service, err)

    def cancel_tasks(self) -> None:
        if self._dim_task and not self._dim_task.done():
            self._dim_task.cancel()
        self._dim_task = None

    # ------------------------------------------------- Befehle: Ein/Aus, Licht

    async def _on_switch(self, payload: Any, value: Any) -> None:
        on = decode_bool(payload)
        if on is None:
            return
        if self.data.get(CONF_SWITCH_MODE, SWITCH_MODE_TOGGLE) == SWITCH_MODE_TOGGLE:
            # Meldet die Rückmeldung "an", wird alles ausgeschaltet, sonst alles eingeschaltet.
            # So laufen mehrere Geräte nie auseinander.
            on = not group_on(self.status_states())
        elif self._invert:
            on = not on
        await self._call("homeassistant", "turn_on" if on else "turn_off")

    async def _on_brightness(self, payload: Any, value: Any) -> None:
        raw = decode_u8(payload)
        if raw is None:
            return
        self.cancel_tasks()
        if raw == 0:
            await self._call("light", "turn_off")
        else:
            await self._call("light", "turn_on", {"brightness": raw})

    async def _on_dim(self, payload: Any, value: Any) -> None:
        parsed = decode_dim(payload)
        self.cancel_tasks()
        if parsed is None:
            return
        increase, step = parsed
        if step == 0:  # Stopp-Telegramm (Taster losgelassen)
            return
        self._dim_task = self.hass.async_create_background_task(
            self._dim_loop(increase), name=f"{DOMAIN} dim {self.title}"
        )

    def _current_brightness(self) -> int:
        """Hellste eingeschaltete Lampe, 0 wenn alle aus."""
        values = [
            int(s.attributes.get("brightness") or 255) for s in self.states() if s.state == STATE_ON
        ]
        return max(values, default=0)

    async def _dim_loop(self, increase: bool) -> None:
        current = self._current_brightness()
        for _ in range(DIM_MAX_STEPS):
            if increase:
                target = min(255, max(DIM_MIN_BRIGHTNESS, current + DIM_STEP))
            else:
                if current == 0:
                    return
                target = max(DIM_MIN_BRIGHTNESS, current - DIM_STEP)
            if target == current:
                return
            await self._call("light", "turn_on", {"brightness": target})
            current = target
            await asyncio.sleep(DIM_INTERVAL)

    # ------------------------------------------------------ Befehle: Rollladen

    async def _on_updown(self, payload: Any, value: Any) -> None:
        down = decode_bool(payload)  # DPT 1.008: 0 = auf, 1 = ab
        if down is None:
            return
        await self._call("cover", "close_cover" if down else "open_cover")

    async def _on_stop(self, payload: Any, value: Any) -> None:
        """Stopp/Schritt (DPT 1.007/1.010) wie bei KNX-Jalousieaktoren, je Rollladen einzeln.

        Fährt der Behang, wird gestoppt. Steht er und hat Lamellen, wird die Lamelle
        einen Schritt verstellt (0 = auf, 1 = zu). Sonst wird ebenfalls gestoppt.
        """
        close = decode_bool(payload)
        stop: list[str] = []
        steps: dict[int, list[str]] = {}
        for entity_id in self.entity_ids:
            state = self.hass.states.get(entity_id)
            tilt = None if state is None else _number(state.attributes.get("current_tilt_position"))
            if state is None or state.state in ("opening", "closing") or close is None or tilt is None:
                stop.append(entity_id)
                continue
            target = tilt_step(tilt, close, TILT_STEP)
            if target != round(tilt):
                steps.setdefault(target, []).append(entity_id)
        if stop:
            await self._call("cover", "stop_cover", entity_ids=stop)
        for target, entity_ids in steps.items():
            await self._call("cover", "set_cover_tilt_position", {"tilt_position": target}, entity_ids)

    async def _on_position(self, payload: Any, value: Any) -> None:
        percent = decode_percent(payload)
        if percent is None:
            return
        position = round(knx_to_ha_position(percent, self._knx_position))
        await self._call("cover", "set_cover_position", {"position": position})

    async def _on_tilt(self, payload: Any, value: Any) -> None:
        percent = decode_percent(payload)
        if percent is None:
            return
        tilt = round(knx_to_ha_position(percent, self._knx_position))
        await self._call("cover", "set_cover_tilt_position", {"tilt_position": tilt})

    # ------------------------------------------- Befehle: Schloss, Klima, Szene

    async def _on_lock(self, payload: Any, value: Any) -> None:
        lock = decode_bool(payload)
        if lock is None:
            return
        if self._invert:
            lock = not lock
        await self._call("lock", "lock" if lock else "unlock")

    async def _on_setpoint(self, payload: Any, value: Any) -> None:
        temperature = decode_float16(payload)
        if temperature is None:
            return
        await self._call("climate", "set_temperature", {"temperature": temperature})

    async def _on_trigger(self, payload: Any, value: Any) -> None:
        scene_number = _number(self.data.get(CONF_SCENE_NUMBER))
        if scene_number is not None:
            await self._on_scene(payload, int(scene_number))
            return
        bit = decode_bool(payload)
        if bit is None:
            return
        trigger_on = self.data.get(CONF_TRIGGER_ON, TRIGGER_ON_1)
        if (trigger_on == TRIGGER_ON_1 and not bit) or (trigger_on == TRIGGER_ON_0 and bit):
            return
        await self._activate()

    async def _on_scene(self, payload: Any, scene_number: int) -> None:
        """KNX-Szene (DPT 17.001/18.001) empfangen."""
        parsed = decode_scene(payload)
        if parsed is None:
            return
        number, learn = parsed
        if number != scene_number:
            return
        if learn:
            # Speichern/Lernen (Bit 7) wird bewusst nicht umgesetzt: HA-Szenen lassen sich
            # nicht dauerhaft per Dienst überschreiben. Nur protokollieren.
            _LOGGER.debug("%s: Szene %d speichern empfangen, wird ignoriert", self.title, number)
            return
        await self._activate()

    async def _activate(self) -> None:
        by_domain: dict[str, list[str]] = {}
        for entity_id in self.entity_ids:
            by_domain.setdefault(entity_id.split(".", 1)[0], []).append(entity_id)
        for domain, entity_ids in by_domain.items():
            if domain in ("button", "input_button"):
                await self._call(domain, "press", entity_ids=entity_ids)
            else:  # scene, script
                await self._call(domain, "turn_on", entity_ids=entity_ids)

    # ---------------------------------------------------------------- Status

    def _get_onoff(self, states: list[State]) -> tuple[Any, str | None] | None:
        on = group_on(states)
        if on is None:
            return None
        if self._invert:
            on = not on
        return int(on), None

    def _get_brightness(self, states: list[State]) -> tuple[Any, str | None] | None:
        if group_on(states) is None:
            return None
        values = [
            max(1, min(255, int(s.attributes.get("brightness") or 255))) for s in states if s.state == STATE_ON
        ]
        return [max(values, default=0)], None

    def _get_position(self, states: list[State]) -> tuple[Any, str | None] | None:
        position = group_position(states)
        if position is None:
            return None
        return encode_percent(ha_to_knx_position(position, self._knx_position)), None

    def _get_tilt(self, states: list[State]) -> tuple[Any, str | None] | None:
        tilt = group_tilt(states)
        if tilt is None:
            return None
        return encode_percent(ha_to_knx_position(tilt, self._knx_position)), None

    def _get_lock(self, states: list[State]) -> tuple[Any, str | None] | None:
        locked = group_locked(states)
        if locked is None:
            return None
        if self._invert:
            locked = not locked
        return int(locked), None

    def _get_setpoint(self, states: list[State]) -> tuple[Any, str | None] | None:
        temperature = _mean([t for s in states if (t := _number(s.attributes.get("temperature"))) is not None])
        return None if temperature is None else (temperature, "temperature")

    def _get_current_temperature(self, states: list[State]) -> tuple[Any, str | None] | None:
        temperature = _mean(
            [t for s in states if (t := _number(s.attributes.get("current_temperature"))) is not None]
        )
        return None if temperature is None else (temperature, "temperature")


class KnxBridge:
    """Verwaltet alle Zuordnungen eines Config Entrys."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self.bindings: list[Binding] = []
        for sub in entry.subentries.values():
            if sub.subentry_type != SUBENTRY_BINDING:
                continue
            self.bindings.append(Binding(hass, sub.title, dict(sub.data)))
        self._cmd_map: dict[str, list[CommandHandler]] = {}
        self._out_map: dict[str, list[tuple[Binding, StatusOutput]]] = {}
        self._by_entity: dict[str, list[Binding]] = {}
        self._last_sent: dict[str, tuple[Any, str | None]] = {}
        self._unsubs: list[CALLBACK_TYPE] = []
        self._event_addresses: list[str] = []

        for binding in self.bindings:
            for ga, handlers in binding.commands.items():
                self._cmd_map.setdefault(ga, []).extend(handlers)
            for output in binding.outputs:
                self._out_map.setdefault(output.address, []).append((binding, output))
            if binding.outputs:
                for entity_id in binding.status_entity_ids:
                    self._by_entity.setdefault(entity_id, []).append(binding)

    # ----------------------------------------------------------- Start/Stop

    async def async_start(self) -> None:
        await self._async_subscribe()
        if self._by_entity:
            self._unsubs.append(
                async_track_state_change_event(
                    self.hass, list(self._by_entity), self._async_state_changed
                )
            )
        if self._out_map:
            self._unsubs.append(async_at_started(self.hass, self._async_send_all))
        _LOGGER.debug(
            "KNX Bridge gestartet: %d Zuordnungen, %d Eingänge, %d Statusausgänge",
            len(self.bindings),
            len(self._cmd_map),
            len(self._out_map),
        )

    async def async_stop(self) -> None:
        for binding in self.bindings:
            binding.cancel_tasks()
        while self._unsubs:
            self._unsubs.pop()()
        if self._event_addresses and self.hass.services.has_service(KNX_DOMAIN, "event_register"):
            try:
                await self.hass.services.async_call(
                    KNX_DOMAIN,
                    "event_register",
                    {"address": self._event_addresses, "remove": True},
                    blocking=True,
                )
            except Exception:  # noqa: BLE001
                _LOGGER.debug("Abmelden der knx_event-Adressen fehlgeschlagen", exc_info=True)
        self._event_addresses = []

    # ------------------------------------------------------------ Empfangen

    async def _async_subscribe(self) -> None:
        addresses = sorted(set(self._cmd_map) | set(self._out_map))
        if not addresses:
            return
        options = {
            "destination": addresses,
            "group_value_write": True,
            "group_value_read": True,
            "group_value_response": False,
            "incoming": True,
            "outgoing": False,
        }
        # Bevorzugt: offizieller knx.telegram-Trigger (wie in Automationen).
        # Zwei Schreibweisen, weil sich das Trigger-Format zwischen HA-Versionen geändert hat.
        candidates = (
            {"platform": "knx.telegram", **options},
            {"platform": "knx.telegram", "options": options},
        )
        for conf in candidates:
            try:
                validated = await async_validate_trigger_config(self.hass, [conf])
                unsub = await async_initialize_triggers(
                    self.hass,
                    validated,
                    self._async_trigger_action,
                    DOMAIN,
                    self.entry.title,
                    _LOGGER.log,
                )
            except Exception:  # noqa: BLE001
                _LOGGER.debug("knx.telegram-Trigger mit %s nicht möglich", conf, exc_info=True)
                continue
            if unsub is not None:
                self._unsubs.append(unsub)
                _LOGGER.debug("Empfange über knx.telegram-Trigger: %s", addresses)
                return

        # Rückfall: knx_event (Adressen werden zur Laufzeit registriert)
        _LOGGER.warning("knx.telegram-Trigger nicht verfügbar, nutze knx_event als Rückfallebene")
        try:
            await self.hass.services.async_call(
                KNX_DOMAIN, "event_register", {"address": addresses}, blocking=True
            )
        except Exception:  # noqa: BLE001
            _LOGGER.exception("Konnte keine KNX-Telegramme abonnieren")
            return
        self._event_addresses = addresses
        self._unsubs.append(self.hass.bus.async_listen("knx_event", self._async_knx_event))

    async def _async_trigger_action(self, *args: Any, **kwargs: Any) -> None:
        run_variables = next(
            (a for a in args if isinstance(a, dict) and "trigger" in a),
            kwargs.get("run_variables") or {},
        )
        trigger = run_variables.get("trigger") or {}
        await self._async_handle(
            trigger.get("destination"),
            trigger.get("telegramtype"),
            trigger.get("direction"),
            trigger.get("payload"),
            trigger.get("value"),
        )

    async def _async_knx_event(self, event: Event) -> None:
        data = event.data
        await self._async_handle(
            data.get("destination"),
            data.get("telegramtype"),
            data.get("direction"),
            data.get("data"),
            data.get("value"),
        )

    async def _async_handle(
        self,
        destination: str | None,
        telegramtype: str | None,
        direction: str | None,
        payload: Any,
        value: Any,
    ) -> None:
        if not destination or (direction and direction != DIRECTION_INCOMING):
            return

        if telegramtype == TELEGRAM_WRITE:
            # Jemand anderes hat auf eine Status-GA geschrieben -> beim nächsten Mal sicher neu senden
            if destination in self._out_map:
                self._last_sent.pop(destination, None)
            handlers = self._cmd_map.get(destination)
            if handlers:
                await asyncio.gather(*(h(payload, value) for h in handlers))

        elif telegramtype == TELEGRAM_READ:
            for binding, output in self._out_map.get(destination, []):
                if await self._async_send_output(output, binding.status_states(), response=True):
                    return

    # --------------------------------------------------------------- Senden

    @callback
    def _async_state_changed(self, event: Event[EventStateChangedData]) -> None:
        if event.data["new_state"] is None:
            return
        for binding in self._by_entity.get(event.data["entity_id"], []):
            self.hass.async_create_task(self._async_send_outputs(binding))

    async def _async_send_outputs(self, binding: Binding) -> None:
        states = binding.status_states()
        for output in binding.outputs:
            await self._async_send_output(output, states, response=False)

    async def _async_send_all(self, _hass: HomeAssistant | None = None) -> None:
        for binding in self.bindings:
            if binding.outputs:
                await self._async_send_outputs(binding)

    async def _async_send_output(self, output: StatusOutput, states: list[State], response: bool) -> bool:
        if not states:
            return False
        result = output.getter(states)
        if result is None:
            return False
        if not response and self._last_sent.get(output.address) == result:
            return True
        payload, dpt_type = result
        service_data: dict[str, Any] = {
            "address": output.address,
            "payload": payload,
            "response": response,
        }
        if dpt_type:
            service_data["type"] = dpt_type
        try:
            await self.hass.services.async_call(KNX_DOMAIN, "send", service_data, blocking=True)
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Senden an %s fehlgeschlagen: %s", output.address, err)
            return False
        self._last_sent[output.address] = result
        return True
