-- Layout snapshots of the /ahp window (SPEC §8.4 layer 2, UI1-UI4, UI6, UI9-UI16, UI19, UI32). Each scenario draws the
-- window with the stub frames, runs the automatic layout checks and compares the frame tree with
-- tests/visual/golden/<scenario>.txt. `python tools/visual.py --update` accepts a change, and
-- `--html` draws it for comparison with docs/mockups/addon.html. UI1-UI4, UI6, UI10 and UI15 draw the Portfolio tab
-- without a portfolio snapshot (the Do next list's Now group of the plan's due actions, A111); UI16, UI19 and UI32 draw
-- it with one (SPEC §3.4D.11). UI9 checks the window's fixed size.

local Stubs = require("wow_stubs")
local Layout = require("layout")
local UIWorld = require("ui_world")
local World = require("portfolio_world")

local NOW = 1760000000000
local KINDS = { "buy", "post", "craft", "de", "de", "post" }   -- no vendor: a vendor sale is no Today row (D64, A73)

--- Log in with n Today actions over a few items, then open the window.
---@param n number            Actions due now
---@param marketMissing boolean|nil  No MarketIntelligence.lua
---@return table              The window's frames
local function Open(n, marketMissing)
  Stubs.Reset()
  Stubs.ITEM_NAMES[6586] = "Scouting Gloves of the Monkey"
  _G.AHProfitMarket = nil
  if not marketMissing then
    UIWorld.Market({ [2589] = UIWorld.Item(45, 86, 48), [2840] = UIWorld.Item(500, 60, 40),
                     [6586] = UIWorld.Item(800, 30, 3) }, NOW - 2 * UIWorld.HOUR)
  end
  local actions, keys = {}, { 2589, 2840, 6586 }
  for i = 1, n do
    local kind = KINDS[(i - 1) % #KINDS + 1]
    actions[i] = { id = string.format("a%02d", i), kind = kind, key = keys[(i - 1) % 3 + 1], qty = i, price = 40 * i,
                   at = NOW, net = (i % 4 == 0) and -20 * i or 150 * i, chance = kind == "post" and 60 + i or nil }
  end
  UIWorld.Plan(actions)
  Stubs.Login()
  AHProfitDB.characters["Brugan-Grommash"] = { gold = 104000 }
  Stubs.Slash("/ahp")
  Stubs.ITEM_NAMES[6586] = nil
  return AHProfit.MainWindow.Frames()
end

--- The Craft tab with Copper Rod made from the 6 Copper Bars in the bags (UI11, UI14).
---@return table  The window's frames
local function CraftWindow()
  Stubs.Reset()
  _G.AHProfitPlan = nil
  Stubs.world.containers = { [0] = { size = 2, slots = { [1] = { id = 2840, count = 6 } } } }
  UIWorld.Market({ [6217] = UIWorld.Item(4100, 86, 6, { postPrice = 4000, chance = 1, sellValue = 3800, refStack = 1 }),
                   [2840] = UIWorld.Item(5000, 80, 40, { postPrice = 1000, sellValue = 950 }) }, NOW)
  Stubs.Login()
  AHProfitDB.knownRecipes["Amaya-Grommash"] = "2663"
  AHProfitDB.recipes.Blacksmithing = { [2663] = { product = 6217, yieldMin = 1, yieldMax = 1, reagents = "2840,2" } }
  Stubs.Slash("/ahp")
  AHProfit.MainWindow.ShowTab("craft")
  return AHProfit.MainWindow.Frames()
end

--- The x of the first shown note line and of its tab's Item column.
---@param ui table   The window's frames
---@param tab string
---@return number|nil, number
local function NoteAndItem(ui, tab)
  local rects = Layout.Resolve(ui.frame)
  for _, r in ipairs(ui.rows) do
    if r:IsShown() and r.note:IsShown() then return rects[r.note].x, rects[ui.rows[1].cells[tab].item].x end
  end
  return nil, rects[ui.rows[1].cells[tab].item].x
end

--- The x of the Do next list's first shown note line and of the first row's Item column (UI14, A111).
---@param ui table
---@return number|nil, number|nil
local function DoNextNoteAndItem(ui)
  local rects, note, item = Layout.Resolve(ui.frame), nil, nil
  for _, line in ipairs(ui.doNext.lines) do
    if line:IsShown() and line.badgeText:IsShown() and not item then item = rects[line.cells.item].x end
    if line:IsShown() and line.body:IsShown() and item and not note then note = rects[line.body].x end
  end
  return note, item
end

describe("MainWindow layout", function()
  it("UI1 the Portfolio tab without a snapshot, 12 mixed actions", function()
    local ui = Open(12)
    Layout.Golden("UI1_today", ui.frame)
    assert_eq(ui.thumb:IsShown(), false)
  end)

  it("UI2 40 actions: 12 rows drawn and a scroll bar", function()
    local ui = Open(40)
    Layout.Golden("UI2_scroll", ui.frame)
    local shown = 0
    for _, line in ipairs(ui.doNext.lines) do if line:IsShown() then shown = shown + 1 end end
    assert_eq({ shown > 12, ui.thumb:IsShown() }, { true, true }, "the list fills the window and scrolls")
  end)

  it("UI3 a long item name wraps onto a second line in the Do next list; nothing is cut", function()
    local ui = Open(3)
    local snapshot = Layout.Golden("UI3_truncate", ui.frame)
    assert_eq({ snapshot:find("Scouting Gloves of the Monkey", 1, true) ~= nil, snapshot:find("…", 1, true) },
              { true, nil }, "A111: the same columns as UI32, which wrap instead of cutting")
  end)

  it("UI4 without MarketIntelligence.lua: no rows, and how to fix it", function()
    local ui = Open(5, true)
    Layout.Golden("UI4_no_market", ui.frame)
    assert_eq({ ui.empty:GetText(), ui.rows[1]:IsShown() }, { "No market data yet. Run AHSync, then /reload.", false })
    local rects = Layout.Resolve(UIParent)
    local last, chance = rects[ui.tabs.reservations], rects[ui.chance]
    assert_eq({ ui.top:IsShown(), ui.tabs.movers:GetText(), last.x + last.w <= chance.x }, { false, "Movers", true },
              "no snapshot line: Min chance stays on the tab row and the Movers tab drops its counts to fit (C1)")
  end)

  it("UI9 the window keeps its fixed size, 640 x 480: it can be moved, not resized", function()
    local ui = Open(12)
    assert_eq({ ui.frame:GetWidth(), ui.frame:GetHeight(), ui.frame.resizable }, { 640, 480, nil },
              "fixed since 2026-12-01 (the user, after mockups of a resizable window)")
  end)

  it("UI11 the Craft tab at the minimum size: a recipe covered by owned mats shows Mats \"—\"", function()
    local ui = CraftWindow()
    ui.frame:SetSize(560, 360)
    Layout.Golden("UI11_craft", ui.frame)
    assert_eq({ ui.rows[1].cells.craft.mats:GetText(), ui.rows[2].note:GetText() }, { "—", "use 6 owned Copper Bar" })
  end)

  it("UI35 the Craft tab with a waiting buy, its profit at the target and a cooldown's stock lines", function()
    Stubs.Reset()
    local names = { [4304] = "Thick Leather", [14341] = "Rune Thread", [15564] = "Thick Armor Kit",
                    [12363] = "Arcane Crystal", [12359] = "Thorium Bar", [12360] = "Arcanite Bar" }
    for key, name in pairs(names) do Stubs.ITEM_NAMES[key] = name end
    UIWorld.Market({ [4304] = UIWorld.Item(13500, 86, 40), [15564] = UIWorld.Item(400000, 80, 6),
                     [12363] = UIWorld.Item(330000, 80, 10), [12359] = UIWorld.Item(10000, 80, 30),
                     [12360] = UIWorld.Item(450000, 80, 4) }, NOW)
    UIWorld.Plan({
      { id = "b", kind = "buy", key = 4304, qty = 20, price = 13500, at = NOW, net = 0, limit = 12000, timing = "w",
        reached = 6, waitH = 5 },
      { id = "v", kind = "buy", key = 14341, qty = 2, price = 5000, at = NOW, net = 0, parent = "b", vendor = true },
      { id = "c", kind = "craft", key = 15564, qty = 1, at = NOW + 60000, net = 21000, parent = "b", netTarget = 51000 },
      { id = "p", kind = "post", key = 15564, qty = 1, price = 400000, at = NOW + 120000, net = 21000, parent = "b", chance = 90 },
      { id = "x1", kind = "buy", key = 12363, qty = 1, price = 330000, at = NOW, net = 0 },
      { id = "x2", kind = "buy", key = 12359, qty = 1, price = 10000, at = NOW, net = 0, parent = "x1" },
      { id = "x3", kind = "buy", key = 12363, qty = 3, price = 330000, at = NOW, net = 0, parent = "x1", stockUses = 3 },
      { id = "x4", kind = "buy", key = 12359, qty = 3, price = 10000, at = NOW, net = 0, parent = "x1", stockUses = 3 },
      { id = "x5", kind = "craft", key = 12360, qty = 1, at = NOW + 60000, net = 110000, parent = "x1" } })
    Stubs.Login()
    Stubs.Slash("/ahp")
    AHProfit.MainWindow.ShowTab("craft")
    local ui = AHProfit.MainWindow.Frames()
    ui.frame:SetSize(560, 360)
    Layout.Golden("UI35_timed_buys", ui.frame)
    for key in pairs(names) do Stubs.ITEM_NAMES[key] = nil end
  end)

  it("UI14 a note starts where the Item column starts: under the item on Craft, after the badge on Portfolio", function()
    local note, item = NoteAndItem(CraftWindow(), "craft")
    assert_eq({ note, item }, { item, item }, "Craft: the first column")
    Stubs.Reset()
    UIWorld.Market({ [2589] = UIWorld.Item(45, 86, 48) }, NOW - UIWorld.HOUR)
    UIWorld.Plan({ { id = "f", kind = "buy", key = 2589, qty = 20, price = 38, at = NOW, net = 210, vendor = true } })
    Stubs.Login()
    Stubs.Slash("/ahp portfolio")
    note, item = DoNextNoteAndItem(AHProfit.MainWindow.Frames())
    assert_eq({ note ~= nil, note }, { true, item }, "Portfolio without a snapshot: the Do next note, after the badge")
  end)

  it("UI13 the Flip tab at the minimum size: the eight tabs fit the tab row", function()
    Stubs.Reset()
    local SAT10, SAT18, SUN11 = 1760176800000, 1760205600000, 1760266800000   -- Sat 11 Oct 10:00 and 18:00, Sun 11:00 UTC
    UIWorld.Market({ [2589] = UIWorld.Item(45, 86, 48), [4306] = UIWorld.Item(70, 80, 60), [2840] = UIWorld.Item(500, 80, 40) },
                   NOW - UIWorld.HOUR)
    UIWorld.Plan({ { id = "f1", kind = "buy", key = 2589, qty = 20, price = 40, at = NOW, net = 210 },
                   { id = "f2", kind = "post", key = 2589, qty = 20, price = 55, at = SAT10, net = 900, parent = "f1",
                     chance = 88, peak = SAT18 },
                   { id = "s1", kind = "buy", key = 4306, qty = 5, price = 70, at = NOW, net = 40 },
                   { id = "s2", kind = "post", key = 4306, qty = 5, price = 100, at = SUN11, net = 120, parent = "s1", chance = 70 },
                   { id = "m1", kind = "buy", key = 2840, qty = 2, price = 500, at = NOW, net = 0 },
                   { id = "m2", kind = "craft", key = 6217, qty = 1, at = NOW, net = 300, parent = "m1" },
                   { id = "m3", kind = "post", key = 6217, qty = 1, price = 4000, at = SAT10, net = 300, parent = "m1" } })
    Stubs.Login()
    AHProfitDB.characters["Amaya-Grommash"].gold = 10000
    Stubs.Slash("/ahp")
    AHProfit.MainWindow.ShowTab("flip")
    local ui = AHProfit.MainWindow.Frames()
    ui.frame:SetSize(560, 360)
    Layout.Golden("UI13_flip", ui.frame)
    local rects = Layout.Resolve(UIParent)
    local last, frame = rects[ui.tabs.reservations], rects[ui.frame]
    assert_eq(last.x + last.w <= frame.x + frame.w - 10, true, "the last tab ends inside the window (C1)")
    assert_eq(ui.rows[1].cells.flip.item:GetText(), "Linen Cloth")
  end)

  it("UI10 a row below Min chance and an item not selling: Needs a decision at the bottom", function()
    Stubs.Reset()
    Stubs.ITEM_NAMES[2318] = "Heavy Leather"
    UIWorld.Market({ [2589] = UIWorld.Item(45, 86, 48), [2840] = UIWorld.Item(500, 60, 40), [2318] = UIWorld.Item(50, 70, 10) },
                   NOW - UIWorld.HOUR)
    UIWorld.Plan({ { id = "l", kind = "post", key = 2589, qty = 20, price = 55, at = NOW, net = 1000, chance = 92 },
                   { id = "b", kind = "post", key = 2840, qty = 6, price = 500, at = NOW, net = 300, chance = 30 } })
    AHProfitPlan.records = { [2318] = "1;Your record (30 d): 0 of 3 sold · expired 3× while cheapest · price −14% · qty 1/8" }
    Stubs.Login()
    Stubs.Slash("/ahp")
    local ui = AHProfit.MainWindow.Frames()
    Layout.Golden("UI10_decisions", ui.frame)
    assert_eq(ui.footer:GetText():match("1 hidden") ~= nil, true)
    Stubs.ITEM_NAMES[2318] = nil
  end)

  it("UI6 a not-selling row right-clicked: the menu with the rules fits", function()
    Stubs.Reset()
    Stubs.ITEM_NAMES[2318] = "Heavy Leather"
    UIWorld.Market({ [2318] = UIWorld.Item(50, 70, 10) }, NOW - UIWorld.HOUR)
    UIWorld.Plan({})
    AHProfitPlan.records = { [2318] = "1;Your record (30 d): 0 of 3 sold" }
    Stubs.Login()
    Stubs.Slash("/ahp")
    local ui = AHProfit.MainWindow.Frames()
    local row                                                     -- the bottom line's "1 to decide" (A52, A109)
    for _, line in ipairs(ui.doNext.lines) do
      for _, part in ipairs(line.parts) do
        if line:IsShown() and part:IsShown() and part.data and part.data.part == "decide" then row = part end
      end
    end
    row:GetScript("OnMouseUp")(row, "LeftButton")
    Layout.Golden("UI6_row_menu", AHProfit.RowMenu.Frames().frame)
    assert_eq({ row.caption:GetText(), AHProfit.RowMenu.Frames().frame:IsShown() }, { "1 to decide", true })
    Stubs.ITEM_NAMES[2318] = nil
  end)

  it("UI12 the Reservations tab at the minimum size: five tabs fit beside the Min chance box", function()
    Stubs.Reset()
    Stubs.ITEM_NAMES[159] = "Refreshing Spring Water"
    Stubs.world.containers = { [0] = { size = 4, slots = { [1] = { id = 159, count = 13 }, [2] = { id = 4306, count = 7 } } } }
    UIWorld.Market({ [2589] = UIWorld.Item(45, 86, 48) }, NOW - UIWorld.HOUR)
    UIWorld.Plan({})
    Stubs.Login()
    AHProfitDB.reserves["Amaya-Grommash"] = "159,10;2589,5;4306,-1"
    Stubs.Slash("/ahp")
    AHProfit.MainWindow.ShowTab("reservations")
    local ui = AHProfit.MainWindow.Frames()
    ui.frame:SetSize(560, 360)
    Layout.Golden("UI12_reservations", ui.frame)
    assert_eq(ui.chance:IsShown(), false)
    Stubs.ITEM_NAMES[159] = nil
  end)

  it("UI15 the plan's craft chain: one CRAFT row, its buys and its sale as lines under it", function()
    Stubs.Reset()
    _G.AHProfitMarket = nil
    Stubs.ITEM_NAMES[3371], Stubs.ITEM_NAMES[6303], Stubs.ITEM_NAMES[6370] = "Empty Vial", "Raw Brilliant Smallfish", "Fish Bowl"
    UIWorld.Market({ [6370] = UIWorld.Item(2500, 80, 30) }, NOW - UIWorld.HOUR)
    UIWorld.Plan({ { id = "v", kind = "buy", key = 3371, qty = 76, price = 20, at = NOW - 120000, net = 0, vendor = true },
                   { id = "f", kind = "buy", key = 6303, qty = 76, price = 75, at = NOW - 60000, net = 0, parent = "v" },
                   { id = "k", kind = "craft", key = 6370, qty = 76, at = NOW, net = 120448, parent = "v" },
                   { id = "p", kind = "post", key = 6370, qty = 76, price = 2500, at = NOW + 3 * 86400000, net = 120448,
                     parent = "v", chance = 90, peak = NOW + 3 * 86400000 + 8 * UIWorld.HOUR } })
    Stubs.Login()
    AHProfitDB.characters["Brugan-Grommash"] = { gold = 314000 }
    Stubs.Slash("/ahp")
    local ui = AHProfit.MainWindow.Frames()
    Layout.Golden("UI15_chain", ui.frame)
    local texts = UIWorld.DoNextTexts()
    assert_eq({ #texts, texts[2]:match("^(.-) |"), texts[3] },
              { 3, "CRAFT Fish Bowl", "note: buy 76 Empty Vial from a vendor · 15s 20c; buy 76 Raw Brilliant Smallfish on "
                .. "the AH · 57s; then: post Sun 08:53, for the 16:53 peak" }, "one row, its chain as its Details line (A111)")
    Stubs.ITEM_NAMES[3371], Stubs.ITEM_NAMES[6303], Stubs.ITEM_NAMES[6370] = nil, nil, nil
  end)

  it("UI16 the Portfolio tab (A79) with Details on: Details and Min chance on the snapshot line; the list scrolls", function()
    World.Name(Stubs)
    World.Boot(Stubs, World.Mockup())
    AHProfitDB.doNextDetails = true
    AHProfit.MainWindow.Reset()
    Stubs.Slash("/ahp")
    local ui = AHProfit.MainWindow.Frames()
    Layout.Golden("UI16_portfolio", ui.frame)
    local rects = Layout.Resolve(UIParent)
    local last, details, chance, top = rects[ui.tabs.reservations], rects[ui.details], rects[ui.chance], rects[ui.top]
    local text, frame = rects[ui.topText], rects[ui.frame]
    assert_eq({ last.x + last.w <= frame.x + frame.w - 10, details.y == top.y, chance.y == top.y,
                details.x + details.w <= chance.x, text.x + text.w <= details.x, ui.thumb:IsShown(), ui.top:IsShown() },
              { true, true, true, true, true, true, true },
              "the eight tabs fit; Details and Min chance end the snapshot line, after its text (C1); the list scrolls")
    AHProfit.MainWindow.Scroll(100)
    Layout.Golden("UI16_portfolio_end", ui.frame)
    World.Unname(Stubs)
  end)

  it("UI19 nothing funded (PF14): the empty block between the header and the counts; the not-funded hover fits", function()
    World.Name(Stubs)
    local opts = World.Mockup()
    opts.snapshot, opts.money = World.NOW .. ";300;150;50;8;20;20;7;1;355800;108800;0;0", 143000
    World.Boot(Stubs, opts)
    AHProfitDB.doNextDetails = false                                 -- the compact list (Details is on by default)
    AHProfit.MainWindow.Reset()
    Stubs.Slash("/ahp")
    local ui = AHProfit.MainWindow.Frames()
    Layout.Golden("UI19_empty", ui.frame)
    local lines = {}
    for _, line in ipairs(ui.doNext.lines) do if line:IsShown() then lines[#lines + 1] = line end end
    assert_eq({ lines[1].label:GetText(), ui.footer:GetText(), ui.budget:GetText() },
              { "Nothing funded: risk budget exhausted", "0 hidden by Min chance 50%", "Today = the Now group" })
    local bottom = lines[#lines].parts[3]
    bottom:GetScript("OnEnter")(bottom)
    local VM = AHProfit.ViewModel
    for _, line in ipairs(bottom.data.tip.lines) do
      local width = line.text and (line.wrap and 0 or VM.TextWidth(line.text, 10))
                    or (VM.TextWidth(line.left, 10) + 16 + VM.TextWidth(VM.WithCoins(line.right), 10))
      assert_eq(width <= 330, true, (line.text or line.left) .. " is " .. width .. " px wide")
    end
    World.Unname(Stubs)
  end)

  it("UI32 the Do next world in the 640 x 480 window: 8 rows, both groups, the notes and the counts fit unscrolled", function()
    World.Name(Stubs)
    World.Boot(Stubs, World.DoNext())
    AHProfitDB.doNextDetails = false                                 -- the compact list (Details is on by default)
    AHProfit.MainWindow.Reset()
    Stubs.Slash("/ahp")
    local ui = AHProfit.MainWindow.Frames()
    Layout.Golden("UI32_do_next", ui.frame)
    local rects = Layout.Resolve(UIParent)
    local VM, rows, last = AHProfit.ViewModel, 0, nil
    for _, line in ipairs(ui.doNext.lines) do
      if line:IsShown() then
        last = line
        if line.data.lineKind == "row" then
          rows = rows + 1
          for _, cell in ipairs({ line.cells.item, line.cells.when }) do
            local n = VM.WrapCount(VM.Visible(cell:GetText()), rects[cell].w, 10)
            assert_eq(rects[line].h >= 20 + (n - 1) * 12, true, cell:GetText() .. ": " .. n .. " lines in "
                      .. rects[line].h .. " px")
          end
        end
      end
    end
    assert_eq({ rows, ui.thumb:IsShown(), last.data.lineKind,
                rects[last].y + rects[last].h <= rects[ui.list].y + rects[ui.list].h },
              { 8, false, "bottom", true }, "every row, the Later path and the bottom line inside the list, no scroll")
    World.Unname(Stubs)
  end)

  it("UI31 the Cooldowns tab in Amaya's view at the minimum size: the character row, two-line rows, the footer", function()
    local CW = require("cooldowns_world")
    Stubs.Reset()
    CW.InstallMarket(UIWorld, NOW)
    UIWorld.Plan({})
    Stubs.Login()
    CW.Load(Stubs)
    Stubs.Slash("/ahp")
    AHProfit.MainWindow.ShowTab("cooldowns")
    local ui = AHProfit.MainWindow.Frames()
    ui.frame:SetSize(560, 360)
    AHProfit.MainWindow.Render()
    Layout.Golden("UI31_cooldowns", ui.frame)
    local rects = Layout.Resolve(UIParent)
    local last, frame = rects[ui.tabs.reservations], rects[ui.frame]
    assert_eq(last.x + last.w <= frame.x + frame.w - 10, true, "eight tabs fit at 560 px (C1)")
    local shown = 0
    for _, row in ipairs(ui.rows) do
      if row:IsShown() then
        shown = shown + 1
        local r, list = rects[row], rects[ui.list]
        assert_eq(r.y >= list.y and r.y + r.h <= list.y + list.h, true, "row " .. shown .. " inside the list")
      end
    end
    assert_eq({ shown > 0, ui.rows[1].cells.cooldowns.item:GetText(), ui.cd.buttons[1]:GetText() },
              { true, "Arcanite Bar", "Amaya · you" })
  end)
  it("UI33 the Movers tab: Risers and Fallers at 640 x 480 with nothing cut; the tabs and bar still fit at 560 x 360", function()
    UIWorld.MoversWorld(Stubs, { held = true })
    Stubs.Slash("/ahp movers")
    local ui = AHProfit.MainWindow.Frames()
    --- The layout checks this scenario adds to Layout.Golden's: every tab and bar button inside the window on one
    --- line each, the rows inside the list, and no text cut short at the window's fixed size (UI9; 560 px only
    --- remains as the old minimum, where long names are cut as on the Cooldowns tab, C2).
    ---@param name string     The golden's name
    ---@param cut boolean|nil Texts may be cut short
    local function Check(name, cut)
      local snapshot = Layout.Golden(name, ui.frame)
      local rects = Layout.Resolve(UIParent)
      local frame, list, b = rects[ui.frame], rects[ui.list], ui.mv.buttons
      local last, up, kind, gate = rects[ui.tabs.reservations], rects[b.up], rects[b.kind], rects[b.gate]
      assert_eq({ last.x + last.w <= frame.x + frame.w - 10, up.y == kind.y and kind.y == gate.y,
                  rects[b.down].x + rects[b.down].w <= kind.x, gate.x + gate.w <= frame.x + frame.w - 10 },
                { true, true, true, true }, name .. ": the tabs and the bar fit")
      for i, row in ipairs(ui.rows) do
        if row:IsShown() then
          local r = rects[row]
          assert_eq(r.y >= list.y and r.y + r.h <= list.y + list.h, true, name .. " row " .. i .. " inside the list")
        end
      end
      if not cut then assert_eq(snapshot:find("…", 1, true), nil, name .. ": no text cut") end
    end
    Check("UI33_movers")
    ui.mv.buttons.down:Click()
    Check("UI33_movers_fallers")
    ui.mv.buttons.up:Click()
    ui.frame:SetSize(560, 360)
    AHProfit.MainWindow.Render()
    Check("UI33_movers_small", true)
    UIWorld.UnnameMovers(Stubs)
  end)
end)
