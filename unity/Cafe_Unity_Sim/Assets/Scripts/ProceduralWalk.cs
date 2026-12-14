// ProceduralWalk.cs — مشي بدون أنيميشن: يحرك عظام الرجلين والذراعين حسب سرعة الشخصية.
// أسماء العظام المدعومة: leg_L / leg.L, shin_L (الركبة), arm_L / arm.L, body / hips
// الجلوس: الفخذ 90° لقدّام + الساق 90° لتحت (ركبة مثنية 90°) والجذع عمودي.
using UnityEngine;

public class ProceduralWalk : MonoBehaviour
{
    public float swingAngle = 30f;
    public float stepsPerMeter = 1.6f;
    public float bobHeight = 0.03f;
    public bool sitting;
    public bool raiseHand;      // رفع اليد اليمنى (استدعاء النادل)
    public bool carrying;       // الذراعين لقدّام (يحمل صينية/صندوق)
    public bool wipe;           // حركة مسح (فوطة)
    public bool mop;            // مسح أرض (ممسحة بالإيدين)
    public bool reach;          // مدّ الإيد لقدّام (تنزيل غرض، تحضير، ترتيب رف)
    public bool carryOneHand;   // حمل غرض صغير بإيد وحدة (بدون صينية)

    Transform legL, legR, shinL, shinR, armL, armR, hips;
    Quaternion rLegL, rLegR, rShinL, rShinR, rArmL, rArmR, rHips;
    public float sitHipAngle = 90f, sitKneeAngle = 90f, walkKneeBend = 35f;
    Vector3 hipsRest, lastPos;
    float phase, speedSmooth;
    public float HipHeight { get; private set; } = 0.8f;

    void Awake()
    {
        legL = Find("leg_L", "leg.L"); legR = Find("leg_R", "leg.R");
        shinL = Find("shin_L", "shin.L"); shinR = Find("shin_R", "shin.R");
        armL = Find("arm_L", "arm.L"); armR = Find("arm_R", "arm.R");
        hips = Find("hips", "body");
        if (legL) { rLegL = legL.localRotation; HipHeight = Mathf.Max(0.3f, legL.position.y - transform.position.y); }
        if (legR) rLegR = legR.localRotation;
        if (armL) rArmL = armL.localRotation;
        if (armR) rArmR = armR.localRotation;
        if (shinL) rShinL = shinL.localRotation;
        if (shinR) rShinR = shinR.localRotation;
        if (hips) { hipsRest = hips.localPosition; rHips = hips.localRotation; }
        lastPos = transform.position;
    }

    Transform Find(string a, string b)
    {
        foreach (var t in GetComponentsInChildren<Transform>(true))
            if (t.name == a || t.name == b || t.name.EndsWith(":" + a)) return t;
        return null;
    }

    void LateUpdate()
    {
        Vector3 d = transform.position - lastPos; d.y = 0;
        lastPos = transform.position;
        float speed = d.magnitude / Mathf.Max(Time.deltaTime, 1e-4f);
        speedSmooth = Mathf.Lerp(speedSmooth, speed, 10f * Time.deltaTime);
        phase += speedSmooth * stepsPerMeter * Mathf.PI * Time.deltaTime;

        float k = Mathf.Clamp01(speedSmooth / 0.5f);
        float a = Mathf.Sin(phase) * swingAngle * k;
        if (hips) hips.localRotation = rHips;   // الجذع دايماً عمودي
        if (sitting)
        {
            Swing(legL, rLegL, sitHipAngle); Swing(legR, rLegR, sitHipAngle);
            Swing(shinL, rShinL, -sitKneeAngle); Swing(shinR, rShinR, -sitKneeAngle);
        }
        else
        {
            Swing(legL, rLegL, a); Swing(legR, rLegR, -a);
            // ثني خفيف للركبة وقت الرجل ترجع لقدّام
            Swing(shinL, rShinL, -Mathf.Max(0, Mathf.Sin(phase + 1.2f)) * walkKneeBend * k);
            Swing(shinR, rShinR, -Mathf.Max(0, -Mathf.Sin(phase + 1.2f)) * walkKneeBend * k);
        }

        float armA = -a * 0.7f, armB = a * 0.7f, sideB = 0, sideA = 0;
        if (carrying) { if (carryOneHand) { armB = 55; armA = -a * 0.4f; } else { armA = 62; armB = 62; sideA = -8; sideB = 8; } }   // صينية: الإيدين تحت من الجنبين
        if (reach) { armB = 75 + Mathf.Sin(Time.time * 4f) * 6f; if (!carrying) armA = 45; }                                      // مدّ الإيد (تنزيل/تحضير)
        if (wipe) { float w = Time.time * 5f; armB = 62 + Mathf.Sin(w) * 14f; sideB = Mathf.Cos(w) * 22f; armA = carrying ? 62 : 25; }   // ماسك الصينية بالإيد الثانية             // دواير مع الفوطة
        if (mop) { float m = Mathf.Sin(Time.time * 3.2f); armA = 40 + m * 8f; armB = 55 + m * 8f; sideA = m * 15f; sideB = m * 15f; }
        RotateTwo(armL, rArmL, armA, -sideA);
        if (raiseHand) SwingSide(armR, rArmR, 160);
        else RotateTwo(armR, rArmR, armB, sideB);

        if (hips) hips.localPosition = sitting ? hipsRest : hipsRest + Vector3.up * Mathf.Abs(Mathf.Sin(phase)) * bobHeight * k;
    }

    // دوران حول محور الشخصية الأفقي (لقدّام/لورا). موجب = لقدّام
    void Swing(Transform b, Quaternion rest, float angle) => Rotate(b, rest, -angle, transform.right);
    void SwingSide(Transform b, Quaternion rest, float angle) => Rotate(b, rest, angle, transform.forward);

    // لقدّام + للجنب مع بعض (حركة الفوطة/الممسحة)
    void RotateTwo(Transform b, Quaternion rest, float fwd, float side)
    {
        if (!b) return;
        Quaternion parentRot = b.parent ? b.parent.rotation : Quaternion.identity;
        Vector3 ax1 = Quaternion.Inverse(parentRot * rest) * transform.right, ax2 = Quaternion.Inverse(parentRot * rest) * transform.forward;
        b.localRotation = rest * Quaternion.AngleAxis(-fwd, ax1) * Quaternion.AngleAxis(side, ax2);
    }

    void Rotate(Transform b, Quaternion rest, float angle, Vector3 worldAxis)
    {
        if (!b) return;
        Quaternion parentRot = b.parent ? b.parent.rotation : Quaternion.identity;
        Vector3 axis = Quaternion.Inverse(parentRot * rest) * worldAxis;
        b.localRotation = rest * Quaternion.AngleAxis(angle, axis);
    }
}
