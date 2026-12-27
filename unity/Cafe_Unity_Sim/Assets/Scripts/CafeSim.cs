// CafeSim.cs — عقل المحاكاة داخل Unity: يستقبل أوامر السيرفر، يشغّل اليوم والسيناريوهات، ويرسل أحداث الكاميرات.
using System.Collections;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;

public partial class CafeSim : MonoBehaviour   // باقي الكلاس: CafeSim.Life.cs
{
    public static CafeSim I;

    [Header("النقاط (بتنعمل تلقائياً من Cafe > Build Scene). السهم الأزرق (forward) لازم يأشر لجوّا الصالة")]
    public Transform door, counter, backDoor, lostFound, aisleA, aisleB;
    public Transform counterGate, kitchen, kitchenWork;
    [Header("مطبخ مفتوح")]
    public Transform barista, pass, passStaff, passBar, passHall, kitchenDoorOut, kitchenDoorIn;
    [Header("سيارات: الباركينق + فان المورد")]
    public List<GameObject> carPrefabs = new List<GameObject>();
    public GameObject vanPrefab;
    public List<Transform> parkingBays = new List<Transform>();   // 4 عادية + موقف ذوي الاحتياجات (آخر وحدة)
    public Transform vanStart, vanStop, vanCourierOut, storageDoorOut;
    public int staffCars = 1;                 // سيارات الموظفين (ثابتة طول اليوم)، سيارات الزبائن بتيجي وبتروح معهم
    [Range(0, 1)] public float carChance = 0.45f;   // نسبة المجموعات اللي بتيجي بسيارة
    public float vanSpeed = 4f;
    public List<Transform> lanes = new List<Transform>();   // ممرات عرضية (MK_Lane_*)
    public List<CafeTable> tables = new List<CafeTable>();

    [Header("الموديلات (بتنعبّى تلقائياً)")]
    public List<GameObject> customerPrefabs = new List<GameObject>();
    public List<GameObject> childPrefabs = new List<GameObject>();
    public List<GameObject> wheelchairPrefabs = new List<GameObject>();
    public List<GameObject> staffPrefabs = new List<GameObject>();
    public List<GameObject> violatorPrefabs = new List<GameObject>();   // Staff_VIOL_* (موظف ناسي هيرنيت/قفازات/الزي)
    public float violationSeconds = 60f;
    public List<GameObject> menuPrefabs = new List<GameObject>();

    [Header("ضبط")]
    public float modelYawOffset = 0f;     // إذا الشخصيات بتمشي لورا خليها 180
    public float chairSeatHeight = 0.45f;
    public float sitHipLift = 0.08f;     // مفصل الورك فوق سطح الكرسي (سماكة الفخذ)
    public float sitBack = 0.10f;        // يرجع لورا شوي عشان الفخذ يكون فوق المقعد
    public bool autoStartDayOnPlay = true;   // Play في Unity = بدء يوم طبيعي بالداشبورد كمان
    public float floorY = 0f;            // أرضية الكافيه: كل الشخصيات رجليها على هالارتفاع
    public float walkSpeed = 1.3f;
    public float fallbackServeSeconds = 25f;   // إذا الوكيل ما بعت deliver_order
    public float fallbackCleanSeconds = 30f;   // إذا الوكيل ما بعت clean_table
    public bool randomIncidents = true;        // انسكاب/غرض منسي/استدعاء نادل عشوائي خلال اليوم
    public float crowd = 1f;                   // 1 = وقت عادي، 3 = فترة ذروة (أزرار التحكيم)
    public bool evening;                       // صباح/مساء (أزرار التحكيم)

    public Vector3 Door => door ? door.position : Vector3.zero;

    readonly List<StaffAgent> staff = new List<StaffAgent>();
    CafeServerClient net;

    // ---------- اليوم ----------
    public bool dayRunning, dayPaused;
    public string dayCmdId;
    public float clockMin = 7 * 60, closeMin = 23 * 60, simMinPerSec = 4f;
    public int speed = 2;
    float nextArrivalMin;
    float[] arrivalsPerHour;                   // من الخادم: تدفق الزبائن حسب الساعة ويوم الأسبوع
    public string dayDate = "", dayName = "";
    int weekday = -1;

    readonly Dictionary<string, float> waitingOrder = new Dictionary<string, float>();   // table -> وقت الطلب
    readonly Dictionary<string, List<MenuLine>> tableOrders = new Dictionary<string, List<MenuLine>>();
    readonly Dictionary<string, float> waitingClean = new Dictionary<string, float>();
    CustomerAgent waitingWheelchair; string reservedForWheelchair;
    int localCmd;

    static readonly string[] Codes = {
        "mocha_m_hot","latte_m_hot","cappuccino_m_hot","americano_m_hot","iced_latte_m_iced","green_tea_m_hot",
        "turkish_coffee_std_hot","croissant_cheese_std_warm","kunafa_nabulsia_std_warm","halloumi_sandwich_std_warm",
        "club_sandwich_std_warm","cheesecake_std_cold","brownie_std_warm","water_still_std_cold" };

    // ================================================================ setup
    void Awake() { I = this; }

    void Start()
    {
        net = CafeServerClient.I ? CafeServerClient.I : FindFirstObjectByType<CafeServerClient>();
        if (net) net.OnMessage += OnServer;
        if (tables.Count == 0) tables = FindObjectsByType<CafeTable>(FindObjectsSortMode.None).OrderBy(t => t.id).ToList();
        if (door) floorY = door.position.y;
        SpawnStaff();
        SpawnParkedCars();
        if (!FindFirstObjectByType<CityLife>()) gameObject.AddComponent<CityLife>();   // سيارات ومشاة بالشارع
        StartCoroutine(OccupancyLoop());                                                // عدد الزباين القاعدين فعلاً للداشبورد
        StartCoroutine(StateSyncLoop());
        StartCoroutine(RandomSpillLoop());                                              // انسكابات عشوائية عالأرض (الوكيل بيقرر مين يمسح)                                                // حالة كل الطاولات للخادم (unity_state)
        if (net) net.OnConnected += () => SendUnityState("connected");
        if (WebSock.Browser) autoStartDayOnPlay = false;      // بالمتصفح: اليوم بيبدأ من الداشبورد بس
        StartCoroutine(ServerSyncLoop());
    }

    // كل موظف إله زي ثابت = هويته للكاميرا (مش وجهه): لون القميص + القبعة/الهيرنيت + لون شريطة الذراع + رقم الظهر
    public static readonly (string file, StaffRole role, string id)[] StaffPlan = {
        ("Staff_STAFF_001", StaffRole.Cashier, "C"),
        ("Staff_STAFF_002", StaffRole.Waiter,  "H1"),
        ("Staff_STAFF_003", StaffRole.Waiter,  "H2"),
        ("Staff_STAFF_006", StaffRole.Waiter,  "H3"),
        ("Staff_STAFF_004", StaffRole.Kitchen, "K1"),
        ("Staff_STAFF_005", StaffRole.Kitchen, "K2"),
    };

    public IReadOnlyList<StaffAgent> StaffList => staff;
    Vector3 Fwd => counter ? counter.forward : Vector3.forward;       // من الكاونتر باتجاه الصالة
    Vector3 Right => counter ? counter.right : Vector3.right;
    Vector3 C => counter ? counter.position : Vector3.zero;
    // كاونتر التسليم (Pass): المطبخ بيحط الطلب عليه، وموظف الصالة بيستلمه من الجهة الثانية
    public Vector3 PassTop => pass ? pass.position : C + Right * 2.3f + Fwd * 0.9f + Vector3.up * 1.05f;
    public Vector3 PassStaffSide => passStaff ? passStaff.position : (PassTop - Fwd * 0.85f).With(y: floorY);
    public Vector3 PassHallSide => passHall ? passHall.position : (PassTop + Fwd * 0.9f).With(y: floorY);
    public Vector3 PassBarSide => passBar ? passBar.position : PassHallSide;   // الباريستا بيحط المشروب من جهة الكاونتر

    // نظام المطبخ المفتوح: 1 كاشير خلف الكاونتر، 2 مطبخ/باريستا، 3 صالة بدوريات مستمرة
    void SpawnStaff()
    {
        int w = 0, k = 0;
        for (int i = 0; i < StaffPlan.Length; i++)
        {
            var p = StaffPlan[i];
            Vector3 home, look;
            if (p.role == StaffRole.Cashier) { home = C; look = C + Fwd; }
            else if (p.role == StaffRole.Kitchen)
            {
                if (k++ == 0) { home = barista ? barista.position : C + Right * 2f; look = home + Fwd; }                        // K1 باريستا عند الماكينة
                else { home = kitchenWork ? kitchenWork.position : C - Fwd * 1.8f; look = home + (kitchenWork ? kitchenWork.forward : -Fwd); }  // K2 مطبخ
            }
            else
            {
                var t = tables.Count > 0 ? tables[(w * 5) % tables.Count] : null;   // كل واحد يبدأ بمنطقة
                home = t ? t.ServicePos : PassHallSide + Right * (w - 1) * 0.8f; look = t ? t.transform.position : home + Fwd; w++;
            }
            home.y = floorY;
            var prefab = staffPrefabs.FirstOrDefault(x => x && x.name == p.file) ?? (staffPrefabs.Count > 0 ? staffPrefabs[i % staffPrefabs.Count] : null);
            var go = SpawnAgent(prefab, home, true);
            var s = go.AddComponent<StaffAgent>();
            s.role = p.role; s.home = home; s.staffId = p.id;
            go.name = "Staff_" + s.staffId + "_" + s.role;
            s.walker.FaceNow(look);
            if (p.role == StaffRole.Waiter) { var me = s; s.idle = () => Patrol(me); s.idleDelay = Random.Range(0.5f, 2f); }
            else if (p.role == StaffRole.Kitchen) { var me = s; s.idle = () => StationIdle(me); }
            SmartWatch.Attach(s);                                   // ساعة ذكية عالرسغ: مهام الوكيل بتوصلها
            staff.Add(s);
        }
    }

    // موظف الصالة فاضي: يمشي لطاولة عشوائية (جوا أو التراس)، يوقف شوي يطّلع عليها، وبعدين اللي بعدها
    IEnumerator Patrol(StaffAgent s)
    {
        if (tables.Count == 0) yield break;
        var t = tables[Random.Range(0, tables.Count)];
        Vector3 p = t.ServicePos + Random.insideUnitSphere.With(y: 0) * 0.3f;
        yield return s.GoTo(p);
        s.walker.FaceNow(t.transform.position);
        yield return new WaitForSeconds(Random.Range(0.8f, 2.5f));
    }

    // مطبخ/باريستا فاضي: يرجع لمكانه ويوقف (بدون حركة تحضير). التحضير بس لما يجي طلب حقيقي من زبون (PrepareOrder)
    IEnumerator StationIdle(StaffAgent s)
    {
        if (s.staffId == "K1" && barista) { yield return BaristaIdle(s); yield break; }   // الباريستا بيضل شغّال بمحطته
        if ((s.transform.position - s.home).sqrMagnitude > 0.05f) yield return KitchenGo(s, s.home);
        s.walker.FaceNow(s.home + (s.staffId == "K1" || !kitchenWork ? Fwd : kitchenWork.forward));
        if (s.anim) { s.anim.wipe = false; s.anim.carrying = false; }
        yield return new WaitForSeconds(1f);
    }

    // جوّا المطبخ = ورا جدار الشباك (Pass)، أو قريب من باب المطبخ إذا ما في شباك
    bool InKitchen(Vector3 p) => kitchenWork && kitchenDoorIn && Vector3.Dot(p - C, -Fwd) > (pass ? Vector3.Dot(pass.position - C, -Fwd) : Vector3.Dot(kitchenDoorIn.position - C, -Fwd) - 0.6f);

    // مشي المطبخ ⇄ ورا الكاونتر عن طريق باب المطبخ (مش من خلال الحيط)
    IEnumerator KitchenGo(StaffAgent s, Vector3 to)
    {
        bool fromK = InKitchen(s.transform.position), toK = InKitchen(to);
        if (fromK != toK && kitchenDoorIn && kitchenDoorOut)
        {
            var pts = fromK ? new[] { kitchenDoorIn.position, kitchenDoorOut.position, to } : new[] { kitchenDoorOut.position, kitchenDoorIn.position, to };
            yield return s.walker.Follow(pts);
        }
        else yield return s.walker.Follow(new[] { to });
    }

    // ---------- مخالفة الزي: نبدّل موديل الموظف بنسخة ناقصها هيرنيت/قفازات/الزي لمدة، والوكيل لازم يكتشفها من الكاميرا
    static readonly Dictionary<string, (string staffId, string file)> Violations = new Dictionary<string, (string, string)> {
        { "no_hairnet",         ("K1", "Staff_VIOL_K1_NoHairnet") },
        { "no_gloves_kitchen",  ("K2", "Staff_VIOL_K2_NoGloves") },
        { "no_gloves",          ("H1", "Staff_VIOL_H1_NoGloves") },
        { "no_uniform",         ("H2", "Staff_VIOL_H2_NoUniform") },
    };

    void SwapModel(StaffAgent s, GameObject prefab)
    {
        if (!s || !prefab) return;
        var old = s.GetComponentInChildren<ProceduralWalk>();
        var model = Instantiate(prefab, s.transform);
        PlaceModel(model, prefab, false);
        GloveFix.Apply(model);
        s.anim = model.AddComponent<ProceduralWalk>();
        if (old) Destroy(old.gameObject);
        SmartWatch.Attach(s, model);
    }

    // الداشبورد: {staff_id: K1|K2|H1|H2, violation: no_hairnet|no_gloves|no_uniform}. الموجود: K1 بلا شبكة، K2 بلا كفوف، H1 بلا كفوف، H2 بلا زي
    static string ViolationKey(string sid, string v)
    {
        if (v == "no_gloves" && sid == "K2") return "no_gloves_kitchen";
        if (!string.IsNullOrEmpty(v) && Violations.ContainsKey(v) && (string.IsNullOrEmpty(sid) || Violations[v].staffId == sid)) return v;
        if (!string.IsNullOrEmpty(sid)) { var k = Violations.FirstOrDefault(x => x.Value.staffId == sid).Key; if (k != null) return k; }
        return v;
    }

    IEnumerator ScViolation(string id, string kind, float seconds = 0)
    {
        if (string.IsNullOrEmpty(kind) || !Violations.ContainsKey(kind)) kind = Violations.Keys.ElementAt(Random.Range(0, Violations.Count));
        var v = Violations[kind];
        var s = staff.FirstOrDefault(x => x && x.staffId == v.staffId);
        var viol = violatorPrefabs.FirstOrDefault(x => x && x.name == v.file);
        if (!s || !viol) { Debug.Log("[Cafe] violation: missing staff/prefab " + kind); net?.Done(id); yield break; }
        var plan = StaffPlan.First(p => p.id == v.staffId);
        var normal = staffPrefabs.FirstOrDefault(x => x && x.name == plan.file);
        SwapModel(s, viol); s.uniform = kind.StartsWith("no_gloves") ? "no_gloves" : kind;
        string cam = s.role == StaffRole.Kitchen ? "kitchen_cam" : "table_cam";
        // ground truth للتقييم/التسجيل فقط — الوكيل لازم يعتمد على YOLO مش على هالحدث
        Ev("violation_scenario", null, id, new J().S("staff_id", s.staffId).S("violation", s.uniform).S("camera", cam));
        net?.Done(id);
        float until = Time.unscaledTime + (seconds > 0 ? seconds : violationSeconds);
        while (Time.unscaledTime < until && s.uniform != "ok") yield return null;
        if (s.uniform != "ok") { SwapModel(s, normal); s.uniform = "ok"; }
    }

    // الوكيل بعت warn_staff: الموظف بيوقف ويرفع إيده (تأكيد) وبيرجع لابس الزي كامل
    IEnumerator WarnStaff(string staffId)
    {
        var s = staff.FirstOrDefault(x => x && x.staffId == staffId) ?? staff.FirstOrDefault(x => x && x.uniform != "ok");
        if (!s) yield break;
        yield return Gesture(s);
        if (s.uniform != "ok")
        {
            var plan = StaffPlan.First(p => p.id == s.staffId);
            SwapModel(s, staffPrefabs.FirstOrDefault(x => x && x.name == plan.file));
            s.uniform = "ok";
            Ev("staff_uniform_fixed", null, null, new J().S("staff_id", s.staffId));
        }
    }

    public GameObject SpawnAgent(GameObject prefab, Vector3 pos, bool isStaff, bool wheel = false)
    {
        var root = new GameObject(prefab ? prefab.name : "Agent");
        pos.y = floorY;
        root.transform.position = pos;
        var w = root.AddComponent<Walker>(); w.speed = walkSpeed * (wheel ? 0.8f : 1f) * Random.Range(0.9f, 1.1f);
        GameObject model = prefab ? Instantiate(prefab, root.transform) : GameObject.CreatePrimitive(PrimitiveType.Capsule);
        if (!prefab) { model.transform.SetParent(root.transform, false); model.transform.localPosition = Vector3.up; }
        if (prefab) PlaceModel(model, prefab, wheel);
        if (prefab) GloveFix.Apply(model);          // القفازات مربوطة بالإيد بس (بدون خطوط زرقاء مشدودة)
        if (!wheel) model.AddComponent<ProceduralWalk>();
        return root;
    }

    // يحافظ على دوران الـ FBX الأصلي (التحويل من Blender) + يلفّه حول Y بس، وإذا الراس مش لفوق بيوقّفه، وبعدين القدمين على Y = 0
    public void PlaceModel(GameObject model, GameObject prefab, bool wheel)
    {
        var tr = model.transform;
        tr.localPosition = Vector3.zero;
        tr.localRotation = Quaternion.Euler(0, modelYawOffset, 0) * prefab.transform.localRotation;
        Transform head = null, leg = null;
        foreach (var t in model.GetComponentsInChildren<Transform>(true))
        {
            if (t.name == "head" || t.name.EndsWith(":head")) head = t;
            else if (t.name == "leg_L" || t.name == "leg.L" || t.name == "root") leg = leg && leg.name != "root" ? leg : t;
        }
        if (head && leg)
        {
            var up = head.position - leg.position;
            if (up.sqrMagnitude > 1e-4f && Vector3.Angle(up, Vector3.up) > 30f)        // مستلقي: وقّفه
                tr.rotation = Quaternion.FromToRotation(up.normalized, Vector3.up) * tr.rotation;
        }
        GroundModel(model);
    }

    public void GroundModel(GameObject model)
    {
        float minY = float.MaxValue;
        foreach (var r in model.GetComponentsInChildren<Renderer>(true))
        {
            if (r is SkinnedMeshRenderer sm) { sm.updateWhenOffscreen = true; if (sm.sharedMesh) { var b = sm.bounds; minY = Mathf.Min(minY, b.min.y); continue; } }
            minY = Mathf.Min(minY, r.bounds.min.y);
        }
        if (minY == float.MaxValue) return;
        float dy = model.transform.parent ? model.transform.parent.position.y - minY : -minY;
        if (Mathf.Abs(dy) < 1.5f) model.transform.position += Vector3.up * dy;
    }

    public CustomerAgent SpawnCustomer(Vector3 pos, bool wheel = false, bool child = false)
    {
        var list = wheel ? wheelchairPrefabs : child && childPrefabs.Count > 0 ? childPrefabs : customerPrefabs;
        var prefab = list.Count > 0 ? list[Random.Range(0, list.Count)] : null;
        var go = SpawnAgent(prefab, pos, false, wheel);
        var c = go.AddComponent<CustomerAgent>();
        c.wheelchair = wheel;
        string n = prefab ? prefab.name.ToUpperInvariant() : "";
        c.category = wheel || n.Contains("WHEELCHAIR") ? "wheelchair" : n.Contains("CHILD") ? "child" : n.Contains("ELDER") ? "elderly" : n.Contains("BLIND") ? "blind" : "regular";
        return c;
    }

    // ================================================================ routing (بدون NavMesh)
    // جوّا/برّا الكافيه (التراس والرصيف): بين الاثنين لازم المرور من الباب، مش من الحيط الزجاج
    Vector3 InDir { get { var d = (C - Door).With(y: 0); return d.sqrMagnitude > 1e-3f ? d.normalized : Vector3.forward; } }
    bool Outside(Vector3 p) => door && counter && Vector3.Dot((p - Door).With(y: 0), InDir) < -0.25f;

    public Vector3[] Route(Vector3 from, Vector3 to)
    {
        if (door && counter)
        {
            bool fo = Outside(from), tout = Outside(to);
            if (fo != tout)
            {
                Vector3 dIn = (Door + InDir * 0.9f).With(y: floorY), dOut = (Door - InDir * 1.0f).With(y: floorY);
                var pts = new List<Vector3>();
                if (fo) { pts.Add(dOut); pts.Add(dIn); pts.AddRange(RouteInside(dIn, to)); }
                else { if ((from - Door).With(y: 0).magnitude > 1.2f) pts.AddRange(RouteInside(from, dIn)); pts.Add(dOut); pts.Add(to); }
                return pts.ToArray();
            }
            if (fo && tout) return new[] { to };                 // كله برّا: التراس مفتوح
        }
        return RouteInside(from, to);
    }

    Vector3[] RouteInside(Vector3 from, Vector3 to)
    {
        if (counter && counterGate)
        {
            bool fb = Behind(from), tb = Behind(to);
            if (fb && tb) return new[] { to };
            var g = counterGate.position;
            var pts = new List<Vector3>();
            if (fb) { pts.Add(g); pts.AddRange(AisleRoute(g, to)); return pts.ToArray(); }
            if (tb) { pts.AddRange(AisleRoute(from, g)); pts.Add(to); return pts.ToArray(); }
        }
        return AisleRoute(from, to);
    }

    public float counterHalfWidth = 4f;   // نص طول الكاونتر + هامش
    bool Behind(Vector3 p)
    {
        var d = p - counter.position; d.y = 0;
        float front = Vector3.Dot(d, counter.forward), side = Mathf.Abs(Vector3.Dot(d, counter.right));
        return front < -0.9f || (front < 0.5f && side < counterHalfWidth);
    }

    Vector3[] AisleRoute(Vector3 from, Vector3 to)
    {
        if (!aisleA || !aisleB) return new[] { to };
        var pts = new List<Vector3>();
        void Add(Vector3 p) { if (pts.Count == 0 ? (p - from).magnitude > 0.3f : (p - pts[pts.Count - 1]).magnitude > 0.3f) pts.Add(p); }
        Transform lf = NearestLane(from), lt = NearestLane(to);
        if (lf) Add(LanePoint(lf, from));
        Add(lf ? MainAt(lf.position) : Project(from));
        Add(lt ? MainAt(lt.position) : Project(to));
        if (lt) Add(LanePoint(lt, to));
        pts.Add(to);
        return pts.ToArray();
    }

    Vector3 AisleDir { get { var d = aisleB.position - aisleA.position; d.y = 0; return d.normalized; } }
    float Along(Vector3 p) => Vector3.Dot(p - aisleA.position, AisleDir);
    Vector3 MainAt(Vector3 p) { var q = aisleA.position + AisleDir * Along(p); q.y = p.y; return q; }
    Vector3 LanePoint(Transform lane, Vector3 p) { var q = p - AisleDir * (Along(p) - Along(lane.position)); q.y = p.y; return q; }

    Transform NearestLane(Vector3 p)
    {
        // إذا النقطة على الممر الرئيسي ما بنحتاج ممر عرضي
        if (Vector3.Distance(Project(p), p) < 0.6f || lanes.Count == 0) return null;
        Transform best = null; float bd = 1e9f;
        foreach (var l in lanes) { if (!l) continue; float d = Mathf.Abs(Along(p) - Along(l.position)); if (d < bd) { bd = d; best = l; } }
        return best;
    }

    Vector3 Project(Vector3 p)
    {
        Vector3 A = aisleA.position, B = aisleB.position, AB = B - A;
        float t = Mathf.Clamp01(Vector3.Dot(p - A, AB) / Mathf.Max(AB.sqrMagnitude, 1e-4f));
        var q = A + AB * t; q.y = p.y; return q;
    }

    // ================================================================ helpers
    public static Material MakeMat(Color c, bool emissive = false)
    {
        var sh = Shader.Find("Standard") ?? Shader.Find("Universal Render Pipeline/Lit") ?? Shader.Find("Sprites/Default");
        var m = new Material(sh) { color = c };
        if (emissive && m.HasProperty("_EmissionColor")) { m.EnableKeyword("_EMISSION"); m.SetColor("_EmissionColor", c); }
        return m;
    }

    static GameObject Prim(PrimitiveType t, Vector3 scale, Color c, string name)
    {
        var g = GameObject.CreatePrimitive(t);
        Destroy(g.GetComponent<Collider>());
        g.name = name; g.transform.localScale = scale;
        g.GetComponent<Renderer>().material = MakeMat(c);
        return g;
    }

    public GameObject MenuItem(string code)
    {
        var p = FindMenuPrefab(code);
        GameObject g = p ? Instantiate(p) : Prim(PrimitiveType.Cylinder, new Vector3(0.08f, 0.05f, 0.08f), new Color(0.45f, 0.3f, 0.2f), code);
        g.name = "Item_" + code;
        return g;
    }

    GameObject FindMenuPrefab(string code)
    {
        if (string.IsNullOrEmpty(code) || menuPrefabs.Count == 0) return null;
        var exact = menuPrefabs.FirstOrDefault(m => m && m.name == code);
        if (exact) return exact;
        string[] alias = {
            "latte:cappuccino_m_hot", "turkish:americano_m_hot", "kunafa:cheesecake_std_cold", "halloumi:club_sandwich_std_warm",
            "brownie:tiramisu", "water:water_still_std_cold", "tea:green_tea_m_hot", "mocha:mocha_m_hot", "iced:iced_latte_m_iced",
            "sandwich:club_sandwich_std_warm", "croissant:croissant_cheese_std_warm", "cake:cheesecake_std_cold" };
        foreach (var a in alias)
        {
            var kv = a.Split(':');
            if (code.Contains(kv[0])) { var m = menuPrefabs.FirstOrDefault(x => x && x.name == kv[1]); if (m) return m; }
        }
        var first = code.Split('_')[0];
        return menuPrefabs.FirstOrDefault(m => m && m.name.Contains(first)) ??
               menuPrefabs.FirstOrDefault(m => m && m.name.Contains(code.Contains("hot") || code.Contains("iced") ? "americano" : "croissant"));
    }

    CafeTable Table(string id) => tables.FirstOrDefault(t => t && t.id == id);
    CafeTable FreeTable(bool accessible = false) =>
        tables.Where(t => t.IsFree && (!accessible || t.accessible)).OrderBy(_ => Random.value).FirstOrDefault();

    StaffAgent Staff(StaffRole r, params StaffRole[] alt)
    {
        var on = staff.Where(s => s && !s.onBreak).ToList();
        if (on.Count == 0) on = staff;
        var pool = on.Where(s => s.role == r).ToList();
        if (pool.Count == 0) pool = on.Where(s => alt.Contains(s.role)).ToList();
        bool hallJob = r == StaffRole.Waiter || r == StaffRole.Cleaner || alt.Contains(StaffRole.Waiter);
        if (pool.Count == 0 && hallJob) pool = staff.Where(s => s && s.role == StaffRole.Waiter).ToList();   // شغل صالة ما بيروح لموظف المطبخ
        if (pool.Count == 0) pool = on;
        // اللي فاضي أو بشغلة هدوء (مسح/ممسحة) قبل اللي بإيده زبون
        return pool.OrderBy(s => s.Busy && !s.OnChore ? 1 : 0).ThenBy(s => s.Load).FirstOrDefault();
    }

    float SimSec(float simMinutes) => dayRunning ? simMinutes / Mathf.Max(0.1f, simMinPerSec) : simMinutes / 4f;

    IEnumerator WaitSim(float simMinutes)
    {
        float t = SimSec(simMinutes);
        while (t > 0) { if (!dayPaused) t -= Time.unscaledDeltaTime; yield return null; }
    }

    string NewLocalId() => "local-" + (++localCmd);

    void Ev(string evt, string table, string cmd, J payload) { if (net) net.Event(evt, table, cmd, payload); }

    static List<MenuLine> RandomOrder(int guests)
    {
        var l = new List<MenuLine>();
        for (int i = 0; i < Mathf.Clamp(guests, 1, 4); i++)
        {
            var code = Codes[Random.Range(0, Codes.Length)];
            var ex = l.FirstOrDefault(m => m.item_code == code);
            if (ex != null) ex.qty++; else l.Add(new MenuLine { item_code = code, qty = 1 });
        }
        return l;
    }

    // ================================================================ server messages
    void OnServer(ServerMsg m, string raw)
    {
        switch (m.type)
        {
            case "command": HandleCommand(m); break;
            case "agent_action": HandleAction(m); break;
            case "spawn_spill": SpawnSpill(m); break;                                   // زر الحكم: انسكاب عطاولة أو عالأرض
            case "journey": HandleJourney(raw); break;
            case "watch_ack": { var s = staff.FirstOrDefault(x => x && x.staffId == m.staff_id); var sw = s ? s.GetComponentInChildren<SmartWatch>() : null; if (sw) sw.Tick(m.status == "done"); break; }              // "جرّب بنفسك" (CafeSim.Journey.cs)
            case "staff_stats": HandleStaffStats(raw); break;       // الرقم فوق راس كل موظف
            case "table_lamp": case "table_lamps": if (!WorldFresh) HandleLamps(m.type, raw); break;
            case "world_state": if (!ffActive) HandleWorld(raw); break;   // مصدر الحقيقة (CafeSim.Sync.cs)   // لمبة الطاولة (lamp_contract.md)
            case "switch_camera":   // الداشبورد ممكن يبعتها على /ws/unity كمان
                { var rig = FindFirstObjectByType<CameraRig>(); if (rig) rig.SwitchTo(m.camera, m.alias, m.index); }
                break;
            case "welcome":
                OnWelcomeSync(m);
                // Play في Unity = يبدأ اليوم بالداشبورد كمان (زر واحد). إذا الخادم عنده يوم شغّال، هو بيبعتلنا start_normal_day بنفس الساعة
                if (autoStartDayOnPlay && !m.day_running && !dayRunning) RequestDay("start", speed > 0 ? speed : 2);
                break;
            case "day_clock":
                if (!string.IsNullOrEmpty(m.clock)) clockMin = ParseClock(m.clock, clockMin);
                // نفس ساعة الخادم بالزبط: sim_min_per_s إذا موجود، وإلا 2 دقيقة لكل ثانية × rate (BASE_SIM_MIN_PER_S بالخادم)
                if (m.sim_min_per_s > 0) simMinPerSec = m.sim_min_per_s; else if (m.rate > 0) simMinPerSec = 2f * m.rate;
                if (m.status == "finished") StartCoroutine(EndDay());
                srvDayRunning = m.status != "finished";
                break;
        }
    }

    static float ParseClock(string hhmm, float fallback)
    {
        var p = hhmm.Split(':');
        return p.Length == 2 && int.TryParse(p[0], out var h) && int.TryParse(p[1], out var mi) ? h * 60 + mi : fallback;
    }

    public void HandleCommand(ServerMsg m)
    {
        string id = string.IsNullOrEmpty(m.id) ? NewLocalId() : m.id;
        if (net) net.Ack(id);
        string tb = string.IsNullOrEmpty(m.table) ? null : m.table;
        if (HandleFastForward(id, m)) return;
        if (HandleControlCommand(id, m)) return;
        switch (m.scenario)
        {
            case "start_normal_day": StartDay(id, m); break;
            case "pause_day": dayPaused = true; Time.timeScale = 0.0001f; break;
            case "resume_day": { float keep = simMinPerSec; dayPaused = false; SetSpeed(speed, false); simMinPerSec = m.sim_min_per_s > 0 ? m.sim_min_per_s : keep; break; }
            case "set_day_speed": SetSpeed(Mathf.RoundToInt(m.speed)); if (m.sim_min_per_s > 0) simMinPerSec = m.sim_min_per_s; break;
            case "stop_day": StartCoroutine(EndDay()); break;
            case "drink_spill": StartCoroutine(ScDrinkSpill(id, tb ?? "T2")); break;
            case "floor_spill": case "spill_floor": MakeFloorSpill(null, id); net?.Done(id); break;
            case "lost_bag": StartCoroutine(ScLostBag(id, tb ?? "T4")); break;
            case "customer_seated": StartCoroutine(ScCustomerSeated(id, tb ?? "T4", m.persona)); break;
            case "wheelchair_door": StartCoroutine(ScWheelchair(id, m.persona)); break;
            case "call_waiter": StartCoroutine(ScCallWaiter(id, tb ?? "T3")); break;
            case "bill_request": StartCoroutine(ScBill(id, tb ?? "T1")); break;
            case "supplier_delivery": StartCoroutine(ScDelivery(id, m)); break;
            case "uniform_violation": StartCoroutine(ScViolation(id, ViolationKey(m.staff_id, m.violation), m.seconds)); break;
            // تحكم الحكم الحي: زبون يدخل ويستنى أوامر (طلب / نداء / فاتورة / مغادرة)
            case "guest_arrive": StartCoroutine(ScGuestArrive(id, tb ?? "T5", m.persona)); break;
            case "guest_order": { var f = ManualAt(tb); if (f != null) f.order = true; else Debug.Log("[Cafe] guest_order: no judge guest at " + tb); if (net) net.Done(id); break; }
            case "guest_leave": { var f = ManualAt(tb); if (f != null) f.leave = true; if (net) net.Done(id); break; }
            case "waitlist_group": StartCoroutine(WaitingGroup(id, m.persona != null && m.persona.guests > 0 ? m.persona.guests : 2, m.persona)); if (net) net.Done(id); break;
            case "reservation_arrive":
            {
                var t = Table(tb);
                if (t && t.guests.Count == 0) StartCoroutine(GroupVisit(id, t, m.persona, m.persona != null ? m.persona.guests : 2, null));
                if (net) net.Done(id);
                break;
            }
            // أوامر صوتية من الداشبورد
            case "night_mode": case "day_mode":
            {
                bool eve = m.scenario == "night_mode";
                var rig = FindFirstObjectByType<CameraRig>();
                if (rig) rig.SetEvening(eve, false); else evening = eve;   // صوت: إضاءة بس، الساعة ما بتتغير
                if (net) net.Done(id);
                break;
            }
            case "set_peak": case "set_normal":
            {
                bool pk = m.scenario == "set_peak";
                var rig = FindFirstObjectByType<CameraRig>();
                if (rig) rig.SetPeak(pk); else SetCrowd(pk);
                if (net) net.Done(id);
                break;
            }
            default: Debug.Log("[Cafe] unknown scenario " + m.scenario); if (net) net.Done(id); break;
        }
    }

    // ================================================================ normal day
    int dayEpoch;                                   // كل يوم جديد بيلغي تنظيف الإغلاق تبع اليوم اللي قبله
    void StartDay(string id, ServerMsg m)
    {
        if (!dayRunning) ResetSceneForNewDay();       // يوم جديد (مش رجوع لنفس اليوم): المشهد نظيف
        dayEpoch++;
        dayCmdId = id; dayRunning = true; dayPaused = false;
        if (m.day != null)
        {
            clockMin = ParseClock(m.day.open, 7 * 60); closeMin = ParseClock(m.day.close, 23 * 60);
            if (m.day.sim_minutes_per_second > 0) simMinPerSec = m.day.sim_minutes_per_second;
            arrivalsPerHour = m.day.arrivals != null && m.day.arrivals.Length >= 24 ? m.day.arrivals : null;
            dayDate = m.day.date ?? ""; dayName = m.day.weekday_ar ?? ""; weekday = m.day.weekday;
        }
        else { clockMin = 7 * 60; closeMin = 23 * 60; arrivalsPerHour = null; }
        // انضمام ليوم شغّال (unity_joined): نبدأ من ساعة الخادم الحالية
        string nowClock = !string.IsNullOrEmpty(m.clock) ? m.clock : m.day != null ? m.day.clock : null;
        if (!string.IsNullOrEmpty(nowClock)) clockMin = ParseClock(nowClock, clockMin);
        speed = m.speed > 0 ? Mathf.RoundToInt(m.speed) : 2;
        SetSpeed(speed, m.day == null || m.day.sim_minutes_per_second <= 0);
        if (m.day != null && m.day.sim_min_per_s > 0) simMinPerSec = m.day.sim_min_per_s;   // سرعة ساعة الخادم بالزبط
        else if (m.sim_min_per_s > 0) simMinPerSec = m.sim_min_per_s;
        crowd = 1f;
        nextArrivalMin = clockMin + NextGap(clockMin);
        var rig0 = FindFirstObjectByType<CameraRig>();
        if (rig0) rig0.SetEvening(clockMin >= 18 * 60, false);
        StopCoroutine(nameof(DayLoop));
        StartCoroutine(nameof(DayLoop));
    }

    // ---------- تحكم واحد باليوم ----------
    // إذا متصلين بالخادم: الطلب بيروح للخادم، وهو بيبدأ يوم الداشبورد وبيرجع يبعتلنا start_normal_day (نفس اليوم بالمكانين)
    // بدون خادم: يوم محلي للتجربة
    public void RequestDay(string action, int spd = 2)
    {
        if (net && net.Connected)
        {
            net.Send(new J().S("type", "day_request").S("action", action).N("speed", spd).ToString());
            return;
        }
        switch (action)
        {
            case "start": HandleCommand(new ServerMsg { type = "command", id = NewLocalId(), scenario = "start_normal_day", speed = spd }); break;
            case "speed": SetSpeed(spd); break;
            case "pause": dayPaused = true; Time.timeScale = 0.0001f; break;
            case "resume": dayPaused = false; SetSpeed(speed); break;
            case "stop": StartCoroutine(EndDay()); break;
        }
    }

    // ---------- أزرار التحكيم ----------
    public void SetCrowd(bool peak)
    {
        crowd = peak ? 2f : 1f;
        if (peak && !dayRunning) RequestDay("start", 2);
        if (peak) nextArrivalMin = clockMin;            // أول مجموعة تدخل فوراً
    }

    public void SetTimeOfDay(bool isEvening)
    {
        evening = isEvening;
        if (dayRunning && net && net.Connected) return;    // الخادم هو صاحب الساعة: إضاءة بس
        float target = isEvening ? 19 * 60 : 8 * 60;
        clockMin = Mathf.Min(target, closeMin - 60);
        nextArrivalMin = clockMin;
    }

    void SetSpeed(int s, bool updateRate = true)
    {
        speed = Mathf.Max(1, s);
        if (updateRate) simMinPerSec = 2f * speed;
        dayPaused = false;
        Time.timeScale = Mathf.Clamp(speed / 2f, 1f, 5f);
    }

    // منحنى احتياطي (بدون خادم): هادي الصبح، غدا متوسط، ذروة المسا
    static readonly float[] LocalCurve = { 0,0,0,0,0,0,0, 0.6f,1.4f,1.8f,2f,2.2f,2.6f,3f,2.6f,1.8f,2.2f,3f,3.8f,5f,5.6f,4.6f,2f,0 };

    float GroupsPerHour(float min)
    {
        int h = Mathf.Clamp(Mathf.FloorToInt(min / 60f), 0, 23);
        return (arrivalsPerHour != null ? arrivalsPerHour[h] : LocalCurve[h]) * crowd;
    }

    // الوقت لحد المجموعة الجاية (توزيع بواسون): الساعة الهادية فجوات طويلة، الذروة فجوات قصيرة
    float NextGap(float min)
    {
        float rate = GroupsPerHour(min);
        if (rate < 0.05f) return 30f;
        return Mathf.Clamp(-Mathf.Log(1f - Random.value * 0.999f) * 60f / rate, 1.5f, 90f);
    }

    int GroupSize(float min)
    {
        float h = min / 60f, r = Random.value;
        bool busyDay = weekday == 3 || weekday == 4;               // خميس / جمعة
        if (h < 10) return r < 0.55f ? 1 : r < 0.9f ? 2 : 3;       // الصبح: لحاله أو اثنين
        if (h >= 18 || busyDay) return r < 0.15f ? 1 : r < 0.5f ? 2 : r < 0.75f ? 3 : 4;
        return r < 0.3f ? 1 : r < 0.7f ? 2 : r < 0.88f ? 3 : 4;
    }

    IEnumerator DayLoop()
    {
        while (dayRunning)
        {
            if (!dayPaused)
            {
                clockMin += simMinPerSec * Time.unscaledDeltaTime;
                if (clockMin >= nextArrivalMin && clockMin < closeMin - LastSeatingMin)
                {
                    nextArrivalMin = clockMin + NextGap(clockMin);
                    bool wheel = Random.value < 0.06f && wheelchairPrefabs.Count > 0 && waitingWheelchair == null;
                    var t = FreeTable(wheel);
                    if (t != null)
                    {
                        if (wheel) StartCoroutine(WheelchairArrival(dayCmdId, null, false));
                        else StartCoroutine(GroupVisit(dayCmdId, t, null, GroupSize(clockMin), null));
                    }
                    else if (waitQueue.Count < 4 && waitQueue.Sum(x => x.group.Count) < 10) StartCoroutine(WaitingGroup(dayCmdId, GroupSize(clockMin), null));   // الصالة فل: بياخذوا بيجر
                }
                if (!evening && clockMin >= 18 * 60) { var rg = FindFirstObjectByType<CameraRig>(); if (rg) rg.SetEvening(true, false); else evening = true; }   // المسا لحاله
                if (clockMin >= closeMin) { clockMin = closeMin; StartCoroutine(EndDay()); yield break; }
            }
            yield return null;
        }
    }

    const float LastSeatingMin = 60f;            // آخر ساعة قبل الإغلاق ما في زباين جداد

    IEnumerator WaitSimUntil(float simMinutes, float untilClock)
    {
        float t = SimSec(simMinutes);
        while (t > 0 && clockMin < untilClock) { if (!dayPaused) t -= Time.unscaledDeltaTime; yield return null; }
    }

    IEnumerator g0Leave(CafeTable t, List<CustomerAgent> group)
    {
        int i = 0;
        foreach (var g in group) { if (g) StartCoroutine(Delayed(i++ * 0.8f, g.Leave())); }
        yield return new WaitForSeconds(1.5f);
        Ev("guest_left", t.id, dayCmdId, new J().S("camera", "table_cam").S("reason", "closing"));
        t.SetState(TableState.NeedsCleaning);
        waitingClean[t.id] = Time.unscaledTime; StartCoroutine(CleanFallback(t));
    }

    IEnumerator EndDay()
    {
        if (!dayRunning) yield break;
        dayRunning = false; Time.timeScale = 1;
        int epoch = dayEpoch;
        if (net && !string.IsNullOrEmpty(dayCmdId)) net.Done(dayCmdId);
        // اللي لسا قاعدين (قليلين لأن كل مجموعة طلعت بوقتها قبل الإغلاق) بيطلعوا طاولة طاولة، مش كلهم مرة وحدة
        var left = tables.Where(t => t && !IsJourneyTable(t) && t.guests.Any(g => g && !g.leaving)).OrderBy(_ => Random.value).ToList();
        foreach (var t in left)
        {
            var group = t.guests.Where(g => g && !g.leaving).ToList();
            StartCoroutine(g0Leave(t, group));
            yield return new WaitForSeconds(Random.Range(2.5f, 5f));
            if (epoch != dayEpoch) yield break;                // الخادم فتح يوم جديد
        }
        // تنظيف الإغلاق: كل طاولة فاضية بترجع نظيفة (واللمبة بتطفي لأن الكافيه مسكر)
        yield return new WaitForSeconds(8f);
        if (epoch != dayEpoch) yield break;
        foreach (var t in tables)
        {
            if (!t || t.guests.Count > 0 || t.state == TableState.Free || IsJourneyTable(t)) continue;
            ClearTableSilently(t);
            Ev("table_cleaned", t.id, dayCmdId, new J().S("camera", "table_cam").S("reason", "closing"));
        }
    }

    // ================================================================ customer visit (يُستخدم باليوم وبـ customer_seated)
    IEnumerator GroupVisit(string cmd, CafeTable t, Persona p, int guests, System.Action afterOrder, List<CustomerAgent> preSpawned = null, bool announceDoor = true, bool manualMode = false)
    {
        guests = Mathf.Clamp(p != null && p.guests > 0 ? p.guests : guests, 1, Mathf.Max(1, t.seatPoints.Count > 0 ? t.seatPoints.Count : t.seats));
        t.SetState(TableState.Reserved);
        relocatedTo.Remove(t.id); waterServed.Remove(t.id);
        var group = preSpawned ?? new List<CustomerAgent>();
        bool wantsChild = p != null && p.needs != null && p.needs.Contains("child_seat");
        // بعض المجموعات بتيجي بسيارة: بتصف بالباركينق، بينزلوا وبيمشوا عالرصيف للباب (CafeSim.Life.cs)
        var bay = preSpawned == null && dayRunning ? PickBay() : null;
        GameObject car = null;
        if (bay) yield return CarArrival(bay, c => car = c);
        bool onFoot = false;
        if (preSpawned == null)
        {
            if (car) for (int i = 0; i < guests; i++) group.Add(SpawnCustomer(BehindCar(bay) + Random.insideUnitSphere.With(y: 0) * 0.4f, false, wantsChild && i == guests - 1));
            else { group.AddRange(SpawnOnSidewalk(guests, wantsChild)); onFoot = true; }   // ماشيين: من الرصيف ورا بعض (قبل: كانوا يطلعوا كلهم بنص الباب)
        }
        foreach (var g in group) { g.personaId = p != null ? p.id : "regular"; g.table = t; }
        var assist = DetectWheelchair(group, cmd);                                     // كرسي متحرك: تنبيه لساعة الموظف قبل ما يوصل الباب
        if (car)
        {
            var path = CarToDoor(bay);
            foreach (var g in group) g.exitPath = path.Reverse().Skip(1).Append(BehindCar(bay)).ToArray();   // الرجعة للسيارة
            yield return WalkGroup(group, path);
            StartCoroutine(CarDeparture(car, bay, group));
        }
        else if (onFoot) yield return WalkToDoor(group);

        yield return WaitForHost(assist);
        if (announceDoor) Ev("customer_entered", null, cmd, new J().N("guests", group.Count).S("camera", "door_cam"));

        yield return SitStaggered(group, t);
        if (assist != null) assist.finished = true;

        t.SetState(TableState.Occupied);
        ServeWater(t, group.Count, cmd);
        var needs = p?.needs ?? (wantsChild ? new[] { "child_seat" } : new string[0]);
        Ev("guest_seated", t.id, cmd, new J().N("guests", group.Count).Arr("needs", needs).S("persona", p != null ? p.id : "regular").S("camera", "table_cam"));
        if (wantsChild) Ev("need_detected", t.id, cmd, new J().S("need", "high_chair").S("camera", "table_cam"));

        ManualFlags mf = null;
        if (manualMode)
        {
            mf = manual[t.id] = new ManualFlags();
            while (!mf.order && !mf.leave) { if (group.All(g => !g)) { manual.Remove(t.id); yield break; } yield return null; }
        }
        else yield return WaitSim(Random.Range(2f, 5f));
        t = GroupTable(group, t);
        if (mf == null || !mf.leave) yield return PlaceOrder(cmd, t.id, t, p, group.Count);
        afterOrder?.Invoke();

        yield return MealAndLeave(cmd, t, group, mf);
        if (mf != null) manual.Remove(t.id);
    }

    // ---------- زبون الحكم: بيستنى أوامر من لوحة التحكم
    class ManualFlags { public bool order, bill, leave; }
    readonly Dictionary<string, ManualFlags> manual = new Dictionary<string, ManualFlags>();
    ManualFlags ManualAt(string tb) => tb != null && manual.TryGetValue(tb, out var f) ? f
        : tb != null && relocatedTo.TryGetValue(tb, out var nt) && manual.TryGetValue(nt, out var f2) ? f2 : null;

    IEnumerator ScGuestArrive(string id, string tb, Persona p)
    {
        var t = Table(tb); if (!t) { net?.Done(id); yield break; }
        if (!t.IsFree) ClearTableSilently(t);
        StartCoroutine(GroupVisit(id, t, p, p != null && p.guests > 0 ? p.guests : 2, null, null, true, true));
        yield return new WaitForSeconds(2f);
        net?.Done(id);
    }

    // ---------- قائمة الانتظار: المجموعة بتوقف جنب الباب ومعها بيجر، والوكيل بيرن لما تفضى طاولة
    class WaitGroup { public string id; public List<CustomerAgent> group = new List<CustomerAgent>(); public float since; public CafeTable table; public Persona persona; }
    readonly List<WaitGroup> waitQueue = new List<WaitGroup>();
    int waitSeq;

    // كل الناس المستنيين بخط واحد بالترتيب؛ لما مجموعة تفوت أو تمشي الباقي بيتقدّموا
    void Reline()
    {
        int n = 0;
        foreach (var w in waitQueue)
            foreach (var g in w.group)
            {
                if (!g || g.leaving) continue;
                var spot = LineSpot(n++);
                if ((g.transform.position - spot).With(y: 0).sqrMagnitude > 0.09f) StartCoroutine(g.walker.Follow(new[] { spot }));
            }
    }

    IEnumerator WaitingGroup(string cmd, int guests, Persona p)
    {
        var w = new WaitGroup { id = "WG" + (++waitSeq), since = clockMin, persona = p };
        int slot = waitQueue.Count;
        waitQueue.Add(w);
        w.group.AddRange(SpawnOnSidewalk(guests));
        foreach (var g in w.group) g.personaId = p != null ? p.id : "walk_in";
        foreach (var g in w.group) if (g) g.exitPath = new[] { CityLife.I && CityLife.I.Ready ? B(15f, -4.75f) : Door - InDir * 6f };   // لو ملّوا: بيكملوا عالرصيف
        Ev("customer_entered", null, cmd, new J().N("guests", guests).S("camera", "door_cam"));
        Ev("waitlist_join", null, cmd, new J().N("guests", guests).S("group_id", w.id).S("camera", "door_cam"));
        Reline();                                           // طابور واحد عالرصيف برّا (مش كتلة جوّا الباب)
        while (w.table == null)
        {
            if (clockMin - w.since > 25f || !dayRunning)   // ملّوا ومشيوا
            {
                waitQueue.Remove(w); Reline();
                Ev("waitlist_left", null, cmd, new J().S("group_id", w.id).S("camera", "door_cam"));
                foreach (var g in w.group) if (g) StartCoroutine(g.Leave());
                yield break;
            }
            if (!(net && net.Connected))                   // بدون سيرفر: نقعدهم بأول طاولة فاضية
            {
                var ft = FreeTable();
                if (ft) w.table = ft;
            }
            yield return null;
        }
        waitQueue.Remove(w); Reline();
        StartCoroutine(w.group[0].RaiseHand(1.5f));        // البيجر رنّ
        yield return GroupVisit(cmd, w.table, p, w.group.Count, null, w.group, false);
    }

    void SeatWaiting(string groupId, CafeTable t)
    {
        if (!t) return;
        var w = waitQueue.FirstOrDefault(x => x.id == groupId) ?? waitQueue.FirstOrDefault(x => x.table == null);
        if (w == null || w.table != null) return;
        if (!t.IsFree && t.state != TableState.Reserved) return;
        w.table = t;
    }

    // ---------- البريك: الموظف بيروح على غرفة الاستراحة (المستودع) وبيرجع لما يخلص الوقت
    IEnumerator BreakTask(StaffAgent s)
    {
        // استراحة الموظفين: المقعد بالمستودع (Blender: Break_Bench + MK_BreakSeat_1/2)، الموظف بيقعد ووجهه للممر
        var seatT = new[] { "MK_BreakSeat_1", "MK_BreakSeat_2" }.Select(n => GameObject.Find(n)).Where(g => g && !breakSeatUsed.Contains(g.name)).Select(g => g.transform).FirstOrDefault();
        if (seatT)
        {
            breakSeatUsed.Add(seatT.name);
            yield return GoStorage(s);
            var seat = seatT.position.With(y: floorY);
            var toAisle = (B(2f, 14.8f) - B(2f, 15.27f)).With(y: 0);
            var aisle = (seat + (toAisle.sqrMagnitude > 0.01f ? toAisle.normalized : -Fwd) * 0.45f).With(y: floorY);
            yield return s.walker.Follow(new[] { aisle, seat });
            s.walker.FaceNow(seat + (aisle - seat) * 3f);
            if (s.anim) { s.anim.wipe = false; s.anim.carrying = false; s.anim.mop = false; }
            float drop = 0f;
            if (s.anim)
            {
                s.walker.Seated = true; s.anim.sitting = true;
                drop = Mathf.Max(0f, s.anim.HipHeight - (chairSeatHeight + sitHipLift));
                s.transform.position += -s.transform.forward * sitBack - Vector3.up * drop;
            }
            Ev("staff_break", null, dayCmdId, new J().S("staff_id", s.staffId).S("status", "seated").S("place", "storage_bench").S("camera", "storage_cam"));
            while (s.onBreak) yield return null;
            if (s.anim && s.anim.sitting) { s.anim.sitting = false; s.walker.Seated = false; s.transform.position = s.transform.position.With(y: floorY) + s.transform.forward * sitBack; }
            breakSeatUsed.Remove(seatT.name);
            yield return s.walker.Follow(new[] { aisle });
            yield return LeaveStorage(s);
            if (s.role == StaffRole.Kitchen) yield return KitchenGo(s, s.home); else yield return s.GoTo(s.home);
            yield break;
        }
        if (s.role == StaffRole.Kitchen)
        {   // المطبخ: استراحة جوّا المطبخ/المستودع
            Vector3 spot = (kitchen ? kitchen.position : C - Fwd * 3f) + Random.insideUnitSphere.With(y: 0) * 0.6f;
            spot.y = floorY;
            yield return KitchenGo(s, spot);
        }
        else
        {
            Vector3 spot = CityLife.I && CityLife.I.Ready ? B(13.2f + Random.Range(-0.4f, 0.4f), -0.9f) : (lostFound ? lostFound.position + Fwd * 0.8f : Door);
            yield return s.GoTo(spot.With(y: floorY));
        }
        if (s.anim) { s.anim.wipe = false; s.anim.carrying = false; }
        while (s.onBreak) yield return null;
        if (s.role == StaffRole.Kitchen) yield return KitchenGo(s, s.home);
        else yield return s.GoTo(s.home);
    }
    readonly HashSet<string> breakSeatUsed = new HashSet<string>();

    IEnumerator PlaceOrder(string cmd, string tableForEvent, CafeTable t, Persona p, int guests)
    {
        var items = p?.items != null && p.items.Length > 0 ? p.items.ToList() : RandomOrder(guests);
        tableOrders[t.id] = items;
        var j = new J().Items("items", items).Arr("allergies", p?.allergies ?? new string[0]);
        if (!string.IsNullOrEmpty(p?.order_text)) j.S("text", p.order_text);
        Ev("order_placed", tableForEvent, cmd, j);
        waitingOrder[t.id] = Time.unscaledTime;
        if (!(net && net.Connected)) PrepareOrder(t);     // بدون سيرفر: المطبخ يبدأ لحاله
        yield break;
    }

    IEnumerator MealAndLeave(string cmd, CafeTable t, List<CustomerAgent> group, ManualFlags mf = null)
    {
        // استنى الطلب (من الوكيل: deliver_order) أو بديل محلي
        while ((t = GroupTable(group, t)) != null && waitingOrder.ContainsKey(t.id) && !(mf != null && mf.leave))
        {
            if (Time.unscaledTime - waitingOrder[t.id] > fallbackServeSeconds) { DeliverOrder(t, "local"); break; }
            if (group.All(g => !g)) yield break;
            yield return null;
        }
        while (group.Any(g => g && !g.served) && !(mf != null && mf.leave)) yield return null;
        var leader = group.FirstOrDefault(g => g);
        if (!leader) yield break;

        if (mf != null)
        {   // زبون الحكم: بيضل قاعد لحتى الحكم يطلب الفاتورة أو المغادرة
            while (!mf.bill && !mf.leave) { if (group.All(g => !g)) yield break; yield return null; }
            if (mf.bill && !mf.leave) yield return WaitSim(Random.Range(3f, 6f));
        }
        else
        {
        float leaveBy = net && net.Connected ? closeMin + 999f : closeMin - Random.Range(4f, 40f);   // متصل: الخادم بيبعت closing_leave بالتدريج           // قبل الإغلاق كل مجموعة بتطلع بوقت مختلف
        yield return WaitSimUntil(Random.Range(15f, 25f), leaveBy);

        if (dayRunning && randomIncidents && Random.value < 0.25f)
        {
            StartCoroutine(leader.RaiseHand(3));
            Ev("call_staff", t.id, cmd, new J().S("reason", Random.value < 0.5f ? "water" : "napkins").S("gesture", "raised_hand").S("camera", "table_cam"));
            StartCoroutine(CallFallback(t));
        }
        if (dayRunning && randomIncidents && Random.value < 0.06f && t.spill == null) MakeSpill(t, cmd);

        yield return WaitSimUntil(Random.Range(15f, 25f), leaveBy);
        while (t.state == TableState.Spill) yield return null;
        if (group.All(g => !g || g.leaving)) yield break;             // طلعوا وقت الإغلاق

        StartCoroutine(leader.RaiseHand(2));
        Ev("bill_requested", t.id, cmd, new J().S("gesture", "bill").S("camera", "table_cam"));
        yield return WaitSimUntil(Random.Range(4f, 8f), closeMin + 30f);
        }

        if (group.All(g => !g || g.leaving)) yield break;
        t = GroupTable(group, t);                       // إذا النادل نقلهم لطاولة ثانية
        bool forget = dayRunning && randomIncidents && Random.value < 0.06f;
        if (forget) MakeLeftItem(t);
        foreach (var g in group) if (g) StartCoroutine(g.Leave());
        yield return new WaitForSeconds(1.5f);
        Ev("guest_left", t.id, cmd, new J().S("camera", "table_cam"));
        if (forget) { yield return new WaitForSeconds(1f); LeftBehind(t, cmd); }
        else t.SetState(TableState.NeedsCleaning);
        waitingClean[t.id] = Time.unscaledTime;
        StartCoroutine(CleanFallback(t));
    }

    IEnumerator CleanFallback(CafeTable t)
    {
        while (waitingClean.ContainsKey(t.id))
        {
            if (Time.unscaledTime - waitingClean[t.id] > (net && net.Connected ? 8f : 4f))   // الوكيل ما بعت clean_table بسرعة: أقرب موظف بينظف فوراً
            {
                waitingClean.Remove(t.id);
                if (t.state == TableState.LeftBehind) Act_Collect(t); else Act_CleanTable(t);
            }
            yield return null;
        }
    }

    static IEnumerator Then(IEnumerator co, System.Action after) { yield return co; after(); }

    // ================================================================ incidents
    void MakeSpill(CafeTable t, string cmd)
    {
        // موديلات بليندر: كاسة ورق مقلوبة عالطاولة (والقهوة سايلة منها) + بقعة لامعة عالأرض جنب الطاولة
        var side = (t.transform.right * (Random.value < 0.5f ? 1 : -1)).With(y: 0).normalized;
        var cup = SpillModel("KnockedCup", t.id + "_KnockedCup");
        cup.transform.position = (t.TopCenter + side * 0.18f).With(y: t.TopCenter.y + 0.002f);
        cup.transform.rotation = Quaternion.LookRotation(side) * Quaternion.Euler(0, Random.Range(-25f, 25f), 0);
        t.items.Add(cup);
        var puddle = SpillModel("SpillPuddle", t.id + "_Spill");
        puddle.transform.position = (t.transform.position + side * (t.seatRadius * 0.75f)).With(y: floorY + 0.003f);
        puddle.transform.rotation = Quaternion.Euler(0, Random.Range(0, 360f), 0);
        puddle.transform.localScale *= Random.Range(0.8f, 1.2f);
        t.spill = puddle;
        t.SetState(TableState.Spill);
        Ev("spill_detected", t.id, cmd, new J().S("object", "coffee cup").S("severity", "medium").N("conf", 0.87f).S("camera", "table_cam"));
        StartCoroutine(SpillFallback(t));
    }

    IEnumerator SpillFallback(CafeTable t)
    {
        float t0 = Time.unscaledTime;
        while (t.spill && Time.unscaledTime - t0 < fallbackCleanSeconds) yield return null;
        if (t.spill) Act_CleanSpill(t);
    }

    void MakeLeftItem(CafeTable t)
    {
        var bag = Prim(PrimitiveType.Cube, new Vector3(0.32f, 0.24f, 0.12f), new Color(0.1f, 0.1f, 0.12f), t.id + "_Handbag");
        bag.transform.position = t.SeatPos(0) + Vector3.up * (chairSeatHeight + 0.12f);
        t.leftItem = bag;
    }

    void LeftBehind(CafeTable t, string cmd)
    {
        t.SetState(TableState.LeftBehind);
        Ev("item_left_behind", t.id, cmd, new J().S("object", "handbag").N("conf", 0.9f).S("camera", "table_cam"));
    }

    CustomerAgent EnsureGuest(CafeTable t, string cmd)
    {
        var g = t.guests.FirstOrDefault(x => x && !x.leaving);
        if (g) return g;
        g = SpawnCustomer(t.SeatPos(0));
        g.SitAt(t, 0); g.served = true;
        t.SetState(TableState.Occupied);
        Ev("guest_seated", t.id, cmd, new J().N("guests", 1).Arr("needs", new string[0]).S("persona", "regular").S("camera", "table_cam"));
        return g;
    }

    void ClearTableSilently(CafeTable t)
    {
        foreach (var g in t.guests.ToList()) if (g) Destroy(g.gameObject);
        t.guests.Clear(); t.ClearItems();
        if (t.spill) Destroy(t.spill);
        if (t.leftItem) Destroy(t.leftItem);
        waitingOrder.Remove(t.id); waitingClean.Remove(t.id);
        t.SetState(TableState.Free);
    }

    // ================================================================ scenarios (لوحة الحكام)
    IEnumerator ScDrinkSpill(string id, string tb)
    {
        var t = Table(tb); if (!t) { net?.Done(id); yield break; }
        var g = EnsureGuest(t, id);
        yield return g.RaiseHand(0.6f);
        MakeSpill(t, id);
        net?.Done(id);
    }

    IEnumerator ScLostBag(string id, string tb)
    {
        var t = Table(tb); if (!t) { net?.Done(id); yield break; }
        EnsureGuest(t, id);
        yield return new WaitForSeconds(1f);
        MakeLeftItem(t);
        foreach (var g in t.guests.ToList()) if (g) StartCoroutine(g.Leave());
        waitingOrder.Remove(t.id);
        yield return new WaitForSeconds(1.5f);
        Ev("guest_left", t.id, id, new J().S("camera", "table_cam"));
        yield return new WaitForSeconds(1.2f);
        LeftBehind(t, id);
        waitingClean[t.id] = Time.unscaledTime;
        StartCoroutine(CleanFallback(t));
        net?.Done(id);
    }

    IEnumerator ScCustomerSeated(string id, string tb, Persona p)
    {
        var t = Table(tb); if (!t) { net?.Done(id); yield break; }
        if (!t.IsFree) ClearTableSilently(t);
        bool orderSent = false;
        StartCoroutine(GroupVisit(id, t, p, p != null ? p.guests : 2, () => orderSent = true));
        while (!orderSent) yield return null;
        net?.Done(id);
    }

    IEnumerator ScWheelchair(string id, Persona p)
    {
        bool done = false;
        StartCoroutine(WheelchairArrival(id, p, true, () => done = true));
        while (!done) yield return null;
        net?.Done(id);
    }

    IEnumerator WheelchairArrival(string cmd, Persona p, bool scenario, System.Action afterOrder = null)
    {
        var guest = SpawnCustomer(Door, wheelchairPrefabs.Count > 0);
        guest.personaId = p != null ? p.id : "wheelchair_guest";
        var group = new List<CustomerAgent> { guest };
        int guests = p != null && p.guests > 0 ? p.guests : 2;
        for (int i = 1; i < guests; i++) group.Add(SpawnCustomer(Door - (door ? door.forward : Vector3.forward) * 0.8f * i));

        waitingWheelchair = guest; reservedForWheelchair = null;
        Ev("door_event", null, cmd, new J().N("guests", guests).B("wheelchair", true).S("camera", "door_cam"));
        Ev("customer_entered", null, cmd, new J().N("guests", guests).S("camera", "door_cam"));

        float t0 = Time.unscaledTime;
        while (reservedForWheelchair == null && Time.unscaledTime - t0 < 6f) yield return null;
        var t = reservedForWheelchair != null ? Table(reservedForWheelchair) : null;
        bool agentPicked = t != null;
        if (!t) t = FreeTable(true) ?? FreeTable() ?? tables.FirstOrDefault();
        if (!t) yield break;
        if (!t.IsFree && !agentPicked) ClearTableSilently(t);
        waitingWheelchair = null;
        t.SetState(TableState.Reserved);

        // موظف يستقبله ويمشي قدّامه
        var s = Staff(StaffRole.Waiter, StaffRole.Cashier);
        bool staffArrived = false;
        s.Enqueue(EscortTask(s, guest, t, () => staffArrived = true));
        while (!staffArrived) yield return null;

        int sat = 0;
        foreach (var g in group) StartCoroutine(Then(g.GoSit(t), () => sat++));
        while (sat < group.Count) yield return null;
        t.SetState(TableState.Occupied);

        string evTable = scenario || agentPicked ? null : t.id;   // null = السيرفر يستخدم الطاولة المحجوزة
        Ev("guest_seated", evTable, cmd, new J().N("guests", group.Count).Arr("needs", new[] { "wheelchair_accessible" }).S("persona", guest.personaId).S("camera", "table_cam"));
        yield return WaitSim(2f);
        yield return PlaceOrder(cmd, evTable, t, p, group.Count);
        afterOrder?.Invoke();
        yield return MealAndLeave(cmd, t, group);
    }

    IEnumerator EscortTask(StaffAgent s, CustomerAgent guest, CafeTable t, System.Action arrived)
    {
        yield return s.GoTo(guest.transform.position + (door ? door.forward : Vector3.forward) * 0.9f);
        s.walker.FaceNow(guest.transform.position);
        yield return new WaitForSeconds(1f);
        arrived();
        yield return s.GoTo(t.ServicePos);
        yield return new WaitForSeconds(2f);
    }

    IEnumerator ScCallWaiter(string id, string tb)
    {
        var t = Table(tb); if (!t) { net?.Done(id); yield break; }
        var g = EnsureGuest(t, id);
        StartCoroutine(g.RaiseHand(4));
        Ev("call_staff", t.id, id, new J().S("reason", "water").S("gesture", "raised_hand").S("camera", "table_cam"));
        yield return new WaitForSeconds(1f);
        net?.Done(id);
    }

    IEnumerator ScBill(string id, string tb)
    {
        var t = Table(tb); if (!t) { net?.Done(id); yield break; }
        var mf = ManualAt(t.id); if (mf != null) mf.bill = true;
        var g = EnsureGuest(t, id);
        StartCoroutine(g.RaiseHand(2.5f));
        Ev("bill_requested", t.id, id, new J().S("gesture", "bill").S("camera", "table_cam"));
        yield return new WaitForSeconds(1f);
        net?.Done(id);
    }

    IEnumerator ScDelivery(string id, ServerMsg m)
    {
        var items = m.items != null && m.items.Length > 0 ? m.items.ToList() : new List<MenuLine> {
            new MenuLine { item_code = "croissant_cheese_std_warm", qty = 24 },
            new MenuLine { item_code = "water_still_std_cold", qty = 24 } };
        yield return DeliveryRun(id, m.po_id, items);
        net?.Done(id);
    }

    // ---------- سيارات الزبائن: كل تشغيل بتتوزع عشوائياً على المواقف (تنويع لكاميرا الباركينق)
    readonly List<GameObject> parked = new List<GameObject>();
    public void SpawnParkedCars()
    {
        foreach (var g in parked) if (g) Destroy(g);
        parked.Clear();
        EnsureVehicles();
        var bays = parkingBays.Where(b => b).OrderBy(_ => Random.value).ToList();
        var cars = carPrefabs.Where(c => c).OrderBy(_ => Random.value).ToList();
        for (int i = 0; i < Mathf.Min(staffCars, bays.Count, cars.Count); i++)
            parked.Add(SpawnVehicle(cars[i], bays[i].position, bays[i].rotation, "StaffCar_" + cars[i].name));
    }

    // إذا Build Scene انعمل قبل ما تنضاف السيارات: نلقطها من المشروع ومن علامات المواقف الموجودة
    void EnsureVehicles()
    {
        if (parkingBays.Count(b => b) == 0)
            parkingBays = FindObjectsByType<Transform>(FindObjectsSortMode.None).Where(t => t.name.StartsWith("ParkingBay")).OrderBy(t => t.name).ToList();
#if UNITY_EDITOR
        if (carPrefabs.Count(c => c) == 0 || !vanPrefab)
        {
            foreach (var guid in UnityEditor.AssetDatabase.FindAssets("t:Model", new[] { "Assets" }))
            {
                var path = UnityEditor.AssetDatabase.GUIDToAssetPath(guid);
                if (!path.Replace('\\', '/').Contains("/Vehicles/")) continue;
                var go = UnityEditor.AssetDatabase.LoadAssetAtPath<GameObject>(path);
                if (!go) continue;
                if (go.name.StartsWith("Car_") && !carPrefabs.Contains(go)) carPrefabs.Add(go);
                if (go.name.StartsWith("Van_") && !vanPrefab) vanPrefab = go;
            }
        }
#endif
        if (carPrefabs.Count(c => c) == 0 || parkingBays.Count == 0)
            Debug.LogWarning($"[Cafe] Parking: cars {carPrefabs.Count(c => c)}, bays {parkingBays.Count}. Run Cafe > Build Scene again.");
    }

    readonly Dictionary<Transform, GameObject> bayCar = new Dictionary<Transform, GameObject>();

    // زبون جاي بسيارة: تدخل من الشارع وتصف بموقف فاضي (ذوي الاحتياجات للكرسي المتحرك بس)
    GameObject CarArrives(bool accessible)
    {
        if (Random.value > carChance || carPrefabs.Count(c => c) == 0) return null;
        var taken = new HashSet<Transform>(bayCar.Where(kv => kv.Value).Select(kv => kv.Key));
        foreach (var g in parked) if (g) taken.Add(parkingBays.OrderBy(b => b ? Vector3.Distance(b.position, g.transform.position) : 999).First());
        var free = parkingBays.Where(b => b && !taken.Contains(b) && (accessible ? b.name.Contains("Accessible") : !b.name.Contains("Accessible"))).ToList();
        if (free.Count == 0) return null;
        var bay = free[Random.Range(0, free.Count)];
        var cars = carPrefabs.Where(c => c).ToList();
        var from = bay.position - bay.forward * 7f;
        var car = SpawnVehicle(cars[Random.Range(0, cars.Count)], from, bay.rotation, "CustomerCar");
        bayCar[bay] = car;
        StartCoroutine(Drive(car.transform, bay.position, false));
        return car;
    }

    IEnumerator CarLeaves(GameObject car)
    {
        if (!car) yield break;
        var bay = bayCar.FirstOrDefault(kv => kv.Value == car).Key;
        yield return new WaitForSeconds(Random.Range(1f, 3f));
        if (car && bay) yield return Drive(car.transform, bay.position - bay.forward * 7f, true);
        if (bay) bayCar.Remove(bay);
        if (car) Destroy(car);
    }

    GameObject SpawnVehicle(GameObject prefab, Vector3 pos, Quaternion rot, string name)
    {
        var root = new GameObject(name);
        pos.y = floorY; root.transform.SetPositionAndRotation(pos, rot);
        var m = Instantiate(prefab, root.transform);
        m.transform.localPosition = Vector3.zero;
        m.transform.localRotation = prefab.transform.localRotation;   // دوران الـ FBX الأصلي (مقدمة السيارة = +Z)
        return root;
    }

    IEnumerator Drive(Transform car, Vector3 to, bool reverse)
    {
        Vector3 from = car.position; to.y = from.y;
        float dist = Vector3.Distance(from, to), t = 0, dur = Mathf.Max(0.5f, dist / Mathf.Max(0.5f, vanSpeed) * (reverse ? 1.4f : 1f));
        var face = reverse ? from - to : to - from; face.y = 0;
        if (face.sqrMagnitude > 1e-3f) car.rotation = Quaternion.LookRotation(face);
        while (t < 1)
        {
            t += Time.deltaTime / dur;
            float e = Mathf.SmoothStep(0, 1, Mathf.Clamp01(t));   // يتسارع ويبطّئ
            car.position = Vector3.Lerp(from, to, e);
            yield return null;
        }
    }

    // فان المورد: يدخل ممر DELIVERY، يوقف جنب باب المستودع، السائق ينزل الصندوق، ويرجع الفان لورا ويطلع
    IEnumerator VanDelivery(string cmd, string poId, List<MenuLine> items)
    {
        var van = SpawnVehicle(vanPrefab, vanStart.position, Quaternion.LookRotation((vanStop.position - vanStart.position).With(y: 0)), "Supplier_Van");
        Ev("vehicle_arriving", null, cmd, new J().S("vehicle", "delivery_van").S("camera", "parking_cam"));
        yield return Drive(van.transform, vanStop.position, false);
        yield return new WaitForSeconds(1f);
        Vector3 start = vanCourierOut ? vanCourierOut.position : vanStop.position;
        var prefab = staffPrefabs.Count > 0 ? staffPrefabs[staffPrefabs.Count - 1] : null;
        var go = SpawnAgent(prefab, start, true);
        go.name = "Supplier_Courier";
        var courier = go.AddComponent<StaffAgent>();
        courier.role = StaffRole.Courier; courier.home = start;
        yield return null;
        var box = Prim(PrimitiveType.Cube, new Vector3(0.45f, 0.35f, 0.35f), new Color(0.6f, 0.45f, 0.25f), "DeliveryBox");
        courier.Carry(box);
        Vector3 drop = kitchen ? kitchen.position : counter ? counter.position + counter.forward * 1.7f : Vector3.zero;
        var inPath = new List<Vector3>();
        if (storageDoorOut) inPath.Add(storageDoorOut.position);
        if (backDoor) inPath.Add(backDoor.position);
        inPath.Add(drop);
        yield return courier.walker.Follow(inPath.ToArray());
        courier.PutDown(box, drop + Vector3.up * 0.17f);
        var j = new J().S("supplier", "Fresh Supplies Co.").Items("items", items).S("camera", "back_door_cam").S("vehicle", "delivery_van");
        if (!string.IsNullOrEmpty(poId)) j.S("po_id", poId);
        Ev("delivery_arrived", null, cmd, j);
        yield return new WaitForSeconds(1.5f);
        inPath.Reverse(); inPath.RemoveAt(0); inPath.Add(start);
        yield return courier.walker.Follow(inPath.ToArray());
        Destroy(go);
        yield return new WaitForSeconds(1f);
        yield return Drive(van.transform, vanStart.position, true);
        Destroy(van);
        Ev("vehicle_left", null, cmd, new J().S("vehicle", "delivery_van").S("camera", "parking_cam"));
        yield return new WaitForSeconds(15f);
        if (box) Destroy(box);
    }

    IEnumerator DeliveryRun(string cmd, string poId, List<MenuLine> items)
    {
        if (vanPrefab && vanStart && vanStop) { yield return VanDelivery(cmd, poId, items); yield break; }
        Vector3 start = backDoor ? backDoor.position : Door;
        var prefab = staffPrefabs.Count > 0 ? staffPrefabs[staffPrefabs.Count - 1] : null;
        var go = SpawnAgent(prefab, start, true);
        go.name = "Supplier_Courier";
        var courier = go.AddComponent<StaffAgent>();
        courier.role = StaffRole.Courier; courier.home = start;
        yield return null;
        var box = Prim(PrimitiveType.Cube, new Vector3(0.45f, 0.35f, 0.35f), new Color(0.6f, 0.45f, 0.25f), "DeliveryBox");
        courier.Carry(box);
        Vector3 drop = kitchen ? kitchen.position : counter ? counter.position + counter.forward * 1.7f : Vector3.zero;
        yield return courier.walker.Follow(Route(start, drop));
        courier.PutDown(box, drop + Vector3.up * 0.17f);
        var j = new J().S("supplier", "Fresh Supplies Co.").Items("items", items).S("camera", "back_door_cam");
        if (!string.IsNullOrEmpty(poId)) j.S("po_id", poId);
        Ev("delivery_arrived", null, cmd, j);
        yield return new WaitForSeconds(1.5f);
        yield return courier.walker.Follow(Route(drop, start));
        Destroy(go);
        yield return new WaitForSeconds(20f);
        if (box) Destroy(box);
    }

    // ================================================================ agent_action → حركة الموظفين
    void HandleAction(ServerMsg m)
    {
        var t = string.IsNullOrEmpty(m.table) ? null : Table(m.table);
        // الزبون انتقل لطاولة ثانية والخادم لسا بيستعمل الرقم القديم: الطلب بيلحقه
        if (t && t.guests.Count == 0 && relocatedTo.TryGetValue(t.id, out var movedTo) && Table(movedTo)
            && (m.action == "prepare_order" || m.action == "deliver_order" || m.action == "answer_call" || m.action == "bring_bill" || m.action == "take_order" || m.action == "remake_order"))
            t = Table(movedTo);
        switch (m.action)
        {
            case "prepare_order":
                if (!t) t = tables.Where(x => waitingOrder.ContainsKey(x.id) && !preparing.Contains(x.id) && !atPass.ContainsKey(x.id)).OrderBy(x => waitingOrder[x.id]).FirstOrDefault();
                if (t && IsJourneyTable(t) && m.items != null && m.items.Length > 0) tableOrders[t.id] = m.items.ToList();   // زبون الرحلة طلب من الداشبورد
                if (t && (waitingOrder.ContainsKey(t.id) || IsJourneyTable(t))) PrepareOrder(t);   // بس لطلب زبون قاعد فعلاً بالمشهد
                else if (t) Debug.Log("[Cafe] prepare_order " + t.id + " ignored: no customer ordered at this table");
                break;
            case "deliver_order":
                if (t && IsJourneyTable(t) && m.items != null && m.items.Length > 0 && !tableOrders.ContainsKey(t.id)) tableOrders[t.id] = m.items.ToList();
                if (t && (m.remake || remakeTables.Contains(t.id))) { remakeTables.Remove(t.id); var w = PickStaff(m, StaffRole.Waiter); w.EnqueueUrgent(DeliverTask(w, t, true)); }
                else if (t && (waitingOrder.ContainsKey(t.id) || preparing.Contains(t.id) || atPass.ContainsKey(t.id) || IsJourneyTable(t))) DeliverOrder(t, m.order_id, PickStaff(m, StaffRole.Waiter));
                break;
            case "clean_table":
                if (t && !(cleanQueued.TryGetValue(t.id, out var qAt) && Time.unscaledTime - qAt < 90f))           // تذكير ثاني لنفس الطاولة: الشغلة أصلاً بطابور حدا
                {
                    waitingClean.Remove(t.id);
                    var c = PickStaff(m, StaffRole.Cleaner, StaffRole.Waiter);
                    if (c && c.Load >= 2) { var free = Staff(StaffRole.Cleaner, StaffRole.Waiter); if (free && free.Load < c.Load) c = free; }   // اللي سمّاه الوكيل مشغول بزباين: أفضى واحد بالصالة بياخذها
                    cleanQueued[t.id] = Time.unscaledTime;
                    // طاولة وسخة فعلاً وفاضية: أول شغلة بعد اللي بإيده (كانت آخر الطابور وما يوصلها الدور طول ما في زباين)
                    if (t.state != TableState.Free && t.state != TableState.Reserved && t.guests.Count(g => g && !g.leaving) == 0) c.EnqueueUrgent(CleanTaskOnce(c, t)); else c.Enqueue(CleanTaskOnce(c, t));
                }
                break;
            case "assist_entry": case "greet_guest": case "greet_at_door": case "assist_guest":
                { var a = !string.IsNullOrEmpty(m.assist_id) && assists.ContainsKey(m.assist_id) ? assists[m.assist_id] : assists.Values.FirstOrDefault(x => x.host == null && !x.finished); if (a != null) StartAssist(a, m); }
                break;
            case "clean_spill":
                if (!string.IsNullOrEmpty(m.spill_id) && floorSpills.ContainsKey(m.spill_id)) CleanFloorSpill(floorSpills[m.spill_id], m);
                else if (t && t.spill) { var c = PickStaff(m, StaffRole.Cleaner, StaffRole.Waiter); c.EnqueueUrgent(SpillTask(c, t)); }
                else { var fs = NearestFloorSpill(t); if (fs != null) CleanFloorSpill(fs, m); }
                break;
            case "collect_item": if (t) { waitingClean.Remove(t.id); var w = PickStaff(m, StaffRole.Waiter, StaffRole.Cashier); w.Enqueue(CollectTask(w, t)); } break;
            case "serve_water": if (t) { waterServed.Add(t.id); var w = PickStaff(m, StaffRole.Waiter); w.EnqueueUrgent(WaterTask(w, t, Mathf.Clamp(Mathf.Max(m.qty, t.guests.Count(g => g && !g.leaving)), 1, 4), t.guests.Count, m.command_id)); } break;
            case "answer_call": if (t) { callPending.Remove(t.id); var w = PickStaff(m, StaffRole.Waiter); w.EnqueueUrgent(AnswerCallTask(w, t)); } break;
            case "bring_bill": if (t) { var w = PickStaff(m, StaffRole.Waiter); w.EnqueueUrgent(VisitTable(w, t, 1.5f, "bill")); } break;
            case "take_order": if (t) { var w = PickStaff(m, StaffRole.Waiter); w.EnqueueUrgent(TakeOrderTask(w, t, m.stay_min > 0 ? m.stay_min : m.minutes, m.task_id)); } break;
            case "remake_order": case "remake_free": RemakeOrder(m, t); break;
            case "place_wet_sign": PlaceWetSign(m, t); break;
            case "remove_wet_sign": RemoveWetSign(m, t); break;
            case "check_bill": { var w = PickStaff(m, StaffRole.Cashier, StaffRole.Waiter, StaffRole.Manager); if (w) w.EnqueueUrgent(CheckBillTask(w, t, m)); } break;
            case "stop_duty": StopDuty(m); break;
            case "talk_to_guest": if (t) { var w = PickStaff(m, StaffRole.Waiter); talking[t.id] = true; w.EnqueueUrgent(TalkTask(w, t, m)); } break;     // النادل بيوقف يحكي مع الزبون (الأسئلة بالداشبورد)
            case "end_talk": if (t) talking.Remove(t.id); break;
            case "relocate_guest": case "move_guest": if (t) { var w = PickStaff(m, StaffRole.Waiter); w.Enqueue(RelocateTask(w, t, Table(m.to_table), m)); } break;
            case "watch_notify": case "watch_alert": { var w = PickStaff(m, StaffRole.Waiter, StaffRole.Kitchen, StaffRole.Cashier); var sw = w ? w.GetComponentInChildren<SmartWatch>() : null; if (sw) sw.Ping(true); break; }
            case "batch_prepare":   // نفس المشروب لكذا طاولة مرة وحدة (الباريستا بيعملهم سوا)
                if (m.tables != null) foreach (var id in m.tables) { var bt = Table(id); if (bt && (waitingOrder.ContainsKey(bt.id) || IsJourneyTable(bt))) PrepareOrder(bt); }
                break;
            case "last_call": break;                                  // آخر طلب (الداشبورد بيعرضه)
            case "closing_bill": if (t) { var w = PickStaff(m, StaffRole.Waiter); w.EnqueueUrgent(VisitTable(w, t, 1.5f, "bill")); } break;
            case "closing_leave":
                if (t && t.guests.Any(g => g && !g.leaving)) StartCoroutine(g0Leave(t, t.guests.Where(g => g && !g.leaving).ToList()));
                break;
            case "help_bar": case "help_kitchen": { var w = PickStaff(m, StaffRole.Waiter); w.Enqueue(HelpAtPass(w, m)); break; }   // موظف الصالة بيساعد من عند الشباك (ما بيدخل)
            case "assist_door":
                if (!string.IsNullOrEmpty(m.table)) reservedForWheelchair = m.table;
                if (t) t.SetState(TableState.Reserved);
                break;
            case "notify_manager":
            case "purchase_order": { var mg = Staff(StaffRole.Cashier, StaffRole.Manager); if (mg) mg.Enqueue(Gesture(mg)); break; }
            case "warn_staff": StartCoroutine(WarnStaff(m.staff_id)); break;
            case "led_set": if (t && !lampMsgsSeen) t.SetLed(m.color, m.blink); break;   // القديم: بيتجاهل لما يوصل table_lamp
            case "hold_table": if (t && t.guests.Count == 0) t.SetState(TableState.Reserved); break;      // الحجز: الطاولة محجوزة
            case "release_table": if (t && t.state == TableState.Reserved && t.guests.Count == 0) t.SetState(TableState.Free); break;
            case "seat_waiting": SeatWaiting(m.group_id, t); break;                                         // البيجر رنّ
            case "break_start": { var s = staff.FirstOrDefault(x => x && x.staffId == m.staff_id); if (s && !s.onBreak) { s.onBreak = true; s.Enqueue(BreakTask(s)); } break; }
            case "break_end": { var s = staff.FirstOrDefault(x => x && x.staffId == m.staff_id); if (s) s.onBreak = false; break; }
            case "break_deferred": { var s = staff.FirstOrDefault(x => x && x.staffId == m.staff_id); if (s && !s.onBreak) s.Enqueue(Gesture(s)); break; }
            case "receive_delivery": StartCoroutine(DeliveryRun(m.command_id, m.po_id, m.items != null ? m.items.ToList() : new List<MenuLine>())); break;
            default: HandleChore(m, t); break;   // مهام وقت الهدوء: wipe_tables, mop_floor, tidy_storage, restock_bar, prep_station, wipe_counter
        }
    }

    readonly HashSet<string> preparing = new HashSet<string>();
    readonly Dictionary<string, List<GameObject>> atPass = new Dictionary<string, List<GameObject>>();   // طلبات جاهزة على كاونتر التسليم
    int passSlot;

    List<MenuLine> OrderOf(CafeTable t) => tableOrders.TryGetValue(t.id, out var l) ? l : new List<MenuLine> { new MenuLine { item_code = "americano_m_hot" } };
    static bool IsDrink(string code) => code != null && (code.Contains("_hot") || code.Contains("_iced") || code.Contains("water") || code.Contains("coffee") || code.Contains("tea"));

    // المطبخ/الباريستا: يحضّر الطلب بمكانه، يحمله، ويحطه على كاونتر التسليم
    public void PrepareOrder(CafeTable t)
    {
        if (!t || preparing.Contains(t.id) || atPass.ContainsKey(t.id)) return;
        preparing.Add(t.id);
        var lines = OrderOf(t);
        bool drinks = lines.Count(l => IsDrink(l.item_code)) * 2 >= lines.Count;
        var k1 = staff.FirstOrDefault(x => x && x.staffId == "K1"); var k2 = staff.FirstOrDefault(x => x && x.staffId == "K2");
        var cook = drinks ? (k1 ?? k2) : (k2 ?? k1);
        if (cook && k1 && k2 && cook.Load > 1) cook = cook == k1 ? k2 : k1;
        if (!cook) cook = Staff(StaffRole.Kitchen, StaffRole.Barista);
        cook.Enqueue(PrepTask(cook, t, lines));
    }

    IEnumerator PrepTask(StaffAgent k, CafeTable t, List<MenuLine> lines)
    {
        yield return KitchenGo(k, k.home);
        k.walker.FaceNow(k.home + (k.staffId == "K1" || !kitchenWork ? Fwd : kitchenWork.forward));
        int units = lines.Sum(l => Mathf.Clamp(l.qty, 1, 4));
        float prepSec = Mathf.Min(12f, 2.5f + 1.2f * units) * Random.Range(0.85f, 1.15f);   // وقت التحضير حسب حجم الطلب
        if (k.staffId == "K1" && barista && !InKitchen(k.home)) yield return BaristaWork(k, prepSec);   // مطحنة ← إسبريسو ← حليب
        else yield return k.Work(prepSec, true);
        var items = new List<GameObject>();
        foreach (var ln in lines)
            for (int q = 0; q < Mathf.Clamp(ln.qty, 1, 4); q++)
            {
                var it = MenuItem(ln.item_code); k.Carry(it);
                it.transform.localPosition = new Vector3((items.Count % 3 - 1) * 0.12f, 0, (items.Count / 3) * 0.12f);
                items.Add(it);
            }
        // الطباخ (K2) بيحط الأكل على الشباك من جوّا المطبخ (بدون ما يطلع من الباب)، والباريستا (K1) من جهة الكاونتر
        bool fromKitchen = InKitchen(k.home);
        yield return KitchenGo(k, fromKitchen ? PassStaffSide : PassBarSide);
        k.walker.FaceNow(PassTop.With(y: floorY));
        Vector3 basePos = PassTop + Right * ((passSlot++ % 3) - 1) * 0.4f;
        for (int i = 0; i < items.Count; i++)
        {
            k.PutDown(items[i], basePos + Right * ((i % 3) - 1) * 0.12f + Fwd * ((i / 3) * 0.12f - 0.06f));
            yield return new WaitForSeconds(0.2f);
        }
        if (k.anim) k.anim.carrying = false;
        preparing.Remove(t.id);
        atPass[t.id] = items;
        Ev("order_ready", t.id, dayCmdId, new J().S("station", "pass").S("staff_id", k.staffId).S("camera", "counter_cam"));
    }

    void DeliverOrder(CafeTable t, string orderId, StaffAgent who = null)
    {
        waitingOrder.Remove(t.id);
        if (!preparing.Contains(t.id) && !atPass.ContainsKey(t.id)) PrepareOrder(t);
        var w = who ? who : Staff(StaffRole.Waiter);
        w.EnqueueUrgent(DeliverTask(w, t));
    }

    // موظف الصالة: يروح لكاونتر التسليم، يستنى الطلب يجهز، يحمله ويوصله للطاولة
    // remake = بديل لصنف غلط: بعد ما يحط الجديد بيرجّع الغلط عالشباك
    IEnumerator DeliverTask(StaffAgent w, CafeTable t, bool remake = false)
    {
        int before = t.items.Count;
        yield return w.GoTo(PassSlot(w));
        w.walker.FaceNow(PassTop.With(y: floorY));
        float until = Time.time + 40f;
        while (!atPass.ContainsKey(t.id) && Time.time < until) yield return null;
        List<GameObject> carried;
        if (atPass.TryGetValue(t.id, out var ready)) { atPass.Remove(t.id); carried = ready.Where(g => g).ToList(); }
        else
        {
            preparing.Remove(t.id);
            carried = new List<GameObject>();
            foreach (var ln in OrderOf(t)) for (int q = 0; q < Mathf.Clamp(ln.qty, 1, 4); q++) carried.Add(MenuItem(ln.item_code));
        }
        for (int i = 0; i < carried.Count; i++)
        {
            w.Carry(carried[i]);
            carried[i].transform.localRotation = Quaternion.identity;
            carried[i].transform.localPosition = new Vector3((i % 3 - 1) * 0.12f, 0, (i / 3) * 0.12f);
        }
        yield return new WaitForSeconds(0.4f);
        yield return w.GoTo(t.ServicePos);
        if (t.guests.Count(g => g && !g.leaving) == 0)          // الزباين طلعوا وهو جاي: بيرجّع الطلب للمطبخ بدل ما يحطه على طاولة فاضية
        { foreach (var it in carried) if (it) Destroy(it); w.DropCarry(); if (w.anim) w.anim.carrying = false; yield break; }
        w.walker.FaceNow(t.transform.position);
        for (int i = 0; i < carried.Count; i++)
        {
            w.PutDown(carried[i], t.ItemPos(i));
            t.items.Add(carried[i]);
            yield return new WaitForSeconds(0.25f);
        }
        if (w.anim) w.anim.carrying = false;
        foreach (var g in t.guests) if (g) g.served = true;
        if (remake && before > 0) yield return TakeBackWrong(w, t, t.items.Count - before);
    }

    void Act_CleanTable(CafeTable t)
    {
        // أقرب موظف صالة (منظّف أو نادل) للطاولة
        var c = staff.Where(s => s && (s.role == StaffRole.Cleaner || s.role == StaffRole.Waiter) && !s.onBreak)
                     .OrderBy(s => (s.transform.position - t.transform.position).sqrMagnitude).FirstOrDefault() ?? Staff(StaffRole.Cleaner, StaffRole.Waiter);
        if (!c || (cleanQueued.TryGetValue(t.id, out var at) && Time.unscaledTime - at < 90f)) return;   // في حدا رايح ينظفها
        cleanQueued[t.id] = Time.unscaledTime;
        c.EnqueueUrgent(CleanTaskOnce(c, t));
    }

    // صحون عالصينية + فوطة + رجوع الصحون للشباك (CafeSim.Life.cs)
    IEnumerator CleanTask(StaffAgent c, CafeTable t) => CleanTaskLife(c, t);

    // طاولة وحدة = شغلة تنظيف وحدة بالطابور، مهما الوكيل ذكّر
    readonly Dictionary<string, float> cleanQueued = new Dictionary<string, float>();   // (90 ث احتياط لو الشغلة انقطعت)
    IEnumerator CleanTaskOnce(StaffAgent c, CafeTable t)
    {
        try { if (t && t.guests.Count(g => g && !g.leaving) == 0) yield return CleanTaskLife(c, t); }
        finally { if (t) cleanQueued.Remove(t.id); }
    }

    void Act_CleanSpill(CafeTable t) { var c = Staff(StaffRole.Cleaner, StaffRole.Waiter); c.Enqueue(SpillTask(c, t)); }

    // يافطة أرض مبلولة + ممسحة + فوطة (CafeSim.Life.cs)
    IEnumerator SpillTask(StaffAgent c, CafeTable t) => SpillTaskLife(c, t);

    void Act_Collect(CafeTable t) { var w = Staff(StaffRole.Waiter, StaffRole.Cashier); w.Enqueue(CollectTask(w, t)); }

    IEnumerator CollectTask(StaffAgent w, CafeTable t)
    {
        yield return w.GoTo(t.ServicePos);
        if (t.leftItem) w.Carry(t.leftItem, false);
        t.leftItem = null;
        t.ClearItems();
        t.SetState(t.guests.Count > 0 ? TableState.Occupied : TableState.Free);
        if (lostFound)
        {
            yield return w.GoTo(lostFound.position);
            var bag = w.hand.childCount > 0 ? w.hand.GetChild(0).gameObject : null;
            if (bag) w.PutDown(bag, lostFound.position + Vector3.up * 0.9f);
        }
        if (w.anim) w.anim.carrying = false;
        Ev("item_stored", t.id, dayCmdId, new J().S("object", "handbag").S("camera", "counter_cam"));
    }

    IEnumerator VisitTable(StaffAgent w, CafeTable t, float seconds, string carry)
    {
        GameObject folder = null;
        if (carry == "bill") { folder = Prim(PrimitiveType.Cube, new Vector3(0.12f, 0.02f, 0.2f), Color.black, "BillFolder"); w.Carry(folder, false); }
        yield return w.GoTo(t.ServicePos);
        w.walker.FaceNow(t.transform.position);
        if (folder) { w.PutDown(folder, t.TopCenter + Vector3.up * 0.01f); t.items.Add(folder); }
        yield return new WaitForSeconds(seconds);
        if (w.anim) w.anim.carrying = false;
    }

    IEnumerator Gesture(StaffAgent s)
    {
        if (s.anim) s.anim.raiseHand = true;
        yield return new WaitForSeconds(2f);
        if (s.anim) s.anim.raiseHand = false;
    }

    // ================================================================ تجربة بدون سيرفر + لوحة صغيرة
    public void Violate(string kind) => HandleCommand(new ServerMsg { type = "command", id = NewLocalId(), scenario = "uniform_violation", violation = kind, speed = 2 });

    public void RunLocal(string scenario, string table = null)
    {
        var m = new ServerMsg { type = "command", id = NewLocalId(), scenario = scenario, table = table, speed = 2 };
        if (scenario == "customer_seated")
            m.persona = new Persona { id = "family_nut_allergy", guests = 3, needs = new[] { "child_seat" }, allergies = new[] { "Tree nuts" },
                items = new[] { new MenuLine { item_code = "latte_m_hot", qty = 2 }, new MenuLine { item_code = "kunafa_nabulsia_std_warm", qty = 1 } } };
        HandleCommand(m);
    }

    bool showHud = true;
    void OnGUI()
    {
        if (Event.current.type == EventType.KeyDown && Event.current.keyCode == KeyCode.F2) devToggle = !devToggle;
        bool online = net && net.Connected;
        FastForwardOverlay();
        if (!ShowDevUi) { CompactHud(online); return; }
        if (!showHud) { if (GUI.Button(new Rect(10, 10, 60, 24), "HUD")) showHud = true; return; }
        GUILayout.BeginArea(new Rect(10, 10, 360, Screen.height - 20), GUI.skin.box);
        GUILayout.Label(online ? "● Server connected" : "○ Offline (" + (net ? net.LastError : "no client") + ")");
        int h = (int)(clockMin / 60), mi = (int)(clockMin % 60);
        GUILayout.Label($"Day: {(dayRunning ? (dayPaused ? "paused" : "running") : "stopped")}   {dayDate} {h:00}:{mi:00}   x{speed}   ~{GroupsPerHour(clockMin):0.0} groups/h");
        GUILayout.Label("Tables: " + string.Join("  ", tables.Select(t => t.id + ":" + t.state.ToString().Substring(0, 3))));
        GUILayout.Space(4);
        GUILayout.Label(online ? "Day (same day as the dashboard):" : "Local test (works without server):");
        GUILayout.BeginHorizontal();
        if (GUILayout.Button("Start Day")) RequestDay("start", 2);
        if (GUILayout.Button(dayPaused ? "Resume" : "Pause")) RequestDay(dayPaused ? "resume" : "pause", speed);
        if (GUILayout.Button("x10")) RequestDay("speed", 10);
        if (GUILayout.Button("Stop")) RequestDay("stop", speed);
        GUILayout.EndHorizontal();
        autoStartDayOnPlay = GUILayout.Toggle(autoStartDayOnPlay, "Play starts the day automatically");
        GUILayout.BeginHorizontal();
        if (GUILayout.Button("Spill T2")) RunLocal("drink_spill", "T2");
        if (GUILayout.Button("Bag T4")) RunLocal("lost_bag", "T4");
        if (GUILayout.Button("Seat T4")) RunLocal("customer_seated", "T4");
        GUILayout.EndHorizontal();
        GUILayout.BeginHorizontal();
        if (GUILayout.Button("Wheelchair")) RunLocal("wheelchair_door");
        if (GUILayout.Button("Call T3")) RunLocal("call_waiter", "T3");
        if (GUILayout.Button("Bill T1")) RunLocal("bill_request", "T1");
        if (GUILayout.Button("Delivery")) RunLocal("supplier_delivery");
        GUILayout.EndHorizontal();
        GUILayout.Label("Uniform violation (60s):");
        GUILayout.BeginHorizontal();
        if (GUILayout.Button("K1 no net")) Violate("no_hairnet");
        if (GUILayout.Button("K2 no gloves")) Violate("no_gloves_kitchen");
        if (GUILayout.Button("H1 no gloves")) Violate("no_gloves");
        if (GUILayout.Button("H2 no uniform")) Violate("no_uniform");
        GUILayout.EndHorizontal();
        if (net) foreach (var line in net.log) GUILayout.Label(line, GUILayout.MaxWidth(350));
        GUILayout.BeginHorizontal();
        if (GUILayout.Button("Hide")) showHud = false;
        if (online && GUILayout.Button("Close dev panel")) devToggle = false;
        GUILayout.EndHorizontal();
        GUILayout.EndArea();
    }
}

public static class VecExt
{
    public static Vector3 With(this Vector3 v, float? x = null, float? y = null, float? z = null) =>
        new Vector3(x ?? v.x, y ?? v.y, z ?? v.z);
}
