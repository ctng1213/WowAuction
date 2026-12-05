"""The Characters page: one card per character, with its gold (the default budget) and professions (SPEC §3.5, D49).

Every captured profession has its bar, crafting and gathering alike, the gathering ones tagged (M18, D86), since
Gathering's eligibility reads them. Pure: every text and every bar width is made here.
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from ahsync.engine.gathering import GATHERING_PROFESSIONS
from ahsync.engine.views import age_text, money, round_half_up


@dataclass(frozen=True)
class CharacterSheet:
    """What the addon captured about one character."""

    char_id: str                                   # "Name-Realm"
    char_class: str | None                         # "MAGE"
    level: int | None
    faction: str | None
    market: str | None                             # "forever.pvp.horde.us"
    gold: int | None                               # copper
    budget: int | None                             # config [budgets] override, copper; None for none
    recipes: int                                   # known recipes
    updated_ms: int | None
    professions: tuple[tuple[str, int | None, int | None], ...] = ()   # (name, skill, max), by name


FORGET_TEXT = ("Forget {name}? Its gold, bags, bank, mail, auctions, recipes and cooldowns leave every plan and page "
               "for good. Its sales and crafts history stays. If you log in as {name} again, it comes back.")   # D120


def _card(c: CharacterSheet, now_ms: int) -> dict:
    """One character's card.

    Args:
        c: The character.
        now_ms: Now, for "last seen".

    Returns:
        {"title", "subtitle", "lines": [[label, value]], "professions": [{"name", "skill", "pct", "gathering"}],
        "char_id", "forget"}: the crafting professions first, then the gathering ones (Fishing, Herbalism, Mining,
        Skinning; tagged "gathering" on the page, D86), each group by name; "forget" is the Forget… button's
        confirmation (D120).
    """
    name, _, realm = c.char_id.partition("-")
    ruleset = c.market.split(".")[1] if c.market and c.market.count(".") >= 3 else None
    where = " · ".join(p for p in (c.faction, f"{realm} ({ruleset})" if ruleset else realm) if p)
    sub = " · ".join(p for p in ((c.char_class or "").title(), str(c.level) if c.level else "") if p)
    ordered = sorted(c.professions, key=lambda p: (p[0] in GATHERING_PROFESSIONS, p[0]))
    profs = [{"name": p, "skill": f"{s if s is not None else '—'} / {m if m is not None else '—'}",
              "pct": round_half_up(100 * min(s, m) / m) if s is not None and m else 0,
              "gathering": p in GATHERING_PROFESSIONS} for p, s, m in ordered]

    budget = ["Budget", money(c.budget) + " (set in config.toml)"] if c.budget is not None else \
        ["Gold (budget)", money(c.gold)]
    return {"title": name, "subtitle": sub, "lines": [
        ["Realm", where or "—"], ["Market", c.market or "none · realm not in config.toml"], budget,
        ["Known recipes", str(c.recipes)],
        ["Last seen", "—" if c.updated_ms is None else f"{age_text(now_ms - c.updated_ms)} ago"]], "professions": profs,
        "char_id": c.char_id, "forget": FORGET_TEXT.format(name=name)}


def characters_view(sheets: Sequence[CharacterSheet], now_ms: int) -> dict:
    """The Characters page (SPEC §3.5, D49).

    Args:
        sheets: Your characters.
        now_ms: Now.

    Returns:
        {"cards": [...] by character id, "empty": text when there are none, else ""}.
    """
    cards = [_card(c, now_ms) for c in sorted(sheets, key=lambda c: c.char_id)]
    return {"cards": cards, "empty": "" if cards else "No characters yet: log in with AHProfit enabled, then /reload."}
