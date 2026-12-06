# Sell-all sizing: plan (2026-12-05)

Status: **M1 built (81f1838), M2 built (487f138), spec merge + M3 built (8aa9d55), M4 built (the sell plan behind post_value), M5 built (flips, buys for later, crafts, disenchant values, missed peaks, positions and the pages read post_value), M6 built (the addon's twin, export 14, schema 37), M7 built (the switch: `post_value = "full"` by default, the money renamed and marked, the tooltip's one money, `/ahp profit` retired; then the later window's queue aged, P36; merged #194), M8 built (documents)**: the batch is complete; a desktop pre-release waits for the user. **Standing approval (the user, 2026-12-05)** for this batch's milestone commits on the branch; outward steps (push, PR, cloud deploy, pre-release) still wait for the user.

## 0. The objective

The plan's money stops being an average over "it might not sell". A post's profit is what it brings when every unit posted sells, and the risk moves into how many units are posted. Slow items may plan a bounded number of relists; falling prices keep today's rule.

Done means:

1. Every page and the addon show the same profit for the same post (decision 2), and each row says whether its profit is full or expected (decision 8).
2. In the decision simulator (seeds 1–3; targets are proposed, P12):
   - shown profit is within ±15% of realized in the steady and rising worlds (today −17% to +26%);
   - sell-through of planned posts is at least 0.85 (today 0.47–0.80);
   - the thin-gear world earns at least 80% of today's 620–650 g;
   - SD28 still exits within 12 h; SD5 and SD7 still make their flips.
3. `tools/verify.ps1` passes at every milestone, with only the snapshot, golden and property diffs this plan predicts.
4. SPEC, SCENARIOS, ARCHITECTURE and both mockups say "built", with module names.

## 1. Decisions already made

The user, 2026-12-04/05:

1. **Full value.** A post's profit is q × price × (1 − 5% cut), deposit refunded, replacing `E_post` (`engine/sellprob.py:270`, SPEC §3.3.2) as the plan's money. Risk moves into the quantity.
2. **Everywhere.** Sell plan, flips, crafts, disenchant values, portfolio ranking, every dashboard page and the addon's ported formulas.
3. **Sizing.** Units ≤ half the buyers in the sell window, less the units listed below your price. Buyers = `sold_per_day ÷ 24 × Σ accepted_demand(window hours, sales_how, price, acceptance)`.
4. **Slow items may plan relists**, up to X, and must still be profitable by a non-trivial margin after the lost deposits. Measured: with one 8 h post, floor(0.5 × buyers) is 0 for 88% of the 52,339 items with sales (67% at 24 h).
5. **No known sales rate: post 1.** If no sale was ever detected and listings were likely all expiring, do not plan the item.
6. **P stays computed and shown as information.** It no longer reduces profit. Texts that define profit as "after the chance it sells" change.
7. **Post price unchanged** (`prices.post_price`). The joint price/quantity rule was rejected after simulation.
8. **Falling price: today's rule.** Today's supply cap and expected-value profit for those posts (the new rule lost 16% on gear after a 40% drop in the simulator). Such rows are labelled.
9. **The acceptance curve's tail is fixed first (M2).** `sellprob.acceptance` runs linearly from the sold curve's 90th to its 100th, a single outlier: median a(1.5 × level) 0.20 against 0.054 actual, a(2 ×) 0.19 against 0.011; 79% of 3,353 items over-read by more than 0.05 at 2 × (market-sim, the 2026-12-02 history).
10. **M1 is done** (81f1838, D128): the Craft page and On the AH pass the measured undercut share.

**Proposed: each needs the user's OK** (asked in one round; Opus appends the answers here):

- **P1 (M2), the tail rule: a top point that is not the maximum.** The curve's top becomes `min(c100, c90 + floor((c90 − c75) × 2 ÷ 3 + 0.5))`, computed on the hour-scaled points: the last tenth is as dense as the 75–90 band. With c90 = c75 it is "0 above the 90th".
  - Why not a plain "0 above the 90th": the curve is rescaled every hour, so a cliff at the 90th switches whole hours off for a window post priced near the high bound (which is the 90th). The taper keeps a(p) continuous.
  - Check before committing: M2 measures both rules on the same 3,353 items. If the plain cut-off is better by more than 0.02 median absolute error at 1.25 ×, 1.5 × and 2 ×, it wins and this entry records it.
- **P1, as built (M2, 2026-12-05):** measured on 3,206 items of the 2026-12-02 history, median |error| at 1.25 ×, 1.5 ×, 2 ×: today 0.110, 0.127, 0.135; the taper 0.057, 0.033, 0.012; a hard 0 above the 90th 0.065, 0.036, 0.012. The taper is built. SM27 was folded into SM21's re-run (its rows already measure `a` against the simulator's truth per price step): above the level the engine now reads the simulator's planted buyers lower still (gear 1.25 × nothing ahead 0.06 against a true 0.325, 0.23 before), because the sold-price method under-reads willingness above the level; reported to the user, not fixed. The snapshot did not move (C1: w1 prices nothing above a 90th).
- **P2, both caps: units ≤ min(buyer cap, today's supply cap).** Reasons:
  - `S` over-reads for busy gear by 0.06–0.23, and the supply cap is independent evidence;
  - it is the only limit that reads the window's supply pattern (`supply_how`);
  - falling rows need it anyway.

  The supply cap's "always one stack / two gear pieces" floor (R14, R18) no longer applies in full mode: a buyer cap of 0 means no post.
- **P3, "below" is at or below your price** (`sellprob.ahead_of`, the queue's own definition), plus your own units already planned in the same capacity group. For a post in a later window, only book units whose band midpoint outlasts the post time count; the supply cap covers the rest.
- **P4, relists: X = 2, 24 h auctions.** The deposit costs the same per listed hour at every duration (250 bp of vendor price per hour, `fees.DEPOSIT_BP`), so 24 h means the fewest relists.
  - The ladder: the window's own post, then one 24 h post, then 48 h (1 relist), then 72 h (2 relists). The first rung that sizes at least 1 unit is used.
  - Buyers are counted over the whole span from the post time, at the posting-now price.
  - Reach at X = 2: about 0.67 sales a day and up. M4 measures the share of items sized ≥ 1 at 24, 48, 72, 96 and 168 h before X is fixed.
- **P5, the relist margin: 10%.** A relist post is planned only when `sale net − X × deposit(24 h) − alternative ≥ 0.10 × sale net`, with all X deposits charged in the gate. The shown profit charges the rung actually planned: `q × price × 0.95 − r × deposit(24 h, q) − cost`.
- **P6, relists only for stock you hold.** A flip, a buy for later or a craft to sell never plans a relist; its ladder stops at one 24 h post.
- **P7, falling: `trend7 ≤ −1.0` % a day, or the item is a current faller** (`ItemIntel.movers`, §3.3.7). Those posts use `_cap` and `expected_post` as today. The row's profit carries "exp." and the hover reads "Price is falling: profit is the average after the chance it sells".
- **P8, not selling:** an item is not planned when all four hold: `sold_per_day` is None or 0, `sold_units7` is 0, `volume_kind` is "ids" (listings were watched), and `expired_share ≥ 0.9`. Its status reads "Not selling: its listings expire". Any other item without a sales rate posts 1 unit, once, for 24 h. The document carries no count of ended listings, so one expired listing is enough; adding the count would need intel schema 20 and is left out.
- **P9, timing under full value.** `choose_option` picks the highest full value among options with room; a tie goes to the earlier option. A window must beat posting now by `max(required_uplift, 2%)` (new `min_window_gain`), since full value no longer discounts a window by its chance. A stack with no room anywhere falls to `stack_fallback` unchanged (hold while the AH pays more than vendor or DE).
- **P10, no chance gate.** A low P does not remove a post (decision 6). M4 reports the P distribution of planned posts; a row under 25% may get a "low chance" marker, text only.
- **P11, names.** "Expected profit" → "Profit", "Expected net" → "Net", "Est. net" → "Net", "Expected ROI" → "ROI". Their help texts say "when everything posted sells; the quantity is sized so that is expected". The addon's `/ahp profit` switch is retired (the plan's number is now the full one) and prints one line saying so.
- **P12, the targets in §0 item 2.**

**The user's answers (2026-12-05):** P1–P12 approved as written. A single unit keeps "half the buyers" (it needs two expected buyers over the span; M4's reach table is revisited with the user). The cash trade-off is accepted: honest profit first, and M4 still stops for the user when a §0 target is missed.

Taken while planning (Opus does not revisit unless the user does):

- **S1, one switch.** `PlanSettings.post_value` is "expected" or "full" (config `post_value`, bounded). It stays "expected" through M6 and becomes "full" in M7, so `main` never shows two meanings. The expected path stays for falling rows, so `expected_post` and `ExpectedPost` are not removed.
- **S2, a new pure module, `engine/sizing.py`**, ported as `Engine/Sizing.lua` (a new pair in SPEC §5). It holds `buyers`, `buyer_cap`, `relist_rung`, `relist_gate`, `full_post`, `falling` and `not_selling`. The price acceptance stays unported: the export carries the buyers the addon needs.
- **S3, the intelligence document does not change** (schema 19). `sell_value` and `chance` keep their meaning; the desktop computes full value and sizing from fields it already has. See §4.
- **S4, a stack may be split.** `stack_choices` posts `min(stack, room)` instead of skipping an option the whole stack does not fit.
- **S5, an unknown-sales item is still never bought** (the portfolio's "Sales volume unknown" stands). Decision 5's one unit is for stock you hold.
- **S6, the chance shown is for the sized quantity** over the first post's window. The document's `chance` stays the reference stack's.
- **S7, History is not rewritten.** Old rows keep the expected value they copied.

Decided during execution (Opus, recorded for the wrap-up):

- **E1 (M3), a faller counts as falling unless it is recovering**: `sizing.falling` reads a mover with direction `DOWN` and state "falling" or "holding"; "recovering" means the price is coming back.
- **E2 (M3), whole-unit floors drop float dust**: `buyer_cap` floors `share × B − below + 10⁻⁹` (`sizing.DUST`), since 16 buyers summed hour by hour came out as 15.999… and capped 7 (SZ3). The Lua twin uses the same constant.
- **E3 (spec merge), volume kinds**: SZ8 and SZ9's "not watched" example is `volume_kind` "groups" (the kinds are ids, groups and own; there is no "books" kind).
- **E4 (M3), `tests/scenarios/sizing.json` moves to M6**, with the Lua twin, since a shared scenario file without its Lua spec would fail the runner.
- **E5 (M2), SM27 folded into SM21's re-run** (see P1 as built).
- **E6 (spec merge), the spec merge and M3 are one commit**: the merge's pending IDs for M3 would have been removed by the next commit anyway.
- **E7 (spec merge), the disenchant table keeps "Expected Value" and "Expected Profit"**: they average random disenchant outcomes, not a chance of selling, so P11's renames do not apply to them.
- **E8 (M4, C3), "not selling" reads the raw counts**: the volume prior (V41) gives a never-sold item `S` ≈ 0.01 a day, never 0, so `sizing.not_selling` takes `sold_units7` and `unseen_per_day` (sales estimated before first sight count as detected) instead of `S`, and is checked whatever `S` reads.
- **E9 (M4), superseded by the user's answer below: unknown supply sets no liquidity limit under "full"**: without the floor `liquidity_cap(None, …)` would be 0 and nothing would post; `plan.NO_LIMIT` leaves the buyer cap alone. Known supply 0 does give 0 (P2 as written): see the M4 report.
- **E10 (M4), a stack counts once against a losing streak however many parts it splits into** (S4 with O3/O4): found by R36, where the split's first part spent the streak's only stack.
- **E11 (M4), C2: `tools/sim_report.py --post-value`** sets `trader.CONFIG_OVERRIDES`; the SD35–SD37 rows (`tools/sim/decision_sizing.py`) run both modes themselves, scoring each post's `expected_net` against its auctions' results (`Trader.shown`, `Trader.outcomes`).
- **E12 (M4), R39's status text moves to M7** with the other view rows; M4 builds the plan part (no action).
- **E13 (M4), SD37's made target is §0's 80%**, not 100%: before a fall is detected full mode runs its own rule.
- **E14 (M4), superseded by the user's answer below: a relist post only when posting now sized none of the item** (P4's "when the post's own window sizes 0 units", read per item): found by SD15 seed 2, where a 1-unit posting-now part and a 1-unit relist post of the same stock went up together and broke the liquidity rule (two auctions of 1 against others' 3). A 24 h post also counts against every capacity group it is still listed in (`plan.with_post`).
- **E15 (M5), C4: nothing stored changes.** `Candidate` gains no field (no `CANDIDATE_SCHEMA_VERSION` 4); the actions table stores a `PlanAction`'s columns without `relists` and `value_kind`, so a stored plan reads back without them. The export reads the run's plan in memory (`recommend.portfolio.portfolio_export`), so M6 carries both from there; no migration.
- **E16 (M5), the document stays as it is (S3); the desktop values it at its entry points.** `intel.contract.valued` replaces each item's `sell_value` by `unit_value` (post price × 0.95, a falling item's expected value kept) for the plan run, the pages, the position pass and the hourly status pass; under "expected" it returns the document's items untouched.
- **E17 (M5), the Craft page counts the buyer room like the plan.** A product's crafts are `min(buyer cap, liquidity cap)` less what you hold or list (`pages._buyer_room`: others' units at or under the post price plus yours count as below it); with no sales rate, 1 (decision 5). Its value is the full value; no relists (P6).
- **E18 (M5), alongside the timed-buys batch (PR #189, `docs/plans/timed-buys.md`; the order the user set 2026-12-05):** M1's measured-undercut scenario is **D128**, not D120 (main's D120 is Forget character, #187). IDs the timed-buys batch holds and this batch never uses: TB1–TB14, PI26, PI27, S31, BZ77, BZ78, FM96, CD43–CD49, EX30, D124–D127, A126–A128, UI35; main has FM97 (#188). A migration here takes 37 (timed buys took 36) and appends action columns after `net_target` in both `actions` and `plan_new`. TB4 takes `EXPORT_VERSION` 13, so **M6 takes 14** and appends `relists;valueKind` after timed buys' action fields (limitPrice;timing;reached;waitH;stockUses;netTarget). **M6 and M7 wait until TB4 has merged**, then rebase on it (expect mechanical conflicts in `engine/plan.py` PlanAction, `recommend/plan.py` plan_rows and `recommend/store.py` stage_plan) and regenerate the goldens and the whole-plan snapshot on top of it.
- **E19 (M6), what M6 found.** (a) C4 was wrong for the export: `export_plan` reads the stored `actions`, not the run's plan, so `relists` and `value_kind` are columns of database schema 37 in `actions` and `plan_new` (S32; LESSONS 2026-12-05); a row carries the two fields only when it has a relist or is valued in full, so every other row keeps its 22 fields. (b) The `B` row exports the buyer room `floor(buyer_share × B + 10⁻⁹)` per start hour, not the buyers: smaller, and for whole units below `floor(x − n) = floor(x) − n`, so the addon's cap equals the desktop's exactly; rows are for the shortlist only, from `generatedAt`'s hour, inside the checksum. (c) The addon values by the file's rule (`Options.UnitValue`, as `contract.unit_value`: hold values, disenchant mats, Reselect's sale delta) and sizes only where it has a room (`Options.FullRoom`); a priced item with a known rate and no row this hour keeps the expected rule for that post. (d) `Engine/Portfolio.lua` needed no change: the candidates' values are exported by the desktop, which already reads `post_value` (M5). (e) C5: an addon refuses a file of another `EXPORT_VERSION` with FM34's or FM35's line, so an export-14 file never meets an export-13 addon's decoder; FM95 covers the fields' absence within 14 (a hand-edited or partial file). (f) Merged main (timed buys TB4) into the branch instead of rebasing, so no commit was rewritten.

- **E20 (M7), the older scenarios keep the expected rule.** The tests of rows written before the switch that check the liquidity cap and `E_post` (the plan, flips, missed peaks, allocation and the portfolio worlds, the Craft page's D128 and two page tests) pin `post_value = "expected"` with the comment "the expected rule (sell-all E20)"; their numbers stand. The full rule is tested by this batch's own rows (SZ, R36–R43, C27, M9, PO16, PF33, EX29, A122–A124, D121–D123, TT54). The default moved in `config.Config`, `plan.PlanSettings` and `market_lua.PostSizing` together; the Lua worlds built from export fixtures now read `postValue = "full"`.
- **E21 (M7), what M7 found.** (a) The AH panel's 64 px Profit cell cannot hold "exp." beside coin icons ("+63s 6c ex…" even at 76 px, and larger amounts never fit), so the panel shows a falling post's profit in amber and its hover reads "exp." and why, with the relist line; the dashboard keeps the inline marker. A departure from the addon mockup, updated in the same commit (UI34). (b) The tooltip's money had one mode left, so `MoneyText` lost its mode and the `always` flag; "Expected Profit" became "Profit" everywhere, and the unfunded line now fits its reason beside it (TT15). (c) R39's "Not selling: its listings expire" existed only in SCENARIOS; it is the Inventory tab's Plan cell (`inventory_view.NOT_SELLING`). (d) The whole-plan snapshot under "full": every post valued `qty × price × 0.95`; Copper Bar crafts 50 → 32 and their ore 30 → 12 (half the buyers), held Copper Bars post 4 instead of holding them, the Copper Rod chain 5 → 4, Linen's windows 160/40 → 163/37, no relists (w1's items sell fast), disenchant and the Silk flip unchanged. (e) **Found, then fixed in M7 (the user chose option B, 2026-12-05):** the Copper Rod post moved to a window 69.5 h out and shows a 0% chance while valued in full. `post_chance` queues today's 20 rods at 29s 70c (band 4) ahead of a window that starts 69.5 h later, without aging them, while `full_room` ages them out (`units_below`); with `u = 0` it is still 0. Under "expected" such a window simply lost; now it is shown. A formula change (it moves the expected rule's choices too), so it went to the user (LESSONS 2026-12-05). Fix, a second M7 commit: `post_chance` takes `after_h` and queues only the listings whose band midpoint outlasts it, as `units_below` counts them (P36; SPEC §3.3.2 Competitors expire); the posting-now, relist and unknown-rate posts pass 0. The snapshot moved only the Copper Rod's chance, 0% → 100% (its post, craft row and two candidates). R29's "no window after now" case was never literally true: the open Friday window recurs next Friday inside the week, and only the unaged book made it read 0; it now flips there. The remaining listings keep their midpoint from the window's start (not shortened), kept as a small over-count. Market-sim (seeds 1–2, every decision row, against e3618e5): under "full" every report is byte-identical but SD37 seed 2 (107% → 105%, met); under "expected" SD28 seed 1 trades its latency miss for a drawdown miss and SD29 seed 1 newly misses (the dip posts 200 Silk at 75 c against 36), 8 → 9 missed lines. Aging removes listings but nothing adds the ones that replace them before the window, so a later window now reads a little high, the same bias `units_below` already had; a book carried forward to the window would read better. No simulator row checks a window more than a day out against the truth.

**The user's answers after M4's runs (2026-12-05):**

- **Slow items: one 24 h post.** E14 slowed slow items too much (SD15 our share 4–20% against 33%, SD36 seed 2 70%, SD37 seed 2 119 falling units unsold). When a 24 h post with relists sizes more of the held units than posting now's 8 h window, the item's posting now goes up as 24 h auctions of that one rung (`plan.item_rung`, decided once per item from everything held), never mixed with 8 h ones or other rungs; a window still wins by `min_window_gain` a unit.
- **X stays 2.** The reach table (52,339 items with sales in the 7 days to 2026-12-02; upper bounds, no book or acceptance): 8 h 26.5%, 24 h 56.5%, 48 h 74.7%, 72 h 83.5%, 96 h 87.6%, 168 h 94.8%.
- **The liquidity cap keeps its floor, as a ceiling only** (replaces P2's "without the floor" and E9): nothing listed by others still allows up to one stack (two gear pieces), no more than the buyers support; a buyer cap of 0 posts nothing.

To confirm in the milestone named:

- **C1 (M2):** does w1 hold sold curves? If so the snapshot moves (chance, curve strings, sell values). Record the diff size.
- **C2 (M4):** can `tools/sim_report.py decision` take a settings override? If not, add `--post-value`.
- **C3 (M4):** does the volume prior (V41) give a small positive `S` to an item with no sale? If so P8's "0" must read the unshrunk count.
- **C4 (M5):** are `PlanAction` or the candidates stored in SQLite? New fields would then need `CANDIDATE_SCHEMA_VERSION` 4 or a migration. Never migrate the real DB from source.
- **C5 (M6):** what does the addon do with a file older than its `EXPORT_VERSION`?

## 2. Working rules

- **Scenario first.** Rows go into SCENARIOS.md and `tests/pending_scenarios.txt` at the spec merge; each ID leaves the pending list in the commit that adds its test. IDs below are the next free ones on this branch: re-check them against open branches at the merge.
- **Both modes are tested.** A scenario whose numbers are today's pins `post_value="expected"`; new rows pin "full". Engine branch coverage stays at 100%.
- **Twins.** `sizing.py` ↔ `Sizing.lua` change together, with shared cases in `tests/scenarios/sizing.json` and LP1 cases from `tools/gen_properties.py`.
- **The engine is pure.** `sizing.py` takes hours, rates and prices; no clock. Money is integer copper; a full value is float copper only after a deposit or a cut.
- **No arithmetic in `web/` or frame code.** The value marker, the relist text and every renamed number come from `engine/views.py` and `UI/ViewModel.lua`.
- **The snapshot moves only where predicted:** M2 (if C1), M6 (export shape) and M7 (the numbers). Byte-identical in M3–M5 and M8. Every move is reviewed line by line.
- **Verification.** `tools/verify.ps1` per milestone in its worktree; `-Bench` in M4, M5 and M6 (the plan and the export gain work per item). Simulator rows are run where named and their numbers written into SCENARIOS §6.
- **The switch is the comparison.** Every simulator claim is "expected" against "full" on the same seeds.
- **Bugs.** The reproducing row first, then the fix, then the SPEC rule and a LESSONS entry.
- **Git.** One worktree and one commit per verified milestone on a `ctn-RCP-000-sell-all-…` branch, pushed, with a merge request. Nothing is committed to `main` or merged by the session.
- **Outward steps wait for the user:** the cloud deploy after M2, and any pre-release.
- **Delegation.** Opus reviews every Sonnet diff before the commit. Sonnet escalates anything outside its brief. Consult `wow-adapter` before M7's tooltip and slash-command code.

## 3. Milestones

### M2. The curve's tail

Goal: `a(p)` stops reading a single outlier as buyers.

Files: `engine/sellprob.py` (`share_at_or_above`, `acceptance`), `tests/ahsync/engine/test_sellprob.py`. No Lua: the acceptance is not ported.

Scenarios:

- New: **P35** (the tail on P28's curve: the top is 150 + 20 = 170 c, so 160 c reads 0.1 and 175 c reads 0; c90 = c75 gives 0 above the 90th), **PI23** (the new a(p) never exceeds the old one, and equals it at or below the 90th), **SM27** (a(1.5 ×) and a(2 ×) against the simulator's truth).
- Changed: **P28** (175 c becomes 0 units; 200 c stays 0), **PI18** ("0 from the tail's top", not "the 100th"), **SM21, SM22** (numbers re-recorded), **TT37, TT38** only if their fixtures price above the 90th.

| Task | Who · why |
|---|---|
| Measure both tail rules on the 2026-12-02 history (3,353 items); record the table and the winner in §1 P1 | Opus · it decides a formula |
| The tail in `sellprob`; P35, PI23; P28 and PI18 corrected | Opus · an engine formula with invariants |
| Re-run `sim_report.py inference --seeds 1,2,3`; SM21, SM22, SM27 rows | Opus · reads the rows against truth |
| SPEC §3.3.2 Price acceptance (rule, worked example); LESSONS: "the curve's 100th is a usable top" | Opus · changes meaning |

- **Verify:** `tools/verify.ps1`. Snapshot per C1, reviewed. Property files unchanged. No visual goldens.
- **After the merge:** the cloud deploy, on the user's go. It changes the document's chances, curves and sell values, not its shape.
- **Commit:** `Sell chance: the sold curve's tail no longer ends at its outlier (P35, PI23, SM27)`

### Spec merge (before M3; the user approves)

| Task | Who · why |
|---|---|
| SPEC: §3.3.2 (a "Sizing and full value" part; `E_post` kept for falling rows), §3.4 Liquidity, §3.4C.1 (choice, split stacks, relists), §3.4D (ranking, eligibility), §3.5 (names, marker), §3.6 (keys), §4.0 and §4.3, §5 (the new pair), §8.5 map; ARCHITECTURE draws the planned module and export 13 | Opus · meaning |
| SCENARIOS rows and pending IDs; both mockups with the new names, the "exp." marker and a relist row | Opus writes the rows · Sonnet copies them into the mockups |

### M3. The sizing module

Goal: the rules as pure functions, wired nowhere.

Files: `engine/sizing.py`, `tests/ahsync/engine/test_sizing.py`, `tests/scenarios/sizing.json`.

Scenarios, new:

- **SZ1** buyers and cap: anti-venom, S 524 a day, flat, 8 h, nothing below gives 174.67 buyers and 87 units.
- **SZ2** units at or below subtract.
- **SZ3** a price above the level cuts the buyers.
- **SZ4** the smaller of the two caps wins; no one-stack floor.
- **SZ5** the ladder 8 h, 24 h, 48 h, 72 h.
- **SZ6** the relist gate at X = 2 and 10%.
- **SZ7** full value with r deposits.
- **SZ8** no sales rate gives 1 unit.
- **SZ9** not selling.
- **SZ10** falling at −1.0 and for a faller.
- **PI24** the cap never rises with the price or with units below, and never passes half the buyers.
- **PI25** a later rung never sizes fewer units, and the shown profit never rises with r.

| Task | Who · why |
|---|---|
| `sizing.py` and SZ1–SZ10, PI24, PI25 | Opus · new engine algorithms and invariants |
| Config keys with bounds: `post_value`, `buyer_share`, `max_relists`, `relist_margin`, `falling_trend_pct`, `min_window_gain` | Sonnet · config keys with bounds |

- **Verify:** `tools/verify.ps1`. Snapshot byte-identical.
- **Commit:** `Sell-all M3: the sizing rules (SZ1–SZ10, PI24, PI25)`

### M4. The sell plan, behind the switch

Goal: stock you hold is planned under "full" when asked; the default stays "expected".

Files: `engine/plan.py` (`_cap`, `_best_post`, `choose_option`, `stack_choices`, `PostOption`, `PlanAction` gaining `relists` and `value_kind`), `recommend/plan.py` (`SellFacts.falling`, the not-selling facts), `tools/sim_report.py`.

Scenarios:

- New: **R36** a stack split to the room left; **R37** the choice by full value with the 2% gain; **R38** a slow held item gets a 24 h post with r relists and its profit; **R39** unknown sales post 1, a not-selling item is not planned; **R40** a falling item keeps today's cap and expected value. **SD35** shown against realized and sell-through; **SD36** thin gear with relists; **SD37** the falling world.
- Changed in meaning (true in expected mode only; their tests pin it): **R6, R14, R17, R18, R26**.

| Task | Who · why |
|---|---|
| The wiring, R36–R40; C2, C3 | Opus · precedence between two caps, two value rules and the ledger |
| Decision runs: starter, SD5, SD7, SD15, SD28, SD35–SD37, both modes, seeds 1–3; the 24–168 h reach table (P4); the P distribution (P10) | Opus · judges the rule against §0's targets |
| **Stop for the user** when a target is missed, or the reach table argues for another X | the user |

- **Verify:** `tools/verify.ps1 -Bench`. Snapshot byte-identical.
- **Commit:** `Sell-all M4: the sell plan sizes by buyers, behind post_value (R36–R40, SD35–SD37)`

### M5. Everything else that prices a post

Goal: every Python consumer of `E_post` and of a cap reads the switch.

Files: `engine/flips.py` (:166, :314), `engine/candidates.py` (:552–556), `engine/craft_plan.py` (:69–73), `engine/missed.py` (:95), `engine/position_views.py` (:223–229), `engine/eligibility.py`, `engine/portfolio.py`, `recommend/pages.py` (:99, :151, :188–192, `_craft_room`), `recommend/plan.py` (:71), `recommend/portfolio.py` (:54), `recommend/inventory_page.py` (:193–194), `analysis/market.py` call sites (:323, :543, :564, :656–661; the document's fields unchanged, S3).

Scenarios: one new row per family, IDs fixed at the spec merge: a flip, a buy for later, a craft to sell, a disenchant value (mats at full value), a missed peak, a position's net, and **PF33** (the portfolio ranks by full profit; a falling candidate by expected).

| Task | Who · why |
|---|---|
| Flips, buys for later, crafts: the full value, the two caps, no relists (P6) | Opus · gates and caps across modules |
| Disenchant values, missed peaks, positions, the pages' value calls; C4 | Opus · cross-module invariant: one post, one number |
| The scenario tests with the rows' numbers | Sonnet · scenario tests with given numbers |
| Decision runs again (flips and crafts now move) | Opus |

- **Verify:** `tools/verify.ps1 -Bench`. Snapshot byte-identical.
- **Commit:** `Sell-all M5: flips, crafts, disenchant values and the portfolio read post_value`

### M6. The addon's twin and the export

Goal: the addon can compute the same numbers; the file says which mode it was built in.

Files: `addon/AHProfit/Engine/Sizing.lua`, `tests/addon/Engine/Sizing_spec.lua`, `export/market_lua.py`, `export/plan_lua.py`, `Core/Market.lua`, `Core/Plan.lua`, `Recommend/Options.lua` (:17, :52–58, :73–78, :181, :201–236, :255, :416), `Recommend/Reselect.lua` (:93–95, :118–126), `Engine/Disenchant.lua` (:50–53), `Recommend/Portfolio.lua` (:506–507), `tools/gen_properties.py`.

Scenarios, new:

- **EX29** `EXPORT_VERSION` 14 (E18): the header's `postValue`; each item row's buyers-per-window string (24 start hours, at the post price) and falling flag; plan actions ending in `relists;valueKind`.
- **A122** the live reprice sizes by the exported buyers less `Live.Ahead`.
- **A123** `CraftCap` and Reselect under full value.
- **A124** a falling item keeps `ExpectedPost`.
- **FM95** a row without the new fields falls back to the expected rule; never a Lua error.
- Changed: **LP1** gains the sizing cases; `tests/properties/` gains `sizing.json`.

| Task | Who · why |
|---|---|
| `Sizing.lua`, formula for formula; the shared scenarios and LP1 | Opus · a ported twin |
| The export's fields inside the checksum, version 13 on both sides; EX29; C5 | Opus · contract and checksum |
| `Market.lua` and `Plan.lua` decoding the new fields; FM95's decode half | Sonnet · parsers of a documented format |
| Options, Reselect, Disenchant and Portfolio reading the file's mode | Opus · precedence with the live book |
| Regenerate the property and Lua fixtures | Sonnet · mechanical |

- **Verify:** `tools/verify.ps1 -Bench`. The snapshot moves as EX29 predicts (version, the new fields, `postValue = "expected"`); reviewed. Report the market file's size against 3 MB.
- **Commit:** `Sell-all M6: the addon's sizing twin and export 14 (EX29, A122–A124, FM95, S32)`

### M7. Turn it on: the numbers and the words

Goal: the default becomes "full"; every page and the addon change together.

Files: the `post_value` default (config, `PlanSettings`), `engine/views.py` (:184–242 and the marker), `web/static/*`, `UI/ViewModel.lua`, `UI/TooltipView.lua` (:397–415), `UI/Tooltip.lua` (:82), the slash command, `docs/mockups/dashboard.html`, `docs/mockups/addon.html`.

Scenarios:

- New: **D121** the renamed columns and help texts; **D122** the "exp." marker and its hover; **D123** a relist row's text ("24 h · up to 2 relists"); **TT54** the tooltip's profit and its chance line; **A125** `/ahp profit` retired; **UI34** the goldens.
- Changed in meaning: every row that states an "Expected profit / net" number, found by grepping SCENARIOS for those names; **WP1**.

| Task | Who · why |
|---|---|
| The default; the texts and marker in `views.py` and `ViewModel.lua`; D121–D123, TT54, A125 | Opus · changes the meaning of every displayed profit |
| Dashboard JavaScript drawing the marker and the relist text | Sonnet · draws a payload |
| Scenario rows whose numbers move: recomputed by hand, each with its `why` | Opus · a number proved different |
| `snapshot.py --update`, `visual.py --update`, both mockups | Sonnet regenerates · Opus reviews every diff |
| Headless render of the dashboard; in game with the user (tooltip, a relist row, a falling row, `/ahp perf`) | Opus, then the user |

- **Verify:** `tools/verify.ps1`, `python tools/visual.py`, the headless render (no console errors, no `undefined` or `NaN`). The snapshot moves widely: review by family (posts, flips, crafts, disenchant, portfolio), not by line count. `/security-review` on the branch.
- **Commit:** `Sell-all M7: profit is full value, sized to sell (D121–D123, TT54, A125, UI34)`

### M8. Documents and release

| Task | Who · why |
|---|---|
| SPEC "planned" → "built" with module names; ARCHITECTURE's Engine, Export and Addon nodes and change log; this plan's status | Sonnet · mechanical marks |
| What the simulator and the game taught, into SPEC, SCENARIOS and LESSONS | Opus · changes meaning |
| A desktop pre-release, **only on the user's go** | Opus, after asking |

- **Verify:** `tools/verify.ps1`. Snapshot byte-identical.
- **Commit:** `Sell-all M8: documents`

## 4. Export and contract

- **The intelligence document: no change** (`INTEL_SCHEMA_VERSION` stays 19). `sell_value` stays `E_post` per unit and `chance` stays the reference stack's. An installed desktop that lags `main` keeps reading the cloud's document with the meanings it knows. The rule for this batch: never change what an existing document field means; a later need adds a field under schema 20 through `ADDED_IN`.
- **M2 changes the document's numbers, not its shape.** Until the desktop is updated its own `plan.post_chance` uses the old tail while the cloud's chances use the new one: a difference in chances, no break.
- **`EXPORT_VERSION` 13 → 14, once, in M6** (timed buys took 13, E18), on both sides in one commit. The app installs its addon at every start (SPEC §3.7.7), so a release carries both halves. An older addon shows FM35's message until then.
- **The file states its mode** (`postValue`). The addon follows the file, so an addon from M6 against a file built in expected mode stays consistent with the dashboard.
- **Do not deploy an addon from `main` onto the installed release** between M6 and the pre-release: test on the installed release's tag.
- **`sellValue` in the market file keeps its meaning** (expected). The addon computes full value with `Fees.SaleNet`.
- **SQLite:** unknown until C4. If a stored row gains a field, it is a new column with a default, in its own reviewed migration.

## 5. Risks and open questions

- **Cash against honesty.** On cash alone today's rule earned more in steady worlds, since buyer-share leaves more stock unsold. §0's targets accept that. If the user does not, the batch stops at M4.
- **Slow gear below the reach of X = 2** (under about 0.67 sales a day) is held, not posted, while an item with *no* rate posts 1. Whether a single unit should need only one whole buyer over the span (not two) is not decided; it would depart from decision 3. M4's reach table is the evidence.
- **Later windows and today's book** (P3). Counting today's cheaper units against a window days away starved sell-later posts when P34 tried it; ignoring them over-reads. SD5 and SD7 are the check. **Answered in M7 (E21 e, P36):** the buyer room and the chance both drop the listings gone by the window's start; SD5 and SD7 did not move. Nothing adds the listings that replace them before the window, so a window days out reads a little high; no simulator row checks a window more than a day out against the truth. Carrying today's book forward is the follow-up if the pre-release shows later windows missing.
- **Undercutters are not in the sizing.** `L × u` arrivals take buyers the cap counted. The half is the only margin. Watch SD35's sell-through on a high-`u` item.
- **`S` itself.** Busy gear over-reads and thin gear under-reads (SPEC §3.3.2); the cap inherits both.
- **Not selling without a count** (P8): one expired listing can exclude an item.
- **M7's snapshot diff is large.** Reviewing it by family is the control; a diff in a family the change should not touch is a finding.
- **Two rules side by side** (full and expected) is permanent complexity. An item crossing the falling threshold changes cap and profit meaning between refreshes; the marker is what tells the user.
- **Budgets.** Up to 72 hours summed per option, and a 24-row buyers string per exported item: bench in M4–M6.
- **File sizes.** `TooltipView.lua`, `ViewModel.lua` and `MainWindow.lua` are near 1,000 lines; M7 adds wiring only.
