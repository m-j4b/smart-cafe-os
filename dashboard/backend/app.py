"""Smart Café OS dashboard API.

Run from the dashboard folder:
    uvicorn backend.app:app --port 8000
Then open http://127.0.0.1:8000
"""
import asyncio
import base64
import os
import secrets
from pathlib import Path

from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .adapters import NotSupported, PREP_STATUSES, TABLE_STATES, get_adapter
from .agent import EFFORT, MODEL, AgentError, OrderAgent
from .decisions import DecisionLog
from .events import EventBus
from .guest import demo_on, make_guest_router, qr_svg, require_session
from .loyalty import Loyalty
from .nfc import Sessions, TableTags
from .inventory import LostFound, Procurement, inventory_view, make_inventory_router
from .judges import make_judges_router
from .kpis import build_kpis
from .live_vision import make_vision_router
from .shift_agent import ShiftAgent, make_shift_router
from .voice import make_voice_router
from .live_ops import make_ops_router
from .pantry import Pantry
from .stock_api import make_stock_router
from .service import StaffDesk, make_service_router
from .push import Push
from .report import build_report, summarize

FRONTEND = Path(__file__).resolve().parents[1] / "frontend"

app = FastAPI(title="Smart Café OS Dashboard", version="0.4.0")
data = get_adapter()
agent = OrderAgent(data)
push = Push()
bus = EventBus(kpi_provider=lambda: build_kpis(data))   # live events on /ws/dashboard (specs.txt §3)
decisions = DecisionLog(Path(__file__).resolve().parents[1] / "data" / "decision_log.jsonl")
procurement = Procurement(data, decisions)               # purchase-order drafts -> manager -> supplier
pantry = Pantry(data)                                    # real stock: ingredients, recipes, suppliers (cafe_inventory.xlsx)
procurement.pantry = pantry
from . import pairings as _pairings_mod, sales_mix as _sales_mix
pairings = _pairings_mod.Pairings()                        # what goes with what: seed scenarios + every accepted order
_sales_mix.PAIRS = pairings


def _on_consume(items):
    pantry.consume(items)
    try:
        d = judges_router.day
        src = "sim" if d.running and d.mode == "demo" else "live"
        pairings.learn(items, src, when=(f"{d.today} {int(d.clock // 60):02d}:{int(d.clock % 60):02d}" if d.running else ""))
    except Exception:
        pass


if hasattr(data, "on_consume"):
    data.on_consume = _on_consume
lost = LostFound(data)                                   # forgotten-items log
DATA_DIR = Path(__file__).resolve().parents[1] / "data"
tags = TableTags(DATA_DIR / "nfc_secret.txt")            # what each table's NFC tag opens
sessions = Sessions()                                    # one per tap; needed to order or call staff
loyalty = Loyalty(DATA_DIR / "loyalty.json")
buzzes: dict[str, int] = {}                              # order_id -> times the cashier buzzed the pager
decisions.push = lambda msg: bus._threadsafe(lambda: asyncio.ensure_future(bus.send(msg)))
lost.push = lambda msg: bus._threadsafe(lambda: asyncio.ensure_future(bus.send(msg)))


def _on_audit(entry):
    """Every adapter log entry: live dashboard events, rules decisions, lost & found, low-stock drafts.
    Runs inside the adapter's lock: nothing here may call back into the adapter synchronously."""
    sessions.on_audit(entry)
    bus.on_audit(entry)
    lost.on_audit(entry)
    decisions.on_audit(entry)
    if entry.get("event") == "INVENTORY_LOW":
        bus._threadsafe(_schedule_auto_draft)


_draft_timer = {"h": None}


def _schedule_auto_draft():
    """An item just went low: the agent drafts a purchase order a moment later (one draft per burst)."""
    if _draft_timer["h"]:
        _draft_timer["h"].cancel()
    _draft_timer["h"] = asyncio.get_running_loop().call_later(2.0, _auto_draft)


def _auto_draft():
    _draft_timer["h"] = None
    if procurement.pantry:
        return                      # the agent plans ingredient orders itself (pantry.plan)
    try:
        procurement.draft(by="agent", note="auto: items went low")
    except Exception:
        pass


if hasattr(data, "listener"):
    data.listener = _on_audit
desk = StaffDesk(data)                                   # call waiter / bill / staff alert cards


def _on_alert_done(alert):
    if alert["kind"] == "bill_requested" and alert["table_id"]:
        sessions.end_table(alert["table_id"])            # paid: the next order needs a new tap
    loyalty.on_alert_done(alert)


desk.done_listeners.append(_on_alert_done)


@app.on_event("startup")
async def _bind_bus():
    bus.bind_loop()
    procurement.loop = asyncio.get_running_loop()
    _auto_draft()                       # opening check: the real stock already has low items


def _call(fn, *args):
    """Maps adapter errors to HTTP codes so the UI gets clean messages."""
    try:
        return fn(*args)
    except NotSupported as e:
        raise HTTPException(501, str(e))
    except KeyError as e:
        raise HTTPException(404, f"Not found: {e}")
    except ValueError as e:
        raise HTTPException(409, str(e))


class Decision(BaseModel):
    note: str = ""


class TableState(BaseModel):
    state: str


class AgentOrder(BaseModel):
    text: str


def _has_credentials():
    if os.getenv("ANTHROPIC_API_KEY") or os.getenv("ANTHROPIC_AUTH_TOKEN"):
        return True
    return (Path.home() / ".config" / "anthropic").exists()   # `ant auth login` profile


@app.get("/api/agent/status")
def agent_status():
    return {"model": MODEL, "effort": EFFORT, "credentials": _has_credentials()}


@app.post("/api/agent/order")
def agent_order(body: AgentOrder):
    """Cashier free-text order -> Claude agent -> order (auto-approved or queued for a human)."""
    try:
        res = agent.run(body.text[:2000])
        decisions.from_claude(res, body.text[:2000], origin="cashier")
        return res
    except AgentError as e:
        raise HTTPException(e.status, str(e))
    except NotSupported as e:
        raise HTTPException(501, str(e))


@app.get("/api/health")
def health():
    return {"ok": True, "source": data.name, "table_states": TABLE_STATES, "prep_statuses": PREP_STATUSES}


@app.get("/api/menu")
def menu():
    return _call(data.get_menu)


@app.get("/api/menu/schema")
def menu_schema():
    return _call(data.get_menu_schema)


@app.get("/api/tables")
def tables():
    return _call(data.get_tables)


@app.post("/api/tables/{table_id}/state")
def table_state(table_id: str, body: TableState):
    return _call(data.set_table_state, table_id, body.state)


@app.get("/api/approvals")
def approvals(status: str | None = None):
    return _call(data.get_approvals, status)


@app.post("/api/approvals/{approval_id}/approve")
def approve(approval_id: str, body: Decision = Decision()):
    return _call(data.decide, approval_id, "approve", body.note)


@app.post("/api/approvals/{approval_id}/reject")
def reject(approval_id: str, body: Decision = Decision()):
    return _call(data.decide, approval_id, "reject", body.note)


class EditItem(BaseModel):
    item_code: str
    qty: int = Field(ge=0, le=50)


class ApprovalEdit(BaseModel):
    items: list[EditItem] = Field(min_length=1, max_length=40)
    discount_pct: float | None = Field(default=None, ge=0, lt=1)
    note: str = Field(default="", max_length=200)


@app.post("/api/approvals/{approval_id}/edit")
def edit_approval(approval_id: str, body: ApprovalEdit):
    """Manager changes a pending order (qty 0 removes a line). It stays pending; triggers are re-checked."""
    return _call(data.edit_approval, approval_id, [i.model_dump() for i in body.items], body.discount_pct, body.note)


@app.get("/api/vision/latest")
def vision():
    return _call(data.get_vision)


_frame = {"jpg": None, "ts": None}     # last annotated camera image (kept in memory only)


@app.post("/api/vision/ingest")
def vision_ingest(request: Request, payload: dict = Body(...)):
    """The bridge (vision_bridge/bridge.py) POSTs detections here, tagged with table_id.
    When VISION_TOKEN is set on the server, the request must carry the same value in X-Vision-Token."""
    expected = os.getenv("VISION_TOKEN", "")
    if expected and not secrets.compare_digest(request.headers.get("X-Vision-Token", ""), expected):
        raise HTTPException(401, "Wrong or missing X-Vision-Token")
    image = payload.pop("image_jpg_b64", None)
    if image:
        try:
            raw = base64.b64decode(image, validate=True)
        except ValueError:
            raise HTTPException(400, "image_jpg_b64 is not valid base64")
        if len(raw) > 2_000_000 or not raw.startswith(b"\xff\xd8"):
            raise HTTPException(400, "image must be a JPEG under 2 MB")
        _frame.update(jpg=raw, ts=payload.get("timestamp"))
        payload["has_image"] = True
    return _call(data.ingest_vision, payload)


@app.get("/api/vision/frame.jpg")
def vision_frame():
    if not _frame["jpg"]:
        raise HTTPException(404, "No camera image yet")
    return Response(_frame["jpg"], media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@app.get("/api/audit")
def audit():
    return _call(data.get_audit)


@app.get("/api/kpis")
@app.get("/kpis")
def kpis():
    """KPI strip: entrants, orders, average wait, alerts, milk (L), conversion. Also pushed live as {"type":"kpis"}."""
    return _call(build_kpis, data)


# ---------------- NFC table ordering + cashier pickup ----------------
GUEST_MENU_FIELDS = ("item_code", "name_en", "name_ar", "category_en", "category_ar", "size", "temp",
                     "price_jod", "allergens", "dietary_tags", "caffeine", "age_group", "stock_status",
                     "offer_pct", "offer_price_jod", "offer_label_ar")


class QrItem(BaseModel):
    item_code: str
    qty: int = Field(ge=1, le=20)


class QrOrder(BaseModel):
    table_id: str | None = None          # optional: the session already knows the table
    items: list[QrItem] = Field(min_length=1, max_length=30)
    allergies: list[str] = Field(default_factory=list, max_length=15)
    note: str = Field(default="", max_length=200)


class PrepStatus(BaseModel):
    status: str


def _table_ids():
    return [t["table_id"] for t in _call(data.get_tables)]


@app.get("/api/qr/menu")
def qr_menu():
    """Guest-safe menu (no cost or margin) plus the valid table ids."""
    items = [{k: m.get(k) for k in GUEST_MENU_FIELDS} for m in _call(data.get_menu)]
    return {"tables": _table_ids(), "prep_statuses": PREP_STATUSES, "items": items, "nfc_demo": demo_on()}


MAX_PENDING_PER_SESSION = 3


def _empty_table_hold(table_id):
    """A copied tag link can be opened from anywhere, so ask the cameras: nobody at the table and no
    order of this visit already accepted there -> a person checks before the kitchen starts."""
    if os.getenv("NFC_PRESENCE_CHECK", "1") == "0":
        return []
    t = next(t for t in _call(data.get_tables) if t["table_id"] == table_id)
    confirmed = any(o["status"] == "approved" and o["order_id"] not in desk.closed_orders
                    for o in _call(data.get_orders, table_id, True))
    if t["guests"] > 0 or (t["state"] == "Occupied" and confirmed):
        return []
    return [{"type": "empty_table",
             "message": f"Cameras see no guest at {table_id}: check someone is there (possible fake order)"}]


@app.post("/api/qr/orders")
def qr_order(body: QrOrder, request: Request):
    """A guest orders after tapping the table tag. Same rules as every order; returns a tracking token."""
    s = require_session(sessions, request, body.table_id)
    table_id = s["table_id"]
    pending = [o for o in _call(data.get_orders, table_id)
               if o["status"] == "pending" and o["order_id"] in s["order_ids"]]
    if len(pending) >= MAX_PENDING_PER_SESSION:
        raise HTTPException(429, "عندك طلبات بانتظار التأكيد. استنى الكاشير يأكدها أول.")
    res = _call(data.create_order, table_id, [i.model_dump() for i in body.items], 0.0,
                [a for a in body.allergies if a], None, body.note.strip(), "qr", "", _empty_table_hold(table_id))
    order_id = res["order"]["order_id"]
    s["order_ids"].append(order_id)
    loyalty.track(order_id, s["card"])
    return {"order": res["order"], "token": res["token"], "status": res["status"]}

@app.get("/api/qr/orders/{order_id}")
def qr_order_status(order_id: str, token: str = ""):
    """What the guest's phone polls. Needs the token returned when the order was placed."""
    return {**_call(data.get_order_public, order_id, token), "buzz": buzzes.get(order_id, 0)}


@app.post("/api/orders/{order_id}/buzz")
def order_buzz(order_id: str):
    """Cashier rings the guest's virtual pager again."""
    order = next((o for o in _call(data.get_orders) if o["order_id"] == order_id), None)
    if not order:
        raise HTTPException(404, f"Not found: {order_id}")
    if order["status"] != "approved":
        raise HTTPException(409, f"{order_id} is not approved yet")
    buzzes[order_id] = buzzes.get(order_id, 0) + 1
    sent = push.notify(order_id, "البيجر بينادي 📳", f"طلب رقم #{order['pickup_no']}: الكاشير بناديك.", "/order")
    return {"ok": True, "buzz": buzzes[order_id], "push_sent": sent}


@app.get("/api/orders")
def orders(table: str | None = None, include_done: bool = False):
    return _call(data.get_orders, table.upper() if table else None, include_done)


PUSH_TEXT = {
    "almost_ready": ("طلبك قرب يجهز ☕", "طلب رقم #{no}: تقدر تتوجه للكاشير هلأ."),
    "ready": ("طلبك جاهز! ✅", "طلب رقم #{no}: تفضّل استلمه من عند الكاشير."),
}


@app.post("/api/orders/{order_id}/prep")
def order_prep(order_id: str, body: PrepStatus):
    order = _call(data.set_prep_status, order_id, body.status)
    if body.status in PUSH_TEXT:
        title, text = PUSH_TEXT[body.status]
        order["push_sent"] = push.notify(order_id, title, text.format(no=order["pickup_no"]),
                                         "/order")
    elif body.status == "picked_up":
        push.forget(order_id)
    return order


# ---------------- push notifications ----------------
class PushSub(BaseModel):
    order_id: str
    token: str
    subscription: dict


@app.get("/api/push/key")
def push_key():
    return {"enabled": push.enabled, "public_key": push.public_key}


@app.post("/api/push/subscribe")
def push_subscribe(body: PushSub, request: Request):
    _call(data.get_order_public, body.order_id, body.token)      # only the guest who placed it
    try:
        return push.subscribe(body.order_id, body.subscription, str(request.base_url))
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/sw.js")
def service_worker():
    # Served from the root so it may control /order.
    return FileResponse(FRONTEND / "sw.js", media_type="text/javascript",
                        headers={"Service-Worker-Allowed": "/", "Cache-Control": "no-cache"})


# ---------------- ready-orders board (TV by the counter) ----------------
@app.get("/api/board")
def board():
    """Pickup numbers only: no items, names or tables, so it is safe on a public screen."""
    out = {"preparing": [], "almost_ready": [], "ready": []}
    for o in _call(data.get_orders):
        if o["status"] != "approved":
            continue
        key = "preparing" if o["prep_status"] in ("new", "preparing") else o["prep_status"]
        if key in out:
            out[key].append({"no": o["pickup_no"], "since": o["prep_updated_at"]})
    for v in out.values():
        v.sort(key=lambda x: x["no"])
    return out


# ---------------- end-of-day report ----------------
@app.get("/api/report/daily")
def report_daily():
    return _call(build_report, data)


@app.post("/api/report/daily/summary")
def report_summary(ai: bool = True):
    report = _call(build_report, data)
    return {"report": report, "summary": summarize(report, use_ai=ai and _has_credentials())}


STAFF_PAGES = {"cashier": "/cashier", "board": "/board", "report": "/report", "dashboard": "/", "judges": "/judges"}


@app.get("/api/qr/page/{name}.svg")
def page_qr(name: str, request: Request):
    """QR for a staff page (cashier, board, report, dashboard), e.g. to open it on a tablet."""
    if name not in STAFF_PAGES:
        raise HTTPException(404, f"Unknown page {name}")
    return qr_svg(str(request.base_url).rstrip("/") + STAFF_PAGES[name])


@app.middleware("http")
async def no_stale_pages(request: Request, call_next):
    """Phones keep old JS for days otherwise; make them re-check after every deploy."""
    response = await call_next(request)
    if not request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-cache"
    return response


# ---------------- Judges Control Panel + Unity simulation (see unity_contract.md) ----------------
app.include_router(make_service_router(desk, guard=lambda req, table: require_session(sessions, req, table)))
app.include_router(make_guest_router(data, tags, sessions, desk, loyalty))
judges_router = make_judges_router(data, agent, _has_credentials, bus, desk, procurement, decisions)
app.include_router(judges_router)
vision_router = make_vision_router(unity_fallback=judges_router.hub.to_unity, data=data,   # /ws/vision (Unity) + /ws/vision/view
                                   on_table=judges_router.on_vision_table)
app.include_router(vision_router)
judges_router.day.vision_live = vision_router.hub.vision_live      # cameras, not timers, say when a table is clean
judges_router.day.vision_covers = lambda t: vision_router.hub.vision_live() and t in vision_router.hub.tables.best \
    and t in vision_router.hub.tables.last          # Unity's own table list only fills what the cameras don't see
# per-staff counters come from the cameras: the system says what happened, YOLO (uniform classes) says who did it
judges_router.day.host.vision = vision_router.hub.staff
vision_router.hub.staff.on_credit = lambda sid, kind, table, n: judges_router.day.host.vision_credit(sid, kind, table, n)
vision_router.hub.staff.head = lambda sid: judges_router.day.host.head(sid)

# ---------------- shift-manager agent: goal -> own plan -> tools -> manager approval (shift_agent.py) ----------------
_day = judges_router.day
pantry.clock = lambda: ((_day.today, int(_day.clock)) if _day.status_ in ("running", "paused")
                        else (_day.today, pantry._real_minute() if _day.status_ == "idle" else 23 * 60))
pantry.forecast_fn = lambda d: _day.expected_guests(d)
pantry.decisions = decisions
if pantry.fresh:
    pantry.reset()                  # first start: opening stock dated on the café's calendar
_day.pantry = pantry
if hasattr(data, "clock_label"):
    data.clock_label = lambda: _day.status()["clock"] if _day.running else __import__("datetime").datetime.now().strftime("%H:%M")
shift = ShiftAgent(data, desk, procurement, decisions,
                   lambda: inventory_view(data, procurement, judges_router.day.sales_window))
shift.pantry = pantry
shift.day, shift.to_dash, shift.to_unity = judges_router.day, judges_router.hub.to_dash, judges_router.hub.to_unity
shift.react = judges_router.react
shift.vision_summary = vision_router.hub.tables.summary
judges_router.shift = shift
judges_router.day.shift = shift
desk.listeners.append(shift.on_alert)
app.include_router(make_shift_router(shift))
stock_router = make_stock_router(pantry, procurement, data, lambda: shift)
app.include_router(stock_router)
_day.recommend_blocked = stock_router.blocked
pantry.listeners.append(lambda ev: shift.wake(ev.get("note", "stock")))

# ---------------- voice control (own intent parser) + chatbot (Gemini/Grok, conversation only) ----------------
app.include_router(make_voice_router(judges_router, vision_router.hub, shift, data))
app.include_router(make_ops_router(judges_router, data, shift))   # live KPIs, reservations, waiting list, breaks


@app.on_event("startup")
async def _start_shift_agent():
    shift.start()
app.include_router(make_inventory_router(data, procurement, lost, decisions, window=judges_router.day.sales_window))


NO_CACHE = {"Cache-Control": "no-cache, no-store, must-revalidate"}


@app.get("/judges")
def judges_page():
    """One dashboard for everybody: the judges open the same page on the control screen."""
    return RedirectResponse("/#judge")


@app.get("/judges/classic")
def judges_classic():
    return FileResponse(FRONTEND / "judges.html", headers=NO_CACHE)


app.mount("/static", StaticFiles(directory=FRONTEND), name="static")


@app.get("/")
def index(table: str | None = None):
    if table:   # an old per-table QR: the order page now asks for an NFC tap
        return RedirectResponse("/order")
    return FileResponse(FRONTEND / "index.html", headers=NO_CACHE)


@app.get("/order")
def order_page():
    return FileResponse(FRONTEND / "order.html")


@app.get("/card/{card_id}")
def card_page(card_id: str):
    return FileResponse(FRONTEND / "card.html")


@app.get("/cashier")
def cashier_page():
    return FileResponse(FRONTEND / "cashier.html")


@app.get("/board")
def board_page():
    return FileResponse(FRONTEND / "board.html")


@app.get("/report")
def report_page():
    return FileResponse(FRONTEND / "report.html")


# ---------------- judge buttons: realistic problems for the agent to handle ----------------
class WrongOrder(BaseModel):
    table: str | None = None


@app.post("/api/judges/wrong_order")
def judge_wrong_order(body: WrongOrder):
    """The guest got the wrong drink: the agent must remake it first and decide a fair compensation."""
    d = judges_router.day
    if not d.running:
        raise HTTPException(409, "ابدأ اليوم أول")
    orders = [o for o in _call(data.get_orders) if o["status"] == "approved" and o["table_id"] in d.parties
              and (not body.table or o["table_id"] == body.table.upper())]
    if not orders:
        raise HTTPException(404, "ما في طاولة عليها طلب واصل")
    o = orders[-1]
    d.orders.setdefault(o["order_id"], {"seen": d.clock})
    import random as _r
    from . import behavior as _b
    d._open_incident(o, _r.choice([(k, a) for k, a, _w in _b.MISTAKES]), d.clock)
    inc = list(d.incidents.values())[-1]
    return {"ok": True, "incident": inc["id"], "table": inc["table"], "kind_ar": inc["kind_ar"]}


@app.post("/api/judges/bakery_extra")
def judge_bakery_extra():
    """The bakery sent too much this morning (or it was a quiet day): items that expire tonight are left over."""
    lines = [{"item_code": c, "qty": q} for c, q in (("croissant_zaatar", 10), ("croissant_cheese", 8))
             if c in pantry.ing]
    changes = pantry.receive(lines, "المخبز (زيادة)", by="judge")
    return {"ok": True, "added": [f"{c['name_ar']}: {c['new']}" for c in changes]}



@app.get("/api/pairings")
def pairings_summary(item: str | None = None):
    """What guests order together: learned counts (seed scenarios + every accepted order)."""
    menu = _call(data.get_menu)
    if item:
        return {"item_code": item, "top": pairings.top(item, 6, {m["item_code"]: m.get("name_ar") for m in menu})}
    return pairings.summary(menu)


@app.get("/api/pairings/export.xlsx")
def pairings_export():
    import tempfile
    from datetime import datetime
    out = Path(tempfile.gettempdir()) / f"order_scenarios_{datetime.now():%Y%m%d_%H%M%S}.xlsx"
    pairings.save()
    _pairings_mod.export_live_xlsx(pairings, _call(data.get_menu), DATA_DIR / "order_scenarios.xlsx", out)
    return FileResponse(out, filename="order_scenarios_live.xlsx",
                        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


# ---------------- "try it yourself": a guided guest journey through the real pipeline ----------------
from .journey import make_journey_router  # noqa: E402


def _journey_recommend(codes, allergies):
    _, minute = pantry.clock()
    return _sales_mix.recommend(_call(data.get_menu), codes, minute // 60, blocked=stock_router.blocked(),
                                allergies=allergies, available=lambda c: pantry.portions(c) or 0,
                                fresh=pantry.fresh_surplus())


journey_router = make_journey_router(data, judges_router, pantry, _journey_recommend)
app.include_router(journey_router)


# ---------------- seating: the agent's waiter talks to a lone guest at a big table ----------------
from .seating import SeatingDesk  # noqa: E402

seating = SeatingDesk(judges_router.day, data, judges_router.hub.to_unity, judges_router.day.react)
shift.seating = seating
journey_router.attach_seating(seating)


class SeatAnswer(BaseModel):
    key: str


@app.get("/api/seating")
def seating_view():
    return seating.view()


@app.post("/api/seating/{cid}/answer")
async def seating_answer(cid: str, body: SeatAnswer):
    try:
        c = await seating.answer(cid.upper(), body.key)
    except KeyError:
        raise HTTPException(404, "المحادثة خلصت أو مش موجودة")
    except ValueError:
        raise HTTPException(400, "جواب مش من الخيارات")
    shift.wake("guest answered")
    return c


# ---------------- table lamps: one lamp per table mirrors its status (Unity + Arduino + dashboard) ----------------
from .lamps import Lamps, STATES as LAMP_STATES  # noqa: E402

lamps = Lamps(data, desk, judges_router.day)
shift.lamps = lamps
lamps.link_status = lambda: {
    "unity": bool(judges_router.hub.unity), "vision_live": vision_router.hub.vision_live(),
    "camera_tables": sorted(t for t in vision_router.hub.tables.best if judges_router.day.vision_covers(t)),
    "yolo": vision_router.hub.yolo.model_name, "yolo_error": vision_router.hub.yolo.error or None,
    "day": judges_router.day.status_, "mode": judges_router.day.mode}
if hasattr(data, "lamp_for"):
    data.lamp_for = lambda tid: lamps.current.get(tid)


@app.on_event("startup")
async def _lamp_loop():
    loop = asyncio.get_running_loop()
    # any thread (HTTP worker, agent, serial executor) may change a lamp: hand the send to the event loop
    def _send(msg):
        if not loop.is_closed() and loop.is_running():
            asyncio.run_coroutine_threadsafe(judges_router.hub.to_unity(msg), loop)
    lamps.to_unity = _send

    async def run():
        n = 0
        while True:
            n += 1
            if n % 5 == 0 and lamps.current:         # full picture every 5 s: Unity, dashboard and Arduino never drift
                await judges_router.hub.to_unity({"type": "table_lamps", "lamps": [
                    {k: l[k] for k in ("table", "state", "rgb", "hex", "pattern")} for l in lamps.current.values()]})
            try:
                if lamps.arduino.enabled:
                    await loop.run_in_executor(None, lamps.tick)     # serial writes stay off the event loop
                else:
                    lamps.tick()
            except Exception:
                pass
            await asyncio.sleep(1)
    asyncio.ensure_future(run())


@app.get("/api/lamps")
def lamps_view():
    return lamps.view()


class LampTest(BaseModel):
    table: str | None = None
    state: str = "call"
    seconds: int = 8


@app.post("/api/lamps/test")
def lamps_test(body: LampTest):
    """Judges / installer: light one table (or all) in a status for a few seconds, to check the wiring."""
    if body.state not in LAMP_STATES:
        raise HTTPException(400, "unknown state")
    lamps.test(body.table.upper() if body.table else None, body.state, max(1, min(60, body.seconds)))
    return lamps.view()


@app.post("/api/lamps/resend")
def lamps_resend():
    """Arduino reconnected or Unity restarted: send every lamp again."""
    lamps.resend_all()
    return lamps.view()
