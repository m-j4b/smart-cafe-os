"""'Try it yourself' waits for the guest at every step: the free water at seating is not the guest's order."""
import os
import time

os.environ.setdefault("CAFE_ARDUINO_PORT", " ")
from fastapi.testclient import TestClient

from backend.app import app, data, judges_router


def _wait(fn, s=30):
    end = time.time() + s
    while time.time() < end:
        if fn():
            return True
        time.sleep(0.25)
    return False


def test_the_guest_orders_after_the_water_and_the_steps_follow_their_own_order():
    day = judges_router.day
    with TestClient(app) as c:
        c.post("/api/judges/day", json={"action": "start", "speed": 1})
        try:
            j = c.post("/api/journey/start", json={"persona": "regular"}).json()
            url = f"/api/journey/{j['id']}"
            c.post(url + "/step", json={"step": "enter"})
            free = sorted((t for t in data.get_tables() if t["state"] == "Clean" and not t["guests"] and t["table_id"] != "T15"),
                          key=lambda t: t.get("seats") or 4)
            assert c.post(url + "/step", json={"step": "sit", "table": free[0]["table_id"]}).status_code == 200
            table = c.get(url).json()["table"]
            assert _wait(lambda: any(o["source"] == "table_open" and o["prep_status"] == "picked_up" for o in data.get_orders(table, True)))
            s = c.get(url).json()
            assert s["step"] == "sit" and s["orders"] == [] and s["water"]        # water came: still the guest's turn
            loc = c.post(url + "/step", json={"step": "nfc"}).json()["order_url"]
            assert c.get(url).json()["step"] == "nfc"
            token = c.get(loc, follow_redirects=False).headers["location"].split("#s=")[1]
            r = c.post("/api/qr/orders", headers={"X-Table-Session": token},
                       json={"items": [{"item_code": "americano_m_hot", "qty": 1, "mods": []}]})
            assert r.status_code == 200, r.text
            s = c.get(url).json()
            assert s["step"] == "order" and len(s["orders"]) == 1 and s["orders"][0]["pickup_no"]
            seen = set()

            def served():
                s = c.get(url).json()
                seen.add(s["orders"][0]["prep_status"])
                return s["step"] == "served"
            assert _wait(served, 150), seen
            assert "after" not in (c.get(url).json()["step"],) and day.journey_live == j["id"]
            assert c.post(url + "/step", json={"step": "leave"}).json()["step"] == "after"
            print("prep steps seen:", seen)
        finally:
            c.post("/api/judges/day", json={"action": "stop"})
