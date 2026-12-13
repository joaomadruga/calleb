import asyncio
from dataclasses import dataclass, field
from uuid import uuid4

from src.agents.context import VoiceHandoffContext
from src.agents.decision import Decision, decide
from src.services.voice import voice_registry
from src.core.goal import Goal


@dataclass
class DemoCall:
    id: str
    goal: Goal
    mode: str = "menu"
    transcripts: list[str] = field(default_factory=list)
    decisions: list[str] = field(default_factory=list)
    voice_session_id: str | None = None
    conversation: list[str] = field(default_factory=list)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    def snapshot(self) -> dict:
        return {
            "call_id": self.id,
            "goal": self.goal.model_dump(),
            "mode": self.mode,
            "transcripts": self.transcripts,
            "decisions": self.decisions,
            "voice_session_id": self.voice_session_id,
            "conversation": self.conversation,
        }


class DemoCalls:
    def __init__(self):
        self.calls: dict[str, DemoCall] = {}

    def create(self, goal: Goal | str) -> DemoCall:
        call = DemoCall(id=uuid4().hex, goal=Goal.from_value(goal))
        self.calls[call.id] = call
        return call

    async def turn(self, call: DemoCall, transcript: str) -> Decision:
        async with call.lock:
            if call.mode != "menu":
                raise ValueError("The call is no longer in menu mode")
            transcript = transcript.strip()
            if not transcript:
                raise ValueError("The transcript is empty")
            decision = await decide(call.goal, transcript, call.transcripts)
            call.transcripts.append(transcript)
            call.transcripts = call.transcripts[-20:]
            call.decisions.append(f"{decision.action}: {decision.digits or decision.reason}")
            call.decisions = call.decisions[-20:]
            if decision.action == "voice":
                context = VoiceHandoffContext(
                    goal=call.goal,
                    menu_transcripts=call.transcripts,
                    decisions=call.decisions,
                    latest_transcript=transcript,
                )
                call.voice_session_id = await voice_registry.activate(
                    call.id, context, on_event=lambda role, text: call.conversation.append(f"{role}: {text}"))
                call.mode = "voice"
            elif decision.action == "hangup":
                call.mode = "ended"
            return decision

    async def end(self, call: DemoCall) -> None:
        call.mode = "ended"
        await voice_registry.close(call.id)


demo_calls = DemoCalls()
