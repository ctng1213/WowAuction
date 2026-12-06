"""Tests for tools/movers_report.py: the sudden-movers evidence over engine/risers (plan sudden-movers MV2)."""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

import movers_report as rep  # noqa: E402

from ahsync.db.sqlite import Database  # noqa: E402
from ahsync.engine import risers  # noqa: E402
from ahsync.history.hourly_sql import attach_hourly, register_hourly_functions  # noqa: E402

M = "forever.normal.horde.us"
H, DAY = 3_600_000, 86_400_000
D0 = 20_380                               # the history's first day; the step lands on D0 + 20
RISER, FALLER, THIN, SPARSE = 1, 2, 3, 4
APPROVED_UP, APPROVED_DOWN = rep.RISER_VARIANTS[0].name, rep.FALLER_VARIANTS[0].name


def connect(path: Path) -> sqlite3.Connection:
    """The history as the report opens it, plus the old-named views the tests shape it through."""
    conn = sqlite3.connect(path)
    register_hourly_functions(conn)
    attach_hourly(conn)
    return conn


def history(tmp_path: Path) -> Path:
    """32 days: a riser 1g -> 1.30g and a faller 1g -> 70s from day 20, 100 sold a day (100g a day at 1g); a thin
    riser selling 1 a day; an item with 3 closes a day, never evaluated. 50 units listed every hour throughout."""
    path = tmp_path / "history.db"
    db = Database.open(path, 0, None)
    shapes = {RISER: (10_000, 13_000, 100), FALLER: (10_000, 7_000, 100), THIN: (10_000, 13_000, 1),
              SPARSE: (10_000, 13_000, 100)}
    for key, (before, after, sold) in shapes.items():
        hours = range(0, 24, 8) if key == SPARSE else range(24)
        for d in range(32):
            price = before if d < 20 else after
            db.conn.executemany("INSERT INTO candles_h1 VALUES (?,?,?,?,?,?,?,?,?)",
                                [(M, key, (D0 + d) * DAY + h * H, price, price, price, price, 50, "blizzard")
                                 for h in hours])
            db.conn.execute("INSERT INTO volume_d1 (market, key, day, sold, src) VALUES (?,?,?,?,?)",
                            (M, key, D0 + d, sold, "blizzard"))
        db.conn.execute("INSERT INTO items (key, item_id, name) VALUES (?,?,?)", (key, key, f"Item {key}"))
    db.conn.execute("INSERT INTO lifetimes_d1 (market, key, day, src, ended, expired, matched, commodity) "
                    "VALUES (?,?,?,?,0,0,0,1)", (M, FALLER, D0, "blizzard"))
    db.conn.commit()
    db.close()
    return path


def run(path: Path) -> tuple[dict, dict, dict]:
    """measure() with every variant over evaluation days D0 + 18 .. D0 + 30, the riser named."""
    conn = connect(path)
    try:
        return rep.measure(rep.read_items(conn, M), range(D0 + 18, D0 + 31),
                           rep.RISER_VARIANTS + rep.FALLER_VARIANTS, {RISER})
    finally:
        conn.close()


def test_the_approved_riser_enters_once_holds_and_stays_listed(tmp_path):
    tallies, _, _ = run(history(tmp_path))
    t = tallies[(APPROVED_UP, rep.DEFAULT_GATE)]
    # fires on D0+22 (days 20 and 21 at +30% against 1g); 48 h at 1.30g >= 1.10g; day 28 likewise, = the entry
    assert (t.entries, t.items, t.outcomes, t.good, t.bad) == (1, {RISER}, 1, 1, 0)
    assert (t.day7, t.day7_good, t.day7_entry, t.day7_ratios) == (1, 1, 1, [1.0])
    assert sorted(t.listed) == list(range(D0 + 22, D0 + 31))      # held 10 days by D0+30, under the 14-day end


def test_the_gate_keeps_the_thin_riser_out_until_it_is_zero(tmp_path):
    tallies, _, _ = run(history(tmp_path))
    assert tallies[(APPROVED_UP, (0, 0))].items == {RISER, THIN}
    assert tallies[(APPROVED_UP, (20, 50))].items == {RISER}
    assert tallies[(APPROVED_UP, (20, 100))].items == {RISER}       # 100 sold x 1g = 100g
    assert not tallies[(APPROVED_UP, (50, 250))].entries                # 100 sold x 1g is under 250g


def test_the_faller_is_still_down_and_under_its_entry_price_plus_six_percent(tmp_path):
    tallies, splits, _ = run(history(tmp_path))
    t = tallies[(APPROVED_DOWN, rep.DEFAULT_GATE)]
    assert (t.entries, t.outcomes, t.good, t.bad, t.day7_good, t.day7_entry) == (1, 1, 1, 0, 1, 0)
    assert splits[("down commodity", rep.DEFAULT_GATE)].entries == 1
    assert splits[("up gear", rep.DEFAULT_GATE)].entries == 1
    assert splits[("up supply not up", rep.DEFAULT_GATE)].entries == 1


def test_variants_move_the_fire_day_and_restore_the_engine(tmp_path):
    tallies, _, _ = run(history(tmp_path))
    one_day = tallies[("+20%, 1 d, 7 d", rep.DEFAULT_GATE)]
    three_days = tallies[("+20%, 3 d, 7 d", rep.DEFAULT_GATE)]
    assert min(one_day.listed) == D0 + 21 and min(three_days.listed) == D0 + 23
    assert not tallies.get(("+40%, 2 d, 7 d", rep.DEFAULT_GATE), rep.Tally()).entries      # a 30% step
    assert tallies[("-20%, 2 d, no steady test", rep.DEFAULT_GATE)].entries == 1
    assert (risers.MOVER_THRESHOLD_PCT, risers.MOVER_SUSTAIN_DAYS, risers.MOVER_BASELINE_DAYS) == (20, 2, 7)
    assert risers.steady.__name__ == "steady"


def test_a_riser_already_listed_the_day_before_the_first_day_is_not_an_entry(tmp_path):
    conn = connect(history(tmp_path))
    try:
        tallies, _, _ = rep.measure(rep.read_items(conn, M), range(D0 + 23, D0 + 31), rep.RISER_VARIANTS[:1], set())
    finally:
        conn.close()
    t = tallies[(APPROVED_UP, rep.DEFAULT_GATE)]
    assert t.entries == 0 and sorted(t.listed) == list(range(D0 + 23, D0 + 31))   # listed since D0+22, the seed


def test_crossing_the_gate_mid_episode_enters_a_riser_but_not_a_faller(tmp_path):
    path = history(tmp_path)
    conn = connect(path)
    try:
        # both sell 10 a day until D0+22, so at 1g they trade 10g a day on the fire day D0+22; from D0+26 the
        # 7-day mean is 61.4 sold (61g), the first day over 50g (D0+25: 48.6g)
        conn.execute("UPDATE volume_d1 SET sold = 10 WHERE day < ?", (D0 + 22,))
        conn.commit()
        variants = (rep.RISER_VARIANTS[0], rep.FALLER_VARIANTS[0])
        tallies, _, _ = rep.measure(rep.read_items(conn, M), range(D0 + 18, D0 + 31), variants, set())
    finally:
        conn.close()
    up, down = tallies[(APPROVED_UP, rep.DEFAULT_GATE)], tallies[(APPROVED_DOWN, rep.DEFAULT_GATE)]
    assert min(up.listed) == min(down.listed) == D0 + 26
    assert (up.entries, down.entries) == (1, 0)          # the riser joins the list; the faller fired on D0+22


def test_no_48_hour_outcome_past_the_end_of_the_history(tmp_path):
    conn = connect(history(tmp_path))
    try:
        item = next(i for i in rep.read_items(conn, M) if i.key == RISER)
    finally:
        conn.close()
    assert item.end_ms == (D0 + 32) * DAY                              # the last hour is D0+31 23:00
    assert rep.after48(item, D0 + 30) == 13_000                        # D0+30 and D0+31: 48 closes
    assert rep.after48(item, D0 + 31) is None                          # 24 closes, but half the window is missing


def test_an_hour_with_no_units_count_is_left_out_of_the_supply_medians(tmp_path):
    path = history(tmp_path)
    conn = connect(path)
    try:
        conn.execute("UPDATE candles_h1 SET qty = NULL WHERE key = ? AND t % ? < ?", (RISER, DAY, 12 * H))
        conn.commit()
        item = next(i for i in rep.read_items(conn, M) if i.key == RISER)
    finally:
        conn.close()
    assert len(item.units) == len(item.hours) // 2 and {n for _, n in item.units} == {50}


def test_the_supply_split_keeps_an_episode_where_it_entered_when_its_supply_later_rises(tmp_path):
    path = history(tmp_path)
    conn = connect(path)
    try:
        conn.execute("UPDATE candles_h1 SET qty = 500 WHERE key = ? AND t >= ?", (RISER, (D0 + 25) * DAY))
        conn.commit()
        _, splits, _ = rep.measure(rep.read_items(conn, M), range(D0 + 18, D0 + 31), rep.RISER_VARIANTS[:1], set())
    finally:
        conn.close()
    # entered on D0+22 with 50 units (not up); supply up from D0+27 (newest two days at 500) changes no split
    assert splits[("up supply not up", rep.DEFAULT_GATE)].entries == 1
    assert splits[("up supply up 30%+", rep.DEFAULT_GATE)].entries == 0


def test_the_sparse_item_is_never_evaluated(tmp_path):
    tallies, _, _ = run(history(tmp_path))
    assert all(SPARSE not in t.items for t in tallies.values())


def test_the_newest_day_and_the_named_item(tmp_path):
    _, _, kept = run(history(tmp_path))
    newest = sorted((d, k, e.held_days, e.state) for d, k, _, e in kept["newest"])
    assert newest == [("down", FALLER, 10, "holding"), ("up", RISER, 10, "holding")]
    assert [d for d, _ in kept[(RISER, "up")]][0] == D0 + 22


def test_main_writes_the_markdown(tmp_path, capsys):
    path, out = history(tmp_path), tmp_path / "report.md"
    first, last = rep.day_text(D0 + 18), rep.day_text(D0 + 30)
    assert rep.main(["--history", str(path), "--out", str(out), "--first", first, "--last", last,
                     "--item", str(RISER)]) == 0
    text = out.read_text(encoding="utf-8")
    assert "## Risers: the variants" in text and "## Fallers: the gate" in text
    assert f"| Item 1 (1) | up | {rep.day_text(D0 + 22)} | 1.00g | 1.30g | 2 d | holding | yes |" in text
    assert "### Risers: 1" in text and "### Fallers: 1" in text
    assert "| Item 1 | gear | 1.00g | 1.30g | +30% | 10 d | holding | 100 |  |" in text
    assert "wrote" in capsys.readouterr().out


def test_the_default_days_end_on_the_newest_hour(tmp_path):
    conn = connect(history(tmp_path))
    try:
        assert rep.evaluation_days(conn, M, None, None) == range(D0 + 31 - 16, D0 + 32)
    finally:
        conn.close()


def test_money_and_shares_read_as_the_evidence_writes_them():
    assert (rep.money(1466), rep.money(110_000)) == ("14.66s", "11.00g")
    assert (rep.pct(267, 378), rep.pct(0, 0)) == ("267/378 (71%)", "—")
