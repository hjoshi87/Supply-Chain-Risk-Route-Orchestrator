# test_mcp_direct.py  ← place in project root
import asyncio
from mcp import ClientSession
from mcp.client.stdio import stdio_client
import sys

async def test_mcp_server():
    server_params = {
        "command": sys.executable,  # uses your .venv python
        "args": ["-m", "tools.mcp_server"]
    }
    
    from mcp.client.stdio import StdioServerParameters
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "tools.mcp_server"]
    )
    
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            # This does the handshake properly
            await session.initialize()
            
            # Test 1: list tools
            tools = await session.list_tools()
            print("=== TOOLS REGISTERED ===")
            for tool in tools.tools:
                print(f"  - {tool.name}: {tool.description[:60]}...")
            
            # Test 2: call check_inventory
            print("\n=== CALLING check_inventory ===")
            result = await session.call_tool(
                "check_inventory",
                {
                    "destination_id": "BERLIN_WH_01",
                    "sku_id": "SKU_ELEC_001",
                    "eta_delta_hours": 4.0
                }
            )
            print(result.content[0].text)

            # Test 3: call weather data
            print("\n=== CALLING get_weather ===")
            result = await session.call_tool(
                "get_weather", 
                {"route_id": "ROUTE_A"}
            )
            print(result.content[0].text)

            # Test 4: Traffic Data
            print("\n=== CALLING get_traffic ===")
            result = await session.call_tool(
                "get_traffic", 
                {"route_id": "ROUTE_A"}
            )
            print(result.content[0].text)   

            print("\n=== CALLING validate_budget ===")
            result = await session.call_tool(
                "validate_budget", 
                {
                "shipment_id": "SHIP_001",
                "extra_cost": 500
                }
            )
            print(result.content[0].text)

            print("\n=== CALLING update_shipment_status ===")
            result = await session.call_tool("update_shipment_status", {
                "shipment_id": "SHIP_001",
                "new_route": "ROUTE_B",
                "eta_delta_hours": 4.0,
                "reason": "Storm detected on ROUTE_A"
                }
            )
            print(result.content[0].text)

if __name__ == "__main__":
    asyncio.run(test_mcp_server())