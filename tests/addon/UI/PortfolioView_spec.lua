-- Specs for addon/AHProfit/UI/PortfolioView.lua: the Portfolio tab's Do next list as view-model data (SPEC §3.4D.11,
-- §4.3; A77-A79, A81, A84, A107, UI19). Pure data; the lines are checked by DoNextLines_spec.lua and the frames by
-- tests/visual/MainWindow_spec.lua (UI16, UI19, UI32).

local Stubs = require("wow_stubs")
local World = require("portfolio_world")

--- The tab's view for the logged-in character now.
---@param opts table|nil  { nowMs, liveGold (copper, default 21 g), minChance (percent, default 50), details }
---@return table  PortfolioView.Build's result
local function View(opts)
  local o = opts or {}
  local Adapt = AHProfit.Adapt
  local info = AHProfit.Adapter.PlayerInfo()
  local charId = info.name .. "-" .. info.realm
  local decisions = {}
  for _, d in ipairs(AHProfit.ViewModel.Decisions(AHProfit.Plan.NotSelling(), AHProfit.Plan.Record,
                                                  AHProfit.WindowLines.LookOf, {})) do
    if not d.header then decisions[#decisions + 1] = d end
  end
  local mails = {}
  for _, a in ipairs(AHProfit.Plan.CharacterActions(charId)) do if a.kind == "mail" then mails[#mails + 1] = a end end
  return AHProfit.PortfolioView.Build(Adapt.Current(), Adapt.Snapshot(), AHProfit.Plan.LivePositions(charId), {
    nowMs = o.nowMs or World.NOW, offsetMs = 0, lookOf = AHProfit.WindowLines.LookOf, itemOf = AHProfit.Market.Item,
    levelsOf = function() return nil end, liveGold = o.liveGold or 210000, charId = charId, skills = World.Skills(),
    mails = mails, allActions = AHProfit.Plan.AllActions(), incoming = AHProfit.Plan.IncomingMail(charId),
    decisions = decisions, minChance = o.minChance or 50, details = o.details, timed = o.timed })
end

--- The ranked rows of both groups as "Now|Later item net".
---@param view table
---@return string[]
local function Ranked(view)
  local out = {}
  for _, g in ipairs({ { "Now", view.list.now }, { "Later", view.list.later } }) do
    for _, p in ipairs(g[2].rows) do
      out[#out + 1] = g[1] .. " " .. p.row.item .. " " .. (p.net and AHProfit.ViewModel.SignedMoney(p.net) or "—")
    end
  end
  return out
end

--- A placed row by item name.
---@param view table
---@param name string
---@return table|nil
local function Placed(view, name)
  for _, g in ipairs({ view.list.now, view.list.later }) do
    for _, p in ipairs(g.rows) do if p.row.item == name then return p end end
  end
  return nil
end

describe("PortfolioView", function()
  it("A79 Amaya's tab in the mockup world: the funded rows in one ranked Now list, the counts below", function()
    World.Name(Stubs)
    World.Boot(Stubs, World.Mockup())
    local view = View()
    assert_eq(Ranked(view), { "Now Thick Leather +55s", "Now Runed Copper Rod +16s 30c",
      "Now Scouting Gloves of the Monkey +6s 25c", "Now Silk Cloth +7s 30c", "Now Embossed Leather Gloves +3s 80c",
      "Now Linen Cloth +2s 3c", "Now Bolt of Silk Cloth +1s 94c" },
      "every row can be done now; adjusted profit orders them, so Silk's Saturday 7s 30c ranks under tonight's 6s 25c")
    assert_eq({ view.header.text, view.list.total, #view.waiting, #view.reconcile },
              { "free 21g · tied up 70s · this list +92s 62c · snapshot 10:38", 9262, 2, 1 },
              "A79's funded profit; Mageweave and Wool wait (no kind in an older file), Medium Leather to reconcile")
    local reasons = {}
    for i, x in ipairs(view.excluded) do reasons[i] = x.item .. ": " .. x.short end
    assert_eq(reasons, { "Grunt's Bracers of Defense: needs Enchanting 150", "Greater Magic Essence: 1 week of data",
                         "Elixir of Fortitude: sells 3/day, 40 planned" }, "D.6's order: profession, uncertain, liquidity")
    World.Unname(Stubs)
  end)

  it("A126 a craft whose mat waits keeps its place; its When names the target and its profit at the target is noted", function()
    World.Name(Stubs)
    World.Boot(Stubs, World.Mockup())
    local plain = Ranked(View())
    local timed = { [6218] = { when = "buy Copper Bar at or under 20s (now 25s)", target = "+30s at the target" } }
    local view = View({ timed = timed })
    assert_eq(Ranked(view), plain, "the same rank, net and total: the second profit never counts")
    local runed
    for _, p in ipairs(view.list.now.rows) do if p.row.key == 6218 then runed = p end end
    assert_eq({ runed.when, runed.row.target }, { "buy Copper Bar at or under 20s (now 25s)", "+30s at the target" })
    local lines = AHProfit.DoNextLines.Lines(view, { itemWidth = 120, whenWidth = 120, noteWidth = 400,
                                                     lookOf = AHProfit.WindowLines.LookOf, nowMs = World.NOW, offsetMs = 0 })
    local after
    for i, l in ipairs(lines) do if l.placed == runed then after = lines[i + 1] end end
    assert_eq({ after.lineKind, after.text, after.tone }, { "note", "+30s at the target", "muted" })
    World.Unname(Stubs)
  end)

  it("A107 the Do next world: a buy offered now at today's price, a mail ranked by its chain, a Later row's path", function()
    World.Name(Stubs)
    World.Boot(Stubs, World.DoNext())
    local view = View()
    assert_eq(Ranked(view), { "Now Thick Leather +44s 80c", "Now Copper Bar —", "Now Runed Copper Rod +16s 30c",
      "Now Scouting Gloves of the Monkey +6s 25c", "Now Mageweave Cloth +6s", "Now Embossed Leather Gloves +3s 80c",
      "Now Linen Cloth +2s 3c", "Now Bolt of Silk Cloth +1s 94c", "Later Silk Cloth +7s 30c" })
    local thick = Placed(view, "Thick Leather")
    assert_eq({ thick.cost, thick.when, thick.why }, { 17100, "sell Thu 19:00",
      "or buy Tue 20:00, when cheaper, for +10s 20c extra profit" }, "55s − (1g 71s − 1g 60s 80c) = 44s 80c, ≥ 0 minimum")
    local mail = Placed(view, "Copper Bar")
    assert_eq({ mail.when, mail.why, mail.adjusted }, { "to Brugan", "for Copper Rod +24s today 18:00", 2400 },
              "ranked by its chain's 24s, sold inside 8 h so no premium; it adds 0 to the totals")
    local silk = Placed(view, "Silk Cloth")
    assert_eq({ silk.now, silk.when, silk.row.path }, { false, "buy Wed 18:00",
      "buy Wed 18:00 → post Sat 11:00 → sells best Sat 19:00 (+12% over its average price)" },
      "no units on the book: it waits for its hour; its sale is in the Sat 17:00-22:00 window, 1.12 of the average")
    assert_eq({ view.list.now.total, view.list.later.total, view.list.total }, { 8112, 730, 8842 },
              "Now: 44s 80c + 16s 30c + 6s 25c + 6s + 3s 80c + 2s 3c + 1s 94c (the mail adds 0)")
    assert_eq(view.header.text, "free 21g · tied up 70s · this list +88s 42c · snapshot 10:38")
    assert_eq({ #view.waiting, #view.reconcile, view.waiting[1].key }, { 1, 1, World.WOOL }, "the kinds AHSync exported")
    World.Unname(Stubs)
  end)

  it("A77 Linen at 50c no longer pays: its row leaves the list and this list falls by its 2s 3c", function()
    World.Name(Stubs)
    World.Boot(Stubs, World.Mockup())
    assert_eq(View().list.total, 9262, "A79's +92s 62c before the scan")
    World.Scan(Stubs, { [World.LINEN] = World.Book({ { 50, 20 } }) })
    Stubs.Advance(1)
    local view = View()
    assert_eq({ Placed(view, "Linen Cloth"), view.list.total, view.excluded[1].item }, { nil, 9059,
      "Grunt's Bracers of Defense" }, "Linen is gone; the bracers still need Enchanting 150, so they don't take its 7s 60c")
    World.Unname(Stubs)
  end)

  it("A78 the header has the snapshot's time, amber after 24 h; Brugan's rows are neither shown nor recomputed", function()
    World.Boot(Stubs)
    local view = View()
    assert_eq({ view.header.amber, view.header.hover }, { false, AHProfit.PortfolioView.HOVER })
    for _, p in ipairs(view.list.now.rows) do assert_eq(p.row.rowId:find(World.BRUGAN, 1, true), nil) end
    assert_eq(View({ nowMs = World.NOW + 30 * World.HOUR }).header.amber, true, "30 h old: amber")
    assert_eq(View({ nowMs = World.NOW + 24 * World.HOUR }).header.amber, false, "24 h is not yet stale")
  end)

  it("A81 a funded buy made before AHSync read it is a local position: its row leaves and tied up rises", function()
    World.Name(Stubs)
    local o = World.Mockup()
    o.actions = { "a1;buy;2589;20;38;" .. World.NOW .. ";203;;;pending;;;;;" }
    World.Boot(Stubs, o)
    AHProfitDB.events = { { id = World.AMAYA .. ":" .. (World.NOW + 60000) .. ":1", char = World.AMAYA, type = "purchase",
                            at = World.NOW + 60000, key = World.LINEN, qty = 20, price = 38, confirmed = true } }
    --- The list after the purchase, in game and after a /reload.
    ---@param when string
    local function Check(when)
      local view = View()
      assert_eq(Placed(view, "Linen Cloth"), nil, when .. ": the Linen row left the list")
      assert_eq(view.header.text, "free 21g · tied up 77s 60c · this list +90s 59c · snapshot 10:38",
                when .. ": tied up is 70s + her local 7s 60c")
      assert_eq(view.capital, "portfolio 35g 58s · 30% risk → limit 10g 67s 40c · committed 4g 18s + 7s 60c local · "
        .. "capacity 6g 41s 80c · 16s 80c unallocated", when .. ": the capacity shrinks by her 7s 60c")
      local linen = view.positions[4]
      assert_eq({ linen.key, linen.isLocal, AHProfit.PortfolioView.PositionKind(linen) }, { World.LINEN, true, "waiting" },
                when .. ": a local position waits for AHSync")
    end
    Check("in game")
    o.keepSaved = true
    World.Boot(Stubs, o)                                             -- /reload with the same plan file (FM38)
    Check("after /reload")
    World.Unname(Stubs)
  end)

  it("A107 a timed buy's deposit stays in its cost now and out of its net now (DN5)", function()
    World.Name(Stubs)
    local o = World.DoNext()
    local tl = o.candidates[6]
    tl.goldBuys, tl.gold = tl.gold, tl.gold + 60                      -- the buy 1g 60s 80c and a 60c deposit
    World.Boot(Stubs, o)
    local thick = Placed(View(), "Thick Leather")
    assert_eq({ thick.net, thick.cost }, { 4480, tl.gold - tl.goldBuys + 17100 },
              "55s − (1g 71s − 1g 60s 80c) = 44s 80c as before; the cost now keeps the 60c deposit")
  end)

  it("A113 buying Thick Leather now, before its Tue 20:00 slot, opens a local position at once: its row leaves Now", function()
    World.Name(Stubs)
    local o = World.DoNext()
    local tue = World.At(1, 20)
    o.actions = { o.actions[1], "t1;buy;4304;30;57;" .. tue .. ";5500;;;pending;;;;;" }   -- the funded timed buy's action
    World.Boot(Stubs, o)
    local before = View()
    assert_eq({ Placed(before, "Thick Leather").now, before.list.now.shown[1].row.item, before.header.text },
              { true, "Thick Leather", "free 21g · tied up 70s · this list +88s 42c · snapshot 10:38" },
              "offered now at today's price, first in Now")
    AHProfitDB.events = { { id = World.AMAYA .. ":" .. (World.NOW + 60000) .. ":1", char = World.AMAYA, type = "purchase",
                            at = World.NOW + 60000, key = World.THICK, qty = 30, price = 57, confirmed = true } }
    AHProfit.Adapt.Reselect()                                        -- the purchase event reselects (A81)
    local after = View()
    assert_eq({ Placed(after, "Thick Leather"), after.list.now.shown[1].row.item, after.header.text },
              { nil, before.list.now.shown[2].row.item, "free 21g · tied up 87s 10c · this list +43s 62c · snapshot 10:38" },
              "the row left, the next moved up; tied up is 70s + 30 × 57c = 87s 10c; the list lost its +44s 80c")
    World.Unname(Stubs)
  end)

  it("FM38 after a /reload with the older plan file, the addon's newer events still win over the snapshot", function()
    local o = World.Mockup()
    local A = World.AMAYA
    o.actions = { "a1;buy;2589;20;38;" .. World.NOW .. ";203;;;pending;;;;;",
                  "a2;post;6217;5;4100;" .. World.NOW .. ";6306;;;pending;58;;;24;" }
    o.positions = { "rods;6217;Holding;5;5;5000;6306;;post now", o.positions[2] }
    World.Boot(Stubs, o)
    o.keepSaved = true
    local linenId = A .. ":" .. (World.NOW + 60000) .. ":1"
    AHProfitDB.events = { { id = linenId, char = A, type = "purchase", at = World.NOW + 60000, key = World.LINEN, qty = 20,
                            price = 38, confirmed = true },
                          { id = A .. ":" .. (World.NOW + 120000) .. ":2", char = A, type = "post", at = World.NOW + 120000,
                            key = World.ROD, stack = 5, price = 4100, confirmed = true } }
    World.Boot(Stubs, o)                                             -- /reload with the same, older plan file
    local rods, wool, linen = unpack(AHProfit.Plan.LivePositions(A))
    assert_eq({ rods.state, rods.provisional, wool.state, linen.id, linen.state, linen.costLeft },
              { "Listed", true, "Holding", linenId, "Holding", 760 }, "the snapshot's Holding never replaces the post")
    assert_eq(AHProfit.ViewModel.Provisional(AHProfit.Plan.Provisional(A)), "provisional: 2 done in game since AHSync's plan · ")
    o.positions = { "rods;6217;Listed;5;5;5000;6306;;listed · cheapest", linenId .. ";2589;Holding;20;20;760;203;;hold" }
    World.Boot(Stubs, o)                                             -- AHSync's next export includes both
    local ids = {}
    for i, p in ipairs(AHProfit.Plan.LivePositions(A)) do ids[i] = p.id .. ":" .. tostring(p.isLocal) end
    assert_eq(ids, { "rods:nil", linenId .. ":nil" }, "the exported position replaces the local one: same id")
    assert_eq(AHProfit.Plan.LocalCommitted(A), 0)
  end)

  it("A84 Min chance hides a funded row from view only: it stays funded and in every total", function()
    World.Name(Stubs)
    local opts = World.Mockup()
    opts.candidates[3].chance1000 = 400                              -- Linen sells 40% of the time
    World.Boot(Stubs, opts)
    local view = View({ minChance = 50 })
    assert_eq({ view.list.hidden, view.list.total, #AHProfit.Adapt.Current().funded }, { 1, 9262, 7 },
              "hidden, still funded and counted")
    for _, p in ipairs(view.list.now.shown) do assert_eq(p.row.item ~= "Linen Cloth", true, "Linen is not drawn") end
    assert_eq(View({ minChance = 0 }).list.hidden, 0)
    World.Unname(Stubs)
  end)

  it("UI19 risk budget exhausted: the empty block replaces the funded rows; the header and the counts stay", function()
    World.Name(Stubs)
    local opts = World.Mockup()
    opts.snapshot = World.NOW .. ";300;150;50;8;20;20;7;1;355800;108800;0;0"
    opts.money = 143000
    World.Boot(Stubs, opts)
    local view = View({ liveGold = 143000 })
    assert_eq({ view.empty.title, view.empty.text }, { "Nothing funded: risk budget exhausted",
      "10g 88s committed of a 10g 67s 40c limit. New rows come back as positions sell." })
    assert_eq({ #view.list.now.rows, view.header.text, #view.waiting },
              { 0, "free 14g 30s · tied up 70s · this list 0c · snapshot 10:38", 2 })
    World.Unname(Stubs)
  end)

  it("UI19 on Brugan, a row left out for the risk tolerance: its short reason, reason and detail", function()
    World.Name(Stubs)
    local c = World.Candidates()
    c[#c + 1] = { id = "craft:3385:" .. World.BRUGAN .. ":-/-/now:1", strategy = "craft", char = World.BRUGAN, key = 3385,
                  qty = 10, gold = 4500, net = 80, sale = World.TONIGHT }
    World.Boot(Stubs, { player = "Brugan", candidates = c, money = 104000, bags = { { World.ROD, 5 } },
                        reserved = { [World.AMAYA] = 32400, [World.BRUGAN] = 37300 } })
    local view = View({ liveGold = 104000 })
    local potion = view.excluded[1]
    assert_eq({ potion.item, potion.reason, potion.short }, { "Lesser Mana Potion",
      "Exceeds risk tolerance (needs 45s, 24s 40c left)", "needs 20s 60c more room" }, "45s − 24s 40c left")
    assert_eq(AHProfit.PortfolioView.Detail(potion, potion.reason, view.detailCtx),
              "its turn came after every funded row, so 24s 40c is also what stays unallocated")
    World.Unname(Stubs)
  end)

  it("PF32 nothing funded and every paying row under the minimum: the block names the minimum and the best", function()
    local PV = AHProfit.PortfolioView
    local snapshot = { committed = 0, capitalBase = 1000, riskTolerance1000 = 300, minProfit = 10000 }
    local under = { { code = "min_profit", net = 7300, item = "Silk Cloth", id = "b" },
                    { code = "min_profit", net = 6250, item = "Scouting Gloves", id = "a" } }
    assert_eq(PV.EmptyBlock({ funded = {} }, snapshot, under, { liveGold = 5 }),
              { title = "Nothing funded: none clears the 1g minimum profit (best: Silk Cloth, 73s)",
                text = PV.EMPTY_TEXTS["minimum profit"] })
    under[3] = { code = "liquidity", net = 100, item = "X", id = "c" }
    assert_eq(PV.EmptyBlock({ funded = {} }, snapshot, under, { liveGold = 5 }).title,
              "Nothing funded: every candidate is excluded", "one other reason: 6a does not apply")
    assert_eq(PV.EmptyBlock({ funded = {} }, snapshot, {}, { liveGold = 0 }).title, "Nothing funded: no gold in hand")
    assert_eq(PV.EmptyBlock({ funded = {} }, snapshot, {}, { liveGold = 5, dataStale = true }).title,
              "Nothing funded: market data too old")
    assert_eq(PV.EmptyBlock({ funded = {} }, snapshot, {}, { liveGold = 5 }).text, PV.EMPTY_TEXTS["nothing pays"])
    assert_eq(PV.EmptyBlock({ funded = { {} } }, snapshot, {}, { liveGold = 5 }), nil)
  end)

  it("helpers: next actions, kinds, windows, plan notes and when texts", function()
    World.Boot(Stubs)
    local PV = AHProfit.PortfolioView
    assert_eq({ PV.NextAction({ nextAction = "post", target = World.At(5, 19), costLeft = 10 }, World.NOW, 0),
                PV.NextAction({ nextAction = "de", costLeft = 10 }, World.NOW, 0), PV.NextAction({ costLeft = 10 }, World.NOW, 0),
                PV.NextAction({ nextAction = "hold", costLeft = 0 }, World.NOW, 0) },
              { "post for the Sat 19:00 peak", "disenchant", "—", "hold · found, uses no capital" })
    assert_eq({ PV.PositionKind({ kind = "now" }), PV.PositionKind({ state = "Needs reconciliation" }),
                PV.PositionKind({ state = "Holding" }) }, { "now", "reconcile", "waiting" })
    local windows = { { start = 137, hours = 5 }, { start = 166, hours = 4 } }
    assert_eq({ select(2, PV.WindowAt(windows, World.At(5, 19))), select(2, PV.WindowAt(windows, World.At(0, 1))),
                PV.WindowAt(windows, World.At(0, 3)) }, { 1, 2, nil }, "Sun 22:00-02:00 wraps into Monday")
    assert_eq({ PV.PerDay(3), PV.PerDay(2.66), PV.When(World.NOW - 1, World.NOW, 0), PV.When(World.TONIGHT, World.NOW, 0) },
              { "3", "2.7", "now", "today 18:00" })
    local base = { row = { action = "buy", verb = "buy", saleText = "Thu 19:00" }, now = true, net = 4480 }
    assert_eq(PV.PlanNote(base), "buy now · sell Thu 19:00")
    base.row.timed = { slotText = "Tue 20:00" }
    assert_eq(PV.PlanNote(base), "buy now at today's price · sell Thu 19:00 (+44s 80c)")
    base.now = false
    assert_eq(PV.PlanNote(base), "buy Tue 20:00 · sell Thu 19:00")
    assert_eq({ PV.PlanNote({ row = { action = "mail" } }), PV.PlanNote({ row = { position = true, detail = "Listed" } }),
                PV.PlanNote({ row = { action = "post", verb = "post", saleText = "now" }, now = true }) },
              { nil, "Listed", "post now · sell now" })
  end)
end)
