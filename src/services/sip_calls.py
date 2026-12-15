"""Calls over SIP through Asterisk ARI: a Twilio-free path for local tests.

Asterisk rings a SIP extension (a softphone). The answered channel and an external
media channel share a mixing bridge, so the call's audio reaches Calleb as RTP
(8 kHz mu-law) on a local UDP port, and Calleb's speech goes back the same way.
Menu keys are real DTMF sent through ARI, without interrupting the audio.
"""

import asyncio
import json
import logging
import random
import re
from pathlib import Path
import struct
import time
from dataclasses import dataclass, field
from urllib.parse import quote, urlparse
from uuid import uuid4

import httpx
from websockets.asyncio.client import connect

from src.agents.context import VoiceHandoffContext
from src.agents.decision import decide, transcribe_audio
from src.services import ivr_maps, memory
from src.core.config import settings
from src.core.goal import Goal
from src.services.audio import SpeechSegmenter, mulaw_to_pcm, pcm_to_mulaw, wav8
from src.services.voice import CascadeVoiceSession, voice_registry

log = logging.getLogger(__name__)
KEYPAD = re.compile(r"\b(?:digite|tecle|aperte|pressione|disque|press|dial)\b", re.IGNORECASE)
EXTENSION = re.compile(r"^[0-9A-Za-z_.-]{1,40}$")
FRAME_BYTES = 160  # 20 ms of 8 kHz mu-law
ENDED = {"ended", "failed"}
MAX_RECORDING_BYTES = 8000 * 2 * 60 * 30  # 30 minutes per side


def parse_rtp(packet: bytes) -> bytes | None:
    """Return the payload of an RTP packet, or None if it is not RTP version 2."""
    if len(packet) < 12 or packet[0] >> 6 != 2:
        return None
    offset = 12 + 4 * (packet[0] & 0x0F)
    if packet[0] & 0x10:  # header extension
        if len(packet) < offset + 4:
            return None
        offset += 4 + 4 * struct.unpack("!H", packet[offset + 2:offset + 4])[0]
    end = len(packet)
    if packet[0] & 0x20:  # padding
        end -= packet[-1]
    return packet[offset:end] if offset <= end else None


class RtpEndpoint(asyncio.DatagramProtocol):
    """One UDP port per call. Replies go to wherever Asterisk sends from (symmetric RTP)."""

    def __init__(self, on_audio):
        self.on_audio = on_audio
        self.transport: asyncio.DatagramTransport | None = None
        self.remote: tuple[str, int] | None = None
        self.queue: asyncio.Queue[bytes] = asyncio.Queue()
        self.pending = bytearray()
        self.sequence = random.randint(0, 0xFFFF)
        self.timestamp = random.randint(0, 0xFFFFFFFF)
        self.ssrc = random.randint(0, 0xFFFFFFFF)
        self.sender: asyncio.Task | None = None
        self.port = 0

    def connection_made(self, transport):
        self.transport = transport
        self.port = transport.get_extra_info("sockname")[1]

    def datagram_received(self, data, addr):
        payload = parse_rtp(data)
        if payload is None:
            return
        self.remote = addr
        self.on_audio(mulaw_to_pcm(payload))

    def send_pcm(self, pcm: bytes) -> None:
        """Queue PCM16 8 kHz audio; it is paced out as 20 ms RTP packets."""
        self.pending.extend(pcm_to_mulaw(pcm))
        while len(self.pending) >= FRAME_BYTES:
            self.queue.put_nowait(bytes(self.pending[:FRAME_BYTES]))
            del self.pending[:FRAME_BYTES]

    def clear(self) -> None:
        self.pending.clear()
        while not self.queue.empty():
            self.queue.get_nowait()

    def packet(self, payload: bytes) -> bytes:
        header = struct.pack("!BBHII", 0x80, 0, self.sequence, self.timestamp, self.ssrc)
        self.sequence = (self.sequence + 1) & 0xFFFF
        self.timestamp = (self.timestamp + FRAME_BYTES) & 0xFFFFFFFF
        return header + payload

    async def pace(self) -> None:
        loop = asyncio.get_running_loop()
        next_at = loop.time()
        while True:
            payload = await self.queue.get()
            next_at = max(next_at, loop.time())
            await asyncio.sleep(max(0, next_at - loop.time()))
            if self.transport and self.remote:
                self.transport.sendto(self.packet(payload), self.remote)
            next_at += 0.02

    def close(self) -> None:
        if self.sender:
            self.sender.cancel()
        if self.transport:
            self.transport.close()


@dataclass
class SipCall:
    id: str
    destination: str
    goal: Goal
    status: str = "creating"
    mode: str = "menu"
    transcripts: list[str] = field(default_factory=list)
    decisions: list[str] = field(default_factory=list)
    conversation: list[str] = field(default_factory=list)
    voice_session_id: str | None = None
    voice_provider: str = ""
    route_hint: str = ""
    route_steps: list[tuple[str, str]] = field(default_factory=list)
    answered_at: float = 0.0
    human_at: float = 0.0
    route_recorded: bool = False
    listeners: set = field(default_factory=set)  # browser sessions of a person who took over, fed with phone audio
    heard_audio: bytearray = field(default_factory=bytearray)   # the line (menu, representative), PCM16 8 kHz
    spoken_audio: bytearray = field(default_factory=bytearray)  # Calleb, or you after a takeover, PCM16 8 kHz
    epoch: int = 0
    rtp: RtpEndpoint | None = None
    segmenter: SpeechSegmenter = field(default_factory=SpeechSegmenter)
    tasks: set = field(default_factory=set)
    unresolved: list[str] = field(default_factory=list)
    deciding: asyncio.Task | None = None
    acting: bool = False
    speech_ended_at: float = 0.0
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    def recordings(self) -> dict[str, bytes]:
        """WAV files saved with the call history: what the line said and what Calleb (or you) said."""
        files = {"line": bytes(self.heard_audio), "calleb": bytes(self.spoken_audio)}
        return {name: wav8(pcm) for name, pcm in files.items() if pcm}

    def keep(self, buffer: bytearray, pcm: bytes) -> None:
        if len(buffer) < MAX_RECORDING_BYTES:
            buffer.extend(pcm)

    @property
    def phone_channel(self) -> str:
        return f"{self.id}-phone"

    @property
    def media_channel(self) -> str:
        return f"{self.id}-media"

    @property
    def sid(self) -> str:
        return self.phone_channel


class Ari:
    def __init__(self):
        self.client: httpx.AsyncClient | None = None

    def http(self) -> httpx.AsyncClient:
        if self.client is None or self.client.is_closed:
            self.client = httpx.AsyncClient(base_url=f"{settings.ari_url.rstrip('/')}/ari",
                                            auth=(settings.ari_user, settings.ari_password), timeout=10)
        return self.client

    async def request(self, method: str, path: str, **params) -> dict:
        response = await self.http().request(method, path, params={k: v for k, v in params.items() if v is not None})
        if response.status_code >= 400:
            raise RuntimeError(f"ARI {method} {path} failed ({response.status_code}): {response.text[:200]}")
        return response.json() if response.content else {}

    def events_url(self) -> str:
        base = urlparse(settings.ari_url)
        scheme = "wss" if base.scheme == "https" else "ws"
        key = quote(f"{settings.ari_user}:{settings.ari_password}", safe=":")
        return f"{scheme}://{base.netloc}/ari/events?app={settings.ari_app}&api_key={key}"


class SipCalls:
    def __init__(self):
        self.calls: dict[str, SipCall] = {}
        self.ari = Ari()
        self.listener: asyncio.Task | None = None
        self.connected = asyncio.Event()
        self.used_ports: set[int] = set()

    # ---- lifecycle -------------------------------------------------------------

    def ports(self) -> range:
        first, _, last = settings.sip_media_ports.partition("-")
        return range(int(first), int(last or first) + 1)

    async def ensure_listener(self) -> None:
        if not settings.ari_password:
            raise ValueError("ARI_PASSWORD is required for SIP calls")
        if self.listener is None or self.listener.done():
            self.connected = asyncio.Event()
            self.listener = asyncio.create_task(self.listen())
        try:
            await asyncio.wait_for(self.connected.wait(), timeout=5)
        except TimeoutError as exc:
            raise ValueError(f"Could not reach Asterisk ARI at {settings.ari_url}") from exc

    async def listen(self) -> None:
        while True:
            try:
                async with connect(self.ari.events_url(), open_timeout=5) as socket:
                    self.connected.set()
                    async for raw in socket:
                        await self.handle_event(json.loads(raw))
            except asyncio.CancelledError:
                raise
            except Exception:
                self.connected.clear()
                log.warning("ARI events connection lost; retrying", exc_info=True)
                await asyncio.sleep(2)

    async def shutdown(self) -> None:
        if self.listener:
            self.listener.cancel()
        for call in list(self.calls.values()):
            if call.status not in ENDED:
                await self.hangup(call)

    # ---- calls -----------------------------------------------------------------

    async def create(self, destination: str, goal: Goal | str, voice_provider: str | None = None) -> SipCall:
        if not EXTENSION.fullmatch(destination):
            raise ValueError("destination must be a SIP extension such as 1001")
        await self.ensure_listener()
        call = SipCall(id=uuid4().hex, destination=destination, goal=Goal.from_value(goal),
                       segmenter=SpeechSegmenter(end_silence_ms=settings.menu_end_silence_ms,
                                                 threshold=settings.vad_rms_threshold),
                       voice_provider=voice_provider or settings.voice_provider)
        call.route_hint = await asyncio.to_thread(ivr_maps.hint_for, destination)
        call.goal = await memory.recall(call.goal, destination)
        self.calls[call.id] = call
        # Open the voice connection now, so switching from the menu to a person only sends the context.
        voice_registry.prewarm(call.id, VoiceHandoffContext(goal=call.goal, latest_transcript=""), call.voice_provider)
        if call.voice_provider == "haru":  # load the realtime model while the menu is navigated
            from src.services import haru_voice
            self.spawn(call, haru_voice.preload())
        try:
            call.rtp = await self.open_rtp(call)
            await self.ari.request("POST", "/bridges", type="mixing", bridgeId=call.id)
            await self.ari.request(
                "POST", "/channels/externalMedia", app=settings.ari_app, channelId=call.media_channel,
                external_host=f"{settings.sip_media_host}:{call.rtp.port}", format="ulaw",
                encapsulation="rtp", transport="udp", direction="both",
            )
            await self.ari.request("POST", f"/bridges/{call.id}/addChannel", channel=call.media_channel)
            await self.ari.request(
                "POST", "/channels", endpoint=settings.sip_endpoint_template.format(destination=destination), app=settings.ari_app, appArgs=call.id,
                channelId=call.phone_channel, callerId=settings.sip_caller_id, timeout=settings.sip_ring_timeout,
            )
            call.status = "ringing"
        except Exception:
            await self.cleanup(call)
            call.status = "failed"
            raise
        return call

    async def open_rtp(self, call: SipCall) -> RtpEndpoint:
        loop = asyncio.get_running_loop()
        for port in self.ports():
            if port in self.used_ports:
                continue
            try:
                _, endpoint = await loop.create_datagram_endpoint(
                    lambda: RtpEndpoint(lambda pcm: self.on_audio(call, pcm)), local_addr=("0.0.0.0", port))
            except OSError:
                continue
            self.used_ports.add(port)
            endpoint.sender = asyncio.create_task(endpoint.pace())
            return endpoint
        raise ValueError("No free SIP media port; widen SIP_MEDIA_PORTS")

    async def handle_event(self, event: dict) -> None:
        channel = (event.get("channel") or {}).get("id", "")
        call = self.calls.get(channel.removesuffix("-phone")) if channel.endswith("-phone") else None
        if call is None:
            return
        kind = event.get("type")
        if kind == "StasisStart":
            # The originated channel enters the app once the softphone answers.
            await self.ari.request("POST", f"/bridges/{call.id}/addChannel", channel=call.phone_channel)
            call.status = "in-progress"
            call.answered_at = time.monotonic()
        elif kind in {"StasisEnd", "ChannelDestroyed"} and call.status not in ENDED:
            call.status = "ended"
            call.mode = "ended"
            await self.cleanup(call)

    def on_audio(self, call: SipCall, pcm: bytes) -> None:
        if call.status != "in-progress":
            return
        call.keep(call.heard_audio, pcm)
        if call.mode == "user":
            for queue in list(call.listeners):
                queue.put_nowait(pcm)
        elif call.mode == "voice":
            session = voice_registry.sessions.get(call.id)
            if session and session.ready:
                self.spawn(call, session.send_audio(pcm, 8000))
        elif call.mode == "menu":
            segment = call.segmenter.add(pcm)
            if segment:
                call.speech_ended_at = time.monotonic() - settings.menu_end_silence_ms / 1000
                self.spawn(call, self.process_segment(call, segment, call.epoch))

    def spawn(self, call: SipCall, coroutine) -> None:
        task = asyncio.create_task(coroutine)
        call.tasks.add(task)
        task.add_done_callback(call.tasks.discard)
        task.add_done_callback(lambda t: log.error("SIP call task failed", exc_info=t.exception())
                               if not t.cancelled() and t.exception() else None)

    async def process_segment(self, call: SipCall, pcm: bytes, epoch: int) -> None:
        async with call.lock:  # transcribe utterances in the order they were heard
            if call.mode != "menu" or call.epoch != epoch:
                return
            if settings.debug_audio_dir:
                folder = Path(settings.debug_audio_dir)
                folder.mkdir(parents=True, exist_ok=True)
                (folder / f"{call.id}_{time.time():.0f}_menu.wav").write_bytes(wav8(pcm))
            transcript = await transcribe_audio(wav8(pcm), "segment.wav", "audio/wav")
        if not transcript or call.mode != "menu" or call.epoch != epoch:
            return
        call.unresolved.append(transcript)
        # A newer utterance supersedes a decision still in progress: decide once on everything
        # not yet acted on, instead of queueing one slow decision per fragment.
        if call.deciding and not call.deciding.done() and not call.acting:
            call.deciding.cancel()
        task = asyncio.create_task(self.decide_menu(call, epoch))
        call.deciding = task
        await asyncio.wait([task])
        if not task.cancelled() and task.exception():
            raise task.exception()

    async def decide_menu(self, call: SipCall, epoch: int) -> None:
        transcript = " ".join(call.unresolved)
        # Prepare a spoken reply while the menu decision runs, in case a human answered.
        speculative = await self.speculate(call, transcript)
        try:
            decision = await decide(call.goal, transcript, call.transcripts, call.route_hint)
        except BaseException:
            if speculative:
                await speculative.close()
            raise
        if call.mode != "menu" or call.epoch != epoch:
            if speculative:
                await speculative.close()
            return
        call.acting = True
        try:
            call.unresolved.clear()
            call.transcripts = (call.transcripts + [transcript])[-20:]
            call.decisions = (call.decisions + [f"{decision.action}: {decision.digits or decision.reason}"])[-20:]
            if decision.action == "voice":
                call.human_at = time.monotonic()
                await self.start_voice(call, transcript, speculative)
                return
            if speculative:
                await speculative.close()
            if decision.action == "digits":
                call.route_steps.append((transcript, decision.digits))
                await self.send_digits(call, decision.digits)
            elif decision.action == "hangup":
                await self.hangup(call)
        finally:
            call.acting = False

    async def speculate(self, call: SipCall, transcript: str) -> CascadeVoiceSession | None:
        if call.voice_provider != "local" or KEYPAD.search(transcript):
            return None
        context = VoiceHandoffContext(goal=call.goal, menu_transcripts=call.transcripts + [transcript],
                                      decisions=call.decisions, latest_transcript=transcript)
        pending: list[str] = []
        session = CascadeVoiceSession(context, on_event=lambda role, text: pending.append(f"{role}: {text}"))
        session.pending_events = pending
        await session.start()
        return session

    async def start_voice(self, call: SipCall, transcript: str, prepared: CascadeVoiceSession | None = None) -> None:
        record = lambda role, text: call.conversation.append(f"{role}: {text}")
        call.conversation.append("calleb: Atendente humano na linha. O agente de voz assumiu a conversa.")
        if prepared is not None:
            call.conversation.extend(prepared.pending_events)
            prepared.on_event = record
            voice_registry.sessions[call.id] = prepared
            call.voice_session_id = prepared.session_id
        else:
            context = VoiceHandoffContext(goal=call.goal, menu_transcripts=call.transcripts,
                                          decisions=call.decisions, latest_transcript=transcript)
            call.voice_session_id = await voice_registry.activate(call.id, context, on_event=record,
                                                                  provider=call.voice_provider)
        session = voice_registry.sessions.get(call.id)
        if hasattr(session, "on_end"):
            session.on_end = lambda: self.hangup(call)
        call.mode = "voice"
        call.epoch += 1
        self.spawn(call, self.pump_voice(call))

    async def pump_voice(self, call: SipCall) -> None:
        session = voice_registry.sessions.get(call.id)
        if session is None:
            return
        first = True
        async for pcm in session.audio(8000):
            if first and call.speech_ended_at:
                log.info("first agent audio %.0f ms after the representative stopped speaking",
                         (time.monotonic() - call.speech_ended_at) * 1000)
                first = False
            if call.rtp:
                call.rtp.send_pcm(pcm)
                call.keep(call.spoken_audio, pcm)

    async def take_over(self, call: SipCall) -> None:
        """A person replaces the agent: the voice session closes and the browser carries the audio."""
        if call.status in ENDED or call.mode == "user":
            return
        call.mode = "user"
        call.epoch += 1
        if not call.human_at:
            call.human_at = time.monotonic()
        await voice_registry.close(call.id)
        if call.rtp:
            call.rtp.clear()
        call.conversation.append("calleb: You took over the call. Calleb stepped back.")

    def speak_as_user(self, call: SipCall, pcm8: bytes) -> None:
        if call.mode == "user" and call.rtp:
            call.rtp.send_pcm(pcm8)
            call.keep(call.spoken_audio, pcm8)

    async def send_digits(self, call: SipCall, digits: str) -> None:
        if not re.fullmatch(r"[0-9*#]{1,32}", digits):
            raise ValueError("invalid keypad digits")
        if call.status in ENDED:
            raise ValueError("The call has ended")
        await self.ari.request("POST", f"/channels/{call.phone_channel}/dtmf", dtmf=digits, between=120, duration=160)
        call.epoch += 1
        call.unresolved.clear()
        call.segmenter.reset()

    async def hangup(self, call: SipCall) -> None:
        call.mode = "ended"
        call.status = "ended"
        await self.cleanup(call)

    async def cleanup(self, call: SipCall) -> None:
        if not call.route_recorded and call.answered_at:
            call.route_recorded = True
            seconds = call.human_at - call.answered_at if call.human_at else None
            await asyncio.to_thread(ivr_maps.record_call, call, call.route_steps,
                                    bool(call.human_at), seconds)
            asyncio.create_task(memory.remember_call(call))
        await voice_registry.close(call.id)
        for task in list(call.tasks):
            if task is not asyncio.current_task():
                task.cancel()
        for path in (f"/channels/{call.phone_channel}", f"/channels/{call.media_channel}", f"/bridges/{call.id}"):
            try:
                await self.ari.request("DELETE", path)
            except Exception:
                pass  # already gone
        if call.rtp:
            self.used_ports.discard(call.rtp.port)
            call.rtp.close()
            call.rtp = None


sip_calls = SipCalls()
