"""Unity <-> dashboard link: YOLO on every camera -> table states, and one day control for both sides.

Runs without Unity and without a real YOLO model: a fake Unity socket sends the table map and
background frames of several cameras, and a fake model returns the boxes the test wants.
"""
import io
import json
import os
import time

os.environ.setdefault("CAFE_VISION_OCCUPIED_S", "0.6")
os.environ.setdefault("CAFE_VISION_EMPTY_S", "0.6")
os.environ.setdefault("CAFE_VISION_CLEAN_S", "0.6")
os.environ.setdefault("CAFE_VISION_VOTE_FRAMES", "3")

from fastapi.testclient import TestClient  # noqa: E402

from backend.app import app, data, judges_router, vision_router  # noqa: E402
from backend.table_vision import TableVision, inside  # noqa: E402

T1_POLY = [[0.10, 0.50], [0.40, 0.50], [0.40, 0.90], [0.10, 0.90]]     # T1 in camera Cam_Hall_Front
T2_POLY = [[0.60, 0.50], [0.90, 0.50], [0.90, 0.90], [0.60, 0.90]]
CURRENT = {"boxes": []}


def _jpg():
    from PIL import Image
    b = io.BytesIO()
    Image.new("RGB", (64, 48), (90, 90, 90)).save(b, "JPEG")
    return b.getvalue()


def _camf(name, jpg):
    n = name.encode()
    return b"CAMF" + bytes([len(n)]) + n + jpg


class _FakeModel:
    """Stands in for YoloWorker.detect: returns CURRENT boxes for every picture."""


def _install_fake_yolo(w):
    def fake_load():
        w.models, w.error = [("people", _FakeModel(), {}, "fake.pt")], ""
        return True
    w._load = fake_load
    w.detect = lambda img: [dict(b) for b in CURRENT["boxes"]]


def box(name, x0, y0, x1, y1, conf=0.9):
    return {"cls": 0, "name": name, "ar": name, "model": "people", "conf": conf, "bbox": [x0, y0, x1, y1]}


def test_geometry():
    assert inside((0.2, 0.8), [(0.1, 0.5), (0.4, 0.5), (0.4, 0.9), (0.1, 0.9)])
    assert not inside((0.5, 0.8), [(0.1, 0.5), (0.4, 0.5), (0.4, 0.9), (0.1, 0.9)])
    tv = TableVision({"vote_frames": 3, "occupied_min_seconds": 0, "empty_min_seconds": 0, "clean_staff_seconds": 0})
    tv.set_rois([{"camera": "A", "tables": {"T1": T1_POLY}}, {"camera": "B", "tables": {"T1": [[0, 0], [0.01, 0], [0.01, 0.01]]}}])
    assert tv.best["T1"] == ["A"]                       # tiny / unusable views are ignored
    now = time.time()
    for i in range(3):
        tv.update("A", [box("customer_regular", 0.15, 0.3, 0.25, 0.85)], now + i)
        ch = tv.decide({"T1": "Clean"}, now + i + 0.1)
    assert ch and ch[0][:2] == ("T1", "Occupied")
    for i in range(3):
        tv.update("A", [], now + 10 + i)
        ch = tv.decide({"T1": "Occupied"}, now + 10 + i + 0.1)
    assert ch and ch[0][1] == "Needs Cleaning"
    tv.update("A", [box("staff_hall_1", 0.15, 0.3, 0.25, 0.85)], now + 20)
    tv.decide({"T1": "Needs Cleaning"}, now + 20.1)
    ch = tv.decide({"T1": "Needs Cleaning"}, now + 20.2)
    assert ch and ch[0][1] == "Clean"
    tv.update("A", [box("customer_regular", 0.15, 0.3, 0.25, 0.85)], now + 30)
    assert tv.decide({"T1": "Spill Alert"}, now + 30.1) == []      # spill / left-behind are never overwritten


def _wait(pred, timeout=8):
    end = time.time() + timeout
    while time.time() < end:
        if pred():
            return True
        time.sleep(0.1)
    return False


def _state(t):
    return next(x for x in data.get_tables() if x["table_id"] == t)


def test_all_cameras_drive_table_states():
    hub = vision_router.hub
    judges_router.day.scene.clear()                 # no 3D-scene report to check the cameras against here
    _install_fake_yolo(hub.yolo)
    data.set_table_state("T1", "Clean", by="test")
    client = TestClient(app)
    with client.websocket_connect("/ws/vision") as unity, client.websocket_connect("/ws/vision/view") as view:
        view.receive_text()
        unity.send_text(json.dumps({"type": "hello", "active": "Cam_Kitchen_West", "active_alias": "kitchen_cam",
                                    "cameras": [{"index": 1, "camera": "Cam_Hall_Front", "alias": "table_cam"},
                                                {"index": 2, "camera": "Cam_Kitchen_West", "alias": "kitchen_cam"}],
                                    "table_rois": [{"camera": "Cam_Hall_Front", "alias": "table_cam",
                                                    "tables": {"T1": T1_POLY, "T2": T2_POLY}}]}))
        assert _wait(lambda: hub.tables.ready)
        jpg = _jpg()
        # the live view shows the kitchen; the hall camera is only analysed in the background
        CURRENT["boxes"] = [box("customer_regular", 0.15, 0.3, 0.25, 0.85), box("customer_child", 0.3, 0.4, 0.35, 0.8)]

        def feed_until(pred):
            end = time.time() + 8
            while time.time() < end and not pred():
                unity.send_bytes(_camf("Cam_Hall_Front", jpg))
                unity.send_bytes(_camf("Cam_Kitchen_West", jpg))
                time.sleep(0.15)
            return pred()

        assert feed_until(lambda: _state("T1")["state"] == "Occupied")
        assert _state("T1")["guests"] == 2
        assert _state("T2")["state"] != "Occupied"          # nobody's feet inside T2
        CURRENT["boxes"] = []
        assert feed_until(lambda: _state("T1")["state"] == "Needs Cleaning")
        CURRENT["boxes"] = [box("staff_hall_2", 0.2, 0.3, 0.3, 0.85)]
        assert feed_until(lambda: _state("T1")["state"] == "Clean")
        assert hub.analysis_frames > 5 and "Cam_Kitchen_West" in hub.tables.cams
        st = client.get("/api/vision/live/tables").json()
        assert st["ready"] and "T1" in st["tables"]
        audit = json.dumps(data.get_audit()[:40])
        assert "camera" in audit


def test_one_day_control_for_unity_and_dashboard():
    client = TestClient(app)
    day = judges_router.day
    # Unity presses Play: welcome says no day -> Unity asks the server to start it -> server commands Unity
    with client.websocket_connect("/ws/unity") as unity:
        welcome = json.loads(unity.receive_text())
        assert welcome["type"] == "welcome" and welcome["day_running"] is False
        unity.send_text(json.dumps({"type": "day_request", "action": "start", "speed": 5}))
        cmd = json.loads(unity.receive_text())
        assert cmd["scenario"] == "start_normal_day" and cmd["origin"] == "unity" and cmd["speed"] == 5
        unity.send_text(json.dumps({"type": "ack", "command_id": cmd["id"]}))
        res = json.loads(unity.receive_text())
        while res.get("type") != "day_request_result":
            res = json.loads(unity.receive_text())
        assert res["ok"] and day.running and day.mode == "unity"
        # the dashboard's pause reaches Unity
        assert client.post("/api/judges/day", json={"action": "pause"}).json()["ok"]
        m = json.loads(unity.receive_text())
        while m.get("scenario") != "pause_day":
            m = json.loads(unity.receive_text())
        client.post("/api/judges/day", json={"action": "stop"})
    # a day started on the dashboard without Unity moves into Unity when Unity connects, same clock
    assert client.post("/api/judges/day", json={"action": "start", "speed": 2}).json()["mode"] == "demo"
    day.clock = 9 * 60 + 30
    with client.websocket_connect("/ws/unity") as unity:
        assert json.loads(unity.receive_text())["day_running"] is True
        m = json.loads(unity.receive_text())
        while m.get("scenario") != "start_normal_day":
            m = json.loads(unity.receive_text())
        assert m["day"]["open"].startswith("09:3") and m["origin"] == "unity_joined"
        assert day.mode == "unity"
        client.post("/api/judges/day", json={"action": "stop"})


def test_unity_reconnect_keeps_the_days_sales():
    """Root cause of "0 sales after a full day on Render": every Unity (re)connect restarted the day and wiped
    its stats and its start time, so the books at closing saw no orders. Now Unity joins the SAME day."""
    from backend.app import _close_books
    client = TestClient(app)
    day = judges_router.day
    assert client.post("/api/judges/day", json={"action": "start", "speed": 2}).json()["ok"]
    date0, start0 = day.today, day.started_real
    code = next(m["item_code"] for m in data.get_menu() if m.get("available", True))
    data.create_order("T3", [{"item_code": code, "qty": 1}])
    day.stats["guests"] += 3
    day.stats["groups"] += 1
    for _ in range(2):                                     # Unity connects, drops, connects again
        with client.websocket_connect("/ws/unity") as unity:
            json.loads(unity.receive_text())
            unity.send_text(json.dumps({"type": "day_request", "action": "start", "speed": 2}))   # autoStartDayOnPlay
            m = json.loads(unity.receive_text())
            while m.get("type") != "day_request_result":
                m = json.loads(unity.receive_text())
    assert day.today == date0 and day.started_real == start0 and day.stats["guests"] >= 3
    row = _close_books(partial=True)
    assert row["orders"] >= 1 and row["guests"] >= 3 and row["date"] == date0.isoformat(), row
    client.post("/api/judges/day", json={"action": "stop"})


def test_second_unity_only_watches():
    """Several judges opening /sim: the first 3D café drives the day, the next one is told it's busy."""
    client = TestClient(app)
    with client.websocket_connect("/ws/unity") as first:
        assert json.loads(first.receive_text())["type"] == "welcome"
        first.send_text(json.dumps({"type": "ping"}))
        with client.websocket_connect("/ws/unity") as second:
            m = json.loads(second.receive_text())
            assert m["type"] == "busy" and m["watch_url"]
        first.send_text(json.dumps({"type": "ping"}))
        while json.loads(first.receive_text()).get("type") != "pong":
            pass
    assert client.get("/sim", follow_redirects=False).status_code in (200, 307)
    judges_router.day.status_ == "running" and client.post("/api/judges/day", json={"action": "stop"})


def test_world_state_and_skip_days():
    """One café state for every screen and Unity; "skip days" really runs the days through the agent and books them."""
    import time as _t
    from backend.app import ledger
    with TestClient(app) as client:
        _world_and_skip(client, ledger, _t)


def _world_and_skip(client, ledger, _t):
    w = client.get("/api/world").json()
    assert w["type"] == "world_state" and len(w["tables"]) == 14 and {"state", "guests", "orders", "lamp"} <= set(w["tables"][0])
    assert client.post("/api/judges/scene", json={"action": "peak"}).status_code == 200
    assert client.post("/api/judges/scene", json={"action": "uniform_violation", "staff_id": "K1", "violation": "x"}).status_code == 400
    before = len([d for d in ledger.days if d["source"] == "تخطي سريع"])
    assert client.post("/api/judges/skip", json={"days": 1}).json()["running"]
    t0 = _t.time()
    while client.get("/api/judges/skip").json()["running"] and _t.time() - t0 < 90:
        _t.sleep(0.5)
    k = client.get("/api/judges/skip").json()
    assert k["done"] == 1 and k["days"][0]["guests"] > 0 and not k["error"], k
    assert len([d for d in ledger.days if d["source"] == "تخطي سريع"]) == before + 1
