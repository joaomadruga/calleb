"""Voice sessions after the menu: OpenAI Live (speech to speech) or a local cascade.

Every session takes and returns mono PCM16 at a caller-chosen sample rate:
send_audio(pcm, rate) feeds what the representative says, and audio(rate) yields the
agent's speech. Telephony and the browser demo only convert their own codecs.
"""

import asyncio
import base64
import json
import logging
import re
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path
from uuid import uuid4

from websockets.asyncio.client import connect

from src import providers
from src.agents.context import VoiceHandoffContext
from src.core.config import settings
from src.services.audio import SpeechSegmenter, resample_pcm, rms, wav8

log = logging.getLogger(__name__)
LIVE_RATE = 24000
CASCADE_RATE = 8000
FRAME_MS = 20


class VoiceSession:
    """OpenAI Live session (the original cloud behaviour)."""

    def __init__(self, context: VoiceHandoffContext | None, on_event: Callable[[str, str], None] | None = None,
                 model: str | None = None, delegation_model: str | None = None, instructions: str | None = None,
                 voice: str | None = None):
        self.context = context
        self.instructions = instructions  # replaces the handoff instructions, e.g. for a simulated representative
        self.voice = voice or settings.live_voice
        self.model = model or settings.live_model
        self.delegation_model = delegation_model or settings.decision_model
        self.session_id: str | None = None
        self.socket = None
        self.lock = asyncio.Lock()

    async def start(self) -> str:
        async with self.lock:
            if self.session_id:
                return self.session_id
            self.socket = await connect(
                "wss://api.openai.com/v1/live/sessions",
                additional_headers={"Authorization": f"Bearer {settings.openai_api_key}"},
                open_timeout=15,
            )
            await self.socket.send(json.dumps({
                "type": "session.start",
                "session": {
                    "model": self.model,
                    "instructions": self.instructions or self.context.instructions(),
                    "audio": {"format": {"type": "audio/pcm", "rate": LIVE_RATE}, "output": {"voice": self.voice}},
                    "delegation": {"type": "responses", "responses": {"model": self.delegation_model}},
                },
            }))
            try:
                while True:
                    event = json.loads(await asyncio.wait_for(self.socket.recv(), timeout=20))
                    if event.get("type") == "session.started":
                        self.session_id = event["session"]["id"]
                        return self.session_id
                    if event.get("type") == "error":
                        raise RuntimeError(str(event.get("error", event)))
            except Exception:
                await self.socket.close()
                self.socket = None
                raise

    @property
    def ready(self) -> bool:
        return self.socket is not None

    async def speak_first(self) -> None:
        """GPT-Live starts on its own when its instructions say so."""

    async def send_audio(self, pcm: bytes, rate: int) -> None:
        audio = resample_pcm(pcm, rate, LIVE_RATE)
        await self.socket.send(json.dumps({"type": "session.input_audio.append", "audio": base64.b64encode(audio).decode()}))

    async def audio(self, rate: int) -> AsyncIterator[bytes]:
        async for event in self.events():
            if event.get("type") == "session.output_audio.delta":
                yield resample_pcm(base64.b64decode(event["delta"]), LIVE_RATE, rate)

    async def events(self) -> AsyncIterator[dict]:
        """Server events, in the GPT-Live vocabulary that RealtimeSession also speaks."""
        async for raw in self.socket:
            event = json.loads(raw)
            yield event
            if event.get("type") == "session.closed":
                break

    async def close(self) -> None:
        if self.socket:
            try:
                await self.socket.send(json.dumps({"type": "session.close"}))
            except Exception:
                pass
            finally:
                await self.socket.close()
                self.socket = None



class RealtimeSession(VoiceSession):
    """OpenAI Realtime API (gpt-realtime-* models) behind the same interface as the GPT-Live session.

    The server's voice activity detection ends each turn of the other speaker and starts the reply.
    events() translates Realtime events to the GPT-Live names the rest of Calleb reads:
    session.output_audio.delta, session.output_transcript.delta, session.input_transcript.delta,
    plus session.turn_done when a reply is complete (GPT-Live has no such event).
    """

    async def start(self) -> str:
        async with self.lock:
            if self.session_id:
                return self.session_id
            self.socket = await connect(
                f"wss://api.openai.com/v1/realtime?model={self.model}",
                additional_headers={"Authorization": f"Bearer {settings.openai_api_key}"},
                open_timeout=15,
            )
            await self.socket.send(json.dumps({"type": "session.update", "session": {
                "type": "realtime",
                "instructions": self.instructions or self.context.instructions(),
                "output_modalities": ["audio"],
                "audio": {
                    "input": {
                        "format": {"type": "audio/pcm", "rate": LIVE_RATE},
                        "transcription": {"model": settings.realtime_transcription_model},
                        "turn_detection": {"type": "server_vad", "silence_duration_ms": settings.realtime_silence_ms,
                                           "create_response": True, "interrupt_response": True},
                    },
                    "output": {"format": {"type": "audio/pcm", "rate": LIVE_RATE}, "voice": self.voice},
                },
            }}))
            try:
                while True:
                    event = json.loads(await asyncio.wait_for(self.socket.recv(), timeout=20))
                    if event.get("type") == "session.updated":
                        self.session_id = event["session"].get("id") or "realtime"
                        return self.session_id
                    if event.get("type") == "error":
                        raise RuntimeError(str(event.get("error", event)))
            except Exception:
                await self.socket.close()
                self.socket = None
                raise

    async def send_audio(self, pcm: bytes, rate: int) -> None:
        audio = resample_pcm(pcm, rate, LIVE_RATE)
        await self.socket.send(json.dumps({"type": "input_audio_buffer.append", "audio": base64.b64encode(audio).decode()}))

    async def set_context(self, context: VoiceHandoffContext) -> None:
        """Swap in the full call context on a session opened early (session.update can change instructions)."""
        self.context = context
        await self.socket.send(json.dumps({"type": "session.update", "session": {
            "type": "realtime", "instructions": self.instructions or context.instructions()}}))

    async def speak_first(self) -> None:
        """The Realtime API answers turns; a response.create makes it talk before anyone speaks."""
        await self.socket.send(json.dumps({"type": "response.create"}))

    async def events(self) -> AsyncIterator[dict]:
        names = {"response.output_audio.delta": "session.output_audio.delta",
                 "response.output_audio_transcript.delta": "session.output_transcript.delta",
                 "conversation.item.input_audio_transcription.delta": "session.input_transcript.delta",
                 "response.done": "session.turn_done"}
        async for raw in self.socket:
            event = json.loads(raw)
            kind = event.get("type")
            if kind in names:
                yield {**event, "type": names[kind]}
            elif kind == "conversation.item.input_audio_transcription.completed":
                yield {"type": "session.input_transcript.done", "transcript": event.get("transcript", "")}
            elif kind == "error":
                yield event

    async def close(self) -> None:
        if self.socket:
            try:
                await self.socket.close()
            finally:
                self.socket = None


def openai_session(context, on_event=None, **options) -> VoiceSession:
    """GPT-Live for gpt-live-* models, the Realtime API for gpt-realtime-* models."""
    model = options.get("model") or settings.live_model
    return (RealtimeSession if model.startswith("gpt-realtime") else VoiceSession)(context, on_event, **options)

ECHO_LEARN_MS = 300
HALLUCINATION_MAX_RMS = 1800  # stock phrases are kept only when clearly spoken
SENTENCE_END = re.compile(r"(?<=[.!?…:;])\s+")
MARKUP = re.compile(r"[*_`#>\[\]]+")


def pop_sentences(buffer: str, force: bool = False) -> tuple[list[str], str]:
    """Split complete sentences off a streaming buffer so speech can start early."""
    parts = SENTENCE_END.split(buffer)
    sentences, rest = parts[:-1], parts[-1]
    if force:
        sentences.append(rest)
        rest = ""
    elif len(rest) > 140 and "," in rest:
        head, rest = rest.rsplit(",", 1)
        sentences.append(head + ",")
        rest = rest.lstrip()
    cleaned = [MARKUP.sub("", sentence).strip() for sentence in sentences]
    return [sentence for sentence in cleaned if sentence], rest


END_MARKER = "[END]"
HALLUCINATIONS = {"obrigado", "obrigada", "obrigado pessoal", "tchau", "legendas pela comunidade amara org",
                  "e aí", "valeu", "inscreva se no canal"}


def is_hallucination(text: str, segment: bytes) -> bool:
    """Whisper invents short stock phrases ("Obrigado.") on noise and echo; drop them unless clearly spoken."""
    normalized = re.sub(r"[^\w\s]", " ", text.lower())
    normalized = " ".join(normalized.split())
    return normalized in HALLUCINATIONS and rms(segment) < HALLUCINATION_MAX_RMS


def speakable(sentence: str) -> str:
    """Read order numbers, protocols and CPFs digit by digit, as people do on the phone."""
    return re.sub(r"\d{4,}", lambda match: ", ".join(match.group()), sentence)


class CascadeVoiceSession:
    """Local voice agent: energy VAD -> Whisper -> streaming LLM -> Piper, with barge-in."""

    def __init__(self, context: VoiceHandoffContext, on_event: Callable[[str, str], None] | None = None):
        self.context = context
        self.on_event = on_event or (lambda role, text: None)
        self.on_end: Callable[[], Awaitable[None]] | None = None
        self.end_requested = False
        self.session_id: str | None = None
        self.history: list[dict] = []
        self.segmenter = SpeechSegmenter(end_silence_ms=settings.voice_end_silence_ms, threshold=settings.vad_rms_threshold)
        self.output: asyncio.Queue[bytes | None] = asyncio.Queue()
        self.reply: asyncio.Task | None = None
        self.hearing: set[asyncio.Task] = set()
        self.hear_lock = asyncio.Lock()
        self.speaking_until = 0.0
        self.loud_ms = 0.0
        self.echo_rms = 0.0
        self.play_ms = 0.0
        self.peak_rms = 0.0
        self.closed = False

    async def start(self) -> str:
        if not self.session_id:
            self.session_id = f"local_{uuid4().hex[:12]}"
            self.history = [{"role": "system", "content": self.context.instructions()}]
            # The utterance that triggered the handoff is usually the representative's greeting:
            # answer it right away instead of waiting for them to speak again.
            greeting = self.context.latest_transcript.strip()
            if greeting:
                self.on_event("representative", greeting)
                self.history.append({"role": "user", "content": greeting})
                self.reply = asyncio.create_task(self._respond())
                self.reply.add_done_callback(self._log_failure)
        return self.session_id

    @property
    def ready(self) -> bool:
        return self.session_id is not None and not self.closed

    @property
    def speaking(self) -> bool:
        return not self.output.empty() or time.monotonic() < self.speaking_until or (self.reply is not None and not self.reply.done())

    @property
    def playing(self) -> bool:
        """Agent audio is queued or was sent recently enough that its echo may still arrive."""
        return not self.output.empty() or time.monotonic() < self.speaking_until + settings.voice_echo_tail_ms / 1000

    async def send_audio(self, pcm: bytes, rate: int) -> None:
        if self.closed:
            return
        pcm = resample_pcm(pcm, rate, CASCADE_RATE)
        if not self.playing:
            self.play_ms = 0.0
        if self.playing:
            # Half duplex: the phone plays the agent back into its own microphone, so input
            # heard while speaking is echo unless it is loud and sustained (a real barge-in).
            # The echo level depends on the phone; learn it while speaking and require speech well above it.
            level = rms(pcm)
            self.peak_rms = max(self.peak_rms, level)
            self.play_ms += len(pcm) / 16
            threshold = max(settings.voice_barge_in_rms, 3 * self.echo_rms)
            if self.play_ms <= ECHO_LEARN_MS:  # the first frames of each reply calibrate the echo level
                self.echo_rms = max(self.echo_rms, level)
                return
            if level > threshold:
                self.loud_ms += len(pcm) / 16
            else:
                self.loud_ms = 0
                self.echo_rms = 0.95 * self.echo_rms + 0.05 * level
            if self.loud_ms < settings.voice_barge_in_ms:
                return
            log.info("barge-in: rms %.0f over threshold %.0f (echo %.0f)", level, threshold, self.echo_rms)
            self.interrupt()
            self.segmenter.reset()
        segment = self.segmenter.add(pcm)
        if segment:
            task = asyncio.create_task(self._hear(segment))
            self.hearing.add(task)
            task.add_done_callback(self.hearing.discard)
            task.add_done_callback(self._log_failure)

    def interrupt(self) -> None:
        self.loud_ms = 0
        self.peak_rms = 0.0
        if self.reply and not self.reply.done():
            self.reply.cancel()
        while not self.output.empty():
            self.output.get_nowait()
        self.speaking_until = 0

    @staticmethod
    def _log_failure(task: asyncio.Task) -> None:
        if not task.cancelled() and task.exception():
            log.error("Local voice turn failed", exc_info=task.exception())

    async def _hear(self, segment: bytes) -> None:
        """Transcribe every utterance in order. This is never cancelled, so nothing said is lost."""
        async with self.hear_lock:
            started = time.perf_counter()
            if settings.debug_audio_dir:
                folder = Path(settings.debug_audio_dir)
                folder.mkdir(parents=True, exist_ok=True)
                (folder / f"{self.session_id}_{time.time():.0f}.wav").write_bytes(wav8(segment))
            heard = await providers.transcribe(wav8(segment), "turn.wav", "audio/wav")
            if not heard or self.closed or is_hallucination(heard, segment):
                return
            log.info("local voice stt %.0f ms", (time.perf_counter() - started) * 1000)
            self.on_event("representative", heard)
            self.history.append({"role": "user", "content": heard})
            # A newer utterance replaces any reply still being prepared or spoken.
            self.interrupt()
            self.reply = asyncio.create_task(self._respond())
            self.reply.add_done_callback(self._log_failure)

    async def _respond(self) -> None:
        started = time.perf_counter()
        spoken: list[str] = []
        buffer, first_audio = "", None
        try:
            async for token in providers.stream_chat(self.history):
                buffer += token
                if END_MARKER in buffer:
                    self.end_requested = True
                    buffer = buffer.replace(END_MARKER, "")
                sentences, buffer = pop_sentences(buffer)
                for sentence in sentences:
                    await self._speak(sentence)
                    spoken.append(sentence)
                    first_audio = first_audio or (time.perf_counter() - started) * 1000
            if END_MARKER in buffer:
                self.end_requested = True
            sentences, _ = pop_sentences(buffer.replace(END_MARKER, ""), force=True)
            for sentence in sentences:
                await self._speak(sentence)
                spoken.append(sentence)
                first_audio = first_audio or (time.perf_counter() - started) * 1000
        finally:
            # Keep only what was actually said, so an interrupted reply is not remembered whole.
            if spoken:
                self.history.append({"role": "assistant", "content": " ".join(spoken)})
                self.on_event("agent", " ".join(spoken))
            log.info("local voice reply: first audio %.0f ms after transcript", first_audio or -1)
        if self.end_requested and self.on_end:
            # Let the goodbye finish playing before hanging up.
            while self.playing and not self.closed:
                await asyncio.sleep(0.1)
            await self.on_end()

    async def _speak(self, sentence: str) -> None:
        pcm, rate = await providers_tts(speakable(sentence))
        pcm = resample_pcm(pcm, rate, CASCADE_RATE)
        frame = CASCADE_RATE * FRAME_MS // 1000 * 2
        for offset in range(0, len(pcm), frame):
            self.output.put_nowait(pcm[offset:offset + frame])

    async def audio(self, rate: int) -> AsyncIterator[bytes]:
        """Yield speech in real time, so a barge-in only loses what is still queued."""
        next_at = time.monotonic()
        while not self.closed:
            frame = await self.output.get()
            if frame is None:
                break
            now = time.monotonic()
            next_at = max(next_at, now)
            self.speaking_until = next_at + FRAME_MS / 1000
            # Stay at most ~60 ms ahead of real time.
            if next_at - now > 0.06:
                await asyncio.sleep(next_at - now - 0.06)
            yield resample_pcm(frame, CASCADE_RATE, rate)
            next_at += FRAME_MS / 1000

    async def close(self) -> None:
        self.closed = True
        for task in [self.reply, *self.hearing]:
            if task and not task.done():
                task.cancel()
        self.output.put_nowait(None)


async def providers_tts(text: str) -> tuple[bytes, int]:
    from src.providers.local import piper
    return await piper.synthesize(text)


def session_class(provider: str | None = None):
    provider = provider or settings.voice_provider
    if provider == "haru":
        from src.services.haru_voice import HaruVoiceSession
        return HaruVoiceSession
    return CascadeVoiceSession if provider == "local" else openai_session


class VoiceRegistry:
    def __init__(self):
        self.sessions: dict[str, VoiceSession | CascadeVoiceSession] = {}
        self.warm: dict[str, asyncio.Task] = {}  # Realtime sessions opened at the start of a call

    def prewarm(self, call_id: str, context: VoiceHandoffContext, provider: str | None = None) -> None:
        """Open the OpenAI Realtime connection while the menu is navigated; the handoff then only sends context."""
        if (provider or settings.voice_provider) != "openai" or not settings.live_model.startswith("gpt-realtime"):
            return
        session = RealtimeSession(context)
        task = asyncio.create_task(session.start())
        task.session = session
        task.add_done_callback(lambda t: log.warning("Voice prewarm failed: %s", t.exception())
                               if not t.cancelled() and t.exception() else None)
        self.warm[call_id] = task

    async def activate(self, call_id: str, context: VoiceHandoffContext,
                       on_event: Callable[[str, str], None] | None = None, provider: str | None = None) -> str:
        session = self.sessions.get(call_id)
        warm = self.warm.pop(call_id, None)
        if session is None and warm is not None:
            try:
                await warm
                session = warm.session
                await session.set_context(context)
                self.sessions[call_id] = session
                log.info("Voice handoff for %s reused the prewarmed Realtime session", call_id)
            except Exception:
                session = None  # fall back to opening a new session
        if session is None:
            session = session_class(provider)(context, on_event)
            self.sessions[call_id] = session
        try:
            return await session.start()
        except Exception:
            self.sessions.pop(call_id, None)
            log.exception("Could not activate voice for %s", call_id)
            raise

    async def close(self, call_id: str) -> None:
        warm = self.warm.pop(call_id, None)
        if warm is not None:
            warm.cancel()
            await getattr(warm, "session", None).close() if getattr(warm, "session", None) else None
        session = self.sessions.pop(call_id, None)
        if session:
            await session.close()


voice_registry = VoiceRegistry()
