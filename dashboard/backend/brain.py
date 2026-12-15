"""The shift agent's brain: goal -> objectives -> plan -> actions -> verification.

1. GoalPlanner  (when GEMINI_API_KEY is set) sends the manager's goal, in any wording, to Gemini, which splits it
                into steps chosen ONLY from the objectives the agent can really carry out, with their numbers
                (minutes, days of stock cover, discount %...), a reason per step, and the parts of the goal the
                café cannot do yet. The answer is checked (known keys, numbers in range) before it is used.
   GoalParser   the offline fallback (no key / Gemini down / bad answer): keywords + numbers in the text.
                A general goal ("شغّل الوردية") expands into the full shift bundle.
2. Planner      every cycle reads the café (beliefs: snapshot), asks each objective what is wrong now
                (situations) and which METHOD fixes it, scores the candidate actions (urgency x risk x age) and
                picks them in order, skipping anything already in progress (open task, pending approval).
3. Executor     (shift_agent.py) runs each action through a real tool, reads the result and marks the step
                done / blocked; failed tools are retried next cycle or escalated, never reported as done.
Every action carries its reason, so the dashboard and the audit log can show WHY the agent did it.
"""
import json
import os
import re
import urllib.request
from dataclasses import dataclass, field

AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩٫", "0123456789.")


@dataclass
class Objective:
    key: str
    title_ar: str
    params: dict = field(default_factory=dict)
    why: str = ""          # how the agent got it from the goal text (matched words / whole-shift bundle)


@dataclass
class Action:
    tool: str
    args: dict
    why: str
    priority: float = 1.0
    objective: str = ""
    key: str = ""          # de-duplication key (same problem -> same key)


# keyword -> objective. Several words per objective, Arabic (MSA + Jordanian) and English.
VOCAB = {
    "clean_tables": ["نظاف", "نظيف", "تنظيف", "تنظف", "متسخ", "وسخ", "clean", "dirty", "tidy"],
    "serve_calls": ["نداء", "نداءات", "الحساب", "فاتور", "خدمة", "رد على", "ردّ", "call", "bill", "service"],
    "safety": ["انسكاب", "سلامة", "انزلاق", "spill", "safety"],
    "lost_items": ["منسي", "منسية", "أغراض", "اغراض", "أمانات", "lost", "forgotten"],
    "accessibility": ["كرسي متحرك", "ذوي", "احتياجات", "إعاقة", "wheelchair", "accessib"],
    "uniform": ["زي", "يونيفورم", "هيرنيت", "قفاز", "كفوف", "uniform", "hairnet", "glove"],
    "stock_cover": ["مخزون", "تغطية", "المخزن", "نفاد", "ينفد", "stock", "inventory", "coverage"],
    "supplier": ["مورد", "مورّد", "توريد", "شحنة", "طلبية", "supplier", "delivery"],
    "offers": ["عرض", "عروض", "خصم", "ترويج", "تخفيض", "offer", "discount", "promo"],
    "report": ["تقرير", "report", "ملخص"],
    "front_of_house": ["حجز", "حجوزات", "انتظار", "بيجر", "قائمة الانتظار", "reservation", "booking", "waitlist", "waiting"],
    "breaks": ["بريك", "استراحة", "استراحات", "break"],
    "kitchen": ["مطبخ", "البار", "باريستا", "تحضير", "طابور", "kitchen", "bar", "queue"],
    "guest_experience": ["انتظار الطلب", "تأخير", "رضا", "تجربة", "wait time", "experience"],
    "duties": ["مهام", "هدوء", "مستودع", "مسح", "أرضيات", "ترتيب", "duties", "quiet", "mop", "storage"],
    "service_recovery": ["غلط", "خطأ", "تعويض", "شكوى", "هدر", "wrong", "complaint", "compensat", "waste"],
    "bakery_clearance": ["مخبوزات", "كرواسون", "دونات", "آخر اليوم", "bakery", "leftover", "end of day"],
    "seating_fit": ["طاولة كبيرة", "طاولة أصغر", "جلوس", "توزيع الطاولات", "seating", "big table"],
    "traffic": ["ذروة", "ذروه", "زحمة", "زحمه", "تدفق", "أسبوعي", "اسبوعي", "حركة الزبائن", "peak", "traffic", "footfall", "weekly"],
}
GENERAL = ["وردية", "الوردية", "كل شي", "كل شيء", "المقهى كامل", "الكافيه كامل", "shift", "everything", "whole cafe"]
BUNDLE = ["clean_tables", "serve_calls", "safety", "lost_items", "accessibility", "uniform", "stock_cover", "supplier",
          "report", "traffic", "front_of_house", "breaks", "kitchen", "guest_experience", "duties", "service_recovery",
          "bakery_clearance", "seating_fit"]
# always watched, whatever the manager writes: a real shift manager never stops looking at these risks
ALWAYS = ["clean_tables", "serve_calls", "safety", "lost_items", "accessibility", "stock_cover", "supplier",
          "kitchen", "guest_experience", "service_recovery", "front_of_house", "breaks", "duties", "bakery_clearance",
          "seating_fit", "traffic", "report"]
TITLES = {
    "clean_tables": "كل طاولة متسخة تتنظف خلال {sla} دقائق (وإلا تصعيد للمدير)",
    "serve_calls": "الرد على نداءات الزبائن وطلبات الحساب خلال {sla} دقائق",
    "safety": "أي انسكاب: موظف فوراً + لمبة حمراء + تنبيه",
    "lost_items": "الأغراض المنسية للأمانات وتسجيلها (بدون صور أشخاص)",
    "accessibility": "زبون على كرسي متحرك: موظف للباب وطاولة مناسبة",
    "uniform": "مخالفة زي: تذكير لطيف للموظف (بدون عقوبات)",
    "stock_cover": "تغطية المخزون فوق {threshold} يوم: مسودة طلبية للمدير",
    "supplier": "متابعة المورّد: تأخر أكثر من {grace} دقيقة = إبلاغ المدير وإيقاف ترشيح الأصناف الناقصة",
    "offers": "عرض على الأصناف الراكدة بخصم {pct}% ضمن حد الربح",
    "report": "تقرير {when}",
    "front_of_house": "الحجوزات وقائمة الانتظار: تأكيد/بديل لكل حجز، حجز الطاولة قبل ربع ساعة، وبيجر للمنتظرين أول ما تفضى طاولة",
    "breaks": "بريكات الموظفين: موافقة أو تأجيل حسب ضغط الزبائن والطلبات والمهام (بدون ما يضل قسم فاضي)",
    "traffic": "اكتشاف أيام وساعات الذروة من عدّاد الباب: توقّع لليوم، تنبيه قبل الذروة، وتقرير زبائن أسبوعي",
    "kitchen": "ضغط البار والمطبخ: إذا الطابور طوّل بنقل موظف صالة يساعد ونوقف ترشيح الأصناف البطيئة",
    "duties": "وقت الهدوء: مهام فعلية للموظفين (تجهيز، تعبئة البار، تعقيم، مسح، ترتيب المستودع) حسب حالة الكافيه",
    "service_recovery": "طلب غلط: إعادة تحضير بأولوية + تعويض مناسب (الكبير بموافقة المدير) وتسجيل الهدر",
    "bakery_clearance": "مخبوزات اليوم الزايدة: ترشيح ثم عرض آخر اليوم بدون ما ننزل عن هامش الربح",
    "seating_fit": "شخص أو شخصين على طاولة كبيرة وفي طاولة أصغر فاضية: نادل يسأل بلطف ويقترح النقل (الطاولات الكبيرة للمجموعات)",
    "guest_experience": "تجربة الزبون: انتظار طويل أو زبون مشي = سبب + إجراء + إبلاغ المدير",
}


class GoalParser:
    def __init__(self, cfg):
        self.cfg = cfg

    def parse(self, goal):
        text = (goal or "").translate(AR_DIGITS).lower()
        keys = [k for k, words in VOCAB.items() if any(w in text for w in words)]
        general = any(w in text for w in GENERAL)
        if general or not keys:
            keys = list(dict.fromkeys(keys + BUNDLE))          # general goal -> whole shift, keep explicit extras
        keys = list(dict.fromkeys(keys + ALWAYS))              # the instructions add focus; the risks stay watched
        nums = [float(n) for n in re.findall(r"\d+(?:\.\d+)?", text)]
        minutes = self._near(text, ["دقيق", "دقائق", "دقايق", "min"])
        percent = self._near(text, ["%", "بالمية", "بالمئة", "percent"])
        threshold = next((n for n in nums if 0.2 <= n <= 5 and n != int(n)), None)        # e.g. 1.2 days
        c = self.cfg
        params = {
            "clean_tables": {"sla": minutes or c["tables"]["dirty_sla_minutes"]},
            "serve_calls": {"sla": minutes or c["tables"]["dirty_sla_minutes"]},
            "stock_cover": {"threshold": threshold or c["inventory"]["low_cover_threshold"]},
            "supplier": {"grace": c["inventory"]["supplier_grace_minutes"]},
            "offers": {"pct": percent or c["offers"]["max_discount_no_approval_pct"]},
            "report": {"when": "hourly" if any(w in text for w in ["كل ساعة", "hourly", "every hour"]) else "closing"},
        }
        out = []
        for k in keys:
            p = params.get(k, {})
            if k == "report":
                title = TITLES[k].format(when="كل ساعة" if p.get("when") == "hourly" else "نهاية اليوم")
            else:
                title = TITLES[k].format(**p) if "{" in TITLES[k] else TITLES[k]
            hit = [w for w in VOCAB.get(k, []) if w in text][:3]
            why = ("من كلمات الهدف: " + "، ".join(hit)) if hit else "ضمن إدارة الوردية الكاملة"
            out.append(Objective(k, title, p, why))
        return out

    @staticmethod
    def _near(text, units):
        for u in units:
            m = re.search(r"(\d+(?:\.\d+)?)\s*" + re.escape(u), text)
            if m:
                v = float(m.group(1))
                return int(v) if v.is_integer() else v
        return None


    def title(self, key, p):
        if key == "report":
            return TITLES[key].format(when="كل ساعة" if p.get("when") == "hourly" else "نهاية اليوم")
        return TITLES[key].format(**p) if "{" in TITLES[key] else TITLES[key]

    def defaults(self):
        c = self.cfg
        return {"clean_tables": {"sla": c["tables"]["dirty_sla_minutes"]},
                "serve_calls": {"sla": c["tables"]["dirty_sla_minutes"]},
                "stock_cover": {"threshold": c["inventory"]["low_cover_threshold"]},
                "supplier": {"grace": c["inventory"]["supplier_grace_minutes"]},
                "offers": {"pct": c["offers"]["max_discount_no_approval_pct"]},
                "report": {"when": "closing"}}


# numbers Gemini may set, and their allowed range (anything else is ignored -> the config default is used)
PARAM_RANGE = {("clean_tables", "sla"): (1, 60), ("serve_calls", "sla"): (1, 60),
               ("stock_cover", "threshold"): (0.2, 7), ("supplier", "grace"): (5, 240), ("offers", "pct"): (1, 50)}

PLAN_PROMPT = """أنت وحدة التخطيط في وكيل يدير وردية مقهى. المدير كتب هدف بأي صيغة (عربي، لهجة، أو إنجليزي).
قسّم الهدف لخطوات، واختار كل خطوة فقط من قائمة القدرات تحت (المفتاح key ووصف ما يفعله الوكيل فعلاً):
{caps}

ارجع JSON فقط بهالشكل:
{{"steps": [{{"key": "<مفتاح من القائمة>", "params": {{...}}, "why_ar": "<أي جزء من الهدف طلب هالخطوة، جملة قصيرة>"}}],
  "not_covered_ar": ["<جزء من الهدف ما في قدرة تغطيه، بصراحة>"]}}

قواعد:
- رتّب الخطوات حسب أهميتها بالهدف. لا تضف خطوة ما إلها علاقة بالهدف.
- params فقط لهدول: clean_tables.sla و serve_calls.sla (دقائق)، stock_cover.threshold (أيام تغطية)،
  supplier.grace (دقائق)، offers.pct (نسبة خصم)، report.when ("hourly" أو "closing"). كل رقم لخطوته الصحيحة.
- إذا الهدف بذكر صنف معيّن (مثلاً الحليب) اربطه بـ stock_cover واذكر الصنف بـ why_ar.
- لا تخترع قدرات. اللي ما بتغطيه القائمة حطه بـ not_covered_ar."""


class GoalPlanner:
    """Gemini splits the goal into the agent's real objectives. Returns None when it can't (the caller falls back)."""

    def __init__(self, cfg, parser):
        self.cfg, self.parser = cfg, parser
        self.cache = {}
        self.last_error = ""

    @staticmethod
    def available():
        return bool(os.getenv("GEMINI_API_KEY")) and os.getenv("CAFE_GOAL_LLM", "1") != "0"

    @staticmethod
    def model():
        return os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")

    def _ask(self, goal):
        caps = "\n".join(f"- {k}: {TITLES[k].replace('{', '').replace('}', '')}" for k in TITLES)
        body = {"systemInstruction": {"parts": [{"text": PLAN_PROMPT.format(caps=caps)}]},
                "contents": [{"role": "user", "parts": [{"text": "هدف المدير: " + goal[:600]}]}],
                "generationConfig": {"temperature": 0.2, "maxOutputTokens": 900, "responseMimeType": "application/json"}}
        req = urllib.request.Request(
            f"https://generativelanguage.googleapis.com/v1beta/models/{self.model()}:generateContent",
            data=json.dumps(body).encode(), method="POST",
            headers={"Content-Type": "application/json", "x-goog-api-key": os.environ["GEMINI_API_KEY"]})
        with urllib.request.urlopen(req, timeout=float(os.getenv("CAFE_GOAL_LLM_TIMEOUT", "12"))) as r:
            out = json.loads(r.read().decode())
        text = "".join(p.get("text", "") for p in out["candidates"][0]["content"]["parts"])
        return json.loads(text[text.find("{"): text.rfind("}") + 1])

    def validate(self, raw):
        """Gemini's answer -> (objectives, not_covered). Unknown keys and out-of-range numbers are dropped."""
        base = self.parser.defaults()
        objs, seen = [], set()
        for s in (raw or {}).get("steps") or []:
            k = str(s.get("key") or "").strip()
            if k not in TITLES or k in seen:
                continue
            seen.add(k)
            p = dict(base.get(k, {}))
            for name, v in (s.get("params") or {}).items():
                if (k, name) in PARAM_RANGE:
                    try:
                        lo, hi = PARAM_RANGE[(k, name)]
                        v = float(v)
                        if lo <= v <= hi:
                            p[name] = int(v) if v.is_integer() else v
                    except (TypeError, ValueError):
                        pass
                elif k == "report" and name == "when" and v in ("hourly", "closing"):
                    p["when"] = v
            objs.append(Objective(k, self.parser.title(k, p), p, "🧠 Gemini: " + str(s.get("why_ar") or "")[:160]))
        miss = [str(x)[:160] for x in (raw or {}).get("not_covered_ar") or [] if str(x).strip()][:4]
        return objs, miss

    def plan(self, goal):
        """-> (objectives in the goal's order + the always-watched risks, not_covered) or None."""
        if not self.available():
            return None
        if goal in self.cache:
            return self.cache[goal]
        try:
            objs, miss = self.validate(self._ask(goal))
        except Exception as e:                       # network, quota, bad JSON: the keyword parser takes over
            self.last_error = str(e)[:160]
            return None
        if not objs:
            self.last_error = "Gemini returned no usable step"
            return None
        have = {o.key for o in objs}
        base = self.parser.defaults()
        for k in ALWAYS:                             # the agent never stops watching these risks
            if k not in have:
                p = base.get(k, {})
                objs.append(Objective(k, self.parser.title(k, p), p, "ضمن إدارة الوردية الكاملة"))
        self.last_error = ""
        self.cache[goal] = (objs, miss)
        return objs, miss


def sweet_price(s, extra):
    return s["prices"].get(extra.get("item_code"), 0) if extra else 0


class Planner:
    """Situation -> method -> actions. `s` is the snapshot built by the agent (beliefs)."""

    def __init__(self, cfg):
        self.cfg = cfg

    def plan(self, objectives, s):
        acts = []
        for o in objectives:
            fn = getattr(self, "_" + o.key, None)
            if fn:
                for a in fn(o, s) or []:
                    a.objective = o.key
                    acts.append(a)
        seen, out = set(), []
        for a in sorted(acts, key=lambda a: -a.priority):
            if a.key and a.key in seen:
                continue
            seen.add(a.key)
            out.append(a)
        return out

    # ---------- helpers ----------
    @staticmethod
    def _task(s, kind, table):
        return next((t for t in s["tasks"] if t["status"] == "sent" and t["type"] == kind and t["table"] == table), None)

    @staticmethod
    def _age(s, task):
        try:
            return s["clock_min"] - float(task.get("clock_min") or 0)
        except (TypeError, ValueError):
            return 0

    # ---------- methods ----------
    def _clean_tables(self, o, s):
        sla = float(o.params["sla"])
        for t in s["tables"]:
            if t["state"] != "Needs Cleaning":
                continue
            task = self._task(s, "clean_table", t["table"])
            if not task:
                yield Action("task_assign", {"type": "clean_table", "table": t["table"], "staff": "ANY",
                                             "note_ar": "الطاولة بدها تنظيف"},
                             f"{t['table']} صارت بدها تنظيف (من الكاميرا/المحاكاة) وما في موظف مكلّف", 5, key=f"clean:{t['table']}")
                yield Action("led_set", {"table": t["table"], "color": "yellow", "blink": False},
                             "لمبة صفرا = بانتظار التنظيف", 4.9, key=f"led:{t['table']}")
            elif self._age(s, task) >= sla and not task.get("escalated"):
                yield Action("escalate", {"task_id": task["id"], "table": t["table"],
                                          "text_ar": f"{t['table']} لسا متسخة بعد {sla:.0f} دقائق من تكليف {task['staff']}"},
                             f"تجاوز مهلة التنظيف ({sla:.0f} د)", 7, key=f"esc:{task['id']}")
                yield Action("led_set", {"table": t["table"], "color": "red", "blink": True},
                             "لمبة حمرا تومض = تأخر التنظيف", 6.9, key=f"led:{t['table']}")

    def _serve_calls(self, o, s):
        sla = float(o.params["sla"])
        for a in s["alerts"]:
            kind = {"call_staff": "answer_call", "bill_requested": "bring_bill"}.get(a["kind"])
            if not kind or not a["table"]:
                continue
            task = self._task(s, kind, a["table"])
            if not task:
                yield Action("task_assign", {"type": kind, "table": a["table"], "staff": "ANY",
                                             "note_ar": "الزبون نادى" if kind == "answer_call" else "الزبون طلب الحساب"},
                             f"{a['table']}: {'نداء' if kind == 'answer_call' else 'طلب حساب'} مفتوح", 6, key=f"{kind}:{a['table']}")
            elif self._age(s, task) >= sla and not task.get("escalated"):
                yield Action("escalate", {"task_id": task["id"], "table": a["table"],
                                          "text_ar": f"{a['table']} ينتظر ({task['type_ar']}) أكثر من {sla:.0f} دقائق"},
                             "تأخر الرد على الزبون", 6.5, key=f"esc:{task['id']}")

    def _safety(self, o, s):
        for t in s["tables"]:
            if t["state"] == "Spill Alert" and not self._task(s, "clean_spill", t["table"]):
                yield Action("task_assign", {"type": "clean_spill", "table": t["table"], "staff": "ANY",
                                             "note_ar": "انسكاب، خطر انزلاق"}, f"انسكاب على {t['table']}", 9, key=f"spill:{t['table']}")
                yield Action("led_set", {"table": t["table"], "color": "red", "blink": True}, "تحذير انسكاب", 8.9,
                             key=f"led:{t['table']}")
                yield Action("message_send", {"to": "staff", "text_ar": f"انسكاب على {t['table']}: انتبهوا للأرض"},
                             "تنبيه الموظفين القريبين", 8.8, key=f"msg-spill:{t['table']}")

    def _lost_items(self, o, s):
        for t in s["tables"]:
            if t["state"] == "Left Behind" and not self._task(s, "collect_item", t["table"]):
                yield Action("task_assign", {"type": "collect_item", "table": t["table"], "staff": "ANY",
                                             "note_ar": "نقل الغرض للأمانات"}, f"غرض منسي على {t['table']}", 5.5,
                             key=f"lost:{t['table']}")
                yield Action("led_set", {"table": t["table"], "color": "purple", "blink": True}, "غرض منسي", 5.4,
                             key=f"led:{t['table']}")
                yield Action("decision_log", {"title_ar": f"غرض منسي على {t['table']} للأمانات",
                                              "reason_ar": "الكاميرا رصدت غرض بعد مغادرة الزبون (بدون صور أشخاص)",
                                              "risk": "low", "table": t["table"]}, "توثيق بسجل الأمانات", 5.3,
                             key=f"log-lost:{t['table']}")

    def _accessibility(self, o, s):
        for ev in s["events"]:
            if "wheelchair" in str(ev).lower() or "كرسي متحرك" in str(ev):
                if not self._task(s, "assist_door", None):
                    yield Action("task_assign", {"type": "assist_door", "table": "NONE", "staff": "ANY",
                                                 "note_ar": "زبون على كرسي متحرك عند الباب"},
                                 "الكاميرا شافت كرسي متحرك عند الباب", 8, key="assist_door")
                return

    def _uniform(self, o, s):
        for ev in s["events"]:
            if ev.get("event") in ("uniform_violation", "staff_violation"):
                staff = (ev.get("staff_id") or "ANY")
                yield Action("task_assign", {"type": "warn_staff", "table": "NONE", "staff": staff,
                                             "note_ar": "تذكير لطيف بالزي"}, "مخالفة زي من الكاميرا", 4,
                             key=f"warn:{staff}")
                yield Action("decision_log", {"title_ar": f"تذكير زي للموظف {staff}", "reason_ar": "تذكير فقط، بدون عقوبة",
                                              "risk": "low", "table": "NONE"}, "توثيق", 3.9, key=f"log-warn:{staff}")
        if s.get("camera_violations") and not any(t["type"] == "warn_staff" for t in s["tasks"] if t["status"] == "sent"):
            yield Action("message_send", {"to": "manager", "text_ar": "الكاميرات شافت موظف بدون زي كامل (هيرنيت/قفازات)"},
                         "مخالفة زي متكررة بالكاميرات", 3.5, key="uniform-cam")

    def _stock_cover(self, o, s):
        if s.get("stock_plan") is not None:          # the real café: ingredient plan from pantry.py
            yield from self._stock_plan(s)
            return
        th = float(o.params["threshold"])
        need = [i for i in s["stock"] if i["coverage_days"] is not None and i["coverage_days"] < th
                and not i["on_order"] and i["item_code"] not in s["pending_po_items"]]
        if need:
            items = [{"item_code": i["item_code"], "qty": max(6, int(round(i["per_day"] * 3 - i["stock_qty"])))}
                     for i in need[:8]]
            names = "، ".join(i["name_en"] for i in need[:4])
            yield Action("order_purchase_draft", {"items": items, "reason_ar": f"التغطية أقل من {th} يوم: {names}"},
                         f"{len(need)} صنف تغطيته أقل من {th} يوم", 6, key="po:" + ",".join(sorted(x["item_code"] for x in items)))

    def _stock_plan(self, s):
        for p in s["stock_plan"]:
            if p["kind"] == "emergency":
                for code in p["affects"][:12]:
                    if code not in s["recommend_off"]:
                        yield Action("flag_recommend_set", {"item_code": code, "on": False,
                                                            "reason_ar": "مادة أساسية رح تخلص اليوم"},
                                     "ما نرشّح صنف رح يخلص (بدون حذفه)", 8.5, key=f"rec:{code}")
                yield Action("order_purchase_draft", {"proposal": p, "items": p["items"], "reason_ar": p["reason_ar"]},
                             "طوارئ: رح تخلص قبل الإغلاق وقبل أي توريد", 9, key=p["key"])
                yield Action("message_send", {"to": "staff", "text_ar": f"🚨 {p['reason_ar']}: خففوا استعمالها لحد ما يوصل المندوب"},
                             "تنبيه الكاونتر", 8.4, key="msg-" + p["key"])
            elif p["kind"] == "pause":
                for code in p["affects"][:6]:
                    if code not in s["recommend_off"]:
                        yield Action("flag_recommend_set", {"item_code": code, "on": False, "reason_ar": p["reason_ar"]},
                                     "مش مستاهلة مندوب طوارئ: نوقف الترشيح لحد التوريد", 5, key=f"rec:{code}")
                yield Action("message_send", {"to": "manager", "text_ar": f"⚠️ {p['reason_ar']}. " + " ".join(p["lines_ar"])},
                             "تنبيه المدير بنقص مادة", 5.2, key="msg-" + p["key"])
            else:
                yield Action("order_purchase_draft", {"proposal": p, "items": p["items"], "reason_ar": p["reason_ar"]},
                             f"توريد مجدول: {p['supplier_ar']}", 6, key=p["key"])

    def _kitchen(self, o, s):
        k = s.get("kitchen")
        if not k:
            return
        hour = int(s["clock_min"] // 60)
        for st, name, label in (("bar", "help_bar", "البار"), ("kitchen", "help_kitchen", "المطبخ")):
            x = k["stations"].get(st)
            if not x:
                continue
            if x["queue_min"] >= 10 and not x["helpers"]:
                yield Action("task_assign", {"type": name, "table": "NONE", "staff": "ANY",
                                             "note_ar": f"طابور {label} {x['queue_min']:.0f} دقيقة: ساعدهم 45 دقيقة"},
                             f"طابور {label} وصل {x['queue_min']:.0f} دقيقة ({k['open_orders']} طلب مفتوح)", 7.5,
                             key=f"help:{st}:{hour}")
                yield Action("message_send", {"to": "manager", "text_ar": f"ضغط على {label}: الطابور {x['queue_min']:.0f} دقيقة، "
                                                                         f"نقلت موظف صالة يساعد"}, "إبلاغ المدير بالضغط", 7.4,
                             key=f"msg-help:{st}:{hour}")
            if st == "bar" and x["queue_min"] >= 12:
                for code in s.get("slow_items", [])[:4]:
                    if code not in s["recommend_off"]:
                        yield Action("flag_recommend_set", {"item_code": code, "on": False, "reason_ar": "ضغط على البار: صنف تحضيره طويل"},
                                     "ما نرشّح أصناف بطيئة وقت الضغط", 6.5, key=f"rec:{code}")
        bar = k["stations"].get("bar", {})
        if bar.get("queue_min", 0) < 4:
            for code, r in s["recommend_off"].items():
                if (r.get("reason_ar") or "").startswith("ضغط"):
                    yield Action("flag_recommend_set", {"item_code": code, "on": True, "reason_ar": "خف الضغط"},
                                 "رجع البار طبيعي، نرجّع الترشيح", 3, key=f"rec-on:{code}")

    def _guest_experience(self, o, s):
        k = s.get("kitchen")
        if not k:
            return
        if k["walkouts"] > s.get("walkouts_seen", 0):
            cause = (f"الطابور كان {max(x['queue_min'] for x in k['stations'].values()):.0f} دقيقة"
                     if k["stations"] else "تأخير")
            yield Action("message_send", {"to": "manager", "text_ar": f"زبون مشي قبل ما يوصله طلبه ({cause}). "
                                                                     "الوكيل بيعطي أولوية للطلبات القديمة وبيطلب مساعدة للبار"},
                         "خسارة زبون = تحليل السبب وإبلاغ", 8, key=f"walkout:{k['walkouts']}")
            yield Action("decision_log", {"title_ar": "زبون غادر بسبب التأخير", "reason_ar": cause, "risk": "medium",
                                          "table": "NONE"}, "توثيق للتقرير", 7.9, key=f"log-walkout:{k['walkouts']}")
        if (k.get("avg_wait_min") or 0) > 16:
            hour = int(s["clock_min"] // 60)
            yield Action("message_send", {"to": "manager", "text_ar": f"متوسط انتظار الطلب {k['avg_wait_min']:.0f} دقيقة (الطبيعي 6-10)"},
                         "انتظار أطول من الطبيعي", 6, key=f"slow:{hour}")

    # ---------- quiet-time duties ----------
    # kind: (Arabic, every N sim minutes (None = on a trigger), minutes it takes (lo, hi), urgency weight)
    DUTIES = {
        "put_away_delivery": ("ترتيب التوريد بالمستودع (القديم قدّام)", None, (10, 18), 1.6),
        "prep_mise": ("تجهيز مسبق قبل الذروة: فواكه، سيروب، تعبئة حليب البار", None, (12, 20), 1.5),
        "restock_bar": ("تعبئة البار: أكواب، أغطية، حليب من الثلاجة الخلفية", 90, (5, 9), 1.3),
        "wipe_tables": ("تعقيم الطاولات الفاضية والكراسي", 75, (6, 10), 1.1),
        "check_restroom": ("فحص وتنظيف الحمّام", 90, (5, 8), 1.2),
        "take_out_trash": ("تفريغ سلال الزبالة", 120, (4, 7), 1.0),
        "mop_floor": ("مسح أرضية الصالة", 150, (10, 15), 1.0),
        "clean_machine": ("تنظيف آلة الإسبريسو والستيم (backflush)", 240, (8, 12), 0.9),
        "tidy_storage": ("ترتيب المستودع وفحص تواريخ الصلاحية", 300, (12, 20), 0.8),
        "stock_count": ("جرد سريع: حليب، بن، أكواب", None, (8, 12), 0.9),
    }

    # who does what: hall staff never go behind the bar or into the kitchen/storage for chores
    KITCHEN_DUTIES = {"put_away_delivery", "prep_mise", "restock_bar", "clean_machine", "tidy_storage", "stock_count"}

    def _duties(self, o, s):
        d, L = s.get("duty"), s.get("load")
        if not d or not L or not s.get("day_running"):
            return
        m = s["clock_min"]
        k = s.get("kitchen") or {"stations": {}}
        bar_q = max((x["queue_min"] for x in k["stations"].values()), default=0)
        alerts = len(s.get("alerts") or [])
        quiet = L["occupancy"] <= 0.45 and L["open_orders"] <= 2 and not L["waiting"] and alerts == 0 and bar_q < 3
        calm = L["occupancy"] <= 0.6 and L["open_orders"] <= 4 and not L["waiting"] and bar_q < 6
        idle = list(d["idle_staff"])
        idle_k = list(d.get("idle_kitchen") or [])
        if not calm or not (idle or idle_k):
            return
        if len(idle) <= 1 and not (quiet and L["occupancy"] <= 0.2):
            idle = []                                # always keep one person free on the floor
        fc_peaks = [(int(w["from"][:2]) * 60, int(w["to"][:2]) * 60) for w in (s.get("forecast") or {}).get("peaks", [])]
        busy_kinds = {w["what"][5:] for w in d["busy"].values() if w["what"].startswith("duty:")}
        cands = []
        for kind, (title, every, (lo, hi), weight) in self.DUTIES.items():
            if kind in busy_kinds:
                continue
            last = d["last"].get(kind, d["open_min"])
            why = None
            if kind == "put_away_delivery":
                if d["last_delivery_min"] is not None and d["last_delivery_min"] > d["last"].get(kind, -1):
                    why, score = "وصل توريد وما انرتب", 3.0
            elif kind == "prep_mise":
                nxt = next((a for a, b in fc_peaks if 30 <= a - m <= 90), None)
                if nxt and m - d["last"].get(kind, -999) > 150:
                    why, score = f"الذروة الجاية {nxt // 60:02d}:00: نجهز قبلها", 2.6
                elif m - d["open_min"] < 60 and kind not in d["last"]:
                    why, score = "تجهيز الافتتاح", 2.4
            elif kind == "stock_count":
                if m >= 20 * 60 and quiet and kind not in d["last"]:
                    why, score = "مسا وهادي: جرد سريع عشان طلبية بكرة تكون دقيقة", 1.8
            else:
                over = (m - last) / every
                if over >= 1:
                    why, score = f"آخر مرة قبل {int(m - last)} دقيقة (كل ~{every})", over
            if why and (quiet or score >= 1.5):
                cands.append((score * weight, kind, title, why, lo, hi))
        cands.sort(reverse=True)
        n_hall = min(2, len(idle) - 1 if len(idle) > 1 else len(idle))
        picks, used = [], set()
        for c in cands:
            pool = idle_k if c[1] in self.KITCHEN_DUTIES else idle[:n_hall]
            sid = next((x for x in pool if x not in used), None)
            if sid and len(picks) < 2:
                used.add(sid)
                picks.append((c, sid))
        for (score, kind, title, why, lo, hi), sid in picks:
            mins = round((lo + hi) / 2)
            yield Action("task_assign", {"type": kind, "table": "NONE", "staff": sid, "minutes": mins, "note_ar": title},
                         f"الصالة {'هادية' if quiet else 'خفيفة'} (إشغال {int(L['occupancy'] * 100)}%، طلبات مفتوحة {L['open_orders']}): "
                         f"{sid} فاضي ← {title} · {why}", 2.5 + min(score, 3) / 3, key=f"duty:{kind}:{int(m // 30)}")

    # ---------- wrong orders ----------
    def _seating_fit(self, o, s):
        """1-2 people at a 6+ seat table while a smaller one that fits is free: send a waiter to ask."""
        tables, parties = s.get("table_map") or {}, s.get("parties") or {}
        if not s.get("day_running"):
            return
        talking = s.get("seating_open") or set()
        asked = s.get("seating_asked") or set()
        held = set((s.get("host") or {}).get("held") or {})
        for tid, p in parties.items():
            t = tables.get(tid) or {}
            seats = t.get("seats") or 2
            guests = int((p.get("persona") or {}).get("guests") or t.get("guests") or 1)
            if seats < 6 or guests * 3 > seats or tid in talking or tid in asked:
                continue
            free = sorted((x for x in tables.values() if x["state"] == "Clean" and not x.get("guests")
                           and x["table_id"] not in parties and x["table_id"] not in held
                           and guests <= (x.get("seats") or 2) < seats), key=lambda x: x.get("seats") or 2)
            if not free:
                continue
            sug = free[0]
            yield Action("guest_dialog", {"table": tid, "guests": guests, "seats": seats, "suggest": sug["table_id"],
                                          "journey": bool(p.get("journey"))},
                         f"{'شخص واحد' if guests == 1 else str(guests) + ' أشخاص'} على {tid} ({seats} كراسي) و{sug['table_id']} "
                         f"({sug.get('seats') or 2} كراسي) فاضية: نادل يسأل إذا في حدا جاي ويقترح ينقلوا، "
                         f"عشان الطاولة الكبيرة تضل للمجموعات", 3.4, key=f"seat:{tid}:{int(p.get('seated') or 0)}")

    def _service_recovery(self, o, s):
        for inc in s.get("incidents") or []:
            price = s["prices"].get(inc["item_code"], 0)
            bill = inc["bill_jod"]
            score = (1 if inc["waited"] > 15 else 0) + (1 if inc["repeat"] else 0) + (1 if inc["kind"] == "wrong_milk" else 0)
            extra, txt = None, "إعادة التحضير بأولوية واعتذار"
            if score >= 2:
                pct = 20 if score == 2 else 30
                extra, txt = {"type": "bill_discount", "pct": pct}, f"إعادة تحضير + خصم {pct}% على الفاتورة"
            elif score == 1 or inc["kind"] in ("wrong_item", "cold"):
                sweet = s.get("comp_item")
                if sweet:
                    extra, txt = {"type": "free_item", "item_code": sweet["item_code"]}, f"إعادة تحضير + {sweet['name_ar']} ضيافة"
            value = (bill * extra["pct"] / 100) if extra and extra["type"] == "bill_discount" else \
                (sweet_price(s, extra) if extra else 0)
            reasons = [inc["kind_ar"], f"استنوا {inc['waited']:.0f} د"]
            if inc["repeat"]:
                reasons.append("تاني غلطة على نفس الطاولة")
            if inc["kind"] == "wrong_milk":
                reasons.append("ممكن تكون حساسية/نظام غذائي")
            yield Action("compensate", {"incident_id": inc["id"], "extra": extra, "value_jod": round(value, 2), "text_ar": txt,
                                        "reason_ar": "، ".join(reasons)},
                         f"{inc['table']}: {inc['kind_ar']} ({inc.get('item_ar') or ''}) ← {txt}", 8.2, key=f"inc:{inc['id']}")
        w = s.get("waste_today_jod") or 0
        if w >= 8:
            yield Action("message_send", {"to": "manager", "text_ar": f"الهدر اليوم وصل {w:.2f} د.أ (إعادات تحضير وطلبات غلط). "
                                                                     "الوكيل بيقترح مراجعة سريعة مع البار"},
                         "هدر أعلى من الطبيعي", 4, key=f"waste:{int(w // 8)}")

    # ---------- end-of-day bakery ----------
    def _bakery_clearance(self, o, s):
        m = s["clock_min"]
        if not s.get("day_running") or m < 18 * 60 or m > 22 * 60 + 30:
            return
        c = self.cfg["offers"]
        for b in s.get("bakery") or []:
            if not b["expires_tonight"] or b["surplus"] < 2:
                continue
            ratio = b["surplus"] / max(1, b["portions"])
            pct = 15 if ratio < 0.4 else 25 if ratio < 0.7 else 35
            if m < 20 * 60:
                pct = min(pct, 15)                     # early evening: a light push first
            pct = min(pct, float(c.get("clearance_max_pct", 35)))
            now = (s.get("clearance") or {}).get(b["item_code"])
            if now and now["pct"] >= pct:
                continue                               # already on offer at this level
            if b["item_code"] in s["recommend_off"]:
                yield Action("flag_recommend_set", {"item_code": b["item_code"], "on": True, "reason_ar": "زايد وبدنا نبيعه الليلة"},
                             "نرجّع ترشيح المخبوزات الزايدة", 3.4, key=f"rec-on-clear:{b['item_code']}")
            yield Action("offer_create", {"item_code": b["item_code"], "discount_pct": pct, "clearance": True,
                                          "reason_ar": f"{b['portions']:.0f} حبة على الرف، المتوقع يبيع {b['expected']:.0f} لحد الإغلاق، وبتخلص صلاحيتها الليلة"},
                         f"مخبوزات زايدة ({b['surplus']:.0f}): عرض آخر اليوم ضمن هامش الربح بدل ما نرميها", 3.5,
                         key=f"clear:{b['item_code']}:{int(m // 60)}")

    def _supplier(self, o, s):
        grace = float(o.params["grace"])
        for po in s["pos"]:
            if po["status"] == "delayed" and not po.get("handled"):
                yield Action("message_send", {"to": "manager", "text_ar": f"المورّد متأخر على {po['po_id']} ({po.get('eta') or '?'})"},
                             f"تأخر التوريد (المهلة {grace:.0f} د)", 6, key=f"late:{po['po_id']}")
                for code in po.get("codes", [])[:6]:
                    if code in s["low_codes"] and code not in s["recommend_off"]:
                        yield Action("flag_recommend_set", {"item_code": code, "on": False,
                                                            "reason_ar": f"ناقص وبانتظار {po['po_id']} المتأخرة"},
                                     "ما نرشّح صنف ممكن يخلص (بدون حذف)", 5.5, key=f"rec:{code}")
        for code in list(s["recommend_off"]):
            if (s["recommend_off"][code].get("reason_ar") or "").startswith("ضغط"):
                continue                                         # paused for the bar rush, not for stock
            if code not in s["low_codes"]:
                yield Action("flag_recommend_set", {"item_code": code, "on": True, "reason_ar": "وصل المخزون"},
                             "رجع المخزون، نرجّع الترشيح", 3, key=f"rec:{code}")

    def _offers(self, o, s):
        if s["offers_today"] >= 2 or s.get("clock_min", 0) % 120 > 5:
            return
        slow = [i for i in s["stock"] if i["coverage_days"] and i["coverage_days"] > 4 and i["item_code"] not in s["offers"]]
        if slow:
            i = max(slow, key=lambda x: x["coverage_days"])
            yield Action("offer_create", {"item_code": i["item_code"], "discount_pct": float(o.params["pct"]),
                                          "reason_ar": f"راكد: يكفي {i['coverage_days']} يوم"},
                         "صنف راكد، عرض ضمن حد الربح (الكبير بموافقة المدير)", 2, key=f"offer:{i['item_code']}")

    def _traffic(self, o, s):
        """Footfall: the agent's own averages per weekday x hour (needs a week of data)."""
        fc, date = s.get("forecast"), s.get("date")
        if not s.get("day_running") or not date:
            return
        if fc and s["trigger"] != "closing":
            pk = "، ".join(f"{w['from']}-{w['to']}" for w in fc["peaks"]) or "ما في ذروة واضحة"
            yield Action("message_send", {"to": "staff", "text_ar": f"📈 توقع اليوم ({fc['weekday_ar']}): حوالي {fc['expected_guests']:.0f} زبون، "
                                                                    f"الذروة {pk}. المقترح {fc['staff_hall_at_peak']} موظفين صالة وقت الذروة."},
                         f"من بيانات {s['footfall_days']} يوم: {fc['weekday_ar']} " + ("يوم ذروة" if fc["busy_day"] else "يوم عادي"),
                         3, key=f"forecast:{date}")
            for w in fc["peaks"]:
                h = int(w["from"][:2]) * 60
                if h - 30 <= s["clock_min"] < h:
                    yield Action("message_send", {"to": "staff", "text_ar": f"⏰ الذروة بتبدأ {w['from']}: جهّزوا الطاولات والبار وخلوا التنظيف سريع"},
                                 f"قبل الذروة بنص ساعة (المعدل {w['max_groups_per_hour']} مجموعة/ساعة)", 3.5, key=f"prepeak:{date}:{w['from']}")
        if s["trigger"] == "closing":
            if s.get("weekday") == 5 or s.get("weekly_due"):               # Saturday = end of the Jordanian week
                yield Action("report_write", {"period": "week", "notes_ar": s.get("notes_ar", "")},
                             "آخر الأسبوع: تقرير الزبائن الأسبوعي (أيام وساعات الذروة)", 0.9, key=f"weekly:{date}")

    # ---------- front of house ----------
    @staticmethod
    def _fits(t, guests, needs):
        return (t.get("seats") or 2) >= guests

    def _front_of_house(self, o, s):
        h = s.get("host")
        if not h:
            return
        clock, tables = s["clock_min"], s["table_map"]
        # 1) new booking requests: the agent picks the table or proposes another time
        for r in h["reservations"]:
            if r["status"] != "requested":
                continue
            fit = sorted((t for t in tables.values() if self._fits(t, r["guests"], r["needs"])
                          and not s["host_obj"].table_conflicts(t["table_id"], r["at_min"], r["id"])),
                         key=lambda t: (t.get("seats") or 2))
            if r["guests"] >= 7:
                yield Action("reservation_decide", {"id": r["id"], "decision": "approval", "table": fit[0]["table_id"] if fit else None,
                                                    "reason_ar": f"مجموعة كبيرة ({r['guests']}): بدها موافقة المدير"},
                             f"حجز {r['id']} كبير، القرار للمدير", 4, key=f"res:{r['id']}")
            elif fit:
                peak = any(int(w["from"][:2]) * 60 <= r["at_min"] < int(w["to"][:2]) * 60 for w in (s.get("forecast") or {}).get("peaks", []))
                yield Action("reservation_decide", {"id": r["id"], "decision": "confirm", "table": fit[0]["table_id"],
                                                    "reason_ar": f"أصغر طاولة مناسبة ({fit[0].get('seats')} كراسي)"
                                                                 + (" · وقت ذروة: الطاولة محجوزة 90 دقيقة بس" if peak else "")},
                             f"تأكيد {r['id']} على {fit[0]['table_id']}", 4, key=f"res:{r['id']}")
            else:
                alt = next((a for a in range(r["at_min"] + 30, r["at_min"] + 181, 30)
                            if any(self._fits(t, r["guests"], r["needs"]) and not s["host_obj"].table_conflicts(t["table_id"], a)
                                   for t in tables.values())), None)
                yield Action("reservation_decide", {"id": r["id"], "decision": "alternative" if alt else "decline", "alt_min": alt,
                                                    "reason_ar": "كل الطاولات المناسبة محجوزة بهالوقت"},
                             f"{r['id']}: ما في طاولة، {'اقتراح وقت بديل' if alt else 'اعتذار'}", 4, key=f"res:{r['id']}")
        # 2) hold the table 15 min before; move the booking if its table is still busy
        free_now = [t for t in tables.values() if t["state"] == "Clean" and not t.get("guests") and t["table_id"] not in s["parties"]]
        for r in h["reservations"]:
            if r["status"] == "confirmed" and r["at_min"] - 15 <= clock:
                t = tables.get(r["table"])
                busy = not t or t.get("guests") or t["state"] != "Clean" or r["table"] in s["parties"]
                alt = next((x for x in sorted(free_now, key=lambda x: x.get("seats") or 2)
                            if self._fits(x, r["guests"], r["needs"]) and x["table_id"] not in h["held"]), None) if busy else None
                yield Action("table_hold", {"id": r["id"], "table": alt["table_id"] if alt else r["table"], "moved": bool(alt)},
                             f"حجز {r['id']} الساعة {r['at']}: نمسك الطاولة قبلها بربع ساعة" + (" (نقلناه لطاولة فاضية)" if alt else ""),
                             4.5, key=f"hold:{r['id']}")
            elif r["status"] == "holding" and not r["arrived_min"] and clock > r["at_min"] + 15:
                yield Action("reservation_release", {"id": r["id"], "reason_ar": "ما وصلوا بعد ربع ساعة من الموعد"},
                             f"{r['id']} ما حضر: نرجّع الطاولة للزبائن", 4, key=f"noshow:{r['id']}")
        # 3) waiting list: first group that fits gets the first good table (not one held or booked within the hour)
        used = set()
        for w in sorted((w for w in h["waitlist"] if w["status"] == "waiting"), key=lambda w: w["joined_min"]):
            cands = sorted((t for t in free_now if t["table_id"] not in used and t["table_id"] not in h["held"]
                            and not s["host_obj"].booked_soon(t["table_id"], clock, 60) and self._fits(t, w["guests"], w["needs"])),
                           key=lambda t: t.get("seats") or 2)
            if cands:
                t = cands[0]
                used.add(t["table_id"])
                yield Action("seat_waiting", {"wait_id": w["id"], "table": t["table_id"]},
                             f"{w['pager']} ({w['guests']}) انتظروا {int(clock - w['joined_min'])} د: أول طاولة مناسبة {t['table_id']}",
                             6.5, key=f"seat:{w['id']}")

    # ---------- staff breaks ----------
    def _breaks(self, o, s):
        h = s.get("host")
        if not h:
            return
        clock, L = s["clock_min"], s["load"]
        for st in h["staff"]:
            rq = st.get("request")
            if st["status"] != "requested" or not rq or rq["next_check"] > clock:
                continue
            same = [x for x in h["staff"] if x["role"] == st["role"] and x["id"] != st["id"]]
            off = [x for x in same if x["status"] == "on_break"]
            worked = clock - (st["last_break_end"] if st["last_break_end"] is not None else st["since_min"])
            waited = clock - rq["at_min"]
            score = round(0.45 * L["occupancy"] + 0.25 * min(1, L["open_orders"] / 6) + 0.15 * min(1, L["open_tasks"] / 4)
                          + 0.15 * (1 if L["waiting"] else 0) + (0.2 if L["peak_soon"] else 0), 2)
            why = [f"إشغال {int(L['occupancy'] * 100)}%", f"طلبات مفتوحة {L['open_orders']}", f"مهام {L['open_tasks']}"]
            if L["waiting"]:
                why.append(f"منتظرين {L['waiting']}")
            if L["peak_soon"]:
                why.append("ذروة خلال 45 دقيقة")
            limit = {"hall": 0.65, "kitchen": 0.55, "cashier": 0.4}.get(st["role"], 0.5)
            blocker = None
            if off:
                blocker = f"{off[0]['label_ar']} بالبريك هلأ"
            elif st["role"] == "cashier" and not [x for x in h["staff"] if x["role"] == "hall" and x["status"] == "working"][1:]:
                blocker = "ما في موظف صالة يغطي الكاشير"
            elif st["role"] == "kitchen" and L["open_orders"] > 3:
                blocker = f"{L['open_orders']} طلبات بالمطبخ"
            must = worked >= 240 or waited >= 60 or rq["deferrals"] >= 3       # fairness: nobody waits forever
            if must and score < 0.9 and not off:
                yield Action("break_decide", {"staff_id": st["id"], "decision": "approve", "minutes": 30 if worked >= 240 else 15,
                                              "reason_ar": f"اشتغل {int(worked)} د وانتظر {int(waited)} د: حقه ياخذ بريك ({'، '.join(why)})"},
                             f"بريك {st['id']}: موافقة (عدالة)", 5, key=f"brk:{st['id']}:{rq['at_min']}:{rq['deferrals']}")
            elif blocker or score > limit:
                nxt = 10 if score < limit + 0.15 else 20
                yield Action("break_decide", {"staff_id": st["id"], "decision": "defer", "minutes": nxt,
                                              "reason_ar": f"مؤجل {nxt} د: " + (blocker or f"الضغط {score} أعلى من حد {limit}") + f" ({'، '.join(why)})"},
                             f"بريك {st['id']}: تأجيل", 5, key=f"brk:{st['id']}:{rq['at_min']}:{rq['deferrals']}")
            else:
                yield Action("break_decide", {"staff_id": st["id"], "decision": "approve", "minutes": 15,
                                              "reason_ar": f"الضغط {score} تحت حد {limit} ({'، '.join(why)})"},
                             f"بريك {st['id']}: موافقة", 5, key=f"brk:{st['id']}:{rq['at_min']}:{rq['deferrals']}")

    def _report(self, o, s):
        if s["trigger"] == "closing" or (o.params.get("when") == "hourly" and s["trigger"] == "routine review"):
            yield Action("report_write", {"period": "today" if s["trigger"] == "closing" else "shift",
                                          "notes_ar": s.get("notes_ar", "")}, "حسب الهدف: تقرير", 1, key="report")
