from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    openai_api_key: str = ""
    call_control_token: str = ""
    live_model: str = "gpt-realtime-2.1"  # gpt-live-* uses GPT-Live, gpt-realtime-* the Realtime API
    realtime_transcription_model: str = "whisper-1"
    realtime_silence_ms: int = 600
    live_voice: str = "cedar"  # male; the Realtime API recommends marin (female) and cedar (male)
    decision_model: str = "gpt-6-luna"
    transcription_model: str = "whisper-1"
    twilio_account_sid: str = ""
    twilio_auth_token: str = ""
    twilio_from_number: str = ""
    public_base_url: str = ""
    demo_enabled: bool = False
    mcp_token: str = ""
    mcp_allowed_hosts: str = ""

    # Providers: "openai" keeps the cloud behaviour; "local" runs on this Mac.
    stt_provider: Literal["openai", "local"] = "openai"
    llm_provider: Literal["openai", "local"] = "openai"
    voice_provider: Literal["openai", "local", "haru"] = "openai"
    haru_model: str = "higurashi-ai/Haru-4B"
    haru_quantize: int = 8  # 0 keeps bf16 (~10 GB)
    haru_reference_path: str = ""  # optional WAV (3+ s of speech) for the agent's voice
    telephony_provider: Literal["twilio", "sip"] = "twilio"

    # Local speech-to-text (mlx-whisper).
    local_whisper_model: str = "mlx-community/whisper-large-v3-turbo"
    local_language: str = "pt"
    # Biases Whisper toward phone-menu words ("digite 4" instead of "de GT4").
    local_whisper_prompt: str = "Menu de atendimento telefônico. Digite 1, tecle 2, pressione 0, opção, atendente, ramal."

    # Local LLM behind an OpenAI-compatible server (mlx_lm.server, llama.cpp or Ollama).
    local_llm_base_url: str = "http://127.0.0.1:8080/v1"
    local_llm_model: str = "qwen4-35b-a3b"
    local_llm_api_key: str = ""
    local_llm_extra_body: str = '{"chat_template_kwargs": {"enable_thinking": false}}'
    local_llm_max_tokens: int = 160
    # llama.cpp: pin decisions and voice to their own slots so each system prompt stays cached.
    local_llm_slot_affinity: bool = True

    # Local text-to-speech (Piper).
    piper_voice_path: str = "models/piper/pt_BR-faber-medium.onnx"

    # Turn-taking: silence that ends an utterance in the menu and in conversation.
    menu_end_silence_ms: int = 700
    voice_end_silence_ms: int = 600
    voice_barge_in_ms: int = 200
    # While the agent speaks, quieter input is treated as its own echo and ignored;
    # only speech this loud for VOICE_BARGE_IN_MS interrupts it.
    voice_barge_in_rms: float = 700.0
    debug_audio_dir: str = ""

    # Automated test call in the call room: always OpenAI, whatever the providers above say.
    autotest_transcription_model: str = "whisper-1"
    autotest_decision_model: str = "gpt-6.2-sol"
    autotest_reasoning_effort: str = "low"  # the sol models accept low and above
    autotest_live_model: str = "gpt-realtime-2.1"
    autotest_tts_model: str = "gpt-4o-mini-tts"
    autotest_representative_voice: str = "marin"  # GPT-Live voice of the representative after you take over
    autotest_takeover_minutes: int = 5

    # Archil serverless sandboxes (microVMs with the Calleb disk mounted at /mnt/archil).
    archil_api_key: str = ""
    archil_region: str = "aws-us-east-1"
    archil_disk_name: str = "calleb"
    archil_disk_id: str = ""        # found by name when empty
    archil_control_url: str = ""    # derived from the region when empty
    archil_sandbox_after: str = "stop"  # stop, delete or running, when the automated test ends
    archil_sandbox_ttl_seconds: int = 3600

    # Phone menu maps and call transcripts, as files. Point the folder at an Archil mount to share them.
    ivr_map_enabled: bool = True
    ivr_map_dir: str = "data/ivr_maps"
    ivr_map_max_age_days: float = 30.0
    voice_echo_tail_ms: int = 400
    vad_rms_threshold: float = 500.0

    # SIP through Asterisk ARI.
    ari_url: str = "http://127.0.0.1:8088"
    ari_user: str = "calleb"
    ari_password: str = ""
    ari_app: str = "calleb"
    sip_media_host: str = "host.docker.internal"
    sip_media_ports: str = "20000-20019"
    sip_caller_id: str = "Calleb <0000>"
    sip_endpoint_template: str = "PJSIP/{destination}"
    sip_ring_timeout: int = 45


settings = Settings()
