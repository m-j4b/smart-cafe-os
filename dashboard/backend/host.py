"""Front-of-house: reservations, the waiting list with its table pager, and staff breaks.

This module only keeps the state and does the bookkeeping. The DECISIONS (confirm a booking, which table, seat
which waiting group, approve or postpone a break) are taken by the shift agent (brain.py) with its own rules.
No real names or phone numbers: a booking has a code (R-12) and a party size, a waiting group a pager (P-07).
"""
from datetime import datetime

VISIT_MIN = 55                 # average visit, used for wait estimates
HOLD_BEFORE_MIN = 15           # a booked table is held this long before the time
NO_SHOW_GRACE_MIN = 15
WAIT_GIVE_UP_MIN = 25          # a waiting group leaves after this long

STAFF = [   # id, role, Arabic label (identity = uniform, never faces)
    ("C", "cashier", "الكاشير"), ("H1", "hall", "صالة 1"), ("H2", "hall", "صالة 2"), ("H3", "hall", "صالة 3"),
    ("K1", "kitchen", "باريستا"), ("K2", "kitchen", "مطبخ"),
]


# what each staff member did today (shown live and in the end-of-day report; for thanks, never punishment)
WORK = ("prepared", "delivered", "orders_taken", "cleanings", "bills", "calls", "duties", "remakes")
WORK_AR = {"prepared": "حضّر", "delivered": "نزّل طلب", "orders_taken": "أخذ طلب", "cleanings": "نظّف طاولة",
           "bills": "حساب", "calls": "رد على نداء", "duties": "مهمة", "remakes": "إعادة تحضير"}


def hhmm(m):
    m = int(m)
    return f"{m // 60:02d}:{m % 60:02d}"


def parse_hhmm(s):
    h, m = str(s).split(":")
    return int(h) * 60 + int(m)


def _now():
    return datetime.now().isoformat(timespec="seconds")


class Host:
    def __init__(self):
        self.vision = None          # staff_vision.StaffVision: the cameras decide who did the work
        self.reset()

    def credit(self, sid, kind, table=None, n=1):
        """The system's own record (POS / kitchen screen). The board counts what the cameras confirm."""
        s = self.staff.get(sid)
        if s and kind in s["sys"]:
            s["sys"][kind] += n
        if self.vision is not None:
            self.vision.attribute(sid, kind, table, n)

    def vision_credit(self, sid, kind, table=None, n=1):
        s = self.staff.get(sid)
        if not s:
            return
        if kind == "tables":
            if table:
                s["tables"].append(table)
            return
        if kind in s["work"]:
            s["work"][kind] += n

    def head(self, sid):
        b = next((x for x in self.board() if x["id"] == sid), None)
        return b["head_ar"] if b else ""

    def board(self):
        """Per staff member: the headline number (barista: drinks made; hall: orders delivered) + the rest."""
        out = []
        for s in self.staff.values():
            w = s["work"]
            if s["role"] == "kitchen":
                head, head_ar = w["prepared"], ("☕" if s["id"] == "K1" else "🍳") + f" {w['prepared']}"
            elif s["role"] == "cashier":
                head, head_ar = w["bills"] + w["orders_taken"], f"💳 {w['bills'] + w['orders_taken']}"
            else:
                head, head_ar = w["delivered"], f"🍽️ {w['delivered']} · 🪑 {len(s['tables'])}"
            out.append({"id": s["id"], "role": s["role"], "label_ar": s["label_ar"], "status": s["status"],
                        "head": head, "head_ar": head_ar, "tables_served": len(s["tables"]), **w,
                        "system": dict(s["sys"]), "source": "camera"})
        return out

    def reset(self):
        if getattr(self, "vision", None) is not None:
            self.vision.reset()
        self.reservations = {}      # R-n -> booking
        self.waitlist = {}          # W-n -> waiting group
        self.staff = {sid: {"id": sid, "role": role, "label_ar": lab, "status": "working", "since_min": 7 * 60,
                            "last_break_end": None, "breaks": 0, "request": None, "break_until": None, "history": [],
                            "work": {k: 0 for k in WORK}, "sys": {k: 0 for k in WORK}, "tables": []}
                      for sid, role, lab in STAFF}
        self._r = self._w = 0
        self._pager = 0
        self.stats = {"bookings": 0, "confirmed": 0, "declined": 0, "no_show": 0, "seated_booked": 0,
                      "waited": 0, "seated_from_wait": 0, "gave_up": 0, "wait_minutes": [],
                      "break_requests": 0, "breaks_approved": 0, "breaks_deferred": 0}

    # ---------------- reservations ----------------
    def book(self, guests, at_min, needs=None, by="phone", clock=None):
        self._r += 1
        rid = f"R-{self._r:02d}"
        r = {"id": rid, "guests": int(guests), "at_min": int(at_min), "at": hhmm(at_min), "needs": list(needs or []),
             "status": "requested", "table": None, "by": by, "created_at": _now(), "created_clock": clock,
             "decision_ar": None, "arrived_min": None}
        self.reservations[rid] = r
        self.stats["bookings"] += 1
        return r

    def held_tables(self, clock):
        """Tables kept for a confirmed booking that starts within HOLD_BEFORE_MIN (or has started, guests not here yet)."""
        out = {}
        for r in self.reservations.values():
            if r["status"] in ("confirmed", "holding") and r["table"] and r["at_min"] - HOLD_BEFORE_MIN <= clock:
                out[r["table"]] = r["id"]
        return out

    def booked_soon(self, table, clock, window=75):
        return any(r["table"] == table and r["status"] in ("confirmed", "holding")
                   and -NO_SHOW_GRACE_MIN <= r["at_min"] - clock <= window for r in self.reservations.values())

    def table_conflicts(self, table, at_min, ignore=None):
        return any(r["id"] != ignore and r["table"] == table and r["status"] in ("confirmed", "holding", "seated")
                   and abs(r["at_min"] - at_min) < 90 for r in self.reservations.values())

    # ---------------- waiting list (table pager) ----------------
    def join_wait(self, guests, clock, needs=None, group_id=None, source="door"):
        self._w += 1
        self._pager = self._pager % 20 + 1
        wid = f"W-{self._w:02d}"
        w = {"id": wid, "pager": f"P-{self._pager:02d}", "guests": int(guests), "needs": list(needs or []),
             "joined_min": clock, "joined": hhmm(clock), "status": "waiting", "table": None, "eta_min": None,
             "group_id": group_id, "source": source, "buzzed_at": None, "created_at": _now()}
        self.waitlist[wid] = w
        self.stats["waited"] += 1
        return w

    def waiting(self):
        return sorted((w for w in self.waitlist.values() if w["status"] == "waiting"), key=lambda w: w["joined_min"])

    def by_group(self, group_id):
        return next((w for w in self.waitlist.values() if group_id and w.get("group_id") == group_id), None)

    def estimate_wait(self, tables, parties, clock, guests):
        """Minutes until a fitting table should free up: from how long each fitting party has been seated."""
        best = None
        for tid, t in tables.items():
            if (t.get("seats") or 2) < guests:
                continue
            if t["state"] == "Needs Cleaning":
                est = 3
            elif t["state"] in ("Clean",) and not t.get("guests"):
                est = 0
            else:
                p = parties.get(tid)
                seated = p["seated"] if p else clock - 20
                est = max(5, VISIT_MIN - (clock - seated)) + 3
            best = est if best is None else min(best, est)
        return int(best if best is not None else 30)

    # ---------------- staff breaks ----------------
    def request_break(self, sid, clock, reason="", by="staff"):
        s = self.staff.get(sid)
        if not s or s["status"] in ("on_break", "requested"):
            return None
        s["status"] = "requested"
        s["request"] = {"at_min": clock, "at": hhmm(clock), "reason": reason or "استراحة", "by": by, "deferrals": 0,
                        "next_check": clock}
        self.stats["break_requests"] += 1
        return s

    def worked_min(self, s, clock):
        return clock - (s["last_break_end"] if s["last_break_end"] is not None else s["since_min"])

    def start_break(self, sid, clock, minutes, decision_ar):
        s = self.staff[sid]
        s.update(status="on_break", break_until=clock + minutes, request=None)
        s["breaks"] += 1
        s["history"].append({"at": hhmm(clock), "minutes": minutes, "decision_ar": decision_ar})
        self.stats["breaks_approved"] += 1
        return s

    def defer_break(self, sid, clock, until_min, decision_ar):
        s = self.staff[sid]
        s["request"]["deferrals"] += 1
        s["request"]["next_check"] = until_min
        s["request"]["decision_ar"] = decision_ar
        self.stats["breaks_deferred"] += 1
        return s

    def end_break(self, sid, clock):
        s = self.staff.get(sid)
        if not s or s["status"] != "on_break":
            return None
        s.update(status="working", break_until=None, last_break_end=clock)
        return s

    def on_shift(self, role):
        return [s for s in self.staff.values() if s["role"] == role and s["status"] != "on_break"]

    def state(self, clock=None):
        return {"reservations": sorted(self.reservations.values(), key=lambda r: r["at_min"]),
                "waitlist": sorted(self.waitlist.values(), key=lambda w: w["joined_min"], reverse=True)[:20],
                "staff": list(self.staff.values()), "board": self.board(), "stats": {k: v for k, v in self.stats.items() if k != "wait_minutes"},
                "avg_wait_min": round(sum(self.stats["wait_minutes"]) / len(self.stats["wait_minutes"]), 1)
                if self.stats["wait_minutes"] else None,
                "held": self.held_tables(clock) if clock is not None else {}}
