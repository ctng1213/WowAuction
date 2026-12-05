"""Tests for ahsync/engine/prices.py."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from ahsync.engine.prices import (beats_level, clamp_bounds, forecast, 
    DAY_MS, HOUR_MS, cur_others, drop_suspect, median, percentile, post_price, relist_price, suspect_price, trend7,
    weekday_hour,
    window_median,
)

SHARED = json.loads((Path(__file__).resolve().parents[3] / "tests" / "scenarios" / "prices.json").read_text(encoding="utf-8"))

G, S = 10_000, 100
NOW = 100 * DAY_MS          # a fixed "now": day 100 at 00:00 UTC


def hours_back(prices: list[int]) -> list[tuple[int, int]]:
    """Hourly closes ending at NOW, one hour apart, oldest first.

    Args:
        prices: Close prices in copper, oldest first.

    Returns:
        (hour start ms, close) pairs.
    """
    n = len(prices)
    return [(NOW - (n - 1 - i) * HOUR_MS, price) for i, price in enumerate(prices)]


def test_P1_seven_day_median_of_hourly_closes():
    assert window_median(hours_back([g * G for g in range(1, 10)]), [], NOW, 7) == 5 * G


def test_P2_median_falls_back_to_daily_closes_when_hourly_are_sparse():
    hourly = hours_back([100 * G, 100 * G])                        # only 2 hourly closes
    daily = [(NOW - d * DAY_MS, (d + 1) * G) for d in range(7)]    # 1..7 g
    assert window_median(hourly, daily, NOW, 7) == 4 * G


def test_P10_even_count_median_floors_the_mean_of_the_middle_two():
    assert median([1 * G, 2 * G, 3 * G, 4 * G]) == 2 * G + 50 * S
    assert median([1, 2]) == 1


def test_P11_weekday_and_hour_use_the_utc_date():
    assert weekday_hour(345_600_000) == (0, 0)          # 1970-01-05 00:00 UTC, a Monday


def test_R12_post_price_does_not_undercut_your_own_lowest_auction():
    book = [(50, 1), (55, 2), (70, 1)]
    own = [(50, 1)]
    assert cur_others(book, own, cur=50) == 55
    assert post_price(55, 60, 1.0, 60, 60) == 54


def test_median_and_percentile_of_nothing_is_none():
    assert median([]) is None
    assert percentile([], 0.1) is None


def test_nearest_rank_percentiles():
    values = list(range(1, 11))                  # 1..10
    assert percentile(values, 0.1) == 1          # ceil(1.0) = rank 1
    assert percentile(values, 0.9) == 9          # ceil(9.0) = rank 9
    assert percentile(values, 0.95) == 10        # ceil(9.5) = rank 10
    assert percentile([5], 0.01) == 5


def test_window_median_uses_hourly_closes_when_there_are_enough():
    hourly = hours_back([1 * G] * 20 + [3 * G] * 10)             # 30 closes in the last 30 h
    assert window_median(hourly, [(NOW, 99 * G)], NOW, 7) == 1 * G


def test_window_median_ignores_closes_outside_the_window_and_is_none_without_data():
    old = [(NOW - 8 * DAY_MS, 5 * G)]
    assert window_median(old, old, NOW, 7) is None
    assert window_median([(NOW, 2 * G)], [], NOW, 7) == 2 * G    # sparse hourly, no daily


def test_trend_is_the_daily_median_slope_as_percent_of_med7():
    # daily medians 100, 102, 104, 106 c over 4 days: slope 2 c/day; med7 100 → 2 %/day
    hourly = [(NOW - (3 - d) * DAY_MS, 100 + 2 * d) for d in range(4)]
    assert trend7(hourly, NOW, 100) == 2.0


def test_trend_needs_four_days_and_a_median():
    three_days = [(NOW - d * DAY_MS, 100) for d in range(3)]
    assert trend7(three_days, NOW, 100) == 0.0
    four_days = [(NOW - d * DAY_MS, 100) for d in range(4)]
    assert trend7(four_days, NOW, None) == 0.0
    assert trend7(four_days + [(NOW - 9 * DAY_MS, 1)], NOW, 100) == 0.0   # old close ignored; flat


def test_cur_others_cases():
    assert cur_others([], [], None) is None                     # nothing listed
    assert cur_others([], [(60, 1)], 50) == 50                  # someone else holds the lowest
    assert cur_others([], [(50, 1)], 50) is None                # you hold it and there's no book
    assert cur_others([(50, 2)], [(50, 1)], 50) == 50           # you hold only one of two at 50 c
    assert cur_others([(50, 1)], [(50, 1)], 50) is None         # the whole book is yours


def test_post_price_with_missing_inputs():
    assert post_price(None, 60, 1.0, 60, 60) == 60
    assert post_price(55, None, 1.0, None, None) == 54
    assert post_price(None, None, 1.0, None, None) is None


POST_PRICE = [s for s in SHARED if s["call"] == "post_price"]


def shared_post_price(s: dict) -> int | None:
    """A shared post-price scenario's call."""
    a = s["args"]
    return post_price(a["cur_others"], a["level"], a["how_now"], a["low"], a["high"])


@pytest.mark.parametrize("s", [s for s in POST_PRICE if s["id"] == "PP1"], ids=lambda s: s["name"])
def test_PP1_post_price_shared_with_the_addon(s):
    assert shared_post_price(s) == s["expect"], s["why"]


@pytest.mark.parametrize("s", [s for s in POST_PRICE if s["id"] == "PP5"], ids=lambda s: s["name"])
def test_PP5_post_price_is_the_undercut_up_to_this_hours_forecast_of_the_level(s):
    assert shared_post_price(s) == s["expect"], s["why"]


@pytest.mark.parametrize("s", [s for s in SHARED if s["call"] == "relist_price"], ids=lambda s: s["name"])
def test_R28_a_relist_now_price_must_be_grounded(s):
    a = s["args"]
    assert relist_price(a["cur_others"], a["level"], a["how_now"], a["low"], a["high"], a["closes"]) == s["expect"], s["why"]


def test_TT51_a_forecast_is_kept_within_the_bounds_as_far_as_they_are_known():
    assert clamp_bounds(120, 80, 150) == 120 and clamp_bounds(50, 80, 150) == 80 and clamp_bounds(200, 80, 150) == 150
    assert clamp_bounds(50, None, 150) == 50 and clamp_bounds(200, 80, None) == 200
    assert forecast(100, 1.15, 1.04, 80, 150) == 120                   # floor(119.6 + 0.5)
    assert forecast(77, 0.5, 1.0, 50, 77) == 50                        # 38.5 rounds to 39, raised to the low bound


def test_FM5_a_price_far_out_of_range_is_suspect_until_a_second_hour_confirms_it():
    assert suspect_price(1, 30, 40, [1])                  # 1c < 10% of a 30c p10 (3c); one hour of it is no proof
    assert not suspect_price(1, 30, 40, [1, 1])           # two hours at 1c: it is the market now
    assert suspect_price(401, 30, 40, [45])               # 401c > 10 × a 40c p90
    assert not suspect_price(3, 30, 40, [])               # 3c is not below 3c
    assert not suspect_price(None, 30, 40, []) and not suspect_price(1, None, 40, []) and not suspect_price(1, 30, None, [])


def test_FM31_a_lone_out_of_range_close_is_left_out_of_the_statistics_until_confirmed():
    closes = [(h * HOUR_MS, 45) for h in range(100)]
    lone = closes[:50] + [(50 * HOUR_MS, 1)] + closes[51:]
    assert drop_suspect(lone, 40, 50) == closes[:50] + closes[51:]                   # 1c < 4c: dropped
    pair = closes[:50] + [(50 * HOUR_MS, 1)] + closes[51:53] + [(53 * HOUR_MS, 400)] + closes[54:]
    assert drop_suspect(pair, 40, 39) == pair                     # 1c and 400c (> 390c) 3 h apart confirm each other
    far = closes[:10] + [(10 * HOUR_MS, 1)] + closes[11:90] + [(90 * HOUR_MS, 1)] + closes[91:]
    assert len(drop_suspect(far, 40, 50)) == 98                   # 80 h apart: neither confirms the other
    assert drop_suspect(lone, None, 50) == lone and drop_suspect([], 40, 50) == []


@pytest.mark.parametrize("s", [s for s in SHARED if s["call"] == "beats_level" and s["id"] == "W18"], ids=lambda s: s["name"])
def test_W18_a_best_selling_time_shown_must_price_above_the_level(s):
    a = s["args"]
    assert beats_level(a["side"], a["how"], a["level"], a["low"], a["high"]) is s["expect"], s["why"]


@pytest.mark.parametrize("s", [s for s in SHARED if s["call"] == "beats_level" and s["id"] == "W19"], ids=lambda s: s["name"])
def test_W19_a_best_buying_time_shown_must_price_below_the_level(s):
    a = s["args"]
    assert beats_level(a["side"], a["how"], a["level"], a["low"], a["high"]) is s["expect"], s["why"]


@pytest.mark.parametrize("s", [s for s in SHARED if s["call"] == "beats_level" and s["id"] == "W20"], ids=lambda s: s["name"])
def test_W20_a_best_time_shown_must_still_beat_the_level_at_the_price_it_shows(s):
    a = s["args"]
    assert beats_level(a["side"], a["how"], a["level"], a["low"], a["high"], a["price"]) is s["expect"], s["why"]
