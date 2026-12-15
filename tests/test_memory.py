import asyncio

from src.core.goal import Goal
from src.services import memory


def test_memory_saves_and_recalls_locally(tmp_path, monkeypatch):
    monkeypatch.setattr(memory.settings, "archil_api_key", "")
    monkeypatch.setattr(memory.settings, "ivr_map_dir", str(tmp_path))
    record = {"summary": "Delivery moved.", "facts": [{"kind": "company_process", "text": "QuickShip asks for the tracking number first."}]}
    path = asyncio.run(memory.save("quickship", "abc123", record))
    assert path.endswith(".json") and "memory/quickship" in path
    records = asyncio.run(memory.load("quickship"))
    assert records[0]["facts"][0]["text"].startswith("QuickShip asks")
    goal = memory.with_memory(Goal(objective="Reschedule my delivery."), memory.for_prompt(records))
    assert "earlier calls" in goal.context and "tracking number first" in goal.context


def test_scope_names_are_safe():
    assert memory.scope_for("+1 (555) 010-2000") == "1-555-010-2000"
    assert memory.scope_for("../etc") == "etc"
