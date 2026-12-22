"""
Central settings. Replaces the SQL_SERVER_* / PINECONE_* / DEEPSEEK_* settings.
Reads from .env locally, and from Streamlit "Secrets" when deployed on Streamlit Community Cloud.
"""
import os
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")


def get_setting(name: str, default=None):
    """Return a setting from environment/.env first, then Streamlit secrets, else default."""
    value = os.getenv(name)
    if value not in (None, ""):
        return value
    try:
        import streamlit as st

        if name in st.secrets:
            return str(st.secrets[name])
    except Exception:
        pass
    return default


def project_path(relative: str) -> Path:
    p = Path(relative)
    return p if p.is_absolute() else PROJECT_ROOT / p


# --- Legacy database (replaces MSSQL 2022 in Docker on EC2) ---
LEGACY_DB_PATH = project_path(get_setting("SQLITE_DB_PATH", "data/legacy.db"))
RAW_TABLE = "TBL_SC_FLEET_HIST_RAW"     # the client's raw legacy table (same name as the video's dbo.TBL_SC_FLEET_HIST_RAW)
AGENT_VIEW = "VW_ACTIVE_FLEET"          # the ONLY object the AI agent may read (like the video's FDE_VIEWS.VW_ACTIVE_FLEET)

# --- Immutable audit log (replaces fde_views.agent_audit_log) ---
AUDIT_DB_PATH = project_path(get_setting("AUDIT_DB_PATH", "data/audit.db"))

# --- SOP vector store (replaces Pinecone) ---
CHROMA_DIR = project_path(get_setting("CHROMA_DIR", "data/chroma_db"))
POLICY_DIR = project_path(get_setting("POLICY_DIR", "data/policy"))
SOP_COLLECTION = get_setting("SOP_COLLECTION", "fde_sop_index_local")
