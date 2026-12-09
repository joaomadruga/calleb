import json
from typing import Literal

import httpx
from langchain_core.prompts import ChatPromptTemplate
from pydantic import BaseModel, Field, model_validator

from src.core.config import settings


class Decision(BaseModel):
    action: Literal["digits", "voice", "hangup", "wait"]
    digits: str = Field(default="", pattern=r"^[0-9*#]{0,32}$")
    reason: str = Field(max_length=240)

    @model_validator(mode="after")
    def validate_action(self):
        if self.action == "digits" and not self.digits:
            raise ValueError("digits action requires keypad digits")
        if self.action != "digits" and self.digits:
            raise ValueError("digits are only allowed for digits action")
        return self


PROMPT = ChatPromptTemplate.from_messages([
    ("system", """Você controla uma chamada de call center para cumprir o objetivo do usuário.
Escolha exatamente uma ação: digits para apertar uma opção do menu, voice quando for necessário responder falando ou quando houver atendente humano, hangup quando a ligação terminou ou não pode avançar, wait para aguardar mais áudio.
Use somente números claramente oferecidos na transcrição. Não invente senhas, códigos ou dados pessoais. Prefira wait se a fala estiver incompleta ou ambígua. Sua resposta deve seguir o JSON schema."""),
    ("user", "Objetivo: {goal}\nHistórico recente: {history}\nFala mais recente: {transcript}"),
])

SCHEMA = {
    "type": "object", "properties": {
        "action": {"type": "string", "enum": ["digits", "voice", "hangup", "wait"]},
        "digits": {"type": "string"},
        "reason": {"type": "string"},
    }, "required": ["action", "digits", "reason"], "additionalProperties": False,
}


async def transcribe_audio(audio: bytes, filename: str, content_type: str) -> str:
    if not audio or len(audio) > 25_000_000:
        raise ValueError("audio must contain 1 to 25 MB")
    headers = {"Authorization": f"Bearer {settings.openai_api_key}"}
    async with httpx.AsyncClient(timeout=60) as client:
        response = await client.post(
            "https://api.openai.com/v1/audio/transcriptions",
            headers=headers,
            data={"model": settings.transcription_model, "language": "pt"},
            files={"file": (filename, audio, content_type)},
        )
        response.raise_for_status()
        return response.json()["text"].strip()


async def decide(goal: str, transcript: str, history: list[str]) -> Decision:
    messages = PROMPT.format_messages(goal=goal, transcript=transcript, history="\n".join(history[-8:]))
    payload = {
        "model": settings.decision_model,
        "input": [{"role": msg.type if msg.type != "human" else "user", "content": msg.content} for msg in messages],
        "reasoning": {"effort": "none"},
        "text": {"format": {"type": "json_schema", "name": "call_decision", "schema": SCHEMA, "strict": True}},
    }
    async with httpx.AsyncClient(timeout=30) as client:
        response = await client.post(
            "https://api.openai.com/v1/responses",
            headers={"Authorization": f"Bearer {settings.openai_api_key}"},
            json=payload,
        )
        response.raise_for_status()
        data = response.json()
    content = next(part["text"] for item in data["output"] for part in item.get("content", []) if part.get("type") == "output_text")
    decision = Decision.model_validate(json.loads(content))
    return decision
