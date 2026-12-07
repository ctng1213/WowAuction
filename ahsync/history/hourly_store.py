"""The packed hourly tables' SQL: writes, the prune, the reads, and the schema-38 migration (SPEC §3.2, S34-S36).

`candles_h1d(market, key, day, src, data)` and `sales_h1d(market, key, day, data)` hold one row per item, UTC day
(and source), the day's hours packed by `history/hourly_codec`. A write changes one hour of a day inside one
upsert, through the SQL functions of `history/hourly_sql` (registered on every `Database` connection). The reads
return the same rows, in the same order, as the old hourly tables' queries did.
"""
from __future__ import annotations

import sqlite3
from collections.abc import Iterable, Iterator
from itertools import groupby

from ahsync.history.hourly_codec import decode_candle_day, decode_sales_day, encode_candle_day, encode_sales_day

DAY_MS, HOUR_MS = 86_400_000, 3_600_000
HOURLY_TABLES = {"candles_h1d": "candles", "sales_h1d": "sales"}   # packed table -> the h1_cut kind
MIGRATION_BATCH = 50_000                 # packed rows per insert while migrating


def market_keys_walk(table: str) -> str:
    """A `WITH RECURSIVE walk(key)` clause naming a market's item keys in a packed hourly table (S26).

    The packed tables have only their primary keys (market, key, day, ...), so a per-market query over a time range
    steps through the keys, one seek per item. The walk's last row is NULL; filter it where it matters.

    Args:
        table: "candles_h1d" or "sales_h1d"; the market is bound as `:market`.

    Returns:
        The SQL clause, to be followed by the statement that uses `walk`.

    Raises:
        ValueError: Not a packed hourly table.
    """
    if table not in HOURLY_TABLES:
        raise ValueError(f"no key walk for {table}")
    return (f"WITH RECURSIVE walk(key) AS (SELECT MIN(key) FROM {table} WHERE market = :market "
            f"UNION ALL SELECT (SELECT MIN(key) FROM {table} WHERE market = :market AND key > walk.key) "
            "FROM walk WHERE walk.key IS NOT NULL) ")


def _hour_of(t_ms: int) -> tuple[int, int]:
    """A UTC hour start as (day, hour of the day).

    Args:
        t_ms: An hour start, UTC ms.

    Returns:
        (floor(t / day), hour 0-23).

    Raises:
        ValueError: t_ms is not the start of an hour.
    """
    if t_ms % HOUR_MS:
        raise ValueError(f"an hourly row needs an hour start, not {t_ms}")
    return t_ms // DAY_MS, t_ms % DAY_MS // HOUR_MS


def _whole(value: int | float | None) -> int | float | None:
    """A price or count as the old INTEGER columns stored it: a whole float becomes an int (SQLite's affinity).

    Args:
        value: Copper or units, or None.

    Returns:
        The int for a whole float, else the value unchanged.

    Raises:
        ValueError: A float with a fraction (or not finite): candles are whole copper and units.
    """
    if isinstance(value, float):
        if not value.is_integer():
            raise ValueError(f"an hourly candle holds whole copper and units, not {value}")
        return int(value)
    return value


def _day_hours(day: int, from_ms: int, to_ms: int) -> tuple[int, int]:
    """The hours of one UTC day whose start lies in [from_ms, to_ms].

    Args:
        day: The UTC day number.
        from_ms: Range start, inclusive, UTC ms.
        to_ms: Range end, inclusive, UTC ms.

    Returns:
        (first, last) hour of the day, 0-23; first > last when none.
    """
    start = day * DAY_MS
    first = max(0, -(-(from_ms - start) // HOUR_MS))
    last = min(23, (to_ms - start) // HOUR_MS)
    return first, last


class HourlyStore:
    """The packed hourly tables (mixed into `Database`; needs `self.conn`)."""

    conn: sqlite3.Connection

    def upsert_hourly_candles(self, market: str, rows: Iterable[tuple], src: str) -> int:
        """Set hourly candles, each hour replacing the same hour of the same source (SPEC §3.2).

        Args:
            market: Market id.
            rows: (key, hour start ms, open, high, low, close, qty), prices in copper or None.
            src: The source.

        Returns:
            Rows written.

        Raises:
            ValueError: A time that is not an hour start.
        """
        data = [(market, key, *_hour_of(t), src, *map(_whole, (o, h, low, c, q))) for key, t, o, h, low, c, q in rows]
        self.conn.executemany(
            "INSERT INTO candles_h1d(market, key, day, src, data) "
            "VALUES (?1, ?2, ?3, ?5, h1_put_candle(NULL, ?4, ?6, ?7, ?8, ?9, ?10)) "
            "ON CONFLICT(market, key, day, src) DO UPDATE SET "
            "data = h1_put_candle(candles_h1d.data, ?4, ?6, ?7, ?8, ?9, ?10)", data)
        return len(data)

    def replace_sales_hours(self, market: str, from_ms: int, to_ms: int, rates: dict[int, dict[int, float]]) -> None:
        """Write a range of hours' sales rates whole (idempotent: recomputed, never added to; SPEC §3.3 sales_h1).

        Every item's stored hours in the range go, then the new rates are set. A day left with no hours is deleted.

        Args:
            market: Market id.
            from_ms: First hour start replaced, inclusive.
            to_ms: Last hour start replaced, inclusive.
            rates: key -> hour start ms -> units sold per hour; hours outside the range are ignored.
        """
        for day in range(from_ms // DAY_MS, to_ms // DAY_MS + 1):
            first, last = _day_hours(day, from_ms, to_ms)
            if first > last:
                continue
            args = {"market": market, "day": day, "first": first, "last": last}
            self.conn.execute(market_keys_walk("sales_h1d") +       # by key: no (market, day) index (S26)
                              "UPDATE sales_h1d SET data = h1_cut(data, 'sales', :first, :last) WHERE market = :market "
                              "AND key IN (SELECT key FROM walk WHERE key IS NOT NULL) AND day = :day "
                              "AND h1_any(data, 'sales', :first, :last)", args)    # rows holding none stay unwritten
            self.conn.execute(market_keys_walk("sales_h1d") +
                              "DELETE FROM sales_h1d WHERE market = :market AND key IN "
                              "(SELECT key FROM walk WHERE key IS NOT NULL) AND day = :day AND data = x''", args)
        self.conn.executemany(
            "INSERT INTO sales_h1d(market, key, day, data) VALUES (?1, ?2, ?3, h1_put_sold(NULL, ?4, ?5)) "
            "ON CONFLICT(market, key, day) DO UPDATE SET data = h1_put_sold(sales_h1d.data, ?4, ?5)",
            [(market, key, *_hour_of(t), rate) for key, by_hour in sorted(rates.items())
             for t, rate in sorted(by_hour.items()) if from_ms <= t <= to_ms])

    def delete_hourly_before(self, table: str, cutoff_ms: int) -> int:
        """Delete every stored hour before a cutoff, exact to the hour (SPEC §3.2 retention, S6, S36).

        Days before the cutoff's day go whole; the cutoff's own day is rewritten without its earlier hours, and
        deleted when none is left.

        Args:
            table: "candles_h1d" or "sales_h1d".
            cutoff_ms: Hours starting before this go, UTC ms.

        Returns:
            Hours deleted (as the old one-row-per-hour tables counted them).

        Raises:
            ValueError: Not a packed hourly table.
        """
        if table not in HOURLY_TABLES:
            raise ValueError(f"not a packed hourly table: {table}")
        kind, day = HOURLY_TABLES[table], cutoff_ms // DAY_MS
        hours = f"SELECT COALESCE(SUM(h1_count(data, '{kind}')), 0) FROM {table} WHERE "
        deleted = self.conn.execute(hours + "day < ?", (day,)).fetchone()[0]
        self.conn.execute(f"DELETE FROM {table} WHERE day < ?", (day,))
        last = -(-(cutoff_ms - day * DAY_MS) // HOUR_MS) - 1       # the last hour of the day before the cutoff
        if last >= 0:
            before = self.conn.execute(hours + "day = ?", (day,)).fetchone()[0]
            self.conn.execute(f"UPDATE {table} SET data = h1_cut(data, ?, 0, ?) WHERE day = ?", (kind, last, day))
            self.conn.execute(f"DELETE FROM {table} WHERE day = ? AND data = x''", (day,))
            deleted += before - self.conn.execute(hours + "day = ?", (day,)).fetchone()[0]
        return deleted

    def hourly_candle_rows(self, market: str, from_ms: int, to_ms: int) -> Iterator[tuple]:
        """Every item's hourly candles in a time range, as the old `candles_h1` bulk query returned them.

        Args:
            market: Market id.
            from_ms: First hour start, inclusive, UTC ms.
            to_ms: Last hour start, inclusive, UTC ms.

        Returns:
            (key, hour start ms, close, qty, src) ordered by key, time and source.
        """
        rows = self.conn.execute(               # the primary key's order: no sort ("+day" keeps the planner on it)
            "SELECT key, day, src, data FROM candles_h1d WHERE market = ? AND +day BETWEEN ? AND ? "
            "ORDER BY key, day, src", (market, from_ms // DAY_MS, to_ms // DAY_MS))
        for (key, _day), days in groupby(rows, key=lambda r: (r[0], r[1])):
            hours = [(day * DAY_MS + hour * HOUR_MS, src, value)
                     for _, day, src, data in days for hour, value in decode_candle_day(data).items()]
            for t, src, (_o, _h, _l, close, qty) in sorted(hours, key=lambda r: (r[0], r[1])):
                if from_ms <= t <= to_ms:
                    yield key, t, close, qty, src

    def hourly_sales_rows(self, market: str, from_ms: int, to_ms: int) -> Iterator[tuple]:
        """Every item's hourly sales rates in a time range, as the old `sales_h1` bulk query returned them.

        Args:
            market: Market id.
            from_ms: First hour start, inclusive, UTC ms.
            to_ms: Last hour start, inclusive, UTC ms.

        Returns:
            (key, hour start ms, units sold per hour) ordered by key and time.
        """
        rows = self.conn.execute(
            "SELECT key, day, data FROM sales_h1d WHERE market = ? AND +day BETWEEN ? AND ? ORDER BY key, day",
            (market, from_ms // DAY_MS, to_ms // DAY_MS))
        for key, day, data in rows:
            for hour, rate in decode_sales_day(data).items():
                if from_ms <= day * DAY_MS + hour * HOUR_MS <= to_ms:
                    yield key, day * DAY_MS + hour * HOUR_MS, rate

    def item_hourly_candles(self, market: str, key: int, from_ms: int, to_ms: int) -> list[tuple]:
        """One item's hourly candles in a time range.

        Args:
            market: Market id.
            key: Item key.
            from_ms: First hour start, inclusive, UTC ms.
            to_ms: Last hour start, inclusive, UTC ms.

        Returns:
            (hour start ms, open, high, low, close, qty, src) ordered by time and source.
        """
        rows = self.conn.execute(
            "SELECT day, src, data FROM candles_h1d WHERE market = ? AND key = ? AND day BETWEEN ? AND ?",
            (market, key, from_ms // DAY_MS, to_ms // DAY_MS))
        found = [(day * DAY_MS + hour * HOUR_MS, *value, src)
                 for day, src, data in rows for hour, value in decode_candle_day(data).items()]
        return sorted((r for r in found if from_ms <= r[0] <= to_ms), key=lambda r: (r[0], r[6]))

    def item_hourly_sales(self, market: str, key: int, from_ms: int, to_ms: int) -> list[tuple[int, float]]:
        """One item's hourly sales rates in a time range.

        Args:
            market: Market id.
            key: Item key.
            from_ms: First hour start, inclusive, UTC ms.
            to_ms: Last hour start, inclusive, UTC ms.

        Returns:
            (hour start ms, units sold per hour), ascending.
        """
        rows = self.conn.execute("SELECT day, data FROM sales_h1d WHERE market = ? AND key = ? AND day BETWEEN ? AND ? "
                                 "ORDER BY day", (market, key, from_ms // DAY_MS, to_ms // DAY_MS))
        found = [(day * DAY_MS + hour * HOUR_MS, rate) for day, data in rows for hour, rate in decode_sales_day(data).items()]
        return [r for r in found if from_ms <= r[0] <= to_ms]

    def hourly_keys_since(self, market: str, since_ms: int) -> list[int]:
        """Item keys with an hourly candle at or after a time (part of `priced_keys`, S28).

        Args:
            market: Market id.
            since_ms: UTC ms.

        Returns:
            Sorted item keys.
        """
        # Any day after the one `since_ms` falls in qualifies unread; only that day's rows are decoded (BZ83: decoding
        # every row in the window took 35 s of the daily analysis).
        since_day = since_ms // DAY_MS
        return [r[0] for r in self.conn.execute(
            market_keys_walk("candles_h1d") +
            "SELECT key FROM walk WHERE key IS NOT NULL AND (EXISTS (SELECT 1 FROM candles_h1d c WHERE c.market = :market "
            "AND c.key = walk.key AND c.day > :since_day AND length(c.data) > 0) OR EXISTS (SELECT 1 FROM candles_h1d c "
            "WHERE c.market = :market AND c.key = walk.key AND c.day = :since_day "
            "AND h1_last(c.data) * 3600000 >= :since_rest))",
            {"market": market, "since_day": since_day, "since_rest": since_ms - since_day * DAY_MS})]

    def hourly_span(self, market: str) -> tuple[int | None, int | None]:
        """A market's oldest and newest hourly candle (the Status page's facts, SPEC §3.5).

        Args:
            market: Market id.

        Returns:
            (oldest hour start ms, newest hour start ms), None when there is none.
        """
        return self.conn.execute(
            market_keys_walk("candles_h1d") +
            "SELECT MIN((SELECT MIN(c.day * 86400000 + h1_first(c.data) * 3600000) FROM candles_h1d c "
            "  WHERE c.market = :market AND c.key = walk.key AND c.day = "
            "  (SELECT MIN(day) FROM candles_h1d WHERE market = :market AND key = walk.key))), "
            "MAX((SELECT MAX(c.day * 86400000 + h1_last(c.data) * 3600000) FROM candles_h1d c "
            "  WHERE c.market = :market AND c.key = walk.key AND c.day = "
            "  (SELECT MAX(day) FROM candles_h1d WHERE market = :market AND key = walk.key))) "
            "FROM walk WHERE key IS NOT NULL", {"market": market}).fetchone()

    def has_hourly_candles(self, market: str, src: str) -> bool:
        """Whether a source has stored any hourly candle in a market.

        Args:
            market: Market id.
            src: The source.

        Returns:
            True when one exists.
        """
        return self.conn.execute("SELECT 1 FROM candles_h1d WHERE market = ? AND src = ? LIMIT 1",
                                 (market, src)).fetchone() is not None


def _pack_candles(conn: sqlite3.Connection) -> None:
    """Pack the old `candles_h1` rows into `candles_h1d`, streaming in primary-key order (schema 38).

    Args:
        conn: The connection, inside the migration's transaction.
    """
    rows = conn.execute("SELECT market, key, t, open, high, low, close, qty, src FROM candles_h1 ORDER BY market, key, t, src")
    batch: list[tuple] = []
    for (market, key, day), group in groupby(rows, key=lambda r: (r[0], r[1], r[2] // DAY_MS)):
        by_src: dict[str, dict] = {}
        for _, _, t, o, h, low, c, q, src in group:
            by_src.setdefault(src, {})[_hour_of(t)[1]] = tuple(map(_whole, (o, h, low, c, q)))
        batch += [(market, key, day, src, encode_candle_day(hours)) for src, hours in sorted(by_src.items())]
        if len(batch) >= MIGRATION_BATCH:
            conn.executemany("INSERT INTO candles_h1d(market, key, day, src, data) VALUES (?, ?, ?, ?, ?)", batch)
            batch = []
    conn.executemany("INSERT INTO candles_h1d(market, key, day, src, data) VALUES (?, ?, ?, ?, ?)", batch)


def _pack_sales(conn: sqlite3.Connection) -> None:
    """Pack the old `sales_h1` rows into `sales_h1d`, streaming in primary-key order (schema 38).

    Args:
        conn: The connection, inside the migration's transaction.
    """
    rows = conn.execute("SELECT market, key, t, sold_per_hour FROM sales_h1 ORDER BY market, key, t")
    batch: list[tuple] = []
    for (market, key, day), group in groupby(rows, key=lambda r: (r[0], r[1], r[2] // DAY_MS)):
        batch.append((market, key, day, encode_sales_day({_hour_of(t)[1]: rate for _, _, t, rate in group})))
        if len(batch) >= MIGRATION_BATCH:
            conn.executemany("INSERT INTO sales_h1d(market, key, day, data) VALUES (?, ?, ?, ?)", batch)
            batch = []
    conn.executemany("INSERT INTO sales_h1d(market, key, day, data) VALUES (?, ?, ?, ?)", batch)


def pack_hourly_tables(conn: sqlite3.Connection) -> None:
    """Schema 38's data step: the old hourly rows into the packed tables, then the old tables dropped (S34, FM99).

    Runs inside the migration's transaction, after its SQL made the packed tables, so an interruption leaves the
    database at schema 37 with every old row (FM99). Every writer floored its times to the hour; a stored time
    that is not an hour start raises rather than merging two rows into one hour. A table already gone is skipped,
    so the step can run again.

    Args:
        conn: The connection.
    """
    old = {r[0] for r in conn.execute("SELECT name FROM main.sqlite_master WHERE type = 'table' "
                                      "AND name IN ('candles_h1', 'sales_h1')")}
    if "candles_h1" in old:
        _pack_candles(conn)
        conn.execute("DROP TABLE main.candles_h1")
    if "sales_h1" in old:
        _pack_sales(conn)
        conn.execute("DROP TABLE main.sales_h1")
