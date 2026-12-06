"""The weekly plan, part 1: the sell plan for what you own (SPEC §3.4C.1).

For each item you hold it compares posting now, posting for each upcoming selling
window in the next 7 days, disenchanting and vendoring, and picks the best option
stack by stack. Posts are timed post_lead_hours before their window's best hour (or
now, when that has passed) and stay within the window's liquidity cap, a share of what
others list then (SPEC §3.4 Liquidity). Units no option can take within 7 days are a hold, flagged
and never planned. Pure: data in, numbers out; times are UTC ms, money copper.
"""
from __future__ import annotations

import math
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, replace

from ahsync.engine import fees, prices, sellprob, sizing
from ahsync.engine.capacity import liquidity_cap, slot_of, window_supply
from ahsync.engine.prices import MIN_HOURLY_CLOSES
from ahsync.engine.risers import Mover
from ahsync.engine.sell_record import Record, repriced, stacks_to_post

HOUR_MS = 3_600_000
DAY_MS = 86_400_000
WEEK_SLOTS = 168
TREND_CLAMP_PCT = 5.0          # SPEC §3.4C.1: trend7 is clamped to ±5% per day
OptionValue = Callable[[int, float], float]   # (option index, expected value) -> what choose_option maximizes


@dataclass(frozen=True)
class PlanSettings:
    """The config values the plan needs (passed in; no config file in the engine)."""

    post_lead_hours: int = 8           # config post_lead_hours
    max_supply_share: float = 0.5      # config max_supply_share
    max_supply_share_gear: float = 1.0 # config max_supply_share_gear: gear may double the market
    min_gear_units: int = 2            # config min_gear_units: gear always gets this many per window
    sell_window_hours: int = 8         # config sell_window_hours: the posting-now window
    horizon_days: int = 7
    default_undercut_share: float = 0.5
    default_sell_prob: float = 0.25
    reprice_step: float = 0.05         # config reprice_step: price cut per lowest expiry (SPEC §3.3.3)
    own_record_weight: float = 4       # config own_record_weight: the model's worth in posts
    default_sell_prob_cheapest: float = 0.5   # config default_sell_prob_cheapest: P without volume when cheapest
    window_margin: float = 0.15        # config window_margin: what an untrusted window must beat posting now by (R26)
    pattern_full_weeks: int = 6        # config pattern_full_weeks: weeks of data at which a window is fully trusted
    max_trend_total: float = 0.15      # config max_trend_total: the most the trend may move a forecast (TT7)
    post_value: str = "full"           # config post_value: "full" sizes posts by buyers (SPEC §3.3.2 Full value)
    buyer_share: float = 0.5           # config buyer_share: the share of a window's buyers your units may take
    max_relists: int = 2               # config max_relists: 24 h relists held stock may plan
    relist_margin: float = 0.10        # config relist_margin: what a relist must still pay, a share of the sale
    falling_trend_pct: float = -1.0    # config falling_trend_pct: % a day at or under which an item is falling
    min_window_gain: float = 0.02      # config min_window_gain: what a window must beat posting now by under "full"


@dataclass(frozen=True)
class PlanWindow:
    """A selling window as hours of the week (UTC, slot 0 = Mon 00:00)."""

    start_slot: int
    hours: int
    best_slot: int
    weeks: int                     # weeks of data behind it (IntelWindow.weeks): how far it is trusted (R26)


@dataclass(frozen=True)
class Lot:
    """Unbound units of one item on one character (bags, bank and mail together)."""

    char_id: str
    key: int
    qty: int


@dataclass(frozen=True)
class SellFacts:
    """What the sell plan knows about one item: market intelligence plus your values for it."""

    key: int
    level: int | None                              # the price level (SPEC §3.3): what the item is worth now
    trend7: float                                  # % per day
    post_price: int | None                         # the posting-now price
    sold_per_day: float | None
    listed_per_day: float | None
    ref_stack: int
    how: tuple[float, ...]                         # 168 price ratios
    sales_how: tuple[float, ...]                   # 168 sales ratios
    windows: tuple[PlanWindow, ...]                # best first
    book: tuple[tuple[int, int, int, int], ...] | None   # (price, stack, band, count) of other sellers
    cur: int | None
    cur_qty: int | None
    vendor_sell: int                               # copper per unit
    de_value: float | None = None                  # disenchant EV per unit when a character can, float copper
    de_char: str | None = None                     # who disenchants it
    paid_each: float = 0.0                         # your cost basis per unit; 0 for found items
    supply_now: int | None = None                  # others' listed units now; None when never seen
    supply_how: tuple[float, ...] = ()             # 168 listed-supply ratios; () when there is no pattern
    gear: bool = False                             # a weapon or armor: the lenient gear cap (SPEC §3.4 Liquidity)
    conf: int = 0                                  # confidence % of the item's numbers (SPEC §3.3.5)
    record: Record | None = None                   # your own sell record (SPEC §3.3.3); None without one
    low: int | None = None                         # the level's low bound, copper (SPEC §3.3): a forecast's floor, and
                                                   # buying below it is cheap (§3.4D.3, R35)
    high: int | None = None                        # the level's high bound, copper: a forecast's ceiling (TT51)
    buy_windows: tuple[PlanWindow, ...] = ()       # buying windows, cheapest first (Buy for later, §3.4D.3)
    closes_30d: int | None = None                  # hourly closes in 30 days; thin data has posting now only (PF30)
    undercut_share: float | None = None            # the document's measured u(p) (BZ29); None for the default
    commodity: bool = False                        # seen in Blizzard's commodities list: a buyer takes any number of
                                                   # an auction's units, so a flip buys lots, not whole auctions (R30)
    own_listed: tuple[tuple[int, int | None], ...] = ()   # your auctions listed now: (units, end ms or None if
                                                   # unknown); they fill the caps of the windows they overlap (R31)
    sold_curve: tuple[int, ...] | None = None      # the level's sold curve (SPEC §3.3 Bounds): a post priced above
                                                   # the hour's level reads the price acceptance (§3.3.2, P28)
    sales_profile: str | None = None               # "busy" gets the demand spread (§3.3.2, P31, P32)
    movers: tuple[Mover, ...] = ()                 # its sudden movers (SPEC §3.3.7): a faller keeps "expected" (P7)
    not_selling: bool = False                      # watched, never sold, nearly all expired: not planned under
                                                   # "full" (sizing.not_selling, P8)


@dataclass(frozen=True)
class PlanAction:
    """One planned action: a post, a disenchant, a vendor sale, a hold (flagged, never planned), or a chain step
    (a buy, a craft, or mail between your characters)."""

    kind: str                     # "post" | "de" | "vendor" | "hold" | "buy" | "craft" | "mail"
    char_id: str
    key: int
    qty: int
    price: int | None             # each, copper (posts and vendor sales)
    at_ms: int                    # when to act
    window_start_ms: int | None   # posts: the target selling window
    window_end_ms: int | None
    peak_ms: int | None           # posts for a window: its best hour
    p: float | None               # chance it sells over its window (posts)
    expected: float               # expected value of the action, float copper
    net: float                    # expected − what you paid
    duration_h: int | None = None # posts: auction duration
    chain: str | None = None      # links a buy to its follow-up post, e.g. "flip:2589" (SPEC §3.4 expected net)
    source: str | None = None     # buys: "vendor" or "ah" (D41)
    to_char: str | None = None    # mail: the character it goes to (C22); char_id is the sender
    paid: float = 0.0             # what net takes off for the units, float copper; 0 for an action whose chain's net
                                  # sits on another action (SPEC §3.5 paid, EX22)
    # Timed mat buys (SPEC §3.4B When mats are bought, TB7-TB14). On a chain's AH buy whose units are not all cheap now:
    limit_price: int | None = None    # the target, the mat's med7, copper
    buy_timing: str | None = None     # "w": waits for the target; "g": gave up, buy now at any price
    cheap_times: int | None = None    # the evidence: dear spells that came back in 7 days, and their median hours
    cheap_wait_h: int | None = None
    stock_uses: int | None = None     # a cooldown recipe's stock buy: the further uses it is for (TB3, CD44)
    net_target: float | None = None   # on a chain's craft with a waiting buy: its net if those units are bought at target
    relists: int = 0              # posts: 24 h relists planned before the sale (SPEC §3.3.2 Full value, R38)
    value_kind: str = "expected"  # posts: "full" (every unit sells) or "expected" (E_post: "expected" mode, a falling
                                  # item, and every action not yet sized by buyers)


@dataclass(frozen=True)
class PostOption:
    """One way to post: now, or for one occurrence of a selling window."""

    at_ms: int                     # post time
    hours: tuple[int, ...]         # clock hours its chance runs over
    price: int
    window: tuple[int, int, int] | None   # (start ms, end ms, best ms), or None for posting now
    cap: int                       # liquidity cap in units
    duration_h: int
    weeks: int = 0                 # the window's weeks of data; 0 for posting now (R26)
    cap_key: int | None = -1       # its capacity group's key (window_id); -1 until post_options groups it (R32)



def occurrences(windows: Sequence[PlanWindow], now_ms: int, horizon_days: int) -> list[tuple[int, int, int, int]]:
    """The windows' occurrences that haven't ended and start within the horizon.

    Args:
        windows: Selling windows.
        now_ms: Now.
        horizon_days: Plan length in days.

    Returns:
        (start ms, end ms, best-hour ms, the window's weeks of data) per occurrence, by start (ties: best hour,
        then weeks).
    """
    now_h, end_h = now_ms // HOUR_MS, now_ms // HOUR_MS + horizon_days * 24
    found = []
    for w in windows:
        start = now_h + (w.start_slot - slot_of(now_h)) % WEEK_SLOTS
        if start - WEEK_SLOTS + w.hours > now_h:          # the previous occurrence is still running
            start -= WEEK_SLOTS
        while start < end_h:
            best = start + (w.best_slot - w.start_slot) % WEEK_SLOTS
            found.append((start * HOUR_MS, (start + w.hours) * HOUR_MS, best * HOUR_MS, w.weeks))
            start += WEEK_SLOTS
    return sorted(found, key=lambda o: (o[0], o[2], o[3]))


def slot_price(level: int, how_best: float, trend7: float, days_ahead: float, max_trend_total: float,
               low: int | None = None, high: int | None = None) -> int:
    """Expected price at a window's best hour: level × how × trend factor, within the bounds (SPEC §3.4C.1, TT6, TT7,
    TT51).

    The trend factor is 1 + trend7 ÷ 100 × days ahead, with trend7 clamped to ±5% a day and the factor
    clamped to 1 ± max_trend_total, so a week of thin data can't move a forecast 35%. The result is then kept
    within the level's bounds (SPEC §3.3): a sold level with a curve can forecast up to what its dearest tenth
    sold at; any other level is its own ceiling.

    Args:
        level: The price level (SPEC §3.3), copper.
        how_best: Price ratio of the best hour.
        trend7: % per day, clamped to ±5.
        days_ahead: Days from now to the best hour.
        max_trend_total: Config max_trend_total, a fraction (0.15).
        low: The level's low bound, copper; None for none.
        high: The level's high bound, copper; None for none.

    Returns:
        Copper, rounded half up, then raised to low and lowered to high where known (prices.forecast).
    """
    trend = max(-TREND_CLAMP_PCT, min(TREND_CLAMP_PCT, trend7))
    factor = max(1 - max_trend_total, min(1 + max_trend_total, 1 + trend / 100 * days_ahead))
    return prices.forecast(level, how_best, factor, low, high)


def thin(f: SellFacts) -> bool:
    """Whether an item has too few hourly closes to forecast a window (SPEC §3.3.4, PF30).

    Args:
        f: The item.

    Returns:
        True when its count is known and below MIN_HOURLY_CLOSES; an unknown count is not thin.
    """
    return f.closes_30d is not None and f.closes_30d < MIN_HOURLY_CLOSES


def post_options(f: SellFacts, now_ms: int, s: PlanSettings, thin_windows: bool = False) -> list[PostOption]:
    """Posting now and posting for each upcoming window occurrence, with their caps.

    Thin data earns no deferral (PF30): an item with fewer than MIN_HOURLY_CLOSES closes has posting now only,
    unless thin_windows asks for its windows anyway (a buy for later, which exists only for its window and is
    then excluded "Forecast too uncertain").

    Args:
        f: The item.
        now_ms: Now.
        s: Settings.
        thin_windows: Keep the windows of a thin item.

    Returns:
        The options that have hours left to sell in.
    """
    out = []
    if f.post_price is not None:
        hours = tuple(sellprob.posting_now_window(now_ms, s.sell_window_hours))
        out.append(PostOption(now_ms, hours, record_price(f, f.post_price, s), None, _cap(f, hours, now_ms, s),
                           fees.shortest_duration_covering(s.sell_window_hours)))
    if f.level is None or (thin(f) and not thin_windows):
        return out
    for start, end, best, weeks in occurrences(f.windows, now_ms, s.horizon_days):
        post = max(best - s.post_lead_hours * HOUR_MS, now_ms)
        hours = tuple(sellprob.planned_window(post, end, now_ms))    # never empty: occurrences haven't ended
        price = record_price(f, slot_price(f.level, f.how[slot_of(best // HOUR_MS)], f.trend7, (best - now_ms) / DAY_MS,
                                           s.max_trend_total, f.low, f.high), s)
        covering = -(-(best + HOUR_MS - post) // HOUR_MS)      # the listing stays up through the best hour
        out.append(PostOption(post, hours, price, (start, end, best), _cap(f, hours, now_ms, s),
                           fees.shortest_duration_covering(covering), weeks))
    return capacity_groups(out, f.own_listed)


def capacity_groups(opts: list[PostOption], own_listed: Sequence[tuple[int, int | None]]) -> list[PostOption]:
    """Options whose hours overlap share one cap (SPEC §3.4 Liquidity, R31, R32).

    Auctions listed at the same time compete for the same buyers, so the options are joined into groups wherever
    their hours overlap, and each group's cap is the smallest of its options' caps, less your units already listed
    during it (an auction of yours counts against every group that starts before it ends).

    Args:
        opts: The options, posting now first, then in time order.
        own_listed: Your auctions listed now: (units, end ms or None when unknown, which counts as still listed).

    Returns:
        The options in the same order, each with its group's cap and key: the first member's window start, or None
        when the group holds posting now.
    """
    group = list(range(len(opts)))
    spans = [(o.hours[0], o.hours[-1]) for o in opts]
    for i, (first, last) in enumerate(spans):
        for j in range(i):
            if first <= spans[j][1] and spans[j][0] <= last and group[i] != group[j]:
                old = group[i]
                group = [group[j] if g == old else g for g in group]
    out = []
    for i, o in enumerate(opts):
        members = [k for k, g in enumerate(group) if g == group[i]]
        start_ms = min(spans[k][0] for k in members) * HOUR_MS
        mine = sum(units for units, end in own_listed if end is None or end > start_ms)
        cap = max(0, min(opts[k].cap for k in members) - mine)
        head = opts[members[0]]
        out.append(replace(o, cap=cap, cap_key=head.window[0] if head.window else None))
    return out


def _cap(f: SellFacts, hours: Sequence[int], now_ms: int, s: PlanSettings) -> int:
    """The liquidity cap of one window: a share of others' listed units in it (SPEC §3.4 Liquidity, R14, R17, R18).

    Gear may double the market and always gets min_gear_units; materials keep max_supply_share and one stack. Sized
    by buyers (SPEC §3.3.2 Full value) the same cap is only a ceiling: the buyer cap decides whether anything posts
    (the user, 2026-12-05).

    Args:
        f: The item.
        hours: The window's clock hours.
        now_ms: Now.
        s: Settings.

    Returns:
        Units.
    """
    listed = window_supply(f.supply_now, f.supply_how, now_ms // HOUR_MS, hours)
    if f.gear:
        return liquidity_cap(listed, s.max_supply_share_gear, max(f.ref_stack, s.min_gear_units))
    return liquidity_cap(listed, s.max_supply_share, f.ref_stack)


def sized_by_buyers(f: SellFacts, s: PlanSettings) -> bool:
    """Whether an item's posts are sized by buyers and valued in full (SPEC §3.3.2 Full value, decision 8, P7).

    Args:
        f: The item.
        s: Settings (post_value, falling_trend_pct).

    Returns:
        True under post_value "full" unless the item is falling (sizing.falling); a falling item keeps the
        liquidity cap and E_post.
    """
    return s.post_value == "full" and not sizing.falling(f.trend7, f.movers, s.falling_trend_pct)


def competitors(f: SellFacts) -> list[tuple[int, float, int]] | None:
    """Other sellers' auctions as the queue reads them (SPEC §3.3.2).

    Args:
        f: The item.

    Returns:
        (unit price, units, band) per auction group of the book; None without a book.
    """
    return None if f.book is None else [(p, float(stack * count), band) for p, stack, band, count in f.book]


def units_below(f: SellFacts, price: int, after_h: float) -> float:
    """Others' units at or under a price that are still listed after a time (SPEC §3.3.2 Full value, P3, SZ2).

    Args:
        f: The item.
        price: The post's unit price, copper.
        after_h: Hours from now to the post: a listing whose band midpoint (or unknown band) outlasts it counts.

    Returns:
        Units, float (sellprob.ahead_of's count: equal prices count; without a book, the cheapest block).
    """
    ahead = sellprob.ahead_of(competitors(f), price, f.cur, f.cur_qty)
    return sum(c.units for c in ahead if sellprob.BAND_MIDPOINT_H.get(c.band, math.inf) > after_h)


def post_chance(f: SellFacts, price: int, qty: int, hours: Sequence[int], own_ahead: float,
                s: PlanSettings, after_h: float = 0.0) -> float:
    """P that qty units posted at price sell over the window's hours (SPEC §3.3.2).

    Your own units already planned for the same window are ahead of you in the queue.

    Args:
        f: The item.
        price: Unit price.
        qty: Units posted.
        hours: The window's clock hours.
        own_ahead: Your units already planned for this window.
        s: Settings.
        after_h: Hours from now to the post: only the listings still up then are ahead of it, as units_below
            counts them (P36); 0 for posting now.

    Returns:
        P' in [0, 1]: the simulation, averaged over the demand spread for busy gear (P31, P32), its
        demand cut by the price acceptance above the hour's level (P28; when
        sales are unknown, the default chance for the post's position, sellprob.default_chance, P25) blended with
        your own record when there is one (SPEC §3.3.3, O1, O2).
    """
    if f.sold_per_day is None:
        p = sellprob.default_chance(price, sellprob.cheapest_other(f.book, f.cur), s.default_sell_prob,
                                    s.default_sell_prob_cheapest)
        return _with_record(f, p, s)
    ahead = tuple(c for c in sellprob.ahead_of(competitors(f), price, f.cur, f.cur_qty)
                  if sellprob.BAND_MIDPOINT_H.get(c.band, math.inf) > after_h)
    if own_ahead:
        ahead = ahead + (sellprob.Competitor(price, own_ahead, 0),)
    u = s.default_undercut_share if f.undercut_share is None else f.undercut_share
    acc = sellprob.Acceptance(f.level, f.sold_curve, f.how, f.sales_profile)
    demand = sellprob.accepted_demand(hours, f.sales_how, price, acc)
    queue = sellprob.QueueInputs(f.sold_per_day, f.listed_per_day or 0.0, u, demand, qty, ahead,
                                 sellprob.demand_spread(acc))
    return _with_record(f, sellprob.simulate(queue), s)


def _with_record(f: SellFacts, p: float, s: PlanSettings) -> float:
    """P blended with the item's own record (SPEC §3.3.3).

    Args:
        f: The item.
        p: The model's P.
        s: Settings.

    Returns:
        P' = (k·P + s) ÷ (k + s + x); P without a record.
    """
    if f.record is None:
        return p
    return sellprob.with_record(p, f.record.sold, f.record.expired, s.own_record_weight)


def record_price(f: SellFacts, price: int, s: PlanSettings) -> int:
    """A planned price after the item's record (SPEC §3.3.3 price, O11-O13).

    Args:
        f: The item.
        price: The plan's price, copper.
        s: Settings.

    Returns:
        The price unchanged without a streak or an undercut expiry; else lowered 5% per streak step,
        capped below the cheapest other listing after an undercut, never below what vendoring or
        disenchanting pays after the cut.
    """
    r = f.record
    if r is None or (r.streak == 0 and not r.undercut_last):
        return price
    floor = math.ceil(alternative(f)[1] / (1 - fees.AH_CUT))
    cap = f.cur - 1 if r.undercut_last and f.cur else None
    return repriced(price, r.streak, s.reprice_step, floor, cap)


def alternative(f: SellFacts) -> tuple[str, float]:
    """The best way to get value without posting: disenchant or vendor (SPEC §3.4C.1).

    Args:
        f: The item.

    Returns:
        ("de" | "vendor", value per unit, float copper); ("hold", 0.0) when neither pays anything.
    """
    if f.de_value is not None and f.de_char is not None and f.de_value > f.vendor_sell:
        return "de", f.de_value
    if f.vendor_sell > 0:
        return "vendor", float(f.vendor_sell)
    return "hold", 0.0


def required_uplift(weeks: int, s: PlanSettings) -> float:
    """How much more than posting now a window must pay, by how trusted its pattern is (SPEC §3.4C.1, R26).

    Args:
        weeks: The window's weeks of data.
        s: Settings (window_margin, pattern_full_weeks).

    Returns:
        window_margin × (1 − min(1, weeks ÷ pattern_full_weeks)), a fraction: 0.125 at 1 week, 0 from 6 weeks.
    """
    return s.window_margin * (1 - min(1.0, weeks / s.pattern_full_weeks))


def choose_option(opts: Sequence[PostOption], scored: Sequence[tuple[int, float, float]],
                  s: PlanSettings, value: OptionValue | None = None,
                  min_gain: float = 0.0) -> tuple[int, float, float] | None:
    """The best option with room, where a window must beat posting now by its required uplift (SPEC §3.4C.1, R26).

    A window is eligible only when E_window ≥ E_now + max(required_uplift(weeks), min_gain) × |E_now|, which is
    E_now × (1 + uplift) for the usual E_now ≥ 0; E_now is posting now's value for the same units.
    Without a posting-now option with room, windows compete among themselves. The trust gate always reads the
    raw values; `value` only changes which eligible option wins (the portfolio's timing premium,
    SPEC §3.4D.2: trust and time both apply, PF20).

    Args:
        opts: The post options.
        scored: (option index, value, P) of each option with room, in option order: expected values, or full
            values under "full" (SPEC §3.3.2 Full value).
        s: Settings.
        value: (option index, value) -> what to maximize; None maximizes the value.
        min_gain: The least uplift any window needs: min_window_gain under "full" (P9, R37), else 0.

    Returns:
        The eligible option with the highest value (ties: the earlier option); None when none has room.
    """
    now = next((e for i, e, _ in scored if opts[i].window is None), None)
    best, best_value = None, 0.0
    for i, e, p in scored:
        uplift = max(required_uplift(opts[i].weeks, s), min_gain)
        if now is not None and opts[i].window is not None and e < now + uplift * abs(now):
            continue
        v = e if value is None else value(i, e)
        if best is None or v > best_value:
            best, best_value = (i, e, p), v
    return best


def _best_post(f: SellFacts, opts: list[PostOption], used: list[float], qty: int, now_ms: int,
               s: PlanSettings, value: OptionValue | None = None) -> tuple[int, float, float] | None:
    """The best option for one more stack, within its window's cap (choose_option, R26).

    Args:
        f: The item.
        opts: The post options.
        used: Units already planned per option.
        qty: The stack.
        now_ms: Now: a later window's queue holds only the listings still up at its post time (P36).
        s: Settings.
        value: choose_option's value; None for the expected value.

    Returns:
        (option index, expected value, P); None when no option has room.
    """
    scored = []
    for i, o in enumerate(opts):
        if used[i] + qty > o.cap:
            continue
        p = post_chance(f, o.price, qty, o.hours, used[i], s, (o.at_ms - now_ms) / HOUR_MS)
        deposit = fees.deposit_copper(f.vendor_sell, qty, o.duration_h)
        scored.append((i, sellprob.expected_post(p, qty, o.price, max(alternative(f)[1], 0.0), deposit), p))
    return choose_option(opts, scored, s, value)


def window_id(opt: PostOption) -> int | None:
    """The key an option's units are counted under in the capacity ledger.

    Args:
        opt: A post option.

    Returns:
        Its capacity group's key once post_options has grouped it (R32); else its window's start ms, None for
        posting now.
    """
    if opt.cap_key != -1:
        return opt.cap_key
    return opt.window[0] if opt.window else None


@dataclass(frozen=True)
class StackChoice:
    """Where one stack of an item you hold goes (SPEC §3.4C.1 allocation): a post option, or no post."""

    char_id: str
    qty: int
    option: int | None             # index into post_options; None when no post pays (hold, disenchant or vendor)
    expected: float                # the post's expected value, float copper; 0 without a post
    p: float                       # the post's chance to sell; 0 without a post
    alt_kind: str = ""             # without a post: "hold", "de" or "vendor"
    alt_value: float = 0.0         # without a post: what the stack fetches that way, float copper (0 for a hold)
    value_kind: str = "expected"   # a post's money: "full" (sized by buyers) or "expected" (E_post)
    relists: int = 0               # a post: 24 h relists planned (R38)
    duration_h: int | None = None  # a post: its auction length when not the option's (a 24 h relist rung, R38, R39)


def full_room(f: SellFacts, o: PostOption, used: float, now_ms: int, s: PlanSettings) -> int:
    """Units an option may still take when sized by buyers: both caps, less your units planned (SPEC §3.3.2, P2, P3).

    Args:
        f: The item, with a known sales rate.
        o: The option; its cap is the liquidity cap, its floor a ceiling only.
        used: Units already planned in its capacity group (they count as below its price, P3).
        now_ms: Now.
        s: Settings.

    Returns:
        min(buyer cap, cap − used), at least 0.
    """
    acc = sellprob.Acceptance(f.level, f.sold_curve, f.how, f.sales_profile)
    window_buyers = sizing.buyers(f.sold_per_day or 0.0, o.hours, f.sales_how, o.price, acc)
    below = units_below(f, o.price, (o.at_ms - now_ms) / HOUR_MS) + used
    return sizing.both_caps(sizing.buyer_cap(window_buyers, below, s.buyer_share), int(o.cap - used))


@dataclass(frozen=True)
class ItemRun:
    """One item's sell plan under full value: what every post of it reads (SPEC §3.3.2 Full value)."""

    f: SellFacts
    opts: tuple[PostOption, ...]
    s: PlanSettings
    now_ms: int
    value: OptionValue | None = None   # choose_option's value (the portfolio's timing premium)
    ladder: sizing.Rung | None = None  # posting now goes up as 24 h auctions of this rung (item_rung); None: 8 h


def _now_index(opts: Sequence[PostOption]) -> int | None:
    """The posting-now option's index, or None without one.

    Args:
        opts: The post options.

    Returns:
        The index of the first option without a window.
    """
    return next((k for k, o in enumerate(opts) if o.window is None), None)


def _best_full(run: ItemRun, used: list[float], qty: int) -> StackChoice | None:
    """The best option for up to one stack sized by buyers, the stack split to its room (SPEC §3.3.2, P9, S4, R36).

    Options are compared as if each took the whole stack (the full value per unit decides, with min_window_gain);
    the one chosen takes as many units as its room allows. Under the ladder posting now is left to relist_post.

    Args:
        run: The item's run.
        used: Units already planned per option.
        qty: The stack.

    Returns:
        A post StackChoice (char_id left empty for the caller), or None when no option has room.
    """
    f, opts, s = run.f, run.opts, run.s
    skip = _now_index(opts) if run.ladder else None
    room = {i: 0 if i == skip else min(qty, full_room(f, o, used[i], run.now_ms, s)) for i, o in enumerate(opts)}
    scored = [(i, sizing.full_post(qty, o.price, 0, 0), 0.0) for i, o in enumerate(opts) if room[i] >= 1]
    best = choose_option(opts, scored, s, run.value, s.min_window_gain)
    if best is None:
        return None
    i, o = best[0], opts[best[0]]
    units = room[i]
    p = post_chance(f, o.price, units, o.hours, used[i], s, (o.at_ms - run.now_ms) / HOUR_MS)
    return StackChoice("", units, i, sizing.full_post(units, o.price, 0, 0), p, value_kind="full")


def relist_post(run: ItemRun, used: list[float], qty: int) -> StackChoice | None:
    """A posting-now 24 h post with up to max_relists relists (SPEC §3.3.2, P4, P5, R38).

    Without the ladder it is only for held stock posting now sized none of (P4), so an 8 h and a 24 h auction of
    the item never go up together; under the ladder every posting-now post is one, sized by the buyers left over
    its span (your units planned count as below its price).

    Args:
        run: The item's run.
        used: Units already planned per option.
        qty: The stack.

    Returns:
        The post (char_id left empty), or None: no posting-now option, units of it already planned there without
        the ladder, no rung sizing a unit within its liquidity room, a relist rung failing the relist gate, or a
        value per unit not above disenchanting or vendoring.
    """
    i = _now_index(run.opts)
    if i is None or (used[i] and run.ladder is None):
        return None
    rungs = [run.ladder] if run.ladder else sizing.ladder(len(run.opts[i].hours), run.s.max_relists)[1:]
    return _rung_post(run, used, qty, i, rungs)


def _rung_post(run: ItemRun, used: list[float], qty: int, i: int, rungs: Sequence[sizing.Rung]) -> StackChoice | None:
    """The 24 h post of the first rung that sizes a unit, if its gate and value hold (SPEC §3.3.2, P4, P5).

    Args:
        run: The item's run.
        used: Units already planned per option.
        qty: The stack.
        i: The posting-now option's index.
        rungs: The rungs tried, in order.

    Returns:
        The post (char_id left empty), or None.
    """
    f, s = run.f, run.s
    o, fallback = run.opts[i], alternative(f)[1]
    acc = sellprob.Acceptance(f.level, f.sold_curve, f.how, f.sales_profile)
    found = sizing.relist_rung(f.sold_per_day or 0.0, o.hours[0], rungs, f.sales_how, o.price, acc,
                               units_below(f, o.price, 0.0) + used[i], s.buyer_share)
    units = 0 if found is None else min(found[1], qty, int(o.cap - used[i]))
    if found is None or units < 1:
        return None
    rung = found[0]
    deposit = fees.deposit_copper(f.vendor_sell, units, sizing.RELIST_HOURS)
    if rung.relists and not sizing.relist_gate(units, o.price, deposit, fallback, s.max_relists, s.relist_margin):
        return None
    full = sizing.full_post(units, o.price, rung.relists, deposit)
    if full / units <= fallback:
        return None
    p = post_chance(f, o.price, units, range(o.hours[0], o.hours[0] + sizing.RELIST_HOURS), used[i], s)
    return StackChoice("", units, i, full, p, value_kind="full", relists=rung.relists,
                       duration_h=sizing.RELIST_HOURS)


def item_rung(run: ItemRun, used: list[float], held: int) -> sizing.Rung | None:
    """The rung an item's posting now takes, decided once from everything held (the user, 2026-12-05; R38).

    Posting now goes up as 24 h auctions of one rung when that rung (the first that sizes a unit) sizes more of the
    held units than posting now's 8 h window does; every posting-now post of the item then uses that rung, so an 8 h
    auction and 24 h ones, or two rungs, never go up together.

    Args:
        run: The item's run, ladder None.
        used: Units already planned per option.
        held: Units of it you hold.

    Returns:
        The rung, or None for 8 h posts.
    """
    i = _now_index(run.opts)
    if i is None:
        return None
    post = _rung_post(run, used, held, i, sizing.ladder(len(run.opts[i].hours), run.s.max_relists)[1:])
    if post is None or post.qty <= full_room(run.f, run.opts[i], used[i], run.now_ms, run.s):
        return None
    return sizing.Rung(sizing.RELIST_HOURS * (post.relists + 1), post.relists)


def unknown_post(f: SellFacts, opts: Sequence[PostOption], used: list[float], s: PlanSettings) -> StackChoice | None:
    """One unit for 24 h at the posting-now price, for held stock whose sales rate is unknown (SPEC §3.3.2, P8, R39).

    Args:
        f: The item, sales rate unknown.
        opts: The post options.
        used: Units already planned per option.
        s: Settings.

    Returns:
        The post (char_id left empty), or None without a posting-now option with room, or when vendoring or
        disenchanting pays at least as much.
    """
    i = next((k for k, o in enumerate(opts) if o.window is None and used[k] + 1 <= o.cap), None)
    if i is None or opts[i].price * (1 - fees.AH_CUT) <= alternative(f)[1]:
        return None
    o = opts[i]
    p = post_chance(f, o.price, 1, range(o.hours[0], o.hours[0] + sizing.RELIST_HOURS), used[i], s)
    return StackChoice("", 1, i, sizing.full_post(1, o.price, 0, 0), p, value_kind="full",
                       duration_h=sizing.RELIST_HOURS)


def stack_choices(lots: Sequence[Lot], f: SellFacts, opts: Sequence[PostOption], s: PlanSettings,
                  ledger: dict[tuple[int, int | None], float] | None = None,
                  value: OptionValue | None = None, now_ms: int | None = None) -> Iterator[StackChoice]:
    """The sell plan's per-stack loop for one item (SPEC §3.4C.1, R6, R7, R14): one choice per reference stack.

    Lots are taken in character order and split into reference stacks. Each stack goes to the post option
    with the best value that still has room in its window, when that pays more per unit than disenchanting or
    vendoring. Otherwise it is a hold while the AH still pays more than either (it waits for later weeks),
    else a disenchant or vendor sale. The portfolio's Sell stock candidates are these stacks (SPEC §3.4D.3).
    Sized by buyers (sized_by_buyers, SPEC §3.3.2 Full value) a stack is split to the room left (S4, R36), a stack no
    window sizes may take a relist post (R38), an unknown sales rate posts 1 unit once (R39), and a not-selling item
    gets no choice at all (R39).

    Args:
        lots: Your lots of this item.
        f: The item.
        opts: post_options of the item.
        s: Settings.
        ledger: (item key, window id) -> units already planned there by anyone (SPEC §3.4 market
            capacity, PL4); updated with this item's posts. None for a private one.
        value: choose_option's value (the timing premium); None picks by expected value.
        now_ms: Now, for the units still listed at a later post's time (P3); None takes the earliest option's time.

    Yields:
        StackChoice per stack (or part of one), in character order.
    """
    if s.post_value == "full" and f.not_selling:
        return
    ledger = {} if ledger is None else ledger
    used = [ledger.get((f.key, window_id(o)), 0.0) for o in opts]
    run = ItemRun(f, tuple(opts), s, now_ms if now_ms is not None else min((o.at_ms for o in opts), default=0), value)
    if sized_by_buyers(f, s) and f.sold_per_day is not None:
        run = replace(run, ladder=item_rung(run, used, sum(lot.qty for lot in lots)))
    # SPEC §3.3.3 quantity: a losing streak halves the stacks posted per step (O3, O4).
    stacks = sum(-(-lot.qty // f.ref_stack) for lot in lots)
    postable = stacks_to_post(stacks, f.record.streak) if f.record else stacks
    for lot in sorted(lots, key=lambda lot: lot.char_id):
        for start in range(0, lot.qty, f.ref_stack):
            qty = min(f.ref_stack, lot.qty - start)
            parts = _stack_parts(run, used, qty) if postable > 0 else []
            postable -= 1 if parts else 0                   # a stack counts once, however many parts (S4)
            for c in parts:
                used = with_post(used, opts, c)
                yield replace(c, char_id=lot.char_id)
            if sum(c.qty for c in parts) < qty:
                yield stack_fallback(f, lot.char_id, qty - sum(c.qty for c in parts))
    for i, o in enumerate(opts):
        ledger[(f.key, window_id(o))] = used[i]



def with_post(used: list[float], opts: Sequence[PostOption], post: StackChoice) -> list[float]:
    """Units planned per option after one more post (SPEC §3.4 Liquidity, R32, R38).

    A post counts in its capacity group; a post with its own auction length (a 24 h relist or unknown-rate post)
    also counts in every group whose hours start before it ends, since it is still listed then.

    Args:
        used: Units already planned per option.
        opts: The post options.
        post: The post, its option an index into opts.

    Returns:
        The new per-option units.
    """
    group = window_id(opts[post.option])
    first = opts[post.option].hours[0]
    end = first + (post.duration_h or 0)
    spanned = {window_id(o) for o in opts if post.duration_h and o.hours and o.hours[0] < end}
    return [u + post.qty if window_id(o) == group or window_id(o) in spanned else u for u, o in zip(used, opts)]

def _stack_parts(run: ItemRun, used: list[float], qty: int) -> list[StackChoice]:
    """The posts one stack takes: the whole stack under E_post, or parts split to the room left (S4, R36).

    Args:
        run: The item's run.
        used: Units already planned per option (not changed; each part is counted on a copy).
        qty: The stack.

    Returns:
        Posts (char_id empty) whose units add up to at most qty; empty when none pays (the rest is the caller's
        fallback).
    """
    parts: list[StackChoice] = []
    left, mine = qty, list(used)
    while left > 0:
        post = _stack_post(run, mine, left)
        if post is None:
            break
        mine = with_post(mine, run.opts, post)
        parts.append(post)
        left -= post.qty
    return parts


def _stack_post(run: ItemRun, used: list[float], qty: int) -> StackChoice | None:
    """The post one stack takes, by the item's rule, or None when none pays more than disenchanting or vendoring.

    Args:
        run: The item's run.
        used: Units already planned per option.
        qty: The stack.

    Returns:
        A post StackChoice with an empty char_id: E_post's whole stack; or sized by buyers: _best_full's post, a
        relist_post when nothing else posts, or under the ladder the relist_post unless a window beats it by
        min_window_gain a unit; unknown_post once when the sales rate is unknown. None for the fallback.
    """
    f, opts, s = run.f, run.opts, run.s
    if not sized_by_buyers(f, s):
        best = _best_post(f, list(opts), used, qty, run.now_ms, s, run.value)
        if best is None or best[1] / qty <= alternative(f)[1]:
            return None
        return StackChoice("", qty, best[0], best[1], best[2])
    if f.sold_per_day is None:
        return unknown_post(f, opts, used, s) if not any(used) else None   # once: nothing of it planned yet
    post = _best_full(run, used, qty)
    if post is not None and post.expected / post.qty <= alternative(f)[1]:
        post = None
    relist = relist_post(run, used, qty) if post is None or run.ladder else None
    if relist is not None and (post is None or post.expected / post.qty
                               < relist.expected / relist.qty * (1 + s.min_window_gain)):
        return relist
    return post


def stack_fallback(f: SellFacts, char_id: str, qty: int) -> StackChoice:
    """Units no post takes: a hold while the AH still pays more than disenchanting or vendoring (SPEC §3.4C.1).

    Args:
        f: The item.
        char_id: Who holds them.
        qty: Units.

    Returns:
        A StackChoice without a post: "hold" (worth 0 this week), else "de" or "vendor" at their value.
    """
    alt_kind, alt_value = alternative(f)
    held = f.post_price is not None and f.post_price * (1 - fees.AH_CUT) > alt_value
    kind = "hold" if held or alt_kind == "hold" else alt_kind
    return StackChoice(char_id, qty, None, 0.0, 0.0, kind, 0.0 if kind == "hold" else alt_value * qty)


def merge_stacks(choices: Sequence[StackChoice], f: SellFacts, opts: Sequence[PostOption],
                 now_ms: int) -> list[PlanAction]:
    """Stacks as actions: one per (kind, character, option) (SPEC §3.4C.1).

    Args:
        choices: Stack choices of one item.
        f: The item.
        opts: Its post options.
        now_ms: Now.

    Returns:
        Actions in time order (ties: character, kind).
    """
    merged: dict[tuple, list] = {}            # (kind, char, option, post shape) -> [qty, value, expected sold units]
    for c in choices:
        kind, i = ("post", c.option) if c.option is not None else (c.alt_kind, -1)
        slot = merged.setdefault((kind, c.char_id, i, (c.value_kind, c.relists, c.duration_h)), [0, 0.0, 0.0])
        slot[0] += c.qty
        slot[1] += c.expected if c.option is not None else c.alt_value
        slot[2] += c.p * c.qty
    actions = []
    for (kind, char, i, (value_kind, relists, duration_h)), totals in merged.items():
        a = _action(kind, char, opts[i] if i >= 0 else None, totals, f, now_ms)
        if kind == "post":
            a = replace(a, value_kind=value_kind, relists=relists, duration_h=duration_h or a.duration_h)
        actions.append(a)
    return sorted(actions, key=lambda a: (a.at_ms, a.char_id, a.kind))


def plan_item(lots: Sequence[Lot], f: SellFacts, now_ms: int, s: PlanSettings,
              ledger: dict[tuple[int, int | None], float] | None = None) -> list[PlanAction]:
    """The sell plan for one item across your characters (SPEC §3.4C.1, R6, R7, R14).

    Args:
        lots: Your lots of this item.
        f: The item.
        now_ms: Now.
        s: Settings.
        ledger: (item key, window id) -> units already planned there by anyone (SPEC §3.4 market
            capacity, PL4); updated with this item's posts. None for a private one.

    Returns:
        Actions, one per (kind, character, option), in time order (ties: character, kind): stack_choices merged.
    """
    opts = post_options(f, now_ms, s)
    return merge_stacks(list(stack_choices(lots, f, opts, s, ledger, now_ms=now_ms)), f, opts, now_ms)


def _action(kind: str, char_id: str, opt: PostOption | None, totals: list, f: SellFacts, now_ms: int) -> PlanAction:
    """Build one action from the stacks merged into it.

    Args:
        kind: "post", "de", "vendor" or "hold".
        char_id: Who acts; a disenchant names the character who can.
        opt: The post option, or None.
        totals: [units, expected value, expected units sold].
        f: The item.
        now_ms: Now.

    Returns:
        The action; P for a post is the share of its units expected to sell.
    """
    qty, expected, sold = totals
    net = expected - f.paid_each * qty
    if kind != "post":
        actor = f.de_char if kind == "de" else char_id
        price = f.vendor_sell if kind == "vendor" else None
        return PlanAction(kind, actor, f.key, qty, price, now_ms, None, None, None, None, expected,
                          net if kind != "hold" else 0.0, paid=f.paid_each * qty if kind != "hold" else 0.0)
    start, end, best = opt.window if opt.window else (None, None, None)
    return PlanAction("post", char_id, f.key, qty, opt.price, opt.at_ms, start, end, best, sold / qty, expected, net,
                      opt.duration_h, paid=f.paid_each * qty)


def sell_plan(lots: Sequence[Lot], facts: dict[int, SellFacts], now_ms: int, s: PlanSettings,
              ledger: dict[tuple[int, int | None], float] | None = None) -> list[PlanAction]:
    """The sell plan for everything you own (SPEC §3.4C.1).

    Args:
        lots: Your unbound lots, every character (bound items are never lots, R10).
        facts: Item key -> what the plan knows; items without facts are left out.
        now_ms: Now.
        s: Settings.
        ledger: The shared capacity ledger (see plan_item), filled with these posts.

    Returns:
        Actions in time order (ties: character, item, kind).
    """
    by_key: dict[int, list[Lot]] = {}
    for lot in lots:
        if lot.key in facts and lot.qty > 0:
            by_key.setdefault(lot.key, []).append(lot)
    actions = [a for key in sorted(by_key) for a in plan_item(by_key[key], facts[key], now_ms, s, ledger)]
    return sorted(actions, key=lambda a: (a.at_ms, a.char_id, a.key, a.kind))
