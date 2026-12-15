from pathlib import Path

from fastapi.testclient import TestClient

from src.api.main import app
from src.core.config import settings


def test_landing_and_assets_share_the_api_origin(monkeypatch):
    monkeypatch.setattr(settings, "demo_enabled", True)
    monkeypatch.setattr(settings, "mcp_token", "test-token")
    client = TestClient(app)

    landing = client.get("/")
    assert landing.status_code == 200
    assert 'href="#call"' in landing.text
    assert client.get("/index.html").content == landing.content

    assert client.get("/assets/styles.css").headers["content-type"].startswith("text/css")
    assert client.get("/assets/call.css").headers["content-type"].startswith("text/css")
    assert client.get("/js/navigation.js").status_code == 200
    assert client.get("/assets/speech/clips.js").status_code == 200
    speech = Path(__file__).resolve().parents[1] / "landing" / "assets" / "speech"
    clip = next(speech.glob("*.mp3"))
    assert client.get(f"/assets/speech/{clip.name}").content == clip.read_bytes()

    assert client.get("/health").json() == {"status": "ok"}
    retired = client.get("/demo", follow_redirects=False)
    assert retired.status_code == 307 and retired.headers["location"] == "/#call"
    assert client.get("/mcp/").status_code == 401


def test_autotest_routes_need_the_control_token(monkeypatch):
    monkeypatch.setattr(settings, "call_control_token", "test-token")
    client = TestClient(app)
    assert client.post("/autotests").status_code in {401, 403}
    assert client.get("/autotests/missing", headers={"Authorization": "Bearer test-token"}).status_code == 404


def test_takeover_and_summary_routes_need_the_control_token(monkeypatch):
    monkeypatch.setattr(settings, "call_control_token", "test-token")
    client = TestClient(app)
    auth = {"Authorization": "Bearer test-token"}
    assert client.post("/summaries", json={"goal": "x", "lines": []}).status_code == 401
    assert client.post("/calls/missing/takeover").status_code == 401
    assert client.post("/calls/missing/takeover", headers=auth).status_code == 404
    assert client.post("/autotests/missing/takeover", headers=auth).status_code == 404


def test_autotest_runner_has_every_step():
    from src.services.autotest import Autotests
    for name in ("navigate_menu", "talk_to_representative", "check_escalation", "user_conversation", "take_over", "stop"):
        assert callable(getattr(Autotests, name)), name
