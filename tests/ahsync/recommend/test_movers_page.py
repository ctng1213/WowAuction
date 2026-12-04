"""recommend/movers_page.py: the facts the Sudden movers page stages (SPEC §3.5; D116, D117, BZ74)."""
from __future__ import annotations

import json
from dataclasses import replace

from ahsync.engine.risers import DAY_MS, DOWN, UP, Mover
from ahsync.history.reads import ItemInfo
from ahsync.intel.contract import ItemIntel, MarketIntelligence
from ahsync.recommend import movers_page as page

M = "forever.normal.horde.us"
DEC2 = 20424                                       # a UTC day number; the page counts from it
BUILT = (DEC2 + 1) * DAY_MS + 9 * 3_600_000
DAYS = (1380, 1399, 1569, 1466, 1431, 1495, 1788, 1881, 1799, 1873, 2268, 2492, 3181, 3405)
DREAMFOIL, ESSENCE, LOTUS, LINEN = 13463, 7080, 13468, 2589


def intel(key: int, movers: tuple = (), sold: float = 20832.0, commodity: bool | None = True) -> ItemIntel:
    """An item of the summary with its records."""
    base = ItemIntel(key, 3140, 10, 0, 3140, 3140, 3000, 3300, 0.5, sold, 0.0, sold, "blizzard", {"blizzard": 7},
                     3140, 1, 0.5, False, 3140.0, 61, 10, 0)
    return replace(base, movers=movers, commodity=commodity)


def riser() -> Mover:
    """Dreamfoil's record (D115)."""
    return Mover(UP, 1466, 3405, 3405, 8, "rising", 3395, 2551, DAYS)


class FakeDb:
    """The recipes' products and the local observations."""

    def __init__(self, products=None, observed=None):
        """Products by key; observed hours by source."""
        self.products, self.observed, self.asked = products or {}, observed or {}, []

    def recipe_professions(self):
        """Product key -> professions."""
        return self.products

    def observed_hours(self, market, from_hour, to_hour):
        """Hours per source within the window, as history/reads does."""
        self.asked.append((market, from_hour, to_hour))
        return {s: [h for h in hours if from_hour <= h <= to_hour] for s, hours in self.observed.items()}


def summary(items: dict, schema: int = 19, coverage=(((DEC2 - 25) * 24, (DEC2 + 1) * 24 + 8),)) -> MarketIntelligence:
    """A published summary."""
    return MarketIntelligence(M, BUILT, BUILT, 4, items, schema, coverage=coverage)


def write_catalog(tmp_path, rows) -> object:
    """A Gathering catalog file."""
    path = tmp_path / "gathering_catalog.json"
    path.write_text(json.dumps({"version": 1, "items": rows}), encoding="utf-8")
    return path


def catalog_row(key: int, name: str, category: str, source: str) -> dict:
    """One catalog row with one source."""
    found = {"type": source, "skill": 1} | ({"profession": category} if source == "node" else {})
    return {"key": key, "name": name, "categories": [category], "sources": [found]}


def test_D117_the_page_tags_from_the_catalog_and_the_recipes_table(tmp_path):
    path = write_catalog(tmp_path, [catalog_row(DREAMFOIL, "Dreamfoil", "Herbalism", "node"),
                                    catalog_row(ESSENCE, "Essence of Water", "Monster", "monster")])
    stats = {DREAMFOIL: intel(DREAMFOIL, (riser(),)), ESSENCE: intel(ESSENCE, (riser(),)),
             LOTUS: intel(LOTUS, (riser(),)), LINEN: intel(LINEN)}
    items = {DREAMFOIL: ItemInfo(DREAMFOIL, "Dreamfoil", 1, 54, 7, None, 30, 20)}
    body = page.movers_page(FakeDb({ESSENCE: ("Alchemy",)}), summary(stats), stats, items, BUILT, path)
    rows = {r["key"]: r for r in body[UP]["rows"]}
    assert rows[DREAMFOIL]["tags"] == ["Herbalism"] and rows[DREAMFOIL]["name"] == "Dreamfoil"
    assert rows[ESSENCE]["tags"] == ["Monster", "Alchemy"] and rows[LOTUS]["tags"] == ["Other"]
    assert rows[LOTUS]["name"] == f"item {LOTUS}" and LINEN not in rows       # no tag is inferred from the class
    assert body["carried"] and body["through_day"] == DEC2 and body[UP]["short"] is None


def test_D117_an_unreadable_catalog_leaves_every_item_untagged_by_it(tmp_path):
    assert page.catalog_categories(tmp_path / "none.json") == {}
    stats = {DREAMFOIL: intel(DREAMFOIL, (riser(),))}
    body = page.movers_page(FakeDb(), summary(stats), stats, {}, BUILT, tmp_path / "none.json")
    assert body[UP]["rows"][0]["tags"] == ["Other"]


def test_D116_a_cloud_summary_counts_its_days_from_its_coverage():
    assert page.history_days(FakeDb(), summary({}, coverage=(((DEC2 - 5) * 24 + 18, DEC2 * 24 + 23),)), DEC2) == 6
    assert page.history_days(FakeDb(), summary({}), DEC2) == 26


def test_D116_a_desktop_summary_counts_its_days_from_the_local_observations():
    db = FakeDb(observed={"local": [(DEC2 - 5) * 24 + 20, DEC2 * 24 + 3], "ahf": [(DEC2 - 4) * 24]})
    assert page.history_days(db, summary({}, coverage=()), DEC2) == 6
    assert db.asked == [(M, (DEC2 - 12) * 24, (DEC2 + 1) * 24 - 1)]       # the 13 days a faller needs
    assert page.history_days(FakeDb(), summary({}, coverage=()), DEC2) == 0


def test_BZ74_a_schema_18_summary_stages_no_movers(tmp_path):
    stats = {DREAMFOIL: intel(DREAMFOIL, (riser(),))}
    old = page.movers_page(FakeDb(), summary(stats, schema=18), stats, {}, BUILT, tmp_path / "none.json")
    assert not old["carried"] and old[UP]["rows"] == [] and old[DOWN]["rows"] == []
