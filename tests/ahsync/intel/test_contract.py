"""Tests for ahsync/intel/contract.py: the versioned intelligence document (AR2)."""
from __future__ import annotations

import json

import pytest

from dataclasses import asdict, replace

from ahsync.engine import profile
from ahsync.engine.risers import Mover
from ahsync.intel.contract import (
    INTEL_SCHEMA_VERSION, IntelVersionError, IntelWindow, ItemIntel, MarketIntelligence, from_json, to_json,
)

ITEM = ItemIntel(2589, 45, 40, 3_600_000, 50, 52, 40, 60, 1.5, 38.0, 4.0, 40.0, "books", {"books": 7}, 44, 20, 0.8,
                 False, 41.8, 61, 93, 7_200_000, ((45, 20, 3, 2), (50, 20, 4, 1)))


def item_of(text: str, key: str = "2589") -> dict:
    """One item of a document as an object, from schema 14's rows or an older schema's objects."""
    body = json.loads(text)
    row = body["items"][key]
    return dict(zip(body["item_fields"], row)) if "item_fields" in body else row


def test_AR2_intelligence_round_trips_and_a_newer_schema_is_refused():
    intel = MarketIntelligence("forever.pvp.horde.us", 1_000, 900, 1, {2589: ITEM})
    text = to_json(intel)
    assert from_json(text) == intel and to_json(from_json(text)) == text
    newer = json.loads(text)
    newer["schema_version"] = INTEL_SCHEMA_VERSION + 1
    with pytest.raises(IntelVersionError, match="newer AHSync"):
        from_json(json.dumps(newer))


def test_serialization_is_deterministic_with_sorted_item_keys():
    a = MarketIntelligence("m", 1, None, 1, {2: ITEM, 1: ITEM})
    b = MarketIntelligence("m", 1, None, 1, {1: ITEM, 2: ITEM})
    assert to_json(a) == to_json(b)
    assert list(json.loads(to_json(a))["items"]) == ["1", "2"]


def test_patterns_windows_and_curve_round_trip():
    window = IntelWindow(42, 3, 43, 1.12, 7)
    item = replace(ITEM, how=",".join(["1000"] * 168), how_weeks=",".join(["7"] * 168), sales_how="",
                   sales_weeks="", seasonality=60, sell_windows=(window,),
                   buy_windows=(IntelWindow(3, 2, 3, 0.9, 7),), curve="#" * 192, curve_hour=480_000)
    intel = MarketIntelligence("m", 1, None, 1, {2589: item})
    assert from_json(to_json(intel)) == intel


def test_a_version_1_document_reads_with_no_patterns():
    body = json.loads(to_json(MarketIntelligence("m", 1, None, 1, {2589: ITEM}), schema=13))   # items as objects
    body["schema_version"] = 1
    for name in ("how", "how_weeks", "sales_how", "sales_weeks", "supply_how", "supply_weeks", "seasonality",
                 "sell_windows", "buy_windows", "curve", "curve_hour"):
        del body["items"]["2589"][name]
    item = from_json(json.dumps(body)).items[2589]
    assert (item.how, item.sell_windows, item.curve, item.seasonality) == ("", (), "", None)


def test_a_version_2_document_drops_its_unpacked_profiles():
    body = json.loads(to_json(MarketIntelligence("m", 1, None, 1, {2589: ITEM}), schema=13))
    body["schema_version"] = 2
    body["items"]["2589"].update(how=[1.0] * 168, how_weeks=[7] * 168)
    item = from_json(json.dumps(body)).items[2589]
    assert (item.how, item.how_weeks) == ("", "")


def test_W15_windows_carry_their_forecast_and_a_version_8_document_reads_it_as_none():
    window = IntelWindow(42, 3, 43, 1.12, 7, 112, 46, 70)
    intel = MarketIntelligence("m", 1, None, 1, {2589: replace(ITEM, sell_windows=(window,), buy_windows=(window,))})
    assert from_json(to_json(intel)) == intel
    body = json.loads(to_json(intel, schema=13))
    body["schema_version"] = 8
    for name in ("sell_windows", "buy_windows"):
        for w in body["items"]["2589"][name]:
            for field in ("expected_price", "exec_qty", "conf"):
                del w[field]
    old = from_json(json.dumps(body)).items[2589].sell_windows[0]
    assert (old.start_slot, old.expected_price, old.exec_qty, old.conf) == (42, None, None, None)


def test_V23_supply_level_is_listed_now_else_the_median_daily_supply():
    from dataclasses import replace

    from ahsync.intel.contract import supply_level
    linen = ItemIntel(2589, 45, 20, 3_600_000, 49, 49, 40, 60, 0.0, 48.0, 0.0, 61.0, "ahf", {"ahf": 7}, 45, 20, 0.9,
                      False, 42.0, 86, 93, None, ())
    assert supply_level(linen) == 93
    assert supply_level(replace(linen, units_on_ah=None, median_daily_supply=70)) == 70
    assert supply_level(replace(linen, units_on_ah=None)) is None


def test_R33_others_supply_is_the_listed_supply_less_yours_and_never_the_median_less_yours():
    from dataclasses import replace

    from ahsync.intel.contract import others_supply
    linen = ItemIntel(2589, 45, 20, 3_600_000, 49, 49, 40, 60, 0.0, 48.0, 0.0, 61.0, "ahf", {"ahf": 7}, 45, 20, 0.9,
                      False, 42.0, 86, 93, None, ())
    assert others_supply(linen, 30) == 63 and others_supply(linen, 120) == 0
    assert others_supply(replace(linen, units_on_ah=None, median_daily_supply=50), 30) == 50
    assert others_supply(replace(linen, units_on_ah=None), 30) is None


def test_BZ51_the_buying_view_empties_the_book_of_an_item_the_newest_snapshot_didnt_list():
    from dataclasses import replace

    from ahsync.intel.contract import buying_view
    linen = ItemIntel(2589, 45, 20, 0, 49, 49, 40, 60, 0.0, 48.0, 0.0, 61.0, "ahf", {"ahf": 7}, 45, 20, 0.9,
                      False, 42.0, 86, 93, None, ((45, 20, 3, 1),))
    gone, scanned, never = replace(linen, cur_age_ms=30 * 3_600_000), replace(linen, cur_age_ms=-600_000), \
        replace(linen, cur=None, cur_age_ms=None)
    view = buying_view({1: linen, 2: gone, 3: scanned, 4: never}, 1_000)
    assert view[1] is linen and view[3] is scanned and view[4] is never          # listed then, or scanned since
    assert (view[2].cur, view[2].cur_qty, view[2].book, view[2].units_on_ah) == (None, None, (), 0)
    assert (view[2].med7, view[2].post_price) == (49, 45)                         # selling it still has its prices
    assert buying_view({2: gone}, None)[2] is gone                                # desktop-built: unchanged


def test_BZ15_schema_10_round_trips_its_cloud_fields_and_writes_schema_9_without_them():
    item = replace(ITEM, last_hour=(4.0, 1.0, 0.0), recent_closes="125,,120", recent_sold="4,,2",
                   recent_listed="0,,10", recent_units="10,,18")
    intel = MarketIntelligence("forever.normal.horde.us", 1_000, 2_000, 1, {2589: item},
                               catalog={2589: ("Linen Cloth", 1, 7, 13, None)}, coverage=((497_900, 497_950),),
                               settings={"default_sell_prob": 0.25})
    text = to_json(intel)
    assert intel.schema_version == INTEL_SCHEMA_VERSION
    assert from_json(text) == intel and to_json(from_json(text)) == text
    old = json.loads(to_json(intel, schema=9))
    assert old["schema_version"] == 9 and not {"catalog", "coverage", "settings"} & set(old)
    assert not {"last_hour", "recent_closes", "recent_sold", "recent_listed", "recent_units"} & set(old["items"]["2589"])
    assert from_json(json.dumps(old)) == replace(intel, schema_version=9, items={2589: ITEM}, catalog={}, coverage=(),
                                                 settings={})
    with pytest.raises(ValueError, match=f"cannot write schema {INTEL_SCHEMA_VERSION + 1}"):
        to_json(intel, schema=INTEL_SCHEMA_VERSION + 1)
    with pytest.raises(ValueError, match="cannot write schema 8"):
        to_json(intel, schema=8)


def test_BZ37_schema_11_carries_med14_and_schema_10_is_written_without_it():
    intel = MarketIntelligence("forever.normal.horde.us", 1_000, 2_000, 1, {2589: replace(ITEM, med14=52)})
    assert INTEL_SCHEMA_VERSION >= 11 and item_of(to_json(intel))["med14"] == 52
    assert from_json(to_json(intel)) == intel
    old = json.loads(to_json(intel, schema=10))
    assert old["schema_version"] == 10 and "med14" not in old["items"]["2589"]
    assert from_json(json.dumps(old)).items[2589].med14 is None                  # an older document: "—" in game


def test_BZ23_schema_12_carries_expired_share_and_schema_11_is_written_without_it():
    intel = MarketIntelligence("forever.normal.horde.us", 1_000, 2_000, 1,
                               {2589: replace(ITEM, expired_share=0.25, undercut_share=0.3)})
    assert INTEL_SCHEMA_VERSION >= 12 and item_of(to_json(intel))["expired_share"] == 0.25
    assert from_json(to_json(intel)) == intel
    old = json.loads(to_json(intel, schema=11))
    assert old["schema_version"] == 11 and "expired_share" not in old["items"]["2589"]
    assert "undercut_share" not in old["items"]["2589"]                          # BZ29's field is schema 12's too
    assert from_json(json.dumps(old)).items[2589].expired_share is None


def test_a_schema_9_document_reads_with_empty_cloud_fields():
    body = json.loads(to_json(MarketIntelligence("m", 1, None, 1, {2589: ITEM}), schema=9))
    intel = from_json(json.dumps(body))
    assert (intel.catalog, intel.coverage, intel.settings, intel.items[2589].last_hour) == ({}, (), {}, None)


def test_BZ41_schema_13_carries_the_market_lines_and_schema_12_is_written_without_them():
    sell = IntelWindow(114, 4, 115, 1.1, 1, 24, 20, 40, chance24=0.81)
    buy = IntelWindow(31, 3, 31, 0.9, 1, 17, 20, 40, found_share=0.64)
    item = replace(ITEM, commodity=True, sell_through=(0.79, 0.79, None), sell_through_how="mm-", supply7=14_859,
                   supply14=14_859, sell_chance=0.744, sell_windows=(sell,), buy_windows=(buy,))
    intel = replace(MarketIntelligence("forever.normal.horde.us", 1_000, 2_000, 1, {2589: item}), cancel_share=0.108)
    assert from_json(to_json(intel)) == intel
    old = json.loads(to_json(intel, schema=12))
    assert old["schema_version"] == 12 and "cancel_share" not in old
    assert not {"commodity", "sell_through", "sell_through_how", "supply7", "supply14", "sell_chance"} & set(old["items"]["2589"])
    assert "chance24" not in old["items"]["2589"]["sell_windows"][0] and "found_share" not in old["items"]["2589"]["buy_windows"][0]
    back = from_json(json.dumps(old)).items[2589]
    assert back.sell_through == (None, None, None) and back.sell_windows[0].chance24 is None


def test_BZ47_schema_14_writes_items_as_rows_and_schema_13_as_objects_with_plain_profiles():
    how, weeks = profile.pack(profile.Profile((0.76, 0.88) + (1.0,) * 166, (7,) * 168, (True,) * 168))
    intel = MarketIntelligence("m", 1, None, 1, {2589: replace(ITEM, how=how, how_weeks=weeks)})
    body = json.loads(to_json(intel))
    assert body["item_fields"] == sorted(body["item_fields"]) and len(body["items"]["2589"]) == len(body["item_fields"])
    assert (item_of(to_json(intel))["how"], item_of(to_json(intel))["how_weeks"]) == ("760,880,1000*166", "7*168")
    assert from_json(to_json(intel)) == intel
    old = json.loads(to_json(intel, schema=13))
    assert "item_fields" not in old and old["items"]["2589"]["how"] == ",".join(["760", "880"] + ["1000"] * 166)
    assert old["items"]["2589"]["how_weeks"] == ",".join(["7"] * 168)
    assert profile.unpack(from_json(json.dumps(old)).items[2589].how, weeks) == profile.unpack(how, weeks)
    row = body["items"]["2589"]
    for bad_row, bad_fields in ((row[:-1], body["item_fields"]), (dict.fromkeys(body["item_fields"]), body["item_fields"]),
                                (row, body["item_fields"][:-1] + body["item_fields"][:1]), (row, "fields")):
        with pytest.raises(ValueError):                              # a short, non-list or mislabelled row is refused
            from_json(json.dumps({**body, "items": {"2589": bad_row}, "item_fields": bad_fields}))



def test_BZ54_sold_med7_and_its_units_round_trip_in_schema_16_and_older_documents_read_none_and_0():
    intel = MarketIntelligence("m", 1_000, 900, 1, {2589: replace(ITEM, sold_med7=100, sold_units7=100.0)})
    back = from_json(to_json(intel)).items[2589]
    assert (back.sold_med7, back.sold_units7) == (100, 100.0)
    fifteen = json.loads(to_json(intel, schema=15))                      # what a schema-15 reader asks for
    assert "sold_med7" not in fifteen["item_fields"] and len(fifteen["items"]["2589"]) == len(fifteen["item_fields"])
    old = from_json(json.dumps(fifteen)).items[2589]
    assert (old.sold_med7, old.sold_units7) == (None, 0.0)


def test_BZ71_the_level_round_trips_in_schema_17_and_a_schema_16_document_is_priced_from_its_ask_level():
    from ahsync.engine.lifetime_prices import Level
    from ahsync.engine.sellprob import MarketSettings
    from ahsync.intel.contract import published_level
    curve = (80, 80, 100, 100, 100, 150, 150)
    linen = replace(ITEM, level=100, level_source="sold", level_units=30.0, sold_curve=curve)
    settings = MarketSettings(level_divides_by_pattern=True).to_dict()
    intel = MarketIntelligence("m", 1_000, 900, 1, {2589: linen}, settings=settings)
    back = from_json(to_json(intel))
    assert back.items[2589] == linen and back.settings["level_divides_by_pattern"] is True
    assert published_level(linen) == Level(100, "sold", 30.0, curve, 80, 150)
    sixteen = json.loads(to_json(intel, schema=16))                      # what this release still publishes beside it
    assert "level" not in sixteen["item_fields"] and "level_divides_by_pattern" not in sixteen["settings"]
    assert MarketSettings.from_dict(sixteen["settings"]) == MarketSettings()    # an older reader's settings still load
    assert MarketSettings.from_dict({**settings, "a_newer_key": 1}).level_divides_by_pattern is True   # skipped
    older = replace(from_json(json.dumps(sixteen)).items[2589], med7=60, med14=90, med30=120, p10_30=50)
    assert (older.level, older.level_source, older.sold_curve) == (None, None, None)
    assert published_level(older) == Level(77, "asks", 0.0, None, 50, 77)     # floor(540 ÷ 7), bounds p10_30 and it


def test_BZ73_the_sales_profile_round_trips_in_schema_18_and_an_older_document_derives_it_from_its_curve():
    from ahsync.intel.contract import published_profile
    curve = (80, 80, 100, 100, 100, 150, 150)
    linen = replace(ITEM, level=100, level_source="sold", level_units=30.0, sold_curve=curve, sales_profile="busy")
    intel = MarketIntelligence("m", 1_000, 900, 1, {2589: linen})
    assert from_json(to_json(intel)).items[2589] == linen and published_profile(linen) == "busy"
    seventeen = json.loads(to_json(intel, schema=17))                      # what this release still publishes beside it
    assert "sales_profile" not in seventeen["item_fields"]
    older = from_json(json.dumps(seventeen)).items[2589]
    assert older.sales_profile is None and published_profile(older) == "busy"      # the curve, unheld
    held_thin = replace(linen, sales_profile="thin")                       # a curve today, but not yet 3 days
    assert published_profile(held_thin) == "thin"


RISE = Mover("up", 1466, 3405, 3405, 8, "rising", 3395, 2551,
             (1594, 1380, 1399, 1569, 1466, 1431, 1495, 1788, 1881, 1799, 1873, 2268, 2492, 3405))
FALL = Mover("down", 294_000, 211_800, 211_800, 8, "falling", 182, 91, (None,) * 13 + (211_800,))


def movers_document(movers: dict[int, tuple[Mover, ...]]) -> MarketIntelligence:
    """A document whose items carry the given movers, the rest none."""
    return MarketIntelligence("m", 1_000, 900, 1, {k: replace(ITEM, key=k, movers=m) for k, m in movers.items()})


def test_BZ75_movers_round_trip_in_schema_19_and_the_schema_18_copy_has_no_column():
    intel = movers_document({1: (RISE,), 2: (FALL,), 3: (RISE, FALL), 4: ()})
    back = from_json(to_json(intel))
    assert {k: i.movers for k, i in back.items.items()} == {1: (RISE,), 2: (FALL,), 3: (RISE, FALL), 4: ()}
    assert back.items[2].movers[0].days[:13] == (None,) * 13                   # None kept
    eighteen = json.loads(to_json(intel, schema=18))
    assert eighteen["schema_version"] == 18 and "movers" not in eighteen["item_fields"]
    assert all(i.movers == () for i in from_json(json.dumps(eighteen)).items.values())   # an 18 reader: no movers


@pytest.mark.parametrize("bad", [
    {k: v for k, v in asdict(RISE).items() if k != "state"},                 # a missing field
    {**asdict(RISE), "baseline": -1466},                                     # a negative baseline
    {**asdict(RISE), "direction": "sideways"},                               # neither up nor down
    {**asdict(RISE), "days": list(RISE.days[1:])},                           # 13 day medians
    {**asdict(RISE), "state": "falling"},                                    # a faller's state on a riser
    {**asdict(RISE), "held_days": True},                                     # a bool is not a count
])
def test_FM93_a_malformed_mover_drops_that_items_movers_alone_with_one_log_line(bad, caplog):
    body = json.loads(to_json(movers_document({1: (RISE,), 2: (RISE, FALL)})))
    row = dict(zip(body["item_fields"], body["items"]["1"]))
    row["movers"] = [{**bad, "days": list(bad["days"])} if "days" in bad else bad]
    body["items"]["1"] = [row[name] for name in body["item_fields"]]
    with caplog.at_level("WARNING", logger="ahsync.intel.contract"):
        items = from_json(json.dumps(body)).items
    assert items[1].movers == () and items[2].movers == (RISE, FALL)
    assert len(caplog.records) == 1 and "item '1':" in caplog.records[0].getMessage()


def test_FM93_two_records_in_one_direction_or_a_non_list_are_dropped_too(caplog):
    body = json.loads(to_json(movers_document({1: (RISE,)})))
    index = body["item_fields"].index("movers")
    for value in ([body["items"]["1"][index][0]] * 2, {"up": 1}):
        body["items"]["1"][index] = value
        assert from_json(json.dumps(body)).items[1].movers == ()
    assert len(caplog.records) == 2


def cheap_document(facts: dict[int, tuple]) -> MarketIntelligence:
    """A document whose items carry the given (cheap_seen_ms, cheap_times7, cheap_wait_h)."""
    return MarketIntelligence("m", 1_000, 900, 1, {
        k: replace(ITEM, key=k, cheap_seen_ms=f[0], cheap_times7=f[1], cheap_wait_h=f[2]) for k, f in facts.items()})


def test_BZ77_cheap_facts_round_trip_in_schema_20_and_the_schema_19_copy_has_no_columns():
    intel = cheap_document({1: (900, 6, 5), 2: (None, None, None), 3: (0, 0, None)})
    back = from_json(to_json(intel))
    assert {k: (i.cheap_seen_ms, i.cheap_times7, i.cheap_wait_h) for k, i in back.items.items()} == {
        1: (900, 6, 5), 2: (None, None, None), 3: (0, 0, None)}
    nineteen = json.loads(to_json(intel, schema=19))
    assert nineteen["schema_version"] == 19
    assert not {"cheap_seen_ms", "cheap_times7", "cheap_wait_h"} & set(nineteen["item_fields"])
    assert all(i.cheap_seen_ms is None for i in from_json(json.dumps(nineteen)).items.values())


@pytest.mark.parametrize("bad", [
    {"cheap_seen_ms": "900"},                        # text
    {"cheap_seen_ms": -1},                           # negative
    {"cheap_seen_ms": 1_001},                        # after the document's newest observation (built 1,000)
    {"cheap_times7": -2},                            # a negative count
    {"cheap_wait_h": True},                          # a bool is not a count
])
def test_FM96_a_malformed_cheap_fact_drops_that_items_three_with_one_log_line(bad, caplog):
    body = json.loads(to_json(cheap_document({1: (900, 6, 5), 2: (800, 3, 2)})))
    row = dict(zip(body["item_fields"], body["items"]["1"]))
    row.update(bad)
    body["items"]["1"] = [row[name] for name in body["item_fields"]]
    with caplog.at_level("WARNING", logger="ahsync.intel.contract"):
        items = from_json(json.dumps(body)).items
    assert (items[1].cheap_seen_ms, items[1].cheap_times7, items[1].cheap_wait_h) == (None, None, None)
    assert (items[2].cheap_seen_ms, items[2].cheap_times7, items[2].cheap_wait_h) == (800, 3, 2)
    assert len(caplog.records) == 1 and "item '1':" in caplog.records[0].getMessage()


def test_FM96_a_document_missing_one_cheap_field_drops_the_facts_and_is_still_read(caplog):
    body = json.loads(to_json(cheap_document({1: (900, 6, 5), 2: (800, 3, 2)})))
    index = body["item_fields"].index("cheap_times7")
    del body["item_fields"][index]
    for row in body["items"].values():
        del row[index]
    items = from_json(json.dumps(body)).items
    assert all((i.cheap_seen_ms, i.cheap_times7, i.cheap_wait_h) == (None, None, None) for i in items.values())
    assert len(caplog.records) == 2


def test_the_reader_puts_the_riser_first_whatever_the_document_order():
    body = json.loads(to_json(movers_document({1: (RISE, FALL)})))
    index = body["item_fields"].index("movers")
    body["items"]["1"][index].reverse()
    assert from_json(json.dumps(body)).items[1].movers == (RISE, FALL)


def test_BZ49_unseen_per_day_round_trips_in_schema_15_and_is_left_out_of_older_rows():
    intel = MarketIntelligence("m", 1_000, 900, 1, {2589: replace(ITEM, unseen_per_day=11.76)})
    assert from_json(to_json(intel)).items[2589].unseen_per_day == 11.76
    fourteen = json.loads(to_json(intel, schema=14))                     # the compact rows an older reader asks for
    assert "unseen_per_day" not in fourteen["item_fields"] and len(fourteen["items"]["2589"]) == len(fourteen["item_fields"])
    assert from_json(json.dumps(fourteen)).items[2589].unseen_per_day is None
    assert "unseen_per_day" not in item_of(to_json(intel, schema=13))


def test_P28_price_acceptance_reads_the_documents_level_curve_and_pattern():
    from ahsync.engine import profile
    from ahsync.engine.sellprob import Acceptance
    from ahsync.intel.contract import price_acceptance
    curve = (80, 80, 100, 100, 100, 150, 150)
    how = profile.pack(profile.Profile(tuple([1.0] * 167 + [1.5]), tuple([6] * 168), tuple([True] * 168)))[0]
    linen = replace(ITEM, level=100, level_source="sold", level_units=30.0, sold_curve=curve, how=how)
    assert price_acceptance(linen) == Acceptance(100, curve, profile.unpack_values(how), "busy")   # a curve, no profile stored
    older = replace(ITEM, med7=60, med14=90, med30=120, p10_30=50, how="")
    assert price_acceptance(older) == Acceptance(77, None, None, "rare")    # the ask level, no curve: a = 1 everywhere


def test_R43_a_disenchants_mats_under_full_value_are_worth_their_post_price_less_the_cut():
    from dataclasses import replace

    from ahsync.intel.contract import unit_value, valued
    dust = ItemIntel(10940, 601, 200, 3_600_000, 600, 600, 550, 650, 0.0, 2000.0, 0.0, 2000.0, "ahf", {"ahf": 7}, 600,
                     20, 0.5, False, 290.0, 80, 200, None, ())     # post price 6 s; E_post ÷ q 2 s 90 c (P 0.5)
    stats = {10940: dust}
    assert valued(stats, "expected", -1.0) is stats                     # the document's sell_value, untouched
    assert valued(stats, "full", -1.0)[10940].sell_value == 570.0     # 600 × 0.95
    falling = replace(dust, trend7=-2.0)                                # −2% a day, at or under −1%: falling
    assert unit_value(falling, "full", -1.0) == 290.0                   # keeps E_post ÷ q
    assert unit_value(replace(dust, post_price=None), "full", -1.0) is None


def big_document(n: int) -> MarketIntelligence:
    """n items, each with its own profile strings and two windows, like a live summary's."""
    def packed(k: int) -> tuple[str, str]:
        values = tuple(0.5 + ((k * 7 + slot * 13) % 97) / 97 for slot in range(168))
        return profile.pack(profile.Profile(values, (5,) * 168, (True,) * 168))
    items = {}
    for k in range(1, n + 1):
        how, weeks = packed(k)
        items[k] = replace(ITEM, key=k, how=how, how_weeks=weeks, sales_how=how, sales_weeks=weeks,
                           supply_how=how, supply_weeks=weeks, curve="#" * 192, curve_hour=480_000,
                           sell_windows=(IntelWindow(k % 168, 3, k % 168, 1.1, 5),), buy_windows=(IntelWindow(3, 2, 3, 0.9, 5),))
    return MarketIntelligence("m", 1, None, 1, items)


def test_BZ80_a_summary_is_read_one_item_at_a_time_and_broken_texts_are_refused():
    import gc
    import tracemalloc
    intel = big_document(3000)
    text = to_json(intel)
    gc.collect()
    tracemalloc.start()
    read = from_json(text)
    gc.collect()
    held, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    assert read == intel
    assert peak < 1.2 * held, (peak, held)                      # the whole tree at once needed about 1.35 x
    assert from_json(json.dumps(json.loads(text), indent=1, sort_keys=True)) == intel    # whitespace anywhere
    body = json.loads(text)
    short = {**body, "items": {"1": body["items"]["1"][:-1]}}
    for broken in (text + "x", json.dumps({**body, "items": [body["items"]["1"]]}), json.dumps(short)):
        with pytest.raises(ValueError):
            from_json(broken)
    first = json.dumps(body)[:-1]                       # a repeated item key: its last value counts, as json.loads
    repeated = first.replace('"items":{"1":', '"items":{"1":[1],"1":', 1) + "}"
    assert from_json(repeated) == intel
    newer = {k: v for k, v in body.items() if k != "items"} | {"schema_version": INTEL_SCHEMA_VERSION + 1}
    for odd_items in ({}, {"items": []}):                # a newer schema is refused as one, whatever its items
        with pytest.raises(IntelVersionError):
            from_json(json.dumps(newer | odd_items))
