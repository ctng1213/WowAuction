# Sudden movers: plan (2026-12-03)

Status: **built, MV1–MV5 (2026-12-03 to 12-04; PRs #169, #171, #172, #173, #175, #176, #177 and MV5's).** The cloud serves summary schema 19 with movers since the 2026-12-04 daily analysis (280 risers, 48 fallers through Dec 3). Open: the desktop pre-release (the user's go) and the re-checks in §4.

Design: **approved by the user 2026-12-03** (mockup [docs/mockups/sudden-risers.html](../mockups/sudden-risers.html); evidence and decisions [sudden-risers-evidence.md](sudden-risers-evidence.md) §11 and §13; spec merge: SPEC §3.3.7, §3.5, §5.0's summary fields, §5's layout, §7, §8.5; ARCHITECTURE §2). The scenarios RS1–RS24, D115–D119, BZ74, BZ75, SEC24 and FM93 are pending. **Standing approval** for the batch is the user's to give when this plan is committed; until then nothing below is executed.

## 0. The objective

A dashboard page, **Sudden movers**, that lists every item whose price jumped (a riser) or dropped from a steady level (a faller) by 20% against the week before and has kept it for two full days, with what to do about it. The rule runs in the market analysis, travels per item in the market summary (schema 19) and is drawn by the desktop. SPEC §3.3.7 and §3.5 are the design, and this plan does not restate them.

Done means:

1. All 33 pending IDs have tests and are out of `tests/pending_scenarios.txt`.
2. `tools/movers_report.py` reproduces the evidence document's headline numbers over the engine function (§3 MV2 lists them).
3. `tools/verify.ps1` passes at every milestone, with the snapshot diff this plan predicts.
4. The cloud publishes schema 19 beside 18 **before** a desktop build that reads it is released.
5. SPEC and ARCHITECTURE say "built", with module names.

## 1. Decisions already made

The user, 2026-12-03 (evidence §11, risers):

1. **Threshold 20%**, both directions. Same precision as 25%, a longer list, Dreamfoil four days earlier.
2. **Shown at 2 days, with a "new" badge while held 2 days or less. No other badge**: no "confirmed" badge, tile or filter anywhere. The third day only gates "buy to hoard".
3. **Baseline: the 7 days before the 2 sustain days, frozen when it fires.** Ends under half the threshold, or after 14 days.
4. **Default gate 50g traded a day** (and 20 sold a day); the page offers 50g, 100g, 250g, 500g, remembered in the browser like the dashboard's other filters. No config key.
5. **Gear included**, Kind defaulting to All.
6. **No notifications**: a count in the bar and "N new today" on the first tile.
7. **"What to do" stays**: stash yours, buy to hoard, hold, don't add, sell.
8. **Source tags never guess**: the Gathering catalog and the `recipes` table only; everything else Other.

The user, 2026-12-03 (evidence §13, fallers):

9. **Fallers are built in this batch.**
10. **One page, "Sudden movers", with a Risers | Fallers switch, opening on Risers.** The bar shows both counts ("258 ↑ 46 ↓").
11. **Both steady tests**: the baseline level within 10%, and the week before it no more than 10% higher.
12. **Gear included in fallers.**
13. **Four faller phrases**: buy the dip (gear, held 3 days or less), cheap to use, don't flip (commodities), bouncing back (recovering), still low (other gear).
14. **No "sell before it falls further".**
15. **Fallers use 20% too.**
16. **An item can be in both lists.**

Fixed by the design:

17. **Computed in the market analysis** (`analysis/market.analyze_item`), from the hourly closes it already reads, once per full refresh. Nothing in the hourly path recomputes it; the hourly reprice carries the records forward.
18. **Published per item in the market summary, schema 19**, absent for an item that is neither. The cloud publishes 18 and 19 side by side (`ahcloud.publish.PUBLISHED_SCHEMAS` already spans `OLDEST_PUBLISHED` to the newest).
19. **Dashboard only.** No addon code, no export change, `EXPORT_VERSION` unchanged, no MCP change, no new table, no write endpoint.
20. **One module with a direction**: `engine/risers.py`, `mover(closes, units, now_ms, direction)`. Python only: it is not in SPEC §5's ported list and has no Lua twin.

Taken while merging the spec, where the design was silent. **The first three change what the user sees and are flagged to the user in the merge's hand-off**; Opus does not revisit them unless the user does:

- **S1, a sixth page state.** A summary older than schema 19 shows "This market's summary does not carry movers yet" (BZ74). The mockup has no such state; it can only be seen between the desktop release and the cloud deploy, which the milestone order prevents.
- **S2, filters and counts.** `movers_view.stage` makes both lists' rows and, for each of the four gates, the tiles, the bar's counts, the Source counts and the footer. The page picks the gate's block and hides rows for Kind, Source, State and the search, as the mockup does: the tiles count everything over the gate, whatever the other filters say.
- **S3, a malformed record** in a summary drops that item's movers only, with one log line (FM93).
- **S4, the record on the wire**: `movers` per item, a list of up to two records with `direction`, `baseline`, `level`, `extreme`, `held_days`, `state`, `units`, `units_before`, `days` (14, None kept). `change` and `supply_up` are derived by the reader.
- **S5, names.** Constants are `MOVER_…` and `FALLER_STEADY_PCT`; the record's fields are `change` (signed) and `extreme` (Peak or Low); the page key is `movers` (`GET /api/views/movers`, `#Movers`, `#Movers/fallers`); milestones are MV1–MV5.
- **S6, two invariants** (RS23 scale, RS24 a quiet series never fires), because a new formula gets its invariants in the same change (SPEC §8.7).

Taken during MV1 (2026-12-03, Opus):

- **E1, re-fire on the same day (revised after review).** The first cut followed SPEC's "from the next day". The independent review showed it loses genuine movers: on 40,000 generated runs about 1% of results changed and 166 movers vanished, each a step landing on the day an older episode hit its 14-day limit, which by the next day is inside the new baseline. The rule now fires again on the day an episode ends, as the evidence measured it (the scratch code), and SPEC §3.3.7 says so. Pinned by a test with the reviewer's series (a riser at baseline 251, held 3). RS5 and RS6 are unchanged.
- **E2, the supply flag needs known units above zero.** SPEC's `units × 10 ≥ units_before × 13` read literally calls 0 against 0 "supply up"; `supply_up` is false when either median is unknown or `units` is 0. Written into SPEC §3.3.7.
- **E3, RS23 holds for even-copper series only.** The even-count median floors `(a + b) ÷ 2`, and `k × floor((a+b)/2)` is not `floor((ka+kb)/2)` when `a + b` is odd, so a scaled series can move a baseline by under k copper and flip a comparison at the bar. The invariant generates even day medians, where every such median is exact; the row says so.
- **E4, RS21's cross-direction claim was wrong.** RS15's own prior week climbs (149,850 → the baseline week), so on RS15's last day the item is also a riser (held 10 days) — the approved "an item can be in both lists". The row now says that; the rule is unchanged.
- **E5, RS17 got a passing prior week**, so the test fails on the level test it is about, not on missing history.
- **E6, the walk starts at yesterday − 20**, as the code, the scratch and §5's 36 days always had it; SPEC's "today − 20" was one day short and is corrected. Pinned by a test whose result differs if the walk starts a day later (baseline 23,820 held 9, against 23,952 held 8).
- **E7, a close of 0 copper or less is skipped** (not a price, SPEC §3.3); a zero baseline would otherwise divide by zero in `change`.
- **The oldest-anchor case** (§5) is pinned by a test: a step 22 days back fires on the walk's first day, is an open riser seen 12 days earlier, and is not flagged again once it is the new normal.

Taken during MV2 (2026-12-03, Opus), `tools/movers_report.py` against the evidence:

- **R1, the two halves of the evidence counted entries differently.** The riser analysis counted an item joining the gated list (including one that crosses the gate partway through an episode); the faller analysis counted only the rule firing for an item over the gate that day. Evidence §12 said "same method". With one definition for both, either the risers (439 against 501) or the fallers (116 against 97) were off; with each counted as its analysis did, both reproduce. The report states both; evidence §2 and §12 are corrected. Not a rule difference: it changes only which day an outcome is measured from.
- **R2, a 48-hour outcome needs the history to cover all 48 hours** (the evidence's 378 outcomes; counting a window cut by the history's end gave 470).
- **R3, the residual differences are the walk start.** Risers 511 entries against 501 and 260 Dec 3 rows against 258; fallers 98 against 97. 9 of the 10 extra riser entries have a baseline that starts before the history's first full day, which the scratch refused (§3 MV2's note), and the Dec 3 list is exactly 258 with the walk cut to 17 days, all 26 loaded days allowed the scratch. The engine's 20 days are the approved rule (E6).
- **P1's NULL check: none.** The history holds no `candles_h1` hour with a close and a NULL `qty`, so the units medians and the scratch's agree; MV3 still pins the NULL case in a test.

Taken during MV3 (2026-12-03):

- **M1, `units` are the newest two days (the user, 2026-12-03).** SPEC said the episode's first two days; the approved mockup and the evidence's Dec 3 table used the newest two (Dreamfoil 3,395 against 3,045 over Nov 25–26, against 2,551 before: supply up, "Hold, don't add", where the first two days gave "Buy to hoard"). The user chose the newest two: the warning says sellers are answering the price now. On the day an item is listed both are the same, so the measured evidence (§5: supply-up risers fall back twice as often) is unchanged. SPEC §3.3.7 and RS11 corrected; LESSONS.
- **M2, `risers.movers`, `reach_start`, `same_hours`: the cost.** Calling `mover` twice on 90 days of closes cost 0.49 ms an item (26 s for 53,000). Now one call for both directions over the 36 days the walk reaches (both series cut by bisection in `analysis/market.movers_of`), the day medians cut out of the sorted closes by bisection, and the units kept to the hours with a close only for an item that is a mover: 1.84 s for 9,000 bench items (2,160 random hours each, the worst case). A generated test pins `movers` to `mover` up then down. **Bench** (MV3, one built world, alternating runs): full refresh `main` 150.8 s and 122.1 s, MV3 125.4 s and 129.8 s (budget 180 s; this machine's run-to-run noise is about 30 s), peak 222–224 MB (512 MB). **Cloud market** on the real 2026-12-02 document (`tools/bench.py --summary`): `main` with schema 18 already peaks at 605 MB, over the 600 MB budget; schema 19 peaks at 624 MB. The movers add 2.1 MB of 117 MB of JSON, 8 MB kept in memory (9,341 records) and 15 MB at the parse peak. The overrun is pre-existing and reported to the user as a separate item.
- **M3, the rule reads the closes less the unconfirmed suspect ones** (FM31), as every other statistic. On the real history 94 of 9,342 records differ from the raw-candle path by a few copper and one riser of a thin item drops; Dreamfoil's record equals RS4's.
- **M4, `movers` is an empty list for an item that is neither**, not absent: schema 14's rows carry every field. SPEC §3.3.7 and §5.0 say "empty".
- **P1 resolved**: one row per hour in both series (`_best_per_time`); no NULL quantity or NULL close in the 12.77 M cloud rows; `movers_of` keeps only supply hours with a close (the same candles), pinned by a test.
- **P4 resolved**: the hourly path changes items through `replace`, so `movers` rides along; pinned by a test in `tests/ahcloud/test_hourly.py`.
- **Found, not caused by MV3**: on `history-2026-12-02.db` the analysis sets aside 549 of 53,281 items with `TypeError: '<' not supported between instances of 'NoneType' and 'int'`, identically on `main`. Reported to the user as a separate bug.

Taken during MV4 (2026-12-04, Opus):

- **P2 resolved: no page is paged on the server.** Every page is one staged JSON payload served whole and filtered in the browser (`web/server.py` has no paging, `sortRows` sorts on the engine's keys), so S2 stands as written and nothing changes for the user.
- **P3 resolved: the snapshot stages the too-little-history state on both sides.** `w1` has no `observed_hours` rows, so it has 0 days of hourly prices; the snapshot moved by `views.movers` alone (142 lines, insertions only).
- **P5 resolved**: `cur`, `sold_per_day` and the commodity flag come from the summary's items as the re-plan already has them (your scans applied, IU6); names and quality from the item catalog; the Source tags from the Gathering catalog and `recipes` (`state.reads.recipe_professions`, every stored recipe, whoever knows it). No history read is added: a cloud summary's days come from its `coverage`, a desktop-built one's from `observed_hours` over the 13 days a faller needs, the count the Data coverage card makes.
- **V1, the clock at each request.** The freshness pill and the greyed state are made by `movers_view.render` when the page is requested, as Cooldowns does: a staged payload outlives its hour, and "prices 14 min old" must not be the staging time's age.
- **V2, Kind is the commodity flag.** The evidence's 151 commodities and 107 gear are the summary's `commodity`; an item without the flag (a local market's) is shown as gear, since the flag is the only fact there is.
- **V3, D115 corrected.** Its Dreamfoil said "buy to hoard", written before M1 moved `units` to the newest two days: 3,395 against 2,551 is supply up (33,950 ≥ 33,163), so it reads "hold, don't add", as the approved mockup's own row does.
- **V4, Source tag text.** Tags join with " + " under the item ("Mob drops + Alchemy · commodity", D117's wording); the mockup's "Enchanting (disenchanted)" label is not used: `recipes` says what Enchanting makes, never what disenchants into it.
- **V6, the assistant does not get the page.** `mcp.protocol.PAGES` was "every dashboard page" (a test checked); decision 19 says no MCP change, so `get_page` leaves `movers` out and the test says so. Giving the assistant the page is a one-line follow-up when wanted.
- **V7, a bug found on the way: day names before 1970.** `time.gmtime` raises on Windows for a negative time, and the bench's fake summary (built at 0 ms) has day −1 as its newest complete day, so its re-plan failed. `movers_view.day_text` uses `datetime.date` arithmetic; pinned by a test.
- **V8, grey only for a missed run (the user, 2026-12-04, after MV4).** SPEC greyed the list whenever yesterday was not in it, which before the 09:00 UTC daily run is every day from 00:00 to 09:00 UTC (4 pm to 1 am Pacific). The list is now greyed only when its analysis is over 26 hours old (one daily run plus 2 hours' grace); the payload carries `built_ms` for it. D116 and SPEC §3.5 States changed.
- **V5, the page bar.** Sudden movers sits between Flip and Gathering (SPEC §3.5), so D76's and D80's order tests now expect it there; D80's row notes the change.

Taken from the code. Opus confirms each in the milestone named and appends the outcome here:

- **P1, the units listed (MV3): resolved at review, 2026-12-03.** `ItemHistory.hourly_supply` (`history/reads.py`) is `(hour ms, units listed)` read from `candles_h1.qty` — exactly the series the evidence's `units` and `units_before` used — and `analyze_item` already has it for every item. The rule takes `item.hourly_supply`; no history read is added. One difference to pin in a test: that read turns a NULL `qty` into 0, where the scratch analysis skipped it; check whether `candles_h1` holds NULL quantities for an item with a close, and if so drop those hours from the units medians (SPEC §3.3.7's definition holds).
- **P2, the dashboard pages 100 rows (MV4).** SPEC §3.1.2 budgets a dashboard request at 50 ms, "paged at 100 rows". The real list is 258 + 46 rows and the page filters in the browser. Find how the Flip and Craft tables page and filter before building: if paging is server-side, the Kind, Source and State filters and the search become views or query parameters made by the engine, and S2 is rewritten (tell the user: it changes nothing they see).
- **P3, the snapshot world (MV4).** `w1.json` is a local market; whether any item has 9 days with 6 closes a day decides whether the staged `movers` page is a list or the too-little-history state. Either is fine; record which.
- **P4, the hourly path (MV3).** Confirm `ahcloud/hourly.py` copies item fields it does not reprice, so `movers` survives an hourly summary untouched, and pin it with a test.
- **P5, where the page's summary fields come from (MV4).** `sold_per_day`, `cur`, the commodity flag and quality are already in the intelligence and the catalog; the page reads them through the existing readers, never from the history.

## 2. Working rules

- **Scenario first.** Each test is named after its ID. Its ID leaves `tests/pending_scenarios.txt` in the same commit.
- **Bugs.** A bug found on the way gets its reproducing row first, then the fix, then the SPEC rule it corrects and a LESSONS entry. A scenario number that proves wrong is Opus's to correct, with the arithmetic shown.
- **The engine is pure.** `engine/risers.py` and `engine/movers_view.py`: no I/O, no clock, `now_ms` in, integers for every comparison (SPEC §3.3: no `round()`, medians by the even-count rule), every sort a full tie-break ending in the key. Engine branch coverage stays at 100% in every milestone.
- **No arithmetic in `web/` or the page's script.** Every number, count, phrase and order is made in `engine/movers_view.py`. The script picks a block and hides rows.
- **Heavy work only in the full refresh.** The rule runs once per item per full analysis. No history read is added outside it.
- **Verification.** `tools/verify.ps1` in the milestone's worktree: `tools/test.ps1`, then `python tools/snapshot.py`.
  - **The snapshot** (`w1.expected.json`) is byte-identical in MV1, MV2, MV3 and MV5. It moves once, in MV4, by exactly one new page payload, `views.movers`, and the diff is reviewed. The addon files in it do not change in any milestone; a diff there is a finding.
  - **Bench** is required in MV3 only: `tools/verify.ps1 -Bench` (the full refresh's 180 s and 512 MB) and `python tools/bench.py --summary <a schema-19 document>` (a cloud market's 600 MB through two hourly summaries). The other milestones add nothing to a budgeted path. MV4 checks the page's request against the 50 ms budget with the real list.
  - **MV4 adds a headless render** of the real dashboard on a data folder holding a real schema-19 summary: both directions, every page state, no console errors, no `undefined` or `NaN`, compared with the mockup at 1500 px.
- **Git.** One worktree per milestone, never `cd` into it (`git -C` and absolute paths). One commit per verified milestone on a `ctn-RCP-000-sudden-movers-…` branch, with the model's attribution trailer, pushed, with a merge request for the user. Nothing is committed to `main` or merged by the session. Suggested requests: MV1–MV2, MV3, MV4–MV5.
- **The deploy is the user's.** MV3 ends with the cloud deploy (`infra/README.md`, `cdk deploy`), which changes a shared environment: ask before running it, and confirm the published schema-19 document before MV4 is released.
- **Security.** The page adds a GET payload and no write. SEC24 pins that. `/security-review` runs on the MV4 branch (a new route and a document field crossing a trust boundary).
- **Delegation.** Sonnet's diffs are reviewed by Opus before the milestone's commit. Sonnet escalates anything not in its brief.

## 3. Milestones

### MV1. The rule, not wired

| Task | Who · why |
|---|---|
| `engine/risers.py`: the day medians, the baseline, the riser and faller tests with the two steady tests, the episode walk in both directions, the record, the states and the supply flag; the appendix's code is the reference, rewritten to the conventions (docstrings, units in names, no function over 50 lines) | Opus · a new engine algorithm |
| `tests/ahsync/engine/test_risers.py`: RS1–RS12, RS14–RS21 with the rows' numbers | Opus · the numbers decide the rule; RS1, RS15, RS17 and RS19 are real series |
| RS23 and RS24 as invariants, 1,000 generated cases each from a fixed seed (`tests/support/gen.py`); Python only, so no `tests/properties` file | Opus · invariants of a new formula |
| SPEC §3.3.7 and §5 "planned" → "built MV1" for the rule; ARCHITECTURE's rule node and change log | Sonnet · mechanical marks |

- **Leaves pending**: RS1–RS12, RS14–RS21, RS23, RS24.
- **Files**: `ahsync/engine/risers.py`, `tests/ahsync/engine/test_risers.py`, `tests/support/gen.py` if a generator is added, the documents.
- **Verify**: `tools/verify.ps1`. Snapshot byte-identical. No bench.
- **Commit**: `Sudden movers MV1: the rule for risers and fallers (RS1–RS12, RS14–RS21, RS23, RS24), not wired`

### MV2. The evidence, reproduced over the rule

| Task | Who · why |
|---|---|
| `tools/movers_report.py --history <history.db> --out docs/plans/sudden-movers-report.md`: opens the history read-only, runs `risers.mover` for every item on every complete UTC day, and writes the evidence document's tables: the sustain, threshold, baseline and gate sensitivity (risers §4 and §5, fallers §12.1–§12.3), the outcome definitions of evidence §2, a named item's fire day, and the lists of the newest day. Standard library only | Sonnet · a report over a documented function, with the tables given |
| `tests/tools/test_movers_report.py` on a small built history (no real data, no network) | Sonnet · a tool test with given numbers |
| Run it on `data/cloud-live/state/history-2026-12-02.db` and compare with the evidence: risers at 20%, 2 days, 7 days, gate 20 and 50g: **501 entries, 267 of 378 held 48 h, 92 fell back**; 1 day 503 of 1,175, 3 days 180 of 205; fallers with both steady tests: **97 entries, 48 of 71 still down**, without them 461; **Dreamfoil listed 2026-11-27**, baseline 1466 c; the day after 2026-12-02: **258 risers, 46 fallers**. Explain any difference before going on; a difference in the rule is a finding, a difference in the report's gate or outcome arithmetic is fixed in the report | Opus · the check that the engine function is the rule the evidence measured |
| The CLAUDE.md command line for the tool; the evidence document's §9 and §12.6 "Reproduce" notes point at it | Sonnet · routine documentation |

- **Leaves pending**: nothing (the report has no scenario row).
- **Notes for the comparison.** The engine fires when the baseline window reaches back before an item's first data as long as 4 of its days are known; the scratch refused any anchor whose window went past its oldest loaded block, so expect small differences at the oldest anchors of the 26-day history. E1 (same-day re-fire) matches the scratch. The scratch analysis gated on the mean of `volume_d1` (src `blizzard`) `sold` over the 7 UTC days ending the evaluation day, times the baseline; it evaluated items with at least 84 closes in the last 14 days; a 48-hour outcome needs 24 closes; "entry" is the newest day median on the listing day. The report states the same choices in its header.
- **Verify**: `tools/verify.ps1`. Snapshot byte-identical. No bench.
- **Commit**: `Sudden movers MV2: tools/movers_report.py, the evidence reproduced over engine/risers`

### MV3. The analysis and summary schema 19, then the cloud

| Task | Who · why |
|---|---|
| P1: feed `item.hourly_supply` to the rule; the NULL-quantity check; confirm `hourly_closes` and `hourly_supply` hold one row per hour (the rule counts a repeated hour twice) | Opus · the units series must match the evidence |
| `analysis/market.analyze_item` calls `risers.mover` twice per item; `ItemIntel.movers`; `INTEL_SCHEMA_VERSION` 19 and `ADDED_IN[19]`; the compact form's column; a schema-18 copy has no column; the reader validates each record (S3, S4) | Opus · a contract change read by released apps |
| BZ74, BZ75, FM93; P4's test that an hourly summary keeps `movers` | Opus · cross-version behaviour and a failure path |
| `tools/verify.ps1 -Bench` and `tools/bench.py --summary` on a schema-19 document built from the real history; record the numbers here | Opus · budgets could move |
| Build the document from `history-2026-12-02.db` locally (`python -m ahcloud rebuild` or the analysis alone) and check Dreamfoil's riser record equals RS4's and the counts equal MV2's | Opus · the wiring against the evidence |
| **Deploy the cloud** (ask first; `tools/build_lambda.py`, `cdk deploy`), then confirm the public pointer serves schema 19 beside 18 and a released desktop build still reads 18 unchanged | Opus with the user's go · a shared environment |
| SPEC §5.0's summary field and §3.3.7 "where it runs" → built; ARCHITECTURE's summary node and change log; LESSONS if P1 or P4 found a wrong assumption | Sonnet for the marks · mechanical; Opus for any row whose meaning changes |

- **Leaves pending**: BZ74 (its document half; the page text lands in MV4, so the ID leaves there if the row cannot be split), BZ75, FM93.
- **Files**: `ahsync/analysis/market.py`, `ahsync/intel/contract.py`, `ahcloud/hourly.py` only if P4 fails, their tests, the documents.
- **Verify**: `tools/verify.ps1 -Bench`, `tools/bench.py --summary`. Snapshot byte-identical: no page reads `movers` yet and the addon files do not carry it.
- **Commit**: `Sudden movers MV3: movers in the analysis and summary schema 19 (BZ75, FM93)`

### MV4. The dashboard page

| Task | Who · why |
|---|---|
| P2 and P5 first | Opus · they decide the payload's shape |
| `engine/movers_view.py`: `stage` (both lists; the gate, the sort and its tie-break; the "new" mark; What to do; Source tags from the catalog and recipes; tiles, bar counts, Source counts and footer per gate; the page states, schema 18's included) | Opus · every displayed number, and a rule that must never guess |
| `tests/ahsync/engine/test_movers_view.py`: RS13, RS22, D115–D119, BZ74's page half | Opus for RS13, RS22, D117 and D119 · filter and tag logic; Sonnet for D115, D116, D118 · view rows with given numbers |
| `recommend/movers_page.py` and its test; the page staged in the full refresh; `"movers"` in `web/server.py`'s `PAGES`; SEC24 | Opus · a new route and the refresh's staging |
| The page in `web/static/index.html`: the switch, tiles, filters, table, sparkline, the gate in `localStorage`, the hash routes, every state; drawn from the payload, no arithmetic | Sonnet · dashboard script that only draws a payload |
| Headless render against a real schema-19 summary; compare with the mockup at 1500 px, both directions and every state; update the mockup in the same commit where the page departs from it on purpose | Opus · the final review of a delegated diff |
| `python tools/snapshot.py --update`; review that the only change is `views.movers` (P3) | Opus · a snapshot moved on purpose |
| SPEC §3.5, §8.5 → built with module names; ARCHITECTURE's page nodes and change log | Sonnet · mechanical marks |

- **Leaves pending**: RS13, RS22, D115–D119, BZ74, SEC24.
- **Files**: `ahsync/engine/movers_view.py`, `ahsync/recommend/movers_page.py`, `ahsync/app/refresh.py`, `ahsync/web/server.py`, `ahsync/web/static/index.html`, their tests, `tests/fixtures/worlds/w1.expected.json`, `docs/mockups/sudden-risers.html` if needed, the documents.
- **Verify**: `tools/verify.ps1`, the headless render, `/security-review`. Snapshot moves by `views.movers` only.
- **Commit**: `Sudden movers MV4: the dashboard page (RS13, RS22, D115–D119, BZ74, SEC24)`

### MV5. The documents and the desktop pre-release

| Task | Who · why |
|---|---|
| Sweep: every "planned" for this batch in SPEC, SCENARIOS, ARCHITECTURE and the mockup's header reads "built" with module names; `tests/pending_scenarios.txt` holds none of the 33 IDs; the evidence document's status line | Sonnet · mechanical marks |
| A LESSONS entry for anything the batch found wrong in the evidence or the spec | Opus · it changes meaning |
| Confirm the cloud serves schema 19 (MV3), then cut the desktop pre-release the usual way; open the page on the installed build against the live market and compare the lists with `tools/movers_report.py` on the same day | Opus with the user's go · a release |
| Note the two re-checks in the plan's §4 with their dates | Sonnet · routine |

- **Verify**: `tools/verify.ps1`. Snapshot byte-identical.
- **Commit**: `Sudden movers MV5: documents reconciled, all scenarios built`

## 4. Not in this batch

- Notifications ("an item I hold became a riser"): the first follow-up.
- The addon, the tooltip and the plan: nothing reads a mover. Whether Do next should treat a confirmed riser's stock as "hold" is a planner question for later.
- The assistant's `market_stats` table carrying the record.
- A weekday-matched baseline (the weekend food bumps), a deeper threshold for gear, a config key for any constant.
- **Re-checks**, with `tools/movers_report.py` on the then-current history: at 30 days of data (**2026-12-06**; the history starts 2026-11-06) and at 60 (**2027-01-05**): the threshold, the 14-day end, the gate, the two steady percentages, and who bounces among fallers (evidence §9 and §12.6).

## 5. Risks and open questions

- **The faller advice rests on 21–42 outcomes per phrase**, all from one rising week. If the 30-day re-check contradicts a phrase, the phrase changes; the rule need not.
- **History the walk needs.** Its oldest anchor reads 20 lookback days + 2 sustain + 7 baseline + 7 prior-week days = 36 days of day medians. The analysis reads 90 days of hourly closes (`analysis.market.HISTORY_DAYS`), so this fits; the evidence itself was measured on at most 26 days, so episodes older than that are untested. MV1 pins the oldest-anchor case with a test.
- **Gear's sold-a-day** comes from the app's volume estimate and may be high for epics; the gate inherits it.
- **P2** may reshape the payload; it changes nothing the user sees.

## Appendix: the rule as measured

The scratch analysis's rule, kept here because the scratchpad is temporary. It is the reference for MV1, not the code to commit: `m` is the list of day medians **newest first** (`m[0]` is yesterday), `None` for a day with fewer than 6 closes; `theta` is 20; `flat` is `("bp", 10)` for a faller as approved and `None` for a riser.

```python
def median(values):
    """Median with the SPEC 3.3 even-count rule (floor of the mean of the two middle values)."""
    v = sorted(values); n = len(v)
    return v[n // 2] if n % 2 else (v[n // 2 - 1] + v[n // 2]) // 2

def block_medians(closes, now_h, blocks, min_closes=6):
    """closes: {hour: close copper}. Block j covers hours [now_h-24(j+1), now_h-24j); now_h is a UTC midnight."""
    out = []
    for j in range(blocks):
        v = [closes[h] for h in range(now_h - 24 * (j + 1), now_h - 24 * j) if h in closes]
        out.append(median(v) if len(v) >= min_closes else None)
    return out

def fired(m, a, theta, sustain, base_days, down, flat=None, min_base=4):
    """The baseline when the rule fires at anchor a (days back), else None."""
    if a + sustain + base_days > len(m): return None
    now = m[a:a + sustain]
    win = m[a + sustain:a + sustain + base_days]          # newest first: win[:3] newest, win[-3:] oldest
    base = [x for x in win if x is not None]
    if None in now or len(base) < min_base: return None
    b = median(base)
    if down:
        if max(now) * 100 > b * (100 - theta): return None
        if flat is not None:
            kind, pct = flat
            if 'b' in kind:      # the baseline itself is level: its 3 oldest days against its 3 newest
                new = [x for x in win[:3] if x is not None]; old = [x for x in win[-3:] if x is not None]
                if not new or not old or median(old) * 100 > median(new) * (100 + pct): return None
            if 'p' in kind:      # the week before the baseline was not higher than the baseline
                prior = [x for x in m[a + sustain + base_days:a + sustain + 2 * base_days] if x is not None]
                if len(prior) < min_base or median(prior) * 100 > b * (100 + pct): return None
    elif min(now) * 100 < b * (100 + theta): return None
    return b

def mover(m, theta=20, sustain=2, base_days=7, down=False, flat=None, max_days=14, lookback=20):
    """The episode open at anchor 0, or None: walk the anchors oldest to newest with the baseline frozen."""
    ep = None
    for a in range(min(lookback, len(m) - sustain - base_days), -1, -1):
        if ep is not None:
            x = m[a]; b = ep['baseline']
            back = x is not None and ((x * 200 > b * (200 - theta)) if down else (x * 200 < b * (200 + theta)))
            if back or ep['start'] - a + sustain > max_days: ep = None
        if ep is None:
            b = fired(m, a, theta, sustain, base_days, down, flat)
            if b: ep = {'baseline': b, 'start': a}
    if ep is None: return None
    known = [x for x in m[0:ep['start'] + sustain] if x is not None]
    ep['held_days'] = ep['start'] + sustain
    ep['level'] = known[0]
    ep['extreme'] = min(known) if down else max(known)
    prev = known[1] if len(known) > 1 else None
    b = ep['baseline']; x = ep['level']
    if down:
        ep['state'] = 'recovering' if x * 100 > b * (100 - theta) else 'falling' if prev and x * 100 <= prev * 95 else 'holding'
    else:
        ep['state'] = 'fading' if x * 100 < b * (100 + theta) else 'rising' if prev and x * 100 >= prev * 105 else 'holding'
    return ep
```

How the evidence used it: day blocks ending at 00:00 UTC; evaluated once per complete day; the units flag compared the median `qty` of the two sustain days with the median over the 7 baseline days (`units × 10 ≥ units_before × 13`); the gate and the outcomes as in MV2's notes. Two things the scratch code leaves to MV1: the walk ends an episode and may re-fire **on the same anchor** (SPEC says the rule may fire again "from the next day": pick one, pin it with RS5 and RS6, and say so in §1), and `held_days` counts calendar days, unknown days included (RS9).
