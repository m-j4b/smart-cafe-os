"""What customers order, and what the café suggests to them (upselling). Own rules, no AI.

1. Sales mix (the "real world" of the simulation): a drink per guest, food for part of the table, chosen by the
   time of day (morning coffee + pastry, lunch sandwiches, afternoon cold drinks and cake, evening tea and
   dessert), the weekday (Friday brunch, Thursday night sweets), the season (December: more hot drinks) and who
   the guests are (kids get kids' drinks, students like iced and cheap, tourists try Arabic coffee and kunafa).
2. Recommender (the digital menu and the cashier): a small, sensible suggestion for what is in the cart (cake ->
   a hot drink, sandwich -> a cold drink, coffee alone -> a pastry). It never suggests an item the guest is
   allergic to, an item the agent paused, or an item whose ingredients are short (e.g. milk drinks when milk is
   low): the Pantry tells it which.
"""
import random

DRINKS = {"Hot Coffee", "Iced Coffee", "Blended & Frappe", "Tea & Hot Drinks", "Juices & Smoothies",
          "Cold Drinks & Refreshers", "Kids Corner"}
FOOD = {"Pastries & Sweets", "Sandwiches & Salads", "Cakes & Desserts"}
SWEET = {"Pastries & Sweets", "Cakes & Desserts"}

# time of day -> category weights for one guest's drink
DRINK_W = {
    "morning":   {"Hot Coffee": 55, "Tea & Hot Drinks": 18, "Juices & Smoothies": 10, "Iced Coffee": 6,
                  "Cold Drinks & Refreshers": 6, "Blended & Frappe": 2},
    "noon":      {"Hot Coffee": 28, "Tea & Hot Drinks": 10, "Juices & Smoothies": 18, "Iced Coffee": 16,
                  "Cold Drinks & Refreshers": 20, "Blended & Frappe": 8},
    "afternoon": {"Hot Coffee": 30, "Tea & Hot Drinks": 14, "Juices & Smoothies": 14, "Iced Coffee": 18,
                  "Cold Drinks & Refreshers": 10, "Blended & Frappe": 14},
    "evening":   {"Hot Coffee": 32, "Tea & Hot Drinks": 26, "Juices & Smoothies": 12, "Iced Coffee": 10,
                  "Cold Drinks & Refreshers": 8, "Blended & Frappe": 12},
}
FOOD_W = {
    "morning":   ({"Pastries & Sweets": 75, "Sandwiches & Salads": 20, "Cakes & Desserts": 5}, 0.55),
    "noon":      ({"Pastries & Sweets": 15, "Sandwiches & Salads": 70, "Cakes & Desserts": 15}, 0.65),
    "afternoon": ({"Pastries & Sweets": 30, "Sandwiches & Salads": 15, "Cakes & Desserts": 55}, 0.5),
    "evening":   ({"Pastries & Sweets": 25, "Sandwiches & Salads": 20, "Cakes & Desserts": 55}, 0.55),
}
SEASON_HOT = 1.25          # December in Amman: hot drinks sell more, iced less
POPULAR = {"cappuccino_m_hot": 1.6, "latte_m_hot": 1.4, "americano_m_hot": 1.2, "turkish_coffee_std_hot": 1.2,
           "croissant_zaatar_std_warm": 1.4, "cheesecake_std_cold": 1.2, "water_still_std_cold": 0.6}


def segment(hour):
    return "morning" if hour < 11 else "noon" if hour < 15 else "afternoon" if hour < 18 else "evening"


def _allergic(m, allergies):
    al = m.get("allergens") or ""
    al = (" ".join(al) if isinstance(al, (list, tuple)) else str(al)).lower()
    return any(a and a.lower() in al for a in allergies or [])


def _is_kids(m):
    return m.get("category_en") == "Kids Corner"


def _pick(rng, items, weight):
    ws = [max(0.0, weight(m)) for m in items]
    if not items or sum(ws) <= 0:
        return None
    return rng.choices(items, weights=ws)[0]


def choose_order(rng: random.Random, menu, guests, hour, weekday, persona=None, available=None):
    """A realistic table order: [{"item_code", "qty"}]. menu: menu rows; available(code)->portions left."""
    persona = persona or {}
    pid = persona.get("id", "regular")
    allergies = persona.get("allergies") or []
    seg = segment(hour)
    ok = [m for m in menu if (available(m["item_code"]) if available else m.get("stock_qty", 0)) >= 1
          and not _allergic(m, allergies)]
    drinks = [m for m in ok if m.get("category_en") in DRINKS and not _is_kids(m)]
    kids = [m for m in ok if _is_kids(m)]
    food = [m for m in ok if m.get("category_en") in FOOD]
    dw = DRINK_W[seg]

    def drink_w(m):
        cat = m.get("category_en")
        w = dw.get(cat, 4) * POPULAR.get(m["item_code"], 1.0)
        if m.get("temp") in ("hot",) or cat in ("Hot Coffee", "Tea & Hot Drinks"):
            w *= SEASON_HOT
        elif m.get("temp") in ("iced", "blended", "cold"):
            w /= SEASON_HOT
        if pid == "student_group" and cat in ("Iced Coffee", "Blended & Frappe", "Cold Drinks & Refreshers"):
            w *= 2.0
        if pid == "student_group" and float(m.get("price_jod") or 0) > 3:
            w *= 0.5
        if pid == "tourist" and m["item_code"] in ("arabic_coffee_std_hot", "turkish_coffee_std_hot"):
            w *= 4
        if pid == "laptop_worker" and cat == "Hot Coffee":
            w *= 1.8
        if hour >= 20 and cat == "Hot Coffee" and m["item_code"] not in ("turkish_coffee_std_hot",):
            w *= 0.7                       # late: less espresso, more tea
        return w

    def food_w(m):
        cat = m.get("category_en")
        w = FOOD_W[seg][0].get(cat, 5) * POPULAR.get(m["item_code"], 1.0)
        if m.get("offer_pct"):
            w *= 1 + m["offer_pct"] / 15          # a visible end-of-day price sells
        if weekday == 4 and seg in ("morning", "noon") and cat == "Sandwiches & Salads":
            w *= 1.8                       # Friday brunch
        if weekday == 3 and seg == "evening" and cat in SWEET:
            w *= 1.4                       # Thursday night sweets
        if pid == "tourist" and m["item_code"] == "kunafa_nabulsia_std_warm":
            w *= 5
        return w

    order = {}
    n_kids = 1 if pid == "family_nut_allergy" and guests >= 3 else 0
    for _ in range(max(1, min(guests, 6)) - n_kids):
        d = _pick(rng, drinks, drink_w)
        if d:
            order[d["item_code"]] = order.get(d["item_code"], 0) + 1
    for _ in range(n_kids):
        k = _pick(rng, kids, lambda m: 1.0)
        if k:
            order[k["item_code"]] = order.get(k["item_code"], 0) + 1
    p_food = FOOD_W[seg][1] + (0.15 if pid in ("family_nut_allergy", "friends_group") else 0)
    n_food = sum(1 for _ in range(max(1, (guests + 1) // 2)) if rng.random() < p_food)
    for _ in range(n_food):
        f = _pick(rng, food, food_w)
        if f:
            order[f["item_code"]] = order.get(f["item_code"], 0) + 1
    if available:
        order = {c: min(q, int(available(c))) for c, q in order.items()}
    return [{"item_code": c, "qty": q} for c, q in order.items() if q > 0]


# ---------------------------------------------------------------- upselling
PAIR_REASON = {
    "sweet_hot": "قطعة الحلو بتزبط مع مشروب ساخن",
    "coffee_pastry": "قهوة الصبح مع معجنات طازجة",
    "coffee_sweet": "تحلية خفيفة مع القهوة",
    "food_cold": "مع الساندويش مشروب بارد منعش",
    "kids_snack": "سناك صغير للأطفال",
    "iced_sweet": "المشروب البارد بيحلى مع براوني أو كوكيز",
    "fresh_today": "طازج اليوم",
}


PAIRS = None          # app.py: pairings.Pairings, learned "what goes with what" (seed scenarios + every order)


def recommend(menu, cart_codes, hour, blocked=(), allergies=(), available=None, fresh=(), limit=3):
    """Suggestions for a cart: [{"item_code","name_ar","name_en","price_jod","reason_ar"}].
    blocked: codes not to suggest (short ingredients, paused by the agent). fresh: codes with surplus to sell today."""
    by = {m["item_code"]: m for m in menu}
    cart = [by[c] for c in cart_codes if c in by]
    if not cart:
        return []
    cats = {m.get("category_en") for m in cart}
    seg = segment(hour)
    has_drink = any(c in DRINKS for c in cats)
    has_hot = any(c in ("Hot Coffee", "Tea & Hot Drinks") for c in cats)
    has_food = any(c in FOOD for c in cats)
    wants = []                              # (category set, reason key, score)
    if cats & SWEET and not has_hot:
        wants.append(({"Hot Coffee", "Tea & Hot Drinks"}, "sweet_hot", 3.0))
    if "Sandwiches & Salads" in cats and not has_drink:
        wants.append(({"Juices & Smoothies", "Cold Drinks & Refreshers", "Iced Coffee"}, "food_cold", 3.0))
    if has_drink and not has_food:
        if seg == "morning":
            wants.append(({"Pastries & Sweets"}, "coffee_pastry", 2.6))
        elif any(c in ("Iced Coffee", "Blended & Frappe") for c in cats):
            wants.append(({"Pastries & Sweets", "Cakes & Desserts"}, "iced_sweet", 2.4))
        else:
            wants.append(({"Cakes & Desserts", "Pastries & Sweets"}, "coffee_sweet", 2.2))
    if "Kids Corner" in cats:
        wants.append(({"Pastries & Sweets"}, "kids_snack", 1.8))
    learned = {}
    if PAIRS is not None:                   # what guests here really order together (learned counts)
        for m in menu:
            sc, why = PAIRS.score(cart_codes, m["item_code"])
            if sc > 0:
                learned[m["item_code"]] = (sc, why)
    if not wants and not learned:
        return []
    out = []
    for m in menu:
        code = m["item_code"]
        if code in cart_codes or code in blocked or _allergic(m, allergies) or _is_kids(m) and "Kids Corner" not in cats:
            continue
        if available and available(code) < 2:
            continue
        if code in learned:
            sc, lwhy = learned[code]
            price, cost = float(m.get("price_jod") or 0), float(m.get("cost_jod") or 0)
            s_ = 2.6 + 3 * sc + (price - cost) / price * 0.5 if price else 0
            reason = lwhy
            if code in fresh:
                s_ += 1.2
                reason += " · " + PAIR_REASON["fresh_today"]
            out.append((s_, {"item_code": code, "name_ar": m.get("name_ar"), "name_en": m.get("name_en"),
                             "price_jod": price, "reason_ar": reason, "category_en": m.get("category_en"),
                             "learned": True}))
            continue
        for cats_ok, why, score in wants:
            if m.get("category_en") in cats_ok:
                price, cost = float(m.get("price_jod") or 0), float(m.get("cost_jod") or 0)
                margin = (price - cost) / price if price else 0
                s = score + margin + 0.3 * POPULAR.get(code, 1.0) - 0.15 * price
                reason = PAIR_REASON[why]
                if code in fresh:
                    s += 1.2
                    reason += " · " + PAIR_REASON["fresh_today"]
                out.append((s, {"item_code": code, "name_ar": m.get("name_ar"), "name_en": m.get("name_en"),
                                "price_jod": price, "reason_ar": reason, "category_en": m.get("category_en")}))
                break
    out.sort(key=lambda x: -x[0])
    picked, seen = [], set()
    for _, r in out:                        # at most one per category, so the strip is varied
        if r["category_en"] in seen:
            continue
        seen.add(r["category_en"])
        picked.append(r)
        if len(picked) >= limit:
            break
    return picked
