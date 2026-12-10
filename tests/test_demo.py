import asyncio

from fastapi.testclient import TestClient

from src.agents.decision import Decision
from src.api.main import app
from src.core.config import settings
from src.services.demo_calls import demo_calls
from src.services.voice import voice_registry


def test_local_demo_page_and_goal(monkeypatch):
    monkeypatch.setattr(settings, "demo_enabled", True)
    monkeypatch.setattr(settings, "call_control_token", "test-token")
    monkeypatch.setattr(settings, "openai_api_key", "test-key")
    client = TestClient(app)
    headers = {"Authorization": "Bearer test-token"}
    page = client.get("/demo", headers=headers)
    assert page.status_code == 200
    assert 'id="goal"' in page.text
    call = client.post("/demo/calls", headers=headers, json={"goal": "Reach a representative for delivery help"})
    assert call.status_code == 200
    assert call.json()["goal"]["objective"] == "Reach a representative for delivery help"
    assert call.json()["mode"] == "menu"


def test_demo_handoff_passes_goal_and_history(monkeypatch):
    call = demo_calls.create("Reach a representative for delivery help")
    captured = {}

    async def fake_decide(goal, transcript, history):
        captured["decision_input"] = (goal, transcript, list(history))
        return Decision(action="voice", digits="", reason="A human representative answered")

    async def fake_activate(call_id, context, on_event=None):
        captured["handoff"] = context
        return "live_test"

    monkeypatch.setattr("src.services.demo_calls.decide", fake_decide)
    monkeypatch.setattr(voice_registry, "activate", fake_activate)
    decision = asyncio.run(demo_calls.turn(call, "Hello, this is the representative."))
    assert decision.action == "voice"
    assert call.mode == "voice"
    assert call.voice_session_id == "live_test"
    assert captured["handoff"].goal == call.goal
    assert captured["handoff"].latest_transcript == "Hello, this is the representative."
    assert "Hello, this is the representative." in captured["handoff"].menu_transcripts


def test_demo_audio_turn_uses_whisper_path(monkeypatch):
    monkeypatch.setattr(settings, "demo_enabled", True)
    monkeypatch.setattr(settings, "call_control_token", "test-token")
    call = demo_calls.create("Reach delivery support")

    async def fake_transcribe(audio, filename, content_type):
        assert audio == b"fake audio"
        return "For delivery support, press 1."

    async def fake_decide(goal, transcript, history):
        return Decision(action="digits", digits="1", reason="Delivery option")

    monkeypatch.setattr("src.api.demo.transcribe_audio", fake_transcribe)
    monkeypatch.setattr("src.services.demo_calls.decide", fake_decide)
    client = TestClient(app)
    response = client.post(
        f"/demo/calls/{call.id}/turn",
        headers={"Authorization": "Bearer test-token"},
        files={"audio": ("prompt.webm", b"fake audio", "audio/webm")},
    )
    assert response.status_code == 200
    assert response.json()["source"] == "whisper"
    assert response.json()["decision"]["digits"] == "1"
