"""Reads the Menu sheet of coffeehouse_menu_short.xlsx using its exact column headers.

Each header in the workbook is bilingual ("Price (JOD)\\nالسعر"). The first line is
the canonical field name; HEADER_KEYS maps it to a stable JSON key. /api/menu/schema
exposes this mapping so every JSON field can be traced back to its spreadsheet column.
"""
from pathlib import Path
import re

from openpyxl import load_workbook

MENU_SHEET = "Menu"

# first line of the spreadsheet header -> JSON key
HEADER_KEYS = {
    "item_code": "item_code",
    "الاسم (عربي)": "name_ar",
    "Name (EN)": "name_en",
    "الفئة": "category_ar",
    "Category (EN)": "category_en",
    "Size": "size",
    "Temp": "temp",
    "Price (JOD)": "price_jod",
    "Cost (JOD)": "cost_jod",
    "Margin %": "margin_pct",
    "Prep min": "prep_min",
    "Prep max": "prep_max",
    "مجال التجهيز": "prep_range_ar",
    "Prep station (EN)": "prep_station_en",
    "المحطة": "station_ar",
    "Consume min": "consume_min",
    "Consume max": "consume_max",
    "مجال الاستهلاك": "consume_range_ar",
    "Main ingredients (EN)": "main_ingredients_en",
    "المكونات الأساسية (عربي)": "main_ingredients_ar",
    "Allergens": "allergens",
    "Dietary tags": "dietary_tags",
    "Caffeine": "caffeine",
    "Age group": "age_group",
    "Milk options": "milk_options",
    "Serving vessel (for 3D)": "serving_vessel",
    "Price source": "price_source",
    "Stock qty": "stock_qty",
    "Reorder level": "reorder_level",
    "Stock status": "stock_status",
}
LIST_FIELDS = {"allergens", "dietary_tags"}          # "Milk; Gluten" -> ["Milk", "Gluten"]
INT_FIELDS = {"prep_min", "prep_max", "consume_min", "consume_max", "stock_qty", "reorder_level"}
FLOAT_FIELDS = {"price_jod", "cost_jod", "margin_pct"}


def _key(header):
    first = str(header or "").strip().splitlines()[0].strip() if header else ""
    return HEADER_KEYS.get(first) or re.sub(r"[^\w]+", "_", first.lower()).strip("_")


def stock_status(qty, reorder):
    """Same rule as the workbook: =IF(qty=0,"OUT",IF(qty<=reorder,"LOW","OK"))."""
    if qty <= 0:
        return "OUT"
    return "LOW" if qty <= reorder else "OK"


def load_menu(path):
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"Menu workbook not found: {path}")
    wb = load_workbook(path, read_only=True, data_only=True)   # data_only = cached formula values
    ws = wb[MENU_SHEET]
    rows = ws.iter_rows(values_only=True)
    headers = list(next(rows))
    schema = [{"key": _key(h), "header": str(h or "").replace("\n", " / ")} for h in headers if h]
    items = []
    for row in rows:
        rec = {_key(h): v for h, v in zip(headers, row) if h}
        if not rec.get("item_code"):
            continue
        for f in LIST_FIELDS:
            vals = [s.strip() for s in str(rec.get(f) or "").split(";")]
            rec[f] = [v for v in vals if v and v.lower() != "none"]
        for f in INT_FIELDS:
            rec[f] = int(rec.get(f) or 0)
        for f in FLOAT_FIELDS:
            rec[f] = round(float(rec.get(f) or 0), 4)
        rec["stock_status"] = stock_status(rec["stock_qty"], rec["reorder_level"])
        rec["stock_start"] = rec["stock_qty"]             # opening stock, for "sold today"
        items.append(rec)
    wb.close()
    return items, schema


MODIFIER_KEYS = {"type": "type", "mod_code": "mod_code", "الاسم (عربي)": "name_ar", "Name (EN)": "name_en",
                 "Extra price (JOD)": "extra_price_jod", "Extra prep min": "extra_prep_min",
                 "Allergens": "allergens", "Dietary notes": "dietary_notes", "Price source": "price_source"}


def load_modifiers(path):
    """Modifiers sheet (milk, syrups, extras, sweeteners). Empty list when the sheet is missing."""
    wb = load_workbook(Path(path), read_only=True, data_only=True)
    try:
        if "Modifiers" not in wb.sheetnames:
            return []
        rows = wb["Modifiers"].iter_rows(values_only=True)
        headers = [str(h or "").strip().splitlines()[0].strip() if h else "" for h in next(rows)]
        out = []
        for row in rows:
            rec = {MODIFIER_KEYS.get(h, h): v for h, v in zip(headers, row) if h}
            if not rec.get("mod_code"):
                continue                                  # blank rows and the note at the bottom
            rec["allergens"] = [a.strip() for a in str(rec.get("allergens") or "").split(";")
                                if a.strip() and a.strip().lower() != "none"]
            rec["extra_price_jod"] = round(float(rec.get("extra_price_jod") or 0), 3)
            rec["extra_prep_min"] = int(rec.get("extra_prep_min") or 0)
            out.append(rec)
        return out
    finally:
        wb.close()
