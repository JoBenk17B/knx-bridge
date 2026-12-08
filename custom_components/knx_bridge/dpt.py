"""Hilfsfunktionen: Gruppenadressen prüfen und KNX-Nutzdaten umrechnen.

Bewusst ohne Home-Assistant-Importe, damit sich die Funktionen leicht testen lassen.
"""

from __future__ import annotations

import re
from typing import Any

_SPLIT_RE = re.compile(r"[\s,;]+")


def normalize_ga(text: str) -> str:
    """Eine Gruppenadresse prüfen und normalisiert zurückgeben.

    Erlaubt sind 3-stufig (0-31/0-7/0-255), 2-stufig (0-31/0-2047)
    und frei (1-65535). Wirft ValueError bei ungültiger Eingabe.
    """
    ga = text.strip()
    parts = ga.split("/")
    if not all(p.isdigit() for p in parts):
        raise ValueError(ga)
    nums = [int(p) for p in parts]
    if len(nums) == 3:
        main, middle, sub = nums
        if main <= 31 and middle <= 7 and sub <= 255:
            return f"{main}/{middle}/{sub}"
    elif len(nums) == 2:
        main, sub = nums
        if main <= 31 and sub <= 2047:
            return f"{main}/{sub}"
    elif len(nums) == 1:
        if 1 <= nums[0] <= 65535:
            return str(nums[0])
    raise ValueError(ga)


def parse_ga_list(text: str | None) -> list[str]:
    """Kommagetrennte Liste von Gruppenadressen parsen (leer -> [])."""
    if not text:
        return []
    result: list[str] = []
    for item in _SPLIT_RE.split(text.strip()):
        if not item:
            continue
        ga = normalize_ga(item)
        if ga not in result:
            result.append(ga)
    return result


def parse_single_ga(text: str | None) -> str | None:
    """Genau eine Gruppenadresse parsen (leer -> None)."""
    gas = parse_ga_list(text)
    if not gas:
        return None
    if len(gas) > 1:
        raise ValueError(text)
    return gas[0]


# --------------------------------------------------------------------------
# Dekodieren eingehender Nutzdaten
# payload ist bei DPT 1/2/3 ein int, sonst eine Liste/Tupel von Bytes.
# --------------------------------------------------------------------------


def _as_bytes(payload: Any) -> list[int] | None:
    if isinstance(payload, (list, tuple)) and all(isinstance(b, int) for b in payload):
        return list(payload)
    return None


def decode_bool(payload: Any) -> bool | None:
    """DPT 1.xxx -> bool."""
    if isinstance(payload, bool):
        return payload
    if isinstance(payload, int):
        return bool(payload & 0x01)
    data = _as_bytes(payload)
    if data is not None and len(data) == 1:
        return bool(data[0] & 0x01)
    return None


def decode_percent(payload: Any) -> int | None:
    """DPT 5.001 (0..255 Rohwert) -> 0..100 %."""
    data = _as_bytes(payload)
    if data is None or len(data) != 1:
        return None
    return round(data[0] * 100 / 255)


def decode_u8(payload: Any) -> int | None:
    """1-Byte-Rohwert (z. B. DPT 5.001 ungeskaliert) -> 0..255."""
    data = _as_bytes(payload)
    if data is None or len(data) != 1:
        return None
    return data[0]


def decode_dim(payload: Any) -> tuple[bool, int] | None:
    """DPT 3.007 -> (heller?, Schrittcode). Schrittcode 0 bedeutet Stopp."""
    if isinstance(payload, bool) or not isinstance(payload, int):
        data = _as_bytes(payload)
        if data is None or len(data) != 1:
            return None
        payload = data[0]
    return bool(payload & 0x08), payload & 0x07


def decode_float16(payload: Any) -> float | None:
    """DPT 9.xxx (2-Byte-Gleitkomma) -> float."""
    data = _as_bytes(payload)
    if data is None or len(data) != 2:
        return None
    raw = (data[0] << 8) | data[1]
    if raw == 0x7FFF:  # ungültiger Wert laut KNX-Spezifikation
        return None
    exponent = (raw >> 11) & 0x0F
    mantissa = raw & 0x07FF
    if raw & 0x8000:
        mantissa -= 0x0800
    return round(0.01 * mantissa * (1 << exponent), 2)


# --------------------------------------------------------------------------
# Kodieren ausgehender Werte (Rohdaten für knx.send)
# --------------------------------------------------------------------------


def encode_percent(percent: float) -> list[int]:
    """0..100 % -> DPT 5.001 Rohbyte."""
    percent = max(0.0, min(100.0, float(percent)))
    return [round(percent * 255 / 100)]


def ha_to_knx_position(position: float, knx_convention: bool) -> float:
    """HA-Position (100 = offen) in KNX-Position umrechnen (0 % = offen)."""
    return 100 - position if knx_convention else position


def knx_to_ha_position(position: float, knx_convention: bool) -> float:
    """KNX-Position (0 % = offen) in HA-Position umrechnen (100 = offen)."""
    return 100 - position if knx_convention else position


# --------------------------------------------------------------------------
# Szenen (DPT 17.001 / 18.001)
# --------------------------------------------------------------------------


def decode_scene(payload: Any) -> tuple[int, bool] | None:
    """DPT 17.001/18.001 -> (Szenennummer 1..64, Speichern?).

    Auf dem Bus wird die Szene 0..63 übertragen, in der ETS und an Tastern
    heißt sie 1..64. Bit 7 (DPT 18.001) bedeutet "Szene speichern/lernen".
    """
    if isinstance(payload, bool):
        return None
    if isinstance(payload, int):
        byte = payload
    else:
        data = _as_bytes(payload)
        if data is None or len(data) != 1:
            return None
        byte = data[0]
    if not 0 <= byte <= 0xFF:
        return None
    return (byte & 0x3F) + 1, bool(byte & 0x80)

# --------------------------------------------------------------------------
# Rollladen: Lamellen-Schritt (DPT 1.007 am Stopp/Schritt-Objekt)
# --------------------------------------------------------------------------


def tilt_step(current: float, close: bool, step: float) -> int:
    """Neue HA-Lamellenstellung (100 = offen) nach einem Schritt auf/zu."""
    target = current - step if close else current + step
    return int(round(max(0.0, min(100.0, target))))
