import json
from db.connection import get_connection

def run_ab_analysis():
    conn = get_connection()
    cur = conn.cursor()

    # ── Master stats ──────────────────────────────────────────────
    cur.execute("""
        SELECT
            COUNT(*)                                                       AS total_runs,
            COUNT(*) FILTER (WHERE human_decision IS NOT NULL)             AS total_reviewed,
            COUNT(*) FILTER (WHERE agreement = TRUE)                       AS agreed,
            COUNT(*) FILTER (WHERE agreement = FALSE)                      AS disagreed,
            COUNT(*) FILTER (WHERE human_decision IS NULL)                 AS pending_review,
            ROUND(
                COUNT(*) FILTER (WHERE agreement = TRUE) * 100.0 /
                NULLIF(COUNT(*) FILTER (WHERE human_decision IS NOT NULL), 0)
            , 1)                                                          AS agreement_rate_pct,
            COUNT(*) FILTER (WHERE agent_decision = 'APPROVED')           AS agent_approved,
            COUNT(*) FILTER (WHERE agent_decision = 'HOLD')               AS agent_held,
            COUNT(*) FILTER (WHERE human_decision = 'APPROVED')           AS human_approved,
            COUNT(*) FILTER (WHERE human_decision = 'REJECTED')           AS human_rejected,
            50 - COUNT(*) FILTER (WHERE human_decision IS NOT NULL)       AS runs_until_live
        FROM decision_log
        WHERE mode = 'shadow'
    """)
    row = cur.fetchone()
    cols = [d[0] for d in cur.description]
    stats = dict(zip(cols, row))

    # ── Disagreement detail — where agent and human diverged ─────
    cur.execute("""
        SELECT
            d.run_id,
            d.shipment_id,
            d.timestamp,
            d.agent_decision,
            d.human_decision,
            d.agent_reasoning,
            d.assumptions_made
        FROM decision_log d
        WHERE d.agreement = FALSE
        AND d.mode = 'shadow'
        ORDER BY d.timestamp DESC
    """)
    disagreements = []
    for r in cur.fetchall():
        reasoning = r[5] or {}
        if isinstance(reasoning, str):
            try:
                reasoning = json.loads(reasoning)
            except Exception:
                pass
        disagreements.append({
            "run_id": r[0],
            "shipment_id": r[1],
            "timestamp": str(r[2]),
            "agent_decision": r[3],
            "human_decision": r[4],
            "reason": reasoning.get("reason", reasoning.get("reasoning", "—")),
            "assumptions": r[6] or []
        })

    # ── Assumption frequency — how often did fallbacks fire ──────
    cur.execute("""
        SELECT assumptions_made
        FROM decision_log
        WHERE assumptions_made IS NOT NULL
        AND assumptions_made != '[]'
        AND mode = 'shadow'
    """)
    assumption_counts = {}
    for r in cur.fetchall():
        assumptions = r[0]
        if isinstance(assumptions, str):
            try:
                assumptions = json.loads(assumptions)
            except Exception:
                assumptions = []
        for a in assumptions:
            assumption_counts[a] = assumption_counts.get(a, 0) + 1

    conn.close()

    # ── Print report ──────────────────────────────────────────────
    print("\n" + "="*60)
    print("SUPPLY CHAIN ORCHESTRATOR — A/B ANALYSIS REPORT")
    print("="*60)

    print(f"\n{'SHADOW MODE PROGRESS':}")
    print(f"  Total runs          : {stats['total_runs']}")
    print(f"  Reviewed by human   : {stats['total_reviewed']}")
    print(f"  Pending review      : {stats['pending_review']}")
    print(f"  Runs until live     : {max(stats['runs_until_live'], 0)}")

    print(f"\n{'AGREEMENT RATE':}")
    rate = stats['agreement_rate_pct'] or 0
    bar = "█" * int(rate / 5) + "░" * (20 - int(rate / 5))
    print(f"  [{bar}] {rate}%")
    print(f"  Agreed              : {stats['agreed']}")
    print(f"  Disagreed           : {stats['disagreed']}")

    if rate >= 80:
        print(f"  ✅ Above 80% threshold — system ready for live mode")
    elif rate >= 60:
        print(f"  ⚠️  60-80% — review disagreements before going live")
    else:
        print(f"  ❌ Below 60% — agent logic needs tuning")

    print(f"\n{'DECISION BREAKDOWN':}")
    print(f"  Agent:  {stats['agent_approved']} APPROVED | {stats['agent_held']} HOLD")
    print(f"  Human:  {stats['human_approved']} APPROVED | {stats['human_rejected']} REJECTED")

    if disagreements:
        print(f"\n{'DISAGREEMENTS ({len(disagreements)} cases)':}")
        for d in disagreements:
            print(f"\n  Run: {d['run_id']} | Shipment: {d['shipment_id']}")
            print(f"  Agent said    : {d['agent_decision']}")
            print(f"  Human said    : {d['human_decision']}")
            print(f"  Reason        : {d['reason']}")
            if d['assumptions']:
                print(f"  Assumptions   : {', '.join(d['assumptions'])}")
    else:
        print(f"\n  No disagreements yet.")

    if assumption_counts:
        print(f"\n{'FALLBACK ASSUMPTIONS FIRED':}")
        for assumption, count in sorted(assumption_counts.items(), key=lambda x: -x[1]):
            print(f"  {count}x  {assumption}")
    else:
        print(f"\n  No fallback assumptions fired yet.")

    print("\n" + "="*60)

    return stats

if __name__ == "__main__":
    run_ab_analysis()