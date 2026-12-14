# ============================================================
#  Smart Café OS — نسخة Google Colab (خلية واحدة)
#  المسار: تحميل المنيو ← SQLite ← طلب ← موافقة بشرية ← حفظ ← تصدير
# ============================================================
import os, json, math, sqlite3
from datetime import datetime
import pandas as pd

# ---------------- الإعدادات ----------------
MENU_FILE   = "coffeehouse_menu_short.xlsx"
DB_FILE     = "smart_cafe.db"
REPORT_FILE = "smart_cafe_report.xlsx"
LAYOUT_FILE = "tables_layout.json"   # بيعمله cafe_vision.py من الكاميرا
TABLE_SEATS = {"T1": 2, "T2": 2, "T3": 4, "T4": 4, "T5": 6, "T6": 8}   # احتياطي إذا ما في كاميرا

APPROVAL_THRESHOLD = 15.0    # (دينار) طلب إجماليه أكبر من هذا يحتاج موافقة
MAX_AUTO_DISCOUNT  = 0.10    # خصم أكبر من 10% يحتاج موافقة
LOW_STOCK_LEVEL    = 2       # إذا نزل المخزون تحت هذا الحد يحتاج موافقة

RESET_DB        = True   # True = قاعدة جديدة في كل تشغيل (نتائج قابلة للتكرار)
AUTO_DECISION   = None   # None = اسأل الإنسان | "yes" أو "no" = اختبار آلي بلا توقف
DOWNLOAD_REPORT = False  # True = تنزيل التقرير تلقائياً من Colab


class CafeError(ValueError):
    """خطأ في قواعد العمل (طاولة مشغولة، مخزون غير كافٍ، ...)."""


# ---------------- 1) تجهيز وتحميل المنيو ----------------
USE_SAMPLE_IF_MISSING = False   # True = إذا ما في ملف، اعمل منيو تجريبي (10 أصناف)
SAMPLE_NAMES = {"Espresso", "Cappuccino", "Latte", "Americano", "Turkish Coffee",
                "Green Tea", "Mint Tea", "Cheesecake", "Croissant", "Brownie"}


def _is_old_sample(path):
    """هل هذا الملف هو المنيو التجريبي اللي عمله الكود بتشغيل سابق؟"""
    try:
        df = pd.read_excel(path)
        return "name" in df and set(df["name"].astype(str)) == SAMPLE_NAMES
    except Exception:
        return False


def find_menu_file(path):
    import glob
    if os.path.exists(path) and not _is_old_sample(path):
        print(f"📄 تم العثور على {path}")
        return path
    if os.path.exists(path):
        print(f"⚠️ {path} هو المنيو التجريبي (10 أصناف) من تشغيل سابق؛ رح دوّر على ملفك الحقيقي.")
    found = [f for f in glob.glob("*.xls*") + glob.glob("*/*.xls*")
             if os.path.basename(f) != REPORT_FILE and os.path.abspath(f) != os.path.abspath(path)
             and not _is_old_sample(f)]
    if len(found) == 1:
        print(f"📄 استخدمت الملف: {found[0]}")
        return found[0]
    if len(found) > 1:
        raise CafeError(f"لقيت أكتر من ملف Excel: {found}\nحط اسم ملفك بالضبط بـ MENU_FILE.")
    if USE_SAMPLE_IF_MISSING:
        ensure_menu_file(path)
        return path
    raise CafeError(f"ما لقيت ملف المنيو. ارفع {path} من لوحة Files (يسار Colab) وشغّل من جديد.")


def ensure_menu_file(path):
    if os.path.exists(path):
        print(f"📄 تم العثور على {path}")
        return
    sample = pd.DataFrame([
        ("C01", "Espresso",       "Coffee",  12.0, 50),
        ("C02", "Cappuccino",     "Coffee",  16.0, 40),
        ("C03", "Latte",          "Coffee",  18.0, 40),
        ("C04", "Americano",      "Coffee",  14.0, 45),
        ("C05", "Turkish Coffee", "Coffee",  13.0, 30),
        ("T01", "Green Tea",      "Tea",     10.0, 30),
        ("T02", "Mint Tea",       "Tea",     10.0, 30),
        ("D01", "Cheesecake",     "Dessert", 22.0, 15),
        ("D02", "Croissant",      "Bakery",   9.0, 20),
        ("D03", "Brownie",        "Dessert", 11.0,  6),
    ], columns=["item_id", "name", "category", "price", "stock"])
    sample.to_excel(path, index=False)
    print(f"🆕 لم يُعثر على {path}؛ تم إنشاء ملف منيو تجريبي.")


import re

# لكل عمود مطلوب: الأسماء المحتملة بالترتيب (أول واحد بنلاقيه بنستخدمه)
TARGETS = {
    "item_id":  ["item_id", "item_code", "id", "code", "الرمز", "الكود", "كود_الصنف"],
    "name":     ["name", "name_en", "item_name", "item", "product", "الاسم", "الصنف", "اسم_الصنف"],
    "category": ["category", "category_en", "type", "الفئة", "التصنيف"],
    "price":    ["price", "price_jod", "price_sar", "price_usd", "السعر"],
    "stock":    ["stock", "stock_qty", "qty", "quantity", "الكمية", "المخزون"],
}
MENU_SHEETS = ["Menu", "المنيو", "القائمة"]   # إذا في ورقة بهالاسم بنقرأها هي بس
AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩٫", "0123456789.")


def _key(col):
    # "Price (JOD)\nالسعر" ← أول سطر ← "price_jod"
    first_line = str(col).strip().splitlines()[0] if str(col).strip() else ""
    return re.sub(r"[^\w]+", "_", first_line.lower()).strip("_")


def _rename(df):
    keys = {c: _key(c) for c in df.columns}
    mapping = {}
    for target, candidates in TARGETS.items():
        for cand in candidates:
            col = next((c for c, k in keys.items() if k == cand and c not in mapping), None)
            if col is not None:
                mapping[col] = target
                break
    return df[list(mapping)].rename(columns=mapping)


def _to_number(v):
    """يحوّل '12 SAR' أو '١٢٫٥ ر.س' أو 12 إلى رقم، وإلا None."""
    if pd.isna(v):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    m = re.search(r"\d+(?:\.\d+)?", str(v).translate(AR_DIGITS).replace(",", "."))
    return float(m.group()) if m else None


def _read_sheet(path, sheet):
    # يجرب أول 6 صفوف كعنوان (إذا في صف عنوان/شعار فوق الجدول)
    for header in range(6):
        df = _rename(pd.read_excel(path, sheet_name=sheet, header=header))
        if {"name", "price"} <= set(df.columns):
            return df
    return None


def load_menu(path):
    frames = []
    all_sheets = pd.ExcelFile(path).sheet_names
    menu_sheets = [s for s in all_sheets if s.strip() in MENU_SHEETS] or all_sheets
    for sheet in menu_sheets:
        df = _read_sheet(path, sheet)
        if df is None:
            print(f"⚠️ الورقة '{sheet}' ما فيها عمودي الاسم والسعر؛ تم تخطيها.")
            continue
        df["category"] = df["category"].fillna(sheet) if "category" in df else sheet
        print(f"  ورقة '{sheet}': {len(df.dropna(how='all'))} صف")
        frames.append(df)
    if not frames:
        raise CafeError("ما لقيت أي ورقة فيها عمود اسم وعمود سعر")

    df = pd.concat(frames, ignore_index=True).dropna(how="all")
    df["price"] = pd.to_numeric(df["price"].map(_to_number), errors="coerce")
    df["stock"] = (df["stock"].map(_to_number) if "stock" in df else 100)
    df["stock"] = pd.to_numeric(df["stock"]).fillna(0).clip(lower=0).astype(int)

    bad = df[df["name"].isna() | df["price"].isna() | (df["price"] < 0)]
    if len(bad):
        print(f"⚠️ تم تجاهل {len(bad)} صف لأن الاسم أو السعر فاضي/غير مفهوم:")
        print(bad.to_string())
    df = df.drop(bad.index).reset_index(drop=True)
    df["name"] = df["name"].astype(str).str.strip()

    # رموز الأصناف: إذا ناقصة بتنعمل، وإذا مكررة بتصير فريدة بدل ما ينحذف الصنف
    if "item_id" not in df:
        df["item_id"] = None
    ids = df["item_id"].where(df["item_id"].notna(), None)
    df["item_id"] = [str(v).strip() if v is not None else f"I{i+1:02d}" for i, v in enumerate(ids)]
    dup = df.groupby("item_id").cumcount()
    if (dup > 0).any():
        print(f"⚠️ {int((dup > 0).sum())} رمز مكرر؛ أضفت لاحقة (-2، -3) بدل الحذف.")
        df.loc[dup > 0, "item_id"] = df["item_id"] + "-" + (dup + 1).astype(str)

    print(f"✅ تم تحميل {len(df)} صنفاً من المنيو.")
    return df[["item_id", "name", "category", "price", "stock"]]


# ---------------- قاعدة البيانات ----------------
SCHEMA = """
CREATE TABLE IF NOT EXISTS menu(
    item_id TEXT PRIMARY KEY, name TEXT NOT NULL, category TEXT,
    price REAL NOT NULL CHECK(price >= 0), stock INTEGER NOT NULL CHECK(stock >= 0));
CREATE TABLE IF NOT EXISTS cafe_tables(
    table_id TEXT PRIMARY KEY, seats INTEGER,
    status TEXT NOT NULL DEFAULT 'free' CHECK(status IN ('free','occupied')),
    current_order_id INTEGER,
    active INTEGER NOT NULL DEFAULT 1, bbox TEXT,
    camera_occupied INTEGER, camera_seen_at TEXT);
CREATE TABLE IF NOT EXISTS orders(
    order_id INTEGER PRIMARY KEY AUTOINCREMENT,
    table_id TEXT NOT NULL REFERENCES cafe_tables(table_id),
    created_at TEXT, paid_at TEXT, subtotal REAL, discount_pct REAL, total REAL,
    status TEXT NOT NULL CHECK(status IN ('approved','rejected','paid')),
    approval TEXT);
CREATE TABLE IF NOT EXISTS order_items(
    order_id INTEGER NOT NULL REFERENCES orders(order_id),
    item_id TEXT NOT NULL REFERENCES menu(item_id),
    qty INTEGER NOT NULL CHECK(qty > 0), unit_price REAL, line_total REAL);
CREATE TABLE IF NOT EXISTS audit_log(
    id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, event TEXT, details TEXT);
"""


def now():
    return datetime.now().isoformat(timespec="seconds")


def log(conn, event, details):
    conn.execute("INSERT INTO audit_log(ts, event, details) VALUES (?,?,?)",
                 (now(), event, json.dumps(details, ensure_ascii=False)))


def load_tables():
    """الطاولات من ملف الكاميرا إذا موجود، وإلا من TABLE_SEATS."""
    if os.path.exists(LAYOUT_FILE):
        with open(LAYOUT_FILE, encoding="utf-8") as f:
            tables = json.load(f)["tables"]
        print(f"📷 الطاولات من الكاميرا ({LAYOUT_FILE}): {len(tables)} طاولة")
        return [(t["table_id"], t.get("seats") or 0, json.dumps(t.get("bbox"))) for t in tables]
    print(f"ℹ️  ما في {LAYOUT_FILE}؛ استخدمت الطاولات الافتراضية ({len(TABLE_SEATS)}).")
    return [(tid, seats, None) for tid, seats in TABLE_SEATS.items()]


def init_db(menu_df):
    if RESET_DB and os.path.exists(DB_FILE):
        os.remove(DB_FILE)
    conn = sqlite3.connect(DB_FILE)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA)
    with conn:
        # تحديث الاسم/الفئة/السعر من الملف، مع الحفاظ على المخزون الموجود في القاعدة
        conn.executemany("""
            INSERT INTO menu(item_id, name, category, price, stock) VALUES (?,?,?,?,?)
            ON CONFLICT(item_id) DO UPDATE SET
                name=excluded.name, category=excluded.category, price=excluded.price
        """, menu_df.itertuples(index=False, name=None))
        tables = load_tables()
        conn.executemany("INSERT OR IGNORE INTO cafe_tables(table_id, seats, bbox) VALUES (?,?,?)",
                         tables)
        log(conn, "DB_INIT", {"menu_items": len(menu_df), "tables": [t[0] for t in tables]})
    print(f"🗄️  قاعدة البيانات جاهزة: {DB_FILE}")
    return conn


# ---------------- 2) الطلب + الموافقة البشرية ----------------
def ask_approval(summary, reasons):
    print("\n" + "=" * 60)
    print("⏸️  توقف التنفيذ: هذا الطلب يحتاج موافقة بشرية")
    print("الأسباب:")
    for r in reasons:
        print("  •", r)
    print(summary)
    print("=" * 60)
    if AUTO_DECISION in ("yes", "no"):
        print(f"(قرار آلي للاختبار: {AUTO_DECISION})")
        return AUTO_DECISION == "yes"
    while True:
        ans = input("هل توافق على الطلب؟ (yes / no): ").strip().lower()
        if ans in ("yes", "y", "نعم"):
            return True
        if ans in ("no", "n", "لا"):
            return False
        print("الإجابة غير مفهومة، اكتب yes أو no.")


def place_order(conn, table_id, items, discount_pct=0.0):
    """items: قاموس {item_id: الكمية}. يعيد (order_id, status)."""
    row = conn.execute("SELECT status, active FROM cafe_tables WHERE table_id=?", (table_id,)).fetchone()
    if row is None or not row[1]:
        raise CafeError(f"الطاولة {table_id} غير موجودة")
    if row[0] != "free":
        raise CafeError(f"الطاولة {table_id} مشغولة حالياً")
    if not items:
        raise CafeError("الطلب فارغ")
    if not 0 <= discount_pct < 1:
        raise CafeError("نسبة الخصم يجب أن تكون بين 0 و 1")

    lines, reasons = [], []
    for item_id, qty in items.items():
        qty = int(qty)
        r = conn.execute("SELECT name, price, stock FROM menu WHERE item_id=?", (item_id,)).fetchone()
        if r is None:
            raise CafeError(f"الصنف {item_id} غير موجود في المنيو")
        name, price, stock = r
        if qty <= 0:
            raise CafeError(f"كمية غير صالحة للصنف {name}")
        if qty > stock:
            raise CafeError(f"المخزون غير كافٍ لـ {name}: المطلوب {qty}، المتوفر {stock}")
        if stock - qty < LOW_STOCK_LEVEL:
            reasons.append(f"مخزون {name} سينزل إلى {stock - qty} (أقل من {LOW_STOCK_LEVEL})")
        lines.append((item_id, name, qty, price, round(price * qty, 2)))

    subtotal = round(sum(l[4] for l in lines), 2)
    total = round(subtotal * (1 - discount_pct), 2)
    if total > APPROVAL_THRESHOLD:
        reasons.insert(0, f"الإجمالي {total:.2f} أكبر من حد الموافقة {APPROVAL_THRESHOLD:.2f}")
    if discount_pct > MAX_AUTO_DISCOUNT:
        reasons.append(f"الخصم {discount_pct:.0%} أكبر من المسموح تلقائياً {MAX_AUTO_DISCOUNT:.0%}")

    summary = (f"الطاولة: {table_id}\n"
               + "\n".join(f"  {n} × {q} = {lt:.2f}" for _, n, q, _, lt in lines)
               + f"\n  المجموع: {subtotal:.2f} | الخصم: {discount_pct:.0%} | الإجمالي: {total:.2f}")

    if reasons:
        approved = ask_approval(summary, reasons)   # ← التنفيذ يتوقف هنا
        approval = "human:approved" if approved else "human:rejected"
    else:
        approved, approval = True, "auto"
    status = "approved" if approved else "rejected"

    # معاملة واحدة: إما أن تُحفظ كل التعديلات أو لا يُحفظ أي منها
    with conn:
        cur = conn.execute("""INSERT INTO orders(table_id, created_at, subtotal, discount_pct,
                              total, status, approval) VALUES (?,?,?,?,?,?,?)""",
                           (table_id, now(), subtotal, discount_pct, total, status, approval))
        order_id = cur.lastrowid
        conn.executemany("INSERT INTO order_items VALUES (?,?,?,?,?)",
                         [(order_id, i, q, p, lt) for i, _, q, p, lt in lines])
        if approved:
            for item_id, name, qty, _, _ in lines:
                c = conn.execute("UPDATE menu SET stock = stock - ? WHERE item_id=? AND stock >= ?",
                                 (qty, item_id, qty))
                if c.rowcount != 1:
                    raise CafeError(f"تغيّر مخزون {name} أثناء التنفيذ؛ أُلغي الطلب")
            conn.execute("UPDATE cafe_tables SET status='occupied', current_order_id=? WHERE table_id=?",
                         (order_id, table_id))
        log(conn, f"ORDER_{status.upper()}",
            {"order_id": order_id, "table": table_id, "total": total,
             "approval": approval, "reasons": reasons})

    print(f"{'✅' if approved else '❌'} الطلب #{order_id} على {table_id}: {status} ({approval}) — الإجمالي {total:.2f}")
    return order_id, status


def close_order(conn, order_id):
    row = conn.execute("SELECT table_id, status FROM orders WHERE order_id=?", (order_id,)).fetchone()
    if row is None or row[1] != "approved":
        raise CafeError(f"لا يمكن إغلاق الطلب #{order_id} (غير موجود أو ليس معتمداً)")
    with conn:
        conn.execute("UPDATE orders SET status='paid', paid_at=? WHERE order_id=?", (now(), order_id))
        conn.execute("UPDATE cafe_tables SET status='free', current_order_id=NULL WHERE table_id=?", (row[0],))
        log(conn, "ORDER_PAID", {"order_id": order_id, "table": row[0]})
    print(f"💵 تم دفع الطلب #{order_id} وتحرير الطاولة {row[0]}")


# ---------------- 3) التصدير ----------------
def export_report(conn, path):
    sheets = {
        "menu":        "SELECT * FROM menu ORDER BY item_id",
        "tables":      "SELECT * FROM cafe_tables ORDER BY table_id",
        "orders":      "SELECT * FROM orders ORDER BY order_id",
        "order_lines": """SELECT oi.order_id, o.table_id, o.status, m.name, oi.qty,
                                 oi.unit_price, oi.line_total
                          FROM order_items oi JOIN orders o USING(order_id)
                          JOIN menu m USING(item_id) ORDER BY oi.order_id""",
        "audit_log":   "SELECT * FROM audit_log ORDER BY id",
    }
    with pd.ExcelWriter(path, engine="openpyxl") as w:
        for name, sql in sheets.items():
            pd.read_sql(sql, conn).to_excel(w, sheet_name=name, index=False)
    print(f"📊 تم تصدير التقرير: {path}")
    if DOWNLOAD_REPORT:
        try:
            from google.colab import files
            files.download(path)
        except ImportError:
            pass


# ---------------- التحقق ----------------
def verify(conn, initial_stock):
    print("\n🔎 التحقق من النتائج...")
    if RESET_DB:
        sold = pd.read_sql("""SELECT oi.item_id, SUM(oi.qty) AS sold FROM order_items oi
                              JOIN orders o USING(order_id)
                              WHERE o.status IN ('approved','paid') GROUP BY oi.item_id""",
                           conn).set_index("item_id")["sold"]
        current = pd.read_sql("SELECT item_id, stock FROM menu", conn).set_index("item_id")["stock"]
        for item_id, start in initial_stock.items():
            expected = start - int(sold.get(item_id, 0))
            assert current[item_id] == expected, f"مخزون {item_id}: {current[item_id]} ≠ {expected}"
        print("  ✔ المخزون = المخزون الأولي − الكميات المعتمدة (الطلبات المرفوضة لم تخصم شيئاً)")

    bad = conn.execute("""SELECT COUNT(*) FROM cafe_tables t
                          LEFT JOIN orders o ON o.order_id = t.current_order_id
                          WHERE (t.status='occupied' AND (o.status IS NULL OR o.status!='approved'))
                             OR (t.status='free' AND t.current_order_id IS NOT NULL)""").fetchone()[0]
    assert bad == 0, "حالة الطاولات غير متسقة مع الطلبات"
    print("  ✔ حالة الطاولات متسقة مع الطلبات المفتوحة")

    c2 = sqlite3.connect(DB_FILE)  # اتصال جديد يثبت أن البيانات محفوظة على القرص
    n_orders = c2.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
    c2.close()
    assert n_orders > 0
    print(f"  ✔ {n_orders} طلبات محفوظة فعلياً في {DB_FILE}")

    xl = pd.ExcelFile(REPORT_FILE)
    assert {"menu", "tables", "orders", "order_lines", "audit_log"} <= set(xl.sheet_names)
    print(f"  ✔ ملف التقرير {REPORT_FILE} يحتوي على كل الأوراق")
    print("🎉 كل الاختبارات نجحت.")


# ---------------- التشغيل التجريبي ----------------
menu_path = find_menu_file(MENU_FILE)
menu_df = load_menu(menu_path)
conn = init_db(menu_df)
initial_stock = dict(zip(menu_df["item_id"], menu_df["stock"]))
display(pd.read_sql("SELECT * FROM menu", conn)) if "display" in globals() else print(menu_df)

ids = pd.read_sql("SELECT item_id, price, stock FROM menu ORDER BY stock DESC", conn)
top, second = ids.iloc[0], ids.iloc[1]

# الطاولات الفعّالة (من الكاميرا أو الافتراضية)
tables = [r[0] for r in conn.execute("SELECT table_id FROM cafe_tables WHERE active=1 ORDER BY rowid")]
if not tables:
    raise CafeError("ما في ولا طاولة فعّالة")
table_a, table_b = tables[0], tables[min(2, len(tables) - 1)]

# طلب 1: صغير ← يُعتمد تلقائياً
o1, _ = place_order(conn, table_a, {top.item_id: 1, second.item_id: 1})

# اختبار قاعدة: طلب على طاولة مشغولة يجب أن يُرفض
try:
    place_order(conn, table_a, {top.item_id: 1})
except CafeError as e:
    print("✔ رفض متوقع:", e)

# دفع الطلب الأول وتحرير الطاولة
close_order(conn, o1)

# طلب 2: كبير مع خصم 15% ← يتوقف وينتظر موافقتك
top_stock = conn.execute("SELECT stock FROM menu WHERE item_id=?", (top.item_id,)).fetchone()[0]
big_qty = max(1, min(top_stock - 1, math.ceil((APPROVAL_THRESHOLD + 1) / max(top.price, 0.01))))
o2, s2 = place_order(conn, table_b, {top.item_id: big_qty, second.item_id: 2}, discount_pct=0.15)

export_report(conn, REPORT_FILE)
print("\nحالة الطاولات:")
print(pd.read_sql("SELECT * FROM cafe_tables", conn).to_string(index=False))
print("\nالطلبات:")
print(pd.read_sql("SELECT order_id, table_id, total, status, approval FROM orders", conn).to_string(index=False))
verify(conn, initial_stock)
