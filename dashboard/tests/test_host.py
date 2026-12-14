"""Reservations, waiting list with table pager, staff breaks: the agent decides with its own rules."""
import time

from fastapi.testclient import TestClient

from backend.app import app, data, judges_router, shift


def _wait(fn, timeout=8):
    end = time.time() + timeout
    while time.time() < end:
        v = fn()
        if v:
            return v
        time.sleep(0.15)
    return None


def test_bookings_waitlist_and_breaks():
    day = judges_router.day
    shift.enabled = shift.healthy = True
    with TestClient(app) as client:
        client.post("/api/judges/day", json={"action": "stop"})
        client.post("/api/judges/day", json={"action": "start", "speed": 1})
        client.post("/api/shift/goal", json={"goal": "شغّل الوردية"})
        day.timers = [t for t in day.timers if t[1].__name__ != "_phone_booking"]     # only our own bookings
        day.clock = 12 * 60
        day.crowd = 0                     # no random walk-ins: the café is quiet, so the break test is deterministic
        # booking: confirmed on the smallest fitting table
        r = client.post("/api/host/reservations", json={"guests": 4, "time": "19:00"}).json()["reservation"]
        res = _wait(lambda: (lambda x: x if x["status"] == "confirmed" else None)(day.host.reservations[r["id"]]))
        assert res and res["table"]
        seats = {t["table_id"]: t.get("seats") or 2 for t in data.get_tables()}
        assert seats[res["table"]] >= 4
        # big party -> manager decides
        big = client.post("/api/host/reservations", json={"guests": 9, "time": "20:00"}).json()["reservation"]
        assert _wait(lambda: day.host.reservations[big["id"]]["status"] == "awaiting_manager")
        ap = next(a for a in shift.approvals.values() if a.get("res_id") == big["id"])
        assert ap["status"] == "pending"
        # 15 min before: table held (blue), then the booked guests come in
        day.clock = 18 * 60 + 46
        shift.wake("tick")
        assert _wait(lambda: day.host.reservations[r["id"]]["status"] == "holding")
        assert res["table"] in day.host.held_tables(day.clock) or day.host.reservations[r["id"]]["table"] in day.host.held_tables(day.clock)
        client.post(f"/api/host/reservations/{r['id']}/arrive")
        day.clock += 1
        assert _wait(lambda: day.host.reservations[r["id"]]["status"] == "seated", 6)
        # waiting list: group gets a pager; the agent pages it when a table is free
        client.post("/api/judges/scenario", json={"scenario": "waitlist_group", "persona": "couple"})
        w = day.host.waiting()[0] if day.host.waiting() else list(day.host.waitlist.values())[-1]
        assert w["pager"].startswith("P-") and w["eta_min"] is not None
        assert _wait(lambda: w["status"] in ("called", "seated"))
        assert client.get(f"/api/host/pager/{w['id']}").json()["table"]
        # break: quiet cafe -> approved; second hall staff while one is out -> deferred
        day.crowd = 0
        for t in list(day.parties):        # the paged group finished: the floor is calm again
            day.parties.pop(t, None)
        for sid, s in day.host.staff.items():   # staff also ask for breaks by themselves: start from a clean roster
            s.update(status="working", request=None, since_min=day.clock - 30)
        assert client.post("/api/staff/H1/break_request", json={"reason": "غدا"}).json()["ok"]
        assert _wait(lambda: day.host.staff["H1"]["status"] == "on_break"), (day.host.staff["H1"], [s for r in list(shift.runs)[:4] for s in r["steps"]][:8])
        client.post("/api/staff/H2/break_request")
        assert _wait(lambda: (day.host.staff["H2"]["request"] or {}).get("deferrals", 0) >= 1)
        assert "H1" in day.host.staff["H2"]["request"]["decision_ar"] or "بالبريك" in day.host.staff["H2"]["request"]["decision_ar"]
        k = client.get("/api/live/kpis").json()
        assert "H1" in k["host"]["on_break"] and "profit_jod" in k["money"]
        client.post("/api/judges/day", json={"action": "stop"})


def test_judge_live_guest_flow_demo():
    day = judges_router.day
    with TestClient(app) as client:
        client.post("/api/judges/day", json={"action": "stop"})
        client.post("/api/judges/day", json={"action": "start", "speed": 1})
        t = next(x["table_id"] for x in data.get_tables() if x["state"] == "Clean" and not x.get("guests") and (x.get("seats") or 2) >= 4)
        assert client.post("/api/judges/scenario", json={"scenario": "guest_arrive", "persona": "friends_group", "table": t}).json()["ok"]
        assert _wait(lambda: next(x for x in data.get_tables() if x["table_id"] == t).get("guests"))
        before = client.get("/api/live/kpis").json()["orders"]["today"]
        client.post("/api/judges/scenario", json={"scenario": "guest_order", "persona": "friends_group", "table": t, "use_agent": False})
        assert _wait(lambda: client.get("/api/live/kpis").json()["orders"]["today"] > before)
        client.post("/api/judges/day", json={"action": "stop"})
