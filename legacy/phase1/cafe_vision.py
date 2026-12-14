# ============================================================
#  Smart Café OS — كشف الطاولات بالكاميرا (Computer Vision)
#  1) يكتشف الطاولات والكراسي من صورة/فيديو/كاميرا ← يعرف عدد الطاولات
#  2) يعرض النتيجة ويطلب موافقتك قبل الحفظ
#  3) يحفظ tables_layout.json (والكود الرئيسي يبني الطاولات منه)
#  4) monitor_once(): يعرف أي طاولة فيها ناس ويحدّث قاعدة البيانات
#
#  في Colab شغّل قبله مرة وحدة:   !pip -q install ultralytics
# ============================================================
import os, json, math, sqlite3
from datetime import datetime
import numpy as np
import cv2
from ultralytics import YOLO

# ---------------- الإعدادات ----------------
# صورة (.jpg/.png) أو فيديو (.mp4) أو رابط كاميرا مثل "rtsp://<user>:<pass>@<ip>/stream"
# (لا تكتب كلمة سر الكاميرا الحقيقية داخل الكود)
SOURCE       = globals().get("SOURCE", "cafe_snapshot.jpg")
CAMERA_ID    = "cam1"
MODEL_NAME   = "yolov8s.pt"      # بينزل تلقائياً أول مرة. أدق: yolov8m.pt (أبطأ)
LAYOUT_FILE  = "tables_layout.json"
DB_FILE      = "smart_cafe.db"
PREVIEW_FILE = "tables_preview.jpg"

CONF         = 0.25   # أقل ثقة لقبول كشف
N_FRAMES     = 15     # عدد اللقطات من الفيديو/الكاميرا (للصورة: لقطة وحدة)
MIN_SEEN     = 0.5    # الطاولة لازم تظهر بنص اللقطات على الأقل (يشيل الكشف الغلط)
MERGE_IOU    = 0.4    # كشفين متداخلين بهالنسبة = نفس الطاولة
TABLE_MARGIN = 0.35   # توسيع منطقة الطاولة لاحتساب الكراسي والناس حولها
VISION_AUTO_DECISION = None   # None = اسأل الإنسان | "yes" / "no" للاختبار

model = YOLO(MODEL_NAME)
CLS = {v: k for k, v in model.names.items()}
TABLE_CLS, CHAIR_CLS, PERSON_CLS = CLS["dining table"], CLS["chair"], CLS["person"]
IMG_EXT = (".jpg", ".jpeg", ".png", ".bmp", ".webp")


# ---------------- أدوات هندسية ----------------
def iou(a, b):
    x1, y1, x2, y2 = max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])
    inter = max(0, x2 - x1) * max(0, y2 - y1)
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


def center(b):
    return ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)


def expand(b, m):
    w, h = b[2] - b[0], b[3] - b[1]
    return [b[0] - w * m, b[1] - h * m, b[2] + w * m, b[3] + h * m]


def inside(pt, b):
    return b[0] <= pt[0] <= b[2] and b[1] <= pt[1] <= b[3]


def nearest_table(pt, boxes):
    """رقم الطاولة اللي النقطة جوّا منطقتها الموسّعة وأقرب لمركزها، أو None."""
    hits = [i for i, b in enumerate(boxes) if inside(pt, expand(b, TABLE_MARGIN))]
    return min(hits, key=lambda i: math.dist(pt, center(boxes[i])), default=None)


# ---------------- قراءة الصور ----------------
def read_frames(source, n):
    if str(source).lower().endswith(IMG_EXT):
        img = cv2.imread(source)
        if img is None:
            raise FileNotFoundError(f"ما قدرت أفتح الصورة: {source}")
        return [img]
    cap = cv2.VideoCapture(source)
    if not cap.isOpened():
        raise FileNotFoundError(f"ما قدرت أفتح الفيديو/الكاميرا: {source}")
    frames, total = [], int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    if total > 0:   # ملف فيديو: لقطات موزعة على طوله
        for idx in np.linspace(0, total - 1, n).astype(int):
            cap.set(cv2.CAP_PROP_POS_FRAMES, int(idx))
            ok, f = cap.read()
            if ok:
                frames.append(f)
    else:           # بث مباشر: لقطة كل 10 إطارات
        for i in range(n * 10):
            ok, f = cap.read()
            if not ok:
                break
            if i % 10 == 0:
                frames.append(f)
    cap.release()
    if not frames:
        raise RuntimeError("ما وصلت أي لقطة من المصدر")
    return frames


def detect(frame, cls_id):
    r = model.predict(frame, conf=CONF, classes=[cls_id], verbose=False)[0]
    return [[float(v) for v in b.xyxy[0].tolist()] for b in r.boxes]


# ---------------- 1) كشف الطاولات ----------------
def detect_tables(frames):
    clusters = []   # كل مجموعة = طاولة وحدة شفناها بأكتر من لقطة
    for fi, frame in enumerate(frames):
        for box in detect(frame, TABLE_CLS):
            mean = lambda c: np.mean(c["boxes"], axis=0).tolist()
            best = max(clusters, key=lambda c: iou(mean(c), box), default=None)
            if best is not None and iou(mean(best), box) >= MERGE_IOU:
                best["boxes"].append(box)
                best["frames"].add(fi)
            else:
                clusters.append({"boxes": [box], "frames": {fi}})

    need = max(1, math.ceil(MIN_SEEN * len(frames)))
    boxes = [np.mean(c["boxes"], axis=0).tolist() for c in clusters if len(c["frames"]) >= need]

    # ترتيب من فوق لتحت ومن اليسار لليمين، بعدين ترقيم T1, T2, ...
    row_h = frames[0].shape[0] * 0.15
    boxes.sort(key=lambda b: (int(center(b)[1] // row_h), center(b)[0]))

    # الكراسي: كل كرسي بينحسب لأقرب طاولة، ونأخذ أعلى عدد ظهر بأي لقطة
    seats = [0] * len(boxes)
    for frame in frames:
        counts = [0] * len(boxes)
        for chair in detect(frame, CHAIR_CLS):
            t = nearest_table(center(chair), boxes)
            if t is not None:
                counts[t] += 1
        seats = [max(a, b) for a, b in zip(seats, counts)]

    h, w = frames[0].shape[:2]
    return [{"table_id": f"T{i + 1}", "camera": CAMERA_ID,
             "bbox": [round(v / s, 4) for v, s in zip(b, (w, h, w, h))],   # نسبي (0-1)
             "seats": seats[i]}
            for i, b in enumerate(boxes)]


def to_pixels(bbox, frame):
    h, w = frame.shape[:2]
    return [bbox[0] * w, bbox[1] * h, bbox[2] * w, bbox[3] * h]


def draw_preview(frame, layout, path, occupied=None):
    img = frame.copy()
    for t in layout:
        x1, y1, x2, y2 = map(int, to_pixels(t["bbox"], frame))
        busy = occupied and occupied.get(t["table_id"])
        color = (0, 0, 255) if busy else (0, 200, 0)
        cv2.rectangle(img, (x1, y1), (x2, y2), color, 3)
        cv2.putText(img, f'{t["table_id"]} ({t["seats"]} chairs)', (x1, max(25, y1 - 8)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.8, color, 2)
    cv2.imwrite(path, img)
    try:
        from IPython.display import Image, display
        display(Image(path))
    except ImportError:
        pass
    print(f"🖼️  الصورة محفوظة: {path}")


# ---------------- 2) موافقة بشرية ----------------
def confirm_layout(layout):
    print("\n" + "=" * 60)
    print(f"⏸️  الكاميرا اكتشفت {len(layout)} طاولة:")
    for t in layout:
        print(f"  • {t['table_id']}: {t['seats']} كرسي")
    print("شوف الصورة فوق: كل مربع أخضر = طاولة.")
    print("=" * 60)
    if VISION_AUTO_DECISION in ("yes", "no"):
        return VISION_AUTO_DECISION == "yes"
    while True:
        ans = input("هل العدد صحيح وبدك تحفظه؟ (yes / no): ").strip().lower()
        if ans in ("yes", "y", "نعم"):
            return True
        if ans in ("no", "n", "لا"):
            return False


# ---------------- 3) الحفظ ----------------
def save_layout(layout):
    data = {"created_at": datetime.now().isoformat(timespec="seconds"),
            "camera": CAMERA_ID, "tables": layout}
    with open(LAYOUT_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print(f"💾 تم حفظ {len(layout)} طاولة في {LAYOUT_FILE}")


def _ensure_columns(conn):
    cols = {r[1] for r in conn.execute("PRAGMA table_info(cafe_tables)")}
    for col, typ in [("active", "INTEGER NOT NULL DEFAULT 1"), ("bbox", "TEXT"),
                     ("camera_occupied", "INTEGER"), ("camera_seen_at", "TEXT")]:
        if col not in cols:
            conn.execute(f"ALTER TABLE cafe_tables ADD COLUMN {col} {typ}")


def sync_db(layout):
    """إذا قاعدة البيانات موجودة: يضيف الطاولات الجديدة ويوقف اللي ما عادت موجودة."""
    if not os.path.exists(DB_FILE):
        print("ℹ️  قاعدة البيانات لسا مش موجودة؛ الكود الرئيسي رح يبني الطاولات من الملف.")
        return
    conn = sqlite3.connect(DB_FILE)
    _ensure_columns(conn)
    ids = [t["table_id"] for t in layout]
    with conn:
        for t in layout:
            conn.execute("""INSERT INTO cafe_tables(table_id, seats, bbox, active) VALUES (?,?,?,1)
                            ON CONFLICT(table_id) DO UPDATE SET
                                seats=excluded.seats, bbox=excluded.bbox, active=1""",
                         (t["table_id"], t["seats"], json.dumps(t["bbox"])))
        q = ",".join("?" * len(ids))
        conn.execute(f"UPDATE cafe_tables SET active=0 WHERE table_id NOT IN ({q}) AND status='free'", ids)
        kept = conn.execute(f"SELECT table_id FROM cafe_tables WHERE table_id NOT IN ({q}) AND status!='free'",
                            ids).fetchall()
        conn.execute("INSERT INTO audit_log(ts, event, details) VALUES (?,?,?)",
                     (datetime.now().isoformat(timespec="seconds"), "TABLES_FROM_CAMERA",
                      json.dumps({"camera": CAMERA_ID, "tables": ids}, ensure_ascii=False)))
    if kept:
        print(f"⚠️ طاولات مش ظاهرة بالكاميرا بس عليها طلب مفتوح، خليتها فعّالة: {[k[0] for k in kept]}")
    conn.close()
    print(f"🗄️  تم تحديث الطاولات في {DB_FILE}")


# ---------------- 4) مراقبة الطاولات (مين قاعد وين) ----------------
def occupancy(frame, layout):
    """{table_id: True/False} — هل في ناس على كل طاولة."""
    boxes = [to_pixels(t["bbox"], frame) for t in layout]
    people = [0] * len(layout)
    for p in detect(frame, PERSON_CLS):
        t = nearest_table(center(p), boxes)
        if t is not None:
            people[t] += 1
    return {t["table_id"]: people[i] > 0 for i, t in enumerate(layout)}


def monitor_once(source=None):
    with open(LAYOUT_FILE, encoding="utf-8") as f:
        layout = json.load(f)["tables"]
    frame = read_frames(source or SOURCE, 1)[0]
    occupied = occupancy(frame, layout)
    draw_preview(frame, layout, "tables_live.jpg", occupied)

    if not os.path.exists(DB_FILE):
        print(occupied)
        return occupied
    conn = sqlite3.connect(DB_FILE)
    _ensure_columns(conn)
    now = datetime.now().isoformat(timespec="seconds")
    with conn:
        for tid, busy in occupied.items():
            conn.execute("UPDATE cafe_tables SET camera_occupied=?, camera_seen_at=? WHERE table_id=?",
                         (int(busy), now, tid))
    rows = conn.execute("SELECT table_id, status, camera_occupied FROM cafe_tables WHERE active=1").fetchall()
    conn.close()

    print("\nحالة الطاولات (الكاميرا مقابل الطلبات):")
    for tid, status, cam in rows:
        note = ""
        if cam == 1 and status == "free":
            note = "  ⚠️ في ناس قاعدين بدون طلب"
        elif cam == 0 and status == "occupied":
            note = "  ⚠️ في طلب مفتوح والطاولة فاضية (يمكن ما دفعوا؟)"
        print(f"  {tid}: كاميرا={'مشغولة' if cam else 'فاضية'} | نظام={status}{note}")
    return occupied


# ---------------- التشغيل ----------------
def run():
    frames = read_frames(SOURCE, N_FRAMES)
    print(f"📷 تم أخذ {len(frames)} لقطة من {SOURCE}")
    layout = detect_tables(frames)
    if not layout:
        print("❌ ما اكتشفت أي طاولة. جرّب صورة أوضح، زاوية من فوق بشكل مائل، أو قلّل CONF.")
        return
    draw_preview(frames[len(frames) // 2], layout, PREVIEW_FILE)
    if confirm_layout(layout):
        save_layout(layout)
        sync_db(layout)
    else:
        print("❌ ما انحفظ شي. عدّل الإعدادات (CONF, MIN_SEEN) أو جرّب صورة تانية.")


if __name__ == "__main__":   # بخلية Colab بيشتغل؛ عند import (للاختبار) ما بيشتغل
    run()
