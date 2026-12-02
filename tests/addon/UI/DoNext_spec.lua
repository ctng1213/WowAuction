-- Specs for addon/AHProfit/UI/DoNext.lua: the Do next list's shared scenarios (tests/scenarios/do_next.json,
-- DN1-DN14), run the same way engine/do_next.py runs them.

local Stubs = require("wow_stubs")
local NULL = JSON_NULL                 -- the fixtures' null, kept before a boot can replace the global
local SCENARIOS = dofile("tests/addon/generated/do_next.lua")

--- A JSON null from the generated fixtures as nil.
---@param v any
---@return any
local function Value(v)
  if v == NULL then return nil end
  return v
end

--- Boot the addon and return the module.
---@return table  AHProfit.DoNext
local function Boot()
  Stubs.Reset()
  Stubs.LoadAddon()
  return AHProfit.DoNext
end

--- A fixture row in the addon's own shape.
---@param d table  The scenario file's row (snake_case)
---@return table
local function Row(d)
  local t = Value(d.timed)
  return { rowId = d.row_id, charId = d.char_id, action = d.action, item = d.item, key = d.key, qty = d.qty,
           cost = Value(d.cost), net = Value(d.net), rankNet = d.rank_net, saleMs = Value(d.sale_ms),
           chance = Value(d.chance), readyMs = d.ready_ms, waiting = Value(d.waiting), when = d.when,
           note = Value(d.note), path = Value(d.path), stock = d.stock, position = d.position,
           timed = t and { slotText = t.slot_text, plannedCost = t.planned_cost, costNow = Value(t.cost_now) } or nil }
end

--- Rows of a fixture list.
---@param list table|nil
---@return table[]
local function Rows(list)
  local out = {}
  for i, d in ipairs(list or {}) do out[i] = Row(d) end
  return out
end

--- Ids of placed rows.
---@param placed table[]
---@return string[]
local function Ids(placed)
  local out = {}
  for i, p in ipairs(placed) do out[i] = p.row.rowId end
  return out
end

--- What the scenario checks, computed from the list (only the keys it names are compared).
---@param DoNext table
---@param d table       The list
---@param expect table  The expectations
---@return table
local function Got(DoNext, d, expect)
  local ranked = {}
  for _, p in ipairs(d.now.rows) do ranked[#ranked + 1] = p end
  for _, p in ipairs(d.later.rows) do ranked[#ranked + 1] = p end
  table.sort(ranked, DoNext.Before)
  local byId = {}
  for _, p in ipairs(ranked) do byId[p.row.rowId] = p end
  local got = { order = Ids(ranked), now = Ids(d.now.shown), later = Ids(d.later.shown),
                now_header = DoNext.GroupHeader(d.now), later_header = DoNext.GroupHeader(d.later),
                now_more = DoNext.MoreLine(d.now), later_more = DoNext.MoreLine(d.later), total = d.total,
                hidden = d.hidden, adjusted = {}, placed = {} }
  for id in pairs(Value(expect.adjusted) or {}) do got.adjusted[id] = math.floor(byId[id].adjusted + 0.5) end
  for id in pairs(Value(expect.placed) or {}) do
    local p = byId[id]
    got.placed[id] = { now = p.now, net = p.net and math.floor(p.net + 0.5), cost = p.cost, when = p.when, why = p.why }
  end
  return got
end

--- An expectation with JSON nulls as nil, deeply.
---@param v any
---@return any
local function Plain(v)
  if v == NULL or type(v) ~= "table" then return Value(v) end
  local out = {}
  for k, x in pairs(v) do out[k] = Plain(x) end
  return out
end

local FUNCTIONS = { hidden_line = "HiddenLine", header_line = "HeaderLine", path_line = "PathLine",
                    sell_window_line = "SellWindowLine", buy_window_line = "BuyWindowLine",
                    windows_heading = "WindowsHeading", window_shown = "WindowShown", window_tone = "WindowTone",
                    plan_windows_line = "PlanWindowsLine", bottom_line = "BottomLine", short_reason = "ShortReason" }

describe("DoNext shared scenarios", function()
  for _, s in ipairs(SCENARIOS) do
    it(s.id .. " " .. s.name, function()
      local DoNext = Boot()
      local a = s.args
      if s.call == "text" then
        local params = {}
        for i = 1, 7 do params[i] = Plain(a.params[i]) end
        assert_eq(DoNext[FUNCTIONS[a.fn]](params[1], params[2], params[3], params[4], params[5], params[6], params[7]),
                  Value(s.expect), s.why)
        return
      end
      local st = a.settings
      local settings = { nowMs = st.now_ms, minProfit = st.min_profit, premiumBase = st.premium_base,
                         premiumPerDay = st.premium_per_day, immediateHours = st.immediate_hours }
      local rows = DoNext.MergePositions(Rows(a.rows), Rows(Value(a.positions)))
      local d = DoNext.Build(rows, settings, Value(a.cut), a.min_chance)
      local got = Got(DoNext, d, s.expect)
      for key, value in pairs(s.expect) do assert_eq(got[key], Plain(value), key .. ": " .. s.why) end
    end)
  end
end)

describe("DoNext property cases", function()
  it("LP1 the addon orders cuts and totals every generated list as Python does", function()
    local DoNext = Boot()
    local data = dofile("tests/addon/generated/properties/do_next.lua")
    for i, case in ipairs(data.cases) do
      local a, r = case.args, case.result
      local st = a.settings
      local settings = { nowMs = st.now_ms, minProfit = st.min_profit, premiumBase = st.premium_base,
                         premiumPerDay = st.premium_per_day, immediateHours = st.immediate_hours }
      local d = DoNext.Build(DoNext.MergePositions(Rows(a.rows), Rows(a.positions)), settings, Value(a.cut),
                             a.min_chance)
      local got = Got(DoNext, d, {})
      local whens = {}
      local ranked = {}
      for _, p in ipairs(d.now.rows) do ranked[#ranked + 1] = p end
      for _, p in ipairs(d.later.rows) do ranked[#ranked + 1] = p end
      table.sort(ranked, DoNext.Before)
      for j, p in ipairs(ranked) do whens[j] = p.when end
      local actual = { order = got.order, now = got.now, later = got.later, total = got.total, hidden = got.hidden,
                       now_more = got.now_more, later_more = got.later_more, whens = whens }
      local ok, err = pcall(assert_eq, actual, Plain(r))
      if not ok then error(string.format("seed %d case %d: %s", data.seed, i, tostring(err))) end
    end
  end)
end)
