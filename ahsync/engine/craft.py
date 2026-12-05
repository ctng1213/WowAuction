"""Crafting options: mat sourcing, crafting chains and how many crafts pay (SPEC §3.4B).

Each reagent unit comes from its cheapest source: owned stock (at its hold value),
the vendor, the AH (walking the book from the cheapest listing up), or crafted by
one of your characters (its own sourced cost; chains up to max_craft_depth, never
feeding itself). Owned stock is used first at an equal cost. A crafted unit's mats
come from the same stock and book as everything else, one unit at a time, so stock
that covers one intermediate is used once (C25).

`walk_book` and `fill` are ported to addon/AHProfit/Engine/Craft.lua (the addon
re-checks craft costs live); the rest runs in AHSync only.
"""
from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace

KINDS = ("owned", "vendor", "ah", "crafted")      # tie order at an equal unit cost
MAX_CRAFT_DEPTH = 3
MAX_CRAFTS = 100        # backstop; product_net's falling chance to sell normally stops crafts first
PLAY_SESSION_S = 2 * 3600   # SPEC §3.4F.10: one play session's use of a short cooldown (the user, 2026-12-01)


@dataclass(frozen=True)
class Fill:
    """How one reagent's need was met (the result of `fill`)."""

    cost: float                       # opportunity cost: owned at hold value, the rest at its price
    gold: float                       # copper actually spent (vendor, AH, and crafted mats bought)
    used: dict[str, float]            # units per source kind
    book_taken: tuple[float, ...]     # units taken from each book level, in book order
    short: float                      # units no source could provide
    made: Made | None = None          # Pool.take only: what its crafted units used (not in the Lua port)


def walk_book(book: Sequence[tuple[int, float]], qty: float) -> int | None:
    """Cost of buying qty units from the AH, cheapest listing first (SPEC §3.4 reagent cost).

    Args:
        book: (unit price copper, units) levels, any order.
        qty: Units to buy.

    Returns:
        Total copper, or None when the book doesn't hold enough units.
    """
    total, need = 0, qty
    for price, units in sorted(book):
        take = min(need, units)
        total += price * take
        need -= take
        if need <= 0:
            return total
    return None if need > 0 else total


def fill(need: float, owned: float, hold_value: float, vendor_price: int | None,
         book: Sequence[tuple[int, float]], crafted_cost: float | None = None,
         crafted_gold: float = 0.0) -> Fill:
    """Meet one reagent's need from its cheapest sources (SPEC §3.4B mat sourcing).

    Args:
        need: Units needed.
        owned: Units you own and may use.
        hold_value: Opportunity cost of an owned unit (SPEC §3.4 hold value), float copper.
        vendor_price: Vendor buy price per unit, or None when no vendor sells it.
        book: AH (unit price, units) levels, in book order.
        crafted_cost: Cost per unit when crafted by you, or None when it can't be.
        crafted_gold: Copper spent per crafted unit (its bought mats).

    Returns:
        The Fill. Offers are taken by unit cost, ties in KINDS order (owned first),
        then book order.
    """
    offers = [(hold_value, 0, -1, owned)]
    if vendor_price is not None:
        offers.append((float(vendor_price), 1, -1, math.inf))
    offers += [(float(price), 2, i, units) for i, (price, units) in enumerate(book)]
    if crafted_cost is not None:
        offers.append((crafted_cost, 3, -1, math.inf))
    used = {kind: 0.0 for kind in KINDS}
    taken = [0.0] * len(book)
    cost = gold = 0.0
    left = need
    for unit_cost, rank, index, units in sorted(offers):
        if left <= 0:
            break
        take = min(left, units)
        if take <= 0:
            continue
        kind = KINDS[rank]
        used[kind] += take
        cost += unit_cost * take
        gold += 0.0 if kind == "owned" else (crafted_gold if kind == "crafted" else unit_cost) * take
        if index >= 0:
            taken[index] += take
        left -= take
    return Fill(cost, gold, used, tuple(taken), max(0.0, left))


@dataclass(frozen=True)
class Recipe:
    """A recipe someone on the account knows (SPEC §2.2.1 recipes, known recipes)."""

    spell: int
    product: int | None                    # product item key; None for enchants
    yield_min: int
    yield_max: int
    reagents: tuple[tuple[int, int], ...]  # (key, count) per craft
    crafters: tuple[str, ...]              # characters who know it, sorted
    cooldown_s: int | None = None          # None = unknown (no limit applied); 0 = none
    cooldown_group: str | None = None      # the catalog's shared cooldown, e.g. "transmute"; None = its own

    @property
    def avg_yield(self) -> float:
        """Average units made per craft.

        Returns:
            (yield_min + yield_max) ÷ 2.
        """
        return (self.yield_min + self.yield_max) / 2


@dataclass(frozen=True)
class Market:
    """Where reagents can come from right now."""

    books: Mapping[int, Sequence[tuple[int, float]]]     # key -> AH (price, units) of other sellers
    vendor: Mapping[int, int]                            # key -> vendor buy price, vendor-sold reagents only
    owned: Mapping[int, float]                           # key -> units you own (all characters)
    hold_value: Mapping[int, float]                      # key -> opportunity cost per owned unit


def vendor_first(market: Market) -> Market:
    """The market with vendor-sold reagents bought from the vendor only (SPEC §3.4 vendor-sold items, R22).

    The AH is no source for an item a vendor sells in unlimited supply, even when a listing is
    cheaper, and an owned unit is worth no more than buying another from the vendor.

    Args:
        market: Books, vendor prices, stock and hold values.

    Returns:
        A copy without books for vendor-sold keys and with their hold values capped at the vendor price.
    """
    books = {k: v for k, v in market.books.items() if k not in market.vendor}
    hold = {k: min(v, market.vendor[k]) if k in market.vendor else v for k, v in market.hold_value.items()}
    return Market(books, market.vendor, market.owned, hold)


@dataclass(frozen=True)
class Crafted:
    """An intermediate you craft for an option, and what its units cost (SPEC §3.4B crafting chains)."""

    cost: float                  # per unit: its own mats' opportunity cost
    gold: float                  # copper spent per unit
    crafter: str                 # who makes it
    spell: int
    raw: frozenset[str]          # source kinds of its own raw mats ("owned", "vendor", "ah")
    units: float = 0.0           # units crafted, all crafts of the option together
    depth: int = 2               # 2 goes into the final recipe, 3 into a depth-2 intermediate
    feeds: int | None = None     # the intermediate it goes into; None for the final recipe


def merge_crafted(a: Crafted | None, b: Crafted) -> Crafted:
    """Two batches of one intermediate as one: units add up, cost and gold per unit are their weighted mean.

    Args:
        a: The batches so far, or None.
        b: More units of the same intermediate.

    Returns:
        b when a is None; else a with b's units added and the source kinds of both.
    """
    if a is None:
        return b
    units = a.units + b.units                     # > 0: a batch is only recorded when units were crafted
    cost = (a.cost * a.units + b.cost * b.units) / units
    gold = (a.gold * a.units + b.gold * b.units) / units
    return replace(a, cost=cost, gold=gold, raw=a.raw | b.raw, units=units)


@dataclass
class Made:
    """What crafting intermediates for one reagent used, every level of the chain flattened (C25)."""

    items: dict[int, Crafted] = field(default_factory=dict)              # intermediate key -> its crafts
    owned: dict[tuple[str, int], float] = field(default_factory=dict)    # (its crafter, raw mat) -> owned units
    ah: dict[tuple[str, int], float] = field(default_factory=dict)       # (its crafter, raw mat) -> AH units
    vendor: dict[tuple[str, int], float] = field(default_factory=dict)   # (its crafter, raw mat) -> vendor units

    def add(self, other: Made, feeds: int | None = None) -> None:
        """Add another Made's use to this one, in place.

        Args:
            other: What more crafts used.
            feeds: The intermediate other's direct crafts go into; None keeps their own `feeds`.
        """
        for key, item in other.items.items():
            item = replace(item, feeds=feeds) if feeds is not None and item.feeds is None else item
            self.items[key] = merge_crafted(self.items.get(key), item)
        for mine, theirs in ((self.owned, other.owned), (self.ah, other.ah), (self.vendor, other.vendor)):
            for k, units in theirs.items():
                mine[k] = mine.get(k, 0.0) + units


@dataclass(frozen=True)
class CraftStep:
    """What one craft of an option used: a Craft batch's gold and claims (SPEC §3.4D.3)."""

    gold: float                                           # copper spent on its mats (vendor, AH, crafted mats bought)
    owned: tuple[tuple[int, float], ...] = ()             # (key, owned units used), by key
    ah: tuple[tuple[int, float], ...] = ()                # (key, units bought on the AH), by key
    crafted: tuple[tuple[int, float], ...] = ()           # (key, intermediate units crafted by you), by key
    inner_owned: tuple[tuple[tuple[str, int], float], ...] = ()   # ((crafter, raw mat), owned units) its intermediates use
    inner_ah: tuple[tuple[int, float], ...] = ()          # (raw mat, AH units) its intermediates use, by key


@dataclass
class CraftOption:
    """One recipe's crafting option for the Craft tab and the plan (SPEC §3.4B)."""

    spell: int
    crafter: str
    crafts: int = 0
    mat_gold: float = 0.0                                 # copper to buy the missing mats, all crafts
    owned_used: dict[int, float] = field(default_factory=dict)
    bought: dict[int, float] = field(default_factory=dict)
    from_vendor: dict[int, float] = field(default_factory=dict)   # the part of `bought` from a vendor
    spent: dict[int, float] = field(default_factory=dict)         # copper spent per mat, all crafts
    crafted: dict[int, Crafted] = field(default_factory=dict)     # every intermediate you craft, any depth
    inner_owned: dict[tuple[str, int], float] = field(default_factory=dict)   # (crafter, raw mat) -> owned units
    inner_bought: dict[tuple[str, int], float] = field(default_factory=dict)  # (crafter, raw mat) -> AH + vendor units
    profits: list[float] = field(default_factory=list)    # marginal profit of each craft
    steps: list[CraftStep] = field(default_factory=list)  # what each craft used, in order (the portfolio's batches)
    missing: tuple[tuple[int, float], ...] = ()           # (key, units short) when not craftable

    @property
    def profit(self) -> float:
        """Total expected profit of all crafts.

        Returns:
            Sum of the marginal profits, float copper.
        """
        return sum(self.profits)

    @property
    def source(self) -> str:
        """The row's Source label (SPEC §3.4B).

        Returns:
            "Owned", "AH", "Vendor" or "Mixed" (more than one of them), plus " + crafted" when a reagent
            is made by you (C17, C18).
        """
        raw = set()
        if self.owned_used:
            raw.add("owned")
        if any(units > self.from_vendor.get(key, 0.0) for key, units in self.bought.items()):
            raw.add("ah")
        if self.from_vendor:
            raw.add("vendor")
        for item in self.crafted.values():
            raw |= {"owned" if k == "owned" else "ah" for k in item.raw}
        base = "Mixed" if len(raw) > 1 else {"owned": "Owned", "vendor": "Vendor"}.get(next(iter(raw), "ah"), "AH")
        return base + (" + crafted" if self.crafted else "")


def _clamp(units: float) -> float:
    """Units left after a take, with float dust from fractional crafts dropped.

    Args:
        units: Units left.

    Returns:
        units, or 0.0 when below 1e-9.
    """
    return units if units >= 1e-9 else 0.0


class _Tally:
    """One Pool.take's running totals, over its plain fills and its crafted units."""

    def __init__(self, levels: int) -> None:
        """Start empty.

        Args:
            levels: Book levels of the reagent.
        """
        self.cost = self.gold = 0.0
        self.used = {kind: 0.0 for kind in KINDS}
        self.taken = [0.0] * levels
        self.made = Made()

    def plain(self, f: Fill) -> None:
        """Add a fill without crafted units.

        Args:
            f: The fill.
        """
        self.cost += f.cost
        self.gold += f.gold
        for kind, units in f.used.items():
            self.used[kind] += units
        self.taken = [a + b for a, b in zip(self.taken, f.book_taken)]

    def fill(self) -> Fill:
        """The take's result.

        Returns:
            A Fill with nothing short; `made` set when units were crafted.
        """
        return Fill(self.cost, self.gold, self.used, tuple(self.taken), 0.0, self.made if self.made.items else None)


class Pool:
    """Stateful reagent sources while crafts are added one by one.

    A pool and the pools of the intermediates it crafts share one stock and one book, with an undo log, so
    an intermediate's mats are gone for every other use (C25). They also share the recipe each intermediate
    is made with: the first one chosen makes all its units, so the chain names one crafter for them.
    """

    def __init__(self, market: Market, by_product: Mapping[int, Sequence[Recipe]], depth: int,
                 visiting: frozenset[int], max_depth: int, shared: tuple | None = None) -> None:
        """Create a pool over the market.

        Args:
            market: Current sources.
            by_product: product key -> recipes that make it (for crafted reagents).
            depth: Crafting depth of the recipe this pool feeds (1 = the final product).
            visiting: Product keys already on this chain (loops are not followed).
            max_depth: max_craft_depth.
            shared: (owned left, book left, undo log, recipe per intermediate) of the parent pool; None starts
                from the market.
        """
        self.market, self.by_product = market, by_product
        self.depth, self.visiting, self.max_depth = depth, visiting, max_depth
        if shared is None:
            shared = (dict(market.owned), {k: [list(level) for level in levels] for k, levels in market.books.items()},
                      [], {})
        self.owned_left, self.book_left, self.log, self.pinned = shared

    def snapshot(self) -> int:
        """Mark the consumable state, to undo a craft that doesn't pay.

        Returns:
            The undo log's length.
        """
        return len(self.log)

    def restore(self, mark: int) -> None:
        """Undo everything taken since a snapshot.

        Args:
            mark: From snapshot().
        """
        while len(self.log) > mark:
            entry = self.log.pop()
            if entry[0] == "owned":
                self.owned_left[entry[1]] = entry[2]
            elif entry[0] == "pin":
                del self.pinned[entry[1]]
            else:
                self.book_left[entry[1]][entry[2]][1] = entry[3]

    def _use(self, key: int, f: Fill) -> None:
        """Consume a plain fill's owned units and book units, logging them.

        Args:
            key: The reagent.
            f: Its fill (no crafted units).
        """
        if f.used["owned"]:
            self.log.append(("owned", key, self.owned_left.get(key, 0.0)))
            self.owned_left[key] = _clamp(self.owned_left.get(key, 0.0) - f.used["owned"])
        for i, (level, units) in enumerate(zip(self.book_left.get(key, []), f.book_taken)):
            if units:
                self.log.append(("book", key, i, level[1]))
                level[1] = _clamp(level[1] - units)

    def _fill(self, key: int, qty: float, crafted: tuple[Recipe, float, float] | None) -> Fill:
        """fill() over what is left of a reagent's sources, without consuming them.

        Args:
            key: The reagent.
            qty: Units needed.
            crafted: (recipe, cost per unit, gold per unit) of crafting the next unit, or None.

        Returns:
            The Fill.
        """
        book = [(price, units) for price, units in self.book_left.get(key, [])]
        return fill(qty, self.owned_left.get(key, 0.0), self.market.hold_value.get(key, 0.0),
                    self.market.vendor.get(key), book, crafted[1] if crafted else None, crafted[2] if crafted else 0.0)

    def _make(self, recipe: Recipe, key: int, units: float) -> tuple[float, float, Made] | None:
        """Craft units of an intermediate from this pool's sources, consuming them.

        Args:
            recipe: A recipe that makes it.
            key: The intermediate.
            units: Units to make (units ÷ average yield crafts).

        Returns:
            (opportunity cost, copper spent, what it used), or None when a mat can't be sourced (the caller
            restores the pool then).
        """
        child = Pool(self.market, self.by_product, self.depth + 1, self.visiting | {key}, self.max_depth,
                     (self.owned_left, self.book_left, self.log, self.pinned))
        crafter, crafts = recipe.crafters[0], units / recipe.avg_yield
        made, cost, gold, raw = Made(), 0.0, 0.0, set()
        for reagent, count in recipe.reagents:
            f = child.take(reagent, count * crafts)
            if f.short > 0:
                return None
            cost, gold = cost + f.cost, gold + f.gold
            for kind, into in (("owned", made.owned), ("ah", made.ah), ("vendor", made.vendor)):
                if f.used[kind] > 0:
                    raw.add(kind)
                    into[(crafter, reagent)] = into.get((crafter, reagent), 0.0) + f.used[kind]
            if f.made:
                made.add(f.made, feeds=key)
        made.items[key] = Crafted(cost / units, gold / units, crafter, recipe.spell, frozenset(raw), units, self.depth + 1)
        return cost, gold, made

    def _cheapest(self, key: int, units: float) -> tuple[Recipe, float, float] | None:
        """The cheapest recipe to craft the next units of an intermediate, priced from what is left now.

        Args:
            key: The intermediate.
            units: Units to price (at most 1).

        Returns:
            (recipe, cost per unit, gold per unit), ties to the lower spell id, only the pinned recipe once one
            is; None beyond max_craft_depth, on a loop, or when no known recipe makes it or its mats can't be
            sourced. Nothing is consumed.
        """
        if self.depth >= self.max_depth or key in self.visiting:
            return None
        best = None
        recipes = [self.pinned[key]] if key in self.pinned else sorted(self.by_product.get(key, ()), key=lambda r: r.spell)
        for recipe in recipes:
            if not recipe.crafters:
                continue
            mark = self.snapshot()
            made = self._make(recipe, key, units)
            self.restore(mark)
            if made is not None and (best is None or made[0] / units < best[1]):
                best = (recipe, made[0] / units, made[1] / units)
        return best

    def _make_some(self, recipe: Recipe, key: int, units: float) -> tuple[float, tuple[float, float, Made] | None]:
        """Make crafted units of an intermediate: all of them together, else one, else none.

        Args:
            recipe: The recipe they were priced with.
            key: The intermediate.
            units: Units the fill chose to craft, > 0.

        Returns:
            (units made, _make's result); (0, None) when none could be made, with nothing consumed.
        """
        mark = self.snapshot()
        for unit in sorted({units, min(1.0, units)}, reverse=True):
            result = self._make(recipe, key, unit)
            if result is not None:
                return unit, result
            self.restore(mark)
        return 0.0, None

    def _pin(self, key: int, recipe: Recipe) -> None:
        """Make every later unit of an intermediate with this recipe, logged so a restore undoes it.

        Args:
            key: The intermediate.
            recipe: The recipe its first crafted unit used.
        """
        if key not in self.pinned:
            self.log.append(("pin", key))
            self.pinned[key] = recipe

    def take(self, key: int, qty: float) -> Fill:
        """Source qty units of a reagent and consume them from the pool (SPEC §3.4B mat sourcing).

        Owned, vendor and AH units are taken cheapest first as fill() does. Units crafted by you are priced
        from what is left now and made from this same pool, their mats consumed, so the next take's price
        rises as your stock of their mats runs out (C25). When making them fails (a mat their chain needs went
        to the plain units), the take falls back to owned, vendor and AH units only.

        Args:
            key: The reagent.
            qty: Units needed.

        Returns:
            The Fill, its `made` set when units were crafted (short > 0 when not all could be sourced;
            nothing is consumed then).
        """
        mark, tally, left, crafting = self.snapshot(), _Tally(len(self.book_left.get(key, []))), qty, True
        while left > 1e-9:
            crafted = self._cheapest(key, min(1.0, left)) if crafting else None
            f = self._fill(key, left, crafted)
            if f.short > 0:
                self.restore(mark)
                return f
            step = self.snapshot()
            plain = self._fill(key, left - f.used["crafted"], None) if f.used["crafted"] else f
            self._use(key, plain)
            unit, result = self._make_some(crafted[0], key, f.used["crafted"]) if f.used["crafted"] else (0.0, None)
            if f.used["crafted"] and result is None:       # the plain units took a mat its chain needs (a cycle)
                self.restore(step)
                crafting = False                           # again, from owned, vendor and AH units only
                continue
            tally.plain(plain)
            if result is None:
                break
            self._pin(key, crafted[0])
            cost, gold, made = result
            tally.cost, tally.gold = tally.cost + cost, tally.gold + gold
            tally.used["crafted"] += unit
            tally.made.add(made)
            left = f.used["crafted"] - unit
        return tally.fill()


def _record(option: CraftOption, key: int, f: Fill) -> None:
    """Add one reagent's fill to the option's owned / bought / crafted tallies.

    Args:
        option: The option being built.
        key: The reagent.
        f: Its fill for this craft.
    """
    if f.used["owned"]:
        option.owned_used[key] = option.owned_used.get(key, 0.0) + f.used["owned"]
    if f.used["ah"] or f.used["vendor"]:
        option.bought[key] = option.bought.get(key, 0.0) + f.used["ah"] + f.used["vendor"]
    if f.used["vendor"]:
        option.from_vendor[key] = option.from_vendor.get(key, 0.0) + f.used["vendor"]
    if f.gold:
        option.spent[key] = option.spent.get(key, 0.0) + f.gold
    if f.made:
        for item_key, item in f.made.items.items():
            option.crafted[item_key] = merge_crafted(option.crafted.get(item_key), item)
        for k, units in f.made.owned.items():
            option.inner_owned[k] = option.inner_owned.get(k, 0.0) + units
        for k, units in list(f.made.ah.items()) + list(f.made.vendor.items()):
            option.inner_bought[k] = option.inner_bought.get(k, 0.0) + units


def _step(gold: float, fills: Sequence[tuple[int, Fill]]) -> CraftStep:
    """What one craft used, as a CraftStep.

    Args:
        gold: Copper its mats cost.
        fills: (reagent, its fill) per reagent.

    Returns:
        The step; its intermediates' own mats as inner_owned and inner_ah (vendor units are no claim).
    """
    inner = Made()
    for _, f in fills:
        if f.made:
            inner.add(f.made)
    inner_ah: dict[int, float] = {}
    for (_, mat), units in inner.ah.items():
        inner_ah[mat] = inner_ah.get(mat, 0.0) + units
    return CraftStep(gold, tuple(sorted((k, f.used["owned"]) for k, f in fills if f.used["owned"])),
                     tuple(sorted((k, f.used["ah"]) for k, f in fills if f.used["ah"])),
                     tuple(sorted((k, f.used["crafted"]) for k, f in fills if f.used["crafted"])),
                     tuple(sorted(inner.owned.items())), tuple(sorted(inner_ah.items())))


def uses_per_plan(cooldown_s: int | None) -> int | None:
    """How many times one crafter may use a cooldown recipe in one plan (SPEC §3.4F.10, CD34).

    Args:
        cooldown_s: The recipe's cooldown, seconds; None (unknown) or 0 (none) for no cooldown.

    Returns:
        max(1, floor(PLAY_SESSION_S ÷ cooldown_s)): 1 for any cooldown of 2 h or more, 12 for 10 minutes;
        None without a cooldown (no cap).
    """
    if not cooldown_s:
        return None
    return max(1, PLAY_SESSION_S // cooldown_s)


def cooldown_key(recipe: Recipe) -> str:
    """The cooldown a recipe uses up: its catalog group, else its own spell (SPEC §3.4F.10, CD36).

    Args:
        recipe: The recipe.

    Returns:
        "transmute" for a grouped transmute; the spell id as text without a group ("18560").
    """
    return recipe.cooldown_group or str(recipe.spell)


def craft_option(recipe: Recipe, market: Market, by_product: Mapping[int, Sequence[Recipe]],
                 product_net: Callable[[int], float], budget: float | None = None,
                 max_depth: int = MAX_CRAFT_DEPTH, max_crafts: int = MAX_CRAFTS) -> CraftOption:
    """How many crafts of a recipe pay, and what they need (SPEC §3.4B).

    Crafts are added one at a time; each must still make a profit (AH mats get
    pricier as the book is walked, and the product's value per extra craft falls).

    Args:
        recipe: The recipe.
        market: Current sources.
        by_product: product key -> recipes, for crafted reagents.
        product_net: n -> total expected net (E_post, or DE EV) of n crafts' output, float copper.
        budget: Most copper to spend on mats, or None for no limit.
        max_depth: max_craft_depth.
        max_crafts: Hard cap on crafts (unlimited vendor mats with a flat product value would never stop).

    Returns:
        The option; crafts = 0 with `missing` set when one craft can't be sourced.
    """
    option = CraftOption(recipe.spell, recipe.crafters[0] if recipe.crafters else "")
    pool = Pool(market, by_product, 1, frozenset({recipe.product}) if recipe.product else frozenset(), max_depth)
    uses = uses_per_plan(recipe.cooldown_s)                            # SPEC §3.4F.10, CD34
    limit = max_crafts if uses is None else min(max_crafts, len(recipe.crafters) * uses)
    while option.crafts < limit:
        state = pool.snapshot()
        fills = [(key, pool.take(key, count)) for key, count in recipe.reagents]
        short = [(key, f.short) for key, f in fills if f.short > 0]
        gold = sum(f.gold for _, f in fills)
        marginal = product_net(option.crafts + 1) - product_net(option.crafts) - sum(f.cost for _, f in fills)
        if short or marginal <= 0 or (budget is not None and option.mat_gold + gold > budget):
            pool.restore(state)
            if short and option.crafts == 0:
                option.missing = tuple(short)
            break
        for key, f in fills:
            _record(option, key, f)
        option.steps.append(_step(gold, fills))
        option.mat_gold += gold
        option.profits.append(marginal)
        option.crafts += 1
    return option


def gather(need: Mapping[int, float], held: Mapping[tuple[str, int], float], crafters: Sequence[str]
           ) -> tuple[str, dict[int, tuple[tuple[str, int], ...]]]:
    """Who should craft, and the mail that brings your own mats to them (SPEC §3.4B, C19).

    Args:
        need: Item key -> owned units the crafts use (all characters together).
        held: (character id, item key) -> units that character holds, unbound and not kept.
        crafters: The characters who know the recipe, sorted.

    Returns:
        (the crafter who already holds the most of `need`, ties to the first; item key -> ((from character,
        units), ...) for the rest, the biggest holder first, ties by id); ("", {}) without crafters.
    """
    if not crafters:
        return "", {}
    def here(char_id: str) -> float:
        """Units of the need a character already holds.

        Args:
            char_id: Character id.

        Returns:
            Units, each mat counted up to its need.
        """
        return sum(min(units, held.get((char_id, key), 0.0)) for key, units in need.items())
    crafter = max(crafters, key=lambda c: (here(c), -crafters.index(c)))
    mail: dict[int, tuple[tuple[str, int], ...]] = {}
    for key, units in sorted(need.items()):
        left = math.ceil(units - min(units, held.get((crafter, key), 0.0)) - 1e-9)
        givers = sorted(((c, n) for (c, k), n in held.items() if k == key and c != crafter and n > 0),
                        key=lambda g: (-g[1], g[0]))
        sends = []
        for char_id, n in givers:
            if left <= 0:
                break
            sends.append((char_id, min(left, int(n))))
            left -= sends[-1][1]
        if sends:
            mail[key] = tuple(sends)
    return crafter, mail


def steps(option: CraftOption, recipe: Recipe) -> list[tuple]:
    """The chain of actions behind a craft option, in order (SPEC §3.4B crafting chains, §3.4C.3).

    Args:
        option: From craft_option.
        recipe: Its recipe.

    Returns:
        ("buy", key, units) for bought mats, ("craft", spell, crafter, key) for each
        crafted intermediate (deepest first), ("mail", key, from, to) when its crafter is not the
        crafter of what it goes into, then ("craft", spell, crafter, product) for the recipe itself.
    """
    out: list[tuple] = [("buy", key, units) for key, units in sorted(option.bought.items())]
    for key, made in sorted(option.crafted.items(), key=lambda kv: (-kv[1].depth, kv[0])):     # deepest first
        out.append(("craft", made.spell, made.crafter, key))
        to = option.crafter if made.feeds is None else option.crafted[made.feeds].crafter
        if made.crafter != to:
            out.append(("mail", key, made.crafter, to))
    out.append(("craft", recipe.spell, option.crafter, recipe.product))
    return out
