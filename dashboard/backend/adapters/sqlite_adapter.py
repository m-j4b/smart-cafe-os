"""SQLite adapter (Phase 2 starting point) for smart_cafe.db made by smart_cafe_os.py.

Read-only for now: menu, tables and decided approvals map onto the same JSON shape
as the mock adapter, so the frontend needs no changes. Writing decisions back and
live vision are not wired yet and return HTTP 501.
Select it with:  set DATA_SOURCE=sqlite
"""
import json
import sqlite3
from pathlib import Path

from .base import DataAdapter, NotSupported
from ..menu_loader import load_menu, stock_status


class SqliteAdapter(DataAdapter):
    name = "sqlite"

    def __init__(self, db_path: Path, menu_path: Path, led_map: dict):
        if not Path(db_path).exists():
            raise FileNotFoundError(f"Database not found: {db_path}")
        self.db_path = db_path
        self.led_map = led_map
        try:   # the workbook adds allergens, Arabic names etc. that the DB doesn't store
            items, self._schema = load_menu(menu_path)
            self._extra = {m["item_code"]: m for m in items}
        except FileNotFoundError:
            self._schema, self._extra = [], {}

    def _q(self, sql, args=()):
        con = sqlite3.connect(self.db_path)
        con.row_factory = sqlite3.Row
        try:
            return [dict(r) for r in con.execute(sql, args)]
        finally:
            con.close()

    def get_menu(self):
        out = []
        for r in self._q("SELECT item_id, name, category, price, stock FROM menu ORDER BY item_id"):
            base = dict(self._extra.get(r["item_id"], {}))
            base.update(item_code=r["item_id"], name_en=r["name"], category_en=r["category"],
                        price_jod=r["price"], stock_qty=r["stock"])
            base.setdefault("reorder_level", 0)
            base.setdefault("allergens", [])
            base.setdefault("dietary_tags", [])
            base["stock_status"] = stock_status(r["stock"], base["reorder_level"])
            out.append(base)
        return out

    def get_menu_schema(self):
        return self._schema

    def get_tables(self):
        rows = self._q("SELECT * FROM cafe_tables WHERE COALESCE(active, 1) = 1 ORDER BY rowid")
        out = []
        for t in rows:
            state = "Occupied" if t["status"] == "occupied" else "Clean"
            order = None
            if t.get("current_order_id"):
                o = self._q("SELECT * FROM orders WHERE order_id=?", (t["current_order_id"],))
                if o:
                    order = {"order_id": o[0]["order_id"], "status": o[0]["status"],
                             "total_jod": o[0]["total"], "items": self._order_items(o[0]["order_id"])}
            out.append({"table_id": t["table_id"], "seats": t["seats"], "state": state,
                        "occupied": bool(t.get("camera_occupied")) or state == "Occupied",
                        "guests": None, "led": self.led_map.get(state, {}),
                        "accessibility": [], "guest_needs": [], "declared_allergies": [],
                        "order_allergens": [], "allergen_conflicts": [], "left_behind": None,
                        "active_order": order, "pending_approvals": []})
        return out

    def _order_items(self, order_id):
        rows = self._q("""SELECT oi.item_id, m.name, oi.qty, oi.unit_price, oi.line_total
                          FROM order_items oi JOIN menu m USING(item_id) WHERE oi.order_id=?""", (order_id,))
        return [{"item_code": r["item_id"], "name_en": r["name"], "qty": r["qty"],
                 "unit_price_jod": r["unit_price"], "line_total_jod": r["line_total"],
                 "allergens": self._extra.get(r["item_id"], {}).get("allergens", [])} for r in rows]

    def get_approvals(self, status=None):
        rows = self._q("SELECT * FROM orders WHERE approval LIKE 'human:%' ORDER BY order_id")
        out = []
        for o in rows:
            st = "approved" if o["approval"] == "human:approved" else "rejected"
            if status and st != status:
                continue
            out.append({"approval_id": f"A-{o['order_id']}", "order_id": o["order_id"],
                        "table_id": o["table_id"], "created_at": o["created_at"], "status": st,
                        "triggers": [], "order": {"order_id": o["order_id"], "total_jod": o["total"],
                                                  "discount_pct": o["discount_pct"],
                                                  "items": self._order_items(o["order_id"])}})
        return out

    def get_audit(self):
        rows = self._q("SELECT ts, event, details FROM audit_log ORDER BY id DESC LIMIT 200")
        return [{"ts": r["ts"], "event": r["event"], **json.loads(r["details"] or "{}")} for r in rows]

    def get_table(self, table_id):
        t = next((x for x in self.get_tables() if x["table_id"] == table_id), None)
        if t is None:
            raise KeyError(table_id)
        return t

    def create_order(self, *args, **kwargs):
        raise NotSupported("Creating orders is not wired to smart_cafe.db yet")

    # Pickup flow: to wire it, add prep_status / pickup_no / token columns to `orders`.
    def get_orders(self, table_id=None, include_done=False):
        raise NotSupported("The pickup flow is not wired to smart_cafe.db yet")

    def get_order_public(self, order_id, token):
        raise NotSupported("The pickup flow is not wired to smart_cafe.db yet")

    def set_prep_status(self, order_id, status):
        raise NotSupported("The pickup flow is not wired to smart_cafe.db yet")

    def set_table_state(self, table_id, state, by="staff"):
        raise NotSupported("Table state changes are not wired to smart_cafe.db yet")

    def decide(self, approval_id, decision, note=""):
        raise NotSupported("Approvals are decided inside smart_cafe_os.py for now")

    def get_vision(self):
        raise NotSupported("Live vision feed not connected yet")

    def ingest_vision(self, payload):
        raise NotSupported("Live vision feed not connected yet")
