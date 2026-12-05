# Timed mat buys: plan (2026-12-05)

Status: **built 2026-12-05** (TB1–TB2 #189, TB3 #190, TB4 #192, TB5 documents). Cloud on schema 20 since 2026-12-05; the desktop release waits for the user. Was: **approved 2026-12-05.** The user approved the spec merge and the mockups (with the split buy, decision 13), and gave standing approval for this batch's milestone commits on the branch. Push, merge request, the cloud deploy and any pre-release each still wait for the user. TB1–TB3 are built now; TB4 is decided once sell-all's state is clearer (decision 14).

Evidence (2026-12-05; 686 hourly raw snapshots Nov 6 – Dec 5; the user's 31 bought mats, 538 g in about 27 days): the rule below saves 2.8–2.9% of mat spend. Median wait 0 h, 75th percentile 5 h, 52% buy at once, 2.4% of decisions end more than 5% worse than buying at once. Hour-of-day timing saves nothing (−0.3%). A 25th-percentile threshold loses on rising mats.

## 0. The objective

The plan shows every craft that pays, and tells the user when each AH mat is worth buying: now, or at a target price it names with evidence. Cooldown recipes stock mats ahead while they are cheap. The plan stays stateless.

Done means:

1. Every pending ID of this batch has a test and is out of `tests/pending_scenarios.txt`.
2. A waiting buy reads "Buy 20 Thick Leather at or under 1g 20s (now 1g 35s) · reached 6 times in the last 7 days, usually within 5 h" on the dashboard and in the addon; its craft shows both profits; its gold is reserved in the run.
3. `tools/verify.ps1` passes at every milestone with only the snapshot and golden diffs §2 predicts.
4. The cloud publishes schema 20 beside 19 before a desktop build that reads it is released.
5. SPEC, ARCHITECTURE and both mockups say "built", with module names.

## 1. Decisions already made

The user, 2026-12-05:

1. **The plan itself carries the timing.** Buy mats when cheap, then craft and post.
2. **The cheap rule, per mat bought on the AH.** Buy now when the cheapest ask is at or under the mat's 7-day median of hourly cheapest asks, or when the ask has not been at or under that median in the last 72 h (give up and buy). Otherwise the buy waits for the target, with its gold reserved. Vendor mats are always bought now. Owned mats are unchanged.
3. **Cooldown crafts.** While a cooldown recipe's mats are cheap and each use is profitable at today's prices, stock mats for up to 4 uses, counting mats already held. When not cheap, only the next use's mats.
4. **No extra owned-mat bias.** Ranking stays expected gold profit. "Hold mats for 1, buy the other 3 when cheap" must hold.
5. **A waiting craft ranks at today's prices.**
6. **A waiting craft is shown in full** (buy, craft, post), as usual. Its mat buy states the ideal time to buy as a target price with evidence, never a clock hour.
7. **Two profits for a craft whose mats wait**: at today's prices, and if the mats are bought at the target. Both engine-made, on the dashboard and in the addon.
8. **Stateless.** No persistence across refreshes and no dismiss mechanism. The give-up is computed from the candles at each full refresh.
9. **A cooldown recipe's next use never waits** (was P1): its AH mats are bought now at any price, since a day's wait costs a whole use. Only the extra stocked uses wait for cheap prices.
10. **The two profits' place** (was P7). The Net cell keeps today's profit, which also sorts and totals. Under it, only when a mat waits: "+5g 10s at the target". Hover: "Profit if the waiting mats are bought at their target price. Today's prices give +2g 10s." On Do next (Portfolio and Today), the Craft page's planned row, Week, and the addon's Craft tab and Portfolio row (a second line under the profit and in its hover; the tab is 560 px wide).
11. **The waiting craft keeps its place** (was P8): in the Now group and on Today, ranked by today's profit. Its When reads "buy Thick Leather at or under 1g 20s (now 1g 35s)".
12. **Six nullable `actions` columns, database schema 35 → 36** (was P10): `limit_price`, `buy_timing`, `cheap_times`, `cheap_wait_h` and `stock_uses` on buys, `net_target` on the chain's craft. The rows are still replaced every run; nothing is remembered.
13. **A split buy.** The units listed at or under `med7` are bought now, cheapest first, up to the chain's need: grab them while they are there. The rest of the need follows the rule (wait for the target, give up after 72 h, or buy now without history). It is two buy actions of one mat. Chains take cheap units in rank order. Ordinary recipes buy only what the plan crafts; buying cheap units beyond the need is cooldown stocking (decision 3) only. **Measured in TB1** (686 hourly books, Nov 6 – Dec 5, the user's mats at their usual quantity, 41,159 decisions): the split rule saves **4.6%** of mat spend, against 3.2% for the all-or-nothing rule on the same books. 52% of buys finish at once; median wait 0 h, 75th percentile 6 h. TB6 and the chain half of TB12 are tested in TB2, where chains exist.
14. **Order against sell-all.** Build TB1–TB3 now. TB4 (export, addon, dashboard), where the two batches collide, is decided once sell-all's state is clearer.
15. **Held mats for a cooldown's next uses are kept** (C4, the user, 2026-12-05, chose the recommended option). C4 failed: every held unit is offered as sell stock, and a held mat with no tracked cost sells at a profit, so a zero-profit stock batch lost them. Now a ready crafter's held mats for up to 3 more uses of a cooldown recipe whose use pays today are never offered for sale; they stay as a hold. Only cooldown recipes under 4 uses a plan, only the crafter's own mats. A small exception to decision 4, for cooldown mats only. Building it showed the same loss one use earlier: today's craft also lost the crafter's held crystal to a sale when it bought a bar (the sale needs 1c of gold, the craft 1g), so CD45's approved "today's craft uses her own" failed. The kept units therefore include the crafter's own units today's use takes (SPEC §3.4F.10).

Fixed by the design (taken while planning; Opus does not revisit unless the user does):

- **T1, the median is `med7`.** `ItemIntel.med7` (`engine/prices.window_median`, `analysis/market.py`) is already the median of the hourly cheapest ask over 7 days, less unconfirmed suspect closes. No new median is computed.
- **T2, three new item fields, intel schema 20**, made in `analysis/market.analyze_item` from the 7 days of hourly closes it already holds, less the unconfirmed suspect ones:
  - `cheap_seen_ms`: the start of the newest hour whose close was at or under `med7`;
  - `cheap_times7`: how many times the price came back. A dear spell is a run of consecutive closes above `med7`; it is counted when a close at or under `med7` follows it;
  - `cheap_wait_h`: the median length of those counted spells, in hours (the even-count rule of SPEC §3.3), None when none is counted.
  All three are None when `med7` is not from hourly closes. The cloud publishes 19 and 20 side by side.
- **T3, one decision per mat per run**, from the market's cheapest ask before any chain took units. Two recipes that need the same mat get the same target.
- **T4, the reserved gold is today's cost.** A waiting buy keeps its gold in the candidate, so selection reserves it as for any funded row (SPEC §3.4D.1). Nothing is reserved between runs.
- **T5, craft count, today's profit, gold and claims do not change.** Timing marks buys and adds one number. A world without timing facts plans exactly as today.
- **T6, the profit at the target** = today's profit + Σ over the chain's waiting buys of (today's cost of the buy − units × target). It is never below today's profit. It is None when nothing waits.
- **T7, a new pure module `engine/buy_timing.py`, Python only.** The addon compares the live ask with an exported target in a view model.
- **T8, the "now" price is not stored.** Each page shows the item's current cheapest ask when it draws.
- **T9, scenario IDs** avoid `main`'s D120 and the sell-all branch's D120–D123, A122–A125, EX29, FM95, PI23–PI25, PF33, UI34 and TT54.

**Proposed, approved with the spec merge:**

- **P2, when stocking happens.** Only when the mat is truly cheap now (at or under the median), not after a give-up and not without history; only from listings at or under the median; by whole uses, each of which must pay at today's prices. Vendor mats are never stocked.
- **P3, stock buys carry no profit and are funded last.** They add nothing to any Net or total and take gold only after every row with a profit. They show as lines under the cooldown craft's row, and the row's Cost includes them.
- **P4, "4 uses" is today's use plus 3 ahead**, for the funded recipe's crafter, and only while the crafter is ready. A cooldown that already allows 4 or more uses a plan gets no stock rule.
- **P5, thin history buys now.** Fewer than 24 hourly closes in 7 days: no usable median, so the buy never waits and has no advice line.
- **P6, the buy line's wording** (decision 6):
  - waiting: "Buy 20 Thick Leather at or under 1g 20s (now 1g 35s) · reached 6 times in the last 7 days, usually within 5 h";
  - waiting, with no counted return in 7 days: "Buy 20 Thick Leather at or under 1g 20s (now 1g 35s)";
  - gave up: "Buy 20 Thick Leather now · not at or under 1g 20s in 3 days";
  - cheap: today's line, unchanged.
- **P9, where timing shows.** Only crafts in the plan. The Craft page's research list of every known recipe, and the addon's own live craft offers priced from a scan, show today's buy as before.

To confirm in the milestone named (Opus appends the outcome here):

- **C1 (TB1):** does `ahcloud/hourly.py` reprice `cur` with `med7` in reach? If so it sets `cheap_seen_ms` to the hour when the new `cur` is at or under `med7`. If not, a give-up can fire up to a day early; record it. **Outcome (TB1):** yes. `apply_snapshot` has the new cheapest ask and the daily `med7` in reach, and now moves `cheap_seen_ms` to the snapshot's hour when the ask is at or under `med7` (BZ78, a new row). The counts stay daily.
- **C2 (TB1):** does the desktop hold hourly closes for a cloud market? If it does, compute the fields in the refresh and drop schema 20. Expected: it does not. **Outcome (TB1):** as expected. A cloud market's numbers come from the downloaded summary, so schema 20 stays. A desktop-built market computes the fields in its own analysis (`analysis/market.cheap_fields`).
- **Bench (TB1):** the branch's full refresh took 183.5 s against main's 187.7 s in the same session, so TB1 adds no measurable time. `cheap_facts` cuts the 7 days by bisect rather than scanning 90. But main itself measured 140.5 s and 187.7 s within an hour on this machine (the installed AHSync refreshes alongside), so the 180 s budget is at risk on a loaded machine whatever this batch does. That is a pre-existing finding, for the user.
- **C3 (TB2):** the next migration number, from `main` at branch time. Never migrate the real database from source.
  - **Outcome:** migration 36 (main was at 35). Both `actions` and `plan_new` gain the six columns in the same order, so the publish's `SELECT *` swap still lines up (S31). Found on the way: SQLite's DROP COLUMN cuts back to the last comma, and a comma in a comment on the last columns broke the migration tests' drops; the schema comment now says so.
  - **Snapshot:** `w1.expected.json` moved on purpose: each of its 16 actions gains the six columns, all null (the fixture world has no cheap facts). No number changed.
- **C4 (TB3):** can a sell-stock row outrank a stock batch for the same owned mats? CD45 says the stocked units are not posted. If selection's order breaks that, stop for the user: it touches decision 4.
- **C5 (TB3):** `OppRow` sums its batches. Stock batches carry `out_qty` 0 and `expected_net` 0; check the row's quantity, chance and Net are the craft's alone.
  - **C4 outcome:** failed (decision 15). **C5 outcome:** holds: the row's quantity and Net sum `out_qty` and `expected_net` (0 for stock), its Cost sums gold (stock included, as CD44 wants), and selection's fill order puts a zero-profit batch after every batch with a profit, with no change to selection. CD47's world uses a Copper Rod craft for its 5g row, and its texts carry the posts' 1c deposits.
  - **TB3 bench** (2026-12-05, `tools/verify.ps1 -Bench`, the machine also running `bench.py --summary`): full refresh 177.3 s (budget 180 s), peak 224 MB; `MarketIntelligence.lua` 2.24 MB, `PortfolioPlan.lua` 37.8 KB. The snapshot did not move (no cooldown recipe in w1). Separately, `bench.py --summary` on the live document: 718 MB before #189 and 724 MB after it, against 700 MB: over budget before this batch, reported to the user.
- **C6 (TB4):** what an older addon does with six extra trailing fields, and whether the exported candidate strings need anything for stock batches.
- **C7 (TB4):** `do_next_view.py` (about 800 lines) and `ViewModel.lua` are near the size limit. New text goes in `plan_chains.py` and a small Lua view file with its own spec.
  - **C6 outcome:** an older addon compares `exportVersion` and refuses a newer file ("newer", FM34/FM35), so it never reads the six fields; an older plan string decodes them as nil (A128). Stock batches export as ordinary craft `K` lines with quantity 0 and net 0, and need nothing new. Not tested: the addon's live reprice runs a stock batch's inputs through its route costs like any craft, so when its mats rise between files the batch's live net can fall below 0 and drop out of the addon's live list; the plan file's stock lines are unaffected.
  - **C7 outcome:** the dashboard texts are `plan_chains.advice_line`, `wait_when` and `target_cells`, used by `plan_views` (Week), `planned_crafts` (the Craft page) and `do_next_view` (Portfolio and Today; 819 lines). The addon's are `UI/BuyAdvice.lua` with `tests/addon/UI/BuyAdvice_spec.lua`; `ViewModel.lua` grew to 820 lines.
  - **Decided during TB4 (display only, no number changes; for the user to see in the wrap-up):** (a) the dashboard's "now" is the waiting buy's own price, the ask the plan was made from and the newest the dashboard holds; for a split buy that is the waiting units' price, as TB12 states. (b) The addon's Craft tab puts the evidence on its own note line, since note lines never wrap at 560 px (UI35), and the profit at the target is the row's first note line with the hover, not inside the profit cell. (c) The Shopping list's fixed columns cannot hold the line: a waiting row reads "waiting", its price now against a Max of the target, the whole line as its hover, and spends nothing yet. (d) The addon's Portfolio row notes the profit at the target under the row; it has no Net hover.

## 2. Working rules

- **Scenario first.** Each test is named after its ID; the ID leaves `tests/pending_scenarios.txt` in the same commit.
- **The engine is pure.** `buy_timing.py` takes prices and times; `now_ms` in; integer copper, hours and ms; no `round()`; medians by the even-count rule.
- **Heavy work only in the full refresh.** The three fields are made in the analysis. The plan only compares.
- **No arithmetic in `web/` or frame code.** The target, the evidence, both profits and every line's text are made in `engine/` and the Lua view models.
- **Sell-all overlap.** That batch (branch `ctn-RCP-000-sell-all-sizing`) changes craft profit and post quantities. This batch reads `option.profits` and never prices a post, so TB1–TB3 hold under either `post_value`.
  - TB tests pin `post_value="expected"` once that setting exists on `main`.
  - `PlanAction` fields are added with defaults and passed by keyword, so both batches' fields merge.
  - TB4 and sell-all's M6–M7 touch the same export row, views, goldens and mockups: never open both at once. Whichever branches second takes the next `EXPORT_VERSION`, appends its action fields after the other's, takes the next migration number, and regenerates the snapshot and goldens on top.
  - Preferred order: TB1–TB4 before sell-all M6. Then this batch takes `EXPORT_VERSION` 13 and sell-all's M6 takes 14; tell that session.
- **The snapshot** (`w1.expected.json`):
  - byte-identical in TB1;
  - TB2 and TB3: expected identical, since `w1` has no hourly history and nothing waits or stocks. Confirm; a diff is reviewed and explained;
  - TB4 moves by the export version and the six trailing fields only.
- **Bench.** `tools/verify.ps1 -Bench` in TB1 (the analysis and the document grow), with `python tools/bench.py --summary` on a schema-20 document, and in TB3 (up to 3 more sourcing steps per cooldown recipe).
- **Bugs.** The reproducing row first, then the fix, then the SPEC rule and a LESSONS entry.
- **Git.** One worktree and one commit per verified milestone on a `ctn-RCP-000-timed-buys-…` branch, pushed, with a merge request. Nothing is committed to `main` or merged by the session.
- **Outward steps wait for the user:** the cloud deploy after TB1, and any pre-release.
- **Security.** No new endpoint and no write. New document fields cross a trust boundary: the reader validates them (FM96). `/security-review` runs on the TB1 and TB4 branches.
- **Delegation.** Opus reviews every Sonnet diff before the commit. Sonnet escalates anything outside its brief.

## 3. Milestones

### Spec merge (before TB1; the user approves)

| Task | Who · why |
|---|---|
| SPEC §3.3, §3.4B, §3.4C.3, §3.4D.1, §3.4D.11, §3.4F.10, §3.5, §4.3, §5, §5.0, §8.5; ARCHITECTURE draws the planned fields and module | Opus · meaning |
| SCENARIOS rows and the pending IDs | Opus · the numbers decide the rule |
| Both mockups: a waiting buy line, the second profit, a give-up line, a stock line | Sonnet · copies approved wording |

### TB1. The rule and its data

Goal: the three fields in the document; the decision as a pure function, wired nowhere.

Files: `ahsync/engine/buy_timing.py`, `tests/ahsync/engine/test_buy_timing.py`, `ahsync/analysis/market.py`, `ahsync/intel/contract.py`, `ahcloud/hourly.py` only per C1, their tests.

Scenarios: TB1–TB6, TB13, PI27, BZ77, FM96.

| Task | Who · why |
|---|---|
| `buy_timing.py`: `cheap_facts(hourly, med7, now_ms)`, `MatTiming`, `decide(cur, timing, now_ms)`; TB1–TB6, TB13, PI27 | Opus · a new engine rule and its invariant |
| `analyze_item` sets the fields; `INTEL_SCHEMA_VERSION` 20 and `ADDED_IN[20]`; the reader's validation; BZ77, FM96; C1, C2 | Opus · a contract read by released apps |
| `tools/verify.ps1 -Bench` and `bench.py --summary`; record the numbers in §1 | Opus · budgets could move |
| **Deploy the cloud** (ask first), then confirm 20 is served beside 19 and a released desktop still reads 19 | Opus with the user's go · a shared environment |
| SPEC and ARCHITECTURE "planned" → "built TB1" | Sonnet · mechanical marks |

- **Accept:** on a real history, about half of the items with 24 or more hourly closes have `cur` at or under `med7`; the fields are None exactly where `med7` fell back.
- **Verify:** `tools/verify.ps1 -Bench`. Snapshot byte-identical. `/security-review`.
- **Commit:** `Timed buys TB1: the cheap rule and its evidence, summary schema 20 (TB1–TB6, TB13, PI27, BZ77, FM96)`

### TB2. The plan carries the timing

Goal: a funded chain's AH buys carry the target, the verdict and the evidence; its craft carries the profit at the target; nothing else about the chain changes.

Files: `ahsync/engine/craft_plan.py` (`CraftWorld.timing`, `_buy`, `chain_actions`), `ahsync/engine/plan.py` (`PlanAction`'s six fields), `ahsync/recommend/plan.py` (the timing facts from the intelligence), `ahsync/recommend/store.py`, `ahsync/db/schema.sql`, `ahsync/db/migrations.py`, their tests.

Scenarios: TB7–TB12, TB14, PI26, S31.

| Task | Who · why |
|---|---|
| `CraftWorld.timing` filled from the intelligence for every mat; `_buy` marks a waiting or given-up AH buy; intermediates' buys too; TB7–TB12 | Opus · precedence between mats, chains and the book |
| `net_target` on the chain's craft (T6); TB14 | Opus · a displayed number |
| PI26: timing changes no craft count, today's profit, gold or claim, and `net_target` is never below today's profit | Opus · a cross-module invariant |
| The six `actions` columns and their migration; S31; C3 | Opus · a migration |
| Store and read the new columns | Sonnet · a documented shape |

- **Accept:** TB7's chain reserves 28 g, shows the same profit today with and without timing facts, and 3 g more at the target; TB9's re-plan drops the target with no stored state.
- **Verify:** `tools/verify.ps1`. Snapshot per §2.
- **Commit:** `Timed buys TB2: a chain's mat buys carry their target, and the craft both profits (TB7–TB12, TB14, PI26, S31)`

### TB3. Cooldown recipes stock ahead

Goal: decisions 3 and 9, as P2–P4 settle them.

Files: `ahsync/engine/craft_candidates.py` (`_craft_batches`, `_craft_opportunity.realize`), `ahsync/engine/craft_plan.py` (the stock buys of a chain), `ahsync/engine/buy_timing.py` (`stock_uses`), their tests.

Scenarios: CD43–CD49.

| Task | Who · why |
|---|---|
| A cooldown recipe's next use never waits (CD43) | Opus · a rule on top of TB2's |
| Stock uses as further batches of the craft's opportunity: no profit, no product capacity, no cooldown claim; their owned and AH claims; funded in order after the craft (CD44–CD49) | Opus · batches, claims and the fill order |
| C4 and C5; stop for the user if C4 fails | Opus |
| `tools/verify.ps1 -Bench` | Opus · a budget could move |

- **Mechanism (recommended).** Source up to `STOCK_USES − uses this plan` more uses from the market the craft left, with the cooldown cap lifted and each use valued as one craft's output. Keep a use while it pays and every AH mat it needs is cheap and listed at or under its median. Each kept use is one batch with `expected_net` 0, `out_qty` 0 and its mats' gold; a use covered by owned mats has gold 0 and only claims them. `realize(n)` adds one buy per mat with `stock_uses` set.
- **Accept:** CD45's two cases. Mats for 1 held: buy for 3. Mats for 4 held: buy nothing and post none of them.
- **Verify:** `tools/verify.ps1 -Bench`. Snapshot per §2.
- **Commit:** `Timed buys TB3: cooldown recipes stock up to 4 uses while mats are cheap (CD43–CD49)`

### TB4. The export, the addon and the dashboard

Goal: every place that shows a chain shows the buy advice, the stock lines and both profits.

Files: `ahsync/export/plan_lua.py`, `ahsync/export/market_lua.py` (the version), `addon/AHProfit/Core/Plan.lua`, `Core/Market.lua` (the version), `ahsync/engine/plan_chains.py`, `ahsync/engine/do_next_view.py`, `ahsync/engine/planned_crafts.py`, `ahsync/web/static/index.html`, the addon's view models (`UI/ViewModel.lua` `BuyLine`, `UI/CraftView.lua`, `UI/DoNextLines.lua`, the AH panel's Shopping list), `docs/mockups/*.html`, the goldens, `w1.expected.json`.

Scenarios: EX30, D124–D127, A126–A128, UI35.

| Task | Who · why |
|---|---|
| `EXPORT_VERSION` and the trailing `limitPrice;timing;reached;waitH;stockUses;netTarget`, inside the checksum, both sides; EX30; C6 | Opus · contract and checksum |
| `Plan.lua` decoding the six fields | Sonnet · a parser of a documented format |
| The texts in `plan_chains.py` and `do_next_view.py`: the three buy lines, the stock line, the second profit and its hover; D124–D127 | Opus · every displayed word and number |
| The addon's lines and second profit; a live price at or under the target reads as a normal buy (A127) | Opus · precedence with the live scan |
| Dashboard script drawing the new lines | Sonnet · draws a payload |
| `snapshot.py --update`, `visual.py --update`, both mockups | Sonnet regenerates · Opus reviews every diff |
| Headless render of the dashboard; in game with the user: a waiting buy, a scan that makes it cheap, a stock line, the second profit at 560 px | Opus, then the user |

- **Verify:** `tools/verify.ps1`, `python tools/visual.py`, the headless render (no console errors, no `undefined` or `NaN`), `/security-review`. Snapshot moves as §2 says.
- **Commit:** `Timed buys TB4: buy advice, stock lines and both profits in the plan file, the addon and the dashboard (EX30, D124–D127, A126–A128, UI35)`

### TB5. Documents and release

| Task | Who · why |
|---|---|
| "planned" → "built" with module names in SPEC, ARCHITECTURE and both mockups; this plan's status | Sonnet · mechanical marks |
| LESSONS: "a mat buy can be on an earlier, cheaper slot" (C7) was wrong as a clock rule: hour-of-day saves nothing, the median rule saves 2.8%; anything the batch found | Opus · changes meaning |
| Confirm the cloud serves schema 20, then a desktop pre-release, **only on the user's go** | Opus, after asking |
| The re-check in §4 with its date | Sonnet · routine |

- **Verify:** `tools/verify.ps1`. Snapshot byte-identical.
- **Commit:** `Timed buys TB5: documents`

## 4. Not in this batch

- Persistence of a planned craft across refreshes, and dismissing one (retracted by the user).
- Flips, buys for later and disenchant buys: their timing is unchanged.
- The Craft page's research rows and the addon's own live craft offers (P9).
- Stocking while a cooldown runs, and stocking for more than one crafter (P4).
- A config key for 72 h, 4 uses or the 24-close minimum.
- The assistant's `market_stats` carrying the new fields.
- **Re-check** on 60 days of raw snapshots (**2027-01-05**, scheduled; run the TB1 evidence script on Nov 6 – Jan 5): the saving, the wait distribution and the share that end worse than buying at once.

## 5. Risks and open questions

- **The second profit is an upper reading of one side only.** It assumes the mats are bought exactly at the target and the product sells as planned today. The hover says so; the evidence says the target is usually reached within hours.
- **A stateless plan can drop a craft the user is waiting on** when another recipe outranks it at the next refresh. The user accepted this by retracting persistence. Mats already bought for it are owned stock, and the sell plan may post them.
- **AH units claimed by a waiting chain** are taken out of the book for lower-ranked chains at today's price, though nothing is bought yet. Conservative, and it keeps T5.
- **The fields are a day old at worst** unless C1 lands: a dip and recovery between two daily analyses is not seen, so a give-up can come early and the count can be one low.
- **"Usually within 5 h" is a 7-day median of at most a handful of spells.** With one counted spell it is that spell's length.
- **The evidence is one account, 31 mats, 27 days.** The re-check in §4 is the control.
- **Stocked mats against the sell plan** (C4).
- **Three contracts move at once:** summary schema 20, database schema 36 and the export version. The order is the cloud first, then one desktop release carrying the app and the addon.
- **Sell-all.** Its M7 will move TB7, TB14, CD44, CD46, CD47, D124, D126 and D127 (each states a craft profit). Its export bump and this one collide; §2 has the rule, and both sessions need to know it.
- **Not measured:** how often the target is reached before the product's best window passes, and whether the 7-day "usually within N h" predicts the next wait.
