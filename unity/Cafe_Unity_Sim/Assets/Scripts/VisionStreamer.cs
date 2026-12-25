// VisionStreamer.cs — بث حي للكاميرا النشطة للداشبورد: ws://<server>:8000/ws/vision
// 12 إطار/ثانية، 640×480 JPEG. كل إطار = رسالة Binary فيها الـ JPEG خام (أو JSON base64 إذا sendAsJson).
// الداشبورد بيقدر يبعت أوامر تبديل الكاميرا: {"type":"switch_camera","camera":"Cam_Kitchen_West"} أو "alias":"kitchen_cam" أو "index":3
// التفاصيل الكاملة بـ unity_sim/vision_contract.md
using System;
using System.Collections;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.IO;
using System.Net.WebSockets;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using UnityEngine;

public class VisionStreamer : MonoBehaviour
{
    public bool streaming = true;
    public string path = "/ws/vision";
    [Range(1, 30)] public int fps = 12;
    public int width = 640, height = 480;
    [Range(30, 95)] public int jpegQuality = 70;
    public bool sendAsJson = false;            // false = Binary JPEG (أخف)، true = JSON فيه jpeg_b64
    [Header("تحليل كل الكاميرات (YOLO للطاولات)")]
    public bool analyzeAllCameras = true;      // كل الكاميرات بالدور، مش بس الظاهرة
    [Range(0.5f, 12f)] public float analysisFps = 4f;   // مجموع الإطارات/ثانية لكل الكاميرات (12 كاميرا = كل وحدة ~كل 3 ثواني)
    public float tableFootprintMargin = 0.5f;   // متر حول الكراسي = منطقة الطاولة بالصورة

    public bool Connected => WebSock.Browser ? bws.Open : ws != null && ws.State == WebSocketState.Open;
    public string status = "connecting…";
    public int sent, dropped;
    public float realFps;

    CameraRig rig;
    ClientWebSocket ws;
    CancellationTokenSource cts;
    readonly ConcurrentQueue<string> inbox = new ConcurrentQueue<string>();
    readonly ConcurrentQueue<string> textOut = new ConcurrentQueue<string>();
    byte[] pendingFrame; bool pendingIsText; readonly object frameLock = new object();
    byte[] pendingAnalysis; int analysisIdx; public int analysisSent;
    RenderTexture rt; Texture2D tex;
    int seq; float fpsT; int fpsN; bool announce;

    volatile string url = "ws://127.0.0.1:8000/ws/vision";
    string Url
    {
        get
        {
            var c = CafeServerClient.I;
            return c ? c.WsUrl(path) : $"ws://127.0.0.1:8000{path}";
        }
    }

    void Start()
    {
        rig = GetComponent<CameraRig>();
        rt = new RenderTexture(width, height, 24);
        tex = new Texture2D(width, height, TextureFormat.RGB24, false);
        cts = new CancellationTokenSource();
        url = Url;
        if (WebSock.Browser)
        {   // المتصفح: أخف (التحليل والبث على نفس الـ thread)
            fps = Mathf.Min(fps, 6); analysisFps = Mathf.Min(analysisFps, 1f);
            StartCoroutine(BrowserLoop()); StartCoroutine(CaptureLoop()); return;
        }
        var tok = cts.Token;
        Task.Run(() => ConnectLoop(tok));     // الشبكة على thread لحاله (ما بتوقف لما يونيتي مش بالواجهة)
        Task.Run(() => SendLoop(tok));
        StartCoroutine(CaptureLoop());
    }

    void OnDestroy()
    {
        try { cts?.Cancel(); ws?.Abort(); bws.Close(); } catch { }
        if (rt) Destroy(rt); if (tex) Destroy(tex);
    }

    public void Reconnect() { try { ws?.Abort(); bws.Close(); } catch { } }
    readonly WebSock bws = new WebSock();          // نسخة المتصفح (WebGL)

    System.Collections.IEnumerator BrowserLoop()
    {
        float retry = 0; bool was = false;
        while (true)
        {
            url = Url;
            if (WebSock.Busy || (bws.Dead && bws.CheckClosedBusy())) { yield return null; continue; }   // متصفح ثاني هو اللي شغّال
            if (bws.Dead || bws.Url != url)
            {
                if (was) { was = false; status = "closed"; }
                if (Time.unscaledTime >= retry) { bws.Connect(url); retry = Time.unscaledTime + 3f; status = "connecting…"; }
            }
            else if (bws.Open)
            {
                if (!was) { was = true; status = "connected"; announce = true; }
                string s; int n = 0;
                while (n++ < 50 && (s = bws.Receive()) != null) { WebSock.CheckBusy(s); inbox.Enqueue(s); }
                while (textOut.TryDequeue(out var tx)) bws.Send(tx);
                if (bws.Buffered < 512 * 1024)               // الإنترنت بطيء: ما بنكدّس إطارات
                {
                    byte[] f, a; bool isText;
                    lock (frameLock) { f = pendingFrame; isText = pendingIsText; pendingFrame = null; a = pendingAnalysis; pendingAnalysis = null; }
                    if (f != null) { if (isText) bws.Send(Encoding.UTF8.GetString(f)); else bws.Send(f); sent++; }
                    if (a != null) { bws.Send(a); analysisSent++; }
                }
            }
            yield return null;
        }
    }

    // ------------------------------------------------------------ network (background threads)
    async Task ConnectLoop(CancellationToken ct)
    {
        while (!ct.IsCancellationRequested)
        {
            try
            {
                var sock = new ClientWebSocket();
                sock.Options.KeepAliveInterval = TimeSpan.FromSeconds(10);
                ws = sock;
                await sock.ConnectAsync(new Uri(url), ct);
                status = "connected"; announce = true;
                var buf = new byte[16 * 1024]; var ms = new MemoryStream();
                while (ws.State == WebSocketState.Open && !ct.IsCancellationRequested)
                {
                    var r = await ws.ReceiveAsync(new ArraySegment<byte>(buf), ct);
                    if (r.MessageType == WebSocketMessageType.Close) break;
                    ms.Write(buf, 0, r.Count);
                    if (r.EndOfMessage)
                    {
                        if (r.MessageType == WebSocketMessageType.Text) inbox.Enqueue(Encoding.UTF8.GetString(ms.ToArray()));
                        ms.SetLength(0);
                    }
                }
                status = "closed";
            }
            catch (Exception e) { status = e.Message; }
            try { ws?.Dispose(); } catch { }
            ws = null;
            try { await Task.Delay(3000, ct); } catch { }
        }
    }

    async Task SendLoop(CancellationToken ct)
    {
        while (!ct.IsCancellationRequested)
        {
            try
            {
                if (Connected)
                {
                    if (textOut.TryDequeue(out var t))
                    {
                        await ws.SendAsync(new ArraySegment<byte>(Encoding.UTF8.GetBytes(t)), WebSocketMessageType.Text, true, ct);
                        continue;
                    }
                    byte[] f; bool isText;
                    lock (frameLock) { f = pendingFrame; isText = pendingIsText; pendingFrame = null; }
                    if (f != null)
                    {
                        await ws.SendAsync(new ArraySegment<byte>(f), isText ? WebSocketMessageType.Text : WebSocketMessageType.Binary, true, ct);
                        sent++;
                        continue;
                    }
                    byte[] a;
                    lock (frameLock) { a = pendingAnalysis; pendingAnalysis = null; }
                    if (a != null)
                    {
                        await ws.SendAsync(new ArraySegment<byte>(a), WebSocketMessageType.Binary, true, ct);
                        analysisSent++;
                        continue;
                    }
                }
            }
            catch (Exception e) { status = e.Message; }
            try { await Task.Delay(5, ct); } catch { }
        }
    }

    // ------------------------------------------------------------ capture (main thread)
    IEnumerator CaptureLoop()
    {
        var eof = new WaitForEndOfFrame();
        float next = 0, nextA = 0, roisAgain = -1;
        while (true)
        {
            yield return eof;
            url = Url;
            HandleInbox();
            if (announce) { announce = false; SendText(Hello()); roisAgain = Time.unscaledTime + 5f; }
            if (roisAgain > 0 && Time.unscaledTime >= roisAgain && rig)   // مرة ثانية بعد ما المشهد يجهز كله
            { roisAgain = -1; SendText(new J().S("type", "table_rois").Raw("table_rois", TableRois()).ToString()); }
            if (!streaming || !Connected || !rig || rig.cams.Count == 0) continue;
            if (analyzeAllCameras && Time.unscaledTime >= nextA)
            {
                nextA = Time.unscaledTime + 1f / Mathf.Max(0.5f, analysisFps);
                CaptureAnalysis();
            }
            if (Time.unscaledTime < next) continue;
            next = Time.unscaledTime + 1f / Mathf.Max(1, fps);

            var c = rig.cams[rig.Active];
            byte[] jpg = Grab(c);
            byte[] payload; bool isText = sendAsJson;
            if (sendAsJson)
                payload = Encoding.UTF8.GetBytes(new J().S("type", "frame").S("camera", c.name).S("alias", Alias(c.name)).B("cctv", !CameraRig.IsPov(c)).N("seq", ++seq)
                    .S("ts", DateTime.Now.ToString("yyyy-MM-ddTHH:mm:ss.fff")).N("width", width).N("height", height)
                    .S("jpeg_b64", Convert.ToBase64String(jpg)).ToString());
            else { payload = jpg; seq++; }
            lock (frameLock) { if (pendingFrame != null) dropped++; pendingFrame = payload; pendingIsText = isText; }   // بس آخر إطار (ما في تراكم)

            fpsN++;
            if (Time.unscaledTime - fpsT >= 1f) { realFps = fpsN / (Time.unscaledTime - fpsT); fpsN = 0; fpsT = Time.unscaledTime; }
        }
    }

    // إطار تحليل لكاميرا وحدة (بالدور): "CAMF" + طول الاسم + اسم الكاميرا + JPEG. الخادم بيشغّل عليه YOLO لحالة الطاولات
    void CaptureAnalysis()
    {
        var c = rig.cams[analysisIdx % rig.cams.Count];
        analysisIdx = (analysisIdx + 1) % rig.cams.Count;
        if (!c || CameraRig.IsPov(c)) return;     // عين زبون الرحلة مش كاميرا مراقبة: ما بتنحسب بـ YOLO الطاولات
        byte[] jpg = Grab(c);
        var name = Encoding.UTF8.GetBytes(c.name);
        int n = Mathf.Min(name.Length, 255);
        var buf = new byte[5 + n + jpg.Length];
        buf[0] = (byte)'C'; buf[1] = (byte)'A'; buf[2] = (byte)'M'; buf[3] = (byte)'F'; buf[4] = (byte)n;
        Buffer.BlockCopy(name, 0, buf, 5, n);
        Buffer.BlockCopy(jpg, 0, buf, 5 + n, jpg.Length);
        lock (frameLock) pendingAnalysis = buf;
    }

    byte[] Grab(Camera c)
    {
        var old = c.targetTexture; bool was = c.enabled;
        c.targetTexture = rt; c.Render(); c.targetTexture = old; c.enabled = was;
        RenderTexture.active = rt; tex.ReadPixels(new Rect(0, 0, width, height), 0, 0); tex.Apply(); RenderTexture.active = null;
        return tex.EncodeToJPG(jpegQuality);
    }

    // مكان كل طاولة بصورة كل كاميرا (4 نقاط على الأرض حول الطاولة والكراسي، 0..1، y من فوق) - الخادم بيعرف مين قاعد على أي طاولة
    string TableRois()
    {
        var sim = CafeSim.I;
        var tables = sim ? sim.tables : null;
        if (tables == null || tables.Count == 0) tables = new System.Collections.Generic.List<CafeTable>(FindObjectsByType<CafeTable>(FindObjectsSortMode.None));
        var sb = new StringBuilder("[");
        bool firstCam = true;
        foreach (var c in rig.cams)
        {
            if (!c || CameraRig.IsPov(c)) continue;
            c.aspect = width / (float)height;        // نفس نسبة الصورة المبعوثة
            var tb = new StringBuilder("{");
            bool firstT = true;
            foreach (var t in tables)
            {
                if (!t) continue;
                Vector3 ctr = t.transform.position, mn = ctr, mx = ctr;
                for (int i = 0; i < Mathf.Max(1, t.SeatCount); i++) { var p = t.SeatPos(i); mn = Vector3.Min(mn, p); mx = Vector3.Max(mx, p); }
                float m = tableFootprintMargin, y = sim ? sim.floorY : ctr.y;
                var corners = new[] { new Vector3(mn.x - m, y, mn.z - m), new Vector3(mx.x + m, y, mn.z - m),
                                      new Vector3(mx.x + m, y, mx.z + m), new Vector3(mn.x - m, y, mx.z + m) };
                var pts = new StringBuilder("[");
                bool ok = true;
                for (int i = 0; i < 4; i++)
                {
                    var v = c.WorldToViewportPoint(corners[i]);
                    if (v.z <= 0.05f) { ok = false; break; }
                    if (i > 0) pts.Append(',');
                    pts.Append('[').Append(Fmt(v.x)).Append(',').Append(Fmt(1f - v.y)).Append(']');
                }
                if (!ok || Occluded(c, t) || !CamCanSee(c.name, t.id)) continue;
                var vc = c.WorldToViewportPoint(t.TopCenter);
                if (vc.z <= 0.1f || vc.x < 0.02f || vc.x > 0.98f || vc.y < 0.02f || vc.y > 0.98f) continue;   // نص الطاولة لازم يكون جوّا الصورة
                pts.Append(']');
                if (!firstT) tb.Append(','); firstT = false;
                tb.Append(J.Esc(t.id)).Append(':').Append(pts);
            }
            tb.Append('}');
            c.ResetAspect();
            if (firstT) continue;                     // الكاميرا ما بتشوف ولا طاولة
            if (!firstCam) sb.Append(','); firstCam = false;
            sb.Append(new J().S("camera", c.name).S("alias", Alias(c.name)).Raw("tables", tb.ToString()).ToString());
        }
        return sb.Append(']').ToString();
    }

    // المشهد ما فيه Colliders للحيطان، فبنحدد بالمنطقة: كاميرات المطبخ/المستودع/الكاشير/الباريستا/الباركينق ما بتشوف طاولات
    // (الحيط بينها وبين الصالة)، وكاميرات برّا بتشوف التراس بس (T10-T13). كاميرات الصالة: كل طاولة جوّا الكادر.
    static readonly HashSet<string> Terrace = new HashSet<string> { "T10", "T11", "T12", "T13" };
    static bool CamCanSee(string cam, string table)
    {
        if (cam.StartsWith("Cam_Hall")) return true;
        if (cam == "Cam_Outdoor" || cam == "Cam_Outdoor_Corner") return Terrace.Contains(table);
        return false;
    }

    static string Fmt(float f) => Mathf.Clamp(f, -2f, 3f).ToString("0.####", System.Globalization.CultureInfo.InvariantCulture);

    // حيطان بين الكاميرا والطاولة؟ (بس إذا في Colliders بالمشهد)
    static bool Occluded(Camera c, CafeTable t)
    {
        var target = t.TopCenter + Vector3.up * 0.3f;
        if (Physics.Linecast(c.transform.position, target, out var hit))
            return !hit.transform.IsChildOf(t.transform) && Vector3.Distance(hit.point, target) > 1.2f;
        return false;
    }

    static string Alias(string cam) => CameraRig.Alias.TryGetValue(cam, out var a) ? a : cam;

    void SendText(string json) { if (Connected) textOut.Enqueue(json); }

    string Hello()
    {
        var sb = new StringBuilder("[");
        for (int i = 0; i < rig.cams.Count; i++)
        {
            if (i > 0) sb.Append(',');
            sb.Append(new J().N("index", i + 1).S("camera", rig.cams[i].name).S("alias", Alias(rig.cams[i].name)).B("cctv", !CameraRig.IsPov(rig.cams[i])).ToString());   // POV = عين الزبون: بدون YOLO
        }
        sb.Append(']');
        return new J().S("type", "hello").S("role", "unity").Raw("cameras", sb.ToString()).S("active", rig.cams[rig.Active].name)
            .S("active_alias", Alias(rig.cams[rig.Active].name)).B("active_cctv", !CameraRig.IsPov(rig.cams[rig.Active])).N("fps", fps).N("width", width).N("height", height)
            .S("format", sendAsJson ? "json_base64" : "binary_jpeg").B("analysis", analyzeAllCameras)
            .Raw("table_rois", TableRois()).ToString();
    }

    /// يناديها CameraRig لما تتغير الكاميرا (من الشاشة أو من الداشبورد)
    public void AnnounceCamera()
    {
        if (!rig || rig.cams.Count == 0) return;
        var c = rig.cams[rig.Active];
        SendText(new J().S("type", "camera_changed").S("camera", c.name).S("alias", Alias(c.name)).B("cctv", !CameraRig.IsPov(c)).N("index", rig.Active + 1).ToString());
    }

    void HandleInbox()
    {
        while (inbox.TryDequeue(out var raw))
        {
            VisionCmd m = null;
            try { m = JsonUtility.FromJson<VisionCmd>(raw); } catch { }
            if (m == null) continue;
            switch (m.type)
            {
                case "switch_camera": case "set_camera": case "camera":
                    if (rig) rig.SwitchTo(m.camera, m.alias, m.index);
                    break;
                case "set_fps": if (m.fps > 0) fps = Mathf.Clamp(m.fps, 1, 30); break;
                case "start": streaming = true; break;
                case "stop": streaming = false; break;
                case "list_cameras": case "hello": SendText(Hello()); break;
            }
        }
    }

    [Serializable] class VisionCmd { public string type, camera, alias; public int index, fps; }
}
