// YoloDatasetCapture.cs — زر "Generate YOLO Dataset": أثناء تشغيل المحاكاة بيلتقط صور من الـ 12 كاميرا
// ومعها ملفات YOLO (.txt) بمربعات محسوبة من المجسمات نفسها (ID pass: كل شخصية بلون رقمها، فالمربع = البكسلات الظاهرة فعلاً، مع الحجب).
// الناتج: Desktop/Cafe_YOLO_Dataset/images|labels/train|val + data.yaml
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using UnityEngine;

public class YoloDatasetCapture : MonoBehaviour
{
    public static readonly string[] Classes = {
        "customer_regular", "customer_child", "customer_elderly", "customer_wheelchair", "customer_blind",
        "staff_cashier", "staff_hall_1", "staff_hall_2", "staff_hall_3", "staff_kitchen_1", "staff_kitchen_2",
        "staff_violator", "hairnet", "gloves", "bare_hand" };
    const int HAIRNET = 12, GLOVES = 13, BARE = 14, VIOLATOR = 11;

    [Header("Output")]
    public string folder = "";                 // فاضي = Desktop/Cafe_YOLO_Dataset
    public int width = 960, height = 540;
    [Range(50, 100)] public int jpegQuality = 90;
    [Range(0f, 0.5f)] public float valSplit = 0.15f;

    [Header("Run")]
    public int targetImages = 3000;
    public float roundInterval = 1.2f;         // ثواني بين كل لفة على الكاميرات (عشان المشهد يتغير)
    [Range(0f, 1f)] public float keepEmpty = 0.08f;   // نسبة الصور الفاضية (بدون أشخاص) اللي بتنحفظ
    public int minBoxPixels = 120;             // أقل مساحة ظاهرة للشخص
    public bool randomizeScene = true;         // صباح/مساء، عادي/ذروة، مخالفات عشوائية
    public bool jitterCameras = true;          // اهتزاز بسيط ±3° للكاميرا (تنويع)

    public bool Running { get; private set; }
    public int saved, boxes, emptySkipped;
    public readonly int[] perClass = new int[15];
    public string status = "idle";

    CameraRig rig; Shader idShader;
    RenderTexture rgbRT, idRT; Texture2D rgbTex, idTex;
    readonly HashSet<Renderer> tagged = new HashSet<Renderer>();
    readonly Dictionary<SkinnedMeshRenderer, HandInfo> handCache = new Dictionary<SkinnedMeshRenderer, HandInfo>();
    MaterialPropertyBlock mpb;
    string root; int frameNo;

    class HandInfo { public Transform boneL, boneR; public Vector3 locL, locR; public bool ok; }
    class Agent { public int id; public Walker w; public int cls; public bool staff, gloved; public HandInfo hands; }

    void Awake() { rig = GetComponent<CameraRig>(); mpb = new MaterialPropertyBlock(); }

    public void Toggle() { if (Running) Running = false; else StartCoroutine(Run()); }

    string Root()
    {
        if (!string.IsNullOrEmpty(folder)) return folder;
        return Path.Combine(System.Environment.GetFolderPath(System.Environment.SpecialFolder.DesktopDirectory), "Cafe_YOLO_Dataset");
    }

    IEnumerator Run()
    {
        idShader = Shader.Find("Hidden/YoloId");
        if (!idShader) { status = "ERROR: Hidden/YoloId shader missing (YoloId.shader in Assets/Scripts)"; Debug.LogError("[YOLO] " + status); yield break; }
        if (!rig) rig = GetComponent<CameraRig>();
        if (!rig) rig = FindFirstObjectByType<CameraRig>();
        if (!rig || rig.cams.Count == 0) { status = "ERROR: no cameras"; yield break; }
        root = Root();
        foreach (var sub in new[] { "images/train", "images/val", "labels/train", "labels/val" }) Directory.CreateDirectory(Path.Combine(root, sub));
        WriteYaml();
        frameNo = Directory.GetFiles(Path.Combine(root, "images/train")).Length + Directory.GetFiles(Path.Combine(root, "images/val")).Length;

        rgbRT = new RenderTexture(width, height, 24, RenderTextureFormat.ARGB32) { antiAliasing = 1 };
        idRT = new RenderTexture(width, height, 24, RenderTextureFormat.ARGB32, RenderTextureReadWrite.Linear) { antiAliasing = 1, filterMode = FilterMode.Point };
        rgbTex = new Texture2D(width, height, TextureFormat.RGB24, false);
        idTex = new Texture2D(width, height, TextureFormat.RGBA32, false, true);

        var sim = CafeSim.I;
        if (sim && !sim.dayRunning) sim.SetCrowd(true);            // لازم يكون في ناس: نبدأ اليوم بذروة
        Running = true; int round = 0; int startSaved = saved;
        var wait = new WaitForEndOfFrame();
        while (Running && saved - startSaved < targetImages)
        {
            if (randomizeScene && round % 8 == 0) RandomizeScene(round);
            round++;
            for (int k = 0; k < rig.cams.Count && Running; k++)
            {
                if (CameraRig.IsPov(rig.cams[k])) continue;   // كاميرا الرحلة مش CCTV
                yield return wait;
                CaptureOne(rig.cams[k]);
                status = $"capturing… {saved - startSaved}/{targetImages}";
            }
            yield return new WaitForSecondsRealtime(roundInterval);
        }
        Running = false;
        ClearTags();
        Destroy(rgbRT); Destroy(idRT); Destroy(rgbTex); Destroy(idTex);
        status = $"done: {saved} images, {boxes} boxes → {root}";
        Debug.Log("[YOLO] " + status + "\n" + string.Join("  ", Classes.Select((c, i) => c + "=" + perClass[i])));
    }

    void RandomizeScene(int round)
    {
        var sim = CafeSim.I;
        if (rig && Random.value < 0.5f) rig.SetEvening(Random.value < 0.45f);
        if (sim)
        {
            if (Random.value < 0.4f) sim.SetCrowd(Random.value < 0.6f);
            bool anyViol = sim.StaffList.Any(s => s && s.uniform != "ok");
            if (!anyViol && Random.value < 0.45f)
            {
                string[] kinds = { "no_hairnet", "no_gloves_kitchen", "no_gloves", "no_uniform" };
                sim.Violate(kinds[Random.Range(0, kinds.Length)]);
            }
        }
    }

    // ------------------------------------------------------------------ one camera
    void CaptureOne(Camera c)
    {
        var agents = CollectAgents();
        Quaternion rot0 = c.transform.rotation; float fov0 = c.fieldOfView;
        if (jitterCameras) { c.transform.rotation = rot0 * Quaternion.Euler(Random.Range(-3f, 3f), Random.Range(-3f, 3f), Random.Range(-1.5f, 1.5f)); c.fieldOfView = fov0 * Random.Range(0.94f, 1.06f); }

        var oldTarget = c.targetTexture; bool was = c.enabled;
        // 1) الصورة العادية
        c.targetTexture = rgbRT; c.Render();
        RenderTexture.active = rgbRT; rgbTex.ReadPixels(new Rect(0, 0, width, height), 0, 0); rgbTex.Apply();
        // 2) ID pass
        var flags = c.clearFlags; var bg = c.backgroundColor; bool hdr = c.allowHDR, msaa = c.allowMSAA;
        c.clearFlags = CameraClearFlags.SolidColor; c.backgroundColor = Color.clear; c.allowHDR = false; c.allowMSAA = false;
        Shader.SetGlobalVector("_IdColor", Vector4.zero);
        c.targetTexture = idRT; c.RenderWithShader(idShader, "RenderType");
        RenderTexture.active = idRT; idTex.ReadPixels(new Rect(0, 0, width, height), 0, 0); idTex.Apply();
        RenderTexture.active = null;

        var lines = Labels(c, agents, idTex.GetPixels32());   // لازم والـ targetTexture = idRT (حجم البكسل صح)

        c.clearFlags = flags; c.backgroundColor = bg; c.allowHDR = hdr; c.allowMSAA = msaa;
        c.targetTexture = oldTarget; c.enabled = was;
        c.transform.rotation = rot0; c.fieldOfView = fov0;

        bool hasPerson = lines.Any(l => l.cls < HAIRNET);
        if (!hasPerson && Random.value > keepEmpty) { emptySkipped++; return; }
        string split = Random.value < valSplit ? "val" : "train";
        string name = $"u_{frameNo++:D6}_{c.name.Replace("Cam_", "")}";
        File.WriteAllBytes(Path.Combine(root, "images", split, name + ".jpg"), rgbTex.EncodeToJPG(jpegQuality));
        var sb = new StringBuilder();
        foreach (var l in lines)
        {
            sb.AppendLine(l.cls + " " + F(l.x) + " " + F(l.y) + " " + F(l.w) + " " + F(l.h));
            perClass[l.cls]++; boxes++;
        }
        File.WriteAllText(Path.Combine(root, "labels", split, name + ".txt"), sb.ToString());
        saved++;
    }

    static string F(float v) => v.ToString("0.000000", System.Globalization.CultureInfo.InvariantCulture);

    // ------------------------------------------------------------------ agents + ID colors
    List<Agent> CollectAgents()
    {
        ClearTags();
        var list = new List<Agent>();
        int id = 0;
        foreach (var w in Walker.All)
        {
            if (!w || !w.isActiveAndEnabled) continue;
            if (++id > 250) break;
            var a = new Agent { id = id, w = w };
            var st = w.GetComponent<StaffAgent>(); var cu = w.GetComponent<CustomerAgent>();
            if (st)
            {
                a.staff = true;
                a.cls = st.uniform != "ok" ? VIOLATOR : st.staffId switch { "C" => 5, "H1" => 6, "H2" => 7, "H3" => 8, "K1" => 9, "K2" => 10, _ => 6 };
            }
            else
                a.cls = (cu ? cu.category : "regular") switch { "child" => 1, "elderly" => 2, "wheelchair" => 3, "blind" => 4, _ => 0 };
            Transform carry = st ? st.hand : null;
            foreach (var r in w.GetComponentsInChildren<Renderer>())
            {
                if (carry && r.transform.IsChildOf(carry)) continue;     // الأغراض المحمولة مش جزء من الشخص
                var mats = r.sharedMaterials;
                for (int m = 0; m < mats.Length; m++)
                {
                    string mn = mats[m] ? mats[m].name : "";
                    int part = mn.StartsWith("U_Hairnet") ? 1 : mn.StartsWith("U_Glove") ? 2 : 0;
                    if (part == 2) a.gloved = true;
                    mpb.Clear(); mpb.SetVector("_IdColor", new Vector4(id / 255f, part / 255f, 1f, 1f));   // SetVector: بدون تحويل ألوان (Linear/Gamma)
                    r.SetPropertyBlock(mpb, m);
                }
                tagged.Add(r);
                if (a.hands == null && r is SkinnedMeshRenderer sm) a.hands = Hands(sm);
            }
            list.Add(a);
        }
        return list;
    }

    void ClearTags()
    {
        foreach (var r in tagged)
        {
            if (!r) continue;
            int n = r.sharedMaterials.Length;
            mpb.Clear();
            for (int m = 0; m < n; m++) r.SetPropertyBlock(mpb, m);
        }
        tagged.Clear();
    }

    // مكان كف اليد بالنسبة لعظمة الذراع: معدل الرؤوس الأبعد عن مفصل الكتف (من الموديل نفسه)
    HandInfo Hands(SkinnedMeshRenderer sm)
    {
        if (handCache.TryGetValue(sm, out var h)) return h;
        h = new HandInfo();
        try
        {
            var mesh = sm.sharedMesh; var bones = sm.bones;
            int iL = System.Array.FindIndex(bones, b => b && (b.name == "arm_L" || b.name == "arm.L"));
            int iR = System.Array.FindIndex(bones, b => b && (b.name == "arm_R" || b.name == "arm.R"));
            if (mesh && mesh.isReadable && iL >= 0 && iR >= 0)
            {
                var v = mesh.vertices; var bw = mesh.boneWeights; var bp = mesh.bindposes;
                h.boneL = bones[iL]; h.boneR = bones[iR];
                h.locL = Tip(v, bw, bp[iL], iL); h.locR = Tip(v, bw, bp[iR], iR);
                h.ok = h.locL != Vector3.zero && h.locR != Vector3.zero;
            }
        }
        catch (System.Exception e) { Debug.LogWarning("[YOLO] hands: " + e.Message); }
        handCache[sm] = h;
        return h;
    }

    static Vector3 Tip(Vector3[] v, BoneWeight[] bw, Matrix4x4 bind, int bone)
    {
        var pts = new List<Vector3>(); float max = 0;
        for (int i = 0; i < v.Length && i < bw.Length; i++)
            if (bw[i].boneIndex0 == bone && bw[i].weight0 > 0.5f) { var p = bind.MultiplyPoint3x4(v[i]); pts.Add(p); max = Mathf.Max(max, p.magnitude); }
        if (pts.Count == 0) return Vector3.zero;
        Vector3 sum = Vector3.zero; int n = 0;
        foreach (var p in pts) if (p.magnitude > max * 0.86f) { sum += p; n++; }
        return n > 0 ? sum / n : Vector3.zero;
    }

    // ------------------------------------------------------------------ boxes from the ID image
    struct Box { public int cls; public float x, y, w, h; }
    struct Ext { public int x0, y0, x1, y1, n; public void Add(int x, int y) { if (n == 0) { x0 = x1 = x; y0 = y1 = y; } else { if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y; } n++; } }

    List<Box> Labels(Camera c, List<Agent> agents, Color32[] px)
    {
        var res = new List<Box>();
        var body = new Ext[256]; var net = new Ext[256];
        for (int y = 0; y < height; y++)
        {
            int row = y * width;
            for (int x = 0; x < width; x++)
            {
                var p = px[row + x];
                if (p.b < 128 || p.r == 0) continue;
                body[p.r].Add(x, y);
                if (p.g == 1) net[p.r].Add(x, y);
            }
        }
        float focal = height * 0.5f / Mathf.Tan(c.fieldOfView * 0.5f * Mathf.Deg2Rad);
        foreach (var a in agents)
        {
            var e = body[a.id];
            if (e.n < minBoxPixels) continue;
            res.Add(ToBox(a.cls, e));
            if (net[a.id].n >= 25) res.Add(ToBox(HAIRNET, net[a.id]));
            if (a.staff && a.hands != null && a.hands.ok)
            {
                HandBox(c, a, px, a.hands.boneL.TransformPoint(a.hands.locL), focal, res);
                HandBox(c, a, px, a.hands.boneR.TransformPoint(a.hands.locR), focal, res);
            }
        }
        return res;
    }

    void HandBox(Camera c, Agent a, Color32[] px, Vector3 world, float focal, List<Box> res)
    {
        Vector3 sp = c.WorldToScreenPoint(world);
        if (sp.z <= 0.1f) return;
        int cx = Mathf.RoundToInt(sp.x), cy = Mathf.RoundToInt(sp.y);
        int r = Mathf.Max(3, Mathf.RoundToInt((a.gloved ? 0.11f : 0.075f) * focal / sp.z));
        if (cx < -r || cy < -r || cx > width + r || cy > height + r) return;
        Ext glove = default, skin = default; int inCircle = 0;
        for (int y = Mathf.Max(0, cy - r); y <= Mathf.Min(height - 1, cy + r); y++)
            for (int x = Mathf.Max(0, cx - r); x <= Mathf.Min(width - 1, cx + r); x++)
            {
                int dx = x - cx, dy = y - cy;
                if (dx * dx + dy * dy > r * r) continue;
                inCircle++;
                var p = px[y * width + x];
                if (p.b < 128 || p.r != a.id) continue;
                if (p.g == 2) glove.Add(x, y); else if (p.g == 0) skin.Add(x, y);
            }
        if (a.gloved) { if (glove.n >= 10) res.Add(ToBox(GLOVES, glove)); }
        else
        {
            // اليد مكشوفة: لازم مركز اليد نفسه ظاهر ومعظم الدائرة للشخص (مش محجوبة)
            int ci = Mathf.Clamp(cy, 0, height - 1) * width + Mathf.Clamp(cx, 0, width - 1);
            bool centre = cx >= 0 && cy >= 0 && cx < width && cy < height && px[ci].r == a.id && px[ci].b >= 128;
            if (centre && skin.n >= 12 && skin.n >= inCircle * 0.35f) res.Add(ToBox(BARE, skin));
        }
    }

    Box ToBox(int cls, Ext e)
    {
        float w = (e.x1 - e.x0 + 1f) / width, h = (e.y1 - e.y0 + 1f) / height;
        float x = (e.x0 + e.x1 + 1f) * 0.5f / width;
        float yTop = 1f - (e.y0 + e.y1 + 1f) * 0.5f / height;   // YOLO: y من فوق
        return new Box { cls = cls, x = x, y = yTop, w = w, h = h };
    }

    void WriteYaml()
    {
        var sb = new StringBuilder();
        sb.AppendLine("# Cafe YOLO dataset (generated in Unity by YoloDatasetCapture)");
        sb.AppendLine("path: " + root.Replace('\\', '/'));
        sb.AppendLine("train: images/train");
        sb.AppendLine("val: images/val");
        sb.AppendLine("nc: " + Classes.Length);
        sb.AppendLine("names:");
        for (int i = 0; i < Classes.Length; i++) sb.AppendLine($"  {i}: {Classes[i]}");
        File.WriteAllText(Path.Combine(root, "data.yaml"), sb.ToString());
        File.WriteAllText(Path.Combine(root, "classes.txt"), string.Join("\n", Classes) + "\n");
    }

    void OnDestroy() { Running = false; }
}
