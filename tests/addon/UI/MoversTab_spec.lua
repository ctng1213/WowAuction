-- Specs for addon/AHProfit/UI/MoversTab.lua: the Movers tab drawn in the window, its row hover and click, the
-- /ahp movers commands and the login notice (SPEC §4.3 Movers; A115, A118-A120). The words and numbers are
-- UI/MoversView.lua's (tests/addon/UI/MoversView_spec.lua); these check what reaches the frames, the tooltip and chat.

local Stubs = require("wow_stubs")
local UIWorld = require("ui_world")

--- The window's shown Movers rows' item texts.
---@param ui table  MainWindow.Frames()
---@return string[]
local function Items(ui)
  local out = {}
  for _, row in ipairs(ui.rows) do
    if row:IsShown() and row.mvLine then out[#out + 1] = row.mvLine.item end
  end
  return out
end

--- The chat lines printed since the last call, without the "AHProfit:" prefix's colour codes.
---@return string[]
local function Chat()
  local out = {}
  for i, text in ipairs(Stubs.chat) do out[i] = (text:gsub("|cffffd100AHProfit:|r ", "AHProfit: ")) end
  Stubs.chat = {}
  return out
end

describe("MoversTab", function()
  it("A115 the Movers tab: the label, the switch, the gate and Kind, kept and reset across a /reload", function()
    UIWorld.MoversWorld(Stubs)
    local VM = AHProfit.ViewModel
    Stubs.Slash("/ahp movers")
    local ui = AHProfit.MainWindow.Frames()
    local b = ui.mv.buttons
    assert_eq({ ui.tabs.movers:GetText(), b.up:GetText(), b.down:GetText(), b.up:IsShown() },
              { "Movers 5↑ 1↓", "Risers 5", "Fallers 1", true })
    assert_eq(Items(ui), { "Dreamfoil", "Gear piece", "Swiftthistle", "Iron Ore", "Blue Pearl Ring" })
    local first, cells = ui.rows[1], ui.rows[1].cells.movers
    assert_eq({ cells.item:GetText(), cells.before:GetText(), cells.now:GetText(), cells.change:GetText(),
                cells.days:GetText(), cells.state:GetText(), cells.traded:GetText(), cells.phrase:GetText(),
                first.mvSub:GetText() },
              { "Dreamfoil", VM.WithCoins("14s 66c"), VM.WithCoins("31s 40c"), "+132%", "8 d", "rising", VM.WithCoins("3,054g"),
                "hold, don't add", "Herbalism · commodity" })
    assert_eq(ui.rows[3].cells.movers.item:GetText(), "Swiftthistle |cffffaf2dnew|r")
    b.gate:Click()
    b.gate:Click()
    assert_eq({ b.gate:GetText():match("^(.-) |T"), ui.tabs.movers:GetText(), Items(ui) },
              { "Min traded: 250g / day", "Movers 3↑ 1↓", { "Dreamfoil", "Gear piece", "Blue Pearl Ring" } })
    b.kind:Click()
    b.kind:Click()
    assert_eq({ b.kind:GetText():match("^(.-) |T"), b.up:GetText(), Items(ui) },
              { "Kind: Gear", "Risers 3", { "Gear piece", "Blue Pearl Ring" } })
    b.down:Click()
    assert_eq({ Items(ui), ui.empty:GetText(), ui.headerCells.movers.change:GetText() },
              { {}, "No gear faller trades 250g a day or more.", "Drop" })
    UIWorld.MoversWorld(Stubs, { keepSaved = true })                      -- a /reload
    Stubs.Slash("/ahp movers")
    ui = AHProfit.MainWindow.Frames()
    assert_eq({ AHProfitDB.movers.gate, ui.mv.buttons.kind:GetText():match("^(.-) |T"), Items(ui) },
              { 250, "Kind: All", { "Dreamfoil", "Gear piece", "Blue Pearl Ring" } })
    UIWorld.UnnameMovers(Stubs)
  end)

  it("A118 hovering a row shows the item's tooltip, then the dashboard's other columns and what to do", function()
    UIWorld.MoversWorld(Stubs, { held = true })
    Stubs.Slash("/ahp movers")
    local row = AHProfit.MainWindow.Frames().rows[1]
    row:GetScript("OnEnter")(row)
    local VM, doubles = AHProfit.ViewModel, {}
    for i, d in ipairs(Stubs.tooltip.doubles) do doubles[i] = { d[1], d[2] } end
    assert_eq({ Stubs.tooltip.shown, Stubs.tooltip.hyperlink }, { true, "item:13463" })
    assert_eq(doubles, { { "Rise", "+132% since Nov 25 · held 8 d · rising" }, { "Listed", "3,395 (was 2,551) · supply up" },
                         { "Sold/day", VM.WithCoins("20,832 · traded 3,054g") },
                         { "You hold", "14 · Amaya bags 4 · Amaya mail 2 · Tessa bank 3 · Tessa AH 5" },
                         { "What to do", "hold, don't add" } })
    assert_eq(Stubs.tooltip.lines, { VM.WithCoins("Before 14s 66c · Peak 34s 5c · yesterday 34s 5c"),
                                     "Hold, don't add: supply is up." })
    row:GetScript("OnLeave")(row)
    AHProfit.MainWindow.Frames().mv.buttons.down:Click()
    row:GetScript("OnEnter")(row)
    assert_eq({ Stubs.tooltip.hyperlink, Stubs.tooltip.doubles[1][1], Stubs.tooltip.lines[1]:match("Low") ~= nil,
                #Stubs.tooltip.doubles, Stubs.tooltip.lines[2] },
              { "item:15407", "Drop", true, 4, "Cheap to use, don't flip: a commodity; 7 in 10 are still down three days "
                .. "later, so buy it for your own crafting, not to resell." })
    UIWorld.UnnameMovers(Stubs)
  end)

  it("a row's click searches the AH only while it is open; right-click opens the row menu", function()
    UIWorld.MoversWorld(Stubs)
    Stubs.Slash("/ahp movers")
    local searched = {}
    local ah = CreateFrame("Frame", "AuctionHouseFrame", UIParent)
    ah.SearchBar = { SetSearchText = function(_, text) searched[#searched + 1] = text end, StartSearch = function() end }
    ah:Hide()
    local row = AHProfit.MainWindow.Frames().rows[1]
    row:GetScript("OnMouseUp")(row, "LeftButton")
    ah:Show()
    row:GetScript("OnMouseUp")(row, "LeftButton")
    assert_eq(searched, { "Dreamfoil" })
    row:GetScript("OnMouseUp")(row, "RightButton")
    assert_eq(AHProfit.RowMenu.Frames().frame:IsShown(), true)
    _G.AuctionHouseFrame = nil
    UIWorld.UnnameMovers(Stubs)
  end)

  it("A119 the login notice names held movers with item links, once per daily list", function()
    local undeath = UIWorld.MV.undeath
    UIWorld.MoversWorld(Stubs, { held = true, extra = { { 12808, 40 } }, down = { UIWorld.MV.hide, undeath } })
    Stubs.chat = {}
    Stubs.Advance(5)
    assert_eq(Chat(), { "AHProfit: 1 item you hold is rising: " .. Stubs.ItemLink(13463) .. " +132% (hold, don't add).",
      "AHProfit: 1 item you hold is falling: " .. Stubs.ItemLink(12808) .. " −19% (bouncing back). Type /ahp movers to see them." })
    assert_eq(AHProfitDB.movers.noticed, UIWorld.MV_THROUGH)
    UIWorld.MoversWorld(Stubs, { held = true, keepSaved = true, down = { UIWorld.MV.hide, undeath } })   -- a /reload
    Stubs.Advance(5)
    assert_eq(Chat(), {})
    local nextDay = { through = UIWorld.MV_THROUGH + 1, built = UIWorld.MV_BUILT + 24 * UIWorld.HOUR }
    UIWorld.MoversWorld(Stubs, { held = true, keepSaved = true, over = nextDay, nowMs = nextDay.built + UIWorld.HOUR })
    Stubs.Advance(5)
    assert_eq(#Chat(), 1, "the next day's list prints again")
    UIWorld.UnnameMovers(Stubs)
  end)

  it("A119 the notice waits for the end of combat, and a missed run prints nothing and is not noted", function()
    UIWorld.MoversWorld(Stubs, { held = true })
    Stubs.chat = {}
    Stubs.world.inCombat = true
    Stubs.FireEvent("PLAYER_REGEN_DISABLED")
    Stubs.Advance(5)
    assert_eq(Chat(), {})
    Stubs.world.inCombat = false
    Stubs.FireEvent("PLAYER_REGEN_ENABLED")
    assert_eq(#Chat(), 1)
    UIWorld.MoversWorld(Stubs, { held = true, nowMs = UIWorld.MV_BUILT + 26 * UIWorld.HOUR + 60000 })
    Stubs.Advance(5)
    assert_eq({ Chat(), AHProfitDB.movers }, { {}, nil })
    UIWorld.UnnameMovers(Stubs)
  end)

  it("A120 /ahp movers notice off and on, and /ahp movers opens the tab on Risers", function()
    UIWorld.MoversWorld(Stubs, { held = true })
    Stubs.chat = {}
    Stubs.Slash("/ahp movers notice off")
    assert_eq(Chat(), { "AHProfit: Movers notice off." })
    Stubs.Advance(5)
    assert_eq({ Chat(), AHProfitDB.movers.notice, AHProfitDB.movers.noticed }, { {}, false, UIWorld.MV_THROUGH })
    Stubs.Slash("/ahp movers notice on")
    assert_eq({ Chat(), AHProfitDB.movers.notice }, { { "AHProfit: Movers notice on." }, true })
    Stubs.Slash("/ahp movers notice maybe")
    assert_eq(Chat(), { "AHProfit: Type /ahp movers notice on or /ahp movers notice off." })
    Stubs.Slash("/ahp movers")
    local ui = AHProfit.MainWindow.Frames()
    ui.mv.buttons.down:Click()
    ui.frame:Hide()
    Stubs.Slash("/ahp movers")
    assert_eq({ ui.frame:IsShown(), ui.headers.movers:IsShown(), ui.mv.buttons.up:GetText(), Items(ui)[1] },
              { true, true, "Risers 5", "Dreamfoil" })
    UIWorld.UnnameMovers(Stubs)
  end)
end)
