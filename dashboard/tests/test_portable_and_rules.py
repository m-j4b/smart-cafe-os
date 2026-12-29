"""The board is found by its chip on any laptop; stock and "otherwise" sentences on /llm keep their meaning."""
from types import SimpleNamespace as P

import pytest

from backend import lamps, llm_led as L


def test_board_is_found_by_its_chip():
    bt = P(vid=None, device="COM3")
    assert lamps.find_board([bt]) == ""
    assert lamps.find_board([bt, P(vid=0x10C4, device="COM4"), P(vid=0x1A86, device="COM17")]) == "COM17"


CAT = {"stock_out": ("ingredients that ran out", "عدد المواد اللي خلصت", "out"), "orders_today": ("orders", "طلبات", "orders")}


@pytest.mark.parametrize("text,op,n", [("ومّض الليد إذا في صنف نفد من المخزون", ">=", 1), ("ضوي الليد اذا ما في ولا صنف خلص", "==", 0)])
def test_backwards_stock_rule_is_corrected(monkeypatch, text, op, n):
    monkeypatch.setattr(L.threading.Thread, "start", lambda self: None)
    monkeypatch.setattr(L, "ask_gemini", lambda *a, **k: ({"valid": True, "op": "==", "n": 0, "target": "stock_out"}, "x"))
    led = L.LlmLed(lambda: None, lambda line: None, lambda stock=False: {"stock_out": 0}, lambda: CAT)
    led.set_instruction(text)
    assert (led.rule["op"], led.rule["n"]) == (op, n)


def test_offline_stock_and_otherwise():
    r = L.clean_rule(L.offline_parse("ومّض الليد إذا في صنف نفد من المخزون"), CAT)
    assert (r["op"], r["n"], r["target"], r["on_true"], r["on_false"]) == (">=", 1, "stock_out", 3, "off")
    r = L.clean_rule(L.offline_parse("ضوّي الليد إذا في 3 زباين أو أكثر، وغير هيك خليه يومض"), CAT)
    assert (r["op"], r["n"], r["target"], r["on_true"], r["on_false"]) == (">=", 3, "customer", "on", 3)
