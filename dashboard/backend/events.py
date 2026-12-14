"""Live event bus for the dashboard channel (WS /ws/dashboard).

Every write the adapter logs (audit entry) is turned into the event names agreed in specs.txt
section 3 and pushed to every open dashboard / judges page, together with a "refresh" hint and
fresh KPIs. Adapter writes happen on worker threads, so pushes are handed to the event loop.

Message shape on the dashboard channel (all flat JSON):
    {"type": "<event name>", "ts": "...", ...fields}
"""
import asyncio
import json
from datetime import datetime

# specs.txt section 3. Names without a source yet are reserved for the next batches.
SPEC_EVENTS = ["table_state", "door_count", "order_created", "item_delivered", "item_removed", "call_staff",
               "bill_requested", "inventory_low", "supplier_delay", "offer_draft", "approval", "nfc_tap",
               "nfc_rejected", "item_unattended", "feedback"]

# audit event -> what the page should reload
REFRESH = {"TABLE_STATE": ["tables", "audit"], "ORDER_CREATED": ["tables", "approvals", "audit"],
           "APPROVAL_REQUESTED": ["approvals", "tables", "audit"], "ORDER_AUTO_APPROVED": ["tables", "menu", "audit"],
           "APPROVAL_DECIDED": ["approvals", "tables", "menu", "audit"], "PREP_STATUS": ["tables", "audit"],
           "INVENTORY_LOW": ["menu", "audit"], "INVENTORY_RESTOCK": ["menu", "audit"],
           "GUEST_SEATED": ["tables", "audit"], "VISION_INGEST": ["vision", "tables", "audit"],
           "DOOR_ENTRY": ["audit"], "CALL_STAFF": ["alerts", "audit"], "BILL_REQUESTED": ["alerts", "audit"],
           "STAFF_ALERT": ["alerts", "audit"], "STAFF_ALERT_DONE": ["alerts", "audit"],
           "APPROVAL_EDITED": ["approvals", "tables", "audit"], "DAY_OPENED": ["inventory", "audit"],
           "ITEM_RETURNED": ["lost", "audit"],
           **{e: ["purchasing", "inventory", "audit"] for e in ("PO_DRAFTED", "PO_EDITED", "PO_APPROVED", "PO_REJECTED",
                                                                "PO_DELAYED")},
           "PO_DELIVERED": ["purchasing", "inventory", "menu", "audit"]}
REFRESH["INVENTORY_LOW"] = ["menu", "inventory", "audit"]
REFRESH["INVENTORY_RESTOCK"] = ["menu", "inventory", "audit"]
for _e in ("ORDER_AUTO_APPROVED", "APPROVAL_DECIDED"):
    REFRESH[_e] = REFRESH[_e] + ["inventory"]
REFRESH["TABLE_STATE"] = ["tables", "lost", "audit"]


def _now():
    return datetime.now().isoformat(timespec="seconds")


def to_spec_events(entry: dict) -> list[dict]:
    """One audit entry -> zero or more spec events."""
    e, d = entry.get("event"), {k: v for k, v in entry.items() if k not in ("event",)}
    out = []
    if e == "TABLE_STATE":
        out.append({"type": "table_state", "table_id": d.get("table_id"), "old": d.get("old"), "new": d.get("new"),
                    "by": d.get("by", "staff"), "since": d.get("ts")})
        if d.get("new") == "Left Behind":
            out.append({"type": "item_unattended", "table_id": d.get("table_id"),
                        "object": d.get("object") or "item", "by": d.get("by", "staff")})
    elif e == "ORDER_CREATED":
        out.append({"type": "order_created", "order_id": d.get("order_id"), "table_id": d.get("table_id"),
                    "source": d.get("source"), "pickup_no": d.get("pickup_no")})
    elif e == "APPROVAL_REQUESTED":
        out.append({"type": "approval", "status": "pending", "approval_id": d.get("approval_id"),
                    "order_id": d.get("order_id"), "table_id": d.get("table_id"), "triggers": d.get("triggers", [])})
    elif e == "ORDER_AUTO_APPROVED":
        out.append({"type": "approval", "status": "auto_approved", "order_id": d.get("order_id"),
                    "table_id": d.get("table_id")})
    elif e == "APPROVAL_DECIDED":
        out.append({"type": "approval", "status": d.get("decision"), "approval_id": d.get("approval_id"),
                    "order_id": d.get("order_id"), "table_id": d.get("table_id"), "note": d.get("note", "")})
    elif e == "PREP_STATUS" and d.get("new") == "picked_up":
        out.append({"type": "item_delivered", "order_id": d.get("order_id"), "table_id": d.get("table_id")})
    elif e == "INVENTORY_LOW":
        out.append({"type": "inventory_low", "item_code": d.get("item_code"), "name": d.get("name"),
                    "stock_qty": d.get("stock_qty"), "reorder_level": d.get("reorder_level"),
                    "status": d.get("status")})
    elif e == "GUEST_SEATED":
        out.append({"type": "door_count", "table_id": d.get("table_id"), "entered": d.get("guests"),
                    "by": d.get("by", "sim")})
    elif e == "DOOR_ENTRY":
        out.append({"type": "door_count", "table_id": None, "entered": d.get("guests"), "by": d.get("by", "camera"),
                    "wheelchair": bool(d.get("wheelchair"))})
    elif e in ("CALL_STAFF", "BILL_REQUESTED", "STAFF_ALERT"):
        name = {"CALL_STAFF": "call_staff", "BILL_REQUESTED": "bill_requested"}.get(e, "staff_alert")
        out.append({"type": name, "alert_id": d.get("alert_id"), "table_id": d.get("table_id"),
                    "kind": d.get("kind"), "reason": d.get("reason", ""), "by": d.get("by", "guest"),
                    **({"total_jod": d["total_jod"]} if "total_jod" in d else {})})
    elif e == "APPROVAL_EDITED":
        out.append({"type": "approval", "status": "edited", "approval_id": d.get("approval_id"),
                    "order_id": d.get("order_id"), "table_id": d.get("table_id"), "triggers": d.get("triggers", []),
                    "before": d.get("before"), "after": d.get("after")})
    elif e and e.startswith("PO_"):
        po = {"po_id": d.get("po_id"), "status": d.get("status"), "supplier": d.get("supplier"),
              "items": d.get("items"), "total_cost_jod": d.get("total_cost_jod"), "eta": d.get("eta"),
              "by": d.get("by")}
        if e == "PO_DELAYED":
            out.append({"type": "supplier_delay", **po, "reason": d.get("reason"), "late_by": d.get("late_by")})
        out.append({"type": "purchase_order", "action": e[3:].lower(), **po})
    elif e == "ITEM_RETURNED":
        out.append({"type": "item_event", "lost_id": d.get("lost_id"), "table_id": d.get("table_id"),
                    "object": d.get("object"), "status": "returned", "by": d.get("by")})
    elif e == "STAFF_ALERT_DONE":
        out.append({"type": "staff_alert_done", "alert_id": d.get("alert_id"), "table_id": d.get("table_id"),
                    "kind": d.get("kind"), "by": d.get("by", "staff")})
    for ev in out:
        ev["ts"] = d.get("ts") or _now()
    return out


class EventBus:
    """Holds the dashboard sockets. emit_* may be called from any thread."""

    def __init__(self, kpi_provider=None):
        self.clients = set()
        self.loop: asyncio.AbstractEventLoop | None = None
        self.kpi_provider = kpi_provider
        self._pending_refresh: set[str] = set()
        self._flush_scheduled = False

    def bind_loop(self):
        if self.loop is None:
            try:
                self.loop = asyncio.get_running_loop()
            except RuntimeError:
                pass

    async def send(self, msg: dict):
        text = json.dumps(msg, ensure_ascii=False, default=str)
        for ws in list(self.clients):
            try:
                await ws.send_text(text)
            except Exception:
                self.clients.discard(ws)

    def _threadsafe(self, fn, *args):
        if not self.loop or self.loop.is_closed():
            return
        try:
            if asyncio.get_running_loop() is self.loop:
                fn(*args)
                return
        except RuntimeError:
            pass
        self.loop.call_soon_threadsafe(fn, *args)

    # ----- called by the adapter listener (any thread) -----
    def on_audit(self, entry: dict):
        self._threadsafe(self._handle_audit, entry)

    def _handle_audit(self, entry):
        for ev in to_spec_events(entry):
            asyncio.ensure_future(self.send(ev))
        what = REFRESH.get(entry.get("event"))
        if what:
            self._pending_refresh.update(what)
            if not self._flush_scheduled:     # coalesce bursts (one order = several entries)
                self._flush_scheduled = True
                self.loop.call_later(0.15, lambda: asyncio.ensure_future(self._flush()))

    async def _flush(self):
        self._flush_scheduled = False
        what, self._pending_refresh = sorted(self._pending_refresh), set()
        if what:
            await self.send({"type": "refresh", "what": what, "ts": _now()})
        await self.send_kpis()

    async def send_kpis(self):
        if self.kpi_provider and self.clients:
            try:
                await self.send({"type": "kpis", **self.kpi_provider(), "ts": _now()})
            except Exception:
                pass
