"""Shift-manager agent built by the team (own rules + planner, no external AI):
goal -> objectives -> plan -> tools -> manager approval -> report file, and autopilot days. Runs offline."""
import json
import os
import time

os.environ["CAFE_SHIFT_MIN_GAP_S"] = "0"
os.environ["CAFE_AUTOPILOT_GAP_S"] = "0.3"

from fastapi.testclient import TestClient  # noqa: E402

from backend import shift_agent as sa  # noqa: E402
from backend.app import app, data, judges_router, procurement, shift  # noqa: E402
from backend.brain import GoalParser  # noqa: E402


def test_goal_parser_splits_goals_itself():
    p = GoalParser(sa.load_config())
    o = p.parse("بدي الطاولات تتنظف خلال 3 دقايق وتقرير كل ساعة")
    keys = [x.key for x in o]
    assert keys[:2] == ["clean_tables", "report"]                           # what was asked comes first
    assert {"kitchen", "stock_cover", "guest_experience"} <= set(keys)      # the risks stay watched anyway
    o = {x.key: x for x in o}
    assert o["clean_tables"].params["sla"] == 3 and o["report"].params["when"] == "hourly"
    o = {x.key: x for x in p.parse("خلي المخزون فوق ١٫٥ واعمل عرض ١٥%")}
    assert {"stock_cover", "offers"} <= set(o)
    assert o["stock_cover"].params["threshold"] == 1.5 and o["offers"].params["pct"] == 15
    full = [x.key for x in p.parse("شغّل وردية اليوم")]                     # general goal -> whole shift bundle
    assert {"clean_tables", "safety", "stock_cover", "report"} <= set(full)
    assert [x.key for x in p.parse("run the shift and keep stock covered")][0] == "stock_cover"


def _top(client):
    runs = client.get("/api/shift/state").json()["runs"]          # the list is capped: compare the newest run
    return (runs[0]["id"], runs[0]["ts"]) if runs else None


def _wait_run(client, n_before, timeout=10):
    end = time.time() + timeout
    while time.time() < end:
        st = client.get("/api/shift/state").json()
        top = (st["runs"][0]["id"], st["runs"][0]["ts"]) if st["runs"] else None
        if top != n_before and st["runs"] and not st["busy"]:
            return st
        time.sleep(0.15)
    raise AssertionError("agent did not run")


def test_agent_plans_acts_escalates_and_waits_for_manager(tmp_path, monkeypatch):
    monkeypatch.setattr(sa, "REPORTS_DIR", tmp_path)
    shift.enabled = shift.healthy = True
    data.set_table_state("T3", "Needs Cleaning", by="test")
    data.set_table_state("T5", "Spill Alert", by="test")
    from datetime import date
    from backend.app import pantry
    monkeypatch.setattr(pantry, "clock", lambda: (date(2026, 12, 14), 9 * 60))
    pantry.reset()
    pantry.spoil("milk_full_fat", 90, "test: fridge failure")  # milk runs out before closing -> emergency draft
    with TestClient(app) as client:
        with client.websocket_connect("/ws/unity") as unity:
            unity.receive_text()
            n = _top(client)
            r = client.post("/api/shift/goal", json={"goal": "شغّل الوردية: نظافة خلال 5 دقائق والمخزون فوق 1.2 وتقرير آخر اليوم"}).json()
            assert r["ok"] and r["active"]
            st = _wait_run(client, n)
            run = st["runs"][0]
            assert st["plan"] and st["objectives"]                          # its own plan from the goal
            tools = [(s["tool"], (s["input"] or {}).get("table"), (s["input"] or {}).get("type")) for s in run["steps"]]
            assert ("task_assign", "T5", "clean_spill") in tools and ("task_assign", "T3", "clean_table") in tools
            assert tools.index(("task_assign", "T5", "clean_spill")) < tools.index(("task_assign", "T3", "clean_table"))
            assert all(s["why"] for s in run["steps"])                      # every action has a reason
            got = set()
            end = time.time() + 5
            while time.time() < end and not ({"clean_spill", "clean_table", "led_set"} <= got):
                m = json.loads(unity.receive_text())
                got.add("led_set" if m.get("type") in ("table_lamp", "table_lamps") else m.get("action"))
            assert {"clean_spill", "clean_table", "led_set"} <= got        # real actions reached Unity
            # purchase order drafted but NOT ordered: the manager decides
            ap = next(a for a in st["approvals"] if a["kind"] == "purchase_order" and a["status"] == "pending")
            assert procurement.get(ap["po_id"])["status"] == "draft"
            assert any(p["status"] == "blocked" for p in st["plan"])        # stock step waits for the manager
            # no duplicate task on the next cycle
            n = _top(client)
            shift.wake("again")
            time.sleep(1)
            st2 = client.get("/api/shift/state").json()
            assert sum(1 for t in st2["tasks"] if t["table"] == "T3" and t["type"] == "clean_table") == 1
            # deadline missed -> escalation to the manager
            task = next(t for t in shift.tasks.values() if t["table"] == "T3" and t["type"] == "clean_table")
            task["clock_min"] = -100
            n = _top(client)
            shift.wake("check deadlines")
            st3 = _wait_run(client, n)
            assert any(s["tool"] == "escalate" and s["ok"] for r in st3["runs"][:3] for s in r["steps"])
            # the manager approves -> now it is ordered
            r = client.post(f"/api/shift/approvals/{ap['id']}", json={"decision": "approve", "note": "تمام"}).json()
            assert r["ok"] and procurement.get(ap["po_id"])["status"] == "ordered"
            assert client.post(f"/api/shift/approvals/{ap['id']}", json={"decision": "approve"}).status_code == 409
            rep = client.post("/api/shift/report").json()
            md = client.get(rep["url"]).text
            assert "الهدف" in md


def test_autopilot_runs_the_next_day(monkeypatch, tmp_path):
    monkeypatch.setattr(sa, "REPORTS_DIR", tmp_path)
    with TestClient(app) as client:
        day = judges_router.day
        r = client.post("/api/judges/autopilot", json={"on": True}).json()
        assert r["on"] and day.running
        first = day.cmd_id
        day.clock = 22 * 60 + 58
        client.post("/api/judges/day", json={"action": "speed", "speed": 20})
        end = time.time() + 20
        while time.time() < end and day.cmd_id == first:
            time.sleep(0.2)
            client.get("/api/judges/state")
        assert day.cmd_id != first and day.running                 # a new day started by itself
        assert any(p.suffix == ".md" for p in tmp_path.iterdir())   # end-of-day report of the first day
        client.post("/api/judges/autopilot", json={"on": False})
        client.post("/api/judges/day", json={"action": "stop"})
