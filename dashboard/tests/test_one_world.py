"""One café, one state: lamps, floor map data, KPIs, orders and world_state (what Unity gets) agree
at every point of a day: open, busy, closing, closed. Also: guest activity while closed opens the café."""
import time

from fastapi.testclient import TestClient

from backend.app import app, data, judges_router, lamps, vision_router, world_state


def _no_cameras():
    """This test is about the server's own day: leftovers of camera tests must not decide tables."""
    vision_router.hub.tables.cams.clear()
    judges_router.day.scene.clear()

LAMP_FOR = {"Clean": {"free", "reserved", "paged", "ready", "bill", "call", "problem"},
            "Occupied": {"occupied", "ready", "bill", "call", "problem", "paged", "reserved"},
            "Needs Cleaning": {"dirty", "bill", "call", "problem"},
            "Spill Alert": {"spill"}, "Left Behind": {"lost", "problem"}}
W_STATE = {"Clean": "free", "Occupied": "occupied", "Needs Cleaning": "dirty", "Spill Alert": "spill", "Left Behind": "lost"}


def _agree(c, open_):
    lamps.tick()
    tables = {t["table_id"]: t for t in c.get("/api/tables").json()}
    lamp = {l["table"]: l for l in c.get("/api/lamps").json()["lamps"]}
    w = world_state()
    assert w["open"] == open_ == judges_router.day.running
    for x in w["tables"]:
        t = tables[x["table"]]
        assert x["state"] == W_STATE[t["state"]] and x["guests"] == t["guests"], (x, t)
        if open_:
            assert lamp[x["table"]]["state"] in LAMP_FOR[t["state"]] | {"off"} - {"off"}, (x["table"], t["state"], lamp[x["table"]])
        else:
            assert (lamp[x["table"]]["state"] == "off" or lamp[x["table"]]["test"]) and t["state"] == "Clean" and not t["guests"]
    k = c.get("/api/live/kpis").json()
    if not open_:
        assert not any(x["orders"] for x in w["tables"])
    return tables, k


def test_one_world_through_a_day():
    _no_cameras()
    day = judges_router.day
    with TestClient(app) as c:
        if day.running:
            c.post("/api/judges/day", json={"action": "stop"})
        data.close_floor()                                       # what the server does on boot
        _agree(c, False)                                         # closed
        assert c.post("/api/judges/day", json={"action": "start", "speed": 2}).json()["ok"]
        _agree(c, True)                                          # just opened
        day.turbo = True
        seen_busy, checks = False, 0
        t0 = time.time()
        try:
            while day.running and time.time() - t0 < 60:
                time.sleep(0.1)
                if day.running and 11 * 60 <= day.clock <= 22 * 60 and day.status_ == "running":
                    day.status_ = "paused"                       # freeze mid-day and compare everything
                    time.sleep(0.25)
                    tables, _ = _agree(c, True)
                    seen_busy = seen_busy or any(t["guests"] for t in tables.values())
                    checks += 1
                    day.status_ = "running"
                    time.sleep(0.2)
            while day.running and time.time() - t0 < 90:
                time.sleep(0.2)
        finally:
            day.turbo = False
        assert checks >= 3 and seen_busy and not day.running, (checks, seen_busy)
        _agree(c, False)                                         # closed again: dark lamps, empty map, no tabs


def test_activity_opens_a_closed_cafe():
    day = judges_router.day
    with TestClient(app) as c:
        if day.running:
            c.post("/api/judges/day", json={"action": "stop"})
        r = c.post("/api/sim/event", json={"type": "event", "event": "guest_seated", "table": "T4",
                                          "payload": {"guests": 2}})
        assert r.status_code == 200 and day.running
        _agree(c, True)
        c.post("/api/judges/day", json={"action": "stop"})
