"""
LangGraph ReAct agent (the "brain").
Graph:  START -> reasoner --(tool call?)--> tools -> reasoner ... --(no tool call)--> END
LLM: Google Gemini free tier.

Run the terminal chat:  python src/orchestrator.py
"""
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

import src.sqlite_compat  # noqa: F401,E402  (must be first)

import uuid  # noqa: E402
from typing import Annotated, TypedDict  # noqa: E402

from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage  # noqa: E402
from langchain_google_genai import ChatGoogleGenerativeAI  # noqa: E402
from langgraph.checkpoint.memory import MemorySaver  # noqa: E402
from langgraph.graph import END, START, StateGraph  # noqa: E402
from langgraph.graph.message import add_messages  # noqa: E402
from langgraph.prebuilt import ToolNode, tools_condition  # noqa: E402

from src.agent_tools import FDE_TOOLS  # noqa: E402
from src.config import get_setting  # noqa: E402

GEMINI_MODEL = get_setting("GEMINI_MODEL", "gemini-3.5-flash-lite")
PROMPT_PATH = PROJECT_ROOT / "src" / "prompts" / "system_prompt.md"


# --- Stage 1: state ---------------------------------------------------------
class AgentState(TypedDict):
    messages: Annotated[list[BaseMessage], add_messages]   # append, never overwrite


# --- Stage 2: LLM + tools -----------------------------------------------------
def build_llm():
    api_key = get_setting("GOOGLE_API_KEY")
    if not api_key:
        raise ValueError("GOOGLE_API_KEY is missing. Add it to .env (local) or Streamlit Secrets (cloud).")
    return ChatGoogleGenerativeAI(model=GEMINI_MODEL, google_api_key=api_key, temperature=0, max_retries=3)


def load_system_prompt() -> str:
    if PROMPT_PATH.exists():
        return PROMPT_PATH.read_text(encoding="utf-8")
    return "You are a helpful logistics assistant."


SYSTEM_PROMPT = load_system_prompt()
llm_with_tools = build_llm().bind_tools(FDE_TOOLS)


def message_text(msg) -> str:
    """Gemini can return content as a string or as a list of blocks; always return plain text."""
    content = getattr(msg, "content", msg)
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and item.get("type", "text") == "text":
                parts.append(item.get("text", ""))
        return "".join(parts)
    return str(content)


# --- Stage 3: graph -----------------------------------------------------------
def reasoner(state: AgentState):
    # system prompt is prepended on every call (not stored in memory -> no duplicates across turns)
    response = llm_with_tools.invoke([SystemMessage(content=SYSTEM_PROMPT)] + state["messages"])
    return {"messages": [response]}


builder = StateGraph(AgentState)
builder.add_node("reasoner", reasoner)
builder.add_node("tools", ToolNode(FDE_TOOLS))
builder.add_edge(START, "reasoner")
builder.add_conditional_edges("reasoner", tools_condition)   # -> "tools" if tool calls, else END
builder.add_edge("tools", "reasoner")                         # ReAct loop
fde_agent = builder.compile(checkpointer=MemorySaver())       # per-thread conversation memory


# --- Stage 4: terminal chat loop (testing panel) ------------------------------
if __name__ == "__main__":
    print(f"FDE agent ready | LLM: Gemini ({GEMINI_MODEL}) | tools: {[t.name for t in FDE_TOOLS]}")
    config = {"configurable": {"thread_id": str(uuid.uuid4())}, "recursion_limit": 25}
    while True:
        user_input = input("\nDispatcher> ").strip()
        if user_input.lower() in {"exit", "quit"}:
            break
        if not user_input:
            continue
        for event in fde_agent.stream({"messages": [HumanMessage(content=user_input)]}, config, stream_mode="updates"):
            for node_name, node_state in event.items():
                if not node_state:
                    continue
                latest = node_state["messages"][-1]
                if node_name == "reasoner" and getattr(latest, "tool_calls", None):
                    for tc in latest.tool_calls:
                        print(f"  [reasoner] -> calling {tc['name']} {tc['args']}")
                elif node_name == "tools":
                    for m in node_state["messages"]:
                        print(f"  [tools] {m.name} returned {len(message_text(m))} chars")
                elif node_name == "reasoner":
                    print(f"\nAgent> {message_text(latest)}")
