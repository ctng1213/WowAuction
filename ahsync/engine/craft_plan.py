"""The weekly plan, part 3: craft to sell later (SPEC §3.4C.3).

Each recipe's output is valued at the product's best selling window in the next 7
days (or posting now), with the room left in that window's capacity. The craft count
comes from craft.craft_option (each extra craft must still pay); its crafts are the
portfolio's Craft and Multistage batches (SPEC §3.4D.3), and the optimizer decides how many
are funded. A funded craft becomes a linked chain: buy the missing mats → craft any
intermediates (mailing them when another character makes the next step) → mail the owned
mats other characters hold to the crafter (craft.gather picks the crafter, C19, C22) →
craft → post the product. The chain's profit sits on the craft; mat buys and mail carry
none (SPEC §3.4 expected net, D22). Pure: data in, numbers out.
"""
from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace

from ahsync.engine import buy_timing, craft, fees, sellprob, sizing
from ahsync.engine.plan import HOUR_MS, OptionValue, PlanAction, PlanSettings, PostOption, SellFacts, alternative, \
    choose_option, full_room, post_chance, post_options, sized_by_buyers, window_id

STEP_MS = 60_000      # chain steps a minute apart, so their order shows in time


@dataclass(frozen=True)
class CraftWorld:
    """What craft planning reads: your recipes, where mats come from, and the products' facts."""

    recipes: tuple[craft.Recipe, ...]                         # known recipes that make an item, by spell
    by_product: Mapping[int, Sequence[craft.Recipe]]          # product key -> recipes, for crafted reagents
    market: craft.Market                                      # books, vendors, your stock at hold value
    products: Mapping[int, SellFacts]                         # product key -> what the plan knows
    held: Mapping[tuple[str, int], float] = field(default_factory=dict)   # (character, key) -> owned units (C22)
    timing: Mapping[int, buy_timing.MatTiming] = field(default_factory=dict)   # mat -> its target and facts (TB7)


def units_made(crafts: int, recipe: craft.Recipe) -> int:
    """Units n crafts make on average, rounded half up, at least one when crafting.

    Args:
        crafts: Number of crafts.
        recipe: The recipe.

    Returns:
        Units; 0 for no crafts.
    """
    return 0 if crafts <= 0 else max(1, math.floor(crafts * recipe.avg_yield + 0.5))


def best_sale(f: SellFacts, opts: list[PostOption], ledger: dict, units: int,
              s: PlanSettings, value: OptionValue | None = None) -> tuple[int, float, float] | None:
    """Where the product's units sell best, within the capacity left.

    Args:
        f: The product.
        opts: Its post options (posting now included).
        ledger: (item key, window id) -> units already planned.
        units: Units to post together.
        s: Settings.
        value: choose_option's value (the timing premium); None picks by expected value.

    Returns:
        (option index, value, P) as plan.choose_option picks it: a window must beat posting now by its required
        uplift (R26); None when no window has room. Sized by buyers (plan.sized_by_buyers, SPEC §3.3.2 Full value,
        C27) an option also needs buyer room for every unit, the value is the full value and a window needs
        min_window_gain; a craft never plans a relist (P6). "Now" for the units still listed at a window's post time
        is the earliest option's time (posting now's, when the product has one).
    """
    full = sized_by_buyers(f, s)
    now_ms = min((o.at_ms for o in opts), default=0)
    scored = []
    for i, o in enumerate(opts):
        used = ledger.get((f.key, window_id(o)), 0.0)
        if used + units > o.cap or (full and full_room(f, o, used, now_ms, s) < units):
            continue
        p = post_chance(f, o.price, units, o.hours, used, s, (o.at_ms - now_ms) / HOUR_MS)
        if full:
            scored.append((i, sizing.full_post(units, o.price, 0, 0), p))
            continue
        deposit = fees.deposit_copper(f.vendor_sell, units, o.duration_h)
        scored.append((i, sellprob.expected_post(p, units, o.price, alternative(f)[1], deposit), p))
    return choose_option(opts, scored, s, value, s.min_window_gain if full else 0.0)


def product_value(f: SellFacts, recipe: craft.Recipe, opts: list[PostOption], ledger: dict,
                  s: PlanSettings, value: OptionValue | None = None) -> Callable[[int], float]:
    """n -> expected value of n crafts' output at its best window (SPEC §3.4C.3).

    Args:
        f: The product.
        recipe: The recipe.
        opts: The product's post options.
        ledger: The capacity ledger; read only.
        s: Settings.
        value: best_sale's value.

    Returns:
        A function of the craft count; output no window has room for is worth nothing,
        so the craft count stops where capacity ends.
    """
    cache: dict[int, float] = {0: 0.0}

    def worth(n: int) -> float:
        """Expected value of n crafts' output.

        Args:
            n: Crafts.

        Returns:
            Float copper.
        """
        if n not in cache:
            best = best_sale(f, opts, ledger, units_made(n, recipe), s, value)
            cache[n] = best[1] if best else -math.inf
        return cache[n]
    return worth


def intermediate_buys(option: craft.CraftOption) -> list[tuple[str, int, float]]:
    """The mats bought for the intermediates a chain crafts itself (SPEC §3.4B crafting chains, C25).

    craft_option sources an intermediate's mats unit by unit from the same stock and book as the rest, so
    these are exactly the units it priced: your stock covers what it can, the rest is bought.

    Args:
        option: The planned craft option.

    Returns:
        (the intermediate's crafter, mat key, units) per bought mat (AH or vendor), by crafter then mat.
    """
    return [(crafter, mat, units) for (crafter, mat), units in sorted(option.inner_bought.items())]


def consume(market: craft.Market, option: craft.CraftOption, extra: Sequence[tuple[str, int, float]] = ()) -> craft.Market:
    """The market after a chain: the owned mats it used, its intermediates' included, and the AH units it bought are gone.

    Args:
        market: Before.
        option: The planned craft option.
        extra: Further (crafter, key, units) bought for intermediates.

    Returns:
        A new Market; vendor stock is unlimited and unchanged.
    """
    used = dict(option.owned_used)
    for (_, key), units in option.inner_owned.items():                  # an intermediate's own stock (C25)
        used[key] = used.get(key, 0.0) + units
    owned = {k: v - used.get(k, 0.0) for k, v in market.owned.items()}
    bought = dict(option.bought)
    for _, key, units in extra:
        bought[key] = bought.get(key, 0.0) + units
    books = {}
    for key, levels in market.books.items():
        need = bought.get(key, 0.0) if key not in market.vendor else 0.0
        left = []
        for price, units in sorted(levels):
            take = min(need, units)
            need -= take
            if units - take > 0:
                left.append((price, units - take))
        books[key] = left
    return replace(market, owned=owned, books=books)


def use_held(held: Mapping[tuple[str, int], float], crafter: str, used: Mapping[int, float],
             mail: Mapping[int, Sequence[tuple[str, int]]]) -> dict[tuple[str, int], float]:
    """Who still holds which owned mats after a chain: the crafter's own are used first, then the mailed ones (C22).

    Args:
        held: (character, key) -> units before the chain.
        crafter: The chain's crafter.
        used: Item key -> owned units the chain uses.
        mail: From craft.gather: key -> ((sender, units), ...).

    Returns:
        A new mapping; nothing goes below 0.
    """
    left = dict(held)
    for key, units in used.items():
        left[(crafter, key)] = left.get((crafter, key), 0.0) - min(units, left.get((crafter, key), 0.0))
        for sender, sent in mail.get(key, ()):
            left[(sender, key)] = max(0.0, left.get((sender, key), 0.0) - sent)
    return left


def chain_held(held: Mapping[tuple[str, int], float], option: craft.CraftOption,
               mail: Mapping[int, Sequence[tuple[str, int]]]) -> dict[tuple[str, int], float]:
    """Who still holds which owned mats after a chain, its intermediates' own stock included (C22, C25).

    Args:
        held: (character, key) -> units before the chain.
        option: The chain's craft option.
        mail: From craft.gather for the final recipe's owned mats.

    Returns:
        A new mapping: use_held for the final recipe, then each intermediate crafter's own units.
    """
    left = use_held(held, option.crafter, option.owned_used, mail)
    for (crafter, mat), units in sorted(option.inner_owned.items()):
        left = use_held(left, crafter, {mat: units}, {})
    return left


def buy_terms(market: craft.Market, key: int, units: float) -> tuple[int, int]:
    """Price and cost of buying a mat: the vendor when it sells it, else the AH from the cheapest listing.

    Args:
        market: The market before the buy.
        key: The mat.
        units: Units to buy.

    Returns:
        (the highest unit price paid, total copper).
    """
    if key in market.vendor:
        return market.vendor[key], math.ceil(market.vendor[key] * units)
    top, need, cost = 0, units, 0.0
    for price, have in sorted(market.books.get(key, ())):
        if need <= 0:
            break
        take = min(need, have)
        top, need, cost = price, need - take, cost + price * take
    return top, math.ceil(cost)


def buy_source(market: craft.Market, key: int) -> str:
    """Where a chain buys a mat, as buy_terms prices it: a vendor that sells it, else the AH (D41).

    Args:
        market: The market before the buy.
        key: The mat.

    Returns:
        "vendor" or "ah".
    """
    return "vendor" if key in market.vendor else "ah"


def chain_actions(recipe: craft.Recipe, option: craft.CraftOption, world: CraftWorld, ledger: dict, now_ms: int,
                  s: PlanSettings, value: OptionValue | None = None, chain: str | None = None) -> list[PlanAction]:
    """One planned craft as its linked steps, all under one chain id (SPEC §3.4C.3, C7, C22, D22).

    Mat buys, intermediate crafts and mail come first, a minute apart from now; the craft
    carries the chain's expected profit; the post follows at the product's chosen window
    and carries its own net against the mats' cost. The crafter is option.crafter, the one craft.gather picked in
    _option (the holder of most of the owned mats it uses, C19, C24); mats are bought by the final crafter,
    and each owned mat another character holds is a mail action from that character to the
    crafter, a minute before the craft (C22).

    Args:
        recipe: The recipe.
        option: Its planned craft option (crafts > 0).
        world: Recipes, market, products and who holds which owned mats.
        ledger: The capacity ledger; read only here.
        now_ms: Now.
        s: Settings.
        value: best_sale's value, as the option was valued with.
        chain: The chain id; "craft:<spell>" by default.

    Returns:
        The steps in time order; the ledger is not changed.
    """
    chain = chain or f"craft:{recipe.spell}"
    if craft.uses_per_plan(recipe.cooldown_s) is not None:
        world = replace(world, timing={})          # a cooldown's next use never waits (SPEC §3.4F.10, CD43)
    _, mail = craft.gather(option.owned_used, world.held, (option.crafter,))
    f = world.products[recipe.product]
    opts = post_options(f, now_ms, s)
    units = units_made(option.crafts, recipe)
    i, expected, p = best_sale(f, opts, ledger, units, s, value)
    profit = sum(option.profits)
    kind = "full" if sized_by_buyers(f, s) else "expected"
    out, at, saving = [], now_ms, None
    for buyer, key, mat_units in intermediate_buys(option):
        buys, saved = _buys(world, buyer, key, mat_units, at, chain, now_ms)
        out, saving = out + buys, _add(saving, saved)
        at += STEP_MS
    for step in craft.steps(option, recipe):
        if step[0] == "buy":
            buys, saved = _buys(world, option.crafter, step[1], step[2], at, chain, now_ms)
            out, saving = out + buys, _add(saving, saved)
        elif step[0] == "mail":
            out.append(_step("mail", step[2], step[1], made_units(option, step[1]), at, chain, to_char=step[3]))
        elif step[3] != recipe.product:
            out.append(_step("craft", step[2], step[3], made_units(option, step[3]), at, chain))
        else:
            for key, sends in sorted(mail.items()):                                     # C22
                out += [_step("mail", sender, key, sent, at, chain, to_char=option.crafter) for sender, sent in sends]
            at += STEP_MS if mail else 0
            out.append(PlanAction("craft", option.crafter, recipe.product, option.crafts, None, at, None, None, None,
                                  None, expected, profit, chain=chain, paid=expected - profit,
                                  net_target=None if saving is None else profit + saving, value_kind=kind))
        at += STEP_MS
    o = opts[i]
    start, end, best = o.window if o.window else (None, None, None)
    out.append(PlanAction("post", option.crafter, recipe.product, units, o.price, max(o.at_ms, at), start, end, best,
                          p, expected, profit, o.duration_h, chain, paid=expected - profit, value_kind=kind))
    return out


def made_units(option: craft.CraftOption, key: int) -> int:
    """Whole units of an intermediate a chain crafts: what your stock and the AH don't cover (C26).

    Args:
        option: The planned craft option.
        key: The intermediate.

    Returns:
        Its crafted units, rounded up.
    """
    return math.ceil(option.crafted[key].units - 1e-9)


def _buy(market: craft.Market, buyer: str, key: int, units: float, at_ms: int, chain: str) -> PlanAction:
    """A chain's mat buy, priced and sourced as buy_terms and buy_source say (D41).

    Args:
        market: The market before the buy.
        buyer: Who buys.
        key: The mat.
        units: Units to buy (rounded up to whole units).
        at_ms: When, UTC ms.
        chain: The chain id.

    Returns:
        The buy; it carries no net (D22).
    """
    price, _ = buy_terms(market, key, units)
    return PlanAction("buy", buyer, key, math.ceil(units - 1e-9), price, at_ms, None, None, None, None, 0.0, 0.0,
                      chain=chain, source=buy_source(market, key))


def _buys(world: CraftWorld, buyer: str, key: int, units: float, at_ms: int, chain: str, now_ms: int
          ) -> tuple[list[PlanAction], float | None]:
    """A chain's mat buy as the cheap rule times it: one buy, or the cheap units now and the rest (SPEC §3.4B; TB7-TB12).

    A vendor mat, a mat without timing facts, or one whose units are all at or under its med7 is one buy, as _buy makes
    it. Otherwise the units at or under med7 are one buy, priced as _buy prices them, and the rest is a second buy at the
    price of walking today's book for every unit, carrying the target, "w" (it waits) or "g" (gave up) and the evidence.
    The chain's gold and units are as one buy of all of them: timing marks buys and changes no number (PI26).

    Args:
        world: The craft world: the market before the buy and each mat's timing.
        buyer: Who buys.
        key: The mat.
        units: Units to buy (rounded up to whole units).
        at_ms: When, UTC ms.
        chain: The chain id.
        now_ms: Now, UTC ms (the 72 h give-up).

    Returns:
        (the buys, the saving if the waiting units are bought at the target: today's cost of the rest less rest x
        target, float copper; None when nothing waits).
    """
    timing = world.timing.get(key)
    if timing is None or key in world.market.vendor:
        return [_buy(world.market, buyer, key, units, at_ms, chain)], None
    need = math.ceil(units - 1e-9)
    levels = sorted(world.market.books.get(key, ()))
    advice = buy_timing.advise(levels, need, timing.med7, timing.facts, timing.cheapest, now_ms)
    if advice.rest_units == 0:
        return [_buy(world.market, buyer, key, units, at_ms, chain)], None
    top, cost_all = buy_terms(world.market, key, need)
    rest = replace(_buy(world.market, buyer, key, need, at_ms, chain), qty=advice.rest_units, price=top,
                   limit_price=advice.target, buy_timing="w" if advice.rest == buy_timing.WAIT else "g",
                   cheap_times=timing.facts.times7, cheap_wait_h=timing.facts.wait_h)
    cheap = [_buy(world.market, buyer, key, advice.cheap_units, at_ms, chain)] if advice.cheap_units else []
    if advice.rest != buy_timing.WAIT:
        return cheap + [rest], None
    cost_cheap = buy_terms(world.market, key, advice.cheap_units)[1] if advice.cheap_units else 0
    return cheap + [rest], cost_all - cost_cheap - advice.rest_units * advice.target


def _add(total: float | None, part: float | None) -> float | None:
    """Sum two optional savings, None only when both are (TB14).

    Args:
        total: The chain's saving so far, float copper, or None.
        part: One buy's saving, or None.

    Returns:
        Their sum, treating None as nothing; None when both are None.
    """
    return total if part is None else (total or 0.0) + part


@dataclass(frozen=True)
class StockUse:
    """One further use of a cooldown recipe whose AH mats are bought now, while cheap (SPEC §3.4F.10, TB3)."""

    buys: tuple[tuple[int, int, int, int], ...]          # (mat, units, cost copper, highest unit price), by recipe order

    @property
    def gold(self) -> int:
        """What the use's buys cost.

        Returns:
            Copper.
        """
        return sum(cost for _, _, cost, _ in self.buys)


@dataclass(frozen=True)
class Stock:
    """A cooldown recipe's mats for its next uses: what is bought now and what you hold is kept (SPEC §3.4F.10)."""

    uses: tuple[StockUse, ...] = ()                       # the further uses that buy, in order
    kept: Mapping[tuple[str, int], int] = field(default_factory=dict)   # (crafter, mat) -> held units kept for them
    today: Mapping[tuple[str, int], int] = field(default_factory=dict)  # (crafter, mat) -> held units today's crafts use


def stock_plan(recipe: craft.Recipe, option: craft.CraftOption, world: CraftWorld, use_value: float) -> Stock:
    """The mats a cooldown recipe stocks for its next uses, up to STOCK_USES in all (SPEC §3.4F.10, CD44-CD49).

    Each further use, in order, first takes the crafter's held mats the plan's crafts left, then prices what is missing
    at today's prices (a vendor mat at the vendor, never stocked; an AH mat walking the book the crafts left). A use
    that does not pay (use_value against its mats, held ones at hold value) or can't be sourced ends the stock. The
    held units of each paying use, and the crafter's own units today's crafts use, are kept: never offered for sale
    (decision 15), since a sale would outrank a craft that also buys a mat. Its AH mats are bought now only
    while every one of them is cheap: a known median, the cheapest ask now at or under it, and the units listed at or
    under it; the first use that is not cheap stops the buying, while later paying uses still keep held mats.

    Args:
        recipe: The recipe.
        option: Its planned craft option, before any stock (crafts > 0 for any stock).
        world: The craft world before the option: market, held mats and each mat's timing.
        use_value: What one use's output is worth, float copper (product_value of one craft).

    Returns:
        The Stock; empty without a cooldown, for one that allows STOCK_USES or more uses a plan, or without a craft.
    """
    uses = craft.uses_per_plan(recipe.cooldown_s)
    if uses is None or uses >= buy_timing.STOCK_USES or option.crafts == 0:
        return Stock()
    mail = craft.gather(option.owned_used, world.held, (option.crafter,))[1]
    held = chain_held(world.held, option, mail)
    market = consume(world.market, option, intermediate_buys(option))
    kept: dict[tuple[str, int], int] = {}
    out, buying = [], True
    for _ in range(buy_timing.STOCK_USES - option.crafts):
        use = _next_use(recipe, option.crafter, held, kept, market, world.timing)
        if use is None or use_value - use[2] <= 0:
            break
        taken, buys, _, cheap = use
        for mat, units in taken.items():
            kept[(option.crafter, mat)] = kept.get((option.crafter, mat), 0) + units
        if buys and buying and cheap:
            out.append(StockUse(tuple(buys)))
            market = _after_buys(market, buys)
        elif buys:
            buying = False
    today = {(option.crafter, mat): min(int(units), int(world.held.get((option.crafter, mat), 0.0)))
             for mat, units in sorted(option.owned_used.items())}
    return Stock(tuple(out), kept, {k: n for k, n in today.items() if n > 0})


def _next_use(recipe: craft.Recipe, crafter: str, held: Mapping[tuple[str, int], float],
              kept: Mapping[tuple[str, int], int], market: craft.Market, timing: Mapping[int, buy_timing.MatTiming]
              ) -> tuple[dict[int, int], list[tuple[int, int, int, int]], float, bool] | None:
    """One further use's mats: held first, then the vendor or the AH at today's prices (stock_plan).

    Args:
        recipe: The recipe.
        crafter: Who crafts it.
        held: (character, key) -> units held after the plan's crafts.
        kept: (crafter, mat) -> units already kept for earlier further uses.
        market: The market after the crafts and the earlier stock buys.
        timing: Mat -> its median and cheap facts.

    Returns:
        (mat -> held units taken, the AH buys (mat, units, cost copper, highest unit price), the use's mat cost float
        copper with held units at hold value, True when every AH buy is cheap); None when the book lacks a mat.
    """
    taken, buys, cost, cheap = {}, [], 0.0, True
    for mat, count in recipe.reagents:
        take = max(0, min(count, int(held.get((crafter, mat), 0.0)) - kept.get((crafter, mat), 0)))
        need = count - take
        taken[mat] = take
        cost += take * market.hold_value.get(mat, 0.0)
        if need and mat in market.vendor:
            cost += need * market.vendor[mat]                                 # bought when crafted: never stocked
        elif need:
            if sum(units for _, units in market.books.get(mat, ())) < need:
                return None
            top, paid = buy_terms(market, mat, need)
            t = timing.get(mat)
            cheap = cheap and t is not None and t.med7 is not None and t.cheapest is not None \
                and t.cheapest <= t.med7 and top <= t.med7
            buys.append((mat, need, paid, top))
            cost += paid
    return {m: n for m, n in taken.items() if n}, buys, cost, cheap


def _after_buys(market: craft.Market, buys: Sequence[tuple[int, int, int, int]]) -> craft.Market:
    """The market after some AH buys, each taken from the cheapest listings.

    Args:
        market: Before.
        buys: (mat, units, cost, highest price).

    Returns:
        A new Market with those units gone from the books.
    """
    books = dict(market.books)
    for mat, units, _, _ in buys:
        need, left = float(units), []
        for price, have in sorted(books.get(mat, ())):
            take = min(need, have)
            need -= take
            if have - take > 0:
                left.append((price, have - take))
        books[mat] = left
    return replace(market, books=books)


def stock_actions(uses: Sequence[StockUse], crafter: str, at_ms: int, chain: str) -> list[PlanAction]:
    """The funded stock uses as one buy per mat, each saying how many uses it is for (SPEC §3.4F.10, CD44).

    Args:
        uses: The funded further uses, in order.
        crafter: Who buys (the cooldown's crafter).
        at_ms: When, UTC ms (now).
        chain: The cooldown craft's chain id: the lines sit under its row.

    Returns:
        Buys by mat key: units summed, the highest unit price, no profit, stock_uses = the uses that buy the mat.
    """
    per: dict[int, list[int]] = {}
    for use in uses:
        for mat, units, _, top in use.buys:
            row = per.setdefault(mat, [0, 0, 0])
            row[0], row[1], row[2] = row[0] + units, max(row[1], top), row[2] + 1
    return [PlanAction("buy", crafter, mat, units, top, at_ms, None, None, None, None, 0.0, 0.0, chain=chain,
                       source="ah", stock_uses=n) for mat, (units, top, n) in sorted(per.items())]


def _step(kind: str, char_id: str, key: int, qty: int, at_ms: int, chain: str, to_char: str | None = None) -> PlanAction:
    """A chain step with no money: an intermediate craft or a mail (D22).

    Args:
        kind: "craft" or "mail".
        char_id: Who acts (a mail: the sender).
        key: The item made or mailed.
        qty: Units.
        at_ms: When, UTC ms.
        chain: The chain id.
        to_char: A mail's recipient; None otherwise.

    Returns:
        The step; it carries no net.
    """
    return PlanAction(kind, char_id, key, qty, None, at_ms, None, None, None, None, 0.0, 0.0, chain=chain, to_char=to_char)


def craft_option_for(recipe: craft.Recipe, world: CraftWorld, now_ms: int, s: PlanSettings,
                     max_depth: int = craft.MAX_CRAFT_DEPTH, value: OptionValue | None = None,
                     max_crafts: int = craft.MAX_CRAFTS, crafter: str | None = None) -> craft.CraftOption:
    """A recipe's craft option: its count, sources and profit, crafted by the character gather picks (C19, C22).

    The crafter is the one craft.gather picks for the owned mats the crafts use (the holder of most of them,
    ties to the first who knows the recipe). Gold is not limited here: the portfolio funds the crafts it can
    afford one batch at a time (SPEC §3.4D.3-D.4, C24).

    Args:
        recipe: The recipe (it has crafters).
        world: Recipes, market (owned mats at hold value), products and who holds which owned mats.
        now_ms: Now.
        s: Settings.
        max_depth: Config max_craft_depth; 1 leaves crafted intermediates out (the bought route, PF4).
        value: best_sale's value (the timing premium).
        max_crafts: The most crafts (the funded batches).
        crafter: The crafter to use; None lets gather pick.

    Returns:
        The option, its crafter set; crafts = 0 when nothing pays.
    """
    f = world.products[recipe.product]
    worth = product_value(f, recipe, post_options(f, now_ms, s), {}, s, value)
    made = craft.craft_option(recipe, world.market, world.by_product, worth, max_depth=max_depth,
                              max_crafts=max_crafts)
    chosen = crafter or craft.gather(made.owned_used, world.held, recipe.crafters)[0]
    return replace(made, crafter=chosen)
