--- Builders for the window specs: MarketIntelligence.lua and PortfolioPlan.lua tables in the
--- exported format (ahsync/export/market_lua.py, plan_lua.py), checksums included.

local UIWorld = {}

UIWorld.MARKET = "forever.pvp.horde.us"
UIWorld.HOUR = 3600000

--- Install AHProfitMarket with these items.
---@param items table   key -> item string ("numbers;sellWindows;buyWindows")
---@param generatedAt number  ms
---@param flips table|nil     key -> "expected,price,slot" flip offers (EX11); default none
function UIWorld.Market(items, generatedAt, flips)
  local count, length = 0, 0
  for _, text in pairs(items) do count, length = count + 1, length + #text end
  _G.AHProfitMarket = { schemaVersion = 1, exportVersion = 14, generatedAt = generatedAt, checksum = count .. ":" .. length,
                        charMarkets = { ["Amaya-Grommash"] = UIWorld.MARKET },
                        markets = { [UIWorld.MARKET] = { observationsUntil = generatedAt, curveHour = 0, I = items, C = {},
                                                         F = flips or {} } } }
end

-- The movers rows of A115-A120 and TT53 (SPEC §3.5 The movers): RS25's Dreamfoil and Cured Rugged Hide, and the rest.
UIWorld.MV_THROUGH, UIWorld.MV_BUILT = 20789, 1796288400000      -- through Wed Dec 2; analysed Thu Dec 3 09:00 UTC
UIWorld.MV = {
  dreamfoil = "13463;1466;3140;3405;132;3405;8;20782;rising;20832;3054;3395;2551;1;c;Herbalism;hold;4",
  gear = "2;630000;800000;800000;27;3405;8;20782;rising;30;1890;3395;2551;1;g;;hold;4",
  swift = "2452;5000;7000;6800;36;7000;2;20788;holding;300;150;100;90;0;c;Herbalism;stash;2",
  iron = "2772;3000;4000;3900;30;4000;5;20785;holding;200;60;500;480;0;c;Mining;buy;1",
  ring = "13096;800000;1200000;1100000;38;1200000;4;20786;rising;40;3200;8;7;0;g;;buy;3",
  hide = "15407;293998;215095;211848;-28;202797;8;20782;falling;1158;34045;182;91;1;c;Leatherworking;use;4",
  undeath = "12808;2946;2265;2399;-19;2117;4;20786;recovering;2580;760;771;509;1;c;Monster/Alchemy;bounce;4",
  chimera = "2565;978;567;679;-31;679;2;20788;falling;3715;363;1010;1016;0;c;Skinning;use;1",
}
UIWorld.MV_NAMES = { [13463] = "Dreamfoil", [2] = "Gear piece", [2452] = "Swiftthistle", [2772] = "Iron Ore",
                     [13096] = "Blue Pearl Ring", [15407] = "Cured Rugged Hide", [12808] = "Essence of Undeath",
                     [2565] = "Chimera Leather" }

--- Add a movers table to the installed market file, its rows counted in the checksum (EX28).
---@param up string[]     Riser rows
---@param down string[]   Faller rows
---@param over table|nil  Header fields to change (through, built, upShort, ...)
function UIWorld.Movers(up, down, over)
  local file = _G.AHProfitMarket
  local mv = { carried = true, through = UIWorld.MV_THROUGH, built = UIWorld.MV_BUILT, upShort = "", downShort = "",
               up = up, down = down }
  for k, v in pairs(over or {}) do mv[k] = v end
  local count, length = file.checksum:match("^(%d+):(%d+)$")
  count, length = tonumber(count), tonumber(length)
  for _, side in ipairs({ up, down }) do
    for _, text in ipairs(side) do count, length = count + 1, length + #text end
  end
  file.markets[UIWorld.MARKET].MV = mv
  file.checksum = count .. ":" .. length
end

--- A115's world, logged in as Amaya an hour after the analysis: five risers (Dreamfoil, Gear piece, Swiftthistle,
--- Iron Ore, Blue Pearl Ring) and Cured Rugged Hide falling, the items named; A117's holdings when asked: Dreamfoil
--- with Amaya (bags 4, mail 2) and Tessa (bank 3, a live auction of 5, one of 2 that ended), and 10 with Brugan on
--- another market; plus extra rows in Amaya's bags.
---@param Stubs table
---@param opts table|nil  { held = true, extra = { { key, qty } }, up, down (row lists), over (header fields),
---                       keepSaved (log in again over the saved data), nowMs }
---@return number         The clock, ms
function UIWorld.MoversWorld(Stubs, opts)
  opts = opts or {}
  local MV = UIWorld.MV
  Stubs.Reset({ keepSaved = opts.keepSaved })
  local nowMs = opts.nowMs or (UIWorld.MV_BUILT + UIWorld.HOUR)
  Stubs.world.serverTime = nowMs / 1000
  for key, name in pairs(UIWorld.MV_NAMES) do Stubs.ITEM_NAMES[key] = name end
  UIWorld.Market({ [2589] = UIWorld.Item(45, 86, 48) }, nowMs - UIWorld.HOUR)
  _G.AHProfitMarket.charMarkets["Brugan-Other"] = "forever.pvp.alliance.us"
  UIWorld.Movers(opts.up or { MV.dreamfoil, MV.gear, MV.swift, MV.iron, MV.ring }, opts.down or { MV.hide }, opts.over)
  UIWorld.Plan({})
  Stubs.Login()
  if opts.held then
    local Inventory = AHProfit.Capture.Inventory
    local bags = { { key = 13463, qty = 4 } }
    for _, e in ipairs(opts.extra or {}) do bags[#bags + 1] = { key = e[1], qty = e[2] } end
    table.sort(bags, function(a, b) return a.key < b.key end)
    AHProfitDB.inventory["Amaya-Grommash"] = { bags = Inventory.Encode(bags), mail = Inventory.Encode({ { key = 13463, qty = 2 } }) }
    AHProfitDB.inventory["Tessa-Grommash"] = { bank = Inventory.Encode({ { key = 13463, qty = 3 } }) }
    AHProfitDB.inventory["Brugan-Other"] = { bags = Inventory.Encode({ { key = 13463, qty = 10 } }) }
    AHProfitDB.ownAuctions = AHProfitDB.ownAuctions or {}
    AHProfitDB.ownAuctions["Tessa-Grommash"] = { ends = "13463,5," .. (nowMs + 3 * UIWorld.HOUR) .. ",;13463,2,"
                                                 .. (nowMs - 24 * UIWorld.HOUR) .. "," }
  end
  return nowMs
end

--- Forget the movers items' names (they are module-wide in the stubs).
---@param Stubs table
function UIWorld.UnnameMovers(Stubs)
  for key in pairs(UIWorld.MV_NAMES) do Stubs.ITEM_NAMES[key] = nil end
end

--- An item string with a price, confidence and sales per day, and optionally its sell options.
---@param cur number          Copper
---@param conf number         Confidence %
---@param sold number         Units sold per day
---@param sell table|nil      { postPrice, sellValue, chance (0-1), refStack, curQty (default 20), supply (default 90),
---                           falling (true: the I line's falling flag, EX29) }
---@return string
function UIWorld.Item(cur, conf, sold, sell)
  sell = sell or {}
  -- cur, curQty, curAgeMin, med7, med30, p10, p90, trend10, sold10, listed10, supply, conf, seasonality,
  -- postPrice, refStack, sellValue, volumeUnknown, chance1000
  local fields = { cur, sell.curQty or 20, 30, "", "", "", "", 0, sold * 10, "", sell.supply or 90, conf, "", sell.postPrice or "", sell.refStack or 20,
                   sell.sellValue or "", 0, sell.chance and math.floor(sell.chance * 1000 + 0.5) or "" }
  if sell.falling then                                     -- typicalSupply … dataWeeks empty, then falling (Market.FIELDS)
    for _ = 1, 17 do fields[#fields + 1] = "" end
    fields[#fields + 1] = 1
  end
  return table.concat(fields, ",") .. ";;"
end

--- Install AHProfitPlan with these actions for Amaya (and any other characters named in them).
--- AHSync only plans sales of stock you hold, so when the test set no bags, Amaya's posts, vendor sales
--- and disenchants that start no chain (no parent) put their units in her bags (A49).
---@param actions table[]  { id, kind, key, qty, price, at, net, parent, chance, peak, char, vendor, duration, to,
---                         limit, timing, reached, waitH, stockUses, netTarget (timed buys, EX30), relists,
---                         valueKind ("f" for full, export 14, EX29) }
function UIWorld.Plan(actions)
  local Stubs = require("wow_stubs")
  if next(Stubs.world.containers) == nil then UIWorld.StockFor(actions) end
  local byChar, count, length = {}, 0, 0
  for _, a in ipairs(actions) do
    local text = table.concat({ a.id, a.kind, a.key, a.qty, a.price or "", a.at, a.net or "", a.parent or "", "",
                                a.status or "pending", a.chance or "", a.peak or "", a.vendor and "v" or "",
                                a.duration or "", a.to or "" }, ";")
    if a.timing or a.stockUses or a.netTarget or a.relists or a.valueKind then   -- export 13's six trailing fields (EX30)
      text = text .. ";" .. table.concat({ "", a.limit or "", a.timing or "", a.reached or "", a.waitH or "",
                                           a.stockUses or "", a.netTarget or "" }, ";")
    end
    if a.relists or a.valueKind then                                  -- export 14's two more (EX29)
      text = text .. ";" .. (a.relists or "") .. ";" .. (a.valueKind or "")
    end
    local char = a.char or "Amaya-Grommash"
    byChar[char] = byChar[char] or {}
    table.insert(byChar[char], text)
    count, length = count + 1, length + #text
  end
  _G.AHProfitPlan = { schemaVersion = 1, exportVersion = 14, generatedAt = 0, checksum = count .. ":" .. length,
                      ingestedUntil = {}, actions = byChar, rules = {} }
end

--- Put the units of Amaya's planned sales (no parent) in her bags, one stack per item.
---@param actions table[]  As UIWorld.Plan
function UIWorld.StockFor(actions)
  local Stubs = require("wow_stubs")
  local units, keys = {}, {}
  for _, a in ipairs(actions) do
    local mine = (a.char or "Amaya-Grommash") == "Amaya-Grommash"
    if mine and not a.parent and (a.kind == "post" or a.kind == "vendor" or a.kind == "de") and a.key > 0
       and a.key < 2147483648 then
      if not units[a.key] then keys[#keys + 1] = a.key end
      units[a.key] = (units[a.key] or 0) + a.qty
    end
  end
  table.sort(keys)
  local slots = {}
  for i, key in ipairs(keys) do slots[i] = { id = key, count = units[key] } end
  if #slots > 0 then Stubs.world.containers[0] = { size = math.max(16, #slots), slots = slots } end
end

--- Give the installed files a portfolio (EX17, EX18): Amaya's candidates in the market file and a snapshot in the plan
--- file, checksums updated, as an AHSync export since M11 carries them (the Portfolio tab and the AH panel's unfunded rows).
---@param candidates string[]  K strings ("cid;strategy;charId;outKey;outQty;inputs;gold;cashBasis;net;chance1000;saleMs;
---                            windowEndMs;conf;needs;status")
---@param snapshotMs number    The snapshot's time
---@param gold number          Amaya's gold at the snapshot, copper
function UIWorld.Portfolio(candidates, snapshotMs, gold)
  local market = AHProfitMarket.markets[UIWorld.MARKET]
  market.K = candidates
  local count, length = AHProfitMarket.checksum:match("^(%d+):(%d+)$")
  count, length = tonumber(count), tonumber(length)
  for _, text in ipairs(candidates) do count, length = count + 1, length + #text end
  AHProfitMarket.checksum = count .. ":" .. length
  local portfolio = snapshotMs .. ";300;150;50;8;20;20;7;1;355800;41800;64940;62500"
  local goldText = gold .. "," .. snapshotMs
  AHProfitPlan.portfolio, AHProfitPlan.gold, AHProfitPlan.reserved = { [UIWorld.MARKET] = portfolio },
    { ["Amaya-Grommash"] = goldText }, {}
  count, length = AHProfitPlan.checksum:match("^(%d+):(%d+)$")
  AHProfitPlan.checksum = (tonumber(count) + 2) .. ":" .. (tonumber(length) + #portfolio + #goldText)
end

--- The Portfolio tab's shown Do next lines as texts, top down, coins as text (A111): a row is
--- "BADGE Item | qty | cost | net | chance | when" (the chance without its dot), a group "head: Now", a note
--- "note: …", the bottom line "bottom: …".
---@return string[]
function UIWorld.DoNextTexts()
  local out = {}
  --- Coin icons back to their letters.
  local function NoCoins(text)
    return (text:gsub("|T[^|]-GoldIcon[^|]-|t", "g"):gsub("|T[^|]-SilverIcon[^|]-|t", "s"):gsub("|T[^|]-CopperIcon[^|]-|t", "c"))
  end
  local VM = { WithoutCoins = NoCoins }
  local ui = AHProfit.MainWindow.Frames()
  for _, line in ipairs((ui.doNext or { lines = {} }).lines) do
    if line:IsShown() then
      local c = line.cells
      if line.badgeText:IsShown() then
        local chance = (c.chance:GetText() or ""):gsub("|T.-|t", ""):gsub("%s+$", "")
        out[#out + 1] = table.concat({ line.badgeText:GetText() .. " " .. c.item:GetText(), c.qty:GetText() or "",
          VM.WithoutCoins(c.cost:GetText() or ""), VM.WithoutCoins(c.net:GetText() or ""), chance,
          c.when:GetText() or "" }, " | ")
      elseif line.cells.item:IsShown() then           -- the column headings: left out
      elseif line.label:IsShown() then
        out[#out + 1] = "head: " .. line.label:GetText()
      elseif line.body:IsShown() then
        out[#out + 1] = "note: " .. VM.WithoutCoins(line.body:GetText() or "")
      else
        local parts = {}
        for _, part in ipairs(line.parts) do if part:IsShown() then parts[#parts + 1] = part.caption:GetText() end end
        out[#out + 1] = "bottom: " .. table.concat(parts, "")
      end
    end
  end
  return out
end

return UIWorld
