# Supply Chain Risk & Route Orchestrator

A multi-agent system for autonomous supply chain decision-making. When a disruption is detected (storm, traffic, port delay), four specialized AI agents negotiate a response — validating logistics, inventory, and financial impact — before writing a decision back to a live database and queuing it for human approval.

**Stack:** Python · PostgreSQL · Anthropic Claude API · MCP · FastAPI

---

## Problem

Supply chain disruptions are handled reactively. A human coordinator collects data from siloed systems, cross-checks inventory and budget manually, then contacts the driver. This takes 2–6 hours. The delay cascades upstream — a 4-hour shipment delay causes 2+ days of inventory overreaction (bullwhip effect).

Existing TMS tools (Samsara, project44, Transporeon) track shipments and send alerts. They tell you something is wrong. This system tells you what to do about it, validates the decision across three departments simultaneously, and executes with a human approval gate.

---

## Architecture

```
TRIGGER
└── Storm alert / manual input

MANAGER AGENT  (claude-sonnet — orchestrator)
├── Logistics Agent  (claude-haiku)
│     └── Tools: get_weather → Open-Meteo API
│     └── Tools: get_traffic → TomTom API / mock
│     └── Output: alternate route, ETA delta, extra cost
│
├── Inventory Agent  (claude-haiku)
│     └── Tool: check_inventory → PostgreSQL
│     └── Output: VIABLE / NOT_VIABLE, hours of stock coverage
│
└── Finance Agent  (claude-haiku)
      └── Tool: validate_budget → PostgreSQL
      └── Output: APPROVED / REJECTED, cost % of cargo value

DECISION GATE
├── All three APPROVED? → update_shipment_status() → PostgreSQL write
└── Any one fails?      → HOLD, reason logged

SHADOW MODE  (FastAPI)
├── Runs 1–50: every decision is PROPOSED, not committed
├── Human approves/rejects at /dashboard
└── agreement column auto-calculated in Postgres

A/B ANALYSIS
└── python ab_analysis.py → agreement rate, disagreements, fallback frequency
```

**Model cost strategy:** Haiku for sub-agents (narrow tasks), Sonnet only for the Manager (final reasoning). ~70% cost reduction vs using Sonnet throughout.

---

## Project Structure

```
supply-chain-orchestrator/
├── db/
│   ├── __init__.py
│   ├── connection.py           # PostgreSQL connection utility
│   └── schema.sql              # Table definitions + seed data
├── tools/
│   ├── __init__.py
│   └── mcp_server.py           # 5 MCP tools (weather, traffic, inventory, budget, write-back)
├── agents/
│   ├── __init__.py
│   ├── logistics_agent.py      # Calls get_weather + get_traffic
│   ├── inventory_agent.py      # Calls check_inventory
│   ├── finance_agent.py        # Calls validate_budget
│   └── manager_agent.py        # Orchestrates all three, writes decision
├── shadow_mode/
│   ├── __init__.py
│   └── api.py                  # FastAPI approval gate + dashboard UI
├── claude.md                   # Agent system prompt
├── run_scenario.py             # End-to-end test scenarios
├── ab_analysis.py              # A/B agreement rate analysis
├── test_mcp_direct.py          # MCP server tool tests
├── test_claude_with_tool.py    # Single agent + tool integration test
├── .env                        # API keys (not committed)
├── .gitignore
└── requirements.txt
```

---

## Database Schema (Digital Twin)

Four tables in PostgreSQL representing a live model of supply chain state:

```sql
shipments       -- active shipments, routes, ETAs, cargo value
inventory       -- warehouse stock levels, safety stock, consumption rate
routes          -- route waypoints, distances, regions
decision_log    -- every agent decision with reasoning, mode, human review
```

`decision_log` key columns:

| Column | Purpose |
|---|---|
| `agent_decision` | What the agent decided: APPROVED or HOLD |
| `human_decision` | What the human decided: APPROVED or REJECTED |
| `agreement` | Auto-calculated boolean — TRUE if both match |
| `mode` | `shadow` (human reviews) or `live` (autonomous) |
| `assumptions_made` | JSONB array — fallback logic that fired |

---

## MCP Tools

| Tool | Data Source | Purpose |
|---|---|---|
| `get_weather` | Open-Meteo API (free) | Disruption risk score for route waypoints |
| `get_traffic` | TomTom API / mock | Congestion level, delay hours, alternate cost |
| `check_inventory` | PostgreSQL | Stock coverage vs proposed delay |
| `validate_budget` | PostgreSQL | Extra cost vs 2% cargo value threshold |
| `update_shipment_status` | PostgreSQL | Writes reroute decision, triggers shadow gate |

All tools implement fallback logic. If an API is unavailable, worst-case seasonal averages are used and logged in `assumptions_made`.

---

## Setup

**Requirements:** Python 3.11+, PostgreSQL

```bash
git clone https://github.com/your-username/supply-chain-orchestrator
cd supply-chain-orchestrator
python -m venv .venv

# Windows
.venv\Scripts\activate
# macOS/Linux
source .venv/bin/activate

pip install -r requirements.txt
```

**Environment variables** — create `.env` in project root:
```
ANTHROPIC_API_KEY=sk-ant-your-key
PG_USER=postgres
PG_PASSWORD=your-password
TOMTOM_API_KEY=your-key          # optional, falls back to mock
```

**Database setup:**
```bash
psql -U postgres -c "CREATE DATABASE supply_chain_twin;"
psql -U postgres -d supply_chain_twin -f db/schema.sql
```

---

## Running the System

```bash
# 1. Test MCP tools directly
python test_mcp_direct.py

# 2. Test single agent + tool
python test_claude_with_tool.py

# 3. Run end-to-end scenarios
python run_scenario.py

# 4. Start Shadow Mode approval dashboard
uvicorn shadow_mode.api:app --reload --port 8000
# Open http://localhost:8000/dashboard

# 5. Run A/B analysis
python ab_analysis.py
```

---

## Shadow Mode

Every decision is `mode: shadow` for the first 50 runs. The agent proposes an action — the human approves or rejects at `/dashboard`. This builds an audit baseline before the system acts autonomously.

**Go-live threshold:** >80% agreement rate across 50 reviewed runs.

```
Agreement rate query (run in pgAdmin or psql):

SELECT
    ROUND(
        COUNT(*) FILTER (WHERE agreement = TRUE) * 100.0 /
        NULLIF(COUNT(*) FILTER (WHERE human_decision IS NOT NULL), 0)
    , 1) AS agreement_rate_pct
FROM decision_log WHERE mode = 'shadow';
```

---

## Example Decision Output

```json
{
  "decision": "APPROVED",
  "reasoning": "All three agents approved. Storm on ROUTE_A, reroute via ROUTE_B adds 4hrs and €500.",
  "logistics_summary": "ROUTE_B recommended, +4.0hrs, +€500",
  "inventory_summary": "460.8hrs stock coverage — delay viable",
  "finance_summary": "€500 = 1.0% of €50,000 cargo — within 2% threshold",
  "new_route": "ROUTE_B",
  "eta_delta_hours": 4.0,
  "extra_cost_eur": 500,
  "shadow_run_id": "bc19d0e1",
  "approval_endpoint": "/approve/bc19d0e1",
  "digital_twin_updated": true,
  "mode": "shadow"
}
```

---

## Extending to Sea & Air Freight

This system was designed with road freight as the POC domain. The agent architecture, tool pattern, and Shadow Mode framework apply directly to sea and air freight. What changes is the data source per tool and the decision parameters per domain.

### Sea Freight

**Replace / add these MCP tools:**

| Tool | API | What it provides |
|---|---|---|
| `get_port_congestion` | [Marine Traffic API](https://www.marinetraffic.com/en/p/api-services) | Vessel wait times, berth availability, port status |
| `get_vessel_position` | [AIS Hub](https://www.aishub.net/api) or Marine Traffic | Real-time vessel tracking, ETA at port |
| `get_weather_maritime` | [StormGlass API](https://stormglass.io) | Wave height, Beaufort scale, route safety score |
| `get_port_schedule` | [PortCDM / PORT-MIS](https://portcdm.eu) | Berth windows, pilot availability, tide data |
| `get_customs_status` | Customs broker API or mock | Clearance delays, documentation holds |

**Decision parameter changes:**

| Parameter | Road | Sea |
|---|---|---|
| Delay unit | Hours | Days |
| Cost threshold | 2% cargo value | Configurable — demurrage rates apply |
| Alternate route | Different road | Different port or carrier |
| Inventory buffer | Safety stock in hours | Safety stock in days + reorder lead time |
| Exception type | Storm, traffic | Port strike, vessel delay, customs hold |

**Additional agent needed:**

A **Port Agent** that checks berth availability at the alternate port before the Manager approves a diversion. Without this, you can reroute a vessel to a port with no berth window — a real and expensive mistake.

**Relevant data sources:**
- [BIMCO](https://www.bimco.org) — shipping market intelligence
- [Flexport API](https://developers.flexport.com) — ocean freight tracking (commercial)
- [SeaRates API](https://www.searates.com/services/tracking/) — container tracking

---

### Air Freight

**Replace / add these MCP tools:**

| Tool | API | What it provides |
|---|---|---|
| `get_flight_status` | [AviationStack](https://aviationstack.com) (free tier) or [FlightAware API](https://flightaware.com/commercial/aeroapi/) | Flight delays, cancellations, gate info |
| `get_airport_congestion` | [OAG API](https://www.oag.com/flight-data-sets) | Slot availability, runway capacity |
| `get_weather_aviation` | [Aviation Weather Center](https://aviationweather.gov/api/doc/) — NOAA, free | NOTAMs, SIGMETs, turbulence forecasts |
| `get_cargo_capacity` | Carrier API (e.g. Lufthansa Cargo, Emirates SkyCargo) | Available belly/freighter capacity on alternate flight |
| `get_customs_air` | Broker API or mock | AWB clearance status, import permits |

**Decision parameter changes:**

| Parameter | Road | Air |
|---|---|---|
| Delay unit | Hours | Hours, but costs 10–50x more per hour |
| Cost threshold | 2% cargo value | Lower threshold — air cargo margins are tighter |
| Alternate route | Different road | Next available flight, different carrier, different hub |
| Inventory buffer | Safety stock hours | Often zero — air freight is used precisely because stock is critical |
| Exception type | Storm, traffic | Flight cancellation, slot loss, customs hold, capacity |

**Critical difference from road and sea:** Air freight shipments often have zero inventory buffer at destination — that's why air was chosen over sea in the first place. The Inventory Agent threshold must be reconfigured: `NOT_VIABLE` if coverage is under 24hrs, not the road freight default.

**Additional agent needed:**

A **Capacity Agent** that checks whether an alternate flight has physical cargo space before approving a rebooking. Air cargo capacity is sold separately from passenger seats and fills fast during disruptions.

**Relevant data sources:**
- [IATA API](https://www.iata.org/en/services/statistics/air-transport-statistics/) — air cargo volume data
- [WebCargo](https://www.webcargo.co) — real-time air cargo capacity and rates
- [Cargo.one API](https://cargo.one) — air freight booking and tracking

---

## Known Limitations

- **Sequential agent execution.** Agents run one after another (~15s total). Parallelizing with `asyncio.gather()` cuts this to ~6s. Deferred post-POC.
- **Mock traffic data.** `get_traffic` returns hardcoded values unless TomTom API key is configured.
- **No concurrent shipment handling.** Two simultaneous triggers will race on the database. A job queue (Redis or pg-boss) is needed before production.
- **Digital Twin accuracy.** The DB is only as accurate as the seed data. Without ERP/TMS sync, inventory figures drift over time.
- **LLM non-determinism.** Same input can produce different decisions across runs. The decision log exists precisely because of this — never trust a single run.
- **No negotiation loops.** Agents don't communicate with each other — the Manager reads their outputs. True multi-agent negotiation requires LangGraph or AutoGen.

---

## Requirements

```
anthropic
mcp
fastapi
uvicorn
psycopg2-binary
httpx
python-dotenv
```

---

## License

MIT