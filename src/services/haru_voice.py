"""Realtime voice with Haru-4B: one full-duplex model hears and speaks, with no STT/LLM/TTS chain.

It only takes over once a human representative answers; the phone menu still runs on Whisper + LLM.
Haru is a pretrained base model: it follows a character card, not instructions, and has no tools.
The call therefore ends when the agent says goodbye (a phrase check) or when someone hangs up.
"""

import asyncio
import logging
import re
import threading
import time
from collections.abc import AsyncIterator, Callable
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import numpy as np

from src.core.config import settings
from src.services.audio import SpeechSegmenter, resample_pcm, wav8

log = logging.getLogger(__name__)

HARU_RATE = 24_000
FRAME_SAMPLES = 3200  # 133 ms
GOODBYE = re.compile(r"\b(tchau|até logo|até mais|tenha um (bom|ótimo) dia|obrigad[oa] pela ajuda)\b", re.I)

# MLX keeps GPU streams per thread: the model and every session step run on this one thread.
_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="haru")
_model = None
_model_lock = threading.Lock()


def _load_model():
    global _model
    with _model_lock:
        if _model is None:
            from haru_mlx import HaruModel

            started = time.perf_counter()
            quantize = settings.haru_quantize or None
            _model = HaruModel.from_pretrained(settings.haru_model, quantize=quantize)
            log.info("Haru loaded in %.1f s (quantize=%s)", time.perf_counter() - started, quantize)
    return _model


async def preload() -> None:
    """Load the model in the background, e.g. as soon as a call that will use Haru starts."""
    await asyncio.get_running_loop().run_in_executor(_executor, _load_model)


def system_card(context) -> str:
    from haru_mlx.prompt import card_templates, render_card

    template = card_templates()["templates"]["pt"]
    goal = context.goal
    goal_text = goal.for_prompt() if hasattr(goal, "for_prompt") else str(goal)
    card = {
        "persona": (
            "Assistente virtual educado e objetivo que liga para centrais de atendimento em nome de um cliente. "
            "Fala português do Brasil, com frases curtas. Nunca finge ser a empresa nem oferece ajuda: "
            "é o cliente quem precisa de algo. Lê números dígito por dígito. Não inventa dados pessoais."
        ),
        "name": "Assistente do cliente",
        "other_name": "Atendente da empresa",
        "relationship": "Cliente (representado pelo assistente) falando com o atendente da empresa.",
        "situation": (
            f"O assistente acabou de passar pelo menu telefônico e um atendente humano atendeu. "
            f"Objetivo da ligação: {goal_text} "
            f"Última fala do atendente: {context.latest_transcript} "
            "O assistente se apresenta como assistente virtual do cliente, explica o pedido e responde às perguntas. "
            "Quando o atendente confirmar que resolveu, ou disser que não pode ajudar, o assistente agradece e diz tchau."
        ),
        "backchannel": "low",
    }
    return render_card(card, template)


class HaruVoiceSession:
    """Same interface as CascadeVoiceSession: start(), send_audio(), audio(), close()."""

    def __init__(self, context, on_event: Callable[[str, str], None] | None = None):
        self.context = context
        self.on_event = on_event or (lambda role, text: None)
        self.on_end: Callable[[], object] | None = None
        self.pending_events: list[str] = []
        self.session_id = f"haru_{uuid4().hex[:12]}"
        self.closed = False
        self.inbox = np.zeros(0, dtype=np.float32)
        self.input_ready = asyncio.Event()
        self.output: asyncio.Queue[np.ndarray | None] = asyncio.Queue()
        self.agent_text = ""
        self.quiet_frames = 0
        self.ending = False
        self.loop_task: asyncio.Task | None = None
        self.session = None
        # Haru does not transcribe the representative: Whisper does, only for the call log.
        self.segmenter = SpeechSegmenter(end_silence_ms=settings.voice_end_silence_ms, threshold=settings.vad_rms_threshold)
        self.hearing: set[asyncio.Task] = set()

    async def start(self) -> str:
        loop = asyncio.get_running_loop()
        card = system_card(self.context)

        def begin():
            from haru_mlx import DuplexConfig, DuplexSession
            from haru_mlx.audio import load_audio, prepare_reference

            model = _load_model()
            reference = None
            if settings.haru_reference_path:
                reference = prepare_reference(load_audio(settings.haru_reference_path))
            self.session = DuplexSession(model, system_prompt=card, reference=reference,
                                         config=DuplexConfig(speak_first=True, temperature=0.6))
            return self.session.start()

        frame = await loop.run_in_executor(_executor, begin)
        self._take(frame)
        self.loop_task = asyncio.create_task(self._run())
        return self.session_id

    async def send_audio(self, pcm: bytes, rate: int) -> None:
        if self.closed:
            return
        samples = np.frombuffer(resample_pcm(pcm, rate, HARU_RATE), dtype="<i2").astype(np.float32) / 32768
        self.inbox = np.concatenate([self.inbox, samples])
        if len(self.inbox) >= FRAME_SAMPLES:
            self.input_ready.set()
        segment = self.segmenter.add(resample_pcm(pcm, rate, 8000))
        if segment:
            task = asyncio.create_task(self._log_representative(segment))
            self.hearing.add(task)
            task.add_done_callback(self.hearing.discard)

    async def _log_representative(self, segment: bytes) -> None:
        from src import providers

        try:
            heard = await providers.transcribe(wav8(segment), "turn.wav", "audio/wav")
        except Exception:
            log.exception("Could not transcribe the representative for the log")
            return
        if heard and not self.closed:
            self.on_event("representative", heard)

    async def _run(self) -> None:
        """One model step per 133 ms of representative audio: the phone line paces the model."""
        loop = asyncio.get_running_loop()
        slow = 0
        while not self.closed:
            await self.input_ready.wait()
            chunk, self.inbox = self.inbox[:FRAME_SAMPLES], self.inbox[FRAME_SAMPLES:]
            if len(self.inbox) < FRAME_SAMPLES:
                self.input_ready.clear()
            frame = await loop.run_in_executor(_executor, self.session.step, chunk)
            if frame.seconds > FRAME_SAMPLES / HARU_RATE:
                slow += 1
                if slow % 20 == 1:
                    log.warning("Haru step %.0f ms is slower than real time (133 ms)", frame.seconds * 1000)
            if self._take(frame):
                break

    def _take(self, frame) -> bool:
        """Queue the frame's audio and log its text. Returns True when the call should end."""
        self.output.put_nowait(np.asarray(frame.audio, dtype=np.float32))
        if frame.text:
            self.agent_text += frame.text
            self.quiet_frames = 0
        else:
            self.quiet_frames += 1
        # A pause of ~0.5 s closes the agent's turn in the log.
        if self.agent_text.strip() and self.quiet_frames >= 4:
            said = " ".join(self.agent_text.split())
            self.agent_text = ""
            self.on_event("agent", said)
            if GOODBYE.search(said) and not self.ending:
                self.ending = True
                asyncio.get_running_loop().call_later(2.5, self._finish)
        return frame.done

    def _finish(self) -> None:
        if self.on_end and not self.closed:
            result = self.on_end()
            if asyncio.iscoroutine(result):
                asyncio.ensure_future(result)

    def interrupt(self) -> None:
        """Full duplex: the model itself decides to stop when the representative talks over it."""

    async def audio(self, rate: int) -> AsyncIterator[bytes]:
        while not self.closed:
            frame = await self.output.get()
            if frame is None:
                break
            pcm = (np.clip(frame, -1, 1) * 32767).astype("<i2").tobytes()
            yield resample_pcm(pcm, HARU_RATE, rate)

    async def close(self) -> None:
        self.closed = True
        self.input_ready.set()
        self.output.put_nowait(None)
        for task in [self.loop_task, *self.hearing]:
            if task and not task.done():
                task.cancel()
