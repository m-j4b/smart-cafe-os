"""An order held only because the table looked empty: released when a guest sits, expired when nobody does."""
from backend.adapters import get_adapter as MockAdapter


def _held(d, table):
    menu = d.get_menu()
    code = next(m["item_code"] for m in menu if m["stock_qty"] > 5 and m.get("available", True))
    hold = [{"type": "empty_table", "message": "nobody"}]
    return d.create_order(table, [{"item_code": code, "qty": 1}], 0.0, [], None, "", "qr", "", hold)


def test_hold_released_when_guest_sits():
    d = MockAdapter()
    d.close_floor()
    r = _held(d, "T5")
    assert r["status"] == "pending_approval"
    assert d.sweep_holds() == []
    d.tables["T5"]["guests"] = 2
    out = d.sweep_holds()
    assert out and out[0][0] == "released"
    assert d.approvals[r["approval_id"]]["status"] == "approved"
    assert r["approval_id"] not in next(t for t in d.get_tables() if t["table_id"] == "T5")["pending_approvals"]


def test_hold_expires_when_table_visit_ends():
    d = MockAdapter()
    d.close_floor()
    r = _held(d, "T5")
    d.close_floor()                       # table emptied again (visit over / café closed)
    out = d.sweep_holds()
    assert out and out[0][0] == "expired"
    assert d.approvals[r["approval_id"]]["status"] == "expired"
    assert r["approval_id"] not in next(t for t in d.get_tables() if t["table_id"] == "T5")["pending_approvals"]


def test_hold_expires_after_waiting_with_nobody():
    d = MockAdapter()
    d.close_floor()
    clock = {"m": 600}
    d.clock_min = lambda: clock["m"]
    r = _held(d, "T5")
    assert d.sweep_holds() == []
    clock["m"] += 25
    assert d.sweep_holds()[0][0] == "expired"
