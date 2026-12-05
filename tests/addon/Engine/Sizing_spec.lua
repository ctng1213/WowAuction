-- Specs for addon/AHProfit/Engine/Sizing.lua: the shared sizing scenarios (tests/scenarios/sizing.json: SZ1, SZ2,
-- SZ4-SZ7) and LP1's generated cases, the same numbers as tests/ahsync/engine/test_sizing.py.

local Stubs = require("wow_stubs")

--- A JSON null from the generated fixtures as nil.
---@param v any
---@return any
local function Value(v)
  if v == JSON_NULL then return nil end
  return v
end

--- Boot the engine module the scenarios use.
---@return table  AHProfit.Engine.Sizing
local function Boot()
  Stubs.Reset()
  Stubs.LoadAddon({ "Core/Adapter.lua", "Engine/Fees.lua", "Engine/Sizing.lua" })
  return AHProfit.Engine.Sizing
end

--- Run one scenario's or case's call, a ladder as { hours, relists } pairs (as the JSON holds it).
---@param Sizing table
---@param call string   The Python function's name
---@param a table       Its arguments
---@return any
local function Run(Sizing, call, a)
  if call == "buyer_cap" then return Sizing.BuyerCap(a.window_buyers, a.below, a.share) end
  if call == "both_caps" then return Sizing.BothCaps(a.buyer, a.liquidity) end
  if call == "full_post" then return Sizing.FullPost(a.units, a.price, a.relists, a.deposit_24h) end
  if call == "relist_gate" then
    return Sizing.RelistGate(a.units, a.price, a.deposit_24h, a.fallback, a.max_relists, a.margin)
  end
  local out = {}
  for i, rung in ipairs(Sizing.Ladder(a.first_hours, a.max_relists)) do out[i] = { rung.hours, rung.relists } end
  return out
end

describe("Sizing shared scenarios", function()
  for _, s in ipairs(dofile("tests/addon/generated/sizing.lua")) do
    it(s.id .. " " .. s.name, function()
      assert_eq(Run(Boot(), s.call, s.args), s.expect, s.why)
    end)
  end
end)

describe("Sizing LP1: identical to Python on generated cases", function()
  it("LP1 Python and Lua give identical results for sizing", function()
    local Sizing = Boot()
    local data = dofile("tests/addon/generated/properties/sizing.lua")
    for i, case in ipairs(data.cases) do
      local ok, err = pcall(assert_eq, Run(Sizing, case.call, case.args), Value(case.result))
      if not ok then error(string.format("seed %d case %d (%s): %s", data.seed, i, case.call, tostring(err))) end
    end
  end)
end)
