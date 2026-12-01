"""Tests for engine/eligibility.py: the static checks, their reason texts and codes (SPEC §3.4D.6)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from ahsync.engine import eligibility as elig
from ahsync.engine.eligibility import Eligibility

SHARED = json.loads((Path(__file__).resolve().parents[3] / "tests" / "scenarios" / "portfolio.json").read_text(encoding="utf-8"))
AMAYA = "Amaya-Grommash"


def test_PF24_each_failing_check_has_its_status_in_d6_order():
    e = Eligibility
    assert elig.static_reason(e("Enchanting", 1, None, None), 7) == "Required profession unavailable: Enchanting 1"
    assert elig.profession_detail(e("Enchanting", 1, None, None)) == "no character has Enchanting"
    bracers = e("Enchanting", 150, 142, (AMAYA, 142))
    assert elig.static_reason(bracers, 7) == "Required profession unavailable: Enchanting 150"
    assert elig.profession_detail(bracers) == "Amaya has Enchanting 142" and elig.profession_detail(e()) == ""
    assert elig.static_reason(e(untrusted_weeks=1), 7) == "Forecast too uncertain (1 week of data)"
    assert elig.static_reason(e(untrusted_weeks=2), 7) == "Forecast too uncertain (2 weeks of data)"
    assert elig.static_reason(e(price_age_ms=30 * 3_600_000), 7) == "Forecast too stale (prices 30 h old)"
    assert elig.static_reason(e(price_age_ms=80 * 3_600_000), 7) == "Forecast too stale (prices 3 days old)"
    assert elig.static_reason(e(price_age_ms=24 * 3_600_000), 7) is None
    assert elig.static_reason(e(sold_per_day=3.0, planned_units=40), 7) == "Insufficient liquidity: 3/day, 40 planned"
    assert elig.static_reason(e(sold_per_day=2.7, planned_units=18), 7) is None and elig.per_day(2.66) == "2.7"
    assert elig.static_reason(e(missing=(2, "Iron Bar")), 7) == "Missing materials: 2 Iron Bar"
    both = e("Enchanting", 150, 142, (AMAYA, 142), missing=(2, "Iron Bar"))
    assert elig.static_reason(both, 7).startswith("Required profession unavailable")   # the first in D.6's order
    assert elig.static_reason(e("Enchanting", 150, 150), 7) is None


@pytest.mark.parametrize("s", [s for s in SHARED if s["call"] == "static_reason"], ids=lambda s: f"{s['id']} {s['name']}")
def test_shared_static_reasons(s):
    a = s["args"]
    missing = (a["missing_units"], a["missing_name"]) if a["missing_units"] is not None else None
    e = Eligibility(a["profession"], a["skill"], a["actor_skill"], None, a["untrusted_weeks"], a["price_age_ms"],
                    a["sold_per_day"], a["planned_units"], missing, a.get("window_closes"), a.get("volume_unknown"),
                    a.get("no_listing", False))
    assert elig.static_reason(e, a["horizon_days"]) == s["expect"], s["why"]


def test_EX17_each_status_has_a_short_reason_code_for_the_export():
    texts = {"Required profession unavailable: Enchanting 150": "profession",
             "Forecast too uncertain (4 closes in 30 d, needs 24)": "uncertain",
             "Forecast too stale (prices 30 h old)": "stale", "Sales volume unknown (Strange Dust)": "volume",
             "No listing left to price against": "no_listing", "Insufficient liquidity: 3/day, 40 planned": "liquidity",
             "Missing materials: 2 Iron Bar": "missing", "Resources already claimed: 6 Copper Bar (Copper Rod)": "claimed",
             "Insufficient gold (needs 1g, all characters hold 50s)": "gold_all",
             "Insufficient gold on Amaya (needs 1g, has 50s)": "gold_char",
             "Recommendation limit reached (20 of 20 today)": "limit",
             "Exceeds risk tolerance (needs 45s, 24s 40c left)": "risk"}
    assert {t: elig.reason_code(t) for t in texts} == texts
    assert elig.reason_code("") == "" and elig.reason_code(None) == ""
    with pytest.raises(ValueError, match="not a D.6 status"):
        elig.reason_code("Something else")


@pytest.mark.parametrize("s", [s for s in SHARED if s["call"] == "min_profit"], ids=lambda s: f"{s['id']} {s['name']}")
def test_shared_min_profit(s):
    a = s["args"]
    assert elig.min_profit_reason(a["opp_net"], a["min_profit"], a["sell_stock"]) == s["expect"], s["why"]


def test_PF32_nothing_clears_the_minimum_profit_is_reason_6a():
    best = ("Silk Cloth", 7300, 10000)
    assert elig.empty_state(2, 100, 0, 30, False, False, True, best) == \
        "No new opportunities: none clears the 1g minimum profit (best: Silk Cloth, 73s)"
    assert elig.empty_state(2, 100, 0, 30, False, False, False, best) == "No new opportunities: nothing pays"
    assert elig.empty_state(2, 100, 0, 30, False, False, True) == "No new opportunities: every candidate is excluded"
    assert elig.reason_code("Under the minimum profit (73s net, minimum 1g)") == "min_profit"
