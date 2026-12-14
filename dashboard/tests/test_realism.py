"""Real-café behaviour: orders go straight to the bar, wrong orders get remade + compensated, quiet-time duties,
end-of-day bakery offers never under the margin floor, pairings learn, street cameras never label people."""
import time

from fastapi.testclient import TestClient

from backend import rules
from backend.app import app, data, judges_router, pantry, pairings, shift
from backend.live_vision import VisionHub
from backend.pairings import Pairings

day = judges_router.day


def test_only_fraud_discount_or_unmakeable_block_an_order():
    menu = {m["item_code"]: m for m in data.get_menu()}
    big = {"items": [{"item_code": "cappuccino_m_hot", "qty": 3}, {"item_code": "chocolate_cake_std_room", "qty": 3}], "discount_pct": 0}
    t = rules.evaluate(big, menu, {"declared_allergies": ["Milk"]}, {"max_total_jod": 10, "max_auto_discount": 0.1, "deplete_stock_at": 0})
    assert t and not rules.blocking(t)                      # big + allergy -> notes for staff, no manager stop
    disc = {"items": [{"item_code": "americano_m_hot", "qty": 1}], "discount_pct": 0.3}
    assert rules.blocking(rules.evaluate(disc, menu, {}, {"max_total_jod": 15, "max_auto_discount": 0.1, "deplete_stock_at": 0}))


def test_wrong_order_remake_and_compensation_and_duties_and_offer():
    with TestClient(app) as c:
      try:
        c.post("/api/judges/day", json={"action": "stop"})
        c.post("/api/judges/day", json={"action": "start", "speed": 1})
        c.post("/api/judges/day", json={"action": "pause"})
        day.clock = 10 * 60
        o = data.create_order("T3", [{"item_code": "latte_m_hot", "qty": 1}], 0.0, [], 2, "", "qr")["order"]
        day.parties["T3"] = {"persona": {"id": "regular", "guests": 2}, "seated": day.clock, "order_id": o["order_id"],
                             "order_at": day.clock, "leave_at": day.clock + 30, "bill_done": False, "own": True}
        day.orders.setdefault(o["order_id"], {"seen": day.clock - 20})
        day._open_incident(o, ("wrong_item", "حضّروا صنف غلط"), day.clock)
        shift.wake("tick")
        end = time.time() + 6
        while time.time() < end and day.open_incidents():
            time.sleep(0.2)
        inc = list(day.incidents.values())[-1]
        assert inc["status"] in ("fixing", "fixed") and inc["fix_by"] == "agent"
        assert inc["waste_jod"] > 0                           # the wrong latte was thrown away
        # quiet floor -> the agent hands out real duties to idle hall staff
        end = time.time() + 6
        while time.time() < end and not any(t["type"] in ("prep_mise", "wipe_tables", "restock_bar", "check_restroom",
                                                         "take_out_trash", "mop_floor", "clean_machine", "tidy_storage")
                                            for t in shift.tasks.values()):
            shift.wake("tick"); time.sleep(0.3)
        duty = [t for t in shift.tasks.values() if t.get("minutes")]
        from backend.brain import Planner
        assert duty and all(d["staff"].startswith("K") if d["type"] in Planner.KITCHEN_DUTIES else d["staff"].startswith("H")
                            for d in duty)                 # hall staff never sent behind the bar / into the kitchen
        # end-of-day bakery: offer created, never under cost + margin floor
        r = shift._clearance_offer({"item_code": "croissant_zaatar_std_warm", "discount_pct": 60})
        m = next(x for x in data.get_menu() if x["item_code"] == "croissant_zaatar_std_warm")
        assert r["ok"] and m["offer_price_jod"] > float(m["cost_jod"]) and r["margin_pct"] >= 15
        day.end_clearance()
        assert not [x["item_code"] for x in data.get_menu() if x.get("offer_pct")]
      finally:
        c.post("/api/judges/day", json={"action": "stop"})
        day.end_clearance()


def test_pairings_learn_and_suggest(tmp_path):
    p = Pairings(tmp_path / "p.json")
    assert p.seeded()                                       # starts from the 500 scenarios
    n = p.orders
    for _ in range(5):
        p.learn([{"item_code": "chocolate_cake_std_room", "qty": 1}, {"item_code": "english_breakfast_tea_m_hot", "qty": 1}], "sim")
    assert p.orders == n + 5
    sc, why = p.score(["chocolate_cake_std_room"], "english_breakfast_tea_m_hot")
    assert sc > 0 and "%" in why


def test_street_cameras_never_label_people():
    hub = VisionHub()
    hub.hello = {"cameras": [{"camera": "Cam_Parking", "alias": "parking_cam"}]}
    det = {"camera": "Cam_Parking", "boxes": [{"name": "customer_regular", "bbox": [0.1, 0.1, 0.2, 0.5], "conf": 0.9},
                                              {"name": "car", "bbox": [0.3, 0.3, 0.6, 0.6], "conf": 0.9}]}
    out = hub._scope(det)
    assert [b["name"] for b in out["boxes"]] == ["car"]


def test_guest_journey_through_the_real_pipeline():
    with TestClient(app) as c:
        try:
            c.post("/api/judges/day", json={"action": "stop"})
            j = c.post("/api/journey/start", json={"persona": "couple"}).json()
            assert day.running and j["id"].startswith("J-")
            c.post(f"/api/journey/{j['id']}/step", json={"step": "enter"})
            free = next(t["table_id"] for t in data.get_tables() if t["state"] == "Clean" and not t.get("guests")
                        and t["table_id"] not in day.parties)
            r = c.post(f"/api/journey/{j['id']}/step", json={"step": "sit", "table": free}).json()
            assert r["table"] == free and day.parties[free]["own"] is False
            assert c.post(f"/api/journey/{j['id']}/step", json={"step": "nfc"}).json()["order_url"].endswith(free)
            tok = c.get(f"/nfc/demo/{free}", follow_redirects=False).headers["location"].split("#s=")[1]
            o = c.post("/api/qr/orders", headers={"X-Table-Session": tok},
                       json={"items": [{"item_code": "chocolate_cake_std_room", "qty": 1}]}).json()
            assert o["status"] == "auto_approved"                     # no manager approval for a normal order
            st = c.get(f"/api/journey/{j['id']}").json()
            assert st["step"] == "order" and st["orders"] and st["suggestions"]
            c.post(f"/api/journey/{j['id']}/step", json={"step": "leave", "forget": "شنطة"})
            time.sleep(2.5)
            assert data.get_table(free)["state"] in ("Needs Cleaning", "Left Behind", "Clean")
        finally:
            c.post("/api/judges/day", json={"action": "stop"})


def test_staff_numbers():
    b = {x["id"]: x for x in day.host.board()}
    assert {"K1", "H1", "C"} <= set(b) and "head_ar" in b["K1"]
