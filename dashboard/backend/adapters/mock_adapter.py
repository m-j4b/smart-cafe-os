"""Mock adapter: menu from the real workbook, live-floor data from data/mock_data.json.

State is kept in memory, so approvals/stock changes reset when the server restarts.
"""
import copy
import json
import math
import secrets
import threading
from datetime import datetime, timedelta
from pathlib import Path

from .base import DataAdapter, PREP_STATUSES, TABLE_STATES
from .. import rules
from ..menu_loader import load_menu, load_modifiers, stock_status
from ..vision import table_states


VIRTUAL_TABLE = "T15"


def _now():
    return datetime.now().isoformat(timespec="seconds")


class MockAdapter(DataAdapter):
    name = "mock"

    def __init__(self, mock_path: Path, menu_path: Path):
        with open(mock_path, encoding="utf-8") as f:
            self._seed = json.load(f)
        self._menu, self._schema = load_menu(menu_path)
        self.price_line = None               # modifiers.Modifiers.price_line, set by the app
        self.eta_hook = None                 # day_sim: ETA from the agent's plan of the stations
        self.menu_path = Path(menu_path)
        try:
            self._modifiers = load_modifiers(menu_path)
        except Exception:
            self._modifiers = []
        self._lock = threading.Lock()
        self.rules = self._seed["rules"]
        self.led_map = self._seed["led_map"]
        self.tables = {t["table_id"]: copy.deepcopy(t) for t in self._seed["tables"]}
        self.orders = {o["order_id"]: copy.deepcopy(o) for o in self._seed["orders"]}
        self.vision = copy.deepcopy(self._seed["vision"])
        self.approvals = {}
        self.audit = []
        self.listener = None          # set by the app: gets every audit entry (live event bus)
        self.clock_min = lambda: None  # set by the app: the café's sim minute (shared with Unity), None when closed
        self.lamp_for = None          # set by the app: table -> lamp (lamps.py), else the plain state colour
        self.on_consume = None        # set by the app: pantry.consume(items) when an order is approved
        self.clock_label = None       # set by the app: the café clock "HH:MM" (sim clock while a day runs)
        self.started_at = _now()
        for t in self.tables.values():
            t["state_since"] = self.started_at
        # Visitor counters for the KPI strip (since the server started = "today" for the mock).
        self.entrants = sum(t["guests"] for t in self.tables.values())
        self.arrivals = sum(1 for t in self.tables.values() if t["guests"] > 0)
        self.prep_minutes = {k: v for k, v in self._seed.get("prep_minutes", {}).items() if not k.startswith("_")}
        self._seq, self._pickup = 2000, 100
        self._rebase_seed_times()
        for order in self.orders.values():
            self._pickup += 1
            order.setdefault("prep_status", "new")
            order.setdefault("pickup_no", self._pickup)
            order.setdefault("source", "cashier")
            order["prep_updated_at"] = order["created_at"]
            order["prep_history"] = {"new": order["created_at"]}
            if order["status"] == "pending":
                self._route_order(order)
            elif order["status"] == "approved":
                order["prep_status"] = "picked_up"     # seed orders are from earlier: already served
                order["prep_history"]["picked_up"] = order["created_at"]
        # Demo QR orders so the pickup flow can be tried straight away.
        for demo in self._seed.get("qr_orders", []):
            res = self.create_order(demo["table_id"], demo["items"], source="qr", note=demo.get("note", ""))
            if demo.get("prep_status", "new") != "new":
                self.set_prep_status(res["order"]["order_id"], demo["prep_status"])
        # parties already in the café at start: tables with guests or an order
        self.arrivals = sum(1 for t in self.tables.values() if t["guests"] > 0 or t.get("active_order_id"))
        # T15 has no place in the café: test orders go there, so no simulated guest can take the table meanwhile.
        # It can hold an order, but get_tables() leaves it out: no seating, cameras, counts, map or lamp.
        self.tables[VIRTUAL_TABLE] = {"table_id": VIRTUAL_TABLE, "seats": 1, "state": "Occupied", "guests": 0,
                                      "declared_allergies": [], "active_order_id": None, "state_since": self.started_at}

    def _rebase_seed_times(self):
        """Seed orders carry a fixed date; move them to just before now (same spacing) so
        live timers and waits read like a café that is open right now."""
        stamps = [datetime.fromisoformat(o["created_at"]) for o in self.orders.values()]
        if not stamps:
            return
        shift = datetime.now() - timedelta(minutes=3) - max(stamps)
        move = lambda ts: (datetime.fromisoformat(ts) + shift).isoformat(timespec="seconds")
        for o in self.orders.values():
            o["created_at"] = move(o["created_at"])
        for t in self.tables.values():
            if t.get("left_behind", {}).get("detected_at"):
                t["left_behind"]["detected_at"] = move(t["left_behind"]["detected_at"])

    # ---------- helpers ----------
    @property
    def _menu_by_code(self):
        return {m["item_code"]: m for m in self._menu}

    def _log(self, event, **details):
        entry = {"ts": _now(), "event": event, **details}
        self.audit.insert(0, entry)
        if self.listener:
            try:
                self.listener(dict(entry))
            except Exception:          # the live push must never break a write
                pass

    def _set_state(self, t, new, log_same=False, **extra):
        """Change a table's state, restart its timer and log TABLE_STATE. Caller holds the lock."""
        old = t["state"]
        if old != new:
            t["state"], t["state_since"] = new, _now()
            t["state_since_min"] = self.clock_min()
        if old != new or log_same:
            self._log("TABLE_STATE", table_id=t["table_id"], old=old, new=new, **extra)
        return old != new

    def _set_guests(self, t, n):
        """Update the guest count; growth counts as new visitors for the KPI strip."""
        old, n = int(t.get("guests") or 0), max(0, int(n))
        if n > old:
            self.entrants += n - old
            if old == 0:
                self.arrivals += 1
        t["guests"] = n

    def get_counters(self):
        return {"entrants": self.entrants, "arrivals": self.arrivals, "started_at": self.started_at}

    def _route_order(self, order):
        """Pending order -> approval queue if any trigger fires, else auto-approve.
        Returns (triggers, approval_or_None)."""
        table = self.tables.get(order["table_id"])
        triggers = rules.evaluate(order, self._menu_by_code, table, self.rules) + order.get("holds", [])
        order["flags"] = rules.notes(triggers)          # notes for the agent / staff, the order still goes ahead
        if rules.blocking(triggers):
            aid = f"A-{order['order_id']}"
            self.approvals[aid] = {"approval_id": aid, "order_id": order["order_id"],
                                   "table_id": order["table_id"], "created_at": order["created_at"],
                                   "triggers": rules.blocking(triggers), "notes": rules.notes(triggers),
                                   "status": "pending",
                                   "agent_summary": order.get("agent_summary", "")}
            self._log("APPROVAL_REQUESTED", approval_id=aid, order_id=order["order_id"],
                      table_id=order["table_id"], triggers=[t["type"] for t in triggers])
            return triggers, self.approvals[aid]
        self._apply_order(order)
        order["status"] = "approved"
        order["approval"] = "auto"
        order["approved_at"] = _now()
        self._log("ORDER_AUTO_APPROVED", order_id=order["order_id"], table_id=order["table_id"])
        return triggers, None

    def _apply_order(self, order):
        menu = self._menu_by_code
        for it in order["items"]:
            if menu[it["item_code"]]["stock_qty"] < it["qty"]:
                raise ValueError(f"Not enough stock for {menu[it['item_code']]['name_en']}")
        for it in order["items"]:
            m = menu[it["item_code"]]
            before = m["stock_status"]
            m["stock_qty"] -= it["qty"]
            m["stock_status"] = stock_status(m["stock_qty"], m["reorder_level"])
            if m["stock_status"] != before and m["stock_status"] in ("LOW", "OUT"):
                self._log("INVENTORY_LOW", item_code=m["item_code"], name=m["name_en"],
                          stock_qty=m["stock_qty"], reorder_level=m["reorder_level"], status=m["stock_status"])
        if self.on_consume:                    # pantry: the recipe's ingredients leave the shelf
            try:
                self.on_consume(order["items"])
            except Exception:
                pass
        t = self.tables.get(order["table_id"])
        if t and t["state"] == "Clean":
            self._set_state(t, "Occupied", by="order")

    def _item_prep(self, m):
        """Minutes to make one item: the workbook's Prep min/max (middle of the range), else the
        category default from mock_data.json."""
        lo, hi = int(m.get("prep_min") or 0), int(m.get("prep_max") or 0)
        if lo or hi:
            return math.ceil(((lo or hi) + (hi or lo)) / 2)
        pm = self.prep_minutes
        return pm.get(m.get("category_en"), pm.get("default", 3))

    def _work_min(self, o):
        """Minutes of work in one order: the slowest item, plus a little for each extra item."""
        menu, pm = self._menu_by_code, self.prep_minutes
        per = [self._item_prep(menu[i["item_code"]]) for i in o["items"] for _ in range(i["qty"])]
        return max(per, default=0) + pm.get("per_extra_item", 1) * max(len(per) - 1, 0)

    def _eta(self, o):
        """Estimated minutes until the order is ready, or None when it does not apply.
        Own work, plus the queue ahead of it shared between the staff, minus time already spent."""
        if o["status"] == "rejected" or o.get("prep_status") in ("ready", "picked_up"):
            return 0 if o.get("prep_status") in ("ready", "picked_up") else None
        if o.get("prep_status") == "almost_ready":
            return 1
        if self.eta_hook and o["status"] == "approved":       # the agent's own plan of the bar and kitchen
            try:
                e = self.eta_hook(o)
                if e is not None:
                    return e
            except Exception:
                pass
        ahead = [x for x in self.orders.values()
                 if x is not o and x["status"] == "approved" and x.get("prep_status") in ("new", "preparing")
                 and x["created_at"] < o["created_at"]]
        staff = max(int(self.prep_minutes.get("staff", 2)), 1)
        eta = self._work_min(o) + sum(self._work_min(x) for x in ahead) / staff
        started = o.get("prep_history", {}).get("preparing")
        if started:
            eta -= (datetime.now() - datetime.fromisoformat(started)).total_seconds() / 60
        return max(1, math.ceil(eta))

    def _steps(self, o):
        """Confirmed tracking steps (specs.txt §1): a step is done only once the backend has done it.
        available -> registered (pickup no) -> preparing -> delivered."""
        h, st = o.get("prep_history", {}), o["status"]
        menu = self._menu_by_code
        in_stock = all(menu.get(i["item_code"], {}).get("stock_qty", 0) >= i["qty"] for i in o["items"])
        available = st == "approved" or (st == "pending" and in_stock)
        delivered_at = h.get("picked_up")
        preparing_at = h.get("preparing") or h.get("almost_ready") or h.get("ready") or delivered_at
        return [
            {"key": "available", "label_ar": "متوفر", "done": available,
             "at": o["created_at"] if available else None, "failed": st == "rejected" or (st == "pending" and not in_stock)},
            {"key": "registered", "label_ar": f"سُجّل (رقم {o.get('pickup_no')})", "done": st == "approved",
             "at": o.get("approved_at") if st == "approved" else None, "waiting": st == "pending"},
            {"key": "preparing", "label_ar": "قيد التحضير", "done": bool(preparing_at) and st == "approved",
             "at": preparing_at, "ready": bool(h.get("ready") or delivered_at)},
            {"key": "delivered", "label_ar": "سُلّم", "done": bool(delivered_at), "at": delivered_at},
        ]

    def _order_view(self, order_id):
        o = self.orders.get(order_id)
        if not o:
            return None
        lines, subtotal, total = rules.order_totals(o, self._menu_by_code)
        return {"order_id": o["order_id"], "table_id": o["table_id"], "status": o["status"],
                "approval": o.get("approval"), "created_at": o["created_at"], "clock": o.get("clock"), "created_min": o.get("created_min"),
                "discount_pct": o.get("discount_pct", 0), "items": lines,
                "subtotal_jod": subtotal, "total_jod": total,
                "source": o.get("source", "cashier"), "note": o.get("note", ""),
                "pickup_no": o.get("pickup_no"), "prep_status": o.get("prep_status", "new"),
                "prep_updated_at": o.get("prep_updated_at", o["created_at"]),
                "prep_history": dict(o.get("prep_history", {})), "eta_min": self._eta(o),
                "steps": self._steps(o), "flags": list(o.get("flags", [])),
                "approval_id": f"A-{o['order_id']}" if f"A-{o['order_id']}" in self.approvals else None}

    # ---------- menu ----------
    def get_menu(self):
        return self._menu

    def set_offer(self, item_code, pct=None, label_ar=""):
        """Time-limited offer price (end-of-day bakery, promo). pct None/0 ends it. The list price never changes."""
        with self._lock:
            m = self._menu_by_code.get(item_code)
            if not m:
                raise KeyError(item_code)
            if pct:
                m["offer_pct"] = float(pct)
                m["offer_price_jod"] = round(float(m["price_jod"]) * (1 - float(pct) / 100), 3)
                m["offer_label_ar"] = label_ar
            else:
                for k in ("offer_pct", "offer_price_jod", "offer_label_ar"):
                    m.pop(k, None)
            return dict(m)

    def get_menu_schema(self):
        return self._schema

    # ---------- tables ----------
    def fresh_virtual_table(self):
        """A new test guest at T15: nothing declared by the one before."""
        with self._lock:
            self.tables[VIRTUAL_TABLE]["declared_allergies"] = []

    def get_tables(self, virtual=False):
        out = []
        for t in self.tables.values():
            if t["table_id"] == VIRTUAL_TABLE and not virtual:
                continue
            order = self._order_view(t["active_order_id"]) if t.get("active_order_id") else None
            order_allergens = sorted({a for l in (order["items"] if order else []) for a in l["allergens"]})
            declared = t.get("declared_allergies", [])
            conflicts = sorted({a for a in order_allergens if a.lower() in {d.lower() for d in declared}})
            pending = [a["approval_id"] for a in self.approvals.values()
                       if a["table_id"] == t["table_id"] and a["status"] == "pending"]
            out.append({
                "table_id": t["table_id"], "seats": t["seats"], "state": t["state"],
                "state_since": t.get("state_since"), "state_since_min": t.get("state_since_min"),
                "occupied": t["guests"] > 0, "guests": t["guests"],
                "led": (self.lamp_for(t["table_id"]) if self.lamp_for else None)
                       or self.led_map.get(t["state"], {"color": "off", "hex": "#9ca3af", "blink": False}),
                "accessibility": t.get("accessibility", []), "guest_needs": t.get("guest_needs", []),
                "declared_allergies": declared, "order_allergens": order_allergens,
                "allergen_conflicts": conflicts, "left_behind": t.get("left_behind"),
                "active_order": order, "pending_approvals": pending,
            })
        return out

    def get_table(self, table_id):
        t = next((x for x in self.get_tables(virtual=True) if x["table_id"] == table_id), None)
        if t is None:
            raise KeyError(table_id)
        return t

    def create_order(self, table_id, items, discount_pct=0.0, declared_allergies=None,
                     guests=None, note="", source="cashier", agent_summary="", holds=None):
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
            line = {"item_code": code, "qty": qty}
            if self.price_line and it.get("mods") is not None:
                pl = self.price_line(menu[code], it.get("mods") or [])     # server prices every choice itself
                line.update(mods=pl["mods"], mods_ar=pl["mods_ar"], unit_price=pl["unit_price"],
                            allergens=pl["allergens"], recipe=pl["recipe"], prep_extra=pl["prep_extra"])
            if it.get("auto"):
                line["auto"] = str(it["auto"])[:30]
            clean.append(line)
        if not 0 <= float(discount_pct or 0) < 1:
            raise ValueError("discount_pct must be between 0 and 1")
        with self._lock:
            t = self.tables[table_id]
            for a in declared_allergies or []:
                if a and a.lower() not in {d.lower() for d in t["declared_allergies"]}:
                    t["declared_allergies"].append(a)
            if guests:
                self._set_guests(t, guests)
            self._seq += 1
            self._pickup += 1
            now = _now()
            order = {"order_id": f"O-{self._seq}", "table_id": table_id, "created_at": now,
                     "clock": self.clock_label() if self.clock_label else now[11:16],
                     "discount_pct": float(discount_pct or 0), "items": clean, "status": "pending",
                     "source": source, "note": note, "agent_summary": agent_summary, "holds": list(holds or []),
                     "pickup_no": self._pickup, "prep_status": "new", "prep_updated_at": now,
                     "prep_history": {"new": now}, "token": secrets.token_urlsafe(12)}
            order["created_min"] = self.clock_min()
            self.orders[order["order_id"]] = order
            if source != "table_open":           # the water bottle is on the bill, not the table's order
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
            o.setdefault("prep_history", {})[status] = o["prep_updated_at"]
            self._log("PREP_STATUS", order_id=order_id, table_id=o["table_id"], old=old, new=status)
        return self._order_view(order_id)

    def set_table_state(self, table_id, state, by="staff"):
        if state not in TABLE_STATES:
            raise ValueError(f"Unknown state {state}")
        with self._lock:
            t = self.tables.get(table_id)
            if not t:
                raise KeyError(table_id)
            if state == "Clean":
                t.pop("left_behind", None)
            self._set_state(t, state, log_same=True, **({} if by == "staff" else {"by": by}))
        return self.get_table(table_id)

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
                order["approved_at"] = _now()
            else:
                order["status"], order["approval"] = "rejected", "human"
            a.update(status="approved" if decision == "approve" else "rejected",
                     decided_at=_now(), note=note)
            self._log("APPROVAL_DECIDED", approval_id=approval_id, order_id=order["order_id"],
                      table_id=order["table_id"],
                      decision=a["status"], note=note)
        return {**a, "order": self._order_view(a["order_id"])}

    EMPTY_HOLD_MAX_MIN = 20        # an "order on an empty table" waits at most this many café minutes for a guest

    def sweep_holds(self):
        """Keeps the approval queue honest (called every second by the app). Returns what it did.
          * "empty table" hold (the ONLY reason was: cameras saw nobody at the table) and now a guest IS seen
            there -> the reason is gone, so the agent releases the order itself (no human needed).
          * the table's visit is over (guests left / table cleaned / café closed) and the held order is no longer
            on the table, or nobody sat down within EMPTY_HOLD_MAX_MIN -> the hold expires: nothing waits forever
            for a table that is empty again."""
        done = []
        now_min = self.clock_min()
        for aid, a in list(self.approvals.items()):
            if a["status"] != "pending":
                continue
            order = self.orders.get(a["order_id"])
            t = self.tables.get(a["table_id"])
            if not order or not t:
                continue
            only_empty = all(x.get("type") == "empty_table" for x in a.get("triggers") or [])
            if only_empty and t["guests"] > 0:
                try:
                    with self._lock:
                        self._apply_order(order)
                        order["status"], order["approval"], order["approved_at"] = "approved", "agent", _now()
                        a.update(status="approved", decided_at=_now(), note="الوكيل: صار في زبون على الطاولة، فالطلب مش وهمي")
                        t["active_order_id"] = order["order_id"]
                        self._log("APPROVAL_DECIDED", approval_id=aid, order_id=order["order_id"], table_id=t["table_id"],
                                  decision="approved", note="auto: guest now seen at the table")
                    done.append(("released", a))
                except ValueError:
                    pass                      # stock ran out meanwhile: a human decides
                continue
            gone = t.get("active_order_id") is None and t["guests"] == 0
            late = only_empty and now_min is not None and order.get("created_min") is not None \
                and now_min - order["created_min"] >= self.EMPTY_HOLD_MAX_MIN and t["guests"] == 0
            if gone or late:
                with self._lock:
                    order["status"], order["approval"] = "rejected", "expired"
                    why = "انتهت: ما قعد حدا على الطاولة" if late or only_empty else "انتهت: الطاولة فضيت وزيارتها خلصت"
                    a.update(status="expired", decided_at=_now(), note=why)
                    if t.get("active_order_id") == order["order_id"]:
                        t["active_order_id"] = None
                    self._log("APPROVAL_DECIDED", approval_id=aid, order_id=order["order_id"], table_id=t["table_id"],
                              decision="expired", note=why)
                done.append(("expired", a))
        return done

    def edit_approval(self, approval_id, items, discount_pct=None, note=""):
        """Manager edits a pending order (quantities, remove/add items, discount) before deciding.
        The order stays in the queue; its triggers are evaluated again on the new content."""
        menu = self._menu_by_code
        clean = []
        for it in items or []:
            code, qty = str(it.get("item_code", "")), int(it.get("qty", 0))
            if code not in menu:
                raise ValueError(f"Unknown item_code {code}")
            if qty == 0:
                continue                                   # qty 0 = remove the line
            if not 1 <= qty <= 50:
                raise ValueError(f"Invalid qty {qty} for {code}")
            line = {"item_code": code, "qty": qty}
            if self.price_line and it.get("mods") is not None:
                pl = self.price_line(menu[code], it.get("mods") or [])     # server prices every choice itself
                line.update(mods=pl["mods"], mods_ar=pl["mods_ar"], unit_price=pl["unit_price"],
                            allergens=pl["allergens"], recipe=pl["recipe"], prep_extra=pl["prep_extra"])
            if it.get("auto"):
                line["auto"] = str(it["auto"])[:30]
            clean.append(line)
        if not clean:
            raise ValueError("The order would be empty: reject it instead")
        if discount_pct is not None and not 0 <= float(discount_pct) < 1:
            raise ValueError("discount_pct must be between 0 and 1")
        with self._lock:
            a = self.approvals.get(approval_id)
            if not a:
                raise KeyError(approval_id)
            if a["status"] != "pending":
                raise ValueError(f"{approval_id} is already {a['status']}")
            order = self.orders[a["order_id"]]
            before = [f"{i['item_code']}x{i['qty']}" for i in order["items"]]
            order["items"] = clean
            if discount_pct is not None:
                order["discount_pct"] = float(discount_pct)
            allt = rules.evaluate(order, menu, self.tables.get(order["table_id"]), self.rules) + order.get("holds", [])
            a["triggers"], a["notes"], order["flags"] = rules.blocking(allt), rules.notes(allt), rules.notes(allt)
            a["edited_at"], a["edit_note"] = _now(), note
            a["edits"] = int(a.get("edits") or 0) + 1
            self._log("APPROVAL_EDITED", approval_id=approval_id, order_id=order["order_id"],
                      table_id=order["table_id"], before=before,
                      after=[f"{i['item_code']}x{i['qty']}" for i in clean], note=note,
                      triggers=[t["type"] for t in a["triggers"]])
        return {**a, "order": self._order_view(a["order_id"])}

    def get_modifiers(self):
        return self._modifiers

    def start_new_day(self):
        with self._lock:
            for m in self._menu:
                m["stock_start"], m["received"] = m["stock_qty"], 0
            self._log("DAY_OPENED", items=len(self._menu))

    # ---------- vision ----------
    def get_vision(self):
        return self.vision

    def ingest_vision(self, payload):
        """Stores the latest camera frame's detections and updates the tables the camera saw."""
        if not isinstance(payload.get("detections"), list):
            raise ValueError("payload needs a 'detections' list")
        states = table_states(payload["detections"], set(self.tables) - {VIRTUAL_TABLE})
        changed = {}
        with self._lock:
            now = _now()
            self.vision = {**payload, "timestamp": payload.get("timestamp") or now, "table_states": states}
            for tid, s in states.items():
                t = self.tables[tid]
                self._set_guests(t, s["guests"])
                if s["left_behind"]:
                    t["left_behind"] = {"object": s["left_behind"], "detected_at": now}
                else:
                    t.pop("left_behind", None)
                old = t["state"]
                extra = {"object": s["left_behind"]} if s["left_behind"] else {}
                if self._set_state(t, s["state"], by="camera", **extra):
                    changed[tid] = [old, s["state"]]
            self._log("VISION_INGEST", camera=payload.get("camera"), n=len(payload["detections"]),
                      tables=len(states), changed=len(changed))
        return {**self.vision, "changed": changed}

    def get_audit(self):
        return self.audit[:200]

    # ---------- simulation hooks (Judges panel / Unity) ----------
    def log_event(self, event, **details):
        with self._lock:
            self._log(event, **details)

    def seat_guests(self, table_id, guests, needs=None, persona=""):
        with self._lock:
            t = self.tables.get(table_id)
            if not t:
                raise KeyError(table_id)
            if t["state"] != "Occupied":       # a new party: count everyone who walked in
                t["guests"] = 0
            self._set_guests(t, max(1, min(int(guests or 1), 20)))
            t["guest_needs"] = list(needs or [])
            t.pop("left_behind", None)
            self._log("GUEST_SEATED", table_id=table_id, guests=t["guests"], persona=persona, by="sim")
            self._set_state(t, "Occupied", by="sim")
        return self.get_table(table_id)

    def guests_left(self, table_id, by="sim"):
        """The party left: table empty, needs cleaning, its order no longer shown as active."""
        with self._lock:
            t = self.tables.get(table_id)
            if not t:
                raise KeyError(table_id)
            t["guests"], t["guest_needs"], t["active_order_id"] = 0, [], None
            t["declared_allergies"] = []
            self._set_state(t, "Needs Cleaning", log_same=True, by=by)
        return self.get_table(table_id)

    def vision_set_table(self, table_id, state, guests, **evidence):
        """The cameras decided a table's state (table_vision.py). Logged as TABLE_STATE by=camera."""
        if state not in TABLE_STATES:
            raise ValueError(f"Unknown state {state}")
        with self._lock:
            t = self.tables.get(table_id)
            if not t:
                raise KeyError(table_id)
            if state == "Occupied":
                self._set_guests(t, max(1, int(guests or 1)))
            else:
                t["guests"] = 0
                if state == "Needs Cleaning":
                    t["active_order_id"] = None
            changed = self._set_state(t, state, by="camera", **evidence)
        return changed

    def close_floor(self, by="closed"):
        """The café is closed: every table empty and clean, no open tab on it (the demo seed in
        mock_data.json showed guests, a spill and a lost bag on a closed café)."""
        with self._lock:
            for t in self.tables.values():
                t["guests"] = 0
                t["guest_needs"], t["declared_allergies"] = [], []
                t["active_order_id"] = None
                if t["state"] != "Clean" and t["table_id"] != VIRTUAL_TABLE:
                    self._set_state(t, "Clean", by=by)

    def record_entry(self, guests, wheelchair=False, by="camera"):
        """Door camera saw people come in (counted as visitors when they sit down)."""
        self.log_event("DOOR_ENTRY", guests=int(guests or 1), wheelchair=bool(wheelchair), by=by)

    def report_left_behind(self, table_id, obj, by="sim"):
        with self._lock:
            t = self.tables.get(table_id)
            if not t:
                raise KeyError(table_id)
            t["left_behind"] = {"object": obj, "detected_at": _now()}
            t["guests"] = 0
            self._set_state(t, "Left Behind", log_same=True, by=by, object=obj)
        return self.get_table(table_id)

    def restock(self, items, supplier="", by="sim"):
        menu = self._menu_by_code
        changes = []
        with self._lock:
            for it in items:
                code, qty = str(it.get("item_code", "")), int(it.get("qty", 0))
                if code not in menu:
                    raise ValueError(f"Unknown item_code {code}")
                if not 1 <= qty <= 500:
                    raise ValueError(f"Invalid qty {qty} for {code}")
            for it in items:
                m = menu[it["item_code"]]
                old = m["stock_qty"]
                m["stock_qty"] = old + int(it["qty"])
                m["received"] = int(m.get("received") or 0) + int(it["qty"])
                m["stock_status"] = stock_status(m["stock_qty"], m["reorder_level"])
                changes.append({"item_code": m["item_code"], "name_en": m["name_en"], "name_ar": m.get("name_ar"),
                                "old": old, "new": m["stock_qty"], "stock_status": m["stock_status"]})
            self._log("INVENTORY_RESTOCK", supplier=supplier, by=by,
                      items=[f"{c['item_code']}+{c['new'] - c['old']}" for c in changes])
        return changes
