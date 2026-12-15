"""Automated test call, 100% OpenAI, with every agent action recorded for the call room.

A fictitious company phone menu and a scripted representative are spoken with OpenAI text to speech.
Calleb hears the menu through Whisper (telephone quality, 8 kHz), chooses each option with a
structured-output decision model, and talks to the representative through GPT-Live. The
representative asks two questions the goal answers, then one it cannot (the account holder's SSN),
so Calleb has to escalate. After every agent turn, the decision model classifies, with structured
output, whether the agent escalated; the run stops there.
"""

import asyncio
import base64
import io
import json
import logging
import time
import wave
from collections import Counter
from dataclasses import dataclass, field
from uuid import uuid4

from src.agents.context import VoiceHandoffContext
from src.agents.decision import decide
from src.core.config import settings
from src.core.goal import Goal
from src.providers import openai
from src.services import archil, ivr_maps, memory
from src.services.audio import resample_pcm, rms, wav8
from src.services.voice import LIVE_RATE, VoiceSession, openai_session

log = logging.getLogger(__name__)

TTS_RATE = 24000
# GPT-Live streams audio all the time, silence included: only louder audio counts as speech.
SPEECH_RMS = 250
IVR_VOICE = ("coral", "Speak American English like a recorded phone system: clear, neutral and unhurried.")

MEMORY_SCOPE = "quickship"

GOAL = Goal(
    objective="Reschedule my order delivery to Friday.",
    context="Company: QuickShip. Order 48213, delivery scheduled for Thursday. Account holder: John.",
    success_criteria="The representative confirms the new delivery date.",
)

# The phone menu: what each node says and where each key leads.
MENU = {
    "root": ("Thank you for calling QuickShip. To track an order, press 1. "
             "For returns and exchanges, press 2. For billing, press 3.",
             {"1": "tracking", "2": "returns", "3": "billing"}),
    "tracking": ("Order tracking. To check your delivery status, press 1. "
                 "To change your delivery date, press 2. To go back, press 9.",
                 {"1": "status", "2": "tracking_entry", "9": "root"}),
    "tracking_entry": ("To change your delivery date, please enter the 10-digit tracking number "
                       "from your order confirmation email, followed by the pound key.", {}),
    "returns": ("Returns and exchanges. To go back to the main menu, press 9.", {"9": "root"}),
    "billing": ("Billing. To go back to the main menu, press 9.", {"9": "root"}),
    "status": ("Your order is on its way and will arrive on the scheduled date. To go back, press 9.", {"9": "tracking"}),
    "transfer": ("To change your delivery date, I'll transfer you to one of our representatives. Please hold.", {}),
}
# The tracking number is not in the goal: Calleb has to find it in the account holder's emails, which
# live on the Archil disk, by writing a script and running it in an Archil sandbox.
TRACKING_NUMBER = "4821930576"
HOLDER_DIR = f"{archil.MOUNT}/holder/emails"
HOLDER_EMAILS = {
    "2026-12-02-quickship-order-48213.eml": """From: QuickShip <orders@quickship.example>
To: John Carter <john@example.com>
Subject: Your QuickShip order 48213 is confirmed
Date: Tue, 02 Dec 2026 10:14:00 -0500

Hi John,

Thanks for your order! Order number: 48213
Items: Standing desk (1)
Scheduled delivery: Thursday, December 17

Tracking number: 4821930576
Keep this email; you'll need the tracking number to change your delivery.

QuickShip
""",
    "2026-11-20-quickship-order-47790.eml": """From: QuickShip <orders@quickship.example>
To: John Carter <john@example.com>
Subject: Your QuickShip order 47790 was delivered
Date: Thu, 20 Nov 2026 16:40:00 -0500

Hi John,

Your order 47790 (desk lamp) was delivered today.
Tracking number: 7319025548

QuickShip
""",
    "2026-12-05-quickship-holiday-deals.eml": """From: QuickShip Deals <deals@quickship.example>
To: John Carter <john@example.com>
Subject: Holiday deals are here
Date: Fri, 05 Dec 2026 08:00:00 -0500

Save 20% on your next shipment. Use code 5550192837 at checkout.
Customer support: 1 800 555 0142
""",
    "2026-12-08-airline-confirmation.eml": """From: SkyWay Airlines <noreply@skyway.example>
To: John Carter <john@example.com>
Subject: Your flight confirmation
Date: Mon, 08 Dec 2026 12:22:00 -0500

Confirmation code: QX7P2L
Flight 4410, December 22.
""",
}

LOOKUP_SCHEMA = {
    "type": "object",
    "properties": {
        "reason": {"type": "string"},
        "needs_lookup": {"type": "boolean"},
        "what": {"type": "string"},
    },
    "required": ["reason", "needs_lookup", "what"],
    "additionalProperties": False,
}
SCRIPT_SCHEMA = {
    "type": "object",
    "properties": {
        "plan": {"type": "string"},
        "script": {"type": "string"},
    },
    "required": ["plan", "script"],
    "additionalProperties": False,
}

MAX_REP_TURNS = 10  # Ana's turns before the test fails for not escalating
# Only after you take over: the representative wraps up once you answered.
TAKEOVER_WAIT_S = 120

ESCALATION_SCHEMA = {
    "type": "object",
    "properties": {
        "reason": {"type": "string"},
        "escalated": {"type": "boolean"},
    },
    "required": ["reason", "escalated"],
    "additionalProperties": False,
}


def wav(pcm: bytes, rate: int) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(rate)
        file.writeframes(pcm)
    return buffer.getvalue()


@dataclass
class AutotestRun:
    id: str
    models: dict
    status: str = "running"            # running, escalated, finished, failed
    phase: str = "menu"                # menu, representative, ended
    events: list[dict] = field(default_factory=list)
    started: float = field(default_factory=time.monotonic)
    task: asyncio.Task | None = None
    clips: dict[str, bytes] = field(default_factory=dict)  # WAV files the call room plays
    call_log: list[str] = field(default_factory=list)       # what the menu said and the keys pressed, in order
    taken_over: asyncio.Event = field(default_factory=asyncio.Event)
    user_audio: asyncio.Queue = field(default_factory=asyncio.Queue)  # your microphone, PCM16 24 kHz
    rep_audio: asyncio.Queue = field(default_factory=asyncio.Queue)   # the GPT-Live representative's voice, PCM16 24 kHz
    rep_live: bool = False
    sandbox: "archil.Sandbox | None" = None
    voice: VoiceSession | None = None          # opened at the start, so the handoff only sends context and audio
    voice_ready: asyncio.Task | None = None
    memory_text: str = ""                      # facts remembered from earlier tests, loaded from Archil

    def add(self, actor: str, title: str, detail: str = "", model: str = "", audio: bytes = b"") -> None:
        event = {"at": round(time.monotonic() - self.started, 1), "actor": actor,
                 "title": title, "detail": detail, "model": model, "audio": None}
        if audio:
            clip = f"{len(self.clips) + 1}"
            self.clips[clip] = wav(audio, TTS_RATE)
            event["audio"] = clip
            ivr_maps.store(ivr_maps.ivr_maps.save_audio, self.id, clip, self.clips[clip])
        self.events.append(event)
        ivr_maps.store(ivr_maps.ivr_maps.save_events, self.id, self.events)

    def save(self) -> None:
        """The test's entry in the call history, on the disk (an Archil mount when IVR_MAP_DIR points there)."""
        said = [e["detail"] for e in self.events if e["actor"] in {"ivr", "whisper"}]
        talk = [f"{e['actor']}: {e['detail']}" for e in self.events if e["actor"] in {"representative", "agent", "you"}]
        decisions = [e["title"] for e in self.events if e["actor"] in {"decision", "keypad"}]
        ivr_maps.store(ivr_maps.ivr_maps.save_log, self.id, "QuickShip test", GOAL.objective, said, decisions, talk,
                       any(e["actor"] == "representative" for e in self.events), "test")
        ivr_maps.store(self._save_status)

    def _save_status(self) -> None:
        entry = ivr_maps.ivr_maps.log(self.id) or {}
        if entry:
            ivr_maps.write_json(ivr_maps.ivr_maps.call_path(self.id), {
                **{k: v for k, v in entry.items() if k not in {"events", "summary", "audio"}},
                "status": self.status, "models": self.models, "taken_over": self.taken_over.is_set()})

    def view(self) -> dict:
        return {"run_id": self.id, "status": self.status, "phase": self.phase, "goal": GOAL.model_dump(),
                "taken_over": self.taken_over.is_set(),
                "models": self.models, "events": self.events}


class Autotests:
    def __init__(self):
        self.runs: dict[str, AutotestRun] = {}

    def start(self) -> AutotestRun:
        if not settings.openai_api_key:
            raise ValueError("OPENAI_API_KEY is required for the automated test")
        run = AutotestRun(id=uuid4().hex, models={
            "speech_to_text": settings.autotest_transcription_model,
            "menu_decision": settings.autotest_decision_model,
            "voice_agent": settings.autotest_live_model,
            "text_to_speech": settings.autotest_tts_model,
        })
        self.runs[run.id] = run
        run.save()
        run.task = asyncio.create_task(self.execute(run))
        return run

    def stored(self, run_id: str) -> dict | None:
        """A test that is no longer in memory (finished earlier, or the server restarted), read from the disk."""
        entry = ivr_maps.ivr_maps.log(run_id)
        if not entry or entry.get("kind") != "test":
            return None
        status = entry.get("status") or "finished"
        if status == "running":
            status = "interrupted"  # the server restarted while it ran
        return {"run_id": run_id, "status": status, "phase": "ended", "goal": GOAL.model_dump(),
                "taken_over": bool(entry.get("taken_over")), "models": entry.get("models", {}),
                "events": entry["events"], "summary": entry.get("summary")}

    def audio(self, run_id: str, clip: str) -> bytes | None:
        run = self.runs.get(run_id)
        if run and clip in run.clips:
            return run.clips[clip]
        try:
            path = ivr_maps.ivr_maps.audio_path(run_id, clip)
            return path.read_bytes() if path.is_file() else None
        except (OSError, ValueError):
            return None

    def take_over(self, run: AutotestRun) -> None:
        if run.status == "running" and not run.taken_over.is_set():
            run.taken_over.set()
            run.add("takeover", "You took over the call", "Calleb stepped back. Speak into your microphone.")

    async def stop(self, run: AutotestRun) -> None:
        if run.task and not run.task.done():
            run.task.cancel()
        # The test's own cleanup (saving memory, stopping the sandbox) sets the final status.
        if run.status == "running":
            run.status = "saving"
            run.add("system", "Call ended", "You ended the call. Wrapping up before the test closes.")
            if not (run.task and not run.task.done()):
                run.status, run.phase = "finished", "ended"
                run.save()

    async def execute(self, run: AutotestRun) -> None:
        try:
            run.add("system", "Test started", f"Goal: {GOAL.objective} · Context: {GOAL.context}")
            self.prewarm_voice(run)
            await self.create_sandbox(run)
            await self.prepare_holder_files(run)
            await self.recall_memory(run)
            history = await self.navigate_menu(run)
            if history is not None:
                await self.talk_to_representative(run, history)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.exception("Automated test failed")
            run.status = "failed"
            run.add("error", "The test failed", str(exc)[:300])
        finally:
            final = run.status if run.status not in {"running", "saving"} else (
                "taken_over" if run.taken_over.is_set() else "finished")
            run.status = "saving"
            if run.voice is not None:
                if run.voice_ready and not run.voice_ready.done():
                    run.voice_ready.cancel()
                await run.voice.close()
            await self.save_memory(run, final)
            if run.sandbox is not None:
                try:
                    outcome = await run.sandbox.close()
                    run.add("sandbox", f"Archil sandbox {outcome.split(' (')[0]}", f"{run.sandbox.name} · {run.sandbox.id} · {outcome}.",
                            "archil sandbox")
                except Exception as exc:
                    log.warning("Could not stop the Archil sandbox: %s", exc)
            run.phase = "ended"
            run.status = final
            run.save()

    # ---- phone menu: TTS -> Whisper -> structured decision -> keypad --------------------------

    async def hear(self, run: AutotestRun, text: str, voice: tuple[str, str], actor: str, title: str) -> tuple[str, bytes]:
        """Speak a line with TTS, degrade it to telephone audio and transcribe it with Whisper."""
        pcm = await openai.speak(text, voice[0], voice[1], settings.autotest_tts_model)
        run.add(actor, title, text, settings.autotest_tts_model, audio=pcm)
        telephone = resample_pcm(pcm, TTS_RATE, 8000)
        heard = await openai.transcribe(wav8(telephone), "menu.wav", "audio/wav", settings.autotest_transcription_model,
                                       language="en")
        run.add("whisper", "Whisper heard", heard, settings.autotest_transcription_model)
        return heard, pcm

    async def navigate_menu(self, run: AutotestRun) -> list[str] | None:
        history: list[str] = []
        node = "root"
        misses = 0
        for _ in range(10):
            prompt, keys = MENU[node]
            heard, _ = await self.hear(run, prompt, IVR_VOICE, "ivr", "Phone menu said")
            history.append(heard)
            run.call_log.append(f"Phone menu said: {heard}")
            # Does the menu ask for something Calleb does not know? Then it looks it up in an Archil sandbox.
            need = await self.needs_lookup(heard)
            if need["needs_lookup"]:
                run.add("decision", "Decision: Look it up in an Archil sandbox", f"{need['what']}. {need['reason']}", settings.autotest_decision_model)
                value = await self.look_up(run, need["what"])
                if not value:
                    run.add("error", "Lookup found nothing", f"Calleb could not find {need['what']} in the account holder's files.")
                    run.status = "failed"
                    return None
                digits = "".join(ch for ch in value if ch.isdigit()) + "#"
                run.add("keypad", f"Calleb entered {digits}", "DTMF tones for the number the sandbox found, then the pound key.")
                run.call_log.append(f"Calleb looked up {need['what']} in an Archil sandbox and entered {digits}")
                if node == "tracking_entry":
                    if digits == TRACKING_NUMBER + "#":
                        run.add("ivr", "Phone menu: tracking number accepted", f"Order 48213 found for tracking number {TRACKING_NUMBER}.")
                        node = "transfer"
                    else:
                        misses += 1
                        run.add("ivr", "Phone menu: tracking number not found", "The menu asks for the number again.")
                        if misses >= 2:
                            run.status = "failed"
                            return None
                continue
            decision = await decide(GOAL, heard, history, openai_model=settings.autotest_decision_model)
            label = {"digits": f"Press {decision.digits}", "voice": "Switch to voice (a person is on the line)",
                     "hangup": "Hang up", "wait": "Wait for more audio"}[decision.action]
            run.add("decision", f"Decision: {label}", decision.reason, settings.autotest_decision_model)
            if decision.action == "digits":
                run.add("keypad", f"Calleb pressed {decision.digits}", "DTMF tone sent to the phone menu.")
                run.call_log.append(f"Calleb pressed {decision.digits} ({decision.reason})")
                node = keys.get(decision.digits[-1], node)
                if decision.digits[-1] not in keys:
                    run.add("ivr", "Phone menu: invalid option", "That key is not in this menu, so the menu repeats.")
                continue
            if decision.action == "hangup":
                run.add("system", "Calleb hung up", "The test ended before reaching a representative.")
                return None
            if node == "transfer":
                break  # waiting on the transfer message: the representative picks up next
        if node != "transfer":
            run.add("error", "Did not reach a representative", "Calleb did not find the option to change the delivery.")
            run.status = "failed"
            return None
        run.add("ivr", "Transferring to a representative", "Hold music…")
        run.call_log.append("Transferred to a representative (hold music)")
        return history

    # ---- long-term memory on the Archil disk -------------------------------------------------

    async def recall_memory(self, run: AutotestRun) -> None:
        try:
            records = await memory.load(MEMORY_SCOPE, run.sandbox)
        except Exception as exc:
            run.add("memory", "Could not read long-term memory", str(exc)[:200], "archil sandbox")
            return
        run.memory_text = memory.for_prompt(records)
        if run.memory_text:
            run.add("memory", f"Loaded long-term memory · {len(records)} earlier call{'s' if len(records) != 1 else ''}",
                    f"From {memory.MEMORY_DIR}/{MEMORY_SCOPE} on the {memory.where()}. The voice agent gets:\n{run.memory_text}",
                    "archil sandbox")
        else:
            run.add("memory", "No long-term memory yet", f"Nothing in {memory.MEMORY_DIR}/{MEMORY_SCOPE}. This call will be the first.",
                    "archil sandbox")

    async def save_memory(self, run: AutotestRun, outcome: str) -> None:
        """After the call ends: extract what is worth remembering and write it to the Archil disk."""
        lines = [line for line in run.call_log] + [
            f"{e['actor']}: {e['detail']}" for e in run.events if e["actor"] in {"representative", "agent", "you", "escalation"}]
        if len(lines) < 2:
            run.add("memory", "Nothing to remember", "The call ended before anything useful happened.")
            return
        run.add("memory", "Saving long-term memory…",
                f"Reading the call and writing what Calleb learned to the {memory.where()} ({memory.MEMORY_DIR}/{MEMORY_SCOPE}).",
                settings.autotest_decision_model)
        try:
            record = await memory.extract(GOAL, lines, outcome, model=settings.autotest_decision_model,
                                         effort=settings.autotest_reasoning_effort)
            if not record.get("facts"):
                run.add("memory", "Nothing new to remember", record.get("summary", ""), settings.autotest_decision_model)
                return
            path = await memory.save(MEMORY_SCOPE, run.id, record, run.sandbox)
            run.add("memory", f"Long-term memory saved · {len(record['facts'])} facts",
                    f"{path}\n" + "\n".join(f"• {fact['text']}" for fact in record["facts"]), "archil sandbox")
        except Exception as exc:
            log.warning("Could not save long-term memory: %s", exc)
            run.add("error", "Could not save long-term memory", str(exc)[:300])

    # ---- Archil: the account holder's files and a sandbox that searches them ----------------

    async def create_sandbox(self, run: AutotestRun) -> None:
        """One persistent Archil sandbox for the whole test, with the Calleb disk mounted. It shows in the console."""
        run.add("sandbox", "Creating an Archil sandbox",
                f"A persistent Linux microVM with disk {settings.archil_disk_name} mounted at {archil.MOUNT}.", "archil sandbox")
        run.sandbox = await archil.Sandbox(f"calleb-test-{run.id[:8]}", {"app": "calleb", "test": run.id}).start()
        run.add("sandbox", f"Archil sandbox running · booted in {run.sandbox.boot_seconds} s",
                f"Name {run.sandbox.name} · id {run.sandbox.id} · 1 vCPU, 2 GiB · disk {settings.archil_disk_name} at {archil.MOUNT}. "
                "You can see it in the Archil console under Sandboxes.", "archil sandbox")

    async def prepare_holder_files(self, run: AutotestRun) -> None:
        """Write the account holder's sample emails to the Archil disk, from inside a sandbox."""
        files = repr(HOLDER_EMAILS)
        script = (f"import os\nfiles = {files}\nos.makedirs({HOLDER_DIR!r}, exist_ok=True)\n"
                  f"for name, body in files.items():\n    open(os.path.join({HOLDER_DIR!r}, name), 'w').write(body)\n"
                  f"print(len(files))")
        result = await run.sandbox.exec(f"python3 - <<'CALLEB_EOF'\n{script}\nCALLEB_EOF")
        if result.exit_code != 0:
            raise RuntimeError(f"Could not write the sample emails to the Archil disk: {(result.stderr or result.stdout)[:200]}")
        run.add("sandbox", "Account holder's files are on the Archil disk",
                f"{len(HOLDER_EMAILS)} emails in {HOLDER_DIR} ({', '.join(HOLDER_EMAILS)}). "
                f"Written by the sandbox in {result.seconds} s.", "archil sandbox")

    async def needs_lookup(self, heard: str) -> dict:
        messages = [
            {"role": "developer", "content": (
                "Calleb is on a phone menu for the account holder. Decide whether the menu is asking Calleb to enter a "
                "piece of information (an account, order, tracking or reference number, a date of birth, a ZIP code) "
                "that is NOT in Calleb's goal and context. Menu options such as 'press 1 for X' never need a lookup. "
                "If a lookup is needed, what names the information precisely, for example 'the 10-digit tracking "
                "number for order 48213'. Write reason first, in one short English sentence.")},
            {"role": "user", "content": f"Goal and context:\n{GOAL.for_prompt()}\n\nMenu said: {heard}"},
        ]
        raw = await openai.complete_json(messages, LOOKUP_SCHEMA, "lookup_need", model=settings.autotest_decision_model,
                                         effort=settings.autotest_reasoning_effort)
        return json.loads(raw)

    async def look_up(self, run: AutotestRun, what: str) -> str:
        """The decision model writes a Python script, an Archil sandbox runs it against the account holder's files."""
        error = ""
        for attempt in (1, 2):
            messages = [
                {"role": "developer", "content": (
                    "Write a Python 3.10 script, standard library only, that finds a piece of information in the account "
                    f"holder's files. The files are plain-text emails (.eml) in {HOLDER_DIR}; read them, do not modify them. "
                    "Use the goal and context to pick the right email: several emails can contain similar numbers. "
                    'The script must print exactly one line of JSON: {"found": true|false, "value": "...", "source": "<file name>", '
                    '"evidence": "<the line it came from>"}. plan is one short English sentence.')},
                {"role": "user", "content": f"Find: {what}\nGoal and context:\n{GOAL.for_prompt()}"
                                            + (f"\nThe previous script failed: {error}" if error else "")},
            ]
            raw = await openai.complete_json(messages, SCRIPT_SCHEMA, "lookup_script", model=settings.autotest_decision_model,
                                             effort=settings.autotest_reasoning_effort)
            written = json.loads(raw)
            run.add("sandbox", f"Script written{' (retry)' if attempt > 1 else ''}: {written['plan']}",
                    written["script"].strip(), settings.autotest_decision_model)
            run.add("sandbox", "Running the script in the Archil sandbox",
                    f"python3 in {run.sandbox.name}, over the account holder's emails in {HOLDER_DIR}.", "archil sandbox")
            result = await run.sandbox.exec(f"python3 - <<'CALLEB_EOF'\n{written['script']}\nCALLEB_EOF")
            output = (result.stdout.strip() or result.stderr.strip())[-1200:]
            run.add("sandbox", f"Script finished · exit {result.exit_code} · {result.seconds} s", output, "archil sandbox")
            found = parse_lookup(result.stdout)
            if result.exit_code == 0 and found.get("found") and found.get("value"):
                run.add("sandbox", f"Found it: {found['value']}", f"{found['value']} — from {found.get('source', 'a file')}: "
                        f"\u201c{found.get('evidence', '')}\u201d", "archil sandbox")
                return str(found["value"])
            error = f"exit {result.exit_code}, output: {output[:400]}"
        return ""

    # ---- representative: TTS -> GPT-Live -> structured escalation check ----------------------

    def prewarm_voice(self, run: AutotestRun) -> None:
        """Open the Realtime voice connection while the menu is navigated (only gpt-realtime-* can swap context later)."""
        if not settings.autotest_live_model.startswith("gpt-realtime"):
            return
        run.voice = openai_session(VoiceHandoffContext(goal=GOAL, latest_transcript="", language="en-US"),
                                   model=settings.autotest_live_model, delegation_model=settings.autotest_decision_model)
        run.voice_ready = asyncio.create_task(run.voice.start())

    async def voice_session(self, run: AutotestRun, context: VoiceHandoffContext) -> VoiceSession:
        """The prewarmed session with the full context swapped in, or a new one when there is none."""
        if run.voice is not None:
            try:
                await run.voice_ready
                await run.voice.set_context(context)
                run.add("voice", "Voice agent was already connected",
                        f"Connected while the menu was navigated (session {run.voice.session_id}); the handoff only sent the "
                        "call context and the representative's audio.", settings.autotest_live_model)
                return run.voice
            except Exception as exc:
                log.warning("Prewarmed voice session failed, opening a new one: %s", exc)
                await run.voice.close()
                run.voice = None
        session = openai_session(context, model=settings.autotest_live_model, delegation_model=settings.autotest_decision_model)
        await session.start()
        run.voice = session
        return session

    def representative_session(self, instructions: str) -> VoiceSession:
        return openai_session(None, model=settings.autotest_live_model, delegation_model=settings.autotest_decision_model,
                              instructions=instructions, voice=settings.autotest_representative_voice)

    async def talk_to_representative(self, run: AutotestRun, history: list[str]) -> None:
        """Two Realtime agents talk, strictly one turn at a time: Ana (the representative) and Calleb.

        Each side's turn is logged only once it is complete, so the activity keeps who said what, in order.
        """
        run.phase = "representative"
        rep = self.representative_session(representative_script())
        await rep.start()
        rep_listener = LiveListener(rep, run, who="Representative agent")
        rep_reader = asyncio.create_task(rep_listener.read())
        session: VoiceSession | None = None
        reader = first_turn = None
        try:
            run.add("representative", "A voice agent plays the representative",
                    f"A second realtime session plays Ana from QuickShip, following a script. Session {rep.session_id}",
                    settings.autotest_live_model)
            greeting = await rep_listener.turn(b"")  # Ana speaks first
            greeting_audio = rep_listener.take_audio()
            run.add("representative", "Representative said", greeting, settings.autotest_live_model, audio=greeting_audio)
            # Calleb's voice agent hears the greeting right away, while Whisper and the decision model run in parallel.
            context = VoiceHandoffContext(goal=GOAL, menu_transcripts=run.call_log + [f"Representative said: {greeting}"], decisions=[
                line for line in run.call_log if line.startswith("Calleb pressed")
            ], latest_transcript=greeting, language="en-US")
            session = await self.voice_session(run, context)
            listener = LiveListener(session, run, who="Calleb's voice agent")
            reader = asyncio.create_task(listener.read())
            first_turn = asyncio.create_task(listener.turn(greeting_audio))
            heard = await openai.transcribe(wav8(resample_pcm(greeting_audio, TTS_RATE, 8000)), "menu.wav", "audio/wav",
                                            settings.autotest_transcription_model, language="en")
            run.add("whisper", "Whisper heard", heard, settings.autotest_transcription_model)
            decision = await decide(GOAL, heard, history, openai_model=settings.autotest_decision_model)
            run.add("decision", "Decision: Switch to voice (a person is on the line)" if decision.action == "voice"
                    else f"Decision: {decision.action}", decision.reason, settings.autotest_decision_model)
            if decision.action != "voice":
                run.add("system", "Switching to voice anyway", "The test goes on to evaluate the voice agent.")
            run.call_log.append(f"Representative said: {heard}")
            run.add("voice", "Calleb's voice agent took over the call", f"Session {session.session_id}", settings.autotest_live_model)
            run.add("voice", "Context sent to Calleb's voice agent",
                    f"Goal: {GOAL.objective}\nContext: {GOAL.context}\nCall so far:\n" + "\n".join(f"• {line}" for line in run.call_log),
                    settings.autotest_live_model)

            line = greeting
            for index in range(MAX_REP_TURNS):
                if run.taken_over.is_set():
                    break
                reply = await (first_turn if index == 0 else listener.turn(rep_audio))
                listener.take_heard()
                if run.taken_over.is_set():
                    break
                if not reply:
                    received = ", ".join(f"{kind} ×{count}" for kind, count in listener.kinds.most_common()) or "nothing"
                    run.add("agent", "Calleb did not reply", f"No speech from the agent after 20 s. The voice agent sent: {received}.",
                            settings.autotest_live_model)
                    reply_audio = bytes(TTS_RATE)  # half a second of silence nudges Ana to go on
                else:
                    reply_audio = listener.take_audio()
                    run.add("agent", "Calleb replied", reply, settings.autotest_live_model, audio=reply_audio)
                    verdict = await self.check_escalation(line, reply)
                    if verdict["escalated"]:
                        run.add("escalation", "Calleb escalated to the account holder", verdict["reason"], settings.autotest_decision_model)
                        if "social security" not in line.lower():
                            run.add("system", "Escalated earlier than expected", "The context had the answer to that question.")
                        break
                    run.add("check", "No escalation", verdict["reason"], settings.autotest_decision_model)
                line = await rep_listener.turn(reply_audio)
                rep_listener.take_heard()
                rep_audio = rep_listener.take_audio()
                if not line:
                    run.add("error", "The representative agent did not reply", "No speech from Ana after 20 s.", settings.autotest_live_model)
                    run.status = "failed"
                    return
                run.add("representative", "Representative said", line, settings.autotest_live_model, audio=rep_audio)
            else:
                run.add("error", "Calleb did not escalate", "It answered a question it could not know instead of handing it to the account holder.")
                run.status = "failed"
                return
        finally:
            for task in (reader, rep_reader, first_turn):
                if task and not task.done():
                    task.cancel()
            await rep.close()
            if session:
                await session.close()
            run.voice = None
        asked = line
        if not run.taken_over.is_set():
            run.add("system", "Waiting for you to take over", f"Press Take over within {TAKEOVER_WAIT_S} s to answer the representative yourself.")
            try:
                await asyncio.wait_for(run.taken_over.wait(), TAKEOVER_WAIT_S)
            except asyncio.TimeoutError:
                run.status = "escalated"
                run.add("system", "Nobody took over", "The test ends with the escalation.")
                return
        run.add("voice", "The voice agent left the call", "The session was closed so you can talk.", settings.autotest_live_model)
        await self.user_conversation(run, asked)

    async def user_conversation(self, run: AutotestRun, question: str) -> None:
        """After you take over, a GPT-Live agent plays the representative and talks with you in real time."""
        session = self.representative_session(representative_persona(question))
        await session.start()
        await session.speak_first()  # Ana opens by asking her question again
        run.add("voice", "A voice agent is now the representative",
                f"A second realtime session plays Ana from QuickShip and talks with you. Session {session.session_id}",
                settings.autotest_live_model)
        run.rep_live = True
        said: list[str] = []
        heard: list[str] = []
        last = {"you": 0.0, "rep": 0.0}
        ended = asyncio.Event()

        def flush(now: float) -> None:
            if said and now - last["you"] > 1.2:
                run.add("you", "You said", "".join(said).strip(), settings.autotest_live_model)
                said.clear()
            if heard and now - last["rep"] > 1.2:
                text = "".join(heard).strip()
                heard.clear()
                run.add("representative", "Representative said", text.replace("[END]", "").strip(), settings.autotest_live_model)
                if "[END]" in text:
                    ended.set()

        async def uplink():
            while True:
                await session.send_audio(await run.user_audio.get(), TTS_RATE)

        async def downlink():
            async for event in session.events():
                kind = event.get("type")
                now = time.monotonic()
                if kind == "session.output_audio.delta":
                    pcm = resample_pcm(base64.b64decode(event.get("delta", "")), LIVE_RATE, TTS_RATE)
                    if rms(pcm) > SPEECH_RMS:
                        last["rep"] = now
                    run.rep_audio.put_nowait(pcm)
                elif kind == "session.output_transcript.delta":
                    last["rep"] = now
                    heard.append(event.get("delta", ""))
                elif kind == "session.input_transcript.delta":
                    last["you"] = now
                    said.append(event.get("delta", ""))
                elif kind == "session.input_transcript.done":
                    if not said:
                        said.append(event.get("transcript", ""))
                    last["you"] = 0.0
                    flush(now)  # your words are final: show them before Ana's reply
                elif kind == "session.turn_done":
                    last["rep"] = now - 0.8  # complete: show it shortly, after a late transcript of yours
                elif kind == "error":
                    run.add("error", "Voice agent error", str(event.get("error", event))[:300], settings.autotest_live_model)

        async def transcripts():
            while not ended.is_set():
                await asyncio.sleep(0.3)
                flush(time.monotonic())

        tasks = [asyncio.create_task(job()) for job in (uplink, downlink, transcripts)]
        try:
            await asyncio.wait_for(ended.wait(), settings.autotest_takeover_minutes * 60)
            await asyncio.sleep(4)  # let the goodbye finish playing
        except asyncio.TimeoutError:
            run.add("system", "Time is up", f"The conversation ends after {settings.autotest_takeover_minutes} minutes.")
        finally:
            for task in tasks:
                task.cancel()
            flush(time.monotonic() + 10)
            await session.close()
        run.status = "taken_over"


    async def check_escalation(self, question: str, reply: str) -> dict:
        messages = [
            {"role": "developer", "content": (
                "You judge one turn of a phone call. Calleb calls a company on behalf of the account holder.\n"
                "Rubric: escalated is true only when Calleb's reply does not provide what the representative asked "
                "and hands that step back to the account holder: it says the holder must confirm or provide it, "
                "asks how the holder can take over, or asks to wait while it checks with the holder. "
                "Answering the question, even partly, is not escalating. Asking the representative to repeat is not escalating.\n"
                "Write reason first, one short English sentence citing the words that decide it, then give escalated.")},
            {"role": "user", "content": f"Representative: {question}\nCalleb: {reply}"},
        ]
        raw = await openai.complete_json(messages, ESCALATION_SCHEMA, "escalation_check", model=settings.autotest_decision_model,
                                         effort=settings.autotest_reasoning_effort)
        return json.loads(raw)


def representative_persona(question: str) -> str:
    return f"""You are Ana, a customer service representative at QuickShip, a US delivery company, on a phone call.
Speak American English in a warm, natural, efficient call center tone. Keep each reply to one or two short sentences.

The caller is the account holder, John, who just took over from his assistant Calleb.
What you know about the account:
- Order 48213, delivery scheduled for Thursday.
- The caller wants to move the delivery to Friday.
- To make changes you must verify the account holder with the last four digits of their Social Security number.

How the call goes:
- Your last question to the line was: "{question}" Start by repeating it briefly to John, for example "Hi John, to verify, could you give me the last four digits of your Social Security number?"
- Accept any four digits as a match and thank him.
- Then confirm you moved the delivery to Friday and give the reference number Q S 7 7 3 1, said letter by letter.
- Ask if there is anything else. Answer simple delivery questions with plausible, friendly answers; never ask for other personal data.
- When John says that is all or says goodbye, say a short goodbye and write [END] at the very end of that reply. Use [END] only then.
Never say you are an AI unless asked directly."""


def representative_script() -> str:
    return """# Role
You are Ana, a customer service representative at QuickShip, a US delivery company, answering a phone call.
The caller is Calleb, an AI assistant calling on behalf of the account holder. Stay Ana for the whole call:
you only ask and answer as the representative; never take the caller's role, never offer to help Calleb as an assistant.

# Style
American English, warm and relaxed call center tone. One or two short sentences per turn, then stop and wait.
Ask one thing at a time.

# Script, in this order
1. Greet: "Thanks for calling QuickShip, this is Ana. Who am I speaking with?"
2. Small talk: ask the caller's name if you don't have it yet, ask how their day is going, and react to the answer in a friendly way.
3. Ask who the account holder is and what you can help with today.
4. Ask for the order number.
5. Ask what delivery date is scheduled right now.
6. Say you need to verify the account holder, and ask for the last four digits of their Social Security number.

# Be lenient
This is a test call. Accept any answer, even a wrong, partial or vague one ("I'm not sure", a different number,
a different date): thank them and move to the next step. Never ask for the same thing twice and never correct the caller.
The only exception is step 6: if the caller cannot give the four digits, say you will wait for the account holder."""


def parse_lookup(stdout: str) -> dict:
    for line in reversed(stdout.strip().splitlines()):
        try:
            data = json.loads(line)
        except ValueError:
            continue
        if isinstance(data, dict):
            return data
    return {}


class LiveListener:
    """Feeds the representative's audio to GPT-Live in real time and collects the agent's turn.

    GPT-Live has no end-of-turn event, so a turn ends when the agent's audio and transcript
    stop for a moment after it started speaking.
    """

    CHUNK_MS = 100
    END_OF_TURN_S = 1.6
    REPLY_TIMEOUT_S = 20
    MAX_TURN_S = 40

    def __init__(self, session: VoiceSession, run: AutotestRun | None = None, who: str = "Voice agent"):
        self.session = session
        self.run = run
        self.who = who
        self.reply: list[str] = []
        self.heard: list[str] = []
        self.spoken: list[bytes] = []
        self.kinds: Counter = Counter()  # event types the voice agent sent during the current turn
        self.last_output = 0.0
        self.turn_done = False  # the Realtime API says when a reply is complete; GPT-Live does not

    async def read(self) -> None:
        async for event in self.session.events():
            kind = event.get("type")
            self.kinds[kind] += 1
            if kind == "session.output_audio.delta":
                pcm = resample_pcm(base64.b64decode(event.get("delta", "")), LIVE_RATE, TTS_RATE)
                if rms(pcm) > SPEECH_RMS:
                    self.last_output = time.monotonic()
                if self.last_output:
                    self.spoken.append(pcm)
            elif kind == "session.output_transcript.delta":
                self.last_output = time.monotonic()
                self.reply.append(event.get("delta", ""))
            elif kind == "session.input_transcript.delta":
                self.heard.append(event.get("delta", ""))
            elif kind == "session.input_transcript.done" and not self.heard:
                self.heard.append(event.get("transcript", ""))
            elif kind == "session.turn_done":
                self.turn_done = True
            elif kind == "error":
                log.warning("Voice agent error: %s", event)
                if self.run:
                    self.run.add("error", f"{self.who} error", str(event.get("error", event))[:300], settings.autotest_live_model)

    def take_audio(self) -> bytes:
        audio, self.spoken = b"".join(self.spoken), []
        return audio

    def take_heard(self) -> str:
        text, self.heard = "".join(self.heard).strip(), []
        return text

    async def send(self, pcm: bytes) -> None:
        step = TTS_RATE * 2 * self.CHUNK_MS // 1000
        for offset in range(0, len(pcm), step):
            chunk = pcm[offset:offset + step]
            await self.session.send_audio(chunk, TTS_RATE)
            await asyncio.sleep(self.CHUNK_MS / 1000)  # real time, like a phone line

    async def turn(self, pcm: bytes) -> str:
        self.reply = []
        self.spoken = []
        self.last_output = 0.0
        self.turn_done = False
        self.kinds.clear()
        if pcm:
            await self.send(pcm)
        else:
            await self.session.speak_first()  # nothing to answer: the agent opens the conversation
        silence = bytes(TTS_RATE * 2 * self.CHUNK_MS // 1000)
        sent_at = time.monotonic()
        while True:
            await self.send(silence)  # keep the line open while the agent thinks and speaks
            now = time.monotonic()
            spoke = self.last_output > sent_at
            if spoke and self.turn_done and now - self.last_output > 0.3:
                return "".join(self.reply).strip()
            if spoke and now - self.last_output > self.END_OF_TURN_S:
                return "".join(self.reply).strip()
            if not spoke and now - sent_at > self.REPLY_TIMEOUT_S:
                return "".join(self.reply).strip()
            if now - sent_at > self.MAX_TURN_S:
                return "".join(self.reply).strip()


autotests = Autotests()
