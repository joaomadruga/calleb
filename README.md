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

## Test locally without Twilio

Set `OPENAI_API_KEY` and `DEMO_ENABLED=true` in `.env`, then start the server on localhost:

```bash
uv run uvicorn src.api.main:app --host 127.0.0.1 --port 8000 --reload
```

Open [http://127.0.0.1:8000/demo](http://127.0.0.1:8000/demo). Enter the agent's **goal**, start a simulation, and play the phone system. You can type a menu prompt for a fast test or record one through your microphone to test Whisper. The UI shows the Luna decision and any digits it selects. When Luna decides that speech is needed, the backend starts GPT-Live with the accumulated menu context. Connect your microphone and play the human representative; the agent's voice comes through your speakers. Headphones help prevent feedback.

The demo does not place a phone call or use Twilio, but it makes real OpenAI API calls and incurs their charges. Demo routes are disabled unless `DEMO_ENABLED=true`. If `CALL_CONTROL_TOKEN` is set, enter it in the UI; it is required for demo API and voice access. Without a token, those routes accept only direct localhost requests. The demo state is kept in memory.

`POST /calls` accepts `{"destination":"+5511999999999","goal":"Reach a representative to resolve my request"}` and returns `call_id` and `twilio_sid`. `GET /calls/{call_id}` shows the mode and decisions. `POST /calls/{call_id}/digits` accepts `{"digits":"1"}` for manual intervention; `POST /calls/{call_id}/hangup` ends the call. These endpoints require the control token in an `Authorization: Bearer` header. The WebSockets and status callback verify Twilio signatures.

## Core goal and MCP access

The [Goal model](src/core/goal.py) is part of the agent core, independent of the demo UI. Every real or simulated call stores a validated goal with an `objective`, optional `context` and `success_criteria`, and a `reach_human` flag that defaults to `true`. The menu decision prompt and Live handoff both receive this goal. When `reach_human` is enabled, a clearly announced representative key takes priority over product categories. REST callers can pass a plain objective string or the full object:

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

Call state is kept in memory. Run one instance until shared storage and consistent WebSocket routing are added. The voice activity detector uses a fixed threshold and may mistake music or noise for speech. The configured menu wait lasts up to two hours. An end to end call has not been tested with a real Twilio account; test that before using this with customers.

`whisper-1` remains here as requested, but it is deprecated and scheduled to shut down on February 26, 2027.
