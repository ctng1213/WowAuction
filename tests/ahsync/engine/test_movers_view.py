"""engine/movers_view.py: the Sudden movers page (SPEC §3.5; RS13, RS22, D115-D119, BZ74)."""
from __future__ import annotations

import calendar

from ahsync.engine import movers_view as mv
from ahsync.engine.risers import DAY_MS, DOWN, UP, Mover

DEC2 = calendar.timegm((2026, 12, 2, 0, 0, 0)) // 86400          # the newest complete day
BUILT = (DEC2 + 1) * DAY_MS + 9 * 3_600_000                        # the daily analysis, Thu Dec 3 09:00 UTC
PRICES = BUILT + 4 * 3_600_000                                     # an hourly summary's prices, 13:00 UTC
DREAMFOIL_DAYS = (1380, 1399, 1569, 1466, 1431, 1495, 1788, 1881, 1799, 1873, 2268, 2492, 3181, 3405)
HIDE_DAYS = (250000, 310099, 294094, 293998, 299897, 245095, 235047, 216749, 202797, 203621, 231444, 229947, 226599,
             211848)


def mover(direction=UP, baseline=1466, level=3405, extreme=3405, held=8, state="rising", units=3395, before=2551,
          days=DREAMFOIL_DAYS) -> Mover:
    """A record; Dreamfoil's riser by default (the mockup's row)."""
    return Mover(direction, baseline, level, extreme, held, state, units, before, days)


def facts(key=13463, name="Dreamfoil", sold=20832.0, movers=None, commodity=True, cur=3140, tags=("Herbalism",),
          quality=1) -> mv.MoverFacts:
    """An item with its records; Dreamfoil by default."""
    return mv.MoverFacts(key, name, quality, commodity, sold, cur, tags, (mover(),) if movers is None else movers)


def hide() -> mv.MoverFacts:
    """RS19's faller, Cured Rugged Hide (D118)."""
    m = mover(DOWN, 293998, 211848, 202797, 8, "falling", 182, 91, HIDE_DAYS)
    return facts(15407, "Cured Rugged Hide", 1158.0, (m,), cur=215095, tags=("Leatherworking",))


def staged(items, history=26, schema=19) -> dict:
    """The staged payload over the items."""
    return mv.stage(items, schema, BUILT, history, PRICES)


def line(row: dict) -> str:
    """A row read as D115 and D118 write it."""
    extreme = 'low ' if row['change'].startswith('−') else 'peak '
    listed = f"{row['listed']}, {row['was']}" + (" · supply up" if row["supply_up"] else "")
    return " · ".join([f"{row['before']} → {row['day']}", row["change"], row["held"], row["since"], row["state"],
                       extreme + row["extreme"], listed, row["do"][1]])


def test_RS13_the_gate_sold_a_day_and_the_kind_decide_what_is_shown():
    dreamfoil = facts()                                                                    # 3,054g a day
    gear = facts(2, "Gear piece", 30.0, (mover(baseline=630000, level=800000, days=(700000,) * 14),), commodity=False,
                 cur=800000, tags=())
    thin = facts(3, "Thin item", 19.0, (mover(baseline=1_000_000, level=1_300_000, days=(1_200_000,) * 14),))
    up = staged([gear, thin, dreamfoil])[UP]
    assert [r["name"] for r in up["rows"]] == ["Dreamfoil", "Gear piece"]               # the third sells 19 a day
    assert [r["traded"] for r in up["rows"]] == ["3,054g", "1,890g"]                     # 30,539,712 c; 18,900,000 c
    at250 = [r for r in up["rows"] if 250 in r["gates"] and r["kind"] == "c"]
    assert [r["name"] for r in at250] == ["Dreamfoil"]
    # The tiles count everything over the gate, whatever Kind says (S2): 2 risers at 250g.
    assert up["by_gate"]["250"]["tiles"][0][:2] == ["Risers", "2"] and up["by_gate"]["500"]["count"] == 2
    assert all(500 in r["gates"] for r in up["rows"])


def test_RS13_below_the_lowest_gate_or_without_sales_an_item_is_not_a_row():
    small = facts(4, "Small", 20.0, (mover(baseline=24999),))                           # 499,980 c < 50g
    unknown = facts(5, "Unknown", None)
    assert staged([small, unknown])[UP]["rows"] == []


def test_RS22_fallers_say_what_to_do_and_never_sell():
    def faller(key, held, state, commodity, sold):
        m = mover(DOWN, 100000, 70000, 70000, held, state, 10, 10, (100000,) * 12 + (70000, 70000))
        return facts(key, f"F{key}", sold, (m,), commodity=commodity, tags=())
    rows = staged([faller(1, 8, "falling", True, 100.0), faller(2, 2, "holding", False, 400.0),
                   faller(3, 5, "holding", False, 300.0), faller(4, 6, "recovering", False, 200.0)])[DOWN]
    assert [r["do"][1] for r in rows["rows"]] == ["buy the dip", "still low", "bouncing back",
                                                  "cheap to use, don't flip"]           # by gold a day
    assert [t[:2] for t in rows["by_gate"]["50"]["tiles"]] == [["Fallers", "4"], ["Falling", "1"], ["Holding", "2"],
                                                               ["Recovering", "1"]]
    assert not any("sell" in r["do"][1] for r in rows["rows"])


def test_D115_dreamfoil_on_the_risers_page():
    gear = facts(2, "Gear piece", 30.0, (mover(baseline=630000, level=800000, days=(700000,) * 14),), commodity=False,
                 cur=800000, tags=("Other",))
    page = staged([facts(), gear])                                                     # RS13's two rows
    row = page[UP]["rows"][0]
    # Dreamfoil's units 3,395 against 2,551 are supply up (33,950 >= 33,163), so it reads "hold, don't add", as
    # the mockup's own row does (D115 corrected in MV4: "buy to hoard" was written before M1).
    assert line(row) == ("14s 66c → 34s 5c · +132% · 8 d · since Nov 25 · rising · peak 34s 5c · "
                         "3,395, was 2,551 · supply up · hold, don't add")
    assert row["now"] == "31s 40c" and row["sub"] == "Herbalism · commodity" and row["new"] is False
    assert row["quality"] == 1 and row["sold"] == "20,832" and row["change_class"] == "pos"
    assert page[UP]["by_gate"]["50"]["foot"] == ("2 risers · 0 new · 2 with supply up · daily medians through "
                                                 "Wed Dec 2 (UTC)")
    assert page[UP]["rows"][1]["sub"] == "Other · gear" and page[UP]["rows"][1]["kind"] == "g"
    assert staged([gear])[UP]["by_gate"]["50"]["foot"].startswith("1 riser · 0 new · ")
    assert page["through"] == "Wed Dec 2" and page["gates"] == [50, 100, 250, 500]


def test_D115_the_new_badge_the_sparkline_and_the_risers_phrases():
    new = facts(7, "New", movers=(mover(held=2, units=10, before=10),))
    held = facts(8, "Held", movers=(mover(held=3, units=10, before=10),))
    fading = facts(9, "Fading", movers=(mover(level=1700, state="fading"),))
    old = facts(10, "Old", movers=(mover(held=12, units=10, before=10),))
    rows = {r["name"]: r for r in staged([new, held, fading, old])[UP]["rows"]}
    assert rows["New"]["new"] and rows["New"]["do"] == ["stash", "stash yours"]
    assert rows["Held"]["do"] == ["buy", "buy to hoard"] and not rows["Held"]["new"]
    assert rows["Fading"]["do"] == ["sell", "sell"] and rows["Fading"]["change_class"] == "amber"
    assert rows["Old"]["do"] == ["sell", "sell"]
    spark = rows["New"]["spark"]
    # lo 1380 at y 25.0, hi 3405 at 3.0, 3181 at 25 − 1801 × 22 ÷ 2025 = 5.4; the held days are the last two:
    # x 110.8 (12 × 120 ÷ 13) and 120.0.
    assert spark["held"] == "110.8,5.4 120.0,3.0" and spark["before"].startswith("0.0,25.0 ")
    assert spark["base"] == "24.1" and spark["before"].endswith(" 110.8,5.4")


def test_D115_the_sparkline_skips_unknown_days_and_the_sort_keys():
    days = (None,) * 12 + (2000, 2000)
    rows = staged([facts(movers=(mover(level=2000, extreme=2000, days=days),)),
                   facts(1, "Aardvark", 30000.0, (mover(baseline=1000, level=1300, days=(None,) * 14),))])[UP]["rows"]
    assert rows[0]["spark"]["before"] == "" and rows[0]["spark"]["held"] == "110.8,3.0 120.0,3.0" and rows[1]["spark"] == {"base": "25.0", "before": "",
                                                                                "held": ""}
    assert [r["sort"]["name"] for r in rows] == [1, 2]                                  # Dreamfoil ranks after A
    assert rows[0]["sort"]["change"] == 3643 and rows[0]["sort"]["held"] == 8          # 534 ÷ 1466 = 36.43%
    assert rows[0]["sort"]["gold"] == 30539712 and rows[0]["sort"]["sold"] == 20832.0


def test_D116_no_riser_too_little_history_and_a_stale_summary():
    empty = staged([])
    assert empty[UP]["rows"] == [] and empty[UP]["by_gate"]["50"]["count"] == 0
    assert empty[UP]["empty"] == "No item has held a 20% rise for two days. That is the usual state of a quiet market."
    short = staged([facts()], history=6)
    assert short[UP]["short"] == ("Needs 9 days of hourly prices; this market has 6. Risers appear on their own "
                                  "once it does.")
    assert short[UP]["rows"] == [] and short[DOWN]["short"].startswith("Needs 13 days of hourly prices; this "
                                                                        "market has 6.")
    page = staged([facts()])
    four_hours = mv.render(page, PRICES + 4 * 3_600_000)
    assert four_hours["fresh"] == "prices 4 h old · movers through Wed Dec 2" and four_hours["fresh_warn"]
    assert four_hours[UP]["rows"] == page[UP]["rows"] and not four_hours["greyed"]
    fresh = mv.render(page, PRICES + 14 * 60_000)
    assert fresh["fresh"] == "prices 14 min old · movers through Wed Dec 2" and not fresh["fresh_warn"]
    assert mv.render(page, PRICES)["fresh"].startswith("prices just in · ")


def test_D116_the_list_is_greyed_only_when_a_daily_run_was_missed():
    page = staged([facts()])                                                           # analysed Thu 09:00 UTC
    before_run = mv.render(page, (DEC2 + 2) * DAY_MS + 3_600_000)                     # Fri 01:00: Thu not in it yet
    assert not before_run["greyed"] and before_run["alert"] is None
    assert not mv.render(page, BUILT + 26 * 3_600_000)["greyed"]                       # Fri 11:00: still the grace
    missed = mv.render(page, BUILT + 26 * 3_600_000 + 60_000)                          # Fri 11:01: Friday's run missed
    assert missed["greyed"] and missed["alert"] == ("The list is as of Wed Dec 2: the daily analysis that adds the "
                                                    "newer days is overdue.")
    assert mv.render(page, PRICES)["alert"] is None and page["built_ms"] == BUILT


def test_D117_source_tags_come_from_the_catalog_and_recipes_only():
    tags = {"Dreamfoil": mv.source_tags(("Herbalism",), ()),
            "Essence of Water": mv.source_tags(("Monster",), ("Alchemy", "Mining")),
            "Death Lotus": mv.source_tags((), ()), "Waylaid Crate: Expert Fabrics": mv.source_tags((), ())}
    assert tags == {"Dreamfoil": ("Herbalism",), "Essence of Water": ("Monster", "Alchemy"), "Death Lotus": ("Other",),
                    "Waylaid Crate: Expert Fabrics": ("Other",)}
    items = [facts(i, name, tags=t) for i, (name, t) in enumerate(tags.items())]
    up = staged(items)[UP]
    rows = {r["name"]: r for r in up["rows"]}
    assert rows["Essence of Water"]["sub"] == "Mob drops + Alchemy · commodity"
    assert [r["name"] for r in up["rows"] if "Herbalism" in r["tags"]] == ["Dreamfoil"]
    assert [r["name"] for r in up["rows"] if "Monster" in r["tags"]] == ["Essence of Water"]
    assert sorted(r["name"] for r in up["rows"] if "Other" in r["tags"]) == ["Death Lotus",
                                                                             "Waylaid Crate: Expert Fabrics"]
    assert up["by_gate"]["50"]["sources"] == {
        "all": "All sources (4)",
        "groups": [["Gathered", [["Herbalism", "Herbalism (1)"], ["Monster", "Mob drops (1)"]]],
                   ["Crafted", [["Alchemy", "Alchemy (1)"]]], ["Other", [["Other", "Other (2)"]]]]}


def test_D117_a_crafting_profession_outside_the_list_is_crafted_after_it():
    assert mv.source_tags((), ("Jewelcrafting", "Tailoring")) == ("Tailoring", "Jewelcrafting")
    up = staged([facts(tags=("Tailoring", "Jewelcrafting"))])[UP]
    assert up["by_gate"]["50"]["sources"]["groups"] == [
        ["Crafted", [["Tailoring", "Tailoring (1)"], ["Jewelcrafting", "Jewelcrafting (1)"]]]]


def test_D118_cured_rugged_hide_on_the_fallers_page_and_the_counts():
    risers = [facts(1000 + i, f"R{i}") for i in range(258)]
    fallers = [hide()] + [facts(2000 + i, f"F{i}", movers=(mover(DOWN, 100000, 70000, 70000, 4, "holding", 1, 1,
                                                                 HIDE_DAYS),), tags=()) for i in range(45)]
    page = staged(risers + fallers)
    row = next(r for r in page[DOWN]["rows"] if r["name"] == "Cured Rugged Hide")
    assert line(row) == ("29g 39s → 21g 18s · −28% · 8 d · since Nov 25 · falling · low 20g 27s · 182, was 91 · "
                         "supply up · cheap to use, don't flip")
    assert row["tags"] == ["Leatherworking"] and row["change_class"] == "neg"
    assert (page[UP]["by_gate"]["50"]["count"], page[DOWN]["by_gate"]["50"]["count"]) == (258, 46)
    assert page["nav"]["50"] == "258 ↑ 46 ↓"


def test_D119_fallers_empty_or_short_while_risers_show_and_sources_per_side():
    page = staged([facts()], history=9)
    assert page[UP]["short"] is None and [r["name"] for r in page[UP]["rows"]] == ["Dreamfoil"]
    assert page[DOWN]["short"] == ("Needs 13 days of hourly prices; this market has 9. Fallers appear on their own "
                                   "once it does.")
    full = staged([facts(), hide()])
    assert full[DOWN]["empty"] == "No steady item has held a 20% drop for two days."
    assert staged([facts()])[DOWN]["rows"] == []
    # Herbalism is a Source on Risers and not on Fallers, so the page falls back to All sources there.
    assert [g[0] for g in full[UP]["by_gate"]["50"]["sources"]["groups"]] == ["Gathered"]
    assert full[DOWN]["by_gate"]["50"]["sources"]["groups"] == [["Crafted", [["Leatherworking",
                                                                               "Leatherworking (1)"]]]]


def test_BZ74_a_schema_18_summary_carries_no_movers_on_either_side():
    old = staged([facts(), hide()], schema=18)
    assert not old["carried"] and old["not_carried"] == "This market's summary does not carry movers yet"
    assert old[UP]["rows"] == old[DOWN]["rows"] == [] and old["nav"]["50"] == ""
    assert [r["name"] for r in staged([facts()], schema=19)[UP]["rows"]] == ["Dreamfoil"]


def test_D116_a_summary_built_near_1970_still_names_its_days():
    # The bench's fake summary is built at 0 ms, so its newest complete day is day -1 (time.gmtime raised on Windows).
    assert mv.day_text(-1, True) == "Wed Dec 31" and mv.day_text(DEC2, False) == "Dec 2"


def test_money_in_two_parts():
    assert [mv.money2(c) for c in (None, 0, 5, 10005, 12_345_678)] == ["—", "0c", "5c", "1g 0s", "1,234g 56s"]


def test_RS25_the_addon_rows_carry_each_row_in_the_page_order_with_its_gate():
    gear = facts(2, "Gear piece", 30.0, (mover(baseline=630000, level=800000, days=(700000,) * 14),), commodity=False,
                 cur=800000, tags=())
    mid = facts(7, "Mid", 200.0, (mover(baseline=6000, level=9000, held=3, units=10, before=10),), cur=None,
                tags=("Monster", "Alchemy"))
    out = staged([gear, facts(), hide(), mid])
    assert out["export"][UP] == [
        # 20,832 × 1466 = 30,539,712 c -> 3,054g, over 500g: gate 4; firstDay 20789 - 8 + 1 = 20782 (Nov 25)
        "13463;1466;3140;3405;132;3405;8;20782;rising;20832;3054;3395;2551;1;c;Herbalism;hold;4",
        "2;630000;800000;800000;27;3405;8;20782;rising;30;1890;3395;2551;1;g;;hold;4",     # 18,900,000 c
        # 200 × 6000 = 1,200,000 c = 120g: over 100g, under 250g; nothing listed; held 3, no supply up: buy
        "7;6000;;9000;50;3405;3;20787;rising;200;120;10;10;0;c;Monster/Alchemy;buy;2"]
    # 1,158 × 293,998 = 340,449,684 c -> 34,045g
    assert out["export"][DOWN] == [
        "15407;293998;215095;211848;-28;202797;8;20782;falling;1158;34045;182;91;1;c;Leatherworking;use;4"]
    assert DEC2 == 20789 and "export" not in out[UP]


def test_RS25_too_little_history_or_an_old_summary_exports_no_rows():
    short = staged([facts(), hide()], history=6)
    assert short["export"] == {UP: [], DOWN: []}
    assert short[UP]["short"] == ("Needs 9 days of hourly prices; this market has 6. "
                                  "Risers appear on their own once it does.")
    old = staged([facts(), hide()], schema=18)
    assert old["carried"] is False and old["export"] == {UP: [], DOWN: []}


def test_RS25_every_phrase_has_an_addon_id():
    assert sorted(mv.PHRASE_IDS.values()) == ["bounce", "buy", "dip", "hold", "low", "sell", "stash", "use"]
