import pytest

from src.services import ivr_maps


@pytest.fixture(autouse=True)
def temporary_ivr_maps(monkeypatch, tmp_path):
    """Keep tests from writing learned routes and transcripts to the real folder."""
    monkeypatch.setattr(ivr_maps, "ivr_maps", ivr_maps.IvrMaps(tmp_path / "ivr_maps"))
