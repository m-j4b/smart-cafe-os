"""Test orders on the virtual table T15, and the "try it yourself" guest's own table."""
import os
import time

os.environ.setdefault("CAFE_ARDUINO_PORT", " ")
from fastapi.testclient import TestClient

from backend import app as app_module
from backend.app import app, data, desk, judges_router, sessions, tags

day = judges_router.day


def _item():
    """Something the bar can still make: the tests before this one use up stock."""
    blocked = app_module.stock_router.blocked()
    m = next(m for m in data.get_menu() if m["stock_qty"] >= 3 and m["item_code"] not in blocked
             and m["item_code"] != "water_bottle" and m.get("available", True))
    return {"items": [{"item_code": m["item_code"], "qty": 1}]}


def _tap(c, url):
    loc = c.get(url, follow_redirects=False).headers["location"]
    return {"X-Table-Session": loc.split("#s=")[1]}


def _table(c, h):
    return c.get("/api/session", headers=h).json()["table_id"]


def _wait(fn, s=20):
    end = time.time() + s
    while time.time() < end:
        if fn():
            return True
        time.sleep(0.1)
    return False


def test_test_order_goes_to_t15_and_survives_the_simulated_guests():
    with TestClient(app) as c:
        try:
            c.post("/api/judges/day", json={"action": "start", "speed": 2})
            assert "T15" not in [t["table_id"] for t in c.get("/api/tables").json()]
            assert "T15" not in [t["table"] for t in c.get("/api/world").json()["tables"]]
            m = c.get("/api/qr/menu").json()
            assert m["tap_tables"] == ["T15"] and "T15" in m["order_tables"] and "T15" not in m["tables"]
            for url in ("/nfc/demo/T3", f"/t/{tags.code('T3')}", "/nfc/demo/T15"):      # every tap: the virtual table
                h = _tap(c, url)
                assert _table(c, h) == "T15"
            for t in [t["table_id"] for t in data.get_tables()]:    # simulated guests sit and leave everywhere
                data.seat_guests(t, 2)
                data.guests_left(t)
                data.set_table_state(t, "Clean", by="staff")
            assert _table(c, h) == "T15"
            r = c.post("/api/qr/orders", headers=h, json=_item())
            assert r.status_code == 200 and r.json()["status"] == "auto_approved", r.text
            o = r.json()["order"]
            assert o["table_id"] == "T15"
            url = f"/api/qr/orders/{o['order_id']}?token={r.json()['token']}"
            assert _wait(lambda: c.get(url).json()["prep_status"] == "picked_up", 60), c.get(url).json()["prep_status"]
            assert c.get("/api/tab?table=T15", headers=h).json()["total_jod"] > 0
            assert c.post("/api/call_staff", headers=h, json={"table_id": "T15"}).status_code == 200
            assert c.post("/api/bill/request", headers=h, json={"table_id": "T15"}).status_code == 200
            assert _wait(lambda: sessions.get(h["X-Table-Session"]) is None, 30)      # paid: like any table
            h = _tap(c, "/nfc/demo/T15")                                              # the next person: an empty bill
            assert c.get("/api/tab?table=T15", headers=h).json()["orders"] == []
            h = _tap(c, "/nfc/demo/T15?present=0")                                    # the fake-order demo still works
            assert c.post("/api/qr/orders", headers=h, json=_item()).json()["status"] == "pending_approval"
        finally:
            c.post("/api/judges/day", json={"action": "stop"})


def test_trial_guest_orders_only_at_the_table_they_sit_at():
    with TestClient(app) as c:
        try:
            c.post("/api/judges/day", json={"action": "start", "speed": 1})
            j = c.post("/api/journey/start", json={"persona": "regular"}).json()
            step = lambda **k: c.post(f"/api/journey/{j['id']}/step", json=k)
            step(step="enter")
            assert c.get("/api/qr/menu").json()["tap_tables"] == ["T15"]             # not seated yet
            free = [t["table_id"] for t in data.get_tables() if t["state"] == "Clean" and not t["guests"]]
            mine, other = free[0], free[1]
            assert step(step="sit", table=mine).status_code == 200
            assert c.get("/api/qr/menu").json()["tap_tables"] == [mine]
            assert _table(c, _tap(c, f"/nfc/demo/{other}")) == mine                  # another tag: still their table
            h = _tap(c, f"/nfc/demo/{mine}")
            # the 3D scene says the guest left, and the table is cleaned, while the person is still sitting there
            c.post("/api/sim/event", json={"type": "event", "event": "guest_left", "table": mine, "payload": {}})
            day.parties.pop(mine, None)
            data.guests_left(mine)
            data.set_table_state(mine, "Clean", by="unity_state")
            assert _table(c, h) == mine
            assert c.post("/api/qr/orders", headers=h, json=_item()).json()["order"]["table_id"] == mine
            assert step(step="leave").json()["step"] == "after"
            assert _wait(lambda: sessions.get(h["X-Table-Session"]) is None)          # they left: the session ends
            assert c.get("/api/qr/menu").json()["tap_tables"] == ["T15"]
        finally:
            c.post("/api/judges/day", json={"action": "stop"})


def test_session_follows_a_guest_the_waiter_moves():
    s = sessions.create("T2")
    sessions.move("T2", "T4")
    assert sessions.get(s["token"])["table_id"] == "T4"
    with TestClient(app) as c:
        h = {"X-Table-Session": s["token"]}
        assert c.get("/api/tab?table=T2", headers=h).status_code == 200              # the open page still says T2
        assert c.get("/api/tab?table=T9", headers=h).status_code == 403
    sessions.end_table("T4")
