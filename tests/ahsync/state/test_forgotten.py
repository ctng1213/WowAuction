"""Tests for ahsync/state/forgotten.py and its use in the importer: a forgotten character's stale record (S30)."""
from __future__ import annotations

import pytest

from ahsync.db.sqlite import Database
from ahsync.state.forgotten import FORGOTTEN_PREFIX, drop_forgotten
from ahsync.state.importer import INGESTED_UNTIL_PREFIX, apply_data
from ahsync.state.savedvars import read_ahprofit
from tests.support.fake_clock import FakeClock
from tests.support.savedvars_builder import REALMS, savedvars_text

T = 1_796_000_000_000
HOUR = 3_600_000


@pytest.fixture
def db(tmp_path):
    database = Database.open(tmp_path / "ahsync.db", FakeClock().now_ms(), None)
    yield database
    database.close()


def shaman(name: str, updated: int) -> dict:
    """A realm-less level 60 Shaman's character row."""
    return {"name": name, "realm": "", "faction": "Horde", "class": "SHAMAN", "level": 60, "gold": 100, "updated": updated}


def the_file(whoorc_updated: int, whoorc_bags: str) -> dict:
    """The addon's file: Missus- and the old Whoorc- record, each with bags, a known recipe and an event."""
    return {"characters": {"Missus-": shaman("Missus", T + HOUR), "Whoorc-": shaman("Whoorc", whoorc_updated)},
            "professions": {"Whoorc-": {"Alchemy": {"skill": 300, "max": 300}},
                            "Missus-": {"Alchemy": {"skill": 300, "max": 300}}},
            "knownRecipes": {"Whoorc-": "17187", "Missus-": "17187"},
            "inventory": {"Whoorc-": {"bags": whoorc_bags, "bagsAt": whoorc_updated},
                          "Missus-": {"bags": "13423,131,0", "bagsAt": T + HOUR}},
            "scans": [{"id": f"Whoorc-:{T - HOUR}:0", "char": "Whoorc-", "at": T - HOUR, "kind": "partial", "coverage": 0.5,
                       "rows": "13423,100,5,1,1"}],
            "events": [{"id": f"Whoorc-:{T - HOUR}:1", "type": "craft", "char": "Whoorc-", "at": T - HOUR,
                        "spell": 17187, "count": 1},
                       {"id": f"Missus-:{T + HOUR}:0", "type": "craft", "char": "Missus-", "at": T + HOUR,
                        "spell": 17187, "count": 1}]}


def rows(db: Database, sql: str) -> list:
    """A query's rows."""
    return db.conn.execute(sql).fetchall()


def test_S30_a_forgotten_characters_stale_record_is_skipped_and_a_later_login_brings_it_back(db):
    db.set_meta(FORGOTTEN_PREFIX + "Whoorc-", str(T + HOUR))
    apply_data(db, read_ahprofit(savedvars_text(the_file(T, "13423,131,0"))), REALMS, T + 2 * HOUR)
    assert rows(db, "SELECT id FROM characters") == [("Missus-",)]
    for table in ("professions", "known_recipes", "inventory", "snapshots", "crafts"):     # scans: drop_forgotten's test
        assert rows(db, f"SELECT count(*) FROM {table} WHERE char_id = 'Whoorc-'") == [(0,)], table
    assert rows(db, "SELECT count(*) FROM crafts WHERE char_id = 'Missus-'") == [(1,)]           # Missus as usual
    assert db.get_meta(FORGOTTEN_PREFIX + "Whoorc-") == str(T + HOUR)                            # the mark stays
    assert db.get_meta(INGESTED_UNTIL_PREFIX + "Whoorc-") is None
    apply_data(db, read_ahprofit(savedvars_text(the_file(T + 2 * HOUR, "13423,5,0"))), REALMS, T + 3 * HOUR)
    assert db.get_meta(FORGOTTEN_PREFIX + "Whoorc-") is None                                     # a later login
    assert rows(db, "SELECT qty FROM inventory WHERE char_id = 'Whoorc-'") == [(5,)]
    assert rows(db, "SELECT id FROM characters ORDER BY id") == [("Missus-",), ("Whoorc-",)]
    assert rows(db, "SELECT count(*) FROM crafts WHERE char_id = 'Whoorc-'") == [(1,)]


def test_S30_every_section_of_a_still_forgotten_id_is_left_out_and_nothing_else():
    data = read_ahprofit(savedvars_text(the_file(T, "13423,131,0")))
    same, back = drop_forgotten(data, {})
    assert same is data and back == frozenset()
    kept, back = drop_forgotten(data, {"Whoorc-": T + HOUR, "Gone-": T})
    assert back == frozenset()
    for section in ("characters", "professions", "known_recipes", "inventories", "events"):
        assert {r.char_id for r in getattr(kept, section)} == {"Missus-"}, section
    assert (len(data.scans), kept.scans) == (1, ())
    _, back = drop_forgotten(data, {"Whoorc-": T - 1})                       # updated after the forget: back
    assert back == frozenset({"Whoorc-"})


def test_S38_a_forgotten_characters_gear_in_a_stale_file_is_skipped(db):
    db.set_meta(FORGOTTEN_PREFIX + "Whoorc-", str(T + HOUR))
    table = the_file(T, "13423,131,0") | {"equipment": {"Whoorc-": {"at": T, "items": "1,9999,60"},
                                                         "Missus-": {"at": T + HOUR, "items": "5,6585,18"}}}
    apply_data(db, read_ahprofit(savedvars_text(table)), REALMS, T + 2 * HOUR)
    assert rows(db, "SELECT char_id, slot, key FROM equipment") == [("Missus-", 5, 6585)]
