-- UI/MoversView.lua: the Movers tab's rows, counts, states and hover, the tooltip's Mover line and the login notice's
-- lines (SPEC §4.3 Movers; A115–A120, TT53, FM94), split from UI/ViewModel.lua for size. It adds to the same
-- AHProfit.ViewModel table; frame code only draws. Every row, its order, change, phrase and gate are AHSync's (the
-- market file's MV, Market.Movers): this file formats copper, counts rows, sums what you hold and compares times.

local AHProfit = AHProfit
local ViewModel = AHProfit.ViewModel

local DAY_MS, HOUR_MS = 86400000, 3600000
ViewModel.MOVER_GATES = { 50, 100, 250, 500 }              -- Min traded a day, gold; a row's gate is its index
ViewModel.MOVER_MISSED_MS = DAY_MS + 2 * HOUR_MS           -- movers_view.MISSED_RUN_MS (D116)
ViewModel.MOVER_PLACES = { "bags", "bank", "mail" }

-- The page's words for each phrase id, and its one-line explanation (the dashboard's What to do header).
local PHRASES = {
  sell = { "sell", "Sell: fading, or close to the new normal." },
  hold = { "hold, don't add", "Hold, don't add: supply is up." },
  buy = { "buy to hoard", "Buy to hoard: held 3 days or more and supply has not followed." },
  stash = { "stash yours", "Stash yours: stop selling your stock cheap." },
  bounce = { "bouncing back", "Bouncing back: the dip is closing." },
  use = { "cheap to use, don't flip", "Cheap to use, don't flip: a commodity; 7 in 10 are still down three days "
          .. "later, so buy it for your own crafting, not to resell." },
  dip = { "buy the dip", "Buy the dip: gear in its first 3 days down; 4 in 5 were at least 6% above this price "
          .. "three days later." },
  low = { "still low", "Still low: gear past its third day; no advice." },
}
local SIDES = {
  up = { name = "Risers", one = "riser", noun = "risers", change = "Rise", extreme = "Peak", word = "over",
         empty = "No item has held a 20% rise for two days. That is the usual state of a quiet market." },
  down = { name = "Fallers", one = "faller", noun = "fallers", change = "Drop", extreme = "Low", word = "under",
           empty = "No steady item has held a 20% drop for two days." },
}
local TAG_LABELS = { Monster = "Mob drops" }
local MONTHS = { "Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec" }
local WEEKDAYS = { "Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat" }
ViewModel.MOVERS_NOT_CARRIED = "This market's data does not carry movers yet. Update AHSync."
-- The Movers tab's header tooltips (SPEC §4.3 Movers); "Mover held" is the help key of its Held column, which
-- the Reservations tab's Held already names.
-- The words are the dashboard page's column tips, shortened to the parts that hold for both directions.
ViewModel.COLUMN_HELP.Before = "The median of the item's daily prices over the 7 days before the move. Frozen when it "
  .. "became a mover."
ViewModel.COLUMN_HELP.Now = "The lowest buyout now; — when nothing is listed."
ViewModel.COLUMN_HELP.Rise = "Yesterday's median against Before."
ViewModel.COLUMN_HELP["Mover held"] = "Full days the price has stayed at least 20% up (a riser) or down (a faller). "
  .. "Marked new at 2 days. After 14 days it is the new normal and leaves the list."
ViewModel.COLUMN_HELP.State = "Rising or falling: yesterday moved 5% or more from the day before. Fading or "
  .. "recovering: back inside ±20%. Holding: neither."
ViewModel.COLUMN_HELP.Traded = "Gold traded a day: sold a day × Before, how much of it changes hands. The list is "
  .. "sorted by it."
ViewModel.COLUMN_HELP["What to do"] = "The dashboard's advice for the move; hover a row for what it means."

--- A UTC day number as the page names it (movers_view.day_text): "Wed Dec 2" or "Nov 25".
---@param day number          floor(ms / 86,400,000)
---@param withWeekday boolean
---@return string
function ViewModel.MoverDay(day, withWeekday)
  local z = day + 719468                                   -- days from 0000-03-01 (the civil calendar's algorithm)
  local era = math.floor(z / 146097)
  local doe = z - era * 146097
  local yoe = math.floor((doe - math.floor(doe / 1460) + math.floor(doe / 36524) - math.floor(doe / 146096)) / 365)
  local doy = doe - (365 * yoe + math.floor(yoe / 4) - math.floor(yoe / 100))
  local mp = math.floor((5 * doy + 2) / 153)
  local dom = doy - math.floor((153 * mp + 2) / 5) + 1
  local text = MONTHS[mp < 10 and mp + 3 or mp - 9] .. " " .. dom
  return withWeekday and (WEEKDAYS[(day + 4) % 7 + 1] .. " " .. text) or text
end

--- Money in its two leading parts, as the dashboard's movers page writes it (movers_view.money2): "29g 39s",
--- "14s 66c", "5c"; the third part is dropped, not rounded, so a price reads the same in both places.
---@param copper number|nil  Integer copper
---@return string            "—" for nil
function ViewModel.MoverMoney(copper)
  if copper == nil then return "—" end
  local gold, silver, cop = math.floor(copper / 10000), math.floor(copper / 100) % 100, copper % 100
  local parts = {}
  if gold > 0 then parts[#parts + 1] = ViewModel.Thousands(gold) .. "g" end
  if silver > 0 or (gold > 0 and cop > 0) then parts[#parts + 1] = silver .. "s" end
  if cop > 0 then parts[#parts + 1] = cop .. "c" end
  if #parts == 0 then return "0c" end
  return parts[1] .. (parts[2] and (" " .. parts[2]) or "")
end

--- Money in a tab cell (SPEC §4.3 Movers): whole gold from 100g up ("202g"), since "202g 50s" does not fit the
--- 52 px Before and Now cells; under 100g as MoverMoney. The hover keeps the exact price.
---@param copper number|nil  Integer copper
---@return string            "—" for nil
function ViewModel.MoverCellMoney(copper)
  if copper ~= nil and copper >= 1000000 then return ViewModel.Thousands(math.floor(copper / 10000)) .. "g" end
  return ViewModel.MoverMoney(copper)
end

--- The index of a Min traded value among the gates.
---@param gold number  50, 100, 250 or 500; anything else is 50
---@return number      1 to 4
function ViewModel.MoverGateIndex(gold)
  for i, g in ipairs(ViewModel.MOVER_GATES) do if g == gold then return i end end
  return 1
end

--- Whether the list's daily analysis was missed: its analysis is over 26 hours old (D116).
---@param movers table   Market.Movers
---@param nowMs number
---@return boolean
function ViewModel.MoverMissed(movers, nowMs)
  return movers.built ~= nil and nowMs - movers.built > ViewModel.MOVER_MISSED_MS
end

--- What your characters on this market hold, per item, for "you hold" and the notice (SPEC §4.3 You hold, A117).
---@param db table               AHProfitDB: inventory (bags, bank, mail) and ownAuctions per character
---@param nowMs number           An auction past its end is left out (A50)
---@param sameMarket function    charId -> boolean (Market.SameMarket)
---@return table                 key -> { total, places = { { name, where, qty } } }: characters by id, places in
---                              the order bags, bank, mail, AH
function ViewModel.MoverHeld(db, nowMs, sameMarket)
  local ids = {}
  for id in pairs(db.inventory or {}) do ids[id] = true end
  for id in pairs(db.ownAuctions or {}) do ids[id] = true end
  local sorted = {}
  for id in pairs(ids) do if sameMarket(id) then sorted[#sorted + 1] = id end end
  table.sort(sorted)
  local out, Inventory = {}, AHProfit.Capture.Inventory
  --- Count units of an item at one character's place, joining a repeat of the place just added.
  ---@param key number
  ---@param name string   The character's name
  ---@param where string  "bags" | "bank" | "mail" | "AH"
  ---@param qty number
  local function Add(key, name, where, qty)
    local h = out[key] or { total = 0, places = {} }
    out[key] = h
    local last = h.places[#h.places]
    if last and last[1] == name and last[2] == where then last[3] = last[3] + qty
    else h.places[#h.places + 1] = { name, where, qty } end
    h.total = h.total + qty
  end
  for _, id in ipairs(sorted) do
    local name, places = id:match("^([^-]+)") or id, (db.inventory or {})[id] or {}
    for _, where in ipairs(ViewModel.MOVER_PLACES) do
      for _, r in ipairs(Inventory.Decode(places[where])) do Add(r.key, name, where, r.qty) end   -- sorted by key
    end
    for _, a in ipairs(AHProfit.Capture.Auctions.Active((db.ownAuctions or {})[id], nowMs)) do
      Add(a.key, name, "AH", a.units)
    end
  end
  return out
end

--- The change as the page writes it, and its colour: past the threshold green (riser) or red (faller), else amber.
---@param row table       Market.DecodeMover
---@param side string     "up" | "down"
---@return string, string "+132%" or "−28%"; "pos" | "neg" | "amber"
function ViewModel.MoverChange(row, side)
  local c = row.change
  local text = (c > 0 and "+" or c < 0 and "−" or "") .. math.abs(c) .. "%"
  local good = side == "up" and c >= 20 or side == "down" and c <= -20
  return text, good and (side == "up" and "pos" or "neg") or "amber"
end

--- One tab row's cells (SPEC §4.3 Columns).
---@param row table      Market.DecodeMover
---@param side string
---@param held table|nil MoverHeld's entry for the item
---@param look table     { name, quality }
---@return table
local function Cells(row, side, held, look)
  local tags = {}
  for _, t in ipairs(row.tags) do tags[#tags + 1] = TAG_LABELS[t] or t end
  local sub = table.concat(tags, " + ")
  sub = (sub ~= "" and sub .. " · " or "") .. (row.commodity and "commodity" or "gear")
  if held then sub = sub .. " · you hold " .. ViewModel.Thousands(held.total) end
  local change, changeColor = ViewModel.MoverChange(row, side)
  return {
    key = row.key, name = look.name, quality = look.quality, new = row.held <= 2, sub = sub, held = held ~= nil, heldEntry = held,
    before = ViewModel.MoverMoney(row.baseline), now = ViewModel.MoverMoney(row.cur), change = change,
    beforeCell = ViewModel.MoverCellMoney(row.baseline), nowCell = ViewModel.MoverCellMoney(row.cur),
    changeColor = changeColor, days = row.held .. " d", state = row.state,
    stateColor = row.state == "rising" and "pos" or row.state == "falling" and "neg" or nil,
    traded = ViewModel.Thousands(row.traded) .. "g", phrase = PHRASES[row.phrase][1], row = row,
  }
end

--- The text for a list that shows no row (SPEC §4.3 States).
---@param side string
---@param gate number    Gate index
---@param kind string    "all" | "c" | "g"
---@param below number   Rows of the side under the gate
---@param over number    Rows over the gate, whatever Kind says
---@return string
local function EmptyText(side, gate, kind, below, over)
  local s = SIDES[side]
  if over > 0 and kind ~= "all" then
    return "No " .. (kind == "c" and "commodity " or "gear ") .. s.one .. " trades "
      .. ViewModel.MOVER_GATES[gate] .. "g a day or more."
  end
  if below > 0 then
    return s.empty .. " " .. below .. " " .. (below == 1 and s.one or s.noun) .. " trade"
      .. (below == 1 and "s" or "") .. " less than " .. ViewModel.MOVER_GATES[gate]
      .. "g a day; lower Min traded to see them."
  end
  return s.empty
end

--- How many rows of a side are at or over a gate.
---@param list table  Market.Movers' side
---@param gate number
---@return number
local function Over(list, gate)
  local n = 0
  for _, row in ipairs(list.rows) do if row.gate >= gate then n = n + 1 end end
  return n
end

--- The Movers tab's label, shown on every tab: both counts at the gate, "Movers 258/46"; plain "Movers" when the
--- file carries none (SPEC §4.3 Movers).
--- No arrows: Forever's GameFontNormalSmall has none (they drew as boxes in game, 2026-12-05; plan P2).
---@param movers table|nil  Market.Movers
---@param gold number       Min traded, gold a day
---@return string
function ViewModel.MoverLabel(movers, gold)
  if not movers or not movers.carried then return "Movers" end
  local gate = ViewModel.MoverGateIndex(gold)
  return "Movers " .. Over(movers.up, gate) .. "/" .. Over(movers.down, gate)
end

--- The Movers tab (SPEC §4.3 Movers; A115, A116, A117, FM94).
---@param movers table|nil  Market.Movers; nil without usable market data
---@param ctx table         { side = "up"|"down", gold (Min traded), kind = "all"|"c"|"g", held (MoverHeld), nowMs,
---                         lookOf = key -> { name, quality } }
---@return table            { label, switch = { up, down }, rows (cells), empty (text or nil), footer, greyed }
function ViewModel.MoverTab(movers, ctx)
  if not movers or not movers.carried then
    return { label = "Movers", switch = { up = "Risers", down = "Fallers" }, rows = {},
             empty = ViewModel.MOVERS_NOT_CARRIED, footer = "", greyed = false }
  end
  local gate, side = ViewModel.MoverGateIndex(ctx.gold), ctx.side
  local up, down = Over(movers.up, gate), Over(movers.down, gate)
  local list, s = movers[side], SIDES[side]
  local rows, heldCount = {}, 0
  for _, row in ipairs(list.rows) do
    if row.gate >= gate and (ctx.kind == "all" or (ctx.kind == "c") == row.commodity) then
      local held = ctx.held[row.key]
      if held then heldCount = heldCount + 1 end
      rows[#rows + 1] = Cells(row, side, held, ctx.lookOf(row.key))
    end
  end
  local over = side == "up" and up or down
  local empty = nil
  if movers.short[side] ~= "" then empty, rows = movers.short[side], {}
  elseif #rows == 0 then empty = EmptyText(side, gate, ctx.kind, #list.rows - over, over) end
  local greyed = ViewModel.MoverMissed(movers, ctx.nowMs)
  local footer
  if greyed then
    footer = "The list is as of " .. ViewModel.MoverDay(movers.through, true)
      .. ": the daily analysis that adds the newer days is overdue."
  else
    footer = "Movers through " .. ViewModel.MoverDay(movers.through, true) .. " · " .. ViewModel.Thousands(over)
      .. " " .. (over == 1 and s.one or s.noun) .. " at " .. ViewModel.MOVER_GATES[gate] .. "g a day or more · "
      .. heldCount .. " you hold"
  end
  if list.bad > 0 then footer = footer .. " · " .. list.bad .. (list.bad == 1 and " row" or " rows") .. " could not be read" end
  return { label = ViewModel.MoverLabel(movers, ctx.gold), switch = { up = "Risers " .. up, down = "Fallers " .. down },
           rows = rows, empty = empty, footer = footer, greyed = greyed }
end

ViewModel.MOVER_KINDS = { "all", "c", "g" }
local KIND_NAMES = { all = "All", c = "Commodities", g = "Gear" }

--- The value after one in a cycle (Kind and Min traded step on each click, as Min chance does).
---@param list table  The values in order
---@param value any   The current value; one not in the list steps to the first
---@return any
function ViewModel.MoverNext(list, value)
  for i, v in ipairs(list) do
    if v == value then return list[i % #list + 1] end
  end
  return list[1]
end

--- The tab's bar: the Risers | Fallers switch with its counts, Kind and Min traded (SPEC §4.3 Movers, A115).
---@param tab table    MoverTab's result
---@param kind string  "all" | "c" | "g"
---@param gold number  Min traded, gold a day
---@return table       { up, down, kind, gate } button texts
function ViewModel.MoverBar(tab, kind, gold)
  return { up = tab.switch.up, down = tab.switch.down, kind = "Kind: " .. KIND_NAMES[kind],
           gate = "Min traded: " .. ViewModel.MOVER_GATES[ViewModel.MoverGateIndex(gold)] .. "g / day" }
end

--- "Amaya bags 4 · Amaya mail 2 · Tessa AH 5".
---@param held table  MoverHeld's entry
---@return string
local function PlacesText(held)
  local parts = {}
  for _, p in ipairs(held.places) do parts[#parts + 1] = p[1] .. " " .. p[2] .. " " .. ViewModel.Thousands(p[3]) end
  return table.concat(parts, " · ")
end

--- A row's hover (SPEC §4.3 Hovering a row; A118): title-and-value lines, before the item's own tooltip.
---@param cells table  A MoverTab row
---@param side string
---@param through number  The list's newest day
---@return table[]     { title, text } lines; the first has only a title, the last only a text
function ViewModel.MoverHover(cells, side, through)
  local row, s = cells.row, SIDES[side]
  local listed = row.units and ViewModel.Thousands(row.units) or "—"
  if row.unitsBefore then listed = listed .. " (was " .. ViewModel.Thousands(row.unitsBefore) .. ")" end
  if row.supplyUp then listed = listed .. " · supply up" end
  local lines = {
    { title = cells.name .. " · " .. s.one },
    { title = s.change, text = cells.change .. " since " .. ViewModel.MoverDay(row.firstDay, false) .. " · held "
      .. row.held .. " d · " .. row.state },
    { text = "Before " .. cells.before .. " · " .. s.extreme .. " " .. ViewModel.MoverMoney(row.extreme)
      .. " · yesterday " .. ViewModel.MoverMoney(row.level) },
    { title = "Listed", text = listed },
    { title = "Sold/day", text = ViewModel.Thousands(row.sold) .. " · traded " .. cells.traded },
  }
  local held = cells.heldEntry
  if held then lines[#lines + 1] = { title = "You hold", text = ViewModel.Thousands(held.total) .. " · " .. PlacesText(held) } end
  lines[#lines + 1] = { title = "What to do", text = cells.phrase }
  lines[#lines + 1] = { text = PHRASES[row.phrase][2] }
  return lines
end

--- The tooltip's Mover lines for an item (SPEC §4.3 The tooltip line; TT53).
---@param of table|nil    Market.MoverOf: { up, down }
---@param movers table    Market.Movers (for the missed run)
---@param nowMs number
---@return table[]        Riser first: { title, change, color, text (after the change), new, greyed, lead (text up to
---                       What to do), phrase, asOf ("" or " (as of Wed Dec 2)") }; empty for neither
function ViewModel.MoverTooltipLines(of, movers, nowMs)
  local out = {}
  if not of or not movers or not movers.carried then return out end
  local missed = ViewModel.MoverMissed(movers, nowMs)
  local asOf = missed and (" (as of " .. ViewModel.MoverDay(movers.through, true) .. ")") or ""
  for _, side in ipairs({ "up", "down" }) do
    local row = of[side]
    if row then
      local change, color = ViewModel.MoverChange(row, side)
      local lead = SIDES[side].word .. " " .. ViewModel.MoverMoney(row.baseline) .. " · "
        .. (row.held <= 2 and "new" or ("held " .. row.held .. " d"))
      local phrase = PHRASES[row.phrase][1]
      out[#out + 1] = { title = SIDES[side].one == "riser" and "Riser" or "Faller", change = change, color = color,
                        text = lead .. " · " .. phrase .. asOf, new = row.held <= 2, greyed = missed, lead = lead,
                        phrase = phrase, asOf = asOf }
    end
  end
  return out
end

--- The tooltip's Mover lines as TooltipView lines (SPEC §4.3 The tooltip line; TT53): a title in the price colour
--- with its value after it, the change green or red and "new" amber; greyed on a missed run. What to do goes on an
--- indented value-only line under it when the line would pass the block's 320 px (TT31).
---@param of table|nil    Market.MoverOf
---@param movers table|nil Market.Movers
---@param nowMs number
---@return table[]        TooltipView lines, riser first; empty for neither
function ViewModel.MoverTooltipBlock(of, movers, nowMs)
  local TV, out = AHProfit.TooltipView, {}
  for _, m in ipairs(ViewModel.MoverTooltipLines(of, movers, nowMs)) do
    local spans = {}
    if not m.greyed then
      spans[1] = { m.change, m.color }
      if m.new then spans[2] = { "new", "amber" } end
    end
    local line = { label = m.title, value = m.change .. " " .. m.text, spans = spans, joined = true, section = "price",
                   muted = m.greyed, labelMuted = m.greyed }
    out[#out + 1] = line
    if TV.LineWidth(line) > TV.WIDTH then
      line.value = m.change .. " " .. m.lead
      out[#out + 1] = { label = "", value = m.phrase .. m.asOf, spans = {}, indent = true, muted = m.greyed }
    end
  end
  return out
end

--- One notice line's items: up to 3 in the file's order, then "and N more".
---@param items table[]   { link, change, phrase }
---@return string
local function NoticeItems(items)
  local parts = {}
  for i = 1, math.min(3, #items) do
    local it = items[i]
    parts[#parts + 1] = it.link .. " " .. it.change .. " (" .. it.phrase .. ")"
  end
  local text = table.concat(parts, ", ")
  if #items > 3 then text = text .. " and " .. (#items - 3) .. " more" end
  return text
end

--- The login notice (SPEC §4.3 The login notice; A119, A120).
---@param movers table|nil  Market.Movers
---@param ctx table         { held (MoverHeld), nowMs, noticed (the last through announced, or nil), enabled,
---                         linkOf = key -> the item's chat link or name }
---@return string[], number|nil  the lines to print (without the "AHProfit:" prefix), and the new noticed value
function ViewModel.MoverNotice(movers, ctx)
  if not movers or not movers.carried or not movers.through then return {}, ctx.noticed end
  if ViewModel.MoverMissed(movers, ctx.nowMs) then return {}, ctx.noticed end
  if ctx.noticed and movers.through <= ctx.noticed then return {}, ctx.noticed end
  if not ctx.enabled then return {}, movers.through end
  local lines = {}
  for _, side in ipairs({ "up", "down" }) do
    local items = {}
    for _, row in ipairs(movers[side].rows) do
      if ctx.held[row.key] then
        items[#items + 1] = { link = ctx.linkOf(row.key), change = (ViewModel.MoverChange(row, side)),
                              phrase = PHRASES[row.phrase][1] }
      end
    end
    if #items > 0 then
      lines[#lines + 1] = #items .. (#items == 1 and " item you hold is " or " items you hold are ")
        .. (side == "up" and "rising: " or "falling: ") .. NoticeItems(items) .. "."
    end
  end
  if #lines > 0 then lines[#lines] = lines[#lines] .. " Type /ahp movers to see them." end
  return lines, movers.through
end
