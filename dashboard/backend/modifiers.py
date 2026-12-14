"""Customising an item on the digital menu: size, milk, chocolate, sugar, ice, extras, "without ...".

The options come from the menu workbook (Modifiers sheet: milk alternatives, syrups, extras, with price and
allergens) plus a few rules a café applies to every menu (sizes, sugar level, ice, removable ingredients).
The server always prices the line itself (the phone's number is only a preview), changes the allergens
(almond milk: no Milk, but Tree nuts) and gives the recipe the pantry takes from the shelf.

Line in an order: {"item_code", "qty", "mods": ["size:L", "milk:milk_oat", "extra:extra_shot", "rm:mayonnaise"]}
"""
from collections import defaultdict

DRINKS = {"Hot Coffee", "Iced Coffee", "Blended & Frappe", "Tea & Hot Drinks", "Juices & Smoothies",
          "Cold Drinks & Refreshers"}
NO_SIZE = {"espresso_double_hot", "turkish_coffee_std_hot", "arabic_coffee_std_hot", "water_still_std_cold"}
SIZES = [("S", "صغير", -0.25, 0.8, -0.2), ("M", "وسط", 0.0, 1.0, 0.0), ("L", "كبير", 0.5, 1.3, 0.4)]
SUGAR_ARABIC = [("plain", "سادة"), ("medium", "وسط"), ("sweet", "حلوة")]
SUGAR_TEA = [("none", "بدون سكر"), ("normal", "سكر عادي"), ("stevia", "ستيفيا (بدون سكر)")]
ICE = [("normal", "ثلج عادي"), ("light", "ثلج خفيف"), ("none", "بدون ثلج")]
CHOC = [("dark", "دارك"), ("white", "وايت")]
SUGAR_PER = {"plain": 0.0, "medium": 1.0, "sweet": 1.8, "none": 0.0, "normal": 1.0, "stevia": 0.0}
COFFEE_EXTRAS = ["extra_shot", "decaf_shot", "syrup_vanilla", "syrup_caramel", "syrup_sf_vanilla", "syrup_pistachio",
                 "syrup_toffee_nut"]
CREAMY_EXTRAS = ["whipped_cream", "caramel_sauce"]
DESSERT_EXTRAS = [("ice_cream", "سكوب بوظة فانيلا", 0.75, "ice_cream_vanilla", 0.06, ["Milk"], 0),
                  ("choc_sauce", "صوص شوكولاتة زيادة", 0.3, "chocolate_sauce", 0.02, ["Milk", "Soy"], 0)]
SANDWICH_EXTRAS = [("extra_cheese", "جبنة زيادة", 0.5, "cheddar_slices", 0.03, ["Milk"], 1)]
REMOVABLE = {"mayonnaise": "بدون مايونيز", "salad_veg_mix": "بدون خضار", "cheddar_slices": "بدون جبنة شيدر",
             "eggs": "بدون بيض", "whipping_cream": "بدون كريمة", "chocolate_sauce": "بدون صوص",
             "pistachio_ground": "بدون فستق", "mint_fresh": "بدون نعنع"}
# what a preference means for the guest's filters on the menu
PREFS = {"no_sugar": "بدون سكر مضاف", "lactose_free": "خالي اللاكتوز", "vegan": "نباتي"}


class Modifiers:
    def __init__(self, data, pantry=None):
        self.data, self.pantry = data, pantry

    # ------------------------------------------------------------ catalogue
    def _sheet(self):
        try:
            return {m["mod_code"]: m for m in self.data.get_modifiers()}
        except Exception:
            return {}

    def _recipe(self, code):
        if self.pantry:
            return list(self.pantry.recipes.get(code, []))
        return []

    def _have(self, ing, need):
        if not self.pantry or not ing or ing not in self.pantry.ing:
            return True
        try:
            return self.pantry.on_hand(ing) >= need
        except Exception:
            return True

    def groups(self, m):
        """Option groups for one menu item: [{key, label_ar, kind single|multi, options:[{id, label_ar, price,
        allergens_add, allergens_remove, ing, qty, swap, available, default, note_ar}]}]."""
        code, cat = m["item_code"], m.get("category_en")
        sheet = self._sheet()
        recipe = self._recipe(code)
        ings = {i for i, _ in recipe}
        out = []
        if cat in DRINKS and code not in NO_SIZE:
            out.append({"key": "size", "label_ar": "الحجم", "kind": "single", "options": [
                {"id": k, "label_ar": a, "price": p, "factor": f, "prep": t, "default": k == "M", "available": True}
                for k, a, p, f, t in SIZES]})
        milk_q = next((q for i, q in recipe if i == "milk_full_fat"), 0)
        if str(m.get("milk_options") or "").lower() == "yes" or (milk_q and cat in DRINKS):
            opts = []
            for mc, r in sheet.items():
                if r.get("type") != "Milk":
                    continue
                ing = "milk_full_fat" if mc == "milk_full_fat" else _milk_ing(mc)
                if self.pantry and ing not in self.pantry.ing:
                    continue
                al = r.get("allergens") or []
                opts.append({"id": mc, "label_ar": r["name_ar"], "price": r["extra_price_jod"], "ing": ing,
                             "swap": "milk_full_fat", "allergens_add": [a for a in al if a != "Milk"],
                             "allergens_remove": [] if "Milk" in al else ["Milk"],
                             "dairy_free": "Milk" not in al, "lactose_free": mc != "milk_full_fat" and mc != "milk_skimmed",
                             "available": self._have(ing, milk_q or 0.2), "default": mc == "milk_full_fat",
                             "note_ar": r.get("dietary_notes") or ""})
            if len(opts) > 1:
                out.append({"key": "milk", "label_ar": "نوع الحليب", "kind": "single", "options": opts})
        if "(dark / white)" in (m.get("name_en") or ""):
            out.append({"key": "choc", "label_ar": "الشوكولاتة", "kind": "single", "options": [
                {"id": k, "label_ar": a, "price": 0, "default": k == "dark", "available": True} for k, a in CHOC]})
        if code in ("turkish_coffee_std_hot", "arabic_coffee_std_hot"):
            out.append({"key": "sugar", "label_ar": "السكر", "kind": "single", "options": [
                {"id": k, "label_ar": a, "price": 0, "default": k == "medium", "available": True,
                 "no_sugar": k == "plain"} for k, a in SUGAR_ARABIC]})
        elif cat == "Tea & Hot Drinks" or (cat in ("Hot Coffee", "Iced Coffee") and code not in ("mocha_m_hot", "hot_chocolate_m_hot")):
            out.append({"key": "sugar", "label_ar": "السكر", "kind": "single", "options": [
                {"id": k, "label_ar": a, "price": 0, "default": k == "none", "available": True,
                 "no_sugar": k != "normal"} for k, a in SUGAR_TEA]})
        if m.get("temp") in ("iced", "blended") or cat == "Iced Coffee":
            out.append({"key": "ice", "label_ar": "الثلج", "kind": "single", "options": [
                {"id": k, "label_ar": a, "price": 0, "default": k == "normal", "available": True} for k, a in ICE]})
        extras = []
        if cat in ("Hot Coffee", "Iced Coffee", "Blended & Frappe") and "espresso_beans" in ings:
            extras += [x for x in COFFEE_EXTRAS if x in sheet]
        if cat in ("Hot Coffee", "Blended & Frappe") and ("milk_full_fat" in ings or "frappe_base" in ings):
            extras += [x for x in CREAMY_EXTRAS if x in sheet]
        ex = []
        for x in extras:
            r = sheet[x]
            ing = {"extra_shot": "espresso_beans", "whipped_cream": "whipping_cream",
                   "caramel_sauce": "caramel_sauce"}.get(x)
            qty = {"extra_shot": 0.009, "whipped_cream": 0.02, "caramel_sauce": 0.03}.get(x, 0)
            if ing and self.pantry and ing not in self.pantry.ing:
                continue
            ex.append({"id": x, "label_ar": r["name_ar"], "price": r["extra_price_jod"], "ing": ing, "qty": qty,
                       "prep": r.get("extra_prep_min") or 0, "allergens_add": r.get("allergens") or [],
                       "available": self._have(ing, qty), "no_sugar_bad": x.startswith("syrup_") and x != "syrup_sf_vanilla"
                       or x in ("whipped_cream", "caramel_sauce")})
        if cat in ("Cakes & Desserts", "Pastries & Sweets") and code not in ("cookie_choc_chip_std_room",
                                                                              "croissant_zaatar_std_warm", "croissant_cheese_std_warm"):
            for k, a, p, ing, q, al, t in DESSERT_EXTRAS:
                if not self.pantry or ing in self.pantry.ing:
                    ex.append({"id": k, "label_ar": a, "price": p, "ing": ing, "qty": q, "prep": t,
                               "allergens_add": al, "available": self._have(ing, q), "no_sugar_bad": True})
        if cat == "Sandwiches & Salads":
            for k, a, p, ing, q, al, t in SANDWICH_EXTRAS:
                if not self.pantry or ing in self.pantry.ing:
                    ex.append({"id": k, "label_ar": a, "price": p, "ing": ing, "qty": q, "prep": t,
                               "allergens_add": al, "available": self._have(ing, q)})
        if ex:
            out.append({"key": "extra", "label_ar": "إضافات", "kind": "multi", "options": ex})
        rm = [{"id": i, "label_ar": REMOVABLE[i], "price": 0, "available": True} for i, _ in recipe
              if i in REMOVABLE and len(recipe) > 1]
        if rm:
            out.append({"key": "rm", "label_ar": "بدون", "kind": "multi", "options": rm})
        return out

    # ------------------------------------------------------------ one line
    def price_line(self, m, mods):
        """-> {unit_price, mods (clean ids), mods_ar, allergens, recipe [(ing, qty)], prep_extra}.
        Unknown or sold-out options raise ValueError (the phone shows the reason)."""
        groups = {g["key"]: g for g in self.groups(m)}
        base = float(m.get("offer_price_jod") if m.get("offer_pct") else m.get("price_jod") or 0)
        chosen = defaultdict(list)
        for raw in mods or []:
            key, _, oid = str(raw).partition(":")
            g = groups.get(key)
            opt = next((o for o in g["options"] if o["id"] == oid), None) if g else None
            if not opt:
                raise ValueError(f"خيار مش متاح لـ {m.get('name_ar') or m['name_en']}: {raw}")
            if not opt.get("available", True):
                raise ValueError(f"{opt['label_ar']} خلص حالياً")
            if g["kind"] == "single":
                chosen[key] = [opt]
            elif opt not in chosen[key]:
                chosen[key].append(opt)
        price, prep, labels = base, 0.0, []
        allergens = set(m.get("allergens") or [])
        recipe = defaultdict(float)
        for i, q in self._recipe(m["item_code"]):
            recipe[i] += q
        factor = 1.0
        for key, opts in chosen.items():
            for o in opts:
                if o.get("default") and key != "size":
                    continue                     # the usual choice: not printed, no change
                price += float(o.get("price") or 0)
                prep += float(o.get("prep") or 0)
                if key == "size":
                    factor = o.get("factor", 1.0)
                    if o["id"] != "M":
                        labels.append(o["label_ar"])
                    continue
                labels.append(o["label_ar"])
                allergens -= set(o.get("allergens_remove") or [])
                allergens |= set(o.get("allergens_add") or [])
                if o.get("swap") and o.get("ing") and o["swap"] in recipe:
                    recipe[o["ing"]] += recipe.pop(o["swap"])
                elif key == "extra" and o.get("ing"):
                    recipe[o["ing"]] += float(o.get("qty") or 0)
                elif key == "rm":
                    recipe.pop(o["id"], None)
                elif key == "sugar" and "sugar_white" in recipe:
                    recipe["sugar_white"] *= SUGAR_PER.get(o["id"], 1.0)
        if "milk" in chosen and not chosen["milk"][0].get("default"):
            pass
        rec = [(i, round(q * factor, 4)) for i, q in recipe.items() if q > 0]
        return {"unit_price": round(price, 3), "mods": [f"{k}:{o['id']}" for k, os_ in chosen.items() for o in os_],
                "mods_ar": "، ".join(labels), "allergens": sorted(allergens), "recipe": rec, "prep_extra": round(prep, 2)}

    # ------------------------------------------------------------ the guest page
    def menu_options(self, menu):
        """item_code -> groups, plus prep range and which preferences each item can meet."""
        out = {}
        for m in menu:
            gs = self.groups(m)
            milk = next((g for g in gs if g["key"] == "milk"), None)
            out[m["item_code"]] = {"groups": gs, "milk_swap": bool(milk),
                                   "dairy_free_possible": bool(milk and any(o.get("dairy_free") and o["available"]
                                                                             for o in milk["options"]))}
        return out


def _milk_ing(mod_code):
    return {"milk_skimmed": "milk_skimmed", "milk_lactose_free": "milk_lactose_free", "milk_almond": "almond_milk",
            "milk_hazelnut": "hazelnut_milk", "milk_oat": "oat_milk", "milk_soy": "soy_milk",
            "milk_coconut": "coconut_milk"}.get(mod_code, mod_code)
