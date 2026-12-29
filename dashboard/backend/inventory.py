"""Inventory, purchase orders and the forgotten-items log (specs.txt batch 3).

* Inventory view: every menu item with stock, sold today, expected daily demand, coverage
  ("enough for 1.5 days") and what is already on its way from the supplier.
* Purchase orders: the agent drafts one when items run low; the manager approves, edits or
  rejects it. An approved order is sent to the supplier and arrives after an ETA (sometimes
  late: supplier_delay), then restocks the menu.
* Lost & found: every item a camera saw left on a table, from "on the table" to "stored" to
  "returned to its owner".

State is in memory like the mock adapter. Writes are logged through data.log_event, so they reach
the live dashboard channel as spec events (purchase_order, supplier_delay, item_event).
"""
import asyncio
import json
import math
import os
import random
import threading
from datetime import datetime, timedelta

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from .adapters import NotSupported

SUPPLIER = {"name": "Amman Fresh Supplies", "name_ar": "مورّد عمّان للمواد الطازجة", "phone": "+962 6 000 0000"}
OPEN_HOURS = 16                    # café day 07:00-23:00, for "per day" figures
REAL_ETA_S = float(os.getenv("SUPPLIER_ETA_S", "45"))           # outside a simulated day: seconds until the truck
DELAY_PROB = float(os.getenv("SUPPLIER_DELAY_PROB", "0.25"))    # chance a supplier runs late
OPEN_PO = ("draft", "ordered", "delayed")
PO_STATUS_AR = {"draft": "مسودة بانتظار المدير", "ordered": "أُرسلت للمورّد", "delayed": "المورّد متأخر",
                "delivered": "وصلت", "rejected": "مرفوضة"}
LOST_STATUS_AR = {"on_table": "على الطاولة", "stored": "في الأمانات", "returned": "سُلّم لصاحبه"}


def _now():
    return datetime.now().isoformat(timespec="seconds")


def _hhmm(m):
    m = int(m)
    return f"{m // 60:02d}:{m % 60:02d}"


# ---------------------------------------------------------------- inventory view
def coverage_label(stock, per_day):
    if stock <= 0:
        return "OUT", "نفد"
    if per_day <= 0:
        return "no sales yet", "لا مبيعات بعد"
    days = stock / per_day
    if days < 1:
        hours = max(1, round(days * OPEN_HOURS))
        return f"~{hours} h", f"يكفي ~{hours} ساعة"
    return f"{days:.1f} days", f"يكفي {days:.1f} يوم"


def inventory_view(data, procurement, window=None):
    """window() -> (hours the café has been selling, label). Real time by default; the normal-day
    simulation passes its own clock so a fast-forwarded day gives sensible rates."""
    res = window() if window else None
    hours, basis_label = res if res else (None, "")
    if hours is None:
        started = (data.get_counters() or {}).get("started_at")
        try:
            hours = (datetime.now() - datetime.fromisoformat(started)).total_seconds() / 3600
        except (TypeError, ValueError):
            hours = 0
        basis_label = "since the server started"
    incoming = procurement.incoming() if procurement else {}
    items = []
    for m in data.get_menu():
        stock, reorder = int(m.get("stock_qty") or 0), int(m.get("reorder_level") or 0)
        sold = max(0, int(m.get("stock_start", stock)) + int(m.get("received") or 0) - stock)
        if sold and hours > 0:
            per_day, basis = sold / max(hours, 1.0) * OPEN_HOURS, "sales"
        else:
            per_day, basis = float(max(reorder * 2, 1)), "estimate"   # no sales yet: assume 2x reorder level a day
        cov_en, cov_ar = coverage_label(stock, per_day)
        inc = incoming.get(m["item_code"])
        items.append({
            "item_code": m["item_code"], "name_en": m["name_en"], "name_ar": m.get("name_ar"),
            "category_en": m.get("category_en"), "stock_qty": stock, "reorder_level": reorder,
            "stock_status": m.get("stock_status"), "sold_today": sold, "received_today": int(m.get("received") or 0),
            "per_day": round(per_day, 1), "demand_basis": basis,
            "coverage_days": round(stock / per_day, 2) if per_day > 0 else None,
            "coverage_en": cov_en, "coverage_ar": cov_ar,
            "cost_jod": m.get("cost_jod"), "price_jod": m.get("price_jod"),
            "incoming_qty": inc["qty"] if inc else 0, "incoming_po": inc["po_id"] if inc else None,
            "incoming_status": inc["status"] if inc else None, "eta": inc["eta"] if inc else None,
            "eta_label": inc["eta_label"] if inc else None,
        })
    order = {"OUT": 0, "LOW": 1, "OK": 2}
    items.sort(key=lambda i: (order.get(i["stock_status"], 3), i["coverage_days"] if i["coverage_days"] is not None else 99))
    return {"items": items, "hours_selling": round(hours, 2), "basis": basis_label, "supplier": SUPPLIER,
            "open_hours_per_day": OPEN_HOURS,
            "summary": {"out": sum(i["stock_status"] == "OUT" for i in items),
                        "low": sum(i["stock_status"] == "LOW" for i in items),
                        "ok": sum(i["stock_status"] == "OK" for i in items),
                        "on_order": sum(1 for i in items if i["incoming_qty"])}}


# ---------------------------------------------------------------- purchase orders
class Procurement:
    def __init__(self, data, decisions=None):
        self.data, self.decisions = data, decisions
        self.pos: dict[str, dict] = {}
        self.lock = threading.RLock()
        self.rng = random.Random()
        self.day = None                 # DayEngine, set by the judges router (sim clock + timers)
        self.loop = None                # event loop, for real-time deliveries
        self.on_arrival = None          # async fn(po): the truck is at the back door
        self.pantry = None              # pantry.Pantry: ingredient-level orders (the real café)
        self._seq = 0

    # ----- orders on their way survive a server restart (drafts are simply planned again) -----
    def _orders_file(self):
        return self.pantry.state_path.with_name(self.pantry.state_path.stem + "_orders.json")

    def save_open(self):
        if not self.pantry:
            return
        rows = [p for p in list(self.pos.values()) if p["status"] in ("ordered", "delayed")]
        try:
            f = self._orders_file()
            tmp = f.with_suffix(".tmp")
            tmp.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
            tmp.replace(f)
        except OSError:
            pass

    def load_open(self):
        """Server start: what was signed before still arrives, on its day (or the first morning after it)."""
        try:
            rows = json.loads(self._orders_file().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        for po in rows:
            if not po.get("deliver_date"):            # an emergency courier that was on the road
                po["deliver_date"], po["deliver_min"] = po.get("sim_date") or self.pantry.today, 7 * 60 + 15
            po["eta_mode"], po["eta"] = "date", None
            po["eta_label"] = self._slot_label(po["deliver_date"], po["deliver_min"])
            self.pos[po["po_id"]] = po
            self._seq = max(self._seq, int(po["po_id"].split("-")[-1]))

    def _log(self, event, po, **extra):
        if event != "PO_DRAFTED":
            self.save_open()
        try:
            self.data.log_event(event, po_id=po["po_id"], status=po["status"], supplier=po["supplier"],
                                items=[f"{i['item_code']}x{i['qty']}" for i in po["items"]],
                                total_cost_jod=po["total_cost_jod"], eta=po.get("eta_label"), **extra)
        except NotSupported:
            pass

    def _price(self, items):
        menu = {m["item_code"]: m for m in self.data.get_menu()}
        out = []
        if self.pantry and items and all(str(it.get("item_code", "")) in self.pantry.ing for it in items):
            from .pantry import fmt_qty
            for it in items:
                i = self.pantry.ing[str(it["item_code"])]
                qty = round(float(it.get("qty", 0)), 2)
                if qty <= 0:
                    continue
                if qty > 20000:                 # a week of water for a busy café is ~2400 bottles
                    raise ValueError(f"Invalid qty {qty} for {i['code']}")
                out.append({"item_code": i["code"], "name_en": i["name_en"], "name_ar": i["name_ar"], "qty": qty,
                            "unit": i["unit"], "qty_label": fmt_qty(qty, i["unit"]), "unit_cost_jod": i["unit_cost"],
                            "line_cost_jod": round(i["unit_cost"] * qty, 3),
                            "stock_at_draft": round(self.pantry.on_hand(i["code"]), 2)})
            if not out:
                raise ValueError("A purchase order needs at least one item")
            return out
        for it in items:
            code, qty = str(it.get("item_code", "")), int(it.get("qty", 0))
            m = menu.get(code)
            if not m:
                raise ValueError(f"Unknown item_code {code}")
            if qty == 0:
                continue
            if not 1 <= qty <= 500:
                raise ValueError(f"Invalid qty {qty} for {code}")
            out.append({"item_code": code, "name_en": m["name_en"], "name_ar": m.get("name_ar"), "qty": qty,
                        "unit_cost_jod": m.get("cost_jod") or 0,
                        "line_cost_jod": round((m.get("cost_jod") or 0) * qty, 3),
                        "stock_at_draft": m.get("stock_qty"), "reorder_level": m.get("reorder_level")})
        if not out:
            raise ValueError("A purchase order needs at least one item")
        return out

    def view(self, po):
        from .pantry import KIND_AR
        return {**po, "status_ar": PO_STATUS_AR.get(po["status"], po["status"]),
                "kind_ar": KIND_AR.get(po.get("kind"), "")}

    @staticmethod
    def _slot_label(d, m):
        if not d or m is None:
            return None
        from .pantry import WEEKDAYS_AR
        dd = datetime.fromisoformat(d).date()
        return f"{WEEKDAYS_AR[dd.weekday()]} {d} {_hhmm(m)}"

    def list(self, status=None):
        with self.lock:
            pos = sorted(self.pos.values(), key=lambda p: p["created_at"], reverse=True)
            return [self.view(p) for p in pos if not status or p["status"] == status
                    or (status == "open" and p["status"] in OPEN_PO)]

    def get(self, po_id):
        with self.lock:
            po = self.pos.get(po_id)
            if not po:
                raise KeyError(po_id)
            return po

    def incoming(self):
        """item_code -> what is already ordered (draft or on its way), for the inventory view."""
        out = {}
        with self.lock:
            for po in sorted(self.pos.values(), key=lambda p: p["created_at"]):
                if po["status"] not in OPEN_PO:
                    continue
                for it in po["items"]:
                    cur = out.setdefault(it["item_code"], {"qty": 0, "po_id": po["po_id"], "status": po["status"],
                                                           "eta": po.get("eta"), "eta_label": po.get("eta_label")})
                    cur["qty"] += it["qty"]
        return out

    def suggest(self):
        """Low or out items not already on an open purchase order, with a quantity that brings them
        back to about three times their reorder level."""
        if self.pantry:
            return []                  # the agent plans ingredient orders per supplier (pantry.plan)
        covered = self.incoming()
        short = [m for m in self.data.get_menu() if m["stock_status"] in ("LOW", "OUT") and m["item_code"] not in covered]
        short.sort(key=lambda m: (m["stock_status"] != "OUT", m["stock_qty"]))
        return [{"item_code": m["item_code"], "qty": max(6, int(m["reorder_level"]) * 3 - int(m["stock_qty"]))}
                for m in short]

    def draft(self, items=None, by="agent", note="", supplier=None, kind="planned", deliver_date=None,
              deliver_min=None, fee=0.0, reason_lines=None):
        """New draft for the manager. items=None: the agent picks what is low. Returns the draft or None."""
        with self.lock:
            items = items if items is not None else self.suggest()
            if not items:
                return None
            lines = self._price(items)
            if self.pantry and supplier:       # two agents saw the same gap: one order is enough
                codes = {l["item_code"] for l in lines}
                today = self.day.today.isoformat() if self._sim() else None
                for p in self.pos.values():
                    if p.get("supplier_id") == supplier and p.get("kind") == kind and p["status"] in OPEN_PO \
                            and p.get("deliver_date") == deliver_date and p.get("sim_date") == today \
                            and codes <= {l["item_code"] for l in p["items"]}:
                        return None
            self._seq += 1
            sup = (self.pantry.suppliers.get(supplier) if self.pantry and supplier else None) or {}
            fee = float(fee or 0)
            po = {"po_id": f"PO-{self._seq:03d}", "created_at": _now(), "created_by": by, "status": "draft",
                  "supplier": sup.get("name_ar") or SUPPLIER["name"], "supplier_id": supplier, "kind": kind,
                  "deliver_date": deliver_date, "deliver_min": deliver_min, "fee_jod": fee, "items": lines,
                  "total_cost_jod": round(sum(l["line_cost_jod"] for l in lines) + fee, 3), "note": note,
                  "reason_lines": reason_lines or [],
                  "sim_date": self.day.today.isoformat() if self._sim() else None,
                  "eta": None, "eta_label": self._slot_label(deliver_date, deliver_min),
                  "history": [{"ts": _now(), "status": "draft", "by": by}]}
            self.pos[po["po_id"]] = po
            self._log("PO_DRAFTED", po, by=by)
        if self.decisions:
            names = ", ".join(l["name_en"] for l in lines[:5]) + ("…" if len(lines) > 5 else "")
            self.decisions.record("purchasing", "purchase_order", f"Draft {po['po_id']} for {len(lines)} low items",
                                  [{"tool": "inventory.check_low", "ok": True, "note": names},
                                   {"tool": "purchase_order.draft", "ok": True, "note": po["po_id"]}],
                                  f"{po['total_cost_jod']:.2f} JOD · waiting for manager approval", "medium")
        return self.view(po)

    def edit(self, po_id, items, note="", by="manager"):
        with self.lock:
            po = self.get(po_id)
            if po["status"] != "draft":
                raise ValueError(f"{po_id} is {po['status']}: only drafts can be edited")
            po["items"] = self._price(items)
            po["total_cost_jod"] = round(sum(l["line_cost_jod"] for l in po["items"]), 3)
            po["history"].append({"ts": _now(), "status": "edited", "by": by, "note": note})
            self._log("PO_EDITED", po, by=by, note=note)
            return self.view(po)

    def reject(self, po_id, note="", by="manager"):
        with self.lock:
            po = self.get(po_id)
            if po["status"] != "draft":
                raise ValueError(f"{po_id} is already {po['status']}")
            po["status"], po["decided_at"], po["decision_note"] = "rejected", _now(), note
            po["history"].append({"ts": _now(), "status": "rejected", "by": by, "note": note})
            self._log("PO_REJECTED", po, by=by, note=note)
            return self.view(po)

    # ----- approval -> supplier -> delivery -----
    def _sim(self):
        return self.day is not None and self.day.running

    def approve(self, po_id, note="", by="manager"):
        with self.lock:
            po = self.get(po_id)
            if po["status"] != "draft":
                raise ValueError(f"{po_id} is already {po['status']}")
            po["status"], po["decided_at"], po["decision_note"], po["approved_by"] = "ordered", _now(), note, by
            late = self.rng.random() < (DELAY_PROB if po.get("kind") != "emergency" else 0.1)
            today = self.day.today.isoformat() if self._sim() else None
            if po.get("deliver_date") and self._sim() and po["deliver_date"] > today:
                # a planned delivery on another day: the morning of that day schedules the truck
                po["eta_mode"], po["eta"] = "date", None
                po["eta_label"] = self._slot_label(po["deliver_date"], po["deliver_min"])
            elif po.get("deliver_date") and self._sim():
                eta_min = max(5, int(po["deliver_min"] - self.day.clock))
                po["eta_mode"], po["eta_sim_min"] = "sim", self.day.clock + eta_min
                po["eta_label"] = _hhmm(self.day.clock + eta_min)
                self.day.later(eta_min, self._arrive_cb, po_id)
            elif self._sim():
                eta_min = int(self.pantry.suppliers.get(po.get("supplier_id"), {}).get("eta_min") or 0) \
                    if self.pantry and po.get("kind") == "emergency" else 0
                eta_min = eta_min or self.rng.randint(25, 45)
                eta_min = self.rng.randint(int(eta_min * 0.8), int(eta_min * 1.2) + 1)
                po["eta_mode"], po["eta_sim_min"] = "sim", self.day.clock + eta_min
                po["eta"], po["eta_label"] = None, _hhmm(self.day.clock + eta_min)
                self.day.later(eta_min, self._arrive_cb, po_id)
                if late:
                    self.day.later(max(1, int(eta_min * 0.6)), self._delay_cb, po_id, self.rng.randint(15, 30))
            else:
                at = datetime.now() + timedelta(seconds=REAL_ETA_S)
                po["eta_mode"], po["eta"] = "real", at.isoformat(timespec="seconds")
                po["eta_label"] = at.strftime("%H:%M:%S")
                self._later_real(REAL_ETA_S, self._arrive_cb, po_id)
                if late:
                    self._later_real(REAL_ETA_S * 0.6, self._delay_cb, po_id, None)
            po["history"].append({"ts": _now(), "status": "ordered", "by": by, "note": note})
            self._log("PO_APPROVED", po, by=by, note=note)
            return self.view(po)

    def _later_real(self, seconds, fn, *args):
        loop = self.loop
        if not loop or loop.is_closed():
            return
        def fire():
            asyncio.ensure_future(fn(*args))
        try:
            if asyncio.get_running_loop() is loop:
                loop.call_later(seconds, fire)
                return
        except RuntimeError:
            pass
        loop.call_soon_threadsafe(loop.call_later, seconds, fire)

    async def _delay_cb(self, po_id, minutes):
        try:
            self.delay(po_id, minutes, by="supplier")
        except (KeyError, ValueError):
            pass

    def delay(self, po_id, minutes=None, by="supplier", reason="traffic"):
        """The supplier says the truck will be late: new ETA, supplier_delay event."""
        with self.lock:
            po = self.get(po_id)
            if po["status"] not in ("ordered", "delayed"):
                raise ValueError(f"{po_id} is {po['status']}: nothing to delay")
            po["status"] = "delayed"
            po["delays"] = int(po.get("delays") or 0) + 1
            if po.get("eta_mode") == "sim" and self._sim():
                minutes = int(minutes or 20)
                po["eta_sim_min"] = (po.get("eta_sim_min") or self.day.clock) + minutes
                po["eta_label"] = _hhmm(po["eta_sim_min"])
                po["arrival_gen"] = int(po.get("arrival_gen") or 0) + 1
                self.day.later(max(1, po["eta_sim_min"] - self.day.clock), self._arrive_cb, po_id, po["arrival_gen"])
                late_by = f"{minutes} min"
            else:
                seconds = float(minutes * 60) if minutes else REAL_ETA_S * 0.6
                base = datetime.fromisoformat(po["eta"]) if po.get("eta") else datetime.now()
                at = max(base, datetime.now()) + timedelta(seconds=seconds)
                po["eta"], po["eta_label"] = at.isoformat(timespec="seconds"), at.strftime("%H:%M:%S")
                po["arrival_gen"] = int(po.get("arrival_gen") or 0) + 1
                self._later_real((at - datetime.now()).total_seconds(), self._arrive_cb, po_id, po["arrival_gen"])
                late_by = f"{round(seconds)} s"
            po["history"].append({"ts": _now(), "status": "delayed", "by": by, "note": reason})
            self._log("PO_DELAYED", po, by=by, reason=reason, late_by=late_by)
            return self.view(po)

    def schedule_today(self, po_id, minute):
        """The morning of a planned delivery day: the truck is booked on today's sim clock."""
        with self.lock:
            po = self.get(po_id)
            if po["status"] not in ("ordered", "delayed") or not self._sim():
                raise ValueError(f"{po_id} is {po['status']}")
            po["eta_mode"], po["eta_sim_min"] = "sim", float(minute)
            po["eta_label"] = _hhmm(minute)
            po["arrival_gen"] = int(po.get("arrival_gen") or 0) + 1
            self.day.later(max(1, minute - self.day.clock), self._arrive_cb, po_id, po["arrival_gen"])
            if self.rng.random() < DELAY_PROB * 0.6:
                self.day.later(max(1, (minute - self.day.clock) * 0.6), self._delay_cb, po_id, self.rng.randint(15, 40))
            return self.view(po)

    async def _arrive_cb(self, po_id, gen=0):
        with self.lock:
            po = self.pos.get(po_id)
            if not po or po["status"] not in ("ordered", "delayed") or int(po.get("arrival_gen") or 0) != gen:
                return                   # already received, or a later delay moved the ETA
        if self.on_arrival:
            await self.on_arrival(self.view(po))
        else:
            self.receive(po_id, by="supplier")

    def to_real_time(self):
        """The simulated day stopped: its timers are gone, so trucks still on the road arrive in real time."""
        with self.lock:
            for po in self.pos.values():
                if po["status"] in ("ordered", "delayed") and po.get("eta_mode") == "sim" and not po.get("deliver_date"):
                    at = datetime.now() + timedelta(seconds=REAL_ETA_S / 2)
                    po["eta_mode"], po["eta"], po["eta_label"] = "real", at.isoformat(timespec="seconds"), at.strftime("%H:%M:%S")
                    po["arrival_gen"] = int(po.get("arrival_gen") or 0) + 1
                    self._later_real(REAL_ETA_S / 2, self._arrive_cb, po["po_id"], po["arrival_gen"])

    def oldest_open(self):
        with self.lock:
            open_ = [p for p in self.pos.values() if p["status"] in ("ordered", "delayed")]
            return min(open_, key=lambda p: p["created_at"]) if open_ else None

    def receive(self, po_id, by="staff"):
        """The delivery is in: restock every line. Returns (po, stock changes)."""
        with self.lock:
            po = self.get(po_id)
            if po["status"] == "delivered":
                raise ValueError(f"{po_id} was already received")
            if po["status"] not in ("ordered", "delayed"):
                raise ValueError(f"{po_id} is {po['status']}: approve it first")
            if self.pantry and all(i["item_code"] in self.pantry.ing for i in po["items"]):
                changes = self.pantry.receive(po["items"], po["po_id"], by=by)
            else:
                changes = self.data.restock([{"item_code": i["item_code"], "qty": i["qty"]} for i in po["items"]],
                                            po["supplier"], by=by)
            po["status"], po["delivered_at"] = "delivered", _now()
            po["history"].append({"ts": _now(), "status": "delivered", "by": by})
            self._log("PO_DELIVERED", po, by=by)
            return self.view(po), changes


# ---------------------------------------------------------------- lost & found
class LostFound:
    """Built from the activity log: a table turning "Left Behind" opens an entry, the table being
    cleared moves it to the lost & found shelf, staff mark it returned to its owner."""

    def __init__(self, data):
        self.data = data
        self.items: dict[str, dict] = {}
        self.lock = threading.Lock()
        self.push = None           # set by the app: live {"type": "item_event"}
        self._seq = 0
        for t in data.get_tables():
            lb = t.get("left_behind")
            if lb:
                self._open(t["table_id"], lb.get("object", "item"), lb.get("detected_at") or _now(), "camera")

    def _open(self, table_id, obj, ts, by):
        self._seq += 1
        e = {"lost_id": f"L-{self._seq:03d}", "table_id": table_id, "object": obj or "item", "detected_at": ts,
             "detected_by": by, "status": "on_table", "stored_at": None, "returned_at": None, "note": ""}
        self.items[e["lost_id"]] = e
        return e

    def view(self, e):
        return {**e, "status_ar": LOST_STATUS_AR.get(e["status"], e["status"])}

    def _emit(self, e):
        if self.push:
            try:
                self.push({"type": "item_event", **self.view(e), "ts": _now()})
            except Exception:
                pass

    def on_audit(self, entry):
        """Called for every adapter log entry, inside the adapter's lock: memory only, no adapter calls."""
        if entry.get("event") != "TABLE_STATE":
            return
        tid, old, new = entry.get("table_id"), entry.get("old"), entry.get("new")
        with self.lock:
            on_table = [e for e in self.items.values() if e["table_id"] == tid and e["status"] == "on_table"]
            if new == "Left Behind":
                obj = entry.get("object") or "item"
                if any(e["object"] == obj for e in on_table):
                    return
                e = self._open(tid, obj, entry.get("ts") or _now(), entry.get("by") or "camera")
            elif old == "Left Behind" and on_table:
                e = on_table[-1]
                for x in on_table:
                    x["status"], x["stored_at"] = "stored", entry.get("ts") or _now()
                    x["stored_by"] = entry.get("by") or "staff"
            else:
                return
        self._emit(e)

    def list(self, status=None):
        with self.lock:
            out = sorted(self.items.values(), key=lambda e: e["detected_at"], reverse=True)
            return [self.view(e) for e in out if not status or e["status"] == status]

    def returned(self, lost_id, note="", by="staff"):
        with self.lock:
            e = self.items.get(lost_id)
            if not e:
                raise KeyError(lost_id)
            if e["status"] == "returned":
                raise ValueError(f"{lost_id} was already returned")
            e["status"], e["returned_at"], e["note"], e["returned_by"] = "returned", _now(), note[:200], by
        try:
            self.data.log_event("ITEM_RETURNED", lost_id=lost_id, table_id=e["table_id"], object=e["object"], by=by,
                                note=note[:200])
        except NotSupported:
            self._emit(e)              # no activity log: push the change directly
        return self.view(e)


# ---------------------------------------------------------------- HTTP
class PoItem(BaseModel):
    item_code: str
    qty: int = Field(ge=0, le=500)


class PoDraft(BaseModel):
    items: list[PoItem] | None = None       # none = let the agent pick the low items
    note: str = Field(default="", max_length=300)


class PoEdit(BaseModel):
    items: list[PoItem] = Field(min_length=1, max_length=60)
    note: str = Field(default="", max_length=300)


class PoDecision(BaseModel):
    note: str = Field(default="", max_length=300)
    by: str = Field(default="manager", max_length=40)


class PoDelay(BaseModel):
    minutes: int | None = Field(default=None, ge=1, le=240)
    reason: str = Field(default="traffic", max_length=100)


class LostReturn(BaseModel):
    note: str = Field(default="", max_length=200)
    by: str = Field(default="staff", max_length=40)


def make_inventory_router(data, procurement: Procurement, lost: LostFound, decisions, window=None) -> APIRouter:
    router = APIRouter()

    def call(fn, *a, **kw):
        try:
            return fn(*a, **kw)
        except NotSupported as e:
            raise HTTPException(501, str(e))
        except KeyError as e:
            raise HTTPException(404, f"Not found: {e}")
        except ValueError as e:
            raise HTTPException(409, str(e))

    @router.get("/api/inventory")
    @router.get("/inventory")
    def inventory():
        """Stock per item with sold today, demand per day, coverage and supplier ETA."""
        return call(inventory_view, data, procurement, window)

    @router.get("/api/purchase_orders")
    async def po_list(status: str | None = None):
        return procurement.list(status)

    @router.get("/api/purchase_orders/{po_id}")
    async def po_get(po_id: str):
        return procurement.view(call(procurement.get, po_id))

    @router.post("/api/purchase_orders/draft")
    async def po_draft(body: PoDraft = PoDraft()):
        items = [i.model_dump() for i in body.items] if body.items else None
        po = call(procurement.draft, items, "manager" if items else "agent", body.note)
        if not po:
            raise HTTPException(409, "Nothing is low and not already on order")
        return po

    @router.post("/api/purchase_orders/{po_id}/edit")
    async def po_edit(po_id: str, body: PoEdit):
        return call(procurement.edit, po_id, [i.model_dump() for i in body.items], body.note)

    @router.post("/api/purchase_orders/{po_id}/approve")
    async def po_approve(po_id: str, body: PoDecision = PoDecision()):
        return call(procurement.approve, po_id, body.note, body.by)

    @router.post("/api/purchase_orders/{po_id}/reject")
    async def po_reject(po_id: str, body: PoDecision = PoDecision()):
        return call(procurement.reject, po_id, body.note, body.by)

    @router.post("/api/purchase_orders/{po_id}/delay")
    async def po_delay(po_id: str, body: PoDelay = PoDelay()):
        return call(procurement.delay, po_id, body.minutes, "supplier", body.reason)

    @router.post("/api/purchase_orders/{po_id}/receive")
    async def po_receive(po_id: str):
        po, changes = call(procurement.receive, po_id, "staff")
        return {"po": po, "inventory": changes}

    @router.get("/api/lost_items")
    def lost_list(status: str | None = None):
        return lost.list(status)

    @router.post("/api/lost_items/{lost_id}/returned")
    def lost_returned(lost_id: str, body: LostReturn = LostReturn()):
        return call(lost.returned, lost_id, body.note, body.by)

    @router.get("/api/decisions")
    def decision_list(limit: int = 100, source: str | None = None, risk: str | None = None):
        return decisions.list(limit, source, risk)

    @router.get("/api/menu/modifiers")
    def modifiers():
        return call(data.get_modifiers)

    return router
