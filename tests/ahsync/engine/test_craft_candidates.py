"""Tests for ahsync/engine/craft_candidates.py: Craft, Multistage and Disenchant candidates (SPEC §3.4D.3)."""
from __future__ import annotations

from dataclasses import replace

from ahsync.engine import buy_timing, craft, craft_candidates as crafting
from ahsync.engine.candidates import DeInfo, Opportunity, Universe
from ahsync.engine.craft_plan import CraftWorld
from ahsync.engine.plan import Lot
from ahsync.engine.eligibility import profession_detail, static_reason
from ahsync.engine.week import WeekInputs, prepare
from tests.support import plans
from tests.support.portfolio_worlds import (BAR, DAY, DUST, GLOVES, NAMES, NOW, ROD, ROD_RECIPE, RUNED, S,
                                            empty_world, facts, gen_inputs, opportunity, universe)


def test_PF2_every_disenchantable_item_is_a_candidate_whether_or_not_anyone_enchants():
    gloves = DeInfo(1, 1425.0, ((DUST, 1.2), (10938, 0.3)), ((800, 1),), 80)
    u = universe(empty_world(), gen_inputs(de={GLOVES: gloves}))
    opp = opportunity(u, f"disenchant:{GLOVES}:")
    [b] = opp.batches
    assert (b.candidate.strategy, b.candidate.expected_net, b.candidate.gold_needed) == ("disenchant", 625.0, 800)
    assert static_reason(b.eligibility, 7) == "Required profession unavailable: Enchanting 1"
    assert profession_detail(b.eligibility) == "no character has Enchanting"
    result = plans.plan(empty_world(), NOW, gold={"Amaya-G": plans.RICH}, de={GLOVES: gloves})
    assert result.actions == [] and result.selection.net == 0.0                # in no total and no action
    [alt] = result.alternatives
    assert alt.reason == "Required profession unavailable: Enchanting 1"
    able = plans.plan(empty_world(), NOW, gold={"Amaya-G": plans.RICH}, de={GLOVES: gloves},
                      skills={("Amaya-G", "Enchanting"): 1})
    assert [(a.kind, a.key, a.qty) for a in able.actions] == [("buy", GLOVES, 1), ("de", GLOVES, 1)]
    assert able.actions[0].net == 625.0 and (able.actions[1].at_ms, able.actions[1].net) == (NOW + 60_000, 0.0)


def test_a_disenchant_stops_at_the_first_auction_that_loses_and_claims_its_mats_capacity():
    gloves = DeInfo(1, 1425.0, ((DUST, 1.2),), ((800, 1), (1200, 1), (1500, 1)), 80)
    w = empty_world(facts={DUST: facts(DUST, 600, supply_now=200)})
    opp = opportunity(universe(w, gen_inputs(de={GLOVES: gloves})), f"disenchant:{GLOVES}:")
    assert [b.candidate.expected_net for b in opp.batches] == [625.0, 225.0]   # the 15s auction would lose 75c
    assert (f"cap:{DUST}:now", 2) in opp.batches[0].claims                      # 1.2 dust, rounded up
    assert universe(w, gen_inputs(de={GLOVES: replace(gloves, auctions=((2000, 1),))})).opportunities == []



def test_PF4_two_routes_to_one_output_are_alternatives_only_one_is_funded():
    ore = 2770
    smelt = craft.Recipe(2657, BAR, 1, 1, ((ore, 1),), ("Brugan-G",))
    market = craft.Market({BAR: [(1000, 40.0)], ore: [(100, 40.0)]}, {}, {}, {})
    world = CraftWorld((ROD_RECIPE, smelt), {ROD: [ROD_RECIPE], BAR: [smelt]}, market,
                       {ROD: facts(ROD, 4000, supply_now=200)})
    u = universe(empty_world(world=world, facts={ROD: facts(ROD, 4000, supply_now=200)}))
    routes = [o for o in u.opportunities if f":{ROD}:" in o.opp]
    assert sorted(o.opp.split(":")[0] for o in routes) == ["craft", "multistage"]          # bars bought, or smelted
    shared = f"cap:{ROD}:route2663"
    assert u.resources[shared].limit == 1 and all((shared, 1) in o.batches[0].claims for o in routes)
    result = plans.plan(empty_world(world=world, facts={ROD: facts(ROD, 4000, supply_now=200)}), NOW, names=NAMES)
    assert len({a.chain for a in result.actions if a.kind == "craft" and a.key == ROD}) == 1
    assert any(a.reason.startswith("Resources already claimed: Copper Rod capacity (") for a in result.alternatives)


def test_R28_a_craft_posted_now_into_an_empty_book_on_thin_data_has_no_grounded_price():
    def rods(rod) -> WeekInputs:
        """Brugan's 6 bars and the Copper Rod recipe, the rod's facts as given."""
        market = craft.Market({BAR: []}, {}, {BAR: 6.0}, {})
        world = CraftWorld((ROD_RECIPE,), {ROD: [ROD_RECIPE]}, market, {ROD: rod})
        return WeekInputs((Lot("Brugan-G", BAR, 6),), {BAR: facts(BAR, 1000, windows=()), ROD: rod}, world)
    thin = facts(ROD, 4000, supply_now=200, windows=(), closes_30d=4)          # nobody lists a rod: book empty
    made = opportunity(universe(rods(thin)), f"craft:{ROD}:")
    assert {static_reason(b.eligibility, 7) for b in made.batches} == {"No listing left to price against"}
    listed = replace(thin, book=((4500, 1, 1, 2),))                           # a rod at 45s grounds the undercut
    assert {static_reason(b.eligibility, 7) for b in opportunity(universe(rods(listed)), f"craft:{ROD}:").batches} \
        == {None}
    stock = opportunity(universe(rods(thin)), f"sell_stock:{BAR}:")           # stock you own still posts
    assert {static_reason(b.eligibility, 7) for b in stock.batches} == {None}


def test_PF7_your_bars_are_offered_to_both_the_post_and_the_craft_and_go_to_the_craft():
    market = craft.Market({BAR: []}, {}, {BAR: 6.0}, {})
    world = CraftWorld((ROD_RECIPE,), {ROD: [ROD_RECIPE]}, market, {ROD: facts(ROD, 4000, supply_now=200)})
    w = WeekInputs((Lot("Brugan-G", BAR, 6),), {BAR: facts(BAR, 1000, windows=()), ROD: facts(ROD, 4000)}, world)
    u = universe(w)
    post, made = opportunity(u, f"sell_stock:{BAR}:"), opportunity(u, f"craft:{ROD}:")
    assert all((f"own:Brugan-G:{BAR}", 1) in b.claims for b in post.batches)
    assert sum(units for b in made.batches for rid, units in b.claims if rid == f"own:Brugan-G:{BAR}") == 6
    result = plans.plan(w, NOW, names=NAMES)
    assert sum(a.qty for a in result.actions if a.kind == "craft") == 3        # the bars go to 3 rods
    assert not [a for a in result.actions if a.key == BAR and a.kind == "post"]
    assert {a.reason for a in result.alternatives} == {"Resources already claimed: 1 Copper Bar (Copper Rod)"}


def test_PF12_a_crafting_chain_with_its_mail_is_one_multistage_candidate_funded_whole():
    rune = craft.Recipe(7421, RUNED, 1, 1, ((ROD, 1), (DUST, 1)), ("Amaya-G",))
    market = craft.Market({BAR: [(1000, 40.0)], DUST: [(300, 10.0)]}, {}, {}, {})
    world = CraftWorld((ROD_RECIPE, rune), {ROD: [ROD_RECIPE], RUNED: [rune]}, market,
                       {ROD: facts(ROD, 1500), RUNED: facts(RUNED, 9000)})
    w = empty_world(world=world, facts={ROD: facts(ROD, 1500), RUNED: facts(RUNED, 9000)})
    opp = opportunity(universe(w), f"multistage:{RUNED}:")
    assert opp.batches[0].candidate.char_id == "Amaya-G"
    chain = opp.realize(1)
    assert [a.kind for a in chain] == ["buy", "buy", "craft", "mail", "craft", "post"]
    assert sum(1 for a in chain if a.net) == 2 and {a.net for a in chain if a.net} == {opp.batches[0].candidate.expected_net}
    funded = plans.plan(w, NOW)
    runed = [a for a in funded.actions if a.chain == "craft:7421"]
    assert [a.kind for a in runed][:4] == ["buy", "buy", "craft", "mail"]      # every step, never one alone


def test_owned_mats_are_split_crafter_first_then_by_biggest_holder():
    held = {("Amaya-G", BAR): 2.0, ("Brugan-G", BAR): 5.0, ("Cara-G", BAR): 5.0}
    assert crafting.owned_split(10, BAR, "Amaya-G", held) == {"Amaya-G": 2, "Brugan-G": 5, "Cara-G": 3}
    assert crafting.owned_split(0, BAR, "Amaya-G", held) == {}


def test_routes_are_exclusive_only_when_there_are_two():
    u = Universe([], {})
    one = Opportunity("a", "A", (), lambda n: [])
    assert crafting.exclusive([one], "cap:1:route1", 1, gen_inputs(), u) == [one] and u.resources == {}


def test_an_opportunity_seen_twice_is_kept_once():
    twin = craft.Recipe(2664, ROD, 1, 1, ((BAR, 2),), ("Brugan-G",))          # the same product from the same mats
    market = craft.Market({BAR: [(1000, 40.0)]}, {}, {}, {})
    world = CraftWorld((ROD_RECIPE, twin), {ROD: [ROD_RECIPE, twin]}, market, {ROD: facts(ROD, 4000, supply_now=200)})
    u = universe(empty_world(world=world, facts={ROD: facts(ROD, 4000)}))
    ids = [b.candidate.cand_id for o in u.opportunities for b in o.batches]
    assert len(ids) == len(set(ids)) and len([o for o in u.opportunities if f":{ROD}:" in o.opp]) == 1


def test_a_lower_ranked_recipe_finds_its_mats_taken_by_a_better_one():
    other = craft.Recipe(2700, RUNED, 1, 1, ((BAR, 2),), ("Brugan-G",))
    market = craft.Market({BAR: [(1000, 2.0)]}, {}, {}, {})                  # bars for one craft only
    world = CraftWorld((ROD_RECIPE, other), {ROD: [ROD_RECIPE], RUNED: [other]}, market,
                       {ROD: facts(ROD, 4000), RUNED: facts(RUNED, 3000)})
    u = universe(empty_world(world=world, facts={ROD: facts(ROD, 4000), RUNED: facts(RUNED, 3000)}))
    assert [o.opp.split(":")[1] for o in u.opportunities if o.opp.startswith("craft")] == [str(ROD)]


def test_an_intermediate_claims_its_own_mats_owned_or_bought_but_never_vendor_ones():
    ore, flux = 2770, 2880
    smelt = craft.Recipe(2657, BAR, 1, 1, ((ore, 1), (flux, 1)), ("Brugan-G",))
    by_product = {BAR: [smelt], ROD: [ROD_RECIPE]}
    stock = craft.Market({BAR: []}, {}, {ore: 2.0, flux: 2.0}, {ore: 0.0, flux: 0.0})
    option = craft.craft_option(ROD_RECIPE, stock, by_product, lambda n: n * 5000.0, max_crafts=1)
    assert crafting.mats_used(option, 1) == ({("Brugan-G", ore): 2.0, ("Brugan-G", flux): 2.0}, {})
    bought = craft.Market({BAR: [], ore: [(100, 5.0)]}, {flux: 10}, {}, {})
    option = craft.craft_option(ROD_RECIPE, bought, by_product, lambda n: n * 5000.0, max_crafts=1)
    assert crafting.mats_used(option, 1) == ({}, {ore: 2.0})                         # the flux comes from a vendor


def test_C25_each_craft_claims_the_intermediate_mats_it_really_uses():
    essence = 10938
    runed = craft.Recipe(7421, RUNED, 1, 1, ((ROD, 1), (DUST, 1), (essence, 1)), ("Amaya-G",))
    market = craft.Market({BAR: [(1000, 40.0)], ROD: [], DUST: [(700, 10.0)], essence: [(1000, 10.0)]}, {},
                          {BAR: 2.0}, {BAR: 500.0})
    option = craft.craft_option(runed, market, {ROD: [ROD_RECIPE], RUNED: [runed]}, lambda n: n * 5605.0, max_crafts=3)
    brugan = ROD_RECIPE.crafters[0]
    assert crafting.mats_used(option, 1) == ({(brugan, BAR): 2.0}, {DUST: 1.0, essence: 1.0})
    assert crafting.mats_used(option, 3) == ({(brugan, BAR): 2.0}, {BAR: 4.0, DUST: 3.0, essence: 3.0})


def test_C25_stock_an_intermediate_used_is_gone_for_a_later_recipe():
    essence = 10938
    runed = craft.Recipe(7421, RUNED, 1, 1, ((ROD, 1), (DUST, 1), (essence, 1)), ("Amaya-G",))
    gloves = craft.Recipe(2700, GLOVES, 1, 1, ((BAR, 2),), ("Brugan-G",))
    market = craft.Market({BAR: [], ROD: [], DUST: [(700, 10.0)], essence: [(1000, 10.0)]}, {}, {BAR: 2.0}, {BAR: 500.0})
    products = {RUNED: facts(RUNED, 9000, supply_now=200), GLOVES: facts(GLOVES, 4000, supply_now=200)}
    world = CraftWorld((ROD_RECIPE, runed, gloves), {ROD: [ROD_RECIPE], RUNED: [runed], GLOVES: [gloves]}, market,
                       products)
    u = universe(empty_world(world=world, facts=dict(products)))
    made = {o.opp.split(":")[1] for o in u.opportunities if o.opp.split(":")[0] in ("craft", "multistage")}
    assert made == {str(RUNED)}                     # the 2 bars went into the rod; the gloves find none


def test_reusing_a_ranking_option_whose_mats_nobody_took_changes_nothing(monkeypatch):
    other = craft.Recipe(2700, RUNED, 1, 1, ((DUST, 1),), ("Brugan-G",))      # its dust is nobody else's
    market = craft.Market({BAR: [(1000, 40.0)], DUST: [(300, 10.0)]}, {}, {}, {})
    world = CraftWorld((ROD_RECIPE, other), {ROD: [ROD_RECIPE], RUNED: [other]}, market,
                       {ROD: facts(ROD, 4000, supply_now=200), RUNED: facts(RUNED, 3000, supply_now=200)})
    w = empty_world(world=world, facts={ROD: facts(ROD, 4000, supply_now=200), RUNED: facts(RUNED, 3000, supply_now=200)})
    view = lambda u: [(b.candidate.cand_id, b.candidate.expected_net, b.claims)                      # noqa: E731
                      for o in u.opportunities for b in o.batches]
    reused = view(universe(w))
    monkeypatch.setattr(crafting, "mat_closure", lambda *_a: set(range(100_000)))      # never reuse
    assert view(universe(w)) == reused and len(reused) > 2


def test_a_recipes_mat_closure_follows_your_recipes_to_the_depth_limit():
    smelt = craft.Recipe(2657, BAR, 1, 1, ((2770, 1), (DUST, 1)), ("Brugan-G",))
    rod = craft.Recipe(2663, ROD, 1, 1, ((BAR, 2), (DUST, 1)), ("Brugan-G",))
    world = CraftWorld((rod, smelt), {ROD: [rod], BAR: [smelt]}, craft.Market({}, {}, {}, {}), {})
    assert crafting.mat_closure(rod, world, 3) == {BAR, DUST, 2770}           # dust reached twice, counted once
    assert crafting.mat_closure(rod, world, 1) == {BAR, DUST}                 # no deeper than the limit


FIRE, EARTH, WATER, UNDEATH = 7078, 7076, 7080, 12808       # Essences of Fire, Earth, Water and Undeath
TRANSMUTES = (craft.Recipe(17560, EARTH, 1, 1, ((FIRE, 1),), ("Amaya-G",), 86400, "transmute"),
              craft.Recipe(17563, WATER, 1, 1, ((UNDEATH, 1),), ("Amaya-G",), 86400, "transmute"))
ESSENCES = {FIRE: "Essence of Fire", EARTH: "Essence of Earth", WATER: "Essence of Water", UNDEATH: "Essence of Undeath"}


def transmute_world(crafters=("Amaya-G",)) -> WeekInputs:
    """Fire to Earth and Undeath to Water, known by the crafters; every mat on the AH, both products selling well."""
    recipes = tuple(replace(r, crafters=crafters) for r in TRANSMUTES)
    market = craft.Market({FIRE: [(1000, 500.0)], UNDEATH: [(1000, 500.0)]}, {}, {}, {})
    sells = {EARTH: facts(EARTH, 24000, supply_now=200), WATER: facts(WATER, 30000, supply_now=200)}
    return empty_world(world=CraftWorld(recipes, {}, market, sells), facts=sells)


def transmutes(result) -> list[tuple[str, int, int]]:
    """The plan's transmute crafts as (crafter, product, qty)."""
    return [(a.char_id, a.key, a.qty) for a in result.actions if a.kind == "craft" and a.key in (EARTH, WATER)]


def test_CD36_one_transmute_per_alchemist_in_all_the_better_one_the_rest_alternatives():
    result = plans.plan(transmute_world(), NOW, names=ESSENCES)
    assert transmutes(result) == [("Amaya-G", WATER, 1)]                          # one in all, Water pays more
    assert any(a.reason.startswith("Resources already claimed: Amaya's transmute cooldown (")
               for a in result.alternatives)
    before = plans.plan(replace(transmute_world(), world=replace(transmute_world().world, recipes=tuple(
        replace(r, cooldown_s=None, cooldown_group=None) for r in transmute_world().world.recipes))), NOW, names=ESSENCES)
    assert sum(q for _, _, q in transmutes(before)) > 2                             # no cooldown: no limit


def test_CD37_a_crafter_whose_cooldown_is_not_ready_now_is_left_out_another_ready_one_crafts():
    later = plans.plan(transmute_world(), NOW, names=ESSENCES, cooldown_ready={("Amaya-G", "transmute"): NOW + DAY})
    assert transmutes(later) == [] and not any("transmute" in a.reason for a in later.alternatives)
    past = plans.plan(transmute_world(), NOW, names=ESSENCES, cooldown_ready={("Amaya-G", "transmute"): NOW - DAY})
    assert transmutes(past) == [("Amaya-G", WATER, 1)]
    both = plans.plan(transmute_world(("Amaya-G", "Tessa-G")), NOW, names=ESSENCES,
                      cooldown_ready={("Amaya-G", "transmute"): NOW + DAY})
    assert transmutes(both) == [("Tessa-G", WATER, 1)]


# ---------------------------------------------------------------- Mats for a cooldown (SPEC §3.4F.10, TB3)

G, HOUR = 10_000, 3_600_000
CRYSTAL, THORIUM, ARCANITE, LEGIONITE = 12363, 12359, 12360, 990001
ARCANITE_RECIPE = craft.Recipe(17187, ARCANITE, 1, 1, ((THORIUM, 1), (CRYSTAL, 1)), ("Amaya-G",), 172800, "transmute")
STONES = {CRYSTAL: "Arcane Crystal", THORIUM: "Thorium Bar", ARCANITE: "Arcanite Bar", ROD: "Copper Rod", BAR: "Copper Bar"}


def mat_facts(key: int, level: int, rows: tuple) -> object:
    """A mat on the AH: no selling window (no flip), no deposit, its listings as the book."""
    return facts(key, level, windows=(), vendor_sell=0, book=tuple((p, 1, 1, n) for p, n in rows))


def arcanite_world(crystals=((33 * G, 10),), held=0, worth=60 * G, seen=NOW - 10 * HOUR, recipes=(ARCANITE_RECIPE,),
                   more=None) -> WeekInputs:
    """CD43's world: Amaya transmutes Arcanite (1 crystal + 1 bar), crystal med7 34g, bar med7 1g 10s, bars at 1g.

    A held unit is worth a little under its listing (level less the cut), so today's craft uses Amaya's own first.

    Args:
        crystals: (price, units) listings of Arcane Crystal.
        held: Crystals and bars Amaya holds, each.
        worth: Arcanite's price level, copper (one use's output is worth a little under it).
        seen: When a crystal was last at or under its median.
        recipes: The recipes Amaya knows.
        more: Extra (books, facts) to add, e.g. another recipe's mat and product.
    """
    bars = ((1 * G, 10),)
    books = {CRYSTAL: [(p, float(n)) for p, n in crystals], THORIUM: [(p, float(n)) for p, n in bars]}
    sells = {r.product: facts(r.product, worth, supply_now=200, vendor_sell=0) for r in recipes}
    known = {CRYSTAL: mat_facts(CRYSTAL, 34 * G, crystals), THORIUM: mat_facts(THORIUM, 1 * G, bars), **sells}
    extra_books, extra_facts = more or ({}, {})
    timing = {CRYSTAL: buy_timing.MatTiming(34 * G, buy_timing.CheapFacts(seen, 3, 6), min(p for p, _ in crystals)),
              THORIUM: buy_timing.MatTiming(11 * G // 10, buy_timing.CheapFacts(NOW, 5, 2), 1 * G)}
    owned = {CRYSTAL: float(held), THORIUM: float(held)} if held else {}
    market = craft.Market({**books, **extra_books}, {}, owned, {})
    world = CraftWorld(recipes, {}, market, {**sells, **{k: f for k, f in extra_facts.items() if k == ROD}},
                       timing=timing)
    lots = (Lot("Amaya-G", CRYSTAL, held), Lot("Amaya-G", THORIUM, held)) if held else ()
    return WeekInputs(lots, {**known, **extra_facts}, world)


def buys_of(result) -> list[tuple[int, int, int | None, int | None]]:
    """The plan's buys as (mat, units, target, stock uses), by mat then stock."""
    return sorted(((a.key, a.qty, a.limit_price, a.stock_uses) for a in result.actions if a.kind == "buy"),
                  key=lambda b: (b[0], b[3] or 0))


def arcanite_row(result) -> tuple[int, float]:
    """The funded Arcanite opportunity's (mat gold, net): its batches summed, as the row shows them (no deposit)."""
    mine = [c for c in result.funded if c.key == ARCANITE]
    return sum(c.gold_mats for c in mine), sum(c.expected_net for c in mine)


def test_CD43_a_cooldowns_next_use_never_waits_and_a_dear_mat_is_not_stocked():
    result = plans.plan(arcanite_world(crystals=((36 * G, 10),)), NOW, names=STONES)
    assert buys_of(result) == [(THORIUM, 1, None, None), (CRYSTAL, 1, None, None)]      # now, at 36g, no target
    assert [a.key for a in result.actions if a.kind == "craft"] == [ARCANITE]
    [craft_action] = [a for a in result.actions if a.kind == "craft"]
    assert craft_action.net_target is None                                            # one profit


def test_CD44_cheap_mats_are_stocked_for_the_next_3_uses_with_no_profit():
    result = plans.plan(arcanite_world(), NOW, names=STONES)
    assert buys_of(result) == [(THORIUM, 1, None, None), (THORIUM, 3, None, 3), (CRYSTAL, 1, None, None),
                               (CRYSTAL, 3, None, 3)]
    gold, net = arcanite_row(result)
    [first] = [c for c in result.funded if c.key == ARCANITE and c.batch == 1]
    assert gold == 136 * G and net == first.expected_net                              # Cost 136g; Net the craft's alone
    assert [c.out_qty for c in result.funded if c.key == ARCANITE] == [1, 0, 0, 0]
    stock = [a for a in result.actions if a.stock_uses]
    assert {a.chain for a in stock} == {a.chain for a in result.actions if a.kind == "craft"}   # lines under the craft


def test_CD45_held_mats_count_and_mats_held_for_4_uses_buy_nothing_and_post_none():
    one = plans.plan(arcanite_world(held=1), NOW, names=STONES)
    assert buys_of(one) == [(THORIUM, 3, None, 3), (CRYSTAL, 3, None, 3)]           # today's craft uses her own
    four = plans.plan(arcanite_world(held=4), NOW, names=STONES)
    assert buys_of(four) == [] and [a.key for a in four.actions if a.kind == "craft"] == [ARCANITE]
    assert not [a for a in four.actions if a.kind == "post" and a.key in (CRYSTAL, THORIUM)]
    assert sorted((a.kind, a.key, a.qty) for a in four.actions if a.key in (CRYSTAL, THORIUM)) == [
        ("hold", THORIUM, 3), ("hold", CRYSTAL, 3)]                                   # kept for the next 3 uses


def test_CD46_stock_comes_only_from_listings_at_or_under_the_median_and_only_while_a_use_pays():
    two = plans.plan(arcanite_world(crystals=((33 * G, 2), (36 * G, 10))), NOW, names=STONES)
    assert buys_of(two) == [(THORIUM, 1, None, None), (THORIUM, 1, None, 1), (CRYSTAL, 1, None, None),
                            (CRYSTAL, 1, None, 1)]                                    # 1 more use, not 3
    poor = plans.plan(arcanite_world(worth=30 * G), NOW, names=STONES)
    assert buys_of(poor) == [] and not [a for a in poor.actions if a.kind == "craft"]


def test_CD47_stock_is_funded_last_from_the_gold_left():
    rod = craft.Recipe(2663, ROD, 1, 1, ((BAR, 2),), ("Amaya-G",))
    more = ({BAR: [(25_000, 2.0)]}, {BAR: mat_facts(BAR, 30_000, ((25_000, 2),)),
                                     ROD: facts(ROD, 40 * G, supply_now=200, vendor_sell=0)})
    world = arcanite_world(recipes=(ARCANITE_RECIPE, rod), more=more)
    poor = plans.plan(world, NOW, gold={"Amaya-G": 40 * G}, names=STONES)
    assert sorted(a.key for a in poor.actions if a.kind == "craft") == [ROD, ARCANITE]
    assert not [a for a in poor.actions if a.stock_uses]
    assert "Insufficient gold on Amaya (needs 34g, has 99s 98c)" in [a.reason for a in poor.alternatives]
    richer = plans.plan(world, NOW, gold={"Amaya-G": 80 * G}, names=STONES)
    assert sorted((a.key, a.qty) for a in richer.actions if a.stock_uses) == [(THORIUM, 1), (CRYSTAL, 1)]
    assert "Insufficient gold on Amaya (needs 34g, has 6g 99s 98c)" in [a.reason for a in richer.alternatives]


def test_CD48_a_cooldown_that_allows_4_or_more_uses_a_plan_has_no_stock_rule():
    fire = replace(ARCANITE_RECIPE, cooldown_s=600, cooldown_group=None)               # 10 minutes: 12 uses a plan
    result = plans.plan(arcanite_world(recipes=(fire,)), NOW, names=STONES)
    assert not [a for a in result.actions if a.stock_uses]
    assert [a.qty for a in result.actions if a.kind == "craft"] == [10]               # every cheap crystal, as CD34


def test_CD49_one_shared_cooldown_stocks_once_and_a_give_up_is_not_cheap():
    legionite = craft.Recipe(1317279, LEGIONITE, 1, 1, ((THORIUM, 1), (CRYSTAL, 1)), ("Amaya-G",), 172800, "transmute")
    both = plans.plan(arcanite_world(recipes=(ARCANITE_RECIPE, legionite)), NOW, names=STONES)
    [made] = [a for a in both.actions if a.kind == "craft"]
    assert {a.chain for a in both.actions if a.stock_uses} == {made.chain}            # only the funded transmute
    assert sum(a.qty for a in both.actions if a.stock_uses and a.key == CRYSTAL) == 3
    late = plans.plan(arcanite_world(crystals=((36 * G, 10),), seen=NOW - 80 * HOUR), NOW, names=STONES)
    assert buys_of(late) == [(THORIUM, 1, None, None), (CRYSTAL, 1, None, None)]
