-- UI/PortfolioView.lua: the addon's Portfolio tab as view-model data: the Do next list (SPEC §3.4D.11, §4.3; A107-A110,
-- UI32). Pure: the live reselection (Recommend/Reselect.lua's result), the snapshot, the positions and the plan's mail
-- come in; rows for UI/DoNext.lua go out, and its ranking comes back as text and flags, so every number shown is made
-- and tested here or in DoNext (SPEC §8.5). The reason texts and details follow portfolio_view.reason_detail and the
-- empty block eligibility.empty_state (D.6, D.7). UI/DoNextTab.lua draws PortfolioView.Lines; the tooltips' text is
-- in UI/DoNextHover.lua.

local AHProfit = AHProfit
local Adapter = AHProfit.Adapter
local ViewModel = AHProfit.ViewModel
local Reselect = AHProfit.Reselect
local DoNext = AHProfit.DoNext

local PortfolioView = {}
AHProfit.PortfolioView = PortfolioView

local HOUR_MS, DAY_MS = 3600000, 86400000
local Money, SignedMoney = ViewModel.Money, ViewModel.SignedMoney
PortfolioView.STALE_MS = 24 * 3600000      -- the snapshot time turns amber after 24 h (A78)
PortfolioView.CUT = 8                      -- rows the addon shows before "+ n more" (D.11, DN8)
PortfolioView.POST_LEAD_HOURS = 8          -- config post_lead_hours' default: the addon files don't carry it (D.11)
PortfolioView.HOVER = "Cross-character totals are a cached copy of AHSync's last snapshot; only your own rows are live."
-- A strategy -> the action badge (portfolio_view.ACTION_OF).
PortfolioView.ACTION_OF = { flip = "buy", buy_later = "buy", craft = "craft", multistage = "craft", disenchant = "de",
                            sell_stock = "post" }
PortfolioView.MIN_WINDOW_CLOSES = 24       -- selection.MIN_WINDOW_CLOSES
PortfolioView.PATTERN_WEEKS = 3            -- a window's forecast is trusted from 3 weeks (D.2)
-- A status text's start -> its code, for the selection's own reasons (selection.REASON_CODES).
PortfolioView.REASON_CODES = { { "Required profession unavailable", "profession" }, { "Forecast too uncertain", "uncertain" },
  { "Forecast too stale", "stale" }, { "Sales volume unknown", "volume" }, { "No listing left", "no_listing" },
  { "Insufficient liquidity", "liquidity" }, { "Missing materials", "missing" },
  { "Under the minimum profit", "min_profit" }, { "Resources already claimed", "claimed" },
  { "Insufficient gold on", "gold_char" }, { "Insufficient gold", "gold_all" },
  { "Recommendation limit reached", "limit" }, { "Exceeds risk tolerance", "risk" } }
-- The detail line under a reason that needs no numbers (portfolio_view.DETAILS).
PortfolioView.DETAILS = {
  stale = "prices older than 24 h are not planned on; run AHSync to fetch newer ones",
  volume = "neither the chance to sell nor the liquidity can be measured without a sales rate",
  no_listing = "nothing else is listed, and too few closes ground its price",
  missing = "no stock, no AH listing and no vendor sells it",
  min_profit = "lower Min profit on the dashboard to fund it",
  claimed = "a better funded row uses it first",
  gold_all = "all your characters together hold less",
  gold_char = "your account could pay, but gold stays on its character",
  limit = "the list is full of better rows",
}
PortfolioView.SOFT_CODES = { claimed = true, gold_all = true, gold_char = true, limit = true, risk = true }

--- Profit % = expected net ÷ cash, whole percent half up (portfolio.profit_pct, D.8).
---@param net number   Expected net, copper
---@param cash number  Gold needed + cost basis of bought stock used, copper
---@return number|nil  nil when the cash is 0
function PortfolioView.ProfitPct(net, cash)
  if cash <= 0 then return nil end
  return math.floor(net * 100 / cash + 0.5)
end

--- When something happens, as the rows say it (portfolio_view.when_text): "now", "today 18:00" or "Thu 19:00".
---@param ms number|nil
---@param nowMs number
---@param offsetMs number
---@return string
function PortfolioView.When(ms, nowMs, offsetMs)
  if ms == nil or ms <= nowMs then return "now" end
  local day, clock = ViewModel.Clock(ms, offsetMs)
  if math.floor((ms + offsetMs) / DAY_MS) == math.floor((nowMs + offsetMs) / DAY_MS) then return "today " .. clock end
  return day .. " " .. clock
end

--- The exposure limit: capital base × risk tolerance in whole thousandths, rounded down (portfolio.risk_budget).
---@param snapshot table  Plan.Portfolio
---@return number         Copper
function PortfolioView.RiskLimit(snapshot)
  return math.floor(snapshot.capitalBase * snapshot.riskTolerance1000 / 1000)
end

--- Details' capital line (D.11, A108): "portfolio 355g 80s · 30% risk → limit 106g 74s 40c · capacity 64g 94s 40c ·
--- 13g 76s unallocated". Local positions add "committed 4g 18s + 7s 60c local" (A81).
---@param snapshot table  Plan.Portfolio (localCommitted when the addon added some)
---@return string
function PortfolioView.CapitalLine(snapshot)
  local spent = snapshot.localCommitted or 0
  local committed = spent > 0 and (" · committed " .. Money(snapshot.committed - spent) .. " + " .. Money(spent)
    .. " local") or ""
  return "portfolio " .. Money(snapshot.capitalBase) .. " · " .. math.floor(snapshot.riskTolerance1000 / 10)
    .. "% risk → limit " .. Money(PortfolioView.RiskLimit(snapshot)) .. committed .. " · capacity "
    .. Money(snapshot.capacity) .. " · " .. Money(math.max(0, snapshot.capacity - snapshot.allocated)) .. " unallocated"
end

--- Best time to buy for a buy moved to now (A76): "now · cheaper than Tue 20–23 (5s 36c)".
---@param rc table          The repriced candidate (buyNow, windowHour, expectedEach)
---@param windowHours number|nil  The buy window's length; nil leaves the end out
---@param offsetMs number
---@return string|nil       nil unless the buy moved to now
function PortfolioView.BuyTime(rc, windowHours, offsetMs)
  if not rc.buyNow then return nil end
  local day, clock = ViewModel.Clock(rc.windowHour * HOUR_MS, offsetMs)
  local hour = tonumber(clock:sub(1, 2))
  local span = windowHours and (hour .. "–" .. ((hour + windowHours) % 24)) or tostring(hour)
  return "now · cheaper than " .. day .. " " .. span .. " (" .. Money(ViewModel.RoundHalfUp(rc.expectedEach)) .. ")"
end

--- A status text's reason code (selection.reason_code).
---@param reason string
---@return string|nil
function PortfolioView.CodeOf(reason)
  for _, pair in ipairs(PortfolioView.REASON_CODES) do
    if reason:sub(1, #pair[1]) == pair[1] then return pair[2] end
  end
  return nil
end

--- A sales rate as the liquidity reason writes it: one decimal, half up, no trailing .0 (selection.per_day).
---@param rate number  Units a day
---@return string
function PortfolioView.PerDay(rate)
  local tenths = math.floor(rate * 10 + 0.5)
  if tenths % 10 == 0 then return tostring(math.floor(tenths / 10)) end
  return math.floor(tenths / 10) .. "." .. tenths % 10
end

--- The full status text of an excluded row (SPEC §3.4D.6): K carries only a code, so the numbers the desktop writes
--- are added from the market file: "Insufficient liquidity: 3/day, 40 planned", "Forecast too uncertain (1 week of
--- data)" or "(4 closes in 30 d, needs 24)". Other reasons are already whole.
---@param rc table          The repriced candidate (its code from Reselect.Status)
---@param reason string     The reason the reselection gave
---@param itemOf function   key -> Market.Item or nil
---@param qty number|nil    Units planned (the opportunity's); default the candidate's
---@return string
function PortfolioView.Reason(rc, reason, itemOf, qty)
  local c, item = rc.c, itemOf(rc.c.key)
  local code = rc.code or PortfolioView.CodeOf(reason)
  if reason ~= Reselect.CODE_TEXT[code] or not item then return reason end
  if code == "liquidity" and item.soldPerDay then
    return reason .. ": " .. PortfolioView.PerDay(item.soldPerDay) .. "/day, " .. (qty or c.qty) .. " planned"
  end
  if code == "uncertain" then
    if c.windowEnd and item.closes30 and item.closes30 < PortfolioView.MIN_WINDOW_CLOSES then
      return reason .. " (" .. item.closes30 .. " closes in 30 d, needs " .. PortfolioView.MIN_WINDOW_CLOSES .. ")"
    end
    local w = item.sellWindows and item.sellWindows[1]
    if w then return reason .. " (" .. w.weeks .. (w.weeks == 1 and " week" or " weeks") .. " of data)" end
  end
  return reason
end

--- The detail line under an excluded row's reason (portfolio_view.reason_detail, SPEC §3.4D.6).
---@param x table           An excluded opportunity (Excluded's): rc, gold, qty
---@param reason string     The full status text
---@param ctx table         { itemOf, skills (profession -> { skill }) or nil, charId, capacity (this character's),
---                         left (capacity left after the funded rows), offsetMs }
---@return string           "" when there is nothing to add
function PortfolioView.Detail(x, reason, ctx)
  local c, code = x.rc.c, PortfolioView.CodeOf(reason)
  local item = ctx.itemOf(c.key)
  if code == "profession" and c.needs then
    local have = ctx.skills and ctx.skills[c.needs.profession]
    if not have then return "no character has " .. c.needs.profession end
    return ViewModel.ShortName(ctx.charId) .. " has " .. c.needs.profession .. " " .. have.skill
  elseif code == "uncertain" then
    if c.windowEnd and item and item.closes30 and item.closes30 < PortfolioView.MIN_WINDOW_CLOSES then
      return "a forecast from " .. item.closes30 .. " closes in 30 days is noise; a window sale needs "
        .. PortfolioView.MIN_WINDOW_CLOSES
    end
    local w = item and item.sellWindows and item.sellWindows[1]
    local weeks = w and w.weeks or 0
    local seen = ({ [1] = "once", [2] = "twice" })[weeks] or (weeks .. " times")
    local peak = c.sale and ("its " .. Adapter.UtcDate("%A", math.floor((c.sale + ctx.offsetMs) / 1000)) .. " peak") or "its peak"
    return peak .. " has been seen " .. seen .. "; a forecast needs " .. PortfolioView.PATTERN_WEEKS .. " weeks"
  elseif code == "liquidity" then
    if item and item.soldPerDay and item.soldPerDay > 0 then
      return "the market sells about " .. PortfolioView.PerDay(item.soldPerDay) .. " a day; " .. x.qty
        .. " would take about " .. ViewModel.RoundHalfUp(x.qty / item.soldPerDay) .. " days"
    end
    return "its windows' liquidity caps have no room left"
  elseif code == "risk" then
    if x.gold > ctx.capacity then
      return "it alone needs more than the whole remaining capacity (" .. Money(ctx.capacity) .. ")"
    end
    return "its turn came after every funded row, so " .. Money(ctx.left) .. " is also what stays unallocated"
  end
  return PortfolioView.DETAILS[code] or ""
end

--- A position's next action: AHSync writes it whole since M14 ("collect mail: 15 sold, 25s 65c waiting",
--- "undercut: relist at 4g 49s 99c", position_views); an older file's kind reads "post now", "post for the Sat 19:00
--- peak", "disenchant", "sell to a vendor" or "hold"; none is "—". Found stock adds "found, uses no capital".
---@param p table          Plan.DecodePosition's, or Plan.LocalPositions'
---@param nowMs number
---@param offsetMs number
---@return string
function PortfolioView.NextAction(p, nowMs, offsetMs)
  local text = ({ de = "disenchant", vendor = "sell to a vendor", hold = "hold" })[p.nextAction or ""] or p.nextAction or "—"
  if p.nextAction == "post" then
    if p.target == nil or p.target <= nowMs then
      text = "post now"
    else
      local day, clock = ViewModel.Clock(p.target, offsetMs)
      text = "post for the " .. day .. " " .. clock .. " peak"
    end
  end
  if (p.costLeft or 0) == 0 and not p.isLocal then text = text .. " · found, uses no capital" end
  return text
end

-- A position's next action's first word -> its badge (the mockup: collect is MAIL, a relist is POST).
PortfolioView.NEXT_BADGE = { collect = "mail", undercut = "post", relist = "post", post = "post", disenchant = "de",
                             sell = "vendor", hold = "hold" }

PortfolioView.KINDS = { now = true, waiting = true, reconcile = true }   -- EX26 (a local position's kind is its event's)

--- A position's kind (EX26): AHSync's "now", "waiting" or "reconcile"; an older file or a local position has none,
--- so Needs reconciliation is "reconcile" and anything else waits.
---@param p table
---@return string
function PortfolioView.PositionKind(p)
  if not p.isLocal and PortfolioView.KINDS[p.kind] then return p.kind end
  if p.state == "Needs reconciliation" then return "reconcile" end
  return "waiting"
end

--- Positions split for the list (D.11 rows (2), DN6): those whose next action can be done now as Do next rows, the
--- ones that only wait, and the ones to reconcile.
---@param positions table[]  Plan.LivePositions(charId)
---@param ctx table          { charId, lookOf, nowMs, offsetMs }
---@return table[], table[], table[]  rows, waiting positions, positions to reconcile
local function PositionRows(positions, ctx)
  local rows, waiting, reconcile = {}, {}, {}
  for _, p in ipairs(positions) do
    local kind = PortfolioView.PositionKind(p)
    if kind == "now" then
      local look = ctx.lookOf(p.key)
      local next = PortfolioView.NextAction(p, ctx.nowMs, ctx.offsetMs)
      rows[#rows + 1] = { rowId = "pos:" .. p.id, charId = ctx.charId, action = PortfolioView.NEXT_BADGE[next:match("^(%a+)")]
                          or "hold", item = look.name, quality = look.quality, key = p.key, qty = p.unitsLeft or 0,
                          net = p.netNow, rankNet = p.netNow or 0, saleMs = p.target, readyMs = ctx.nowMs, when = next,
                          stock = false, position = true, detail = p.state }
    elseif kind == "reconcile" then
      reconcile[#reconcile + 1] = p
    else
      waiting[#waiting + 1] = p
    end
  end
  return rows, waiting, reconcile
end

--- The rows of one list grouped by opportunity, in the list's order (a row is an opportunity's batches, §3.5).
---@param list table[]       Repriced candidates, or { rc, reason } for the excluded
---@param rcOf function      An entry -> its rc
---@return table[]           { opp, entries }
local function ByOpportunity(list, rcOf)
  local out, index = {}, {}
  for _, e in ipairs(list) do
    local opp = Reselect.Parse(rcOf(e).c.id)
    if not index[opp] then
      index[opp] = #out + 1
      out[#out + 1] = { opp = opp, entries = {} }
    end
    table.insert(out[index[opp]].entries, e)
  end
  return out
end

--- What buying units costs from the cheapest level up (Reselect's rule, a unit at a time).
---@param levels table[]|nil  { price, units } ascending
---@param qty number
---@return number|nil         nil when the book holds fewer units or there is none
local function BookCost(levels, qty)
  local total, need = 0, qty
  for _, level in ipairs(levels or {}) do
    local take = math.min(need, level.units)
    total, need = total + take * level.price, need - take
    if need <= 0 then return total end
  end
  return nil
end

--- The selling window that holds a moment (Prices.DaysUntilSlot's slots: 0 is Monday 00:00 UTC).
---@param windows table[]|nil  Market item windows { start, hours, how, ... }
---@param ms number
---@return table|nil, number|nil  The window and its place, from 1
function PortfolioView.WindowAt(windows, ms)
  local hour = math.floor(ms / HOUR_MS)
  local slot = (math.floor(hour / 24) + 3) % 7 * 24 + hour % 24
  for i, w in ipairs(windows or {}) do
    if (slot - w.start) % 168 < w.hours then return w, i end
  end
  return nil, nil
end

--- A Later row's path to profit (DN12), when its sale falls in one of the item's selling windows.
---@param start string    "buy Tue 20:00", "craft when the Copper Bar from Brugan arrives"
---@param saleMs number|nil
---@param item table|nil  Market.Item
---@param ctx table       { nowMs, offsetMs }
---@return string|nil
local function PathOf(start, saleMs, item, ctx)
  local w = saleMs and item and PortfolioView.WindowAt(item.sellWindows, saleMs)
  if not w then return nil end
  local post = PortfolioView.When(saleMs - PortfolioView.POST_LEAD_HOURS * HOUR_MS, ctx.nowMs, ctx.offsetMs)
  return DoNext.PathLine(start, post, PortfolioView.When(saleMs, ctx.nowMs, ctx.offsetMs), math.floor(w.how * 1000 + 0.5))
end

--- What a craft waits for: one of its inputs is in another character's mail to it (Plan.IncomingMail, C22).
---@param c table          The candidate
---@param incoming table[] Plan.IncomingMail(charId)
---@param ctx table        { lookOf }
---@return string|nil      "Copper Bar from Brugan"; nil when it waits for nothing
local function WaitsFor(c, incoming, ctx)
  if c.strategy ~= "craft" and c.strategy ~= "multistage" then return nil end
  for _, input in ipairs(c.inputs or {}) do
    for _, m in ipairs(incoming or {}) do
      if m.key == input.key then return ctx.lookOf(m.key).name .. " from " .. ViewModel.ShortName(m.char) end
    end
  end
  return nil
end

--- One funded opportunity as a Do next row (D.11 rows (1), DN5): its batches together; a buy waiting for a cheaper
--- hour carries what its units cost now, from the live book when a scan has it, else the export's `costNow`.
---@param rcs table[]  Its funded batches, in order
---@param ctx table    Build's ctx
---@return table       A DoNext row, plus quality, conf, verb and saleText for the lines
local function FundedRow(rcs, ctx)
  local c = rcs[1].c
  local qty, gold, net, costNow, buys = 0, 0, 0.0, 0, 0
  for _, rc in ipairs(rcs) do
    qty, gold, net = qty + rc.c.qty, gold + rc.gold, net + rc.net
    -- the planned buy alone: the deposit and mats cost the same now (DN5); an older file has no goldBuys
    buys = buys + rc.gold - (rc.c.goldBuys and rc.c.gold and (rc.c.gold - rc.c.goldBuys) or 0)
    costNow = (costNow and rc.c.costNow) and costNow + rc.c.costNow or nil
  end
  local look, item = ctx.lookOf(c.key), ctx.itemOf(c.key)
  local _, _, hour = Reselect.Parse(c.id)
  local readyMs, timed, start = ctx.nowMs, nil, nil
  if hour and not rcs[1].buyNow and hour * HOUR_MS > ctx.nowMs then
    readyMs = hour * HOUR_MS
    local slot = PortfolioView.When(readyMs, ctx.nowMs, ctx.offsetMs)
    timed = { slotText = slot, plannedCost = buys, costNow = BookCost(ctx.levelsOf(c.key), qty) or costNow }
    start = "buy " .. slot
  end
  local waiting = WaitsFor(c, ctx.incoming, ctx)
  if waiting then start = "craft when the " .. waiting .. " arrives" end
  local saleText = PortfolioView.When(c.sale, ctx.nowMs, ctx.offsetMs)
  return { rowId = c.id, charId = ctx.charId, action = PortfolioView.ACTION_OF[c.strategy] or "buy", item = look.name,
           quality = look.quality, key = c.key, qty = qty, cost = gold > 0 and gold or nil, net = net, rankNet = net,
           saleMs = c.sale, chance = c.chance, conf = c.conf, readyMs = readyMs, waiting = waiting,
           when = "sell " .. saleText, path = start and PathOf(start, c.sale, item, ctx) or nil, timed = timed,
           stock = c.strategy == "sell_stock", position = false, saleText = saleText,
           verb = ({ craft = "craft", multistage = "craft", disenchant = "disenchant", sell_stock = "post" })[c.strategy]
             or "buy" }
end

--- This character's mail steps (D.11 rows (3), DN7): each shown to its sender, ranked by its chain's net, Net "—",
--- with the chain it is for as its extra note.
---@param mails table[]  This character's open mail actions (Plan.CharacterActions, kind "mail")
---@param all table[]    Every character's open actions (Plan.AllActions), for the chains
---@param ctx table
---@return table[]
local function MailRows(mails, all, ctx)
  local rows = {}
  for _, m in ipairs(mails) do
    local chain, net, final = m.parent or m.id, 0.0, nil
    for _, a in ipairs(all) do
      if (a.parent or a.id) == chain then
        net = net + (a.net or 0)
        if a.kind ~= "mail" and (final == nil or a.at > final.at) then final = a end
      end
    end
    local look = ctx.lookOf(m.key)
    local note = final and ("for " .. ctx.lookOf(final.key).name .. " " .. SignedMoney(net) .. " "
      .. PortfolioView.When(final.at, ctx.nowMs, ctx.offsetMs)) or nil
    rows[#rows + 1] = { rowId = m.id, charId = ctx.charId, action = "mail", item = look.name, quality = look.quality,
                        key = m.key, qty = m.qty, rankNet = net, saleMs = final and final.at or m.at, readyMs = m.at,
                        when = "to " .. ViewModel.ShortName(m.to or ""), note = note, stock = false, position = false }
  end
  return rows
end

--- The excluded opportunities, in the dashboard's order (portfolio_view.excluded_order): rows left out only for gold,
--- capacity or a list limit first, then D.6's order, then the best adjusted profit, the name and the id.
---@param result table  Reselect.Run's result
---@param ctx table
---@return table[]      { rc, reason (full), code, item, quality, qty, gold, net, adjusted, id }
local function Excluded(result, ctx)
  local index, out = {}, {}
  for i, pair in ipairs(PortfolioView.REASON_CODES) do index[pair[2]] = i end
  for _, g in ipairs(ByOpportunity(result.excluded, function(e) return e.rc end)) do
    local first = g.entries[1]
    local x = { rc = first.rc, id = first.rc.c.id, qty = 0, gold = 0, net = 0.0, adjusted = 0.0 }
    for _, e in ipairs(g.entries) do
      local pick = result.picks[e.rc.c.id]
      x.qty, x.gold, x.net = x.qty + e.rc.c.qty, x.gold + e.rc.gold, x.net + e.rc.net
      x.adjusted = x.adjusted + (pick and pick.adjusted or 0)
    end
    local look = ctx.lookOf(first.rc.c.key)
    x.item, x.quality = look.name, look.quality
    x.reason = PortfolioView.Reason(first.rc, first.reason, ctx.itemOf, x.qty)
    x.code = PortfolioView.CodeOf(x.reason)
    x.soft, x.place = PortfolioView.SOFT_CODES[x.code] and 0 or 1, index[x.code] or #PortfolioView.REASON_CODES + 1
    out[#out + 1] = x
  end
  table.sort(out, function(a, b)
    if a.soft ~= b.soft then return a.soft < b.soft end
    if a.place ~= b.place then return a.place < b.place end
    if a.adjusted ~= b.adjusted then return a.adjusted > b.adjusted end
    if a.item ~= b.item then return a.item < b.item end
    return a.id < b.id
  end)
  return out
end

--- How much more room an excluded row needs, for its short reason (DN13): the risk tolerance's or the gold's.
---@param x table      Excluded's
---@param ctx table    { left (capacity left), liveGold }
---@return number|nil  Copper; nil for any other reason
local function MoreRoom(x, ctx)
  if x.code == "risk" then return math.max(0, x.gold - ctx.left) end
  if x.code == "gold_char" or x.code == "gold_all" then return math.max(0, x.gold - ctx.liveGold) end
  return nil
end

-- The empty block's second line, by its reason (portfolio_view.EMPTY_TEXTS, SPEC §3.4D.7).
PortfolioView.EMPTY_TEXTS = {
  ["no gold in hand"] = "No character had gold at the last snapshot.",
  ["market data too old"] = "The newest prices are more than 24 h old; run AHSync.",
  ["nothing pays"] = "No opportunity nets above 0 after fees, deposits and the chance it sells.",
  ["minimum profit"] = "Every paying move nets under the Min profit setting; lower it to see them.",
  ["every candidate is excluded"] = "Each one has a reason: none fits your gold, professions or the market right now.",
}

--- The best of the excluded rows when every one is under the minimum profit (eligibility.empty_state 6a, PF32).
---@param excluded table[]  Excluded's
---@return table|nil        The best: highest net half up, then name, then id; nil unless all are under the minimum
local function UnderMinimum(excluded)
  local best = nil
  for _, x in ipairs(excluded) do
    if x.code ~= "min_profit" then return nil end
    local net = ViewModel.RoundHalfUp(x.net)
    if best == nil or net > best.shown or (net == best.shown and (x.item < best.item
        or (x.item == best.item and x.id < best.id))) then
      best = { item = x.item, id = x.id, shown = net }
    end
  end
  return best
end

--- Why nothing is funded, the first that applies (eligibility.empty_state, SPEC §3.4D.7, PF14, PF32, UI19).
---@param result table    Reselect.Run's result
---@param snapshot table  Plan.Portfolio
---@param excluded table[] Excluded's
---@param ctx table       { liveGold, dataStale }
---@return table|nil      { title, text }; nil when something is funded
function PortfolioView.EmptyBlock(result, snapshot, excluded, ctx)
  if #result.funded > 0 then return nil end
  local reason
  local limit = PortfolioView.RiskLimit(snapshot)
  local under = UnderMinimum(excluded)
  if (ctx.liveGold or 0) <= 0 then
    reason = "no gold in hand"
  elseif snapshot.committed >= limit then
    return { title = "Nothing funded: risk budget exhausted", text = Money(snapshot.committed) .. " committed of a "
             .. Money(limit) .. " limit. New rows come back as positions sell." }
  elseif ctx.dataStale then
    reason = "market data too old"
  elseif #excluded == 0 then
    reason = "nothing pays"
  elseif under then
    return { title = "Nothing funded: none clears the " .. Money(snapshot.minProfit or 0) .. " minimum profit (best: "
             .. under.item .. ", " .. Money(under.shown) .. ")", text = PortfolioView.EMPTY_TEXTS["minimum profit"] }
  else
    reason = "every candidate is excluded"
  end
  return { title = "Nothing funded: " .. reason, text = PortfolioView.EMPTY_TEXTS[reason] }
end

--- The tab's Do next list (SPEC §3.4D.11; A107-A110): the rows ranked by DoNext, the header, the bottom line's counts
--- and what the hovers list.
---@param result table      Reselect.Run's result (this character's live selection)
---@param snapshot table    Plan.Portfolio for the market
---@param positions table[] Plan.LivePositions(charId)
---@param ctx table         { nowMs, offsetMs, lookOf, itemOf, levelsOf, liveGold, charId, skills, dataStale, mails,
---                         allActions, incoming, decisions (ViewModel.Decisions' items), minChance (percent),
---                         details (boolean) }
---@return table            { header, capital, list (DoNext.Build's), excluded, waiting, reconcile, decisions, empty,
---                         tied, positions }
function PortfolioView.Build(result, snapshot, positions, ctx)
  local rows = {}
  for _, g in ipairs(ByOpportunity(result.funded, function(rc) return rc end)) do rows[#rows + 1] = FundedRow(g.entries, ctx) end
  for _, r in ipairs(MailRows(ctx.mails or {}, ctx.allActions or {}, ctx)) do rows[#rows + 1] = r end
  local posRows, waiting, reconcile = PositionRows(positions, ctx)
  local settings = { nowMs = ctx.nowMs, minProfit = snapshot.minProfit or 0, premiumBase = snapshot.premiumBase,
                     premiumPerDay = snapshot.premiumPerDay, immediateHours = snapshot.immediateHours }
  local list = DoNext.Build(DoNext.MergePositions(rows, posRows), settings, (not ctx.details) and PortfolioView.CUT or nil,
                            (ctx.minChance or 0) / 100)
  local tied = 0
  for _, p in ipairs(positions) do tied = tied + (p.costLeft or 0) end
  local excluded = Excluded(result, ctx)
  local roomCtx = { left = result.capacityLeft or 0, liveGold = ctx.liveGold or 0 }
  for _, x in ipairs(excluded) do x.short = DoNext.ShortReason(x.reason, MoreRoom(x, roomCtx), snapshot.minProfit or 0) end
  local time = Adapter.UtcDate("%H:%M", math.floor((snapshot.snapshotMs + ctx.offsetMs) / 1000))
  return { header = { text = DoNext.HeaderLine(ctx.liveGold or 0, tied, list.total) .. " · snapshot " .. time,
                      amber = ctx.nowMs - snapshot.snapshotMs > PortfolioView.STALE_MS, hover = PortfolioView.HOVER },
           capital = PortfolioView.CapitalLine(snapshot), list = list, excluded = excluded, waiting = waiting,
           reconcile = reconcile, decisions = ctx.decisions or {}, tied = tied, positions = positions,
           empty = PortfolioView.EmptyBlock(result, snapshot, excluded, ctx),
           detailCtx = { itemOf = ctx.itemOf, skills = ctx.skills, charId = ctx.charId or "",
                         capacity = result.capacity or 0, left = result.capacityLeft or 0, offsetMs = ctx.offsetMs } }
end

local OWN_VERB = { post = "post", buy = "buy", craft = "craft", de = "disenchant" }

--- One Today row (ViewModel.Today) as a Do next row, for the tab without a snapshot (A111): due now, When "post now"
--- (a mail: "to Amaya"), its Today note and its chain's lines, "; " between them, as its Details sub-line (PlanNote); a volume-unknown
--- row has no chance, so Min chance never hides it.
---@param t table    A ViewModel.Today row
---@param ctx table  { nowMs, charId }
---@return table     A DoNext row, own = true
local function OwnRow(t, ctx)
  local chance = (t.sortChance or -1) >= 0 and not t.volumeUnknown and t.sortChance / 100 or nil
  local detail = {}
  if t.note and t.note ~= "" and t.kind ~= "mail" then detail[1] = t.note end
  for _, line in ipairs(t.notes or {}) do detail[#detail + 1] = line end
  return { rowId = t.id, charId = ctx.charId, action = t.kind, item = t.item, quality = t.quality, key = t.key,
           qty = t.units, cost = (t.spendCopper or 0) > 0 and t.spendCopper or nil,
           net = t.kind ~= "mail" and t.netCopper or nil, rankNet = t.netCopper, chance = chance, conf = t.confidence,
           readyMs = ctx.nowMs, when = t.kind == "mail" and (t.note or "mail") or ((OWN_VERB[t.kind] or t.kind) .. " now"),
           stock = false, position = false, saleText = "now", verb = t.kind, own = true,
           detail = #detail > 0 and table.concat(detail, "; ") or nil }
end

PortfolioView.NO_PLAN = "no plan from AHSync: your own options only"

--- The tab's list without a portfolio snapshot (A111): Now only, from the plan's actions due now and the addon's own
--- options, in the Do next columns and cut; the header is the Now group's total and count, with no capital numbers.
---@param today table  ViewModel.Today's result, built with Min chance 0 (the list applies it)
---@param ctx table    { nowMs, offsetMs, charId, details, minChance (percent), decisions, noPlan (boolean) }
---@return table       Build's view shape: { header, list, excluded, waiting, reconcile, decisions, detailCtx, own }
function PortfolioView.OwnBuild(today, ctx)
  local rows = {}
  for _, t in ipairs(today.rows) do rows[#rows + 1] = OwnRow(t, ctx) end
  local s = { nowMs = ctx.nowMs, minProfit = 0, premiumBase = 0, premiumPerDay = 0, immediateHours = 8 }
  local list = DoNext.Build(rows, s, (not ctx.details) and PortfolioView.CUT or nil, (ctx.minChance or 0) / 100)
  local n = #list.now.rows
  return { header = { text = "now " .. SignedMoney(list.now.total) .. " · " .. n .. (n == 1 and " action" or " actions"),
                      amber = false, hover = PortfolioView.HOVER },
           list = list, excluded = {}, waiting = {}, reconcile = {}, decisions = ctx.decisions or {}, tied = 0,
           positions = {}, own = true, right = ctx.noPlan and PortfolioView.NO_PLAN or nil,
           detailCtx = { charId = ctx.charId or "", capacity = 0, left = 0, offsetMs = ctx.offsetMs } }
end

--- A row's Details sub-line: its plan note only (D.11, A108): "buy now at today's price · sell Thu 19:00 (+4g 60s)",
--- "buy Tue 20:00 · sell Thu 19:00", "craft now · sell today 18:00"; a position's stage; a mail's chain.
---@param p table  A placed row (DoNext.Place's)
---@return string|nil
function PortfolioView.PlanNote(p)
  local r = p.row
  if r.position or r.own then return r.detail end                 -- the tab without a snapshot (A111)
  if r.action == "mail" then return nil end
  local sale = r.saleText == "now" and "sell now" or ("sell " .. r.saleText)
  if p.now and r.timed then return "buy now at today's price · " .. sale .. " (" .. SignedMoney(p.net) .. ")" end
  if r.timed then return "buy " .. r.timed.slotText .. " · " .. sale end
  return r.verb .. " now · " .. sale
end
