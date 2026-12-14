"""A spill from start to end: it happens, it is seen, the agent sends someone with a mop and a wet-floor sign,
remakes the guest's drink, checks it is gone and takes the sign away. Lamps: few colours, red for a spill."""
import asyncio

from backend.app import data, judges_router, lamps
from backend import lamps as L


def test_spill_lifecycle_and_lamp():
    day = judges_router.day

    async def run():
        day.reset()
        day.status_ = "running"
        day.loop = asyncio.get_running_loop()
        sent, said = [], []

        async def to_unity(msg):
            sent.append(msg)

        async def agent(title, lines, kind="info", table=None, action=None, **kw):
            said.append((title, lines, action, kw))
            if action:
                await to_unity({"type": "agent_action", "action": action, "table": table, **kw})
        old_u, old_a = day.to_unity, day.agent
        day.to_unity, day.agent = to_unity, agent
        try:
            t = "T2"
            day.parties[t] = {"persona": {"id": "regular", "guests": 2}, "seated": day.clock, "order_id": None,
                              "order_at": None, "leave_at": None, "bill_done": False, "own": False}
            data.set_table_state(t, "Occupied")
            s = await day.spills.happen(t, cause="guest_knock", size="large", spot="floor")
            assert any(m["type"] == "spawn_spill" and m["table"] == t for m in sent)
            for _ in range(40):                       # walk the sim clock minute by minute
                day.clock += 0.5
                due = [x for x in day.timers if x[0] <= day.clock]
                day.timers = [x for x in day.timers if x[0] > day.clock]
                for _, fn, args in sorted(due, key=lambda x: x[0]):
                    await fn(*args)
                if s["status"] == "handling":
                    assert lamps.compute()[t]["state"] == "spill"
            acts = [a for _, _, a, _ in said]
            assert "clean_spill" in acts and "place_wet_sign" in acts and "remove_wet_sign" in acts
            assert s["status"] == "closed" and s["staff"] and s["verified_by"]
            assert next(x for x in data.get_tables() if x["table_id"] == t)["state"] == "Occupied"   # guests still there
        finally:
            day.to_unity, day.agent = old_u, old_a
            day.status_ = "idle"
            day.parties.clear()
            data.set_table_state("T2", "Clean")

    asyncio.run(run())


def test_lamp_colours_are_few():
    colours = {v[1] for v in L.STATES.values()}
    assert len(colours) <= 7
    assert L.STATES["call"][1] == L.STATES["bill"][1] == L.STATES["ready"][1]
    assert len(L.legend()) == len(L.GROUPS)


def test_floor_spill_from_unity_is_handled_by_id():
    day = judges_router.day

    async def run():
        day.reset()
        day.status_ = "running"
        day.mode = "unity"
        day.loop = asyncio.get_running_loop()
        said = []

        async def agent(title, lines, kind="info", table=None, action=None, **kw):
            said.append((action, kw))

        async def to_unity(msg):
            pass
        old_u, old_a = day.to_unity, day.agent
        day.to_unity, day.agent = to_unity, agent
        try:
            s = await day.spills.floor({"spill_id": "SP3", "area": "aisle", "severity": "high", "object": "coffee cup"})
            assert s["status"] == "handling" and s["table"] is None
            act = next(kw for a, kw in said if a == "clean_spill")
            assert act["spill_id"] == "SP3" and act["staff_id"]
            await day.spills.cleaned_id("SP3", "H2")
            assert s["status"] in ("drying", "closed") and s["staff"] == "H2"
        finally:
            day.to_unity, day.agent = old_u, old_a
            day.status_, day.mode = "idle", "demo"

    asyncio.run(run())


def test_trial_guest_keeps_the_table_session():
    from fastapi.testclient import TestClient
    from backend.app import app, sessions
    with TestClient(app) as c:
        c.post("/api/judges/day", json={"action": "start", "speed": 1})
        j = c.post("/api/journey/start", json={"persona": "wheelchair"}).json()
        c.post(f"/api/journey/{j['id']}/step", json={"step": "enter"})
        free = next(t["table_id"] for t in data.get_tables() if t["state"] == "Clean" and not t["guests"])
        assert c.post(f"/api/journey/{j['id']}/step", json={"step": "sit", "table": free}).status_code == 200
        loc = c.get(f"/nfc/demo/{free}", follow_redirects=False).headers["location"]
        tok = loc.split("#s=")[1]
        # Unity's table list or the cameras think the table is empty: the trial guest's session must survive
        import asyncio as _a
        _a.run(judges_router.sync_unity_state({"tables": [{"table": free, "state": "free", "guests": 0}]}))
        assert sessions.get(tok), "session ended while the trial guest is still seated"
        r = c.post("/api/qr/orders", headers={"X-Table-Session": tok},
                   json={"items": [{"item_code": "cappuccino_m_hot", "qty": 1, "mods": []}]})
        assert r.status_code == 200, r.text
        c.post(f"/api/journey/{j['id']}/step", json={"step": "leave"})
        c.post("/api/judges/day", json={"action": "stop"})


def test_wheelchair_seen_outside_gets_a_host_and_telegram_is_gone():
    import asyncio as _a
    from fastapi.testclient import TestClient
    from backend.app import app, shift
    from backend import shift_agent
    import inspect
    assert "telegram" not in inspect.getsource(shift_agent).lower()
    day = judges_router.day
    with TestClient(app) as c:
        c.post("/api/judges/day", json={"action": "start", "speed": 1})
        r = c.post("/api/sim/event", json={"event": "accessibility_detected", "payload": {
            "assist_id": "ACC2", "need": "wheelchair", "guests": 1, "camera": "outdoor_cam", "eta_s": 8}})
        assert r.status_code == 200
        st = c.get("/api/judges/state").json()
        assert any("استقبال" in (x.get("title_ar") or "") for x in st["reactions"])
        out = shift._message_send({"to": "manager", "text_ar": "تجربة"})
        assert out["delivered"] == ["dashboard"] and shift.inbox_mgr[0]["text_ar"] == "تجربة"
        c.post("/api/judges/day", json={"action": "stop"})
