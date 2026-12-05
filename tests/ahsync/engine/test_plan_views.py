"""Tests for ahsync/engine/plan_views.py: the Week and Flip tabs (SPEC §3.4, §3.5), invariant VW1.

The dashboard's Today page is the Do next list's Now group since Do next M7 (D113, engine/do_next_view.py); the
plan-level rows it showed (one row per chain, mail as the sender's row, no holds) are the Week page's, tested here.
"""
from __future__ import annotations

from dataclasses import replace

from ahsync.engine import plan_views
from ahsync.engine.plan_views import ItemLook, ViewAction
from ahsync.engine.views import signed_money
from tests.support.gen import cases

HOUR, DAY, MINUTE = 3_600_000, 86_400_000, 60_000
MONDAY = 345_600_000 + 3000 * 7 * DAY
FRI = MONDAY + 4 * DAY
NOW = FRI + 14 * HOUR + 30 * MINUTE                 # Fri 14:30 UTC (offset 0)
LINEN, BAR = 2589, 2840
LOOKS = {LINEN: ItemLook("Linen Cloth", 1, 86, 48.0, "ahf", 93, 49, 72), BAR: ItemLook("Copper Bar", 1, 80, 40.0, "ahf", 150)}
GOLD = 314_000
SEED_VW1 = 4055


def week_rows(actions: list[ViewAction], now_ms: int, looks: dict = LOOKS) -> dict[str, dict]:
    """The Week page's rows by action id, every day."""
    return {r["id"]: r for d in plan_views.week_view(actions, now_ms, 0, looks, GOLD)["days"] for r in d["rows"]}


def act(action_id: str, kind: str, net: float, at: int, p: float | None = None, **changes) -> ViewAction:
    """A plan action of 20 Linen at 38c, pending, standing alone unless changed."""
    return replace(ViewAction(action_id, None, kind, "Amaya-G", LINEN, 20, 38, at, net, p, "pending"), **changes)


def test_D11_the_week_starts_today_and_shows_this_mornings_done_buy():
    done = act("d", "buy", 210, FRI + 14 * HOUR + 10 * MINUTE, status="done")
    view = plan_views.week_view([done], NOW, 0, LOOKS, GOLD)
    labels = [d["label"].split()[0] for d in view["days"]]
    assert labels == ["Fri", "Sat", "Sun", "Mon", "Tue", "Wed", "Thu"] and view["days"][0]["today"]
    [row] = view["days"][0]["rows"]
    assert (row["time"], row["status"]) == ("14:10", "done")


def test_D17_day_category_and_character_totals_add_up():
    # The −20c action is a disenchant: a vendor sale is no Week row since D64.
    rows = [act("a", "post", 830, FRI + 16 * HOUR), act("b", "post", 11000, FRI + 17 * HOUR),
            act("c", "de", -20, FRI + 18 * HOUR, char_id="Brugan-G")]
    view = plan_views.week_view(rows, NOW, 0, LOOKS, GOLD)
    assert view["days"][0]["total"] == "+1g 18s 10c" == view["total"]
    assert view["categories"] == {"Disenchant": "−20c", "Sell owned": "+1g 18s 30c"}
    assert view["characters"] == {"Amaya": "+1g 18s 30c", "Brugan": "−20c"}
    buy = act("e", "buy", 625, FRI + 18 * HOUR, in_chain=True)                # a buy to disenchant (SPEC §3.4D.3)
    de = act("f", "de", 0.0, FRI + 18 * HOUR + MINUTE, parent_id="e", in_chain=True)      # a step: no net
    assert plan_views.week_view([buy, de], NOW, 0, LOOKS, GOLD)["categories"] == {"Disenchant": "+6s 25c"}


def test_D19_a_chains_profit_counts_once_on_its_buy():
    buy = act("f", "buy", 210, FRI + 14 * HOUR + 10 * MINUTE, in_chain=True)
    post = act("g", "post", 95, FRI + DAY + 10 * HOUR, 1.0, parent_id="f", in_chain=True, price=45)
    view = plan_views.week_view([buy, post], NOW, 0, LOOKS, GOLD)
    [sat_post] = view["days"][1]["rows"]
    assert (sat_post["net"], sat_post["note"]) == ("0c", "profit counted on the Fri 14:10 buy")
    assert view["total"] == "+2s 10c"


def test_D37_a_chains_post_names_its_peak_and_where_its_profit_was_counted():
    buy = act("f", "buy", 210, FRI + 14 * HOUR + 10 * MINUTE, in_chain=True)
    post = act("g", "post", 95, FRI + DAY + 10 * HOUR, 1.0, parent_id="f", in_chain=True, price=45,
               peak_ms=FRI + DAY + 18 * HOUR)
    [sat_post] = plan_views.week_view([buy, post], NOW, 0, LOOKS, GOLD)["days"][1]["rows"]
    assert sat_post["note"] == "for the 18:00 peak · profit counted on the Fri 14:10 buy"


def test_D38_the_week_says_which_peak_each_post_is_for_and_when_a_chain_posts():
    at = FRI + 14 * HOUR + 10 * MINUTE
    buy = act("f", "buy", 210, at, in_chain=True)
    flip_post = act("g", "post", 95, FRI + DAY + 10 * HOUR, 1.0, parent_id="f", in_chain=True, peak_ms=FRI + DAY + 18 * HOUR)
    craft = act("k", "craft", 300, at, in_chain=True, key=BAR, qty=1, price=None)
    craft_post = act("q", "post", 300, FRI + DAY + 11 * HOUR, 0.8, parent_id="k", in_chain=True, key=BAR,
                     peak_ms=FRI + DAY + 19 * HOUR)
    wool = act("w", "post", 100, at, 0.9, peak_ms=FRI + 20 * HOUR)
    rows = week_rows([buy, flip_post, craft, craft_post, wool], at)
    cells = {i: (r["note"], r["lines"]) for i, r in rows.items() if i in ("f", "k", "w")}
    assert cells == {"f": ("", ["then: post Sat 10:00, for the 18:00 peak"]),
                     "k": ("", ["then: post Sat 11:00, for the 19:00 peak"]), "w": ("for the 20:00 peak", [])}


def test_D39_another_characters_mat_buy_says_what_it_is_for_and_a_hold_is_no_row():
    looks = {**LOOKS, 5000: ItemLook("Basic Campfire Kit", 1)}
    wood = act("w", "buy", 0, NOW, in_chain=True, key=BAR, qty=7, price=38, char_id="Brugan-G")
    kit = act("k", "craft", 732, NOW + MINUTE, parent_id="w", in_chain=True, key=5000, qty=7, price=None)
    eggs = act("e", "hold", 0.0, NOW, qty=2, price=None)
    week = plan_views.week_view([wood, kit, eggs], NOW, 0, looks, GOLD)
    rows = {r["id"]: r for r in week["days"][0]["rows"]}
    assert (rows["w"]["net"], rows["w"]["note"]) == ("—", "for crafting Basic Campfire Kit")
    assert set(rows) == {"w", "k"} and week["total"] == "+7s 32c"


def test_D41_a_vendor_buy_says_so_in_its_line_or_its_note():
    looks = {**LOOKS, 4470: ItemLook("Simple Wood", 1), 5000: ItemLook("Basic Campfire Kit", 1)}
    wood = act("w", "buy", 0, NOW, in_chain=True, key=4470, qty=7, price=38, vendor=True)
    bars = act("b", "buy", 0, NOW + MINUTE // 2, in_chain=True, parent_id="w", key=BAR, qty=2, price=1000)
    kit = act("k", "craft", 732, NOW + MINUTE, parent_id="w", in_chain=True, key=5000, qty=7, price=None)
    rows = {r["id"]: r for r in plan_views.week_view([wood, bars, kit], NOW, 0, looks, GOLD)["days"][0]["rows"]}
    assert list(rows) == ["k"] and rows["k"]["lines"] == ["buy 7 Simple Wood from a vendor · 2s 66c",
                                                          "buy 2 Copper Bar on the AH · 20s"]
    theirs = replace(wood, char_id="Brugan-G")                     # another character's step stays a row (D39)
    rows = {r["id"]: r for r in plan_views.week_view([theirs, bars, kit], NOW, 0, looks, GOLD)["days"][0]["rows"]}
    assert rows["w"]["note"] == "from a vendor · for crafting Basic Campfire Kit"


def test_T7_a_sale_below_what_you_paid_says_so_and_is_still_planned():
    looks = {**LOOKS, BAR: replace(LOOKS[BAR], paid_each=40)}
    post = act("p", "post", 650, NOW, 0.9, key=BAR, qty=20, price=35)
    rows = {r["id"]: r for r in plan_views.week_view([post], NOW, 0, looks, GOLD)["days"][0]["rows"]}
    assert rows["p"]["note"] == "below what you paid (40c)"
    above = {r["id"]: r for r in plan_views.week_view([replace(post, price=45)], NOW, 0, looks, GOLD)["days"][0]["rows"]}
    assert above["p"]["note"] == ""


def test_D20_once_the_buy_has_left_the_week_the_post_carries_its_own_net():
    buy = act("f", "buy", 210, FRI + 14 * HOUR + 10 * MINUTE, in_chain=True, status="done")
    post = act("g", "post", 95, FRI + DAY + 10 * HOUR, 1.0, parent_id="f", in_chain=True, price=45)
    view = plan_views.week_view([buy, post], FRI + DAY + 9 * HOUR, 0, LOOKS, GOLD)     # Sat: Fri has left
    assert view["days"][0]["rows"][0]["net"] == "+95c"


def test_D21_a_post_of_found_linen_nets_its_whole_sale():
    post = act("p", "post", 5 * 45 * 0.95, NOW, 1.0, qty=5, price=45)                  # 213.75c, paid nothing
    assert week_rows([post], NOW)["p"]["net"] == "+2s 14c"


def test_steps_carry_no_net_and_crafts_show_their_products_chance():
    buy = act("m", "buy", 0, NOW, in_chain=True, key=BAR, qty=2, price=1000)
    craft = act("k", "craft", 1800, NOW + MINUTE, parent_id="m", in_chain=True, qty=1, price=None)
    post = act("q", "post", 1800, NOW + DAY, 0.8, parent_id="m", in_chain=True, peak_ms=NOW + DAY + 8 * HOUR)
    week = plan_views.week_view([buy, craft, post], NOW, 0, LOOKS, GOLD)
    nets = {r["action"]: (r["net"], r["chance"]) for r in week["days"][0]["rows"]}
    assert nets == {"craft": ("+18s", "80%")}                      # its buy is a line under it (D62)
    assert week["categories"] == {"Crafts": "+18s"}
    assert week["days"][1]["rows"][0]["note"] == "for the 22:30 peak · profit counted on the Fri 14:31 craft"


def test_the_flip_tab_shows_cost_roi_and_the_peak():
    buy = act("f", "buy", 730, NOW, in_chain=True, qty=40, price=70, expected=3530)
    post = act("g", "post", 730, FRI + DAY + 11 * HOUR, 0.88, parent_id="f", in_chain=True, qty=40, price=60,
               peak_ms=FRI + DAY + 19 * HOUR)
    lone = act("h", "post", 100, NOW, 0.5)
    [row] = plan_views.flip_view([buy, post, lone], 0, LOOKS, GOLD)["rows"]
    assert (row["buy_total"], row["profit"], row["roi"], row["sell_slot"]) == ("28s", "+7s 30c", "26%", "Sat 19:00")
    assert (row["seasonality"], row["why"], row["chance"]) == ("72", "Sat peak +22% over its recent median", "88%")


def random_plan(rng):
    """Random actions over the week: sales, holds, flips and craft chains, some done."""
    out = []
    for n in range(rng.randint(1, 12)):
        at = NOW + rng.randint(-14, 160) * HOUR
        if rng.random() < 0.4:
            out.append(act(f"s{n}", rng.choice(["post", "vendor", "de", "hold"]), rng.randint(-50, 5000), at,
                           rng.random()))
            continue
        first, crafted = f"c{n}", rng.random() < 0.5
        # A flip's buy carries the profit; a craft chain's mat buy carries none (its craft does).
        out.append(act(first, "buy", 0 if crafted else rng.randint(1, 3000), at, in_chain=True))
        if crafted:
            out.append(act(f"k{n}", "craft", rng.randint(1, 3000), at + MINUTE, parent_id=first, in_chain=True))
        out.append(act(f"p{n}", "post", rng.randint(1, 3000), at + rng.randint(1, 72) * HOUR, rng.random(),
                       parent_id=first, in_chain=True))
    return out


def test_VW1_totals_add_up_and_each_chains_profit_counts_once():
    for i, actions in enumerate(cases(SEED_VW1, random_plan, 300)):
        view = plan_views.week_view(actions, NOW, 0, LOOKS, GOLD)
        sums = view["sums"]
        for day in view["days"]:                       # each day's total is the sum of its rows, and shows as such
            assert day["cents"] == sum(r["sort"]["net"] for r in day["rows"]), (SEED_VW1, i)
            assert day["total"] == signed_money(day["cents"]), (SEED_VW1, i)
        assert sum(d["cents"] for d in view["days"]) == sums["total"] == sum(sums["categories"].values()) \
            == sum(sums["characters"].values()), (SEED_VW1, i)
        assert view["total"] == signed_money(sums["total"]), (SEED_VW1, i)
        rows = [r for d in view["days"] for r in d["rows"]]
        by_chain: dict[str, int] = {}
        for a in actions:
            if a.in_chain and plan_views.role(a) in ("profit", "follow"):
                row = next((r for r in rows if r["id"] == a.action_id), None)
                if row and row["sort"]["net"]:
                    by_chain[plan_views.chain_id(a)] = by_chain.get(plan_views.chain_id(a), 0) + 1
        assert all(n == 1 for n in by_chain.values()), (SEED_VW1, i)
        kinds = {a.action_id: a.kind for a in actions}
        assert not [r for r in rows if kinds[r["id"]] in ("hold", "vendor")], (SEED_VW1, i)   # D64
        folds = plan_views.collapse(actions, actions)[2]
        assert not [r for r in rows if r["id"] in folds], (SEED_VW1, i)    # a folded step is no row (D62)


def test_D42_the_record_line_shows_the_record_and_works_p_back_from_p_prime():
    from ahsync.engine.sell_record import Record
    stuck = Record(0, 3, 3, 3, False, True)
    assert plan_views.record_line(stuck, 4 * 0.8 / 7) == \
        "Your record (30 d): 0 of 3 sold · expired 3× while cheapest · P 80% → 46% · price −14% · qty 1/8"
    assert plan_views.record_line(Record(2, 0, 0, 0, False, False)) == "Your record (30 d): 2 of 2 sold"
    # O19: a post counts its share of units sold, so the count is posts' worth with one decimal when fractional
    assert plan_views.record_line(Record(40 / 110 + 1, 1 + 70 / 110, 0, 1, False, False)) == (
        "Your record (30 d): 1.4 of 3 sold · expired 1× while cheapest")
    assert plan_views.record_line(Record(1.96, 0.04, 0, 0, False, False)) == "Your record (30 d): 2 of 2 sold"
    assert plan_views.record_line(Record(0, 5, 5, 5, False, True)).endswith("qty 1/32")
    looks = {**LOOKS, BAR: replace(LOOKS[BAR], record=stuck)}
    post = act("p", "post", 650, NOW, 4 * 0.8 / 7, key=BAR, qty=5, price=47)
    rows = {r["id"]: r for r in plan_views.week_view([post], NOW, 0, looks, GOLD)["days"][0]["rows"]}
    assert rows["p"]["record"].startswith("Your record (30 d): 0 of 3 sold")
    linen = act("l", "post", 650, NOW, 0.9, key=LINEN, qty=5, price=47)
    assert plan_views.week_view([linen], NOW, 0, looks, GOLD)["days"][0]["rows"][0]["record"] == ""


def test_D43_needs_a_decision_lists_the_items_flagged_not_selling():
    from ahsync.engine.sell_record import Record
    looks = {**LOOKS, BAR: replace(LOOKS[BAR], record=Record(0, 3, 3, 3, False, True)),
             LINEN: replace(LOOKS[LINEN], record=Record(1, 1, 1, 1, False, False))}
    decisions = plan_views.decisions(looks)
    assert [(d["key"], d["item"]) for d in decisions] == [(str(BAR), "Copper Bar")]
    assert decisions[0]["record"].startswith("Your record (30 d): 0 of 3 sold")


def test_D58_rows_with_volume_unknown_carry_the_marker():
    looks = {**LOOKS, BAR: ItemLook("Copper Bar", 1, 30, None, None, None, volume_unknown=True)}
    rows = week_rows([act("a", "post", 500, NOW, 0.8), act("c", "post", 1000, NOW, 0.3, key=BAR)], NOW, looks)
    assert [(rows[i]["net"], rows[i]["chance"], rows[i]["chance_note"]) for i in "ca"] == \
        [("+10s", "30%", "volume unknown"), ("+5s", "80%", "")]


def test_R24_a_flip_relisted_now_says_so_on_the_flip_tab():
    buy = act("f", "buy", 657, NOW, in_chain=True, qty=20, price=10, expected=857)
    post = act("g", "post", 657, NOW, 0.9, parent_id="f", in_chain=True, qty=20, price=49)
    [row] = plan_views.flip_view([buy, post], 0, LOOKS, GOLD)["rows"]
    assert (row["sell_each"], row["sell_slot"], row["why"]) == ("49c", "Fri 14:30", "relist now, under the listings left")


# ---------------------------------------------------------------- one row per chain, mail between characters (D62-D66)

MON = MONDAY + 10 * HOUR + 38 * MINUTE              # Mon 10:38 UTC
BOWL, VIAL, SMALLFISH, ROD = 6370, 3371, 6303, 6217
CHAIN_LOOKS = {**LOOKS, BOWL: ItemLook("Fish Bowl", 1, 80, 30.0, "ahf", 40), VIAL: ItemLook("Empty Vial", 1),
               SMALLFISH: ItemLook("Raw Brilliant Smallfish", 1), ROD: ItemLook("Copper Rod", 1, 70, 6.0, "ahf", 6)}


def fish_bowl_chain() -> list[ViewAction]:
    """Amaya's Fish Bowl chain from the screenshots: 76 vials from a vendor at 20c, 76 smallfish on the AH at 75c,
    76 crafts at 10:38 carrying +12g 4s 48c, posted Fri 11:00 for the 19:00 peak."""
    head = dict(char_id="Amaya-G", in_chain=True)
    return [act("v", "buy", 0, MON - 2 * MINUTE, key=VIAL, qty=76, price=20, vendor=True, **head),
            act("f", "buy", 0, MON - MINUTE, parent_id="v", key=SMALLFISH, qty=76, price=75, **head),
            act("k", "craft", 120448, MON, parent_id="v", key=BOWL, qty=76, price=None, **head),
            act("p", "post", 120448, MONDAY + 4 * DAY + 11 * HOUR, 0.9, parent_id="v", key=BOWL, qty=76, price=2500,
                peak_ms=MONDAY + 4 * DAY + 19 * HOUR, deposit=1570, **head)]


def test_D62_a_craft_chain_is_one_row_with_its_buys_as_lines():
    view = plan_views.week_view(fish_bowl_chain(), MON, 0, CHAIN_LOOKS, GOLD)
    [row] = view["days"][0]["rows"]                                # no BUY rows for the vial or the fish: 1 action
    assert (row["action"], row["item"], row["qty"], row["each"], row["total"], row["net"]) == \
        ("craft", "Fish Bowl", 76, "95c", "72s 20c", "+12g 4s 48c")      # 15s 20c + 57s = 72s 20c; ÷ 76 = 95c
    assert row["lines"] == ["buy 76 Empty Vial from a vendor · 15s 20c",
                            "buy 76 Raw Brilliant Smallfish on the AH · 57s",
                            "then: post Fri 11:00, for the 19:00 peak"]
    assert (row["note"], row["chance"], row["risk"], view["total"]) == ("", "90%", "2.3%", "+12g 4s 48c")   # 7220/314000
    [post] = plan_views.week_view(fish_bowl_chain(), MON, 0, CHAIN_LOOKS, GOLD)["days"][4]["rows"]
    assert (post["each"], post["total"], post["risk"]) == ("25s", "19g", "0.5%")   # a post risks its deposit, 15s 70c
    owned = [a for a in fish_bowl_chain() if a.kind != "buy"]      # every mat owned: Each and Total "—"
    row = week_rows(owned, MON, CHAIN_LOOKS)["k"]
    assert (row["each"], row["total"], row["risk"], row["lines"]) == \
        ("—", "—", "0.0%", ["then: post Fri 11:00, for the 19:00 peak"])


def test_D63_week_shows_the_chain_as_one_card_and_its_post_on_its_day():
    week = plan_views.week_view(fish_bowl_chain(), MON, 0, CHAIN_LOOKS, GOLD)
    [craft] = week["days"][0]["rows"]
    [post] = week["days"][4]["rows"]
    assert (craft["id"], craft["lines"][-1], craft["total"]) == ("k", "then: post Fri 11:00, for the 19:00 peak",
                                                                  "72s 20c")
    assert (post["action"], post["net"], post["note"], post["lines"]) == \
        ("post", "0c", "for the 19:00 peak · profit counted on the Mon 10:38 craft", [])
    assert week["total"] == "+12g 4s 48c" and [len(d["rows"]) for d in week["days"]] == [1, 0, 0, 0, 1, 0, 0]


def test_D64_holds_and_vendor_sales_are_no_rows_and_count_toward_no_total():
    sales = [act("h1", "hold", 0.0, MON, qty=2, price=None), act("h2", "hold", 0.0, MON, key=BAR, qty=3, price=None),
             act("x1", "vendor", 40, MON, qty=4, price=10), act("x2", "vendor", 25, MON, key=BAR, qty=5, price=5),
             act("x3", "vendor", 12, MON, key=VIAL, qty=3, price=4, char_id="Brugan-G"),
             act("w", "post", 500, MON, 0.9)]
    plan = sales + fish_bowl_chain()
    week = plan_views.week_view(plan, MON, 0, CHAIN_LOOKS, GOLD)        # no 77c from the vendor sales
    assert [r["id"] for r in week["days"][0]["rows"]] == ["k", "w"] and week["total"] == "+12g 9s 48c"
    assert week["characters"] == {"Amaya": "+12g 9s 48c"} and "Sell owned" in week["categories"]


def test_D65_week_cards_carry_the_characters_name():
    week = plan_views.week_view([act("w", "post", 500, MON, 0.9, char_id="Monstrscondm-Grommash")], MON, 0, LOOKS, GOLD)
    assert week["days"][0]["rows"][0]["character"] == "Monstrscondm"


def copper_rod_chain(mail_status: str = "pending", done_at: int | None = None) -> list[ViewAction]:
    """Amaya crafts 7 Copper Rods; Brugan mails her 6 of his Copper Bars a minute before (C22)."""
    mail = act("m", "mail", 0.0, MON - MINUTE, key=BAR, qty=6, price=None, char_id="Brugan-G", in_chain=True,
               to_char="Amaya-G", status=mail_status, done_at=done_at)
    craft = act("k", "craft", 9000, MON, parent_id="m", key=ROD, qty=7, price=None, in_chain=True)
    post = act("p", "post", 9000, MON + 5 * HOUR, 0.8, parent_id="m", key=ROD, qty=7, price=4100, in_chain=True,
               peak_ms=MON + 13 * HOUR)
    return [mail, craft, post]


def test_D66_mail_is_the_senders_row_and_a_line_under_the_crafters_row():
    rows = week_rows(copper_rod_chain(), MON, CHAIN_LOOKS)
    mail, craft = rows["m"], rows["k"]
    assert (mail["action"], mail["character"], mail["qty"], mail["item"], mail["net"], mail["chance"], mail["risk"]) == \
        ("mail", "Brugan", 6, "Copper Bar", "—", "—", "0.0%")
    assert mail["note"] == "to Amaya · for crafting Copper Rod"
    assert craft["character"] == "Amaya" and craft["lines"] == ["6 Copper Bar from Brugan · not mailed yet",
                                                                 "then: post Mon 15:38, for the 23:38 peak"]
    mailed = copper_rod_chain("done", MON + 2 * MINUTE)            # the mail_sent event matched it (T21)
    assert week_rows(mailed, MON, CHAIN_LOOKS)["k"]["lines"][0] == "6 Copper Bar from Brugan · mailed Mon 10:40"
    week = plan_views.week_view(mailed, MON, 0, CHAIN_LOOKS, GOLD)
    assert [(r["id"], r["status"]) for r in week["days"][0]["rows"]] == [("m", "done"), ("k", "pending"), ("p", "pending")]
    partly = week_rows(copper_rod_chain("partial", MON + 2 * MINUTE), MON, CHAIN_LOOKS)
    assert partly["k"]["lines"][0] == "6 Copper Bar from Brugan · partly mailed Mon 10:40"
    skipped = {r["id"]: r for r in plan_views.week_view(copper_rod_chain("skipped"), MON, 0, CHAIN_LOOKS, GOLD)
               ["days"][0]["rows"]}
    assert skipped["k"]["lines"][0] == "6 Copper Bar from Brugan · skipped"
    held = [a for a in copper_rod_chain() if a.kind != "mail"]     # Amaya's snapshot holds the bars: no mail, no line
    craft = week_rows(held, MON, CHAIN_LOOKS)["k"]
    assert craft["lines"] == ["then: post Mon 15:38, for the 23:38 peak"]


# ---------------------------------------------------------------- timed buys (TB4)

LEATHER, KIT, CRYSTAL, THORIUM, ARCANITE = 4304, 15564, 12363, 12359, 12360
TIMED_LOOKS = {**LOOKS, LEATHER: ItemLook("Thick Leather", 1), KIT: ItemLook("Rugged Armor Kit", 1),
               CRYSTAL: ItemLook("Arcane Crystal", 1), THORIUM: ItemLook("Thorium Bar", 1),
               ARCANITE: ItemLook("Arcanite Bar", 1)}


def kit_chain(**buy_changes) -> list[ViewAction]:
    """TB7's chain on Friday: 20 Thick Leather waiting at 1g 35s for 1g 20s (TB13's evidence), the kit, its post."""
    buy = ViewAction("b", None, "buy", "Amaya-G", LEATHER, 20, 13_500, NOW, 0.0, None, "pending", in_chain=True,
                     limit_price=12_000, buy_timing="w", cheap_times=6, cheap_wait_h=5)
    craft = ViewAction("k", "b", "craft", "Amaya-G", KIT, 1, None, NOW + MINUTE, 21_000.0, None, "pending",
                       in_chain=True, net_target=51_000.0)
    post = ViewAction("p", "b", "post", "Amaya-G", KIT, 1, 400_000, NOW + 2 * MINUTE, 21_000.0, 0.9, "pending",
                      in_chain=True)
    return [replace(buy, **buy_changes), craft, post]


def test_D125_week_shows_the_waiting_buy_with_its_evidence_and_both_profits():
    row = week_rows(kit_chain(), NOW, TIMED_LOOKS)["k"]
    assert row["lines"][0] == ("buy 20 Thick Leather at or under 1g 20s (now 1g 35s) · reached 6 times in the last "
                               "7 days, usually within 5 h")
    assert (row["net"], row["net_target"]) == ("+2g 10s", "+5g 10s at the target")
    assert row["net_hover"].endswith("Today's prices give +2g 10s.")
    bare = week_rows(kit_chain(cheap_times=0, cheap_wait_h=None), NOW, TIMED_LOOKS)["k"]
    assert bare["lines"][0] == "buy 20 Thick Leather at or under 1g 20s (now 1g 35s)"


def test_D125_a_given_up_buy_says_so_and_its_craft_has_one_profit():
    chain = kit_chain(buy_timing="g", cheap_times=None, cheap_wait_h=None)
    chain[1] = replace(chain[1], net_target=None)
    row = week_rows(chain, NOW, TIMED_LOOKS)["k"]
    assert row["lines"][0] == "buy 20 Thick Leather now · not at or under 1g 20s in 3 days"
    assert (row["net"], row["net_target"], row["net_hover"]) == ("+2g 10s", None, None)


def test_D126_a_cooldown_crafts_stock_lines_carry_their_cost_and_no_profit():
    def buy(i: str, key: int, qty: int, price: int, uses: int | None = None) -> ViewAction:
        """One of CD44's buys."""
        return ViewAction(i, None if i == "b1" else "b1", "buy", "Amaya-G", key, qty, price, NOW, 0.0, None,
                          "pending", in_chain=True, stock_uses=uses)
    chain = [buy("b1", CRYSTAL, 1, 330_000), buy("b2", THORIUM, 1, 10_000), buy("b3", CRYSTAL, 3, 330_000, 3),
             buy("b4", THORIUM, 3, 10_000, 3),
             ViewAction("a", "b1", "craft", "Amaya-G", ARCANITE, 1, None, NOW + MINUTE, 110_000.0, None, "pending",
                        in_chain=True)]
    row = week_rows(chain, NOW, TIMED_LOOKS)["a"]
    assert row["lines"] == ["buy 1 Arcane Crystal on the AH · 33g", "buy 1 Thorium Bar on the AH · 1g",
                            "also buy 3 Arcane Crystal for the next 3 uses · 99g",
                            "also buy 3 Thorium Bar for the next 3 uses · 3g"]
    assert (row["net"], row["total"]) == ("+11g", "136g")
