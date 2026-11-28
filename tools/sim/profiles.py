"""One simulated world per sales profile, planted with the real market's measured shape (plan `sim-profiles.md` M1).

The sales profiles (SPEC §3.3 Sales profiles; the sales-profiles proposal) sell differently enough that one world
can't stand for them all: busy gear rarely undercuts and never stands alone, thin gear undercuts a fifth of the
time and is alone as often, rare gear is mostly alone, and a commodity's 8 h demand varies as much as busy gear's
while its buyers take newer equal-price stacks (plan `sold-price.md` §1d items 42–45). Each profile's world is
built from the clean week's measurements (2026-11-16 to 11-23 UTC; proposal §3):

- sold a day: the profile's median (busy 34, thin 2.0, rare 0.44 units; a curve commodity 795);
- new auctions a day: per item over the week (busy 161, thin 6.2, rare 1.2);
- where a new auction sits against the cheapest other, of the posts that have one (the "alone" share emerges
  from the listing rate against the sales and is checked by the calibration table, not planted);
- the band at first sight, i.e. the durations;
- 8 h demand overdispersion (busy gear and commodities) and the equal-price order (commodities).

Free parameters the calibration table (M3) tunes are marked as such. Steady items, a planted worth: the rows
report, never pass.
"""
from __future__ import annotations

from dataclasses import dataclass

from sim.inference import COMMODITY_DEMAND_NOISE, COMMODITY_TIE_NEWEST, START_MS, commodity, gear
from sim.market import Item, World
from sim.price_rules import BUYER_SPREAD, CLOTH_WORTH, GEAR_WORTH

DAYS = 16                                     # a world's length: past the plan's history needs, as SM21's


def _above(share: float) -> tuple[tuple[float, float, float], ...]:
    """The above-the-cheapest parts of a gear price mix, scaled to `share` (GEAR_PRICE_MIX's split above 1.0).

    Args:
        share: The share of posts above the cheapest.

    Returns:
        (weight, low, high) parts for 1.00-1.05, 1.05-1.15, 1.15-1.5 and 1.5-2.5 × the cheapest, summing to `share`.
    """
    split = ((0.160, 1.00, 1.05), (0.070, 1.05, 1.15), (0.055, 1.15, 1.50), (0.045, 1.50, 2.50))
    total = sum(w for w, _, _ in split)
    return tuple((w * share / total, lo, hi) for w, lo, hi in split)


def gear_mix(under: float, at: float, above: float) -> tuple[tuple[float, float, float], ...]:
    """A gear price mix from the measured shares under, at and above the cheapest other auction.

    Args:
        under: Share posted under the cheapest (up to 10% under).
        at: Share posted exactly at it.
        above: Share posted above it.

    Returns:
        Item.price_mix parts, the weights summing to under + at + above.
    """
    return ((under, 0.90, 1.00), (at, 1.00, 1.00)) + _above(above)


@dataclass(frozen=True)
class Shape:
    """One profile's planted shape."""

    commodity: bool
    sold_per_day: float                       # buyer arrivals a day for gear; for a commodity, units (÷ the mean want)
    listings_per_day: float                   # seller posts a day (free: M3 tunes it to the alone share)
    price_mix: tuple[tuple[float, float, float], ...]   # () = the commodity's REAL_PRICE_MIX
    durations: tuple[tuple[int, float], ...]  # () = REAL_DURATIONS
    demand_noise: float = 0.0                 # Item.demand_noise (free for busy gear: M3 tunes it to the CV)
    tie_order: float | None = None            # Item.tie_order


# Shares of the posts that have another auction (the alone share removed): busy 2/56/42 of 100%; thin 20/47/13 of
# 80% = 25/59/16; rare 14/27/3 of 44% = 32/61/7 (proposal §3, plan sim-profiles §3).
SHAPES = {
    "busy gear": Shape(False, 34.0, 161.0, gear_mix(0.02, 0.56, 0.42), ((24, 0.21), (8, 0.63), (2, 0.16)), 3.0),
    "thin gear": Shape(False, 2.0, 6.2, gear_mix(0.25, 0.59, 0.16), ((24, 0.18), (8, 0.69), (2, 0.13))),
    "rare gear": Shape(False, 0.44, 1.2, gear_mix(0.32, 0.61, 0.07), ((24, 0.15), (8, 0.70), (2, 0.15))),
    "commodity": Shape(True, 795.0, 126.0, (), (), COMMODITY_DEMAND_NOISE, COMMODITY_TIE_NEWEST),
}
COMMODITY_MAX_UNITS = 10                      # commodity() default: a buyer wants 1..10 units, 5.5 on average
FIRST_KEY = {"busy gear": 31000, "thin gear": 32000, "rare gear": 33000, "commodity": 34000}


def profile_item(profile: str, key: int, name: str) -> Item:
    """One item of a profile, its sellers and buyers planted from the profile's Shape.

    Args:
        profile: A SHAPES name.
        key: Item key.
        name: Item name.

    Returns:
        The Item.
    """
    s = SHAPES[profile]
    extra: dict = {"buyer_spread": BUYER_SPREAD, "demand_noise": s.demand_noise}
    if s.durations:
        extra["durations"] = s.durations
    if s.price_mix:
        extra["price_mix"] = s.price_mix
    if s.commodity:
        buyers = s.sold_per_day / ((1 + COMMODITY_MAX_UNITS) / 2)
        return commodity(key, name, CLOTH_WORTH, buyers, s.listings_per_day, tie_order=s.tie_order,
                         max_units=COMMODITY_MAX_UNITS, **extra)
    return gear(key, name, GEAR_WORTH, s.sold_per_day, s.listings_per_day, buyer_level=1.0, **extra)


def profile_world(profile: str, seed: int, replicates: int = 8, days: int = DAYS) -> World:
    """A world of `replicates` items of one profile.

    Args:
        profile: A SHAPES name.
        seed: The world's seed.
        replicates: Items.
        days: Its length.

    Returns:
        The World; item keys FIRST_KEY[profile] + 1 onward.
    """
    items = tuple(profile_item(profile, FIRST_KEY[profile] + n + 1, f"{profile} {n}") for n in range(replicates))
    return World(seed, START_MS, days, items)
