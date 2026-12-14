"""Per-staff counters come from the cameras: the system says what happened, YOLO's uniform class says who."""
from backend.host import Host
from backend.staff_vision import StaffVision
from backend.table_vision import TableVision


def box(name, x, y, conf=0.9):
    return {"name": name, "conf": conf, "bbox": [x - 0.03, y - 0.2, x + 0.03, y]}


def setup():
    tv = TableVision()
    tv.set_rois([{"camera": "Cam_Hall", "tables": {"T5": [[0.4, 0.6], [0.6, 0.6], [0.6, 0.8], [0.4, 0.8]]}},
                 {"camera": "Cam_Barista", "tables": {}}])
    tv.last["T5"] = {"state": "Occupied"}
    h = Host()
    sv = StaffVision(tv)
    h.vision = sv
    sv.on_credit = h.vision_credit
    sv.head = h.head
    return h, sv


def test_delivery_credited_to_who_the_camera_saw():
    h, sv = setup()
    h.credit("H1", "delivered", "T5")                 # system says: order reached T5 (expected H1)
    assert h.staff["H1"]["work"]["delivered"] == 0 and h.staff["H1"]["sys"]["delivered"] == 1
    t = 1000.0
    for k in range(5):                                # the camera sees H2 (not H1) at T5
        b = [box("staff_hall_2", 0.5, 0.75)]
        sv.update("Cam_Hall", "table_cam", b, ts=t + k * 0.5)
    import time
    sv.pending[0]["from"], sv.pending[0]["until"] = 0, time.time() + 99
    sv.update("Cam_Hall", "table_cam", [box("staff_hall_2", 0.5, 0.75)], ts=t + 3)
    b = [box("staff_hall_2", 0.5, 0.75)]
    sv.update("Cam_Hall", "table_cam", b, ts=t + 3.5)
    assert h.staff["H2"]["work"]["delivered"] == 1 and h.staff["H1"]["work"]["delivered"] == 0
    assert "T5" in h.staff["H2"]["tables"]           # stayed at an occupied table = served it
    assert b[0]["staff_id"] == "H2" and b[0]["tag"].startswith("H2 · 🍽️ 1")


def test_barista_drinks_and_nobody_seen():
    h, sv = setup()
    import time
    now = time.time()
    sv.update("Cam_Barista", "barista_cam", [box("staff_kitchen_1", 0.5, 0.9)], ts=now)
    h.credit("K1", "prepared", None, 3)
    assert h.staff["K1"]["work"]["prepared"] == 3
    h.credit("H3", "delivered", "T9")                 # nobody ever seen at T9 -> not counted
    sv.pending[-1]["until"] = 0
    sv.update("Cam_Barista", "barista_cam", [], ts=now + 1)
    assert h.staff["H3"]["work"]["delivered"] == 0 and sv.status()["missed"] == 1


def test_customers_are_never_tagged():
    h, sv = setup()
    b = [box("customer_regular", 0.5, 0.75)]
    sv.update("Cam_Hall", "table_cam", b)
    assert "tag" not in b[0]
