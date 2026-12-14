"""Builds data/cafe_info.xlsx: the café's own facts that guests ask about (hours, reservations, wifi, parking,
accessibility, payment, policies, FAQ) and the owner's running costs. The owner edits the sheet; the menu
assistant and the agent's books read it. Run: python tools/build_cafe_info.py"""
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill

OUT = Path(__file__).resolve().parents[1] / "data" / "cafe_info.xlsx"

INFO = [  # key, Arabic answer, English answer, keywords (comma separated, Arabic + English)
    ("name", "Smart Café: كافيه مختص بالقهوة والحلويات والسندويشات الخفيفة.", "Smart Café: specialty coffee, sweets and light sandwiches.", "اسم,مين انتو,شو هاد المكان,name,who are you"),
    ("hours", "مفتوحين كل يوم من 7 الصبح لـ 11 بالليل. آخر جلوس 10:00 وآخر طلب 10:15.", "Open daily 07:00-23:00. Last seating 22:00, last order 22:15.", "دوام,ساعات,بتفتحوا,بتسكروا,مفتوح,مسكر,متى,وقت الدوام,hours,open,close"),
    ("peak", "LIVE_PEAK", "LIVE_PEAK", "ذروة,زحمة,عجقة,مزدحم,وقت هادي,هادي,فاضي,متى بكون,peak,busy,crowded,quiet"),
    ("reservations", "بتقدر تحجز من الموقع أو عالكاشير. الحجز بنستنى فيه 15 دقيقة. المجموعات من 6 وطالع الحجز بنأكدلكم إياه بعد موافقة المدير.", "Book online or at the counter. We hold a booking 15 minutes. Groups of 6+ are confirmed by the manager.", "حجز,احجز,بحجز,حجوزات,طاولة لـ,مجموعة,reservation,book,booking"),
    ("waitlist", "إذا ما في طاولة فاضية بنعطيك بيجر، وبيرن لما طاولتك تجهز. الوقت المتوقع بيطلع عالشاشة.", "If no table is free you get a pager that rings when your table is ready.", "انتظار,بيجر,دور,ما في طاولة,wait,pager,queue"),
    ("wifi", "في واي فاي مجاني للزباين: اسم الشبكة SmartCafe_Guest، والباسورد مطبوع على كرت الطاولة.", "Free guest wifi: SmartCafe_Guest, password on the table card.", "واي فاي,وايفاي,نت,انترنت,باسورد,wifi,internet,password"),
    ("parking", "في 5 مواقف قدام الكافيه، منها موقف لذوي الإعاقة جنب المدخل.", "5 parking bays in front, one accessible bay next to the entrance.", "موقف,مواقف,باركينج,اصف,سيارة,parking,car"),
    ("accessibility", "المدخل بدون درج، وفي طاولات مهيأة للكرسي المتحرك. إذا زبون كفيف، موظف بيرافقه وبيقرأله المنيو.", "Step-free entrance, wheelchair tables, and staff help blind guests and read the menu.", "كرسي متحرك,اعاقة,إعاقة,كفيف,مكفوف,درج,منحدر,wheelchair,accessible,blind"),
    ("payment", "الدفع عالكاشير أو عالطاولة: كاش أو بطاقة. الفاتورة بتوصلك عالموبايل من NFC الطاولة.", "Pay at the counter or at the table, cash or card. Your bill is on your phone via the table's NFC.", "دفع,ادفع,فيزا,بطاقة,كاش,فاتورة,حساب,payment,pay,card,cash,bill"),
    ("water", "مع كل طاولة بتنزل عبوة مي لكل 3 أشخاص (0.50 د.أ للعبوة، كفتح طاولة).", "One water bottle per 3 guests is served at seating (0.50 JOD each, table opening).", "مي,مية,ماء,فتح طاولة,water"),
    ("order", "بتطلب من NFC الطاولة على موبايلك أو من النادل. بتقدر تخصّص الحليب والحجم والسكر، والسعر بيتعدل فوراً.", "Order from the table NFC on your phone or from a waiter; customise milk, size and sugar with live price.", "كيف اطلب,بطلب,طلب,اوردر,nfc,order,how to order"),
    ("prep_time", "وقت التحضير بيبين على كل صنف، والبيجر بيرن لما طلبك يقرب يجهز.", "Each item shows its prep time; the pager rings when your order is almost ready.", "قديش بتاخد,وقت التحضير,متى بيجهز,بطول,prep,how long"),
    ("allergy", "اكتب حساسيتك بتفضيلاتك بالمنيو، والمنيو بيخفي اللي ما بناسبك. في حليب شوفان ولوز وصويا وخالي من اللاكتوز.", "Set your allergies in the menu preferences; unsuitable items are hidden. Oat, almond, soy and lactose-free milk available.", "حساسية,جلوتين,لاكتوز,نباتي,فيجن,allergy,gluten,vegan,lactose"),
    ("smoking", "التدخين ممنوع جوا. مسموح بس بالتراس الخارجي.", "No smoking inside; allowed on the outdoor terrace only.", "تدخين,ادخن,سيجارة,ارجيلة,smoking,smoke"),
    ("kids", "العائلات أهلاً فيهم، وفي كراسي أطفال.", "Families welcome; high chairs available.", "اطفال,أطفال,ولاد,عائلة,كرسي اطفال,kids,children,family"),
    ("lost", "إذا نسيت غرض، الكاميرا بتلاحظه والموظف بحطه بالأمانات عند الكاشير.", "Forgotten items go to lost & found at the counter.", "نسيت,ضايع,اغراض,امانات,lost,forgot"),
    ("contact", "للتواصل: اسأل الكاشير أو ابعتلنا من صفحة الطاولة.", "Ask the cashier or message us from the table page.", "تواصل,رقم,تلفون,هاتف,contact,phone"),
    ("offers", "العروض اليومية بتطلع بالمنيو، والمخبوزات بعد 6 المسا عليها عرض لحد ما تخلص.", "Daily offers show in the menu; baked goods are discounted after 6 pm.", "عرض,عروض,خصم,تخفيض,offer,discount,deal"),
]

HOURS = [("السبت", "07:00", "23:00"), ("الأحد", "07:00", "23:00"), ("الإثنين", "07:00", "23:00"), ("الثلاثاء", "07:00", "23:00"),
         ("الأربعاء", "07:00", "23:00"), ("الخميس", "07:00", "23:00"), ("الجمعة", "07:00", "23:00")]

COSTS = [("wage_per_staff_day", 15.0, "معدل أجر الموظف باليوم (د.أ)"), ("staff_count", 6, "عدد موظفين الوردية"),
         ("rent_per_day", 25.0, "الإيجار باليوم (د.أ)"), ("utilities_per_day", 9.0, "كهربا ومي وغاز باليوم (د.أ)"),
         ("card_fee_pct", 1.5, "عمولة الدفع بالبطاقة %")]


def sheet(wb, title, header, rows, first=False):
    ws = wb.active if first else wb.create_sheet()
    ws.title = title
    ws.sheet_view.rightToLeft = True
    ws.append(header)
    for c in ws[1]:
        c.font, c.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="3B2A20")
    for r in rows:
        ws.append(list(r))
    for col, w in zip("ABCD", (16, 70, 50, 50)):
        ws.column_dimensions[col].width = w
    for row in ws.iter_rows(min_row=2):
        for c in row:
            c.alignment = Alignment(wrap_text=True, vertical="top")


def main():
    wb = Workbook()
    sheet(wb, "Info", ["key", "الجواب (عربي)", "answer (English)", "كلمات بيسأل فيها الزبون"], INFO, first=True)
    sheet(wb, "Hours", ["اليوم", "بيفتح", "بيسكّر"], HOURS)
    sheet(wb, "Costs", ["key", "value", "شو يعني"], COSTS)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    wb.save(OUT)
    print("wrote", OUT)


if __name__ == "__main__":
    main()
