import json
import logging
import re
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from src import providers
from src.agents.prompt import DECISION_PROMPT
from src.core.config import settings
from src.core.goal import Goal

log = logging.getLogger(__name__)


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
    if decision.action == "digits" and not offered(decision.digits, transcript):
        # Small models sometimes repeat a key from the history; only press keys this speech offers.
        return Decision(action="wait", reason=f"Key {decision.digits} is not offered in the latest speech")
    return decision


def offered(digits: str, transcript: str) -> bool:
    spoken = set(re.findall(r"[0-9*#]", transcript))
    spoken |= {str(index) for index, word in enumerate(NUMBER_WORDS) if re.search(rf"\b(?:{word})\b", transcript, re.IGNORECASE)}
    if re.search(r"\b(?:asterisco|estrela)\b", transcript, re.IGNORECASE):
        spoken.add("*")
    if re.search(r"\b(?:sustenido|cerquilha|jogo da velha|tralha)\b", transcript, re.IGNORECASE):
        spoken.add("#")
    return all(key in spoken for key in digits)


# Keys spoken as words, in Portuguese and English: Whisper writes "press two" as often as "press 2".
NUMBER_WORDS = ["zero", "um|one", "dois|two", "tr[eê]s|three", "quatro|four", "cinco|five",
                "seis|six", "sete|seven", "oito|eight", "nove|nine"]


def normalize_decision(data):
    """Fill fields that small local models omit when the server does not enforce the schema."""
    if not isinstance(data, dict):
        return data
    data = dict(data)
    action = data.get("action")
    digits = str(data.get("digits") or "").strip()
    fused = re.fullmatch(r"\s*digits\s*[:=]?\s*([0-9*#]+)\s*", str(action or ""))
    if fused:  # small models sometimes write "digits 4" in the action field
        action, digits = "digits", digits or fused.group(1)
        data["action"] = action
    fused = re.fullmatch(r"\s*digits\s*[:=]?\s*([0-9*#]+)\s*", str(action or ""))
    if fused:  # small models sometimes write "digits 4" in the action field
        action, digits = "digits", digits or fused.group(1)
        data["action"] = action
    data["digits"] = digits if action == "digits" else ""
    data["reason"] = str(data.get("reason") or "")[:240]
    return data


async def transcribe_audio(audio: bytes, filename: str, content_type: str) -> str:
    return await providers.transcribe(audio, filename, content_type)


async def decide(goal: Goal, transcript: str, history: list[str], route_hint: str = "",
                 openai_model: str | None = None) -> Decision:
    """Choose the next menu action. openai_model forces the OpenAI provider with that model."""
    recent = ([route_hint] if route_hint else []) + history[-8:]
    messages = DECISION_PROMPT.format_messages(goal=goal.for_prompt(), transcript=transcript, history="\n".join(recent))
    payload = [{"role": msg.type if msg.type != "human" else "user", "content": msg.content} for msg in messages]
    if openai_model:
        from src.providers import openai
        raw = await openai.complete_json(payload, SCHEMA, "call_decision", model=openai_model,
                                       effort=settings.autotest_reasoning_effort)
    else:
        raw = await providers.complete_json(payload, SCHEMA, "call_decision")
    try:
        decision = Decision.model_validate(normalize_decision(json.loads(raw)))
    except ValueError:
        log.warning("Invalid decision output, waiting instead: %.200s", raw)
        decision = Decision(action="wait", reason="The model output was not a valid decision")
    return apply_navigation_policy(goal, transcript, decision)
