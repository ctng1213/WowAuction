"""Tests for ahsync/engine/portfolio_view.py: the Portfolio page's rows and Details cards (SPEC §3.5, §3.4D; D72,
D73, D77-D79).

The mockup world (tests/support/mockup_export.py) is the dashboard mockup's: Monday 10:38, Amaya 21 g and Brugan
10 g 40 s in hand, 4 g 18 s committed, risk tolerance 30%, its 16 candidates (12 funded, 4 excluded) and the seven
Active positions: six replayed and evaluated by the engine (M14) and the found Wool Cloth. The strip, the Details
tiles and the Not funded rows are do_next_view.stage's, built on this module.
"""
from __future__ import annotations

from types import SimpleNamespace

from dataclasses import replace

import pytest

from ahsync.engine import craft
from ahsync.engine.craft_plan import CraftWorld
from ahsync.engine.plan import Lot, PlanWindow, SellFacts
from ahsync.engine.plan_views import ItemLook
from ahsync.engine.position_views import PositionView
from ahsync.engine.portfolio import Candidate, CharacterGold, PortfolioSettings, accounting
from ahsync.engine.do_next_view import DoNextInputs, stage
from ahsync.engine.portfolio_view import (OppRow, under_minimum, PortfolioInputs, _Ctx, each_copper, materials_text,
                                          opportunity_rows, portfolio_view, reason_detail, uncertain_detail, when_text)
from ahsync.engine.eligibility import Eligibility
from ahsync.engine.views import COLUMN_HELP
from ahsync.engine.week import WeekInputs
from tests.support import mockup_export as mx
from tests.support import plans

HOUR, DAY = mx.HOUR, mx.DAY
NOW = mx.NOW


def joined(foot: list) -> str:
    """A footer's segments as the page reads them."""
    return " · ".join(text for text, _ in foot)


@pytest.fixture(scope="module")
def page() -> dict:
    """The Portfolio page's Details cards of the mockup world."""
    return portfolio_view(mx.page_inputs())


def staged(inp: PortfolioInputs) -> dict:
    """The Portfolio page as do_next_view.stage stages it, without best times."""
    return stage(DoNextInputs(inp, {}))


def funded_items(inp: PortfolioInputs) -> list[str]:
    """The funded opportunities' names."""
    return [r.name for r in opportunity_rows(inp.plan, inp.action_ids)[0]]


def test_D72_the_strip_the_details_tiles_and_the_snapshot_line_show_the_mockups_capital(page):
    st = staged(mx.page_inputs())
    assert (st["staged"]["free"], st["strip_free"], st["staged"]["tied"]) == (314_000, "Amaya 21g · Brugan 10g 40s", 41_800)
    assert [(t["label"], t["value"]) for t in st["tiles"]] == [
        ("Capital base", "35g 58s"), ("Risk limit · 30%", "10g 67s 40c"), ("Remaining capacity", "6g 49s 40c")]
    assert page["fresh"] == st["fresh"] == "portfolio snapshot Mon 10:38"
    assert page["risk"] == {"options": [10, 20, 30, 40, 50], "selected": 30, "values": [0.1, 0.2, 0.3, 0.4, 0.5]}
    assert list(page) == ["fresh", "risk", "positions", "pool", "empty", "help"]
    assert page["empty"] is None and page["help"] is COLUMN_HELP


def test_D73_a_funded_row_carries_its_cells_and_the_alternatives_their_reasons():
    st = staged(mx.page_inputs())
    rod = next(f for f in st["staged"]["rows"] if f["item"] == "Copper Rod")
    assert (rod["cells"]["strategy"], rod["action"], rod["qty"], rod["cells"]["each"], rod["skip"], rod["char"]) == \
        ("Sell stock", "post", 5, "41s", "act:rod:1", mx.BRUGAN)
    assert st["pool"]["cut"] == "capacity reached · 24s 40c left"
    assert [(r["item"], r["status"], r["detail"]) for r in st["not_funded"]] == [
        ("Lesser Mana Potion", "Exceeds risk tolerance (needs 45s, 24s 40c left)",
         "its turn came after every funded row, so 24s 40c is also what stays unallocated"),
        ("Grunt's Bracers of Defense", "Required profession unavailable: Enchanting 150", "Amaya has Enchanting 142"),
        ("Greater Magic Essence", "Forecast too uncertain (1 week of data)",
         "its Sunday peak has been seen once; a forecast needs 3 weeks"),
        ("Elixir of Fortitude", "Insufficient liquidity: 3/day, 40 planned",
         "the market sells about 3 a day; 40 would take about 13 days")]


def test_D73_positions_count_their_cost_and_their_profit_on_committed_capital(page):
    a = page["positions"]
    assert len(a["rows"]) == 7 and a["summary"] == "gold already committed · 7 positions · they take no recommendation slots"
    # 96s 79c expected on all seven rows; the % leaves out the found Wool Cloth: 92s 7c ÷ 4g 18s = 22.03% → 22%.
    assert joined(a["foot"]) == ("Capital committed 4g 18s · 12% of capital base (4g 18s ÷ 35g 58s) · estimated profit "
                                 "on positions +96s 79c · +22% on committed capital · % leaves out Wool Cloth (found "
                                 "stock only)")
    assert a["foot"][-2:] == [["+22% on committed capital", "pos"], ["% leaves out Wool Cloth (found stock only)", "muted"]]
    coif, bar, elixir, mageweave, ore, leather, wool = a["rows"]
    assert (coif["state"], coif["state_class"], coif["paid"], coif["cost_left"], coif["net"], coif["next"]) == \
        ("Listed", "listed", "3g", "3g", "+45s", "undercut: relist at 4g 49s 99c")
    assert (bar["window"], bar["next"]) == ("Sat 19:00", "post Sat 11:00 for the 19:00 peak")
    assert (wool["paid"], wool["paid_note"], wool["note"], wool["next"], wool["window"]) == \
        ("0c", "found", "found · uses no capital", "hold", "Sun 19:00")
    assert (mageweave["qty"], mageweave["state_class"], mageweave["cost_left"], mageweave["next"]) == \
        ("10 of 25", "partial", "30s", "collect mail: 15 sold, 25s 65c waiting")
    assert (ore["state_class"], ore["next"], ore["window"]) == \
        ("proc", "smelt today · post Thu 11:00 for the 19:00 peak", "Thu 19:00")
    assert (elixir["state_class"], elixir["next"]) == ("ready", "sell now: price spike +38%")
    assert (leather["net"], leather["net_class"], leather["window"], leather["next"], leather["sort"]["net"]) == \
        ("—", "", "—", "check bags and mail: 14 of 20 found", -1)


def test_D73_no_excluded_row_counts_in_any_total(page):
    assert page["pool"]["total"]["gold"] == "6g 25s"                    # the 4 alternatives' 1g 81s 50c is in none
    assert len(page["pool"]["rows"]) == 12


def test_D78_the_funding_card_lists_every_funded_row_by_adjusted_profit_with_the_capacity_left(page):
    pool = page["pool"]
    rows = pool["rows"]
    assert len(rows) == 12
    first, second, last = rows[0], rows[1], rows[-1]
    assert (first["n"], first["item"], first["sells"], first["adjusted"], first["gold"], first["cash"], first["pct"],
            first["left"]) == (1, "Copper Rod", "today 18:00", "63s 6c", "1s", "51s", "124%", "6g 48s 40c")
    assert (second["item"], second["sells"], second["adjusted"], second["net"], second["gold"], second["cash"],
            second["pct"], second["left"]) == ("Mithril Spurs", "Sat 18:00", "51s 87c", "+73s 42c", "3g", "3g", "24%",
                                               "3g 48s 40c")
    assert (last["n"], last["item"], last["adjusted"], last["gold"], last["pct"], last["pct_note"], last["left"]) == \
        (12, "Heavy Grinding Stone", "95c", "0c", "—", "found stock", "24s 40c")
    assert pool["total"] == {"label": "Total funded", "note": "% leaves out Heavy Grinding Stone (found stock only)",
                             "rows": "12 rows", "adjusted": "2g 41s 38c", "net": "+2g 88s 99c", "gold": "6g 25s",
                             "cash": "6g 75s", "pct": "43%", "left": "24s 40c"}
    assert pool["cut"] == "capacity reached · 24s 40c left"
    x = pool["first_excluded"]
    assert (x["item"], x["sells"], x["gold"], x["left"]) == ("Lesser Mana Potion", "today 18:00", "45s",
                                                             "needs 45s: not funded")


def test_D77_with_the_risk_budget_exhausted_one_block_replaces_the_list_and_the_tiles_stay():
    gold = [CharacterGold(mx.AMAYA, 143_000), CharacterGold(mx.BRUGAN, 104_000)]   # Amaya spent 6g 70s
    plan = mx.page_plan(gold, committed=108_800, paying_only=True)
    view = portfolio_view(mx.page_inputs(plan, gold))
    assert view["empty"] == {"title": "No new opportunities: risk budget exhausted (10g 67s 40c limit, 10g 88s committed)",
                             "text": "New suggestions come back as positions sell and free capital."}
    assert staged(mx.page_inputs(plan, gold))["tiles"][2]["value"] == "0c"                   # the tiles stay
    assert len(view["positions"]["rows"]) == 7                                                # and the positions
    alone = replace(mx.page_inputs(), plan=None, chars=(), positions=())
    nobody = portfolio_view(alone)
    assert nobody["empty"] == {"title": "No characters yet",
                               "text": "Log in once with the addon so AHSync knows your gold and professions."}
    assert staged(alone)["strip_free"] == "no characters yet" and nobody["pool"]["rows"] == []
    assert nobody["positions"]["foot"] == [["Capital committed 0c", ""], ["estimated profit on positions 0c", ""]]


def test_D79_at_40_percent_the_lesser_mana_potion_is_funded_and_the_rest_keep_their_reasons():
    inp = mx.page_inputs(mx.page_plan(risk=0.40), risk=0.40)
    view, st = portfolio_view(inp), staged(inp)
    assert [(t["label"], t["value"]) for t in st["tiles"][1:]] == [("Risk limit · 40%", "14g 23s 20c"),
                                                                  ("Remaining capacity", "10g 5s 20c")]
    assert "Lesser Mana Potion" in funded_items(inp)
    assert [(r["item"], r["status"]) for r in st["not_funded"]] == [
        ("Grunt's Bracers of Defense", "Required profession unavailable: Enchanting 150"),
        ("Greater Magic Essence", "Forecast too uncertain (1 week of data)"),
        ("Elixir of Fortitude", "Insufficient liquidity: 3/day, 40 planned")]
    assert view["risk"]["selected"] == 40 and view["pool"]["first_excluded"] is None
    assert view["pool"]["cut"] == "funded rows end here · 3g 35s 20c left"          # no row is left out for capacity
    assert sorted(funded_items(inp) + [r["item"] for r in st["not_funded"]]) == \
        sorted(row[0] for row in mx._ROWS)                                                # PF1: the same candidates


def test_a_real_plans_sell_stock_row_shows_its_post_price_and_skips_its_first_action():
    how = [1.0] * 168
    facts = SellFacts(2589, level=50, trend7=0.0, closes_30d=720, post_price=50, sold_per_day=60.0, listed_per_day=20.0,
                      ref_stack=20, how=tuple(how), sales_how=tuple(how), windows=(PlanWindow(6 * 24 + 17, 3, 6 * 24 + 18, 6),),
                      book=(), cur=50, cur_qty=2, vendor_sell=5, supply_now=200, conf=70)
    w = WeekInputs((Lot("Amaya-G", 2589, 20),), {2589: facts}, CraftWorld((), {}, craft.Market({}, {}, {}, {}), {}))
    monday = 345_600_000 + 3000 * 7 * DAY
    now = monday + 10 * HOUR
    plan = plans.plan(w, now)
    ids = tuple(f"a{i}" for i in range(len(plan.actions)))
    inp = PortfolioInputs(plan, (CharacterGold("Amaya-G", plans.RICH),), (), ids, {2589: ItemLook("Linen Cloth", 1)},
                          PortfolioSettings(), now)
    view = portfolio_view(inp)
    [row] = staged(inp)["staged"]["rows"]
    assert (row["item"], row["cells"]["strategy"], row["cells"]["each"], row["skip"]) == ("Linen Cloth", "Sell stock",
                                                                                          "50c", "a0")
    assert view["positions"]["rows"] == [] and view["empty"] is None and view["pool"]["total"]["rows"] == "1 row"


# ---------------------------------------------------------------- formatting and details

def test_moments_read_as_the_page_says_them():
    assert when_text(None, NOW, 0) == "—" and when_text(NOW, NOW, 0) == "now"
    assert when_text(mx.TONIGHT, NOW, 0) == "today 18:00" and when_text(mx.at(5, 18), NOW, 0) == "Sat 18:00"
    assert when_text(mx.TONIGHT, NOW, 7 * HOUR) == "Tue 01:00"                     # 18:00 UTC is tomorrow at +7 h


def ctx_of(capacity_left: int = 2440) -> _Ctx:
    """The mockup's accounting with a given capacity left."""
    return _Ctx(accounting(mx.chars(), [], 0.30), capacity_left, mx.page_inputs())


def excluded(reason: str, e: Eligibility | None = None, gold: int = 100, sale_ms: int | None = None) -> OppRow:
    """An excluded row with one batch."""
    c = Candidate("flip", 2589, mx.AMAYA, "-/now/now", 1, 1, gold_buys=gold, sale_ms=sale_ms)
    return OppRow("o", "Linen Cloth", "today", (c,), 1.0, reason, e)


@pytest.mark.parametrize("reason, e, detail", [
    ("Required profession unavailable: Enchanting 1", Eligibility("Enchanting", 1), "no character has Enchanting"),
    ("Required profession unavailable: Enchanting 1", None, ""),
    ("Forecast too stale (prices 30 h old)", None, "prices older than 24 h are not planned on; run AHSync to fetch newer ones"),
    ("Sales volume unknown", None, "neither the chance to sell nor the liquidity can be measured without a sales rate"),
    ("No listing left to price against", None, "nothing else is listed, and too few closes ground its price"),
    ("Insufficient liquidity: 3/day, 40 planned", None, "its windows' liquidity caps have no room left"),
    ("Missing materials: 2 Iron Bar", None, "no stock, no AH listing and no vendor sells it"),
    ("Resources already claimed: Linen Cloth (Copper Rod)", None, "a better funded row uses it first"),
    ("Insufficient gold (needs 1g, all characters hold 50s)", None, "all your characters together hold less"),
    ("Insufficient gold on Amaya (needs 1g, has 50s)", None, "your account could pay, but gold stays on its character"),
    ("Recommendation limit reached (20 of 20 today)", None, "the list is full of better rows"),
])
def test_every_reason_has_its_detail_line(reason, e, detail):
    assert reason_detail(excluded(reason, e), ctx_of()) == detail


def test_a_batch_bigger_than_the_whole_capacity_says_so():
    row = excluded("Exceeds risk tolerance (needs 10g, 24s 40c left)", gold=100_000)
    assert reason_detail(row, ctx_of()) == "it alone needs more than the whole remaining capacity (9g 42s)"


def test_forecast_details_name_closes_or_the_weeks_seen():
    assert uncertain_detail(None, None, 0) == ""
    assert uncertain_detail(Eligibility(window_closes=4), NOW, 0) == \
        "a forecast from 4 closes in 30 days is noise; a window sale needs 24"
    assert uncertain_detail(Eligibility(window_closes=1), NOW, 0).startswith("a forecast from 1 close in")
    assert uncertain_detail(Eligibility(untrusted_weeks=2), mx.at(2, 19), 0) == \
        "its Wednesday peak has been seen twice; a forecast needs 3 weeks"
    assert uncertain_detail(Eligibility(untrusted_weeks=0), None, 0) == "its peak has been seen 0 times; a forecast needs 3 weeks"
    row = excluded("Forecast too uncertain (2 weeks of data)", Eligibility(untrusted_weeks=2), sale_ms=mx.at(6, 19))
    assert reason_detail(row, ctx_of()) == "its Sunday peak has been seen twice; a forecast needs 3 weeks"


def test_each_is_the_buy_price_the_mat_gold_per_craft_or_a_known_post_price():
    flip = OppRow("o", "Linen Cloth", "today", (Candidate("flip", 1, "A-B", "-/now/now", 1, 3, gold_buys=100),), 1.0)
    craft_row = OppRow("o", "Rod", "today", (Candidate("craft", 1, "A-B", "-/-/now", 1, 2, gold_mats=5, gold_deposits=9),), 1.0)
    owned = OppRow("o", "Rod", "today", (Candidate("craft", 1, "A-B", "-/-/now", 1, 2),), 1.0)
    stock = OppRow("o", "Rod", "today", (Candidate("sell_stock", 1, "A-B", "-/-/now", 1, 2),), 1.0)
    assert (each_copper(flip), each_copper(craft_row), each_copper(owned), each_copper(stock)) == (33, 3, None, None)


def test_a_crafts_materials_name_each_source():
    c = Candidate("multistage", 6218, mx.AMAYA, "6217c+10938a/-/now", 1, 1, ((6217, 1), (10938, 1)))
    ctx = ctx_of()
    assert materials_text(c, ctx) == ["1 Copper Rod (craft)", "1 10938 (ah)"]
    assert materials_text(replace(c, strategy="flip"), ctx) == []


def test_a_losing_position_book_shows_a_negative_return():
    rows = (PositionView("p", mx.BRUGAN, 7920, "Listed", 1, 1, 30_000, 30_000, -1500.0, None, "listed · cheapest"),)
    inp = replace(mx.page_inputs(), positions=rows)
    view = portfolio_view(inp)
    assert view["positions"]["foot"][-1] == ["−4% on committed capital", "neg"]
    assert view["positions"]["rows"][0]["net_class"] == "neg" and "· 1 position ·" in view["positions"]["summary"]


def test_PF32_the_best_paying_row_names_the_minimum_only_when_every_paying_row_is_under_it():
    def alt(cand_id: str, net: float, reason: str):
        return SimpleNamespace(candidate=SimpleNamespace(cand_id=cand_id, expected_net=net), reason=reason)
    under = "Under the minimum profit (73s net, minimum 1g)"
    picks = (SimpleNamespace(cand_id="silk:1", name="Silk Cloth", opp_net=7300.0),
             SimpleNamespace(cand_id="silk:2", name="Silk Cloth", opp_net=7300.0),
             SimpleNamespace(cand_id="linen:1", name="Linen Cloth", opp_net=2030.0),
             SimpleNamespace(cand_id="dud:1", name="Dud", opp_net=-50.0))
    plan = SimpleNamespace(alternatives=(alt("linen:1", 2030, under), alt("silk:1", 4500, under),
                                         alt("silk:2", 2800, under), alt("dud:1", -50, "Insufficient liquidity: 1/day, 9 planned")),
                           picks=picks)
    assert under_minimum(plan, 10000) == ("Silk Cloth", 7300, 10000)     # the dud doesn't pay
    blocked = SimpleNamespace(alternatives=(*plan.alternatives, alt("x:1", 900, "Missing materials: 2 Iron Bar")),
                              picks=(*picks, SimpleNamespace(cand_id="x:1", name="X", opp_net=900.0)))
    assert under_minimum(blocked, 10000) is None                           # a paying row blocked otherwise
    assert under_minimum(None, 10000) is None
    assert under_minimum(SimpleNamespace(alternatives=(), picks=()), 10000) is None

