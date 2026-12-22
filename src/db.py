"""
Data-access layer for the telemetry database and immutable audit log.

"""
import src.sqlite_compat  # noqa: F401  (must be first)

import re
import sqlite3
import time

from src.config import AGENT_VIEW, AUDIT_DB_PATH, LEGACY_DB_PATH, RAW_TABLE

# ---------------------------------------------------------------------------
# 1) Least-privilege, read-only connection for the AI agent
# ---------------------------------------------------------------------------
_ALLOWED_ACTIONS = {
    sqlite3.SQLITE_SELECT,
    sqlite3.SQLITE_FUNCTION,
    getattr(sqlite3, "SQLITE_RECURSIVE", 33),  # WITH RECURSIVE
}


def _agent_authorizer(action, arg1, arg2, db_name, source):
    """SQLite calls this for every operation while a statement is compiled.

    source = name of the view that caused the access (None if the user's SQL touched it directly).
    """
    if action in _ALLOWED_ACTIONS:
        return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_READ:
        table = (arg1 or "").lower()                      # SQLite names are case-insensitive
        view = (source or "").lower()
        if table == AGENT_VIEW.lower():
            return sqlite3.SQLITE_OK                      # GRANT SELECT ON view
        if table == RAW_TABLE.lower() and view == AGENT_VIEW.lower():
            return sqlite3.SQLITE_OK                      # the view itself may read the raw table
        return sqlite3.SQLITE_DENY                        # DENY SELECT ON raw table / sqlite_master / others
    return sqlite3.SQLITE_DENY                            # DENY INSERT, UPDATE, DELETE, DROP, PRAGMA, ATTACH ...


def get_agent_connection(timeout_s: int = 10) -> sqlite3.Connection:
    """Open the telemetry database in read-only mode with access limited to the approved view."""
    if not LEGACY_DB_PATH.exists():
        raise FileNotFoundError(
            f"{LEGACY_DB_PATH} not found. Run: python scripts/ingest_legacy_data.py"
        )
    uri = LEGACY_DB_PATH.resolve().as_uri() + "?mode=ro"   # OS-level read-only open
    con = sqlite3.connect(uri, uri=True)
    con.execute("PRAGMA query_only = ON")                  # engine-level read-only
    con.set_authorizer(_agent_authorizer)                  # object-level permissions
    deadline = time.monotonic() + timeout_s                # kill runaway queries
    con.set_progress_handler(lambda: 1 if time.monotonic() > deadline else 0, 10_000)
    return con


# ---------------------------------------------------------------------------
# 2) Application-level SQL guard (second line of defence)
# ---------------------------------------------------------------------------
_FORBIDDEN = re.compile(
    r"\b(insert|update|delete|drop|alter|create|replace|attach|detach|pragma|vacuum|reindex|truncate|grant|revoke)\b",
    re.IGNORECASE,
)


def guard_sql(raw_sql: str):
    """Return (clean_sql, None) if allowed, else (None, 'SECURITY_BLOCK: ...')."""
    q = re.sub(r"--[^\n]*", " ", raw_sql or "")            # strip -- comments
    q = re.sub(r"/\*.*?\*/", " ", q, flags=re.S)           # strip /* */ comments
    q = q.strip().rstrip(";").strip()
    if not q:
        return None, "SECURITY_BLOCK: empty query."
    if ";" in q:
        return None, "SECURITY_BLOCK: only one statement per call is allowed."
    if not re.match(r"^(select|with)\b", q, re.IGNORECASE):
        return None, "SECURITY_BLOCK: only SELECT (or WITH ... SELECT) queries are authorized."
    bad = _FORBIDDEN.search(q)
    if bad:
        return None, f"SECURITY_BLOCK: forbidden keyword '{bad.group(0)}'."
    return q, None


def run_agent_query(sql: str, max_rows: int = 25):
    """Execute an already-guarded SELECT through the read-only connection."""
    con = get_agent_connection()
    try:
        cur = con.execute(sql)
        columns = [d[0] for d in cur.description] if cur.description else []
        rows = cur.fetchmany(max_rows + 1)
        truncated = len(rows) > max_rows
        return columns, rows[:max_rows], truncated
    finally:
        con.close()


def describe_agent_view(max_distinct: int = 12):
    """Column names of the view + allowed values of small text columns (used in the tool description)."""
    con = get_agent_connection()
    try:
        cur = con.execute(f"SELECT * FROM {AGENT_VIEW} LIMIT 1")
        columns = [d[0] for d in cur.description]
        info = []
        for col in columns:
            kind = con.execute(f"SELECT typeof({col}) FROM {AGENT_VIEW} WHERE {col} IS NOT NULL LIMIT 1").fetchone()
            kind = kind[0] if kind else "null"
            values = None
            if kind == "text" and col != "Timestamp":
                n = con.execute(f"SELECT COUNT(DISTINCT {col}) FROM {AGENT_VIEW}").fetchone()[0]
                if n <= max_distinct:
                    values = [r[0] for r in con.execute(f"SELECT DISTINCT {col} FROM {AGENT_VIEW} ORDER BY 1")]
            info.append({"name": col, "type": kind, "values": values})
        return info
    finally:
        con.close()


# ---------------------------------------------------------------------------
# 3) Immutable audit log
#    Kept in a separate file so the agent's read-only connection cannot access it.
# ---------------------------------------------------------------------------
AUDIT_DDL = """
CREATE TABLE IF NOT EXISTS agent_audit_log (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    logged_at_utc TEXT NOT NULL DEFAULT (datetime('now')),
    session_id    TEXT,
    node_name     TEXT,
    tool_name     TEXT,
    content       TEXT
);
CREATE TRIGGER IF NOT EXISTS trg_audit_no_update BEFORE UPDATE ON agent_audit_log
BEGIN SELECT RAISE(ABORT, 'agent_audit_log is immutable'); END;
CREATE TRIGGER IF NOT EXISTS trg_audit_no_delete BEFORE DELETE ON agent_audit_log
BEGIN SELECT RAISE(ABORT, 'agent_audit_log is immutable'); END;
"""


def init_audit_db():
    AUDIT_DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(AUDIT_DB_PATH)
    try:
        con.executescript(AUDIT_DDL)
        con.commit()
    finally:
        con.close()


def write_audit(session_id, node_name, tool_name, content):
    """Append one row. Never crashes the app if logging fails."""
    try:
        con = sqlite3.connect(AUDIT_DB_PATH)
        try:
            con.execute(
                "INSERT INTO agent_audit_log (session_id, node_name, tool_name, content) VALUES (?, ?, ?, ?)",
                (session_id, node_name, tool_name, str(content)[:20000]),
            )
            con.commit()
        finally:
            con.close()
    except Exception as exc:  # pragma: no cover
        print(f"[audit] write failed: {exc}")


def read_audit(limit: int = 500, session_id: str | None = None):
    import pandas as pd

    con = sqlite3.connect(AUDIT_DB_PATH)
    try:
        if session_id:
            return pd.read_sql_query(
                "SELECT * FROM agent_audit_log WHERE session_id = ? ORDER BY id DESC LIMIT ?",
                con, params=(session_id, limit),
            )
        return pd.read_sql_query("SELECT * FROM agent_audit_log ORDER BY id DESC LIMIT ?", con, params=(limit,))
    finally:
        con.close()
