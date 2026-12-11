-- Specs for addon/AHProfit/Capture/Equipment.lua: what each character wears (SPEC §2.2.1 equipped gear).

local Stubs = require("wow_stubs")

local AMAYA = "Amaya-Grommash"
local NOW = 1760000000000            -- the stubs' server time at login, ms

describe("Equipment", function()
  it("A129 the gear is captured at login and after each change, whole, only when complete and never in combat", function()
    Stubs.Reset()
    Stubs.world.equipped = { [7] = { id = 2852 }, [10] = { id = 6585 } }       -- pants (ilvl 1), gloves (ilvl 18)
    local bagsNotified = 0
    Stubs.Login()
    AHProfit.Capture.Inventory.OnChange(function() bagsNotified = bagsNotified + 1 end)
    assert_eq(AHProfitDB.equipment[AMAYA], { at = NOW, items = "7,2852,1;10,6585,18" })
    assert_eq(AHProfitDB.itemNames[2852], "1,Copper Chain Pants,0,4")
    assert_eq(AHProfitDB.itemNames[6585], "1,Scouting Gloves,0,4")
    assert_eq(AHProfitDB.inventory[AMAYA].bags, "")                              -- gear is not stock

    Stubs.Advance(1)
    Stubs.world.equipped[10] = nil                                               -- the gloves come off
    Stubs.FireEvent("PLAYER_EQUIPMENT_CHANGED", 10, true)
    Stubs.FireEvent("PLAYER_EQUIPMENT_CHANGED", 10, true)
    assert_eq(AHProfitDB.equipment[AMAYA].items, "7,2852,1;10,6585,18")          -- waits for the burst to end
    Stubs.Advance(0.5)
    assert_eq(AHProfitDB.equipment[AMAYA], { at = NOW + 1000, items = "7,2852,1" })

    Stubs.ITEM_NAMES[9999] = "Uncached Helm"
    Stubs.world.uncached[9999] = true
    Stubs.world.equipped[1] = { id = 9999 }
    Stubs.FireEvent("PLAYER_EQUIPMENT_CHANGED", 1, false)
    Stubs.Advance(0.5)
    assert_eq(AHProfitDB.equipment[AMAYA].items, "7,2852,1")                     -- incomplete: the last one stays
    assert_eq(Stubs.IsRegistered("GET_ITEM_INFO_RECEIVED"), true)
    Stubs.world.uncached[9999] = nil
    Stubs.FireEvent("GET_ITEM_INFO_RECEIVED", 9999, true)
    Stubs.Advance(0.5)
    assert_eq(AHProfitDB.equipment[AMAYA].items, "1,9999,1;7,2852,1")
    Stubs.ITEM_NAMES[9999] = nil

    Stubs.EnterCombat()
    Stubs.world.equipped[1] = nil
    Stubs.FireEvent("PLAYER_EQUIPMENT_CHANGED", 1, true)
    Stubs.Advance(0.5)
    assert_eq(AHProfitDB.equipment[AMAYA].items, "1,9999,1;7,2852,1")            -- nothing in combat
    Stubs.LeaveCombat()
    assert_eq(AHProfitDB.equipment[AMAYA].items, "7,2852,1")
    assert_eq(bagsNotified, 0)
  end)

  it("A129 nothing worn encodes as empty, and a client without the slot API writes nothing", function()
    Stubs.Reset()
    Stubs.Login()
    assert_eq(AHProfitDB.equipment[AMAYA], { at = NOW, items = "" })
    assert_eq(AHProfit.Capture.Equipment.Capture(AHProfitDB, AMAYA, nil), false)
    Stubs.Define("GetInventoryItemLink", nil)
    assert_eq(AHProfit.Adapter.ReadEquipment(), nil)
  end)
end)
