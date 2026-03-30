from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
import psycopg2.extras
import json
from db.connection import get_connection

app = FastAPI(title="Supply Chain Shadow Mode — Approval Gate")


# ─── HELPER ───────────────────────────────────────────────────────────────────

def get_all_pending() -> list:
    conn = get_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute("""
        SELECT 
            d.run_id,
            d.shipment_id,
            d.timestamp,
            d.agent_decision,
            d.agent_reasoning,
            d.mode,
            d.human_decision,
            d.agreement,
            d.assumptions_made,
            s.current_route,
            s.alternate_route,
            s.cargo_value,
            s.status as shipment_status
        FROM decision_log d
        LEFT JOIN shipments s ON s.id = d.shipment_id
        ORDER BY d.timestamp DESC
    """)
    rows = cur.fetchall()
    conn.close()
    return [dict(r) for r in rows]


# ─── API ENDPOINTS ────────────────────────────────────────────────────────────

@app.get("/pending-decisions")
def get_pending():
    """Returns all decisions awaiting human review."""
    rows = get_all_pending()
    pending = [r for r in rows if r["human_decision"] is None]
    return {
        "total_pending": len(pending),
        "decisions": pending
    }


@app.get("/decisions")
def get_all_decisions():
    """Returns full decision log with agreement stats."""
    rows = get_all_pending()  # returns all, not just pending

    total = len(rows)
    reviewed = [r for r in rows if r["human_decision"] is not None]
    agreed = [r for r in reviewed if r["agreement"] is True]

    agreement_rate = (
        round(len(agreed) / len(reviewed) * 100, 1)
        if reviewed else 0
    )

    return {
        "total_runs": total,
        "reviewed": len(reviewed),
        "agreed": len(agreed),
        "agreement_rate_pct": agreement_rate,
        "shadow_mode_complete": len(reviewed) >= 50,
        "decisions": rows
    }


@app.post("/approve/{run_id}")
def approve_decision(run_id: str):
    """Human approves the agent's proposed decision."""
    try:
        conn = get_connection()
        cur = conn.cursor()

        cur.execute(
            "SELECT run_id, agent_decision, human_decision FROM decision_log WHERE run_id = %s",
            (run_id,)
        )
        row = cur.fetchone()

        if not row:
            raise HTTPException(status_code=404, detail=f"Run ID {run_id} not found")
        if row[2] is not None:
            raise HTTPException(status_code=400, detail=f"Already reviewed — human decision: {row[2]}")

        cur.execute(
            "UPDATE decision_log SET human_decision = 'APPROVED' WHERE run_id = %s",
            (run_id,)
        )
        conn.commit()
        conn.close()

        return {
            "run_id": run_id,
            "human_decision": "APPROVED",
            "agent_decision": row[1],
            "agreement": row[1] == "APPROVED",
            "message": "Decision approved. Digital Twin write confirmed."
        }

    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/reject/{run_id}")
def reject_decision(run_id: str):
    """Human rejects the agent's proposed decision."""
    try:
        conn = get_connection()
        cur = conn.cursor()

        cur.execute(
            "SELECT run_id, agent_decision, human_decision FROM decision_log WHERE run_id = %s",
            (run_id,)
        )
        row = cur.fetchone()

        if not row:
            raise HTTPException(status_code=404, detail=f"Run ID {run_id} not found")
        if row[2] is not None:
            raise HTTPException(status_code=400, detail=f"Already reviewed — human decision: {row[2]}")

        cur.execute(
            "UPDATE decision_log SET human_decision = 'REJECTED' WHERE run_id = %s",
            (run_id,)
        )
        conn.commit()
        conn.close()

        return {
            "run_id": run_id,
            "human_decision": "REJECTED",
            "agent_decision": row[1],
            "agreement": row[1] == "REJECTED",
            "message": "Decision rejected. Agent recommendation overridden."
        }

    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# ─── DASHBOARD UI ─────────────────────────────────────────────────────────────

@app.get("/dashboard", response_class=HTMLResponse)
def dashboard():
    """Simple HTML dashboard to review and approve decisions."""
    rows = get_all_pending()
    total = len(rows)
    reviewed = [r for r in rows if r["human_decision"] is not None]
    agreed = [r for r in reviewed if r["agreement"] is True]
    agreement_rate = round(len(agreed) / len(reviewed) * 100, 1) if reviewed else 0
    pending = [r for r in rows if r["human_decision"] is None]

    rows_html = ""
    for r in rows:
        reasoning = r["agent_reasoning"] or {}
        if isinstance(reasoning, str):
            try:
                reasoning = json.loads(reasoning)
            except Exception:
                pass

        new_route = reasoning.get("new_route") or reasoning.get("alternate_route", "—")
        eta_delta = reasoning.get("eta_delta_hours", "—")
        reason_text = reasoning.get("reason", reasoning.get("reasoning", "—"))[:80]

        assumptions = r["assumptions_made"] or []
        if isinstance(assumptions, str):
            try:
                assumptions = json.loads(assumptions)
            except Exception:
                assumptions = []
        assumptions_text = ", ".join(assumptions) if assumptions else "None"

        agent_badge = (
            f'<span style="color:#16a34a;font-weight:bold">{r["agent_decision"]}</span>'
            if r["agent_decision"] == "APPROVED"
            else f'<span style="color:#dc2626;font-weight:bold">{r["agent_decision"]}</span>'
        )

        if r["human_decision"] is None:
            action_html = f"""
                <button onclick="decide('{r['run_id']}','approve')"
                    style="background:#16a34a;color:white;padding:4px 12px;border:none;border-radius:4px;cursor:pointer;margin-right:6px">
                    Approve
                </button>
                <button onclick="decide('{r['run_id']}','reject')"
                    style="background:#dc2626;color:white;padding:4px 12px;border:none;border-radius:4px;cursor:pointer">
                    Reject
                </button>
            """
        else:
            color = "#16a34a" if r["agreement"] else "#dc2626"
            match = "✓ Match" if r["agreement"] else "✗ Disagree"
            action_html = f"""
                <span style="color:#6b7280">{r['human_decision']}</span>
                &nbsp;<span style="color:{color};font-size:12px">{match}</span>
            """

        rows_html += f"""
        <tr style="border-bottom:1px solid #e5e7eb">
            <td style="padding:10px;font-family:monospace;font-size:12px">{r['run_id']}</td>
            <td style="padding:10px">{r['shipment_id']}</td>
            <td style="padding:10px;font-size:12px">{str(r['timestamp'])[:19]}</td>
            <td style="padding:10px">{agent_badge}</td>
            <td style="padding:10px;font-size:12px">{new_route}</td>
            <td style="padding:10px;font-size:12px">+{eta_delta}h</td>
            <td style="padding:10px;font-size:12px;max-width:200px">{reason_text}</td>
            <td style="padding:10px;font-size:11px;color:#9ca3af">{assumptions_text}</td>
            <td style="padding:10px">{action_html}</td>
        </tr>
        """

    return f"""
    <!DOCTYPE html>
    <html>
    <head>
        <title>Supply Chain Shadow Mode</title>
        <style>
            body {{ font-family: -apple-system, sans-serif; margin: 0; background: #f9fafb; }}
            .header {{ background: #1e3a5f; color: white; padding: 20px 32px; }}
            .header h1 {{ margin: 0; font-size: 20px; }}
            .header p {{ margin: 4px 0 0; opacity: 0.7; font-size: 13px; }}
            .stats {{ display: flex; gap: 16px; padding: 24px 32px; }}
            .stat {{ background: white; border-radius: 8px; padding: 16px 24px; 
                     box-shadow: 0 1px 3px rgba(0,0,0,0.1); min-width: 140px; }}
            .stat .value {{ font-size: 28px; font-weight: bold; color: #1e3a5f; }}
            .stat .label {{ font-size: 12px; color: #6b7280; margin-top: 4px; }}
            .progress-bar {{ margin: 0 32px 24px; background:#e5e7eb; 
                             border-radius:99px; height:8px; }}
            .progress-fill {{ background:#1e3a5f; height:8px; border-radius:99px; 
                              width:{min(len(reviewed)/50*100, 100):.0f}% }}
            .progress-label {{ font-size:12px; color:#6b7280; margin-bottom:6px; padding: 0 32px; }}
            table {{ width: calc(100% - 64px); margin: 0 32px; border-collapse: collapse;
                     background: white; border-radius: 8px; overflow: hidden;
                     box-shadow: 0 1px 3px rgba(0,0,0,0.1); }}
            th {{ background: #f3f4f6; padding: 10px; text-align: left; 
                  font-size: 11px; color: #6b7280; text-transform: uppercase; }}
        </style>
    </head>
    <body>
        <div class="header">
            <h1>🚚 Supply Chain Risk Orchestrator — Shadow Mode</h1>
            <p>Review and approve agent decisions. Target: 50 reviewed runs before going live.</p>
        </div>

        <div class="stats">
            <div class="stat">
                <div class="value">{total}</div>
                <div class="label">Total Runs</div>
            </div>
            <div class="stat">
                <div class="value">{len(pending)}</div>
                <div class="label">Pending Review</div>
            </div>
            <div class="stat">
                <div class="value">{len(reviewed)}</div>
                <div class="label">Reviewed</div>
            </div>
            <div class="stat">
                <div class="value">{agreement_rate}%</div>
                <div class="label">Agreement Rate</div>
            </div>
            <div class="stat">
                <div class="value">{50 - len(reviewed) if len(reviewed) < 50 else 0}</div>
                <div class="label">Runs Until Live</div>
            </div>
        </div>

        <div class="progress-label">Shadow Mode Progress: {len(reviewed)}/50 runs reviewed</div>
        <div class="progress-bar"><div class="progress-fill"></div></div>

        <table>
            <thead>
                <tr>
                    <th>Run ID</th>
                    <th>Shipment</th>
                    <th>Timestamp</th>
                    <th>Agent Decision</th>
                    <th>New Route</th>
                    <th>ETA Delta</th>
                    <th>Reason</th>
                    <th>Assumptions</th>
                    <th>Your Decision</th>
                </tr>
            </thead>
            <tbody>{rows_html}</tbody>
        </table>

        <script>
            async function decide(runId, action) {{
                const url = `/${{action}}/${{runId}}`;
                const res = await fetch(url, {{ method: 'POST' }});
                const data = await res.json();
                if (res.ok) {{
                    alert(`${{action.toUpperCase()}}: ${{data.message}}`);
                    location.reload();
                }} else {{
                    alert(`Error: ${{data.detail}}`);
                }}
            }}
        </script>
    </body>
    </html>
    """

@app.get("/")
async def root():
    return {"message": "Supply Chain Shadow Mode API is Online", "docs": "/docs"}