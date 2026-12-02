-- Specs for addon/AHProfit/UI/DoNextTab.lua: the Portfolio tab's own frames (SPEC §3.4D.11; A108-A110, UI32): its pool
-- built on first show, lines laid at their own heights in a list as tall as the window allows, the hovers and the
-- Details toggle kept across /reload. The pixel layout is in tests/visual (UI32).

local Stubs = require("wow_stubs")
local World = require("portfolio_world")

--- Boot the Do next world and open the window on the Portfolio tab, Details off (the compact list) unless asked.
---@param opts table|nil     World.Install's, default World.DoNext()
---@param details boolean|nil true keeps Details at its default, on
---@return table  The window's frames
local function Open(opts, details)
  World.Name(Stubs)
  World.Boot(Stubs, opts or World.DoNext())
  if not details then AHProfitDB.doNextDetails = false end
  AHProfit.MainWindow.Reset()
  Stubs.Slash("/ahp")
  return AHProfit.MainWindow.Frames()
end

--- The shown lines of the pool, top down.
---@param ui table
---@return table[]
local function Shown(ui)
  local out = {}
  for _, line in ipairs(ui.doNext.lines) do if line:IsShown() then out[#out + 1] = line end end
  return out
end

describe("DoNextTab", function()
  it("UI32 the pool is built on first show and laid at each line's height inside a 364 px list", function()
    World.Boot(Stubs, World.DoNext())
    AHProfit.MainWindow.Reset()
    AHProfit.MainWindow.ShowTab("disenchant")
    Stubs.Slash("/ahp")
    assert_eq(AHProfit.MainWindow.Frames().doNext, nil, "not built while another tab shows")
    local ui = Open()
    assert_eq({ #ui.doNext.lines, ui.list:GetHeight(), ui.frame:GetHeight() }, { 28, 364, 480 },
              "480 − 82 (title, tabs, header) − 34 (footer)")
    local lines = Shown(ui)
    assert_eq({ #lines, lines[1].label:GetText(), lines[3].cells.item:GetText(), lines[3].badgeText:GetText() },
              { 17, "Now", "Thick Leather", "BUY" })
    assert_eq({ lines[8]:GetHeight(), lines[9]:GetHeight(), lines[7]:GetHeight() }, { 32, 32, 20 },
              "Scouting Gloves of the Monkey and Mageweave's long When wrap onto a second line")
    for _, row in ipairs(ui.rows) do assert_eq(row:IsShown(), false, "the other tabs' rows are hidden") end
    assert_eq({ ui.top:IsShown(), ui.details:IsShown() }, { true, true })
    AHProfit.MainWindow.ShowTab("disenchant")
    for _, line in ipairs(ui.doNext.lines) do assert_eq(line:IsShown(), false, "another tab hides the pool") end
    World.Unname(Stubs)
  end)

  it("A110 hovering an item shows the game's item tooltip; hovering When shows its text, then the best times", function()
    local ui = Open()
    local thick = Shown(ui)[3]
    thick.itemHit:GetScript("OnEnter")(thick.itemHit)
    assert_eq({ Stubs.tooltip.shown, Stubs.tooltip.hyperlink }, { true, "item:4304" })
    thick.itemHit:GetScript("OnLeave")(thick.itemHit)
    thick.whenHit:GetScript("OnEnter")(thick.whenHit)
    assert_eq({ Stubs.tooltip.shown, Stubs.tooltip.lines[1], Stubs.tooltip.lines[2] },
              { true, "sell Thu 19:00", "Best times · Thick Leather" })
    thick.whenHit:GetScript("OnLeave")(thick.whenHit)
    assert_eq(Stubs.tooltip.shown, false)
    World.Unname(Stubs)
  end)

  it("A109 hovering the bottom line's parts shows each one's list; clicking to decide opens Blacklist or Keep", function()
    World.Name(Stubs)
    World.Boot(Stubs, World.DoNext())
    AHProfitPlan.records = { [4234] = "1;Your record (30 d): 0 of 3 sold · expired 3× while cheapest" }
    AHProfitDB.doNextDetails = false                                 -- the compact list: the bottom line is last
    AHProfit.MainWindow.Reset()
    Stubs.Slash("/ahp")
    local ui = AHProfit.MainWindow.Frames()
    local lines = Shown(ui)
    local bottom = lines[#lines]
    local waiting, decide, unfunded = bottom.parts[1], bottom.parts[2], bottom.parts[3]
    assert_eq({ waiting.caption:GetText(), decide.caption:GetText() }, { "1 waiting · ", "2 to decide · " })
    unfunded:GetScript("OnEnter")(unfunded)
    assert_eq(Stubs.tooltip.lines[1], "Not funded · 3 rows, best first")
    unfunded:GetScript("OnLeave")(unfunded)
    decide:GetScript("OnMouseUp")(decide, "LeftButton")
    assert_eq(AHProfit.RowMenu.Frames().frame:IsShown(), true, "the menu for Heavy Leather")
    World.Unname(Stubs)
  end)

  it("A108 Details is on by default and kept in AHProfitDB across /reload: the capital line and every row", function()
    local ui = Open(nil, true)
    assert_eq({ AHProfitDB.doNextDetails, AHProfit.MainWindow.Details(), Shown(ui)[1].body:GetText() }, { nil, true,
      AHProfit.ViewModel.WithCoins("portfolio 35g 58s · 30% risk → limit 10g 67s 40c · capacity 6g 49s 40c · 24s 40c unallocated") })
    ui.details:Click()
    assert_eq({ AHProfitDB.doNextDetails, AHProfit.MainWindow.Details() }, { false, false })
    local o = World.DoNext()
    o.keepSaved = true
    World.Boot(Stubs, o)                                             -- /reload: the saved variables stay
    AHProfit.MainWindow.Reset()
    Stubs.Slash("/ahp")
    assert_eq({ AHProfit.MainWindow.Details(), AHProfit.MainWindow.Frames().doNext ~= nil }, { false, true })
    AHProfit.MainWindow.Frames().details:Click()
    assert_eq({ AHProfitDB.doNextDetails, AHProfit.MainWindow.Details() }, { true, true })
    World.Unname(Stubs)
  end)

  it("a bag change in combat redraws the window once combat ends, not during it", function()
    local ui = Open()
    local before = Shown(ui)[1].right:GetText()
    Stubs.EnterCombat()
    local refreshed = 0
    local real = AHProfit.MainWindow.Refresh
    AHProfit.MainWindow.Refresh = function() refreshed = refreshed + 1; real() end
    AHProfit.MainWindow.OnBags()
    assert_eq(refreshed, 0, "nothing in combat (SPEC §5.1)")
    Stubs.LeaveCombat()
    assert_eq({ refreshed, Shown(ui)[1].right:GetText() }, { 1, before })
    AHProfit.MainWindow.Refresh = real
    World.Unname(Stubs)
  end)

  it("A5 a drawing error is a footer line, never a popup; scrolling closes a tooltip left on a line", function()
    local ui = Open()
    local thick = Shown(ui)[3]
    thick.itemHit:GetScript("OnEnter")(thick.itemHit)
    AHProfit.MainWindow.Scroll(1)
    assert_eq(Stubs.tooltip.shown, false, "the line under the cursor now shows another row")
    local real = AHProfit.DoNextTab.Layout
    AHProfit.DoNextTab.Layout = function() error("boom") end
    AHProfit.MainWindow.Scroll(-1)
    assert_eq(ui.footer:GetText(), "couldn't draw: boom")
    AHProfit.DoNextTab.Layout = real
    AHProfit.MainWindow.Scroll(0)
    assert_eq(ui.footer:GetText(), "0 hidden by Min chance 50%")
    World.Unname(Stubs)
  end)

  it("Widths: Item fills what the other columns leave; a note runs from Item to the edge", function()
    Stubs.Reset()
    Stubs.LoadAddon()
    local item, when, note = AHProfit.DoNextTab.Widths(606)
    assert_eq({ item, when, note }, { 130, 190, 555 }, "606 − 47 (badge) − 427 (columns and gaps) − 2")
  end)
end)
