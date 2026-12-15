"""Local providers for Apple Silicon: mlx-whisper, an OpenAI-compatible LLM server, and Piper."""

import asyncio
import json
import logging
import os
import re
import tempfile
import threading
import time
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import numpy as np

from src.core.config import settings
from src.services.audio import read_wav, resample_pcm

log = logging.getLogger(__name__)
THINK = re.compile(r"<think>.*?</think>", re.DOTALL)


class LocalWhisper:
    """mlx-whisper on the Apple GPU. One transcription at a time: MLX shares one device."""

    def __init__(self):
        self.lock = threading.Lock()

    def _run(self, audio: bytes, filename: str) -> str:
        import mlx_whisper

        options = {"path_or_hf_repo": settings.local_whisper_model, "language": settings.local_language,
                   "condition_on_previous_text": False, "fp16": True}
        if settings.local_whisper_prompt:
            options["initial_prompt"] = settings.local_whisper_prompt
        with self.lock:
            started = time.perf_counter()
            if audio[:4] == b"RIFF":
                pcm, rate = read_wav(audio)
                samples = np.frombuffer(resample_pcm(pcm, rate, 16000), dtype="<i2").astype(np.float32) / 32768
                result = mlx_whisper.transcribe(samples, **options)
            else:
                # Browser recordings (webm/mp4) are decoded by ffmpeg inside mlx-whisper.
                suffix = Path(filename).suffix or ".webm"
                with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as handle:
                    handle.write(audio)
                try:
                    result = mlx_whisper.transcribe(handle.name, **options)
                finally:
                    os.unlink(handle.name)
            log.info("local whisper took %.0f ms", (time.perf_counter() - started) * 1000)
        return clean_transcript(result)

    async def transcribe(self, audio: bytes, filename: str) -> str:
        return await asyncio.to_thread(self._run, audio, filename)

    def warm_up(self) -> None:
        self._run(_silent_wav(), "warmup.wav")


def _normalize(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", text.lower()).split())


def clean_transcript(result: dict) -> str:
    """Drop the segments Whisper invents on noise: echoes of the prompt, unlikely decodes and other scripts."""
    prompt = _normalize(settings.local_whisper_prompt or "")
    kept = []
    for segment in result.get("segments") or [{"text": result.get("text", "")}]:
        text = segment.get("text", "").strip()
        normalized = _normalize(text)
        if not normalized or (prompt and normalized in prompt):
            continue
        if segment.get("no_speech_prob", 0) > 0.6 and segment.get("avg_logprob", 0) < -1:
            continue
        if segment.get("avg_logprob", 0) < -1.2 or segment.get("compression_ratio", 0) > 2.4:
            continue
        letters = [ch for ch in text if ch.isalpha()]
        if letters and sum(ch.isascii() or ch in "áàâãéêíóôõúçüÁÀÂÃÉÊÍÓÔÕÚÇ" for ch in letters) / len(letters) < 0.9:
            continue
        kept.append(text)
    return " ".join(kept).strip()


def _silent_wav() -> bytes:
    from src.services.audio import wav8
    return wav8(np.zeros(4000, dtype="<i2").tobytes())


whisper = LocalWhisper()


def _headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {settings.local_llm_api_key}"} if settings.local_llm_api_key else {}


def _extra_body() -> dict:
    return json.loads(settings.local_llm_extra_body) if settings.local_llm_extra_body.strip() else {}


def _chat_messages(messages: list[dict]) -> list[dict]:
    return [{"role": msg["role"], "content": msg["content"]} for msg in messages]


def extract_json(text: str) -> str:
    """Strip any reasoning block and surrounding prose from a local model reply."""
    text = THINK.sub("", text).strip()
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end < start:
        raise ValueError("The local model did not return a JSON object")
    return text[start:end + 1]


def _slot(slot: int) -> dict:
    return {"id_slot": slot, "cache_prompt": True} if settings.local_llm_slot_affinity else {}


def bounded_schema(schema: dict, max_chars: int = 60) -> dict:
    """Cap free-text fields: servers that enforce the schema by grammar then stop the model early."""
    bounded = json.loads(json.dumps(schema))
    for spec in bounded.get("properties", {}).values():
        if spec.get("type") == "string" and "enum" not in spec:
            spec.setdefault("maxLength", max_chars)
    return bounded


async def complete_json(messages: list[dict], schema: dict) -> str:
    schema = bounded_schema(schema)
    payload = {
        "model": settings.local_llm_model,
        "messages": _chat_messages(messages),
        "temperature": 0,
        "max_tokens": 200,
        "response_format": {"type": "json_schema", "json_schema": {"name": "call_decision", "schema": schema, "strict": True}},
        **_slot(0),
        **_extra_body(),
    }
    started = time.perf_counter()
    async with httpx.AsyncClient(timeout=60) as client:
        response = await client.post(f"{settings.local_llm_base_url.rstrip('/')}/chat/completions", headers=_headers(), json=payload)
        response.raise_for_status()
        data = response.json()
    log.info("local decision took %.0f ms", (time.perf_counter() - started) * 1000)
    return extract_json(data["choices"][0]["message"]["content"] or "")


async def stream_chat(messages: list[dict]) -> AsyncIterator[str]:
    payload = {
        "model": settings.local_llm_model,
        "messages": _chat_messages(messages),
        "temperature": 0.4,
        "max_tokens": settings.local_llm_max_tokens,
        "stream": True,
        **_slot(1),
        **_extra_body(),
    }
    in_think = False
    async with httpx.AsyncClient(timeout=httpx.Timeout(60, read=30)) as client:
        async with client.stream("POST", f"{settings.local_llm_base_url.rstrip('/')}/chat/completions",
                                 headers=_headers(), json=payload) as response:
            response.raise_for_status()
            async for line in response.aiter_lines():
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                choices = json.loads(data).get("choices") or [{}]
                text = (choices[0].get("delta") or {}).get("content") or ""
                # Some servers still emit a reasoning block; never speak it.
                if "<think>" in text:
                    in_think = True
                    text = text.split("<think>", 1)[0]
                if in_think:
                    if "</think>" not in text:
                        continue
                    in_think = False
                    text = text.split("</think>", 1)[1]
                if text:
                    yield text


class PiperTTS:
    """Piper on the CPU. Returns PCM16 at the voice's own sample rate."""

    def __init__(self):
        self.voice = None
        self.lock = threading.Lock()

    def _load(self):
        if self.voice is None:
            from piper import PiperVoice

            path = Path(settings.piper_voice_path)
            if not path.exists():
                raise FileNotFoundError(f"Piper voice not found at {path}; run scripts/setup_local.sh")
            self.voice = PiperVoice.load(str(path))
        return self.voice

    def _run(self, text: str) -> tuple[bytes, int]:
        with self.lock:
            voice = self._load()
            if hasattr(voice, "synthesize_stream_raw"):  # piper-tts < 1.3
                return b"".join(voice.synthesize_stream_raw(text)), voice.config.sample_rate
            audio, rate = bytearray(), voice.config.sample_rate
            for chunk in voice.synthesize(text):
                audio.extend(chunk.audio_int16_bytes)
                rate = chunk.sample_rate
            return bytes(audio), rate

    async def synthesize(self, text: str) -> tuple[bytes, int]:
        return await asyncio.to_thread(self._run, text)


piper = PiperTTS()
