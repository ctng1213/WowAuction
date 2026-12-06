"""Tests for tools/sim/decision_sizing.py: the sizing rows of the decision report (SD35-SD37).

The worlds take minutes to trade, so these tests stand a fake trader in for each run and check the bookkeeping and
the marks; `tools/sim_report.py decision --rows SD35,SD36,SD37` runs the real ones.
"""
from __future__ import annotations

import sys
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / ".." / "tools"))
from sim import decision_sizing as ds  # noqa: E402
from sim import trader as trader_module  # noqa: E402
from sim.decision import GOLD  # noqa: E402
from sim.trader import PostShown  # noqa: E402


@dataclass
class FakeLedger:
    """The ledger fields `made` reads, and the bags SD37 counts."""

    gains: int = 0
    cuts: int = 0
    deposits_lost: int = 0
    bags: dict = field(default_factory=dict)


@dataclass
class FakeTrader:
    """What the rows read of a trader after its run."""

    shown: list
    outcomes: dict
    auctions: dict = field(default_factory=dict)
    ledger: FakeLedger = field(default_factory=FakeLedger)


@dataclass
class FakeLot:
    """A bag lot."""

    units: int


def fake_runs(monkeypatch, by_mode: dict) -> list[str]:
    """Replace plan_run with one returning by_mode[the mode set at the call]; returns the modes seen."""
    seen: list[str] = []

    def run(world, folder, characters, first_login_ms=None):
        mode = trader_module.CONFIG_OVERRIDES["post_value"]
        seen.append(mode)
        return by_mode[mode]
    monkeypatch.setattr(ds, "plan_run", run)
    return seen


def test_SD35_shown_against_realized_counts_only_settled_posts_of_the_stock(tmp_path, monkeypatch):
    t = FakeTrader([PostShown(2589, 100.0, (1, 2)), PostShown(2589, 50.0, (3,)), PostShown(999, 70.0, (4,))],
                   {1: [10, 10, 60], 2: [10, 5, 30], 3: [5, 0, -2], 4: [1, 1, 70]}, auctions={3: ("Amaya", 2589)})
    assert ds.settled(t, {2589}) == (100.0, 90.0, 20, 15)        # post 3 still listed; item 999 not counted
    monkeypatch.setattr(trader_module, "CONFIG_OVERRIDES", {"post_value": "expected"})
    seen = fake_runs(monkeypatch, {"expected": t, "full": t})
    lines = ds.sd35(tmp_path, 1)
    assert seen == ["expected", "full"] and trader_module.CONFIG_OVERRIDES == {"post_value": "expected"}   # restored
    assert [(l.value, l.met) for l in lines] == [("+11%", None), ("0.75", None), ("+11%", True), ("0.75", False)]


def test_SD36_full_must_make_80_percent_of_expected(tmp_path, monkeypatch):
    base = FakeTrader([], {}, ledger=FakeLedger(gains=40 * GOLD, cuts=2 * GOLD, deposits_lost=GOLD))
    low = FakeTrader([], {}, ledger=FakeLedger(gains=20 * GOLD))
    fake_runs(monkeypatch, {"expected": base, "full": low})
    *_, made = ds.sd36(tmp_path, 1)
    assert (made.value, made.met) == ("54%", False)              # 20 g against 37 g
    assert ds.sd36(tmp_path, 1)[0].value == "—"                  # no settled post: nothing to compare


def test_SD37_falling_stock_exits_alike(tmp_path, monkeypatch):
    held = FakeLedger(gains=10 * GOLD, bags={("Amaya", ds.DROP_GEAR): FakeLot(2), ("Amaya", ds.THIN_GEAR): FakeLot(9)})
    fake_runs(monkeypatch, {"expected": FakeTrader([], {}, ledger=FakeLedger(gains=10 * GOLD)),
                            "full": FakeTrader([], {}, ledger=held)})
    left, made = ds.sd37(tmp_path, 1)
    assert (left.value, left.met) == ("2", False) and (made.value, made.met) == ("100%", True)
    assert ds.thin_world(1).items[0].key == ds.THIN_GEAR and len(ds.thin_world(1, ((0, 0.6, 1.0),)).items) == 3
