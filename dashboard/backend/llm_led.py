"""LLM-based LED control (computer vision course, Part B).

The user types a count rule in English or Arabic ("turn on the LED if at least three customers are detected").
Gemini turns it into a JSON rule, the server checks it, and the Arduino LED (A3 on the cafe board, serial
command X,1 / X,0) follows the live YOLO count from the Unity cameras until a new rule is typed.
A rule may also say how many times to blink ("blink 6 times if ..., otherwise once"): the server times the blinks
with X,1 / X,0 each time the answer changes, so the board needs no new code.
The LED is OFF when no valid rule is active, when the rule is false (unless it has an "otherwise"), or when the
camera feed is stale. The page answers in the language of the instruction; that text is built here from the rule
and the live count (no second Gemini call), so it can never disagree with the LED.
A rule may also use any live value of the café (cafe_facts.py): empty tables, orders, sales, stock, parked cars...
People counts come from the camera on screen (YOLO); the other values come from the system and cover the whole café.

Page:  /llm     (text field + live camera with boxes + count + LED state)
API:   POST /api/llm_led/instruction {"text": "..."}   ·   POST /api/llm_led/clear   ·   GET /api/llm_led/state

Wiring in app.py (after `lamps` and `vision_router` exist):
    from .llm_led import make_llm_led_router
    app.include_router(make_llm_led_router(get_det=lambda: vision_router.hub.last_det,
                                           send=lambda line: lamps.arduino.send(line)))

Env: GEMINI_API_KEY, GEMINI_MODEL (default gemini-3.5-flash-lite),
     CAFE_LLM_DEFAULT = person (default: "objects" means people) | all (every box of both models).
"""
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request

from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from .cafe_facts import EVENTS

GROUPS = {
    "person": lambda n: n.startswith("customer_") or n.startswith("staff_"),
    "customer": lambda n: n.startswith("customer_"),
    "staff": lambda n: n.startswith("staff_"),
}
OPS = {
    "==": lambda c, n, m: c == n, "!=": lambda c, n, m: c != n,
    ">=": lambda c, n, m: c >= n, "<=": lambda c, n, m: c <= n,
    ">": lambda c, n, m: c > n, "<": lambda c, n, m: c < n,
    "between": lambda c, n, m: m is not None and min(n, m) <= c <= max(n, m),
    "always": lambda c, n, m: True, "never": lambda c, n, m: False,
}
KNOWN_CLASSES = ["customer_regular", "customer_child", "customer_elderly", "customer_wheelchair", "customer_blind",
                 "staff_cashier", "staff_hall_1", "staff_hall_2", "staff_hall_3", "staff_kitchen_1", "staff_kitchen_2",
                 "staff_no_uniform", "hairnet", "gloves", "bare_hand", "table", "chair", "cup", "spill", "bag"]
STALE_S = 6.0
BLINK_S = 0.8            # one blink: half of it on, half off
ONCE_S = 2.0             # "light it once": one long light, a short one is easy to miss
STEADY_S = 1.0           # a blink rule reacts when the answer has held this long, 2.5 times longer after the first (counts flicker by one)
MAX_BLINKS = 20
MAX_SECONDS = 60
EVENT_S = 4             # an event with no number of seconds or blinks lights the LED this long

PROMPT = """You convert a user's instruction about an LED into a JSON rule.
A camera system (YOLO) counts objects in a cafe. Targets you may use:
  "person" (customers + staff, the default meaning of "objects", "people"), "customer", "staff", "all" (every box),
  or one exact class name: {classes}.
The system also knows these live values of the whole cafe. Use the exact name as the target:
{facts}
Things that happen, for "when/if ... comes in / arrives / happens" (the rule fires once each time it happens):
{events}
For an event with no number use op ">=" n 1. "4 customers enter together" -> op ">=", n 4, unless they say exactly.
Choosing the target: "customers", "people", "staff" and "objects" mean the CAMERA targets, unless the user clearly says the whole
cafe, today, one table, or waiting; then use the system value. "table"/"chair" as a class only if the user speaks of what the camera sees;
questions about empty, busy or dirty tables use the tables_ values. Cars use cars_parked.
Never replace a thing that is in neither list by another one: set valid false and name it in "untracked".
Return ONLY JSON with these keys:
  "valid": true if the instruction says when the LED should be on or off based on a count or a value, else false
  "op": one of "==", "!=", ">=", "<=", ">", "<", "between", "always", "never"
  "n": number (first number, 0 if not needed). "if there are X" with no number means op ">=" n 1; "if there are no X" means op "==" n 0
  "m": integer or null (second number, only for "between")
  "target": one target from the list above, or null for the default
  "invert": true if the instruction says when to turn the LED OFF (so it is ON otherwise), else false
  "explain": very short English description, e.g. "ON when customers >= 3"
  "blink_true": integer if the user wants a number of blinks/flashes when the condition is true, else null (steady light)
  "blink_false": integer if the user wants a number of blinks when the condition is NOT true, else null
  "seconds_true": number of seconds if the user wants the light for a limited time when the condition is true, else null
  "seconds_false": the same for when the condition is NOT true, else null
  "asks_status": true if the text also asks how the cafe is doing now, else false
  "answers": list of target names (max 6) whose current value the user asks about, [] if none
  "untracked": null, or a short name, in the user's language, of a thing the condition or question needs that is in neither list
  "ignored": null, or a few words in the user's language naming a part of the request that this LED rule cannot do
             (another colour, a sound, a delay before it lights, a second unrelated condition)
Examples:
  "turn on the LED if exactly two objects are detected" -> {{"valid":true,"op":"==","n":2,"m":null,"target":null,"invert":false,"explain":"ON when count == 2"}}
  "at least three" -> op ">=", n 3.  "fewer than two" -> op "<", n 2.  "no objects" -> op "==", n 0.
  "more than one but no more than four cups" -> op "between", n 2, m 4, target "cup".
  "turn the LED off when there are 3 or more staff" -> op ">=", n 3, target "staff", invert true.
  "ولّع اللمبة إذا في زبونين بالضبط" -> op "==", n 2, target "customer".
  "blink 6 times if there are 20 customers, if fewer light it only once" -> op ">=", n 20, target "customer", blink_true 6, blink_false 1.
  "ضوي الليد اذا في طاولات فاضية" -> op ">=", n 1, target "tables_empty".
  "if there are no cars in the garage" -> op "==", n 0, target "cars_parked".
  "if the cafe is closed" -> op "==", n 0, target "cafe_open".  "after 8 pm" -> op ">=", n 20, target "clock_hour".
  "كم المبيعات اليوم؟" -> valid false, answers ["sales_jod"].
  "اذا شفت 4 زباين دخلوا سوا ضوي الضو لمدة 4 ثواني" -> op ">=", n 4, target "event_group_arrived", seconds_true 4.
  "if there is a dog" -> valid false, untracked "dog".
  "ومّض الليد اذا في صنف نفد من المخزون" / "if anything runs out of stock" (no ingredient named) -> op ">=", n 1, target "stock_out", blink_true 3.
  Blink / ومّض with no number of times -> 3 blinks (blink_true, or blink_false when it is said about "otherwise" / غير هيك).
  "turn on the LED" with no condition at all -> op "always".  "turn off the LED" with no condition -> op "never".
  One ingredient "running low" -> its own stock_ value with op "<" and the low limit from the list; "ran out" -> op "==" n 0. Match names loosely: "milk"/"حليب" -> stock_milk_full_fat, "coffee" -> the main coffee beans. Never stock_low for one ingredient.
  "how is the cafe?" -> valid false, asks_status true.
  "what is the weather" -> {{"valid":false,"op":"never","n":0,"m":null,"target":null,"invert":false,"explain":"not an LED rule"}}
Number words (one, two, ..., واحد، اثنين، ثلاثة ...) must become digits.
Instruction: {text}"""

WORDS = {"zero": 0, "no": 0, "none": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
         "seven": 7, "eight": 8, "nine": 9, "ten": 10, "صفر": 0, "واحد": 1, "وحدة": 1, "اثنين": 2, "إثنين": 2,
         "ثنين": 2, "ثلاثة": 3, "ثلاث": 3, "اربعة": 4, "أربعة": 4, "خمسة": 5, "ستة": 6, "سبعة": 7, "ثمانية": 8,
         "تسعة": 9, "عشرة": 10}


def _env_key(name):
    """The env var, else the same line from the git-ignored dashboard/.env (the server may not load it)."""
    v = os.getenv(name, "").strip()
    if v:
        return v
    try:
        from pathlib import Path
        for line in (Path(__file__).resolve().parent.parent / ".env").read_text(encoding="utf-8-sig").splitlines():
            k, _, val = line.partition("=")
            if k.strip() == name:
                return val.strip().strip('"').strip("'")
    except OSError:
        pass
    return ""


def ask_gemini(text, facts=None):
    key = _env_key("GEMINI_API_KEY")
    if not key:
        raise RuntimeError("GEMINI_API_KEY is not set")
    model = _env_key("GEMINI_MODEL") or "gemini-3.5-flash-lite"
    body = {"contents": [{"role": "user", "parts": [{"text": PROMPT.format(
                classes=", ".join(KNOWN_CLASSES), text=text,
                events="\n".join(f"  {k}: {v[0]}" for k, v in EVENTS.items()),
                facts="\n".join(f"  {k}: {v[0]}" for k, v in (facts or {}).items()) or "  (none)")}]}],
            "generationConfig": {"temperature": 0, "maxOutputTokens": 400, "responseMimeType": "application/json"}}
    req = urllib.request.Request(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                                 data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "x-goog-api-key": key})
    for last in (False, True):                              # Gemini answers "503 busy" now and then: try once more
        try:
            with urllib.request.urlopen(req, timeout=12) as r:
                out = json.loads(r.read().decode())
            break
        except urllib.error.HTTPError as e:
            if last or e.code not in (429, 500, 503):
                raise
            time.sleep(1.2)
    t = "".join(p.get("text", "") for p in out["candidates"][0]["content"]["parts"])
    return json.loads(t[t.find("{"): t.rfind("}") + 1]), model


OFFLINE_FACTS = [("event_group_arrived", r"(?:دخل|دخلو|دخلوا|فات|فاتو|فاتوا)\b|come in|comes in|enter|arrive"),
                 ("tables_empty", r"empty table|free table|طاول\S* (?:فاضي|فارغ)|طاول\S* ما علي"), ("tables_dirty", r"dirty table|تنظيف|وسخ"),
                 ("tables_busy", r"(?:busy|occupied) table|طاول\S* مشغول"), ("cars_parked", r"\bcars?\b|سيار"),
                 ("stock_out", r"نفد|نفذ|خلص|out of stock|ran out|runs out"),
                 ("orders_today", r"\borders?\b|طلبات"), ("sales_jod", r"\bsales\b|مبيعات")]


def offline_parse(text):
    """Backup only, when Gemini cannot be reached. The page then says "offline parser", never "LLM"."""
    t = " " + text.lower() + " "
    for dual, one in (("زبونين", "2 زبون"), ("موظفين", "2 موظف"), ("كوبين", "2 كوب"), ("شخصين", "2 شخص")):
        t = t.replace(dual, one)
    for w, d in WORDS.items():
        t = re.sub(rf"(?<!\w){re.escape(w)}(?!\w)", str(d), t)
    asks = bool(re.search(r"وضع الكافيه|كيف الكافيه|state of the caf|how is the caf", t))
    ms = re.search(r"(\d+)\s*(?:seconds?|secs?|ثواني|ثانية|ثانيه|ثوان)", t)
    if ms:
        t = t.replace(ms.group(0), " ")
    blinks, times = [], r"(\d+)\s*(?:times|مرات|مرة|مره)|once|twice|مرتين|(?:مرة|مره)(?:\s*1(?!\d))?"
    if re.search(r"blink|flash|times|once|twice|وم[ضي]|مرات|مرة|مره|مرتين", t):
        blinks = [int(m.group(1)) if m.group(1) else 2 if m.group(0) in ("twice", "مرتين") else 1 for m in re.finditer(times, t)]
        t = re.sub(times, " ", t)
    head, _, tail = re.split(r"(غير هيك|والا|وإلا|otherwise|\belse\b)", t, maxsplit=1) if re.search(r"غير هيك|والا|وإلا|otherwise|\belse\b", t) else (t, "", "")
    flash = r"وم[ّ]?ض|يومض|blink|flash"
    if not blinks and re.search(flash, t):                  # "blink" with no number: 3 times
        blinks = [3 if re.search(flash, head) else None, 3 if re.search(flash, tail) else None]
    if tail:
        t = head + " "                                      # the condition is in the first part
    thing = next((k for k, rx in OFFLINE_FACTS if re.search(rx, t)), None)
    nums = [int(x) for x in re.findall(r"\d+", t)]
    if thing and not nums and re.search(r"\bif\b|\bwhen\b|اذا|إذا|لما", t):
        none = bool(re.search(r"\bno\b|ما في|مافي|ما فيه", t))
        nums, t = [0 if none else 1], t + (" " if none else " at least ")
    if not nums:
        return {"valid": False, "asks_status": asks}
    extra = {"blink_true": blinks[0] if blinks else None, "blink_false": blinks[1] if len(blinks) > 1 else None, "asks_status": asks,
             "seconds_true": int(ms.group(1)) if ms else None}
    target = None
    if thing: target = thing
    elif re.search(r"customer|guest|زبون|زباين|زبائن|زبونين", t): target = "customer"
    elif re.search(r"staff|employee|worker|موظف", t): target = "staff"
    elif re.search(r"\bcups?\b|كوب|اكواب|أكواب", t): target = "cup"
    if re.search(r"between|بين", t) and len(nums) > 1:
        return {"valid": True, "op": "between", "n": nums[0], "m": nums[1], "target": target, "invert": False,
                "explain": f"ON when {target or 'count'} {nums[0]}..{nums[1]}", **extra}
    op = ">=" if thing and thing.startswith("event_") and not re.search(r"exactly|بالضبط", t) else "=="
    if re.search(r"at least|or more|minimum|على الأقل|على الاقل|او اكثر|أو أكثر", t): op = ">="
    elif re.search(r"at most|or less|or fewer|maximum|على الأكثر|او اقل|أو أقل", t): op = "<="
    elif re.search(r"more than|greater than|over|above|اكثر من|أكثر من", t): op = ">"
    elif re.search(r"fewer than|less than|under|below|اقل من|أقل من", t): op = "<"
    elif re.search(r"not equal|other than|غير", t): op = "!="
    inv = bool(re.search(r"turn (the )?led off|switch (it|the led) off|اطفي|أطفئ|طفي", t))
    return {"valid": True, "op": op, "n": nums[0], "m": None, "target": target, "invert": inv,
            "explain": f"{'OFF' if inv else 'ON'} when {target or 'count'} {op} {nums[0]}", **extra}


def _number(v):
    v = float(v)
    return int(v) if v == int(v) else round(v, 2)


def clean_rule(rule, facts=None):
    if not isinstance(rule, dict) or not rule.get("valid") or rule.get("op") not in OPS:
        return None
    try:
        rule["n"] = _number(rule.get("n") or 0)
        rule["m"] = None if rule.get("m") in (None, "") else _number(rule["m"])
    except (TypeError, ValueError, OverflowError):
        return None
    tg = rule.get("target")
    if tg and not (tg in GROUPS or tg in KNOWN_CLASSES or tg == "all" or tg in (facts or {}) or tg in EVENTS):
        rule["untracked"] = rule.get("untracked") or str(tg)
        return None                                         # never swap an unknown thing for a people count
    rule["target"] = tg or None
    rule["invert"] = bool(rule.get("invert"))
    rule["explain"] = str(rule.get("explain") or "")[:80]
    for k in ("blink_true", "blink_false"):
        try:
            v = int(rule.get(k) or 0)
        except (TypeError, ValueError):
            v = 0
        rule[k] = min(v, MAX_BLINKS) if v > 0 else None
    for k in ("seconds_true", "seconds_false"):
        try:
            v = float(rule.get(k) or 0)
        except (TypeError, ValueError):
            v = 0
        rule[k] = _number(min(v, MAX_SECONDS)) if v > 0 else None
    # what the LED does when the condition is true / not true: "on", "off", a number of blinks, or {"seconds": n}
    sec = lambda k: {"seconds": rule[k]} if rule[k] else None
    rule["on_true"] = rule["blink_true"] or ("off" if rule["invert"] else sec("seconds_true") or "on")
    rule["on_false"] = rule["blink_false"] or sec("seconds_false") or ("on" if rule["invert"] else "off")
    if rule["target"] in EVENTS:                            # it happens and passes: a steady light makes no sense
        rule["on_true"] = {"seconds": EVENT_S} if isinstance(rule["on_true"], str) else rule["on_true"]
        rule["on_false"] = "off" if isinstance(rule["on_false"], str) else rule["on_false"]
    return rule


# ---------------- the answer shown on the page ----------------
NAMES_AR = {"person": "الأشخاص (زباين وموظفين)", "customer": "الزباين", "staff": "الموظفين", "all": "كل الأشياء", "cup": "الأكواب",
            "chair": "الكراسي", "table": "الطاولات", "bag": "الشنط", "spill": "بقع الانسكاب",
            "customer_child": "الأطفال", "customer_elderly": "كبار السن", "customer_wheelchair": "زباين الكرسي المتحرك"}
NAMES_EN = {"person": "people (customers and staff)", "customer": "customers", "staff": "staff", "all": "objects of any kind",
            "cup": "cups", "chair": "chairs", "table": "tables", "bag": "bags", "spill": "spills"}


def is_arabic(text):
    return bool(re.search(r"[\u0600-\u06ff]", text or ""))


def name_of(target, ar):
    return (NAMES_AR if ar else NAMES_EN).get(target) or target.replace("_", " ")


def condition_text(rule, who, ar):
    """who = the full name of what is compared, such as "عدد الزباين"."""
    n, m = rule["n"], rule["m"]
    if rule["op"] == "always":
        return "دايمًا" if ar else "always"
    if rule["op"] == "never":
        return "ولا مرة" if ar else "never"
    if rule["target"] == "cafe_open":
        is_open = OPS[rule["op"]](1, n, m)
        return ("إذا الكافيه مفتوح" if is_open else "إذا الكافيه مسكّر") if ar else ("if the café is open" if is_open else "if the café is closed")
    if rule["target"] in EVENTS and rule["target"] != "event_group_arrived":
        return f"كل ما {who}" if ar else f"each time {who}"
    if ar:
        how = {"==": f"{n} بالضبط", "!=": f"أي رقم غير {n}", ">=": f"{n} أو أكثر", "<=": f"{n} أو أقل", ">": f"أكثر من {n}",
               "<": f"أقل من {n}", "between": f"بين {n} و{m}"}[rule["op"]]
        return f"كل ما {who} {how}" if rule["target"] in EVENTS else f"إذا {who} {how}"
    how = {"==": f"exactly {n}", "!=": f"not {n}", ">=": f"{n} or more", "<=": f"{n} or less", ">": f"more than {n}",
           "<": f"less than {n}", "between": f"between {n} and {m}"}[rule["op"]]
    return f"each time {who} is {how}" if rule["target"] in EVENTS else f"if {who} is {how}"


def play_time(a):
    """How long a timed action takes. Steady "on" / "off" are not timed: 0."""
    if isinstance(a, dict):
        return a["seconds"]
    return 0 if isinstance(a, str) else ONCE_S if a == 1 else a * BLINK_S


def play_on(a, t):
    """Is the LED on, t seconds after the action started?"""
    if isinstance(a, str):
        return a == "on"
    return 0 <= t < play_time(a) and (isinstance(a, dict) or a == 1 or t / BLINK_S % 1 < 0.5)


def action_text(a, ar):
    if isinstance(a, dict):
        n = a["seconds"]
        if ar:
            return "الليد بيضوي " + ("ثانية وحدة" if n == 1 else "ثانيتين" if n == 2 else f"{n} ثواني" if n <= 10 else f"{n} ثانية")
        return f"the LED is on for {n} second{'' if n == 1 else 's'}"
    if a == "on":
        return "الليد بيضوي" if ar else "the LED is on"
    if a == "off":
        return "الليد بيطفي" if ar else "the LED is off"
    if ar:
        return "الليد بيومض " + ("مرة وحدة" if a == 1 else "مرتين" if a == 2 else f"{a} مرات" if a <= 10 else f"{a} مرة")
    return "the LED blinks " + ("once" if a == 1 else "twice" if a == 2 else f"{a} times")


def cafe_text(v, ar):
    if v.get("cafe_open") is None:
        return ""
    if not v["cafe_open"]:
        return "الكافيه مسكّر هلأ." if ar else "The café is closed now."
    if ar:
        return (f"الكافيه مفتوح، الساعة فيه {v.get('_clock')}. الزباين بكل الكافيه {v.get('guests_now')}، والطاولات المشغولة {v.get('tables_busy')}"
                f" والفاضية {v.get('tables_empty')}، وطلبات اليوم {v.get('orders_today')}.")
    return (f"The café is open, café time {v.get('_clock')}. Customers in the whole café: {v.get('guests_now')}. Busy tables: {v.get('tables_busy')},"
            f" empty: {v.get('tables_empty')}. Orders today: {v.get('orders_today')}.")


def _overlap(a, b):
    w, h = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
    i = max(0, w) * max(0, h)
    return i / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - i + 1e-9)


def one_box_per_person(boxes):
    """YOLO sometimes boxes one person twice under two classes: keep the surer box, or the person counts twice."""
    keep, people = [], []
    for b in sorted(boxes or [], key=lambda b: -float(b.get("conf") or 0)):
        if GROUPS["person"](str(b.get("name", ""))) and b.get("bbox"):
            if any(_overlap(b["bbox"], p) >= 0.6 for p in people):
                continue
            people.append(b["bbox"])
        keep.append(b)
    return keep


def count_boxes(boxes):
    names = [str(b.get("name", "")) for b in one_box_per_person(boxes)]
    counts = {"all": len(names)}
    for g, f in GROUPS.items():
        counts[g] = sum(1 for n in names if f(n))
    for n in names:
        counts[n] = counts.get(n, 0) + 1
    return counts


class LlmLed:
    def __init__(self, get_det, send, get_facts=None, get_catalog=None, get_events=None):
        self.get_events, self._seen, self.last_event = get_events, 0, None
        self.get_det, self.send, self.get_facts, self.get_catalog = get_det, send, get_facts, get_catalog
        self.catalog, self.facts, self._facts_at = {}, {}, 0.0
        self.answers, self.untracked = [], ""
        self.asks = False                                   # the text also asked how the café is doing
        self.truth, self._cand, self._cand_at = None, None, 0.0
        self._play_at, self._play = 0.0, "off"              # the action running now, and when it started
        self.default = os.getenv("CAFE_LLM_DEFAULT", "person")
        self.lock = threading.Lock()
        self.rule, self.instruction, self.source, self.status = None, "", "", "waiting for an instruction"
        self.ignored = ""
        self.counts, self.led, self.fresh = {"all": 0}, False, False
        self._last_det, self._det_at, self._sent, self._sent_at = None, 0.0, None, 0.0
        threading.Thread(target=self._loop, daemon=True).start()

    def set_instruction(self, text):
        text = (text or "").strip()[:300]
        if not text:
            return self.clear()
        source, model = "LLM", ""
        try:
            cat = self.get_catalog() if self.get_catalog else {}
        except Exception:  # noqa: BLE001 - camera rules still work
            cat = {}
        try:
            raw, model = ask_gemini(text, cat)
        except Exception as e:  # noqa: BLE001 - no key / no internet: keep the demo alive, say so
            raw, source = offline_parse(text), f"offline parser ({str(e)[:60]})"
        raw = raw if isinstance(raw, dict) else {}
        rule = clean_rule(raw, cat)
        # "an item ran out" is one or more items, never zero (the model mixes it up with "milk ran out" = 0 left)
        if rule and rule["target"] in ("stock_out", "stock_low") and rule["op"] == "==" and rule["n"] == 0 \
                and not re.search(r"\b(?:no|nothing|none|zero)\b|ما في|مافي|ما فيه|ولا |صفر|(?<!\d)0(?!\d)|ما نفد|ما خلص", text.lower()):
            rule.update(op=">=", n=1, explain=f"ON when {rule['target']} >= 1")
        facts = self._read_facts([raw.get("target"), *(raw.get("answers") or [])])
        with self.lock:
            self.catalog, self.facts, self._facts_at = cat, facts, time.time()
            asked = raw.get("answers") if isinstance(raw.get("answers"), list) else []
            self.answers = [a for a in asked if isinstance(a, str) and a in cat][:6]
            self.untracked = str(raw.get("untracked") or "")[:60]
            self.instruction, self.rule, self.source = text, rule, source + (f" · {model}" if model else "")
            self.status = rule["explain"] if rule else "not a valid LED instruction: LED OFF"
            self.asks = bool(raw.get("asks_status"))
            self.ignored = str(raw.get("ignored") or "")[:120]
            self.truth = self._cand = None                  # a new rule plays its blinks from the start
            self._play, self.last_event = "off", None
            self._seen = max((e[0] for e in self._events()), default=0)      # only what happens from now on
        return self.state() | {"raw": raw}

    def clear(self):
        with self.lock:
            self.rule, self.instruction, self.source, self.status = None, "", "", "instruction cleared: LED OFF"
            self.asks, self.ignored, self.truth, self._cand, self._play = False, "", None, None, "off"
            self.answers, self.untracked = [], ""
        return self.state()

    def _read_facts(self, targets=()):
        """The stock list is slow to build, so it is read only when a target needs it."""
        try:
            return self.get_facts(any(str(t).startswith("stock_") for t in targets)) if self.get_facts else {}
        except Exception:  # noqa: BLE001
            return {}

    def _events(self):
        try:
            return self.get_events() if self.get_events else []
        except Exception:  # noqa: BLE001
            return []

    def _on_event(self, now):
        """A rule on something that happens: play its action once for each new event."""
        for seq, _, key, n in self._events():
            if seq <= self._seen:
                continue
            self._seen = seq
            if key == self.rule["target"]:
                ok = bool(OPS[self.rule["op"]](n, self.rule["n"], self.rule["m"]))
                self.last_event = {"n": n, "ok": ok}
                a = self.rule["on_true"] if ok else self.rule["on_false"]
                if not isinstance(a, str):
                    self._play, self._play_at = a, now
        return play_on(self._play, now - self._play_at)

    def _is_event(self):
        return bool(self.rule and self.rule["target"] in EVENTS)

    def _is_fact(self):
        return bool(self.rule and self.rule["target"] in self.catalog)

    def _value(self):
        """The number the rule compares. None = not available now (no fresh picture, or the system has no value)."""
        if self._is_event():
            return (self.last_event or {}).get("n")
        if self._is_fact():
            return self.facts.get(self.rule["target"])
        return self.counts.get((self.rule or {}).get("target") or self.default, 0) if self.fresh else None

    def _check(self):
        """Is the typed condition true now? None = no rule, or no value to compare."""
        if self.rule and self.rule["op"] in ("always", "never"):
            return self.rule["op"] == "always"
        v = self._value() if self.rule else None
        return None if v is None else bool(OPS[self.rule["op"]](v, self.rule["n"], self.rule["m"]))

    def _decide(self, now=None):
        now = now or time.time()
        if self._is_event():
            return self._on_event(now)
        ok = self._check()
        if ok is None:                                      # LED off; timed actions start again when the value is back
            self.truth, self._cand, self._play = None, None, "off"
            return False
        timed = not (isinstance(self.rule["on_true"], str) and isinstance(self.rule["on_false"], str))
        if ok != self._cand:
            self._cand, self._cand_at = ok, now
        if ok != self.truth and (not timed or now - self._cand_at >= (STEADY_S if self.truth is None else 2.5 * STEADY_S)):
            self.truth = ok
            self._play, self._play_at = self.rule["on_true"] if ok else self.rule["on_false"], now
        return play_on(self._play, now - self._play_at)

    def _running(self, now=None):
        """A timed action is being played now."""
        return 0 < play_time(self._play) > (now or time.time()) - self._play_at

    def _blinking(self, now=None):
        return isinstance(self._play, int) and self._play > 1 and self._running(now)

    def _done(self, ar):
        """After the blinks the LED is off again: say so, or it looks as if nothing happened."""
        if isinstance(self._play, str) or self._running() or self._is_event():
            return ""
        return ("نفّذها الليد وخلص. بيعيد لما يتغيّر جواب الشرط، أو لما تكبس نفّذ مرة ثانية." if ar
                else "The LED has done it. It repeats when the answer changes, or when you send the instruction again.")

    def reply(self):
        """What the page says: what was understood, the value now and where it comes from, and why the LED is on or off."""
        text, rule, ar = self.instruction, self.rule, is_arabic(self.instruction)
        if not text:
            return []
        out = [cafe_text(self.facts, ar)] if self.asks else []
        for a in self.answers:
            v, name = self.facts.get(a), self.catalog[a][1 if ar else 2]
            if a == "cafe_open" and v is not None:
                out.append(("الكافيه مفتوح." if v else "الكافيه مسكّر.") if ar else ("The café is open." if v else "The café is closed."))
            else:
                out.append(f"{name}: {v}" if v is not None else f"{name}: " + ("القيمة مش متوفرة هلأ" if ar else "not available now"))
        if self.untracked:
            out.append(f"النظام ما بيتابع \"{self.untracked}\"، فما بقدر أحكم عليه." if ar
                       else f"The system does not track \"{self.untracked}\", so I cannot judge it.")
        if rule is None:
            if self.untracked or any(out):
                out.append("ما في أمر لليد، فهو طافي." if ar else "There is no LED instruction, so the LED is off.")
            elif ar:
                out.append("ما لقيت بالجملة أمر لليد، فالليد بضل طافي. اكتبلي متى يضوي، مثلًا: ضوّي الليد إذا في 3 زباين أو أكثر.")
            else:
                out.append("I found no LED instruction in this text, so the LED stays off. Tell me when to light it, for example: turn on the LED if there are at least 3 customers.")
            return [x for x in out if x]
        tg, fact, v, ok = rule["target"] or self.default, self._is_fact(), self._value(), self._check()
        event = self._is_event()
        if event:
            who = EVENTS[tg][2 if ar else 3]
        elif fact:
            who = self.catalog[tg][1 if ar else 2]
        else:
            who = f"عدد {name_of(tg, True)}" if ar else f"the number of {name_of(tg, False)}"
        cond, yes, no = condition_text(rule, f'"{who}"' if fact else who, ar), action_text(rule["on_true"], ar), action_text(rule["on_false"], ar)
        if rule["op"] in ("always", "never"):
            out.append(f"فهمت: {yes if ok else no} بدون شرط." if ar else f"Understood: {yes if ok else no}, with no condition.")
        else:
            out.append(f"فهمت: {cond}، {yes}. غير هيك {no}." if ar else f"Understood: {cond}, {yes}. Otherwise {no}.")
        if self.ignored:
            out.append(f"هاد الجزء ما بقدر أعمله: {self.ignored}" if ar else f"I cannot do this part: {self.ignored}")
        if rule["op"] in ("always", "never"):
            pass
        elif event:
            e, sized = self.last_event, tg == "event_group_arrived"
            if not e:
                out.append("بستنى هالإشي يصير. الليد طافي لحد ما يوصلني من النظام (مش من الكاميرا المعروضة)." if ar
                           else "Waiting for it to happen. The LED stays off until the system reports it (not the camera on screen).")
            elif ar:
                out.append((f"آخر مجموعة دخلت حسب النظام: {e['n']}. " if sized else "آخر مرة صار، حسب النظام. ")
                           + f"الشرط {'تحقق' if e['ok'] else 'ما تحقق'}، ف{yes if e['ok'] else no}. وبستنى الجاي.")
            else:
                out.append((f"Last group that came in, by the system: {e['n']}. " if sized else "It happened, by the system. ")
                           + f"The condition is {'met' if e['ok'] else 'not met'}, so {yes if e['ok'] else no}. Waiting for the next one.")
        elif v is None:
            if fact:
                out.append("هاي القيمة مش متوفرة بالنظام هلأ، فالليد طافي." if ar else "The system does not have this value now, so the LED is off.")
            else:
                out.append("ما في صورة جديدة من الكاميرا، فالليد طافي. شغّل المحاكاة ثلاثية الأبعاد." if ar
                           else "There is no fresh camera picture, so the LED is off. Start the 3D café.")
        elif ar:
            if tg == "cafe_open":
                now = "الكافيه هلأ " + ("مفتوح" if v else "مسكّر")
            else:
                now = f"حسب النظام (كل الكافيه)، {who} هلأ: {v}" if fact else f"الكاميرا المعروضة شايفة هلأ {v} من {name_of(tg, True)}"
            out.append(f"{now}. الشرط {'تحقق' if ok else 'ما تحقق'}، ف{yes if ok else no}.")
        else:
            if tg == "cafe_open":
                now = "The café is " + ("open" if v else "closed") + " now"
            else:
                now = f"By the system (whole café), {who} now: {v}" if fact else f"The camera on screen sees {v} {name_of(tg, False)} now"
            out.append(f"{now}. The condition is {'met' if ok else 'not met'}, so {yes if ok else no}.")
        out.append(self._done(ar))
        return [x for x in out if x]

    def _loop(self):
        while True:
            try:
                det = self.get_det() or {}
                now = time.time()
                if det is not self._last_det and det.get("boxes") is not None:
                    self._last_det, self._det_at = det, now
                if (self._is_fact() or self.answers or self.asks) and now - self._facts_at >= 1.5:   # only when used
                    facts = self._read_facts([(self.rule or {}).get("target"), *self.answers])
                    self.facts, self._facts_at = facts, time.time()
                with self.lock:
                    self.fresh = now - self._det_at <= STALE_S
                    self.counts = count_boxes(det.get("boxes")) if self.fresh else {"all": 0}
                    self.led = self._decide(now)
                    on = self.led
                if on != self._sent or now - self._sent_at >= 1.0:   # on change, and as a 1 s heartbeat
                    self.send("X,1" if on else "X,0")
                    self._sent, self._sent_at = on, now
            except Exception:  # noqa: BLE001 - the cafe must never stop because of this panel
                pass
            time.sleep(0.1)

    def state(self):
        with self.lock:
            tg = (self.rule or {}).get("target") or self.default
            return {"reply": self.reply(), "arabic": is_arabic(self.instruction), "blinking": self._blinking(),
                    "instruction": self.instruction, "rule": self.rule, "source": self.source, "status": self.status,
                    "target": tg, "count": self._value() if self.rule else self.counts.get(tg, 0),
                    "from": "system" if self._is_fact() or self._is_event() else "camera",
                    "arabic_name": self.catalog[tg][1] if self._is_fact() else ("آخر مجموعة دخلت" if tg == "event_group_arrived" else "آخر مرة صار") if self._is_event() else "", "counts": self.counts, "led": self.led,
                    "camera_live": self.fresh, "default_target": self.default}


class InstructionBody(BaseModel):
    text: str = ""


def make_llm_led_router(get_det, send, get_facts=None, get_catalog=None, get_events=None):
    router = APIRouter()
    ctl = LlmLed(get_det, send, get_facts, get_catalog, get_events)
    router.llm_led = ctl

    @router.post("/api/llm_led/instruction")
    def instruction(body: InstructionBody):
        return ctl.set_instruction(body.text)

    @router.post("/api/llm_led/clear")
    def clear():
        return ctl.clear()

    @router.get("/api/llm_led/state")
    def state():
        return ctl.state()

    @router.get("/llm", response_class=HTMLResponse)
    def page():
        return PAGE.read_text(encoding="utf-8")

    return router


PAGE = Path(__file__).resolve().parents[1] / "frontend" / "llm.html"
