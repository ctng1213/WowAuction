"""The packed hourly tables (SPEC §3.2): the schema-38 migration (S34, FM99), writes and reads (S35)."""
from __future__ import annotations

import pytest

from ahsync.db.migrations import SCHEMA_VERSION
from ahsync.db import sqlite as db_module
from ahsync.db.sqlite import Database
from ahsync.history import hourly_store
from ahsync.history.reads import HistoryWindow
from tests.support.fake_clock import FakeClock

M = "forever.normal.horde.us"
DAY, H = 86_400_000, 3_600_000
D54, D55 = 54 * DAY, 55 * DAY
LINEN, SILK = 2589, 4306
NOW = FakeClock().now_ms()
OLD_TABLES = (
    "DROP VIEW temp.candles_h1; DROP VIEW temp.sales_h1; DROP TABLE candles_h1d; DROP TABLE sales_h1d; "
    "CREATE TABLE main.candles_h1(market TEXT NOT NULL, key INTEGER NOT NULL, t INTEGER NOT NULL, open INTEGER, "
    "high INTEGER, low INTEGER, close INTEGER, qty INTEGER, src TEXT NOT NULL, PRIMARY KEY(market, key, t, src)) "
    "WITHOUT ROWID; CREATE TABLE main.sales_h1(market TEXT NOT NULL, key INTEGER NOT NULL, t INTEGER NOT NULL, "
    "sold_per_hour REAL NOT NULL, PRIMARY KEY(market, key, t)) WITHOUT ROWID;")
OLD_CANDLES = [(M, LINEN, D54, 100, 100, 100, 100, 3, "blizzard"), (M, LINEN, D54 + H, 90, 90, 90, 90, 1, "blizzard"),
               (M, LINEN, D55 + 2 * H, 95, 95, 95, 95, 2, "blizzard"), (M, LINEN, D54 + H, 10, 12, 9, 11, 5, "ahf"),
               (M, LINEN, D54 + 2 * H, None, None, None, None, None, "ahf"),
               (M, SILK, D54 + 3 * H, None, None, None, 2455, 14, "ahledger")]
OLD_SALES = [(M, LINEN, D54 + 5 * H, 0.0), (M, LINEN, D54 + 6 * H, 2.5), (M, LINEN, D55, 3.0)]


def schema_37(path) -> None:
    """A schema-37 database at `path` holding S34's old hourly rows."""
    db = Database.open(path, NOW, None)
    db.conn.executescript(OLD_TABLES)
    db.conn.executemany("INSERT INTO candles_h1 VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", OLD_CANDLES)
    db.conn.executemany("INSERT INTO sales_h1 VALUES (?, ?, ?, ?)", OLD_SALES)
    db.set_meta("schema_version", "37")
    db.close()


@pytest.fixture
def db(tmp_path):
    """A fresh database."""
    database = Database.open(tmp_path / "h.db", NOW, None)
    yield database
    database.close()


def test_S34_migration_38_packs_every_hour_and_the_views_read_the_old_rows(tmp_path):
    schema_37(tmp_path / "v37.db")
    db = Database.open(tmp_path / "v37.db", NOW, None)
    assert db.get_meta("schema_version") == str(SCHEMA_VERSION)          # 38 packs; later steps run on top
    assert db.conn.execute("SELECT key, day, src FROM candles_h1d ORDER BY 1, 2, 3").fetchall() == [
        (LINEN, 54, "ahf"), (LINEN, 54, "blizzard"), (LINEN, 55, "blizzard"), (SILK, 54, "ahledger")]
    assert db.conn.execute("SELECT key, day FROM sales_h1d ORDER BY 1, 2").fetchall() == [(LINEN, 54), (LINEN, 55)]
    tables = {r[0] for r in db.conn.execute("SELECT name FROM main.sqlite_master WHERE type = 'table'")}
    assert not tables & {"candles_h1", "sales_h1"}
    assert db.conn.execute("SELECT * FROM candles_h1 ORDER BY market, key, t, src").fetchall() == sorted(
        OLD_CANDLES, key=lambda r: (r[0], r[1], r[2], r[8]))
    assert db.conn.execute("SELECT * FROM sales_h1 ORDER BY market, key, t").fetchall() == OLD_SALES  # the 0 stays
    db.close()


def test_FM99_a_migration_that_fails_half_way_changes_nothing_and_the_next_open_migrates_whole(tmp_path, monkeypatch):
    schema_37(tmp_path / "v37.db")

    def fail(conn):
        hourly_store._pack_candles(conn)
        raise RuntimeError("injected: the run stopped after packing the candles")

    monkeypatch.setitem(db_module.DATA_STEPS, 38, fail)
    with pytest.raises(RuntimeError):
        Database.open(tmp_path / "v37.db", NOW, None)
    monkeypatch.undo()
    import sqlite3
    raw = sqlite3.connect(tmp_path / "v37.db")
    assert raw.execute("SELECT value FROM meta WHERE name = 'schema_version'").fetchone() == ("37",)
    assert raw.execute("SELECT COUNT(*) FROM candles_h1").fetchone() == (len(OLD_CANDLES),)
    assert raw.execute("SELECT COUNT(*) FROM sales_h1").fetchone() == (len(OLD_SALES),)
    assert raw.execute("SELECT name FROM sqlite_master WHERE name IN ('candles_h1d', 'sales_h1d')").fetchall() == []
    raw.close()
    db = Database.open(tmp_path / "v37.db", NOW, None)
    assert db.get_meta("schema_version") == str(SCHEMA_VERSION)          # 38 packs; later steps run on top and db.count("candles_h1") == len(OLD_CANDLES)
    db.close()


def test_S35_a_candle_write_sets_only_its_hour_and_a_time_off_the_hour_is_refused(db):
    db.upsert_candles("candles_h1", M, [(LINEN, D54 + H, 5, 5, 5, 5, 1)], "blizzard")
    db.upsert_candles("candles_h1", M, [(LINEN, D54 + 3 * H, 7, 7, 7, 7, 2)], "blizzard")
    db.upsert_candles("candles_h1", M, [(LINEN, D54 + H, 6, 6, 6, 6, 4)], "blizzard")
    assert db.conn.execute("SELECT COUNT(*) FROM candles_h1d").fetchone() == (1,)
    assert db.conn.execute("SELECT t, close, qty FROM candles_h1 ORDER BY t").fetchall() == [
        (D54 + H, 6, 4), (D54 + 3 * H, 7, 2)]
    with pytest.raises(ValueError):
        db.upsert_candles("candles_h1", M, [(LINEN, D54 + H + H // 2, 1, 1, 1, 1, 1)], "blizzard")
    assert db.count("candles_h1") == 2


def test_S35_a_whole_float_price_is_stored_as_the_old_integer_column_stored_it(db):
    db.upsert_candles("candles_h1", M, [(LINEN, D54, 1234.0, 1234.0, 1234.0, 1234.0, 3.0)], "ahf")
    assert db.conn.execute("SELECT close, typeof(close), qty FROM candles_h1").fetchall() == [(1234, "integer", 3)]
    with pytest.raises(ValueError):
        db.upsert_candles("candles_h1", M, [(LINEN, D54 + H, 1, 1, 1, 12.5, 1)], "ahf")


def test_FM99_a_stored_time_off_the_hour_stops_the_migration_whole(tmp_path):
    schema_37(tmp_path / "v37.db")
    import sqlite3
    raw = sqlite3.connect(tmp_path / "v37.db")
    raw.execute("INSERT INTO candles_h1 VALUES (?, ?, ?, 1, 1, 1, 1, 1, 'ahf')", (M, SILK, D54 + H + 60_000))
    raw.commit()
    raw.close()
    with pytest.raises(ValueError, match="hour start"):
        Database.open(tmp_path / "v37.db", NOW, None)
    raw = sqlite3.connect(tmp_path / "v37.db")
    assert raw.execute("SELECT value FROM meta WHERE name = 'schema_version'").fetchone() == ("37",)
    raw.close()


def test_S35_a_sales_rewrite_across_midnight_replaces_only_its_hours(db):
    db.conn.executemany("INSERT INTO sales_h1 VALUES (?, ?, ?, ?)", [
        (M, LINEN, D54 + 21 * H, 4.0), (M, LINEN, D54 + 23 * H, 2.0), (M, LINEN, D55 + H, 7.0),
        (M, SILK, D55 + H, 1.0), (M, SILK, D55 + 2 * H, 5.0)])
    with db.transaction():
        db.replace_sales_hours(M, D54 + 22 * H, D55 + H, {LINEN: {D54 + 22 * H: 1.5, D55: 0.0}})
    assert db.conn.execute("SELECT key, t, sold_per_hour FROM sales_h1 ORDER BY key, t").fetchall() == [
        (LINEN, D54 + 21 * H, 4.0), (LINEN, D54 + 22 * H, 1.5), (LINEN, D55, 0.0), (SILK, D55 + 2 * H, 5.0)]
    assert db.conn.execute("SELECT key, day FROM sales_h1d ORDER BY 1, 2").fetchall() == [
        (LINEN, 54), (LINEN, 55), (SILK, 55)]


def test_S35_the_per_item_and_bulk_reads_unpack_the_same_values_by_source(db):
    db.upsert_candles("candles_h1", M, [(LINEN, D54, 50, 50, 50, 50, 3), (LINEN, D54 + H, 51, 51, 51, None, 0)], "ahf")
    db.upsert_candles("candles_h1", M, [(LINEN, D54, 48, 48, 48, 48, 2)], "local")
    db.upsert_candles("candles_h1", M, [(LINEN, D55 + 23 * H, 60, 60, 60, 60, 1), (SILK, D55, 9, 9, 9, 9, 9)], "ahf")
    with db.transaction():
        db.replace_sales_hours(M, D54, D55 + 23 * H, {LINEN: {D54: 2.0, D55 + 23 * H: 0.5}})
    assert db.hourly_closes(M, LINEN, D54, D55 + 23 * H) == [(D54, 48), (D55 + 23 * H, 60)]   # local wins, NULL skipped
    assert db.hourly_supply(M, LINEN, D54, D55 + 23 * H) == [(D54, 2), (D54 + H, 0), (D55 + 23 * H, 1)]
    assert db.hourly_sales(M, LINEN, D54 + H, D55 + 23 * H) == [(D55 + 23 * H, 0.5)]
    assert list(db.hourly_candle_rows(M, D54, D55)) == [
        (LINEN, D54, 50, 3, "ahf"), (LINEN, D54, 48, 2, "local"), (LINEN, D54 + H, None, 0, "ahf"), (SILK, D55, 9, 9, "ahf")]
    assert list(db.hourly_sales_rows(M, D54, D55 + 23 * H)) == [(LINEN, D54, 2.0), (LINEN, D55 + 23 * H, 0.5)]
    window = HistoryWindow(D54, D55 + 23 * H, 0, 0)
    [linen, silk] = list(db.market_history(M, window))
    assert (linen.key, linen.hourly_closes, linen.hourly_sales) == (LINEN, [(D54, 48), (D55 + 23 * H, 60)],
                                                                    [(D54, 2.0), (D55 + 23 * H, 0.5)])
    assert silk.key == SILK
    assert db.priced_keys(M, D55 + 23 * H) == [LINEN] and db.hourly_span(M) == (D54, D55 + 23 * H)
    assert db.has_hourly_candles(M, "local") and not db.has_hourly_candles(M, "blizzard")


def test_BZ83_priced_keys_read_the_day_of_since_to_the_hour_and_any_later_day_whole(db):
    db.upsert_candles("candles_h1", M, [(LINEN, D54 + 10 * H, 50, 50, 50, 50, 1)], "ahf")
    db.upsert_candles("candles_h1", M, [(SILK, D55, 9, 9, 9, 9, 9)], "ahf")
    assert db.priced_keys(M, D54 + 10 * H) == [LINEN, SILK]                       # the hour itself counts
    assert db.priced_keys(M, D54 + 10 * H + 1) == [SILK]                          # a ms later: Linen's hour is before
    assert db.priced_keys(M, D54 + 23 * H) == [SILK]                              # Silk's later day counts unread
    assert db.priced_keys(M, D55 + 1) == []
