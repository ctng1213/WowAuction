"""Tests for ahsync/engine/do_next.py: the Do next list (SPEC §3.4D.11; shared scenarios tests/scenarios/do_next.json)."""
from __future__ import annotations

import json
import random
from pathlib import Path

import pytest

from ahsync.engine import do_next
from ahsync.engine.do_next import Row, Settings, Timed, build, merge_positions, order_key
from ahsync.engine.views import round_half_up
from tests.support import do_next_world as w

SHARED = json.loads((Path(__file__).resolve().parents[3] / "tests" / "scenarios" / "do_next.json")
                    .read_text(encoding="utf-8"))


def row_of(d: dict) -> Row:
    """A Row from the scenario file.

    Args:
        d: Its fields.

    Returns:
        The Row.
    """
    return Row(**{**d, "timed": Timed(**d["timed"]) if d["timed"] else None})


def run(a: dict) -> do_next.DoNext:
    """Build one scenario's list.

    Args:
        a: The scenario's args.

    Returns:
        The DoNext.
    """
    rows = merge_positions([row_of(r) for r in a["rows"]], [row_of(r) for r in a.get("positions", [])])
    return build(rows, Settings(**a["settings"]), a["cut"], a["min_chance"])


def check(d: do_next.DoNext, expect: dict, why: str) -> None:
    """Compare a list with a scenario's expectations; only the keys it names are checked.

    Args:
        d: The list.
        expect: The expectations.
        why: The scenario's why, for the message.
    """
    ranked = sorted(d.now.rows + d.later.rows, key=order_key)
    by_id = {p.row.row_id: p for p in ranked}
    got = {"order": [p.row.row_id for p in ranked], "now": [p.row.row_id for p in d.now.shown],
           "later": [p.row.row_id for p in d.later.shown], "now_header": do_next.group_header(d.now),
           "later_header": do_next.group_header(d.later), "now_more": do_next.more_line(d.now),
           "later_more": do_next.more_line(d.later), "total": d.total, "hidden": d.hidden,
           "adjusted": {i: round_half_up(by_id[i].adjusted) for i in expect.get("adjusted", {})},
           "placed": {i: {"now": by_id[i].now, "net": None if by_id[i].net is None else round_half_up(by_id[i].net),
                          "cost": by_id[i].cost, "when": by_id[i].when, "why": by_id[i].why}
                      for i in expect.get("placed", {})}}
    for key, value in expect.items():
        assert got[key] == value, f"{key}: {why}"


@pytest.mark.parametrize("s", SHARED, ids=lambda s: f"{s['id']} {s['name']}")
def test_shared_do_next_scenarios(s):
    a = s["args"]
    if s["call"] == "build":
        check(run(a), s["expect"], s["why"])
        return
    params = list(a["params"])
    if a["fn"] == "bottom_line" and params[3] is not None:
        params[3] = tuple(params[3])
    assert getattr(do_next, a["fn"])(*params) == s["expect"], s["why"]


def test_DN2_the_order_is_the_same_for_any_input_order():
    rows = w.amaya() + w.brugan()
    first = [p.row.row_id for p in sorted((do_next.place(r, w.settings()) for r in rows), key=order_key)]
    rng = random.Random(20261130)
    for _ in range(20):
        rng.shuffle(rows)
        d = build(rows, w.settings(), None)
        assert [p.row.row_id for p in sorted(d.now.rows + d.later.rows, key=order_key)] == first


def test_DN10_the_cut_min_chance_and_details_change_no_total_and_no_row():
    rows = merge_positions(w.amaya() + w.brugan(), [w.KIT_POSITION])
    rng = random.Random(7)
    base = build(rows, w.settings(), None)
    ids = {p.row.row_id for p in base.now.rows + base.later.rows}
    for _ in range(30):
        cut, chance = rng.choice([None, 1, 3, 8, 10]), rng.choice([0.0, 0.5, 0.8, 0.9, 1.0])
        d = build(rows, w.settings(), cut, chance)
        assert d.total == base.total == d.now.total + d.later.total
        assert {p.row.row_id for p in d.now.rows + d.later.rows} == ids              # every row exactly once
        for g in (d.now, d.later):
            assert g.total == sum(do_next.shown_net(p) for p in g.rows)
            shown = {p.row.row_id for p in g.shown}
            assert g.more == len([p for p in g.rows if p.row.row_id not in shown
                                  and not (p.row.chance is not None and p.row.chance < chance)])
        assert len(d.now.shown) + len(d.later.shown) <= (cut if cut is not None else len(ids))


def test_a_mail_adds_nothing_to_any_total():
    mail = [r for r in w.amaya() if r.action == "mail"]
    d = build(mail, w.settings(), 8)
    assert d.total == 0 and d.now.total == 0 and do_next.group_header(d.now) == "1 action · 0c"


def test_the_committed_property_cases_are_fresh():
    import tools.gen_properties as gen
    path = Path(__file__).resolve().parents[3] / "tests" / "properties" / "do_next.json"
    seed = gen.SEEDS["do_next"]
    fresh = gen.do_next_cases(seed)
    assert json.loads(path.read_text(encoding="utf-8")) == json.loads(json.dumps({"seed": seed, "cases": fresh})), \
        "tests/properties/do_next.json is stale: run python tools/gen_properties.py"
