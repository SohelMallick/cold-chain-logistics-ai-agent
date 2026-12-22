"""
Central settings.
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


# --- Telemetry database ---
LEGACY_DB_PATH = project_path(get_setting("SQLITE_DB_PATH", "data/legacy.db"))
RAW_TABLE = "TBL_SC_FLEET_HIST_RAW"     
AGENT_VIEW = "VW_ACTIVE_FLEET"          

# --- Immutable audit database ---
AUDIT_DB_PATH = project_path(get_setting("AUDIT_DB_PATH", "data/audit.db"))

# --- SOP vector store ---
CHROMA_DIR = project_path(get_setting("CHROMA_DIR", "data/chroma_db"))
POLICY_DIR = project_path(get_setting("POLICY_DIR", "data/policy"))
SOP_COLLECTION = get_setting("SOP_COLLECTION", "fde_sop_index_local")
