"""Retention (SPEC §3.2): scenario S6 and the other windows."""
from __future__ import annotations

from ahsync.clock import DAY_MS
from ahsync.db.sqlite import BookScan, Database
from ahsync.history.prune import HOURLY_DONE, prune
from tests.support.builders import duration_ms, item_key
from tests.support.fake_clock import FakeClock
from tests.support.fake_transport import DEFAULT_MARKET

MARKET = DEFAULT_MARKET
NOW = FakeClock().now_ms()


def open_db(tmp_path) -> Database:
    """A fresh database."""
    return Database.open(tmp_path / "ahsync.db", NOW, None)


def test_S6_rows_89d23h_and_90d01h_old_keep_the_first_and_delete_the_second(tmp_path):
    db = open_db(tmp_path)
    linen = item_key("Linen Cloth")
    kept, dropped = NOW - duration_ms("89d23h"), NOW - duration_ms("90d1h")
    db.upsert_candles("candles_h1", MARKET, [(linen, t, 50, 50, 50, 50, 1) for t in (kept, dropped)], "ahf")

    report = prune(db, NOW)

    assert db.conn.execute("SELECT t FROM candles_h1").fetchall() == [(kept,)]
    assert report.deleted["candles_h1"] == 1
    days = [(NOW - duration_ms(age)) // 86_400_000 for age in ("80d", "100d")]   # sold prices: by whole days (BZ52)
    with db.transaction():
        for day in days:
            db.replace_sold_prices_day(MARKET, day, "blizzard", {linen: {50: 1.0}})
    assert prune(db, NOW).deleted["sold_prices_d1"] == 1
    assert db.conn.execute("SELECT day FROM sold_prices_d1").fetchall() == [(days[0],)]
    hours = [(NOW - duration_ms(age)) // 3_600_000 * 3_600_000 for age in ("29d23h", "31d")]   # by hour: 30 days (BZ68)
    with db.transaction():
        for hour in hours:
            db.replace_sold_prices_hours(MARKET, hour // DAY_MS, "blizzard", {hour: {linen: {50: (1.0, 1.0)}}})
    assert prune(db, NOW).deleted["sold_prices_h1"] == 1
    assert db.conn.execute("SELECT hour FROM sold_prices_h1").fetchall() == [(hours[0],)]
    db.close()


def test_books_keep_30_days_and_rule_tombstones_90(tmp_path):
    db = open_db(tmp_path)
    db.store_book(BookScan("old", MARKET, "ahf", None, NOW - 31 * DAY_MS), [(1, 10, 1, 4, 1)])
    db.store_book(BookScan("new", MARKET, "ahf", None, NOW - 29 * DAY_MS), [(1, 10, 1, 4, 1)])
    db.conn.executemany("INSERT INTO item_rules(key, rule, set_at, source) VALUES(?, ?, ?, 'addon')",
                        [(1, "none", NOW - 91 * DAY_MS), (2, "no_buy", NOW - 91 * DAY_MS), (3, "none", NOW - DAY_MS)])
    db.conn.execute("INSERT INTO volume_d1(market, key, day, src) VALUES(?, 1, ?, 'books')",
                    (MARKET, NOW // DAY_MS - 91))
    db.record_fetch_failure(MARKET, NOW // 3_600_000 - 91 * 24, "bad", NOW)

    report = prune(db, NOW)

    assert [r[0] for r in db.conn.execute("SELECT scan_id FROM scans")] == ["new"]
    assert db.count("book_entries") == 1
    assert sorted(r[0] for r in db.conn.execute("SELECT key FROM item_rules")) == [2, 3]
    assert db.count("volume_d1") == 0 and db.count("fetch_failures") == 0
    assert report.total == 4
    db.close()


def test_skips_follow_the_90_day_retention(tmp_path):
    db = open_db(tmp_path)
    db.record_skip("A-R:1:0", "A-R", "old", NOW - duration_ms("90d1h"))
    db.record_skip("A-R:2:0", "A-R", "kept", NOW - duration_ms("89d23h"))

    report = prune(db, NOW)

    assert [r[0] for r in db.conn.execute("SELECT action_id FROM skips")] == ["kept"]
    assert report.deleted["skips"] == 1
    db.close()


def test_closed_positions_go_90_days_after_they_close_and_open_ones_stay(tmp_path):
    db = open_db(tmp_path)
    with db.transaction():
        db.conn.executemany("INSERT INTO positions(position_id, char_id, key, state, opened_at, units, units_left, "
                            "cost_total, cost_left, closed_at) VALUES (?, 'A-R', 1, ?, 0, 1, 0, 10, 0, ?)",
                            [("old", "Completed", NOW - duration_ms("90d1h")), ("recent", "Completed", NOW - DAY_MS),
                             ("open", "Holding", None)])

    report = prune(db, NOW)

    assert [r[0] for r in db.conn.execute("SELECT position_id FROM positions ORDER BY position_id")] == ["open", "recent"]
    assert report.deleted["positions"] == 1
    db.close()


def test_the_lifetimes_ledger_keeps_2_days(tmp_path):
    from ahsync.engine.lifetimes import LifeFlow
    from ahsync.history.lifetime_store import GapSummary
    db = open_db(tmp_path)
    ends = (NOW - 2 * DAY_MS, NOW - 2 * DAY_MS - 1)                  # exactly 2 days old stays; a ms older goes
    with db.transaction():
        db.write_gaps(MARKET, "blizzard", [GapSummary((end - 3_600_000, end), {7: LifeFlow(sold=1.0)}, {}, {}) for end in ends])
    report = prune(db, NOW)
    assert (report.deleted["gap_flows"], report.deleted["gap_seen"]) == (1, 1)
    assert db.conn.execute("SELECT gap_end FROM gap_seen").fetchall() == [(ends[0],)]
    db.close()


def s27_world(tmp_path) -> tuple[Database, int, int, int]:
    """S27's history: Linen's hourly candles and sales on days 54 and 55, Silk's day 54; now is day 100, 01:00."""
    db = open_db(tmp_path)
    linen, silk, hour = item_key("Linen Cloth"), item_key("Silk Cloth"), 3_600_000
    day54, day55 = 54 * DAY_MS, 55 * DAY_MS
    db.upsert_candles("candles_h1", MARKET, [(linen, day54, 10, 12, 9, 11, 5), (linen, day54 + 23 * hour, 11, 15, 8, 13, 7),
                                             (linen, day55 + 10 * hour, 12, 12, 12, 12, 3), (silk, day54, 44, 44, 44, 44, 1)],
                      "blizzard")
    db.upsert_candles("candles_d1", MARKET, [(silk, day54, 40, 40, 40, 40, 2)], "ahf")
    with db.transaction():
        db.replace_sales_hours(MARKET, day54, day55 + 23 * hour, {linen: {day54 + 5 * hour: 2.0, day55 + 5 * hour: 3.0}})
    return db, linen, silk, 100 * DAY_MS + hour


def test_S27_the_clouds_prune_rolls_day_54s_hours_into_a_daily_candle_at_day_100_and_keeps_day_55(tmp_path):
    db, linen, silk, now = s27_world(tmp_path)
    report = prune(db, now, hourly_days=45)
    daily = "SELECT key, t / 86400000, open, high, low, close, qty, src FROM candles_d1 ORDER BY key, src"
    after = (db.conn.execute(daily).fetchall(), db.conn.execute("SELECT key, t FROM candles_h1").fetchall(),
             db.conn.execute("SELECT key, t / 86400000 FROM sales_h1").fetchall())
    assert after[0] == sorted([(linen, 54, 10, 15, 8, 13, 7, "blizzard"), (silk, 54, 40, 40, 40, 40, 2, "ahf"),
                               (silk, 54, 44, 44, 44, 44, 1, "blizzard")])
    assert after[1] == [(linen, 55 * DAY_MS + 10 * 3_600_000)] and after[2] == [(linen, 55)]
    assert (report.deleted["candles_h1"], report.deleted["sales_h1"]) == (3, 1)
    state = lambda: (db.conn.execute(daily).fetchall(), db.conn.execute("SELECT key, t FROM candles_h1").fetchall(),
                     db.conn.execute("SELECT key, t / 86400000 FROM sales_h1").fetchall())
    assert prune(db, now + 3_600_000, hourly_days=45).deleted["candles_h1"] == 0 and state() == after   # same cutoff
    db.set_meta(HOURLY_DONE, "")                                     # forced: the roll-up itself repeats harmlessly
    prune(db, now, hourly_days=45)
    assert state() == after
    prune(db, now + DAY_MS, hourly_days=45)                          # day 101: day 55 leaves the hourly window
    assert db.conn.execute("SELECT COUNT(*) FROM candles_h1").fetchone() == (0,)
    assert (linen, 55, 12, 12, 12, 12, 3, "blizzard") in db.conn.execute(daily).fetchall()
    db.close()


def test_S27_a_prune_without_hourly_days_keeps_day_54s_hours(tmp_path):
    db, _, _, now = s27_world(tmp_path)
    prune(db, now)                                                   # the desktop: the 90-day window
    assert db.conn.execute("SELECT COUNT(*) FROM candles_h1").fetchone() == (4,)
    assert db.conn.execute("SELECT COUNT(*) FROM sales_h1").fetchone() == (2,)
    db.close()


def test_S28_an_item_last_seen_on_day_54_stays_priced_on_day_100_through_its_daily_candle(tmp_path):
    db, linen, silk, now = s27_world(tmp_path)
    prune(db, now, hourly_days=45)
    assert linen in db.priced_keys(MARKET, 10 * DAY_MS) and silk in db.priced_keys(MARKET, 10 * DAY_MS)
    db.close()
