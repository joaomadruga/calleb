import asyncio
import json
import struct

import httpx
import numpy as np
import pytest
from fastapi.testclient import TestClient

from src import providers
from src.agents.decision import Decision, decide
from src.agents.context import VoiceHandoffContext
from src.core.config import settings
from src.core.goal import Goal
from src.providers import local
from src.services import telephony, voice
from src.services.sip_calls import RtpEndpoint, SipCalls, parse_rtp

LOUD = np.full(160, 4000, dtype="<i2").tobytes()     # 20 ms at 8 kHz
QUIET = np.zeros(160, dtype="<i2").tobytes()


def mock_local_server(monkeypatch, handler):
    real = httpx.AsyncClient
    monkeypatch.setattr(local.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))


def test_local_decision_uses_schema_and_skips_reasoning(monkeypatch):
    monkeypatch.setattr(settings, "llm_provider", "local")
    seen = {}

    def handler(request):
        seen["body"] = json.loads(request.content)
        content = '<think>menu analysis</think>{"action": "digits", "digits": "2", "reason": "billing"}'
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    mock_local_server(monkeypatch, handler)
    decision = asyncio.run(decide(Goal(objective="Pay my bill", reach_human=False), "For billing, press 2.", []))
    assert decision == Decision(action="digits", digits="2", reason="billing")
    assert seen["body"]["response_format"]["type"] == "json_schema"
    assert seen["body"]["chat_template_kwargs"] == {"enable_thinking": False}


def test_invalid_model_output_falls_back_to_wait(monkeypatch):
    async def broken(messages, schema, name):
        return '{"action": "digits", "digits": "", "reason": "x"}'

    monkeypatch.setattr(providers, "complete_json", broken)
    decision = asyncio.run(decide(Goal(objective="Pay my bill", reach_human=False), "Hello", []))
    assert decision.action == "wait"


def test_local_stream_hides_reasoning(monkeypatch):
    chunks = ["<think>plan", " more</think>Bom", " dia."]
    body = "".join(f"data: {json.dumps({'choices': [{'delta': {'content': c}}]})}\n\n" for c in chunks) + "data: [DONE]\n\n"
    mock_local_server(monkeypatch, lambda request: httpx.Response(200, text=body))

    async def collect():
        return "".join([token async for token in local.stream_chat([{"role": "user", "content": "Oi"}])])

    assert asyncio.run(collect()) == "Bom dia."


def test_sentences_are_released_as_soon_as_complete():
    sentences, rest = voice.pop_sentences("Bom dia! Quero remarcar **a entrega** para")
    assert sentences == ["Bom dia!"]
    assert rest == "Quero remarcar **a entrega** para"
    sentences, rest = voice.pop_sentences(rest + " sexta.", force=True)
    assert sentences == ["Quero remarcar a entrega para sexta."]


def make_cascade(monkeypatch, reply="Olá. Quero remarcar a entrega."):
    monkeypatch.setattr(settings, "voice_end_silence_ms", 100)

    async def transcribe(audio, filename, content_type):
        return "Central de atendimento, bom dia."

    async def stream_chat(messages):
        for word in reply.split(" "):
            yield word + " "

    async def tts(text):
        return np.full(16000, 3000, dtype="<i2").tobytes(), 16000  # 1 s per sentence

    monkeypatch.setattr(providers, "transcribe", transcribe)
    monkeypatch.setattr(providers, "stream_chat", stream_chat)
    monkeypatch.setattr(voice, "providers_tts", tts)
    events = []
    context = VoiceHandoffContext(goal=Goal(objective="Reschedule my delivery"), latest_transcript="")
    return voice.CascadeVoiceSession(context, on_event=lambda role, text: events.append((role, text))), events


def test_cascade_session_answers_the_representative(monkeypatch):
    session, events = make_cascade(monkeypatch)

    async def run():
        await session.start()
        for frame in [LOUD] * 20 + [QUIET] * 10:
            await session.send_audio(frame, 8000)
        await asyncio.gather(*session.hearing)
        await session.reply
        frames = []
        async for pcm in session.audio(8000):
            frames.append(pcm)
            if len(frames) == 5:
                break
        return frames

    frames = asyncio.run(run())
    assert len(frames[0]) == 320
    assert events == [("representative", "Central de atendimento, bom dia."), ("agent", "Olá. Quero remarcar a entrega.")]
    assert session.history[-1] == {"role": "assistant", "content": "Olá. Quero remarcar a entrega."}


def test_cascade_session_stops_talking_on_barge_in(monkeypatch):
    session, _ = make_cascade(monkeypatch)

    async def run():
        await session.start()
        for frame in [LOUD] * 20 + [QUIET] * 10:
            await session.send_audio(frame, 8000)
        await asyncio.gather(*session.hearing)
        await session.reply
        queued = session.output.qsize()
        for frame in [QUIET] * 16 + [LOUD] * 15:  # echo calibration, then 300 ms of the representative talking over the agent
            await session.send_audio(frame, 8000)
        return queued, session.output.qsize()

    queued, after = asyncio.run(run())
    assert queued > 50
    assert after == 0


def test_rtp_packets_roundtrip():
    endpoint = RtpEndpoint(lambda pcm: None)
    packet = endpoint.packet(b"\xff" * 160)
    assert parse_rtp(packet) == b"\xff" * 160
    assert parse_rtp(b"\x00" * 20) is None
    second = endpoint.packet(b"\xff" * 160)
    assert struct.unpack("!H", second[2:4])[0] == (struct.unpack("!H", packet[2:4])[0] + 1) & 0xFFFF
    endpoint.send_pcm(np.zeros(400, dtype="<i2").tobytes())
    assert endpoint.queue.qsize() == 2 and len(endpoint.pending) == 80


class FakeAri:
    def __init__(self):
        self.requests = []

    async def request(self, method, path, **params):
        self.requests.append((method, path, params))
        return {}


def test_sip_call_rings_bridges_and_presses_keys(monkeypatch):
    monkeypatch.setattr(settings, "sip_media_ports", "29400-29410")
    calls = SipCalls()
    calls.ari = FakeAri()

    async def no_listener():
        return None

    async def fake_transcribe(audio, filename, content_type):
        return "Para falar com um atendente, digite 4."

    async def fake_decide(goal, transcript, history, *_):
        return Decision(action="digits", digits="4", reason="human")

    monkeypatch.setattr(calls, "ensure_listener", no_listener)
    monkeypatch.setattr("src.services.sip_calls.transcribe_audio", fake_transcribe)
    monkeypatch.setattr("src.services.sip_calls.decide", fake_decide)

    async def run():
        call = await calls.create("1001", "Reach a representative")
        originate = calls.ari.requests[-1]
        await calls.handle_event({"type": "StasisStart", "channel": {"id": call.phone_channel}})
        await calls.process_segment(call, LOUD * 50, call.epoch)
        await calls.handle_event({"type": "ChannelDestroyed", "channel": {"id": call.phone_channel}})
        return call, originate

    call, originate = asyncio.run(run())
    assert originate[1] == "/channels" and originate[2]["endpoint"] == "PJSIP/1001"
    assert ("POST", f"/bridges/{call.id}/addChannel", {"channel": call.phone_channel}) in calls.ari.requests
    assert ("POST", f"/channels/{call.phone_channel}/dtmf", {"dtmf": "4", "between": 120, "duration": 160}) in calls.ari.requests
    assert call.decisions == ["digits: 4"]
    assert call.status == "ended" and call.rtp is None and not calls.used_ports


def test_rest_calls_follow_the_telephony_provider(monkeypatch):
    monkeypatch.setattr(settings, "call_control_token", "test-token")
    headers = {"Authorization": "Bearer test-token"}
    client = TestClient(app_module().app)
    monkeypatch.setattr(settings, "telephony_provider", "twilio")
    rejected = client.post("/calls", headers=headers, json={"destination": "1001", "goal": "Reach a representative"})
    assert rejected.status_code == 422
    monkeypatch.setattr(settings, "telephony_provider", "sip")
    monkeypatch.setattr(settings, "ari_password", "")
    missing = client.post("/calls", headers=headers, json={"destination": "1001", "goal": "Reach a representative"})
    assert missing.status_code == 503 and "ARI_PASSWORD" in missing.json()["detail"]


def app_module():
    from src.api import main
    return main


def test_cascade_keeps_speech_said_while_a_reply_is_pending(monkeypatch):
    session, _ = make_cascade(monkeypatch)
    heard = iter(["Bom dia.", "Qual é o número do pedido?"])

    async def transcribe(audio, filename, content_type):
        await asyncio.sleep(0.01)
        return next(heard)

    monkeypatch.setattr(providers, "transcribe", transcribe)

    async def run():
        await session.start()
        for _ in range(2):  # two utterances separated by a short pause
            for frame in [LOUD] * 20 + [QUIET] * 6:
                await session.send_audio(frame, 8000)
        while session.hearing:
            await asyncio.gather(*session.hearing)
        await session.reply

    asyncio.run(run())
    users = [m["content"] for m in session.history if m["role"] == "user"]
    assert users == ["Bom dia.", "Qual é o número do pedido?"]


def test_cascade_answers_the_greeting_that_triggered_the_handoff(monkeypatch):
    session, events = make_cascade(monkeypatch)
    session.context = VoiceHandoffContext(goal=Goal(objective="Reschedule my delivery"),
                                          latest_transcript="Central de atendimento, bom dia.")

    async def run():
        await session.start()
        await session.reply

    asyncio.run(run())
    assert events[0] == ("representative", "Central de atendimento, bom dia.")
    assert events[1][0] == "agent"
    assert session.output.qsize() > 0


def test_sip_reply_is_prepared_while_the_decision_runs(monkeypatch):
    monkeypatch.setattr(settings, "sip_media_ports", "29420-29430")
    monkeypatch.setattr(settings, "voice_provider", "local")
    session, _ = make_cascade(monkeypatch)  # installs fake STT, LLM and TTS
    calls = SipCalls()
    calls.ari = FakeAri()
    order = []

    async def no_listener():
        return None

    async def fake_transcribe(audio, filename, content_type):
        return "Boa tarde, Lucas falando. Em que posso ser útil?"

    async def fake_decide(goal, transcript, history, *_):
        order.append("decide")
        await asyncio.sleep(0.05)
        return Decision(action="voice", digits="", reason="human")

    monkeypatch.setattr(calls, "ensure_listener", no_listener)
    monkeypatch.setattr("src.services.sip_calls.transcribe_audio", fake_transcribe)
    monkeypatch.setattr("src.services.sip_calls.decide", fake_decide)

    async def run():
        call = await calls.create("1001", "Reschedule my delivery")
        await calls.handle_event({"type": "StasisStart", "channel": {"id": call.phone_channel}})
        await calls.process_segment(call, LOUD * 50, call.epoch)
        prepared = voice.voice_registry.sessions[call.id]
        await prepared.reply
        queued = prepared.output.qsize()
        await calls.hangup(call)
        return call, queued

    call, queued = asyncio.run(run())
    assert call.mode == "ended" and queued > 0
    assert call.conversation[0].startswith("calleb: Atendente humano")
    assert call.conversation[1] == "representative: Boa tarde, Lucas falando. Em que posso ser útil?"
    assert call.conversation[2].startswith("agent: ")


def test_new_menu_speech_replaces_a_pending_decision(monkeypatch):
    monkeypatch.setattr(settings, "sip_media_ports", "29440-29450")
    monkeypatch.setattr(settings, "voice_provider", "openai")
    calls = SipCalls()
    calls.ari = FakeAri()
    heard = iter(["Central de atendimento, bom dia.", "Em que posso ajudar?"])
    decided = []

    async def no_listener():
        return None

    async def fake_transcribe(audio, filename, content_type):
        return next(heard)

    async def fake_decide(goal, transcript, history, *_):
        decided.append(transcript)
        await asyncio.sleep(0.05)
        return Decision(action="wait", reason="listening")

    monkeypatch.setattr(calls, "ensure_listener", no_listener)
    monkeypatch.setattr("src.services.sip_calls.transcribe_audio", fake_transcribe)
    monkeypatch.setattr("src.services.sip_calls.decide", fake_decide)

    async def run():
        call = await calls.create("1001", "Reschedule my delivery")
        await calls.handle_event({"type": "StasisStart", "channel": {"id": call.phone_channel}})
        first = asyncio.create_task(calls.process_segment(call, LOUD, call.epoch))
        await asyncio.sleep(0.01)  # first decision is in progress
        await calls.process_segment(call, LOUD, call.epoch)
        await first
        await calls.hangup(call)
        return call

    call = asyncio.run(run())
    assert decided[-1] == "Central de atendimento, bom dia. Em que posso ajudar?"
    assert call.transcripts == ["Central de atendimento, bom dia. Em que posso ajudar?"]
    assert call.decisions == ["wait: listening"]


def test_echo_is_ignored_and_stock_phrases_are_dropped(monkeypatch):
    session, _ = make_cascade(monkeypatch)
    echo = np.full(160, 900, dtype="<i2").tobytes()  # agent's own voice coming back quieter

    async def run():
        await session.start()
        session.output.put_nowait(QUIET * 2)  # agent is speaking
        for _ in range(60):
            await session.send_audio(echo, 8000)
        return len(session.segmenter.frames), session.output.qsize()

    buffered, queued = asyncio.run(run())
    assert buffered == 0 and queued == 1
    assert voice.is_hallucination("Obrigado.", echo * 20)
    assert not voice.is_hallucination("Obrigado.", LOUD * 20)
    assert voice.speakable("O pedido é 48213.") == "O pedido é 4, 8, 2, 1, 3."


async def drain(session):
    async for _ in session.audio(8000):
        pass


def test_end_marker_is_not_spoken_and_hangs_up(monkeypatch):
    session, events = make_cascade(monkeypatch, reply="Perfeito, obrigado. Tchau! [END]")
    monkeypatch.setattr(settings, "voice_echo_tail_ms", 0)

    async def short_tts(text):
        return np.zeros(320, dtype="<i2").tobytes(), 16000  # 20 ms, so the test plays out fast

    monkeypatch.setattr(voice, "providers_tts", short_tts)
    ended = []

    async def on_end():
        ended.append(True)

    async def run():
        session.on_end = on_end
        session.context = VoiceHandoffContext(goal=Goal(objective="Reschedule my delivery"), latest_transcript="Remarcado.")
        await session.start()
        player = asyncio.create_task(drain(session))  # play the goodbye so the hang-up can follow
        await session.reply
        player.cancel()

    asyncio.run(run())
    assert events[-1] == ("agent", "Perfeito, obrigado. Tchau!")
    assert ended == [True]
