"""Mock adapter: menu from the real workbook, live-floor data from data/mock_data.json.

State is kept in memory, so approvals/stock changes reset when the server restarts.
"""
import copy
import json
import secrets
import threading
from datetime import datetime
from pathlib import Path

from .base import DataAdapter, PREP_STATUSES, TABLE_STATES
from .. import rules
from ..menu_loader import load_menu, stock_status


def _now():
    return datetime.now().isoformat(timespec="seconds")


class MockAdapter(DataAdapter):
    name = "mock"

    def __init__(self, mock_path: Path, menu_path: Path):
        with open(mock_path, encoding="utf-8") as f:
            self._seed = json.load(f)
        self._menu, self._schema = load_menu(menu_path)
        self._lock = threading.Lock()
        self.rules = self._seed["rules"]
        self.led_map = self._seed["led_map"]
        self.tables = {t["table_id"]: copy.deepcopy(t) for t in self._seed["tables"]}
        self.orders = {o["order_id"]: copy.deepcopy(o) for o in self._seed["orders"]}
        self.vision = copy.deepcopy(self._seed["vision"])
        self.approvals = {}
        self.audit = []
        self._seq, self._pickup = 2000, 100
        for order in self.orders.values():
            self._pickup += 1
            order.setdefault("prep_status", "new")
            order.setdefault("pickup_no", self._pickup)
            order.setdefault("source", "cashier")
            order["prep_updated_at"] = order["created_at"]
            if order["status"] == "pending":
                self._route_order(order)
        # Demo QR orders so the pickup flow can be tried straight away.
        for demo in self._seed.get("qr_orders", []):
            res = self.create_order(demo["table_id"], demo["items"], source="qr", note=demo.get("note", ""))
            if demo.get("prep_status", "new") != "new":
                self.set_prep_status(res["order"]["order_id"], demo["prep_status"])

    # ---------- helpers ----------
    @property
    def _menu_by_code(self):
        return {m["item_code"]: m for m in self._menu}

    def _log(self, event, **details):
        self.audit.insert(0, {"ts": _now(), "event": event, **details})

    def _route_order(self, order):
        """Pending order -> approval queue if any trigger fires, else auto-approve.
        Returns (triggers, approval_or_None)."""
        table = self.tables.get(order["table_id"])
        triggers = rules.evaluate(order, self._menu_by_code, table, self.rules)
        if triggers:
            aid = f"A-{order['order_id']}"
            self.approvals[aid] = {"approval_id": aid, "order_id": order["order_id"],
                                   "table_id": order["table_id"], "created_at": order["created_at"],
                                   "triggers": triggers, "status": "pending",
                                   "agent_summary": order.get("agent_summary", "")}
            self._log("APPROVAL_REQUESTED", approval_id=aid, order_id=order["order_id"],
                      triggers=[t["type"] for t in triggers])
            return triggers, self.approvals[aid]
        self._apply_order(order)
        order["status"] = "approved"
        order["approval"] = "auto"
        self._log("ORDER_AUTO_APPROVED", order_id=order["order_id"])
        return triggers, None

    def _apply_order(self, order):
        menu = self._menu_by_code
        for it in order["items"]:
            if menu[it["item_code"]]["stock_qty"] < it["qty"]:
                raise ValueError(f"Not enough stock for {menu[it['item_code']]['name_en']}")
        for it in order["items"]:
            m = menu[it["item_code"]]
            m["stock_qty"] -= it["qty"]
            m["stock_status"] = stock_status(m["stock_qty"], m["reorder_level"])
        t = self.tables.get(order["table_id"])
        if t and t["state"] == "Clean":
            t["state"] = "Occupied"

    def _order_view(self, order_id):
        o = self.orders.get(order_id)
        if not o:
            return None
        lines, subtotal, total = rules.order_totals(o, self._menu_by_code)
        return {"order_id": o["order_id"], "table_id": o["table_id"], "status": o["status"],
                "approval": o.get("approval"), "created_at": o["created_at"],
                "discount_pct": o.get("discount_pct", 0), "items": lines,
                "subtotal_jod": subtotal, "total_jod": total,
                "source": o.get("source", "cashier"), "note": o.get("note", ""),
                "pickup_no": o.get("pickup_no"), "prep_status": o.get("prep_status", "new"),
                "prep_updated_at": o.get("prep_updated_at", o["created_at"]),
                "approval_id": f"A-{o['order_id']}" if f"A-{o['order_id']}" in self.approvals else None}

    # ---------- menu ----------
    def get_menu(self):
        return self._menu

    def get_menu_schema(self):
        return self._schema

    # ---------- tables ----------
    def get_tables(self):
        out = []
        for t in self.tables.values():
            order = self._order_view(t["active_order_id"]) if t.get("active_order_id") else None
            order_allergens = sorted({a for l in (order["items"] if order else []) for a in l["allergens"]})
            declared = t.get("declared_allergies", [])
            conflicts = sorted({a for a in order_allergens if a.lower() in {d.lower() for d in declared}})
            pending = [a["approval_id"] for a in self.approvals.values()
                       if a["table_id"] == t["table_id"] and a["status"] == "pending"]
            out.append({
                "table_id": t["table_id"], "seats": t["seats"], "state": t["state"],
                "occupied": t["guests"] > 0, "guests": t["guests"],
                "led": self.led_map.get(t["state"], {"color": "off", "hex": "#9ca3af", "blink": False}),
                "accessibility": t.get("accessibility", []), "guest_needs": t.get("guest_needs", []),
                "declared_allergies": declared, "order_allergens": order_allergens,
                "allergen_conflicts": conflicts, "left_behind": t.get("left_behind"),
                "active_order": order, "pending_approvals": pending,
            })
        return out

    def get_table(self, table_id):
        t = next((x for x in self.get_tables() if x["table_id"] == table_id), None)
        if t is None:
            raise KeyError(table_id)
        return t

    def create_order(self, table_id, items, discount_pct=0.0, declared_allergies=None,
                     guests=None, note="", source="cashier", agent_summary=""):
        """New order from the cashier/agent. Goes through the same approval rules."""
        menu = self._menu_by_code
        if table_id not in self.tables:
            raise KeyError(table_id)
        if not items:
            raise ValueError("Order has no items")
        clean = []
        for it in items:
            code, qty = str(it.get("item_code", "")), int(it.get("qty", 0))
            if code not in menu:
                raise ValueError(f"Unknown item_code {code}")
            if not 1 <= qty <= 50:
                raise ValueError(f"Invalid qty {qty} for {code}")
            clean.append({"item_code": code, "qty": qty})
        if not 0 <= float(discount_pct or 0) < 1:
            raise ValueError("discount_pct must be between 0 and 1")
        with self._lock:
            t = self.tables[table_id]
            for a in declared_allergies or []:
                if a and a.lower() not in {d.lower() for d in t["declared_allergies"]}:
                    t["declared_allergies"].append(a)
            if guests:
                t["guests"] = int(guests)
            self._seq += 1
            self._pickup += 1
            now = _now()
            order = {"order_id": f"O-{self._seq}", "table_id": table_id, "created_at": now,
                     "discount_pct": float(discount_pct or 0), "items": clean, "status": "pending",
                     "source": source, "note": note, "agent_summary": agent_summary,
                     "pickup_no": self._pickup, "prep_status": "new", "prep_updated_at": now,
                     "token": secrets.token_urlsafe(12)}
            self.orders[order["order_id"]] = order
            t["active_order_id"] = order["order_id"]
            self._log("ORDER_CREATED", order_id=order["order_id"], table_id=table_id, source=source,
                      pickup_no=order["pickup_no"])
            triggers, approval = self._route_order(order)
        return {"order": self._order_view(order["order_id"]), "triggers": triggers,
                "approval_id": approval["approval_id"] if approval else None,
                "status": "pending_approval" if approval else "auto_approved",
                "token": order["token"]}

    # ---------- pickup flow ----------
    def get_orders(self, table_id=None, include_done=False):
        out = []
        for o in self.orders.values():
            if table_id and o["table_id"] != table_id:
                continue
            if not include_done and (o.get("prep_status") == "picked_up" or o["status"] == "rejected"):
                continue
            out.append(self._order_view(o["order_id"]))
        return sorted(out, key=lambda o: o["created_at"], reverse=True)

    def get_order_public(self, order_id, token):
        o = self.orders.get(order_id)
        if not o or not token or not secrets.compare_digest(o.get("token", ""), token):
            raise KeyError(order_id)
        return self._order_view(order_id)

    def set_prep_status(self, order_id, status):
        if status not in PREP_STATUSES:
            raise ValueError(f"Unknown prep status {status}")
        with self._lock:
            o = self.orders.get(order_id)
            if not o:
                raise KeyError(order_id)
            if o["status"] == "rejected":
                raise ValueError(f"{order_id} was rejected")
            if o["status"] != "approved":
                raise ValueError(f"{order_id} is waiting for approval; approve it first")
            old, o["prep_status"], o["prep_updated_at"] = o.get("prep_status", "new"), status, _now()
            self._log("PREP_STATUS", order_id=order_id, table_id=o["table_id"], old=old, new=status)
        return self._order_view(order_id)

    def set_table_state(self, table_id, state):
        if state not in TABLE_STATES:
            raise ValueError(f"Unknown state {state}")
        with self._lock:
            t = self.tables.get(table_id)
            if not t:
                raise KeyError(table_id)
            old, t["state"] = t["state"], state
            if state == "Clean":
                t.pop("left_behind", None)
            self._log("TABLE_STATE", table_id=table_id, old=old, new=state)
        return next(x for x in self.get_tables() if x["table_id"] == table_id)

    # ---------- approvals ----------
    def get_approvals(self, status=None):
        out = []
        for a in sorted(self.approvals.values(), key=lambda a: a["created_at"]):
            if status and a["status"] != status:
                continue
            out.append({**a, "order": self._order_view(a["order_id"])})
        return out

    def decide(self, approval_id, decision, note=""):
        if decision not in ("approve", "reject"):
            raise ValueError("decision must be 'approve' or 'reject'")
        with self._lock:
            a = self.approvals.get(approval_id)
            if not a:
                raise KeyError(approval_id)
            if a["status"] != "pending":
                raise ValueError(f"{approval_id} is already {a['status']}")
            order = self.orders[a["order_id"]]
            if decision == "approve":
                self._apply_order(order)          # raises if stock ran out meanwhile
                order["status"], order["approval"] = "approved", "human"
            else:
                order["status"], order["approval"] = "rejected", "human"
            a.update(status="approved" if decision == "approve" else "rejected",
                     decided_at=_now(), note=note)
            self._log("APPROVAL_DECIDED", approval_id=approval_id, order_id=order["order_id"],
                      decision=a["status"], note=note)
        return {**a, "order": self._order_view(a["order_id"])}

    # ---------- vision ----------
    def get_vision(self):
        return self.vision

    def ingest_vision(self, payload):
        if "detections" not in payload:
            raise ValueError("payload needs a 'detections' list")
        with self._lock:
            self.vision = {**payload, "timestamp": payload.get("timestamp") or _now()}
            self._log("VISION_INGEST", camera=payload.get("camera"), n=len(payload["detections"]))
        return self.vision

    def get_audit(self):
        return self.audit[:200]
