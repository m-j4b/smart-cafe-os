"""Realistic customer flow by hour and weekday; the agent finds peaks itself and writes the weekly report."""
import json
import time
from datetime import date

from fastapi.testclient import TestClient

from backend import shift_agent as sa
from backend.app import app, judges_router, shift
from backend.footfall import Calendar, Footfall, arrival_curve

THU = date(2026, 12, 17)


def test_curve_is_quiet_in_the_morning_and_busy_on_thursday_night():
    thu, mon = arrival_curve(THU), arrival_curve(date(2026, 12, 14))
    assert thu[7] < 1 and thu[20] > 4 * thu[7]                 # no crowd at 7 AM
    assert sum(thu) > sum(mon) * 1.2                           # Thursday busier than Monday
    assert arrival_curve(THU) == thu                           # same date -> same day


def test_agent_statistics_find_peak_days_and_hours(tmp_path):
    f = Footfall(tmp_path / "ff.jsonl")
    f.simulate_history(THU, 28)
    a = f.analyze()
    assert a["ready"] and a["days"] == 28
    assert set(a["peak_days"]) >= {"الخميس", "الجمعة"}
    assert all(18 <= int(h[:2]) <= 21 for h in a["top_hours"])
    assert "الاثنين" in a["quiet_days"]
    fc = f.forecast(THU, a)
    assert fc["busy_day"] and any(int(w["from"][:2]) >= 17 for w in fc["peaks"])


def test_day_uses_the_weekday_and_agent_forecasts_and_reports(tmp_path, monkeypatch):
    monkeypatch.setattr(sa, "REPORTS_DIR", tmp_path)
    day = judges_router.day
    monkeypatch.setattr(day, "footfall", Footfall(tmp_path / "ff.jsonl"))
    monkeypatch.setattr(day, "calendar", Calendar(tmp_path / "cal.json"))
    day.calendar.set(THU)
    day.today = THU
    shift.enabled = shift.healthy = True
    shift._ff_cache = (None, None, None)
    with TestClient(app) as client:
        client.post("/api/judges/day", json={"action": "stop"})
        r = client.post("/api/footfall/simulate", json={"weeks": 3}).json()
        assert r["ok"] and r["days"] == 21
        with client.websocket_connect("/ws/unity") as unity:
            unity.receive_text()
            client.post("/api/shift/goal", json={"goal": "تابع الذروة وحركة الزبائن"})
            client.post("/api/judges/day", json={"action": "start", "speed": 1})
            start = None
            end = time.time() + 4
            while time.time() < end and not start:
                m = json.loads(unity.receive_text())
                if m.get("scenario") == "start_normal_day":
                    start = m
            assert start["day"]["weekday_ar"] == "الخميس" and len(start["day"]["arrivals"]) == 24
            assert start["day"]["arrivals"][7] < start["day"]["arrivals"][20]
            # a group walks in: not a customer yet; once they sit down they are counted with their hour
            before = day.footfall.day_summary(THU)["guests"]
            client.post("/api/sim/event", json={"event": "customer_entered", "payload": {"guests": 3, "camera": "door_cam"}})
            time.sleep(0.3)
            assert day.footfall.day_summary(THU)["guests"] == before
            client.post("/api/sim/event", json={"event": "guest_seated", "table": "T5", "payload": {"guests": 3}})
            time.sleep(0.3)
            assert day.footfall.day_summary(THU)["guests"] >= before + 3
            # the agent read its own statistics and told the staff what to expect today
            end, found = time.time() + 8, None
            while time.time() < end and not found:
                st = client.get("/api/shift/state").json()
                found = next((s for r in st["runs"] for s in r["steps"]
                              if s["tool"] == "message_send" and "توقع اليوم" in (s["input"] or {}).get("text_ar", "")), None)
                time.sleep(0.2)
            assert found and "الخميس" in found["input"]["text_ar"]
        client.post("/api/judges/day", json={"action": "stop"})
        rep = client.post("/api/shift/report", json={"period": "week"}).json()
        md = client.get(rep["url"]).text
        assert "تقرير الزبائن الأسبوعي" in md and "أيام الذروة" in md and "الخميس" in md
        an = client.get("/api/footfall/analysis").json()
        assert an["analysis"]["ready"] and an["forecast"]["weekday_ar"] == "الخميس"
