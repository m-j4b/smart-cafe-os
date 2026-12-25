// WebSock.cs — اتصال WebSocket بنسخة المتصفح (WebGL). على الكمبيوتر/المحرر بنضل على ClientWebSocket العادي.
using System;
using System.Runtime.InteropServices;
using UnityEngine;

public class WebSock
{
#if UNITY_WEBGL && !UNITY_EDITOR
    [DllImport("__Internal")] static extern int CafeWS_Open(string url);
    [DllImport("__Internal")] static extern int CafeWS_State(int id);
    [DllImport("__Internal")] static extern int CafeWS_Buffered(int id);
    [DllImport("__Internal")] static extern int CafeWS_CloseCode(int id);
    [DllImport("__Internal")] static extern int CafeWS_SendText(int id, string s);
    [DllImport("__Internal")] static extern int CafeWS_SendBin(int id, byte[] data, int len);
    [DllImport("__Internal")] static extern string CafeWS_Recv(int id);
    [DllImport("__Internal")] static extern void CafeWS_Close(int id);
    [DllImport("__Internal")] static extern string CafeWS_PageUrl();
    public const bool Browser = true;
#else
    static int CafeWS_Open(string url) => -1;
    static int CafeWS_State(int id) => 3;
    static int CafeWS_Buffered(int id) => 0;
    static int CafeWS_CloseCode(int id) => 0;
    static int CafeWS_SendText(int id, string s) => 0;
    static int CafeWS_SendBin(int id, byte[] data, int len) => 0;
    static string CafeWS_Recv(int id) => null;
    static void CafeWS_Close(int id) { }
    static string CafeWS_PageUrl() => "";
    public const bool Browser = false;
#endif

    int id = -1;
    public string Url { get; private set; }
    public bool Open => id > 0 && CafeWS_State(id) == 1;
    public bool Dead => id <= 0 || CafeWS_State(id) >= 2;
    public int Buffered => id > 0 ? CafeWS_Buffered(id) : 0;
    public int CloseCode => id > 0 ? CafeWS_CloseCode(id) : 0;

    // السيرفر عنده محاكاة شغّالة من متصفح ثاني: {"type":"busy",...} + إغلاق 4001 → ما بنرجع نتصل، وبنعرض رسالة ورابط للمشاهدة
    public static string BusyText, BusyUrl;
    public static bool Busy => BusyText != null;
    public static void CheckBusy(string raw)
    {
        if (raw == null || !raw.Contains("\"busy\"")) return;
        try
        {
            var b = JsonUtility.FromJson<BusyMsg>(raw);
            if (b == null || b.type != "busy") return;
            BusyText = string.IsNullOrEmpty(b.text_en) ? "The simulation is already running in another browser." : b.text_en;   // IMGUI ما بيدعم العربي (الحروف بتطلع مقطّعة)
            BusyUrl = b.watch_url ?? "/#cams";
        }
        catch { }
    }
    [Serializable] class BusyMsg { public string type, role, text_ar, text_en, watch_url; }

    public void Connect(string url) { Close(); Url = url; id = CafeWS_Open(url); }
    public void Close() { if (id > 0) CafeWS_Close(id); id = -1; }
    public bool Send(string s) => id > 0 && CafeWS_SendText(id, s) == 1;
    public bool Send(byte[] b) => id > 0 && b != null && CafeWS_SendBin(id, b, b.Length) == 1;
    public string Receive() => id > 0 ? CafeWS_Recv(id) : null;

    /// بعد ما ينقطع: نقرأ آخر رسائل (busy) وكود الإغلاق 4001. true = لا ترجع تتصل
    public bool CheckClosedBusy()
    {
        string s; int n = 0;
        while (n++ < 20 && (s = Receive()) != null) CheckBusy(s);
        if (CloseCode == 4001 && !Busy) { BusyText = "The simulation is already running in another browser."; BusyUrl = "/#cams"; }
        return Busy;
    }

    /// رابط الصفحة اللي فاتحة اللعبة (للمتصفح)، مثل https://xxx.onrender.com/sim/?server=...
    public static string PageUrl() { try { return Browser ? CafeWS_PageUrl() : ""; } catch { return ""; } }

    /// السيرفر الافتراضي بالمتصفح: ?server=... بالرابط، أو نفس الموقع إذا اللعبة مرفوعة على السيرفر نفسه (onrender)، أو الرابط الأونلاين
    public static string BrowserServer(string fallback)
    {
        var page = PageUrl();
        if (string.IsNullOrEmpty(page)) return fallback;
        try
        {
            var u = new Uri(page);
            foreach (var kv in u.Query.TrimStart('?').Split('&'))
            {
                var p = kv.Split('=');
                if (p.Length == 2 && p[0] == "server" && p[1].Length > 0) return Uri.UnescapeDataString(p[1]);
            }
            if (u.Host.EndsWith(".onrender.com") || u.Host == "localhost" || u.Host == "127.0.0.1")
                return u.Scheme + "://" + u.Host + (u.IsDefaultPort ? "" : ":" + u.Port);
        }
        catch { }
        return fallback;
    }
}
