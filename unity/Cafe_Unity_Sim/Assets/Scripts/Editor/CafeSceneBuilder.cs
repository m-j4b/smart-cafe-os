// CafeSceneBuilder.cs — قائمة Cafe فوق: تجهّز الموديلات وتبني المشهد كامل بضغطة.
#if UNITY_EDITOR
using System.Collections.Generic;
using System.Linq;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;

public static class CafeSceneBuilder
{
    // ترقيم الكافيه: 1-10 جوّا، 11-14 برّا. مجسمات بليندر (MK_T#) لسا على الترقيم القديم، فبنترجمه هون
    static readonly Dictionary<string, string> Renumber = new Dictionary<string, string>
        { { "T14", "T10" }, { "T10", "T11" }, { "T11", "T12" }, { "T12", "T13" }, { "T13", "T14" } };

    [MenuItem("Cafe/1) Prepare Models (Generic rig)")]
    public static void PrepareModels()
    {
        int n = 0;
        foreach (var path in ModelPaths())
        {
            var file = System.IO.Path.GetFileNameWithoutExtension(path);
            if (!(file.StartsWith("Customer_") || file.StartsWith("Staff_"))) continue;
            var mi = AssetImporter.GetAtPath(path) as ModelImporter;
            if (mi == null || (mi.animationType == ModelImporterAnimationType.Generic && mi.isReadable)) continue;
            mi.animationType = ModelImporterAnimationType.Generic;
            mi.isReadable = true;   // داتا YOLO: مكان اليد من رؤوس الموديل
            mi.avatarSetup = ModelImporterAvatarSetup.CreateFromThisModel;
            mi.SaveAndReimport(); n++;
        }
        Debug.Log($"[Cafe] Generic rig set on {n} character models.");
    }

    [MenuItem("Cafe/2) Build Scene")]
    public static void Build()
    {
        PrepareModels();
        var paths = ModelPaths().ToList();
        GameObject Load(string p) => AssetDatabase.LoadAssetAtPath<GameObject>(p);
        string Name(string p) => System.IO.Path.GetFileNameWithoutExtension(p);

        // 1) الكافيه
        var envPath = paths.FirstOrDefault(p => Name(p) == "Cafe_Environment");
        var env = GameObject.Find("Cafe_Environment");
        if (!env && envPath != null)
        {
            env = (GameObject)PrefabUtility.InstantiatePrefab(Load(envPath));
            env.name = "Cafe_Environment";
        }
        Bounds b = new Bounds(Vector3.zero, new Vector3(8, 3, 12));
        if (env)
        {
            var rs = env.GetComponentsInChildren<Renderer>().Where(r => r.bounds.size.magnitude < 30f).ToArray();
            if (rs.Length > 0) { b = rs[0].bounds; foreach (var r in rs) b.Encapsulate(r.bounds); }
        }
        float floorY = env ? Mathf.Clamp(b.min.y, -0.2f, 0.2f) : 0f;
        if (Mathf.Abs(floorY) < 0.2f) floorY = 0f;

        // 2) الجذر
        var root = GameObject.Find("CafeSim") ?? new GameObject("CafeSim");
        GetOrAdd<CafeServerClient>(root);
        var sim = GetOrAdd<CafeSim>(root);

        // 3) النقاط: نمسح القديم كله ونقرأ المواقع الحقيقية من الكافيه (MK_* بالملف، وإذا ناقصة من أسماء المجسمات)
        var old = root.transform.Find("Markers");
        if (old) Object.DestroyImmediate(old.gameObject);
        var markers = Child(root.transform, "Markers");
        var all = env ? env.GetComponentsInChildren<Transform>(true) : new Transform[0];
        var mk = all.Where(t => t.name.StartsWith("MK_")).GroupBy(t => t.name).ToDictionary(g => g.Key, g => g.First());
        Vector3? Pos(string mkName, params string[] meshNames)
        {
            if (mk.TryGetValue(mkName, out var m)) return m.position;
            foreach (var n in meshNames)
            {
                var hits = all.Where(t => t.name == n || t.name.StartsWith(n + "_")).Select(t => t.GetComponent<Renderer>()).Where(r => r).ToList();
                if (hits.Count == 0) continue;
                var bb = hits[0].bounds; foreach (var r in hits) bb.Encapsulate(r.bounds);
                return new Vector3(bb.center.x, bb.min.y, bb.center.z);
            }
            return null;
        }
        Vector3 c = new Vector3(b.center.x, floorY, b.center.z);
        Vector3 doorP = Pos("MK_Door", "Entrance_Walk") ?? c;
        float floor = doorP.y;
        Vector3 counterP = Pos("MK_Counter", "Counter_High_Base") ?? c;
        Vector3 lostP = Pos("MK_LostFound", "LostFound_Cabinet") ?? counterP;
        Vector3 storageDoorP = Pos("MK_StorageDoor", "Storage_BackDoor_Leaf") ?? Pos("MK_BackDoor", "DoorFrame_Back") ?? counterP;
        Vector3 F(Vector3 v) => new Vector3(v.x, floor, v.z);

        // تحويل إحداثيات Blender (X,Y) لـ Unity من 3 نقاط معروفة (ما بيهم اتجاه المحاور أو وين انحط الكافيه)
        System.Func<float, float, float, Vector3> B2U = null;
        if (mk.ContainsKey("MK_Door") && mk.ContainsKey("MK_Counter") && mk.ContainsKey("MK_StorageDoor"))
            B2U = Affine(new Vector2(7f, 0.4f), F(doorP), new Vector2(7f, 12.9f), F(counterP), new Vector2(0f, 14.75f), F(storageDoorP));

        Vector3 hall = Vector3.zero; int hn = 0;
        foreach (var kv in mk) if (System.Text.RegularExpressions.Regex.IsMatch(kv.Key, @"^MK_T\d+$")) { hall += kv.Value.position; hn++; }
        hall = hn > 0 ? F(hall / hn) : F(c);

        Transform Mk(string name, Vector3 pos, Color col, Vector3? lookAt = null)
        {
            var t = Marker(markers, name, F(pos), 0, col);
            var look = (lookAt ?? hall) - t.position; look.y = 0;
            if (look.sqrMagnitude > 0.01f) t.rotation = Quaternion.LookRotation(look);
            return t;
        }
        sim.door = Mk("Door", doorP, Color.green);
        sim.counter = Mk("Counter", counterP, new Color(1f, 0.5f, 0f));
        sim.lostFound = Mk("LostFound", lostP, new Color(0.6f, 0.35f, 0.15f));
        sim.kitchen = Mk("Kitchen", Pos("MK_Kitchen", "Storage_Pallet") ?? storageDoorP, Color.gray);
        sim.kitchenWork = B2U != null ? Mk("KitchenWork", B2U(8.2f, 14.8f, 0f), Color.gray, B2U(8.2f, 13.6f, 0f)) : null;   // مكان شغل طاقم المطبخ
        // نظام أمريكي: شباك طلبات (Pass) بجدار المطبخ X 9.5-10.85، الطباخ بيحط الأكل من جوّا المطبخ،
        // الباريستا جنب الكاشير بيحط المشروبات من برّا، وموظف الصالة بيدخل من البوابة ويستلم من ورا الكاونتر
        if (B2U != null)
        {
            sim.barista = Mk("BaristaSpot", Pos("MK_Barista") ?? B2U(8.95f, 12.75f, 0f), Color.gray, B2U(8.95f, 11.9f, 0f));
            sim.pass = Mk("PassCounter", Pos("MK_Pass") ?? B2U(10.17f, 13.5f, 0f), new Color(1f, 0.85f, 0.2f));
            sim.pass.position += Vector3.up * 1.05f;    // فوق رف الشباك (Mk بينزل العلامات للأرض)
            sim.passStaff = Mk("PassStaffSide", Pos("MK_PassKitchen") ?? B2U(10.17f, 14.15f, 0f), Color.gray, B2U(10.17f, 13.5f, 0f));   // جهة المطبخ
            sim.passBar = Mk("PassBaristaSide", Pos("MK_PassBar") ?? B2U(9.7f, 12.8f, 0f), Color.gray, B2U(9.9f, 13.5f, 0f));
            sim.passHall = Mk("PassHallSide", Pos("MK_PassHall") ?? B2U(10.3f, 12.85f, 0f), Color.white, B2U(10.3f, 13.5f, 0f));
            sim.kitchenDoorOut = Mk("KitchenDoorOut", B2U(11.75f, 12.95f, 0f), Color.gray);
            sim.kitchenDoorIn = Mk("KitchenDoorIn", B2U(11.75f, 14.75f, 0f), Color.gray);
        }
        // الباركينق: 4 مواقف عادية (2.5 م) + موقف ذوي الاحتياجات، ومسار فان المورد بممر DELIVERY (X -2.5..-0.2)
        sim.parkingBays.Clear();
        if (B2U != null)
        {
            float[] bx = { -14.95f, -12.45f, -9.95f, -7.45f, -4.95f };
            for (int i = 0; i < bx.Length; i++)
                sim.parkingBays.Add(Mk(i < 4 ? "ParkingBay_" + (i + 1) : "ParkingBay_Accessible", B2U(bx[i], -1.25f, 0f), Color.blue, B2U(bx[i], 0f, 0f)));
            sim.vanStart = Mk("VanStart", B2U(-1.35f, -12f, 0f), Color.white, B2U(-1.35f, 0f, 0f));
            sim.vanStop = Mk("VanStop", B2U(-1.35f, 10.6f, 0f), Color.white, B2U(-1.35f, 14f, 0f));
            sim.vanCourierOut = Mk("VanCourierOut", B2U(-0.3f, 13.75f, 0f), Color.gray);
            sim.storageDoorOut = Mk("StorageDoorOutside", B2U(-0.6f, 14.75f, 0f), Color.gray);
        }
        sim.backDoor = Mk("BackDoor", storageDoorP, Color.gray, sim.kitchen.position);
        Mk("StorageDoor", storageDoorP, Color.yellow, sim.kitchen.position);
        sim.aisleA = Mk("AisleA", Pos("MK_AisleA") ?? Vector3.Lerp(doorP, counterP, 0.1f), Color.white);
        sim.aisleB = Mk("AisleB", Pos("MK_AisleB") ?? Vector3.Lerp(doorP, counterP, 0.85f), Color.white);
        sim.counterGate = mk.ContainsKey("MK_CounterGate") ? Mk("CounterGate", mk["MK_CounterGate"].position, Color.white) : null;
        // الكاونتر يطالع لجوّا الصالة (باتجاه الباب على خط الممر)
        { var f = sim.aisleA.position - sim.counter.position; f.y = 0; f = Vector3.Project(f, (sim.aisleB.position - sim.aisleA.position).normalized); if (f.sqrMagnitude > 0.01f) sim.counter.rotation = Quaternion.LookRotation(f); }
        sim.lanes.Clear();
        foreach (var kv in mk.Where(k => k.Key.StartsWith("MK_Lane_")).OrderBy(k => k.Key))
            sim.lanes.Add(Mk(kv.Key.Substring(3), kv.Value.position, Color.white));

        // الطاولات (جوّا + التراس): من MK_T# أو من مجسمات Table_T#
        var tablesRoot = Child(markers, "Tables");
        sim.tables.Clear();
        var tableIds = mk.Keys.Where(k => System.Text.RegularExpressions.Regex.IsMatch(k, @"^MK_T\d+$")).Select(k => k.Substring(3))
            .Union(all.Select(t => System.Text.RegularExpressions.Regex.Match(t.name, @"^Table_(T\d+)(_\d+)?$")).Where(m => m.Success).Select(m => m.Groups[1].Value))
            .Distinct().OrderBy(id => int.Parse(id.Substring(1))).ToList();
        foreach (var id in tableIds)
        {
            var tp = Pos("MK_" + id, "Table_" + id); if (tp == null) continue;
            string shown = Renumber.TryGetValue(id, out var nid) ? nid : id;
            var t = new GameObject(shown).transform; t.SetParent(tablesRoot, false);
            t.position = F(tp.Value);
            var ct = t.gameObject.AddComponent<CafeTable>(); ct.id = shown;
            string key = "MK_" + id;
            var seatKeys = mk.Keys.Where(k => k.StartsWith(key + "_S")).OrderBy(k => int.Parse(k.Substring(key.Length + 2))).ToList();
            if (seatKeys.Count > 0) foreach (var sk in seatKeys) ct.seatPoints.Add(Point(t, sk.Substring(3), F(mk[sk].position)));
            else foreach (var ch in all.Where(x => x.name.StartsWith("Chair_" + id + "_") && x.GetComponent<Renderer>()).OrderBy(x => x.name))
                    ct.seatPoints.Add(Point(t, "S" + ch.name.Substring(("Chair_" + id + "_").Length), F(ch.GetComponent<Renderer>().bounds.center)));
            foreach (var wk in mk.Keys.Where(k => k.StartsWith(key + "_W")).OrderBy(k => k))
                ct.wheelchairPoints.Add(Point(t, wk.Substring(3), F(mk[wk].position)));
            ct.seats = Mathf.Max(2, ct.seatPoints.Count);
            ct.accessible = ct.wheelchairPoints.Count > 0;
            sim.tables.Add(ct);
        }
        sim.tables = sim.tables.OrderBy(x => int.Parse(x.id.Substring(1))).ToList();
        if (sim.tables.Count == 0)
            for (int i = 0; i < 6; i++)
            {
                var t = new GameObject("T" + (i + 1)).transform; t.SetParent(tablesRoot, false);
                t.position = c + new Vector3((i % 2 == 0 ? -1 : 1) * 2f, 0, (i / 2 - 1) * 2.5f);
                var ct = t.gameObject.AddComponent<CafeTable>(); ct.id = "T" + (i + 1); sim.tables.Add(ct);
            }

        // 4) الموديلات
        sim.customerPrefabs = paths.Where(p => Name(p).StartsWith("Customer_") && !Name(p).Contains("WHEELCHAIR") && !Name(p).Contains("CHILD")).Select(Load).ToList();
        sim.childPrefabs = paths.Where(p => Name(p).StartsWith("Customer_CHILD")).Select(Load).ToList();
        sim.wheelchairPrefabs = paths.Where(p => Name(p).Contains("WHEELCHAIR")).Select(Load).ToList();
        sim.staffPrefabs = paths.Where(p => Name(p).StartsWith("Staff_") && !Name(p).StartsWith("Staff_VIOL")).OrderBy(Name).Select(Load).ToList();
        sim.violatorPrefabs = paths.Where(p => Name(p).StartsWith("Staff_VIOL")).OrderBy(Name).Select(Load).ToList();
        sim.menuPrefabs = paths.Where(p => p.Replace('\\', '/').Contains("/Menu/")).Select(Load).ToList();
        var veh = paths.Where(p => p.Replace('\\', '/').Contains("/Vehicles/")).ToList();
        sim.carPrefabs = veh.Where(p => Name(p).StartsWith("Car_")).Select(Load).ToList();
        sim.vanPrefab = veh.Where(p => Name(p).StartsWith("Van_")).Select(Load).FirstOrDefault();

        // 5) الكاميرات السبعة
        var oldCams = root.transform.Find("Cameras");
        if (oldCams) Object.DestroyImmediate(oldCams.gameObject);
        var camRoot = Child(root.transform, "Cameras");
        camRoot.gameObject.AddComponent<CameraRig>();
        camRoot.gameObject.AddComponent<YoloDatasetCapture>();
        // كاميرات ملف الكافيه (Cam_* من Blender) إذا موجودة
        var envCams = env ? env.GetComponentsInChildren<Camera>(true).GroupBy(k => k.name).ToDictionary(g => g.Key, g => g.First()) : new Dictionary<string, Camera>();
        foreach (var mc in Object.FindObjectsByType<Camera>(FindObjectsInactive.Include, FindObjectsSortMode.None))
            if (!mc.transform.IsChildOf(camRoot)) mc.enabled = false;   // Main Camera القديمة + كاميرات الملف (منقلّد مكانها تحت)
        var oldMain = GameObject.Find("Main Camera"); if (oldMain && !oldMain.transform.IsChildOf(camRoot)) oldMain.SetActive(false);
        // احتياط: (موقع، نقطة النظر) بإحداثيات Blender — نفس كاميرات الملف
        var camDefs = new (string name, Vector3 pos, Vector3 look, float fov)[] {
            ("Cam_Hall_Front",     new Vector3(7f, 0.3f, 2.85f),     new Vector3(7f, 4.9f, 0f),     72.5f),
            ("Cam_Hall_Back",      new Vector3(7.6f, 11.3f, 2.85f),  new Vector3(7.3f, 6.9f, 0f),   72.5f),
            ("Cam_Hall_West",      new Vector3(0.25f, 6.2f, 2.85f),  new Vector3(3.9f, 6.2f, 0f),   72.5f),
            ("Cam_Hall_East",      new Vector3(13.75f, 6.2f, 2.85f), new Vector3(10.1f, 6.2f, 0f),  72.5f),
            ("Cam_Entrance",       new Vector3(8.6f, 3.0f, 2.8f),    new Vector3(7f, 0f, 0.9f),     52.7f),
            ("Cam_Cashier",        new Vector3(7f, 13.25f, 2.8f),    new Vector3(7f, 10.6f, 0f),    49.2f),
            ("Cam_Kitchen_West",   new Vector3(3.4f, 14.8f, 2.85f),  new Vector3(8.6f, 14.8f, 0f),  77.6f),
            ("Cam_Kitchen_East",   new Vector3(13.85f, 14.8f, 2.85f),new Vector3(8.6f, 14.8f, 0f),  77.6f),
            ("Cam_Storage",        new Vector3(3.1f, 14.8f, 2.85f),  new Vector3(0.4f, 14.8f, 0f),  82.9f),
            ("Cam_Outdoor",        new Vector3(7f, -5.5f, 2.15f),    new Vector3(7f, -1.8f, 1.0f),  82.9f),
            ("Cam_Outdoor_Corner", new Vector3(14.6f, -0.6f, 2.2f),  new Vector3(5f, -3.3f, 0.4f),  63.1f),
            ("Cam_Parking",        new Vector3(-1.6f, -5.6f, 5.0f),  new Vector3(-9.5f, -1.0f, 0f), 52.7f),
            ("Cam_StorageDoor",    new Vector3(-3.4f, 11.6f, 3.2f),  new Vector3(-0.4f, 14.6f, 0.9f), 68f),     // 13: باب المستودع الخارجي (المورد)
            ("Cam_Barista",        new Vector3(8.7f, 10.3f, 2.85f),  new Vector3(8.8f, 12.9f, 1.0f), 60f) };  // 14: محطة الباريستا
        int fromFile = 0;
        foreach (var d in camDefs)
        {
            var go = new GameObject(d.name); go.transform.SetParent(camRoot, false);
            var cam = go.AddComponent<Camera>(); cam.fieldOfView = d.fov; cam.nearClipPlane = 0.05f;
            if (d.name == "Cam_Hall_Front") { go.tag = "MainCamera"; go.AddComponent<AudioListener>(); }
            if (envCams.TryGetValue(d.name, out var src) && src.transform.forward.y < 0.2f)
            {
                go.transform.SetPositionAndRotation(src.transform.position, src.transform.rotation);
                if (src.fieldOfView > 20 && src.fieldOfView < 120) cam.fieldOfView = src.fieldOfView;
                fromFile++;
            }
            else if (B2U != null) { go.transform.position = B2U(d.pos.x, d.pos.y, d.pos.z); go.transform.LookAt(B2U(d.look.x, d.look.y, d.look.z)); }
            else { go.transform.position = hall + new Vector3(0, 8, -6); go.transform.LookAt(hall); }
        }
        // أضواء السقف من الملف: قيم مناسبة للـ Built-in RP
        int lights = 0;
        if (env) foreach (var l in env.GetComponentsInChildren<Light>(true))
            {
                if (l.type == LightType.Point) { l.range = 6.5f; l.intensity = 1.1f; l.shadows = LightShadows.None; l.renderMode = LightRenderMode.Auto; lights++; }
                else if (l.type == LightType.Spot) { l.range = 8f; l.intensity = 1.2f; lights++; }
            }
        Debug.Log($"[Cafe] cameras from cafe file: {fromFile}/{camDefs.Length}, ceiling lights: {lights}");

        // Unity 6 بيمنع http:// عادي: اسمح فيه عشان بث YOLO على 127.0.0.1
        var ih = typeof(PlayerSettings).GetProperty("insecureHttpOption");
        if (ih != null) try { ih.SetValue(null, System.Enum.Parse(ih.PropertyType, "AlwaysAllowed")); } catch { }

        // تقرير بالمواقع (Console)
        var sb = new System.Text.StringBuilder("[Cafe] Markers (Unity world):\n");
        foreach (Transform t in markers) if (t.name != "Tables") sb.AppendLine($"  {t.name}: {t.position:F2}");
        foreach (var t in sim.tables) sb.AppendLine($"  {t.id}: {t.transform.position:F2} seats {t.seatPoints.Count}{(t.accessible ? " wheelchair" : "")}");
        Debug.Log(sb.ToString());

        EditorUtility.SetDirty(sim);
        var scene = EditorSceneManager.GetActiveScene();
        EditorSceneManager.MarkSceneDirty(scene);
        if (string.IsNullOrEmpty(scene.path) || scene.name == "SampleScene")
            EditorSceneManager.SaveScene(scene, "Assets/Scenes/CafeSim.unity");
        else EditorSceneManager.SaveScene(scene);

        Selection.activeGameObject = markers.gameObject;
        if (SceneView.lastActiveSceneView) SceneView.lastActiveSceneView.FrameSelected();

        string report = $"Customers {sim.customerPrefabs.Count}, children {sim.childPrefabs.Count}, wheelchair {sim.wheelchairPrefabs.Count}, " +
                        $"staff {sim.staffPrefabs.Count} (+{sim.violatorPrefabs.Count} violators), menu items {sim.menuPrefabs.Count}, cars {sim.carPrefabs.Count} + van {(sim.vanPrefab ? 1 : 0)}, cafe {(env ? "OK" : "NOT FOUND")}";
        Debug.Log("[Cafe] Scene built. " + report);
        EditorUtility.DisplayDialog("Cafe", "Scene built ✔\n\n" + report +
            "\n\nTables: " + sim.tables.Count + (mk.Count > 0 ? " (read from the cafe file, " + mk.Count + " MK points)" : " (from mesh names)") +
            "\nCameras: " + camDefs.Length + (B2U == null ? " (approximate - MK_Door/MK_Counter/MK_StorageDoor missing)" : "") + "\n\nPress Play.", "OK");
    }

    static IEnumerable<string> ModelPaths() =>
        AssetDatabase.FindAssets("t:Model").Select(AssetDatabase.GUIDToAssetPath)
            .Where(p => p.EndsWith(".fbx", System.StringComparison.OrdinalIgnoreCase) &&
                        !p.Contains("Menu_Items") && p.StartsWith("Assets/"));

    // يحل التحويل الخطي (Blender XY -> Unity XZ) من 3 نقاط
    static System.Func<float, float, float, Vector3> Affine(Vector2 b1, Vector3 u1, Vector2 b2, Vector3 u2, Vector2 b3, Vector3 u3)
    {
        float det = b1.x * (b2.y - b3.y) - b1.y * (b2.x - b3.x) + (b2.x * b3.y - b3.x * b2.y);
        if (Mathf.Abs(det) < 1e-4f) return null;
        float[] Solve(float q1, float q2, float q3)
        {
            float a = (q1 * (b2.y - b3.y) - b1.y * (q2 - q3) + (q2 * b3.y - q3 * b2.y)) / det;
            float bb = (b1.x * (q2 - q3) - q1 * (b2.x - b3.x) + (b2.x * q3 - b3.x * q2)) / det;
            float cc = (b1.x * (b2.y * q3 - b3.y * q2) - b1.y * (b2.x * q3 - b3.x * q2) + q1 * (b2.x * b3.y - b3.x * b2.y)) / det;
            return new[] { a, bb, cc };
        }
        var X = Solve(u1.x, u2.x, u3.x); var Z = Solve(u1.z, u2.z, u3.z);
        float scale = Mathf.Sqrt(Mathf.Abs(X[0] * Z[1] - X[1] * Z[0]));
        float y0 = u1.y;
        return (x, y, h) => new Vector3(X[0] * x + X[1] * y + X[2], y0 + h * scale, Z[0] * x + Z[1] * y + Z[2]);
    }

    static T GetOrAdd<T>(GameObject g) where T : Component
    {
        var c = g.GetComponent<T>();
        return c != null ? c : g.AddComponent<T>();
    }

    static Transform Point(Transform parent, string name, Vector3 pos)
    {
        var t = new GameObject(name).transform; t.SetParent(parent, false); t.position = pos; return t;
    }

    static Transform Child(Transform parent, string name)
    {
        var t = parent.Find(name);
        if (!t) { t = new GameObject(name).transform; t.SetParent(parent, false); }
        return t;
    }

    static Transform Marker(Transform parent, string name, Vector3 pos, float yaw, Color col)
    {
        var t = parent.Find(name);
        if (!t)
        {
            t = new GameObject(name).transform; t.SetParent(parent, false);
            t.position = pos; t.rotation = Quaternion.Euler(0, yaw, 0);
            var m = t.gameObject.AddComponent<CafeMarker>(); m.color = col;
        }
        return t;
    }
}
#endif
