"""SavedVariables ingest writes (SPEC §2.2.1, §3.2), split off store/db.py by responsibility.

`Database` inherits `IngestWrites`. Each write reports whether it changed a row, so
reading the same file again changes nothing (FM12) and the caller knows which items
went dirty (§3.1.1). The merge rules make the result independent of the order files
are read in (FI2). Writes don't open transactions: ingest/apply.py wraps one file in one.
"""
from __future__ import annotations

import sqlite3
from collections.abc import Iterable, Iterator
from contextlib import contextmanager


class IngestWrites:
    """Mixin with the SavedVariables upserts; needs `self.conn`, an open SQLite connection."""

    conn: sqlite3.Connection

    @contextmanager
    def savepoint(self) -> Iterator[None]:
        """Make the writes inside one row's unit: on an exception only they are undone (SPEC §5.2 rule 6).

        Yields:
            Nothing. Use inside transaction(); the exception is re-raised.
        """
        self.conn.execute("SAVEPOINT ingest_row")
        try:
            yield
        except BaseException:
            self.conn.execute("ROLLBACK TO ingest_row")
            self.conn.execute("RELEASE ingest_row")
            raise
        self.conn.execute("RELEASE ingest_row")

    def _upsert(self, table: str, row: dict[str, object], key: tuple[str, ...], merge: dict[str, str],
                when: str = "1") -> bool:
        """Insert a row, or merge it into the row with the same key.

        Args:
            table: Table name (trusted, from code).
            row: Column -> value.
            key: The conflict columns.
            merge: Column -> SQL expression for its merged value (may use `excluded.`); empty keeps the old row.
            when: SQL condition under which the merge is applied.

        Returns:
            True when a row was inserted or changed.
        """
        columns = list(row)
        action = f"UPDATE SET {', '.join(f'{c} = {e}' for c, e in merge.items())} WHERE {when}" if merge else "NOTHING"
        sql = (f"INSERT INTO {table}({', '.join(columns)}) VALUES({', '.join('?' * len(columns))}) "
               f"ON CONFLICT({', '.join(key)}) DO {action}")
        return self.conn.execute(sql, [row[c] for c in columns]).rowcount > 0

    def upsert_character(self, row: dict[str, object]) -> bool:
        """Store a character: the newest `updated` wins, level only rises, market follows the config.

        Args:
            row: characters columns (id, name, realm, faction, market, class, level, gold, updated).

        Returns:
            True when the row was inserted or changed.
        """
        newer = "excluded.updated > characters.updated"
        merge = {c: f"CASE WHEN {newer} THEN excluded.{c} ELSE {c} END"
                 for c in ("name", "realm", "faction", "class", "gold", "updated")}
        merge |= {"level": "MAX(level, excluded.level)", "market": "excluded.market"}
        when = f"{newer} OR excluded.level > characters.level OR excluded.market IS NOT characters.market"
        return self._upsert("characters", row, ("id",), merge, when)

    def character_updated(self, char_id: str) -> int | None:
        """A stored character's `updated` time.

        Args:
            char_id: "Name-Realm".

        Returns:
            UTC ms, or None when the character isn't stored.
        """
        row = self.conn.execute("SELECT updated FROM characters WHERE id = ?", (char_id,)).fetchone()
        return row[0] if row else None

    def replace_professions(self, char_id: str, skills: dict[str, tuple[int, int]]) -> bool:
        """Replace a character's professions with a file's (SPEC §2.2.1 "follow the file").

        Args:
            char_id: "Name-Realm".
            skills: Profession name -> (skill, max skill).

        Returns:
            True when any profession was added, removed or changed.
        """
        rows = {(name, skill): max_skill for name, (skill, max_skill) in skills.items()}
        return bool(self._replace_rows("professions", {"char_id": char_id}, ("profession", "skill", "max_skill"),
                                       rows))

    def replace_reserves(self, char_id: str, items: dict[int, int]) -> set[int]:
        """Replace a character's reserves that have no time with an older addon's file's (SPEC §3.4.3, S14, S15).

        Reserves with a time (from the dashboard or a newer addon) are left alone.

        Args:
            char_id: "Name-Realm".
            items: Item key -> units kept (-1 keeps all); empty clears them.

        Returns:
            Item keys whose reserve was added, removed or changed.
        """
        old = dict(self.conn.execute("SELECT key, qty FROM reserves WHERE char_id = ? AND set_at IS NULL", (char_id,)))
        timed = {k for (k,) in self.conn.execute("SELECT key FROM reserves WHERE char_id = ? AND set_at IS NOT NULL",
                                                   (char_id,))}
        new = {k: q for k, q in items.items() if k not in timed}
        if old == new:
            return set()
        self.conn.execute("DELETE FROM reserves WHERE char_id = ? AND set_at IS NULL", (char_id,))
        self.conn.executemany("INSERT INTO reserves(char_id, key, qty, set_at, source) VALUES (?, ?, ?, NULL, 'addon')",
                              [(char_id, k, q) for k, q in sorted(new.items())])
        return {k for k, _ in old.items() ^ new.items()}

    def set_reserve(self, char_id: str, key: int, qty: int, set_at_ms: int, source: str) -> bool:
        """Store one reserve if it is newer than the stored one (SPEC §3.4.3, S15, SEC9).

        Args:
            char_id: "Name-Realm".
            key: Item key.
            qty: Units kept; -1 keeps all; 0 clears it (kept as a dated clear).
            set_at_ms: When it was set, UTC ms.
            source: 'addon' or 'dashboard'.

        Returns:
            True when stored. Equal times are settled by the larger quantity, so the order of reading doesn't matter.
        """
        row = {"char_id": char_id, "key": key, "qty": qty, "set_at": set_at_ms, "source": source}
        return self._upsert("reserves", row, ("char_id", "key"), {c: f"excluded.{c}" for c in ("qty", "set_at", "source")},
                            "reserves.set_at IS NULL OR excluded.set_at > reserves.set_at OR "
                            "(excluded.set_at = reserves.set_at AND excluded.qty > reserves.qty)")

    def timed_reserves(self, char_ids: list[str]) -> list[tuple[str, int, int, int]]:
        """Reserves with a time, clears included, for PortfolioPlan.lua (SPEC §3.4.3, EX12).

        Args:
            char_ids: Character ids.

        Returns:
            (character id, item key, units kept, set_at ms), by character then key.
        """
        if not char_ids:
            return []
        marks = ",".join("?" * len(char_ids))
        return [tuple(r) for r in self.conn.execute(
            f"SELECT char_id, key, qty, set_at FROM reserves WHERE set_at IS NOT NULL AND char_id IN ({marks}) "
            f"ORDER BY char_id, key", tuple(char_ids))]

    def upsert_recipe(self, row: dict[str, object], reagents: dict[int, int]) -> bool:
        """Store a recipe definition and its reagents; a known skill or cooldown is never replaced by unknown.

        Args:
            row: recipes columns (profession, spell_id, product_key, yield_min, yield_max, skill_req, cooldown_s);
                skill_req and cooldown_s are None when unknown.
            reagents: Item key -> count, replacing the recipe's stored reagents.

        Returns:
            True when the recipe or its reagents were inserted or changed.
        """
        merge = {c: f"excluded.{c}" for c in ("product_key", "yield_min", "yield_max")}
        merge |= {c: f"COALESCE(excluded.{c}, {c})" for c in ("skill_req", "cooldown_s")}
        when = " OR ".join(f"{e} IS NOT recipes.{c}" for c, e in merge.items())
        changed = self._upsert("recipes", row, ("profession", "spell_id"), merge, when)
        recipe = {"profession": row["profession"], "spell_id": row["spell_id"]}
        return bool(self._replace_rows("reagents", recipe, ("key", "count"), reagents)) or changed

    def replace_known_recipes(self, char_id: str, spell_ids: set[int]) -> set[int]:
        """Replace a character's known recipes with a file's (SPEC §2.2.1 "follow the file").

        Args:
            char_id: "Name-Realm".
            spell_ids: The recipes' spell ids.

        Returns:
            Spell ids added or removed.
        """
        old = {r[0] for r in self.conn.execute("SELECT spell_id FROM known_recipes WHERE char_id = ?", (char_id,))}
        for spell_id in sorted(old - spell_ids):
            self.conn.execute("DELETE FROM known_recipes WHERE char_id = ? AND spell_id = ?", (char_id, spell_id))
        self.conn.executemany("INSERT INTO known_recipes(char_id, spell_id) VALUES(?, ?)",
                              [(char_id, spell_id) for spell_id in sorted(spell_ids - old)])
        return old ^ spell_ids

    def upsert_recipe_cooldown(self, char_id: str, spell_id: int, ready_at_ms: int, source: str,
                               observed_ms: int) -> bool:
        """Store when a character can use a cooldown spell again; the newer observation wins (SPEC §3.4F.3, CD31).

        Args:
            char_id: "Name-Realm".
            spell_id: The catalog spell.
            ready_at_ms: When it is ready, UTC ms.
            source: "g" (the game reported it) or "c" (the addon saw the cast).
            observed_ms: When that was learned, UTC ms.

        Returns:
            True when the row was inserted or changed; a row no newer than the stored one changes nothing.
        """
        row = {"char_id": char_id, "spell_id": spell_id, "ready_at_ms": ready_at_ms, "source": source,
               "observed_ms": observed_ms}
        merge = {c: f"excluded.{c}" for c in ("ready_at_ms", "source", "observed_ms")}
        return self._upsert("recipe_cooldowns", row, ("char_id", "spell_id"), merge,
                            "excluded.observed_ms > recipe_cooldowns.observed_ms")

    def add_vendor_reagent(self, key: int) -> bool:
        """Record an item a merchant was seen selling; add-only.

        Args:
            key: AHF item key.

        Returns:
            True when it was new.
        """
        return self._upsert("vendor_reagents", {"key": key}, ("key",), {})

    def _replace_rows(self, table: str, scope: dict[str, object], columns: tuple[str, ...],
                      rows: dict[tuple, int], extra: dict[str, object] | None = None) -> set[int]:
        """Replace every row of one scope (a character's place, a recipe) with new rows.

        Args:
            table: Table name (trusted, from code).
            scope: Column -> value that selects the rows replaced.
            columns: The row columns; the first is the item key and the last the quantity.
            rows: Row key (every column but the last) -> quantity.
            extra: Column -> value written on every new row but not compared (e.g. `seen`).

        Returns:
            Item keys whose rows were added, removed or changed.
        """
        where, params = " AND ".join(f"{c} = ?" for c in scope), list(scope.values())
        old = {tuple(r[:-1]): r[-1]
               for r in self.conn.execute(f"SELECT {', '.join(columns)} FROM {table} WHERE {where}", params)}
        if old == rows:
            return set()
        extra = extra or {}
        names = [*scope, *extra, *columns]
        self.conn.execute(f"DELETE FROM {table} WHERE {where}", params)
        self.conn.executemany(f"INSERT INTO {table}({', '.join(names)}) VALUES({', '.join('?' * len(names))})",
                              [(*params, *extra.values(), *k, n) for k, n in sorted(rows.items())])
        return {k[0] for k, _ in old.items() ^ rows.items()}

    def replace_snapshot(self, char_id: str, location: str, at_ms: int, rows: dict[tuple, int]) -> set[int] | None:
        """Replace one place's snapshot, unless the stored one is as new or newer (SPEC §2.2.1).

        Args:
            char_id: "Name-Realm".
            location: 'bags', 'bank' or 'mail' (table inventory; row key (key, bound 0/1)) or 'auctions'
                (table own_auctions; row key (key, price, stack, band)).
            at_ms: When the snapshot was captured.
            rows: Row key -> units (inventory qty, or auction count).

        Returns:
            Item keys whose rows changed (possibly none), or None when the snapshot was older and not applied.
        """
        if not self._upsert("snapshots", {"char_id": char_id, "location": location, "at": at_ms},
                            ("char_id", "location"), {"at": "excluded.at"}, "excluded.at > snapshots.at"):
            return None
        if location == "auctions":
            changed = self._replace_rows("own_auctions", {"char_id": char_id},
                                         ("key", "price", "stack", "band", "count"), rows, {"seen": at_ms})
            # An unchanged newer snapshot still proves the auctions are up: refresh when they were last seen.
            self.conn.execute("UPDATE own_auctions SET seen = ? WHERE char_id = ?", (at_ms, char_id))
            return changed
        return self._replace_rows("inventory", {"char_id": char_id, "location": location},
                                  ("key", "bound", "qty"), rows)

    def replace_equipment(self, char_id: str, at_ms: int, items: list[tuple[int, int, int, int]]) -> bool:
        """Replace a character's equipped gear, unless the stored snapshot is as new or newer (SPEC §2.2.1, S37).

        Args:
            char_id: "Name-Realm".
            at_ms: When the addon read it, UTC ms.
            items: (slot, key, item id, item level) per worn slot.

        Returns:
            True when stored; False when the stored snapshot is as new or newer. A character wearing nothing keeps
            no row, so any later snapshot replaces nothing and is stored.
        """
        stored = self.conn.execute("SELECT MAX(at) FROM equipment WHERE char_id = ?", (char_id,)).fetchone()[0]
        if stored is not None and stored >= at_ms:
            return False
        self.conn.execute("DELETE FROM equipment WHERE char_id = ?", (char_id,))
        self.conn.executemany("INSERT INTO equipment(char_id, slot, key, item_id, ilvl, at) VALUES(?, ?, ?, ?, ?, ?)",
                              [(char_id, slot, key, item_id, ilvl, at_ms) for slot, key, item_id, ilvl in sorted(items)])
        return True

    def set_auction_ends(self, char_id: str, ends: dict[tuple[int, int, int], int]) -> None:
        """Stamp a character's own-auction groups with their soonest end (S16).

        Args:
            char_id: "Name-Realm".
            ends: (key, stack, band) -> soonest end ms; groups not in it get none.
        """
        self.conn.execute("UPDATE own_auctions SET end_ms = NULL WHERE char_id = ?", (char_id,))
        self.conn.executemany("UPDATE own_auctions SET end_ms = ? WHERE char_id = ? AND key = ? AND stack = ? AND band = ?",
                              [(end, char_id, key, stack, band) for (key, stack, band), end in sorted(ends.items())])

    def upsert_event(self, table: str, row: dict[str, object]) -> bool:
        """Store a captured event by its id (SPEC §5.2 rule 2).

        Posts, purchases and sent mail carry `confirmed`: an attempt is stored with 0, and a later copy with 1
        upgrades it with that copy's fields; a confirmed row is never downgraded. Other events never change once stored.

        Args:
            table: 'posts', 'purchases', 'crafts', 'disenchants', 'auction_mail', 'payouts' or 'mail_sent'.
            row: The table's columns, including event_id (and post_id for posts).

        Returns:
            True when the row was inserted or changed.

        Raises:
            ValueError: Not an event table.
        """
        if table not in ("posts", "purchases", "crafts", "disenchants", "auction_mail", "payouts", "mail_sent"):
            raise ValueError(f"not an event table: {table}")
        key = ("post_id",) if table == "posts" else ("event_id",)
        merge = {c: f"excluded.{c}" for c in row if c not in key} if "confirmed" in row else {}
        return self._upsert(table, row, key, merge, f"excluded.confirmed > {table}.confirmed")

    def record_skip(self, event_id: str, char_id: str, action_id: str, at_ms: int) -> int | None:
        """Keep a skip event, and mark its action skipped if it exists and is still open (SPEC §3.4.1).

        Args:
            event_id: The skip event's id.
            char_id: "Name-Realm".
            action_id: The action skipped, from PortfolioPlan.lua.
            at_ms: When it was skipped.

        Returns:
            The action's item key when an action changed to skipped now, else None.
        """
        self._upsert("skips", {"event_id": event_id, "char_id": char_id, "action_id": action_id, "at": at_ms},
                     ("event_id",), {})
        row = self.conn.execute("SELECT key FROM actions WHERE action_id = ? AND status IN "
                                "('pending', 'late', 'partial', 'missed')", (action_id,)).fetchone()
        if row is None:
            return None
        self.conn.execute("UPDATE actions SET status = 'skipped' WHERE action_id = ?", (action_id,))
        return row[0]

    def add_item_names(self, rows: Iterable[tuple[int, int, str, int, int | None, int | None]]) -> int:
        """Name items AHF's item list doesn't have, and fill vendor prices and classes nobody else gave (SPEC §2.2.1
        itemNames, S13, A92, BZ25).

        An addon-named row has no `updated` time: AHF's /items rows always replace its name, and it never replaces
        theirs. The game's vendor price and class only fill a NULL: AHF's list and the cloud summary win where they
        have one (`upsert_items`, `merge_catalog`), and a price the game filled is marked vendor_src 'game'.

        Args:
            rows: (item key, base item id, name, quality, vendor sell copper or None, item class or None).

        Returns:
            Rows inserted or changed.
        """
        count = 0
        for key, item_id, name, quality, sell, item_class in rows:
            count += self.conn.execute(
                "INSERT INTO items(key, item_id, name, quality, class, vendor_sell, vendor_src) "
                "VALUES (?, ?, ?, ?, ?, ?, CASE WHEN ? IS NULL THEN NULL ELSE 'game' END) ON CONFLICT(key) DO UPDATE SET "
                "name = CASE WHEN items.updated IS NULL THEN excluded.name ELSE items.name END, "
                "quality = CASE WHEN items.updated IS NULL THEN excluded.quality ELSE items.quality END, "
                "class = COALESCE(items.class, excluded.class), "
                "vendor_src = CASE WHEN items.vendor_sell IS NULL AND excluded.vendor_sell IS NOT NULL THEN 'game' "
                "ELSE items.vendor_src END, "
                "vendor_sell = COALESCE(items.vendor_sell, excluded.vendor_sell) "
                "WHERE (items.updated IS NULL AND (items.name IS NOT excluded.name OR items.quality IS NOT excluded.quality)) "
                "OR (items.class IS NULL AND excluded.class IS NOT NULL) "
                "OR (items.vendor_sell IS NULL AND excluded.vendor_sell IS NOT NULL)",
                (key, item_id, name, quality, item_class, sell, sell)).rowcount
        return count

    def upsert_item_rule(self, key: int, rule: str, set_at_ms: int, source: str) -> bool:
        """Store an item rule if it is newer than the stored one; 'none' is a clear (SPEC §3.4.2, O10, O18).

        Args:
            key: AHF item key.
            rule: 'no_buy', 'ignore', 'keep' or 'none'.
            set_at_ms: When it was set.
            source: 'addon' or 'dashboard'.

        Returns:
            True when the row was inserted or changed. Equal times are settled by the rule name, so the
            result doesn't depend on which side was read first.
        """
        row = {"key": key, "rule": rule, "set_at": set_at_ms, "source": source}
        return self._upsert("item_rules", row, ("key",), {c: f"excluded.{c}" for c in ("rule", "set_at", "source")},
                            "excluded.set_at > item_rules.set_at OR "
                            "(excluded.set_at = item_rules.set_at AND excluded.rule > item_rules.rule)")

    def move_character(self, old: str, new: str, ingested_prefix: str) -> set[int]:
        """Move every row of one character id to another (SPEC §2.2.1, RL4: a realm-less id into its real one).

        Each place's snapshot (bags, bank, mail, auctions, equipped gear) is taken whole from whichever id has the newer one,
        the real id on a tie, so an item sold since never comes back. Every other row keyed by a column named
        char_id or to_char moves, the real id's row winning a clash, so a table added later is covered too.
        The real id keeps its own ingestedUntil: the realm-less one is dropped, never taken as a maximum,
        so the pruning handshake still stops before any row set aside (§2.2, §5.2 rule 5).

        Args:
            old: The id to remove, e.g. "Amaya-".
            new: The id to keep, e.g. "Amaya-Grommash".
            ingested_prefix: The meta name prefix of each character's ingestedUntil.

        Returns:
            The item keys of both ids' bags, bank, mail and auctions, for the incremental update.
        """
        keys = {k for (k,) in self.conn.execute("SELECT key FROM inventory WHERE char_id IN (?, ?) UNION "
                                                "SELECT key FROM own_auctions WHERE char_id IN (?, ?)",
                                                (old, new, old, new))}
        for location, at in self.conn.execute("SELECT location, at FROM snapshots WHERE char_id = ? ORDER BY location",
                                              (old,)).fetchall():
            kept = self.conn.execute("SELECT at FROM snapshots WHERE char_id = ? AND location = ?",
                                     (new, location)).fetchone()
            self._drop_snapshot(new if kept is None or at > kept[0] else old, location)
        gear = dict(self.conn.execute("SELECT char_id, MAX(at) FROM equipment WHERE char_id IN (?, ?) GROUP BY char_id",
                                      (old, new)).fetchall())
        if old in gear and new in gear:        # equipped gear: the newer snapshot whole, the real id's on a tie (S38)
            self.conn.execute("DELETE FROM equipment WHERE char_id = ?", (new if gear[old] > gear[new] else old,))
        tables = [t for (t,) in self.conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name")]
        for table in tables:                   # names from sqlite_master, never from input
            for column in [r[1] for r in self.conn.execute(f'PRAGMA table_info("{table}")')]:
                if column in ("char_id", "to_char"):
                    self.conn.execute(f'UPDATE OR IGNORE "{table}" SET "{column}" = ? WHERE "{column}" = ?', (new, old))
                    self.conn.execute(f'DELETE FROM "{table}" WHERE "{column}" = ?', (old,))
        self.conn.execute("DELETE FROM characters WHERE id = ?", (old,))
        self.conn.execute("DELETE FROM meta WHERE name = ?", (ingested_prefix + old,))
        return keys

    FORGET_TABLES = ("professions", "known_recipes", "recipe_cooldowns", "inventory", "own_auctions", "snapshots",
                     "reserves", "manual_rates", "equipment")      # a character's current state; history tables stay (S29)

    def forget_character(self, char_id: str, at_ms: int, ingested_prefix: str, forgotten_prefix: str) -> set[int]:
        """Delete a character's current state and mark it forgotten (SPEC §3.5 POST /api/forget_character, S29).

        Its character row, professions, known recipes, recipe cooldowns, bags, bank, mail and auctions with their
        snapshot times, equipped gear, reserves, manual rates, open positions with their lots, and its ingestedUntil go; its history
        (posts, purchases, crafts, payouts, mail sent, gathering, untracked) stays. Call inside a transaction.

        Args:
            char_id: The character, e.g. "Whoorc-".
            at_ms: Now, UTC ms: the forget time (state/forgotten.py reads the file against it).
            ingested_prefix: The meta name prefix of each character's ingestedUntil.
            forgotten_prefix: The meta name prefix of the forget marks.

        Returns:
            The item keys of its bags, bank, mail and auctions, for the incremental update.
        """
        keys = {k for (k,) in self.conn.execute("SELECT key FROM inventory WHERE char_id = ? UNION "
                                                "SELECT key FROM own_auctions WHERE char_id = ?", (char_id, char_id))}
        self.conn.execute("DELETE FROM position_lots WHERE position_id IN "
                          "(SELECT position_id FROM positions WHERE char_id = ?)", (char_id,))
        self.conn.execute("DELETE FROM positions WHERE char_id = ?", (char_id,))
        for table in self.FORGET_TABLES:            # fixed names, never from input
            self.conn.execute(f'DELETE FROM "{table}" WHERE char_id = ?', (char_id,))
        self.conn.execute("DELETE FROM characters WHERE id = ?", (char_id,))
        self.conn.execute("DELETE FROM meta WHERE name = ?", (ingested_prefix + char_id,))
        self.conn.execute("INSERT INTO meta(name, value) VALUES(?, ?) ON CONFLICT(name) DO UPDATE SET value = excluded.value",
                          (forgotten_prefix + char_id, str(at_ms)))
        return keys

    def forgotten_characters(self, forgotten_prefix: str) -> dict[str, int]:
        """The forget marks (S30).

        Args:
            forgotten_prefix: The meta name prefix of the forget marks.

        Returns:
            Character id -> when it was forgotten, UTC ms.
        """
        return {char_id: int(at) for char_id, at in self.meta_with_prefix(forgotten_prefix).items()}

    def clear_forgotten(self, char_id: str, forgotten_prefix: str) -> None:
        """Drop a character's forget mark: a later login brought it back (S30).

        Args:
            char_id: The character.
            forgotten_prefix: The meta name prefix of the forget marks.
        """
        self.conn.execute("DELETE FROM meta WHERE name = ?", (forgotten_prefix + char_id,))

    def _drop_snapshot(self, char_id: str, location: str) -> None:
        """Delete one place's snapshot of a character: its rows and its time.

        Args:
            char_id: "Name-Realm".
            location: 'bags', 'bank', 'mail' (table inventory) or 'auctions' (table own_auctions).
        """
        if location == "auctions":
            self.conn.execute("DELETE FROM own_auctions WHERE char_id = ?", (char_id,))
        else:
            self.conn.execute("DELETE FROM inventory WHERE char_id = ? AND location = ?", (char_id, location))
        self.conn.execute("DELETE FROM snapshots WHERE char_id = ? AND location = ?", (char_id, location))

    def character_market(self, char_id: str) -> str | None:
        """A stored character's market.

        Args:
            char_id: "Name-Realm".

        Returns:
            The AHF market id, or None when the character or its market is unknown.
        """
        row = self.conn.execute("SELECT market FROM characters WHERE id = ?", (char_id,)).fetchone()
        return row[0] if row else None

    def recipe_item_keys(self, spell_id: int) -> set[int]:
        """Every item a recipe makes or uses, in any profession.

        Args:
            spell_id: The recipe's spell id.

        Returns:
            Product and reagent keys (empty when the recipe is unknown).
        """
        rows = self.conn.execute("SELECT product_key FROM recipes WHERE spell_id = ? AND product_key IS NOT NULL "
                                 "UNION SELECT key FROM reagents WHERE spell_id = ?", (spell_id, spell_id))
        return {r[0] for r in rows}

    def meta_with_prefix(self, prefix: str) -> dict[str, str]:
        """Every meta value whose name starts with a prefix.

        Args:
            prefix: Name prefix, e.g. "savedvars_ingested_until:" (no SQL wildcards needed).

        Returns:
            Name without the prefix -> value.
        """
        rows = self.conn.execute("SELECT name, value FROM meta WHERE substr(name, 1, ?) = ? ORDER BY name",
                                 (len(prefix), prefix))
        return {name[len(prefix):]: value for name, value in rows}
