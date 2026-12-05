"""Tests for ahsync/engine/plan_chains.py: how a chain becomes one row on Today and Week (SPEC §3.4B, §3.4C)."""
from __future__ import annotations

from dataclasses import replace

from ahsync.engine import plan_chains
from ahsync.engine.plan_chains import ViewAction

HOUR, MINUTE = 3_600_000, 60_000
NOW = 345_600_000 + 3000 * 7 * 86_400_000 + 10 * HOUR        # a Monday, 10:00 UTC
BAR, ROD = 2840, 6217


def act(action_id: str, kind: str, net: float = 0.0, **changes) -> ViewAction:
    """A pending chain action of Amaya's under chain "b", at NOW."""
    base = ViewAction(action_id, "b", kind, "Amaya-G", BAR, 6, 1000, NOW, net, None, "pending", in_chain=True)
    return replace(base, **changes)


def test_a_chain_without_a_profit_step_is_carried_by_its_last_craft_and_without_a_craft_by_nothing():
    first, last = act("k1", "craft", price=None), act("k2", "craft", price=None, at_ms=NOW + MINUTE)
    assert plan_chains.carrier_of([act("b", "buy", parent_id=None), first, last]) is last
    assert plan_chains.carrier_of([act("b", "buy", parent_id=None), act("m", "mail")]) is None


def test_steps_fold_only_into_a_carrier_of_the_same_character_shown_in_the_same_view():
    buy, craft = act("b", "buy", parent_id=None), act("k", "craft", 500, key=ROD, qty=3, price=None)
    chains = plan_chains.by_chain([buy, craft])
    assert plan_chains.folded([buy, craft], chains) == {"b": "k"}
    assert plan_chains.folded([buy], chains) == {}                                  # its craft isn't in this view
    theirs = replace(buy, char_id="Brugan-G")
    assert plan_chains.folded([theirs, craft], plan_chains.by_chain([theirs, craft])) == {}
    alone = replace(buy, in_chain=False, parent_id=None)
    assert plan_chains.folded([alone, craft], chains) == {}


def test_the_sale_line_says_what_happens_to_what_the_chain_buys_or_makes():
    flip = act("f", "buy", 300, parent_id=None)
    now_post = act("p", "post", 300, price=1200)
    assert plan_chains.sale_line(flip, [flip, now_post], 0) == "then: relist now"
    craft = act("k", "craft", 300, key=ROD, price=None)
    assert plan_chains.sale_line(craft, [craft, now_post], 0) == "then: post now"
    assert plan_chains.sale_line(craft, [craft, act("d", "de", key=ROD)], 0) == "then: disenchant it"
    assert plan_chains.sale_line(craft, [craft], 0) is None


def test_row_money_a_buy_risks_its_cost_a_post_nothing():
    assert plan_chains.row_money(act("b", "buy", price=38, qty=20), []) == ("38c", "7s 60c", 760)
    assert plan_chains.row_money(act("p", "post", price=45, qty=5), []) == ("45c", "2s 25c", 0)
    assert plan_chains.row_money(act("m", "mail", price=None), []) == ("—", "—", 0)


def test_the_craft_pages_wording_is_shared():
    assert plan_chains.buy_line(76, "Empty Vial", True, 1520) == "buy 76 Empty Vial from a vendor · 15s 20c"
    assert plan_chains.first_line(21, "Tin Bar") == "craft 21 Tin Bar first"
    assert plan_chains.short_name("Monstrscondm-Grommash") == "Monstrscondm"


# ---------------------------------------------------------------- timed buys (TB4)

def leather(**changes) -> ViewAction:
    """TB7's leather buy: 20 at 1g 35s, waiting for 1g 20s, TB13's evidence."""
    waiting = act("l", "buy", key=4304, qty=20, price=13_500, limit_price=12_000, buy_timing="w", cheap_times=6,
                  cheap_wait_h=5)
    return replace(waiting, **changes)


def test_D125_a_buy_line_names_the_target_the_price_now_and_the_evidence():
    assert plan_chains.advice_line(leather(), "Thick Leather", False, 13_500) == (
        "buy 20 Thick Leather at or under 1g 20s (now 1g 35s) · reached 6 times in the last 7 days, usually within 5 h")
    no_return = leather(cheap_times=0, cheap_wait_h=None)
    assert plan_chains.advice_line(no_return, "Thick Leather", False, 13_500) == (
        "buy 20 Thick Leather at or under 1g 20s (now 1g 35s)")
    once = leather(cheap_times=1, cheap_wait_h=3)
    assert plan_chains.advice_line(once, "Thick Leather", False, None) == (
        "buy 20 Thick Leather at or under 1g 20s · reached once in the last 7 days, within 3 h")
    gave_up = leather(buy_timing="g", cheap_times=None, cheap_wait_h=None)
    assert plan_chains.advice_line(gave_up, "Thick Leather", False, 13_500) == (
        "buy 20 Thick Leather now · not at or under 1g 20s in 3 days")


def test_A127_a_price_at_or_under_the_target_reads_as_a_normal_buy():
    assert plan_chains.advice_line(leather(), "Thick Leather", False, 12_000) == "buy 20 Thick Leather on the AH · 27g"
    assert plan_chains.waits("w", 12_000, 12_001) and not plan_chains.waits("w", 12_000, 11_500)
    assert plan_chains.waits("w", 12_000, None) and not plan_chains.waits("g", 12_000, 13_500)
    assert not plan_chains.waits("w", None, 13_500)
    plain = act("v", "buy", qty=2, price=5_000)
    assert plan_chains.advice_line(plain, "Rune Thread", True, 5_000) == "buy 2 Rune Thread from a vendor · 1g"


def test_D126_a_stock_buy_says_how_many_further_uses_it_is_for_and_what_it_costs():
    crystal = act("s", "buy", key=12363, qty=3, price=330_000, stock_uses=3)
    assert plan_chains.advice_line(crystal, "Arcane Crystal", False, 330_000) == (
        "also buy 3 Arcane Crystal for the next 3 uses · 99g")
    one = replace(crystal, qty=1, stock_uses=1)
    assert plan_chains.advice_line(one, "Arcane Crystal", False, 330_000) == (
        "also buy 1 Arcane Crystal for the next use · 33g")


def test_D124_the_second_profit_and_its_hover_only_when_a_mat_waits():
    assert plan_chains.target_cells(21_000.0, 51_000.0) == (
        "+5g 10s at the target",
        "Profit if the waiting mats are bought at their target price. Today's prices give +2g 10s.")
    assert plan_chains.target_cells(21_000.0, None) == (None, None)
    assert plan_chains.target_cells(None, 51_000.0) == (None, None)
    assert plan_chains.wait_when("Thick Leather", 12_000, 13_500) == "buy Thick Leather at or under 1g 20s (now 1g 35s)"
    assert plan_chains.wait_when("Thick Leather", 12_000, None) == "buy Thick Leather at or under 1g 20s"


def test_D125_a_chain_rows_lines_carry_the_advice_with_its_own_price_as_now():
    buy, craft = leather(parent_id=None, action_id="b"), act("k", "craft", 21_000, key=15564, qty=1, price=None)
    lines = plan_chains.chain_lines(craft, [buy, craft], {"b": "k"}, {4304: "Thick Leather"}, 0)
    assert lines == ["buy 20 Thick Leather at or under 1g 20s (now 1g 35s) · reached 6 times in the last 7 days, "
                     "usually within 5 h"]
