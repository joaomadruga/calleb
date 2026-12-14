import asyncio
import base64
import json
import logging
import hmac
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException, WebSocket, WebSocketDisconnect, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from src.agents.context import VoiceHandoffContext
from src.agents.decision import decide, transcribe_audio
from src.core.config import settings
from src.core.goal import Goal
from src.services.audio import SpeechSegmenter, mulaw_to_pcm, pcm_to_mulaw, wav8
from src.services import telephony
from src.services.sip_calls import sip_calls
from src.services.twilio_calls import TwilioCall, twilio_calls
from src.services.voice import voice_registry
from src.api.demo import router as demo_router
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
app.include_router(demo_router)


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
        call = await telephony.start_call(body.destination, body.goal)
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
    if call.status in {"completed", "failed", "busy", "no-answer", "canceled"}:
        call.mode = "ended"
        await voice_registry.close(call_id)
    return {"ok": True}


async def process_segment(call: TwilioCall, pcm: bytes, epoch: int) -> None:
    async with call.lock:
        if call.mode != "menu" or call.epoch != epoch:
            return
        transcript = await transcribe_audio(wav8(pcm), "segment.wav", "audio/wav")
        if not transcript:
            return
        decision = await decide(call.goal, transcript, call.transcripts)
        call.transcripts.append(transcript)
        call.transcripts = call.transcripts[-20:]
        call.decisions.append(f"{decision.action}: {decision.digits or decision.reason}")
        call.decisions = call.decisions[-20:]
        if decision.action == "digits":
            await twilio_calls.update(call, digits=decision.digits)
        elif decision.action == "hangup":
            await twilio_calls.update(call, hangup=True)
        elif decision.action == "voice":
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


@app.get("/", include_in_schema=False)
@app.get("/index.html", include_in_schema=False)
def landing_page():
    return FileResponse(LANDING_DIR / "index.html")


app.mount("/assets", StaticFiles(directory=LANDING_DIR / "assets"), name="landing-assets")
app.mount("/js", StaticFiles(directory=LANDING_DIR / "js"), name="landing-scripts")
