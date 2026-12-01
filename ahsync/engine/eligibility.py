"""The portfolio optimizer's static eligibility checks and its reason texts (SPEC §3.4D.6, §3.4D.7).

What a candidate batch can be excluded for before selection runs (`Eligibility`, `static_reason`),
the reason codes the export carries (`REASON_CODES`, `reason_code`) and the empty state's first
line (`empty_state`). Split from engine/selection.py (Do next batch, P5) so selection stays the
greedy fill and the swap; behaviour unchanged. Pure.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from ahsync.engine.prices import MIN_HOURLY_CLOSES
from ahsync.engine.selection import short_name
from ahsync.engine.views import money


@dataclass(frozen=True)
class Eligibility:
    """What the static checks read about one candidate batch (SPEC §3.4D.6, first six rows)."""

    profession: str | None = None          # the profession it needs; None when it needs none
    skill: int = 0                         # the skill it needs
    actor_skill: int | None = None         # the acting character's skill in it; None without the profession
    best: tuple[str, int] | None = None    # (character, skill) of the best one with the profession, for the detail
    untrusted_weeks: int | None = None     # weeks of data behind a window that failed the trust gate (D.2)
    price_age_ms: int | None = None        # how old the item's newest price is
    sold_per_day: float | None = None      # the item's sales rate; None when unknown (no check)
    planned_units: int = 0                 # units its opportunity plans up to and including this batch
    missing: tuple[int, str] | None = None # (units, item name) of a mat nobody can source
    window_closes: int | None = None       # hourly closes in 30 d of an item it sells at a window; None when it
                                           # sells now (only a window sale needs 24, PF30)
    volume_unknown: str | None = None      # whose sales rate is unknown: "" the item's, else a disenchant's main
                                           # mat's name; None when known (PF30)
    no_listing: bool = False               # it sells now an item you don't own into an empty book on thin data (R28)


STALE_MS = 24 * 3_600_000
MIN_WINDOW_CLOSES = MIN_HOURLY_CLOSES       # hourly closes in 30 days a sale at a window needs (PF30)


def per_day(rate: float) -> str:
    """A sales rate as the liquidity reason writes it: one decimal, half up, without a trailing .0.

    Args:
        rate: Units a day.

    Returns:
        E.g. "3" or "2.7".
    """
    tenths = math.floor(rate * 10 + 0.5)
    return str(tenths // 10) if tenths % 10 == 0 else f"{tenths // 10}.{tenths % 10}"


def age_text(age_ms: int) -> str:
    """A price's age for "Forecast too stale".

    Args:
        age_ms: Age, ms.

    Returns:
        Whole hours under 48 h ("30 h"), else whole days ("3 days").
    """
    hours = age_ms // 3_600_000
    return f"{hours} h" if hours < 48 else f"{hours // 24} days"


def static_reason(e: Eligibility, horizon_days: int) -> str | None:
    """The first static check a batch fails, in D.6's order (SPEC §3.4D.6, PF2, PF9, PF20, PF24, PF30).

    Args:
        e: What the checks read.
        horizon_days: Config horizon_days.

    Returns:
        "Required profession unavailable: Enchanting 150", "Forecast too uncertain (4 closes in 30 d, needs 24)"
        (a window sale on thin data) or "Forecast too uncertain (1 week of data)", "Forecast too stale (prices
        30 h old)", "Sales volume unknown" or "Sales volume unknown (Strange Dust)", "No listing left to price
        against", "Insufficient liquidity: 3/day, 40 planned" or "Missing materials: 2 Iron Bar"; None when
        every static check passes.
    """
    if e.profession is not None and (e.actor_skill is None or e.actor_skill < e.skill):
        return f"Required profession unavailable: {e.profession} {e.skill}"
    if e.window_closes is not None and e.window_closes < MIN_WINDOW_CLOSES:
        n = e.window_closes
        return f"Forecast too uncertain ({n} close{'s' if n != 1 else ''} in 30 d, needs {MIN_WINDOW_CLOSES})"
    if e.untrusted_weeks is not None:
        return f"Forecast too uncertain ({e.untrusted_weeks} week{'s' if e.untrusted_weeks != 1 else ''} of data)"
    if e.price_age_ms is not None and e.price_age_ms > STALE_MS:
        return f"Forecast too stale (prices {age_text(e.price_age_ms)} old)"
    if e.volume_unknown is not None:
        return f"Sales volume unknown ({e.volume_unknown})" if e.volume_unknown else "Sales volume unknown"
    if e.no_listing:
        return "No listing left to price against"
    if e.sold_per_day is not None and e.planned_units > horizon_days * e.sold_per_day:
        return f"Insufficient liquidity: {per_day(e.sold_per_day)}/day, {e.planned_units} planned"
    if e.missing is not None:
        return f"Missing materials: {e.missing[0]} {e.missing[1]}"
    return None


def profession_detail(e: Eligibility) -> str:
    """The detail under a "Required profession unavailable" status (SPEC §3.4D.6, PF2, PF9).

    Args:
        e: The batch's eligibility facts.

    Returns:
        "Amaya has Enchanting 142" for the best character with the profession, else
        "no character has Enchanting"; "" when it needs no profession.
    """
    if e.profession is None:
        return ""
    if e.best is None:
        return f"no character has {e.profession}"
    return f"{short_name(e.best[0])} has {e.profession} {e.best[1]}"


def min_profit_reason(opp_net: float, min_profit: int, sell_stock: bool) -> str | None:
    """The minimum profit check, after Missing materials (SPEC §3.4D.6, §3.4D.11, PF31).

    Args:
        opp_net: The whole opportunity's expected net (Σ its batches), float copper.
        min_profit: Config min_profit, copper; 0 turns the check off.
        sell_stock: The opportunity sells stock you hold (exempt: its gold is already spent).

    Returns:
        "Under the minimum profit (73s net, minimum 1g)" when the opportunity's net, rounded half up, is under
        min_profit; else None.
    """
    net = math.floor(opp_net + 0.5)
    if sell_stock or min_profit <= 0 or net >= min_profit:
        return None
    return f"Under the minimum profit ({money(net)} net, minimum {money(min_profit)})"


# The export's reason codes (SPEC §3.5 `K` status, §3.4D.6), in D.6's order: a status text's start -> its code.
REASON_CODES: tuple[tuple[str, str], ...] = (
    ("Required profession unavailable", "profession"),
    ("Forecast too uncertain", "uncertain"),
    ("Forecast too stale", "stale"),
    ("Sales volume unknown", "volume"),
    ("No listing left to price against", "no_listing"),
    ("Insufficient liquidity", "liquidity"),
    ("Missing materials", "missing"),
    ("Under the minimum profit", "min_profit"),
    ("Resources already claimed", "claimed"),
    ("Insufficient gold (", "gold_all"),
    ("Insufficient gold on ", "gold_char"),
    ("Recommendation limit reached", "limit"),
    ("Exceeds risk tolerance", "risk"),
)


def reason_code(status: str | None) -> str:
    """A §3.4D.6 status as the export's short code (SPEC §3.5 `K`, EX17).

    Args:
        status: The exclusion reason's text; None or "" for a funded row.

    Returns:
        "" for a funded row; else its code, e.g. "risk" for "Exceeds risk tolerance (needs 45s, 24s 40c left)".

    Raises:
        ValueError: A status that is none of D.6's.
    """
    if not status:
        return ""
    for start, code in REASON_CODES:
        if status.startswith(start):
            return code
    raise ValueError(f"not a D.6 status: {status!r}")


# ---------------------------------------------------------------- empty states (§3.4D.7)

def empty_state(characters: int, cash_gold: int, committed: int, risk_budget: int, lists_full: bool,
                prices_stale: bool, any_pays: bool, under_minimum: tuple[str, int, int] | None = None) -> str:
    """Why nothing new is funded, the first matching reason (SPEC §3.4D.7, PF14).

    Args:
        characters: How many characters AHSync knows.
        cash_gold: Their gold in hand, copper.
        committed: Committed capital, copper.
        risk_budget: The exposure limit, copper.
        lists_full: Both lists hold their limit of funded rows.
        prices_stale: The newest prices are more than 24 h old.
        any_pays: Some candidate nets above 0.
        under_minimum: When every paying opportunity is under the minimum profit: (the best one's name, its net
            in copper, min_profit in copper); else None (D.7 6a, PF32).

    Returns:
        The reason's text, e.g. "No new opportunities: risk budget exhausted (10g 67s 40c limit, 10g 88s committed)".
    """
    if characters and not cash_gold:
        return "No new opportunities: no gold in hand"
    if not characters:
        return "No characters yet"
    if committed >= risk_budget:
        return f"No new opportunities: risk budget exhausted ({money(risk_budget)} limit, {money(committed)} committed)"
    if lists_full:
        return "No new opportunities: recommendation limit reached"
    if prices_stale:
        return "No new opportunities: market data too old"
    if not any_pays:
        return "No new opportunities: nothing pays"
    if under_minimum is not None:
        name, net, minimum = under_minimum
        return f"No new opportunities: none clears the {money(minimum)} minimum profit (best: {name}, {money(net)})"
    return "No new opportunities: every candidate is excluded"
