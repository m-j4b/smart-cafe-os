"""The guest's order end to end: customised items priced by the server, the menu assistant, the water bottle at
seating, the agent batching the same drink for two tables, the ETA from its plan, staff watches, closing time."""
import time

from fastapi.testclient import TestClient

from backend.app import app, data, judges_router, modifiers, watches
from backend import day_sim, menu_chat


def _wait(fn, s=10):
    end = time.time() + s
    while time.time() < end:
        if fn():
            return True
        time.sleep(0.2)
    return False


def _menu(code):
    return next(m for m in data.get_menu() if m["item_code"] == code)


def test_customised_line_is_priced_and_allergens_follow_the_milk():
    pl = modifiers.price_line(_menu("latte_m_hot"), ["size:L", "milk:milk_almond", "extra:extra_shot"])
    base = _menu("latte_m_hot")["price_jod"]
    assert abs(pl["unit_price"] - (base + 0.5 + 0.8 + 0.75)) < 1e-6
    assert "Milk" not in pl["allergens"] and "Tree nuts" in pl["allergens"]
    rec = dict(pl["recipe"])
    assert "almond_milk" in rec and "milk_full_fat" not in rec
    no_mayo = modifiers.price_line(_menu("club_sandwich_std_warm"), ["rm:mayonnaise"])
    assert "mayonnaise" not in dict(no_mayo["recipe"])
    try:
        modifiers.price_line(_menu("americano_m_hot"), ["milk:milk_oat"])
        assert False, "americano has no milk choice"
    except ValueError:
        pass


def test_menu_assistant_answers_from_the_menu_only():
    menu = data.get_menu()
    opts = modifiers.menu_options(menu)
    q, items = menu_chat.suggest("بدي اشي فيه شوكولاتة", menu, opts)
    assert items and all("chocolate" in (_menu(i["item_code"])["name_en"] + _menu(i["item_code"]).get("main_ingredients_en", "")).lower()
                         or "mocha" in _menu(i["item_code"])["name_en"].lower() or i["mods"] for i in items)
    q, items = menu_chat.suggest("بدي اشي بارد وعندي حساسية حليب", menu, opts)
    for i in items:
        m = _menu(i["item_code"])
        assert "Milk" not in (m["allergens"] or []) or any(x.startswith("milk:") for x in i["mods"])
    with TestClient(app) as c:
        r = c.post("/api/qr/chat", json={"message": "شو بتنصح؟"}).json()
        assert r["reply"] and r["items"]


def test_water_batching_eta_and_watches():
    day = judges_router.day
    with TestClient(app) as c:
        c.post("/api/judges/day", json={"action": "start", "speed": 1})
        tables = []
        for persona in ("group", "family"):
            j = c.post("/api/journey/start", json={"persona": persona}).json()
            c.post(f"/api/journey/{j['id']}/step", json={"step": "enter"})
            free = [t["table_id"] for t in data.get_tables()
                    if t["state"] == "Clean" and not t["guests"] and t["table_id"] not in tables and (t.get("seats") or 4) <= 6]
            assert c.post(f"/api/journey/{j['id']}/step", json={"step": "sit", "table": free[0]}).status_code == 200
            tables.append(free[0])
        assert day.journey_live                         # slow clock while a guest is on screen
        assert _wait(lambda: all(t in day.water_served for t in tables))
        for t in tables:                                # the bottle is on the bill as the table-opening charge
            tab = data.get_orders(t, True)
            assert any(o["source"] == "table_open" for o in tab)
            assert next(x for x in data.get_tables() if x["table_id"] == t).get("active_order_id") is None or \
                next(o for o in data.get_orders(t, True) if o["order_id"] == next(x for x in data.get_tables() if x["table_id"] == t)["active_order_id"])["source"] != "table_open"
        oids = []
        for t in tables:
            loc = c.get(f"/nfc/demo/{t}", follow_redirects=False).headers["location"]
            h = {"X-Table-Session": loc.split("#s=")[1]}
            r = c.post("/api/qr/orders", headers=h, json={"items": [{"item_code": "cappuccino_m_hot", "qty": 1, "mods": []}]})
            assert r.status_code == 200, r.text
            oids.append(r.json()["order"]["order_id"])
        # the guest's own order shows in the events log like every other order
        assert _wait(lambda: all(any(x.get("event") == "order_placed" and (x.get("order_id") == o or
                                     (x.get("extra") or {}).get("order_id") == o) for x in judges_router.hub.reactions)
                                 for o in oids)), list(judges_router.hub.reactions)[-3:]
        assert _wait(lambda: day.stats["batched"] >= 1)
        assert _wait(lambda: day.eta_for(oids[1]) is not None)
        k1 = c.get("/api/watch/K1").json()["cards"]
        assert any(x["action"] == "batch_prepare" for x in k1)
        hall = [x for s in ("H1", "H2", "H3") for x in c.get(f"/api/watch/{s}").json()["cards"]]
        card = next(x for x in hall if x["action"] == "serve_water")
        sid = card["staff_id"]
        assert c.post(f"/api/watch/{sid}/{card['id']}/done").json()["status"] == "done"
        c.post("/api/judges/day", json={"action": "stop"})


def test_closing_is_gradual():
    import asyncio
    day = judges_router.day

    async def run():
        day.reset()
        day.status_ = "running"
        day.loop = asyncio.get_running_loop()
        sent = []

        async def to_unity(msg):
            sent.append(msg)
        old = day.to_unity
        day.to_unity = to_unity
        try:
            for t in ("T1", "T2", "T3", "T4"):
                day.parties[t] = {"persona": {"id": "regular", "guests": 2}, "seated": 1200, "order_id": None,
                                  "order_at": None, "leave_at": None, "bill_done": False, "own": False}
            day.clock = float(day_sim.WIND_DOWN_MIN)
            await day._closing(day_sim.WIND_DOWN_MIN)
            due = sorted(t[0] for t in day.timers if t[1] == day._closing_leave)
            assert len(due) == 4 and due[-1] - due[0] >= 8 and due[-1] < day_sim.CLOSE_MIN
        finally:
            day.to_unity = old
            day.status_ = "idle"
            day.reset()
    asyncio.run(run())
