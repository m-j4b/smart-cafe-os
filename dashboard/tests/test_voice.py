"""Voice commands: our own Arabic/English intent parser drives the dashboard and Unity; chat is separate."""
import json
import time

from fastapi.testclient import TestClient

from backend.app import app, judges_router
from backend.voice import parse_command


def test_parser_understands_arabic_commands():
    cases = {
        "شغّل سيناريو الانسكاب على طاولة 3": ("scenario", {"scenario": "drink_spill", "table": "T3"}),
        "طلب الحساب طاولة خمسة": ("scenario", {"scenario": "bill_request", "table": "T5"}),
        "غيّر المود الى ليل": ("mode", {"mode": "night"}),
        "زحمة عادية": ("crowd", {"peak": False}),
        "وقت ذروة": ("crowd", {"peak": True}),
        "كاميرا المطبخ": ("camera", {"alias": "kitchen_cam"}),
        "سرعة 10": ("day", {"action": "speed", "speed": 10}),
        "طفي الطيار الآلي": ("autopilot", {"on": False}),
        "الهدف: نظافة خلال 3 دقائق": ("set_goal", {"goal": "نظافة خلال 3 دقائق"}),
    }
    for text, (intent, args) in cases.items():
        r = parse_command(text)
        assert (r["intent"], r["args"]) == (intent, args), text
    assert parse_command("شو أكثر صنف انباع اليوم؟")["intent"] == "chat"


def test_voice_drives_unity_and_day(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("XAI_API_KEY", raising=False)
    with TestClient(app) as client:
        with client.websocket_connect("/ws/unity") as unity:
            unity.receive_text()
            r = client.post("/api/voice/command", json={"text": "حوّل المود لليل"}).json()
            assert r["ok"] and r["intent"] == "mode"
            r = client.post("/api/voice/command", json={"text": "شغّل سيناريو الانسكاب على طاولة 2"}).json()
            assert r["ok"] and r["result"]["mode"] == "unity"
            seen, end = [], time.time() + 4
            while time.time() < end and not {"night_mode", "drink_spill"} <= {m.get("scenario") for m in seen}:
                seen.append(json.loads(unity.receive_text()))
            assert {"night_mode", "drink_spill"} <= {m.get("scenario") for m in seen}
            assert next(m for m in seen if m.get("scenario") == "drink_spill")["table"] == "T2"
        r = client.post("/api/voice/command", json={"text": "ابدأ اليوم"}).json()
        assert r["ok"] and judges_router.day.running
        client.post("/api/voice/command", json={"text": "وقّف اليوم"})
        r = client.post("/api/voice/command", json={"text": "كيف حال المقهى؟"}).json()
        assert r["intent"] == "chat" and "GEMINI_API_KEY" in r["say_ar"]      # no key: clear message, nothing breaks
