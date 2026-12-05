-- Specs for addon/AHProfit/UI/BuyAdvice.lua: the plan's advice on when to buy a mat, on the Craft tab, under the
-- Portfolio tab's rows and in the AH panel's Shopping list (SPEC §3.4B timed buys, §4.3; A126, A127).

local Stubs = require("wow_stubs")

local HOUR, MINUTE = 3600000, 60000
local NOW = 1760000000000
local LEATHER, THREAD, KIT, CRYSTAL = 4304, 14341, 15564, 12363
local NAMES = { [LEATHER] = "Thick Leather", [THREAD] = "Rune Thread", [KIT] = "Thick Armor Kit",
                [CRYSTAL] = "Arcane Crystal" }

--- Boot the addon and return its view model.
---@return table
local function Boot()
  Stubs.Reset()
  Stubs.Login()
  return AHProfit.ViewModel
end

--- Looks with Thick Leather's price now.
---@param now number|nil  Copper each: the market file's 1g 35s (A126), or a scan's (A127)
---@return function       key -> look
local function LooksAt(now)
  return function(key) return { name = NAMES[key] or tostring(key), quality = 1, now = key == LEATHER and now or nil } end
end

--- TB7's chain as the plan file has it: 20 Thick Leather waiting at 1g 35s for 1g 20s with TB13's evidence, 2 Rune
--- Thread from a vendor, the kit (2g 10s today, 5g 10s at the target) and its post.
---@return table[]
local function KitChain()
  return {
    { id = "b", kind = "buy", key = LEATHER, qty = 20, price = 13500, at = NOW, net = 0, limit = 12000, timing = "w",
      reached = 6, waitH = 5 },
    { id = "v", kind = "buy", key = THREAD, qty = 2, price = 5000, at = NOW, parent = "b", net = 0, vendor = true },
    { id = "c", kind = "craft", key = KIT, qty = 1, at = NOW + MINUTE, parent = "b", net = 21000, netTarget = 51000 },
    { id = "p", kind = "post", key = KIT, qty = 1, price = 400000, at = NOW + 2 * MINUTE, parent = "b", net = 21000,
      chance = 90 } }
end

local WAITING = "buy 20 Thick Leather at or under 1g 20s (now 1g 35s) · reached 6 times in the last 7 days, usually within 5 h"

describe("BuyAdvice", function()
  it("A126 the Craft tab reads the waiting buy and the craft's profit at the target under its profit", function()
    local VM = Boot()
    local rows = VM.PlannedCraftRows(KitChain(), LooksAt(13500), 314000, NOW, 0)
    local r = rows[1]
    assert_eq({ r.notes[1], r.notes[2], r.notes[3] }, { "buy 20 Thick Leather at or under 1g 20s (now 1g 35s)",
      "  reached 6 times in the last 7 days, usually within 5 h", "buy 2 Rune Thread from a vendor · 1g" },
      "the evidence on its own line: a note never wraps at 560 px (UI35)")
    assert_eq({ r.profit, r.profitTarget, r.profitHover }, { "+2g 10s", "+5g 10s at the target",
      "Profit if the waiting mats are bought at their target price. Today's prices give +2g 10s." })
    local lines = VM.WithNotes(rows)
    assert_eq({ lines[2].text, lines[2].tip.lines[1].text, lines[3].text },
              { "+5g 10s at the target", r.profitHover, r.notes[1] }, "the second profit comes first, with its hover")
    assert_eq(r.netCopper, 21000, "the second profit never sorts or totals")
  end)

  it("A126 the Portfolio row's When and the Shopping list read the same words", function()
    local VM = Boot()
    local timed = VM.TimedCrafts(KitChain(), LooksAt(13500))
    assert_eq(timed[KIT], { when = "buy Thick Leather at or under 1g 20s (now 1g 35s)", target = "+5g 10s at the target" })
    local wait = KitChain()[1]
    local panel = VM.AHPanel({ { key = LEATHER, qty = 20, price = 13500, why = "craft", wait = wait } }, {},
                             function() return nil end, LooksAt(13500), 314000, nil)
    local row = panel.shopping[1]
    assert_eq({ row.state, row.price, row.max, row.hover }, { "waiting", "1g 35s", "1g 20s", WAITING })
    assert_eq(panel.footer, "0 found · budget left 31g 40s", "a waiting buy spends nothing yet")
    assert_eq(VM.ChainLines(KitChain()[3], KitChain(), { b = "c", v = "c" }, LooksAt(13500), 0)[1], WAITING)
  end)

  it("A127 a scan at or under the target reads as a normal buy, with no target and no second profit", function()
    local VM = Boot()
    local looks = LooksAt(11500)
    local r = VM.PlannedCraftRows(KitChain(), looks, 314000, NOW, 0)[1]
    assert_eq({ r.notes[1], r.profitTarget, r.profitHover }, { "buy 20 Thick Leather on the AH · 27g", nil, nil })
    assert_eq(VM.TimedCrafts(KitChain(), looks)[KIT], nil)
    local panel = VM.AHPanel({ { key = LEATHER, qty = 20, price = 13500, why = "craft", wait = KitChain()[1] } }, {},
                             function() return { { price = 11500, units = 40 } } end, looks, 314000, nil)
    assert_eq({ panel.shopping[1].state, panel.shopping[1].max }, { "found", "1g 35s" })
  end)

  it("D125 the give-up, a wait with no counted return, an unknown price and a stock buy, worded as the dashboard", function()
    local VM = Boot()
    local a = KitChain()[1]
    assert_eq(VM.AdviceLine({ qty = 20, price = 13500, limit = 12000, timing = "g" }, "Thick Leather", 13500),
              "buy 20 Thick Leather now · not at or under 1g 20s in 3 days")
    a.reached, a.waitH = 0, nil
    assert_eq(VM.AdviceLine(a, "Thick Leather", 13500), "buy 20 Thick Leather at or under 1g 20s (now 1g 35s)")
    a.reached, a.waitH = 1, 3
    assert_eq(VM.AdviceLine(a, "Thick Leather", nil),
              "buy 20 Thick Leather at or under 1g 20s · reached once in the last 7 days, within 3 h")
    assert_eq(VM.AdviceLine({ qty = 3, price = 330000, stockUses = 3 }, "Arcane Crystal", 330000),
              "also buy 3 Arcane Crystal for the next 3 uses · 99g")
    assert_eq(VM.AdviceLine({ qty = 1, price = 330000, stockUses = 1 }, "Arcane Crystal", nil),
              "also buy 1 Arcane Crystal for the next use · 33g")
    assert_eq({ VM.Waits({ timing = "w" }, 1), VM.Waits({ timing = "w", limit = 5 }, 5) }, { false, false })
  end)
end)
