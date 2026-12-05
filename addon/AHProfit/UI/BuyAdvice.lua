-- UI/BuyAdvice.lua: the plan's advice on when to buy a mat, as the Craft tab, the Portfolio tab and the AH panel's
-- Shopping list show it (SPEC §3.4B timed buys, §4.3; A126-A128). Lua twin of the timed-buy texts in
-- ahsync/engine/plan_chains.py (advice_line, wait_when, target_cells). "Now" is the item's live price: the last scan's
-- cheapest ask, else the market file's (look.now); a price at or under the target reads as a normal buy (A127). Split
-- from UI/ViewModel.lua for size (plan C7); it adds to the same AHProfit.ViewModel table and does no other arithmetic.

local AHProfit = AHProfit
local ViewModel = AHProfit.ViewModel

local GIVE_UP_DAYS = 3        -- engine.buy_timing.GIVE_UP_HOURS ÷ 24

--- Whether a mat buy still waits for its target (plan_chains.waits; A127).
---@param a table             A decoded plan action: timing ("w" | "g" | nil), limit (copper each)
---@param now number|nil      The mat's price now, copper each; nil when unknown (it still waits)
---@return boolean            True when it waits and the price now is above the target or unknown
function ViewModel.Waits(a, now)
  return a.timing == "w" and a.limit ~= nil and (now == nil or now > a.limit)
end

--- How often a waiting mat came back to its target (plan_chains.evidence_text, TB13).
---@param reached number|nil  Dear spells that came back in the last 7 days; nil or 0 when none was counted
---@param waitH number|nil    Their median length, hours
---@return string|nil         "reached 6 times in the last 7 days, usually within 5 h"; nil when none was counted
local function Evidence(reached, waitH)
  if not reached or reached == 0 or not waitH then return nil end
  if reached == 1 then return "reached once in the last 7 days, within " .. waitH .. " h" end
  return "reached " .. reached .. " times in the last 7 days, usually within " .. waitH .. " h"
end

--- A waiting buy's words: the Portfolio row's When (D124) and the start of its line (plan_chains.wait_when).
---@param name string         The mat's name, with its units for a line ("20 Thick Leather")
---@param limit number        Its target, copper each
---@param now number|nil      Its price now, copper each; nil when unknown
---@return string             "buy Thick Leather at or under 1g 20s (now 1g 35s)"
function ViewModel.WaitWhen(name, limit, now)
  return "buy " .. name .. " at or under " .. ViewModel.Money(limit) .. (now and (" (now " .. ViewModel.Money(now) .. ")") or "")
end

--- A mat buy as a line under its craft, with the plan's advice on when to buy it (plan_chains.advice_line, A126).
---@param a table             A decoded plan buy: qty, price, vendor, limit, timing, reached, waitH, stockUses
---@param name string         The mat's name
---@param now number|nil      Its live price, copper each (look.now); nil when unknown
---@return string             "also buy 3 Arcane Crystal for the next 3 uses · 99g"; "buy 20 Thick Leather at or under
---                           1g 20s (now 1g 35s) · reached 6 times …"; "buy 20 Thick Leather now · not at or under 1g 20s
---                           in 3 days"; else ViewModel.BuyLine's
function ViewModel.AdviceLine(a, name, now)
  local line, evidence = ViewModel.AdviceParts(a, name, now)
  return evidence and (line .. " · " .. evidence) or line
end

--- AdviceLine's two parts, for a list whose note lines do not wrap (the Craft tab, 560 px: UI35).
---@param a table             As AdviceLine
---@param name string
---@param now number|nil
---@return string, string|nil The line without its evidence; the evidence ("reached 6 times …"), or nil
function ViewModel.AdviceParts(a, name, now)
  local cost = (a.price or 0) * a.qty
  if a.stockUses and a.stockUses > 0 then
    local uses = a.stockUses == 1 and "the next use" or ("the next " .. a.stockUses .. " uses")
    return "also buy " .. a.qty .. " " .. name .. " for " .. uses .. " · " .. ViewModel.Money(cost), nil
  end
  if ViewModel.Waits(a, now) then
    return ViewModel.WaitWhen(a.qty .. " " .. name, a.limit, now), Evidence(a.reached, a.waitH)
  end
  if a.timing == "g" and a.limit then
    return "buy " .. a.qty .. " " .. name .. " now · not at or under " .. ViewModel.Money(a.limit) .. " in "
      .. GIVE_UP_DAYS .. " days", nil
  end
  return ViewModel.BuyLine(a.qty, name, a.vendor, cost), nil
end

ViewModel.TARGET_HOVER = "Profit if the waiting mats are bought at their target price. Today's prices give "

--- A chain's first buy that still waits at its mat's live price.
---@param chain table[]       The chain's actions
---@param lookOf function     key -> look (look.now)
---@return table|nil, number|nil  The buy and its mat's live price; nil when none waits
local function FirstWaiting(chain, lookOf)
  for _, a in ipairs(chain) do
    if a.kind == "buy" then
      local now = lookOf(a.key).now
      if ViewModel.Waits(a, now) then return a, now end
    end
  end
  return nil, nil
end

--- A craft's second profit and its hover, while one of its chain's buys still waits at today's live price
--- (plan_chains.target_cells; A126, A127: hidden once the live price reaches the target).
---@param craft table         The chain's craft: netTarget (copper) or nil
---@param chain table[]       Its chain's actions
---@param net number          Its profit at today's prices, copper (float)
---@param lookOf function     key -> look (look.now: the live price)
---@return string|nil, string|nil  "+5g 10s at the target", "Profit if … Today's prices give +2g 10s."; nil, nil
function ViewModel.TargetCells(craft, chain, net, lookOf)
  if not (craft.netTarget and FirstWaiting(chain, lookOf)) then return nil, nil end
  return ViewModel.SignedMoney(craft.netTarget) .. " at the target", ViewModel.TARGET_HOVER .. ViewModel.SignedMoney(net) .. "."
end

--- The plan's crafts whose mats wait, by product, for the Portfolio tab's rows (D124's When and second profit).
---@param actions table[]     This character's plan actions
---@param lookOf function     key -> look (look.now)
---@return table              Product key -> { when = "buy Thick Leather at or under 1g 20s (now 1g 35s)", target }
---                           for each craft whose chain has a buy still waiting at the live price
function ViewModel.TimedCrafts(actions, lookOf)
  local chains, out = {}, {}
  for _, a in ipairs(actions) do
    local id = a.parent or a.id
    chains[id] = chains[id] or {}
    table.insert(chains[id], a)
  end
  for _, a in ipairs(actions) do
    local buy, now = nil, nil
    if a.kind == "craft" and a.netTarget then buy, now = FirstWaiting(chains[a.parent or a.id], lookOf) end
    if buy then
      out[a.key] = { when = ViewModel.WaitWhen(lookOf(buy.key).name, buy.limit, now),
                     target = ViewModel.SignedMoney(a.netTarget) .. " at the target" }
    end
  end
  return out
end
