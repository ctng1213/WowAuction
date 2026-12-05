"""Tests for ahsync/engine/buy_timing.py: when a craft's AH mats are bought (SPEC §3.4B When mats are bought)."""
from __future__ import annotations

import random

from ahsync.engine.buy_timing import GIVE_UP, NO_FACTS, NOW, WAIT, BuyAdvice, CheapFacts, advise, cheap_facts

HOUR = 3_600_000
NOW_MS = 1_796_000_000_000 // HOUR * HOUR          # an hour boundary
G, S = 10_000, 100
MED7 = G + 20 * S                                  # Thick Leather's med7: 1g 20s


def closes(prices_oldest_first: list[int]) -> list[tuple[int, int]]:
    """Hourly closes ending at now, one an hour."""
    n = len(prices_oldest_first)
    return [(NOW_MS - (n - 1 - i) * HOUR, p) for i, p in enumerate(prices_oldest_first)]


def seen(hours_ago: int) -> CheapFacts:
    """Facts whose newest cheap close was `hours_ago` hours ago."""
    return CheapFacts(NOW_MS - hours_ago * HOUR, 3, 4)


def test_TB1_at_or_under_the_median_is_cheap_and_bought_now():
    for ask in (G + 18 * S, MED7):
        assert advise([(ask, 20)], 20, MED7, seen(10), ask, NOW_MS) == BuyAdvice(20, 0, NOW, None)


def test_TB2_dearer_than_the_median_and_cheap_within_72_h_waits_for_the_median():
    dear = G + 35 * S
    assert advise([(dear, 20)], 20, MED7, seen(10), dear, NOW_MS) == BuyAdvice(0, 20, WAIT, MED7)


def test_TB3_not_at_the_median_for_exactly_72_h_gives_up_and_71_h_still_waits():
    dear = G + 35 * S
    assert advise([(dear, 20)], 20, MED7, seen(72), dear, NOW_MS) == BuyAdvice(0, 20, GIVE_UP, MED7)
    assert advise([(dear, 20)], 20, MED7, seen(71), dear, NOW_MS) == BuyAdvice(0, 20, WAIT, MED7)


def test_TB4_without_a_median_of_hourly_closes_the_buy_is_now():
    dear = G + 35 * S
    assert cheap_facts(closes([MED7] * 23), MED7, NOW_MS) == NO_FACTS
    assert cheap_facts(closes([MED7] * 30), None, NOW_MS) == NO_FACTS
    assert advise([(dear, 20)], 20, MED7, NO_FACTS, dear, NOW_MS) == BuyAdvice(20, 0, NOW, None)
    assert advise([(dear, 20)], 20, None, seen(10), dear, NOW_MS) == BuyAdvice(20, 0, NOW, None)


def test_TB5_after_a_step_up_the_rule_waits_72_h_then_accepts_the_new_price():
    facts = cheap_facts(closes([100] * 84 + [140] * 84), 120, NOW_MS)    # med7 = floor((100 + 140) / 2)
    assert facts == CheapFacts(NOW_MS - 84 * HOUR, 0, None)              # one spell, still open: none counted
    assert advise([(140, 20)], 20, 120, facts, 140, NOW_MS).rest == GIVE_UP
    later = cheap_facts(closes([100] * 100 + [140] * 68), 100, NOW_MS)
    assert later.seen_ms == NOW_MS - 68 * HOUR
    assert advise([(140, 20)], 20, 100, later, 140, NOW_MS).rest == WAIT


def test_a_split_buy_takes_the_cheap_units_now_and_the_rest_waits_in_rank_order():
    book = [(G + 10 * S, 5), (G + 50 * S, 25)]
    first = advise(book, 20, MED7, seen(30), G + 10 * S, NOW_MS)
    assert first == BuyAdvice(5, 15, WAIT, MED7)
    # B, ranked below A, buys from the book A left: no cheap units, and still waits (the mat is cheap now, no give-up)
    second = advise([(G + 50 * S, 10)], 5, MED7, seen(100), G + 10 * S, NOW_MS)
    assert second == BuyAdvice(0, 5, WAIT, MED7)


def test_TB13_a_dear_spell_counts_once_the_price_has_come_back():
    series = ([100] * 19 + [140] * 5) * 7                 # 168 closes; the last spell runs up to now
    facts = cheap_facts(closes(series), 100, NOW_MS)      # 133 at 1 s, 35 at 1 s 40 c: med7 1 s
    assert facts == CheapFacts(NOW_MS - 5 * HOUR, 6, 5)


def test_TB13_a_missing_hour_inside_a_spell_does_not_split_it_and_old_closes_are_left_out():
    series = [(NOW_MS - 8 * 24 * HOUR, 999)] + closes([100] * 30 + [140] * 3)
    del series[-2]                                         # one dear hour missing: still one spell of 3 h
    assert cheap_facts(series + [(NOW_MS + HOUR, 100)], 100, NOW_MS + HOUR) == CheapFacts(NOW_MS + HOUR, 1, 3)


def test_PI27_lowering_the_price_or_advancing_now_never_turns_a_buy_into_a_wait():
    seed = 27
    rng = random.Random(seed)
    for case in range(2000):
        med7 = rng.randint(50, 500)
        ask = rng.randint(1, 1000)
        need = rng.randint(1, 50)
        book = [(ask, rng.randint(1, 30)), (ask + rng.randint(0, 300), rng.randint(1, 30))]
        facts = CheapFacts(NOW_MS - rng.randint(0, 100) * HOUR, rng.randint(0, 9), rng.randint(1, 9))
        base = advise(book, need, med7, facts, ask, NOW_MS)
        lower = advise([(p - rng.randint(0, p - 1), u) for p, u in book], need, med7, facts, ask // 2, NOW_MS)
        later = advise(book, need, med7, facts, ask, NOW_MS + rng.randint(0, 100) * HOUR)
        msg = f"seed {seed} case {case}"
        assert lower.cheap_units >= base.cheap_units, msg
        assert base.rest != WAIT or later.rest in (WAIT, GIVE_UP), msg
        assert later.rest != WAIT or base.rest == WAIT or base.rest_units == 0, msg
        assert base.cheap_units + base.rest_units == need, msg
