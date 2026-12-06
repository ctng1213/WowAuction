"""SQL functions over the packed hourly days, and the read-only views with the old hourly tables' names (SPEC §3.2).

`candles_h1d` and `sales_h1d` keep one row per item, UTC day (and source) with the day's hours packed
(`history/hourly_codec`). Every connection AHSync opens gets, through `attach_hourly`:

- **functions** that read one hour of a packed day (`h1_has`, `h1_open` … `h1_qty`, `h1_sold`, `h1_first`,
  `h1_last`), and that change a day (`h1_put_candle`, `h1_put_sold`, `h1_cut`), which the store's writes use
  inside one upsert or update, so a day is read, changed and written in one statement;
- **TEMP views `candles_h1` and `sales_h1`** with the old tables' columns, one row per stored hour, for SQL written
  by hand (tools, tests, the assistant's queries, SEC26). INSTEAD OF triggers let such SQL insert, update and delete
  hours too, each statement changing the hour it names in its day row. As with the old tables' primary keys, a time
  that is not an hour start, an INSERT of an hour already stored, and an UPDATE of a row's market, key, time or
  source abort; `INSERT OR REPLACE` / `OR IGNORE` abort too, and `rowcount` is 0 for writes through a view.
  The assistant's guard allows SELECT only. Production code reads and writes the packed tables directly
  (`history/hourly_store`), which is faster.
"""
from __future__ import annotations

import sqlite3
from functools import lru_cache, partial

from ahsync.history.hourly_codec import (decode_candle_day, decode_sales_day, encode_candle_day, encode_sales_day)

DAY_MS, HOUR_MS = 86_400_000, 3_600_000
READ_FUNCTIONS = ("h1_has", "h1_open", "h1_high", "h1_low", "h1_close", "h1_qty", "h1_sold", "h1_first", "h1_last",
                  "h1_count", "h1_any")
VIEWS = ("candles_h1", "sales_h1")
HOURS_TABLE = "h1_hours"               # TEMP: the 24 hours of a day, joined to each packed row by the views


# The one module-level state in the package's history code: a bounded memo of a pure decode (bad bytes raise and are
# not cached), so a view reading 24 hours of one row decodes it once. Per-connection state would buy nothing.
@lru_cache(maxsize=256)
def _candles(data: bytes) -> dict:
    """A packed candle day, decoded once while a query reads its hours one at a time.

    Args:
        data: The packed day.

    Returns:
        Hour -> (open, high, low, close, qty).
    """
    return decode_candle_day(data)


@lru_cache(maxsize=256)
def _sales(data: bytes) -> dict:
    """A packed sales day, decoded once while a query reads its hours one at a time.

    Args:
        data: The packed day.

    Returns:
        Hour -> units sold per hour.
    """
    return decode_sales_day(data)


def candle_field(index: int, data: bytes | None, hour: int) -> int | None:
    """One field of one hour of a candle day (`h1_open` ... `h1_qty` are this with the index bound).

    Args:
        index: 0 open, 1 high, 2 low, 3 close, 4 qty.
        data: A packed candle day, or NULL.
        hour: Hour of the UTC day, 0-23.

    Returns:
        The field; None when the hour is absent or the field NULL.
    """
    found = _candles(bytes(data)).get(hour) if data else None
    return None if found is None else found[index]


def h1_has(data: bytes | None, hour: int) -> int:
    """Whether a candle day holds an hour.

    Args:
        data: A packed candle day, or NULL.
        hour: Hour of the UTC day, 0-23.

    Returns:
        1 or 0.
    """
    return int(bool(data) and hour in _candles(bytes(data)))


def h1_sold(data: bytes | None, hour: int) -> float | None:
    """One hour's sales rate.

    Args:
        data: A packed sales day, or NULL.
        hour: Hour of the UTC day, 0-23.

    Returns:
        Units sold in that hour; None when the hour was not observed.
    """
    return _sales(bytes(data)).get(hour) if data else None


def h1_first(data: bytes | None) -> int | None:
    """A candle day's first hour.

    Args:
        data: A packed candle day, or NULL.

    Returns:
        The hour (0-23), None for an empty day.
    """
    hours = _candles(bytes(data)) if data else {}
    return min(hours) if hours else None


def h1_last(data: bytes | None) -> int | None:
    """A candle day's last hour.

    Args:
        data: A packed candle day, or NULL.

    Returns:
        The hour (0-23), None for an empty day.
    """
    hours = _candles(bytes(data)) if data else {}
    return max(hours) if hours else None


def h1_count(data: bytes | None, kind: str) -> int:
    """How many hours a packed day holds (the prune's count, S6).

    Args:
        data: A packed day, or NULL.
        kind: "candles" or "sales".

    Returns:
        The number of hours.
    """
    if not data:
        return 0
    return len(_candles(bytes(data)) if kind == "candles" else _sales(bytes(data)))


def h1_put_candle(data: bytes | None, hour: int, open_: int | None, high: int | None, low: int | None,
                  close: int | None, qty: int | None) -> bytes:
    """A candle day with one hour set (added or replaced).

    Args:
        data: The stored day, or NULL for a new one.
        hour: Hour of the UTC day, 0-23.
        open_, high, low, close: Copper or NULL.
        qty: Units or NULL.

    Returns:
        The packed day.
    """
    hours = dict(_candles(bytes(data))) if data else {}
    hours[hour] = (open_, high, low, close, qty)
    return encode_candle_day(hours)


def h1_put_sold(data: bytes | None, hour: int, rate: float) -> bytes:
    """A sales day with one hour set (added or replaced).

    Args:
        data: The stored day, or NULL for a new one.
        hour: Hour of the UTC day, 0-23.
        rate: Units sold in that hour.

    Returns:
        The packed day.
    """
    hours = dict(_sales(bytes(data))) if data else {}
    hours[hour] = rate
    return encode_sales_day(hours)


def h1_any(data: bytes | None, kind: str, first: int, last: int) -> int:
    """Whether a packed day holds any of the hours first..last (inclusive), so a range rewrite skips untouched days.

    Args:
        data: A packed day, or NULL.
        kind: "candles" or "sales".
        first: First hour, 0-23.
        last: Last hour, 0-23.

    Returns:
        1 or 0.
    """
    if not data:
        return 0
    hours = _candles(bytes(data)) if kind == "candles" else _sales(bytes(data))
    return int(any(first <= h <= last for h in hours))


def h1_cut(data: bytes, kind: str, first: int, last: int) -> bytes:
    """A day without the hours first..last (inclusive); empty bytes when none is left.

    Args:
        data: A packed day.
        kind: "candles" or "sales".
        first: First hour removed, 0-23.
        last: Last hour removed, 0-23.

    Returns:
        The packed day.
    """
    if kind == "candles":
        return encode_candle_day({h: v for h, v in _candles(bytes(data)).items() if not first <= h <= last})
    return encode_sales_day({h: v for h, v in _sales(bytes(data)).items() if not first <= h <= last})


def register_hourly_functions(conn: sqlite3.Connection) -> None:
    """Register the packed-day functions on a connection (deterministic, so the planner may reuse a result).

    Args:
        conn: Any connection.
    """
    for index, name in enumerate(("h1_open", "h1_high", "h1_low", "h1_close", "h1_qty")):
        conn.create_function(name, 2, partial(candle_field, index), deterministic=True)
    for name, arity, function in (("h1_has", 2, h1_has), ("h1_sold", 2, h1_sold), ("h1_first", 1, h1_first),
                                  ("h1_last", 1, h1_last), ("h1_count", 2, h1_count), ("h1_any", 4, h1_any),
                                  ("h1_put_candle", 7, h1_put_candle),
                                  ("h1_put_sold", 3, h1_put_sold), ("h1_cut", 4, h1_cut)):
        conn.create_function(name, arity, function, deterministic=True)


def create_hourly_views(conn: sqlite3.Connection) -> bool:
    """Create the TEMP views `candles_h1` and `sales_h1` over the packed tables, when the database has them.

    Args:
        conn: A connection with the functions registered; TEMP objects must still be writable (before
            `PRAGMA query_only`).

    Returns:
        True when the views exist (a database before schema 38 has none, and its own tables answer instead).
    """
    packed = {r[0] for r in conn.execute("SELECT name FROM main.sqlite_master WHERE name IN ('candles_h1d', 'sales_h1d')")}
    if packed != {"candles_h1d", "sales_h1d"}:
        return False
    conn.execute(f"CREATE TEMP TABLE IF NOT EXISTS {HOURS_TABLE}(h INTEGER PRIMARY KEY)")
    conn.execute(f"INSERT OR IGNORE INTO {HOURS_TABLE}(h) VALUES " + ", ".join(f"({h})" for h in range(24)))
    conn.execute(
        "CREATE TEMP VIEW IF NOT EXISTS candles_h1(market, key, t, open, high, low, close, qty, src) AS "
        f"SELECT c.market, c.key, c.day * {DAY_MS} + x.h * {HOUR_MS}, h1_open(c.data, x.h), h1_high(c.data, x.h), "
        "h1_low(c.data, x.h), h1_close(c.data, x.h), h1_qty(c.data, x.h), c.src "
        f"FROM main.candles_h1d c JOIN {HOURS_TABLE} x WHERE h1_has(c.data, x.h)")
    conn.execute(
        "CREATE TEMP VIEW IF NOT EXISTS sales_h1(market, key, t, sold_per_hour) AS "
        f"SELECT s.market, s.key, s.day * {DAY_MS} + x.h * {HOUR_MS}, h1_sold(s.data, x.h) "
        f"FROM main.sales_h1d s JOIN {HOURS_TABLE} x WHERE h1_sold(s.data, x.h) IS NOT NULL")
    for statement in _TRIGGERS:
        conn.execute(statement)
    return True


_HOUR = f"(NEW.t % {DAY_MS} / {HOUR_MS})"
_OLD_HOUR = f"(OLD.t % {DAY_MS} / {HOUR_MS})"
_CHECK = f"SELECT RAISE(ABORT, 'an hourly row needs an hour start') WHERE NEW.t % {HOUR_MS} != 0;"
_NEW_CANDLE = (f"SELECT RAISE(ABORT, 'UNIQUE constraint failed: candles_h1') WHERE EXISTS (SELECT 1 FROM candles_h1d "
               f"WHERE market = NEW.market AND key = NEW.key AND day = NEW.t / {DAY_MS} AND src = NEW.src "
               f"AND h1_has(data, {_HOUR}));")
_NEW_SOLD = (f"SELECT RAISE(ABORT, 'UNIQUE constraint failed: sales_h1') WHERE EXISTS (SELECT 1 FROM sales_h1d "
             f"WHERE market = NEW.market AND key = NEW.key AND day = NEW.t / {DAY_MS} "
             f"AND h1_sold(data, {_HOUR}) IS NOT NULL);")
_SAME_CANDLE = ("SELECT RAISE(ABORT, 'an hourly row keeps its market, key, time and source') WHERE NEW.market IS NOT "
                "OLD.market OR NEW.key IS NOT OLD.key OR NEW.t IS NOT OLD.t OR NEW.src IS NOT OLD.src;")
_SAME_SOLD = ("SELECT RAISE(ABORT, 'an hourly row keeps its market, key and time') WHERE NEW.market IS NOT OLD.market "
              "OR NEW.key IS NOT OLD.key OR NEW.t IS NOT OLD.t;")
_PUT_CANDLE = (f"INSERT INTO candles_h1d(market, key, day, src, data) VALUES (NEW.market, NEW.key, NEW.t / {DAY_MS}, "
               f"NEW.src, h1_put_candle(NULL, {_HOUR}, NEW.open, NEW.high, NEW.low, NEW.close, NEW.qty)) "
               "ON CONFLICT(market, key, day, src) DO UPDATE SET "
               f"data = h1_put_candle(data, {_HOUR}, NEW.open, NEW.high, NEW.low, NEW.close, NEW.qty);")
_CUT_CANDLE = (f"UPDATE candles_h1d SET data = h1_cut(data, 'candles', {_OLD_HOUR}, {_OLD_HOUR}) "
               f"WHERE market = OLD.market AND key = OLD.key AND day = OLD.t / {DAY_MS} AND src = OLD.src; "
               f"DELETE FROM candles_h1d WHERE market = OLD.market AND key = OLD.key AND day = OLD.t / {DAY_MS} "
               "AND src = OLD.src AND data = x'';")
_PUT_SOLD = (f"INSERT INTO sales_h1d(market, key, day, data) VALUES (NEW.market, NEW.key, NEW.t / {DAY_MS}, "
             f"h1_put_sold(NULL, {_HOUR}, NEW.sold_per_hour)) ON CONFLICT(market, key, day) DO UPDATE SET "
             f"data = h1_put_sold(data, {_HOUR}, NEW.sold_per_hour);")
_CUT_SOLD = (f"UPDATE sales_h1d SET data = h1_cut(data, 'sales', {_OLD_HOUR}, {_OLD_HOUR}) "
             f"WHERE market = OLD.market AND key = OLD.key AND day = OLD.t / {DAY_MS}; "
             f"DELETE FROM sales_h1d WHERE market = OLD.market AND key = OLD.key AND day = OLD.t / {DAY_MS} "
             "AND data = x'';")
# Hand-written SQL may write through the views (tests, tools); each statement changes the hour it names in its day row.
# An UPDATE keeps the row's identity, so it only sets the hour's values (a per-row cut and put could lose a moved hour).
_TRIGGERS = (
    f"CREATE TEMP TRIGGER IF NOT EXISTS candles_h1_insert INSTEAD OF INSERT ON candles_h1 BEGIN {_CHECK} {_NEW_CANDLE} "
    f"{_PUT_CANDLE} END",
    f"CREATE TEMP TRIGGER IF NOT EXISTS candles_h1_update INSTEAD OF UPDATE ON candles_h1 BEGIN {_SAME_CANDLE} "
    f"{_PUT_CANDLE} END",
    f"CREATE TEMP TRIGGER IF NOT EXISTS candles_h1_delete INSTEAD OF DELETE ON candles_h1 BEGIN {_CUT_CANDLE} END",
    f"CREATE TEMP TRIGGER IF NOT EXISTS sales_h1_insert INSTEAD OF INSERT ON sales_h1 BEGIN {_CHECK} {_NEW_SOLD} {_PUT_SOLD} "
    "END",
    f"CREATE TEMP TRIGGER IF NOT EXISTS sales_h1_update INSTEAD OF UPDATE ON sales_h1 BEGIN {_SAME_SOLD} {_PUT_SOLD} "
    "END",
    f"CREATE TEMP TRIGGER IF NOT EXISTS sales_h1_delete INSTEAD OF DELETE ON sales_h1 BEGIN {_CUT_SOLD} END",
)


def attach_hourly(conn: sqlite3.Connection) -> bool:
    """Register the functions and create the views (see the module docstring).

    Args:
        conn: Any connection to a history database.

    Returns:
        True when the views exist.
    """
    register_hourly_functions(conn)
    return create_hourly_views(conn)
