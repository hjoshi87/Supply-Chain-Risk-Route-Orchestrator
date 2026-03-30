import anthropic
import asyncio
import json
from tools.mcp_server import get_weather, get_traffic

client = anthropic.Anthropic()

SYSTEM_PROMPT = """You are the Logistics Agent in a supply chain orchestration system.

Your job:
1. Call get_weather and get_traffic for the shipment's current route
2. If disruption detected, identify the alternate route
3. Calculate total delay (weather delay + traffic delay)
4. Estimate extra cost from traffic data
5. Return ONLY this JSON — no other text:

{
  "agent": "logistics",
  "status": "REROUTE_RECOMMENDED" or "PROCEED_NORMAL",
  "current_route": "",
  "alternate_route": "",
  "eta_delta_hours": 0.0,
  "extra_cost_eur": 0,
  "disruption_reason": "",
  "confidence": 0.0,
  "assumptions": []
}"""

def extract_json_from_text(text: str) -> dict | None:
    text = (text or "").strip()
    if not text:
        return None

    # First try raw JSON
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    # Then fenced JSON blocks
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

    # Fallback: find first balanced braces object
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


TOOLS = [
    {
        "name": "get_weather",
        "description": "Get weather forecast and disruption risk for a route.",
        "input_schema": {
            "type": "object",
            "properties": {
                "route_id": {"type": "string"}
            },
            "required": ["route_id"]
        }
    },
    {
        "name": "get_traffic",
        "description": "Get traffic conditions and delay estimate for a route.",
        "input_schema": {
            "type": "object",
            "properties": {
                "route_id": {"type": "string"}
            },
            "required": ["route_id"]
        }
    }
]

async def execute_tool(name: str, args: dict) -> str:
    if name == "get_weather":
        result = await get_weather(args["route_id"])
    elif name == "get_traffic":
        result = await get_traffic(args["route_id"])
    else:
        return json.dumps({"error": f"Unknown tool: {name}"})
    return result[0].text

async def run_logistics_agent(shipment: dict) -> dict:
    messages = [
        {
            "role": "user",
            "content": (
                f"Assess route risk for this shipment:\n{json.dumps(shipment, indent=2)}\n\n"
                f"Check weather and traffic for route {shipment['current_route']}. "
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
            # Execute all tool calls
            tool_results = []
            for block in response.content:
                if block.type == "tool_use":
                    print(f"  [Logistics] Calling {block.name}({block.input})")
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
            return {"agent": "logistics", "status": "ERROR", "raw": text}
        else:
            break

    return {"agent": "logistics", "status": "ERROR", "reason": "Unexpected stop"}