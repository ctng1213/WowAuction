"""The sudden-movers evidence, reproduced over the engine's rule (plan sudden-movers MV2; SPEC §3.3.7).

    python tools/movers_report.py --history <history.db> --out docs/plans/sudden-movers-report.md
        [--market <id>] [--first YYYY-MM-DD] [--last YYYY-MM-DD] [--item <key> ...]

Opens the history read-only and, for every item and every evaluation day (a UTC midnight, "now"), asks
`engine/risers` whether it is a riser or a faller. The rule as approved runs through `risers.mover` itself; the
sensitivity variants (another threshold, sustain or baseline length, or a faller without its steady tests) run
`risers.day_medians` and `risers.walk` with the module's constants set for the variant and restored after.

The measurement choices of the evidence (docs/plans/sudden-risers-evidence.md §2, §12), stated again in the
report's header:

- An item is evaluated on a day when it has at least 84 hourly closes in the 14 days before it.
- The gate: the mean of `volume_d1` (src `blizzard`) sold over the 7 days before the evaluation day, at least the
  gate's sold a day, and that mean times the baseline at least the gate's gold a day.
- An entry, as each half of the evidence counted it (the two scratch scripts differed; plan MV2 note R1):
  - a riser: the item joins the gated list (not on it the day before, or on it with another episode), including
    an item that crosses the gate partway through an episode. The day before the first evaluation day is
    evaluated too, so a row already listed then is not an entry;
  - a faller: the rule fires and the item passes the gate that day (listed, held exactly the sustain days).
- 48 h outcome: the median close of the 48 hours from the evaluation day's start, when the history covers all 48
  hours and they hold at least 24 closes. A riser
  held at baseline +10% or more and fell back under +5%; a faller is still down at -10% or more and bounced back
  over -5%.
- Day 7: the day median a week after the entry's day median (the evaluation day + 6), against the baseline and the
  entry price (the episode's newest known day median on the evaluation day).

Standard library only. Prints nothing secret: the history holds market data only.
"""
from __future__ import annotations

import argparse
import sqlite3
import sys
from bisect import bisect_left
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from itertools import groupby
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ahsync.history.hourly_codec import decode_candle_day  # noqa: E402
from ahsync.history.hourly_sql import register_hourly_functions  # noqa: E402
from ahsync.engine import risers  # noqa: E402
from ahsync.engine.prices import median  # noqa: E402
from ahsync.engine.risers import DAY_MS, DOWN, UP  # noqa: E402

MARKET = "forever.normal.horde.us"
SRC = "blizzard"
HOUR_MS = 3_600_000
GOLD = 10_000                         # copper in a gold
ELIGIBLE_CLOSES = 84                  # closes an item needs in the 14 days before a day to be evaluated
ELIGIBLE_DAYS = 14
GATE_DAYS = 7                         # the sold-a-day mean's days
OUTCOME_HOURS = 48
OUTCOME_MIN_CLOSES = 24
DAY7_OFFSET = 6                       # the evaluation day + 6: a week after the entry's day median
DEFAULT_GATE = (20, 50)               # sold a day, gold a day
RISER_GATES = ((0, 0), (1, 5), (5, 10), (5, 25), (20, 25), (20, 50), (20, 100), (50, 250), (100, 500))
FALLER_GATES = ((5, 10), (20, 50), (20, 100), (50, 250))
LIST_GATES = ((20, 50), (20, 100), (20, 250), (20, 500))
TOP_ROWS = 20                         # rows of the newest day's lists shown
SUPPLY_SPLITS = ("supply up 30%+", "supply not up")


@dataclass(frozen=True)
class Variant:
    """One version of the rule to measure.

    `threshold` is in percent, `sustain` and `baseline_days` in days; `steady` False drops a faller's two steady
    tests; `gates` are (sold a day, gold a day) pairs measured over this variant's listings.
    """

    name: str
    direction: str
    threshold: int = risers.MOVER_THRESHOLD_PCT
    sustain: int = risers.MOVER_SUSTAIN_DAYS
    baseline_days: int = risers.MOVER_BASELINE_DAYS
    steady: bool = True
    gates: tuple[tuple[int, int], ...] = (DEFAULT_GATE,)

    @property
    def approved(self) -> bool:
        """Whether this is the rule as approved, run through `risers.mover` itself.

        Returns:
            True when every parameter is the engine's own.
        """
        return (self.threshold, self.sustain, self.baseline_days, self.steady) == (
            risers.MOVER_THRESHOLD_PCT, risers.MOVER_SUSTAIN_DAYS, risers.MOVER_BASELINE_DAYS, True)


RISER_VARIANTS = (
    Variant("+20%, 2 d, 7 d", UP, gates=RISER_GATES),
    *(Variant(f"+{t}%, 2 d, 7 d", UP, threshold=t) for t in (15, 25, 30, 40, 50)),
    Variant("+20%, 1 d, 7 d", UP, sustain=1),
    Variant("+20%, 3 d, 7 d", UP, sustain=3),
    Variant("+20%, 2 d, 5 d", UP, baseline_days=5),
    Variant("+20%, 2 d, 10 d", UP, baseline_days=10),
)
FALLER_VARIANTS = (
    Variant("-20%, 2 d, both steady tests", DOWN, gates=FALLER_GATES),
    Variant("-20%, 2 d, no steady test", DOWN, steady=False),
    *(Variant(f"-{t}%, 2 d", DOWN, threshold=t) for t in (15, 25, 30)),
    Variant("-20%, 1 d", DOWN, sustain=1),
    Variant("-20%, 3 d", DOWN, sustain=3),
)


@dataclass
class Item:
    """One item's history: hourly closes and units listed (ascending hour ms), sold a day, and its kind."""

    key: int
    hours: list[int]                   # hour start ms, ascending
    closes: list[int]                  # close copper, one per hour
    units: list[tuple[int, int]]       # (hour start ms, units listed), hours with a NULL count left out
    sold: dict[int, float]             # UTC day -> units sold (volume_d1)
    commodity: bool
    end_ms: int                        # the history's end: its newest hour's start + 1 hour


@dataclass(frozen=True)
class Listing:
    """An item on the list on one evaluation day: its episode and what the gate and the outcomes need."""

    start: int                         # the episode's first sustain day
    baseline: int                      # copper
    level: int                         # the episode's newest known day median, copper (the entry price)
    sold: float                        # mean sold a day over the 7 days before
    supply_up: bool
    state: str = ""
    held_days: int = 0


@dataclass
class Tally:
    """One variant under one gate: its entries, their outcomes and the list length each day."""

    entries: int = 0
    items: set[int] = field(default_factory=set)
    outcomes: int = 0
    good: int = 0                      # a riser held / a faller still down, at 48 h
    bad: int = 0                       # fell back / bounced back, at 48 h
    day7: int = 0
    day7_good: int = 0                 # still up / still down at day 7
    day7_entry: int = 0                # day 7 at or above the entry price (a faller: entry +6%)
    day7_ratios: list[float] = field(default_factory=list)
    listed: Counter = field(default_factory=Counter)   # evaluation day -> rows on the list


@contextmanager
def rule(variant: Variant) -> Iterator[None]:
    """Set `engine/risers`' constants (and, without steady tests, its `steady`) for a variant, restored after.

    Args:
        variant: The variant to run.

    Yields:
        Nothing; the engine module is patched for the duration.
    """
    saved = (risers.MOVER_THRESHOLD_PCT, risers.MOVER_SUSTAIN_DAYS, risers.MOVER_BASELINE_DAYS, risers.steady)
    risers.MOVER_THRESHOLD_PCT, risers.MOVER_SUSTAIN_DAYS = variant.threshold, variant.sustain
    risers.MOVER_BASELINE_DAYS = variant.baseline_days
    if not variant.steady:
        risers.steady = lambda medians, day, baseline: True
    try:
        yield
    finally:
        (risers.MOVER_THRESHOLD_PCT, risers.MOVER_SUSTAIN_DAYS, risers.MOVER_BASELINE_DAYS,
         risers.steady) = saved


def newest_hour(conn: sqlite3.Connection, market: str) -> int | None:
    """The newest blizzard hour in the history (its packed day rows, SPEC §3.2).

    Args:
        conn: The history, with the hourly SQL functions registered.
        market: The market id.

    Returns:
        The hour start, UTC ms, or None when the market has no blizzard hours.
    """
    day = conn.execute("SELECT MAX(day) FROM candles_h1d WHERE market = ? AND src = ?", (market, SRC)).fetchone()[0]
    if day is None:
        return None
    hour = conn.execute("SELECT MAX(h1_last(data)) FROM candles_h1d WHERE market = ? AND src = ? AND day = ?",
                        (market, SRC, day)).fetchone()[0]
    return day * DAY_MS + hour * HOUR_MS


def closes(conn: sqlite3.Connection, market: str) -> Iterator[tuple[int, int, int, int | None]]:
    """Every blizzard hour with a close, unpacked from the day rows in key then time order.

    Args:
        conn: The history.
        market: The market id.

    Yields:
        (key, hour start ms, close copper, units listed or None).
    """
    days = conn.cursor().execute(       # the primary key's order (market, key, day, src): no sort
        "SELECT key, day, data FROM candles_h1d WHERE market = ? AND src = ? ORDER BY key, day", (market, SRC))
    for key, day, data in days:
        for hour, (_o, _h, _l, close, qty) in decode_candle_day(data).items():
            if close is not None:
                yield key, day * DAY_MS + hour * HOUR_MS, close, qty


def read_items(conn: sqlite3.Connection, market: str) -> Iterator[Item]:
    """Stream every item's blizzard history, one item at a time, in key order.

    Args:
        conn: The history, opened read-only.
        market: The market id.

    Yields:
        Items with at least one close.
    """
    newest = newest_hour(conn, market)
    commodities = {k for (k,) in conn.execute(
        "SELECT DISTINCT key FROM lifetimes_d1 WHERE market = ? AND commodity = 1", (market,))}
    volumes = groupby(conn.cursor().execute(
        "SELECT key, day, sold FROM volume_d1 WHERE market = ? AND src = ? ORDER BY key, day", (market, SRC)),
        key=lambda row: row[0])
    pending: tuple[int, dict[int, float]] | None = None
    for key, rows in groupby(closes(conn, market), key=lambda row: row[0]):
        rows = list(rows)
        while pending is None or pending[0] < key:
            nxt = next(volumes, None)
            if nxt is None:
                pending = (sys.maxsize, {})
                break
            pending = (nxt[0], {day: sold or 0.0 for _, day, sold in nxt[1]})
        sold = pending[1] if pending[0] == key else {}
        units = [(r[1], r[3]) for r in rows if r[3] is not None]
        yield Item(key, [r[1] for r in rows], [r[2] for r in rows], units, sold,
                   key in commodities, newest + HOUR_MS)


def eligible(item: Item, day: int) -> bool:
    """Whether the item has enough closes in the 14 days before a day to be evaluated on it.

    Args:
        item: The item.
        day: The evaluation day (UTC day number).

    Returns:
        True with at least ELIGIBLE_CLOSES closes in [day - 14, day).
    """
    lo = bisect_left(item.hours, (day - ELIGIBLE_DAYS) * DAY_MS)
    hi = bisect_left(item.hours, day * DAY_MS)
    return hi - lo >= ELIGIBLE_CLOSES


def sold_mean(item: Item, day: int) -> float | None:
    """The mean units sold a day over the 7 days before a day, over the days with a row.

    Args:
        item: The item.
        day: The evaluation day.

    Returns:
        The mean, or None when no day has a row.
    """
    values = [item.sold[d] for d in range(day - GATE_DAYS, day) if d in item.sold]
    return sum(values) / len(values) if values else None


def passes(listing: Listing, gate: tuple[int, int]) -> bool:
    """Whether a listing passes a gate.

    Args:
        listing: The listing.
        gate: (sold a day, gold a day).

    Returns:
        True when sold >= the gate's sold and sold x baseline >= the gate's gold, in copper.
    """
    sold, gold = gate
    return listing.sold >= sold and listing.sold * listing.baseline >= gold * GOLD


def listing(item: Item, medians: dict[int, int], day: int, variant: Variant) -> Listing | None:
    """The item's listing on an evaluation day under a variant, before any gate.

    Args:
        item: The item.
        medians: Its day medians of every complete day (risers.day_medians).
        day: The evaluation day; now is its midnight.
        variant: The rule.

    Returns:
        The listing, or None when the rule does not list it or the sold mean is unknown.
    """
    sold = sold_mean(item, day)
    if sold is None:
        return None
    if variant.approved:
        found = risers.mover(list(zip(item.hours, item.closes)), item.units, day * DAY_MS,
                             variant.direction)
        if found is None:
            return None
        return Listing(day - found.held_days, found.baseline, found.level, sold, found.supply_up, found.state,
                       found.held_days)
    with rule(variant):
        episode = risers.walk(medians, day - 1, variant.direction)
    if episode is None:
        return None
    start, baseline = episode
    level = next(medians[d] for d in range(day - 1, start - 1, -1) if d in medians)
    return Listing(start, baseline, level, sold, False, "", day - start)


def after48(item: Item, day: int) -> int | None:
    """The median close of the 48 hours from a day's start.

    Args:
        item: The item.
        day: The evaluation day.

    Returns:
        The median in copper, or None when the history ends inside the 48 hours or they hold fewer than
        OUTCOME_MIN_CLOSES closes.
    """
    if day * DAY_MS + OUTCOME_HOURS * HOUR_MS > item.end_ms:
        return None
    lo = bisect_left(item.hours, day * DAY_MS)
    hi = bisect_left(item.hours, day * DAY_MS + OUTCOME_HOURS * HOUR_MS)
    values = [c for c in item.closes[lo:hi] if c > 0]
    return median(values) if len(values) >= OUTCOME_MIN_CLOSES else None


def record_entry(tally: Tally, item: Item, medians: dict[int, int], day: int, entry: Listing,
                 direction: str) -> None:
    """Count one entry and its outcomes.

    Args:
        tally: The variant's tally under one gate; updated in place.
        item: The item.
        medians: Its day medians.
        day: The entry's evaluation day.
        entry: The listing that entered.
        direction: UP or DOWN.
    """
    tally.entries += 1
    tally.items.add(item.key)
    base, up = entry.baseline, direction == UP
    later = after48(item, day)
    if later is not None:
        tally.outcomes += 1
        tally.good += (later * 100 >= base * 110) if up else (later * 100 <= base * 90)
        tally.bad += (later * 100 < base * 105) if up else (later * 100 > base * 95)
    week = medians.get(day + DAY7_OFFSET)
    if week is not None:
        tally.day7 += 1
        tally.day7_good += (week * 100 >= base * 110) if up else (week * 100 <= base * 90)
        tally.day7_entry += (week >= entry.level) if up else (week * 100 >= entry.level * 106)
        tally.day7_ratios.append(week / entry.level)


def tally_item(tallies: dict[tuple[str, tuple[int, int]], Tally], item: Item, medians: dict[int, int],
               days: range, variant: Variant, found: list[Listing | None]) -> None:
    """Add one item's listings over the evaluation days to every gate of a variant.

    The first of `days` is a seed: it is not counted, and only says whether a riser was already on the list the
    day before the first evaluation day. Entries are counted by entered().

    Args:
        tallies: (variant name, gate) -> Tally; updated in place.
        item: The item.
        medians: Its day medians.
        days: The seed day, then the evaluation days, ascending.
        variant: The rule.
        found: The item's ungated listing on each day of `days` (None when not listed or not evaluated).
    """
    for gate in variant.gates:
        tally = tallies.setdefault((variant.name, gate), Tally())
        previous: Listing | None = None
        for day, current in zip(days, found):
            shown = current if current is not None and passes(current, gate) else None
            if shown is not None and day != days[0]:
                tally.listed[day] += 1
                if entered(shown, previous, variant):
                    record_entry(tally, item, medians, day, shown, variant.direction)
            previous = shown


def entered(shown: Listing, previous: Listing | None, variant: Variant) -> bool:
    """Whether a gated listing is an entry, as the evidence counted each direction (plan MV2 note R1).

    Args:
        shown: The listing, over the gate today.
        previous: Yesterday's listing over the same gate, or None.
        variant: The rule.

    Returns:
        A riser: True when it was not listed yesterday or yesterday's was another episode. A faller: True on the
        day its episode fired (held exactly the sustain days).
    """
    if variant.direction == DOWN:
        return shown.held_days == variant.sustain
    return previous is None or previous.start != shown.start


def measure(items: Iterator[Item], days: range, variants: tuple[Variant, ...], named: set[int]
            ) -> tuple[dict, dict, dict]:
    """Run every variant over every item and day.

    Args:
        items: The items, streamed.
        days: The evaluation days, ascending; the day before the first is evaluated too, as a seed.
        variants: The variants; each approved one also feeds the newest day's list and the splits.
        named: Item keys whose approved listings are kept day by day.

    Returns:
        (tallies by (variant, gate), splits by (direction, split, gate), named: (key, direction) ->
        [(day, Listing)] plus the newest day's gated rows under "newest": [(direction, Item key, commodity,
        Listing)]).
    """
    tallies: dict = {}
    splits: dict = {}
    kept: dict = {"newest": []}
    days = range(days[0] - 1, days[-1] + 1)
    for item in items:
        evaluated = {day for day in days if eligible(item, day)}
        if not evaluated:
            continue
        medians = risers.day_medians(list(zip(item.hours, item.closes)), days[-1])
        for variant in variants:
            found = [listing(item, medians, day, variant) if day in evaluated and _may_pass(item, day, variant)
                     else None for day in days]
            tally_item(tallies, item, medians, days, variant, found)
            if variant.approved:
                _keep_approved(splits, kept, item, medians, days, variant, found, named)
    return tallies, splits, kept


def _may_pass(item: Item, day: int, variant: Variant) -> bool:
    """A cheap pre-check: whether the item's sold a day could pass the variant's loosest gate.

    Args:
        item: The item.
        day: The evaluation day.
        variant: The rule.

    Returns:
        False only when the loosest gate's sold a day is out of reach.
    """
    floor = min(sold for sold, _ in variant.gates)
    if floor == 0:
        return True
    sold = sold_mean(item, day)
    return sold is not None and sold >= floor


def _keep_approved(splits: dict, kept: dict, item: Item, medians: dict[int, int], days: range, variant: Variant,
                   found: list[Listing | None], named: set[int]) -> None:
    """Feed the approved rule's splits, the named items and the newest day's list.

    Args:
        splits: (direction, split name, gate) -> Tally; updated in place.
        kept: "newest" -> rows, (key, direction) -> the named item's listings; updated in place.
        item: The item.
        medians: Its day medians.
        days: The seed day, then the evaluation days.
        variant: An approved variant.
        found: The item's ungated listings per day.
        named: The named item keys.
    """
    kind = "commodity" if item.commodity else "gear"
    tally_item(splits, item, medians, days, Variant(f"{variant.direction} {kind}", variant.direction), found)
    at_entry: dict[int, str] = {}              # the supply split of each episode as first listed (evidence §5)
    for f in found:
        if f is not None:
            at_entry.setdefault(f.start, _supply_name(f))
    for supply in SUPPLY_SPLITS:
        chosen = [f if f is not None and at_entry[f.start] == supply else None for f in found]
        tally_item(splits, item, medians, days, Variant(f"{variant.direction} {supply}", variant.direction), chosen)
    if item.key in named:
        kept[(item.key, variant.direction)] = [(d, f) for d, f in zip(days[1:], found[1:]) if f is not None]
    newest = found[-1]
    if newest is not None and passes(newest, DEFAULT_GATE):
        kept["newest"].append((variant.direction, item.key, item.commodity, newest))


def _supply_name(entry: Listing) -> str:
    """The supply split a listing belongs to.

    Args:
        entry: The listing.

    Returns:
        "supply up 30%+" or "supply not up".
    """
    return "supply up 30%+" if entry.supply_up else "supply not up"


def money(copper: int) -> str:
    """Copper as gold or silver with two decimals, for the tables.

    Args:
        copper: An amount in copper.

    Returns:
        For example "14.66s" or "11.00g".
    """
    if copper >= GOLD:
        return f"{copper / GOLD:.2f}g"
    return f"{copper / 100:.2f}s"


def day_text(day: int) -> str:
    """A UTC day number as YYYY-MM-DD.

    Args:
        day: The day number.

    Returns:
        The date.
    """
    return datetime.fromtimestamp(day * DAY_MS // 1000, tz=timezone.utc).strftime("%Y-%m-%d")


def pct(part: int, whole: int) -> str:
    """A share as "part/whole (n%)", the percent rounded half up, or "—" with no whole.

    Args:
        part: The count.
        whole: Its denominator.

    Returns:
        The text.
    """
    return f"{part}/{whole} ({(200 * part + whole) // (2 * whole)}%)" if whole else "—"


def tally_row(name: str, tally: Tally | None, days: range) -> str:
    """One markdown table row of a tally.

    Args:
        name: The row's label.
        tally: The tally, or None when nothing was listed.
        days: The evaluation days (for the mean on the list).

    Returns:
        The row.
    """
    t = tally or Tally()
    ratios = sorted(t.day7_ratios)
    mid = f"{ratios[len(ratios) // 2]:.2f}" if ratios else "—"
    mean = sum(t.listed.values()) / len(days)
    return (f"| {name} | {t.entries} | {len(t.items)} | {pct(t.good, t.outcomes)} | {pct(t.bad, t.outcomes)} | "
            f"{pct(t.day7_good, t.day7)} | {pct(t.day7_entry, t.day7)} | {mid} | {mean:.0f} |")


def tally_table(direction: str, rows: list[tuple[str, Tally | None]], days: range) -> list[str]:
    """A markdown table of tallies.

    Args:
        direction: UP or DOWN (sets the column names).
        rows: (label, tally) pairs.
        days: The evaluation days.

    Returns:
        The table's lines.
    """
    good, bad = ("Held 48 h", "Fell back") if direction == UP else ("Still down 48 h", "Bounced back")
    entry = "Day 7 ≥ entry" if direction == UP else "Day 7 ≥ entry +6%"
    still = "Still up day 7" if direction == UP else "Still down day 7"
    lines = [f"| Variant | Entries | Items | {good} | {bad} | {still} | {entry} | Median day 7 ÷ entry | "
             "Mean on the list |", "|---|---|---|---|---|---|---|---|---|"]
    return lines + [tally_row(name, tally, days) for name, tally in rows]


def render(history: str, market: str, days: range, results: tuple[dict, dict, dict], names: dict[int, str]
           ) -> str:
    """The report as markdown.

    Args:
        history: The history file's name.
        market: The market id.
        days: The evaluation days.
        results: measure()'s output.
        names: Item key -> name, for the rows shown.

    Returns:
        The document.
    """
    tallies, splits, kept = results
    lines = header(history, market, days)
    for direction, variants, gates in ((UP, RISER_VARIANTS, RISER_GATES), (DOWN, FALLER_VARIANTS, FALLER_GATES)):
        lines += variant_sections(direction, variants, gates, tallies, splits, days)
    lines += listed_section(tallies, days)
    lines += named_section(kept, days, names)
    lines += newest_section(kept["newest"], days, names)
    return "\n".join(lines) + "\n"


def header(history: str, market: str, days: range) -> list[str]:
    """The report's title and the measurement choices.

    Args:
        history: The history file's name.
        market: The market id.
        days: The evaluation days.

    Returns:
        The lines.
    """
    return [
        "# Sudden movers: the evidence over engine/risers (generated)", "",
        f"Generated by `python tools/movers_report.py` from `{history}`, market `{market}`, src `{SRC}`. "
        f"Evaluation days (now = 00:00 UTC): {day_text(days[0])} to {day_text(days[-1])}, {len(days)} days. "
        "The approved rule runs through `risers.mover`; the other variants through `risers.walk` with the "
        "module's constants set for the variant. The evidence it reproduces is "
        "[sudden-risers-evidence.md](sudden-risers-evidence.md).", "",
        f"- Evaluated: an item with at least {ELIGIBLE_CLOSES} closes in the {ELIGIBLE_DAYS} days before the day.",
        f"- Gate: the mean `volume_d1` sold over the {GATE_DAYS} days before the day, and that mean x the baseline "
        "in gold a day.",
        "- Entry, as each half of the evidence counted it: a riser joins the gated list (not listed the day "
        "before, or another episode; crossing the gate mid-episode counts; a row listed the day before the first "
        "day does not); a faller fires and passes the gate that day.",
        f"- 48 h: the median close of the {OUTCOME_HOURS} hours from the day's start, when the history covers them "
        f"all (at least {OUTCOME_MIN_CLOSES} closes). Riser held at baseline +10%, fell back under +5%; faller "
        "still down at -10%, bounced over -5%.",
        "- Day 7: the day median a week after the entry's day median, against the baseline (+10% / -10%) and the "
        "entry price.", "",
    ]


def variant_sections(direction: str, variants: tuple[Variant, ...], gates: tuple[tuple[int, int], ...],
                     tallies: dict, splits: dict, days: range) -> list[str]:
    """One direction's three tables: the variants, the gates and the splits.

    Args:
        direction: UP or DOWN.
        variants: The direction's variants, the approved one first.
        gates: The approved variant's gates.
        tallies: (variant, gate) -> Tally.
        splits: (split, gate) -> Tally.
        days: The evaluation days.

    Returns:
        The lines.
    """
    title = "Risers" if direction == UP else "Fallers"
    approved = variants[0].name
    lines = [f"## {title}: the variants (gate {DEFAULT_GATE[0]} sold and {DEFAULT_GATE[1]}g a day)", ""]
    lines += tally_table(direction, [(v.name, tallies.get((v.name, DEFAULT_GATE))) for v in variants], days)
    lines += ["", f"## {title}: the gate ({approved})", ""]
    lines += tally_table(direction, [(f"{s} sold, {g}g", tallies.get((approved, (s, g)))) for s, g in gates], days)
    lines += ["", f"## {title}: splits ({approved}, the default gate)", ""]
    names = ("commodity", "gear", *SUPPLY_SPLITS)
    lines += tally_table(direction, [(n, splits.get((f"{direction} {n}", DEFAULT_GATE))) for n in names], days)
    return lines + [""]


def listed_section(tallies: dict, days: range) -> list[str]:
    """Rows on the approved lists each day at the default gate.

    Args:
        tallies: (variant, gate) -> Tally.
        days: The evaluation days.

    Returns:
        The lines.
    """
    up = tallies.get((RISER_VARIANTS[0].name, DEFAULT_GATE), Tally()).listed
    down = tallies.get((FALLER_VARIANTS[0].name, DEFAULT_GATE), Tally()).listed
    lines = ["## On the list each day (approved rule, default gate)", "", "| Day | Risers | Fallers |",
             "|---|---|---|"]
    return lines + [f"| {day_text(d)} | {up[d]} | {down[d]} |" for d in days] + [""]


def named_section(kept: dict, days: range, names: dict[int, str]) -> list[str]:
    """Each named item's listings under the approved rule (any gate).

    Args:
        kept: (key, direction) -> [(day, Listing)].
        days: The evaluation days.
        names: Key -> name.

    Returns:
        The lines.
    """
    lines = ["## Named items (approved rule, before the gate)", "",
             "| Item | Direction | Listed on | Baseline | Entry price | Held | State | Passes the default gate |",
             "|---|---|---|---|---|---|---|---|"]
    for (key, direction), found in sorted((k, v) for k, v in kept.items() if k != "newest"):
        for day, entry in found:
            lines.append(f"| {names.get(key, key)} ({key}) | {direction} | {day_text(day)} | {money(entry.baseline)}"
                         f" | {money(entry.level)} | {entry.held_days} d | {entry.state} | "
                         f"{'yes' if passes(entry, DEFAULT_GATE) else 'no'} |")
    return lines + [""]


def newest_section(rows: list[tuple[str, int, bool, Listing]], days: range, names: dict[int, str]) -> list[str]:
    """The newest day's lists: counts by gate, kind, state and age, then the top rows by gold a day.

    Args:
        rows: (direction, key, commodity, Listing) of every item over the default gate on the newest day.
        days: The evaluation days.
        names: Key -> name.

    Returns:
        The lines.
    """
    lines = [f"## The newest day (now = {day_text(days[-1])} 00:00 UTC)", ""]
    for direction in (UP, DOWN):
        mine = [r for r in rows if r[0] == direction]
        lines += [f"### {'Risers' if direction == UP else 'Fallers'}: {len(mine)}", ""]
        by_gate = ", ".join(f"{sum(passes(r[3], g) for r in mine)} at {g[1]}g" for g in LIST_GATES)
        kinds = Counter("commodity" if r[2] else "gear" for r in mine)
        states = Counter(r[3].state for r in mine)
        new = sum(r[3].held_days <= 2 for r in mine)
        supply = sum(r[3].supply_up for r in mine)
        lines += [f"- By gate: {by_gate}.", f"- {kinds['commodity']} commodities, {kinds['gear']} gear.",
                  "- States: " + ", ".join(f"{n} {s}" for s, n in sorted(states.items())) + ".",
                  f"- {new} new (held 2 days or less), {len(mine) - new} held 3 days or more; {supply} supply up.", ""]
        lines += top_rows(mine, names)
    return lines


def top_rows(rows: list[tuple[str, int, bool, Listing]], names: dict[int, str]) -> list[str]:
    """The top rows of one list by gold a day (sold x baseline), ties by key.

    Args:
        rows: (direction, key, commodity, Listing).
        names: Key -> name.

    Returns:
        A markdown table.
    """
    lines = ["| Item | Kind | Baseline | Now | Change | Held | State | Sold a day | Supply up |",
             "|---|---|---|---|---|---|---|---|---|"]
    ranked = sorted(rows, key=lambda r: (-r[3].sold * r[3].baseline, r[1]))[:TOP_ROWS]
    for _, key, commodity, e in ranked:
        change = (e.level - e.baseline) * 100 // e.baseline
        lines.append(f"| {names.get(key, key)} | {'commodity' if commodity else 'gear'} | {money(e.baseline)} | "
                     f"{money(e.level)} | {change:+d}% | {e.held_days} d | {e.state} | {e.sold:.0f} | "
                     f"{'yes' if e.supply_up else ''} |")
    return lines + [""]


def item_names(conn: sqlite3.Connection, keys: set[int]) -> dict[int, str]:
    """Names of the items the report shows.

    Args:
        conn: The history.
        keys: Item keys.

    Returns:
        Key -> name, for the keys with one.
    """
    found = {}
    for key in sorted(keys):
        row = conn.execute("SELECT name FROM items WHERE key = ?", (key,)).fetchone()
        if row and row[0]:
            found[key] = row[0]
    return found


def evaluation_days(conn: sqlite3.Connection, market: str, first: str | None, last: str | None) -> range:
    """The evaluation days: from --first to --last, by default the 17 days ending the newest hour's day.

    Args:
        conn: The history.
        market: The market id.
        first: YYYY-MM-DD or None.
        last: YYYY-MM-DD or None.

    Returns:
        The day numbers, ascending.

    Raises:
        SystemExit: the history has no hours for the market.
    """
    newest = newest_hour(conn, market)
    if newest is None:
        raise SystemExit(f"no {SRC} hours for {market}")
    end = _day_of(last) if last else newest // DAY_MS
    start = _day_of(first) if first else end - 16
    return range(start, end + 1)


def _day_of(text: str) -> int:
    """A YYYY-MM-DD date as a UTC day number.

    Args:
        text: The date.

    Returns:
        The day number.
    """
    return date.fromisoformat(text).toordinal() - date(1970, 1, 1).toordinal()


def main(argv: list[str] | None = None) -> int:
    """Write the report.

    Args:
        argv: Command-line arguments (see the module docstring).

    Returns:
        0.
    """
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--history", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--market", default=MARKET)
    parser.add_argument("--first")
    parser.add_argument("--last")
    parser.add_argument("--item", type=int, action="append", default=None)
    args = parser.parse_args(argv)
    named = set(args.item or [13463])                         # Dreamfoil, the evidence's case
    conn = sqlite3.connect(f"{args.history.resolve().as_uri()}?mode=ro", uri=True)
    register_hourly_functions(conn)                         # h1_last over the packed days (SPEC §3.2)
    try:
        days = evaluation_days(conn, args.market, args.first, args.last)
        results = measure(read_items(conn, args.market), days, RISER_VARIANTS + FALLER_VARIANTS, named)
        shown = named | {r[1] for r in results[2]["newest"]}
        text = render(args.history.name, args.market, days, results, item_names(conn, shown))
    finally:
        conn.close()
    args.out.write_text(text, encoding="utf-8")
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
