"""Tests for ahsync/engine/craft_plan.py: craft to sell later (SPEC §3.4C.3), invariant PL1 (through the plan)."""
from __future__ import annotations

from dataclasses import replace

from ahsync.engine import buy_timing, craft, craft_plan, plan
from ahsync.engine.craft_plan import CraftWorld
from ahsync.engine.portfolio import PortfolioSettings
from ahsync.engine.week import WeekInputs
from tests.support import plans
from ahsync.engine.plan import Lot, PlanSettings, PlanWindow, SellFacts
from tests.support.gen import cases

HOUR, DAY = 3_600_000, 86_400_000
MONDAY = 345_600_000 + 3000 * 7 * DAY
SAT, THU = 5, 3
NOW = MONDAY + 4 * DAY + 14 * HOUR            # Fri 14:00
BAR, ROD, RUNED, DUST = 2840, 6217, 6218, 10940
S = PlanSettings()
RICH = 100_000_000
SEED_PL1 = 4011


def product(key: int, level: int, peak_day: int = SAT, peak_hour: int = 18, **changes) -> SellFacts:
    """A product that peaks once a week (1.2×), sells 60/day, and others list 20."""
    how = [1.0] * 168
    how[peak_day * 24 + peak_hour] = 1.2
    base = SellFacts(key, level=level, trend7=0.0, closes_30d=720, post_price=level, sold_per_day=60.0, listed_per_day=20.0,
                     ref_stack=1, how=tuple(how), sales_how=tuple([1.0] * 168),
                     windows=(PlanWindow(peak_day * 24 + peak_hour - 1, 3, peak_day * 24 + peak_hour, 6),), book=(),
                     cur=level, cur_qty=2, vendor_sell=50, supply_now=20, conf=70)
    return replace(base, **changes)


ROD_RECIPE = craft.Recipe(2663, ROD, 1, 1, ((BAR, 2),), ("Brugan-G",))
RUNED_RECIPE = craft.Recipe(7421, RUNED, 1, 1, ((ROD, 1), (DUST, 1)), ("Amaya-G",))


def world(recipes=(ROD_RECIPE,), books=None, products=None) -> CraftWorld:
    """Copper Bars at 10s on the AH (40 of them), nothing owned."""
    by_product: dict = {}
    for r in recipes:
        by_product.setdefault(r.product, []).append(r)
    market = craft.Market(books if books is not None else {BAR: [(1000, 40.0)]}, {}, {}, {})
    return CraftWorld(tuple(recipes), by_product, market, products or {ROD: product(ROD, 4000)})



def chains(w: CraftWorld, now: int = NOW) -> list:
    """Every known recipe's chain with all the crafts that pay, as the plan realizes a fully funded craft candidate.

    Args:
        w: The craft world (its hold values and holders as given).
        now: Now.

    Returns:
        craft_plan.chain_actions of craft_option_for, per recipe by spell.
    """
    out = []
    for recipe in sorted(w.recipes, key=lambda r: r.spell):
        if recipe.product in w.products and recipe.crafters:
            option = craft_plan.craft_option_for(recipe, w, now, S)
            if option.crafts:
                out += craft_plan.chain_actions(recipe, option, w, {}, now, S)
    return out


def plan_world(w: CraftWorld, gold: dict, ps: PortfolioSettings | None = None, no_buy=frozenset()) -> list:
    """The portfolio plan of a craft world with no stock: what gets funded.

    Args:
        w: The craft world.
        gold: Character -> gold.
        ps: Portfolio settings; 100% risk tolerance by default.
        no_buy: Items never bought or crafted.

    Returns:
        The plan's actions.
    """
    return plans.actions(WeekInputs((), dict(w.products), w, no_buy), NOW, gold=gold, ps=ps)

def test_C7_an_ah_sourced_craft_buys_its_mats_first_then_crafts_then_posts():
    actions = chains(world())
    kinds = [(a.kind, a.key) for a in actions]
    assert kinds[:3] == [("buy", BAR), ("craft", ROD), ("post", ROD)]
    buy, made, post = actions[:3]
    assert buy.at_ms <= made.at_ms < post.at_ms and buy.chain == made.chain == post.chain == "craft:2663"
    assert buy.qty == 2 * made.qty and buy.price == 1000


def test_R26_a_crafted_rod_posts_now_while_its_window_is_early_and_only_slightly_better():
    def rod(weeks: int) -> SellFacts:
        """A rod whose Saturday peak is only 1.1× and backed by `weeks` weeks of data."""
        how = [1.0] * 168
        how[SAT * 24 + 18] = 1.1
        return product(ROD, 4000, how=tuple(how), windows=(PlanWindow(SAT * 24 + 17, 3, SAT * 24 + 18, weeks),))
    early = chains(world(products={ROD: rod(1)}))
    assert {a.window_start_ms for a in early if a.kind == "post"} == {None}             # +10% < +12.5%: post now
    trusted = chains(world(products={ROD: rod(6)}))
    assert {a.peak_ms for a in trusted if a.kind == "post"} == {MONDAY + SAT * DAY + 18 * HOUR}


def test_C20_a_chain_posts_the_units_it_crafted_not_the_units_of_its_last_mat_buy():
    ore = 2770
    smelt = craft.Recipe(2657, BAR, 1, 1, ((ore, 1),), ("Brugan-G",))           # 1 Copper Ore -> 1 Copper Bar
    w = world(recipes=(ROD_RECIPE,), books={BAR: [], ore: [(100, 6.0)]},     # no bars listed: 6 ore at 1c
              products={ROD: product(ROD, 4000, supply_now=6)})                 # others list 6 rods: cap 3
    w = replace(w, by_product={**w.by_product, BAR: [smelt]})
    actions = chains(w)
    buy = next(a for a in actions if a.kind == "buy")
    post = next(a for a in actions if a.kind == "post")
    assert (buy.key, buy.qty) == (ore, 6)                                       # 3 rods × 2 bars, smelted from ore
    assert post.qty == 3 and isinstance(post.qty, int)                          # the 3 rods crafted, not 6.0


def test_D10_a_craft_planned_now_has_a_linked_post_within_7_days():
    actions = chains(world())
    made = next(a for a in actions if a.kind == "craft")
    [post] = [a for a in actions if a.kind == "post"]
    assert made.at_ms == NOW + 60_000 and post.chain == made.chain and NOW <= post.at_ms < NOW + 7 * DAY


def test_D9_a_product_whose_only_window_is_past_the_plan_week_is_not_crafted_for_it():
    # The plan runs Fri 14:00 to next Fri 14:00. A Friday 15:00-18:00 window occurs today (inside) and next
    # Friday at 15:00 (after the plan ends): the post goes to today's, never to next Friday's.
    late = {ROD: product(ROD, 4000, 4, 16, post_price=None)}               # Fri 15-18 peak 16:00, nothing now
    actions = chains(world(products=late))
    assert [a.window_start_ms for a in actions if a.kind == "post"] == [MONDAY + 4 * DAY + 15 * HOUR]  # today's
    actions = chains(world(products={ROD: product(ROD, 4000, 4, 13, post_price=None)}))
    assert all(a.window_start_ms < NOW + 7 * DAY for a in actions if a.kind == "post")


def test_D14_a_craft_for_a_thursday_peak_is_made_before_its_thursday_11_00_post():
    products = {ROD: product(ROD, 4000, THU, 19)}
    actions = chains(world(products=products))
    made = next(a for a in actions if a.kind == "craft")
    post = next(a for a in actions if a.kind == "post")
    assert post.at_ms == MONDAY + 7 * DAY + THU * DAY + 11 * HOUR and made.at_ms < post.at_ms   # next Thu 11:00


def test_D22_mat_buys_and_mail_carry_no_net_the_craft_carries_the_chains_profit():
    recipes = (ROD_RECIPE, RUNED_RECIPE)
    books = {BAR: [(1000, 40.0)], ROD: [], DUST: [(300, 10.0)]}
    products = {ROD: product(ROD, 4000), RUNED: product(RUNED, 9000)}
    actions = chains(world(recipes, books, products))
    runed = [a for a in actions if a.chain == "craft:7421"]
    assert [a.kind for a in runed] == ["buy", "buy", "craft", "mail", "craft", "post"]
    assert all(a.net == 0 for a in runed if a.kind in ("buy", "mail") or (a.kind == "craft" and a.key == ROD))
    final = next(a for a in runed if a.kind == "craft" and a.key == RUNED)
    assert final.char_id == "Amaya-G" and final.net > 0
    mail = next(a for a in runed if a.kind == "mail")
    assert (mail.char_id, mail.key) == ("Brugan-G", ROD)                     # Brugan makes the rod, mails it to Amaya


def test_chains_spend_from_their_crafters_gold_and_stop_at_the_exposure_budget():
    crafts = plan_world(world(products={ROD: product(ROD, 4000, vendor_sell=0)}), {"Brugan-G": 4200})
    assert sum(a.qty for a in crafts if a.kind == "craft") == 2                # 2 × (2 × 10s of bars + the 1s deposit)
    poor = plan_world(world(products={ROD: product(ROD, 4000, vendor_sell=0)}), {"Brugan-G": 8000},
                      PortfolioSettings())                                    # 30% of 80s = 24s: one craft's 20s
    assert sum(a.qty for a in poor if a.kind == "craft") == 1
    market = craft_plan.consume(world().market, craft_plan.craft_option_for(ROD_RECIPE, world(), NOW, S, 3, None, 2))
    assert market.books[BAR] == [(1000, 36.0)]                               # the bought bars are gone for flips


def test_nothing_is_planned_without_a_paying_product_or_a_known_crafter():
    cheap = {ROD: product(ROD, 1500)}                                        # worth less than its 20s of bars
    assert chains(world(products=cheap)) == []
    nobody = craft.Recipe(2663, ROD, 1, 1, ((BAR, 2),), ())
    assert chains(world((nobody,))) == [] and plan_world(world((nobody,)), {"Brugan-G": RICH}) == []
    assert plan_world(world(), {"Brugan-G": RICH}, no_buy=frozenset({ROD})) == []
    full = {(ROD, w): 999.0 for w in [None, MONDAY + SAT * DAY + 17 * HOUR]}
    f = product(ROD, 4000)
    worth = craft_plan.product_value(f, ROD_RECIPE, plan.post_options(f, NOW, S), full, S)
    assert worth(1) == float("-inf")                                          # no room left: output worth nothing
    assert craft_plan.units_made(0, ROD_RECIPE) == 0 and craft_plan.units_made(3, ROD_RECIPE) == 3


def test_D41_a_chain_says_where_it_buys_each_mat():
    flux = 2880
    recipe = craft.Recipe(2663, ROD, 1, 1, ((BAR, 2), (flux, 1)), ("Brugan-G",))
    w = world(recipes=(recipe,))
    w = replace(w, market=craft.Market(w.market.books, {flux: 100}, {}, {}))
    actions = chains(w)
    buys = {a.key: a.source for a in actions if a.kind == "buy"}
    assert buys == {BAR: "ah", flux: "vendor"}
    assert craft_plan.buy_source(w.market, flux) == "vendor" and craft_plan.buy_source(w.market, BAR) == "ah"


def test_vendor_mats_are_bought_at_the_vendor_price():
    market = craft.Market({}, {BAR: 900}, {}, {})
    assert craft_plan.buy_terms(market, BAR, 2) == (900, 1800)
    assert craft_plan.buy_terms(craft.Market({BAR: [(1000, 1.0), (1100, 5.0)]}, {}, {}, {}), BAR, 2) == (1100, 2100)


def random_world(rng):
    """A random Copper Rod market and Brugan's gold.

    Args:
        rng: The seeded Random.

    Returns:
        (world, gold by character).
    """
    books = {BAR: [(rng.randint(500, 2500), float(rng.randint(0, 20))) for _ in range(rng.randint(0, 3))]}
    products = {ROD: product(ROD, rng.randint(1000, 8000), rng.randint(0, 6), rng.randint(1, 22),
                             supply_now=rng.choice([None, 0, 20, 200]))}
    return world(books=books, products=products), {"Brugan-G": rng.choice([0, 3000, RICH])}


def test_PL1_crafts_respect_budgets_never_start_before_now_and_always_have_a_post_within_7_days():
    for i, (w, gold) in enumerate(cases(SEED_PL1, random_world, 300)):
        actions = plan_world(w, gold, PortfolioSettings())
        assert sum(a.qty * a.price for a in actions if a.kind == "buy") <= gold["Brugan-G"], (SEED_PL1, i)
        assert all(a.at_ms >= NOW for a in actions), (SEED_PL1, i)
        for made in [a for a in actions if a.kind == "craft" and a.key == ROD]:
            posts = [a for a in actions if a.kind == "post" and a.chain == made.chain]
            assert len(posts) == 1 and posts[0].at_ms < NOW + 7 * DAY, (SEED_PL1, i)
            peak, post = posts[0].peak_ms, posts[0].at_ms
            assert peak is None or post == max(peak - S.post_lead_hours * HOUR, post) or post >= NOW, (SEED_PL1, i)


def test_an_intermediate_from_your_own_stock_buys_nothing_and_spent_gold_ends_later_chains():
    recipes = (ROD_RECIPE, RUNED_RECIPE)
    owned_bars = craft.Market({BAR: [], ROD: [], DUST: [(300, 10.0)]}, {}, {BAR: 2.0}, {BAR: 100.0})
    w = CraftWorld(recipes, {ROD: [ROD_RECIPE], RUNED: [RUNED_RECIPE]}, owned_bars,
                   {ROD: product(ROD, 4000), RUNED: product(RUNED, 9000)})
    runed = [a for a in chains(w) if a.chain == "craft:7421"]
    assert [(a.kind, a.key) for a in runed if a.kind == "buy"] == [("buy", DUST)]   # the rod's bars were yours
    two = (ROD_RECIPE, craft.Recipe(2664, RUNED, 1, 1, ((BAR, 2),), ("Brugan-G",)))
    products = {ROD: product(ROD, 4000, vendor_sell=0), RUNED: product(RUNED, 9000, vendor_sell=0)}
    actions = plan_world(world(two, products=products), {"Brugan-G": 2100})          # one craft's bars and 1s deposit
    assert [a.key for a in actions if a.kind == "craft"] == [RUNED]                  # the better one per copper


ESSENCE = 10938
RUNED_FULL = craft.Recipe(7421, RUNED, 1, 1, ((ROD, 1), (DUST, 1), (ESSENCE, 1)), ("Amaya-G",))


def bar_stock_world(owned: dict, hold: dict) -> CraftWorld:
    """C25/C26: Runed Copper Rods; no rods listed, Copper Bar 10s, dust 7s and essence 10s on the AH."""
    books = {BAR: [(1000, 40.0)], ROD: [], DUST: [(700, 10.0)], ESSENCE: [(1000, 10.0)]}
    return CraftWorld((ROD_RECIPE, RUNED_FULL), {ROD: [ROD_RECIPE], RUNED: [RUNED_FULL]},
                      craft.Market(books, {}, owned, hold), {RUNED: product(RUNED, 9000), ROD: product(ROD, 4000)})


def test_C25_stock_for_one_intermediate_is_used_once_then_its_mats_are_bought():
    w = bar_stock_world({BAR: 2.0}, {BAR: 500.0})
    option = craft.craft_option(RUNED_FULL, w.market, w.by_product, lambda n: n * 5605.0, max_crafts=3)
    assert option.profits == [5605.0 - 1000 - 1700, 5605.0 - 2000 - 1700, 5605.0 - 2000 - 1700]   # 67s 15c in all
    cut = craft_plan.craft_option_for(RUNED_FULL, w, NOW, S, max_crafts=3)
    actions = craft_plan.chain_actions(RUNED_FULL, cut, w, {}, NOW, S)
    assert {(a.char_id, a.key): a.qty for a in actions if a.kind == "buy"} == \
        {("Brugan-G", BAR): 4, ("Amaya-G", DUST): 3, ("Amaya-G", ESSENCE): 3}
    assert [(a.char_id, a.key, a.qty) for a in actions if a.kind in ("craft", "mail")] == \
        [("Brugan-G", ROD, 3), ("Brugan-G", ROD, 3), ("Amaya-G", RUNED, 3)]
    extra = craft_plan.intermediate_buys(cut)
    assert craft_plan.consume(w.market, cut, extra).owned[BAR] == 0.0           # no bar left for the next recipe
    held = {("Brugan-G", BAR): 2.0, ("Amaya-G", DUST): 1.0}
    assert craft_plan.chain_held(held, cut, {}) == {("Brugan-G", BAR): 0.0, ("Amaya-G", DUST): 1.0}


def test_C26_the_intermediate_step_crafts_only_what_your_stock_does_not_cover():
    w = bar_stock_world({BAR: 2.0, ROD: 1.0}, {BAR: 500.0, ROD: 0.0})
    cut = craft_plan.craft_option_for(RUNED_FULL, w, NOW, S, max_crafts=3)
    actions = craft_plan.chain_actions(RUNED_FULL, cut, w, {}, NOW, S)
    assert [(a.kind, a.char_id, a.key, a.qty) for a in actions if a.kind in ("craft", "mail")] == \
        [("craft", "Brugan-G", ROD, 2), ("mail", "Brugan-G", ROD, 2), ("craft", "Amaya-G", RUNED, 3)]
    assert {a.key: a.qty for a in actions if a.kind == "buy" and a.char_id == "Brugan-G"} == {BAR: 2}


def test_C8_a_mat_buy_that_got_half_its_units_re_plans_the_craft_for_what_you_have():
    first = chains(world(books={BAR: [(1000, 4.0)]}))
    assert [(a.kind, a.qty) for a in first if a.kind in ("buy", "craft")] == [("buy", 4), ("craft", 2)]
    # Only 2 of the 4 bars could be bought: you own 2 and the AH has none left.
    half = replace(world(books={BAR: []}), market=craft.Market({BAR: []}, {}, {BAR: 2.0}, {BAR: 0.0}))
    again = chains(half, now=NOW + HOUR)
    assert [(a.kind, a.qty) for a in again if a.kind in ("buy", "craft")] == [("craft", 1)]


def test_C14_a_rod_crafted_but_not_mailed_is_owned_stock_and_only_the_final_craft_is_re_planned():
    # Brugan crafted the rod; the mail to Amaya never happened. The rod is owned stock (account-wide).
    market = craft.Market({BAR: [(1000, 40.0)], DUST: [(700, 1.0)]}, {}, {ROD: 1.0}, {ROD: 0.0})   # 1 dust: 1 craft
    products = {RUNED: product(RUNED, 9000), ROD: product(ROD, 4000)}
    w = replace(world(recipes=(ROD_RECIPE, RUNED_RECIPE), products=products), market=market)
    actions = chains(w)
    runed = [a for a in actions if a.chain == "craft:7421"]
    assert [(a.kind, a.key, a.char_id) for a in runed if a.kind != "post"][:2] == [("buy", DUST, "Amaya-G"),
                                                                                   ("craft", RUNED, "Amaya-G")]
    assert not [a for a in runed if a.kind == "craft" and a.key == ROD]           # the rod is not crafted again


def test_C22_owned_mats_another_character_holds_are_mailed_to_the_crafter_gather_picks():
    from ahsync.engine import plan_views
    from ahsync.engine.plan_views import ItemLook
    from ahsync.recommend.plan import plan_rows
    from ahsync.recommend.plan_pages import view_actions
    both = craft.Recipe(2663, ROD, 1, 1, ((BAR, 2),), ("Amaya-G", "Brugan-G"))

    def plan(amaya: int, brugan: int) -> list:
        """The rod chain when Amaya and Brugan hold these Copper Bars and the AH lists none."""
        market = craft.Market({BAR: []}, {}, {BAR: float(amaya + brugan)}, {BAR: 100.0})
        w = replace(world((both,)), market=market, held={("Amaya-G", BAR): float(amaya), ("Brugan-G", BAR): float(brugan)})
        return chains(w)
    actions = plan(8, 6)
    [mail] = [a for a in actions if a.kind == "mail"]
    made = next(a for a in actions if a.kind == "craft")
    assert (made.char_id, made.qty) == ("Amaya-G", 7)                          # she holds the most of the 14 bars
    assert (mail.char_id, mail.to_char, mail.key, mail.qty) == ("Brugan-G", "Amaya-G", BAR, 6)
    assert mail.at_ms == made.at_ms - 60_000 and mail.chain == made.chain and mail.net == 0
    looks = {BAR: ItemLook("Copper Bar", 1), ROD: ItemLook("Copper Rod", 1, 70, 60.0, "ahf", 20)}
    shown = view_actions(actions, plan_rows(actions, "m", NOW), [])
    rows = {r["action"]: r for d in plan_views.week_view(shown, NOW, 0, looks, RICH)["days"] for r in d["rows"]}
    assert rows["craft"]["lines"][0] == "6 Copper Bar from Brugan · not mailed yet"
    assert (rows["mail"]["character"], rows["mail"]["note"]) == ("Brugan", "to Amaya · for crafting Copper Rod")
    flipped = plan(4, 10)                                                       # now Brugan holds the most
    [mail] = [a for a in flipped if a.kind == "mail"]
    assert (mail.char_id, mail.to_char, mail.qty) == ("Amaya-G", "Brugan-G", 4)
    assert {a.char_id for a in flipped if a.kind in ("craft", "post")} == {"Brugan-G"}
    assert not [a for a in plan(14, 0) if a.kind == "mail"]                     # she holds them all: no mail


def test_use_held_takes_the_crafters_own_units_first_then_the_mailed_ones():
    held = {("Amaya-G", BAR): 8.0, ("Brugan-G", BAR): 6.0, ("Cara-G", BAR): 1.0}
    left = craft_plan.use_held(held, "Amaya-G", {BAR: 12.0}, {BAR: (("Brugan-G", 4),)})
    assert left == {("Amaya-G", BAR): 0.0, ("Brugan-G", BAR): 2.0, ("Cara-G", BAR): 1.0}


def test_C24_the_crafts_are_funded_from_the_gold_of_the_crafter_gather_picks():
    both = craft.Recipe(2663, ROD, 1, 1, ((BAR, 2),), ("Amaya-G", "Brugan-G"))
    market = craft.Market({BAR: [(1000, 40.0)]}, {}, {}, {})                         # bars at 10s on the AH
    w = world((both,), products={ROD: product(ROD, 9000, supply_now=200, vendor_sell=0)})
    lots = (Lot("Brugan-G", BAR, 2),)                                                # Brugan holds the 2 owned bars
    result = plans.plan(WeekInputs(lots, {}, replace(w, market=replace(market, owned={BAR: 2.0}))), NOW,
                        gold={"Amaya-G": 100_000, "Brugan-G": 10_001})                # 10g and 1g 1c
    made = next(a for a in result.actions if a.kind == "craft")
    # Brugan's 1g 1c buys 10 bars and the rods' one post's 1c minimum deposit: with his 2 owned bars that is 6 crafts,
    # though Amaya's 10g could have bought more.
    assert (made.char_id, made.qty) == ("Brugan-G", 6)
    assert dict(result.selection.reserved) == {"Brugan-G": 10_001} and not [a for a in result.actions if a.kind == "mail"]
    assert {a.reason for a in result.alternatives} == {"Insufficient gold on Brugan (needs 20s, has 0c)"}


def test_C23_a_re_plan_while_the_bars_are_on_their_way_mails_and_buys_nothing_and_says_on_its_way():
    from ahsync.engine import plan_views
    from ahsync.engine.plan_chains import Arriving
    from ahsync.engine.plan_views import ItemLook
    from ahsync.engine.transit import Transit
    from ahsync.recommend.plan import plan_rows
    from ahsync.recommend.plan_pages import view_actions
    rod = craft.Recipe(2663, ROD, 1, 1, ((BAR, 2),), ("Amaya-G", "Brugan-G"))
    # Brugan mailed his 6 bars at 10:40; his bags no longer have them and Amaya's mailbox wasn't read since:
    # the 6 count as hers (state.owned_lots with transit, T22), next to the 8 in her bags. The AH lists bars too.
    on_way = Transit("Amaya-G", "Brugan-G", BAR, 6, NOW - 20 * 60_000)
    market = craft.Market({BAR: [(1000, 40.0)]}, {}, {BAR: 14.0}, {BAR: 100.0})
    w = replace(world((rod,), products={ROD: product(ROD, 4000, supply_now=14)}), market=market,   # others list 14: cap 7
                held={("Amaya-G", BAR): 14.0})
    actions = chains(w)
    assert [(a.kind, a.char_id, a.qty) for a in actions if a.kind != "post"] == [("craft", "Amaya-G", 7)]
    lost = replace(w, market=replace(market, owned={BAR: 8.0}), held={("Amaya-G", BAR): 8.0})   # without transit
    again = chains(lost)
    assert [(a.kind, a.qty) for a in again if a.kind == "buy"] == [("buy", 6)]               # it would buy them again
    looks = {BAR: ItemLook("Copper Bar", 1), ROD: ItemLook("Copper Rod", 1, 70, 60.0, "ahf", 20)}
    shown = view_actions(actions, plan_rows(actions, "m", NOW), [])
    arriving = Arriving((on_way,), {ROD: frozenset({BAR})})
    [row] = [r for d in plan_views.week_view(shown, NOW, 0, looks, RICH, arriving)["days"] for r in d["rows"]
             if r["action"] == "craft"]
    assert row["lines"][0] == "6 Copper Bar from Brugan · mailed Fri 13:40 · on its way"
    other = Arriving((replace(on_way, recipient="Cara-G"),), {ROD: frozenset({BAR})})     # not hers: no line
    [row] = [r for d in plan_views.week_view(shown, NOW, 0, looks, RICH, other)["days"] for r in d["rows"]
             if r["action"] == "craft"]
    assert not [line for line in row["lines"] if "on its way" in line]


def test_C27_a_crafts_sale_under_full_value_takes_only_what_the_buyers_take():
    from tests.support.portfolio_worlds import NOW, ROD, facts
    s = replace(PlanSettings(), post_value="full")
    rod = facts(ROD, 4001, supply_now=100, book=((4500, 1, 4, 100),), cur=4500, cur_qty=100, windows=())
    opts = plan.post_options(rod, NOW, s)                       # posting now: 8 h, 60 a day is 20 buyers, half 10
    assert craft_plan.best_sale(rod, opts, {}, 10, s) == (0, 10 * 4001 * 0.95, 1.0)   # 380 s 9 c 50
    assert craft_plan.best_sale(rod, opts, {}, 11, s) is None   # an 11th rod has no buyer


# Timed mat buys (SPEC §3.4B When mats are bought). Thick Leather's med7 is 1g 20s; it was last there 10 h ago.
G, SV = 10_000, 100
LEATHER, RUGGED, THREAD, KIT, KIT2 = 4304, 8170, 14341, 8173, 8174
TARGET, DEAR = 12_000, 13_500
KIT_RECIPE = craft.Recipe(10487, KIT, 1, 1, ((LEATHER, 20), (THREAD, 2)), ("Amaya-G",))


def leather_timing(cheapest: int = DEAR, hours_ago: int = 10) -> buy_timing.MatTiming:
    """Thick Leather's timing: med7 1g 20s, last cheap `hours_ago` hours ago, 6 returns of 5 h."""
    return buy_timing.MatTiming(TARGET, buy_timing.CheapFacts(NOW - hours_ago * HOUR, 6, 5), cheapest)


def leather_world(recipes=(KIT_RECIPE,), books=None, owned=None, timing=None, products=None) -> CraftWorld:
    """Armor kits from Thick Leather (20 listed at 1g 35s) and Rune Thread (vendor 50s), timed as given."""
    owned = owned or {}
    market = craft.Market(books if books is not None else {LEATHER: [(DEAR, 20.0)]}, {THREAD: 50 * SV}, owned,
                          {k: 5_000.0 for k in owned})
    by_product: dict = {}
    for r in recipes:
        by_product.setdefault(r.product, []).append(r)
    return CraftWorld(tuple(recipes), by_product, market,
                      products or {KIT: product(KIT, 400_000), KIT2: product(KIT2, 390_000)},
                      timing={LEATHER: leather_timing()} if timing is None else timing)


def untimed(actions: list) -> list:
    """The actions without anything timing adds."""
    return [replace(a, limit_price=None, buy_timing=None, cheap_times=None, cheap_wait_h=None, net_target=None)
            for a in actions]


def buys(actions: list) -> list:
    """(key, qty, price, target, timing, source) of each buy, sorted."""
    return sorted((a.key, a.qty, a.price, a.limit_price, a.buy_timing, a.source) for a in actions if a.kind == "buy")


def test_TB6_vendor_and_owned_mats_are_never_timed():
    timing = {LEATHER: leather_timing(), THREAD: buy_timing.MatTiming(4_000, buy_timing.CheapFacts(NOW - 10 * HOUR, 1, 1),
                                                                       6_000)}
    w = replace(leather_world(books={LEATHER: []}, owned={LEATHER: 20.0}, timing=timing), held={("Amaya-G", LEATHER): 20.0})
    assert buys(chains(w)) == [(THREAD, 2, 50 * SV, None, None, "vendor")]     # the leather is yours: no buy at all


def test_TB7_a_waiting_buy_is_shown_in_full_at_todays_numbers_with_its_gold():
    timed, plain = chains(leather_world()), chains(leather_world(timing={}))
    assert buys(timed) == [(LEATHER, 20, DEAR, TARGET, "w", "ah"), (THREAD, 2, 50 * SV, None, None, "vendor")]
    leather = next(a for a in timed if a.key == LEATHER)
    assert (leather.cheap_times, leather.cheap_wait_h) == (6, 5)
    assert [a.kind for a in timed] == ["buy", "buy", "craft", "post"]
    assert untimed(timed) == plain                                    # crafts, profit and gold as without timing
    assert sum(a.qty * a.price for a in timed if a.kind == "buy") == 28 * G   # 20 x 1g 35s + 2 x 50s


def test_TB8_the_rule_is_per_mat():
    recipe = craft.Recipe(10487, KIT, 1, 1, ((LEATHER, 20), (RUGGED, 8)), ("Amaya-G",))
    timing = {LEATHER: leather_timing(), RUGGED: buy_timing.MatTiming(2_000, buy_timing.CheapFacts(NOW, 2, 3), 1_500)}
    w = leather_world((recipe,), books={LEATHER: [(DEAR, 20.0)], RUGGED: [(1_500, 40.0)]}, timing=timing)
    assert buys(chains(w)) == [(LEATHER, 20, DEAR, TARGET, "w", "ah"), (RUGGED, 8, 1_500, None, None, "ah")]


def test_TB9_each_run_decides_again_from_the_prices_and_the_stock():
    cheap = leather_world(books={LEATHER: [(11_900, 20.0)]}, timing={LEATHER: leather_timing(11_900)})
    actions = chains(cheap)
    assert buys(actions)[0] == (LEATHER, 20, 11_900, None, None, "ah")
    assert all(a.net_target is None for a in actions)
    held = replace(leather_world(books={LEATHER: []}, owned={LEATHER: 20.0}), held={("Amaya-G", LEATHER): 20.0})
    assert [a.key for a in chains(held) if a.kind == "buy"] == [THREAD]


def ranked_chains(w: CraftWorld, first: craft.Recipe, second: craft.Recipe) -> tuple[list, list]:
    """One craft of each recipe, the second priced on the market the first left (as the plan ranks them)."""
    a = craft_plan.craft_option_for(first, w, NOW, S, max_crafts=1)
    left = replace(w, market=craft_plan.consume(w.market, a))
    b = craft_plan.craft_option_for(second, left, NOW, S, max_crafts=1)
    return craft_plan.chain_actions(first, a, w, {}, NOW, S), craft_plan.chain_actions(second, b, left, {}, NOW, S)


def test_TB10_one_decision_per_mat_and_each_chain_walks_its_own_levels():
    a = craft.Recipe(10487, KIT, 1, 1, ((LEATHER, 20),), ("Amaya-G",))
    b = craft.Recipe(10488, KIT2, 1, 1, ((LEATHER, 20),), ("Amaya-G",))
    first, second = ranked_chains(leather_world((a, b), books={LEATHER: [(DEAR, 20.0), (14_000, 20.0)]}), a, b)
    assert buys(first) == [(LEATHER, 20, DEAR, TARGET, "w", "ah")]          # A reserves 27g
    assert buys(second) == [(LEATHER, 20, 14_000, TARGET, "w", "ah")]       # B 28g: the same target


def test_TB11_an_intermediates_ah_mats_are_timed_and_the_profit_at_the_target_counts_them():
    w = replace(bar_stock_world({}, {}), timing={BAR: buy_timing.MatTiming(900, buy_timing.CheapFacts(NOW - HOUR, 1, 2),
                                                                         1_000)})
    actions = [a for a in chains(w) if a.chain == "craft:7421"]
    [bar] = [a for a in actions if a.kind == "buy" and a.key == BAR]
    [made] = [a for a in actions if a.kind == "craft" and a.key == RUNED]
    assert (bar.limit_price, bar.buy_timing) == (900, "w")
    assert made.net_target - made.net == bar.qty * (1_000 - 900)


def test_TB12_a_split_buy_takes_the_cheap_units_now_and_chains_take_them_in_rank_order():
    a = craft.Recipe(10487, KIT, 1, 1, ((LEATHER, 20),), ("Amaya-G",))
    b = craft.Recipe(10488, KIT2, 1, 1, ((LEATHER, 5),), ("Amaya-G",))
    w = leather_world((a, b), books={LEATHER: [(11_000, 5.0), (15_000, 25.0)]}, timing={LEATHER: leather_timing(11_000)})
    first, second = ranked_chains(w, a, b)
    assert buys(first) == [(LEATHER, 5, 11_000, None, None, "ah"), (LEATHER, 15, 15_000, TARGET, "w", "ah")]
    assert sum(x.qty * x.price for x in first if x.kind == "buy") == 5 * 11_000 + 15 * 15_000 == 28 * G
    [kit] = [x for x in first if x.kind == "craft"]
    assert kit.net_target - kit.net == 15 * (15_000 - TARGET)               # +4g 50s at the target
    assert buys(second) == [(LEATHER, 5, 15_000, TARGET, "w", "ah")]        # A took the cheap units; B still waits

def test_TB14_the_profit_at_the_target_is_todays_plus_the_saving_and_only_when_something_waits():
    [made] = [a for a in chains(leather_world()) if a.kind == "craft"]
    assert made.net_target - made.net == 20 * (DEAR - TARGET)              # 3g: 2g 10s today -> 5g 10s
    gave_up = chains(leather_world(timing={LEATHER: leather_timing(hours_ago=72)}))
    assert buys(gave_up)[0][3:5] == (TARGET, "g") and all(a.net_target is None for a in gave_up)


SEED_PI26 = 2612


def timed_world(rng):
    """random_world with Copper Bar's timing drawn too."""
    w, gold = random_world(rng)
    med7 = rng.randint(400, 2600)
    facts = buy_timing.CheapFacts(NOW - rng.randint(0, 100) * HOUR, rng.randint(0, 6), rng.randint(1, 9))
    cheapest = min((p for p, _ in w.market.books[BAR]), default=None)
    return w, replace(w, timing={BAR: buy_timing.MatTiming(med7, facts, cheapest)}), gold


def test_PI26_timing_marks_buys_and_changes_no_craft_profit_gold_or_claim():
    seen = {"w": 0, "g": 0, "split": 0}
    for i, (plain, timed, gold) in enumerate(cases(SEED_PI26, timed_world, 300)):
        a, b = plan_world(plain, gold, PortfolioSettings()), plan_world(timed, gold, PortfolioSettings())
        marks = [x.buy_timing for x in b if x.kind == "buy"]
        seen["w"] += "w" in marks
        seen["g"] += "g" in marks
        seen["split"] += None in marks and len(marks) > len([x for x in a if x.kind == "buy"])
        merged = {}
        for x in untimed(b):                    # a split buy is two actions of one buy: merge them to compare
            k = (x.kind, x.chain, x.key, x.char_id, x.at_ms)
            merged[k] = replace(x, qty=merged[k].qty + x.qty, price=max(merged[k].price, x.price)) if k in merged else x
        assert sorted(map(repr, merged.values())) == sorted(map(repr, a)), (SEED_PI26, i)
        assert all(x.net_target is None or x.net_target >= x.net for x in b), (SEED_PI26, i)
    assert min(seen.values()) > 0, seen                                    # waits, give-ups and splits all occurred


# ---------------------------------------------------------------- Cooldown stock (SPEC §3.4F.10, TB3)

CRYSTAL, THORIUM, FLUX, ARCANITE = 12363, 12359, 3466, 12360
GOLD = 10_000
TRANSMUTE = craft.Recipe(17187, ARCANITE, 1, 1, ((THORIUM, 1), (CRYSTAL, 1)), ("Amaya-G",), 172800, "transmute")


def stock_world(crystals, recipe=TRANSMUTE, vendor=None) -> tuple[craft.CraftOption, CraftWorld]:
    """Amaya's one transmute today and the world it leaves: bars at 1g; crystal med7 35g, bar med7 1g 10s."""
    books = {CRYSTAL: [(p, float(n)) for p, n in crystals], THORIUM: [(GOLD, 10.0)]}
    timing = {CRYSTAL: buy_timing.MatTiming(35 * GOLD, buy_timing.CheapFacts(0, 3, 6), crystals[0][0]),
              THORIUM: buy_timing.MatTiming(11 * GOLD // 10, buy_timing.CheapFacts(0, 5, 2), GOLD)}
    world = CraftWorld((recipe,), {}, craft.Market(books, vendor or {}, {}, {}), {}, timing=timing)
    option = craft.craft_option(recipe, world.market, {}, lambda n: n * 60 * GOLD)
    return replace(option, crafter="Amaya-G"), world


def test_a_vendor_mat_is_never_stocked_but_counts_in_whether_a_use_pays():
    flux = replace(TRANSMUTE, reagents=((CRYSTAL, 1), (FLUX, 1)))
    option, world = stock_world(((33 * GOLD, 10),), flux, {FLUX: 500})
    stock = craft_plan.stock_plan(flux, option, world, 60 * GOLD)
    assert [use.buys for use in stock.uses] == [((CRYSTAL, 1, 33 * GOLD, 33 * GOLD),)] * 3     # no flux bought ahead
    assert craft_plan.stock_plan(flux, option, world, 33 * GOLD + 500).uses == ()             # 33g + 5s: no pay


def test_stock_ends_where_the_book_runs_out_or_a_further_use_stops_paying():
    option, world = stock_world(((33 * GOLD, 2),))
    assert len(craft_plan.stock_plan(TRANSMUTE, option, world, 60 * GOLD).uses) == 1          # 2 crystals: today's + 1
    option, world = stock_world(((33 * GOLD, 2), (34 * GOLD, 10)))
    paying = craft_plan.stock_plan(TRANSMUTE, option, world, 34 * GOLD + 5_000)               # 34g 50s a use
    assert [use.gold for use in paying.uses] == [34 * GOLD]                                   # the 35g use does not pay
    assert craft_plan.stock_plan(TRANSMUTE, replace(option, crafts=0), world, 60 * GOLD) == craft_plan.Stock()
