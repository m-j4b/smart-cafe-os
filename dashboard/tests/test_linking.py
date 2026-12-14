"""One picture everywhere: Unity's table list, the cameras' cups/bags, and the agent's waiter talking to a lone guest."""
import time

from fastapi.testclient import TestClient

from backend.app import app, data, judges_router, seating
from backend.table_vision import TableVision


def _wait(fn, s=8):
    end = time.time() + s
    while time.time() < end:
        if fn():
            return True
        time.sleep(0.2)
    return False


def test_lone_guest_at_big_table_gets_a_waiter_and_moves():
    with TestClient(app) as c:
        j = c.post("/api/journey/start", json={"persona": "regular"}).json()
        c.post(f"/api/journey/{j['id']}/step", json={"step": "enter"})
        r = c.post(f"/api/journey/{j['id']}/step", json={"step": "sit", "table": "T8"})
        assert r.status_code == 200
        assert _wait(lambda: (c.get(f"/api/journey/{j['id']}").json().get("talk") or {}).get("status") == "open")
        talk = c.get(f"/api/journey/{j['id']}").json()["talk"]
        assert talk["table"] == "T8" and talk["suggest"] and talk["staff"].startswith("H")
        c.post(f"/api/seating/{talk['id']}/answer", json={"key": "alone"})
        t = c.post(f"/api/seating/{talk['id']}/answer", json={"key": "move"}).json()
        assert t["result"] == "moved"
        st = c.get(f"/api/journey/{j['id']}").json()
        assert st["table"] == t["moved_to"]
        tables = {x["table_id"]: x for x in data.get_tables()}
        assert tables["T8"]["state"] == "Clean" and tables[t["moved_to"]]["state"] == "Occupied"
        assert c.post(f"/api/seating/{talk['id']}/answer", json={"key": "move"}).status_code == 404
        c.post("/api/judges/day", json={"action": "stop"})


def test_unity_state_fills_the_server():
    with TestClient(app) as c:
        c.post("/api/judges/day", json={"action": "start", "speed": 1})
        with c.websocket_connect("/ws/unity") as ws:
            ws.receive_text()
            ws.send_text('{"type":"unity_state","reason":"connected","tables":[{"table":"T2","state":"occupied","guests":3},'
                         '{"table":"T4","state":"dirty"},{"table":"T6","state":"spill"}]}')
            for _ in range(20):
                m = ws.receive_json()
                if m.get("type") == "unity_state_result":
                    break
            assert set(m["changed"]) == {"T2", "T4", "T6"}
        t = {x["table_id"]: x for x in data.get_tables()}
        assert t["T2"]["state"] == "Occupied" and t["T2"]["guests"] == 3
        assert t["T4"]["state"] == "Needs Cleaning" and t["T6"]["state"] == "Spill Alert"
        c.post("/api/judges/day", json={"action": "stop"})


def test_cups_keep_a_table_dirty_and_bags_mean_left_behind():
    tv = TableVision({"vote_frames": 3})
    tv.set_rois([{"camera": "C", "tables": {"T1": [[0.1, 0.1], [0.5, 0.1], [0.5, 0.5], [0.1, 0.5]]}}])
    cup = {"name": "cup", "conf": 0.8, "bbox": [0.25, 0.25, 0.3, 0.3]}
    staff = {"name": "staff_hall_1", "conf": 0.9, "bbox": [0.2, 0.1, 0.3, 0.45]}
    now = 1000.0
    for k in range(4):
        tv.update("C", [cup, staff], ts=now + k)
        ch = tv.decide({"T1": "Needs Cleaning"}, now=now + k + 5)
        assert not ch                                       # staff there but the cup is still on the table
    for k in range(4, 8):
        tv.update("C", [staff], ts=now + k)
        ch = tv.decide({"T1": "Needs Cleaning"}, now=now + k + 5)
    assert ch and ch[0][1] == "Clean"
    bag = {"name": "bag", "conf": 0.8, "bbox": [0.25, 0.25, 0.32, 0.32]}
    for k in range(8, 12):
        tv.update("C", [bag], ts=now + k)
        ch = tv.decide({"T1": "Clean"}, now=now + k + 0.1)
    assert ch and ch[0][1] == "Left Behind"
