"""What goes with what: the café's pairing knowledge, learned from orders (own statistics, no AI).

Starts from ~500 seed order scenarios (data/order_scenarios.xlsx, built by tools/build_order_scenarios.py from
the habits of Jordanian café guests: cake with tea, kunafa with Arabic coffee, a croissant with the morning
coffee, a sandwich with a cold drink...). Every real or simulated order that is accepted is added
(learn): the counts grow, and the suggestions on the digital menu follow what guests here really order together.

  confidence(a -> b) = orders with a and b / orders with a        "how often b comes with a"
  lift(a -> b)       = confidence / share of orders with b        "> 1: they really go together"
State: data/order_pairings.json (env CAFE_PAIRINGS). Export: /api/pairings/export.xlsx.
"""
import json
import os
import random
import threading
from collections import Counter
from datetime import datetime
from itertools import combinations
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"

# expert seed: for an item (or a category) the items that usually come with it, weight 1..5, and why
AFFINITY = {
    "Cakes & Desserts": [("english_breakfast_tea_m_hot", 5, "الكيك بالعادة مع كاسة شاي"),
                         ("americano_m_hot", 4, "حلو مع قهوة سادة توازنه"),
                         ("turkish_coffee_std_hot", 3, "قهوة تركية مع قطعة حلو"),
                         ("cappuccino_m_hot", 3, "كابتشينو مع الكيك")],
    "kunafa_nabulsia_std_warm": [("arabic_coffee_std_hot", 5, "الكنافة بتنطلب مع قهوة عربية"),
                                 ("english_breakfast_tea_m_hot", 4, "كنافة وشاي"),
                                 ("turkish_coffee_std_hot", 3, "كنافة وقهوة تركية")],
    "croissant_zaatar_std_warm": [("english_breakfast_tea_m_hot", 5, "كرواسون زعتر مع شاي: فطور أردني"),
                                  ("latte_m_hot", 3, "كرواسون مع لاتيه الصبح"),
                                  ("orange_juice_fresh_m_cold", 2, "فطور مع عصير")],
    "croissant_cheese_std_warm": [("cappuccino_m_hot", 4, "كرواسون جبنة مع كابتشينو"),
                                  ("latte_m_hot", 4, "كرواسون مع لاتيه"),
                                  ("english_breakfast_tea_m_hot", 3, "كرواسون وشاي")],
    "cookie_choc_chip_std_room": [("latte_m_hot", 4, "كوكيز مع لاتيه"), ("iced_latte_m_iced", 3, "كوكيز مع آيس لاتيه"),
                                  ("babyccino_std_hot", 3, "للأطفال: كوكيز مع بيبيتشينو")],
    "brownie_std_warm": [("cappuccino_m_hot", 4, "براوني سخن مع كابتشينو"), ("americano_m_hot", 4, "براوني مع أمريكانو"),
                         ("iced_latte_m_iced", 2, "براوني مع آيس لاتيه")],
    "muffin_chocolate_std_room": [("latte_m_hot", 4, "مفن مع لاتيه"), ("hot_chocolate_m_hot", 3, "مفن مع شوكولاتة ساخنة")],
    "Sandwiches & Salads": [("lemon_mint_m_blended", 5, "ساندويش مع ليمون ونعنع بارد"),
                            ("orange_juice_fresh_m_cold", 4, "ساندويش مع عصير طازج"),
                            ("iced_tea_peach_m_iced", 3, "ساندويش مع شاي مثلج"),
                            ("water_still_std_cold", 3, "مي مع الأكل")],
    "Hot Coffee": [("croissant_cheese_std_warm", 3, "القهوة الصبح مع كرواسون"), ("cookie_choc_chip_std_room", 3, "قهوة مع كوكيز"),
                   ("cheesecake_std_cold", 3, "قهوة مع تشيز كيك"), ("water_still_std_cold", 2, "مي مع القهوة")],
    "espresso_double_hot": [("water_still_std_cold", 5, "الإسبريسو بينقدم مع مي"), ("brownie_std_warm", 2, "إسبريسو مع براوني")],
    "turkish_coffee_std_hot": [("water_still_std_cold", 4, "القهوة التركية مع كاسة مي"), ("kunafa_nabulsia_std_warm", 3, "تركية وكنافة")],
    "arabic_coffee_std_hot": [("kunafa_nabulsia_std_warm", 4, "قهوة عربية وكنافة")],
    "Tea & Hot Drinks": [("croissant_zaatar_std_warm", 4, "شاي مع كرواسون زعتر"), ("chocolate_cake_std_room", 4, "شاي مع كيك"),
                         ("cheesecake_std_cold", 3, "شاي مع تشيز كيك")],
    "Iced Coffee": [("cookie_choc_chip_std_room", 4, "آيس كوفي مع كوكيز"), ("brownie_std_warm", 3, "آيس كوفي مع براوني")],
    "Blended & Frappe": [("brownie_std_warm", 3, "فرابيه مع براوني"), ("cookie_choc_chip_std_room", 3, "فرابيه مع كوكيز")],
    "Juices & Smoothies": [("turkey_cheese_sandwich_std_warm", 3, "عصير مع ساندويش"), ("muffin_chocolate_std_room", 2, "سموذي مع مفن")],
    "Kids Corner": [("cookie_choc_chip_std_room", 5, "للأطفال: كوكيز مع العصير"), ("muffin_chocolate_std_room", 4, "مفن للأطفال")],
}


def affinity_for(m):
    return AFFINITY.get(m["item_code"]) or AFFINITY.get(m.get("category_en")) or []


class Pairings:
    def __init__(self, path=None):
        self.path = Path(path or os.getenv("CAFE_PAIRINGS") or DATA / "order_pairings.json")
        self.lock = threading.Lock()
        self.items, self.pairs, self.orders = Counter(), Counter(), 0
        self.by_source = Counter()
        self.reasons = {}
        self.recent = []                    # last learned orders (not the seed): what the sheet shows as new rows
        self._dirty = 0
        self.load()

    # ------------------------------------------------------------ state
    def load(self):
        src = self.path if self.path.exists() else DATA / "order_pairings.json"     # start from the seed
        try:
            s = json.loads(src.read_text(encoding="utf-8"))
            self.items = Counter(s.get("items", {}))
            self.pairs = Counter({tuple(k.split("|")): v for k, v in s.get("pairs", {}).items()})
            self.orders = int(s.get("orders", 0))
            self.by_source = Counter(s.get("by_source", {}))
            self.reasons = s.get("reasons", {})
            self.recent = s.get("recent", [])[-500:]
        except (FileNotFoundError, ValueError):
            pass

    def save(self):
        with self.lock:
            s = {"orders": self.orders, "by_source": dict(self.by_source), "items": dict(self.items),
                 "pairs": {"|".join(k): v for k, v in self.pairs.items()}, "reasons": self.reasons, "recent": self.recent[-500:],
                 "saved_at": datetime.now().isoformat(timespec="seconds")}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(s, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.path)

    def seeded(self):
        return self.by_source.get("seed", 0) > 0

    # ------------------------------------------------------------ learning
    def learn(self, items, source="live", save_every=20, when=""):
        codes = sorted({i["item_code"] for i in items or []})
        if not codes:
            return
        with self.lock:
            if source != "seed":
                self.recent.append({"at": when or datetime.now().strftime("%Y-%m-%d %H:%M"), "source": source,
                                    "items": [{"item_code": i["item_code"], "qty": int(i.get("qty", 1))} for i in items]})
                self.recent = self.recent[-500:]
            self.orders += 1
            self.by_source[source] += 1
            for c in codes:
                self.items[c] += 1
            for a, b in combinations(codes, 2):
                self.pairs[(a, b)] += 1
            self._dirty += 1
            due = self._dirty >= save_every
            if due:
                self._dirty = 0
        if due:
            try:
                self.save()
            except OSError:
                pass

    def stats(self, a, b):
        with self.lock:
            na, nb = self.items.get(a, 0), self.items.get(b, 0)
            nab = self.pairs.get(tuple(sorted((a, b))), 0)
            n = max(1, self.orders)
        if not na or not nab:
            return 0.0, 0.0, nab
        conf = nab / na
        lift = conf / (nb / n) if nb else 0.0
        return conf, lift, nab

    def score(self, cart_codes, cand):
        """Best pairing of a candidate with anything in the cart: (score 0..1, Arabic reason)."""
        best, why = 0.0, ""
        for a in cart_codes:
            conf, lift, nab = self.stats(a, cand)
            if nab < 3 or lift < 1.05:
                continue
            s = conf * min(lift, 3) / 3
            if s > best:
                best = s
                why = self.reasons.get(f"{a}|{cand}") or ""
                why = (why + " · " if why else "") + f"{round(conf * 100)}% من اللي طلبوه أخذوا معه"
        return best, why

    def top(self, code, k=5, names=None):
        names = names or {}
        out = []
        for (a, b), nab in list(self.pairs.items()):
            if code not in (a, b):
                continue
            other = b if a == code else a
            conf, lift, _ = self.stats(code, other)
            out.append({"item_code": other, "name_ar": names.get(other, other), "together": nab,
                        "confidence_pct": round(conf * 100), "lift": round(lift, 2),
                        "reason_ar": self.reasons.get(f"{code}|{other}", "")})
        out.sort(key=lambda r: (-r["lift"] * r["confidence_pct"], -r["together"]))
        return out[:k]

    def summary(self, menu):
        names = {m["item_code"]: m.get("name_ar") or m["name_en"] for m in menu}
        rows = []
        for (a, b), nab in self.pairs.items():
            if nab < 3:
                continue
            c1, l1, _ = self.stats(a, b)
            c2, l2, _ = self.stats(b, a)
            x, y, conf, lift = (a, b, c1, l1) if c1 >= c2 else (b, a, c2, l2)
            if lift < 1.05:
                continue
            rows.append({"item": names.get(x, x), "item_code": x, "with": names.get(y, y), "with_code": y,
                         "together": nab, "confidence_pct": round(conf * 100), "lift": round(lift, 2),
                         "reason_ar": self.reasons.get(f"{x}|{y}", "")})
        rows.sort(key=lambda r: (-r["confidence_pct"] * min(r["lift"], 3), -r["together"]))
        return {"orders": self.orders, "by_source": dict(self.by_source), "pairs": rows[:40],
                "items_tracked": len(self.items)}


# ------------------------------------------------------------ seed scenarios (also used by the generator)
SEGMENT_HOURS = {"morning": [7, 8, 9, 10], "noon": [12, 13, 14], "afternoon": [15, 16, 17], "evening": [18, 19, 20, 21, 22]}
WEEKDAYS_AR = ["الإثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد"]
PERSONAS = [("regular", 1, "زبون عادي"), ("couple", 2, "ثنائي"), ("friends_group", 4, "أصحاب"),
            ("student_group", 3, "طلاب"), ("laptop_worker", 1, "شغل على اللابتوب"),
            ("family_nut_allergy", 4, "عيلة مع أطفال"), ("tourist", 2, "سياح")]


def build_scenarios(menu, n=500, seed=2026):
    """n realistic table orders: the base order from the sales mix, then what is usually added with it."""
    from . import sales_mix
    rng = random.Random(seed)
    by = {m["item_code"]: m for m in menu}
    rows = []
    for k in range(n):
        seg = rng.choices(list(SEGMENT_HOURS), weights=[30, 22, 23, 35])[0]
        hour = rng.choice(SEGMENT_HOURS[seg])
        wd = rng.randrange(7)
        pid, guests, pname = rng.choice(PERSONAS)
        guests = max(1, guests + rng.choice([-1, 0, 0, 1])) if guests > 1 else 1
        base = sales_mix.choose_order(rng, menu, guests, hour, wd, {"id": pid})
        codes = [i["item_code"] for i in base]
        added, why = None, ""
        for c in codes:
            for other, w, reason in affinity_for(by.get(c, {})):
                if other in by and other not in codes and rng.random() < w / 8:
                    added, why = other, reason
                    break
            if added:
                break
        items = base + ([{"item_code": added, "qty": 1}] if added else [])
        rows.append({"id": f"S{k + 1:03d}", "segment": seg, "hour": f"{hour:02d}:00", "weekday_ar": WEEKDAYS_AR[wd],
                     "persona": pid, "persona_ar": pname, "guests": guests,
                     "items": items, "items_ar": "، ".join(f"{i['qty']}× {by[i['item_code']].get('name_ar')}" for i in items),
                     "pair": added, "pair_ar": by[added].get("name_ar") if added else "", "pair_reason_ar": why,
                     "total_jod": round(sum(float(by[i['item_code']]["price_jod"]) * i["qty"] for i in items), 2)})
    return rows


def seed_store(store, menu, rows=None):
    rows = rows or build_scenarios(menu)
    by = {m["item_code"]: m for m in menu}
    for r in rows:
        store.learn(r["items"], "seed", save_every=10 ** 9)
    for m in menu:
        for other, w, reason in affinity_for(m):
            if other in by:
                store.reasons[f"{m['item_code']}|{other}"] = reason
                store.reasons.setdefault(f"{other}|{m['item_code']}", reason)
    store.save()
    return rows


def export_live_xlsx(store, menu, seed_path, out_path):
    """The scenarios sheet + the pairing table as it is now + the orders learned since the seed."""
    import openpyxl
    from openpyxl.styles import Font, PatternFill
    names = {m["item_code"]: m.get("name_ar") or m["name_en"] for m in menu}
    try:
        wb = openpyxl.load_workbook(seed_path)
    except FileNotFoundError:
        wb = openpyxl.Workbook()
        wb.active.title = "Order_Scenarios"
    for t in ("Pairings", "Learned_Orders"):
        if t in wb.sheetnames:
            del wb[t]
    head = PatternFill("solid", fgColor="3B2A1F")
    ws = wb.create_sheet("Pairings", 1)
    ws.sheet_view.rightToLeft = True
    ws.append(["الصنف", "بيزبط معه", "انطلبوا سوا", "نسبة %", "Lift", "السبب"])
    for p in store.summary(menu)["pairs"]:
        ws.append([p["item"], p["with"], p["together"], p["confidence_pct"], p["lift"], p["reason_ar"]])
    lo = wb.create_sheet("Learned_Orders", 2)
    lo.sheet_view.rightToLeft = True
    lo.append(["الوقت", "المصدر", "الطلب"])
    for r in store.recent:
        lo.append([r["at"], {"sim": "محاكاة", "live": "طلب حقيقي"}.get(r["source"], r["source"]),
                   "، ".join(f"{i['qty']}× {names.get(i['item_code'], i['item_code'])}" for i in r["items"])])
    for w in (ws, lo):
        for c in w[1]:
            c.font, c.fill = Font(bold=True, color="FFFFFF"), head
        for col, width in zip("ABCDEF", (26, 26, 60, 9, 8, 40)):
            w.column_dimensions[col].width = width
    wb.save(out_path)
