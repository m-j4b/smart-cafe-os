"""Products named by voice or in the menu chat."""
import os

os.environ.setdefault("CAFE_ARDUINO_PORT", " ")
import pytest

from backend import menu_chat, menu_match
from backend.app import data

MENU = data.get_menu()
CASES = {
    "بدي كابوتشينو": [("cappuccino_m_hot", 1)], "كبتشينو": [("cappuccino_m_hot", 1)],
    "بدي لاتيه": [("latte_m_hot", 1)], "اعطيني اللاتيه": [("latte_m_hot", 1)], "بدي لاتيه بارد": [("iced_latte_m_iced", 1)],
    "ايس لاتيه لو سمحت": [("iced_latte_m_iced", 1)], "أمريكانو": [("americano_m_hot", 1)],
    "امريكانو بارد": [("iced_americano_m_iced", 1)], "اثنين لاتيه وكوكيز": [("latte_m_hot", 2), ("cookie_choc_chip_std_room", 1)],
    "بدي شاي أخضر": [("green_tea_m_hot", 1)], "شاي انجليزي": [("english_breakfast_tea_m_hot", 1)],
    "قهوة تركية": [("turkish_coffee_std_hot", 1)], "تشيزكيك": [("cheesecake_std_cold", 1)], "تشيز كيك": [("cheesecake_std_cold", 1)],
    "كيك شوكولاتة": [("chocolate_cake_std_room", 1)], "كنافة": [("kunafa_nabulsia_std_warm", 1)],
    "كرواسون بالزعتر": [("croissant_zaatar_std_warm", 1)], "ساندويش حلوم": [("halloumi_sandwich_std_warm", 1)],
    "عصير برتقال": [("orange_juice_fresh_m_cold", 1)], "ليمون ونعنع": [("lemon_mint_m_blended", 1)],
    "بدي مي": [("water_still_std_cold", 1)], "سموذي فراولة": [("strawberry_smoothie_m_blended", 1)],
    "موكا": [("mocha_m_hot", 1)], "هوت شوكليت": [("hot_chocolate_m_hot", 1)], "بدي 3 براوني": [("brownie_std_warm", 3)],
    "I want two cappuccino": [("cappuccino_m_hot", 2)], "إسبريسو": [("espresso_double_hot", 1)],
    "كابتشينو وقهوة عربية": [("cappuccino_m_hot", 1), ("arabic_coffee_std_hot", 1)],
}


@pytest.mark.parametrize("text", CASES)
def test_named_products(text):
    assert [(i["item_code"], i["qty"]) for i in menu_match.find(text, MENU)["items"]] == CASES[text]


@pytest.mark.parametrize("m", [m for m in MENU], ids=lambda m: m["item_code"])
def test_every_product_by_its_own_name(m):
    for name in (m["name_ar"], m["name_en"]):
        assert [i["item_code"] for i in menu_match.find("بدي " + name, MENU)["items"]] == [m["item_code"]], name


def test_a_shared_word_offers_the_choices_and_other_talk_names_nothing():
    r = menu_match.find("بدي قهوة", MENU)
    assert not r["items"] and {"turkish_coffee_std_hot", "arabic_coffee_std_hot"} <= set(r["options"])
    for t in ("مرحبا كيفك", "التالي", "شو في عندكم", "بدي بيتزا", "كم الحساب", "بدي إشي بارد وبدون حليب", "وين الحمام", "متى بتسكروا"):
        assert menu_match.find(t, MENU) == {"items": [], "options": []}, t


def test_chat_answers_about_the_named_product():
    menu = [{**m, "stock_status": "OK"} for m in MENU]
    _, items = menu_chat.suggest("بدي لاتيه", menu, {}, popular={"cookie_choc_chip_std_room": 900})
    assert [i["item_code"] for i in items] == ["latte_m_hot"]
    for m in menu:
        m["stock_status"] = "OUT" if m["item_code"] == "latte_m_hot" else "OK"
    q, items = menu_chat.suggest("بدي لاتيه", menu, {}, popular={})
    assert q["sold_out"] == {"لاتيه"} and items and "latte_m_hot" not in [i["item_code"] for i in items]
    assert "نافد" in menu_chat.own_reply(q, items)
    _, items = menu_chat.suggest("بدي إشي فيه شوكولاتة", [{**m, "stock_status": "OK"} for m in MENU], {})
    assert len(items) > 1                                      # a taste, not a product: still several ideas
