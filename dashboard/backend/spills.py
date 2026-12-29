"""Spills: a real safety event the agent watches, decides on, acts on and checks, start to end.

Life of one spill (SP-n):
  happens   a guest knocks a cup, a child bumps the table, a waiter trips (random during the day, or a judge button)
            -> Unity gets {"type":"spawn_spill", ...} and shows the puddle where it happened (table top or floor)
  detected  by the cameras (tables YOLO class "spill" -> table state Spill Alert) when they are live,
            otherwise the nearest staff member reports it a moment later
  decided   the agent ranks it first (slip risk), picks the nearest free hall staff member, sizes the job
  acted     watch card + Unity agent_action "clean_spill" (mop) and "place_wet_sign", lamp turns red,
            nearby staff told, the guest's spilled drink is remade free when it was theirs
  verified  the cameras no longer see the puddle (or the staff member closes the card) -> table back to its state,
            sign removed a few minutes later when the floor is dry. Everything is logged for the shift report.
"""
import math
import time

SIZES = {"small": ("صغير", 2.0), "medium": ("متوسط", 3.5), "large": ("كبير", 5.5)}   # cleaning minutes
CAUSES = [("guest_knock", "زبون دفش الكاسة بإيده", 5), ("child", "ولد صغير خبط بالطاولة", 2),
          ("waiter_trip", "النادل تعثّر وهو بوصّل الطلب", 1), ("chair", "زبون سحب الكرسي وانكب المشروب", 2)]
SPOTS = {"table": "على الطاولة", "floor": "على الأرض جنب الطاولة"}
RATE_PER_TABLE_MIN = 0.0009          # ~2-4 spills a normal day
MIN_GAP_MIN = 40
SCENE_WAIT_S = 90                    # real seconds to wait for the 3D staff member to finish mopping


class Spills:
    def __init__(self, day):
        self.day = day
        self.items = {}
        self.seq = 0
        self.last_at = -999

    def reset(self):
        self.items, self.last_at = {}, -999

    def active(self, table=None):
        return [s for s in self.items.values() if s["status"] not in ("closed",) and (not table or s["table"] == table)]

    # ------------------------------------------------------------ happen
    async def happen(self, table, cause=None, size=None, spot=None, by="sim"):
        d = self.day
        if self.active(table):
            return None
        rng = d.rng
        cause = cause or rng.choices([c[0] for c in CAUSES], [c[2] for c in CAUSES])[0]
        size = size or rng.choices(list(SIZES), [5, 4, 1])[0]
        spot = spot or ("floor" if cause == "waiter_trip" or rng.random() < 0.45 else "table")
        p = d.parties.get(table) or {}
        drink = None
        oid = p.get("order_id")
        if oid:
            try:
                o = next((o for o in d.data.get_orders() if o["order_id"] == oid), None)
                drinks = [l for l in (o or {}).get("items", []) if not l.get("auto")]
                drink = drinks[0] if drinks else None
            except Exception:
                drink = None
        self.seq += 1
        sid = f"SP-{self.seq}"
        s = {"id": sid, "table": table, "cause": cause, "cause_ar": next(c[1] for c in CAUSES if c[0] == cause),
             "size": size, "size_ar": SIZES[size][0], "spot": spot, "spot_ar": SPOTS[spot],
             "liquid_ar": (drink or {}).get("name_ar") or (drink or {}).get("name_en") or "مشروب",
             "item_code": (drink or {}).get("item_code"), "guests": bool(p), "status": "happened",
             "at": d.clock, "detected_at": None, "detected_by": None, "staff": None, "cleaned_at": None,
             "verified_by": None, "sign": False, "steps": [], "by": by}
        self.items[sid] = s
        self.last_at = d.clock
        d.stats["spills"] = d.stats.get("spills", 0) + 1
        await d.to_unity({"type": "spawn_spill", "spill_id": sid, "table": table, "spot": spot, "size": size,
                          "liquid": "coffee" if "قهوة" in s["liquid_ar"] or "لاتيه" in s["liquid_ar"] else "drink"})
        # the cameras usually see it within a few seconds; with no cameras the staff notice it a bit later
        delay = d.rng.uniform(0.2, 0.6) if d.vision_live() else d.rng.uniform(0.6, 1.5)
        d.later(delay, self._detect_fallback, sid)
        return s

    async def _detect_fallback(self, sid):
        s = self.items.get(sid)
        if not s or s["status"] != "happened":
            return
        d = self.day
        t = d.tables().get(s["table"])
        if d.vision_live() and getattr(d, "vision_covers", None) and d.vision_covers(s["table"]):
            # the cameras are watching this table: give them a little longer before a person reports it
            if d.clock - s["at"] < 1.5:
                d.later(0.5, self._detect_fallback, sid)
                return
        if t and t["state"] != "Spill Alert":
            try:
                d.data.set_table_state(s["table"], "Spill Alert", by="staff report")
            except Exception:
                pass
        await self.detected(s["table"], by="staff")

    # ------------------------------------------------------------ detected -> decide -> act
    async def detected(self, table, by="camera"):
        s = next((x for x in self.active(table) if x["status"] == "happened"), None)
        if s is None:
            if self.active(table):
                return None
            # a puddle nobody simulated (Unity scene, a judge, the camera): still a spill to handle
            s = await self.happen(table, by=by)
            if s is None:
                return None
        return await self._handle(s, by)

    async def floor(self, p, by="camera"):
        """Unity: a puddle on the floor (aisle, counter, entrance), no table. Same decision, keyed by Unity's id."""
        d = self.day
        sid = str(p.get("spill_id") or "")
        if not sid or (sid in self.items and self.items[sid]["status"] != "closed"):
            return None
        area_ar = {"aisle": "بالممر", "counter": "عند الكاونتر", "entrance": "عند المدخل"}.get(p.get("area"), "عالأرض")
        size = "large" if p.get("severity") == "high" else "medium"
        s = {"id": sid, "table": None, "where": p.get("location_ar") or area_ar, "area": p.get("area"),
             "cause": "floor", "cause_ar": "مشروب انكب عالأرض", "size": size, "size_ar": SIZES[size][0],
             "spot": "floor", "spot_ar": p.get("location_ar") or area_ar,
             "liquid_ar": "قهوة" if "coffee" in str(p.get("object") or "") else "سائل", "item_code": None, "guests": False,
             "status": "happened", "at": d.clock, "detected_at": None, "detected_by": None, "staff": None,
             "cleaned_at": None, "verified_by": None, "sign": False, "steps": [], "by": "unity",
             "camera": p.get("camera"), "unity": True}
        self.items[sid] = s
        d.stats["spills"] = d.stats.get("spills", 0) + 1
        return await self._handle(s, by)

    async def started(self, spill_id, staff):
        s = self.items.get(str(spill_id or ""))
        if s and s["status"] == "handling":
            s["steps"].append({"clock_min": self.day.clock, "what": "started", "by": staff})
            if staff and staff != s["staff"]:
                s["staff"] = staff

    async def cleaned_id(self, spill_id, staff=None):
        s = self.items.get(str(spill_id or ""))
        if not s or s["status"] != "handling":
            return None
        if staff:
            s["staff"] = staff
        return await self._finish(s, "staff")

    async def _handle(self, s, by):
        d = self.day
        table = s["table"]
        label = table or s.get("where") or "الأرض"
        m = d.clock
        s.update(status="handling", detected_at=m, detected_by=by, handled_ts=time.time())
        if table:
            d.observed[table] = ["Spill Alert", m, True]      # the fixed floor rule leaves it to us
        seen = {"camera": "📷 الكاميرا شافت بقعة", "staff": "🧑‍🍳 موظف القاعة بلّغ عن بقعة"}.get(by, "📷 الكاميرا شافت بقعة")
        staff = d.pick_hall(table) if table else (d.free_staff() or d.hall_staff() or [None])[0]
        s["staff"] = staff
        mins = SIZES[s["size"]][1] * d.rng.uniform(0.85, 1.25)
        if staff:
            d.staff_busy[staff] = (m + mins, "spill:" + (table or s["id"]))
        s["steps"].append({"clock_min": m, "what": "detected", "by": by})
        await d.agent(f"انسكاب {s['size_ar']} {('على ' + table) if table else label}", [
            f"{seen} {s['spot_ar']} ({s['liquid_ar']}) · السبب: {s['cause_ar']}",
            "⚠️ خطر انزلاق: صار أول شي بالأولوية",
            f"🧹 {staff or 'أقرب موظف'} رايح بالممسحة · المتوقع {mins:.0f} د"],
            "warn", table, "clean_spill", staff_id=staff, spill_id=s["id"], spot=s["spot"], size=s["size"],
            tools=["mop", "wet_floor_sign"], **({"area": s.get("area")} if not table else {}))
        if s["spot"] == "floor" or s["size"] != "small":
            s["sign"] = True
            await d.agent(f"لافتة أرض مبلولة {('عند ' + table) if table else label}", ["🟨 الأرض مبلولة: لافتة تحذير لحد ما تنشف",
                                                           "🚶 الموظفين بيمشوا من الممر الثاني لحد ما تخلص"],
                          "info", table, "place_wet_sign", staff_id=staff, spill_id=s["id"])
        if s["guests"] and s["item_code"] and s["cause"] != "chair":
            # their drink is gone: a fresh one, free, without asking anyone (small, within the agent's limit)
            await d.agent(f"مشروب بديل لـ {table}", [f"☕ {s['liquid_ar']} انكب: الوكيل طلب من البار يعمل واحد جديد ببلاش",
                                                     "تعويض صغير ضمن صلاحية الوكيل، ما بحتاج موافقة"],
                          "ok", table, "remake_free", item_code=s["item_code"], staff_id="K1")
            d.stats["remakes"] = d.stats.get("remakes", 0) + 1
            if d.pantry:
                try:
                    lost = d.pantry.waste_items([{"item_code": s["item_code"], "qty": 1}], f"انسكاب على {table}")
                    d.stats["waste_jod"] = round(d.stats["waste_jod"] + lost, 3)
                except Exception:
                    pass
        if d.watches:
            others = [x for x in d.hall_staff() if x != staff]
            for x in others[:2]:
                d.watches.notify(x, "امشِ من الممر الثاني لحد ما تنشف", f"⚠️ أرض مبلولة {('عند ' + table) if table else label}")
        d.later(mins, self._clean_done, s["id"])
        return s

    # ------------------------------------------------------------ verify
    async def _clean_done(self, sid, tries=0):
        s = self.items.get(sid)
        if not s or s["status"] != "handling":
            return
        d = self.day
        if s.get("unity") and tries < 2:              # the 3D staff member is still mopping: Unity tells us when done
            d.later(2, self._clean_done, sid, tries + 1)
            return
        sc = (getattr(d, "scene", None) or {}).get(s["table"]) if s["table"] else None
        if sc and sc[0] == "Spill Alert" and time.time() - sc[2] <= 15 and time.time() - s["handled_ts"] < SCENE_WAIT_S:
            # the puddle is still there in the 3D café: closing now made the cameras report the same one as a new spill.
            # Unity's spill_cleaned closes it.
            d.later(1.5, self._clean_done, sid, tries)
            return
        vis = getattr(d, "vision_table", None)
        still = bool(vis and s["table"] and (vis(s["table"]) or {}).get("spill"))
        if still and tries < 3:
            await d.agent(f"{s['table']}: البقعة لسا موجودة", ["📷 الكاميرا لسا شايفة الانسكاب بعد التنظيف",
                                                              f"🔁 الوكيل رجّع {s['staff'] or 'الموظف'} يكمّل"],
                          "warn", s["table"], "clean_spill", staff_id=s["staff"], spill_id=sid, retry=True)
            d.later(1.5, self._clean_done, sid, tries + 1)
            return
        await self._finish(s, "camera" if vis and d.vision_live() and s["table"] else "staff")

    async def cleaned(self, table, by="staff"):
        s = next((x for x in self.active(table) if x["status"] == "handling"), None)
        if s is None:
            return None
        return await self._finish(s, by)

    async def _finish(self, s, by):
        d = self.day
        table = s["table"]
        label = table or s.get("where") or "الأرض"
        m = d.clock
        s.update(status="drying" if s["sign"] else "closed", cleaned_at=m, verified_by=by)
        back = "Occupied" if table in d.parties else "Clean"
        t = d.tables().get(table) if table else None
        if t and t["state"] == "Spill Alert":
            try:
                d.data.set_table_state(table, back, by=f"spill cleaned ({by})")
            except Exception:
                pass
        d.stats["cleanings"] += 1
        d.credit(s["staff"], "cleanings", table)
        took = m - (s["detected_at"] or s["at"])
        await d.agent(f"{label}: الانسكاب انحل ✓", [
            ("📷 الكاميرا تأكدت إنه البقعة راحت" if by == "camera" else f"✅ {s['staff'] or 'الموظف'} أكّد عالساعة إنه نظّف"),
            f"⏱️ من الاكتشاف للتنظيف {took:.0f} د" + (f" · الطاولة رجعت {'عليها زباين' if back == 'Occupied' else 'نظيفة'}" if table else "")],
            "ok", table, None)
        if s["sign"]:
            d.later(d.rng.uniform(3, 6), self._dry, s["id"])
        return s

    async def _dry(self, sid):
        s = self.items.get(sid)
        if not s or s["status"] != "drying":
            return
        s["status"] = "closed"
        await self.day.agent(f"شيل لافتة {s['table'] or s.get('where') or ''}", ["🟩 الأرض نشفت: الوكيل طلب شيل اللافتة"], "info", s["table"],
                             "remove_wet_sign", staff_id=s["staff"], spill_id=sid)

    # ------------------------------------------------------------ every sim minute
    async def tick(self, m):
        d = self.day
        tables = d.tables()
        for tid, t in tables.items():                  # a Spill Alert from the cameras / Unity / a judge
            if t["state"] == "Spill Alert" and not any(x["status"] == "handling" for x in self.active(tid)):
                await self.detected(tid, by="camera" if d.vision_live() else "staff")
        if d.mode != "demo":
            return
        if m - self.last_at < MIN_GAP_MIN or self.active() or "wind_down" in getattr(d, "closing_done", set()):
            return
        busy = [tid for tid in d.parties if tables.get(tid, {}).get("state") == "Occupied"]
        if busy and d.rng.random() < 1 - math.pow(1 - RATE_PER_TABLE_MIN, len(busy)):
            await self.happen(d.rng.choice(busy))

    def view(self):
        return {"active": [dict(s) for s in self.active()], "today": len(self.items),
                "recent": sorted(self.items.values(), key=lambda s: -s["at"])[:8]}
