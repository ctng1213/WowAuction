-- Specs for addon/AHProfit/Core/Market.lua: reading MarketIntelligence.lua (SPEC §3.5, §5.1).
-- The files under tests/addon/generated/market are written by ahsync/export/market_lua.py
-- (tools/gen_lua_fixtures.py), so these specs read exactly what AHSync exports.

local Stubs = require("wow_stubs")

local EX2 = "tests/addon/generated/market/ex2.lua"
local BIG = "tests/addon/generated/market/big.lua"
local EX17 = "tests/addon/generated/market/ex17.lua"
local EX29 = "tests/addon/generated/market/ex29.lua"     -- the EX2 market under post_value "full" (sell-all M6)     -- the mockup world's K and G (tests/support/mockup_export.py)

--- Log in with a MarketIntelligence.lua loaded (or none), as WoW loads AHProfit_Data.
---@param path string|nil  A generated file, or nil for none
---@param change function|nil  Edits AHProfitMarket before the addon reads it
---@return table           AHProfit.Market
local function Boot(path, change)
  Stubs.Reset()
  _G.AHProfitMarket = nil
  if path then dofile(path) end
  if change then change(_G.AHProfitMarket) end
  Stubs.Login()
  return AHProfit.Market
end

describe("Market", function()
  it("EX2 decodes an item, its windows and its curve", function()
    local Market = Boot(EX2)
    assert_eq(Market.Problem(), nil)
    local linen = Market.Item(2589)
    assert_eq({ linen.cur, linen.curQty, linen.curAgeMin, linen.med30, linen.p10, linen.p90, linen.trend },
              { 45, 20, 60, 49, 40, 60, 0.4 })
    assert_eq({ linen.soldPerDay, linen.supply, linen.conf, linen.seasonality, linen.sellValue, linen.volumeUnknown,
                linen.chance }, { 48, 93, 86, 72, 42, false, 0.9 })
    assert_eq(linen.sellWindows, { { start = 138, hours = 4, best = 139, how = 1.12, weeks = 7 } })
    assert_eq(linen.buyWindows, {})
    local curve = Market.Curve(2589)
    assert_eq({ #curve.rows, #curve.rows[1], curve.aheadPoints[3] }, { 1, 3, 20 })     -- tooltip-only (EX19)
    assert_eq(curve.rows[1], { 0, 0.06, 0.1 })            -- row 0's columns 0, 3 and 5: (0 + c) % 50 steps of 2%
    local empty = Market.Item(6948)
    assert_eq({ empty.cur, empty.refStack, empty.volumeUnknown }, { nil, 1, true })
    assert_eq({ Market.Item(1), Market.Curve(6948) }, {})
    local generated, newest = Market.Times()
    assert_eq(newest, generated - 3600000)
  end)

  it("UI26 the age badge measures from the newest snapshot, or the export time without one", function()
    local Market = Boot(EX2)
    local generated, newest = Market.Times()
    assert_eq(Market.DataMs(), newest)
    assert_eq(Market.DataMs(), generated - 3600000)
    Market = Boot(EX2, function(file) for _, m in pairs(file.markets) do m.observationsUntil = nil end end)
    assert_eq(Market.DataMs(), Market.Times())
    assert_eq(Boot(nil).DataMs(), nil)
  end)

  it("EX29 the file says how posts are valued, which items fall and the shortlist's buyer room for each hour", function()
    local Market = Boot(EX29)
    assert_eq({ Market.Problem(), Market.PostValue() }, { nil, "full" })        -- the B row is inside the checksum
    local linen, falling = Market.Item(2589), Market.Item(2996)
    local generated = AHProfitMarket.generatedAt
    assert_eq({ linen.falling, falling.falling }, { false, true })               -- 0.4 and −1.2 % a day
    -- 48 sold a day: 16 buyers in 8 h, half of them 8 units, for each of the 24 hours from the file's hour.
    assert_eq({ Market.BuyerRoom(linen, generated), Market.BuyerRoom(linen, generated + 23 * 3600000 + 1),
                Market.BuyerRoom(linen, generated + 24 * 3600000), Market.BuyerRoom(linen, generated - 1),
                Market.BuyerRoom(falling, generated), Market.BuyerRoom(linen, nil) }, { 8, 8 })
    assert_eq(Boot(EX2).PostValue(), "full")                                    -- the default since sell-all M7
  end)

  it("FM95 a market file from before the sizing fields reads as expected, with no falling item and no buyer room", function()
    local Market = Boot(EX2, function(file)
      file.postValue = nil
      for _, m in pairs(file.markets) do m.B = nil end
    end)
    local linen = Market.Item(2589)
    assert_eq({ Market.Problem(), Market.PostValue(), linen.falling, Market.BuyerRoom(linen, 0) },
              { nil, "expected", false, nil })
  end)

  it("EX25 an item carries its level and bounds, and a shortlisted item's H row gives how for this hour", function()
    local Market = Boot(EX2)
    local linen = Market.Item(2589)
    assert_eq({ linen.level, linen.low, linen.high }, { 49, 40, 49 })          -- the ask level of its 49c medians
    local fields = "45,20,60,49,49,40,60,4,480,480,93,86,72,45,20,42,0,900,,0,,,7,,,,,,,,,49,40,49"
    assert_eq(Market.Decode(fields .. ",6;;").dataWeeks, 6, "the weeks of data behind its pattern (EX26)")
    assert_eq(Market.Decode(fields .. ";;").dataWeeks, nil, "an older file: '5 wk' without the total")
    local generatedAt = 497802 * 3600000                                         -- a Thursday 18:00 UTC
    local row = "-s-s" .. string.rep(".{", 3) .. string.rep("-s", 19)            -- 1.0 at 18 and 19, 1.1 at 20-22
    local item = { howRow = row, generatedAt = generatedAt }
    assert_eq({ Market.HowAt(item, generatedAt), Market.HowAt(item, generatedAt + 2 * 3600000 + 1),
                Market.HowAt(item, generatedAt + 5 * 3600000), Market.HowAt(item, generatedAt + 24 * 3600000),
                Market.HowAt(item, generatedAt - 1), Market.HowAt({ generatedAt = generatedAt }, generatedAt),
                Market.HowAt(item, nil) }, { 1, 1.1, 1, 1, 1, 1, 1 })
    assert_eq(Market.HowAt({ howRow = "~~", generatedAt = 0 }, 0), 8.463)      -- the packing's largest value
    assert_eq(Market.HowAt({ howRow = " s", generatedAt = 0 }, 0), 1)          -- a byte outside "#".."~": as no row
    assert_eq(linen.howRow, nil)                                                 -- EX2's Linen is not shortlisted
  end)

  it("EX20 an item's last field is its 14-day median; a file written before it has none", function()
    local Market = Boot(EX2)
    local fields = "45,20,60,49,49,40,60,4,480,0,93,86,72,42,20,42,0,900,70,0,24"
    assert_eq(Market.Decode(fields .. ",52;;").med14, 52)
    assert_eq(Market.Decode(fields .. ";;").med14, nil)
    assert_eq(Market.Decode(fields .. ",;;").med14, nil)
  end)

  it("EX21 an item's last field is its days of sales data; a file written before it has none", function()
    local Market = Boot(EX2)
    local fields = "45,20,60,49,49,40,60,4,480,0,93,86,72,42,20,42,0,900,70,0,24,52"
    assert_eq(Market.Decode(fields .. ",2;;").salesDays, 2)
    assert_eq(Market.Decode(fields .. ",7;;").salesDays, 7)
    assert_eq(Market.Decode(fields .. ",;;").salesDays, nil)
    assert_eq(Market.Decode(fields .. ";;").salesDays, nil)
  end)

  it("EX19 a tooltip-only item's one curve row is used at any hour; a shortlisted item keeps 24 rows", function()
    local Market = Boot(BIG)
    local SellProb = AHProfit.Engine.SellProb
    local tooltip, shortlisted = Market.Curve(11), Market.Curve(10)
    assert_eq({ #tooltip.rows, #tooltip.rows[1], #shortlisted.rows, #shortlisted.rows[1] }, { 1, 3, 24, 8 })
    local at = function(curve, hours)
      return SellProb.Lookup(curve.rows, curve.refreshMs, curve.refreshMs + hours * 3600000, 5, curve.aheadPoints)
    end
    assert_eq({ at(tooltip, 0), at(tooltip, 9), at(tooltip, 33) }, { tooltip.rows[1][2], tooltip.rows[1][2], tooltip.rows[1][2] })
    assert_eq({ at(shortlisted, 9) }, { SellProb.FromCurve(shortlisted.rows[10], 5) })   -- IU8 still holds
  end)

  it("EX6 reads vendor prices; a file without them has none", function()
    local Market = Boot(EX2)
    assert_eq({ Market.VendorPrice(4470), Market.VendorPrice(2320), Market.VendorPrice(2589) }, { 38, 10, nil })
    Market = Boot(EX2, function(file) file.vendor = nil end)
    assert_eq(Market.VendorPrice(4470), nil)
    Market = Boot(nil)
    assert_eq(Market.VendorPrice(4470), nil)
  end)

  it("with no MarketIntelligence.lua the addon says to run AHSync", function()
    local Market = Boot(nil)
    assert_eq(Market.Problem(), "No market data yet. Run AHSync, then /reload.")
    assert_eq({ Market.Item(2589), Market.Curve(2589), Market.Times() }, {})
  end)

  it("FM17 a file from another schema version is refused with a message, not an error", function()
    local Market = Boot(EX2, function(file) file.schemaVersion = 2 end)
    assert_eq(Market.Problem(), "Market data and addon versions differ. Update AHProfit or AHSync, then /reload.")
    assert_eq(Market.Item(2589), nil)
  end)

  it("FM34 a file from an older AHSync (export version 0 or none) has no items and says restart AHSync", function()
    for _, version in ipairs({ 0, false, 3 }) do
      local Market = Boot(EX2, function(file) file.exportVersion = version or nil end)
      assert_eq(Market.Problem(), "AHSync is older than this addon: restart AHSync, then /reload")
      assert_eq({ Market.Item(2589), Market.Curve(2589), Market.Times() }, {})
      assert_eq({ Market.Disenchantable(), Market.FlipOffers() }, { {}, {} })
    end
    local Market = Boot(EX2, function(file) file.exportVersion, file.schemaVersion = 0, 2 end)        -- schema first
    assert_eq(Market.Problem(), "Market data and addon versions differ. Update AHProfit or AHSync, then /reload.")
    Market = Boot(EX2, function(file)
      file.exportVersion, file.markets["forever.pvp.horde.us"].I[2589] = 0, "45;;"                   -- checksum last
    end)
    assert_eq(Market.Problem(), "AHSync is older than this addon: restart AHSync, then /reload")
  end)

  it("FM35 a file from a newer AHSync says to deploy the addon", function()
    local Market = Boot(EX2, function(file) file.exportVersion = 15 end)
    assert_eq({ Market.Problem(), Market.Item(2589) }, { "This addon is older than AHSync's files: run tools/deploy.py, then /reload", nil })
  end)

  it("EX17 decodes the exported candidates lazily: the funded first, then the alternatives with their reason", function()
    local Market = Boot(EX17)
    assert_eq({ Market.Problem(), Market.CandidateCount() }, { nil, 16 })
    local first = Market.Candidate(1)
    assert_eq({ first.strategy, first.key, first.qty, first.gold, first.net, first.chance, first.conf, first.funded },
              { "craft", 3486, 1, 0, 134, 0.9, 80, true })
    assert_eq({ first.inputs, first.needs, first.status }, { { { key = 2838, count = 3, source = "own" } },
                                                            { profession = "Blacksmithing", skill = 125 }, nil })
    assert_eq(Market.Candidate(1) == first, true)                   -- decoded once, then kept
    local rod = Market.Candidate(2)
    assert_eq({ rod.id, rod.char, rod.cashBasis, rod.windowEnd, rod.needs }, {
      "sell_stock:6217:Brugan-Grommash:-/-/now:1", "Brugan-Grommash", 5000, nil, nil })
    local statuses = {}
    for i = 12, 16 do statuses[#statuses + 1] = Market.Candidate(i).status or "funded" end
    assert_eq(statuses, { "funded", "liquidity", "uncertain", "profession", "risk" })
    assert_eq(Market.Candidate(17), nil)
    local runed = Market.DecodeCandidate("multistage:6218:A:6217c/-/h1:1;multistage;A;6218;1;6217:1:craft/10940:1:own+ah;"
                                         .. "3700;0;1630;900;3600000;14400000;80;Enchanting:1;")
    assert_eq({ runed.inputs[2].source, runed.sale, runed.windowEnd, runed.funded }, { "own+ah", 3600000, 14400000, true })
    assert_eq(#Market.DecodeCandidate("flip:1:A:-/now/now:1;flip;A;1;1;;5;0;2;500;;;10;;").inputs, 0)
    assert_eq(Market.DecodeCandidate("flip:1:A:-/now/now:1;flip;A;1;1;;5;0;2;500;;;10;;;7300").oppNet, 7300)   -- PF31
    assert_eq(Market.DecodeCandidate("flip:1:A:-/now/now:1;flip;A;1;1;;5;0;2;500;;;10;;").oppNet, nil)        -- older file
    local tl = Market.DecodeCandidate("buy_later:1:A:-/h1/h2:1;buy_later;A;1;30;;160800;0;55000;850;;;10;;;55000;169800")
    assert_eq({ tl.oppNet, tl.costNow }, { 55000, 169800 })                                              -- EX26
    local dep = Market.DecodeCandidate("buy_later:1:A:-/h1/h2:1;buy_later;A;1;30;;161400;0;55000;850;;;10;;;55000;169800;160800")
    assert_eq({ dep.gold, dep.goldBuys }, { 161400, 160800 })                    -- the buy alone, no 6s deposit (DN5)
    assert_eq(tl.goldBuys, nil)                                                  -- a line without it: unknown
    assert_eq(Market.DecodeCandidate("flip:1:A:-/now/now:1;flip;A;1;1;;5;0;2;500;;;10;;;7300;").costNow, nil)
  end)

  it("EX18 decodes the dependency graph: the copper chain, its reverse index and its order", function()
    local Market = Boot(EX17)
    local g = Market.Graph()
    assert_eq(g.recipes[7818], { product = 6217, yield = 1, yield1000 = 1000, reagents = { { key = 2840, count = 1 } } })
    assert_eq(#g.recipes[7421].reagents, 3)
    assert_eq({ g.uses[2840], g.disenchant, g.order }, { { 7818 }, { 6187 }, { 2770, 2840, 6187, 6217, 10938, 10940, 6218 } })
    assert_eq(Market.Graph() == g, true)
    local file = Boot(EX2)
    assert_eq({ file.Graph().order, file.CandidateCount() }, { {}, 0 })             -- a market without K or G content
    local tampered = Boot(EX17, function(f) f.markets["forever.pvp.horde.us"].G.order = "2840,2770" end)
    assert_eq({ tampered.Problem(), tampered.Graph(), tampered.Candidate(1), tampered.CandidateCount() }, {
      "Market data is damaged. Let AHSync write it again, then /reload.", nil, nil, 0 })
    local noGraph = Boot(EX2, function(f) f.markets["forever.pvp.horde.us"].G = nil end)
    assert_eq(noGraph.Graph(), nil)
  end)

  it("EX23 the cooldowns' money is read as exported, inside the checksum", function()
    local Market = Boot(EX2)
    assert_eq(Market.Cooldown(17187), { mats = 292000, net = 135500, perDay = 67750 })
    assert_eq(Market.Cooldown(17564), { mats = 30000 })
    assert_eq(Market.Cooldown(99999), nil)
    assert_eq(Market.CooldownVersion(), 1)
    local damaged = Boot(EX2, function(file) file.markets["forever.pvp.horde.us"].CD[17187] = "1;2;3" end)
    assert_eq(damaged.Problem(), "Market data is damaged. Let AHSync write it again, then /reload.")
  end)

  it("EX28 the movers rows are read as exported, inside the checksum", function()
    local Market = Boot(EX2)
    local m = Market.Movers()
    assert_eq({ m.carried, m.through, m.built, m.short.up, m.short.down, #m.up.rows, m.up.bad, #m.down.rows },
              { true, 20789, 1796288400000, "", "", 2, 0, 1 })
    assert_eq(m.up.rows[1], { key = 13463, baseline = 1466, cur = 3140, level = 3405, change = 132, extreme = 3405,
                              held = 8, firstDay = 20782, state = "rising", sold = 20832, traded = 3054, units = 3395,
                              unitsBefore = 2551, supplyUp = true, commodity = true, tags = { "Herbalism" },
                              phrase = "hold", gate = 4 })
    local mid = m.up.rows[2]
    assert_eq({ mid.cur, mid.tags, mid.supplyUp, mid.gate }, { nil, { "Monster", "Alchemy" }, false, 2 })
    assert_eq({ m.down.rows[1].change, m.down.rows[1].phrase }, { -28, "use" })
    assert_eq(Market.MoverOf(15407).down.extreme, 202797)
    assert_eq(Market.MoverOf(15407).up, nil)
    assert_eq(Market.MoverOf(2589), nil)
    local damaged = Boot(EX2, function(file) file.markets["forever.pvp.horde.us"].MV.up[1] = "1;2" end)
    assert_eq(damaged.Problem(), "Market data is damaged. Let AHSync write it again, then /reload.")
    assert_eq(damaged.Movers(), nil)
    local none = Boot(BIG).Movers()                                 -- written with no movers page staged
    assert_eq({ none.carried, #none.up.rows, #none.down.rows, none.short.up }, { false, 0, 0, "" })
  end)

  it("a movers row it can't read is skipped and counted (FM94's decode half)", function()
    local Market = Boot("tests/addon/generated/market/fm94.lua")
    local m = Market.Movers()
    assert_eq({ #m.up.rows, m.up.bad, m.up.rows[1].key, m.up.rows[2].key }, { 2, 4, 13463, 7 })
    assert_eq(Market.MoverOf(8), nil)
    assert_eq(Market.DecodeMover("13463;1466;3140;3405;132;3405;8;20782;soaring;20832;3054;3395;2551;1;c;;hold;4"), nil)
    assert_eq(Market.DecodeMover("13463;1466;3140;3405;132;3405;8;20782;rising;20832;3054;3395;2551;1;x;;hold;4"), nil)
    assert_eq(Market.DecodeMover("13463;1466;3140;3405;132;3405;8;20782;rising;20832;3054;3395;2551;2;c;;hold;4"), nil)
  end)

  it("a damaged file fails its checksum", function()
    local Market = Boot(EX2, function(file) file.markets["forever.pvp.horde.us"].I[2589] = "45;;" end)
    assert_eq(Market.Problem(), "Market data is damaged. Let AHSync write it again, then /reload.")
  end)

  it("S12 a character the file doesn't name uses the only market of its faction", function()
    local Market = Boot(EX2, function(file) file.charMarkets = {} end)
    assert_eq(Market.Item(2589).cur, 45)
    Stubs.Reset()
    _G.AHProfitMarket = nil
    dofile(EX2)
    AHProfitMarket.charMarkets = {}
    Stubs.world.player.faction = "Alliance"
    Stubs.Login()
    assert_eq(AHProfit.Market.Problem(), "No market data for this character's realm. Check AHSync's Status page.")
  end)

  it("A3 a 20,000-item file loads in Lua 5.1 and decodes lazily from a small cache", function()
    local Market = Boot(BIG)
    assert_eq(Market.Problem(), nil)
    Market.CACHE_LIMIT = 2
    assert_eq({ Market.Item(1).cur, Market.Item(2).cur, Market.Item(20000).cur }, { 2, 3, 20000 % 997 + 1 })
    assert_eq(Market.Item(1).cur, 2)                       -- decoded again after the cache started over
    assert_eq({ #Market.Curve(10).rows[1], #Market.Curve(11).rows[1] }, { 8, 3 })   -- every 10th is shortlisted
    Market.CACHE_LIMIT = 500
  end)

  it("A101 an item's price is read without decoding it, and a curve is decoded once", function()
    local Market = Boot(EX2)
    local decoded, Decode = 0, Market.Decode
    Market.Decode = function(text) decoded = decoded + 1; return Decode(text) end
    assert_eq({ Market.Cur(2589), Market.Cur(6948), Market.Cur(1), decoded }, { 45, nil, nil, 0 })
    assert_eq({ Market.Item(2589).cur, Market.Cur(2589), decoded }, { 45, 45, 1 })      -- the cached item's, once decoded
    local curves, DecodeCurve = 0, AHProfit.Engine.SellProb.DecodeCurve
    AHProfit.Engine.SellProb.DecodeCurve = function(...) curves = curves + 1; return DecodeCurve(...) end
    local curve = Market.Curve(2589)
    assert_eq({ rawequal(Market.Curve(2589), curve), curves }, { true, 1 })
    AHProfit.Engine.SellProb.DecodeCurve = DecodeCurve
  end)
end)
