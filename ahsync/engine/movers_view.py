"""The Sudden movers page: both lists' rows, tags, phrases, counts and sort keys (SPEC §3.3.7, §3.5, §8.5).

Pure, in two steps, like the Cooldowns page. stage() runs at the full refresh and at every re-plan: it makes
both directions' rows (only those over the lowest gate), each row's cells, filter fields and sort keys, and
for each of the four gates the tiles, the switch and bar counts, the Source dropdown and the footer. render()
runs at each request with its now_ms: the freshness pill and the stale state. The page picks the gate's block
and hides rows for Kind, Source, State and the search (S2); it computes nothing.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta

from ahsync.engine.risers import (
    DAY_MS, DOWN, MOVER_BASELINE_DAYS, MOVER_MIN_BASELINE_DAYS, MOVER_SUSTAIN_DAYS, MOVER_THRESHOLD_PCT, UP, Mover)
from ahsync.engine.views import age_text, round_half_up

MOVERS_SCHEMA = 19                     # the summary schema that carries movers (BZ74)
GATES_GOLD = (50, 100, 250, 500)       # Min traded a day, gold; 50 is the default (decision 4)
MOVER_MIN_SOLD = 20                    # sold a day for a row to be shown at all (SPEC §3.5)
STALE_MS = 3 * 3_600_000               # the pill turns amber past this summary age (SPEC §3.5 States)
# The list is greyed only when a daily analysis was missed: one day plus 2 hours' grace since its analysis ran
# (the user, 2026-12-04; greying whenever yesterday was missing greyed it 9 hours a day before the 09:00 UTC run).
MISSED_RUN_MS = DAY_MS + 2 * 3_600_000
# Complete days of hourly prices before a direction can fire: 2 sustain + 7 baseline; a faller also needs
# 4 known days of the week before (SPEC §3.3.7).
NEED_DAYS = {UP: MOVER_SUSTAIN_DAYS + MOVER_BASELINE_DAYS,
             DOWN: MOVER_SUSTAIN_DAYS + MOVER_BASELINE_DAYS + MOVER_MIN_BASELINE_DAYS}
GATHERED = ("Herbalism", "Mining", "Skinning", "Fishing", "Monster")
CRAFTED = ("Alchemy", "Cooking", "Tailoring", "Leatherworking", "Blacksmithing", "Engineering", "Enchanting",
           "First Aid")
GATHERING_PROFESSIONS = frozenset({"Herbalism", "Mining", "Skinning", "Fishing"})
OTHER = "Other"
TAG_LABELS = {"Monster": "Mob drops"}
# What to do's phrase -> its id in the addon's row string (SPEC §3.5 The movers); the addon holds the words.
PHRASE_IDS = {"sell": "sell", "hold, don't add": "hold", "buy to hoard": "buy", "stash yours": "stash",
              "bouncing back": "bounce", "cheap to use, don't flip": "use", "buy the dip": "dip", "still low": "low"}
NOT_CARRIED = "This market's summary does not carry movers yet"
SPARK_W, SPARK_H = 120, 28             # the sparkline's viewBox, as the mockup draws it
EPOCH = date(1970, 1, 1)               # UTC day 0


@dataclass(frozen=True)
class Direction:
    """Everything that differs between the two lists."""

    name: str
    one: str
    noun: str
    tiles: tuple[tuple[str, str, str], ...]   # (label, state, note)
    empty: str


DIRECTIONS = {
    UP: Direction("Risers", "riser", "risers",
                  (("Rising", "rising", "still climbing"), ("Holding", "holding", "up, and steady"),
                   ("Fading", "fading", "back under +20%: sell")),
                  "No item has held a 20% rise for two days. That is the usual state of a quiet market."),
    DOWN: Direction("Fallers", "faller", "fallers",
                    (("Falling", "falling", "still dropping"), ("Holding", "holding", "down, and steady"),
                     ("Recovering", "recovering", "back above −20%")),
                    "No steady item has held a 20% drop for two days."),
}


@dataclass(frozen=True)
class MoverFacts:
    """One item as the page needs it: the summary's records and facts, and its Source tags."""

    key: int
    name: str
    quality: int
    commodity: bool                    # in Blizzard's commodities list; otherwise shown as gear
    sold_per_day: float | None         # units a day, last 7 days (SPEC §3.3.6)
    cur: int | None                    # the lowest buyout now, copper
    tags: tuple[str, ...]              # source_tags()
    movers: tuple[Mover, ...]


@dataclass(frozen=True)
class _Row:
    """A shown row before its cells: the item, one record, and its gold traded a day in copper."""

    facts: MoverFacts
    mover: Mover
    traded_copper: float


def source_tags(categories: Sequence[str], professions: Sequence[str]) -> tuple[str, ...]:
    """An item's Source tags, from facts only, never from its item class (SPEC §3.5 Source tags, D117).

    Args:
        categories: Its categories in the Gathering catalog (Fishing, Herbalism, Mining, Skinning, Monster).
        professions: The professions whose recipes in the `recipes` table make it.

    Returns:
        The gathered tags in GATHERED order, then the crafting professions (gathering ones excluded) in CRAFTED
        order and any other by name; ("Other",) when there is none.
    """
    crafted = {p for p in professions if p not in GATHERING_PROFESSIONS}
    tags = [c for c in GATHERED if c in categories] + [p for p in CRAFTED if p in crafted]
    tags += sorted(crafted - set(CRAFTED))
    return tuple(tags) or (OTHER,)


def advice(m: Mover, commodity: bool) -> tuple[str, str]:
    """What to do, one phrase (SPEC §3.5 What to do; RS22). A faller never says "sell".

    Args:
        m: The record.
        commodity: Whether the item is a commodity.

    Returns:
        (style class, phrase).
    """
    if m.direction == UP:
        if m.state == "fading" or m.held_days >= 12:
            return "sell", "sell"
        if m.supply_up:
            return "hold", "hold, don't add"
        return ("buy", "buy to hoard") if m.held_days >= 3 else ("stash", "stash yours")
    if m.state == "recovering":
        return "none", "bouncing back"
    if commodity:
        return "use", "cheap to use, don't flip"
    return ("dip", "buy the dip") if m.held_days <= 3 else ("none", "still low")


def money2(copper: int | None) -> str:
    """Money in its two leading parts, as the page's price cells show it ("29g 39s", "14s 66c", "5c").

    Args:
        copper: Integer copper, or None.

    Returns:
        The text; "—" for None.
    """
    if copper is None:
        return "—"
    gold, silver, cop = copper // 10000, copper // 100 % 100, copper % 100
    parts = [f"{gold:,}g"] * bool(gold) + [f"{silver}s"] * bool(silver or (gold and cop)) + [f"{cop}c"] * bool(cop)
    return " ".join(parts[:2]) or "0c"


def change_percent(m: Mover) -> int:
    """The move as a whole signed percent, half up, in integers (SPEC §3.3.7 the record's `change`).

    Args:
        m: The record (baseline above 0, E7).

    Returns:
        floor(level × 100 ÷ baseline + 0.5) − 100: +132 for 3405 against 1466, −28 for 211,848 against 293,998.
    """
    return (m.level * 200 + m.baseline) // (2 * m.baseline) - 100


def day_text(day: int, with_weekday: bool) -> str:
    """A UTC day number as the page names it.

    Args:
        day: floor(ms / 86,400,000).
        with_weekday: "Wed Dec 2" when true, "Dec 2" when false.

    Returns:
        The text.
    """
    t = EPOCH + timedelta(days=day)              # not time.gmtime: Windows refuses a time before 1970
    text = f"{t:%b} {t.day}"
    return f"{t:%a} {text}" if with_weekday else text


def spark(m: Mover) -> dict:
    """The 14-day sparkline's geometry (SPEC §3.5 Table): the baseline's height and the two polylines.

    Args:
        m: The record; its days oldest first, None for unknown.

    Returns:
        {"base": the dashed line's y, "before": points up to the first held day, "held": points of the held
        days}; each point "x,y" with one decimal, in a SPARK_W × SPARK_H box, higher prices nearer the top.
    """
    known = [p for p in m.days if p is not None]
    lo, hi = min([m.baseline, *known]), max([m.baseline, *known])
    last = len(m.days) - 1
    start = max(0, len(m.days) - m.held_days)

    def y(p: int) -> str:
        """The height of a price in the box.

        Args:
            p: A price, copper.

        Returns:
            y with one decimal, rounded half up on the tenth.
        """
        tenths = round_half_up((SPARK_H - 3) * 10 - (p - lo) * (SPARK_H - 6) * 10 / max(1, hi - lo))
        return f"{tenths // 10}.{tenths % 10}"

    def points(a: int, b: int) -> str:
        """The known days of a stretch as points.

        Args:
            a: The first day's index, oldest 0.
            b: The last day's index, inclusive.

        Returns:
            "x,y" pairs separated by spaces; unknown days left out.
        """
        return " ".join(f"{(t := round_half_up(i * SPARK_W * 10 / last)) // 10}.{t % 10},{y(p)}"
                        for i, p in enumerate(m.days) if a <= i <= b and p is not None)

    return {"base": y(m.baseline), "before": points(0, start), "held": points(start, last)}


def _cells(r: _Row, through_day: int) -> dict:
    """One table row's cells and filter fields (SPEC §3.5 Table; D115, D118).

    Args:
        r: The row.
        through_day: The newest complete day the records read (UTC day number).

    Returns:
        The row without its gates and sort keys.
    """
    f, m = r.facts, r.mover
    pct = change_percent(m)
    good = pct >= MOVER_THRESHOLD_PCT if m.direction == UP else pct <= -MOVER_THRESHOLD_PCT
    kind = "commodity" if f.commodity else "gear"
    cls, phrase = advice(m, f.commodity)
    return {
        "key": f.key, "name": f.name, "quality": f.quality, "new": m.held_days <= MOVER_SUSTAIN_DAYS,
        "tags": list(f.tags), "sub": " + ".join(TAG_LABELS.get(t, t) for t in f.tags) + f" · {kind}",
        "kind": "c" if f.commodity else "g", "state": m.state,
        "before": money2(m.baseline), "now": money2(f.cur), "day": money2(m.level),
        "change": f"{'+' if pct > 0 else '−' if pct < 0 else ''}{abs(pct)}%",
        "change_class": ("pos" if m.direction == UP else "neg") if good else "amber",
        "spark": spark(m), "held": f"{m.held_days} d",
        "since": f"since {day_text(through_day - m.held_days + 1, False)}", "extreme": money2(m.extreme),
        "sold": f"{round_half_up(f.sold_per_day or 0):,}", "traded": f"{round_half_up(r.traded_copper / 10000):,}g",
        "listed": "—" if m.units is None else f"{m.units:,}",
        "was": "" if m.units_before is None else f"was {m.units_before:,}", "supply_up": m.supply_up,
        "do": [cls, phrase],
    }


def addon_row(r: _Row, through_day: int) -> str:
    """One row as the addon's market file carries it (SPEC §3.5 The movers; RS25, EX28).

    Args:
        r: The row, over the lowest gate.
        through_day: The newest complete day the records read (UTC day number).

    Returns:
        "key;baseline;cur;level;change;extreme;held;firstDay;state;sold;traded;units;unitsBefore;supplyUp;kind;tags;do;
        gate": money in copper (cur empty when nothing is listed), change the signed whole percent, sold units and
        traded gold a day half up, units empty when unknown, tags joined by "/", do the phrase's id and gate the
        number of GATES_GOLD the row is shown at (1 to 4), so the addon compares no money.
    """
    f, m = r.facts, r.mover
    gate = sum(1 for g in GATES_GOLD if r.traded_copper >= g * 10000)
    fields = (f.key, m.baseline, f.cur, m.level, change_percent(m), m.extreme, m.held_days,
              through_day - m.held_days + 1, m.state, round_half_up(f.sold_per_day or 0),
              round_half_up(r.traded_copper / 10000), m.units, m.units_before, int(m.supply_up),
              "c" if f.commodity else "g", "/".join(f.tags), PHRASE_IDS[advice(m, f.commodity)[1]], gate)
    return ";".join("" if v is None else str(v) for v in fields)


def _shown(facts: Sequence[MoverFacts], direction: str) -> list[_Row]:
    """The rows of one direction over the lowest gate, in the default order (SPEC §3.5 Shown when, Table).

    Args:
        facts: Every item with its records.
        direction: UP or DOWN.

    Returns:
        Rows selling MOVER_MIN_SOLD a day or more and trading GATES_GOLD[0] gold a day or more, sorted by gold
        traded a day descending, then the larger move, then the key.
    """
    rows = []
    for f in facts:
        for m in f.movers:
            if m.direction != direction or f.sold_per_day is None or f.sold_per_day < MOVER_MIN_SOLD:
                continue
            traded = f.sold_per_day * m.baseline
            if traded >= GATES_GOLD[0] * 10000:
                rows.append(_Row(f, m, traded))
    return sorted(rows, key=lambda r: (-r.traded_copper, -abs(r.mover.level - r.mover.baseline) / r.mover.baseline,
                                       r.facts.key))


def _sort_keys(rows: Sequence[_Row]) -> list[dict]:
    """Each row's numeric sort keys for the sortable headers; the page sorts descending on the first click.

    Args:
        rows: The direction's rows in the default order.

    Returns:
        Per row {"gold", "change" (the move's size in basis points, so the biggest move of either sign comes
        first), "held", "sold", "name" (the reverse of its alphabetical rank, so the first click reads A to Z)}.
    """
    by_name = sorted(range(len(rows)), key=lambda i: (rows[i].facts.name.lower(), rows[i].facts.key))
    name_rank = {i: len(rows) - n for n, i in enumerate(by_name)}
    return [{"gold": round_half_up(r.traded_copper), "sold": r.facts.sold_per_day,
             "change": round_half_up(abs(r.mover.level - r.mover.baseline) * 10000 / r.mover.baseline),
             "held": r.mover.held_days, "name": name_rank[i]} for i, r in enumerate(rows)]


def _sources(rows: Sequence[_Row]) -> dict:
    """The Source dropdown over one gate's rows (SPEC §3.5 Source tags; D117).

    Args:
        rows: The rows over the gate.

    Returns:
        {"all": "All sources (N)", "groups": [[group, [[tag, "Label (n)"], ...]], ...]}: Gathered, Crafted and
        Other, a tag with no row left out, a group with none left out.
    """
    counts: dict[str, int] = {}
    for r in rows:
        for t in r.facts.tags:
            counts[t] = counts.get(t, 0) + 1
    extra = sorted(t for t in counts if t not in GATHERED and t not in CRAFTED and t != OTHER)
    groups = []
    for group, tags in (("Gathered", GATHERED), ("Crafted", (*CRAFTED, *extra)), ("Other", (OTHER,))):
        entries = [[t, f"{TAG_LABELS.get(t, t)} ({counts[t]})"] for t in tags if t in counts]
        if entries:
            groups.append([group, entries])
    return {"all": f"All sources ({len(rows)})", "groups": groups}


def _gate_block(rows: Sequence[_Row], d: Direction, through: str) -> dict:
    """One direction's counts at one gate: everything over the gate, whatever the other filters say (S2).

    Args:
        rows: The rows over the gate.
        d: The direction's words.
        through: The newest complete day, "Wed Dec 2".

    Returns:
        {"count", "tiles" ([label, value, note] × 4), "sources", "foot"}.
    """
    new = sum(1 for r in rows if r.mover.held_days <= MOVER_SUSTAIN_DAYS)
    tiles = [[d.name, f"{len(rows):,}", f"{new:,} new today"]]
    tiles += [[label, f"{sum(1 for r in rows if r.mover.state == state):,}", note] for label, state, note in d.tiles]
    supply = sum(1 for r in rows if r.mover.supply_up)
    foot = (f"{len(rows):,} {d.one if len(rows) == 1 else d.noun} · {new:,} new · {supply:,} with supply up · "
            f"daily medians through {through} (UTC)")
    return {"count": len(rows), "tiles": tiles, "sources": _sources(rows), "foot": foot}


def _direction(facts: Sequence[MoverFacts], direction: str, through_day: int, history_days: int) -> dict:
    """One side of the switch (SPEC §3.5 Sudden movers; RS13, RS22).

    Args:
        facts: Every item with its records.
        direction: UP or DOWN.
        through_day: The newest complete day the records read.
        history_days: Complete days of hourly prices the market has.

    Returns:
        {"short": the too-little-history text or None, "empty", "rows" (each with "gates", the gates it is
        shown at, and "sort"), "by_gate": {gate: _gate_block}, "export": the rows as addon_row strings}. With
        too little history there are no rows.
    """
    d, need = DIRECTIONS[direction], NEED_DAYS[direction]
    short = None
    if history_days < need:
        short = (f"Needs {need} days of hourly prices; this market has {history_days}. "
                 f"{d.name} appear on their own once it does.")
    rows = [] if short else _shown(facts, direction)
    through = day_text(through_day, True)
    out = []
    for r, keys in zip(rows, _sort_keys(rows)):
        gates = [g for g in GATES_GOLD if r.traded_copper >= g * 10000]
        out.append({**_cells(r, through_day), "gates": gates, "sort": keys})
    by_gate = {str(g): _gate_block([r for r in rows if r.traded_copper >= g * 10000], d, through)
               for g in GATES_GOLD}
    return {"short": short, "empty": d.empty, "rows": out, "by_gate": by_gate,
            "export": [addon_row(r, through_day) for r in rows]}


def stage(facts: Sequence[MoverFacts], schema_version: int, built_ms: int, history_days: int,
          prices_ms: int) -> dict:
    """The staged Sudden movers payload (SPEC §3.5 `movers`); render() applies the clock at each request.

    Args:
        facts: Every item of the market with its records (most have none).
        schema_version: The summary's schema; under MOVERS_SCHEMA it carries no movers (BZ74).
        built_ms: When its analysis ran, UTC ms; the records read the complete days before it.
        history_days: Complete days of hourly prices the market has, up to the newest complete day.
        prices_ms: The time its prices are from, UTC ms (the summary's ages reference).

    Returns:
        {"carried", "not_carried", "built_ms", "through_day", "through", "prices_ms", "gates", "nav" (gate ->
        "258 ↑ 46 ↓"), "up", "down", "export"}: export is the addon's {"up": [...], "down": [...]} row strings
        (addon_row, SPEC §3.5 The movers); without movers both sides are empty and the nav has no counts.
    """
    through_day = built_ms // DAY_MS - 1
    carried = schema_version >= MOVERS_SCHEMA
    sides = {direction: _direction(facts if carried else (), direction, through_day, history_days)
             for direction in (UP, DOWN)}
    export = {direction: sides[direction].pop("export") for direction in (UP, DOWN)}
    nav = {str(g): (f"{sides[UP]['by_gate'][str(g)]['count']:,} ↑ {sides[DOWN]['by_gate'][str(g)]['count']:,} ↓"
                    if carried else "") for g in GATES_GOLD}
    return {"carried": carried, "not_carried": NOT_CARRIED, "built_ms": built_ms, "through_day": through_day,
            "through": day_text(through_day, True), "prices_ms": prices_ms, "gates": list(GATES_GOLD), "nav": nav,
            UP: sides[UP], DOWN: sides[DOWN], "export": export}


def render(base: Mapping, now_ms: int) -> dict:
    """The Sudden movers page at a moment (SPEC §3.5 States; D116): the staged payload with the clock applied.

    Args:
        base: From stage().
        now_ms: The request's time, UTC ms.

    Returns:
        base plus "fresh" (the pill's text), "fresh_warn" (the summary is over 3 h old), "greyed" (a daily
        analysis was missed: the list's analysis is over MISSED_RUN_MS old) and "alert" (the greyed list's
        sentence, or None). Between a day's end and the next daily run the list is a day behind by design, and
        stays as it is (the user, 2026-12-04).
    """
    old = now_ms - base["prices_ms"]
    behind = now_ms - base["built_ms"] > MISSED_RUN_MS
    alert = (f"The list is as of {base['through']}: the daily analysis that adds the newer days is overdue."
             if behind else None)
    age = age_text(max(0, old))
    prices = "prices just in" if age == "now" else f"prices {age} old"
    return {**base, "fresh": f"{prices} · movers through {base['through']}",
            "fresh_warn": old > STALE_MS, "greyed": behind, "alert": alert}
