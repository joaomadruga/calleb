# Calleb

An agent that navigates call center phone menus and takes over the conversation when a human representative answers. The Python/FastAPI code uses the `src/api`, `src/agents`, `src/core`, and `src/services` layout from [nino-backend](https://github.com/joaomadruga/nino-backend).

## Call flow

1. `POST /calls` starts an outbound call through Twilio.
2. A unidirectional Media Stream sends the remote audio to the server. A simple voice activity detector splits the audio into segments, which `whisper-1` transcribes.
3. `gpt-6-luna` receives the goal, call history, and latest transcript. Its output follows a strict JSON Schema and is validated with Pydantic: `digits`, `voice`, `hangup`, or `wait`.
4. `digits` briefly switches the TwiML to `<Play digits>` and restarts the listening stream. `hangup` ends the call. `wait` keeps listening.
5. `voice` automatically starts `gpt-live-1.1` with the goal and menu history, then redirects **the same call** to a bidirectional Media Stream. The server converts Twilio's 8 kHz μ-law audio to 24 kHz PCM for Live and back.

Live starts only when speech is needed. Twilio charges for the phone call and may charge separately for Media Streams; check the pricing for your account. Sending DTMF briefly interrupts the stream because Twilio's raw Media Streams do not support outbound DTMF injection.

All agent prompts are in [src/agents/prompt.py](src/agents/prompt.py). The voice prompt defines how Calleb speaks Brazilian Portuguese with the representative in real and simulated calls.

### Handoff to the account holder

The current handoff starts the Live agent on the original call. To add a handoff to the account holder, use the Live event loop in [src/api/main.py](src/api/main.py) to accept a structured request with the representative's name, any available protocol number, what has already happened, and the specific next action for the account holder. The Twilio layer in [src/services/twilio_calls.py](src/services/twilio_calls.py) is where a second call leg could play that briefing privately before bridging both people. The account holder's destination should come from authenticated call setup, and the agent should announce their arrival only after Twilio confirms the connection.

The current voice session has only the representative's audio channel. When a step requires the account holder, Calleb asks the representative how the account holder can resume the case.

## Setup

```bash
cp .env.example .env
uv sync
uv run uvicorn src.api.main:app --host 0.0.0.0 --port 8000
```

Set the OpenAI key, `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, a voice enabled Twilio number in `TWILIO_FROM_NUMBER`, your own `CALL_CONTROL_TOKEN`, and the public HTTPS API URL in `PUBLIC_BASE_URL`. The same host must accept `wss://` WebSockets. Configure your proxy to preserve the WebSocket upgrade and `X-Twilio-Signature` header.

## Run the app and landing page together

```bash
docker build -t calleb .
docker run --rm -p 8000:8000 --env-file .env calleb
```

Open [http://localhost:8000](http://localhost:8000) for the landing page and its call room (`/#call`). The landing page is also available at the root URL when you run Uvicorn directly. The old `/demo` call lab was retired and redirects to the call room.

**Set up a call** opens the call room. Use a sample for a simulated call, or select **Real call** and enter the configured `CALL_CONTROL_TOKEN` to dial through the API. The room polls call status and shows the agent’s decisions and available transcripts. Attach UTF-8 TXT, Markdown, or CSV files to include short excerpts in a real call’s context. Simulation history is stored in the browser. Real-call credentials and transcripts stay out of that history.

The narrated simulation plays the saved MP3s in `landing/assets/speech` and falls back to browser speech if a clip is unavailable. The local speech service in `src/api/demo_tts.py` can generate replacement clips using `OPENAI_API_KEY`.

To preview the landing by itself on port 5173, run:

```bash
python3 -m http.server 5173 --bind 127.0.0.1 --directory landing
```

## Test locally

Set `OPENAI_API_KEY` and `CALL_CONTROL_TOKEN` in `.env`, then start the server on localhost:

```bash
uv run uvicorn src.api.main:app --host 127.0.0.1 --port 8000 --reload
```

Open [http://127.0.0.1:8000/#call](http://127.0.0.1:8000/#call). The call room has two modes:

- **Simulation** plays a scripted call in the browser. It calls no service and stores finished simulations in the browser.
- **Real call** places a call through the configured telephony provider. Enter the control token, the number or SIP extension (see [Test calls with SIP](#test-calls-with-sip-without-twilio)), and the voice agent that takes over when a person answers. The room shows menu speech, decisions and the voice conversation while the call runs. **History** lists finished real calls with their full transcripts, read from the server.

`POST /calls` accepts `{"destination":"+5511999999999","goal":"Reach a representative to resolve my request"}` and an optional `voice_provider` (`openai`, `local` or `haru`), and returns `call_id` and `twilio_sid`. `GET /calls/{call_id}` shows the mode and decisions. `POST /calls/{call_id}/digits` accepts `{"digits":"1"}` for manual intervention; `POST /calls/{call_id}/hangup` ends the call. These endpoints require the control token in an `Authorization: Bearer` header. The WebSockets and status callback verify Twilio signatures.

## Providers

Each part of the pipeline has a provider selected in `.env`; the defaults keep the OpenAI and Twilio behaviour described above.

| Setting | `openai` / `twilio` (default) | Local alternative |
|---|---|---|
| `STT_PROVIDER` | `whisper-1` | `local`: Whisper large-v3-turbo on MLX |
| `LLM_PROVIDER` | `gpt-6-luna` menu decisions | `local`: any OpenAI-compatible server, such as Qwen4-35B-A3B on `mlx_lm.server` |
| `VOICE_PROVIDER` | `gpt-live-1.1` speech to speech | `local`: VAD → Whisper → streaming LLM → Piper, sentence by sentence |
| `TELEPHONY_PROVIDER` | Twilio | `sip`: Asterisk on this Mac, for tests without Twilio |

The provider code is in [src/providers](src/providers), the voice sessions in [src/services/voice.py](src/services/voice.py), and SIP calls in [src/services/sip_calls.py](src/services/sip_calls.py).

## 100% local on a Mac

```bash
scripts/setup_local.sh   # installs the "local" extra, downloads Whisper turbo and the Piper pt-BR voice
```

Start the LLM in another terminal with an MLX build of the model, for example `uv run mlx_lm.server --model <hugging-face-repo> --port 8080`. Set `LOCAL_LLM_MODEL` to the same repo. Unsloth publishes [Qwen4-35B-A3B MLX quants](https://unsloth.ai/docs/models/qwen4); check the exact repository name and size there. Llama.cpp and Ollama also work through their OpenAI-compatible APIs. Change `LOCAL_LLM_EXTRA_BODY` if your server does not accept `chat_template_kwargs`; thinking must stay off for latency.

Then set `STT_PROVIDER=local`, `LLM_PROVIDER=local` and `VOICE_PROVIDER=local`. The server loads Whisper and Piper at startup. Measured on an M4 Pro: Piper synthesizes about 4 s of speech in 70 ms, and warm Whisper turbo transcribes a 4 s telephone utterance in about 0.55 s. LLM latency depends on the model and quantization.

**Memory:** a 35B MoE at 4 bits needs roughly 18–20 GB for weights alone. On a 24 GB Mac this leaves little room for Whisper, macOS and a Docker VM; shrink the Colima or Docker VM memory, consider a 3-bit quant, or use a smaller model.

The local voice agent ends each representative turn after `VOICE_END_SILENCE_MS` of silence (default 500 ms). It answers the greeting that triggered the handoff immediately, starts speaking after the first complete sentence, and stops speaking when the representative talks over it for `VOICE_BARGE_IN_MS`. Voice turns are listed in the call's `conversation`.

## Test calls with SIP, without Twilio

In this test you play both sides. As the user, you set the goal in the call room or through MCP. As the call center, you answer on your phone and play the menu and the representative. Calleb places the call as if it were calling a company.

1. Set `SIP_PASSWORD` and `ARI_PASSWORD` in `.env` to long random values, and `TELEPHONY_PROVIDER=sip`.
2. Run `deploy/asterisk/setup.sh`, then `docker compose -f deploy/asterisk/compose.yaml up -d --build` (Colima or Docker Desktop). The setup script detects the Mac's LAN IP; set `SIP_LAN_IP` if it picks the wrong one.
3. Install a softphone such as Linphone or Zoiper on your phone, on the same Wi-Fi network. Add a SIP account with user `1001`, the `SIP_PASSWORD`, and the Mac's LAN IP as the domain, over UDP. Dial `600` to hear your own voice echoed back.
4. Open the call room at `/#call`, fill in the steps, choose **Real call** with number `1001`, or use the MCP `start_call` tool with destination `1001`. The room shows transcripts, decisions and the voice conversation while the call runs.

Asterisk sends menu keys as real DTMF without interrupting the audio. SIP port 5060 and RTP ports 10000–10049 are open on your LAN while the container runs; ARI listens only on localhost. Stop the container when you finish testing. This path tests the agent, not the public phone network or Twilio.

## Learned menu routes and call history

After each answered call, Calleb saves the keys it pressed, whether they reached a human, and how long it took. It also saves the full transcript: menu speech, decisions, and the voice conversation with the representative. The next call to the same number receives the route that most often reached a human as a hint. The hint never presses keys by itself: Calleb presses a key only when the latest menu speech offers it.

- Storage: plain files in `IVR_MAP_DIR` (default `data/ivr_maps`): `routes/<destination>/*.json`, one route per call, and one folder per call or automated test in `calls/<call_id>/` with `call.json` (transcript), `events.json` (test steps), `summary.json` (latest live summary) and `audio/*.wav`. SIP calls save `line.wav` (menu and representative) and `calleb.wav` (Calleb, or you after a takeover); tests save every spoken step. The call room's **History** lists them, and saved tests reopen with their audio, even after a server restart. Routes older than `IVR_MAP_MAX_AGE_DAYS` (default 30) are ignored. Set `IVR_MAP_ENABLED=false` to turn this off.
- Read with the control token: `GET /history`, `GET /history/{call_id}`, and `GET /ivr-maps/{destination}`. In MCP, use `list_call_history`, `get_call_history`, `get_ivr_map`, and `forget_ivr_map`.
- Sharing between servers: mount an [Archil](https://docs.archil.com) disk and point `IVR_MAP_DIR` to a folder on it, such as `/Volumes/calleb/ivr_maps` on macOS. Each call only adds new files, so servers never edit each other's files.
- Privacy: menu prompts are stored with long numbers masked. **Transcripts are stored in full** and can contain personal data, so protect the file and delete it with `forget_ivr_map` when you no longer need it.

## Archil sandboxes in the automated test

The call room's automated test asks Calleb for something it does not know: the phone menu wants the **10-digit tracking number** from the order confirmation email. Calleb decides it needs a lookup, `gpt-6.2-sol` writes a Python script, and an [Archil serverless sandbox](https://docs.archil.com/compute/serverless-execution) runs it: a fresh Firecracker microVM with the `calleb` disk mounted at `/mnt/archil`, where the account holder's sample emails live in `holder/emails/`. Several emails hold similar numbers, so the script has to pick the right one. Calleb then enters the number with DTMF tones. The test writes the sample emails to the disk from a sandbox too, so it needs no local mount.

Set `ARCHIL_API_KEY` (from the Archil console). `ARCHIL_REGION` defaults to `aws-us-east-1` and the disk is found by `ARCHIL_DISK_NAME` (default `calleb`), or set `ARCHIL_DISK_ID`. Each sandbox run is one serverless call.

## Fine-tuning the local model

[scripts/finetune](scripts/finetune/README.md) holds a reproducible dataset for Qwen3.5-4B and a LoRA training script for Apple Silicon:

- `data/finetune/synthetic.json`: 1,500 synthetic Portuguese menu and voice cases;
- a fetcher for the Beyond IVR Touch-Tones data;
- an optional converter for ConsumerBR.

Run `scripts/finetune/train.sh`. Check the dataset licenses in that README before training a commercial model.

## Core goal and MCP access

The [Goal model](src/core/goal.py) is part of the agent core, independent of the UI. Every real or simulated call stores a validated goal with an `objective`, optional `context` and `success_criteria`, and a `reach_human` flag that defaults to `true`. The menu decision prompt and Live handoff both receive this goal. When `reach_human` is enabled, a clearly announced representative key takes priority over product categories. REST callers can pass a plain objective string or the full object:

```json
{
  "goal": {
    "objective": "Reach delivery support and reschedule my order",
    "context": "The current delivery date is Thursday",
    "success_criteria": "A representative confirms delivery on Friday",
    "reach_human": true
  }
}
```

Other agents can connect to the **Streamable HTTP MCP server** at `https://your-host/mcp/`. Set `MCP_TOKEN` in `.env` and configure the MCP client to send `Authorization: Bearer <MCP_TOKEN>`. The MCP endpoint refuses requests without a configured token. For a public deployment, set `PUBLIC_BASE_URL` to that HTTPS origin; additional allowed hostnames can be listed in `MCP_ALLOWED_HOSTS`, separated by commas. The server exposes structured tools: `start_call`, `get_call`, `send_digits`, `hangup_call`, `start_demo`, `submit_menu_text`, `get_demo`, and `end_demo`. Demo tools require `DEMO_ENABLED=true`. Real calls require Twilio credentials.

Local agents that use stdio MCP can run `uv run python -m src.api.mcp_stdio` from this repository with the same environment configuration. Stdio relies on local process access rather than the HTTP token. Keep `.env` private and do not expose the MCP token in client configuration files committed to Git.

## Current limits

Call state is kept in memory. Run one instance until shared storage and consistent WebSocket routing are added. The voice activity detector uses a fixed energy threshold (`VAD_RMS_THRESHOLD`) and may mistake music or noise for speech; hold music can trigger turns and barge-in. The configured menu wait lasts up to two hours. An end to end call has not been tested with a real Twilio account; test that before using this with customers.

`whisper-1` remains here as requested, but it is deprecated and scheduled to shut down on February 26, 2027.
