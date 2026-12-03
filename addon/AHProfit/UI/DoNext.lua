-- UI/DoNext.lua: the Do next list, one ranked list of what to do (SPEC §3.4D.11, DN1-DN14).
-- Lua twin of ahsync/engine/do_next.py; keep the two formula-for-formula identical, rounding included (CLAUDE.md,
-- SPEC §3.3). Both run tests/scenarios/do_next.json. No WoW calls: the tab and the minimap feed it plain rows and
-- draw what it returns.
--
-- A row: { rowId, charId, action, item, key, qty, cost (copper or nil), net (float copper; nil for a mail),
--          rankNet, saleMs (or nil), chance (0-1 or nil), readyMs, waiting (text or nil), when, note, path,
--          timed = { slotText, plannedCost, costNow (nil when the book lacks the units) } or nil, stock, position }

local AHProfit = AHProfit
local ViewModel = AHProfit.ViewModel
local Timing = AHProfit.Engine.Timing

local DoNext = {}
DoNext.MIN_WINDOW_WEEKS = 2       -- a best-times window seen fewer weeks is not shown (do_next.MIN_WINDOW_WEEKS, DN12)
AHProfit.DoNext = DoNext

local NO_SALE = 2 ^ 53                       -- sorts a row without a sale hour after every dated one
local Money, SignedMoney, RoundHalfUp = ViewModel.Money, ViewModel.SignedMoney, ViewModel.RoundHalfUp

--- The funded rows and the actionable positions, one row per position's units (do_next.merge_positions, DN6).
---@param funded table[]     The funded rows and the mail steps
---@param positions table[]  The positions whose next action can be done
---@return table[]           The funded rows (a stock row takes a merged position's When) and the uncovered positions
function DoNext.MergePositions(funded, positions)
  local sorted = {}
  for i, p in ipairs(positions) do sorted[i] = p end
  table.sort(sorted, function(a, b) return a.rowId < b.rowId end)
  local whens, covered, out = {}, {}, {}
  for _, p in ipairs(sorted) do
    local id = p.charId .. "\0" .. p.key
    if whens[id] == nil then whens[id] = p.when end
  end
  for _, r in ipairs(funded) do
    local id = r.charId .. "\0" .. r.key
    if r.stock then covered[id] = true end
    if r.stock and whens[id] then
      local copy = {}
      for k, v in pairs(r) do copy[k] = v end
      copy.when = whens[id]
      out[#out + 1] = copy
    else
      out[#out + 1] = r
    end
  end
  for _, p in ipairs(positions) do
    if not covered[p.charId .. "\0" .. p.key] then out[#out + 1] = p end
  end
  return out
end

--- A buy timed for later, offered now at today's price (do_next.offer_now, DN5).
---@param row table
---@param s table   { nowMs, minProfit, premiumBase, premiumPerDay, immediateHours }
---@return number|nil  net − (costNow − plannedCost) when it is offered now; nil otherwise
function DoNext.OfferNow(row, s)
  local t = row.timed
  if t == nil or row.net == nil or row.waiting ~= nil or row.readyMs <= s.nowMs or t.costNow == nil then return nil end
  local netNow = row.net - (t.costNow - t.plannedCost)
  if RoundHalfUp(netNow) >= s.minProfit then return netNow end
  return nil
end

--- Adjusted profit of a row's ranked value (do_next._adjusted, SPEC §3.4D.2).
---@param value number  What it ranks by, float copper
---@param row table
---@param s table
---@return number
local function Adjusted(value, row, s)
  local premium = Timing.PremiumMicro(Timing.WaitHundredths(s.nowMs, row.saleMs), s.premiumBase, s.premiumPerDay,
                                      s.immediateHours)
  return Timing.Adjusted(value, premium)
end

--- Where a row goes and what it shows (do_next.place, DN3-DN5, DN7).
---@param row table
---@param s table
---@return table  { row, now, net, cost, when, why, adjusted }
function DoNext.Place(row, s)
  local netNow = DoNext.OfferNow(row, s)
  if netNow ~= nil then
    local why = "or buy " .. row.timed.slotText .. ", when cheaper, for +" .. Money(row.net - netNow) .. " extra profit"
    local cost = (row.cost or 0) - row.timed.plannedCost + row.timed.costNow   -- the deposit stays in Cost (DN5)
    return { row = row, now = true, net = netNow, cost = cost, when = row.when, why = why,
             adjusted = Adjusted(netNow, row, s) }
  end
  local now = row.waiting == nil and row.readyMs <= s.nowMs
  local when = row.when
  if row.waiting ~= nil then
    when = row.waiting
  elseif not now and row.timed ~= nil then
    when = "buy " .. row.timed.slotText
  end
  return { row = row, now = now, net = row.net, cost = row.cost, when = when, why = row.note,
           adjusted = Adjusted(row.rankNet, row, s) }
end

--- The list's order (do_next.order_key, DN1, DN2): highest adjusted first; ties the sooner sale (none last), the
--- higher chance (none last), item name, character id, row id.
---@param a table  A placed row
---@param b table
---@return boolean  a before b
function DoNext.Before(a, b)
  if a.adjusted ~= b.adjusted then return a.adjusted > b.adjusted end
  local ra, rb = a.row, b.row
  local sa, sb = ra.saleMs or NO_SALE, rb.saleMs or NO_SALE
  if sa ~= sb then return sa < sb end
  local ca, cb = ra.chance and -ra.chance or 1, rb.chance and -rb.chance or 1
  if ca ~= cb then return ca < cb end
  if ra.item ~= rb.item then return ra.item < rb.item end
  if ra.charId ~= rb.charId then return ra.charId < rb.charId end
  return ra.rowId < rb.rowId
end

--- What a row adds to a total (do_next.shown_net, DN10).
---@param p table  A placed row
---@return number  Its shown net, half up; 0 for a mail
function DoNext.ShownNet(p)
  if p.net == nil then return 0 end
  return RoundHalfUp(p.net)
end

--- One group of the ranking (do_next._group, DN8).
---@param ranked table[]  Every placed row, in order
---@param now boolean
---@param shown table     rowId -> true for the rows the cut keeps
---@param hidden table    rowId -> true for the rows Min chance hides
---@return table          { rows, shown, total, more, moreTotal }
local function Group(ranked, now, shown, hidden)
  local g = { rows = {}, shown = {}, total = 0, more = 0, moreTotal = 0 }
  for _, p in ipairs(ranked) do
    if p.now == now then
      local id = p.row.rowId
      g.rows[#g.rows + 1] = p
      g.total = g.total + DoNext.ShownNet(p)
      if shown[id] then
        g.shown[#g.shown + 1] = p
      elseif not hidden[id] then
        g.more, g.moreTotal = g.more + 1, g.moreTotal + DoNext.ShownNet(p)
      end
    end
  end
  return g
end

--- The list: placed, ordered, filtered, cut and grouped (do_next.build, DN1-DN10).
---@param rows table[]       MergePositions' output
---@param s table            { nowMs, minProfit, premiumBase, premiumPerDay, immediateHours }
---@param cut number|nil     Rows shown (8 in the addon); nil (Details) shows every row
---@param minChance number   Rows under it are hidden before the cut, still counted; 0 hides none
---@return table             { now = group, later = group, total, hidden }
function DoNext.Build(rows, s, cut, minChance)
  local ranked = {}
  for i, r in ipairs(rows) do ranked[i] = DoNext.Place(r, s) end
  table.sort(ranked, DoNext.Before)
  local hidden, shown, hiddenCount, kept = {}, {}, 0, 0
  for _, p in ipairs(ranked) do
    local c = p.row.chance
    if c ~= nil and c < (minChance or 0) then
      hidden[p.row.rowId], hiddenCount = true, hiddenCount + 1
    elseif cut == nil or kept < cut then
      shown[p.row.rowId], kept = true, kept + 1
    end
  end
  local now, later = Group(ranked, true, shown, hidden), Group(ranked, false, shown, hidden)
  return { now = now, later = later, total = now.total + later.total, hidden = hiddenCount }
end

-- ---------------------------------------------------------------- the lines (DN8, DN10, DN11, DN13)

--- A count and its noun (do_next.plural).
---@param n number
---@param word string
---@return string  "1 action" or "8 actions"
local function Plural(n, word)
  return n .. " " .. word .. (n == 1 and "" or "s")
end

--- A group's header (do_next.group_header, DN8).
---@param g table
---@return string  "8 actions · +11g 75s"
function DoNext.GroupHeader(g)
  return Plural(#g.rows, "action") .. " · " .. SignedMoney(g.total)
end

--- A group's last line when the cut hides some of its rows (do_next.more_line, DN8).
---@param g table
---@return string|nil  "+ 1 more · +60s"; nil when the cut hides none
function DoNext.MoreLine(g)
  if g.more == 0 then return nil end
  return "+ " .. g.more .. " more · " .. SignedMoney(g.moreTotal)
end

--- The footer's Min chance count (do_next.hidden_line, DN10).
---@param n number
---@param minChance number  In [0, 1]
---@return string           "1 hidden by Min chance 80%"
function DoNext.HiddenLine(n, minChance)
  return n .. " hidden by Min chance " .. RoundHalfUp(minChance * 100) .. "%"
end

--- The addon's header (do_next.header_line, DN11).
---@param free number   Gold in hand, copper
---@param tied number   Committed capital, copper
---@param total number  This list, copper
---@return string       "free 210g · tied up 7g · this list +13g 38s"
function DoNext.HeaderLine(free, tied, total)
  return "free " .. Money(free) .. " · tied up " .. Money(tied) .. " · this list " .. SignedMoney(total)
end

local SHORT_PREFIXES = { { "Insufficient liquidity: ", "sells " }, { "Required profession unavailable: ", "needs " },
                         { "Missing materials: ", "missing " } }
local SHORT_WHOLE = { { "Forecast too stale", "prices too old" }, { "Sales volume unknown", "sales volume unknown" },
                      { "No listing left", "no listing to price against" },
                      { "Resources already claimed", "its stock is used first" },
                      { "Recommendation limit reached", "the list is full" } }

--- Whether a text starts with another.
---@param text string
---@param start string
---@return boolean
local function StartsWith(text, start)
  return text:sub(1, #start) == start
end

--- A not-funded row's short reason (do_next.short_reason, DN13).
---@param status string        Its D.6 status
---@param moreRoom number|nil  Copper more room or gold would need (risk tolerance and gold); else nil
---@param minProfit number     Config min_profit, copper
---@return string              "needs 1g 24s more room", "under the 1g minimum", "sells 3/day, 40 planned", ...
function DoNext.ShortReason(status, moreRoom, minProfit)
  if moreRoom ~= nil then return "needs " .. Money(moreRoom) .. " more room" end
  if StartsWith(status, "Under the minimum profit") then return "under the " .. Money(minProfit) .. " minimum" end
  local uncertain = "Forecast too uncertain ("
  if StartsWith(status, uncertain) and status:sub(-1) == ")" then return status:sub(#uncertain + 1, -2) end
  for _, pair in ipairs(SHORT_PREFIXES) do
    if StartsWith(status, pair[1]) then return pair[2] .. status:sub(#pair[1] + 1) end
  end
  for _, pair in ipairs(SHORT_WHOLE) do
    if StartsWith(status, pair[1]) then return pair[2] end
  end
  return status
end

--- The line under the list (do_next.bottom_line, DN13).
---@param waiting number     Positions that only wait
---@param toDecide number    Not-selling items and positions that need reconciliation
---@param notFunded number   Excluded rows
---@param best table|nil     { item, short reason } of the first excluded row
---@return string            "1 waiting · 2 to decide · 8 not funded · best: …"; "" when every count is 0
function DoNext.BottomLine(waiting, toDecide, notFunded, best)
  local parts = {}
  if waiting > 0 then parts[#parts + 1] = waiting .. " waiting" end
  if toDecide > 0 then parts[#parts + 1] = toDecide .. " to decide" end
  if notFunded > 0 then
    parts[#parts + 1] = notFunded .. " not funded" .. (best and (" · best: " .. best[1] .. ", " .. best[2]) or "")
  end
  return table.concat(parts, " · ")
end

-- ---------------------------------------------------------------- the path and the best times (DN12)

--- A window's price over (or under) the item's average, whole percent half up (do_next.how_percent).
---@param how1000 number  how_avg in thousandths
---@return number         1120 -> 12, 940 -> -6
function DoNext.HowPercent(how1000)
  return math.floor((how1000 - 1000) / 10 + 0.5)
end

--- A Later row's path to profit (do_next.path_line, DN12).
---@param start string    "craft when the Copper Bar arrives (11:38)"
---@param post string     "Sun 10:00"
---@param best string     "Sun 18:00"
---@param how1000 number  That window's how_avg in thousandths
---@return string
function DoNext.PathLine(start, post, best, how1000)
  local pct = DoNext.HowPercent(how1000)
  local signed = pct >= 0 and ("+" .. pct .. "% over") or ("−" .. -pct .. "% under")
  return start .. " → post " .. post .. " → sells best " .. best .. " (" .. signed .. " its average price)"
end

--- Whether a window has the sample to be shown in the best-times hover (do_next.window_shown, DN12).
---@param weeks number  Weeks it was seen
---@return boolean      true at DoNext.MIN_WINDOW_WEEKS or more
function DoNext.WindowShown(weeks)
  return weeks >= DoNext.MIN_WINDOW_WEEKS
end

--- A window's colour in the best-times hover (do_next.window_tone, DN12): a selling window's chance it sells in
--- 24 h, a buying window's share of weeks it offered its price.
---@param pct1000 number|nil  Thousandths; nil when unknown
---@return string|nil         "good" (80 % or more), "fair" (50 % or more), "poor"; nil when unknown
function DoNext.WindowTone(pct1000)
  if pct1000 == nil then return nil end
  if pct1000 >= 800 then return "good" end
  return pct1000 >= 500 and "fair" or "poor"
end

--- A window line's change against the current market (do_next._versus_now).
---@param price number|nil      The window's price each, copper
---@param nowCopper number|nil  The current market price each, copper
---@return string               " · +6s 26c", or "" when either is unknown
local function VersusNow(price, nowCopper)
  if price == nil or nowCopper == nil then return "" end
  return " · " .. SignedMoney(price - nowCopper)
end

DoNext.WINDOW_COLOUR_NOTE = "colour: the chance at that price"   -- under the hover's title (do_next.WINDOW_COLOUR_NOTE)

--- A window line's weeks part (do_next._seen, DN12).
---@param weeks number          Weeks it was seen
---@param dataWeeks number|nil  The item's weeks of data; nil from an older market file
---@return string               " · 5/6 wk", or " · 5 wk" without the total
local function Seen(weeks, dataWeeks)
  return dataWeeks and (" · " .. weeks .. "/" .. dataWeeks .. " wk") or (" · " .. weeks .. " wk")
end

--- One selling window in the best-times hover (do_next.sell_window_line, DN12).
---@param n number               Its place among the shown windows
---@param window string          "Thu 17:00–22:00"
---@param price number|nil       Its expected price each as the plan prices that hour (DoNextLines.WindowPrice), copper
---@param weeks number           Weeks it was seen
---@param dataWeeks number|nil   The item's weeks of data; nil from an older market file
---@param nowCopper number|nil   The current market price each; nil when not listed
---@return string                "1. Thu 17:00–22:00 · 75s 76c · +6s 26c · 5/6 wk"
function DoNext.SellWindowLine(n, window, price, weeks, dataWeeks, nowCopper)
  return n .. ". " .. window .. " · " .. Money(price) .. VersusNow(price, nowCopper) .. Seen(weeks, dataWeeks)
end

--- One buying window in the best-times hover (do_next.buy_window_line, DN12).
---@param n number
---@param window string
---@param price number|nil        Its expected price each as the plan prices that hour, copper
---@param weeks number            Weeks it was seen
---@param dataWeeks number|nil    The item's weeks of data; nil from an older market file
---@param nowCopper number|nil    The current market price each; nil when not listed
---@return string                 "1. Tue 18:00–22:00 · 65s 33c · −4s 17c · 5/6 wk" ("5 wk" without the total)
function DoNext.BuyWindowLine(n, window, price, weeks, dataWeeks, nowCopper)
  return n .. ". " .. window .. " · " .. Money(price) .. VersusNow(price, nowCopper) .. Seen(weeks, dataWeeks)
end

--- The heading over one side of the best-times hover (do_next.windows_heading, DN12).
---@param side string            "sell" | "buy"
---@param nowCopper number|nil   The current market price each; nil when not listed
---@param shown number           Windows of that side shown
---@return string                "to sell (price each · vs now 69s 50c · weeks seen)"; with none shown, why
function DoNext.WindowsHeading(side, nowCopper, shown)
  if shown == 0 then
    return side == "sell" and "to sell: no hour sells better than another" or "to buy: no hour is reliably cheaper"
  end
  local now = nowCopper and (" · vs now " .. Money(nowCopper)) or ""
  return "to " .. side .. " (price each" .. now .. " · weeks seen)"
end

--- The best-times hover's last line (do_next.plan_windows_line, DN12).
---@param buy string|nil    The plan's buy hour; nil when it buys nothing
---@param buyN number|nil   Its buying window, from 1
---@param sell string       The plan's sale hour
---@param sellN number|nil  Its selling window
---@return string           "The plan buys Tue 20:00 and sells Thu 19:00 (windows 1)"
function DoNext.PlanWindowsLine(buy, buyN, sell, sellN)
  local text = buy and ("The plan buys " .. buy .. " and sells " .. sell) or ("The plan sells " .. sell)
  if buy and buyN and buyN == sellN then return text .. " (windows " .. sellN .. ")" end
  local parts = {}
  if buy and buyN then parts[#parts + 1] = "buy window " .. buyN end
  if sellN then parts[#parts + 1] = "sell window " .. sellN end
  if #parts == 0 then return text end
  return text .. " (" .. table.concat(parts, ", ") .. ")"
end
