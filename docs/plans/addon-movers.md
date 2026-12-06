# Sudden movers in the addon: plan (2026-12-04)

Status: **AM1–AM4 built (2026-12-05)**: the batch is complete. The desktop pre-release waits for the user's go. Still to see in game (P2): the notice's chat links, the hover lines through a tooltip refresh, a click from the AH's Sell view, `/ahp perf`. **Standing approval given by the user 2026-12-05** ("start AM1 now").

Design: **approved by the user 2026-12-04.** The mockup is [docs/mockups/addon-movers.html](../mockups/addon-movers.html). The spec merge covers SPEC §3.5 Sudden movers and The movers, §4.3's tab table, tooltip order and Movers, §5's layout, §7 and §8.5, plus ARCHITECTURE §2. The pending scenarios are RS25, EX28, A115–A120, TT53, UI33 and FM94. The previous batch, which built the dashboard page and the rule, is [sudden-movers.md](sudden-movers.md). Its decisions stand, and this plan does not restate them. **The standing approval for this batch is the user's to give** when this plan is committed. Until then, nothing below is executed.

## 0. The objective

Show the dashboard's Sudden movers in the game in three places, built from the rows AHSync already makes:

- a **Movers tab** with a Risers | Fallers switch;
- a **tooltip line** on any item that is a mover;
- a **chat notice at login** when an item your characters hold is a mover.

Done means:

1. All 11 pending IDs have tests and are out of `tests/pending_scenarios.txt`.
2. `tools/verify.ps1` passes at every milestone, with the snapshot diff this plan predicts (§2).
3. The tab matches the mockup in the visual goldens (UI33), and the user has seen it in game: the ↑ and ↓ glyphs, the item links in chat, and the notice timing.
4. SPEC and ARCHITECTURE say "built", with module names.

## 1. Decisions already made

The user, 2026-12-04 (questions, then the mockup's approval):

1. **Tab + tooltip line.** A Movers tab, and one line in the item tooltip for a mover.
2. **A chat notice at login** for movers your characters hold, once per daily list.
3. **The dashboard's gates.** AHSync exports the rows at 50g traded a day. The tab offers 50g / 100g / 250g / 500g, saved per account in `AHProfitDB.movers.gate`. The tooltip line and the notice use every exported row, whatever the tab's gate.
4. **"You hold" counts every character on the same market**: bags, bank, mail and listed auctions, as stored.
5. **The tab sits after Flip.**
6. **Traded/day is shown in whole gold** ("3,054g"), as on the dashboard.
7. **Left out of the tab**: the sparkline, the Source and State filters, the search box, sortable headers and the tiles. Peak or Low, Listed, Sold/day and the What to do sentence go in the row's hover.
8. **Notice off switch**: `/ahp movers notice off|on`, on by default. `/ahp movers` opens the tab.

Taken while merging the spec, where the mockup was silent. **S1–S3 change what the user sees and are flagged in the merge's hand-off.** Opus does not revisit them unless the user does.

- **S1, Kind is not saved.** It is back to All at each /reload. The mockup said so, and only the gate is remembered.
- **S2, the notice on a missed run.** When the daily analysis was missed (over 26 h old), nothing is printed and `noticed` is left unchanged, so the notice still comes once the list is fresh. With nothing held, nothing is printed but `noticed` is set. Turning the notice back on does not replay an old list.
- **S3, the notice's timing.** It comes 5 seconds after login through `Adapter.After`. When you are in combat at that moment, it waits for the end of that combat, as the mockup said ("a few seconds after login, outside combat").
- **S4, the addon compares no money.** Each exported row carries `gate`, the highest of the four gates it passes (1–4), computed by the engine from the exact copper. Rounded gold could otherwise put a 99.6g row over the 100g gate.
- **S5, the export copies the staged page.** `movers_view.stage` adds `export: {"up": [...], "down": [...]}`, made by a new `movers_view.addon_row`. `export/addon_files.mover_rows` reads it as `cooldown_rows` reads Cooldowns'. The export computes nothing.
- **S6, inside the checksum, `EXPORT_VERSION` 12 on both sides in one milestone** (the CD precedent, EX23). An addon at 11 shows FM35's message until it is updated. Releases go out together, so this is the usual upgrade path.
- **S7, file layout.** `UI/MoversView.lua` holds the logic and `UI/MoversTab.lua` draws, as Cooldowns does. `MainWindow.lua` (930 lines), `TooltipView.lua` (811) and `ViewModel.lua` (808) are near the 1,000-line limit, so each gains only a few lines of wiring. The decode lives in `Core/Market.lua` (436), as `Market.Movers`.
- **S8, a row the addon can't read is skipped** and counted in the tab's footer (FM94), never a Lua error.
- **S9, names.** The milestones are AM1–AM4. The export table is `MV`, and the saved settings are `AHProfitDB.movers.{gate, notice, noticed}`.

To confirm in the milestone named (Opus appends the outcome here):

- **P1 (AM3), tab width.** Eight tabs plus "Movers 258↑ 46↓" must fit at 560 px (UI33). If they don't, the label drops its counts (they stay on the switch), and this plan records it.
- **P2 (AM3), the glyphs and links in game.** ↑ and ↓ in Forever's font, and an item link built through the Adapter in the `|cnIQ` form. Both are marked `-- UNVERIFIED:` until the user has seen them. The fallbacks are "258/46" and a plain coloured name.
- **P3 (AM2), the stored holdings.** Confirm that `AHProfitDB.inventory[charId]` (bags, bank, mail) and `ownAuctions` are readable for every character on the account, with each one's market from `charMarkets`. Find the function the Inventory tab or the tooltip's Inventory line already uses, and reuse it rather than writing a second counter.
- **P4 (AM1), the snapshot.** w1 has 0 days of hourly prices, so `MV` carries both short sentences and no rows. Confirm, and record the diff size.

Taken during AM1 (2026-12-05, Opus):

- **A1, both lists are decoded once, when first asked.** SPEC said a row is decoded only when drawn. The tab's counts at each gate need every row's gate, so the first tab open would decode them all anyway. About 300 short strings decode in well under a millisecond. `Market.Movers` decodes both lists once per checked file and builds the key index that `Market.MoverOf` reads. SPEC §3.5 The movers and §4.3's Cost bullet say so now.
- **A2, RS25's faller `cur` corrected to 215,095.** That is the existing D118 fixture's price ("21g 51s" in the mockup), not 211,848, the day median I had written in the spec merge.
- **A3, a movers page staged before AM1 exports `MV = { carried = false }`.** That page carries no `export`. The next re-plan restages it, so this lasts at most one refresh after an upgrade (`mover_rows` returns None).
- **P4 resolved: the snapshot moved as EX28 predicts** (8 lines). The market file gains `MV` (carried, through 20004, both short sentences for 0 days, no rows), `views.movers` gains its empty `export`, and both addon files' `exportVersion` goes from 11 to 12.
- **A4, tests that stood for "a newer AHSync"** used export version 12. They now use 13, and the hand-built files in `tests/support/lua/` and four specs say 12, as at each earlier bump.

Taken during AM2 (2026-12-05, Opus):

- **B1, money as the dashboard writes it.** The tab, hover and tooltip line use `ViewModel.MoverMoney`, a twin of `movers_view.money2`: two leading parts, the third dropped, not rounded. So Cured Rugged Hide reads "29g 39s" in the game and on the page, where the Flip tab's `CellMoney` would say "29g 40s". The mockup's four hand-rounded prices are corrected to match.
- **B2, the hover's explanation is the dashboard's What to do header line** for the phrase ("Hold, don't add: supply is up."), word for word from the built page, not the mockup's paraphrase. The "still low" phrase has no other text on the page. A118 and SPEC §4.3 say so.
- **B3, You hold counts what the tooltip's Inventory line counts** (bound units included, TT30), limited to this market's characters, in character-id order, places in the order bags, bank, mail, AH.
- **B4, split scenarios.** AM2 tests the view-model half of A115, A118, A119, A120 and TT53 under plain names. Their IDs close in AM3 with the drawn half: the gate kept across /reload, the item tooltip after the hover, the chat print with links, the slash commands, and the tooltip's placement and width. A116, A117 and FM94 are whole in the view model and close now.
- **B5, the empty text with a hint** keeps the page's empty sentence before "N risers trade less than 500g a day; lower Min traded to see them.", as A116 states.

Taken during AM3 (2026-12-05, Opus):

- **C1, Details and Min chance move to the snapshot line (the user, 2026-12-05).** Eight tabs plus the Portfolio tab's Details and Min chance did not fit on the tab row at 640 px. They now sit at the right end of the line under the tabs, and the Movers tab keeps its counts. On a Portfolio view with no snapshot line (no usable market file), Min chance stays on the tab row and the Movers tab reads plain "Movers". This resolves **P1**. UI4, UI13, UI16 and UI31 were reworded.
- **C2, "nothing cut" is checked at 640 px only.** At 560 px long item names are cut on the Movers tab, as they already are on the Cooldowns tab; UI33 still draws the 560 px window (its `small` golden).
- **C3, the hover shows the item's tooltip first, then the mover lines.** Showing an item in a tooltip clears it, so lines can only follow the item's own. The mover hover drops its title line, which the item's tooltip already shows. A118 and SPEC say so.
- **C4, money in the tab's cells and hover uses the coin icons** every money cell uses (UI30), not the dashboard's plain "14s 66c".
- **C5, the row's sub-line spans the row**, from Item's left to the row's right end, since the sources, the kind and "you hold N" are wider than the Item column.
- **C6, the notice and /reload.** A /reload fires PLAYER_LOGIN again; `noticed` keeps it to once per daily list. The notice prints a chat link from `Adapter.ItemLink`, or "[name]" when the client has no link yet. It saves nothing on a file without movers (the SavedVariables golden is unchanged).
- **C7, a click searches only while the AH is open.** `Adapter.SearchAH` now does nothing when the AH frame is closed (marked UNVERIFIED).
- **P2, glyphs resolved in game (the user, 2026-12-05):** ↑ and ↓ drew as boxes in the tab label, so the label is the fallback "Movers 258/46" (risers/fallers). The chat links, the hover refresh and the click search from the Sell view are still open.
- **C8, whole gold from 100g in the Before and Now cells (the user, 2026-12-05).** In game, Destiny's "202g 50s" was cut in its 52 px cell. From 100g up the cells read whole gold ("202g", `ViewModel.MoverCellMoney`); the hover keeps the exact price. The Traded/day header, also cut, reads "Traded" and its tooltip says "a day".

## 2. Working rules

- **Scenario first.** Each test is named after its ID, and the ID leaves `tests/pending_scenarios.txt` in the same commit.
- **Bugs.** A bug found on the way gets its reproducing row first, then the fix, then the SPEC rule it corrects and a LESSONS entry.
- **The engine is pure.** `movers_view.addon_row` takes the row and the newest day, with no clock and integers throughout. Engine branch coverage stays at 100%.
- **No arithmetic in frame code.** `UI/MoversView.lua` makes every text, count, colour flag and state, and is tested in Lua. `UI/MoversTab.lua`, the tooltip wiring and the notice only draw or print what it returns (SPEC §8.5).
- **Every WoW call goes through the Adapter.** That covers chat printing, links, the timer and the combat check. A guess is marked `-- UNVERIFIED:`.
- **Performance (SPEC §5.1).** No `OnUpdate` and nothing in combat. The rows are decoded lazily, with a key index built once on first ask. The tab is drawn from pooled rows. Run `/ahp perf` in game in AM3.
- **Verification.** `tools/verify.ps1` runs in the milestone's worktree.
  - **The snapshot** moves once, in AM1: the market file's `MV` entry and `views.movers`' empty `export`, both predicted by EX28. Review the diff. It is byte-identical in AM2–AM4.
  - **Bench**: not required. No budgeted path changes, and the market file grows by about 30 KB on the real market. Report that size in AM1 against the 3 MB budget.
  - **Visual**: `python tools/visual.py --update` in AM3 for UI33, with the goldens reviewed against the mockup §1a and §1b. `addon.html` gains the tab in the same commit (a UI change that departs from a mockup updates it).
  - **In game** (AM3, the user): `python tools/deploy.py --restart`, then `/reload`. The user checks the tab, a tooltip on a mover, the login notice, `/ahp movers notice off` and `/ahp perf`.
- **Git.** One worktree per milestone, and never `cd` into it (use `git -C` and absolute paths). One commit per verified milestone on a `ctn-RCP-000-addon-movers-…` branch, with the model's attribution trailer, pushed, with a merge request for the user. Nothing is committed to `main` or merged by the session. Suggested requests: AM1, AM2–AM3, AM4.
- **Security.** No new endpoint or write. The file's rows are a trust boundary for the addon: a malformed row is skipped (FM94), and a phrase id outside the eight is refused, never printed. Item names in chat come from the game's own item info, never from the file.
- **Delegation.** Opus reviews every Sonnet diff before the milestone's commit. Sonnet escalates anything not in its brief. Consult the `wow-adapter` agent before AM3's frame, tooltip and chat code, and again on its diff.

## 3. Milestones

### AM1. The export

| Task | Who · why |
|---|---|
| `engine/movers_view.addon_row` (the row string of SPEC §3.5 The movers, its `gate`) and `stage`'s `export`; RS25 in `tests/ahsync/engine/test_movers_view.py` | Opus · a cross-module contract with byte-identity in the snapshot |
| `export/addon_files.mover_rows` and `market_lua`'s `MV` entry, inside the checksum; `EXPORT_VERSION` 12 in `export/market_lua.py` and `Core/Market.lua`; EX28 | Opus · checksum and version on both sides |
| `Core/Market.lua` `Market.Movers(market)`: the header, the lazy key index, a row's decode; skip a bad row and count it (FM94's decode half) in `tests/addon/Core/Market_spec.lua` | Sonnet · a parser of a documented format, with given rows |
| SPEC §3.5 The movers "planned" → "built AM1" with module names; ARCHITECTURE's Export node and change log | Sonnet · mechanical marks |

- **Leaves pending**: A115–A120, TT53, UI33. FM94 stays pending until AM2 adds the footer count.
- **Verify**: `tools/verify.ps1`. Review the snapshot diff against EX28, and report the real market file's size against the budget.
- **Commit**: `Sudden movers in the addon AM1: export the movers rows (MV, EXPORT_VERSION 12; RS25, EX28)`

### AM2. The view model

| Task | Who · why |
|---|---|
| `UI/MoversView.lua`: the rows at a gate and Kind, the switch and label counts, the states and the footer (missed run included), You hold over the market's characters (P3), the hover lines, the tooltip line's text, and the notice lines with their once-per-day rule | Opus · the rules join the file, the stored holdings and the clock |
| `tests/addon/UI/MoversView_spec.lua`: A115–A119 (their view-model halves), TT53's text, and FM94's footer, with the rows' numbers | Sonnet · scenario tests with given numbers |
| The phrase table: the eight phrase ids → the page's phrase and its one sentence, copied word for word from `docs/mockups/sudden-risers.html`'s "What to do" boxes | Sonnet · copied text, checked by Opus against the mockup |

- **Leaves pending**: A120, UI33. TT53 stays pending until its drawn line is tested in AM3; A115–A119 close when their drawn halves pass in AM3, or here if the view-model test is the whole scenario (Opus decides each and notes it in §1).
- **Verify**: `tools/verify.ps1`. Snapshot byte-identical.
- **Commit**: `Sudden movers in the addon AM2: the view model (A115–A119, FM94)`

### AM3. The tab, the tooltip line and the notice

| Task | Who · why |
|---|---|
| Consult `wow-adapter`: tab and row pooling, the tooltip line through `AdapterTooltip`, `Adapter.Print` with an item link, `Adapter.After` plus a one-shot `PLAYER_REGEN_ENABLED` | Opus · the Forever API is partly unverified |
| `UI/MoversTab.lua` and the wiring in `MainWindow.lua` (the tab after Flip, its label, the bar line, the hover, click and right-click); `/ahp movers` and `/ahp movers notice on/off` | Opus · frame code beside a file near its size limit |
| The tooltip line in `UI/Tooltip.lua` and `UI/TooltipView.lua` after Price history, with TT31's fitting rule; TT53 | Opus · the tooltip's order and width rules |
| The login notice beside `Plan.OnLogin`'s update notice; A119's drawn half and A120 | Opus · login timing and combat |
| UI33 goldens (`tools/visual.py --update`) and `docs/mockups/addon.html` gaining the Movers tab | Sonnet · regenerated goldens and a mockup copy; Opus reviews the goldens |
| In game with the user: P1, P2, `/ahp perf` | the user, with Opus |

- **Leaves pending**: none.
- **Verify**: `tools/verify.ps1` and `python tools/visual.py`, the goldens reviewed against the mockup, then the in-game check. Run `/security-review` on the branch (the file crosses into the addon's chat).
- **Commit**: `Sudden movers in the addon AM3: the Movers tab, tooltip line and login notice (A115–A120, TT53, UI33)`

### AM4. Documents and release

| Task | Who · why |
|---|---|
| SPEC §4.3 Movers, §5, §7 and §8.5 "planned" → "built" with module names; ARCHITECTURE's Addon node and change log; this plan's status | Sonnet · mechanical marks |
| Anything learned in game (P1, P2) written into SPEC, SCENARIOS and LESSONS | Opus · changes meaning |
| A desktop pre-release, **only on the user's go** (an outward-facing release) | Opus, after asking |

- **Verify**: `tools/verify.ps1`. Snapshot byte-identical.
- **Commit**: `Sudden movers in the addon AM4: documents`

## 4. Risks

- **An older addon with a newer AHSync** sees FM35's message until both update (S6). The same release ships both halves.
- **Tab width** at 560 px (P1). Resolved in AM3 by C1: Details and Min chance left the tab row.
- **Notice noise.** If a typical account holds many movers, two lines of 3 names each may feel loud. The off switch exists. Revisit after a week of use.
