"""Long-term memory: what Calleb learned from each finished call, kept on the Archil disk.

When a call ends (live call or automated test), the decision model reads the transcript and writes the
facts worth remembering for the next call with the same company: how its menu and representatives
work, what was asked for, what was resolved, what is still open, reference numbers and deadlines.

    /mnt/archil/memory/<company>/<time>-<call_id>.json

Like the call history, each call only creates a new file and never edits one, so servers sharing the
disk never overwrite each other. The next call with the same company loads the latest files and the
voice agent gets them in its context.

Writes and reads go through Archil: the test's sandbox when there is one, a serverless exec otherwise.
Without ARCHIL_API_KEY they fall back to IVR_MAP_DIR/memory on the local disk.
"""

import asyncio
import base64
import json
import logging
import re
import shlex
import time
from pathlib import Path

from src.core.config import settings
from src.core.goal import Goal
from src.providers import openai
from src.services import archil

log = logging.getLogger(__name__)

MEMORY_DIR = f"{archil.MOUNT}/memory"
RECALL_FILES = 12
RECALL_CHARS = 1400

MEMORY_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "summary": {"type": "string"},
        "facts": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "kind": {"type": "string", "enum": ["company_process", "account", "outcome", "open_item", "preference"]},
                    "text": {"type": "string"},
                },
                "required": ["kind", "text"],
            },
        },
    },
    "required": ["summary", "facts"],
}


def scope_for(name: str) -> str:
    """Folder name for one company or destination: lowercase letters, digits and dashes."""
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:60] or "unknown"


def where() -> str:
    return "Archil disk" if settings.archil_api_key else "local disk"


async def extract(goal: Goal, lines: list[str], outcome: str, model: str | None = None, effort: str = "low") -> dict:
    """Ask the decision model for the facts worth keeping from one call."""
    messages = [
        {"role": "developer", "content": (
            "You keep the long-term memory of a phone agent that calls companies for an account holder. "
            "Read one finished call and write the facts that will help the next call with the same company.\n"
            "Keep: how the menu and the representatives work (keys, what they ask for, in which order), account data "
            "that was confirmed, what was resolved, what is still open, reference numbers, deadlines, names, "
            "and the account holder's preferences.\n"
            "Skip greetings, small talk and anything already obvious from the goal. Each fact is one short, self-contained "
            "English sentence. At most 8 facts. summary is one sentence on how the call ended. "
            "If nothing useful happened, return an empty facts list.")},
        {"role": "user", "content": f"{goal.for_prompt()}\nOutcome: {outcome}\n\nCall:\n" + "\n".join(lines[-80:])},
    ]
    raw = await openai.complete_json(messages, MEMORY_SCHEMA, "call_memory", model=model or settings.decision_model,
                                     effort=effort)
    return json.loads(raw)


async def _exec(command: str, sandbox: "archil.Sandbox | None") -> archil.ExecResult:
    if sandbox is not None:
        return await sandbox.exec(command, timeout_seconds=60)
    return await archil.run(command)


async def save(scope: str, call_id: str, record: dict, sandbox: "archil.Sandbox | None" = None) -> str:
    """Write one memory file and return its path."""
    name = f"{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}-{call_id[:12]}.json"
    data = json.dumps({**record, "call_id": call_id, "saved_at": time.time()}, ensure_ascii=False)
    if not settings.archil_api_key:
        path = Path(settings.ivr_map_dir) / "memory" / scope / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(data, encoding="utf-8")
        return str(path)
    folder = f"{MEMORY_DIR}/{scope}"
    encoded = base64.b64encode(data.encode()).decode()
    result = await _exec(f"mkdir -p {shlex.quote(folder)} && echo {encoded} | base64 -d > {shlex.quote(f'{folder}/.{name}.tmp')}"
                         f" && mv {shlex.quote(f'{folder}/.{name}.tmp')} {shlex.quote(f'{folder}/{name}')}", sandbox)
    if result.exit_code != 0:
        raise RuntimeError((result.stderr or result.stdout or "write failed")[:200])
    return f"{folder}/{name}"


async def load(scope: str, sandbox: "archil.Sandbox | None" = None) -> list[dict]:
    """The latest memory files for one company, newest first."""
    if not settings.archil_api_key:
        folder = Path(settings.ivr_map_dir) / "memory" / scope
        files = sorted(folder.glob("*.json"), reverse=True)[:RECALL_FILES] if folder.is_dir() else []
        texts = [path.read_text(encoding="utf-8") for path in files]
    else:
        folder = shlex.quote(f"{MEMORY_DIR}/{scope}")
        result = await _exec(f"[ -d {folder} ] && cd {folder} && ls -1 *.json 2>/dev/null | sort -r | head -{RECALL_FILES}"
                             " | while read f; do cat \"$f\"; echo; done || true", sandbox)
        texts = [line for line in result.stdout.splitlines() if line.strip()]
    records = []
    for text in texts:
        try:
            records.append(json.loads(text))
        except ValueError:
            continue
    return records


def for_prompt(records: list[dict]) -> str:
    """Facts from earlier calls, newest first, short enough for the goal context."""
    lines, seen = [], set()
    for record in records:
        for fact in record.get("facts", []):
            text = fact.get("text", "").strip()
            if text and text.lower() not in seen:
                seen.add(text.lower())
                lines.append(f"- {text}")
    out = ""
    for line in lines:
        if len(out) + len(line) + 1 > RECALL_CHARS:
            break
        out += line + "\n"
    return out.strip()


def with_memory(goal: Goal, memory_text: str) -> Goal:
    """The goal with remembered facts appended to its context."""
    if not memory_text:
        return goal
    context = f"{goal.context}\nWhat you remember from earlier calls with this company:\n{memory_text}".strip()
    return goal.model_copy(update={"context": context[:2000]})


async def recall(goal: Goal, destination: str) -> Goal:
    """For live calls: load memory for the destination and add it to the goal. Never breaks a call."""
    try:
        records = await asyncio.wait_for(load(scope_for(destination)), timeout=8)
        return with_memory(goal, for_prompt(records))
    except Exception:
        log.exception("Could not load long-term memory")
        return goal


async def remember_call(call, outcome: str = "ended") -> None:
    """For live calls: extract and save memory in the background. Never breaks a call."""
    lines = [*getattr(call, "transcripts", []), *getattr(call, "conversation", [])]
    if not lines:
        return
    try:
        record = await extract(call.goal, lines, outcome)
        if record.get("facts"):
            path = await save(scope_for(call.destination), call.id, record)
            log.info("Saved %d memories to %s", len(record["facts"]), path)
    except Exception:
        log.exception("Could not save long-term memory")
