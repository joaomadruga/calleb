from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    openai_api_key: str = ""
    call_control_token: str = ""
    live_model: str = "gpt-live-1.1"
    live_voice: str = "marin"
    decision_model: str = "gpt-6-luna"
    transcription_model: str = "whisper-1"
    twilio_account_sid: str = ""
    twilio_auth_token: str = ""
    twilio_from_number: str = ""
    public_base_url: str = ""
    demo_enabled: bool = False
    mcp_token: str = ""
    mcp_allowed_hosts: str = ""


settings = Settings()
