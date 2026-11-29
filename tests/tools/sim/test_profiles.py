"""Tests for tools/sim/profiles.py: one simulated world per sales profile (plan sim-profiles.md M1)."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "tools"))

from sim.inference import COMMODITY_DEMAND_NOISE, COMMODITY_TIE_NEWEST  # noqa: E402
from sim.market import DAY_MS, Market  # noqa: E402
from sim.profiles import SHAPES, gear_mix, profile_item, profile_world  # noqa: E402


def test_each_profile_plants_its_measured_shape():
    assert set(SHAPES) == {"busy gear", "thin gear", "rare gear", "commodity"}
    for name, s in SHAPES.items():
        if s.price_mix:
            assert sum(w for w, _, _ in s.price_mix) == pytest.approx(1.0, abs=1e-9), name
        if s.durations:
            assert sum(w for _, w in s.durations) == pytest.approx(1.0), name
    busy, thin, rare = (profile_item(p, 1, p) for p in ("busy gear", "thin gear", "rare gear"))
    assert (busy.buys_per_day, busy.stack) == (16.0, 1) and busy.listings_per_day * 1.6 == pytest.approx(161.0)
    assert busy.quick_cancel == 0.6                                             # round 3 (SM26: plan sim-profiles §4)
    assert busy.price_mix[:2] == ((0.02, 0.90, 1.00), (0.56, 1.00, 1.00))          # 2% under, 56% at the cheapest
    assert (thin.buys_per_day, rare.buys_per_day) == (2.0, 0.44) and busy.demand_noise > 0 == thin.demand_noise
    commodity = profile_item("commodity", 2, "commodity")
    assert commodity.commodity and commodity.tie_order == COMMODITY_TIE_NEWEST
    assert commodity.demand_noise == 0.5                                        # round 3
    assert commodity.buys_per_day * 5.5 == pytest.approx(795.0 * 2.8)              # × 2.8: the engine read 285 of 795


def test_a_gear_mix_splits_the_measured_shares():
    mix = gear_mix(0.25, 0.59, 0.16)
    assert mix[0] == (0.25, 0.90, 1.00) and mix[1] == (0.59, 1.00, 1.00)
    assert sum(w for w, _, _ in mix[2:]) == pytest.approx(0.16)


def test_a_profile_world_runs_and_its_buyers_buy():
    world = profile_world("thin gear", 3, replicates=3, days=3)
    assert len(world.items) == 3 and len({i.key for i in world.items}) == 3
    m = Market(world)
    m.run_until(world.start_ms + 3 * DAY_MS)
    kinds = {e.kind for e in m.truth.events}
    assert {"post", "buy"} <= kinds


def test_SM26_a_profile_world_is_calibrated_against_the_real_market(tmp_path):
    from sim.profiles import SHAPE_FIELDS, sm26
    found = sm26(tmp_path, replicates=2, profiles=("thin gear",))
    shape = [m for m in found if m.what.startswith("thin gear: ") and "(seed 1;" in m.what]
    assert len(shape) == len(SHAPE_FIELDS) + 1 and all(m.band == "reported" for m in found)        # + the engine's sold a day
    assert all(m.truth is not None for m in shape)                         # every statistic has its real value
    assert any("share sold within 8 h" in m.what for m in found) and any("read − sold" in m.what for m in found)
    cv = next(m for m in shape if "8 h demand CV" in m.what)
    assert cv.truth == 1.44                                                 # thin gear's real CV
