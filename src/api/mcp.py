from typing import Any
from urllib.parse import urlparse

from mcp.server import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import BaseModel

from src.core.config import settings
from src.core.goal import Goal
from src.services.demo_calls import demo_calls
from src.services import ivr_maps, telephony


mcp_server = MCPServer(
    "Calleb",
    description="Start and manage call center navigation calls with a user-owned goal.",
    instructions=(
        "Set a concrete goal before starting a call. Use get_call to monitor progress. "
        "Use send_digits or hangup only when the user has authorized the action. "
        "Demo tools simulate a phone menu in text without placing a call."
    ),
)


class CallView(BaseModel):
    call_id: str
    provider: str
    twilio_sid: str | None = None
    destination: str
    goal: Goal
    status: str
    mode: str
    transcripts: list[str]
    decisions: list[str]
    conversation: list[str] = []
    voice_session_id: str | None = None


class DemoView(BaseModel):
    call_id: str
    goal: Goal
    mode: str
    transcripts: list[str]
    decisions: list[str]
    conversation: list[str] = []
    voice_session_id: str | None = None


class ActionResult(BaseModel):
    call_id: str
    status: str
    detail: str = ""


class DemoTurnResult(BaseModel):
    decision: dict
    call: DemoView


def call_view(call) -> CallView:
    return CallView.model_validate(telephony.view(call))


def find_call(call_id: str):
    call = telephony.find(call_id)
    if call is None:
        raise ValueError("Call not found")
    return call


@mcp_server.tool(structured_output=True)
async def start_call(destination: str, goal: Goal) -> CallView:
    """Start a real call with the user's goal. The destination is an E.164 number with Twilio,
    or a SIP extension such as 1001 when the server uses local SIP (Asterisk)."""
    return call_view(await telephony.start_call(destination, goal))


@mcp_server.tool(structured_output=True)
async def get_call(call_id: str) -> CallView:
    """Read a real call's status, menu transcripts, decisions, and voice conversation."""
    return call_view(find_call(call_id))


@mcp_server.tool(structured_output=True)
async def send_digits(call_id: str, digits: str) -> ActionResult:
    """Send one or more DTMF digits to an active call."""
    call = find_call(call_id)
    await telephony.send_digits(call, digits)
    return ActionResult(call_id=call.id, status=call.mode, detail=f"Sent {digits}")


@mcp_server.tool(structured_output=True)
async def hangup_call(call_id: str) -> ActionResult:
    """End an active call."""
    call = find_call(call_id)
    await telephony.hangup(call)
    return ActionResult(call_id=call.id, status="ended")


@mcp_server.tool(structured_output=True)
async def get_ivr_map(destination: str) -> dict[str, Any]:
    """Read the phone menu routes Calleb learned for a destination and the one it will suggest next time."""
    return {"destination": destination, "best_route": ivr_maps.ivr_maps.best_route(destination),
            "routes": ivr_maps.ivr_maps.routes(destination)}


@mcp_server.tool(structured_output=True)
async def list_call_history(destination: str = "", limit: int = 20) -> dict[str, Any]:
    """List finished calls, newest first, optionally for one destination."""
    return {"calls": ivr_maps.ivr_maps.logs(destination, min(max(limit, 1), 100))}


@mcp_server.tool(structured_output=True)
async def get_call_history(call_id: str) -> dict[str, Any]:
    """Read a finished call's full transcript: menu speech, decisions and the voice conversation."""
    entry = ivr_maps.ivr_maps.log(call_id)
    if entry is None:
        raise ValueError("Call log not found")
    return entry


@mcp_server.tool(structured_output=True)
async def forget_ivr_map(destination: str) -> ActionResult:
    """Delete the learned routes and stored transcripts of a destination. Only when the user asks."""
    removed = ivr_maps.ivr_maps.forget(destination)
    return ActionResult(call_id="", status="deleted", detail=f"Removed {removed} records")


@mcp_server.tool(structured_output=True)
async def start_demo(goal: Goal) -> DemoView:
    """Start a simulated call in text, without telephony, using the same goal model."""
    if not settings.demo_enabled:
        raise ValueError("Demo mode is disabled")
    return DemoView.model_validate(demo_calls.create(goal).snapshot())


@mcp_server.tool(structured_output=True)
async def submit_menu_text(call_id: str, transcript: str) -> DemoTurnResult:
    """Simulate a phone menu utterance and get Calleb's structured decision."""
    if not settings.demo_enabled:
        raise ValueError("Demo mode is disabled")
    call = demo_calls.calls.get(call_id)
    if call is None:
        raise ValueError("Demo call not found")
    decision = await demo_calls.turn(call, transcript)
    return DemoTurnResult(decision=decision.model_dump(), call=DemoView.model_validate(call.snapshot()))


@mcp_server.tool(structured_output=True)
async def get_demo(call_id: str) -> DemoView:
    """Read a simulated call's goal, mode, transcripts, and decisions."""
    if not settings.demo_enabled:
        raise ValueError("Demo mode is disabled")
    call = demo_calls.calls.get(call_id)
    if call is None:
        raise ValueError("Demo call not found")
    return DemoView.model_validate(call.snapshot())


@mcp_server.tool(structured_output=True)
async def end_demo(call_id: str) -> DemoView:
    """End a simulated call and close its voice session."""
    if not settings.demo_enabled:
        raise ValueError("Demo mode is disabled")
    call = demo_calls.calls.get(call_id)
    if call is None:
        raise ValueError("Demo call not found")
    await demo_calls.end(call)
    return DemoView.model_validate(call.snapshot())


def transport_security() -> TransportSecuritySettings:
    hosts = ["localhost", "localhost:*", "127.0.0.1", "127.0.0.1:*", "[::1]", "[::1]:*"]
    configured = urlparse(settings.public_base_url).netloc
    if configured:
        hosts.extend([configured, f"{configured}:*"])
    hosts.extend(host.strip() for host in settings.mcp_allowed_hosts.split(",") if host.strip())
    return TransportSecuritySettings(allowed_hosts=hosts, allowed_origins=[])


mcp_app = mcp_server.streamable_http_app(
    streamable_http_path="/",
    json_response=True,
    stateless_http=True,
    transport_security=transport_security(),
)
