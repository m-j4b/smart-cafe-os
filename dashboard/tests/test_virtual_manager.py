"""The virtual manager signs routine stock orders even while a dashboard is open; big ones wait for a person."""
import asyncio
import os

os.environ.setdefault("CAFE_ARDUINO_PORT", " ")
from backend.app import _day, pantry, procurement
from backend.day_sim import VIRTUAL_MANAGER


def _draft(qty):
    for p in list(procurement.pos.values()):              # the same open order is not drafted twice
        if p["status"] in ("ordered", "delayed", "draft"):
            p["status"] = "rejected"
    return procurement.draft([{"item_code": "milk_full_fat", "qty": qty}], supplier="S01", kind="planned",
                             deliver_date=_day.today.isoformat(), deliver_min=600)["po_id"]


def test_signs_while_watched_but_not_a_big_order(monkeypatch):
    monkeypatch.setattr(_day, "watching", lambda: True)
    monkeypatch.setattr(_day, "turbo", False)
    small = _draft(10)
    assert procurement.draft([{"item_code": "milk_full_fat", "qty": 9}], supplier="S01", kind="planned",
                             deliver_date=_day.today.isoformat(), deliver_min=600) is None
    asyncio.run(_day._demo_manager_signs(small))
    po = dict(procurement.get(small))
    big = _draft(1000)
    asyncio.run(_day._demo_manager_signs(big))
    assert po["status"] == "ordered" and po["approved_by"] == VIRTUAL_MANAGER and "JOD" in po["decision_note"]
    assert procurement.get(big)["status"] == "draft"
    procurement.reject(big, "test")


def test_empty_days_do_not_teach_low_demand(monkeypatch):
    full = {"guests": 100, "used": {"milk_full_fat": 12.0}}
    dry = {"guests": 100, "used": {"milk_full_fat": 0.0}}
    monkeypatch.setattr(pantry, "history", {f"2027-01-{i:02d}": (full if i < 4 else dry) for i in range(1, 11)})
    assert pantry.per_guest("milk_full_fat") >= pantry._prior["milk_full_fat"]


def test_an_order_on_its_way_survives_a_restart():
    po_id = _draft(12)
    procurement.approve(po_id, by=VIRTUAL_MANAGER)
    kept = procurement.pos
    try:
        procurement.pos = {}
        procurement.load_open()                                  # what a new server does
        assert procurement.get(po_id)["status"] == "ordered"
        due = pantry.open_day(_day.today, procurement)["due"]
        assert po_id in [d[0] for d in due]
    finally:
        procurement.pos = kept
        have = pantry.on_hand("milk_full_fat")
        procurement.receive(po_id)
        assert pantry.on_hand("milk_full_fat") >= have + 12 - 1e-6
    procurement.save_open()


def test_default_levels_fit_the_shelf_life():
    from datetime import date
    for code, i in pantry.ing.items():
        days = pantry.opening_qty(code, date(2027, 2, 22)) / max(pantry.daily_use(code, date(2027, 2, 22)), 1e-9)
        if pantry.daily_use(code, date(2027, 2, 22)) > i["pack"]:            # rounding to whole packs aside
            assert days <= max(i["shelf_days"], 7.4) * 1.5 + 1, (code, days)
    added = pantry.top_up()
    assert all(pantry.portions(c) for c in pantry.recipes), added
