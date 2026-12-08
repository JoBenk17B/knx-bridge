"""Config Flow für KNX Bridge.

Der Haupteintrag ist nur ein Container. Jede Zuordnung ist ein eigener Untereintrag
(Subentry): KNX-Telegramme steuern eine oder mehrere Entitäten (mit optionaler Rückmeldung).
Bei mehreren Entitäten wird die Art (Licht, Rollladen, Schloss ...) automatisch erkannt.
"""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    SOURCE_RECONFIGURE,
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentryFlow,
    SubentryFlowResult,
)
from homeassistant.core import callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.selector import (
    BooleanSelector,
    EntitySelector,
    EntitySelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectSelector,
    SelectOptionDict,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
)

from .const import (
    CONF_BRIGHTNESS_CMD,
    CONF_BRIGHTNESS_STATE,
    CONF_DIM_CMD,
    CONF_ENTITIES,
    CONF_ENTITY,
    CONF_INVERT,
    CONF_KIND,
    CONF_KNX_POSITION,
    CONF_LOCK_CMD,
    CONF_NAME,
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
    DOMAIN,
    KIND_CLIMATE,
    KIND_COVER,
    KIND_LIGHT,
    KIND_LOCK,
    KIND_ONOFF,
    KIND_TRIGGER,
    LISTEN_DOMAINS,
    SCENE_MAX,
    SCENE_MIN,
    SUBENTRY_BINDING,
    SWITCH_MODE_TOGGLE,
    SWITCH_MODE_VALUE,
    TRIGGER_ON_0,
    TRIGGER_ON_1,
    TRIGGER_ON_ANY,
    binding_entities,
    group_kind,
)
from .dpt import parse_ga_list, parse_single_ga

STEP_LISTEN = "listen"

# Formularfelder "Rückmeldung von" (nur bei mehreren Entitäten)
F_STATUS_SOURCE = "status_source"
F_STATUS_HELPER = "status_helper"
STATUS_HELPER = "helper"
# Nur echte Helfer (Einstellungen → Geräte & Dienste → Helfer), erkannt an der
# Integration, die die Entität angelegt hat
HELPER_PLATFORMS: frozenset[str] = frozenset(
    {"group", "template", "input_boolean", "switch_as_x", "threshold", "min_max", "derivative"}
)
# Welche Entitäts-Arten als Helfer für die Rückmeldung angeboten werden (je Art)
_SWITCH_HELPER_DOMAINS = ("light", "switch", "fan", "input_boolean", "binary_sensor")
STATUS_HELPER_DOMAINS: dict[str, tuple[str, ...]] = {
    KIND_ONOFF: _SWITCH_HELPER_DOMAINS,
    KIND_LIGHT: _SWITCH_HELPER_DOMAINS,
    KIND_LOCK: ("lock", "binary_sensor", "input_boolean"),
    KIND_COVER: ("cover",),
    KIND_CLIMATE: ("climate",),
}
STATUS_HELPER_LABELS = {
    "de": "Helfer (unten wählen)",
    "en": "Helper (select below)",
}

# ---------------------------------------------------------------------------
# "Auf KNX hören": Felder je Entitätstyp
# ---------------------------------------------------------------------------

F_CMD = "cmd"  # eine oder mehrere GAs (Eingang)
F_STATE = "state"  # genau eine GA (Rückmeldung)
F_BOOL = "bool"
F_BOOL_TRUE = "bool_true"
F_MODE = "mode"
F_TRIGGER_ON = "trigger_on"
F_SCENE = "scene"  # KNX-Szenennummer 1..64, optional

_ONOFF_FIELDS: list[tuple[str, str]] = [
    (CONF_SWITCH_CMD, F_CMD),
    (CONF_SWITCH_MODE, F_MODE),
    (CONF_SWITCH_STATE, F_STATE),
    (CONF_INVERT, F_BOOL),
]

FIELDS_BY_KIND: dict[str, list[tuple[str, str]]] = {
    KIND_ONOFF: _ONOFF_FIELDS,
    KIND_LIGHT: [
        *_ONOFF_FIELDS[:3],
        (CONF_BRIGHTNESS_CMD, F_CMD),
        (CONF_BRIGHTNESS_STATE, F_STATE),
        (CONF_DIM_CMD, F_CMD),
        (CONF_INVERT, F_BOOL),
    ],
    KIND_COVER: [
        (CONF_UPDOWN_CMD, F_CMD),
        (CONF_STOP_CMD, F_CMD),
        (CONF_POSITION_CMD, F_CMD),
        (CONF_POSITION_STATE, F_STATE),
        (CONF_TILT_CMD, F_CMD),
        (CONF_TILT_STATE, F_STATE),
        (CONF_KNX_POSITION, F_BOOL_TRUE),
    ],
    KIND_LOCK: [
        (CONF_LOCK_CMD, F_CMD),
        (CONF_LOCK_STATE, F_STATE),
        (CONF_INVERT, F_BOOL),
    ],
    KIND_CLIMATE: [
        (CONF_SETPOINT_CMD, F_CMD),
        (CONF_SETPOINT_STATE, F_STATE),
        (CONF_TEMPERATURE_STATE, F_STATE),
    ],
    KIND_TRIGGER: [
        (CONF_TRIGGER_CMD, F_CMD),
        (CONF_TRIGGER_ON, F_TRIGGER_ON),
        (CONF_SCENE_NUMBER, F_SCENE),
    ],
}


def _text_default(value: Any) -> str | None:
    if isinstance(value, list):
        return ", ".join(value)
    return value


def _build_listen_schema(kind: str, defaults: dict[str, Any]) -> vol.Schema:
    schema: dict[Any, Any] = {}
    for field, ftype in FIELDS_BY_KIND[kind]:
        if ftype in (F_CMD, F_STATE):
            key = vol.Optional(field, description={"suggested_value": _text_default(defaults.get(field))})
            schema[key] = TextSelector()
        elif ftype == F_BOOL:
            schema[vol.Optional(field, default=bool(defaults.get(field, False)))] = BooleanSelector()
        elif ftype == F_BOOL_TRUE:
            schema[vol.Optional(field, default=bool(defaults.get(field, True)))] = BooleanSelector()
        elif ftype == F_MODE:
            schema[vol.Optional(field, default=defaults.get(field, SWITCH_MODE_TOGGLE))] = SelectSelector(
                SelectSelectorConfig(
                    options=[SWITCH_MODE_TOGGLE, SWITCH_MODE_VALUE],
                    translation_key="switch_mode",
                    mode=SelectSelectorMode.LIST,
                )
            )
        elif ftype == F_TRIGGER_ON:
            schema[vol.Optional(field, default=defaults.get(field, TRIGGER_ON_1))] = SelectSelector(
                SelectSelectorConfig(
                    options=[TRIGGER_ON_1, TRIGGER_ON_0, TRIGGER_ON_ANY],
                    translation_key="trigger_on",
                    mode=SelectSelectorMode.LIST,
                )
            )
        elif ftype == F_SCENE:
            key = vol.Optional(field, description={"suggested_value": defaults.get(field)})
            schema[key] = NumberSelector(
                NumberSelectorConfig(min=SCENE_MIN, max=SCENE_MAX, step=1, mode=NumberSelectorMode.BOX)
            )
    return vol.Schema(schema)


def validate_entities(entity_ids: Any) -> tuple[list[str], str | None, str | None]:
    """Gewählte Entitäten prüfen. Gibt (Entitäten, Art, Fehler) zurück."""
    if isinstance(entity_ids, str):
        entity_ids = [entity_ids]
    entities = list(dict.fromkeys(entity_ids or []))
    if not entities:
        return entities, None, "entity_required"
    if any(e.split(".", 1)[0] not in LISTEN_DOMAINS for e in entities):
        return entities, None, "unsupported_domain"
    kind = group_kind(entities)
    if kind is None:
        return entities, None, "mixed_kinds"
    return entities, kind, None


def validate_status(
    entity_ids: list[str], user_input: dict[str, Any]
) -> tuple[str | None, dict[str, str]]:
    """Auswahl "Rückmeldung von" prüfen. Gibt (Rückmelde-Entität, errors) zurück."""
    source = user_input.get(F_STATUS_SOURCE) or entity_ids[0]
    if source == STATUS_HELPER:
        helper = user_input.get(F_STATUS_HELPER)
        if not helper:
            return None, {F_STATUS_HELPER: "helper_required"}
        return helper, {}
    if source in entity_ids:
        return source, {}
    return None, {F_STATUS_SOURCE: "invalid_status_source"}


def has_status_fields(kind: str) -> bool:
    return any(ftype == F_STATE for _field, ftype in FIELDS_BY_KIND[kind])


def validate_listen(kind: str, user_input: dict[str, Any]) -> tuple[dict[str, Any], dict[str, str]]:
    """Eingaben für "Auf KNX hören" prüfen. Gibt (data, errors) zurück."""
    data: dict[str, Any] = {}
    errors: dict[str, str] = {}
    has_input = False
    for field, ftype in FIELDS_BY_KIND[kind]:
        raw = user_input.get(field)
        if ftype == F_CMD:
            try:
                gas = parse_ga_list(raw)
            except ValueError:
                errors[field] = "invalid_ga"
                continue
            if gas:
                data[field] = gas
                has_input = True
        elif ftype == F_STATE:
            try:
                ga = parse_single_ga(raw)
            except ValueError:
                errors[field] = "invalid_single_ga"
                continue
            if ga:
                data[field] = ga
        elif ftype == F_SCENE:
            if raw is None or raw == "":
                continue
            try:
                number = float(raw)
            except (TypeError, ValueError):
                errors[field] = "invalid_scene"
                continue
            if not number.is_integer() or not SCENE_MIN <= number <= SCENE_MAX:
                errors[field] = "invalid_scene"
                continue
            data[field] = int(number)
        elif raw is not None:
            data[field] = raw
    if not errors and not has_input:
        errors["base"] = "no_input_address"
    return data, errors


# ---------------------------------------------------------------------------
# Flows
# ---------------------------------------------------------------------------


class KnxBridgeConfigFlow(ConfigFlow, domain=DOMAIN):
    """Haupteintrag anlegen (nur einmal)."""

    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()
        if user_input is not None:
            return self.async_create_entry(title="KNX Bridge", data={})
        return self.async_show_form(step_id="user")

    @classmethod
    @callback
    def async_get_supported_subentry_types(
        cls, config_entry: ConfigEntry
    ) -> dict[str, type[ConfigSubentryFlow]]:
        return {SUBENTRY_BINDING: BindingSubentryFlow}


class BindingSubentryFlow(ConfigSubentryFlow):
    """Eine Zuordnung hinzufügen oder bearbeiten."""

    def __init__(self) -> None:
        super().__init__()
        self._entity_ids: list[str] = []
        self._kind: str | None = None
        self._name: str = ""
        self._defaults: dict[str, Any] = {}

    # -------------------------------------------------------------- Einstieg

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        return await self.async_step_listen()

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        self._defaults = dict(self._get_reconfigure_subentry().data)
        return await self.async_step_listen()

    # ------------------------------------------------------- Auf KNX hören

    async def async_step_listen(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        errors: dict[str, str] = {}
        defaults = {
            CONF_NAME: self._defaults.get(CONF_NAME),
            CONF_ENTITIES: binding_entities(self._defaults) or None,
        }
        if user_input is not None:
            entities, kind, error = validate_entities(user_input.get(CONF_ENTITIES))
            if error:
                errors[CONF_ENTITIES] = error
                defaults = user_input
            else:
                assert kind is not None
                self._entity_ids = entities
                self._kind = kind
                self._name = str(user_input.get(CONF_NAME) or "").strip()
                return await self.async_step_listen_addresses()

        schema = vol.Schema(
            {
                vol.Optional(
                    CONF_NAME, description={"suggested_value": defaults.get(CONF_NAME)}
                ): TextSelector(),
                vol.Required(
                    CONF_ENTITIES, description={"suggested_value": defaults.get(CONF_ENTITIES)}
                ): EntitySelector(EntitySelectorConfig(domain=LISTEN_DOMAINS, multiple=True)),
            }
        )
        return self.async_show_form(step_id=STEP_LISTEN, data_schema=schema, errors=errors)

    async def async_step_listen_addresses(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        assert self._kind is not None
        kind = self._kind
        errors: dict[str, str] = {}

        with_status = self._with_status_choice()
        if user_input is not None:
            data, errors = validate_listen(kind, user_input)
            status_entity: str | None = None
            if with_status:
                status_entity, status_errors = validate_status(self._entity_ids, user_input)
                errors.update(status_errors)
            if not errors:
                if status_entity:
                    data[CONF_STATUS_ENTITY] = status_entity
                data[CONF_ENTITIES] = self._entity_ids
                data[CONF_ENTITY] = self._entity_ids[0]
                data[CONF_KIND] = kind
                if self._name:
                    data[CONF_NAME] = self._name
                return self._finish(data, self._listen_title(data))
            defaults = user_input
        elif self._defaults.get(CONF_KIND) == kind:
            defaults = self._status_defaults(self._defaults)
        else:
            defaults = {}

        schema = _build_listen_schema(kind, defaults)
        if with_status:
            schema = vol.Schema({**self._status_schema(defaults), **schema.schema})
        return self.async_show_form(
            step_id="listen_addresses",
            data_schema=schema,
            errors=errors,
            description_placeholders={"entity": self._display_name()},
        )

    # ------------------------------------------------- Rückmeldung von ...

    def _with_status_choice(self) -> bool:
        """Bei einer Entität ist klar, wer zurückmeldet. Bei mehreren fragen wir."""
        assert self._kind is not None
        return len(self._entity_ids) > 1 and has_status_fields(self._kind)

    def _status_defaults(self, stored: dict[str, Any]) -> dict[str, Any]:
        """Gespeicherte Zuordnung -> Vorbelegung des Formulars."""
        defaults = dict(stored)
        status = stored.get(CONF_STATUS_ENTITY) or self._entity_ids[0]
        if status in self._entity_ids:
            defaults[F_STATUS_SOURCE] = status
        else:
            defaults[F_STATUS_SOURCE] = STATUS_HELPER
            defaults[F_STATUS_HELPER] = status
        return defaults

    def _status_schema(self, defaults: dict[str, Any]) -> dict[Any, Any]:
        helper_label = STATUS_HELPER_LABELS.get(self.hass.config.language.split("-")[0], STATUS_HELPER_LABELS["en"])
        options: list[SelectOptionDict] = []
        for entity_id in self._entity_ids:
            state = self.hass.states.get(entity_id)
            options.append(SelectOptionDict(value=entity_id, label=state.name if state else entity_id))
        options.append(SelectOptionDict(value=STATUS_HELPER, label=helper_label))
        source = defaults.get(F_STATUS_SOURCE, self._entity_ids[0])
        if source not in [o["value"] for o in options]:
            source = self._entity_ids[0]
        return {
            vol.Optional(F_STATUS_SOURCE, default=source): SelectSelector(
                SelectSelectorConfig(options=options, mode=SelectSelectorMode.DROPDOWN)
            ),
            # Auswahlliste statt Entitäten-Auswähler: sieht aus wie "Rückmeldung von"
            # (Bezeichnung steht im Feld) und zeigt nur passende Entitäten.
            vol.Optional(
                F_STATUS_HELPER, description={"suggested_value": defaults.get(F_STATUS_HELPER)}
            ): SelectSelector(
                SelectSelectorConfig(
                    options=self._helper_options(defaults.get(F_STATUS_HELPER)),
                    mode=SelectSelectorMode.DROPDOWN,
                )
            ),
        }

    def _helper_options(self, current: str | None) -> list[SelectOptionDict]:
        """Passende Helfer für die Rückmeldung, alphabetisch nach Name. Keine normalen Geräte."""
        assert self._kind is not None
        domains = STATUS_HELPER_DOMAINS.get(self._kind, ())
        registry = er.async_get(self.hass)
        states = [
            s
            for s in self.hass.states.async_all(domains)
            if s.entity_id not in self._entity_ids
            and (entry := registry.async_get(s.entity_id)) is not None
            and entry.platform in HELPER_PLATFORMS
        ]
        options = [
            SelectOptionDict(value=s.entity_id, label=f"{s.name} ({s.entity_id})")
            for s in sorted(states, key=lambda s: s.name.lower())
        ]
        if current and current not in [o["value"] for o in options]:
            options.insert(0, SelectOptionDict(value=current, label=current))
        return options

    # ------------------------------------------------------------- Hilfen

    def _finish(self, data: dict[str, Any], title: str) -> SubentryFlowResult:
        if self.source == SOURCE_RECONFIGURE:
            return self.async_update_and_abort(
                self._get_entry(), self._get_reconfigure_subentry(), title=title, data=data
            )
        return self.async_create_entry(title=title, data=data)

    def _display_name(self) -> str:
        """Name der Zuordnung, sonst die Namen der Entitäten."""
        if self._name:
            return self._name
        names = []
        for entity_id in self._entity_ids:
            state = self.hass.states.get(entity_id)
            names.append(state.name if state is not None else entity_id)
        if len(names) > 3:
            return f"{', '.join(names[:2])} + {len(names) - 2} weitere"
        return ", ".join(names)

    def _listen_title(self, data: dict[str, Any]) -> str:
        addresses: list[str] = []
        for field, ftype in FIELDS_BY_KIND[data[CONF_KIND]]:
            if ftype == F_CMD and data.get(field):
                addresses.extend(data[field])
        unique = list(dict.fromkeys(addresses))
        suffix = unique[0] + (" …" if len(unique) > 1 else "")
        return f"{self._display_name()} ← {suffix}"
