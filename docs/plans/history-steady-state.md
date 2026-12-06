# Cloud history: a steady-state size (2026-12-06)

Status: **M0 built and deployed** 2026-12-06 (the stability watch: BZ79, FM98; SPEC §2.4). **M1 measured** 2026-12-06 (§6). M2 onward wait for the user's decisions in §4.

## 1. Goal

The cloud history (`state/history.db`) must stop growing with calendar time, with real headroom on Ingest's 10 GiB disk (one copy fits about 9,000 MB), and stay bounded as the item count grows. The functionality stays roughly the same.

Proposed success metrics:
- **Stability:** at a fixed item count, live MB at t + 30 days is within ±2% of live MB at t, once the history holds its full 90 days.
- **Headroom:** the file is 5,000 MB or less.
- **Item growth:** the file stays under 9,000 MB at twice today's items.

## 2. Baseline (M0, a copy of the live history, 2026-12-06 15:00 UTC)

Measured with `tools/history_size_report.py`. Hourly rows span 29.9 days (from 2026-11-06 18:00). There are 46,509 items with a price in the last 24 h. Only the `blizzard` source writes.

| Part | MB now | Per day | Window | Projected at steady state |
|---|---|---|---|---|
| `candles_h1` | 1,131 | 37.8 | 45 d | 1,700 |
| `sales_h1` | 858 | 28.8 | 45 d | 1,300 |
| `sold_prices_h1` | 525 | (full) | 30 d | 525 |
| `volume_d1` + its key index, `sold_prices_d1`, `lifetimes_d1`, `new_listings_d1` | 548 | ~18 | 90 d | 1,650 |
| `candles_d1` (the rollup, days 46–90) | 0 | — | 90 d | ~90 (estimate) |
| Fixed: books, gap ledger, leave tallies, open auctions, items, current, overflow | ~390 | — | 2 d or by item | ~390 |
| **Live total** | **3,451** | | | **~5,650** |
| Free pages (the indexes dropped in schema 35) | 1,229 | | | 0 |
| **File** | **4,680** | | | **~5,650** |

What to expect:
- **Until about Dec 20, the file stays near 4,700 MB while the live size grows about 85 MB a day.** New rows fill the free pages first (LESSONS 2026-12-06).
- **From Dec 21, the hourly tables level off.** The 45-day rollup starts (S27).
- **Until about Feb 4, 2027, the daily tables keep growing about 18 MB a day.** That is the 90-day window filling. After that the live size should be flat at about 5,650 MB.

The earlier estimate of 6.8–7.4 GB (`docs/plans/history-retention.md`) included index bytes and older per-day rates. At about 5,650 MB, the headroom is about 3,350 MB (37%), which is not enough for the 63-day hourly window (about +1,200 MB) plus item growth.

## 3. Options (analysis, 2026-12-06)

- **A. One row per item per UTC day for the hourly tables (recommended).** The row holds 24 slots: closes and quantities run-length encoded, and sales as an observed mask plus the non-zero rates.
  - "0 sold" stays distinct from "not observed", so the user's 2026-12-05 decision on zero rows holds.
  - The cloud's candles have open = high = low = close (`collect/local_scans.py`), so one price per hour is enough.
  - About 10–15× smaller (an estimate; M1 measures it). 90 days of hourly rows would take about 0.6 GB, which settles the 63-day question.
  - Changes the storage layer only: `history/reads.py`, `history/writes.py`, `db/sqlite.py`, `collect/ahledger_backfill.py`, and `mcp/query.py`'s ad-hoc SQL. The engine and the addon are untouched.
- **F. Tidy the daily tables.** About 1.65 GB at steady state. `volume_d1`'s key index alone is 121 MB now. `sold_prices_d1` keeps 90 days, but the bulk read takes 7.
- **Rejected:**
  - Decay accumulators instead of raw hours: `how` and `supply_how` are weighted medians, and an accumulator is tied to one half-life.
  - Weekly rollups: they don't touch the hourly bulk.
  - Per-month files: the total doesn't shrink, and the analysis reads everything.
  - EFS or Fargate: this raises the ceiling instead of bounding the size.

Proposed milestones after M0:
1. **M1:** prototype A on a copy. It passes with at least 8× smaller hourly tables, the bulk read within +10%, and an identical `analyze_market` output.
2. **M2:** the spec, scenarios and codec.
3. **M3:** the migration, on the desktop and in the cloud.
4. **M4:** raise the hourly window to 63 or 90 days.
5. **M5:** tidy the daily tables (option F).

## 4. Decisions for the user

1. Option A as the direction, or stay on the 45-day plateau with M0's watch only.
2. The hourly window after packing: 90 days (as on the desktop) or 63.
3. The packed format: binary, or JSON arrays behind a view that keeps the MCP's ad-hoc SQL working.
4. One schema for the desktop and the cloud, or a cloud-only layout.
5. The cloud cutover: convert on the Lambda while the old and new files still fit together, compact elsewhere with Ingest paused, or rebuild from raw.
6. `sold_prices_d1`: keep 90 days, or keep what is read (14 days, say).
7. Raw in S3 (1.5 GB on 2026-12-06): keep it forever as it is, or move older raw to colder storage.

## 5. M0 as built

- **Metrics:** Ingest reports `history_file_mb`, `history_live_mb`, `ingest_free_disk_mb` and `history_items` after each upload (BZ79).
- **Alarms:** `HistoryLarge` (over 7,000 MB) and `IngestDiskLow` (under 2,000 MB free) email the user (FM98).
- **Dashboard:** one row graphs the sizes.
- **Tool:** `tools/history_size_report.py` breaks down a downloaded copy.
- **Not built:** a growth-rate alarm. The stability check reads the dashboard's live MB over 30 days.

## 6. M1: the packed day rows, measured (2026-12-06)

A prototype packed the live copy's `candles_h1` and `sales_h1` into one row per (item, UTC day). It ran on the copy only; no repository code changed.

**The format:**
- Each table becomes `(market id, key, day[, source id], data)`, `WITHOUT ROWID`, with integer ids for the market and the source.
- A candle day holds a varint mask of the hours present, then runs of equal `(close, qty)`. One price per hour is enough because the cloud's candles have open = high = low = close on every row (checked across all 15.2M rows).
- A sales day holds three varint masks: hours observed, hours with sales, and hours whose rate is a whole number. Then come the non-zero values, whole numbers as varints and the rest as 8-byte doubles. A "0 sold" hour stays distinct from an unobserved one: it is in the first mask and not the second.

**Results:**

| | Today's rows | Packed, binary | Packed, JSON |
|---|---|---|---|
| Hourly candles + sales, 29.9 days | 1,989 MB | **126 MB** (55 + 72), 15.8× smaller | 292 MB, 6.8× smaller |
| Round trip | | all 15,184,043 candles and 16,482,025 sales exact; floats bit-for-bit | size only |
| Bulk read of the whole window (`market_history`'s two hourly queries) | 22.7 s | **15.9 s**, decoded to the same tuples | |
| Ingest's write of one snapshot (28,222 candles, 30,363 sales; read, change and rewrite each day row) | small | **1.25 s** (0.88 s on a new day) | |

The M1 targets were at least 8× smaller, a read within +10% and identical output. All three are met: the decoded rows equal the original query's rows, so `analyze_market` reads identical input.

**What it changes in the steady state:** the hourly tables cost about 4.2 MB a day instead of 66.6. The projection in §2 becomes:

| Hourly window | Hourly tables | Live total | Headroom against ~9,000 MB |
|---|---|---|---|
| 45 days (today's rows) | 3,000 | ~5,650 | 37% |
| 45 days, packed | 190 | ~2,840 | 68% |
| 63 days, packed | 265 | ~2,920 | 68% |
| 90 days, packed (the rollup retired) | 380 | ~3,030 | 66% |

At twice today's items, the 90-day packed history would be about 6,000 MB, still under the alarm. After packing, the largest parts are the daily tables (~1,650 MB, option F) and `sold_prices_h1` (525 MB, text per hour, a candidate for the same packing).

**Not measured yet:**
- The desktop's sources (`ahf`, `local`, `ahledger`), whose candles may have open, high and low different from close.
- `replace_sales_hours`' range rewrite.
- The MCP's ad-hoc SQL over the packed form (decision 3).
- Memory during the bulk read in the cloud.

M2 covers these.

**Recommendations for the decisions in §4:**
1. A.
2. 90 days.
3. Binary, with a view or MCP helper for ad-hoc reads (JSON is 2.3× larger for no reader gain).
4. One schema, with a full OHLC form for sources that need it.
5. Convert on the Lambda soon. Today the old and new files fit together, about 4.7 + 2.8 GB.
