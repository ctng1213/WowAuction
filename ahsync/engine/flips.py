"""The weekly plan, part 2: buy to flip (SPEC §3.4C.2).

A flip buys auctions now, cheapest first, and posts them now, just under the listings
left after the buy, or for an upcoming selling window, whichever pays more (R24). Each
auction is added only while its expected profit, after fees and the chance to sell, is at
least min_flip_margin × its cost. `flip_steps` yields the auctions one at a time: they are
the portfolio's Flip batches (SPEC §3.4D.3), and the optimizer decides how many are funded
within your gold and the exposure budget (§3.4D.4, R9, R19). Pure: data in, numbers out.
"""
from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass, replace

from ahsync.engine import fees, sellprob, sizing
from ahsync.engine.plan import HOUR_MS, ItemRun, OptionValue, PlanAction, PlanSettings, PostOption, SellFacts, alternative, \
    choose_option, full_room, post_chance, post_options, sized_by_buyers, slot_price, window_id


@dataclass(frozen=True)
class FlipSettings:
    """The config values flips need."""

    min_flip_margin: float = 0.20      # config min_flip_margin: expected profit ÷ cost


@dataclass(frozen=True)
class _Stage:
    """A flip being built: the auctions bought so far and where each goes."""

    cost: int                          # copper spent
    expected: float                    # expected value of the posts, float copper
    units: int
    top_price: int                     # the highest unit price paid ("buy at or below")
    posts: dict[tuple[int, int], list]  # (option index, unit price) -> [units, expected, expected units sold, cost]


def pays(expected: float, cost: int, min_flip_margin: float) -> bool:
    """Whether a flip earns enough: expected profit ≥ min_flip_margin × cost (SPEC §3.4C.2, R8, R13).

    Args:
        expected: Expected value of the posts (P-weighted, after fees and deposits), float copper.
        cost: What the buy costs, copper.
        min_flip_margin: Config min_flip_margin.

    Returns:
        True when expected − cost ≥ margin × cost.
    """
    return expected - cost >= min_flip_margin * cost


def auctions(book: Sequence[tuple[int, int, int, int]] | None, cur: int | None, cur_qty: int | None) -> list[tuple[int, int, int]]:
    """Other sellers' auctions you could buy, cheapest first.

    Args:
        book: (price, stack, band, count) rows, or None without a book.
        cur: Lowest buyout, used without a book.
        cur_qty: Units at it, used without a book (as one auction).

    Returns:
        (unit price, stack, band) per auction, by price then stack (ties: band).
    """
    if book is None:
        return [(cur, cur_qty, 0)] if cur is not None and cur_qty else []
    found = [(price, stack, band) for price, stack, band, count in book for _ in range(count)]
    return sorted(found)


def buyable(f: SellFacts) -> list[tuple[int, int, int]]:
    """What a flip can buy, step by step, cheapest first (SPEC §3.4C.2, R30).

    Gear is bought by the auction. A commodity is bought by the unit (Forever lets a buyer take any number of a
    commodity auction's units): its units, cheapest first across every auction, are taken in steps of the reference
    stack, so a step may end inside an auction or span several at different prices, and the last may be smaller.
    The optimizer funds as many steps as the risk budget and the character's gold allow (§3.4D.1).

    Args:
        f: The item.

    Returns:
        (the highest unit price in the step, units, cost in copper) per step, in buying order.
    """
    whole = auctions(f.book, f.cur, f.cur_qty)
    if not f.commodity:
        return [(price, stack, price * stack) for price, stack, _ in whole]
    size, out = max(1, f.ref_stack), []
    units = cost = top = 0
    for price, stack, _ in whole:
        while stack:
            take = min(stack, size - units)
            units, cost, top, stack = units + take, cost + take * price, price, stack - take
            if units == size:
                out.append((top, units, cost))
                units = cost = 0
    if units:
        out.append((top, units, cost))
    return out


def _remaining_book(f: SellFacts, bought: int) -> SellFacts:
    """The item with the units you bought, cheapest first, taken out of the competition.

    Args:
        f: The item.
        bought: Units bought: the first steps of `buyable`, so whole auctions for gear.

    Returns:
        A copy whose book (or cur and cur_qty) no longer has them; a partly bought auction keeps the units left.
    """
    if f.book is None:
        if not bought:
            return f
        left_units = (f.cur_qty or 0) - bought
        return replace(f, cur=f.cur if left_units > 0 else None, cur_qty=left_units if left_units > 0 else None)
    left: dict[tuple[int, int, int], int] = {}
    for price, stack, band in auctions(f.book, None, None):
        taken = min(stack, bought)
        bought -= taken
        if stack > taken:
            auction = (price, stack - taken, band)
            left[auction] = left.get(auction, 0) + 1
    return replace(f, book=tuple((p, s, b, n) for (p, s, b), n in sorted(left.items())))


def later_only(opts: list[PostOption], now_ms: int) -> list[PostOption]:
    """The options a flip may post at: selling windows that start after now (SPEC §3.4 "a flip always sells later",
    R24, R29; the user, 2026-11-06).

    Posting now, a window already open (it counts as now) and every option of a thin-data item (it has no windows)
    get no room, so a flip never relists at once. Capping, not dropping, keeps the option indexes flip_actions uses.

    Args:
        opts: post_options of the item.
        now_ms: Now, UTC ms.

    Returns:
        The same options in order; those that are not a later window have cap 0.
    """
    return [o if o.window is not None and o.window[0] > now_ms else replace(o, cap=0) for o in opts]


def _best_window(run: ItemRun, used: list[float], stage: _Stage, qty: int) -> tuple[int, float, float] | None:
    """The best later window to sell one more auction's units in, within capacity.

    Sized by buyers (plan.sized_by_buyers, SPEC §3.3.2 Full value, R41) a window also needs buyer room for the whole
    auction (a bought auction is never split) and is valued at its full value, never with a relist (P6).

    Args:
        run: The item's run: its facts with the bought auctions out of its book, the options (only later windows
            with room, later_only), settings, now and choose_option's value (the timing premium; None picks by
            value).
        used: Units already planned per option by anyone (the ledger).
        stage: The flip so far.
        qty: Units of the auction.

    Returns:
        (option index, value, P) as plan.choose_option picks it (the windows compete among themselves, R26 (d)); None
        when no option has room.
    """
    f, opts, s = run.f, run.opts, run.s
    full = sized_by_buyers(f, s)
    scored = []
    for i, o in enumerate(opts):
        mine = sum(slot[0] for (j, _), slot in stage.posts.items() if window_id(opts[j]) == window_id(o))   # R32
        if used[i] + mine + qty > o.cap or (full and full_room(f, o, used[i] + mine, run.now_ms, s) < qty):
            continue
        p = post_chance(f, o.price, qty, o.hours, used[i] + mine, s, (o.at_ms - run.now_ms) / HOUR_MS)
        if full:
            scored.append((i, sizing.full_post(qty, o.price, 0, 0), p))
            continue
        deposit = fees.deposit_copper(f.vendor_sell, qty, o.duration_h)
        scored.append((i, sellprob.expected_post(p, qty, o.price, alternative(f)[1], deposit), p))
    return choose_option(opts, scored, s, run.value, s.min_window_gain if full else 0.0)


@dataclass(frozen=True)
class FlipStep:
    """One step a flip buys (an auction of gear, a reference stack of a commodity's units) and where its units are
    posted (a Flip batch, SPEC §3.4D.3)."""

    price: int                         # the highest unit price paid in it, copper ("buy at or below")
    stack: int                         # units
    cost: int                          # copper paid for them (a commodity step may span several prices)
    option: int                        # index into post_options of the item
    post_price: int                    # the unit price it is posted at: its later window's
    expected: float                    # the post's expected value, float copper
    p: float                           # its chance to sell


def flip_steps(f: SellFacts, now_ms: int, s: PlanSettings, fs: FlipSettings, ledger: dict,
               value: OptionValue | None = None, cost_value: bool = False) -> Iterator[FlipStep]:
    """The auctions a flip buys, cheapest first, while each still pays (SPEC §3.4C.2, R24, R25, R27, R29).

    An auction is added while it fits a selling window that starts after now with room (a flip never relists at
    once, later_only), while that window is worth more per unit than disenchanting or vendoring the units (else it
    is a disenchant buy, not a flip, R27), and while its own expected profit is at least min_flip_margin × its cost;
    prices only rise along the book, so the first one that fails ends the flip.

    Args:
        f: The item.
        now_ms: Now.
        s: Plan settings.
        fs: Flip settings.
        ledger: (item key, window id) -> units already planned; read only.
        value: choose_option's value for an option given its expected value (the timing premium); None picks by
            expected value.
        cost_value: When True, value is given the auction's profit (expected − cost) instead of its expected value.

    Yields:
        FlipStep per auction bought, in buying order.
    """
    opts = later_only(post_options(f, now_ms, s), now_ms)
    used = [ledger.get((f.key, window_id(o)), 0.0) for o in opts]
    stage = _Stage(0, 0.0, 0, 0, {})
    for price, stack, cost in buyable(f):
        left = _remaining_book(f, stage.units + stack)
        best_unit = max([o.price * (1 - fees.AH_CUT) for i, o in enumerate(opts) if used[i] + stack <= o.cap],
                        default=None)
        if best_unit is None or max(best_unit, alternative(f)[1]) * stack < (1 + fs.min_flip_margin) * cost:
            return                                  # can't pay even if every unit sells: no simulation needed
        scored_value = value
        if value is not None and cost_value:
            scored_value = lambda i, e, cost=cost: value(i, e - cost)        # noqa: E731  the auction's profit
        best = _best_window(ItemRun(left, tuple(opts), s, now_ms, scored_value), used, stage, stack)
        if best is None or best[1] / stack <= alternative(f)[1] or not pays(best[1], cost, fs.min_flip_margin):
            return
        i, e, p = best
        slot = stage.posts.setdefault((i, opts[i].price), [0, 0.0, 0.0, 0])
        slot[0], slot[1], slot[2], slot[3] = slot[0] + stack, slot[1] + e, slot[2] + p * stack, slot[3] + cost
        stage = replace(stage, cost=stage.cost + cost, expected=stage.expected + e, units=stage.units + stack,
                        top_price=price)
        yield FlipStep(price, stack, cost, i, opts[i].price, e, p)


def build_flip(f: SellFacts, now_ms: int, s: PlanSettings, fs: FlipSettings, ledger: dict, spend_limit: int | None = None,
               max_auctions: int | None = None, value: OptionValue | None = None,
               cost_value: bool = False) -> _Stage | None:
    """The flip worth making for one item: flip_steps' auctions, within a spend limit and a count.

    Args:
        f: The item.
        now_ms: Now.
        s: Plan settings.
        fs: Flip settings.
        ledger: (item key, window id) -> units already planned; read only.
        spend_limit: The most this flip may spend, copper; None for no limit (the portfolio funds batches).
        max_auctions: The most auctions to buy (the funded batches); None for all that pay.
        value: flip_steps' value.
        cost_value: flip_steps' cost_value.

    Returns:
        The flip; None when not even one auction is worth it.
    """
    stage = _Stage(0, 0.0, 0, 0, {})
    for n, step in enumerate(flip_steps(f, now_ms, s, fs, ledger, value, cost_value)):
        cost = step.cost
        if (spend_limit is not None and stage.cost + cost > spend_limit) or (max_auctions is not None and n >= max_auctions):
            break
        slot = stage.posts.setdefault((step.option, step.post_price), [0, 0.0, 0.0, 0])
        slot[0], slot[1], slot[2], slot[3] = slot[0] + step.stack, slot[1] + step.expected, \
            slot[2] + step.p * step.stack, slot[3] + cost
        stage = replace(stage, cost=stage.cost + cost, expected=stage.expected + step.expected,
                        units=stage.units + step.stack, top_price=step.price)
    return stage if stage.units else None


def flip_actions(f: SellFacts, stage: _Stage, char_id: str, now_ms: int, s: PlanSettings,
                 chain: str | None = None) -> list[PlanAction]:
    """A flip as a buy now and its follow-up posts, linked by one chain id.

    The buy carries the chain's expected profit; each post carries its own net against
    what its units cost, which views use once the buy has left the view (SPEC §3.4 expected net).
    Every post is for a later window (R29).

    Args:
        f: The item.
        stage: The flip.
        char_id: Who buys and posts.
        now_ms: Now.
        s: Settings.
        chain: The chain id; "flip:<key>" by default.

    Returns:
        [buy, posts by time (ties: price)].
    """
    chain = chain or f"flip:{f.key}"
    opts = post_options(f, now_ms, s)
    kind = "full" if sized_by_buyers(f, s) else "expected"
    buy = PlanAction("buy", char_id, f.key, stage.units, stage.top_price, now_ms, None, None, None, None,
                     stage.expected, stage.expected - stage.cost, chain=chain, source="ah", paid=stage.cost,
                     value_kind=kind)
    posts = []
    for (i, price), (units, expected, sold, cost) in sorted(stage.posts.items()):
        o = opts[i]
        start, end, best = o.window if o.window else (None, None, None)
        posts.append(PlanAction("post", char_id, f.key, units, price, o.at_ms, start, end, best, sold / units,
                                expected, expected - cost, o.duration_h, chain, paid=cost, value_kind=kind))
    return [buy] + sorted(posts, key=lambda a: (a.at_ms, a.price))


def flip_offer(level: int, how_best: float, trend7: float, days_ahead: float, p: float, fallback: float, deposit: int,
               ref: int, max_trend_total: float, low: int | None = None, high: int | None = None,
               full: bool = False) -> tuple[float, int]:
    """What one reference stack bought now could fetch at the item's best window, market-wide (SPEC §4.3, EX11).

    Args:
        level: The price level (SPEC §3.3), copper.
        how_best: The best window's best-hour price ratio.
        trend7: Trend, % per day (clamped by slot_price).
        days_ahead: Days until that hour.
        p: Chance a reference stack sells (the posting-now chance).
        fallback: Value per unsold unit, float copper.
        deposit: Deposit for the stack, copper.
        ref: Reference stack, units.
        max_trend_total: Config max_trend_total (slot_price's total trend clamp, TT7).
        low: The level's low bound, copper (slot_price's clamp, TT51); None for none.
        high: The level's high bound, copper; None for none.
        full: Value it in full (post_value "full", SPEC §3.3.2): every unit sells at price × (1 − cut).

    Returns:
        (value per unit after fees, float copper: expected, or full; the window's unit price, copper).
    """
    price = slot_price(level, how_best, trend7, days_ahead, max_trend_total, low, high)
    if full:
        return sizing.full_post(1, price, 0, 0), price
    return sellprob.expected_post(p, ref, price, fallback, deposit) / ref, price
