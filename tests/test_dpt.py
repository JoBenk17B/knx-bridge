"""Tests für die HA-freien Umrechnungen in dpt.py."""

from __future__ import annotations

import pytest

from custom_components.knx_bridge.dpt import (
    decode_bool,
    decode_float16,
    decode_percent,
    decode_scene,
    encode_percent,
    tilt_step,
    normalize_ga,
    parse_ga_list,
)


def test_normalize_ga() -> None:
    assert normalize_ga(" 1/2/3 ") == "1/2/3"
    assert normalize_ga("1/200") == "1/200"
    assert normalize_ga("4711") == "4711"
    for bad in ("32/0/0", "1/8/0", "1/2/256", "a/b/c", "0", ""):
        with pytest.raises(ValueError):
            normalize_ga(bad)


def test_parse_ga_list() -> None:
    assert parse_ga_list("1/2/3, 1/2/4;1/2/3") == ["1/2/3", "1/2/4"]
    assert parse_ga_list("") == []


def test_basic_decoders() -> None:
    assert decode_bool(1) is True
    assert decode_bool([0]) is False
    assert decode_percent([255]) == 100
    assert encode_percent(50) == [128]
    assert decode_float16([0x0C, 0x1A]) == 21.0


@pytest.mark.parametrize(
    ("payload", "expected"),
    [
        ([0], (1, False)),  # Szene 1 = Rohwert 0
        ([9], (10, False)),
        ([63], (64, False)),
        ([0x80 | 4], (5, True)),  # Bit 7 = speichern
        (2, (3, False)),  # als int geliefert
        ([0x40 | 1], (2, False)),  # reserviertes Bit 6 wird ignoriert
        ([1, 2], None),
        (True, None),
        ("x", None),
    ],
)
def test_decode_scene(payload, expected) -> None:
    assert decode_scene(payload) == expected


def test_tilt_step() -> None:
    assert tilt_step(50, close=True, step=10) == 40
    assert tilt_step(50, close=False, step=10) == 60
    assert tilt_step(5, close=True, step=10) == 0
    assert tilt_step(97, close=False, step=10) == 100
