"""The Do next list: one ranked list of what to do, biggest gain first (SPEC §3.4D.11, DN1-DN14).

How the funded plan is *shown*, never what is funded. The pages and the addon tab feed it plain records:

- `Row`: a funded opportunity, an actionable position or a mail step, each with what it would show (its
  net, cost, When text) and what decides its place (the value it ranks by, its sale hour, its chance, when
  its next step can be done and what it still waits for).
- `Settings`: now, the minimum profit and the timing premium.

`build` merges positions into the funded rows that use their units (DN6), places each row in Now or Later
(DN3, DN4; a buy timed for later is offered now at today's price when that still clears the minimum, DN5),
orders them by adjusted profit with a full tie-break (DN1, DN2), filters by Min chance, cuts the merged
ranking and groups it (DN8-DN10). The text helpers make every line the list shows (DN11-DN13) and the
best-times hover (DN12). Pure: `now_ms` in, no I/O, no clock. Ported to addon/AHProfit/UI/DoNext.lua
(shared scenarios: tests/scenarios/do_next.json).
"""
from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, replace

from ahsync.engine.timing import adjusted_profit
from ahsync.engine.views import money, round_half_up, signed_money

MIN_WINDOW_WEEKS = 2                               # a best-times window seen fewer weeks is not shown (DN12)
NO_SALE = 2 ** 53                                  # sorts a row without a sale hour after every dated one


@dataclass(frozen=True)
class Timed:
    """A funded row whose first step is a buy timed for a later, cheaper hour (SPEC §3.4D.11, DN5)."""

    slot_text: str              # its planned hour as the page writes it, e.g. "Tue 20:00"
    planned_cost: int           # what the plan pays for its units at that hour, copper: the buy only, no deposit
                                # or mats (they cost the same now; the user, 2026-12-02)
    cost_now: int | None        # what the book sells its units for now, cheapest first; None when it lacks them


@dataclass(frozen=True)
class Row:
    """One candidate row of the list (SPEC §3.4D.11 "The rows")."""

    row_id: str                 # unique: the last tie-break
    char_id: str                # who acts
    action: str                 # its badge: buy, craft, de, post, mail, collect, relist, ...
    item: str                   # the item's name
    key: int                    # the item's key (the dedupe matches positions by character and key)
    qty: int                    # units
    cost: int | None            # gold needed, copper; None shows "—"
    net: float | None           # expected net, float copper; None for a mail (its chain's net is elsewhere)
    rank_net: float             # what it ranks by: the net, a mail's chain net, a position's est. net now
    sale_ms: int | None         # its expected sale, UTC ms; None when unknown
    chance: float | None        # the chance it sells, in [0, 1]; None for a mail or a position
    ready_ms: int               # when its next step can be done, UTC ms
    waiting: str | None         # what it still waits for (mail in transit, a cooldown, mats): it is Later
    when: str                   # its When text: its step and its sale ("sell Thu 19:00")
    note: str | None = None     # an extra line under it (a mail's chain)
    timed: Timed | None = None  # a buy timed for later (DN5)
    path: str | None = None     # a Later row's path to profit (DN12)
    stock: bool = False         # a funded row whose actions use held stock: a position of the same
                                # character and item merges into it (DN6)
    position: bool = False      # an actionable position's own row


@dataclass(frozen=True)
class Settings:
    """What placing and ordering read (SPEC §3.4D.2, §3.4D.11)."""

    now_ms: int
    min_profit: int = 0         # copper (§3.4D.11)
    premium_base: float = 0.15
    premium_per_day: float = 0.05
    immediate_hours: int = 8


@dataclass(frozen=True)
class Placed:
    """A row as the list shows it."""

    row: Row
    now: bool                   # Now (doable this moment) or Later
    net: float | None           # the shown net: net_now for a timed buy offered now
    cost: int | None            # the shown cost: today's for a timed buy offered now
    when: str                   # the shown When
    why: str | None             # its own line under the row: a cheaper hour, or the row's note
    adjusted: float             # adjusted profit of what it ranks by: orders the list, never shown


@dataclass(frozen=True)
class Group:
    """Now or Later after the cut (SPEC §3.4D.11, DN8)."""

    rows: tuple[Placed, ...]    # every row of the group, best first (shown, cut and hidden)
    shown: tuple[Placed, ...]   # the rows the list draws, best first
    total: int                  # Σ every row's shown net, half up, copper (a mail adds 0)
    more: int                   # rows the cut hides
    more_total: int             # their net, copper


@dataclass(frozen=True)
class DoNext:
    """The list (SPEC §3.4D.11)."""

    now: Group
    later: Group
    total: int                  # this list: Now + Later, copper
    hidden: int                 # rows Min chance hides (still counted)


# ---------------------------------------------------------------- rows (DN6)

def merge_positions(funded: Sequence[Row], positions: Sequence[Row]) -> list[Row]:
    """The funded rows and the actionable positions, one row per position's units (SPEC §3.4D.11, DN6).

    A position whose character and item match a funded stock row is merged into it: the list keeps the
    funded row, with the position's next action as its When; any overlap shows the funded row only (the
    user, 2026-11-29), so the same gold is never counted twice.

    Args:
        funded: The funded opportunities' rows and the mail steps.
        positions: The positions whose next action can be done.

    Returns:
        The funded rows (stock rows with a merged position's When) and the positions no funded row covers.
    """
    whens: dict[tuple[str, int], str] = {}
    for p in sorted(positions, key=lambda p: p.row_id):
        whens.setdefault((p.char_id, p.key), p.when)
    covered = {(r.char_id, r.key) for r in funded if r.stock}
    out = [replace(r, when=whens[(r.char_id, r.key)]) if r.stock and (r.char_id, r.key) in whens else r
           for r in funded]
    return out + [p for p in positions if (p.char_id, p.key) not in covered]


# ---------------------------------------------------------------- placing (DN3-DN5)

def offer_now(row: Row, s: Settings) -> float | None:
    """A buy timed for later, offered now at today's price (SPEC §3.4D.11, DN5).

    Args:
        row: The row.
        s: The settings.

    Returns:
        net_now = net − (cost_now − planned cost), float copper, when the row is a timed buy not yet due,
        nothing else blocks it, the book holds its units and net_now clears the minimum profit; else None.
    """
    t = row.timed
    if t is None or row.net is None or row.waiting is not None or row.ready_ms <= s.now_ms or t.cost_now is None:
        return None
    net_now = row.net - (t.cost_now - t.planned_cost)
    return net_now if round_half_up(net_now) >= s.min_profit else None


def place(row: Row, s: Settings) -> Placed:
    """Where a row goes and what it shows (SPEC §3.4D.11, DN3-DN5, DN7).

    Args:
        row: The row.
        s: The settings.

    Returns:
        Now when its next step can be done at this moment (its time has come and it waits for nothing) or a
        timed buy is offered now; otherwise Later, its When what it waits for ("buy Tue 20:00" for a timed
        buy). Its adjusted profit is of what it ranks by: net_now for an offer, else rank_net.
    """
    net_now = offer_now(row, s)
    t = row.timed
    if net_now is not None and t is not None and row.net is not None:     # offer_now checked all three
        why = f"or buy {t.slot_text}, when cheaper, for +{money(row.net - net_now)} extra profit"
        cost = (row.cost or 0) - t.planned_cost + t.cost_now       # the deposit and mats stay in Cost (DN5)
        return Placed(row, True, net_now, cost, row.when, why, _adjusted(net_now, row, s))
    now = row.waiting is None and row.ready_ms <= s.now_ms
    when = row.when
    if row.waiting is not None:
        when = row.waiting
    elif not now and row.timed is not None:
        when = f"buy {row.timed.slot_text}"
    return Placed(row, now, row.net, row.cost, when, row.note, _adjusted(row.rank_net, row, s))


def _adjusted(value: float, row: Row, s: Settings) -> float:
    """Adjusted profit of a row's ranked value (SPEC §3.4D.2).

    Args:
        value: What it ranks by, float copper.
        row: The row (its sale hour).
        s: The settings.

    Returns:
        timing.adjusted_profit at its sale hour, float copper.
    """
    return adjusted_profit(value, s.now_ms, row.sale_ms, s.premium_base, s.premium_per_day, s.immediate_hours)


# ---------------------------------------------------------------- order, cut and groups (DN1, DN2, DN8-DN10)

def order_key(p: Placed) -> tuple:
    """The list's order (SPEC §3.4D.11, DN1, DN2).

    Args:
        p: A placed row.

    Returns:
        Highest adjusted first; ties: the sooner sale (none last), the higher chance (none last), item name,
        character id, row id.
    """
    r = p.row
    return (-p.adjusted, NO_SALE if r.sale_ms is None else r.sale_ms, 1.0 if r.chance is None else -r.chance,
            r.item, r.char_id, r.row_id)


def shown_net(p: Placed) -> int:
    """What a row adds to a total (SPEC §3.4D.11, DN10).

    Args:
        p: A placed row.

    Returns:
        Its shown net, half up; 0 for a mail.
    """
    return 0 if p.net is None else round_half_up(p.net)


def build(rows: Sequence[Row], s: Settings, cut: int | None, min_chance: float = 0.0) -> DoNext:
    """The list: placed, ordered, filtered, cut and grouped (SPEC §3.4D.11, DN1-DN10).

    Args:
        rows: Every row (merge_positions' output).
        s: The settings.
        cut: Rows shown, 8 in the addon and 10 on the dashboard; None (Details) shows every row.
        min_chance: Rows with a chance under it are hidden before the cut, and still counted; 0 hides none.

    Returns:
        The DoNext: each group's rows in order, the rows shown, its total and its cut rows.
    """
    ranked = sorted((place(r, s) for r in rows), key=order_key)
    hidden = {p.row.row_id for p in ranked if p.row.chance is not None and p.row.chance < min_chance}
    visible = [p for p in ranked if p.row.row_id not in hidden]
    shown = {p.row.row_id for p in (visible if cut is None else visible[:cut])}
    now, later = _group(ranked, True, shown, hidden), _group(ranked, False, shown, hidden)
    return DoNext(now, later, now.total + later.total, len(hidden))


def _group(ranked: Sequence[Placed], now: bool, shown: set[str], hidden: set[str]) -> Group:
    """One group of the ranking (SPEC §3.4D.11, DN8).

    Args:
        ranked: Every placed row, in order.
        now: Now (True) or Later.
        shown: Ids the cut keeps.
        hidden: Ids Min chance hides.

    Returns:
        The Group: its rows, the shown ones, its total, and the rows the cut hides with their net.
    """
    rows = tuple(p for p in ranked if p.now == now)
    cut = [p for p in rows if p.row.row_id not in shown and p.row.row_id not in hidden]
    return Group(rows, tuple(p for p in rows if p.row.row_id in shown), sum(shown_net(p) for p in rows), len(cut),
                 sum(shown_net(p) for p in cut))


# ---------------------------------------------------------------- the lines (DN8, DN10, DN11, DN13)

def plural(n: int, word: str) -> str:
    """A count and its noun.

    Args:
        n: The count.
        word: The singular noun.

    Returns:
        "1 action" or "8 actions".
    """
    return f"{n} {word}{'' if n == 1 else 's'}"


def group_header(g: Group) -> str:
    """A group's header (DN8).

    Args:
        g: The group.

    Returns:
        "8 actions · +11g 75s".
    """
    return f"{plural(len(g.rows), 'action')} · {signed_money(g.total)}"


def more_line(g: Group) -> str | None:
    """A group's last line when the cut hides some of its rows (DN8).

    Args:
        g: The group.

    Returns:
        "+ 1 more · +60s"; None when the cut hides none.
    """
    return f"+ {g.more} more · {signed_money(g.more_total)}" if g.more else None


def hidden_line(n: int, min_chance: float) -> str:
    """The footer's Min chance count (DN10).

    Args:
        n: Rows hidden.
        min_chance: The filter, in [0, 1].

    Returns:
        "1 hidden by Min chance 80%".
    """
    return f"{n} hidden by Min chance {round_half_up(min_chance * 100)}%"


def header_line(free: int, tied: int, total: int) -> str:
    """The addon's header (DN11).

    Args:
        free: Gold in hand, copper.
        tied: Committed capital, copper.
        total: This list, copper.

    Returns:
        "free 210g · tied up 7g · this list +13g 38s".
    """
    return f"free {money(free)} · tied up {money(tied)} · this list {signed_money(total)}"


SHORT_PREFIXES = (                                      # a D.6 status's start -> its short form's start (DN13)
    ("Insufficient liquidity: ", "sells "),
    ("Required profession unavailable: ", "needs "),
    ("Missing materials: ", "missing "),
)
SHORT_WHOLE = (                                         # statuses whose short form is fixed
    ("Forecast too stale", "prices too old"),
    ("Sales volume unknown", "sales volume unknown"),
    ("No listing left", "no listing to price against"),
    ("Resources already claimed", "its stock is used first"),
    ("Recommendation limit reached", "the list is full"),
)


def short_reason(status: str, more_room: int | None, min_profit: int) -> str:
    """A not-funded row's short reason for the bottom line (SPEC §3.4D.11, DN13).

    Args:
        status: Its D.6 status text.
        more_room: Copper more risk room or gold would need, for the risk tolerance and gold reasons; else None.
        min_profit: Config min_profit, copper.

    Returns:
        "needs 1g 24s more room", "under the 1g minimum", "sells 3/day, 40 planned", "needs Enchanting 150",
        "1 week of data" and so on.
    """
    if more_room is not None:
        return f"needs {money(more_room)} more room"
    if status.startswith("Under the minimum profit"):
        return f"under the {money(min_profit)} minimum"
    if status.startswith("Forecast too uncertain (") and status.endswith(")"):
        return status[len("Forecast too uncertain ("):-1]
    for start, short in SHORT_PREFIXES:
        if status.startswith(start):
            return short + status[len(start):]
    return next((short for start, short in SHORT_WHOLE if status.startswith(start)), status)


def bottom_line(waiting: int, to_decide: int, not_funded: int, best: tuple[str, str] | None) -> str:
    """The line under the list (SPEC §3.4D.11, DN13).

    Args:
        waiting: Positions that only wait.
        to_decide: Not-selling items and positions that need reconciliation.
        not_funded: Excluded rows.
        best: (item, short reason) of the first excluded row; None when none.

    Returns:
        "1 waiting · 2 to decide · 8 not funded · best: Lesser Mana Potion, needs 1g 24s more room"; parts with
        a count of 0 are left out, and "" when every part is.
    """
    parts = [f"{waiting} waiting"] * bool(waiting) + [f"{to_decide} to decide"] * bool(to_decide)
    if not_funded:
        parts.append(f"{not_funded} not funded" + (f" · best: {best[0]}, {best[1]}" if best else ""))
    return " · ".join(parts)


# ---------------------------------------------------------------- the path and the best times (DN12)

def how_percent(how1000: int) -> int:
    """A window's price over (or under) the item's average, in whole percent (DN12).

    Args:
        how1000: The window's how_avg in thousandths.

    Returns:
        how_avg − 1 as a whole percent, half up: 1120 -> 12, 940 -> −6.
    """
    return math.floor((how1000 - 1000) / 10 + 0.5)


def path_line(start: str, post: str, best: str, how1000: int) -> str:
    """A Later row's path to profit (DN12).

    Args:
        start: When it can start, e.g. "craft when the Copper Bar arrives (11:38)".
        post: When to post, e.g. "Sun 10:00".
        best: The best hour of its selling window, e.g. "Sun 18:00".
        how1000: That window's how_avg in thousandths.

    Returns:
        "craft when the Copper Bar arrives (11:38) → post Sun 10:00 → sells best Sun 18:00 (+12% over its
        average price)".
    """
    pct = how_percent(how1000)
    word = "over" if pct >= 0 else "under"
    return f"{start} → post {post} → sells best {best} ({'+' if pct >= 0 else '−'}{abs(pct)}% {word} its average price)"


WINDOW_COLOUR_NOTE = "colour: the chance at that price"   # under the hover's title (DN12; the user, 2026-12-01)


def window_shown(weeks: int) -> bool:
    """Whether a window has the sample to be shown in the best-times hover (DN12): seen in at least 2 weeks.

    Args:
        weeks: The weeks it was seen.

    Returns:
        True at MIN_WINDOW_WEEKS or more.
    """
    return weeks >= MIN_WINDOW_WEEKS


def window_tone(pct1000: int | None) -> str | None:
    """A window's colour in the best-times hover (DN12): a selling window's chance it sells in 24 h, a buying
    window's share of weeks it offered its price.

    Args:
        pct1000: The percentage in thousandths; None when unknown.

    Returns:
        "good" at 80 % or more, "fair" at 50 % or more, "poor" under it; None when unknown (plain text).
    """
    if pct1000 is None:
        return None
    return "good" if pct1000 >= 800 else ("fair" if pct1000 >= 500 else "poor")


def _versus_now(price: int | None, now_copper: int | None) -> str:
    """A window line's change against the current market.

    Args:
        price: The window's price each, copper; None without one.
        now_copper: The current market price each, copper; None when not listed.

    Returns:
        " · +6s 26c" (price - now), or "" when either is unknown.
    """
    return "" if price is None or now_copper is None else f" · {signed_money(price - now_copper)}"


def _seen(weeks: int, data_weeks: int | None) -> str:
    """A window line's weeks part (DN12): the weeks it was seen of the item's weeks of data.

    Args:
        weeks: The weeks it was seen.
        data_weeks: The item's weeks of data; None when the market file doesn't carry them.

    Returns:
        " · 5/6 wk", or " · 5 wk" without the total.
    """
    return f" · {weeks} wk" if data_weeks is None else f" · {weeks}/{data_weeks} wk"


def sell_window_line(n: int, window: str, price: int | None, weeks: int, data_weeks: int | None,
                     now_copper: int | None) -> str:
    """One selling window in the best-times hover (DN12).

    Args:
        n: Its place among the shown windows, from 1.
        window: Its day and hours, e.g. "Thu 17:00–22:00".
        price: Its expected price each as the plan prices that hour (plan.slot_price, as the item tooltip's TT38),
            copper; None without a price level.
        weeks: The weeks it was seen (the user, 2026-12-01: every line shows them, as buying lines did).
        data_weeks: The item's weeks of data; None when the market file doesn't carry them.
        now_copper: The current market price each (the live scan's when newer, else the export's), copper; None
            when not listed.

    Returns:
        "1. Thu 17:00–22:00 · 75s 76c · +6s 26c · 5/6 wk": its price each, what it gets over (or under) selling at
        the current price, and the weeks seen; "—" for the price without one, and no change part when either is
        unknown.
    """
    return f"{n}. {window} · {money(price)}{_versus_now(price, now_copper)}{_seen(weeks, data_weeks)}"


def buy_window_line(n: int, window: str, price: int | None, weeks: int, data_weeks: int | None,
                    now_copper: int | None) -> str:
    """One buying window in the best-times hover (DN12).

    Args:
        n: Its place among the shown windows, from 1.
        window: Its day and hours, e.g. "Tue 18:00–22:00".
        price: Its expected price each as the plan prices that hour (as sell_window_line), copper; None without one.
        weeks: The weeks it was seen.
        data_weeks: The item's weeks of data; None when the market file doesn't carry them.
        now_copper: The current market price each, copper; None when not listed.

    Returns:
        "1. Tue 18:00–22:00 · 65s 33c · −4s 17c · 5/6 wk": its typical price each, what it saves (−) against
        buying at the current price, and the weeks seen ("5 wk" without the total).
    """
    return f"{n}. {window} · {money(price)}{_versus_now(price, now_copper)}{_seen(weeks, data_weeks)}"


def windows_heading(side: str, now_copper: int | None, shown: int) -> str:
    """The heading over one side of the best-times hover (DN12).

    Args:
        side: "sell" or "buy".
        now_copper: The current market price each, copper; None when not listed.
        shown: How many windows of that side are shown.

    Returns:
        "to sell (price each · vs now 69s 50c · weeks seen)", the same "to buy"; without a
        current price the "vs now" part is left out; with no window shown, "to sell: no hour sells better than
        another" or "to buy: no hour is reliably cheaper".
    """
    if shown == 0:
        return "to sell: no hour sells better than another" if side == "sell" else "to buy: no hour is reliably cheaper"
    now = "" if now_copper is None else f" · vs now {money(now_copper)}"
    return f"to {side} (price each{now} · weeks seen)"


def plan_windows_line(buy: str | None, buy_n: int | None, sell: str, sell_n: int | None) -> str:
    """The best-times hover's last line: which windows the plan uses (DN12).

    Args:
        buy: The plan's buy hour, e.g. "Tue 20:00"; None when it buys nothing.
        buy_n: The buying window it falls in, from 1; None when in none of the top ones.
        sell: The plan's sale hour, e.g. "Thu 19:00".
        sell_n: The selling window it falls in, from 1; None when in none.

    Returns:
        "The plan buys Tue 20:00 and sells Thu 19:00 (windows 1)" when both are window n; "(buy window 2, sell
        window 1)" when they differ; the part for a window the plan is in none of is left out.
    """
    text = f"The plan buys {buy} and sells {sell}" if buy is not None else f"The plan sells {sell}"
    if buy is not None and buy_n is not None and buy_n == sell_n:
        return f"{text} (windows {sell_n})"
    parts = ([f"buy window {buy_n}"] if buy is not None and buy_n is not None else []) + \
        ([f"sell window {sell_n}"] if sell_n is not None else [])
    return f"{text} ({', '.join(parts)})" if parts else text
