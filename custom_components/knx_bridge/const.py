"""Konstanten für KNX Bridge."""

from __future__ import annotations

from typing import Final

DOMAIN: Final = "knx_bridge"
KNX_DOMAIN: Final = "knx"

SUBENTRY_BINDING: Final = "binding"

# --- Gemeinsame Felder ---------------------------------------------------
CONF_ENTITY: Final = "entity_id"  # erste Entität
CONF_ENTITIES: Final = "entity_ids"  # alle gesteuerten Entitäten
CONF_KIND: Final = "kind"
CONF_NAME: Final = "name"  # optionaler Name der Zuordnung
# Rückmeldung bei mehreren Entitäten: eine davon oder ein Helfer. Leer = erste Entität.
CONF_STATUS_ENTITY: Final = "status_entity_id"

# --- Ein/Aus (Licht, Schalter, Lüfter, Helfer, binärer Sensor) ------------
CONF_SWITCH_CMD: Final = "switch_address"
CONF_SWITCH_STATE: Final = "switch_state_address"
CONF_SWITCH_MODE: Final = "switch_mode"
CONF_INVERT: Final = "invert"

SWITCH_MODE_TOGGLE: Final = "toggle"
SWITCH_MODE_VALUE: Final = "value"

# --- Licht ---------------------------------------------------------------
CONF_BRIGHTNESS_CMD: Final = "brightness_address"
CONF_BRIGHTNESS_STATE: Final = "brightness_state_address"
CONF_DIM_CMD: Final = "dim_address"

# --- Rollladen / Jalousie ------------------------------------------------
CONF_UPDOWN_CMD: Final = "updown_address"
CONF_STOP_CMD: Final = "stop_address"
CONF_POSITION_CMD: Final = "position_address"
CONF_POSITION_STATE: Final = "position_state_address"
CONF_TILT_CMD: Final = "tilt_address"
CONF_TILT_STATE: Final = "tilt_state_address"
CONF_KNX_POSITION: Final = "knx_position_convention"
TILT_STEP: Final = 10  # % Lamellenverstellung je Schritt-Telegramm (Stopp/Schritt-Objekt)

# --- Schloss -------------------------------------------------------------
CONF_LOCK_CMD: Final = "lock_address"
CONF_LOCK_STATE: Final = "lock_state_address"

# --- Klima ---------------------------------------------------------------
CONF_SETPOINT_CMD: Final = "setpoint_address"
CONF_SETPOINT_STATE: Final = "setpoint_state_address"
CONF_TEMPERATURE_STATE: Final = "temperature_state_address"

# --- Szene / Skript / Taste ----------------------------------------------
CONF_TRIGGER_CMD: Final = "trigger_address"
CONF_TRIGGER_ON: Final = "trigger_on"
TRIGGER_ON_1: Final = "1"
TRIGGER_ON_0: Final = "0"
TRIGGER_ON_ANY: Final = "any"
# KNX-Szene (DPT 17.001/18.001): leer = normales 1-Bit-Telegramm
CONF_SCENE_NUMBER: Final = "scene_number"
SCENE_MIN: Final = 1
SCENE_MAX: Final = 64

# --- Arten von Zuordnungen -----------------------------------------------
KIND_ONOFF: Final = "onoff"
KIND_LIGHT: Final = "light"
KIND_COVER: Final = "cover"
KIND_LOCK: Final = "lock"
KIND_CLIMATE: Final = "climate"
KIND_TRIGGER: Final = "trigger"

DOMAIN_TO_KIND: Final[dict[str, str]] = {
    "light": KIND_LIGHT,
    "switch": KIND_ONOFF,
    "input_boolean": KIND_ONOFF,
    "fan": KIND_ONOFF,
    "siren": KIND_ONOFF,
    "humidifier": KIND_ONOFF,
    "automation": KIND_ONOFF,
    "cover": KIND_COVER,
    "lock": KIND_LOCK,
    "climate": KIND_CLIMATE,
    "scene": KIND_TRIGGER,
    "script": KIND_TRIGGER,
    "button": KIND_TRIGGER,
    "input_button": KIND_TRIGGER,
}

# Domains, die auf KNX hören können
LISTEN_DOMAINS: Final = sorted(DOMAIN_TO_KIND)


# Relatives Dimmen (DPT 3.007)
DIM_STEP: Final = 13  # ca. 5 % pro Schritt (Helligkeit 0..255)
DIM_INTERVAL: Final = 0.25  # Sekunden zwischen den Schritten
DIM_MIN_BRIGHTNESS: Final = 3
DIM_MAX_STEPS: Final = 60  # Sicherheitsgrenze, falls kein Stopp-Telegramm kommt


def binding_entities(data: dict) -> list[str]:
    """Alle Entitäten einer Zuordnung (ohne Liste: nur entity_id)."""
    entities = data.get(CONF_ENTITIES)
    if isinstance(entities, str):
        entities = [entities]
    if not entities:
        single = data.get(CONF_ENTITY)
        entities = [single] if single else []
    return list(dict.fromkeys(entities))


def group_kind(entity_ids: list[str]) -> str | None:
    """Art einer Zuordnung aus den gewählten Entitäten automatisch bestimmen.

    Alle gleich -> diese Art. Lichter gemischt mit Schaltern, Lüftern usw. -> Ein/Aus
    (Helligkeit und Dimmen gibt es dann nicht). Andere Mischungen (z. B. Licht + Rollladen)
    passen nicht in eine Zuordnung -> None.
    """
    kinds = {DOMAIN_TO_KIND.get(e.split(".", 1)[0]) for e in entity_ids}
    if not kinds or None in kinds:
        return None
    if len(kinds) == 1:
        return kinds.pop()
    if kinds <= {KIND_LIGHT, KIND_ONOFF}:
        return KIND_ONOFF
    return None

