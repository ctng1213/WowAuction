"""The item detail's market lines: the tooltip's lines as a table (SPEC §3.5 item detail, §4.3; D105).

The same numbers and words as the addon's tooltip (`UI/TooltipView.lua`, TT34-TT41): Market Price, Market Inventory,
Sell Chance Now, Best Buy and Best Sell Time, Disenchant Value and Vendor Price, each one row with its value now, its
7, 14 and 30-day values and its word. Shares round as the market file carries them (thousandths, then a whole percent
half up), so the dashboard and the tooltip never differ by a point. Pure: facts in, rows out.
"""
from __future__ import annotations

from dataclasses import dataclass

from ahsync.engine.do_next import MIN_WINDOW_WEEKS, buy_window_line, sell_window_line, window_shown, window_tone
from ahsync.engine.patterns import WEEKDAYS
from ahsync.engine.views import delta_percent, money, round_half_up, signed_money

HOUR_MS = 3_600_000
MINUTE_MS = 60_000
SLOTS = 168
COVERAGE_HOURS = 720           # the last 30 days (TT40)
HELP = {
    "Market Price": "The lowest listing now, against the medians of the hourly lowest listing over 7, 14 and 30 days.",
    "Market Inventory": "Units on the AH now, against the typical units listed over 7, 14 and 30 days: a stock, "
                        "never sales.",
    "Sell Chance Now": "Now: the chance a 24 h auction posted now at the market price sells before it expires. 7, 14 "
                       "and 30 days: the share of listings at the lowest price that sold.",
    "Best Buy Time": "Up to 3 buying windows seen in 2 weeks or more: the plan's price there, its change against now "
                     "and the weeks seen; coloured by how often it offered that price.",
    "Best Sell Time": "Up to 3 selling windows seen in 2 weeks or more: the plan's price there, its change against now "
                      "and the weeks seen; coloured by the chance a 24 h post then sells.",
    "Best Time": "No hour to wait for: price is steady when no hour of the week prices better than the typical price, "
                 "so buy or sell when it suits you; not enough history yet under 2 weeks of a pattern.",
    "Disenchant Value": "One disenchant's materials at their prices now, against the item's price now.",
    "Vendor Price": "What a merchant pays for one.",
}


@dataclass(frozen=True)
class BestWindow:
    """One of an item's buying or selling windows, as its line shows it (TT38, D105)."""

    price: int | None             # its expected price, copper (the plan's price there)
    start_slot: int               # its first hour, UTC slot 0-167
    hours: int                    # its length in hours
    weeks: int                    # weeks it was seen
    pct: float | None             # a selling window's 24 h chance or a buying window's found share, 0-1


@dataclass(frozen=True)
class Mat:
    """One possible disenchant material (TT39)."""

    chance: float                 # 0-1
    qty_min: int
    qty_max: int
    name: str
    price: int | None             # its price now, copper; None = no price


@dataclass(frozen=True)
class LineFacts:
    """What the market lines need about one item (from its intelligence, catalog and the market's coverage)."""

    cur: int | None               # lowest listing, copper
    cur_age_ms: int | None
    med7: int | None
    med14: int | None
    med30: int | None
    listed: int | None            # units on the AH now
    supply7: int | None
    supply14: int | None
    supply30: int | None
    sell_chance: float | None     # 0-1, a 24 h post at cur (TT37)
    commodity: bool | None
    sell_through: tuple[float | None, float | None, float | None] = (None, None, None)
    sell_through_how: str = "---"
    buy: tuple[BestWindow, ...] = ()      # best first
    sell: tuple[BestWindow, ...] = ()
    mats: tuple[Mat, ...] | None = None    # None when the item can't be disenchanted
    vendor: str = "unknown"                # item_detail.vendor_text's line
    coverage30: int | None = None          # hours the market was observed in the last 720
    data_weeks: int | None = None          # the item's weeks of data (market_lua.data_weeks), for "5/6 wk"


def qualifier(now: int | None, v7: int | None, v14: int | None, v30: int | None) -> tuple[str | None, str]:
    """The qualifier word (SPEC §4.3, TT34): the addon's `TooltipView.Qualifier`, the same integer rule.

    Args:
        now: The value now.
        v7: Its 7-day value.
        v14: Its 14-day value.
        v30: Its 30-day value.

    Returns:
        ("rising" | "falling" | "high" | "low" | "steady", its class "pos" | "neg" | "amber" | ""); (None, "") without
        now and the 7-day value.
    """
    if now is None or v7 is None:
        return None, ""
    if v14 is not None and v30 is not None:
        if now * 100 >= v7 * 105 and v7 * 100 >= v14 * 105 and v14 * 100 >= v30 * 105:
            return "rising", "pos"
        if now * 100 <= v7 * 95 and v7 * 100 <= v14 * 95 and v14 * 100 <= v30 * 95:
            return "falling", "neg"
    if now * 10 >= v7 * 11:
        return "high", "amber"
    if now * 10 <= v7 * 9:
        return "low", "amber"
    return "steady", ""


def percent(share: float | None) -> str:
    """A share as the tooltip shows it: thousandths half up (the market file), then a whole percent half up.

    Args:
        share: 0-1, or None.

    Returns:
        "74%"; "—" for None.
    """
    if share is None:
        return "—"
    return f"{(round_half_up(share * 1000) + 5) // 10}%"


def coverage_text(hours: int | None) -> str:
    """The market's coverage (TT40): observed hours of the last 720, half up to a whole percent.

    Args:
        hours: Observed hours, or None.

    Returns:
        "5% coverage"; "— coverage" without observed hours.
    """
    if not hours or hours <= 0:
        return "— coverage"
    return f"{(hours * 200 + 720) // 1440}% coverage"


def age_text(age_ms: int | None) -> str:
    """A price's age as the tooltip says it (`TooltipView.AgeText`).

    Args:
        age_ms: ms, or None.

    Returns:
        "now" under a minute, "25 min", "2 h" or "3 d".
    """
    minutes = max(0, age_ms or 0) // MINUTE_MS
    if minutes < 1:
        return "now"
    if minutes < 60:
        return f"{minutes} min"
    return f"{minutes // 60} h" if minutes < 1440 else f"{minutes // 1440} d"


def strength(weeks: int) -> tuple[str, str]:
    """A window's strength word (TT28) and its class.

    Args:
        weeks: Weeks of data behind the window.

    Returns:
        ("early", "amber") under 3 weeks, ("pattern", "") under 6, else ("established", "").
    """
    if weeks < 3:
        return "early", "amber"
    return ("pattern" if weeks < 6 else "established"), ""


def _row(label: str, now: list[list[str]], values: tuple = ("", "", ""), word: str | None = None,
         word_class: str = "", indent: bool = False) -> dict:
    """One table row.

    Args:
        label: The line's name.
        now: Its value now as [text, class] parts.
        values: Its 7, 14 and 30-day texts.
        word: Its word, or None.
        word_class: The word's class.
        indent: A disenchant material under its title.

    Returns:
        {"label", "help", "now": [[text, class]], "d7", "d14", "d30", "word", "word_class", "indent"}.
    """
    return {"label": label, "help": HELP.get(label, ""), "now": now, "d7": values[0], "d14": values[1],
            "d30": values[2], "word": word or "", "word_class": word_class, "indent": indent}


def _thousands(units: int | None) -> str:
    """Units with thousands separators.

    Args:
        units: A count, or None.

    Returns:
        "14,859"; "—" for None.
    """
    return "—" if units is None else f"{units:,}"


def window_text(start_slot: int, hours: int, offset_ms: int) -> str:
    """A window as the best-times lines write it, in local time (DN12, TT38; the addon's DoNextLines.WindowText).

    Args:
        start_slot: Its first hour of the week, 0 = Mon 00:00 UTC.
        hours: Its length in hours.
        offset_ms: Local time minus UTC, ms.

    Returns:
        "Thu 17:00–22:00".
    """
    start = (start_slot + offset_ms // HOUR_MS) % SLOTS
    return f"{WEEKDAYS[start // 24]} {start % 24:02d}:00–{(start + hours) % 24:02d}:00"


def delta_span(side: str, price: int | None, cur: int | None) -> list | None:
    """A window's change against now in its own colour (TT38, A110; the addon's DoNextLines.DeltaSpan).

    Args:
        side: "sell" | "buy".
        price: The window's price each, copper; None without one.
        cur: The price now, copper; None when not listed.

    Returns:
        [the change as the line writes it ("+74c", "−10c"), "pos" | "neg"]: green on the better side (selling
        above now, buying below it), red on the worse; None without a change (either unknown, or it rounds to 0).
    """
    if price is None or cur is None:
        return None
    sign = round_half_up(price - cur) * (-1 if side == "buy" else 1)
    if sign == 0:
        return None
    return [signed_money(price - cur), "pos" if sign > 0 else "neg"]


def line_parts(line: str, delta: list | None, cls: str) -> list[list[str]]:
    """A best-times line cut into coloured parts, so the page only draws them (DN12, TT38).

    Args:
        line: The whole line, its change written " · <change>" after the price.
        delta: delta_span's, or None.
        cls: The line's own colour class ("pos", "amber", "neg" or "").

    Returns:
        [[text, class], ...]: the line in its colour, its change in the change's colour.
    """
    at = -1 if delta is None else line.find(" · " + delta[0])
    if at < 0:
        return [[line, cls]]
    cut = at + 3 + len(delta[0])
    return [[line[:at + 3], cls], [delta[0], delta[1]], [line[cut:], cls]]


NO_WINDOW = {"sell": "no hour sells better than another", "buy": "no hour is reliably cheaper"}   # TT38
TONE_CLASS = {"good": "pos", "fair": "amber", "poor": "neg"}       # do_next.window_tone -> the page's classes


def _best(side: str, windows: tuple[BestWindow, ...], cur: int | None, data_weeks: int | None,
          offset_ms: int) -> list[dict]:
    """Best Buy / Best Sell Time as the item tooltip shows them (TT38, D105; the user, 2026-12-01).

    Args:
        side: "buy" | "sell".
        windows: The item's windows of that side, best first.
        cur: The price now, copper; None when not listed.
        data_weeks: The item's weeks of data; None when unknown.
        offset_ms: Local time minus UTC, ms.

    Returns:
        The title with the best shown window's strength as its word, then a line per window (the top 3 seen in 2
        weeks or more: "1. Fri 17:00–21:00 · 6s 10c · +74c · 5/6 wk"), coloured by its percentage, its change by the
        better side; with none shown, the title alone saying why, muted.
    """
    label = "Best Buy Time" if side == "buy" else "Best Sell Time"
    shown = [w for w in windows if window_shown(w.weeks)][:3]
    if not shown:
        return [_row(label, [[NO_WINDOW[side], "muted"]])]
    word, cls = strength(shown[0].weeks)
    write = buy_window_line if side == "buy" else sell_window_line
    rows = [_row(label, [], word=word, word_class=cls)]
    for n, w in enumerate(shown, 1):
        line = write(n, window_text(w.start_slot, w.hours, offset_ms), w.price, w.weeks, data_weeks, cur)
        tone = TONE_CLASS.get(window_tone(None if w.pct is None else round_half_up(w.pct * 1000)) or "", "")
        rows.append(_row("", line_parts(line, delta_span(side, w.price, cur), tone), indent=True))
    return rows


def _best_times(f: LineFacts, offset_ms: int) -> list[dict]:
    """Best Buy and Best Sell Time, or one "Best Time" line when neither side has a window to show (TT38, TT52).

    Args:
        f: The item's facts (its windows, price now and weeks of data).
        offset_ms: Local time minus UTC, ms.

    Returns:
        _best's rows for each side; with no window shown on either side, one muted "Best Time" row instead:
        "price is steady" when neither side has any window and the item has MIN_WINDOW_WEEKS or more weeks of data
        (no hour prices better than the level, W18, W19), else "not enough history yet" (no pattern, too few weeks,
        or only windows seen too few weeks to show).
    """
    if not any(window_shown(w.weeks) for w in f.buy + f.sell):
        steady = not (f.buy or f.sell) and f.data_weeks is not None and f.data_weeks >= MIN_WINDOW_WEEKS
        return [_row("Best Time", [["price is steady" if steady else "not enough history yet", "muted"]])]
    return _best("buy", f.buy, f.cur, f.data_weeks, offset_ms) + _best("sell", f.sell, f.cur, f.data_weeks, offset_ms)


def _disenchant(mats: tuple[Mat, ...], cur: int | None) -> list[dict]:
    """Disenchant Value (TT39): the comparison first, then the value; a row per material.

    Args:
        mats: The possible materials.
        cur: The item's price now.

    Returns:
        The title row, then one row per material.
    """
    total, rows = 0.0, []
    for m in mats:
        qty = (m.qty_min + m.qty_max) / 2
        label = f"{round_half_up(m.chance * 100)}% · {qty:g} {m.name}"
        if m.price is None:
            rows.append(_row(label, [["no price", "amber"]], indent=True))
            continue
        share = m.chance * qty * m.price
        total += share
        rows.append(_row(f"{label} @ {money(m.price)}", [[money(share), ""]], indent=True))
    delta = delta_percent(total, cur)
    now = [[money(total), ""]]
    if delta is not None:
        text = "same as AH" if delta == 0 else f"{abs(delta)}% {'above' if delta > 0 else 'below'} AH"
        now = [[text, "pos" if delta > 0 else "neg" if delta < 0 else ""], [f" · {money(total)}", ""]]
    return [_row("Disenchant Value", now)] + rows


def market_lines(f: LineFacts, offset_ms: int) -> dict:
    """The item detail's market lines (SPEC §3.5 item detail, D105; the tooltip's TT34-TT41 as one table).

    Args:
        f: The item's facts.
        offset_ms: Local time minus UTC, ms (the best hours are local).

    Returns:
        {"heading", "coverage", "rows": [row]} with rows Market Price, Market Inventory, Sell Chance Now, Best Buy
        Time and Best Sell Time (each a title, then up to 3 window lines, or the title saying why it has none; TT38;
        one "Best Time" row when neither side has a window, TT52),
        Disenchant Value and its materials (when it can
        be disenchanted) and Vendor Price.
    """
    word, cls = qualifier(f.cur, f.med7, f.med14, f.med30)
    price_now = "none listed" if f.cur is None else (
        f"{money(f.cur)} now" if age_text(f.cur_age_ms) == "now" else f"{money(f.cur)} ({age_text(f.cur_age_ms)})")
    rows = [_row("Market Price", [[price_now, ""]], (money(f.med7), money(f.med14), money(f.med30)), word, cls)]
    listed = f.listed or 0
    word, cls = qualifier(listed, f.supply7, f.supply14, f.supply30)
    rows.append(_row("Market Inventory", [[f"{listed:,} listed", ""]],
                     (_thousands(f.supply7), _thousands(f.supply14), _thousands(f.supply30)), word, cls))
    at = "" if f.cur is None else f" at {money(f.cur)}"
    est = "class est." if "c" in f.sell_through_how else ("est." if f.commodity is False else None)
    rows.append(_row("Sell Chance Now", [[f"{percent(f.sell_chance)}{at}", ""]],
                     tuple(percent(s) for s in f.sell_through), est, "amber" if est else ""))
    rows += _best_times(f, offset_ms)
    if f.mats is not None:
        rows += _disenchant(f.mats, f.cur)
    rows.append(_row("Vendor Price", [[f.vendor, ""]]))
    coverage = coverage_text(f.coverage30)
    covers = coverage.replace(" coverage", "")
    return {"heading": f"Market lines (the tooltip's; the market's data covers {covers} of the last 30 days)",
            "coverage": coverage, "rows": rows}
