"""Model providers: OpenAI in the cloud or local models on a Mac, selected in settings."""

from collections.abc import AsyncIterator

from src.core.config import settings


async def transcribe(audio: bytes, filename: str, content_type: str) -> str:
    if not audio or len(audio) > 25_000_000:
        raise ValueError("audio must contain 1 to 25 MB")
    if settings.stt_provider == "local":
        from src.providers.local import whisper
        return await whisper.transcribe(audio, filename)
    from src.providers import openai
    return await openai.transcribe(audio, filename, content_type)


async def complete_json(messages: list[dict], schema: dict, name: str) -> str:
    """Return the raw JSON text of a schema-constrained completion."""
    if settings.llm_provider == "local":
        from src.providers import local
        return await local.complete_json(messages, schema)
    from src.providers import openai
    return await openai.complete_json(messages, schema, name)


def stream_chat(messages: list[dict]) -> AsyncIterator[str]:
    """Stream reply text from the local chat model used by the cascaded voice agent."""
    from src.providers import local
    return local.stream_chat(messages)


def missing_requirements() -> list[str]:
    """Settings that the selected providers need but are not configured."""
    missing = []
    uses_openai = "openai" in {settings.stt_provider, settings.llm_provider, settings.voice_provider}
    if uses_openai and not settings.openai_api_key:
        missing.append("OPENAI_API_KEY")
    if settings.telephony_provider == "sip" and not settings.ari_password:
        missing.append("ARI_PASSWORD")
    return missing
