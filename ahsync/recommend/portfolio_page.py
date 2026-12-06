"""The Portfolio page's payload, built at the full refresh and at every re-plan (SPEC §3.5 Portfolio, §3.4D).

The view comes from engine.do_next_view (staged here, rendered at each request); this module only gathers its inputs from the run that was just
planned (the funded batches, the alternatives, the accounting), the evaluated positions (recommend.positions_pass),
item names and market activity, and the characters' gold. Nothing is selected again: the page shows what the run stored.
"""
from __future__ import annotations

from collections.abc import Sequence

from ahsync.config import Config, portfolio_settings
from ahsync.engine.allocation import PortfolioPlan
from ahsync.engine.do_next_view import DoNextInputs, ItemTimes, TimesWindow, stage
from ahsync.engine.portfolio import CharacterGold
from ahsync.engine.position_views import PositionView
from ahsync.engine.portfolio_view import PortfolioInputs
from ahsync.engine.eligibility import STALE_MS
from ahsync.engine.plan_views import decisions
from ahsync.export.market_lua import data_weeks
from ahsync.history.reads import ItemInfo
from ahsync.engine.views import round_half_up
from ahsync.intel.contract import IntelWindow, ItemIntel, published_level
from ahsync.recommend.plan_pages import item_looks
from ahsync.recommend.portfolio import price_ages


def prices_stale(stats: dict[int, ItemIntel], now_ms: int, built_ms: int) -> bool:
    """Whether the market's newest price is more than 24 h old (SPEC §3.4D.7 "Market data too old").

    Args:
        stats: Item key -> intelligence.
        now_ms: Now.
        built_ms: The intelligence's built_ms.

    Returns:
        True when no item has a price, or the freshest one is older than 24 h now.
    """
    ages = [age for age in price_ages(stats, now_ms, built_ms).values() if age is not None]
    return not ages or min(ages) > STALE_MS


def item_times(s: ItemIntel) -> ItemTimes:
    """An item's best times from its intelligence (SPEC §3.4D.11, DN12): its windows as the export carries them.

    Args:
        s: Its intelligence.

    Returns:
        The ItemTimes: its price now, its weeks of data (market_lua.data_weeks), its selling and buying windows,
        best first, each with its percentage, and the level, bounds and trend (tenths) the market file carries.
    """
    level = published_level(s)                     # the values the market file carries (EX25), so the hover
    return ItemTimes(s.cur, data_weeks(s), tuple(times_window(w, w.chance24) for w in s.sell_windows),   # prices
                     tuple(times_window(w, w.found_share) for w in s.buy_windows), level.level, level.low,  # as
                     level.high, None if s.trend7 is None else round_half_up(s.trend7 * 10))                # the addon


def times_window(w: IntelWindow, pct: float | None) -> TimesWindow:
    """One intelligence window as the best-times hover reads it.

    Args:
        w: The window.
        pct: Its percentage: a selling window's chance24, a buying window's found_share.

    Returns:
        The TimesWindow; its price is worked out at each request (do_next_view.window_price).
    """
    return TimesWindow(w.start_slot, w.hours, w.how_avg, w.weeks, w.best_slot, pct)


def portfolio_page(characters: list[tuple[str, int]], plan: PortfolioPlan | None,
                   action_ids: list[str], stats: dict[int, ItemIntel], items: dict[int, ItemInfo], now_ms: int,
                   offset_ms: int, cfg: Config, built_ms: int, positions: Sequence[PositionView] = (),
                   records: dict | None = None, ruled: frozenset[int] = frozenset()) -> dict:
    """The `portfolio` payload of one market, staged (SPEC §3.5 dashboard data, §3.4D.11).

    Args:
        characters: (character id, gold copper) on the market, sorted by id.
        plan: The run's plan; None without characters.
        action_ids: The plan's action ids, aligned with plan.actions (recommend.plan.plan_rows).
        stats: Item key -> intelligence.
        items: Item metadata.
        now_ms: The run's time.
        offset_ms: Local time minus UTC.
        cfg: Config (the portfolio settings, [budgets], high_risk_pct, post_lead_hours).
        built_ms: The intelligence's built_ms (price ages).
        positions: The market's evaluated positions and found stock (recommend.positions_pass.views).
        records: Item key -> your sell record (SPEC §3.3.3): the items not selling, "to decide"; None for none.
        ruled: Items with a rule (no_buy, ignore, keep): decided, so never "to decide" (as the addon and Rules).

    Returns:
        engine.do_next_view.stage's payload; the server renders it at each request (do_next_view.render).
    """
    keys = {p.key for p in positions}
    if plan is not None:
        cands = [*plan.funded, *(a.candidate for a in plan.alternatives)]
        keys |= {c.key for c in cands} | {k for c in cands for k, _ in c.inputs}
        keys |= {a.key for a in plan.actions}
    chars = tuple(CharacterGold(c, g, cfg.budgets.get(c)) for c, g in characters)
    page = PortfolioInputs(plan, chars, tuple(positions), tuple(action_ids), item_looks(keys, stats, items),
                           portfolio_settings(cfg), now_ms, offset_ms, prices_stale(stats, now_ms, built_ms),
                           cfg.high_risk_pct)
    flagged = {k for k, r in (records or {}).items() if r.not_selling and k not in ruled}
    times = {k: item_times(stats[k]) for k in sorted(keys) if k in stats}
    return stage(DoNextInputs(page, times, tuple(decisions(item_looks(flagged, stats, items, records=records))),
                              cfg.post_lead_hours, cfg.max_trend_total, cfg.post_value))
