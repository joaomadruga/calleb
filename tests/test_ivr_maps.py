from types import SimpleNamespace

from src.core.goal import Goal
from src.services import ivr_maps
from src.services.ivr_maps import IvrMaps, mask


def store(tmp_path):
    return IvrMaps(tmp_path / "maps")


def test_best_route_prefers_the_path_that_reached_a_human_most(tmp_path):
    maps = store(tmp_path)
    maps.record("+55 11 4000-0000", [("Para entregas, digite 1", "1"), ("Para falar com atendente, digite 0", "0")], True, 40)
    maps.record("+551140000000", [("Para entregas, digite 1", "1"), ("Atendente, digite 0", "0")], True, 55)
    maps.record("+551140000000", [("Para financeiro, digite 2", "2")], True, 20)
    maps.record("+551140000000", [("Para entregas, digite 3", "3")], False)
    route = maps.best_route("+551140000000")
    assert route["digits"] == ["1", "0"]
    assert route["successes"] == 2 and route["fastest_seconds"] == 40
    assert "pressed 1" in maps.hint("+551140000000")


def test_no_hint_without_a_successful_route(tmp_path):
    maps = store(tmp_path)
    maps.record("1001", [("Menu, digite 1", "1")], False)
    assert maps.hint("1001") == ""


def test_prompts_drop_long_numbers():
    assert "48213" not in mask("Seu pedido 48213 está a caminho, digite 1")
    assert "digite 1" in mask("Seu pedido 48213 está a caminho, digite 1")


def test_call_log_keeps_the_full_conversation(monkeypatch, tmp_path):
    maps = store(tmp_path)
    monkeypatch.setattr(ivr_maps, "ivr_maps", maps)
    call = SimpleNamespace(id="abc", destination="1001", goal=Goal.from_value("Remarcar a entrega do pedido"),
                           transcripts=["Para atendente, digite 0", "Olá, aqui é a Ana"],
                           decisions=["digits: 0", "voice: human answered"],
                           conversation=["representative: Olá, aqui é a Ana", "agent: Oi Ana, sou o assistente virtual"])
    ivr_maps.record_call(call, [("Para atendente, digite 0", "0")], True, 12.5)
    entry = maps.log("abc")
    assert entry["conversation"][1].startswith("agent:")
    assert entry["menu"] == call.transcripts
    assert maps.logs("1001")[0]["call_id"] == "abc"
    assert maps.forget("1001") == 2
    assert maps.log("abc") is None


def test_call_ids_cannot_leave_the_folder(tmp_path):
    maps = store(tmp_path)
    assert maps.log("../../etc/passwd") is None


def test_automated_tests_are_saved_and_reopened_from_disk():
    from src.services import ivr_maps as module
    from src.services.autotest import AutotestRun, Autotests
    run = AutotestRun(id="test123", models={"voice_agent": "gpt-live-1"})
    run.add("ivr", "Phone menu said", "Press 1", "tts", audio=b"\0\0" * 2400)
    run.status = "escalated"
    run.save()
    listed = module.ivr_maps.logs()
    assert listed[0]["call_id"] == "test123" and listed[0]["kind"] == "test" and listed[0]["status"] == "escalated"
    stored = Autotests().stored("test123")
    assert stored["events"][0]["detail"] == "Press 1"
    assert Autotests().audio("test123", stored["events"][0]["audio"]).startswith(b"RIFF")


def test_live_call_recordings_are_saved(tmp_path):
    from types import SimpleNamespace
    from src.services import ivr_maps as module
    call = SimpleNamespace(id="live1", destination="1001", goal=Goal.from_value("Talk to a person"),
                           transcripts=["Press 0"], decisions=["digits: 0"], conversation=["agent: hi"],
                           recordings=lambda: {"line": b"RIFFline", "calleb": b"RIFFcalleb"})
    module.record_call(call, [("Press 0", "0")], True, 3.0)
    entry = module.ivr_maps.log("live1")
    assert entry["audio"] == ["calleb", "line"] and entry["kind"] == "live"
