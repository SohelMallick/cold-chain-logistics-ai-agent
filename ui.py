"""
Streamlit UI: "Supply Chain Dispatch Console" + "Security Audit Logs".
Run locally:   streamlit run ui.py
On Streamlit Community Cloud: main file = ui.py
"""
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(PROJECT_ROOT))

import src.sqlite_compat  # noqa: F401,E402  (must be first)

import hmac  # noqa: E402
import json  # noqa: E402
import uuid  # noqa: E402

import streamlit as st  # noqa: E402
from langchain_core.messages import HumanMessage  # noqa: E402

st.set_page_config(page_title="Supply Chain Dispatch Console", page_icon="🚚", layout="wide")

from src.config import LEGACY_DB_PATH, get_setting  # noqa: E402
from src.db import init_audit_db, read_audit, write_audit  # noqa: E402

if not LEGACY_DB_PATH.exists():
    st.error("data/legacy.db not found. Run `python scripts/ingest_legacy_data.py` and "
             "`python scripts/setup_db_security.py`, then commit data/legacy.db.")
    st.stop()


@st.cache_resource(show_spinner="Starting agent (first run downloads the embedding model, ~1 min)...")
def boot():
    """Runs once per server process (like the video's st.cache_resource for the embedding model)."""
    init_audit_db()
    from scripts.ingest_sop_chroma import run_ingestion
    from src.sop_store import get_sop_collection

    if get_sop_collection().count() == 0:          # fresh clone / cloud restart -> build SOP index
        run_ingestion()
    from src.orchestrator import GEMINI_MODEL, fde_agent, message_text

    return fde_agent, GEMINI_MODEL, message_text


fde_agent, GEMINI_MODEL, message_text = boot()

# ---- multi-user session + thread manager -------------------------------------
if "thread_id" not in st.session_state:
    st.session_state.thread_id = str(uuid.uuid4())
if "ui_messages" not in st.session_state:
    st.session_state.ui_messages = []
thread_id = st.session_state.thread_id
config = {"configurable": {"thread_id": thread_id}, "recursion_limit": 25}


def render_traces(traces):
    for t in traces:
        if t["type"] == "tool_input":
            st.markdown(f"🔧 **Intent recognised → calling `{t['tool']}`**")
            with st.expander("Tool arguments"):
                st.code(json.dumps(t["args"], indent=2, default=str), language="json")
        elif t["type"] == "tool_output":
            with st.expander(f"📄 Output from `{t['tool']}`"):
                st.code(t["content"])


# ---- sidebar ------------------------------------------------------------------
with st.sidebar:
    st.title("🚚 FDE Command Center")
    app_mode = st.radio("System mode", ["💬 Dispatch Console", "🔐 Security Audit Logs"])
    st.divider()
    st.caption("Session token")
    st.code(thread_id[:8])
    st.markdown(f"**Reasoning engine:** Gemini `{GEMINI_MODEL}`  \n**Data:** SQLite (read-only view)  \n"
                "**SOP search:** ChromaDB  \n**Weather:** Open-Meteo")
    if st.button("🆕 New conversation"):
        st.session_state.thread_id = str(uuid.uuid4())
        st.session_state.ui_messages = []
        st.rerun()

# ---- page 1: dispatch console ----------------------------------------------------
if app_mode == "💬 Dispatch Console":
    st.title("Cold-Chain Dispatch Console")
    st.caption("Ask about fleet telemetry, live corridor weather or company SOPs.")

    for entry in st.session_state.ui_messages:
        with st.chat_message(entry["role"], avatar="🧑‍💼" if entry["role"] == "user" else "🤖"):
            render_traces(entry.get("traces", []))
            st.markdown(entry["content"])

    user_input = st.chat_input("e.g. How many High Risk records have delay probability above 0.65?")
    if user_input:
        st.session_state.ui_messages.append({"role": "user", "content": user_input})
        with st.chat_message("user", avatar="🧑‍💼"):
            st.markdown(user_input)
        write_audit(thread_id, "user", None, user_input)

        traces, final_response = [], ""
        with st.chat_message("assistant", avatar="🤖"):
            status = st.status("Reasoning...", expanded=True)
            try:
                for event in fde_agent.stream(
                    {"messages": [HumanMessage(content=user_input)]}, config, stream_mode="updates"
                ):
                    for node_name, node_state in event.items():
                        if not node_state:
                            continue
                        msgs = node_state.get("messages", [])
                        if node_name == "reasoner":
                            latest = msgs[-1]
                            if getattr(latest, "tool_calls", None):
                                for tc in latest.tool_calls:
                                    traces.append({"type": "tool_input", "tool": tc["name"], "args": tc["args"]})
                                    status.write(f"🔧 Calling `{tc['name']}`")
                                    write_audit(thread_id, "reasoner", tc["name"], json.dumps(tc["args"], default=str))
                            else:
                                final_response = message_text(latest)
                                write_audit(thread_id, "reasoner", "final_answer", final_response)
                        elif node_name == "tools":
                            for m in msgs:
                                content = message_text(m)
                                tool_name = getattr(m, "name", "tool")
                                traces.append({"type": "tool_output", "tool": tool_name, "content": content})
                                status.write(f"📄 `{tool_name}` returned {len(content)} characters")
                                write_audit(thread_id, "tools", tool_name, content)
                status.update(label="Reasoning complete", state="complete", expanded=False)
            except Exception as exc:
                status.update(label="Error", state="error")
                final_response = f"⚠️ The agent hit an error: `{exc}`"
                write_audit(thread_id, "error", None, str(exc))
            render_traces(traces)
            st.markdown(final_response or "_No answer returned._")
        st.session_state.ui_messages.append({"role": "assistant", "content": final_response, "traces": traces})

# ---- page 2: security audit logs -------------------------------------------------
else:
    st.title("🔐 Security Audit Logs")
    st.caption("Immutable record of every prompt, tool call, tool output and final answer (UPDATE/DELETE blocked).")
    if not st.session_state.get("audit_unlocked"):
        with st.form("audit_login"):
            col1, col2 = st.columns(2)
            username = col1.text_input("Admin username")
            password = col2.text_input("Admin password", type="password")
            submitted = st.form_submit_button("Unlock audit logs")
        if submitted:
            expected_user = get_setting("ADMIN_USER", "admin")
            expected_pw = get_setting("ADMIN_PASSWORD")
            if expected_pw and hmac.compare_digest(username, expected_user) and hmac.compare_digest(password, expected_pw):
                st.session_state.audit_unlocked = True
                st.rerun()
            else:
                st.error("Invalid admin credentials.")
    else:
        only_mine = st.toggle("Only this session", value=False)
        df = read_audit(limit=500, session_id=thread_id if only_mine else None)
        st.metric("Rows shown", len(df))
        st.dataframe(df, hide_index=True)
        st.download_button("Download CSV", df.to_csv(index=False), "agent_audit_log.csv", "text/csv")
        if st.button("🔒 Lock"):
            st.session_state.audit_unlocked = False
            st.rerun()
