"""The Do next world: the mockup's rows as plain records (SPEC §3.4D.11, DN1-DN14; docs/mockups/do-next.html).

Mon 2024-10-07 10:38 UTC. Amaya's nine rows and Brugan's three, with the mockup's numbers. Times are UTC and the
texts are written as the pages would write them. `scenarios()` builds tests/scenarios/do_next.json, the cases both
engine/do_next.py and UI/DoNext.lua run; every expected value in it is written by hand with its why.
"""
from __future__ import annotations

from dataclasses import asdict, replace

from ahsync.engine.do_next import Row, Settings, Timed

HOUR, DAY = 3_600_000, 86_400_000
MON = 1_728_259_200_000                             # Mon 2024-10-07 00:00 UTC
NOW = MON + 10 * HOUR + 38 * 60_000                 # Mon 10:38
AMAYA, BRUGAN = "Amaya-Grommash", "Brugan-Grommash"


def at(day: int, hour: int, minute: int = 0) -> int:
    """A time in the mockup's week.

    Args:
        day: Days after Monday.
        hour: Hour, UTC.
        minute: Minute.

    Returns:
        UTC ms.
    """
    return MON + day * DAY + hour * HOUR + minute * 60_000


def row(row_id: str, char: str, action: str, item: str, key: int, qty: int, cost: int | None, net: float | None,
        sale: int | None, chance: float | None, when: str, **more) -> Row:
    """A row that can be done now and ranks by its own net.

    Args:
        row_id: Its id.
        char: Its character.
        action: Its badge.
        item: Item name.
        key: Item key.
        qty: Units.
        cost: Gold needed, copper.
        net: Expected net, copper; None for a mail.
        sale: Expected sale, UTC ms.
        chance: Chance in [0, 1].
        when: Its When text.
        more: Other Row fields.

    Returns:
        The Row (rank_net its net, ready now, waiting for nothing).
    """
    base = Row(row_id, char, action, item, key, qty, cost, net, 0.0 if net is None else net, sale, chance, NOW, None,
               when)
    return replace(base, **more)


THICK_TIMED = Timed("Tue 20:00", 160_800, 169_800)  # 30 for 16g 8s on Tuesday; the book sells them for 16g 98s now;
                                                    # the row's gold adds a 6s deposit: 16g 14s


def amaya() -> list[Row]:
    """Amaya's nine rows (DN1).

    Returns:
        The rows, in no particular order.
    """
    return [
        row("tl", AMAYA, "buy", "Thick Leather", 4304, 30, 161_400, 55_000, at(3, 19), 0.85, "sell Thu 19:00",
            ready_ms=at(1, 20), timed=THICK_TIMED),
        row("mb", AMAYA, "mail", "Mithril Bar", 3860, 4, None, None, at(2, 19), None, "to Brugan", rank_net=24_000.0,
            note="for Mithril Spurs +2g 40s Wed"),
        row("elixir", AMAYA, "craft", "Elixir of the Mongoose", 13452, 5, 30_000, 18_000, at(0, 18), 0.88,
            "sell today 18:00"),
        row("mage", AMAYA, "collect", "Mageweave Cloth", 4338, 15, None, 6_000, at(0, 11), None,
            "collect: 2g 56s 50c waiting", position=True),
        row("rugged", AMAYA, "buy", "Rugged Leather", 8170, 40, 60_000, 14_000, at(3, 19), 0.78, "sell Thu 19:00"),
        row("ridge", AMAYA, "de", "Ridge Cleaver of the Bear", 15263, 1, 15_000, 10_500, at(0, 18), 1.0,
            "sell shard today 18:00"),
        row("thorium", AMAYA, "buy", "Thorium Bar", 12359, 20, 80_000, 11_000, at(1, 19), 0.84, "sell Tue 19:00"),
        row("shard", AMAYA, "buy", "Large Brilliant Shard", 14344, 6, 72_000, 12_000, at(5, 19), 0.80,
            "sell Sat 19:00"),
        row("runed", AMAYA, "craft", "Runed Copper Rod", 6218, 1, 37_000, 16_300, at(6, 18), 0.82, "sell Sun 18:00",
            waiting="Copper Bar in the mail, 11:38",
            path="craft when the Copper Bar arrives (11:38) → post Sun 10:00 → sells best Sun 18:00 (+12% over its "
                 "average price)"),
    ]


def brugan() -> list[Row]:
    """Brugan's three rows (DN9), the kit as a funded stock row.

    Returns:
        The rows.
    """
    return [
        row("silver", BRUGAN, "craft", "Silver Rod", 6338, 1, 12_000, 40_000, at(0, 18), 0.90, "sell today 18:00"),
        row("spurs", BRUGAN, "craft", "Mithril Spurs", 7969, 2, 36_000, 24_000, at(2, 19), 0.78, "sell Wed 19:00",
            waiting="Mithril Bar from Amaya"),
        row("kit", BRUGAN, "post", "Medium Armor Kit", 2313, 10, None, 9_000, at(0, 18), 0.76, "post now",
            stock=True),
    ]


KIT_POSITION = row("kit-pos", BRUGAN, "relist", "Medium Armor Kit", 2313, 10, None, 9_000, at(0, 18), None,
                   "relist: undercut by 40c", position=True)


def settings(now: int = NOW, min_profit: int = 10_000) -> Settings:
    """The settings the mockup plans with.

    Args:
        now: Now, UTC ms.
        min_profit: Copper.

    Returns:
        Settings with the default premium.
    """
    return Settings(now, min_profit)


def row_json(r: Row) -> dict:
    """A Row as the scenario file writes it.

    Args:
        r: The row.

    Returns:
        Its fields; `timed` an object or null.
    """
    return asdict(r)


def settings_json(s: Settings) -> dict:
    """Settings as the scenario file writes them.

    Args:
        s: The settings.

    Returns:
        Its fields.
    """
    return asdict(s)


# ---------------------------------------------------------------- the dashboard's page (D109-D111)

GOLD = {AMAYA: 2_100_000, BRUGAN: 1_040_000}         # in hand: 314g
TIED = 418_000                                       # Amaya 7g + Brugan 34g 80s in open positions
CELLS = {"strategy": "Flip", "each": "—", "chance": "85%", "chance_note": "", "confidence": "high", "dot": "h",
         "sales": "140", "supply": "320", "risk": "5%", "risk_amber": False}
# The Not funded rows in their order (D112's groups): more room, blocked, under the minimum.
UNFUNDED = (("room", "Lesser Mana Potion", "Brugan", "needs 1g 24s more room"),
            ("blocked", "Elixir of Fortitude", "Amaya", "sells 3/day, 40 planned"),
            ("blocked", "Greater Magic Essence", "Amaya", "1 week of data"),
            ("blocked", "Grunt's Bracers of Defense", "Amaya", "needs Enchanting 150"),
            ("min", "Silk Cloth", "Amaya", "under the 1g minimum"),
            ("min", "Scouting Gloves of the Monkey", "Amaya", "under the 1g minimum"),
            ("min", "Embossed Leather Gloves", "Amaya", "under the 1g minimum"),
            ("min", "Coarse Stone", "Brugan", "under the 1g minimum"),
            ("min", "Linen Cloth", "Amaya", "under the 1g minimum"))


def row_fact(r: Row) -> dict:
    """One of DN9's rows as do_next_view.stage stages it.

    Args:
        r: The row.

    Returns:
        A funded opportunity's facts (Thick Leather's buy at its Tue 20:00 slot), a mail step's or a position's.
    """
    base = {"id": r.row_id, "skip": "" if r.position else f"act:{r.row_id}", "char": r.char_id, "action": r.action,
            "item": r.item, "quality": 1, "key": r.key, "qty": r.qty, "cost": r.cost, "net": r.net,
            "rank_net": r.rank_net, "sale_ms": r.sale_ms, "chance": r.chance, "ready_ms": 0}
    if r.position:
        return {**base, "when": r.when, "position": True, "detail": "Listed"}
    if r.action == "mail":
        return {**base, "ready_ms": r.ready_ms, "to": "Brugan", "for": "Mithril Spurs"}
    return {**base, "buy_ms": r.ready_ms if r.timed else None, "cost_now": r.timed.cost_now if r.timed else None,
            "buys": r.timed.planned_cost if r.timed else (r.cost or 0),
            "waiting": r.waiting, "stock": r.stock, "position": False, "verb": "buy", "cells": CELLS}


def dashboard_payload(min_profit: int = 10_000) -> dict:
    """The Portfolio page as stage would store it for DN9's twelve rows (D109).

    Args:
        min_profit: Config min_profit, copper.

    Returns:
        The staged payload: Amaya 210g and Brugan 104g in hand, 41g 80s tied up, 1 position waiting, the 9 Not
        funded rows, Heavy Leather not selling and Medium Leather to reconcile; the Details tiles at 30%.
    """
    from ahsync.engine.do_next_view import not_funded_groups
    rows = amaya() + brugan()
    unfunded = [{"group": g, "action": "buy", "item": item, "quality": 1, "qty": 1, "character": char, "cost": "—",
                 "net": "—", "net_class": "", "chance": "—", "dot": "", "confidence": None, "short": short,
                 "status": "", "detail": ""} for g, item, char, short in UNFUNDED]
    funded = [row_fact(r) for r in rows if not r.position]
    positions = [row_fact(r) for r in rows if r.position]
    s = settings(NOW, min_profit)
    return {
        "staged": {"offset_ms": 0, "post_lead_hours": 8, "max_trend_total": 0.15,
                   "settings": {"min_profit": s.min_profit, "premium_base": s.premium_base,
                                "premium_per_day": s.premium_per_day, "immediate_hours": s.immediate_hours},
                   "rows": funded, "positions": positions, "waiting": 1,
                   "reconcile": [{"item": "Medium Leather", "qty": 20, "character": "Amaya"}],
                   "decisions": [{"key": "4234", "item": "Heavy Leather", "quality": 1, "record": ""}],
                   "free": sum(GOLD.values()), "tied": TIED, "times": {}},
        "strip_free": "Amaya 210g · Brugan 104g",
        "tiles": [{"label": "Capital base", "value": "355g 80s"}, {"label": "Risk limit · 30%", "value": "106g 74s 40c"},
                  {"label": "Remaining capacity", "value": "64g 94s 40c"}],
        "risk": {"options": [10, 20, 30, 40, 50], "selected": 30, "values": [0.1, 0.2, 0.3, 0.4, 0.5]},
        "min_profit": {"options": [[0, "0"], [1000, "10s"], [5000, "50s"], [10000, "1g"], [20000, "2g"],
                                   [50000, "5g"]], "selected": min_profit},
        "fresh": "portfolio snapshot Mon 10:38",
        "not_funded": unfunded, "not_funded_groups": not_funded_groups(unfunded, min_profit),
        "positions": CARDS["positions"], "pool": CARDS["pool"], "empty": None, "help": CARDS["help"],
    }


def _cards() -> dict:
    """Details' Active positions and pool cards, as the dashboard mockup world stages them (D78)."""
    from ahsync.engine.do_next_view import DoNextInputs, stage
    from tests.support import mockup_export
    return stage(DoNextInputs(mockup_export.page_inputs(), {}))


CARDS = _cards()
