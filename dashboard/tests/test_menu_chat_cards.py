"""The cards in the menu chat are the products the reply recommends, and never what the guest turned down."""
import os

os.environ.setdefault("CAFE_ARDUINO_PORT", " ")
import pytest
from fastapi.testclient import TestClient

from backend import menu_chat
from backend.app import app, data, modifiers

MENU = [{**m, "stock_status": "OK", "stock_qty": 20} for m in data.get_menu()]
OPTS = modifiers.menu_options(MENU)
BY = {m["item_code"]: m for m in MENU}
COFFEE = {m["item_code"] for m in MENU if menu_chat._has(m, {"coffee"})}


def codes(text, **k):
    return [i["item_code"] for i in menu_chat.suggest(text, MENU, OPTS, **k)[1]]


@pytest.mark.parametrize("text", ["لا بدي اشي بدون قهوة", "ما بدي قهوة", "بدي مشروب ما فيه قهوة", "إشي غير القهوة",
                                  "ما بدي إشي فيه قهوة ولا شاي", "something without coffee"])
def test_without_coffee(text):
    got = codes(text, popular={c: 900 for c in COFFEE})
    assert len(COFFEE) > 5 and got and not COFFEE & set(got)


def test_wanting_and_not_wanting_together():
    assert COFFEE & set(codes("بدي قهوة"))
    q = menu_chat.understand("بدون شوكولاتة بدي إشي بالفراولة")
    assert q["without"] == {"chocolate"} and q["want"] == {"strawberry"}
    q = menu_chat.understand("بدي قهوة بدون سكر")
    assert q["want"] == {"coffee"} and not q["without"] and "no_sugar" in q["pref"]
    q = menu_chat.understand("ما بدي كافيين")
    assert "no_caffeine" in q["pref"] and not q["want"] and not q["without"]
    assert codes("بدي لاتيه بدون سكر") == ["latte_m_hot"]


def test_a_turned_down_product_and_what_was_said_before():
    for t in ("ليش مقترحلي لاتيه طيب ؟", "ما بدي لاتيه", "في إشي غير اللاتيه؟"):
        assert codes(t, popular={"latte_m_hot": 900}) and "latte_m_hot" not in codes(t, popular={"latte_m_hot": 900})
    assert not COFFEE & set(codes("شو بتنصح؟", popular={c: 900 for c in COFFEE}, history=["بدي اشي بدون قهوة"]))
    assert codes("طيب بدي لاتيه", history=["بدي اشي بدون قهوة"]) == ["latte_m_hot"]
    q, items = menu_chat.suggest("شو بتنصح؟", MENU, OPTS, history=["عندي حساسية مكسرات"])
    assert q["avoid"] == {"Tree nuts"} and items
    assert not any("Tree nuts" in (BY[i["item_code"]]["allergens"] or []) for i in items)


def ask(monkeypatch, answer, message, history=()):
    monkeypatch.setattr(menu_chat, "_ask", lambda *a: answer)
    monkeypatch.setattr(type(data), "get_menu", lambda self: MENU)
    r = TestClient(app).post("/api/qr/chat", json={"message": message, "history": list(history)})
    assert r.status_code == 200, r.text
    return r.json()["reply"], [i["item_code"] for i in r.json()["items"]]


def test_cards_are_what_the_reply_recommends(monkeypatch):
    orange, lemon = BY["orange_juice_fresh_m_cold"]["name_ar"], BY["lemon_mint_m_blended"]["name_ar"]
    text, got = ask(monkeypatch, f"آسف على اللاتيه! شو رأيك بـ{orange} أو {lemon}؟\n[[{orange}|{lemon}]]", "ليش مقترحلي لاتيه طيب ؟")
    assert got == ["orange_juice_fresh_m_cold", "lemon_mint_m_blended"] and "[" not in text
    cookie = BY["cookie_choc_chip_std_room"]["name_ar"]
    assert ask(monkeypatch, f"جرّب {orange}!\n[[{orange}|{cookie}]]", "شو بتنصح؟")[1] == ["orange_juice_fresh_m_cold"]
    # the closing line is missing, or was cut: the names in the sentence are used
    assert ask(monkeypatch, f"جرّب {orange}!", "لا بدي اشي بدون قهوة")[1] == ["orange_juice_fresh_m_cold"]
    assert ask(monkeypatch, f"جرّب {orange}!\n[[{orange}", "لا بدي اشي بدون قهوة") == (f"جرّب {orange}!", ["orange_juice_fresh_m_cold"])
    for end in ("", "\n[[]]"):
        assert ask(monkeypatch, "أهلاً فيك يا هلا! منور الكافيه، شو جاي عبالك؟" + end, "مرحبا")[1] == []
    # it recommends nothing: no cards. The model is off: the café's own answer and its own cards
    assert ask(monkeypatch, "سخن ولا بارد؟\n[[]]", "شو بتنصح؟")[1] == []
    text, got = ask(monkeypatch, None, "لا بدي اشي بدون قهوة")
    assert got and not COFFEE & set(got) and all(BY[c]["name_ar"] in text for c in got)


def test_an_allergy_beats_the_reply(monkeypatch):
    nutty = next(m for m in MENU if "Tree nuts" in (m["allergens"] or []))
    assert ask(monkeypatch, f"جرّب {nutty['name_ar']}\n[[{nutty['name_ar']}]]", "شو بتنصح؟ حساسية مكسرات")[1] == []
