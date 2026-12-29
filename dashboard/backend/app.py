"""Smart Café OS dashboard API.

Run from the dashboard folder:
    uvicorn backend.app:app --port 8000
Then open http://127.0.0.1:8000
"""
from datetime import date, datetime, timedelta  # noqa: E402
import asyncio
import base64
import json
import os
import time
import secrets
import time
from pathlib import Path

from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import persist, menu_match
persist.restore()          # history (books, reports, stock, footfall...) back from the database BEFORE anything reads data/
persist.start()

from .adapters import NotSupported, PREP_STATUSES, TABLE_STATES, get_adapter
from .agent import EFFORT, MODEL, AgentError, OrderAgent
from .decisions import DecisionLog
from .events import EventBus
from .guest import demo_on, make_guest_router, qr_svg, require_session
from .loyalty import Loyalty
from .nfc import Sessions, TableTags, VIRTUAL_TABLE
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
procurement.load_open()
from .modifiers import Modifiers, PREFS as MOD_PREFS
modifiers = Modifiers(data, pantry)                      # size, milk, extras, "without ..." on the digital menu
if hasattr(data, "price_line"):
    data.price_line = modifiers.price_line
from . import pairings as _pairings_mod, sales_mix as _sales_mix
pairings = _pairings_mod.Pairings()                        # what goes with what: seed scenarios + every accepted order
_sales_mix.PAIRS = pairings


def _on_consume(items):
    pantry.consume(items)
    try:
        d = judges_router.day
        src = "sim" if d.running and d.mode == "demo" else "live"
        pairings.learn([i for i in items if not i.get("auto")], src, when=(f"{d.today} {int(d.clock // 60):02d}:{int(d.clock % 60):02d}" if d.running else ""))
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
    rows = _call(data.get_tables)
    # each table carries the state its lamp shows right now, so the floor map paints exactly what the lamp shows
    # (the lamp strip on the same page draws from this very answer too: one snapshot, so the two can never differ)
    lp = globals().get("lamps")
    if lp is not None:
        try:
            lp.tick()                 # bring every lamp up to this exact table picture first (sends only changes)
        except Exception:
            pass
    cur = (getattr(lp, "current", None) or lp.compute()) if lp else {}
    keys = ("state", "ar", "hex", "pattern", "why", "test")
    return [{**t, "lamp": {k: l.get(k) for k in keys}} if (l := cur.get(t.get("table_id"))) else t for t in rows]


@app.post("/api/tables/{table_id}/state")
def table_state(table_id: str, body: TableState):
    return _call(data.set_table_state, table_id, body.state)


@app.get("/api/approvals")
def approvals(status: str | None = None):
    judges_router.day.queue_seen = time.time()     # a person has the approval queue open (dashboard or cashier)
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
                     "offer_pct", "offer_price_jod", "offer_label_ar", "prep_min", "prep_max",
                     "main_ingredients_ar", "milk_options")


class QrItem(BaseModel):
    item_code: str
    qty: int = Field(ge=1, le=20)
    mods: list[str] = Field(default_factory=list, max_length=15)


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
    menu = _call(data.get_menu)
    items = [{k: m.get(k) for k in GUEST_MENU_FIELDS} for m in menu]
    return {"tables": _table_ids(), "order_tables": _table_ids() + [VIRTUAL_TABLE],
            "tap_tables": [sessions.seat() or VIRTUAL_TABLE], "prep_statuses": PREP_STATUSES, "items": items, "nfc_demo": demo_on(),
            "options": modifiers.menu_options(menu), "prefs": MOD_PREFS}


class Price(BaseModel):
    item_code: str
    mods: list[str] = Field(default_factory=list, max_length=15)


class ChatTurn(BaseModel):
    who: str = Field(default="me", max_length=5)
    text: str = Field(default="", max_length=400)


class MenuChat(BaseModel):
    message: str = Field(min_length=1, max_length=300)
    history: list[ChatTurn] = Field(default_factory=list, max_length=12)


@app.post("/api/qr/chat")
def qr_chat(body: MenuChat):
    """The guest's menu assistant: answers only from this café's menu, stock and options."""
    from . import menu_chat
    menu = _call(data.get_menu)
    try:
        blocked = stock_router.blocked()
    except Exception:
        blocked = set()
    total = max(1, sum(pairings.items.values()))
    popular = {c: 1000.0 * n / total for c, n in pairings.items.items()}
    hist = [{"من": "الزبون" if h.who == "me" else "المساعد", "النص": h.text[:300]} for h in body.history[-8:]]
    talk = menu_chat.small_talk(body.message)
    fact = cafe_info.answer(body.message)
    opts = modifiers.menu_options(menu)
    q, items = menu_chat.suggest(body.message, menu, opts, blocked, popular, price_line=modifiers.price_line,
                                 history=[h.text for h in body.history[-8:] if h.who == "me"])
    now = menu_chat.understand(body.message)       # this message alone, without what was said before
    menu_ask = any(now.values()) or bool(q.get("sold_out")) or bool(menu_match.find(body.message, menu)["items"])
    brief = [f"{m.get('name_ar') or m['name_en']} ({float(m.get('price_jod') or 0):.2f})" for m in menu
             if m.get("stock_qty", 0) >= 1 and m["item_code"] not in blocked and not str(m["item_code"]).startswith("water_")
             and menu_chat.allowed(m, q, opts)]

    def answer(raw, shown):
        """The cards follow the text: exactly the products the reply recommends."""
        text, codes = menu_chat.read_reply(raw, menu)
        if codes is not None:
            shown = menu_chat.cards_for(codes, q, menu, opts, blocked, modifiers.price_line)
        return text, shown
    if fact and not menu_ask:                      # a question about the café itself (hours, peak, wifi, booking...)
        reply = menu_chat.llm_info(body.message, fact, cafe_info.facts()) or fact["ar"]
        return {"reply": reply, "items": [], "understood": {"cafe_info": [fact["key"]]}}
    if talk and not menu_ask:                      # hello / thanks / who are you: talk, do not push items
        raw = menu_chat.llm_reply(body.message, [], q, cafe_info.facts(), hist, brief)
        reply, items = answer(raw, []) if raw else ("", [])
        return {"reply": reply or menu_chat.SMALL_AR[talk], "items": items, "understood": {"talk": [talk]}}
    raw = menu_chat.llm_reply(body.message, items, q, cafe_info.facts(), hist, brief)
    reply, shown = answer(raw, items) if raw else ("", items)
    items = shown if reply else items
    reply = reply or menu_chat.own_reply(q, items)
    return {"reply": reply, "items": items, "understood": {k: sorted(v) for k, v in q.items() if v}}


class SpokenText(BaseModel):
    texts: list[str] = Field(min_length=1, max_length=6)       # what the browser heard: its best guesses, best first


@app.post("/api/qr/find")
def qr_find(body: SpokenText):
    """The products a guest named out loud (audio menu). The first guess that names a product wins."""
    menu = _call(data.get_menu)
    found = [(t, menu_match.find(t[:300], menu)) for t in body.texts]
    text, best = next((f for f in found if f[1]["items"]), None) or next((f for f in found if f[1]["options"]), found[0])
    return {"text": text, **best}


@app.post("/api/qr/price")
def qr_price(body: Price):
    """Live price of one customised item (the phone shows it while the guest picks; the order re-prices it)."""
    m = next((x for x in _call(data.get_menu) if x["item_code"] == body.item_code), None)
    if not m:
        raise HTTPException(404, "صنف مش موجود")
    try:
        pl = modifiers.price_line(m, body.mods)
    except ValueError as e:
        raise HTTPException(409, str(e))
    return {k: pl[k] for k in ("unit_price", "mods", "mods_ar", "allergens", "prep_extra")}


MAX_PENDING_PER_SESSION = 3


def _empty_table_hold(table_id, away=False):
    """A copied tag link can be opened from anywhere, so ask the cameras: nobody at the table and no
    order of this visit already accepted there -> a person checks before the kitchen starts."""
    if os.getenv("NFC_PRESENCE_CHECK", "1") == "0":
        return []
    if table_id == VIRTUAL_TABLE:                # not in the café: only the "link used from outside" demo is held
        return [{"type": "empty_table", "message": "Order link used away from the table (possible fake order)"}] if away else []
    t = next(t for t in _call(data.get_tables) if t["table_id"] == table_id)
    confirmed = any(o["status"] == "approved" and o["order_id"] not in desk.closed_orders
                    for o in _call(data.get_orders, table_id, True))
    if t["guests"] > 0 or (t["state"] == "Occupied" and confirmed):
        return []
    return [{"type": "empty_table",
             "message": f"Cameras see no guest at {table_id}: check someone is there (possible fake order)"}]


def _announce_order(res, table_id):
    """A guest's own order (phone after the NFC tap, or the "try it yourself" trial) goes into the events log
    like every other order: "طلب جديد على T3" with its items, total and where it went."""
    loop = _loop_ref.get("loop")
    if not (loop and loop.is_running() and not loop.is_closed()):
        return
    o = res["order"]
    names = " + ".join(f"{i.get('qty', 1)}× {i.get('name_ar') or i.get('name_en') or i.get('item_code')}"
                       for i in o.get("items", []))
    sub = {"order": o, "status": res.get("status"), "triggers": res.get("triggers") or o.get("triggers") or [],
           "approval_id": res.get("approval_id")}
    asyncio.run_coroutine_threadsafe(
        judges_router.order_reaction(sub, table_id, None, "guest", [f"🛒 {names}"] if names else [], via="qr"), loop)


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
                [a for a in body.allergies if a], None, body.note.strip(), "qr", "", _empty_table_hold(table_id, s.get("away")))
    order_id = res["order"]["order_id"]
    s["order_ids"].append(order_id)
    judges_router.day.human_orders.add(order_id)     # a real person ordered: if it is held, only a human decides
    loyalty.track(order_id, s["card"])
    _announce_order(res, table_id)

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
def _today_report():
    """Today's report (or the last day's, while closed): the same orders the books count."""
    d = judges_router.day
    r = _call(build_report, data, getattr(d, "started_real", None) or None, (d.stats or {}).get("wait_min"))
    r["date"] = d.today.isoformat() if getattr(d, "today", None) else None
    return r


@app.get("/api/report/daily")
def report_daily():
    return _today_report()


@app.post("/api/report/daily/summary")
def report_summary(ai: bool = True):
    report = _today_report()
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
                                   on_table=judges_router.on_vision_table,
                                   protected=lambda: judges_router.day.journey_tables())
sessions.keep = lambda: judges_router.day.journey_tables()
sessions.seat = lambda: judges_router.day.journey_seat() if judges_router.day.running else None
sessions.simulated = lambda: judges_router.day.running
app.include_router(vision_router)
judges_router.day.vision_live = vision_router.hub.vision_live
from .spills import Spills  # noqa: E402
from .cafe_info import CafeInfo  # noqa: E402
from .ledger import Ledger  # noqa: E402
cafe_info = CafeInfo(judges_router.day.footfall)       # the café's facts for guests (data/cafe_info.xlsx)
ledger = Ledger(cafe_info.costs)                       # the agent's books: daily/weekly/monthly, money, staff


def _seed_books(weeks=4):
    """A fresh install (or Render's wiped disk) starts with empty books: fill a few past weeks from the fast
    simulation, clearly marked "محاكاة سريعة", so weekly/monthly reports have something to compare against."""
    if os.getenv("CAFE_LEDGER_SEED", "1") != "1" or any(d["source"] != "بدون نشاط" for d in ledger.days):
        return 0
    d = judges_router.day
    ff = d.footfall
    today = getattr(d, "today", None) or d.calendar.date
    past = {r["date"] for r in ff.rows if r["date"] < today.isoformat()}
    if len(past) < 7 * weeks - 3:
        ff.simulate_history(today, 7 * weeks)
    return ledger.fill_from_footfall(ff.rows)


try:
    _seed_books()
except Exception as _e:                               # never block startup on the books
    print("books seed skipped:", _e)


def _close_books(partial=False):
    d = judges_router.day
    row = ledger.close_day(d, data, pantry, procurement, watches, desk, partial=partial)
    if not partial:
        d.last_books = row
    if not partial:
        from .shift_agent import REPORTS_DIR
        tomorrow = d.today + timedelta(days=1)
        made = []
        if d.today.weekday() == 4:                     # Friday: the Jordan week (Saturday-Friday) is complete
            made.append(ledger.write_period_md("week", d.today, REPORTS_DIR))
        if tomorrow.month != d.today.month:
            made.append(ledger.write_period_md("month", d.today, REPORTS_DIR))
        for n in filter(None, made):
            if n not in shift.reports:
                shift.reports.insert(0, n)
    return row


def _close_books_and_save(partial=False):
    row = _close_books(partial)
    if not partial:                                # a closed day goes to the database at once, not in 30 s
        import threading
        threading.Thread(target=persist.save_now, daemon=True).start()
    return row


judges_router.day.close_books = _close_books_and_save


@app.get("/api/persist")
def persist_status():
    """Where the café's history is kept (database or only local files) and the last save."""
    return persist.view()


@app.on_event("shutdown")
def _persist_on_shutdown():
    persist.save_now()
judges_router.day.spills = Spills(judges_router.day)                 # spills: happen -> seen -> decided -> cleaned -> checked
judges_router.day.vision_table = lambda t: vision_router.hub.tables.last.get(t) if vision_router.hub.vision_live() else None      # cameras, not timers, say when a table is clean
_VISION_HOLD_S = float(os.getenv("CAFE_VISION_HOLD_S", "90"))
judges_router.day.vision_covers = lambda t: vision_router.hub.vision_live() and t in vision_router.hub.tables.best \
    and t in vision_router.hub.tables.last and time.time() - vision_router.hub.tables.last[t].get("ts", 0) <= _VISION_HOLD_S
# (Unity's own table list fills what the cameras don't see, or no longer see: a stopped camera stream hands the table back.)
# The 12 cameras are read in turn, so one table is seen every 20-40 s. With a 15 s window the table went back and forth
# between the camera and the scene every few seconds: guests "arrived" and "left" again, and the agent sent the
# same cleaning job over and over. A camera's verdict now holds until the next camera look (or 90 s).
vision_router.hub.tables.scene = lambda: judges_router.day.scene
vision_router.hub.yolo.paused = lambda: bool(judges_router.skip.get("running"))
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
if hasattr(data, "clock_min"):
    data.clock_min = lambda: round(_day.clock, 1) if _day.running else None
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

# ---------------- staff smartwatches: every instruction of the agent lands on the person's wrist ----------------
from .watch import Watches
_loop_ref = {}


def _unity_soon(msg):
    loop = _loop_ref.get("loop")
    if loop and loop.is_running() and not loop.is_closed():
        asyncio.run_coroutine_threadsafe(judges_router.hub.to_unity(msg), loop)


watches = Watches(lambda: judges_router.day if judges_router.day.running else None, lambda: shift, desk, _unity_soon)
judges_router.hub.taps.append(watches.tap)
shift.watches = watches
judges_router.day.watches = watches
if hasattr(data, "eta_hook"):
    def _eta(o):
        d = judges_router.day
        if not d.running:
            return None
        e = d.eta_for(o["order_id"])
        return e if e is not None else d.eta_preview(o["items"])
    data.eta_hook = _eta


@app.on_event("startup")
async def _watch_loop_ref():
    _loop_ref["loop"] = asyncio.get_running_loop()
    if os.getenv("CAFE_CLOSED_START", "1") == "1" and not judges_router.day.running:
        try:                                   # the server starts with the café closed: empty floor map, lamps off
            data.close_floor()
        except Exception as e:
            print("close_floor skipped:", e)
    if os.getenv("CAFE_ALWAYS_ON", "1") == "1":      # the café opens and closes every day by itself (like the game)
        asyncio.ensure_future(_always_on())


async def _always_on():
    """The café runs on its own, day after day, with or without Unity or a browser: open -> close -> next day.
    Unity joining just mirrors the live day (world_state)."""
    gap = float(os.getenv("CAFE_AUTOPILOT_GAP_S", "20"))
    closed_at = None
    await asyncio.sleep(float(os.getenv("CAFE_ALWAYS_ON_BOOT_S", "5")))
    while True:
        try:
            d = judges_router.day
            if d.running or judges_router.skip.get("running") or getattr(judges_router, "hold", False):
                closed_at = None                       # running, skipping days, or closed by hand: wait
            else:
                closed_at = closed_at or asyncio.get_running_loop().time()
                if asyncio.get_running_loop().time() - closed_at >= (0 if d.status_ == "idle" else gap):
                    await judges_router.ensure_open("always_on", force=True)
                    closed_at = None
        except Exception as e:
            print("always_on:", e)
        await asyncio.sleep(2)



@app.get("/api/watch")
def watch_all():
    """Every staff member's watch: open cards, unseen ones, how fast they answer."""
    roster = list(judges_router.day.host.staff) if getattr(judges_router.day, "host", None) else []
    return watches.summary(roster)


@app.get("/api/watch/{staff_id}")
def watch_one(staff_id: str):
    sid = staff_id.upper()
    st = (judges_router.day.host.staff or {}).get(sid) if getattr(judges_router.day, "host", None) else None
    return {"staff_id": sid, "staff": st, "cards": watches.view(sid, 20)}


@app.post("/api/watch/{staff_id}/{card_id}/{status}")
def watch_answer(staff_id: str, card_id: str, status: str):
    """The staff member taps the watch: acked (seen) or done."""
    try:
        return watches.answer(card_id, status, by="staff")
    except KeyError:
        raise HTTPException(404, "card not found")
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/watch")
def watch_page():
    return FileResponse(FRONTEND / "watch.html", headers=NO_CACHE)
stock_router = make_stock_router(pantry, procurement, data, lambda: shift)
app.include_router(stock_router)
_day.recommend_blocked = stock_router.blocked
pantry.listeners.append(lambda ev: shift.wake(ev.get("note", "stock")))

# ---------------- voice control (own intent parser) + chatbot (Gemini/Grok, conversation only) ----------------
app.include_router(make_voice_router(judges_router, vision_router.hub, shift, data))
ops_router = make_ops_router(judges_router, data, shift)
app.include_router(ops_router)   # live KPIs, reservations, waiting list, breaks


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

SIM_DIR = FRONTEND / "sim"          # the Unity WebGL build (index.html, Build/, TemplateData/)


@app.get("/sim")
def sim_root():
    if (SIM_DIR / "index.html").exists():
        return RedirectResponse("/sim/")
    return HTMLResponse("<html dir='rtl'><body style='font-family:sans-serif;background:#111;color:#eee;padding:40px'>"
                        "<h2>🎮 المحاكاة ثلاثية الأبعاد</h2><p>نسخة المتصفح لسا ما انرفعت على هذا الخادم.</p>"
                        "<p><a style='color:#8cf' href='/'>رجوع للوحة التحكم</a></p></body></html>")


if (SIM_DIR / "index.html").exists():
    app.mount("/sim", StaticFiles(directory=SIM_DIR, html=True), name="sim")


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


class SpillReq(BaseModel):
    table: str | None = None
    size: str | None = None
    spot: str | None = None


@app.post("/api/judges/spill")
async def judge_spill(body: SpillReq):
    """Judge button: a random spill at a table with guests (or the one picked). The agent handles the rest."""
    d = judges_router.day
    if not d.running:
        raise HTTPException(409, "ابدأ اليوم أول")
    import random as _r
    tables = [body.table.upper()] if body.table else (list(d.parties) or [t for t in d.tables()])
    s = await d.spills.happen(_r.choice(tables), size=body.size, spot=body.spot, by="judge")
    if not s:
        raise HTTPException(409, "في انسكاب شغال على هالطاولة")
    return {"ok": True, "spill": s}


@app.get("/api/reports/books")
def books_view():
    """The agent's books: days, weeks, months, finance, staff performance (also saved to data/reports.xlsx)."""
    return ledger.view()


@app.post("/api/reports/books/today")
def books_today():
    """Today so far, without waiting for closing time."""
    if judges_router.day.status_ not in ("running", "paused", "finished"):
        raise HTTPException(409, "ابدأ اليوم أول")
    return {"ok": True, "day": _close_books(partial=judges_router.day.status_ != "finished")}


class PeriodBody(BaseModel):
    kind: str = "month"


@app.post("/api/reports/books/period")
def books_period(body: PeriodBody):
    from .shift_agent import REPORTS_DIR
    kind = "week" if body.kind == "week" else "month"
    d = judges_router.day.today
    ref = d if any(x["date"][:7] == d.isoformat()[:7] for x in ledger.days) or kind == "week" else \
        date.fromisoformat(ledger.days[-1]["date"]) if ledger.days else d
    if kind == "week" and ledger.days and not any(x["date"] >= (d - timedelta(days=7)).isoformat() for x in ledger.days):
        ref = date.fromisoformat(ledger.days[-1]["date"])
    name = ledger.write_period_md(kind, ref, REPORTS_DIR)
    if not name:
        raise HTTPException(404, "ما في أيام مسجلة لهالفترة لسا")
    if name not in shift.reports:
        shift.reports.insert(0, name)
    return {"ok": True, "file": name, "url": f"/api/shift/reports/{name}"}


@app.post("/api/reports/books/fill")
def books_fill():
    """Use the fast-simulated history (door counter) to fill past days in the books, marked as such."""
    n = ledger.fill_from_footfall(judges_router.day.footfall.rows)
    return {"ok": True, "added": n}


@app.get("/api/reports/books.xlsx")
def books_xlsx():
    from .ledger import XLSX
    ledger.write_xlsx()
    return FileResponse(XLSX, filename="cafe_reports.xlsx",
                        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@app.get("/api/cafe/info")
def cafe_facts():
    cafe_info.load()
    return {"facts": cafe_info.facts(), "hours": cafe_info.hours}


@app.get("/api/spills")
def spills_view():
    return judges_router.day.spills.view()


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
seating.on_move.append(sessions.move)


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
from . import journey as _jmod  # noqa: E402
_jmod.journey_lamps.append(lamps)
shift.lamps = lamps
lamps.link_status = lambda: {
    "unity": bool(judges_router.hub.unity), "vision_live": vision_router.hub.vision_live(),
    "camera_tables": sorted(t for t in vision_router.hub.tables.best if judges_router.day.vision_covers(t)),
    "yolo": vision_router.hub.yolo.model_name, "yolo_error": vision_router.hub.yolo.error or None,
    "day": judges_router.day.status_, "mode": judges_router.day.mode}
if hasattr(data, "lamp_for"):
    data.lamp_for = lambda tid: lamps.current.get(tid)
from . import cafe_facts  # noqa: E402


def _facts_now(stock=True):
    """Live values of the whole café for the /llm page (the same numbers as the dashboard)."""
    return cafe_facts.read_facts(data, judges_router.day, ops_router.live_kpis, pantry if stock else None, getattr(judges_router.hub, "unity_extra", None))


try:                                       # LLM instruction -> the LED on the same Arduino board (A3, X,1 / X,0)
    from .llm_led import make_llm_led_router
    app.include_router(make_llm_led_router(
        get_det=lambda: vision_router.hub.last_det,
        send=lambda line: lamps.arduino.ser is not None and lamps.arduino.send(line),   # board missing: skip, never block
        get_facts=_facts_now, get_catalog=lambda: cafe_facts.catalog(data, pantry), get_events=lambda: list(judges_router.event_log)))
except ImportError:
    pass


def world_state():
    """THE café state (one source of truth). The server owns it; every screen reads it and Unity applies it.
    Who may change a table: cameras (YOLO) first, then the 3D scene's own report (unity_state) for tables
    no camera sees, then the server's own day (demo, no Unity). Guests, orders and lamps come from here."""
    d = judges_router.day
    st = d.status()
    orders = {}
    since = d.started_real if d.running else None
    for o in data.get_orders(None, False) if since else []:   # closed café: no open tabs on the floor
        if o.get("source") == "table_open" or (o.get("created_at") or "") < since:
            continue
        orders.setdefault(o["table_id"], []).append(o)
    covers = lambda t: bool(judges_router.day.vision_covers(t)) if hasattr(judges_router.day, "vision_covers") else False
    tables = []
    for t in data.get_tables():
        tid = t["table_id"]
        lamp = lamps.current.get(tid) or {}
        open_o = orders.get(tid, [])
        party = d.parties.get(tid) or {}
        tables.append({"table": tid, "state": {v: k for k, v in judges_router.U_STATE.items()}.get(t["state"], "free"),
                       "state_server": t["state"], "guests": int(t.get("guests") or 0), "seats": t.get("seats"),
                       "persona": (party.get("persona") or {}).get("id"),
                       "orders": [{"order_id": o["order_id"], "status": o["status"], "prep": o.get("prep_status"),
                                   "items": [i.get("item_code") for i in o.get("items", [])]} for o in open_o],
                       "lamp": lamp.get("state"), "lamp_hex": lamp.get("hex"),
                       "source": "camera" if covers(tid) else ("unity" if judges_router.hub.unity else "server")})
    return {"type": "world_state", "day": {k: st.get(k) for k in ("status", "clock", "date", "weekday_ar", "speed", "mode", "sim_min_per_s")},
            "open": d.running, "tables": tables, "ts": datetime.now().isoformat(timespec="seconds")}


_world_sig = {}


@app.get("/api/world")
def world_view():
    """The single picture every panel and the 3D café share."""
    return world_state()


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
            if n % 2 == 0 and judges_router.hub.unity:   # the whole café state: Unity applies it (no local day of its own)
                try:
                    w = world_state()
                    sig = json.dumps([w["open"], w["day"]["status"], [(x["table"], x["state"], x["guests"], x["lamp"],
                                      len(x["orders"])) for x in w["tables"]]])
                    if sig != _world_sig.get("s") or n % 10 == 0:
                        _world_sig["s"] = sig
                        await judges_router.hub.to_unity(w)
                except Exception as e:
                    print("world_state skipped:", e)
            if n % 5 == 0 and lamps.current:         # full picture every 5 s: Unity, dashboard and Arduino never drift
                await judges_router.hub.to_unity({"type": "table_lamps", "lamps": [
                    {k: l[k] for k in ("table", "state", "rgb", "hex", "pattern")} for l in lamps.current.values()]})
            if hasattr(data, "sweep_holds"):            # held orders: release when a guest sits, expire when the table empties
                try:
                    for what, a in data.sweep_holds():
                        decisions.record("shift_agent", "release_hold" if what == "released" else "expire_hold",
                                         f"{a['table_id']}: {a['note']}",
                                         [{"tool": "approval_sweep", "ok": True, "note": a["approval_id"]}],
                                         a["status"], "low", table_id=a["table_id"], order_id=a["order_id"])
                        await judges_router.hub.to_dash({"type": "approval_update", "what": what,
                                                         "approval_id": a["approval_id"], "table": a["table_id"]})
                except Exception as e:
                    print("hold sweep skipped:", e)
            try:
                if lamps.arduino.enabled:
                    await loop.run_in_executor(None, lamps.tick)     # serial writes stay off the event loop
                    for b in lamps.arduino.pop_buttons():             # START / STOP buttons on the Arduino
                        await _arduino_button(b)
                else:
                    lamps.tick()
            except Exception as e:
                print("lamps/arduino:", e)
            await asyncio.sleep(1)
    asyncio.ensure_future(run())


async def _arduino_button(b):
    """START opens today's day, STOP closes it and books it, so the LCD shows the day's report."""
    d = judges_router.day
    if b == "START" and not d.running:
        await judges_router.day_action("start", d.speed if d.speed in (1, 2, 5, 10, 20) else 2, d.use_agent, "arduino")
    elif b == "STOP" and d.running:
        judges_router.autopilot = False
        await judges_router.day_action("stop", origin="arduino")          # books the day too (judges.day_action)
    lamps.board_at = 0                       # tell the board at once


@app.get("/api/agent/overview")
def agent_overview():
    """The agent in one picture for the judges: what it watches, decides, controls, and what waits for approval."""
    from .agent_view import overview
    return overview(data, judges_router.day, shift, vision_router.hub, pantry, procurement, watches, lamps,
                    judges_router.hub, desk)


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


# ---------------- "generate a situation": a random real event, the agent decides, Gemini analyses ----------------
SIM_SCENES = [("drink_spill", True), ("lost_bag", True), ("call_waiter", True), ("bill_request", True),
              ("wheelchair_door", False), ("waitlist_group", False), ("customer_seated", True), ("supplier_delivery", False)]
SIM_TITLES = {"drink_spill": "انسكاب مشروب", "lost_bag": "حقيبة منسية", "call_waiter": "زبون ينادي النادل",
              "bill_request": "زبون يطلب الحساب", "wheelchair_door": "زبون على كرسي متحرك عند الباب",
              "waitlist_group": "مجموعة بدون طاولة فاضية", "customer_seated": "زبون يجلس ويطلب",
              "supplier_delivery": "وصول شحنة المورّد"}
ANALYSE_PROMPT = ("أنت وكيل ذكاء اصطناعي يدير وردية مقهى. حصل موقف جديد، وتحت الإجراءات التي نفّذها النظام فعلاً بعده "
                  "(من سجل القرارات الحقيقي). حلّل الموقف وقرارك بصراحة ولا تخترع إجراءات غير موجودة بالقائمة. "
                  'ارجع JSON فقط: {"situation_ar": "...", "risk": "low|medium|high", "priority_ar": "...", '
                  '"decision_ar": "...", "why_ar": "...", "needs_human_ar": "..."}. جمل قصيرة بالعربي.')


def _gemini_analyse(scene, actions):
    key = os.getenv("GEMINI_API_KEY")
    if not key:
        return None
    import urllib.request
    model = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
    text = json.dumps({"الموقف": scene, "الإجراءات_المنفذة": actions}, ensure_ascii=False)[:3500]
    body = {"systemInstruction": {"parts": [{"text": ANALYSE_PROMPT}]},
            "contents": [{"role": "user", "parts": [{"text": text}]}],
            "generationConfig": {"temperature": 0.3, "maxOutputTokens": 600, "responseMimeType": "application/json"}}
    req = urllib.request.Request(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                                 data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "x-goog-api-key": key})
    try:
        with urllib.request.urlopen(req, timeout=12) as r:
            out = json.loads(r.read().decode())
        t = "".join(p.get("text", "") for p in out["candidates"][0]["content"]["parts"])
        res = json.loads(t[t.find("{"): t.rfind("}") + 1])
        return {**{k: str(res.get(k, ""))[:300] for k in ("situation_ar", "priority_ar", "decision_ar", "why_ar", "needs_human_ar")},
                "risk": res.get("risk") if res.get("risk") in ("low", "medium", "high") else "medium", "model": model}
    except Exception as e:
        return {"error": str(e)[:160]}


@app.post("/api/agent/simulate")
async def agent_simulate():
    """Generate a NEW random situation (a real event through the normal event path, never a scripted result),
    let the agent react, then return what it really did (decision log) and Gemini's analysis of it."""
    import random
    d = judges_router.day
    if not d.running:
        raise HTTPException(409, "الكافيه مسكّر هلأ: استنى اليوم الجديد يبلّش")
    tables = [t["table_id"] for t in _call(data.get_tables)]
    busy = [t["table_id"] for t in _call(data.get_tables) if t["state"] == "Occupied" or t.get("guests")]
    sc, needs_table = random.choice(SIM_SCENES)
    table = random.choice(busy or tables) if needs_table else None
    start = datetime.now().isoformat(timespec="seconds")
    r = await judges_router.scenario(sc, table)
    title = SIM_TITLES.get(sc, sc)
    shift.wake(f"new situation: {sc}")
    await asyncio.sleep(5)                       # the agent's own cycle reacts (it runs every few seconds)
    acts = [{"title": x.get("title"), "tools": [t["tool"] for t in x.get("tools", [])], "result": x.get("result"),
             "source": x.get("source")}
            for x in list(decisions.items) if (x.get("ts") or "") >= start and x.get("kind") != "situation_analysis"][-8:]
    scene = {"event": sc, "title_ar": title, "table": table, "clock": d.status().get("clock")}
    analysis = await asyncio.to_thread(_gemini_analyse, scene, acts) if acts else None
    decisions.record("shift_agent", "situation_analysis", f"New situation {sc}{(' · ' + table) if table else ''}: analysed",
                     [{"tool": "gemini.generateContent", "ok": bool(analysis and not analysis.get("error")),
                       "note": (analysis or {}).get("model") or (analysis or {}).get("error") or "no key"}],
                     (analysis or {}).get("decision_ar") or "", (analysis or {}).get("risk") or "low", table)
    return {"ok": True, "scene": scene, "mode": r.get("mode") if isinstance(r, dict) else None,
            "actions": acts, "analysis": analysis}