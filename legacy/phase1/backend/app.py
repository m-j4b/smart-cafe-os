"""Smart Café OS dashboard API.

Run from the dashboard folder:
    uvicorn backend.app:app --port 8000
Then open http://127.0.0.1:8000
"""
import io
import os
from pathlib import Path

from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .adapters import NotSupported, PREP_STATUSES, TABLE_STATES, get_adapter
from .agent import EFFORT, MODEL, AgentError, OrderAgent

FRONTEND = Path(__file__).resolve().parents[1] / "frontend"

app = FastAPI(title="Smart Café OS Dashboard", version="0.2.0")
data = get_adapter()
agent = OrderAgent(data)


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
        return agent.run(body.text[:2000])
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


@app.get("/api/vision/latest")
def vision():
    return _call(data.get_vision)


@app.post("/api/vision/ingest")
def vision_ingest(payload: dict = Body(...)):
    """The Blender/YOLO pipeline POSTs its detection JSON here."""
    return _call(data.ingest_vision, payload)


@app.get("/api/audit")
def audit():
    return _call(data.get_audit)


# ---------------- QR table ordering + cashier pickup ----------------
GUEST_MENU_FIELDS = ("item_code", "name_en", "name_ar", "category_en", "category_ar", "size", "temp",
                     "price_jod", "allergens", "dietary_tags", "caffeine", "age_group", "stock_status")


class QrItem(BaseModel):
    item_code: str
    qty: int = Field(ge=1, le=20)


class QrOrder(BaseModel):
    table_id: str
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
    return {"tables": _table_ids(), "prep_statuses": PREP_STATUSES, "items": items}


@app.post("/api/qr/orders")
def qr_order(body: QrOrder):
    """A guest orders from the table QR. Same rules as every order; returns a tracking token."""
    table_id = body.table_id.strip().upper()
    if table_id not in _table_ids():
        raise HTTPException(404, f"Unknown table {body.table_id}")
    res = _call(data.create_order, table_id, [i.model_dump() for i in body.items], 0.0,
                [a for a in body.allergies if a], None, body.note.strip(), "qr")
    return {"order": res["order"], "token": res["token"], "status": res["status"]}


@app.get("/api/qr/orders/{order_id}")
def qr_order_status(order_id: str, token: str = ""):
    """What the guest's phone polls. Needs the token returned when the order was placed."""
    return _call(data.get_order_public, order_id, token)


@app.get("/api/orders")
def orders(table: str | None = None, include_done: bool = False):
    return _call(data.get_orders, table.upper() if table else None, include_done)


@app.post("/api/orders/{order_id}/prep")
def order_prep(order_id: str, body: PrepStatus):
    return _call(data.set_prep_status, order_id, body.status)


@app.get("/api/qr/{table_id}.svg")
def table_qr(table_id: str, request: Request):
    """Printable QR that opens the guest order page for this table."""
    import qrcode
    import qrcode.image.svg
    table_id = table_id.upper()
    if table_id not in _table_ids():
        raise HTTPException(404, f"Unknown table {table_id}")
    url = f"{str(request.base_url).rstrip('/')}/order?table={table_id}"
    buf = io.BytesIO()
    qrcode.make(url, image_factory=qrcode.image.svg.SvgPathImage, box_size=12, border=2).save(buf)
    return Response(buf.getvalue(), media_type="image/svg+xml")


app.mount("/static", StaticFiles(directory=FRONTEND), name="static")


@app.get("/")
def index(table: str | None = None):
    if table:   # a table QR that points at the site root still lands on the order page
        return RedirectResponse(f"/order?table={table.upper()}")
    return FileResponse(FRONTEND / "index.html")


@app.get("/order")
def order_page():
    return FileResponse(FRONTEND / "order.html")


@app.get("/cashier")
def cashier_page():
    return FileResponse(FRONTEND / "cashier.html")
