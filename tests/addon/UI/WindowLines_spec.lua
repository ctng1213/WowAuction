-- Specs for addon/AHProfit/UI/WindowLines.lua: what each tab of the window gathers (SPEC §4.3). The Portfolio tab's
-- numbers are PortfolioView's and DoNextLines' (A79, A107) and the plan's Today rows PlanView's; these check which one
-- a tab gets.

local Stubs = require("wow_stubs")
local UIWorld = require("ui_world")
local World = require("portfolio_world")

local NOW = 1760000000000

describe("WindowLines", function()
  it("the Portfolio tab shows the Do next list when the plan has a snapshot, its header and its footer", function()
    World.Name(Stubs)
    World.Boot(Stubs, World.Mockup())
    local out = AHProfit.WindowLines.Lines("portfolio", World.NOW, 314000, 50)
    assert_eq({ out.own, out.doNext, out.top.text:sub(1, 8), out.right, out.lines[1].label, out.footer },
              { nil, true, "free 21g", "Today = the Now group", "Now", "0 hidden by Min chance 50%" })
    World.Unname(Stubs)
  end)

  it("A111 without a snapshot it shows the Do next list's Now group of the plan's due actions and your own options", function()
    Stubs.Reset()
    UIWorld.Market({ [2589] = UIWorld.Item(45, 86, 48) }, NOW - UIWorld.HOUR)
    UIWorld.Plan({ { id = "p", kind = "post", key = 2589, qty = 20, price = 55, at = NOW, net = 1046, chance = 92 },
                   { id = "q", kind = "post", key = 2589, qty = 1, price = 55, at = NOW, net = 20, chance = 30 } })
    Stubs.Login()
    local out = AHProfit.WindowLines.Lines("portfolio", NOW, 314000, 50)
    assert_eq({ out.own, out.doNext, out.top.text, out.right, out.lines[1].label, out.lines[3].action,
                out.lines[3].item, out.footer },
              { true, true, "now +10s 66c · 2 actions", "Today = the Now group", "Now", "POST", "Linen Cloth",
                "1 hidden by Min chance 50%" }, "the plan file exists: no \"no plan\" note; no capital numbers")
    assert_eq({ #AHProfit.WindowLines.TodayRows("Amaya-Grommash", 0), #AHProfit.WindowLines.TodayRows("Amaya-Grommash", 50) },
              { 2, 1 }, "the Post list's rows keep the window's Min chance")
    local flip = AHProfit.WindowLines.Lines("flip", NOW, 314000, 50)
    assert_eq(flip.empty, "No flips right now: none in AHSync's plan, and no market offer under its buy price.")
  end)
  it("A105 the own crafts and the Disenchant tab are kept across bag changes and tabs; a scan or a reserve rebuilds them", function()
    Stubs.Reset()
    Stubs.world.money = 10000000
    _G.AHProfitPlan = nil
    Stubs.world.containers = { [0] = { size = 2, slots = { [1] = { id = 2840, count = 4 } } } }
    UIWorld.Market({ [6217] = UIWorld.Item(4100, 86, 6, { postPrice = 4000, chance = 1, sellValue = 3800, refStack = 1 }),
                     [2840] = UIWorld.Item(1000, 80, 40, { curQty = 2, postPrice = 1000, sellValue = 950 }) }, NOW)
    Stubs.Login()
    AHProfitDB.knownRecipes["Amaya-Grommash"] = "2663"
    AHProfitDB.recipes.Blacksmithing = { [2663] = { product = 6217, yieldMin = 1, yieldMax = 1, reagents = "2840,2" } }
    local Options, crafts, disenchants = AHProfit.Options, 0, 0
    local Crafts, Disenchant = Options.Crafts, Options.Disenchant
    Options.Crafts = function(...) crafts = crafts + 1; return Crafts(...) end
    Options.Disenchant = function(...) disenchants = disenchants + 1; return Disenchant(...) end
    local Lines = AHProfit.WindowLines.Lines
    local first = Lines("craft", NOW, 10000000, 0).lines[1].item
    Stubs.world.containers[0].slots = { [1] = { id = 2840, count = 2 } }
    Stubs.FireEvent("BAG_UPDATE_DELAYED")
    Stubs.Advance(2)
    Lines("craft", NOW, 10000000, 0)
    Lines("portfolio", NOW, 10000000, 0)
    Lines("inventory", NOW, 10000000, 0)
    Lines("disenchant", NOW, 10000000, 0)
    Lines("disenchant", NOW, 10000000, 0)
    assert_eq({ crafts, disenchants, Lines("craft", NOW, 10000000, 0).lines[1].item }, { 1, 1, first },
              "bags changed, four tabs drawn: one craft evaluation, one disenchant pass")
    local scan = { at = NOW + 1, book = { [2840] = { [900] = { [1 * 5 + 4] = 9 } } } }     -- one stored book, as in game
    AHProfit.Scan.Replicate.LastBook = function() return scan end
    AHProfit.Scan.Replicate.NotifyBook()
    Lines("craft", NOW, 10000000, 0)
    Lines("disenchant", NOW, 10000000, 0)
    assert_eq({ crafts, disenchants }, { 2, 2 }, "a finished scan")
    Stubs.Slash("/ahp")
    AHProfit.RowMenu.Open(AHProfit.MainWindow.Frames().frame, 2840, "Copper Bar")
    crafts = 0
    AHProfit.RowMenu.Keep(1)
    Lines("craft", NOW, 10000000, 0)
    Lines("craft", NOW, 10000000, 0)
    assert_eq(crafts, 1, "a reserve: rebuilt once (by the window's own redraw), then reused")
  end)

  it("A94 every tab builds on the live Forever client, which has no global GetItemInfo", function()
    Stubs.Reset()
    Stubs.LiveForeverClient()
    UIWorld.Market({ [2589] = UIWorld.Item(45, 86, 48) }, NOW - UIWorld.HOUR)
    UIWorld.Plan({ { id = "p", kind = "post", key = 2589, qty = 20, price = 55, at = NOW, net = 1046, chance = 92 } })
    Stubs.Login()
    for _, tab in ipairs({ "portfolio", "disenchant", "craft", "flip", "inventory", "reservations" }) do
      local ok, out = pcall(AHProfit.WindowLines.Lines, tab, NOW, 314000, 50)
      assert_eq({ tab, ok, type(out) }, { tab, true, "table" }, tostring(out))
    end
    assert_eq(AHProfit.WindowLines.Lines("portfolio", NOW, 314000, 50).lines[3].item, "Linen Cloth")   -- Now, headings, row
    assert_eq(AHProfit.Events.Errors(), {}, "login and capture raised nothing on the live client")
  end)
  it("A95 the Craft tab says when none pays only at the default chance, because sales rates are unknown", function()
    Stubs.Reset()
    Stubs.Login()
    local WL = AHProfit.WindowLines
    local recipes = { { product = 2318 }, { product = 4239 } }
    local unknown = { [2318] = { volumeUnknown = true, chance = 0.5 }, [4239] = { volumeUnknown = true, chance = 0.5 } }
    assert_eq(WL.CraftEmptyText(recipes, function(k) return unknown[k] end),
              "None of your recipes pays at a 50% chance to sell: sales rates aren't known yet for this market.")
    local known = { [2318] = { volumeUnknown = false, chance = 0.9 }, [4239] = { volumeUnknown = false, chance = 0.8 } }
    assert_eq(WL.CraftEmptyText(recipes, function(k) return known[k] end), "None of your recipes pays right now.")
    assert_eq(WL.CraftEmptyText({}, function() return nil end),
              "No recipes seen on this character yet. Open each profession window once.")
  end)
end)
