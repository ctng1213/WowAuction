"""Tests for ahsync/engine/do_next_view.py: the dashboard's Portfolio page as the Do next list (SPEC §3.5, §3.4D.11).

D109 and D111 run on the Do next world (tests/support/do_next_world.py): DN9's twelve rows, staged as the refresh
stages them, rendered at Mon 10:38. D112 and the staging run on the dashboard mockup world (tests/support/
mockup_export.py), a real plan run: Monday 10:38, 12 funded rows and 4 left out.
"""
from __future__ import annotations

import json
from dataclasses import replace

import pytest

from ahsync.engine import do_next as dn
from ahsync.engine.do_next_view import (CUT, DoNextInputs, ItemTimes, TimesWindow, _more_room, assistant_view,
                                        best_times, days_until_slot, foot, min_profit_options, plan_note, render,
                                        stage, today_assistant_view, today_render, window_at, window_price)
from ahsync.engine.plan import PlanAction
from ahsync.engine.portfolio import CharacterGold
from ahsync.engine.portfolio_view import _Ctx, opportunity_rows
from tests.support import do_next_world as w
from tests.support import mockup_export as mx

HOUR, DAY = 3_600_000, 86_400_000


@pytest.fixture(scope="module")
def page() -> dict:
    """D109: DN9's rows rendered at Mon 10:38."""
    return render(w.dashboard_payload(), w.NOW)


def names(page: dict, ids: list[str]) -> list[str]:
    """The items of a list of row ids."""
    return [page["rows"][i]["item"] for i in ids]


def test_D109_the_strip_the_dropdowns_and_one_do_next_table_replace_the_tiles_and_cards(page):
    assert [(s["label"], s["value"], s["detail"]) for s in page["strip"]] == [
        ("Free", "314g", "Amaya 210g · Brugan 104g"), ("Tied up", "41g 80s", "in open positions"),
        ("This list", "+20g 68s", "12 actions")]
    assert page["risk"]["selected"] == 30 and page["min_profit"]["selected"] == 10_000
    cut = page["lists"]["0"]["cut"]
    assert cut["now"]["head"] == "10 actions · +16g 65s" and cut["later"]["head"] == "2 actions · +4g 3s"
    assert names(page, cut["now"]["ids"]) == ["Silver Rod", "Thick Leather", "Mithril Bar", "Elixir of the Mongoose",
                                              "Rugged Leather", "Ridge Cleaver of the Bear", "Thorium Bar",
                                              "Medium Armor Kit"]
    assert (cut["now"]["more"], cut["now"]["more_items"]) == ("+ 2 more · +1g 80s",
                                                              "Large Brilliant Shard, Mageweave Cloth")
    assert names(page, cut["later"]["ids"]) == ["Mithril Spurs", "Runed Copper Rod"] and cut["later"]["more"] is None
    assert cut["hidden"] == "0 hidden by Min chance 0%"
    assert [(f["text"], f.get("best")) for f in page["foot"]] == [
        ("1 position waiting", None), ("9 not funded", "best: Lesser Mana Potion (Brugan), needs 1g 24s more room"),
        ("2 need a decision", None)]
    assert page["foot"][1]["link"] == "not-funded" and page["foot"][2]["hover"] == [
        "Heavy Leather · not selling", "Medium Leather ×20 (Amaya) · Needs reconciliation"]
    assert "staged" not in page and "strip_free" not in page


def test_D109_each_row_shows_its_expected_net_today_and_why(page):
    rows = {r["item"]: r for r in page["rows"].values()}
    tl = rows["Thick Leather"]                     # today's 16g 98s and its 6s deposit; net 5g 50s − 90s
    assert (tl["action"], tl["qty"], tl["character"], tl["cost"], tl["net"], tl["when"], tl["why"]) == (
        "buy", 30, "Amaya", "17g 4s", "+4g 60s", "sell Thu 19:00", "or buy Tue 20:00, when cheaper, for +90s extra profit")
    mail = rows["Mithril Bar"]
    assert (mail["net"], mail["cost"], mail["chance"], mail["when"], mail["why"], mail["strategy"]) == (
        "—", "—", "—", "to Brugan", "for Mithril Spurs +2g 40s Wed 19:00", "Mail")
    assert (rows["Mithril Spurs"]["when"], rows["Mageweave Cloth"]["strategy"]) == ("Mithril Bar from Amaya", "Position")
    assert rows["Silver Rod"]["net_class"] == "pos" and rows["Mithril Bar"]["net_class"] == ""
    assert rows["Thick Leather"]["skip"] == "act:tl" and rows["Mageweave Cloth"]["skip"] == ""


def test_D111_details_lists_every_row_with_its_plan_note_and_shows_no_adjusted_value(page):
    full = page["lists"]["0"]["all"]
    assert len(full["now"]["ids"]) == 10 and full["now"]["more"] is None          # every Now row: no cut, no "more"
    assert [t["label"] for t in page["tiles"]] == ["Capital base", "Risk limit · 30%", "Remaining capacity"]
    assert [t["value"] for t in page["tiles"]] == ["355g 80s", "106g 74s 40c", "64g 94s 40c"]
    rows = {r["item"]: r for r in page["rows"].values()}
    assert rows["Thick Leather"]["note"] == "buy now at today's price · sell Thu 19:00 (+4g 60s)"
    assert rows["Silver Rod"]["note"] == "buy now · sell today 18:00"
    assert rows["Mageweave Cloth"]["note"] == "Listed" and rows["Mithril Bar"]["note"] is None
    assert all({"strategy", "each", "sales", "supply", "risk"} <= set(r) for r in page["rows"].values())
    assert "adjusted" not in json.dumps(page).lower()


def test_min_chance_hides_rows_before_the_cut_and_keeps_them_counted(page):
    at50 = page["lists"]["50"]["cut"]
    assert at50["hidden"] == "0 hidden by Min chance 50%"
    at80 = page["lists"]["75"]["cut"]              # 75%: Rugged Leather 78% stays; nothing under 75% but the mail
    assert at80["hidden"] == "0 hidden by Min chance 75%"
    lower = render(w.dashboard_payload(), w.NOW)["lists"]["75"]["all"]
    assert lower["now"]["head"] == page["lists"]["0"]["cut"]["now"]["head"]   # counted all the same (DN10)


def test_a_later_clock_moves_a_timed_buy_to_its_hour_and_renames_today():
    tomorrow = render(w.dashboard_payload(), w.NOW + DAY)    # Tue 10:38: Silver Rod sold yesterday 18:00
    rows = {r["item"]: r for r in tomorrow["rows"].values()}
    assert rows["Thick Leather"]["when"] == "sell Thu 19:00" and rows["Silver Rod"]["note"] == "buy now · sell now"
    late = render(w.dashboard_payload(min_profit=50_000), w.NOW)                 # 4g 60s now is under 5g
    tl = {r["item"]: r for r in late["rows"].values()}["Thick Leather"]
    assert (tl["when"], tl["cost"], tl["note"]) == ("buy Tue 20:00", "16g 14s", "buy Tue 20:00 · sell Thu 19:00")
    assert "Thick Leather" in [late["rows"][i]["item"] for i in late["lists"]["0"]["cut"]["later"]["ids"]]


def test_D110_the_min_profit_dropdown_offers_the_six_values_with_the_configs_selected():
    assert min_profit_options(5000) == {"options": [[0, "0"], [1000, "10s"], [5000, "50s"], [10000, "1g"],
                                                    [20000, "2g"], [50000, "5g"]], "selected": 5000}
    hand = min_profit_options(3000)                       # set in config.toml by hand: shown as itself, in order
    assert hand["options"][2] == [3000, "30s"] and len(hand["options"]) == 7 and hand["selected"] == 3000


# ---------------------------------------------------------------- staging a real plan (the mockup world)

def mail_plan():
    """The mockup's plan with Brugan mailing 2 Copper Bars to Amaya for her Runed Copper Rod craft."""
    plan = mx.page_plan()
    funded, _ = opportunity_rows(plan, ("act:rod:1",))
    runed = next(r for r in funded if r.name == "Runed Copper Rod")
    mail = PlanAction("mail", mx.BRUGAN, mx.BAR, 2, None, mx.NOW + HOUR, None, None, None, None, 0.0, 0.0,
                      to_char=runed.first.char_id)
    craft = replace(mail, kind="craft", char_id=runed.first.char_id, key=runed.first.key, qty=1, to_char=None)
    return replace(plan, actions=[*plan.actions, craft, mail], opp_actions=(*plan.opp_actions, (runed.opp, 1, 3)))


@pytest.fixture(scope="module")
def staged() -> dict:
    """The mockup world staged, with the mail step."""
    ids = ("act:rod:1", "act:craft:1", "act:mail:1")
    return stage(DoNextInputs(replace(mx.page_inputs(mail_plan()), action_ids=ids), {}))


def test_staging_keeps_only_facts_and_renders_the_mail_step_to_its_sender(staged):
    json.dumps(staged)                                              # stored as JSON
    page = render(staged, mx.NOW)
    rows = {r["item"]: r for r in page["rows"].values()}
    bar = rows["Copper Bar"]
    assert (bar["action"], bar["character"], bar["when"], bar["skip"]) == ("mail", "Brugan", "to Amaya", "act:mail:1")
    assert bar["why"].startswith("for Runed Copper Rod +16s 30c ")
    assert rows["Runed Copper Rod"]["when"] == "Copper Bar from Brugan"          # it waits: Later
    later = page["lists"]["0"]["all"]["later"]["ids"]
    assert "Runed Copper Rod" in [page["rows"][i]["item"] for i in later]
    assert rows["Copper Rod"]["skip"] == "act:rod:1" and rows["Mithril Coif"]["strategy"] == "Position"


def test_staging_counts_waiting_and_reconciling_positions_and_keeps_details_cards(staged):
    assert staged["staged"]["waiting"] == 3
    assert staged["staged"]["reconcile"] == [{"item": "Medium Leather", "qty": 20, "character": "Amaya"}]
    assert staged["positions"]["rows"] and staged["pool"]["rows"]
    assert staged["fresh"] == "portfolio snapshot Mon 10:38"


def test_D112_not_funded_groups_more_room_then_blocked_then_under_the_minimum():
    plan = mx.page_plan()
    name = {p.cand_id: p.name for p in plan.picks}
    essence = next(a for a in plan.alternatives if name[a.candidate.cand_id] == "Greater Magic Essence")
    under = replace(essence, reason="Under the minimum profit (12s net, minimum 1g)")
    plan = replace(plan, alternatives=tuple(under if a is essence else a for a in plan.alternatives))
    inp = mx.page_inputs(plan)
    staged = stage(DoNextInputs(replace(inp, ps=replace(inp.ps, min_profit=10_000)), {}))
    rows = staged["not_funded"]
    assert [(g["title"], g["note"], len(g["rows"])) for g in staged["not_funded_groups"]] == [
        ("Would fund with more room (1)", "raise Risk tolerance, or wait for positions to sell", 1),
        ("Blocked (2)", "more gold would not fund these", 2),
        ("Under the 1g minimum (1)", "lower Min profit to fund these", 1)]
    assert [(r["group"], r["item"], r["short"]) for r in rows] == [
        ("room", "Lesser Mana Potion", "needs 20s 60c more room"),
        ("blocked", "Grunt's Bracers of Defense", "needs Enchanting 150"),
        ("blocked", "Elixir of Fortitude", "sells 3/day, 40 planned"),
        ("min", "Greater Magic Essence", "under the 1g minimum")]
    potion = rows[0]
    assert (potion["character"], potion["cost"], potion["status"]) == ("Brugan", potion["cost"], potion["status"])
    assert potion["detail"].startswith("its turn came after every funded row")


def test_D77_with_the_risk_budget_exhausted_the_block_takes_the_lists_place_and_the_strip_stays():
    gold = [CharacterGold(mx.AMAYA, 143_000), CharacterGold(mx.BRUGAN, 104_000)]   # Amaya spent 6g 70s
    plan = mx.page_plan(gold, committed=108_800, paying_only=True)
    page = render(stage(DoNextInputs(mx.page_inputs(plan, gold), {})), mx.NOW)
    assert page["empty"]["title"] == "No new opportunities: risk budget exhausted (10g 67s 40c limit, 10g 88s committed)"
    assert [s["value"] for s in page["strip"][:2]] == ["24g 70s", "10g 88s"] and len(page["positions"]["rows"]) == 7
    kept = [page["rows"][i] for i in page["lists"]["0"]["all"]["now"]["ids"]]
    assert kept and all(r["strategy"] == "Position" for r in kept)            # held stock's actions still listed


def test_more_room_is_the_risk_room_or_the_gold_the_row_lacks():
    plan = mx.page_plan()
    inp = mx.page_inputs(plan)
    _, excluded = opportunity_rows(plan, inp.action_ids)
    ctx = _Ctx(plan.accounting, 1000, inp)
    r = replace(excluded[0], reason="Exceeds risk tolerance")
    gold = r.gold
    assert _more_room(r, ctx) == gold - 1000
    amaya = next(c.gold for c in inp.chars if c.char_id == r.first.char_id)
    assert _more_room(replace(r, reason="Insufficient gold on Brugan"), ctx) == max(0, gold - amaya)
    assert _more_room(replace(r, reason="Insufficient gold (all characters)"), ctx) == max(0, gold - plan.accounting.cash_gold)
    assert _more_room(replace(r, reason="Insufficient liquidity"), ctx) is None


def test_without_a_plan_the_page_has_no_rows_and_names_no_characters():
    page = render(stage(DoNextInputs(replace(mx.page_inputs(), plan=None, chars=(), positions=()), {})), mx.NOW)
    assert page["rows"] == {} and page["strip"][0]["detail"] == "no characters yet" and page["foot"] == []
    assert page["strip"][2]["cls"] == ""


# ---------------------------------------------------------------- the best times and the path (DN12)

# Level 69s 50c with no trend: each window's price is the level × its ratio, half up.
TIMES = ItemTimes(6950, 6, (TimesWindow(3 * 24 + 17, 5, 1.09, 5, 3 * 24 + 19, 0.9),     # Thu 17-22: 75s 76c
                            TimesWindow(6 * 24 + 17, 4, 1.07, 1, 6 * 24 + 18, 0.6),     # seen once: not shown
                            TimesWindow(5 * 24 + 18, 4, 1.05, 4, 5 * 24 + 19, None)),   # Sat: 72s 98c
                  (TimesWindow(1 * 24 + 18, 4, 0.94, 5, 1 * 24 + 20, 0.55),             # Tue 18-22: 65s 33c
                   TimesWindow(2 * 24 + 3, 4, 1.0, 2, 2 * 24 + 5, 0.3)),                # Wed: 69s 50c, as now
                  level=6950, trend10=0)


def times_payload() -> dict:
    """D109's payload with Thick Leather's and Runed Copper Rod's windows."""
    p = w.dashboard_payload()
    staged = stage(DoNextInputs(mx.page_inputs(), {mx.ROD: TIMES}))["staged"]["times"]
    p["staged"]["times"] = {"4304": staged[str(mx.ROD)], "6218": staged[str(mx.ROD)]}
    return p


def test_DN12_hovering_when_shows_the_items_best_windows_coloured_and_the_plans_windows():
    page = render(times_payload(), w.NOW)
    tl = {r["item"]: r for r in page["rows"].values()}["Thick Leather"]["best"]
    lines = [[t for t, _ in line["parts"]] for line in tl["lines"]]
    assert tl["title"] == "Best times · Thick Leather"
    assert ["".join(x) for x in lines] == [
        "colour: the chance at that price",
        "to sell (price each · vs now 69s 50c · weeks seen)",
        "1. Thu 17:00–22:00 · 75s 76c · +6s 26c · 5/6 wk",
        "2. Sat 18:00–22:00 · 72s 98c · +3s 48c · 4/6 wk",
        "to buy (price each · vs now 69s 50c · weeks seen)",
        "1. Tue 18:00–22:00 · 65s 33c · −4s 17c · 5/6 wk",
        "2. Wed 03:00–07:00 · 69s 50c · 0c · 2/6 wk",                  # no change: plain
        "The plan buys Tue 20:00 and sells Thu 19:00 (windows 1)"]
    assert tl["lines"][2]["parts"] == [["1. Thu 17:00–22:00 · 75s 76c · ", "pos"], ["+6s 26c", "pos"], [" · 5/6 wk", "pos"]]
    assert tl["lines"][3]["parts"][0][1] == "" and tl["lines"][5]["parts"][1] == ["−4s 17c", "pos"]
    assert tl["lines"][5]["parts"][0][1] == "amber" and tl["lines"][6]["parts"] == [[lines[6][0], "neg"]]


def test_DN12_a_later_rows_path_names_its_start_its_post_and_its_best_hour():
    p = times_payload()
    runed = next(f for f in p["staged"]["rows"] if f["id"] == "runed")
    runed["sale_ms"] = w.at(3, 19)                                  # sells in the Thu window
    page = render(p, w.NOW)
    row = {r["item"]: r for r in page["rows"].values()}["Runed Copper Rod"]
    assert row["path"] == ("craft when the Copper Bar in the mail, 11:38 arrives → post Thu 11:00 → sells best Thu "
                           "19:00 (+9% over its average price)")
    assert {r["item"]: r for r in page["rows"].values()}["Silver Rod"]["path"] is None


def test_best_times_without_windows_say_why_and_a_past_sale_names_no_plan_windows():
    r = dn.Row("x", w.AMAYA, "buy", "Linen", 2589, 1, 100, 50.0, 50.0, w.NOW - HOUR, 0.5, 0, None, "sell now")
    tip = best_times(r, None, w.NOW, 0, 0.15)
    assert ["".join(t for t, _ in line["parts"]) for line in tip["lines"]] == [
        "colour: the chance at that price", "to sell: no hour sells better than another",
        "to buy: no hour is reliably cheaper"]


def test_A110_a_windows_price_is_the_plans_from_the_files_values_at_the_requests_clock():
    item, thu = {"level": 560, "trend10": 12, "low": None, "high": None}, [3 * 24 + 17, 5, 1090, 5, 3 * 24 + 19, None]
    assert [window_price(item, thu, w.NOW, 0.15), window_price({**item, "high": 600}, thu, w.NOW, 0.15),
            window_price({**item, "level": None}, thu, w.NOW, 0.15)] == [635, 600, None]
    # Mon 10:38 to Thu 19:00 is 3.349 days: 560 × 1.09 × (1 + 1.2 % × 3.349) = 634.9 -> 6s 35c; a 6s high bound caps
    # it; no level, no price. DoNextLines_spec's A110 asserts the addon's WindowPrice gives the same numbers.
    assert days_until_slot(10, w.NOW) == 0.0 and days_until_slot(11, w.NOW) == 22 / 1440     # inside its hour: 0


def test_window_at_finds_the_window_that_holds_a_moment():
    thu = [[3 * 24 + 17, 5]]
    assert window_at(thu, w.at(3, 19)) == 1 and window_at(thu, w.at(3, 22)) is None
    assert window_at([[167, 2]], w.at(0, 0)) == 1                      # wraps over Sunday midnight


def test_plan_notes_follow_the_addons():
    r = dn.Row("x", w.AMAYA, "post", "Kit", 1, 1, None, 9000.0, 9000.0, None, 0.5, 0, None, "sell now")
    p = dn.place(r, w.settings())
    assert plan_note(p, {"verb": "post"}, w.NOW, 0) == "post now · sell now"


def test_foot_leaves_out_the_parts_with_nothing_to_count():
    st = {"waiting": 0, "decisions": [{"item": "Heavy Leather"}], "reconcile": []}
    assert foot(st, []) == [{"text": "1 needs a decision", "link": "", "hover": ["Heavy Leather · not selling"]}]


def test_the_assistant_reads_one_ranked_list_without_hovers(page):
    view = assistant_view(page)
    assert [r["item"] for r in view["rows"]][:3] == ["Silver Rod", "Thick Leather", "Mithril Bar"]
    assert len(view["rows"]) == 12 and view["rows"][-1]["group"] == "Later"
    assert all("best" not in r for r in view["rows"]) and "lists" not in view
    assert view["groups"] == {"Now": "10 actions · +16g 65s", "Later": "2 actions · +4g 3s"}
    assert CUT == 10


def test_D113_today_is_the_now_group_for_both_characters_with_its_own_cut():
    today = today_render(w.dashboard_payload(), w.NOW)
    every = today["views"][""]
    assert [(s["label"], s["value"], s["detail"]) for s in every["strip"]] == [
        ("Now", "+16g 65s", "10 actions you can do now"), ("Free", "314g", "Amaya 210g · Brugan 104g")]
    now = every["by_min"]["0"]["now"]
    assert now["head"] == "10 actions · +16g 65s" and now["more"] is None          # its own cut: all 10 fit
    assert names(today, now["ids"]) == ["Silver Rod", "Thick Leather", "Mithril Bar", "Elixir of the Mongoose",
                                        "Rugged Leather", "Ridge Cleaver of the Bear", "Thorium Bar",
                                        "Medium Armor Kit", "Large Brilliant Shard", "Mageweave Cloth"]
    assert every["by_min"]["0"]["hidden"] == "0 hidden by Min chance 0%"
    assert today["characters"] == [["", "All characters"], ["Amaya", "Amaya"], ["Brugan", "Brugan"]]
    brugan = today["views"]["Brugan"]
    assert names(today, brugan["by_min"]["0"]["now"]["ids"]) == ["Silver Rod", "Medium Armor Kit"]
    assert brugan["strip"][0]["detail"] == "2 actions you can do now" and brugan["strip"][1]["value"] == "314g"
    assert [d["item"] for d in today["decisions"]] == ["Heavy Leather"]
    assert "tiles" not in today and "staged" not in today and set(today["rows"]) == set(now["ids"])


def test_D113_min_chance_hides_now_rows_and_counts_them():
    payload = w.dashboard_payload()
    rows = [{**f, "chance": 0.4} if f.get("item") == "Silver Rod" else f for f in payload["staged"]["rows"]]
    today = today_render({**payload, "staged": {**payload["staged"], "rows": rows}}, w.NOW)
    high = today["views"][""]["by_min"]["75"]
    assert high["hidden"] == "1 hidden by Min chance 75%" and "Silver Rod" not in names(today, high["now"]["ids"])
    assert today["views"][""]["strip"][0]["detail"] == "10 actions you can do now"   # the strip counts it still


def test_D113_today_has_no_rows_without_a_plan_and_the_assistant_reads_its_now_rows(page):
    payload = w.dashboard_payload()
    bare = today_render({**payload, "staged": {**payload["staged"], "rows": [], "positions": []}}, w.NOW)
    assert bare["characters"] == [["", "All characters"]] and bare["rows"] == {}
    assert bare["views"][""]["strip"][0]["value"] == "0c"
    view = today_assistant_view(assistant_view(page))
    assert [r["group"] for r in view["rows"]] == ["Now"] * 10 and list(view["groups"]) == ["Now"]


# ---------------------------------------------------------------- timed buys (TB4)

def waiting_plan(timed: bool = True):
    """The mockup's plan with Runed Copper Rod as TB7's craft: 20 Thick Leather waiting at 1g 35s for 1g 20s.

    Its Net is TB7's 2g 10s, its Cost 28g, and its profit at the target 5g 10s (TB14). Untimed, the same plan
    without what timing adds.
    """
    plan = mx.page_plan()
    funded, _ = opportunity_rows(plan, ("act:rod:1",))
    runed = next(r for r in funded if r.name == "Runed Copper Rod")
    cand = replace(runed.first, expected_net=21_000.0, gold_buys=0, gold_mats=280_000, gold_deposits=0)
    buy = PlanAction("buy", cand.char_id, LEATHER, 20, 13_500, mx.NOW, None, None, None, None, 0.0, 0.0,
                     limit_price=12_000 if timed else None, buy_timing="w" if timed else None,
                     cheap_times=6 if timed else None, cheap_wait_h=5 if timed else None)
    craft = PlanAction("craft", cand.char_id, cand.key, 1, None, mx.NOW, None, None, None, None, 21_000.0, 21_000.0,
                       net_target=51_000.0 if timed else None)
    first = len(plan.actions)
    funded_cands = tuple(cand if c.cand_id == cand.cand_id else c for c in plan.funded)
    return replace(plan, actions=[*plan.actions, buy, craft], funded=funded_cands,
                   opp_actions=(*plan.opp_actions, (runed.opp, first, first + 2)))


LEATHER = 4304


def waiting_payload(timed: bool = True) -> dict:
    """waiting_plan staged, Thick Leather named."""
    inp = mx.page_inputs(waiting_plan(timed))
    inp = replace(inp, action_ids=("act:rod:1", "act:leather:1", "act:runed:1"))
    looks = {**inp.looks, LEATHER: replace(inp.looks[mx.BAR], name="Thick Leather")}
    return stage(DoNextInputs(replace(inp, looks=looks), {}))


def test_D124_a_waiting_craft_keeps_its_place_in_now_with_both_profits():
    timed, plain = render(waiting_payload(), mx.NOW), render(waiting_payload(False), mx.NOW)
    row = {r["item"]: r for r in timed["rows"].values()}["Runed Copper Rod"]
    assert row["when"] == "buy Thick Leather at or under 1g 20s (now 1g 35s)"
    assert (row["net"], row["net_target"], row["cost"]) == ("+2g 10s", "+5g 10s at the target", "28g")
    assert row["net_hover"] == ("Profit if the waiting mats are bought at their target price. "
                                "Today's prices give +2g 10s.")
    assert timed["lists"]["0"]["all"] == plain["lists"]["0"]["all"]          # the same groups, order and totals
    assert timed["strip"] == plain["strip"]                                  # the list's total counts 2g 10s
    now = timed["lists"]["0"]["all"]["now"]["ids"]
    assert row["item"] in [timed["rows"][i]["item"] for i in now]
    other = {r["item"]: r for r in plain["rows"].values()}["Runed Copper Rod"]
    assert other["net_target"] is None and other["net_hover"] is None and other["when"] != row["when"]
    today = today_render(waiting_payload(), mx.NOW)
    assert {r["item"]: r for r in today["rows"].values()}["Runed Copper Rod"]["when"] == row["when"]


def valued_payload(post_value: str, value_kind: str, relists: int = 0) -> tuple[dict, str]:
    """The mockup plan with one funded opportunity's posts valued value_kind with relists, staged under post_value.

    Returns:
        (the rendered page, that opportunity's item name).
    """
    plan = mx.page_plan()
    funded, _ = opportunity_rows(plan, mx.page_inputs(plan).action_ids)
    spans = {o: range(a, b) for o, a, b in plan.opp_actions}
    r = next(r for r in funded if any(plan.actions[i].kind == "post" for i in spans.get(r.opp, ())))
    actions = [replace(a, value_kind=value_kind, relists=relists) if i in spans[r.opp] and a.kind == "post" else
               replace(a, value_kind="full") if a.kind == "post" else a for i, a in enumerate(plan.actions)]
    page = render(stage(DoNextInputs(mx.page_inputs(replace(plan, actions=actions)), {}, post_value=post_value)), mx.NOW)
    return page, r.name


def test_D122_a_falling_items_row_carries_the_exp_marker_and_its_hover():
    page, name = valued_payload("full", "expected")
    rows = {r["item"]: r for r in page["rows"].values()}
    assert (rows[name]["net_mark"], rows[name]["net_mark_hover"]) == (
        "exp.", "Price is falling: profit is the average after the chance it sells")
    assert all(r["net_mark"] is None for n, r in rows.items() if n != name)          # the others are valued in full
    plain, _ = valued_payload("expected", "expected")                                # the expected rule: no marker
    assert all(r["net_mark"] is None and r["net_mark_hover"] is None for r in plain["rows"].values())


def test_D123_a_relist_row_reads_24_h_up_to_1_relist():
    page, name = valued_payload("full", "full", relists=1)
    rows = {r["item"]: r for r in page["rows"].values()}
    assert rows[name]["relist"] == "24 h · up to 1 relist" and rows[name]["net_mark"] is None
    assert all(r["relist"] is None for n, r in rows.items() if n != name)
    two, _ = valued_payload("full", "full", relists=2)
    assert {r["item"]: r for r in two["rows"].values()}[name]["relist"] == "24 h · up to 2 relists"
