"""Voice / text control of the dashboard + a café chatbot.

Commands ("شغّل سيناريو الانسكاب على طاولة 3", "حوّل المود لليل", "كاميرا المطبخ", "وقّف اليوم"...)
are understood by OUR OWN intent parser (keywords + numbers, Arabic and English). No AI is used for commands.

Only when the sentence is not a command, it goes to the chatbot (conversation only, it changes nothing):
  CAFE_CHAT_PROVIDER = gemini | grok        (default: whichever key exists, Gemini first)
  GEMINI_API_KEY  (+ GEMINI_MODEL, default gemini-3.5-flash-lite)
  XAI_API_KEY     (+ GROK_MODEL,   default grok-4)
Keys go in the git-ignored dashboard/.env, never in code.

    POST /api/voice/command {text}  -> {ok, intent, say_ar, result}
    POST /api/chat {message, history?} -> {ok, reply, provider}
    GET  /api/voice/help
"""
import asyncio
import json
import os
import re
import urllib.error
import urllib.request
from datetime import datetime

from fastapi import APIRouter
from pydantic import BaseModel, Field

AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩٫", "0123456789.")
AR_NUM = {"واحد": 1, "وحدة": 1, "اثنين": 2, "اتنين": 2, "ثنتين": 2, "ثلاث": 3, "تلات": 3, "ثلاثة": 3, "اربع": 4, "أربع": 4,
          "خمس": 5, "ست": 6, "سته": 6, "ستة": 6, "سبع": 7, "ثمان": 8, "تمان": 8, "تسع": 9, "عشر": 10, "عشرة": 10,
          "احدعش": 11, "إحدى عشر": 11, "حدعش": 11, "اطنعش": 12, "اثنا عشر": 12, "ثلطعش": 13, "ثلاثة عشر": 13,
          "اربعطعش": 14, "أربعة عشر": 14}

SCENARIOS = [   # (scenario id, words). First match wins, so specific words come first.
    ("wheelchair_door", ["كرسي متحرك", "كرسي", "متحرك", "wheelchair"]),
    ("uniform_violation", ["مخالفة", "زي", "يونيفورم", "uniform", "violation"]),
    ("drink_spill", ["انسكاب", "انكب", "كب", "سكب", "spill"]),
    ("lost_bag", ["حقيبة", "شنطة", "منسي", "منسية", "lost", "bag"]),
    ("supplier_delivery", ["مورد", "مورّد", "شحنة", "توريد", "supplier", "delivery"]),
    ("bill_request", ["حساب", "فاتورة", "bill"]),
    ("call_waiter", ["نادل", "نداء", "جرسون", "waiter", "call"]),
    ("customer_seated", ["زبون", "زباين", "customer", "seated", "يجلس"]),
]
CAMERAS = [("kitchen_cam", ["مطبخ", "kitchen"]), ("counter_cam", ["كاشير", "كاونتر", "cashier", "counter"]),
           ("door_cam", ["مدخل", "باب", "entrance", "door"]), ("back_door_cam", ["مستودع", "مخزن", "storage"]),
           ("terrace_cam", ["خارج", "تراس", "برا", "outdoor", "terrace"]), ("parking_cam", ["باركينق", "باركنج", "موقف", "parking"]),
           ("table_cam", ["صالة", "طاولات", "hall"])]


PREFIXES = ("", "ال", "و", "وال", "ب", "بال", "ل", "لل", "ع")


def has(text, words):
    """Long words match anywhere; short ones (3 letters or less) only as a whole word, maybe with ال/و/ب/ل."""
    toks = set(re.findall(r"\w+", text))
    for w in words:
        if len(w) > 3 or " " in w:
            if w in text:
                return True
        elif any(p + w in toks for p in PREFIXES):
            return True
    return False


def find_table(text):
    m = re.search(r"\bt\s*(\d{1,2})\b", text)
    if not m:
        m = re.search(r"(?:طاولة|طاوله|table)\s*(?:رقم\s*)?(\d{1,2})", text)
    if m:
        return f"T{int(m.group(1))}"
    m = re.search(r"(?:طاولة|طاوله|table)\s*(?:رقم\s*)?(\S+(?:\s+عشر)?)", text)
    if m:
        for w, n in sorted(AR_NUM.items(), key=lambda x: -len(x[0])):
            if m.group(1).startswith(w) or m.group(0).endswith(w):
                return f"T{n}"
    return None


def parse_command(raw):
    """Text -> {intent, args, say_ar}. intent 'chat' means: not a command."""
    text = (raw or "").translate(AR_DIGITS).lower().strip()
    t = re.sub(r"[ًٌٍَُِّْـ]", "", text)          # drop harakat/tatweel
    table = find_table(t)
    I = lambda intent, say, **a: {"intent": intent, "args": a, "say_ar": say}
    if not t:
        return I("chat", "")
    # agent goal: "الهدف ..." / "goal: ..."
    m = re.match(r"^(?:هدف|الهدف|هدف الوكيل|goal)\s*[:：]?\s*(.+)$", t)
    if m:
        g = re.sub(r"^\s*(?:هدف الوكيل|الهدف|هدف|goal)\s*[:：]?\s*", "", raw.strip(), flags=re.I)
        return I("set_goal", "تمام، أعطيت الوكيل الهدف الجديد", goal=g)
    if has(t, ["كاميرا", "كاميره", "camera", "cam "]):
        for alias, words in CAMERAS:
            if has(t, words):
                return I("camera", "حوّلت الكاميرا", alias=alias)
        return I("camera", "حوّلت للكاميرا التالية", alias="table_cam")
    if has(t, ["طيار", "تلقائي", "اوتوبايلوت", "autopilot", "auto pilot"]):
        off = has(t, ["طفي", "اطفي", "وقف", "أوقف", "الغي", "ألغي", "off", "stop", "disable"])
        return I("autopilot", "أطفأت الطيار الآلي" if off else "شغّلت الطيار الآلي: كل يوم يبدأ لحاله", on=not off)
    if has(t, ["ليل", "ليلي", "مسا", "مساء", "مسائي", "night", "evening", "dark", "غامق"]):
        return I("mode", "حوّلت المود لليل", mode="night")
    if has(t, ["نهار", "صباح", "صبح", "morning", "light mode", "day mode", "فاتح"]):
        return I("mode", "حوّلت المود للنهار", mode="day")
    if has(t, ["هادي", "هدوء", "عادي", "عادية", "normal", "quiet", "calm"]) and not has(t, ["سيناريو", "scenario"]):
        return I("crowd", "رجّعت الزحمة عادية", peak=False)
    if has(t, ["زحمة", "زحمه", "ذروة", "ذروه", "peak", "rush", "busy"]):
        return I("crowd", "شغّلت وقت الذروة", peak=True)
    if has(t, ["تقرير", "report"]):
        if has(t, ["أسبوع", "اسبوع", "أسبوعي", "اسبوعي", "week", "weekly"]):
            return I("report", "جهّزت تقرير الزبائن الأسبوعي", period="week")
        return I("report", "جهّزت تقرير هلأ", period="shift")
    if has(t, ["راجع", "مراجعة", "review"]):
        return I("agent_review", "طلبت من الوكيل يراجع الوضع")
    for sc, words in SCENARIOS:
        if has(t, words):
            return I("scenario", "شغّلت السيناريو", scenario=sc, table=table)
    m = re.search(r"(?:سرعة|سرعه|speed|x)\s*(\d{1,2})", t)
    if m or has(t, ["أسرع", "اسرع", "faster"]):
        return I("day", "غيّرت السرعة", action="speed", speed=int(m.group(1)) if m else 10)
    if has(t, ["كمل", "كمّل", "استأنف", "استانف", "تابع", "resume", "continue"]):
        return I("day", "كمّلنا اليوم", action="resume")
    if has(t, ["مؤقت", "استنى", "pause", "hold"]):
        return I("day", "وقّفت اليوم مؤقتاً", action="pause")
    if has(t, ["وقف", "أوقف", "اوقف", "سكر", "انهي", "أنهي", "خلص", "stop", "end", "close"]):
        return I("day", "أنهيت اليوم", action="stop")
    if has(t, ["ابدأ", "ابدا", "شغل", "افتح", "يلا", "start", "open", "begin"]) and has(t, ["يوم", "كافيه", "مقهى", "day", "cafe", "شغل"]):
        return I("day", "بدأ يوم العمل", action="start")
    return I("chat", "")


# ---------------- chatbot (conversation only) ----------------
CHAT_SYSTEM = ("أنت مساعد مقهى Smart Café داخل لوحة التحكم. جاوب بالعربي الأردني باختصار (جملتين أو ثلاث). "
               "عندك حالة المقهى الحالية تحت. ما بتقدر تنفّذ أوامر: إذا المستخدم بده يغيّر إشي، قله يحكي الأمر صوتياً "
               "مثل: شغّل سيناريو الانسكاب، حوّل المود لليل، كاميرا المطبخ، وقّف اليوم. لا تخترع أرقام.")


def _post_json(url, body, headers, timeout=20):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json", **headers})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def chat_provider():
    want = os.getenv("CAFE_CHAT_PROVIDER", "").lower()
    if want in ("gemini", "grok"):
        return want if os.getenv("GEMINI_API_KEY" if want == "gemini" else "XAI_API_KEY") else None
    return "gemini" if os.getenv("GEMINI_API_KEY") else "grok" if os.getenv("XAI_API_KEY") else None


def chat_once(message, history, context):
    prov = chat_provider()
    if not prov:
        return {"ok": False, "provider": None,
                "reply": "الشات بوت مش مفعّل: حط GEMINI_API_KEY أو XAI_API_KEY بملف dashboard/.env. الأوامر الصوتية شغالة بدونه."}
    system = CHAT_SYSTEM + "\n\nحالة المقهى:\n" + json.dumps(context, ensure_ascii=False, default=str)[:3500]
    hist = [h for h in (history or [])[-8:] if h.get("role") in ("user", "assistant") and h.get("text")]
    try:
        if prov == "gemini":
            model = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
            contents = [{"role": "model" if h["role"] == "assistant" else "user", "parts": [{"text": h["text"][:1500]}]} for h in hist]
            contents.append({"role": "user", "parts": [{"text": message[:1500]}]})
            out = _post_json(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                             {"systemInstruction": {"parts": [{"text": system}]}, "contents": contents,
                              "generationConfig": {"maxOutputTokens": 400, "temperature": 0.5}},
                             {"x-goog-api-key": os.environ["GEMINI_API_KEY"]})
            text = "".join(p.get("text", "") for p in out["candidates"][0]["content"]["parts"]).strip()
        else:
            model = os.getenv("GROK_MODEL", "grok-4")
            msgs = [{"role": "system", "content": system}] + [{"role": h["role"], "content": h["text"][:1500]} for h in hist]
            msgs.append({"role": "user", "content": message[:1500]})
            out = _post_json("https://api.x.ai/v1/chat/completions", {"model": model, "messages": msgs, "max_tokens": 400},
                             {"Authorization": "Bearer " + os.environ["XAI_API_KEY"]})
            text = out["choices"][0]["message"]["content"].strip()
        return {"ok": True, "provider": prov, "model": model, "reply": text or "…"}
    except urllib.error.HTTPError as e:
        return {"ok": False, "provider": prov, "reply": f"الشات بوت رد بخطأ {e.code}. تأكد من المفتاح واسم الموديل."}
    except Exception as e:     # no internet, bad key, changed response shape
        return {"ok": False, "provider": prov, "reply": f"ما قدرت أوصل للشات بوت ({type(e).__name__})."}


class VoiceBody(BaseModel):
    text: str


class ChatBody(BaseModel):
    message: str
    history: list[dict] = Field(default_factory=list)


def make_voice_router(judges, vision_hub, shift, data):
    router = APIRouter()
    hub, day = judges.hub, judges.day

    def context():
        tables = data.get_tables()
        busy = {}
        for t in tables:
            busy[t["state"]] = busy.get(t["state"], 0) + 1
        st = day.status()
        return {"time": datetime.now().strftime("%H:%M"), "day": {k: st.get(k) for k in ("status", "clock", "speed")},
                "tables_by_state": busy, "alerts": [{"kind": a.get("kind"), "table": a.get("table_id")} for a in shift.desk.list("open")][:8],
                "agent_goal": shift.goal, "pending_approvals": [a["title_ar"] for a in shift.approvals.values() if a["status"] == "pending"],
                "low_stock": [i["name_en"] for i in data.get_menu() if i.get("stock_status") in ("LOW", "OUT")][:10]}

    async def execute(cmd):
        i, a = cmd["intent"], cmd["args"]
        if i == "scenario":
            r = await judges.scenario(a["scenario"], a.get("table"))
            return {"ok": bool(r.get("ok")), "mode": r.get("mode"), "error": r.get("error")}
        if i == "day":
            r = await judges.day_action(a["action"], a.get("speed"), False, "voice")
            return {"ok": True, "day": r.get("day") if isinstance(r, dict) else None}
        if i == "mode":
            await hub.to_dash({"type": "ui_mode", "mode": a["mode"], "ts": datetime.now().isoformat()})
            r = await judges.scenario("night_mode" if a["mode"] == "night" else "day_mode")
            return {"ok": True, "unity": r.get("ok")}
        if i == "crowd":
            day.crowd = 2.0 if a["peak"] else 1.0
            r = await judges.scenario("set_peak" if a["peak"] else "set_normal")
            return {"ok": bool(r.get("ok")), "unity": r.get("ok"), "error": r.get("error")}
        if i == "camera":
            sent = await vision_hub.switch({"alias": a["alias"]})
            if not sent:
                await hub.to_unity({"type": "switch_camera", "alias": a["alias"]})
            return {"ok": True}
        if i == "autopilot":
            r = await judges.set_autopilot(a["on"])
            return {"ok": True, "on": r.get("on")}
        if i == "report":
            out = shift._report_write({"period": a.get("period", "shift"), "notes_ar": "طلب المدير تقريراً بالصوت."})
            await shift.push()
            return out
        if i == "agent_review":
            shift.start()
            shift.wake("voice: manager asked for a review")
            return {"ok": True}
        if i == "set_goal":
            shift.start()
            shift.set_goal(a["goal"], by="manager (voice)")
            await shift.push()
            return {"ok": True, "plan": [p["step"] for p in shift.plan]}
        return {"ok": False}

    @router.post("/api/voice/command")
    async def voice_command(body: VoiceBody):
        cmd = parse_command(body.text[:400])
        if cmd["intent"] == "chat":
            res = await asyncio.get_running_loop().run_in_executor(None, chat_once, body.text[:1500], [], context())
            return {"ok": res["ok"], "intent": "chat", "say_ar": res["reply"], "result": res}
        try:
            res = await execute(cmd)
        except Exception as e:
            res = {"ok": False, "error": str(e)[:200]}
        say = cmd["say_ar"] if res.get("ok") else "ما زبط: " + (res.get("error") or "جرّب مرة ثانية")
        if cmd["intent"] == "scenario" and res.get("mode") == "demo":
            say += " (عرض تجريبي، Unity مش متصل)"
        await hub.to_dash({"type": "voice", "text": body.text[:200], "intent": cmd["intent"], "args": cmd["args"],
                           "say_ar": say, "ok": bool(res.get("ok")), "ts": datetime.now().isoformat()})
        return {"ok": bool(res.get("ok")), "intent": cmd["intent"], "args": cmd["args"], "say_ar": say, "result": res}

    @router.post("/api/chat")
    async def chat(body: ChatBody):
        return await asyncio.get_running_loop().run_in_executor(None, chat_once, body.message, body.history, context())

    @router.get("/api/voice/help")
    def voice_help():
        return {"chat_provider": chat_provider(), "examples_ar": [
            "شغّل سيناريو الانسكاب على طاولة 3", "سيناريو حقيبة منسية", "زبون على كرسي متحرك", "مخالفة زي",
            "حوّل المود لليل", "رجّع النهار", "وقت ذروة", "زحمة عادية", "ابدأ اليوم", "وقف مؤقت", "كمّل", "سرعة 10",
            "وقّف اليوم", "كاميرا المطبخ", "شغّل الطيار الآلي", "تقرير", "تقرير أسبوعي", "الهدف: نظافة خلال 3 دقائق والمخزون فوق 1.5"]}

    return router
