-- Specs for addon/AHProfit/UI/DoNextLines.lua: the Portfolio tab's Do next lines and the text of its hovers
-- (SPEC §3.4D.11; A107-A110). The frames that draw them are checked by DoNextTab_spec.lua and tests/visual (UI32).

local Stubs = require("wow_stubs")
local World = require("portfolio_world")

--- The tab's lines through WindowLines, as the window asks for them.
---@param details boolean|nil
---@param minChance number|nil  Percent, default 50
---@return table  WindowLines.Lines' result
local function Tab(details, minChance)
  return AHProfit.WindowLines.Lines("portfolio", World.NOW, 314000, minChance or 50, nil, details)
end

--- Lines as short texts: "row BUY Thick Leather ×30 1g 71s +44s 80c 90% sell Thu 19:00", "note …", "group Now …".
---@param lines table[]
---@return string[]
local function Texts(lines)
  local out = {}
  for i, l in ipairs(lines) do
    if l.lineKind == "row" then
      out[i] = table.concat({ "row", l.action, l.item, l.qty, l.cost, l.net, l.chance, l.when }, " ")
    elseif l.lineKind == "group" then
      out[i] = "group " .. l.label .. " · " .. l.right
    elseif l.lineKind == "bottom" then
      local parts = {}
      for j, p in ipairs(l.parts) do parts[j] = p.text end
      out[i] = "bottom " .. table.concat(parts, " · ")
    else
      out[i] = l.lineKind .. (l.text and (" " .. l.text) or "") .. (l.title and (" " .. l.title) or "")
    end
  end
  return out
end

--- A tooltip's lines as text: "left | right" or the text.
---@param tip table
---@return string[]
local function TipTexts(tip)
  local out = {}
  for i, l in ipairs(tip.lines) do out[i] = l.text or (l.left .. " | " .. l.right) end
  return out
end

describe("DoNextLines", function()
  it("A107 the Do next world: header, Now with its notes and its cut, Later with its path, the bottom line", function()
    World.Name(Stubs)
    World.Boot(Stubs, World.DoNext())
    local out = Tab()
    assert_eq({ out.top.text, out.footer, out.right }, { "free 21g · tied up 70s · this list +88s 42c · snapshot 10:38",
      "0 hidden by Min chance 50%", "Today = the Now group" })
    assert_eq(Texts(out.lines), {
      "group Now · 8 actions · +81s 12c", "colhead",
      "row BUY Thick Leather ×30 1g 71s +44s 80c 90% sell Thu 19:00",
      "note or buy Tue 20:00, when cheaper, for +10s 20c extra profit",
      "row MAIL Copper Bar ×2 — — — to Brugan", "note for Copper Rod +24s today 18:00",
      "row CRAFT Runed Copper Rod ×1 37s +16s 30c 90% sell Sun 18:00",
      "row DE Scouting Gloves of the Monkey ×1 8s +6s 25c 90% sell today 18:00",
      "row MAIL Mageweave Cloth ×10 — +6s — collect mail: 15 sold, 25s 65c waiting",
      "row DE Embossed Leather Gloves ×1 5s +3s 80c 90% sell today 18:00",
      "row BUY Linen Cloth ×20 7s 60c +2s 3c 90% sell today 18:00",
      "more + 1 more · +1s 94c",
      "group Later · 1 action · +7s 30c", "colhead",
      "row BUY Silk Cloth ×20 28s +7s 30c 90% buy Wed 18:00",
      "note buy Wed 18:00 → post Sat 11:00 → sells best Sat 19:00 (+12% over its average price)",
      "bottom 1 waiting · 1 to decide · 3 not funded · best: Grunt's Bracers of Defense, needs Enchanting 150" },
      "the top 8 of 9 (Silk ranks 6th): Bolt of Silk Cloth, the lowest, is cut and counted in Now's +81s 12c")
    local lines = out.lines
    assert_eq({ lines[3].netColor, lines[3].dot, lines[4].tone, lines[16].tone }, { "pos", "high", "amber", "muted" })
    World.Unname(Stubs)
  end)

  it("A108 Details: the capital line, each row's plan note, every row, and no position list", function()
    World.Name(Stubs)
    World.Boot(Stubs, World.DoNext())
    local texts = Texts(Tab(true).lines)
    assert_eq(texts[1], "capital portfolio 35g 58s · 30% risk → limit 10g 67s 40c · capacity 6g 49s 40c · 24s 40c unallocated")
    assert_eq({ texts[4], texts[5], texts[6] }, { "row BUY Thick Leather ×30 1g 71s +44s 80c 90% sell Thu 19:00",
      "note or buy Tue 20:00, when cheaper, for +10s 20c extra profit",
      "note buy now at today's price · sell Thu 19:00 (+44s 80c)" }, "the plan note only: no adjusted value")
    local rows, cut = 0, false
    for _, t in ipairs(texts) do
      if t:sub(1, 4) == "row " then rows = rows + 1 end
      if t:sub(1, 6) == "more +" then cut = true end
    end
    assert_eq({ rows, cut }, { 9, false }, "no cut")
    assert_eq(texts[#texts]:sub(1, 7), "bottom ", "the bottom line is last: no Positions group")
    for _, t in ipairs(texts) do assert_eq(t:find("Positions", 1, true), nil, t) end
    World.Unname(Stubs)
  end)

  it("A109 hovering not funded, to decide and waiting", function()
    World.Name(Stubs)
    World.Boot(Stubs, World.DoNext())
    local out = Tab()
    local parts = out.lines[#out.lines].parts
    assert_eq({ parts[1].part, parts[2].part, parts[3].part }, { "waiting", "decide", "unfunded" })
    assert_eq(parts[3].tip.title, "Not funded · 3 rows, best first")
    assert_eq(TipTexts(parts[3].tip), {
      "DE Grunt's Bracers of Defense ×1 | +6s",
      "needs Enchanting 150 · Required profession unavailable: Enchanting 150", "Amaya has Enchanting 142",
      "BUY Greater Magic Essence ×1 | +12s",
      "1 week of data · Forecast too uncertain (1 week of data)",
      "its Sunday peak has been seen once; a forecast needs 3 weeks",
      "BUY Elixir of Fortitude ×40 | +9s",
      "sells 3/day, 40 planned · Insufficient liquidity: 3/day, 40 planned",
      "the market sells about 3 a day; 40 would take about 13 days",
      AHProfit.DoNextLines.SHOWN_ONLY })
    assert_eq({ parts[1].tip.title, TipTexts(parts[1].tip) }, { "Waiting", { "Wool Cloth ×20 · hold · found, uses no capital" } })
    assert_eq({ parts[2].tip.title, TipTexts(parts[2].tip) }, { "To decide", { "Medium Leather ×20 · Needs reconciliation",
      "check bags, bank and mail; AHSync matches it at its next read" } })
    AHProfitPlan.records = { [4234] = "1;Your record (30 d): 0 of 3 sold · expired 3× while cheapest" }
    local decide = Tab().lines
    local tip = decide[#decide].parts[2]
    assert_eq({ tip.text, TipTexts(tip.tip)[1], TipTexts(tip.tip)[2] },
              { "2 to decide", "Heavy Leather · not selling", "click: Blacklist or Keep" }, "a not-selling item counts too")
    World.Unname(Stubs)
  end)

  it("A110 hovering Thick Leather's When: its text, then its best times from the market file's windows", function()
    World.Name(Stubs)
    World.Boot(Stubs, World.DoNext())
    local row = Tab().lines[3]
    local tip = AHProfit.DoNextLines.BestTimesTip(row.placed, AHProfit.Market.Item(World.THICK),
                                                  { nowMs = World.NOW, offsetMs = 0 })
    assert_eq(tip.title, "sell Thu 19:00")
    assert_eq(TipTexts(tip), { "Best times · Thick Leather", "colour: the chance at that price",
      "to sell (price each · vs now 5s 36c · weeks seen)",
      "1. Thu 17:00–22:00 · 6s 10c · +74c · 5/6 wk", "2. Sun 17:00–21:00 · 5s 99c · +63c · 4/6 wk",
      "3. Sat 17:00–21:00 · 5s 88c · +52c · 4/6 wk", "to buy (price each · vs now 5s 36c · weeks seen)",
      "1. Tue 18:00–22:00 · 5s 26c · −10c · 5/6 wk", "2. Wed 03:00–07:00 · 5s 38c · +2c · 4/6 wk",
      "3. Mon 02:00–06:00 · 5s 43c · +7c · 3/6 wk", "The plan buys Tue 20:00 and sells Thu 19:00 (windows 1)" },
      "the plan's price: level 5s 60c × 1.09 (trend 0) = 6s 10.4c → 6s 10c, − 5s 36c now = +74c; × 0.94 = 5s 26c, "
      .. "−10c; not med30 (6s); the Fri window "
      .. "seen 1 week is skipped; Tue 20:00 and Thu 19:00 are in the first windows")
    local colours, deltas = {}, {}
    for i, line in ipairs(tip.lines) do colours[i], deltas[i] = line.colour, line.spans and line.spans[1] or false end
    assert_eq(deltas, { false, false, false, { "+74c", "pos" }, { "+63c", "pos" }, { "+52c", "pos" }, false,
                        { "−10c", "pos" }, { "+2c", "neg" }, { "+7c", "neg" }, false },
              "the change in its own colour: selling above now green, buying below now green, buying above red")
    assert_eq(colours, { "title", "muted", "muted", "pos", "pos", "amber", "muted", "pos", "amber", "neg", "muted" },
              "84 % and 80 % green, 78 % amber; bought at the price 90 % of weeks green, 60 % amber, 30 % red")
    local wool = AHProfit.DoNextLines.BestTimesTip({ row = { item = "Wool Cloth" }, when = "hold" }, nil,
                                                   { nowMs = World.NOW, offsetMs = 0 })
    assert_eq({ wool.title, TipTexts(wool) }, { "hold", { "Best times · Wool Cloth", "colour: the chance at that price",
      "to sell: no hour sells better than another", "to buy: no hour is reliably cheaper" } }, "no windows: says so")
    World.Unname(Stubs)
  end)

  it("A110 a window's price is the plan's: the file's level, trend and ratio at the hover's clock (the dashboard's too)",
     function()
    World.Boot(Stubs, World.DoNext())
    local price = AHProfit.DoNextLines.WindowPrice
    local item, thu = { level = 560, trend = 1.2 }, { how = 1.09, best = 3 * 24 + 19 }
    assert_eq({ price(item, thu, World.NOW), price({ level = 560, trend = 1.2, high = 600 }, thu, World.NOW),
                price({ trend = 1.2 }, thu, World.NOW) }, { 635, 600, nil },
              "Mon 10:38 to Thu 19:00 is 3.349 days: 560 × 1.09 × (1 + 1.2 % × 3.349) = 634.9 -> 6s 35c; a 6s high "
              .. "bound caps it; no level, no price (do_next_view's test asserts the same numbers)")
  end)

  it("UI32 a long item name or When wraps: the row grows by a line, nothing is cut", function()
    local DNL = AHProfit.DoNextLines
    Stubs.Reset()
    Stubs.LoadAddon()
    assert_eq({ DNL.Height({ "Linen Cloth", "sell today 18:00" }, { 130, 190 }),
                DNL.Height({ "Scouting Gloves of the Monkey", "sell today 18:00" }, { 130, 190 }),
                DNL.Height({ "Linen Cloth", "collect mail: 15 sold, 25s 65c waiting" }, { 130, 190 }) }, { 20, 32, 32 })
    assert_eq(DNL.WindowText({ start = 166, hours = 4 }, 0), "Sun 22:00–02:00")
    assert_eq(DNL.WindowText({ start = 0, hours = 3 }, 3600000), "Mon 01:00–04:00", "local time")
  end)
end)
