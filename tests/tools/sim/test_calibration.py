"""Tests for tools/sim/calibration.py: the calibration statistics (plan sim-profiles.md M2)."""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "tools"))

from ahsync.engine.volume import Auction, IdBook  # noqa: E402
from ahsync.intel.contract import ItemIntel, MarketIntelligence  # noqa: E402
from sim.calibration import Calibration, clean_truth, demand_cv, listing_shape, table  # noqa: E402

H = 3_600_000
T0 = 1_795_000_000_000 // H * H
GEAR, CLOTH = 7001, 2589


def test_the_listing_shape_counts_positions_durations_and_quick_exits():
    books = [IdBook(T0, (Auction(1, GEAR, 1, 100, 4),)),
             IdBook(T0 + H, (Auction(1, GEAR, 1, 100, 4), Auction(2, GEAR, 1, 90, 4), Auction(3, GEAR, 1, 100, 3),
                             Auction(4, GEAR, 1, 120, 2), Auction(5, CLOTH, 1, 50, 3))),
             IdBook(T0 + 2 * H, (Auction(1, GEAR, 1, 100, 4), Auction(3, GEAR, 1, 100, 3)))]
    shape = listing_shape(books, {GEAR: "busy gear", CLOTH: "commodity"}, T0, T0 + 3 * H)
    busy = shape["busy gear"]
    # new: 2 at 90 (under the 100), 3 at 100 and 4 at 120 (both above the cheapest other, 2's 90); 2 and 4 gone next
    assert busy.new == 3 and (busy.under, busy.at, busy.above, busy.alone) == pytest.approx((1 / 3, 0, 2 / 3, 0))
    assert (busy.d24, busy.d8, busy.d2, busy.gone_first) == pytest.approx((1 / 3, 1 / 3, 1 / 3, 2 / 3))
    assert shape["commodity"].alone == 1.0 and shape["commodity"].gone_first == 1.0


def test_the_demand_cv_reads_the_engines_sales_per_8_hours(tmp_path):
    db = tmp_path / "h.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE sales_h1 (market TEXT, key INTEGER, t INTEGER, sold_per_hour REAL)")
    rows = [("m", GEAR, T0 + h * H, 2.0 if h < 8 else 0.0) for h in range(24)]            # 16, 0, 0 per 8 h window
    con.executemany("INSERT INTO sales_h1 VALUES (?, ?, ?, ?)", rows)
    con.commit()
    con.close()
    cv = demand_cv(db, {GEAR: "busy gear", CLOTH: "commodity"}, T0, T0 + 24 * H)
    assert cv["busy gear"] == pytest.approx((2 ** 0.5))                      # mean 16/3, sd 16·√2/3: CV √2
    assert cv["commodity"] is None


def test_the_clean_truth_follows_24_hour_cheapest_posts_against_the_read():
    item = ItemIntel(GEAR, 100, 1, H, 100, 100, 80, 120, 0.0, 48.0, 0.0, 0.0, "blizzard", {"blizzard": 7}, 100, 1,
                     0.5, False, 100.0, 60, 1, None, (), level=100, level_source="sold", level_units=40.0,
                     undercut_share=0.0)
    doc = MarketIntelligence("m", T0, T0, 1, {GEAR: item})
    books = [IdBook(T0, (Auction(9, GEAR, 1, 150, 4),)),
             IdBook(T0 + H, (Auction(9, GEAR, 1, 150, 4), Auction(1, GEAR, 1, 95, 4), Auction(2, GEAR, 1, 200, 4))),
             IdBook(T0 + 2 * H, (Auction(9, GEAR, 1, 150, 4), Auction(2, GEAR, 1, 200, 4)))]
    cells = clean_truth(books, lambda at: doc, {GEAR: "busy gear"}, T0, T0 + 3 * H)
    t = cells[("busy gear", "undercut", "0.9–1.0×")]                         # 95 c undercut the 150 c, 0.95× the level
    assert t.posts == 1 and t.sold == 1.0 and 0 < t.read <= 1                # gone from VERY_LONG in a linked gap
    assert len(cells) == 1                                                   # 200 c was not the cheapest
    rows = table(Calibration({}, {}, cells))
    assert any("busy gear | undercut | 0.9–1.0×" in r for r in rows)
