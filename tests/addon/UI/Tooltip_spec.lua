-- Specs for addon/AHProfit/UI/Tooltip.lua: the AHProfit block on item tooltips, gathered from the addon files and
-- the live state and drawn as two-column lines (SPEC §4.3 Tooltip; A21, TT4, TT6, TT51, TT24, TT27, TT30, R21). The lines' words are
-- TooltipView's (tests/addon/UI/TooltipView_spec.lua).

local Stubs = require("wow_stubs")
local UIWorld = require("ui_world")

local HOUR = 3600000
local NOW = 1760000000000

--- Log in with Linen in the market file (written 2 h ago, its price seen 30 min before that).
---@param level number|nil    Linen's price level, also its med7 (default 49c, the same as med30; SPEC §3.3)
---@param trend10 number|nil  Its trend in tenths of a percent a day (default 0)
---@param high number|nil     The level's high bound, also its p90 (default 60c); the low bound is 40c
---@param windows string|nil  Its "sell;buy" windows (default one sell window Sat 18:00-22:00, 7 weeks)
---@param dataWeeks number|nil Its weeks of data (default none: a file from before EX26)
---@return table  The tooltip stub
local function Boot(level, trend10, high, windows, dataWeeks)
  Stubs.Reset()
  local linen = table.concat({ 45, 20, 30, level or 49, 49, 40, high or 60, trend10 or 0, 480, "", 93, 86, 72, 45, 20, 42, 0, 900,
                               "", "", "", "", "", "", "", "", "", "", "", "", "", level or 49, 40, high or 60,
                               dataWeeks or "" }, ",")
                .. ";" .. (windows or "138:4:139:1120:7;")
  _G.AHProfitMarket = { schemaVersion = 1, exportVersion = 14, generatedAt = NOW - 2 * HOUR, checksum = "1:" .. #linen,
    charMarkets = { ["Amaya-Grommash"] = UIWorld.MARKET },
    markets = { [UIWorld.MARKET] = { observationsUntil = NOW - 2 * HOUR, curveHour = 0, I = { [2589] = linen }, C = {} } } }
  Stubs.Login()
  return Stubs.tooltip
end

--- The block's lines for an item now, as tooltip_world's TW.Texts writes them ("---" a divider, TT42).
---@param key number
---@return string[]
local function Texts(key)
  local out = {}
  for i, l in ipairs(AHProfit.Tooltip.Lines(key, NOW)) do
    if l.divider then out[i] = "---"
    elseif l.joined or l.indent then out[i] = AHProfit.TooltipView.JoinedText(l)
    else out[i] = l.label .. " | " .. l.value end
  end
  return out
end

--- The value of the line with a label.
---@param key number
---@param label string
---@return string|nil
local function ValueOf(key, label)
  for _, l in ipairs(AHProfit.Tooltip.Lines(key, NOW)) do
    if l.label == label then return l.value end
  end
  return nil
end

--- The value of the line under the one with a label (a title's values line, SPEC §4.3 M33b).
---@param key number
---@param label string
---@return string|nil
local function ValueUnder(key, label)
  local lines = AHProfit.Tooltip.Lines(key, NOW)
  for i, l in ipairs(lines) do
    if l.label == label then return lines[i + 1] and lines[i + 1].value end
  end
  return nil
end

describe("Tooltip", function()
  it("A21 hovering Linen in the bags adds the AHProfit block from the market file, the addon's own option first", function()
    local tip = Boot()
    assert_eq(Texts(2589), { "AHProfit | data 2 h old", "---", "Market Price  45c (2 h) · steady",
      "   (7d) 49c · (14d) — · (30d) 49c", "Market Inventory  93 listed now", "   (7d) — · (14d) — · (30d) —",
      "Sell Chance Now  — at 45c", "   (7d) — · (14d) — · (30d) —", "---",
      "Best Buy Time  no hour is reliably cheaper", "Best Sell Time  established", "   1. Sat 18:00–22:00 · 55c · +10c · 7 wk", "---",
      "Vendor Price  3c" })   -- (45 − 49) ÷ 49 = −8.2%: steady; a file from before M33b; the stub sells Linen at 3c
    Stubs.world.containers = { [0] = { size = 1, slots = { [1] = { id = 2589, count = 20 } } } }
    Stubs.FireEvent("BAG_UPDATE_DELAYED")
    Stubs.Advance(1)
    local texts = Texts(2589)
    assert_eq({ texts[3], texts[4], texts[#texts] },
              { "Do: POST now | Sells for 8s 55c · 90%", "   20× at 45c | ", "Inventory  Total: 20 · Bags: 20" })   -- 20 × 45 × 0.95
    Stubs.HoverItem(2589)
    local header, market = tip.doubles[1], tip.doubles[6]
    assert_eq({ header[1]:match("AHProfit"), header[2]:match("data 2 h old|r |T.-WHITE8X8:7:7:0:0:8:8:0:8:0:8:61:219:79|t|c") ~= nil },
              { "AHProfit", true })                                        -- a green dot: the data is fresh
    assert_eq({ tip.doubles[2][1], tip.doubles[2][2] }, { " ", " " })            -- a divider: a spacer line (TT42)
    assert_eq(tip.doubles[3][1]:match("^|c%x+Do: |r|c(%x+)POST|r"), "ffffd100")   -- the verb in POST's gold
    assert_eq({ market[1]:match("^|cffffd100Market Price|r  "), market[1]:match("steady$"), market[2] },
              { "|cffffd100Market Price|r  ", "steady", "" })   -- joined: the title in price gold, steady plain (TT42)
    assert_eq(header[2]:match("|t|c%x+ · — coverage|r$") ~= nil, true)   -- the dot follows the age, then the coverage (TT40)
    assert_eq(tip.doubles[4][1], "   20× at 45" .. AHProfit.ViewModel.COINS.c)   -- line 2, plain, with its coin (TT45, UI30)
  end)

  it("UI30 a tooltip line's left part draws its money with coins too", function()
    local tip = Boot()
    Stubs.world.containers = { [0] = { size = 1, slots = { [1] = { id = 2589, count = 20 } } } }
    Stubs.FireEvent("BAG_UPDATE_DELAYED")
    Stubs.Advance(1)
    Stubs.HoverItem(2589)
    local left = tip.doubles[4][1]                                     -- the Do's line 2: "20× at 45c" (TT45)
    assert_eq({ left:find("45" .. AHProfit.ViewModel.COINS.c, 1, true) ~= nil, left:find("45c", 1, true) }, { true, nil })
  end)

  it("A125 /ahp profit is retired: one line says profit always assumes everything sells", function()
    Boot()
    local line = "Profit now always assumes everything posted sells; quantities are sized so it does"
    Stubs.world.containers = { [0] = { size = 1, slots = { [1] = { id = 2589, count = 20 } } } }
    Stubs.FireEvent("BAG_UPDATE_DELAYED")
    Stubs.Advance(1)
    local before = Texts(2589)
    for _, cmd in ipairs({ "/ahp profit", "/ahp profit expected", "/ahp profit full" }) do
      Stubs.Slash(cmd)
      assert_eq(Stubs.chat[#Stubs.chat]:find(line, 1, true) ~= nil, true, cmd)
    end
    assert_eq({ AHProfitDB.profitMode, Texts(2589) }, { nil, before })          -- nothing stored, the tooltip unchanged
  end)

  it("TT6 the price at best time includes the trend up to the window's best hour", function()
    Boot(nil, 20)                                                   -- +2%/day; Sat 19:00 UTC is 2.42 days away
    assert_eq(ValueUnder(2589, "Best Sell Time"), "1. Sat 18:00–22:00 · 58c · +13c · 7 wk")   -- floor(49 × 1.12 × 1.0484 + 0.5), − 45c now
    local Prices = AHProfit.Engine.Prices
    assert_eq({ Prices.SlotPrice(49, 1.12, 2, 2), Prices.SlotPrice(49, 1.12, 9, 2), Prices.SlotPrice(49, 1.12, -9, 2) },
              { 57, 60, 49 })                                       -- clamped to ±5%/day
    assert_eq(Prices.DaysUntilSlot(80, NOW - (NOW % HOUR)), 0)     -- Thu 08:00 UTC is this hour's start
  end)

  it("R21 the price at best time starts from the price level", function()
    Boot(60, nil, 80)
    assert_eq(ValueUnder(2589, "Best Sell Time"), "1. Sat 18:00–22:00 · 67c · +22c · 7 wk")   -- 60c × 1.12 = 67.2c, under 80c
  end)

  it("TT51 the price at best time stays within the level's bounds", function()
    Boot(49, nil, 54)                                               -- the high bound 54c: 54.88c is lowered to it
    assert_eq(ValueUnder(2589, "Best Sell Time"), "1. Sat 18:00–22:00 · 54c · +9c · 7 wk")
  end)

  it("W18 a selling window the level's bound prices at the level is no best time", function()
    Boot(60, nil, nil, nil, 6)                                      -- 60c x 1.12 = 67.2c, lowered to the 60c high bound
    assert_eq(ValueOf(2589, "Best Time"), "price is steady")        -- the plan keeps the window; the tooltip doesn't
    assert_eq(ValueOf(2589, "Best Sell Time"), nil)
  end)

  it("W20 a buying window the trend prices above the level is no best time", function()
    Boot(49, 50, nil, ";26:4:27:950:6:900", 6)                     -- +5%/day; Tue 03:00 UTC is 4.75 days away
    -- 49c x 0.95 = 46.55c passes W19, but the plan prices it 49c x 0.95 x 1.15 (the trend's cap) = 53.5c -> 54c
    assert_eq(AHProfit.DoNextLines.WindowPrice(AHProfit.Market.Item(2589), { how = 0.95, best = 27 }, NOW), 54)
    assert_eq(ValueOf(2589, "Best Time"), "price is steady")
    assert_eq(ValueOf(2589, "Best Buy Time"), nil)
  end)

  it("TT38 the tooltip shows each side's top 3 windows seen in 2 weeks or more, priced as the plan prices them", function()
    Boot(nil, nil, nil, "138:4:139:1120:6/90:3:91:1100:1/40:2:41:1080:3/60:2:61:1060:2/10:2:11:1050:4;26:4:27:950:5:900", 6)
    local texts = Texts(2589)
    local from = 0
    for i, t in ipairs(texts) do if t == "Best Buy Time  pattern" then from = i end end
    assert_eq({ texts[from + 1], texts[from + 2], texts[from + 3], texts[from + 4], texts[from + 5], texts[from + 6] },
              { "   1. Tue 02:00–06:00 · 47c · +2c · 5/6 wk", "Best Sell Time  established", "   1. Sat 18:00–22:00 · 55c · +10c · 6/6 wk",
                "   2. Tue 16:00–18:00 · 53c · +8c · 3/6 wk", "   3. Wed 12:00–14:00 · 52c · +7c · 2/6 wk", "---" })
    -- 49c x 0.95 = 46.6c -> 47c, x 1.12 -> 55c, x 1.08 -> 53c, x 1.06 -> 52c, against 45c now; Thu 18:00 (1 week) is
    -- skipped and Mon 10:00 is a fourth
  end)

  it("A21 a newer in-game scan's price replaces the file's, and the deltas follow it", function()
    Boot()
    AHProfit.Scan.Replicate.LastBook = function() return { at = NOW, book = { [2589] = { [40] = { [101] = 1 } } } } end
    assert_eq(ValueOf(2589, "Market Price"), "40c now · low")                     -- (40 − 49) ÷ 49 = −18.4%
    assert_eq(ValueOf(2589, "Market Inventory"), "20 listed now")                     -- the scan's 20 units (TT27)
    assert_eq(ValueOf(2589, "Sell Chance Now"), "— at 45c")       -- the price it was made at, not the scan's (M33b)
  end)

  it("TT30 what you hold of an item across your characters, by place: bags, bank, mail, then the AH", function()
    Boot()
    local Inventory = AHProfit.Capture.Inventory
    AHProfitDB.inventory = { ["Amaya-Grommash"] = { bags = Inventory.Encode({ { key = 2589, qty = 4 } }),
                                                    bank = Inventory.Encode({ { key = 2589, qty = 1 } }) },
                             ["Brugan-Grommash"] = { mail = Inventory.Encode({ { key = 2589, qty = 24 } }) } }
    AHProfitDB.ownAuctions = { ["Brugan-Grommash"] = { ends = "2589,20," .. (NOW + HOUR) .. ",45" } }
    assert_eq(ValueOf(2589, "Inventory"), "Total: 49 · Bags: 4 · Bank: 1 · Mail: 24 · AH: 20")
    AHProfitDB.ownAuctions = { ["Brugan-Grommash"] = { ends = "2589,20," .. (NOW - HOUR) .. ",45" } }   -- ended: not held
    assert_eq(ValueOf(2589, "Inventory"), "Total: 29 · Bags: 4 · Bank: 1 · Mail: 24")
  end)

  it("A21 an item without market data shows two lines; a broken lookup adds nothing", function()
    local tip = Boot()
    assert_eq(Texts(2840), { "AHProfit | data 2 h old", "no market data yet | " })
    Stubs.HoverItem(2840)
    assert_eq(#tip.doubles, 2)
    AHProfit.Tooltip.Lines = function() error("boom") end
    Stubs.HoverItem(2589)
    assert_eq(tip.doubles, {})
  end)

  it("TT4 the disenchant line shows only when one of your characters can disenchant the item", function()
    Boot()
    Stubs.ITEM_NAMES[6585], Stubs.ITEM_COLORS[6585] = "Scouting Gloves", "1eff00"
    Stubs.ITEM_CLASSES[6585] = 4
    local gloves = "800,1,30,1100,1100,,,0,,,1,50,,,1,,0,500;;"
    local dust = "300,20,30,300,300,,,0,,,1,50,,,20,285,0,900;;"
    AHProfitMarket.markets[UIWorld.MARKET].I[6585], AHProfitMarket.markets[UIWorld.MARKET].I[10940] = gloves, dust
    AHProfitMarket.checksum = "3:" .. (#AHProfitMarket.markets[UIWorld.MARKET].I[2589] + #gloves + #dust)
    AHProfit.Market.Reset()
    assert_eq(ValueOf(6585, "Disenchant Value"), nil)
    AHProfitDB.professions["Amaya-Grommash"] = { Enchanting = { skill = 100, max = 150 } }
    assert_eq(ValueOf(6585, "Disenchant Value") ~= nil, true)
    Stubs.ITEM_NAMES[6585], Stubs.ITEM_COLORS[6585], Stubs.ITEM_CLASSES[6585] = "Scouting Gloves", nil, nil
  end)

  it("TT43 Disenchant Value always shows for a Bind on Equip item not yet bound; soulbound ones need your Enchanting", function()
    Boot()
    Stubs.ITEM_NAMES[6585], Stubs.ITEM_COLORS[6585] = "Scouting Gloves", "1eff00"
    Stubs.ITEM_CLASSES[6585], Stubs.ITEM_BIND[6585] = 4, 2
    local gloves = "800,1,30,1100,1100,,,0,,,1,50,,,1,,0,500;;"
    local dust = "300,20,30,300,300,,,0,,,1,50,,,20,285,0,900;;"
    AHProfitMarket.markets[UIWorld.MARKET].I[6585], AHProfitMarket.markets[UIWorld.MARKET].I[10940] = gloves, dust
    AHProfitMarket.checksum = "3:" .. (#AHProfitMarket.markets[UIWorld.MARKET].I[2589] + #gloves + #dust)
    AHProfit.Market.Reset()
    --- Whether the block has a Disenchant Value line, and the line under it.
    ---@param bound boolean|nil
    ---@return boolean, string|nil
    local function Shown(bound)
      local lines = AHProfit.Tooltip.Lines(6585, NOW, bound)
      for i, l in ipairs(lines) do if l.label == "Disenchant Value" then return true, lines[i + 1].label end end
      return false, nil
    end
    assert_eq({ Shown() }, { true, "75% · 2.5 Strange Dust @ 3s" })      -- BoE, nobody has Enchanting: shown
    assert_eq(Shown(true), false)                                         -- worn, so soulbound: Enchanting needed
    Stubs.ITEM_BIND[6585] = 1
    assert_eq(Shown(), false)                                             -- Bind on Pickup
    AHProfitDB.professions["Amaya-Grommash"] = { Enchanting = { skill = 100, max = 150 } }
    assert_eq({ (Shown()), (Shown(true)) }, { true, true })                 -- with Enchanting, every binding (TT4)
    Stubs.ITEM_NAMES[6585], Stubs.ITEM_COLORS[6585], Stubs.ITEM_CLASSES[6585], Stubs.ITEM_BIND[6585] = "Scouting Gloves", nil, nil, nil
  end)

  it("TT44 Disenchant Value shows for a bound item without market data when you can disenchant it", function()
    Boot()
    Stubs.ITEM_NAMES[6585], Stubs.ITEM_COLORS[6585] = "Scouting Gloves", "1eff00"
    Stubs.ITEM_CLASSES[6585], Stubs.ITEM_BIND[6585] = 4, 1                -- Bind on Pickup: never listed, no row
    local dust = "300,20,30,300,300,,,0,,,1,50,,,20,285,0,900;;"
    AHProfitMarket.markets[UIWorld.MARKET].I[10940] = dust
    AHProfitMarket.checksum = "2:" .. (#AHProfitMarket.markets[UIWorld.MARKET].I[2589] + #dust)
    AHProfit.Market.Reset()
    assert_eq(Texts(6585), { "AHProfit | data 2 h old", "no market data yet | " })
    AHProfitDB.professions["Amaya-Grommash"] = { Enchanting = { skill = 100, max = 150 } }
    assert_eq(Texts(6585), { "AHProfit | data 2 h old", "no market data yet | ", "---",
      "Disenchant Value  5s 63c", "   75% · 2.5 Strange Dust @ 3s = 5s 63c",                -- 0.75 × 2.5 × 300 = 562.5c
      "   20% · 1.5 Item 10939 · no price", "   5% · 1 Item 10978 · no price" })   -- no AH price: no comparison
    Stubs.ITEM_NAMES[6585], Stubs.ITEM_COLORS[6585], Stubs.ITEM_CLASSES[6585], Stubs.ITEM_BIND[6585] = "Scouting Gloves", nil, nil, nil
  end)

  it("the plan's action for this character comes before the addon's own option", function()
    Boot()
    UIWorld.Plan({ { id = "p", kind = "post", key = 2589, qty = 20, price = 55, at = NOW + 26 * HOUR, net = 1046, chance = 92,
                     peak = NOW + 34 * HOUR } })
    AHProfit.Plan.Reset()
    local texts = Texts(2589)
    assert_eq({ texts[3], texts[4] }, { "Do: POST Fri 10:53–18:53 | Sells for 10s 45c · 92%", "   20× at 55c · +22% vs now | " })
  end)
  it("TT53 a mover's line after Price history: risers and fallers, both, neither, a missed run, any gate", function()
    Stubs.Reset()
    local MV = UIWorld.MV
    for key, name in pairs(UIWorld.MV_NAMES) do Stubs.ITEM_NAMES[key] = name end
    UIWorld.Market({ [13463] = UIWorld.Item(3140, 86, 900), [2565] = UIWorld.Item(567, 86, 900),
                     [2772] = UIWorld.Item(4000, 86, 200), [2589] = UIWorld.Item(45, 86, 48),
                     [4306] = UIWorld.Item(70, 80, 60) }, NOW - 2 * HOUR)
    local linenUp = "2589;30;45;45;50;45;3;20786;rising;48;10;20;20;0;c;Tailoring;stash;1"
    local linenDown = "2589;60;45;45;-25;45;3;20786;falling;48;10;20;20;0;c;Tailoring;use;1"
    UIWorld.Movers({ MV.dreamfoil, MV.iron, linenUp }, { MV.chimera, linenDown })
    Stubs.Login()
    AHProfitDB.movers = { gate = 500 }
    local dream, chimera, linen = Texts(13463), Texts(2565), Texts(2589)
    assert_eq({ dream[4], dream[5], dream[6] }, { "   (7d) — · (14d) — · (30d) —",
      "Riser  +132% over 14s 66c · held 8 d · hold, don't add", "Market Inventory  90 listed now" }, "after Price history")
    assert_eq({ chimera[5], chimera[6] }, { "Faller  −31% under 9s 78c · new", "   cheap to use, don't flip" },
              "past 320 px What to do goes on the line under (TT31)")
    assert_eq({ linen[8], linen[9], linen[10] }, { "Riser  +50% over 30c · held 3 d · stash yours",
      "Faller  −25% under 60c · held 3 d", "   cheap to use, don't flip" }, "in both lists: riser first")
    local plain = Texts(4306)
    assert_eq(plain[5], "Market Inventory  90 listed now", "in neither list: no line")
    assert_eq(Texts(2772)[5], "Riser  +30% over 30s · held 5 d · buy to hoard", "a gate-1 riser at the tab's 500g gate")
    --- The drawn line of an item that starts with a title.
    ---@param key number
    ---@param title string
    ---@param nowMs number
    ---@return table, string  The line and its drawn left text
    local function Drawn(key, title, nowMs)
      for _, l in ipairs(AHProfit.Tooltip.Lines(key, nowMs)) do
        if l.label == title then return l, (AHProfit.Tooltip.Draw(l)) end
      end
    end
    local _, riser = Drawn(13463, "Riser", NOW)
    local _, faller = Drawn(2565, "Faller", NOW)
    assert_eq({ riser:find("|cffffd100Riser|r", 1, true) ~= nil, riser:find("|cff3ddb4f+132%|r", 1, true) ~= nil,
                faller:find("|cffff493d−31%|r", 1, true) ~= nil, faller:find("|cffffaf2dnew|r", 1, true) ~= nil },
              { true, true, true, true }, "the title in the price colour, the change green or red, new amber")
    local late = UIWorld.MV_BUILT + 27 * HOUR
    local lines, grey, under = AHProfit.Tooltip.Lines(13463, late), nil, nil
    for i, l in ipairs(lines) do if l.label == "Riser" then grey, under = l, lines[i + 1] end end
    assert_eq({ grey.muted, grey.labelMuted, #grey.spans, AHProfit.TooltipView.JoinedText(under), under.muted },
              { true, true, 0, "   hold, don't add (as of Wed Dec 2)", true }, "a missed run: greyed, as of its day")
    for _, key in ipairs({ 13463, 2565, 2589, 2772 }) do
      for _, l in ipairs(AHProfit.Tooltip.Lines(key, NOW)) do
        assert_eq(AHProfit.TooltipView.LineWidth(l) <= 320, true, AHProfit.TooltipView.JoinedText(l))
      end
    end
    UIWorld.UnnameMovers(Stubs)
  end)
end)
