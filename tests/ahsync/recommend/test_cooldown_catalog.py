"""Tests for ahsync/recommend/cooldown_catalog.py: the catalog file read for the planner (SPEC §3.4F.1, §3.4F.10)."""
from __future__ import annotations

from ahsync.recommend.cooldown_catalog import CATALOG_PATH, catalog_by_spell, read_catalog


def test_the_planner_reads_the_shipped_catalog_by_spell_and_nothing_from_a_missing_file(tmp_path):
    by_spell = catalog_by_spell()
    assert len(by_spell) == len(read_catalog(CATALOG_PATH)[0]) == 15
    assert (by_spell[17561].cooldown_s, by_spell[17561].group) == (86400, "transmute")
    assert catalog_by_spell(tmp_path / "missing.json") == {}                  # no catalog: no cooldown, as before
