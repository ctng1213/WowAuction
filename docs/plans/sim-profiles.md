# Simulator per-profile worlds and the calibration table (sales-profiles proposal §6.2–6.3)

Status: **M1–M3 built; tuning stopped after 3 rounds (the user's bound, 2026-11-28); no world trusted yet. The busy-gear world's price is pinned on its clamp (§6): its round-3 matches don't count.** Test tooling only: no engine or document change.

## 1. Decisions already made

1. The four sales profiles (commodity, busy, thin, rare gear) are one classification (the user, 2026-11-25; proposal §8).
2. Simulator improvements 1–3 come first (§8 decision 3). Improvement 1, overdispersed demand, is built (#152, `Item.demand_noise`).
3. The undercut residual is recorded, not fixed (plan `sold-price.md` §1d item 45). Its candidate fix, a moving-floor queue, waits for these worlds and the table to test it.
4. The real equal-price order goes in the simulator as `Item.tie_order` (`COMMODITY_TIE_NEWEST = 0.44`, a mean age rank of 0.72). It's planted only in the new per-profile worlds. Planting it in SD5, SD7 and SM22 blocked SD7's flips on its own, and that interaction is traced later, not assumed.

## 2. Working rules

- Every planted number cites its measurement: the clean week of 2026-11-16 to 11-23, from the scratch scripts behind items 42–45 and proposal §3.
- A world is trusted for a profile only when its calibration table matches the real one within the stated tolerance. Until then its rows are "reported", never "met".
- No existing SM or SD row changes. The new worlds and rows sit beside them.

## 3. Milestones

### M1. One world per profile (`tools/sim/profiles.py`)

`profile_world(profile, seed, replicates)` builds steady items whose sellers, buyers and durations are the measured ones:

| Profile | Sold a day (median) | New auctions a day | Under / at / above the cheapest (of posts with another auction) | Alone | Durations 24 / 8 / 2 h | 8 h demand | Tie order |
|---|---|---|---|---|---|---|---|
| Busy gear | 34 | 161 | 2% / 56% / 42% | 0% | 21 / 63 / 16 | CV 0.69 (`demand_noise` k to fit) | gear: one of the 3 cheapest |
| Thin gear | 2.0 | 6.2 | 25% / 59% / 16% | 20% | 18 / 69 / 13 | count noise | as busy gear |
| Rare gear | 0.44 | 1.2 | 32% / 61% / 7% | 56% | 15 / 70 / 15 | count noise | as busy gear |
| Commodity (curve) | 795 units | the real commodity mix | `REAL_PRICE_MIX` | — | `REAL_DURATIONS` | CV 0.72, k 2 | `COMMODITY_TIE_NEWEST` |

"Alone" emerges from the listing rate against sales; it's checked in M3, not planted. Tests cover building each world, its items carrying those parameters, and a world without the new fields drawing exactly what it did.

### M2. The calibration statistics (`tools/sim/calibration.py`)

These are computed the same way from any raw folder, the real market's or a simulated run's, since they share a format, plus that run's documents:

- 8 h demand CV, from the engine's `sales_h1`;
- new auctions under, at or above the cheapest, or alone;
- the band at first sight, giving the duration;
- the share gone by the next snapshot;
- the clean 24 h truth: the share sold within 8 h by price against the level, for tied or lone and for undercutting posts;
- the engine's read of that same truth.

The real values are measured once by `python tools/sim/calibration.py --raw <real raw> --docs <point-in-time docs>` and kept as `REAL_CALIBRATION` with their provenance.

### M3. SM26: the calibration table

Each profile's world is run for seeds 1–3, M2 is applied to it, and the result is set against `REAL_CALIBRATION`, one row per profile and statistic, all reported. The worlds' free parameters (listings a day for the alone share, `demand_noise` k) are tuned until each statistic is within tolerance: ±0.05 on shares, ±0.1 on CV. The engine's error against the clean truth is compared between the real market and the world. A world whose engine error matches the real one is the test bed for the moving-floor queue.

Done when SM26 runs on seeds 1–3, each profile's table is reported, and SCENARIOS, ARCHITECTURE and this plan are updated.

## 4. SM26's first run (seeds 1–3, 2026-11-28, before any tuning)

- **Match:** positions against the cheapest, within 0.05 everywhere except thin gear "at" (0.55 against 0.47). Durations match in all four profiles.
- **Off, every profile — quick exits.** The share of new auctions gone by the next snapshot is 0.006 against 0.26 for busy gear, 0.03 against 0.21 thin, 0.02 against 0.07 rare and 0.12 against 0.35 for commodities. Real sellers cancel and relist constantly: busy gear has 161 new auctions a day against 34 sales. The simulator has no quick cancel-and-relist, which is the next mechanism to add.
- **Off, thin gear — sales.** Its cheapest 24 h posts sell 0.0–0.4 in the world against 0.56–0.87 real. Its buyers come at the engine's measured rate (2 a day), which under-sees thin sales, so the true buyer rate is a free parameter.
- **Off, commodities — demand and sell-through.** The demand CV is 0.57–0.64 against 0.84, so k must come below 2. Cheapest posts sell 0.72–1.0 against 0.44–0.80, so supply against demand needs rebalancing.
- **Off, busy gear — demand and spread.** The demand CV is 0.52–0.59 against 0.69, so k should be about 2. Its cheapest posts rarely sit off the level, so most clean-truth cells are empty.
- **Next, one change at a time with SM26 after each:** quick cancel-and-relist (an `Item` field per profile); thin gear's buyer rate; k for commodities and busy gear; listings a day for the alone share.

## 5. Tuning, rounds 1–3 (busy gear and commodities only, the user's bound of 3 rounds, 2026-11-28)

1. **Round 1:** `Item.quick_cancel`. Gone by the next snapshot rose for busy gear from 0.006 to 0.155 and for commodities from 0.12 to 0.35. The engine counts a quick cancel as a sale, as on the real market, so the demand CV fell (busy gear 0.38, commodities 0.49).
2. **Round 2:** the engine's sold a day added to SM26. Busy gear went to q 1.0 and commodities to k 0.8. Busy gear's gone overshot to 0.36 and its engine read 66–70 sold a day against 34. Commodities read 285 units a day against 795.
3. **Round 3:** busy gear q 0.6, 16 buyers a day, k 0.8; commodity buyers and listings × 2.8, k 0.5.

**Where round 3 stands** (seeds 1–3, world against real):

- **Within tolerance, both worlds:** positions under, at, above and alone; durations; gone by the next snapshot (busy 0.24 against 0.26, commodity 0.31 against 0.35). Busy gear's tied cheapest at the level sells 0.39 against 0.38, and commodities' tied cheapest under the level 0.76–0.79 against 0.77–0.78.
- **Not within tolerance:**
  - The engine's sold a day: busy 46 against 34, commodity 650 against 795.
  - The 8 h demand CV: busy 0.37 against 0.69, commodity 0.59 against 0.84. The quick cancels are a steady stream the engine counts as sales, while real cancelling presumably moves with activity.
  - Commodities' tied cheapest at and above the level: 0.71 against 0.44, and 0.67 against 0.42.
  - **Undercut cheapest commodity stacks: 0.96–1.0 against 0.79–0.80.** The simulator has no undercut cascade. Real sellers list under an undercut stack 50–150 times more than L × u expects (plan `sold-price.md` §1d item 45), so the undercut residual the moving-floor queue would fix can't yet be reproduced here.
- **Not tuned, untrusted:** thin and rare gear (a handful of posts a seed).

**Next, if the simulator work continues:** reactive sellers, who list under the cheapest when they are undercut, sized from the real undercut timing; then quick cancels that move with demand, for the CV. Each needs a measurement first.

## 6. The undercut cascade, measured (2026-11-28; before any reactive-seller code)

§5's next step assumed real sellers react to an undercut by undercutting it. Measured on the clean week (gear and
commodity caches, profiles and levels from the document as of 11-22; scratch scripts `cascade_lib.py`,
`react_level.py`, `busy_balance.py`):

1. **No targeted reaction.** A post that undercut every other stack is undercut itself within 8 h no more often than
   one that tied the cheapest: commodities 0.47 against 0.56, busy gear 0.44 against 0.60, thin 0.33 against 0.48,
   rare 0.20 against 0.27 (2 h: 0.36/0.46, 0.32/0.43, 0.15/0.21, 0.05/0.07).
2. **Undercuts cluster around posts.** A post at the cheapest is undercut 3.9–4.2 times faster than its item's own
   rate over the week (commodity and busy gear; 1.8 thin and rare). New auctions per 8 h vary with a CV of 0.49–0.51
   (busy, commodity), 1.0 (thin) and 2.0 (rare).
3. **Sellers react only mildly to a cheap market.** Where busy gear's cheapest is under 0.7× its level, 47% of new
   posts still match it (58–61% at or above the level); commodities 21% against 49%. The real cheapest is under 0.7×
   the level 5–6% of hours and over 1.2× 28–30% (busy, commodity).
4. **The busy-gear world is degenerate.** Its cheapest sat on the price clamp (`FAIR_BAND`'s 0.70 × fair) in every
   sampled snapshot, the engine's level followed it to 0.70 × fair, so every statistic against the cheapest or the
   level looked real while no undercut could happen (1 undercutting post against the real 47,266; tied posts
   undercut within 8 h 0.00 against 0.60). Its 100 base listings a day against 16 buyers keep the cheapest tier full,
   and sellers who price only off the cheapest drift it down to whatever holds it.
5. **Supply alone doesn't fix it.** Base listings × 0.5: 70% of hours on the clamp, sold a day 29. × 0.25: off the
   clamp (level 1.07 × fair) but tied posts undercut within 8 h 0.11 and sold a day 14 (real 34). The commodity
   world's cheapest sits near 1.10 × fair, off the clamp, but its tied posts are undercut within 8 h 0.22 against
   0.56.

What this means: a reactive seller is the wrong mechanism to add. The missing pieces are a seller's own value (what
stops real prices drifting to a floor while undercutting goes on) and posting activity that comes in bursts. Both
change how every simulated price forms, so they are a design decision, not a fourth tuning round. Until then the
busy-gear world's SM26 rows are untrusted like thin and rare gear's, and the moving-floor queue has no test bed.
