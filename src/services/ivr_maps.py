"""Phone menu maps learned from earlier calls, and the full transcript of each call, kept as plain files.

Point IVR_MAP_DIR at a folder on a mounted Archil disk and every Calleb server that mounts the same
disk learns from, and reads, the same maps. Each call only creates new files and never edits a file
another server wrote, so servers do not overwrite each other:

    routes/<destination>/<time>-<id>.json   one menu route per call: keys pressed, reached a human, seconds
    calls/<call_id>/call.json               the call: kind (live or test), goal, menu speech, decisions, conversation
    calls/<call_id>/events.json             automated tests: every step the call room shows
    calls/<call_id>/summary.json            the latest live summary
    calls/<call_id>/audio/*.wav             what was said: menu and representative, Calleb, and you after a takeover

Older versions wrote calls/<call_id>.json; those are still read.

A known route is a hint to the decision model, never a blind keypress: the navigation policy
still presses only keys that the latest menu speech offers.
"""

import json
import logging
import os
import re
import shutil
import time
from collections import Counter
from pathlib import Path
from uuid import uuid4

from src.core.config import settings

log = logging.getLogger(__name__)

PROMPT_CHARS = 160
LONG_NUMBER = re.compile(r"\d[\d\s.\-/]{3,}\d")


def mask(prompt: str) -> str:
    """Keep menu wording but drop long numbers (orders, documents, phones) and trim."""
    return LONG_NUMBER.sub("<n>", " ".join(prompt.split()))[:PROMPT_CHARS]


def normalize_destination(destination: str) -> str:
    return re.sub(r"[^\d+*#A-Za-z]", "", destination)


def write_json(path: Path, data: dict) -> None:
    """Write through a temporary file and rename it, so readers never see half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    os.replace(temporary, path)


def read_json(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None  # deleted meanwhile, or still syncing from another server


class IvrMaps:
    def __init__(self, root: str | Path):
        self.root = Path(root)

    def destination_dir(self, destination: str) -> Path:
        return self.root / "routes" / (normalize_destination(destination) or "unknown")

    def call_dir(self, call_id: str) -> Path:
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", call_id):
            raise ValueError("invalid call id")
        return self.root / "calls" / call_id

    def call_path(self, call_id: str) -> Path:
        return self.call_dir(call_id) / "call.json"

    def legacy_path(self, call_id: str) -> Path:
        return self.call_dir(call_id).with_suffix(".json")

    def record(self, destination: str, steps: list[tuple[str, str]], reached_human: bool,
               seconds: float | None = None) -> None:
        if not steps and not reached_human:
            return
        now = time.time()
        write_json(self.destination_dir(destination) / f"{now:.3f}-{uuid4().hex[:8]}.json", {
            "destination": normalize_destination(destination), "created_at": now,
            "steps": [{"prompt": mask(p), "digits": d} for p, d in steps],
            "reached_human": bool(reached_human), "seconds": seconds,
        })

    def routes(self, destination: str, max_age_days: float | None = None) -> list[dict]:
        max_age = settings.ivr_map_max_age_days if max_age_days is None else max_age_days
        since = time.time() - max_age * 86400
        folder = self.destination_dir(destination)
        found = [read_json(path) for path in folder.glob("*.json")] if folder.is_dir() else []
        found = [r for r in found if r and r.get("created_at", 0) >= since]
        found.sort(key=lambda r: r["created_at"], reverse=True)
        return [{"steps": r["steps"], "reached_human": r["reached_human"], "seconds": r.get("seconds"),
                 "created_at": r["created_at"]} for r in found[:50]]

    def best_route(self, destination: str) -> dict | None:
        """The key sequence that most often reached a human; ties go to the fastest."""
        routes = self.routes(destination)
        wins = [r for r in routes if r["reached_human"] and r["steps"]]
        if not wins:
            return None
        keys = lambda r: tuple(step["digits"] for step in r["steps"])
        counts = Counter(keys(r) for r in wins)
        def times(path):
            return [r["seconds"] for r in wins if keys(r) == path and r["seconds"] is not None]
        path = max(counts, key=lambda p: (counts[p], -(min(times(p)) if times(p) else 1e9)))
        example = next(r for r in wins if keys(r) == path)
        return {"digits": list(path), "steps": example["steps"], "successes": counts[path],
                "calls": len(routes), "fastest_seconds": min(times(path)) if times(path) else None}

    def hint(self, destination: str) -> str:
        route = self.best_route(destination)
        if route is None:
            return ""
        steps = "; ".join(f"after \"{s['prompt']}\" pressed {s['digits']}" for s in route["steps"])
        return (f"Known route from {route['successes']} earlier call(s) to this number that reached a human: "
                f"{steps}. Menus change: follow it only when the latest speech offers that key.")

    def save_log(self, call_id: str, destination: str, goal: str, menu: list[str], decisions: list[str],
                 conversation: list[str], reached_human: bool, kind: str = "live", **extra) -> None:
        previous = read_json(self.call_path(call_id)) or {}
        write_json(self.call_path(call_id), {
            **previous, **extra, "call_id": call_id, "kind": kind, "destination": normalize_destination(destination) or destination,
            "goal": goal, "menu": list(menu), "decisions": list(decisions), "conversation": list(conversation),
            "reached_human": bool(reached_human), "created_at": previous.get("created_at", time.time()),
            "updated_at": time.time(),
        })

    def save_events(self, call_id: str, events: list[dict]) -> None:
        write_json(self.call_dir(call_id) / "events.json", {"events": events})

    def save_summary(self, call_id: str, summary: dict) -> None:
        write_json(self.call_dir(call_id) / "summary.json", summary)

    def save_audio(self, call_id: str, name: str, wav: bytes) -> None:
        path = self.audio_path(call_id, name)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
        temporary.write_bytes(wav)
        os.replace(temporary, path)

    def audio_path(self, call_id: str, name: str) -> Path:
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", name):
            raise ValueError("invalid audio name")
        return self.call_dir(call_id) / "audio" / f"{name}.wav"

    def logs(self, destination: str = "", limit: int = 20) -> list[dict]:
        """Summaries of recent calls and tests, newest first; all destinations when none is given."""
        folder = self.root / "calls"
        paths = [*folder.glob("*/call.json"), *folder.glob("*.json")] if folder.is_dir() else []
        entries = [read_json(path) for path in paths]
        key = normalize_destination(destination)
        entries = [e for e in entries if e and (not destination or e.get("destination") == key)]
        entries.sort(key=lambda e: e.get("created_at", 0), reverse=True)
        fields = ("call_id", "kind", "destination", "goal", "reached_human", "status", "created_at")
        return [{field: e.get(field, "live" if field == "kind" else None) for field in fields} for e in entries[:limit]]

    def log(self, call_id: str) -> dict | None:
        try:
            entry = read_json(self.call_path(call_id)) or read_json(self.legacy_path(call_id))
            if entry is None:
                return None
            folder = self.call_dir(call_id)
        except ValueError:
            return None
        entry.setdefault("kind", "live")
        entry["events"] = (read_json(folder / "events.json") or {}).get("events", [])
        entry["summary"] = read_json(folder / "summary.json")
        audio = folder / "audio"
        entry["audio"] = sorted(path.stem for path in audio.glob("*.wav")) if audio.is_dir() else []
        return entry

    def forget(self, destination: str) -> int:
        """Delete the routes and the call transcripts of one destination."""
        removed = 0
        folder = self.destination_dir(destination)
        if folder.is_dir():
            removed += len(list(folder.glob("*.json")))
            shutil.rmtree(folder)
        key = normalize_destination(destination)
        calls = self.root / "calls"
        for path in [*calls.glob("*/call.json"), *calls.glob("*.json")] if calls.is_dir() else []:
            if (read_json(path) or {}).get("destination") == key:
                if path.name == "call.json":
                    shutil.rmtree(path.parent, ignore_errors=True)
                else:
                    path.unlink(missing_ok=True)
                removed += 1
        return removed


ivr_maps = IvrMaps(settings.ivr_map_dir)


def hint_for(destination: str) -> str:
    if not settings.ivr_map_enabled:
        return ""
    try:
        return ivr_maps.hint(destination)
    except OSError:
        log.exception("Could not read the IVR map")
        return ""


def record_call(call, steps: list[tuple[str, str]], reached_human: bool, seconds: float | None) -> None:
    """Save the route and the full transcript of a finished call."""
    if not settings.ivr_map_enabled:
        return
    try:
        ivr_maps.record(call.destination, steps, reached_human, seconds)
        if call.transcripts or call.conversation:
            ivr_maps.save_log(call.id, call.destination, call.goal.objective, call.transcripts,
                              call.decisions, call.conversation, reached_human, status="ended")
        for name, wav in getattr(call, "recordings", lambda: {})().items():
            ivr_maps.save_audio(call.id, name, wav)
    except (OSError, ValueError):
        log.exception("Could not record the call in the IVR map")


def store(action, *args) -> None:
    """Run one ivr_maps write, never letting storage break a call."""
    if not settings.ivr_map_enabled:
        return
    try:
        action(*args)
    except (OSError, ValueError):
        log.exception("Could not write the call to storage")
