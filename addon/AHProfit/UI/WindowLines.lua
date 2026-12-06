-- UI/WindowLines.lua: what each tab of the /ahp window shows, gathered from the addon files, the live state and the
-- addon's own options into view-model lines (SPEC §4.3), split from UI/MainWindow.lua for size. MainWindow only draws
-- these lines. The Portfolio tab shows the live reselection (UI/PortfolioView.lua) when the plan has a portfolio
-- snapshot for this market; without one it shows the plan's actions due now and the addon's own options, as Today did
-- (the mockup's States: "own options only"), so the tab is never blank.

local AHProfit = AHProfit
local Adapter = AHProfit.Adapter
local DB = AHProfit.DB
local Market = AHProfit.Market
local Plan = AHProfit.Plan
local VM = AHProfit.ViewModel
local Options = AHProfit.Options
local Live = AHProfit.Live
local Reserves = AHProfit.Reserves
local Inventory = AHProfit.Capture.Inventory

local WindowLines = {}
AHProfit.WindowLines = WindowLines

WindowLines.missingName = false     -- a name asked for isn't in the client's item cache yet (MainWindow redraws)
WindowLines.NAME_TRIES = 3          -- redraws an unnamed item may cause before the window stops waiting for it (A121)

local seenNames = {}   -- item key -> { name, quality } the client gave this session, kept when its cache drops them
local nameTries = {}   -- base item id -> redraws its arrival caused this session
local waitingFor = {}  -- base item id -> true: unnamed in the last compute, a redraw is due when it arrives
local arrived = {}     -- base item id -> true: arrived since the last compute (one redraw however often it fires)

--- Start a compute's name bookkeeping: nothing is missing or awaited until LookOf finds it (A121).
--- Side effects: clears missingName and the awaited and arrived sets.
function WindowLines.BeginNames()
  WindowLines.missingName, waitingFor, arrived = false, {}, {}
end

--- GET_ITEM_INFO_RECEIVED for an item: whether the window should redraw for it (SPEC §5.1 Bounded name fetches, A121).
--- Only an item the last compute was waiting for counts, once until the next compute; the server saying it has no
--- such item (success false) gives up on it at once. Side effects: counts the item's tries.
---@param itemId number|nil      The item id the event names
---@param success boolean|nil    false when the server has no such item
---@return boolean               true when a redraw is due
function WindowLines.NameArrived(itemId, success)
  if not (itemId and waitingFor[itemId]) or arrived[itemId] then return false end
  arrived[itemId] = true
  nameTries[itemId] = success == false and WindowLines.NAME_TRIES or (nameTries[itemId] or 0) + 1
  return success ~= false
end

--- An item's price now: the cheapest ask of a scan newer than the market file, else the file's (A126).
---@param key number
---@return number|nil  Copper each; nil when not listed or unknown
function WindowLines.NowPrice(key)
  local _, newest = Market.Times()
  local levels = Live.Item(key, newest)
  if levels then return levels[1] and levels[1].price or nil end
  local item = Market.Item(key)
  return item and item.cur
end

--- An item's look for the view model: saved name, cache name (or one seen this session), market activity and its
--- price now (look.now, WindowLines.NowPrice: what a timed buy compares with its target, A127).
--- Side effects: marks the item awaited (missingName) while it is unnamed and has tries left (A121).
---@param key number
---@return table
function WindowLines.LookOf(key)
  local saved = (DB.Get() or {}).itemNames
  local base = VM.BaseItemId(key)
  -- Asking for an uncached item makes the client fetch it; GET_ITEM_INFO_RECEIVED then redraws.
  -- UNVERIFIED: Forever fires GET_ITEM_INFO_RECEIVED when a requested item arrives, as Classic does.
  local name, quality, sellPrice = Adapter.ItemInfo(base)
  if name then
    seenNames[key] = { name, quality }
  elseif seenNames[key] then
    name, quality = seenNames[key][1], seenNames[key][2]
  elseif not (saved and saved[key]) and (nameTries[base] or 0) < WindowLines.NAME_TRIES then
    WindowLines.missingName, waitingFor[base] = true, true
  end
  local look = VM.Look(key, Market.Item(key), saved and saved[key], name, quality, sellPrice)
  look.now = WindowLines.NowPrice(key)
  return look
end
local LookOf = WindowLines.LookOf

--- What a merchant pays for one of an item, from the item cache.
---@param key number
---@return number|nil
local function VendorOf(key)
  return select(3, Adapter.ItemInfo(VM.BaseItemId(key)))
end

--- An item's live listings from a scan newer than the market data, or nil (SPEC §4.0).
---@param key number
---@return table[]|nil
local function LevelsOf(key)
  local _, newest = Market.Times()
  return Live.Item(key, newest)
end

--- An item's market data, re-priced from live listings when a newer scan has them (A19).
---@param key number
---@return table|nil
local function LiveItem(key)
  local item, levels = Market.Item(key), LevelsOf(key)
  if not item or not levels then return item end
  return Options.Reprice(item, levels, Market.Curve(key), VendorOf(key) or 0, Adapter.NowMs())
end

--- An item's market data, re-priced from a newer scan's listings (LiveItem), for a hover (A110).
---@param key number  Item key
---@return table|nil
function WindowLines.LiveItem(key)
  return LiveItem(key)
end

--- The live scan's book the kept results were worked out from: false when no scan is newer than the market file.
---@return table|boolean
local function CurrentBook()
  local _, newest = Market.Times()
  local last = Live.Book(newest)
  return last and last.book or false
end

-- Results kept until a full scan finishes, a reserve or rule changes, or (crafts) the character or its recipes change
-- (A105): the own crafts cost about 5 s at the AH on 2026-11-20 and the Disenchant tab 0.1-0.9 s, and a bag, gold or
-- item-name change rebuilt them on every redraw. Callers only read them.
local keptCrafts = {}       -- { charId, book, rules, count, crafts, reserved, atMs (when worked out, UTC ms) }
local keptDisenchant = {}   -- { book, targets }

--- The own crafts of CharacterActions, kept (A105).
---@param charId string
---@param recipes table[]  The recipes the plan doesn't craft
---@param units table      key -> units the crafts may use
---@param ctx table        Options.Crafts' context
---@return table[], table  Options.Crafts' actions and reserved units
local function KeptCrafts(charId, recipes, units, ctx)
  local k, book, rules = keptCrafts, CurrentBook(), AHProfit.RowMenu.Version()
  if k.charId ~= charId or k.book ~= book or k.rules ~= rules or k.count ~= #recipes then
    local crafts, reserved = Options.Crafts(recipes, units, ctx)
    keptCrafts = { charId = charId, book = book, rules = rules, count = #recipes, crafts = crafts, reserved = reserved,
                   atMs = Adapter.NowMs() }
  end
  return keptCrafts.crafts, keptCrafts.reserved
end

--- When the kept own crafts were worked out: the window's "plan 14:32" (A106).
---@return number|nil  UTC ms; nil before the first time, or after Forget
function WindowLines.PlanAtMs()
  return keptCrafts.atMs
end

--- Forget the kept crafts and disenchant targets, so the next lines work them out again (Refresh, A106).
function WindowLines.Forget()
  keptCrafts, keptDisenchant = {}, {}
end

--- What this character has up on the AH, by item, from its last own-auctions snapshot (A42).
---@param charId string
---@param nowMs number
---@return table  key -> { units, endsAt }
local function Listed(charId, nowMs)
  return AHProfit.Capture.Auctions.Listed(((DB.Get() or {}).ownAuctions or {})[charId], nowMs)
end

--- Everything this character holds unbound, every place together (A49).
---@param charId string
---@return table  key -> units in bags, bank and mail
local function HeldEverywhere(charId)
  local inventory, units = ((DB.Get() or {}).inventory or {})[charId] or {}, {}
  for _, where in ipairs(VM.PLACES) do
    for key, qty in pairs(Options.Units(Inventory.Decode(inventory[where]))) do units[key] = (units[key] or 0) + qty end
  end
  return units
end

--- This character's actions: AHSync's plan, without buys a live scan shows gone (A2), plus the
--- addon's own options where the plan is silent (SPEC §4.0): crafts first, then the rest of what
--- you carry, so a mat is never both crafted and sold (A20).
---@param charId string
---@param nowMs number
---@return table[], number  Actions, and the buys dropped as gone
local function CharacterActions(charId, nowMs)
  local db = DB.Get() or {}
  local reserves = Reserves.Get(db, charId)
  local held = Options.Units(Inventory.Decode(((db.inventory or {})[charId] or {}).bags))
  local actions, gone = Options.WithoutGoneBuys(Plan.CharacterActions(charId), LevelsOf)
  actions = Reserves.Trim(actions, reserves, HeldEverywhere(charId))   -- never more than you hold and don't keep (A25, A49)
  local planned, crafted, recipes = {}, {}, {}
  for _, a in ipairs(actions) do
    planned[a.key] = true
    if a.kind == "craft" then crafted[a.key] = true end
  end
  for _, r in ipairs(Options.KnownRecipes(db, charId, nowMs)) do   -- a cooldown not ready: left out (CD42)
    if not crafted[r.product] then recipes[#recipes + 1] = r end
  end
  local units = Reserves.Apply(held, reserves)
  local ctx = { itemOf = LiveItem, levelsOf = LevelsOf, vendorOf = VendorOf, vendorBuyOf = Market.VendorPrice,
                listed = Listed(charId, nowMs), nowMs = nowMs, charId = charId, planned = planned,
                budget = AHProfit.Adapt.Cap() }      -- the live cap (A64)
  local crafts, reserved = KeptCrafts(charId, recipes, units, ctx)
  ctx.reserved = reserved
  for _, a in ipairs(crafts) do actions[#actions + 1] = a end
  for _, a in ipairs(Options.Sell(units, ctx)) do actions[#actions + 1] = a end
  return actions, gone
end

--- The actions plus the mail other characters' plans send to this one, flagged incoming: a line under the craft
--- that waits for it, never a row of this character's (C22, A74).
---@param actions table[]  This character's actions; the mail is appended
---@param charId string
---@return table[]         The same list
local function WithIncoming(actions, charId)
  for _, m in ipairs(Plan.IncomingMail(charId)) do
    m.incoming = true
    actions[#actions + 1] = m
  end
  return actions
end

--- This character's Today rows (the plan's actions due now and the addon's own options), for the AH panel's Post
--- list and the Portfolio tab without a snapshot, with the Min chance filter.
---@param charId string
---@param minChance number  Percent
---@return table[]  ViewModel.Today rows
function WindowLines.TodayRows(charId, minChance)
  return WindowLines.Today(charId, minChance).rows
end

--- The same Today list with its count and expected total, for the minimap tooltip (UI20).
---@param charId string
---@param minChance number  Percent
---@return table            ViewModel.Today's result: { rows, hidden, total (signed money text), count }
function WindowLines.Today(charId, minChance)
  local nowMs = Adapter.NowMs()
  local gold = VM.TotalGold((DB.Get() or {}).characters)
  return VM.Today(CharacterActions(charId, nowMs), nowMs, Adapter.LocalOffsetMs(nowMs), minChance, LookOf, gold)
end

--- The minimap hover's Now and Later numbers (A112): the Portfolio tab's Do next list for the logged-in character, cut
--- as the window cuts it, at the window's Min chance.
---@param minChance number  Percent
---@return table            Summary's { count, total, later }
function WindowLines.NowLater(minChance)
  local nowMs = Adapter.NowMs()
  local gold = VM.TotalGold((DB.Get() or {}).characters)
  return WindowLines.Lines("portfolio", nowMs, gold, minChance, nil, false).summary
end

--- Everything this character holds, place by place (bags, bank, mail).
---@param charId string
---@param nowMs number|nil  With it, your active auctions too, as where "AH" (A50)
---@return table[]  { where, key, qty, bound, price, endsAt }
local function Holdings(charId, nowMs)
  local db = DB.Get() or {}
  local inventory, out = (db.inventory or {})[charId] or {}, {}
  for _, where in ipairs(VM.PLACES) do
    for _, row in ipairs(Inventory.Decode(inventory[where])) do
      out[#out + 1] = { where = where, key = row.key, qty = row.qty, bound = row.bound }
    end
  end
  if nowMs then
    for _, a in ipairs(AHProfit.Capture.Auctions.Active((db.ownAuctions or {})[charId], nowMs)) do
      out[#out + 1] = { where = "AH", key = a.key, qty = a.units, bound = false, price = a.price, endsAt = a.endsAt }
    end
  end
  return out
end

--- Whether the addon may suggest its own flip of an item: no planned flip of it, and no rule or flag against it (A59).
---@param planned table  key -> true for items AHSync's plan flips
---@return function      key -> true to skip
local function FlipSkip(planned)
  local rules = (DB.Get() or {}).rules or {}
  return function(key)
    local inGame = type(rules[key]) == "table" and rules[key].rule or nil
    local rule = inGame or Plan.Rule(key)
    local record = Plan.Record(key)
    return planned[key] or rule == "no_buy" or rule == "ignore" or (record ~= nil and record.notSelling)
  end
end

--- The Flip tab: AHSync's flips, then the addon's own one-stack ideas for the rest (A28, A59).
---@param charId string
---@param nowMs number
---@param offset number  Local time minus UTC, ms
---@param gold number    All your gold, copper
---@return table  { lines, footer, empty }
local function FlipLines(charId, nowMs, offset, gold)
  local planned = Plan.CharacterActions(charId)
  local live = {}
  for _, a in ipairs(Options.WithoutGoneBuys(planned, LevelsOf)) do live[a.id] = true end
  local rows, gone = {}, {}
  for _, r in ipairs(VM.FlipRows(planned, LookOf, LevelsOf, gold, offset, nowMs)) do
    if live[r.id] then rows[#rows + 1] = r else gone[#gone + 1] = VM.GoneFlip(r) end   -- listed, greyed (A66)
  end
  local footer = VM.FlipFooter(rows, VM.FlipRows(planned, LookOf, LevelsOf, gold, offset, nowMs))
  for _, r in ipairs(gone) do rows[#rows + 1] = r end
  local flipped = {}
  for _, a in ipairs(planned) do if a.kind == "buy" then flipped[a.key] = true end end
  local _, newest = Market.Times()
  local own = VM.OwnFlipRows(Market.FlipOffers(), { itemOf = LiveItem, levelsOf = LevelsOf, lookOf = LookOf,
    skip = FlipSkip(flipped), nowMs = nowMs, offsetMs = offset, totalGold = gold, curveOf = Market.Curve,
    vendorOf = VendorOf })
  for _, row in ipairs(own) do rows[#rows + 1] = row end
  if #own > 0 then footer = footer .. " · " .. #own .. (#own == 1 and " own idea" or " own ideas") .. " (one stack each)" end
  return { lines = VM.WithNotes(rows), footer = footer,
           empty = "No flips right now: none in AHSync's plan, and no market offer under its buy price." }
end

--- The Cooldowns tab (SPEC §3.4F.8): the chosen character's catalog rows from what the addon stored, the money from
--- AHSync's export, the character row, the bar and, in your own view, who else is ready.
---@param loggedIn string  Your character's id
---@param shown string     The character clicked (your own by default)
---@param nowMs number
---@param offset number    Local time minus UTC, ms
---@return table           { lines, footer, empty, cooldowns = { characters, shown, bar } }
function WindowLines.CooldownLines(loggedIn, shown, nowMs, offset)
  local db, Cooldowns = DB.Get() or {}, AHProfit.Capture.Cooldowns
  local characters = VM.CooldownCharacters(db, loggedIn, Cooldowns.Catalog(), Cooldowns.Spells())
  local generatedAt = Market.Times()
  local clock = generatedAt and select(2, VM.Clock(generatedAt, offset)) or nil
  local ctx = { live = shown == loggedIn, nowMs = nowMs, offsetMs = offset, fileMs = generatedAt, exportClock = clock,
                lookOf = LookOf, nameOf = function(key) return LookOf(key).name end, itemOf = Market.Item,
                moneyOf = Market.Cooldown }
  local bar, none = VM.CooldownBar(db, shown, ctx)
  local lines = none and {} or VM.CooldownRows(db, shown, ctx)
  for _, line in ipairs(lines) do line.height = AHProfit.CooldownsTab.ROW_H end
  local footer = {}
  footer[#footer + 1] = VM.CooldownVersionLine(AHProfit.Data.COOLDOWNS_VERSION, Market.CooldownVersion())   -- CD29
  if ctx.live then footer[#footer + 1] = VM.CooldownFooter(db, characters, ctx) end                       -- CD14
  return { lines = lines, footer = table.concat(footer, " · "), empty = none and "" or "No cooldown recipes.",
           cooldowns = { characters = characters, shown = shown, bar = bar } }
end

--- What the Craft tab says when no row shows (A95): no recipes yet; none pays; or none pays at the default chance
--- because the products' sales rates are unknown, so the verdict rests on a placeholder, not a measurement.
---@param recipes table[]   Known recipes ({ product, ... })
---@param itemOf function   key -> market item or nil
---@return string
function WindowLines.CraftEmptyText(recipes, itemOf)
  if #recipes == 0 then return "No recipes seen on this character yet. Open each profession window once." end
  for _, r in ipairs(recipes) do
    local item = itemOf(r.product)
    if item and item.volumeUnknown then
      return "None of your recipes pays at a " .. VM.RoundHalfUp((item.chance or 0) * 100)
        .. "% chance to sell: sales rates aren't known yet for this market."
    end
  end
  return "None of your recipes pays right now."
end

--- The Craft tab: AHSync's planned crafts, then the addon's own options for the other known recipes (A27, A63).
---@param charId string
---@param nowMs number
---@param offset number
---@param gold number
---@return table  { lines, footer, empty }
local function CraftLines(charId, nowMs, offset, gold)
  local db = DB.Get() or {}
  local recipes = Options.KnownRecipes(db, charId, nowMs)                 -- CD42
  local units = Reserves.Apply(Options.Units(Inventory.Decode(((db.inventory or {})[charId] or {}).bags)),
                               Reserves.Get(db, charId))
  local actions = CharacterActions(charId, nowMs)        -- what a made product is for (A37)
  local plannedRows = VM.PlannedCraftRows(Plan.CharacterActions(charId), LookOf, gold, nowMs, offset)   -- A63
  local plannedKeys, own = {}, {}
  for _, row in ipairs(plannedRows) do plannedKeys[row.key] = true end
  for _, r in ipairs(recipes) do if not plannedKeys[r.product] then own[#own + 1] = r end end
  local ctx = { itemOf = LiveItem, levelsOf = LevelsOf, vendorOf = VendorOf, vendorBuyOf = Market.VendorPrice,
                listed = Listed(charId, nowMs), nowMs = nowMs, budget = AHProfit.Adapt.Cap() }   -- the live cap (A64)
  local rows = VM.CraftRows(Options.CraftOptions(own, units, ctx), LookOf, gold, actions, nowMs, offset)
  for i = #plannedRows, 1, -1 do table.insert(rows, 1, plannedRows[i]) end
  local empty = WindowLines.CraftEmptyText(recipes, Market.Item)
  return { lines = VM.WithNotes(rows), footer = VM.CraftFooter(rows, #recipes), empty = empty }
end

--- Today's Needs a decision section: items AHSync flagged not selling you haven't decided on in game (A52, A53).
---@return table[]  ViewModel.Decisions' lines
local function Decisions()
  local decided = {}
  for key, r in pairs((DB.Get() or {}).rules or {}) do
    if type(r) == "table" and r.rule ~= "none" then decided[key] = true end
  end
  return VM.Decisions(Plan.NotSelling(), Plan.Record, LookOf, decided)
end

--- The minimap hover's numbers from a Do next list (A112): exactly the window's Now and Later headings
--- (DoNext.GroupHeader: every row of the group, the cut and the Min-chance-hidden ones included), so the two never
--- disagree (the user, 2026-12-01: "make sure the hover over the minimap matches the data").
---@param list table  DoNext.Build's
---@return table      { count, total (signed money text), later = { count, total } or nil when Later is empty }
local function Summary(list)
  local now, later = list.now, list.later
  return { count = #now.rows, total = VM.SignedMoney(now.total),
           later = #later.rows > 0 and { count = #later.rows, total = VM.SignedMoney(later.total) } or nil }
end

--- The Portfolio tab without a portfolio snapshot (A111): the Do next list's Now group only, from the plan's actions
--- due now and the addon's own options (A15, A71-A74), with its bottom line's decisions (A52).
---@param charId string
---@param nowMs number
---@param offset number
---@param gold number
---@param minChance number
---@param details boolean
---@return table  { lines, footer, empty, top, right, doNext = true, own = true, decide }
local function OwnLines(charId, nowMs, offset, gold, minChance, details)
  local actions, gone = CharacterActions(charId, nowMs)
  actions = WithIncoming(actions, charId)                          -- A74
  local today = VM.Today(actions, nowMs, offset, 0, LookOf, gold)  -- the list applies Min chance (DN10)
  local decisions = {}
  for _, d in ipairs(Decisions()) do if not d.header then decisions[#decisions + 1] = d end end
  local view = AHProfit.PortfolioView.OwnBuild(today, { nowMs = nowMs, offsetMs = offset, charId = charId,
    details = details, minChance = minChance, decisions = decisions, noPlan = Plan.Portfolio() == nil and
    #Plan.AllActions() == 0 })
  local itemW, whenW, noteW = AHProfit.DoNextTab.Widths(AHProfit.MainWindow.WIDTH - 20 - 14)
  local lines = AHProfit.DoNextLines.Lines(view, { details = details, itemWidth = itemW, whenWidth = whenW,
    noteWidth = noteW, lookOf = LookOf, nowMs = nowMs, offsetMs = offset })
  local goneText = (gone or 0) > 0 and (" · " .. gone .. " gone") or ""            -- a live scan's gone buys (A2)
  return { lines = lines, footer = VM.Provisional(Plan.Provisional(charId)) .. AHProfit.DoNextLines.Footer(view, minChance)
             .. goneText,
           empty = "", top = view.header, right = view.right or "Today = the Now group", doNext = true, own = true,
           decide = decisions[1], summary = Summary(view.list) }
end

--- The Portfolio tab with a snapshot: this character's Do next list from the live reselection (SPEC §3.4D.11, §4.3;
--- A107-A110, UI32): funded rows, this character's mail steps and its positions that can act now, ranked by
--- UI/DoNext.lua; the header, the bottom line and, with Details, the capital line and the positions.
---@param charId string
---@param nowMs number
---@param offset number
---@param minChance number  Percent
---@param details boolean
---@return table  { lines, footer, empty, top, right, doNext = true, decide (the first item not selling), problem }
local function PortfolioLines(charId, nowMs, offset, minChance, details)
  local Adapt, PV = AHProfit.Adapt, AHProfit.PortfolioView
  local snapshot = Adapt.Snapshot()
  local dataMs = Market.DataMs()        -- the snapshot's age, as the badge (UI26)
  local mails = {}
  for _, a in ipairs(Plan.CharacterActions(charId)) do if a.kind == "mail" and a.to then mails[#mails + 1] = a end end
  local decisions = {}
  for _, d in ipairs(Decisions()) do if not d.header then decisions[#decisions + 1] = d end end
  local itemW, whenW, noteW = AHProfit.DoNextTab.Widths(AHProfit.MainWindow.WIDTH - 20 - 14)
  local ctx = { nowMs = nowMs, offsetMs = offset, lookOf = LookOf, itemOf = Market.Item, levelsOf = LevelsOf,
                liveGold = Adapter.Money(), charId = charId, skills = ((DB.Get() or {}).professions or {})[charId],
                dataStale = dataMs ~= nil and nowMs - dataMs > VM.STALE_MS, mails = mails, allActions = Plan.AllActions(),
                incoming = Plan.IncomingMail(charId), decisions = decisions, minChance = minChance, details = details,
                timed = VM.TimedCrafts(Plan.CharacterActions(charId), LookOf) }          -- waiting mats (A126)
  local view = PV.Build(Adapt.Current(), snapshot, Plan.LivePositions(charId), ctx)   -- local positions too (A81)
  local lines = AHProfit.DoNextLines.Lines(view, { details = details, itemWidth = itemW, whenWidth = whenW,
    noteWidth = noteW, lookOf = LookOf, nowMs = nowMs, offsetMs = offset })
  return { lines = lines, footer = VM.Provisional(Plan.Provisional(charId)) .. AHProfit.DoNextLines.Footer(view, minChance),
           empty = "", top = view.header, right = "Today = the Now group", doNext = true, decide = decisions[1],
           problem = Adapt.Problem(), summary = Summary(view.list) }
end

--- The lines the current tab shows, its footer and its empty-state text.
---@param tab string        The tab's key
---@param nowMs number
---@param gold number       All your gold, copper
---@param minChance number  Percent
---@param cdChar string|nil  The Cooldowns tab's character (nil: you)
---@param details boolean|nil The Portfolio tab's Details toggle (D.11)
---@return table            { lines, footer, empty, top (Portfolio's header or nil), right (the footer's right side
---                         or nil), own (the Portfolio tab without a snapshot), doNext (the Do next list) }
function WindowLines.Lines(tab, nowMs, gold, minChance, cdChar, details)
  local offset = Adapter.LocalOffsetMs(nowMs)
  local info = Adapter.PlayerInfo()
  local charId = info.name .. "-" .. info.realm
  if tab == "disenchant" then
    local best = Options.BestSkill(DB.Get() or {}, "Enchanting")
    local book = CurrentBook()
    if keptDisenchant.book ~= book or not keptDisenchant.targets then              -- A105
      keptDisenchant = { book = book,
                         targets = Options.Disenchant(Market.Disenchantable(), { itemOf = LiveItem, levelsOf = LevelsOf }) }
    end
    local targets = keptDisenchant.targets
    local rows = VM.DisenchantRows(targets, LookOf, best)
    return { lines = VM.WithNotes(rows), footer = VM.DisenchantFooter(rows, best),
             empty = "Nothing on the AH pays to disenchant right now." }
  end
  if tab == "craft" then return CraftLines(charId, nowMs, offset, gold) end
  if tab == "cooldowns" then return WindowLines.CooldownLines(charId, cdChar or charId, nowMs, offset) end
  if tab == "flip" then return FlipLines(charId, nowMs, offset, gold) end
  if tab == "movers" then return AHProfit.MoversTab.Lines(nowMs, LookOf) end         -- SPEC §4.3 Movers
  if tab == "reservations" then
    local rows = VM.Reservations(Reserves.Get(DB.Get() or {}, charId), Holdings(charId), LookOf)
    return { lines = rows, footer = VM.ReservationsFooter(rows),
             empty = "Nothing kept for yourself. Right-click an item on any tab and pick Keep." }
  end
  if tab == "inventory" then
    local actions = CharacterActions(charId, nowMs)
    local rows = VM.Inventory(Holdings(charId, nowMs), actions, LookOf, LiveItem, offset, Reserves.Get(DB.Get() or {}, charId),
                              nowMs)
    return { lines = VM.WithNotes(rows), footer = VM.InventoryFooter(rows), empty = "Nothing in your bags, bank or mail yet." }
  end
  if AHProfit.Adapt.Snapshot() then return PortfolioLines(charId, nowMs, offset, minChance, details) end
  return OwnLines(charId, nowMs, offset, gold, minChance, details)
end
