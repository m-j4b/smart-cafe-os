"""How real people and a real bar behave: random, but believable. No fixed numbers, only ranges and chances.

* Preparation: each item takes a random time inside its menu range (Prep min..max, a little longer now and then),
  made at its station (bar: drinks, kitchen: food). A station is a queue: at a rush orders wait for the barista,
  which is what the agent has to notice. Several drinks of one table are made together (each extra one is quicker).
* Consumption: each guest drinks at their own pace (a tea in ~10 min for one, 25 for another): the item's
  Consume min..max range x a personal pace x the kind of visit (a laptop worker stays for hours, a couple chats).
* Patience: how long a guest waits for the order before asking the staff, and when they would give up.
* Second round: some guests order again (laptop workers and friends more often).
"""
import math
import random

DRINK_STATIONS = {"Hot Coffee", "Iced Coffee", "Blended & Frappe", "Tea & Hot Drinks", "Juices & Smoothies",
                  "Cold Drinks & Refreshers", "Kids Corner"}

# persona -> (pace factor on drinking, extra chat minutes range, chance of a 2nd round, patience minutes range)
PERSONA = {
    "regular":            (0.9, (2, 10), 0.08, (16, 28)),
    "couple":             (1.3, (8, 30), 0.15, (18, 30)),
    "friends_group":      (1.6, (15, 50), 0.30, (18, 32)),
    "student_group":      (1.8, (20, 70), 0.35, (20, 35)),
    "laptop_worker":      (2.4, (40, 120), 0.55, (20, 35)),
    "family_nut_allergy": (1.2, (8, 25), 0.12, (14, 24)),
    "tourist":            (1.1, (5, 25), 0.15, (18, 30)),
    "wheelchair_guest":   (1.2, (5, 25), 0.10, (18, 30)),
}


def persona_traits(pid):
    return PERSONA.get(pid, PERSONA["regular"])


def item_prep(rng: random.Random, m):
    lo, hi = int(m.get("prep_min") or 2), int(m.get("prep_max") or 4)
    hi = max(hi, lo)
    t = rng.triangular(lo, hi * 1.25, (lo + hi) / 2)       # usually mid-range, sometimes slower
    if rng.random() < 0.06:
        t *= rng.uniform(1.4, 2.0)                           # milk to steam again, a re-make, a jam
    return t


def station(m):
    return "bar" if m.get("category_en") in DRINK_STATIONS else "kitchen"


def order_work(rng, menu_by_code, items, failed=None):
    """Minutes of work per station for one order: first item full time, each extra one ~55-70% (made together).
    failed: list that receives the items that had to be thrown away and made again (waste)."""
    out = {}
    for it in items:
        m = menu_by_code.get(it["item_code"])
        if not m:
            continue
        st = station(m)
        for _ in range(int(it.get("qty") or 1)):
            t = item_prep(rng, m) + float(it.get("prep_extra") or 0)
            if failed is not None and make_fail(rng):
                failed.append(it["item_code"])
                t += item_prep(rng, m)
            out[st] = out.get(st, 0.0) + (t if st not in out else t * rng.uniform(0.55, 0.7))
    return out


def guest_drink_minutes(rng, m, pace):
    lo, hi = int(m.get("consume_min") or 10), int(m.get("consume_max") or 25)
    base = rng.uniform(lo, max(hi, lo))
    return base * pace * math.exp(rng.gauss(0, 0.22))


def visit_after_served(rng, menu_by_code, items, pid, guests):
    """Minutes the party stays after being served: the slowest guest finishes, plus chatting."""
    pace, chat, _, _ = persona_traits(pid)
    times = []
    codes = [it["item_code"] for it in items for _ in range(int(it.get("qty") or 1))]
    for g in range(max(1, guests)):
        mine = [menu_by_code[c] for c in codes[g::max(1, guests)] if c in menu_by_code] or \
               [menu_by_code[c] for c in codes[:1] if c in menu_by_code]
        p = pace * math.exp(rng.gauss(0, 0.25))             # this person's own pace
        times.append(max((guest_drink_minutes(rng, m, p) for m in mine), default=15))
    return max(times) + rng.uniform(*chat)


def patience(rng, pid):
    return rng.uniform(*persona_traits(pid)[3])


def second_round(rng, pid):
    return rng.random() < persona_traits(pid)[2]


# ---------------------------------------------------------------- how the table orders
# share of parties that order on the phone after tapping the table's NFC tag (the rest call the waiter)
NFC_SHARE = {"student_group": 0.75, "laptop_worker": 0.7, "friends_group": 0.55, "couple": 0.5, "regular": 0.45,
             "family_nut_allergy": 0.35, "tourist": 0.3, "wheelchair_guest": 0.25}


def order_channel(rng, pid):
    return "qr" if rng.random() < NFC_SHARE.get(pid, 0.45) else "waiter"


def waiter_take_minutes(rng, guests):
    """The waiter stands at the table until everyone has ordered: questions, changes of mind, allergies."""
    t = 0.8 + 0.45 * max(1, guests) + rng.uniform(0, 1.2)
    if rng.random() < 0.15:
        t += rng.uniform(1, 2.5)              # "what do you recommend?" / "is the cheesecake fresh?"
    return t


def waiter_walk_minutes(rng):
    return rng.uniform(0.4, 1.8)


def nfc_browse_minutes(rng, guests):
    return rng.triangular(1.2, 6.0, 2.5) + 0.35 * max(0, guests - 1)


def nfc_addon(rng, guests):
    """Someone else at the table adds to the same session a bit later (a dessert, one more drink)."""
    return guests >= 2 and rng.random() < 0.22


# ---------------------------------------------------------------- mistakes and waste
MISTAKES = [  # kind, Arabic, weight
    ("wrong_item", "حضّروا صنف غلط", 5),
    ("wrong_milk", "حليب عادي بدل البديل اللي طلبه", 2),
    ("cold", "المشروب وصل بارد", 2),
    ("missing_item", "صنف ناقص من الطلب", 2),
]


def make_fail(rng):
    """A single make fails at the bar/kitchen (cup dropped, milk burnt, a shot pulled wrong): thrown away, made again."""
    return rng.random() < 0.025


def order_mistake(rng, queue_min, channel):
    """Chance the delivered order is wrong. Higher when the bar is under pressure; mishearing at the table."""
    p = 0.025 * (1 + max(0.0, queue_min) / 10) * (1.3 if channel == "waiter" else 0.75)
    if rng.random() >= min(0.09, p):
        return None
    kinds = [(k, a) for k, a, w in MISTAKES for _ in range(w)]
    return rng.choice(kinds)
