"""Table lamps: one small lamp on every table that shows the table's status to staff and guests.

The lamp is the café's shared signal, decided by the system (not by hand): every second the controller reads the
table (cameras / staff), the staff cards (call, bill), the bar (order ready), the host (booking held, waiting
group paged to this table) and open service problems, picks the most urgent status and sends it to
  * Unity (the 3D lamp on the table):      {"type":"table_lamp","table":"T5","state":"call","rgb":[0,200,255],"pattern":"blink"}
  * the Arduino (one RGB LED per table):   L,5,0,200,255,1\n   (see arduino/table_lamps/README.md)
  * the dashboard (floor map + lamp strip): GET /api/lamps
The table pager tells a waiting group "your table is the one with the blinking blue lamp".

Env: CAFE_ARDUINO_PORT (e.g. COM5 or /dev/ttyUSB0), CAFE_ARDUINO_BAUD (default 115200). pyserial is optional.
"""
import os
import threading
import time

# Few colours, each with one meaning a guest or a waiter learns in a second (the reason stays in "ar"/"why"):
#   green = free and clean · soft white = guests seated, all fine · blue = this table needs a staff member
#   yellow = needs cleaning · purple = reserved / waiting group · red = problem (spill, lost item, wrong order) · off = closed
# key: (Arabic, rgb, pattern, priority). pattern: solid | blink (1 Hz) | fast (3 Hz) | pulse (breathing)
RED, BLUE, YELLOW, PURPLE, WHITE, GREEN = (255, 0, 0), (0, 110, 255), (255, 190, 0), (150, 0, 255), (90, 80, 60), (0, 200, 60)
STATES = {
    "spill":      ("انسكاب: الموظف جاي بالممسحة", RED, "fast", 100),
    "problem":    ("مشكلة بالطلب: الوكيل بيعالجها", RED, "blink", 90),
    "call":       ("محتاجة موظف: الزبون نادى", BLUE, "blink", 80),
    "bill":       ("محتاجة موظف: بدهم الحساب", BLUE, "blink", 75),
    "lost":       ("غرض منسي على الطاولة", RED, "blink", 70),
    "ready":      ("محتاجة موظف: الطلب جاهز للتسليم", BLUE, "blink", 60),
    "dirty":      ("بدها تنظيف", YELLOW, "solid", 50),
    "paged":      ("محجوزة للمجموعة اللي رنّ بيجرها", PURPLE, "blink", 45),
    "reserved":   ("محجوزة", PURPLE, "solid", 40),
    "occupied":   ("عليها زباين وكل شي تمام", WHITE, "solid", 20),
    "free":       ("فاضية ونظيفة", GREEN, "solid", 10),
    "off":        ("الكافيه مسكّر", (0, 0, 0), "solid", 0),
}
# the legend people see: one line per colour
# Same 7 states, names and order as the floor map (frontend/floormap.js STATUS), so map and lamp always agree.
GROUPS = [("free", "أخضر", "متاحة"), ("occupied", "أبيض خافت", "مشغولة"),
          ("call", "أزرق بيومض", "تحتاج موظف (نداء، حساب، طلب جاهز)"), ("dirty", "أصفر", "تحتاج تنظيف"),
          ("reserved", "بنفسجي", "محجوزة (حجز أو بانتظار مجموعة)"), ("spill", "أحمر بيومض", "مشكلة (انسكاب، غرض منسي، طلب غلط)"),
          ("off", "طافية", "مسكّرة")]
HOLD_S = 4.0          # a lamp keeps a state at least this long before it drops to a calmer one (no flicker)
PATTERN_CODE = {"solid": 0, "blink": 1, "fast": 2, "pulse": 3}


def hexrgb(rgb):
    return "#%02x%02x%02x" % tuple(rgb)


# On a screen the LED's dim white (90,80,60) looks brown; screens show the same colour the floor map uses.
SCREEN_HEX = {"occupied": "#e6dcc3"}


def screen_hex(key):
    return SCREEN_HEX.get(key) or hexrgb(STATES[key][1])


def legend():
    return [{"state": k, "color_ar": c, "ar": f"{c}: {txt}", "hex": screen_hex(k), "pattern": "solid"} for k, c, txt in GROUPS]


class Arduino:
    """Keeps one serial line open; reconnects; never blocks the café if the board is missing."""

    def __init__(self):
        self.port = os.getenv("CAFE_ARDUINO_PORT", "").strip()
        self.baud = int(os.getenv("CAFE_ARDUINO_BAUD", "115200"))
        self.ser, self.error, self.hello, self.sent = None, "", "", 0
        self.next_try, self.fresh = 0.0, False      # retry a missing board every 5 s; fresh = just (re)connected
        self.lock = threading.Lock()

    @property
    def enabled(self):
        return bool(self.port)

    def _open(self):
        if self.ser or not self.port or time.time() < self.next_try:
            return self.ser
        self.next_try = time.time() + 5
        try:
            import serial  # pyserial
            self.ser = serial.Serial(self.port, self.baud, timeout=0.2)
            time.sleep(2)                          # the board resets when the port opens
            self.hello = (self.ser.readline() or b"").decode(errors="ignore").strip()
            self.error, self.fresh = "", True
        except Exception as e:                     # no board / no pyserial: the café keeps working
            self.ser, self.error = None, str(e)[:120]
        return self.ser

    def send(self, line):
        if not self.port:
            return False
        with self.lock:
            s = self._open()
            if not s:
                return False
            try:
                s.write((line + "\n").encode())
                self.sent += 1
                return True
            except Exception as e:
                self.error, self.ser = str(e)[:120], None
                return False

    def status(self):
        return {"enabled": self.enabled, "port": self.port or None, "connected": bool(self.ser),
                "board": self.hello or None, "error": self.error or None, "lines_sent": self.sent}


class Lamps:
    def __init__(self, data, desk, day=None):
        self.data, self.desk, self.day = data, desk, day
        self.to_unity = None
        self.on_change = None
        self.arduino = Arduino()
        self.current = {}          # table -> lamp
        self.override = {}         # table -> (state, until_ts): a judge "lamp test" / agent escalation
        self.changes = 0

    @staticmethod
    def index(table):
        digits = "".join(ch for ch in str(table) if ch.isdigit())
        return int(digits) if digits else 0

    def compute(self):
        tables = self.data.get_tables()
        alerts = {}
        for a in self.desk.list("open") if self.desk else []:
            if a.get("table_id"):
                alerts.setdefault(a["table_id"], set()).add(a["kind"])
        d = self.day
        held, paged, problems = {}, {}, set()
        if d is not None and getattr(d, "host", None):
            clock = d.clock
            held = d.host.held_tables(clock)
            paged = {w["table"]: w["pager"] for w in d.host.waitlist.values() if w["status"] == "called" and w.get("table")}
            problems = {i["table"] for i in (d.open_incidents() if hasattr(d, "open_incidents") else [])}
        closed = d is not None and not getattr(d, "running", True)
        now = time.time()
        out = {}
        for t in tables:
            tid, st = t["table_id"], t["state"]
            o = t.get("active_order") or {}
            k = alerts.get(tid, set())
            cand = ["free"]
            if t.get("guests") or st == "Occupied":
                cand.append("occupied")
            if tid in held:
                cand.append("reserved")
            if tid in paged:
                cand.append("paged")
            if st == "Needs Cleaning":
                cand.append("dirty")
            if o.get("prep_status") == "ready" and o.get("status") == "approved":
                cand.append("ready")
            if st == "Left Behind":
                cand.append("lost")
            if "bill_requested" in k:
                cand.append("bill")
            if "call_staff" in k:
                cand.append("call")
            if tid in problems and (t.get("guests") or st == "Occupied"):   # a wrong order only matters while they're here
                cand.append("problem")
            if st == "Spill Alert":
                cand.append("spill")
            key = max(cand, key=lambda c: STATES[c][3])
            if closed:                          # café closed: every lamp is off (a lamp test still shows)
                key = "off"
            ov = self.override.get(tid)
            if ov and ov[1] > now and (len(ov) < 3 or (not closed and STATES[ov[0]][3] > STATES[key][3])):
                key = ov[0]          # a lamp test always shows; an agent escalation never hides a worse state
            ar, rgb, pat, _ = STATES[key]
            why = {"reserved": f"حجز {held.get(tid)}", "paged": f"بيجر {paged.get(tid)}"}.get(key, "")
            out[tid] = {"table": tid, "index": self.index(tid), "state": key, "ar": ar, "hex": screen_hex(key),
                        "rgb": list(rgb), "pattern": pat, "why": why, "test": bool(ov and ov[1] > now and len(ov) < 3),
                        "tstate": st, "guests": int(t.get("guests") or 0)}
        return out

    def tick(self):
        """Called every second: send only what changed."""
        new = self.compute()
        now = time.time()
        for tid, l in new.items():          # hold a more urgent state a few seconds: no flicker between colours
            old = self.current.get(tid)
            if old and not l["test"] and not old["test"] and old["state"] != l["state"] and l["state"] != "off" \
                    and STATES[l["state"]][3] < STATES[old["state"]][3] and now - old.get("since", now) < HOLD_S \
                    and old.get("tstate") == l.get("tstate"):     # the table itself changed: show it at once
                new[tid] = old
            elif not old or old["state"] != l["state"]:
                l["since"] = now
            else:
                l["since"] = old.get("since", now)
        changed = [l for tid, l in new.items() if (self.current.get(tid) or {}).get("state") != l["state"]
                   or (self.current.get(tid) or {}).get("test") != l["test"]]
        self.current = new
        if self.arduino.enabled and (self.arduino.fresh or self.arduino.ser is None):
            with self.arduino.lock:
                self.arduino._open()
            if self.arduino.fresh:              # board (re)connected: give it every table, not only changes
                self.arduino.fresh = False
                for l in new.values():
                    self.arduino.send(f"L,{l['index']},{l['rgb'][0]},{l['rgb'][1]},{l['rgb'][2]},{PATTERN_CODE[l['pattern']]}")
        for l in changed:
            self.changes += 1
            self.arduino.send(f"L,{l['index']},{l['rgb'][0]},{l['rgb'][1]},{l['rgb'][2]},{PATTERN_CODE[l['pattern']]}")
            if self.to_unity:
                self.to_unity({"type": "table_lamp", "table": l["table"], "state": l["state"], "rgb": l["rgb"],
                               "hex": l["hex"], "pattern": l["pattern"]})
        if changed and self.on_change:
            self.on_change(changed)
        return changed

    def resend_all(self):
        self.current = {}
        return self.tick()

    def test(self, table=None, state="call", seconds=8):
        if state not in STATES:
            raise KeyError(state)
        until = time.time() + seconds
        for t in ([table] if table else [x["table_id"] for x in self.data.get_tables()]):
            self.override[t] = (state, until)
        return self.tick()

    def lamp(self, table):
        return self.current.get(table) or self.compute().get(table)

    def view(self):
        cur = self.current or self.compute()
        link = None
        if getattr(self, "link_status", None):
            try:
                link = self.link_status()
            except Exception:
                link = None
        return {"lamps": sorted(cur.values(), key=lambda l: l["index"]), "legend": legend(),
                "arduino": self.arduino.status(), "changes": self.changes, "link": link}
