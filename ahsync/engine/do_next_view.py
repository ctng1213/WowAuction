"""The dashboard's Portfolio and Today pages as one Do next list (SPEC §3.5, §3.4D.11, D109-D113, §8.5).

Two steps, because the list depends on the clock (plan P3, as engine.cooldowns_view does):

- `stage` runs at the full refresh and at every re-plan. It turns the plan run (engine.allocation.PortfolioPlan),
  the positions and the items' best times into plain facts: each funded opportunity, each mail step, each position
  whose next action can be done now, every excluded row (the Not funded sub-page), the strip's gold and the Details
  tiles. Times stay in ms; nothing here says "today".
- `render` runs at each request with `now_ms`. It turns the facts into engine.do_next rows, places, orders, cuts
  and groups them (DN1-DN10) for each Min chance step, with and without the cut (Details), and writes every cell,
  line and hover. The page draws the result and computes nothing. `today_render` draws the Today page from the
  same staged payload: the Now group alone, per character.

Pure: data in, text out.
"""
from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from ahsync.engine import do_next as dn
from ahsync.engine.allocation import PortfolioPlan
from ahsync.engine.eligibility import reason_code
from ahsync.engine.market_lines import delta_span, line_parts, window_text
from ahsync.engine.plan import slot_price
from ahsync.engine.plan_chains import short_name, target_cells, wait_when
from ahsync.engine.portfolio import accounting
from ahsync.engine.portfolio_view import (ACTION_OF, OppRow, PortfolioInputs, _Ctx, excluded_order, opportunity_rows,
                                          portfolio_view, reason_detail, risk_percent, sale_text, opp_cells,
                                          when_text)
from ahsync.engine.views import EXPECTED_MARK, EXPECTED_MARK_HOVER, money, relist_text, round_half_up, signed_money

HOUR_MS = 3_600_000
SLOTS = 168
CUT = 10                                            # rows the dashboard shows before "+ n more" (DN8)
MIN_PROFIT_OPTIONS = (0, 1000, 5000, 10000, 20000, 50000)   # the Min profit dropdown, copper (SPEC §3.5, SEC23)
MIN_CHANCE_STEPS = (0, 25, 50, 75)                  # the Min chance dropdown, percent: one rendered list each
# A position's next action's first word -> its badge (the addon's PortfolioView.NEXT_BADGE).
NEXT_BADGE = {"collect": "mail", "undercut": "post", "relist": "post", "post": "post", "disenchant": "de",
              "sell": "vendor", "hold": "hold"}
VERB = {"craft": "craft", "multistage": "craft", "disenchant": "disenchant", "sell_stock": "post"}
ROOM_CODES = ("risk", "gold_all", "gold_char")      # more room would fund these (D112)
# The Not funded sub-page's groups, in order (D112): key, heading, the note beside it.
NOT_FUNDED_GROUPS = (("room", "Would fund with more room", "raise Risk tolerance, or wait for positions to sell"),
                     ("blocked", "Blocked", "more gold would not fund these"),
                     ("min", "Under the {minimum} minimum", "lower Min profit to fund these"))
TONE_CLASS = {"good": "pos", "fair": "amber", "poor": "neg"}


@dataclass(frozen=True)
class TimesWindow:
    """One selling or buying window of an item, as the best-times hover reads it (DN12)."""

    start_slot: int                 # hour of the week, 0 = Mon 00:00 UTC
    hours: int
    how_avg: float                  # its price ratio over the item's average
    weeks: int                      # weeks it was seen
    best_slot: int                  # its best hour of the week, UTC: where its price is forecast
    pct: float | None               # a selling window's 24 h chance, a buying window's found share, 0-1


@dataclass(frozen=True)
class ItemTimes:
    """An item's best times (SPEC §3.4D.11 "When / why, and the best times")."""

    cur: int | None                 # the price now, copper
    data_weeks: int | None          # the item's weeks of data (market_lua.data_weeks)
    sell: tuple[TimesWindow, ...]   # best first
    buy: tuple[TimesWindow, ...]
    level: int | None = None        # the price level and its bounds, copper, as the market file carries them
    low: int | None = None          # (contract.published_level, EX25)
    high: int | None = None
    trend10: int | None = None      # trend7 in tenths of a % a day, half up, as the file carries it


@dataclass(frozen=True)
class DoNextInputs:
    """What the page is staged from."""

    page: PortfolioInputs                            # the plan run, the positions, the looks, the settings
    times: Mapping[int, ItemTimes]                   # item key -> its best times
    decisions: tuple[dict, ...] = ()                 # plan_views.decisions: the items not selling
    post_lead_hours: int = 8                         # config post_lead_hours (the path's post time)
    max_trend_total: float = 0.15                    # config max_trend_total (the windows' prices)
    post_value: str = "expected"                     # config post_value: the "exp." marker shows only under "full" (D122)


# ---------------------------------------------------------------- staging: the facts

def _times_json(t: ItemTimes) -> dict:
    """An item's best times as staged JSON.

    Args:
        t: The times.

    Returns:
        {"cur", "data_weeks", "level", "low", "high", "trend10", "sell", "buy"}; each window [start_slot, hours,
        how1000, weeks, best_slot, pct1000].
    """
    return {"cur": t.cur, "data_weeks": t.data_weeks, "level": t.level, "low": t.low, "high": t.high,
            "trend10": t.trend10, "sell": [_window_json(w) for w in t.sell], "buy": [_window_json(w) for w in t.buy]}


def _window_json(w: TimesWindow) -> list:
    """One window as staged JSON.

    Args:
        w: The window.

    Returns:
        [start_slot, hours, how_avg in thousandths, weeks, best_slot, pct in thousandths or None], both
        thousandths half up as the market file carries them.
    """
    return [w.start_slot, w.hours, math.floor(w.how_avg * 1000 + 0.5), w.weeks, w.best_slot,
            None if w.pct is None else math.floor(w.pct * 1000 + 0.5)]


def _span(plan: PortfolioPlan, opp: str) -> list[int]:
    """The plan actions of one opportunity.

    Args:
        plan: The run's plan.
        opp: Opportunity id.

    Returns:
        Their indexes into plan.actions; [] when it has none.
    """
    for o, first, end in plan.opp_actions:
        if o == opp:
            return list(range(first, end))
    return []


def _timed_fact(plan: PortfolioPlan, span: Sequence[int], ctx: _Ctx) -> dict:
    """A funded craft's buy advice for Do next (SPEC §3.4D.11, D124): its first waiting mat and its profit at the target.

    Args:
        plan: The run's plan.
        span: Its opportunity's action indexes.
        ctx: The build (item names).

    Returns:
        {"wait_when": "buy Thick Leather at or under 1g 20s (now 1g 35s)" or None, "net_target": copper or None};
        "now" is the buy's own price, today's ask when the plan ran (T8).
    """
    acts = [plan.actions[i] for i in span]
    buy = next((a for a in acts if a.kind == "buy" and a.buy_timing == "w" and a.limit_price is not None), None)
    target = next((a.net_target for a in acts if a.kind == "craft" and a.net_target is not None), None)
    when = None if buy is None else wait_when(ctx.look(buy.key, str(buy.key)).name, buy.limit_price, buy.price)
    return {"wait_when": when, "net_target": target}


def _value_fact(plan: PortfolioPlan, span: Sequence[int], full: bool) -> dict:
    """How a funded opportunity's sale is valued, for its marker and relist line (SPEC §3.3.2 Full value, D122, D123).

    Args:
        plan: The run's plan.
        span: Its opportunity's action indexes.
        full: Config post_value is "full".

    Returns:
        {"expected": True when, under "full", a post of it keeps the expected value (a falling item, P7);
        "relists": the most 24 h relists a post of it plans (R38)}.
    """
    posts = [plan.actions[i] for i in span if plan.actions[i].kind == "post"]
    return {"expected": full and any(a.value_kind == "expected" for a in posts),
            "relists": max((a.relists for a in posts), default=0)}


def _funded_fact(r: OppRow, ctx: _Ctx, waiting: str | None) -> dict:
    """One funded opportunity's facts (D.11 rows (1), DN5).

    Args:
        r: Its row: the funded batches together.
        ctx: portfolio_view's build (the cells the Details columns share with today's page).
        waiting: What its craft waits for ("Copper Bar from Brugan"), or None.

    Returns:
        The staged row.
    """
    c = r.first
    costs = [b.cost_now for b in r.cands]
    cells = opp_cells(r, ctx)
    return {"id": r.opp, "skip": r.action_id, "char": c.char_id, "action": ACTION_OF[c.strategy], "item": cells["item"],
            "quality": cells["quality"], "key": c.key, "qty": r.qty, "cost": r.gold or None, "net": r.net,
            "rank_net": r.net, "sale_ms": c.sale_ms, "chance": c.chance, "ready_ms": 0, "buy_ms": c.buy_ms,
            "buys": sum(b.gold_buys for b in r.cands),
            "cost_now": None if any(x is None for x in costs) else sum(costs), "waiting": waiting,
            "stock": c.strategy == "sell_stock", "position": False, "verb": VERB.get(c.strategy, "buy"),
            "cells": {k: cells[k] for k in ("strategy", "each", "chance", "chance_note", "confidence", "dot", "sales",
                                            "supply", "risk", "risk_amber")}}


def _waits_for(plan: PortfolioPlan, span: Sequence[int], r: OppRow, ctx: _Ctx) -> str | None:
    """What a craft waits for: an input another character mails to it first (C22; the addon's WaitsFor).

    Args:
        plan: The run's plan.
        span: Its opportunity's action indexes.
        r: The funded opportunity.
        ctx: The build (item names).

    Returns:
        "Copper Bar from Brugan"; None for any other strategy, or when no mail step goes to the crafter.
    """
    if r.first.strategy not in ("craft", "multistage"):
        return None
    char_id = r.first.char_id
    for i in span:
        a = plan.actions[i]
        if a.kind == "mail" and a.to_char == char_id:
            return f"{ctx.look(a.key, str(a.key)).name} from {short_name(a.char_id)}"
    return None


def _mail_facts(plan: PortfolioPlan, r: OppRow, span: Sequence[int], ctx: _Ctx) -> list[dict]:
    """An opportunity's mail steps (D.11 rows (3), DN7): each shown to its sender, ranked by its chain's net.

    Args:
        plan: The run's plan.
        r: The funded opportunity.
        span: Its action indexes.
        ctx: The build (names and action ids).

    Returns:
        One staged row per mail step.
    """
    out = []
    for i in span:
        a = plan.actions[i]
        if a.kind != "mail":
            continue
        look = ctx.look(a.key, str(a.key))
        out.append({"id": ctx.inp.action_ids[i], "skip": ctx.inp.action_ids[i], "char": a.char_id, "action": "mail",
                    "item": look.name, "quality": look.quality, "key": a.key, "qty": a.qty, "cost": None,
                    "net": None, "rank_net": r.net, "sale_ms": r.first.sale_ms, "chance": None, "ready_ms": a.at_ms,
                    "to": short_name(a.to_char or ""), "for": ctx.look(r.first.key, r.name).name})
    return out


def _position_facts(ctx: _Ctx) -> tuple[list[dict], int, list[dict]]:
    """The positions as the list takes them (D.11 rows (2), DN6, DN13).

    Args:
        ctx: The build (its positions and looks).

    Returns:
        (staged rows of the positions whose next action can be done now, the count of those that only wait,
        the ones that need reconciliation as {"item", "qty", "character"}).
    """
    rows, waiting, reconcile = [], 0, []
    for p in ctx.inp.positions:
        look = ctx.look(p.key, str(p.key))
        if p.kind == "now":
            word = p.next_action.split(" ", 1)[0].rstrip(":")
            rows.append({"id": f"pos:{p.position_id}", "skip": "", "char": p.char_id,
                         "action": NEXT_BADGE.get(word, "hold"), "item": look.name, "quality": look.quality,
                         "key": p.key, "qty": p.units_left, "cost": None, "net": p.net_now,
                         "rank_net": p.net_now or 0.0, "sale_ms": p.window_ms, "chance": None, "ready_ms": 0,
                         "when": p.next_action, "position": True, "detail": p.state})
        elif p.kind == "reconcile":
            reconcile.append({"item": look.name, "qty": p.units_left, "character": short_name(p.char_id)})
        else:
            waiting += 1
    return rows, waiting, reconcile


def _more_room(r: OppRow, ctx: _Ctx) -> int | None:
    """How much more room an excluded row needs (DN13): the risk tolerance's or the gold's.

    Args:
        r: The excluded row.
        ctx: The build.

    Returns:
        Copper; None for any other reason.
    """
    code = reason_code(r.reason)
    if code == "risk":
        return max(0, r.gold - ctx.left)
    if code == "gold_char":
        gold = next((c.gold for c in ctx.inp.chars if c.char_id == r.first.char_id), 0)
        return max(0, r.gold - gold)
    if code == "gold_all":
        return max(0, r.gold - ctx.acct.cash_gold)
    return None


def not_funded(excluded: Sequence[OppRow], ctx: _Ctx) -> list[dict]:
    """The Not funded rows, in the excluded order (SPEC §3.5, D.11, D112): in no total.

    Args:
        excluded: The opportunities with no funded batch.
        ctx: The build.

    Returns:
        Row dicts with their group ("room", "blocked" or "min"), short reason, status and detail.
    """
    out = []
    for r in sorted(excluded, key=excluded_order):
        code = reason_code(r.reason)
        cells = opp_cells(r, ctx)
        group = "room" if code in ROOM_CODES else "min" if code == "min_profit" else "blocked"
        out.append({"group": group, "action": ACTION_OF[r.first.strategy], "item": cells["item"],
                    "quality": cells["quality"], "qty": r.qty, "character": cells["character"],
                    "cost": money(r.gold or None), "net": cells["net"], "net_class": cells["net_class"],
                    "chance": cells["chance"], "dot": cells["dot"], "confidence": cells["confidence"],
                    "short": dn.short_reason(r.reason or "", _more_room(r, ctx), ctx.inp.ps.min_profit),
                    "status": r.reason, "detail": reason_detail(r, ctx)})
    return out


def not_funded_groups(rows: Sequence[dict], min_profit: int) -> list[dict]:
    """The Not funded sub-page's three cards (D112), each with its rows in the excluded order.

    Args:
        rows: not_funded's rows.
        min_profit: Config min_profit, copper.

    Returns:
        [{"title": "Would fund with more room (1)", "note", "rows"}] for more room, blocked and under the minimum,
        every group listed even when empty.
    """
    out = []
    for key, title, note in NOT_FUNDED_GROUPS:
        mine = [r for r in rows if r["group"] == key]
        out.append({"title": f"{title.format(minimum=money(min_profit))} ({len(mine)})", "note": note, "rows": mine})
    return out


def _strip(ctx: _Ctx) -> dict:
    """The gold half of the strip and the Details tiles (DN11, D109, D111).

    Args:
        ctx: The build.

    Returns:
        {"free", "free_detail", "tied", "tiles"}: copper and the per-character line; the three Details tiles.
    """
    a = ctx.acct
    golds = " · ".join(f"{short_name(c.char_id)} {money(c.gold)}" for c in sorted(ctx.inp.chars, key=lambda c: c.char_id))
    pct = risk_percent(ctx.inp.ps.risk_tolerance)
    return {"free": a.cash_gold, "free_detail": golds or "no characters yet", "tied": a.committed_capital,
            "tiles": [{"label": "Capital base", "value": money(a.capital_base)},
                      {"label": f"Risk limit · {pct}%", "value": money(a.risk_budget)},
                      {"label": "Remaining capacity", "value": money(a.remaining_capacity)}]}


def pool_card(pool: dict) -> dict:
    """How the pool was funded under Details, without its Adjusted values (D111; the user, 2026-11-30: the adjusted
    profit orders the list and is never shown).

    Args:
        pool: portfolio_view's pool section.

    Returns:
        The same card, its rows, total and first left-out row without "adjusted".
    """
    return {**pool, "rows": [_unadjusted(r) for r in pool["rows"]], "total": _unadjusted(pool["total"]),
            "first_excluded": _unadjusted(pool.get("first_excluded"))}


def _unadjusted(row: dict | None) -> dict | None:
    """A pool card row without its adjusted value (D111).

    Args:
        row: The row, or None.

    Returns:
        The row less "adjusted"; None for None.
    """
    return None if row is None else {k: v for k, v in row.items() if k != "adjusted"}


def page_help(help_: Mapping[str, str]) -> dict:
    """The column help without the adjusted profit (D111; the user, 2026-11-30: it is never shown).

    Args:
        help_: views.COLUMN_HELP.

    Returns:
        The help without "Adjusted", and "#" saying only that the pool card lists its rows in funding order.
    """
    out = {k: v for k, v in help_.items() if k != "Adjusted"}
    out["#"] = "Funding order: the order the plan funded its rows in"
    return out


def min_profit_options(selected: int) -> dict:
    """The Min profit dropdown (D110): the payload's own values, posted as they are.

    Args:
        selected: Config min_profit, copper.

    Returns:
        {"options": [[copper, text]], "selected": copper}: "0", "10s", "50s", "1g", "2g", "5g", and a value set in
        config.toml by hand (0-1,000,000) as an option of its own, in order, so the dropdown never shows another.
    """
    values = sorted(set(MIN_PROFIT_OPTIONS) | {selected})
    return {"options": [[v, money(v) if v else "0"] for v in values], "selected": selected}


def stage(inp: DoNextInputs) -> dict:
    """The Portfolio page's staged payload (SPEC §3.5 Portfolio, D109-D112).

    Args:
        inp: The plan run, the best times, the not-selling items and post_lead_hours.

    Returns:
        {"staged": the facts render reads, "strip_free", "tiles", "risk", "min_profit", "fresh", "not_funded",
        "not_funded_groups", "positions", "pool", "empty", "help"}; Details' Active positions and How the pool was funded are
        engine.portfolio_view's, unchanged (D111).
    """
    page, plan = inp.page, inp.page.plan
    old = portfolio_view(page)
    funded, excluded = opportunity_rows(plan, page.action_ids) if plan is not None else ([], [])
    acct = plan.accounting if plan is not None else accounting(page.chars, [], page.ps.risk_tolerance)
    ctx = _Ctx(acct, plan.selection.capacity_left if plan is not None else acct.remaining_capacity, page)
    rows: list[dict] = []
    for r in funded:                                 # only a plan has funded rows
        span = _span(plan, r.opp)
        rows.append({**_funded_fact(r, ctx, _waits_for(plan, span, r, ctx)), **_timed_fact(plan, span, ctx),
                     **_value_fact(plan, span, inp.post_value == "full")})
        rows += _mail_facts(plan, r, span, ctx)
    positions, waiting, reconcile = _position_facts(ctx)
    strip = _strip(ctx)
    ps = page.ps
    keys = sorted({f["key"] for f in rows + positions} & set(inp.times))
    unfunded = not_funded(excluded, ctx)
    return {
        "staged": {"offset_ms": page.offset_ms, "post_lead_hours": inp.post_lead_hours,
                   "max_trend_total": inp.max_trend_total,
                   "settings": {"min_profit": ps.min_profit, "premium_base": ps.premium_base,
                                "premium_per_day": ps.premium_per_day, "immediate_hours": ps.immediate_hours},
                   "rows": rows, "positions": positions, "waiting": waiting, "reconcile": reconcile,
                   "decisions": list(inp.decisions), "free": strip["free"], "tied": strip["tied"],
                   "times": {str(k): _times_json(inp.times[k]) for k in keys}},
        "strip_free": strip["free_detail"], "tiles": strip["tiles"], "risk": old["risk"],
        "min_profit": min_profit_options(ps.min_profit), "fresh": old["fresh"].split(" · ")[0],
        "not_funded": unfunded, "not_funded_groups": not_funded_groups(unfunded, ps.min_profit),
        "positions": old["positions"], "pool": pool_card(old["pool"]),
        "empty": old["empty"], "help": page_help(old["help"]),
    }


# ---------------------------------------------------------------- render: the rows at now

def window_at(windows: Sequence[list], ms: int) -> int | None:
    """Which of an item's windows holds a moment (the addon's PortfolioView.WindowAt).

    Args:
        windows: Staged windows [start_slot, hours, ...], best first.
        ms: UTC ms.

    Returns:
        Its place, from 1; None when none holds it.
    """
    hour = ms // HOUR_MS
    slot = (hour // 24 + 3) % 7 * 24 + hour % 24          # 1970-01-01 was a Thursday
    return next((i for i, w in enumerate(windows, 1) if (slot - w[0]) % SLOTS < w[1]), None)


def _path(start: str | None, sale_ms: int | None, t: dict | None, now_ms: int, offset_ms: int, lead: int) -> str | None:
    """A Later row's path to profit (DN12), when its sale falls in one of the item's selling windows.

    Args:
        start: When it can start ("buy Tue 20:00", "craft when the Copper Bar from Brugan arrives"), or None.
        sale_ms: Its expected sale.
        t: Its item's staged times, or None.
        now_ms: Now.
        offset_ms: Local time minus UTC.
        lead: post_lead_hours.

    Returns:
        do_next.path_line's; None without a start, a sale or a window that holds it.
    """
    n = window_at(t["sell"], sale_ms) if start and sale_ms is not None and t else None
    if n is None:
        return None
    post = when_text(sale_ms - lead * HOUR_MS, now_ms, offset_ms)
    return dn.path_line(start, post, when_text(sale_ms, now_ms, offset_ms), t["sell"][n - 1][2])


def _funded_row(f: dict, now_ms: int, offset_ms: int, t: dict | None, lead: int) -> dn.Row:
    """A staged funded opportunity as a do_next row (DN5; the addon's FundedRow).

    Args:
        f: The staged row.
        now_ms: Now.
        offset_ms: Local time minus UTC.
        t: Its item's staged times, or None.
        lead: post_lead_hours.

    Returns:
        The Row: a buy whose hour is still to come is timed, ready at that hour, with what its units cost now; a craft
        whose mat waits for its target keeps its place and reads the wait as its When (D124).
    """
    ready, timed, start = f["ready_ms"], None, None
    if f["buy_ms"] is not None and f["buy_ms"] > now_ms:
        ready = f["buy_ms"]
        slot = when_text(ready, now_ms, offset_ms)
        timed = dn.Timed(slot, f["buys"], f["cost_now"])          # the buy alone: the deposit costs the same now
        start = f"buy {slot}"
    if f["waiting"]:
        start = f"craft when the {f['waiting']} arrives"
    when = f.get("wait_when") or "sell " + sale_text(f["sale_ms"], now_ms, offset_ms)   # a waiting mat (D124)
    return dn.Row(f["id"], f["char"], f["action"], f["item"], f["key"], f["qty"], f["cost"], f["net"], f["rank_net"],
                  f["sale_ms"], f["chance"], ready, f["waiting"], when, timed=timed,
                  path=_path(start, f["sale_ms"], t, now_ms, offset_ms, lead), stock=f["stock"])


def _other_row(f: dict, now_ms: int, offset_ms: int) -> dn.Row:
    """A staged mail step or position as a do_next row (DN6, DN7).

    Args:
        f: The staged row.
        now_ms: Now.
        offset_ms: Local time minus UTC.

    Returns:
        A mail: When "to Brugan", its chain as its note, Net "—"; a position: its next action as its When.
    """
    if f["action"] == "mail" and not f.get("position"):
        note = f"for {f['for']} {signed_money(f['rank_net'])} {sale_text(f['sale_ms'], now_ms, offset_ms)}"
        return dn.Row(f["id"], f["char"], "mail", f["item"], f["key"], f["qty"], None, None, f["rank_net"],
                      f["sale_ms"], None, f["ready_ms"], None, f"to {f['to']}", note=note)
    return dn.Row(f["id"], f["char"], f["action"], f["item"], f["key"], f["qty"], None, f["net"], f["rank_net"],
                  f["sale_ms"], None, f["ready_ms"], None, f["when"], position=True)


def plan_note(p: dn.Placed, f: dict, now_ms: int, offset_ms: int) -> str | None:
    """A row's Details sub-line: its plan note only (D.11, D111; the addon's PortfolioView.PlanNote).

    Args:
        p: The placed row.
        f: Its staged facts.
        now_ms: Now.
        offset_ms: Local time minus UTC.

    Returns:
        "buy now at today's price · sell Thu 19:00 (+4g 60s)", "buy Tue 20:00 · sell Thu 19:00", "craft now · sell
        today 18:00"; a position's stage; None for a mail (its chain is its own line).
    """
    r = p.row
    if r.position:
        return f.get("detail")
    if r.action == "mail":
        return None
    sale = "sell " + sale_text(r.sale_ms, now_ms, offset_ms)
    if p.now and r.timed is not None:
        return f"buy now at today's price · {sale} ({signed_money(p.net)})"
    if r.timed is not None:
        return f"buy {r.timed.slot_text} · {sale}"
    return f"{f['verb']} now · {sale}"


def days_until_slot(slot: int, now_ms: int) -> float:
    """Days from now to the next start of an hour of the week (the addon's Prices.DaysUntilSlot).

    Args:
        slot: The hour of the week, UTC, 0 = Mon 00:00.
        now_ms: Now.

    Returns:
        Days, at least 0 (inside that hour it is 0).
    """
    hour = now_ms // HOUR_MS
    current = (hour // 24 + 3) % 7 * 24 + hour % 24      # 1970-01-01 was a Thursday
    return max(0.0, ((slot - current) % SLOTS * HOUR_MS - now_ms % HOUR_MS) / 86_400_000)


def window_price(t: dict, w: list, now_ms: int, max_trend_total: float) -> int | None:
    """A window's price each as the plan prices it, at now (DN12; the addon's DoNextLines.WindowPrice).

    Args:
        t: The item's staged times: the file's level, bounds and trend (tenths).
        w: A staged window: its ratio (thousandths) and best hour.
        now_ms: Now (the request's clock, as the addon's hover uses its own).
        max_trend_total: Config max_trend_total.

    Returns:
        plan.slot_price of the level × the window's ratio with the trend to its best hour, within the bounds, from
        the values the market file carries, so the dashboard and the addon agree to the copper; None without a level.
    """
    if t["level"] is None:
        return None
    return slot_price(t["level"], w[2] / 1000, (t["trend10"] or 0) / 10, days_until_slot(w[4], now_ms),
                      max_trend_total, t["low"], t["high"])


def best_times(r: dn.Row, t: dict | None, now_ms: int, offset_ms: int, max_trend_total: float) -> dict:
    """Hovering a row's When (DN12, A110 on the dashboard): the item's top 3 selling and buying windows.

    Args:
        r: The row.
        t: Its item's staged times, or None.
        now_ms: Now.
        offset_ms: Local time minus UTC.
        max_trend_total: Config max_trend_total (the windows' prices, window_price).

    Returns:
        {"title", "lines": [{"parts": [[text, class]], "muted"}]}: the colour note, each side's heading and
        windows (seen in 2 weeks or more, coloured by their percentage, the change against now by the better
        side), then which windows the plan uses.
    """
    cur, lines = (t or {}).get("cur"), [{"parts": [[dn.WINDOW_COLOUR_NOTE, "muted"]]}]
    shown = {side: [w for w in (t or {}).get(side, []) if dn.window_shown(w[3])][:3] for side in ("sell", "buy")}
    for side, write in (("sell", dn.sell_window_line), ("buy", dn.buy_window_line)):
        lines.append({"parts": [[dn.windows_heading(side, cur, len(shown[side])), "muted"]]})
        for n, w in enumerate(shown[side], 1):
            price = window_price(t, w, now_ms, max_trend_total)
            line = write(n, window_text(w[0], w[1], offset_ms), price, w[3], t["data_weeks"], cur)
            lines.append({"parts": line_parts(line, delta_span(side, price, cur), TONE_CLASS.get(dn.window_tone(w[5]), ""))})
    if r.sale_ms is not None and r.sale_ms > now_ms:
        buy_n = window_at(shown["buy"], r.ready_ms) if r.timed is not None else None
        text = dn.plan_windows_line(r.timed.slot_text if r.timed else None, buy_n,
                                    sale_text(r.sale_ms, now_ms, offset_ms), window_at(shown["sell"], r.sale_ms))
        lines.append({"parts": [[text, "muted"]]})
    return {"title": f"Best times · {r.item}", "lines": lines}


NO_CELLS = {"strategy": "—", "each": "—", "chance": "—", "chance_note": "", "confidence": "", "dot": "", "sales": "—",
            "supply": "—", "risk": "—", "risk_amber": False}


def row_cells(p: dn.Placed, f: dict, t: dict | None, now_ms: int, offset_ms: int, max_trend_total: float) -> dict:
    """One Do next row as the table draws it (D109, D111).

    Args:
        p: The placed row.
        f: Its staged facts.
        t: Its item's staged times, or None.
        now_ms: Now.
        offset_ms: Local time minus UTC.

    Returns:
        The cells: badge, item, qty, character, cost, net, the chance cells, When, its extra line, a Later row's
        path, the plan note and the Details columns (Strategy, Each, Sales/day, Supply, Risk), Skip's action id,
        the best-times hover and the values the assistant sorts by (net, cost, chance; None sorts last); a craft whose
        mats wait adds its second profit and hover ("net_target", "net_hover"; None otherwise, D124); a falling item's
        row under post_value "full" the "exp." marker and its hover ("net_mark", "net_mark_hover", D122); a post with
        relists its line ("relist": "24 h · up to 1 relist", D123); each None otherwise.
    """
    r = p.row
    net = None if p.net is None else round_half_up(p.net)
    target, hover = target_cells(p.net, f.get("net_target"))       # D124: never sorted or totalled
    cells = f.get("cells") or {**NO_CELLS, "strategy": "Position" if r.position else "Mail"}
    return {**cells, "action": r.action, "item": r.item, "quality": f["quality"], "qty": r.qty,
            "character": short_name(r.char_id), "cost": money(p.cost), "net": "—" if net is None else signed_money(net),
            "net_target": target, "net_hover": hover,
            "net_mark": EXPECTED_MARK if f.get("expected") else None,
            "net_mark_hover": EXPECTED_MARK_HOVER if f.get("expected") else None,
            "relist": relist_text(f.get("relists") or 0),
            "net_class": "" if not net else "pos" if net > 0 else "neg", "when": p.when, "why": p.why,
            "path": None if p.now else r.path, "note": plan_note(p, f, now_ms, offset_ms), "skip": f.get("skip") or "",
            "best": best_times(r, t, now_ms, offset_ms, max_trend_total),
            "sort": {"net": net, "cost": p.cost, "chance": None if r.chance is None else round_half_up(r.chance * 100)}}


def _group_view(g: dn.Group, hidden: set[str]) -> dict:
    """One group as the table draws it (DN8).

    Args:
        g: The group.
        hidden: Ids Min chance hides.

    Returns:
        {"head": "8 actions · +11g 75s", "ids": the shown rows, "more": "+ 1 more · +60s" or None, "more_items": the
        cut rows' names}.
    """
    shown = {p.row.row_id for p in g.shown}
    cut = [p.row.item for p in g.rows if p.row.row_id not in shown and p.row.row_id not in hidden]
    return {"head": dn.group_header(g), "ids": [p.row.row_id for p in g.shown], "more": dn.more_line(g),
            "more_items": ", ".join(cut)}


def _list_view(rows: Sequence[dn.Row], s: dn.Settings, cut: int | None, step: int) -> dict:
    """One rendering of the list: a Min chance step, cut or not (DN8-DN10).

    Args:
        rows: Every row.
        s: The settings at now.
        cut: CUT, or None for Details.
        step: Min chance, percent.

    Returns:
        {"now", "later": _group_view's, "hidden": "0 hidden by Min chance 0%"}.
    """
    d = dn.build(rows, s, cut, step / 100)
    hidden = {r.row_id for r in rows if r.chance is not None and r.chance < step / 100}
    return {"now": _group_view(d.now, hidden), "later": _group_view(d.later, hidden),
            "hidden": dn.hidden_line(d.hidden, step / 100)}


def foot(st: dict, unfunded: Sequence[dict]) -> list[dict]:
    """The line under the table (D109, DN13): positions waiting, not funded with the best, need a decision.

    Args:
        st: The staged facts (waiting, reconcile, decisions).
        unfunded: The Not funded rows, best first.

    Returns:
        [{"text", "link" ("not-funded" or ""), "hover": [lines]}]; a part with a count of 0 is left out.
    """
    out = []
    if st["waiting"]:
        out.append({"text": f"{dn.plural(st['waiting'], 'position')} waiting", "link": "", "hover": []})
    if unfunded:
        b = unfunded[0]
        out.append({"text": f"{len(unfunded)} not funded", "link": "not-funded",
                    "best": f"best: {b['item']} ({b['character']}), {b['short']}",
                    "hover": [f"{u['item']} ({u['character']}) · {u['short']}" for u in unfunded[:10]]})
    decide = [f"{d['item']} · not selling" for d in st["decisions"]] + \
        [f"{p['item']} ×{p['qty']} ({p['character']}) · Needs reconciliation" for p in st["reconcile"]]
    if decide:
        verb = "needs" if len(decide) == 1 else "need"
        out.append({"text": f"{len(decide)} {verb} a decision", "link": "", "hover": decide})
    return out


def _rows_at(payload: dict, now_ms: int) -> tuple[dict, dn.Settings, list[dn.Row], dn.DoNext, dict]:
    """The staged facts as Do next rows at now, placed, with every row's cells (shared by both pages).

    Args:
        payload: stage's, as stored.
        now_ms: Now, UTC ms.

    Returns:
        (the staged facts, the settings at now, every row (merge_positions'), the whole list uncut, id -> row_cells).
    """
    st = payload["staged"]
    off, lead, times = st["offset_ms"], st["post_lead_hours"], st["times"]
    s = dn.Settings(now_ms, **st["settings"])
    facts = {f["id"]: f for f in st["rows"] + st["positions"]}
    rows = dn.merge_positions(
        [_funded_row(f, now_ms, off, times.get(str(f["key"])), lead) if "buy_ms" in f else _other_row(f, now_ms, off)
         for f in st["rows"]],
        [_other_row(f, now_ms, off) for f in st["positions"]])
    full = dn.build(rows, s, None)
    cells = {p.row.row_id: row_cells(p, facts[p.row.row_id], times.get(str(p.row.key)), now_ms, off,
                                     st["max_trend_total"]) for p in full.now.rows + full.later.rows}
    return st, s, rows, full, cells


def render(payload: dict, now_ms: int) -> dict:
    """The Portfolio page at now (SPEC §3.5 Portfolio, D109-D112): the staged facts become the Do next list.

    Args:
        payload: stage's, as stored (other keys, such as the gold pill, pass through).
        now_ms: Now, UTC ms.

    Returns:
        The payload without its facts, plus "strip" (Free, Tied up, This list), "rows" (id -> row_cells),
        "lists" ({"0"|"25"|"50"|"75": {"cut": _list_view, "all": _list_view}}) and "foot".
    """
    st, s, rows, full, cells = _rows_at(payload, now_ms)
    strip = [{"label": "Free", "value": money(st["free"]), "detail": payload["strip_free"], "cls": ""},
             {"label": "Tied up", "value": money(st["tied"]), "detail": "in open positions", "cls": ""},
             {"label": "This list", "value": signed_money(full.total), "detail": dn.plural(len(cells), "action"),
              "cls": "pos" if full.total > 0 else ""}]
    lists = {str(step): {"cut": _list_view(rows, s, CUT, step), "all": _list_view(rows, s, None, step)}
             for step in MIN_CHANCE_STEPS}
    out = {k: v for k, v in payload.items() if k not in ("staged", "strip_free")}
    return {**out, "strip": strip, "rows": cells, "lists": lists, "foot": foot(st, payload["not_funded"])}


def _today_view(rows: Sequence[dn.Row], s: dn.Settings, free: int, free_detail: str) -> dict:
    """The Today page for one Character filter value (D113): its Now rows, cut at CUT, per Min chance step.

    Args:
        rows: The Now rows of the characters it shows.
        s: The settings at now.
        free: Gold in hand, copper (every character's: Free is the page's, not the filter's).
        free_detail: The per-character gold line.

    Returns:
        {"strip": [Now, Free], "by_min": {"0"|"25"|"50"|"75": {"now": _group_view's, "hidden"}}}; the strip counts
        every Now row of these characters, Min chance aside.
    """
    whole = dn.build(rows, s, None).now
    strip = [{"label": "Now", "value": signed_money(whole.total),
              "detail": f"{dn.plural(len(whole.rows), 'action')} you can do now", "cls": "pos" if whole.total > 0 else ""},
             {"label": "Free", "value": money(free), "detail": free_detail, "cls": ""}]
    by_min = {}
    for step in MIN_CHANCE_STEPS:
        v = _list_view(rows, s, CUT, step)
        by_min[str(step)] = {"now": v["now"], "hidden": v["hidden"]}
    return {"strip": strip, "by_min": by_min}


def today_render(payload: dict, now_ms: int) -> dict:
    """The Today page at now (SPEC §3.5 Today, D113): the Portfolio's Now group, every character's, with its own cut.

    It reads the Portfolio page's staged payload, so the two pages never disagree about what can be done now.

    Args:
        payload: do_next_view.stage's, as stored for the Portfolio page.
        now_ms: Now, UTC ms.

    Returns:
        {"rows": id -> row_cells of the Now rows, "characters": [[value, text]] for the Character filter ("" for
        all, then each character in order), "views": {character value: _today_view}, "decisions": the Needs a
        decision rows, "help", "fresh", "empty" and the gold pill when stored}.
    """
    st, s, rows, full, cells = _rows_at(payload, now_ms)
    now_ids = {p.row.row_id for p in full.now.rows}
    now_rows = [r for r in rows if r.row_id in now_ids]
    chars = sorted({short_name(r.char_id) for r in now_rows})
    views = {c: _today_view([r for r in now_rows if not c or short_name(r.char_id) == c], s, st["free"],
                            payload["strip_free"]) for c in ["", *chars]}
    kept = {k: payload[k] for k in ("help", "fresh", "empty", "gold") if k in payload}
    return {**kept, "rows": {i: cells[i] for i in sorted(now_ids)}, "views": views,
            "characters": [["", "All characters"], *[[c, c] for c in chars]], "decisions": st["decisions"]}


def assistant_view(rendered: dict) -> dict:
    """The rendered page as the AI assistant bridge reads it (SPEC §3.8.3): one ordered list of rows.

    Args:
        rendered: render's.

    Returns:
        The page with "rows" the whole ranked list (Now, then Later, no cut, Min chance 0), each row with its
        "group"; without "lists" or the rows' best-times hovers, which only the page's hovers need.
    """
    full = rendered["lists"]["0"]["all"]
    rows = [{**{k: v for k, v in rendered["rows"][i].items() if k != "best"}, "group": name}
            for key, name in (("now", "Now"), ("later", "Later")) for i in full[key]["ids"]]
    groups = {name: full[key]["head"] for key, name in (("now", "Now"), ("later", "Later"))}
    return {**{k: v for k, v in rendered.items() if k not in ("rows", "lists")}, "rows": rows, "groups": groups}


def today_assistant_view(view: dict) -> dict:
    """The Today page as the AI assistant bridge reads it (SPEC §3.8.3, D113): the Portfolio's, Now rows only.

    Args:
        view: assistant_view's Portfolio page.

    Returns:
        The same page with only the rows in Now, still ranked, and only the Now group's header.
    """
    return {**view, "rows": [r for r in view["rows"] if r["group"] == "Now"], "groups": {"Now": view["groups"]["Now"]}}
