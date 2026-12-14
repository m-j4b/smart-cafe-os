"""Live camera relay: Unity -> /ws/vision -> /ws/vision/view, switch_camera back to Unity, YOLO boxes."""
import io
import json
import time

from fastapi.testclient import TestClient

from backend.app import app, vision_router


def _jpg():
    from PIL import Image
    b = io.BytesIO()
    Image.new("RGB", (640, 480), (40, 60, 90)).save(b, "JPEG")
    return b.getvalue()


class _Box:
    def __init__(self):
        import numpy as np
        self.xyxy = [np.array([64.0, 48.0, 320.0, 432.0])]
        self.cls = [np.array(5)]
        self.conf = [np.array(0.91)]


class _Model:
    names = {5: "staff_cashier"}

    def predict(self, img, **kw):
        return [type("R", (), {"boxes": [_Box()]})()]


def test_relay_switch_and_boxes():
    hub = vision_router.hub
    w = hub.yolo

    def fake_load():
        w.models, w.error = [("people", _Model(), _Model.names, "fake.pt")], ""
        return True
    w._load = fake_load
    w.__dict__.pop("detect", None)       # another test may have replaced detect on the shared worker
    fake_load()                          # (and the worker thread may already be running)
    client = TestClient(app)
    with client.websocket_connect("/ws/vision") as unity, client.websocket_connect("/ws/vision/view") as view:
        assert json.loads(view.receive_text())["type"] == "vision_status"
        unity.send_text(json.dumps({"type": "hello", "cameras": [{"index": 7, "camera": "Cam_Kitchen_West", "alias": "kitchen_cam"}],
                                    "active": "Cam_Hall_Front", "active_alias": "table_cam"}))
        view.send_text(json.dumps({"type": "switch_camera", "alias": "kitchen_cam"}))
        assert json.loads(unity.receive_text()) == {"type": "switch_camera", "alias": "kitchen_cam"}
        unity.send_bytes(_jpg())
        got_frame = got_boxes = False
        deadline = time.time() + 10
        while time.time() < deadline and not (got_frame and got_boxes):
            m = view.receive()
            if m.get("bytes"):
                got_frame = m["bytes"][:2] == b"\xff\xd8"
            elif m.get("text"):
                d = json.loads(m["text"])
                if d["type"] == "detections":
                    b = d["boxes"][0]
                    assert b["name"] == "staff_cashier" and b["ar"] == "كاشير C"
                    assert b["bbox"] == [0.1, 0.1, 0.5, 0.9]
                    got_boxes = True
        assert got_frame and got_boxes


def test_fourteen_tables():
    ids = [t["table_id"] for t in TestClient(app).get("/api/tables").json()]
    assert ids == [f"T{i}" for i in range(1, 15)]


def test_find_models_packs_unzipped_folders(tmp_path, monkeypatch):
    import zipfile
    from backend import live_vision as lv
    for name in ("best", "tables"):
        d = tmp_path / "yolo" / name / "data"
        d.mkdir(parents=True)
        (d.parent / "data.pkl").write_bytes(b"pkl")
        (d.parent / "version").write_text("3")
        (d / "0").write_bytes(b"\0" * 8)
    monkeypatch.setattr(lv, "YOLO_DIR", tmp_path / "yolo")
    monkeypatch.setattr(lv, "PACK_DIR", tmp_path / "packed")
    for k in ("CAFE_YOLO_MODEL", "CAFE_YOLO_PEOPLE", "CAFE_YOLO_TABLES"):
        monkeypatch.delenv(k, raising=False)
    found = dict(lv.find_models())
    assert set(found) == {"people", "tables"}
    with zipfile.ZipFile(found["people"]) as z:
        names = z.namelist()
    assert names[0] == "best/data.pkl" and "best/data/0" in names and "best/version" in names
