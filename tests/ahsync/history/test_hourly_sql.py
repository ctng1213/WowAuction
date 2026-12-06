"""The packed days' SQL functions and the views with the old hourly names (SPEC §3.2)."""
from __future__ import annotations

import sqlite3

import pytest

from ahsync.db.sqlite import Database
from ahsync.history.hourly_codec import encode_candle_day, encode_sales_day
from ahsync.history.hourly_sql import attach_hourly, h1_any, h1_count, h1_cut, h1_first, h1_has, h1_last, h1_sold
from tests.support.fake_clock import FakeClock

M, H, DAY = "m", 3_600_000, 86_400_000


@pytest.fixture
def db(tmp_path):
    """A fresh database (its connection has the functions and the views)."""
    database = Database.open(tmp_path / "h.db", FakeClock().now_ms(), None)
    yield database
    database.close()


def test_the_views_write_and_read_hours_through_their_day_rows(db):
    db.conn.execute("INSERT INTO candles_h1(market, key, t, close, qty, src) VALUES (?, 1, ?, 50, 2, 'local')", (M, 3 * H))
    db.conn.execute("INSERT INTO candles_h1(market, key, t, open, high, low, close, qty, src) "
                    "VALUES (?, 1, ?, 9, 12, 8, 11, 1, 'local')", (M, 5 * H))
    db.conn.execute("UPDATE candles_h1 SET qty = 7 WHERE key = 1 AND t = ?", (3 * H,))
    assert db.conn.execute("SELECT * FROM candles_h1 ORDER BY t").fetchall() == [
        (M, 1, 3 * H, None, None, None, 50, 7, "local"), (M, 1, 5 * H, 9, 12, 8, 11, 1, "local")]
    db.conn.execute("DELETE FROM candles_h1 WHERE t = ?", (3 * H,))
    assert db.conn.execute("SELECT t FROM candles_h1").fetchall() == [(5 * H,)]
    db.conn.execute("DELETE FROM candles_h1")
    assert db.conn.execute("SELECT COUNT(*) FROM candles_h1d").fetchone() == (0,)        # the emptied day goes
    db.conn.execute("INSERT INTO sales_h1 VALUES (?, 1, ?, 0.0), (?, 1, ?, 2.5)", (M, DAY, M, DAY + H))
    db.conn.execute("UPDATE sales_h1 SET sold_per_hour = 3.0 WHERE t = ?", (DAY + H,))
    db.conn.execute("DELETE FROM sales_h1 WHERE t = ?", (DAY,))
    assert db.conn.execute("SELECT * FROM sales_h1").fetchall() == [(M, 1, DAY + H, 3.0)]


def test_a_view_write_off_the_hour_aborts(db):
    with pytest.raises(sqlite3.IntegrityError, match="hour start"):
        db.conn.execute("INSERT INTO candles_h1(market, key, t, close, src) VALUES (?, 1, 10, 5, 'local')", (M,))
    with pytest.raises(sqlite3.IntegrityError, match="hour start"):
        db.conn.execute("INSERT INTO sales_h1 VALUES (?, 1, 10, 1.0)", (M,))
    assert db.count("candles_h1") == 0 and db.count("sales_h1") == 0


def test_a_view_write_keeps_the_old_tables_keys(db):
    db.conn.execute("INSERT INTO candles_h1(market, key, t, close, src) VALUES (?, 1, ?, 5, 'local')", (M, H))
    db.conn.execute("INSERT INTO sales_h1 VALUES (?, 1, 0, 1.0), (?, 1, ?, 2.0)", (M, M, H))
    with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
        db.conn.execute("INSERT INTO candles_h1(market, key, t, close, src) VALUES (?, 1, ?, 6, 'local')", (M, H))
    with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
        db.conn.execute("INSERT INTO sales_h1 VALUES (?, 1, 0, 9.0)", (M,))
    with pytest.raises(sqlite3.IntegrityError, match="keeps its"):
        db.conn.execute("UPDATE sales_h1 SET t = t + ?", (H,))         # moving hours one row at a time could lose one
    with pytest.raises(sqlite3.IntegrityError, match="keeps its"):
        db.conn.execute("UPDATE candles_h1 SET src = 'ahf'")
    assert db.conn.execute("SELECT t, sold_per_hour FROM sales_h1 ORDER BY t").fetchall() == [(0, 1.0), (H, 2.0)]
    assert db.conn.execute("SELECT close, src FROM candles_h1").fetchall() == [(5, "local")]


def test_the_functions_read_one_hour_of_a_day():
    candles = encode_candle_day({2: (1, 1, 1, 1, 4), 9: (None, None, None, 7, 1)})
    sales = encode_sales_day({2: 0.0, 3: 1.5})
    assert (h1_has(candles, 2), h1_has(candles, 3), h1_has(None, 2)) == (1, 0, 0)
    assert (h1_first(candles), h1_last(candles), h1_first(None), h1_last(b"")) == (2, 9, None, None)
    assert (h1_sold(sales, 2), h1_sold(sales, 3), h1_sold(sales, 4), h1_sold(None, 2)) == (0.0, 1.5, None, None)
    assert (h1_count(candles, "candles"), h1_count(sales, "sales"), h1_count(None, "sales")) == (2, 2, 0)
    assert (h1_any(sales, "sales", 3, 5), h1_any(sales, "sales", 4, 23), h1_any(None, "candles", 0, 23)) == (1, 0, 0)
    assert h1_cut(candles, "candles", 0, 23) == b"" and h1_count(h1_cut(sales, "sales", 3, 3), "sales") == 1


def test_bad_bytes_in_a_function_are_an_sql_error_not_a_crash(db):
    with pytest.raises(sqlite3.OperationalError):
        db.conn.execute("SELECT h1_close(x'00ff', 1)").fetchall()


def test_a_database_before_schema_38_gets_no_views(tmp_path):
    conn = sqlite3.connect(tmp_path / "old.db")
    conn.execute("CREATE TABLE candles_h1(market, key, t, close)")
    assert attach_hourly(conn) is False
    assert conn.execute("SELECT name FROM sqlite_temp_master").fetchall() == []
    conn.close()
