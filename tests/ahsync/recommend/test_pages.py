"""Tests for ahsync/recommend/pages.py: pages from intelligence plus state only (AR3)."""
from __future__ import annotations

from dataclasses import replace

import pytest

from ahsync.config import Config
from ahsync.db.sqlite import Database
from ahsync.history.reads import ItemInfo
from ahsync.intel.contract import ItemIntel
from ahsync.recommend.pages import craft_page, disenchant_page
from tests.support.fake_clock import FakeClock

M = "forever.pvp.horde.us"
NOW = 20_000 * 86_400_000
BAR, ROD, DUST, GLOVES = 2840, 6217, 10940, 4239
ITEMS = {BAR: ItemInfo(BAR, "Copper Bar", 1, 10, 7, None, 10, 20), ROD: ItemInfo(ROD, "Copper Rod", 1, 15, 7, None, 50, 20),
         DUST: ItemInfo(DUST, "Strange Dust", 1, 20, 7, None, 20, 20),
         GLOVES: ItemInfo(GLOVES, "Embossed Leather Gloves", 2, 25, 4, None, 100, 1)}


def intel(key: int, cur: int, qty: int, sold: float | None, sell_value: float | None) -> ItemIntel:
    """A minimal item intelligence record."""
    return ItemIntel(key, cur, qty, 3_600_000, cur, cur, cur, cur, 0.0, sold, 0.0 if sold else None, sold,
                     "ahf" if sold else None, {"ahf": 7} if sold else {}, cur, 1, 1.0 if sold else 0.25,
                     sold is None, sell_value, 80, qty, None, ())


STATS = {BAR: intel(BAR, 1000, 6, 500.0, 950.0), ROD: intel(ROD, 4001, 3, 60.0, 3800.0),
         DUST: intel(DUST, 601, 200, 2000.0, 570.0), GLOVES: intel(GLOVES, 800, 1, None, None)}


@pytest.fixture
def state(tmp_path):
    """Character state: Brugan knows Copper Rod; Amaya has Enchanting 142."""
    db = Database.open(tmp_path / "s.db", FakeClock().now_ms(), None)
    with db.transaction():
        db.conn.executemany("INSERT INTO characters(id, market, gold) VALUES (?, ?, ?)",
                            [("Brugan-G", M, 400_000), ("Amaya-G", M, 100_000)])
        db.conn.executemany("INSERT INTO professions(char_id, profession, skill, max_skill) VALUES (?, ?, ?, ?)",
                            [("Brugan-G", "Blacksmithing", 112, 150), ("Amaya-G", "Enchanting", 142, 150)])
        db.conn.execute("INSERT INTO recipes(profession, spell_id, product_key, yield_min, yield_max) "
                        "VALUES ('Blacksmithing', 2663, ?, 1, 1)", (ROD,))
        db.conn.execute("INSERT INTO reagents(profession, spell_id, key, count) VALUES ('Blacksmithing', 2663, ?, 2)", (BAR,))
        db.conn.execute("INSERT INTO known_recipes(char_id, spell_id) VALUES ('Brugan-G', 2663)")
    yield db
    db.close()


def test_AR3_pages_use_the_published_intelligence_not_history(state):
    before = craft_page(state, ["Amaya-G", "Brugan-G"], STATS, ITEMS, 500_000, NOW, Config(markets=(M,)))
    with state.transaction():                           # history moves on: bars get dear
        state.conn.execute("INSERT INTO current(market, key, price, qty, at, src) VALUES (?, ?, 99999, 99, ?, 'ahf')",
                           (M, BAR, NOW))
    after = craft_page(state, ["Amaya-G", "Brugan-G"], STATS, ITEMS, 500_000, NOW, Config(markets=(M,)))
    assert after == before
    [rod] = before["rows"]
    assert (rod["product"], rod["source"], rod["mats_each"]) == ("Copper Rod", "AH", "20s")


def test_disenchant_page_from_intelligence(state):
    page = disenchant_page(state, ["Amaya-G", "Brugan-G"], STATS, ITEMS, 500_000, NOW, Config(markets=(M,)))
    [gloves] = page["rows"]
    assert (gloves["item"], gloves["buy"]) == ("Embossed Leather Gloves", "8s")


def test_a_disenchant_buy_bigger_than_the_remaining_capacity_is_left_out(state):
    page = disenchant_page(state, ["Amaya-G", "Brugan-G"], STATS, ITEMS, 500_000, NOW, Config(markets=(M,)), 600)
    assert (page["rows"], page["hidden"]) == ([], 1)     # the 8s gloves are over the 6s of capacity left


def test_FM5_a_suspect_price_is_no_mat_source_and_no_disenchant_buy(state):
    suspect = {**STATS, BAR: replace(STATS[BAR], cur_suspect=True), GLOVES: replace(STATS[GLOVES], cur_suspect=True)}
    crafts = craft_page(state, ["Amaya-G", "Brugan-G"], suspect, ITEMS, 500_000, NOW, Config(markets=(M,)))
    assert all(r["source"] != "AH" for r in crafts["rows"])                    # the bars' book is not used
    assert disenchant_page(state, ["Amaya-G", "Brugan-G"], suspect, ITEMS, 500_000, NOW, Config(markets=(M,)))["rows"] == []


def test_D45_crafts_stop_at_what_the_market_takes_less_what_you_have_and_within_the_exposure_budget(state):
    cfg = Config(markets=(M,))
    [rod] = craft_page(state, ["Amaya-G", "Brugan-G"], STATS, ITEMS, 500_000, NOW, cfg)["rows"]
    assert rod["crafts"] == 1                                    # others list 3 rods: half of that, at least a stack
    with state.transaction():
        state.conn.execute("INSERT INTO inventory(char_id, location, key, qty, bound) VALUES ('Brugan-G', 'bags', ?, 1, 0)", (ROD,))
    page = craft_page(state, ["Amaya-G", "Brugan-G"], STATS, ITEMS, 500_000, NOW, cfg)
    assert (page["rows"], page["footer"]) == ([], "0 recipes worth crafting · 1 not shown: 1 already held or listed")
    with state.transaction():
        state.conn.execute("DELETE FROM inventory")
    # 40s of gold, nothing committed: risk tolerance 30% leaves 12s of capacity, less than the 20s of bars.
    page = craft_page(state, ["Amaya-G", "Brugan-G"], STATS, ITEMS, 4_000, NOW, cfg, room=1_200)
    assert (page["rows"], page["footer"]) == ([], "0 recipes worth crafting · 1 not shown: 1 over your risk limit")


def test_D128_the_craft_page_values_the_product_with_its_measured_undercut_share(state):
    cfg = Config(markets=(M,), post_value="expected")              # the expected rule (sell-all E20)
    busy = replace(STATS[ROD], listed_per_day=180.0)                      # 3 listed for every one sold
    [rod] = craft_page(state, ["Amaya-G", "Brugan-G"], {**STATS, ROD: replace(busy, undercut_share=0.0)}, ITEMS,
                       500_000, NOW, cfg)["rows"]
    assert (rod["chance"], rod["value_each"], rod["profit"]) == ("100%", "38s 1c", "+18s 1c")   # 40s 1c less 5%; less 20s
    page = craft_page(state, ["Amaya-G", "Brugan-G"], {**STATS, ROD: busy}, ITEMS, 500_000, NOW, cfg)
    assert (page["rows"], page["footer"]) == ([], "0 recipes worth crafting · 1 not shown: 1 doesn't pay now")


def test_D122_a_falling_products_craft_row_carries_the_exp_marker(state):
    falling = {**STATS, ROD: replace(STATS[ROD], trend7=-2.0)}               # −2% a day: falling (P7)
    [rod] = craft_page(state, ["Amaya-G", "Brugan-G"], falling, ITEMS, 500_000, NOW, Config(markets=(M,)))["rows"]
    assert (rod["profit_mark"], rod["profit_mark_hover"]) == (
        "exp.", "Price is falling: profit is the average after the chance it sells")
    [rod] = craft_page(state, ["Amaya-G", "Brugan-G"], STATS, ITEMS, 500_000, NOW, Config(markets=(M,)))["rows"]
    assert rod["profit_mark"] is None and rod["profit_mark_hover"] is None   # valued in full
    [rod] = craft_page(state, ["Amaya-G", "Brugan-G"], falling, ITEMS, 500_000, NOW,
                       Config(markets=(M,), post_value="expected"))["rows"]
    assert rod["profit_mark"] is None                                       # the expected rule: no marker


def test_D46_only_recipes_worth_crafting_are_rows_and_the_footer_says_why_the_rest_are_not():
    from ahsync.engine.views import craft_footer
    assert craft_footer(1, {"pay": 1, "mats": 1, "risk": 1, "held": 1}) == (
        "1 recipe worth crafting · 4 not shown: 1 doesn't pay now · 1 lacks mats · 1 over your risk limit · "
        "1 already held or listed")
    assert craft_footer(2, {"pay": 3}) == "2 recipes worth crafting · 3 not shown: 3 don't pay now"
    assert craft_footer(2, {}) == "2 recipes worth crafting"


def test_D44_owned_mats_on_another_character_are_mailed_to_the_crafter(state):
    with state.transaction():
        state.conn.execute("INSERT INTO inventory(char_id, location, key, qty, bound) VALUES ('Amaya-G', 'bags', ?, 2, 0)", (BAR,))
    [rod] = craft_page(state, ["Amaya-G", "Brugan-G"], STATS, ITEMS, 500_000, NOW, Config(markets=(M,)))["rows"]
    assert (rod["lines"], rod["crafter"]) == (["use 2 owned Copper Bar · mail 2 from Amaya"], "Brugan (Blacksmithing 112)")


def test_D24_a_craft_row_using_mats_from_old_bags_says_how_old(state):
    with state.transaction():
        state.conn.execute("INSERT INTO inventory(char_id, location, key, qty, bound) VALUES ('Brugan-G', 'bags', ?, 2, 0)", (BAR,))
        state.conn.execute("INSERT INTO snapshots(char_id, location, at) VALUES ('Brugan-G', 'bags', ?)", (NOW - 3 * 86_400_000,))
    [rod] = craft_page(state, ["Amaya-G", "Brugan-G"], STATS, ITEMS, 500_000, NOW, Config(markets=(M,)))["rows"]
    assert rod["note"] == "based on Brugan's bags from 3 d ago"
    with state.transaction():
        state.conn.execute("UPDATE snapshots SET at = ?", (NOW - 3_600_000,))
    [rod] = craft_page(state, ["Amaya-G", "Brugan-G"], STATS, ITEMS, 500_000, NOW, Config(markets=(M,)))["rows"]
    assert rod["note"] == ""


def test_V23_with_no_current_supply_the_craft_cap_uses_the_median_daily_supply(state):
    cfg = Config(markets=(M,))
    unseen = {**STATS, ROD: replace(STATS[ROD], units_on_ah=None)}
    [rod] = craft_page(state, ["Amaya-G", "Brugan-G"], unseen, ITEMS, 500_000, NOW, cfg)["rows"]
    assert rod["crafts"] == 1                                    # no supply known: one stack
    typical = {**STATS, ROD: replace(STATS[ROD], units_on_ah=None, median_daily_supply=4)}
    [rod] = craft_page(state, ["Amaya-G", "Brugan-G"], typical, ITEMS, 500_000, NOW, cfg)["rows"]
    assert rod["crafts"] == 2                                    # half of the usual 4 listed


def test_D56_the_plans_craft_chains_come_first_and_their_products_get_no_own_row(state):
    from ahsync.engine.plan import PlanAction
    chain = [PlanAction("buy", "Brugan-G", BAR, 2, 1000, NOW, None, None, None, None, 0.0, 0.0, chain="craft:2663",
                        source="ah"),
             PlanAction("craft", "Brugan-G", ROD, 1, None, NOW, None, None, None, None, 3600.0, 1600.0,
                            chain="craft:2663"),                   # carries the profit: 36s - 20s (D59)
             PlanAction("post", "Brugan-G", ROD, 1, 4000, NOW, None, None, None, 0.9, 3600.0, 3600.0,
                        chain="craft:2663")]
    page = craft_page(state, ["Amaya-G", "Brugan-G"], STATS, ITEMS, 500_000, NOW, Config(markets=(M,)), chain, 0)
    [rod] = page["rows"]                                          # the plan's: no own Copper Rod row besides it
    assert (rod["product"], rod["source"], rod["crafter"], rod["profit"]) == (
        "Copper Rod", "Plan", "Brugan (Blacksmithing 112)", "+16s")
    assert rod["lines"] == ["buy 2 Copper Bar on the AH · 20s", "post Fri 00:00"]   # day 20000 is a Friday
    assert page["footer"] == "1 planned · 0 recipes worth crafting"


def test_D71_with_no_enchanter_every_disenchantable_item_is_listed_as_research_with_its_calculations(state):
    scouting, greater_magic = 7005, 10939
    items = {**ITEMS, scouting: ItemInfo(scouting, "Scouting Gloves of the Monkey", 2, 18, 4, None, 100, 1),
             greater_magic: ItemInfo(greater_magic, "Greater Magic Essence", 2, 25, 7, None, 100, 10)}
    stats = {DUST: replace(STATS[DUST], sell_value=600.0), greater_magic: intel(greater_magic, 1100, 20, 50.0, 1000.0),
             scouting: intel(scouting, 800, 1, None, None)}
    with_enchanter = disenchant_page(state, ["Amaya-G", "Brugan-G"], stats, items, 500_000, NOW, Config(markets=(M,)))
    with state.transaction():
        state.conn.execute("DELETE FROM professions WHERE profession = 'Enchanting'")
    page = disenchant_page(state, ["Amaya-G", "Brugan-G"], stats, items, 500_000, NOW, Config(markets=(M,)))
    [gloves] = page["rows"]
    # EV = 0.75 × 2.5 × 6s + 0.2 × 1.5 × 10s = 14s 25c; bought at 8s.
    assert (gloves["item"], gloves["buy"], gloves["ev"], gloves["profit"]) == \
        ("Scouting Gloves of the Monkey", "8s", "14s 25c", "+6s 25c")
    assert f"{page['notice']['title']}: {page['notice']['text']}" == \
        "Research only: no character has Enchanting yet. These rows enter the funded plan once one does."
    # Rows, their sort values and filter fields are the same as with an enchanter; only the notice differs.
    assert page["rows"] == with_enchanter["rows"] and with_enchanter["notice"] is None


def test_R33_the_craft_and_disenchant_caps_count_your_listings_as_yours_not_others(state):
    cfg, chars = Config(markets=(M,), post_value="expected"), ["Amaya-G", "Brugan-G"]   # sell-all E20
    rods = replace(STATS[ROD], units_on_ah=93, ref_stack=20)               # 93 listed, 30 of them yours
    with state.transaction():
        state.conn.execute("INSERT INTO own_auctions(char_id, key, price, stack, band, count, seen, end_ms) "
                           "VALUES ('Brugan-G', ?, 4100, 10, 4, 3, ?, ?)", (ROD, NOW, NOW + 20 * 3_600_000))
    [rod] = craft_page(state, chars, {**STATS, ROD: rods}, ITEMS, 500_000, NOW, cfg)["rows"]
    assert rod["crafts"] == 1                       # max(20, floor(0.5 × 63)) = 31, less your 30 (before: 46 - 30)
    median = replace(rods, units_on_ah=None, median_daily_supply=50)       # no listing: nothing to take yours from
    page = craft_page(state, chars, {**STATS, ROD: median}, ITEMS, 500_000, NOW, cfg)
    assert (page["rows"], page["footer"]) == ([], "0 recipes worth crafting · 1 not shown: 1 already held or listed")
    assert disenchant_page(state, chars, STATS, ITEMS, 500_000, NOW, cfg)["rows"]          # Strange Dust has room
    with state.transaction():
        state.conn.execute("INSERT INTO own_auctions(char_id, key, price, stack, band, count, seen, end_ms) "
                           "VALUES ('Amaya-G', ?, 600, 20, 4, 8, ?, ?)", (DUST, NOW, NOW + 20 * 3_600_000))
    assert disenchant_page(state, chars, STATS, ITEMS, 500_000, NOW, cfg)["rows"] == []    # 160 of 200 are yours


def test_CD39_a_cooldown_recipe_is_never_crafted_inside_another_recipes_chain():
    from ahsync.recommend.cooldown_catalog import catalog_by_spell
    from ahsync.recommend.pages import engine_recipes, intermediates
    from ahsync.state.reads import RecipeRow
    rows = [RecipeRow("Alchemy", 17561, 7080, 1, 1, None, ((7076, 1),), ("Amaya-G",)),
            RecipeRow("Mining", 2657, 2840, 1, 1, None, ((2770, 1),), ("Brugan-G",)),
            RecipeRow("Enchanting", 7421, None, 1, 1, None, ((10940, 1),), ("Amaya-G",))]
    recipes = engine_recipes(rows, catalog_by_spell())
    assert [(r.spell, r.cooldown_s, r.cooldown_group) for r in recipes] == [(17561, 86400, "transmute"),
                                                                           (2657, None, None)]   # no enchants
    assert {k: [r.spell for r in rs] for k, rs in intermediates(recipes).items()} == {2840: [2657]}


def test_C27_a_craft_to_sell_under_full_value_is_worth_its_price_and_capped_by_the_buyers(state):
    cfg = Config(markets=(M,), post_value="full")
    # The rod at 40 s 1 c with 100 others listed above it at 45 s, 60 sold a day: the next 8 h have 20 buyers, half
    # of them 10 rods. Half of the 100 listed is 50, so the buyers cap the crafts; 100 bars at 10 s make them all.
    rod = replace(STATS[ROD], book=((4500, 1, 4, 100),), units_on_ah=100, chance=0.3)
    bars = replace(STATS[BAR], cur_qty=100, units_on_ah=100)
    [row] = craft_page(state, ["Amaya-G", "Brugan-G"], {**STATS, ROD: rod, BAR: bars}, ITEMS, 500_000, NOW, cfg)["rows"]
    assert (row["crafts"], row["value_each"]) == (10, "38s 1c")       # 40 s 1 c less 5%, whatever its chance
    held = craft_page(state, ["Amaya-G", "Brugan-G"], {**STATS, ROD: replace(rod, sold_per_day=None), BAR: bars},
                      ITEMS, 500_000, NOW, cfg)["rows"]
    assert [r["crafts"] for r in held] == [1]                         # no sales rate: one, as the plan posts (decision 5)
