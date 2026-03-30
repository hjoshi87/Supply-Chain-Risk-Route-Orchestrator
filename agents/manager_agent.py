import anthropic
import asyncio
import json
import uuid
from datetime import datetime
from agents.logistics_agent import run_logistics_agent
from agents.inventory_agent import run_inventory_agent
from agents.finance_agent import run_finance_agent
from tools.mcp_server import update_shipment_status
from db.connection import get_connection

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

SYSTEM_PROMPT = """You are the Manager Agent in a multi-agent supply chain orchestration system.

You receive structured outputs from three sub-agents:
- Logistics Agent: assessed route risk and proposed a reroute
- Inventory Agent: validated if stock can survive the delay
- Finance Agent: validated if the extra cost is within budget

Your decision rules — apply them strictly:
1. APPROVE reroute ONLY if ALL three conditions are met:
   - Logistics status = REROUTE_RECOMMENDED
   - Inventory status = VIABLE
   - Finance status = APPROVED
2. If ANY agent returns a negative status → decision is HOLD
3. If ANY agent returned an ERROR → decision is HOLD, flag for human review

Return ONLY this JSON — no other text:

{
  "decision": "APPROVED" or "HOLD",
  "reasoning": "one sentence explaining the decision",
  "logistics_summary": "",
  "inventory_summary": "",
  "finance_summary": "",
  "action": "update_shipment_status" or "none",
  "new_route": "",
  "eta_delta_hours": 0.0,
  "extra_cost_eur": 0,
  "hold_reason": "" 
}"""

async def run_manager_agent(shipment: dict) -> dict:
    run_id = str(uuid.uuid4())[:8]
    timestamp = datetime.now().isoformat()

    print(f"\n{'='*60}")
    print(f"MANAGER AGENT — Run ID: {run_id}")
    print(f"Shipment: {shipment['shipment_id']} | {timestamp}")
    print(f"{'='*60}")

    # ── Step 1: Run all three sub-agents sequentially ──────────────
    print("\n[1/4] Running Logistics Agent...")
    logistics = await run_logistics_agent(shipment)
    print(f"      → {logistics.get('status')} | ETA +{logistics.get('eta_delta_hours')}hrs | Cost +€{logistics.get('extra_cost_eur')}")

    print("\n[2/4] Running Inventory Agent...")
    inventory = await run_inventory_agent(
        shipment,
        logistics.get("eta_delta_hours", 4.0)
    )
    print(f"      → {inventory.get('status')} | Coverage: {inventory.get('hours_of_coverage')}hrs")

    print("\n[3/4] Running Finance Agent...")
    finance = await run_finance_agent(
        shipment,
        logistics.get("extra_cost_eur", 500)
    )
    print(f"      → {finance.get('status')} | Cost: {finance.get('cost_pct_of_cargo')}% of cargo value")

    # ── Step 2: Manager makes final decision ───────────────────────
    print("\n[4/4] Manager Agent making final decision...")

    messages = [
        {
            "role": "user",
            "content": (
                f"Shipment context:\n{json.dumps(shipment, indent=2)}\n\n"
                f"Sub-agent outputs:\n"
                f"LOGISTICS: {json.dumps(logistics, indent=2)}\n"
                f"INVENTORY: {json.dumps(inventory, indent=2)}\n"
                f"FINANCE: {json.dumps(finance, indent=2)}\n\n"
                f"Make your final decision. Return JSON only."
            )
        }
    ]

    response = client.messages.create(
        model="claude-sonnet-4-20250514",
        max_tokens=1024,
        system=SYSTEM_PROMPT,
        messages=messages
    )

    text = next((b.text for b in response.content if hasattr(b, "text")), "{}")
    parsed = extract_json_from_text(text)
    if parsed is not None:
        decision = parsed
    else:
        decision = {
            "decision": "HOLD",
            "reasoning": "Manager agent failed to return valid JSON",
            "raw": text
        }

    # ── Step 3: Execute action if approved ─────────────────────────
    if decision.get("decision") == "APPROVED":
        # Collect all assumptions agents made (fallbacks used)
        all_assumptions = (
            logistics.get("assumptions", []) +
            inventory.get("assumptions", []) +
            finance.get("assumptions", [])
        )
        print("\n      ✓ Decision: APPROVED — writing to Digital Twin...")
        write_result = await update_shipment_status(
            shipment_id=shipment["shipment_id"],
            new_route=decision.get("new_route", logistics.get("alternate_route", "")),
            eta_delta_hours=decision.get("eta_delta_hours", logistics.get("eta_delta_hours", 0)),
            reason=decision.get("reasoning", ""),
            assumptions=all_assumptions
        )
        write_data = json.loads(write_result[0].text)
        decision["shadow_run_id"] = write_data.get("run_id")
        decision["approval_endpoint"] = f"/approve/{write_data.get('run_id')}"
        decision["digital_twin_updated"] = write_data.get("digital_twin_updated")
    else:
        print(f"\n      ✗ Decision: HOLD — {decision.get('hold_reason', decision.get('reasoning'))}")
        run_id = str(uuid.uuid4())[:8]
        all_assumptions = (
            logistics.get("assumptions", []) +
            inventory.get("assumptions", []) +
            finance.get("assumptions", [])
        )
        try:
            conn = get_connection()
            cur = conn.cursor()
            cur.execute("""
                INSERT INTO decision_log 
                    (run_id, shipment_id, agent_decision, agent_reasoning, mode, assumptions_made)
                VALUES (%s, %s, %s, %s, %s,%s)
            """, (
                run_id,
                shipment["shipment_id"],
                "HOLD",
                json.dumps({
                    "reason": decision.get("hold_reason", decision.get("reasoning")),
                    "logistics": logistics.get("status"),
                    "inventory": inventory.get("status"),
                    "finance": finance.get("status")
                }),
                "shadow",
                json.dumps(all_assumptions)
            ))
            conn.commit()
            conn.close()
            decision["shadow_run_id"] = run_id
        except Exception as e:
            print(f"      Warning: Could not write HOLD to DB: {e}")
        

    # ── Step 4: Build full audit record ───────────────────────────
    full_output = {
        "run_id": run_id,
        "timestamp": timestamp,
        "shipment_id": shipment["shipment_id"],
        "decision": decision,
        "agent_outputs": {
            "logistics": logistics,
            "inventory": inventory,
            "finance": finance
        },
        "mode": "shadow"
    }

    return full_output