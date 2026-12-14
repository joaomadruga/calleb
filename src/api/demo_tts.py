"""Loopback speech service for the local Calleb landing preview."""

from functools import lru_cache
from typing import Literal

import httpx
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, ConfigDict, Field

from src.core.config import settings

PREVIEW_ORIGINS = ("http://localhost:5173", "http://127.0.0.1:5173")
VOICES = {
    "agent": (
        "cedar",
        "Speak in clear US English as a calm, capable assistant on a service call. "
        "Use a steady conversational pace, lightly emphasize important details, and read only the supplied words.",
    ),
    "dana": (
        "marin",
        "Play Dana, a friendly US telecom billing representative talking to a customer. "
        "Use everyday speech, restrained warmth, and a matter-of-fact rhythm. "
        "Give prices a short natural pause. Read only the supplied words without adding filler or sound effects.",
    ),
}


class SpeechRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    speaker: Literal["agent", "dana"]
    text: str = Field(min_length=1, max_length=500)


app = FastAPI(title="Calleb preview speech", docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(
    CORSMiddleware,
    allow_origins=PREVIEW_ORIGINS,
    allow_methods=["POST"],
    allow_headers=["Content-Type"],
)


@lru_cache(maxsize=96)
def synthesize(speaker: str, text: str) -> bytes:
    voice, instructions = VOICES[speaker]
    response = httpx.post(
        "https://api.openai.com/v1/audio/speech",
        headers={"Authorization": f"Bearer {settings.openai_api_key}"},
        json={
            "model": "gpt-4o-mini-tts",
            "voice": voice,
            "instructions": instructions,
            "input": text,
            "response_format": "mp3",
        },
        timeout=15,
    )
    response.raise_for_status()
    return response.content


@app.post("/api/demo-speech", response_class=Response)
def demo_speech(body: SpeechRequest, request: Request) -> Response:
    if request.headers.get("origin") not in PREVIEW_ORIGINS:
        raise HTTPException(status_code=403, detail="This endpoint is for the local preview.")
    if not settings.openai_api_key:
        raise HTTPException(status_code=503, detail="Preview speech is not configured.")
    try:
        clip = synthesize(body.speaker, body.text)
    except httpx.HTTPError:
        raise HTTPException(status_code=502, detail="Preview speech is unavailable.") from None
    return Response(content=clip, media_type="audio/mpeg", headers={"Cache-Control": "no-store"})
