import anthropic
import asyncio
import json
from tools.mcp_server import check_inventory

client = anthropic.Anthropic()


def extract_json_from_text(text: str) -> dict | None:
    text = (text or "").strip()
    if not text:
        return None

    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    if "```" in text:
        parts = text.split("```")
        for part in parts:
            candidate = part.strip()
            if candidate.startswith("json"):
                candidate = candidate[4:].strip()
            try:
                return json.loads(candidate)
            except json.JSONDecodeError:
                continue

    start = text.find("{")
    while start != -1:
        depth = 0
        for i, ch in enumerate(text[start:], start):
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
            if depth == 0:
                candidate = text[start : i + 1]
                try:
                    return json.loads(candidate)
                except json.JSONDecodeError:
                    break
        start = text.find("{", start + 1)
    return None

SYSTEM_PROMPT = """You are the Inventory Agent in a supply chain orchestration system.

Your job:
1. Call check_inventory for the shipment's destination and SKU
2. Determine if the warehouse has enough stock to survive the proposed delay
3. Return ONLY this JSON — no other text:

{
  "agent": "inventory",
  "status": "VIABLE" or "NOT_VIABLE",
  "units_on_hand": 0,
  "hours_of_coverage": 0.0,
  "eta_delta_hours": 0.0,
  "stockout_risk": true or false,
  "reasoning": "",
  "assumptions": []
}"""

TOOLS = [
    {
        "name": "check_inventory",
        "description": "Check warehouse inventory levels for a SKU.",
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

async def execute_tool(name: str, args: dict) -> str:
    if name == "check_inventory":
        result = await check_inventory(
            args["destination_id"],
            args["sku_id"],
            args["eta_delta_hours"]
        )
        return result[0].text
    return json.dumps({"error": f"Unknown tool: {name}"})

async def run_inventory_agent(shipment: dict, eta_delta_hours: float) -> dict:
    messages = [
        {
            "role": "user",
            "content": (
                f"Shipment context:\n{json.dumps(shipment, indent=2)}\n\n"
                f"The Logistics Agent proposes a reroute adding {eta_delta_hours} hours. "
                f"Check if {shipment['destination_id']} has enough {shipment['sku_id']} stock. "
                f"Return your JSON decision."
            )
        }
    ]

    while True:
        response = client.messages.create(
            model="claude-3-haiku-20240307",
            max_tokens=1024,
            system=SYSTEM_PROMPT,
            tools=TOOLS,
            messages=messages
        )

        if response.stop_reason == "tool_use":
            tool_results = []
            for block in response.content:
                if block.type == "tool_use":
                    print(f"  [Inventory] Calling {block.name}({block.input})")
                    result = await execute_tool(block.name, block.input)
                    tool_results.append({
                        "type": "tool_result",
                        "tool_use_id": block.id,
                        "content": result
                    })
            messages.append({"role": "assistant", "content": response.content})
            messages.append({"role": "user", "content": tool_results})

        elif response.stop_reason == "end_turn":
            text = next((b.text for b in response.content if hasattr(b, "text")), "{}")
            parsed = extract_json_from_text(text)
            if parsed is not None:
                return parsed
            return {"agent": "inventory", "status": "ERROR", "raw": text}
        else:
            break

    return {"agent": "inventory", "status": "ERROR", "reason": "Unexpected stop"}