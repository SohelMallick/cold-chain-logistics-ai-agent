import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

import src.sqlite_compat  

import sqlite3  

import pandas as pd 

from src.config import LEGACY_DB_PATH, RAW_TABLE, get_setting, project_path  

LEGACY_COLUMN_MAP = {
    # --- original columns
    "timestamp": "TS_UTC",
    "vehicle_gps_latitude": "V_LAT",
    "vehicle_gps_longitude": "V_LON",
    "iot_temperature": "IOT_TEMP_VAL_C",
    "cargo_condition_status": "CGO_COND_CD",
    "risk_classification": "RISK_CLS_TXT",
    "delay_probability": "DELAY_PROB_DEC",
    "port_congestion_level": "PRT_CNG_LVL",
    "route_risk_level": "RT_RSK_IDX",
    # --- additional columns
    "eta_variation_hours": "ETA_VAR_HRS",
    "traffic_congestion_level": "TRF_CNG_LVL",
    "weather_condition_severity": "WX_SEV_IDX",
    "fuel_consumption_rate": "FUEL_CNS_RT",
    "warehouse_inventory_level": "WH_INV_LVL",
    "loading_unloading_time": "LD_ULD_TM",
    "handling_equipment_availability": "HDL_EQP_AVL",
    "order_fulfillment_status": "ORD_FUL_STS",
    "shipping_costs": "SHP_CST_AMT",
    "supplier_reliability_score": "SUP_REL_SCR",
    "lead_time_days": "LEAD_TM_DAYS",
    "historical_demand": "HIST_DMD_QTY",
    "customs_clearance_time": "CST_CLR_TM",
    "driver_behavior_score": "DRV_BHV_SCR",
    "fatigue_monitoring_score": "FTG_MON_SCR",
    "disruption_likelihood_score": "DSR_LKH_SCR",
    "delivery_time_deviation": "DLV_TM_DEV",
}


def find_csv() -> Path:
    configured = get_setting("LEGACY_CSV_PATH")
    if configured:
        path = project_path(configured)
        if not path.exists():
            raise FileNotFoundError(f"LEGACY_CSV_PATH points to {path}, which does not exist.")
        return path
    default = PROJECT_ROOT / "data" / "raw" / "dynamic_supply_chain_logistics_dataset.csv"
    if default.exists():
        return default
    csvs = sorted((PROJECT_ROOT / "data" / "raw").glob("*.csv"))
    if not csvs:
        raise FileNotFoundError("No CSV found. Put the data inside data/raw/ first.")
    return csvs[0]


def main():
    csv_path = find_csv()
    print(f"Reading {csv_path.name} ...")
    df = pd.read_csv(csv_path)
    df.columns = [c.strip().lower().replace(" ", "_") for c in df.columns]

    unknown = [c for c in df.columns if c not in LEGACY_COLUMN_MAP]
    if unknown:
        print(f"WARNING: not in LEGACY_COLUMN_MAP, kept with original names: {unknown}")

    df_legacy = df.rename(columns=LEGACY_COLUMN_MAP)
    df_legacy.insert(0, "REC_ID", range(1, len(df_legacy) + 1))
    if "TS_UTC" in df_legacy.columns:
        df_legacy["TS_UTC"] = pd.to_datetime(df_legacy["TS_UTC"], errors="coerce").dt.strftime("%Y-%m-%d %H:%M:%S")
    df_legacy["SYS_INGEST_FLAG"] = "Y"

    LEGACY_DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(LEGACY_DB_PATH)
    try:
        df_legacy.to_sql(RAW_TABLE, con, if_exists="replace", index=False)   # no schema="dbo" in SQLite
        if "TS_UTC" in df_legacy.columns:
            con.execute(f"CREATE INDEX IF NOT EXISTS IX_{RAW_TABLE}_TS ON {RAW_TABLE}(TS_UTC)")
        con.commit()
        rows = con.execute(f"SELECT COUNT(*) FROM {RAW_TABLE}").fetchone()[0]
    finally:
        con.close()
    print(f"Legacy data ingestion completed: {rows:,} rows -> {LEGACY_DB_PATH.name} (table {RAW_TABLE})")


if __name__ == "__main__":
    main()
