"""Tests for ahsync/engine/risers.py: sudden movers, risers and fallers (SPEC §3.3.7), invariants RS23 and RS24."""

import random

import pytest

from ahsync.engine import risers
from ahsync.engine.risers import DAY_MS, DOWN, UP, Mover
from tests.support.gen import cases

HOUR_MS = 3_600_000
DAY0 = 20_380                       # the first day of every built series (a UTC day number)
RS1 = [1594, 1380, 1399, 1569, 1466, 1431, 1495, 1788, 1881]
RS15_PRIOR = [99_900, None, 95_000, 199_800, None, 239_000, 209_086]
RS15_BASE = [279_999, 250_000, 310_099, 294_094, 293_998, 299_897, 245_095]
RS15 = RS15_PRIOR + RS15_BASE + [235_047, 216_749]
SEED_RS23, SEED_RS24 = 2323, 2424


def closes_for(days: list, per_day: int = 24) -> list[tuple[int, int]]:
    """Hourly closes for day medians, oldest first from DAY0: per_day equal closes a known day, none for None."""
    return [((DAY0 + i) * DAY_MS + h * HOUR_MS, v) for i, v in enumerate(days) if v is not None for h in range(per_day)]


def now_after(days: list) -> int:
    """Now: five hours into the day after the last one given."""
    return (DAY0 + len(days)) * DAY_MS + 5 * HOUR_MS


def run(days: list, direction: str = UP, units: list | None = None) -> Mover | None:
    """The mover for day medians given oldest first, evaluated on the day after the last; units per day."""
    return risers.mover(closes_for(days), units_for(units or []), now_after(days), direction)


def units_for(days: list) -> list[tuple[int, int]]:
    """Hourly units listed, one count per day given oldest first from DAY0 (None: no count)."""
    return [((DAY0 + i) * DAY_MS + h * HOUR_MS, n) for i, n in enumerate(days) if n is not None for h in range(24)]


def test_RS1_a_riser_held_two_days_over_the_week_before():
    m = run(RS1)
    assert (m.direction, m.baseline, m.level, m.extreme, m.held_days, m.state) == (UP, 1466, 1881, 1881, 2, "rising")
    assert round(m.change, 4) == 0.2831
    assert m.days == (None,) * 5 + tuple(RS1)              # 14 sparkline days, the 5 before the series unknown


def test_RS2_one_elevated_day_is_a_spike():
    assert run(RS1[:7] + [1500, 1881]) is None


def test_RS3_the_bar_is_compared_in_integers():
    assert run(RS1[:7] + [1759, 1881]) is None             # 175,900 < 175,920
    assert run(RS1[:7] + [1760, 1881]).baseline == 1466


def test_RS4_the_baseline_stays_frozen_while_the_rise_runs():
    m = run(RS1 + [1799, 1873, 2268, 2492, 3181, 3405])
    assert (m.baseline, m.level, m.extreme, m.held_days, m.state) == (1466, 3405, 3405, 8, "rising")
    assert int(m.change * 100 + 0.5) == 132


def test_RS5_a_riser_fades_then_ends_under_half_the_threshold():
    m = run(RS1 + [1700])
    assert (m.state, m.held_days) == ("fading", 3)
    assert run(RS1 + [1700, 1600]) is None


def test_RS6_a_riser_held_fourteen_days_is_the_new_normal():
    for extra in range(1, 13):
        assert run(RS1 + [1900] * extra).held_days == 2 + extra
    for extra in range(13, 21):                            # held day 15 onwards: gone, and no new episode
        assert run(RS1 + [1900] * extra) is None


def test_RS7_a_day_with_five_closes_is_unknown():
    five = closes_for(RS1[:-1]) + [((DAY0 + 8) * DAY_MS + h * HOUR_MS, 1881) for h in range(5)]
    assert risers.mover(five, [], now_after(RS1), UP) is None
    six = five + [((DAY0 + 8) * DAY_MS + 5 * HOUR_MS, 1881)]
    assert risers.mover(six, [], now_after(RS1), UP).level == 1881


def test_RS8_the_baseline_needs_four_known_days():
    assert run([None, 1380, None, None, 1466, None, 1594, 1788, 1881]) is None
    assert run([None, 1380, None, 1431, 1466, None, 1594, 1788, 1881]).baseline == 1448


def test_RS9_an_unknown_day_neither_ends_nor_shortens_an_episode():
    m = run(RS1 + [None])
    assert (m.held_days, m.level, m.state) == (3, 1881, "rising")
    m = run(RS1 + [None, 1900])
    assert (m.held_days, m.level, m.baseline) == (4, 1900, 1466)


def test_RS10_a_level_that_holds_is_holding():
    assert run(RS1 + [1881]).state == "holding"            # 188,100 < 1881 x 105


def test_RS11_supply_up_when_units_rise_30_percent():
    up = run(RS1, units=[2551] * 7 + [3395] * 2)
    assert (up.units, up.units_before, up.supply_up) == (3395, 2551, True)
    flat = run(RS1, units=[2551] * 7 + [3300] * 2)
    assert (flat.units, flat.supply_up) == (3300, False)   # 33,000 < 33,163
    # on RS4's day 8 the flag follows the newest two days, not the rise's first two (the user, 2026-12-03)
    later = run(RS1 + [1799, 1873, 2268, 2492, 3181, 3405], units=[2551] * 7 + [3045] * 6 + [3395] * 2)
    assert (later.units, later.units_before, later.supply_up) == (3395, 2551, True)


def test_RS12_the_same_closes_in_any_order_give_the_same_record():
    closes, units = closes_for(RS1), units_for([2551] * 7 + [3395] * 2)
    first = risers.mover(closes, units, now_after(RS1), UP)
    assert risers.mover(closes, units, now_after(RS1), UP) == first
    assert risers.mover(closes[::-1], units[::-1], now_after(RS1), UP) == first


def test_RS14_a_launch_decline_is_no_riser():
    decline = [8000] * 3 + [4000] * 3 + [2000] * 3 + [2000, 2000]
    for n in range(2, len(decline) + 1):
        assert run(decline[:n]) is None


def test_RS15_a_faller_after_a_steady_fortnight():
    m = run(RS15, DOWN)
    assert (m.direction, m.baseline, m.level, m.extreme, m.held_days, m.state) == (
        DOWN, 293_998, 216_749, 216_749, 2, "falling")
    assert int(m.change * 100 - 0.5) == -26


def test_RS16_the_faller_bar_is_compared_in_integers():
    assert run(RS15[:-2] + [235_199, 216_749], DOWN) is None    # 23,519,900 > 23,519,840
    assert run(RS15[:-2] + [235_198, 216_749], DOWN) is not None


def test_RS17_a_slide_is_not_a_step():
    base = [39_850, 32_097, 30_300, 21_654, 23_649, 23_400, 17_549]
    assert run([20_000] * 7 + base + [18_498, 13_770], DOWN) is None     # the prior week passes; the level test fails
    level = [23_649] * 3 + base[3:]                                       # the same week, level: a faller
    assert run([20_000] * 7 + level + [18_498, 13_770], DOWN).baseline == 23_649


def test_RS18_the_week_before_the_baseline_must_not_be_higher():
    assert run([150] * 7 + [100] * 7 + [75, 75], DOWN) is None           # 15,000 > 11,000
    assert run([110] * 7 + [100] * 7 + [75, 75], DOWN).baseline == 100   # 11,000 <= 11,000
    assert run([None] * 4 + [110] * 3 + [100] * 7 + [75, 75], DOWN) is None


def test_RS19_the_faller_baseline_stays_frozen():
    m = run(RS15 + [202_797, 203_621, 231_444, 229_947, 226_599, 211_848], DOWN)
    assert (m.baseline, m.level, m.extreme, m.held_days, m.state) == (293_998, 211_848, 202_797, 8, "falling")
    assert int(m.change * 100 - 0.5) == -28


def test_RS20_a_faller_recovers_then_ends_over_half_the_threshold():
    m = run(RS15 + [240_000], DOWN)
    assert (m.state, m.held_days) == ("recovering", 3)
    assert run(RS15 + [240_000, 265_000], DOWN) is None    # 53,000,000 > 52,919,640


def test_RS21_a_faller_holding_until_the_new_normal_and_no_cross_direction():
    for extra in range(1, 13):
        m = run(RS15 + [216_749] * extra, DOWN)
        assert (m.held_days, m.state) == (2 + extra, "holding")
    assert run(RS15 + [216_749] * 13, DOWN) is None
    series = RS15 + [216_749] * 13
    both = run(RS15, UP)                                   # the prior week's climb is a riser too: in both lists
    assert (both.baseline, both.held_days, both.state) == (149_850, 10, "holding")
    for n in range(len(RS15) + 5, len(series) + 1):        # held past 14 days: no riser from then on
        assert run(series[:n], UP) is None
    for n in range(2, len(RS1) + 1):
        assert run(RS1[:n], DOWN) is None


def test_the_oldest_walked_day_starts_an_episode_and_its_new_normal_is_not_flagged_again():
    days = [1000] * 9 + [1500] * 22                        # the step is 22 days back: its fire day is the walk's first
    assert run(days[:-12]).held_days == 10                 # seen from 12 days earlier: an open riser
    assert run(days) is None                               # held past 14 days long ago; the 1500s are the baseline now


def test_the_walk_starts_twenty_days_before_yesterday():
    days = [8846, 14416, 18904, 18492, 23362, 23524, 24532, None, 23892, 23370, 23766, 23752, 24376, 23820, 24108,
            23952, 23810, 31964, 31630, 32520, None, 41140, 55582, 57078, None, 58384]
    m = run(days)                                          # a walk from 19 days back gives baseline 23,952, held 8
    assert (m.baseline, m.held_days, m.state) == (23_820, 9, "holding")


def test_an_episode_that_ends_lets_the_rule_fire_again_the_same_day():
    days = [101, 128, 173, 171, 181, 191, 185, 184, 194, 204, 232, None, 247, 242, 256, 436, 414, 387, 381, 392]
    m = run(days)                                          # the first rise ends on its 14-day limit the day 436 lands
    assert (m.baseline, m.held_days, m.state) == (251, 3, "holding")


def test_units_before_reads_the_baseline_days_only():
    m = run(RS1, units=[100, 100, 100, 100, 200, 200, 200, 500, 500])
    assert (m.units_before, m.units) == (100, 500)         # one day later would read 200


def test_the_faller_level_test_reads_the_baseline_newest_three_days():
    base = [110, 110, 110, 90, 90, 100, 100]               # oldest 3: 110; newest 3: 100 (a day earlier: 90)
    assert run([100] * 7 + base + [75, 75], DOWN).baseline == 100


def test_the_faller_prior_week_is_the_seven_days_before_the_baseline():
    prior = [200, 200, 200, 200, 100, 100, 100, 100]       # days d-16 .. d-9: the week d-15 .. d-9 has median 100
    assert run(prior + [100] * 7 + [75, 75], DOWN).baseline == 100


def test_a_close_of_zero_copper_is_not_a_price():
    zeros = closes_for(RS1) + [((DAY0 + 8) * DAY_MS + h * HOUR_MS, 0) for h in range(30)]
    assert risers.mover(zeros, [], now_after(RS1), UP) == run(RS1)
    assert run([0] * 7 + [5, 5]) is None                   # a baseline of zeros is no baseline


def test_todays_partial_day_is_never_read():
    closes = closes_for(RS1) + [((DAY0 + 9) * DAY_MS + h * HOUR_MS, 100) for h in range(5)]
    assert risers.mover(closes, [], now_after(RS1), UP) == run(RS1)


def test_a_faller_whose_baseline_oldest_days_are_unknown_is_not_steady():
    assert run([100] * 7 + [None] * 3 + [100] * 4 + [75, 75], DOWN) is None


def test_supply_flag_needs_known_units_above_zero():
    assert run(RS1).units is None and not run(RS1).supply_up
    assert not risers.supply_up(0, 0)
    assert risers.supply_up(13, 10) and not risers.supply_up(12, 10)


def test_a_direction_that_is_neither_up_nor_down_is_refused():
    with pytest.raises(ValueError):
        risers.mover(closes_for(RS1), [], now_after(RS1), "sideways")


def random_series(rng: random.Random) -> list:
    """Day medians in even copper with steps, drifts and gaps, so moves of both directions occur."""
    price, days = rng.randint(50, 5000) * 2, []
    for _ in range(rng.randint(12, 45)):
        if rng.random() < 0.12:
            price = max(2, price * rng.choice([5, 6, 7, 13, 14, 16]) // 10 // 2 * 2)
        price = max(2, price + rng.randint(-price // 20, price // 20) // 2 * 2)
        days.append(None if rng.random() < 0.08 else price)
    return days


def scaled(m: Mover | None, k: int) -> tuple | None:
    """A record's comparable fields with its prices multiplied by k."""
    if m is None:
        return None
    return (m.baseline * k, m.level * k, m.extreme * k, m.held_days, m.state, m.units, m.units_before,
            tuple(None if d is None else d * k for d in m.days))


def test_RS23_scaling_every_close_scales_the_record_and_nothing_else():
    seen = 0
    for i, (days, k) in enumerate(cases(SEED_RS23, lambda rng: (random_series(rng), rng.randint(2, 1000)))):
        units = units_for([((d or 0) // 7) for d in days])
        for direction in (UP, DOWN):
            plain = risers.mover(closes_for(days, 7), units, now_after(days), direction)
            big = risers.mover(closes_for([None if d is None else d * k for d in days], 7), units, now_after(days),
                               direction)
            assert scaled(big, 1) == scaled(plain, k), (SEED_RS23, i, direction)
            seen += plain is not None
    assert seen >= 50, seen                                # the cases do produce movers


def quiet_series(rng: random.Random) -> tuple[list[tuple[int, int]], int]:
    """Hourly closes whose every value lies within 9% of one price, and a now after them."""
    price, n = rng.randint(100, 100_000), rng.randint(10, 40)
    low, high = -(-price * 91 // 100), price * 109 // 100
    closes = [((DAY0 + d) * DAY_MS + h * HOUR_MS, rng.randint(low, high))
              for d in range(n) for h in range(rng.randint(0, 24))]
    return closes, (DAY0 + n) * DAY_MS


def test_RS24_a_quiet_series_never_moves_and_a_mover_sits_on_its_side():
    for i, (closes, now_ms) in enumerate(cases(SEED_RS24, quiet_series)):
        for back in range(15):
            for direction in (UP, DOWN):
                assert risers.mover(closes, [], now_ms - back * DAY_MS, direction) is None, (SEED_RS24, i, back)
    for i, days in enumerate(cases(SEED_RS24, random_series)):
        up, down = run(days, UP), run(days, DOWN)
        assert up is None or up.level >= up.baseline, (SEED_RS24, i)
        assert down is None or down.level <= down.baseline, (SEED_RS24, i)


SEED_MOVERS = 1919


def test_movers_gives_mover_up_then_down_reading_only_the_days_the_walk_reaches():
    seen = 0
    for i, days in enumerate(cases(SEED_MOVERS, lambda rng: [rng.randint(1, 9) * 1000 for _ in range(rng.randint(0, 50))]
                                   + random_series(rng))):
        closes, units, now = closes_for(days, 7), units_for([((d or 0) // 7) for d in days]), now_after(days)
        both = tuple(m for m in (risers.mover(closes, units, now, d) for d in (UP, DOWN)) if m is not None)
        assert risers.movers(closes, units, now) == both, (SEED_MOVERS, i)
        seen += len(both)
    assert seen >= 50, seen


def test_the_walk_reaches_back_thirty_five_days_before_yesterday():
    assert risers.reach_start(DAY0 + 40) == DAY0 + 5
    # 41 days: yesterday is DAY0 + 40, so DAY0 .. DAY0 + 4 are before the reach and never read
    days = [None] * 5 + [1_500] * 27 + RS1
    early = [99_999] * 5 + [1_500] * 27 + RS1
    found = risers.movers(closes_for(days), [], now_after(days))
    assert found and found == risers.movers(closes_for(early), [], now_after(early))


def test_day_medians_skips_the_days_before_the_first_wanted():
    closes = closes_for([100, 200, 300])
    assert risers.day_medians(closes, DAY0 + 3, DAY0 + 1) == {DAY0 + 1: 200, DAY0 + 2: 300}
