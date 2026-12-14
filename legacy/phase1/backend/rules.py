"""Human-in-the-loop triggers. An order that fires any trigger waits for staff approval."""


def order_totals(order, menu_by_code):
    lines = []
    for it in order["items"]:
        m = menu_by_code.get(it["item_code"])
        price = m["price_jod"] if m else 0.0
        lines.append({
            "item_code": it["item_code"],
            "name_en": m["name_en"] if m else it["item_code"],
            "name_ar": m["name_ar"] if m else "",
            "qty": it["qty"],
            "unit_price_jod": price,
            "line_total_jod": round(price * it["qty"], 3),
            "allergens": m["allergens"] if m else [],
        })
    subtotal = round(sum(l["line_total_jod"] for l in lines), 3)
    discount = order.get("discount_pct", 0) or 0
    return lines, subtotal, round(subtotal * (1 - discount), 3)


def evaluate(order, menu_by_code, table, rules):
    """Returns a list of {type, message} triggers. Empty list = safe to auto-approve."""
    lines, _, total = order_totals(order, menu_by_code)
    triggers = []

    if total > rules["max_total_jod"]:
        triggers.append({"type": "high_total",
                         "message": f"Total {total:.2f} JOD exceeds {rules['max_total_jod']:.2f} JOD"})

    discount = order.get("discount_pct", 0) or 0
    if discount > rules["max_auto_discount"]:
        triggers.append({"type": "discount",
                         "message": f"Discount {discount:.0%} exceeds auto limit {rules['max_auto_discount']:.0%}"})

    for l in lines:
        m = menu_by_code.get(l["item_code"])
        if m is None:
            triggers.append({"type": "inventory", "message": f"Unknown item {l['item_code']}"})
            continue
        left = m["stock_qty"] - l["qty"]
        if left < 0:
            triggers.append({"type": "inventory",
                             "message": f"{m['name_en']}: needs {l['qty']}, only {m['stock_qty']} in stock"})
        elif left <= rules["deplete_stock_at"]:
            triggers.append({"type": "inventory",
                             "message": f"{m['name_en']}: order uses the last {l['qty']} (stock → {left})"})

    declared = {a.lower() for a in (table or {}).get("declared_allergies", [])}
    for l in lines:
        hit = [a for a in l["allergens"] if a.lower() in declared]
        if hit:
            triggers.append({"type": "allergen",
                             "message": f"{l['name_en']} contains {', '.join(hit)} — guest declared allergy"})
    return triggers
