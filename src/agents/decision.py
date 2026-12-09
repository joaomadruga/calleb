import json
import re
from typing import Literal

import httpx
from pydantic import BaseModel, Field, model_validator

from src.agents.prompt import DECISION_PROMPT
from src.core.config import settings
from src.core.goal import Goal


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


SCHEMA = {
    "type": "object", "properties": {
        "action": {"type": "string", "enum": ["digits", "voice", "hangup", "wait"]},
        "digits": {"type": "string"},
        "reason": {"type": "string"},
    }, "required": ["action", "digits", "reason"], "additionalProperties": False,
}

HUMAN_TERMS = re.compile(r"\b(?:atendente|representante|operador|humano|human representative|human agent|live agent|person)\b", re.IGNORECASE)
KEYPRESS = re.compile(
    r"\b(?:digite|tecle|aperte|pressione|escolha|press|dial|choose)\s*(?:(?:o|a)\s*)?(?:n[uú]mero|op[cç][aã]o|option|number)?\s*([0-9])\b",
    re.IGNORECASE,
)
NEGATION = re.compile(r"\b(?:n[aã]o|not|never)\b", re.IGNORECASE)


def human_shortcut(transcript: str) -> str | None:
    """Find a clearly announced representative key in a single menu sentence."""
    for sentence in re.split(r"[.!?;\n]+", transcript):
        humans = list(HUMAN_TERMS.finditer(sentence))
        if not humans or NEGATION.search(sentence):
            continue
        keys = list(KEYPRESS.finditer(sentence))
        if not keys:
            continue
        candidate = min(keys, key=lambda key: min(abs(key.start() - human.start()) for human in humans))
        distance = min(abs(candidate.start() - human.start()) for human in humans)
        if distance <= 90:
            return candidate.group(1)
    return None


def apply_navigation_policy(goal: Goal, transcript: str, decision: Decision) -> Decision:
    if goal.reach_human:
        digit = human_shortcut(transcript)
        if digit and (decision.action != "digits" or decision.digits != digit):
            return Decision(action="digits", digits=digit, reason="Direct option to reach a human representative")
    return decision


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


async def decide(goal: Goal, transcript: str, history: list[str]) -> Decision:
    messages = DECISION_PROMPT.format_messages(goal=goal.for_prompt(), transcript=transcript, history="\n".join(history[-8:]))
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
    return apply_navigation_policy(goal, transcript, decision)
