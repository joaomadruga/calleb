import pytest

from src.services import ivr_maps


@pytest.fixture(autouse=True)
def temporary_ivr_maps(monkeypatch, tmp_path):
    """Keep tests from writing learned routes and transcripts to the real folder."""
    monkeypatch.setattr(ivr_maps, "ivr_maps", ivr_maps.IvrMaps(tmp_path / "ivr_maps"))


@pytest.fixture(autouse=True)
def no_voice_prewarm(monkeypatch):
    """Tests never open a real OpenAI Realtime connection."""
    from src.services.voice import voice_registry
    monkeypatch.setattr(voice_registry, "prewarm", lambda *args, **kwargs: None)
