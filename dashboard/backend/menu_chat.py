"""The guest's menu assistant on the table page: "بدي إشي فيه شوكولاتة", "شو في بارد وبدون حليب؟".

The answer always comes from the café's own menu: a small keyword engine (Arabic + English) reads what the guest
wants (taste, hot/cold, food or drink, allergies, sugar, caffeine, budget, kids) and scores every menu item with
its ingredients and options (a mocha can be made with almond milk, a cheesecake can get chocolate sauce).
Items that are out, or that the guest is allergic to and cannot be adapted, are never offered.
If GEMINI_API_KEY / XAI_API_KEY is set, the reply text is written by that chat model, but only about the
items the engine picked (it cannot invent dishes or prices). Without a key the engine writes the reply itself.
"""
import json
import os
import re

from . import menu_match
from .voice import _post_json, chat_provider

# word -> (kind, value). kind: want (taste/ingredient), temp, cat, avoid (allergen), pref
LEX = [
    (r"شوكولا|شوكلا|شوكولات|كاكاو|chocolate|choco|cocoa|موكا|mocha|نوتيلا", "want", "chocolate"),
    (r"قهو|كوفي|coffee|اسبريسو|إسبريسو|espresso|كافيين|caffeine", "want", "coffee"),
    (r"شاي|tea", "want", "tea"),
    (r"فراول|strawberr", "want", "strawberry"),
    (r"برتقال|orange", "want", "orange"),
    (r"ليمون|نعنع|lemon|mint", "want", "lemon"),
    (r"فستق|pistachio", "want", "pistachio"),
    (r"كراميل|caramel", "want", "caramel"),
    (r"فانيلا|vanilla", "want", "vanilla"),
    (r"جبن|جبنة|cheese|حلوم|halloumi", "want", "cheese"),
    (r"كنافة|كنافه|kunafa|knafeh", "want", "kunafa"),
    (r"فواكه|فاكهة|fruit|عصير|juice|سموذي|smoothie", "want", "fruit"),
    (r"زعتر|zaatar", "want", "zaatar"),
    (r"حلو|حلى|حلويات|سكري|dessert|sweet|كيك|cake", "cat", "sweet"),
    (r"اكل|أكل|جوعان|جوعانة|جوعانين|ساندويش|سندويش|sandwich|فطور|breakfast|غدا|وجبة|food|hungry", "cat", "food"),
    (r"مشروب|اشرب|أشرب|drink", "cat", "drink"),
    (r"بارد|ساقع|مثلج|ثلج|cold|iced|ice", "temp", "cold"),
    (r"سخن|ساخن|دافي|hot|warm", "temp", "hot"),
    (r"اطفال|أطفال|طفل|ولد|بنت|kids|child", "pref", "kids"),
    (r"بدون سكر|سكر قليل|دايت|سكري|ريجيم|sugar.?free|no sugar|diet", "pref", "no_sugar"),
    (r"بدون كافيين|ما بدي كافيين|decaf|no caffeine", "pref", "no_caffeine"),
    (r"نباتي|vegan", "pref", "vegan"),
    (r"رخيص|ارخص|أرخص|سعر قليل|cheap|budget", "pref", "cheap"),
    (r"خفيف|light|snack|سناك", "pref", "light"),
    (r"شو بتنصح|انصحني|اقترح|ترشح|recommend|best|الأشهر|الاشهر|مشهور", "pref", "popular"),
]
AVOID = [
    (r"(حساسي[هة]|ما بقدر|بدون|ما بدي|no|without|allerg)[^.،,]{0,25}(حليب|ألبان|البان|لاكتوز|dairy|milk|lactose)", "Milk"),
    (r"(حساسي[هة]|ما بقدر|بدون|ما بدي|no|without|allerg)[^.،,]{0,25}(جلوتين|غلوتين|قمح|gluten)", "Gluten"),
    (r"(حساسي[هة]|ما بقدر|بدون|ما بدي|no|without|allerg)[^.،,]{0,25}(مكسرات|لوز|جوز|nuts?)", "Tree nuts"),
    (r"(حساسي[هة]|ما بقدر|بدون|ما بدي|no|without|allerg)[^.،,]{0,25}(بيض|eggs?)", "Eggs"),
    (r"(حساسي[هة]|ما بقدر|بدون|ما بدي|no|without|allerg)[^.،,]{0,25}(صويا|soy)", "Soy"),
    (r"(حساسي[هة]|ما بقدر|بدون|ما بدي|no|without|allerg)[^.،,]{0,25}(سمسم|sesame)", "Sesame"),
]
WANT_WORDS = {
    "chocolate": ["chocolate", "cocoa", "mocha", "brownie", "شوكولات", "كاكاو", "موكا", "براوني"],
    "coffee": ["espresso", "coffee", "إسبريسو", "قهوة", "latte", "cappuccino", "americano"],
    "tea": ["tea", "شاي"], "strawberry": ["strawberr", "فراول"], "orange": ["orange", "برتقال"],
    "lemon": ["lemon", "mint", "ليمون", "نعنع"], "pistachio": ["pistachio", "فستق"], "caramel": ["caramel", "كراميل"],
    "vanilla": ["vanilla", "فانيلا"], "cheese": ["cheese", "halloumi", "جبن", "حلوم"], "kunafa": ["kunafa", "كنافة"],
    "fruit": ["juice", "smoothie", "strawberr", "orange", "lemon", "عصير", "فواكه"], "zaatar": ["zaatar", "زعتر"],
}
WANT_AR = {"chocolate": "الشوكولاتة", "coffee": "القهوة", "tea": "الشاي", "strawberry": "الفراولة", "orange": "البرتقال",
           "lemon": "الليمون والنعنع", "pistachio": "الفستق", "caramel": "الكراميل", "vanilla": "الفانيلا",
           "cheese": "الجبنة", "kunafa": "الكنافة", "fruit": "الفواكه", "zaatar": "الزعتر"}
SWEET_CATS = {"Cakes & Desserts", "Pastries & Sweets"}
FOOD_CATS = {"Sandwiches & Salads", "Pastries & Sweets", "Cakes & Desserts"}
COLD_TEMPS = {"iced", "cold", "blended"}
EXTRA_GIVES = {"syrup_caramel": "caramel", "caramel_sauce": "caramel", "syrup_vanilla": "vanilla",
               "syrup_sf_vanilla": "vanilla", "syrup_pistachio": "pistachio", "choc_sauce": "chocolate",
               "ice_cream": "vanilla"}


NOT_WORDS = {"بدون", "بلا", "غير", "مش", "without", "no", "not"}
NOT_PAIRS = {("ما", "بدي"), ("ما", "بحب"), ("من", "غير"), ("ما", "فيه"), ("ما", "فيها"), ("don't", "want"), ("dont", "want")}
FILLERS = {"اي", "أي", "اشي", "إشي", "شي", "فيه", "فيها", "في", "any", "with", "و", "ولا", "او", "أو", "or", "and"}


def _negated(t):
    """What the guest does NOT want: "بدون قهوة", "ما بدي إشي فيه شوكولاتة" -> ({"coffee"}, the text without it,
    the single words that followed a "no", e.g. a product name: "ما بدي لاتيه")."""
    words, out, drop, after = t.split(), set(), set(), []
    for i, w in enumerate(words):
        k = i + 2 if tuple(words[i:i + 2]) in NOT_PAIRS else i + 1 if w in NOT_WORDS else None
        if k is None:
            continue
        first = True
        while k < len(words):
            if words[k] in FILLERS:
                k += 1
                continue
            hit = {val for rx, kind, val in LEX if kind == "want" and re.search(rx, words[k])}
            if first:
                after.append(words[k])
            if not hit:
                break
            if not re.search("كافيين|caffeine", words[k]):      # no caffeine is not "no coffee": decaf is fine
                out |= hit
            drop.add(k)
            first = False
            k += 1
    return out, " ".join(w for i, w in enumerate(words) if i not in drop), after


def understand(text):
    t = (text or "").lower()
    q = {"want": set(), "cat": set(), "temp": set(), "pref": set(), "avoid": set()}
    q["without"], wanted, _ = _negated(t)
    for rx, allergen in AVOID:
        if re.search(rx, t):
            q["avoid"].add(allergen)
    t_clean = wanted
    for rx, _ in AVOID:
        t_clean = re.sub(rx, " ", t_clean)
    for rx, kind, val in LEX:
        if re.search(rx, t_clean if kind == "want" else t):
            q[kind].add(val)
    if "no_sugar" in q["pref"]:
        q["cat"].discard("sweet")
    return q


def _text(m):
    return " ".join(str(m.get(k) or "") for k in ("name_en", "name_ar", "main_ingredients_en", "main_ingredients_ar",
                                                  "category_en", "category_ar")).lower()


def _rejected(text, menu):
    """Products the guest turns down: "ما بدي لاتيه", "غير اللاتيه", "ليش مقترحلي لاتيه؟"."""
    parts = _negated((text or "").lower())[2] + re.findall(r"(?:ليش|لماذا|why)\s+([^.،,؟?]{1,60})", (text or "").lower())
    return {i["item_code"] for p in parts for i in menu_match.find(p, menu)["items"]}


def _has(m, wants):
    txt = " ".join(str(m.get(k) or "") for k in ("name_en", "name_ar", "main_ingredients_en", "main_ingredients_ar")).lower()
    return any(k in txt for w in wants for k in WANT_WORDS[w])


def allowed(m, q, options):
    """May this item be offered to this guest at all (allergies, "without coffee", vegan, sugar, caffeine)?"""
    if _has(m, q.get("without") or ()):
        return False
    groups = {g["key"]: g for g in (options.get(m["item_code"]) or {}).get("groups", [])}
    allergens = set(m.get("allergens") or [])
    milks = [o for o in (groups.get("milk") or {}).get("options", []) if o.get("dairy_free") and o.get("available")
             and not (set(o.get("allergens_add") or []) & q["avoid"])]
    bad = allergens & q["avoid"]
    if bad and not (bad == {"Milk"} and milks):
        return False
    if "vegan" in q["pref"] and "Vegan" not in (m.get("dietary_tags") or []) and not (milks and allergens <= {"Milk"}):
        return False
    if "no_sugar" in q["pref"]:
        txt = _text(m)
        if m.get("category_en") in SWEET_CATS or "chocolate" in txt or "smoothie" in txt or "juice" in txt.split():
            return False
    if "no_caffeine" in q["pref"] and m.get("caffeine") == "Yes" and not any(
            o["id"] == "decaf_shot" for o in (groups.get("extra") or {}).get("options", [])):
        return False
    return True


def cards_for(codes, q, menu, options, blocked=(), price_line=None, limit=4):
    """The cards under the reply: exactly the products the reply recommends, adapted to the guest's allergies."""
    out = []
    keep = {**q, "want": set(), "cat": set(), "temp": set()}
    keep["pref"] = q["pref"] & {"no_sugar", "no_caffeine", "vegan"}
    for code in dict.fromkeys(codes):
        m = next((x for x in menu if x["item_code"] == code), None)
        if m and allowed(m, q, options):
            out += _pick(keep, [m], options, blocked, [code], [], {}, 1, price_line)
    return out[:limit]


def suggest(text, menu, options, blocked=(), popular=None, limit=4, price_line=None, history=()):
    """-> (query, [{item_code, name_ar, price_jod, reason_ar, mods:[...]}])
    history: what the guest wrote before in this chat; an allergy or a "without coffee" said there still counts."""
    q = understand(text)
    rejected = _rejected(text, menu)
    # the guest named products ("بدي لاتيه"): answer about those, not about the most popular ones
    named = [i["item_code"] for i in menu_match.find(text, menu)["items"] if i["item_code"] not in rejected]
    for old in history:
        o = understand(old)
        q["avoid"] |= o["avoid"]
        q["without"] |= o["without"] - q["want"]
        if not named:
            rejected |= _rejected(old, menu)
    if named:                                   # asking for a latte by name takes back an earlier "without coffee"
        q["without"] = understand(text)["without"]
    menu = [m for m in menu if m["item_code"] not in rejected and not _has(m, q["without"])]
    return q, _pick(q, menu, options, blocked, named, named, popular, limit, price_line)


def _pick(q, menu, options, blocked, named, asked, popular, limit, price_line):
    """Scores the menu for the query and returns the best cards."""
    gone = [m for m in menu if m["item_code"] in named and (m.get("stock_status") == "OUT" or m["item_code"] in blocked)]
    left = [c for c in named if c not in [m["item_code"] for m in gone]]
    if asked:
        q["sold_out"] = {m.get("name_ar") or m["name_en"] for m in gone}
    near = {m.get("category_en") for m in gone}
    popular = popular or {}
    out = []
    for m in menu:
        code = m["item_code"]
        if m.get("stock_status") == "OUT" or code in blocked or (code.startswith("water_") and code not in named):
            continue
        if (left and code not in left) or (gone and not left and m.get("category_en") not in near):
            continue
        txt, cat, temp = _text(m), m.get("category_en"), m.get("temp")
        groups = (options.get(code) or {}).get("groups", [])
        opts = {g["key"]: g for g in groups}
        score, why, mods = 0.0, [], []
        for w in q["want"]:
            if any(k in txt for k in WANT_WORDS[w]):
                score += 3
                why.append(f"فيه {WANT_AR[w]}")
            else:
                ex = next((o for o in (opts.get("extra") or {}).get("options", [])
                           if EXTRA_GIVES.get(o["id"]) == w and o.get("available", True)), None)
                if ex:
                    score += 1.6
                    why.append(f"بنضيفلك {ex['label_ar']}")
                    mods.append(f"extra:{ex['id']}")
        if named:
            score += 20
        if q["want"] and score == 0:
            continue
        if "sweet" in q["cat"]:
            score += 2 if cat in SWEET_CATS else (0.5 if "chocolate" in txt or "mocha" in txt else -3)
        if "food" in q["cat"]:
            score += 2 if cat in FOOD_CATS else -3
        if "drink" in q["cat"]:
            score += 1.5 if cat not in FOOD_CATS else -3
        if "cold" in q["temp"]:
            score += 1.5 if temp in COLD_TEMPS else -2.5
        if "hot" in q["temp"]:
            score += 1.5 if temp in ("hot", "warm") else -2.5
        # allergies: adapt the milk when the item allows it, else leave the item out
        allergens = set(m.get("allergens") or [])
        bad = allergens & q["avoid"]
        if "Milk" in bad and opts.get("milk"):
            alt = next((o for o in opts["milk"]["options"] if o.get("dairy_free") and o.get("available")
                        and not (set(o.get("allergens_add") or []) & q["avoid"])), None)
            if alt and not (bad - {"Milk"}):
                mods.append(f"milk:{alt['id']}")
                why.append(f"منعملها بـ{alt['label_ar']} بدل الحليب")
                bad = bad - {"Milk"}
        if bad:
            continue
        if q["avoid"]:
            score += 0.3
        if "vegan" in q["pref"]:
            if "Vegan" in (m.get("dietary_tags") or []):
                score += 1
            elif opts.get("milk") and allergens <= {"Milk"}:
                alt = next((o for o in opts["milk"]["options"] if o.get("dairy_free") and o.get("available")), None)
                if alt:
                    mods.append(f"milk:{alt['id']}")
                    why.append(f"نباتي مع {alt['label_ar']}")
            else:
                continue
        if "no_sugar" in q["pref"]:
            if cat in SWEET_CATS or "chocolate" in txt or "smoothie" in txt or "juice" in txt.split():
                continue
            sug = opts.get("sugar")
            if sug:
                o = next((o for o in sug["options"] if o.get("no_sugar")), None)
                if o:
                    mods.append(f"sugar:{o['id']}")
                    why.append(o["label_ar"])
            score += 0.5
        if "no_caffeine" in q["pref"]:
            if m.get("caffeine") == "Yes":
                dec = next((o for o in (opts.get("extra") or {}).get("options", []) if o["id"] == "decaf_shot"), None)
                if not dec:
                    continue
                mods.append("extra:decaf_shot")
                why.append("بشوت بدون كافيين")
        if "kids" in q["pref"]:
            score += 2 if cat == "Kids Corner" or "Kids" in str(m.get("age_group")) else (-1 if m.get("caffeine") == "Yes" else 0)
        if "cheap" in q["pref"]:
            score += max(0.0, 3 - float(m.get("price_jod") or 3))
        if "light" in q["pref"]:
            score += 1 if cat in ("Pastries & Sweets",) or float(m.get("price_jod") or 9) <= 2 else -0.5
        score += min(1.5, popular.get(code, 0) / 40.0) if ("popular" in q["pref"] or not q["want"]) else 0
        if not any(q.values()):
            score += popular.get(code, 0) / 50.0
        if score <= 0 and any(q[k] for k in ("want", "cat", "temp")):
            continue
        price = float(m.get("offer_price_jod") if m.get("offer_pct") else m.get("price_jod") or 0)
        out.append({"item_code": code, "name_ar": m.get("name_ar") or m.get("name_en"), "price_jod": price,
                    "score": round(score, 2), "reason_ar": "، ".join(dict.fromkeys(why)) or _why_default(m),
                    "mods": list(dict.fromkeys(mods)), "prep": f"{m.get('prep_min')}-{m.get('prep_max')} د"})
    out.sort(key=lambda x: -x["score"])
    if not q["cat"] and not named:        # a mix of drinks and food unless the guest asked for one kind
        menu_cat = {m["item_code"]: m.get("category_en") for m in menu}
        drinks = [o for o in out if menu_cat[o["item_code"]] not in FOOD_CATS]
        food = [o for o in out if menu_cat[o["item_code"]] in FOOD_CATS]
        if drinks and food:
            k = max(1, limit // 2)
            out = sorted(drinks[:limit - min(k, len(food))] + food[:k], key=lambda x: -x["score"])
    out = out[:limit]
    if price_line:
        by = {m["item_code"]: m for m in menu}
        for o in out:
            if o["mods"]:
                try:
                    o["price_jod"] = price_line(by[o["item_code"]], o["mods"])["unit_price"]
                except ValueError:
                    o["mods"] = []
    return out


def _why_default(m):
    ing = (m.get("main_ingredients_ar") or "").split("،")[:3]
    return "، ".join(i.strip() for i in ing if i.strip())


def own_reply(q, items):
    if not items:
        if q["avoid"]:
            return "للأسف ما لقيت صنف بيناسب طلبك مع الحساسية اللي ذكرتها. الموظف بقدر يساعدك أكثر، اضغط «استدعاء النادل»."
        return "ما لقيت إشي بيطابق طلبك بالمنيو حالياً. جرّب تحكيلي بطريقة ثانية، مثلاً: «بدي إشي بارد بالفراولة»."
    head = "أكيد! "
    if q.get("sold_out"):
        head = "للأسف " + " و".join(sorted(q["sold_out"])) + " نافد هلأ. هاي أقرب بدائل:"
    elif q["want"]:
        head += "هدول الأصناف فيها " + " و".join(WANT_AR[w] for w in q["want"]) + ":"
    elif q["cat"] or q["temp"]:
        head += "هاي اختياراتي إلك:"
    else:
        head += "هدول أكثر إشي بطلبوه الناس عنا هالوقت:"
    lines = [f"• {i['name_ar']} ({i['price_jod']:.2f} د.أ)" + (f": {i['reason_ar']}" if i["reason_ar"] else "") for i in items]
    tail = []
    if q.get("without"):
        tail.append("✓ وكلها بدون " + " وبدون ".join(WANT_AR[w][2:] for w in sorted(q["without"])) + ".")
    if q["avoid"]:
        tail.append("✓ استبعدت كل إشي فيه " + "، ".join(AR_ALLERGEN.get(a, a) for a in q["avoid"]) + ".")
    return "\n".join([head] + lines + tail + ["اضغط «أضف» وبتقدر تعدّل التفاصيل قبل ما تأكد."])


AR_ALLERGEN = {"Milk": "حليب", "Gluten": "جلوتين", "Tree nuts": "مكسرات", "Eggs": "بيض", "Soy": "صويا", "Sesame": "سمسم"}

SMALL_TALK = [
    (r"(^|\s)(مرحبا|مرحبتين|هلا|اهلين|أهلين|السلام عليكم|صباح الخير|مسا الخير|مساء الخير|hi|hello|hey)(\s|$|[!؟?.])", "hello"),
    (r"(شكرا|شكراً|يسلمو|تسلم|يعطيك العافية|ممنون|thanks|thank you)", "thanks"),
    (r"(كيفك|كيف حالك|شو اخبارك|how are you)", "how"),
    (r"(مين انت|مين إنت|شو انت|انت بوت|who are you)", "who"),
    (r"(باي|مع السلامة|سلام|bye)$", "bye"),
]
SMALL_AR = {"hello": "أهلين وسهلين! 😊 أنا مساعد المنيو. احكيلي شو جاي عبالك: إشي سخن، بارد، حلو، أو أكلة خفيفة؟",
            "thanks": "العفو، صحتين وعافية! إذا بدك إشي ثاني أنا هون.",
            "how": "تمام الحمدلله، وإنت؟ جاي عبالك قهوة ولا إشي بارد اليوم؟",
            "who": "أنا مساعد منيو الكافيه: بقترحلك من المنيو حسب ذوقك وحساسيتك، وبجاوبك عن الدوام والحجز والواي فاي.",
            "bye": "مع السلامة، نورتنا! 👋"}


def small_talk(text):
    t = (text or "").strip().lower()
    for rx, k in SMALL_TALK:
        if re.search(rx, t):
            return k
    return None


SYSTEM = ("إنت مساعد منيو بكافيه بالأردن، بتحكي باللهجة الأردنية بجمل قصيرة ولطيفة. "
          "مسموح تحكي بس عن الأصناف الموجودة بقائمة «المقترح» تحت وبأسعارها نفسها، وما تخترع أصناف ولا أسعار ولا مكونات. "
          "اذكر سبب كل اقتراح بكلمتين. إذا القائمة فاضية قول بلطف إنه ما في صنف بيطابق طلبه بالزبط هلأ، واقترح يغيّر طلبه شوي أو يسأل الموظف، وما تذكر كلمة «قائمة» ولا «المقترح». لا تزيد عن 70 كلمة.")


INFO_SYSTEM = ("إنت موظف استقبال بكافيه بالأردن، بتحكي باللهجة الأردنية بجمل قصيرة ولطيفة. "
               "جاوب سؤال الزبون بس من «معلومات_الكافيه» تحت، وما تخترع مواعيد ولا أرقام ولا خدمات مش مكتوبة. "
               "إذا المعلومة مش موجودة قول إنه الموظف بيساعده. لا تزيد عن 50 كلمة.")


def llm_info(message, fact, facts):
    """A café question (hours, peak times, booking...): Gemini/Grok only rephrases the café's own facts."""
    ctx = json.dumps({"الجواب_الأقرب": fact["ar"], "معلومات_الكافيه": [f["ar"] for f in facts]}, ensure_ascii=False)
    return _ask(INFO_SYSTEM + "\n" + ctx, message, 200)


CHAT_SYSTEM = ("إنت مساعد منيو ودود بكافيه بالأردن، بتحكي باللهجة الأردنية بجمل قصيرة وطبيعية مثل نادل لطيف. "
               "بتكمّل المحادثة حسب «المحادثة_السابقة». بتقترح بس من «المقترح» أو «المنيو_المتوفر» وبنفس الأسماء والأسعار، "
               "وما بتخترع أصناف ولا أسعار ولا مكونات ولا معلومات عن الكافيه مش مكتوبة. احترم «حساسية_الزبون» دايماً. "
               "إذا السؤال عن الكافيه (دوام، حجز، واي فاي...) جاوب من «معلومات_الكافيه». "
               "إذا في أصناف بـ«طلبها_وهي_نافدة» احكيله إنها نافدة هلأ واقترح من «المقترح». "
               "إذا ما في إشي بيناسب قول هيك بلطف واقترح بديل قريب. لا تكتب قوائم طويلة: جملة أو جملتين وبالكثير 3 أصناف. "
               "إذا الزبون بيعترض أو بيقول ما بدي إشي معيّن، لا تقترحه مرة ثانية. "
               "بطاقات الأصناف اللي بتقترحها بتطلع للزبون تحت ردك مع زر «أضف»، فلا تعيد كل التفاصيل، بس لازم تذكر اسم كل صنف بتقترحه. "
               "بآخر الرد دايماً حط سطر لحاله بهالشكل: [[اسم الصنف|اسم الصنف]] وفيه بس الأصناف اللي اقترحتها بردك، "
               "بنفس أسمائها بالمنيو حرفياً، بدون أي صنف رفضه الزبون أو نافد. إذا ما اقترحت إشي اكتب [[]].")
TAG = re.compile(r"\[\[(.*?)(?:\]\]|\]?$)", re.S)


def read_reply(reply, menu):
    """The model's answer -> (the text for the guest, the item codes it recommends; None = it did not say)."""
    tags = TAG.findall(reply)
    text = TAG.sub("", reply).strip()
    exact = {" ".join(menu_match.norm(m[k])): m["item_code"] for m in menu for k in ("name_en", "name_ar") if m.get(k)}
    codes = []
    for name in re.split(r"[|\n]", "|".join(tags)):
        code = exact.get(" ".join(menu_match.norm(name)))
        codes += [code] if code else [i["item_code"] for i in menu_match.find(name, menu)["items"]]
    words = menu_match.norm(text)
    said = [m["item_code"] for m in menu if m["item_code"] in codes and any(
        menu_match._locate(words, menu_match.norm(n)) for n in [m.get("name_ar"), m.get("name_en"),
                                                                *menu_match.ALIASES.get(m["item_code"], [])] if menu_match.norm(n))]
    codes = [c for c in codes if c in said] or codes      # the closing line lists more than the sentence says
    if not codes and tags and not "".join(tags).strip():
        return text, []                         # it says it recommends nothing
    if not codes:                               # no usable line: read the names in the sentence itself
        plain = re.sub(r"(?:ال|بال|لل)?كافيه(?!\s+(?:موكا|لاتيه))", " ", text)       # "نورت الكافيه" is not a café mocha
        codes = [i["item_code"] for i in menu_match.find(plain, menu)["items"]]
    return text, codes or None


def llm_reply(message, items, q, facts=None, history=None, menu_brief=None):
    ctx = json.dumps({"المقترح": [{k: i[k] for k in ("name_ar", "price_jod", "reason_ar")} for i in items],
                      "حساسية_الزبون": [AR_ALLERGEN.get(a, a) for a in sorted(q["avoid"])],
                      "ما_بده_فيها": [WANT_AR[w] for w in sorted(q.get("without") or [])],
                      "طلبها_وهي_نافدة": sorted(q.get("sold_out") or []),
                      "المنيو_المتوفر": (menu_brief or [])[:70],
                      "معلومات_الكافيه": [f["ar"] for f in (facts or [])],
                      "المحادثة_السابقة": (history or [])[-8:]}, ensure_ascii=False)
    return _ask(CHAT_SYSTEM + "\n" + ctx, message, 300)


def _ask(system, message, max_tokens):
    prov = chat_provider()
    if not prov:
        return None
    try:
        if prov == "gemini":
            models = [os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite"), "gemini-3.5-flash-lite", "gemini-flash-lite-latest"]
            for model in dict.fromkeys(models):      # a busy or retired model falls through to the next one
                try:
                    out = _post_json(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                                     {"systemInstruction": {"parts": [{"text": system}]},
                                      "contents": [{"role": "user", "parts": [{"text": message[:500]}]}],
                                      "generationConfig": {"maxOutputTokens": max_tokens, "temperature": 0.4}},
                                     {"x-goog-api-key": os.environ["GEMINI_API_KEY"]}, timeout=8)
                    txt = "".join(p.get("text", "") for p in out["candidates"][0]["content"]["parts"]).strip()
                    if txt:
                        return txt
                except Exception:
                    continue
            return None
        out = _post_json("https://api.x.ai/v1/chat/completions",
                         {"model": os.getenv("GROK_MODEL", "grok-4"), "max_tokens": max_tokens,
                          "messages": [{"role": "system", "content": system},
                                       {"role": "user", "content": message[:500]}]},
                         {"Authorization": "Bearer " + os.environ["XAI_API_KEY"]}, timeout=12)
        return out["choices"][0]["message"]["content"].strip() or None
    except Exception:
        return None
