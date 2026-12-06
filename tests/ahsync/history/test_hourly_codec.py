"""The packed hourly day (SPEC §3.2, S33): every day round-trips exactly; bad values and bad bytes raise."""
from __future__ import annotations

import math
import random
import struct

import pytest

from ahsync.history.hourly_codec import (CLOSE_ONLY, FULL, NO_OHL, candle_form, decode_candle_day, decode_sales_day,
                                         encode_candle_day, encode_sales_day)

SEED = 20261206
CASES = 2_000


def bits(rate: float) -> bytes:
    """A float's exact bytes, so -0.0 and 0.0 differ."""
    return struct.pack("<d", rate)


def some_hours(rng: random.Random) -> list[int]:
    """A random non-empty subset of the day's hours."""
    return sorted(rng.sample(range(24), rng.randint(1, 24)))


def price(rng: random.Random) -> int | None:
    """None now and then, small values often (so runs repeat), up to 10^12 copper."""
    pick = rng.random()
    return None if pick < 0.1 else rng.choice((0, 1, 100, 2455)) if pick < 0.5 else rng.randint(0, 10 ** 12)


def candle_day(rng: random.Random, form: int) -> dict:
    """A day of candles in the given form, with repeats so the runs are exercised."""
    day, last = {}, None
    for hour in some_hours(rng):
        if last is not None and rng.random() < 0.5:
            day[hour] = last
            continue
        close, qty = price(rng), price(rng)
        if form == CLOSE_ONLY:
            last = (close, close, close, close, qty)
        elif form == NO_OHL:
            last = (None, None, None, close, qty)
        else:
            last = (price(rng), price(rng), price(rng), close, qty)
        day[hour] = last
    return day


def rate(rng: random.Random) -> float:
    """A sales rate: mostly 0, whole numbers, fractions, and the edge cases."""
    return rng.choice((0.0, 0.0, 0.0, 1.0, 7.0, float(rng.randint(1, 10 ** 15)), rng.random(), rng.random() * 50,
                       -0.0, float(2 ** 53), 5e-324, 189878.09482936576, 1e300))


def test_S33_every_candle_day_round_trips_exactly():
    rng = random.Random(SEED)
    for case in range(CASES):
        form = case % 3
        day = candle_day(rng, form)
        packed = encode_candle_day(day)
        assert decode_candle_day(packed) == day, f"seed {SEED}, case {case}"
        assert list(decode_candle_day(packed)) == sorted(day)                  # hour order


def test_S33_each_source_kind_takes_its_smallest_form():
    blizzard = {0: (100, 100, 100, 100, 3), 5: (90, 90, 90, 90, 1)}
    ahledger = {3: (None, None, None, 2455, 14)}
    ahf = {3: (10, 12, 9, 11, 5), 4: (None, None, None, None, None)}
    assert (candle_form(blizzard), candle_form(ahledger), candle_form(ahf)) == (CLOSE_ONLY, NO_OHL, FULL)
    assert encode_candle_day(blizzard)[0] == CLOSE_ONLY and encode_candle_day(ahf)[0] == FULL
    assert decode_candle_day(encode_candle_day(ahf)) == ahf
    flat = {h: (100, 100, 100, 100, 1) for h in range(24)}
    assert len(encode_candle_day(flat)) == 1 + 4 + 3                            # one run: form, mask, n, close, qty


def test_S33_every_sales_day_round_trips_bit_for_bit():
    rng = random.Random(SEED + 1)
    for case in range(CASES):
        day = {hour: rate(rng) for hour in some_hours(rng)}
        back = decode_sales_day(encode_sales_day(day))
        assert list(back) == sorted(day), f"seed {SEED + 1}, case {case}"
        assert [bits(back[h]) for h in back] == [bits(day[h]) for h in sorted(day)], f"seed {SEED + 1}, case {case}"


def test_S33_a_zero_hour_stays_observed_and_an_unseen_hour_stays_absent():
    back = decode_sales_day(encode_sales_day({2: 0.0, 3: 4, 9: 0.25}))
    assert back == {2: 0.0, 3: 4.0, 9: 0.25} and 5 not in back
    assert all(isinstance(v, float) for v in back.values())
    assert math.copysign(1, decode_sales_day(encode_sales_day({1: -0.0}))[1]) < 0
    nan = decode_sales_day(encode_sales_day({1: float("nan")}))[1]
    assert math.isnan(nan)


def test_S33_the_empty_day_is_empty_bytes():
    assert encode_candle_day({}) == b"" and decode_candle_day(b"") == {}
    assert encode_sales_day({}) == b"" and decode_sales_day(b"") == {}


@pytest.mark.parametrize("day", [{0: (1, 1, 1, -1, 1)}, {0: (1, 1, 1, 1.5, 1)}, {24: (1, 1, 1, 1, 1)},
                                 {-1: (1, 1, 1, 1, 1)}, {0: (True, True, True, True, 1)}])
def test_S33_a_bad_candle_value_raises(day):
    with pytest.raises(ValueError):
        encode_candle_day(day)


@pytest.mark.parametrize("day", [{24: 1.0}, {0: "3"}, {0: None}])
def test_S33_a_bad_sales_value_raises(day):
    with pytest.raises(ValueError):
        encode_sales_day(day)


@pytest.mark.parametrize("data", [
    b"\x03\x01\x01\x01\x01",                   # unknown form
    b"\x00\x00",                               # empty mask
    b"\x00\xff\xff\xff\x7f\x01\x01\x01",       # mask wider than 24 hours
    b"\x00\x03\x01\x02",                       # cut off inside a run
    b"\x00\x03\x01\x02\x02",                   # two hours, one value
    b"\x00\x01\x02\x02\x02",                   # one hour, a run of two
    b"\x00\x01\x00\x02\x02",                   # a run of none
    b"\x00\x01\x01\x02\x02\x01\x02\x02",       # bytes left over (a second run)
    b"\x00" + b"\xff" * 20,                    # a number that never ends
])
def test_S33_bad_candle_bytes_raise(data):
    with pytest.raises(ValueError):
        decode_candle_day(data)


@pytest.mark.parametrize("data", [
    b"\x00\x00\x00",                           # nothing observed
    b"\x01\x02\x00",                           # a sale in an unobserved hour
    b"\x01\x01\x01",                           # whole, then cut off
    b"\x01\x01\x00\x00\x00",                   # a double cut off
    b"\x01\x00\x00\x07",                       # bytes left over
    b"\xff\xff\xff\x7f\x00\x00",               # too wide
])
def test_S33_bad_sales_bytes_raise(data):
    with pytest.raises(ValueError):
        decode_sales_day(data)
