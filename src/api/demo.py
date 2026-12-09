import asyncio
import base64
import json
from pathlib import Path

from fastapi import APIRouter, File, Form, Header, HTTPException, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from src.agents.decision import transcribe_audio
from src.core.config import settings
from src.core.goal import Goal
from src.services.demo_calls import demo_calls
from src.services.voice import voice_registry

router = APIRouter(prefix="/demo")
UI_DIR = Path(__file__).resolve().parents[1] / "assets" / "demo"


def allowed(host: str | None, public_host: str | None, authorization: str) -> bool:
    if not settings.demo_enabled:
        return False
    if settings.call_control_token:
        return authorization == f"Bearer {settings.call_control_token}"
    return host in {"127.0.0.1", "::1", "localhost"} and public_host in {"127.0.0.1", "::1", "localhost"}


def require_demo(request: Request, authorization: str = Header(default="")) -> None:
    if not allowed(request.client.host if request.client else None, request.url.hostname, authorization):
        raise HTTPException(403, "Demo access is disabled or unauthorized")


def call_or_404(call_id: str):
    call = demo_calls.calls.get(call_id)
    if call is None:
        raise HTTPException(404, "Demo call not found")
    return call


class StartDemo(BaseModel):
    goal: Goal


@router.get("")
def index(request: Request):
    if not settings.demo_enabled:
        raise HTTPException(404, "Demo is disabled")
    return FileResponse(UI_DIR / "index.html")


@router.get("/app.css")
def css(request: Request):
    if not settings.demo_enabled:
        raise HTTPException(404, "Demo is disabled")
    return FileResponse(UI_DIR / "app.css", media_type="text/css")


@router.get("/app.js")
def js(request: Request):
    if not settings.demo_enabled:
        raise HTTPException(404, "Demo is disabled")
    return FileResponse(UI_DIR / "app.js", media_type="text/javascript")


@router.post("/calls")
def start(request: Request, body: StartDemo, authorization: str = Header(default="")):
    require_demo(request, authorization)
    if not settings.openai_api_key:
        raise HTTPException(503, "OPENAI_API_KEY is required")
    return demo_calls.create(body.goal).snapshot()


@router.get("/calls/{call_id}")
def status(request: Request, call_id: str, authorization: str = Header(default="")):
    require_demo(request, authorization)
    return call_or_404(call_id).snapshot()


@router.post("/calls/{call_id}/turn")
async def turn(
    request: Request,
    call_id: str,
    text: str = Form(default=""),
    audio: UploadFile | None = File(default=None),
    authorization: str = Header(default=""),
):
    require_demo(request, authorization)
    call = call_or_404(call_id)
    if bool(text.strip()) == bool(audio):
        raise HTTPException(422, "Provide either text or audio")
    transcript = text.strip()
    source = "text"
    if audio:
        transcript = await transcribe_audio(await audio.read(), audio.filename or "prompt.webm", audio.content_type or "audio/webm")
        source = "whisper"
    try:
        decision = await demo_calls.turn(call, transcript)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return {"source": source, "transcript": transcript, "decision": decision.model_dump(), "call": call.snapshot()}


@router.post("/calls/{call_id}/end")
async def end(request: Request, call_id: str, authorization: str = Header(default="")):
    require_demo(request, authorization)
    call = call_or_404(call_id)
    await demo_calls.end(call)
    return call.snapshot()


@router.websocket("/calls/{call_id}/voice")
async def voice(websocket: WebSocket, call_id: str):
    protocols = [part.strip() for part in websocket.headers.get("sec-websocket-protocol", "").split(",")]
    token = ""
    if len(protocols) > 1 and protocols[0] == "calleb" and protocols[1].startswith("auth."):
        encoded = protocols[1].removeprefix("auth.")
        try:
            token = base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)).decode()
        except (ValueError, UnicodeDecodeError):
            pass
    host = websocket.client.host if websocket.client else None
    call = demo_calls.calls.get(call_id)
    session = voice_registry.sessions.get(call_id)
    if not allowed(host, websocket.url.hostname, f"Bearer {token}") or call is None or call.mode != "voice" or session is None or session.socket is None:
        await websocket.close(code=1008)
        return
    await websocket.accept(subprotocol="calleb" if protocols[0] == "calleb" else None)

    async def browser_to_live():
        while True:
            pcm = await websocket.receive_bytes()
            if len(pcm) % 2:
                raise ValueError("Expected PCM16 audio")
            await session.socket.send(json.dumps({"type": "session.input_audio.append", "audio": base64.b64encode(pcm).decode()}))

    async def live_to_browser():
        async for raw in session.socket:
            event = json.loads(raw)
            if event.get("type") == "session.output_audio.delta":
                await websocket.send_bytes(base64.b64decode(event["delta"]))
            elif event.get("type") == "session.closed":
                break

    tasks = [asyncio.create_task(browser_to_live()), asyncio.create_task(live_to_browser())]
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            task.result()
    except (WebSocketDisconnect, ValueError):
        pass
    finally:
        for task in tasks:
            task.cancel()
        await demo_calls.end(call)
