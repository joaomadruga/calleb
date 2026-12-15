from pydantic import BaseModel, Field

from src.agents.prompt import voice_handoff_instructions
from src.core.goal import Goal


class VoiceHandoffContext(BaseModel):
    goal: Goal
    menu_transcripts: list[str] = Field(default_factory=list)
    decisions: list[str] = Field(default_factory=list)
    latest_transcript: str
    language: str = "pt-BR"

    def instructions(self) -> str:
        return voice_handoff_instructions(
            goal=self.goal.for_prompt(),
            menu_transcripts=self.menu_transcripts,
            decisions=self.decisions,
            latest_transcript=self.latest_transcript,
            language=self.language,
        )
