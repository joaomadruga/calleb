import asyncio
import base64
import json
import logging
import hmac
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, Header, HTTPException, WebSocket, WebSocketDisconnect, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from src.agents.context import VoiceHandoffContext
from src.agents.decision import decide, transcribe_audio
from src.core.config import settings
from src.services import ivr_maps, memory
from src.services.autotest import autotests
from src.core.goal import Goal
from src.services.audio import SpeechSegmenter, mulaw_to_pcm, pcm_to_mulaw, resample_pcm, wav8
from src.services import telephony
from src.services.sip_calls import SipCall, sip_calls
from src.services.twilio_calls import TwilioCall, twilio_calls
from src.services.voice import voice_registry
from src.api.mcp import mcp_app, mcp_server

log = logging.getLogger(__name__)
async def warm_up_local_models() -> None:
    """Load local models at startup so the first call does not pay for it."""
    try:
        if settings.stt_provider == "local":
            from src.providers.local import whisper
            await asyncio.to_thread(whisper.warm_up)
        if settings.voice_provider == "local":
            from src.providers.local import piper
            await piper.synthesize("Olá.")
        log.info("Local models ready")
    except Exception:
        log.exception("Could not warm up local models")


@asynccontextmanager
async def lifespan(app: FastAPI):
    warm = asyncio.create_task(warm_up_local_models())
    async with mcp_server.session_manager.run():
        yield
    warm.cancel()
    await sip_calls.shutdown()


app = FastAPI(title="Calleb", version="0.3.0", lifespan=lifespan)


@app.middleware("http")
async def protect_mcp(request: Request, call_next):
    if request.url.path.startswith("/mcp"):
        expected = settings.mcp_token
        supplied = request.headers.get("authorization", "")
        if not expected:
            return JSONResponse({"detail": "MCP_TOKEN is not configured"}, status_code=503)
        if not hmac.compare_digest(supplied, f"Bearer {expected}"):
            return JSONResponse({"detail": "Invalid MCP token"}, status_code=401)
    return await call_next(request)


def authorize(authorization: str = Header(default="")) -> None:
    if not settings.call_control_token or authorization != f"Bearer {settings.call_control_token}":
        raise HTTPException(401, "invalid control token")


class StartCall(BaseModel):
    destination: str = Field(min_length=1, max_length=40, description="E.164 number (Twilio) or SIP extension (sip)")
    goal: Goal
    voice_provider: Literal["openai", "local", "haru"] | None = None


class Digits(BaseModel):
    digits: str = Field(pattern=r"^[0-9*#]{1,32}$")


def get_call(call_id: str):
    call = telephony.find(call_id)
    if call is None:
        raise HTTPException(404, "call not found")
    return call


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/calls", dependencies=[Depends(authorize)])
async def start_call(body: StartCall):
    try:
        call = await telephony.start_call(body.destination, body.goal, body.voice_provider)
    except ValueError as exc:
        raise HTTPException(503 if "required" in str(exc) or "reach" in str(exc) else 422, str(exc)) from exc
    return telephony.view(call)


@app.get("/calls/{call_id}", dependencies=[Depends(authorize)])
def call_status(call_id: str):
    return telephony.view(get_call(call_id))


@app.post("/calls/{call_id}/digits", dependencies=[Depends(authorize)])
async def send_digits(call_id: str, body: Digits):
    await telephony.send_digits(get_call(call_id), body.digits)
    return {"status": "sent"}


@app.post("/calls/{call_id}/hangup", dependencies=[Depends(authorize)])
async def hangup(call_id: str):
    await telephony.hangup(get_call(call_id))
    return {"status": "ended"}


@app.post("/autotests", dependencies=[Depends(authorize)])
async def start_autotest():
    try:
        return autotests.start().view()
    except ValueError as exc:
        raise HTTPException(503, str(exc)) from exc


@app.get("/autotests/{run_id}", dependencies=[Depends(authorize)])
async def autotest_status(run_id: str):
    run = autotests.runs.get(run_id)
    if run is not None:
        return run.view()
    stored = await asyncio.to_thread(autotests.stored, run_id)
    if stored is None:
        raise HTTPException(404, "automated test not found")
    return stored


@app.get("/autotests/{run_id}/audio/{clip}", dependencies=[Depends(authorize)])
async def autotest_audio(run_id: str, clip: str):
    audio = await asyncio.to_thread(autotests.audio, run_id, clip)
    if audio is None:
        raise HTTPException(404, "audio not found")
    return Response(audio, media_type="audio/wav")


def socket_token_ok(websocket: WebSocket) -> bool:
    """Browsers cannot set headers on a WebSocket, so the token travels as a subprotocol: calleb, auth.<base64url>."""
    protocols = [part.strip() for part in websocket.headers.get("sec-websocket-protocol", "").split(",")]
    if len(protocols) < 2 or protocols[0] != "calleb" or not protocols[1].startswith("auth."):
        return False
    encoded = protocols[1][5:]
    try:
        token = base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)).decode()
    except ValueError:
        return False
    return bool(settings.call_control_token) and hmac.compare_digest(token, settings.call_control_token)


@app.post("/autotests/{run_id}/takeover", dependencies=[Depends(authorize)])
async def take_over_autotest(run_id: str):
    run = autotests.runs.get(run_id)
    if run is None:
        raise HTTPException(404, "automated test not found")
    autotests.take_over(run)
    return run.view()


@app.websocket("/autotests/{run_id}/mic")
async def autotest_microphone(websocket: WebSocket, run_id: str):
    """Your microphone up and the GPT-Live representative's voice down, both PCM16 mono 24 kHz."""
    run = autotests.runs.get(run_id)
    if run is None or not socket_token_ok(websocket):
        await websocket.close(code=1008)
        return
    await websocket.accept(subprotocol="calleb")

    async def representative_to_browser():
        while True:
            await websocket.send_bytes(await run.rep_audio.get())

    sender = asyncio.create_task(representative_to_browser())
    try:
        while True:
            run.user_audio.put_nowait(await websocket.receive_bytes())
    except WebSocketDisconnect:
        pass
    finally:
        sender.cancel()


@app.post("/autotests/{run_id}/stop", dependencies=[Depends(authorize)])
async def stop_autotest(run_id: str):
    run = autotests.runs.get(run_id)
    if run is None:
        raise HTTPException(404, "automated test not found")
    await autotests.stop(run)
    return run.view()


@app.post("/calls/{call_id}/takeover", dependencies=[Depends(authorize)])
async def take_over_call(call_id: str):
    call = telephony.find(call_id)
    if call is None:
        raise HTTPException(404, "call not found")
    if not isinstance(call, SipCall):
        raise HTTPException(409, "taking over from the browser works on SIP calls only")
    await sip_calls.take_over(call)
    return telephony.view(call)


@app.websocket("/calls/{call_id}/takeover")
async def call_takeover_audio(websocket: WebSocket, call_id: str):
    """Your microphone into the phone call and the call's audio back to you, both PCM16 mono 24 kHz."""
    call = telephony.find(call_id)
    if not isinstance(call, SipCall) or not socket_token_ok(websocket):
        await websocket.close(code=1008)
        return
    await websocket.accept(subprotocol="calleb")
    await sip_calls.take_over(call)
    phone: asyncio.Queue = asyncio.Queue()
    call.listeners.add(phone)

    async def to_browser():
        while True:
            await websocket.send_bytes(resample_pcm(await phone.get(), 8000, 24000))

    sender = asyncio.create_task(to_browser())
    try:
        while True:
            sip_calls.speak_as_user(call, resample_pcm(await websocket.receive_bytes(), 24000, 8000))
    except WebSocketDisconnect:
        pass
    finally:
        sender.cancel()
        call.listeners.discard(phone)


class SummaryRequest(BaseModel):
    goal: str = Field(min_length=1, max_length=1000)
    lines: list[str] = Field(max_length=200)
    call_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{1,64}$")  # saves the summary with the call


SUMMARY_SCHEMA = {
    "type": "object",
    "properties": {
        "headline": {"type": "string"},
        "done": {"type": "array", "items": {"type": "string"}},
        "pending": {"type": "array", "items": {"type": "string"}},
        "next_step": {"type": "string"},
    },
    "required": ["headline", "done", "pending", "next_step"],
    "additionalProperties": False,
}


@app.post("/summaries", dependencies=[Depends(authorize)])
async def summarize_call(body: SummaryRequest):
    """A short live summary of a call, from its activity so far."""
    from src.providers import openai
    messages = [
        {"role": "developer", "content": (
            "Summarize a phone call that Calleb, an AI agent, is making for a person. Use only the activity given. "
            "headline: one sentence, under 15 words, on where the call stands now. "
            "done: up to 4 short items already achieved. pending: up to 3 short items still open toward the goal. "
            "next_step: what happens next, one short sentence. Write in American English, plain words.")},
        {"role": "user", "content": f"Goal: {body.goal}\nActivity, oldest first:\n" + "\n".join(line[:400] for line in body.lines[-80:])},
    ]
    raw = await openai.complete_json(messages, SUMMARY_SCHEMA, "call_summary", model=settings.autotest_decision_model,
                                     effort=settings.autotest_reasoning_effort)
    summary = json.loads(raw)
    if body.call_id:
        await asyncio.to_thread(ivr_maps.store, ivr_maps.ivr_maps.save_summary, body.call_id, summary)
    return summary


@app.get("/history", dependencies=[Depends(authorize)])
async def call_history(destination: str = "", limit: int = 20):
    return await asyncio.to_thread(ivr_maps.ivr_maps.logs, destination, min(max(limit, 1), 100))


@app.get("/history/{call_id}/audio/{name}", dependencies=[Depends(authorize)])
async def call_history_audio(call_id: str, name: str):
    try:
        path = ivr_maps.ivr_maps.audio_path(call_id, name)
    except ValueError:
        raise HTTPException(404, "audio not found")
    if not path.is_file():
        raise HTTPException(404, "audio not found")
    return Response(await asyncio.to_thread(path.read_bytes), media_type="audio/wav")


@app.get("/history/{call_id}", dependencies=[Depends(authorize)])
async def call_history_entry(call_id: str):
    entry = await asyncio.to_thread(ivr_maps.ivr_maps.log, call_id)
    if entry is None:
        raise HTTPException(404, "call log not found")
    return entry


@app.get("/ivr-maps/{destination}", dependencies=[Depends(authorize)])
async def ivr_map(destination: str):
    return await asyncio.to_thread(ivr_map_view, destination)


def ivr_map_view(destination: str) -> dict:
    return {"destination": destination, "best_route": ivr_maps.ivr_maps.best_route(destination),
            "routes": ivr_maps.ivr_maps.routes(destination)}


@app.post("/twilio/status/{call_id}")
async def twilio_status(call_id: str, request: Request):
    call = twilio_calls.calls.get(call_id)
    if call is None:
        raise HTTPException(404, "call not found")
    fields = dict(await request.form())
    url = f"{settings.public_base_url.rstrip('/')}/twilio/status/{call_id}"
    if not twilio_calls.validate_webhook(url, fields, request.headers.get("x-twilio-signature", "")):
        raise HTTPException(403, "invalid Twilio signature")
    if call.sid is None:
        call.sid = fields.get("CallSid")
    if fields.get("CallSid") != call.sid:
        raise HTTPException(403, "call SID mismatch")
    call.status = fields.get("CallStatus", call.status)
    if call.status == "in-progress" and not call.answered_at:
        call.answered_at = time.monotonic()
    if call.status in {"completed", "failed", "busy", "no-answer", "canceled"}:
        call.mode = "ended"
        await voice_registry.close(call_id)
        if not call.route_recorded and call.answered_at:
            call.route_recorded = True
            seconds = call.human_at - call.answered_at if call.human_at else None
            await asyncio.to_thread(ivr_maps.record_call, call, call.route_steps, bool(call.human_at), seconds)
            asyncio.create_task(memory.remember_call(call))
    return {"ok": True}


async def process_segment(call: TwilioCall, pcm: bytes, epoch: int) -> None:
    async with call.lock:
        if call.mode != "menu" or call.epoch != epoch:
            return
        transcript = await transcribe_audio(wav8(pcm), "segment.wav", "audio/wav")
        if not transcript:
            return
        if not call.route_hint and not call.transcripts:
            call.route_hint = await asyncio.to_thread(ivr_maps.hint_for, call.destination)
        decision = await decide(call.goal, transcript, call.transcripts, call.route_hint)
        call.transcripts.append(transcript)
        call.transcripts = call.transcripts[-20:]
        call.decisions.append(f"{decision.action}: {decision.digits or decision.reason}")
        call.decisions = call.decisions[-20:]
        if decision.action == "digits":
            call.route_steps.append((transcript, decision.digits))
            await twilio_calls.update(call, digits=decision.digits)
        elif decision.action == "hangup":
            await twilio_calls.update(call, hangup=True)
        elif decision.action == "voice":
            call.human_at = time.monotonic()
            context = VoiceHandoffContext(goal=call.goal, menu_transcripts=call.transcripts,
                                          decisions=call.decisions, latest_transcript=transcript)
            call.voice_session_id = await voice_registry.activate(
                call.id, context, on_event=lambda role, text: call.conversation.append(f"{role}: {text}"))
            try:
                await twilio_calls.update(call, voice=True)
            except Exception:
                await voice_registry.close(call.id)
                raise


def validate_twilio_ws(websocket: WebSocket) -> bool:
    url = twilio_calls.stream_url(websocket.path_params["call_id"], websocket.path_params["mode"])
    return twilio_calls.validate_stream(url, websocket.headers.get("x-twilio-signature", ""))


@app.websocket("/twilio/{mode}/{call_id}")
async def twilio_media(websocket: WebSocket, mode: str, call_id: str):
    call = twilio_calls.calls.get(call_id)
    if mode not in ("menu", "voice") or call is None or not validate_twilio_ws(websocket):
        await websocket.close(code=1008)
        return
    await websocket.accept()
    if mode == "menu":
        await menu_stream(websocket, call)
    else:
        await voice_stream(websocket, call)


async def menu_stream(websocket: WebSocket, call: TwilioCall) -> None:
    segmenter = SpeechSegmenter()
    tasks: set[asyncio.Task] = set()
    try:
        while True:
            message = json.loads(await websocket.receive_text())
            if message.get("event") == "start":
                call.sid = message["start"]["callSid"]
                call.status = "in-progress"
            elif message.get("event") == "media" and call.mode == "menu":
                pcm = mulaw_to_pcm(base64.b64decode(message["media"]["payload"]))
                segment = segmenter.add(pcm)
                if segment:
                    task = asyncio.create_task(process_segment(call, segment, call.epoch))
                    tasks.add(task)
                    task.add_done_callback(tasks.discard)
                    task.add_done_callback(lambda t: log.error("Menu decision failed", exc_info=t.exception()) if not t.cancelled() and t.exception() else None)
            elif message.get("event") == "stop":
                break
    except WebSocketDisconnect:
        pass
async def voice_stream(websocket: WebSocket, call: TwilioCall) -> None:
    session = voice_registry.sessions.get(call.id)
    if session is None or not session.ready or call.mode != "voice":
        await websocket.close(code=1008)
        return
    stream_sid: str | None = None
    stream_ready = asyncio.Event()

    async def twilio_to_agent():
        nonlocal stream_sid
        while True:
            message = json.loads(await websocket.receive_text())
            if message.get("event") == "start":
                stream_sid = message["start"]["streamSid"]
                stream_ready.set()
            elif message.get("event") == "media":
                await session.send_audio(mulaw_to_pcm(base64.b64decode(message["media"]["payload"])), 8000)
            elif message.get("event") == "stop":
                break

    async def agent_to_twilio():
        await stream_ready.wait()
        async for pcm in session.audio(8000):
            await websocket.send_json({"event": "media", "streamSid": stream_sid,
                                       "media": {"payload": base64.b64encode(pcm_to_mulaw(pcm)).decode()}})

    tasks = [asyncio.create_task(twilio_to_agent()), asyncio.create_task(agent_to_twilio())]
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            task.result()
    except WebSocketDisconnect:
        pass
    finally:
        for task in tasks:
            task.cancel()
        await voice_registry.close(call.id)


app.mount("/mcp", mcp_app)


LANDING_DIR = Path(__file__).resolve().parents[2] / "landing"


@app.get("/demo", include_in_schema=False)
def retired_lab():
    """The old call lab now lives in the landing page's call room."""
    return RedirectResponse("/#call")


@app.get("/", include_in_schema=False)
@app.get("/index.html", include_in_schema=False)
def landing_page():
    return FileResponse(LANDING_DIR / "index.html")


app.mount("/assets", StaticFiles(directory=LANDING_DIR / "assets"), name="landing-assets")
app.mount("/js", StaticFiles(directory=LANDING_DIR / "js"), name="landing-scripts")
