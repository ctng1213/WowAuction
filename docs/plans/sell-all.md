# Sell-all sizing: plan (2026-12-05)

Status: **M1 built (81f1838), M2 built (487f138), spec merge + M3 built (8aa9d55), M4 built (the sell plan behind post_value)**; next M5–M8. **Standing approval (the user, 2026-12-05)** for this batch's milestone commits on the branch; outward steps (push, PR, cloud deploy, pre-release) still wait for the user.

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
10. **M1 is done** (81f1838, D120): the Craft page and On the AH pass the measured undercut share.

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

**The user's answers after M4's runs (2026-12-05):**

- **Slow items: one 24 h post.** E14 slowed slow items too much (SD15 our share 4–20% against 33%, SD36 seed 2 70%, SD37 seed 2 119 falling units unsold). When a 24 h post with relists sizes more of the held units than posting now's 8 h window, the item's posting now goes up as 24 h auctions of that one rung (`plan.item_rung`, decided once per item from everything held), never mixed with 8 h ones or other rungs; a window still wins by `min_window_gain` a unit.
- **X stays 2.** The reach table (52,339 items with sales in the 7 days to 2026-12-02; upper bounds, no book or acceptance): 8 h 26.5%, 24 h 56.5%, 48 h 74.7%, 72 h 83.5%, 96 h 87.6%, 168 h 94.8%.
- **The liquidity cap keeps its floor, as a ceiling only** (replaces P2's "without the floor" and E9): nothing listed by others still allows up to one stack (two gear pieces), no more than the buyers support; a buyer cap of 0 posts nothing.
