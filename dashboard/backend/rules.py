"""Order checks. Ordinary orders go straight to the bar: the NFC table session already proves the guest is at
the table, and a waiter-taken order was taken face to face. Only a few checks stop an order for a person
(blocking=True): a discount above the automatic limit, a line the cafe cannot make, and a tag link used at a
table the cameras see empty (possible fake order). The rest are notes the agent acts on by itself
(allergy -> staff confirm at the table, big order -> heads-up to the bar, last portions -> stock follow-up)."""

BLOCKING = {"discount", "inventory", "empty_table"}


def blocking(triggers):
    return [t for t in triggers if t.get("blocking", t.get("type") in BLOCKING)]


def notes(triggers):
    return [t for t in triggers if not t.get("blocking", t.get("type") in BLOCKING)]


def order_totals(order, menu_by_code):
    lines = []
    for it in order["items"]:
        m = menu_by_code.get(it["item_code"])
        price = (m.get("offer_price_jod") if m.get("offer_pct") else m["price_jod"]) if m else 0.0
        if it.get("unit_price") is not None:
            price = it["unit_price"]             # priced with the guest's choices (size, milk, extras)
        lines.append({
            "item_code": it["item_code"],
            "name_en": m["name_en"] if m else it["item_code"],
            "name_ar": m["name_ar"] if m else "",
            "qty": it["qty"],
            "unit_price_jod": price,
            "line_total_jod": round(price * it["qty"], 3),
            "allergens": it["allergens"] if it.get("allergens") is not None else (m["allergens"] if m else []),
            "mods_ar": it.get("mods_ar") or "",
            "mods": it.get("mods") or [],
            "auto": it.get("auto") or "",
        })
    subtotal = round(sum(l["line_total_jod"] for l in lines), 3)
    discount = order.get("discount_pct", 0) or 0
    return lines, subtotal, round(subtotal * (1 - discount), 3)


def evaluate(order, menu_by_code, table, rules):
    """Returns a list of {type, message, blocking}. No blocking trigger = the order goes straight to the bar."""
    lines, _, total = order_totals(order, menu_by_code)
    triggers = []

    if total > rules["max_total_jod"]:
        triggers.append({"type": "high_total", "blocking": False,
                         "message": f"Big order: {total:.2f} JOD (over {rules['max_total_jod']:.2f})"})

    discount = order.get("discount_pct", 0) or 0
    if discount > rules["max_auto_discount"]:
        triggers.append({"type": "discount", "blocking": True,
                         "message": f"Discount {discount:.0%} exceeds auto limit {rules['max_auto_discount']:.0%}"})

    for l in lines:
        m = menu_by_code.get(l["item_code"])
        if m is None:
            triggers.append({"type": "inventory", "blocking": True, "message": f"Unknown item {l['item_code']}"})
            continue
        left = m["stock_qty"] - l["qty"]
        if left < 0:
            triggers.append({"type": "inventory", "blocking": True,
                             "message": f"{m['name_en']}: needs {l['qty']}, only {m['stock_qty']} in stock"})
        elif left <= rules["deplete_stock_at"]:
            triggers.append({"type": "low_stock", "blocking": False,
                             "message": f"{m['name_en']}: order uses the last {l['qty']} (stock → {left})"})

    declared = {a.lower() for a in (table or {}).get("declared_allergies", [])}
    for l in lines:
        hit = [a for a in l["allergens"] if a.lower() in declared]
        if hit:
            triggers.append({"type": "allergen", "blocking": False,
                             "message": f"{l['name_en']} contains {', '.join(hit)} — guest declared allergy"})
    return triggers
