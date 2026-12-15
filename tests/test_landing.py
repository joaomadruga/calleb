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
    assert client.get("/demo").status_code == 200
    assert client.get("/mcp/").status_code == 401
