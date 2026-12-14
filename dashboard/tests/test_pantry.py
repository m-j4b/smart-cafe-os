"""Real stock: recipes use ingredients, planned orders per supplier, emergencies, upselling skips short items."""
from datetime import date

from fastapi.testclient import TestClient

from backend.app import app, pantry, procurement


def test_recipe_use_plan_emergency_and_upsell(monkeypatch):
    monkeypatch.setattr(pantry, "clock", lambda: (date(2026, 12, 14), 9 * 60))     # Monday 09:00
    pantry.reset()
    milk = pantry.on_hand("milk_full_fat")
    pantry.consume([{"item_code": "latte_m_hot", "qty": 2}], guests=2)
    assert abs(milk - pantry.on_hand("milk_full_fat") - 0.5) < 1e-6              # 2 x 250 ml
    # stock lasts days, not hours
    assert pantry.ing_status("milk_full_fat")["cover_days"] >= 1
    assert pantry.ing_status("espresso_beans")["cover_days"] >= 3
    with TestClient(app) as c:
        # upselling: cake -> a hot drink
        sug = c.get("/api/menu/recommend?items=cheesecake_std_cold").json()["suggestions"]
        # a hot drink is offered (a fresh-today pastry may come first: the bakery surplus is pushed before it expires)
        assert sug and any(x["category_en"] in ("Hot Coffee", "Tea & Hot Drinks") for x in sug[:2])
        # milk almost gone: emergency courier for milk, and no milk drink is suggested
        pantry.spoil("milk_full_fat", 92, "test")
        plan = pantry.plan(procurement)
        em = [p for p in plan if p["kind"] == "emergency"]
        assert em and any(i["item_code"] == "milk_full_fat" for i in em[0]["items"]) and em[0]["fee"] > 0
        sug = c.get("/api/menu/recommend?items=cheesecake_std_cold").json()["suggestions"]
        milky = {code for code, rec in pantry.recipes.items() if any(i == "milk_full_fat" for i, _ in rec)}
        assert sug and not {s["item_code"] for s in sug} & milky
        # every planned order goes to one supplier on one of its delivery days
        for p in plan:
            if p["kind"] == "planned":
                d = date.fromisoformat(p["deliver_date"])
                assert d.weekday() in pantry.suppliers[p["supplier"]]["days"]
        # the stock sheet downloads
        r = c.get("/api/stock/export.xlsx")
        assert r.status_code == 200 and r.content[:2] == b"PK"
        assert c.get("/api/stock").json()["items"]


def test_bakery_order_follows_expected_crowd(monkeypatch):
    monkeypatch.setattr(pantry, "forecast_fn", lambda d: 200 if d.weekday() == 4 else 60)
    fri, mon = pantry.bakery_plan(date(2026, 12, 18)), pantry.bakery_plan(date(2026, 12, 21))
    assert sum(fri.values()) > sum(mon.values())
