"""The café's real stock: raw ingredients, recipes, suppliers and the agent's own purchasing plan. No AI.

Source of truth: data/cafe_inventory.xlsx (the owner edits it). Live state (what is on the shelf, batches with
their expiry, today's use, the use history the agent learns from, waste) is kept in data/stock_state.json so the
stock carries over from one day to the next, like a real café.

* Every approved order uses its recipe: 1 cappuccino = 18 g beans + 180 ml milk. A menu item becomes
  unavailable by itself when one of its ingredients runs out.
* Expected use per day = what one guest used on average (learned from past days; a first guess from the sales
  mix before that) x guests expected that day (busy Thursdays and Fridays use more).
* Planned purchasing: a supplier delivers on fixed weekdays. Before a delivery (respecting the lead time) the
  agent drafts ONE order for that supplier that covers until the delivery after it + safety days, rounded to
  packs, never more than the shelf life allows, and at least the supplier's minimum order. The manager approves.
* Bakery: a standing order every morning at 06:30, sized by the agent for the guests expected that day.
* Emergency: an ingredient that will run out before closing and before any delivery is CRITICAL. The agent stops
  suggesting the items that use it, and asks the manager to approve an emergency courier (fee) from the supplier
  or its backup.
"""
import json
import math
import os
import random
import threading
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

import openpyxl

from . import sales_mix
from .footfall import arrival_curve, WEEKDAYS_AR

DATA_DIR = Path(__file__).resolve().parents[1] / "data"
BOOK_PATH = Path(os.getenv("CAFE_INVENTORY_XLSX", DATA_DIR / "cafe_inventory.xlsx"))
# share of milk drinks made with each alternative (first guess, the real choices teach the agent after)
MOD_SHARE = {"milk_skimmed": 0.06, "milk_lactose_free": 0.04, "oat_milk": 0.08, "almond_milk": 0.05, "soy_milk": 0.03,
             "coconut_milk": 0.02}
MOD_PER_GUEST = {"caramel_sauce": 0.002, "ice_cream_vanilla": 0.004}
STATE_PATH = Path(os.getenv("CAFE_STOCK_STATE", DATA_DIR / "stock_state.json"))
OPEN_MIN, CLOSE_MIN = 7 * 60, 23 * 60
OPEN_H = (CLOSE_MIN - OPEN_MIN) / 60
DAYS = {"Mon": 0, "Tue": 1, "Wed": 2, "Thu": 3, "Fri": 4, "Sat": 5, "Sun": 6}
STATUS_AR = {"OK": "متوفر", "LOW": "منخفض", "CRITICAL": "حرج", "OUT": "نفد"}
KIND_AR = {"planned": "توريد مجدول", "emergency": "طوارئ", "standing": "طلبية ثابتة"}
UNIT_AR = {"L": "لتر", "kg": "كغ", "pcs": "حبة", "slice": "شريحة", "bunch": "ربطة"}


def _hhmm(m):
    m = int(m)
    return f"{m // 60:02d}:{m % 60:02d}"


def _num(v, default=0.0):
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def fmt_qty(q, unit):
    if unit in ("pcs", "slice", "bunch"):
        return f"{q:.0f} {UNIT_AR.get(unit, unit)}"
    return f"{q:.1f} {UNIT_AR.get(unit, unit)}" if q < 10 else f"{q:.0f} {UNIT_AR.get(unit, unit)}"


WATER_ING = "water_330ml"


class Pantry:
    def __init__(self, data, book=BOOK_PATH, state_path=STATE_PATH):
        self.data = data
        self.lock = threading.RLock()
        self.state_path = Path(state_path)
        self.clock = lambda: (date.today(), self._real_minute())        # app.py: sim clock while a day runs
        self.forecast_fn = None                                         # app.py: date -> expected guests
        self.decisions = None
        self.listeners = []                                             # fn(event dict)
        self._load_book(Path(book))
        self._prior = self._prior_per_guest()
        self.fresh = not self._load_state()
        if self.fresh:
            self.reset(save=False)
        self.sync_menu()

    # ------------------------------------------------------------ setup
    @staticmethod
    def _real_minute():
        n = datetime.now()
        return n.hour * 60 + n.minute

    def _load_book(self, path):
        wb = openpyxl.load_workbook(path, data_only=True)
        self.ing = {}
        for r in wb["Ingredients"].iter_rows(min_row=2, values_only=True):
            if not r[0]:
                continue
            self.ing[r[0]] = {"code": r[0], "name_ar": r[1], "name_en": r[2], "category": r[3], "unit": r[4],
                              "unit_cost": _num(r[5]), "supplier": r[6], "backup": r[7] or None, "storage": r[8],
                              "shelf_days": max(1, int(_num(r[9], 1))), "pack": max(_num(r[10], 1), 0.01),
                              "safety_days": _num(r[11], 1), "par_days": max(_num(r[12], 2), 0.5),
                              "allergens": r[13] or ""}
        self.recipes = defaultdict(list)
        for r in wb["Recipes"].iter_rows(min_row=2, values_only=True):
            if r[0] and r[2] in self.ing:
                self.recipes[r[0]].append((r[2], _num(r[3])))
        self.suppliers = {}
        for r in wb["Suppliers"].iter_rows(min_row=2, values_only=True):
            if not r[0]:
                continue
            hh, mm = (str(r[5] or "09:00").split(":") + ["0"])[:2]
            self.suppliers[r[0]] = {"id": r[0], "name_ar": r[1], "name_en": r[2], "supplies": r[3],
                                    "days": [DAYS[d.strip()] for d in str(r[4] or "").split(",") if d.strip() in DAYS],
                                    "time_min": int(hh) * 60 + int(mm), "lead_days": int(_num(r[6])),
                                    "min_order": _num(r[7]), "standing": str(r[8]).lower() == "yes",
                                    "emergency": str(r[9]).lower() == "yes", "fee": _num(r[10]),
                                    "eta_min": int(_num(r[11], 60)), "on_time": _num(r[12], 0.95)}
        self.rules = {r[0]: r[1] for r in wb["Stock_Rules"].iter_rows(min_row=2, values_only=True) if r[0]}
        self.group_size = _num(self.rules.get("avg_group_size"), 2.3)
        self.max_emergencies = int(_num(self.rules.get("max_emergencies_per_day"), 2))
        self.bakery_buffer = _num(self.rules.get("bakery_buffer_pct"), 10) / 100
        self.upsell_min_cover = _num(self.rules.get("upsell_min_cover_days"), 1.0)

    def _prior_per_guest(self):
        """First guess before any history: run the sales mix over a typical week of guests."""
        rng = random.Random(42)
        menu = self.data.get_menu()
        use, guests = defaultdict(float), 0
        for i in range(700):
            hour = rng.choice([8, 9, 10, 12, 13, 14, 16, 17, 18, 19, 20, 21])
            pid = rng.choices(["regular", "family_nut_allergy", "student_group", "tourist", "laptop_worker", "couple"],
                              weights=[35, 15, 10, 15, 10, 15])[0]
            g = 3 if pid == "family_nut_allergy" else rng.choice([1, 2, 2, 3, 4])
            for it in sales_mix.choose_order(rng, menu, g, hour, i % 7, {"id": pid}, available=lambda c: 99):
                for ing, q in self.recipes.get(it["item_code"], []):
                    use[ing] += q * it["qty"]
            guests += g
        milk = use.get("milk_full_fat", 0.0)          # what guests pick on the menu instead of full-fat milk
        for code, share in MOD_SHARE.items():
            if code in self.ing:
                use[code] += milk * share
        for code, per in MOD_PER_GUEST.items():
            if code in self.ing:
                use[code] += per * guests
        return {k: v / guests for k, v in use.items()}

    def reset(self, start=None, save=True):
        """Opening stock: each ingredient about mid-way between two deliveries."""
        with self.lock:
            d, _ = self.clock() if start is None else (start, OPEN_MIN)
            self.today = d.isoformat()
            self.history = {}                    # date -> {"guests": n, "used": {ing: qty}}
            self.used_today, self.guests_today = defaultdict(float), 0
            self.waste, self.ledger, self.emergencies_today = [], [], []
            self.batches = {}
            rng = random.Random(d.toordinal())
            for code, i in self.ing.items():
                qty = self.opening_qty(code, d, rng.uniform(1.0, 1.6))
                left = max(1, min(i["shelf_days"], round(i["shelf_days"] * rng.uniform(0.5, 0.9))))
                self.batches[code] = [{"qty": round(qty, 3), "expiry": (d + timedelta(days=left)).isoformat(),
                                       "received": d.isoformat()}]
            self.standing = {}                   # bakery: ing -> qty for the next morning
            self._log("reset", None, 0, "مخزون افتتاحي من شيت المخزون")
            if save:
                self.save()
            self.sync_menu()

    def opening_qty(self, code, d, spread=1.3):
        """A comfortable shelf on date d, in whole packs: the bakery's day, or the next delivery + safety days."""
        i, daily = self.ing[code], self.daily_use(code, d)
        s = self.suppliers.get(i["supplier"], {})
        if s.get("standing"):                 # bakery: this morning's delivery is on the shelf
            qty = daily * (1 + self.bakery_buffer) * i["par_days"]
        else:                                 # enough until the next delivery + safety
            nxt = self.next_slot(i["supplier"], d, OPEN_MIN, min_date=d + timedelta(days=s.get("lead_days", 1)))
            days = ((nxt[0] - d).days + 0.3) if nxt else i["par_days"]
            qty = daily * min(days + i["safety_days"] * spread, max(days, i["shelf_days"]))
        return max(1, math.ceil(qty / i["pack"] - 1e-9)) * i["pack"]

    def top_up(self, note="تعبئة المخزون"):
        """Bring every ingredient that is below its opening level back to it, and keep the history."""
        with self.lock:
            d, added = date.fromisoformat(self.today), {}
            for code, i in self.ing.items():
                gap = self.opening_qty(code, d) - self.on_hand(code, d)
                if gap <= 0:
                    continue
                q = round(math.ceil(gap / i["pack"] - 1e-9) * i["pack"], 3)
                self.batches.setdefault(code, []).append({"qty": q, "received": self.today, "expiry": (
                    d + timedelta(days=i["shelf_days"])).isoformat()})
                self._log("delivery", code, q, note)
                added[code] = q
            self.sync_menu()
            self.save()
            return added

    def _load_state(self):
        try:
            s = json.loads(self.state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return False
        self.today = s.get("today") or date.today().isoformat()
        self.history = s.get("history", {})
        self.used_today = defaultdict(float, s.get("used_today", {}))
        self.guests_today = int(s.get("guests_today", 0))
        self.waste = s.get("waste", [])[-300:]
        self.ledger = s.get("ledger", [])[-600:]
        self.emergencies_today = s.get("emergencies_today", [])
        self.batches = {k: v for k, v in s.get("batches", {}).items() if k in self.ing}
        for k in self.ing:
            self.batches.setdefault(k, [])
        self.standing = s.get("standing", {})
        return True

    def save(self):
        with self.lock:
            s = {"today": self.today, "history": self.history, "used_today": dict(self.used_today),
                 "guests_today": self.guests_today, "waste": self.waste[-300:], "ledger": self.ledger[-600:],
                 "emergencies_today": self.emergencies_today, "batches": self.batches, "standing": self.standing}
        try:
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.state_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(s, ensure_ascii=False), encoding="utf-8")
            tmp.replace(self.state_path)
        except OSError:
            pass

    def _log(self, kind, ing, delta, note, ref=None):
        d, m = self.clock()
        self.ledger.append({"date": d.isoformat(), "clock": _hhmm(m), "kind": kind, "ing": ing,
                            "delta": round(delta, 3), "note": note, "ref": ref})
        if len(self.ledger) > 800:
            self.ledger = self.ledger[-600:]

    def _emit(self, ev):
        for fn in list(self.listeners):
            try:
                fn(ev)
            except Exception:
                pass

    # ------------------------------------------------------------ quantities
    def on_hand(self, code, d=None):
        d = (d or self.clock()[0]).isoformat()
        return sum(b["qty"] for b in self.batches.get(code, []) if b["expiry"] >= d)

    def forecast_guests(self, d):
        if self.forecast_fn:
            try:
                g = self.forecast_fn(d)
                if g:
                    return float(g)
            except Exception:
                pass
        return sum(arrival_curve(d)) * self.group_size

    def per_guest(self, code):
        if code == WATER_ING:                       # every guest gets a bottle at seating (one per guest)
            return max(1.0, self._per_guest_learned(code))
        return self._per_guest_learned(code)

    def _per_guest_learned(self, code):
        days = [h for k, h in sorted(self.history.items())[-14:] if h.get("guests", 0) >= 10]
        prior = self._prior.get(code, 0)
        if len(days) < 2:
            return prior
        # A day the shelf was empty shows no use, which is not "nobody wants it": learning from those days ordered
        # less and less until the café ran dry. So the best third of the days counts, and never under the sales mix.
        rates = sorted((h["used"].get(code, 0) / h["guests"] for h in days), reverse=True)
        top = rates[:max(2, math.ceil(len(rates) / 3))]
        return max(prior, sum(top) / len(top))

    def daily_use(self, code, d):
        return self.per_guest(code) * self.forecast_guests(d)

    def use_between(self, code, d0, m0, d1, m1):
        """Expected use from (date d0, minute m0) to (d1, m1), counting only opening hours."""
        total, d = 0.0, d0
        while d <= d1:
            a = m0 if d == d0 else OPEN_MIN
            b = m1 if d == d1 else CLOSE_MIN
            a, b = max(a, OPEN_MIN), min(b, CLOSE_MIN)
            if b > a:
                total += self.daily_use(code, d) * (b - a) / (CLOSE_MIN - OPEN_MIN)
            d += timedelta(days=1)
        return total

    def portions(self, item_code, d=None):
        rec = self.recipes.get(item_code)
        if not rec:
            return None
        return int(min(self.on_hand(i, d) / q for i, q in rec if q > 0) + 1e-9)

    # ------------------------------------------------------------ deliveries schedule
    def next_slot(self, sup_id, after_date, after_min=0, min_date=None):
        """Next scheduled delivery (date, minute) of a supplier at/after (after_date, after_min)."""
        s = self.suppliers.get(sup_id)
        if not s or not s["days"]:
            return None
        d = max(after_date, min_date or after_date)
        for _ in range(15):
            if d.weekday() in s["days"] and (d > after_date or s["time_min"] >= after_min):
                return d, s["time_min"]
            d += timedelta(days=1)
        return None

    def incoming(self, procurement):
        """ing -> list of (date, minute, qty, po_id, kind) still on the way."""
        out = defaultdict(list)
        if not procurement:
            return out
        d, m = self.clock()
        for po in procurement.list():
            if po["status"] not in ("draft", "ordered", "delayed"):
                continue
            ad = date.fromisoformat(po["deliver_date"]) if po.get("deliver_date") else d
            am = po.get("deliver_min")
            if am is None:
                am = (po.get("eta_sim_min") or m + 60) if po["status"] != "draft" else m + 90
            for l in po["items"]:
                if l["item_code"] in self.ing:
                    out[l["item_code"]].append((ad, am, l["qty"], po["po_id"], po.get("kind"), po["status"]))
        return out

    # ------------------------------------------------------------ status
    def project(self, code, inc, d0, m0, d1, m1, batches=None, extra=(), drafts=True):
        """Walk the expected use forward (FIFO, opening hours only), with deliveries on the way and expiry.
        Returns {"unmet", "runs_out": (date, minute)|None, "batches", "waste"}."""
        shelf = self.ing[code]["shelf_days"]
        bs = [[b["expiry"], b["qty"]] for b in (batches if batches is not None else self.batches.get(code, []))
              if b["qty"] > 1e-9] if batches is None else [list(b) for b in batches]
        arr = [(a[0], a[1], a[2]) for a in inc.get(code, []) if drafts or a[5] != "draft"] + list(extra)
        arr = sorted(((ad, am) if (ad, am) >= (d0, m0) else (d0, m0), q) for ad, am, q in arr)
        unmet, waste, runs_out, d = 0.0, 0.0, None, d0
        while d <= d1:
            iso = d.isoformat()
            keep = []
            for e, q in bs:
                if e < iso:
                    waste += q
                else:
                    keep.append([e, q])
            bs = sorted(keep)
            start = max(m0 if d == d0 else OPEN_MIN, OPEN_MIN)
            end = min(m1 if d == d1 else CLOSE_MIN, CLOSE_MIN)
            rate = self.daily_use(code, d) / (CLOSE_MIN - OPEN_MIN)
            points = [(am, q) for (ad, am), q in arr if ad == d and start <= am <= end]
            if d == d0:
                points = [(max(am, start), q) for (ad, am), q in arr if ad == d0 and am <= end] or points
            t = start
            for at, q in sorted(points) + [(end, 0.0)]:
                need = rate * max(0.0, at - t)
                for b in bs:
                    if need <= 0:
                        break
                    take = min(b[1], need)
                    b[1] -= take
                    need -= take
                bs = [b for b in bs if b[1] > 1e-9]
                if need > 1e-9:
                    unmet += need
                    if runs_out is None:
                        runs_out = (d, at - need / max(rate, 1e-9))
                if q:
                    bs.append([(d + timedelta(days=shelf)).isoformat(), q])
                    bs.sort()
                t = max(t, at)
            d += timedelta(days=1)
        return {"unmet": unmet, "runs_out": runs_out, "batches": bs, "waste": waste,
                "left": sum(q for _, q in bs)}

    def ing_status(self, code, procurement=None, inc=None):
        i = self.ing[code]
        d, m = self.clock()
        have = self.on_hand(code, d)
        daily = max(self.daily_use(code, d), 1e-6)
        inc = inc if inc is not None else self.incoming(procurement)
        arrivals = sorted(inc.get(code, []))
        confirmed = [a for a in arrivals if a[5] != "draft"]
        near = min(i["safety_days"], 2)               # "low" is about the next days, however big the reserve is
        horizon = d + timedelta(days=max(2, int(near) + 2))
        pr = self.project(code, inc, d, max(m, OPEN_MIN), horizon, CLOSE_MIN, drafts=False)
        runs_out = pr["runs_out"]
        nxt = self.next_slot(i["supplier"], d, m)
        min_portion = min((q for rec in self.recipes.values() for c, q in rec if c == code), default=0)
        if have < max(min_portion, 1e-6) and not (confirmed and confirmed[0][0] == d and confirmed[0][1] <= m):
            status = "OUT"
        elif runs_out and runs_out[0] == d and runs_out[1] < CLOSE_MIN:
            status = "CRITICAL"
        elif runs_out and (runs_out[0] - d).days <= max(1, near) and not arrivals \
                and not self.suppliers.get(i["supplier"], {}).get("standing"):     # bakery comes every morning
            status = "LOW"
        else:
            status = "OK"
        affects = [c for c, rec in self.recipes.items() if any(x == code for x, _ in rec)]
        return {"code": code, "name_ar": i["name_ar"], "name_en": i["name_en"], "unit": i["unit"],
                "unit_ar": UNIT_AR.get(i["unit"], i["unit"]), "on_hand": round(have, 2),
                "on_hand_label": fmt_qty(have, i["unit"]), "daily_use": round(daily, 2),
                "daily_label": fmt_qty(daily, i["unit"]), "cover_days": round(min(have / daily, 99), 2),
                "runs_out": f"{WEEKDAYS_AR[runs_out[0].weekday()]} {_hhmm(runs_out[1])}" if runs_out else None,
                "runs_out_today": bool(runs_out and runs_out[0] == d),
                "status": status, "status_ar": STATUS_AR[status], "supplier": i["supplier"],
                "supplier_ar": self.suppliers.get(i["supplier"], {}).get("name_ar", i["supplier"]),
                "next_slot": f"{WEEKDAYS_AR[nxt[0].weekday()]} {_hhmm(nxt[1])}" if nxt else None,
                "incoming": [{"po_id": a[3], "qty": a[2], "qty_label": fmt_qty(a[2], i["unit"]),
                              "when": f"{WEEKDAYS_AR[a[0].weekday()]} {_hhmm(a[1])}",
                              "kind": a[4], "status": a[5]} for a in arrivals],
                "expiry": min((b["expiry"] for b in self.batches.get(code, []) if b["qty"] > 0), default=None),
                "affects": len(affects), "key": len(affects) >= 3,
                "value_jod": round(have * i["unit_cost"], 2), "storage": i["storage"]}

    def short_items(self, procurement=None, levels=("OUT", "CRITICAL", "LOW")):
        """Menu items that use an ingredient at these levels (the recommender skips them)."""
        inc = self.incoming(procurement)
        bad = {c for c in self.ing if self.ing_status(c, inc=inc)["status"] in levels}
        return {code: [c for c, _ in rec if c in bad] for code, rec in self.recipes.items()
                if any(c in bad for c, _ in rec)}

    def fresh_surplus(self):
        """Items with stock that expires today beyond what today will sell: suggest them first."""
        d, m = self.clock()
        out = set()
        for code, rec in self.recipes.items():
            if len(rec) != 1:
                continue
            ing = rec[0][0]
            exp_today = sum(b["qty"] for b in self.batches.get(ing, []) if b["expiry"] == (d + timedelta(days=1)).isoformat()
                            or (self.ing[ing]["shelf_days"] <= 1 and b["expiry"] <= (d + timedelta(days=1)).isoformat()))
            if exp_today and exp_today > self.use_between(ing, d, m, d, CLOSE_MIN) * 1.2:
                out.add(code)
        return out

    def waste_items(self, items, reason):
        """A drink/dish made and thrown away (wrong order, dropped cup, failed make): its ingredients are used,
        nothing is sold. Returns the ingredient cost of the loss."""
        cost = 0.0
        with self.lock:
            for it in items:
                for ing, q in self.recipes.get(it["item_code"], []):
                    need = q * int(it.get("qty", 1))
                    self._take(ing, need)
                    self.used_today[ing] += need
                    self._add_waste(ing, need, reason)
                    cost += need * self.ing[ing]["unit_cost"]
            self.sync_menu()
        return round(cost, 3)

    def bakery_leftover(self):
        """Bakery items (daily standing order) that will still be on the shelf at closing: portions now,
        expected sales until close (learned use x forecast), surplus, and whether they expire tonight."""
        d, m = self.clock()
        out = []
        with self.lock:
            for code, rec in self.recipes.items():
                if len(rec) != 1:
                    continue
                ing, q = rec[0]
                i = self.ing.get(ing)
                if not i or not self.suppliers.get(i["supplier"], {}).get("standing") or q <= 0:
                    continue
                fresh = sum(b["qty"] for b in self.batches.get(ing, []) if b["expiry"] >= d.isoformat())
                if fresh <= 0:
                    continue
                expect = self.use_between(ing, d, m, d, CLOSE_MIN) / q
                tonight = i["shelf_days"] <= 1 or any(b["expiry"] <= (d + timedelta(days=1)).isoformat()
                                                      for b in self.batches.get(ing, []))
                out.append({"item_code": code, "ing": ing, "portions": round(fresh / q, 1),
                            "expected": round(expect, 1), "surplus": round(fresh / q - expect, 1),
                            "expires_tonight": tonight})
        return out

    def view(self, procurement=None):
        with self.lock:
            d, m = self.clock()
            inc = self.incoming(procurement)
            rows = [self.ing_status(c, inc=inc) for c in self.ing]
            order = {"OUT": 0, "CRITICAL": 1, "LOW": 2, "OK": 3}
            rows.sort(key=lambda r: (order[r["status"]], r["cover_days"]))
            week = []
            for k in range(7):
                dd = d + timedelta(days=k)
                week.append({"date": dd.isoformat(), "weekday_ar": WEEKDAYS_AR[dd.weekday()],
                             "suppliers": [{"id": s["id"], "name_ar": s["name_ar"], "time": _hhmm(s["time_min"])}
                                           for s in self.suppliers.values() if dd.weekday() in s["days"]],
                             "expected_guests": round(self.forecast_guests(dd))})
            waste_today = [w for w in self.waste if w["date"] == d.isoformat()]
            return {"date": d.isoformat(), "clock": _hhmm(m), "items": rows,
                    "summary": {s: sum(r["status"] == s for r in rows) for s in ("OUT", "CRITICAL", "LOW", "OK")},
                    "value_jod": round(sum(r["value_jod"] for r in rows), 2),
                    "used_today": [{"code": c, "name_ar": self.ing[c]["name_ar"],
                                    "label": fmt_qty(q, self.ing[c]["unit"])}
                                   for c, q in sorted(self.used_today.items(), key=lambda x: -x[1] * self.ing[x[0]]["unit_cost"])
                                   if c in self.ing][:10],
                    "guests_today": self.guests_today,
                    "waste_today": waste_today, "waste_today_jod": round(sum(w["cost_jod"] for w in waste_today), 2),
                    "waste_week_jod": round(sum(w["cost_jod"] for w in self.waste
                                                if w["date"] > (d - timedelta(days=7)).isoformat()), 2),
                    "suppliers": list(self.suppliers.values()), "week": week,
                    "standing": [{"code": c, "name_ar": self.ing[c]["name_ar"], "qty": q,
                                  "label": fmt_qty(q, self.ing[c]["unit"])} for c, q in self.standing.items()
                                 if c in self.ing],
                    "emergencies_today": self.emergencies_today,
                    "ledger": self.ledger[-40:][::-1]}

    # ------------------------------------------------------------ menu link
    def sync_menu(self):
        """Menu portions and status follow the ingredients."""
        try:
            menu = self.data._menu
        except AttributeError:
            return
        short = self.short_items()
        for mrow in menu:
            p = self.portions(mrow["item_code"])
            if p is None:
                continue
            mrow["stock_qty"] = p
            mrow["reorder_level"] = 0
            bad = short.get(mrow["item_code"], [])
            levels = {self._quick_status(c) for c in bad}
            mrow["stock_status"] = "OUT" if p <= 0 else "LOW" if levels & {"CRITICAL", "LOW", "OUT"} else "OK"
            mrow["short_ingredients"] = [self.ing[c]["name_ar"] for c in bad]

    def _quick_status(self, code):
        return self.ing_status(code)["status"]

    def consume(self, items, guests=0):
        """An order was approved: take its ingredients, oldest batch first."""
        with self.lock:
            for it in items:
                for ing, q in (it.get("recipe") or self.recipes.get(it["item_code"], [])):
                    if ing not in self.ing:
                        continue
                    need = q * int(it["qty"])
                    self._take(ing, need)
                    self.used_today[ing] += need
            self.guests_today += guests
            self.sync_menu()
            self._dirty = getattr(self, "_dirty", 0) + 1
            if self._dirty >= 15:
                self._dirty = 0
                self.save()

    def add_guests(self, n):
        with self.lock:
            self.guests_today += int(n)

    def _take(self, ing, need):
        d = self.clock()[0].isoformat()
        for b in sorted(self.batches.get(ing, []), key=lambda b: b["expiry"]):
            if b["expiry"] < d or need <= 0:
                continue
            t = min(b["qty"], need)
            b["qty"] = round(b["qty"] - t, 4)
            need -= t
        self.batches[ing] = [b for b in self.batches.get(ing, []) if b["qty"] > 1e-6]

    def receive(self, lines, ref, by="staff"):
        """Delivery in: new batches with expiry from shelf life. Returns change rows for the live feed."""
        changes = []
        with self.lock:
            d = self.clock()[0]
            for l in lines:
                code = l["item_code"]
                if code not in self.ing:
                    continue
                i = self.ing[code]
                old = self.on_hand(code)
                self.batches.setdefault(code, []).append({"qty": float(l["qty"]), "received": d.isoformat(),
                                                          "expiry": (d + timedelta(days=i["shelf_days"])).isoformat()})
                self._log("delivery", code, float(l["qty"]), f"استلام {ref}", ref)
                new = self.on_hand(code)
                changes.append({"item_code": code, "name_ar": i["name_ar"], "name_en": i["name_en"],
                                "old": fmt_qty(old, i["unit"]), "new": fmt_qty(new, i["unit"]),
                                "stock_status": self.ing_status(code)["status_ar"]})
            self.sync_menu()
            self.save()
        return changes

    def spoil(self, code, pct, reason):
        """A judge scenario / staff report: part of an ingredient is lost (fridge failure, damaged pack)."""
        with self.lock:
            if code not in self.ing:
                raise KeyError(code)
            have = self.on_hand(code)
            lost = have * max(0.0, min(1.0, pct / 100))
            self._take(code, lost)
            self._add_waste(code, lost, reason)
            self.sync_menu()
            self.save()
        self._emit({"type": "stock_spoiled", "code": code, "note": f"مخزون: {reason}"})
        with self.lock:
            return {"code": code, "lost": fmt_qty(lost, self.ing[code]["unit"]),
                    "left": fmt_qty(self.on_hand(code), self.ing[code]["unit"])}

    def count(self, code, qty, by="staff"):
        """Stocktake: the counted quantity replaces the system figure (difference is logged)."""
        with self.lock:
            if code not in self.ing:
                raise KeyError(code)
            have = self.on_hand(code)
            diff = float(qty) - have
            if diff < 0:
                self._take(code, -diff)
            elif diff > 0:
                d = self.clock()[0]
                self.batches.setdefault(code, []).append({"qty": diff, "received": d.isoformat(),
                                                          "expiry": (d + timedelta(days=self.ing[code]["shelf_days"])).isoformat()})
            self._log("count", code, diff, f"جرد ({by})")
            self.sync_menu()
            self.save()
            return {"code": code, "diff": round(diff, 3)}

    def _add_waste(self, code, qty, reason):
        if qty <= 0:
            return
        d, m = self.clock()
        i = self.ing[code]
        self.waste.append({"date": d.isoformat(), "clock": _hhmm(m), "code": code, "name_ar": i["name_ar"],
                           "qty": round(qty, 3), "label": fmt_qty(qty, i["unit"]), "reason": reason,
                           "cost_jod": round(qty * i["unit_cost"], 2)})
        self._log("waste", code, -qty, reason)

    # ------------------------------------------------------------ day cycle
    def open_day(self, d, procurement=None):
        """Morning: close the previous day into history, throw away what expired, take the bakery delivery,
        and return the planned deliveries due today [(po_id, minute)]."""
        with self.lock:
            iso = d.isoformat()
            if self.today != iso:
                if self.guests_today or self.used_today:
                    self.history[self.today] = {"guests": self.guests_today, "used": dict(self.used_today)}
                    self.history = dict(sorted(self.history.items())[-60:])
                self.today = iso
                self.used_today, self.guests_today = defaultdict(float), 0
                self.emergencies_today = []
            expired = []
            for code, bs in self.batches.items():
                for b in bs:
                    if b["expiry"] < iso and b["qty"] > 0:
                        self._add_waste(code, b["qty"], "انتهت الصلاحية")
                        expired.append(f"{self.ing[code]['name_ar']} {fmt_qty(b['qty'], self.ing[code]['unit'])}")
                        b["qty"] = 0
                self.batches[code] = [b for b in bs if b["qty"] > 0]
            baked = []
            plan = self.standing or self.bakery_plan(d)
            for code, q in plan.items():
                if code in self.ing and q > 0:
                    self.batches.setdefault(code, []).append({"qty": float(q), "received": iso,
                                                              "expiry": (d + timedelta(days=self.ing[code]["shelf_days"])).isoformat()})
                    self._log("delivery", code, q, "طلبية المخبز الثابتة 06:30", "STANDING")
                    baked.append(f"{self.ing[code]['name_ar']} {fmt_qty(q, self.ing[code]['unit'])}")
            self.standing = {}
            self.sync_menu()
            self.save()
        due = []
        if procurement:
            for po in procurement.list():
                if po["status"] in ("ordered", "delayed") and po.get("deliver_date"):
                    if po["deliver_date"] <= iso:
                        due.append((po["po_id"], po["deliver_min"] if po["deliver_date"] == iso else OPEN_MIN + 15))
        return {"expired": expired, "baked": baked, "due": due,
                "expected_guests": round(self.forecast_guests(d))}

    def bakery_plan(self, d):
        """Tomorrow's standing bakery order: expected use for that day + buffer, minus what will still be fresh."""
        out = {}
        for code, i in self.ing.items():
            if i["supplier"] != "S03":
                continue
            need = self.daily_use(code, d) * (1 + self.bakery_buffer) * min(i["par_days"], i["shelf_days"])
            still = sum(b["qty"] for b in self.batches.get(code, []) if b["expiry"] >= d.isoformat())
            q = max(0.0, need - still)
            q = math.ceil(q / i["pack"]) * i["pack"] if q > 0 else 0
            if q > 0:
                out[code] = q
        return out

    def close_day(self, next_date):
        """Evening: the agent sizes tomorrow's bakery order (fewer on a quiet day, more before a busy one)."""
        with self.lock:
            self.standing = self.bakery_plan(next_date)
            self.save()
            return self.standing

    # ------------------------------------------------------------ the agent's purchasing plan
    def plan(self, procurement):
        """Proposals: [{"kind","supplier","items":[{item_code,qty}],"deliver_date","deliver_min","fee","reason_ar",
        "key","affects":[menu codes],"lines_ar":[...]}]. Planned orders + emergencies. Pure, no side effects."""
        with self.lock:
            d, m = self.clock()
            inc = self.incoming(procurement)
            out = []
            # 1) emergencies
            em_used = {e["supplier"] for e in self.emergencies_today}
            sts = {c: self.ing_status(c, inc=inc) for c in self.ing}
            # CRITICAL already means nothing confirmed arrives before it runs out; skip if an emergency is on its way
            crit = [c for c in self.ing if sts[c]["status"] in ("CRITICAL", "OUT")
                    and not any(a[4] == "emergency" for a in inc.get(c, [])) and m < CLOSE_MIN - 60]
            minor = [c for c in crit if not sts[c]["key"]]
            crit = [c for c in crit if sts[c]["key"]]
            for c in minor:                  # one or two items only: a courier fee is not worth it ...
                i = self.ing[c]
                sup0 = self.suppliers.get(i["supplier"], {})
                nxt = self.next_slot(i["supplier"], d, m + 1, min_date=d + timedelta(days=sup0.get("lead_days", 1)))
                affects = sorted(code for code, rec in self.recipes.items() if any(x == c for x, _ in rec))
                wait_days = (nxt[0] - d).days if nxt else 7
                if wait_days >= 2 and "LOCAL" in self.suppliers and "LOCAL" not in em_used \
                        and len(self.emergencies_today) < self.max_emergencies:
                    crit.append(c)           # ... unless the next delivery is days away: a quick buy from the shop
                    continue
                out.append({"kind": "pause", "supplier": i["supplier"], "supplier_ar": sts[c]["supplier_ar"],
                            "items": [], "deliver_date": None, "deliver_min": None, "fee": 0, "affects": affects,
                            "reason_ar": f"{i['name_ar']} {'خلص' if sts[c]['status'] == 'OUT' else 'رح يخلص ' + (sts[c]['runs_out'] or '')}",
                            "lines_ar": [f"بيأثر على {len(affects)} صنف بس، فما بنطلب مندوب طوارئ برسوم",
                                         f"وقفنا ترشيحه، وبيرجع مع التوريد {WEEKDAYS_AR[nxt[0].weekday()]} {_hhmm(nxt[1])}" if nxt else "وقفنا ترشيحه"],
                            "key": f"pause:{c}:{d.isoformat()}"})
            by_sup = defaultdict(list)
            for c in crit:
                i = self.ing[c]
                main = self.suppliers.get(i["supplier"], {})
                sup = i["supplier"] if main.get("emergency") else (i["backup"] or ("LOCAL" if "LOCAL" in self.suppliers else None))
                if not sup or sup in em_used or len(self.emergencies_today) >= self.max_emergencies:
                    continue
                by_sup[sup].append(c)
            for sup, codes in by_sup.items():
                s = self.suppliers[sup]
                items, lines = [], []
                for c in codes:
                    i = self.ing[c]
                    nxt = self.next_slot(i["supplier"], d, m + 1, min_date=d + timedelta(
                        days=self.suppliers.get(i["supplier"], {}).get("lead_days", 1))) or (d + timedelta(days=1), OPEN_MIN + 90)
                    need = self.use_between(c, d, m, nxt[0], nxt[1]) + self.daily_use(c, d) * 0.5 - self.on_hand(c)
                    q = max(i["pack"], math.ceil(max(need, 0) / i["pack"]) * i["pack"])
                    items.append({"item_code": c, "qty": round(q, 2)})
                    lines.append(f"{i['name_ar']}: الموجود {fmt_qty(self.on_hand(c), i['unit'])}، "
                                 f"رح يخلص {sts[c]['runs_out'] or 'الآن'} وأقرب توريد "
                                 f"{WEEKDAYS_AR[nxt[0].weekday()]} {_hhmm(nxt[1])}")
                affects = sorted({code for code, rec in self.recipes.items() if any(c in codes for c, _ in rec)})
                out.append({"kind": "emergency", "supplier": sup, "supplier_ar": s["name_ar"], "items": items,
                            "deliver_date": None, "deliver_min": None, "fee": s["fee"], "eta_min": s["eta_min"],
                            "reason_ar": (f"شراء سريع من {s['name_ar']}: {'، '.join(self.ing[c]['name_ar'] for c in codes)} "
                                          f"خلص والتوريد الجاي بعد أيام" if sup == "LOCAL" else
                                          f"طوارئ مخزون: {'، '.join(self.ing[c]['name_ar'] for c in codes)} رح يخلص قبل الإغلاق"),
                            "lines_ar": lines, "affects": affects, "key": f"emergency:{sup}:{d.isoformat()}"})
            # 2) planned orders, one per supplier and delivery slot
            open_slots = {(p.get("supplier_id"), p.get("deliver_date")) for p in procurement.list()
                          if p["status"] in ("draft", "ordered", "delayed", "delivered") and p.get("kind") == "planned"} \
                if procurement else set()
            for sid, s in self.suppliers.items():
                if s["standing"] or not s["days"]:
                    continue
                slot = self.next_slot(sid, d, m, min_date=d + timedelta(days=s["lead_days"]))
                if not slot or (sid, slot[0].isoformat()) in open_slots:
                    continue
                # something of this supplier is already out / low: order now for the next slot
                urgent = [c for c, i in self.ing.items() if i["supplier"] == sid and sts[c]["status"] in ("OUT", "LOW")]
                # otherwise order on the last day the lead time allows (fresher stock, better forecast)
                if not urgent and (slot[0] - d).days > max(s["lead_days"], 1):
                    continue
                after = self.next_slot(sid, slot[0], slot[1] + 1) or (slot[0] + timedelta(days=7), slot[1])
                items, lines, total = [], [], 0.0
                need_any = bool(urgent)
                for c, i in self.ing.items():
                    if i["supplier"] != sid:
                        continue
                    to_slot = self.project(c, inc, d, max(m, OPEN_MIN), slot[0], slot[1])
                    cyc = self.project(c, {}, slot[0], slot[1], after[0], after[1], batches=to_slot["batches"])
                    daily = self.daily_use(c, slot[0])
                    safety = daily * i["safety_days"]
                    gap = cyc["unmet"] + max(0.0, safety - cyc["left"])
                    gap = min(gap, daily * max(i["shelf_days"] - 0.5, 1) + 1e-9)
                    if cyc["left"] < i["pack"] * 0.3:            # keep at least one pack on the shelf
                        gap = max(gap, i["pack"] - cyc["left"])
                    if cyc["unmet"] > 0 or to_slot["unmet"] > 0:
                        need_any = True
                    if gap <= i["pack"] * 0.25:
                        continue
                    q = math.ceil(gap / i["pack"]) * i["pack"]
                    items.append({"item_code": c, "qty": round(q, 2)})
                    total += q * i["unit_cost"]
                    if c in urgent:
                        lines.insert(0, f"⚠️ {i['name_ar']} {sts[c]['status_ar']} الآن (الموجود {sts[c]['on_hand_label']}) → نطلب {fmt_qty(q, i['unit'])}")
                    else:
                        lines.append(f"{i['name_ar']}: بنحتاج {fmt_qty(cyc['unmet'] + safety, i['unit'])} لحد التوريد اللي بعده "
                                     f"والموجود وقتها رح يكون {fmt_qty(max(to_slot['left'], 0), i['unit'])} → نطلب {fmt_qty(q, i['unit'])}")
                if not need_any or not items:
                    continue
                if total < s["min_order"] and items:
                    k = s["min_order"] / max(total, 0.01)
                    for it in items:
                        i = self.ing[it["item_code"]]
                        cap = self.daily_use(it["item_code"], slot[0]) * i["shelf_days"]
                        q = min(max(it["qty"] * k, it["qty"]), max(cap, it["qty"]))
                        it["qty"] = round(math.ceil(q / i["pack"] - 1e-9) * i["pack"], 2)
                    lines.append(f"↑ رفعنا الكميات لتوصل الحد الأدنى للمورد ({s['min_order']:.0f} JOD) بدون ما تتجاوز الصلاحية")
                out.append({"kind": "planned", "supplier": sid, "supplier_ar": s["name_ar"], "items": items,
                            "deliver_date": slot[0].isoformat(), "deliver_min": slot[1], "fee": 0,
                            "reason_ar": f"توريد {WEEKDAYS_AR[slot[0].weekday()]} {_hhmm(slot[1])} من {s['name_ar']}: "
                                         f"يكفي لحد {WEEKDAYS_AR[after[0].weekday()]} + أيام الأمان",
                            "lines_ar": lines, "affects": [], "key": f"planned:{sid}:{slot[0].isoformat()}"})
            return out

    def note_emergency(self, supplier, po_id):
        with self.lock:
            self.emergencies_today.append({"supplier": supplier, "po_id": po_id, "clock": _hhmm(self.clock()[1])})
            self.save()

    # ------------------------------------------------------------ export
    def export_xlsx(self, path, procurement=None):
        v = self.view(procurement)
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Stock"
        ws.sheet_view.rightToLeft = True
        ws.append(["المادة", "الموجود", "الاستهلاك المتوقع/يوم", "يكفي (أيام)", "الحالة", "المورد", "التوريد القادم",
                   "أقرب انتهاء", "القيمة (JOD)"])
        for r in v["items"]:
            ws.append([r["name_ar"], r["on_hand_label"], r["daily_label"], r["cover_days"], r["status_ar"],
                       r["supplier_ar"], r["next_slot"], r["expiry"], r["value_jod"]])
        ws2 = wb.create_sheet("Movements")
        ws2.sheet_view.rightToLeft = True
        ws2.append(["التاريخ", "الساعة", "النوع", "المادة", "الكمية", "ملاحظة", "مرجع"])
        for l in self.ledger:
            ws2.append([l["date"], l["clock"], l["kind"], self.ing.get(l["ing"], {}).get("name_ar", l["ing"] or ""),
                        l["delta"], l["note"], l["ref"]])
        ws3 = wb.create_sheet("Waste")
        ws3.sheet_view.rightToLeft = True
        ws3.append(["التاريخ", "المادة", "الكمية", "السبب", "التكلفة (JOD)"])
        for w in self.waste:
            ws3.append([w["date"], w["name_ar"], w["label"], w["reason"], w["cost_jod"]])
        ws4 = wb.create_sheet("Daily_Use")
        ws4.sheet_view.rightToLeft = True
        codes = list(self.ing)
        ws4.append(["التاريخ", "الزبائن"] + [self.ing[c]["name_ar"] for c in codes])
        for dt, h in sorted(self.history.items()):
            ws4.append([dt, h.get("guests", 0)] + [round(h["used"].get(c, 0), 2) for c in codes])
        if procurement:
            ws5 = wb.create_sheet("Purchase_Orders")
            ws5.sheet_view.rightToLeft = True
            ws5.append(["الطلبية", "النوع", "المورد", "الحالة", "موعد التوصيل", "التكلفة (JOD)", "المواد"])
            for p in procurement.list():
                ws5.append([p["po_id"], KIND_AR.get(p.get("kind"), ""), p["supplier"], p["status_ar"],
                            p.get("eta_label"), p["total_cost_jod"],
                            "، ".join(f"{l.get('name_ar') or l['name_en']} {l.get('qty_label') or l['qty']}" for l in p["items"])])
        wb.save(path)
        return path
