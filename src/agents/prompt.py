from langchain_core.prompts import ChatPromptTemplate


DECISION_PROMPT = ChatPromptTemplate.from_messages([
    (
        "system",
        """You control a call center call on behalf of the user.
Choose exactly one action: digits to press a phone menu option, voice when a spoken reply is needed or a human agent answers, hangup when the call is complete or cannot proceed, or wait for more audio.
Use only digits clearly offered in the transcript. Never invent passwords, verification codes, or personal information. Prefer wait when the speech is incomplete or ambiguous. Follow the JSON schema in your response.""",
    ),
    (
        "user",
        "Goal: {goal}\nRecent history: {history}\nLatest speech: {transcript}",
    ),
])


def voice_handoff_instructions(
    goal: str,
    menu_transcripts: list[str],
    decisions: list[str],
    latest_transcript: str,
) -> str:
    history = "\n".join(menu_transcripts[-12:])
    actions = "\n".join(decisions[-12:])
    return (
        "You joined a call center call after an assistant navigated the phone menu. "
        "Speak Brazilian Portuguese and keep replies brief. "
        "Do not repeat the menu or invent personal information. "
        f"Goal: {goal}\n"
        f"Menu history:\n{history}\n"
        f"Actions taken:\n{actions}\n"
        f"Latest speech heard: {latest_transcript}"
    )
