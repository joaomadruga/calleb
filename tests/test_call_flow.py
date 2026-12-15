import xml.etree.ElementTree as ET

import numpy as np
import pytest
from twilio.request_validator import RequestValidator

from src.agents.decision import Decision, apply_navigation_policy, human_shortcut
from src.core.goal import Goal
from src.core.config import settings
from src.services.audio import SpeechSegmenter, mulaw_to_pcm, pcm_to_mulaw, pcm8_to_pcm24, pcm24_to_pcm8
from src.services.twilio_calls import twilio_calls


def test_structured_decision_rejects_invalid_digit_action():
    with pytest.raises(ValueError):
        Decision(action="digits", digits="", reason="menu")
    with pytest.raises(ValueError):
        Decision(action="voice", digits="1", reason="human agent")
    assert Decision(action="digits", digits="1", reason="menu").digits == "1"


def test_twiml_keeps_call_and_switches_stream(monkeypatch):
    monkeypatch.setattr(settings, "public_base_url", "https://example.com")
    menu = ET.fromstring(twilio_calls.menu_twiml("abc", "1"))
    assert menu.find("Play").attrib["digits"] == "1"
    assert menu.find("Start/Stream").attrib["url"] == "wss://example.com/twilio/menu/abc"
    voice = ET.fromstring(twilio_calls.voice_twiml("abc"))
    assert voice.find("Connect/Stream").attrib["url"] == "wss://example.com/twilio/voice/abc"


def test_audio_conversion_and_speech_segmentation():
    input_samples = np.full(160, 3000, dtype="<i2").tobytes()
    roundtrip = mulaw_to_pcm(pcm_to_mulaw(input_samples))
    assert abs(int(np.frombuffer(roundtrip, dtype="<i2")[0]) - 3000) < 300
    up_down = pcm24_to_pcm8(pcm8_to_pcm24(input_samples))
    assert abs(int(np.frombuffer(up_down, dtype="<i2")[80]) - 3000) < 300
    segmenter = SpeechSegmenter()
    for _ in range(20):
        assert segmenter.add(input_samples) is None
    silence = np.zeros(160, dtype="<i2").tobytes()
    result = None
    for _ in range(40):
        result = segmenter.add(silence)
        if result is not None:
            break
    assert result is not None


def test_twilio_stream_signature(monkeypatch):
    monkeypatch.setattr(settings, "twilio_auth_token", "test-secret")
    url = "wss://example.com/twilio/menu/abc"
    signature = RequestValidator("test-secret").compute_signature(url, {})
    assert twilio_calls.validate_stream(url, signature)
    assert not twilio_calls.validate_stream(url, "invalid")


def test_representative_shortcut_beats_product_category():
    goal = Goal(objective="Cancel my shampoo order at Mercado Livre")
    transcript = (
        "Para cancelar produtos de cabelo, digite 1. "
        "Para cancelar produtos médicos, digite 2. "
        "Para cancelar eletrônico, digite 3. "
        "Para falar com um atendente imediatamente, digite 4."
    )
    assert human_shortcut(transcript) == "4"
    model_choice = Decision(action="digits", digits="1", reason="Shampoo is a hair product")
    assert apply_navigation_policy(goal, transcript, model_choice).digits == "4"
    assert apply_navigation_policy(Goal(objective="Use self-service cancellation", reach_human=False), transcript, model_choice).digits == "1"


def test_keys_not_offered_in_the_latest_speech_are_not_pressed():
    goal = Goal(objective="Reschedule my delivery", reach_human=False)
    repeated = Decision(action="digits", digits="4", reason="menu")
    assert apply_navigation_policy(goal, "Central de atendimento, bom dia.", repeated).action == "wait"
    assert apply_navigation_policy(goal, "Para entregas, digite quatro.", repeated).digits == "4"
    assert apply_navigation_policy(goal, "Para entregas, digite 4.", repeated).digits == "4"


def test_keys_spoken_as_english_words_are_offered():
    from src.agents.decision import offered
    assert offered("2", "To change your delivery date, press two. To go back, press nine.")
    assert not offered("3", "To change your delivery date, press two.")
