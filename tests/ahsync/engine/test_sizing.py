"""Tests for ahsync/engine/sizing.py: full value and sizing (SPEC §3.3.2, SZ1-SZ10, PI24, PI25).

The ported functions' scenarios are shared with addon/AHProfit/Engine/Sizing.lua (tests/scenarios/sizing.json, M6).
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from ahsync.engine import fees
from ahsync.engine import sellprob as sp
from ahsync.engine import sizing as sz
from ahsync.engine.risers import DOWN, UP, Mover
from tests.support.gen import cases

FLAT = sp.FLAT_HOW
EIGHT = range(0, 8)                                   # posting now: 8 whole hours
SOLD_CURVE = (60, 80, 90, 100, 120, 150, 200)         # P28's curve
SIZING_SEED = 20261205
ROOT = Path(__file__).resolve().parents[3]
SHARED = json.loads((ROOT / "tests" / "scenarios" / "sizing.json").read_text(encoding="utf-8"))


def run(call: str, args: dict) -> object:
    """Run one shared scenario's or LP1 case's call, a ladder as [hours, relists] pairs (as JSON holds it).

    Args:
        call: The sizing function's name.
        args: Its keyword arguments.

    Returns:
        What the engine returns.
    """
    result = getattr(sz, call)(**args)
    return [[r.hours, r.relists] for r in result] if call == "ladder" else result


@pytest.mark.parametrize("s", SHARED, ids=lambda s: f"{s['id']} {s['name']}")
def test_shared_sizing_scenarios(s):
    assert run(s["call"], s["args"]) == s["expect"], s["why"]


def test_LP1_committed_property_cases_match_python():
    import tools.gen_properties as gen
    path = ROOT / "tests" / "properties" / "sizing.json"
    seed, fresh = gen.build()["sizing"]
    assert json.loads(path.read_text(encoding="utf-8")) == json.loads(json.dumps({"seed": seed, "cases": fresh})),         "tests/properties/sizing.json is stale: run python tools/gen_properties.py"


def mover(direction: str, state: str) -> Mover:
    """A minimal mover of the given direction and state."""
    return Mover(direction, 100, 80, 80, 3, state, None, None, ())


def test_SZ1_buyers_and_the_buyer_cap():
    b = sz.buyers(524.0, EIGHT, FLAT, 1000, None)
    assert b == pytest.approx(174.6667, abs=1e-4)
    assert sz.buyer_cap(b, 0, 0.5) == 87
    assert sz.full_post(3, 1000, 0, 0) == pytest.approx(2850)
    assert sp.expected_post(0.2, 3, 1000, 500.0, 300) == pytest.approx(1530)   # the old Craft page's value


def test_SZ2_units_at_or_under_the_price_subtract():
    book = [(990, 30.0, 4), (1000, 10.0, 4), (1001, 6.0, 4)]
    below = sum(units for price, units, _ in book if price <= 1000) + 5              # your 5 already planned
    assert below == 45
    assert sz.buyer_cap(sz.buyers(524.0, EIGHT, FLAT, 1000, None), below, 0.5) == 42


def test_SZ3_the_price_acceptance_cuts_the_buyers():
    acc = sp.Acceptance(100, SOLD_CURVE)
    at_level, above = (sz.buyers(240.0, EIGHT, FLAT, p, acc) for p in (100, 150))
    assert (at_level, sz.buyer_cap(at_level, 0, 0.5)) == (pytest.approx(80), 40)
    assert (above, sz.buyer_cap(above, 0, 0.5)) == (pytest.approx(16), 8)


def test_SZ4_the_smaller_cap_wins_with_no_floor():
    assert sz.both_caps(87, 15) == 15
    slow = sz.buyer_cap(sz.buyers(1.0, EIGHT, FLAT, 1000, None), 0, 0.5)
    assert slow == 0 and sz.both_caps(slow, 20) == 0
    assert sz.both_caps(-3, 5) == 0


def test_SZ5_the_relist_ladder_for_held_stock():
    rungs = sz.ladder(8, 2)
    assert rungs == [sz.Rung(8, 0), sz.Rung(24, 0), sz.Rung(48, 1), sz.Rung(72, 2)]
    assert sz.relist_rung(1.5, 0, rungs, FLAT, 5000, None, 0, 0.5) == (sz.Rung(48, 1), 1)
    assert sz.relist_rung(0.6, 0, rungs, FLAT, 5000, None, 0, 0.5) is None              # 1.8 buyers at 72 h
    assert sz.relist_rung(0.67, 0, rungs, FLAT, 5000, None, 0, 0.5) == (sz.Rung(72, 2), 1)   # the reach: 2.01
    assert sz.ladder(24, 2) == [sz.Rung(24, 0), sz.Rung(48, 1), sz.Rung(72, 2)]           # no rung repeats the first
    assert sz.ladder(8, 0) == [sz.Rung(8, 0), sz.Rung(24, 0)]


def test_SZ6_the_relist_gate():
    deposit = fees.deposit_copper(1000, 1, 24)
    assert deposit == 600
    assert sz.relist_gate(1, 5000, deposit, 1000.0, 2, 0.10)            # 4750 − 1200 − 1000 = 2550 ≥ 475
    assert not sz.relist_gate(1, 2000, deposit, 1000.0, 2, 0.10)        # 1900 − 1200 − 1000 = −300 < 190


def test_SZ7_full_value_with_relists():
    assert sz.full_post(1, 5000, 1, 600) == pytest.approx(4150)
    assert sz.full_post(3, 1000, 0, 600) == pytest.approx(2850)         # the sale's own deposit is refunded


def test_SZ8_no_sales_rate():
    assert not sz.not_selling(0.0, None, "groups", None)                # unknown: the caller posts 1 unit for 24 h


def test_SZ9_not_selling():
    assert sz.not_selling(0.0, None, "ids", 0.95)
    assert sz.not_selling(0.0, 0.0, "ids", 0.9)
    assert not sz.not_selling(0.0, None, "ids", 0.85)
    assert not sz.not_selling(0.0, None, "groups", 0.95)
    assert not sz.not_selling(0.0, None, "ids", None)
    assert not sz.not_selling(1.0, None, "ids", 0.95)                   # a sale counted this week
    assert not sz.not_selling(0.0, 0.2, "ids", 0.95)                    # sales estimated before first sight


def test_SZ10_falling():
    assert sz.falling(-1.2, (), -1.0) and sz.falling(-1.0, (), -1.0)
    assert not sz.falling(-0.8, (), -1.0)
    assert sz.falling(-0.8, (mover(DOWN, "falling"),), -1.0) and sz.falling(-0.8, (mover(DOWN, "holding"),), -1.0)
    assert not sz.falling(-0.8, (mover(DOWN, "recovering"),), -1.0)
    assert not sz.falling(-0.8, (mover(UP, "rising"),), -1.0)


def random_market(rng) -> tuple[float, int, float, sp.Acceptance | None]:
    """A random sales rate, price, book below and acceptance."""
    sold = rng.choice([0.0, 0.3, 1.0, 5.0, 60.0, 524.0]) * (0.5 + rng.random())
    curve = tuple(sorted(rng.randint(10, 400) for _ in range(7)))
    acc = sp.Acceptance(rng.randint(curve[0], curve[-1]), curve) if rng.random() < 0.6 else None
    return sold, rng.randint(1, 500), rng.choice([0.0, 1.0, 5.0, 40.0]) * rng.random(), acc


MARKETS = cases(SIZING_SEED, random_market)


def check(condition: bool, i: int, case) -> None:
    """Fail with the seed and the case when an invariant breaks."""
    assert condition, f"seed {SIZING_SEED}, case {i}: {case}"


def test_PI24_the_buyer_cap_never_rises_with_the_price_or_the_units_below():
    for i, (sold, price, below, acc) in enumerate(MARKETS):
        b = sz.buyers(sold, EIGHT, FLAT, price, acc)
        cap = sz.buyer_cap(b, below, 0.5)
        check(0 <= cap <= max(0, int(0.5 * b + sz.DUST)), i, (sold, price, below, acc))
        check(sz.buyer_cap(sz.buyers(sold, EIGHT, FLAT, price + 1 + i % 50, acc), below, 0.5) <= cap, i, (sold, price, acc))
        check(sz.buyer_cap(b, below + 1 + i % 7, 0.5) <= cap, i, (sold, price, below))


def test_PI25_a_later_rung_never_sizes_fewer_and_relists_never_raise_the_value():
    rungs = sz.ladder(8, 3)
    for i, (sold, price, below, acc) in enumerate(MARKETS):
        caps = [sz.buyer_cap(sz.buyers(sold, range(0, r.hours), FLAT, price, acc), below, 0.5) for r in rungs]
        check(all(a <= b for a, b in zip(caps, caps[1:])), i, (sold, price, below, acc))
        values = [sz.full_post(1 + i % 5, price, r, 1 + i % 900) for r in range(4)]
        check(all(a > b for a, b in zip(values, values[1:])), i, (price, values))
