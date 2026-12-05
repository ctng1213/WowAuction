"""Tests for ahsync/recommend/plan.py: the weekly plan's inputs and rows from intelligence and state (SPEC §3.4C)."""
from __future__ import annotations

from dataclasses import replace

import pytest

from ahsync.config import Config
from ahsync.db.sqlite import Database
from ahsync.engine import buy_timing
from ahsync.engine.plan import PlanAction, slot_price
from ahsync.history.reads import ItemInfo
from ahsync.intel.contract import IntelWindow, ItemIntel
from ahsync.recommend import plan
from tests.support.fake_clock import FakeClock

M = "forever.pvp.horde.us"
HOUR, DAY = 3_600_000, 86_400_000
MONDAY = 345_600_000 + 3000 * 7 * DAY
NOW = MONDAY + 4 * DAY + 14 * HOUR
BAR, ROD, DUST, GLOVES = 2840, 6217, 10940, 4239
ITEMS = {BAR: ItemInfo(BAR, "Copper Bar", 1, 10, 7, None, 10, 20), ROD: ItemInfo(ROD, "Copper Rod", 1, 15, 7, None, 50, 20),
         DUST: ItemInfo(DUST, "Strange Dust", 1, 20, 7, None, 20, 20),
         GLOVES: ItemInfo(GLOVES, "Embossed Leather Gloves", 2, 25, 4, None, 100, 1)}


def intel(key: int, cur: int, sell_value: float | None = None, windows: tuple = ()) -> ItemIntel:
    """A minimal item intelligence record: 60 sold a day, 20 listed."""
    return ItemIntel(key, cur, 20, HOUR, cur, cur, cur, cur, 0.0, 60.0, 0.0, 60.0, "ahf", {"ahf": 7}, cur, 1, 0.9,
                     False, sell_value, 70, 20, None, (), sell_windows=windows)


SAT_PEAK = (IntelWindow(5 * 24 + 17, 3, 5 * 24 + 18, 1.3, 7),)
STATS = {BAR: intel(BAR, 1000, 950.0), ROD: intel(ROD, 4000, 3800.0, SAT_PEAK), DUST: intel(DUST, 600, 570.0),
         GLOVES: intel(GLOVES, 800)}


@pytest.fixture
def state(tmp_path):
    """Brugan (40g) knows Copper Rod and holds 6 bars; Amaya (10g) enchants at 142; Linen is ignored."""
    db = Database.open(tmp_path / "p.db", FakeClock().now_ms(), None)
    with db.transaction():
        db.conn.executemany("INSERT INTO characters(id, market, gold) VALUES (?, ?, ?)",
                            [("Brugan-G", M, 400_000), ("Amaya-G", M, 100_000)])
        db.conn.executemany("INSERT INTO professions(char_id, profession, skill, max_skill) VALUES (?, ?, ?, ?)",
                            [("Brugan-G", "Blacksmithing", 112, 150), ("Amaya-G", "Enchanting", 142, 150)])
        db.conn.execute("INSERT INTO recipes(profession, spell_id, product_key, yield_min, yield_max) "
                        "VALUES ('Blacksmithing', 2663, ?, 1, 1)", (ROD,))
        db.conn.execute("INSERT INTO reagents(profession, spell_id, key, count) VALUES ('Blacksmithing', 2663, ?, 2)", (BAR,))
        db.conn.execute("INSERT INTO known_recipes(char_id, spell_id) VALUES ('Brugan-G', 2663)")
        db.conn.execute("INSERT INTO inventory(char_id, location, key, qty, bound) VALUES ('Brugan-G', 'bags', ?, 6, 0)",
                        (BAR,))
        db.conn.execute("INSERT INTO item_rules(key, rule, set_at, source) VALUES (2589, 'ignore', 1, 'dashboard')")
    yield db
    db.close()


CHARS = [("Amaya-G", 100_000), ("Brugan-G", 400_000)]


def test_inputs_come_from_your_stock_recipes_and_rules(state):
    w = plan.week_inputs(state, CHARS, STATS, ITEMS, Config(markets=(M,), budgets={"Amaya-G": 5_000}))
    assert [(lot.char_id, lot.key, lot.qty) for lot in w.lots] == [("Brugan-G", BAR, 6)]
    assert {BAR, ROD} <= set(w.facts) and w.world.products[ROD].windows[0].best_slot == 5 * 24 + 18
    assert (w.no_buy, w.ignore) == (frozenset({2589}), frozenset({2589}))


def test_a_green_is_disenchanted_by_the_enchanter_who_can():
    offer = plan.de_offer(ITEMS[GLOVES], STATS, [("Amaya-G", 142)])
    assert offer is not None and offer[1] == "Amaya-G" and offer[0] > 0
    assert plan.de_offer(ITEMS[GLOVES], STATS, []) is None and plan.de_offer(ITEMS[BAR], STATS, [("A", 300)]) is None
    assert plan.de_offer(None, STATS, [("A", 300)]) is None
    assert plan.sell_facts(STATS[GLOVES], ITEMS[GLOVES], offer).gear
    assert not plan.sell_facts(STATS[GLOVES], ITEMS[GLOVES], offer).commodity          # None in the document: whole auctions
    assert plan.sell_facts(replace(STATS[BAR], commodity=True), ITEMS[BAR], None).commodity   # R30: bought in lots


def test_only_items_whose_peak_could_beat_their_cheapest_auction_are_flip_candidates():
    assert plan.flip_candidate(replace(STATS[ROD], cur=2500), 0.2)            # 4000 × 0.95 ≥ 1.2 × 2500
    assert not plan.flip_candidate(STATS[ROD], 0.2) and not plan.flip_candidate(STATS[BAR], 0.2)   # no window
    assert not plan.flip_candidate(replace(STATS[ROD], cur=2500, cur_suspect=True), 0.2)  # FM5


def test_rows_link_a_chain_to_its_first_step_and_carry_the_plan_week():
    actions = [PlanAction("buy", "B", BAR, 2, 1000, NOW, None, None, None, None, 0.0, 0.0, chain="craft:2663"),
               PlanAction("craft", "B", ROD, 1, None, NOW + 60_000, None, None, None, None, 4000.0, 1800.0,
                          chain="craft:2663"),
               PlanAction("post", "B", ROD, 1, 4000, NOW + 2 * DAY, NOW + 3 * DAY, NOW + 3 * DAY + 3 * HOUR,
                          NOW + 3 * DAY + HOUR, 0.9, 4000.0, 1800.0, 24, "craft:2663")]
    rows = plan.plan_rows(actions, M, NOW)
    assert [r[0] for r in rows] == [f"{M}:{NOW}:0", f"{M}:{NOW}:1", f"{M}:{NOW}:2"]
    assert [r[13] for r in rows] == [None, f"{M}:{NOW}:0", f"{M}:{NOW}:0"]      # parent: the chain's first step
    assert rows[2][16:18] == (1800.0, NOW + 3 * DAY) and rows[0][19] == MONDAY  # the post's anchor; Monday 00:00
    assert plan.week_start_ms(NOW) == MONDAY


def test_a_mats_timing_comes_from_its_cheap_facts_and_a_suspect_price_is_not_cheap_now():
    timed = replace(STATS[BAR], med7=950, cheap_seen_ms=NOW - 5 * HOUR, cheap_times7=4, cheap_wait_h=9)
    stats = {BAR: timed, DUST: replace(STATS[DUST], cur_suspect=True, med7=600, cheap_seen_ms=NOW, cheap_times7=2,
                                       cheap_wait_h=3), ROD: STATS[ROD]}
    got = plan.mat_timing(stats, {BAR, DUST, ROD, GLOVES})        # ROD: no cheap hour on record; GLOVES: no intel
    assert sorted(got) == [BAR, DUST]
    assert got[BAR] == buy_timing.MatTiming(950, buy_timing.CheapFacts(NOW - 5 * HOUR, 4, 9), 1000)
    assert got[DUST].cheapest is None                             # FM5: a suspect lowest price never counts as cheap


def test_a_timed_buys_row_carries_its_target_evidence_and_the_crafts_net_at_the_target():
    wait = PlanAction("buy", "B", BAR, 2, 1100, NOW, None, None, None, None, 0.0, 0.0, chain="craft:2663",
                      limit_price=950, buy_timing="w", cheap_times=4, cheap_wait_h=9)
    craft = PlanAction("craft", "B", ROD, 1, None, NOW + 60_000, None, None, None, None, 4000.0, 1800.0,
                       chain="craft:2663", net_target=2099.5)
    rows = plan.plan_rows([wait, craft], M, NOW)
    assert rows[0][26:32] == (950, "w", 4, 9, None, None)
    assert rows[1][26:32] == (None, None, None, None, None, 2100)   # net at the target, half up (SPEC §3.3)




def test_R21_forecasts_start_from_the_price_level_not_a_month_old_median():
    flat = (IntelWindow(2, 116, 2, 1.0, 0),)
    venom = replace(intel(1475, 90, 85.0, flat), cur_qty=7, med7=103, med30=2094, level=103, level_source="sold",
                    level_units=58.0)
    facts = plan.sell_facts(venom, None, None)
    assert (facts.level, facts.low, facts.high) == (103, 90, 103)          # a sold level under 20 units: its own ceiling
    assert not plan.flip_candidate(venom, 0.2)                    # 103 × 0.95 = 97.85 < 1.2 × 90
    asks = replace(venom, level=None, level_source=None, level_units=0.0)
    assert plan.sell_facts(asks, None, None).level == (4 * 103 + 2094) // 5                 # the ask level, 5 s 1 c
    month_only = replace(asks, med7=None)
    facts = plan.sell_facts(month_only, None, None)
    assert (facts.level, facts.high) == (2094, 2094)                        # only med30: the ask level is med30...
    assert slot_price(facts.level, 1.3, 0.0, 2, 0.15, facts.low, facts.high) == 2094   # ...and a forecast never exceeds it


def test_sell_records_come_from_your_resolved_posts_the_closes_during_them_and_keep(state):
    t0 = NOW - 10 * DAY
    with state.transaction():
        state.conn.executemany("INSERT INTO posts(post_id, event_id, char_id, key, stack, price, at, outcome, resolved_at, "
                               "confirmed) VALUES (?, ?, 'Brugan-G', ?, 1, 4000, ?, ?, ?, 1)",
                               [(f"p{n}", f"p{n}", ROD, t0 + n * 2 * DAY, outcome, t0 + n * 2 * DAY + DAY)
                                for n, outcome in enumerate(("expired", "expired", "expired"))])
        state.conn.executemany("INSERT INTO candles_h1(market, key, t, close, src) VALUES (?, ?, ?, 4000, 'ahf')",
                               [(M, ROD, t0 + n * 2 * DAY + HOUR) for n in range(3)])
    records = plan.sell_records(state, ["Brugan-G", "Amaya-G"], M, NOW, Config(markets=(M,)))
    assert (records[ROD].expired, records[ROD].streak, records[ROD].not_selling) == (3, 3, True)
    with state.transaction():
        state.conn.execute("INSERT OR REPLACE INTO item_rules(key, rule, set_at, source) VALUES (?, 'keep', ?, 'dashboard')",
                           (ROD, NOW - DAY))
    assert plan.sell_records(state, ["Brugan-G"], M, NOW, Config(markets=(M,))) == {}      # Keep: a fresh start
    assert plan.sell_records(state, [], M, NOW, Config(markets=(M,))) == {}


def test_EX11_flip_offers_cover_candidates_only_and_never_vendor_sold_or_suspect_items():
    cfg = Config(markets=(M,))
    cheap = {**STATS, ROD: replace(STATS[ROD], cur=2500)}
    offers = plan.flip_offers(cheap, ITEMS, set(), NOW, cfg)
    assert list(offers) == [ROD]                                    # bars and dust have no window that beats them
    expected, price, slot = offers[ROD].split(",")
    assert int(price) >= 4000 and int(expected) > 2500 * 1.2 and 0 <= int(slot) < 168
    assert plan.flip_offers(cheap, ITEMS, {ROD}, NOW, cfg) == {}                                         # vendor-sold
    assert plan.flip_offers({ROD: replace(cheap[ROD], cur_suspect=True)}, ITEMS, set(), NOW, cfg) == {}  # FM5
    assert plan.flip_offers({ROD: replace(cheap[ROD], closes_30d=23)}, ITEMS, set(), NOW, cfg) == {}     # thin (R28)
    assert list(plan.flip_offers({ROD: replace(cheap[ROD], closes_30d=24)}, ITEMS, set(), NOW, cfg)) == [ROD]
    assert list(plan.flip_offers({ROD: replace(cheap[ROD], closes_30d=None)}, ITEMS, set(), NOW, cfg)) == [ROD]


def test_R24_a_stack_dumped_below_the_next_price_level_is_a_flip_candidate_without_a_window():
    dumped = replace(intel(2589, 10), book=((10, 20, 4, 1), (50, 20, 4, 5)), chance=0.9)
    assert plan.now_candidate(dumped, 0.2) and plan.flip_candidate(dumped, 0.2)     # 49 × 0.95 × 0.9 = 41.9 ≥ 12
    assert not plan.window_candidate(dumped, 0.2)                                   # no selling window
    assert plan.sell_facts(dumped, None, None).high == 10 and plan.sell_facts(dumped, None, None).low == 10


def test_R25_the_second_level_too_close_is_no_candidate():
    close = replace(intel(2589, 45), book=((45, 20, 4, 1), (50, 20, 4, 5)), chance=0.9)
    assert not plan.now_candidate(close, 0.2)                                       # 41.9 < 1.2 × 45 = 54
    assert not plan.now_candidate(replace(close, book=((10, 20, 4, 1),), cur=10), 0.2)   # one level only
    assert not plan.now_candidate(replace(close, cur=10, cur_suspect=True), 0.2)    # FM5


def test_R31_your_listed_auctions_are_not_others_supply_and_fill_the_caps(state):
    with state.transaction():
        state.conn.executemany("INSERT INTO own_auctions(char_id, key, price, stack, band, count, seen, end_ms) "
                               "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                               [("Brugan-G", BAR, 1100, 5, 3, 2, NOW, NOW + 12 * HOUR),     # 10 listed until 12 h
                                ("Amaya-G", BAR, 1200, 4, 2, 1, NOW, None),                 # 4, end unknown, 30 min-2 h
                                ("Amaya-G", BAR, 1300, 5, 1, 1, NOW, NOW - HOUR),           # ended an hour ago
                                ("Amaya-G", DUST, 600, 7, 1, 1, NOW, None)])                # < 30 min left, read 1 h ago
        state.conn.execute("INSERT INTO snapshots(char_id, location, at) VALUES ('Amaya-G', 'auctions', ?)", (NOW - HOUR,))
    bounded = NOW - HOUR + 2 * HOUR                     # read + the band's 2 h (own_listed: tests/.../test_listings.py)
    w = plan.week_inputs(state, CHARS, STATS, ITEMS, Config(markets=(M,)), now_ms=NOW)
    assert (w.facts[BAR].supply_now, w.facts[BAR].own_listed) == (6, ((4, bounded), (10, NOW + 12 * HOUR)))   # 20 - 14
    assert plan.sell_facts(STATS[BAR], ITEMS[BAR], None, own=((30, None),)).supply_now == 0           # never below 0
    median = replace(STATS[BAR], units_on_ah=None, median_daily_supply=50)
    assert plan.sell_facts(median, ITEMS[BAR], None, own=((30, None),)).supply_now == 50              # not a listing
