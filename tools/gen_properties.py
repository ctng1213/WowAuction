"""Generate the LP1 property cases: seeded inputs plus Python's exact results (SPEC §8.7 LP1).

Usage: python tools/gen_properties.py

Writes tests/properties/<module>.json for each ported engine module. The Lua specs
load them (converted by tools/gen_lua_fixtures.py) and must reproduce every result
exactly. tests/ahsync/engine tests regenerate the cases in memory and fail if the
committed file is stale, so re-run this after changing a ported formula.
"""
from __future__ import annotations

import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from dataclasses import asdict  # noqa: E402

from ahsync.engine import craft, disenchant, do_next, sellprob, sizing  # noqa: E402
from ahsync.engine.de_table import DE_TABLE  # noqa: E402
from tests.support.gen import save  # noqa: E402

SEEDS = {"sellprob": 7_402_026, "disenchant": 3_302_026, "craft": 1_102_026, "do_next": 3_011_2026,
         "sizing": 20_261_205}
PER_CALL = 200


def sellprob_cases(seed: int) -> list[dict]:
    """Seeded cases for every ported sellprob function, with Python's result.

    Args:
        seed: The seed.

    Returns:
        [{"call", "args", "result"}, ...], PER_CALL per function, in a fixed order.
    """
    rng = random.Random(seed)
    out = []

    def add(call: str, **args) -> None:
        """Record one case with its Python result."""
        out.append({"call": call, "args": args, "result": getattr(sellprob, call)(**args)})

    for _ in range(PER_CALL):
        add("expected_post", p=rng.random(), qty=rng.randint(1, 200), price=rng.randint(1, 500_000),
            fallback=rng.random() * 5000, deposit=rng.randint(0, 20_000))
        has_history = rng.random() < 0.8
        add("blend", p_queue=rng.random(), tier_sell_through=rng.random() if has_history else None,
            tier_n=rng.randint(0, 60))
        add("with_record", p=rng.random(), sold=rng.randint(0, 12), expired=rng.randint(0, 12),
            weight=rng.choice([1, 2, 4, 8]))
        row = sorted((rng.random() for _ in range(8)), reverse=True)
        add("from_curve", row=row, ahead=rng.random() * 120, ahead_points=list(sellprob.CURVE_AHEAD))
        refresh = rng.randint(0, 2_000_000_000_000)
        add("curve_row", refresh_ms=refresh, now_ms=refresh + rng.randint(0, 72 * 3_600_000))
        add("quantize", p=rng.random())
        add("tier_of", price=rng.randint(1, 100_000), cur_others=rng.choice([None, rng.randint(1, 100_000)]))
    return out


def disenchant_cases(seed: int) -> list[dict]:
    """Seeded cases for the ported disenchant functions, with Python's result.

    `outcomes_for` runs against the real DE_TABLE; the Lua side reads the same rows
    from the generated Data/Disenchant.lua.

    Args:
        seed: The seed.

    Returns:
        [{"call", "args", "result"}, ...].
    """
    rng = random.Random(seed)
    out = []
    for _ in range(PER_CALL * 2):
        outcomes = [[rng.randint(10_000, 20_000), rng.random(), q, q + rng.randint(0, 3)]
                    for q in (rng.randint(1, 3) for _ in range(rng.randint(1, 3)))]
        values = [rng.random() * 50_000 for _ in outcomes]
        out.append({"call": "expected_value", "args": {"outcomes": outcomes, "sell_values": values},
                    "result": disenchant.expected_value(outcomes, values)})
        quality, ilvl, kind = rng.choice([1, 2, 3, 4]), rng.randint(1, 70), rng.choice(["armor", "weapon"])
        row = disenchant.outcomes_for(DE_TABLE, quality, ilvl, kind)
        out.append({"call": "outcomes_for", "args": {"quality": quality, "ilvl": ilvl, "kind": kind},
                    "result": None if row is None else [row[0], [list(o) for o in row[1]]]})
        skill = rng.randint(1, 300)
        best = rng.choice([None, rng.randint(1, 300)])
        out.append({"call": "can_disenchant", "args": {"skill_required": skill, "best_skill": best},
                    "result": disenchant.can_disenchant(skill, best)})
    return out


def craft_cases(seed: int) -> list[dict]:
    """Seeded cases for the ported craft functions (walk_book, fill), with Python's result.

    Args:
        seed: The seed.

    Returns:
        [{"call", "args", "result"}, ...]; fill results as plain dicts.
    """
    rng = random.Random(seed)
    out = []
    for _ in range(PER_CALL * 3):
        book = [[rng.randint(1, 5000), rng.randint(0, 20)] for _ in range(rng.randint(0, 5))]
        qty = rng.randint(0, 40)
        out.append({"call": "walk_book", "args": {"book": book, "qty": qty}, "result": craft.walk_book(book, qty)})
        args = {"need": rng.randint(1, 40), "owned": rng.randint(0, 20), "hold_value": rng.random() * 3000,
                "vendor_price": rng.choice([None, rng.randint(1, 3000)]), "book": book,
                "crafted_cost": rng.choice([None, rng.random() * 3000]), "crafted_gold": rng.random() * 2000}
        f = craft.fill(**args)
        out.append({"call": "fill", "args": args, "result": {
            "cost": f.cost, "gold": f.gold, "used": f.used, "book_taken": list(f.book_taken), "short": f.short}})
    return out


def do_next_row(rng: random.Random, i: int, now: int) -> do_next.Row:
    """One random Do next row: ties in value, sale hour and chance are common on purpose (DN2).

    Args:
        rng: The generator.
        i: Its index (its id).
        now: Now, UTC ms.

    Returns:
        The Row.
    """
    hour = 3_600_000
    net = rng.choice([None, 600.0, 5000.0, 5000.0, 12_345.5, 24_000.0, rng.uniform(-500, 60_000)])
    timed = None
    if net is not None and rng.random() < 0.2:
        planned = rng.randrange(1000, 200_000)
        timed = do_next.Timed("Tue 20:00", planned, rng.choice([None, planned, planned + rng.randrange(0, 30_000)]))
    return do_next.Row(f"r{i:02d}", rng.choice(["A-R", "B-R"]), rng.choice(["buy", "craft", "post", "mail"]),
                       rng.choice(["Linen Cloth", "Silk Cloth", "Iron Bar"]), rng.choice([2589, 4306, 3575]),
                       rng.randrange(1, 40), rng.choice([None, rng.randrange(0, 100_000)]), net,
                       rng.choice([5000.0, 24_000.0, rng.uniform(0, 60_000)]) if net is None else net,
                       rng.choice([None, now + 2 * hour, now + 57 * hour, now + rng.randrange(0, 160) * hour]),
                       rng.choice([None, 0.5, 0.78, 0.8, rng.random()]),
                       rng.choice([now, now + 30 * hour, now - hour]),
                       rng.choice([None, None, None, "Copper Bar in the mail, 11:38"]), "sell Thu 19:00",
                       timed=timed, stock=rng.random() < 0.2)


def do_next_cases(seed: int) -> list[dict]:
    """Seeded lists with Python's order, cut, groups and totals (SPEC §8.7 LP1, DN1-DN10).

    Args:
        seed: The seed.

    Returns:
        [{"call": "build", "args", "result"}, ...], PER_CALL lists.
    """
    rng = random.Random(seed)
    now = 1_728_297_480_000
    out = []
    for _ in range(PER_CALL):
        rows = [do_next_row(rng, i, now) for i in range(rng.randrange(1, 14))]
        positions = [do_next.Row(f"p{i}", rng.choice(["A-R", "B-R"]), "relist", "Linen Cloth", 2589, 5, None, 900.0,
                                 900.0, now, None, now, None, "relist: undercut by 40c", position=True)
                     for i in range(rng.randrange(0, 3))]
        s = do_next.Settings(now, rng.choice([0, 10_000]), 0.15, 0.05, rng.choice([8, 24]))
        cut, min_chance = rng.choice([None, 1, 3, 8, 10]), rng.choice([0.0, 0.5, 0.8])
        d = do_next.build(do_next.merge_positions(rows, positions), s, cut, min_chance)
        ranked = sorted(d.now.rows + d.later.rows, key=do_next.order_key)
        result = {"order": [p.row.row_id for p in ranked], "now": [p.row.row_id for p in d.now.shown],
                  "later": [p.row.row_id for p in d.later.shown], "total": d.total, "hidden": d.hidden,
                  "now_more": do_next.more_line(d.now), "later_more": do_next.more_line(d.later),
                  "whens": [p.when for p in ranked]}
        out.append({"call": "build", "args": {"rows": [asdict(r) for r in rows], "positions": [asdict(p) for p in positions],
                                              "settings": asdict(s), "cut": cut, "min_chance": min_chance},
                    "result": result})
    return out


def sizing_cases(seed: int) -> list[dict]:
    """Seeded cases for the ported sizing functions (sell-all M6), with Python's result.

    Args:
        seed: The seed.

    Returns:
        [{"call", "args", "result"}, ...]; a ladder's rungs as [hours, relists] pairs.
    """
    rng = random.Random(seed)
    out = []
    for _ in range(PER_CALL):
        b, below, share = rng.random() * 400, rng.choice([0, rng.random() * 50, rng.randint(0, 60)]), rng.uniform(0.1, 1)
        out.append({"call": "buyer_cap", "args": {"window_buyers": b, "below": below, "share": share},
                    "result": sizing.buyer_cap(b, below, share)})
        buyer, liquidity = rng.randint(-5, 200), rng.randint(-5, 200)
        out.append({"call": "both_caps", "args": {"buyer": buyer, "liquidity": liquidity},
                    "result": sizing.both_caps(buyer, liquidity)})
        first, most = rng.choice([2, 8, 12, 24, 30, 48]), rng.randint(0, 5)
        out.append({"call": "ladder", "args": {"first_hours": first, "max_relists": most},
                    "result": [[r.hours, r.relists] for r in sizing.ladder(first, most)]})
        units, price, relists, deposit = rng.randint(1, 200), rng.randint(1, 500_000), rng.randint(0, 5), rng.randint(0, 9000)
        out.append({"call": "full_post", "args": {"units": units, "price": price, "relists": relists, "deposit_24h": deposit},
                    "result": sizing.full_post(units, price, relists, deposit)})
        fallback, margin = rng.random() * price, rng.uniform(0, 0.5)
        out.append({"call": "relist_gate", "args": {"units": units, "price": price, "deposit_24h": deposit,
                                                    "fallback": fallback, "max_relists": most, "margin": margin},
                    "result": sizing.relist_gate(units, price, deposit, fallback, most, margin)})
    return out


def build() -> dict[str, tuple[int, list[dict]]]:
    """All property files' contents.

    Returns:
        Module name -> (seed, cases).
    """
    return {
        "sellprob": (SEEDS["sellprob"], sellprob_cases(SEEDS["sellprob"])),
        "disenchant": (SEEDS["disenchant"], disenchant_cases(SEEDS["disenchant"])),
        "craft": (SEEDS["craft"], craft_cases(SEEDS["craft"])),
        "do_next": (SEEDS["do_next"], do_next_cases(SEEDS["do_next"])),
        "sizing": (SEEDS["sizing"], sizing_cases(SEEDS["sizing"])),
    }


def main() -> int:
    """Write every property file.

    Returns:
        Process exit code: 0.
    """
    for name, (seed, generated) in build().items():
        path = save(name, seed, generated)
        print(f"gen_properties: {len(generated)} cases -> {path.relative_to(ROOT).as_posix()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
