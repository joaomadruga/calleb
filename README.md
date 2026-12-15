<p align="center">
  <img src="docs/banner.svg" alt="Calleb — Phone calls, handled." width="100%">
</p>

<p align="center">
  <b>Calleb waits on hold so you don't have to.</b><br>
  It dials the call center, gets through the phone menu, talks to the representative,<br>
  and hands you the call only for the part that needs you.
</p>

<p align="center">
  <img alt="Archil disk" src="https://img.shields.io/badge/Archil-disk-e7114d?style=flat-square&labelColor=101010">
  <img alt="Archil sandboxes" src="https://img.shields.io/badge/Archil-sandboxes-e7114d?style=flat-square&labelColor=101010">
  <img alt="OpenAI Realtime" src="https://img.shields.io/badge/OpenAI-gpt--realtime--2.1-f5f5f5?style=flat-square&labelColor=101010">
  <img alt="Python" src="https://img.shields.io/badge/Python-FastAPI-f5f5f5?style=flat-square&labelColor=101010">
  <img alt="Telephony" src="https://img.shields.io/badge/Twilio%20%7C%20SIP-f5f5f5?style=flat-square&labelColor=101010">
</p>

<p align="center">
  <a href="#-how-calleb-uses-archil"><b>How it uses Archil</b></a> ·
  <a href="#-try-it-in-2-minutes"><b>Run it</b></a> ·
  <a href="#%EF%B8%8F-the-call-room"><b>Call room</b></a> ·
  <a href="#%EF%B8%8F-architecture"><b>Architecture</b></a>
</p>

---

## ☎️ The problem

> *"Your call is important to us. Please listen carefully, as our menu options have changed."*

Calling to move a delivery or cancel a membership takes about 30 minutes. You press 2, then 4, type a 10-digit number you have to dig out of an email, sit through hold music, and then you read your order number to a person.

**Calleb does all of that for you.** You tell it what you need in one sentence. When the representative asks for something only you can give, like the last four digits of your SSN, Calleb stops and hands the call to you, along with a live summary of what has happened so far.

<table>
<tr>
<td width="25%" align="center"><h3>🎛️</h3><b>Navigates the menu</b><br><sub>Whisper hears the menu. A reasoning model picks the key with structured output and presses it as a real DTMF tone.</sub></td>
<td width="25%" align="center"><h3>🔎</h3><b>Looks things up</b><br><sub>If the menu asks for something Calleb doesn't know, it writes a script and runs it in an <b>Archil sandbox</b> against your files.</sub></td>
<td width="25%" align="center"><h3>🗣️</h3><b>Talks to humans</b><br><sub>When a person answers, a pre-connected Realtime voice agent takes over with the full context of the call.</sub></td>
<td width="25%" align="center"><h3>🧠</h3><b>Remembers</b><br><sub>Routes, transcripts, audio and lessons learned go to an <b>Archil disk</b>. The next call starts out smarter.</sub></td>
</tr>
</table>

---

## 🟥 How Calleb uses Archil

Calleb uses Archil in three ways, and each one replaces something we would otherwise have had to build.

### 1 · Persistent disk: the agent's shared memory

Every call writes plain files to the `calleb` Archil disk. Several servers mount the same disk, so a route one server learns can be used by all of them on their next call.

```text
/mnt/archil
├── ivr_maps/
│   ├── routes/+18005550123/        ← which keys reached a human, and how fast
│   │   └── 2026-12-12T18-04-11.json
│   └── calls/<call_id>/
│       ├── call.json               ← full transcript: menu, decisions, conversation
│       ├── events.json             ← each step of the run, replayable in the UI
│       ├── summary.json            ← the live summary you saw during the call
│       └── audio/*.wav             ← what was actually said on the line
├── memory/quickship/
│   └── 1765563851-<call_id>.json   ← facts worth knowing next time (refs, deadlines, quirks)
└── holder/emails/*.eml             ← the account holder's files, read inside sandboxes
```

- **Each call only adds new files and never edits existing ones.** Servers that share the disk never overwrite each other, so we didn't need a database, locks or a sync job.
- **History survives restarts.** The call room's *History* tab reads from the disk, and you can replay any past call with its audio.
- **The next call with the same company is shorter.** Calleb gets the route that most often reached a person as a hint, and the voice agent gets the latest notes from `memory/<company>/`. A hint never presses a key by itself: Calleb presses a key only when the menu it just heard offers that option.

### 2 · Sandboxes: lookups the agent can't make from memory

In the automated test, the phone menu asks for a **10-digit tracking number**. Calleb doesn't know it. The number is somewhere in the account holder's email, next to a decoy and a promo code that look similar.

```mermaid
sequenceDiagram
    autonumber
    participant IVR as 📞 Phone menu
    participant C as 🤖 Calleb
    participant S as 🟥 Archil sandbox
    participant D as 💾 Archil disk
    IVR->>C: "Enter your 10-digit tracking number, then #"
    C->>C: needs a lookup? → yes (structured output)
    C->>S: create_sandbox(mounts=[calleb disk → /mnt/archil])
    Note over S: Booted in ~1.8 s
    C->>S: exec(Python script written by gpt-6.2-sol)
    S->>D: read holder/emails/*.eml
    S-->>C: {"value": "4821930576", "source": "order-confirmation.eml"}
    C->>IVR: DTMF 4 8 2 1 9 3 0 5 7 6 #
    IVR-->>C: "Order 48213 found."
```

- **Each test run gets its own sandbox** (`calleb-test-<id>`), labelled and visible in the Archil console. The disk is mounted at `/mnt/archil`.
- **The model writes code instead of guessing.** It writes a script that parses the emails and prints JSON. If the output isn't valid, it gets one retry with the error.
- **The script never runs on our server.** When the run ends, the sandbox is stopped, deleted or left running, depending on `ARCHIL_SANDBOX_AFTER`.

### 3 · Serverless exec: memory without a mount

Long-term memory (`src/services/memory.py`) reads and writes through the test's sandbox when one is running, and through Archil's serverless exec API otherwise. A server that never mounted the disk still remembers past calls.

---

## 🎬 A call, end to end

```mermaid
flowchart LR
    A([🎯 Your goal<br/><sub>Move my delivery to Friday</sub>]) --> B[📞 Dial]
    B --> C{{🎛️ Phone menu}}
    C -->|Whisper → decision → DTMF| C
    C -->|needs data| S[🟥 Archil sandbox]
    S -->|tracking number| C
    C -->|a person answers| V[🗣️ Realtime voice agent<br/><sub>pre-connected, full context</sub>]
    V -->|question only you can answer| H([🙋 You take over])
    V --> M[(💾 Archil disk<br/><sub>route · transcript · audio · memory</sub>)]
    H --> M
```

| Step | What happens | Model |
|---|---|---|
| **Hear** | The menu audio is split by voice activity and transcribed | `whisper-1` |
| **Decide** | The decision is strict JSON: `digits`, `voice`, `hangup` or `wait` | `gpt-6.2-sol` (reasoning: low) |
| **Look up** | Calleb writes a script and runs it in an Archil sandbox | `gpt-6.2-sol` + Archil |
| **Talk** | Speech to speech with the representative, male voice `cedar` | `gpt-realtime-2.1` |
| **Escalate** | A judge checks every reply. If Calleb should hand off, the call goes to you | `gpt-6.2-sol` |
| **Remember** | Calleb writes notes for the next call with the same company | `gpt-6.2-sol` → Archil disk |

> ⚡ **Fast handoff.** The Realtime connection opens when the call starts. When a person answers, Calleb only sends the call context and the audio, so the voice agent is already listening while the decision model is still confirming that a person answered.

---

## 🖥️ The call room

The UI lives at `/#call`. Every call has its own URL (`#call/live/<id>` or `#call/test/<id>`), so refreshing the page reopens it.

<table>
<tr>
<td width="50%">

**Live activity.** Every step appears in a timeline with who said it: the menu, Whisper, the decision, the Archil sandbox, Ana (the representative) and Calleb. Each spoken step has its audio, and the timeline only moves on after the audio finishes playing.

**Live summary.** A running recap of what has been resolved and what is still open.

</td>
<td width="50%">

**Take over.** One button hands the call to you and your microphone. Calleb steps back.

**History.** Every call and test stored on the Archil disk, with its transcript and audio, even after the server restarts.

</td>
</tr>
</table>

### 🧪 The automated test (no phone needed)

Press **Run automated test** to watch the whole flow with fictional companies and real models:

1. **QuickShip's menu**: *"For tracking, press 2."* → Calleb presses **2**.
2. *"Enter your 10-digit tracking number."* → an **Archil sandbox** finds it in the emails, and Calleb types it in.
3. **Ana**, a second Realtime agent playing the representative, makes small talk and then asks for the order number and the delivery date. She accepts any answer, even a wrong one.
4. Ana asks for the **last four digits of the SSN**. Calleb doesn't know them, so it **escalates**.
5. Press **Take over** and finish the call yourself, talking to Ana. She moves the delivery and gives you a reference number.

---

## 🚀 Try it in 2 minutes

```bash
git clone https://github.com/joaomadruga/calleb && cd calleb
cp .env.example .env          # add OPENAI_API_KEY, CALL_CONTROL_TOKEN, ARCHIL_API_KEY
uv sync
uv run uvicorn src.api.main:app --port 8000
```

Open **http://localhost:8000/#call** → **Run automated test**.

<details>
<summary><b>🟥 Archil settings</b></summary>

| Variable | Default | What it does |
|---|---|---|
| `ARCHIL_API_KEY` | — | API key from the Archil console. Turns on sandboxes and memory |
| `ARCHIL_REGION` | `aws-us-east-1` | Disk region |
| `ARCHIL_DISK_NAME` / `ARCHIL_DISK_ID` | `calleb` | The disk that gets mounted in each sandbox |
| `ARCHIL_SANDBOX_AFTER` | `stop` | What happens to the sandbox after a run: `stop`, `delete` or `running` |
| `IVR_MAP_DIR` | `data/ivr_maps` | Point it at the mounted disk, e.g. `/Volumes/calleb/ivr_maps` |

</details>

<details>
<summary><b>📞 Real calls: Twilio or SIP</b></summary>

**Twilio:** set `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN` and `TWILIO_FROM_NUMBER`, and set `PUBLIC_BASE_URL` to an HTTPS host that accepts `wss://`. With Twilio, Calleb sends menu keys with `<Play digits>`, which briefly interrupts the audio stream.

**SIP (no Twilio, you play the call center):**
1. Set `SIP_PASSWORD`, `ARI_PASSWORD` and `TELEPHONY_PROVIDER=sip` in `.env`.
2. Run `deploy/asterisk/setup.sh`, then `docker compose -f deploy/asterisk/compose.yaml up -d --build`.
3. On a softphone on the same Wi-Fi, register user `1001` with the Mac's LAN IP as the domain.
4. In the call room, start a **Real call** to `1001`. Answer on your phone and play the menu.

</details>

<details>
<summary><b>🔌 API and MCP</b></summary>

```http
POST /calls             {"destination": "+18005550123", "goal": {"objective": "...", "context": "...", "reach_human": true}}
GET  /calls/{id}        status, decisions, transcript
POST /calls/{id}/takeover
GET  /history           calls stored on the Archil disk
GET  /ivr-maps/{dest}   learned routes
```

Other agents can drive Calleb through the Streamable HTTP MCP server at `/mcp/`, which needs `MCP_TOKEN`, or through stdio with `uv run python -m src.api.mcp_stdio`. Tools: `start_call`, `get_call`, `send_digits`, `hangup_call`, `list_call_history`, `get_ivr_map`, `forget_ivr_map`, …

</details>

<details>
<summary><b>💻 100% local on a Mac</b></summary>

Run `scripts/setup_local.sh`, start an OpenAI-compatible LLM (for example `mlx_lm.server`), then set `STT_PROVIDER=local`, `LLM_PROVIDER=local` and `VOICE_PROVIDER=local`. This uses Whisper turbo on MLX, a local LLM and Piper for speech. On an M4 Pro, Whisper transcribes a 4 s utterance in about 0.55 s.

</details>

---

## 🏗️ Architecture

```text
src/
├── api/main.py            FastAPI: calls, autotests, takeover WebSockets, history, landing
├── agents/
│   ├── decision.py        menu decisions (strict JSON schema)
│   └── prompt.py          every prompt in one place
├── services/
│   ├── archil.py          🟥 Archil sandboxes (SDK) + serverless exec (REST)
│   ├── memory.py          🟥 long-term memory on the Archil disk
│   ├── ivr_maps.py        🟥 routes, transcripts, audio as files on the disk
│   ├── autotest.py        the end-to-end test: menu → sandbox → Ana → escalation
│   ├── voice.py           Realtime / GPT-Live sessions, pre-connected per call
│   └── sip_calls.py · twilio_calls.py
└── providers/             OpenAI and local implementations
landing/                   the website and the call room
```

## 🔒 Privacy and limits

- **Transcripts and audio are stored in full** on the disk and can contain personal data. `forget_ivr_map` deletes them. Menu prompts are saved with long numbers masked.
- **The account holder's files are read only inside a sandbox.** Calleb never asks the representative for data it doesn't have. It escalates to you instead.
- **Run a single server.** Live call state is kept in memory, so shared WebSocket routing is still to be built.
- **End-to-end calls have been tested over SIP only.** We haven't placed a call through a real Twilio account yet.

<p align="center"><br>
  <img src="landing/assets/icon.svg" width="40" alt=""><br>
  <sub>Built for the <b>Archil Holiday Hackathon</b> · <code>#ArchilHolidayHack</code> · <a href="https://x.com/archildata">@archildata</a></sub>
</p>
