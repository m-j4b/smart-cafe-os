"""Builds data/order_scenarios.xlsx (500 order scenarios + pairing table) and seeds data/order_pairings.json.

The scenarios are what the agent's upselling starts from: who orders what, at what time, and what usually comes
with it (cake with tea, kunafa with Arabic coffee...). After that, every order the café accepts is added to the
pairing counts (backend/pairings.py), so the knowledge grows with real and simulated orders.

Usage: python tools/build_order_scenarios.py [count]
"""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend import pairings  # noqa: E402


def main(n=500):
    import json
    from backend.menu_loader import load_menu
    menu, _ = load_menu(ROOT / "data" / "coffeehouse_menu_short.xlsx")
    for m in menu:
        m.setdefault("stock_qty", 99)
    store = pairings.Pairings(ROOT / "data" / "order_pairings.json")
    store.items.clear(); store.pairs.clear(); store.orders = 0; store.by_source.clear()
    rows = pairings.seed_store(store, menu, pairings.build_scenarios(menu, n))
    export_xlsx(ROOT / "data" / "order_scenarios.xlsx", rows, store, menu)
    print(f"{len(rows)} scenarios -> data/order_scenarios.xlsx, pairs: {len(store.pairs)}")


def export_xlsx(path, rows, store, menu):
    import openpyxl
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    wb = openpyxl.Workbook()
    head = PatternFill("solid", fgColor="3B2A1F")

    def sheet(ws, cols, data, widths):
        ws.sheet_view.rightToLeft = True
        ws.append(cols)
        for c in ws[1]:
            c.font, c.fill, c.alignment = Font(bold=True, color="FFFFFF"), head, Alignment(horizontal="center")
        for r in data:
            ws.append(r)
        for i, w in enumerate(widths, 1):
            ws.column_dimensions[get_column_letter(i)].width = w
        ws.freeze_panes = "A2"

    ws = wb.active
    ws.title = "Order_Scenarios"
    sheet(ws, ["رقم", "الفترة", "الساعة", "اليوم", "نوع الزبون", "عدد", "الطلب", "الصنف المرافق", "ليش بيزبط", "المجموع د.أ", "المصدر"],
          [[r["id"], r["segment"], r["hour"], r["weekday_ar"], r["persona_ar"], r["guests"], r["items_ar"], r["pair_ar"],
            r["pair_reason_ar"], r["total_jod"], "بذرة (سيناريو)"] for r in rows],
          [7, 10, 8, 10, 16, 6, 60, 22, 34, 11, 14])
    summ = store.summary(menu)
    sheet(wb.create_sheet("Pairings"), ["الصنف", "بيزبط معه", "انطلبوا سوا", "نسبة %", "Lift", "السبب"],
          [[p["item"], p["with"], p["together"], p["confidence_pct"], p["lift"], p["reason_ar"]] for p in summ["pairs"]],
          [26, 26, 12, 9, 8, 40])
    info = wb.create_sheet("About")
    info.sheet_view.rightToLeft = True
    for line in ["سيناريوهات الطلبات والأصناف اللي بتنطلب سوا: البداية اللي بيتعلم منها الوكيل.",
                 "كل طلب بيتأكد بالكافيه (حقيقي أو محاكاة) بينضاف للعدّادات، فالترشيحات بتتحسن مع الوقت.",
                 f"عدد الطلبات بالذاكرة: {summ['orders']} · المصادر: {summ['by_source']}",
                 "النسخة المحدّثة: من اللوحة تبويب المخزون ← شيت الترشيحات (/api/pairings/export.xlsx)"]:
        info.append([line])
    info.column_dimensions["A"].width = 110
    wb.save(path)


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 500)
