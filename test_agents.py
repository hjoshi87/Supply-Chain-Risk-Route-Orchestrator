import asyncio
import json
from agents.logistics_agent import run_logistics_agent
from agents.inventory_agent import run_inventory_agent
from agents.finance_agent import run_finance_agent

async def test_all_agents():
    shipment = {
        "shipment_id": "SHIP_001",
        "current_route": "ROUTE_A",
        "destination_id": "BERLIN_WH_01",
        "sku_id": "SKU_ELEC_001",
        "cargo_value": 50000
    }

    print("=" * 50)
    print("RUNNING LOGISTICS AGENT")
    print("=" * 50)
    logistics = await run_logistics_agent(shipment)
    print(json.dumps(logistics, indent=2))

    print("\n" + "=" * 50)
    print("RUNNING INVENTORY AGENT")
    print("=" * 50)
    eta_delta = logistics.get("eta_delta_hours", 4.0)
    inventory = await run_inventory_agent(shipment, eta_delta)
    print(json.dumps(inventory, indent=2))

    print("\n" + "=" * 50)
    print("RUNNING FINANCE AGENT")
    print("=" * 50)
    extra_cost = logistics.get("extra_cost_eur", 500)
    finance = await run_finance_agent(shipment, extra_cost)
    print(json.dumps(finance, indent=2))

    print("\n" + "=" * 50)
    print("ALL AGENT OUTPUTS SUMMARY")
    print("=" * 50)
    print(f"Logistics : {logistics.get('status')}")
    print(f"Inventory : {inventory.get('status')}")
    print(f"Finance   : {finance.get('status')}")

if __name__ == "__main__":
    asyncio.run(test_all_agents())