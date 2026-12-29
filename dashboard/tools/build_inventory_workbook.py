"""Builds data/cafe_inventory.xlsx: the café's real stock sheets (the source the Pantry loads at start).

A café owner edits this workbook, not the code: ingredients with units, pack sizes, shelf life and how many days
of stock to keep; recipes (what one portion uses); suppliers with their weekly delivery days, lead time, minimum
order and whether they can send an emergency courier.

Usage: python tools/build_inventory_workbook.py [path/to/coffeehouse_menu_v2.xlsx]
"""
import sys
from pathlib import Path

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

ROOT = Path(__file__).resolve().parents[1]
SRC = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "data" / "coffeehouse_menu_v2.xlsx"
OUT = ROOT / "data" / "cafe_inventory.xlsx"

MENU = ["cappuccino_m_hot", "latte_m_hot", "americano_m_hot", "espresso_double_hot", "mocha_m_hot", "hot_chocolate_m_hot",
        "turkish_coffee_std_hot", "arabic_coffee_std_hot", "english_breakfast_tea_m_hot", "green_tea_m_hot",
        "iced_americano_m_iced", "iced_latte_m_iced", "mocha_chill_m_blended", "iced_tea_peach_m_iced",
        "strawberry_smoothie_m_blended", "orange_juice_fresh_m_cold", "lemon_mint_m_blended", "water_still_std_cold",
        "babyccino_std_hot", "kids_juice_box_std_cold", "croissant_zaatar_std_warm", "croissant_cheese_std_warm",
        "cookie_choc_chip_std_room", "brownie_std_warm", "muffin_chocolate_std_room", "turkey_cheese_sandwich_std_warm",
        "club_sandwich_std_warm", "halloumi_sandwich_std_warm", "cheesecake_std_cold", "chocolate_cake_std_room",
        "kunafa_nabulsia_std_warm"]

# ingredients the guest can choose on the digital menu (milk alternatives, extras): they need stock too
MOD_INGS = {"milk_skimmed", "milk_lactose_free", "oat_milk", "almond_milk", "soy_milk", "coconut_milk", "caramel_sauce",
            "ice_cream_vanilla"}

# supplier_id: name_ar, name_en, supplies, delivery days, time, lead days, min order, standing, emergency, fee, eta min, on-time
SUPPLIERS = [
    ("S01", "ألبان الواحة", "Al-Waha Dairy", "حليب، لبن، كريمة، أجبان", "Sun,Tue,Thu", "08:30", 1, 25, "no", "yes", 5, 75, 0.96),
    ("S02", "محمصة بُن عمّان", "Bunn Roastery Amman", "بن إسبريسو، قهوة تركية وعربية، هيل", "Sun", "10:00", 2, 40, "no", "no", 0, 0, 0.93),
    ("S03", "مخبز القشرة الذهبية", "Golden Crust Bakery", "كرواسون، خبز، كوكيز، كيك، حلويات", "Sun,Mon,Tue,Wed,Thu,Fri,Sat", "06:30", 1, 15, "yes", "no", 0, 0, 0.95),
    ("S04", "خضار وفواكه الوادي الأخضر", "Green Valley Produce", "فواكه، خضار، نعنع", "Mon,Wed,Sat", "09:00", 1, 20, "no", "yes", 4, 60, 0.94),
    ("S05", "مستلزمات حلويات الشام", "Levant Sweets Supplies", "عجينة كنافة، جبنة نابلسية، فستق، سمنة", "Mon", "11:00", 3, 30, "no", "no", 0, 0, 0.92),
    ("S06", "توزيع مشروبات العاصمة", "Capital Beverages", "مياه، عصائر، شاي، صوصات، سكر", "Wed", "10:30", 3, 40, "no", "no", 0, 0, 0.9),
    ("S07", "أطعمة الساحل", "Al-Sahel Foods", "لحوم باردة، بيض، صوصات", "Tue,Sat", "10:00", 2, 30, "no", "no", 0, 0, 0.91),
    ("S08", "تعاونية المزرعة (بديل طوارئ)", "Farm Fresh Co-op (backup)", "حليب ولبن (طوارئ)", "", "", 0, 10, "no", "yes", 4, 60, 0.97),
    ("LOCAL", "سوبرماركت الحي (شراء طارئ)", "Neighbourhood supermarket", "مواد عامة بكميات صغيرة", "", "", 0, 0, "no", "yes", 1.5, 35, 1.0),
]
# per supplier: days of stock to keep after a delivery (par) and safety days
PAR = {"S01": (3.0, 1.0), "S02": (9.0, 2.0), "S03": (1.0, 0.0), "S04": (3.0, 1.0), "S05": (9.0, 2.0),
       "S06": (9.0, 2.0), "S07": (6.0, 1.5)}
# safety days, larger so the shelf lasts longer, but always inside the ingredient's shelf life
SAFETY = {"S01": 2.5, "S02": 5, "S04": 1.5, "S05": 4, "S06": 6, "S07": 3}
BAKERY_PAR = {1: 1, 2: 1.6, 3: 2, 4: 2.5}          # shelf life -> days of bakery stock


def stock_days(sup, shelf, par):
    if sup == "S03":
        return BAKERY_PAR.get(shelf, 3), 0
    s = 4 if sup in ("S01", "S04") and shelf >= 10 else SAFETY.get(sup, 1)
    return par, min(s, max(1, shelf - 3)) if shelf > 3 else min(s, 1.5)


BACKUP = {"milk_full_fat": "S08", "yogurt_plain": "S08", "whipping_cream": "LOCAL", "sugar_white": "LOCAL",
          "water_330ml": "LOCAL", "eggs": "LOCAL", "lemons": "LOCAL", "oranges": "LOCAL", "tea_black_bag": "LOCAL",
          "chocolate_sauce": "LOCAL", "toast_bread": "LOCAL", "mint_fresh": "LOCAL"}

HEAD = Font(bold=True, color="FFFFFF")
FILL = PatternFill("solid", fgColor="5B3A29")
INPUT = PatternFill("solid", fgColor="EAF2FB")


def sheet(wb, title, header, rows, widths=None, inputs=()):
    ws = wb.create_sheet(title)
    ws.sheet_view.rightToLeft = True
    ws.append(header)
    for c in ws[1]:
        c.font, c.fill = HEAD, FILL
        c.alignment = Alignment(wrap_text=True, vertical="center")
    for r in rows:
        ws.append(list(r))
    for i, w in enumerate(widths or [], 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    for col in inputs:
        for row in ws.iter_rows(min_row=2, min_col=col, max_col=col):
            for c in row:
                c.fill = INPUT
    ws.freeze_panes = "B2"
    return ws


def main():
    src = openpyxl.load_workbook(SRC, data_only=True)
    names = {r[0]: r[1] for r in src["Menu"].iter_rows(min_row=2, values_only=True) if r[0]}
    recipes = [(r[0], r[1], r[2], r[3]) for r in src["Recipes"].iter_rows(min_row=2, values_only=True)
               if r[0] in MENU and r[1]]
    used = {r[1] for r in recipes} | MOD_INGS
    ings = []
    for r in src["Ingredients"].iter_rows(min_row=2, values_only=True):
        if r[0] not in used:
            continue
        code, ar, en, cat, unit, cost, _s, _x, _d, storage, shelf = r[:11]
        sup, pack, allergens = r[15], r[20], r[25]
        par, safety = PAR.get(sup, (5.0, 1.0))
        if code in ("cookie_choc_chip", "brownie", "muffin_chocolate", "cupcake", "cheesecake_slice",
                    "chocolate_cake_slice"):
            par = 2.0                       # baked goods that live a few days: order for two days
        par = min(par, max(1.0, float(shelf or 1) - 0.5))
        par, safety = stock_days(sup, int(shelf or 1), par)
        ings.append((code, ar, en, cat, unit, cost, sup, BACKUP.get(code, ""), storage, shelf, pack, safety, par,
                      allergens or ""))
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    readme = wb.create_sheet("اقرأني")
    readme.sheet_view.rightToLeft = True
    for line in [
        "شيتات المخزون الفعلية للكافيه (Smart Café OS)",
        "",
        "هذا الملف هو المرجع اللي بيقرأه النظام عند التشغيل. صاحب الكافيه بيعدّله مش البرمجة.",
        "• Ingredients: كل مادة خام بوحدتها (لتر، كغ، حبة)، تكلفتها، المورد الأساسي والبديل للطوارئ، الصلاحية، حجم العبوة،",
        "  أيام الأمان (أقل شي لازم يضل)، والأيام المستهدفة (لكم يوم نعبّي بعد كل توريد).",
        "• Recipes: كم بيستهلك كل صنف من كل مادة (الحصة الواحدة). كل طلب بينقّص المخزون حسبها.",
        "• Suppliers: أيام التوريد الأسبوعية وساعته، مدة التوريد، الحد الأدنى للطلبية، وهل بيبعت مندوب طوارئ وبكم.",
        "• Delivery_Calendar: جدول الأسبوع: مين بيوصل أي يوم.",
        "• Stock_Rules: القواعد اللي بيشتغل فيها الوكيل.",
        "",
        "كيف بيشتغل؟",
        "1) كل طلب = استهلاك مواد حسب الوصفة. الصنف بيصير «غير متوفر» تلقائياً إذا مادة من مواده خلصت.",
        "2) الوكيل بيتوقع الاستهلاك لكل يوم من عدد الزبائن المتوقع (أيام الذروة أعلى) ومن استهلاك الأيام الماضية.",
        "3) قبل موعد التوريد بمدة التوريد، بيجهّز طلبية واحدة لكل مورد تكفي لحد التوريد اللي بعده + أيام الأمان،",
        "   ومقرّبة لحجم العبوة، وما بتتجاوز الصلاحية. المدير بيوافق.",
        "4) المخبز طلبية ثابتة كل صبح 06:30، والوكيل بيعدّل كميتها حسب زحمة اليوم المتوقعة (عشان ما نرمي).",
        "5) طوارئ: إذا مادة رح تخلص قبل الإغلاق وقبل أقرب توريد، الوكيل بيوقف ترشيح الأصناف اللي فيها،",
        "   وبيطلب مندوب طوارئ (برسوم) من المورد أو البديل، وبينتظر موافقة المدير.",
    ]:
        readme.append([line])
    readme.column_dimensions["A"].width = 120
    sheet(wb, "Ingredients",
          ["ing_code", "المادة", "Ingredient", "Category", "Unit\nالوحدة", "Unit cost (JOD)", "Supplier\nالمورد",
           "Emergency backup\nبديل الطوارئ", "Storage", "Shelf life (days)\nالصلاحية", "Pack size\nحجم العبوة",
           "Safety days\nأيام الأمان", "Target days\nأيام التعبئة", "Allergens"],
          ings, [20, 26, 24, 12, 8, 10, 10, 12, 10, 10, 10, 10, 10, 14], inputs=(6, 7, 8, 10, 11, 12, 13))
    sheet(wb, "Recipes", ["item_code", "الصنف", "ing_code", "Qty per portion\nالكمية بالحصة", "Unit"],
          [(c, names.get(c, c), i, q, u) for c, i, q, u in recipes], [30, 24, 22, 14, 8], inputs=(4,))
    sheet(wb, "Suppliers",
          ["supplier_id", "المورد", "Supplier", "بيورّد", "Delivery days\nأيام التوريد", "Time\nالساعة",
           "Lead days\nمدة التوريد", "Min order (JOD)", "Standing order\nطلبية ثابتة", "Emergency courier\nمندوب طوارئ",
           "Emergency fee (JOD)", "Emergency ETA (min)", "On-time rate"],
          SUPPLIERS, [10, 26, 24, 34, 26, 8, 10, 10, 10, 10, 10, 10, 10], inputs=(5, 6, 7, 8, 10, 11, 12))
    days = ["Sat", "Sun", "Mon", "Tue", "Wed", "Thu", "Fri"]
    days_ar = ["السبت", "الأحد", "الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة"]
    cal = []
    for d, da in zip(days, days_ar):
        cal.append([da] + [f"{s[5]}" if d in s[4].split(",") else "" for s in SUPPLIERS[:7]])
    sheet(wb, "Delivery_Calendar", ["اليوم"] + [s[1] for s in SUPPLIERS[:7]], cal, [10] + [18] * 7)
    sheet(wb, "Stock_Rules", ["Rule", "Value", "الشرح"], [
        ("open", "07:00", "ساعة الفتح"),
        ("close", "23:00", "ساعة الإغلاق"),
        ("avg_group_size", 2.3, "متوسط حجم المجموعة لتحويل المجموعات المتوقعة لزبائن"),
        ("critical_before_close", "yes", "حرج = رح تخلص قبل الإغلاق وقبل أقرب توريد"),
        ("max_emergencies_per_day", 2, "أقصى عدد مناديب طوارئ باليوم"),
        ("manager_limit_jod", 200, "المدير الافتراضي بيوقّع طلبات الشراء لحد هالمبلغ، والأكبر بدها موافقة إنسان"),
        ("bakery_buffer_pct", 25, "زيادة على توقع المخبز عشان ما يخلص الصبح"),
        ("upsell_min_cover_days", 1.0, "ما نرشّح صنف إذا وحدة من مواده تغطيتها أقل من هيك"),
    ], [26, 10, 60], inputs=(2,))
    wb.save(OUT)
    print("wrote", OUT, len(ings), "ingredients", len(recipes), "recipe lines")


if __name__ == "__main__":
    main()
