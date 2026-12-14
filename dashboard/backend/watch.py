"""Staff smartwatches: how the agent reaches the people on the floor.

Every staff member wears a watch. Each instruction the agent sends (clean T4, answer the call at T7, take the
order to T2, make 2 cappuccinos together, go on break, last call...) arrives on that person's watch as a card
with a vibration; the person taps "تمام" (seen) and "خلصت" (done). The agent sees the status of each card: a card
nobody acknowledged is a reason to send someone else or escalate.

* Every agent_action that goes out to the floor passes through here (Hub tap) and becomes a card on the watch of
  its staff_id (prepare_order -> the barista/cook of that station).
* Pure alerts (no task) are sent as agent_action watch_notify {staff_id, text}; Unity flashes the watch model.
* In the simulation the staff answer by themselves after a short random time; a real watch/phone (/watch?staff=H1)
  answers with the buttons. Done is also taken from the system itself (the task closed, the call was answered).
"""
import itertools
import random
import threading
from collections import deque
from datetime import datetime

ACTION_AR = {
    "clean_table": ("🧽", "نظّف الطاولة"), "clean_spill": ("🚨", "انسكاب: نظّف فوراً"), "collect_item": ("👜", "انقل الغرض المنسي للأمانات"),
    "answer_call": ("🙋", "زبون نادى"), "bring_bill": ("🧾", "خذ الفاتورة"), "deliver_order": ("🍽️", "وصّل الطلب"),
    "take_order": ("📝", "خذ الطلب"), "prepare_order": ("☕", "حضّر الطلب"), "serve_water": ("💧", "نزّل مي عالطاولة"),
    "talk_to_guest": ("💬", "احكي مع الضيف"), "relocate_guest": ("🪑", "انقل الضيف لطاولة أنسب"), "assist_door": ("🚪", "ساعد عند الباب"),
    "bring_item": ("🧺", "جيب طلب الزبون"), "seat_waiting": ("📟", "أجلس المجموعة المنتظرة"), "remake_order": ("↩️", "أعد تحضير الصنف"),
    "help_bar": ("☕", "ساعد بالبار"), "help_kitchen": ("🍳", "ساعد بالمطبخ"), "warn_staff": ("🧤", "تذكير بالزي والقفازات"),
    "batch_prepare": ("⚡", "حضّر مع بعض"), "last_call": ("🔔", "آخر طلب"), "closing_bill": ("🌙", "الإغلاق: جهّز فاتورة الطاولة"),
    "take_break": ("☕", "بريك"), "end_break": ("⏰", "خلص البريك"), "watch_notify": ("📳", "تنبيه"), "watch_alert": ("📳", "تنبيه"),
    "receive_delivery": ("🚚", "استلم التوريد"), "restock_bar": ("📦", "عبّي البار"), "prep_mise": ("🔪", "تحضير مسبق"),
    "put_away_delivery": ("📦", "رتّب التوريد بالمخزن"), "clean_machine": ("🧼", "نظّف الماكينة"), "tidy_storage": ("📦", "رتّب المخزن"),
    "stock_count": ("📋", "جرد سريع"),
    "place_wet_sign": ("🟨", "حط لافتة أرض مبلولة"), "remove_wet_sign": ("🟩", "شيل لافتة الأرض المبلولة"),
    "remake_free": ("☕", "مشروب بديل ببلاش"), "assist_entry": ("♿", "استقبل الزبون عالباب"), "check_bill": ("🧾", "تأكد من دفع الفاتورة"),
}
SKIP = {"led_set", "table_lamp", "end_talk", "night_mode", "day_mode", "set_peak", "set_normal"}
URGENT = {"clean_spill", "place_wet_sign", "assist_entry", "answer_call", "deliver_order", "relocate_guest", "last_call", "watch_alert"}
STATION_STAFF = {"bar": "K1", "kitchen": "K2"}


class Watches:
    def __init__(self, day_getter=lambda: None, shift_getter=lambda: None, desk=None, to_unity=None):
        self.day_getter, self.shift_getter, self.desk, self.to_unity = day_getter, shift_getter, desk, to_unity
        self.cards = deque(maxlen=600)
        self.by_id = {}
        self._seq = itertools.count(1)
        self.lock = threading.Lock()
        self.rng = random.Random(7)
        self.stats = {"sent": 0, "acked": 0, "done": 0, "late_ack": 0}

    # ------------------------------------------------------------ in
    def _clock_min(self):
        d = self.day_getter()
        return float(getattr(d, "clock", 0) or 0) if d is not None else 0.0

    def _hhmm(self):
        m = int(self._clock_min())
        return f"{m // 60:02d}:{m % 60:02d}" if m else datetime.now().strftime("%H:%M")

    def tap(self, msg):
        """Every message the server sends to the 3D café passes here; staff instructions become watch cards."""
        try:
            if msg.get("type") != "agent_action" or msg.get("action") in SKIP or msg.get("silent_watch"):
                return
            act = msg.get("action")
            staff = msg.get("staff_id") or msg.get("staff")
            if not staff and act == "prepare_order":
                staff = STATION_STAFF.get(msg.get("station") or "bar")
            if not staff or staff == "ANY":
                return
            icon, title = ACTION_AR.get(act, ("📳", act or "مهمة"))
            text = msg.get("text") or msg.get("note_ar") or ""
            if not text:
                bits = []
                if msg.get("table"):
                    bits.append(f"طاولة {msg['table']}")
                if msg.get("items_ar"):
                    bits.append(msg["items_ar"])
                if msg.get("to_table"):
                    bits.append(f"← {msg['to_table']}")
                if msg.get("order_id"):
                    bits.append(msg["order_id"])
                text = " · ".join(bits)
            self.push(staff, act, f"{icon} {title}", text, table=msg.get("table"), task_id=msg.get("task_id"),
                      alert_id=msg.get("alert_id"), order_id=msg.get("order_id"))
        except Exception:
            pass

    def push(self, staff, action, title, text="", table=None, task_id=None, alert_id=None, order_id=None, urgent=None):
        with self.lock:
            nid = f"W-{next(self._seq)}"
            m = self._clock_min()
            card = {"id": nid, "staff_id": staff, "action": action, "title": title, "text": text, "table": table,
                    "task_id": task_id, "alert_id": alert_id, "order_id": order_id, "clock": self._hhmm(), "sent_min": m,
                    "urgent": action in URGENT if urgent is None else urgent, "status": "sent", "ack_min": None,
                    "done_min": None, "by": None, "ts": datetime.now().isoformat(timespec="seconds"),
                    # simulated person: looks at the wrist after a while (faster when it buzzes hard)
                    "sim_ack": m + self.rng.uniform(0.2, 0.8 if action in URGENT else 1.6)}
            self.cards.appendleft(card)
            self.by_id[nid] = card
            self.stats["sent"] += 1
            return card

    def notify(self, staff, text, title="📳 تنبيه", urgent=False):
        """A pure alert from the agent: on the dashboard watch and on the 3D model (Unity flashes it)."""
        card = self.push(staff, "watch_notify", title, text, urgent=urgent)
        if self.to_unity:
            self.to_unity({"type": "agent_action", "action": "watch_notify", "staff_id": staff, "text": text,
                           "urgent": urgent, "watch_id": card["id"], "silent_watch": True})
        return card

    # ------------------------------------------------------------ answers
    def answer(self, nid, status, by="staff"):
        if status not in ("acked", "done"):
            raise ValueError("status must be acked or done")
        with self.lock:
            c = self.by_id.get(nid)
            if not c:
                raise KeyError(nid)
            m = self._clock_min()
            if c["status"] == "sent":
                c["status"], c["ack_min"] = "acked", m
                self.stats["acked"] += 1
            if status == "done" and c["status"] != "done":
                c["status"], c["done_min"] = "done", m
                self.stats["done"] += 1
            c["by"] = by
        if status == "done" and by == "staff":
            self._close_source(c)
        if self.to_unity:
            self.to_unity({"type": "watch_ack", "staff_id": c["staff_id"], "watch_id": nid, "status": c["status"],
                           "task_id": c.get("task_id"), "table": c.get("table")})
        return c

    def _close_source(self, c):
        """The person pressed "done" on a real watch: close the task / the guest's call in the system too."""
        sh = self.shift_getter()
        if sh is not None and c.get("task_id") in getattr(sh, "tasks", {}):
            t = sh.tasks[c["task_id"]]
            if t.get("status") == "sent":
                t["status"], t["done_min"], t["done_by"] = "done", self._clock_min(), "watch"
        if self.desk and c.get("alert_id"):
            try:
                self.desk.done(c["alert_id"], by=f"{c['staff_id']} (ساعة)")
            except Exception:
                pass

    def sync(self):
        """Simulated staff answer by themselves; done also follows the system (task closed, call answered)."""
        m = self._clock_min()
        sh = self.shift_getter()
        tasks = getattr(sh, "tasks", {}) if sh is not None else {}
        for c in list(self.cards)[:200]:
            if c["status"] == "done":
                continue
            if c["status"] == "sent" and m and m >= c["sim_ack"]:
                c["status"], c["ack_min"], c["by"] = "acked", m, "sim"
                self.stats["acked"] += 1
            src_done = False
            if c.get("task_id") in tasks and tasks[c["task_id"]].get("status") in ("done", "expired"):
                src_done = True
            elif c.get("alert_id") and self.desk:
                a = self.desk.alerts.get(c["alert_id"])
                src_done = bool(a and a.get("status") == "done")
            elif not c.get("task_id") and not c.get("alert_id") and m and c["ack_min"] is not None:
                src_done = m - c["sent_min"] >= (1 if c["action"] == "watch_notify" else 6)
            if src_done and c["status"] != "done":
                c["status"], c["done_min"] = "done", m
                c["by"] = c["by"] or "sim"
                self.stats["done"] += 1

    # ------------------------------------------------------------ out
    def view(self, staff=None, limit=12):
        self.sync()
        m = self._clock_min()
        cards = [c for c in self.cards if not staff or c["staff_id"] == staff]
        out = []
        for c in cards[:limit]:
            out.append({k: c[k] for k in ("id", "staff_id", "action", "title", "text", "table", "clock", "urgent", "status", "by")}
                       | {"age_min": round(max(0.0, m - c["sent_min"]), 1) if m else None,
                          "ack_after_min": round(c["ack_min"] - c["sent_min"], 1) if c["ack_min"] is not None else None})
        return out

    def summary(self, roster):
        self.sync()
        out = []
        for sid in roster:
            mine = [c for c in self.cards if c["staff_id"] == sid]
            open_ = [c for c in mine if c["status"] != "done"]
            acks = [c["ack_min"] - c["sent_min"] for c in mine if c["ack_min"] is not None]
            out.append({"staff_id": sid, "open": len(open_), "unseen": sum(c["status"] == "sent" for c in mine),
                        "today": len(mine), "avg_ack_min": round(sum(acks) / len(acks), 1) if acks else None,
                        "last": self.view(sid, 3)})
        return {"staff": out, "stats": dict(self.stats)}

    def unseen_for(self, minutes=3):
        """Cards nobody looked at for a while: the agent can send someone else."""
        self.sync()
        m = self._clock_min()
        return [c for c in self.cards if c["status"] == "sent" and m - c["sent_min"] >= minutes]

    def reset(self):
        with self.lock:
            self.cards.clear()
            self.by_id.clear()
            self.stats = {"sent": 0, "acked": 0, "done": 0, "late_ack": 0}
