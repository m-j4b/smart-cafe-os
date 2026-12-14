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

    public bool Connected => ws != null && ws.State == WebSocketState.Open;
    public string LastError { get; private set; } = "";
    public event Action<ServerMsg, string> OnMessage;
    public readonly List<string> log = new List<string>();

    ClientWebSocket ws;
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
        // مهم: لما تضغط عالداشبورد بالمتصفح، يونيتي بيضل شغّال (قبل كان بيوقف فبينقطع الاتصال "The operation was canceled" وبتضيع أحداث الطاولات)
        Application.runInBackground = true;
    }

    void Start()
    {
        cts = new CancellationTokenSource();
        url = WsUrl("/ws/unity");
        var tok = cts.Token;
        // الشبكة على thread لحاله: الردّ على ping السيرفر ما بيستنى فريمات يونيتي
        Task.Run(() => ReceiveLoop(tok));
        Task.Run(() => SendLoop(tok));
        InvokeRepeating(nameof(Ping), 10f, 10f);
    }

    void OnDestroy()
    {
        try { cts?.Cancel(); ws?.Abort(); } catch { }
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

    public void Reconnect() { try { ws?.Abort(); } catch { } }   // بيرجع يتصل على serverIp الجديد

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
