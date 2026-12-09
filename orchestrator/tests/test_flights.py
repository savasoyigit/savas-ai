import asyncio

import pytest

from flights import normalize_callsign
from task_store import TaskStore


@pytest.mark.parametrize("text, callsign", [
    ("DAL195", "DAL195"), ("dl 195", "DAL195"), ("DL195", "DAL195"), ("TK1", "THY1"),
    ("tk-0017", "THY17"), ("THY1", "THY1"), ("B6123", "JBU123"), ("TCABC", "TCABC"),
])
def test_normalize_callsign(text, callsign):
    assert normalize_callsign(text) == callsign


@pytest.mark.parametrize("text", ["", "uçuş", "DAL 195 lütfen", "A"])
def test_normalize_callsign_rejects(text):
    with pytest.raises(ValueError):
        normalize_callsign(text)


@pytest.fixture
def store(orch, tmp_path, monkeypatch):
    store = TaskStore(tmp_path / "data" / "savas.db")
    monkeypatch.setattr(orch, "task_store", store)
    yield store
    store.close()


def test_track_then_stop(orch, store):
    tool = orch.execute_flight_tool
    assert tool({"flight": "DL195"}, "t1")["status"] == "tracking"
    assert tool({"flight": "DAL195"}, "t1") == {
        "status": "already_tracking", "callsign": "DAL195", "flight_status": "waiting"}
    [watch] = store.list_flights(active=True)
    assert (watch["callsign"], watch["status"], watch["state"]) == ("DAL195", "waiting", {})

    assert tool({"flight": "dl195", "stop": True}, "t1") == {"status": "cancelled", "callsign": "DAL195"}
    assert store.list_flights(active=True) == []
    assert tool({"flight": "DAL195", "stop": True}, "t1")["status"] == "not_tracking"
    assert tool({"flight": "??"}, "t1")["status"] == "error"


def test_tools_need_no_approval(orch):
    names = {t["function"]["name"] for t in orch.TOOLS}
    assert "track_flight" in names and "track_flight" not in orch.WRITE_ACTIONS


def test_update_endpoint(orch, store):
    orch.execute_flight_tool({"flight": "THY1"}, "t1")
    [watch] = asyncio.run(orch.list_flight_watches(active=True))["flights"]
    update = orch.FlightUpdate(status="airborne", state={"eta": 1.0})
    assert asyncio.run(orch.update_flight_watch(watch["watch_id"], update)) == {"ok": True}
    assert store.get_flight(watch["watch_id"])["state"] == {"eta": 1.0}

    with pytest.raises(orch.HTTPException) as bad:
        asyncio.run(orch.update_flight_watch(watch["watch_id"], orch.FlightUpdate(status="crashed", state={})))
    assert bad.value.status_code == 400
    with pytest.raises(orch.HTTPException) as missing:
        asyncio.run(orch.update_flight_watch("nope", update))
    assert missing.value.status_code == 404
