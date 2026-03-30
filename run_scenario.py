import asyncio
import json
from agents.manager_agent import run_manager_agent

async def main():
    # ── Scenario 1: Storm on ROUTE_A — should APPROVE reroute ─────
    print("\n" + "🔴 " * 20)
    print("SCENARIO 1: Storm detected on ROUTE_A")
    print("🔴 " * 20)

    shipment_1 = {
        "shipment_id": "SHIP_001",
        "current_route": "ROUTE_A",
        "alternate_route": "ROUTE_B",
        "destination_id": "BERLIN_WH_01",
        "sku_id": "SKU_ELEC_001",
        "cargo_value": 50000
    }

    result_1 = await run_manager_agent(shipment_1)

    print("\n" + "="*60)
    print("FINAL DECISION OUTPUT")
    print("="*60)
    print(json.dumps(result_1["decision"], indent=2))

    if result_1["decision"].get("decision") == "APPROVED":
        print(f"\n✅ Reroute APPROVED")
        print(f"   New route    : {result_1['decision'].get('new_route')}")
        print(f"   ETA delta    : +{result_1['decision'].get('eta_delta_hours')} hours")
        print(f"   Extra cost   : €{result_1['decision'].get('extra_cost_eur')}")
        print(f"   Shadow run   : {result_1['decision'].get('shadow_run_id')}")
        print(f"   Approve at   : {result_1['decision'].get('approval_endpoint')}")
    else:
        print(f"\n🛑 Reroute HELD")
        print(f"   Reason: {result_1['decision'].get('hold_reason')}")

    # ── Scenario 2: Force expensive reroute to test Finance rejection ──
    print("\n\n" + "🟡 " * 20)
    print("SCENARIO 2: Expensive reroute — Finance should REJECT")
    print("🟡 " * 20)

    # Temporarily override cargo_value to make cost exceed 2%
    shipment_2 = {
        "shipment_id": "SHIP_002",
        "current_route": "ROUTE_A",
        "alternate_route": None,
        "destination_id": "FRANKFURT_WH_01",
        "sku_id": "SKU_AUTO_PARTS",
        "cargo_value": 12000   # €500 reroute = 4.1% → should REJECT
    }

    result_2 = await run_manager_agent(shipment_2)
    print("\n" + "="*60)
    print("FINAL DECISION OUTPUT")
    print("="*60)
    print(json.dumps(result_2["decision"], indent=2))

if __name__ == "__main__":
    asyncio.run(main())