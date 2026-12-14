# ============================================================
#  Smart Café OS — اختبار كشف الطاولات على صور Blender
#  بيقارن شو شاف cafe_vision.py مع الحقيقة (ground_truth.json):
#    - كم طاولة اكتشف من الحقيقية، وكم كشف غلط
#    - عدد الكراسي صح؟   - الطاولة مشغولة/فاضية صح؟
#
#  بـ Colab:
#    !pip -q install ultralytics
#    ارفع: cafe_vision.py + test_with_blender.py + cafe_sim.zip
#    !unzip -q -o cafe_sim.zip
#    %run test_with_blender.py
# ============================================================
import os, json
import cv2
import pandas as pd
import cafe_vision as V

SIM_DIR   = "cafe_sim"       # المجلد اللي فيه الصور و ground_truth.json
OUT_DIR   = "eval_results"   # صور المقارنة
MATCH_IOU = 0.3              # تداخل كافي لنعتبر الكشف هو نفس الطاولة الحقيقية


def match(gt, det):
    pairs, used = [], set()
    for g in gt:
        cands = [(V.iou(g["bbox"], d["bbox"]), j) for j, d in enumerate(det) if j not in used]
        score, j = max(cands, default=(0, None))
        if j is not None and score >= MATCH_IOU:
            used.add(j)
            pairs.append((g, det[j]))
    return pairs


def draw(img, gt, det, occ, path):
    out = img.copy()
    h, w = out.shape[:2]
    px = lambda b: (int(b[0] * w), int(b[1] * h), int(b[2] * w), int(b[3] * h))
    for g in gt:   # أزرق = الحقيقة
        x1, y1, x2, y2 = px(g["bbox"])
        cv2.rectangle(out, (x1, y1), (x2, y2), (255, 120, 0), 2)
        cv2.putText(out, f'GT {g["seats"]}ch{" busy" if g["occupied"] else ""}', (x1, min(h - 5, y2 + 18)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 120, 0), 1)
    for d in det:  # أخضر = اكتشفها وفاضية، أحمر = اكتشفها ومشغولة
        x1, y1, x2, y2 = px(d["bbox"])
        color = (0, 0, 255) if occ.get(d["table_id"]) else (0, 200, 0)
        cv2.rectangle(out, (x1, y1), (x2, y2), color, 3)
        cv2.putText(out, f'{d["table_id"]} {d["seats"]}ch', (x1, max(15, y1 - 6)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.6, color, 2)
    cv2.imwrite(path, out)


def main():
    with open(os.path.join(SIM_DIR, "ground_truth.json"), encoding="utf-8") as f:
        data = json.load(f)
    os.makedirs(OUT_DIR, exist_ok=True)
    rows = []
    for sc in data["scenes"]:
        img = cv2.imread(os.path.join(SIM_DIR, sc["image"]))
        if img is None:
            print(f"⚠️ الصورة مش موجودة: {sc['image']}")
            continue
        gt = [t for t in sc["tables"] if t["visible"]]
        det = V.detect_tables([img])
        occ = V.occupancy(img, det) if det else {}
        pairs = match(gt, det)
        rows.append({
            "image": sc["image"],
            "real": len(gt),
            "detected": len(det),
            "matched": len(pairs),
            "missed": len(gt) - len(pairs),
            "false": len(det) - len(pairs),
            "seats_ok": sum(d["seats"] == g["seats"] for g, d in pairs),
            "busy_ok": sum(occ.get(d["table_id"]) == g["occupied"] for g, d in pairs),
        })
        draw(img, gt, det, occ, os.path.join(OUT_DIR, "eval_" + sc["image"]))

    if not rows:
        print("❌ ما في صور للاختبار.")
        return None
    df = pd.DataFrame(rows)
    print(df.to_string(index=False))
    t = df.sum(numeric_only=True)
    recall = t.matched / max(t.real, 1)
    precision = t.matched / max(t.detected, 1)
    exact = (df.real == df.detected).mean()
    print("\n" + "=" * 60)
    print(f"📊 اكتشف {t.matched} من {t.real} طاولة حقيقية ({recall:.0%})")
    print(f"   كشف غلط: {t.false} (دقة {precision:.0%})")
    print(f"   صور عدد طاولاتها طلع مضبوط: {exact:.0%}")
    if t.matched:
        print(f"   عدد الكراسي صح: {t.seats_ok / t.matched:.0%}")
        print(f"   مشغولة/فاضية صح: {t.busy_ok / t.matched:.0%}")
    print("=" * 60)
    if recall < 0.8:
        print("💡 كتير طاولات ما انكشفت: جرّب موديلات واقعية بـ Blender (ASSETS)، "
              "أو قلّل CONF بـ cafe_vision.py، أو MODEL_NAME = 'yolov8m.pt'.")
    if t.false > 0:
        print("💡 في كشف غلط: ارفع CONF شوي، أو شوف صور eval_results لتعرف شو اللي انحسب طاولة.")
    print(f"🖼️  صور المقارنة بـ {OUT_DIR}/ (أزرق = الحقيقة، أخضر/أحمر = اللي اكتشفه)")
    df.to_csv(os.path.join(OUT_DIR, "eval_summary.csv"), index=False)
    return df


if __name__ == "__main__":
    main()
