"""tools/history_size_report.py: bytes per table and index, from the file's b-tree pages."""
from __future__ import annotations

import sqlite3

from tools.history_size_report import main, measure


def make_db(path, rows: int, blob_bytes: int = 0, delete_from: int | None = None) -> None:
    """A small-page database: a rowid table with an index, a WITHOUT ROWID table, optional big rows and deletions."""
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA page_size = 512")
    conn.execute("CREATE TABLE candles(key INTEGER, t INTEGER, close INTEGER, PRIMARY KEY(key, t)) WITHOUT ROWID")
    conn.execute("CREATE TABLE notes(id INTEGER PRIMARY KEY, body TEXT)")
    conn.execute("CREATE INDEX notes_body ON notes(body)")
    conn.executemany("INSERT INTO candles VALUES (?, ?, ?)", [(k % 97, k, k * 3) for k in range(rows)])
    conn.executemany("INSERT INTO notes(body) VALUES (?)", [(f"note {k:06d}",) for k in range(rows // 4)])
    if blob_bytes:
        conn.execute("INSERT INTO notes(body) VALUES (?)", ("x" * blob_bytes,))
    if delete_from is not None:
        conn.execute("DELETE FROM candles WHERE t >= ?", (delete_from,))
    conn.commit()
    conn.close()


def pragmas(path) -> tuple[int, int, int]:
    """SQLite's own page size, page count and free-list count."""
    conn = sqlite3.connect(path)
    try:
        return tuple(conn.execute(f"PRAGMA {name}").fetchone()[0] for name in ("page_size", "page_count",
                                                                               "freelist_count"))
    finally:
        conn.close()


def test_every_page_is_a_trees_or_free_when_no_row_overflows(tmp_path):
    path = tmp_path / "h.db"
    make_db(path, 20_000, delete_from=15_000)
    size = measure(path)
    assert (size.page_size, size.page_count, size.freelist) == pragmas(path)
    assert size.freelist > 0                                       # the deleted rows' pages
    assert size.other == 0                                         # the walk reached every page in use
    candles = next(t for t in size.trees if t.name == "candles")
    assert candles.interior >= 2 and candles.leaves > 100          # a tree three levels deep
    assert size.trees[0].name == "candles"                         # largest first
    assert {t.name: t.table for t in size.trees}["notes_body"] == "notes"


def test_overflow_pages_are_counted_apart_from_the_trees(tmp_path):
    plain, big = tmp_path / "plain.db", tmp_path / "big.db"
    make_db(plain, 2_000)
    make_db(big, 2_000, blob_bytes=20_000)
    assert measure(plain).other == 0
    assert measure(big).other >= 20_000 // 512 * 2 - 4             # the long row, in the table and in its index


def test_the_report_prints_each_tree_and_the_file(tmp_path, capsys):
    path = tmp_path / "h.db"
    make_db(path, 5_000)
    assert main([str(path)]) == 0
    out = capsys.readouterr().out
    assert "candles" in out and "notes_body" in out and "(file)" in out and "(free pages)" in out
    assert "one-page trees" in out
    assert main([str(path), "--json"]) == 0
    assert '"page_size": 512' in capsys.readouterr().out
