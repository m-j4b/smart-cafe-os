"""/llm page: plain rules light the LED as before; blink counts, "otherwise" and the reply are built on the server."""
import pytest

from backend import llm_led as L
from backend.cafe_facts import CATALOG

FACTS = {"cafe_open": 1, "_clock": "10:20", "guests_now": 19, "tables_busy": 8, "tables_empty": 6, "orders_today": 12, "sales_jod": 45.5}


def _led(monkeypatch, raw, customers=0):
    monkeypatch.setattr(L.threading.Thread, "start", lambda self: None)       # no background loop: we call it
    monkeypatch.setattr(L, "ask_gemini", lambda text, facts=None: (dict(raw), "test-model"))
    led = L.LlmLed(lambda: None, lambda line: None,
                   lambda stock=False: dict(FACTS), lambda: CATALOG)
    led.fresh = True
    _see(led, customers)
    return led


def _see(led, customers):
    led.counts = L.count_boxes([{"name": "customer_regular"}] * customers)


def _pulses(led, start, seconds):
    """How many times the LED goes on in this time (10 checks a second, like the loop)."""
    n, was = 0, False
    for i in range(int(seconds * 10)):
        on = led._decide(start + i / 10)
        n, was = n + (on and not was), on
    return n


PLAIN = {"valid": True, "op": ">=", "n": 3, "m": None, "target": "customer", "invert": False, "explain": "x"}


def test_plain_rule_is_steady_and_immediate(monkeypatch):
    led = _led(monkeypatch, PLAIN, 3)
    led.set_instruction("turn on the LED if at least three customers")
    assert led._decide(100) and led._decide(130)
    _see(led, 2)
    assert not led._decide(130.1)
    led.fresh = False
    _see(led, 9)
    assert not led._decide(131)                          # stale camera: off


def test_invert_and_invalid(monkeypatch):
    led = _led(monkeypatch, {**PLAIN, "n": 0, "op": "==", "invert": True}, 0)
    led.set_instruction("turn off the LED if there are no customers")
    assert not led._decide(100)
    _see(led, 1)
    assert led._decide(101)
    led = _led(monkeypatch, {"valid": False}, 5)
    s = led.set_instruction("What is the weather?")
    assert not led._decide(100) and "LED stays off" in s["reply"][0] and not s["arabic"]


def test_mohammads_sentence(monkeypatch):
    raw = {**PLAIN, "n": 20, "blink_true": 6, "blink_false": 1, "asks_status": True}
    led = _led(monkeypatch, raw, 9)
    s = led.set_instruction("شو وضع الكافيه؟ إذا في 20 زبون ومّض 6 مرات وإذا أقل من 20 مرة وحدة")
    text = " ".join(s["reply"])
    assert "19" in s["reply"][0] and "6 مرات" in text and "مرة وحدة" in text and "9" in s["reply"][-1] and "ما تحقق" in text
    assert _pulses(led, 1000, 20) == 1                   # once, then it stays off
    _see(led, 21)
    assert _pulses(led, 1020, 0.5) == 0                  # one odd picture is not enough
    assert _pulses(led, 1020.5, 20) == 6
    assert not led._blinking(1050)


def test_numbers_are_cleaned():
    r = L.clean_rule({**PLAIN, "blink_true": "500", "blink_false": "abc"})
    assert r["on_true"] == L.MAX_BLINKS and r["on_false"] == "off"
    assert L.clean_rule({"valid": True, "op": "??"}) is None


def test_offline_backup():
    r = L.clean_rule(L.offline_parse("blink 6 times if there are at least 20 customers, otherwise once"))
    assert (r["op"], r["n"], r["target"], r["on_true"], r["on_false"]) == (">=", 20, "customer", 6, 1)
    r = L.clean_rule(L.offline_parse("ضوّي الليد إذا في زبونين أو أكثر"))
    assert (r["op"], r["n"], r["target"], r["on_true"], r["on_false"]) == (">=", 2, "customer", "on", "off")
    r = L.clean_rule(L.offline_parse("turn on the LED if exactly two objects are detected"))
    assert (r["op"], r["n"], r["on_true"]) == ("==", 2, "on")


def test_page_and_state():
    from fastapi.testclient import TestClient
    from backend.app import app
    c = TestClient(app)
    assert 'dir="rtl"' in c.get("/llm").text
    s = c.get("/api/llm_led/state").json()
    assert s["reply"] == [] and s["led"] is False and s["blinking"] is False


def test_rule_on_a_system_value(monkeypatch):
    led = _led(monkeypatch, {**PLAIN, "n": 1, "target": "tables_empty"})
    led.fresh = False                                    # a system value does not need the camera
    s = led.set_instruction("ضوي الليد اذا في طاولات ما عليهم زباين")
    assert led._decide(100) and s["count"] == 6 and s["from"] == "system" and "كل الكافيه" in s["reply"][-1]
    led.facts["tables_empty"] = 0
    assert not led._decide(101)


def test_missing_and_unknown_things_are_never_guessed(monkeypatch):
    led = _led(monkeypatch, {**PLAIN, "op": "==", "n": 0, "target": "cars_parked"})
    s = led.set_instruction("if there are no cars")
    assert not led._decide(100) and s["count"] is None and "does not have this value" in s["reply"][-1]
    led = _led(monkeypatch, {**PLAIN, "op": "==", "n": 0, "target": "dogs"})
    s = led.set_instruction("if there are no dogs")
    assert not led._decide(100) and "does not track" in s["reply"][0]


def test_question_gets_an_answer(monkeypatch):
    led = _led(monkeypatch, {"valid": False, "answers": ["sales_jod", "nonsense"]})
    s = led.set_instruction("كم المبيعات اليوم؟")
    assert "45.5" in s["reply"][0] and not led._decide(100)


def test_one_person_is_counted_once():
    b = [0.48, 0.25, 0.51, 0.36]
    c = L.count_boxes([{"name": "staff_hall_1", "conf": .7, "bbox": b}, {"name": "staff_hall_3", "conf": .6, "bbox": [0.481, 0.25, 0.511, 0.37]},
                       {"name": "customer_regular", "conf": .9, "bbox": [0.1, 0.1, 0.2, 0.4]}, {"name": "table", "conf": .9, "bbox": b}])
    assert (c["person"], c["staff"], c["customer"], c["table"]) == (2, 1, 1, 1)


@pytest.mark.parametrize("text,op,n,target", [("ضوي الليد اذا في طاولات فاضية", ">=", 1, "tables_empty"),
                                              ("turn on the LED if there are no cars in the garage", "==", 0, "cars_parked"),
                                              ("ضوي الليد اذا الطلبات أكثر من 10 طلبات", ">", 10, "orders_today")])
def test_offline_backup_on_system_values(text, op, n, target):
    r = L.clean_rule(L.offline_parse(text), CATALOG)
    assert (r["op"], r["n"], r["target"], r["on_true"]) == (op, n, target, "on")


def test_real_values_are_all_there():
    from backend import app as A
    names = set(A.cafe_facts.catalog(A.data, A.pantry))
    A.judges_router.hub.unity_extra = None
    f = A._facts_now()
    assert {k for k in names if f.get(k) is None} == {"cars_parked"}      # only Unity knows it
    A.judges_router.hub.unity_extra = {"at": A.cafe_facts.time.time(), "cars": 3}
    assert A._facts_now()["cars_parked"] == 3


def test_a_group_of_four_lights_it_for_four_seconds(monkeypatch):
    log = [(1, 0, "event_group_arrived", 5)]              # before the instruction: must not fire
    led = _led(monkeypatch, {**PLAIN, "n": 4, "target": "event_group_arrived", "seconds_true": 4})
    led.get_events = lambda: list(log)
    s = led.set_instruction("اذا شفت 4 زباين دخلوا سوا ضوي الضو لمدة 4 ثواني")
    assert "4 ثواني" in s["reply"][0] and not led._decide(100)
    log.append((2, 0, "event_group_arrived", 2))
    assert not led._decide(101) and "ما تحقق" in led.reply()[-1]
    log.append((3, 0, "event_order", 1))
    log.append((4, 0, "event_group_arrived", 4))
    assert led._decide(102) and led._decide(105.9) and not led._decide(106.1) and not led._decide(200)
    log.append((5, 0, "event_group_arrived", 6))
    assert led._decide(201) and not led._decide(206)      # again for the next group


def test_seconds_on_a_normal_rule(monkeypatch):
    led = _led(monkeypatch, {**PLAIN, "seconds_true": 5}, 3)
    led.set_instruction("light it 5 seconds if 3 customers")
    on = [led._decide(100 + i / 10) for i in range(200)]
    assert 48 <= sum(on) <= 52 and not on[-1]


def test_events_are_recorded():
    from backend import app as A
    A.judges_router.event_log.clear()
    from backend.cafe_facts import note_event
    note_event(A.judges_router.event_log, "customer_entered", {"guests": 4})
    note_event(A.judges_router.event_log, "something_else", {})
    assert [(e[2], e[3]) for e in A.judges_router.event_log] == [("event_group_arrived", 4)]


def test_offline_backup_on_arrivals():
    r = L.clean_rule(L.offline_parse("اذا شفت 4 زباين دخلوا سوا ضوي الضو لمدة 4 ثواني"), CATALOG)
    assert (r["op"], r["n"], r["target"], r["on_true"]) == (">=", 4, "event_group_arrived", {"seconds": 4})
