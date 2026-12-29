"""Guest side of the NFC tables: tap -> session, loyalty, Google review link, tag list for staff.

    GET  /t/{code}                 what the NFC tag opens: new session, then /order
    GET  /nfc/demo/{table}         simulate a tap (NFC_DEMO); ?present=0 = link used away from the table
    GET  /api/session              table, loyalty balance, review link        (session)
    POST /api/loyalty/card         {card_id?} add the anonymous card          (session)
    GET  /api/loyalty/cards/{id}   balance for the card page (+ /qr.svg)
    POST /api/loyalty/redeem       opens a staff card; Done takes the points  (session)
    GET  /api/nfc/tags             link per table, to write on the tags       (staff)
    GET  /api/qr/{table}.svg       the same link as a printable QR            (staff)

The session travels in the X-Table-Session header.

Settings: NFC_DEMO (default 1; set 0 in a real café), STAFF_KEY (protects the tag links when NFC_DEMO=0),
PUBLIC_BASE_URL (address written on the tags), GOOGLE_REVIEW_URL.
"""
import io
import os
import secrets

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse, Response
from pydantic import BaseModel, Field

from .adapters import NotSupported
from .nfc import VIRTUAL_TABLE

LOCAL = ("127.0.0.1", "::1", "testclient")


def demo_on():
    return os.getenv("NFC_DEMO", "1") != "0"


def review_url():
    url = os.getenv("GOOGLE_REVIEW_URL", "").strip()
    return url if url.startswith("https://") else ""


def qr_svg(url):
    import qrcode
    import qrcode.image.svg
    buf = io.BytesIO()
    qrcode.make(url, image_factory=qrcode.image.svg.SvgPathImage, box_size=12, border=2).save(buf)
    return Response(buf.getvalue(), media_type="image/svg+xml")


def require_session(sessions, request: Request, table_id=None):
    s = sessions.get(request.headers.get("X-Table-Session"))
    if not s:
        raise HTTPException(401, "انتهت جلسة الطاولة. المس بطاقة NFC على طاولتك من جديد.")
    if table_id and table_id.strip().upper() not in [s["table_id"], *s.get("was", [])]:
        raise HTTPException(403, "هذه الجلسة لطاولة أخرى")
    return s


class CardRef(BaseModel):
    card_id: str = Field(default="", max_length=40)     # empty: make a new card

def make_guest_router(data, tags, sessions, desk, loyalty) -> APIRouter:
    r = APIRouter()

    def table_ids():
        return [t["table_id"] for t in data.get_tables()]

    def settle():
        loyalty.settle(data.get_orders(include_done=True))

    def start(table_id, via, away=False):
        if table_id == VIRTUAL_TABLE:
            desk.close_served(table_id)
            if hasattr(data, "fresh_virtual_table"):
                data.fresh_virtual_table()
        s = sessions.create(table_id, via)
        s["away"] = away
        try:
            data.log_event("NFC_SCAN", table_id=table_id, via=via)
        except NotSupported:
            pass
        # in the fragment, so the session never reaches server or proxy logs
        return RedirectResponse(f"/order#s={s['token']}", status_code=303, headers={"Cache-Control": "no-store"})

    @r.get("/t/{code}")
    def tap(code: str):
        table_id = tags.resolve(code, table_ids() + [VIRTUAL_TABLE])
        if not table_id:
            return RedirectResponse("/order#bad", status_code=303)
        return start(sessions.target(table_id), "nfc")

    @r.get("/nfc/demo/{table_id}")
    def demo_tap(table_id: str, present: int = 1):
        if not demo_on():
            raise HTTPException(404, "Demo taps are off (NFC_DEMO=0)")
        table_id = table_id.upper()
        if table_id not in table_ids() + [VIRTUAL_TABLE]:
            raise HTTPException(404, f"Unknown table {table_id}")
        table_id = sessions.target(table_id)
        if table_id == VIRTUAL_TABLE:
            return start(table_id, "demo", away=not present)
        t = next((x for x in data.get_tables() if x["table_id"] == table_id), None)
        if not t:
            raise HTTPException(404, f"Unknown table {table_id}")
        if present and t["state"] in ("Clean", "Occupied") and not t["guests"]:
            try:
                data.seat_guests(table_id, 1)          # what the camera would see
            except (NotSupported, AttributeError):
                pass
        return start(table_id, "demo")

    @r.get("/api/session")
    def session(request: Request):
        s = require_session(sessions, request)
        settle()
        return {"table_id": s["table_id"], "expires_at": s["expires_at"],
                "loyalty": loyalty.public(s["card"]), "review_url": review_url()}

    @r.post("/api/loyalty/card")
    def card(body: CardRef, request: Request):
        """Links the guest's anonymous card to this visit, or makes a new one."""
        s = require_session(sessions, request)
        card_id = body.card_id or s["card"] or loyalty.new_card()
        if not loyalty.public(card_id):
            raise HTTPException(404, "البطاقة غير موجودة")
        s["card"] = card_id
        for order_id in s["order_ids"]:        # ordered first, added the card after
            loyalty.track(order_id, card_id)
        settle()
        return loyalty.public(card_id)

    @r.get("/api/loyalty/cards/{card_id}")
    def card_info(card_id: str):
        """For the card page. The random id is the only key; there is nothing personal behind it."""
        settle()
        info = loyalty.public(card_id)
        if not info:
            raise HTTPException(404, "البطاقة غير موجودة")
        return info

    @r.get("/api/loyalty/cards/{card_id}/qr.svg")
    def card_qr(card_id: str, request: Request):
        if not loyalty.public(card_id):
            raise HTTPException(404, "البطاقة غير موجودة")
        base = os.getenv("PUBLIC_BASE_URL", "").strip() or str(request.base_url)
        return qr_svg(f"{base.rstrip('/')}/card/{card_id}")
    @r.post("/api/loyalty/redeem")
    def redeem(request: Request):
        s = require_session(sessions, request)
        settle()
        info = loyalty.public(s["card"])
        if not info or not info["can_redeem"]:
            raise HTTPException(409, "النقاط لسا ما بتكفي للمكافأة")
        a, new = desk.open_alert("loyalty_reward", s["table_id"], extra={"card_code": info["code"]})
        if new:
            loyalty.request_reward(a["alert_id"], s["card"])
        return {"ok": True, "new": new, "alert": a}

    def staff_only(request: Request):
        key = os.getenv("STAFF_KEY", "")
        given = request.headers.get("X-Staff-Key") or request.query_params.get("key") or ""
        if demo_on() or (key and secrets.compare_digest(given.encode(), key.encode())):
            return
        direct = request.client and request.client.host in LOCAL and "x-forwarded-for" not in request.headers
        if not key and direct:
            return
        raise HTTPException(403, "Table tag links are for staff: open with ?key=STAFF_KEY")

    def tag_url(request, table_id):
        base = os.getenv("PUBLIC_BASE_URL", "").strip() or str(request.base_url)
        return f"{base.rstrip('/')}/t/{tags.code(table_id)}"

    @r.get("/api/nfc/tags")
    def tag_list(request: Request):
        staff_only(request)
        return {"demo": demo_on(), "tags": [{"table_id": t, "url": tag_url(request, t)} for t in table_ids()]}

    @r.get("/api/qr/{table_id}.svg")
    def table_qr(table_id: str, request: Request):
        staff_only(request)
        table_id = table_id.upper()
        if table_id not in table_ids() + [VIRTUAL_TABLE]:
            raise HTTPException(404, f"Unknown table {table_id}")
        return qr_svg(tag_url(request, table_id))

    return r
