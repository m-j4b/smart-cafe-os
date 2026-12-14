"""A short conversation between a waiter and a guest, started by the agent.

Case: one or two people sit at a big table (6+ seats) while a smaller table that fits them is free. A real
manager does not leave it: he sends a waiter who asks politely if more people are coming, and offers a
smaller table so the big one stays for groups. The guest answers (in "Try it yourself" the judge presses the
answer buttons; for simulated guests the guest's answer is drawn like a real person's), and the agent acts:
moves the party (table, NFC session, lamp, Unity walk), or holds the big table for the coming friends, or lets
them stay.

    GET  /api/seating            open + recent conversations
    POST /api/seating/{id}/answer {key}
"""
import itertools
from datetime import datetime

STEPS_AR = {"ask": "النادل بيسأل", "offer": "اقتراح طاولة أصغر", "how_many": "كم شخص جاي", "done": "انتهت"}


def _now():
    return datetime.now().isoformat(timespec="seconds")


class SeatingDesk:
    def __init__(self, day, data, to_unity=None, react=None):
        self.day, self.data, self.to_unity, self.react = day, data, to_unity, react
        self.convs = {}
        self._ids = itertools.count(1)
        self.on_move = []                 # callbacks fn(old_table, new_table) (journey follows its guest)
        self.stats = {"started": 0, "moved": 0, "stayed": 0, "held_for_group": 0}

    # ---------- reading ----------
    def open_tables(self):
        return {c["table"] for c in self.convs.values() if c["status"] == "open"}

    def for_table(self, table):
        cs = [c for c in self.convs.values() if c["table"] == table or c.get("moved_to") == table]
        return cs[-1] if cs else None

    def view(self):
        cs = sorted(self.convs.values(), key=lambda c: c["id"], reverse=True)
        return {"conversations": cs[:20], "stats": self.stats}

    # ---------- the agent starts it ----------
    def start(self, table, guests, seats, suggest, staff, journey=False, why=""):
        cid = f"CV-{next(self._ids)}"
        t_s = next((t for t in self.data.get_tables() if t["table_id"] == suggest), {}) if suggest else {}
        c = {"id": cid, "table": table, "guests": guests, "seats": seats, "suggest": suggest,
             "suggest_seats": t_s.get("seats"), "staff": staff, "journey": journey, "why": why,
             "step": "ask", "status": "open", "messages": [], "options": [], "ts": _now(),
             "clock": self.day.status()["clock"] if self.day else None, "result": None}
        self.convs[cid] = c
        self.stats["started"] += 1
        self._say(c, "waiter", f"أهلا وسهلا فيكم 👋 أنا {staff or 'النادل'}. حضرتك لحالك ولا في حدا جاي ينضم؟")
        c["options"] = [{"key": "alone", "label": "🙋 لحالي" if guests == 1 else "🙋 بس إحنا"},
                        {"key": "more", "label": "👥 في ناس جايين"}]
        return c

    def _say(self, c, who, text):
        c["messages"].append({"who": who, "text": text, "clock": self.day.status()["clock"] if self.day else None})

    # ---------- the guest answers ----------
    async def answer(self, cid, key):
        c = self.convs.get(cid)
        if not c or c["status"] != "open":
            raise KeyError(cid)
        opt = next((o for o in c["options"] if o["key"] == key), None)
        if not opt:
            raise ValueError(key)
        self._say(c, "guest", opt["label"])
        c["options"] = []
        busy = self._busy()
        if c["step"] == "ask" and key == "alone":
            c["step"] = "offer"
            self._say(c, "waiter", f"هالطاولة لـ{c['seats']} أشخاص ومنخليها للمجموعات. بتحب أقعدك على {c['suggest']} "
                                   f"({c['suggest_seats'] or 2} كراسي)؟ مريحة أكثر وبنجيبلك المنيو هناك.")
            c["options"] = [{"key": "move", "label": f"👍 أكيد، ع {c['suggest']}"}, {"key": "stay", "label": "🙏 بفضل أضل هون"}]
        elif c["step"] == "ask" and key == "more":
            c["step"] = "how_many"
            self._say(c, "waiter", "أهلا فيهم! كم شخص بتكونوا لما يوصلوا؟")
            c["options"] = [{"key": "n2", "label": "2"}, {"key": "n4", "label": "3 - 4"}, {"key": "n6", "label": "5 أو أكثر"}]
        elif c["step"] == "how_many":
            total = {"n2": 2, "n4": 4, "n6": 6}[key]
            if total >= max(5, c["seats"] // 2):
                await self._finish(c, "held", f"تمام، الطاولة إلكم 👌 بنخليها إلكم لحد ما يوصلوا.")
                self.stats["held_for_group"] += 1
            else:
                alt = self._fit(total, c["table"]) or c["suggest"]
                c["suggest"] = alt
                c["suggest_seats"] = next((t.get("seats") for t in self.data.get_tables() if t["table_id"] == alt), None)
                c["step"] = "offer"
                self._say(c, "waiter", f"لـ{total} أشخاص في {alt} ({c['suggest_seats']} كراسي) جاهزة ونظيفة. نقعدكم هناك؟")
                c["options"] = [{"key": "move", "label": f"👍 ماشي، ع {alt}"}, {"key": "stay", "label": "🙏 بنضل هون"}]
        elif c["step"] == "offer" and key == "move":
            await self._move(c)
        elif c["step"] == "offer" and key == "stay":
            if busy:
                await self._finish(c, "stay_busy", "ولا يهمك 🙏 بس إذا إجت مجموعة كبيرة ممكن نرجعلك نطلب منك تنقل، "
                                                    "وبنعطيك ضيافة على حسابنا لو صار هيك.")
            else:
                await self._finish(c, "stay", "ولا يهمك، خليك مرتاح 😊 الكافيه هادي هلأ.")
            self.stats["stayed"] += 1
        return c

    def _busy(self):
        d = self.day
        if not d:
            return False
        waiting = [w for w in d.host.waitlist.values() if w["status"] == "waiting"] if getattr(d, "host", None) else []
        tables = self.data.get_tables()
        occ = sum(1 for t in tables if t.get("guests")) / max(1, len(tables))
        return bool(waiting) or occ >= 0.7

    def _fit(self, guests, exclude):
        held = self.day.host.held_tables(self.day.clock) if self.day and getattr(self.day, "host", None) else {}
        free = [t for t in self.data.get_tables() if t["state"] == "Clean" and not t.get("guests")
                and t["table_id"] != exclude and t["table_id"] not in held
                and t["table_id"] not in (self.day.parties if self.day else {}) and (t.get("seats") or 2) >= guests]
        free.sort(key=lambda t: t.get("seats") or 2)
        return free[0]["table_id"] if free else None

    async def _move(self, c):
        old, new = c["table"], c["suggest"]
        t_new = next((t for t in self.data.get_tables() if t["table_id"] == new), None)
        if not t_new or t_new.get("guests") or t_new["state"] != "Clean":
            alt = self._fit(c["guests"], old)
            if not alt:
                await self._finish(c, "stay", "آسفين، انشغلت الطاولة هلأ 🙏 خليك مرتاح هون.")
                return
            new = c["suggest"] = alt
        d = self.day
        party = d.parties.pop(old, None) if d else None
        old_t = next((t for t in self.data.get_tables() if t["table_id"] == old), {})
        try:
            self.data.guests_left(old, by="seating")
            self.data.set_table_state(old, "Clean", by="seating (ما استعملوها)")
        except Exception:
            pass
        self.data.seat_guests(new, c["guests"], (party or {}).get("persona", {}).get("needs") or old_t.get("guest_needs") or [],
                              (party or {}).get("persona", {}).get("id", ""))
        if d is not None and party is not None:
            d.parties[new] = party
        c["moved_to"] = new
        self.stats["moved"] += 1
        for fn in self.on_move:
            try:
                fn(old, new)
            except Exception:
                pass
        if self.to_unity:
            await self.to_unity({"type": "agent_action", "action": "relocate_guest", "table": old, "to_table": new,
                                 "staff_id": c["staff"], "guests": c["guests"],
                                 "command_id": getattr(d, "cmd_id", None), "note_ar": f"نقل الضيف من {old} إلى {new}"})
        await self._finish(c, "moved", f"تفضّل معي ع {new} 🙌 وبس تقعد امسح ملصق الـNFC عالطاولة للمنيو.")

    async def _finish(self, c, result, text):
        self._say(c, "waiter", text)
        c["status"], c["step"], c["result"], c["options"] = "done", "done", result, []
        if self.to_unity and result != "moved":        # the waiter goes back to work (relocate ends the talk itself)
            await self.to_unity({"type": "agent_action", "action": "end_talk", "table": c["table"], "staff_id": c["staff"],
                                 "command_id": getattr(self.day, "cmd_id", None)})
        if self.react:
            res_ar = {"moved": f"انتقل لـ{c.get('moved_to')}", "held": "الطاولة انحجزت للمجموعة الجاية",
                      "stay": "ضل على نفس الطاولة", "stay_busy": "ضل (والوكيل نبّهه إنه ممكن ينطلب ينقل)"}[result]
            await self.react(getattr(self.day, "cmd_id", None), "seating_dialog", c["table"],
                             f"💬 محادثة الطاولة {c['table']}: {res_ar}",
                             [f"{'🧑‍🍳' if m['who'] == 'waiter' else '🙋'} {m['text']}" for m in c["messages"]][-4:],
                             "ok", "shift_agent", ("tables", "audit"))

    # ---------- a simulated guest answers like a person would ----------
    def auto_answer(self, c, rng):
        if c["step"] == "ask":
            return "alone" if rng.random() < 0.75 else "more"
        if c["step"] == "how_many":
            return rng.choice(["n2", "n4", "n6"])
        if c["step"] == "offer":
            return "move" if rng.random() < 0.8 else "stay"
        return None
