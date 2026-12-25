// CameraRig.cs — 14 كاميرا (Cam_Hall_* ... Cam_Parking, Cam_StorageDoor, Cam_Barista) + أزرار التحكيم + بث لقطات JPEG لـ YOLO كل ثانية.
// الكاميرات بتنعمل وبتنحط مكانها من Cafe > 2) Build Scene. هون بس التشغيل.
using System.Collections;
using System.Collections.Generic;
using System.IO;
using UnityEngine;
using UnityEngine.Networking;

public class CameraRig : MonoBehaviour
{
    [Header("YOLO stream")]
    public bool streamToYolo = false;      // البث الحي صار عبر VisionStreamer (ws://...:8000/ws/vision)
    [Tooltip("عنوان سيرفر YOLO اللي بيستقبل الصور (POST multipart: image + camera + timestamp)")]
    public string yoloUrl = "http://127.0.0.1:8000/api/vision/frame";
    public float streamInterval = 1f;
    public bool streamAllCameras = true;        // false = بس الكاميرا الظاهرة
    public int streamWidth = 640, streamHeight = 360;
    [Range(30, 95)] public int jpegQuality = 75;

    [Header("حفظ صور (داتا تدريب)")]
    public int width = 1280, height = 720;
    public string saveFolder = "CV_Frames";

    public readonly List<Camera> cams = new List<Camera>();
    int active;
    Light sun; readonly List<Light> lamps = new List<Light>();
    string yoloStatus = "off"; int sent, failed, skipped; bool peak;
    readonly HashSet<string> busy = new HashSet<string>();   // كاميرا لسا طلبها السابق ما خلص = ما نبعث فوقه

    // أسماء العقد (unity_contract.md) لكل كاميرا، بتنبعت مع الصورة
    public static readonly Dictionary<string, string> Alias = new Dictionary<string, string> {
        { "Cam_Hall_Front", "table_cam" }, { "Cam_Hall_Back", "table_cam_2" }, { "Cam_Hall_West", "table_cam_3" }, { "Cam_Hall_East", "table_cam_4" },
        { "Cam_Entrance", "door_cam" }, { "Cam_Cashier", "counter_cam" }, { "Cam_Kitchen_West", "kitchen_cam" }, { "Cam_Kitchen_East", "kitchen_cam_2" },
        { "Cam_Storage", "back_door_cam" }, { "Cam_Outdoor", "terrace_cam" }, { "Cam_Outdoor_Corner", "terrace_cam_2" }, { "Cam_Parking", "parking_cam" },
        { "Cam_StorageDoor", "storage_door_cam" },     // 13: باب المستودع من برّا (وصول المورد)
        { "Cam_Barista", "barista_cam" },              // 14: محطة الباريستا جنب الكاشير
        { PovName, "journey_pov" } };                  // 15: عين زبون "جرّب بنفسك" (بتتحرك معه)

    public const string PovName = "Cam_JourneyPOV";
    public static bool IsPov(Camera c) => c && c.name == PovName;
    public Camera Pov { get; private set; }

    void Start()
    {
        foreach (Transform t in transform) { var c = t.GetComponent<Camera>(); if (c && !IsPov(c)) cams.Add(c); }
        // احتياط: إذا المشهد انحفظ قبل ما تنضاف كاميرات 13 و14، بناخذهم من ملف الكافيه (FBX) وقت التشغيل
        if (cams.Count > 0)
            foreach (var (nm, fov) in new[] { ("Cam_StorageDoor", 68f), ("Cam_Barista", 60f) })
            {
                if (cams.Exists(c => c.name == nm)) continue;
                Camera src = null;
                foreach (var c in FindObjectsByType<Camera>(FindObjectsInactive.Include, FindObjectsSortMode.None))
                    if (c.name == nm && !c.transform.IsChildOf(transform)) { src = c; break; }
                if (!src) { Debug.LogWarning($"[Cafe] {nm} مش موجودة بالمشهد ولا بملف الكافيه: اعمل Cafe > 2) Build Scene وبعدين Ctrl+S"); continue; }
                var go = new GameObject(nm); go.transform.SetParent(transform, false);
                go.transform.SetPositionAndRotation(src.transform.position, src.transform.rotation);
                var cam = go.AddComponent<Camera>(); cam.fieldOfView = src.fieldOfView > 20 && src.fieldOfView < 120 ? src.fieldOfView : fov;
                cams.Add(cam);
                Debug.Log($"[Cafe] {nm} added at runtime from the cafe FBX (run Cafe > 2) Build Scene + Ctrl+S to make it permanent)");
            }
        if (cams.Count > 0)
        {   // كاميرا الـ POV آخر وحدة بالقائمة: واقفة عند الباب لحد ما تبدأ رحلة
            var go = new GameObject(PovName); go.transform.SetParent(transform, false);
            Pov = go.AddComponent<Camera>(); Pov.fieldOfView = 70f; Pov.enabled = false;
            var sim = CafeSim.I;
            if (sim) { go.transform.position = sim.Door + Vector3.up * 1.6f; go.transform.LookAt((sim.counter ? sim.counter.position : Vector3.zero) + Vector3.up * 1.2f); }
            go.AddComponent<JourneyPovCam>();
            cams.Add(Pov);
        }
        if (cams.Count == 0)   // ما انبنى المشهد: كاميرا وحدة من فوق
        {
            var go = new GameObject("Cam_Hall"); go.transform.SetParent(transform, false);
            var c = go.AddComponent<Camera>(); go.transform.position = new Vector3(0, 15, -8); go.transform.LookAt(Vector3.zero); cams.Add(c);
        }
        foreach (var c in cams) { c.nearClipPlane = 0.05f; if (c.fieldOfView < 20) c.fieldOfView = 60; }
        foreach (var mc in Camera.allCameras) if (!cams.Contains(mc)) mc.enabled = false;

        foreach (var l in FindObjectsByType<Light>(FindObjectsSortMode.None))
            if (l.type == LightType.Directional) { sun = l; break; }
        if (!sun) { var g = new GameObject("Sun"); sun = g.AddComponent<Light>(); sun.type = LightType.Directional; }
        MakeLamps();
        if (!GetComponent<YoloDatasetCapture>()) gameObject.AddComponent<YoloDatasetCapture>();
        if (!GetComponent<VisionStreamer>()) gameObject.AddComponent<VisionStreamer>();
        var savedUrl = PlayerPrefs.GetString("yolo_url", yoloUrl);
        if (!savedUrl.Contains(":5000")) yoloUrl = savedUrl;               // المنفذ القديم 5000 بيتجاهله
        var savedIp = PlayerPrefs.GetString("server_ip", "");
        if (savedIp != "" && CafeServerClient.I && !WebSock.Browser) CafeServerClient.I.serverIp = savedIp;
        SetEvening(false);
        Show(0);
        StartCoroutine(StreamLoop());
    }

    // ---------- الكاميرات
    public int Active => Mathf.Clamp(active, 0, Mathf.Max(0, cams.Count - 1));

    public void Show(int i)
    {
        active = Mathf.Clamp(i, 0, cams.Count - 1);
        for (int k = 0; k < cams.Count; k++) cams[k].enabled = k == active;
        if (IsPov(cams[active]) && CafeSim.I) CafeSim.I.AttachPovToJourney();   // switch_camera journey_pov من الداشبورد: العين بتلحق زبون الرحلة
        var v = GetComponent<VisionStreamer>(); if (v) v.AnnounceCamera();
    }

    /// تبديل من الداشبورد: بالاسم (Cam_Kitchen_West أو Kitchen_West) أو بالـ alias (kitchen_cam) أو بالرقم (1..12)
    public bool SwitchTo(string camera, string alias = null, int index = 0)
    {
        int idx = -1;
        foreach (var key in new[] { camera, alias })
        {
            if (string.IsNullOrEmpty(key) || idx >= 0) continue;
            idx = cams.FindIndex(c => c.name == key || c.name == "Cam_" + key || string.Equals(c.name, key, System.StringComparison.OrdinalIgnoreCase));
            if (idx < 0) idx = cams.FindIndex(c => Alias.TryGetValue(c.name, out var a) && a == key);
        }
        if (idx < 0 && index >= 1 && index <= cams.Count) idx = index - 1;
        if (idx < 0) { Debug.LogWarning($"[Cafe] switch_camera: unknown camera '{camera ?? alias ?? index.ToString()}'"); return false; }
        Show(idx); return true;
    }

    // ---------- صباح / مساء
    void MakeLamps()
    {
        var sim = CafeSim.I; if (!sim || sim.tables.Count == 0) return;
        foreach (var t in sim.tables)
        {
            var go = new GameObject("Lamp_" + t.id); go.transform.SetParent(transform, false);
            go.transform.position = t.transform.position + Vector3.up * 2.6f;
            var l = go.AddComponent<Light>(); l.type = LightType.Point; l.range = 5f; l.intensity = 1.3f;
            l.color = new Color(1f, 0.78f, 0.5f); l.enabled = false; lamps.Add(l);
        }
        if (sim.counter)
        {
            var go = new GameObject("Lamp_Counter"); go.transform.SetParent(transform, false); go.transform.position = sim.counter.position + Vector3.up * 2.6f;
            var l = go.AddComponent<Light>(); l.type = LightType.Point; l.range = 6f; l.intensity = 1.5f; l.color = new Color(1f, 0.8f, 0.55f); l.enabled = false; lamps.Add(l);
        }
    }

    public void SetPeak(bool on) { peak = on; if (CafeSim.I) CafeSim.I.SetCrowd(on); }

    public void SetEvening(bool evening) => SetEvening(evening, true);

    public void SetEvening(bool evening, bool moveClock)
    {
        sun.intensity = evening ? 0.25f : 1.1f;
        sun.color = evening ? new Color(1f, 0.55f, 0.32f) : new Color(1f, 0.96f, 0.88f);
        sun.transform.rotation = Quaternion.Euler(evening ? 10f : 50f, evening ? 250f : -30f, 0);
        sun.shadows = LightShadows.Soft;
        RenderSettings.ambientMode = UnityEngine.Rendering.AmbientMode.Flat;
        RenderSettings.ambientLight = evening ? new Color(0.13f, 0.13f, 0.22f) : new Color(0.55f, 0.58f, 0.62f);
        foreach (var l in lamps) l.enabled = evening;
        foreach (var c in cams)
        {
            c.clearFlags = evening ? CameraClearFlags.SolidColor : CameraClearFlags.Skybox;
            c.backgroundColor = new Color(0.04f, 0.05f, 0.12f);
        }
        if (CafeSim.I) { if (moveClock) CafeSim.I.SetTimeOfDay(evening); else CafeSim.I.evening = evening; }
    }

    // ---------- بث YOLO
    IEnumerator StreamLoop()
    {
        var rt = new RenderTexture(streamWidth, streamHeight, 24);
        var tex = new Texture2D(streamWidth, streamHeight, TextureFormat.RGB24, false);
        var wait = new WaitForEndOfFrame();
        int frame = 0;
        while (true)
        {
            yield return new WaitForSecondsRealtime(streamInterval);
            if (!streamToYolo || string.IsNullOrEmpty(yoloUrl)) { yoloStatus = "off"; continue; }
            yield return wait;
            frame++;
            string stamp = System.DateTime.UtcNow.ToString("o");
            for (int k = 0; k < cams.Count; k++)
            {
                if (!streamAllCameras && k != active) continue;
                var c = cams[k];
                if (IsPov(c) && k != active) continue;
                if (busy.Contains(c.name)) { skipped++; continue; }
                var old = c.targetTexture; bool was = c.enabled;
                c.targetTexture = rt; c.Render(); c.targetTexture = old; c.enabled = was;
                RenderTexture.active = rt; tex.ReadPixels(new Rect(0, 0, streamWidth, streamHeight), 0, 0); tex.Apply(); RenderTexture.active = null;
                StartCoroutine(Post(c.name, tex.EncodeToJPG(jpegQuality), stamp, frame));
            }
        }
    }

    IEnumerator Post(string cam, byte[] jpg, string stamp, int frame)
    {
        busy.Add(cam);
        var form = new List<IMultipartFormSection> {
            new MultipartFormFileSection("image", jpg, cam + ".jpg", "image/jpeg"),
            new MultipartFormDataSection("camera", cam),
            new MultipartFormDataSection("camera_alias", Alias.TryGetValue(cam, out var a) ? a : cam),
            new MultipartFormDataSection("timestamp", stamp),
            new MultipartFormDataSection("frame", frame.ToString()) };
        using (var req = UnityWebRequest.Post(yoloUrl, form))
        {
            req.timeout = 3;
            yield return req.SendWebRequest();
            if (req.result == UnityWebRequest.Result.Success) { sent++; yoloStatus = "OK " + req.responseCode; }
            else { failed++; yoloStatus = req.error; }
        }
        busy.Remove(cam);
    }

    public void SaveFrames()
    {
        Directory.CreateDirectory(saveFolder);
        var rt = new RenderTexture(width, height, 24);
        var tex = new Texture2D(width, height, TextureFormat.RGB24, false);
        string stamp = System.DateTime.Now.ToString("HHmmss_fff");
        foreach (var c in cams)
        {
            var old = c.targetTexture; bool was = c.enabled;
            c.targetTexture = rt; c.Render();
            RenderTexture.active = rt; tex.ReadPixels(new Rect(0, 0, width, height), 0, 0); tex.Apply();
            File.WriteAllBytes(Path.Combine(saveFolder, $"{c.name}_{stamp}.jpg"), tex.EncodeToJPG(90));
            c.targetTexture = old; c.enabled = was;
        }
        RenderTexture.active = null; Destroy(rt); Destroy(tex);
        Debug.Log("[Cafe] saved frames to " + Path.GetFullPath(saveFolder));
    }

    // Local = سيرفر جهازك (127.0.0.1:8000) ، Online = سيرفر Render (wss) — نفس الداشبورد والكاميرات
    void SwitchServer(CafeServerClient net, string target)
    {
        net.serverIp = target; PlayerPrefs.SetString("server_ip", target);
        net.Reconnect(); var vs = GetComponent<VisionStreamer>(); if (vs) vs.Reconnect();
    }
    // ---------- الأزرار (يمين الشاشة)
    void OnGUI()
    {
        if (!CafeSim.ShowDevUi) return;                 // التحكم من الداشبورد (F2 بيظهر الأزرار للتجربة)
        var bg = GUI.backgroundColor;
        GUILayout.BeginArea(new Rect(Screen.width - 190, 10, 180, Screen.height - 20), GUI.skin.box);
        GUILayout.Label("Cameras");
        for (int i = 0; i < cams.Count; i++)
        {
            GUI.backgroundColor = i == active ? Color.cyan : bg;
            if (GUILayout.Button((i + 1) + "  " + cams[i].name.Replace("Cam_", ""))) Show(i);
        }
        GUI.backgroundColor = bg;
        GUILayout.Space(6);
        GUILayout.Label("Time of day");
        bool eve = CafeSim.I && CafeSim.I.evening;
        GUILayout.BeginHorizontal();
        GUI.backgroundColor = !eve ? new Color(1f, 0.85f, 0.2f) : bg; if (GUILayout.Button("Morning")) SetEvening(false);
        GUI.backgroundColor = eve ? new Color(0.35f, 0.4f, 1f) : bg; if (GUILayout.Button("Evening")) SetEvening(true);
        GUILayout.EndHorizontal();
        GUILayout.Label("Crowd");
        GUILayout.BeginHorizontal();
        GUI.backgroundColor = !peak ? Color.green : bg; if (GUILayout.Button("Normal")) { peak = false; if (CafeSim.I) CafeSim.I.SetCrowd(false); }
        GUI.backgroundColor = peak ? new Color(1f, 0.35f, 0.2f) : bg; if (GUILayout.Button("PEAK")) { peak = true; if (CafeSim.I) CafeSim.I.SetCrowd(true); }
        GUILayout.EndHorizontal();
        GUI.backgroundColor = bg;
        GUILayout.Space(6);
        var net = CafeServerClient.I;
        if (net)
        {
            GUILayout.Label("Server (port " + net.port + ")");
            string ip = GUILayout.TextField(net.serverIp);
            if (ip != net.serverIp) { net.serverIp = ip; PlayerPrefs.SetString("server_ip", ip); }
            GUILayout.BeginHorizontal();
            GUI.backgroundColor = !net.IsOnline ? Color.green : bg;
            if (GUILayout.Button("Local")) SwitchServer(net, "127.0.0.1");
            GUI.backgroundColor = net.IsOnline ? new Color(0.3f, 0.7f, 1f) : bg;
            if (GUILayout.Button("Online")) SwitchServer(net, net.onlineUrl);
            GUILayout.EndHorizontal();
            GUI.backgroundColor = bg;            if (GUILayout.Button("Reconnect")) { net.Reconnect(); var vs = GetComponent<VisionStreamer>(); if (vs) vs.Reconnect(); }
        }
        var vis = GetComponent<VisionStreamer>();
        if (vis)
        {
            vis.streaming = GUILayout.Toggle(vis.streaming, $" Live view /ws/vision ({vis.fps} fps)");
            GUILayout.Label((vis.Connected ? "● " : "○ ") + vis.status + $"\n{vis.realFps:0.0} fps  sent {vis.sent}");
        }
        streamToYolo = GUILayout.Toggle(streamToYolo, " YOLO HTTP (1/s)");
        string u = GUILayout.TextField(yoloUrl);
        if (u != yoloUrl) { yoloUrl = u; PlayerPrefs.SetString("yolo_url", u); }
        GUILayout.Label($"{yoloStatus}\nsent {sent}  failed {failed}  skipped {skipped}");
        if (GUILayout.Button("Save frames")) SaveFrames();
        var ds = GetComponent<YoloDatasetCapture>();
        if (ds)
        {
            GUILayout.Space(6);
            GUI.backgroundColor = ds.Running ? new Color(1f, 0.35f, 0.2f) : new Color(0.3f, 0.9f, 0.4f);
            if (GUILayout.Button(ds.Running ? "STOP dataset" : "Generate YOLO Dataset", GUILayout.Height(32))) ds.Toggle();
            GUI.backgroundColor = bg;
            GUILayout.Label($"{ds.status}\nimages {ds.saved}  boxes {ds.boxes}");
        }
        GUILayout.EndArea();
    }
}
