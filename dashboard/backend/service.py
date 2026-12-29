"""Table service: call waiter, bill request, open tab, staff alert cards (specs.txt §1 and §2).

    POST /api/call_staff      {table_id, reason?}   (also POST /call_staff)
    POST /api/bill/request    {table_id}            (also POST /bill/request)
    GET  /api/tab?table=T1                          (also GET /tab)  open bill with a live total
    GET  /api/staff/alerts?status=open|done|all     cards for the dashboard
    GET  /api/staff/alerts/{id}                     one card (the guest page polls it)
    POST /api/staff/alerts/{id}/done                staff closed it ("Done" button)

The first three are guest actions: they need the table session from the NFC tap (X-Table-Session).

Alerts are kept in memory. Every change is written to the activity log, which the event bus turns
into the live events call_staff / bill_requested / staff_alert_done on /ws/dashboard.
"""
import itertools
import threading
from datetime import datetime

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from .adapters import NotSupported

KIND_AR = {"call_staff": "استدعاء نادل", "bill_requested": "طلب الحساب", "assist_door": "مساعدة عند الباب",
           "approval_wait": "طلب ينتظر الموافقة", "need": "احتياج زبون", "loyalty_reward": "مكافأة ولاء"}
REASON_AR = {"": "", "help": "مساعدة", "water": "ماء", "order": "يريد أن يطلب", "cleaning": "تنظيف",
             "wheelchair": "كرسي متحرك", "child_seat": "كرسي أطفال", "question": "سؤال"}


def _now():
    return datetime.now().isoformat(timespec="seconds")


class CallStaff(BaseModel):
    table_id: str
    reason: str = Field(default="", max_length=60)


class BillRequest(BaseModel):
    table_id: str


class AlertDone(BaseModel):
    by: str = Field(default="staff", max_length=40)
    note: str = Field(default="", max_length=200)


class StaffDesk:
    def __init__(self, data):
        self.data = data
        self.alerts: dict[str, dict] = {}
        self.closed_orders: set[str] = set()     # orders already paid (their tab was closed)
        self._ids = itertools.count(1)
        self._lock = threading.Lock()
        self.listeners = []          # called with each NEW card (the day simulation dispatches staff)
        self.done_listeners = []     # called with each card staff closed (ends sessions, spends points)

    def _log(self, event, **details):
        try:
            self.data.log_event(event, **details)
        except NotSupported:
            pass

    def _tables(self):
        return [t["table_id"] for t in self.data.get_tables()] + ["T15"]      # T15: test orders, not on the floor

    def open_alert(self, kind, table_id, reason="", by="guest", extra=None):
        """Opens a card. One open card per table and kind: repeated taps return the same card."""
        table_id = (table_id or "").strip().upper() or None
        if table_id and table_id not in self._tables():
            raise KeyError(table_id)
        with self._lock:
            for a in self.alerts.values():
                if a["status"] == "open" and a["kind"] == kind and a["table_id"] == table_id:
                    a["repeats"] += 1
                    return a, False
            aid = f"S-{next(self._ids)}"
            a = {"alert_id": aid, "kind": kind, "kind_ar": KIND_AR.get(kind, kind), "table_id": table_id,
                 "reason": reason, "reason_ar": REASON_AR.get(reason, reason), "by": by, "status": "open",
                 "created_at": _now(), "done_at": None, "done_by": None, "repeats": 0, **(extra or {})}
            if kind == "bill_requested" and table_id:
                a["tab"] = self.tab(table_id)
            self.alerts[aid] = a
        event = {"call_staff": "CALL_STAFF", "bill_requested": "BILL_REQUESTED"}.get(kind, "STAFF_ALERT")
        self._log(event, alert_id=aid, table_id=table_id, kind=kind, reason=reason, by=by,
                  **({"total_jod": a["tab"]["total_jod"]} if "tab" in a else {}))
        for fn in self.listeners:
            try:
                fn(a)
            except Exception:
                pass
        return a, True

    def done(self, alert_id, by="staff", note=""):
        with self._lock:
            a = self.alerts.get(alert_id)
            if not a:
                raise KeyError(alert_id)
            if a["status"] != "open":
                raise ValueError(f"{alert_id} is already done")
            a.update(status="done", done_at=_now(), done_by=by, note=note)
            if a["kind"] == "bill_requested":          # bill settled: the tab starts again from zero
                self.closed_orders.update(l["order_id"] for l in (a.get("tab") or {}).get("orders", []))
        self._log("STAFF_ALERT_DONE", alert_id=alert_id, table_id=a["table_id"], kind=a["kind"], by=by)
        for fn in self.done_listeners:
            fn(a)
        return a

    def list(self, status="open"):
        out = [a for a in self.alerts.values() if status in ("all", None) or a["status"] == status]
        return sorted(out, key=lambda a: a["created_at"], reverse=True)[:100]

    def close_served(self, table_id):
        """T15, a new test guest: what the last one already got is not on this bill."""
        for o in self.data.get_orders(table_id, include_done=True):
            if o.get("prep_status") == "picked_up":
                self.closed_orders.add(o["order_id"])

    def close_table(self, table_id):
        """Guests left: everything on the table is closed (used by the simulation)."""
        for o in self.data.get_orders(table_id, include_done=True):
            self.closed_orders.add(o["order_id"])

    def tab(self, table_id):
        table_id = table_id.strip().upper()
        if table_id not in self._tables():
            raise KeyError(table_id)
        orders = [o for o in self.data.get_orders(table_id, include_done=True)
                  if o["status"] != "rejected" and o["order_id"] not in self.closed_orders]
        lines = [{"order_id": o["order_id"], "pickup_no": o.get("pickup_no"), "status": o["status"],
                  "prep_status": o.get("prep_status"), "total_jod": o["total_jod"],
                  "items": [{"name_ar": l.get("name_ar"), "name_en": l.get("name_en"), "qty": l["qty"],
                             "line_total_jod": l.get("line_total_jod"), "mods_ar": l.get("mods_ar") or "",
                             "auto": l.get("auto") or ""} for l in o["items"]]} for o in orders]
        confirmed = round(sum(o["total_jod"] for o in orders if o["status"] == "approved"), 2)
        pending = round(sum(o["total_jod"] for o in orders if o["status"] == "pending"), 2)
        return {"table_id": table_id, "orders": lines, "total_jod": confirmed, "pending_jod": pending,
                "currency": "JOD", "updated_at": _now()}


def make_service_router(desk: StaffDesk, guard=lambda request, table_id: None) -> APIRouter:
    r = APIRouter()

    def call(fn, *a, **kw):
        try:
            return fn(*a, **kw)
        except KeyError as e:
            raise HTTPException(404, f"Not found: {e}")
        except ValueError as e:
            raise HTTPException(409, str(e))
        except NotSupported as e:
            raise HTTPException(501, str(e))

    @r.post("/api/call_staff")
    @r.post("/call_staff")
    def call_staff(body: CallStaff, request: Request):
        guard(request, body.table_id)
        a, new = call(desk.open_alert, "call_staff", body.table_id, body.reason.strip().lower())
        return {"ok": True, "new": new, "alert": a}

    @r.post("/api/bill/request")
    @r.post("/bill/request")
    def bill_request(body: BillRequest, request: Request):
        guard(request, body.table_id)
        a, new = call(desk.open_alert, "bill_requested", body.table_id)
        return {"ok": True, "new": new, "alert": a}

    @r.get("/api/tab")
    @r.get("/tab")
    def tab(table: str, request: Request):
        guard(request, table)
        return call(desk.tab, table)

    @r.get("/api/staff/alerts")
    def alerts(status: str = "open"):
        return desk.list(status)

    @r.get("/api/staff/alerts/{alert_id}")
    def alert(alert_id: str):
        a = desk.alerts.get(alert_id)
        if not a:
            raise HTTPException(404, f"Not found: {alert_id}")
        return a

    @r.post("/api/staff/alerts/{alert_id}/done")
    def alert_done(alert_id: str, body: AlertDone = AlertDone()):
        return call(desk.done, alert_id, body.by, body.note)

    return r
