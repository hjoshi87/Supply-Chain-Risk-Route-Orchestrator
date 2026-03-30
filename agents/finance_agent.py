import anthropic
import asyncio
import json
from tools.mcp_server import validate_budget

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

SYSTEM_PROMPT = """You are the Finance Agent in a supply chain orchestration system.

Your job:
1. Call validate_budget with the shipment ID and extra reroute cost
2. Check if the cost is within the 2% cargo value threshold
3. Return ONLY this JSON — no other text:

{
  "agent": "finance",
  "status": "APPROVED" or "REJECTED",
  "cargo_value_eur": 0,
  "extra_cost_eur": 0,
  "cost_pct_of_cargo": 0.0,
  "threshold_pct": 2.0,
  "reasoning": "",
  "assumptions": []
}"""

TOOLS = [
    {
        "name": "validate_budget",
        "description": "Validate reroute cost against cargo value. Approved if under 2%.",
        "input_schema": {
            "type": "object",
            "properties": {
                "shipment_id": {"type": "string"},
                "extra_cost": {"type": "number"}
            },
            "required": ["shipment_id", "extra_cost"]
        }
    }
]

async def execute_tool(name: str, args: dict) -> str:
    if name == "validate_budget":
        result = await validate_budget(args["shipment_id"], args["extra_cost"])
        return result[0].text
    return json.dumps({"error": f"Unknown tool: {name}"})

async def run_finance_agent(shipment: dict, extra_cost: float) -> dict:
    messages = [
        {
            "role": "user",
            "content": (
                f"Shipment context:\n{json.dumps(shipment, indent=2)}\n\n"
                f"The Logistics Agent proposes a reroute costing an extra €{extra_cost}. "
                f"Validate this against the cargo value budget threshold. "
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
                    print(f"  [Finance] Calling {block.name}({block.input})")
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
            return {"agent": "finance", "status": "ERROR", "raw": text}
        else:
            break

    return {"agent": "finance", "status": "ERROR", "reason": "Unexpected stop"}