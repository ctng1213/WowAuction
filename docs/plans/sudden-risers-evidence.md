# Sudden risers: evidence, rule, draft spec (design, 2026-12-03)

**Status (2026-12-04): built** in the Sudden movers batch (`docs/plans/sudden-movers.md`, MV1–MV5). SPEC §3.3.7 and §3.5 are the authority now; the draft spec sections below are kept as drafted, "planned" marks included. `tools/movers_report.py` reproduces the tables (MV2), and the re-checks at 30 and 60 days are in the plan's §4.

A new dashboard tab that lists every item whose price made a noticeable jump and kept it, early enough to stash or buy before the rest of the rise. This document derives the rule from the real market, lists what it flags, and drafts the spec text and scenarios. Sudden fallers, built in the same batch, have their own evidence in §12 and open decisions in §13. **Merged 2026-12-03** into SPEC §3.3.7 and §3.5 and SCENARIOS (RS1–RS24, D115–D119, BZ74, BZ75, SEC24, FM93); §10 below is the draft as approved, and SPEC is the text that counts. The plan is [sudden-movers.md](sudden-movers.md); the mockup is [docs/mockups/sudden-risers.html](../mockups/sudden-risers.html).

## 0. The rule in one paragraph

Take each item's **median hourly close per UTC day**. The **baseline** is the median of the 7 days before the last 2 complete days. An item **becomes a riser when both of the last 2 complete days are at least 20% above the baseline**. The baseline is then frozen; the item stays listed until a day falls under **+10%** (fell back) or it has held **14 days** (the new normal). It is shown when it sells at least **20 units a day** and trades at least **50g a day** at the baseline price. A riser is **new** on day 2 and **confirmed** from day 3. More units listed than before the jump (+30%) is shown as a warning, not a condition.

| Parameter | Value | Evidence | Confidence |
|---|---|---|---|
| Series | median of hourly closes per UTC day | 93% of hourly excursions end inside 24 h (§3); a day median ignores them | high |
| Sustain | 2 days to list; 3 before "buy to hoard" | held the next 48 h: 43% after 1 day, 71% after 2, 88% after 3 (§4) | high |
| Threshold | +20% | precision is flat from +15% to +50% (70–76%); it only sets the list length and the lead time. Dreamfoil: +20% lists it Nov 27 at 19s, +25% Dec 1 at 25s (§6) | medium: a taste call |
| Baseline | 7 days, frozen at the start | 5, 7 and 10 days give 71%, 71%, 73% | medium; 10+ days untestable yet |
| Liquidity | 20 sold a day and 50g a day | 55% held at 5g a day, 71% at 50g, 75% at 100g, 84% at 250g (§5) | high |
| Ends | a day under +10%, or 14 days held | hysteresis stops flapping at the bar; 14 days is a guess | low: re-check |
| Supply warning | units listed up 30% or more | held 57% with supply up, 85% with it flat (§5) | medium |

## 1. Data

Source: the complete cloud history `data/cloud-live/state/history-2026-12-02.db`, `candles_h1`, market `forever.normal.horde.us`, src `blizzard`: 2026-11-06 18:00 to 2026-12-03 05:00 UTC, **628 of 636 hours** (missing: Nov 7 15:00, Nov 9 22:00, Nov 10 15:00, Nov 13 19:00, Nov 17 15:00, Nov 24 15:00 and Dec 1 15:00–16:00, never two days in a row), 53,281 item keys. A close is the lowest buyout; `qty` is the units listed. Sold units a day are `volume_d1` (src `blizzard`). Commodities are the keys Blizzard lists as commodities; everything else is called gear below. The rule's days are complete UTC days, so the last one used is Dec 2 and "now" is Dec 3 00:00 UTC. The installed app's backup (your in-game scans, src `local`) agrees with the cloud where they overlap (74.5% of 289,597 shared item-hours identical, median ratio 1.000, measured against the full history) and is not used further.

**The market in this window.** Prices fell steeply from launch and went flat. The median liquid item (1,070 items selling 20+ a day and 50g+ a day), each day's median against its own Nov 17–23 median, as 25th / 50th / 75th percentile:

| Day | Nov 7 | Nov 10 | Nov 13 | Nov 16 | Nov 18 | Nov 23 | Nov 28 | Nov 30 | Dec 2 |
|---|---|---|---|---|---|---|---|---|---|
| all | 0.95 / 1.50 / 3.14 | 0.90 / 1.21 / 2.04 | 0.91 / 1.09 / 1.56 | 0.94 / 1.05 / 1.27 | 0.95 / 1.00 / 1.15 | 0.90 / 1.00 / 1.08 | 0.84 / 0.99 / 1.13 | 0.86 / 1.00 / 1.19 | 0.85 / 1.03 / 1.29 |
| commodities | 1.00 / 1.56 / 3.33 | 0.94 / 1.25 / 2.23 | 0.92 / 1.09 / 1.55 | 0.95 / 1.05 / 1.27 | 0.95 / 1.00 / 1.14 | 0.92 / 1.00 / 1.09 | 0.88 / 1.00 / 1.13 | 0.91 / 1.04 / 1.24 | 0.92 / 1.07 / 1.35 |

The typical item has been flat since Nov 18, so a rise is not a market-wide drift. From Nov 29 the top quarter of commodities pulls away (+35% by Dec 2): raid consumables, their herbs and elemental mats. A trailing median sits above the price while prices fall, so the launch decline cannot fire the rule; the first evaluable day is Nov 17 (7 baseline days + 2).

## 2. How the measurements work

Every complete UTC day from Nov 17 to Dec 3 the rule is run for every item (37,313 with enough closes). An **entry** is an item joining the gated list: not on it the day before (a row already listed on Nov 17 is not one), or on it with a new episode, including an item that crosses the gate partway through an episode. A 48-hour outcome needs the history to cover all 48 hours. (Corrected 2026-12-03 in MV2: the faller analysis of §12 counted entries differently, see there; `tools/movers_report.py` states both.) Three outcomes per entry:

- **held 48 h**: the median close of the 48 hours after it was listed is at least baseline +10% (half the threshold);
- **fell back**: that median is under baseline +5%;
- **day 7**: the day median a week after listing, against the price on the day it was listed (entries to Nov 26 only).

For comparison, a random gated item on a random day is 10% above its 7-day baseline over the next 48 h 22% of the time (3,383 of 15,162 item-days, Nov 17 to Dec 1, the full history).

## 3. Spikes are short: why the series is a day median

Runs of hourly closes at least 20% above the item's median of the 7 days before the run (a run ends at two observed hours in a row under the bar), 1,070 liquid items, 10,103 runs, 9,692 ended:

| Run length | Runs | Share | Cumulative |
|---|---|---|---|
| 1–2 h | 3,193 | 32.9% | 32.9% |
| 3–5 h | 2,155 | 22.2% | 55.2% |
| 6–11 h | 2,150 | 22.2% | 77.4% |
| 12–23 h | 1,527 | 15.8% | 93.1% |
| 24–47 h | 543 | 5.6% | 98.7% |
| 48–71 h | 74 | 0.8% | 99.5% |
| 72 h + | 50 | 0.5% | 100% |

Three quarters of jumps in the lowest ask are gone within 12 hours and 93% within a day: a cleared book or one thin listing. A median of a day's closes is unmoved by anything shorter than 12 hours, so the rule reads day medians, never single closes. Sold prices were not used: they exist only for items with clean sales, lag the asks, and the level the user acts on (what it costs to buy now) is the ask.

## 4. How long it must hold

**Before the day blocks**, the raw question: the median of the last H hours first crosses the bar; does the next 48 h stay at least half the rise above the baseline? (1,070 liquid items.)

| Above the bar for | +20%: events | held next 48 h | fell back | +40%: events | held | fell back |
|---|---|---|---|---|---|---|
| 1 h | 13,409 | 46% | 42% | 8,785 | 34% | 40% |
| 6 h | 6,034 | 47% | 43% | 3,913 | 36% | 40% |
| 12 h | 4,140 | 49% | 41% | 2,456 | 40% | 37% |
| 24 h | 2,345 | 54% | 37% | 1,229 | 49% | 32% |
| 48 h | 1,179 | 68% | 26% | 532 | 71% | 17% |
| 72 h | 842 | 78% | 17% | 366 | 80% | 10% |

Nothing under a day separates a jump from a spike (46–49%, a coin flip), and a bigger jump is no more durable than a small one. Persistence only appears at 48 hours.

**The rule itself**, liquidity gate 20 sold a day and 50g a day:

| Threshold | Sustain | Baseline | Entries | Items | Held 48 h | Fell back | Still up day 7 | Day 7 ≥ entry price | Median day 7 ÷ entry | Median 7-day peak ÷ entry | Mean on the list |
|---|---|---|---|---|---|---|---|---|---|---|---|
| **+20%** | **2 d** | **7 d** | **501** | **428** | **267/378 (71%)** | **92 (24%)** | **145/187 (78%)** | **53%** | **1.03** | **1.19** | **121** |
| +15% | 2 d | 7 d | 630 | 521 | 349/496 (70%) | 129 (26%) | 189/247 (77%) | 52% | 1.03 | 1.20 | 159 |
| +25% | 2 d | 7 d | 392 | 339 | 202/284 (71%) | 65 (23%) | 110/141 (78%) | 55% | 1.05 | 1.21 | 95 |
| +30% | 2 d | 7 d | 311 | 275 | 155/225 (69%) | 51 (23%) | 84/110 (76%) | 52% | 1.05 | 1.22 | 76 |
| +40% | 2 d | 7 d | 193 | 179 | 101/139 (73%) | 28 (20%) | 57/71 (80%) | 49% | 1.00 | 1.25 | 50 |
| +50% | 2 d | 7 d | 122 | 117 | 64/84 (76%) | 13 (15%) | 36/42 (86%) | 55% | 1.05 | 1.27 | 36 |
| +20% | 1 d | 7 d | 1,443 | 855 | 503/1,175 (43%) | 548 (47%) | 338/625 (54%) | 28% | 0.82 | 1.00 | 233 |
| +20% | 3 d | 7 d | 289 | 264 | 180/205 (88%) | 19 (9%) | 112/120 (93%) | 66% | 1.12 | 1.28 | 84 |
| +25% | 3 d | 7 d | 224 | 206 | 144/163 (88%) | 14 (9%) | 88/95 (93%) | 65% | 1.11 | 1.29 | 65 |
| +20% | 2 d | 5 d | 535 | 455 | 294/416 (71%) | 96 (23%) | 159/209 (76%) | 51% | 1.02 | 1.20 | 126 |
| +20% | 2 d | 10 d | 459 | 401 | 249/339 (73%) | 83 (24%) | 148/177 (84%) | 59% | 1.06 | 1.23 | 113 |

- **Sustain decides everything.** One day: 43% held, 47% fell back, and the item is 18% cheaper a week later. Two days: 71% and 24%. Three days: 88% and 9%, and the price a week later is 12% above the day it was listed.
- **The threshold does not buy precision** (69–76% from +15% to +50%). It sets how many rows there are and how early an item appears.
- **The baseline length barely matters** between 5 and 10 days.
- So the list shows an item at 2 days (**new**: early, 7 in 10 hold) and from 3 days 9 in 10 hold. The user wanted an early alert; one more day is the price of the extra certainty. The page marks only the first two days ("new"); the third day decides the "buy to hoard" advice (§11, decision 2).

## 5. Liquidity, supply and demand

The +20%, 2-day, 7-day rule under different gates:

| Sold a day ≥ | Gold a day ≥ | Entries | Held 48 h | Fell back | Median day 7 ÷ entry | Mean on the list |
|---|---|---|---|---|---|---|
| 0 | 0 | 23,541 | 60% | 36% | 0.67 | 4,426 |
| 1 | 5 | 4,299 | 55% | 39% | 0.73 | 707 |
| 5 | 10 | 1,730 | 59% | 35% | 0.88 | 357 |
| 5 | 25 | 1,130 | 64% | 30% | 0.93 | 248 |
| 20 | 25 | 757 | 71% | 24% | 1.00 | 184 |
| **20** | **50** | **501** | **71%** | **24%** | **1.03** | **121** |
| 20 | 100 | 323 | 75% | 19% | 1.05 | 81 |
| 50 | 250 | 126 | 84% | 12% | 1.04 | 32 |
| 100 | 500 | 71 | 87% | 5% | 1.08 | 18 |

Gold a day is sold a day × the baseline price. Without a gate the list is 4,400 rows of thin gear whose lowest ask is one seller's whim, and a "riser" bought there is worth a third less a week later. The gate is where an item bought at the alert is at least worth the same a week on (1.00 at 25g, 1.03 at 50g). It is applied when the list is shown, and the page offers 50g, 100g, 250g and 500g.

Splits of the chosen rule's 501 entries:

| Split | Entries | Held 48 h | Fell back | Day 7 ≥ entry | Median day 7 ÷ entry |
|---|---|---|---|---|---|
| commodity | 258 | 140/191 (73%) | 23% | 53% | 1.04 |
| gear | 243 | 127/187 (68%) | 26% | 54% | 1.03 |
| units listed down 30% or more | 51 | 28/36 (78%) | 14% | 60% | 1.06 |
| units listed within 30% | 214 | 131/154 (85%) | 14% | 62% | 1.06 |
| **units listed up 30% or more** | 236 | 108/188 (57%) | 35% | 47% | 0.96 |
| sold a day up 20% or more | 132 | 72/112 (64%) | 29% | 40% | 0.94 |
| sold a day within 20% | 365 | 193/264 (73%) | 22% | 61% | 1.06 |
| rise 20–30% | 171 | 87/137 (64%) | 31% | 59% | 1.04 |
| rise 30–50% | 184 | 98/137 (72%) | 23% | 57% | 1.06 |
| rise 50% or more | 146 | 82/104 (79%) | 17% | 43% | 0.96 |

Units listed compare the 2 days of the rise with the 7 baseline days (medians of `qty`); sold a day compares the 7 days to the listing with the 7 days two days earlier.

- **A drop in supply is not a signal** (78% against 85% when flat). **A rise in supply is a warning**: sellers are already answering the price, and those risers fall back twice as often (35% against 14%).
- It cannot be a condition: Dreamfoil itself had 33% more units listed during its rise (3,395 against 2,551) because farmers followed the price while demand outran them. So the row shows it and the user decides.
- A jump in sales volume is not a good sign either (64%): a buyout raises the lowest ask and the count of sales at once, then the book refills.
- Gear holds nearly as well as commodities once it passes the gate, so the tab covers everything, with a Kind filter.

## 6. Dreamfoil and the herbs

Dreamfoil (key 13463), median of hourly closes per UTC day:

| Day | Nov 18 | 19 | 20 | 21 | 22 | 23 | 24 | **25** | **26** | 27 | 28 | 29 | 30 | Dec 1 | Dec 2 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Median | 15.94s | 13.80s | 13.99s | 15.69s | 14.66s | 14.31s | 14.95s | **17.88s** | **18.81s** | 17.99s | 18.73s | 22.68s | 24.92s | 31.81s | 34.05s |
| Sold | 7,808 | 9,278 | 8,408 | 11,229 | 9,913 | 18,107 | 13,256 | 19,021 | 15,619 | 19,046 | 17,506 | 24,359 | 23,768 | 18,883 | 26,642 |

The baseline is the median of Nov 18–24, **14.66s**; the bar is 17.59s. Nov 25 (17.88s, +22%) and Nov 26 (18.81s, +28%) both clear it, so **Dreamfoil is listed at Nov 27 00:00 UTC**, when it cost about 18–19s (the close was 19.00s at Nov 26 22:00). It reaches 3 days held, and "buy to hoard", on Nov 28. It then idled at 18–19s for two more days, moved on Nov 29, and its Dec 2 median is 34.05s with a high of 41.5s on Dec 3: **+80% on the price at the alert, five days of warning before the steep part**.

| Variant | Dreamfoil listed | Price then |
|---|---|---|
| +20%, 1 day | Nov 26 00:00 | about 18.9s |
| +15%, 2 days | Nov 27 00:00 | about 19s |
| **+20%, 2 days** | **Nov 27 00:00** | **about 19s** |
| +20%, 3 days | Nov 28 00:00 | about 18.7s |
| +25%, 2 days | Dec 1 00:00 | about 24–25s |
| +30%, 2 days | Dec 2 00:00 | about 32s |

Nov 25 is +22%, so at +25% the first qualifying pair is Nov 29–30 against a baseline that has already crept up: four days later and 6s a unit dearer, about 40% of the gain to Dec 2. This is the case for +20%: it is the highest threshold that catches a rise that starts as a step of a fifth and only later runs.

The other herbs on Dec 3, same rule: Black Lotus (7.48g → 11.46g, +53%, listed Dec 2, day 3, rising), Gromsblood (24.5s → 37.9s, +54%, day 3), Blindweed (+42%, day 4), and on day 2 Plaguebloom (+52%), Golden Sansam (+37%), Purple Lotus (+28%) and Ghost Mushroom (+22%). **Not listed**: Mountain Silversage (baseline 12.61s, bar 15.13s; Dec 1 was 14.97s, 16c short, and Dec 2 15.59s, so it lists a day later if it holds), and Icecap, Sungrass and Firebloom, which have not held +20% for two whole UTC days. They are the borderline misses, and they are the weakest moves of the group.

## 7. What the rule flags on Dec 3

**258 items** at the default gate: 151 commodities and 107 gear; 85 rising, 157 holding, 16 fading; 68 new (day 2) and 190 held 3 days or more. By gate: 176 at 100g a day, 103 at 250g, 69 at 500g. The list grew from 38 on Nov 17 to 84 on Nov 23, 156 on Nov 28 and 258 on Dec 3, with 12–35 entries a day until Nov 29 and 43–71 since: the raid-consumable wave. In a quiet week expect well under 100.

The top by gold traded a day (baseline → latest day median), checked by eye against their 14 daily medians:

| Item | Kind | Baseline | Now | Rise | Held | State | Sold a day | Units listed (before) | Verdict |
|---|---|---|---|---|---|---|---|---|---|
| Arcane Crystal | commodity | 11.00g | 15.69g | +43% | 14 d | holding | 877 | 236 (86) | real; leaves tomorrow as the new normal |
| Black Lotus | commodity | 7.48g | 11.46g | +53% | 3 d | rising | 1,185 | 465 (264) | real, climbing every day since Nov 29 |
| Flask of Supreme Power | commodity | 16.99g | 26.29g | +55% | 3 d | rising | 520 | 111 (71) | real, follows Black Lotus |
| Essence of Water | commodity | 4.00g | 6.54g | +63% | 9 d | holding | 1,796 | 418 (176) | real, a steady climb from 3.7g |
| Nexus Crystal | commodity | 40.00g | 58.00g | +45% | 8 d | holding | 169 | 41 (12) | real |
| Greater Eternal Essence | commodity | 2.05g | 3.36g | +63% | 12 d | holding | 3,067 | 524 (188) | real |
| Destiny | gear | 202.51g | 390.00g | +92% | 9 d | rising | 31 | 11 (7) | real level change, 11 units: not hoardable |
| Flask of the Titans | commodity | 18.95g | 26.85g | +41% | 2 d | holding | 236 | 54 (44) | real, but it sold at 30–35g two weeks ago |
| Flurry Axe | gear | 135.99g | 300.00g | +120% | 12 d | rising | 33 | 10 (6) | real, a steady climb |
| Dark Iron Bar | commodity | 1.73g | 1.99g | +15% | 5 d | fading | 2,512 | 439 (259) | peaked at 2.59g, fading: the state says so |
| Recipe: Flask of Supreme Power | gear | 94.00g | 105.00g | +11% | 4 d | fading | 39 | 17 (11) | false positive: daily medians swing 80–160g |
| Dreamfoil | commodity | 14.66s | 34.05s | +132% | 8 d | rising | 20,832 | 3,395 (2,551) | real |
| Gromsblood | commodity | 24.5s | 37.9s | +54% | 3 d | rising | 10,339 | 2,280 (1,827) | real |
| Mooncloth Reagent Bag | gear | 63.33g | 72.70g | +14% | 8 d | fading | 30 | 8 (6) | false positive: 8 units, medians 58–100g |
| Libram of Fervor | gear | 64.51g | 100.67g | +56% | 9 d | holding | 27 | 15 (4) | noisy (45–226g a day); weak |
| Elemental Fire | commodity | 22.0s | 58.8s | +167% | 8 d | rising | 4,169 | 1,191 (526) | real |

**False positives.** Of 378 entries with an outcome, 92 fell back within 48 hours. They are of three kinds, in the list above and in the full output: (1) cooked food and fish that run a two- or three-day weekend bump (Baked Salmon, Nightfin Soup, Large Raw Mightfish, Savory Turtle Stew, Plain Ol' Paletusk twice); (2) Darkmoon cards and cheap recipes and plans with 20–40 sales a day, where two sellers set the lowest ask (the Elementals and Beasts cards, Recipe: Monster Omelet, Schematic: Thorium Grenade); (3) vendor-capped or copper-priced goods where 20% is a few copper (Precision Arrow, Raw Spotted Yellowtail, Chunk of Boar Meat). Raising the gate to 250g a day removes most of (2) and (3) (84% held); only a third day removes (1).

**Misses.** Anything whose rise is under 20% for two whole days (Mountain Silversage), and anything in its first 48 hours: by design the list is a day or two behind a jump. Items under the gate are not shown at all.

## 8. What the user does with a row

- **New (day 2)**: 7 in 10 hold. Stop selling your own stock of it cheap; stash it. This costs nothing if it falls back.
- **Held 3 days+, supply not up**: the case for buying to hoard. Entries listed at 3 days were at or above the listing price a week later 66% of the time, the median +12%, with a median peak of +28% inside the week (before the 5% cut). At 2 days the same numbers are 53%, +3% and +19%: buying on day 2 is close to break-even on average, which is why the page separates the two.
- **Supply up**: sellers are already answering. Hold what you have; do not buy more.
- **Fading** (back under +20%), or **day 12–14**: sell. An item that leaves at 14 days is the new normal; its price is no longer an opportunity, it is the price.
- The data cannot say when a rise tops out. The median riser peaks about 19–28% above its listing price within a week; the tab shows the peak so far and the state, and the Do next list still prices the actual post.

## 9. What three weeks of data can and cannot support

- **Supported**: day medians over single closes; 2 days to list and 3 before advising a buy; the liquidity gate; supply up as a warning; that +20% against +25% is a list-length and lead-time choice, not a precision one.
- **Not supported yet**: the 14-day exit (only entries to Nov 19 could reach it); baselines longer than 10 days; weekly seasonality (three weekends: the food false positives are probably a weekly pattern, and a rule that compares with the same weekdays needs 4+ weeks); how risers behave in a quiet market (17 evaluation days, 5 of them inside one market-wide consumable rally, so "still up at day 7" is flattered); day-7 outcomes for anything listed after Nov 26.
- **Re-check at 30 and 60 days of data**: the threshold, the 14-day exit, the gate, and whether a weekday-matched baseline removes the food bumps. `engine/risers.py`'s constants are the only things that move.
- **Reproduce**: the analysis scripts are not committed (they read an ad-hoc pickle of the history and have no tests, which the conventions require of anything in `tools/`). They lived in the design session's scratch folder and are not kept: `load2.py` (history → cache), `rule.py` (the rule, about 50 lines, standard library; its content is the appendix of `docs/plans/sudden-movers.md`), `report.py daily|persist|runs|index|dream|list` (run with `TRIM=6` for UTC-day alignment). **`tools/movers_report.py` over the engine function reproduces the tables** (plan MV2, 2026-12-03; [sudden-movers-report.md](sudden-movers-report.md)): 511 entries against 501, 273/384 held (71%) against 267/378, 92 fell back as here, Dreamfoil listed Nov 27 at 14.66s, and 260 risers on Dec 3 against 258. Every difference is the engine walking further back than 26 days of data let the scratch: 9 of the 10 extra entries have a baseline before Nov 7, and the Dec 3 list is 258 with the walk cut to 17 days (plan §1 R3).

## 10. Draft spec text (merged 2026-12-03; SPEC §3.3.7 and §3.5 are authoritative, with `MOVER_` constant names)

### 3.3.7 Sudden risers (planned; `engine/risers.py`)

An item whose price jumped and stayed up. Pure and deterministic: hourly closes and `now_ms` in, one record or None out (evidence: `docs/plans/sudden-risers-evidence.md`).

- **Day medians.** For each complete UTC day d (`floor(ms/86400000)`, §3.3) before today, `m[d]` is the median of the item's hourly closes in that day (the even-count rule), known when the day has at least `RISER_MIN_CLOSES` (6) closes. Today's partial day is never used.
- **Fires on day d** when `m[d]` and `m[d−1]` are known and both ≥ `B × (100 + RISER_THRESHOLD_PCT) ÷ 100`, compared in integers (`m × 100 ≥ B × 120`), where `B` is the median of the known days among `d−8 … d−2` (`RISER_BASELINE_DAYS` 7), at least `RISER_MIN_BASELINE_DAYS` (4) of them. `RISER_SUSTAIN_DAYS` is 2 and `RISER_THRESHOLD_PCT` 20.
- **An episode** starts on the first day the rule fires while no episode is open, with `B` frozen. Walking the days from `today − RISER_LOOKBACK_DAYS` (20) to yesterday, it ends on a known day with `m × 200 < B × (200 + RISER_THRESHOLD_PCT)` (under half the threshold: fell back) or when it has held more than `RISER_MAX_DAYS` (14) days (the new normal); the rule may fire again from the next day. A day with no median neither ends nor extends the comparison. The item is a riser when an episode is open on yesterday.
- **The record**: `baseline` (B, copper), `level` (the newest known day median), `rise` (`level ÷ baseline − 1`, a ratio, shown half up as a whole %), `peak` (the highest day median of the episode), `held_days` (days since the first of the two sustain days, inclusive; the page marks `held_days ≤ 2` "new", and "buy to hoard" needs `held_days ≥ 3`), `state`, and `days` (the last 14 day medians, None for unknown, for the sparkline).
- **State**: `fading` when `level × 100 < B × 120`; else `rising` when `level × 100 ≥ previous known day × 105`; else `holding`.
- **Supply**: `units` is the median units listed over the episode's first two days and `units_before` over the baseline days; `supply_up` when `units × 10 ≥ units_before × 13`.
- **Where it runs.** In the market analysis's full refresh, per item, from the closes it already reads for `med30` (§3.1.1); the record is published per item in the market summary (a new schema version) and is absent for a non-riser. Nothing in the hourly path recomputes it; the page's Now column is the item's `cur`. A local market computes it the same way and will rarely have 6 closes a day.
- **The list** (`engine/views.risers_view`): risers with `sold_per_day ≥ RISER_MIN_SOLD` (20) and `sold_per_day × baseline ≥` the chosen gate (50g by default; 100g, 250g, 500g), sorted by gold a day (`sold_per_day × baseline`) descending, then rise descending, then key. Filters: Kind (all, commodities, gear), Source, State. Every shown number, the counts in the tiles and the sort are made there (§8.5).
- **Source tags** (`engine/views`, desktop only; nothing in the summary changes). An item's tags come only from facts, never from a guess on the item class (decided 2026-12-03): its categories in the Gathering catalog (`ahsync/data/gathering_catalog.json`: Fishing, Herbalism, Mining, Skinning, Monster), plus the crafting professions whose recipes in the `recipes` table make it (gathering professions excluded). An item with neither is tagged Other. An item can carry several tags; the Source filter matches any of them. The dropdown groups Gathered (Herbalism, Mining, Skinning, Fishing, "Mob drops"), Crafted (the professions) and Other, each with its count over the gate, and hides a tag with no risers. On Dec 3: 106 of 258 risers tagged, 152 Other (gear, recipes, Waylaid Crates, Craftsman's Writs, Darkmoon cards, and gatherables Forever added that the catalog lacks, such as Death Lotus and Dark Iron Ore).
- **Coverage, not errors.** Other is large because the Gathering catalog is a Classic-era list of 150 items and the `recipes` table holds only the professions your characters have seen. Extending the catalog with Forever's gatherables and adding a full recipe list moves items out of Other; nothing is ever labelled from a guess.

### 3.3.7 addition: Sudden fallers (planned; the same module)

The mirror of a riser, with one extra condition. **One module, one function with a direction** (`engine/risers.py`: `mover(closes, now_ms, direction)`, `direction` `"up"` or `"down"`): the day medians, the frozen baseline, the episode walk, the 14-day end, the supply fields and the constants are shared, so the two lists can never disagree on a definition. Evidence: §12.

- **Fires on day d** when `m[d]` and `m[d−1]` are known and both ≤ `B × (100 − RISER_THRESHOLD_PCT) ÷ 100` (`m × 100 ≤ B × 80`), with `B` as for a riser, **and the price was steady before** (`FALLER_STEADY_PCT` 10), both of:
  - **the baseline was level**: the median of the known days among its 3 oldest (`d−8 … d−6`) `× 100 ≤` the median of the known days among its 3 newest (`d−4 … d−2`) `× 110`; each group needs one known day;
  - **the week before the baseline was not higher**: the median of the known days among `d−15 … d−9`, at least `RISER_MIN_BASELINE_DAYS` (4) of them, `× 100 ≤ B × 110`. With fewer known days it does not fire: an item needs 13 days of prices (2 + 7 + 4) before it can be a faller, which is what keeps the launch decline out.
- **An episode** ends on a known day with `m × 200 > B × (200 − RISER_THRESHOLD_PCT)` (back within half the threshold: recovered) or after `RISER_MAX_DAYS` held days (the new normal). An unknown day neither ends nor extends it.
- **The record** is a riser's with `low` (the lowest day median of the episode) in place of `peak`, and `rise` negative (shown "−28%"). **State**: `recovering` when `level × 100 > B × 80`; else `falling` when `level × 100 ≤ previous known day × 95`; else `holding`. `supply_up` as for a riser.
- **Published** beside the riser record (`riser`, `faller`). An item can hold both: a riser that gives back part of its rise (100 c, then 300 c for a week, then 200 c) is still a riser against its frozen baseline and a faller against last week, and it is shown in both lists (1 on Dec 3). The risers' rule is unchanged: it has no steady condition, since a trailing median already sits above a falling price.
- **The list** (`engine/views.movers_view(direction)`): the same gate, sort (gold a day, then the larger move, then key), Kind, Source and State filters and Source tags (one function for both directions). **What to do** for a faller, one engine-made phrase: `recovering` → "bouncing back"; a commodity → "cheap to use, don't flip"; gear with `held_days ≤ 3` → "buy the dip"; other gear → "still low". There is no "sell" phrase: the data does not support one (§12.5).
- **How it differs from the buy windows and Do next.** A buy window (§3.3.4) is a recurring hour of the week in which the item is usually cheap; Flip and Buy for later (§3.4) compare the price now with the item's level. The level follows sales with a one-day half-life, so two days into a drop it has already moved down and neither sees the item as cheap. A faller compares with a baseline frozen a week back, says how long the drop has held and whether supply caused it, and lists items you do not trade. It recommends nothing by itself: a gear dip worth buying still goes through Flip, which prices the auction.

### 3.5 Outputs, Dashboard: **Sudden risers** (planned)

After Flip in the bar, with a count. Tiles: Risers (count, "N new today"), Rising, Holding, Fading. Filters: Kind, State, Min traded a day, a search box. Table: Item (quality colour; a "new" badge while `held_days ≤ 2`, no badge after) · Before (baseline) · Now (`cur`, with the latest day median under it) · Rise · 14 days (sparkline with the baseline as a line) · Held ("3 d", with "since Nov 25") · State · Peak · Sold/day · Traded/day · Listed (units, with "was N" and a "supply up" flag) · What to do (one engine-made phrase: "stash yours", "buy to hoard", "hold, don't add", "sell"). Clicking a row opens the item detail. Footer: "258 risers · 68 new · rule: 2 days at +20% over the 7 days before · day medians to Dec 2 · market data 14 min old". States: loading ("Reading the market…"); empty ("No item has held a 20% rise for two days. That is the usual state of a quiet market."); too little history ("Needs 9 days of hourly prices; this market has N"); stale (the page's usual amber pill when the summary is over 3 h old, and the list greyed when the newest complete day is missing). GET only; no new write endpoint.

**With the fallers (planned, same batch): one page, "Sudden movers".** A Risers | Fallers switch under the title, each with its count; the nav shows both ("258 ↑ 46 ↓"); `#Movers` opens on Risers, `#Movers/fallers` on Fallers. Everything else is the risers' page with the direction's words: tiles Fallers ("N new today"), Falling, Holding, Recovering; columns Before · Now · Drop · 14 days · Held · State · Low · Sold/day · Traded/day · Listed · What to do; the sparkline's held days in red; empty "No steady item has held a 20% drop for two days."; too little history "Needs 13 days of hourly prices; this market has N". Switching keeps Kind, Source (when the other list has that tag), the gate and the search, and resets State. One GET payload carries both lists.

### Scenarios (new prefix `RS` for the engine; the dashboard rows continue `D`)

| ID | Given / When | Then |
|---|---|---|
| RS1 | An item's day medians for 7 days are 1594, 1380, 1399, 1569, 1466, 1431, 1495 c, then 1788 and 1881; now is the start of the next day | the baseline is 1466 c (the 4th of the sorted 7); the bar is 1759.2; both days clear it: a riser, level 1881, rise 0.2831 shown +28%, held 2 days, marked new, peak 1881, state `rising` (1881 × 100 ≥ 1788 × 105 = 187,740) |
| RS2 | RS1 with only the last day elevated (… 1495, 1500, 1881) | not a riser: one day is a spike |
| RS3 | RS1 with the first elevated day at 1759 c | not a riser: 175,900 < 175,920; at 1760 c it is |
| RS4 | RS1 continued with 1799, 1873, 2268, 2492, 3181, 3405 | still one episode with the baseline 1466 (frozen, although the 7 days before now have a median of 1881): held 8 days, no longer new, level 3405, rise shown +132%, peak 3405, `rising` (340,500 ≥ 3181 × 105) |
| RS5 | RS1 continued with 1700 (under the 1759.2 bar, over the 1612.6 half bar), then 1600 | after 1700: still a riser, state `fading`, held 3; after 1600 (320,000 < 322,520): no riser, and the rule does not fire again on these days |
| RS6 | RS1 continued at 1900 c every day | a riser through held day 14; on the day after, none (the new normal), and no new episode: the 7 days before are all 1900 |
| RS7 | A day with 5 hourly closes among the sustain days; then the same day with 6 | unknown, so no riser; with 6, its median counts |
| RS8 | Only 3 of the 7 baseline days are known; then 4 | no riser; with 4, the baseline is their median by the even-count rule (1380, 1431, 1466, 1594 → 1448) |
| RS9 | An episode with an unknown day in the middle (a collector gap) | the gap neither ends it nor counts against it; `held_days` still counts calendar days |
| RS10 | RS1 where the level then holds: 1881, 1881 | state `holding` (188,100 < 1881 × 105) |
| RS11 | Units listed: median 2,551 over the baseline days, 3,395 over the two sustain days; then 3,300 | `supply_up` true (33,950 ≥ 33,163); with 3,300 false (33,000 < 33,163) |
| RS12 | The same closes and `now_ms`, run twice, and with the closes given in reverse order | identical records (§8.6) |
| RS13 | Three risers: 20,832 sold a day at a 1466 c baseline (3,054g a day), 30 a day at 63g (1,890g), 19 a day at 100g; the gate at 50g, then 250g with Kind = commodities | the first two, in that order; the third is under 20 sold a day; at 250g and commodities, only the first; the tiles count what is shown |
| RS14 | Launch decline: day medians halving every 3 days for 9 days, then flat for 2 | no riser: the baseline is above the price throughout |
| D115 | The Sudden risers page with RS13's two rows | the columns and badges of the mockup; Dreamfoil "14s 66c → 34s 5c · +132% · 8 d · since Nov 25 · rising · buy to hoard"; footer "2 risers · 0 new · …" |
| D116 | The page when no item is a riser; when the market has 6 days of history; when the summary is 4 h old | the empty line; "Needs 9 days of hourly prices; this market has 6"; the amber pill and the list as it was |
| D117 | Four risers: Dreamfoil (catalog: Herbalism), Essence of Water (catalog: Monster; a known Alchemy recipe makes it), Death Lotus (in neither, item class Trade Goods Herb), Waylaid Crate: Expert Fabrics (in neither); Source = Herbalism, then Mob drops, then Other | tags Herbalism · Mob drops + Alchemy · Other · Other; Herbalism shows only Dreamfoil (no tag is inferred from the item class), Mob drops shows Essence of Water, Other shows Death Lotus and the crate; the dropdown reads "Herbalism (1)", "Mob drops (1)", "Alchemy (1)", "Other (2)" and has no Mining entry |
| RS15 | A faller. Day medians: a prior week with five known days 99,900, 95,000, 199,800, 239,000, 209,086 c; a baseline week 279,999, 250,000, 310,099, 294,094, 293,998, 299,897, 245,095; then 235,047 and 216,749; `direction` down | the baseline is 293,998 c; the bar is 235,198.4 and both days are under it (23,504,700 ≤ 23,519,840); steady: the baseline's oldest 3 days (median 279,999) are not 10% above its newest 3 (293,998), and the prior week's median 199,800 is under 323,397.8: a faller, level 216,749, shown −26%, held 2 days, new, low 216,749, state `falling` (21,674,900 ≤ 235,047 × 95) |
| RS16 | RS15 with the first low day at 235,199 c | not a faller: 23,519,900 > 23,519,840 |
| RS17 | A slide, not a step: a baseline week of 39,850, 32,097, 30,300, 21,654, 23,649, 23,400, 17,549, then 18,498 and 13,770 | the mirror bar is met (baseline 23,649, bar 18,919.2), but the baseline's oldest 3 days (median 32,097) are 37% above its newest 3 (23,400): 3,209,700 > 2,574,000, so no faller |
| RS18 | A level baseline of 100 c for 7 days, the week before at 150 c, then 75 and 75; then the week before at 110 c; then only 3 of its days known | no faller (15,000 > 11,000); a faller at 110 (11,000 ≤ 11,000); none with 3 known days: the first 12 days of an item's prices can never fire it |
| RS19 | RS15 continued with 202,797, 203,621, 231,444, 229,947, 226,599, 211,848 | one episode, baseline 293,998 (frozen): held 8 days, level 211,848 shown −28%, low 202,797, `falling` (21,184,800 ≤ 226,599 × 95 = 21,526,905) |
| RS20 | RS15 continued with 240,000 (over the 235,198.4 bar, under the 264,598.2 half bar), then 265,000 | after 240,000: still a faller, `recovering`, held 3; after 265,000 (53,000,000 > 52,919,640): none |
| RS21 | RS15 continued at 216,749 every day; then the same closes with `direction` up | `holding`; a faller through held day 14, none the day after. With `direction` up: no riser on any day, and RS1's closes with `direction` down give no faller |
| RS22 | The fallers view: a commodity faller held 8 days and falling; gear held 2; gear held 5; gear `recovering`; the gate at 50g | "cheap to use, don't flip" · "buy the dip" · "still low" · "bouncing back"; sorted by gold a day; the tiles count Fallers, Falling, Holding, Recovering over the gate; no row says "sell" |
| D118 | The Sudden movers page on Fallers with RS19's item (Cured Rugged Hide, 1,158 sold a day, 182 listed against 91 before; `recipes`: Leatherworking) | "29g 39s → 21g 18s · −28% · 8 d · since Nov 25 · falling · low 20g 27s · 182, was 91 · supply up · cheap to use, don't flip", tagged Leatherworking; the switch reads "Risers 258 · Fallers 46" and the nav "258 ↑ 46 ↓" |
| D119 | On Fallers: no faller; a market with 9 days of history (risers shown, fallers not yet); Source = Herbalism chosen on Risers, then switching to Fallers, where no faller has it | the empty line; "Needs 13 days of hourly prices; this market has 9" on Fallers only; Source falls back to All sources, the gate, Kind and search stay, State resets |

`RS1`–`RS22` and `D115`–`D119` go into `tests/pending_scenarios.txt` at the spec merge; RS1–RS12 are shared scenarios only if the addon ever ports the rule (it does not in this batch: the tab is dashboard-only).

## 11. Decisions (user, 2026-12-03)

1. **Threshold +20%.** Same precision as +25% (71% either way), a longer list (121 against 95 a day), and Dreamfoil four days earlier.
2. **Shown at 2 days with a "new" badge on the first two days, no other badge.** No "confirmed" badge, tile or filter; the third day only gates "buy to hoard".
3. **Default gate 50g traded a day.** The page offers 50g, 100g, 250g and 500g; the choice is remembered in the browser like the dashboard's other filters (no config key).
4. **Gear included**, with the Kind switch defaulting to All.
5. **Sudden fallers are built in this batch, with the risers.** Their rule, evidence and view are designed from the same data before the spec merge (§12).
6. **No notifications in this batch**: a count next to the tab name and "N new today" on the Risers tile. "Notify when an item I hold becomes a riser" is the first follow-up.
7. **The "What to do" column stays** (stash yours, buy to hoard, hold, don't add, sell).
8. **Source tags never guess**: catalog and recipes only, everything else Other.

## 12. Sudden fallers: evidence and rule

Same data, same method and same outcome definitions as §1–§2, mirrored, **except the entry**: here an **entry** is the rule firing for an item that passes the gate that day (an item crossing the gate later in an episode is listed but is not an entry; corrected 2026-12-03 in MV2, which found the two analyses had differed); **still down** means the median of the next 48 hours (or the day median 3 or 7 days later) is at most baseline −10%; **bounced back** means above baseline −5%; "entry" is the day median on the day it was listed. Evaluated every complete UTC day from Nov 17 to Dec 3, gate 20 sold a day and 50g a day. The riser numbers were not assumed to carry over, and several do not.

### 12.0 The rule

**A faller is an item whose price was steady, then both of the last 2 complete days are at least 20% below the median of the 7 days before them.** Steady means two things: those 7 days were not themselves sliding (the median of their first 3 days no more than 10% above the median of their last 3), and the week before them was no more than 10% higher than they were. The baseline is frozen; the item leaves when a day is back above −10% (recovered) or after 14 days (the new normal). Same gate, same day medians, same supply flag as a riser.

| Part | Value | Evidence |
|---|---|---|
| Threshold | −20% | 63–68% still down at 48 h from −15% to −30%; as for risers it sets the list length, not the precision |
| Sustain | 2 days | still down at 48 h: 51% after 1 day, 68% after 2, 84% after 3 (§12.2) |
| Steady before | baseline level within 10%, prior week within 10% | without it 461 entries and 233–719 rows a day, nearly all the launch decline; with it 97 entries and 4–46 rows (§12.1) |
| Ends | a day above −10%, or 14 days | the mirror of the riser's exit; 14 days untested, as there |
| Supply flag | units listed up 30% | 76% still down with supply up, 65% with it flat, 2 of 6 with it down (§12.3) |

### 12.1 The launch decline, and what separates a step from a slide

The mirror rule alone (no steady condition) is useless in this market: a trailing median sits above a falling price, so every item still coming down from launch fires it.

| Condition | Entries | On the list, Nov 17 → Nov 28 → Dec 3 | Still down 48 h | Bounced back 48 h |
|---|---|---|---|---|
| none (the plain mirror) | 461 | 268 → 719 → 233 | 351/401 (88%) | 9% |
| baseline level within 10% | 292 | 12 → 182 → 155 | 196/247 (79%) | 17% |
| prior week no more than 10% above the baseline | 149 | 0 → 55 → 67 | 80/114 (70%) | 24% |
| **both** | **97** | **0 → 29 → 46** | **48/71 (68%)** | **27%** |

- The plain mirror listed 268 items on its first day and 719 by Nov 28, then shed them only because they reached the 14-day end. Its entries whose history is too short to have a prior week (258 of 461) are still down 96% of the time and worth 2% less a week later: that is the decline, not an event.
- **The prior-week test does most of the work** and is the launch guard: an item cannot be a faller until it has 13 days of prices, and not while the week before its baseline was more than 10% higher.
- **The level-baseline test removes slides that start inside the baseline.** Black Dragonscale passed the prior-week test (it had risen from a lower price) and then slid from 3.99g to 1.75g across its baseline week; with the test it is not a faller. The test takes the Dec 3 list from 67 to 46.
- "Compare with the decay trend" was not used: with 3 weeks of data a fitted trend per item is noisier than these two medians, and both tests are checkable by hand.
- The condition is deliberately one-sided. An item that rose and then dropped (Cured Rugged Hide: 10g, 24g, 29g, then 21g) is a faller; an item that was already falling is not.

### 12.2 Threshold, sustain and gate (with the steady condition)

| Variant | Entries | Still down 48 h | Bounced back 48 h | Day 7: still down | Day 7 ≥ entry +6% | Mean on the list (Nov 23 on) |
|---|---|---|---|---|---|---|
| **−20%, 2 d, 50g** | **97** | **48/71 (68%)** | **19 (27%)** | **17/32 (53%)** | **84%** | **29** |
| −15%, 2 d | 156 | 75/119 (63%) | 41 (34%) | 25/52 (48%) | 85% | 44 |
| −25%, 2 d | 59 | 28/43 (65%) | 10 (23%) | 13/21 (62%) | 86% | 19 |
| −30%, 2 d | 41 | 21/32 (66%) | 6 (19%) | 11/17 (65%) | 88% | 14 |
| −20%, 1 d | 244 | 95/188 (51%) | 72 (38%) | 46/98 (47%) | 73% | 55 |
| −20%, 3 d | 52 | 31/37 (84%) | 6 (16%) | 12/17 (71%) | 59% | 19 |
| −20%, 2 d, 5 sold and 10g | 486 | 274/385 (71%) | 96 (25%) | 95/142 (67%) | 64% | 156 |
| −20%, 2 d, 100g | 48 | 22/32 (69%) | 9 (28%) | 7/11 (64%) | 55% | 13 |
| −20%, 2 d, 50 sold and 250g | 12 | 8/9 (89%) | 1 (11%) | 3/4 | 2/4 | 5 |

- **Sustain matters as for risers** (51% → 68% → 84%), so 2 days, with the same "new" badge.
- **The threshold again buys no precision.** −20% keeps the two lists symmetric and the page explainable in one sentence.
- **A fall is less durable than a rise.** A 2-day riser holds 71% of the time and 78% are still up at day 7; a 2-day faller holds 68% and only 53% are still down at day 7. Prices in this market come back up more readily than they come back down.
- **The same gate works.** At 250g a day falls are very durable (8 of 9) but there are 5 rows; at 10g the list is 156 rows.

### 12.3 Who stays down and who bounces

The 97 entries of the chosen rule. Day 3 has the most outcomes (63); day 7 has 32, all from entries of Nov 20–26.

| Split | Entries | Still down 48 h | Day 3: still down | Day 3 ≥ entry +6% | Day 3 ÷ entry (median) | Day 7 ≥ entry +6% | Day 7 ÷ entry (median) |
|---|---|---|---|---|---|---|---|
| all | 97 | 48/71 (68%) | 65% of 63 | 75% | 1.18 | 27/32 (84%) | 1.51 |
| commodity | 35 | 21/26 (81%) | 71% of 21 | 62% | 1.10 | 5/8 | 1.23 |
| gear | 62 | 27/45 (60%) | 62% of 42 | 81% | 1.25 | 22/24 (92%) | 1.51 |
| traded 250g a day or more | 20 | 13/14 (93%) | 83% of 12 | 67% | 1.12 | 3/6 | 1.12 |
| traded under 250g a day | 77 | 35/57 (61%) | 61% of 51 | 76% | 1.24 | 24/26 (92%) | 1.51 |
| units listed up 30% or more | 48 | 26/34 (76%) | 70% of 30 | 77% | — | 16/19 (84%) | 1.45 |
| units listed within 30% | 41 | 20/31 (65%) | — | — | — | 9/11 | 1.51 |
| units listed down 30% or more | 8 | 2/6 | — | — | — | 2/2 | — |
| fall over 50% | 17 | 11/11 (100%) | — | — | — | 6/7 | 1.23 |

Control: every gated item on Nov 23–26, day 7 against day 0 (4,090 item-days): median 1.01, and 41% are 6% or more higher.

- **Commodities and heavily traded items: the drop is real.** 81% still down after two days (93% at 250g a day), 71% after three. The price does lift a little off the first low (a median +10% by day 3), which after the 5% cut is nothing.
- **Gear and thinly traded items: the drop usually comes back.** 81% are 6% or more above the entry price three days later and 92% a week later, against 41% for any item; the median is +25% at day 3. These are a few sellers undercutting each other on 10–50 listed units, and the lowest ask returns when their stock is gone.
- **Supply up is the common cause, and a mild signal.** Half the fallers (48 of 97) have 30% more units listed than before, as do half the risers (236 of 501); they stay down a little more often (76% against 65%). A flood of listings is why most of these prices fell. It is shown, as for risers, and decides nothing.
- **Very deep falls (over 50%) all held at 48 h** (11 of 11): they are repricings, not dips.

### 12.4 What the rule flags on Dec 3

**46 fallers** at the default gate (20 commodities, 26 gear; 13 new; 20 falling, 23 holding, 3 recovering; 25 with supply up); 28 at 100g a day, 14 at 250g, 7 at 500g. Against 258 risers the same day: in a rising market the fallers list is short, and before Nov 20 it is empty by construction.

| Item | Kind | Before | Now (day median) | Drop | Held | State | Listed (before) | Verdict |
|---|---|---|---|---|---|---|---|---|
| Cured Rugged Hide | commodity | 29.40g | 21.18g | −28% | 8 d | falling | 182 (91) | real: supply doubled; rose 10g → 31g in mid-November, now coming off |
| Scorpok Pincer | commodity | 99.0s | 65.1s | −35% | 4 d | falling | 511 (287) | real, supply up |
| Sacred Cloth Leggings | gear | 45.50g | 30.00g | −35% | 6 d | holding | 11 (5) | noise: daily medians 22g–75g on 11 units |
| Recipe: Transmute Legionite | gear | 11.87g | 9.99g | −16% | 5 d | recovering | 27 (29) | bounced, as gear does; leaves soon |
| Essence of Undeath | commodity | 29.5s | 24.0s | −19% | 4 d | recovering | 771 (509) | a real dip closing |
| Eight of Elementals | gear | 13.40g | 4.96g | −63% | 5 d | falling | 25 (16) | Darkmoon card, medians 4g–17g: noise |
| Chimera Leather | commodity | 9.8s | 6.8s | −31% | 2 d | falling | 1,010 (1,016) | real and new; no supply change, so demand fell |
| SAF-T Clever Dynamite | commodity | 2.94g | 1.25g | −58% | 2 d | falling | 95 (48) | noisy (0.94g–5.00g a day) |
| Pattern: Wicked Leather Headband | gear | 8.24g | 2.08g | −75% | 3 d | falling | 30 (20) | real: three days of lower lows |
| EZ-Thro Grenade | commodity | 85.0s | 34.0s | −61% | 10 d | falling | 80 (22) | real, supply nearly four times |

**False positives** are the riser's second kind again: Darkmoon cards, patterns and recipes with 20–60 sales a day and a few dozen listed, whose day medians swing by half on their own. They are most of the gear rows, and they are exactly the ones that "bounce". The steady condition does not remove them (a noisy series is level on average). The 250g gate does. **Misses**: any item with under 13 days of prices; a drop that follows a slide (by design); a fall of under 20% for two whole days.

### 12.5 What the user does with a faller

| Action | Supported? | Numbers |
|---|---|---|
| **Buy the dip (gear, first 3 days)** | yes, for a few units | 81% were 6%+ above the entry price at day 3 (n 42), 92% at day 7 (n 24), median +25% and +51%; any item: 41%, +1%. There are rarely more than a handful of units at the low price, and the Flip page prices each auction |
| **Buy a commodity dip to resell** | no | 71% still down at day 3; median +10% off the low, about +5% after the cut; 19% lower still |
| **Buy it cheap for your own crafting** | yes | a commodity faller is 20% or more under last week's price and 8 in 10 are still there in two days: no hurry, and no reason to pay the old price |
| **Stop crafting or farming it for sale** | yes, for commodities | the same number read the other way: 81% still down after two days, 93% for the heavily traded |
| **Sell your stock before it falls further** | **not supported** | at day 7 only 12% of fallers were below the entry price (38% of commodities, n 8); the median low of the week is 4% under entry. Most of the fall has happened by the time two days have passed. The page has no "sell" phrase for a faller |
| **Wait for it to recover before selling** | weak | 44% were back within 5% of the old price at day 7, 53% still 10%+ down (n 32) |

So the phrases are: "buy the dip" (gear, held 3 days or less), "cheap to use, don't flip" (commodities), "bouncing back" (recovering), and "still low" with no advice for gear past its third day.

**Against the buy windows and Do next** (by the spec's definitions, not measured): a buy window is a recurring cheap hour of the week; a faller is a one-off change of level. Flip and Buy for later compare the price with the item's level, which follows sales with a one-day half-life, so two days into a drop the level has moved and the item no longer reads as cheap there. A faller keeps the week-old baseline, so it is the only place that says "this is 28% cheaper than last week and has been for 8 days". It does not replace them: buying still goes through Flip, which checks the chance to sell and the cut.

### 12.6 What the data cannot support

- **Fallers have a third of the evidence risers have**: 97 entries, 71 with a 48-hour outcome, 32 with a day-7 outcome, all of those from seven entry days (Nov 20–26) whose day 7 falls inside the consumable rally. The direction of each finding is clear; the percentages are not precise. The commodity day-7 row is 8 items.
- **The first faller was possible on Nov 20.** There is no quiet-market sample at all, and no market-wide fall to test against: every drop here happened while the median item was flat or rising.
- **The bounce in gear may be noise, not opportunity.** A day median of the lowest ask on 10–50 units says a cheap listing existed for two days, not that many could be bought at it. Whether a real purchase at the dip resells is a question for the simulator's paper trading, not for this table.
- **Re-check at 30 and 60 days** with the risers: the steady percentages (10% and 10%), whether −20% should be deeper for gear, the 14-day end, and all of §12.3.
- **Reproduce**: `rule2.py` (the rule with a direction and the steady condition) and `fall.py grid|flat|detail|sens|list` in the same scratch folder as §9, run with `TRIM=6`, not kept. **`tools/movers_report.py` reproduces these tables** (plan MV2): 98 entries against 97, 49/72 still down against 48/71, 19 bounced as here, 452 entries without the steady tests against 461, 244 at 1 day and 52 at 3 days as here, and the Dec 3 list of 46 with every count in §12.4.

## 13. Decisions: fallers (user, 2026-12-03)

All six approved as recommended ("looks good", 2026-12-03), plus one the main session raised: **an item can appear in both lists** (Imperial Plate Belt on Dec 3). The merged text is SPEC §3.3.7 and §3.5; the plan is `docs/plans/sudden-movers.md`. The numbered text below is the recommendation as it was put.

1. **One page, renamed "Sudden movers", with a Risers | Fallers switch (recommended), or two tabs.** One page: the rule, columns, filters and states are the same, the bar already has 13 entries, and the fallers list is short (46 against 258) and was empty for the first two weeks, so a tab of its own would often be blank. The rename is the cost: you asked for "Sudden risers". The alternative that keeps the name is a tab still called "Sudden risers" with the switch inside, which hides the fallers from the bar. The mockup shows the rename and opens on Risers.
2. **The steady condition: both tests (recommended, 46 rows today) or the prior-week test alone (67 rows).** Alone it lets in slides that begin inside the baseline week (Black Dragonscale). Both is the stricter reading of "a sudden step down, not the long decline".
3. **Gear in the fallers list (recommended: yes, as for risers).** It is where the list is noisiest and also where the only supported purchase is. Commodities-only is one click on the Kind switch.
4. **"What to do" for fallers: the four phrases above (recommended), or facts only.** They rest on 21–42 outcomes each. If that is too thin for advice on the page, show State and the supply flag and leave the column empty for fallers until the 30-day re-check.
5. **No "sell before it falls further" (recommended).** The data argues against it; say so if you want it shown anyway as a caution on commodity rows.
6. **Threshold −20% to match the risers (recommended).** A deeper bar for gear (−30%) would cut its noise (41 entries against 97) at no gain in precision.
