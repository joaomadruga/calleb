import asyncio
import json
import logging

from websockets.asyncio.client import connect

from src.agents.context import VoiceHandoffContext
from src.core.config import settings

log = logging.getLogger(__name__)


class VoiceSession:
    def __init__(self, context: VoiceHandoffContext):
        self.context = context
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
                    "model": settings.live_model,
                    "instructions": self.context.instructions(),
                    "audio": {"format": {"type": "audio/pcm", "rate": 24000}, "output": {"voice": settings.live_voice}},
                    "delegation": {"type": "responses", "responses": {"model": settings.decision_model}},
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

    async def close(self) -> None:
        if self.socket:
            try:
                await self.socket.send(json.dumps({"type": "session.close"}))
            except Exception:
                pass
            finally:
                await self.socket.close()
                self.socket = None


class VoiceRegistry:
    def __init__(self):
        self.sessions: dict[str, VoiceSession] = {}

    async def activate(self, call_id: str, context: VoiceHandoffContext) -> str:
        session = self.sessions.get(call_id)
        if session is None:
            session = VoiceSession(context)
            self.sessions[call_id] = session
        try:
            return await session.start()
        except Exception:
            self.sessions.pop(call_id, None)
            log.exception("Could not activate Live voice for %s", call_id)
            raise


voice_registry = VoiceRegistry()
