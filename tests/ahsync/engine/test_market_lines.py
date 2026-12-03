"""Tests for ahsync/engine/market_lines.py: the item detail's market lines (D105) and the tooltip's rules they share."""
from __future__ import annotations

from ahsync.engine.market_lines import (BestWindow, LineFacts, Mat, age_text, coverage_text, delta_span, line_parts,
                                        market_lines, percent, qualifier, strength, window_text)

TUE_1800, WED_0300, FRI_1700, SAT_1700, SUN_1700 = 24 + 18, 2 * 24 + 3, 4 * 24 + 17, 5 * 24 + 17, 6 * 24 + 17   # UTC slots
FRI_1800 = 4 * 24 + 18


def rows(f: LineFacts, offset_ms: int = 0) -> list[tuple]:
    """Each row as (label, now text, 7d, 14d, 30d, word, word class)."""
    return [(r["label"], "".join(t for t, _ in r["now"]), r["d7"], r["d14"], r["d30"], r["word"], r["word_class"])
            for r in market_lines(f, offset_ms)["rows"]]


# TT38's item: 5s 36c now, 6 weeks of data; its windows best first.
SELLS = (BestWindow(610, FRI_1700, 4, 5, 0.84), BestWindow(599, SUN_1700, 4, 4, 0.799),
         BestWindow(588, SAT_1700, 4, 4, 0.499), BestWindow(700, TUE_1800, 2, 1, 0.99))     # the 4th: seen once
BUYS = (BestWindow(526, TUE_1800, 4, 5, 0.50), BestWindow(538, WED_0300, 4, 4, None))
LINEN = LineFacts(536, 0, 536, 536, 536, 24_808, 14_859, 14_859, 14_859, 0.744, True, (0.79, 0.79, 0.79), "mmm",
                  BUYS, SELLS, None, "2c", 33, 6)


def test_D105_the_item_detail_shows_the_tooltips_lines_as_one_table():
    payload = market_lines(LINEN, 0)
    assert payload["heading"] == "Market lines (the tooltip's; the market's data covers 5% of the last 30 days)"
    assert rows(LINEN) == [
        ("Market Price", "5s 36c now", "5s 36c", "5s 36c", "5s 36c", "steady", ""),
        ("Market Inventory", "24,808 listed", "14,859", "14,859", "14,859", "high", "amber"),
        ("Sell Chance Now", "74% at 5s 36c", "79%", "79%", "79%", "", ""),
        ("Best Buy Time", "", "", "", "", "pattern", ""),
        ("", "1. Tue 18:00–22:00 · 5s 26c · −10c · 5/6 wk", "", "", "", "", ""),
        ("", "2. Wed 03:00–07:00 · 5s 38c · +2c · 4/6 wk", "", "", "", "", ""),
        ("Best Sell Time", "", "", "", "", "pattern", ""),
        ("", "1. Fri 17:00–21:00 · 6s 10c · +74c · 5/6 wk", "", "", "", "", ""),
        ("", "2. Sun 17:00–21:00 · 5s 99c · +63c · 4/6 wk", "", "", "", "", ""),
        ("", "3. Sat 17:00–21:00 · 5s 88c · +52c · 4/6 wk", "", "", "", "", ""),
        ("Vendor Price", "2c", "", "", "", "", "")]
    assert all(r["help"] for r in payload["rows"] if r["label"])


def test_D105_each_window_is_coloured_by_its_percentage_and_its_change_by_the_better_side():
    lines = market_lines(LINEN, 0)["rows"]
    assert lines[4]["now"] == [["1. Tue 18:00–22:00 · 5s 26c · ", "amber"], ["−10c", "pos"], [" · 5/6 wk", "amber"]]
    assert lines[5]["now"] == [["2. Wed 03:00–07:00 · 5s 38c · ", ""], ["+2c", "neg"], [" · 4/6 wk", ""]]
    assert [r["now"][0][1] for r in lines[7:10]] == ["pos", "amber", "neg"] and lines[7]["indent"] is True
    level = LineFacts(**{**LINEN.__dict__, "buy": (BestWindow(536, TUE_1800, 4, 5, 0.9),)})
    assert market_lines(level, 0)["rows"][4]["now"] == [["1. Tue 18:00–22:00 · 5s 36c · 0c · 5/6 wk", "pos"]]


def test_D105_gear_shows_its_disenchant_value_and_a_side_without_windows_says_why():
    gloves = LineFacts(100, 0, 100, 100, 100, 1_713, 2_751, 2_751, 2_751, 0.05, False, (0.0623, 0.0623, 0.0623), "eee",
                       (), (BestWindow(110, FRI_1800, 1, 1, 0.09),),
                       (Mat(0.8, 1, 2, "Strange Dust", 25), Mat(0.2, 1, 2, "Lesser Magic Essence", 110)),
                       "24c · from the game", 33)
    out = rows(gloves)
    assert out[1] == ("Market Inventory", "1,713 listed", "2,751", "2,751", "2,751", "low", "amber")
    assert out[2] == ("Sell Chance Now", "5% at 1s", "6%", "6%", "6%", "est.", "amber")
    assert out[3] == ("Best Time", "not enough history yet", "", "", "", "", "")   # its only window seen once (TT52)
    assert out[4:] == [("Disenchant Value", "37% below AH · 63c", "", "", "", "", ""),
                       ("80% · 1.5 Strange Dust @ 25c", "30c", "", "", "", "", ""),
                       ("20% · 1.5 Lesser Magic Essence @ 1s 10c", "33c", "", "", "", "", ""),
                       ("Vendor Price", "24c · from the game", "", "", "", "", "")]
    lines = market_lines(gloves, 0)["rows"]
    assert lines[3]["now"] == [["not enough history yet", "muted"]]
    assert lines[4]["now"][0] == ["37% below AH", "neg"] and lines[5]["indent"] is True


def test_D105_missing_values_read_as_dashes():
    bare = LineFacts(None, None, None, None, 10, None, None, None, None, None, None)
    assert rows(bare) == [("Market Price", "none listed", "—", "—", "10c", "", ""),
                          ("Market Inventory", "0 listed", "—", "—", "—", "", ""),
                          ("Sell Chance Now", "—", "—", "—", "—", "", ""),
                          ("Best Time", "not enough history yet", "", "", "", "", ""),     # no pattern (TT52)
                          ("Vendor Price", "unknown", "", "", "", "", "")]
    assert market_lines(bare, 0)["heading"].endswith("covers — of the last 30 days)")
    thin = LineFacts(19, 2 * 3_600_000, 21, None, None, 5, None, None, None, 0.3, True, (0.41, None, None), "c--",
                     (BestWindow(None, 0, 4, 2, None),), (BestWindow(24, FRI_1800, 1, 7, None),), None, "2c", 720)
    out = rows(thin)
    assert out[0][1] == "19c (2 h)" and out[2] == ("Sell Chance Now", "30% at 19c", "41%", "—", "—", "class est.", "amber")
    assert out[4][1] == "1. Mon 00:00–04:00 · — · 2 wk"                       # no price, no weeks of data
    assert out[5:7] == [("Best Sell Time", "", "", "", "", "established", ""),
                        ("", "1. Fri 18:00–19:00 · 24c · +5c · 7 wk", "", "", "", "", "")]   # no percentage: plain
    assert rows(thin, 2 * 3_600_000)[6][1] == "1. Fri 20:00–21:00 · 24c · +5c · 7 wk"           # local time
    same = LineFacts(100, 0, None, None, None, None, None, None, None, None, None,
                     mats=(Mat(1.0, 1, 1, "Dust", 100), Mat(0.5, 1, 1, "Shard", None)))
    de = market_lines(same, 0)["rows"][4:7]
    assert [r["now"] for r in de] == [[["same as AH", ""], [" · 1s", ""]], [["1s", ""]], [["no price", "amber"]]]
    assert market_lines(LineFacts(None, None, None, None, None, None, None, None, None, None, None,
                                  mats=(Mat(1.0, 1, 1, "Dust", 100),)), 0)["rows"][4]["now"] == [["1s", ""]]


def test_TT52_best_time_says_the_price_is_steady_when_no_hour_beats_the_level():
    steady = LineFacts(**{**LINEN.__dict__, "buy": (), "sell": ()})                     # 6 weeks of data
    lines = market_lines(steady, 0)["rows"]
    assert [(r["label"], r["now"]) for r in lines[3:5]] == [("Best Time", [["price is steady", "muted"]]),
                                                             ("Vendor Price", [["2c", ""]])]
    assert lines[3]["help"]
    thin = LineFacts(**{**steady.__dict__, "data_weeks": 1})
    unknown = LineFacts(**{**steady.__dict__, "data_weeks": None})
    assert [rows(f)[3][:2] for f in (thin, unknown)] == [("Best Time", "not enough history yet")] * 2
    one_side = LineFacts(**{**LINEN.__dict__, "buy": ()})
    assert [r[:2] for r in rows(one_side)[3:5]] == [("Best Buy Time", "no hour is reliably cheaper"),
                                                     ("Best Sell Time", "")]                        # TT38 as before


def test_window_text_delta_span_and_line_parts_as_the_addon_writes_them():
    assert window_text(167, 3, 0) == "Sun 23:00–02:00" and window_text(0, 4, 3_600_000) == "Mon 01:00–05:00"
    assert [delta_span("sell", 610, 536), delta_span("buy", 610, 536), delta_span("sell", 536, 536),
            delta_span("buy", None, 536), delta_span("sell", 5, None)] == [["+74c", "pos"], ["+74c", "neg"], None, None,
                                                                          None]
    assert line_parts("1. x · 5c · 3 wk", None, "pos") == [["1. x · 5c · 3 wk", "pos"]]
    assert line_parts("1. x · 5c · 3 wk", ["+9c", "pos"], "") == [["1. x · 5c · 3 wk", ""]]   # not in the line


def test_TT34_the_qualifier_word_as_the_addon_says_it():
    words = [qualifier(*v)[0] for v in ((130, 120, 110, 100), (100, 104, 108, 112), (70, 100, 105, 110),
                                         (24808, 14859, 14859, 14859), (1713, 2751, 2751, 2751), (105, 100, 98, 96))]
    assert words == ["rising", "steady", "low", "high", "low", "steady"]
    assert [qualifier(90, 100, 110, 120), qualifier(110, 100, None, None), qualifier(40, None, 50, 60)] == [
        ("falling", "neg"), ("high", "amber"), (None, "")]
    assert qualifier(130, 120, 110, 100) == ("rising", "pos")


def test_TT40_coverage_and_the_shared_rounding_of_shares():
    assert [coverage_text(h) for h in (33, 720, 719, 0, None)] == [
        "5% coverage", "100% coverage", "100% coverage", "— coverage", "— coverage"]
    assert [percent(s) for s in (0.744, 0.7445, 0.0623, 0.0, None)] == ["74%", "75%", "6%", "0%", "—"]   # as the file
    assert [age_text(a) for a in (20_000, 25 * 60_000, 2 * 3_600_000, 3 * 86_400_000, None)] == [
        "now", "25 min", "2 h", "3 d", "now"]
    assert [strength(w) for w in (2, 3, 5, 6)] == [("early", "amber"), ("pattern", ""), ("pattern", ""),
                                                    ("established", "")]
