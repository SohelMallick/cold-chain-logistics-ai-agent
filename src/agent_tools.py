"""
Tools available to the agent:
  1. query_telemetry_db       -> read-only SQL over the approved telemetry view
  2. fetch_corridor_conditions -> current weather from Open-Meteo
  3. search_compliance_sop    -> semantic search over operational SOP documents

Run the local verification:  python src/agent_tools.py
"""
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

import src.sqlite_compat  # noqa: F401,E402  (must be first)

import requests  # noqa: E402
from langchain_core.tools import StructuredTool, tool  # noqa: E402

from src.config import AGENT_VIEW, get_setting  # noqa: E402
from src.db import describe_agent_view, guard_sql, run_agent_query  # noqa: E402
from src.sop_store import get_sop_collection  # noqa: E402

MAX_ROWS = 25
SOP_TOP_K = int(get_setting("SOP_TOP_K", "3"))


# ---------------------------------------------------------------------------
# Tool 1: telemetry database (text-to-SQL)
# ---------------------------------------------------------------------------
def _build_telemetry_description() -> str:
    try:
        cols = describe_agent_view()
        col_lines = []
        for c in cols:
            line = f"  - {c['name']} ({c['type']})"
            if c["values"]:
                line += f" allowed values: {c['values']}"
            col_lines.append(line)
        columns_text = "\n".join(col_lines)
    except Exception as exc:
        columns_text = f"  (could not read view: {exc}. Run scripts/setup_db_security.py)"
    return f"""Execute ONE read-only SQLite SELECT query against the view {AGENT_VIEW} and return the rows.
Use this for any question about fleet telemetry, shipments, temperatures, delays, risk, costs, dates or counts.
Rules:
  * Dialect is SQLite: use LIMIT (never TOP), strftime('%Y', Timestamp) for years, date()/datetime().
  * Only the view {AGENT_VIEW} exists for you. Raw tables, sqlite_master and PRAGMA are blocked.
  * Only SELECT / WITH ... SELECT. One statement per call. At most {MAX_ROWS} rows are returned,
    so aggregate (COUNT, AVG, MIN, MAX, GROUP BY) or ORDER BY ... LIMIT for large questions.
  * Timestamp is text 'YYYY-MM-DD HH:MM:SS' (hourly records). Data has NO shipment or truck IDs;
    Record_ID is just a row number.
  * Text values are case-sensitive; use the allowed values listed below.
Columns of {AGENT_VIEW}:
{columns_text}
Returns 'QUERY_OK' with pipe-separated rows, or 'SQL_ERROR' / 'SECURITY_BLOCK' with the reason (fix and retry)."""


def _query_telemetry_db(sql_query: str) -> str:
    clean_sql, block_reason = guard_sql(sql_query)
    if block_reason:
        return block_reason
    try:
        columns, rows, truncated = run_agent_query(clean_sql, max_rows=MAX_ROWS)
    except Exception as exc:
        return f"SQL_ERROR: {exc}. Rewrite the query (SQLite dialect, view {AGENT_VIEW} only) and try again."
    if not rows:
        return "QUERY_OK: 0 rows returned."
    lines = [" | ".join(columns)]
    lines += [" | ".join("" if v is None else str(v) for v in row) for row in rows]
    note = f"\n(Only the first {MAX_ROWS} rows are shown. Aggregate or filter for exact totals.)" if truncated else ""
    return "QUERY_OK:\n" + "\n".join(lines) + note


query_telemetry_db = StructuredTool.from_function(
    func=_query_telemetry_db,
    name="query_telemetry_db",
    description=_build_telemetry_description(),
)


# ---------------------------------------------------------------------------
# Tool 2: live corridor / weather conditions
# ---------------------------------------------------------------------------
@tool
def fetch_corridor_conditions(latitude: float, longitude: float) -> str:
    """Get LIVE outside weather at a GPS point using the free Open-Meteo API.
    Use it when the user asks about current weather, outside temperature, wind, rain or route conditions
    at a location, or to check whether outside conditions explain a temperature anomaly.
    Pass decimal degrees, e.g. latitude=34.05, longitude=-118.24 (values can come from the telemetry view)."""
    try:
        resp = requests.get(
            "https://api.open-meteo.com/v1/forecast",
            params={
                "latitude": latitude,
                "longitude": longitude,
                "current": "temperature_2m,relative_humidity_2m,precipitation,wind_speed_10m,weather_code",
                "timezone": "UTC",
            },
            timeout=10,
        )
        resp.raise_for_status()
        cur = resp.json().get("current", {})
    except Exception as exc:
        return f"WEATHER_UNAVAILABLE: {exc}. Tell the user live weather could not be retrieved. Do not guess."
    return (
        f"LIVE_WEATHER at ({latitude:.4f}, {longitude:.4f}) as of {cur.get('time')} UTC: "
        f"temperature {cur.get('temperature_2m')} C, humidity {cur.get('relative_humidity_2m')}%, "
        f"precipitation {cur.get('precipitation')} mm, wind {cur.get('wind_speed_10m')} km/h, "
        f"WMO weather code {cur.get('weather_code')}. Source: Open-Meteo.\n"
        f"Corridor risk (heuristic; wind > 10 km/h is treated as high disruption): "
        f"{'High Transit Disruption (index 8.5/10)' if (cur.get('wind_speed_10m') or 0) > 10 else 'Corridor Normal (index 2.5/10)'}"
    )


# ---------------------------------------------------------------------------
# Tool 3: compliance SOP retrieval (RAG)
# ---------------------------------------------------------------------------
@tool
def search_compliance_sop(query: str) -> str:
    """Search operational Standard Operating Procedures (SOPs) and return the most relevant clauses
    with their source file and section. Use it whenever the user asks what to do, how to respond, escalation
    tiers, temperature limits, breach protocol, diversion rules, or after finding an anomaly in the data.
    Always cite the returned source and section in the answer."""
    try:
        collection = get_sop_collection()
        total = collection.count()
        if total == 0:
            return "SOP_INDEX_EMPTY: run python scripts/ingest_sop_chroma.py"
        res = collection.query(query_texts=[query], n_results=min(SOP_TOP_K, total))
    except Exception as exc:
        return f"SOP_SEARCH_ERROR: {exc}"
    docs = res.get("documents", [[]])[0]
    metas = res.get("metadatas", [[]])[0]
    if not docs:
        return "No matching compliance clause found."
    blocks = []
    for i, (doc, meta) in enumerate(zip(docs, metas), start=1):
        meta = meta or {}
        section = " > ".join(meta[k] for k in ("h1", "h2", "h3") if meta.get(k))
        blocks.append(
            f"[{i}] source: {meta.get('source_file', 'unknown')} | format: {meta.get('format', 'raw')}"
            f" | section: {section or 'n/a'}\n{doc}"
        )
    return "COMPLIANCE SOP CONTEXT:\n\n" + "\n\n".join(blocks)


FDE_TOOLS = [query_telemetry_db, fetch_corridor_conditions, search_compliance_sop]


if __name__ == "__main__":
    print("TOOL 1 - telemetry DB")
    print(query_telemetry_db.invoke(
        {"sql_query": f"SELECT Latitude, Longitude, Current_Temperature_C, Timestamp FROM {AGENT_VIEW} "
                      "ORDER BY Timestamp DESC LIMIT 2"}))
    print("\nTOOL 1 - security check (should be blocked)")
    print(query_telemetry_db.invoke({"sql_query": f"DELETE FROM {AGENT_VIEW}"}))
    print("\nTOOL 2 - live corridor weather (Port of Long Beach)")
    print(fetch_corridor_conditions.invoke({"latitude": 33.77, "longitude": -118.19}))
    print("\nTOOL 3 - SOP retrieval")
    print(search_compliance_sop.invoke({"query": "What is the protocol if IoT temperature exceeds 4 C?"}))
