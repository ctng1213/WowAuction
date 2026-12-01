-- UI/DoNextTab.lua: the Portfolio tab's own frames, the Do next list (SPEC §3.4D.11, §4.3; A107-A110, UI32), split
-- from UI/MainWindow.lua for size. Frame code only: every text, colour flag, number and height comes from
-- UI/DoNextLines.lua. Its pool is its own (the list needs more lines than the other tabs: rows, notes, group heads,
-- the "more" and bottom lines), built the first time the tab shows (SPEC §5.1 lazy frames); a render only re-labels,
-- re-anchors, shows and hides it. Item and When wrap within their columns, top-aligned, so nothing is cut off.

local AHProfit = AHProfit
local Adapter = AHProfit.Adapter
local VM = AHProfit.ViewModel

local DoNextTab = {}
AHProfit.DoNextTab = DoNextTab

DoNextTab.POOL = 28
DoNextTab.GAP = 3
DoNextTab.BADGE_W = 42
-- The columns right of Item, right to left from the When column: { field, header, width, justify }.
DoNextTab.RIGHT = { { "when", "When / why", 190, "LEFT" }, { "chance", "Chance", 50, "RIGHT" },
                    { "net", "Net", 64, "RIGHT" }, { "cost", "Cost", 76, "RIGHT" }, { "qty", "Qty", 32, "RIGHT" } }
DoNextTab.MONEY = { cost = true, net = true }
DoNextTab.BOTTOM_PARTS = 3

--- The px Item, When and a note line have in a list this wide (DoNextLines.Lines' opts).
---@param listWidth number  The list's width without its scroll bar, px
---@return number, number, number  itemWidth, whenWidth, noteWidth
function DoNextTab.Widths(listWidth)
  local right = 0
  for _, c in ipairs(DoNextTab.RIGHT) do right = right + c[3] + DoNextTab.GAP end
  local left = 2 + DoNextTab.BADGE_W + DoNextTab.GAP
  return listWidth - left - right - 2, DoNextTab.RIGHT[1][3], listWidth - left - 4
end

--- A font string, top-aligned and wrapping when asked.
---@param parent table
---@param font string
---@param justify string
---@param wrap boolean
---@return table
local function Text(parent, font, justify, wrap)
  local fs = parent:CreateFontString(nil, "OVERLAY", font)
  fs:SetJustifyH(justify)
  fs:SetJustifyV("TOP")
  fs:SetWordWrap(wrap)
  return fs
end

--- Where the Item and When columns are, from the line's left and right edges (the cells' own anchors, summed).
---@return number, number, number  Item's left (from the left), Item's right and When's left (from the right), px
function DoNextTab.Columns()
  local right = 2
  for i, c in ipairs(DoNextTab.RIGHT) do right = right + c[3] + (i > 1 and DoNextTab.GAP or 0) end
  return 2 + DoNextTab.BADGE_W + DoNextTab.GAP, right + DoNextTab.GAP, 2 + DoNextTab.RIGHT[1][3]
end

--- A hit frame over a cell's column, the line's full height, for its own hover (the item's game tooltip, When's full
--- text and best times). Anchored to the line alone, with the columns' offsets.
---@param line table   The pooled line
---@param field string "item" | "when"
---@param hooks table  Build's hooks
---@return table
local function Hit(line, field, hooks)
  local hit = Adapter.CreateFrame("Button", nil, line)
  local itemLeft, itemRight, whenLeft = DoNextTab.Columns()
  if field == "item" then
    hit:SetPoint("TOPLEFT", line, "TOPLEFT", itemLeft, 0)
    hit:SetPoint("BOTTOMRIGHT", line, "BOTTOMRIGHT", -itemRight, 0)
  else
    hit:SetPoint("TOPLEFT", line, "TOPRIGHT", -whenLeft, 0)
    hit:SetPoint("BOTTOMRIGHT", line, "BOTTOMRIGHT", -2, 0)
  end
  hit.line, hit.field = line, field
  hit:SetScript("OnEnter", function(self) hooks.enter(self) end)
  hit:SetScript("OnLeave", function() Adapter.HideTooltip() end)
  hit:SetScript("OnMouseUp", function(self, button) hooks.click(self, button) end)
  return hit
end

--- The cells of one pooled line: the badge, Item, the right-hand columns, each top-aligned 4 px down.
---@param line table
---@param hooks table
local function BuildCells(line, hooks)
  line.badge = line:CreateTexture(nil, "ARTWORK")
  line.badge:SetSize(DoNextTab.BADGE_W, 14)
  line.badge:SetPoint("TOPLEFT", line, "TOPLEFT", 2, -3)
  line.badgeText = Text(line, "GameFontNormalSmall", "CENTER", false)
  line.badgeText:SetAllPoints(line.badge)
  line.cells = {}
  local anchor, point = line, "TOPRIGHT"
  for i, c in ipairs(DoNextTab.RIGHT) do
    local cell = Text(line, "GameFontHighlightSmall", c[4], c[1] == "when")
    cell:SetWidth(c[3])
    cell:SetPoint("TOPRIGHT", anchor, point, i == 1 and -2 or -DoNextTab.GAP, i == 1 and -4 or 0)
    line.cells[c[1]] = cell
    anchor, point = cell, "TOPLEFT"
  end
  local item = Text(line, "GameFontHighlightSmall", "LEFT", true)
  item:SetPoint("TOPLEFT", line.badge, "TOPRIGHT", DoNextTab.GAP, -1)
  item:SetPoint("TOPRIGHT", anchor, "TOPLEFT", -DoNextTab.GAP, 0)
  line.cells.item = item
  line.itemHit = Hit(line, "item", hooks)
  line.whenHit = Hit(line, "when", hooks)
end

--- The bottom line's parts: one button each, side by side, each with its hover (A109).
---@param line table
---@param hooks table
local function BuildParts(line, hooks)
  line.parts = {}
  for i = 1, DoNextTab.BOTTOM_PARTS do
    local part = Adapter.CreateFrame("Button", nil, line)
    part:SetHeight(20)
    part.caption = Text(part, "GameFontDisableSmall", "LEFT", false)
    part.caption:SetPoint("LEFT", part, "LEFT", 0, 0)
    part:SetScript("OnEnter", function(self) hooks.part(self) end)
    part:SetScript("OnLeave", function() Adapter.HideTooltip() end)
    part:SetScript("OnMouseUp", function(self, button) hooks.partClick(self, button) end)
    if i == 1 then
      part:SetPoint("LEFT", line, "LEFT", 4, 0)
    else
      part:SetPoint("LEFT", line.parts[i - 1], "RIGHT", 0, 0)
    end
    line.parts[i] = part
  end
end

--- One pooled line of the list, every kind's parts hidden until a render shows its own.
---@param list table   The list frame
---@param i number
---@param hooks table
---@param paint table  { solid = function(parent, rgb, layer), colors }
---@return table
local function BuildLine(list, i, hooks, paint)
  local line = Adapter.CreateFrame("Frame", "AHProfitDoNextLine" .. i, list)
  line:EnableMouse(true)
  line.rule = paint.solid(line, paint.colors.line, "BORDER")
  line.rule:SetHeight(1)
  line.rule:SetPoint("BOTTOMLEFT", line, "BOTTOMLEFT", 0, 0)
  line.rule:SetPoint("BOTTOMRIGHT", line, "BOTTOMRIGHT", 0, 0)
  BuildCells(line, hooks)
  line.body = Text(line, "GameFontDisableSmall", "LEFT", true)
  line.label = Text(line, "GameFontNormal", "LEFT", false)
  line.right = Text(line, "GameFontDisableSmall", "RIGHT", false)
  line.right:SetPoint("TOPRIGHT", line, "TOPRIGHT", -4, -4)
  BuildParts(line, hooks)
  line:SetScript("OnMouseUp", function(self, button) hooks.click(self, button) end)
  line:Hide()
  return line
end

--- Build the tab's pool on the list frame, hidden.
---@param list table   The window's list frame
---@param hooks table  { enter(hit), click(frame, button), part(button), partClick(button, mouse) }
---@param paint table  { solid, colors }
---@return table       { list, lines }
function DoNextTab.Build(list, hooks, paint)
  local t = { list = list, lines = {} }
  for i = 1, DoNextTab.POOL do t.lines[i] = BuildLine(list, i, hooks, paint) end
  return t
end

--- Show only what a kind of line uses.
---@param line table
---@param kind string
local function ShowParts(line, kind)
  local cells = kind == "row" or kind == "pos" or kind == "colhead"
  for _, cell in pairs(line.cells) do cell:SetShown(cells) end
  line.badge:SetShown(kind == "row")
  line.badgeText:SetShown(kind == "row")
  line.itemHit:SetShown(kind == "row" or kind == "pos")
  line.whenHit:SetShown(kind == "row")
  line.body:SetShown(kind == "note" or kind == "more" or kind == "capital" or kind == "empty")
  line.label:SetShown(kind == "group" or kind == "empty")
  line.right:SetShown(kind == "group")
  line.rule:SetShown(kind == "row" or kind == "pos" or kind == "group")
  for _, part in ipairs(line.parts) do part:Hide() end
end

--- Place a text line: a note from where Item starts, the empty block centred under its title, the rest full width.
---@param line table
---@param kind string
local function PlaceText(line, kind)
  line.body:ClearAllPoints()
  line.label:ClearAllPoints()
  if kind == "note" or kind == "more" then
    line.body:SetPoint("TOPLEFT", line.cells.item, "TOPLEFT", 0, kind == "note" and 2 or -2)
    line.body:SetPoint("BOTTOMRIGHT", line, "BOTTOMRIGHT", -4, 0)
  elseif kind == "empty" then
    line.label:SetPoint("TOP", line, "TOP", 0, -6)
    line.body:SetPoint("TOPLEFT", line, "TOPLEFT", 4, -24)
    line.body:SetPoint("BOTTOMRIGHT", line, "BOTTOMRIGHT", -4, 2)
  else
    line.label:SetPoint("TOPLEFT", line, "TOPLEFT", 4, -3)
    line.body:SetPoint("TOPLEFT", line, "TOPLEFT", 4, -4)
    line.body:SetPoint("BOTTOMRIGHT", line, "BOTTOMRIGHT", -4, 0)
  end
  line.body:SetJustifyH(kind == "empty" and "CENTER" or "LEFT")
end

--- Fill a row or position line's cells.
---@param line table
---@param data table   DoNextLines' line
---@param paint table  { tint, colors, quality, badges, dot }
local function FillCells(line, data, paint)
  for _, c in ipairs(DoNextTab.RIGHT) do
    local text = data[c[1]] or ""
    line.cells[c[1]]:SetText(VM.WithCoins(text))
    paint.tint(line.cells[c[1]], paint.colors.text)
  end
  line.cells.item:SetText(data.item)
  paint.tint(line.cells.item, paint.quality[data.quality] or paint.quality[1])
  paint.tint(line.cells.net, paint.colors[data.netColor] or paint.colors.muted)
  if data.dot then line.cells.chance:SetText(data.chance .. paint.dot(data.dot)) end
  if data.lineKind == "pos" then
    paint.tint(line.cells.when, data.reconcile and paint.colors.amber or paint.colors.muted)
    return
  end
  local badge = paint.badges[data.kind] or paint.colors.muted
  line.badge:SetColorTexture(badge[1], badge[2], badge[3])
  line.badgeText:SetText(data.action)
  paint.tint(line.badgeText, paint.colors.black)
end

--- Fill the column-heading line.
---@param line table
---@param paint table
local function FillHeadings(line, paint)
  for _, c in ipairs(DoNextTab.RIGHT) do
    line.cells[c[1]]:SetText(c[2])
    paint.tint(line.cells[c[1]], paint.colors.muted)
  end
  line.cells.item:SetText("Item")
  paint.tint(line.cells.item, paint.colors.muted)
end

--- Fill the bottom line's parts.
---@param line table
---@param parts table[]  DoNextLines.BottomParts'
---@param paint table
local function FillParts(line, parts, paint)
  for i, part in ipairs(line.parts) do
    local data = parts[i]
    part:SetShown(data ~= nil)
    if data then
      part.data = data
      part.caption:SetText(VM.WithCoins(data.text .. (parts[i + 1] and " · " or "")))
      part:SetWidth(part.caption:GetStringWidth() + 6)
      paint.tint(part.caption, paint.colors.muted)
    end
  end
end

--- Fill one pooled line from its data.
---@param line table
---@param data table|nil  DoNextLines' line; nil hides it
---@param paint table
local function Fill(line, data, paint)
  line:SetShown(data ~= nil)
  line.data = data
  if not data then return end
  local kind = data.lineKind
  ShowParts(line, kind)
  PlaceText(line, kind)
  if kind == "row" or kind == "pos" then
    FillCells(line, data, paint)
  elseif kind == "colhead" then
    FillHeadings(line, paint)
  elseif kind == "group" then
    line.label:SetText(data.label)
    line.right:SetText(VM.WithCoins(data.right))
  elseif kind == "empty" then
    line.label:SetText(data.title)
    line.body:SetText(VM.WithCoins(data.text))
  elseif kind == "bottom" then
    FillParts(line, data.parts, paint)
  else
    line.body:SetText(VM.WithCoins(data.text))
    paint.tint(line.body, paint.colors[data.tone] or paint.colors.muted)
  end
end

--- Lay a page of lines over the pool, each at its own height, top down.
---@param t table      Build's
---@param page table   ViewModel.PageByHeight's
---@param paint table
function DoNextTab.Layout(t, page, paint)
  local y = 0
  for i, line in ipairs(t.lines) do
    local data = page and page.lines[i]
    local h = data and data.height or 20
    line:ClearAllPoints()
    line:SetPoint("TOPLEFT", t.list, "TOPLEFT", 0, -y)
    line:SetPoint("TOPRIGHT", t.list, "TOPRIGHT", -14, -y)
    line:SetHeight(h)
    Fill(line, data, paint)
    if data then y = y + h end
  end
end

--- Hide the whole pool (another tab is shown).
---@param t table|nil
function DoNextTab.Hide(t)
  for _, line in ipairs(t and t.lines or {}) do line:Hide() end
end
