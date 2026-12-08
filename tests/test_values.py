from __future__ import annotations

import datetime as dt
import decimal
import math
import uuid

from querydiff.values import (
    canonical,
    delta,
    format_number,
    format_value,
    normalize,
    to_json,
    type_class,
    values_equal,
)


def test_normalize_types():
    assert normalize(None) is None
    assert normalize(True) == 1 and normalize(False) == 0
    assert normalize(decimal.Decimal("3")) == 3 and isinstance(normalize(decimal.Decimal("3")), int)
    assert normalize(decimal.Decimal("2.5")) == 2.5
    assert math.isnan(normalize(decimal.Decimal("NaN")))
    assert normalize(bytearray(b"ab")) == b"ab"
    assert normalize(memoryview(b"ab")) == b"ab"
    assert normalize(dt.date(2026, 1, 2)) == "2026-01-02"
    assert normalize(dt.datetime(2026, 1, 2, 3, 4)) == "2026-01-02T03:04:00"
    assert normalize(dt.timedelta(seconds=90)) == "0:01:30"
    u = uuid.UUID(int=1)
    assert normalize(u) == str(u)
    assert normalize(object).startswith("<class")


def test_type_class():
    assert type_class(None) is None
    assert type_class(1) == type_class(1.5) == "number"
    assert type_class("a") == "text"
    assert type_class(b"a") == "blob"


def test_values_equal_with_tolerance():
    assert values_equal(None, None)
    assert not values_equal(None, 0)
    assert values_equal(1, 1.0)
    assert not values_equal(1, 1.001)
    assert values_equal(1, 1.001, abs_tol=0.01)
    assert values_equal(1000, 1001, rel_tol=0.001)
    assert not values_equal(1000, 1002, rel_tol=0.001)
    assert values_equal(math.nan, math.nan)
    assert not values_equal(math.nan, 1.0)
    assert values_equal(math.inf, math.inf)
    assert not values_equal(math.inf, 1e308, abs_tol=1e309)
    assert not values_equal("1", 1)
    assert values_equal(b"x", b"x") and not values_equal(b"x", "x")


def test_canonical_merges_equal_numbers():
    assert canonical(1) == canonical(1.0)
    assert canonical(-0.0) == canonical(0)
    assert canonical(0.5) == ("n", 0.5)
    assert canonical(math.nan) == ("nan",)
    assert canonical(b"\x01") == ("b", "01")
    assert canonical(None) == ("z",)
    assert canonical("1") != canonical(1)


def test_delta_rounds_binary_noise():
    assert delta(1046.51, 1226.31) == 179.8
    assert delta(1, 3) == 2
    assert delta(1, "x") is None
    assert delta(math.inf, 1.0) is None
    assert delta(1.0, math.nan) is None


def test_to_json_and_formatting():
    assert to_json(math.nan) == "NaN"
    assert to_json(math.inf) == "Infinity" and to_json(-math.inf) == "-Infinity"
    assert to_json(2.0) == 2 and isinstance(to_json(2.0), int)
    assert to_json(b"\xff") == "x'ff'"
    assert format_number(2.0) == "2"
    assert format_number(0.1) == "0.1"
    assert format_number(1e-5) == "1e-5"
    assert format_number(2.2737367544323206e-13) == "2.273737e-13"
    assert format_number(1e16 + 0.5) == "1e+16"
    assert format_number(1.5e15) == "1.5e+15"
    assert format_number(math.nan) == "NaN"
    assert format_number(-math.inf) == "-Infinity"
    assert format_value(None) == "NULL"
    assert format_value("it's") == "'it''s'"
    assert format_value(b"\x00\x10") == "x'0010'"
    assert format_value(12) == "12"
