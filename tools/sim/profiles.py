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

import bisect
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from ahsync.intel.contract import MarketIntelligence

from sim.calibration import REAL_SHAPE, REAL_TRUTH, clean_truth, demand_cv, listing_shape
from sim.inference import COMMODITY_DEMAND_NOISE, COMMODITY_TIE_NEWEST, START_MS, Measure, commodity, gear
from sim.market import DAY_MS, Item, World
from sim.price_rules import BUYER_SPREAD, CLOTH_WORTH, GEAR_WORTH
from sim.runner import simulate

DAYS, WARM_DAYS = 16, 8                       # a world's length (past the plan's history needs, as SM21's); measured from
CALIBRATION_NAME = {"busy gear": "busy", "thin gear": "thin", "rare gear": "rare", "commodity": "commodity"}
SHAPE_FIELDS = ("under the cheapest", "at it", "above it", "alone", "24 h", "8 h", "2 h", "gone by the next snapshot",
                "8 h demand CV")
# The engine's sold a day, the median over a profile's items in the real document as of 11-22 (the clean week): what
# buyers and the quick cancels it counts as sales add up to (busy and thin gear 1+ a day; commodities with a curve).
REAL_SOLD = {"busy": 33.6, "thin": 2.04, "rare": 0.44, "commodity": 795.0}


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
    quick_cancel: float = 0.0                 # Item.quick_cancel: q/(1+q) of new auctions are gone by the next snapshot


# Shares of the posts that have another auction (the alone share removed): busy 2/56/42 of 100%; thin 20/47/13 of
# 80% = 25/59/16; rare 14/27/3 of 44% = 32/61/7 (proposal §3, plan sim-profiles §3).
# Quick cancels (M3 round 1): q sized so q/(1+q) is the real share gone by the next snapshot (busy 0.26, thin 0.21,
# rare 0.07, commodity 0.35), the base listings ÷ (1+q) so the new auctions a day stay the measured ones.
SHAPES = {
    # Round 3: q 1.0 gave 0.36 gone and the engine's sold a day 66-70 (the quick cancels count as sales), so q 0.6,
    # 16 buyers a day (with them the engine reads about 34), and k 0.8 (CV 0.24-0.31 at k 3 against 0.69).
    "busy gear": Shape(False, 16.0, 161.0 / 1.6, gear_mix(0.02, 0.56, 0.42), ((24, 0.21), (8, 0.63), (2, 0.16)), 0.8,
                       quick_cancel=0.6),
    "thin gear": Shape(False, 2.0, 6.2 / 1.27, gear_mix(0.25, 0.59, 0.16), ((24, 0.18), (8, 0.69), (2, 0.13)),
                       quick_cancel=0.27),
    "rare gear": Shape(False, 0.44, 1.2 / 1.075, gear_mix(0.32, 0.61, 0.07), ((24, 0.15), (8, 0.70), (2, 0.15)),
                       quick_cancel=0.075),
    # Round 3: round 2's engine read 281-291 units a day against 795, so buyers and listings × 2.8 (the balance
    # kept); k 0.5 (CV 0.58-0.63 at k 0.8 against 0.84).
    "commodity": Shape(True, 795.0 * 2.8, 126.0 / 1.54 * 2.8, (), (), 0.5, COMMODITY_TIE_NEWEST, quick_cancel=0.54),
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
    extra: dict = {"buyer_spread": BUYER_SPREAD, "demand_noise": s.demand_noise, "quick_cancel": s.quick_cancel}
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


def newest_before(documents: list[MarketIntelligence]) -> Callable[[int], MarketIntelligence | None]:
    """A run's documents as a lookup: the newest built at or before a time.

    Args:
        documents: Every document a run published.

    Returns:
        A function: UTC ms -> that document, or None before the first.
    """
    docs = sorted(documents, key=lambda d: d.built_ms)
    built = [d.built_ms for d in docs]

    def doc_at(at_ms: int) -> MarketIntelligence | None:
        """The newest document built at or before a time.

        Args:
            at_ms: UTC ms.

        Returns:
            The document, or None.
        """
        i = bisect.bisect_right(built, at_ms)
        return docs[i - 1] if i else None
    return doc_at


def profile_calibration(profile: str, folder: Path, seed: int, replicates: int) -> list[Measure]:
    """SM26 for one profile: its world run through the cloud job, the calibration against the real market's.

    Args:
        profile: A SHAPES name.
        folder: An empty folder for the run.
        seed: The world's seed.
        replicates: Items.

    Returns:
        Reported measures: each listing-shape statistic and the demand CV (the world's against the real one), then
        per clean-truth cell the share sold and the engine's read − sold (each the world's against the real one).
    """
    from lifetimes_report import load_books
    world = profile_world(profile, seed, replicates)
    run = simulate(world, folder)
    name = CALIBRATION_NAME[profile]
    books, _ = load_books(folder / "data" / "raw" / world.market)
    profile_of = {i.key: name for i in world.items}
    start, end = world.start_ms + WARM_DAYS * DAY_MS, world.start_ms + world.days * DAY_MS
    shape = listing_shape(books, profile_of, start, end).get(name)
    cv = demand_cv(folder / "data" / "state" / "history.db", profile_of, start, end).get(name)
    ours = (shape.under, shape.at, shape.above, shape.alone, shape.d24, shape.d8, shape.d2, shape.gone_first, cv)         if shape else (None,) * len(SHAPE_FIELDS)
    out = [Measure("SM26", f"{profile}: {f} (seed {seed}; the world's against the real market's)", mine, real,
                   "reported") for f, mine, real in zip(SHAPE_FIELDS, ours, REAL_SHAPE[name])]
    last = run.documents[-1] if run.documents else None
    sold = sorted(last.items[k].sold_per_day for k in profile_of if last and k in last.items
                  and last.items[k].sold_per_day is not None) if last else []
    out.append(Measure("SM26", f"{profile}: the engine's sold a day, the median item (seed {seed}; the world's against "
                       f"the real market's)", sold[len(sold) // 2] if sold else None, REAL_SOLD[name], "reported"))
    truth = clean_truth(books, newest_before(run.published or run.documents), profile_of, start, end)
    for (p, kind, depth), (posts, sold, error) in sorted(REAL_TRUTH.items()):
        if p != name:
            continue
        t = truth.get((p, kind, depth))
        mine_sold = t.sold / t.posts if t and t.posts else None
        mine_error = (t.read - t.sold) / t.posts if t and t.posts else None
        n = t.posts if t else 0
        out.append(Measure("SM26", f"{profile}: share sold within 8 h, {kind}, {depth} ({n} posts; the real {posts})",
                           mine_sold, sold, "reported"))
        out.append(Measure("SM26", f"{profile}: the engine's read − sold, {kind}, {depth} ({n} posts)", mine_error,
                           error, "reported"))
    return out


def sm26(folder: Path, seed: int = 1, replicates: int = 8, profiles: tuple[str, ...] = tuple(SHAPES)) -> list[Measure]:
    """SM26: each profile's world against the real market's calibration (plan sim-profiles.md M3).

    Args:
        folder: An empty folder for the runs.
        seed: The worlds' seed.
        replicates: Items per world.
        profiles: The profiles to run.

    Returns:
        Every profile's profile_calibration measures, all reported: a world is trusted for a profile only once its
        statistics match the real ones within the plan's tolerance.
    """
    out = []
    for profile in profiles:
        out += profile_calibration(profile, folder / profile.replace(" ", "-"), seed, replicates)
    return out


PROFILE_ROWS = {"SM26": sm26}                 # tools/sim_report merges them with its ROWS
