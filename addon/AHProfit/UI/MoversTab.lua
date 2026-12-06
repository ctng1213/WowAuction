-- UI/MoversTab.lua: the Movers tab (SPEC §4.3 Movers; A115-A120, UI33), split from UI/MainWindow.lua for size: the
-- bar above the list (Risers | Fallers, Kind, Min traded), each pooled row's sub-line, the row's hover, the
-- /ahp movers commands and the login notice. Frame code only: every text, count, colour flag and state comes from
-- UI/MoversView.lua. Frames are built once with the window (SPEC §5.1 lazy frames); a render only re-labels them.

local AHProfit = AHProfit
local Adapter = AHProfit.Adapter
local DB = AHProfit.DB
local Market = AHProfit.Market
local Events = AHProfit.Events
local VM = AHProfit.ViewModel

local MoversTab = {}
AHProfit.MoversTab = MoversTab

MoversTab.TOP = 60                    -- where the header strip sits on the other tabs
MoversTab.BAR_H = 20
MoversTab.SHIFT = 24                  -- the bar and its gap: how far the header strip and the list move down, px
MoversTab.ROW_H = 30                  -- a row and its sub-line
MoversTab.NOTICE_DELAY_S = 5          -- the login notice waits this long after login (SPEC §4.3 The login notice)
-- The bar's buttons: { key, width px, anchored from the right }.
MoversTab.BUTTONS = { { "up", 84 }, { "down", 84 }, { "gate", 150, true }, { "kind", 124, true } }
-- The Min chance box's arrow: the chat frame's scroll-down icon, which every client has (WoW's fonts lack ▾).
local ARROW = " |TInterface\\ChatFrame\\UI-ChatIcon-ScrollDown-Up:14:14|t"
local NEW_BADGE = " |cffffaf2dnew|r"  -- the mockup's amber "new" (COLORS.amber)
local HOVER_RGB = { title = { 0.56, 0.83, 1 }, value = { 1, 1, 1 }, muted = { 0.56, 0.54, 0.49 } }

local view = { side = "up", kind = "all" }   -- Kind is not saved: All again at each /reload (S1)
local through = nil                          -- the shown list's newest day, for the hover's "since" (A118)

--- The account's movers settings as saved, or a fresh table that is not stored.
---@return table  AHProfitDB.movers: { gate (gold), notice (false when off), noticed (UTC day) }
local function Settings()
  local db = DB.Get()
  return db and type(db.movers) == "table" and db.movers or {}
end

--- The account's movers settings, created when missing.
---@return table|nil  AHProfitDB.movers; nil while the database is unusable
local function Writable()
  local db = DB.Get()
  if not db then return nil end
  if type(db.movers) ~= "table" then db.movers = {} end
  return db.movers
end

--- The tab's Min traded, gold a day (50 by default; SPEC §4.3 Movers).
---@return number
function MoversTab.Gate()
  return VM.MOVER_GATES[VM.MoverGateIndex(Settings().gate)]
end

--- The tab button's label, at the saved gate, whatever tab is open.
---@return string
function MoversTab.Label()
  return VM.MoverLabel(Market.Movers(), MoversTab.Gate())
end

--- The tab's lines for the window (WindowLines.Lines' shape).
---@param nowMs number
---@param lookOf function  key -> { name, quality } (WindowLines.LookOf)
---@return table           { lines, footer, empty, movers = MoverBar's texts plus side }
function MoversTab.Lines(nowMs, lookOf)
  local movers = Market.Movers()
  local held = VM.MoverHeld(DB.Get() or {}, nowMs, Market.SameMarket)
  local gold = MoversTab.Gate()
  local tab = VM.MoverTab(movers, { side = view.side, gold = gold, kind = view.kind, held = held, nowMs = nowMs,
                                    lookOf = lookOf })
  through = movers and movers.through
  local lines = {}
  for i, c in ipairs(tab.rows) do
    lines[i] = { key = c.key, item = c.name, quality = c.quality, before = c.beforeCell, now = c.nowCell, change = c.change,
                 days = c.days, state = c.state, traded = c.traded, phrase = c.phrase, muted = tab.greyed,
                 height = MoversTab.ROW_H, mv = c }
  end
  local bar = VM.MoverBar(tab, view.kind, gold)
  bar.side = view.side
  return { lines = lines, footer = tab.footer, empty = tab.empty or "", movers = bar }
end

--- Open the tab on Risers (/ahp movers, A120).
function MoversTab.Open()
  view.side = "up"
end

--- Build the bar's buttons, hidden until the tab shows.
---@param frame table        The window
---@param refresh function   Redraws the window after a click
---@param flat function      function(button, fill, edge) paints a button flat
---@param colors table       The window's palette
---@return table             { frame, buttons = key -> button }
function MoversTab.Build(frame, refresh, flat, colors)
  local t = { frame = frame, buttons = {} }
  --- A bar button's click: pick a direction, step Kind, or step Min traded and save it for the account.
  ---@param key string  "up" | "down" | "kind" | "gate"
  local function Click(key)
    if key == "up" or key == "down" then view.side = key
    elseif key == "kind" then view.kind = VM.MoverNext(VM.MOVER_KINDS, view.kind)
    else
      local s = Writable()
      if s then s.gate = VM.MoverNext(VM.MOVER_GATES, MoversTab.Gate()) end
    end
  end
  local left, right = nil, nil
  for _, b in ipairs(MoversTab.BUTTONS) do
    local key = b[1]
    local button = Adapter.CreateFrame("Button", "AHProfitWindowMovers" .. key, frame, "BackdropTemplate")
    button:SetSize(b[2], MoversTab.BAR_H)
    button:SetNormalFontObject("GameFontHighlightSmall")
    if b[3] then
      if right then button:SetPoint("RIGHT", right, "LEFT", -4, 0)
      else button:SetPoint("TOPRIGHT", frame, "TOPRIGHT", -14, -(MoversTab.TOP + 2)) end
      right = button
      flat(button, colors.black, colors.border)
    else
      if left then button:SetPoint("LEFT", left, "RIGHT", 2, 0)
      else button:SetPoint("TOPLEFT", frame, "TOPLEFT", 10, -(MoversTab.TOP + 2)) end
      left = button
    end
    button:SetScript("OnClick", function() Click(key) refresh() end)
    button:Hide()
    t.buttons[key] = button
  end
  t.flat, t.colors = flat, colors
  return t
end

--- Show the bar for the tab's data, or hide it on another tab; the change column's header says Rise or Drop.
---@param t table          MoversTab.Build's
---@param data table|nil   MoversTab.Lines' movers block; nil hides the bar
---@param header table     The movers header strip's cells
---@return number          How far the header strip and the list move down, px (0 when hidden)
function MoversTab.Layout(t, data, header)
  for key, button in pairs(t.buttons) do button:SetShown(data ~= nil) end
  if not data then return 0 end
  local b, c = t.buttons, t.colors
  b.up:SetText(data.up)
  b.down:SetText(data.down)
  b.kind:SetText(data.kind .. ARROW)
  b.gate:SetText(data.gate .. ARROW)
  t.flat(b.up, data.side == "up" and c.tabOn or c.tabOff, c.border)
  t.flat(b.down, data.side == "down" and c.tabOn or c.tabOff, c.border)
  header.change:SetText(data.side == "up" and "Rise" or "Drop")
  return MoversTab.SHIFT
end

--- Give a pooled row the tab's parts: cells on the row's first line and a sub-line under them, from Item to the row's
--- end, since the sources, the kind and "you hold N" are wider than the Item column (UI33).
---@param row table    A pooled list row
---@param cells table  row.cells.movers
function MoversTab.BuildRow(row, cells)
  for _, cell in pairs(cells) do
    cell:SetHeight(MoversTab.ROW_H - 2)
    cell:SetJustifyV("TOP")
  end
  local sub = row:CreateFontString(nil, "OVERLAY", "GameFontDisableSmall")
  sub:SetWordWrap(false)
  sub:SetJustifyH("LEFT")
  sub:SetHeight(12)
  sub:SetPoint("BOTTOMLEFT", row, "BOTTOMLEFT", 4, 2)
  sub:SetPoint("BOTTOMRIGHT", row, "BOTTOMRIGHT", -4, 2)
  row.mvSub = sub
end

--- Show or hide a row's tab parts with its cells.
---@param row table
---@param active boolean  The row shows a Movers line
function MoversTab.ShowRow(row, active)
  row.mvSub:SetShown(active)
  if not active then row.mvLine = nil end
end

--- Fill a row's badge, sub-line and colours after MainWindow has set its cells' text.
---@param row table
---@param line table     MoversTab.Lines' line
---@param tint function  function(region, rgb)
---@param colors table   MainWindow's palette
function MoversTab.FillRow(row, line, tint, colors)
  row.mvLine = line
  local c, cells = line.mv, row.cells.movers
  cells.item:SetText(c.name .. (c.new and NEW_BADGE or ""))
  row.mvSub:SetText(c.sub)
  for field, cell in pairs(cells) do
    if field ~= "item" then tint(cell, line.muted and colors.muted or colors.text) end
  end
  if not line.muted then
    tint(cells.change, colors[c.changeColor] or colors.text)
    if c.stateColor then tint(cells.state, colors[c.stateColor]) end
  end
end

--- A Movers row's hover lines under the item's tooltip (SPEC §4.3 Hovering a row, A118): MoverHover's lines without
--- its title, which the item's tooltip already shows.
---@param row table  A pooled row
---@return table[]|nil  Adapter.ShowItemTooltip's lines; nil on another tab
function MoversTab.HoverLines(row)
  local line = row.mvLine
  if not line then return nil end
  local out = {}
  for i, h in ipairs(VM.MoverHover(line.mv, view.side, through)) do
    if i > 1 then
      if h.title then
        out[#out + 1] = { left = h.title, right = VM.WithCoins(h.text), leftRgb = HOVER_RGB.title,
                          rightRgb = HOVER_RGB.value }
      else
        out[#out + 1] = { text = VM.WithCoins(h.text), rgb = HOVER_RGB.muted, wrap = true }
      end
    end
  end
  return out
end

--- /ahp movers notice on|off (SPEC §4.3 The login notice, A120).
---@param args string  The rest of the command after "movers notice"
function MoversTab.NoticeCommand(args)
  local on = args == "on"
  if not on and args ~= "off" then return Adapter.Print("Type /ahp movers notice on or /ahp movers notice off.") end
  local s = Writable()
  if s then s.notice = on end
  Adapter.Print(on and "Movers notice on." or "Movers notice off.")
end

--- An item's name as the notice prints it: the client's chat link, else the plain name in brackets.
---@param key number
---@return string
local function LinkOf(key)
  return Adapter.ItemLink(key) or ("[" .. AHProfit.WindowLines.LookOf(key).name .. "]")
end

--- The login notice: up to two chat lines naming the movers your characters on this market hold, once per daily
--- list (SPEC §4.3 The login notice, A119); never in combat (Events.RunWhenSafe calls it).
function MoversTab.Notice()
  local db, s = DB.Get(), Settings()
  if not db then return end
  local nowMs = Adapter.NowMs()
  local lines, noticed = VM.MoverNotice(Market.Movers(), {
    held = VM.MoverHeld(db, nowMs, Market.SameMarket), nowMs = nowMs, noticed = s.noticed,
    enabled = s.notice ~= false, linkOf = LinkOf })
  for _, text in ipairs(lines) do Adapter.Print(text) end
  if noticed ~= s.noticed then Writable().noticed = noticed end   -- a file without movers saves nothing
end

--- PLAYER_LOGIN: the notice comes a few seconds later, after any combat then (S3).
function MoversTab.OnLogin()
  Adapter.After(MoversTab.NOTICE_DELAY_S, function() Events.RunWhenSafe("movers.notice", MoversTab.Notice) end)
end

Events.Register("PLAYER_LOGIN", MoversTab.OnLogin)
