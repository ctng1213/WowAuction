-- Specs for addon/AHProfit/UI/MoversView.lua: the Movers tab, its hover, the tooltip's Mover line and the login
-- notice (SPEC §4.3 Movers). The rows are the market file's strings (SPEC §3.5 The movers), decoded as the addon does.

local Stubs = require("wow_stubs")

local THROUGH, BUILT = 20789, 1796288400000            -- through Wed Dec 2; analysed Thu Dec 3 09:00 UTC
local HOUR = 3600000
local DREAMFOIL = "13463;1466;3140;3405;132;3405;8;20782;rising;20832;3054;3395;2551;1;c;Herbalism;hold;4"
local GEAR = "2;630000;800000;800000;27;3405;8;20782;rising;30;1890;3395;2551;1;g;;hold;4"
local SWIFT = "2452;5000;7000;6800;36;7000;2;20788;holding;300;150;100;90;0;c;Herbalism;stash;2"
local IRON = "2772;3000;4000;3900;30;4000;5;20785;holding;200;60;500;480;0;c;Mining;buy;1"
local RING = "13096;800000;1200000;1100000;38;1200000;4;20786;rising;40;3200;8;7;0;g;;buy;3"
local HIDE = "15407;293998;215095;211848;-28;202797;8;20782;falling;1158;34045;182;91;1;c;Leatherworking;use;4"
local UNDEATH = "12808;2946;2265;2399;-19;2117;4;20786;recovering;2580;760;771;509;1;c;Monster/Alchemy;bounce;4"
local CHIMERA = "2565;978;567;679;-31;679;2;20788;falling;3715;363;1010;1016;0;c;Skinning;use;1"
local NAMES = { [13463] = "Dreamfoil", [2] = "Gear piece", [2452] = "Swiftthistle", [2772] = "Iron Ore",
                [13096] = "Blue Pearl Ring", [15407] = "Cured Rugged Hide", [12808] = "Essence of Undeath",
                [2565] = "Chimera Leather" }

--- The addon loaded, and its ViewModel.
---@return table
local function VM()
  Stubs.Reset()
  Stubs.Login()
  return AHProfit.ViewModel
end

--- A Market.Movers table from row strings.
---@param up string[]
---@param down string[]
---@param extra table|nil  Fields to override
---@return table
local function Movers(up, down, extra)
  --- One side's decoded rows.
  ---@param texts string[]
  ---@return table
  local function Side(texts)
    local rows = {}
    for _, t in ipairs(texts) do rows[#rows + 1] = AHProfit.Market.DecodeMover(t) end
    return { rows = rows, bad = 0 }
  end
  local m = { carried = true, through = THROUGH, built = BUILT, short = { up = "", down = "" },
              up = Side(up), down = Side(down) }
  for k, v in pairs(extra or {}) do m[k] = v end
  return m
end

--- The tab's context.
---@param over table|nil
---@return table
local function Ctx(over)
  local ctx = { side = "up", gold = 50, kind = "all", held = {}, nowMs = BUILT + HOUR,
                lookOf = function(key) return { name = NAMES[key] or ("item " .. key), quality = 1 } end }
  for k, v in pairs(over or {}) do ctx[k] = v end
  return ctx
end

--- The rows' keys in order.
---@param rows table[]
---@return number[]
local function Keys(rows)
  local out = {}
  for _, r in ipairs(rows) do out[#out + 1] = r.key end
  return out
end

--- A117's holdings: Amaya bags 4 and mail 2, Tessa bank 3 and AH 5 (one ended auction of 2), Brugan elsewhere 10.
---@param vm table
---@param extra table|nil  More rows for Amaya's bags { key, qty }
---@return table           MoverHeld's map
local function Held(vm, extra)
  local Inventory = AHProfit.Capture.Inventory
  local now = BUILT + HOUR
  local bags = { { key = 13463, qty = 4 } }
  for _, e in ipairs(extra or {}) do bags[#bags + 1] = { key = e[1], qty = e[2] } end
  local db = {
    inventory = { ["Amaya-Grommash"] = { bags = Inventory.Encode(bags), mail = Inventory.Encode({ { key = 13463, qty = 2 } }) },
                  ["Tessa-Grommash"] = { bank = Inventory.Encode({ { key = 13463, qty = 3 } }) },
                  ["Brugan-Other"] = { bags = Inventory.Encode({ { key = 13463, qty = 10 } }) } },
    ownAuctions = { ["Tessa-Grommash"] = { ends = "13463,5," .. (now + 3 * HOUR) .. ",;13463,2," .. (now - 24 * HOUR) .. "," } },
  }
  return vm.MoverHeld(db, now, function(id) return id ~= "Brugan-Other" end)
end

describe("MoversView", function()
  it("names a UTC day as the page does", function()
    local vm = VM()
    assert_eq({ vm.MoverDay(THROUGH, true), vm.MoverDay(20782, false), vm.MoverDay(0, true), vm.MoverDay(19782, true) },
              { "Wed Dec 2", "Nov 25", "Thu Jan 1", "Thu Feb 29" })
  end)

  it("writes money as the dashboard's movers page does", function()
    local vm = VM()
    assert_eq({ vm.MoverMoney(293998), vm.MoverMoney(1466), vm.MoverMoney(3405), vm.MoverMoney(10005),
                vm.MoverMoney(12345678), vm.MoverMoney(5), vm.MoverMoney(0), vm.MoverMoney(nil) },
              { "29g 39s", "14s 66c", "34s 5c", "1g 0s", "1,234g 56s", "5c", "0c", "—" })
    -- A tab cell drops the silver from 100g up (the user, 2026-12-05): "202g 50s" was cut in its 52 px cell.
    assert_eq({ vm.MoverCellMoney(2025099), vm.MoverCellMoney(999999), vm.MoverCellMoney(12345678), vm.MoverCellMoney(nil) },
              { "202g", "99g 99s", "1,234g", "—" })
  end)

  it("the tab lists a side at a gate and a kind, in the file's order (A115's view half)", function()
    local vm = VM()
    local m = Movers({ DREAMFOIL, GEAR, SWIFT, IRON, RING }, { HIDE })
    local tab = vm.MoverTab(m, Ctx())
    assert_eq({ tab.label, tab.switch.up, tab.switch.down }, { "Movers 5/1", "Risers 5", "Fallers 1" })
    assert_eq(Keys(tab.rows), { 13463, 2, 2452, 2772, 13096 })
    local d = tab.rows[1]
    assert_eq({ d.before, d.now, d.change, d.changeColor, d.days, d.state, d.stateColor, d.traded, d.phrase, d.sub, d.new },
              { "14s 66c", "31s 40c", "+132%", "pos", "8 d", "rising", "pos", "3,054g", "hold, don't add",
                "Herbalism · commodity", false })
    assert_eq({ tab.rows[3].new, tab.rows[2].sub, tab.rows[4].phrase }, { true, "gear", "buy to hoard" })
    assert_eq(tab.footer, "Movers through Wed Dec 2 · 5 risers at 50g a day or more · 0 you hold")
    local at250 = vm.MoverTab(m, Ctx({ gold = 250 }))
    assert_eq({ at250.label, Keys(at250.rows) }, { "Movers 3/1", { 13463, 2, 13096 } })
    local gear = vm.MoverTab(m, Ctx({ gold = 250, kind = "g" }))
    assert_eq({ gear.switch.up, Keys(gear.rows) }, { "Risers 3", { 2, 13096 } })
    local fallers = vm.MoverTab(m, Ctx({ gold = 250, kind = "g", side = "down" }))
    assert_eq({ #fallers.rows, fallers.empty }, { 0, "No gear faller trades 250g a day or more." })
    local hide = vm.MoverTab(m, Ctx({ side = "down" })).rows[1]
    assert_eq({ hide.change, hide.changeColor, hide.stateColor, hide.phrase }, { "−28%", "neg", "neg", "cheap to use, don't flip" })
  end)

  it("A116 the tab's states: no movers, too little history, nothing at the gate, a missed run", function()
    local vm = VM()
    for _, m in ipairs({ vm.MoverTab(nil, Ctx()), vm.MoverTab({ carried = false }, Ctx()) }) do
      assert_eq({ m.label, #m.rows, m.empty }, { "Movers", 0, "This market's data does not carry movers yet. Update AHSync." })
    end
    local short = "Needs 9 days of hourly prices; this market has 6. Risers appear on their own once it does."
    local s = vm.MoverTab(Movers({}, {}, { short = { up = short, down = "" } }), Ctx())
    assert_eq({ #s.rows, s.empty }, { 0, short })
    local thin = vm.MoverTab(Movers({ SWIFT, IRON, RING }, {}), Ctx({ gold = 500 }))
    assert_eq(thin.empty, "No item has held a 20% rise for two days. That is the usual state of a quiet market. "
      .. "3 risers trade less than 500g a day; lower Min traded to see them.")
    local none = vm.MoverTab(Movers({}, {}), Ctx({ side = "down" }))
    assert_eq(none.empty, "No steady item has held a 20% drop for two days.")
    local m = Movers({ DREAMFOIL }, {})
    local onTime = vm.MoverTab(m, Ctx({ nowMs = BUILT + 26 * HOUR }))
    assert_eq({ onTime.greyed, onTime.footer }, { false, "Movers through Wed Dec 2 · 1 riser at 50g a day or more · 0 you hold" })
    local late = vm.MoverTab(m, Ctx({ nowMs = BUILT + 26 * HOUR + 60000 }))
    assert_eq({ late.greyed, #late.rows, late.footer },
              { true, 1, "The list is as of Wed Dec 2: the daily analysis that adds the newer days is overdue." })
  end)

  it("A117 you hold counts this market's characters' bags, bank, mail and live auctions", function()
    local vm = VM()
    local held = Held(vm)
    assert_eq(held[13463], { total = 14, places = { { "Amaya", "bags", 4 }, { "Amaya", "mail", 2 }, { "Tessa", "bank", 3 },
                                                     { "Tessa", "AH", 5 } } })
    local tab = vm.MoverTab(Movers({ DREAMFOIL, GEAR }, {}), Ctx({ held = held }))
    assert_eq({ tab.rows[1].sub, tab.rows[2].sub }, { "Herbalism · commodity · you hold 14", "gear" })
    assert_eq(tab.footer, "Movers through Wed Dec 2 · 2 risers at 50g a day or more · 1 you hold")
  end)

  it("a row's hover gives the dashboard's other columns and what to do (A118's view half)", function()
    local vm = VM()
    local m = Movers({ DREAMFOIL }, { HIDE })
    local d = vm.MoverTab(m, Ctx({ held = Held(vm) })).rows[1]
    assert_eq(vm.MoverHover(d, "up", THROUGH), {
      { title = "Dreamfoil · riser" },
      { title = "Rise", text = "+132% since Nov 25 · held 8 d · rising" },
      { text = "Before 14s 66c · Peak 34s 5c · yesterday 34s 5c" },
      { title = "Listed", text = "3,395 (was 2,551) · supply up" },
      { title = "Sold/day", text = "20,832 · traded 3,054g" },
      { title = "You hold", text = "14 · Amaya bags 4 · Amaya mail 2 · Tessa bank 3 · Tessa AH 5" },
      { title = "What to do", text = "hold, don't add" },
      { text = "Hold, don't add: supply is up." } })
    local h = vm.MoverHover(vm.MoverTab(m, Ctx({ side = "down" })).rows[1], "down", THROUGH)
    assert_eq({ h[2].text, h[3].text, #h, h[#h].text }, { "−28% since Nov 25 · held 8 d · falling",
      "Before 29g 39s · Low 20g 27s · yesterday 21g 18s", 7, "Cheap to use, don't flip: a commodity; 7 in 10 are "
      .. "still down three days later, so buy it for your own crafting, not to resell." })
  end)

  it("the login notice names held movers once per daily list (A119's view half)", function()
    local vm = VM()
    local held = Held(vm, { { 12808, 40 } })
    local m = Movers({ DREAMFOIL, GEAR }, { HIDE, UNDEATH })
    --- The notice for a list, with this test's holdings.
    ---@param movers table
    ---@param noticed number|nil
    ---@param over table|nil
    ---@return string[], number|nil
    local function Notice(movers, noticed, over)
      local ctx = { held = held, nowMs = BUILT + HOUR, noticed = noticed, enabled = true,
                    linkOf = function(key) return "[" .. NAMES[key] .. "]" end }
      for k, v in pairs(over or {}) do ctx[k] = v end
      return vm.MoverNotice(movers, ctx)
    end
    local lines, noticed = Notice(m, nil)
    assert_eq({ lines, noticed }, { { "1 item you hold is rising: [Dreamfoil] +132% (hold, don't add).",
      "1 item you hold is falling: [Essence of Undeath] −19% (bouncing back). Type /ahp movers to see them." }, THROUGH })
    assert_eq({ Notice(m, THROUGH) }, { {}, THROUGH })                             -- a /reload, another character
    local nextDay = Movers({ DREAMFOIL }, {}, { through = THROUGH + 1, built = BUILT + 24 * HOUR })
    assert_eq({ Notice(nextDay, THROUGH, { nowMs = BUILT + 25 * HOUR }) },
              { { "1 item you hold is rising: [Dreamfoil] +132% (hold, don't add). Type /ahp movers to see them." }, THROUGH + 1 })
    local six, texts = {}, { DREAMFOIL, GEAR, SWIFT, IRON, RING, "13467;1000;1500;1500;50;1500;3;20787;rising;100;10;5;5;0;c;;buy;1" }
    NAMES[13467] = "Sixth"
    for _, t in ipairs(texts) do six[#six + 1] = { tonumber(t:match("^(%d+)")), 1 } end
    local many = vm.MoverNotice(Movers(texts, {}), { held = Held(vm, six), nowMs = BUILT + HOUR, enabled = true,
      linkOf = function(key) return "[" .. NAMES[key] .. "]" end })
    assert_eq(many, { "6 items you hold are rising: [Dreamfoil] +132% (hold, don't add), [Gear piece] +27% (hold, "
      .. "don't add), [Swiftthistle] +36% (stash yours) and 3 more. Type /ahp movers to see them." })
    assert_eq({ Notice(m, nil, { held = {} }) }, { {}, THROUGH })                  -- nothing held: silent, but noted
    assert_eq({ Notice(m, nil, { nowMs = BUILT + 26 * HOUR + 60000 }) }, { {}, nil })   -- a missed run: not noted
    assert_eq({ Notice({ carried = false }, 5) }, { {}, 5 })
  end)

  it("with the notice off nothing is printed and the list counts as announced (A120's view half)", function()
    local vm = VM()
    local lines, noticed = vm.MoverNotice(Movers({ DREAMFOIL }, {}), { held = Held(vm), nowMs = BUILT + HOUR,
      noticed = nil, enabled = false, linkOf = tostring })
    assert_eq({ lines, noticed }, { {}, THROUGH })
  end)

  it("the tooltip's Mover lines (TT53's view half)", function()
    local vm = VM()
    local m = Movers({ DREAMFOIL }, { HIDE, CHIMERA })
    local of = { up = m.up.rows[1] }
    assert_eq(vm.MoverTooltipLines(of, m, BUILT + HOUR), { { title = "Riser", change = "+132%", color = "pos",
      text = "over 14s 66c · held 8 d · hold, don't add", new = false, greyed = false, lead = "over 14s 66c · held 8 d",
      phrase = "hold, don't add", asOf = "" } })
    local chimera = vm.MoverTooltipLines({ down = m.down.rows[2] }, m, BUILT + HOUR)[1]
    assert_eq({ chimera.title, chimera.change, chimera.color, chimera.text, chimera.new },
              { "Faller", "−31%", "neg", "under 9s 78c · new · cheap to use, don't flip", true })
    local both = vm.MoverTooltipLines({ up = m.up.rows[1], down = m.down.rows[1] }, m, BUILT + HOUR)
    assert_eq({ both[1].title, both[2].title }, { "Riser", "Faller" })
    assert_eq(vm.MoverTooltipLines(nil, m, BUILT + HOUR), {})
    local late = vm.MoverTooltipLines(of, m, BUILT + 27 * HOUR)[1]
    assert_eq({ late.greyed, late.text }, { true, "over 14s 66c · held 8 d · hold, don't add (as of Wed Dec 2)" })
    local fading = AHProfit.Market.DecodeMover("1;1000;1150;1150;15;1500;10;20780;fading;100;10;5;5;0;c;;sell;1")
    assert_eq({ vm.MoverChange(fading, "up") }, { "+15%", "amber" })
  end)

  it("the bar steps Kind and Min traded in a cycle, and the label counts both sides at the gate", function()
    local vm = VM()
    assert_eq({ vm.MoverNext(vm.MOVER_KINDS, "all"), vm.MoverNext(vm.MOVER_KINDS, "g"), vm.MoverNext(vm.MOVER_GATES, 500),
                vm.MoverNext(vm.MOVER_GATES, 75) }, { "c", "all", 50, 50 })
    local m = Movers({ DREAMFOIL, GEAR, SWIFT, IRON, RING }, { HIDE })
    assert_eq(vm.MoverBar(vm.MoverTab(m, Ctx({ gold = 250, kind = "c" })), "c", 250),
              { up = "Risers 3", down = "Fallers 1", kind = "Kind: Commodities", gate = "Min traded: 250g / day" })
    assert_eq({ vm.MoverLabel(m, 500), vm.MoverLabel(nil, 50), vm.MoverLabel({ carried = false }, 50) },
              { "Movers 2/1", "Movers", "Movers" })
  end)

  it("FM94 the tab's footer counts the rows that could not be read", function()
    local vm = VM()
    local m = Movers({ DREAMFOIL }, {})
    m.up.bad = 4
    assert_eq(vm.MoverTab(m, Ctx()).footer,
              "Movers through Wed Dec 2 · 1 riser at 50g a day or more · 0 you hold · 4 rows could not be read")
    m.up.bad = 1
    assert_eq(vm.MoverTab(m, Ctx()).footer:sub(-26), "· 1 row could not be read")
  end)
end)
