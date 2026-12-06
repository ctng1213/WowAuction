"""The Market Intelligence contract: versioned, market-wide results of historical analysis (SPEC §5.0).

This is the boundary between analysis (which could run in the cloud) and everything
that uses it (recommendations, export). It holds no character state and no raw
history: only per-item statistics, weekly patterns, windows, the sell-probability
curve and the latest observed market depth (SPEC §5.0 contents). JSON is
deterministic (sorted keys), so the same intelligence always serializes to the same
bytes (AR1). A document from a newer schema is refused (AR2).
"""
from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable
from dataclasses import asdict, dataclass, field, fields, replace

from ahsync.engine import fees, lifetime_prices, profile, risers, sales_profile, sellprob, sizing
from ahsync.engine.capacity import slot_of

HOUR_MS = 3_600_000
log = logging.getLogger(__name__)

INTEL_SCHEMA_VERSION = 20      # 2: weekly patterns, windows, strength, curve (AR5); 3: profiles packed (W13); 4: cur_suspect (FM5);
                               # 5: median_daily_supply (V23); 6: observed_listing_turnover (V37); 7: volume_kind (D57);
                               # 8: closes_30d (TT23); 9: each window's forecast: expected price, executable quantity,
                               # confidence, and buying windows ranked by actionable value (W14, W15); 10: the cloud
                               # document's catalog, coverage and settings, and per item last_hour and the recent ring
                               # (SPEC §2.4, BZ15, BZ32); 11: per item med14, the 14-day median (SPEC §4.3, BZ37);
                               # 12: per item expired_share and the measured undercut_share, from auction lifetimes
                               # (SPEC §2.4, BZ23, BZ29); 13: the tooltip's market lines (M33b): the market's
                               # commodity cancel share, per item commodity, sell-through per lookback, typical supply
                               # over 7 and 14 days, Sell Chance Now, each sell window's 24 h chance and each buy
                               # window's found share (SPEC §2.4, §4.3, BZ40, BZ41, TT36-TT38); 14: the compact form,
                               # no new field: profiles run-length coded and items as rows under `item_fields` (BZ47);
                               # 15: per item unseen_per_day, the part of sold_per_day estimated sold before first sight
                               # (BZ45, BZ49); 16: per item sold_med7 and sold_units7, the units-weighted median of
                               # the last 7 days' sold prices and its units (SPEC §2.4 Sold prices, BZ53, BZ54);
                               # 17: per item the price level, its source, its sold units and the sold curve, and
                               # the settings' level_divides_by_pattern (SPEC §3.3 The price level, BZ71);
                               # 18: per item the sales profile, busy held 3 days (SPEC §3.3 Sales profiles, BZ73);
                               # 19: per item the sudden movers, its riser and faller records (SPEC §3.3.7, BZ75);
                               # 20: per item the cheap facts: cheap_seen_ms, cheap_times7, cheap_wait_h (SPEC §3.3,
                               # §3.4B When mats are bought, BZ77)
# Fields each schema added, so to_json can write the previous schema for older readers (SPEC §2.4, BZ18).
ADDED_IN = {10: {"document": ("catalog", "coverage", "settings", "ages_at_ms"),
                 "item": ("last_hour", "recent_closes", "recent_sold", "recent_listed", "recent_units")},
            11: {"document": (), "item": ("med14",)},
            12: {"document": (), "item": ("expired_share", "undercut_share")},
            13: {"document": ("cancel_share",),
                 "item": ("commodity", "sell_through", "sell_through_how", "supply7", "supply14", "sell_chance"),
                 "window": ("chance24", "found_share")},
            14: {"document": (), "item": ()},
            15: {"document": (), "item": ("unseen_per_day",)},
            16: {"document": (), "item": ("sold_med7", "sold_units7")},
            17: {"document": (), "item": ("level", "level_source", "level_units", "sold_curve"),
                 "settings": ("level_divides_by_pattern",)},
            18: {"document": (), "item": ("sales_profile",)},
            19: {"document": (), "item": ("movers",)},
            20: {"document": (), "item": ("cheap_seen_ms", "cheap_times7", "cheap_wait_h")}}
COMPACT_SINCE = 14             # the schema from which profiles are run-length coded and items written as rows (BZ47)
PROFILE_FIELDS = ("how", "how_weeks", "sales_how", "sales_weeks", "supply_how", "supply_weeks")


class IntelVersionError(ValueError):
    """Intelligence written by a newer AHSync than this one."""


@dataclass(frozen=True, slots=True)
class IntelWindow:
    """One selling or buying window (SPEC §3.3.4, §3.3.6, W15). Slots are hours of the week, 0 = Mon 00:00 UTC.

    Its weekday, start and end follow from start_slot and hours, its strength from weeks
    (patterns.Window.strength), and its forecast time is the document's built_ms (kept once per document, not
    per window). The forecast fields are None in documents before schema 9, and for an item without a price level.
    """

    start_slot: int
    hours: int                            # length in slots
    best_slot: int                        # selling: the peak hour; buying: the cheapest hour
    how_avg: float                        # average price ratio over the window
    weeks: int                            # weeks of data behind it (the fewest of its slots)
    expected_price: int | None = None     # copper: level × how_avg × trend factor, clamped (§3.3.4 forecast)
    exec_qty: int | None = None           # units the market can take there: the window's liquidity cap
    conf: int | None = None               # confidence %, the window's weeks as the pattern component (§3.3.5)
    # Schema 13 (SPEC §4.3 TT38): a selling window's chance that a 24 h post at its expected price, at its best hour,
    # sells before it expires; a buying window's share of recent weeks (half-life weighted) whose lowest listing in
    # it was at or below its expected price. None without the inputs, and before schema 13.
    chance24: float | None = None
    found_share: float | None = None


@dataclass(frozen=True, slots=True)
class ItemIntel:
    """One item's market intelligence (SPEC §3.3, §3.3.6). None means unavailable, never 0."""

    key: int
    cur: int | None                       # lowest buyout, copper
    cur_qty: int | None                   # units at it
    cur_age_ms: int | None
    med7: int | None
    med30: int | None
    p10_30: int | None
    p90_30: int | None
    trend7: float                         # % per day
    sold_per_day: float | None            # estimated sales per day (SPEC §3.3.6)
    expired_per_day: float | None
    listed_per_day: float | None
    volume_source: str | None             # the source covering most of the last 7 days (its kind: volume_kind)
    days_by_source: dict[str, int]
    post_price: int | None
    ref_stack: int
    chance: float                         # P for posting one reference stack now
    volume_unknown: bool
    sell_value: float | None              # E_post per unit posting now, float copper
    conf: int                             # confidence %
    units_on_ah: int | None               # current listed supply
    book_age_ms: int | None
    book: tuple[tuple[int, int, int, int], ...] = field(default=())   # latest depth: (price, stack, band, count)
    # Weekly patterns (SPEC §3.3.4, §3.3.6), packed (SPEC §5.0 contents, W13): 168 comma-separated
    # ratios in thousandths and 168 week counts; "" means no data (flat 1.0, 0 weeks).
    # engine.profile.unpack reads them.
    how: str = ""
    how_weeks: str = ""
    sales_how: str = ""
    sales_weeks: str = ""
    supply_how: str = ""
    supply_weeks: str = ""
    seasonality: int | None = None        # strength 0-100; None = insufficient evidence
    sell_windows: tuple[IntelWindow, ...] = ()     # up to top_sell_windows, best sell_score first
    buy_windows: tuple[IntelWindow, ...] = ()      # up to top_buy_windows, highest actionable value first (W14)
    curve: str = ""                       # 24 × 8 encoded P grid (SPEC §3.1.1); "" when sales are unknown
    curve_hour: int | None = None         # hour number floor(ms / 3600000) of the curve's first row
    cur_suspect: bool = False             # cur is out of the usual range and unconfirmed: never bought from (FM5)
    median_daily_supply: int | None = None   # typical listed units, 30 days (V23); None without observations
    observed_listing_turnover: float | None = None   # units/day that left the AH, 7 days (V37); info only, never sales
    volume_kind: str | None = None        # volume_source's kind, "ids" | "groups" | "own" (D57); None in documents
                                          # before version 7, which are labelled by source name (views.volume_label)
    closes_30d: int | None = None         # hourly closes in the last 30 days: thin data forecasts no window (PF30); None
                                          # in documents before version 8
    # The hourly state (SPEC §2.4, schema 10; BZ32): units sold, expired and newly listed between the two newest
    # snapshots, and the last 24 hours as packed rings of 24 comma-separated values, oldest first ("" for an hour
    # without a snapshot): closes in copper, sold units, listed units, units on the AH. None / "" before schema 10
    # and in a document no hourly run has touched.
    last_hour: tuple[float, float, float] | None = None
    recent_closes: str = ""
    recent_sold: str = ""
    recent_listed: str = ""
    recent_units: str = ""
    med14: int | None = None              # the 14-day median, copper (SPEC §4.3 Price history); None before schema 11
    # The share of the listings that ended in 30 days that expired (auction lifetimes, SPEC §2.4, BZ23). None without an
    # ended listing, and before schema 12.
    expired_share: float | None = None
    # u(p) at the post-now price: the share of the last 7 days' new units listed at or below that position against the
    # book (SPEC §3.3.2, BZ29); the chance and the curve used it. None without that history (the default applied).
    undercut_share: float | None = None
    # Schema 13 (M33b; SPEC §2.4, §4.3). Seen in Blizzard's commodities list (None without auction lifetimes).
    commodity: bool | None = None
    # Sell-through at the lowest price over 7, 14 and 30 days, 0-1, None for "—" (BZ41); how each was had, one
    # character per lookback: m measured, e est. (cancels estimated), c class est., - none.
    sell_through: tuple[float | None, float | None, float | None] = (None, None, None)
    sell_through_how: str = "---"
    supply7: int | None = None            # typical listed units over 7 and 14 days (median_daily_supply, TT36)
    supply14: int | None = None
    # Sell Chance Now (TT37): a 24 h post of the reference stack at cur sells before it expires; None without sales.
    sell_chance: float | None = None
    # Schema 15 (BZ49). Of sold_per_day, the units a day estimated sold before their listings were first seen (BZ45);
    # None when the main volume source isn't auction ids or nothing was estimated.
    unseen_per_day: float | None = None
    # Schema 16 (BZ53, BZ54). The units-weighted median of the last 7 days' sold prices, copper, and the units behind
    # it; None and 0.0 without any (a desktop-built document has none). Published beside the ask medians, read by
    # nothing until the sold-price switch (SPEC §2.4 Sold prices).
    sold_med7: int | None = None
    sold_units7: float = 0.0
    # Schema 17 (BZ71). The price level (SPEC §3.3): copper, "sold" or "asks", the sold units in 30 days behind it,
    # and the clean sold curve (copper at the 0, 10, 25, 50, 75, 90 and 100th percentiles) when it has 20 weighted
    # units. None, None, 0.0 and None in older documents: `published_level` builds an ask level from the medians.
    level: int | None = None
    level_source: str | None = None
    level_units: float = 0.0
    sold_curve: tuple[int, ...] | None = None
    # Schema 18 (SPEC §3.3 Sales profiles, BZ73): "commodity", "busy", "thin" or "rare", the busy line held 3 days
    # (engine.sales_profile). None in older documents: `published_profile` derives it from the curve, unheld.
    sales_profile: str | None = None
    # Schema 19 (SPEC §3.3.7, BZ75): the open riser episode, the faller one, both (riser first) or none (engine.risers).
    # Empty in older documents, and for an item whose record a reader found malformed (FM93).
    movers: tuple[risers.Mover, ...] = ()
    # Schema 20 (SPEC §3.3 cheapSeen, BZ77): from the 7 days of hourly closes med7 reads, the start of the newest hour
    # at or under med7 (the hourly mode moves it to the hour of a cheaper snapshot), the dear spells that came back and
    # their median length in hours (engine.buy_timing.cheap_facts). None in older documents, when med7 is not from
    # hourly closes, and for an item whose fields a reader found malformed (FM96): its mats are then bought now.
    cheap_seen_ms: int | None = None
    cheap_times7: int | None = None
    cheap_wait_h: int | None = None


@dataclass(frozen=True)
class MarketIntelligence:
    """Everything analysis says about one market at one time."""

    market: str
    built_ms: int                         # when analysis ran
    observations_until_ms: int | None     # the newest observation it used
    volume_method_version: int            # SPEC §3.3.6
    items: dict[int, ItemIntel]
    schema_version: int = INTEL_SCHEMA_VERSION
    # The cloud document's extras (SPEC §2.4, schema 10): item key -> [name, quality, item_class, vendor_sell, stack,
    # source], source "forever" or "classic1x" (Classic Era's static data, for what Forever's lacks);
    # the hours observed as (first hour, last hour) ranges, hour numbers floor(ms / 3600000); the MarketSettings the
    # baselines were built with, by field name. Empty in a desktop-built document and before schema 10.
    catalog: dict[int, tuple] = field(default_factory=dict)
    coverage: tuple[tuple[int, int], ...] = ()
    settings: dict[str, object] = field(default_factory=dict)
    # The time every item's cur_age_ms and book_age_ms count back from (schema 10): a cloud document's prices'
    # time, which moves hourly while built_ms doesn't. None means built_ms (a desktop-built document).
    ages_at_ms: int | None = None
    # The commodity listings that left early and were cancelled, over 30 days, 0-1 (BZ40, schema 13); None without.
    cancel_share: float | None = None


def price_level(i: ItemIntel) -> int | None:
    """The price level forecasts start from (SPEC §3.3; R21): the published level, else the ask level its medians give.

    Args:
        i: The item's intelligence.

    Returns:
        Copper; None when there is neither a level nor a median.
    """
    return published_level(i).level


def unit_value(i: ItemIntel, post_value: str, falling_trend_pct: float) -> float | None:
    """What one unit of an item is worth posted now, by the plan's money rule (SPEC §3.3.2 Full value; sell-all S3).

    The document's `sell_value` stays the expected value of a reference stack posted now; under post_value "full" the
    desktop values a unit in full instead, its post price after the cut, unless the item is falling (sizing.falling),
    which keeps the expected value (decision 8).

    Args:
        i: The item's intelligence.
        post_value: Config post_value, "expected" or "full".
        falling_trend_pct: Config falling_trend_pct, % a day.

    Returns:
        Float copper a unit; None without a post price (full) or a sell value (expected).
    """
    if post_value != "full" or sizing.falling(i.trend7, i.movers, falling_trend_pct):
        return i.sell_value
    return None if i.post_price is None else i.post_price * (1 - fees.AH_CUT)


def valued(items: dict[int, ItemIntel], post_value: str, falling_trend_pct: float) -> dict[int, ItemIntel]:
    """The items with `sell_value` read by the plan's money rule, for everything that plans or values a post.

    Args:
        items: Item key -> intelligence, as the document gives it.
        post_value: Config post_value.
        falling_trend_pct: Config falling_trend_pct.

    Returns:
        The same dict under "expected"; under "full" a new one with each item's sell_value from unit_value.
    """
    if post_value != "full":
        return items
    return {k: replace(i, sell_value=unit_value(i, post_value, falling_trend_pct)) for k, i in items.items()}


def published_level(i: ItemIntel) -> lifetime_prices.Level:
    """An item's price level and bounds as its document gives them (SPEC §3.3 The price level, BZ71).

    A schema-17 document carries the level, its source and the sold curve; an older one is priced from the ask
    level its medians give. The bounds follow §3.3's rule from the curve and `p10_30`.

    Args:
        i: The item's intelligence.

    Returns:
        The Level; all None without a level.
    """
    level, source = i.level, i.level_source
    if source is None:
        level, source = lifetime_prices.ask_level(i.med7, i.med14, i.med30), "asks"
    return lifetime_prices.level_with_bounds(level, source, i.level_units, i.sold_curve, i.p10_30)


def published_profile(i: ItemIntel) -> str:
    """An item's sales profile as its document gives it (SPEC §3.3 Sales profiles, P32, BZ73).

    A schema-18 document carries it, the busy line held 3 days; an older one is classified from its own fields,
    the sold curve standing for busy (the raw status, no hold), so the demand spread gates as it did.

    Args:
        i: The item's intelligence.

    Returns:
        "commodity", "busy", "thin" or "rare".
    """
    if i.sales_profile is not None:
        return i.sales_profile
    priced = published_level(i)
    return sales_profile.classify(bool(i.commodity), priced.curve is not None, priced.source, i.sold_per_day)


def pattern_at(i: ItemIntel, at_ms: int) -> float:
    """The item's price ratio at an hour, from its stored `how` (SPEC §3.3.4; PP5).

    Args:
        i: The item's intelligence.
        at_ms: The hour, UTC ms.

    Returns:
        The ratio of that hour of the week, as the document stores it (thousandths); 1.0 without a pattern.
    """
    values = profile.unpack_values(i.how)
    return 1.0 if values is None else values[slot_of(at_ms // HOUR_MS)]


def price_acceptance(i: ItemIntel) -> sellprob.Acceptance:
    """What the price acceptance reads of an item's document (SPEC §3.3.2, P28): its level, sold curve and pattern.

    Args:
        i: The item's intelligence.

    Returns:
        The Acceptance; without a level or a curve it accepts every price. It carries the sales profile, which
        gates the demand spread (P31, P32).
    """
    priced = published_level(i)
    return sellprob.Acceptance(priced.level, priced.curve, profile.unpack_values(i.how), published_profile(i))


def supply_level(i: ItemIntel) -> int | None:
    """The supply the liquidity cap starts from: listed now, else the 30-day median daily supply (V23).

    Args:
        i: The item's intelligence.

    Returns:
        Units; None when neither is known.
    """
    return i.units_on_ah if i.units_on_ah is not None else i.median_daily_supply


def others_supply(i: ItemIntel, own_units: int) -> int | None:
    """The supply a liquidity cap counts others' by: listed now less your own units (SPEC §3.4 Liquidity, R31, R33).

    A book names no seller, so what is listed now counts your auctions; the 30-day median, used when nothing is
    listed now, is no listing and is taken as it is.

    Args:
        i: The item's intelligence.
        own_units: Your units listed now.

    Returns:
        Units, never below 0; None when neither supply is known.
    """
    supply = supply_level(i)
    if supply is None or i.units_on_ah is None:
        return supply
    return max(0, supply - own_units)


def buying_view(items: dict[int, ItemIntel], prices_ms: int | None) -> dict[int, ItemIntel]:
    """The items as the plan may buy them: on a cloud market, one the newest snapshot didn't list has nothing to buy
    (SPEC §3.4D.6, BZ51).

    A cloud document's every snapshot is the whole auction house, and it keeps an unlisted item's last book with its
    age growing (ahcloud.hourly), which is a price to show and to sell your own stock by (BZ50), not units for sale.

    Args:
        items: Item key -> intelligence (cur_age_ms counts back from the document's prices; a scan after them is
            negative, IU6).
        prices_ms: A cloud document's prices time (ages_at_ms); None for a desktop-built one, whose items stand.

    Returns:
        The items, each one older than the prices with no cheapest price, no units at it, no book and no listed supply.
    """
    if prices_ms is None:
        return items
    return {key: replace(i, cur=None, cur_qty=None, book=(), units_on_ah=0)
            if i.cur is not None and i.cur_age_ms is not None and i.cur_age_ms > 0 else i for key, i in items.items()}


def ages_reference_ms(intel: MarketIntelligence) -> int:
    """The time a document's ages count back from (SPEC §2.4; price ages, §3.4D.6).

    Args:
        intel: The intelligence.

    Returns:
        ages_at_ms, or built_ms when it is None.
    """
    return intel.built_ms if intel.ages_at_ms is None else intel.ages_at_ms


def age_now_ms(age_ms: int | None, now_ms: int, reference_ms: int) -> int | None:
    """An age stored relative to a document's reference time, as of now (SPEC §3.4D.6).

    A price seen after the reference (your in-game scan, IU6) is stored as a negative age, so this one rule ages
    every price the same way.

    Args:
        age_ms: The stored age (cur_age_ms), or None.
        now_ms: Now, UTC ms.
        reference_ms: ages_reference_ms of the document.

    Returns:
        The age now, never below 0; None for None.
    """
    return None if age_ms is None else max(0, age_ms + now_ms - reference_ms)


def to_json(intel: MarketIntelligence, schema: int | None = None) -> str:
    """Serialize intelligence deterministically, in its own schema or an older one (SPEC §2.4, BZ18).

    Args:
        intel: The intelligence.
        schema: Write as this schema: the fields added after it are left out and `schema_version` says it. None
            writes the intelligence's own schema. Schema changes are additive, so an older reader reads it whole.
            From schema 14 each item is a row of `item_fields`' values and the profiles are written as the record
            holds them (run-length coded when `profile.pack` made them); an older schema gets them plain and each
            item as an object (BZ47).

    Returns:
        JSON text with sorted keys; item and catalog keys become strings.

    Raises:
        ValueError: schema is newer than the intelligence's or older than the oldest one ADDED_IN can produce.
    """
    target = intel.schema_version if schema is None else schema
    if target > intel.schema_version or target < min(ADDED_IN, default=target) - 1:
        raise ValueError(f"cannot write schema {target} from schema {intel.schema_version}")
    body = asdict(intel)
    body["items"] = {str(k): v for k, v in sorted(body["items"].items())}
    body["catalog"] = {str(k): list(v) for k, v in sorted(body["catalog"].items())}
    for version in sorted(ADDED_IN):
        if version > target:
            for name in ADDED_IN[version]["document"]:
                body.pop(name)
            for name in ADDED_IN[version].get("settings", ()):      # an older reader refuses a key it doesn't know
                body.get("settings", {}).pop(name, None)
            for item in body["items"].values():
                for name in ADDED_IN[version]["item"]:
                    item.pop(name)
                for window in item["sell_windows"] + item["buy_windows"]:
                    for name in ADDED_IN[version].get("window", ()):
                        window.pop(name)
    if target < COMPACT_SINCE:                 # an older reader expects plain profiles; 14 keeps the record's own form
        _profile_form(body["items"].values(), profile.plain)
    else:
        dropped = {name for version, added in ADDED_IN.items() if version > target for name in added["item"]}
        names = body["item_fields"] = sorted(f.name for f in fields(ItemIntel) if f.name not in dropped)
        body["items"] = {key: [item[name] for name in names] for key, item in body["items"].items()}
    body["schema_version"] = target
    return json.dumps(body, sort_keys=True, separators=(",", ":"))


def _profile_form(items, form) -> None:
    """Rewrite each item's packed profile strings in one form, in place (BZ47).

    Args:
        items: The items as dicts (asdict's), changed in place.
        form: How to rewrite one string: profile.plain.
    """
    for item in items:
        for name in PROFILE_FIELDS:
            item[name] = form(item[name])


MOVER_STATES = {risers.UP: ("rising", "holding", "fading"), risers.DOWN: ("falling", "holding", "recovering")}
MOVER_FIELDS = tuple(f.name for f in fields(risers.Mover))


def read_movers(key: str, raw: object) -> tuple[risers.Mover, ...]:
    """An item's movers as a document gives them, or none when any record is malformed (SPEC §3.3.7, FM93).

    A document crosses a trust boundary (it is downloaded), so each record is checked before the page reads it;
    a bad one costs that item its movers and one log line, never the document.

    Args:
        key: The item key as the document writes it.
        raw: The item's `movers` value.

    Returns:
        The records, riser first; () when raw is malformed (logged with the key).
    """
    try:
        if not isinstance(raw, list) or len(raw) > 2:
            raise ValueError("not a list of at most two records")
        found = tuple(_mover(record) for record in raw)
        if len({m.direction for m in found}) != len(found):
            raise ValueError("two records in one direction")
        return tuple(sorted(found, key=lambda m: m.direction != risers.UP))
    except (ValueError, TypeError) as error:
        log.warning("item %r: malformed movers dropped (%s)", key, error)   # %r: the key is not yet checked
        return ()


def _mover(record: object) -> risers.Mover:
    """One mover record, checked (FM93).

    Args:
        record: A record as the document gives it.

    Returns:
        The Mover.

    Raises:
        ValueError: a field is missing or extra, or a value is out of range.
    """
    if not isinstance(record, dict) or set(record) != set(MOVER_FIELDS):
        raise ValueError("fields differ from the record's")
    direction, days = record["direction"], record["days"]
    if direction not in MOVER_STATES or record["state"] not in MOVER_STATES[direction]:
        raise ValueError("bad direction or state")
    prices_ok = all(_count(record[name], 1) for name in ("baseline", "level", "extreme"))
    units_ok = all(record[name] is None or _count(record[name], 0) for name in ("units", "units_before"))
    days_ok = isinstance(days, list) and len(days) == risers.MOVER_SPARK_DAYS and all(
        d is None or _count(d, 1) for d in days)
    if not (prices_ok and units_ok and days_ok and _count(record["held_days"], 1)):
        raise ValueError("a value out of range")
    return risers.Mover(**{**record, "days": tuple(days)})


CHEAP_FIELDS = ("cheap_seen_ms", "cheap_times7", "cheap_wait_h")


def read_cheap(key: str, item: dict, latest_ms: int) -> dict:
    """An item's cheap facts as a document gives them, or all three None when any is malformed (SPEC §3.3, FM96).

    A document crosses a trust boundary, and a bad fact must never make a buy wait: without them a mat is bought now.

    Args:
        key: The item key as the document writes it.
        item: The item's fields; the three are read, not changed.
        latest_ms: The document's newest observation time, UTC ms: no cheap hour can be later.

    Returns:
        {name: value} for the three fields: as given when each is None or a whole number in range (cheap_seen_ms at
        most latest_ms), else all None (logged with the key).
    """
    seen, times, wait = (item.get(name) for name in CHEAP_FIELDS)
    ok = (all(name in item for name in CHEAP_FIELDS) and (seen is None or (_count(seen, 0) and seen <= latest_ms))
          and (times is None or _count(times, 0)) and (wait is None or _count(wait, 0)))
    if ok:
        return {name: item[name] for name in CHEAP_FIELDS}
    log.warning("item %r: malformed cheap facts dropped", key)      # %r: the key is not yet checked
    return dict.fromkeys(CHEAP_FIELDS)


def _count(value: object, least: int) -> bool:
    """Whether a value is a whole number (not a bool) of at least `least`.

    Args:
        value: The value.
        least: The smallest allowed.

    Returns:
        True for an int >= least.
    """
    return isinstance(value, int) and not isinstance(value, bool) and value >= least


_DECODER = json.JSONDecoder()
_SPACE = re.compile(r"[ \t\n\r]*")       # JSON's whitespace


def _walk_object(text: str, at: int, member: Callable[[str, int], int]) -> int:
    """Step through the JSON object at text[at] one member at a time, never decoding it whole (BZ80).

    Args:
        text: JSON text.
        at: Index of the object (whitespace before it is skipped).
        member: Called with each member's key and the index of its value; returns the index just after the value.

    Returns:
        The index just after the object's closing brace.

    Raises:
        ValueError: The text at `at` is not a well-formed object (json.JSONDecodeError is one).
    """
    at = _SPACE.match(text, at).end()
    if text[at:at + 1] != "{":
        raise ValueError(f"expected an object at {at}")
    at = _SPACE.match(text, at + 1).end()
    if text[at:at + 1] == "}":
        return at + 1
    while True:
        if text[at:at + 1] != '"':
            raise ValueError(f"expected a key at {at}")
        key, at = _DECODER.raw_decode(text, at)
        at = _SPACE.match(text, at).end()
        if text[at:at + 1] != ":":
            raise ValueError(f"expected ':' at {at}")
        at = _SPACE.match(text, member(key, _SPACE.match(text, at + 1).end())).end()
        if text[at:at + 1] == "}":
            return at + 1
        if text[at:at + 1] != ",":
            raise ValueError(f"expected ',' or '}}' at {at}")
        at = _SPACE.match(text, at + 1).end()


def _skip_value(text: str, at: int) -> int:
    """Decode one JSON value and drop it.

    Args:
        text: JSON text.
        at: Index of the value.

    Returns:
        The index just after it.
    """
    return _DECODER.raw_decode(text, at)[1]


_NOT_AN_OBJECT = "not an object"          # _read_header's items when the (last) `items` is no JSON object


def _item_offsets(text: str, at: int) -> tuple[dict[str, int], int]:
    """Where each item of the items object at text[at] starts, its value decoded and dropped (BZ80).

    Args:
        text: JSON text.
        at: Index of the items object.

    Returns:
        (item key as written -> index of its value, index just after the object). A repeated key keeps its first
        position and its last value, as json.loads does.
    """
    offsets: dict[str, int] = {}

    def member(key: str, value_at: int) -> int:
        """Note one item's value and step over it.

        Args:
            key: The item key as written.
            value_at: Index of its value.

        Returns:
            The index just after the value.
        """
        offsets[key] = value_at
        return _skip_value(text, value_at)

    return offsets, _walk_object(text, at, member)


def _read_header(text: str) -> tuple[dict, dict[str, int] | str | None]:
    """A document's top-level members except `items`, and where each item starts (BZ80).

    Each item is decoded and dropped here, so the pass costs time, not memory: the items need members that the
    sorted keys put after them (`schema_version`, `observations_until_ms`). Nothing about `items` is refused
    here, so a newer schema is still refused as one whatever its items look like.

    Args:
        text: From to_json.

    Returns:
        (member name -> value for every member but items; item key -> index of its value, or _NOT_AN_OBJECT when
        the last `items` is not an object, or None without `items`).

    Raises:
        ValueError: Malformed JSON, or text after the document.
    """
    header: dict = {}
    items: dict[str, int] | str | None = None

    def member(key: str, at: int) -> int:
        """Keep a top-level member's value, or note where the items start.

        Args:
            key: The member's name.
            at: Index of its value.

        Returns:
            The index just after the value.
        """
        nonlocal items
        if key != "items":
            header[key], end = _DECODER.raw_decode(text, at)
            return end
        if text[at:at + 1] == "{":
            items, end = _item_offsets(text, at)
            return end
        items = _NOT_AN_OBJECT
        return _skip_value(text, at)

    end = _walk_object(text, 0, member)
    if _SPACE.match(text, end).end() != len(text):
        raise ValueError(f"text after the document at {end}")
    return header, items


def _read_item(key: str, item: object, names: list[str] | None, header: dict) -> ItemIntel:
    """One item's record from its decoded JSON.

    Args:
        key: The item key as written (a string).
        item: Its row of item_fields' values (schema 14 on), or its object (older schemas).
        names: The document's item_fields; None before schema 14.
        header: The document's other top-level members (schema_version, built_ms, observations_until_ms).

    Returns:
        The ItemIntel.

    Raises:
        ValueError, KeyError, TypeError: When the item is malformed.
    """
    if names is not None:                      # schema 14's rows (BZ47); a row of the wrong length is refused
        if not isinstance(item, list):
            raise ValueError(f"item {key} is not a row")
        item = dict(zip(names, item, strict=True))
    item["book"] = tuple(tuple(row) for row in item["book"])
    if header["schema_version"] < 3:           # version 2's unpacked profiles are dropped: the next refresh rebuilds them
        for name in PROFILE_FIELDS:
            item.pop(name, None)
    for name in ("sell_windows", "buy_windows"):
        if name in item:
            item[name] = tuple(IntelWindow(**w) for w in item[name])
    if item.get("last_hour") is not None:
        item["last_hour"] = tuple(item["last_hour"])
    if "sell_through" in item:
        item["sell_through"] = tuple(item["sell_through"])
    if item.get("sold_curve") is not None:
        item["sold_curve"] = tuple(item["sold_curve"])
    if "movers" in item:
        item["movers"] = read_movers(key, item["movers"])
    if "cheap_seen_ms" in item:
        item.update(read_cheap(key, item, max(header["built_ms"], header.get("observations_until_ms") or 0)))
    return ItemIntel(**item)


def from_json(text: str) -> MarketIntelligence:
    """Read intelligence back (AR2), one item at a time (BZ80).

    A whole document decoded at once is a JSON tree as large again as the records built from it (646 MB at the
    peak to hold 344 MB, the live document of 2026-12-06), and the process keeps that peak; so the top-level
    members are read first, then each item is decoded and turned into its record before the next.

    Args:
        text: From to_json.

    Returns:
        The intelligence.

    Raises:
        IntelVersionError: When it was written with a newer schema version.
        ValueError, KeyError, TypeError: When it is malformed.
    """
    header, offsets = _read_header(text)
    if header["schema_version"] > INTEL_SCHEMA_VERSION:
        raise IntelVersionError(f"intelligence from a newer AHSync (schema {header['schema_version']}, "
                                f"this reads up to {INTEL_SCHEMA_VERSION})")
    if offsets is None:
        raise KeyError("items")
    if not isinstance(offsets, dict):
        raise ValueError("items must be an object")
    names = header.get("item_fields")
    if names is not None and not (isinstance(names, list) and all(isinstance(n, str) for n in names)
                                  and len(set(names)) == len(names)):
        raise ValueError("item_fields must be a list of distinct field names")
    items = {int(key): _read_item(key, _DECODER.raw_decode(text, at)[0], names, header) for key, at in offsets.items()}
    catalog = {int(k): tuple(v) for k, v in header.get("catalog", {}).items()}
    coverage = tuple(tuple(r) for r in header.get("coverage", ()))
    return MarketIntelligence(header["market"], header["built_ms"], header["observations_until_ms"],
                              header["volume_method_version"], items, header["schema_version"], catalog, coverage,
                              dict(header.get("settings", {})), header.get("ages_at_ms"), header.get("cancel_share"))
