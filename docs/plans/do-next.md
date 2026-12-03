# Do next: plan (2026-11-29)

Status: **design approved by the user 2026-11-29** (mockup [docs/mockups/do-next.html](../mockups/do-next.html), commit `3edd459`; spec merge `b240a10`: SPEC §3.4D.11 and the planned rows in §3.4D.6, §3.4D.7, §3.5, §3.6, §4.3, §8.5). The scenarios PF31, PF32, DN1–DN14, D109–D114, A107–A113, UI32, SEC23 and EX26 are pending. §6's questions 1–4 were answered on 2026-11-29 (§1, 15–18). **Standing approval given 2026-11-30.** Milestones M1–M7 then run one at a time, in three PRs. **M1–M7 built** (M7 on 2026-12-02); the batch's IDs are out of `tests/pending_scenarios.txt`.

## 0. The objective

One ranked "Do next" list replaces the addon Portfolio tab's sections and the dashboard Portfolio page's tiles and cards. The dashboard's Today page becomes its Now group. A `min_profit` floor joins the planner. SPEC §3.4D.11 is the design, and this plan does not restate it.

Done means:

1. All 37 pending IDs have tests and are out of `tests/pending_scenarios.txt`.
2. The existing rows SPEC §3.4D.11 lists as revised are revised in the milestone that changes them.
3. `tools/verify.ps1` passes at every milestone, with the snapshot diff this plan predicts.
4. `/ahp perf` and `tools/bench.py` stay inside their budgets.
5. SPEC and ARCHITECTURE say "built", with module names.

## 1. Decisions already made

The user, 2026-11-29:

1. **One list.** One ranked Do next list replaces the Portfolio tab's sections and the dashboard Portfolio page's tiles and cards. Dashboard Today is its Now group. The addon has no Today tab: Now is Today. The Week page is unchanged in this batch.
2. **Now and Later.** Now is every action doable at this moment, with no time window, recomputed live. Later is what is not doable yet, and it shows what it waits for.
3. **Ranking.** By adjusted profit (D.2). Rows show the expected net; the adjusted value is never shown, in the addon or on the dashboard (user, 2026-11-30). Ties: the sooner sale, the higher chance, item name, character, row id.
4. **The cut.** Top 8 rows in the addon, 10 on the dashboard. Each group ends "+ n more · +X". Details removes the cut. Hidden rows stay funded and counted (A84).
5. **Not funded.** One line with a hover. The full list is a dashboard sub-page with 3 groups.
6. **Positions.** Those needing an action merge into the list, ranked by est. net now and deduped against funded rows. Waiting ones are a count. Reconcile ones join "to decide".
7. **Mail steps.** Ranked by their chain's net, Net "—", counted 0 in totals.
8. **Header.** Free (gold in hand) · tied up · this list. Capacity and the rest go under Details.
9. **A timed buy, offered now.** A buy timed for a later, cheaper hour is offered in Now at today's price when it still clears the minimum, with the note "or buy Tue 20:00, when cheaper, for +90s extra profit".
10. **`min_profit`.** A planner floor, not a view filter. Default 1g. Adjustable on the dashboard (`POST /api/min_profit`). It applies to the whole opportunity's net (all batches; a chain counts once). Sell stock is exempt. The addon uses the exported `oppNet`.
11. **Later rows show their path to profit** ("craft when … → post Sun 10:00 → sells best Sun 18:00 (+12% over its average price)"). Hovering When shows the best times to sell, from existing engine numbers (`how`, `sales_how`, `sell_score`).
12. **Controls.** Risk tolerance, Min profit, Min chance, Skip, Details.
13. **Tracking stays automatic** (SPEC §3.4.1). Skip is the only manual step.
14. **Proceed now.** Don't wait for the planning-algorithm rework.

Answered while planning (the user, 2026-11-29):

15. **The addon learns `min_profit` from the plan file.** It is appended to the `portfolio` string, and the addon decides "under the minimum" live from `oppNet` (§6 Q1). EX18 and EX26 gain the field.
16. **Best times use the windows already exported.** The hover lists the item's top 3 selling windows and top 3 buying windows from `MarketIntelligence.lua`'s `sellWindows` and `buyWindows`. There is no 7 × 24 strip, no new export and no custom frame (§6 Q2; SPEC §3.4D.11, DN12, A110 and the mockup changed to match).
17. **An early purchase of a funded timed buy opens a position** (§6 Q3). Tracking matches it at any time before its slot, so tied up stays and the re-plan never buys twice (SPEC §3.4.1 planned note, §3.4D.11, A113).
18. **Partial cover in the dedupe: any overlap shows the funded row only** (§6 Q4), so the same gold is never counted twice.
19. **Three PRs**: M1–M3, M4–M5, M6–M7, after the design PR.
20. **Nothing is cut off in the addon** (2026-11-30). Rows wrap long item names and When onto a second line, and an extra note gets its own line. Hovers show the item tooltip and the full When text. The window's default size grows to 640 × 480 so 8 rows fit. This goes in M4, with the goldens of every tab that the new default size moves.
21. **Best times show prices and "5/6 wk"** (2026-11-30). Every sell and buy window shows its price each (`med30` × `how_avg`, half up, the Gathering rule); a buy window ends "<weeks seen>/<weeks of data> wk". The adjusted profit is never shown (decision 3). The weeks of data is a new trailing field on the `I` line, built in M3.

Taken while planning, from the code. Opus confirms each in the milestone named and appends the outcome here:

- **P1, `EXPORT_VERSION` rises once, in M1 (10 → 11), on both sides.**
  - It cannot wait for M3. `Reselect.Status` returns nil for a reason code it does not know (`Recommend/Reselect.lua`, its last branch), so an older addon would fund rows AHSync excluded as under the minimum.
  - M3's fields trail under 11. An absent trailing field decodes to nil and means "unknown", never an error, and a test proves it.
  - No release or pre-release is cut between M1 and M3.
  - This keeps EX26's "rises by one". EX26 leaves pending in M3, when its whole row is true.
- **P2, existing scenarios pin `min_profit` 0.**
  - The mockup world's nets are in silver, so a 1g default would empty it.
  - `tests/support/mockup_export.py`, `portfolio_worlds.py` and `plans.py` pin 0, so the rows SPEC lists as unchanged stay unchanged.
  - The config default (10000) arrives through `config.portfolio_settings`. `tools/snapshot.py` runs on Config defaults, so w1 runs at 1g.
- **P3, the dashboard's clock.**
  - The staged payload holds the rows with their times and `cost_now`. Now/Later, the order and the cut are applied at request time with `now_ms`, as `cooldowns_render` is in `web/server.py`.
  - The whole-plan snapshot therefore stays deterministic.
- **P4, new frame code goes in a new file.** `UI/MainWindow.lua` is 882 lines, so the Do next frame code goes in `UI/DoNextTab.lua`, as CD4 did with `CooldownsTab.lua`.
- **P5, `selection.py` is split before it grows.**
  - It is 916 lines, and the minimum profit plus reason 6a would cross 1,000.
  - M1 first moves the eligibility and empty-state half (`Eligibility`, `static_reason`, `REASON_CODES`, `reason_code`, `empty_state`) to a new `engine/eligibility.py` with its mirrored test, behaviour unchanged.
  - `engine/portfolio_view.py` (841 lines) does not grow either: new payload builders go in `engine/do_next_view.py`.

Confirmed or decided in M1 (2026-11-30):

- **P1 done.** `EXPORT_VERSION` is 11 on both sides. `K` lines end in `oppNet`; the portfolio string ends in `minProfit`. Absent fields decode to nil (tests in `Market_spec`, `Plan_spec`).
- **P2, as built: the engine's default is 0, the config's 10000.** `PortfolioSettings.min_profit` defaults to 0, so every test builder keeps its rows without pinning; `config.portfolio_settings` passes the config's 1g. The app-level tests built on `Config()` (`test_refresh.py`) pin `min_profit=0`.
- **P5 done.** `engine/eligibility.py` holds `Eligibility`, `static_reason`, the minimum profit, the reason codes and `empty_state`; `selection.py` is the fill and the swap.
- **`oppNet` travels in the staged candidate JSON** (`candidate_to_json(c, opp_net)`), so no table changes; a row staged before M1 exports an empty field and the addon then trusts the exported status.
- **A113, as the code stood:** a purchase 57 h before its Tue 20:00 slot matched nothing, for two reasons: it was outside the 24 h window, and 56s 60c each is above the planned 53s 60c. It still updated inventory and cost; the action stayed pending; the re-plan would see the 30 as owned stock (inferred, not run: and could fund the timed buy again).
- **A113, the fix:** `tracking.OpenAction.now_price`, the most an early purchase pays each. A buy with it set also matches any time before its 24 h window, at or below that price; inside the window the planned price rules as before. Its source is today's unit price from `cost_now`, which M3 builds: M3 fills `now_price` in `recommend/tracking_pass.py`. Until then it is None and nothing changes.
- **The w1 snapshot moved as predicted:** `exportVersion` 11; every `K` line ends in `oppNet`; the portfolio string ends in `;10000` with the new `configVersion` (310486434); one opportunity left, the 4239 disenchant netting 18s 25c (now `min_profit`), so `allocated` fell by its 24s and the portfolio, today and week views changed only for it.

Decided in M2 (2026-11-30):

- **DN5's last number was wrong.** At 21g 40s the net now is 5g 50s − (21g 40s − 16g 8s) = 18s, not 16s. The row is corrected; the rule and the outcome (under 1g, so Later) are unchanged.
- **The rule's inputs are plain records** (`do_next.Row`, `Timed`, `Settings`): every text that needs the clock (slot, post and window times) comes in already written, so the twin needs no clock formatting. The best-times lines take `med30`, the window's `how1000`, its chance or weeks and the item's weeks of data.
- **A bottom-line short reason** is made from the D.6 status text (`short_reason`), with the risk and gold reasons' "more room" passed in; an unknown status shows as itself.

Decided in M3 (2026-11-30):

- **No `positions` column.** The kind lives in the snapshot's position rows (JSON), which the hourly pass already rewrites (`positions_pass.reevaluate` → `replace_snapshot_positions`); a ten-field row stored before M3 exports an empty kind until the next plan run or hourly pass.
- **The kind** (`position_views.next_kind`): reconcile while it needs reconciliation; now for the facts' own action, Ready to sell, an undercut listing, a processing step or plan step whose time has come; else waiting.
- **`cost_now` is per batch**: each buy-for-later batch is priced on the run's book after its earlier batches (`candidates.book_cost`, per unit, cheapest first); a row's `cost_now` is the sum over its funded batches. `CANDIDATE_SCHEMA_VERSION` 3.
- **A113's source:** `tracking_pass._now_prices` reads the funded buy-for-later candidates from `export_candidates` and gives each opportunity's first candidate id ceil(Σ cost_now ÷ Σ units); an opportunity whose book lacked a batch's units gets none.
- **The weeks of data** is the most weeks any hour of the item's `how` was seen (`market_lua.data_weeks`), so no window shows more weeks than the total.
- **DN6's data agrees on both sides:** sell stock is generated from held lots (bags, bank, mail), never from listed units, so a listed position (relist) is never covered by a funded stock row; the feeders mark `stock` for `sell_stock` rows (the `K` strategy on both sides) and match by character and key.

Found by the independent review of M1–M3 (2026-11-30), fixed in M3:

- **An early purchase had no lower time bound**: any old unmatched purchase of the item could complete a new timed buy. It now counts only from 24 h before the plan run that made the action (`OpenAction.run_at`).
- **Inside 24 h of the slot the planned price ruled**, so a Now offer taken at today's price never matched and the re-plan could buy again. Before its slot an offered buy now matches at or below the higher of the planned and today's unit price.
- **`book_cost` priced gear by the unit**; gear is bought by the whole auction (`flips.buyable`, R30), so it now takes whole auctions.
- **Open for M4**: the addon's empty block still says "every candidate is excluded" where the dashboard shows 6a; the new tab's empty state (DN14) uses `eligibility.empty_state`'s reasons, so M4 ports 6a to the addon.

From the wow-adapter consult before M4 (2026-11-30), to apply in M4–M5:

- **The list height is hard-coded** (`MainWindow.lua`: `list:SetHeight(ROWS*ROW_HEIGHT)` and the page budget): a 640 × 480 window alone shows nothing more. Derive the list height from the window height (minus the header and footer).
- **The window is neither resizable nor remembered today**: there is no resize grip, no `OnSizeChanged` and nothing saved in `AHProfitDB`; `SetResizable` and the min bounds do nothing without a grip. SPEC §3.4D.11 ("its minimum, resizing and remembered size are unchanged") and §4.3 claim otherwise. **Open for the user:** correct the spec (a fixed 640 × 480 window) or add a grip and a saved size.
- **Pool**: the tab has 12 pooled lines; the Do next list needs about 24 (rows, notes, group heads, more lines, path and bottom lines). `UI/DoNextTab.lua` gets its own pool, built on first show, with cells for its set only.
- **Wrapping**: copy `AnchorTall` (word wrap, top-aligned, height from `ViewModel.WrapCount`) for Item and When, with a few px of margin; the extra note is its own pooled line (`PlaceNote`-style). An under-estimated height cuts text, which breaks UI32, so the in-game check matters.
- **Hovers**: `Adapter.ShowItemTooltip`, `Adapter.ShowTooltipLines` (`{text, rgb, wrap}` or `{left, right}`), one hit button per cell as `CooldownsTab` does; no new Adapter call or UNVERIFIED mark. The `GameTooltip` stub records only text; extend it if A110 asserts colour or wrap.
- **Combat**: the window's event-driven refresh is not gated on combat today; route it through `Events.RunWhenSafe("window.refresh", …)`. Keep the engine call inside `Compute`'s pcall; scrolling only re-pages.
- **M4's in-game check** is the 640 × 480 window (not 440): two-line rows not cut off at the real font, `/ahp perf` during a full scan, and whether the size comes back after /reload.

Decided in M4 (2026-11-30):

- **The tab's tests use the addon's own test world**, not the mockup's numbers: A107–A110 and UI32 run on `portfolio_world.DoNext()` (A79's world with a buy timed for Tue 20:00 offered now, a Later Silk buy, a Copper Bar mail chain and the positions' kinds), and their SCENARIOS rows were rewritten with its hand-checked numbers. The mockup world would have needed a second Lua world built through the live reselection for the same behaviour.
- **A row is an opportunity**: the funded batches of one opportunity (`Reselect.Parse`) are summed (qty, cost, net, `costNow`), with the first batch's sale, chance and buy hour, as the dashboard's `OppRow` does.
- **Today's price for a timed buy** is the live book's cost for the opportunity's units when a scan has them (`BookCost`, a unit at a time as `Reselect` reprices buys), else the export's `costNow`. A buy the live repricing already moved to now (`rc.buyNow`, A76) is a plain Now row.
- **The path's post time** is 8 h before the sale, config `post_lead_hours`' default: the addon files don't carry the setting. The path is drawn only when the sale falls in one of the item's selling windows.
- **A craft waits** when one of its inputs is in another character's open mail to it (`Plan.IncomingMail`); in the exported candidates no input names mail as its source, so this is the only signal the addon has.
- **A position's kind** is read only from an exported position and only as now, waiting or reconcile: a local position's `kind` is its event's (buy, craft), so it waits (found by A81; LESSONS).
- **The empty block keeps D.7's text** ("Nothing funded: risk budget exhausted" …), with 6a ported; the mockup's reworded block was updated to match, as was its "Min 50%" label (the window keeps "Min chance: 50%").
- ~~**Details' positions** are drawn in the row columns (item, qty, cost, net, then stage and next action in When), not as a separate table.~~ Superseded 2026-12-01: Details lists no positions (the user, after trying M4: "just showing me my inventory"); positions with an action now stay rows, the rest the bottom line's counts.
- **The list height is derived from the window's height** (480 − 82 − 34 = 364 px) for the Do next list only; the other tabs keep their 12 pooled rows, so their goldens moved only by the window's new height and the Details button.
- **Event redraws wait for combat to end** (`MainWindow.RefreshShown`, `Events.RunWhenSafe("window.refresh")`) for a finished scan, a rule change and a bag change.
- **The wow-adapter review of M4** (2026-11-30): no crash in normal use. Fixed: the Do next drawing runs inside pcall (a failure is the footer line "couldn't draw: …", A5) and so does the best-times hover; a scroll closes the tooltip; the hit frames anchor to the line alone; the bottom line's parts take `GetStringWidth`; the palette table is made once. Left for the in-game check: a row whose real font wraps once more than `WrapCount` estimates overlaps the next line.
- **Details is on by default** (the user, 2026-12-01, after trying M4 in game): `MainWindow.Details()` is on unless `AHProfitDB.doNextDetails` is false; the compact-view tests (A109, A110, UI19, UI32) turn it off. The dashboard's Details (M6, D111) follows the same default.
- **The best-times hover shows each window's change against now, coloured by its chance** (the user, 2026-12-01, after trying M4 on the live market: the 24 h chance was 100 % on 31,000 of 40,000 windows, and half the plan's items have no buying window). The "% sells" text is gone; a line is green at 80 %, amber at 50 %, red under it (`window_tone`); windows seen in under 2 weeks are not shown (`window_shown`); a side with none says why. The test world's Thick Leather median moved from 69s 50c to 5s 60c, its own price level (the M4 fixture had it ten times too high, which the change against now exposed).
- **The item tooltip's Best Buy / Best Sell Time follow the best-times hover** (the user, 2026-12-01: the item tooltip still read "… · 100%" with one window, "I expect to see both best buy and best sell and multiple times for each"; TT38 revised): up to 3 windows a side seen in 2 weeks or more, each with its time block, the plan's price for that hour (unchanged) and its change against now, coloured by its percentage; both titles always show, saying why when a side has none. The tooltip keeps the plan's window price; the Do next hover now uses it too (next entry). The dashboard's item detail (D105) keeps one window.
- **Both best-times hovers price a window the plan's way** (the user, 2026-12-01: "they should be consistent"; supersedes decision 21's `med30` × `how_avg`): `do_next.sell_window_line` / `buy_window_line` take the price, the Lua hover prices with `DoNextLines.WindowPrice` (`Prices.SlotPrice`, moved from `Tooltip.lua`), and M6's dashboard hover prices with `plan.slot_price`. `do_next.window_price` is removed. Each tooltip window's change against now is coloured by the better side (selling above now green, buying below now green).
- **Every best-time line shows its weeks, and the hover says what the colour is** (the user, 2026-12-01, on Green Power Crystal: "3/3 wk" in amber looked contradictory, and its sell lines had no weeks): selling lines end "· 5/6 wk" as buying lines do, in the Do next hover and the item tooltip; the hover's headings both say "weeks seen" and a muted line under its title reads "colour: the chance at that price". The colour's meaning is unchanged.
- **M5 as built** (2026-12-01): the tab without a snapshot turns `ViewModel.Today`'s rows (Min chance 0; the list applies it) into Do next rows (`PortfolioView.OwnBuild`), so A15, A52, A71, A74 and the old Today layout tests now read the Do next list; record lines stay on the AH panel's Post list. The minimap repeats the window's Now and Later headings exactly (`WindowLines.NowLater`; the user, 2026-12-01: it read "40 actions" from the old Today count while the list showed far fewer). A113's addon half needed no code: `Adapt.Unexecuted` already drops a candidate a local position executed; A113 is its test. UI9 now checks the fixed size; its golden is gone.
- **The window stays a fixed 640 × 480** (the user, 2026-12-01, after mockups of the fixed window's wrapping and a resizable one): SPEC §3.4D.11 and §4.3 corrected; the unused `SetResizable` and min-bounds calls removed from `MainWindow.lua`.
- **The dashboard's item detail (D105) lists windows as the item tooltip does** (the user, 2026-12-01): up to 3 a side seen in 2 weeks or more, each with its time block, the plan's price, its change against now coloured by the better side, and the line coloured by its percentage; both titles always, saying why when a side has none. Built in M6 (task below); D105 is revised there.

Decided in M6 (2026-12-02):

- **Stage facts, render per request** (P3 as built): `do_next_view.stage` stores each row's facts with its times in ms; `render` places, orders, cuts and writes every text at the request's clock, for each Min chance step, cut and uncut (8 renderings; the page picks one). A payload staged by an older build answers "no refresh yet" until the next refresh. The assistant's `get_page` reads `assistant_view`: one ranked list, no hovers.
- **The tests' worlds** (as M4): D109 and D111 run on DN9's twelve rows staged as facts (`do_next_world.dashboard_payload`); D110 runs end to end on the refresh fixture world (50s leaves both of its moves under the minimum, 10s funds them); D112 on the dashboard mockup world with one row relabelled under the minimum. Their SCENARIOS rows were rewritten with those numbers.
- **The dashboard's foot follows D109, not DN13's addon line**: separate parts ("1 position waiting", "9 not funded · best: X (Character), …", "2 need a decision", the hidden line), each with its hover or link.
- **No adjusted value anywhere on the page** (D111 over "the pool card unchanged"): the pool card under Details loses its Adjusted column (`do_next_view.pool_card`), per the user's 2026-11-30 rule.
- **The Do next hover prices windows as the addon does, at the request's clock** (the user, 2026-12-02, superseding M6's `IntelWindow.expected_price`): `do_next_view.window_price` is `plan.slot_price` from the values the market file carries (published level and bounds, trend in tenths, ratio in thousandths), so a refresh-time forecast and its unrounded inputs can no longer differ from the addon by a copper. A110 pins one case on both sides (5s 60c, +1.2 %/day, ×1.090, Mon 10:38 to Thu 19:00: 6s 35c). The item detail (D105) keeps `expected_price`: it is built at the refresh, with the price now of that moment, and has no "· now".
- **A craft waits only for a mail step to its crafter inside its own opportunity**, as the addon's `WaitsFor` (crafts only); a position whose next action is "collect" shows the MAIL badge and the strategy "Position".
- **A timed buy's planned cost is the buy alone** (the user, 2026-12-02, after the M6 review): `net_now = net − (cost_now − gold_buys)`, and the cost shown now is `gold − gold_buys + cost_now`, so the deposit counts once and stays in Cost. The addon reads `goldBuys`, a trailing field on a timed buy's K line (no version rise: an absent field falls back to the whole gold). DN5, D109, EX26 revised; LESSONS.
- **Empty state**: the bottom line stays even when no row is left (found in the headless render: the card, and with it the "not funded" link, disappeared).

Decided in M7 (2026-12-02):

- **Today reads the Portfolio's staged payload** (`do_next_view.today_render`; the server and the assistant read the `portfolio` view for `today`), so the two pages can never disagree about Now and no Today payload is staged. The Character filter and each Min chance step are engine-made views; Search only hides the shown rows. The strip counts the whole Now group of the chosen characters (Min chance aside); Free is every character's gold.
- **The old Today's plan-level rows stay the Week page's** (and the addon's `ViewModel.Today`): D38, D58, D60, D62, D64 and D66 now test Week; D1 and D16 stay as the addon's list (its Lua tests); D2, Today's dashboard-only filter at 0, is retired.
- **D58's exception does not carry over to the dashboard**: Today's Min chance is the Do next rule's (DN10) and hides a volume-unknown row like any other; the addon's own list keeps D58. The user, 2026-12-02: follow the Do next rule (no exception on the dashboard).
- **Dead code retired under coverage**: `plan_views.today_view`; `portfolio_view`'s tiles, sections B and C and their helpers (`today_row` is now `opp_cells`); the addon's `PortfolioView.ProfitPct` and `BuyTime` (called by nothing since the tab and the tooltip were rebuilt; A76's "now · cheaper than …" line is no longer drawn, its row revised).
- **D114's browser** is the machine's Chrome or Edge, driven over the DevTools protocol by `tests/support/headless.py` (standard library); the test skips where none is installed.

## 2. Working rules

- **Scenario first.** Each test is named after its ID. Its ID leaves `tests/pending_scenarios.txt` in the same commit.
- **Bugs.** A bug found on the way gets its reproducing row first, then the fix, then the SPEC rule it corrects and a LESSONS entry.
- **The twin.** `engine/do_next.py` is pure: `now_ms` in, no I/O, and every sort is a full tie-break ending in the row id. `UI/DoNext.lua` matches it formula for formula. Both run `tests/scenarios/do_next.json`, and a change to one changes the other in the same commit.
- **No arithmetic in `web/` or frame code.** Every total, cut, count and text is made in `engine/do_next.py`, `engine/do_next_view.py` or `UI/DoNext.lua`. Money is summed from the rows' shown, half-up values.
- **Funding is untouched by the view.** The cut, Min chance, Details and the timed-buy offer never change the funded set. Only `min_profit` and the A113 fix touch planning.
- **The addon only looks up and compares.** The list is built on show, on tab switch and on the existing debounced events. No `OnUpdate`, nothing in combat, pooled lines. `Adapt.Current()` and the kept crafts (A105) are reused, never recomputed for the list.
- **Coverage.** Engine branch coverage stays at 100% in every milestone. Code a revised row no longer exercises is removed in that milestone, and M7 sweeps the rest.
- **Verification.** `tools/verify.ps1` in the milestone's worktree. The snapshot is byte-identical unless the milestone says it moves, and then the diff is reviewed against the list given. `-Bench` where marked. Dashboard milestones add a headless render of the real pages.
- **Git.** One worktree per milestone, never `cd` into it. One commit per verified milestone on a `ctn-RCP-000-do-next-…` branch, pushed, with a PR for the user. Nothing is committed to `main` or merged by the session. Suggested PRs: M1–M3, M4–M5, M6–M7.
- **Security.** `/security-review` runs on the branch that carries M1 (a new POST) and again on M6–M7.
- **Consults.** Consult `wow-adapter` before M4 and M5.
- **Delegation.** Sonnet's diffs are reviewed by Opus before the milestone's commit. Sonnet escalates anything not in its brief.

## 3. Milestones

### M1. The minimum profit, and the early timed buy checked

| Task | Who · why |
|---|---|
| Split `selection.py` (P5): move the eligibility and empty-state half to `engine/eligibility.py` and its test, imports updated, behaviour unchanged | Opus · cross-module move under the coverage and convention checks |
| `min_profit` in config: int copper, 0–1,000,000, default 10000, `with_setting`/`write_setting` writer, `PortfolioSettings.min_profit`, `CONFIG_VERSION_KEYS`; test builders pin 0 (P2) | Sonnet · a config key with bounds |
| The exclusion: "Under the minimum profit (<n> net, minimum <m>)" after Missing materials, on the whole opportunity's net (Σ its batches in `allocation.picks`), sell stock exempt; reason code `min_profit`; `empty_state` 6a with the best row. Lua twin in `Engine/Portfolio.lua` | Opus · selection logic with a ported twin |
| PF31 as a shared scenario (`tests/scenarios/`) in Python and Lua; PF32 | Opus · the numbers decide a planner rule |
| Export: `oppNet` trailing on every `K` line (the opportunity's net on each batch, so trimming can't lose it); `EXPORT_VERSION` 11 on both sides (P1); `Market.DecodeCandidate` reads it; `Reselect.Status` applies it live against the threshold from the portfolio string (§6 Q1) | Opus · export contract, FM34/FM35 |
| `POST /api/min_profit`: the six allowed values, Host/Origin/token, only the `min_profit` line rewritten, re-plan without a history read, plan file rewritten, `min_profit_not_saved` Status; SEC23 | Opus · a trust boundary |
| **A113's planner half** (§1, 17). First build the case in Python as the code stands: 30 Thick Leather bought 57 h before the Tue 20:00 slot (outside `tracking.MATCH_WINDOW_MS`), then a re-plan. Record what it does in §1. Then extend matching: a confirmed purchase of a funded timed buy's character and item, at or below today's unit price, matches before its slot, so it opens a position and the re-plan plans its sale, never a second buy. Pin both with tests; mark SPEC §3.4.1's planned note built | Opus · tracking and planner behaviour, several writers |
| Review each w1 opportunity that left the plan against its `oppNet` | Opus · a snapshot moved on purpose |
| SPEC §3.4D.6, D.7, §3.5, §3.6 "planned" → "built" with module names; revise EX18; LESSONS if A113 found a wrong assumption | Sonnet for the marks · mechanical; Opus for any row whose meaning changes |

- **Leaves pending**: PF31, PF32, SEC23.
- **Files**: `ahsync/config.py`, `ahsync/engine/{selection,eligibility,allocation,portfolio,tracking}.py`, `ahsync/recommend/tracking_pass.py`, `ahsync/export/{portfolio_lua,market_lua}.py`, `ahsync/recommend/portfolio.py`, `ahsync/web/server.py`, `addon/AHProfit/Engine/Portfolio.lua`, `addon/AHProfit/Core/{Market,Plan}.lua`, `addon/AHProfit/Recommend/Reselect.lua`, `addon/AHProfit/UI/PortfolioView.lua` (the code's text), `ahsync/engine/portfolio_view.py` (reason detail, excluded order), their tests, `tests/support/*`, `tests/scenarios/`, the docs.
- **Verify**: `tools/verify.ps1 -Bench` (every `K` line grows; the market file's budget is 3 MB).
- **Snapshot moves, reviewed**: `exportVersion` 11 in both files; every `K` line ends in `oppNet`; the portfolio string's `configVersion` (and `minProfit`, per Q1); and the actions, `portfolio`, `today` and `week` views only where a w1 opportunity nets under 1g in total. Any other diff is a finding.
- **Commit**: `Do next M1: the minimum profit in selection (PF31, PF32, SEC23), oppNet in the export, the early timed buy checked`

### M2. The rule, not wired

| Task | Who · why |
|---|---|
| `engine/do_next.py`: row sources (funded opportunities, actionable positions, mail steps), dedupe (DN6), Now/Later (DN3, DN4), the timed buy at today's price (DN5), order (DN1, DN2), cut and groups (DN8, DN9), totals and Min chance (DN10), header (DN11), path and best times (DN12), bottom line (DN13), empty (DN14) | Opus · a new engine algorithm |
| `UI/DoNext.lua`, the twin, with no WoW calls | Opus · formula-for-formula port |
| `tests/scenarios/do_next.json` (DN1–DN14) and the Do next world builder `tests/support/do_next_world.py`, from the mockup's numbers | Sonnet · scenario fixtures with given numbers; Opus checks each `why` |
| Invariants (SPEC §8.7), fixed seed: each group's header equals its rows, shown and cut; this list = Now + Later; a mail adds 0; cut, Min chance and Details change no total and no funded id; every funded opportunity appears exactly once; the order is the same for any input order; Python and Lua agree on generated cases (`tools/gen_properties.py`) | Opus · cross-module invariants |
| `.toc` entry, `tools/gen_lua_fixtures.py` picks up the new file, SPEC "Modules (planned)" → built, §8.5 map | Sonnet · mechanical |

- **Inputs are plain records**, so M3–M7 only feed them: rows with net, adjusted, sale ms, chance, action ms, waits-for, `cost_now`, the position kind and the best-times numbers.
- **Leaves pending**: DN1–DN14.
- **Files**: `ahsync/engine/do_next.py`, `addon/AHProfit/UI/DoNext.lua`, `addon/AHProfit/AHProfit.toc`, `tests/ahsync/engine/test_do_next.py`, `tests/addon/UI/DoNext_spec.lua`, `tests/scenarios/do_next.json`, `tests/properties/`, `tests/support/do_next_world.py`, the docs.
- **Verify**: `tools/verify.ps1`. Snapshot **byte-identical**.
- **Commit**: `Do next M2: the Do next rule in Python and Lua (DN1-DN14), with its invariants`

### M3. What the rule needs from the export

| Task | Who · why |
|---|---|
| The position's next-action kind (`now`, `waiting`, `reconcile`), derived beside the text in `position_views.evaluate`, carried by `positions_pass` into the stored snapshot rows, trailing in `position_text`. A stored snapshot from the previous build has 10-field rows: read both until the next plan run. Decide whether `positions` needs a column for the hourly re-evaluation; if it does, an idempotent migration | Opus · several writers of one stored shape |
| `Plan.DecodePosition` reads the tenth field. Today it splits on ";" and ignores extra fields, so the trailing field is tolerated. Confirm no `nextAction` text can hold ";" | Opus · export contract |
| `cost_now` for a timed buy: units cheapest first from the run's book (`flips.auctions` over the facts), None when the book lacks them; exported trailing on the candidate; staged for the dashboard (P3). The addon uses the live scan when it is newer than the market file (`WindowLines.LevelsOf`, `Reselect`'s book cost), else the exported value | Opus · a displayed number with two sources |
| The dedupe's data: Python has `Candidate.owned_claims` (character, key, units); the addon has the `K` inputs' `own` source and the position's key and `unitsLeft`. Confirm both sides decide DN6 the same way, including whether sell stock is ever generated for **listed** units (§5) and partial cover (§6 Q4) | Opus · a cross-side rule |
| The item's weeks of price data, trailing on its `I` line (decision 21): the weeks the item's hour pattern was built from; `Market.Decode` reads it, absent → nil ("5 wk") | Opus · export contract |
| A113's source: `tracking_pass` fills `OpenAction.now_price` from the timed buy's `cost_now` ÷ units, rounded up (M1 built the rule) | Opus · tracking, several writers |
| EX26's test; the parsers' absent-field tests (P1) | Sonnet · parsers of a documented format |
| SPEC §3.5 formats built; ARCHITECTURE's export contract and change log | Sonnet for the marks; Opus if a format departs from the spec |

- **Leaves pending**: EX26.
- **Files**: `ahsync/engine/{position_views,positions}.py`, `ahsync/recommend/{positions_pass,portfolio}.py`, `ahsync/state/positions.py` and `ahsync/db/` only if a column is needed, `ahsync/export/{portfolio_lua,plan_lua,market_lua}.py`, `addon/AHProfit/Core/{Plan,Market}.lua`, their tests, the docs.
- **Verify**: `tools/verify.ps1 -Bench` (both files grow; budgets 3 MB and 200 KB).
- **Snapshot moves, reviewed**: every `positions` line gains its kind; timed-buy candidates gain `cost_now`. **Actions and page views are byte-identical.**
- **Commit**: `Do next M3: the position's next-action kind and the timed buy's price now in the export (EX26)`

### M4. The addon's Portfolio tab

| Task | Who · why |
|---|---|
| Feed `DoNext` from `Adapt.Current()`, `Plan.LivePositions`, the plan's mail steps and live gold; replace `PortfolioView.Build`/`Lines`' three sections with the header, Now, Later, the "more" lines, the path line, the bottom line and the footer (A107) | Opus · UI logic over live state |
| Details, kept in `AHProfitDB`: the capital line, the per-row sub-line, all rows, the positions list (A108) | Opus · state kept across /reload |
| Hovers: not funded, to decide (Blacklist or Keep), waiting (A109); best times from the decoded `sellWindows` and `buyWindows` in a plain tooltip (A110) | Opus · tooltip code at the Adapter boundary |
| `UI/DoNextTab.lua` for the frames (P4); `MainWindow` only routes to it | Opus · size limit and one painter |
| The default window size 640 × 480 (`MainWindow`, §1 20); wrapping rows (no "…") with the extra-note line; goldens for UI32, the revised UI16 and UI19, and every other tab whose golden the new size moves (`tools/visual.py --update`), reviewed against mockup §2; any departure updates the mockup | Sonnet regenerates · mechanical; Opus reviews the diff |
| Revise A77–A79, A81, A84, UI16, UI19; remove the section code they no longer exercise; SPEC §4.3 Portfolio cell → built | Opus · rows whose meaning changes |

- **Leaves pending**: A107–A110, UI32.
- **Files**: `addon/AHProfit/UI/{PortfolioView,WindowLines,MainWindow,DoNextTab,Tooltip}.lua`, the `.toc`, `tests/addon/UI/*`, `tests/visual/`, the goldens, `docs/mockups/do-next.html` only if departed from, the docs.
- **Verify**: `tools/verify.ps1`. Snapshot **byte-identical**. Goldens move for the Portfolio tab only.
- **In game (the user, before the PR merges)**: `/ahp perf` at the AH with the tab open and during a full scan; the 640 × 480 window; the hovers.
- **Commit**: `Do next M4: the addon's Portfolio tab is the Do next list (A107-A110, UI32)`

### M5. The addon without a plan, the minimap, the early buy

| Task | Who · why |
|---|---|
| Without a snapshot: Now only, from the plan's due actions and the addon's own options (`WindowLines.OwnLines`), same columns and cut, header "now +X · N actions" (A111) | Opus · the fallback path |
| Minimap: "Now on <name>" is the Now group's full count and net at the window's Min chance, plus Later (A112). `MinimapButton.Today`'s 5-minute reuse and its cache key stay as they are (A103): only what is cached changes | Opus · a budgeted path |
| A113's addon half: the early buy opens a local position at once (`Plan.LocalPositions` already takes any open buy action, whatever its slot), the row leaves Now, tied up rises, the next row moves up | Opus · local state against the export |
| Revise A15, A52, A71, A73, A74, A103, UI20; goldens for the fallback tab and the tooltip. `ViewModel.Today` stays for the AH panel's Post list | Opus for the rows; Sonnet regenerates goldens |

- **Leaves pending**: A111–A113.
- **Files**: `addon/AHProfit/UI/{WindowLines,PlanView,MinimapView,MinimapButton,MainWindow,PortfolioView}.lua`, `addon/AHProfit/Core/Plan.lua` only if A113 needs it, tests, goldens, the docs.
- **Verify**: `tools/verify.ps1`. Snapshot **byte-identical**.
- **In game**: `/ahp perf` with repeated minimap hovers. The second hover inside 5 minutes must cost nothing, as before.
- **Commit**: `Do next M5: the tab without a plan, the minimap's Now line and the early timed buy (A111-A113)`

### M6. The dashboard's Portfolio page

| Task | Who · why |
|---|---|
| `engine/do_next_view.py`: the strip, the table's cells, the foot, the Details columns and tiles, and the Not funded groups (more room, blocked, under the minimum) in the existing excluded order. Staged by `recommend/portfolio_page.py`; the clock applied per request (P3) | Opus · every displayed number, §8.5 |
| The page JS: strip, three dropdowns, Details toggle kept by the page, the Do next table, Skip, the `#portfolio/not-funded` sub-page, the best-times hover | Sonnet · JavaScript that only draws a payload |
| The Min profit dropdown posts the payload's own option value (D110) | Sonnet · as the risk dropdown does |
| Revise D77–D79 and PF13, PF14, PF16, PF21, PF22 where their Then names a section; Active positions and the pool card move under Details unchanged (D111) | Opus · rows whose meaning changes |
| Check the assistant bridge: `ahsync/mcp` serves the `portfolio` page, so its tools and tests follow the new payload | Opus · a contract with another reader |
| The item detail's Best Buy / Best Sell Time rows (`engine/market_lines.py`, D105) list up to 3 windows a side as the item tooltip does (TT38, §1): the plan's price, the change against now and both colours made by the engine; the page JS only draws them. Revise D105 first | Opus · displayed numbers, a row whose meaning changes |
| `docs/mockups/dashboard.html` follows; SPEC §3.5 Portfolio → built; ARCHITECTURE | Sonnet for the marks; Opus if the mockup departs |

- **Leaves pending**: D109–D112.
- **Files**: `ahsync/engine/{do_next_view,portfolio_view}.py`, `ahsync/recommend/portfolio_page.py`, `ahsync/web/server.py`, `ahsync/web/static/index.html`, `ahsync/mcp/` if needed, tests, the docs and the mockup.
- **Verify**: `tools/verify.ps1 -Bench` (the page is built in the full refresh and the re-plan). Headless render of Portfolio and Not funded with Details off and on: no console error, no `undefined` or `NaN`, Skip still posts.
- **Snapshot moves, reviewed**: `views.portfolio` is replaced. **Actions, the other views and both addon files are byte-identical.**
- **Commit**: `Do next M6: the dashboard's Portfolio page, Details and the Not funded sub-page (D109-D112)`

### M7. The dashboard's Today page, and the clean-up

| Task | Who · why |
|---|---|
| Today payload: the Now group for all characters with its own top-10 cut, the "Now +X · N actions" and Free strip, Search, Min chance and Character filters, alerts and Needs a decision kept (D113) | Opus · engine-made numbers with filters |
| The Today page JS | Sonnet · draws a payload |
| D114: the headless render of Portfolio, Today and Not funded, Details off and on, as a test. It leaves pending here because its row includes the Today page | Sonnet · a scenario test with given checks |
| Retire dead view code: `plan_views.today_view` and its staging if nothing else reads it (`week_view` and `flip_view` stay), `portfolio_view`'s unused sections, the addon's unused section code. Coverage stays 100% | Opus · removal under coverage and mirror rules |
| Revise D72 and D73 and any listed row not yet revised. Check the whole revised list in SPEC §3.4D.11 is done | Opus · final reconciliation |
| SPEC remaining "planned" → "built"; ARCHITECTURE diagrams and change log; this plan's status; `docs/mockups/dashboard.html` | Sonnet for the marks; Opus reviews |

- **Leaves pending**: D113, D114. The file then holds none of this batch's IDs.
- **Files**: `ahsync/engine/{do_next_view,plan_views,portfolio_view}.py`, `ahsync/recommend/{plan_pages,pages}.py`, `ahsync/web/{server.py,static/index.html}`, `ahsync/mcp/` if needed, addon leftovers, tests, the docs.
- **Verify**: `tools/verify.ps1 -Bench`, plus the headless render of all three pages.
- **Snapshot moves, reviewed**: `views.today` is replaced. Everything else is byte-identical.
- **Commit**: `Do next M7: the dashboard's Today page is the Now group (D113, D114); the old sections retired`

## 4. Not in this batch

- The Week page.
- The planning-algorithm rework.
- The AH panel's Shopping and Post lists.
- A time window for Now.
- Any manual tracking step beyond Skip.
- New estimates of any kind. The best times use existing engine numbers only.

## 5. Risks and open questions

Not verified in the code; each is settled in the milestone named.

- **The early timed buy (M1).** It is not yet traced whether generation nets held stock against a `buy_later` candidate. If it does not, the re-plan double-buys and the fix is in scope.
- **Sell stock for listed units (M3).** DN6 gives a Listed, undercut position with a funded Sell stock row for the same units. It is not confirmed that `sell_stock` generates candidates for units on the AH (`world.lots`). If it does not, DN6's case never arises from a real plan, and the row is the position's alone.
- **w1 at 1g (M1).** w1 funds 8 rows for +14g 18s 65c. Which of them net under 1g in total is unchecked, so the size of M1's action diff is unknown.
- **`Plan.DecodePortfolio` and a trailing field (M1).** Not read. `DecodePosition` and `DecodeCandidate` both tolerate one.
- **Unnamed tests (M1, M3).** Unconfirmed: whether `tests/test_conventions.py` allows a test for an ID that is still pending. P1 puts the `oppNet` assertions under PF31 to avoid needing it.
- **The Do next world's numbers (M2).** DN1's adjusted values must come out of `engine/timing` exactly. A row that does not is a scenario row proved wrong, and goes to the user.
- **`index.html` is 1,323 lines.** It is exempt from mirroring; whether it is exempt from the size check is unconfirmed. M6 adds to it.
- **Bench headroom.** The cooldowns plan (D19) recorded the full refresh at 150 s against a 120 s budget on this machine; a 180 s budget followed (PR #151). Not re-measured.
- **Reason 6a on the addon (M1).** `PortfolioView.EmptyBlock` builds its own empty text. Whether it needs 6a's wording is unread.

## 6. Questions for the user

Answered on 2026-11-29: 1, 2, 3 and 4 (see §1, 15–18) and the PR grouping (§1, 19). Open: 5's standing approval. The original questions follow for the record.

1. **Before M1: where the addon learns the threshold.**
   - `POST /api/min_profit` rewrites only `PortfolioPlan.lua` (SEC23). The `K` lines and their statuses are in `MarketIntelligence.lua`, written only at a full refresh. So after a dropdown change the `K` status is stale.
   - Recommended: append `minProfit` to the `portfolio` string, where the addon already reads its scoring settings, and have the addon decide "under the minimum" live from `oppNet`. EX18 and EX26 gain the field.
2. **Before M3: the addon's best-times hover (A110).**
   - The export carries only 24 hours of `how` per shortlisted item. `sales_how` and the 7 × 24 `sell_score` are not exported.
   - Option A, recommended: export a compact best-times string per item of a funded row or position: the three answers and 168 quantized scores, about 200 bytes an item. It needs a new EX row and the size check.
   - Option B: the addon shows only the plan's hour and the path line, and the full hover stays on the dashboard. A110 and the mockup change.
3. **Before M1 closes: the early timed buy's tied-up gold.**
   - A113 says tied up becomes 23g 98s at the buy, from the local position.
   - AHSync does not match the purchase (more than 24 h before the slot), so it opens no position. At its next read the local position goes and tied up falls back to 7g, with 16g 98s spent.
   - Should an early purchase of a funded timed buy open a position, which changes §3.4.1's window, or is the fall-back accepted and stated in A113? M1 reports what the code does before you decide.
4. **Before M3: partial cover in the dedupe.**
   - The spec merges a position into a funded row whose actions use its units. It does not say what happens when the row uses only some of them (6 of 10).
   - Recommended: any overlap shows the funded row only. The position's est. net is already the plan's actions' net for its units, so two rows would count the same gold twice.
5. **Standing approval for M1–M7**, and whether the PRs are grouped M1–M3, M4–M5, M6–M7 or one per milestone.
