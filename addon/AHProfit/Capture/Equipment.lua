-- Capture/Equipment.lua: what each character wears, as "slot,key,itemLevel" rows (SPEC §2.2.1 equipped gear, A129).
-- Logged so an assistant can tell what a character wears and look up upgrades (the user, 2026-12-10). Gear is not
-- stock: it never goes into `inventory`, and the bags' listeners are never called, so nothing offers it for sale.

local AHProfit = AHProfit
local Adapter = AHProfit.Adapter
local Events = AHProfit.Events
local DB = AHProfit.DB
local Characters = AHProfit.Capture.Characters
local Inventory = AHProfit.Capture.Inventory

local Equipment = {}
AHProfit.Capture.Equipment = Equipment

--- Encode worn items by slot.
---@param items table[]  { slot, key, ilvl } per worn item
---@return string        e.g. "7,2852,1;10,6585,18"; "" when nothing is worn
function Equipment.Encode(items)
  local rows = {}
  for i, item in ipairs(items) do rows[i] = { item.slot, item.key, item.ilvl } end
  table.sort(rows, function(a, b) return a[1] < b[1] end)
  return DB.EncodeRows(rows)
end

--- Replace one character's equipped gear, with its capture time; nothing is written for an incomplete read.
---@param db table          The database; db.equipment[charId] and db.itemNames change
---@param charId string     "Name-Realm"
---@param items table[]|nil { slot, key, ilvl, name, quality } as read by the Adapter; nil when incomplete
---@return boolean          true when written
function Equipment.Capture(db, charId, items)
  if not items then return false end
  db.equipment[charId] = { at = Adapter.NowMs(), items = Equipment.Encode(items) }
  Inventory.RememberNames(db, items)
  return true
end

local OnItemInfo

--- Read and store the current character's gear; an incomplete read waits once for item info to arrive.
local function CaptureLive()
  local db = DB.Get()
  if not db then return end
  if not Equipment.Capture(db, Characters.CurrentId(), Adapter.ReadEquipment()) then
    -- UNVERIFIED: GET_ITEM_INFO_RECEIVED fires when an uncached item's info arrives.
    Events.Register("GET_ITEM_INFO_RECEIVED", OnItemInfo)
  end
end

--- GET_ITEM_INFO_RECEIVED after an incomplete read: stop listening and retry, debounced.
function OnItemInfo()
  Events.Unregister("GET_ITEM_INFO_RECEIVED", OnItemInfo)
  Events.Debounce("equipment", CaptureLive)
end

--- PLAYER_LOGIN: read the gear once the character is in the world, never in combat.
local function OnLogin()
  Events.RunWhenSafe("equipment", CaptureLive)
end

--- PLAYER_EQUIPMENT_CHANGED: one event per slot changed, so capture once after the burst (SPEC §5.1).
local function OnChanged()
  Events.Debounce("equipment", CaptureLive)
end

Events.Register("PLAYER_LOGIN", OnLogin)
-- UNVERIFIED: PLAYER_EQUIPMENT_CHANGED fires on Forever when a slot changes, as on Classic.
Events.Register("PLAYER_EQUIPMENT_CHANGED", OnChanged)
