"""Sudden movers: items whose price moved sharply against the week before and kept it (SPEC §3.3.7).

One rule with a direction: a riser ("up") or a faller ("down"). Pure: hourly closes, hourly units listed
and now_ms in, one Mover or None out. Every comparison is in integers (SPEC §3.3).
"""

from bisect import bisect_left
from dataclasses import dataclass
from operator import itemgetter
from typing import Sequence

from ahsync.engine.prices import median

DAY_MS = 86_400_000
UP, DOWN = "up", "down"

MOVER_MIN_CLOSES = 6            # a day median needs this many hourly closes in the day
MOVER_BASELINE_DAYS = 7         # the baseline: the days d-8 .. d-2 of a fire on day d
MOVER_MIN_BASELINE_DAYS = 4     # known days the baseline (and a faller's prior week) needs
MOVER_SUSTAIN_DAYS = 2          # both of the last 2 days past the bar
MOVER_THRESHOLD_PCT = 20        # the bar: 20% over (riser) or under (faller) the baseline
MOVER_MAX_DAYS = 14             # held longer than this, the move is the new normal
MOVER_LOOKBACK_DAYS = 20        # the episode walk starts this many days before yesterday
MOVER_SPARK_DAYS = 14           # day medians carried for the sparkline
MOVER_STEP_PCT = 5              # rising / falling: 5% past the previous known day
FALLER_STEADY_PCT = 10          # a faller's baseline level, and its prior week, within 10%
FALLER_LEVEL_DAYS = 3           # the baseline's oldest and newest 3 days for the level test
SUPPLY_UP_RATIO = (13, 10)      # supply up: units x 10 >= units_before x 13


@dataclass(frozen=True, slots=True)
class Mover:
    """One item's open riser or faller episode on the day before now (SPEC §3.3.7).

    Prices are integer copper. `days` holds the last MOVER_SPARK_DAYS day medians, oldest first,
    None for a day with too few closes.
    """

    direction: str                  # UP or DOWN
    baseline: int                   # the frozen baseline B, copper
    level: int                      # the newest known day median of the episode, copper
    extreme: int                    # a riser's highest day median of the episode (Peak); a faller's lowest (Low)
    held_days: int                  # calendar days from the first sustain day to yesterday, inclusive
    state: str                      # riser: rising | holding | fading; faller: falling | holding | recovering
    units: int | None               # median units listed per hour over the newest two days (the user, 2026-12-03)
    units_before: int | None        # the same over the baseline days
    days: tuple[int | None, ...]

    @property
    def change(self) -> float:
        """The move as a signed ratio, level / baseline - 1 (shown half up as a whole %).

        Returns:
            For example 0.2831 for +28%, -0.2627 for -26%.
        """
        return self.level / self.baseline - 1

    @property
    def supply_up(self) -> bool:
        """Whether sellers answered the move: units x 10 >= units_before x 13 (SPEC §3.3.7).

        Returns:
            True when both counts are known, units is above zero and the ratio holds; else False.
        """
        return supply_up(self.units, self.units_before)


def supply_up(units: int | None, units_before: int | None) -> bool:
    """The supply flag from the two unit medians (SPEC §3.3.7).

    Args:
        units: Median units listed per hour over the newest two days, or None.
        units_before: The same over the baseline days, or None.

    Returns:
        True when both are known, units > 0 and units x 10 >= units_before x 13; else False.
    """
    if units is None or units_before is None or units <= 0:
        return False
    num, den = SUPPLY_UP_RATIO
    return units * den >= units_before * num


def mover(closes: Sequence[tuple[int, int]], units: Sequence[tuple[int, int]], now_ms: int,
          direction: str) -> Mover | None:
    """The item's riser or faller episode open on the day before now, or None (SPEC §3.3.7).

    Args:
        closes: (hour start ms, close copper) hourly closes, any order; days before today are read.
        units: (hour start ms, units listed) per hour, any order; only the supply flag reads them, and only the
            hours that have a close.
        now_ms: Now, UTC ms; today's partial day is never used.
        direction: UP for a riser, DOWN for a faller.

    Returns:
        The open episode's Mover, or None when the item is not a mover in that direction.

    Raises:
        ValueError: direction is neither UP nor DOWN.
    """
    if direction not in (UP, DOWN):
        raise ValueError(f"direction must be {UP!r} or {DOWN!r}, not {direction!r}")
    yesterday = now_ms // DAY_MS - 1
    medians = day_medians(closes, yesterday + 1)
    episode = walk(medians, yesterday, direction)
    if episode is None:
        return None
    start, baseline = episode
    return _record(medians, same_hours(units, closes), start, baseline, yesterday, direction)


def movers(closes: Sequence[tuple[int, int]], units: Sequence[tuple[int, int]], now_ms: int) -> tuple[Mover, ...]:
    """The item's open riser and faller episodes on the day before now, as the market analysis wants them.

    The same records as mover() for UP then for DOWN, with the day medians computed once and only for the days
    the walk can read (reach_start()), so a full refresh pays for 36 days of closes, not 90.

    Args:
        closes: (hour start ms, close copper) hourly closes, any order.
        units: (hour start ms, units listed) per hour, any order.
        now_ms: Now, UTC ms.

    Returns:
        The riser's Mover, the faller's, both (riser first) or neither.
    """
    yesterday = now_ms // DAY_MS - 1
    medians = day_medians(closes, yesterday + 1, reach_start(yesterday))
    found = [(direction, episode) for direction in (UP, DOWN)
             if (episode := walk(medians, yesterday, direction)) is not None]
    if not found:
        return ()
    units = same_hours(units, closes)                     # only for a mover: most items are neither
    return tuple(_record(medians, units, start, baseline, yesterday, direction)
                 for direction, (start, baseline) in found)


def same_hours(units: Sequence[tuple[int, int]], closes: Sequence[tuple[int, int]]) -> list[tuple[int, int]]:
    """The units of the hours that have a close: the units come from the same candles (SPEC §3.3.7).

    Args:
        units: (hour start ms, units listed) per hour, any order.
        closes: (hour start ms, close copper) hourly closes, any order.

    Returns:
        The (hour start ms, units) pairs whose hour has a close, in their order.
    """
    hours = {hour_ms for hour_ms, _ in closes}
    return [(hour_ms, n) for hour_ms, n in units if hour_ms in hours]


def reach_start(yesterday: int) -> int:
    """The oldest day the walk can read: a faller's prior week before the baseline of the walk's first fire.

    Args:
        yesterday: The newest complete day's number.

    Returns:
        The day number: yesterday - 35 with the shipped constants (20 lookback days, the sustain days, the
        baseline and the prior week).
    """
    first_fire = yesterday - MOVER_LOOKBACK_DAYS
    return first_fire - MOVER_SUSTAIN_DAYS + 1 - 2 * MOVER_BASELINE_DAYS


def day_medians(closes: Sequence[tuple[int, int]], today: int, first_day: int | None = None) -> dict[int, int]:
    """Each complete UTC day's median close, for days with enough closes (SPEC §3.3.7).

    Args:
        closes: (hour start ms, close copper) hourly closes, any order.
        today: Today's UTC day number (floor(ms / 86,400,000)); it and later days are skipped.
        first_day: The oldest day wanted, or None for every day; older days are skipped.

    Returns:
        Day number -> median close in copper, for days with at least MOVER_MIN_CLOSES closes. A close
        of 0 copper or less is not a price (SPEC §3.3: no listing is None, never 0) and is skipped.
    """
    # Sorted, then each day cut out by bisection: the analysis passes 36 days of ascending closes for every item
    # in a full refresh, and sorting sorted input is near linear, so no close is handled one by one in Python.
    ordered = sorted(closes)
    lo = 0 if first_day is None else bisect_left(ordered, (first_day * DAY_MS,))
    hi = bisect_left(ordered, (today * DAY_MS,))
    found: dict[int, int] = {}
    while lo < hi:
        day = ordered[lo][0] // DAY_MS
        end = bisect_left(ordered, ((day + 1) * DAY_MS,), lo, hi)
        values = list(map(itemgetter(1), ordered[lo:end]))
        if min(values) <= 0:
            values = [close for close in values if close > 0]
        if len(values) >= MOVER_MIN_CLOSES:
            found[day] = median(values)
        lo = end
    return found


def walk(medians: dict[int, int], yesterday: int, direction: str) -> tuple[int, int] | None:
    """Walk the days oldest to newest and return the episode open on yesterday (SPEC §3.3.7).

    An episode starts on the first day the rule fires while none is open, with its baseline frozen. It
    ends on a known day back within half the threshold, or once held longer than MOVER_MAX_DAYS; the
    rule may fire again on that same day, against the baseline of that day (the rule as measured).
    The walk starts MOVER_LOOKBACK_DAYS days before yesterday.

    Args:
        medians: Day number -> day median, copper.
        yesterday: The newest complete day's number.
        direction: UP or DOWN.

    Returns:
        (the episode's first sustain day, its baseline in copper), or None.
    """
    episode: tuple[int, int] | None = None
    for day in range(yesterday - MOVER_LOOKBACK_DAYS, yesterday + 1):
        if episode is not None:
            if not _ends(episode, medians.get(day), day, direction):
                continue
            episode = None
        baseline = fires(medians, day, direction)
        if baseline is not None:
            episode = (day - MOVER_SUSTAIN_DAYS + 1, baseline)
    return episode


def _ends(episode: tuple[int, int], level: int | None, day: int, direction: str) -> bool:
    """Whether an open episode ends on this day: held too long, or a known day back near the baseline.

    Args:
        episode: (first sustain day, baseline copper).
        level: The day's median in copper, or None when unknown (an unknown day never ends it).
        day: The day's number.
        direction: UP or DOWN.

    Returns:
        True when the episode ends on this day.
    """
    start, baseline = episode
    if day - start + 1 > MOVER_MAX_DAYS:
        return True
    if level is None:
        return False
    # back within half the threshold: x / B under 1 + threshold/200 (riser), over 1 - threshold/200 (faller)
    if direction == UP:
        return level * 200 < baseline * (200 + MOVER_THRESHOLD_PCT)
    return level * 200 > baseline * (200 - MOVER_THRESHOLD_PCT)


def fires(medians: dict[int, int], day: int, direction: str) -> int | None:
    """The baseline when the rule fires on this day, with this day as the newer sustain day, else None.

    Args:
        medians: Day number -> day median, copper.
        day: The newer of the two sustain days.
        direction: UP or DOWN.

    Returns:
        The baseline in copper (the median of the known days among day-8 .. day-2), or None.
    """
    sustain = [medians.get(d) for d in range(day - MOVER_SUSTAIN_DAYS + 1, day + 1)]
    if None in sustain:
        return None
    baseline = _median_of(medians, day - MOVER_SUSTAIN_DAYS - MOVER_BASELINE_DAYS + 1, day - MOVER_SUSTAIN_DAYS,
                          MOVER_MIN_BASELINE_DAYS)
    if baseline is None:
        return None
    if direction == UP:
        moved = all(x * 100 >= baseline * (100 + MOVER_THRESHOLD_PCT) for x in sustain)
        return baseline if moved else None
    moved = all(x * 100 <= baseline * (100 - MOVER_THRESHOLD_PCT) for x in sustain)
    return baseline if moved and steady(medians, day, baseline) else None


def steady(medians: dict[int, int], day: int, baseline: int) -> bool:
    """A faller's two steady tests: the baseline was level, and the week before it was not higher.

    Args:
        medians: Day number -> day median, copper.
        day: The newer sustain day of the fire.
        baseline: The fire's baseline, copper.

    Returns:
        True when both hold: the median of the baseline's oldest 3 days x 100 <= the median of its
        newest 3 x (100 + FALLER_STEADY_PCT), each with a known day; and the median of the 7 days before
        the baseline, at least MOVER_MIN_BASELINE_DAYS known, x 100 <= baseline x (100 + FALLER_STEADY_PCT).
    """
    newest = day - MOVER_SUSTAIN_DAYS                       # the baseline's newest day
    oldest = newest - MOVER_BASELINE_DAYS + 1               # and its oldest
    old = _median_of(medians, oldest, oldest + FALLER_LEVEL_DAYS - 1, 1)
    new = _median_of(medians, newest - FALLER_LEVEL_DAYS + 1, newest, 1)
    if old is None or new is None or old * 100 > new * (100 + FALLER_STEADY_PCT):
        return False
    prior = _median_of(medians, oldest - MOVER_BASELINE_DAYS, oldest - 1, MOVER_MIN_BASELINE_DAYS)
    return prior is not None and prior * 100 <= baseline * (100 + FALLER_STEADY_PCT)


def _median_of(medians: dict[int, int], first: int, last: int, min_known: int) -> int | None:
    """The median of the known day medians among days first .. last.

    Args:
        medians: Day number -> day median, copper.
        first: The first day, inclusive.
        last: The last day, inclusive.
        min_known: Fewest known days for an answer.

    Returns:
        The median in copper (the even-count rule), or None with fewer than min_known known days.
    """
    known = [medians[d] for d in range(first, last + 1) if d in medians]
    return median(known) if len(known) >= min_known else None


def _record(medians: dict[int, int], units: Sequence[tuple[int, int]], start: int, baseline: int,
            yesterday: int, direction: str) -> Mover:
    """Build the Mover for an episode open on yesterday.

    Args:
        medians: Day number -> day median, copper.
        units: (hour start ms, units listed) per hour.
        start: The episode's first sustain day.
        baseline: Its frozen baseline, copper.
        yesterday: The newest complete day.
        direction: UP or DOWN.

    Returns:
        The record: level, extreme, held days, state, the unit medians and the sparkline days.
    """
    known = [medians[d] for d in range(start, yesterday + 1) if d in medians]   # both sustain days are known
    level, previous = known[-1], known[-2]
    first_base = start - MOVER_BASELINE_DAYS
    return Mover(direction=direction, baseline=baseline, level=level,
                 extreme=max(known) if direction == UP else min(known),
                 held_days=yesterday - start + 1,
                 state=state(level, previous, baseline, direction),
                 units=units_median(units, yesterday - MOVER_SUSTAIN_DAYS + 1, yesterday),   # sellers now
                 units_before=units_median(units, first_base, start - 1),
                 days=tuple(medians.get(d) for d in range(yesterday - MOVER_SPARK_DAYS + 1, yesterday + 1)))


def state(level: int, previous: int, baseline: int, direction: str) -> str:
    """The episode's state from its newest known day (SPEC §3.3.7).

    Args:
        level: The newest known day median, copper.
        previous: The known day median before it in the episode, copper.
        baseline: The frozen baseline, copper.
        direction: UP or DOWN.

    Returns:
        Riser: "fading" under the bar, else "rising" when level x 100 >= previous x 105, else "holding".
        Faller: "recovering" over the bar, else "falling" when level x 100 <= previous x 95, else "holding".
    """
    if direction == UP:
        if level * 100 < baseline * (100 + MOVER_THRESHOLD_PCT):
            return "fading"
        return "rising" if level * 100 >= previous * (100 + MOVER_STEP_PCT) else "holding"
    if level * 100 > baseline * (100 - MOVER_THRESHOLD_PCT):
        return "recovering"
    return "falling" if level * 100 <= previous * (100 - MOVER_STEP_PCT) else "holding"


def units_median(units: Sequence[tuple[int, int]], first_day: int, last_day: int) -> int | None:
    """The median of the hourly units listed over a run of days.

    Args:
        units: (hour start ms, units listed) per hour, any order.
        first_day: The first UTC day number, inclusive.
        last_day: The last, inclusive.

    Returns:
        The median units (the even-count rule), or None when no hour of those days has a count.
    """
    values = [n for hour_ms, n in units if first_day <= hour_ms // DAY_MS <= last_day]
    return median(values)
