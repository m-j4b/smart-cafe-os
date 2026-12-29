"""Live numbers for the dashboard and the judge's front-of-house controls.

    GET  /api/live/kpis                      orders, guests, revenue, profit, what is being ordered (today)
    GET  /api/host/state                     reservations, waiting list (table pagers), staff + breaks
    POST /api/host/reservations              {guests, time "HH:MM", needs?}  -> the agent decides
    POST /api/host/reservations/{id}/arrive  judge: the booked guests walk in now
    POST /api/staff/{id}/break_request       judge / staff: ask for a break -> the agent decides
    GET  /api/host/pager/{wait_id}           what the guest's table pager shows
"""
from collections import Counter
from datetime import datetime

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from .host import hhmm, parse_hhmm


class BookingBody(BaseModel):
    guests: int = 2
    time: str
    needs: list[str] = Field(default_factory=list)


class BreakBody(BaseModel):
    reason: str = ""


def make_ops_router(judges, data, shift):
    router = APIRouter()
    day, hub = judges.day, judges.hub

    def today_orders():
        start = day.started_real or ""
        return [o for o in data.get_orders(include_done=True) if (o.get("created_at") or "") >= start]

    def _stock():
        p = getattr(day, "pantry", None)
        if not p:
            return None
        v = p.view(day.procurement)
        return {"summary": v["summary"], "emergencies": len(v["emergencies_today"]), "waste_jod": v["waste_today_jod"],
                "attention": [r["name_ar"] for r in v["items"] if r["status"] != "OK"][:4]}

    @router.get("/api/live/kpis")
    def kpis():
        menu = {m["item_code"]: m for m in data.get_menu()}
        allo = today_orders()
        water = [o for o in allo if o.get("source") == "table_open" and o["status"] == "approved"]   # the bottle at seating
        orders = [o for o in allo if o.get("source") != "table_open"]                               # is not an order
        served = [o for o in orders if o["status"] == "approved"]
        water_jod = round(sum(o["total_jod"] for o in water), 2)
        revenue = round(sum(o["total_jod"] for o in served) + water_jod, 2)
        cost = round(sum(l["qty"] * (menu.get(l["item_code"], {}).get("cost_jod") or 0) for o in served + water for l in o["items"]), 2)
        items = Counter()
        for o in served:
            for l in o["items"]:
                items[l.get("name_ar") or l["name_en"]] += l["qty"]
        tables = data.get_tables()
        guests_now = sum(int(t.get("guests") or 0) for t in tables)
        ff = day.footfall.day_summary(day.today)
        h = day.host
        prep = Counter(o.get("prep_status") for o in served)
        return {
            "ts": datetime.now().isoformat(timespec="seconds"), "day": day.status(),
            "orders": {"today": len(orders), "served": len(served), "pending_approval": sum(o["status"] == "pending" for o in orders),
                       "in_kitchen": prep["new"] + prep["preparing"] + prep["almost_ready"], "ready": prep["ready"],
                       "delivered": prep["picked_up"]},
            "guests": {"now": guests_now, "today": ff["guests"], "groups_today": ff["groups"],
                       "tables_busy": sum(1 for t in tables if t.get("guests")), "tables": len(tables)},
            "money": {"revenue_jod": revenue, "water_jod": water_jod, "water_bottles": sum(l["qty"] for o in water for l in o["items"]), "cost_jod": cost, "profit_jod": round(revenue - cost, 2),
                      "margin_pct": round(100 * (revenue - cost) / revenue, 1) if revenue else None,
                      "avg_ticket_jod": round(revenue / len(served), 2) if served else None},
            "top_items": [{"name": n, "qty": q} for n, q in items.most_common(6)],
            "recent": [{"order_id": o["order_id"], "table": o["table_id"], "total_jod": o["total_jod"], "status": o["status"],
                        "prep": o.get("prep_status"), "time": o.get("clock") or (o.get("created_at") or "")[11:16],
                        "items": "، ".join(f"{l['qty']}× {l.get('name_ar') or l['name_en']}" for l in o["items"])[:90]}
                       for o in sorted(orders, key=lambda o: o.get("created_at") or "", reverse=True)[:8]],
            "upsell": {"offered": day.stats.get("upsell_offered", 0), "accepted": day.stats.get("upsell_accepted", 0),
                       "jod": day.stats.get("upsell_jod", 0.0)},
            "stock": _stock(),
            "host": {"waiting": len(h.waiting()), "bookings_today": len(h.reservations),
                     "on_break": [s["id"] for s in h.staff.values() if s["status"] == "on_break"],
                     "break_requests": [s["id"] for s in h.staff.values() if s["status"] == "requested"]},
        }

    router.live_kpis = kpis                     # the /llm page reads the same numbers

    @router.get("/api/host/state")
    def host_state():
        return {"clock": day.status()["clock"], "running": day.running, **day.host.state(day.clock),
                "tables": [{"table_id": t["table_id"], "seats": t.get("seats"), "state": t["state"], "guests": t.get("guests") or 0,
                            "accessible": "wheelchair_accessible" in (t.get("accessibility") or [])} for t in data.get_tables()]}

    @router.post("/api/host/reservations")
    async def book(body: BookingBody):
        try:
            at = parse_hhmm(body.time)
        except Exception:
            raise HTTPException(400, "time must be HH:MM")
        if not 7 * 60 <= at <= 22 * 60:
            raise HTTPException(400, "الحجز بين 07:00 و 22:00")
        r = day.host.book(max(1, min(body.guests, 12)), at, body.needs, by="judge", clock=day.status()["clock"])
        r["_arrive_min"] = None                         # the judge decides when they come (button "arrived")
        await judges.react(day.cmd_id, "reservation_request", None, f"📞 طلب حجز {r['id']}: {r['guests']} أشخاص الساعة {r['at']}",
                           ["🧠 الوكيل بيفحص الطاولات والذروة المتوقعة وبيقرر"], "info", "host", ("all",))
        shift.start()
        shift.wake("reservation request")
        return {"ok": True, "reservation": r}

    @router.post("/api/host/reservations/{rid}/arrive")
    async def arrive(rid: str):
        r = day.host.reservations.get(rid)
        if not r:
            raise HTTPException(404, "no such booking")
        if r["status"] not in ("confirmed", "holding"):
            raise HTTPException(409, f"الحجز حالته {r['status']}")
        if r["status"] == "confirmed":            # came early: the agent holds the table now
            r["at_min"] = min(r["at_min"], int(day.clock) + 15)
            shift.wake("booking arrived early")
            r["_arrive_min"] = day.clock + 1
            return {"ok": True, "note": "وصلوا بدري: الوكيل بيمسك الطاولة وبيقعدهم"}
        r["_arrive_min"] = day.clock
        return {"ok": True}

    @router.post("/api/staff/{sid}/break_request")
    async def break_request(sid: str, body: BreakBody | None = None):
        sid = sid.upper()
        if sid not in day.host.staff:
            raise HTTPException(404, "no such staff")
        st = day.host.request_break(sid, day.clock, (body.reason if body else "") or "طلب من الحكم", by="judge")
        if not st:
            raise HTTPException(409, "الموظف بالبريك أو طلبه مفتوح")
        await judges.react(day.cmd_id, "break_request", None, f"☕ {st['label_ar']} ({sid}) طلب بريك",
                           ["🧠 الوكيل بيقيّم الضغط (زبائن، طلبات، مهام) وبيقرر"], "info", "staff", ("all",))
        shift.start()
        shift.wake("break request")
        return {"ok": True, "staff": st}

    @router.get("/api/host/pager/{wid}")
    def pager(wid: str):
        w = day.host.waitlist.get(wid.upper())
        if not w:
            raise HTTPException(404, "no such pager")
        ahead = [x for x in day.host.waiting() if x["joined_min"] < w["joined_min"]]
        return {"pager": w["pager"], "status": w["status"], "table": w["table"], "guests": w["guests"],
                "ahead": len(ahead), "eta_min": w["eta_min"], "waited_min": int(day.clock - w["joined_min"]),
                "clock": hhmm(day.clock)}

    return router
