"""Full value and sizing: what a post brings when every unit sells, and how many units to post so they do (SPEC §3.3.2).

The plan's money assumes every unit posted sells (the user, 2026-12-04/05); the risk moves into the quantity. Units
posted are capped at a share of the buyers the window brings at the post's price, less the units listed at or under
it. Held stock that would size 0 units in one post may plan a bounded number of 24 h relists, while what is left
after their lost deposits still pays. A falling item keeps the expected-value rule (sellprob.expected_post).
"""
from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

from ahsync.engine import fees
from ahsync.engine.risers import DOWN, Mover
from ahsync.engine.sellprob import Acceptance, accepted_demand

RELIST_HOURS = 24                       # a relist is a 24 h auction: the deposit costs the same per hour at every length
DUST = 1e-9                             # float dust a whole-unit floor ignores: 16 buyers summed as 15.999… still cap 8


@dataclass(frozen=True)
class Rung:
    """One step of the relist ladder: the hours buyers are counted over, from the post time, and the relists in it."""

    hours: int                          # span from the post time, hours
    relists: int                        # 24 h relists planned within the span


def buyers(sold_per_day: float, hours: Sequence[int], sales_how: Sequence[float], price: int,
           acc: Acceptance | None) -> float:
    """Units buyers take over a window's hours at a price: S ÷ 24 × Σ sales_how × a(p) (SPEC §3.3.2, SZ1, SZ3).

    Args:
        sold_per_day: S, units a day.
        hours: The window's hour numbers.
        sales_how: 168 sales ratios (sellprob.FLAT_HOW for none).
        price: The post's unit price, copper.
        acc: The item's level, curve and pattern for the price acceptance; None for none.

    Returns:
        Buyers in units, float.
    """
    return sold_per_day / 24 * sum(accepted_demand(hours, sales_how, price, acc))


def buyer_cap(window_buyers: float, below: float, share: float) -> int:
    """Units you may post so that you'd still expect all of them to sell (SPEC §3.3.2, SZ1, SZ2).

    Args:
        window_buyers: Buyers in the window at the post's price, units.
        below: Units listed at or under the price, your own already planned in the same group included.
        share: buyer_share (config).

    Returns:
        max(0, floor(share × buyers − below + DUST)) units.
    """
    return max(0, math.floor(share * window_buyers - below + DUST))


def both_caps(buyer: int, liquidity: int) -> int:
    """The units a post may take under full value: the smaller of the buyer cap and the liquidity cap (P2, SZ4).

    Args:
        buyer: buyer_cap's units.
        liquidity: The liquidity cap of SPEC §3.4, its one-stack floor a ceiling only (the user, 2026-12-05).

    Returns:
        min(buyer, liquidity), never below 0.
    """
    return max(0, min(buyer, liquidity))


def ladder(first_hours: int, max_relists: int) -> list[Rung]:
    """The relist ladder for held stock: the post's own window, then one 24 h post, then 24 h relisted (P4, SZ5).

    Args:
        first_hours: Hours of the post's own window.
        max_relists: max_relists (config).

    Returns:
        Rungs in order, each spanning more hours than the one before: (first_hours, 0), then (24 × k, k − 1) for
        k = 1 … max_relists + 1, leaving out a span no longer than the first.
    """
    rungs = [Rung(first_hours, 0)]
    for k in range(1, max_relists + 2):
        if RELIST_HOURS * k > first_hours:
            rungs.append(Rung(RELIST_HOURS * k, k - 1))
    return rungs


def relist_rung(sold_per_day: float, start_hour: int, rungs: Sequence[Rung], sales_how: Sequence[float], price: int,
                acc: Acceptance | None, below: float, share: float) -> tuple[Rung, int] | None:
    """The first rung of a ladder that sizes at least one unit (P4, SZ5).

    Args:
        sold_per_day: S, units a day.
        start_hour: The post's first hour number.
        rungs: From ladder().
        sales_how: 168 sales ratios.
        price: The post's unit price, copper.
        acc: The price acceptance's inputs; None for none.
        below: Units at or under the price (today's book and yours planned).
        share: buyer_share.

    Returns:
        (the rung, its buyer cap) for the first rung whose cap is at least 1; None when none is.
    """
    for rung in rungs:
        units = buyer_cap(buyers(sold_per_day, range(start_hour, start_hour + rung.hours), sales_how, price, acc),
                          below, share)
        if units >= 1:
            return rung, units
    return None


def full_post(units: int, price: int, relists: int, deposit_24h: int) -> float:
    """What a post brings when every unit sells, its relists' lost deposits taken off (SPEC §3.3.2, SZ7).

    Args:
        units: Units posted.
        price: Unit price, copper.
        relists: 24 h relists planned before the sale.
        deposit_24h: The deposit of one 24 h auction of these units, copper.

    Returns:
        units × price × (1 − cut) − relists × deposit_24h, float copper (the sale's own deposit is refunded).
    """
    return units * price * (1 - fees.AH_CUT) - relists * deposit_24h


def relist_gate(units: int, price: int, deposit_24h: int, fallback: float, max_relists: int, margin: float) -> bool:
    """Whether a relist rung still pays by a clear margin after every deposit it could lose (P5, SZ6).

    Args:
        units: Units posted.
        price: Unit price, copper.
        deposit_24h: One 24 h auction's deposit for them, copper.
        fallback: Value of one unsold unit (vendor or DE), float copper.
        max_relists: max_relists: all of them are charged, whatever the rung.
        margin: relist_margin, a share of the sale.

    Returns:
        True when sale − max_relists × deposit − units × fallback ≥ margin × sale, the sale being units × price × 0.95.
    """
    sale = units * price * (1 - fees.AH_CUT)
    return sale - max_relists * deposit_24h - units * fallback >= margin * sale


def not_selling(sold_units7: float, unseen_per_day: float | None, volume_kind: str | None,
                expired_share: float | None) -> bool:
    """Whether an item's listings were watched and no sale was ever detected while nearly all expired (P8, SZ9).

    The raw counts, not the sales rate: the volume prior (V41) gives an item that never sold a small positive rate
    (plan C3).

    Args:
        sold_units7: Sold units counted over the last 7 days (the sold prices' units).
        unseen_per_day: Of the sales rate, the units a day estimated sold before their listings were first seen
            (BZ45); None when nothing was estimated.
        volume_kind: How its volume was measured ("ids" when each listing was watched).
        expired_share: The share of its ended listings that expired, or None.

    Returns:
        True when no unit sold or was estimated sold, the volume came from watched listings and at least 90% of
        them expired.
    """
    return (sold_units7 <= 0 and not unseen_per_day and volume_kind == "ids"
            and expired_share is not None and expired_share >= 0.9)


def falling(trend7: float, movers: Sequence[Mover], threshold_pct: float) -> bool:
    """Whether an item's price is falling, so its posts keep the expected-value rule (decision 8, P7, SZ10).

    Args:
        trend7: The 7-day trend, % a day.
        movers: The item's movers (SPEC §3.3.7).
        threshold_pct: falling_trend_pct (config), % a day.

    Returns:
        True when trend7 ≤ threshold_pct, or the item is a faller not recovering.
    """
    return trend7 <= threshold_pct or any(m.direction == DOWN and m.state != "recovering" for m in movers)
