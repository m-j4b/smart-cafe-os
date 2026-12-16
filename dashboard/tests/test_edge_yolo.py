"""YOLO in the viewer's browser: offered when the server's YOLO is off; its boxes come back like the server's own."""
import json

from fastapi.testclient import TestClient

from backend.app import app, vision_router


def test_browser_yolo_offered_and_used():
    hub = vision_router.hub
    was = hub.yolo.enabled
    hub.yolo.enabled = False                       # like Render: no YOLO on the server
    try:
        c = TestClient(app)
        info = c.get("/api/vision/edge").json()
        assert info["enabled"] and {m["slot"] for m in info["models"]} == {"people", "tables"}
        assert info["models"][0]["names"]
        r = c.get(info["models"][0]["url"])
        assert r.status_code == 200 and len(r.content) > 1_000_000
        hub.active = {"camera": None, "alias": None}
        with c.websocket_connect("/ws/vision/view") as ws:
            ws.receive_text()                       # status
            ws.send_text(json.dumps({"type": "edge_detections", "seq": 1, "fps": 1.5, "boxes": [
                {"cls": 0, "name": "customer_regular", "model": "people", "conf": 0.8, "bbox": [0.1, 0.2, 0.3, 0.6]}]}))
            for _ in range(5):
                m = json.loads(ws.receive_text())
                if m.get("type") == "detections":
                    break
            assert m["type"] == "detections" and m["edge"] and m["boxes"][0]["name"] == "customer_regular"
    finally:
        hub.yolo.enabled = was


def test_browser_yolo_not_offered_when_server_runs_yolo():
    hub = vision_router.hub
    was, models = hub.yolo.enabled, hub.yolo.models
    hub.yolo.enabled, hub.yolo.models = True, [("people", object(), {}, "x")]
    try:
        assert not TestClient(app).get("/api/vision/edge").json()["enabled"]
    finally:
        hub.yolo.enabled, hub.yolo.models = was, models
