import asyncio
import html
import re
from dataclasses import dataclass, field
from uuid import uuid4

import httpx
from twilio.request_validator import RequestValidator

from src.core.config import settings
from src.core.goal import Goal


@dataclass
class TwilioCall:
    id: str
    destination: str
    goal: Goal
    sid: str | None = None
    status: str = "creating"
    mode: str = "menu"
    transcripts: list[str] = field(default_factory=list)
    decisions: list[str] = field(default_factory=list)
    voice_session_id: str | None = None
    conversation: list[str] = field(default_factory=list)
    route_hint: str = ""
    route_steps: list[tuple[str, str]] = field(default_factory=list)
    answered_at: float = 0.0
    human_at: float = 0.0
    route_recorded: bool = False
    epoch: int = 0
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


class TwilioCalls:
    def __init__(self):
        self.calls: dict[str, TwilioCall] = {}

    def credentials(self):
        required = (settings.twilio_account_sid, settings.twilio_auth_token, settings.twilio_from_number, settings.public_base_url)
        if not all(required) or not settings.public_base_url.startswith("https://"):
            raise ValueError("Twilio credentials and HTTPS PUBLIC_BASE_URL are required")
        return httpx.BasicAuth(settings.twilio_account_sid, settings.twilio_auth_token)

    def stream_url(self, call_id: str, mode: str) -> str:
        return f"wss://{settings.public_base_url.removeprefix('https://').rstrip('/')}/twilio/{mode}/{call_id}"

    def menu_twiml(self, call_id: str, digits: str = "") -> str:
        play = f'<Play digits="{html.escape(digits)}"/>' if digits else ""
        stream = html.escape(self.stream_url(call_id, "menu"), quote=True)
        return f'<Response>{play}<Start><Stream url="{stream}"/></Start>{"<Pause length=\"600\"/>" * 12}</Response>'

    def voice_twiml(self, call_id: str) -> str:
        stream = html.escape(self.stream_url(call_id, "voice"), quote=True)
        return f'<Response><Connect><Stream url="{stream}"/></Connect></Response>'

    async def create(self, destination: str, goal: Goal | str) -> TwilioCall:
        auth = self.credentials()
        call = TwilioCall(id=uuid4().hex, destination=destination, goal=Goal.from_value(goal))
        from src.services import memory
        call.goal = await memory.recall(call.goal, destination)
        self.calls[call.id] = call
        from src.agents.context import VoiceHandoffContext
        from src.services.voice import voice_registry
        voice_registry.prewarm(call.id, VoiceHandoffContext(goal=call.goal, latest_transcript=""))
        url = f"https://api.twilio.com/2010-04-01/Accounts/{settings.twilio_account_sid}/Calls.json"
        try:
            async with httpx.AsyncClient(timeout=30) as client:
                response = await client.post(url, auth=auth, data={
                    "To": destination,
                    "From": settings.twilio_from_number,
                    "Twiml": self.menu_twiml(call.id),
                    "StatusCallback": f"{settings.public_base_url.rstrip('/')}/twilio/status/{call.id}",
                    "StatusCallbackEvent": "initiated ringing answered completed",
                })
                response.raise_for_status()
                call.sid = response.json()["sid"]
                call.status = response.json().get("status", "queued")
        except Exception:
            self.calls.pop(call.id, None)
            raise
        return call

    async def update(self, call: TwilioCall, *, digits: str = "", voice: bool = False, hangup: bool = False) -> None:
        if not call.sid:
            raise ValueError("Twilio call SID unavailable")
        auth = self.credentials()
        url = f"https://api.twilio.com/2010-04-01/Accounts/{settings.twilio_account_sid}/Calls/{call.sid}.json"
        if hangup:
            data = {"Status": "completed"}
        elif voice:
            data = {"Twiml": self.voice_twiml(call.id)}
        else:
            if not re.fullmatch(r"[0-9*#]{1,32}", digits):
                raise ValueError("invalid keypad digits")
            data = {"Twiml": self.menu_twiml(call.id, digits)}
        async with httpx.AsyncClient(timeout=20) as client:
            response = await client.post(url, auth=auth, data=data)
            response.raise_for_status()
        call.mode = "ended" if hangup else "voice" if voice else "menu"
        call.epoch += 1

    def validate_stream(self, url: str, signature: str) -> bool:
        if not settings.twilio_auth_token or not signature:
            return False
        return RequestValidator(settings.twilio_auth_token).validate(url, {}, signature)

    def validate_webhook(self, url: str, fields: dict[str, str], signature: str) -> bool:
        if not settings.twilio_auth_token or not signature:
            return False
        return RequestValidator(settings.twilio_auth_token).validate(url, fields, signature)


twilio_calls = TwilioCalls()
