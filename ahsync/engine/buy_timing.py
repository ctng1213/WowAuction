"""When a craft's AH mats are worth buying: now, or at a target price (SPEC §3.4B When mats are bought).

The target is the mat's med7, the 7-day median of its hourly cheapest ask. The units listed at or under it are bought
now; the rest of the need waits for it, unless the price has not been there for GIVE_UP_HOURS (give up and buy) or
there is no hourly history to judge against (buy). Pure: prices, units and times in, advice out.
"""
from __future__ import annotations

from bisect import bisect_right
from collections.abc import Sequence
from dataclasses import dataclass

from ahsync.engine import prices

HOUR_MS = 3_600_000
DAY_MS = 24 * HOUR_MS
GIVE_UP_HOURS = 72                # the user, 2026-12-05: buy anyway when the target has not been seen for 3 days
WINDOW_DAYS = 7                   # the same 7 days as med7
STOCK_USES = 4                    # a cooldown's uses with mats in hand: today's and 3 ahead (the user, 2026-12-05)
INF = float("inf")                # sorts after any close, so a bisect lands after every close of an hour

NOW, GIVE_UP, WAIT = "now", "give_up", "wait"


@dataclass(frozen=True)
class CheapFacts:
    """How often a mat's cheapest ask comes back to its med7, from the last 7 days of hourly closes (SPEC §3.3)."""

    seen_ms: int | None           # start of the newest hour whose close was at or under med7
    times7: int | None            # dear spells that ended with a close at or under med7
    wait_h: int | None            # median length of those spells, hours; None when none ended


NO_FACTS = CheapFacts(None, None, None)


@dataclass(frozen=True)
class MatTiming:
    """What the plan times one mat by (SPEC §3.4B When mats are bought)."""

    med7: int | None              # the target, copper
    facts: CheapFacts
    cheapest: int | None          # the market's cheapest ask before any chain took units, copper


@dataclass(frozen=True)
class BuyAdvice:
    """One mat buy's timing (SPEC §3.4B When mats are bought)."""

    cheap_units: int              # bought now: listed at or under the target (all of the need when nothing is timed)
    rest_units: int               # the rest of the need
    rest: str                     # NOW (nothing to judge against), GIVE_UP or WAIT; NOW when rest_units is 0
    target: int | None            # med7, copper; None when nothing is timed


def cheap_facts(hourly: Sequence[tuple[int, int]], med7: int | None, now_ms: int) -> CheapFacts:
    """A mat's cheap facts from the closes med7 reads (SPEC §3.3 cheapSeen, cheapTimes7, cheapWaitH; TB5, TB13).

    A dear spell is a run of closes above med7; it ends when a close at or under med7 follows it, and its length is the
    hours from its first close to that one, so a missing hour does not split it.

    Args:
        hourly: (hour start ms, close copper), ascending, less the unconfirmed suspect closes.
        med7: The 7-day median, copper, or None.
        now_ms: Now, UTC ms.

    Returns:
        The facts; NO_FACTS when med7 is None or it is not the median of hourly closes (fewer than
        prices.MIN_HOURLY_CLOSES in the 7 days).
    """
    start = now_ms - WINDOW_DAYS * DAY_MS
    closes = hourly[bisect_right(hourly, (start, INF)):bisect_right(hourly, (now_ms, INF))]   # ascending: cut, not scan
    if med7 is None or len(closes) < prices.MIN_HOURLY_CLOSES:
        return NO_FACTS
    seen, spell_start, spells = None, None, []
    for t, close in closes:
        if close > med7:
            spell_start = t if spell_start is None else spell_start
            continue
        seen = t
        if spell_start is not None:
            spells.append((t - spell_start) // HOUR_MS)
            spell_start = None
    return CheapFacts(seen, len(spells), prices.median(spells))


def advise(levels: Sequence[tuple[int, int]], need: int, med7: int | None, facts: CheapFacts,
           market_cheapest: int | None, now_ms: int) -> BuyAdvice:
    """How much of one AH mat buy to make now, and whether the rest waits (SPEC §3.4B; TB1-TB6, TB12).

    Args:
        levels: The book the chain can buy from, (unit price copper, units), ascending by price.
        need: Units the chain buys, > 0.
        med7: The mat's 7-day median, copper, or None.
        facts: Its cheap facts.
        market_cheapest: The market's cheapest ask before any chain took units, copper, or None. At or under med7, the
            mat is cheap now, so its rest waits rather than gives up (one decision per mat per run).
        now_ms: Now, UTC ms.

    Returns:
        The advice: all now when there is nothing to judge against; else the units at or under med7 now and the rest
        waiting for med7, or given up when med7 has not been seen for GIVE_UP_HOURS.
    """
    if med7 is None or facts.seen_ms is None:
        return BuyAdvice(need, 0, NOW, None)
    cheap = min(need, int(sum(units for price, units in levels if price <= med7)))     # whole units
    if cheap == need:
        return BuyAdvice(need, 0, NOW, None)
    seen_ms = now_ms if market_cheapest is not None and market_cheapest <= med7 else facts.seen_ms
    gave_up = now_ms - seen_ms >= GIVE_UP_HOURS * HOUR_MS
    return BuyAdvice(cheap, need - cheap, GIVE_UP if gave_up else WAIT, med7)
