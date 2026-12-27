// CafeTable.cs — طاولة: الكراسي حولها، حالتها، ولمبة LED فوقها بلون الحالة.
using System.Collections.Generic;
using UnityEngine;

public enum TableState { Free, Occupied, NeedsCleaning, Spill, Reserved, LeftBehind }

public class CafeTable : MonoBehaviour
{
    public string id = "T1";
    [Header("عدّلها حسب طاولات الكافيه")]
    public int seats = 4;
    public float seatRadius = 0.7f;     // بعد الكرسي عن مركز الطاولة
    public float tableHeight = 0.742f;   // ارتفاع سطح الطاولة
    public bool accessible = true;      // مناسبة لكرسي متحرك
    public List<Transform> seatPoints = new List<Transform>();       // كراسي حقيقية (من نقاط MK_Tn_Sk)
    public List<Transform> wheelchairPoints = new List<Transform>(); // أماكن كرسي متحرك (MK_Tn_Wk)

    public TableState state = TableState.Free;
    public readonly List<CustomerAgent> guests = new List<CustomerAgent>();
    public readonly List<GameObject> items = new List<GameObject>();
    public GameObject spill, leftItem;

    // ---------------- لمبة الطاولة (ديكور صغير على الطاولة = نفس LED الأردوينو الحقيقي، lamp_contract.md)
    // الموديل من Blender: Lamp_T<n> (فيه Lamp_T<n>_Glow) + NFC_Sign_T<n>. إذا المشهد قديم بتنعمل لمبة صغيرة وقت التشغيل.
    Renderer led; Light ledLight; Material ledMat;
    Color lampColor = Color.green; string lampPattern = "solid";
    public string lampState = "free";
    float serverLampAt = -999f;                                   // آخر مرة الخادم حدد اللون
    // متصل والخادم بيبعت اللمبات (كل 5 ثواني): يونيتي بيعرض لونه بالزبط وما بيحط ولا لون من عنده (حتى طاولة "جرّب بنفسك")
    bool ServerControls => Time.unscaledTime - serverLampAt < 90f || (CafeSim.I && CafeSim.I.LampsFromServer);

    static Dictionary<string, Transform> sceneByName;
    [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.SubsystemRegistration)] static void ResetCache() { sceneByName = null; }
    static Transform FindInScene(string name)
    {
        if (sceneByName == null)
        {
            sceneByName = new Dictionary<string, Transform>();
            foreach (var t in Object.FindObjectsByType<Transform>(FindObjectsInactive.Include, FindObjectsSortMode.None))
                if (!sceneByName.ContainsKey(t.name)) sceneByName[t.name] = t;
        }
        return sceneByName.TryGetValue(name, out var r) && r ? r : null;
    }

    void Start()
    {
        var glow = FindInScene("Lamp_" + id + "_Glow");
        if (glow) led = glow.GetComponent<Renderer>();
        if (!led)
        {   // احتياط: لمبة صغيرة بنص الطاولة (قاعدة + كرة مضوية)
            var root = new GameObject("Lamp_" + id + "_Runtime"); root.transform.SetParent(transform, false);
            root.transform.position = TopCenter;
            var b = GameObject.CreatePrimitive(PrimitiveType.Cylinder); Destroy(b.GetComponent<Collider>());
            b.transform.SetParent(root.transform, false); b.transform.localScale = new Vector3(0.07f, 0.01f, 0.07f); b.transform.localPosition = Vector3.up * 0.01f;
            b.GetComponent<Renderer>().material = CafeSim.MakeMat(new Color(0.15f, 0.12f, 0.1f));
            var s = GameObject.CreatePrimitive(PrimitiveType.Sphere); Destroy(s.GetComponent<Collider>());
            s.name = "Lamp_" + id + "_Glow"; s.transform.SetParent(root.transform, false);
            s.transform.localScale = new Vector3(0.06f, 0.08f, 0.06f); s.transform.localPosition = Vector3.up * 0.06f;
            led = s.GetComponent<Renderer>();
        }
        ledMat = CafeSim.MakeMat(Color.green, true);
        led.material = ledMat;
        led.shadowCastingMode = UnityEngine.Rendering.ShadowCastingMode.Off;
        var lg = new GameObject("Lamp_" + id + "_Light"); lg.transform.SetParent(led.transform, false);
        lg.transform.position = led.bounds.center + Vector3.up * 0.03f;
        ledLight = lg.AddComponent<Light>(); ledLight.type = LightType.Point; ledLight.range = 0.6f; ledLight.intensity = 1.2f; ledLight.shadows = LightShadows.None;
        SetState(state);
    }

    public float lastChange = -999f;                              // آخر تغيير محلي (المزامنة مع الخادم بتستنى شوي بعده)
    public void SetState(TableState s)
    {
        if (state != s) lastChange = Time.unscaledTime;
        state = s;
        if (ServerControls) return;                               // الخادم هو اللي بيقرر اللون
        // نفس ألوان الداشبورد/الأردوينو بالزبط (lamps.py) لما الخادم مش متصل
        Color c = s switch
        {
            TableState.Free => Rgb(0, 200, 60),
            TableState.Occupied => Rgb(255, 255, 255),
            TableState.NeedsCleaning => Rgb(255, 80, 0),
            TableState.Spill => Rgb(255, 0, 0),
            TableState.Reserved => Rgb(0, 60, 255),
            TableState.LeftBehind => Rgb(160, 0, 255),
            _ => Rgb(255, 255, 255)
        };
        SetLampLocal(c, s == TableState.Spill ? "fast" : s == TableState.LeftBehind ? "blink" : "solid");
    }

    public static Color Rgb(int r, int g, int b) => new Color(r / 255f, g / 255f, b / 255f);

    /// من الخادم: {"type":"table_lamp","table":"T3","state":"call","rgb":[0,220,255],"pattern":"blink"}
    public void SetLamp(Color c, string pattern, string st)
    {
        serverLampAt = Time.unscaledTime;
        lampState = string.IsNullOrEmpty(st) ? lampState : st;
        SetLampLocal(c, pattern);
    }

    void SetLampLocal(Color c, string pattern) { lampColor = c; lampPattern = string.IsNullOrEmpty(pattern) ? "solid" : pattern; }

    // القديم (agent_action led_set): لون بالاسم + وميض
    public void SetLed(string color, bool blink)
    {
        Color c = color switch
        {
            "green" => Color.green, "orange" => new Color(1f, 0.6f, 0f), "yellow" => Color.yellow, "red" => Color.red,
            "cyan" => Color.cyan, "purple" => new Color(0.6f, 0.2f, 1f), "blue" => new Color(0.2f, 0.4f, 1f), "off" => Color.black,
            _ => Color.white
        };
        SetLampLocal(c, blink ? "blink" : "solid");
    }

    void Update()
    {
        guests.RemoveAll(g => !g);                                // زبون انمسح (طلع): ما يضل محسوب عالطاولة
        if (!ledMat) return;
        float t = Time.unscaledTime, k = lampPattern switch
        {
            "blink" => Mathf.Repeat(t, 1f) < 0.5f ? 1f : 0.08f,                // 1 Hz
            "fast" => Mathf.Repeat(t * 3f, 1f) < 0.5f ? 1f : 0.08f,            // 3 Hz (انسكاب)
            "pulse" => 0.3f + 0.7f * (0.5f + 0.5f * Mathf.Sin(t * Mathf.PI)),  // تنفّس ناعم (الطلب جاهز)
            _ => 1f
        };
        var sim = CafeSim.I;
        if (sim && !ServerControls && !sim.dayRunning && guests.Count == 0 && state != TableState.Spill && state != TableState.LeftBehind) k = 0f;   // الكافيه مسكر والطاولة فاضية: اللمبة طافية
        var c = lampColor * k; c.a = 1f;
        ledMat.color = Color.Lerp(new Color(0.12f, 0.12f, 0.12f), lampColor, k);
        if (ledMat.HasProperty("_EmissionColor")) ledMat.SetColor("_EmissionColor", c * 1.6f);
        if (ledLight) { ledLight.color = lampColor; ledLight.intensity = 1.4f * k; ledLight.enabled = k > 0.05f && lampColor.maxColorComponent > 0.02f; }
    }

    public int SeatCount => seatPoints.Count > 0 ? seatPoints.Count + wheelchairPoints.Count : seats;

    Transform Point(int i)
    {
        if (seatPoints.Count == 0) return null;
        if (i < seatPoints.Count) return seatPoints[i];
        int w = i - seatPoints.Count;
        return w < wheelchairPoints.Count ? wheelchairPoints[w] : null;
    }

    Vector3 Dir(int i)
    {
        var p = Point(i);
        if (p) { var d = p.position - transform.position; d.y = 0; return d.sqrMagnitude > 1e-4f ? d.normalized : transform.forward; }
        float ang = (360f / Mathf.Max(1, seats)) * i;
        return transform.rotation * (Quaternion.Euler(0, ang, 0) * Vector3.forward);
    }

    /// وين يطلّع الزبون القاعد على الكرسي i: لنص الطاولة الدايرية، وبالطاولة الطويلة لقدّام (عمودي على الطرف اللي قاعد عنده)
    public Vector3 FacingFrom(int i)
    {
        var d = transform.position - SeatPos(i); d.y = 0;
        float mx = 0.01f, mz = 0.01f;                               // نص طول/عرض الطاولة من أماكن كراسيها
        for (int k = 0; k < SeatCount; k++) { var q = transform.InverseTransformPoint(SeatPos(k)); mx = Mathf.Max(mx, Mathf.Abs(q.x)); mz = Mathf.Max(mz, Mathf.Abs(q.z)); }
        var l = -transform.InverseTransformPoint(SeatPos(i)); l.y = 0;
        bool longTable = mx > 1.4f * mz || mz > 1.4f * mx;
        if (longTable) { if (Mathf.Abs(l.x) / mx > Mathf.Abs(l.z) / mz) l.z = 0; else l.x = 0; }
        var w = transform.TransformDirection(l); w.y = 0;
        return w.sqrMagnitude > 1e-4f ? w.normalized : d.normalized;
    }

    public Vector3 SeatPos(int i) { var p = Point(i); return p ? p.position : transform.position + Dir(i) * seatRadius; }
    public Vector3 ApproachPos(int i) => SeatPos(i) + Dir(i) * 0.5f;
    public Vector3 ServicePos { get { int n = Mathf.Max(1, SeatCount); var d = (Dir(0) + Dir(Mathf.Min(1, n - 1))); if (d.sqrMagnitude < 0.01f) d = Quaternion.Euler(0, 90, 0) * Dir(0); return transform.position + d.normalized * (Vector3.Distance(transform.position, SeatPos(0)) + 0.35f); } }
    public Vector3 ItemPos(int i) { int n = Mathf.Max(1, SeatCount); var d = Dir(i % n); var basePos = SeatPos(i % n); basePos.y = transform.position.y; var toward = (transform.position - basePos); toward.y = 0; return basePos + toward * 0.55f + Vector3.up * tableHeight + Vector3.Cross(d, Vector3.up) * (0.12f * (i / n)); }
    public Vector3 TopCenter => transform.position + Vector3.up * tableHeight;

    public int FreeSeat(bool wheelchair = false)
    {
        if (wheelchair && wheelchairPoints.Count > 0)
            for (int w = 0; w < wheelchairPoints.Count; w++)
            {
                int idx = seatPoints.Count + w; bool usedW = false;
                foreach (var g in guests) if (g && g.seat == idx) usedW = true;
                if (!usedW) return idx;
            }
        for (int i = 0; i < SeatCount; i++)
        {
            bool used = false;
            foreach (var g in guests) if (g && g.seat == i) used = true;
            if (!used) return i;
        }
        return -1;
    }

    public bool IsFree => state == TableState.Free && guests.Count == 0;

    public void ClearItems()
    {
        foreach (var it in items) if (it) Destroy(it);
        items.Clear();
    }

    void OnDrawGizmosSelected()   // بس لما تختارها بالمحرر
    {
        Gizmos.color = Color.yellow;
        Gizmos.DrawWireCube(transform.position + Vector3.up * tableHeight, new Vector3(0.8f, 0.02f, 0.8f));
        for (int i = 0; i < SeatCount; i++)
        {
            Gizmos.color = Color.magenta;
            Gizmos.DrawSphere(SeatPos(i) + Vector3.up * 0.45f, 0.12f);
        }
#if UNITY_EDITOR
        UnityEditor.Handles.Label(transform.position + Vector3.up * 1.6f, id);
#endif
    }
}
