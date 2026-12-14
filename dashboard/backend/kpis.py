"""KPI strip numbers (GET /kpis): computed from live data, no AI.

entrants        guests who came in (camera / seating counts; mock: since the server started)
orders          orders placed (not rejected), and how many are still open
avg_wait_min    order placed -> ready, average over finished orders; open orders' age if none finished yet
alerts          tables in Spill Alert / Left Behind / Needs Cleaning
milk_liters     milk used by served drinks (estimate: ml per drink below)
conversion_pct  share of arriving parties that ordered (orders / arrivals, capped at 100)
"""
from datetime import datetime

ALERT_STATES = {"Needs Cleaning", "Spill Alert", "Left Behind"}

# Estimated milk per drink (ml). Items with "Milk" in allergens but not listed use the category default.
MILK_ML = {"latte_m_hot": 220, "cappuccino_m_hot": 150, "iced_latte_m_iced": 180, "mocha_m_hot": 180,
           "hot_chocolate_m_hot": 220, "babyccino_std_hot": 120, "mocha_chill_m_blended": 150,
           "strawberry_smoothie_m_blended": 150}
MILK_DEFAULT_BY_CATEGORY = {"Hot Coffee": 150, "Iced Coffee": 150, "Blended & Frappe": 150,
                            "Juices & Smoothies": 120, "Kids Corner": 120, "Tea & Hot Drinks": 150}


def _minutes(a, b):
    return (datetime.fromisoformat(b) - datetime.fromisoformat(a)).total_seconds() / 60


def milk_ml(item, menu_by_code):
    code = item.get("item_code")
    if code in MILK_ML:
        return MILK_ML[code]
    m = menu_by_code.get(code, {})
    if "Milk" in (m.get("allergens") or []):
        return MILK_DEFAULT_BY_CATEGORY.get(m.get("category_en"), 0)
    return 0


def build_kpis(data):
    tables = data.get_tables()
    menu_by_code = {m["item_code"]: m for m in data.get_menu()}
    try:
        orders = data.get_orders(include_done=True)
    except Exception:          # data sources without the order flow (sqlite) still get the rest
        orders = []
    counters = data.get_counters() or {}

    placed = [o for o in orders if o["status"] != "rejected"]
    served = [o for o in orders if o["status"] == "approved"]
    open_orders = [o for o in placed if o.get("prep_status") not in ("ready", "picked_up")]
    now = datetime.now().isoformat(timespec="seconds")

    waits = [_minutes(o["created_at"], o["prep_history"]["ready"]) for o in served
             if "ready" in o.get("prep_history", {})]
    basis = "finished"
    if not waits:
        waits, basis = [_minutes(o["created_at"], now) for o in open_orders], "open"
    waits = [w for w in waits if 0 <= w < 24 * 60]       # ignore seed orders from other days
    avg_wait = round(sum(waits) / len(waits), 1) if waits else None

    milk = sum(milk_ml(l, menu_by_code) * int(l.get("qty", 1)) for o in served for l in o.get("items", []))

    entrants, arrivals = counters.get("entrants"), counters.get("arrivals")
    if entrants is None:
        entrants = sum(t.get("guests") or 0 for t in tables)
    conversion = round(min(100.0, 100.0 * len(placed) / arrivals), 1) if arrivals else None

    return {
        "entrants": entrants,
        "arrivals": arrivals,
        "orders": len(placed),
        "orders_open": len(open_orders),
        "avg_wait_min": avg_wait,
        "avg_wait_basis": basis,
        "alerts": sum(t["state"] in ALERT_STATES for t in tables),
        "occupied_tables": sum(1 for t in tables if t.get("occupied")),
        "tables": len(tables),
        "pending_approvals": sum(1 for o in placed if o["status"] == "pending"),
        "milk_liters": round(milk / 1000, 2),
        "conversion_pct": conversion,
        "low_stock": sum(m["stock_status"] == "LOW" for m in menu_by_code.values()),
        "out_of_stock": sum(m["stock_status"] == "OUT" for m in menu_by_code.values()),
        "since": counters.get("started_at"),
    }
