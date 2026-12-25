"""Table lamps: one lamp per table mirrors its status; same message to Unity, dashboard and the Arduino board."""
import sys
import types

from fastapi.testclient import TestClient

from backend import lamps as L
from backend.app import app


class FakeData:
    def __init__(self, tables):
        self.tables = tables

    def get_tables(self):
        return self.tables


class FakeDesk:
    def __init__(self, alerts):
        self.alerts = alerts

    def list(self, status):
        return self.alerts


def T(tid, state="Free", guests=0, order=None):
    return {"table_id": tid, "state": state, "guests": guests, "active_order": order}


def test_priorities_and_override():
    data = FakeData([T("T1"), T("T2", "Occupied", 2), T("T3", "Needs Cleaning"),
                     T("T4", "Occupied", 3, {"prep_status": "ready", "status": "approved"}),
                     T("T5", "Spill Alert", 2), T("T6", "Occupied", 2)])
    desk = FakeDesk([{"table_id": "T6", "kind": "bill_requested"}, {"table_id": "T6", "kind": "call_staff"},
                     {"table_id": "T5", "kind": "call_staff"}])
    lp = L.Lamps(data, desk, None)
    sent = []
    lp.to_unity = sent.append
    lp.tick()
    st = {t: l["state"] for t, l in lp.current.items()}
    assert st == {"T1": "free", "T2": "occupied", "T3": "dirty", "T4": "ready", "T5": "spill", "T6": "call"}
    assert len(sent) == 6 and sent[0]["type"] == "table_lamp"
    assert lp.tick() == []                                   # nothing changed -> nothing sent
    lp.test("T1", "bill", 30)
    assert lp.current["T1"]["state"] == "bill" and lp.current["T1"]["test"]
    lp.override["T1"] = ("bill", 0)                          # test expired -> back to the real state
    lp.tick()
    assert lp.current["T1"]["state"] == "free"


def test_arduino_protocol_with_fake_board(monkeypatch):
    lines = []

    class FakeSerial:
        def __init__(self, port, baud, timeout=None):
            assert port == "COM9" and baud == 115200

        def readline(self):
            return b"CAFE_LAMPS v1 N=14\r\n"

        def write(self, b):
            lines.append(b.decode())

    monkeypatch.setitem(sys.modules, "serial", types.SimpleNamespace(Serial=FakeSerial))
    monkeypatch.setenv("CAFE_ARDUINO_PORT", "COM9")
    monkeypatch.setattr(L.time, "sleep", lambda s: None)
    lp = L.Lamps(FakeData([T("T1"), T("T3", "Needs Cleaning")]), FakeDesk([]), None)
    lp.tick()
    assert lp.arduino.status()["connected"] and lp.arduino.hello.startswith("CAFE_LAMPS")
    assert "L,3,255,140,0,0\n" in lines or any(l.startswith("L,3,") and l.endswith(",0\n") for l in lines)
    lines.clear()
    lp.test("T1", "call", 10)
    assert lines and lines[-1].startswith("L,1,") and lines[-1].endswith(",1\n")   # call = blink


def test_no_board_keeps_cafe_running(monkeypatch):
    monkeypatch.setenv("CAFE_ARDUINO_PORT", "")
    lp = L.Lamps(FakeData([T("T1")]), FakeDesk([]), None)
    assert lp.tick() and not lp.arduino.status()["enabled"]


def test_lamps_api():
    c = TestClient(app)
    v = c.get("/api/lamps").json()
    assert len(v["lamps"]) == 14 and len(v["legend"]) == len(L.GROUPS)
    v = c.post("/api/lamps/test", json={"table": "T2", "state": "paged", "seconds": 5}).json()
    lamp = next(l for l in v["lamps"] if l["table"] == "T2")
    assert lamp["state"] == "paged" and lamp["pattern"] == "blink"
    assert c.post("/api/lamps/test", json={"table": "T2", "state": "disco"}).status_code == 400
    assert c.get("/api/tables").json()[0]["led"]["hex"].startswith("#")


def test_board_v2_stats_report_and_buttons(monkeypatch):
    """Board v2: open/closed + LCD numbers go to the board; its START/STOP presses come back."""
    lines, rx = [], [b""]

    class FakeSerial:
        def __init__(self, port, baud, timeout=None):
            pass

        def readline(self):
            return b"CAFE_LAMPS v2 N=12 LCD\r\n"

        def write(self, b):
            lines.append(b.decode().strip())

        @property
        def in_waiting(self):
            return len(rx[0])

        def read(self, n):
            out, rx[0] = rx[0][:n], rx[0][n:]
            return out

    class Day:
        running, stats, started_real, last_books = True, {"guests": 7, "orders": 4}, "", None

        def status(self):
            return {"clock": "09:30"}

    monkeypatch.setitem(sys.modules, "serial", types.SimpleNamespace(Serial=FakeSerial))
    monkeypatch.setenv("CAFE_ARDUINO_PORT", "COM9")
    monkeypatch.setattr(L.time, "sleep", lambda s: None)
    day = Day()
    lp = L.Lamps(FakeData([T("T1")]), FakeDesk([]), day)
    lp.tick()
    assert "O,1" in lines and any(l.startswith("S,09:30,") for l in lines)
    rx[0] = b"B,START\r\nB,ST"
    lp.tick()
    rx[0] += b"OP\n"
    lp.tick()
    assert lp.arduino.pop_buttons() == ["START", "STOP"]
    day.running, day.last_books = False, {"revenue_jod": 120.5, "net_profit_jod": 33.2, "guests": 40, "orders": 25}
    lines.clear()
    lp.board_at = 0
    lp.tick()
    assert "O,0" in lines and "R,120.50,33.20,40,25" in lines
