import anthropic
import asyncio
import json
from tools.mcp_server import check_inventory
from dotenv import load_dotenv
import os

current_dir = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(current_dir, "..", ".env"))

client = anthropic.Anthropic()  # needs ANTHROPIC_API_KEY in env

tools = [
    {
        "name": "check_inventory",
        "description": "Check inventory levels at a destination warehouse for a specific SKU. Returns units on hand, safety stock, and whether a reroute delay is viable.",
        "input_schema": {
            "type": "object",
            "properties": {
                "destination_id": {"type": "string"},
                "sku_id": {"type": "string"},
                "eta_delta_hours": {"type": "number"}
            },
            "required": ["destination_id", "sku_id", "eta_delta_hours"]
        }
    }
]

async def run_inventory_agent(shipment_context: dict) -> dict:
    messages = [
        {
            "role": "user",
            "content": (
                f"Shipment context: {json.dumps(shipment_context)}\n\n"
                "A storm is forcing a reroute. Check if the destination warehouse "
                "has enough stock to cover the delay. Return your assessment as JSON with "
                "fields: status (VIABLE or NOT_VIABLE), coverage_hours, reasoning."
            )
        }
    ]

    # First call — Claude decides to use the tool
    response = client.messages.create(
        model="claude-3-haiku-20240307",
        max_tokens=1024,
        tools=tools,
        messages=messages
    )

    print(f"Stop reason: {response.stop_reason}")

    # If Claude called a tool, execute it and send result back
    if response.stop_reason == "tool_use":
        tool_use_block = next(b for b in response.content if b.type == "tool_use")
        print(f"Claude called: {tool_use_block.name}")
        print(f"With args: {json.dumps(tool_use_block.input, indent=2)}")

        # Execute your actual MCP tool
        tool_result = await check_inventory(
            tool_use_block.input["destination_id"],
            tool_use_block.input["sku_id"],
            tool_use_block.input["eta_delta_hours"]
        )
        tool_output = tool_result[0].text

        print(f"\nTool returned: {tool_output}")

        # Second call — send tool result back to Claude for final reasoning
        messages.append({"role": "assistant", "content": response.content})
        messages.append({
            "role": "user",
            "content": [
                {
                    "type": "tool_result",
                    "tool_use_id": tool_use_block.id,
                    "content": tool_output
                }
            ]
        })

        final_response = client.messages.create(
            model="claude-3-haiku-20240307",
            max_tokens=1024,
            tools=tools,
            messages=messages
        )

        final_text = next(
            (b.text for b in final_response.content if hasattr(b, "text")), 
            "No text response"
        )
        print(f"\n=== INVENTORY AGENT DECISION ===\n{final_text}")
        return {"raw": final_text}

    else:
        # Claude answered without calling a tool — shouldn't happen but handle it
        text = next((b.text for b in response.content if hasattr(b, "text")), "")
        print(f"Claude responded without tool use: {text}")
        return {"raw": text}


if __name__ == "__main__":
    # Set your API key first:

    shipment = {
        "shipment_id": "SHIP_001",
        "destination_id": "BERLIN_WH_01",
        "sku_id": "SKU_ELEC_001",
        "eta_delta_hours": 4.0,
        "cargo_value": 50000
    }

    asyncio.run(run_inventory_agent(shipment))