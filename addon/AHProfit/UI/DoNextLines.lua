-- UI/DoNextLines.lua: the Portfolio tab's Do next list as lines for UI/DoNextTab.lua, and the text of its hovers
-- (SPEC §3.4D.11; A107-A110, UI32). Pure: PortfolioView.Build's view comes in; lines with their kind, text, colour
-- flags and height go out. Nothing is cut off: a row is as tall as its wrapped Item or When, and an extra note, the
-- Details sub-line and a Later row's path each get their own wrapped line under it.

local AHProfit = AHProfit
local ViewModel = AHProfit.ViewModel
local DoNext = AHProfit.DoNext
local PortfolioView = AHProfit.PortfolioView

local DoNextLines = {}
AHProfit.DoNextLines = DoNextLines

local HOUR_MS = 3600000
local MONDAY_MS = 345600000                -- 1970-01-05 00:00 UTC, a Monday: slot 0 of the market file's windows
local Money, SignedMoney = ViewModel.Money, ViewModel.SignedMoney
DoNextLines.FONT = 10                      -- the list's font size, px (GameFontHighlightSmall)
DoNextLines.ROW_H, DoNextLines.STEP = 20, 12   -- a one-line row, and what each wrapped line adds (a few px of margin)
DoNextLines.HEAD_H, DoNextLines.EMPTY_H = 18, 50
DoNextLines.TIP_MAX = 10                   -- rows the not-funded hover lists (D.11)
DoNextLines.SHOWN_ONLY = "Shown only; never counted in a total. Raise Risk tolerance on the dashboard to fund the "
  .. "first one; lower Min profit there to fund the ones under the minimum."

--- A line's height for text that wraps within a width.
---@param texts string[]  The texts side by side (a row's Item and When)
---@param widths number[] Their widths, px
---@return number         px
function DoNextLines.Height(texts, widths)
  local most = 1
  for i, text in ipairs(texts) do most = math.max(most, ViewModel.WrapCount(text, widths[i], DoNextLines.FONT)) end
  return DoNextLines.ROW_H + (most - 1) * DoNextLines.STEP
end

--- A row's chance cell: "85%" and its dot level, or "—".
---@param chance number|nil  In [0, 1]
---@param conf number|nil    Confidence, 0-100
---@return string, string|nil
local function Chance(chance, conf)
  if chance == nil then return "—", nil end
  return ViewModel.RoundHalfUp(chance * 100) .. "%", ViewModel.Level(conf)
end

--- One placed row as a list line, then its extra note, its Details sub-line and a Later row's path (D.11, UI32).
---@param p table        DoNext.Place's
---@param opts table     Lines' opts
---@param add function   Appends a line
local function RowLines(p, opts, add)
  local r = p.row
  local chance, dot = Chance(r.chance, r.conf)
  local net = p.net
  add({ lineKind = "row", kind = r.action, action = ViewModel.ACTION_LABELS[r.action] or r.action:upper(),
        item = r.item, quality = r.quality, key = r.key, qty = "×" .. r.qty, cost = Money(p.cost),
        net = net and SignedMoney(net) or "—", netColor = net and (net > 0 and "pos" or (net < 0 and "neg" or "muted"))
        or "muted", chance = chance, dot = dot, when = p.when, rowId = r.rowId, placed = p,
        height = DoNextLines.Height({ r.item, p.when }, { opts.itemWidth, opts.whenWidth }) })
  --- Add a wrapped note line under the row when there is text.
  ---@param text string|nil
  ---@param tone string  "amber" | "muted"
  local function Note(text, tone)
    if text then
      add({ lineKind = "note", text = text, tone = tone,
            height = DoNextLines.Height({ text }, { opts.noteWidth }) })
    end
  end
  Note(p.why, "amber")
  Note(r.target, "muted")                         -- "+5g 10s at the target": a mat waits (A126); in no total
  if opts.details then Note(PortfolioView.PlanNote(p), "muted") end
  if not p.now then Note(r.path, "muted") end
end

--- One group: its header, its column headings, its shown rows and its "+ n more" line (DN8).
---@param name string   "Now" | "Later"
---@param g table       DoNext's group
---@param opts table
---@param add function
local function GroupLines(name, g, opts, add)
  if #g.rows == 0 then return end
  add({ lineKind = "group", label = name, right = DoNext.GroupHeader(g), height = DoNextLines.ROW_H })
  add({ lineKind = "colhead", height = DoNextLines.HEAD_H })
  for _, p in ipairs(g.shown) do RowLines(p, opts, add) end
  local more = DoNext.MoreLine(g)
  if more then add({ lineKind = "more", text = more, height = DoNextLines.ROW_H }) end
end

--- The bottom line's parts, each with its hover (DN13, A109): "1 waiting", "2 to decide", "8 not funded · best: …".
---@param view table   PortfolioView.Build's
---@param ctx table    { lookOf, nowMs, offsetMs }
---@return table[]     { text, tip, part ("waiting" | "decide" | "unfunded") }
function DoNextLines.BottomParts(view, ctx)
  local parts = {}
  local waiting, decide = #view.waiting, #view.decisions + #view.reconcile
  if waiting > 0 then
    parts[#parts + 1] = { part = "waiting", text = waiting .. " waiting", tip = DoNextLines.WaitingTip(view, ctx) }
  end
  if decide > 0 then
    parts[#parts + 1] = { part = "decide", text = decide .. " to decide", tip = DoNextLines.DecideTip(view, ctx) }
  end
  local n, best = #view.excluded, view.excluded[1]
  if n > 0 then
    local text = DoNext.BottomLine(0, 0, n, best and { best.item, best.short })
    parts[#parts + 1] = { part = "unfunded", text = text, tip = DoNextLines.NotFundedTip(view) }
  end
  return parts
end

--- The Portfolio tab as list lines (SPEC §3.4D.11, §4.3; A107, A108, UI32): Details' capital line, Now and Later (or
--- the empty block after the rows held stock still has) and the bottom line. Positions are never listed: the ones with
--- an action now are rows, the rest are the bottom line's counts (A108, the user 2026-12-01).
---@param view table  PortfolioView.Build's
---@param opts table  { details, itemWidth, whenWidth, noteWidth (px), lookOf, nowMs, offsetMs }
---@return table[]
function DoNextLines.Lines(view, opts)
  local lines = {}
  --- Append one line.
  ---@param line table
  local function Add(line) lines[#lines + 1] = line end
  if opts.details and view.capital then                -- the tab without a snapshot has none (A111)
    Add({ lineKind = "capital", text = view.capital, height = DoNextLines.Height({ view.capital }, { opts.noteWidth }) })
  end
  GroupLines("Now", view.list.now, opts, Add)
  if view.empty then
    Add({ lineKind = "empty", title = view.empty.title, text = view.empty.text, height = DoNextLines.EMPTY_H })
  end
  GroupLines("Later", view.list.later, opts, Add)
  local parts = DoNextLines.BottomParts(view, opts)
  if #parts > 0 then Add({ lineKind = "bottom", parts = parts, height = DoNextLines.ROW_H }) end
  return lines
end

--- The footer (DN10, A107): "0 hidden by Min chance 50%".
---@param view table
---@param minChance number  Percent
---@return string
function DoNextLines.Footer(view, minChance)
  return DoNext.HiddenLine(view.list.hidden, minChance / 100)
end

-- ------------------------------------------------------------------ the hovers (A109, A110)

--- Hovering "not funded" (A109): up to 10 excluded rows, best first, each with its short reason, its reason and its
--- detail, then what it means.
---@param view table
---@return table  { title, lines }
function DoNextLines.NotFundedTip(view)
  local lines = {}
  for i, x in ipairs(view.excluded) do
    if i > DoNextLines.TIP_MAX then break end
    local label = ViewModel.ACTION_LABELS[PortfolioView.ACTION_OF[x.rc.c.strategy] or "buy"] or "BUY"
    lines[#lines + 1] = { left = label .. " " .. x.item .. " ×" .. x.qty, right = SignedMoney(x.net) }
    lines[#lines + 1] = { text = x.short .. " · " .. x.reason, colour = (x.code == "profession" or x.code == "missing")
                          and "neg" or "amber", wrap = true }
    local detail = PortfolioView.Detail(x, x.reason, view.detailCtx)
    if detail ~= "" then lines[#lines + 1] = { text = detail, colour = "muted", wrap = true } end
  end
  lines[#lines + 1] = { text = DoNextLines.SHOWN_ONLY, colour = "muted", wrap = true }
  return { title = "Not funded · " .. #view.excluded .. (#view.excluded == 1 and " row" or " rows") .. ", best first",
           lines = lines }
end

--- Hovering "waiting" (A109): the positions that only wait, with their next action.
---@param view table
---@param ctx table  { lookOf, nowMs, offsetMs }
---@return table
function DoNextLines.WaitingTip(view, ctx)
  local lines = {}
  for _, p in ipairs(view.waiting) do
    lines[#lines + 1] = { text = ctx.lookOf(p.key).name .. " ×" .. (p.unitsLeft or 0) .. " · "
      .. PortfolioView.NextAction(p, ctx.nowMs, ctx.offsetMs), colour = "text", wrap = true }
  end
  return { title = "Waiting", lines = lines }
end

--- Hovering "to decide" (A109): the items not selling (Blacklist or Keep, right-click them on the AH panel or click
--- here) and the positions that need reconciliation.
---@param view table
---@param ctx table  { lookOf }
---@return table
function DoNextLines.DecideTip(view, ctx)
  local lines = {}
  for _, d in ipairs(view.decisions) do
    lines[#lines + 1] = { text = d.item .. " · not selling", colour = "neg" }
    lines[#lines + 1] = { text = "click: Blacklist or Keep", colour = "muted" }
  end
  for _, p in ipairs(view.reconcile) do
    lines[#lines + 1] = { text = ctx.lookOf(p.key).name .. " ×" .. (p.unitsLeft or 0) .. " · Needs reconciliation",
                          colour = "amber" }
    lines[#lines + 1] = { text = "check bags, bank and mail; AHSync matches it at its next read", colour = "muted",
                          wrap = true }
  end
  return { title = "To decide", lines = lines }
end

--- A window as the hover writes it: "Thu 17:00–22:00", in local time.
---@param w table          A market item window { start (slot), hours }
---@param offsetMs number
---@return string
function DoNextLines.WindowText(w, offsetMs)
  local startMs = MONDAY_MS + w.start * HOUR_MS
  local day, clock = ViewModel.Clock(startMs, offsetMs)
  local _, ends = ViewModel.Clock(startMs + w.hours * HOUR_MS, offsetMs)
  return day .. " " .. clock .. "–" .. ends
end

--- The windows the best-times hover shows: the top 3 seen in enough weeks (DoNext.WindowShown), best first.
---@param windows table[]|nil  The market file's windows, best first
---@return table[]
local function Shown(windows)
  local out = {}
  for _, w in ipairs(windows or {}) do
    if #out < 3 and DoNext.WindowShown(w.weeks) then out[#out + 1] = w end
  end
  return out
end

local TONE_COLOUR = { good = "pos", fair = "amber", poor = "neg" }   -- DoNext.WindowTone -> the tooltip's palette

--- A window line's colour: green, amber or red by its chance (DoNext.WindowTone), plain when unknown.
---@param w table  A decoded window
---@return string
local function Tone(w)
  return TONE_COLOUR[DoNext.WindowTone(w.pct)] or "text"
end

--- A window's expected price, as the plan prices it (`plan.slot_price`: the level × how with the trend to its best
--- hour, kept within the level's bounds; TT6, TT7, TT51, R21). Both best-times hovers use it, the Do next row's When
--- and the item tooltip's Best Buy / Best Sell Time (the user, 2026-12-01: "they should be consistent").
---@param item table   A market item { level, trend, low, high }
---@param w table      One of its windows { how, best }
---@param nowMs number
---@return number|nil  Copper; nil without a level
function DoNextLines.WindowPrice(item, w, nowMs)
  if not item.level then return nil end
  local Prices = AHProfit.Engine.Prices
  return Prices.SlotPrice(item.level, w.how, item.trend or 0, Prices.DaysUntilSlot(w.best, nowMs), nil, item.low,
                          item.high)
end

--- A window line's change against now in its own colour (TT38, A110; the user, 2026-12-01): green on the better
--- side (a selling window above now, a buying window below it), red on the worse; none when it rounds to 0.
---@param side string        "sell" | "buy"
---@param price number|nil   The window's price each, copper
---@param cur number|nil     The price now, copper
---@return table|nil         { text as the line writes it ("+74c", "−10c"), "pos" | "neg" }; nil without a change
function DoNextLines.DeltaSpan(side, price, cur)
  if price == nil or cur == nil then return nil end
  local sign = AHProfit.ViewModel.RoundHalfUp(price - cur)
  if side == "buy" then sign = -sign end                  -- buying: cheaper than now is the good side
  if sign == 0 then return nil end
  return { AHProfit.ViewModel.SignedMoney(price - cur), sign > 0 and "pos" or "neg" }
end

--- Hovering a row's When (A110, DN12): its text in full, then the item's best times: its top 3 selling windows
--- with the expected price each (WindowPrice, the plan's) and its change against the current price (DeltaSpan's
--- colour), its top 3 buying windows the same way
--- with the weeks seen, each coloured by its chance (DoNext.WindowTone), a heading saying why when a side has no
--- window, and the windows the plan uses. From the market file's windows seen in 2 weeks or more only.
---@param p table        DoNext.Place's
---@param item table|nil WindowLines.LiveItem of its item (cur re-priced by a newer scan)
---@param ctx table      { nowMs, offsetMs }
---@return table         { title, lines }
function DoNextLines.BestTimesTip(p, item, ctx)
  local r, lines = p.row, {}
  lines[#lines + 1] = { text = "Best times · " .. r.item, colour = "title" }
  lines[#lines + 1] = { text = DoNext.WINDOW_COLOUR_NOTE, colour = "muted" }
  local now = item and item.cur
  local sell, buy = Shown(item and item.sellWindows), Shown(item and item.buyWindows)
  lines[#lines + 1] = { text = DoNext.WindowsHeading("sell", now, #sell), colour = "muted" }
  for i, w in ipairs(sell) do
    local price = DoNextLines.WindowPrice(item, w, ctx.nowMs)
    lines[#lines + 1] = { text = DoNext.SellWindowLine(i, DoNextLines.WindowText(w, ctx.offsetMs), price, w.weeks,
                                                       item.dataWeeks, now),
                          colour = Tone(w), spans = { DoNextLines.DeltaSpan("sell", price, now) } }
  end
  lines[#lines + 1] = { text = DoNext.WindowsHeading("buy", now, #buy), colour = "muted" }
  for i, w in ipairs(buy) do
    local price = DoNextLines.WindowPrice(item, w, ctx.nowMs)
    lines[#lines + 1] = { text = DoNext.BuyWindowLine(i, DoNextLines.WindowText(w, ctx.offsetMs), price, w.weeks,
                                                      item.dataWeeks, now),
                          colour = Tone(w), spans = { DoNextLines.DeltaSpan("buy", price, now) } }
  end
  if r.saleMs and r.saleMs > ctx.nowMs and r.saleText then
    local _, sellN = PortfolioView.WindowAt(sell, r.saleMs)
    local buyN = r.timed and select(2, PortfolioView.WindowAt(buy, r.readyMs)) or nil
    lines[#lines + 1] = { text = DoNext.PlanWindowsLine(r.timed and r.timed.slotText, buyN, r.saleText, sellN),
                          colour = "muted", wrap = true }
  end
  return { title = p.when, lines = lines }
end
