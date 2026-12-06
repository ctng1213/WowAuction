# Packed hourly history (2026-12-06)

The batch that makes the cloud history's size stable. Evidence and the options are in `docs/plans/history-steady-state.md` (M0, M1). Scenarios: S33–S36, SEC26, FM99, and S27, S28 revised. SPEC §3.2, §2.4 and §3.8.5.

## 1. Decisions

The user approved these on 2026-12-06 ("agreed with all recommendations, proceed"):

1. **Hourly candles and sales are stored one row per item, UTC day and source.** The 24 hours of a day are packed into one value.
2. **The hourly window is the full 90 days**, in the cloud as on the desktop. The 45-day rollup into daily candles is retired (S27, S28 superseded).
3. **The packed value is binary**, not JSON. Ad-hoc SQL keeps working through read-only views with the old names and columns.
4. **One schema for the desktop and the cloud.** A day row keeps open, high, low, close and units losslessly: close-only when open = high = low = close, close with open, high and low NULL (AHledger), or full (AHF).
5. **The cloud converts in place, on the Lambda.** The first Ingest run on the new code migrates the history it downloaded, then uploads it. Today the old and new data fit on the disk together.

Decisions made while planning (the orchestrator's; listed for the wrap-up):

6. **Market and source stay text columns.** The prototype used integer ids; text costs about 0.2 GB at 90 days (plateau ~3.2 GB instead of ~3.0) and needs no id tables or joins.
7. **No `VACUUM` in this batch.** After the migration the file keeps its 4.7 GB with the freed pages on its free list. The live data levels off near 3.2 GB, under the file's size, so the file stops growing. A one-off `VACUUM` to shrink the transfers is a later step.
8. **Production code reads and writes the packed tables directly.** The compatibility views exist for SQL written by hand: tools, tests and the AI assistant's queries. INSTEAD OF triggers let that SQL write hours too, so tests and tools keep their SQL. The assistant's guard still allows SELECT only.
9. **Retention stays exact to the hour.** The prune deletes whole days before the cutoff's day, and rewrites the cutoff's own day without its earlier hours (S6 unchanged).

## 2. Working rules

- Scenario first. IDs not yet built sit in `tests/pending_scenarios.txt` until their test lands.
- The whole-plan snapshot (`w1.expected.json`) must stay byte-identical. The batch changes storage, never a displayed number.
- Engine branch coverage stays at 100%.
- The codec is correctness that reading can't show, so it is tested with a fixed-seed property round trip.
- The cloud cutover (deploy) is confirmed with the user, with a backup of `state/history.db` first.

## 3. Milestones

| # | Who | What | Verified by |
|---|---|---|---|
| PH1 | Opus | The codec: `ahsync/history/hourly_codec.py`, pure, encoding a candle day (three forms) and a sales day. | S33 property round trip, fixed seed |
| PH2 | Opus | Schema 38: `candles_h1d`, `sales_h1d`. A migration step in Python packs the old rows streaming, then drops the old tables. | S34, FM99 |
| PH3 | Opus | The store: `history/hourly_store.py`, holding the upserts, the sales-range rewrite, prune by day, the readers (bulk, per item, priced keys, status facts) and the compatibility views (`history/hourly_sql.py`) on every `Database` connection. | S35, S36, S26 kept, S6 kept |
| PH4 | Opus | The callers: AHledger, its backfill, AHF catch-up, local scans, prune (rollup retired), cloud `HOURLY_DAYS`, tools (bench, snapshot loader, movers report, calibration, carry check), MCP views and guard. | S27, S28 revised, SEC26, the full suite, snapshot identical |
| PH5 | Opus | Measured on the live copy: migration time and the analysis output before and after. Then documents: SPEC, ARCHITECTURE change log, LESSONS. | `tools/verify.ps1 -Bench`, the live copy's numbers |
| PH6 | User + Opus | Cloud cutover: backup, deploy, watch the first Ingest run's migration and the size metrics. | `history_live_mb` drop; an Ingest run under 12 min |
