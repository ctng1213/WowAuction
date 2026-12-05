# Cloud history retention: hourly rows 45 days (2026-12-05)

Status: **built** (S27, S28; SPEC §3.2). The user agreed to 45 days on 2026-11-22, on the condition that it be measured first. On 2026-12-05 they approved building it after this measurement.

## 1. Why

The cloud history grew about 206 MB a day (2.40 GB on Nov 23, 4.34 GB on Dec 2). It would have reached the ~9 GB that one copy can use on Ingest's 10 GiB disk around Dec 25.

| Part of the growth | Per day | Fix |
|---|---|---|
| `candles_h1` + its `(market, t)` index | 48 + 37 MB | index dropped (S25, #179); hourly rows 45 days (this change) |
| `sales_h1` + its index | 37 + 32 MB | the same |
| `sold_prices_h1` | 22 MB | already kept 30 days |
| daily tables, books, ledger | ~30 MB | kept 90 days |

With both changes, the history levels off at about 6.8 GB by day 90.

**Option C was not built.** It would have dropped the 65% of `sales_h1` rows that say "0 sold". The user decided against it on 2026-12-05. A zero row means the item was listed and didn't sell. `sales_profile` counts it as an observed hour, so dropping zeros would make slow items' patterns look busier.

## 2. The measurement (market simulator, 2026-12-05)

**Worlds.** The pattern world (`tools/sim/pattern_world.py`), extended to 91 days with the measured commodity demand noise. It has 19 commodities:
- steady, premium and thin items;
- items that slide;
- crashes, both older and newer than 45 days.

A second world adds assumed weekday shapes: buyers come ×2 on Tue/Wed evenings and ×1.5 on Saturday late mornings, and premium items cost +8% on Sunday afternoons. Seeds 1, 2 and 3.

**Calibration against the real market:**

| | Real | Simulated |
|---|---|---|
| Busiest ÷ quietest hour | 1.9 | 1.88–1.95 |
| Evening ÷ morning | 1.6 | 1.48–1.52 |
| Premium afternoon ÷ night | 1.04 | 1.03–1.04 |

**Method.** Each world ran through the unchanged cloud job. On a copy of the history, hourly rows before the UTC day 45 (or 63) days back were deleted. Then `analyze_market` ran on both copies, at half-life 2 and 4 weeks.

**Cut against full.** Mean over 57 item-analyses, with the maximum after the slash.

| | hl 2, 45 d | hl 4, 45 d | hl 4, 63 d |
|---|---|---|---|
| `how`, abs slot difference | .009 / .37 | .013 / .39 | .006 / .20 |
| `sales_how` | .007 / .04 | .021 / .15 | .012 / .09 |
| Post price, relative | .05% / 5.1% | .08% / 4.1% | .05% / 3.7% |
| Sell value, relative | 0.34% | 1.17% | 0.59% |
| Price level, sold/day | unchanged | unchanged | unchanged |

**Against the planted truth.** Full / 63 days / 45 days.

| | `how` error | `sales_how` error | Window value (true value ÷ best hour) |
|---|---|---|---|
| Daily rhythm, hl 2 | .0257 / .0273 / .0293 | .179 / .180 / .182 | .907 / .908 / .902 |
| Daily rhythm, hl 4 | .0173 / .0203 / .0248 | .167 / .171 / .175 | .915 / .910 / .910 |
| Weekday world, hl 2 | .0262 / .0272 / .0283 | .225 / .225 / .227 | .736 / .715 / .700 |
| Weekday world, hl 4 | .0183 / .0211 / .0253 | .215 / .217 / .222 | .764 / .751 / .734 |

**Paper trading.** The real plan ran through `sim.decision.plan_run` from day 60 of 91. A placebo cut at 88 days gave byte-identical earnings to the full history, so the differences come from the cut. Earnings changed by −0.3% at hl 2 and 45 days, and +0.09% to +1.1% elsewhere, with mixed signs. That is within noise. Every unit sold in every run, so this check is only weakly sensitive to which window is chosen.

## 3. Decision

- **45 days now.** At today's 2-week half-life, every displayed number moves by 0.1% or less on average, and earnings don't move beyond noise.
- **Revisit with the 4-week half-life.** When the half-life returns to 4 weeks (around January 2027, SPEC §3.3.4), 45 days removes about a quarter of the pattern evidence. The `how` error rises by 43% and the weekday world's window value drops by 0.03. 63 days halves that. That change therefore decides the retention too: either 63 days, or a check against the real weekly cycle once the history holds 6 or more weeks.

## 4. Limits

- **The weekday shapes are assumed**, not measured. The real weekday cycle should be measured and planted once the history is long enough.
- **Pattern drift wasn't tested.** A world whose pattern drifts would favour a shorter history.
- **Seasonality strength didn't register** in these worlds (it read 0–2 everywhere), so it is untested.
- **The premium sellers' `how` reads high** in the simulator (SM23), which biases their truth comparison.
- **The scripts were not kept** in the repository: a prototype, `run45.py`, `trade45.py`, `compare.py`. A retention decision row in the simulator is a follow-up.
