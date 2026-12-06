"""Bytes per table and index in a SQLite history, from its b-tree pages (SPEC §2.4 Alerts; the stability watch, BZ79).

Python's sqlite3 has no `dbstat`, so this reads the file's pages itself. A SQLite b-tree is balanced: every leaf is
at the same depth, so only interior pages are read, and their children counted. Overflow pages (a row too long for
its page) and the lock-byte page are not reached from a tree; they are reported together as `other`.

    python tools/history_size_report.py <history.db> [--json]

Read-only: the file is opened as bytes and through a read-only sqlite3 URI.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import struct
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

INTERIOR_INDEX, INTERIOR_TABLE, LEAF_INDEX, LEAF_TABLE = 2, 5, 10, 13
MB = 1_000_000


@dataclass(frozen=True)
class TreeSize:
    """One table's or index's pages."""

    name: str                 # the table or index name; "sqlite_schema" for page 1's tree
    table: str                # the table it belongs to
    interior: int             # interior pages
    leaves: int               # leaf pages

    @property
    def pages(self) -> int:
        """All its pages.

        Returns:
            interior + leaves.
        """
        return self.interior + self.leaves


@dataclass(frozen=True)
class FileSize:
    """A database file's pages, by tree."""

    page_size: int            # bytes per page
    page_count: int           # pages in the file
    freelist: int             # free pages (the file's high-water mark less what is in use)
    trees: list[TreeSize]     # largest first, ties by name

    @property
    def other(self) -> int:
        """Pages no tree reaches and not free: overflow and the lock-byte page.

        Returns:
            The page count.
        """
        return self.page_count - self.freelist - sum(tree.pages for tree in self.trees)


def _page(handle: BinaryIO, number: int, page_size: int) -> bytes:
    """One page's bytes.

    Args:
        handle: The database file, opened for binary reading.
        number: The page number, from 1.
        page_size: Bytes per page.

    Returns:
        The page.
    """
    handle.seek((number - 1) * page_size)
    return handle.read(page_size)


def _children(page: bytes, number: int) -> list[int]:
    """An interior page's child page numbers, the right-most last.

    Args:
        page: The page's bytes.
        number: Its number (page 1's header starts after the 100-byte file header).

    Returns:
        The child page numbers.
    """
    base = 100 if number == 1 else 0
    cells, = struct.unpack_from(">H", page, base + 3)
    right, = struct.unpack_from(">I", page, base + 8)
    pointers = struct.unpack_from(f">{cells}H", page, base + 12)
    return [struct.unpack_from(">I", page, offset)[0] for offset in pointers] + [right]


def _kind(page: bytes, number: int) -> int:
    """A b-tree page's type byte.

    Args:
        page: The page's bytes.
        number: Its number.

    Returns:
        2 or 5 for an interior page, 10 or 13 for a leaf.

    Raises:
        ValueError: The page is not a b-tree page.
    """
    kind = page[100 if number == 1 else 0]
    if kind not in (INTERIOR_INDEX, INTERIOR_TABLE, LEAF_INDEX, LEAF_TABLE):
        raise ValueError(f"page {number} is not a b-tree page (type {kind})")
    return kind


def tree_pages(handle: BinaryIO, root: int, page_size: int) -> tuple[int, int]:
    """Count a b-tree's interior and leaf pages, reading only the interior ones.

    Args:
        handle: The database file, opened for binary reading.
        root: The tree's root page number.
        page_size: Bytes per page.

    Returns:
        (interior pages, leaf pages).
    """
    level, interior = [root], 0
    while True:
        first = _page(handle, level[0], page_size)
        if _kind(first, level[0]) in (LEAF_INDEX, LEAF_TABLE):    # balanced: the whole level is leaves
            return interior, len(level)
        interior += len(level)
        below: list[int] = []
        for number in level:
            below += _children(first if number == level[0] else _page(handle, number, page_size), number)
        level = below


def measure(path: Path) -> FileSize:
    """Every table's and index's pages in a database file.

    Args:
        path: The database. It should have no -wal file holding commits (checkpoint first); the WAL is not read.

    Returns:
        The file's pages, by tree, largest first.
    """
    uri = f"{path.resolve().as_uri()}?mode=ro"
    with sqlite3.connect(uri, uri=True) as conn:
        roots = conn.execute("SELECT name, tbl_name, rootpage FROM sqlite_schema WHERE rootpage > 0").fetchall()
    with path.open("rb") as handle:
        header = handle.read(100)
        page_size, = struct.unpack_from(">H", header, 16)
        page_size = 65536 if page_size == 1 else page_size
        page_count, freelist = struct.unpack_from(">I", header, 28)[0], struct.unpack_from(">I", header, 36)[0]
        trees = [TreeSize("sqlite_schema", "sqlite_schema", *tree_pages(handle, 1, page_size))]
        trees += [TreeSize(name, table, *tree_pages(handle, root, page_size)) for name, table, root in roots]
    return FileSize(page_size, page_count, freelist, sorted(trees, key=lambda t: (-t.pages, t.name)))


def _line(size: FileSize, name: str, table: str, pages: int) -> str:
    """One row of the report.

    Args:
        size: The measured file (its page size and count).
        name: The row's tree name or label.
        table: Its table, or "".
        pages: Its pages.

    Returns:
        The row: name, table, decimal MB and share of the file.
    """
    return f"{name:<40} {table:<24} {pages * size.page_size / MB:>10.1f} {pages / size.page_count:>6.1%}"


def report(size: FileSize) -> str:
    """The sizes as a text table, in decimal MB.

    Args:
        size: The measured file.

    Returns:
        One line per tree of more than one page, then the one-page trees, free and other pages, and the total.
    """
    rows = [f"{'tree':<40} {'table':<24} {'MB':>10} {'share':>6}"]
    small = [tree for tree in size.trees if tree.pages == 1]               # empty or a few rows: one page each
    rows += [_line(size, tree.name, tree.table, tree.pages) for tree in size.trees if tree.pages > 1]
    rows += [_line(size, f"({len(small)} one-page trees)", "", len(small)),
             _line(size, "(free pages)", "", size.freelist), _line(size, "(overflow, lock byte)", "", size.other),
             _line(size, "(file)", "", size.page_count)]
    return "\n".join(rows)


def main(argv: list[str] | None = None) -> int:
    """Print a history's size by table and index.

    Args:
        argv: Command-line arguments; None reads sys.argv.

    Returns:
        The exit code, 0.
    """
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("database", type=Path)
    parser.add_argument("--json", action="store_true", help="print JSON instead of a table")
    args = parser.parse_args(argv)
    size = measure(args.database)
    if args.json:
        print(json.dumps({"page_size": size.page_size, "page_count": size.page_count, "freelist": size.freelist,
                          "other": size.other, "trees": [{"name": t.name, "table": t.table, "interior": t.interior,
                                                          "leaves": t.leaves} for t in size.trees]}, indent=1))
    else:
        print(report(size))
    return 0


if __name__ == "__main__":
    sys.exit(main())
