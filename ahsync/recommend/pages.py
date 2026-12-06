"""Desktop recommendations: Disenchant and Craft options and pages (SPEC §3.4A-B, §3.5).

Built from market intelligence plus character state only: they never read history
(AR3). M3 limits, refined in M4: hold value = posting-now sell value, the unsold
fallback is the vendor price only.
"""
from __future__ import annotations

import math
from collections.abc import Sequence

from ahsync.config import Config, market_settings
from ahsync.engine import capacity, craft, disenchant, fees, profile, sellprob, sizing, views
from ahsync.engine.cooldowns import CooldownRecipe, with_catalog
from ahsync.engine.de_table import DE_TABLE
from ahsync.engine.plan import PlanAction
from ahsync.engine.plan_chains import target_cells
from ahsync.engine.planned_crafts import chain_lines, craft_chains
from ahsync.engine.sellprob import Supply
from ahsync.history.reads import ItemInfo, suffix_names_of
from ahsync.intel.contract import ItemIntel, others_supply, price_acceptance
from ahsync.recommend.cooldown_catalog import catalog_by_spell
from ahsync.recommend.listings import listed_units
from ahsync.state.reads import RecipeRow, StateReader

DE_KIND = {2: "weapon", 4: "armor"}     # WoW item class -> DE table kind
HOUR_MS = 3_600_000


def _market(stats: ItemIntel | None) -> views.MarketActivity:
    """The market activity cells for an item's posting-now intelligence (SPEC §3.5).

    Args:
        stats: The item's intelligence, or None.

    Returns:
        The cells; "—" everywhere when there is no intelligence.
    """
    if stats is None:
        return views.market_activity(None, None, None, None, None)
    return views.market_activity(stats.chance, stats.conf, stats.sold_per_day, stats.volume_source, stats.units_on_ah,
                                 stats.volume_kind)


def _mat_caps(mat_keys: set[int], stats: dict[int, ItemIntel], now_ms: int, cfg: Config,
              mine: dict[int, int]) -> dict[int, float]:
    """Each item's liquidity cap for the posting-now window: a share of others' listings (SPEC §3.4 Liquidity, R33).

    Args:
        mat_keys: Items to cap (the mats disenchant buys would yield, or a craft's product).
        stats: Item key -> intelligence (listed supply and its pattern, reference stack).
        now_ms: Now; the window is the next sell_window_hours.
        cfg: Config (sell_window_hours, max_supply_share).
        mine: Item key -> your units listed now: not others' supply (intel.contract.others_supply).

    Returns:
        Item key -> how many units of yours may be listed in all; one stack of 1 for an item with no intelligence.
    """
    hours = sellprob.posting_now_window(now_ms, cfg.sell_window_hours)
    caps = {}
    for key in sorted(mat_keys):
        s = stats.get(key)
        if s is None:
            caps[key] = 1
            continue
        pattern = profile.unpack(s.supply_how, s.supply_weeks).values if s.supply_how else ()
        listed = capacity.window_supply(others_supply(s, mine.get(key, 0)), pattern, now_ms // HOUR_MS, hours)  # V23
        caps[key] = capacity.liquidity_cap(listed, cfg.max_supply_share, s.ref_stack)
    return caps


def disenchant_page(state: StateReader, char_ids: list[str], stats: dict[int, ItemIntel], items: dict[int, ItemInfo],
                    total_gold: int, now_ms: int, cfg: Config, room: int | None = None) -> dict:
    """The Disenchant page payload (SPEC §3.4A, §3.5).

    Every disenchantable item is evaluated whether or not a character can disenchant it (D71): with
    nobody at Enchanting the rows are research, under the notice. The mats of all the buys together
    stay within each mat's cap: buys are taken best profit first until a mat's cap is reached (SPEC
    §3.4 market capacity, R15). A buy bigger than the portfolio's remaining capacity is left out (SPEC
    §3.4 Risk, §3.4D.1).

    Args:
        state: Character state (the best Enchanting skill, for the notice only).
        char_ids: Your characters on the market.
        stats: Item key -> stats.
        items: Item metadata.
        total_gold: All your characters' gold.
        now_ms: Now (the mats' posting-now window).
        cfg: Config (the liquidity cap's window and supply share).
        room: The remaining capacity of the exposure budget, copper (SPEC §3.4D.1); None for no limit.

    Returns:
        {"rows": [...], "hidden": buys left out for capacity or risk, "notice": views.disenchant_notice (None
        while a character has Enchanting), "help": header -> tooltip}, profit highest first.
    """
    listings = [(key, s.cur, items[key].quality, items[key].ilvl, DE_KIND[items[key].item_class])
                for key, s in sorted(stats.items())
                if s.cur and not s.cur_suspect and key in items and items[key].item_class in DE_KIND
                and items[key].ilvl]                                                   # FM5
    sell = {key: s.sell_value for key, s in stats.items() if s.sell_value is not None}
    found, too_risky = [], 0
    best_skill = state.best_skill(char_ids, "Enchanting")
    for t in disenchant.targets(listings, DE_TABLE, sell):                              # D71: never gated
        if room is not None and t.buy_copper > room:
            too_risky += 1
            continue
        info = items[t.key]
        _, outcomes = disenchant.outcomes_for(DE_TABLE, info.quality, info.ilvl, DE_KIND[info.item_class])
        found.append((t, info, outcomes, {m: chance * (lo + hi) / 2 for m, chance, lo, hi in outcomes}))
    mine = listed_units(state, char_ids, now_ms)                                          # R33
    caps = {k: max(0, cap - mine.get(k, 0)) for k, cap in _mat_caps({m for *_, units in found for m in units}, stats,
                                                                        now_ms, cfg, mine).items()}
    taken, dropped = capacity.take_within_caps([capacity.Candidate(t.key, t.ev - t.buy_copper, units)
                                                for t, _, _, units in found], caps)
    rows = []
    for t, info, outcomes, _ in found:
        if t.key not in taken:
            continue
        mats = tuple((items[m].name if m in items else str(m), chance * (lo + hi) / 2) for m, chance, lo, hi in outcomes)
        main_mat = max(outcomes, key=lambda o: (o[1] * (o[2] + o[3]), -o[0]))[0]
        rows.append(views.disenchant_row(views.DisenchantInput(
            t.key, info.name, info.quality or 0, info.ilvl, t.buy_copper, mats, t.ev, _market(stats.get(main_mat)),
            None if stats[t.key].cur_age_ms is None else max(0, stats[t.key].cur_age_ms)), total_gold))   # IU6
    return {"rows": rows, "hidden": len(dropped) + too_risky, "notice": views.disenchant_notice(best_skill),
            "help": views.COLUMN_HELP}


def craft_market(state: StateReader, char_ids: list[str], stats: dict[int, ItemIntel], items: dict[int, ItemInfo]
                  ) -> craft.Market:
    """Where reagents can come from: books, vendors, your stock at its hold value (SPEC §3.4B).

    Args:
        state: Character state.
        char_ids: Your characters.
        stats: Item key -> stats (books and sell values).
        items: Item metadata (vendor prices).

    Returns:
        The craft Market, for the mats of the characters' known recipes only: a craft never looks at
        another item's book, and copying all ~15k books per craft tried made a re-plan seconds slower.
    """
    mats = {key for r in state.known_recipes(char_ids) for key, _ in r.reagents}
    books = {}
    for key, s in ((k, stats[k]) for k in sorted(mats) if k in stats and not stats[k].cur_suspect):   # FM5
        levels: dict[int, float] = {}
        for price, stack, _, count in s.book:
            levels[price] = levels.get(price, 0.0) + stack * count
        if not levels and s.cur is not None and s.cur_qty:
            levels = {s.cur: float(s.cur_qty)}          # no book: cur × curQty (SPEC §3.4 "depth unknown")
        books[key] = sorted(levels.items())
    vendor = {k: items[k].vendor_buy for k in state.vendor_reagent_keys() if k in items and items[k].vendor_buy}
    hold = {key: stats[key].sell_value for key in sorted(mats) if key in stats and stats[key].sell_value is not None}
    return craft.vendor_first(craft.Market(books, vendor, {k: float(v) for k, v in state.owned_units(char_ids).items()},
                                           hold))                                       # R22


def full_valued(stats: ItemIntel | None, cfg: Config) -> bool:
    """Whether a product posted now is sized by buyers and valued in full (SPEC §3.3.2 Full value, C27).

    Args:
        stats: The product's intelligence, or None.
        cfg: Config (post_value, falling_trend_pct).

    Returns:
        True under post_value "full" for a priced item that isn't falling (sizing.falling); else False.
    """
    return (cfg.post_value == "full" and stats is not None and stats.post_price is not None
            and not sizing.falling(stats.trend7, stats.movers, cfg.falling_trend_pct))


def falling_marked(stats: ItemIntel | None, cfg: Config) -> bool:
    """Whether a product's profit carries the "exp." marker (SPEC §3.3.2 Full value, P7, D122).

    Args:
        stats: The product's intelligence, or None.
        cfg: Config (post_value, falling_trend_pct).

    Returns:
        True under post_value "full" for a falling item (sizing.falling): it keeps the expected value; else False.
    """
    return (cfg.post_value == "full" and stats is not None
            and sizing.falling(stats.trend7, stats.movers, cfg.falling_trend_pct))


def _buyer_room(stats: ItemIntel, units: int, mine: int, now_ms: int, cfg: Config) -> int:
    """Units more of a product the posting-now window's buyers can take at its post price (SPEC §3.3.2, C27).

    Args:
        stats: The product's intelligence, with a post price.
        units: Your units of it, held or listed (they sell first).
        mine: Your units of it listed now (they are in the book too).
        now_ms: Now; the window is the next sell_window_hours.
        cfg: Config (buyer_share, the posting-now window).

    Returns:
        sizing.buyer_cap of the window's buyers, counting others' units at or under the price and yours; 1 when the
        sales rate is unknown (decision 5).
    """
    if stats.sold_per_day is None:
        return max(0, 1 - units)
    hours = sellprob.posting_now_window(now_ms, cfg.sell_window_hours)
    window_buyers = sizing.buyers(stats.sold_per_day, hours, sales_pattern(stats) or sellprob.FLAT_HOW,
                                  stats.post_price, price_acceptance(stats))
    book = [(price, float(stack * count), band) for price, stack, band, count in stats.book] or None
    ahead = sum(c.units for c in sellprob.ahead_of(book, stats.post_price, stats.cur, stats.cur_qty))
    return sizing.buyer_cap(window_buyers, max(0.0, ahead - mine) + units, cfg.buyer_share)


def _product_net(stats: ItemIntel | None, recipe: RecipeRow, items: dict[int, ItemInfo], now_ms: int, cfg: Config):
    """n -> net of n crafts' output posted now: expected, the chance falling as more is posted, or in full (SPEC §3.4B).

    Valued in full (full_valued, C27) every unit sells at the post price less the cut; _craft_room keeps the crafts
    within the buyers.

    Args:
        stats: The product's stats.
        recipe: The recipe.
        items: Item metadata.
        now_ms: Now.
        cfg: Config.

    Returns:
        A function of the craft count, cached per n.
    """
    cache: dict[int, float] = {0: 0.0}
    avg_yield = (recipe.yield_min + recipe.yield_max) / 2
    vendor_sell = (items[recipe.product].vendor_sell if recipe.product in items else None) or 0

    def net(n: int) -> float:
        """Expected net of n crafts' output.

        Args:
            n: Number of crafts.

        Returns:
            Float copper; the vendor value when the product has no price.
        """
        if n not in cache:
            units = max(1, views.round_half_up(n * avg_yield))
            if stats is None or stats.post_price is None:
                cache[n] = units * float(vendor_sell)
            elif full_valued(stats, cfg):
                cache[n] = sizing.full_post(units, stats.post_price, 0, 0)             # C27; no relists (P6)
            else:
                supply = Supply(stats.sold_per_day, stats.listed_per_day, stats.book or None, stats.cur, stats.cur_qty)
                p, _ = sellprob.posting_chance(supply, stats.post_price, units, now_ms, market_settings(cfg),
                                               sales_pattern(stats), stats.undercut_share, price_acceptance(stats))   # D128
                duration = fees.shortest_duration_covering(cfg.sell_window_hours)
                cache[n] = sellprob.expected_post(p, units, stats.post_price, float(vendor_sell),
                                                  fees.deposit_copper(vendor_sell, units, duration))
        return cache[n]
    return net


def sales_pattern(stats: ItemIntel) -> tuple[float, ...] | None:
    """An item's hourly sales profile, the demand of its posting-now chance (SPEC §3.3.2, P26).

    Args:
        stats: The item's intelligence.

    Returns:
        168 ratios; None when it has none (flat).
    """
    return tuple(profile.unpack(stats.sales_how, stats.sales_weeks).values) if stats.sales_how else None


def _held_and_listed(state: StateReader, char_ids: list[str]) -> dict[int, int]:
    """Units of each item you hold or have up for auction, every character together (D45).

    Args:
        state: Character state.
        char_ids: Your characters.

    Returns:
        Item key -> units.
    """
    have = dict(state.owned_units(char_ids))
    for _, key, _, stack, _, count, *_ in state.own_auctions(char_ids):
        have[key] = have.get(key, 0) + stack * count
    return have


def _craft_room(r: RecipeRow, stats: dict[int, ItemIntel], have: dict[int, int], now_ms: int, cfg: Config,
                mine: dict[int, int]) -> tuple[int, str]:
    """How many crafts the market can take now: the product's liquidity cap, less what you have (D45, A30, A36).

    Args:
        r: The recipe.
        stats: Item key -> intelligence.
        have: Item key -> units you hold or have listed.
        now_ms: Now (the posting-now window).
        cfg: Config.
        mine: Item key -> your units listed now (others' supply leaves them out, R33).

    Returns:
        (most crafts, at least 1 while any units are left; "held" when what you have fills the cap, else ""). Valued
        in full (full_valued, C27) the buyers cap it too: the smaller of the two, the stack floor a ceiling only.
    """
    cap = _mat_caps({r.product}, stats, now_ms, cfg, mine)[r.product]
    units = have.get(r.product, 0)
    s = stats.get(r.product)
    if full_valued(s, cfg):
        cap = units + sizing.both_caps(_buyer_room(s, units, mine.get(r.product, 0), now_ms, cfg), int(cap - units))
    avg_yield = (r.yield_min + r.yield_max) / 2
    if units >= cap:
        return 0, "held"
    return max(1, math.floor((cap - units) / avg_yield)), ""


def _places(state: StateReader, char_ids: list[str], now_ms: int) -> dict[int, list[tuple[str, str, int]]]:
    """Where each item you own sits, with the age of that snapshot (D24).

    Args:
        state: Character state.
        char_ids: Your characters.
        now_ms: Now.

    Returns:
        Item key -> (character id, place, snapshot age ms) per place holding unbound units.
    """
    times = state.snapshot_times(char_ids)
    out: dict[int, list[tuple[str, str, int]]] = {}
    for char_id, place, key, _, bound in state.holdings(char_ids):
        if not bound and (char_id, place) in times:
            out.setdefault(key, []).append((char_id, place, now_ms - times[(char_id, place)]))
    return out


def _chain_rows(state: StateReader, recipes: list[RecipeRow], planned: Sequence[PlanAction],
                stats: dict[int, ItemIntel], items: dict[int, ItemInfo], total_gold: int, offset_ms: int,
                full: bool = False) -> list[dict]:
    """The plan's craft chains as Craft page rows (D56).

    Args:
        state: Character state (skills).
        recipes: Known recipes (the product's profession).
        planned: The plan's actions.
        stats: Item key -> intelligence.
        items: Item metadata (names).
        total_gold: All your characters' gold, for risk.
        offset_ms: Local time minus UTC.
        full: Config post_value is "full": a chain whose craft keeps the expected value is marked "exp." (D122).

    Returns:
        Rows as views.craft_row makes them, best net first.
    """
    names = {k: i.name for k, i in items.items()}
    profession = {r.product: r.profession for r in recipes}
    out = []
    for c in craft_chains(planned):
        f = c.final
        trade = profession.get(f.key, "")
        skill = state.skill_of(f.char_id, trade) if trade else None
        out.append(views.craft_row(views.CraftInput(
            0, views.item_name(f.key, items, suffix_names_of(items)), views.item_quality(f.key, items), trade,
            f"{f.char_id.split('-')[0]} ({trade} {skill})" if skill is not None else f.char_id.split("-")[0],
            "Plan", f.qty, views.craft_money(f.qty, c.mat_gold, {}, names), c.mat_gold,
            c.sale.price if c.sale and c.sale.kind == "post" else None, c.net, _market(stats.get(f.key)), "", "",
            chain_lines(c, names, offset_ms), target_cells(c.net, f.net_target),             # D124
            full and f.value_kind == "expected"), total_gold))                              # D122
    return out


def engine_recipes(rows: Sequence, by_spell: dict[int, CooldownRecipe]) -> tuple[craft.Recipe, ...]:
    """The known recipes with a product, as the engine takes them, the catalog's cooldowns filled (SPEC §3.4F.10).

    Args:
        rows: state.known_recipes' rows.
        by_spell: The cooldown catalog by spell (CD35).

    Returns:
        craft.Recipe per row with a product, in the rows' order.
    """
    return tuple(with_catalog(craft.Recipe(r.spell, r.product, r.yield_min, r.yield_max, r.reagents, r.crafters,
                                           r.cooldown_s), by_spell) for r in rows if r.product is not None)


def intermediates(recipes: Sequence[craft.Recipe]) -> dict[int, list[craft.Recipe]]:
    """Product -> the recipes a chain may craft it with: never a cooldown recipe (SPEC §3.4F.10, CD39).

    Args:
        recipes: The known recipes.

    Returns:
        Product key -> its recipes without a cooldown, in the given order.
    """
    by_product: dict[int, list[craft.Recipe]] = {}
    for r in recipes:
        if craft.uses_per_plan(r.cooldown_s) is None:
            by_product.setdefault(r.product, []).append(r)
    return by_product


def craft_page(state: StateReader, char_ids: list[str], stats: dict[int, ItemIntel], items: dict[int, ItemInfo],
               total_gold: int, now_ms: int, cfg: Config, planned: Sequence[PlanAction] = (), offset_ms: int = 0,
               room: int | None = None) -> dict:
    """The Craft page payload (SPEC §3.4B, §3.5): the known recipes worth crafting now (D46).

    Args:
        state: Character state.
        char_ids: Your characters.
        stats: Item key -> stats.
        items: Item metadata.
        total_gold: All your characters' gold.
        now_ms: Now.
        cfg: Config.
        planned: The plan's actions: its craft chains are rows first, and their products get no own row (D56).
        offset_ms: Local time minus UTC, for the chains' sale times.
        room: The remaining capacity of the exposure budget, copper: a recipe's mats stay within it (SPEC
            §3.4D.1, D45); None for no limit.

    Returns:
        {"rows": [...], "hidden": recipes not shown, "footer": text, "help": header -> tooltip}: the plan's chains
        best net first, then the page's own ideas, profit highest first (ties: spell id).
    """
    recipes = [r for r in state.known_recipes(char_ids) if r.product is not None]
    engine = {r.spell: r for r in engine_recipes(recipes, catalog_by_spell())}       # SPEC §3.4F.10, CD35
    by_product = intermediates(list(engine.values()))                                # CD39
    market = craft_market(state, char_ids, stats, items)
    names = {k: i.name for k, i in items.items()}
    held = {(c, k): float(q) for c, k, q in state.owned_lots(char_ids)}
    places = _places(state, char_ids, now_ms)
    have = _held_and_listed(state, char_ids)
    mine = listed_units(state, char_ids, now_ms)                                          # R33
    rows, skipped = [], {}
    chain_products = {c.final.key for c in craft_chains(planned)}
    for r in [r for r in recipes if r.product not in chain_products]:
        left = _craft_room(r, stats, have, now_ms, cfg, mine)
        net = _product_net(stats.get(r.product), r, items, now_ms, cfg)
        option = craft.craft_option(engine[r.spell], market, by_product, net,
                                    budget=room, max_depth=cfg.max_craft_depth,
                                    max_crafts=left[0])                                   # D45
        if not option.crafts:                                                             # D46
            why = left[1] or ("mats" if option.missing else "risk" if craft.craft_option(
                engine[r.spell], market, by_product, net, max_depth=cfg.max_craft_depth, max_crafts=1).crafts
                else "pay")
            skipped[why] = skipped.get(why, 0) + 1
            continue
        crafter, mail = craft.gather(option.owned_used, held, engine[r.spell].crafters)
        crafter = crafter or option.crafter
        skill = state.skill_of(crafter, r.profession)
        value_each = _product_net(stats.get(r.product), r, items, now_ms, cfg)(1)
        lines = views.craft_lines(views.CraftMats(option.owned_used, option.from_vendor, option.bought, option.spent,
                                                  {k: c.crafter for k, c in option.crafted.items()}, mail), names)
        rows.append((option.profit, r.spell, views.craft_row(views.CraftInput(
            r.spell, views.item_name(r.product, items, suffix_names_of(items)), views.item_quality(r.product, items),
            r.profession,
            f"{crafter.split('-')[0]} ({r.profession} {skill})" if skill is not None else crafter.split("-")[0],
            option.source, option.crafts,
            views.craft_money(option.crafts, option.mat_gold, option.owned_used, names), option.mat_gold,
            value_each, option.profit, _market(stats.get(r.product)), "",
            views.stale_note([p for key in option.owned_used for p in places.get(key, ())]), lines,
            expected=falling_marked(stats.get(r.product), cfg)), total_gold)))           # D122
    rows.sort(key=lambda row: (-row[0], row[1]))
    chains = _chain_rows(state, recipes, planned, stats, items, total_gold, offset_ms, cfg.post_value == "full")
    return {"rows": chains + [row for _, _, row in rows], "hidden": sum(skipped.values()),
            "footer": views.craft_footer(len(rows), skipped, len(chains)), "help": views.COLUMN_HELP}
