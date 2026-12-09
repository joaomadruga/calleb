from fastapi.testclient import TestClient

from src.api.main import app
from src.core.config import settings
from src.core.goal import Goal
from src.agents.context import VoiceHandoffContext
from src.agents.prompt import DECISION_PROMPT


META = {
    "io.modelcontextprotocol/protocolVersion": "2026-07-28",
    "io.modelcontextprotocol/clientInfo": {"name": "test", "version": "1"},
    "io.modelcontextprotocol/clientCapabilities": {},
}


def mcp_headers(method: str, token: str = "test-token") -> dict[str, str]:
    return {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
        "MCP-Protocol-Version": "2026-07-28",
        "Mcp-Method": method,
    }


def test_goal_is_a_core_model():
    goal = Goal(objective="Reach delivery support", context="Order 123", success_criteria="Speak to a person")
    assert "Order 123" in goal.for_prompt()
    assert Goal.from_value("Reach delivery support").objective == goal.objective
    handoff = VoiceHandoffContext(goal=goal, latest_transcript="Hello", menu_transcripts=["Press 1"], decisions=["digits: 1"])
    assert "Order 123" in handoff.instructions()
    assert "Speak to a person" in handoff.instructions()
    assert "reach a human representative" in goal.for_prompt()
    assert "direct option for a representative" in DECISION_PROMPT.format_messages(
        goal=goal.for_prompt(), history="", transcript="Press 4 for an agent"
    )[0].content


def test_mcp_auth_listing_and_structured_demo_goal(monkeypatch):
    monkeypatch.setattr(settings, "mcp_token", "test-token")
    monkeypatch.setattr(settings, "demo_enabled", True)
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {"_meta": META}}
    with TestClient(app, base_url="http://127.0.0.1") as client:
        denied = client.post("/mcp/", headers=mcp_headers("tools/list", "wrong"), json=body)
        assert denied.status_code == 401
        response = client.post("/mcp/", headers=mcp_headers("tools/list"), json=body)
        assert response.status_code == 200, response.text
        names = {tool["name"] for tool in response.json()["result"]["tools"]}
        assert {"start_call", "get_call", "hangup_call", "start_demo", "submit_menu_text"} <= names
        body = {
            "jsonrpc": "2.0", "id": 2, "method": "tools/call",
            "params": {
                "name": "start_demo",
                "arguments": {"goal": {"objective": "Reach a representative", "context": "Delivery issue"}},
                "_meta": META,
            },
        }
        headers = mcp_headers("tools/call") | {"Mcp-Name": "start_demo"}
        response = client.post("/mcp/", headers=headers, json=body)
    assert response.status_code == 200, response.text
    result = response.json()["result"]
    assert result["structuredContent"]["goal"]["objective"] == "Reach a representative"
