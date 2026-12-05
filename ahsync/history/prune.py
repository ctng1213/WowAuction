"""Retention policy (SPEC §3.2): 90 days of history, 30 days of order books, rule tombstones and closed positions 90 days,
the lifetimes' per-gap ledger 2 days (SPEC §2.4); in the cloud, hourly candles and sales 45 days, then daily candles (S27).

`cost_basis` and live item rules are kept until they no longer apply, so they
are never pruned here. The DB primitives live in db.py; this module only
decides the cutoffs.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from ahsync.clock import DAY_MS, HOUR_MS
from ahsync.db.sqlite import Database

BOOK_RETENTION_DAYS = 30
SOLD_HOURS_DAYS = 30          # sold prices by hour: the price level reads 30 days (SPEC §3.3, BZ68)
LEDGER_DAYS = 2               # the lifetimes' per-gap ledger: the open day and a late snapshot's replay (SPEC §2.4)
HOURLY_DONE = "hourly_pruned_before_ms"   # meta key: the hourly cutoff last applied; it moves once a UTC day (S27)
MS_TABLES = ("candles_h1", "candles_d1", "sales_h1", "posts", "purchases", "crafts", "disenchants", "auction_mail", "payouts",
             "untracked", "mail_sent",
             "skips", "actions", "gather_events")


@dataclass(frozen=True)
class PruneReport:
    """Rows deleted per table in one prune."""

    deleted: dict[str, int] = field(default_factory=dict)

    @property
    def total(self) -> int:
        """All rows deleted.

        Returns:
            The sum over tables.
        """
        return sum(self.deleted.values())


def hourly_cutoff_ms(now_ms: int, hourly_days: int) -> int:
    """Where the hourly rows end when they are kept fewer days than the rest (S27): whole UTC days only.

    Args:
        now_ms: Current time, UTC ms.
        hourly_days: Full UTC days of hourly rows kept before today.

    Returns:
        The start of the UTC day `hourly_days` before today, ms; hourly rows before it go.
    """
    return (now_ms // DAY_MS - hourly_days) * DAY_MS


def prune_hourly(db: Database, now_ms: int, hourly_days: int) -> dict[str, int]:
    """Roll the hourly candles past the hourly window into daily candles, then delete those hours (SPEC §3.2, S27).

    The daily candles keep an item seen only 46–90 days ago in the analysis (`priced_keys`, S28). Re-running it
    changes nothing: a daily candle already stored is kept. Finding the old hours scans both tables (they have no
    time index, S25), so it runs only when the cutoff has moved since the last run, once a UTC day.

    Args:
        db: The database.
        now_ms: Current time, UTC ms.
        hourly_days: Full UTC days of hourly candles and sales kept before today.

    Returns:
        Hourly rows deleted per table (`candles_h1`, `sales_h1`); none when the cutoff has not moved.
    """
    cutoff_ms = hourly_cutoff_ms(now_ms, hourly_days)
    if db.get_meta(HOURLY_DONE) == str(cutoff_ms):
        return {}
    db.roll_up_candles_before(cutoff_ms)
    deleted = {table: db.delete_before(table, cutoff_ms) for table in ("candles_h1", "sales_h1")}
    db.set_meta(HOURLY_DONE, str(cutoff_ms))
    return deleted


def prune(db: Database, now_ms: int, retention_days: int = 90, book_days: int = BOOK_RETENTION_DAYS,
          hourly_days: int | None = None) -> PruneReport:
    """Delete everything older than the retention windows, one transaction per table.

    A row exactly `retention_days` old is kept; anything older goes (S6).

    Args:
        db: The database.
        now_ms: Current time, UTC ms.
        retention_days: History window in days (config `retention_days`).
        book_days: Order-book window in days.
        hourly_days: Days of hourly candles and sales kept, rolled into daily candles after (the cloud's 45, S27);
            None keeps them the whole retention window (the desktop).

    Returns:
        Rows deleted per table.
    """
    hourly = prune_hourly(db, now_ms, hourly_days) if hourly_days is not None else {}
    cutoff_ms = now_ms - retention_days * DAY_MS
    deleted = {table: db.delete_before(table, cutoff_ms) + hourly.get(table, 0) for table in MS_TABLES}
    deleted["volume_d1"] = db.delete_before("volume_d1", cutoff_ms // DAY_MS)
    deleted["volume_cover"] = db.delete_before("volume_cover", cutoff_ms // DAY_MS)
    deleted["lifetimes_d1"] = db.delete_before("lifetimes_d1", cutoff_ms // DAY_MS)
    deleted["new_listings_d1"] = db.delete_before("new_listings_d1", cutoff_ms // DAY_MS)
    deleted["sold_prices_d1"] = db.delete_before("sold_prices_d1", cutoff_ms // DAY_MS)       # BZ52
    deleted["sold_prices_h1"] = db.delete_before("sold_prices_h1", now_ms - SOLD_HOURS_DAYS * DAY_MS)   # BZ68
    for table in ("gap_flows", "gap_seen"):                # only Ingest writes them; 2 days cover every re-fold
        deleted[table] = db.delete_before(table, now_ms - LEDGER_DAYS * DAY_MS)
    deleted["fetch_failures"] = db.delete_before("fetch_failures", cutoff_ms // HOUR_MS)
    deleted["observed_hours"] = db.delete_before("observed_hours", cutoff_ms // HOUR_MS)   # SRC16
    deleted["ahledger_rows"] = db.delete_before("ahledger_rows", cutoff_ms // 1000)        # its `updated` is in s
    deleted["scans"] = db.delete_scans_before(now_ms - book_days * DAY_MS)
    deleted["item_rules"] = db.delete_rule_tombstones_before(cutoff_ms)
    deleted["positions"] = db.delete_closed_positions_before(cutoff_ms)   # 90 days after they close (SPEC §3.2)
    with db.transaction():                                     # farming sessions: 90 days, like their events
        deleted["farming_sessions"] = db.delete_farming_sessions_before(cutoff_ms)
    return PruneReport(deleted)
