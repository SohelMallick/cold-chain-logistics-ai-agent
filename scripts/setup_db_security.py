"""
Configure database access controls, the semantic view, and the audit log.

Creates:
  * view VW_ACTIVE_FLEET   -> clean, business-friendly column names over the cryptic legacy table
  * data/audit.db          -> immutable agent_audit_log table (UPDATE/DELETE blocked by triggers)

If ingest_legacy_data.py is rerun later, run setup_db_security.py again too, because it recreates the view.

"""
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

import src.sqlite_compat  # noqa: F401,E402  (must be first)

import sqlite3  # noqa: E402

from src.config import AGENT_VIEW, AUDIT_DB_PATH, LEGACY_DB_PATH, RAW_TABLE  # noqa: E402
from src.db import get_agent_connection, guard_sql, init_audit_db, write_audit  # noqa: E402

# legacy column  ->  clean name the AI agent sees (the "semantic layer")
VIEW_COLUMNS = [
    # --- Primary telemetry columns ---
    ("TS_UTC", "Timestamp"),
    ("V_LAT", "Latitude"),
    ("V_LON", "Longitude"),
    ("IOT_TEMP_VAL_C", "Current_Temperature_C"),
    ("CGO_COND_CD", "Cargo_Condition_Code"),
    ("RISK_CLS_TXT", "Risk_Classification"),
    ("DELAY_PROB_DEC", "Delay_Probability"),
    ("PRT_CNG_LVL", "Port_Congestion_Level"),
    ("RT_RSK_IDX", "Route_Risk_Index"),
    # --- extras ---
    ("REC_ID", "Record_ID"),
    ("ETA_VAR_HRS", "ETA_Variation_Hours"),
    ("TRF_CNG_LVL", "Traffic_Congestion_Level"),
    ("WX_SEV_IDX", "Weather_Condition_Severity"),
    ("FUEL_CNS_RT", "Fuel_Consumption_Rate"),
    ("WH_INV_LVL", "Warehouse_Inventory_Level"),
    ("LD_ULD_TM", "Loading_Unloading_Time"),
    ("HDL_EQP_AVL", "Handling_Equipment_Availability"),
    ("ORD_FUL_STS", "Order_Fulfillment_Status"),
    ("SHP_CST_AMT", "Shipping_Costs"),
    ("SUP_REL_SCR", "Supplier_Reliability_Score"),
    ("LEAD_TM_DAYS", "Lead_Time_Days"),
    ("HIST_DMD_QTY", "Historical_Demand"),
    ("CST_CLR_TM", "Customs_Clearance_Time"),
    ("DRV_BHV_SCR", "Driver_Behavior_Score"),
    ("FTG_MON_SCR", "Fatigue_Monitoring_Score"),
    ("DSR_LKH_SCR", "Disruption_Likelihood_Score"),
    ("DLV_TM_DEV", "Delivery_Time_Deviation"),
]


def create_view():
    con = sqlite3.connect(LEGACY_DB_PATH)          # admin connection
    try:
        present = {r[1] for r in con.execute(f"PRAGMA table_info({RAW_TABLE})")}
        if not present:
            raise RuntimeError(f"Table {RAW_TABLE} not found. Run scripts/ingest_legacy_data.py first.")
        pairs = [(legacy, clean) for legacy, clean in VIEW_COLUMNS if legacy in present]
        select_list = ",\n    ".join(f"CAST({legacy} AS REAL) AS {clean}" if legacy == "IOT_TEMP_VAL_C" else f"{legacy} AS {clean}"
                                  for legacy, clean in pairs)
        con.execute(f"DROP VIEW IF EXISTS {AGENT_VIEW}")
        con.execute(f"CREATE VIEW {AGENT_VIEW} AS\nSELECT\n    {select_list}\nFROM {RAW_TABLE}")
        con.commit()
        print(f"View {AGENT_VIEW} created with {len(pairs)} columns.")
    finally:
        con.close()


def run_security_tests():
    print("\nSecurity tests (agent connection):")
    tests = [
        ("SELECT from view", f"SELECT * FROM {AGENT_VIEW} LIMIT 2", True),
        ("SELECT from raw table", f"SELECT * FROM {RAW_TABLE} LIMIT 2", False),
        ("Read schema table", "SELECT name FROM sqlite_master", False),
        ("DELETE", f"DELETE FROM {RAW_TABLE}", False),
        ("DROP", f"DROP TABLE {RAW_TABLE}", False),
        ("PRAGMA", f"PRAGMA table_info({RAW_TABLE})", False),
    ]
    all_ok = True
    for label, sql, should_work in tests:
        con = get_agent_connection()
        try:
            con.execute(sql).fetchall()
            worked, detail = True, "executed"
        except Exception as exc:
            worked, detail = False, str(exc)
        finally:
            con.close()
        ok = worked == should_work
        all_ok &= ok
        print(f"  [{'PASS' if ok else 'FAIL'}] {label:<22} -> {detail}")

    _, err = guard_sql(f"SELECT 1; DROP TABLE {RAW_TABLE}")
    print(f"  [{'PASS' if err else 'FAIL'}] {'SQL guard (2 stmts)':<22} -> {err}")
    all_ok &= bool(err)

    init_audit_db()
    write_audit("setup", "setup_db_security", None, "audit log initialised")
    con = sqlite3.connect(AUDIT_DB_PATH)
    try:
        con.execute("DELETE FROM agent_audit_log")
        print("  [FAIL] audit log delete -> was allowed!")
        all_ok = False
    except Exception as exc:
        print(f"  [PASS] {'Audit log immutable':<22} -> {exc}")
    finally:
        con.close()
    print("\nALL SECURITY TESTS PASSED" if all_ok else "\nSOME TESTS FAILED - check the output above")


if __name__ == "__main__":
    create_view()
    run_security_tests()
