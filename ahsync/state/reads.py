"""Reads of imported character state (SPEC §5.0): the `StateReader` contract and its SQLite implementation."""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from typing import Protocol

from ahsync.engine.transit import Sent, Transit, in_transit, units as transit_units

@dataclass(frozen=True)
class RecipeRow:
    """A recipe with its reagents and the characters who know it."""

    profession: str
    spell: int
    product: int | None
    yield_min: int
    yield_max: int
    cooldown_s: int | None
    reagents: tuple[tuple[int, int], ...]
    crafters: tuple[str, ...]


class StateReader(Protocol):
    """What recommendations may read about your characters (SPEC §5.0 contracts)."""

    def characters_in(self, market: str) -> list[tuple[str, int]]:
        """Your characters on a market and their gold.

        Args:
            market: Market id.

        Returns:
            (character id, gold copper), sorted by id.
        """

    def best_skill(self, char_ids: list[str], profession: str) -> int | None:
        """The highest skill any of the characters has in a profession.

        Args:
            char_ids: Character ids.
            profession: enUS profession name.

        Returns:
            The skill, or None.
        """

    def skill_of(self, char_id: str, profession: str) -> int | None:
        """A character's skill in a profession.

        Args:
            char_id: Character id.
            profession: enUS profession name.

        Returns:
            The skill, or None.
        """

    def known_recipes(self, char_ids: list[str]) -> list[RecipeRow]:
        """Recipes the characters know.

        Args:
            char_ids: Character ids.

        Returns:
            Recipes with reagents and crafters.
        """

    def recipe_professions(self) -> dict[int, tuple[str, ...]]:
        """The professions whose stored recipes make each item (SPEC §3.5 Sudden movers Source tags).

        Returns:
            Product item key -> professions, sorted.
        """

    def recipe_cooldowns(self, char_ids: list[str]) -> dict[tuple[str, int], tuple[int, str, int]]:
        """When each character can use its cooldown spells again (SPEC §3.4F.3).

        Args:
            char_ids: Character ids.

        Returns:
            (char id, spell id) -> (ready at, UTC ms; source; observed at, UTC ms).
        """

    def reserves(self, char_ids: list[str]) -> dict[tuple[str, int], int]:
        """Items the characters keep for themselves.

        Args:
            char_ids: Character ids.

        Returns:
            (character id, item key) -> units kept; -1 keeps all.
        """

    def owned_units(self, char_ids: list[str]) -> dict[int, int]:
        """Unbound units owned across the characters, less their reserves.

        Args:
            char_ids: Character ids.

        Returns:
            Item key -> units.
        """

    def owned_lots(self, char_ids: list[str]) -> list[tuple[str, int, int]]:
        """Unbound units per character and item, mail on its way included, less their reserves.

        Args:
            char_ids: Character ids.

        Returns:
            (character id, item key, units), sorted by character then key.
        """

    def transit(self, char_ids: list[str]) -> list[Transit]:
        """Mail on its way to the characters (SPEC §3.4B, T22).

        Args:
            char_ids: Character ids (the recipients).

        Returns:
            engine.transit.Transit records, by recipient, key and send time.
        """

    def holdings(self, char_ids: list[str]) -> list[tuple[str, str, int, int, bool]]:
        """Every inventory row of the characters.

        Args:
            char_ids: Character ids.

        Returns:
            (character id, place, item key, units, bound), sorted by character, place, key, bound.
        """

    def snapshot_times(self, char_ids: list[str]) -> dict[tuple[str, str], int]:
        """When each place of each character was last captured (SPEC §2.2.1 per-location times, D24).

        Args:
            char_ids: Character ids.

        Returns:
            (character id, place) -> capture time, UTC ms.
        """

    def character_sheets(self, char_ids: list[str]) -> list[tuple]:
        """What the addon captured about each character, for the Characters page (SPEC §3.5, D49).

        Args:
            char_ids: Character ids.

        Returns:
            (id, class, level, faction, market, gold copper, known recipes, updated ms, ((profession, skill, max), ...)
            by name) per character, by id.
        """

    def own_auctions(self, char_ids: list[str]) -> list[tuple[str, int, int, int, int, int, int | None, int | None]]:
        """Your auctions as the addon last saw them, with the deposit of the post behind each (SPEC §3.5 On the AH).

        Args:
            char_ids: Character ids.

        Returns:
            (char_id, key, price each copper, stack, band 1-4, auctions, deposit per auction copper or None when
            its post wasn't captured, soonest end ms or None), by character, key, price, stack, band.
        """

    def auctions_read_ms(self, char_ids: list[str]) -> dict[str, int]:
        """When the addon last read each character's own auctions (SPEC §2.2.1; R31 bounds an unknown end by it).

        Args:
            char_ids: Character ids.

        Returns:
            Character id -> capture time, UTC ms; characters never read are left out.
        """

    def cost_basis(self) -> dict[int, tuple[int, int]]:
        """What you paid for items, account-wide.

        Returns:
            Item key -> (units bought, total cost copper).
        """

    def item_rules(self) -> dict[int, str]:
        """Your live item rules.

        Returns:
            Item key -> "no_buy" | "ignore" | "keep".
        """

    def post_outcomes(self, char_ids: list[str], since_ms: int) -> list[tuple[int, str, int, int, int, str, int, int]]:
        """The characters' posts with an outcome, posted since a time (SPEC §3.3.3).

        Args:
            char_ids: Character ids.
            since_ms: Earliest post time.

        Returns:
            (item key, post id, price, posted at, resolved at, outcome, units posted, units sold), by key then
            resolution time.
        """

    def keep_times(self) -> dict[int, int]:
        """When you last chose Keep for items (SPEC §3.4.2).

        Returns:
            Item key -> set_at ms, for items whose live rule is "keep".
        """

    def vendor_reagent_keys(self) -> set[int]:
        """Items a merchant was seen selling in unlimited supply.

        Returns:
            Item keys.
        """


class StateReads:
    """SQLite implementation of the state reads recommendations use (mixed into db.sqlite.Database)."""

    conn: sqlite3.Connection

    def characters_in(self, market: str) -> list[tuple[str, int]]:
        """Your characters on a market and their gold.

        Args:
            market: Market id.

        Returns:
            (character id, gold copper), sorted by id.
        """
        return [(r[0], r[1] or 0) for r in self.conn.execute(
            "SELECT id, gold FROM characters WHERE market = ? ORDER BY id", (market,))]

    def best_skill(self, char_ids: list[str], profession: str) -> int | None:
        """The highest skill any of the characters has in a profession.

        Args:
            char_ids: Character ids.
            profession: enUS profession name.

        Returns:
            The skill, or None when none of them has it.
        """
        if not char_ids:
            return None
        marks = ",".join("?" * len(char_ids))
        row = self.conn.execute(f"SELECT MAX(skill) FROM professions WHERE profession = ? AND char_id IN ({marks})",
                                (profession, *char_ids)).fetchone()
        return row[0]

    def skill_of(self, char_id: str, profession: str) -> int | None:
        """A character's skill in a profession.

        Args:
            char_id: Character id.
            profession: enUS profession name.

        Returns:
            The skill, or None when the character doesn't have it.
        """
        row = self.conn.execute("SELECT skill FROM professions WHERE char_id = ? AND profession = ?",
                                (char_id, profession)).fetchone()
        return row[0] if row else None

    def known_recipes(self, char_ids: list[str]) -> list[RecipeRow]:
        """Recipes known by any of the characters, with reagents and crafters.

        Args:
            char_ids: Character ids.

        Returns:
            Recipes sorted by spell id; crafters sorted.
        """
        if not char_ids:
            return []
        marks = ",".join("?" * len(char_ids))
        rows = self.conn.execute(
            f"SELECT r.profession, r.spell_id, r.product_key, r.yield_min, r.yield_max, r.cooldown_s, "
            f"group_concat(DISTINCT k.char_id) FROM recipes r JOIN known_recipes k ON k.spell_id = r.spell_id "
            f"WHERE k.char_id IN ({marks}) GROUP BY r.profession, r.spell_id ORDER BY r.spell_id, r.profession",
            tuple(char_ids)).fetchall()
        out = []
        for profession, spell, product, ymin, ymax, cooldown, crafters in rows:
            reagents = tuple(tuple(x) for x in self.conn.execute(
                "SELECT key, count FROM reagents WHERE profession = ? AND spell_id = ? ORDER BY key",
                (profession, spell)))
            out.append(RecipeRow(profession, spell, product, ymin or 1, ymax or ymin or 1, cooldown, reagents,
                                 tuple(sorted(crafters.split(",")))))
        return out

    def recipe_professions(self) -> dict[int, tuple[str, ...]]:
        """The professions whose recipes in the `recipes` table make each item, whoever knows them (SPEC §3.5
        Sudden movers Source tags, D117).

        Returns:
            Product item key -> professions, sorted; recipes without a product are left out.
        """
        out: dict[int, tuple[str, ...]] = {}
        for key, profession in self.conn.execute("SELECT DISTINCT product_key, profession FROM recipes WHERE "
                                                 "product_key IS NOT NULL ORDER BY product_key, profession"):
            out[key] = (*out.get(key, ()), profession)
        return out

    def recipe_cooldowns(self, char_ids: list[str]) -> dict[tuple[str, int], tuple[int, str, int]]:
        """When each character can use its cooldown spells again (SPEC §3.4F.3).

        Args:
            char_ids: Character ids.

        Returns:
            (char id, spell id) -> (ready at, UTC ms; source "g" or "c"; observed at, UTC ms).
        """
        marks = ",".join("?" * len(char_ids))
        rows = self.conn.execute(f"SELECT char_id, spell_id, ready_at_ms, source, observed_ms FROM recipe_cooldowns "
                                 f"WHERE char_id IN ({marks}) ORDER BY char_id, spell_id", list(char_ids))
        return {(c, s): (ready, source, seen) for c, s, ready, source, seen in rows}

    def known_spells(self, char_ids: list[str]) -> dict[str, frozenset[int]]:
        """The spell ids each character knows, whether or not their recipes are defined (SPEC §3.4F.2).

        Args:
            char_ids: Character ids.

        Returns:
            Character id -> its known spell ids; a character with none is absent.
        """
        marks = ",".join("?" * len(char_ids))
        found: dict[str, set[int]] = {}
        for c, spell in self.conn.execute(f"SELECT char_id, spell_id FROM known_recipes WHERE char_id IN ({marks}) "
                                          f"ORDER BY char_id, spell_id", list(char_ids)):
            found.setdefault(c, set()).add(spell)
        return {c: frozenset(s) for c, s in found.items()}

    def owned_units(self, char_ids: list[str]) -> dict[int, int]:
        """Unbound units you own in bags, bank and mail across the characters, less what each keeps
        for itself (SPEC §3.4B owned, §3.4.3, R20).

        Args:
            char_ids: Character ids.

        Returns:
            Item key -> free units; items with none free are left out.
        """
        units: dict[int, int] = {}
        for _, key, qty in self.owned_lots(char_ids):
            units[key] = units.get(key, 0) + qty
        return dict(sorted(units.items()))

    def reserves(self, char_ids: list[str]) -> dict[tuple[str, int], int]:
        """Items the characters keep for themselves (SPEC §3.4.3).

        Args:
            char_ids: Character ids.

        Returns:
            (character id, item key) -> units kept; -1 keeps all.
        """
        if not char_ids:
            return {}
        marks = ",".join("?" * len(char_ids))
        return {(c, k): q for c, k, q in self.conn.execute(
            f"SELECT char_id, key, qty FROM reserves WHERE char_id IN ({marks}) AND qty != 0 ORDER BY char_id, key",
            tuple(char_ids))}

    def vendor_reagent_keys(self) -> set[int]:
        """Items a merchant was seen selling in unlimited supply (SPEC §3.4B vendor).

        Returns:
            Item keys.
        """
        return {r[0] for r in self.conn.execute("SELECT key FROM vendor_reagents")}

    def item_rules(self) -> dict[int, str]:
        """Your live item rules, set on the dashboard or in game; cleared rules ("none") are left out (SPEC §3.4.2).

        Returns:
            Item key -> "no_buy" | "ignore" | "keep".
        """
        return dict(self.conn.execute("SELECT key, rule FROM item_rules WHERE rule != 'none' ORDER BY key").fetchall())

    def post_outcomes(self, char_ids: list[str], since_ms: int) -> list[tuple[int, str, int, int, int, str, int, int]]:
        """The characters' posts with an outcome, posted since a time (SPEC §3.3.3).

        Args:
            char_ids: Character ids.
            since_ms: Earliest post time.

        Returns:
            (item key, post id, price, posted at, resolved at, outcome, units posted, units sold), by key then
            resolution time.
        """
        if not char_ids:
            return []
        marks = ",".join("?" * len(char_ids))
        return [tuple(r) for r in self.conn.execute(
            f"SELECT key, post_id, price, at, resolved_at, outcome, stack, sold_units FROM posts WHERE char_id IN ({marks}) AND at >= ? "
            f"AND outcome IS NOT NULL AND resolved_at IS NOT NULL ORDER BY key, resolved_at, post_id",
            (*char_ids, since_ms))]

    def keep_times(self) -> dict[int, int]:
        """When you last chose Keep for items (SPEC §3.4.2).

        Returns:
            Item key -> set_at ms, for items whose live rule is "keep".
        """
        return dict(self.conn.execute("SELECT key, set_at FROM item_rules WHERE rule = 'keep' ORDER BY key").fetchall())

    def owned_lots(self, char_ids: list[str]) -> list[tuple[str, int, int]]:
        """Unbound units per character and item, bags, bank, mail and mail on its way together, less what the
        character keeps for itself (SPEC §3.4C.1, §3.4.3, §3.4B mail on its way, R10, R20, T22).

        Bound items are never lots: they can't be sold or mailed. Neither are kept units.

        Args:
            char_ids: Character ids.

        Returns:
            (character id, item key, free units), sorted by character then key; none free is left out.
        """
        if not char_ids:
            return []
        marks = ",".join("?" * len(char_ids))
        held = {(c, k): q for c, k, q in self.conn.execute(
            f"SELECT char_id, key, SUM(qty) FROM inventory WHERE bound = 0 AND char_id IN ({marks}) "
            f"GROUP BY char_id, key", tuple(char_ids))}
        for place, qty in transit_units(self.transit(char_ids)).items():
            held[place] = held.get(place, 0) + qty
        kept = self.reserves(char_ids)
        lots = [(c, k, q - max(0, kept.get((c, k), 0))) for (c, k), q in sorted(held.items()) if kept.get((c, k)) != -1]
        return [lot for lot in lots if lot[2] > 0]

    def transit(self, char_ids: list[str]) -> list[Transit]:
        """Mail on its way to the characters: confirmed sends no snapshot shows yet (SPEC §3.4B, T22).

        "Now" for the 30-day limit is the newest send or snapshot of the characters involved, so the result
        depends on the data only.

        Args:
            char_ids: Character ids (the recipients).

        Returns:
            engine.transit.Transit records, by recipient, key and send time.
        """
        if not char_ids:
            return []
        marks = ",".join("?" * len(char_ids))
        sent = [Sent(*r) for r in self.conn.execute(
            f"SELECT event_id, char_id, to_char, key, qty, at FROM mail_sent WHERE confirmed = 1 AND qty > 0 "
            f"AND to_char IN ({marks}) ORDER BY at, event_id", tuple(char_ids))]
        if not sent:
            return []
        people = sorted({s.sender for s in sent} | set(char_ids))
        snapshots = {(c, loc): at for c, loc, at in self.conn.execute(
            f"SELECT char_id, location, at FROM snapshots WHERE char_id IN ({','.join('?' * len(people))})",
            tuple(people))}
        now_ms = max([s.at_ms for s in sent] + list(snapshots.values()))
        return in_transit(sent, snapshots, now_ms)

    def holdings(self, char_ids: list[str]) -> list[tuple[str, str, int, int, bool]]:
        """Every inventory row of the characters, bound ones too (SPEC §3.5 Inventory).

        Args:
            char_ids: Character ids.

        Returns:
            (character id, place "bags" | "bank" | "mail", item key, units, bound), sorted by
            character, place, key, then bound.
        """
        if not char_ids:
            return []
        marks = ",".join("?" * len(char_ids))
        return [(c, loc, key, qty, bool(bound)) for c, loc, key, qty, bound in self.conn.execute(
            f"SELECT char_id, location, key, qty, bound FROM inventory WHERE char_id IN ({marks}) "
            f"ORDER BY char_id, location, key, bound", tuple(char_ids))]

    def snapshot_times(self, char_ids: list[str]) -> dict[tuple[str, str], int]:
        """When each place of each character was last captured (SPEC §2.2.1 per-location times, D24).

        Args:
            char_ids: Character ids.

        Returns:
            (character id, place) -> capture time, UTC ms.
        """
        if not char_ids:
            return {}
        marks = ",".join("?" * len(char_ids))
        return {(c, loc): at for c, loc, at in self.conn.execute(
            f"SELECT char_id, location, at FROM snapshots WHERE char_id IN ({marks}) AND location != 'auctions'",
            tuple(char_ids))}

    def character_sheets(self, char_ids: list[str]) -> list[tuple]:
        """What the addon captured about each character, for the Characters page (SPEC §3.5, D49).

        Args:
            char_ids: Character ids.

        Returns:
            (id, class, level, faction, market, gold copper, known recipes, updated ms, ((profession, skill, max), ...)
            by name) per character, by id.
        """
        if not char_ids:
            return []
        marks = ",".join("?" * len(char_ids))
        profs: dict[str, list[tuple]] = {}
        for c, name, skill, top in self.conn.execute(
                f"SELECT char_id, profession, skill, max_skill FROM professions WHERE char_id IN ({marks}) "
                f"ORDER BY char_id, profession", tuple(char_ids)):
            profs.setdefault(c, []).append((name, skill, top))
        return [(c, cls, level, faction, market, gold, recipes, updated, tuple(profs.get(c, ())))
                for c, cls, level, faction, market, gold, updated, recipes in self.conn.execute(
                    f"SELECT id, class, level, faction, market, gold, updated, "
                    f"(SELECT COUNT(*) FROM known_recipes k WHERE k.char_id = c.id) FROM characters c "
                    f"WHERE id IN ({marks}) ORDER BY id", tuple(char_ids))]

    def cost_basis(self) -> dict[int, tuple[int, int]]:
        """What you paid for items, account-wide (SPEC §3.2 cost_basis).

        Returns:
            Item key -> (units bought, total cost copper), for items with any units bought.
        """
        return {key: (qty, total) for key, qty, total in self.conn.execute(
            "SELECT key, qty, total_cost FROM cost_basis WHERE qty > 0 ORDER BY key")}

    def own_auctions(self, char_ids: list[str]) -> list[tuple[str, int, int, int, int, int, int | None, int | None]]:
        """Your auctions as the addon last saw them, with the deposit of the post behind each (SPEC §3.5 On the AH).

        Args:
            char_ids: Character ids.

        Returns:
            (char_id, key, price each copper, stack, band 1-4, auctions, deposit per auction copper or None when
            its post wasn't captured, soonest end ms or None), by character, key, price, stack, band.
        """
        if not char_ids:
            return []
        marks = ",".join("?" * len(char_ids))
        return [tuple(r) for r in self.conn.execute(
            f"SELECT a.char_id, a.key, a.price, a.stack, a.band, COALESCE(a.count, 1), "
            f"(SELECT p.deposit FROM posts p WHERE p.char_id = a.char_id AND p.key = a.key AND p.stack = a.stack "
            f" AND p.price = a.price AND p.outcome IS NULL ORDER BY p.at DESC LIMIT 1), a.end_ms "
            f"FROM own_auctions a WHERE a.char_id IN ({marks}) ORDER BY a.char_id, a.key, a.price, a.stack, a.band",
            tuple(char_ids))]

    def auctions_read_ms(self, char_ids: list[str]) -> dict[str, int]:
        """When the addon last read each character's own auctions (SPEC §2.2.1; R31 bounds an unknown end by it).

        Args:
            char_ids: Character ids.

        Returns:
            Character id -> capture time, UTC ms; characters never read are left out.
        """
        if not char_ids:
            return {}
        marks = ",".join("?" * len(char_ids))
        return {c: at for c, at in self.conn.execute(
            f"SELECT char_id, at FROM snapshots WHERE char_id IN ({marks}) AND location = 'auctions'", tuple(char_ids))}

    def characters(self) -> list[tuple[str, str, str, str | None, int | None]]:
        """Every character, on any market or none (SPEC §3.5 Status).

        Returns:
            (character id, realm, faction, market or None, updated ms or None), by id.
        """
        return [tuple(r) for r in self.conn.execute(
            "SELECT id, realm, faction, market, updated FROM characters ORDER BY id")]

    def character_identities(self) -> list[tuple[str, str, str | None, str]]:
        """Every character's id, realm, class and faction, for folding realm-less ids (SPEC §2.2.1, RL4).

        Returns:
            (character id, realm, class token or None, faction), by id.
        """
        return [tuple(r) for r in self.conn.execute("SELECT id, realm, class, faction FROM characters ORDER BY id")]

    def partial_scan_keys(self, market: str, since_ms: int) -> set[int]:
        """Items in your targeted (partial) AH scans since a time (SPEC §3.5 tier 2, EX1).

        Full scans are left out: they cover the whole AH, so they would shortlist everything.

        Args:
            market: Market id.
            since_ms: Oldest scan time, ms.

        Returns:
            Item keys.
        """
        return {key for (key,) in self.conn.execute(
            "SELECT DISTINCT e.key FROM book_entries e JOIN scans s ON s.sid = e.sid "
            "WHERE s.market = ? AND s.src = 'local' AND s.kind = 'partial' AND s.at >= ?", (market, since_ms))}

    def search_items(self, text: str, limit: int = 20) -> list[tuple[int, str, int]]:
        """Items whose name contains a text, for the Rules page's search (SPEC §3.5 Rules, D54).

        Args:
            text: What was typed; % and _ match only themselves; case doesn't matter.
            limit: Most items answered.

        Returns:
            (item key, name, quality): names starting with the text first, then by name and key; unknown-suffix
            keys left out; none for under 2 characters.
        """
        text = text.strip()
        if len(text) < 2:
            return []
        like = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        return [tuple(r) for r in self.conn.execute(
            "SELECT key, name, COALESCE(quality, 1) FROM items WHERE key > 0 AND name LIKE ? ESCAPE '\\' "
            "ORDER BY name NOT LIKE ? ESCAPE '\\', name, key LIMIT ?", (f"%{like}%", f"{like}%", limit))]

    def live_rule_rows(self) -> list[tuple[int, str, int, str]]:
        """Your live item rules with when and where each was set, for the Rules page (SPEC §3.4.2, D50).

        Returns:
            (item key, rule, set_at ms, source "addon" | "dashboard"), cleared ones left out, by key.
        """
        return [tuple(r) for r in self.conn.execute(
            "SELECT key, rule, set_at, source FROM item_rules WHERE rule != 'none' ORDER BY key")]

    def rule_rows(self) -> list[tuple[int, str, int]]:
        """Every item rule with its time, cleared ones ("none") included, for PortfolioPlan.lua (SPEC §3.4.2).

        Returns:
            (item key, rule, set_at ms), by key.
        """
        return [tuple(r) for r in self.conn.execute("SELECT key, rule, set_at FROM item_rules ORDER BY key")]
