// CafeServerClient.cs — اتصال WebSocket مع سيرفر الوكيل: ws://IP:8000/ws/unity
using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.IO;
using System.Net.WebSockets;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using UnityEngine;

public class CafeServerClient : MonoBehaviour
{
    public static CafeServerClient I;

    [Header("عنوان السيرفر: 127.0.0.1 إذا على نفس الجهاز، أو رابط كامل مثل https://xxx.onrender.com")]
    public string serverIp = "127.0.0.1";
    public int port = 8000;
    [Tooltip("السيرفر الأونلاين (زر Online بقائمة يونيتي)")] public string onlineUrl = "https://smart-cafe-os-dt7f.onrender.com";
    public bool IsOnline => (serverIp ?? "").StartsWith("https://") || (serverIp ?? "").StartsWith("wss://");

    /// ws(s) URL for a server path. serverIp may be a plain IP/host (uses port) or a full http(s)/ws(s) URL (no port added).
    public string WsUrl(string path)
    {
        string s = (serverIp ?? "").Trim().TrimEnd('/');
        if (s.StartsWith("https://")) return "wss://" + s.Substring(8) + path;
        if (s.StartsWith("http://")) return "ws://" + s.Substring(7) + path;
        if (s.StartsWith("ws://") || s.StartsWith("wss://")) return s + path;
        return $"ws://{s}:{port}{path}";
    }

    // Built .exe: start with  -server https://xxx.onrender.com  (or set env CAFE_SERVER) to point at a hosted server
    void ApplyServerOverride()
    {
        var args = Environment.GetCommandLineArgs();
        for (int i = 0; i < args.Length - 1; i++)
            if (args[i] == "-server") { serverIp = args[i + 1]; return; }
        var env = Environment.GetEnvironmentVariable("CAFE_SERVER");
        if (!string.IsNullOrEmpty(env)) serverIp = env;
    }
    public bool logTraffic = true;

    public bool Connected => WebSock.Browser ? bws.Open : ws != null && ws.State == WebSocketState.Open;
    public string LastError { get; private set; } = "";
    public event Action<ServerMsg, string> OnMessage;
    public readonly List<string> log = new List<string>();

    ClientWebSocket ws;
    readonly WebSock bws = new WebSock();          // نسخة المتصفح (WebGL)
    CancellationTokenSource cts;
    readonly ConcurrentQueue<string> inbox = new ConcurrentQueue<string>();
    readonly ConcurrentQueue<string> outbox = new ConcurrentQueue<string>();

    public event Action OnConnected;            // كل ما يرجع الاتصال: CafeSim بيبعت حالة كل الطاولات
    volatile bool justConnected;
    string url;

    void Awake()
    {
        I = this;
        ApplyServerOverride();
        if (WebSock.Browser) serverIp = WebSock.BrowserServer(onlineUrl);   // بالمتصفح: أونلاين تلقائياً
        // مهم: لما تضغط عالداشبورد بالمتصفح، يونيتي بيضل شغّال (قبل كان بيوقف فبينقطع الاتصال "The operation was canceled" وبتضيع أحداث الطاولات)
        Application.runInBackground = true;
#if UNITY_WEBGL && !UNITY_EDITOR
        // بالمتصفح: لما يكون في targetFrameRate، يونيتي بيمشي على setTimeout بدل requestAnimationFrame.
        // requestAnimationFrame بيوقف كليًا لما النافذة تتصغّر أو التاب يروح للخلفية، فالكافيه كان بيوقف.
        // مع نافذة run_cafe_world.bat (كروم بدون تبطيء الخلفية) اللعبة بتضل شغّالة حتى لو مصغّرة.
        Application.targetFrameRate = 30;
#endif
    }

    void Start()
    {
        cts = new CancellationTokenSource();
        url = WsUrl("/ws/unity");
        InvokeRepeating(nameof(Ping), 10f, 10f);
        if (WebSock.Browser) { StartCoroutine(BrowserLoop()); return; }
        var tok = cts.Token;
        // الشبكة على thread لحاله: الردّ على ping السيرفر ما بيستنى فريمات يونيتي
        Task.Run(() => ReceiveLoop(tok));
        Task.Run(() => SendLoop(tok));
    }

    void OnDestroy()
    {
        try { cts?.Cancel(); ws?.Abort(); bws.Close(); } catch { }
    }

    async Task ReceiveLoop(CancellationToken ct)
    {
        while (!ct.IsCancellationRequested)
        {
            try
            {
                var sock = new ClientWebSocket();
                sock.Options.KeepAliveInterval = TimeSpan.FromSeconds(10);
                ws = sock;
                await sock.ConnectAsync(new Uri(url), ct);
                LastError = ""; justConnected = true;
                var buf = new byte[32 * 1024];
                var ms = new MemoryStream();
                while (ws.State == WebSocketState.Open && !ct.IsCancellationRequested)
                {
                    var r = await ws.ReceiveAsync(new ArraySegment<byte>(buf), ct);
                    if (r.MessageType == WebSocketMessageType.Close) break;
                    ms.Write(buf, 0, r.Count);
                    if (r.EndOfMessage)
                    {
                        inbox.Enqueue(Encoding.UTF8.GetString(ms.ToArray()));
                        ms.SetLength(0);
                    }
                }
            }
            catch (Exception e) { LastError = e.Message; }
            try { ws?.Dispose(); } catch { }
            ws = null;
            try { await Task.Delay(3000, ct); } catch { }
        }
    }

    // المتصفح: كل شي على الـ main thread (ما في threads بـ WebGL)
    System.Collections.IEnumerator BrowserLoop()
    {
        float retry = 0; bool was = false;
        while (true)
        {
            url = WsUrl("/ws/unity");
            if (WebSock.Busy || (bws.Dead && bws.CheckClosedBusy())) { yield return null; continue; }   // متصفح ثاني هو اللي شغّال
            if (bws.Dead || bws.Url != url)
            {
                if (was) { was = false; LastError = "closed"; }
                if (Time.unscaledTime >= retry) { bws.Connect(url); retry = Time.unscaledTime + 3f; }
            }
            else if (bws.Open)
            {
                if (!was) { was = true; LastError = ""; justConnected = true; }
                string s; int n = 0;
                while (n++ < 200 && (s = bws.Receive()) != null) { WebSock.CheckBusy(s); inbox.Enqueue(s); }
                n = 0;
                while (n++ < 50 && outbox.TryDequeue(out var msg)) bws.Send(msg);
            }
            yield return null;
        }
    }

    async Task SendLoop(CancellationToken ct)
    {
        while (!ct.IsCancellationRequested)
        {
            try
            {
                if (Connected && outbox.TryDequeue(out var msg))
                {
                    var bytes = Encoding.UTF8.GetBytes(msg);
                    await ws.SendAsync(new ArraySegment<byte>(bytes), WebSocketMessageType.Text, true, ct);
                    continue;
                }
            }
            catch (Exception e) { LastError = e.Message; }
            try { await Task.Delay(20, ct); } catch { }
        }
    }

    void Update()
    {
        url = WsUrl("/ws/unity");
        if (justConnected) { justConnected = false; Log("● connected"); OnConnected?.Invoke(); }
        while (inbox.TryDequeue(out var raw))
        {
            ServerMsg msg = null;
            try { msg = JsonUtility.FromJson<ServerMsg>(raw); }
            catch (Exception e)
            {   // مثلاً journey فيها "persona":"couple" (نص مش كائن): بنبعت النوع بس، والمعالج بيقرأ raw بنفسه
                try { var tp = JsonUtility.FromJson<TypeOnly>(raw); if (tp != null && !string.IsNullOrEmpty(tp.type)) msg = new ServerMsg { type = tp.type }; } catch { }
                if (msg == null) Debug.LogWarning("Bad JSON: " + e.Message + "\n" + raw);
            }
            if (msg == null) continue;
            if (msg.type != "pong") Log("⬇ " + Short(raw));
            OnMessage?.Invoke(msg, raw);
        }
    }

    // متصفح ثاني شغّال المحاكاة: رسالة بنص الشاشة + زر يفتح الكاميرات بالداشبورد
    void OnGUI()
    {
        if (!WebSock.Busy) return;
        bool small = Screen.width < 520 || Screen.height < 320;   // الإطار الصغير بالداشبورد
        if (small)
        {
            // إطار صغير جوّا الداشبورد: رسالة قصيرة تغطي الإطار + زر إعادة المحاولة (الكاميرات أصلاً بنفس الصفحة)
            var full = new Rect(0, 0, Screen.width, Screen.height);
            GUI.Box(full, ""); GUI.Box(full, ""); GUI.Box(full, "");
            int fs = Mathf.Clamp(Screen.width / 22, 10, 16);
            var s2 = new GUIStyle(GUI.skin.label) { fontSize = fs, wordWrap = true, alignment = TextAnchor.MiddleCenter };
            float bh = Mathf.Clamp(Screen.height * 0.18f, 22, 36);
            GUI.Label(new Rect(8, 4, Screen.width - 16, Screen.height - bh - 14), "3D cafe is running in another window.\nWatch it in the Cameras tab.", s2);
            var bs = new GUIStyle(GUI.skin.button) { fontSize = fs };
            if (GUI.Button(new Rect(Screen.width / 2f - 60, Screen.height - bh - 6, 120, bh), "Try again", bs))
            { WebSock.BusyText = null; Reconnect(); var vs0 = FindAnyObjectByType<VisionStreamer>(); if (vs0) vs0.Reconnect(); }
            return;
        }
        float w = Mathf.Min(560, Screen.width - 40), h = 190;
        var r = new Rect((Screen.width - w) / 2, (Screen.height - h) / 2, w, h);
        GUI.Box(r, ""); GUI.Box(r, "");
        var st = new GUIStyle(GUI.skin.label) { fontSize = 18, wordWrap = true, alignment = TextAnchor.MiddleCenter };
        GUI.Label(new Rect(r.x + 20, r.y + 15, w - 40, 90), WebSock.BusyText, st);
        string origin = (serverIp ?? "").TrimEnd('/');
        if (origin.StartsWith("wss://")) origin = "https://" + origin.Substring(6);
        if (GUI.Button(new Rect(r.x + 20, r.y + 115, w / 2 - 30, 50), "Watch live cameras"))
            Application.OpenURL(WebSock.BusyUrl.StartsWith("http") ? WebSock.BusyUrl : origin + WebSock.BusyUrl);
        if (GUI.Button(new Rect(r.x + w / 2 + 10, r.y + 115, w / 2 - 30, 50), "Try again"))
        { WebSock.BusyText = null; Reconnect(); var vs = FindAnyObjectByType<VisionStreamer>(); if (vs) vs.Reconnect(); }
    }

    public void Reconnect() { try { ws?.Abort(); bws.Close(); } catch { } }   // بيرجع يتصل على serverIp الجديد

    public void Send(string json)
    {
        bool ping = json.Contains("\"ping\"");
        if (!ping) Log((Connected ? "⬆ " : "⬆(queued) ") + Short(json));
        // وقت الانقطاع الأحداث بتنحفظ وبتنبعت أول ما يرجع الاتصال (ما بتضيع)
        if (Connected || (!ping && outbox.Count < 400)) outbox.Enqueue(json);
    }

    void Ping() { if (Connected) Send("{\"type\":\"ping\"}"); }

    public void Ack(string cmdId, string status = "started") =>
        Send(new J().S("type", "ack").S("command_id", cmdId).S("status", status).ToString());

    public void Done(string cmdId) => Send(new J().S("type", "done").S("command_id", cmdId).ToString());

    /// table = null for door / delivery events. payload = J object or null.
    public void Event(string evt, string table, string cmdId, J payload)
    {
        var j = new J().S("type", "event").S("event", evt).S("table", string.IsNullOrEmpty(table) ? null : table)
                       .S("command_id", string.IsNullOrEmpty(cmdId) ? null : cmdId)
                       .Raw("payload", payload == null ? "{}" : payload.ToString());
        Send(j.ToString());
    }

    void Log(string s)
    {
        if (logTraffic) Debug.Log("[Cafe] " + s);
        log.Add(DateTime.Now.ToString("HH:mm:ss ") + s);
        if (log.Count > 12) log.RemoveAt(0);
    }

    static string Short(string s) => s.Length > 140 ? s.Substring(0, 140) + "…" : s;

    [Serializable] class TypeOnly { public string type; }
}
