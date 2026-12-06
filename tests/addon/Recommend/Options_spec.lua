-- Specs for addon/AHProfit/Recommend/Options.lua: the addon's own sell options (SPEC §4.0, A15-A18).

local Stubs = require("wow_stubs")

local NOW = 1760000000000
local LINEN = { postPrice = 45, sellValue = 42, chance = 0.9 }

--- Boot the addon and return its options module.
---@return table
local function Boot()
  Stubs.Reset()
  Stubs.Login()
  return AHProfit.Options
end

--- Market data by key for these specs.
---@param items table  key -> item
---@return function
local function ItemsOf(items) return function(key) return items[key] end end

--- A merchant price lookup.
---@param prices table  key -> copper
---@return function
local function VendorOf(prices) return function(key) return prices[key] end end

--- A Sell / Crafts context over fixed market data, no live book.
---@param planned table  key -> true
---@param items table    key -> market item
---@param prices table   key -> merchant price
---@return table
local function Ctx(planned, items, prices)
  return { planned = planned, itemOf = ItemsOf(items), vendorOf = VendorOf(prices), levelsOf = function() return nil end,
           nowMs = NOW, charId = "Amaya-Grommash" }
end

--- A product under the file's "full" rule: 60 sold a day, its B row 10 units now and 0 the next hour (EX29).
---@param extra table|nil  Fields to set on it; false clears one
---@return table
local function FullItem(extra)
  local item = { postPrice = 45, sellValue = 42, chance = 0.9, level = 49, low = 40, high = 49, refStack = 20,
                 soldPerDay = 60, buyerRow = "10" .. string.rep(",0", 23), generatedAt = NOW }
  for k, v in pairs(extra or {}) do
    if v == false then item[k] = nil else item[k] = v end
  end
  return item
end

--- Boot with the market file's plan valued in full (Market.PostValue, EX29).
---@return table  AHProfit.Options
local function BootFull()
  local Options = Boot()
  AHProfit.Market.PostValue = function() return "full" end
  return Options
end

describe("Options", function()
  it("A122 the live reprice under full value posts what the buyers take, less what sits at or under its price", function()
    local Options = BootFull()
    local live = Options.Reprice(FullItem(), { { price = 40, units = 20 } }, nil, 3, NOW)
    assert_eq({ live.postPrice, live.ahead }, { 39, 0 })                       -- 39c undercuts the 40c listing
    local row = Options.SellOne(2589, 25, live, 3, NOW, "Amaya-Grommash")
    assert_eq({ row.qty, math.floor(row.net * 100 + 0.5), row.price }, { 10, 37050, 39 })   -- 10 × 39 × 0.95 = 370.5
    assert_eq(Options.FullRoom(live, 12, 0, NOW), 0)                            -- 12 at or under: 10 − 12, never below 0
    assert_eq(Options.FullRoom(live, 4, 3, NOW), 3)                             -- 10 − 4 − your 3
    assert_eq(Options.SellOne(2589, 25, live, 3, NOW + 3600000, "Amaya-Grommash"), nil)   -- no buyers: the units wait
    local merchant = Options.SellOne(2589, 25, live, 40, NOW + 3600000, "Amaya-Grommash")    -- 40c beats 39 × 0.95
    assert_eq({ merchant.kind, merchant.qty, merchant.net }, { "vendor", 25, 1000 })
    local later = Options.SellOne(2589, 25, live, 3, NOW + 25 * 3600000, "Amaya-Grommash")   -- past the row: expected
    assert_eq({ later.qty, math.floor(later.net + 0.5) }, { 25, math.floor(25 * live.sellValue + 0.5) })
    local unknown = Options.SellOne(2589, 25, FullItem({ soldPerDay = false }), 3, NOW, "Amaya-Grommash")
    assert_eq({ unknown.qty, unknown.net }, { 1, 45 * 0.95 })                   -- no sales rate: one unit (decision 5)
  end)

  it("A123 the addon's craft cap under full value takes the smaller of the buyers and the liquidity cap", function()
    local Options = BootFull()
    local one = { yieldMin = 1, yieldMax = 1 }
    local rod = FullItem({ postPrice = 4001, supply = 100, refStack = 1 })
    assert_eq({ Options.CraftCap(one, rod, 0, NOW), Options.CraftCap(one, rod, 3, NOW),          -- min(10, 50); 7
                Options.CraftCap(one, FullItem({ supply = false, typicalSupply = false }), 0, NOW),  -- buyers alone
                Options.CraftCap(one, FullItem({ soldPerDay = false, supply = 100, refStack = 1 }), 0, NOW),  -- one
                Options.CraftCap(one, rod, 0, NOW + 3600000) }, { 10, 7, 10, 1, 0 })
    local net = Options.ProductNet(one, rod, 100, true)
    assert_eq(math.floor(net(10) * 10 + 0.5), 380095)                          -- 10 × 4001 × 0.95 = 38009.5
    AHProfit.Market.PostValue = function() return "expected" end
    assert_eq(Options.CraftCap(one, rod, 0, NOW), 50)                           -- the liquidity cap alone, as before
  end)

  it("A124 a falling item in the addon keeps the expected value and the liquidity cap", function()
    local Options = BootFull()
    local falling = FullItem({ falling = true, supply = 100, refStack = 1 })
    assert_eq({ Options.UnitValue(falling), Options.FullRoom(falling, 0, 0, NOW),
                Options.CraftCap({ yieldMin = 1, yieldMax = 1 }, falling, 0, NOW) }, { 42, nil, 50 })
    local row = Options.SellOne(2589, 25, falling, 3, NOW, "Amaya-Grommash")
    assert_eq({ row.qty, row.net }, { 25, 25 * 42 })
    assert_eq(Options.UnitValue(FullItem()), 45 * 0.95)                         -- one that isn't: in full
  end)

  it("FM95 without a full-value file every option reads as before", function()
    local Options = Boot()                                                       -- no file: "expected"
    local item = FullItem({ supply = 100, refStack = 1 })
    assert_eq({ Options.UnitValue(item), Options.FullRoom(item, 0, 0, NOW),
                Options.CraftCap({ yieldMin = 1, yieldMax = 1 }, item, 0, NOW),
                Options.SellOne(2589, 25, item, 3, NOW, "Amaya-Grommash").qty }, { 42, nil, 50, 25 })
  end)

  it("A15 what you carry gets the addon's own row when AHSync has no plan for it", function()
    local Options = Boot()
    local units = Options.Units({ { key = 2589, qty = 15, bound = false }, { key = 2589, qty = 5, bound = false } })
    local rows = Options.Sell(units, Ctx({}, { [2589] = LINEN }, { [2589] = 3 }))
    assert_eq(rows, { { id = "own:2589", kind = "post", key = 2589, qty = 20, price = 45, net = 840, chance = 90, at = NOW,
                        status = "pending", char = "Amaya-Grommash", own = true, duration = 8,   -- A56
                        ownNote = "post now · AHSync has no plan for it" } })
  end)

  it("A16 items the plan already covers get no own row", function()
    local Options = Boot()
    local rows = Options.Sell({ [2589] = 20, [2840] = 6 },
                              Ctx({ [2589] = true }, { [2589] = LINEN, [2840] = { postPrice = 500, sellValue = 470 } }, {}))
    assert_eq({ #rows, rows[1].key, rows[1].net, rows[1].chance }, { 1, 2840, 2820, nil })
  end)

  it("A17 a merchant that pays more than posting wins", function()
    local Options = Boot()
    local rows = Options.Sell({ [3300] = 7 }, Ctx({}, { [3300] = { postPrice = 10, sellValue = 9 } }, { [3300] = 12 }))
    assert_eq({ rows[1].kind, rows[1].price, rows[1].net, rows[1].chance }, { "vendor", 12, 84, nil })
  end)

  it("A18 bound items, items without market data and items nobody pays for get no row", function()
    local Options = Boot()
    local units = Options.Units({ { key = 6948, qty = 1, bound = true }, { key = 4306, qty = 10, bound = false },
                                  { key = 1, qty = 1, bound = false } })
    local rows = Options.Sell(units, Ctx({}, { [6948] = LINEN, [1] = { postPrice = 5, sellValue = 0 } }, {}))
    assert_eq(rows, {})
  end)

  it("A19 a live scan re-prices what you carry from its cheapest listing and the curve", function()
    local Options = Boot()
    local item = { postPrice = 45, sellValue = 42, chance = 0.9, level = 49, low = 40, high = 49, refStack = 20 }
    local rows = {}
    for r = 1, 24 do rows[r] = { 0.8, 0.8, 0.8 } end
    local curve = { rows = rows, aheadPoints = { 0, 5, 20 }, refreshMs = NOW - 3 * 3600000 }
    local live = Options.Reprice(item, { { price = 40, units = 20 }, { price = 45, units = 40 } }, curve, 3, NOW)
    assert_eq({ live.postPrice, live.chance, live.live, item.postPrice }, { 39, 0.8, true, 45 })
    local row = Options.SellOne(2589, 20, live, 3, NOW, "Amaya-Grommash")
    assert_eq({ math.floor(row.net * 10 + 0.5), row.chance, row.ownNote },
              { 6024, 80, "post now at the live price · AHSync has no plan for it" })   -- 602.4c
    assert_eq(Options.Reprice({ chance = 0.5 }, {}, nil, 0, NOW).postPrice, nil)        -- nothing to price by
    assert_eq(Options.Reprice({ level = 49, low = 40, high = 49, refStack = 1, chance = 0.5 }, {}, nil, 0, NOW).postPrice, 49)
  end)

  it("A67 with volume unknown and no curve, a live re-price uses the default chance for its position", function()
    local Options = Boot()
    local item = { postPrice = 45, sellValue = 20, chance = 0.25, level = 49, low = 40, high = 49, refStack = 20, volumeUnknown = true }
    local live = Options.Reprice(item, { { price = 40, units = 20 } }, nil, 3, NOW)
    assert_eq({ live.postPrice, live.chance }, { 39, 0.5 })                       -- 39c ≤ 40c: the cheapest
    local empty = Options.Reprice(item, {}, nil, 3, NOW)
    assert_eq({ empty.postPrice, empty.chance }, { 49, 0.5 })                     -- nothing listed: the level
    local known = Options.Reprice({ level = 49, low = 40, high = 49, refStack = 20, chance = 0.7 }, { { price = 40, units = 20 } }, nil, 3, NOW)
    assert_eq(known.chance, 0.7)                                                   -- no curve, volume known: the file's
    assert_eq(AHProfit.Engine.SellProb.DefaultChance(51, 50, 0.25, 0.5), 0.25)    -- someone cheaper
  end)

  it("A2 planned buys a live scan shows gone, or above their price, are dropped", function()
    local Options = Boot()
    local levels = { [2589] = { { price = 45, units = 20 } }, [4306] = {} }
    local actions = { { kind = "buy", key = 2589, qty = 20, price = 38 }, { kind = "buy", key = 4306, qty = 5, price = 70 },
                      { kind = "buy", key = 2840, qty = 1, price = 500 }, { kind = "post", key = 2589, qty = 20, price = 55 } }
    local kept, gone = Options.WithoutGoneBuys(actions, function(key) return levels[key] end)
    assert_eq({ #kept, gone, kept[1].key, kept[2].kind }, { 2, 2, 2840, "post" })      -- 2840: no newer scan
  end)

  it("A9 the addon offers crafts from your own mats, or from the AH, with the desktop's profit", function()
    local Options = Boot()
    local rod = { spell = 2663, product = 6217, yieldMin = 1, yieldMax = 1, reagents = { { 2840, 2 } }, crafters = 1 }
    local items = { [6217] = { postPrice = 4000, chance = 1 }, [2840] = { sellValue = 950 } }
    local rows, reserved = Options.Crafts({ rod }, { [2840] = 6 }, Ctx({}, items, {}))
    assert_eq({ rows[1].kind, rows[1].key, rows[1].qty, rows[1].net, rows[1].chance, rows[1].ownSource, reserved[2840] },
              { "craft", 6217, 3, 5700, 100, "Owned", 6 })                         -- C1: 3 x (38s - 19s)
    assert_eq(AHProfit.ViewModel.OwnCraftNote(rows[1]), "from your own mats · AHSync has no plan for it")
    items[2840] = { sellValue = 950, cur = 1000, curQty = 6 }
    rows = Options.Crafts({ rod }, {}, Ctx({}, items, {}))
    assert_eq({ rows[1].net, rows[1].ownSource, AHProfit.ViewModel.OwnCraftNote(rows[1]) },
              { 5400, "AH", "mats from the AH: 60s · AHSync has no plan for it" })   -- C2
    items[2840].curQty = 2                                                         -- C3: 4 owned, 2 on the AH
    rows = Options.Crafts({ rod }, { [2840] = 4 }, Ctx({}, items, {}))
    assert_eq({ rows[1].net, AHProfit.ViewModel.OwnCraftNote(rows[1]) },
              { 5600, "your mats topped up from the AH: 20s · AHSync has no plan for it" })
  end)

  it("CD42 the catalog gives a transmute its cooldown and group: one transmute an alchemist, none while it cools", function()
    local Options = Boot()
    local db, me = { knownRecipes = { ["Amaya-Grommash"] = "17187,1317279,2663" }, recipes = { Alchemy = {
      [17187] = { product = 12360, yieldMin = 1, yieldMax = 1, reagents = "12359,1;12363,1" },
      [1317279] = { product = 251290, yieldMin = 1, yieldMax = 1, reagents = "248819,1;251291,1" } },
      Blacksmithing = { [2663] = { product = 6217, yieldMin = 1, yieldMax = 1, reagents = "2840,2" } } } }, "Amaya-Grommash"
    local recipes = Options.KnownRecipes(db, me, NOW)
    local seen = {}
    for _, r in ipairs(recipes) do seen[#seen + 1] = { r.spell, r.cooldown, r.cooldownKey } end
    assert_eq(seen, { { 2663, nil, nil }, { 17187, 172800, "transmute" }, { 1317279, 172800, "transmute" } },
              "the client reports no cooldown: the addon's catalog fills it, Legionite in Arcanite's group (CD40)")
    local items = { [12360] = { postPrice = 450000, chance = 1 }, [251290] = { postPrice = 300000, chance = 1 },
                    [12359] = { sellValue = 1000 }, [12363] = { sellValue = 1000 }, [248819] = { sellValue = 1000 },
                    [251291] = { sellValue = 1000 } }
    local units = { [12359] = 5, [12363] = 5, [248819] = 5, [251291] = 5 }
    local rows = Options.Crafts({ recipes[2], recipes[3] }, units, Ctx({}, items, {}))
    assert_eq({ #rows, rows[1].key, rows[1].qty }, { 1, 12360, 1 },
              "one transmute in all, the better (Arcanite), once: the 5 mats would make 5 of each without the cooldown")
    db.cooldowns = { [me] = "17187," .. (NOW + 86400000) .. ",c," .. (NOW - 1000) }      -- Arcanite used: the group cools
    seen = {}
    for _, r in ipairs(Options.KnownRecipes(db, me, NOW)) do seen[#seen + 1] = r.spell end
    assert_eq(seen, { 2663 }, "both transmutes left out until tomorrow; the rod has no cooldown")
    db.cooldowns = { [me] = "17187," .. (NOW - 1000) .. ",c," .. (NOW - 90000000) }      -- ready again
    assert_eq(#Options.KnownRecipes(db, me, NOW), 3)
  end)

  it("A27 each known recipe that pays is costed on its own against what you carry", function()
    local Options = Boot()
    local rod = { spell = 2663, product = 6217, yieldMin = 1, yieldMax = 1, reagents = { { 2840, 2 } }, crafters = 1 }
    local belt = { spell = 3755, product = 4240, yieldMin = 1, yieldMax = 1, reagents = { { 2589, 6 } }, crafters = 1 }
    local items = { [6217] = { postPrice = 4000, chance = 1 }, [2840] = { sellValue = 950, cur = 1000, curQty = 2 },
                    [4240] = { postPrice = 100, chance = 1 }, [2589] = { sellValue = 42 } }
    local units = { [2840] = 4, [2589] = 20 }
    local rows = Options.CraftOptions({ belt, rod }, units, Ctx({}, items, {}))
    assert_eq(#rows, 1)                                                -- the belt loses money: left out
    assert_eq({ rows[1].key, rows[1].crafts, rows[1].matGold, rows[1].profit, rows[1].source, rows[1].ownedUsed[2840],
                rows[1].bought[2840] }, { 6217, 3, 2000, 5600, "Mixed", 4, 2 })   -- C3
    assert_eq(units[2840], 4)                                          -- what you carry is not used up
    local twin = { spell = 2664, product = 6217, yieldMin = 1, yieldMax = 1, reagents = { { 2840, 2 } }, crafters = 1 }
    rows = Options.CraftOptions({ twin, rod }, units, Ctx({}, items, {}))
    assert_eq({ rows[1].spell, rows[2].spell }, { 2663, 2664 })       -- equal profit: by spell
  end)

  it("A30 crafts stop at the product's liquidity cap; without supply data there is none", function()
    local Options = Boot()
    local two = { yieldMin = 1, yieldMax = 3 }
    assert_eq({ Options.CraftCap({ yieldMin = 1, yieldMax = 1 }, { supply = 14, refStack = 1 }),
                Options.CraftCap(two, { supply = 14, refStack = 1 }),         -- 7 units ÷ 2 a craft
                Options.CraftCap({ yieldMin = 1, yieldMax = 1 }, { supply = 1, refStack = 20 }),   -- one stack
                Options.CraftCap(two, { supply = 0 }), Options.CraftCap(two, {}), Options.CraftCap(two, nil) },
              { 7, 3, 20, 1, nil, nil })
    -- A36: what you hold counts against it.
    assert_eq({ Options.CraftCap({ yieldMin = 1, yieldMax = 1 }, { supply = 6, refStack = 1 }, 1),
                Options.CraftCap({ yieldMin = 1, yieldMax = 1 }, { supply = 6, refStack = 1 }, 3) }, { 2, 0 })
  end)

  it("R33 the craft cap counts your listed units as yours, not others' supply", function()
    local Options = Boot()
    local one = { yieldMin = 1, yieldMax = 1 }
    -- R31's Linen: 93 listed, 30 of them yours: max(20, floor(0.5 × 63)) = 31, less your 30 (before: 46 − 30 = 16)
    assert_eq({ Options.CraftCap(one, { supply = 93, refStack = 20 }, 30, nil, 30),
                Options.CraftCap(one, { supply = 93, refStack = 20 }, 30),               -- listed unknown: as before
                Options.CraftCap(one, { typicalSupply = 50, refStack = 20 }, 30, nil, 30) },   -- no listing: max(20, 25)
              { 1, 16, 0 })
  end)

  it("A102 Today's crafts evaluate a recipe again only after a pick used one of its mats", function()
    local Options = Boot()
    local rod = { spell = 2663, product = 6217, yieldMin = 1, yieldMax = 1, reagents = { { 2840, 2 } }, crafters = 1 }
    local pants = { spell = 2662, product = 2852, yieldMin = 1, yieldMax = 1, reagents = { { 2840, 2 } }, crafters = 1 }
    local bolt = { spell = 2963, product = 2996, yieldMin = 1, yieldMax = 1, reagents = { { 2589, 2 } }, crafters = 1 }
    local items = { [6217] = { postPrice = 4000, chance = 1 }, [2852] = { postPrice = 3000, chance = 1 },
                    [2996] = { postPrice = 500, chance = 1 }, [2840] = { sellValue = 950 }, [2589] = { sellValue = 10 } }
    local Craft, calls = AHProfit.Engine.Craft, 0
    local Option = Craft.Option
    Craft.Option = function(...) calls = calls + 1; return Option(...) end
    local rows = Options.Crafts({ rod, pants, bolt }, { [2840] = 6, [2589] = 10 }, Ctx({}, items, {}))
    Craft.Option = Option
    assert_eq({ #rows, rows[1].key, rows[1].qty, rows[2].key, rows[2].qty }, { 2, 6217, 3, 2996, 5 })
    -- 3 on the first pass; the rod took the bars, so only the pants again (the bolt kept); nothing after the bolt
    assert_eq(calls, 4)
  end)

  it("A20 a mat a craft uses is not also offered for sale", function()
    local Options = Boot()
    local rod = { spell = 2663, product = 6217, yieldMin = 1, yieldMax = 1, reagents = { { 2840, 2 } }, crafters = 1 }
    local ctx = Ctx({}, { [6217] = { postPrice = 4000, chance = 1 }, [2840] = { postPrice = 1000, sellValue = 950 } }, {})
    local _, reserved = Options.Crafts({ rod }, { [2840] = 7 }, ctx)
    ctx.reserved = reserved
    local rows = Options.Sell({ [2840] = 7 }, ctx)
    assert_eq({ #rows, rows[1].key, rows[1].qty }, { 1, 2840, 1 })                  -- 6 crafted, 1 left to sell
  end)

  it("reads the character's known recipes that make items, and values a product without a price at the merchant", function()
    local Options = Boot()
    local db = { knownRecipes = { ["Amaya-Grommash"] = "2663;7418" },
                 recipes = { Blacksmithing = { [2663] = { product = 6217, yieldMin = 1, yieldMax = 1, reagents = "2840,2" },
                                               [9999] = { product = 1, reagents = "" } },
                             Enchanting = { [7418] = { reagents = "10940,1" } } } }
    assert_eq(Options.KnownRecipes(db, "Amaya-Grommash"), { { spell = 2663, product = 6217, yieldMin = 1, yieldMax = 1,
      reagents = { { 2840, 2 } }, crafters = 1 } })
    assert_eq(Options.KnownRecipes({}, "Amaya-Grommash"), {})
    local net, p = Options.ProductNet({ yieldMin = 1, yieldMax = 3 }, nil, 25)
    assert_eq({ net(0), net(1), net(2), p }, { 0, 50, 100, nil })                  -- 2 units a craft at 25c
  end)

  it("A23 disenchant targets for any enchanter: buy, expected mats, profit, the skill needed", function()
    local Options = Boot()
    local items = { [6585] = { cur = 800 }, [10940] = { sellValue = 600, chance = 0.8 }, [10939] = { sellValue = 1000 },
                    [9000] = { cur = 5000 } }
    local candidates = { [6585] = { skill = 1, quality = 2, ilvl = 18, kind = "armor" },
                         [9000] = { skill = 1, quality = 2, ilvl = 18, kind = "weapon" },
                         [9001] = { skill = 1, quality = 2, ilvl = 18, kind = "armor" } }       -- no price: skipped
    local rows = Options.Disenchant(candidates, Ctx({}, items, {}))
    assert_eq({ #rows, rows[1].key, rows[1].buy, rows[1].ev, rows[1].profit, rows[1].matChance }, { 1, 6585, 800, 1425, 625, 0.8 })
    local live = Options.Disenchant(candidates, { itemOf = ItemsOf(items),
                                                  levelsOf = function(key) return key == 6585 and { { price = 700, units = 1 } } or nil end })
    assert_eq(live[1].profit, 725)                                                  -- the live scan's 7s
    assert_eq(Options.BestSkill({ professions = { A = { Enchanting = { skill = 150 } }, B = { Enchanting = { skill = 90 } },
                                                  C = { Mining = { skill = 300 } } } }, "Enchanting"), 150)
    assert_eq(Options.BestSkill({}, "Enchanting"), nil)
  end)
  it("A57 with no current supply the craft cap uses the typical daily supply; with neither there is no cap", function()
    local Options = Boot()
    local rod = { yieldMin = 1, yieldMax = 1 }
    assert_eq(Options.CraftCap(rod, { refStack = 1, typicalSupply = 6 }), 3)             -- max(1, floor(0.5 × 6))
    assert_eq(Options.CraftCap(rod, { refStack = 1, supply = 2, typicalSupply = 6 }), 1)  -- listed now wins
    assert_eq(Options.CraftCap(rod, { refStack = 1 }), nil)
  end)
  it("A58 a mat listing far below its usual range is no source unless AHSync confirmed that price", function()
    local Options = Boot()
    local bars = { p10 = 30, p90 = 40, cur = 35, curQty = 10, suspect = 0 }
    assert_eq({ Options.Buyable(bars, 1), Options.Buyable(bars, 35), Options.Buyable(bars, 401), Options.Buyable(nil, 1) },
              { false, true, false, true })
    local confirmed = { p10 = 30, p90 = 40, cur = 1, curQty = 2, suspect = 0 }
    local unconfirmed = { p10 = 30, p90 = 40, cur = 1, curQty = 2, suspect = 1 }
    assert_eq({ Options.Buyable(confirmed, 1), Options.Buyable(unconfirmed, 1) }, { true, false })
  end)
  it("A62 the craft cap applies the supply factor for this hour from the item's S row", function()
    local Options = Boot()
    local rod = { yieldMin = 1, yieldMax = 1 }
    local NOW = 1760000000000
    local hour = math.floor(NOW / 3600000)
    local doubled = string.rep(string.char(35 + 40), 24)               -- 2.0 every hour
    local item = { refStack = 1, supply = 6, supplyRow = doubled, curveHour = hour - 3 }
    assert_eq(Options.SupplyFactor(item, NOW), 2)
    assert_eq({ Options.CraftCap(rod, item, 0, NOW), Options.CraftCap(rod, item, 0) }, { 6, 3 })   -- 6 × 2 → 6; no time: 3
    assert_eq(Options.SupplyFactor({ supply = 6 }, NOW), 1)
    local rows = string.rep(string.char(35 + 20), 3) .. string.char(35 + 30) .. string.rep(string.char(35 + 20), 20)
    assert_eq(Options.SupplyFactor({ supplyRow = rows, curveHour = hour - 3 }, NOW), 1.5)   -- row 3 is this hour
  end)
end)
