"""Finds the menu items a guest names, however speech recognition or a phone keyboard spells them:
"كابوتشينو", "لاتيه بارد", "اثنين كوكيز وشاي اخضر". Used by the audio menu for blind guests and the menu chat.

find(text, menu) -> {"items": [{"item_code", "qty"}], "options": [item_code]}
items: products clearly named. options: the word fits several products ("قهوة"), so the guest has to pick one.
"""
import re

ALIASES = {
    "cappuccino_m_hot": ["كابتشينو", "كابوتشينو", "كبتشينو"],
    "latte_m_hot": ["لاتيه", "لاتي", "كافيه لاتيه", "لاتيه ساخن"],
    "americano_m_hot": ["امريكانو", "امريكان كوفي", "قهوه امريكيه"],
    "espresso_double_hot": ["اسبريسو", "اكسبريسو", "دبل اسبريسو"],
    "mocha_m_hot": ["موكا", "كافيه موكا", "موكا ساخنه"],
    "hot_chocolate_m_hot": ["هوت شوكليت", "هوت تشوكلت", "شوكولاته ساخنه", "شوكلاته سخنه", "كاكاو ساخن"],
    "turkish_coffee_std_hot": ["قهوه تركيه", "قهوه تركي"],
    "arabic_coffee_std_hot": ["قهوه عربيه", "قهوه ساده"],
    "english_breakfast_tea_m_hot": ["شاي انجليزي", "شاي احمر", "شاي اسود", "شاي عادي", "شاي الفطور"],
    "green_tea_m_hot": ["شاي اخضر", "جرين تي"],
    "iced_americano_m_iced": ["ايس امريكانو", "امريكانو بارد", "امريكانو مثلج"],
    "iced_latte_m_iced": ["ايس لاتيه", "لاتيه بارد", "لاتيه مثلج"],
    "mocha_chill_m_blended": ["موكا تشيل", "موكا بارده", "موكا مثلجه", "ايس موكا"],
    "iced_tea_peach_m_iced": ["ايس تي", "شاي مثلج", "شاي بارد", "شاي خوخ", "شاي دراق", "ايس تي خوخ"],
    "strawberry_smoothie_m_blended": ["سموذي", "سموثي فراوله", "عصير فراوله"],
    "orange_juice_fresh_m_cold": ["عصير برتقال", "برتقال"],
    "lemon_mint_m_blended": ["ليمون ونعنع", "ليمون بنعنع", "ليمون نعنع", "عصير ليمون", "ليموناضه"],
    "water_still_std_cold": ["مي", "ميه", "ماء", "مياه", "قنينه مي", "عبوه مي"],
    "babyccino_std_hot": ["بيبي تشينو", "بيبيتشينو"],
    "kids_juice_box_std_cold": ["عصير اطفال", "عصير علبه"],
    "croissant_zaatar_std_warm": ["كرواسون زعتر", "كرواسان بزعتر"],
    "croissant_cheese_std_warm": ["كرواسون جبنه", "كرواسان بجبنه"],
    "cookie_choc_chip_std_room": ["كوكيز", "كوكي", "كوكيز شوكولاته"],
    "brownie_std_warm": ["براوني", "براونيز"],
    "muffin_chocolate_std_room": ["مفن", "مافن", "مفن شوكولاته"],
    "turkey_cheese_sandwich_std_warm": ["ساندويش تيركي", "تيركي", "ساندويش حبش"],
    "club_sandwich_std_warm": ["كلوب ساندويش", "ساندويش كلوب"],
    "halloumi_sandwich_std_warm": ["ساندويش حلوم", "ساندويش حلومي", "حلوم"],
    "cheesecake_std_cold": ["تشيز كيك", "تشيزكيك", "شيز كيك"],
    "chocolate_cake_std_room": ["كيك شوكولاته", "كيكه شوكولاته", "تشوكلت كيك"],
    "kunafa_nabulsia_std_warm": ["كنافه", "كنافه نابلسيه"],
}
NUMBERS = {"واحد": 1, "وحده": 1, "وحد": 1, "اثنين": 2, "ثنين": 2, "تنين": 2, "اتنين": 2, "ثنتين": 2, "تنتين": 2, "ثلاثه": 3,
           "ثلاث": 3, "تلاته": 3, "تلات": 3, "اربعه": 4, "اربع": 4, "خمسه": 5, "خمس": 5, "سته": 6, "ست": 6,
           "one": 1, "two": 2, "three": 3, "four": 4, "five": 5}
# words that say how it is made or how much of it: alone they do not name a product
WEAK = {"ساخن", "ساخنه", "سخن", "بارد", "بارده", "مثلج", "مثلجه", "طازج", "عضوي", "داكنه", "بيضاء", "علبه", "دبل", "ونعنع",
        "معدنيه", "hot", "iced", "ice", "fresh", "dark", "white", "double", "organic", "mineral", "breakfast", "kids", "box", "الفطور",
        "chip", "mint", "std", "صغير", "كبير", "وسط", "كاسه", "كوب", "فنجان", "حبه", "بدون", "سكر", "حليب", "with", "and", "cafe", "caffe"}


def norm(text):
    t = re.sub("[\u064b-\u0652\u0640]", "", str(text or "").lower())
    t = t.translate(str.maketrans("أإآٱةىؤئ٠١٢٣٤٥٦٧٨٩è", "ااااهيوي0123456789e")).replace("é", "e")
    return re.sub(r"[^\w ]+", " ", re.sub(r"\([^)]*\)", " ", t)).split()


def _forms(w):
    """The word itself and without an attached و / ال / ب / ل ("واللاتيه" -> "لاتيه")."""
    out = [w]
    for p in ("وال", "بال", "لل", "ال", "و", "ب", "ل"):
        if w.startswith(p) and len(w) - len(p) >= 3:
            out.append(w[len(p):])
    return out


def _dist(a, b, top):
    if abs(len(a) - len(b)) > top:
        return top + 1
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        prev, row[0] = row[0], i
        for j, y in enumerate(b, 1):
            prev, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, prev + (x != y))
    return row[-1]


def _same(heard, name, top=None):
    if top is None:
        top = 0 if len(name) <= 4 else 1 if len(name) <= 7 else 2
    return any(_dist(h, name, top) <= top for h in _forms(heard)[:4] + _forms(heard)[4:])


def _locate(words, phrase):
    """Positions in the sentence of every word of the phrase, or None. Also joined: "تشيزكيك" / "تشيز كيك"."""
    used = []
    for p in phrase:
        k = next((i for i, w in enumerate(words) if i not in used and _same(w, p)), None)
        if k is None:
            break
        used.append(k)
    else:
        if max(used) - min(used) <= len(phrase):       # the words belong together
            return used
    whole = "".join(phrase)
    if len(whole) >= 5:
        for i, w in enumerate(words):
            if len(phrase) > 1 and _same(w, whole, 1):
                return [i]
            if len(phrase) == 1 and i + 1 < len(words) and _same(w + words[i + 1], whole, 1):
                return [i, i + 1]
    return None


def _qty(words, used, taken):
    for i in (min(used) - 1, max(used) + 1, max(used) + 2):
        if 0 <= i < len(words) and i not in taken:
            if i == max(used) + 2 and words[i - 1] != "عدد":
                continue
            w = words[i]
            n = int(w) if w.isdigit() else next((NUMBERS[f] for f in _forms(w) if f in NUMBERS), 0)
            if 1 <= n <= 10:
                taken.add(i)
                return n
    return 1


def find(text, menu):
    words = norm(text)
    hits, partial = [], {}
    for m in menu:
        code = m["item_code"]
        names = [norm(m.get("name_ar")), norm(m.get("name_en"))]
        for ph in names + [norm(a) for a in ALIASES.get(code, [])]:
            used = _locate(words, ph) if ph else None
            if used:
                hits.append((sum(len(p) for p in ph), code, used))
        for w in {w for n in names for w in n if len(w) >= 3 and w not in WEAK}:
            for i, h in enumerate(words):
                if h not in WEAK and _same(h, w):
                    partial.setdefault(i, set()).add(code)
    items, taken = [], set()
    for _, code, used in sorted(hits, key=lambda h: -h[0]):
        if not taken & set(used) and code not in [i["item_code"] for i in items]:
            taken |= set(used)
            items.append({"item_code": code, "at": min(used), "used": used})
    for i in items:
        i["qty"] = _qty(words, i.pop("used"), taken)
    items = [{"item_code": i["item_code"], "qty": i["qty"]} for i in sorted(items, key=lambda i: i["at"])]
    if items or not partial:
        return {"items": items, "options": []}
    fits = set.intersection(*partial.values()) or set.union(*partial.values())
    if len(fits) == 1:
        i = min(partial)
        return {"items": [{"item_code": fits.pop(), "qty": _qty(words, [i], {i})}], "options": []}
    return {"items": [], "options": [m["item_code"] for m in menu if m["item_code"] in fits]}
