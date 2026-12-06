"""The Inventory page and its item details, built at refresh time (SPEC §3.5 Inventory, item detail).

This module only gathers inputs: your holdings and cost basis, the new plan, the recipes
behind its crafts and the items' intelligence. engine.inventory_view and engine.item_detail
make every number and label.
"""
from __future__ import annotations

from ahsync.engine.inventory_view import Holding, InventoryWorld, inventory_view
from ahsync.engine.lifetime_prices import Level
from ahsync.engine import disenchant, sizing
from ahsync.engine.de_table import DE_TABLE
from ahsync.engine.item_detail import DetailFacts, item_detail, vendor_text
from ahsync.engine.market_lines import BestWindow, LineFacts, Mat
from ahsync.engine.patterns import Window
from ahsync.engine.plan_views import ItemLook, ViewAction
from ahsync.engine.prices import beats_level
from ahsync.engine.profile import unpack
from ahsync.engine.views import COLUMN_HELP, round_half_up
from ahsync.export.market_lua import data_weeks
from ahsync.history.reads import ItemInfo
from ahsync.intel.contract import IntelWindow, ItemIntel, published_level
from ahsync.recommend.pages import DE_KIND
from ahsync.recommend.plan_pages import item_looks
from ahsync.state.reads import StateReader


def windows_of(windows: tuple[IntelWindow, ...]) -> tuple[Window, ...]:
    """Intelligence windows as engine windows.

    Args:
        windows: From ItemIntel.sell_windows.

    Returns:
        patterns.Window, same order; the score sum isn't stored, so it is 0.
    """
    return tuple(Window(w.start_slot, w.hours, 0.0, w.how_avg, w.weeks, w.best_slot) for w in windows)


def _best(windows: tuple[IntelWindow, ...], sell: bool, priced: Level) -> tuple[BestWindow, ...]:
    """Intelligence windows as the market lines' windows, only those that price better than the level (TT38, D105,
    W18, W19, W20).

    Args:
        windows: The item's windows of one side, best first.
        sell: Selling windows (their chance24) or buying ones (their found_share).
        priced: The item's price level and bounds (published_level).

    Returns:
        The BestWindows that beat the level (prices.beats_level, with how in thousandths as the addon reads it, and
        the expected price they show), same order.
    """
    side = "sell" if sell else "buy"
    return tuple(BestWindow(w.expected_price, w.start_slot, w.hours, w.weeks, w.chance24 if sell else w.found_share)
                 for w in windows
                 if beats_level(side, round_half_up(w.how_avg * 1000) / 1000, priced.level, priced.low, priced.high,
                               w.expected_price))


def de_mats(info: ItemInfo | None, stats: dict[int, ItemIntel], names: dict[int, str]) -> tuple[Mat, ...] | None:
    """The materials one disenchant of an item gives, at their prices now (TT39).

    Args:
        info: The item's catalog row.
        stats: Item key -> intelligence (the materials' cur).
        names: Material key -> name.

    Returns:
        The materials; None when the item can't be disenchanted.
    """
    if info is None or info.item_class not in DE_KIND or info.ilvl is None:
        return None
    row = disenchant.outcomes_for(DE_TABLE, info.quality, info.ilvl, DE_KIND[info.item_class])
    if row is None:
        return None
    return tuple(Mat(chance, lo, hi, names.get(key, str(key)), stats[key].cur if key in stats else None)
                 for key, chance, lo, hi in row[1])


def line_facts(s: ItemIntel, info: ItemInfo | None, mats: tuple[Mat, ...] | None, coverage30: int | None) -> LineFacts:
    """An item's market-line facts (D105).

    Args:
        s: Its intelligence.
        info: Its catalog row (the vendor price), or None.
        mats: de_mats's, or None.
        coverage30: The market's observed hours of the last 720.

    Returns:
        The LineFacts.
    """
    priced = published_level(s)
    return LineFacts(s.cur, s.cur_age_ms, s.med7, s.med14, s.med30, s.units_on_ah, s.supply7, s.supply14,
                     s.median_daily_supply, s.sell_chance, s.commodity, s.sell_through, s.sell_through_how,
                     _best(s.buy_windows, False, priced), _best(s.sell_windows, True, priced), mats,
                     vendor_text(info.vendor_sell if info else None, bool(info and info.vendor_src == "game")),
                     coverage30, data_weeks(s))


def detail_facts(look: ItemLook, s: ItemIntel, info: ItemInfo | None = None, lines: LineFacts | None = None
                 ) -> DetailFacts:
    """An item's detail facts from its intelligence and its catalog row.

    Args:
        look: Its name and quality.
        s: Its intelligence.
        info: Its catalog row (the vendor price and where it came from, BZ25); None when the catalog lacks it.
        lines: The market lines' facts (D105), or None.

    Returns:
        The DetailFacts.
    """
    return DetailFacts(look.name, look.quality, s.med30, s.trend7, s.sold_per_day, s.volume_source,
                       min(7, sum(s.days_by_source.values())), s.units_on_ah, s.listed_per_day, s.conf, s.seasonality,
                       unpack(s.how, s.how_weeks), unpack(s.sales_how, s.sales_weeks),
                       unpack(s.supply_how, s.supply_weeks), windows_of(s.sell_windows), s.observed_listing_turnover,
                       s.volume_kind, info.vendor_sell if info else None, bool(info and info.vendor_src == "game"),
                       lines, s.unseen_per_day)


def craft_uses(state: StateReader, char_ids: list[str], actions: list[ViewAction],
               names: dict[int, ItemLook]) -> dict[int, str]:
    """Which planned craft each reagent is for (D26).

    Args:
        state: Character state.
        char_ids: The market's characters.
        actions: The new plan.
        names: Item key -> look, for the products.

    Returns:
        Reagent key -> the product name (the first by name when several crafts use it).
    """
    planned = {(a.char_id, a.key) for a in actions if a.kind == "craft"}
    out: dict[int, str] = {}
    for recipe in state.known_recipes(char_ids):
        if recipe.product is None or not any((c, recipe.product) in planned for c in recipe.crafters):
            continue
        name = names[recipe.product].name if recipe.product in names else str(recipe.product)
        for key, _ in recipe.reagents:
            out[key] = min(out.get(key, name), name)
    return out


def transit_holdings(transit: list, paid: dict[int, tuple[int, int]]) -> list[Holding]:
    """Mail on its way as Inventory holdings, one per recipient and item (T22).

    Args:
        transit: engine.transit.Transit records.
        paid: Item key -> (units, total cost copper).

    Returns:
        Holdings in place "transit", their senders by name and the newest send time, by recipient then key.
    """
    grouped: dict[tuple[str, int], list] = {}
    for t in transit:
        grouped.setdefault((t.recipient, t.key), []).append(t)
    out = []
    for (recipient, key), records in sorted(grouped.items()):
        senders = " and ".join(sorted({r.sender.split("-")[0] for r in records}))
        out.append(Holding(recipient, "transit", key, sum(r.qty for r in records), False,
                           round_half_up(paid[key][1] / paid[key][0]) if key in paid else None, senders,
                           max(r.sent_at_ms for r in records)))
    return out


def _not_selling(keys: set[int], stats: dict[int, ItemIntel], post_value: str) -> frozenset[int]:
    """The held items the plan leaves out as not selling (SPEC §3.3.2 Full value, P8, R39).

    Args:
        keys: The held items.
        stats: Item key -> intelligence.
        post_value: Config post_value.

    Returns:
        Under "full" the keys sizing.not_selling names; none under "expected".
    """
    if post_value != "full":
        return frozenset()
    return frozenset(k for k in keys if k in stats and sizing.not_selling(
        stats[k].sold_units7, stats[k].unseen_per_day, stats[k].volume_kind, stats[k].expired_share))


def inventory_page(state: StateReader, char_ids: list[str], actions: list[ViewAction], stats: dict[int, ItemIntel],
                   items: dict[int, ItemInfo], offset_ms: int, coverage30: int | None = None,
                   post_value: str = "expected") -> dict:
    """The Inventory payload (SPEC §3.5 dashboard data).

    Args:
        state: Character state.
        char_ids: The market's characters.
        actions: The new plan (pending actions).
        stats: Item key -> intelligence.
        items: Item metadata.
        offset_ms: Local time minus UTC.
        coverage30: The market's observed hours of the last 720, for the details' market lines (D105).
        post_value: Config post_value: under "full" an item that never sold while its listings expired reads "Not
            selling: its listings expire" (sizing.not_selling, R39).

    Returns:
        {"rows", "tiles", "by_char", "characters" (engine.inventory_view), "details": {item key: item detail},
        "help"}.
    """
    paid = state.cost_basis()
    holdings = [Holding(c, where, key, qty, bound,
                        round_half_up(paid[key][1] / paid[key][0]) if key in paid else None)
                for c, where, key, qty, bound in state.holdings(char_ids)]
    holdings += transit_holdings(state.transit(char_ids), paid)                      # T22
    keys = {h.key for h in holdings}
    looks = item_looks(keys | {a.key for a in actions}, stats, items)
    values = {}
    for key in keys:
        s, info = stats.get(key), items.get(key)
        if s is not None and s.sell_value is not None:
            values[key] = s.sell_value
        elif info is not None and info.vendor_sell:
            values[key] = float(info.vendor_sell)
    world = InventoryWorld(actions, looks, {k: windows_of(stats[k].sell_windows) for k in keys if k in stats},
                           values, craft_uses(state, char_ids, actions, looks), state.item_rules(), offset_ms,
                           state.reserves(char_ids), _not_selling(keys, stats, post_value))
    view = inventory_view(holdings, world, char_ids)                                 # D75: by_char
    names = {k: i.name for k, i in items.items()}
    details = {str(k): detail_of(k, looks[k], stats, items, names, offset_ms, coverage30)
               for k in sorted(keys) if k in stats}
    return {**view, "details": details, "help": COLUMN_HELP}


def detail_of(key: int, look: ItemLook, stats: dict[int, ItemIntel], items: dict[int, ItemInfo], names: dict[int, str],
              offset_ms: int, coverage30: int | None) -> dict:
    """One item's detail as the dashboard shows it (D105): Inventory's, and the AI assistant's `item` (SPEC §3.8.3).

    Args:
        key: Item key; must be in stats.
        look: The item's ItemLook (item_looks).
        stats: Item key -> intelligence (the item's, and its disenchant materials' prices).
        items: Item metadata.
        names: Item key -> name (the disenchant materials').
        offset_ms: Local time minus UTC.
        coverage30: The market's observed hours of the last 720, for the market lines.

    Returns:
        engine.item_detail.item_detail's payload.
    """
    info = items.get(key)
    lines = line_facts(stats[key], info, de_mats(info, stats, names), coverage30)
    return item_detail(detail_facts(look, stats[key], info, lines), offset_ms)
