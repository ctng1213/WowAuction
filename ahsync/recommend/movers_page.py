"""The Sudden movers page's edge: the facts engine.movers_view stages (SPEC §3.3.7, §3.5 Sudden movers).

Reads what the page needs and nothing from the history's price tables: the summary's records and per-item
facts, the item names and qualities, the Gathering catalog's categories and the `recipes` table's products
for the Source tags, and how many days of hourly prices the market has (the summary's coverage, or the local
observations for a desktop-built one). The records themselves were made by the market analysis (P5).
"""
from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from ahsync.engine.gathering import catalog
from ahsync.engine.movers_view import NEED_DAYS, MoverFacts, source_tags, stage
from ahsync.engine.risers import DAY_MS
from ahsync.engine.views import item_quality
from ahsync.history.reads import ItemInfo
from ahsync.intel.contract import ItemIntel, MarketIntelligence
from ahsync.recommend.gathering_page import CATALOG_PATH, read_catalog

HOURS_PER_DAY = 24


def catalog_categories(path: Path = CATALOG_PATH) -> dict[int, tuple[str, ...]]:
    """Each Gathering catalog item's categories (SPEC §3.4E.1), for the Source tags.

    The Gathering page owns the catalog's Status line; a catalog that can't be read here only leaves every item
    without a gathered tag.

    Args:
        path: The catalog file.

    Returns:
        Item key -> its categories; empty when the file can't be read.
    """
    rows, _unread = read_catalog(path)
    kept, _skipped = catalog(rows)
    return {item.key: item.categories for item in kept}


def history_days(db: Any, source: MarketIntelligence, through_day: int) -> int:
    """Complete UTC days of hourly prices a market has, up to the newest complete day (SPEC §3.5 States; D116).

    Args:
        db: The database (observed_hours), read only for a desktop-built summary.
        source: The market's summary: a cloud one carries its observed hours (`coverage`).
        through_day: The newest complete day its records read.

    Returns:
        Days from the first observed hour's day to through_day, inclusive; 0 when nothing was observed. A
        desktop-built summary is counted over the last NEED_DAYS' largest window only, which is all the page
        compares it with.
    """
    if source.coverage:
        first_hour = min(start for start, _ in source.coverage)
    else:
        window = max(NEED_DAYS.values())
        by_src = db.observed_hours(source.market, (through_day - window + 1) * HOURS_PER_DAY,
                                   (through_day + 1) * HOURS_PER_DAY - 1)
        hours = [h for found in by_src.values() for h in found]
        if not hours:
            return 0
        first_hour = min(hours)
    return max(0, through_day - first_hour // HOURS_PER_DAY + 1)


def movers_page(db: Any, source: MarketIntelligence, stats: Mapping[int, ItemIntel], items: Mapping[int, ItemInfo],
                prices_ms: int, path: Path = CATALOG_PATH) -> dict:
    """The staged Sudden movers payload (SPEC §3.5 `movers`); the server renders it at each request.

    Args:
        db: The database (recipe_professions; observed_hours for a desktop-built summary).
        source: The market's summary as published: its schema, analysis time and coverage.
        stats: Item key -> intelligence, your scans since the summary applied (IU6): the records, `cur`,
            `sold_per_day` and the commodity flag.
        items: Item metadata (names, qualities).
        prices_ms: The time the prices are from, UTC ms.
        path: The Gathering catalog file.

    Returns:
        engine.movers_view.stage's payload.
    """
    through_day = source.built_ms // DAY_MS - 1
    categories, crafted = catalog_categories(path), db.recipe_professions()
    facts = [MoverFacts(key, items[key].name if key in items else f"item {key}", item_quality(key, items),
                        bool(s.commodity), s.sold_per_day, s.cur,
                        source_tags(categories.get(key, ()), crafted.get(key, ())), s.movers)
             for key, s in sorted(stats.items()) if s.movers]
    return stage(facts, source.schema_version, source.built_ms, history_days(db, source, through_day), prices_ms)
