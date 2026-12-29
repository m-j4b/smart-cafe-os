"""Live numbers the /llm page can use in a rule or answer: one list, each with a name and its current value.

CATALOG is what Gemini may choose from; read_facts() gives the values. A value the system does not have right now is
None (never a guess), and the page says so. These cover the whole café; the YOLO counts in llm_led.py cover only the
camera on screen."""
import time

# key: (what it is, for the LLM prompt; Arabic name; English name)
CATALOG = {
    "tables_empty": ("tables with no customers", "عدد الطاولات الفاضية", "empty tables"),
    "tables_busy": ("tables with customers (occupied)", "عدد الطاولات المشغولة", "occupied tables"),
    "tables_dirty": ("tables that need cleaning", "عدد الطاولات اللي بدها تنظيف", "tables that need cleaning"),
    "tables_spill": ("tables with a spill alert", "عدد الطاولات اللي عندها انسكاب", "tables with a spill"),
    "guests_now": ("customers sitting at the tables of the WHOLE cafe", "عدد الزباين بكل الكافيه", "customers in the whole café"),
    "guests_today": ("customers who came today", "عدد زباين اليوم", "customers today"),
    "waiting_groups": ("groups waiting for a table", "عدد المجموعات اللي بتستنى طاولة", "groups waiting for a table"),
    "reservations": ("bookings today", "عدد الحجوزات اليوم", "bookings today"),
    "orders_today": ("orders today", "عدد طلبات اليوم", "orders today"),
    "orders_preparing": ("orders being prepared now", "عدد الطلبات اللي بتتحضّر", "orders being prepared"),
    "orders_ready": ("orders ready and not picked up", "عدد الطلبات الجاهزة", "orders ready"),
    "orders_pending": ("orders waiting for approval", "عدد الطلبات اللي بتستنى موافقة", "orders waiting for approval"),
    "sales_jod": ("sales today in Jordanian dinars", "مبيعات اليوم بالدينار", "sales today (JOD)"),
    "profit_jod": ("profit today in Jordanian dinars", "ربح اليوم بالدينار", "profit today (JOD)"),
    "stock_out": ("ingredients that ran out", "عدد المواد اللي خلصت من المخزون", "ingredients out of stock"),
    "stock_low": ("ingredients that are low or critical, not out", "عدد المواد اللي قرّبت تخلص", "ingredients running low"),
    "staff_total": ("staff on shift in the whole cafe", "عدد الموظفين بالوردية", "staff on shift"),
    "staff_break": ("staff on a break", "عدد الموظفين بالبريك", "staff on a break"),
    "cafe_open": ("1 if the cafe is open, 0 if it is closed", "الكافيه مفتوح (1 نعم، 0 لا)", "café open (1 yes, 0 no)"),
    "clock_hour": ("the hour of the cafe clock, 0 to 23", "الساعة بالكافيه", "café clock hour"),
    "cars_parked": ("cars parked in the cafe parking / garage", "عدد السيارات بالكراج", "parked cars"),
}
UNITY_MAX_AGE_S = 30

# things that HAPPEN (the rule fires once each time), with a number: the group size for arrivals, else 1
EVENTS = {
    "event_group_arrived": ("a group of customers comes in together; the number is the group size", "customer_entered",
                            "دخلت مجموعة عدد أشخاصها", "a group arrives and its size"),
    "event_order": ("a new order is placed", "order_placed", "نزل طلب جديد", "a new order is placed"),
    "event_bill": ("a table asks for the bill", "bill_requested", "طاولة طلبت الحساب", "a table asks for the bill"),
    "event_call": ("a table calls the staff", "call_staff", "طاولة نادت الموظف", "a table calls the staff"),
    "event_guests_left": ("a table's customers leave", "guest_left", "زباين طاولة طلعوا", "a table's customers leave"),
    "event_spill": ("a spill happens", "spill_detected", "صار انسكاب", "a spill happens"),
    "event_delivery": ("a supplier delivery arrives", "delivery_arrived", "وصلت توصيلة من المورد", "a delivery arrives"),
}
_BY_NAME = {v[1]: k for k, v in EVENTS.items()}


def note_event(log, name, payload):
    """Called for every café event (Unity or the server's own day); keeps the last ones for the /llm page."""
    key = _BY_NAME.get(name)
    if key:
        n = (payload or {}).get("guests") if key == "event_group_arrived" else 1
        log.append((log[-1][0] + 1 if log else 1, time.time(), key, int(n or 1)))
        del log[:-60]


def catalog(data, pantry=None):
    """The fixed list, plus the guests at each table and the amount of each ingredient."""
    out = dict(CATALOG)
    for t in data.get_tables():
        tid = t["table_id"]
        out[f"guests_{tid}"] = (f"customers at table {tid[1:]} only (0 = that table is empty)", f"عدد الزباين على طاولة {tid[1:]}",
                                f"customers at table {tid[1:]}")
    if pantry is not None:
        try:
            for r in pantry.view(None)["items"]:
                out[f"stock_{r['code']}"] = (f"stock of {r['name_en']} in {r['unit']} (low = under {max(0.1, round(float(r['daily_use']), 1))}, one day of use)", f"مخزون {r['name_ar']} ({r['unit_ar']})",
                                             f"stock of {r['name_en']} ({r['unit']})")
        except Exception:  # noqa: BLE001 - the page works without the stock list
            pass
    return out


def read_facts(data, day, kpis, pantry=None, unity=None):
    """Every value now. kpis = the same numbers as the dashboard strip; unity = {"at": time, "cars": n}."""
    tables = data.get_tables()
    busy = [t for t in tables if t.get("guests") or t["state"] == "Occupied"]
    f = {"tables_empty": len(tables) - len(busy), "tables_busy": len(busy),
         "tables_dirty": sum(t["state"] == "Needs Cleaning" for t in tables),
         "tables_spill": sum(t["state"] == "Spill Alert" for t in tables),
         "cafe_open": int(bool(day.running)), "clock_hour": int(day.clock // 60) % 24, "_clock": day.status()["clock"],
         "staff_total": len(day.host.staff)}
    for t in tables:
        f[f"guests_{t['table_id']}"] = int(t.get("guests") or 0)
    try:
        k = kpis()
        f.update(guests_now=k["guests"]["now"], guests_today=k["guests"]["today"], waiting_groups=k["host"]["waiting"],
                 reservations=k["host"]["bookings_today"], staff_break=len(k["host"]["on_break"]),
                 orders_today=k["orders"]["today"], orders_preparing=k["orders"]["in_kitchen"], orders_ready=k["orders"]["ready"],
                 orders_pending=k["orders"]["pending_approval"], sales_jod=k["money"]["revenue_jod"], profit_jod=k["money"]["profit_jod"])
    except Exception:  # noqa: BLE001 - those values are then missing, and the page says so
        pass
    if pantry is not None:
        try:
            v = pantry.view(day.procurement)
            f.update(stock_out=v["summary"]["OUT"], stock_low=v["summary"]["LOW"] + v["summary"]["CRITICAL"])
            for r in v["items"]:
                f[f"stock_{r['code']}"] = round(float(r["on_hand"]), 2)
        except Exception:  # noqa: BLE001
            pass
    u = unity or {}
    if u.get("cars") is not None and time.time() - u.get("at", 0) <= UNITY_MAX_AGE_S:
        f["cars_parked"] = int(u["cars"])
    return {k: int(v) if isinstance(v, float) and v == int(v) else v for k, v in f.items()}
