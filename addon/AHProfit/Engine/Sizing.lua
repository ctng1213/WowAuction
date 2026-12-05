-- Engine/Sizing.lua: full value and sizing, what a post brings when every unit sells and how many units to post so
-- they do (SPEC §3.3.2 Full value and sizing). Port of the arithmetic of ahsync/engine/sizing.py; keep the two
-- formula-for-formula identical (CLAUDE.md). The buyers themselves (sizing.buyers, which reads the price acceptance)
-- are not ported: the market file carries each shortlisted item's buyer room per start hour (EX29).

local AHProfit = AHProfit
AHProfit.Engine = AHProfit.Engine or {}
local Fees = AHProfit.Engine.Fees

local Sizing = {}
AHProfit.Engine.Sizing = Sizing

Sizing.RELIST_HOURS = 24      -- a relist is a 24 h auction
Sizing.DUST = 1e-9            -- float dust a whole-unit floor ignores: 16 buyers summed as 15.999… still cap 8

--- Units you may post so that you'd still expect all of them to sell (SPEC §3.3.2, SZ1, SZ2).
---@param windowBuyers number  Buyers in the window at the post's price, units
---@param below number         Units listed at or under the price, your own already planned included
---@param share number         buyer_share (config)
---@return number              max(0, floor(share × buyers − below + DUST)) units
function Sizing.BuyerCap(windowBuyers, below, share)
  return math.max(0, math.floor(share * windowBuyers - below + Sizing.DUST))
end

--- The units a post may take under full value: the smaller of the buyer cap and the liquidity cap (P2, SZ4).
---@param buyer number      BuyerCap's units
---@param liquidity number  The liquidity cap, its one-stack floor a ceiling only
---@return number           min(buyer, liquidity), never below 0
function Sizing.BothCaps(buyer, liquidity)
  return math.max(0, math.min(buyer, liquidity))
end

--- The relist ladder for held stock: the post's own window, then one 24 h post, then 24 h relisted (P4, SZ5).
---@param firstHours number   Hours of the post's own window
---@param maxRelists number   max_relists (config)
---@return table[]            { hours, relists } rungs in order: (firstHours, 0), then (24 × k, k − 1) for
---                           k = 1 … maxRelists + 1, leaving out a span no longer than the first
function Sizing.Ladder(firstHours, maxRelists)
  local rungs = { { hours = firstHours, relists = 0 } }
  for k = 1, maxRelists + 1 do
    if Sizing.RELIST_HOURS * k > firstHours then
      rungs[#rungs + 1] = { hours = Sizing.RELIST_HOURS * k, relists = k - 1 }
    end
  end
  return rungs
end

--- What a post brings when every unit sells, its relists' lost deposits taken off (SPEC §3.3.2, SZ7).
---@param units number       Units posted
---@param price number       Unit price, copper
---@param relists number     24 h relists planned before the sale
---@param deposit24h number  The deposit of one 24 h auction of these units, copper
---@return number            units × price × (1 − cut) − relists × deposit24h, float copper
function Sizing.FullPost(units, price, relists, deposit24h)
  return units * price * (1 - Fees.AH_CUT) - relists * deposit24h
end

--- Whether a relist rung still pays by a clear margin after every deposit it could lose (P5, SZ6).
---@param units number       Units posted
---@param price number       Unit price, copper
---@param deposit24h number  One 24 h auction's deposit for them, copper
---@param fallback number    Value of one unsold unit (vendor or DE), float copper
---@param maxRelists number  max_relists: all of them are charged, whatever the rung
---@param margin number      relist_margin, a share of the sale
---@return boolean           sale − maxRelists × deposit − units × fallback ≥ margin × sale, sale = units × price × 0.95
function Sizing.RelistGate(units, price, deposit24h, fallback, maxRelists, margin)
  local sale = units * price * (1 - Fees.AH_CUT)
  return sale - maxRelists * deposit24h - units * fallback >= margin * sale
end
