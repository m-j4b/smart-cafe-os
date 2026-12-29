"""Normal-day simulation for the Judges panel: a whole café day, open (07:00) to close (23:00).

Two layers:
  * Café life (Demo Mode only): guests arrive at the door, sit, order, eat, call the waiter, ask for the
    bill, leave, sometimes forget things. These are the same events Unity's CV cameras send, so they run
    through the very same pipeline (judges.handle_event -> adapter -> event bus -> dashboard).
  * The agent's management (always, also when Unity drives the scene): moves orders through the kitchen,
    dispatches staff to clean / deliver / answer calls / close bills, reminds the manager about orders
    waiting for approval, and drafts supplier deliveries when stock runs low. Each decision is shown on
    the panel and sent to Unity as {"type": "agent_action", ...} so the 3D staff can act it out.

These management rules are deterministic backend logic (fast and free); Claude is used for understanding
guest orders when the panel's agent switch is on and API keys exist.
Emergency scenarios can be started at any time; the day keeps running and reacts to what they change.
"""
import asyncio
import os
import math
import random
import time
from datetime import datetime

from . import behavior
from .footfall import WEEKDAYS_AR, Calendar, Footfall, arrival_curve
from .host import HOLD_BEFORE_MIN, NO_SHOW_GRACE_MIN, WAIT_GIVE_UP_MIN, Host

OPEN_MIN, CLOSE_MIN, LAST_SEAT_MIN = 7 * 60, 23 * 60, 22 * 60
LINK_CHECK = __import__('os').getenv('CAFE_LINK_CHECK', '1') == '1'
LAST_ORDER_MIN = 22 * 60 + 15        # "last orders": the agent tells every table and the staff
WIND_DOWN_MIN = 22 * 60 + 20         # tables still seated finish one by one before the doors close
JOURNEY_RATE = 0.15                  # "try it yourself": the clock slows to near real time while a guest is on screen
WATER_CODE = "water_still_std_cold"  # the bottle every table gets when it sits down (table-opening charge)
BASE_SIM_MIN_PER_S = 2.0            # at 1x a full day lasts 8 real minutes
# With the 3D café on, people really walk and sit in real seconds: a waiter's 10 s walk must not cost
# 20 café minutes. So the Unity clock runs slower (1x = 0.5 café-min a second, a full day ~32 real minutes).
UNITY_SIM_MIN_PER_S = float(__import__("os").getenv("CAFE_UNITY_SIM_MIN_PER_S", "0.5"))


def base_rate(mode):
    return UNITY_SIM_MIN_PER_S if mode == "unity" else BASE_SIM_MIN_PER_S
TICK_S = 0.5
SPEEDS = [1, 2, 5, 10, 20]
REVISIT_MIN = 20            # a table seen busy again this soon after "empty" = the same guests
RISKY_ACTIONS = {"clean_spill", "notify_manager", "assist_door", "purchase_order"}
VIRTUAL_MANAGER = "المدير الافتراضي"      # signs the routine purchase orders beside the agent (a person can decide first)
DEMO_MANAGER_APPROVES_AFTER = 15      # sim minutes a purchase-order draft waits before the simulated manager signs it
# guest groups per hour come from footfall.arrival_curve (hour x day of week)
PERSONA_WEIGHTS = {"regular": 35, "tourist": 15, "wheelchair_guest": 10, "family_nut_allergy": 15, "student_group": 10,
                   "_couple": 15}
DRINK_CATS = {"Hot Coffee", "Iced Coffee", "Blended & Frappe", "Tea & Hot Drinks", "Juices & Smoothies",
              "Cold Drinks & Refreshers", "Kids Corner"}


def hhmm(m):
    m = int(m)
    return f"{m // 60:02d}:{m % 60:02d}"


class DayEngine:
    def __init__(self, data, desk, personas, handle_event, react, to_dash, to_unity, spawn, agent_ready,
                 procurement=None, decisions=None):
        self.data, self.desk, self.personas = data, desk, personas
        self.procurement, self.decisions = procurement, decisions
        self.handle_event, self.react, self.to_dash, self.to_unity = handle_event, react, to_dash, to_unity
        self.spawn, self.agent_ready = spawn, agent_ready
        self.rng = random.Random()
        self.status_ = "idle"
        self.loop = None
        self.vision_live = lambda: False     # app.py: True while the cameras decide table states
        self.shift = None                    # app.py: ShiftAgent (goal-driven Claude agent); owns the floor when active
        self.on_finished = None              # judges.py: autopilot starts the next day
        self.turbo = False                   # "skip 10 working days": real days, no waiting
        self.watching = lambda: False        # judges.py: True while a dashboard / judges page is open
        self.human_orders = set()            # app.py: orders a real person placed (table page): never auto-signed
        self.last_books = None               # the books row of the last closed day
        self.journey_seat = lambda: None     # journey.py: the table where the live "try it yourself" guest sits
        self.scene = {}                      # table -> (state, guests, ts) as the Unity scene reports it
        self.calendar = Calendar()           # the simulated date: weekday drives the customer flow
        self.footfall = Footfall()           # every group that walks in (door camera), the agent learns peaks from it
        self.today = self.calendar.date
        self.curve = arrival_curve(self.today)
        self.crowd = 1.0                     # judges' "peak" button multiplies the flow
        self.host = Host()                   # reservations, waiting list (table pager), staff breaks
        self.pantry = None                   # app.py: real ingredient stock (pantry.py)
        self.recommend_blocked = lambda: set()   # app.py: items the menu must not suggest now
        self.watches = None                  # app.py: staff smartwatches (watch.py)
        self._fc_cache = {}
        self.reset()

    # ---------------- state ----------------
    def reset(self):
        self.clock = float(OPEN_MIN)
        self.speed = 2
        self.mode = "demo"
        self.cmd_id = None
        self.use_agent = False
        self.started_real = None
        self.parties = {}           # table -> party
        self._left_at = {}          # table -> café minute its last party left (camera flicker = same visit)
        self.orders = {}            # order_id -> {"seen", "approved", "start", "ready_at", "deliver_at", ...}
        self.stations = {"bar": [float(OPEN_MIN)], "kitchen": [float(OPEN_MIN)]}   # each worker: busy until (sim min)
        self.helpers = []           # (station, until_min): staff the agent moved to help a station
        self.observed = {}          # table -> (state, since_min, handled)
        self.alert_due = {}         # alert_id -> sim minute when staff closes it
        self.timers = []            # (due_min, fn, args)
        self.signing = set()        # purchase-order drafts the simulated manager will sign (demo)
        self.order_count = 0
        self.stats = {"groups": 0, "guests": 0, "orders": 0, "bills": 0, "calls": 0, "cleanings": 0,
                      "deliveries": 0, "turned_away": 0, "left_behind": 0, "reminders": 0,
                      "upsell_offered": 0, "upsell_accepted": 0, "upsell_jod": 0.0, "emergencies": 0,
                      "walkouts": 0, "chased": 0, "second_rounds": 0, "wait_min": [],
                      "waiter_orders": 0, "nfc_orders": 0, "nfc_addons": 0, "remakes": 0, "waste_jod": 0.0,
                      "wrong_orders": 0, "comp_count": 0, "comp_jod": 0.0, "complaints": 0, "duties": {},
                      "offer_sold": 0, "offer_jod": 0.0, "door_people": 0, "browsed_left": 0,
                      "batched": 0, "batch_saved_min": 0.0, "water": 0, "water_jod": 0.0, "closing_exits": 0,
                      "watch_reassigned": 0, "spills": 0}
        self.incidents = {}         # wrong orders the agent has to put right
        self.staff_busy = {}        # staff id -> (until_min, what): taking an order, a duty
        self.duties_last = {}       # duty kind -> sim minute it was last done
        self.last_delivery_min = None
        self.clearance = {}         # item_code -> end-of-day offer the agent put on
        self.batches = []           # bar batches: same drink for several tables made together
        self.water_served = set()   # tables that got their bottle this visit
        self.closing_done = set()   # closing steps already taken (last call, wind-down)
        if getattr(self, "spills", None):
            self.spills.reset()
        self.journey_live = None    # a judge is walking a guest through the café: real-time-ish clock
        self._last_push = 0.0
        self._task = None

    def sim_min_per_s(self):
        """Café minutes per real second right now (mode x speed x trial slow-down): Unity uses it as is."""
        return round(self.base() * self.speed * (JOURNEY_RATE if self.journey_live else 1), 3)

    def status(self):
        span = CLOSE_MIN - OPEN_MIN
        return {"type": "day_status", "status": self.status_, "clock": hhmm(self.clock), "mode": self.mode,
                "speed": self.speed, "speeds": SPEEDS, "sim_minutes_per_second": self.sim_min_per_s(), "sim_min_per_s": self.sim_min_per_s(), "journey_live": bool(self.journey_live), "progress": round(100 * (self.clock - OPEN_MIN) / span, 1),
                "command_id": self.cmd_id, "parties": len(self.parties), "stats": dict(self.stats), "world": self.world(),
                "open": hhmm(OPEN_MIN), "close": hhmm(CLOSE_MIN), "ts": datetime.now().isoformat(timespec="seconds"),
                **self.day_info(with_curve=False)}

    def invents(self):
        """Does the server make up its own guests? Only for "skip days" (turbo) or when asked (CAFE_SERVER_GUESTS=1).
        Otherwise Unity is the café: no Unity = an open café with nobody in it, never invented guests."""
        return self.mode == "demo" and (self.turbo or os.getenv("CAFE_SERVER_GUESTS", "0") == "1")

    def base(self):
        """Café minutes per real second at x1. Waiting for Unity runs at Unity's pace, so the 3D café joins
        at the same time of day without a jump."""
        return base_rate("unity" if self.world() in ("unity", "waiting") else "demo")

    def world(self):
        """Where the guests come from, for the screens: unity | fast (skip days) | server | waiting (no Unity)."""
        if self.mode == "unity":
            return "unity"
        if self.turbo:
            return "fast"
        return "server" if self.invents() else "waiting"

    def day_info(self, with_curve=True):
        d = self.today
        out = {"date": d.isoformat(), "weekday": d.weekday(), "weekday_ar": WEEKDAYS_AR[d.weekday()], "crowd": self.crowd}
        if with_curve:
            out["arrivals"] = [round(x * self.crowd, 2) for x in self.curve]     # expected groups per hour, index = hour
        return out

    def door_seen(self, guests):
        """The door camera saw people come in. Not customers yet: they count when they sit down or order."""
        if self.running:
            self.stats["door_people"] += int(guests or 1)

    def record_footfall(self, guests, source, wheelchair=False):
        """Door camera counted a group: logged with date, weekday and hour (no personal data)."""
        if self.running:
            self.footfall.record(self.today, self.clock, guests, source, wheelchair)

    def expected_guests(self, d):
        """Guests the agent expects on date d: its own weekday averages from the door log, else the season curve."""
        key = (d.isoformat(), self.today.isoformat())
        if key not in self._fc_cache:
            g = None
            try:
                fc = self.footfall.forecast(d)
                if fc and fc.get("samples", 0) >= 2:
                    g = fc["expected_guests"]
            except Exception:
                g = None
            self._fc_cache = {k: v for k, v in self._fc_cache.items() if k[1] == key[1]}
            self._fc_cache[key] = g or sum(arrival_curve(d)) * 2.3
        return self._fc_cache[key]

    @property
    def running(self):
        return self.status_ in ("running", "paused")

    # ---------------- controls ----------------
    async def start(self, cmd_id, mode, speed, use_agent, clock=None, fresh=True):
        """clock: continue from this sim minute (Unity joined a running day); fresh=False keeps the tables."""
        carry = None
        if not fresh and self.started_real:            # Unity joined / reconnected mid-day: it's the SAME day, keep its record
            carry = {"started_real": self.started_real, "stats": self.stats, "order_count": self.order_count,
                     "orders": self.orders, "incidents": self.incidents}
        await self.stop(quiet=True)
        self.reset()
        if carry:
            self.stats, self.order_count = carry["stats"], carry["order_count"]
            self.orders, self.incidents = carry["orders"], carry["incidents"]
        if clock is not None:
            self.clock = float(max(OPEN_MIN, min(CLOSE_MIN - 1, clock)))
        self.loop = asyncio.get_running_loop()
        self.cmd_id, self.mode, self.use_agent = cmd_id, mode, use_agent
        self.speed = speed if speed in SPEEDS else 2
        self.started_real = carry["started_real"] if carry else datetime.now().isoformat(timespec="seconds")
        if fresh:
            self._left_at = {}
            self.host.reset()
            self.calendar.open_day()           # a new day after a closed one = next date
            self.today = self.calendar.date
            self.footfall.reset_date(self.today)
        self.curve = arrival_curve(self.today)
        self.status_ = "running"
        await self._open_cafe(fresh)
        if self.shift:
            self.shift.on_day_started()
        self._task = asyncio.ensure_future(self._run())
        await self.push(force=True)

    async def pause(self):
        if self.status_ == "running":
            self.status_ = "paused"
            await self.push(force=True)

    async def resume(self):
        if self.status_ == "paused":
            self.status_ = "running"
            await self.push(force=True)

    async def set_speed(self, speed):
        if speed in SPEEDS:
            self.speed = speed
            await self.push(force=True)

    async def stop(self, quiet=False):
        was = self.running
        self.status_ = "stopped" if was else self.status_
        if self._task and not self._task.done():
            try:
                self._task.cancel()
            except RuntimeError:          # its event loop is gone (server reload / tests)
                pass
        self._task = None
        if was and self.procurement:
            self.procurement.to_real_time()
        if was and not quiet:
            try:
                self.data.close_floor(by="day_stopped")
            except Exception:
                pass
            await self.react(self.cmd_id, "day_stopped", None, f"أُوقف اليوم عند {hhmm(self.clock)}",
                             self._summary_lines(), "info", "day", ("all",))
            await self.push(force=True)

    def switch_to_demo(self):
        self.mode = "demo"

    async def push(self, force=False):
        now = asyncio.get_running_loop().time()
        if force or now - self._last_push >= 1.0:
            self._last_push = now
            await self.to_dash(self.status())

    # ---------------- main loop ----------------
    async def _run(self):
        try:
            while self.status_ in ("running", "paused"):
                await asyncio.sleep(0.05 if self.turbo else TICK_S)       # turbo still lets the web answer
                if self.status_ != "running":
                    continue
                rate = self.speed * (JOURNEY_RATE if self.journey_live else 1)
                step = 15 if self.turbo else TICK_S * self.base() * rate   # turbo: "skip days" runs the whole day
                target = min(self.clock + step, CLOSE_MIN)
                minute = int(self.clock)
                while minute < int(target):
                    minute += 1
                    self.clock = float(minute)
                    await self._minute(minute)
                    if self.turbo and self.shift and minute % 10 == 0 and getattr(self.shift, "active", False):
                        try:                         # the agent still decides every ~10 café minutes, in step with the clock
                            await self.shift._run_once("cycle")
                        except Exception:
                            pass
                    if self.status_ != "running":
                        break
                self.clock = max(self.clock, target) if self.status_ == "running" else self.clock
                await self.push()
                if self.clock >= CLOSE_MIN:
                    await self._close_cafe()
                    break
        except asyncio.CancelledError:
            pass
        except Exception as e:                       # never leave the panel hanging
            self.status_ = "stopped"
            await self.react(self.cmd_id, "day_error", None, "توقف اليوم بسبب خطأ", [f"❌ {e}"], "error", "day",
                             ("audit",))
            await self.push(force=True)

    # ---------------- front of house (the world side; decisions are the agent's) ----------------
    def waitlist_join(self, guests, needs=None, group_id=None, source="door"):
        w = self.host.join_wait(guests, self.clock, needs, group_id, source)
        w["eta_min"] = self.host.estimate_wait(self.tables(), self.parties, self.clock, guests)
        self.spawn(self.react(self.cmd_id, "waitlist_join", None, f"📟 {w['pager']}: {guests} زبون بانتظار طاولة",
                              [f"⏳ الانتظار المتوقع ~{w['eta_min']} دقيقة (الصالة ممتلئة)",
                               "📲 أخذوا بيجر الطاولة، الوكيل بيرنّ عليه أول ما تفضى طاولة مناسبة"], "warn", "host", ("all",)))
        if self.shift:
            self.shift.wake("waitlist")
        return w

    def seat_party(self, table, persona):
        """Demo: a waiting group / a booking walks to its table (Unity plays this itself)."""
        if table in self.parties:
            return False
        self.parties[table] = {"persona": persona, "seated": self.clock, "order_id": None, "order_at": None,
                               "leave_at": None, "bill_done": False, "own": True}
        self.stats["groups"] += 1
        self.stats["guests"] += int(persona.get("guests") or 1)
        self.later(1, self._seat, table, persona)
        return True

    def _plan_bookings(self):
        """Phone bookings for today: more on Thursday/Friday evenings. Some come late, a few never come."""
        wd = self.today.weekday()
        n = self.rng.randint(3, 6) if wd in (3, 4) else self.rng.randint(1, 4)
        for _ in range(n):
            at = self.rng.choice([13, 14, 18, 19, 19, 20, 20, 21]) * 60 + self.rng.choice([0, 30])
            ask = self.rng.randint(int(self.clock) + 5, max(int(self.clock) + 6, at - 90))
            guests = self.rng.choices([2, 3, 4, 5, 6, 8], weights=[30, 15, 30, 10, 10, 5])[0]
            needs = ["wheelchair_accessible"] if self.rng.random() < 0.1 else []
            self.later(ask - self.clock, self._phone_booking, guests, at, needs)

    async def _phone_booking(self, guests, at, needs):
        r = self.host.book(guests, at, needs, by="phone", clock=hhmm(self.clock))
        roll = self.rng.random()
        r["_arrive_min"] = None if roll < 0.12 else at + (self.rng.randint(5, 20) if roll < 0.3 else self.rng.randint(-8, 4))
        await self.react(self.cmd_id, "reservation_request", None, f"📞 طلب حجز {r['id']}: {guests} أشخاص الساعة {r['at']}",
                         ["🧠 الوكيل بيفحص الطاولات والذروة المتوقعة وبيقرر"], "info", "host", ("all",))
        if self.shift:
            self.shift.wake("reservation request")

    async def _host_world(self, m):
        """What the guests do: booked guests arrive (or not), waiting groups give up. Staff ask for breaks."""
        for r in self.host.reservations.values():
            if r["status"] == "holding" and r.get("_arrive_min") is not None and m >= r["_arrive_min"] and not r["arrived_min"]:
                r["arrived_min"] = m
                persona = {"id": "booking", "name_ar": f"حجز {r['id']}", "guests": r["guests"], "needs": r["needs"], "allergies": []}
                if self.mode == "demo":
                    if self.invents() and self.seat_party(r["table"], persona):
                        r["status"] = "seated"
                        self.host.stats["seated_booked"] += 1
                else:
                    await self.to_unity({"type": "command", "id": f"res-{r['id']}", "scenario": "reservation_arrive",
                                         "table": r["table"], "persona": {"id": "booking", "guests": r["guests"],
                                                                          "needs": r["needs"]}, "ts": datetime.now().isoformat()})
        if self.mode == "demo":
            for w in self.host.waiting():
                if m - w["joined_min"] >= WAIT_GIVE_UP_MIN:
                    self.waitlist_left(w)
        for st in self.host.staff.values():
            if st["status"] == "working" and st["breaks"] < 2 and self.host.worked_min(st, m) >= 180 and self.rng.random() < 1 / 45:
                self.host.request_break(st["id"], m, self.rng.choice(["استراحة غدا", "استراحة قصيرة", "صلاة", "اتصال ضروري"]))
                await self.react(self.cmd_id, "break_request", None, f"☕ {st['label_ar']} ({st['id']}) طلب بريك",
                                 ["🧠 الوكيل بيقيّم الضغط (زبائن، طلبات، مهام) وبيقرر"], "info", "staff", ("all",))
                if self.shift:
                    self.shift.wake("break request")

    def waitlist_left(self, w):
        if w["status"] != "waiting":
            return
        w["status"] = "gave_up"
        self.host.stats["gave_up"] += 1
        self.stats["turned_away"] += 1
        self.spawn(self.react(self.cmd_id, "waitlist_left", None, f"🚶 {w['pager']} مشيوا بعد {int(self.clock - w['joined_min'])} دقيقة انتظار",
                              ["📉 انحسبت بتقرير الانتظار"], "warn", "host", ("all",)))

    def later(self, minutes, fn, *args):
        """Schedule fn at sim minute now+minutes. Safe from the agent's worker thread (no lost timers)."""
        item = (self.clock + minutes, fn, args)
        try:
            here = asyncio.get_running_loop()
        except RuntimeError:
            here = None
        if self.loop and here is not self.loop and not self.loop.is_closed():
            self.loop.call_soon_threadsafe(self.timers.append, item)
        else:
            self.timers.append(item)

    async def _minute(self, m):
        due = [t for t in self.timers if t[0] <= m]
        self.timers = [t for t in self.timers if t[0] > m]
        for _, fn, args in sorted(due, key=lambda t: t[0]):
            await fn(*args)
        if self.invents():
            await self._maybe_arrive(m)
        if self.mode == "demo":
            await self._party_lifecycle(m)
        await self._host_world(m)
        await self._manage(m)
        await self._closing(m)
        await self._watch_check(m)
        if self.running and LINK_CHECK:
            await self._link_check(m)
        if getattr(self, "spills", None):
            await self.spills.tick(m)
        if self.shift:
            self.shift.on_minute(m)
        if m % 5 == 0:                       # the number above each 3D staff member (Unity) + the dashboard
            await self.to_unity({"type": "staff_stats", "command_id": self.cmd_id, "clock": hhmm(m),
                                 "staff": [{"id": b["id"], "label": b["head_ar"], "head": b["head"]} for b in self.host.board()]})
        if m % 10 == 0:                           # Unity keeps its clock on ours (no drift)
            await self.to_unity({"type": "day_clock", "command_id": self.cmd_id, "clock": hhmm(m), "speed": self.speed,
                                 "rate": round(self.speed * (JOURNEY_RATE if self.journey_live else 1), 3),
                                 "sim_min_per_s": self.sim_min_per_s()})

    # ---------------- helpers ----------------
    def ev(self, event, table=None, **payload):
        """Run one simulated camera/scene event through the shared pipeline without blocking the clock."""
        from .judges import SimEvent       # local import: judges imports this module
        source = "demo" if self.mode == "demo" else "unity"
        coro = self.handle_event(SimEvent(event=event, table=table, payload=payload, command_id=self.cmd_id), source)
        try:
            on_loop = asyncio.get_running_loop() is self.loop
        except RuntimeError:
            on_loop = False
        if on_loop or not self.loop:
            self.spawn(coro)
        else:                                  # called from a worker thread (HTTP handler, agent): hop onto the loop
            self.loop.call_soon_threadsafe(self.spawn, coro)

    async def agent(self, title, lines, kind="info", table=None, action=None, **action_data):
        """One decision of the café agent: shown on the panel, and sent to Unity for the 3D staff."""
        await self.react(self.cmd_id, "agent_action", table, f"🤖 {title}", lines, kind, "agent", ("audit",),
                         {"clock": hhmm(self.clock), "tool": action, "staff_id": action_data.get("staff_id") or action_data.get("staff")})
        if self.decisions:
            risk = "medium" if action in RISKY_ACTIONS or kind == "warn" else "low"
            self.decisions.record("day", "action", title, [{"tool": action or "observe", "ok": True,
                                                            "note": action_data.get("order_id") or action_data.get("object") or ""}],
                                  lines[0] if lines else "", risk, table, action_data.get("order_id"),
                                  clock=hhmm(self.clock), mode=self.mode)
        if action and self.shift:
            self.shift.record_task(action, table, by="routine")
        if action:
            await self.to_unity({"type": "agent_action", "action": action, "table": table, "command_id": self.cmd_id,
                                 "clock": hhmm(self.clock), **action_data})

    def tables(self):
        return {t["table_id"]: t for t in self.data.get_tables()}

    def journey_tables(self):
        """Tables where a judge's guest ("try it yourself") sits: nothing but the guest's own leave empties them."""
        seat = self.journey_seat() if self.running else None
        return {t for t, p in self.parties.items() if p.get("journey")} | ({seat} if seat else set())

    def free_table(self, size=1, accessible=False, tables=None):
        tables = tables or self.tables()
        held = self.host.held_tables(self.clock)
        free = [t for t in tables.values() if t["state"] == "Clean" and not t.get("guests")
                and t["table_id"] not in self.parties and (t.get("seats") or 2) >= size
                and t["table_id"] not in held and not self.host.booked_soon(t["table_id"], self.clock, 60)]
        if accessible:
            acc = [t for t in free if "wheelchair_accessible" in (t.get("accessibility") or [])]
            free = acc or free
        free.sort(key=lambda t: (t.get("seats") or 2))          # smallest table that fits
        return free[0]["table_id"] if free else None

    def _pick_persona(self):
        ids = list(PERSONA_WEIGHTS)
        pid = self.rng.choices(ids, weights=[PERSONA_WEIGHTS[i] for i in ids])[0]
        if pid == "_couple":
            return {"id": "couple", "emoji": "👫", "name_ar": "زوجان", "name_en": "Couple", "guests": 2,
                    "needs": [], "allergies": []}
        return dict(next((p for p in self.personas if p["id"] == pid), self.personas[0]))

    def _random_items(self, guests, persona=None):
        if self.pantry:
            return self._mix_items(guests, persona or {})
        menu = [m for m in self.data.get_menu() if m.get("stock_qty", 0) >= 1]
        drinks = [m for m in menu if m.get("category_en") in DRINK_CATS]
        food = [m for m in menu if m.get("category_en") not in DRINK_CATS]
        items = {}
        for _ in range(max(1, min(guests, 4))):
            if drinks:
                d = self.rng.choice(drinks)
                items[d["item_code"]] = min(items.get(d["item_code"], 0) + 1, d["stock_qty"])
        if food and self.rng.random() < 0.6:
            f = self.rng.choice(food)
            items[f["item_code"]] = 1
        return [{"item_code": k, "qty": v} for k, v in items.items()]

    def _mix_items(self, guests, persona):
        """Realistic order for the hour/weekday/guests (sales_mix), then the café's suggestion (upselling)."""
        from . import sales_mix
        menu = self.data.get_menu()
        hour = int(self.clock // 60)
        avail = lambda c: next((m.get("stock_qty", 0) for m in menu if m["item_code"] == c), 0)
        items = sales_mix.choose_order(self.rng, menu, guests, hour, self.today.weekday(), persona, available=avail)
        if not items:
            return items
        try:
            sug = sales_mix.recommend(menu, [i["item_code"] for i in items], hour, blocked=self.recommend_blocked(),
                                      allergies=persona.get("allergies") or [], available=avail,
                                      fresh=self.pantry.fresh_surplus() | set(self.clearance))
        except Exception:
            sug = []
        if sug:
            self.stats["upsell_offered"] += 1
            if self.rng.random() < 0.32:
                pick = sug[0]
                items.append({"item_code": pick["item_code"], "qty": 1})
                self.stats["upsell_accepted"] += 1
                self.stats["upsell_jod"] = round(self.stats["upsell_jod"] + pick["price_jod"], 2)
        return items

    # ---------------- opening / closing ----------------
    def sales_window(self):
        """For the inventory view: hours of selling on the simulated clock while a day runs or just ended."""
        if self.status_ in ("running", "paused", "finished") and self.started_real:
            return (self.clock - OPEN_MIN) / 60, f"simulated day ({hhmm(OPEN_MIN)}–{hhmm(self.clock)})"
        return None

    async def _open_cafe(self, fresh=True):
        if fresh:
            self.end_clearance()
        try:
            if fresh:                          # (Unity taking over a running day keeps today's sales and stock)
                self.data.start_new_day()      # today's sales start from the current stock
        except Exception:
            pass
        for tid in self.tables():
            try:
                self.data.guests_left(tid, by="opening")
                self.data.set_table_state(tid, "Clean", by="opening")
                self.desk.close_table(tid)
            except Exception:
                pass
        for a in self.desk.list("open"):
            try:
                self.desk.done(a["alert_id"], by="opening")
            except Exception:
                pass
        if not fresh:
            await self.react(self.cmd_id, "day_started", None, f"🔗 Unity استلم اليوم عند {hhmm(self.clock)}",
                             ["🎮 الزبائن والموظفين صاروا من مشهد Unity، والخادم وقف محاكاته",
                              "📷 حالة الطاولات من الكاميرات (YOLO) مش من المحاكاة",
                              "🧹 الطاولات رجعت فاضية لأن مشهد Unity بيبدأ فاضي"], "ok", "day", ("all",))
            return
        where = {"unity": "Unity", "fast": "تخطي سريع", "server": "زباين من الخادم"}.get(self.world(), "بانتظار Unity")
        await self.react(self.cmd_id, "day_started", None, f"☀️ فتح الكافيه ({where})",
                         [f"📅 {WEEKDAYS_AR[self.today.weekday()]} {self.today.isoformat()} · 🕖 الافتتاح {hhmm(OPEN_MIN)} والإغلاق {hhmm(CLOSE_MIN)} · السرعة ×{self.speed}",
                          "🧹 الوكيل جهّز الصالة: كل الطاولات نظيفة وفاضية",
                          "📷 كاميرات الرؤية ترصد الباب والطاولات طوال اليوم"], "ok", "day", ("all",))
        await self._open_stock()
        self.later(20, self._morning_check)
        if self.world() != "waiting":            # no Unity and no invented guests: no invented phone bookings either
            self._plan_bookings()

    async def _close_cafe(self):
        for table in list(self.parties):
            await self._leave(table, closing=True)
        if getattr(self, "close_books", None):          # the agent closes the day's books (ledger.py) before stock resets
            try:
                self.close_books()
            except Exception:
                pass
        self.calendar.close_day()
        self.end_clearance()
        for tid, t in self.tables().items():     # closing round: staff wipe every empty table before going home
            if not t.get("guests") and t["state"] in ("Needs Cleaning", "Spill Alert"):
                try:
                    self.data.set_table_state(tid, "Clean", by="closing")
                except Exception:
                    pass
        await self._close_stock()
        try:                                     # closed: the floor map shows an empty café, like the lamps
            self.data.close_floor(by="closing")
        except Exception:
            pass
        if self.shift:
            try:
                await self.shift.on_day_closing()        # the agent writes the end-of-day report file
            except Exception:
                pass
        self.status_ = "finished"
        if self.procurement:
            self.procurement.to_real_time()
        await self.react(self.cmd_id, "day_finished", None, f"🌙 انتهى اليوم ({hhmm(CLOSE_MIN)})",
                         self._summary_lines(), "ok", "day", ("all",))
        await self.to_unity({"type": "day_clock", "command_id": self.cmd_id, "clock": hhmm(CLOSE_MIN), "status": "finished"})
        await self.push(force=True)
        if self.on_finished:
            self.spawn(self.on_finished())

    def _summary_lines(self):
        s = self.stats
        return [f"👥 {s['groups']} مجموعة ({s['guests']} زبون) · 🧾 {s['orders']} طلب "
                f"(📱 NFC {s['nfc_orders']} · 🧑‍🍳 نادل {s['waiter_orders']})",
                f"🚪 الباب شاف {s['door_people']} شخص · {s['browsed_left']} مجموعة دخلت وطلعت بدون ما تقعد (ما انحسبوا زباين)",
                f"↩️ {s['wrong_orders']} طلب غلط · ♻️ {s['remakes']} إعادة تحضير · هدر {s['waste_jod']:.2f} د.أ · تعويض {s['comp_jod']:.2f} د.أ",
                f"🙋 {s['calls']} استدعاء · 💳 {s['bills']} فاتورة · 🧹 {s['cleanings']} تنظيف",
                f"🚚 {s['deliveries']} توريد · 🔔 {s['reminders']} تذكير موافقة · 👜 {s['left_behind']} غرض منسي"
                + (f" · 🚪 {s['turned_away']} ما لقوا طاولة" if s["turned_away"] else "")]

    # ---------------- café life (demo) ----------------
    async def _maybe_arrive(self, m):
        if m >= LAST_SEAT_MIN:
            return
        rate = self.curve[int(m // 60)] * self.crowd          # groups per hour for this weekday and hour
        if self.rng.random() >= rate / 60:
            return
        persona = self._pick_persona()
        guests = int(persona.get("guests") or 1)
        wheelchair = "wheelchair_accessible" in (persona.get("needs") or [])
        if not wheelchair and self.rng.random() < 0.06:      # came in, looked at the menu board, left
            self.ev("customer_entered", None, guests=guests, persona=persona["id"], camera="door_cam")
            self.stats["browsed_left"] += 1
            return
        table = self.free_table(guests, wheelchair)
        if wheelchair:
            self.ev("door_event", table, guests=guests, wheelchair=True, persona=persona["id"], camera="door_cam")
        else:
            self.ev("customer_entered", None, guests=guests, persona=persona["id"], camera="door_cam")
        if not table and len(self.host.waiting()) < 6:
            w = self.waitlist_join(guests, ["wheelchair_accessible"] if wheelchair else [], source="demo")
            w["persona"] = persona
            return
        if not table:
            self.stats["turned_away"] += 1
            if self.stats["turned_away"] in (1, 5, 10):
                await self.agent("الصالة ممتلئة", [f"🚪 {persona.get('name_ar', 'زبون')} ما لقي طاولة فاضية",
                                                   "💡 الوكيل يقترح طاولات إضافية أو تسريع التنظيف"], "warn")
            return
        self.parties[table] = {"persona": persona, "seated": m, "order_id": None, "order_at": None,
                               "leave_at": None, "bill_done": False, "own": True}
        self.stats["groups"] += 1
        self.stats["guests"] += guests
        self.later(1 if not wheelchair else 2, self._seat, table, persona)

    async def _seat(self, table, persona):
        if table not in self.parties:
            return
        self.ev("guest_seated", table, guests=persona.get("guests", 1), needs=persona.get("needs", []),
                persona=persona["id"], camera="table_cam")
        self.later(self.rng.randint(2, 5), self._order, table)

    async def _order(self, table):
        """The party decides how to order: call the waiter (who stays at the table until everyone has ordered)
        or tap the table's NFC tag and order on the phone (others at the table can add to the same session)."""
        p = self.parties.get(table)
        if not p or p.get("channel"):
            return
        persona = p["persona"]
        pid, guests = persona.get("id", "regular"), int(persona.get("guests") or 1)
        ch = behavior.order_channel(self.rng, pid)
        p["channel"], p["order_at"] = ch, self.clock          # patience counts from here
        if ch == "qr":
            browse = behavior.nfc_browse_minutes(self.rng, guests)
            self.later(browse, self._place, table, "qr")
            if behavior.nfc_addon(self.rng, guests):
                self.later(browse + self.rng.uniform(3, 12), self._addon, table)
        else:
            await self._send_waiter(table)

    def pick_hall(self, table=None):
        """Who goes: a free hall staff member, else the one who is free soonest."""
        free = self.free_staff()
        if free:
            return self.rng.choice(free)
        hall = self.hall_staff()
        return min(hall, key=lambda sid: self.staff_busy.get(sid, (0, ""))[0]) if hall else None

    def credit(self, sid, kind, table=None):
        if sid:
            self.host.credit(sid, kind, table)

    def hall_staff(self):
        return [x["id"] for x in self.host.staff.values() if x["role"] == "hall" and x["status"] == "working"]

    def free_staff(self, m=None):
        m = self.clock if m is None else m
        return [sid for sid in self.hall_staff() if self.staff_busy.get(sid, (0, ""))[0] <= m]

    async def _send_waiter(self, table):
        p = self.parties.get(table)
        if not p:
            return
        free = self.free_staff()
        if not free:                                  # everyone busy: interrupt a duty, else the guest waits a bit
            duty = [sid for sid in self.hall_staff() if self.staff_busy.get(sid, (0, ""))[1].startswith("duty")]
            if not duty:
                self.later(1, self._send_waiter, table)
                return
            free = duty[:1]
            await self.to_unity({"type": "agent_action", "action": "stop_duty", "staff_id": free[0],
                                 "command_id": self.cmd_id, "clock": hhmm(self.clock)})
        sid = self.rng.choice(free)
        guests = int(p["persona"].get("guests") or 1)
        walk, take = behavior.waiter_walk_minutes(self.rng), behavior.waiter_take_minutes(self.rng, guests)
        self.staff_busy[sid] = (self.clock + walk + take, "order:" + table)
        p["waiter"] = sid
        self.host.credit(sid, "orders_taken", table)
        await self.agent(f"{sid} عند {table} ياخذ الطلب", [f"🧑‍🍳 الزبون نادى، {sid} راح للطاولة وبيضل عندهم لحد ما يكملوا الطلب (~{take:.0f} د)"],
                         "info", table, "take_order", staff_id=sid, stay_min=round(take, 1))
        self.later(walk + take, self._place, table, "waiter")

    async def _place(self, table, channel):
        p = self.parties.get(table)
        if not p:
            return
        persona = p["persona"]
        items = self._random_items(int(persona.get("guests") or 1), persona)
        if not items:
            return
        self.order_count += 1
        self.stats["waiter_orders" if channel == "waiter" else "nfc_orders"] += 1
        self.ev("order_placed", table, items=items, allergies=persona.get("allergies", []), persona=persona.get("id"),
                channel=channel)

    async def _addon(self, table):
        """Another person at the table taps the same tag and adds to the order (a dessert, one more drink)."""
        p = self.parties.get(table)
        if not p or self.mode != "demo" or self.clock >= LAST_SEAT_MIN:
            return
        from . import sales_mix
        menu = self.data.get_menu()
        persona = p.get("persona") or {}
        avail = lambda c: next((x.get("stock_qty", 0) for x in menu if x["item_code"] == c), 0)
        items = sales_mix.choose_order(self.rng, menu, 1, int(self.clock // 60), self.today.weekday(), persona,
                                       available=avail)[:1]
        if not items:
            return
        self.stats["nfc_addons"] += 1
        self.ev("order_placed", table, items=items, allergies=persona.get("allergies", []), persona=persona.get("id"),
                channel="qr", addon=True)

    async def _party_lifecycle(self, m):
        tables = None
        for table, p in list(self.parties.items()):
            if not p.get("own"):
                continue
            tables = tables or self.tables()
            t = tables.get(table)
            if not t:
                continue
            o = t.get("active_order")
            if o and not p["order_id"] and p["order_at"] is not None:
                p["order_id"] = o["order_id"]
            pid = (p.get("persona") or {}).get("id", "regular")
            guests = int((p.get("persona") or {}).get("guests") or 1)
            # served -> the rest of the visit depends on these people: how fast they drink, how much they chat
            if p["leave_at"] is None:
                if o and o.get("prep_status") == "picked_up":
                    menu = {x["item_code"]: x for x in self.data.get_menu()}
                    stay = max(6, round(behavior.visit_after_served(self.rng, menu, o.get("items", []), pid, guests)))
                    p["leave_at"] = m + stay
                    if not p.get("round2") and behavior.second_round(self.rng, pid) and stay > 15:
                        p["round2"] = True
                        self.later(max(5, int(stay * self.rng.uniform(0.4, 0.7))), self._second_round, table)
                    if self.rng.random() < 0.7:
                        self.later(max(1, stay - self.rng.randint(3, 8)), self._bill, table)
                    if self.rng.random() < 0.15:
                        self.later(self.rng.randint(3, max(4, stay - 6)), self._call, table)
                elif o and o.get("status") == "rejected":
                    p["leave_at"] = m + 5
                elif p["order_at"] is not None:
                    waited = m - p["order_at"]
                    p.setdefault("patience", behavior.patience(self.rng, pid))
                    if waited > p["patience"] and not p.get("chased"):
                        p["chased"] = True                    # "where is our order?"
                        self.stats["chased"] += 1
                        self.ev("call_staff", table, reason="order", camera="table_cam", gesture="raised_hand")
                    elif waited > p["patience"] * 2.3 and (not o or o.get("prep_status") in (None, "new")):
                        self.stats["walkouts"] += 1           # gave up before anything was made
                        await self.agent(f"زبون طاولة {table} مشي قبل ما يوصله الطلب",
                                         [f"⏱️ استنى {waited:.0f} دقيقة (صبره ~{p['patience']:.0f})"], "error", table, None)
                        p["leave_at"] = m + 1
                    elif waited > 90:
                        p["leave_at"] = m + 2
            elif p.get("incident") and self.incidents.get(p["incident"], {}).get("status") == "open":
                inc = self.incidents[p["incident"]]
                p["leave_at"] = max(p["leave_at"], m + 1)            # they wait for the right order
                if m - inc["at"] > 12 and not inc.get("complained"):
                    inc["complained"] = True
                    self.stats["complaints"] += 1
                    self.ev("call_staff", table, reason="complaint", camera="table_cam", gesture="raised_hand")
                if m - inc["at"] > 20 and not (self.shift and self.shift.active):
                    self.resolve_incident(inc["id"], None, by="staff")      # no agent: the barista just remakes it
            elif m >= p["leave_at"]:
                await self._leave(table)

    async def _bill(self, table):
        if table in self.parties and self.mode == "demo":
            self.ev("bill_requested", table, camera="table_cam", gesture="bill")

    async def _second_round(self, table):
        """Some guests order again (another coffee while working, one more round with friends)."""
        p = self.parties.get(table)
        if not p or self.mode != "demo" or p.get("leave_at") is None or self.clock >= LAST_SEAT_MIN:
            return
        from . import sales_mix
        persona = p.get("persona") or {}
        menu = self.data.get_menu()
        avail = lambda c: next((x.get("stock_qty", 0) for x in menu if x["item_code"] == c), 0)
        items = [i for i in sales_mix.choose_order(self.rng, menu, max(1, int(persona.get("guests") or 1) // 2),
                                                   int(self.clock // 60), self.today.weekday(), persona, available=avail)
                 if next((x for x in menu if x["item_code"] == i["item_code"]), {}).get("category_en") in behavior.DRINK_STATIONS]
        if not items:
            return
        self.stats["second_rounds"] += 1
        p.update(order_id=None, order_at=self.clock, leave_at=None, chased=False, patience=None)
        p.pop("patience", None)
        self.ev("order_placed", table, items=items, allergies=persona.get("allergies", []), persona=persona.get("id"),
                second_round=True, channel=p.get("channel") or "qr")

    async def _call(self, table):
        if table in self.parties and self.mode == "demo":
            reason = self.rng.choice(["water", "help", "question", "order"])
            self.ev("call_staff", table, reason=reason, camera="table_cam", gesture="raised_hand")

    async def _water_later(self, table, guests):
        if table in self.parties:
            self.serve_water(table, guests)

    async def _leave(self, table, closing=False):
        self.water_served.discard(table)
        p = self.parties.pop(table, None)
        if not p:
            return
        forgot = not closing and self.rng.random() < 0.06
        self.ev("guest_left", table, camera="table_cam")
        if forgot:
            obj = self.rng.choice(["handbag", "cell phone", "umbrella", "laptop", "keys"])
            self.later(1, self._forgot, table, obj)

    async def _forgot(self, table, obj):
        self.ev("item_left_behind", table, object=obj, conf=round(self.rng.uniform(0.7, 0.93), 2), camera="table_cam")

    # ---------------- water at seating, closing time, watches ----------------
    def serve_water(self, table, guests, staff=None, from_unity=False):
        """Like real cafés in Jordan: a bottle of water lands on the table as soon as people sit (one per guest),
        and goes on the bill as the table-opening charge. Stock comes from the pantry like any item."""
        if table in self.water_served or not self.running:
            return None
        menu = {x["item_code"]: x for x in self.data.get_menu()}
        w = menu.get(WATER_CODE)
        if not w or (w.get("stock_qty") or 0) <= 0:
            return None
        qty = max(1, int(guests or 1))
        qty = min(qty, int(w.get("stock_qty") or qty))
        try:
            res = self.data.create_order(table, [{"item_code": WATER_CODE, "qty": qty, "auto": "فتح طاولة"}], 0.0,
                                         None, None, "عبوة مي عند الجلوس", "table_open", "", [])
            oid = res["order"]["order_id"]
            if res["order"]["status"] == "approved":
                self.data.set_prep_status(oid, "picked_up")
        except Exception:
            return None
        self.water_served.add(table)
        who = staff or self.pick_hall()
        price = float(w.get("price_jod") or 0) * qty
        self.stats["water"] += qty
        self.stats["water_jod"] = round(self.stats["water_jod"] + price, 2)
        if not from_unity:
            self.spawn(self.agent(f"مي لطاولة {table}", [f"💧 {who or 'النادل'} نزّل {qty} عبوة مي أول ما قعدوا",
                                                         f"🧾 انضافت عالفاتورة كفتح طاولة ({price:.2f} د.أ)"], "info", table,
                                  "serve_water", staff_id=who, qty=qty, item_code="water_bottle", order_id=oid))
        return oid

    async def _closing(self, m):
        """Last orders, then the tables leave one by one (bill first), not everybody at 23:00 sharp."""
        if m >= LAST_ORDER_MIN and "last_call" not in self.closing_done:
            self.closing_done.add("last_call")
            busy = [t for t in self.parties]
            await self.agent("آخر طلب 🔔", [f"🕥 {hhmm(LAST_ORDER_MIN)}: الوكيل بلّغ الموظفين والطاولات ({len(busy)} طاولة مشغولة)",
                                          "☕ البار بيقبل آخر طلبات لحد 22:30، بعدها بنبلّش نسكّر بهدوء"], "warn", None, "last_call",
                             tables=busy)
            if self.watches:
                for sid in ("C", "H1", "H2", "H3", "K1", "K2"):
                    self.watches.notify(sid, "آخر طلب: بلّغوا الطاولات، البار لحد 22:30", "🔔 آخر طلب", urgent=True)
        if m >= WIND_DOWN_MIN and "wind_down" not in self.closing_done:
            self.closing_done.add("wind_down")
            tables = list(self.parties)
            self.rng.shuffle(tables)
            span = max(5, CLOSE_MIN - 4 - m)
            plan = []
            for i, table in enumerate(tables):            # spread the exits over the last half hour
                at = m + 2 + span * (i + self.rng.uniform(0.2, 0.9)) / max(1, len(tables))
                at = min(at, CLOSE_MIN - 2)
                p = self.parties.get(table) or {}
                if p.get("leave_at") is not None and p["leave_at"] <= at:
                    continue                               # they were leaving earlier anyway
                plan.append((at, table))
                self.later(max(1, int(at - m) - 3), self._closing_bill, table)
                self.later(max(2, int(at - m)), self._closing_leave, table)
            if plan:
                await self.agent("الإغلاق التدريجي", [f"🌙 {len(plan)} طاولة بيطلعوا واحد ورا الثاني لحد {hhmm(CLOSE_MIN - 2)}",
                                                     "🧾 الفاتورة بتوصل لكل طاولة قبل ما يطلعوا بدقايق",
                                                     "🧹 الطاولة بتتنظف أول ما تفضى، عشان نسكّر نظيف"], "info", None, None)

    async def _closing_bill(self, table):
        if table in self.parties:
            who = self.pick_hall()
            await self.agent(f"فاتورة الإغلاق {table}", [f"🧾 {who or 'النادل'} جاب الفاتورة لطاولة {table}"], "info", table,
                             "closing_bill", staff_id=who)

    async def _closing_leave(self, table):
        p = self.parties.get(table)
        if not p:
            return
        self.stats["closing_exits"] += 1
        if p.get("own"):
            await self._leave(table, closing=True)
        else:                                              # Unity plays the walk out; it reports guest_left itself
            await self.to_unity({"type": "agent_action", "action": "closing_leave", "table": table, "reason": "closing",
                                 "command_id": self.cmd_id, "clock": hhmm(self.clock)})

    async def _link_check(self, m):
        """Cameras, tables and orders must tell one story. The agent checks every minute and fixes what does not fit:
        an order on a table nobody is seen at, guests seated a while with nothing ordered."""
        tables = self.tables()
        for o in (self.data.get_orders() if self.vision_live() else []):    # only the cameras can say "nobody there"
            info = self.orders.get(o["order_id"]) or {}
            if o.get("source") == "table_open" or m - info.get("seen", m) > 2:
                continue
            sc = self.scene.get(o["table_id"])            # the 3D scene itself says the table is empty, or its guests just left:
            if (sc and sc[0] != "Occupied" and time.time() - sc[2] <= 15) or \
                    m - self._left_at.get(o["table_id"], -1e9) < REVISIT_MIN:
                continue                                # an old order must not seat a new "guest" there every minute
            t = tables.get(o["table_id"])
            if t and t["state"] in ("Clean", "Needs Cleaning") and o["table_id"] not in self.parties:
                tid = o["table_id"]
                try:
                    self.data.set_table_state(tid, "Occupied", by="order (agent)")
                except Exception:
                    continue
                self.on_seated(tid, {"guests": 1}, "order")
                await self.agent(f"{tid}: طلب على طاولة شكلها فاضية", [
                    f"🧾 وصل طلب {o['order_id']} من {tid} والكاميرا ما كانت شايفة حدا هناك",
                    "🔵 الوكيل اعتبر الطاولة مشغولة (الطلب دليل) وطلب من الكاميرا تتأكد بالدور الجاي"], "info", tid, None)
        for tid, p in list(self.parties.items()):
            if p.get("link_nudged") or p.get("order_id") or m - p.get("seated", m) < 7 \
                    or (p.get("persona") or {}).get("journey"):
                continue
            if any(o["table_id"] == tid and o.get("source") != "table_open" for o in self.data.get_orders(tid, True)
                   if o["order_id"] not in getattr(self.desk, "closed_orders", set())):
                continue
            p["link_nudged"] = True
            sid = self.pick_hall(tid)
            await self.agent(f"{tid}: قاعدين من {m - p['seated']:.0f} د وما طلبوا", [
                "📷 الكاميرا شايفة زباين على الطاولة، وما في ولا طلب عالنظام",
                f"🧑‍🍳 الوكيل بعت {sid or 'نادل'} يسأل إذا بدهم يطلبوا أو بحتاجوا مساعدة بالمنيو"],
                "info", tid, "take_order", staff_id=sid, stay_min=1.5)

    async def _watch_check(self, m):
        """An urgent card nobody looked at for 3 minutes: the agent sends someone else (no blame, just service)."""
        if not self.watches or m % 1:
            return
        for c in self.watches.unseen_for(3):
            if c.get("escalated") or not c.get("urgent") or c["staff_id"] not in ("H1", "H2", "H3"):
                continue
            c["escalated"] = True
            other = next((s for s in ("H1", "H2", "H3") if s != c["staff_id"] and not self.staff_busy.get(s)), None)
            if not other:
                continue
            self.stats["watch_reassigned"] += 1
            await self.agent(f"إعادة توجيه: {c['title']}", [f"⌚ {c['staff_id']} ما شاف التنبيه من 3 دقايق",
                                                          f"↪️ الوكيل بعت {other} بداله ({c.get('table') or ''})"], "warn",
                             c.get("table"), c["action"] if c["action"] != "watch_notify" else None, staff_id=other,
                             note_ar=f"بدل {c['staff_id']}: {c['text']}")

    # ---------------- agent management (both modes) ----------------
    def on_seated(self, table, persona, source):
        """A party sat down through any path (scenario, Unity CV event): the day adopts it."""
        if not self.running or not table:
            return
        fresh_party = table not in self.parties or not self.parties[table].get("counted")
        if fresh_party and source in ("camera", "order") and \
                self.clock - self._left_at.get(table, -1e9) < REVISIT_MIN:
            # the camera lost the guests for a moment (or saw an order on a "free" table) and found them again:
            # same visit, not new customers. Counting every flicker made the footfall log, the guest forecast
            # and the stock orders (hundreds of water bottles) several times too big.
            fresh_party = False
        if fresh_party:                          # a real customer now: this is what the footfall log counts
            self.record_footfall(int((persona or {}).get("guests") or 1), source,
                                 "wheelchair_accessible" in ((persona or {}).get("needs") or []))
        if fresh_party and self.pantry:          # guests who sat down: what the agent learns use-per-guest from
            self.pantry.add_guests(int((persona or {}).get("guests") or 1))
        if fresh_party:
            self.water_served.discard(table)     # a new visit at this table: a new bottle
            self.later(1, self._water_later, table, int((persona or {}).get("guests") or 1))
        for r in self.host.reservations.values():          # the booked guests sat at their held table
            if r["status"] == "holding" and r["table"] == table:
                r["status"], r["arrived_min"] = "seated", r["arrived_min"] or self.clock
                self.host.stats["seated_booked"] += 1
        for w in self.host.waitlist.values():               # a paged waiting group sat down
            if w["status"] == "called" and w["table"] == table:
                w["status"] = "seated"
                self.host.stats["seated_from_wait"] += 1
                self.host.stats["wait_minutes"].append(round(self.clock - w["joined_min"], 1))
        if table not in self.parties:
            self.parties[table] = {"persona": persona or {}, "seated": self.clock, "order_id": None,
                                   "order_at": self.clock, "leave_at": None, "bill_done": False,
                                   "own": self.mode == "demo" and not (persona or {}).get("journey"),
                                   "journey": bool((persona or {}).get("journey"))}
            self.parties[table]["counted"] = True
            if fresh_party and (source != "demo" or self.mode != "demo"):   # a camera flicker is not a new group
                self.stats["groups"] += 1
                self.stats["guests"] += int((persona or {}).get("guests") or 1)
        else:
            self.parties[table]["counted"] = True

    def on_left(self, table):
        if self.running:
            self._left_at[table] = self.clock
            self.parties.pop(table, None)
            self.water_served.discard(table)

    def on_alert(self, alert):
        """A staff card was opened (guest page, camera event or scenario): the agent sends someone.
        May be called from a worker thread (sync HTTP handlers), so hop onto the event loop."""
        if not self.running or not self.loop:
            return
        try:
            on_loop = asyncio.get_running_loop() is self.loop
        except RuntimeError:
            on_loop = False
        if on_loop:
            self._on_alert(alert)
        else:
            self.loop.call_soon_threadsafe(self._on_alert, alert)

    def _on_alert(self, alert):
        if not self.running:
            return
        kind = alert["kind"]
        delay = {"call_staff": 4, "bill_requested": 6, "assist_door": 3, "need": 4}.get(kind)
        if not delay:
            return
        self.alert_due[alert["alert_id"]] = self.clock + delay
        if kind == "call_staff":
            self.stats["calls"] += 1
        elif kind == "bill_requested":
            self.stats["bills"] += 1
        action = {"call_staff": "answer_call", "bill_requested": "bring_bill", "assist_door": "assist_door",
                  "need": "bring_item"}[kind]
        what = {"call_staff": "يرد على استدعاء", "bill_requested": "يأخذ الفاتورة", "assist_door": "يساعد عند الباب",
                "need": "يلبي احتياج"}[kind]
        where = alert.get("table_id") or "الباب"
        who = self.pick_hall()
        alert["staff_id"] = who                       # the guest's phone shows who is coming
        alert["eta_min"] = delay
        if kind in ("call_staff", "bill_requested"):
            self.host.credit(who, "calls" if kind == "call_staff" else "bills", alert.get("table_id"))
        self.spawn(self.agent(f"{alert['kind_ar']} · {where}", [f"🧑‍🍳 الوكيل أرسل موظفاً {what} ({where})"],
                              "info", alert.get("table_id"), action, alert_id=alert["alert_id"], staff_id=who))

    def _schedule_prep(self, o, info, m):
        """The agent plans the bar and the kitchen like a shift manager:
        * items from the display/fridge (water, cookie, cake slice) skip the queue: the counter hands them out;
        * the same drink already waiting for another table joins that batch (2 cappuccinos made together:
          each extra cup costs ~half a minute, not a full make);
        * the rest queues at its station; a busy station gets helpers (brain objective kitchen)."""
        self.helpers = [h for h in self.helpers if h[1] > m]
        for st, base in (("bar", 1), ("kitchen", 1)):
            want = base + sum(1 for h in self.helpers if h[0] == st)
            w = self.stations[st]
            while len(w) < want:
                w.append(float(m))
            while len(w) > want:
                w.remove(min(w))
        menu = {x["item_code"]: x for x in self.data.get_menu()}
        table = o["table_id"]
        self.batches = [b for b in self.batches if b["end"] > m - 1]
        quick, joined, rest = [], [], []
        for it in o["items"]:
            mm = menu.get(it["item_code"]) or {}
            if int(mm.get("prep_max") or 9) <= 1 and not it.get("mods"):
                quick.append(it)
                continue
            st = behavior.station(mm)
            b = next((b for b in self.batches if b["code"] == it["item_code"] and b["station"] == st
                      and b["start"] >= m - 0.3 and b["n"] + int(it["qty"]) <= 4 and table not in b["tables"]), None)
            if b and st == "bar":
                add = int(it["qty"]) * self.rng.uniform(0.35, 0.6)
                saved = max(0.0, behavior.item_prep(self.rng, mm) * int(it["qty"]) - add)
                w = self.stations[st]
                if b["k"] < len(w):
                    w[b["k"]] += add
                b["end"] += add
                b["n"] += int(it["qty"])
                b["tables"].add(table)
                joined.append((it, b, saved, mm))
            else:
                rest.append(it)
        failed = []
        work = behavior.order_work(self.rng, menu, rest, failed) if rest else {}
        for code in failed:                    # thrown away and made again: ingredients used, nothing sold
            self.stats["remakes"] += 1
            if self.pantry:
                try:
                    c = self.pantry.waste_items([{"item_code": code, "qty": 1}], "إعادة تحضير: تحضير فاشل/كوب وقع")
                    self.stats["waste_jod"] = round(self.stats["waste_jod"] + c, 3)
                except Exception:
                    pass
        start, ready = None, m + (self.rng.uniform(0.8, 1.6) if quick else 0.5)
        per_station = {}
        for it in rest:
            mm = menu.get(it["item_code"])
            if mm:
                per_station[behavior.station(mm)] = per_station.get(behavior.station(mm), 0) + int(it.get("qty") or 1)
        for st, minutes in work.items():
            w = self.stations[st]
            k = min(range(len(w)), key=lambda i: w[i])
            helpers = [h for h in self.helpers if h[0] == st]
            who = ("K1" if st == "bar" else "K2") if k == 0 or k > len(helpers) else (helpers[k - 1][2] if len(helpers[k - 1]) > 2 else None)
            if who:
                self.host.credit(who, "prepared", n=per_station.get(st, 1))
            s0 = max(m + 0.5, w[k])
            w[k] = s0 + minutes
            ready = max(ready, w[k])
            start = s0 if start is None else min(start, s0)
            for it in rest:                    # open a batch other tables can join while it has not started
                mm = menu.get(it["item_code"]) or {}
                if behavior.station(mm) == st and st == "bar":
                    self.batches.append({"code": it["item_code"], "station": st, "start": s0, "end": w[k], "k": k,
                                         "n": int(it["qty"]), "tables": {table}, "name": mm.get("name_ar") or it["item_code"]})
        for it, b, saved, mm in joined:
            ready = max(ready, b["end"])
            start = min(start, b["start"]) if start is not None else b["start"]
            self.stats["batched"] += 1
            self.stats["batch_saved_min"] = round(self.stats["batch_saved_min"] + saved, 1)
            others = sorted(b["tables"] - {table})
            self.spawn(self.agent(f"تجميع تحضير: {b['n']}× {b['name']}", [
                f"⚡ {mm.get('name_ar') or it['item_code']} لـ{table} انضم لدفعة {', '.join(others)} بنفس الوقت",
                f"⏱️ وفّر ~{saved:.0f} دقيقة على {table} بدل ما يستنى دوره",
                "🧠 قرار الوكيل: نفس المشروب لأكثر من طاولة = دفعة وحدة"], "info", table, "batch_prepare",
                staff_id="K1", item_code=it["item_code"], tables=sorted(b["tables"]), qty=b["n"],
                items_ar=f"{b['n']}× {b['name']} ({'، '.join(sorted(b['tables']))})"))
        if start is None:
            start = m + 0.3
        info.update(start=start, ready_at=ready + 0.5, deliver_at=ready + self.rng.uniform(0.8, 3.0),
                    queue_min=round(start - m, 1), batched=bool(joined), quick=bool(quick) and not rest and not joined)

    def eta_for(self, order_id):
        """What the guest's pager says: the agent's own plan for this order (sim minutes until it is ready)."""
        if not self.running:
            return None
        info = self.orders.get(order_id)
        if not info or not info.get("ready_at"):
            return None
        return max(1, math.ceil(info["ready_at"] - self.clock))

    def eta_preview(self, items):
        """Before the order is planned: the queue at its stations now + its own work (middle of the ranges)."""
        if not self.running:
            return None
        menu = {x["item_code"]: x for x in self.data.get_menu()}
        need = {}
        for it in items:
            mm = menu.get(it["item_code"]) or {}
            st = behavior.station(mm)
            mid = (int(mm.get("prep_min") or 2) + int(mm.get("prep_max") or 4)) / 2
            need[st] = need.get(st, 0) + mid * (1 if st not in need else 0.6) * int(it.get("qty") or 1)
        if not need:
            return None
        return max(1, math.ceil(max(max(0.0, min(self.stations[st]) - self.clock) + v for st, v in need.items()) + 0.5))

    def kitchen_load(self):
        """What the agent sees at the bar and the kitchen: queue length in minutes and orders waiting."""
        m = self.clock
        open_ = [(oid, i) for oid, i in self.orders.items() if i.get("ready_at") and i["deliver_at"] > m]
        out = {}
        for st, w in self.stations.items():
            out[st] = {"workers": len(w), "queue_min": round(max(0.0, min(w) - m), 1),
                       "helpers": sum(1 for h in self.helpers if h[0] == st and h[1] > m)}
        oldest = max((m - i["seen"] for _, i in open_), default=0)
        waits = self.stats["wait_min"][-20:]
        return {"stations": out, "open_orders": len(open_), "oldest_min": round(oldest, 1),
                "avg_wait_min": round(sum(waits) / len(waits), 1) if waits else None,
                "walkouts": self.stats["walkouts"], "chased": self.stats["chased"]}

    def add_helper(self, st, minutes=45, staff=None):
        """The agent moves a hall staff member to help the bar/kitchen for a while."""
        staff = staff if staff in self.host.staff else self.pick_hall()
        self.helpers.append((st, self.clock + minutes, staff))
        if staff:
            self.staff_busy[staff] = (self.clock + minutes, "help:" + st)
        self.stations[st].append(float(self.clock))

    async def _manage(self, m):
        tables = self.tables()
        # 1) kitchen: move every approved order of the day forward
        for o in self.data.get_orders():
            if o["created_at"] < (self.started_real or ""):
                continue                 # orders from before the day started are left to the staff
            if o.get("source") == "table_open":
                continue                 # the water bottle: served by the hall staff at seating, no bar queue
            info = self.orders.setdefault(o["order_id"], {"seen": m, "approved": None, "stage": o.get("prep_status"),
                                                           "work": max(2, min(12, (o.get("eta_min") or 4))),
                                                           "reminded": False, "counted": False})
            if not info["counted"]:
                info["counted"] = True
                self.stats["orders"] += 1
            if o["status"] == "pending":
                if not info["reminded"] and m - info["seen"] >= 5:
                    info["reminded"] = True
                    self.stats["reminders"] += 1
                    try:
                        self.desk.open_alert("approval_wait", o["table_id"], "approval", by="agent",
                                             extra={"order_id": o["order_id"]})
                    except Exception:
                        pass
                    await self.agent(f"{o['table_id']} ينتظر موافقتك منذ 5 دقائق",
                                     [f"⏳ الطلب {o['order_id']} ({o['total_jod']:.2f} JOD) بانتظار المدير في قائمة الموافقات"],
                                     "warn", o["table_id"], "notify_manager", order_id=o["order_id"])
                elif self.mode == "demo" and m - info["seen"] >= 9 and not info.get("signed") \
                        and o.get("source") != "cashier" and o["order_id"] not in self.human_orders \
                        and self.demo_manager_may_sign():
                    # simulated manager (demo only) for the SIMULATED guests' held orders, and only while nobody
                    # watches: an order a real person placed (table page / cashier), or any held order while the
                    # dashboard is open, always waits for a human decision in the approval queue
                    info["signed"] = True
                    try:
                        ap = next(a for a in self.data.get_approvals("pending") if a.get("order_id") == o["order_id"])
                        self.data.decide(ap["approval_id"], "approve", "المدير راجع الطلب ووافق (محاكاة)")
                        await self.agent(f"المدير وافق على طلب {o['table_id']}",
                                         [f"✍️ {o['order_id']}: تمت المراجعة (حساسية/خصم/طلب كبير) وبلّش التحضير"],
                                         "info", o["table_id"], None)
                    except (StopIteration, KeyError, ValueError, Exception):
                        pass
                continue
            if o["status"] != "approved":
                continue
            if info["approved"] is None:
                info["approved"] = m
                self._close_alerts("approval_wait", o["table_id"])
                self._schedule_prep(o, info, m)
            stage = o.get("prep_status")
            try:
                if stage == "new" and m >= info["start"]:
                    self.data.set_prep_status(o["order_id"], "preparing")
                    menu_ = {x["item_code"]: x for x in self.data.get_menu()}
                    for st_ in sorted({behavior.station(menu_.get(l["item_code"], {})) for l in o.get("items", [])}):
                        lines_ = [l for l in o.get("items", []) if behavior.station(menu_.get(l["item_code"], {})) == st_]
                        items_ar = "، ".join(f"{l['qty']}× {l.get('name_ar') or l['item_code']}"
                                             + (f" ({l['mods_ar']})" if l.get("mods_ar") else "") for l in lines_)
                        await self.to_unity({"type": "agent_action", "action": "prepare_order", "table": o["table_id"],
                                             "order_id": o["order_id"], "station": st_, "staff_id": "K1" if st_ == "bar" else "K2",
                                             "items_ar": items_ar, "command_id": self.cmd_id, "clock": hhmm(m)})
                elif stage == "preparing" and info["ready_at"] - m <= 1.5 and m < info["ready_at"]:
                    self.data.set_prep_status(o["order_id"], "almost_ready")      # the guest's pager: "almost ready"
                elif stage in ("preparing", "almost_ready") and m >= info["ready_at"]:
                    self.data.set_prep_status(o["order_id"], "ready")
                elif stage == "ready" and m >= info["deliver_at"]:
                    self.stats["wait_min"].append(round(m - info["seen"], 1))
                    self.data.set_prep_status(o["order_id"], "picked_up")
                    runner = self.pick_hall()
                    self.host.credit(runner, "delivered", o["table_id"])
                    info["runner"] = runner
                    for it in o.get("items", []):
                        menu_m = next((x for x in self.data.get_menu() if x["item_code"] == it["item_code"]), {})
                        if menu_m.get("offer_pct"):
                            self.stats["offer_sold"] += it["qty"]
                            self.stats["offer_jod"] = round(self.stats["offer_jod"] + it["qty"] * menu_m["offer_price_jod"], 2)
                    q = max(x["queue_min"] for x in self.kitchen_load()["stations"].values())
                    mk = behavior.order_mistake(self.rng, q, o.get("source")) if o["table_id"] in self.parties else None
                    if mk and not info.get("mistake"):
                        info["mistake"] = True
                        self._open_incident(o, mk, m)
                    await self.agent(f"تسليم الطلب لطاولة {o['table_id']}",
                                     [f"☕ {o['order_id']} جاهز، {info.get('runner') or 'النادل'} بيسلّمه"], "ok", o["table_id"],
                                     "deliver_order", order_id=o["order_id"], staff_id=info.get("runner"))
            except Exception:
                pass
        # 2) floor: cleaning, spills, forgotten items. While the shift agent (shift_agent.py + brain.py) is active it
        #    owns these decisions, plus purchasing, offers, escalation and reports; these fixed rules are its fallback.
        agent_floor = bool(self.shift and self.shift.active and self.shift.goal)
        for tid, t in ({} if agent_floor else tables).items():
            st = t["state"]
            prev = self.observed.get(tid)
            if not prev or prev[0] != st:
                self.observed[tid] = [st, m, False]
                continue
            since, handled = prev[1], prev[2]
            if handled:
                continue
            if st == "Needs Cleaning" and m - since >= 1:
                prev[2] = True
                await self.agent(f"تنظيف {tid}", [f"🧹 أرسل الوكيل عامل التنظيف إلى {tid}"], "info", tid, "clean_table")
                self.later(4, self._cleaned, tid, "Needs Cleaning")
            elif st == "Spill Alert":
                prev[2] = True
                await self.agent(f"انسكاب على {tid}", [f"🚨 أرسل الوكيل أقرب موظف مع أدوات التنظيف إلى {tid}",
                                                       "⚠️ تنبيه الزبائن القريبين لتجنّب الانزلاق"], "warn", tid,
                                 "clean_spill")
                self.later(6, self._cleaned, tid, "Spill Alert")
            elif st == "Left Behind" and m - since >= 2:
                prev[2] = True
                obj = (t.get("left_behind") or {}).get("object", "غرض")
                self.stats["left_behind"] += 1
                await self.agent(f"غرض منسي على {tid}", [f"📦 الوكيل طلب نقل «{obj}» إلى الأمانات وتسجيله",
                                                         "🔎 صورة الكاميرا محفوظة لمطابقة صاحبه"], "info", tid,
                                 "collect_item", object=obj)
                self.later(6, self._cleaned, tid, "Left Behind")
        # 3) staff alerts the agent dispatched someone to
        for aid, due in list(self.alert_due.items()):
            if m >= due:
                self.alert_due.pop(aid, None)
                a = self.desk.alerts.get(aid)
                if a and a["status"] == "open":
                    try:
                        self.desk.done(aid, by="staff (agent)")
                    except Exception:
                        continue
                    if a["kind"] == "bill_requested" and a.get("table_id") in self.parties:
                        p = self.parties[a["table_id"]]
                        p["leave_at"] = min(p["leave_at"] or m + 3, m + 3)
        # 4) stock: draft a purchase order when items run low (skips items already on order)
        if m % 15 == 0 and self.pantry:
            self._queue_signatures()
        if m % (15 if self.pantry else 30) == 0 and not agent_floor:
            await self._stock_check()

    # ---------------- wrong orders, waste and compensation ----------------
    def _open_incident(self, o, mk, m):
        kind, kind_ar = mk
        items = o.get("items") or []
        menu = {x["item_code"]: x for x in self.data.get_menu()}
        fits = {"wrong_milk": lambda m: "milk" in str(m.get("allergens", "")).lower() and m.get("category_en") in behavior.DRINK_STATIONS,
                "cold": lambda m: m.get("category_en") in ("Hot Coffee", "Tea & Hot Drinks") or m.get("temp") in ("hot", "warm")}
        pool = [i for i in items if fits.get(kind, lambda m: True)(menu.get(i["item_code"], {}))]
        if not pool:
            kind, kind_ar, pool = "wrong_item", "حضّروا صنف غلط", items
        it = self.rng.choice(pool) if pool else {}
        iid = f"INC-{len(self.incidents) + 1}"
        p = self.parties.get(o["table_id"]) or {}
        self.incidents[iid] = {"id": iid, "table": o["table_id"], "order_id": o["order_id"], "kind": kind,
                               "kind_ar": kind_ar, "item_code": it.get("item_code"),
                               "item_ar": it.get("name_ar") or it.get("name_en") or it.get("item_code"),
                               "at": m, "clock": hhmm(m), "status": "open", "waited": round(m - self.orders[o["order_id"]]["seen"], 1),
                               "persona": (p.get("persona") or {}).get("id", "regular"),
                               "bill_jod": float(o.get("total_jod") or 0), "repeat": sum(
                                   1 for x in self.incidents.values() if x["table"] == o["table_id"])}
        p["incident"] = iid
        self.stats["wrong_orders"] += 1
        self.ev("call_staff", o["table_id"], reason="wrong_order", camera="table_cam", gesture="raised_hand")

    def open_incidents(self):
        return [i for i in self.incidents.values() if i["status"] == "open"]

    def resolve_incident(self, iid, extra=None, by="agent"):
        """Put a wrong order right: throw the wrong one away (waste), make it again first in the queue, and
        optionally compensate (a free item or a bill discount). Returns what was done."""
        inc = self.incidents.get(iid)
        if not inc or inc["status"] != "open":
            raise ValueError(f"{iid} is not open")
        menu = {x["item_code"]: x for x in self.data.get_menu()}
        m, code = self.clock, inc.get("item_code")
        lost = 0.0
        if code and inc["kind"] != "missing_item" and self.pantry:
            try:
                lost = self.pantry.waste_items([{"item_code": code, "qty": 1}], f"طلب غلط على {inc['table']}: {inc['kind_ar']}")
            except Exception:
                lost = 0.0
        self.stats["waste_jod"] = round(self.stats["waste_jod"] + lost, 3)
        self.stats["remakes"] += 1
        self.host.credit("K1" if not code or behavior.station(menu.get(code, {})) == "bar" else "K2", "remakes")
        t = behavior.item_prep(self.rng, menu.get(code, {})) if code else 2.0
        st = behavior.station(menu.get(code, {})) if code else "bar"
        w = self.stations[st]
        k = min(range(len(w)), key=lambda i: w[i])
        w[k] = max(w[k], m) + t                    # jumps the queue: the others wait these minutes longer
        fix = t + self.rng.uniform(0.5, 1.5)
        comp_jod = 0.0
        if extra and extra.get("type") == "free_item" and extra.get("item_code") in menu:
            comp_jod = float(menu[extra["item_code"]].get("price_jod") or 0)
            if self.pantry:
                try:
                    self.pantry.consume([{"item_code": extra["item_code"], "qty": 1}])
                except Exception:
                    pass
        elif extra and extra.get("type") == "bill_discount":
            comp_jod = round(inc["bill_jod"] * float(extra.get("pct", 0)) / 100, 2)
        if comp_jod:
            self.stats["comp_count"] += 1
            self.stats["comp_jod"] = round(self.stats["comp_jod"] + comp_jod, 2)
        inc.update(status="fixing", fix_by=by, extra=extra, comp_jod=comp_jod, waste_jod=round(lost, 3),
                   ready_at=round(m + fix, 1))
        p = self.parties.get(inc["table"])
        if p and p.get("leave_at") is not None:
            p["leave_at"] = max(p["leave_at"], m + fix + 5)
        self.later(fix, self._incident_fixed, iid)
        return {"ok": True, "incident": iid, "remake_min": round(fix, 1), "waste_jod": round(lost, 3),
                "comp_jod": comp_jod, "station": st}

    async def _incident_fixed(self, iid):
        inc = self.incidents.get(iid)
        if inc and inc["status"] == "fixing":
            inc["status"] = "fixed"
            await self.to_unity({"type": "agent_action", "action": "deliver_order", "table": inc["table"],
                                 "order_id": inc["order_id"], "remake": True, "command_id": self.cmd_id, "clock": hhmm(self.clock)})

    # ---------------- staff duties the agent hands out when it is quiet ----------------
    def start_duty(self, kind, staff, minutes, on_done=None):
        self.staff_busy[staff] = (self.clock + minutes, "duty:" + kind)
        self.later(minutes, self._duty_done, kind, staff, on_done)

    async def _duty_done(self, kind, staff, on_done):
        if self.staff_busy.get(staff, (0, ""))[1] == "duty:" + kind:
            self.staff_busy.pop(staff, None)
        self.duties_last[kind] = self.clock
        self.stats["duties"][kind] = self.stats["duties"].get(kind, 0) + 1
        self.host.credit(staff, "duties")
        if on_done:
            on_done()

    def duty_state(self):
        busy = {sid: {"until": round(u, 1), "what": w} for sid, (u, w) in self.staff_busy.items() if u > self.clock}
        st = self.kitchen_load()["stations"]
        idle_k = [sid for sid, stn in (("K1", "bar"), ("K2", "kitchen"))
                  if sid in self.host.staff and self.host.staff[sid]["status"] == "working"
                  and self.staff_busy.get(sid, (0, ""))[0] <= self.clock and (st.get(stn) or {}).get("queue_min", 0) < 1]
        return {"last": {k: round(v, 1) for k, v in self.duties_last.items()}, "idle_staff": self.free_staff(),
                "idle_kitchen": idle_k,
                "hall_staff": self.hall_staff(), "busy": busy, "last_delivery_min": self.last_delivery_min,
                "orders": self.stats["orders"], "open_min": OPEN_MIN, "close_min": CLOSE_MIN}

    # ---------------- end-of-day bakery offers ----------------
    def set_clearance(self, code, pct, label_ar):
        self.data.set_offer(code, pct, label_ar)
        self.clearance[code] = {"pct": pct, "clock": hhmm(self.clock)}

    def end_clearance(self):
        """Closing (or a new day): every end-of-day price goes back to the list price."""
        codes = set(self.clearance) | {m["item_code"] for m in self.data.get_menu() if m.get("offer_pct")}
        for code in codes:
            try:
                self.data.set_offer(code, None)
            except Exception:
                pass
        self.clearance = {}

    def _close_alerts(self, kind, table):
        for a in self.desk.list("open"):
            if a["kind"] == kind and a["table_id"] == table:
                try:
                    self.desk.done(a["alert_id"], by="agent")
                except Exception:
                    pass

    async def _cleaned(self, tid, expected, wait=6):
        t = self.tables().get(tid)
        if not t or t["state"] != expected:
            return
        if expected == "Needs Cleaning" and self.vision_live():
            # the cameras decide when it is clean (staff seen working at the table); the agent only follows up.
            # A table the café itself shows as free or in use is the camera's mistake: nobody to remind. And each
            # reminder waits longer than the last (6, 12, 24, 30 min): the job is already in the waiter's queue.
            s = self.scene.get(tid)
            if s and time.time() - s[2] <= 15 and s[0] in ("Clean", "Occupied"):
                self.later(6, self._cleaned, tid, expected, wait)
                return
            await self.agent(f"{tid} لسا بدها تنظيف", [f"⏱️ الكاميرا ما شافت موظف ينظف {tid} خلال المهلة",
                                                       "📣 الوكيل ذكّر الموظف وأبلغ المدير"], "warn", tid, "clean_table")
            wait = min(wait * 2, 30)
            self.later(wait, self._cleaned, tid, expected, wait)
            return
        try:
            self.data.set_table_state(tid, "Clean", by="staff (agent)")
            self.stats["cleanings"] += 1
        except Exception:
            pass

    async def _morning_check(self):
        await self._stock_check(morning=True)

    # ---------------- real stock (pantry.py) ----------------
    async def _open_stock(self):
        if not self.pantry:
            return
        try:
            r = self.pantry.open_day(self.today, self.procurement)
        except Exception:
            return
        lines = [f"👥 الوكيل متوقع اليوم حوالي {r['expected_guests']} زبون"]
        if r["baked"]:
            lines.append("🥐 استلام المخبز الصباحي 06:30: " + "، ".join(r["baked"][:6]) + ("…" if len(r["baked"]) > 6 else ""))
        if r["expired"]:
            lines.append("🗑️ انتهت صلاحيته وانسحب من الرف: " + "، ".join(r["expired"][:5]))
        for po_id, minute in r["due"]:
            try:
                po = self.procurement.schedule_today(po_id, max(minute, self.clock + 3))
                lines.append(f"🚚 توريد اليوم {po['eta_label']}: {po['supplier']} ({po['po_id']})")
            except Exception:
                pass
        await self.agent("تجهيز المخزون للافتتاح", lines, "info", None, None)

    async def _close_stock(self):
        if not self.pantry:
            return
        from datetime import timedelta
        nxt = self.today + timedelta(days=1)
        try:
            plan = self.pantry.close_day(nxt)
        except Exception:
            return
        ing = self.pantry.ing
        exp = round(self.expected_guests(nxt))
        await self.agent(f"طلبية المخبز لبكرة ({WEEKDAYS_AR[nxt.weekday()]})", [
            f"📈 المتوقع بكرة حوالي {exp} زبون (من سجل الباب لنفس اليوم)",
            "🥐 " + "، ".join(f"{ing[c]['name_ar'].split(' (')[0]} {q:.0f}" for c, q in list(plan.items())[:8]),
            f"♻️ الكمية = استهلاك اليوم المتوقع + {self.pantry.bakery_buffer * 100:.0f}% ناقص اللي لسا صالح، عشان ما نرمي"], "info", None, None)

    async def _stock_check(self, morning=False):
        """Low items -> a purchase-order draft that waits for the manager (dashboard: Approve / Edit / Reject).
        In Demo Mode a simulated manager signs it after a while so the day keeps going."""
        if not self.procurement:
            return
        if self.pantry:
            today = self.today.isoformat()
            for old in self.procurement.list("draft"):     # nobody signed it and its delivery day passed
                dd = old.get("deliver_date")
                if (dd and dd < today) or (old.get("kind") == "emergency" and (old.get("sim_date") or today) < today):
                    try:
                        self.procurement.reject(old["po_id"], "انتهى موعدها بدون توقيع", by="agent")
                    except Exception:
                        pass
            for prop in self.pantry.plan(self.procurement):
                try:                          # one bad draft must never stop the whole day
                    await self.stock_proposal(prop, by="agent")
                except Exception as e:
                    print("stock proposal skipped:", e)
            return
        if self.running:                      # drafts the agent made earlier (e.g. when an item just went low)
            for old in self.procurement.list("draft"):
                if old["po_id"] not in self.signing:
                    self.signing.add(old["po_id"])
                    self.later(DEMO_MANAGER_APPROVES_AFTER, self._demo_manager_signs, old["po_id"])
        try:
            po = self.procurement.draft(by="agent", note="normal day stock check")
        except Exception:
            return
        if not po:
            return
        self.signing.add(po["po_id"])
        names = "، ".join((i.get("name_ar") or i["name_en"]) for i in po["items"][:5])
        await self.agent(f"مسودة طلبية شراء {po['po_id']}", [
            f"📋 {len(po['items'])} أصناف منخفضة/نافدة: {names}" + ("…" if len(po["items"]) > 5 else ""),
            f"💰 التكلفة {po['total_cost_jod']:.2f} JOD · ⏳ بانتظار موافقة المدير في لوحة التحكم"],
            "warn", None, "purchase_order", po_id=po["po_id"],
            items=[{"item_code": i["item_code"], "qty": i["qty"]} for i in po["items"]])
        if self.running:
            self.later(DEMO_MANAGER_APPROVES_AFTER, self._demo_manager_signs, po["po_id"])

    def demo_manager_may_sign(self):
        """The simulated manager signs ONLY when no person is watching (no dashboard open) or during the fast
        "skip days" run, so an unattended café never runs out of stock. While someone has the dashboard open,
        every purchase order waits for a real human decision."""
        if self.turbo:
            return True
        try:
            return not self.watching()
        except Exception:
            return False

    def manager_limit(self):
        """The virtual manager signs orders up to this cost (JOD); a bigger one is a person's decision."""
        try:
            return float(self.pantry.rules.get("manager_limit_jod") or 200)
        except Exception:
            return 200.0

    def _queue_signatures(self):
        """Every draft gets to the virtual manager, also one left from before the day started."""
        for po in self.procurement.list("draft") if self.procurement else []:
            if po["po_id"] not in self.signing and po.get("created_by") != "manager":
                self.signing.add(po["po_id"])
                self.later(3 if po.get("kind") == "emergency" else DEMO_MANAGER_APPROVES_AFTER,
                           self._demo_manager_signs, po["po_id"])

    async def _demo_manager_signs(self, po_id):
        """The virtual manager: routine stock orders are signed after a short wait, with the reason, whoever is
        watching. An unusually large order stays a draft until a person decides."""
        try:
            po = self.procurement.get(po_id)
            if po["status"] != "draft":
                return                       # a real person already approved, edited or rejected it
            limit, cost = self.manager_limit(), po["total_cost_jod"]
            if cost > limit and not self.turbo:
                await self.agent(f"✋ طلبية كبيرة {po_id}: بدها توقيع إنسان", [
                    f"💰 {cost:.2f} JOD أكثر من حد {VIRTUAL_MANAGER} ({limit:.0f} JOD)",
                    "بتستنى موافقتك بلوحة التحكم"], "warn", None, "purchase_order", po_id=po_id)
                return
            why = "مادة أساسية رح تخلص قبل الإغلاق" if po.get("kind") == "emergency" \
                else "الكمية على قد الاستهلاك المتوقع لحد التوريد اللي بعده"
            why = f"{why}، والتكلفة {cost:.2f} JOD ضمن الحد ({limit:.0f} JOD)"
            po = self.procurement.approve(po_id, why, by=VIRTUAL_MANAGER)
        except Exception:
            return
        await self.agent(f"✍️ {VIRTUAL_MANAGER} وافق على {po_id}", [f"السبب: {why}", f"🚚 المورّد يصل {po['eta_label']}"],
                         "info", None, None)

    async def stock_proposal(self, prop, by="agent"):
        """One proposal from pantry.plan -> a draft for the manager (+ pause suggestions on an emergency)."""
        if prop["kind"] == "pause":
            if prop["key"] in self.signing:
                return None
            self.signing.add(prop["key"])
            if self.shift:
                for code in prop["affects"]:
                    self.shift.recommend_off.setdefault(code, {"reason_ar": prop["reason_ar"], "since": hhmm(self.clock)})
            await self.agent(f"⚠️ {prop['reason_ar']}", prop["lines_ar"], "warn", None, None)
            return None
        po = self.procurement.draft(prop["items"], by=by, note=prop["reason_ar"], supplier=prop["supplier"],
                                    kind=prop["kind"], deliver_date=prop["deliver_date"],
                                    deliver_min=prop["deliver_min"], fee=prop["fee"], reason_lines=prop["lines_ar"])
        if not po:
            return None
        if prop["kind"] == "emergency":
            self.pantry.note_emergency(prop["supplier"], po["po_id"])
            self.stats["emergencies"] += 1
            if self.shift:
                for code in prop["affects"]:
                    self.shift.recommend_off.setdefault(code, {"reason_ar": "مادة أساسية رح تخلص", "since": hhmm(self.clock)})
            await self.agent(f"🚨 طوارئ مخزون · {po['po_id']}", prop["lines_ar"][:3] + [
                f"🛵 مندوب طوارئ من {prop['supplier_ar']} خلال ~{prop.get('eta_min', 60)} دقيقة · رسوم {prop['fee']:.1f} JOD",
                f"🚫 وقفنا ترشيح {len(prop['affects'])} صنف بيستعمل هالمادة (بدون حذفها من المنيو)",
                f"💰 {po['total_cost_jod']:.2f} JOD · ⏳ بانتظار موافقة المدير"], "error", None, "purchase_order",
                po_id=po["po_id"])
            wait = 3
        else:
            await self.agent(f"طلبية توريد مجدولة {po['po_id']} · {prop['supplier_ar']}", [
                f"📅 {prop['reason_ar']}"] + [f"• {l}" for l in prop["lines_ar"][:4]] + [
                f"💰 {po['total_cost_jod']:.2f} JOD · ⏳ بانتظار موافقة المدير"], "warn", None, "purchase_order",
                po_id=po["po_id"])
            wait = DEMO_MANAGER_APPROVES_AFTER
        if self.running:                     # a real manager can sign first; else the simulated one does
            self.signing.add(po["po_id"])
            self.later(wait, self._demo_manager_signs, po["po_id"])
        return po

    def on_delivery(self):
        if self.running:
            self.stats["deliveries"] += 1
            self.last_delivery_min = self.clock
