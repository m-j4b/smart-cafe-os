// StaffLabel.cs — رقم صغير فوق راس الموظف (من رسالة staff_stats): بيلف لكل كاميرا وقت ما ترسم،
// حجمه بيكبر مع البعد عشان يضل مقروء بالـ CCTV، ومخفي وقت توليد داتا YOLO.
using System.Collections.Generic;
using System.Text;
using UnityEngine;

public class StaffLabel : MonoBehaviour
{
    static readonly List<StaffLabel> all = new List<StaffLabel>();
    static Font font;
    static YoloDatasetCapture ds;

    TextMesh text, shadow;
    MeshRenderer rText, rShadow;
    float height = 2.2f;

    // مطفي: العدّاد صار من الكمبيوتر فيجن (YOLO) وبيترسم بالداشبورد فوق صورة الكاميرا، مش جوّا المشهد
    // (كمان الكتابة بالمشهد بتخرب صور YOLO). خليه true بس للتجربة.
    public static bool Enabled = false;

    public static void Set(StaffAgent s, string label)
    {
        if (!s || !Enabled) return;
        var l = s.GetComponent<StaffLabel>();
        if (!l) l = s.gameObject.AddComponent<StaffLabel>();
        l.Show(s.staffId + "  " + Clean(label, s.staffId));
    }

    // TextMesh ما بيرسم إيموجي ولا بيشبك العربي: بنحوّل الرموز لكلمات قصيرة
    static readonly Dictionary<string, string> Words = new Dictionary<string, string> {
        { "☕", "Drinks " }, { "🍽", "Orders " }, { "🪑", "Tables " }, { "🧾", "Bills " }, { "💵", "Bills " }, { "💳", "Bills " },
        { "🍳", "Dishes " }, { "🥘", "Dishes " }, { "🍲", "Dishes " }, { "🧹", "Chores " }, { "🧽", "Chores " } };

    static string Clean(string label, string id)
    {
        if (string.IsNullOrEmpty(label)) return "";
        foreach (var kv in Words) label = label.Replace(kv.Key, kv.Value);
        var sb = new StringBuilder();
        for (int i = 0; i < label.Length; i++)
        {
            char c = label[i];
            if (char.IsSurrogate(c) || c == '️' || c == '‍') continue;     // باقي الإيموجي
            if (c >= '؀' && c <= 'ۿ') continue;                           // عربي (ما بينرسم صح هون)
            sb.Append(c);
        }
        var s = sb.ToString().Replace("  ", " ").Trim();
        if (s.Length > 0 && char.IsDigit(s[0]))   // بس رقم: نحط كلمة حسب الدور
            s = (id == "K1" ? "Drinks " : id == "K2" ? "Dishes " : id == "C" ? "Bills " : "Orders ") + s;
        return s;
    }

    void Awake()
    {
        if (!font) font = Resources.GetBuiltinResource<Font>("LegacyRuntime.ttf");
        var top = 2.0f;
        foreach (var r in GetComponentsInChildren<Renderer>()) top = Mathf.Max(top, r.bounds.max.y - transform.position.y);
        height = Mathf.Min(top, 2.4f) + 0.3f;
        shadow = Make("StaffLabelShadow", new Color(0, 0, 0, 0.85f), out rShadow);
        text = Make("StaffLabel", new Color(1f, 0.92f, 0.35f), out rText);
        all.Add(this);
    }

    void OnDestroy() { all.Remove(this); }

    TextMesh Make(string name, Color c, out MeshRenderer mr)
    {
        var go = new GameObject(name);
        go.transform.SetParent(transform, false);
        var tm = go.AddComponent<TextMesh>();
        tm.font = font; tm.fontSize = 64; tm.characterSize = 0.05f;
        tm.anchor = TextAnchor.LowerCenter; tm.alignment = TextAlignment.Center; tm.fontStyle = FontStyle.Bold;
        tm.color = c;
        mr = go.GetComponent<MeshRenderer>();
        if (font) mr.sharedMaterial = font.material;
        mr.shadowCastingMode = UnityEngine.Rendering.ShadowCastingMode.Off; mr.receiveShadows = false;
        return tm;
    }

    void Show(string s) { text.text = s; shadow.text = s; }

    void LateUpdate()
    {
        if (!ds) ds = FindFirstObjectByType<YoloDatasetCapture>();
        bool hide = (ds && ds.Running) || string.IsNullOrEmpty(text.text);
        rText.enabled = rShadow.enabled = !hide;
    }

    // كل كاميرا (الظاهرة + كاميرات التحليل + الـ POV) بتشوف الرقم قبالها
    [RuntimeInitializeOnLoadMethod]
    static void Hook() { Camera.onPreCull -= Face; Camera.onPreCull += Face; }

    static void Face(Camera cam)
    {
        if (!cam) return;
        foreach (var l in all)
        {
            if (!l || !l.text) continue;
            var anchor = l.transform.position + Vector3.up * l.height;
            float d = Vector3.Distance(cam.transform.position, anchor);
            float scale = Mathf.Clamp(d * 0.12f, 0.35f, 2.2f);                       // تقريباً نفس الحجم على الشاشة
            var rot = Quaternion.LookRotation(anchor - cam.transform.position, cam.transform.up);
            l.text.transform.SetPositionAndRotation(anchor, rot);
            l.text.transform.localScale = Vector3.one * scale / Mathf.Max(0.01f, l.transform.lossyScale.y);
            l.shadow.transform.SetPositionAndRotation(anchor + rot * new Vector3(0.012f, -0.012f, 0.01f) * scale, rot);
            l.shadow.transform.localScale = l.text.transform.localScale;
        }
    }
}
