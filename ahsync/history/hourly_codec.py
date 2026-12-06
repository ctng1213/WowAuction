"""One UTC day of an item's hourly candles or sales rates as one bytes value (SPEC §3.2 packed hourly rows, S33).

The history keeps hourly rows one per item, day and source (`candles_h1d`, `sales_h1d`). This module only turns a
day's hours into bytes and back; it is pure and lossless.

Candle day: a form byte, a varint mask of the hours present (bit h = hour h), then runs of equal values, each a
varint run length followed by the run's fields as varints of value + 1 (0 is NULL). The form says which fields:
    0 close-only: open = high = low = close for every hour (books, the Blizzard feed); fields close, qty.
    1 no open/high/low: open, high and low NULL for every hour (AHledger); fields close, qty.
    2 full: fields open, high, low, close, qty (AHF candles).

Sales day: three varint masks, the hours observed, those with a non-zero rate, and those whose rate is a whole
number; then each non-zero rate in hour order, a whole one as a varint, any other as an 8-byte little-endian double.
A 0 hour is observed and carries no value, so "0 sold" stays apart from an hour nobody saw.

An empty day is empty bytes. Decoding checks every length and mask, so bad bytes raise ValueError and never loop.
"""
from __future__ import annotations

import math
import struct
from collections.abc import Mapping

HOURS = 24
ALL_HOURS = (1 << HOURS) - 1
CLOSE_ONLY, NO_OHL, FULL = 0, 1, 2
MAX_VARINT_BYTES = 10                  # 64 bits; anything longer is bad bytes
MAX_WHOLE = 2 ** 53                    # whole rates below this are exact as integers
CandleHour = tuple[int | None, int | None, int | None, int | None, int | None]   # open, high, low, close, qty


def _put_varint(value: int, out: bytearray) -> None:
    """Append an unsigned LEB128 varint.

    Args:
        value: A non-negative integer.
        out: The buffer appended to.
    """
    while value > 0x7F:
        out.append(value & 0x7F | 0x80)
        value >>= 7
    out.append(value)


def _get_varint(data: bytes, at: int) -> tuple[int, int]:
    """Read an unsigned LEB128 varint.

    Args:
        data: The bytes.
        at: Where the varint starts.

    Returns:
        (its value, the offset after it).

    Raises:
        ValueError: The bytes end inside it, or it runs past MAX_VARINT_BYTES.
    """
    value = shift = 0
    for i in range(at, min(at + MAX_VARINT_BYTES, len(data))):
        byte = data[i]
        value |= (byte & 0x7F) << shift
        if byte < 0x80:
            return value, i + 1
        shift += 7
    raise ValueError("bad packed hours: a number is cut off or too long")


def _hours_mask(hours: Mapping[int, object]) -> int:
    """The bit mask of a day's hours.

    Args:
        hours: Hour of the UTC day (0-23) -> its value.

    Returns:
        Bit h set for each hour h.

    Raises:
        ValueError: An hour is not an integer in 0-23.
    """
    mask = 0
    for hour in hours:
        if type(hour) is not int or not 0 <= hour < HOURS:
            raise ValueError(f"not an hour of the day: {hour!r}")
        mask |= 1 << hour
    return mask


def _field(value: int | None) -> int:
    """A candle field as stored: value + 1, or 0 for NULL.

    Args:
        value: Copper or units, or None.

    Returns:
        The stored number.

    Raises:
        ValueError: Not None and not a non-negative integer.
    """
    if value is None:
        return 0
    if type(value) is not int or value < 0:
        raise ValueError(f"a candle value must be a whole non-negative number or NULL, not {value!r}")
    return value + 1


def candle_form(hours: Mapping[int, CandleHour]) -> int:
    """The smallest form that keeps every hour of a day exactly.

    Args:
        hours: Hour (0-23) -> (open, high, low, close, qty).

    Returns:
        CLOSE_ONLY, NO_OHL or FULL.
    """
    if all(o == c and h == c and low == c for o, h, low, c, _ in hours.values()):
        return CLOSE_ONLY
    if all(o is None and h is None and low is None for o, h, low, _, _ in hours.values()):
        return NO_OHL
    return FULL


def encode_candle_day(hours: Mapping[int, CandleHour]) -> bytes:
    """Pack one item's candles for one UTC day and source.

    Args:
        hours: Hour of the UTC day (0-23) -> (open, high, low, close, qty); copper and units, each None or >= 0.

    Returns:
        The packed day; empty bytes for no hours.

    Raises:
        ValueError: An hour outside 0-23, or a value that is not None or a non-negative integer.
    """
    if not hours:
        return b""
    form = candle_form(hours)
    out = bytearray((form,))
    _put_varint(_hours_mask(hours), out)
    runs: list[list[int]] = []
    for hour in sorted(hours):
        o, h, low, c, q = hours[hour]
        fields = [_field(o), _field(h), _field(low), _field(c), _field(q)] if form == FULL else [_field(c), _field(q)]
        if runs and runs[-1][1:] == fields:
            runs[-1][0] += 1
        else:
            runs.append([1, *fields])
    for run in runs:
        for number in run:
            _put_varint(number, out)
    return bytes(out)


def _stored(number: int) -> int | None:
    """A stored candle field back to its value.

    Args:
        number: value + 1, or 0.

    Returns:
        The value, or None for 0.
    """
    return None if number == 0 else number - 1


def decode_candle_day(data: bytes) -> dict[int, CandleHour]:
    """Unpack one candle day.

    Args:
        data: Bytes from encode_candle_day.

    Returns:
        Hour (0-23) -> (open, high, low, close, qty), in hour order; empty for empty bytes.

    Raises:
        ValueError: The bytes are not a packed candle day (unknown form, bad mask, cut off, too many or too few
            hours, or bytes left over).
    """
    if not data:
        return {}
    form = data[0]
    if form not in (CLOSE_ONLY, NO_OHL, FULL):
        raise ValueError(f"bad packed hours: unknown candle form {form}")
    mask, at = _get_varint(data, 1)
    if mask == 0 or mask > ALL_HOURS:
        raise ValueError("bad packed hours: the hour mask is empty or too wide")
    hours = [h for h in range(HOURS) if mask >> h & 1]
    width = 5 if form == FULL else 2
    values: list[CandleHour] = []
    while at < len(data):
        count, at = _get_varint(data, at)
        fields = []
        for _ in range(width):
            number, at = _get_varint(data, at)
            fields.append(_stored(number))
        if count == 0 or len(values) + count > len(hours):
            raise ValueError("bad packed hours: a run does not match the hours")
        if form == FULL:
            values += [tuple(fields)] * count
        else:
            close, qty = fields
            ohl = close if form == CLOSE_ONLY else None
            values += [(ohl, ohl, ohl, close, qty)] * count
    if len(values) != len(hours):
        raise ValueError("bad packed hours: fewer values than hours")
    return dict(zip(hours, values))


def _is_whole(rate: float) -> bool:
    """Whether a non-zero rate is stored as a varint (exact): a positive whole number below 2^53.

    Args:
        rate: Units sold per hour.

    Returns:
        True for 1.0, 2.0, ...; False for fractions, negatives, -0.0, infinities and NaN.
    """
    return math.isfinite(rate) and rate.is_integer() and 1 <= rate < MAX_WHOLE


def _is_plain_zero(rate: float) -> bool:
    """Whether a rate is the 0 a mask can carry (+0.0; -0.0 keeps its sign as a double).

    Args:
        rate: Units sold per hour.

    Returns:
        True for +0.0 only.
    """
    return rate == 0 and math.copysign(1.0, rate) > 0


def encode_sales_day(hours: Mapping[int, float]) -> bytes:
    """Pack one item's sales rates for one UTC day.

    Args:
        hours: Hour of the UTC day (0-23) -> units sold in that hour (float); 0 for an observed hour with no sale.

    Returns:
        The packed day; empty bytes for no hours.

    Raises:
        ValueError: An hour outside 0-23, or a rate that is not a float or int.
    """
    if not hours:
        return b""
    for rate in hours.values():
        if type(rate) not in (float, int):
            raise ValueError(f"a sales rate must be a number, not {rate!r}")
    rates = {hour: float(rate) for hour, rate in hours.items()}
    nonzero = {hour: rate for hour, rate in rates.items() if not _is_plain_zero(rate)}
    out = bytearray()
    _put_varint(_hours_mask(rates), out)
    _put_varint(_hours_mask(nonzero), out)
    _put_varint(_hours_mask({h: r for h, r in nonzero.items() if _is_whole(r)}), out)
    for hour in sorted(nonzero):
        rate = nonzero[hour]
        if _is_whole(rate):
            _put_varint(int(rate), out)
        else:
            out += struct.pack("<d", rate)
    return bytes(out)


def decode_sales_day(data: bytes) -> dict[int, float]:
    """Unpack one sales day.

    Args:
        data: Bytes from encode_sales_day.

    Returns:
        Hour (0-23) -> units sold per hour, in hour order; empty for empty bytes.

    Raises:
        ValueError: The bytes are not a packed sales day (bad masks, cut off, or bytes left over).
    """
    if not data:
        return {}
    observed, at = _get_varint(data, 0)
    nonzero, at = _get_varint(data, at)
    whole, at = _get_varint(data, at)
    if observed == 0 or observed > ALL_HOURS or nonzero & ~observed or whole & ~nonzero:
        raise ValueError("bad packed hours: the sales masks don't nest")
    rates: dict[int, float] = {}
    for hour in range(HOURS):
        if not observed >> hour & 1:
            continue
        if not nonzero >> hour & 1:
            rates[hour] = 0.0
        elif whole >> hour & 1:
            number, at = _get_varint(data, at)
            rates[hour] = float(number)
        else:
            if at + 8 > len(data):
                raise ValueError("bad packed hours: a rate is cut off")
            rates[hour] = struct.unpack_from("<d", data, at)[0]
            at += 8
    if at != len(data):
        raise ValueError("bad packed hours: bytes left over")
    return rates
