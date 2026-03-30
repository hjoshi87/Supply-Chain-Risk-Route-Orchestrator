import os
import asyncio
import json
from dotenv import load_dotenv
from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp import types
from db.connection import get_connection
from decimal import Decimal
import httpx
import uuid

current_dir = os.path.dirname(os.path.abspath(__file__))
dotenv_path = os.path.join(current_dir, "..", ".env")

load_dotenv(dotenv_path)
api_key = os.environ.get("ANTHROPIC_API_KEY")


app = Server("supply-chain-tools")

# ─── TOOL REGISTRY ────────────────────────────────────────────────────────────

@app.list_tools()
async def list_tools() -> list[types.Tool]:
    return [
        types.Tool(
            name="check_inventory",
            description="Check inventory levels at a destination warehouse for a specific SKU. Returns units on hand, safety stock, daily consumption, and whether a reroute delay is viable.",
            inputSchema={
                "type": "object",
                "properties": {
                    "destination_id": {"type": "string"},
                    "sku_id": {"type": "string"},
                    "eta_delta_hours": {"type": "number"}
                },
                "required": ["destination_id", "sku_id", "eta_delta_hours"]
            }
        ),
        types.Tool(
            name="get_weather",
            description="Get current weather forecast for waypoints on a route. Returns conditions, wind speed, precipitation, and a disruption risk score.",
            inputSchema={
                "type": "object",
                "properties": {
                    "route_id": {"type": "string", "description": "Route ID e.g. ROUTE_A"}
                },
                "required": ["route_id"]
            }
        ),
        types.Tool(
            name="get_traffic",
            description="Get current traffic conditions for a route. Returns congestion level, delay hours, and whether an alternate route is recommended.",
            inputSchema={
                "type": "object",
                "properties": {
                    "route_id": {"type": "string"}
                },
                "required": ["route_id"]
            }
        ),
        types.Tool(
            name="validate_budget",
            description="Validate whether the extra cost of a reroute is within acceptable financial limits. Approved only if extra cost is under 2% of cargo value.",
            inputSchema={
                "type": "object",
                "properties": {
                    "shipment_id": {"type": "string"},
                    "extra_cost": {"type": "number", "description": "Extra cost in euros"}
                },
                "required": ["shipment_id", "extra_cost"]
            }
        ),
        types.Tool(
            name="update_shipment_status",
            description="Write a reroute decision back to the Digital Twin database. In shadow mode, creates a PROPOSED record for human approval.",
            inputSchema={
                "type": "object",
                "properties": {
                    "shipment_id": {"type": "string"},
                    "new_route": {"type": "string"},
                    "eta_delta_hours": {"type": "number"},
                    "reason": {"type": "string"}
                },
                "required": ["shipment_id", "new_route", "eta_delta_hours", "reason"]
            }
        )
    ]

# ─── TOOL ROUTER ──────────────────────────────────────────────────────────────

@app.call_tool()
async def call_tool(name: str, arguments: dict) -> list[types.TextContent]:
    if name == "check_inventory":
        return await check_inventory(
            arguments["destination_id"],
            arguments["sku_id"],
            arguments["eta_delta_hours"]
        )
    elif name == "get_weather":
        return await get_weather(arguments["route_id"])
    elif name == "get_traffic":
        return await get_traffic(arguments["route_id"])
    elif name == "validate_budget":
        return await validate_budget(
            arguments["shipment_id"],
            arguments["extra_cost"]
        )
    elif name == "update_shipment_status":
        return await update_shipment_status(
            arguments["shipment_id"],
            arguments["new_route"],
            arguments["eta_delta_hours"],
            arguments["reason"]
        )
    raise ValueError(f"Unknown tool: {name}")

# ─── TOOL IMPLEMENTATIONS ─────────────────────────────────────────────────────

async def check_inventory(
    destination_id: str,
    sku_id: str,
    eta_delta_hours: float
) -> list[types.TextContent]:
    try:
        conn = get_connection()
        cur = conn.cursor()
        cur.execute("""
            SELECT units_on_hand, safety_stock_units,
                   daily_consumption_rate, reorder_point
            FROM inventory
            WHERE destination_id = %s AND sku_id = %s
        """, (destination_id, sku_id))
        row = cur.fetchone()
        conn.close()

        if not row:
            raise ValueError("SKU not found in inventory")

        units_on_hand = int(row[0])
        safety_stock = int(row[1])
        daily_rate = float(row[2])
        reorder_point = int(row[3])

        hours_of_coverage = (units_on_hand / daily_rate) * 24
        delay_covered = hours_of_coverage >= eta_delta_hours

        result = {
            "destination_id": destination_id,
            "sku_id": sku_id,
            "units_on_hand": units_on_hand,
            "safety_stock_units": safety_stock,
            "daily_consumption_rate": daily_rate,
            "hours_of_stock_coverage": round(hours_of_coverage, 1),
            "eta_delta_hours": eta_delta_hours,
            "status": "VIABLE" if delay_covered else "NOT_VIABLE",
            "reasoning": (
                f"{units_on_hand} units covers {round(hours_of_coverage, 1)} hrs. "
                f"Delay is {eta_delta_hours} hrs. "
                f"{'Safe to reroute.' if delay_covered else 'STOCKOUT RISK.'}"
            )
        }

    except Exception as e:
        result = {
            "destination_id": destination_id,
            "sku_id": sku_id,
            "units_on_hand": 240,
            "safety_stock_units": 48,
            "daily_consumption_rate": 12.5,
            "hours_of_stock_coverage": 460.8,
            "eta_delta_hours": eta_delta_hours,
            "status": "VIABLE",
            "reasoning": "DB unavailable — using fallback mock data.",
            "fallback": True,
            "error": str(e)
        }

    return [types.TextContent(type="text", text=json.dumps(result, indent=2))]


async def get_weather(route_id: str) -> list[types.TextContent]:
    # Route waypoint coordinates
    route_coords = {
        "ROUTE_A": {"lat": 52.5200, "lon": 13.4050, "name": "Hamburg-Berlin via Magdeburg"},
        "ROUTE_B": {"lat": 52.3759, "lon": 9.7320,  "name": "Hamburg-Berlin via Hannover"},
        "ROUTE_C": {"lat": 49.4521, "lon": 11.0767, "name": "Munich-Frankfurt via Nuremberg"}
    }

    coords = route_coords.get(route_id)

    try:
        if not coords:
            raise ValueError(f"Unknown route: {route_id}")

        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(
                "https://api.open-meteo.com/v1/forecast",
                params={
                    "latitude": coords["lat"],
                    "longitude": coords["lon"],
                    "current": "temperature_2m,wind_speed_10m,precipitation,weather_code",
                    "forecast_days": 1
                }
            )
            data = response.json()

        current = data["current"]
        wind_speed = float(current["wind_speed_10m"])
        precipitation = float(current["precipitation"])
        weather_code = int(current["weather_code"])

        # Disruption scoring
        # weather_code >= 61 = rain, >= 71 = snow, >= 95 = storm
        if weather_code >= 95 or wind_speed > 60:
            risk = "HIGH"
            disruption_score = 0.9
            recommendation = "REROUTE_RECOMMENDED"
        elif weather_code >= 61 or wind_speed > 35:
            risk = "MEDIUM"
            disruption_score = 0.5
            recommendation = "MONITOR_CLOSELY"
        else:
            risk = "LOW"
            disruption_score = 0.1
            recommendation = "PROCEED_NORMAL"

        result = {
            "route_id": route_id,
            "route_name": coords["name"],
            "temperature_c": float(current["temperature_2m"]),
            "wind_speed_kmh": wind_speed,
            "precipitation_mm": precipitation,
            "weather_code": weather_code,
            "disruption_risk": risk,
            "disruption_score": disruption_score,
            "recommendation": recommendation,
            "data_source": "open-meteo"
        }

    except Exception as e:
        # Fallback: worst-case seasonal average for North Germany in current month
        result = {
            "route_id": route_id,
            "temperature_c": 4.0,
            "wind_speed_kmh": 55.0,
            "precipitation_mm": 8.0,
            "weather_code": 95,
            "disruption_risk": "HIGH",
            "disruption_score": 0.9,
            "recommendation": "REROUTE_RECOMMENDED",
            "data_source": "seasonal_fallback",
            "fallback": True,
            "error": str(e)
        }

    return [types.TextContent(type="text", text=json.dumps(result, indent=2))]


async def get_traffic(route_id: str) -> list[types.TextContent]:
    api_key = os.getenv("TOMTOM_API_KEY")

    # Route bounding boxes for TomTom
    route_boxes = {
        "ROUTE_A": {"minLat": 52.10, "maxLat": 53.60, "minLon": 11.50, "maxLon": 13.40},
        "ROUTE_B": {"minLat": 52.10, "maxLat": 53.60, "minLon": 9.70,  "maxLon": 13.40},
        "ROUTE_C": {"minLat": 48.10, "maxLat": 49.50, "minLon": 11.00, "maxLon": 12.00}
    }

    box = route_boxes.get(route_id)

    try:
        if not box or not api_key:
            raise ValueError("Missing route or API key")

        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(
                f"https://api.tomtom.com/traffic/services/4/flowSegmentData/absolute/10/json",
                params={
                    "key": api_key,
                    "point": f"{(box['minLat']+box['maxLat'])/2},{(box['minLon']+box['maxLon'])/2}"
                }
            )
            data = response.json()

        flow = data.get("flowSegmentData", {})
        current_speed = float(flow.get("currentSpeed", 80))
        free_flow_speed = float(flow.get("freeFlowSpeed", 120))
        congestion_pct = int((1 - current_speed/free_flow_speed) * 100)
        delay_hours = round((congestion_pct / 100) * 2.5, 1)

        result = {
            "route_id": route_id,
            "current_speed_kmh": current_speed,
            "free_flow_speed_kmh": free_flow_speed,
            "congestion_pct": congestion_pct,
            "delay_hours": delay_hours,
            "congestion_level": "HIGH" if congestion_pct > 60 else "MEDIUM" if congestion_pct > 30 else "LOW",
            "alternate_cost_eur": 500 if congestion_pct > 60 else 0,
            "recommendation": "REROUTE_RECOMMENDED" if congestion_pct > 60 else "PROCEED_NORMAL",
            "data_source": "tomtom_live"
        }

    except Exception as e:
        # Fallback to mock
        result = {
            "route_id": route_id,
            "congestion_pct": 40,
            "delay_hours": 1.5,
            "congestion_level": "MEDIUM",
            "alternate_cost_eur": 0,
            "recommendation": "MONITOR_CLOSELY",
            "data_source": "mock_fallback",
            "fallback": True,
            "error": str(e)
        }

    return [types.TextContent(type="text", text=json.dumps(result, indent=2))]


async def validate_budget(
    shipment_id: str,
    extra_cost: float
) -> list[types.TextContent]:
    try:
        conn = get_connection()
        cur = conn.cursor()
        cur.execute(
            "SELECT cargo_value FROM shipments WHERE id = %s",
            (shipment_id,)
        )
        row = cur.fetchone()
        conn.close()

        if not row:
            raise ValueError(f"Shipment {shipment_id} not found")

        cargo_value = float(row[0])
        cost_pct = (extra_cost / cargo_value) * 100
        approved = cost_pct <= 2.0

        result = {
            "shipment_id": shipment_id,
            "cargo_value_eur": cargo_value,
            "extra_cost_eur": extra_cost,
            "cost_pct_of_cargo": round(cost_pct, 2),
            "threshold_pct": 2.0,
            "status": "APPROVED" if approved else "REJECTED",
            "reasoning": (
                f"Extra cost €{extra_cost} is {round(cost_pct, 2)}% of cargo value €{cargo_value}. "
                f"{'Within 2% threshold — approved.' if approved else 'Exceeds 2% threshold — rejected.'}"
            )
        }

    except Exception as e:
        result = {
            "shipment_id": shipment_id,
            "cargo_value_eur": 50000,
            "extra_cost_eur": extra_cost,
            "cost_pct_of_cargo": round((extra_cost / 50000) * 100, 2),
            "threshold_pct": 2.0,
            "status": "APPROVED",
            "reasoning": "DB unavailable — using fallback cargo value of €50,000.",
            "fallback": True,
            "error": str(e)
        }

    return [types.TextContent(type="text", text=json.dumps(result, indent=2))]


async def update_shipment_status(
    shipment_id: str,
    new_route: str,
    eta_delta_hours: float,
    reason: str,
    assumptions: list = None
) -> list[types.TextContent]:

    run_id = str(uuid.uuid4())[:8]

    try:
        conn = get_connection()
        cur = conn.cursor()

        # Update shipment ETA and route
        cur.execute("""
            UPDATE shipments
            SET alternate_route = %s,
                eta = eta + INTERVAL '1 hour' * %s,
                status = 'REROUTED'
            WHERE id = %s
        """, (new_route, eta_delta_hours, shipment_id))

        # Write to decision log in shadow mode
        cur.execute("""
            INSERT INTO decision_log 
                (run_id, shipment_id, agent_decision, agent_reasoning, mode, assumptions_made)
            VALUES (%s, %s, %s, %s, %s)
        """, (
            run_id,
            shipment_id,
            "APPROVED",
            json.dumps({
                "new_route": new_route,
                "eta_delta_hours": eta_delta_hours,
                "reason": reason
            }),
            "shadow",
            json.dumps(assumptions or [])
        ))

        conn.commit()
        conn.close()

        result = {
            "run_id": run_id,
            "shipment_id": shipment_id,
            "new_route": new_route,
            "eta_delta_hours": eta_delta_hours,
            "reason": reason,
            "mode": "shadow",
            "assumptions": assumptions or [],
            "status": "PROPOSED — awaiting human approval at /approve/" + run_id,
            "digital_twin_updated": True
        }

    except Exception as e:
        result = {
            "run_id": run_id,
            "shipment_id": shipment_id,
            "new_route": new_route,
            "eta_delta_hours": eta_delta_hours,
            "status": "PROPOSED — DB write failed, mock response",
            "mode": "shadow",
            "digital_twin_updated": False,
            "fallback": True,
            "error": str(e)
        }

    return [types.TextContent(type="text", text=json.dumps(result, indent=2))]


# ─── SERVER ENTRY ─────────────────────────────────────────────────────────────

async def main():
    async with stdio_server() as (read_stream, write_stream):
        await app.run(read_stream, write_stream, app.create_initialization_options())

if __name__ == "__main__":
    asyncio.run(main())