"""Judges Control Panel: triggers Unity 3D scenarios and shows their effect live.

    POST /api/judges/scenario   {scenario, persona, table?}   -> command to Unity (or Demo Mode)
    GET  /api/judges/state      scenarios, personas, Unity status, recent reactions
    WS   /ws/unity              Unity connects here: receives commands, sends ack / events
    POST /api/sim/event         the same events over plain HTTP (for Unity or testing)
    WS   /ws/dashboard          live push to the dashboard and the judges page

Demo Mode: when no Unity client is connected (or Unity does not ack in time), the server
plays the scenario's demo_events itself, so the full effect shows without Unity.
Message formats: unity_contract.md. No auth token, on purpose (live demo).
"""
import asyncio
import itertools
import os
import time
import json
import threading
from collections import deque
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field

from .adapters import NotSupported
from .agent import AgentError
from .day_sim import BASE_SIM_MIN_PER_S, SPEEDS, DayEngine, base_rate, hhmm

SCENARIOS_PATH = Path(__file__).resolve().parents[1] / "data" / "judges_scenarios.json"
STATE_AR = {"Clean": "نظيفة", "Occupied": "مشغولة", "Needs Cleaning": "تحتاج تنظيف",
            "Spill Alert": "إنذار انسكاب", "Left Behind": "غرض منسي"}


def _now():
    return datetime.now().isoformat(timespec="seconds")


class ScenarioRequest(BaseModel):
    scenario: str
    persona: str | None = None
    table: str | None = None
    use_agent: bool = True


class DayRequest(BaseModel):
    action: str                       # start | pause | resume | stop | speed
    speed: int | None = None
    use_agent: bool = False


class SimEvent(BaseModel):
    type: str = "event"
    event: str
    table: str | None = None
    payload: dict = Field(default_factory=dict)
    command_id: str | None = None


class Hub:
    """Holds the live connections, pending commands and the recent reactions."""

    def __init__(self):
        self.unity: set[WebSocket] = set()
        self.dash: set[WebSocket] = set()
        self.pending: dict[str, dict] = {}       # command id -> command, until Unity acks
        self.commands: dict[str, dict] = {}      # last commands, so events can find their scenario
        self.reactions = deque(maxlen=200)
        self.reservations: dict[str, str] = {}   # command id -> table the agent reserved (wheelchair at the door)
        self._ids = itertools.count(1)
        self.taps = []                           # see every message to the 3D café (staff watches)
        self.seen: dict = {}                     # Unity socket -> last time it sent anything

    def next_id(self):
        return f"cmd-{datetime.now():%H%M%S}-{next(self._ids)}"

    def status(self):
        n = len(self.unity)
        return {"type": "status", "unity_connected": n > 0, "unity_clients": n,
                "mode": "unity" if n else "demo", "dashboards": len(self.dash), "ts": _now()}

    async def _send(self, clients: set, msg: dict):
        text = json.dumps(msg, ensure_ascii=False)
        for ws in list(clients):
            try:
                await ws.send_text(text)
            except Exception:
                clients.discard(ws)

    async def to_dash(self, msg: dict):
        await self._send(self.dash, msg)

    async def to_unity(self, msg: dict):
        for fn in self.taps:
            try:
                fn(msg)
            except Exception:
                pass
        await self._send(self.unity, {k: v for k, v in msg.items() if k != "silent_watch"})


NEEDS_TABLE = {"spill_detected", "spill_cleaned", "table_cleaned", "guest_left", "item_left_behind", "guest_seated", "order_placed",
               "call_staff", "bill_requested"}


def make_judges_router(data, agent, has_credentials, bus=None, desk=None, procurement=None,
                       decisions=None) -> APIRouter:
    router = APIRouter()
    hub = Hub()
    if bus is not None:
        hub.dash = bus.clients        # one set of dashboard sockets for scenario reactions and spec events
    agent_lock = threading.Lock()     # OrderAgent keeps per-run state; one run at a time

    def load_catalog():
        with open(SCENARIOS_PATH, encoding="utf-8") as f:
            return json.load(f)

    catalog = load_catalog()
    scenarios = {s["id"]: s for s in catalog["scenarios"]}
    personas = {p["id"]: p for p in catalog["personas"]}
    timing = catalog.get("demo", {})

    def table_ids():
        return [t["table_id"] for t in data.get_tables()]

    def safe_log(event, **details):
        try:
            data.log_event(event, **details)
        except NotSupported:
            pass

    # ---------------- reactions (what the panel and the dashboard show) ----------------
    async def react(cmd_id, event, table, title_ar, lines, kind="info", source="demo", refresh=("all",), extra=None):
        cmd = hub.commands.get(cmd_id or "", {})
        r = {"type": "reaction", "id": f"r-{len(hub.reactions) + 1}-{datetime.now():%H%M%S%f}",
             "ts": _now(), "command_id": cmd_id, "scenario": cmd.get("scenario"), "event": event,
             "table": table, "title_ar": title_ar, "lines": lines, "kind": kind, "source": source,
             **(extra or {})}
        hub.reactions.appendleft(r)
        shift = getattr(router, "shift", None)
        if shift is not None:
            shift.observe(r)
        await hub.to_dash(r)
        await hub.to_dash({"type": "refresh", "what": list(refresh), "ts": _now()})
        return r

    # ---------------- event handlers: Unity / demo -> existing pipeline ----------------
    async def place_persona_order(table, persona, cmd_id, source, use_agent):
        text = persona["order_text"].format(table=table, table_no=table.lstrip("Tt"))
        if use_agent and has_credentials():
            await hub.to_dash({"type": "agent_thinking", "command_id": cmd_id, "table": table,
                               "text": text, "ts": _now()})
            try:
                def run():
                    with agent_lock:
                        return agent.run(text)
                res = await asyncio.to_thread(run)
                if decisions:
                    decisions.from_claude(res, text, origin=f"sim guest ({source})")
                sub = res.get("submitted")
                lines = [f"🗣️ «{text}»", f"🤖 الوكيل: {res.get('reply', '')[:400]}"]
                lines += [f"🔧 {t['tool']}" + ("" if t["ok"] else " ✗") for t in res.get("trace", [])]
                if sub:
                    return await order_reaction(sub, table, cmd_id, source, lines, via="agent")
                return await react(cmd_id, "order_placed", table, "الوكيل لم يُرسل طلباً", lines, "warn", source,
                                   ("tables", "approvals", "audit"))
            except (AgentError, NotSupported, Exception) as e:   # never break the live demo
                safe_log("SIM_AGENT_FALLBACK", table_id=table, error=str(e)[:200])
                fallback_note = f"⚠️ الوكيل غير متاح ({str(e)[:120]}) فاستُخدم الطلب الجاهز للشخصية"
        elif use_agent:
            fallback_note = "ℹ️ لا توجد مفاتيح Claude على الخادم: استُخدم الطلب الجاهز للشخصية مباشرة"
        else:
            fallback_note = "ℹ️ الوكيل مُطفأ من اللوحة: استُخدم الطلب الجاهز للشخصية مباشرة"
        items, swaps = substitute_out_of_stock(persona["items"], persona.get("allergies", []))
        try:
            sub = data.create_order(table, items, 0.0, persona.get("allergies", []),
                                    persona.get("guests"), "", persona.get("_channel") or "unity")
        except (ValueError, KeyError, NotSupported) as e:
            return await react(cmd_id, "order_placed", table, "تعذّر إنشاء الطلب",
                               [f"🗣️ «{text}»", fallback_note, f"❌ {e}"], "error", source, ("tables", "menu", "audit"))
        return await order_reaction(sub, table, cmd_id, source, [f"🗣️ «{text}»", fallback_note] + swaps, via="direct")

    def substitute_out_of_stock(items, allergies):
        """Persona orders are fixed lists; with the real (small) stock some lines run out. Swap such a
        line for the closest in-stock item of the same category that adds none of the guest's allergens,
        the way staff would offer an alternative. Returns (items, Arabic notes)."""
        menu = {m["item_code"]: m for m in data.get_menu()}
        avoid = {a.lower() for a in allergies or []}
        out, notes, used = [], [], {}
        for it in items:
            m = menu.get(it["item_code"])
            qty = int(it["qty"])
            if not m or m["stock_qty"] - used.get(m["item_code"], 0) >= qty:
                out.append(dict(it))
                if m:
                    used[m["item_code"]] = used.get(m["item_code"], 0) + qty
                continue
            cands = [c for c in menu.values() if c["item_code"] != m["item_code"]
                     and c.get("category_en") == m.get("category_en")
                     and c["stock_qty"] - used.get(c["item_code"], 0) >= qty
                     and not avoid & {a.lower() for a in c.get("allergens", [])}]
            cands.sort(key=lambda c: abs(c["price_jod"] - m["price_jod"]))
            if cands:
                c = cands[0]
                used[c["item_code"]] = used.get(c["item_code"], 0) + qty
                out.append({"item_code": c["item_code"], "qty": qty})
                notes.append(f"🔁 {m.get('name_ar') or m['name_en']} غير متوفر بالكمية المطلوبة (المخزون {m['stock_qty']}) "
                             f"فاقترح الوكيل {c.get('name_ar') or c['name_en']}")
            else:
                out.append(dict(it))     # nothing similar: keep it, the rules send it to the manager
                notes.append(f"⚠️ {m.get('name_ar') or m['name_en']} غير متوفر بالكمية المطلوبة ولا يوجد بديل مناسب")
        return out, notes

    async def order_reaction(sub, table, cmd_id, source, lines, via):
        o = sub["order"]
        pending = sub["status"] == "pending_approval"
        lines = lines + [f"🧾 {o['order_id']} · {o.get('total_jod', o.get('total', 0)):.2f} JOD · رقم الاستلام #{o.get('pickup_no')}"]
        why = {"discount": "خصم أعلى من المسموح", "inventory": "صنف ما بنقدر نحضّره", "empty_table": "الكاميرا ما شافت حدا على الطاولة (احتمال طلب وهمي)"}
        note = {"allergen": "⚠️ حساسية معلنة: الوكيل بعث موظف يتأكد مع الزبون قبل التحضير",
                "high_total": "📣 طلب كبير: الوكيل نبّه البار", "low_stock": "📦 آخر الكمية: الوكيل بيتابع المخزون"}
        for t in sub.get("triggers") or []:
            if pending and t.get("blocking", t.get("type") in why):
                lines.append(f"✋ {why.get(t.get('type'), t.get('message', t.get('type')))}")
            elif t.get("type") in note:
                lines.append(note[t["type"]])
        ch = {"waiter": "🧑‍🍳 أخذه النادل على الطاولة", "qr": "📱 من جلسة NFC على الطاولة"}.get(o.get("source"))
        if ch:
            lines.insert(0, ch)
        lines.append("✋ موقوف لمراجعة المدير" if pending else "✅ راح للبار مباشرة")
        return await react(cmd_id, "order_placed", table,
                           f"طلب جديد على {table}" + (" موقوف للمراجعة" if pending else ""),
                           lines, "warn" if pending else "ok", source, ("tables", "approvals", "menu", "audit"),
                           {"order_id": o["order_id"], "approval_id": sub.get("approval_id"), "via": via})

    ACTIVITY = {"customer_entered", "door_event", "guest_seated", "order_placed", "call_staff", "bill_requested",
                "water_served", "waitlist_join", "occupancy"}
    open_lock = asyncio.Lock()

    router.hold = False          # the manager closed the day by hand: no automatic reopening until they open it

    async def ensure_open(origin, force=False):
        """The café is never 'closed' on one screen and serving on another: any guest activity (Unity, the guest
        menu) while no day runs opens today's day, and Unity (if connected) joins it."""
        if not force and (router.hold or os.getenv("CAFE_AUTO_OPEN", "1") != "1"):
            return
        async with open_lock:
            if not day.running and not router.skip.get("running"):
                await day_action("start", day.speed if day.speed in SPEEDS else 1, day.use_agent, f"activity:{origin}")

    router.ensure_open = ensure_open
    router.event_log = []
    from .cafe_facts import note_event

    async def handle_event(ev: SimEvent, source: str):
        cmd = hub.commands.get(ev.command_id or "", {})
        table = (ev.table or cmd.get("table") or "").upper() or None
        if not table and ev.event in ("guest_seated", "order_placed"):
            table = hub.reservations.get(ev.command_id or "")      # wheelchair: the table the agent reserved
        p = ev.payload or {}
        try:
            note_event(router.event_log, ev.event, p)            # for the /llm page ("if 4 customers come in together")
        except Exception:  # noqa: BLE001 - never stop a café event because of the LED page
            pass
        persona = personas.get(p.get("persona") or (cmd.get("persona") or {}).get("id") or "") or {}
        safe_log("SIM_EVENT", sim_event=ev.event, table_id=table, source=source, command_id=ev.command_id)
        if not day.running and ev.event in ACTIVITY and not router.skip.get("running"):
            await ensure_open(source)           # people in the café = the café is open: one state everywhere
        if ev.event == "waitlist_join":                  # Unity: a group found no table and took a table pager
            if day.running:
                day.waitlist_join(int(p.get("guests") or 2), p.get("needs") or [], p.get("group_id"), source)
            return {"ok": True}
        if ev.event == "water_served":                   # Unity put the bottle down itself: bill + stock, once per visit
            t_ = (ev.table or "").upper()
            if day.running and t_ and t_ not in day.water_served:
                day.serve_water(t_, int(p.get("guests") or p.get("qty") or 1), p.get("staff_id"), from_unity=True)
            return {"ok": True}
        if ev.event == "call_answered":                  # the 3D waiter reached the table: close the guest's call
            t_ = (ev.table or "").upper()
            for a_ in list(desk.alerts.values()) if desk else []:
                if a_["status"] == "open" and a_["kind"] == "call_staff" and a_["table_id"] == t_:
                    try:
                        desk.done(a_["alert_id"], by=f"{p.get('staff_id') or 'staff'} (Unity)")
                    except Exception:
                        pass
            return {"ok": True}
        if ev.event in ("staff_break", "accessibility_detected", "host_at_door", "guest_assisted") and day.running:
            await on_floor_event(ev.event, p, (ev.table or "").upper() or None)
            return {"ok": True}
        sp = getattr(day, "spills", None)
        if sp is not None and ev.event in ("spill_detected", "spill_cleaned", "task_started") and not ev.table \
                and p.get("spill_id"):                   # Unity: a puddle on the floor (aisle, counter, entrance)
            if not day.running:
                return {"ok": True}
            if ev.event == "spill_detected":
                await sp.floor(p, by="camera")
            elif ev.event == "task_started" and p.get("action") == "clean_spill":
                await sp.started(p.get("spill_id"), p.get("staff_id"))
            elif ev.event == "spill_cleaned":
                await sp.cleaned_id(p.get("spill_id"), p.get("staff_id"))
            return {"ok": True}
        if ev.event == "waitlist_left":
            w = day.host.by_group(p.get("group_id"))
            if w:
                day.waitlist_left(w)
            return {"ok": True}
        if table and table not in table_ids():
            return await react(ev.command_id, ev.event, table, f"طاولة غير معروفة {table}",
                               [f"❌ لا توجد طاولة بالرقم {table}"], "error", source, ("audit",))
        if not table and ev.event in NEEDS_TABLE:
            return await react(ev.command_id, ev.event, None, "الحدث بلا طاولة",
                               [f"⚠️ الحدث «{ev.event}» يحتاج رقم طاولة، ولا توجد طاولة محجوزة له · لم يتغير شيء"],
                               "warn", source, ("audit",))
        try:
            if ev.event == "spill_detected":
                t = data.set_table_state(table, "Spill Alert", by=source)
                return await react(ev.command_id, ev.event, table, f"انسكاب على {table}", [
                    "📷 الكاميرا رصدت انسكاب",
                    f"🔴 الطاولة {table} ← {STATE_AR['Spill Alert']} · لمبتها صارت حمرا",
                    "🧠 الوكيل بيقرر هلأ مين يروح ومتى"],
                    "alert", source, ("tables", "audit"))
            if ev.event == "spill_cleaned":
                if getattr(day, "spills", None) and day.spills.active(table):
                    await day.spills.cleaned(table, by="staff")
                    return {"ok": True, "table": table}
                data.set_table_state(table, "Clean", by=source)
                return await react(ev.command_id, ev.event, table, f"تنظيف {table}",
                                   [f"🟢 الطاولة {table} ← {STATE_AR['Clean']}"], "ok", source, ("tables", "audit"))
            if ev.event == "table_cleaned":
                # Unity: a staff member finished wiping the table (reason "state_sync" / "closing" = the scene's tables
                # are clean). A table with guests is never touched; a table the cameras are deciding on follows them.
                t = next((x for x in data.get_tables() if x["table_id"] == table), None)
                if not t or t.get("guests") or t["state"] not in ("Needs Cleaning", "Spill Alert"):
                    return {"ok": True, "table": table, "state": t and t["state"]}
                data.set_table_state(table, "Clean", by=p.get("reason") or source)
                day.stats["cleanings"] = day.stats.get("cleanings", 0) + 1
                if p.get("reason") in ("state_sync", "closing"):
                    return {"ok": True, "table": table, "state": "Clean"}
                return await react(ev.command_id, ev.event, table, f"تنظيف {table}",
                                   [f"🧽 الموظف نظّف الطاولة {table}", f"🟢 الطاولة ← {STATE_AR['Clean']}"],
                                   "ok", source, ("tables", "audit"))
            if ev.event == "guest_left":
                if table == day.journey_seat() and "wind_down" not in getattr(day, "closing_done", set()):
                    return {"ok": True, "table": table, "ignored": "the person trying it is still seated"}
                data.guests_left(table, by=source)
                if desk:
                    desk.close_table(table)
                day.on_left(table)
                return await react(ev.command_id, ev.event, table, f"الزبون غادر {table}",
                                   [f"🚶 الزبون غادر الطاولة {table}", f"🟠 الطاولة ← {STATE_AR['Needs Cleaning']}"],
                                   "info", source, ("tables", "audit"))
            if ev.event == "item_left_behind":
                obj = str(p.get("object", "bag"))[:40]
                data.report_left_behind(table, obj, by=source)
                return await react(ev.command_id, ev.event, table, f"غرض منسي على {table}", [
                    f"👜 الكاميرا رصدت «{obj}» بعد مغادرة الزبون",
                    f"🟣 الطاولة {table} ← {STATE_AR['Left Behind']} · LED بنفسجي يومض",
                    "📋 سُجّل في الأغراض المفقودة لتسليمه للزبون"], "warn", source, ("tables", "audit"))
            if ev.event == "guest_seated":
                guests = int(p.get("guests") or persona.get("guests") or 1)
                needs = p.get("needs", persona.get("needs", []))
                data.seat_guests(table, guests, needs, persona.get("id", ""))
                day.on_seated(table, {**persona, "guests": guests, "journey": bool(p.get("journey"))}, source)
                lines = [f"{persona.get('emoji', '🧑')} {persona.get('name_ar', 'زبون')} جلس على {table} ({guests} أشخاص)",
                         f"🔵 الطاولة ← {STATE_AR['Occupied']}"]
                if needs:
                    NEED_AR = {"wheelchair_accessible": "كرسي متحرك", "child_seat": "كرسي أطفال", "quiet": "مكان هادي", "visual_assist": "مرافقة لزبون كفيف"}
                    lines.append("♿ احتياجات مسجّلة: " + "، ".join(NEED_AR.get(n, n) for n in needs))
                if persona.get("allergies"):
                    ALG_AR = {"Tree nuts": "مكسرات", "Milk": "حليب", "Gluten": "جلوتين", "Peanuts": "فول سوداني", "Eggs": "بيض"}
                    lines.append("⚠️ حساسية معلنة: " + "، ".join(ALG_AR.get(a, a) for a in persona["allergies"]))
                return await react(ev.command_id, ev.event, table, f"زبون جديد على {table}", lines, "info", source,
                                   ("tables", "audit"))
            if ev.event == "order_placed":
                if p.get("items"):     # Unity sent its own items: run them through the same rules
                    persona = {**persona, "items": p["items"], "allergies": p.get("allergies", persona.get("allergies", [])),
                               "name_en": persona.get("name_en", "Unity guest"),
                               "order_text": p.get("text") or persona.get("order_text") or "Table {table}: order"}
                if p.get("text") and p.get("fallback_items"):
                    persona = {**persona, "items": p["fallback_items"], "allergies": p.get("allergies", persona.get("allergies", [])),
                               "name_en": persona.get("name_en", "Guest")}
                if not persona:
                    persona = personas["regular"]
                use_agent = cmd.get("use_agent", True) and not p.get("items")
                if p.get("text"):
                    persona = {**persona, "order_text": p["text"]}
                if p.get("channel") in ("waiter", "qr"):
                    persona = {**persona, "_channel": p["channel"]}
                    use_agent = False
                return await place_persona_order(table, persona, ev.command_id, source, use_agent)
            if ev.event == "customer_entered":           # door camera: people came in
                guests = int(p.get("guests") or 1)
                data.record_entry(guests, False, by=p.get("camera") or source)
                day.door_seen(guests)                    # a customer only once they sit down or order
                return await react(ev.command_id, ev.event, None, f"دخول {guests} شخص",
                                   [f"📷 كاميرا الباب رصدت دخول {guests} شخص",
                                    "🧮 بينحسبوا زباين لما يقعدوا أو يطلبوا (اللي بيطلع بدون ما يقعد ما بينحسب)"],
                                   "info", source, ("audit",))
            if ev.event == "door_event":                  # door camera: wheelchair user (or other need) at the door
                guests = int(p.get("guests") or persona.get("guests") or 1)
                wheelchair = bool(p.get("wheelchair", True))
                data.record_entry(guests, wheelchair, by=p.get("camera") or source)
                day.door_seen(guests)
                if not table:
                    table = day.free_table(guests, accessible=wheelchair) if day.running else None
                    if not table:
                        tables = {t["table_id"]: t for t in data.get_tables()}
                        free = [t for t in tables.values() if t["state"] == "Clean" and not t.get("guests")]
                        acc = [t for t in free if "wheelchair_accessible" in (t.get("accessibility") or [])]
                        pool = acc or free
                        if not pool:      # nothing clean: take an empty table that only needs a wipe
                            empty = [t for t in tables.values() if not t.get("guests") and t["state"] != "Occupied"]
                            pool = [t for t in empty if "wheelchair_accessible" in (t.get("accessibility") or [])] or empty
                        table = pool[0]["table_id"] if pool else None
                lines = [f"📷 كاميرا الباب رصدت زبوناً على كرسي متحرك ({guests} أشخاص)" if wheelchair
                         else f"📷 كاميرا الباب رصدت زبوناً يحتاج مساعدة ({guests} أشخاص)"]
                if table:
                    hub.reservations[ev.command_id or ""] = table
                    t = next(x for x in data.get_tables() if x["table_id"] == table)
                    ok = "wheelchair_accessible" in (t.get("accessibility") or [])
                    lines.append(f"🤖 الوكيل حجز الطاولة {table}" + (" (مهيأة للكرسي المتحرك ♿)" if ok else " (أقرب طاولة فاضية)"))
                else:
                    lines.append("⚠️ لا توجد طاولة فاضية الآن: الوكيل نبّه الموظف لتجهيز طاولة بسرعة")
                if desk:
                    desk.open_alert("assist_door", None, "wheelchair" if wheelchair else "help", by="camera",
                                    extra={"reserved_table": table})
                lines.append("🔔 تنبيه للموظف: استقبال الزبون عند الباب ومرافقته")
                return await react(ev.command_id, ev.event, table, "زبون على كرسي متحرك عند الباب" if wheelchair
                                   else "زبون يحتاج مساعدة عند الباب", lines, "warn", source, ("tables", "audit"))
            if ev.event in ("call_staff", "need_detected"):
                reason = str(p.get("reason") or p.get("need") or ("help" if ev.event == "call_staff" else "need"))[:40]
                kind = "call_staff" if ev.event == "call_staff" else "need"
                if not desk:
                    raise NotSupported("staff alerts are not available")
                a, new = desk.open_alert(kind, table, reason, by=p.get("camera") or source)
                how = "📷 الكاميرا رصدت يداً مرفوعة" if p.get("gesture") == "raised_hand" else (
                    "📷 الكاميرا رصدت احتياجاً" if kind == "need" else "🙋 الزبون ضغط «استدعاء النادل»")
                return await react(ev.command_id, ev.event, table, f"{a['kind_ar']} · {table}", [
                    how + (f" ({a['reason_ar'] or reason})" if reason else ""),
                    "🔔 ظهرت بطاقة تنبيه للموظفين في لوحة التحكم" if new else "↩️ التنبيه مفتوح أصلاً (تكرار)"],
                    "warn", source, ("alerts", "audit"), {"alert_id": a["alert_id"]})
            if ev.event == "bill_requested":
                if not desk:
                    raise NotSupported("bills are not available")
                a, new = desk.open_alert("bill_requested", table, by=p.get("camera") or source)
                tab = a.get("tab") or desk.tab(table)
                lines = ["📷 الكاميرا رصدت إشارة طلب الحساب" if p.get("gesture") else "🧾 الزبون ضغط «طلب الحساب»",
                         f"💳 الفاتورة المفتوحة: {tab['total_jod']:.2f} JOD ({len(tab['orders'])} طلب)"]
                if tab.get("pending_jod"):
                    lines.append(f"⏳ منها {tab['pending_jod']:.2f} JOD بانتظار الموافقة")
                lines.append("🔔 بطاقة «طلب الحساب» ظهرت للموظفين" if new else "↩️ الطلب مفتوح أصلاً (تكرار)")
                return await react(ev.command_id, ev.event, table, f"طلب الحساب · {table}", lines, "warn", source,
                                   ("alerts", "audit"), {"alert_id": a["alert_id"]})
            if ev.event == "delivery_arrived":
                # A truck at the back door: it brings the purchase order named in the event, else the oldest
                # approved order still on the road, else (no order) the items listed in the event.
                po = None
                if procurement:
                    if p.get("po_id"):
                        try:
                            po = procurement.get(str(p["po_id"]))
                        except KeyError:
                            po = None
                        if po and po["status"] == "delivered":
                            return await react(ev.command_id, ev.event, None, f"الطلبية {po['po_id']} مستلمة سابقاً",
                                               ["ℹ️ لم يتغير المخزون (استلام مكرر)"], "info", source, ("audit",))
                    else:
                        po = procurement.oldest_open()
                if po and po["status"] in ("ordered", "delayed"):
                    po, changes = procurement.receive(po["po_id"], by=p.get("camera") or source)
                    lines = [f"🚚 وصلت طلبية الشراء {po['po_id']} من {po['supplier']}"
                             + (f" (متأخرة {po.get('delays')} مرة)" if po.get("delays") else "")]
                else:
                    changes = data.restock(p.get("items", []), p.get("supplier", ""), by=source)
                    lines = [f"🚚 وصلت شحنة من {p.get('supplier', 'المورّد')}"
                             + (" (بدون طلبية شراء معتمدة)" if procurement else "")]
                day.on_delivery()
                lines += [f"📦 {c.get('name_ar') or c['name_en']}: {c['old']} → {c['new']} ({c['stock_status']})"
                          for c in changes]
                return await react(ev.command_id, ev.event, None, "تحديث المخزون", lines, "ok", source,
                                   ("menu", "audit"), {"inventory": changes, "po_id": po["po_id"] if po else None})
            return await react(ev.command_id, ev.event, table, f"حدث من المحاكاة: {ev.event}",
                               [json.dumps(p, ensure_ascii=False)[:300]], "info", source, ("audit",))
        except NotSupported as e:
            return await react(ev.command_id, ev.event, table, "غير مدعوم في مصدر البيانات الحالي",
                               [f"❌ {e}"], "error", source, ("audit",))
        except (KeyError, ValueError) as e:
            return await react(ev.command_id, ev.event, table, "تعذّر تطبيق الحدث", [f"❌ {e}"], "error", source, ("audit",))

    # ---------------- Demo Mode ----------------
    async def play_demo(cmd, reason):
        await asyncio.sleep(float(timing.get("first_event_delay_s", 1.5)))
        sc = scenarios[cmd["scenario"]]
        for i, e in enumerate(sc["demo_events"]):
            if i:
                await asyncio.sleep(float(timing.get("between_events_s", 1.2)))
            await handle_event(SimEvent(event=e["event"], table=cmd["table"], payload=dict(e.get("payload", {})),
                                        command_id=cmd["id"]), "demo")
        await hub.to_dash({"type": "scenario_done", "command_id": cmd["id"], "mode": "demo", "reason": reason,
                           "ts": _now()})

    async def watch_ack(cmd):
        await asyncio.sleep(float(timing.get("unity_ack_timeout_s", 4)))
        if hub.pending.pop(cmd["id"], None):
            await hub.to_dash({"type": "notice", "command_id": cmd["id"], "kind": "warn", "ts": _now(),
                               "text_ar": "Unity لم يرد في الوقت المحدد، فتم تشغيل السيناريو بوضع التجربة"})
            await play_demo(cmd, "unity_timeout")

    def spawn(coro):
        task = asyncio.create_task(coro)
        router.tasks.add(task)
        task.add_done_callback(router.tasks.discard)

    router.tasks = set()

    # ---------------- normal day (day_sim.py) ----------------
    day = DayEngine(data, desk, catalog["personas"], handle_event, react, hub.to_dash, hub.to_unity, spawn,
                    lambda: bool(has_credentials()), procurement, decisions)
    router.day = day
    router.hub = hub
    # someone is watching = a dashboard / judges page is open, or any page (cashier...) read the approval queue in the
    # last 60 s. While someone watches, held orders and purchase orders wait for a human decision.
    day.queue_seen = 0.0
    day.watching = lambda: bool(hub.dash) or time.time() - day.queue_seen < 60
    router.personas = personas
    if desk:
        desk.listeners.append(day.on_alert)
    if procurement:
        procurement.day = day

        async def supplier_arrives(po):
            """ETA reached: the truck is at the back door. Unity is told (to animate it); the stock update
            runs through the same delivery_arrived handler as a camera event."""
            await hub.to_unity({"type": "agent_action", "action": "receive_delivery", "table": None,
                                "po_id": po["po_id"], "items": [{"item_code": i["item_code"], "qty": i["qty"]}
                                                                for i in po["items"]],
                                "command_id": day.cmd_id, "clock": day.status()["clock"] if day.running else None})
            await handle_event(SimEvent(event="delivery_arrived", table=None, command_id=day.cmd_id if day.running else None,
                                        payload={"po_id": po["po_id"], "supplier": po["supplier"],
                                                 "camera": "back_door_cam"}), "supplier")
        procurement.on_arrival = supplier_arrives

    def unity_alive(within=15.0):
        return any(time.time() - hub.seen.get(w, 0) < within for w in hub.unity)

    async def watch_day_ack(cmd):
        # Unity WebGL in a browser needs ~20 s to load its scene before it reads its first command. Giving up after
        # 4 s made the server run its own (invisible) guests while Unity ran its own: two cafés out of step.
        # So: wait while Unity is still connected and talking, and fall back to demo only if it is gone or silent.
        waited = float(timing.get("unity_ack_timeout_s", 4))
        await asyncio.sleep(waited)
        patience = float(os.getenv("CAFE_UNITY_LOAD_S", "60"))
        while cmd["id"] in hub.pending and waited < patience and unity_alive():
            await asyncio.sleep(1)
            waited += 1
        if hub.pending.pop(cmd["id"], None) and day.cmd_id == cmd["id"] and day.mode == "unity":
            day.switch_to_demo()
            await hub.to_dash({"type": "notice", "command_id": cmd["id"], "kind": "warn", "ts": _now(),
                               "text_ar": "Unity ما رد على فتح اليوم: الكافيه مفتوح بانتظار Unity" if not day.invents()
                               else "Unity لم يرد على «بدء يوم طبيعي»، فالخادم يحاكي اليوم بزباين من عنده"})
            await day.push(force=True)

    async def day_action(action, speed=None, use_agent=False, origin="dashboard", clock=None, fresh=True, force_demo=False):
        """One control for the day, used by the dashboard button AND by Unity's own Play / Start Day.
        With Unity connected, the 3D scene is the café: Unity gets the command and plays the guests."""
        if action == "start" and origin == "unity" and day.running and clock is None:
            # Unity pressed Play / reconnected while today is already running: join today at the same clock,
            # never throw away the day's guests, orders and sales
            clock, fresh, speed, use_agent = day.clock, False, day.speed, day.use_agent
        if action == "start":
            if not origin.startswith("activity"):
                router.hold = False                      # opened by hand (or Unity Play): the daily cycle runs again
            mode = "unity" if hub.unity and not force_demo else "demo"
            speed = speed if speed in SPEEDS else 2
            open_at = hhmm(clock) if clock is not None else "07:00"
            cmd = {"type": "command", "id": hub.next_id(), "scenario": "start_normal_day", "table": None,
                   "speed": speed, "day": {"open": open_at, "close": "23:00",
                                           "sim_minutes_per_second": base_rate(mode) * speed, "sim_min_per_s": base_rate(mode) * speed},
                   "ts": _now(), "use_agent": use_agent, "origin": origin}
            hub.commands[cmd["id"]] = cmd
            safe_log("JUDGE_DAY", action="start", mode=mode, speed=speed, command_id=cmd["id"], origin=origin)
            await day.start(cmd["id"], mode, speed, use_agent, clock=clock, fresh=fresh)
            cmd["day"].update(day.day_info())        # date, weekday and the hourly customer flow for Unity
            cmd["clock"] = cmd["day"]["clock"] = hhmm(day.clock)   # Unity starts at the server's current time
            cmd["day"]["sim_min_per_s"] = day.sim_min_per_s()
            if mode == "unity":
                hub.pending[cmd["id"]] = cmd
                await hub.to_unity({k: v for k, v in cmd.items() if k != "use_agent"})
                spawn(watch_day_ack(cmd))
            return {"ok": True, "mode": mode, "command": cmd, "day": day.status()}
        if action not in ("pause", "resume", "stop", "speed"):
            raise HTTPException(400, "action must be start, pause, resume, stop or speed")
        if not day.running and action != "stop":
            raise HTTPException(409, "No normal day is running; start one first")
        if action == "speed":
            if speed not in SPEEDS:
                raise HTTPException(400, f"speed must be one of {SPEEDS}")
            await day.set_speed(speed)
        else:
            was_running = day.running
            await {"pause": day.pause, "resume": day.resume, "stop": day.stop}[action]()
            if action == "stop" and origin in ("dashboard", "arduino", "voice"):
                router.hold = True                       # closed by hand: stays closed until opened by hand
            if action == "stop" and was_running:
                # closing the day early (dashboard or the board's STOP) still books it: the reports keep today's sales
                if getattr(day, "close_books", None):
                    try:
                        day.last_books = day.close_books(partial=True)
                    except Exception as e:
                        print("stop books:", e)
        safe_log("JUDGE_DAY", action=action, speed=day.speed, command_id=day.cmd_id, origin=origin)
        if hub.unity:
            await hub.to_unity({"type": "command", "id": hub.next_id(),
                                "scenario": {"pause": "pause_day", "resume": "resume_day", "stop": "stop_day",
                                             "speed": "set_day_speed"}[action],
                                "day_command_id": day.cmd_id, "speed": day.speed, "clock": day.status()["clock"],
                                "sim_min_per_s": day.sim_min_per_s(),
                                "table": None, "ts": _now()})
        return {"ok": True, "day": day.status()}

    router.day_action = day_action
    router.react = react
    router.order_reaction = order_reaction

    # ---------------- autopilot: the café runs day after day on its own ----------------
    router.autopilot = os.getenv("CAFE_AUTOPILOT", "0") == "1"

    async def next_day():
        if not router.autopilot or router.skip.get("running"):
            return
        await asyncio.sleep(float(os.getenv("CAFE_AUTOPILOT_GAP_S", "20")))
        if router.autopilot and not day.running:
            await ensure_open("autopilot")

    day.on_finished = next_day

    # ---------------- "skip N working days": the café really works N days through the agent, fast ----------------
    router.skip = {"running": False, "done": 0, "total": 0, "days": [], "error": ""}

    class SkipBody(BaseModel):
        days: int = 10

    async def run_skip(n):
        sk = router.skip
        try:
            if day.running:
                await day.stop(quiet=True)
            await hub.to_unity({"type": "command", "id": hub.next_id(), "scenario": "fast_forward", "status": "start",
                                "days": n, "table": None, "ts": _now()})
            for i in range(n):
                if not sk["running"]:
                    break
                day.turbo = True
                await day_action("start", 20, day.use_agent, "skip_days", force_demo=True)
                while day.running:
                    await asyncio.sleep(0.2)
                day.turbo = False
                row = day.last_books or {}
                sk["done"] = i + 1
                sk["days"].append({k: row.get(k) for k in ("date", "weekday_ar", "guests", "orders", "revenue_jod",
                                                         "net_profit_jod", "walkouts", "avg_wait_min")})
                await hub.to_dash({"type": "skip_progress", **sk, "ts": _now()})
        except Exception as e:
            sk["error"] = str(e)[:200]
        finally:
            day.turbo = False
            sk["running"] = False
            await hub.to_unity({"type": "command", "id": hub.next_id(), "scenario": "fast_forward", "status": "done",
                                "days": sk["done"], "table": None, "ts": _now()})
            await hub.to_dash({"type": "skip_progress", **sk, "ts": _now()})
            lines = [f"📅 {d['date']} {d.get('weekday_ar') or ''}: {d.get('guests')} زبون · {d.get('orders')} طلب · "
                     f"صافي {d.get('net_profit_jod')} د.أ" for d in sk["days"]]
            await react(None, "days_skipped", None, f"⏩ الوكيل شغّل الكافيه {sk['done']} أيام عمل كاملة",
                        lines[-10:] + ["📈 كل الأيام انحفظت بالتقارير وملف Excel (مكتوب عليها تخطي سريع)"], "ok", "day", ("all",))

    @router.post("/api/judges/skip")
    async def skip_days(body: SkipBody):
        if router.skip.get("running"):
            raise HTTPException(409, "التخطي شغال هلأ")
        n = max(1, min(int(body.days), 30))
        router.skip.update(running=True, done=0, total=n, days=[], error="")
        spawn(run_skip(n))
        return {"ok": True, **router.skip}

    @router.get("/api/judges/skip")
    def skip_status():
        return router.skip

    @router.post("/api/judges/skip/stop")
    async def skip_stop():
        router.skip["running"] = False
        return router.skip

    class AutopilotBody(BaseModel):
        on: bool

    @router.post("/api/judges/autopilot")
    async def autopilot(body: AutopilotBody):
        router.autopilot = body.on
        safe_log("AUTOPILOT", on=body.on)
        await hub.to_dash({"type": "autopilot", "on": body.on, "ts": _now()})
        if body.on and not day.running:
            await day_action("start", day.speed if day.speed in SPEEDS else 2, day.use_agent, "autopilot")
        return {"ok": True, "on": router.autopilot, "day": day.status()}

    @router.post("/api/judges/day")
    async def day_control(body: DayRequest):
        return await day_action(body.action, body.speed, body.use_agent, "dashboard")

    async def unity_joined():
        """Unity connected (Play pressed). A day already running on the server moves into Unity at the same
        clock, so there is never a server day and a Unity day running side by side."""
        if day.running:
            clock, speed, use_agent = day.clock, day.speed, day.use_agent
            await day_action("start", speed, use_agent, "unity_joined", clock=clock, fresh=False)

    # ---------------- camera table states (live_vision.py -> table_vision.py) ----------------
    async def on_vision_table(table, old, new, guests, info):
        if new == "Occupied":
            day.on_seated(table, {"guests": guests}, "camera")
            open_tab = [o for o in data.get_orders(table) if o.get("source") != "table_open"]
            lines = [f"📷 الكاميرا شافت {guests} زبون على {table}", f"🔵 الطاولة ← {STATE_AR['Occupied']}"] + \
                ([f"🧾 مربوطة بطلب {open_tab[0]['order_id']} المفتوح"] if open_tab else ["🧾 لسا ما في طلب: الوكيل بيتابع"])
        elif new == "Needs Cleaning":
            unpaid = 0.0
            p = day.parties.get(table) or {}
            if desk and not p.get("bill_done"):
                try:
                    unpaid = float(desk.tab(table)["total_jod"] or 0)
                except Exception:
                    unpaid = 0.0
            day.on_left(table)
            if desk:
                desk.close_table(table)
            lines = ["📷 الكاميرا: الزبائن غادروا والطاولة فاضية", f"🟠 الطاولة ← {STATE_AR['Needs Cleaning']}"]
            if getattr(day, "shift", None):
                day.shift.urgent("table_dirty", table)
            if unpaid > 0 and day.running:
                sid = day.pick_hall(table)
                await day.agent(f"{table}: طلعوا والفاتورة مفتوحة", [
                    f"📷 الكاميرا شافتهم طالعين و🧾 فاتورة {unpaid:.2f} د.أ ما انسكّرت",
                    f"🧑‍🍳 الوكيل طلب من {sid or 'الكاشير'} يتأكد عند الكاشير إذا دفعوا هناك"], "warn", table,
                    "check_bill", staff_id=sid, amount_jod=round(unpaid, 2))
        elif new == "Spill Alert":
            lines = ["📷 الكاميرا شافت بقعة انسكاب", f"🔴 الطاولة ← {STATE_AR['Spill Alert']}", "🧠 الوكيل بيبعت موظف هلأ"]
        else:
            lines = ["📷 الكاميرا شافت موظف ينظّف الطاولة", f"🟢 الطاولة ← {STATE_AR.get(new, new)}"]
        safe_log("VISION_TABLE", table_id=table, old=old, new=new, guests=guests, **info)
        await react(day.cmd_id if day.running else None, "table_state", table,
                    f"📷 {table}: {STATE_AR.get(old, old)} ← {STATE_AR.get(new, new)}", lines,
                    "info", "camera", ("tables", "audit"),
                    extra={"vision": {"table": table, "state": new, "guests": guests, **info}})

    router.on_vision_table = on_vision_table

    # ---------------- REST ----------------
    @router.get("/api/judges/state")
    def judges_state():
        return {**hub.status(), "scenarios": catalog["scenarios"], "personas": catalog["personas"],
                "tables": table_ids(), "agent_ready": bool(has_credentials()),
                "reactions": list(hub.reactions)[:30], "day": day.status(), "autopilot": router.autopilot}

    @router.post("/api/judges/scenario")
    async def run_scenario(body: ScenarioRequest):
        sc = scenarios.get(body.scenario)
        if not sc:
            raise HTTPException(404, f"Unknown scenario {body.scenario}; use one of {list(scenarios)}")
        persona = personas.get(body.persona or "regular")
        if body.persona and not persona:
            raise HTTPException(404, f"Unknown persona {body.persona}")
        table = (body.table or sc.get("default_table") or "").upper() or None
        if table and table not in table_ids():
            raise HTTPException(404, f"Unknown table {table}")
        mode = "unity" if hub.unity else "demo"
        cmd = {"type": "command", "id": hub.next_id(), "scenario": sc["id"], "table": table,
               "persona": {k: persona.get(k) for k in ("id", "name_en", "name_ar", "guests", "needs", "allergies",
                                                      "order_text", "items")},
               "ts": _now(), "use_agent": body.use_agent}
        hub.commands[cmd["id"]] = cmd
        if len(hub.commands) > 200:
            hub.commands.pop(next(iter(hub.commands)))
        safe_log("JUDGE_SCENARIO", scenario=sc["id"], table_id=table, persona=persona["id"], mode=mode,
                 command_id=cmd["id"])
        await hub.to_dash({"type": "scenario_started", "command": cmd, "mode": mode,
                           "title_ar": sc["title_ar"], "icon": sc["icon"], "ts": _now()})
        await hub.to_dash({"type": "refresh", "what": ["audit"], "ts": _now()})
        if mode == "unity":
            hub.pending[cmd["id"]] = cmd
            await hub.to_unity({k: v for k, v in cmd.items() if k != "use_agent"})
            spawn(watch_ack(cmd))
        elif sc["id"] == "waitlist_group":
            w = day.waitlist_join(int(persona.get("guests") or 2), list(persona.get("needs") or []), source="judge")
            w["persona"] = {k: persona.get(k) for k in ("id", "name_ar", "guests", "needs", "allergies", "items", "order_text")}
        else:
            spawn(play_demo(cmd, "no_unity"))
        return {"ok": True, "mode": mode, "command": cmd}

    async def scenario(sc_id, table=None):
        """Used by voice commands: catalog scenarios go through the normal path, Unity-only ones straight to Unity."""
        if sc_id in scenarios:
            return await run_scenario(ScenarioRequest(scenario=sc_id, table=table))
        cmd = {"type": "command", "id": hub.next_id(), "scenario": sc_id, "table": table, "ts": _now()}
        if not hub.unity:
            return {"ok": False, "mode": "none", "command": cmd, "error": "Unity مش متصل"}
        await hub.to_unity(cmd)
        return {"ok": True, "mode": "unity", "command": cmd}

    async def set_autopilot(on):
        return await autopilot(AutopilotBody(on=on))

    # ---------------- every control of the 3D café comes from the dashboard ----------------
    SCENE = {"morning": "day_mode", "evening": "night_mode", "normal": "set_normal", "peak": "set_peak"}
    VIOLATIONS = {"no_hairnet": "بدون شبكة شعر", "no_gloves": "بدون كفوف", "no_uniform": "بدون زي"}

    class SceneBody(BaseModel):
        action: str                       # morning | evening | normal | peak | uniform_violation
        staff_id: str | None = None
        violation: str | None = None
        seconds: int = 60

    @router.post("/api/judges/scene")
    async def scene(body: SceneBody):
        if body.action in SCENE:
            r = await scenario(SCENE[body.action])
            return {**r, "ar": {"morning": "صباح", "evening": "مسا", "normal": "زحمة عادية", "peak": "وقت ذروة"}[body.action]}
        if body.action == "uniform_violation":
            if body.violation not in VIOLATIONS or not body.staff_id:
                raise HTTPException(400, f"violation must be one of {list(VIOLATIONS)} with a staff_id")
            cmd = {"type": "command", "id": hub.next_id(), "scenario": "uniform_violation", "table": None,
                   "staff_id": body.staff_id.upper(), "violation": body.violation, "seconds": body.seconds, "ts": _now()}
            if not hub.unity:
                return {"ok": False, "mode": "none", "command": cmd, "error": "Unity مش متصل: المخالفة بتنشاف بس بالمشهد ثلاثي الأبعاد"}
            hub.commands[cmd["id"]] = cmd
            await hub.to_unity(cmd)
            return {"ok": True, "mode": "unity", "command": cmd, "ar": f"{body.staff_id.upper()} {VIOLATIONS[body.violation]}"}
        raise HTTPException(400, "action must be morning, evening, normal, peak or uniform_violation")

    router.scenario = scenario
    router.set_autopilot = set_autopilot
    router.scenario_ids = lambda: list(scenarios)

    @router.post("/api/sim/event")
    async def sim_event(ev: SimEvent):
        if ev.command_id:
            hub.pending.pop(ev.command_id, None)
        r = await handle_event(ev, "unity")
        return {"ok": r.get("kind") != "error", "reaction": r}

    U_STATE = {"free": "Clean", "occupied": "Occupied", "dirty": "Needs Cleaning", "spill": "Spill Alert",
               "lost": "Left Behind"}
    router.U_STATE = U_STATE

    assists = {}

    async def on_floor_event(event, p, table):
        """Unity: staff resting on the storage bench, a guest who needs help seen outside, the host reaching them."""
        sid = p.get("staff_id")
        if event == "staff_break":
            where = {"storage_bench": "مقعد الاستراحة بالمخزن"}.get(p.get("place"), p.get("place") or "الاستراحة")
            await day.agent(f"{sid or 'موظف'} بالبريك", [f"🪑 {'قاعد على' if p.get('status') == 'seated' else 'رايح على'} {where}",
                                                       "📷 كاميرا المخزن شافته · الوكيل غطّى مكانه بالقاعة"], "info", None, None)
            return
        aid = str(p.get("assist_id") or "")
        if event == "accessibility_detected":
            if aid in assists:
                return
            need = {"wheelchair": "كرسي متحرك", "blind": "زبون كفيف"}.get(p.get("need"), p.get("need") or "مساعدة")
            free = day.free_staff()
            host = "C" if not free and "C" in day.host.staff else (free[0] if free else (day.hall_staff() or [None])[0])
            assists[aid] = {"staff": host, "need": need, "at": day.clock}
            table = table or day.free_table(int(p.get("guests") or 1), accessible=True)
            await day.agent(f"استقبال عالباب: {need}", [
                f"📷 {p.get('camera') or 'الكاميرا الخارجية'} شافت {need} {p.get('location_ar') or 'جاي عالمدخل'} (بيوصل خلال {p.get('eta_s', '?')} ث)",
                f"🧑‍🍳 الوكيل بعت {host or 'موظف'} يستقبله ويفتحله الطريق" + (f" ويجهّز {table} المهيأة" if table else "")],
                "warn", table, "assist_entry", staff_id=host, assist_id=aid, need=p.get("need"))
            if getattr(day, "watches", None) and host:
                day.watches.notify(host, f"{need} عالباب: استقبله" + (f" ووصّله لـ {table}" if table else ""), "♿ استقبال", urgent=True)
            return
        a = assists.get(aid, {})
        if event == "host_at_door":
            took = (day.clock - a["at"]) if a.get("at") is not None else None
            await day.agent(f"{sid or a.get('staff') or 'الموظف'} وصل الباب ✓", [
                "📷 كاميرا الباب شافت الموظف عند المدخل" + (f" · بعد {took:.1f} د من الاكتشاف" if took is not None else "")], "ok", None, None)
        elif event == "guest_assisted":
            await day.agent(f"الزبون قعد مرتاح على {table or 'طاولته'} ✓", [
                f"♿ {sid or a.get('staff') or 'الموظف'} وصّله للطاولة المهيأة · الاستقبال تم"], "ok", table, None)
            assists.pop(aid, None)

    async def sync_unity_state(msg):
        """Unity's table list -> server. The cameras still decide: a table the cameras cover right now is left to
        them; the others follow the scene, so Unity, server, dashboard, lamps and Arduino show the same thing."""
        if not day.running:
            return {"changed": []}
        covers = getattr(day, "vision_covers", None)
        cur = {t["table_id"]: t for t in data.get_tables()}
        changed = []
        now_ = time.time()
        for u in msg.get("tables") or []:              # what the 3D scene really has: the cameras are checked against it
            tid_ = str(u.get("table") or "").upper()
            if tid_:
                day.scene[tid_] = (U_STATE.get(str(u.get("state") or "").lower()), int(u.get("guests") or 0), now_)
        for u in msg.get("tables") or []:
            tid = str(u.get("table") or "").upper()
            want = U_STATE.get(str(u.get("state") or "").lower())
            t = cur.get(tid)
            if not t or not want or (covers and covers(tid)) or tid in day.journey_tables():
                continue
            guests = int(u.get("guests") or 0)
            try:
                if want == "Occupied" and (t["state"] != "Occupied" or not t.get("guests")):
                    data.seat_guests(tid, max(1, guests), [], str(u.get("persona") or ""))
                    p = personas.get(str(u.get("persona") or "")) or {}
                    day.on_seated(tid, {**p, "guests": max(1, guests)}, "unity")
                elif want != "Occupied" and t.get("guests"):
                    data.guests_left(tid, by="unity_state")
                    day.on_left(tid)
                    if want != "Needs Cleaning":
                        data.set_table_state(tid, want, by="unity_state")
                elif want != "Occupied" and t["state"] != want:
                    data.set_table_state(tid, want, by="unity_state")
                else:
                    continue
                changed.append(tid)
            except Exception:
                continue
        if changed:
            safe_log("UNITY_STATE_SYNC", tables=changed, reason=msg.get("reason"))
            now_dirty = [t["table_id"] for t in data.get_tables() if t["table_id"] in changed and t["state"] == "Needs Cleaning"]
            if now_dirty and getattr(day, "shift", None):
                for tid in now_dirty:                  # guests just left in the 3D café: send a cleaner now
                    day.shift.urgent("table_dirty", tid)
        return {"changed": changed}

    router.sync_unity_state = sync_unity_state

    # ---------------- WebSockets ----------------
    @router.websocket("/ws/unity")
    async def ws_unity(ws: WebSocket):
        await ws.accept()
        # ONE 3D café drives the server's day (the team's PC or the first judge who opened /sim).
        # A second one is told it's busy and to watch the cameras on the dashboard; a silent (dead) one is replaced.
        stale = float(os.getenv("CAFE_UNITY_STALE_S", "30"))
        for old in list(hub.unity):
            if time.time() - hub.seen.get(old, 0) > stale:
                hub.unity.discard(old)
                try:
                    await old.close(code=4000)
                except Exception:
                    pass
        if hub.unity:
            await ws.send_text(json.dumps({"type": "busy", "role": "viewer",
                                           "text_ar": "المحاكاة شغالة عند حدا ثاني هلأ. تقدر تتفرج عليها مباشرة من لوحة التحكم (تبويب الكاميرات).",
                                           "text_en": "The 3D cafe is already running for someone else. Watch it live on the dashboard (Cameras tab).",
                                           "watch_url": "/#cams"}, ensure_ascii=False))
            await ws.close(code=4001)
            return
        hub.seen[ws] = time.time()
        hub.unity.add(ws)
        await ws.send_text(json.dumps({**hub.status(), "type": "welcome",
                                       "scenarios": list(scenarios), "tables": table_ids(),
                                       "day_running": day.running, "clock": day.status()["clock"]},
                                      ensure_ascii=False))
        await hub.to_dash(hub.status())
        safe_log("UNITY_CONNECTED", clients=len(hub.unity))
        if len(hub.unity) == 1:
            spawn(unity_joined())
        try:
            while True:
                raw = await ws.receive_text()
                hub.seen[ws] = time.time()
                try:
                    msg = json.loads(raw)
                except ValueError:
                    await ws.send_text(json.dumps({"type": "error", "error": "invalid JSON"}))
                    continue
                kind = msg.get("type")
                if kind == "ack":
                    cid = msg.get("command_id")
                    hub.pending.pop(cid, None)
                    if cid and cid == day.cmd_id and day.running and day.mode == "demo" and not day.turbo:
                        # Unity answered "start day" after the server had already fallen back to demo:
                        # hand today back to the 3D café so there is one café, not two
                        spawn(unity_joined())
                    await hub.to_dash({"type": "unity_ack", "command_id": cid, "status": msg.get("status", "started"),
                                       "ts": _now()})
                elif kind == "event":
                    try:
                        ev = SimEvent(**msg)
                    except Exception as e:
                        await ws.send_text(json.dumps({"type": "error", "error": str(e)[:300]}))
                        continue
                    if ev.command_id:
                        hub.pending.pop(ev.command_id, None)
                    try:
                        r = await handle_event(ev, "unity") or {}
                    except Exception as e:      # one bad event must never drop the whole Unity link
                        r = {"kind": "error", "title_ar": f"تعذّر تطبيق الحدث: {str(e)[:120]}"}
                    # quiet events (guest walking, door counts...) return only {"ok": True}: no "kind"/"title_ar".
                    # Reading r["kind"] there raised KeyError and closed the socket every few seconds.
                    await ws.send_text(json.dumps({"type": "event_result", "command_id": ev.command_id,
                                                   "event": ev.event, "ok": r.get("kind") != "error",
                                                   "title_ar": r.get("title_ar", "")}, ensure_ascii=False))
                elif kind == "unity_state":          # the 3D scene's own table picture (fills what cameras don't see)
                    if isinstance(msg.get("cars"), (int, float)):   # cars parked now, for the /llm page
                        hub.unity_extra = {"at": time.time(), "cars": int(msg["cars"])}
                    r = await sync_unity_state(msg)
                    if r.get("changed"):
                        await ws.send_text(json.dumps({"type": "unity_state_result", **r}, ensure_ascii=False))
                elif kind == "done":
                    await hub.to_dash({"type": "scenario_done", "command_id": msg.get("command_id"), "mode": "unity",
                                       "ts": _now()})
                elif kind == "ping":
                    await ws.send_text(json.dumps({"type": "pong", "ts": _now()}))
                elif kind == "day_request":          # Unity's own Start Day / pause / speed buttons
                    try:
                        r = await day_action(str(msg.get("action", "")), msg.get("speed"), bool(msg.get("use_agent")),
                                             "unity")
                        await ws.send_text(json.dumps({"type": "day_request_result", "ok": True,
                                                       "day": r.get("day")}, ensure_ascii=False))
                    except HTTPException as e:
                        await ws.send_text(json.dumps({"type": "day_request_result", "ok": False,
                                                       "error": str(e.detail)}, ensure_ascii=False))
                else:
                    await ws.send_text(json.dumps({"type": "error", "error": f"unknown type {kind!r}"}))
        except WebSocketDisconnect:
            pass
        finally:
            hub.unity.discard(ws)
            hub.seen.pop(ws, None)
            safe_log("UNITY_DISCONNECTED", clients=len(hub.unity))
            await hub.to_dash(hub.status())
            if not hub.unity and day.running and day.mode == "unity":     # keep the clock going without Unity
                day.switch_to_demo()
                await hub.to_dash({"type": "notice", "command_id": day.cmd_id, "kind": "warn", "ts": _now(),
                                   "text_ar": "انقطع Unity: الكافيه مفتوح والساعة ماشية، والزباين بيرجعوا لما يرجع Unity"
                                   if not day.invents() else "انقطع Unity أثناء اليوم: الخادم يكمل اليوم بزباين من عنده"})
                await day.push(force=True)

    @router.websocket("/ws/dashboard")
    async def ws_dashboard(ws: WebSocket):
        await ws.accept()
        hub.dash.add(ws)
        await ws.send_text(json.dumps(hub.status()))
        if bus is not None:
            bus.bind_loop()
            await bus.send_kpis()
        await ws.send_text(json.dumps(day.status(), ensure_ascii=False))
        await hub.to_dash(hub.status())
        try:
            while True:
                await ws.receive_text()        # keep-alive pings from the page; nothing else expected
        except WebSocketDisconnect:
            pass
        finally:
            hub.dash.discard(ws)

    router.day_action = day_action
    return router
