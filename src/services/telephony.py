"""One entry point for real calls, whichever telephony provider is configured."""

import re

from src.core.config import settings
from src.core.goal import Goal
from src.services.sip_calls import SipCall, sip_calls
from src.services.twilio_calls import TwilioCall, twilio_calls
from src.services.voice import voice_registry

E164 = re.compile(r"^\+[1-9]\d{7,14}$")


async def start_call(destination: str, goal: Goal | str, voice_provider: str | None = None) -> TwilioCall | SipCall:
    if settings.telephony_provider == "sip":
        return await sip_calls.create(destination, goal, voice_provider)
    if not E164.fullmatch(destination):
        raise ValueError("destination must be an E.164 phone number")
    return await twilio_calls.create(destination, goal)


def find(call_id: str) -> TwilioCall | SipCall | None:
    return sip_calls.calls.get(call_id) or twilio_calls.calls.get(call_id)


async def send_digits(call: TwilioCall | SipCall, digits: str) -> None:
    if isinstance(call, SipCall):
        await sip_calls.send_digits(call, digits)
    else:
        await twilio_calls.update(call, digits=digits)


async def hangup(call: TwilioCall | SipCall) -> None:
    if isinstance(call, SipCall):
        await sip_calls.hangup(call)
    else:
        await twilio_calls.update(call, hangup=True)
        await voice_registry.close(call.id)


def view(call: TwilioCall | SipCall) -> dict:
    return {
        "call_id": call.id,
        "provider": "sip" if isinstance(call, SipCall) else "twilio",
        "voice_provider": getattr(call, "voice_provider", "") or settings.voice_provider,
        "twilio_sid": None if isinstance(call, SipCall) else call.sid,
        "destination": call.destination,
        "goal": call.goal.model_dump(),
        "status": call.status,
        "mode": call.mode,
        "transcripts": call.transcripts,
        "decisions": call.decisions,
        "conversation": getattr(call, "conversation", []),
        "voice_session_id": call.voice_session_id,
    }
