"""HTTP for the real stock (pantry.py) and the digital menu's suggestions (sales_mix.recommend)."""
import tempfile
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from . import sales_mix


class Spoil(BaseModel):
    code: str = "milk_full_fat"
    pct: float = Field(70, ge=1, le=100)
    reason: str = "عطل بالثلاجة: الحليب خرب"


class Count(BaseModel):
    code: str
    qty: float = Field(ge=0, le=100000)


def make_stock_router(pantry, procurement, data, shift_getter=lambda: None):
    r = APIRouter()

    def blocked():
        short = pantry.short_items(procurement)
        sh = shift_getter()
        off = set(getattr(sh, "recommend_off", {}) or {})
        return set(short) | off

    @r.get("/api/stock")
    def stock():
        return pantry.view(procurement)

    @r.get("/api/stock/plan")
    def plan():
        return {"proposals": pantry.plan(procurement)}

    @r.get("/api/stock/export.xlsx")
    def export():
        path = Path(tempfile.gettempdir()) / f"stock_{datetime.now():%Y%m%d_%H%M%S}.xlsx"
        pantry.export_xlsx(path, procurement)
        return FileResponse(path, filename=f"cafe_stock_{pantry.today}.xlsx",
                            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

    @r.post("/api/stock/spoil")
    def spoil(body: Spoil):
        try:
            return pantry.spoil(body.code, body.pct, body.reason)
        except KeyError:
            raise HTTPException(404, f"Unknown ingredient {body.code}")

    @r.post("/api/stock/count")
    def count(body: Count):
        try:
            return pantry.count(body.code, body.qty)
        except KeyError:
            raise HTTPException(404, f"Unknown ingredient {body.code}")

    @r.post("/api/stock/reset")
    def reset():
        """Fresh opening stock + drop the old piled-up drafts (POs nobody signed, their approvals, paused items)."""
        cancelled = []
        for po in procurement.list("draft"):
            try:
                procurement.reject(po["po_id"], "ألغيت مع إعادة ضبط المخزون", by="manager")
                cancelled.append(po["po_id"])
            except Exception:
                pass
        sh = shift_getter()
        if sh is not None:
            for a in getattr(sh, "approvals", {}).values():
                if a.get("status") == "pending" and a.get("kind") == "purchase_order":
                    a.update(status="rejected", note="ألغيت مع إعادة ضبط المخزون", decided_by="manager")
            getattr(sh, "recommend_off", {}).clear()
            day = getattr(sh, "day", None)
            if day is not None:
                getattr(day, "signing", set()).clear()
        pantry.reset()
        v = pantry.view(procurement)
        return {"ok": True, "cancelled_pos": cancelled, "summary": v["summary"]}

    @r.get("/api/menu/recommend")
    def recommend(items: str = "", allergies: str = ""):
        codes = [c for c in items.split(",") if c]
        _, minute = pantry.clock()
        out = sales_mix.recommend(data.get_menu(), codes, minute // 60, blocked=blocked(),
                                  allergies=[a for a in allergies.split(",") if a],
                                  available=lambda c: pantry.portions(c) or 0, fresh=pantry.fresh_surplus())
        return {"suggestions": out}

    r.blocked = blocked
    return r
