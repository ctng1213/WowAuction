"""The calibration statistics: the same numbers from the real market's raw or a simulated run's (plan sim-profiles.md M2).

A world is trusted for a sales profile only when these match the real market's (M3, SM26). Each is computed the
same way on either source, since a simulated run stores its snapshots in the real raw format and runs the same
ingest:

- `listing_shape`: where new auctions sit against the cheapest other (under, at, above, alone), the band at first
  sight (the duration), and the share gone by the next snapshot;
- `demand_cv`: the median CV of an item's units sold per 8 h window, from the engine's `sales_h1`;
- `clean_truth`: 24 h posts (VERY_LONG when first seen) that were the cheapest of their item, by first sight
  (undercut, or tie or alone) and price against the level: the share sold within 8 h (gear: left early; a
  commodity: units bought, partial fills counted) against the engine's posting chance read from the newest document
  before it (plan sold-price §1d items 42-45).

    python tools/sim/calibration.py --raw <raw/market folder> --history <history.db> --docs <docs folder>
        --start 2026-11-16 --days 7

measures the real values (the point-in-time documents named asof-MM-DD.json.gz, as the clean week's replay made
them) and prints them as REAL_CALIBRATION's literal.
"""
from __future__ import annotations

import argparse
import gzip
import sqlite3
import statistics
import sys
from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

if __package__ in (None, ""):
    sys.path[:0] = [str(Path(__file__).resolve().parents[2]), str(Path(__file__).resolve().parents[1])]

from ahsync.history.hourly_sql import attach_hourly
from ahsync.engine import profile as patterns
from ahsync.engine.sellprob import MarketSettings, Supply, posting_chance
from ahsync.engine.volume import IdBook
from ahsync.intel.contract import MarketIntelligence, from_json, price_acceptance, published_level, published_profile

HOUR, DAY = 3_600_000, 86_400_000
WINDOW, EARLY_GAP, EARLY_BANDS, VERY_LONG = 8 * HOUR, 2 * HOUR, (3, 4), 4
DEPTHS = ((0.0, 0.9, "under 0.9×"), (0.9, 1.0, "0.9–1.0×"), (1.0, 1.1, "1.0–1.1×"), (1.1, float("inf"), "1.1×+"))
FIRST_SIGHT = ("undercut", "tie or alone")

# The real market's calibration (plan sim-profiles.md M2): the clean week 2026-11-16 to 11-23 UTC, measured by this
# module's main() on 2026-11-28 (the week's raw, the replayed history, the point-in-time documents; profiles from the
# document as of 11-22, commodities with and without a curve together).
# Profile -> (under, at, above, alone, 24 h, 8 h, 2 h, gone by the next snapshot, 8 h demand CV).
REAL_SHAPE = {
    "busy": (0.02, 0.56, 0.42, 0.00, 0.21, 0.63, 0.16, 0.26, 0.69),
    "commodity": (0.01, 0.34, 0.65, 0.00, 0.17, 0.69, 0.14, 0.35, 0.84),
    "rare": (0.14, 0.27, 0.03, 0.56, 0.15, 0.70, 0.15, 0.07, 3.08),
    "thin": (0.20, 0.47, 0.13, 0.20, 0.18, 0.69, 0.13, 0.21, 1.44),
}
# (profile, first sight, price ÷ level) -> (24 h posts, share sold within 8 h, the engine's read − sold).
REAL_TRUTH = {
    ("busy", "tie or alone", "under 0.9×"): (37738, 0.61, 0.07),
    ("busy", "tie or alone", "0.9–1.0×"): (50954, 0.70, 0.07),
    ("busy", "tie or alone", "1.0–1.1×"): (76690, 0.38, 0.01),
    ("busy", "tie or alone", "1.1×+"): (54987, 0.29, 0.10),
    ("busy", "undercut", "under 0.9×"): (2320, 0.88, 0.07),
    ("busy", "undercut", "0.9–1.0×"): (2073, 0.88, 0.08),
    ("busy", "undercut", "1.0–1.1×"): (1405, 0.76, 0.17),
    ("busy", "undercut", "1.1×+"): (2860, 0.53, 0.23),
    ("commodity", "tie or alone", "under 0.9×"): (38013, 0.77, 0.01),
    ("commodity", "tie or alone", "0.9–1.0×"): (29878, 0.78, 0.03),
    ("commodity", "tie or alone", "1.0–1.1×"): (74534, 0.44, -0.10),
    ("commodity", "tie or alone", "1.1×+"): (36771, 0.42, 0.05),
    ("commodity", "undercut", "under 0.9×"): (1506, 0.73, 0.09),
    ("commodity", "undercut", "0.9–1.0×"): (909, 0.79, 0.06),
    ("commodity", "undercut", "1.0–1.1×"): (462, 0.80, 0.11),
    ("commodity", "undercut", "1.1×+"): (1013, 0.54, 0.21),
    ("rare", "tie or alone", "under 0.9×"): (4343, 0.38, -0.35),
    ("rare", "tie or alone", "0.9–1.0×"): (4326, 0.25, -0.23),
    ("rare", "tie or alone", "1.0–1.1×"): (3443, 0.20, -0.17),
    ("rare", "tie or alone", "1.1×+"): (7375, 0.15, -0.09),
    ("rare", "undercut", "under 0.9×"): (1018, 0.38, -0.34),
    ("rare", "undercut", "0.9–1.0×"): (1097, 0.31, -0.27),
    ("rare", "undercut", "1.0–1.1×"): (624, 0.27, -0.20),
    ("rare", "undercut", "1.1×+"): (1151, 0.17, -0.07),
    ("thin", "tie or alone", "under 0.9×"): (23072, 0.68, -0.34),
    ("thin", "tie or alone", "0.9–1.0×"): (20923, 0.56, -0.25),
    ("thin", "tie or alone", "1.0–1.1×"): (23728, 0.37, -0.13),
    ("thin", "tie or alone", "1.1×+"): (37701, 0.35, 0.04),
    ("thin", "undercut", "under 0.9×"): (11493, 0.87, -0.24),
    ("thin", "undercut", "0.9–1.0×"): (8840, 0.80, -0.16),
    ("thin", "undercut", "1.0–1.1×"): (5925, 0.66, 0.01),
    ("thin", "undercut", "1.1×+"): (14896, 0.45, 0.26),
}


@dataclass
class Shape:
    """One profile's listing shape: shares of its new auctions."""

    new: int = 0
    under: float = 0.0
    at: float = 0.0
    above: float = 0.0
    alone: float = 0.0
    d24: float = 0.0
    d8: float = 0.0
    d2: float = 0.0
    gone_first: float = 0.0


@dataclass
class Truth:
    """One cell of the clean truth: posts, the share sold within 8 h, the engine's mean read."""

    posts: int = 0
    sold: float = 0.0
    read: float = 0.0


@dataclass
class Calibration:
    """Every statistic of one source, by profile."""

    shape: dict[str, Shape] = field(default_factory=dict)
    cv: dict[str, float | None] = field(default_factory=dict)
    truth: dict[tuple[str, str, str], Truth] = field(default_factory=dict)   # (profile, first sight, depth)


def _lowest_other(prices: dict[int, list[int]], key: int, price: int) -> int | None:
    """The cheapest price among an item's other auctions (one auction at `price` being this one).

    Args:
        prices: Item key -> every auction's price in the snapshot.
        key: The item.
        price: This auction's price.

    Returns:
        Copper, or None when it is the only auction.
    """
    ps = prices[key]
    lo = min(ps)
    if price != lo or ps.count(lo) > 1:
        return lo
    up = [p for p in ps if p > lo]
    return min(up) if up else None


def listing_shape(books: Sequence[IdBook], profile_of: dict[int, str], start_ms: int, end_ms: int) -> dict[str, Shape]:
    """Where each profile's new auctions sat, their durations, and the share gone by the next snapshot.

    Args:
        books: Snapshots, oldest first (the first one's auctions are never new).
        profile_of: Item key -> its profile; other keys are ignored.
        start_ms: First snapshot counted, UTC ms.
        end_ms: End, exclusive.

    Returns:
        Profile -> its Shape (shares of its new auctions; durations from the band at first sight).
    """
    counts: dict[str, list[float]] = defaultdict(lambda: [0.0] * 9)    # new, under, at, above, alone, 24, 8, 2, gone
    seen: set[int] = {a.id for a in books[0].auctions} if books else set()
    pending: dict[int, str] = {}
    for book in books[1:]:
        ids = {a.id for a in book.auctions}
        for aid, p in pending.items():
            counts[p][8] += aid not in ids
        pending = {}
        prices: dict[int, list[int]] = defaultdict(list)
        for a in book.auctions:
            prices[a.key].append(a.price)
        if start_ms <= book.at_ms < end_ms:
            for a in book.auctions:
                p = profile_of.get(a.key)
                if a.id in seen or p is None:
                    continue
                c = counts[p]
                lo = _lowest_other(prices, a.key, a.price)
                c[0] += 1
                c[4 if lo is None else (1 if a.price < lo else (2 if a.price == lo else 3))] += 1
                c[5 if a.band == 4 else (6 if a.band == 3 else 7)] += 1
                pending[a.id] = p
        seen |= ids
    return {p: Shape(int(c[0]), *(x / c[0] for x in c[1:])) for p, c in counts.items() if c[0]}


def demand_cv(history: Path, profile_of: dict[int, str], start_ms: int, end_ms: int) -> dict[str, float | None]:
    """The median over each profile's items of the CV of units sold per 8 h window (the engine's `sales_h1`).

    Args:
        history: The market history's database (opened read-only).
        profile_of: Item key -> its profile.
        start_ms: The first window's start, UTC ms.
        end_ms: End, exclusive (whole 8 h windows).

    Returns:
        Profile -> the median CV; None for a profile with no item selling.
    """
    windows = (end_ms - start_ms) // WINDOW
    sold: dict[int, list[float]] = defaultdict(lambda: [0.0] * windows)
    con = sqlite3.connect(f"file:{history.as_posix()}?mode=ro", uri=True)
    attach_hourly(con)                                     # the hourly views over the packed days (SPEC §3.2)
    try:
        for key, t, units in con.execute("SELECT key, t, sold_per_hour FROM sales_h1 WHERE t >= ? AND t < ?",
                                         (start_ms, start_ms + windows * WINDOW)):
            if key in profile_of:
                sold[key][(t - start_ms) // WINDOW] += units
    finally:
        con.close()
    cvs: dict[str, list[float]] = defaultdict(list)
    for key, row in sold.items():
        mean = statistics.fmean(row)
        if mean > 0:
            cvs[profile_of[key]].append(statistics.pstdev(row) / mean)
    out: dict[str, float | None] = {}
    for p in sorted(set(profile_of.values())):
        values = sorted(cvs.get(p, ()))
        out[p] = values[len(values) // 2] if values else None
    return out


def _read(doc: MarketIntelligence, key: int, price: int, units: int, at_ms: int,
          ties: tuple[tuple[int, int, int, int], ...] | None) -> float | None:
    """The engine's posting chance for a post, read from a document (the tied auctions as the book).

    Args:
        doc: The newest document before the post.
        key: The item.
        price: Unit price, copper.
        units: Units posted.
        at_ms: When.
        ties: The others at its price, (price, units, band, 1); None without.

    Returns:
        P, or None when the document doesn't price the item.
    """
    i = doc.items.get(key)
    if i is None or not i.sold_per_day:
        return None
    how = patterns.unpack(i.sales_how, i.sales_weeks).values if i.sales_how else None
    cur = sum(t[1] for t in ties) if ties else None
    u = None if i.undercut_share is None else i.undercut_share
    supply = Supply(i.sold_per_day, i.listed_per_day, ties, price if ties else None, cur)
    return posting_chance(supply, price, units, at_ms, MarketSettings.from_dict(doc.settings), how, u,
                          price_acceptance(i))[0]


def clean_truth(books: Sequence[IdBook], doc_at: Callable[[int], MarketIntelligence | None], profile_of: dict[int, str],
                start_ms: int, end_ms: int) -> dict[tuple[str, str, str], Truth]:
    """The clean truth against the engine's read, by profile, first sight and price against the level.

    Exposures: auctions first seen VERY_LONG (a 24 h post) as the cheapest of their item, in [start_ms, end_ms).
    Gear sold = gone from LONG or VERY_LONG in a linked gap within 8 h; a commodity's share = its units bought within
    8 h (quantity drops, and an early vanish without a cheaper auction kept) ÷ its units.

    Args:
        books: Snapshots, oldest first.
        doc_at: The newest document before a time, or None.
        profile_of: Item key -> its profile.
        start_ms: First post counted.
        end_ms: End, exclusive.

    Returns:
        (profile, first sight, depth) -> Truth.
    """
    cells: dict[tuple[str, str, str], Truth] = defaultdict(Truth)
    open_: dict[int, list] = {}
    seen: set[int] = set()
    prev: dict[int, object] | None = None
    prev_at = None
    for n, book in enumerate(books):
        present = {a.id: a for a in book.auctions}
        linked = prev is not None and book.at_ms - prev_at <= EARLY_GAP
        kept_min: dict[int, int] = {}
        if prev is not None:
            for a in prev.values():
                if a.id in present:
                    kept_min[a.key] = min(kept_min.get(a.key, a.price), a.price)
        for aid, e in list(open_.items()):
            cell, key, price, start, band, units, qty, bought, read = e
            within = prev_at < start + WINDOW
            if aid in present:
                now_qty = present[aid].qty
                if within and linked and now_qty < qty:
                    e[7] += qty - now_qty
                e[4], e[6] = present[aid].band, now_qty
                if book.at_ms < start + WINDOW:
                    continue
            elif linked and within and band in EARLY_BANDS and not (key in kept_min and kept_min[key] < price):
                e[7] += qty
            elif not linked:
                del open_[aid]
                continue
            del open_[aid]
            t = cells[cell]
            t.posts += 1
            t.sold += e[7] / units
            t.read += read
        if start_ms <= book.at_ms < end_ms and n > 0:
            by_key: dict[int, list] = defaultdict(list)
            for a in book.auctions:
                by_key[a.key].append(a)
            doc = doc_at(book.at_ms)
            for a in book.auctions:
                p = profile_of.get(a.key)
                if p is None or a.id in seen or a.band != VERY_LONG or doc is None:
                    continue
                group = by_key[a.key]
                if a.price != min(o.price for o in group):
                    continue
                i = doc.items.get(a.key)
                level = published_level(i).level if i is not None else None
                if not level:
                    continue
                others = [o for o in group if o.id != a.id]
                kind = "undercut" if others and a.price < min(o.price for o in others) else "tie or alone"
                ties = tuple((o.price, o.qty, o.band, 1) for o in others if o.price == a.price) or None
                read = _read(doc, a.key, a.price, a.qty, book.at_ms, ties)
                if read is None:
                    continue
                depth = next(lbl for lo, hi, lbl in DEPTHS if lo <= a.price / level < hi)
                open_[a.id] = [(p, kind, depth), a.key, a.price, book.at_ms, a.band, a.qty, a.qty, 0.0, read]
        seen.update(present)
        prev, prev_at = present, book.at_ms
    return dict(cells)


def profiles_of(doc: MarketIntelligence) -> dict[int, str]:
    """Item key -> its sales profile in a document, as `contract.published_profile` gives it.

    Args:
        doc: A document.

    Returns:
        The map; every item.
    """
    return {key: published_profile(i) for key, i in doc.items.items()}


def asof_docs(folder: Path) -> Callable[[int], MarketIntelligence | None]:
    """Point-in-time documents named asof-MM-DD.json.gz (built from the raw up to that day's 00:00 UTC).

    Args:
        folder: Their folder.

    Returns:
        A function: UTC ms -> the document as of that day, loaded once and kept (one at a time), or None.
    """
    cache: dict[str, MarketIntelligence] = {}

    def doc_at(at_ms: int) -> MarketIntelligence | None:
        """The document as of the day holding a time.

        Args:
            at_ms: UTC ms.

        Returns:
            That day's document, or None when there is none.
        """
        name = datetime.fromtimestamp(at_ms / 1000, timezone.utc).strftime("asof-%m-%d.json.gz")
        if name not in cache:
            path = folder / name
            if not path.exists():
                return None
            cache.clear()
            cache[name] = from_json(gzip.open(path, "rt", encoding="utf-8").read())
        return cache[name]
    return doc_at


def table(cal: Calibration) -> list[str]:
    """A calibration as Markdown rows.

    Args:
        cal: The statistics.

    Returns:
        Lines.
    """
    out = ["| profile | new | under | at | above | alone | 24 h | 8 h | 2 h | gone by the next snapshot | 8 h demand CV |",
           "|---|---|---|---|---|---|---|---|---|---|---|"]
    for p, s in sorted(cal.shape.items()):
        cv = cal.cv.get(p)
        out.append(f"| {p} | {s.new} | {s.under:.2f} | {s.at:.2f} | {s.above:.2f} | {s.alone:.2f} | {s.d24:.2f} | "
                   f"{s.d8:.2f} | {s.d2:.2f} | {s.gone_first:.2f} | {'—' if cv is None else f'{cv:.2f}'} |")
    out += ["", "| profile | first sight | price ÷ level | posts | sold | read − sold |", "|---|---|---|---|---|---|"]
    order = {lbl: k for k, (_, _, lbl) in enumerate(DEPTHS)}
    for (p, kind, depth), t in sorted(cal.truth.items(), key=lambda kv: (kv[0][0], kv[0][1], order[kv[0][2]])):
        out.append(f"| {p} | {kind} | {depth} | {t.posts} | {t.sold / t.posts:.2f} | {(t.read - t.sold) / t.posts:+.2f} |")
    return out


def main(argv: list[str] | None = None) -> int:
    """Measure the real calibration and print it.

    Args:
        argv: --raw, --history, --docs, --start (YYYY-MM-DD, UTC), --days.

    Returns:
        0.
    """
    from lifetimes_report import load_books
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--raw", type=Path, required=True)
    parser.add_argument("--history", type=Path, required=True)
    parser.add_argument("--docs", type=Path, required=True)
    parser.add_argument("--start", required=True)
    parser.add_argument("--days", type=int, default=7)
    args = parser.parse_args(argv)
    start = int(datetime.strptime(args.start, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp() * 1000)
    end = start + args.days * DAY
    doc_at = asof_docs(args.docs)
    last = doc_at(end - DAY)
    profile_of = profiles_of(last) if last else {}
    books, _ = load_books(args.raw)
    books = [b for b in books if start - DAY <= b.at_ms < end + DAY]
    cal = Calibration(listing_shape(books, profile_of, start, end), demand_cv(args.history, profile_of, start, end),
                      clean_truth(books, doc_at, profile_of, start, end))
    print("\n".join(table(cal)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
