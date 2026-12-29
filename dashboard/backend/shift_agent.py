"""Shift-manager agent, built by the team (no external AI model): GOAL -> its own plan -> real tools -> manager.

    goal (manager by text or voice, or the default goal when a day starts)
      -> brain.GoalParser splits the goal into objectives (with the numbers it finds in the text)
      -> every cycle brain.Planner reads the café (tables from the cameras, staff calls, stock, suppliers, approvals)
         and picks actions with a reason and a priority
      -> the executor runs each action through a real tool: tasks to the 3D staff (Unity), table LEDs (Unity + Arduino),
         messages (dashboard manager inbox + optional email), stock coverage, purchase-order drafts, offers, report files, decision log
      -> reads each result: only a successful tool counts as done; a task that misses its deadline is escalated
      -> sensitive actions (purchase orders, big discounts) STOP at the manager: approve / edit / reject
Limits are enforced in code (data/agent_config.json), not by a prompt.
"""
import asyncio
import json
import os
import threading
import time
from collections import deque
from datetime import datetime, timedelta
from pathlib import Path

from .brain import GoalParser, GoalPlanner, Planner
from .footfall import weekly_markdown
from .report import build_report

DATA_DIR = Path(__file__).resolve().parents[1] / "data"
CONFIG_PATH = DATA_DIR / "agent_config.json"
REPORTS_DIR = DATA_DIR / "reports"
MODEL = "smart-cafe-brain v2 (goal planning: Gemini, fallback keywords · actions: rules + planner)"
MIN_GAP_S = float(os.getenv("CAFE_SHIFT_MIN_GAP_S", "1.5"))     # real seconds between two cycles (batching events)
CYCLE_S = float(os.getenv("CAFE_SHIFT_CYCLE_S", "3"))            # a cycle at least this often while the day runs
URGENT_NOW = {"guest_left", "table_dirty", "spill_detected", "call_staff", "bill_requested", "item_left_behind"}
REVIEW_EVERY_MIN = 60                                             # sim minutes between routine reviews

DEFAULT_CONFIG = {
    "vision": {"fps": 3, "vote_frames": 5, "occupied_min_seconds": 20, "min_confidence": 0.6},
    "tables": {"dirty_sla_minutes": 5, "session_end_after_empty_minutes": 7},
    "items": {"unattended_minutes": 5, "void_window_minutes": 3},
    "staff": {"break_threshold_minutes": 3, "absence_monitoring": False},
    "inventory": {"low_cover_threshold": 1.2, "supplier_grace_minutes": 60},
    "offers": {"min_margin_pct": 30, "max_discount_no_approval_pct": 10,
               "clearance_max_pct": 35, "clearance_min_margin_pct": 15},
    "recovery": {"max_auto_comp_jod": 2.5, "max_auto_bill_pct": 20},
}
DEFAULT_GOAL = ("شغّل وردية اليوم: خلّي كل طاولة متسخة تتنظف خلال المهلة، ورد على نداءات الزبائن وطلبات الحساب، "
                "خلّي تغطية المخزون فوق الحد، وجهّز تقرير نهاية اليوم.")

TASKS = {"clean_table": "تنظيف طاولة", "clean_spill": "تنظيف انسكاب", "answer_call": "الرد على نداء",
         "bring_bill": "إحضار الحساب", "collect_item": "نقل غرض منسي للأمانات", "assist_door": "مساعدة عند الباب",
         "warn_staff": "تذكير موظف بالزي", "deliver_order": "تسليم طلب",
         "help_bar": "مساعدة البار وقت الضغط", "help_kitchen": "مساعدة المطبخ وقت الضغط",
         "put_away_delivery": "ترتيب التوريد بالمستودع", "prep_mise": "تجهيز مسبق للبار والمطبخ",
         "restock_bar": "تعبئة البار", "wipe_tables": "تعقيم الطاولات الفاضية", "check_restroom": "فحص الحمّام",
         "take_out_trash": "تفريغ الزبالة", "mop_floor": "مسح الأرضية", "clean_machine": "تنظيف آلة القهوة",
         "tidy_storage": "ترتيب المستودع والصلاحيات", "stock_count": "جرد سريع"}
# duty -> (Unity agent_action, area): see agent_chores_contract.md
UNITY_DUTY = {"put_away_delivery": ("tidy_storage", None), "tidy_storage": ("tidy_storage", None),
              "stock_count": ("tidy_storage", None), "prep_mise": ("prep_station", None),
              "restock_bar": ("restock_bar", None), "wipe_tables": ("wipe_tables", None),
              "mop_floor": ("mop_floor", "hall"), "check_restroom": ("mop_floor", "entrance"),
              "take_out_trash": ("tidy_storage", None), "clean_machine": ("wipe_counter", None)}
DUTY_TASKS = {"put_away_delivery", "prep_mise", "restock_bar", "wipe_tables", "check_restroom", "take_out_trash",
              "mop_floor", "clean_machine", "tidy_storage", "stock_count"}
# the agent's tools: what each one does and where the action lands (outside the chat)
TOOL_INFO = {
    "goal_plan": ("تخطيط الهدف", "يبعث هدف المدير لـ Gemini فيقسّمه لخطوات من قدرات الوكيل", "Gemini API (Google) · بديل: الكلمات المفتاحية"),
    "task_assign": ("مهمة لموظف", "يكلّف موظف بمهمة (تنظيف، انسكاب، حساب، تسليم...)", "Unity: الموظف يتحرك فعلياً"),
    "escalate": ("تصعيد للمدير", "مهمة تجاوزت المهلة: يبلغ المدير", "صندوق المدير بالداشبورد (صوت + إشعار المتصفح)"),
    "led_set": ("لمبة الطاولة", "يغيّر لون لمبة الطاولة حسب حالتها", "Unity + Arduino (اختياري)"),
    "message_send": ("رسالة", "رسالة للموظفين أو المدير", "صندوق المدير + ساعات الموظفين (+ إيميل اختياري)"),
    "order_purchase_draft": ("مسودة طلبية", "يجهّز طلبية شراء للمورّد", "نظام المشتريات (بموافقة المدير)"),
    "offer_create": ("إنشاء عرض", "عرض على صنف راكد ضمن حد الربح", "القائمة (الخصم الكبير بموافقة)"),
    "flag_recommend_set": ("إيقاف/تشغيل ترشيح", "يوقف ترشيح صنف قرب يخلص (بدون حذف)", "صفحة طلب الزبون"),
    "reservation_decide": ("قرار حجز", "تأكيد / وقت بديل / اعتذار / للمدير", "نظام الحجوزات"),
    "table_hold": ("مسك طاولة", "يحجز الطاولة قبل الموعد بربع ساعة", "Unity + لمبة زرقا"),
    "reservation_release": ("إلغاء حجز", "ما حضروا: الطاولة ترجع للزبائن", "نظام الحجوزات + Unity"),
    "seat_waiting": ("رنّ بيجر", "أول طاولة مناسبة للمنتظرين", "بيجر الطاولة + Unity"),
    "break_decide": ("قرار بريك", "موافقة أو تأجيل حسب الضغط", "جدول الموظفين + Unity"),
    "guest_dialog": ("محادثة مع ضيف", "نادل يسأل الضيف (لحاله؟ في حدا جاي؟) ويقترح طاولة أنسب", "Unity: النادل يروح للطاولة + أزرار الحكم"),
    "compensate": ("معالجة طلب غلط", "إعادة تحضير بأولوية + تعويض (الكبير بموافقة)", "البار + Unity + سجل الهدر"),
    "report_write": ("كتابة تقرير", "تقرير يومي / أسبوعي بالأرقام", "ملف data/reports"),
    "decision_log": ("تسجيل قرار", "يسجّل القرار وسببه", "سجل القرارات"),
    "footfall_analyze": ("تحليل الزبائن", "أيام وساعات الذروة من عدّاد الباب", "تحليل البيانات"),
}
LED_COLORS = ["green", "orange", "yellow", "red", "cyan", "purple", "blue", "off"]
WAKE_EVENTS = {"table_state", "guest_left", "spill_detected", "item_left_behind", "call_staff", "bill_requested",
               "customer_entered", "door_event", "delivery_arrived", "uniform_violation", "staff_violation"}

def _now():
    return datetime.now().isoformat(timespec="seconds")


def load_config():
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    try:
        with open(CONFIG_PATH, encoding="utf-8") as f:
            for k, v in json.load(f).items():
                if isinstance(v, dict) and isinstance(cfg.get(k), dict):
                    cfg[k].update(v)
    except FileNotFoundError:
        CONFIG_PATH.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    except ValueError:
        pass
    return cfg


class ShiftAgent:
    def __init__(self, data, desk, procurement, decisions, inventory_view, has_credentials=None):
        self.data, self.desk, self.procurement, self.decisions = data, desk, procurement, decisions
        self.inventory_view = inventory_view
        self.cfg = load_config()
        self.parser, self.planner = GoalParser(self.cfg), Planner(self.cfg)
        self.goal_llm = GoalPlanner(self.cfg, self.parser)
        self.plan_source, self.not_covered = "keywords", []
        self.objectives = []
        self.done_keys = {}                 # action key -> sim minute it was done (no repeats)
        self.handled_pos = set()
        self.enabled = os.getenv("CAFE_SHIFT_AGENT", "1") != "0"
        self.day = None                     # set by app: DayEngine
        self.to_dash = self.to_unity = self.react = None
        self.vision_summary = lambda: {}
        self.loop = None
        self.goal, self.goal_by, self.goal_at = None, None, None
        self.plan = []
        self.inbox = deque(maxlen=60)
        self.runs = deque(maxlen=40)
        self.tasks = {}
        self.approvals = {}
        self.offers = {}
        self.recommend_off = {}
        self.risks = []
        self.reports = []
        self.healthy = True
        self.error = ""
        self.cost_usd = 0.0
        self.busy = False
        self.inbox_mgr = deque(maxlen=100)     # what the agent told the manager (dashboard inbox)
        self._wake = None
        self._task = None
        self._last_run = 0.0
        self._last_review = None
        self._seq = 0
        self._client = None
        REPORTS_DIR.mkdir(parents=True, exist_ok=True)
        self.reports = sorted((p.name for p in REPORTS_DIR.glob("*.md")), reverse=True)[:30]
        self._ff_cache = (None, None, None)     # footfall statistics per sim date
        self.tool_counts = {}                   # tool -> successful calls
        self.latencies = deque(maxlen=200)      # real seconds from an event to the agent's action
        self.events_seen = 0
        self.weekly_due = False                 # manager asked for the weekly customer report at closing

    # ---------------- status ----------------
    @property
    def active(self):
        """The agent runs the floor while it is enabled and its last cycle worked (else the fixed day rules take over)."""
        return self.enabled and self.healthy

    def state(self):
        return {"type": "shift_agent", "enabled": self.enabled, "active": self.active, "ready": True, "objectives": [o.__dict__ for o in self.objectives],
                "model": MODEL, "goal": self.goal, "goal_by": self.goal_by, "goal_at": self.goal_at, "plan": self.plan,
                "plan_source": self.plan_source, "not_covered": self.not_covered,
                "planner": {"llm": GoalPlanner.available(), "model": GoalPlanner.model() if GoalPlanner.available() else None,
                            "error": self.goal_llm.last_error or None},
                "busy": self.busy, "error": self.error, "cost_usd": round(self.cost_usd, 4),
                "metrics": self.metrics(), "tools": [{"name": k, "ar": v[0], "desc": v[1], "target": v[2],
                                                      "used": self.tool_counts.get(k, 0)} for k, v in TOOL_INFO.items()],
                "runs": list(self.runs)[:12], "tasks": sorted(self.tasks.values(), key=lambda t: t["id"], reverse=True)[:20],
                "approvals": sorted(self.approvals.values(), key=lambda a: a["created_at"], reverse=True)[:20],
                "offers": list(self.offers.values()), "recommend_off": self.recommend_off, "risks": self.risks,
                "reports": self.reports[:10], "config": self.cfg, "pending_events": len(self.inbox),
                "manager_inbox": list(self.inbox_mgr)[:15]}

    async def push(self):
        if self.to_dash:
            await self.to_dash(self.state())

    # ---------------- inputs ----------------
    def start(self):
        loop = asyncio.get_running_loop()
        if self.loop is not loop:          # first start, or the server's loop was replaced
            self.loop, self._task, self.busy = loop, None, False
        if self._task is None or self._task.done():
            self._wake = asyncio.Event()
            self._task = asyncio.ensure_future(self._main())

    def _kick(self):
        try:
            if self._wake and self.loop and not self.loop.is_closed():
                self.loop.call_soon_threadsafe(self._wake.set)
        except RuntimeError:
            pass

    def urgent(self, event, table=None):
        """Something the floor can't wait for (guests left a table, a spill): plan + dispatch right away."""
        self.inbox.append({"ts": _now(), "clock": self._clock(), "event": event, "table": table})
        if self._wake and self.active:
            self._kick()

    def wake(self, reason):
        self.inbox.append({"ts": _now(), "clock": self._clock(), "event": "wake", "note": reason})
        if self._wake:
            self._kick()

    def set_goal(self, goal, by="manager"):
        goal = (goal or "").strip()[:600] or DEFAULT_GOAL
        self.goal, self.goal_by, self.goal_at = goal, by, _now()
        cached = self.goal_llm.cache.get(goal)          # this goal was already planned by Gemini: reuse that plan
        if cached:
            self._use_plan(cached[0], "gemini", cached[1])
        else:                                           # instant plan now; refine_goal() asks Gemini right after
            self._use_plan(self.parser.parse(goal), "keywords", [])
        self.done_keys = {}
        self.healthy = True
        self.inbox.append({"ts": _now(), "clock": self._clock(), "event": "new_goal", "goal": goal, "by": by})
        if self.decisions:
            self.decisions.record("shift_agent", "goal", f"Goal from {by}: {goal[:120]}", [], "planning", "low")
        if self._wake:
            self._kick()

    def _use_plan(self, objectives, source, not_covered):
        self.objectives, self.plan_source, self.not_covered = objectives, source, list(not_covered or [])
        self.plan = [{"n": i + 1, "key": o.key, "step": o.title_ar, "why": o.why, "status": "todo"}
                     for i, o in enumerate(self.objectives)]
        self.plan += [{"n": len(self.plan) + i + 1, "key": "not_covered", "step": f"⚠️ مش ضمن قدرات الوكيل: {x}",
                       "why": "Gemini: جزء من الهدف ما في أداة بتغطيه، للمدير", "status": "manager"}
                      for i, x in enumerate(self.not_covered)]

    async def refine_goal(self):
        """Ask Gemini to split the current goal into steps (in a worker thread: the café never waits for the
        network). If it answers, its plan replaces the keyword plan; if not, the keyword plan stays."""
        goal = self.goal
        if not goal or self.plan_source == "gemini" or not GoalPlanner.available():
            return False
        try:
            res = await asyncio.to_thread(self.goal_llm.plan, goal)
        except Exception as e:
            self.goal_llm.last_error = str(e)[:160]
            res = None
        if goal != self.goal:                       # the manager wrote another goal meanwhile
            return False
        if not res:
            if self.decisions:
                self.decisions.record("shift_agent", "goal_plan", "Gemini unavailable: keyword plan kept",
                                      [{"tool": "gemini.generateContent", "ok": False, "note": self.goal_llm.last_error or ""}],
                                      "keyword plan kept", "low")
            return False
        self._use_plan(res[0], "gemini", res[1])
        self.tool_counts["goal_plan"] = self.tool_counts.get("goal_plan", 0) + 1
        focus = [o.key for o in res[0] if o.why.startswith("🧠")]
        if self.decisions:
            self.decisions.record("shift_agent", "goal_plan", f"Gemini split the goal into {len(focus)} steps: {', '.join(focus)}",
                                  [{"tool": "gemini.generateContent", "ok": True, "note": GoalPlanner.model()}],
                                  ("not covered: " + " · ".join(res[1])) if res[1] else "every part of the goal has a tool", "low")
        self.inbox.append({"ts": _now(), "clock": self._clock(), "event": "new_goal", "goal": goal, "by": "gemini plan"})
        if self._wake:
            self._kick()
        await self.push()
        return True

    def observe(self, reaction):
        """Every reaction on the panel passes here; important ones wake the agent."""
        ev = reaction.get("event")
        if ev not in WAKE_EVENTS or reaction.get("source") == "shift_agent":
            return
        self.inbox.append({"ts": reaction.get("ts"), "clock": self._clock(), "event": ev, "table": reaction.get("table"),
                           "title_ar": reaction.get("title_ar"), "lines": reaction.get("lines", [])[:3]})
        if self._wake and self.active:
            self._kick()

    def on_alert(self, alert):
        self.inbox.append({"ts": _now(), "clock": self._clock(), "event": alert.get("kind"), "table": alert.get("table_id"),
                           "alert_id": alert.get("alert_id"), "reason": alert.get("reason")})
        if self._wake and self.active and self.loop:
            self._kick()

    def on_day_started(self):
        self.done_keys = {}                      # the sim clock starts again at 07:00: yesterday's keys mean nothing
        for t in self.tasks.values():
            if t.get("status") == "sent":
                t["status"] = "expired"
        if not self.goal:
            self.set_goal(DEFAULT_GOAL, by="default (day start)")
            try:                                   # Gemini plans the default goal once (cached after that)
                asyncio.get_running_loop().create_task(self.refine_goal())
            except RuntimeError:
                pass
        else:
            self.wake("day started")
        self._last_review = self._clock_min()

    def on_minute(self, m):
        """Called by the day each sim minute: routine review once an hour, closing report at the end."""
        if self._last_review is None or m - self._last_review >= REVIEW_EVERY_MIN:
            self._last_review = m
            self.inbox.append({"ts": _now(), "clock": self._clock(), "event": "routine review"})
            self._kick()

    async def on_day_closing(self):
        self.inbox.append({"ts": _now(), "clock": self._clock(), "event": "closing",
                           "note": "Closing time: write the end-of-day report with report_write now."})
        if self.active and self.goal:
            await self._run_once("closing")
        if not any(r.get("trigger") == "closing" and r.get("report") for r in list(self.runs)[:1]):
            # the goal did not ask for one (or the agent is off): the end-of-day report is still written
            self._report_write({"period": "today", "notes_ar": self._notes()})
        await self.push()

    def record_task(self, action, table, by="routine"):
        """Tasks the floor routine sent (so the agent sees them and does not send them twice)."""
        if action not in TASKS:
            return
        for t in self.tasks.values():
            if t["status"] == "sent" and t["table"] == table and t["type"] == action:
                return
        self._seq += 1
        tid = f"TK-{self._seq:03d}"
        self.tasks[tid] = {"id": tid, "type": action, "type_ar": TASKS[action], "table": table, "staff": "ANY",
                           "note_ar": "", "status": "sent", "by": by, "clock": self._clock(),
                           "clock_min": self._clock_min(), "ts": _now()}

    def on_table_state(self, table, state):
        """A table changed state: tasks for it that this state answers are done (cleaned -> cleaning done)."""
        for t in self.tasks.values():
            if t["table"] == table and t["status"] == "sent":
                if (state in ("Clean", "Occupied") and t["type"] in ("clean_table", "clean_spill", "collect_item")) \
                        or (state == "Clean" and t["type"] in ("answer_call", "bring_bill", "deliver_order")):
                    t["status"], t["done_clock"], t["done_min"] = "done", self._clock(), self._clock_min()

    # ---------------- manager decisions (the human stop) ----------------
    def decide(self, approval_id, decision, note="", by="manager", items=None):
        a = self.approvals.get(approval_id)
        if not a:
            raise KeyError(approval_id)
        if a["status"] != "pending":
            raise ValueError(f"{approval_id} is already {a['status']}")
        if decision not in ("approve", "reject"):
            raise ValueError("decision must be approve or reject")
        if a["kind"] == "purchase_order":
            if decision == "approve":
                if items:
                    self.procurement.edit(a["po_id"], items, note=note, by=by)
                    a["edited"] = True
                self.procurement.approve(a["po_id"], note=note, by=by)
            else:
                self.procurement.reject(a["po_id"], note=note, by=by)
        elif a["kind"] == "compensation" and self.day:
            inc = self.day.incidents.get(a["incident_id"])
            if inc and decision == "approve":
                comp = 0.0
                ex = a["extra"]
                if ex.get("type") == "bill_discount":
                    comp = round(inc["bill_jod"] * float(ex.get("pct", 0)) / 100, 2)
                else:
                    comp = next((float(m.get("price_jod") or 0) for m in self.data.get_menu() if m["item_code"] == ex.get("item_code")), 0)
                self.day.stats["comp_count"] += 1
                self.day.stats["comp_jod"] = round(self.day.stats["comp_jod"] + comp, 2)
                inc["comp_jod"] = comp
        elif a["kind"] == "offer" and decision == "approve":
            self.offers[a["item_code"]] = {**a["offer"], "status": "active", "approved_by": by}
        elif a["kind"] == "reservation" and self.day:
            r = self.day.host.reservations.get(a["res_id"])
            if r and r["status"] == "awaiting_manager":
                if decision == "approve" and r.get("table"):
                    r.update(status="confirmed", decision_ar=f"وافق المدير: {note}".strip(": "))
                    self.day.host.stats["confirmed"] += 1
                else:
                    r.update(status="declined", decision_ar=f"رفض المدير: {note}".strip(": "))
                    self.day.host.stats["declined"] += 1
        a.update(status="approved" if decision == "approve" else "rejected", decided_at=_now(), decided_by=by, note=note)
        if self.decisions:
            self.decisions.record("manager", a["kind"], f"{decision} {a['title_ar']}", [], note or decision,
                                  "medium" if a["kind"] == "offer" else "high")
        self.inbox.append({"ts": _now(), "clock": self._clock(), "event": "manager_decision", "approval": approval_id,
                           "decision": decision, "note": note, "edited": bool(a.get("edited"))})
        if self._wake and self.loop:
            self._kick()
        return a

    def sync_approvals(self):
        """A purchase order decided on the inventory page closes the agent's approval card too."""
        for a in self.approvals.values():
            if a["kind"] == "purchase_order" and a["status"] == "pending":
                try:
                    po = self.procurement.get(a["po_id"])
                    st = po["status"]
                except Exception:
                    continue
                if st != "draft":
                    a.update(status="approved" if st != "rejected" else "rejected", decided_at=_now(),
                             decided_by=po.get("approved_by") or "manager (inventory page)")

    # ---------------- main loop ----------------
    async def _main(self):
        while True:
            running = bool(self.day and self.day.running)
            try:
                # at a fast sim speed the agent thinks more often, so it still reacts every ~12 café minutes
                fast = max(1.0, float(getattr(self.day, "speed", 2) or 2) / 2) if running else 1.0
                await asyncio.wait_for(self._wake.wait(), timeout=max(0.5, CYCLE_S / fast) if running else 30)
            except asyncio.TimeoutError:
                pass
            self._wake.clear()
            if not self.active or self.busy or not self.goal or not (self.inbox or running):
                continue
            gap = MIN_GAP_S / (fast if running else 1.0) - (time.time() - self._last_run)
            if any(e.get("event") in URGENT_NOW for e in list(self.inbox)):
                gap = min(gap, 0.2)                   # guests just left / a spill / a call: act now, don't batch
            if gap > 0:
                await asyncio.sleep(gap)              # batch the events of the next seconds into one run
            await self._run_once("events" if self.inbox else "cycle")

    def _clock(self):
        try:
            return self.day.status()["clock"] if self.day and self.day.running else datetime.now().strftime("%H:%M")
        except Exception:
            return None

    def _clock_min(self):
        return float(self.day.clock) if self.day and self.day.running else 0.0

    def snapshot(self):
        self.sync_approvals()
        tables = []
        open_alerts = {(a["kind"], a["table_id"]) for a in self.desk.list("open")}
        for t in self.data.get_tables():
            self.on_table_state(t["table_id"], t["state"])
        for t in self.tasks.values():
            if t["status"] == "sent" and t["type"] in ("answer_call", "bring_bill") and \
                    ("call_staff" if t["type"] == "answer_call" else "bill_requested", t["table"]) not in open_alerts:
                t["status"] = "done"
        for t in self.data.get_tables():
            mins = None
            try:
                mins = round((datetime.now() - datetime.fromisoformat(t["state_since"])).total_seconds() / 60, 1)
            except Exception:
                pass
            tables.append({"table": t["table_id"], "state": t["state"], "guests": t.get("guests", 0),
                           "real_min_in_state": mins, "accessible": t.get("accessibility", [])})
        inv = self.inventory_view()
        low = [{"item_code": i["item_code"], "name": i["name_en"], "coverage_days": i["coverage_days"],
                "stock": i["stock_qty"], "on_order": i["incoming_qty"]}
               for i in inv["items"] if i["coverage_days"] is not None
               and i["coverage_days"] < self.cfg["inventory"]["low_cover_threshold"]][:12]
        vs = self.vision_summary() or {}
        return {"clock": self._clock(), "day": self.day.status()["status"] if self.day else None,
                "mode": getattr(self.day, "mode", None), "speed_note": "1 real second = several café minutes",
                "goal": self.goal, "plan": self.plan, "tables": tables,
                "staff_alerts": [{"alert_id": a["alert_id"], "kind": a["kind"], "table": a["table_id"],
                                  "since": a["created_at"]} for a in self.desk.list("open")][:15],
                "low_stock": low,
                "purchase_orders": [{"po_id": p["po_id"], "status": p["status"], "eta": p.get("eta_label")}
                                    for p in self.procurement.list() if p["status"] in ("draft", "ordered", "delayed")][:8],
                "pending_approvals": [{"id": a["id"], "kind": a["kind"], "title": a["title_ar"]}
                                      for a in self.approvals.values() if a["status"] == "pending"],
                "open_tasks": [t for t in self.tasks.values() if t["status"] == "sent"][-12:],
                "cameras": {"tables_from_cameras": bool(vs.get("ready")),
                            "cameras_seen": len(vs.get("cameras") or {})},
                "config": self.cfg}

    async def _run_once(self, trigger):
        if self.busy:
            return
        self.busy = True
        events = list(self.inbox)
        self.inbox.clear()
        self.events_seen += len(events)
        t0 = time.time()
        self._last_run = time.time()
        try:
            run = await asyncio.get_running_loop().run_in_executor(None, self._think, trigger, events)
            run["think_ms"] = int((time.time() - t0) * 1000)
            self.healthy, self.error = True, ""
        except Exception as e:                         # the fixed day rules take over the floor until the next good cycle
            run = {"trigger": trigger, "error": str(e)[:300], "steps": [], "reply": ""}
            self.healthy, self.error = False, str(e)[:300]
        self.busy = False
        if not run["steps"] and not run.get("error") and trigger in ("cycle", "events"):
            if self.plan != run.get("plan_before"):
                await self.push()
            return                                     # quiet cycle: nothing needed doing
        run.update(id=f"run-{len(self.runs) + 1}", ts=_now(), clock=self._clock(), events=len(events),
                   event_names=list(dict.fromkeys(str(e.get("event")) for e in events))[:8])
        now = datetime.now()
        for e in events:
            try:
                self.latencies.append((now - datetime.fromisoformat(str(e.get("ts"))[:19])).total_seconds())
            except Exception:
                pass
        run.pop("plan_before", None)
        self.runs.appendleft(run)
        await self.push()
        if self.react and run["steps"]:
            await self.react(getattr(self.day, "cmd_id", None), "shift_agent", None, "🧠 وكيل الوردية",
                             [run["reply"]] + [f"{'✓' if s['ok'] else '❌'} {s['tool']}: {s['why']}" for s in run["steps"]][:6],
                             "info", "shift_agent", ("tables", "audit"))

    def beliefs(self, trigger, events):
        """What the agent knows now (from the data, the cameras and the events)."""
        snap = self.snapshot()
        inv = self.inventory_view()["items"]
        th = self.cfg["inventory"]["low_cover_threshold"]
        pend_po = {c for a in self.approvals.values() if a["status"] == "pending" and a["kind"] == "purchase_order"
                   for c in a.get("codes", [])}
        pos = []
        for p in self.procurement.list():
            if p["status"] in ("draft", "ordered", "delayed"):
                pos.append({"po_id": p["po_id"], "status": p["status"], "eta": p.get("eta_label"),
                            "codes": [i["item_code"] for i in p["items"]], "handled": p["po_id"] in self.handled_pos})
        vs = self.vision_summary() or {}
        pantry = getattr(self, "pantry", None)
        stock_plan, short = None, None
        if pantry:
            try:
                stock_plan = pantry.plan(self.procurement)
                short = set(pantry.short_items(self.procurement))
            except Exception:
                stock_plan, short = [], set()
        kitchen = self.day.kitchen_load() if self.day and self.day.running and hasattr(self.day, "kitchen_load") else None
        slow = [m["item_code"] for m in self.data.get_menu()
                if m.get("category_en") in ("Blended & Frappe", "Juices & Smoothies") and int(m.get("prep_max") or 0) >= 4]
        self.risks = self._risk_radar(snap, kitchen, pantry)
        d = self.day if self.day and self.day.running else None
        menu = self.data.get_menu()
        prices = {m["item_code"]: float(m.get("price_jod") or 0) for m in menu}
        sweets = sorted((m for m in menu if m.get("category_en") in ("Pastries & Sweets",) and (m.get("stock_qty") or 0) >= 2),
                        key=lambda m: float(m.get("cost_jod") or 0))
        extra = {"duty": d.duty_state() if d and hasattr(d, "duty_state") else None,
                 "incidents": [i for i in d.open_incidents() if not any(
                     a["kind"] == "compensation" and a.get("incident_id") == i["id"] for a in self.approvals.values())] if d else [],
                 "prices": prices, "comp_item": ({"item_code": sweets[0]["item_code"],
                                                  "name_ar": sweets[0].get("name_ar") or sweets[0]["name_en"]} if sweets else None),
                 "clearance": dict(getattr(d, "clearance", {}) or {}) if d else {},
                 "bakery": [], "waste_today_jod": 0}
        if pantry:
            try:
                extra["bakery"] = pantry.bakery_leftover()
                today = pantry.clock()[0].isoformat()
                extra["waste_today_jod"] = round(sum(w["cost_jod"] for w in pantry.waste if w["date"] == today), 2)
            except Exception:
                pass
        return {**extra, "trigger": trigger, "events": events, "clock_min": self._clock_min(),
                "stock_plan": stock_plan, "kitchen": kitchen, "slow_items": slow, "risks": self.risks,
                "tables": snap["tables"], "alerts": snap["staff_alerts"],
                "tasks": list(self.tasks.values()),
                "stock": [{"item_code": i["item_code"], "name_en": i["name_en"], "coverage_days": i["coverage_days"],
                           "per_day": i["per_day"], "stock_qty": i["stock_qty"], "on_order": i["incoming_qty"]} for i in inv],
                "low_codes": short if short is not None else
                {i["item_code"] for i in inv if i["coverage_days"] is not None and i["coverage_days"] < th},
                "pending_po_items": pend_po, "pos": pos, "recommend_off": dict(self.recommend_off),
                "offers": dict(self.offers), "offers_today": len(self.offers),
                "camera_violations": sum(c.get("violations", 0) for c in (vs.get("cameras") or {}).values()),
                **self._footfall_beliefs(), **self._host_beliefs(snap),
                "notes_ar": self._notes()}

    def _risk_radar(self, snap, kitchen, pantry):
        """What a shift manager keeps an eye on, sensed by the agent itself every cycle (no one asks it)."""
        out = []

        def add(area, level, text, act):
            out.append({"area": area, "level": level, "text": text, "action": act})
        if pantry:
            try:
                v = pantry.view(self.procurement)
                bad = [r for r in v["items"] if r["status"] in ("OUT", "CRITICAL")]
                low = [r for r in v["items"] if r["status"] == "LOW"]
                if bad:
                    add("📦 المخزون", "bad", "، ".join(f"{r['name_ar']} {r['status_ar']}" for r in bad[:3]),
                        "طوارئ أو شراء سريع بموافقتك، ووقف ترشيح الأصناف المتأثرة")
                elif low:
                    add("📦 المخزون", "warn", "، ".join(r["name_ar"] for r in low[:3]) + " منخفض",
                        "بنضيفه لطلبية المورد الجاية")
                else:
                    add("📦 المخزون", "ok", "كل المواد بتكفي لحد التوريد الجاي", "مراقبة")
            except Exception:
                pass
        if kitchen:
            q = max(x["queue_min"] for x in kitchen["stations"].values())
            lvl = "bad" if q >= 12 else "warn" if q >= 7 else "ok"
            add("☕ البار والمطبخ", lvl, f"الطابور {q:.0f} دقيقة · {kitchen['open_orders']} طلب مفتوح · "
                                       f"متوسط الانتظار {kitchen['avg_wait_min'] or '-'} د",
                "نقل موظف يساعد ووقف ترشيح الأصناف البطيئة" if lvl != "ok" else "مراقبة")
            if kitchen["walkouts"] or kitchen["chased"]:
                add("🙂 رضا الزبائن", "bad" if kitchen["walkouts"] else "warn",
                    f"{kitchen['chased']} زبون سأل عن طلبه · {kitchen['walkouts']} مشى قبل ما يوصله",
                    "أولوية للطلبات القديمة وإبلاغ المدير")
        dirty = [t for t in snap["tables"] if t["state"] in ("Needs Cleaning", "Spill Alert")]
        add("🧹 الطاولات", "bad" if any(t["state"] == "Spill Alert" for t in dirty) else "warn" if len(dirty) >= 3 else "ok",
            f"{len(dirty)} طاولة بدها تنظيف" if dirty else "كلها نظيفة", "موظف لكل طاولة حسب الأقرب" if dirty else "مراقبة")
        free = sum(1 for t in snap["tables"] if t["state"] == "Clean" and not t["guests"])
        waiting = len(self.day.host.waiting()) if self.day and getattr(self.day, "host", None) else 0
        add("🪑 الصالة", "warn" if waiting or free <= 1 else "ok", f"{free} طاولة فاضية · {waiting} مجموعة بتستنى",
            "بيجر للمنتظرين أول ما تفضى طاولة" if waiting else "مراقبة")
        if self.day and self.day.running and hasattr(self.day, "incidents"):
            st = self.day.stats
            opn = len(self.day.open_incidents())
            if st["wrong_orders"] or st["remakes"]:
                add("↩️ الأخطاء والهدر", "bad" if opn else "warn" if st["waste_jod"] > 5 else "ok",
                    f"{st['wrong_orders']} طلب غلط · {st['remakes']} إعادة تحضير · هدر {st['waste_jod']:.2f} د.أ · تعويض {st['comp_jod']:.2f} د.أ",
                    "إعادة تحضير بأولوية وتعويض مناسب" if opn else "مراقبة")
            busy = self.day.duty_state()["busy"]
            duty = [f"{sid}: {TASKS.get(w['what'][5:], w['what'])}" for sid, w in busy.items() if w["what"].startswith("duty:")]
            if duty:
                add("🧽 مهام الموظفين", "ok", " · ".join(duty[:3]), "وقت هدوء: مهام فعلية بدل اللف بالصالة")
        late = [p for p in self.procurement.list() if p["status"] == "delayed"]
        if late:
            add("🚚 الموردين", "warn", "، ".join(f"{p['po_id']} متأخرة" for p in late[:2]), "إبلاغ المدير ووقف ترشيح الناقص")
        pend = [a for a in self.approvals.values() if a["status"] == "pending"]
        if pend:
            add("✋ بانتظارك", "warn", f"{len(pend)} قرار بانتظار موافقتك", "ما بينفّذ قبل موافقتك")
        order = {"bad": 0, "warn": 1, "ok": 2}
        return sorted(out, key=lambda r: order[r["level"]])

    def metrics(self):
        """How well the agent is doing its job (shown to the judges)."""
        tasks = list(self.tasks.values())
        mine = [t for t in tasks if t.get("by") == "agent"]
        done = [t for t in mine if t["status"] == "done" and t.get("done_min") is not None and t.get("clock_min") is not None]
        mins = [max(0.0, t["done_min"] - t["clock_min"]) for t in done]
        sla = float(self.cfg["tables"]["dirty_sla_minutes"])
        lat = list(self.latencies)
        h = getattr(self.day, "host", None)
        appr = list(self.approvals.values())
        return {
            "runs": len(self.runs), "events_seen": self.events_seen, "actions": sum(self.tool_counts.values()),
            "tools_used": sum(1 for v in self.tool_counts.values() if v), "tasks_sent": len(mine), "tasks_done": len(done),
            "avg_task_min": round(sum(mins) / len(mins), 1) if mins else None,
            "within_sla_pct": round(100 * sum(m <= sla for m in mins) / len(mins)) if mins else None,
            "escalations": sum(1 for t in mine if t.get("escalated")),
            "avg_response_s": round(sum(lat) / len(lat), 1) if lat else None,
            "approvals": {s: sum(a["status"] == s for a in appr) for s in ("pending", "approved", "rejected")},
            "reports": len(self.reports),
            "breaks": {"approved": h.stats["breaks_approved"], "deferred": h.stats["breaks_deferred"]} if h else None,
            "bookings": {"confirmed": h.stats["confirmed"], "declined": h.stats["declined"], "no_show": h.stats["no_show"]} if h else None,
            "waitlist": {"seated": h.stats["seated_from_wait"], "gave_up": h.stats["gave_up"],
                         "avg_wait_min": round(sum(h.stats["wait_minutes"]) / len(h.stats["wait_minutes"]), 1) if h.stats["wait_minutes"] else None} if h else None,
        }

    def _footfall_analysis(self):
        """The agent's statistics on past days (today excluded), cached per sim date."""
        d = self.day
        if not d or not getattr(d, "footfall", None):
            return None, None
        if self._ff_cache[0] != d.today.isoformat():
            a = d.footfall.analyze(until=d.today - timedelta(days=1))
            fc = d.footfall.forecast(d.today, a) if a.get("ready") else None
            self._ff_cache = (d.today.isoformat(), a, fc)
        return self._ff_cache[1], self._ff_cache[2]

    def _footfall_beliefs(self):
        a, fc = self._footfall_analysis()
        d = self.day
        if a is None:
            return {}
        return {"date": d.today.isoformat(), "weekday": d.today.weekday(), "day_running": d.running,
                "forecast": fc, "footfall_days": a.get("days", 0), "weekly_due": self.weekly_due}

    def _host_beliefs(self, snap):
        d = self.day
        if not d or not getattr(d, "host", None):
            return {}
        clock = self._clock_min() if d.running else d.clock
        tables = {t["table_id"]: t for t in self.data.get_tables()}
        busy = sum(1 for t in tables.values() if t.get("guests") or t["table_id"] in d.parties)
        open_orders = sum(1 for o in self.data.get_orders() if o["status"] == "approved"
                          and o.get("prep_status") in ("new", "preparing", "almost_ready", "ready"))
        open_tasks = sum(1 for t in self.tasks.values() if t["status"] == "sent" and t["type"] not in DUTY_TASKS) \
            + len(snap.get("staff_alerts") or [])        # quiet-time chores are not pressure
        _, fc = self._footfall_analysis()
        peak_soon = any(0 <= int(w["from"][:2]) * 60 - clock <= 45 or int(w["from"][:2]) * 60 <= clock < int(w["to"][:2]) * 60
                        for w in (fc or {}).get("peaks", []))
        st = d.host.state(clock)
        sd = getattr(self, "seating", None)
        return {"host": st, "host_obj": d.host, "table_map": tables, "parties": dict(d.parties),
                "seating_open": sd.open_tables() if sd else set(),
                "seating_asked": {c["table"] for c in sd.convs.values()} | {c.get("moved_to") for c in sd.convs.values()} if sd else set(),
                "load": {"occupancy": round(busy / max(1, len(tables)), 2), "open_orders": open_orders, "open_tasks": open_tasks,
                         "waiting": len(d.host.waiting()), "peak_soon": peak_soon}}

    # ---------- front-of-house tools ----------
    def _reservation_decide(self, a):
        r = self.day.host.reservations[a["id"]]
        dec = a["decision"]
        if dec == "confirm":
            r.update(status="confirmed", table=a["table"], decision_ar=a.get("reason_ar"))
            self.day.host.stats["confirmed"] += 1
            text = f"✅ تأكيد الحجز {r['id']}: {r['guests']} أشخاص الساعة {r['at']} على {a['table']}"
        elif dec == "approval":
            r.update(status="awaiting_manager", table=a.get("table"), decision_ar=a.get("reason_ar"))
            self.approvals[f"AP-{r['id']}"] = {"id": f"AP-{r['id']}", "kind": "reservation", "status": "pending", "res_id": r["id"],
                                              "title_ar": f"حجز كبير {r['id']}: {r['guests']} أشخاص الساعة {r['at']}",
                                              "reason_ar": a.get("reason_ar"), "details": [f"الطاولة المقترحة {a.get('table') or '-'}"],
                                              "created_at": _now()}
            text = f"✋ الحجز {r['id']} ({r['guests']} أشخاص) بانتظار موافقة المدير"
        elif dec == "alternative":
            alt = int(a["alt_min"])
            r.update(status="alternative", decision_ar=a.get("reason_ar"), alt=f"{alt // 60:02d}:{alt % 60:02d}")
            text = f"🔁 {r['id']}: الساعة {r['at']} فل، اقترحنا {r['alt']}"
            self.day.host.stats["declined"] += 1
        else:
            r.update(status="declined", decision_ar=a.get("reason_ar"))
            self.day.host.stats["declined"] += 1
            text = f"❌ {r['id']}: اعتذرنا، ما في طاولة"
        self._notice(text, "host")
        return {"ok": True, "status": r["status"], "table": r.get("table")}

    def _table_hold(self, a):
        r = self.day.host.reservations[a["id"]]
        old = r["table"]
        r.update(status="holding", table=a["table"])
        self._async(self.to_unity({"type": "agent_action", "action": "hold_table", "table": a["table"], "res_id": r["id"],
                                   "command_id": self.day.cmd_id})) if self.to_unity else None
        self._led_set({"table": a["table"], "color": "blue", "blink": False})
        self._notice(f"🔖 {a['table']} محجوزة لـ {r['id']} ({r['guests']} أشخاص) الساعة {r['at']}"
                     + (f" · نقلناها من {old} لأنها مشغولة" if a.get("moved") and old != a["table"] else ""), "host")
        return {"ok": True, "table": a["table"]}

    def _reservation_release(self, a):
        r = self.day.host.reservations[a["id"]]
        r.update(status="no_show", decision_ar=a.get("reason_ar"))
        self.day.host.stats["no_show"] += 1
        if self.to_unity:
            self._async(self.to_unity({"type": "agent_action", "action": "release_table", "table": r["table"],
                                       "command_id": self.day.cmd_id}))
        self._led_set({"table": r["table"], "color": "green", "blink": False})
        self._notice(f"⌛ {r['id']} ما حضر: رجّعنا {r['table']} للزبائن", "host")
        return {"ok": True}

    def _seat_waiting(self, a):
        h = self.day.host
        w = h.waitlist[a["wait_id"]]
        if w["status"] != "waiting":
            return {"ok": False, "error": "not waiting"}
        w.update(status="called", table=a["table"], buzzed_at=self._clock())
        self._notice(f"📟 رنّ بيجر {w['pager']}: طاولتكم {a['table']} جاهزة ({w['guests']} أشخاص)", "host")
        if self.day.mode == "demo":
            persona = w.get("persona") or {"id": "walk_in", "guests": w["guests"], "needs": w["needs"], "allergies": []}
            self.day.seat_party(a["table"], {**persona, "guests": w["guests"]})
        elif self.to_unity:
            self._async(self.to_unity({"type": "agent_action", "action": "seat_waiting", "table": a["table"], "pager": w["pager"],
                                       "group_id": w.get("group_id") or "", "command_id": self.day.cmd_id}))
        return {"ok": True, "pager": w["pager"], "table": a["table"]}

    def _break_decide(self, a):
        h, sid, clock = self.day.host, a["staff_id"], self._clock_min()
        st = h.staff[sid]
        if st["status"] != "requested":
            return {"ok": False, "error": "no open request"}
        if a["decision"] == "approve":
            mins = int(a.get("minutes") or 15)
            h.start_break(sid, clock, mins, a.get("reason_ar", ""))
            if self.to_unity:
                self._async(self.to_unity({"type": "agent_action", "action": "break_start", "staff_id": sid, "minutes": mins,
                                           "command_id": self.day.cmd_id}))
            self.day.later(mins, self._break_over, sid)
            self._notice(f"☕ {st['label_ar']} ({sid}): بريك {mins} دقيقة ✅ · {a.get('reason_ar', '')}", "staff")
        else:
            h.defer_break(sid, clock, clock + int(a.get("minutes") or 10), a.get("reason_ar", ""))
            if self.to_unity:
                self._async(self.to_unity({"type": "agent_action", "action": "break_deferred", "staff_id": sid,
                                           "command_id": self.day.cmd_id}))
            self._notice(f"⏳ {st['label_ar']} ({sid}): البريك {a.get('reason_ar', '')}", "staff")
        return {"ok": True, "status": h.staff[sid]["status"]}

    async def _break_over(self, sid):
        st = self.day.host.end_break(sid, self.day.clock)
        if st:
            if self.to_unity:
                await self.to_unity({"type": "agent_action", "action": "break_end", "staff_id": sid, "command_id": self.day.cmd_id})
            if self.react:
                await self.react(self.day.cmd_id, "break_end", None, f"↩️ {st['label_ar']} ({sid}) رجع من البريك", [], "ok",
                                 "shift_agent", ("all",))
            await self.push()

    def _notice(self, text, kind="info"):
        if self.react:
            self._async(self.react(self.day.cmd_id if self.day else None, "host_" + kind, None, text, [], "info",
                                   "shift_agent", ("all",)))

    def _footfall_analyze(self, a):
        """Tool: peaks and quiet times per weekday from the door-camera log."""
        d = self.day
        an = d.footfall.analyze(until=d.today)
        return {"ok": bool(an.get("days")), "days": an.get("days"), "peak_days": an.get("peak_days"),
                "top_hours": an.get("top_hours"), "quiet_days": an.get("quiet_days")}

    def _think(self, trigger, events):
        before = [dict(p) for p in self.plan]
        if not self.objectives:
            self.objectives = self.parser.parse(self.goal or DEFAULT_GOAL)
        b = self.beliefs(trigger, events)
        actions = self.planner.plan(self.objectives, b)
        steps, touched = [], set()
        for act in actions:
            if act.key and act.key in self.done_keys and act.tool != "flag_recommend_set":
                # a floor job that is still open 8 sim minutes later (and no task is pending) is sent again
                if not (act.key.split(":")[0] in ("clean", "spill", "lost", "led") and b["clock_min"] - self.done_keys[act.key] >= 8):
                    continue
            try:
                out = self.tool(act.tool, dict(act.args))
                ok = not (isinstance(out, dict) and out.get("ok") is False)
            except Exception as e:
                out, ok = f"Error: {e}", False
            steps.append({"tool": act.tool, "ok": ok, "why": act.why, "objective": act.objective, "input": act.args,
                          "output": out if isinstance(out, str) else json.dumps(out, ensure_ascii=False, default=str)[:300]})
            touched.add(act.objective)
            if ok:
                self.tool_counts[act.tool] = self.tool_counts.get(act.tool, 0) + 1
            if ok and act.key:
                self.done_keys[act.key] = b["clock_min"]
            if ok and act.tool in ("task_assign", "order_purchase_draft", "offer_create", "escalate") and self.decisions:
                self.decisions.record("shift_agent", act.tool, act.why, [{"tool": act.tool, "ok": True,
                                                                          "note": json.dumps(act.args, ensure_ascii=False)[:150]}],
                                      out if isinstance(out, str) else json.dumps(out, ensure_ascii=False, default=str)[:200],
                                      "high" if act.tool == "order_purchase_draft" else "medium" if act.tool in ("escalate", "offer_create") else "low",
                                      table_id=self._table((act.args or {}).get("table")), clock=self._clock(), model=MODEL)
        # forget keys of problems that are gone, so a new problem on the same table is handled again
        live = {f"{k}:{t['table']}" for t in b["tables"] for k in ("clean", "spill", "lost", "led")}
        for k in list(self.done_keys):
            if k.split(":")[0] in ("clean", "spill", "lost", "led", "log-lost", "msg-spill") and k not in live | {
                    f"log-lost:{t['table']}" for t in b["tables"] if t["state"] == "Left Behind"} | {
                    f"msg-spill:{t['table']}" for t in b["tables"] if t["state"] == "Spill Alert"}:
                self.done_keys.pop(k, None)
            elif k in ("assist_door", "uniform-cam") or k.startswith("warn"):
                if b["clock_min"] - self.done_keys[k] > 30:
                    self.done_keys.pop(k, None)
        self._update_plan(touched, b)
        n_ok = sum(s["ok"] for s in steps)
        reply = (f"نفّذت {n_ok} إجراء" + (f" وفشل {len(steps) - n_ok}" if n_ok < len(steps) else "") + ": " +
                 "، ".join(dict.fromkeys(s["why"] for s in steps))[:300]) if steps else ""
        waiting = [a for a in self.approvals.values() if a["status"] == "pending"]
        if waiting:
            reply += f" · بانتظار موافقتك: {len(waiting)}"
        return {"trigger": trigger, "steps": steps, "reply": reply, "model": MODEL, "cost_usd": 0,
                "report": self._run_report if any(s["tool"] == "report_write" and s["ok"] for s in steps) else None,
                "plan_before": before}

    def _update_plan(self, touched, b):
        pend = {a["kind"] for a in self.approvals.values() if a["status"] == "pending"}
        open_by = {}
        for t in self.tasks.values():
            if t["status"] == "sent":
                open_by[t["type"]] = open_by.get(t["type"], 0) + 1
        objective_tasks = {"clean_tables": ["clean_table"], "serve_calls": ["answer_call", "bring_bill"],
                           "safety": ["clean_spill"], "lost_items": ["collect_item"], "accessibility": ["assist_door"],
                           "uniform": ["warn_staff"]}
        for p in self.plan:
            k = p.get("key")
            if (k == "stock_cover" and "purchase_order" in pend) or (k == "offers" and "offer" in pend) \
                    or (k == "front_of_house" and "reservation" in pend):
                p["status"] = "blocked"          # waiting for the manager
            elif k in touched or any(open_by.get(x) for x in objective_tasks.get(k, [])):
                p["status"] = "doing"
            elif k == "report" and not any(r.get("report") for r in self.runs) and b["trigger"] != "closing":
                p["status"] = "todo"
            else:
                p["status"] = "done"

    def _notes(self):
        tasks = list(self.tasks.values())
        esc = sum(1 for t in tasks if t.get("escalated"))
        late = [t for t in tasks if t.get("escalated")]
        lines = [f"الهدف: {self.goal or '-'}",
                 f"نفّذ الوكيل {len(tasks)} مهمة، وصعّد {esc} للمدير بسبب تجاوز المهلة."]
        if late:
            lines.append("الطاولات اللي تأخر تنظيفها: " + "، ".join(sorted({t['table'] or '-' for t in late})))
        pend = [a for a in self.approvals.values() if a["status"] == "pending"]
        if pend:
            lines.append("بانتظار المدير: " + "، ".join(a["title_ar"] for a in pend))
        if self.recommend_off:
            lines.append("أصناف موقوف ترشيحها مؤقتاً: " + "، ".join(self.recommend_off))
        return "\n".join(lines)

    # ---------------- tools (sync, run in the agent's worker thread) ----------------
    def _async(self, coro, timeout=5):
        if not self.loop:
            return None
        return asyncio.run_coroutine_threadsafe(coro, self.loop).result(timeout)

    def _table(self, t):
        t = (t or "").strip().upper()
        return t if t and t != "NONE" else None

    def tool(self, name, a):
        fn = getattr(self, "_" + name, None)
        if not fn:
            raise ValueError(f"unknown tool {name}")
        return fn(a)

    def _plan_update(self, a):
        self.plan = [{"n": i + 1, "step": s["step"][:160], "status": s["status"]} for i, s in enumerate(a["steps"][:10])]
        self._async(self.push())
        return {"ok": True, "steps": len(self.plan)}

    def _state_table_get(self, a):
        t = self._table(a["table"])
        tables = self.data.get_tables()
        if t and t != "ALL":
            tables = [x for x in tables if x["table_id"] == t]
            if not tables:
                raise KeyError(t)
        vs = (self.vision_summary() or {}).get("tables", {})
        return [{"table": x["table_id"], "state": x["state"], "since": x.get("state_since"), "guests": x.get("guests"),
                 "led": x.get("led"), "camera": vs.get(x["table_id"])} for x in tables]

    def _task_assign(self, a):
        if a.get("type") not in TASKS:
            raise ValueError(f"unknown task type {a.get('type')}")
        t = self._table(a["table"])
        if t and t not in {x["table_id"] for x in self.data.get_tables()}:
            raise KeyError(t)
        staff = (a.get("staff") or "ANY").upper()
        hall_jobs = {"clean_table": "cleanings", "clean_spill": "cleanings", "collect_item": "cleanings",
                     "answer_call": "calls", "bring_bill": "bills", "assist_door": "calls", "deliver_order": "delivered"}
        if staff == "ANY" and a["type"] in hall_jobs and self.day and self.day.running:
            staff = self.day.pick_hall() or "ANY"           # the agent names who goes (least busy hall staff)
        for old in self.tasks.values():
            if old["status"] == "sent" and old["type"] == a["type"] and old["table"] == t:
                return {"ok": True, "task_id": old["id"], "note": "already assigned, not sent again"}
        self._seq += 1
        tid = f"TK-{self._seq:03d}"
        task = {"id": tid, "type": a["type"], "type_ar": TASKS[a["type"]], "table": t, "staff": staff, "by": "agent",
                "note_ar": a.get("note_ar", "")[:200], "status": "sent", "clock": self._clock(),
                "clock_min": self._clock_min(), "ts": _now()}
        self.tasks[tid] = task
        if hall_jobs.get(a["type"]) == "cleanings" and staff != "ANY" and self.day:
            self.day.credit(staff, hall_jobs[a["type"]], t)
        if a["type"] in ("help_bar", "help_kitchen") and self.day and self.day.running:
            self.day.add_helper("bar" if a["type"] == "help_bar" else "kitchen", 45)
            task["status"] = "done"
        if a["type"] in DUTY_TASKS:
            mins = float(a.get("minutes") or 10)
            task["minutes"] = mins
            if self.day and self.day.running:
                def done(task=task):
                    task["status"] = "done"
                    task["done_min"] = self._clock_min()
                self.day.start_duty(a["type"], staff, mins, done)
        # the staff member reports back when done; with the cameras on, the camera decides instead (day._cleaned)
        expect = {"clean_table": ("Needs Cleaning", 4), "clean_spill": ("Spill Alert", 6),
                  "collect_item": ("Left Behind", 6)}.get(a["type"])
        if expect and t and self.day and self.day.running:
            self.day.later(expect[1], self.day._cleaned, t, expect[0])
        act, area = UNITY_DUTY.get(a["type"], (a["type"], None))
        unity = {"type": "agent_action", "action": act, "area": area, "duty": a["type"] if a["type"] in DUTY_TASKS else None,
                 "table": t, "staff_id": None if staff == "ANY" else staff,
                 "minutes": a.get("minutes"), "note_ar": a.get("note_ar", "")[:120],
                 "task_id": tid, "command_id": getattr(self.day, "cmd_id", None), "clock": self._clock()}
        self._async(self.to_unity(unity))
        return {"ok": True, "task_id": tid, "sent_to": "3D staff (Unity)", "table": t}

    def _escalate(self, a):
        """A task missed its deadline: tell the manager (dashboard inbox) and remember it was escalated."""
        task = self.tasks.get(a["task_id"])
        if not task:
            raise KeyError(a["task_id"])
        out = self._message_send({"to": "manager", "text_ar": "⏱️ " + a["text_ar"]})
        task["escalated"] = self._clock()
        return {"ok": True, "task_id": task["id"], "escalated_to": "manager", "delivered": out["delivered"]}

    def _message_send(self, a):
        """Messages reach people inside the café system: the manager's inbox on the dashboard (sound + browser
        notification), staff watches for staff. Email only if the owner set SMTP in .env (never required)."""
        text = a["text_ar"][:500]
        to = a.get("to") or "manager"
        channels = ["dashboard"]
        note = {"id": f"MN-{len(self.inbox_mgr) + 1}", "ts": _now(), "clock": self._clock(), "to": to, "text_ar": text,
                "urgent": text.startswith(("⏱️", "🚨", "⚠️")) or to == "manager", "read": False}
        self.inbox_mgr.appendleft(note)
        self._async(self.to_dash({"type": "notice", "kind": "warn" if note["urgent"] else "info", "ts": note["ts"], "to": to,
                                  "manager": to == "manager", "id": note["id"], "text_ar": f"🧠 الوكيل ← {to}: {text}"}))
        w = getattr(self, "watches", None)
        if w is not None and to != "manager":
            try:
                hall = [sid for sid in (self.day.hall_staff() if self.day else [])]
                for sid in (hall if to in ("staff", "hall", "all") else [to] if to in getattr(self.day.host, "staff", {}) else []):
                    w.notify(sid, text[:120], "📣 من الوكيل")
                channels.append("watches")
            except Exception:
                pass
        if to == "manager" and os.getenv("CAFE_SMTP_HOST") and os.getenv("CAFE_MANAGER_EMAIL"):
            try:
                import smtplib
                from email.message import EmailMessage
                m = EmailMessage()
                m["Subject"], m["From"], m["To"] = "Smart Café: تنبيه من الوكيل", os.getenv("CAFE_SMTP_USER", "cafe@localhost"), os.environ["CAFE_MANAGER_EMAIL"]
                m.set_content(text)
                with smtplib.SMTP(os.environ["CAFE_SMTP_HOST"], int(os.getenv("CAFE_SMTP_PORT", "587")), timeout=6) as srv:
                    srv.starttls()
                    if os.getenv("CAFE_SMTP_USER"):
                        srv.login(os.environ["CAFE_SMTP_USER"], os.getenv("CAFE_SMTP_PASSWORD", ""))
                    srv.send_message(m)
                channels.append("email")
            except Exception:
                channels.append("email failed")
        return {"ok": True, "delivered": channels}

    def _led_set(self, a):
        t = self._table(a["table"])
        if not t:
            raise ValueError("table required")
        lamps = getattr(self, "lamps", None)
        if lamps is None:
            self._async(self.to_unity({"type": "agent_action", "action": "led_set", "table": t, "color": a["color"],
                                       "blink": bool(a["blink"]), "command_id": getattr(self.day, "cmd_id", None)}))
            return {"ok": True, "table": t, "color": a["color"], "devices": ["unity"]}
        # the lamp follows the table's real status (lamps.py); an escalation makes it blink red for a while
        if a["color"] == "red" and a.get("blink"):
            lamps.override[t] = ("problem", time.time() + 60, "agent")
        lamps.tick()
        l = lamps.lamp(t)
        if lamps.to_unity:                    # the agent's own call: always (re)send this table's lamp
            lamps.to_unity({"type": "table_lamp", "table": t, "state": l["state"], "rgb": l["rgb"], "hex": l["hex"],
                            "pattern": l["pattern"], "by": "agent"})
        return {"ok": True, "table": t, "lamp": l["state"], "ar": l["ar"], "pattern": l["pattern"],
                "devices": ["unity"] + (["arduino"] if lamps.arduino.enabled else [])}

    def _calc_coverage(self, a):
        code = (a.get("item_code") or "").strip()
        items = self.inventory_view()["items"]
        th = self.cfg["inventory"]["low_cover_threshold"]
        if code.upper() == "LOW" or not code:
            sel = [i for i in items if i["coverage_days"] is not None and i["coverage_days"] < th]
        else:
            sel = [i for i in items if i["item_code"] == code]
            if not sel:
                raise KeyError(code)
        return {"threshold_days": th, "items": [{k: i[k] for k in ("item_code", "name_en", "stock_qty", "per_day",
                                                                   "coverage_days", "incoming_qty", "incoming_status")}
                                                for i in sel[:15]]}

    def _get_expected_delivery(self, a):
        return [{"po_id": p["po_id"], "status": p["status"], "eta": p.get("eta_label"),
                 "items": [f"{i['item_code']} x{i['qty']}" for i in p["items"]][:8],
                 "delay": p.get("delay_label") or p.get("delay_min")}
                for p in self.procurement.list() if p["status"] in ("draft", "ordered", "delayed")]

    def _flag_recommend_set(self, a):
        code = a["item_code"]
        if code not in {m["item_code"] for m in self.data.get_menu()}:
            raise KeyError(code)
        if a["on"]:
            self.recommend_off.pop(code, None)
        else:
            self.recommend_off[code] = {"reason_ar": a.get("reason_ar", "")[:200], "since": _now()}
        return {"ok": True, "item_code": code, "recommended": bool(a["on"]), "deleted": False}

    def _order_purchase_draft(self, a):
        prop = a.get("proposal")
        if prop and getattr(self, "pantry", None):
            return self._pantry_draft(prop)
        menu = {m["item_code"] for m in self.data.get_menu()}
        items = [{"item_code": i["item_code"], "qty": max(1, min(500, int(i["qty"])))} for i in a["items"]
                 if i["item_code"] in menu]
        if not items:
            raise ValueError("no known item_code in the draft")
        po = self.procurement.draft(items, by="shift_agent", note=a.get("reason_ar", "")[:200])
        if not po:
            return {"ok": False, "error": "nothing to draft"}
        aid = f"AP-{po['po_id']}"
        self.approvals[aid] = {"id": aid, "kind": "purchase_order", "po_id": po["po_id"], "status": "pending",
                               "codes": [i["item_code"] for i in items],
                               "title_ar": f"طلبية شراء {po['po_id']} · {po['total_cost_jod']:.2f} JOD",
                               "details": [f"{l['name_en']} × {l['qty']}" for l in po["items"]][:12],
                               "reason_ar": a.get("reason_ar", ""), "created_at": _now(), "risk": "high"}
        self._async(self.push())
        return {"ok": True, "po_id": po["po_id"], "status": "WAITING_FOR_MANAGER", "approval_id": aid,
                "total_cost_jod": po["total_cost_jod"]}

    def _pantry_draft(self, prop):
        """A purchase from the agent's own stock plan (pantry.plan): planned per supplier, or an emergency."""
        po = self.procurement.draft(prop["items"], by="shift_agent", note=prop["reason_ar"][:200],
                                    supplier=prop["supplier"], kind=prop["kind"], deliver_date=prop["deliver_date"],
                                    deliver_min=prop["deliver_min"], fee=prop["fee"], reason_lines=prop["lines_ar"])
        if not po:
            return {"ok": False, "error": "nothing to draft"}
        emergency = prop["kind"] == "emergency"
        if emergency:
            self.pantry.note_emergency(prop["supplier"], po["po_id"])
            if self.day:
                self.day.stats["emergencies"] = self.day.stats.get("emergencies", 0) + 1
        aid = f"AP-{po['po_id']}"
        self.approvals[aid] = {"id": aid, "kind": "purchase_order", "po_id": po["po_id"], "status": "pending",
                               "codes": [i["item_code"] for i in prop["items"]],
                               "title_ar": ("🚨 طوارئ: " if emergency else "") +
                                           f"طلبية {po['po_id']} من {prop['supplier_ar']} · {po['total_cost_jod']:.2f} JOD",
                               "details": [f"{l['name_ar']} × {l['qty_label']}" for l in po["items"]][:12]
                                          + ([f"رسوم مندوب الطوارئ {prop['fee']:.1f} JOD"] if prop["fee"] else []),
                               "reason_ar": prop["reason_ar"], "lines_ar": prop["lines_ar"], "created_at": _now(),
                               "risk": "high"}
        if self.day and self.day.running:     # the simulated manager signs unless a real one decides first
            self.day.signing.add(po["po_id"])
            self.day.later(3 if emergency else 15, self.day._demo_manager_signs, po["po_id"])
        self._async(self.push())
        return {"ok": True, "po_id": po["po_id"], "kind": prop["kind"], "status": "WAITING_FOR_MANAGER",
                "approval_id": aid, "total_cost_jod": po["total_cost_jod"],
                "deliver": po.get("eta_label") or "طوارئ"}

    def _offer_check(self, code, pct):
        m = next((m for m in self.data.get_menu() if m["item_code"] == code), None)
        if not m:
            raise KeyError(code)
        price, cost = float(m.get("price_jod") or 0), float(m.get("cost_jod") or 0)
        new_price = round(price * (1 - pct / 100), 3)
        margin = round(100 * (new_price - cost) / new_price, 1) if new_price > 0 else -100
        o = self.cfg["offers"]
        ok = margin >= float(o["min_margin_pct"] or 0)
        needs = pct > float(o["max_discount_no_approval_pct"] or 0)
        return m, {"item_code": code, "price_jod": price, "new_price_jod": new_price, "cost_jod": cost,
                   "margin_pct": margin, "valid": ok, "needs_manager": needs,
                   "reason": "margin below minimum" if not ok else ("above no-approval limit" if needs else "ok")}

    def _offer_validate(self, a):
        return self._offer_check(a["item_code"], float(a["discount_pct"]))[1]

    def _offer_create(self, a):
        if a.get("clearance") and self.day and self.day.running:
            return self._clearance_offer(a)
        m, chk = self._offer_check(a["item_code"], float(a["discount_pct"]))
        if not chk["valid"]:
            return {"ok": False, **chk}
        offer = {**chk, "discount_pct": float(a["discount_pct"]), "reason_ar": a.get("reason_ar", "")[:200],
                 "created_at": _now(), "name": m.get("name_en")}
        if chk["needs_manager"]:
            aid = f"AP-OF-{len(self.approvals) + 1}"
            self.approvals[aid] = {"id": aid, "kind": "offer", "item_code": a["item_code"], "offer": offer,
                                   "status": "pending", "risk": "medium", "created_at": _now(),
                                   "title_ar": f"عرض {a['discount_pct']:.0f}% على {m.get('name_ar') or m.get('name_en')}",
                                   "details": [f"السعر {chk['price_jod']} ← {chk['new_price_jod']} JOD",
                                               f"الهامش {chk['margin_pct']}%"], "reason_ar": offer["reason_ar"]}
            self._async(self.push())
            return {"ok": True, "status": "WAITING_FOR_MANAGER", "approval_id": aid, **chk}
        self.offers[a["item_code"]] = {**offer, "status": "active", "approved_by": "agent (within limit)"}
        return {"ok": True, "status": "ACTIVE", **chk}

    def _guest_dialog(self, a):
        """Send a waiter to talk to the guest; the guest (or the judge) answers on the dashboard."""
        sd = getattr(self, "seating", None)
        t = self._table(a["table"])
        if not sd or not t or not self.day:
            raise ValueError("seating not available")
        staff = self.day.pick_hall() or "H1"
        c = sd.start(t, int(a.get("guests") or 1), int(a.get("seats") or 6), a.get("suggest"), staff,
                     journey=bool(a.get("journey")))
        self._async(self.to_unity({"type": "agent_action", "action": "talk_to_guest", "table": t, "staff_id": staff,
                                   "seconds": 25, "command_id": getattr(self.day, "cmd_id", None),
                                   "note_ar": "اسأل الضيف إذا في حدا جاي واقترح طاولة أصغر"}))
        if not c["journey"]:                          # a simulated guest answers by himself, like a person would
            rng = getattr(self.day, "rng", None) or __import__("random").Random()

            async def step(cid=c["id"]):
                cv = sd.convs.get(cid)
                if not cv or cv["status"] != "open":
                    return
                key = sd.auto_answer(cv, rng)
                if key:
                    await sd.answer(cid, key)
                    if cv["status"] == "open":
                        self.day.later(1, step)
            self.day.later(1, step)
        return {"ok": True, "conversation": c["id"], "staff": staff, "table": t, "suggest": c["suggest"],
                "waiting_for": "الحكم يجاوب بالأزرار" if c["journey"] else "الضيف بيجاوب"}

    def _compensate(self, a):
        """Wrong order: remake first in the queue, plus a small goodwill gesture. Above the limit -> the manager."""
        if not self.day or not self.day.running:
            raise RuntimeError("no running day")
        inc = self.day.incidents.get(a["incident_id"])
        if not inc or inc["status"] != "open":
            return {"ok": True, "note": "already handled"}
        extra, value = a.get("extra"), float(a.get("value_jod") or 0)
        r = self.cfg["recovery"]
        big = extra and (value > float(r["max_auto_comp_jod"]) or
                         (extra.get("type") == "bill_discount" and float(extra.get("pct", 0)) > float(r["max_auto_bill_pct"])))
        if big:                                   # remake now, the bigger compensation waits for the manager
            res = self.day.resolve_incident(inc["id"], None, by="agent")
            aid = f"AP-CMP-{len(self.approvals) + 1}"
            self.approvals[aid] = {"id": aid, "kind": "compensation", "incident_id": inc["id"], "extra": extra,
                                   "status": "pending", "risk": "medium", "created_at": _now(),
                                   "title_ar": f"تعويض {inc['table']}: {a.get('text_ar', '')}",
                                   "details": [f"{inc['kind_ar']} · {inc.get('item_ar') or ''}", f"القيمة {value:.2f} د.أ",
                                               "إعادة التحضير بلّشت بدون انتظار"], "reason_ar": a.get("reason_ar", "")}
            if self.day.running:
                self.day.later(4, self._demo_decide, aid)
            self._async(self.push())
            return {"ok": True, "status": "REMAKE_STARTED_COMP_WAITING_FOR_MANAGER", "approval_id": aid, **res}
        res = self.day.resolve_incident(inc["id"], extra, by="agent")
        self._async(self.to_unity({"type": "agent_action", "action": "remake_order", "table": inc["table"],
                                   "order_id": inc["order_id"], "item_code": inc.get("item_code"),
                                   "compensation": extra, "command_id": getattr(self.day, "cmd_id", None), "clock": self._clock()}))
        self._notice(f"↩️ {inc['table']}: {inc['kind_ar']} ← {a.get('text_ar', '')} (هدر {res['waste_jod']:.2f} د.أ)", "warn")
        return {**res, "text_ar": a.get("text_ar")}

    async def _demo_decide(self, aid):
        a = self.approvals.get(aid)
        if a and a["status"] == "pending":
            day = self.day
            if day and hasattr(day, "demo_manager_may_sign") and not day.demo_manager_may_sign():
                if day.running:              # a person is watching the dashboard: the decision is theirs
                    day.later(15, self._demo_decide, aid)
                return
            self.decide(aid, "approve", "المدير وافق (محاكاة)", by="manager (demo)")

    def _clearance_offer(self, a):
        """End-of-day bakery: a time-limited price that never goes under cost + the minimum margin."""
        code, pct = a["item_code"], float(a["discount_pct"])
        m = next((x for x in self.data.get_menu() if x["item_code"] == code), None)
        if not m:
            raise KeyError(code)
        price, cost = float(m.get("price_jod") or 0), float(m.get("cost_jod") or 0)
        floor = float(self.cfg["offers"]["clearance_min_margin_pct"])
        while pct > 0:
            new = price * (1 - pct / 100)
            if new > cost and 100 * (new - cost) / new >= floor:
                break
            pct -= 5
        if pct < 5:
            return {"ok": False, "reason": "no room under the margin floor", "price_jod": price, "cost_jod": cost}
        new = round(price * (1 - pct / 100), 3)
        margin = round(100 * (new - cost) / new, 1)
        label = f"خصم {pct:.0f}% لآخر اليوم"
        self.day.set_clearance(code, pct, label)
        self.offers[code] = {"item_code": code, "name": m.get("name_en"), "discount_pct": pct, "price_jod": price,
                             "new_price_jod": new, "cost_jod": cost, "margin_pct": margin, "status": "active",
                             "approved_by": "agent (end-of-day, within margin)", "reason_ar": a.get("reason_ar", ""),
                             "created_at": _now(), "until": "الإغلاق"}
        self._notice(f"🥐 {m.get('name_ar') or m['name_en']}: {label} ({price:.2f} ← {new:.2f} د.أ، الهامش {margin}%)", "info")
        return {"ok": True, "status": "ACTIVE_UNTIL_CLOSE", "pct": pct, "new_price_jod": new, "margin_pct": margin}

    def _report_write(self, a):
        nums = build_report(self.data)
        inv = self.inventory_view()
        day = self.day.status() if self.day else {}
        decisions = self.decisions.list(limit=500) if self.decisions else []
        vs = self.vision_summary() or {}
        stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
        period = a.get("period", "today")
        name = f"report_{'week_' if period == 'week' else ''}{stamp}.md"
        ff_md, ff = "", None
        if self.day and getattr(self.day, "footfall", None):
            fa = self.day.footfall
            if period == "week":
                ff = fa.analyze(until=self.day.today, days=7)
                ff_md = weekly_markdown(ff)
                self.weekly_due = False
            else:
                today = fa.day_summary(self.day.today)
                _, fc = self._footfall_analysis()
                ff = {"today": today, "forecast": fc}
                ff_md = "\n".join(["## الزبائن اليوم (عدّاد كاميرا الباب)",
                                    f"- {today['weekday_ar']} {today['date']}: {today['guests']} زبون في {today['groups']} مجموعة"
                                    + (f" · أزحم ساعة {today['busiest_hour']}" if today["busiest_hour"] else ""),
                                    (f"- توقّع الوكيل كان حوالي {fc['expected_guests']:.0f} زبون، والفرق {today['guests'] - fc['expected_guests']:+.0f}"
                                     if fc else "- لسا ما في أسبوع بيانات كامل للتوقّع"), ""])
        tasks = list(self.tasks.values())
        body = {
            "generated_at": _now(), "period": a.get("period", "today"), "clock": self._clock(), "goal": self.goal,
            "numbers": nums, "day_stats": day.get("stats"),
            "inventory": inv["summary"], "low_items": [i["name_en"] for i in inv["items"]
                                                        if i["coverage_days"] is not None
                                                        and i["coverage_days"] < self.cfg["inventory"]["low_cover_threshold"]][:10],
            "agent": {"tasks": len(tasks), "by_type": {k: sum(t["type"] == k for t in tasks) for k in TASKS},
                      "approvals": {s: sum(x["status"] == s for x in self.approvals.values())
                                    for s in ("pending", "approved", "rejected")},
                      "decisions_logged": len(decisions), "cost_usd": round(self.cost_usd, 4)},
            "cameras": {"tables_from_cameras": bool(vs.get("ready")), "cameras": len(vs.get("cameras") or {})},
            "notes_ar": a.get("notes_ar", "")[:2000], "footfall": ff,
            "sim_date": self.day.today.isoformat() if self.day and getattr(self.day, "today", None) else None,
        }
        n, ag = body["numbers"], body["agent"]
        md = "\n".join([
            f"# {({'shift': 'تقرير الوردية', 'week': 'تقرير الزبائن الأسبوعي'}).get(period, 'تقرير نهاية اليوم')} · Smart Café OS",
            f"يوم المحاكاة: {body['sim_date'] or '-'}",
            f"تاريخ الإنشاء: {body['generated_at']} · ساعة المقهى: {body['clock']}",
            "", f"**الهدف:** {self.goal or '-'}", "",
            "## الأرقام (محسوبة من البيانات، مش من النموذج)",
            f"- الطلبات: {n['orders']['total']} · المقدّمة: {n['orders']['served']} · المرفوضة: {n['orders']['rejected']}",
            f"- الإيراد: {n['revenue_jod']} JOD · متوسط الفاتورة: {n['avg_ticket_jod']} JOD",
            f"- متوسط وقت التحضير: {n['avg_minutes_to_ready'] if n['avg_minutes_to_ready'] is not None else '-'} دقيقة",
            f"- أكثر الأصناف: " + ("، ".join(f"{x['name']} ({x['qty']})" for x in n["top_items"]) or "-"),
            f"- الموافقات: {n['approvals']['approved']} موافقة · {n['approvals']['rejected']} رفض · {n['approvals']['pending']} معلّقة",
            f"- فحوص الحساسية: رُصد {n['allergen_checks']['caught']} · مُنع {n['allergen_checks']['blocked']}",
            f"- المخزون: نفد {inv['summary']['out']} · منخفض {inv['summary']['low']} · بالطريق {inv['summary']['on_order']}",
            "", ff_md, *self._staff_md(body), *self._ops_md(), "## عمل الوكيل",
            f"- مهام للموظفين: {ag['tasks']} (" + "، ".join(f"{TASKS[k]} {v}" for k, v in ag["by_type"].items() if v) + ")",
            f"- قرارات بانتظار/بعد موافقة المدير: معلّقة {ag['approvals']['pending']} · موافق {ag['approvals']['approved']} · مرفوض {ag['approvals']['rejected']}",
            f"- قرارات مسجّلة: {ag['decisions_logged']} (قرارات الوكيل من قواعده وخطته، بدون ذكاء خارجي)",
            f"- الطاولات من الكاميرات: {'نعم' if body['cameras']['tables_from_cameras'] else 'لا'} · كاميرات محللة: {body['cameras']['cameras']}",
            "", "## ملاحظات الوكيل", body["notes_ar"] or "-", ""])
        (REPORTS_DIR / name).write_text(md, encoding="utf-8")
        (REPORTS_DIR / name.replace(".md", ".json")).write_text(json.dumps(body, ensure_ascii=False, indent=2, default=str),
                                                               encoding="utf-8")
        self.reports.insert(0, name)
        self._run_report = name
        if self.decisions:
            self.decisions.record("shift_agent", "report", f"Report written: {name}",
                                  [{"tool": "report_write", "ok": True, "note": name}], "file saved", "low")
        return {"ok": True, "file": f"data/reports/{name}", "url": f"/api/shift/reports/{name}"}

    def _staff_md(self, body):
        """Per staff member: what they did today (for recognition and planning; never for punishment)."""
        h = getattr(self.day, "host", None) if self.day else None
        if not h:
            return []
        board = h.board()
        body["staff"] = board
        out = ["## شغل الفريق اليوم (من الكاميرات)",
               "الأرقام من YOLO: النظام بيعرف شو صار (مشروب جهز، طلب وصل طاولة)، والكاميرا بتحدد مين عمله من زيّه. "
               "عمود «سجل النظام» للمقارنة.",
               "| الموظف | الدور | الرقم الأساسي | حضّر | نزّل طلبات | أخذ طلبات | طاولات خدمها | تنظيف | نداءات/حساب | سجل النظام (حضّر/نزّل) | مهام | بريكات |",
               "|---|---|---|---|---|---|---|---|---|---|---|---|"]
        for b in board:
            st = h.staff[b["id"]]
            sy = b.get("system") or {}
            out.append(f"| {b['id']} | {b['label_ar']} | {b['head_ar']} | {b['prepared']} | {b['delivered']} | {b['orders_taken']} | "
                       f"{b['tables_served']} | {b['cleanings']} | {b['calls'] + b['bills']} | {sy.get('prepared', 0)}/{sy.get('delivered', 0)} | "
                       f"{sy.get('duties', 0)} | {st['breaks']} |")
        sv = getattr(h, "vision", None)
        if sv is not None:
            s = sv.status()
            out.append(f"- الكاميرات أكدت {s['credited']} عمل، و{s['missed']} ما انشاف مين عمله (ما انحسب لحدا).")
        top = max((b for b in board if b["role"] == "hall"), key=lambda b: b["delivered"] + b["tables_served"], default=None)
        if top and top["delivered"]:
            out.append(f"- 👏 أكثر موظف صالة خدمة اليوم: {top['id']} ({top['delivered']} طلب على {top['tables_served']} طاولة)")
        out.append("- الأرقام للتقدير وتوزيع الشغل، مش للعقوبات.")
        return out + [""]

    def _ops_md(self):
        d = self.day
        if not d or not hasattr(d, "incidents"):
            return []
        s = d.stats
        return ["## الخدمة والهدر",
                f"- الطلبات: NFC {s['nfc_orders']} · عن طريق النادل {s['waiter_orders']} · إضافات على نفس الجلسة {s['nfc_addons']}",
                f"- طلبات غلط {s['wrong_orders']} · إعادات تحضير {s['remakes']} · هدر {s['waste_jod']:.2f} د.أ · تعويضات {s['comp_count']} بقيمة {s['comp_jod']:.2f} د.أ",
                f"- عروض آخر اليوم: انباع {s['offer_sold']} قطعة بـ {s['offer_jod']:.2f} د.أ بدل ما تنرمى",
                f"- الباب شاف {s['door_people']} شخص · {s['browsed_left']} مجموعة دخلت وطلعت بدون ما تقعد", ""]

    def _decision_log(self, a):
        if not self.decisions:
            return {"ok": False, "error": "no decision log"}
        d = self.decisions.record("shift_agent", "decision", a["title_ar"], [], a["reason_ar"], a["risk"],
                                  table_id=self._table(a.get("table")), clock=self._clock(), model=MODEL)
        return {"ok": True, "id": (d or {}).get("id")}


# ---------------- HTTP ----------------
from fastapi import APIRouter, HTTPException  # noqa: E402
from fastapi.responses import PlainTextResponse  # noqa: E402
from pydantic import BaseModel  # noqa: E402


class GoalBody(BaseModel):
    goal: str = ""


class ApprovalBody(BaseModel):
    decision: str
    note: str = ""
    items: list | None = None


class ReportBody(BaseModel):
    period: str = "shift"


class SimulateBody(BaseModel):
    weeks: int = 4


def make_shift_router(shift: ShiftAgent) -> APIRouter:
    router = APIRouter()

    @router.get("/api/shift/state")
    def shift_state():
        shift.sync_approvals()
        return shift.state()

    @router.post("/api/shift/goal")
    async def shift_goal(body: GoalBody):
        shift.start()
        shift.set_goal(body.goal, by="manager")
        await shift.push()
        await shift.refine_goal()                     # Gemini splits the goal (falls back to keywords)
        return {"ok": True, "goal": shift.goal, "active": shift.active, "plan_source": shift.plan_source,
                "plan": shift.plan[:12], "not_covered": shift.not_covered,
                "note": None if shift.active else "Agent is switched off"}

    @router.post("/api/shift/wake")
    async def shift_wake():
        shift.start()
        shift.wake("manager asked for a review")
        return {"ok": True, "active": shift.active}

    @router.post("/api/shift/approvals/{approval_id}")
    async def shift_decide(approval_id: str, body: ApprovalBody):
        try:
            a = shift.decide(approval_id, body.decision, body.note, "manager", body.items)
        except KeyError:
            raise HTTPException(404, f"Unknown approval {approval_id}")
        except ValueError as e:
            raise HTTPException(409, str(e))
        await shift.push()
        return {"ok": True, "approval": a}

    @router.post("/api/shift/report")
    async def shift_report(body: ReportBody | None = None):
        """Manager asks for a report now: period shift (default) or week (customer peaks)."""
        period = body.period if body and body.period in ("shift", "today", "week") else "shift"
        out = shift._report_write({"period": period, "notes_ar": "طلب المدير تقريراً الآن."})
        await shift.push()
        return out

    @router.get("/api/footfall/analysis")
    def footfall_analysis(days: int = 28):
        d = shift.day
        a = d.footfall.analyze(until=d.today - timedelta(days=1), days=max(1, min(days, 120)))
        return {"date": d.today.isoformat(), "weekday_ar": d.day_info()["weekday_ar"], "analysis": a,
                "forecast": d.footfall.forecast(d.today, a) if a.get("ready") else None,
                "today": d.footfall.day_summary(d.today)}

    @router.post("/api/footfall/simulate")
    async def footfall_simulate(body: SimulateBody):
        """Demo helper: fast-forward N past weeks of the demand model (rows marked fast_sim) so the agent has history."""
        d = shift.day
        if d.running:
            raise HTTPException(409, "Stop the day first")
        out = d.footfall.simulate_history(d.today, 7 * max(1, min(body.weeks, 12)))
        shift._ff_cache = (None, None, None)
        await shift.push()
        return {"ok": True, **out}

    @router.get("/api/shift/reports/{name}")
    def shift_report_file(name: str):
        if "/" in name or "\\" in name or not name.startswith("report_") or not name.endswith((".md", ".json")):
            raise HTTPException(400, "bad name")
        p = REPORTS_DIR / name
        if not p.exists():
            raise HTTPException(404, "no such report")
        return PlainTextResponse(p.read_text(encoding="utf-8"), media_type="text/markdown; charset=utf-8"
                                 if name.endswith(".md") else "application/json")

    return router
