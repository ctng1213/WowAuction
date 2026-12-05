"""The decision report's sizing rows (sell-all M4, plan §0): full value against expected value (SD35-SD37).

Each row trades the same world twice, under `post_value` "expected" and "full" (`trader.CONFIG_OVERRIDES`), so the
comparison never depends on sim_report's --post-value. What a post showed is its action's `expected_net` for the units
posted; what it realized is its auctions' proceeds after the cut, less the cost of the units sold and the deposits
lost (`trader.Trader.outcomes`). Posts still listed at the end are left out: they have no result yet.
"""
from __future__ import annotations

from pathlib import Path

from sim import trader as trader_module
from sim.decision import GOLD, STARTER_CHARACTERS, Line, plan_run, starter
from sim.inference import START_MS, commodity, gear
from sim.market import DAY_MS, World
from sim.price_rules import CANCEL_SHARE, GEAR_WORTH, PRICE_MIX
from sim.trader import CharacterSpec, Trader

MODES = ("expected", "full")
SHOWN_BAND = 0.15                       # plan §0: shown within ±15% of realized
SELL_THROUGH = 0.85                     # plan §0: at least 85% of the units posted sell
THIN_SHARE = 0.80                       # plan §0: the thin-gear world earns at least 80% of expected's
THIN_GEAR, DROP_GEAR, DROP_CLOTH = 30001, 30002, 30003
SIZING_DAYS, FIRST_LOGIN_DAY, DROP_DAY = 16, 8, 11


def run_mode(world: World, folder: Path, characters: tuple[CharacterSpec, ...], mode: str,
             first_login_ms: int | None = None) -> Trader:
    """A world traded by the plan under one money rule.

    Args:
        world: The scenario.
        folder: An empty folder.
        characters: Our characters.
        mode: "expected" or "full".
        first_login_ms: No login before this time; None from the world's start.

    Returns:
        The trader after the run.
    """
    saved = dict(trader_module.CONFIG_OVERRIDES)
    trader_module.CONFIG_OVERRIDES["post_value"] = mode
    try:
        return plan_run(world, folder / mode, characters, first_login_ms=first_login_ms)
    finally:
        trader_module.CONFIG_OVERRIDES.clear()
        trader_module.CONFIG_OVERRIDES.update(saved)


def settled(t: Trader, keys: set[int]) -> tuple[float, float, int, int]:
    """What the plan's posts of some items showed and realized, over the posts whose auctions all ended.

    Args:
        t: A trader after its run.
        keys: The items counted.

    Returns:
        (shown copper, realized copper, units posted, units sold).
    """
    shown = realized = 0.0
    posted = sold = 0
    for post in t.shown:
        if post.key not in keys or any(a in t.auctions for a in post.auctions):
            continue
        shown += post.shown
        for a in post.auctions:
            units, units_sold, copper = t.outcomes[a]
            posted, sold, realized = posted + units, sold + units_sold, realized + copper
    return shown, realized, posted, sold


def mode_lines(row: str, mode: str, t: Trader, keys: set[int]) -> list[Line]:
    """One mode's shown-against-realized and sell-through lines.

    Args:
        row: The scenario ID.
        mode: "expected" or "full".
        t: The trader after its run.
        keys: The items counted.

    Returns:
        Two lines; the marks apply to "full" (plan §0), "expected" is the reference.
    """
    shown, realized, posted, sold = settled(t, keys)
    gap = None if not realized else shown / realized - 1
    through = None if not posted else sold / posted
    target = mode == "full"
    return [Line(row, f"{mode}: shown ÷ realized − 1 ({shown / GOLD:.2f} g ÷ {realized / GOLD:.2f} g)",
                 "—" if gap is None else f"{gap * 100:+.0f}%", f"±{SHOWN_BAND * 100:.0f}%" if target else "reference",
                 None if gap is None or not target else abs(gap) <= SHOWN_BAND),
            Line(row, f"{mode}: sell-through ({sold} of {posted} units)", "—" if through is None else f"{through:.2f}",
                 f"≥ {SELL_THROUGH}" if target else "reference",
                 None if through is None or not target else through >= SELL_THROUGH)]


def made(t: Trader) -> int:
    """Realized copper of a run: proceeds − cost − cuts − deposits lost.

    Args:
        t: The trader after its run.

    Returns:
        Copper.
    """
    return t.ledger.gains - t.ledger.cuts - t.ledger.deposits_lost


def sd35(folder: Path, seed: int = 1) -> list[Line]:
    """SD35: the starter world's stock sold under both rules: shown against realized, and sell-through.

    Args:
        folder: An empty folder.
        seed: The world's seed.

    Returns:
        Four lines: shown against realized and sell-through, per mode.
    """
    keys = {key for spec in STARTER_CHARACTERS for key, _ in spec.bags}
    lines: list[Line] = []
    for mode in MODES:
        lines += mode_lines("SD35", mode, run_mode(starter(seed), folder, STARTER_CHARACTERS, mode), keys)
    return lines


def thin_world(seed: int, shifts: tuple = ()) -> World:
    """SD36/SD37's market: real-shaped cloths, a thin gear item (8 listings and 30 buyers a day), and for SD37 a gear
    item and a cloth whose prices fall to 0.6 × on day 11.

    Args:
        seed: The world's seed.
        shifts: The falling items' price shifts; () for SD36's steady world.

    Returns:
        The World.
    """
    items = [gear(THIN_GEAR, "Thin Gear", GEAR_WORTH, 30, 8, price_mix=PRICE_MIX, cancel_share=CANCEL_SHARE)]
    if shifts:
        items += [gear(DROP_GEAR, "Falling Gear", GEAR_WORTH, 30, 40, price_mix=PRICE_MIX, cancel_share=CANCEL_SHARE,
                       shifts=shifts),
                  commodity(DROP_CLOTH, "Falling Cloth", 100, 120, 60, cancel_share=0.06, shifts=shifts)]
    return World(seed, START_MS, SIZING_DAYS, tuple(items))


def sd36(folder: Path, seed: int = 1) -> list[Line]:
    """SD36: 20 thin gear items held from the start, the plan logging in from day 8: gold made under both rules.

    Args:
        folder: An empty folder.
        seed: The world's seed.

    Returns:
        Each mode's shown-against-realized and sell-through, then full's gold made against expected's.
    """
    holder = (CharacterSpec("Amaya", 100 * GOLD, bags=((THIN_GEAR, 20),)),)
    runs = {m: run_mode(thin_world(seed), folder, holder, m, START_MS + FIRST_LOGIN_DAY * DAY_MS) for m in MODES}
    lines = [line for m in MODES for line in mode_lines("SD36", m, runs[m], {THIN_GEAR})]
    base, full = made(runs["expected"]), made(runs["full"])
    share = None if base <= 0 else full / base
    return lines + [Line("SD36", f"made: full {full / GOLD:.2f} g against expected {base / GOLD:.2f} g",
                         "—" if share is None else f"{share * 100:.0f}%", f"≥ {THIN_SHARE * 100:.0f}%",
                         None if share is None else share >= THIN_SHARE)]


def sd37(folder: Path, seed: int = 1) -> list[Line]:
    """SD37: falling gear and cloth held through a drop to 0.6 × on day 11: both rules should exit alike.

    Args:
        folder: An empty folder.
        seed: The world's seed.

    Returns:
        Units of the falling items still held at the end, per mode, and full's gold made against expected's.
    """
    world = thin_world(seed, ((START_MS + DROP_DAY * DAY_MS, 0.6, 1.0),))
    holder = (CharacterSpec("Amaya", 100 * GOLD, bags=((DROP_GEAR, 20), (DROP_CLOTH, 400))),)
    runs = {m: run_mode(world, folder, holder, m, START_MS + FIRST_LOGIN_DAY * DAY_MS) for m in MODES}
    left = {m: sum(lot.units for (_, key), lot in runs[m].ledger.bags.items() if key in (DROP_GEAR, DROP_CLOTH))
            for m in MODES}
    base, full = made(runs["expected"]), made(runs["full"])
    share = None if base <= 0 else full / base
    return [Line("SD37", f"falling units still held: full {left['full']}, expected {left['expected']}",
                 str(left["full"] - left["expected"]), "≤ 0", left["full"] <= left["expected"]),
            Line("SD37", f"made: full {full / GOLD:.2f} g against expected {base / GOLD:.2f} g",
                 "—" if share is None else f"{share * 100:.0f}%", f"≥ {THIN_SHARE * 100:.0f}%",
                 None if share is None else share >= THIN_SHARE)]


SIZING_ROWS = {"SD35": sd35, "SD36": sd36, "SD37": sd37}    # the report's sizing rows (sim_report merges them)
