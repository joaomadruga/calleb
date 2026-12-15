import httpx

from src.core.config import settings


async def transcribe(audio: bytes, filename: str, content_type: str, model: str | None = None,
                     language: str = "pt") -> str:
    async with httpx.AsyncClient(timeout=60) as client:
        response = await client.post(
            "https://api.openai.com/v1/audio/transcriptions",
            headers={"Authorization": f"Bearer {settings.openai_api_key}"},
            data={"model": model or settings.transcription_model, "language": language},
            files={"file": (filename, audio, content_type)},
        )
        response.raise_for_status()
        return response.json()["text"].strip()


async def complete_json(messages: list[dict], schema: dict, name: str, model: str | None = None,
                        effort: str = "none") -> str:
    payload = {
        "model": model or settings.decision_model,
        "input": messages,
        "reasoning": {"effort": effort},
        "text": {"format": {"type": "json_schema", "name": name, "schema": schema, "strict": True}},
    }
    async with httpx.AsyncClient(timeout=30) as client:
        response = await client.post(
            "https://api.openai.com/v1/responses",
            headers={"Authorization": f"Bearer {settings.openai_api_key}"},
            json=payload,
        )
        response.raise_for_status()
        data = response.json()
    return next(part["text"] for item in data["output"] for part in item.get("content", []) if part.get("type") == "output_text")


async def speak(text: str, voice: str, instructions: str = "", model: str = "gpt-4o-mini-tts") -> bytes:
    """Text to speech as raw PCM16, mono, 24 kHz."""
    async with httpx.AsyncClient(timeout=60) as client:
        response = await client.post(
            "https://api.openai.com/v1/audio/speech",
            headers={"Authorization": f"Bearer {settings.openai_api_key}"},
            json={"model": model, "input": text, "voice": voice, "instructions": instructions, "response_format": "pcm"},
        )
        response.raise_for_status()
        return response.content
