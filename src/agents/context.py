from pydantic import BaseModel, Field


class VoiceHandoffContext(BaseModel):
    goal: str
    menu_transcripts: list[str] = Field(default_factory=list)
    decisions: list[str] = Field(default_factory=list)
    latest_transcript: str

    def instructions(self) -> str:
        history = "\n".join(self.menu_transcripts[-12:])
        actions = "\n".join(self.decisions[-12:])
        return (
            "Você assumiu uma ligação de call center após um agente navegar o menu. "
            "Continue em português brasileiro, com respostas curtas. "
            "Não repita o menu. Não invente dados pessoais. "
            f"Objetivo: {self.goal}\n"
            f"Histórico do menu:\n{history}\n"
            f"Ações tomadas:\n{actions}\n"
            f"Última fala ouvida: {self.latest_transcript}"
        )
