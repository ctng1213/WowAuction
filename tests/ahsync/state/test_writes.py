"""Tests for ahsync/store/ingest_writes.py: the SavedVariables upserts (SPEC §2.2.1, §3.2)."""
from __future__ import annotations

import pytest

from ahsync.db.sqlite import Database
from tests.support.fake_clock import FakeClock
from tests.support.fake_transport import DEFAULT_MARKET

MARKET = DEFAULT_MARKET


@pytest.fixture
def db(tmp_path):
    """A fresh database."""
    database = Database.open(tmp_path / "ahsync.db", FakeClock().now_ms(), None)
    yield database
    database.close()


def test_savepoint_undoes_only_the_failing_rows_writes(db):
    with db.transaction():
        db.add_vendor_reagent(2320)
        with pytest.raises(ValueError):
            with db.savepoint():
                db.add_vendor_reagent(2321)
                raise ValueError("bad row")
        db.add_vendor_reagent(2324)
    assert [r[0] for r in db.conn.execute("SELECT key FROM vendor_reagents ORDER BY key")] == [2320, 2324]


def test_add_only_writes_report_whether_the_row_was_new(db):
    assert db.add_vendor_reagent(2320) and not db.add_vendor_reagent(2320)


def test_professions_and_known_recipes_are_replaced_whole_reporting_changes(db):
    assert db.replace_professions("A-R", {"Mining": (60, 75), "Cooking": (1, 75)})
    assert not db.replace_professions("A-R", {"Mining": (60, 75), "Cooking": (1, 75)})
    assert db.replace_professions("A-R", {"Mining": (61, 75)})
    assert db.conn.execute("SELECT profession, skill, max_skill FROM professions").fetchall() == [("Mining", 61, 75)]
    assert db.replace_known_recipes("A-R", {1, 2}) == {1, 2}
    assert db.replace_known_recipes("A-R", {2, 3}) == {1, 3}
    assert db.replace_known_recipes("A-R", {2, 3}) == set()
    assert db.character_updated("A-R") is None


def test_replace_snapshot_applies_only_newer_snapshots_and_reports_changed_keys(db):
    assert db.replace_snapshot("A-R", "bags", 10, {(2589, 0): 20, (6948, 1): 1}) == {2589, 6948}
    assert db.replace_snapshot("A-R", "bags", 10, {(2589, 0): 5}) is None          # not newer
    assert db.replace_snapshot("A-R", "bags", 11, {(2589, 0): 20, (6948, 1): 1}) == set()
    assert db.replace_snapshot("A-R", "bags", 12, {(2589, 0): 19, (6948, 1): 1}) == {2589}
    assert db.replace_snapshot("A-R", "auctions", 5, {(2857, 4100, 5, 3): 2}) == {2857}
    assert db.conn.execute("SELECT key, qty FROM inventory").fetchall() == [(2589, 19), (6948, 1)]
    assert db.conn.execute("SELECT count, seen FROM own_auctions").fetchall() == [(2, 5)]
    assert db.replace_snapshot("A-R", "auctions", 9, {(2857, 4100, 5, 3): 2}) == set()   # same auctions, seen later
    assert db.conn.execute("SELECT count, seen FROM own_auctions").fetchall() == [(2, 9)]
    assert db.replace_snapshot("A-R", "auctions", 7, {(2857, 4100, 5, 3): 2}) is None    # older: seen stays
    assert db.conn.execute("SELECT seen FROM own_auctions").fetchall() == [(9,)]


def test_upsert_event_rejects_other_tables_and_never_changes_unconfirmable_events(db):
    with pytest.raises(ValueError):
        db.upsert_event("items", {})
    row = {"event_id": "A-R:1000:0", "char_id": "A-R", "spell_id": 2663, "count": 1, "at": 1000}
    assert db.upsert_event("crafts", row)
    assert not db.upsert_event("crafts", row | {"count": 9})
    assert db.conn.execute("SELECT count FROM crafts").fetchall() == [(1,)]


def test_item_rule_ties_are_settled_by_rule_name_whatever_the_order(db):
    db.upsert_item_rule(1, "ignore", 5, "addon")
    assert db.upsert_item_rule(1, "keep", 5, "dashboard")
    assert not db.upsert_item_rule(1, "ignore", 5, "addon")
    assert not db.upsert_item_rule(1, "no_buy", 4, "addon")
    assert db.conn.execute("SELECT rule, set_at, source FROM item_rules").fetchall() == [("keep", 5, "dashboard")]


def test_character_market_and_recipe_item_keys_lookups(db):
    assert db.character_market("A-R") is None and db.recipe_item_keys(2663) == set()
    db.upsert_character({"id": "A-R", "name": "A", "realm": "R", "faction": "Horde", "market": MARKET,
                         "class": "MAGE", "level": 1, "gold": 0, "updated": 1})
    db.upsert_recipe({"profession": "Blacksmithing", "spell_id": 2663, "product_key": 6217, "yield_min": 1,
                      "yield_max": 1, "skill_req": None, "cooldown_s": None}, {(2840,): 2})
    assert db.character_market("A-R") == MARKET and db.recipe_item_keys(2663) == {6217, 2840}


def seed_two_characters(db: Database, t: int) -> None:
    """S29: Whoorc- with a full current state and some history, and Missus- with the same bags."""
    rows = {
        "characters": [("Whoorc-", "Whoorc", "", "Horde", MARKET, "SHAMAN", 60, 500_000, t),
                       ("Missus-", "Missus", "", "Horde", MARKET, "SHAMAN", 60, 10_000, t)],
        "professions": [("Whoorc-", "Alchemy", 300, 300)],
        "known_recipes": [("Whoorc-", 17187), ("Whoorc-", 17559)],
        "recipe_cooldowns": [("Whoorc-", 17187, t + 3_600_000, "g", t)],
        "inventory": [("Whoorc-", "bags", 13423, 131, 0), ("Whoorc-", "mail", 6371, 40, 0),
                      ("Missus-", "bags", 13423, 131, 0)],
        "own_auctions": [("Whoorc-", 13444, 1000, 5, 2, 1, t, None)],
        "snapshots": [("Whoorc-", "bags", t), ("Whoorc-", "mail", t), ("Whoorc-", "auctions", t), ("Missus-", "bags", t)],
        "reserves": [("Whoorc-", 13463, 10, t, "addon")],
        "manual_rates": [("Whoorc-", 13463, 12, t)],
        "position_lots": [("Whoorc-:1:0", "Whoorc-:1:0", 5, 100, t)],
        "crafts": [("Whoorc-:2:0", "Whoorc-", 17187, 1, None, t, None, None)],
    }
    with db.transaction():
        for table, values in rows.items():
            marks = ",".join("?" * len(values[0]))
            db.conn.executemany(f"INSERT INTO {table} VALUES ({marks})", values)
        db.conn.execute("INSERT INTO positions(position_id, char_id, key, state, opened_at, units, units_left, cost_total, "
                        "cost_left) VALUES ('Whoorc-:1:0', 'Whoorc-', 13444, 'posted', ?, 5, 5, 500, 500)", (t,))
        for n in range(3):
            db.conn.execute("INSERT INTO posts(post_id, char_id, key, at) VALUES (?, 'Whoorc-', 13444, ?)", (f"p{n}", t))
        db.conn.execute("INSERT INTO meta(name, value) VALUES ('ingested:Whoorc-', ?), ('ingested:Missus-', ?)", (t, t))


def test_S29_forgetting_a_character_deletes_its_current_state_and_keeps_its_history(db):
    t = 1_796_000_000_000
    seed_two_characters(db, t)
    with db.transaction():
        dirty = db.forget_character("Whoorc-", t + 3_600_000, "ingested:", "forgot:")
    for table in db.FORGET_TABLES + ("positions",):
        assert db.conn.execute(f"SELECT count(*) FROM {table} WHERE char_id = 'Whoorc-'").fetchone()[0] == 0, table
    assert db.conn.execute("SELECT count(*) FROM position_lots").fetchone()[0] == 0
    assert [r[0] for r in db.conn.execute("SELECT id FROM characters")] == ["Missus-"]
    assert db.get_meta("ingested:Whoorc-") is None and db.get_meta("ingested:Missus-") == str(t)
    assert db.forgotten_characters("forgot:") == {"Whoorc-": t + 3_600_000}
    assert db.conn.execute("SELECT count(*) FROM posts WHERE char_id = 'Whoorc-'").fetchone()[0] == 3     # history
    assert db.conn.execute("SELECT count(*) FROM crafts WHERE char_id = 'Whoorc-'").fetchone()[0] == 1
    assert db.conn.execute("SELECT char_id, qty FROM inventory WHERE key = 13423").fetchall() == [("Missus-", 131)]
    assert dirty == {13423, 6371, 13444}
    with db.transaction():
        db.clear_forgotten("Whoorc-", "forgot:")
    assert db.forgotten_characters("forgot:") == {}


def test_S38_forgetting_a_character_deletes_its_gear_and_a_fold_keeps_the_newer_snapshot_whole(db):
    t, real, bare = 1_760_000_000_000, "Amaya-Grommash", "Amaya-"
    gear = "SELECT char_id, slot, key, at FROM equipment ORDER BY char_id, slot"
    with db.transaction():
        db.replace_equipment(real, t, [(7, 2852, 2852, 1), (10, 6585, 6585, 18)])
        db.forget_character(real, t + 1, "ingested:", "forgot:")
    assert db.conn.execute(gear).fetchall() == []
    for real_at, bare_at, kept in ((t, t + 1, [(real, 10, 6585, t + 1)]),                    # the realm-less one newer
                                   (t + 1, t, [(real, 7, 2852, t + 1), (real, 8, 2853, t + 1)]),   # the real one newer
                                   (t, t, [(real, 7, 2852, t), (real, 8, 2853, t)])):          # a tie: the real one
        with db.transaction():
            db.conn.execute("DELETE FROM equipment")
            db.replace_equipment(real, real_at, [(7, 2852, 2852, 1), (8, 2853, 2853, 1)])
            db.replace_equipment(bare, bare_at, [(10, 6585, 6585, 18)])
            db.move_character(bare, real, "ingested:")
        assert db.conn.execute(gear).fetchall() == kept
    with db.transaction():
        db.conn.execute("DELETE FROM equipment")
        db.replace_equipment(bare, t, [(10, 6585, 6585, 18)])
        db.move_character(bare, real, "ingested:")
    assert db.conn.execute(gear).fetchall() == [(real, 10, 6585, t)]                         # only the realm-less one
